"""Step scale zooms in on change and out on stagnation (#42)."""

from __future__ import annotations

from pathlib import Path

import pytest

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.loop import run_trajectory
from minimal_agora.models import Scenario
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.scenario import setup_workspace
from minimal_agora.stepping import step_scale

STEPPING = {
    "default_scale": "10M years",
    "zoom_in": {"field": "life.complexity", "scale": "1M years", "duration": 2},
    "zoom_out": {"consecutive_no_change": 2, "scale": "50M years"},
}


def _scenario(**extra) -> Scenario:
    return Scenario(
        name="s",
        mode="counterfactual",
        initial_state={"life": {"complexity": 1}},
        stepping=STEPPING,
        **extra,
    )


def test_scale_rules():
    config = _scenario().stepping
    same = ({"life": {"complexity": 1}, "time": 0}, {"life": {"complexity": 1}, "time": 1})
    jump = ({"life": {"complexity": 1}}, {"life": {"complexity": 2}})

    assert step_scale(config, []) == "10M years"
    assert step_scale(config, [same, jump]) == "1M years"
    assert step_scale(config, [jump, same]) == "1M years"  # still inside the window
    assert step_scale(config, [jump, same, same]) == "50M years"


def test_agents_are_told_the_scale_and_steps_record_it(tmp_path: Path):
    prompts: list[str] = []

    class Quiet:
        supports_workspace_io = False

        async def invoke(
            self, prompt, workspace, timeout=300, model=None, temperature=None, system_prompt=None
        ):
            prompts.append(f"{system_prompt or ''}\n{prompt}")
            return AgentInvocationResult(
                output='{"agent":"a","role":"actor","proposed_changes":{},"reasoning":"-"}'
            )

    scenario = _scenario(
        agents=[{"role": "actor", "name": "a", "perspective": "-"}],
        termination={"max_steps": 3},
        review_interval=100,
    )
    previous = get_default_provider()
    set_default_provider(Quiet())
    try:
        workspace = setup_workspace(scenario, tmp_path, 0)
        trajectory = __import__("asyncio").run(run_trajectory(scenario, workspace))
    finally:
        set_default_provider(previous)

    assert [s.step_scale for s in trajectory.steps] == ["10M years", "10M years", "50M years"]
    assert "This step covers 50M years" in prompts[-1]


def test_stepping_rejects_batching_and_adaptive_steps():
    with pytest.raises(ValueError, match="stepping"):
        _scenario(adaptive_steps={"reasoning_interval": 3})
