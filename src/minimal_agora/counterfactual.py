"""Paired counterfactual experiment engine for minimal-agora.

Runs paired control vs. treatment trajectories under identical external
wildcard shocks and per-pair RNG seeds (Common Random Numbers), then computes
paired outcome-rate deltas with Wilson 95% CIs, paired bootstrap 95% CIs,
exact two-sided McNemar p-values, and Holm-Bonferroni adjustment.
"""

from __future__ import annotations

import asyncio
import json
import random
import shutil
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from minimal_agora.analysis import aggregate_outcomes, save_artifacts, save_report
from minimal_agora.board import Board, apply_state_impact
from minimal_agora.compare_dashboard import generate_comparison_dashboard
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
    WildcardEvent,
)
from minimal_agora.runner import run_batch
from minimal_agora.runs_index import generate_runs_index
from minimal_agora.scenario_diff import diff_scenarios
from minimal_agora.stats_utils import (
    bootstrap_mean_ci,
    exact_mcnemar_two_sided,
    fisher_exact_two_sided,
    holm_bonferroni_adjust,
    wilson_ci,
)
from minimal_agora.sweep import _md_cell, apply_scenario_overrides, parse_sweep_value
from minimal_agora.termination import classify_outcome, roll_wildcard


def parse_treat_specs(treat_args: list[str]) -> dict[str, Any]:
    """Parse ``--treat key=val`` arguments into an ordered treatment override dict."""
    if not treat_args:
        raise ValueError("At least one --treat key=val specification is required")
    overrides: dict[str, Any] = {}
    for spec in treat_args:
        if "=" not in spec:
            raise ValueError(f"Invalid --treat spec {spec!r}; expected key=val")
        key, raw_val = spec.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"Empty parameter key in --treat spec {spec!r}")
        if key in overrides:
            raise ValueError(f"Duplicate --treat parameter key: {key!r}")
        if not raw_val.strip():
            raise ValueError(f"Empty value for treatment parameter {key!r}")
        overrides[key] = parse_sweep_value(raw_val)
    return overrides


def _run_paired_mock_arm(
    scenario: Scenario,
    run_dir: Path,
    *,
    pair_seeds: list[int],
    shared_wildcards: list[list[WildcardEvent | None]],
    treatment_overrides: dict[str, Any],
    arm_name: str,
) -> list[Trajectory]:
    """Run a deterministic mock arm using shared per-pair seeds and external wildcard shocks."""
    max_steps = int(scenario.termination.get("max_steps", scenario.step_budget))
    actors = [a.name for a in scenario.agents if a.role == AgentRole.ACTOR]
    if not actors and scenario.entities:
        actors = [a.name for e in scenario.entities for a in e.agents if a.role == AgentRole.ACTOR]
    if not actors:
        actors = ["actor_a", "actor_b"]

    # Deterministic treatment drift bias (0.0 for control arm)
    bias = 0.0
    for k, v in treatment_overrides.items():
        if isinstance(v, bool):
            bias += 0.14 if v else -0.08
        elif isinstance(v, (int, float)):
            bias += ((float(v) % 3.0) - 0.5) * 0.08
        elif isinstance(v, str):
            bias += ((sum(ord(c) for c in k + v) % 5) - 2) * 0.04

    model_label = "mock-cached" if scenario.prompt_caching else "mock-uncached"
    trajectories: list[Trajectory] = []

    def _walk_and_step(
        obj: dict[str, Any],
        target_delta: dict[str, Any],
        step_rng: random.Random,
        prefix: str = "",
    ) -> None:
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                _walk_and_step(v, target_delta, step_rng, path)
            elif isinstance(v, bool):
                draw = step_rng.random()
                if not v and draw < max(0.02, min(0.45, 0.08 + bias)):
                    target_delta[path] = True
            elif isinstance(v, int):
                target_delta[path] = v + step_rng.randint(-1, 3)
            elif isinstance(v, float):
                target_delta[path] = round(v + step_rng.uniform(-0.08, 0.14) + bias * 0.3, 3)

    for tid, pair_seed in enumerate(pair_seeds):
        rng = random.Random(pair_seed)
        ws = run_dir / f"trajectory_{tid:03d}"
        for sub in ["board", "proposals", "critiques", "resolutions", "history"]:
            (ws / sub).mkdir(parents=True, exist_ok=True)

        state = deepcopy(scenario.initial_state)
        board = Board(ws)
        board.write_state(state)
        board.narrative_path.write_text(f"# Paired Counterfactual ({arm_name}) T{tid}\n")
        board.scenario_path.write_text(
            f"Arm: {arm_name}\nPair seed: {pair_seed}\nOverrides: {json.dumps(treatment_overrides)}\n"
        )
        board.snapshot_state(0)

        steps: list[Step] = []
        pair_wcs = shared_wildcards[tid]
        for step_num in range(max_steps):
            wc = pair_wcs[step_num] if step_num < len(pair_wcs) else None
            if wc is not None:
                board.write_wildcard(wc, step_num)
                if wc.state_impact:
                    apply_state_impact(state, wc.state_impact)
                    board.write_state(state)
            else:
                board.clear_wildcard(step_num)

            state_before = deepcopy(state)
            delta: dict[str, Any] = {}
            _walk_and_step(state, delta, rng)

            proposals = [
                Proposal(
                    agent=actor_name,
                    role=AgentRole.ACTOR,
                    proposed_changes=delta,
                    reasoning=f"Paired {arm_name} step {step_num} (seed {pair_seed}).",
                    confidence=round(rng.uniform(0.65, 0.92), 2),
                )
                for actor_name in actors[:3]
            ]
            for p in proposals:
                board.save_proposal(p, step_num)

            resolution = Resolution(
                state_delta=delta,
                narrative=(
                    f"Step {step_num + 1}: {arm_name} T{tid} updated {len(delta)} fields"
                    + (f" after wildcard {wc.name}." if wc else ".")
                ),
                reasoning="Paired mock resolution.",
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
                "arm": arm_name,
                "pair_seed": pair_seed,
                "treatment_overrides": treatment_overrides,
                "quality": _aggregate_trajectory_quality(steps),
            },
            total_tokens=_aggregate_trajectory_tokens(steps),
        )
        (ws / "trajectory.json").write_text(traj.model_dump_json(indent=2), encoding="utf-8")
        trajectories.append(traj)

    return trajectories


