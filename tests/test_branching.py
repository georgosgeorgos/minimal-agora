"""Branches explore alternatives without touching outcome rates (#37)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.analysis import load_trajectories
from minimal_agora.branching import run_branches
from minimal_agora.models import Scenario
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.runner import run_batch


class TwoWorlds:
    """Proposes peace, unless asked for an alternative."""

    supports_workspace_io = False

    async def invoke(
        self, prompt, workspace, timeout=300, model=None, temperature=None, system_prompt=None
    ):
        war = "Explore a counterfactual" in f"{system_prompt}\n{prompt}"
        changes = {"war": True} if war else {}
        if "the resolver agent" in f"{system_prompt}\n{prompt}":
            body = {"state_delta": changes, "narrative": "war" if war else "peace"}
        else:
            body = {"agent": "a", "role": "actor", "proposed_changes": changes, "reasoning": "-"}
        return AgentInvocationResult(output=json.dumps(body))


def _scenario(**extra) -> Scenario:
    return Scenario(
        name="s",
        mode="counterfactual",
        n_trajectories=1,
        initial_state={"war": False},
        agents=[
            {"role": "actor", "name": "a", "perspective": "-"},
            {"role": "resolver", "name": "r", "perspective": "-"},
        ],
        termination={"max_steps": 3},
        review_interval=100,
        **extra,
    )


def test_branch_replays_one_step_then_continues(tmp_path: Path):
    scenario = _scenario(branching={"at_steps": [1], "branches_per_point": 2})
    previous = get_default_provider()
    set_default_provider(TwoWorlds())
    try:
        roots = asyncio.run(run_batch(scenario, tmp_path))
        branches = asyncio.run(run_branches(scenario, tmp_path, roots))
    finally:
        set_default_provider(previous)

    assert [(b["parent"], b["at_step"]) for b in branches] == [("t0", 1)]
    assert branches[0]["final_state"] == {"war": True}
    assert roots[0].outcome.final_state == {"war": False}
    child = load_trajectories(tmp_path / "branches")
    assert child == []  # branch_* directories are never picked up as trajectories
    saved = json.loads((tmp_path / "branches/branch_000/trajectory.json").read_text())
    assert len(saved["steps"]) == 3
    assert [s["state_after"]["war"] for s in saved["steps"]] == [False, True, True]
    assert len(load_trajectories(tmp_path)) == 1


def test_branching_rejects_resampling():
    with pytest.raises(ValueError, match="branching"):
        _scenario(branching={"at_steps": [1]}, resampling={"interval": 2})
