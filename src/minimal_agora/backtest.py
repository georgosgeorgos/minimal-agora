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
import re
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from minimal_agora.analysis import aggregate_outcomes, fallback_note, save_artifacts, save_report
from minimal_agora.baseline import (
    judge_outcome,
    single_model_distribution,
    uniform_distribution,
)
from minimal_agora.loop import CostBudgetTracker
from minimal_agora.models import Scenario
from minimal_agora.providers.offline import run_offline
from minimal_agora.runner import run_batch
from minimal_agora.scenario_diff import _NoAliasSafeLoader
from minimal_agora.stats_utils import wilson_ci
from minimal_agora.sweep import (
    _md_cell,
    _sanitize_slug,
    apply_scenario_overrides,
)
from minimal_agora.templates import TEMPLATE_NAMES, build_scenario_template

_LOG_LOSS_EPS = 1e-6
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Built-in knowledge cutoff registry (YYYY-MM-DD) for modern & vintage LLMs.
# Uses conservative end-of-month dates when only month-level precision is published.
# Researchers can always override via --model-cutoff YYYY-MM-DD.
MODEL_CUTOFF_REGISTRY: dict[str, str] = {
    "timecapsule-1913": "1913-12-31",
    "timecapsule-1950": "1950-12-31",
    "vintage-1999": "1999-12-31",
    "vintage-2007": "2007-12-31",
    "gpt-3.5-turbo": "2021-09-30",
    "gpt-4-0613": "2021-09-30",
    "llama-2": "2022-09-30",
    "llama-2-7b": "2022-09-30",
    "llama-2-13b": "2022-09-30",
    "llama-2-70b": "2022-09-30",
    "llama-3-8b": "2023-03-31",
    "meta-llama-3-8b": "2023-03-31",
    "llama-3-70b": "2023-12-31",
    "meta-llama-3-70b": "2023-12-31",
    "gpt-4o": "2023-10-31",
    "claude-3-5-sonnet": "2024-04-30",
    "claude-sonnet-4": "2025-03-31",
    "claude-haiku-4": "2025-03-31",
    "claude-sonnet-4-6": "2025-08-31",
    "deepseek-v4.1-flash": "2025-07-31",
}

# Only allow dated snapshot or serving-variant suffixes after "<reg_key>-",
# never version bumps (e.g. claude-sonnet-4-6) or arbitrary words (gpt-4oops).
_SUPPORTED_SUFFIX_RE = re.compile(
    r"^(?:20\d{6}|20\d{2}-\d{2}-\d{2}|instruct|chat|base|hf)(?:-(?:instruct|chat|base|hf))?$"
)

LEAKAGE_CATEGORIES = (
    "clean_out_of_sample",
    "potential_hindsight_leakage",
    "unknown_cutoff",
)


def parse_iso_date(raw: str) -> date:
    """Strictly parse a ``YYYY-MM-DD`` calendar date."""
    if not isinstance(raw, str) or not _ISO_DATE_RE.match(raw):
        raise ValueError(f"Invalid date {raw!r}; expected strict YYYY-MM-DD format")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date {raw!r}: {exc}") from exc


def resolve_model_cutoff(
    model: str | None = None,
    explicit_cutoff: str | None = None,
) -> tuple[str | None, str]:
    """Resolve effective ``(cutoff_iso, source)`` from explicit override or registry."""
    if explicit_cutoff is not None:
        parsed = parse_iso_date(explicit_cutoff.strip())
        return parsed.isoformat(), "explicit_override"

    if not model or not model.strip():
        return None, "unspecified"

    # Only match the final model identifier segment (never provider namespaces)
    # and strip OpenRouter routing tags like ":free".
    leaf = model.strip().lower().split("/")[-1].split(":", 1)[0]
    if not leaf:
        return None, "unspecified"

    if leaf in MODEL_CUTOFF_REGISTRY:
        return MODEL_CUTOFF_REGISTRY[leaf], "registry"

    best_key = ""
    best_cutoff: str | None = None
    for reg_key, cutoff in MODEL_CUTOFF_REGISTRY.items():
        prefix = f"{reg_key}-"
        if leaf.startswith(prefix):
            suffix = leaf[len(prefix) :]
            if _SUPPORTED_SUFFIX_RE.match(suffix) and len(reg_key) > len(best_key):
                best_key = reg_key
                best_cutoff = cutoff

    if best_cutoff is not None:
        return best_cutoff, "registry"
    return None, "unspecified"


