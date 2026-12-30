from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import structlog
from statsmodels.stats.proportion import proportions_ztest  # type: ignore[import-untyped]

from minimal_agora.models import AggregateResult, CrossRunComparison, Scenario, Trajectory
from minimal_agora.stats_utils import wilson_ci

logger = structlog.stdlib.get_logger(__name__)


def weighted_rates(trajectories: list[Trajectory]) -> tuple[dict[str, float], float | None]:
    """Outcome rates, plus the effective sample size when the run was resampled.

    Resampled particles carry a ``resampling_weight`` that corrects for the
    critic's preference. Clones of one founder are correlated, so the effective
    sample size is computed over founders. Unweighted runs return ``None``.
    """
    weighted = any("resampling_weight" in t.metadata for t in trajectories)
    weights = [float(t.metadata.get("resampling_weight", 1.0)) for t in trajectories]
    total = sum(weights)
    if not trajectories or total <= 0:
        return {}, None
    by_class: dict[str, float] = defaultdict(float)
    by_founder: dict[int, float] = defaultdict(float)
    for index, (t, w) in enumerate(zip(trajectories, weights, strict=True)):
        by_class[t.outcome.classification if t.outcome else "unclassified"] += w / total
        by_founder[int(t.metadata.get("lineage", -1 - index))] += w / total
    if not weighted:
        n = len(trajectories)
        # Exact ratios: summing 1/n repeatedly would turn 0.8 into 0.7999999999999999.
        return {cls: round(share * n) / n for cls, share in by_class.items()}, None
    return dict(by_class), 1.0 / sum(w * w for w in by_founder.values())


_QUALITY_KEYS = (
    "expected_proposals",
    "parsed_proposals",
    "dropped_proposals",
    "parse_retries",
    "fallback_resolutions",
    "schema_warnings",
    "schema_rejections",
)


def _total_quality(trajectories: list[Trajectory]) -> dict[str, int] | None:
    counted = [t.metadata["quality"] for t in trajectories if t.metadata.get("quality")]
    if not counted:
        return None
    return {key: sum(int(q.get(key, 0)) for q in counted) for key in _QUALITY_KEYS}


def fallback_note(scenario: Scenario, outcomes: dict[str, int]) -> str | None:
    """Say how many runs landed on the unconditional class rather than a met condition."""
    classifier = scenario.outcome.classifier if scenario.outcome else []
    name = next((c.name for c in classifier if c.condition is None), None)
    count = outcomes.get(name, 0) if name else 0
    if not count:
        return None
    return (
        f"{count}/{sum(outcomes.values())} runs met no outcome condition and fell back to "
        f"'{name}'. That is an absence of events, not a prediction of them."
    )


def aggregate_outcomes(
    trajectories: list[Trajectory],
    question: str = "",
    *,
    budget_status: dict[str, Any] | None = None,
) -> AggregateResult:
    logger.info("analysis.aggregate_outcomes", n_trajectories=len(trajectories))
    counts: dict[str, int] = defaultdict(int)
    steps_per_outcome: dict[str, list[int]] = defaultdict(list)

    scenario_name = trajectories[0].scenario_name if trajectories else "unknown"

    for t in trajectories:
        if t.outcome is None:
            counts["unclassified"] += 1
            continue
        cls = t.outcome.classification
        counts[cls] += 1
        steps_per_outcome[cls].append(t.outcome.final_step + 1)  # index to count

    n = len(trajectories)
    rates, n_eff = weighted_rates(trajectories)
    mean_steps = {k: sum(v) / len(v) for k, v in steps_per_outcome.items() if v}

    outcome_rates_ci: dict[str, tuple[float, float]] | None = None
    monte_carlo_se: dict[str, float] | None = None

    if n > 0:
        cis: dict[str, tuple[float, float]] = {}
        ses: dict[str, float] = {}
        sample = n_eff if n_eff is not None else n
        for category in counts:
            p = rates.get(category, 0.0)
            cis[category] = wilson_ci(p * sample, sample)
            ses[category] = math.sqrt(max(p * (1 - p), 0.0) / sample) if n > 1 else 0.0
        outcome_rates_ci = cis
        monte_carlo_se = ses

    resolved_budget = budget_status
    if resolved_budget is None:
        halted = sum(1 for t in trajectories if (t.metadata or {}).get("budget_halted"))
        if halted > 0:
            total_cost = sum(
                float((t.total_tokens or {}).get("estimated_cost_usd", 0.0)) for t in trajectories
            )
            resolved_budget = {
                "budget_exceeded": True,
                "halted_trajectories": halted,
                "spent_usd": round(total_cost, 6),
            }

    result = AggregateResult(
        scenario_name=scenario_name,
        question=question,
        n_trajectories=n,
        outcomes=dict(counts),
        outcome_rates=rates,
        mean_steps_per_outcome=mean_steps,
        outcome_rates_ci=outcome_rates_ci,
        monte_carlo_se=monte_carlo_se,
        budget_status=resolved_budget,
        effective_sample_size=n_eff,
        quality=_total_quality(trajectories),
    )
    logger.info("analysis.aggregate_outcomes.done", outcomes=dict(counts))
    return result