def compute_paired_counterfactual_stats(
    control_trajectories: list[Trajectory],
    treatment_trajectories: list[Trajectory],
    *,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute paired outcome deltas, Wilson/paired bootstrap 95% CIs, and exact McNemar p-values."""
    ctrl_by_id = {t.trajectory_id: t for t in control_trajectories}
    trt_by_id = {t.trajectory_id: t for t in treatment_trajectories}
    paired_ids = sorted(set(ctrl_by_id) & set(trt_by_id))
    n_pairs = len(paired_ids)
    if n_pairs == 0:
        return {
            "n_pairs": 0,
            "alpha": alpha,
            "outcomes": {},
            "any_significant": False,
        }

    ctrl_outcomes = [
        o.classification if (o := ctrl_by_id[tid].outcome) is not None else "unclassified"
        for tid in paired_ids
    ]
    trt_outcomes = [
        o.classification if (o := trt_by_id[tid].outcome) is not None else "unclassified"
        for tid in paired_ids
    ]
    all_classes = sorted(set(ctrl_outcomes) | set(trt_outcomes))

    raw_rows: dict[str, dict[str, Any]] = {}
    raw_p_values: list[float] = []
    for idx, cls in enumerate(all_classes):
        c_bin = [1 if o == cls else 0 for o in ctrl_outcomes]
        t_bin = [1 if o == cls else 0 for o in trt_outcomes]
        diffs = [float(t - c) for c, t in zip(c_bin, t_bin, strict=True)]

        c_cnt = sum(c_bin)
        t_cnt = sum(t_bin)
        both = sum(1 for c, t in zip(c_bin, t_bin, strict=True) if c == 1 and t == 1)
        gained = sum(1 for c, t in zip(c_bin, t_bin, strict=True) if c == 0 and t == 1)
        lost = sum(1 for c, t in zip(c_bin, t_bin, strict=True) if c == 1 and t == 0)
        neither = n_pairs - both - gained - lost

        c_rate = round(c_cnt / n_pairs, 4)
        t_rate = round(t_cnt / n_pairs, 4)
        delta = round((t_cnt - c_cnt) / n_pairs, 4)
        paired_p = exact_mcnemar_two_sided(gained, lost)
        fisher_p = fisher_exact_two_sided(c_cnt, n_pairs, t_cnt, n_pairs)
        raw_p_values.append(paired_p)

        raw_rows[cls] = {
            "control_count": c_cnt,
            "control_rate": c_rate,
            "control_ci_95": list(wilson_ci(c_cnt, n_pairs)),
            "treatment_count": t_cnt,
            "treatment_rate": t_rate,
            "treatment_ci_95": list(wilson_ci(t_cnt, n_pairs)),
            "rate_delta": delta,
            "paired_delta_ci_95": list(bootstrap_mean_ci(diffs, seed=seed + idx)),
            "pairs": {
                "both_present": both,
                "treatment_gained": gained,
                "treatment_lost": lost,
                "neither": neither,
            },
            "paired_p_value": paired_p,
            "paired_p_adjusted": paired_p,
            "fisher_p_value": fisher_p,
            "significant": False,
        }

    adjusted_ps = holm_bonferroni_adjust(raw_p_values)
    for cls, adj_p in zip(all_classes, adjusted_ps, strict=True):
        raw_rows[cls]["paired_p_adjusted"] = adj_p
        raw_rows[cls]["significant"] = adj_p < alpha

    return {
        "n_pairs": n_pairs,
        "alpha": alpha,
        "outcomes": raw_rows,
        "any_significant": any(r["significant"] for r in raw_rows.values()),
    }


def _format_counterfactual_markdown(summary: dict[str, Any]) -> str:
    stats = summary["paired_stats"]
    treat_str = ", ".join(f"`{k}={v}`" for k, v in summary["treatment_overrides"].items())
    mode_str = "mock (offline deterministic)" if summary["mock"] else "live LLM"
    lines = [
        f"# Paired Counterfactual Report: `{summary['scenario']}`",
        "",
        f"- **Generated:** {summary['generated_at']}",
        f"- **Treatment Overrides:** {treat_str}",
        f"- **Paired Trajectories:** {stats['n_pairs']} (seed `{summary['seed']}`, shared external wildcard shocks)",
        f"- **Execution Mode:** {mode_str}",
        "",
        "## Paired Outcome Deltas (Control vs. Treatment)",
        "",
        "| Outcome | Control (95% Wilson CI) | Treatment (95% Wilson CI) | Delta (95% Paired CI) | Gained / Lost | Exact McNemar p (Holm) | Sig? |",
        "|---|---|---|---|---:|---:|---|",
    ]
    for cls, r in stats["outcomes"].items():
        c_ci = r["control_ci_95"]
        t_ci = r["treatment_ci_95"]
        d_ci = r["paired_delta_ci_95"]
        p_info = r["pairs"]
        sig_txt = "significant *" if r["significant"] else "n.s."
        lines.append(
            f"| `{_md_cell(cls.replace('_', ' '))}` "
            f"| {r['control_rate']:.0%} [{c_ci[0]:.0%}–{c_ci[1]:.0%}] "
            f"| {r['treatment_rate']:.0%} [{t_ci[0]:.0%}–{t_ci[1]:.0%}] "
            f"| {r['rate_delta']:+.0%} [{d_ci[0]:+.0%}, {d_ci[1]:+.0%}] "
            f"| +{p_info['treatment_gained']} / -{p_info['treatment_lost']} "
            f"| {r['paired_p_adjusted']:.4f} | {sig_txt} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_paired_counterfactual(
    scenario: Scenario,
    treatment_overrides: dict[str, Any],
    output_dir: Path,
    *,
    n_trajectories: int | None = None,
    steps: int | None = None,
    concurrency: int = 2,
    agent_timeout: int = 300,
    mock: bool = False,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Execute paired control vs. treatment trajectories under identical wildcard shocks/seeds."""
    if not treatment_overrides:
        raise ValueError("At least one treatment override is required")
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    if agent_timeout < 1:
        raise ValueError(f"agent_timeout must be >= 1, got {agent_timeout}")
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")

    control_data = scenario.model_dump()
    if n_trajectories is not None:
        if n_trajectories < 1:
            raise ValueError(f"n_trajectories must be >= 1, got {n_trajectories}")
        control_data["n_trajectories"] = int(n_trajectories)
    if steps is not None:
        if steps < 1:
            raise ValueError(f"steps must be >= 1, got {steps}")
        control_data["step_budget"] = int(steps)
        term = dict(control_data.get("termination") or {})
        term["max_steps"] = int(steps)
        control_data["termination"] = term

    control_scenario = Scenario.model_validate(control_data)
    if control_scenario.resampling is not None:
        raise ValueError(
            "Paired counterfactuals are not supported with particle resampling "
            "because resampling breaks trajectory-ID pairing"
        )
    treatment_scenario = apply_scenario_overrides(control_scenario, treatment_overrides)
    if treatment_scenario.resampling is not None:
        raise ValueError(
            "Paired counterfactuals are not supported with particle resampling "
            "because resampling breaks trajectory-ID pairing"
        )

    config_diff = diff_scenarios(
        control_scenario,
        treatment_scenario,
        label_a="control",
        label_b="treatment",
    )
    effective_mock_overrides = treatment_overrides if config_diff["has_changes"] else {}

    cf_dir = Path(output_dir)
    if cf_dir.is_symlink():
        raise ValueError(f"Refusing to write counterfactual into symlink directory: {cf_dir}")
    cf_dir.mkdir(parents=True, exist_ok=True)
    cf_resolved = cf_dir.resolve()

    control_dir = cf_dir / "control"
    treatment_dir = cf_dir / "treatment"
    comp_path = cf_dir / "comparison_dashboard.html"
    report_md_path = cf_dir / "counterfactual_report.md"
    summary_json_path = cf_dir / "counterfactual_summary.json"
    index_path = cf_dir / "index.html"

    # Validate ALL target dirs and output files before any destructive cleanup
    for target in (
        control_dir,
        treatment_dir,
        comp_path,
        report_md_path,
        summary_json_path,
        index_path,
    ):
        if target.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink path: {target}")
        if target.exists() and not target.resolve().is_relative_to(cf_resolved):
            raise ValueError(f"Target path escapes output directory: {target}")

    for arm_dir in (control_dir, treatment_dir):
        if arm_dir.exists():
            shutil.rmtree(arm_dir)
        arm_dir.mkdir(parents=True, exist_ok=True)

    (control_dir / "scenario.yaml").write_text(
        yaml.dump(
            control_scenario.model_dump(mode="json"), default_flow_style=False, sort_keys=False
        ),
        encoding="utf-8",
    )
    (treatment_dir / "scenario.yaml").write_text(
        yaml.dump(
            treatment_scenario.model_dump(mode="json"), default_flow_style=False, sort_keys=False
        ),
        encoding="utf-8",
    )

    n_traj = control_scenario.n_trajectories
    max_steps = int(control_scenario.termination.get("max_steps", control_scenario.step_budget))
    pair_seeds = [seed + tid * 101 for tid in range(n_traj)]

    if mock:
        # Pre-roll identical external wildcard shocks for each pair under the shared pair seed
        shared_wildcards: list[list[WildcardEvent | None]] = []
        for pair_seed in pair_seeds:
            wc_rng = random.Random(pair_seed)
            pair_wcs: list[WildcardEvent | None] = []
            for step_num in range(max_steps):
                if control_scenario.wildcards_enabled and control_scenario.wildcards:
                    wc = roll_wildcard(
                        control_scenario.wildcards,
                        max_steps,
                        control_scenario.initial_state,
                        step_num=step_num,
                        warmup=control_scenario.wildcard_warmup,
                        rng=wc_rng,
                    )
                else:
                    wc = None
                pair_wcs.append(wc)
            shared_wildcards.append(pair_wcs)

        control_trajs = _run_paired_mock_arm(
            control_scenario,
            control_dir,
            pair_seeds=pair_seeds,
            shared_wildcards=shared_wildcards,
            treatment_overrides={},
            arm_name="control",
        )
        treatment_trajs = _run_paired_mock_arm(
            treatment_scenario,
            treatment_dir,
            pair_seeds=pair_seeds,
            shared_wildcards=shared_wildcards,
            treatment_overrides=effective_mock_overrides,
            arm_name="treatment",
        )
    else:
        control_trajs = asyncio.run(
            run_batch(control_scenario, control_dir, concurrency, agent_timeout, seed=seed)
        )
        treatment_trajs = asyncio.run(
            run_batch(treatment_scenario, treatment_dir, concurrency, agent_timeout, seed=seed)
        )

    if not control_trajs or not treatment_trajs:
        raise RuntimeError("Paired counterfactual failed: one or both arms produced 0 trajectories")

    for arm_scen, arm_dir, arm_trajs in (
        (control_scenario, control_dir, control_trajs),
        (treatment_scenario, treatment_dir, treatment_trajs),
    ):
        question = arm_scen.outcome.question if arm_scen.outcome else ""
        agg = aggregate_outcomes(arm_trajs, question)
        save_report(agg, arm_dir)
        save_artifacts(arm_trajs, arm_dir)

    generate_static_dashboard(control_dir)
    generate_static_dashboard(treatment_dir)

    paired_stats = compute_paired_counterfactual_stats(
        control_trajs,
        treatment_trajs,
        alpha=alpha,
        seed=seed,
    )
    if paired_stats["n_pairs"] == 0:
        raise RuntimeError(
            "Paired counterfactual failed: no overlapping trajectory IDs between control and treatment"
        )

    generate_comparison_dashboard([control_dir, treatment_dir], output_path=comp_path, alpha=alpha)
    generate_runs_index(cf_dir, output_path=index_path, generate_briefs=True)

    summary: dict[str, Any] = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "scenario": control_scenario.name,
        "output_dir": str(cf_dir),
        "mock": mock,
        "seed": seed,
        "treatment_overrides": treatment_overrides,
        "paired_stats": paired_stats,
        "config_diff": config_diff,
        "control_dir": str(control_dir),
        "treatment_dir": str(treatment_dir),
        "comparison_dashboard": str(comp_path),
        "counterfactual_report": str(report_md_path),
        "counterfactual_summary": str(summary_json_path),
        "runs_index": str(index_path),
    }
    summary_json_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    report_md_path.write_text(_format_counterfactual_markdown(summary), encoding="utf-8")
    return summary