def _resolve_effective_cutoff_for_models(
    models: list[str | None],
    explicit_cutoff: str | None = None,
) -> tuple[str | None, str]:
    """Conservatively resolve a single cutoff across one or more participating models.

    If ``explicit_cutoff`` is provided, it always wins. Otherwise, if any
    participating model has an unknown cutoff, return ``(None, "unspecified")``;
    if all are known, return the *latest* cutoff (most conservative for leakage).
    """
    if explicit_cutoff is not None:
        return resolve_model_cutoff(explicit_cutoff=explicit_cutoff)
    if not models:
        return None, "unspecified"

    resolved_dates: list[str] = []
    for m in models:
        co, _src = resolve_model_cutoff(model=m)
        if co is None:
            return None, "unspecified"
        resolved_dates.append(co)
    return max(resolved_dates), "registry"


def classify_leakage_risk(
    event_date: str | None,
    model_cutoff: str | None,
) -> str:
    """Classify temporal leakage risk for a backtest case.

    - ``clean_out_of_sample``: ``event_date > model_cutoff``
    - ``potential_hindsight_leakage``: ``event_date <= model_cutoff``
    - ``unknown_cutoff``: either date is missing
    """
    if event_date is None or model_cutoff is None:
        return "unknown_cutoff"
    ev = parse_iso_date(event_date)
    co = parse_iso_date(model_cutoff)
    return "clean_out_of_sample" if ev > co else "potential_hindsight_leakage"


class BacktestCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    actual_outcome: str
    event_date: str | None = None
    template: str | None = None
    scenario: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    n_trajectories: int | None = Field(default=None, ge=1)
    steps: int | None = Field(default=None, ge=1)
    notes: str = ""

    @field_validator("event_date", mode="before")
    @classmethod
    def _validate_event_date(cls, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, date) and not isinstance(value, datetime):
            return value.isoformat()
        if not isinstance(value, str):
            raise TypeError(f"event_date must be a YYYY-MM-DD string, got {type(value).__name__}")
        return parse_iso_date(value.strip()).isoformat()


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
    try:
        raw = yaml.load(p.read_text(encoding="utf-8"), Loader=_NoAliasSafeLoader)
    except (yaml.YAMLError, AttributeError, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid YAML in backtest file {p}: {exc}") from exc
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
    neutral_name: str,
) -> Scenario:
    if case.template is not None:
        cfg_dict = build_scenario_template(neutral_name, template=case.template)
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
    data["name"] = neutral_name  # case names often state the outcome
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


def _format_baselines(metrics: dict[str, Any]) -> str:
    lines = [
        "",
        "## Baselines",
        "",
        "Brier score, lower is better, on the cases each baseline covered.",
        "",
        "| Baseline | Cases | Baseline Brier | Simulation Brier |",
        "|---|---:|---:|---:|",
    ]
    lines += [
        f"| {name} | {m['n_cases']} | {m['brier_score']} | {m['simulation_brier_score']} |"
        for name, m in metrics.items()
    ]
    return "\n".join(lines) + "\n"


def _judged_distribution(
    scenario: Scenario, trajectories: list, case_dir: Path, *, timeout: int
) -> dict[str, float]:
    """Outcome shares when a model reads each finished run; flags are ignored."""
    verdicts = []
    for t in trajectories:
        narrative = case_dir / f"trajectory_{t.trajectory_id:03d}" / "board" / "narrative.md"
        verdict = judge_outcome(
            scenario,
            t.outcome.final_state,
            narrative.read_text(encoding="utf-8"),
            case_dir / "judge",
            timeout=timeout,
        )
        if verdict:
            verdicts.append(verdict)
    return {cls: verdicts.count(cls) / len(verdicts) for cls in set(verdicts)}