def extract_field_timelines(
    trajectories: list[Trajectory],
    fields: list[str],
) -> dict[str, dict[int, list]]:
    timelines: dict[str, dict[int, list]] = {f: defaultdict(list) for f in fields}
    for t in trajectories:
        for step in t.steps:
            for field in fields:
                val = _get_nested(step.state_after, field)
                if val is not None:
                    timelines[field][step.step_number].append(val)
    return timelines


def compute_statistics(values: Sequence[float | int]) -> dict[str, float]:
    logger.debug("analysis.compute_statistics", n_values=len(values))
    if not values:
        return {}
    n = len(values)
    mean = sum(values) / n
    if n > 1:
        variance = sum((x - mean) ** 2 for x in values) / (n - 1)
        std = math.sqrt(variance)
    else:
        variance = 0.0
        std = 0.0
    sorted_vals = sorted(values)
    median = sorted_vals[n // 2] if n % 2 else (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / 2
    return {
        "mean": mean,
        "std": std,
        "min": min(values),
        "max": max(values),
        "median": median,
        "n": n,
    }


def format_report(result: AggregateResult) -> str:
    lines = [
        f"=== {result.scenario_name} ===",
        f"Question: {result.question}",
        f"Trajectories: {result.n_trajectories}",
        "",
        "Outcomes:",
    ]

    for name, count in sorted(result.outcomes.items(), key=lambda x: -x[1]):
        rate = result.outcome_rates.get(name, 0)
        mean_s = result.mean_steps_per_outcome.get(name)
        step_info = f"  mean steps: {mean_s:.1f}" if mean_s is not None else ""
        unit = " particles, weighted" if result.effective_sample_size is not None else ""
        lines.append(f"  {name}: {count}/{result.n_trajectories}{unit} ({rate:.1%}){step_info}")

    q = result.quality or {}
    if any(q.get(k) for k in ("dropped_proposals", "fallback_resolutions", "schema_rejections")):
        lines.append("")
        lines.append(
            f"Degraded model output: {q['dropped_proposals']} dropped proposals, "
            f"{q['fallback_resolutions']} fallback resolutions, "
            f"{q['schema_rejections']} rejected state fields"
        )

    if result.budget_status and result.budget_status.get("budget_exceeded"):
        cap = result.budget_status.get("max_cost_usd")
        spent = result.budget_status.get("spent_usd", 0.0)
        halted = result.budget_status.get("halted_trajectories", 0)
        skipped = result.budget_status.get("skipped_trajectories", 0)
        cap_txt = f"${cap:.4f}" if isinstance(cap, (int, float)) else "configured cap"
        lines.append("")
        lines.append(
            f"Budget circuit-breaker triggered: spent ${spent:.4f} >= {cap_txt} "
            f"({halted} halted, {skipped} skipped)"
        )

    return "\n".join(lines)


def save_report(result: AggregateResult, output_dir: Path) -> Path:
    logger.info("analysis.save_report", output_dir=str(output_dir))
    output_dir.mkdir(parents=True, exist_ok=True)

    path = output_dir / "report.json"
    with open(path, "w") as f:
        f.write(result.model_dump_json(indent=2))

    text_path = output_dir / "report.txt"
    with open(text_path, "w") as f:
        f.write(format_report(result))

    return path


def save_artifacts(trajectories: list[Trajectory], output_dir: Path) -> Path:
    artifacts_dir = output_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "scenario": trajectories[0].scenario_name if trajectories else "unknown",
        "n_trajectories": len(trajectories),
        "trajectories": [],
    }

    for t in trajectories:
        traj_summary = {
            "id": t.trajectory_id,
            "n_steps": len(t.steps),
            "outcome": t.outcome.classification if t.outcome else "unclassified",
            "final_step": t.outcome.final_step if t.outcome else len(t.steps) - 1,
        }
        summary["trajectories"].append(traj_summary)

    with open(artifacts_dir / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    all_final_states = {}
    for t in trajectories:
        if t.outcome and t.outcome.final_state:
            all_final_states[f"trajectory_{t.trajectory_id:03d}"] = t.outcome.final_state

    with open(artifacts_dir / "final_states.json", "w") as f:
        json.dump(all_final_states, f, indent=2)

    return artifacts_dir


def load_trajectories(output_dir: Path) -> list[Trajectory]:
    logger.info("analysis.load_trajectories", output_dir=str(output_dir))
    trajectories = []
    for traj_dir in sorted(output_dir.glob("trajectory_*")):
        traj_file = traj_dir / "trajectory.json"
        if traj_file.exists():
            with open(traj_file) as f:
                trajectories.append(Trajectory.model_validate_json(f.read()))
    return trajectories


def detect_convergence(
    trajectories: list[Trajectory],
    threshold: float = 0.8,
) -> list[str]:
    if len(trajectories) < 3:
        return []

    logger.debug(
        "analysis.detect_convergence", n_trajectories=len(trajectories), threshold=threshold
    )
    warnings = []
    counts: dict[str, int] = defaultdict(int)
    n = len(trajectories)

    for t in trajectories:
        cls = t.outcome.classification if t.outcome else "unclassified"
        counts[cls] += 1

    for outcome, count in counts.items():
        rate = count / n
        if rate >= threshold:
            warnings.append(
                f"Possible mode collapse: {count}/{n} ({rate:.0%}) trajectories "
                f"classified as '{outcome}'. Consider increasing prompt diversity "
                f"or adding wildcard events."
            )

    return warnings


def compare_outcome_proportions(
    count_a: int,
    nobs_a: int,
    count_b: int,
    nobs_b: int,
    alpha: float = 0.05,
) -> dict[str, Any]:
    z_stat, p_value = proportions_ztest(
        count=np.array([count_a, count_b]),
        nobs=np.array([nobs_a, nobs_b]),
    )
    return {
        "z_stat": float(z_stat),
        "p_value": float(p_value),
        "significant": bool(p_value < alpha),
    }


def outcome_rate_with_ci(
    trajectories: list[Trajectory],
    category: str,
) -> dict[str, float]:
    """Outcome rate with a Wilson 95% interval, which stays defined at 0% and 100%."""
    n = len(trajectories)
    hits = sum(1 for t in trajectories if t.outcome and t.outcome.classification == category)
    ci_lower, ci_upper = wilson_ci(hits, n)
    return {"rate": hits / n if n else 0.0, "ci_lower": ci_lower, "ci_upper": ci_upper}


def _interpret_cohens_d(d: float) -> str:
    d_abs = abs(d)
    if d_abs < 0.2:
        return "negligible"
    elif d_abs < 0.5:
        return "small"
    elif d_abs < 0.8:
        return "medium"
    elif d_abs < 1.2:
        return "large"
    return "very_large"


def cohens_d(
    group_a: Sequence[float],
    group_b: Sequence[float],
) -> dict[str, Any]:
    a = np.asarray(group_a, dtype=float)
    b = np.asarray(group_b, dtype=float)

    n_a, n_b = len(a), len(b)
    if n_a < 2 or n_b < 2:
        return {"d": 0.0, "interpretation": "negligible"}

    mean_a, mean_b = float(a.mean()), float(b.mean())
    var_a = float(a.var(ddof=1))
    var_b = float(b.var(ddof=1))

    pooled_std = math.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2))

    if pooled_std == 0:
        d_val = 0.0
    else:
        d_val = (mean_a - mean_b) / pooled_std

    interpretation = _interpret_cohens_d(d_val)
    logger.debug("analysis.cohens_d", effect_size=d_val, interpretation=interpretation)
    return {"d": d_val, "interpretation": interpretation}


