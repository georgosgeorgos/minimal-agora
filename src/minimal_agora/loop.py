from __future__ import annotations

import asyncio
import inspect
import math
import random
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

logger = structlog.stdlib.get_logger(__name__)

from minimal_agora.adaptive import extrapolate_numeric_state, should_reason
from minimal_agora.agents import (
    build_interaction_context,
    build_prompt,
    build_prompt_parts,
    detect_conflicts,
    get_default_provider,
    invoke_agent,
)
from minimal_agora.batching import build_batch_prompt, parse_batch_output
from minimal_agora.board import (
    Board,
    _deep_merge,
    _expand_dotted_keys,
    apply_state_impact,
    compress_narrative,
)
from minimal_agora.board_access import (
    ensure_provider_supports_board_access,
    parse_critique_result,
    parse_proposal_result,
    parse_resolution_result,
    prompt_context,
)
from minimal_agora.briefing import with_briefing
from minimal_agora.checkpoint import (
    detect_resume_point as _detect_resume_point,
)
from minimal_agora.checkpoint import (
    load_completed_trajectory as _load_completed_trajectory,
)
from minimal_agora.checkpoint import (
    load_last_reasoned_step as _load_last_reasoned_step,
)
from minimal_agora.checkpoint import (
    load_rng_state as _load_rng_state,
)
from minimal_agora.checkpoint import (
    restore_checkpoint as _restore_checkpoint,
)
from minimal_agora.checkpoint import (
    save_rng_state as _save_rng_state,
)
from minimal_agora.checkpoint import (
    save_trajectory as _save_trajectory,
)
from minimal_agora.models import (
    AgentCallTokens,
    AgentRole,
    BatchCritique,
    BatchProposal,
    BatchResolution,
    BoardAccessMode,
    Critique,
    Proposal,
    Resolution,
    Scenario,
    SchemaPolicy,
    SimMode,
    Step,
    StepExecutionMode,
    StepQuality,
    StepTokenUsage,
    Trajectory,
    TrajectoryOutcome,
    TrajectoryType,
)
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.providers.subprocess_provider import workspace_file_access
from minimal_agora.schema import enforce_state_delta, infer_schema
from minimal_agora.stepping import scale_rule, step_scale
from minimal_agora.termination import (
    check_plateau as _check_plateau,
)
from minimal_agora.termination import (
    check_termination as _check_termination,
)
from minimal_agora.termination import (
    classify_outcome as _classify_outcome,
)
from minimal_agora.termination import (
    evaluate_fitness as _evaluate_fitness,
)
from minimal_agora.termination import (
    roll_wildcard as _roll_wildcard,
)


def _restore_history(workspace: Path, step_num: int) -> list[Step]:
    paths = (workspace / "history" / f"step_{i:03d}_full.json" for i in range(step_num))
    return [Step.model_validate_json(p.read_text()) for p in paths if p.exists()]


def _compute_temperature(scenario: Scenario, step_num: int, max_steps: int) -> float:
    """Linearly interpolate temperature between start and end based on step progress."""
    if scenario.temperature_start == scenario.temperature_end:
        return scenario.temperature_start
    progress = step_num / max(max_steps - 1, 1)
    return (
        scenario.temperature_start
        + (scenario.temperature_end - scenario.temperature_start) * progress
    )


async def _safe_invoke(coro) -> None:
    try:
        await coro
    except Exception as e:  # noqa: BLE001
        logger.warning("agent.task_failed", error=str(e))


async def _invoke_with_retry(
    agent,
    workspace: Path,
    step_num: int,
    prompt: str,
    timeout: int,
    max_retries: int = 1,
    temperature: float | None = None,
) -> AgentInvocationResult | None:
    for attempt in range(1 + max_retries):
        try:
            return await invoke_agent(
                agent, workspace, step_num, prompt, timeout, temperature=temperature
            )
        except (OSError, RuntimeError, TimeoutError) as e:
            if attempt < max_retries:
                logger.warning(
                    "Agent %s failed (attempt %d), retrying: %s", agent.name, attempt + 1, e
                )
            else:
                logger.error("Agent %s failed after %d attempts: %s", agent.name, attempt + 1, e)
    return None


async def _invoke_with_semaphore(
    semaphore: asyncio.Semaphore,
    agent,
    workspace: Path,
    step_num: int,
    prompt: str,
    timeout: int,
    max_concurrent: int,
    temperature: float | None = None,
) -> None:
    if semaphore.locked():
        logger.debug("agent.throttled", agent=agent.name, waiting=True)
    async with semaphore:
        logger.debug("agent.semaphore_acquired", agent=agent.name, max_concurrent=max_concurrent)
        await _invoke_with_retry(
            agent, workspace, step_num, prompt, timeout, temperature=temperature
        )


@dataclass
class CostBudgetTracker:
    """Shared cumulative USD cost circuit-breaker across trajectories and steps."""

    max_cost_usd: float | None = None
    spent_usd: float = 0.0
    exceeded: bool = False
    halted_trajectories: int = 0
    skipped_trajectories: int = 0

    def __post_init__(self) -> None:
        if self.max_cost_usd is not None and (
            not math.isfinite(self.max_cost_usd) or self.max_cost_usd <= 0
        ):
            raise ValueError(
                f"max_cost_usd must be a positive finite number, got {self.max_cost_usd}"
            )

    @property
    def is_exceeded(self) -> bool:
        if self.max_cost_usd is None:
            return False
        if self.spent_usd >= self.max_cost_usd or math.isclose(
            self.spent_usd, self.max_cost_usd, rel_tol=1e-9, abs_tol=1e-12
        ):
            self.exceeded = True
        return self.exceeded

    def add_cost(self, usd: float) -> bool:
        if usd > 0 and math.isfinite(usd):
            self.spent_usd += usd
        return self.is_exceeded

    def record_step(self, step: Step) -> bool:
        if step.token_usage is None:
            return self.is_exceeded
        if step.token_usage.agent_calls:
            step_usd = sum(
                estimate_token_cost(
                    c.input_tokens,
                    c.output_tokens,
                    c.model,
                    cache_read_tokens=c.cache_read_tokens,
                )
                for c in step.token_usage.agent_calls
            )
        else:
            step_usd = estimate_token_cost(
                step.token_usage.total_input_tokens,
                step.token_usage.total_output_tokens,
                None,
            )
        return self.add_cost(step_usd)

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_cost_usd": self.max_cost_usd,
            "spent_usd": round(self.spent_usd, 6),
            "budget_exceeded": self.is_exceeded,
            "halted_trajectories": self.halted_trajectories,
            "skipped_trajectories": self.skipped_trajectories,
        }


