"""Publication-ready Markdown executive brief generator for minimal-agora runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from minimal_agora.analysis import aggregate_outcomes
from minimal_agora.dashboard import (
    _collect_divergence_data,
    _collect_quality_summary,
    _collect_replay_data,
    _load_dashboard_trajectories,
)
from minimal_agora.loop import estimate_token_cost


def generate_executive_brief(run_dir: Path, *, max_quotes: int = 4) -> str:
    """Build a crisp, publication-ready Markdown executive brief for a saved run."""
    run_dir = Path(run_dir)
    trajectories = _load_dashboard_trajectories(run_dir)
    if not trajectories:
        raise ValueError(f"No trajectories found in {run_dir}")

    # Recover research question if stored in report.json
    question = ""
    report_path = run_dir / "report.json"
    if report_path.is_file():
        try:
            question = json.loads(report_path.read_text()).get("question", "")
        except (json.JSONDecodeError, OSError):
            pass

    agg = aggregate_outcomes(trajectories, question=question)
    n = agg.n_trajectories
    scenario_name = agg.scenario_name
    step_counts = [len(t.steps) for t in trajectories]
    step_span = (
        f"{step_counts[0]} steps"
        if min(step_counts) == max(step_counts)
        else f"{min(step_counts)}–{max(step_counts)} steps"
    )

    # Leading outcome headline
    ranked = sorted(agg.outcomes.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ranked) == 1:
        lead_name, lead_count = ranked[0]
        headline = (
            f"**{lead_name.replace('_', ' ').title()}** occurred in all {n}/{n} trajectories."
        )
    elif ranked[0][1] == ranked[1][1]:
        headline = f"Outcomes were tied across {n} trajectories ({', '.join(f'{k.replace("_", " ")} {v}/{n}' for k, v in ranked[:3])})."
    else:
        lead_name, lead_count = ranked[0]
        headline = (
            f"**{lead_name.replace('_', ' ').title()}** led with **{lead_count}/{n} "
            f"({lead_count / n:.0%})** trajectories."
        )

    # Tokens, prompt-cache savings, and models
    total_in = 0
    total_out = 0
    total_cache = 0
    est_cost = 0.0
    uncached_cost = 0.0
    models_seen: set[str] = set()

    for t in trajectories:
        if t.total_tokens:
            models_seen.update(t.total_tokens.get("models", []))
        has_calls = False
        for s in t.steps:
            if s.token_usage and s.token_usage.agent_calls:
                has_calls = True
                for c in s.token_usage.agent_calls:
                    total_in += c.input_tokens
                    total_out += c.output_tokens
                    total_cache += c.cache_read_tokens
                    if c.model:
                        models_seen.add(c.model)
                    est_cost += estimate_token_cost(
                        c.input_tokens,
                        c.output_tokens,
                        c.model,
                        cache_read_tokens=c.cache_read_tokens,
                    )
                    uncached_cost += estimate_token_cost(
                        c.input_tokens, c.output_tokens, c.model, cache_read_tokens=0
                    )
        if not has_calls and t.total_tokens:
            t_in = int(t.total_tokens.get("total_input_tokens", 0))
            t_out = int(t.total_tokens.get("total_output_tokens", 0))
            t_cache = int(t.total_tokens.get("total_cache_read_tokens", 0))
            total_in += t_in
            total_out += t_out
            total_cache += t_cache
            m = next(iter(models_seen), None)
            est_cost += float(
                t.total_tokens.get(
                    "estimated_cost_usd",
                    estimate_token_cost(t_in, t_out, m, cache_read_tokens=t_cache),
                )
            )
            uncached_cost += estimate_token_cost(t_in, t_out, m, cache_read_tokens=0)

    total_tokens = total_in + total_out
    cache_hit_rate = (total_cache / total_in) if total_in else 0.0
    cache_savings = max(0.0, uncached_cost - est_cost)

    # Quality & divergence
    quality = _collect_quality_summary(trajectories)
    replay = _collect_replay_data(trajectories, run_dir)
    divergence = _collect_divergence_data(trajectories, replay, [])

    # Curate top distinct actor quotes (highest confidence with substantive reasoning)
    candidate_quotes: list[tuple[float, str, int, int, str]] = []
    seen_agents: set[str] = set()
    for t in trajectories:
        for s in t.steps:
            for p in s.proposals:
                text = (p.reasoning or "").strip()
                if len(text) < 20:
                    continue
                candidate_quotes.append(
                    (p.confidence, p.agent, t.trajectory_id, s.step_number, text)
                )
    candidate_quotes.sort(key=lambda item: (-item[0], item[2], item[3]))
    selected_quotes: list[tuple[float, str, int, int, str]] = []
    for item in candidate_quotes:
        if item[1] not in seen_agents or len(selected_quotes) < max_quotes:
            if item[1] in seen_agents and len(candidate_quotes) >= max_quotes:
                continue
            seen_agents.add(item[1])
            selected_quotes.append(item)
            if len(selected_quotes) >= max_quotes:
                break

    # Build Markdown
    lines: list[str] = [f"# Executive Brief: `{scenario_name}`", ""]
    if question:
        lines.append(f"> **Research Question:** {question}")
        lines.append("")

    lines.append("## Executive Summary")
    lines.append("")
    lines.append(f"- **Headline:** {headline} ({step_span} per trajectory).")
    if models_seen:
        lines.append(f"- **Models:** {', '.join(f'`{m}`' for m in sorted(models_seen))}")
    if total_tokens > 0:
        lines.append(
            f"- **Cost & Caching:** `{total_tokens:,}` tokens (`{total_in:,}` in / `{total_out:,}` out), "
            f"**{cache_hit_rate:.1%}** prompt-cache hit rate, est. **${est_cost:.4f}** "
            f"(saves **${cache_savings:.4f}** vs uncached)."
        )
    if quality and quality.get("expected_proposals", 0) > 0:
        lines.append(
            f"- **Parse & Schema Health:** **{quality['proposal_capture_rate']:.1%}** proposal capture "
            f"(`{quality['parsed_proposals']}/{quality['expected_proposals']}`), "
            f"{quality['parse_retries']} repair retries, {quality['fallback_resolutions']} fallbacks, "
            f"{quality['schema_warnings']} schema warnings / {quality['schema_rejections']} rejections."
        )
    if n < 30:
        lines.append(
            f"- *Sample caveat: n={n} trajectories; treat counts as exploratory rather than converged probabilities.*"
        )
    lines.append("")

    # Outcomes table
    lines.append("## Outcome Distribution")
    lines.append("")
    has_ci = bool(agg.outcome_rates_ci)
    if has_ci:
        lines.append("| Outcome | Count | Share | Mean Steps | 95% CI |")
        lines.append("|---|---:|---:|---:|---|")
    else:
        lines.append("| Outcome | Count | Share | Mean Steps |")
        lines.append("|---|---:|---:|---:|")
    for cls, count in ranked:
        rate = agg.outcome_rates.get(cls, count / n)
        m_steps = agg.mean_steps_per_outcome.get(cls, 0.0)
        label = cls.replace("_", " ").title()
        if has_ci and agg.outcome_rates_ci and cls in agg.outcome_rates_ci:
            lo, hi = agg.outcome_rates_ci[cls]
            lines.append(
                f"| {label} | {count}/{n} | {rate:.1%} | {m_steps:.1f} | [{lo:.1%}, {hi:.1%}] |"
            )
        else:
            lines.append(f"| {label} | {count}/{n} | {rate:.1%} | {m_steps:.1f} |")
    lines.append("")

    # Bifurcation & Divergence
    bifs: list[dict[str, Any]] = divergence.get("bifurcation_steps", [])
    if divergence.get("available") and bifs:
        lines.append("## Key Bifurcation Moments")
        lines.append("")
        lines.append("| Step | State-Space Spread | Spread Jump | Trigger / Diverging Field |")
        lines.append("|---:|---:|---:|---|")
        for b in bifs[:5]:
            lines.append(
                f"| Step {b['step']} | {b['spread']:.3f} | {b['delta']:+.3f} | `{b['reason']}` |"
            )
        lines.append("")

    # Actor quotes
    if selected_quotes:
        lines.append("## Key Actor Perspectives")
        lines.append("")
        for conf, agent, tid, step_num, text in selected_quotes:
            excerpt = text if len(text) <= 220 else text[:217].rstrip() + "..."
            lines.append(
                f'- **`{agent}`** (T{tid}, Step {step_num}, confidence {conf:.0%}): *"{excerpt}"*'
            )
        lines.append("")

    # Representative final chronicles
    chronicles = []
    for t in trajectories[:3]:
        if t.steps and t.steps[-1].resolution and t.steps[-1].resolution.narrative:
            outcome = t.outcome.classification.replace("_", " ") if t.outcome else "unclassified"
            chronicles.append((t.trajectory_id, outcome, t.steps[-1].resolution.narrative.strip()))
    if chronicles:
        lines.append("## Representative Trajectory Endings")
        lines.append("")
        for tid, outcome, nar in chronicles:
            lines.append(f"- **T{tid} (`{outcome}`):** {nar}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