def compare_runs(
    trajectories_a: list[Trajectory],
    trajectories_b: list[Trajectory],
    name_a: str = "run_a",
    name_b: str = "run_b",
    alpha: float = 0.05,
) -> CrossRunComparison:
    n_a = len(trajectories_a)
    n_b = len(trajectories_b)
    logger.info(
        "analysis.compare_runs",
        run_a=name_a,
        run_b=name_b,
        n_trajectories_a=n_a,
        n_trajectories_b=n_b,
    )

    counts_a: dict[str, int] = defaultdict(int)
    counts_b: dict[str, int] = defaultdict(int)
    for t in trajectories_a:
        cls = t.outcome.classification if t.outcome else "unclassified"
        counts_a[cls] += 1
    for t in trajectories_b:
        cls = t.outcome.classification if t.outcome else "unclassified"
        counts_b[cls] += 1

    all_categories = sorted(set(counts_a) | set(counts_b))
    rates_a, eff_a = weighted_rates(trajectories_a)
    rates_b, eff_b = weighted_rates(trajectories_b)
    # A resampled run holds fewer independent observations than it has particles.
    test_n_a = n_a if eff_a is None else max(1, round(eff_a))
    test_n_b = n_b if eff_b is None else max(1, round(eff_b))

    outcome_comparisons = []
    for cat in all_categories:
        rate_a, rate_b = rates_a.get(cat, 0.0), rates_b.get(cat, 0.0)
        ca, cb = round(rate_a * test_n_a), round(rate_b * test_n_b)

        if n_a > 0 and n_b > 0 and 0 < ca + cb < test_n_a + test_n_b:
            ztest = compare_outcome_proportions(ca, test_n_a, cb, test_n_b, alpha=alpha)
        else:
            ztest = {"z_stat": 0.0, "p_value": 1.0, "significant": False}

        outcome_comparisons.append(
            {
                "category": cat,
                "rate_a": rate_a,
                "rate_b": rate_b,
                "z_stat": ztest["z_stat"],
                "p_value": ztest["p_value"],
                "significant": ztest["significant"],
            }
        )

    steps_a = [float(t.outcome.final_step) for t in trajectories_a if t.outcome]
    steps_b = [float(t.outcome.final_step) for t in trajectories_b if t.outcome]

    effect_sizes: dict[str, Any] = {}
    metric_comparisons: list[dict[str, Any]] = []
    if steps_a and steps_b:
        d_result = cohens_d(steps_a, steps_b)
        effect_sizes["final_step"] = d_result
        metric_comparisons.append(
            {
                "metric": "final_step",
                "mean_a": float(np.mean(steps_a)),
                "mean_b": float(np.mean(steps_b)),
                "cohens_d": d_result["d"],
                "interpretation": d_result["interpretation"],
            }
        )

    sig_diffs = [c for c in outcome_comparisons if c["significant"]]
    if sig_diffs:
        summary = (
            f"Found {len(sig_diffs)} significant outcome difference(s) "
            f"between {name_a} (n={n_a}) and {name_b} (n={n_b}) at alpha={alpha}."
        )
    else:
        summary = (
            f"No significant outcome differences between "
            f"{name_a} (n={n_a}) and {name_b} (n={n_b}) at alpha={alpha}."
        )

    logger.info("analysis.compare_runs.done", n_significant_differences=len(sig_diffs))
    return CrossRunComparison(
        run_a_name=name_a,
        run_b_name=name_b,
        n_trajectories_a=n_a,
        n_trajectories_b=n_b,
        outcome_comparisons=outcome_comparisons,
        metric_comparisons=metric_comparisons,
        effect_sizes=effect_sizes,
        summary=summary,
    )