async def run_trajectory(
    scenario: Scenario,
    workspace: Path,
    trajectory_id: int = 0,
    agent_timeout: int = 300,
    seed: int | None = None,
    budget: CostBudgetTracker | None = None,
) -> Trajectory:
    """Run a single simulation trajectory, returning the completed Trajectory with outcome."""
    board = Board(workspace)
    workspace_file_access.set(scenario.board_access == BoardAccessMode.FILES)
    agent_semaphore = asyncio.Semaphore(scenario.max_concurrent_agents)
    ensure_provider_supports_board_access(scenario.board_access, get_default_provider())

    tlog = logger.bind(trajectory_id=trajectory_id)

    existing = _load_completed_trajectory(workspace)
    if existing is not None:
        tlog.info("trajectory.skip", reason="already_complete")
        return existing

    resume_from = _detect_resume_point(workspace)
    trajectory = Trajectory(
        scenario_name=scenario.name,
        trajectory_id=trajectory_id,
    )

    rng: random.Random | None = None
    if resume_from > 0:
        tlog.info("trajectory.resume", from_step=resume_from)
        trajectory.steps = _restore_checkpoint(workspace, resume_from, board)
        rng = _load_rng_state(workspace, resume_from)
        trajectory.metadata["resumed"] = True
        trajectory.metadata["resume_from_step"] = resume_from
        trajectory.metadata["resume_timestamp"] = datetime.now(UTC).isoformat()

    if rng is None and seed is not None:
        rng = random.Random(seed + trajectory_id)
        if resume_from == 0:
            _save_rng_state(workspace, 0, rng)
            trajectory.metadata["seed"] = seed + trajectory_id
    elif resume_from == 0 and seed is not None:
        trajectory.metadata["seed"] = seed + trajectory_id

    state_schema = infer_schema(board.read_state())
    if state_schema:
        tlog.info("trajectory.schema_inferred", n_fields=len(state_schema))

    max_steps = scenario.termination.get("max_steps", scenario.step_budget)
    conditions = scenario.termination.get("conditions", [])
    fitness_history: list[float | None] = []
    plateau_window = scenario.termination.get("plateau_window", 5)
    plateau_threshold = scenario.termination.get("plateau_threshold", 0.01)

    def record_step(step: Step, slog) -> bool:
        trajectory.steps.append(step)

        if scenario.fitness:
            score = _evaluate_fitness(step.state_after, scenario.fitness)
            fitness_history.append(score)
            if score is not None:
                slog.info("step.fitness", score=score)

        if _check_termination(step.state_after, conditions):
            slog.info("trajectory.terminated", reason="condition_met")
            return True

        if (
            scenario.mode == SimMode.OPEN_ENDED
            and scenario.fitness
            and _check_plateau(
                fitness_history,
                plateau_window,
                plateau_threshold,
            )
        ):
            slog.info("trajectory.terminated", reason="fitness_plateau")
            return True
        return False

    step_num = resume_from
    while step_num < max_steps:
        if budget is not None and budget.is_exceeded:
            tlog.warning(
                "trajectory.budget_halted",
                step=step_num,
                spent_usd=round(budget.spent_usd, 6),
                max_cost_usd=budget.max_cost_usd,
            )
            trajectory.metadata["budget_halted"] = True
            trajectory.metadata["budget_spent_usd"] = round(budget.spent_usd, 6)
            budget.halted_trajectories += 1
            break
        if scenario.step_batching is not None:
            batch_end = min(step_num + scenario.step_batching.batch_size, max_steps)
            planned_steps = await _plan_flat_batch(
                scenario,
                board,
                list(range(step_num, batch_end)),
                agent_timeout,
                trajectory_id,
                agent_semaphore,
                max_steps,
            )
            # Charge full planned batch cost upfront (LLM calls already occurred)
            if budget is not None:
                for ps in planned_steps:
                    if ps.token_usage is not None:
                        budget.record_step(
                            Step(
                                step_number=ps.step_number,
                                state_before={},
                                state_after={},
                                token_usage=ps.token_usage,
                            )
                        )
            terminated = False
            for planned_step in planned_steps:
                slog = tlog.bind(step=planned_step.step_number, max_steps=max_steps)
                slog.info("step.start", batch_start=step_num, batch_end=batch_end - 1)
                step = _apply_planned_batch_step(
                    board,
                    planned_step,
                    batch_start_step=step_num,
                    state_schema=state_schema,
                    schema_policy=scenario.schema_policy,
                )
                if record_step(step, slog):
                    terminated = True
                    break
                if (
                    budget is not None
                    and budget.is_exceeded
                    and planned_step.step_number + 1 < max_steps
                ):
                    tlog.warning(
                        "trajectory.budget_halted",
                        step=planned_step.step_number + 1,
                        spent_usd=round(budget.spent_usd, 6),
                        max_cost_usd=budget.max_cost_usd,
                    )
                    trajectory.metadata["budget_halted"] = True
                    trajectory.metadata["budget_spent_usd"] = round(budget.spent_usd, 6)
                    budget.halted_trajectories += 1
                    terminated = True
                    break
            if terminated:
                break
            step_num = batch_end
            continue

        slog = tlog.bind(step=step_num, max_steps=max_steps)
        if scenario.wildcards_enabled:
            current_state = board.read_state()
            wildcard = _roll_wildcard(
                scenario.wildcards,
                max_steps,
                current_state,
                step_num=step_num,
                warmup=scenario.wildcard_warmup,
                rng=rng,
            )
        else:
            wildcard = None
        if wildcard:
            slog.info("step.start", wildcard=wildcard.name)
            board.write_wildcard(wildcard, step_num)
            if wildcard.state_impact:
                state = board.read_state()
                apply_state_impact(state, wildcard.state_impact)
                board.write_state(state)
        else:
            slog.info("step.start")
            board.clear_wildcard(step_num)

        if rng is not None:
            # Persist post-roll RNG state before saving step_N_full.json so resume never misses it
            _save_rng_state(workspace, step_num + 1, rng)

        step = await _run_step(
            scenario,
            board,
            step_num,
            agent_timeout,
            trajectory_id,
            agent_semaphore,
            max_steps,
            state_schema,
        )
        if budget is not None:
            budget.record_step(step)
        if record_step(step, slog):
            break
        if budget is not None and budget.is_exceeded and step_num + 1 < max_steps:
            tlog.warning(
                "trajectory.budget_halted",
                step=step_num + 1,
                spent_usd=round(budget.spent_usd, 6),
                max_cost_usd=budget.max_cost_usd,
            )
            trajectory.metadata["budget_halted"] = True
            trajectory.metadata["budget_spent_usd"] = round(budget.spent_usd, 6)
            budget.halted_trajectories += 1
            break
        step_num += 1

    final_state = board.read_state()
    final_step = len(trajectory.steps) - 1

    if fitness_history:
        trajectory.metadata["fitness_history"] = fitness_history

    if scenario.adaptive_steps is not None:
        routine_steps = sum(
            step.execution_mode == StepExecutionMode.ROUTINE for step in trajectory.steps
        )
        trajectory.metadata["adaptive_steps"] = {
            "reasoned_steps": len(trajectory.steps) - routine_steps,
            "routine_steps": routine_steps,
            "llm_steps_skipped": routine_steps,
        }

    if scenario.step_batching is not None:
        batch_starts = {
            step.batch_start_step
            for step in trajectory.steps
            if step.execution_mode == StepExecutionMode.BATCHED
        }
        batched_steps = sum(
            step.execution_mode == StepExecutionMode.BATCHED for step in trajectory.steps
        )
        trajectory.metadata["step_batching"] = {
            "batches": len(batch_starts),
            "batched_steps": batched_steps,
            "per_agent_step_calls_avoided": batched_steps - len(batch_starts),
        }

    classification = _classify_outcome(final_state, scenario)
    trajectory.outcome = TrajectoryOutcome(
        classification=classification,
        final_step=final_step,
        final_state=final_state,
    )

    trajectory.total_tokens = _aggregate_trajectory_tokens(trajectory.steps)
    quality_summary = _aggregate_trajectory_quality(trajectory.steps)
    if quality_summary is not None:
        trajectory.metadata["quality"] = quality_summary

    _save_trajectory(trajectory, workspace)
    return trajectory