def _summarize_baselines(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Mean scores per baseline, with the simulation's score on the same cases."""
    names = sorted({name for c in cases for name in c["baselines"]})
    summary: dict[str, Any] = {}
    for name in names:
        covered = [c for c in cases if name in c["baselines"]]
        n = len(covered)
        summary[name] = {
            "n_cases": n,
            "brier_score": round(sum(c["baselines"][name]["brier_score"] for c in covered) / n, 4),
            "simulation_brier_score": round(sum(c["brier_score"] for c in covered) / n, 4),
        }
    return summary


def _summarize_case_bucket(cases: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(cases)
    hits = sum(1 for c in cases if c["top_hit"])
    return {
        "n_cases": n,
        "top1_hits": hits,
        "top1_hit_rate": round(hits / n, 4) if n else 0.0,
        "mean_brier_score": round(sum(c["brier_score"] for c in cases) / n, 4) if n else 0.0,
        "mean_log_loss": round(sum(c["log_loss"] for c in cases) / n, 4) if n else 0.0,
        "mean_calibration_error": (
            round(sum(c["calibration_error"] for c in cases) / n, 4) if n else 0.0
        ),
        "expected_calibration_error": compute_expected_calibration_error(cases),
    }


def _format_backtest_markdown(summary: dict[str, Any]) -> str:
    agg = summary["metrics"]
    ta = summary.get("temporal_audit") or {}
    cutoff_txt = (
        f"`{ta['model_cutoff']}` ({ta.get('cutoff_source', 'unspecified')})"
        if ta.get("model_cutoff")
        else "`unspecified`"
    )
    mode_str = "mock (offline deterministic)" if summary["mock"] else "live LLM"
    lines = [
        f"# Historical Backtest Calibration Report: `{summary['name']}`",
        "",
        f"- **Generated:** {summary['generated_at']}",
        f"- **Execution Mode:** {mode_str}",
        f"- **Model Cutoff:** {cutoff_txt}",
        f"- **Cases Evaluated:** {agg['n_cases']}",
        f"- **Mean Brier Score:** `{agg['mean_brier_score']:.4f}` (0.0 = perfect, lower is better)",
        f"- **Mean Log-Loss:** `{agg['mean_log_loss']:.4f}` (lower is better)",
        f"- **Expected Calibration Error (ECE):** `{agg['expected_calibration_error']:.4f}`",
        f"- **Top-1 Hit Rate:** {agg['top1_hit_rate']:.1%} ({agg['top1_hits']}/{agg['n_cases']})",
        "",
        "## Clean Out-of-Sample vs. Post-Cutoff Breakdown",
        "",
        "| Leakage Bucket | Cases | Top-1 Hit | Mean Brier | Mean Log-Loss | ECE |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    breakdown = ta.get("breakdown") or {}
    for bucket_name in LEAKAGE_CATEGORIES:
        b = breakdown.get(bucket_name) or _summarize_case_bucket([])
        lines.append(
            f"| `{bucket_name}` | {b['n_cases']} | {b['top1_hit_rate']:.1%} "
            f"({b['top1_hits']}/{b['n_cases']}) | {b['mean_brier_score']:.4f} "
            f"| {b['mean_log_loss']:.4f} | {b['expected_calibration_error']:.4f} |"
        )

    lines.extend(
        [
            "",
            "## Per-Case Calibration Scores",
            "",
            "| Case | Event Date | Leakage Risk | Ground Truth | P(Actual) [95% Wilson CI] | Top Prediction | Brier | Log-Loss | Cal. Err |",
            "|---|---|---|---|---|---|---:|---:|---:|",
        ]
    )
    for c in summary["cases"]:
        ci = c["actual_ci_95"]
        hit_mark = "✓" if c["top_hit"] else "✗"
        ev_date = c.get("event_date") or "—"
        risk = c.get("leakage_risk") or "unknown_cutoff"
        lines.append(
            f"| `{_md_cell(c['name'])}` "
            f"| `{_md_cell(ev_date)}` "
            f"| `{_md_cell(risk)}` "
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
    model: str | None = None,
    model_cutoff: str | None = None,
    mock: bool = False,
    seed: int = 42,
    baseline: bool = False,
    judge: bool = False,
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

    resolved_cutoff, cutoff_source = resolve_model_cutoff(
        model=model,
        explicit_cutoff=model_cutoff,
    )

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
    participating_models: list[str | None] = [model]
    for idx, case in enumerate(suite.cases):
        case_dir = bt_dir / f"case_{idx:02d}"
        if case_dir.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink directory: {case_dir}")
        if case_dir.exists() and not case_dir.resolve().is_relative_to(bt_resolved):
            raise ValueError(f"Case directory escapes output directory: {case_dir}")
        scenario = _load_case_scenario(
            case,
            base_dir=bt_path.parent,
            default_n=default_n,
            default_steps=default_steps,
            neutral_name=f"backtest-case-{idx:02d}",
        )
        if not mock:
            for agent in scenario.agents:
                if agent.model:
                    participating_models.append(agent.model)
        prepared_cases.append((idx, case, case_dir, scenario))

    resolved_cutoff, cutoff_source = _resolve_effective_cutoff_for_models(
        participating_models,
        explicit_cutoff=model_cutoff,
    )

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
            trajectories = run_offline(scenario, case_dir, seed=seed + idx * 37)
            if budget_tracker is not None:
                for t in trajectories:
                    budget_tracker.add_cost(
                        float((t.total_tokens or {}).get("estimated_cost_usd", 0.0))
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
        risk = classify_leakage_risk(case.event_date, resolved_cutoff)
        baselines = {
            "uniform": score_prediction(uniform_distribution(scenario), case.actual_outcome)
        }
        if baseline and not mock:
            guess = single_model_distribution(
                scenario, case_dir / "baseline", timeout=agent_timeout
            )
            if guess is not None:
                baselines["single_model"] = score_prediction(guess, case.actual_outcome)
        if judge and not mock:
            judged = _judged_distribution(scenario, trajectories, case_dir, timeout=agent_timeout)
            if judged:
                baselines["simulation_judged"] = score_prediction(judged, case.actual_outcome)
        case_results.append(
            {
                "baselines": baselines,
                "fallback_note": fallback_note(scenario, agg.outcomes),
                "name": case.name,
                "event_date": case.event_date,
                "model_cutoff": resolved_cutoff,
                "leakage_risk": risk,
                "notes": case.notes,
                "run_dir": str(case_dir),
                "n_trajectories": n_traj,
                "predicted_probs": predicted_probs,
                "actual_count": actual_count,
                "actual_ci_95": list(wilson_ci(actual_count, n_traj)),
                **scored,
            }
        )

    metrics = _summarize_case_bucket(case_results)
    leakage_breakdown = {
        cat: _summarize_case_bucket([c for c in case_results if c["leakage_risk"] == cat])
        for cat in LEAKAGE_CATEGORIES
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
        "temporal_audit": {
            "model": model,
            "model_cutoff": resolved_cutoff,
            "cutoff_source": cutoff_source,
            "breakdown": leakage_breakdown,
        },
        "metrics": metrics,
        "baseline_metrics": _summarize_baselines(case_results),
        "cases": case_results,
        "backtest_report": str(report_md_path),
        "backtest_summary": str(summary_json_path),
    }
    summary_json_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    report = _format_backtest_markdown(summary) + _format_baselines(summary["baseline_metrics"])
    notes = [f"- `{c['name']}`: {c['fallback_note']}" for c in case_results if c["fallback_note"]]
    if notes:
        report += "\n## Fallback outcomes\n\n" + "\n".join(notes) + "\n"
    report_md_path.write_text(report, encoding="utf-8")
    return summary
