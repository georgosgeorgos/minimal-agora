"""Checkpoint detection, restoration, and atomic trajectory persistence."""

from __future__ import annotations

import json
import random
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


def save_rng_state(workspace: Path, step_num: int, rng: random.Random) -> Path:
    """Atomically persist a ``random.Random`` state snapshot for deterministic resume."""
    version, internal_state, gauss_next = rng.getstate()
    payload = {
        "version": version,
        "state": list(internal_state),
        "gauss_next": gauss_next,
    }
    history_dir = workspace / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    path = history_dir / f"step_{step_num:03d}_rng.json"
    with _atomic_write(path) as f:
        json.dump(payload, f)
    return path


def load_rng_state(workspace: Path, step_num: int) -> random.Random | None:
    """Restore a ``random.Random`` instance from ``step_<N>_rng.json``, or None if absent."""
    path = workspace / "history" / f"step_{step_num:03d}_rng.json"
    if not path.is_file():
        return None
    with open(path) as f:
        payload = json.load(f)
    if (
        not isinstance(payload, dict)
        or payload.get("version") != 3
        or not isinstance(payload.get("state"), list)
        or len(payload["state"]) != 625
        or not all(isinstance(x, int) and not isinstance(x, bool) for x in payload["state"])
    ):
        raise ValueError(f"Invalid RNG checkpoint state: {path}")
    gauss_next = payload.get("gauss_next")
    if gauss_next is not None and not isinstance(gauss_next, (int, float)):
        raise ValueError(f"Invalid RNG checkpoint gauss_next: {path}")
    rng = random.Random()
    rng.setstate((3, tuple(payload["state"]), gauss_next))
    return rng


def save_trajectory(trajectory: Trajectory, workspace: Path) -> None:
    """Atomically write a trajectory record to ``trajectory.json``."""
    path = workspace / "trajectory.json"
    with _atomic_write(path) as f:
        f.write(trajectory.model_dump_json(indent=2))
