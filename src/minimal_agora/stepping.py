"""Variable time scale per step (#42).

The scale in force for a step is derived from the steps already saved, so it
survives resume without extra checkpoint state.
"""

from __future__ import annotations

from typing import Any

from minimal_agora.models import SimRule, SteppingConfig
from minimal_agora.termination import get_nested

RULE_NAME = "time_step_scale"


def _without_clock(state: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in state.items() if key != "time"}


def step_scale(config: SteppingConfig, history: list[tuple[dict, dict]]) -> str:
    """Return the scale for the next step, given ``(state_before, state_after)`` pairs."""
    zoom_in = config.zoom_in
    if zoom_in is not None:
        for before, after in history[-zoom_in.duration :]:
            if get_nested(before, zoom_in.field) != get_nested(after, zoom_in.field):
                return zoom_in.scale
    zoom_out = config.zoom_out
    if zoom_out is not None:
        recent = history[-zoom_out.consecutive_no_change :]
        if len(recent) == zoom_out.consecutive_no_change and all(
            _without_clock(before) == _without_clock(after) for before, after in recent
        ):
            return zoom_out.scale
    return config.default_scale


def scale_rule(scale: str) -> SimRule:
    return SimRule(
        name=RULE_NAME,
        description=(
            f"This step covers {scale}. Size every proposed change to that span, "
            "even where other descriptions assume a different one."
        ),
    )