async def _run_step(
    scenario: Scenario,
    board: Board,
    step_num: int,
    timeout: int,
    trajectory_id: int = 0,
    agent_semaphore: asyncio.Semaphore | None = None,
    max_steps: int = 1,
    state_schema: dict | None = None,
) -> Step:
    ensure_provider_supports_board_access(scenario.board_access, get_default_provider())
    if scenario.narrative_window is not None:
        raw = board.narrative_path.read_text()
        compressed = compress_narrative(raw, scenario.narrative_window)
        if compressed != raw:
            logger.info("Compressed narrative: %d → %d chars", len(raw), len(compressed))
            board.narrative_path.write_text(compressed)

    state_before = deepcopy(board.read_state())
    scenario = with_briefing(scenario, step_num, max_steps)

    scale = None
    if scenario.stepping is not None:
        history = [
            (step.state_before, step.state_after)
            for step in _restore_history(board.workspace, step_num)
        ]
        scale = step_scale(scenario.stepping, history)
        scenario = scenario.model_copy(update={"rules": [*scenario.rules, scale_rule(scale)]})

    if scenario.adaptive_steps is not None:
        last_reasoned_step = _load_last_reasoned_step(board, step_num)
        wildcard_active = _read_wildcard_dict(board, step_num) is not None
        if not should_reason(
            scenario.adaptive_steps,
            step_num=step_num,
            max_steps=max_steps,
            current_state=state_before,
            last_reasoned_step=last_reasoned_step,
            wildcard_active=wildcard_active,
        ):
            if last_reasoned_step is None:
                raise RuntimeError("A routine step requires a previous reasoned step")
            return _run_routine_step(board, step_num, state_before, last_reasoned_step)

    if scenario.entities:
        step = await _run_entity_step(
            scenario,
            board,
            step_num,
            timeout,
            state_before,
            trajectory_id,
            agent_semaphore,
            state_schema,
            max_steps,
        )
    else:
        step = await _run_flat_step(
            scenario,
            board,
            step_num,
            timeout,
            state_before,
            trajectory_id,
            agent_semaphore,
            max_steps,
            state_schema,
        )
    if scale is not None:
        step.step_scale = scale
        board.save_step(step)
    return step


def _run_routine_step(
    board: Board,
    step_num: int,
    state_before: dict,
    last_reasoned_step: Step,
) -> Step:
    state_after = extrapolate_numeric_state(state_before, last_reasoned_step)
    board.write_state(state_after)
    board.snapshot_state(step_num + 1)

    narrative = (
        f"Step {step_num}: Applied deterministic numeric extrapolation from "
        f"reasoned step {last_reasoned_step.step_number}."
    )
    board._append_narrative(narrative, step_num)

    step = Step(
        step_number=step_num,
        state_before=state_before,
        state_after=state_after,
        execution_mode=StepExecutionMode.ROUTINE,
    )
    board.save_step(step)
    logger.info(
        "step.routine_extrapolation",
        step=step_num,
        source_step=last_reasoned_step.step_number,
    )
    return step


def estimate_token_cost(
    input_tokens: int,
    output_tokens: int,
    model: str | None = None,
    cache_read_tokens: int = 0,
) -> float:
    """Estimate USD cost for token counts using model-family pricing and cache discount."""
    m = (model or "").lower()
    if m.startswith("local/"):
        return 0.0
    if "deepseek" in m:
        in_rate, out_rate = 0.14, 0.28
    elif "haiku" in m:
        in_rate, out_rate = 0.80, 4.00
    elif "opus" in m:
        in_rate, out_rate = 15.00, 75.00
    elif "gpt-4o-mini" in m or "flash" in m:
        in_rate, out_rate = 0.15, 0.60
    elif "gpt-4o" in m:
        in_rate, out_rate = 2.50, 10.00
    else:
        in_rate, out_rate = 3.00, 15.00
    cached = min(max(cache_read_tokens, 0), input_tokens)
    uncached = input_tokens - cached
    return (
        (uncached / 1_000_000 * in_rate)
        + (cached / 1_000_000 * in_rate * 0.1)
        + (output_tokens / 1_000_000 * out_rate)
    )


def _collect_tokens_from_result(
    result: AgentInvocationResult | None,
    role: str,
    token_calls: list[AgentCallTokens],
) -> None:
    if result is None:
        return
    input_t = result.input_tokens or 0
    output_t = result.output_tokens or 0
    if input_t or output_t:
        token_calls.append(
            AgentCallTokens(
                role=role,
                input_tokens=input_t,
                output_tokens=output_t,
                model=result.model,
                cache_read_tokens=result.cache_read_tokens or 0,
                cache_creation_tokens=result.cache_creation_tokens or 0,
            )
        )


def _build_step_token_usage(token_calls: list[AgentCallTokens]) -> StepTokenUsage | None:
    if not token_calls:
        return None
    total_in = sum(c.input_tokens for c in token_calls)
    total_out = sum(c.output_tokens for c in token_calls)
    return StepTokenUsage(
        agent_calls=token_calls,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
    )


def _aggregate_trajectory_tokens(steps: list[Step]) -> dict[str, Any] | None:
    total_input = 0
    total_output = 0
    total_cache_read = 0
    estimated_cost = 0.0
    per_role: dict[str, dict[str, int]] = {}
    models_seen: set[str] = set()
    has_any = False
    for step in steps:
        if step.token_usage is None:
            continue
        has_any = True
        total_input += step.token_usage.total_input_tokens
        total_output += step.token_usage.total_output_tokens
        if step.token_usage.agent_calls:
            for call in step.token_usage.agent_calls:
                if call.role not in per_role:
                    per_role[call.role] = {"input_tokens": 0, "output_tokens": 0}
                per_role[call.role]["input_tokens"] += call.input_tokens
                per_role[call.role]["output_tokens"] += call.output_tokens
                total_cache_read += call.cache_read_tokens
                if call.model:
                    models_seen.add(call.model)
                estimated_cost += estimate_token_cost(
                    call.input_tokens,
                    call.output_tokens,
                    call.model,
                    cache_read_tokens=call.cache_read_tokens,
                )
        else:
            estimated_cost += estimate_token_cost(
                step.token_usage.total_input_tokens,
                step.token_usage.total_output_tokens,
            )
    if not has_any:
        return None
    total = total_input + total_output
    summary: dict[str, Any] = {
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_tokens": total,
        "estimated_cost_usd": round(estimated_cost, 4),
        "per_role": per_role,
    }
    if total_cache_read:
        summary["total_cache_read_tokens"] = total_cache_read
    if models_seen:
        summary["models"] = sorted(models_seen)
    return summary


def _aggregate_trajectory_quality(steps: list[Step]) -> dict[str, Any] | None:
    quality_steps = [s.quality for s in steps if s.quality is not None]
    if not quality_steps:
        return None
    expected = sum(q.expected_proposals for q in quality_steps)
    parsed = sum(q.parsed_proposals for q in quality_steps)
    dropped = sum(q.dropped_proposals for q in quality_steps)
    retries = sum(q.parse_retries for q in quality_steps)
    fallbacks = sum(1 for q in quality_steps if q.fallback_resolution)
    warnings = sum(q.schema_warnings for q in quality_steps)
    rejections = sum(q.schema_rejections for q in quality_steps)
    return {
        "expected_proposals": expected,
        "parsed_proposals": parsed,
        "dropped_proposals": dropped,
        "proposal_capture_rate": round(parsed / expected, 4) if expected else 1.0,
        "parse_retries": retries,
        "fallback_resolutions": fallbacks,
        "schema_warnings": warnings,
        "schema_rejections": rejections,
    }


