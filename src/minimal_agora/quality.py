"""Per-trajectory output-quality counters.

Live LLM runs can finish with exit code 0 while silently depending on
fallbacks: dropped proposals, unparseable resolutions, rejected state deltas.
These counters make that visible in trajectory metadata, reports and the CLI.

Counters are keyed by trajectory workspace so every execution path (single
trajectory, batch, particle filter) records into the right trajectory without
threading a new argument through every call.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict


class QualityCounters(BaseModel):
    """Machine-readable count of model-output problems in one trajectory."""

    model_config = ConfigDict(extra="forbid")

    expected_proposals: int = 0
    missing_proposals: int = 0
    expected_critiques: int = 0
    missing_critiques: int = 0
    expected_resolutions: int = 0
    fallback_resolutions: int = 0
    expected_resampling_scores: int = 0
    missing_resampling_scores: int = 0
    output_retries: int = 0
    output_retries_recovered: int = 0
    delta_fields_repaired: int = 0
    delta_fields_rejected: int = 0
    deltas_rejected: int = 0
    new_fields_seen: int = 0

    @property
    def issues(self) -> int:
        """Total count of outputs that were lost, replaced or altered."""
        return (
            self.missing_proposals
            + self.missing_critiques
            + self.fallback_resolutions
            + self.missing_resampling_scores
            + self.delta_fields_repaired
            + self.delta_fields_rejected
        )

    @property
    def degraded(self) -> bool:
        return self.issues > 0

    def merge(self, other: QualityCounters) -> None:
        for name in type(self).model_fields:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    def to_metadata(self) -> dict[str, Any]:
        data = self.model_dump()
        data["issues"] = self.issues
        data["degraded"] = self.degraded
        return data

    def summary(self) -> str:
        parts = []
        if self.missing_proposals:
            parts.append(f"{self.missing_proposals}/{self.expected_proposals} proposals missing")
        if self.missing_critiques:
            parts.append(f"{self.missing_critiques}/{self.expected_critiques} critiques missing")
        if self.fallback_resolutions:
            parts.append(
                f"{self.fallback_resolutions}/{self.expected_resolutions} "
                "resolutions used the fallback"
            )
        if self.missing_resampling_scores:
            parts.append(
                f"{self.missing_resampling_scores}/{self.expected_resampling_scores} "
                "resampling scores missing"
            )
        if self.delta_fields_rejected:
            parts.append(f"{self.delta_fields_rejected} invalid state fields rejected")
        if self.delta_fields_repaired:
            parts.append(f"{self.delta_fields_repaired} state fields repaired")
        return "; ".join(parts)


_counters: dict[str, QualityCounters] = {}


def _key(workspace: Path | str) -> str:
    return str(Path(workspace).resolve())


def counters_for(workspace: Path | str) -> QualityCounters:
    return _counters.setdefault(_key(workspace), QualityCounters())


def record(workspace: Path | str, **increments: int) -> None:
    counters = counters_for(workspace)
    for name, amount in increments.items():
        if name not in QualityCounters.model_fields:
            raise KeyError(f"Unknown quality counter: {name}")
        setattr(counters, name, getattr(counters, name) + amount)


def reset(workspace: Path | str) -> None:
    _counters.pop(_key(workspace), None)


def take(workspace: Path | str) -> QualityCounters:
    """Return and clear the counters for a workspace."""
    return _counters.pop(_key(workspace), QualityCounters())


def fork(workspaces: list[Path], parent_indices: list[int]) -> None:
    """Make each resampled particle inherit the counters of its parent lineage."""
    snapshot = [counters_for(ws).model_copy() for ws in workspaces]
    for ws, parent in zip(workspaces, parent_indices, strict=True):
        _counters[_key(ws)] = snapshot[parent].model_copy()


def aggregate(trajectories: list) -> QualityCounters:
    """Sum the persisted counters across trajectories."""
    total = QualityCounters()
    for trajectory in trajectories:
        data = trajectory.metadata.get("quality")
        if not data:
            continue
        fields = {k: v for k, v in data.items() if k in QualityCounters.model_fields}
        total.merge(QualityCounters(**fields))
    return total
