"""Checkpoint detection, restoration, and atomic trajectory persistence."""

from __future__ import annotations

import json
from pathlib import Path

from minimal_agora.board import Board, _atomic_write
from minimal_agora.models import Step, StepExecutionMode, Trajectory


def detect_resume_point(workspace: Path) -> int:
    """Return the next step index to execute, validating contiguous checkpoints."""
    history_dir = workspace / "history"
    if not history_dir.exists():
        return 0
    completed = []
    for path in history_dir.glob("step_*_full.json"):
        try:
            step_num = int(path.name.removeprefix("step_").removesuffix("_full.json"))
        except ValueError as exc:
            raise ValueError(f"Invalid checkpoint filename: {path.name}") from exc
        completed.append(step_num)
    for expected, actual in enumerate(sorted(completed)):
        if actual != expected:
            raise ValueError(f"Checkpoint gap: expected step {expected}, found step {actual}")
        state_file = history_dir / f"step_{expected + 1:03d}_state.json"
        if not state_file.exists():
            raise ValueError(f"Missing state snapshot for completed step {expected}: {state_file}")
    return len(completed)


def load_completed_trajectory(workspace: Path) -> Trajectory | None:
    """Load an already-completed trajectory if present on disk."""
    path = workspace / "trajectory.json"
    if not path.exists():
        return None
    with open(path) as f:
        t = Trajectory.model_validate_json(f.read())
    return t if t.outcome is not None else None


def restore_checkpoint(workspace: Path, resume_from: int, board: Board) -> list[Step]:
    """Load completed steps from disk and restore board state for resumption."""
    steps = []
    for i in range(resume_from):
        step_file = workspace / "history" / f"step_{i:03d}_full.json"
        with open(step_file) as f:
            step = Step.model_validate_json(f.read())
        if step.step_number != i:
            raise ValueError(f"Checkpoint step number mismatch: {step_file}")
        steps.append(step)
    state_file = workspace / "history" / f"step_{resume_from:03d}_state.json"
    with open(state_file) as f:
        state = json.load(f)
    if steps and state != steps[-1].state_after:
        raise ValueError(f"Checkpoint state does not match completed step: {state_file}")
    board.write_state(state)
    return steps


def load_last_reasoned_step(board: Board, step_num: int) -> Step | None:
    """Return the most recent REASONED step prior to ``step_num``."""
    for previous_step_num in range(step_num - 1, -1, -1):
        path = board.workspace / "history" / f"step_{previous_step_num:03d}_full.json"
        if not path.exists():
            continue
        with open(path) as f:
            step = Step.model_validate_json(f.read())
        if step.execution_mode == StepExecutionMode.REASONED:
            return step
    return None


def save_trajectory(trajectory: Trajectory, workspace: Path) -> None:
    """Atomically write a trajectory record to ``trajectory.json``."""
    path = workspace / "trajectory.json"
    with _atomic_write(path) as f:
        f.write(trajectory.model_dump_json(indent=2))