def _read_narrative(board: Board) -> str:
    try:
        return board.narrative_path.read_text()
    except FileNotFoundError:
        return ""


def _read_wildcard_dict(board: Board, step_num: int) -> dict | None:
    import json as _json

    path = board.workspace / "board" / f"wildcard_step_{step_num:03d}.json"
    if not path.exists():
        return None
    with open(path) as f:
        return _json.load(f)


def _build_step_prompts(
    scenario: Scenario,
    agent: Any,
    step_num: int,
    rules: list[Any] | None = None,
    interaction_context: str = "",
    trajectory_id: int | None = None,
    diversity_lenses: list[str] | None = None,
    **embed_kwargs: Any,
) -> tuple[str | None, str]:
    """Return (system_prompt, user_prompt) when prompt caching is enabled, else (None, prompt)."""
    if scenario.prompt_caching and scenario.board_access == BoardAccessMode.EMBEDDED:
        sys_prompt, usr_prompt = build_prompt_parts(
            agent,
            step_num,
            rules,
            interaction_context=interaction_context,
            trajectory_id=trajectory_id,
            diversity_lenses=diversity_lenses,
            **embed_kwargs,
        )
        return (sys_prompt or None), usr_prompt
    return None, build_prompt(
        agent,
        step_num,
        rules,
        interaction_context,
        trajectory_id=trajectory_id,
        diversity_lenses=diversity_lenses,
        **embed_kwargs,
    )


async def _invoke_and_collect(
    agent,
    workspace: Path,
    step_num: int,
    prompt: str,
    timeout: int,
    agent_semaphore: asyncio.Semaphore | None,
    max_concurrent: int,
    temperature: float | None = None,
    system_prompt: str | None = None,
) -> AgentInvocationResult | None:
    async def _call() -> AgentInvocationResult | None:
        if system_prompt is not None:
            try:
                params = inspect.signature(_invoke_with_retry_return).parameters
                accepts_sys = "system_prompt" in params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                )
            except (ValueError, TypeError):
                accepts_sys = False
            if accepts_sys:
                return await _invoke_with_retry_return(
                    agent,
                    workspace,
                    step_num,
                    prompt,
                    timeout,
                    temperature=temperature,
                    system_prompt=system_prompt,
                )
            return await _invoke_with_retry_return(
                agent,
                workspace,
                step_num,
                f"{system_prompt}\n\n{prompt}",
                timeout,
                temperature=temperature,
            )
        return await _invoke_with_retry_return(
            agent, workspace, step_num, prompt, timeout, temperature=temperature
        )

    try:
        if agent_semaphore:
            if agent_semaphore.locked():
                logger.debug("agent.throttled", agent=agent.name, waiting=True)
            async with agent_semaphore:
                logger.debug(
                    "agent.semaphore_acquired", agent=agent.name, max_concurrent=max_concurrent
                )
                return await _call()
        return await _call()
    except Exception as e:  # noqa: BLE001
        logger.warning("agent.task_failed", agent=agent.name, error=str(e))
        return None


async def _invoke_with_retry_return(
    agent,
    workspace: Path,
    step_num: int,
    prompt: str,
    timeout: int,
    max_retries: int = 1,
    temperature: float | None = None,
    system_prompt: str | None = None,
) -> AgentInvocationResult | None:
    for attempt in range(1 + max_retries):
        try:
            return await invoke_agent(
                agent,
                workspace,
                step_num,
                prompt,
                timeout,
                temperature=temperature,
                system_prompt=system_prompt,
            )
        except (OSError, RuntimeError, TimeoutError) as e:
            if attempt < max_retries:
                logger.warning(
                    "Agent %s failed (attempt %d), retrying: %s", agent.name, attempt + 1, e
                )
            else:
                logger.error("Agent %s failed after %d attempts: %s", agent.name, attempt + 1, e)
    return None


@dataclass
class _PlannedBatchStep:
    step_number: int
    proposals: list[Proposal]
    critiques: list[Critique]
    resolution: Resolution
    token_usage: StepTokenUsage | None
    expected_proposals: int


async def _plan_flat_batch(
    scenario: Scenario,
    board: Board,
    step_numbers: list[int],
    timeout: int,
    trajectory_id: int,
    agent_semaphore: asyncio.Semaphore | None,
    max_steps: int,
) -> list[_PlannedBatchStep]:
    """Run each configured role once and return an unapplied multi-step plan."""
    scenario = with_briefing(scenario, step_numbers[0], max_steps)
    actors = [agent for agent in scenario.agents if agent.role == AgentRole.ACTOR]
    evaluators = [
        agent for agent in scenario.agents if agent.role == AgentRole.CONSTRAINT_EVALUATOR
    ]
    resolvers = [agent for agent in scenario.agents if agent.role == AgentRole.RESOLVER]
    state = board.read_state()
    narrative = _read_narrative(board)
    temperature = _compute_temperature(scenario, step_numbers[0], max_steps)
    max_concurrent = scenario.max_concurrent_agents
    batch_calls: list[tuple[str, AgentInvocationResult]] = []

    proposals_by_step: dict[int, list[Proposal]] = {step: [] for step in step_numbers}
    actor_results: dict[str, AgentInvocationResult | None] = {}

    async def run_actor(agent) -> None:
        prompt = build_batch_prompt(
            agent,
            step_numbers=step_numbers,
            rules=scenario.rules,
            state=state,
            narrative=narrative,
            trajectory_id=trajectory_id,
        )
        actor_results[agent.name] = await _invoke_and_collect(
            agent,
            board.workspace,
            step_numbers[0],
            prompt,
            timeout,
            agent_semaphore,
            max_concurrent,
            temperature=temperature,
        )

    async with asyncio.TaskGroup() as task_group:
        for actor in actors:
            task_group.create_task(run_actor(actor))

    for actor in actors:
        result = actor_results.get(actor.name)
        if result is None:
            continue
        batch_calls.append((actor.role.value, result))
        parsed = parse_batch_output(actor.role, result.output)
        if not isinstance(parsed, BatchProposal):
            logger.warning("batch.actor_output_invalid", agent=actor.name)
            continue
        for proposal_item in parsed.steps:
            if proposal_item.step_number not in proposals_by_step:
                continue
            proposals_by_step[proposal_item.step_number].append(
                Proposal.model_validate(proposal_item.model_dump(exclude={"step_number"}))
            )

    proposal_payload = [
        {"step_number": step_number, **proposal.model_dump()}
        for step_number, proposals in proposals_by_step.items()
        for proposal in proposals
    ]
    critiques_by_step: dict[int, list[Critique]] = {step: [] for step in step_numbers}
    evaluator_results: dict[str, AgentInvocationResult | None] = {}

    async def run_evaluator(agent) -> None:
        prompt = build_batch_prompt(
            agent,
            step_numbers=step_numbers,
            rules=scenario.rules,
            state=state,
            narrative=narrative,
            trajectory_id=trajectory_id,
            proposals=proposal_payload,
        )
        evaluator_results[agent.name] = await _invoke_and_collect(
            agent,
            board.workspace,
            step_numbers[0],
            prompt,
            timeout,
            agent_semaphore,
            max_concurrent,
            temperature=temperature,
        )

    if evaluators:
        async with asyncio.TaskGroup() as task_group:
            for evaluator in evaluators:
                task_group.create_task(run_evaluator(evaluator))

    for evaluator in evaluators:
        result = evaluator_results.get(evaluator.name)
        if result is None:
            continue
        batch_calls.append((evaluator.role.value, result))
        parsed = parse_batch_output(evaluator.role, result.output)
        if not isinstance(parsed, BatchCritique):
            logger.warning("batch.evaluator_output_invalid", agent=evaluator.name)
            continue
        for critique_item in parsed.steps:
            if critique_item.step_number not in critiques_by_step:
                continue
            critiques_by_step[critique_item.step_number].append(
                Critique.model_validate(critique_item.model_dump(exclude={"step_number"}))
            )

    critique_payload = [
        {"step_number": step_number, **critique.model_dump()}
        for step_number, critiques in critiques_by_step.items()
        for critique in critiques
    ]
    resolutions_by_step: dict[int, Resolution] = {}

    if resolvers:
        resolver = resolvers[0]
        prompt = build_batch_prompt(
            resolver,
            step_numbers=step_numbers,
            rules=scenario.rules,
            state=state,
            narrative=narrative,
            trajectory_id=trajectory_id,
            proposals=proposal_payload,
            critiques=critique_payload,
        )
        result = await _invoke_and_collect(
            resolver,
            board.workspace,
            step_numbers[0],
            prompt,
            timeout,
            agent_semaphore,
            max_concurrent,
            temperature=temperature,
        )
        if result is not None:
            batch_calls.append((resolver.role.value, result))
            parsed = parse_batch_output(resolver.role, result.output)
            if isinstance(parsed, BatchResolution):
                for resolution_item in parsed.steps:
                    if resolution_item.step_number in proposals_by_step:
                        resolutions_by_step[resolution_item.step_number] = (
                            Resolution.model_validate(
                                resolution_item.model_dump(exclude={"step_number"}),
                            )
                        )
            else:
                logger.warning("batch.resolver_output_invalid", agent=resolver.name)

    token_usage = _distribute_batch_token_usage(batch_calls, len(step_numbers))
    return [
        _PlannedBatchStep(
            step_number=step_number,
            proposals=proposals_by_step[step_number],
            critiques=critiques_by_step[step_number],
            resolution=resolutions_by_step.get(step_number)
            or _fallback_resolution(proposals_by_step[step_number]),
            token_usage=token_usage[index],
            expected_proposals=len(actors),
        )
        for index, step_number in enumerate(step_numbers)
    ]


