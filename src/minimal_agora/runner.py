from __future__ import annotations

import asyncio
import random
import time
from pathlib import Path
from typing import Any

import structlog

from minimal_agora.board import Board, apply_state_impact
from minimal_agora.loop import (
    CostBudgetTracker,
    _aggregate_trajectory_quality,
    _aggregate_trajectory_tokens,
    _check_termination,
    _classify_outcome,
    _roll_wildcard,
    _run_step,
    _save_trajectory,
    run_trajectory,
)
from minimal_agora.models import (
    BoardAccessMode,
    Scenario,
    Step,
    StepExecutionMode,
    Trajectory,
    TrajectoryOutcome,
)
from minimal_agora.providers.subprocess_provider import workspace_file_access
from minimal_agora.resampling import (
    effective_sample_size,
    resample_particles,
    score_particles,
)
from minimal_agora.scenario import setup_workspace
from minimal_agora.schema import infer_schema

logger = structlog.stdlib.get_logger(__name__)


def _format_trajectory_progress(done: int, total: int, traj: Trajectory) -> str:
    outcome = traj.outcome.classification if traj.outcome else "running"
    n_steps = len(traj.steps)
    parts = [f"[batch {done}/{total}] T{traj.trajectory_id} -> {outcome} ({n_steps} steps)"]
    if traj.total_tokens:
        t_in = traj.total_tokens.get("total_input_tokens", 0)
        t_cache = traj.total_tokens.get("total_cache_read_tokens", 0)
        cost = traj.total_tokens.get("estimated_cost_usd", 0.0)
        if t_in > 0 and t_cache > 0:
            parts.append(f"cache {t_cache / t_in:.0%}")
        parts.append(f"${cost:.4f}")
    q = traj.metadata.get("quality")
    if isinstance(q, dict) and q.get("expected_proposals", 0) > 0:
        parts.append(f"capture {q.get('proposal_capture_rate', 1.0):.0%}")
    return " | ".join(parts)


def _resampling_offset(rng: random.Random) -> float:
    """Random start point for systematic resampling, which keeps it unbiased."""
    return rng.random()


async def run_batch(
    scenario: Scenario,
    output_dir: Path,
    concurrency: int = 4,
    agent_timeout: int = 300,
    seed: int | None = None,
    max_cost_usd: float | None = None,
    budget: CostBudgetTracker | None = None,
) -> list[Trajectory]:
    """Run multiple trajectories in parallel with bounded concurrency."""
    output_dir.mkdir(parents=True, exist_ok=True)
    n = scenario.n_trajectories
    concurrency = max(1, concurrency)
    tracker = budget or (
        CostBudgetTracker(max_cost_usd=max_cost_usd) if max_cost_usd is not None else None
    )

    semaphore = asyncio.Semaphore(concurrency)
    results: list[Trajectory] = []
    completed: list[Trajectory | BaseException | None] = [None] * n
    done_count = 0

    logger.info(
        "batch.start",
        n_trajectories=n,
        concurrency=concurrency,
        max_cost_usd=tracker.max_cost_usd if tracker else None,
    )
    t0 = time.monotonic()

    async def _safe_run_one(tid: int) -> None:
        nonlocal done_count
        try:
            async with semaphore:
                if tracker is not None and tracker.is_exceeded:
                    tracker.skipped_trajectories += 1
                    logger.warning(
                        "batch.trajectory_budget_skipped",
                        trajectory_id=tid,
                        spent_usd=round(tracker.spent_usd, 6),
                        max_cost_usd=tracker.max_cost_usd,
                    )
                    return
                workspace = setup_workspace(scenario, output_dir, tid)
                print(f"[batch] starting trajectory {tid}/{n}")
                traj = await run_trajectory(
                    scenario,
                    workspace,
                    tid,
                    agent_timeout,
                    seed=seed,
                    budget=tracker,
                )
                completed[tid] = traj
                done_count += 1
                print(_format_trajectory_progress(done_count, n, traj))
        except Exception as e:  # noqa: BLE001
            logger.warning("trajectory.failed", trajectory_id=tid, error=str(e))
            completed[tid] = e

    try:
        async with asyncio.TaskGroup() as tg:
            for i in range(n):
                tg.create_task(_safe_run_one(i))
    except ExceptionGroup as eg:
        for exc in eg.exceptions:
            logger.error("batch.unhandled_failure", error=str(exc))

    n_failed = 0
    skipped = 0
    for i, result in enumerate(completed):
        if isinstance(result, BaseException):
            print(f"[batch] trajectory {i} failed: {result}")
            n_failed += 1
        elif result is not None:
            results.append(result)
            if result.outcome and result.metadata.get("resumed"):
                skipped += 1

    if skipped:
        print(f"[batch] {skipped}/{n} trajectories resumed from checkpoint")

    logger.info(
        "batch.complete",
        n_completed=len(results),
        n_failed=n_failed,
        duration_s=round(time.monotonic() - t0, 3),
    )

    return results


