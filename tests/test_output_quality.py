"""Issue #73 (state-delta enforcement) and #76 (retry + quality counters)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Generator
from pathlib import Path

import pytest

from minimal_agora import quality
from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.analysis import aggregate_outcomes, format_report
from minimal_agora.loop import run_trajectory
from minimal_agora.models import (
    AgentConfig,
    AgentRole,
    Critique,
    Proposal,
    Resolution,
    Scenario,
    SimMode,
)
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.scenario import setup_workspace
from minimal_agora.schema import enforce_state_delta, infer_schema

INITIAL = {
    "world": {"trade": 100, "stable": True, "ratio": 0.5, "name": "x"},
    "concepts": {"banking": False},
    "tags": [],
}
SCHEMA = infer_schema(INITIAL)


class TestEnforceStateDelta:
    def test_valid_delta_untouched(self):
        report = enforce_state_delta({"world": {"trade": 120, "ratio": 1}}, SCHEMA)
        assert report.delta == {"world": {"trade": 120, "ratio": 1}}
        assert report.warnings == []

    def test_type_violation_dropped_rest_kept(self):
        report = enforce_state_delta({"world": {"trade": "high", "ratio": 0.7}}, SCHEMA)
        assert report.delta == {"world": {"ratio": 0.7}}
        assert report.rejected == 1
        assert "world.trade" in report.warnings[0]

    def test_lossless_coercion(self):
        report = enforce_state_delta(
            {"world": {"trade": "1,200", "stable": "false", "ratio": "0.25"}}, SCHEMA
        )
        assert report.delta == {"world": {"trade": 1200, "stable": False, "ratio": 0.25}}
        assert report.repaired == 3
        assert report.rejected == 0

    def test_lossy_coercion_rejected(self):
        report = enforce_state_delta({"world": {"trade": "12.5"}}, SCHEMA)
        assert report.delta == {}
        assert report.rejected == 1

    def test_bool_is_not_a_number(self):
        report = enforce_state_delta({"world": {"trade": True}}, SCHEMA)
        assert report.delta == {}

    def test_issue_73_bool_field_becoming_string(self):
        report = enforce_state_delta({"concepts": {"banking": "emerging"}}, SCHEMA)
        assert report.delta == {}
        assert report.rejected == 1

    def test_container_cannot_become_scalar(self):
        report = enforce_state_delta({"world": "collapsed"}, SCHEMA)
        assert report.delta == {}
        assert "expected nested object" in report.warnings[0]

    def test_scalar_cannot_become_object(self):
        report = enforce_state_delta({"world": {"trade": {"usd": 5}}}, SCHEMA)
        assert report.delta == {}
        assert "expected scalar" in report.warnings[0]

    def test_none_for_non_nullable_rejected(self):
        report = enforce_state_delta({"world": {"trade": None}}, SCHEMA)
        assert report.delta == {}

    def test_new_fields_allowed_by_default_but_counted(self):
        report = enforce_state_delta({"world": {"money": 3}}, SCHEMA)
        assert report.delta == {"world": {"money": 3}}
        assert report.new_fields == 1
        assert report.rejected == 0

    def test_new_fields_can_be_forbidden(self):
        report = enforce_state_delta(
            {"world": {"money": 3, "trade": 4}}, SCHEMA, allow_new_fields=False
        )
        assert report.delta == {"world": {"trade": 4}}
        assert report.rejected == 1

    def test_reject_policy_drops_whole_delta(self):
        report = enforce_state_delta(
            {"world": {"trade": 5, "ratio": "bad"}}, SCHEMA, policy="reject"
        )
        assert report.delta == {}
        assert report.delta_dropped

    def test_warn_policy_passes_everything(self):
        delta = {"world": {"trade": "high"}}
        report = enforce_state_delta(delta, SCHEMA, policy="warn")
        assert report.delta == delta
        assert report.rejected == 0
        assert report.warnings

    def test_unknown_policy(self):
        with pytest.raises(ValueError):
            enforce_state_delta({}, SCHEMA, policy="nope")


class ScriptedProvider:
    """Provider whose replies are decided by a hook(role, call_index_for_role)."""

    def __init__(self, hook) -> None:
        self.hook = hook
        self.calls: dict[str, int] = {}

    async def invoke(self, prompt, workspace, timeout=300, model=None, temperature=None):
        role = (
            "actor"
            if "an actor agent" in prompt
            else "critic"
            if "a constraint evaluator agent" in prompt
            else "resolver"
            if "the resolver agent" in prompt
            else "other"
        )
        name = (re.search(r"You are \*\*(\w+)\*\*", prompt) or [None, "x"])[1]
        index = self.calls.get(role, 0)
        self.calls[role] = index + 1
        output = self.hook(role, index, name)
        return AgentInvocationResult(
            output=output, input_tokens=10, output_tokens=5, tokens_used=15
        )


def _good(role: str, name: str, delta: dict | None = None) -> str:
    delta = delta or {"world": {"trade": 101}}
    if role == "actor":
        return Proposal(
            agent=name, role=AgentRole.ACTOR, proposed_changes=delta, reasoning="r"
        ).model_dump_json()
    if role == "critic":
        return Critique(agent=name, assessment="ok", plausibility=0.9).model_dump_json()
    return Resolution(state_delta=delta, narrative="n", reasoning="r").model_dump_json()


@pytest.fixture()
def use_provider() -> Generator:
    original = get_default_provider()

    def _set(hook) -> ScriptedProvider:
        provider = ScriptedProvider(hook)
        set_default_provider(provider)
        return provider

    yield _set
    set_default_provider(original)


def _scenario(**kwargs) -> Scenario:
    return Scenario(
        name="quality",
        mode=SimMode.COUNTERFACTUAL,
        step_budget=2,
        initial_state=INITIAL,
        agents=[
            AgentConfig(role=AgentRole.ACTOR, name="actor_1", perspective="a"),
            AgentConfig(role=AgentRole.CONSTRAINT_EVALUATOR, name="critic_1", perspective="c"),
            AgentConfig(role=AgentRole.RESOLVER, name="judge_1", perspective="j"),
        ],
        termination={"max_steps": 2},
        **kwargs,
    )


def _run(scenario: Scenario, tmp_path: Path):
    workspace = setup_workspace(scenario, tmp_path, 0)
    return asyncio.run(run_trajectory(scenario, workspace, 0, 30))


def test_clean_run_reports_clean_quality(use_provider, tmp_path):
    use_provider(lambda role, i, name: _good(role, name))
    trajectory = _run(_scenario(), tmp_path)
    q = trajectory.metadata["quality"]
    assert q["degraded"] is False
    assert q["expected_proposals"] == 2
    assert q["expected_resolutions"] == 2
    assert "clean" in format_report(aggregate_outcomes([trajectory]))


def test_invalid_output_is_retried_and_recovered(use_provider, tmp_path):
    def hook(role, i, name):
        if role == "resolver" and i == 0:
            return "I think the world improves."  # not JSON
        if role == "actor" and i == 0:
            return "{broken json"
        return _good(role, name)

    provider = use_provider(hook)
    trajectory = _run(_scenario(), tmp_path)
    q = trajectory.metadata["quality"]
    assert q["output_retries"] == 2
    assert q["output_retries_recovered"] == 2
    assert q["missing_proposals"] == 0
    assert q["fallback_resolutions"] == 0
    assert q["degraded"] is False
    assert provider.calls["resolver"] == 3  # step 0 retried once, step 1 clean
    assert provider.calls["actor"] == 3
    # Tokens from the failed attempt are still accounted for.
    assert trajectory.total_tokens["total_input_tokens"] > 0


def test_persistent_garbage_is_counted_and_surfaced(use_provider, tmp_path):
    def hook(role, i, name):
        return "no json at all" if role == "resolver" else _good(role, name)

    provider = use_provider(hook)
    trajectory = _run(_scenario(output_retries=2), tmp_path)
    q = trajectory.metadata["quality"]
    assert q["fallback_resolutions"] == 2
    assert q["output_retries"] == 4
    assert q["output_retries_recovered"] == 0
    assert q["degraded"] is True
    assert provider.calls["resolver"] == 6

    result = aggregate_outcomes([trajectory])
    assert result.quality is not None and result.quality["degraded"]
    assert result.quality["degraded_trajectories"] == [0]
    text = format_report(result)
    assert "DEGRADED" in text
    assert "resolutions used the fallback" in text
    saved = json.loads(result.model_dump_json())
    assert saved["quality"]["fallback_resolutions"] == 2


def test_retries_can_be_disabled(use_provider, tmp_path):
    provider = use_provider(
        lambda role, i, name: "garbage" if role == "actor" else _good(role, name)
    )
    trajectory = _run(_scenario(output_retries=0), tmp_path)
    q = trajectory.metadata["quality"]
    assert provider.calls["actor"] == 2
    assert q["missing_proposals"] == 2
    assert q["output_retries"] == 0


def test_schema_violating_resolution_does_not_corrupt_state(use_provider, tmp_path):
    bad = {"world": {"trade": "lots", "stable": "unclear", "money": 7}}
    use_provider(lambda role, i, name: _good(role, name, bad))
    trajectory = _run(_scenario(), tmp_path)
    final = trajectory.outcome.final_state
    assert final["world"]["trade"] == 100
    assert final["world"]["stable"] is True
    assert final["world"]["money"] == 7  # new fields allowed by default
    q = trajectory.metadata["quality"]
    assert q["delta_fields_rejected"] == 4
    assert q["new_fields_seen"] == 2
    assert q["degraded"] is True


def test_forbidden_new_fields_are_stripped(use_provider, tmp_path):
    use_provider(lambda role, i, name: _good(role, name, {"world": {"money": 7}}))
    trajectory = _run(_scenario(allow_new_state_fields=False), tmp_path)
    assert "money" not in trajectory.outcome.final_state["world"]


def test_auto_merge_path_is_validated_too(use_provider, tmp_path):
    use_provider(lambda role, i, name: _good(role, name, {"world": {"trade": "lots"}}))
    scenario = _scenario(review_interval=50)
    trajectory = _run(scenario, tmp_path)
    assert trajectory.outcome.final_state["world"]["trade"] == 100
    assert trajectory.metadata["quality"]["delta_fields_rejected"] >= 1


def test_quality_counters_are_isolated_per_workspace(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    quality.record(a, missing_proposals=2)
    quality.record(b, missing_proposals=1)
    assert quality.take(a).missing_proposals == 2
    assert quality.take(b).missing_proposals == 1
    assert quality.take(a).missing_proposals == 0
    with pytest.raises(KeyError):
        quality.record(a, nonsense=1)


def test_particle_lineage_inherits_counters(tmp_path):
    ws = [tmp_path / str(i) for i in range(3)]
    quality.record(ws[0], missing_proposals=5)
    quality.fork(ws, [0, 0, 2])
    assert quality.counters_for(ws[1]).missing_proposals == 5
    assert quality.counters_for(ws[2]).missing_proposals == 0
    for w in ws:
        quality.reset(w)
