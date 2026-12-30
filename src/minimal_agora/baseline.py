"""Baselines a simulation has to beat before its cost is justified."""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path

from minimal_agora.agents import get_default_provider
from minimal_agora.models import Scenario


def outcome_classes(scenario: Scenario) -> list[str]:
    return [c.name for c in scenario.outcome.classifier] if scenario.outcome else []


def uniform_distribution(scenario: Scenario) -> dict[str, float]:
    classes = outcome_classes(scenario)
    return {cls: 1.0 / len(classes) for cls in classes}


def single_model_distribution(
    scenario: Scenario, workspace: Path, *, timeout: int = 300
) -> dict[str, float] | None:
    """Ask the model once, with the same scenario facts the simulation starts from.

    Returns ``None`` when the reply cannot be read as a distribution.
    """
    classes = outcome_classes(scenario)
    facts = {
        "description": scenario.description,
        "initial_state": scenario.initial_state,
        "rules": [f"{rule.name}: {rule.description}" for rule in scenario.rules],
    }
    question = scenario.outcome.question if scenario.outcome else ""
    prompt = (
        f"{json.dumps(facts, indent=2)}\n\nQuestion: {question}\n\n"
        f"Estimate the probability of each outcome: {', '.join(classes)}.\n"
        'Reply with JSON only: {"probabilities": {"<outcome>": <number>}}'
    )
    workspace.mkdir(parents=True, exist_ok=True)
    result = asyncio.run(get_default_provider().invoke(prompt, workspace, timeout))
    text = result.output
    try:
        raw = json.loads(text[text.index("{") : text.rindex("}") + 1])["probabilities"]
        values = {cls: float(raw.get(cls, 0.0)) for cls in classes}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    total = sum(values.values())
    if not math.isfinite(total) or total <= 0 or min(values.values()) < 0:
        return None
    return {cls: value / total for cls, value in values.items()}


def judge_outcome(
    scenario: Scenario,
    final_state: dict,
    narrative: str,
    workspace: Path,
    *,
    timeout: int = 300,
) -> str | None:
    """Ask the model which outcome a finished run reached, instead of matching flags.

    Returns ``None`` when the reply names no known outcome.
    """
    classes = outcome_classes(scenario)
    question = scenario.outcome.question if scenario.outcome else ""
    prompt = (
        f"A simulation has ended.\n\nNarrative:\n{narrative}\n\n"
        f"Final state:\n{json.dumps(final_state, indent=2)}\n\nQuestion: {question}\n\n"
        f"Which outcome best describes where it ended: {', '.join(classes)}? "
        "Judge only what is written above.\n"
        'Reply with JSON only: {"outcome": "<name>"}'
    )
    workspace.mkdir(parents=True, exist_ok=True)
    text = asyncio.run(get_default_provider().invoke(prompt, workspace, timeout)).output
    try:
        verdict = json.loads(text[text.index("{") : text.rindex("}") + 1])["outcome"]
    except (ValueError, KeyError, TypeError):
        return None
    return verdict if verdict in classes else None
