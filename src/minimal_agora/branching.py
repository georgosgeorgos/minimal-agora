"""What-if branches at chosen steps (#37).

A branch forks a finished trajectory just before a step, replays that step while
asking for a different course, then continues it like any resumed run. Branches
are deliberately pushed toward alternatives, so they are reported separately and
never counted in outcome rates.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from minimal_agora.board import Board
from minimal_agora.loop import CostBudgetTracker, _run_step, run_trajectory
from minimal_agora.models import BoardAccessMode, Scenario, SimRule, Step, Trajectory
from minimal_agora.providers.subprocess_provider import workspace_file_access
from minimal_agora.schema import infer_schema
from minimal_agora.termination import check_termination, classify_outcome

_STEP_FILE_RE = re.compile(r"step_(\d{3})")


def _alternative_rule(step: Step) -> SimRule:
    taken = step.resolution.narrative if step.resolution else json.dumps(step.state_after)
    return SimRule(
        name="alternative_branch",
        description=(
            "Explore a counterfactual. Choose the most plausible course that differs "
            f"materially from this one, which is already covered: {taken}"
        ),
    )


def _fork(parent: Path, child: Path, step: Step) -> Board:
    """Copy ``parent`` as it stood just before ``step``."""
    k = step.step_number
    if child.exists():
        shutil.rmtree(child)
    shutil.copytree(parent, child)
    (child / "trajectory.json").unlink(missing_ok=True)
    for path in child.glob("*/*step_*"):
        match = _STEP_FILE_RE.search(path.name)
        if not match:
            continue
        number = int(match.group(1))
        # history/step_k_state.json is the snapshot taken before step k; keep it.
        keep_snapshot = path.name == f"step_{k:03d}_state.json"
        keep_wildcard = path.name == f"wildcard_step_{k:03d}.json"
        if number > k or (number == k and not (keep_snapshot or keep_wildcard)):
            path.unlink()
    board = Board(child)
    narrative = board.narrative_path.read_text()
    board.narrative_path.write_text(narrative.split(f"\n## Step {k + 1}\n")[0])
    board.write_state(step.state_before)
    return board


async def run_branches(
    scenario: Scenario,
    output_dir: Path,
    trajectories: list[Trajectory],
    *,
    agent_timeout: int = 300,
    budget: CostBudgetTracker | None = None,
) -> list[dict[str, Any]]:
    """Branch each trajectory at the configured steps and write ``branches.json``."""
    config = scenario.branching
    if config is None:
        return []
    max_steps = scenario.termination.get("max_steps", scenario.step_budget)
    conditions = scenario.termination.get("conditions", [])
    workspace_file_access.set(scenario.board_access == BoardAccessMode.FILES)
    root = output_dir / "branches"
    queue = [
        (t, output_dir / f"trajectory_{t.trajectory_id:03d}", f"t{t.trajectory_id}", -1, 0)
        for t in trajectories
    ]
    results: list[dict[str, Any]] = []

    for parent, parent_dir, parent_name, branched_at, depth in queue:  # grows while iterating
        if depth >= config.max_tree_depth:
            continue
        for k in sorted(set(config.at_steps)):
            if k <= branched_at or k >= len(parent.steps):
                continue
            for _ in range(config.branches_per_point - 1):
                if budget is not None and budget.is_exceeded:
                    break
                number = len(results)
                name = f"branch_{number:03d}"
                board = _fork(parent_dir, root / name, parent.steps[k])
                alternative = scenario.model_copy(
                    update={
                        "rules": [*scenario.rules, _alternative_rule(parent.steps[k])],
                        "review_interval": 1,
                    }
                )
                step = await _run_step(
                    alternative,
                    board,
                    k,
                    agent_timeout,
                    trajectory_id=number,
                    max_steps=max_steps,
                    state_schema=infer_schema(scenario.initial_state),
                )
                if budget is not None:
                    budget.record_step(step)

                if conditions and check_termination(step.state_after, conditions):
                    child = Trajectory(
                        scenario_name=scenario.name,
                        trajectory_id=number,
                        steps=[*parent.steps[:k], step],
                    )
                    final_state = step.state_after
                else:
                    child = await run_trajectory(
                        scenario, board.workspace, number, agent_timeout, budget=budget
                    )
                    assert child.outcome is not None
                    final_state = child.outcome.final_state

                results.append(
                    {
                        "branch": name,
                        "parent": parent_name,
                        "at_step": k,
                        "depth": depth + 1,
                        "outcome": classify_outcome(final_state, scenario),
                        "final_state": final_state,
                    }
                )
                queue.append((child, board.workspace, name, k, depth + 1))

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "branches.json").write_text(json.dumps(results, indent=2))
    return results