def _flatten_state(state: dict, prefix: str = "") -> dict[str, float]:
    """Recursively flatten nested dicts, keeping only numeric values."""
    flat: dict[str, float] = {}
    for k, v in state.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_state(v, key))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            flat[key] = float(v)
    return flat


def compute_outcome_coverage(trajectories: list[Trajectory]) -> dict[str, Any]:
    """Measure how well trajectories cover the outcome space.

    Returns a dict with:
      - n_outcomes: number of distinct outcome classifications
      - outcome_entropy: Shannon entropy of the outcome distribution
      - normalized_entropy: entropy / log2(n_outcomes), 1.0 = perfectly uniform
      - state_space_coverage: mean normalized range of numeric final-state fields
      - trajectory_divergence: mean pairwise distance between final states
      - coverage_score: combined score (0-1) weighting entropy and coverage equally
    """
    logger.info("analysis.compute_outcome_coverage", n_trajectories=len(trajectories))

    if not trajectories:
        return {
            "n_outcomes": 0,
            "outcome_entropy": 0.0,
            "normalized_entropy": 0.0,
            "state_space_coverage": 0.0,
            "trajectory_divergence": 0.0,
            "coverage_score": 0.0,
        }

    # --- outcome entropy ---
    counts: dict[str, int] = defaultdict(int)
    for t in trajectories:
        cls = t.outcome.classification if t.outcome else "unclassified"
        counts[cls] += 1

    n_total = len(trajectories)
    n_outcomes = len(counts)

    entropy = 0.0
    for count in counts.values():
        p = count / n_total
        if p > 0:
            entropy -= p * math.log2(p)

    max_entropy = math.log2(n_outcomes) if n_outcomes > 1 else 0.0
    normalized_entropy = entropy / max_entropy if max_entropy > 0 else 0.0

    # --- state space coverage ---
    flat_states: list[dict[str, float]] = []
    for t in trajectories:
        final = t.outcome.final_state if t.outcome else {}
        flat_states.append(_flatten_state(final))

    all_keys: set[str] = set()
    for fs in flat_states:
        all_keys.update(fs.keys())

    normalized_ranges: list[float] = []
    for key in sorted(all_keys):
        values = [fs[key] for fs in flat_states if key in fs]
        if len(values) < 2:
            continue
        val_range = max(values) - min(values)
        mean_abs = sum(abs(v) for v in values) / len(values)
        if mean_abs > 0:
            normalized_ranges.append(val_range / mean_abs)

    state_space_coverage = (
        sum(normalized_ranges) / len(normalized_ranges) if normalized_ranges else 0.0
    )

    # --- trajectory divergence ---
    n_states = len(flat_states)
    pair_distances: list[float] = []
    for i in range(n_states):
        for j in range(i + 1, n_states):
            shared_keys = set(flat_states[i].keys()) & set(flat_states[j].keys())
            if not shared_keys:
                continue
            diffs = [abs(flat_states[i][k] - flat_states[j][k]) for k in shared_keys]
            pair_distances.append(sum(diffs) / len(diffs))

    trajectory_divergence = sum(pair_distances) / len(pair_distances) if pair_distances else 0.0

    # --- combined coverage score ---
    # Weight entropy and state_space_coverage equally, clamp to [0, 1]
    coverage_score = min(1.0, (normalized_entropy + min(1.0, state_space_coverage)) / 2.0)

    result = {
        "n_outcomes": n_outcomes,
        "outcome_entropy": entropy,
        "normalized_entropy": normalized_entropy,
        "state_space_coverage": state_space_coverage,
        "trajectory_divergence": trajectory_divergence,
        "coverage_score": coverage_score,
    }
    logger.info("analysis.compute_outcome_coverage.done", **result)
    return result