def _distribute_batch_token_usage(
    calls: list[tuple[str, AgentInvocationResult]],
    step_count: int,
) -> list[StepTokenUsage | None]:
    per_step_calls: list[list[AgentCallTokens]] = [[] for _ in range(step_count)]
    for role, result in calls:
        input_parts = _split_integer(result.input_tokens or 0, step_count)
        output_parts = _split_integer(result.output_tokens or 0, step_count)
        for index in range(step_count):
            if input_parts[index] or output_parts[index]:
                per_step_calls[index].append(
                    AgentCallTokens(
                        role=role,
                        input_tokens=input_parts[index],
                        output_tokens=output_parts[index],
                    )
                )
    return [_build_step_token_usage(calls_for_step) for calls_for_step in per_step_calls]


def _split_integer(total: int, count: int) -> list[int]:
    quotient, remainder = divmod(total, count)
    return [quotient + (index < remainder) for index in range(count)]


def _apply_planned_batch_step(
    board: Board,
    planned: _PlannedBatchStep,
    *,
    batch_start_step: int,
    state_schema: dict | None,
    schema_policy: SchemaPolicy = SchemaPolicy.WARN,
) -> Step:
    state_before = deepcopy(board.read_state())
    resolution = planned.resolution.model_copy(deep=True)
    schema_rejections = 0
    if state_schema and resolution.state_delta:
        validation = enforce_state_delta(resolution.state_delta, state_schema, schema_policy)
        resolution.state_delta = validation.sanitized_delta
        resolution.validation_warnings = validation.warnings
        schema_rejections = len(validation.rejected_fields)
        if validation.warnings:
            logger.warning(
                "state_delta.validation",
                step=planned.step_number,
                warnings=validation.warnings,
                rejected=validation.rejected_fields,
            )

    for proposal in planned.proposals:
        board.save_proposal(proposal, planned.step_number)
    for critique in planned.critiques:
        board.save_critique(critique, planned.step_number)
    board.save_resolution(resolution, planned.step_number)
    state_after = board.apply_resolution(resolution, planned.step_number)

    step = Step(
        step_number=planned.step_number,
        proposals=planned.proposals,
        critiques=planned.critiques,
        resolution=resolution,
        state_before=state_before,
        state_after=state_after,
        token_usage=planned.token_usage,
        execution_mode=StepExecutionMode.BATCHED,
        batch_start_step=batch_start_step,
        quality=StepQuality(
            expected_proposals=planned.expected_proposals,
            parsed_proposals=len(planned.proposals),
            dropped_proposals=max(0, planned.expected_proposals - len(planned.proposals)),
            schema_warnings=len(resolution.validation_warnings),
            schema_rejections=schema_rejections,
        ),
    )
    board.save_step(step)
    return step


def _build_parse_repair_prompt(original_prompt: str, role_name: str, bad_output: str) -> str:
    snippet = bad_output.strip()[:400]
    return (
        f"{original_prompt}\n\n"
        f"## Format Repair Required\n"
        f"Your previous {role_name} response could not be parsed as valid JSON matching the "
        f"required schema.\n"
        f"Previous invalid excerpt:\n{snippet}\n\n"
        f"Respond with ONLY a single valid JSON object matching the exact schema requested above. "
        f"Do not include markdown fences or explanatory prose."
    )


async def _retry_parse_if_needed(
    *,
    parsed: Any,
    result: AgentInvocationResult | None,
    agent: Any,
    prompt: str,
    parse_fn: Any,
    scenario: Scenario,
    board: Board,
    step_num: int,
    timeout: int,
    agent_semaphore: asyncio.Semaphore | None,
    step_temperature: float,
    token_calls: list[AgentCallTokens],
    system_prompt: str | None = None,
) -> tuple[Any, int]:
    """Retry bounded times when embedded-mode agent output fails JSON/schema parsing."""
    if (
        parsed is not None
        or scenario.max_parse_retries <= 0
        or scenario.board_access != BoardAccessMode.EMBEDDED
        or result is None
        or not result.output
    ):
        return parsed, 0

    retries_used = 0
    last_output = result.output
    for attempt in range(1, scenario.max_parse_retries + 1):
        retries_used += 1
        logger.warning(
            "agent.parse_retry",
            agent=agent.name,
            role=agent.role.value,
            step=step_num,
            attempt=attempt,
        )
        repair_prompt = _build_parse_repair_prompt(prompt, agent.role.value, last_output)
        retry_result = await _invoke_and_collect(
            agent,
            board.workspace,
            step_num,
            repair_prompt,
            timeout,
            agent_semaphore,
            scenario.max_concurrent_agents,
            temperature=min(step_temperature, 0.3),
            system_prompt=system_prompt,
        )
        _collect_tokens_from_result(retry_result, agent.role.value, token_calls)
        retry_output = retry_result.output if retry_result else None
        parsed = parse_fn(retry_output)
        if parsed is not None:
            logger.info(
                "agent.parse_retry_succeeded",
                agent=agent.name,
                step=step_num,
                attempt=attempt,
            )
            return parsed, retries_used
        if not retry_output:
            break
        last_output = retry_output
    return None, retries_used


