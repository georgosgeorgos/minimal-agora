"""Termination checks, outcome classification, fitness/plateau tracking, and wildcards."""

from __future__ import annotations

import random
from typing import Any

import structlog

from minimal_agora.board import evaluate_wildcard_mode
from minimal_agora.models import FitnessConfig, Scenario, WildcardEvent

logger = structlog.stdlib.get_logger(__name__)


def get_nested(d: dict[str, Any], path: str) -> Any:
    """Retrieve a dot-separated nested field value from a state dictionary."""
    keys = path.split(".")
    current: Any = d
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def check_termination(state: dict[str, Any], conditions: list[dict[str, Any]]) -> bool:
    """Return True if any configured termination condition is satisfied."""
    for cond in conditions:
        field = cond.get("field", "")
        value = get_nested(state, field)
        if value is None:
            logger.debug("termination.condition_skip", field=field, reason="field_not_found")
            continue
        if "equals" in cond and value == cond["equals"]:
            logger.debug("termination.condition_met", field=field, op="equals", value=value)
            return True
        if (
            "greater_than" in cond
            and isinstance(value, (int, float))
            and value > cond["greater_than"]
        ):
            logger.debug(
                "termination.condition_met",
                field=field,
                op="greater_than",
                value=value,
                threshold=cond["greater_than"],
            )
            return True
        if "less_than" in cond and isinstance(value, (int, float)) and value < cond["less_than"]:
            logger.debug(
                "termination.condition_met",
                field=field,
                op="less_than",
                value=value,
                threshold=cond["less_than"],
            )
            return True
        logger.debug("termination.condition_not_met", field=field, value=value)
    return False


def classify_outcome(state: dict[str, Any], scenario: Scenario) -> str:
    """Classify the final state against the scenario's outcome rules."""
    if scenario.outcome is None:
        logger.debug("classify.skip", reason="no_outcome_config")
        return "unclassified"

    for oc in scenario.outcome.classifier:
        if oc.default or oc.condition is None:
            continue
        value = get_nested(state, oc.condition.field)
        if value is None:
            continue
        if oc.condition.equals is not None and value == oc.condition.equals:
            logger.info("classify.result", classification=oc.name)
            return oc.name
        if (
            oc.condition.greater_than is not None
            and isinstance(value, (int, float))
            and value > oc.condition.greater_than
        ):
            logger.info("classify.result", classification=oc.name)
            return oc.name
        if (
            oc.condition.less_than is not None
            and isinstance(value, (int, float))
            and value < oc.condition.less_than
        ):
            logger.info("classify.result", classification=oc.name)
            return oc.name

    for oc in scenario.outcome.classifier:
        if oc.default:
            logger.info("classify.result", classification=oc.name, default=True)
            return oc.name

    logger.info("classify.result", classification="unclassified", default=True)
    return "unclassified"


def roll_wildcard(
    wildcards: list[WildcardEvent],
    max_steps: int = 1,
    state: dict[str, Any] | None = None,
    step_num: int = 0,
    warmup: float = 0.05,
    rng: random.Random | None = None,
) -> WildcardEvent | None:
    """Roll stochastic/conditional wildcards for the current step.

    Pass an explicit ``rng`` (``random.Random``) for isolated, deterministic
    reproducibility; defaults to the module-level ``random`` generator when omitted.
    """
    for event in wildcards:
        if event.at_step == step_num:
            return event
    if step_num < int(max_steps * warmup):
        logger.debug("wildcard.warmup_suppressed", step=step_num)
        return None
    rand_fn = rng.random if rng is not None else random.random
    for event in wildcards:
        if event.at_step is not None:
            continue
        per_step = min(event.probability / max_steps, 1.0)
        effective_prob = evaluate_wildcard_mode(event, per_step, state)
        if effective_prob is None:
            continue
        if rand_fn() < effective_prob:
            return event
    return None


def evaluate_fitness(state: dict[str, Any], fitness: FitnessConfig) -> float | None:
    """Extract a numeric fitness value from ``state``."""
    value = get_nested(state, fitness.metric)
    if isinstance(value, (int, float)):
        return float(value)
    return None


def check_plateau(
    history: list[float | None],
    window: int,
    threshold: float,
) -> bool:
    """Return True if fitness values have stabilized within ``threshold`` over ``window`` steps."""
    valid = [v for v in history if v is not None]
    if len(valid) < window:
        return False
    recent = valid[-window:]
    return max(recent) - min(recent) < threshold