def compute_agent_calibration(trajectories: list[Trajectory]) -> dict[str, dict]:
    """Compute per-agent proposal acceptance rates and quality metrics.

    For each actor agent, returns:
      - proposals_made: total proposals
      - proposals_accepted: proposals where at least one proposed field
        appears in the resolution state_delta with a matching value
      - acceptance_rate: accepted / made
      - mean_confidence: average of the agent's confidence scores
      - confidence_calibration: |mean_confidence - acceptance_rate|
      - fields_proposed: set of state fields this agent typically proposes
      - mean_plausibility: average plausibility from critiques targeting this agent
    """
    logger.info("analysis.compute_agent_calibration", n_trajectories=len(trajectories))

    agent_data: dict[str, dict[str, Any]] = {}

    for t in trajectories:
        for step in t.steps:
            resolution_flat = _flatten_dict(step.resolution.state_delta) if step.resolution else {}

            for proposal in step.proposals:
                name = proposal.agent
                if name not in agent_data:
                    agent_data[name] = {
                        "proposals_made": 0,
                        "proposals_accepted": 0,
                        "confidences": [],
                        "fields_proposed": set(),
                        "plausibilities": [],
                    }

                entry = agent_data[name]
                entry["proposals_made"] += 1
                entry["confidences"].append(proposal.confidence)

                proposal_flat = _flatten_dict(proposal.proposed_changes)
                entry["fields_proposed"].update(proposal_flat.keys())

                if resolution_flat and proposal_flat:
                    accepted = False
                    for key, proposed_val in proposal_flat.items():
                        if key in resolution_flat:
                            resolved_val = resolution_flat[key]
                            if _values_match(proposed_val, resolved_val):
                                accepted = True
                                break
                    if accepted:
                        entry["proposals_accepted"] += 1

            # Collect plausibility scores from critiques targeting each agent
            for critique in step.critiques:
                for target_name in critique.target_proposals:
                    if target_name in agent_data:
                        agent_data[target_name]["plausibilities"].append(critique.plausibility)

    # Build final result
    result: dict[str, dict] = {}
    for name, data in agent_data.items():
        made = data["proposals_made"]
        accepted = data["proposals_accepted"]
        acceptance_rate = accepted / made if made > 0 else 0.0

        confidences = data["confidences"]
        mean_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        plausibilities = data["plausibilities"]
        mean_plausibility = sum(plausibilities) / len(plausibilities) if plausibilities else None

        result[name] = {
            "proposals_made": made,
            "proposals_accepted": accepted,
            "acceptance_rate": acceptance_rate,
            "mean_confidence": mean_confidence,
            "confidence_calibration": abs(mean_confidence - acceptance_rate),
            "fields_proposed": sorted(data["fields_proposed"]),
            "mean_plausibility": mean_plausibility,
        }

    logger.info("analysis.compute_agent_calibration.done", n_agents=len(result))
    return result


def _flatten_dict(d: dict, prefix: str = "") -> dict[str, Any]:
    """Flatten a nested dict into dot-separated key paths."""
    flat: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_dict(v, key))
        else:
            flat[key] = v
    return flat


def _values_match(proposed: Any, resolved: Any) -> bool:
    """Check if two values match. For floats, allows 10% tolerance."""
    if isinstance(proposed, float) and isinstance(resolved, (int, float)):
        resolved_f = float(resolved)
        if resolved_f == 0.0 and proposed == 0.0:
            return True
        if resolved_f == 0.0:
            return abs(proposed) < 1e-9
        return abs(proposed - resolved_f) / abs(resolved_f) <= 0.10
    if isinstance(proposed, (int, float)) and isinstance(resolved, (int, float)):
        if isinstance(proposed, int) and isinstance(resolved, int):
            return proposed == resolved
        return _values_match(float(proposed), resolved)
    return proposed == resolved


def _get_nested(d: dict, path: str):
    keys = path.split(".")
    current = d
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current