async def _resolve_and_apply_step(
    *,
    scenario: Scenario,
    board: Board,
    step_num: int,
    timeout: int,
    state_before: dict,
    current_state: dict,
    narrative_text: str,
    wildcard_dict: dict | None,
    proposals: list[Proposal],
    expected_proposals: int,
    parse_retries: int,
    constraint_evaluators: list[Any],
    resolvers: list[Any],
    token_calls: list[AgentCallTokens],
    agent_semaphore: asyncio.Semaphore | None,
    max_steps: int,
    step_temperature: float,
    state_schema: dict | None,
    step_kind: str,
) -> Step:
    """Run conflict-gated evaluation/resolution, enforce state schema, and persist Step."""
    rules = scenario.rules
    max_concurrent = scenario.max_concurrent_agents
    is_review_step = (
        scenario.review_interval == 1
        or (step_num % scenario.review_interval == 0)
        or (step_num == max_steps - 1)
    )

    # Adaptive review: override if state change exceeds threshold
    if scenario.review_threshold is not None and not is_review_step:
        magnitude = board.get_state_delta_magnitude(state_before)
        if magnitude is not None and magnitude > scenario.review_threshold:
            logger.info(
                "step.adaptive_review_triggered",
                step=step_num,
                magnitude=round(magnitude, 4),
                threshold=scenario.review_threshold,
            )
            is_review_step = True

    conflicts = detect_conflicts(proposals)
    critiques: list[Critique] = []
    resolution: Resolution | None = None
    used_fallback = False
    schema_warnings_count = 0
    schema_rejections_count = 0

    async def _invoke_resolver(resolver_agent: Any, include_critiques: bool) -> Resolution | None:
        nonlocal parse_retries
        logger.debug(f"{step_kind}.resolve_start", step=step_num)
        t_res = time.monotonic()
        ctx_kwargs: dict[str, Any] = {
            "state": current_state,
            "narrative": narrative_text,
            "wildcard": wildcard_dict,
            "proposals": [p.model_dump() for p in proposals],
            "conflicts": conflicts,
        }
        if include_critiques:
            ctx_kwargs["critiques"] = [c.model_dump() for c in critiques]
        resolver_kwargs = prompt_context(scenario.board_access, **ctx_kwargs)
        sys_prompt, prompt = _build_step_prompts(
            scenario, resolver_agent, step_num, rules, **resolver_kwargs
        )
        resolver_result = await _invoke_and_collect(
            resolver_agent,
            board.workspace,
            step_num,
            prompt,
            timeout,
            agent_semaphore,
            max_concurrent,
            temperature=step_temperature,
            system_prompt=sys_prompt,
        )
        _collect_tokens_from_result(resolver_result, resolver_agent.role.value, token_calls)
        resolver_output = resolver_result.output if resolver_result else None
        parsed_res = parse_resolution_result(
            scenario.board_access,
            resolver_output,
            board.workspace,
            step_num,
        )
        parsed_res, res_retries = await _retry_parse_if_needed(
            parsed=parsed_res,
            result=resolver_result,
            agent=resolver_agent,
            prompt=prompt,
            parse_fn=lambda out: parse_resolution_result(
                scenario.board_access, out, board.workspace, step_num
            ),
            scenario=scenario,
            board=board,
            step_num=step_num,
            timeout=timeout,
            agent_semaphore=agent_semaphore,
            step_temperature=step_temperature,
            token_calls=token_calls,
            system_prompt=sys_prompt,
        )
        parse_retries += res_retries
        logger.debug(
            f"{step_kind}.resolve_done",
            step=step_num,
            duration_s=round(time.monotonic() - t_res, 3),
        )
        return parsed_res

    def _validate_resolution(res: Resolution) -> None:
        nonlocal schema_warnings_count, schema_rejections_count
        if state_schema and res.state_delta:
            validation = enforce_state_delta(res.state_delta, state_schema, scenario.schema_policy)
            res.state_delta = validation.sanitized_delta
            if validation.warnings:
                logger.warning(
                    "state_delta.validation",
                    step=step_num,
                    warnings=validation.warnings,
                    rejected=validation.rejected_fields,
                )
                res.validation_warnings = validation.warnings
            schema_warnings_count = len(validation.warnings)
            schema_rejections_count = len(validation.rejected_fields)

    if is_review_step:
        # PATH C: Full review — constraint evaluator (if defined) then resolver
        if constraint_evaluators:
            proposals_dicts = [p.model_dump() for p in proposals]
            ce_kwargs = prompt_context(
                scenario.board_access,
                state=current_state,
                narrative=narrative_text,
                wildcard=wildcard_dict,
                proposals=proposals_dicts,
            )

            logger.debug(
                f"{step_kind}.evaluate_start",
                step=step_num,
                n_evaluators=len(constraint_evaluators),
            )
            t1 = time.monotonic()

            ce_results: dict[str, AgentInvocationResult | None] = {}
            ce_prompts: dict[str, tuple[str | None, str]] = {}

            async def _run_constraint_evaluator(c):
                sys_prompt, prompt = _build_step_prompts(scenario, c, step_num, rules, **ce_kwargs)
                ce_prompts[c.name] = (sys_prompt, prompt)
                result = await _invoke_and_collect(
                    c,
                    board.workspace,
                    step_num,
                    prompt,
                    timeout,
                    agent_semaphore,
                    max_concurrent,
                    temperature=step_temperature,
                    system_prompt=sys_prompt,
                )
                ce_results[c.name] = result

            try:
                async with asyncio.TaskGroup() as tg:
                    for c in constraint_evaluators:
                        tg.create_task(_run_constraint_evaluator(c))
            except ExceptionGroup as eg:
                for exc in eg.exceptions:
                    logger.error(
                        f"{step_kind}.evaluate.unhandled_failure",
                        step=step_num,
                        error=str(exc),
                    )
            logger.debug(
                f"{step_kind}.evaluate_done",
                step=step_num,
                duration_s=round(time.monotonic() - t1, 3),
            )

            for c in constraint_evaluators:
                result = ce_results.get(c.name)
                _collect_tokens_from_result(result, c.role.value, token_calls)
                output = result.output if result else None
                cr = parse_critique_result(
                    scenario.board_access,
                    output,
                    board.workspace,
                    c.name,
                    step_num,
                )
                ce_sys, ce_usr = ce_prompts.get(c.name, (None, ""))
                cr, ce_retries = await _retry_parse_if_needed(
                    parsed=cr,
                    result=result,
                    agent=c,
                    prompt=ce_usr,
                    parse_fn=lambda out, _name=c.name: parse_critique_result(
                        scenario.board_access, out, board.workspace, _name, step_num
                    ),
                    scenario=scenario,
                    board=board,
                    step_num=step_num,
                    timeout=timeout,
                    agent_semaphore=agent_semaphore,
                    step_temperature=step_temperature,
                    token_calls=token_calls,
                    system_prompt=ce_sys,
                )
                parse_retries += ce_retries
                if cr:
                    critiques.append(cr)
                    board.save_critique(cr, step_num)

        if resolvers:
            resolution = await _invoke_resolver(resolvers[0], include_critiques=True)

        if resolution is None:
            resolution = _fallback_resolution(proposals)
            used_fallback = bool(resolvers)

        _validate_resolution(resolution)
        board.save_resolution(resolution, step_num)
        state_after = board.apply_resolution(resolution, step_num)
        board.set_last_review_state(state_after)

    elif conflicts:
        # PATH B: Conflicts detected — resolver only (no constraint evaluator)
        logger.info(
            "step.conflict_resolution",
            step=step_num,
            n_conflicts=len(conflicts),
            fields=[c.field for c in conflicts],
        )

        if resolvers:
            resolution = await _invoke_resolver(resolvers[0], include_critiques=False)

        if resolution is None:
            resolution = _fallback_resolution(proposals)
            used_fallback = bool(resolvers)

        _validate_resolution(resolution)
        board.save_resolution(resolution, step_num)
        state_after = board.apply_resolution(resolution, step_num)

    else:
        # PATH A: No conflicts, not a review step — auto-merge
        next_review_step = ((step_num // scenario.review_interval) + 1) * scenario.review_interval
        logger.debug(
            "step.auto_merge",
            step=step_num,
            n_proposals=len(proposals),
            next_review_step=next_review_step,
        )

        merged_delta: dict[str, Any] = {}
        for p in proposals:
            expanded = _expand_dotted_keys(p.proposed_changes)
            _deep_merge(merged_delta, expanded)

        if state_schema and merged_delta:
            validation = enforce_state_delta(merged_delta, state_schema, scenario.schema_policy)
            merged_delta = validation.sanitized_delta
            schema_warnings_count = len(validation.warnings)
            schema_rejections_count = len(validation.rejected_fields)
            if validation.warnings:
                logger.warning(
                    "state_delta.validation",
                    step=step_num,
                    warnings=validation.warnings,
                    rejected=validation.rejected_fields,
                )

        merged_state = deepcopy(state_before)
        _deep_merge(merged_state, merged_delta)
        board.write_state(merged_state)
        board.snapshot_state(step_num + 1)

        label = "entity" if step_kind == "entity_step" else "actor"
        narrative = (
            f"Step {step_num}: Auto-merged {len(proposals)} {label} proposals "
            f"(review scheduled at step {next_review_step})."
        )
        board._append_narrative(narrative, step_num)
        state_after = merged_state

    quality = StepQuality(
        expected_proposals=expected_proposals,
        parsed_proposals=len(proposals),
        dropped_proposals=max(0, expected_proposals - len(proposals)),
        parse_retries=parse_retries,
        fallback_resolution=used_fallback,
        schema_warnings=schema_warnings_count,
        schema_rejections=schema_rejections_count,
    )

    step = Step(
        step_number=step_num,
        proposals=proposals,
        critiques=critiques,
        resolution=resolution,
        state_before=state_before,
        state_after=state_after,
        token_usage=_build_step_token_usage(token_calls),
        quality=quality,
    )
    board.save_step(step)
    return step


async def _run_flat_step(
    scenario: Scenario,
    board: Board,
    step_num: int,
    timeout: int,
    state_before: dict,
    trajectory_id: int = 0,
    agent_semaphore: asyncio.Semaphore | None = None,
    max_steps: int = 1,
    state_schema: dict | None = None,
) -> Step:
    actors = [a for a in scenario.agents if a.role == AgentRole.ACTOR]
    constraint_evaluators = [a for a in scenario.agents if a.role == AgentRole.CONSTRAINT_EVALUATOR]
    resolvers = [a for a in scenario.agents if a.role == AgentRole.RESOLVER]

    max_concurrent = scenario.max_concurrent_agents
    rules = scenario.rules
    step_temperature = _compute_temperature(scenario, step_num, max_steps)

    current_state = board.read_state()
    narrative_text = _read_narrative(board)
    wildcard_dict = _read_wildcard_dict(board, step_num)

    embed_kwargs = prompt_context(
        scenario.board_access,
        state=current_state,
        narrative=narrative_text,
        wildcard=wildcard_dict,
    )
    logger.debug(
        "flat_step.propose_start", step=step_num, n_actors=len(actors), temperature=step_temperature
    )
    t0 = time.monotonic()

    token_calls: list[AgentCallTokens] = []
    actor_results: dict[str, AgentInvocationResult | None] = {}
    actor_prompts: dict[str, tuple[str | None, str]] = {}

    async def _run_actor(a):
        sys_prompt, prompt = _build_step_prompts(
            scenario,
            a,
            step_num,
            rules,
            trajectory_id=trajectory_id,
            diversity_lenses=scenario.diversity_lenses,
            **embed_kwargs,
        )
        actor_prompts[a.name] = (sys_prompt, prompt)
        result = await _invoke_and_collect(
            a,
            board.workspace,
            step_num,
            prompt,
            timeout,
            agent_semaphore,
            max_concurrent,
            temperature=step_temperature,
            system_prompt=sys_prompt,
        )
        actor_results[a.name] = result

    try:
        async with asyncio.TaskGroup() as tg:
            for a in actors:
                tg.create_task(_run_actor(a))
    except ExceptionGroup as eg:
        for exc in eg.exceptions:
            logger.error("flat_step.propose.unhandled_failure", step=step_num, error=str(exc))
    logger.debug(
        "flat_step.propose_done", step=step_num, duration_s=round(time.monotonic() - t0, 3)
    )

    proposals: list[Proposal] = []
    parse_retries = 0
    for a in actors:
        result = actor_results.get(a.name)
        _collect_tokens_from_result(result, a.role.value, token_calls)
        output = result.output if result else None
        p = parse_proposal_result(
            scenario.board_access,
            output,
            board.workspace,
            a.name,
            step_num,
        )
        a_sys, a_usr = actor_prompts.get(a.name, (None, ""))
        p, retries = await _retry_parse_if_needed(
            parsed=p,
            result=result,
            agent=a,
            prompt=a_usr,
            parse_fn=lambda out, _name=a.name: parse_proposal_result(
                scenario.board_access, out, board.workspace, _name, step_num
            ),
            scenario=scenario,
            board=board,
            step_num=step_num,
            timeout=timeout,
            agent_semaphore=agent_semaphore,
            step_temperature=step_temperature,
            token_calls=token_calls,
            system_prompt=a_sys,
        )
        parse_retries += retries
        if p:
            proposals.append(p)
            board.save_proposal(p, step_num)

    return await _resolve_and_apply_step(
        scenario=scenario,
        board=board,
        step_num=step_num,
        timeout=timeout,
        state_before=state_before,
        current_state=current_state,
        narrative_text=narrative_text,
        wildcard_dict=wildcard_dict,
        proposals=proposals,
        expected_proposals=len(actors),
        parse_retries=parse_retries,
        constraint_evaluators=constraint_evaluators,
        resolvers=resolvers,
        token_calls=token_calls,
        agent_semaphore=agent_semaphore,
        max_steps=max_steps,
        step_temperature=step_temperature,
        state_schema=state_schema,
        step_kind="flat_step",
    )


async def _run_entity_step(
    scenario: Scenario,
    board: Board,
    step_num: int,
    timeout: int,
    state_before: dict,
    trajectory_id: int = 0,
    agent_semaphore: asyncio.Semaphore | None = None,
    state_schema: dict | None = None,
    max_steps: int = 1,
) -> Step:
    rules = scenario.rules
    max_concurrent = scenario.max_concurrent_agents
    step_temperature = _compute_temperature(scenario, step_num, max_steps)
    proposals: list[Proposal] = []
    parse_retries = 0
    token_calls: list[AgentCallTokens] = []

    force_entities = [e for e in scenario.entities if e.type == TrajectoryType.FORCE]
    pop_entities = [e for e in scenario.entities if e.type == TrajectoryType.POPULATION]
    ce_entities = [e for e in scenario.entities if e.type == TrajectoryType.CONSTRAINT_EVALUATOR]
    resolver_entities = [e for e in scenario.entities if e.type == TrajectoryType.RESOLVER]

    logger.debug(
        "entity_step.order",
        step=step_num,
        n_forces=len(force_entities),
        n_populations=len(pop_entities),
        n_constraint_evaluators=len(ce_entities),
        n_resolvers=len(resolver_entities),
    )

    current_state = board.read_state()
    narrative_text = _read_narrative(board)
    wildcard_dict = _read_wildcard_dict(board, step_num)
    embed_kwargs = prompt_context(
        scenario.board_access,
        state=current_state,
        narrative=narrative_text,
        wildcard=wildcard_dict,
    )
    # Phase 1: Forces propose world-level changes
    force_agents = [a for e in force_entities for a in e.agents]
    if force_agents:
        logger.debug("entity_step.forces_start", step=step_num, n_agents=len(force_agents))
        t0 = time.monotonic()
        force_results: dict[str, AgentInvocationResult | None] = {}
        force_prompts: dict[str, tuple[str | None, str]] = {}

        async def _run_force(a):
            sys_prompt, prompt = _build_step_prompts(
                scenario,
                a,
                step_num,
                rules,
                trajectory_id=trajectory_id,
                diversity_lenses=scenario.diversity_lenses,
                **embed_kwargs,
            )
            force_prompts[a.name] = (sys_prompt, prompt)
            result = await _invoke_and_collect(
                a,
                board.workspace,
                step_num,
                prompt,
                timeout,
                agent_semaphore,
                max_concurrent,
                temperature=step_temperature,
                system_prompt=sys_prompt,
            )
            force_results[a.name] = result

        try:
            async with asyncio.TaskGroup() as tg:
                for a in force_agents:
                    tg.create_task(_run_force(a))
        except ExceptionGroup as eg:
            for exc in eg.exceptions:
                logger.error(
                    "entity_step.forces.unhandled_failure",
                    step=step_num,
                    error=str(exc),
                )
        logger.debug(
            "entity_step.forces_done",
            step=step_num,
            duration_s=round(time.monotonic() - t0, 3),
        )
        for a in force_agents:
            result = force_results.get(a.name)
            _collect_tokens_from_result(result, a.role.value, token_calls)
            output = result.output if result else None
            p = parse_proposal_result(
                scenario.board_access,
                output,
                board.workspace,
                a.name,
                step_num,
            )
            f_sys, f_usr = force_prompts.get(a.name, (None, ""))
            p, retries = await _retry_parse_if_needed(
                parsed=p,
                result=result,
                agent=a,
                prompt=f_usr,
                parse_fn=lambda out, _name=a.name: parse_proposal_result(
                    scenario.board_access, out, board.workspace, _name, step_num
                ),
                scenario=scenario,
                board=board,
                step_num=step_num,
                timeout=timeout,
                agent_semaphore=agent_semaphore,
                step_temperature=step_temperature,
                token_calls=token_calls,
                system_prompt=f_sys,
            )
            parse_retries += retries
            if p:
                proposals.append(p)
                board.save_proposal(p, step_num)

    # Phase 2: Populations propose their changes (in parallel)
    current_state = board.read_state()
    entity_interaction: dict[str, str] = {}
    for entity in pop_entities:
        ctx = build_interaction_context(entity, scenario.entities, current_state, step_num)
        for a in entity.agents:
            entity_interaction[a.name] = ctx

    embed_kwargs = prompt_context(
        scenario.board_access,
        state=current_state,
        narrative=narrative_text,
        wildcard=wildcard_dict,
    )

    pop_agents = [a for e in pop_entities for a in e.agents]
    if pop_agents:
        logger.debug("entity_step.populations_start", step=step_num, n_agents=len(pop_agents))
        t1 = time.monotonic()
        pop_results: dict[str, AgentInvocationResult | None] = {}
        pop_prompts: dict[str, tuple[str | None, str]] = {}

        async def _run_pop(a):
            sys_prompt, prompt = _build_step_prompts(
                scenario,
                a,
                step_num,
                rules,
                interaction_context=entity_interaction.get(a.name, ""),
                trajectory_id=trajectory_id,
                diversity_lenses=scenario.diversity_lenses,
                **embed_kwargs,
            )
            pop_prompts[a.name] = (sys_prompt, prompt)
            result = await _invoke_and_collect(
                a,
                board.workspace,
                step_num,
                prompt,
                timeout,
                agent_semaphore,
                max_concurrent,
                temperature=step_temperature,
                system_prompt=sys_prompt,
            )
            pop_results[a.name] = result

        try:
            async with asyncio.TaskGroup() as tg:
                for a in pop_agents:
                    tg.create_task(_run_pop(a))
        except ExceptionGroup as eg:
            for exc in eg.exceptions:
                logger.error(
                    "entity_step.populations.unhandled_failure",
                    step=step_num,
                    error=str(exc),
                )
        logger.debug(
            "entity_step.populations_done",
            step=step_num,
            duration_s=round(time.monotonic() - t1, 3),
        )
        for a in pop_agents:
            result = pop_results.get(a.name)
            _collect_tokens_from_result(result, a.role.value, token_calls)
            output = result.output if result else None
            p = parse_proposal_result(
                scenario.board_access,
                output,
                board.workspace,
                a.name,
                step_num,
            )
            p_sys, p_usr = pop_prompts.get(a.name, (None, ""))
            p, retries = await _retry_parse_if_needed(
                parsed=p,
                result=result,
                agent=a,
                prompt=p_usr,
                parse_fn=lambda out, _name=a.name: parse_proposal_result(
                    scenario.board_access, out, board.workspace, _name, step_num
                ),
                scenario=scenario,
                board=board,
                step_num=step_num,
                timeout=timeout,
                agent_semaphore=agent_semaphore,
                step_temperature=step_temperature,
                token_calls=token_calls,
                system_prompt=p_sys,
            )
            parse_retries += retries
            if p:
                proposals.append(p)
                board.save_proposal(p, step_num)

    # Phase 3: Conflict-gated evaluation and resolution
    ce_agents = [a for e in ce_entities for a in e.agents]
    resolver_agents = [
        a for e in resolver_entities for a in e.agents if a.role == AgentRole.RESOLVER
    ]
    return await _resolve_and_apply_step(
        scenario=scenario,
        board=board,
        step_num=step_num,
        timeout=timeout,
        state_before=state_before,
        current_state=current_state,
        narrative_text=narrative_text,
        wildcard_dict=wildcard_dict,
        proposals=proposals,
        expected_proposals=len(force_agents) + len(pop_agents),
        parse_retries=parse_retries,
        constraint_evaluators=ce_agents,
        resolvers=resolver_agents,
        token_calls=token_calls,
        agent_semaphore=agent_semaphore,
        max_steps=max_steps,
        step_temperature=step_temperature,
        state_schema=state_schema,
        step_kind="entity_step",
    )


def _fallback_resolution(proposals: list) -> Resolution:
    merged: dict = {}
    reasoning_parts = []
    for p in proposals:
        _deep_merge(merged, p.proposed_changes)
        reasoning_parts.append(f"{p.agent}: {p.reasoning}")

    return Resolution(
        state_delta=merged,
        narrative="Changes applied from all proposals without resolver arbitration.",
        reasoning="\n".join(reasoning_parts),
    )
