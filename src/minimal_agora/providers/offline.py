"""Offline stand-in for the model, so ``--mock`` runs exercise the real engine.

Only the model call is faked: proposals, conflict gating, resolution, wildcards,
schema enforcement and termination all go through the same loop as live runs.
The numbers it produces are noise and say nothing about the scenario's question.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from pathlib import Path
from typing import Any

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.models import BoardAccessMode, Scenario, Trajectory
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.runner import run_batch

_AGENT_RE = re.compile(r"You are \*\*(.+?)\*\*")


def _leaves(state: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    for key, value in state.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            found.extend(_leaves(value, f"{path}."))
        elif isinstance(value, (bool, int, float)):
            found.append((path, value))
    return found


class OfflineProvider:
    """Deterministic for a given seed, trajectory, step and agent."""

    supports_workspace_io = False

    def __init__(self, seed: int = 42) -> None:
        self.seed = seed

    def _changes(self, state: dict[str, Any], rng: random.Random) -> dict[str, Any]:
        leaves = _leaves(state)
        changes: dict[str, Any] = {}
        for path, value in rng.sample(leaves, min(3, len(leaves))):
            if isinstance(value, bool):
                if not value and rng.random() < 0.15:
                    changes[path] = True
            elif isinstance(value, int):
                changes[path] = value + rng.randint(-1, 3)
            else:
                changes[path] = round(value + rng.uniform(-0.08, 0.14), 3)
        return changes

    async def invoke(
        self,
        prompt: str,
        workspace: Path,
        timeout: int = 300,
        model: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ) -> AgentInvocationResult:
        text = f"{system_prompt or ''}\n{prompt}"
        match = _AGENT_RE.search(text)
        name = match.group(1) if match else "agent"
        step = len(list((workspace / "history").glob("step_*_full.json")))
        rng = random.Random(f"{self.seed}:{workspace.name}:{step}:{name}")
        state = json.loads((workspace / "board" / "state.json").read_text())

        payload: dict[str, Any]
        if "a constraint evaluator agent" in text:
            payload = {
                "agent": name,
                "target_proposals": [],
                "assessment": "Offline placeholder.",
                "plausibility": 0.8,
            }
        elif "the resolver agent" in text:
            payload = {
                "state_delta": self._changes(state, rng),
                "narrative": f"Offline step {step}.",
                "reasoning": "Offline placeholder.",
            }
        else:
            payload = {
                "agent": name,
                "role": "actor",
                "proposed_changes": self._changes(state, rng),
                "reasoning": "Offline placeholder.",
                "confidence": 0.8,
            }
        output = json.dumps(payload)

        input_tokens = len(text) // 4
        return AgentInvocationResult(
            output=output,
            tokens_used=input_tokens + len(output) // 4,
            model=model or "mock-offline",
            input_tokens=input_tokens,
            output_tokens=len(output) // 4,
            cache_read_tokens=len(system_prompt or "") // 4 if step else 0,
        )


def run_offline(scenario: Scenario, run_dir: Path, *, seed: int) -> list[Trajectory]:
    """Run the scenario through the real engine with the offline provider."""
    embedded = scenario.model_copy(update={"board_access": BoardAccessMode.EMBEDDED})
    previous = get_default_provider()
    set_default_provider(OfflineProvider(seed))
    try:
        return asyncio.run(run_batch(embedded, run_dir, concurrency=1, seed=seed))
    finally:
        set_default_provider(previous)
