"""Historical backtesting and proper scoring rules for minimal-agora.

Evaluates predicted outcome probability distributions against known ground-truth
historical outcomes using proper scoring rules:
- Multi-class Brier score: ``sum((p_c - y_c)^2)`` (0.0 = perfect, 2.0 = worst)
- Log-loss (cross-entropy): ``-ln(clip(p_actual, eps, 1 - eps))``
- Calibration error: per-case ``|p_actual - 1|`` and binned Expected Calibration Error (ECE)
"""

from __future__ import annotations

import asyncio
import json
import math
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from minimal_agora.analysis import aggregate_outcomes, save_artifacts, save_report
from minimal_agora.loop import CostBudgetTracker
from minimal_agora.models import Scenario
from minimal_agora.runner import run_batch, run_particle_filter
from minimal_agora.scenario_diff import _NoAliasSafeLoader
from minimal_agora.stats_utils import wilson_ci
from minimal_agora.sweep import (
    _md_cell,
    _run_mock_grid_point,
    _sanitize_slug,
    apply_scenario_overrides,
)
from minimal_agora.templates import TEMPLATE_NAMES, build_scenario_template

_LOG_LOSS_EPS = 1e-6


class BacktestCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    actual_outcome: str
    template: str | None = None
    scenario: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    n_trajectories: int | None = Field(default=None, ge=1)
    steps: int | None = Field(default=None, ge=1)
    notes: str = ""


class BacktestSuiteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    n_trajectories: int = Field(default=5, ge=1)
    steps: int = Field(default=6, ge=1)
    cases: list[BacktestCase] = Field(default_factory=list)


def score_prediction(
    predicted_probs: dict[str, float],
    actual_outcome: str,
    *,
    eps: float = _LOG_LOSS_EPS,
) -> dict[str, Any]:
    """Score a predicted outcome distribution against ``actual_outcome``."""
    if not (0.0 < eps < 0.5):
        raise ValueError(f"eps must be in (0, 0.5), got {eps}")

    for cls, val in predicted_probs.items():
        fv = float(val)
        if not math.isfinite(fv) or fv < 0.0 or fv > 1.0:
            raise ValueError(f"Invalid probability for {cls!r}: {val!r} (must be finite in [0, 1])")

    all_classes = set(predicted_probs.keys()) | {actual_outcome}
    probs: dict[str, float] = {cls: float(predicted_probs.get(cls, 0.0)) for cls in all_classes}
    p_actual = probs[actual_outcome]
    brier = sum((probs[cls] - (1.0 if cls == actual_outcome else 0.0)) ** 2 for cls in all_classes)
    p_clipped = max(eps, min(1.0 - eps, p_actual))
    log_loss = -math.log(p_clipped)

    if predicted_probs:
        top_outcome, top_prob = max(
            predicted_probs.items(),
            key=lambda kv: (float(kv[1]), kv[0]),
        )
    else:
        top_outcome, top_prob = "unclassified", 0.0

    hit = top_outcome == actual_outcome
    cal_error = abs(p_actual - 1.0)
    return {
        "actual_outcome": actual_outcome,
        "p_actual": round(p_actual, 4),
        "top_outcome": top_outcome,
        "top_prob": round(float(top_prob), 4),
        "top_hit": hit,
        "brier_score": round(brier, 4),
        "log_loss": round(log_loss, 4),
        "calibration_error": round(cal_error, 4),
    }


def compute_expected_calibration_error(
    case_scores: list[dict[str, Any]],
    *,
    n_bins: int = 5,
) -> float:
    """Compute weighted Expected Calibration Error (ECE) over top-class confidence vs accuracy."""
    if not case_scores or n_bins < 1:
        return 0.0
    bins: list[list[tuple[float, float]]] = [[] for _ in range(n_bins)]
    for item in case_scores:
        conf = max(0.0, min(1.0, float(item.get("top_prob", 0.0))))
        acc = 1.0 if item.get("top_hit") else 0.0
        idx = min(n_bins - 1, int(conf * n_bins))
        bins[idx].append((conf, acc))

    total = len(case_scores)
    ece = 0.0
    for bucket in bins:
        if not bucket:
            continue
        mean_conf = sum(c for c, _ in bucket) / len(bucket)
        mean_acc = sum(a for _, a in bucket) / len(bucket)
        ece += (len(bucket) / total) * abs(mean_conf - mean_acc)
    return round(ece, 4)