async def run_particle_filter(
    scenario: Scenario,
    output_dir: Path,
    concurrency: int = 4,
    agent_timeout: int = 300,
    seed: int | None = None,
    max_cost_usd: float | None = None,
    budget: CostBudgetTracker | None = None,
) -> list[Trajectory]:
    output_dir.mkdir(parents=True, exist_ok=True)
    n = scenario.n_trajectories
    concurrency = max(1, concurrency)
    tracker = budget or (
        CostBudgetTracker(max_cost_usd=max_cost_usd) if max_cost_usd is not None else None
    )
    resample_cfg = scenario.resampling
    if resample_cfg is None:
        return await run_batch(
            scenario,
            output_dir,
            concurrency,
            agent_timeout,
            seed=seed,
            budget=tracker,
        )

    workspace_file_access.set(scenario.board_access == BoardAccessMode.FILES)
    logger.info("filter.start", n_trajectories=n, concurrency=concurrency)
    t0 = time.monotonic()

    max_steps = scenario.termination.get("max_steps", scenario.step_budget)
    conditions = scenario.termination.get("conditions", [])
    concurrency = max(1, concurrency)
    semaphore = asyncio.Semaphore(concurrency)
    agent_sem = asyncio.Semaphore(scenario.max_concurrent_agents)

    workspaces = [setup_workspace(scenario, output_dir, i) for i in range(n)]
    boards = [Board(ws) for ws in workspaces]
    state_schema = infer_schema(boards[0].read_state()) if boards else None
    all_steps: list[list[Step]] = [[] for _ in range(n)]
    particle_rngs: list[random.Random | None] = [
        random.Random(seed + i) if seed is not None else None for i in range(n)
    ]
    ess_history: list[float] = []
    # Importance weights undo the critic's preference when outcomes are counted.
    # Founders record which initial particle each one descends from.
    importance = [1.0 / n] * n
    founders = list(range(n))
    resample_rng = random.Random(seed)
    ess_thresh = resample_cfg.ess_threshold
    filter_budget_halted = False

    for step_num in range(max_steps):
        if tracker is not None and tracker.is_exceeded:
            logger.warning(
                "filter.budget_halted",
                step=step_num,
                spent_usd=round(tracker.spent_usd, 6),
                max_cost_usd=tracker.max_cost_usd,
            )
            tracker.halted_trajectories += n
            filter_budget_halted = True
            break
        # A particle that met a termination condition is frozen. Recomputed each step
        # because resampling can copy a finished parent over a running particle.
        frozen = {
            i
            for i in range(n)
            if all_steps[i]
            and conditions
            and _check_termination(boards[i].read_state(), conditions)
        }
        active = [i for i in range(n) if i not in frozen]

        for i in active:
            if scenario.wildcards_enabled:
                current_state = boards[i].read_state()
                wildcard = _roll_wildcard(
                    scenario.wildcards,
                    max_steps,
                    current_state,
                    step_num,
                    scenario.wildcard_warmup,
                    rng=particle_rngs[i],
                )
                if wildcard:
                    boards[i].write_wildcard(wildcard, step_num)
                    if wildcard.state_impact:
                        state = boards[i].read_state()
                        apply_state_impact(state, wildcard.state_impact)
                        boards[i].write_state(state)
                else:
                    boards[i].clear_wildcard(step_num)

        is_last = step_num == max_steps - 1

        async def _safe_run_step(idx: int, _boards=boards, _step_num=step_num) -> None:
            try:
                async with semaphore:
                    if tracker is not None and tracker.is_exceeded:
                        return
                    step = await _run_step(
                        scenario,
                        _boards[idx],
                        _step_num,
                        agent_timeout,
                        trajectory_id=idx,
                        agent_semaphore=agent_sem,
                        max_steps=max_steps,
                        state_schema=state_schema,
                    )
                    all_steps[idx].append(step)
                    if tracker is not None:
                        tracker.record_step(step)
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "particle.step_failed",
                    trajectory_id=idx,
                    step=_step_num,
                    error=str(e),
                )

        try:
            async with asyncio.TaskGroup() as tg:
                for i in active:
                    tg.create_task(_safe_run_step(i))
        except ExceptionGroup as eg:
            for exc in eg.exceptions:
                logger.error("filter.step.unhandled_failure", step=step_num, error=str(exc))

        if (
            step_num > 0
            and not is_last
            and not (tracker is not None and tracker.is_exceeded)
            and n > resample_cfg.min_particles
            and (step_num + 1) % resample_cfg.interval == 0
        ):
            weights = await score_particles(
                scenario,
                workspaces,
                step_num,
                agent_timeout,
                agent_sem,
            )
            ess = effective_sample_size(weights)
            ess_history.append(ess)
            threshold_value = ess_thresh * n
            triggered = ess < threshold_value

            logger.debug(
                "filter.ess",
                step=step_num,
                ess=round(ess, 4),
                threshold=round(threshold_value, 4),
                resampling_triggered=triggered,
            )

            if triggered:
                logger.info("filter.resample", step=step_num, ess=round(ess, 4))
                workspaces, parent_indices = resample_particles(
                    workspaces, weights, step_num, offset=_resampling_offset(resample_rng)
                )
                corrected = [importance[p] / weights[p] for p in parent_indices]
                importance = [w / sum(corrected) for w in corrected]
                founders = [founders[p] for p in parent_indices]
                all_steps[:] = [list(all_steps[parent_idx]) for parent_idx in parent_indices]
                boards = [Board(ws) for ws in workspaces]
        else:
            ess_history.append(float(n))

        if conditions and all(_check_termination(b.read_state(), conditions) for b in boards):
            logger.info("filter.terminated", step=step_num, reason="all_particles_terminated")
            break

    trajectories = []
    for i in range(n):
        final_state = boards[i].read_state()
        final_step = len(all_steps[i]) - 1
        classification = _classify_outcome(final_state, scenario)
        metadata: dict[str, Any] = {
            "ess_history": ess_history,
            "resampling_weight": importance[i],
            "lineage": founders[i],
        }
        if scenario.adaptive_steps is not None:
            routine_steps = sum(
                step.execution_mode == StepExecutionMode.ROUTINE for step in all_steps[i]
            )
            metadata["adaptive_steps"] = {
                "reasoned_steps": len(all_steps[i]) - routine_steps,
                "routine_steps": routine_steps,
                "llm_steps_skipped": routine_steps,
            }
        quality_summary = _aggregate_trajectory_quality(all_steps[i])
        if quality_summary is not None:
            metadata["quality"] = quality_summary
        if filter_budget_halted:
            metadata["budget_halted"] = True
        traj = Trajectory(
            scenario_name=scenario.name,
            trajectory_id=i,
            steps=all_steps[i],
            outcome=TrajectoryOutcome(
                classification=classification,
                final_step=final_step,
                final_state=final_state,
            ),
            metadata=metadata,
            total_tokens=_aggregate_trajectory_tokens(all_steps[i]),
        )
        _save_trajectory(traj, workspaces[i])
        trajectories.append(traj)

    logger.info(
        "filter.complete",
        n_trajectories=len(trajectories),
        duration_s=round(time.monotonic() - t0, 3),
    )

    return trajectories
