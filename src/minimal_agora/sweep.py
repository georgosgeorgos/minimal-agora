"""Parameter Sweep & Sensitivity Analysis engine for minimal-agora.

Runs a Cartesian grid of scenario parameter variations (live LLM or zero-key
``--mock`` mode), computes outcome sensitivity and cost/cache efficiency across
parameter values, and generates a unified Comparison Dashboard + Runs Hub.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import math
import random
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from minimal_agora.analysis import aggregate_outcomes, save_artifacts, save_report
from minimal_agora.board import Board
from minimal_agora.compare_dashboard import (
    collect_experiment_comparison,
    generate_comparison_dashboard,
)
from minimal_agora.dashboard import generate_static_dashboard
from minimal_agora.loop import _aggregate_trajectory_quality, _aggregate_trajectory_tokens
from minimal_agora.models import (
    AgentCallTokens,
    AgentRole,
    Proposal,
    Resolution,
    Scenario,
    Step,
    StepQuality,
    StepTokenUsage,
    Trajectory,
    TrajectoryOutcome,
)
from minimal_agora.runner import run_batch, run_particle_filter
from minimal_agora.runs_index import generate_runs_index
from minimal_agora.termination import classify_outcome


def parse_sweep_value(raw: str) -> Any:
    """Parse a CLI sweep value string into bool, int, float, or str."""
    text = raw.strip()
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        parsed_float = float(text)
    except ValueError:
        return text
    if not math.isfinite(parsed_float):
        raise ValueError(f"Non-finite float value not allowed: {raw!r}")
    return parsed_float


def parse_vary_specs(vary_args: list[str]) -> dict[str, list[Any]]:
    """Parse ``--vary key=v1,v2`` arguments into an ordered parameter grid."""
    if not vary_args:
        raise ValueError("At least one --vary key=v1,v2 specification is required")

    grid: dict[str, list[Any]] = {}
    for spec in vary_args:
        if "=" not in spec:
            raise ValueError(f"Invalid --vary spec {spec!r}; expected key=v1,v2")
        key, raw_vals = spec.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"Empty parameter key in --vary spec {spec!r}")
        if key in grid:
            raise ValueError(f"Duplicate --vary parameter key: {key!r}")
        vals = [parse_sweep_value(v) for v in raw_vals.split(",") if v.strip()]
        if not vals:
            raise ValueError(f"No values provided for parameter {key!r}")
        grid[key] = vals
    return grid


def _sanitize_slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", text).strip("-") or "val"


def apply_scenario_overrides(scenario: Scenario, overrides: dict[str, Any]) -> Scenario:
    """Return a validated copy of ``scenario`` with dotted or top-level overrides applied."""
    data = scenario.model_dump()
    for key, value in overrides.items():
        if "." in key:
            parts = key.split(".")
            if any(not p for p in parts):
                raise ValueError(f"Invalid dotted override path: {key!r}")
            cur: Any = data
            for part in parts[:-1]:
                if not isinstance(cur, dict):
                    raise TypeError(f"Cannot traverse non-dict path at {part!r} in {key!r}")
                if part not in cur:
                    cur[part] = {}
                elif not isinstance(cur[part], dict):
                    raise TypeError(f"Cannot traverse non-dict path at {part!r} in {key!r}")
                cur = cur[part]
            cur[parts[-1]] = value
        else:
            if key not in Scenario.model_fields:
                raise ValueError(f"Unknown scenario field: {key!r}")
            data[key] = value
    return Scenario.model_validate(data)


def _run_mock_grid_point(
    scenario: Scenario,
    run_dir: Path,
    *,
    overrides: dict[str, Any],
    seed: int,
) -> list[Trajectory]:
    """Execute a fast, zero-key deterministic mock simulation respecting scenario overrides."""
    rng = random.Random(seed)
    max_steps = int(scenario.termination.get("max_steps", scenario.step_budget))
    n_traj = scenario.n_trajectories
    actors = [a.name for a in scenario.agents if a.role == AgentRole.ACTOR]
    if not actors and scenario.entities:
        actors = [a.name for e in scenario.entities for a in e.agents if a.role == AgentRole.ACTOR]
    if not actors:
        actors = ["actor_a", "actor_b"]

    # Derive subtle deterministic drift bias from numeric/bool overrides so sensitivity is real
    bias = 0.0
    for k, v in overrides.items():
        if isinstance(v, bool):
            bias += 0.08 if v else -0.04
        elif isinstance(v, (int, float)):
            bias += (float(v) % 3.0) * 0.03
        elif isinstance(v, str):
            bias += (sum(ord(c) for c in k + v) % 5) * 0.015

    trajectories: list[Trajectory] = []
    model_label = "mock-cached" if scenario.prompt_caching else "mock-uncached"

    for tid in range(n_traj):
        ws = run_dir / f"trajectory_{tid:03d}"
        for sub in ["board", "proposals", "critiques", "resolutions", "history"]:
            (ws / sub).mkdir(parents=True, exist_ok=True)

        state = deepcopy(scenario.initial_state)
        board = Board(ws)
        board.write_state(state)
        board.narrative_path.write_text(f"# Sweep Run: {run_dir.name}\n")
        board.scenario_path.write_text(f"Overrides: {json.dumps(overrides)}\n")
        board.snapshot_state(0)

        steps: list[Step] = []
        for step_num in range(max_steps):
            state_before = deepcopy(state)
            delta: dict[str, Any] = {}

            # Mutate leaf numeric/bool fields deterministically with override-dependent drift
            def _walk_and_step(
                obj: dict[str, Any], target_delta: dict[str, Any], prefix: str = ""
            ) -> None:
                for k, v in obj.items():
                    path = f"{prefix}.{k}" if prefix else k
                    if isinstance(v, dict):
                        _walk_and_step(v, target_delta, path)
                    elif isinstance(v, bool):
                        if not v and rng.random() < max(0.02, min(0.35, 0.06 + bias)):
                            target_delta[path] = True
                    elif isinstance(v, int):
                        target_delta[path] = v + rng.randint(-1, 3)
                    elif isinstance(v, float):
                        target_delta[path] = round(v + rng.uniform(-0.08, 0.14) + bias * 0.25, 3)

            _walk_and_step(state, delta)

            proposals = [
                Proposal(
                    agent=actor_name,
                    role=AgentRole.ACTOR,
                    proposed_changes=delta,
                    reasoning=f"Simulated sweep step {step_num} under {overrides}.",
                    confidence=round(rng.uniform(0.65, 0.92), 2),
                )
                for actor_name in actors[:3]
            ]
            for p in proposals:
                board.save_proposal(p, step_num)

            resolution = Resolution(
                state_delta=delta,
                narrative=f"Step {step_num + 1}: Sweep trajectory {tid} evolved ({len(delta)} fields updated).",
                reasoning="Mock sweep resolution.",
            )
            board.save_resolution(resolution, step_num)
            state = board.apply_resolution(resolution, step_num)

            calls = [
                AgentCallTokens(
                    role="actor",
                    input_tokens=600,
                    output_tokens=140,
                    model=model_label,
                    cache_read_tokens=320 if (scenario.prompt_caching and step_num > 0) else 0,
                )
                for _ in proposals
            ]
            token_usage = StepTokenUsage(
                agent_calls=calls,
                total_input_tokens=sum(c.input_tokens for c in calls),
                total_output_tokens=sum(c.output_tokens for c in calls),
            )
            step_obj = Step(
                step_number=step_num,
                proposals=proposals,
                resolution=resolution,
                state_before=state_before,
                state_after=deepcopy(state),
                token_usage=token_usage,
                quality=StepQuality(
                    expected_proposals=len(proposals),
                    parsed_proposals=len(proposals),
                    dropped_proposals=0,
                ),
            )
            board.save_step(step_obj)
            steps.append(step_obj)

        classification = classify_outcome(state, scenario)
        traj = Trajectory(
            scenario_name=scenario.name,
            trajectory_id=tid,
            steps=steps,
            outcome=TrajectoryOutcome(
                classification=classification,
                final_step=max(0, len(steps) - 1),
                final_state=deepcopy(state),
            ),
            metadata={
                "sweep_overrides": overrides,
                "quality": _aggregate_trajectory_quality(steps),
            },
            total_tokens=_aggregate_trajectory_tokens(steps),
        )
        (ws / "trajectory.json").write_text(traj.model_dump_json(indent=2))
        trajectories.append(traj)

    return trajectories


def compute_sweep_sensitivity(
    grid_results: list[dict[str, Any]],
    param_names: list[str],
) -> dict[str, Any]:
    """Compute per-parameter outcome sensitivity (rate swing) and cost/cache efficiency."""
    if not grid_results:
        return {
            "all_outcomes": [],
            "parameters": {},
            "most_sensitive_parameter": None,
        }
    all_outcomes = sorted({cls for r in grid_results for cls in r["outcomes"]})
    by_param: dict[str, dict[str, Any]] = {}

    for param in param_names:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in grid_results:
            val_key = str(r["overrides"].get(param))
            grouped.setdefault(val_key, []).append(r)

        value_stats: dict[str, dict[str, Any]] = {}
        for val_key, runs in grouped.items():
            n_runs = len(runs)
            mean_outcomes = {
                cls: round(
                    sum(run["outcomes"].get(cls, {}).get("rate", 0.0) for run in runs) / n_runs, 4
                )
                for cls in all_outcomes
            }
            mean_cost = round(sum(run["estimated_cost_usd"] for run in runs) / n_runs, 4)
            mean_cache = round(sum(run["cache_hit_rate"] for run in runs) / n_runs, 4)
            value_stats[val_key] = {
                "n_grid_points": n_runs,
                "outcome_rates": mean_outcomes,
                "mean_cost_usd": mean_cost,
                "mean_cache_hit_rate": mean_cache,
            }

        outcome_swings: dict[str, float] = {}
        for cls in all_outcomes:
            rates = [vs["outcome_rates"][cls] for vs in value_stats.values()]
            outcome_swings[cls] = round(max(rates) - min(rates), 4) if rates else 0.0

        max_swing = max(outcome_swings.values()) if outcome_swings else 0.0
        by_param[param] = {
            "values": value_stats,
            "outcome_swings": outcome_swings,
            "max_outcome_swing": round(max_swing, 4),
        }

    ranked_params = sorted(
        by_param.items(),
        key=lambda kv: (-kv[1]["max_outcome_swing"], kv[0]),
    )
    return {
        "all_outcomes": all_outcomes,
        "parameters": by_param,
        "most_sensitive_parameter": ranked_params[0][0] if ranked_params else None,
    }


def _format_sweep_markdown(summary: dict[str, Any]) -> str:
    lines = [
        f"# Parameter Sweep Summary: `{summary['scenario']}`",
        "",
        f"- **Grid Points:** {len(summary['runs'])}",
        f"- **Parameters Varied:** {', '.join(f'`{k}`' for k in summary['grid'])}",
    ]
    top_param = summary["sensitivity"].get("most_sensitive_parameter")
    if top_param:
        swing = summary["sensitivity"]["parameters"][top_param]["max_outcome_swing"]
        lines.append(
            f"- **Most Sensitive Parameter:** `{top_param}` (max outcome swing: **{swing:.1%}**)"
        )
    lines.extend(["", "## Grid Results", ""])
    lines.append("| Run | Overrides | Leading Outcome | Est. Cost | Cache Hit |")
    lines.append("|---|---|---|---:|---:|")
    for r in summary["runs"]:
        ov = ", ".join(f"{k}={v}" for k, v in r["overrides"].items())
        lead = f"{r['leading_outcome'].replace('_', ' ')} ({r['leading_rate']:.0%})"
        lines.append(
            f"| `{r['name']}` | `{ov}` | {lead} | ${r['estimated_cost_usd']:.4f} | {r['cache_hit_rate']:.0%} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_parameter_sweep(
    scenario: Scenario,
    vary_specs: dict[str, list[Any]],
    output_dir: Path,
    *,
    concurrency: int = 2,
    agent_timeout: int = 300,
    mock: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Execute a parameter sweep grid and generate Comparison Dashboard + Runs Hub."""
    sweep_dir = Path(output_dir)
    sweep_dir.mkdir(parents=True, exist_ok=True)

    param_names = list(vary_specs.keys())
    combinations = list(itertools.product(*(vary_specs[k] for k in param_names)))

    run_dirs: list[Path] = []
    grid_results: list[dict[str, Any]] = []

    for idx, combo in enumerate(combinations):
        overrides = dict(zip(param_names, combo, strict=True))
        slug_parts = [
            f"{_sanitize_slug(k.split('.')[-1])}-{_sanitize_slug(str(v))}"
            for k, v in overrides.items()
        ]
        run_name = f"sweep_{idx:02d}_{'_'.join(slug_parts)}"
        run_dir = sweep_dir / run_name

        varied_scenario = apply_scenario_overrides(scenario, overrides)
        if mock:
            trajectories = _run_mock_grid_point(
                varied_scenario,
                run_dir,
                overrides=overrides,
                seed=seed + idx * 17,
            )
        elif varied_scenario.resampling:
            trajectories = asyncio.run(
                run_particle_filter(varied_scenario, run_dir, concurrency, agent_timeout)
            )
        else:
            trajectories = asyncio.run(
                run_batch(varied_scenario, run_dir, concurrency, agent_timeout)
            )

        question = varied_scenario.outcome.question if varied_scenario.outcome else ""
        agg = aggregate_outcomes(trajectories, question)
        save_report(agg, run_dir)
        save_artifacts(trajectories, run_dir)
        generate_static_dashboard(run_dir)

        total_in = sum((t.total_tokens or {}).get("total_input_tokens", 0) for t in trajectories)
        total_cache = sum(
            (t.total_tokens or {}).get("total_cache_read_tokens", 0) for t in trajectories
        )
        est_cost = sum((t.total_tokens or {}).get("estimated_cost_usd", 0.0) for t in trajectories)
        outcomes_map = {
            k: {"count": v, "rate": round(v / max(1, len(trajectories)), 4)}
            for k, v in sorted(agg.outcomes.items(), key=lambda kv: (-kv[1], kv[0]))
        }
        lead_name, lead_info = (
            next(iter(outcomes_map.items()))
            if outcomes_map
            else ("unclassified", {"count": 0, "rate": 0.0})
        )

        run_dirs.append(run_dir)
        grid_results.append(
            {
                "name": run_name,
                "run_dir": str(run_dir),
                "overrides": overrides,
                "n_trajectories": len(trajectories),
                "outcomes": outcomes_map,
                "leading_outcome": lead_name,
                "leading_rate": lead_info["rate"],
                "estimated_cost_usd": round(est_cost, 4),
                "cache_hit_rate": round(total_cache / total_in, 4) if total_in else 0.0,
            }
        )

    sensitivity = compute_sweep_sensitivity(grid_results, param_names)

    comparison_path: Path | None = None
    comparison_highlights: dict[str, Any] = {}
    if len(run_dirs) >= 2:
        comparison_path = generate_comparison_dashboard(
            run_dirs,
            output_path=sweep_dir / "comparison_dashboard.html",
        )
        comparison_highlights = collect_experiment_comparison(run_dirs).get("highlights", {})

    index_path = sweep_dir / "index.html"
    summary: dict[str, Any] = {
        "scenario": scenario.name,
        "sweep_dir": str(sweep_dir),
        "mock": mock,
        "grid": vary_specs,
        "runs": grid_results,
        "sensitivity": sensitivity,
        "comparison_highlights": comparison_highlights,
        "comparison_dashboard": str(comparison_path) if comparison_path else None,
        "runs_index": str(index_path),
    }
    (sweep_dir / "sweep_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    (sweep_dir / "sweep_summary.md").write_text(_format_sweep_markdown(summary))
    generate_runs_index(sweep_dir, output_path=index_path, generate_briefs=True)
    return summary
