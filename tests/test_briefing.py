"""Agents must be told what they are simulating."""

from __future__ import annotations

import asyncio
from pathlib import Path

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.loop import run_trajectory
from minimal_agora.models import Scenario
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.scenario import setup_workspace


def test_prompts_carry_the_description_schedule_and_time_left(tmp_path: Path):
    prompts: list[str] = []

    class Recorder:
        supports_workspace_io = False

        async def invoke(
            self, prompt, workspace, timeout=300, model=None, temperature=None, system_prompt=None
        ):
            prompts.append(f"{system_prompt or ''}\n{prompt}")
            return AgentInvocationResult(
                output='{"agent":"a","role":"actor","proposed_changes":{},"reasoning":"-"}'
            )

    scenario = Scenario(
        name="s",
        mode="counterfactual",
        description="The Bank of Somewhere meets soon.",
        initial_state={"x": 1},
        agents=[{"role": "actor", "name": "governor", "perspective": "-"}],
        termination={"max_steps": 2},
        wildcards_enabled=True,
        wildcards=[{"name": "meeting", "at_step": 1, "description": "The board must announce."}],
    )
    previous = get_default_provider()
    set_default_provider(Recorder())
    try:
        asyncio.run(run_trajectory(scenario, setup_workspace(scenario, tmp_path, 0)))
    finally:
        set_default_provider(previous)

    for text in ("The Bank of Somewhere", "step 1 of 2", "step 2: The board must announce."):
        assert text in prompts[0]