def load_backtest_config(path: Path) -> BacktestSuiteConfig:
    """Load and validate a backtest YAML/JSON suite configuration."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Backtest file not found: {p}")
    raw = yaml.load(p.read_text(encoding="utf-8"), Loader=_NoAliasSafeLoader)
    if not isinstance(raw, dict):
        raise TypeError("Backtest configuration must be a YAML/JSON mapping")
    cfg = BacktestSuiteConfig.model_validate(raw)
    if not cfg.cases:
        raise ValueError("Backtest configuration must define at least one case")
    seen: set[str] = set()
    for case in cfg.cases:
        if case.name in seen:
            raise ValueError(f"Duplicate backtest case name: {case.name!r}")
        seen.add(case.name)
        if bool(case.template) == bool(case.scenario):
            raise ValueError(
                f"Backtest case {case.name!r} must specify exactly one of 'template' or 'scenario'"
            )
        if case.template and case.template not in TEMPLATE_NAMES:
            raise ValueError(f"Unknown template {case.template!r} in backtest case {case.name!r}")
    return cfg


def _load_case_scenario(
    case: BacktestCase,
    *,
    base_dir: Path,
    default_n: int,
    default_steps: int,
) -> Scenario:
    if case.template is not None:
        cfg_dict = build_scenario_template(
            f"bt-{_sanitize_slug(case.name)}", template=case.template
        )
        scenario = Scenario.model_validate(cfg_dict)
    else:
        assert case.scenario is not None
        raw_path = Path(case.scenario)
        if raw_path.is_absolute():
            raise ValueError(
                f"Backtest case {case.name!r} scenario path must be relative: {case.scenario!r}"
            )
        base_resolved = base_dir.resolve()
        candidate = (base_resolved / raw_path).resolve()
        if not candidate.is_relative_to(base_resolved) or not candidate.is_file():
            raise ValueError(
                f"Backtest case {case.name!r} scenario not found inside {base_dir}: {case.scenario!r}"
            )
        raw_scen = yaml.load(candidate.read_text(encoding="utf-8"), Loader=_NoAliasSafeLoader)
        if not isinstance(raw_scen, dict):
            raise ValueError(f"Invalid scenario YAML in {candidate}")
        scenario = Scenario.model_validate(raw_scen)

    data = scenario.model_dump()
    n_traj = case.n_trajectories if case.n_trajectories is not None else default_n
    steps = case.steps if case.steps is not None else default_steps
    data["n_trajectories"] = int(n_traj)
    data["step_budget"] = int(steps)
    term = dict(data.get("termination") or {})
    term["max_steps"] = int(steps)
    data["termination"] = term
    base_scen = Scenario.model_validate(data)
    if case.overrides:
        return apply_scenario_overrides(base_scen, case.overrides)
    return base_scen


def _format_backtest_markdown(summary: dict[str, Any]) -> str:
    agg = summary["metrics"]
    mode_str = "mock (offline deterministic)" if summary["mock"] else "live LLM"
    lines = [
        f"# Historical Backtest Calibration Report: `{summary['name']}`",
        "",
        f"- **Generated:** {summary['generated_at']}",
        f"- **Execution Mode:** {mode_str}",
        f"- **Cases Evaluated:** {agg['n_cases']}",
        f"- **Mean Brier Score:** `{agg['mean_brier_score']:.4f}` (0.0 = perfect, lower is better)",
        f"- **Mean Log-Loss:** `{agg['mean_log_loss']:.4f}` (lower is better)",
        f"- **Expected Calibration Error (ECE):** `{agg['expected_calibration_error']:.4f}`",
        f"- **Top-1 Hit Rate:** {agg['top1_hit_rate']:.1%} ({agg['top1_hits']}/{agg['n_cases']})",
        "",
        "## Per-Case Calibration Scores",
        "",
        "| Case | Ground Truth | P(Actual) [95% Wilson CI] | Top Prediction | Brier | Log-Loss | Cal. Err |",
        "|---|---|---|---|---:|---:|---:|",
    ]
    for c in summary["cases"]:
        ci = c["actual_ci_95"]
        hit_mark = "✓" if c["top_hit"] else "✗"
        lines.append(
            f"| `{_md_cell(c['name'])}` "
            f"| `{_md_cell(c['actual_outcome'].replace('_', ' '))}` "
            f"| {c['p_actual']:.0%} [{ci[0]:.0%}–{ci[1]:.0%}] "
            f"| {hit_mark} `{_md_cell(c['top_outcome'].replace('_', ' '))}` ({c['top_prob']:.0%}) "
            f"| {c['brier_score']:.4f} | {c['log_loss']:.4f} | {c['calibration_error']:.4f} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_backtest_suite(
    backtest_path: Path,
    output_dir: Path | None = None,
    *,
    n_trajectories: int | None = None,
    steps: int | None = None,
    concurrency: int = 2,
    agent_timeout: int = 300,
    max_cost_usd: float | None = None,
    mock: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Run a historical backtest suite and score predicted vs. ground-truth outcomes."""
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    if agent_timeout < 1:
        raise ValueError(f"agent_timeout must be >= 1, got {agent_timeout}")
    if n_trajectories is not None and n_trajectories < 1:
        raise ValueError(f"n_trajectories must be >= 1, got {n_trajectories}")
    if steps is not None and steps < 1:
        raise ValueError(f"steps must be >= 1, got {steps}")

    bt_path = Path(backtest_path)
    suite = load_backtest_config(bt_path)
    default_n = n_trajectories if n_trajectories is not None else suite.n_trajectories
    default_steps = steps if steps is not None else suite.steps

    bt_dir = (
        Path(output_dir)
        if output_dir is not None
        else Path("runs") / f"backtest-{_sanitize_slug(suite.name)}"
    )
    if bt_dir.is_symlink():
        raise ValueError(f"Refusing to write backtest into symlink directory: {bt_dir}")
    bt_dir.mkdir(parents=True, exist_ok=True)
    bt_resolved = bt_dir.resolve()

    report_md_path = bt_dir / "backtest_report.md"
    summary_json_path = bt_dir / "backtest_summary.json"
    for out_file in (report_md_path, summary_json_path):
        if out_file.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink output file: {out_file}")

    budget_tracker = (
        CostBudgetTracker(max_cost_usd=max_cost_usd) if max_cost_usd is not None else None
    )

    # Pre-load and validate ALL case scenarios before any destructive directory cleanup
    prepared_cases: list[tuple[int, BacktestCase, Path, Scenario]] = []
    for idx, case in enumerate(suite.cases):
        case_slug = _sanitize_slug(case.name)
        case_dir = bt_dir / f"case_{idx:02d}_{case_slug}"
        if case_dir.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink directory: {case_dir}")
        if case_dir.exists() and not case_dir.resolve().is_relative_to(bt_resolved):
            raise ValueError(f"Case directory escapes output directory: {case_dir}")
        scenario = _load_case_scenario(
            case,
            base_dir=bt_path.parent,
            default_n=default_n,
            default_steps=default_steps,
        )
        prepared_cases.append((idx, case, case_dir, scenario))

    case_results: list[dict[str, Any]] = []
    for idx, case, case_dir, scenario in prepared_cases:
        if budget_tracker is not None and budget_tracker.is_exceeded:
            break
        if case_dir.exists():
            shutil.rmtree(case_dir)
        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "scenario.yaml").write_text(
            yaml.dump(scenario.model_dump(mode="json"), default_flow_style=False, sort_keys=False),
            encoding="utf-8",
        )

        if mock:
            trajectories = _run_mock_grid_point(
                scenario,
                case_dir,
                overrides={"case": case.name, **case.overrides},
                seed=seed + idx * 37,
            )
            if budget_tracker is not None:
                for t in trajectories:
                    budget_tracker.add_cost(
                        float((t.total_tokens or {}).get("estimated_cost_usd", 0.0))
                    )
        elif scenario.resampling:
            trajectories = asyncio.run(
                run_particle_filter(
                    scenario,
                    case_dir,
                    concurrency,
                    agent_timeout,
                    seed=seed + idx * 37,
                    budget=budget_tracker,
                )
            )
        else:
            trajectories = asyncio.run(
                run_batch(
                    scenario,
                    case_dir,
                    concurrency,
                    agent_timeout,
                    seed=seed + idx * 37,
                    budget=budget_tracker,
                )
            )

        if not trajectories:
            raise RuntimeError(f"Backtest case {case.name!r} produced 0 trajectories")

        question = scenario.outcome.question if scenario.outcome else ""
        agg = aggregate_outcomes(
            trajectories,
            question,
            budget_status=budget_tracker.to_dict() if budget_tracker else None,
        )
        save_report(agg, case_dir)
        save_artifacts(trajectories, case_dir)

        n_traj = len(trajectories)
        exact_probs = {cls: cnt / n_traj for cls, cnt in sorted(agg.outcomes.items())}
        predicted_probs = {cls: round(p, 4) for cls, p in exact_probs.items()}
        actual_count = int(agg.outcomes.get(case.actual_outcome, 0))
        scored = score_prediction(exact_probs, case.actual_outcome)
        case_results.append(
            {
                "name": case.name,
                "notes": case.notes,
                "run_dir": str(case_dir),
                "n_trajectories": n_traj,
                "predicted_probs": predicted_probs,
                "actual_count": actual_count,
                "actual_ci_95": list(wilson_ci(actual_count, n_traj)),
                **scored,
            }
        )

    n_cases = len(case_results)
    top1_hits = sum(1 for c in case_results if c["top_hit"])
    metrics = {
        "n_cases": n_cases,
        "top1_hits": top1_hits,
        "top1_hit_rate": round(top1_hits / n_cases, 4) if n_cases else 0.0,
        "mean_brier_score": (
            round(sum(c["brier_score"] for c in case_results) / n_cases, 4) if n_cases else 0.0
        ),
        "mean_log_loss": (
            round(sum(c["log_loss"] for c in case_results) / n_cases, 4) if n_cases else 0.0
        ),
        "mean_calibration_error": (
            round(sum(c["calibration_error"] for c in case_results) / n_cases, 4)
            if n_cases
            else 0.0
        ),
        "expected_calibration_error": compute_expected_calibration_error(case_results),
    }

    summary: dict[str, Any] = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "name": suite.name,
        "description": suite.description,
        "backtest_file": str(bt_path),
        "output_dir": str(bt_dir),
        "mock": mock,
        "seed": seed,
        "budget_status": budget_tracker.to_dict() if budget_tracker else None,
        "metrics": metrics,
        "cases": case_results,
        "backtest_report": str(report_md_path),
        "backtest_summary": str(summary_json_path),
    }
    summary_json_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    report_md_path.write_text(_format_backtest_markdown(summary), encoding="utf-8")
    return summary
