"""Static scenario validator and pre-flight cost/token estimator for minimal-agora."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from minimal_agora.loop import estimate_token_cost
from minimal_agora.models import AgentRole, Scenario, SimMode, TrajectoryType
from minimal_agora.scenario import load_scenario
from minimal_agora.schema import infer_schema


@dataclass
class ValidationIssue:
    severity: Literal["error", "warning"]
    category: str
    message: str


@dataclass
class CostEstimate:
    model: str
    estimated_calls: int
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cache_read_tokens: int
    uncached_cost_usd: float
    cached_cost_usd: float
    cache_savings_usd: float
    cache_savings_pct: float


@dataclass
class ScenarioValidationReport:
    valid: bool
    scenario_name: str
    mode: str
    n_trajectories: int
    step_budget: int
    n_actors: int
    n_evaluators: int
    n_resolvers: int
    n_state_fields: int
    prompt_caching: bool
    schema_policy: str
    issues: list[ValidationIssue] = field(default_factory=list)
    cost_estimates: list[CostEstimate] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _merged_initial_state(scenario: Scenario) -> dict[str, Any]:
    state: dict[str, Any] = json.loads(json.dumps(scenario.initial_state))
    for entity in scenario.entities:
        if entity.state_prefix and entity.initial_state:
            parts = entity.state_prefix.split(".")
            cur = state
            for part in parts[:-1]:
                if part not in cur or not isinstance(cur[part], dict):
                    cur[part] = {}
                cur = cur[part]
            cur[parts[-1]] = json.loads(json.dumps(entity.initial_state))
    return state


def estimate_scenario_cost(
    scenario: Scenario,
    model: str = "claude-sonnet-4-20250514",
) -> CostEstimate:
    """Estimate pre-flight LLM calls, tokens, and USD cost with/without prompt caching."""
    max_steps = int(scenario.termination.get("max_steps", scenario.step_budget))
    n_traj = max(1, scenario.n_trajectories)

    if scenario.entities:
        actors = [
            a
            for e in scenario.entities
            if e.type in (TrajectoryType.FORCE, TrajectoryType.POPULATION)
            for a in e.agents
        ]
        evaluators = [
            a
            for e in scenario.entities
            if e.type == TrajectoryType.CONSTRAINT_EVALUATOR
            for a in e.agents
        ]
        resolvers = [
            a
            for e in scenario.entities
            if e.type == TrajectoryType.RESOLVER
            for a in e.agents
            if a.role == AgentRole.RESOLVER
        ]
    else:
        actors = [a for a in scenario.agents if a.role == AgentRole.ACTOR]
        evaluators = [a for a in scenario.agents if a.role == AgentRole.CONSTRAINT_EVALUATOR]
        resolvers = [a for a in scenario.agents if a.role == AgentRole.RESOLVER]

    # Account for step batching or adaptive step skipping
    if scenario.step_batching is not None:
        reasoned_steps = max(
            1,
            (max_steps + scenario.step_batching.batch_size - 1)
            // scenario.step_batching.batch_size,
        )
        review_steps = reasoned_steps
        conflict_steps = 0
    elif scenario.adaptive_steps is not None:
        interval = scenario.adaptive_steps.reasoning_interval
        reasoned_steps = max(2, (max_steps + interval - 1) // interval + 1)
        review_steps = max(
            1, (reasoned_steps + scenario.review_interval - 1) // scenario.review_interval
        )
        conflict_steps = int((reasoned_steps - review_steps) * 0.35)
    else:
        reasoned_steps = max_steps
        review_steps = (
            max_steps
            if scenario.review_interval == 1
            else max(1, (max_steps + scenario.review_interval - 1) // scenario.review_interval)
        )
        conflict_steps = int((reasoned_steps - review_steps) * 0.35)

    n_actors = len(actors)
    n_evals = len(evaluators)
    n_res = min(len(resolvers), 1)

    actor_calls = n_traj * reasoned_steps * n_actors
    eval_calls = n_traj * review_steps * n_evals
    resolver_calls = n_traj * (review_steps + conflict_steps) * n_res

    resampling_calls = 0
    if scenario.resampling is not None and n_traj > scenario.resampling.min_particles:
        n_resamp_events = max(0, (max_steps - 1) // scenario.resampling.interval)
        resampling_calls = n_traj * n_resamp_events

    total_calls = actor_calls + eval_calls + resolver_calls + resampling_calls

    # Estimate static (cacheable) vs dynamic token sizes from actual scenario content
    rules_chars = sum(len(r.name) + len(r.description) + 12 for r in scenario.rules)
    avg_perspective_chars = sum(
        len(a.perspective) for a in (actors + evaluators + resolvers)
    ) // max(1, len(actors) + len(evaluators) + len(resolvers))
    state_chars = len(json.dumps(_merged_initial_state(scenario)))
    narrative_tokens = min(scenario.narrative_window or 20, max_steps) * 45

    static_prefix_tokens = max(120, (rules_chars + avg_perspective_chars) // 4 + 80)
    actor_dyn_tokens = max(180, state_chars // 4 + narrative_tokens + 140)
    eval_dyn_tokens = actor_dyn_tokens + n_actors * 140
    res_dyn_tokens = eval_dyn_tokens + n_evals * 120

    total_input = (
        actor_calls * (static_prefix_tokens + actor_dyn_tokens)
        + eval_calls * (static_prefix_tokens + eval_dyn_tokens)
        + resolver_calls * (static_prefix_tokens + res_dyn_tokens)
        + resampling_calls * (actor_dyn_tokens + 220)
    )
    total_output = (
        actor_calls * 180 + eval_calls * 160 + resolver_calls * 260 + resampling_calls * 120
    )

    # Prompt caching reuses the static system prefix on all calls after step 0
    if scenario.prompt_caching and reasoned_steps > 1:
        warm_ratio = (reasoned_steps - 1) / reasoned_steps
        cached_calls = actor_calls + eval_calls + resolver_calls
        cache_read_tokens = int(cached_calls * static_prefix_tokens * warm_ratio)
    else:
        cache_read_tokens = 0

    uncached_cost = estimate_token_cost(total_input, total_output, model, cache_read_tokens=0)
    cached_cost = estimate_token_cost(
        total_input, total_output, model, cache_read_tokens=cache_read_tokens
    )
    savings = max(0.0, uncached_cost - cached_cost)
    savings_pct = (savings / uncached_cost * 100.0) if uncached_cost > 0 else 0.0

    return CostEstimate(
        model=model,
        estimated_calls=total_calls,
        estimated_input_tokens=total_input,
        estimated_output_tokens=total_output,
        estimated_cache_read_tokens=cache_read_tokens,
        uncached_cost_usd=round(uncached_cost, 4),
        cached_cost_usd=round(cached_cost, 4),
        cache_savings_usd=round(savings, 4),
        cache_savings_pct=round(savings_pct, 1),
    )


def validate_scenario(
    scenario: Scenario,
    *,
    models: list[str] | None = None,
) -> ScenarioValidationReport:
    """Run static semantic checks and pre-flight cost estimation on a loaded Scenario."""
    issues: list[ValidationIssue] = []

    if scenario.n_trajectories < 1:
        issues.append(ValidationIssue("error", "config", "n_trajectories must be >= 1"))
    if scenario.step_budget < 1:
        issues.append(ValidationIssue("error", "config", "step_budget must be >= 1"))
    max_steps = scenario.termination.get("max_steps")
    if max_steps is not None and (not isinstance(max_steps, int) or max_steps < 1):
        issues.append(ValidationIssue("error", "termination", "termination.max_steps must be >= 1"))

    # Actors & entities checks
    if scenario.mode == SimMode.POPULATION or scenario.entities:
        pop_entities = [e for e in scenario.entities if e.type == TrajectoryType.POPULATION]
        force_entities = [e for e in scenario.entities if e.type == TrajectoryType.FORCE]
        eval_entities = [
            e for e in scenario.entities if e.type == TrajectoryType.CONSTRAINT_EVALUATOR
        ]
        res_entities = [e for e in scenario.entities if e.type == TrajectoryType.RESOLVER]

        if not scenario.entities:
            issues.append(
                ValidationIssue("error", "entities", "Population mode requires at least one entity")
            )
        elif not pop_entities:
            issues.append(
                ValidationIssue(
                    "error", "entities", "Population mode requires at least one population entity"
                )
            )

        entity_names = {e.name for e in scenario.entities}
        all_agents = []
        for e in scenario.entities:
            if not e.agents:
                issues.append(
                    ValidationIssue("error", "entities", f"Entity '{e.name}' has no agents")
                )
            all_agents.extend(e.agents)
            for target in e.can_interact_with:
                if target not in entity_names:
                    issues.append(
                        ValidationIssue(
                            "warning",
                            "entities",
                            f"Entity '{e.name}' references unknown neighbor '{target}'",
                        )
                    )

        n_actors = sum(len(e.agents) for e in pop_entities + force_entities)
        n_evaluators = sum(len(e.agents) for e in eval_entities)
        n_resolvers = sum(1 for e in res_entities for a in e.agents if a.role == AgentRole.RESOLVER)
    else:
        all_agents = list(scenario.agents)
        n_actors = sum(1 for a in all_agents if a.role == AgentRole.ACTOR)
        n_evaluators = sum(1 for a in all_agents if a.role == AgentRole.CONSTRAINT_EVALUATOR)
        n_resolvers = sum(1 for a in all_agents if a.role == AgentRole.RESOLVER)
        if n_actors == 0:
            issues.append(
                ValidationIssue("error", "agents", "Scenario must define at least one actor agent")
            )

    seen_names: set[str] = set()
    for a in all_agents:
        if a.name in seen_names:
            issues.append(ValidationIssue("warning", "agents", f"Duplicate agent name '{a.name}'"))
        seen_names.add(a.name)

    if n_actors > 1 and n_resolvers == 0:
        issues.append(
            ValidationIssue(
                "warning",
                "agents",
                "Multiple actors defined without a resolver; conflicts will fall back to deep merge",
            )
        )
    if n_evaluators == 0 and scenario.review_interval == 1:
        issues.append(
            ValidationIssue(
                "warning",
                "agents",
                "No constraint_evaluator defined; review steps will skip plausibility checks",
            )
        )

    # State schema & field reference checks
    merged_state = _merged_initial_state(scenario)
    schema = infer_schema(merged_state)
    if not schema:
        issues.append(
            ValidationIssue("warning", "schema", "initial_state has no leaf fields to track")
        )

    for cond in scenario.termination.get("conditions", []):
        f_path = cond.get("field", "")
        if f_path and f_path not in schema:
            issues.append(
                ValidationIssue(
                    "warning",
                    "termination",
                    f"Termination field '{f_path}' not found in initial_state",
                )
            )

    if scenario.fitness is not None:
        fm = scenario.fitness.metric
        if fm not in schema:
            issues.append(
                ValidationIssue(
                    "warning", "fitness", f"Fitness metric '{fm}' not found in initial_state"
                )
            )
        elif schema[fm].get("type") not in ("int", "float"):
            issues.append(
                ValidationIssue(
                    "warning",
                    "fitness",
                    f"Fitness metric '{fm}' is {schema[fm].get('type')}, expected numeric",
                )
            )

    if scenario.outcome is not None:
        has_default = False
        seen_classes: set[str] = set()
        for oc in scenario.outcome.classifier:
            if oc.name in seen_classes:
                issues.append(
                    ValidationIssue(
                        "warning", "outcome", f"Duplicate outcome class name '{oc.name}'"
                    )
                )
            seen_classes.add(oc.name)
            if oc.default:
                has_default = True
            if oc.condition and oc.condition.field not in schema:
                issues.append(
                    ValidationIssue(
                        "warning",
                        "outcome",
                        f"Outcome '{oc.name}' references field '{oc.condition.field}' not in initial_state",
                    )
                )
        if not has_default:
            issues.append(
                ValidationIssue(
                    "warning",
                    "outcome",
                    "Outcome classifier has no default: true fallback class",
                )
            )

    # Wildcard checks
    if scenario.wildcards_enabled and not scenario.wildcards:
        issues.append(
            ValidationIssue(
                "warning", "wildcards", "wildcards_enabled is true but no wildcards are defined"
            )
        )
    elif not scenario.wildcards_enabled and scenario.wildcards:
        issues.append(
            ValidationIssue(
                "warning",
                "wildcards",
                f"{len(scenario.wildcards)} wildcards defined but wildcards_enabled is false",
            )
        )
    for wc in scenario.wildcards:
        if wc.probability < 0:
            issues.append(
                ValidationIssue(
                    "error", "wildcards", f"Wildcard '{wc.name}' has negative probability"
                )
            )
        elif wc.probability == 0:
            issues.append(
                ValidationIssue(
                    "warning", "wildcards", f"Wildcard '{wc.name}' has 0 probability (never fires)"
                )
            )
        elif wc.probability > scenario.step_budget:
            issues.append(
                ValidationIssue(
                    "warning",
                    "wildcards",
                    f"Wildcard '{wc.name}' probability ({wc.probability}) exceeds step_budget ({scenario.step_budget})",
                )
            )
        for tc in wc.trigger_conditions:
            if tc.field not in schema:
                issues.append(
                    ValidationIssue(
                        "warning",
                        "wildcards",
                        f"Wildcard '{wc.name}' trigger field '{tc.field}' not in initial_state",
                    )
                )

    target_models = models or [
        "claude-sonnet-4-20250514",
        "openrouter/deepseek/deepseek-v4.1-flash",
    ]
    estimates = [estimate_scenario_cost(scenario, m) for m in target_models]

    has_errors = any(i.severity == "error" for i in issues)
    return ScenarioValidationReport(
        valid=not has_errors,
        scenario_name=scenario.name,
        mode=scenario.mode.value,
        n_trajectories=scenario.n_trajectories,
        step_budget=scenario.step_budget,
        n_actors=n_actors,
        n_evaluators=n_evaluators,
        n_resolvers=n_resolvers,
        n_state_fields=len(schema),
        prompt_caching=scenario.prompt_caching,
        schema_policy=scenario.schema_policy.value,
        issues=issues,
        cost_estimates=estimates,
    )


def validate_scenario_file(
    path: Path,
    *,
    models: list[str] | None = None,
) -> ScenarioValidationReport:
    """Load and statically validate a scenario YAML/JSON file."""
    scenario = load_scenario(path)
    return validate_scenario(scenario, models=models)
