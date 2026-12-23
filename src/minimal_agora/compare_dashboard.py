"""Editorial Multi-Run Experiment Comparison Dashboard for minimal-agora.

Compares 2+ simulation runs across models or configurations:
- Outcome distributions & pairwise statistical significance (z-test, Cohen's d)
- Token usage, prompt-cache hit rates, and estimated USD cost savings
- Structured-output reliability (proposal capture, retries, fallbacks, schema health)
- Trajectory divergence & wildcard dynamics
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from minimal_agora.analysis import compare_runs
from minimal_agora.dashboard import (
    _collect_divergence_data,
    _collect_quality_summary,
    _collect_replay_data,
    _load_dashboard_trajectories,
)
from minimal_agora.loop import estimate_token_cost
from minimal_agora.scenario_diff import diff_run_dirs
from minimal_agora.stats_utils import fisher_exact_two_sided, wilson_ci


def _collect_run_metrics(run_dir: Path) -> dict[str, Any]:
    trajectories = _load_dashboard_trajectories(run_dir)
    if not trajectories:
        raise ValueError(f"No trajectories found in {run_dir}")

    n = len(trajectories)
    total_steps = sum(len(t.steps) for t in trajectories)
    mean_steps = total_steps / n if n else 0.0

    # Outcomes
    outcome_counts: dict[str, int] = {}
    for t in trajectories:
        cls = t.outcome.classification if t.outcome else "unclassified"
        outcome_counts[cls] = outcome_counts.get(cls, 0) + 1
    outcomes = {
        k: {
            "count": v,
            "rate": round(v / n, 4),
            "ci_95": list(wilson_ci(v, n)),
        }
        for k, v in sorted(outcome_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    }

    # Tokens, caching, and cost savings
    total_input = 0
    total_output = 0
    total_cache_read = 0
    estimated_cost = 0.0
    uncached_cost = 0.0
    models_seen: set[str] = set()

    for t in trajectories:
        if t.total_tokens:
            models_seen.update(t.total_tokens.get("models", []))
        has_step_calls = False
        for step in t.steps:
            if step.token_usage and step.token_usage.agent_calls:
                has_step_calls = True
                for call in step.token_usage.agent_calls:
                    total_input += call.input_tokens
                    total_output += call.output_tokens
                    total_cache_read += call.cache_read_tokens
                    if call.model:
                        models_seen.add(call.model)
                    estimated_cost += estimate_token_cost(
                        call.input_tokens,
                        call.output_tokens,
                        call.model,
                        cache_read_tokens=call.cache_read_tokens,
                    )
                    uncached_cost += estimate_token_cost(
                        call.input_tokens,
                        call.output_tokens,
                        call.model,
                        cache_read_tokens=0,
                    )
        if not has_step_calls and t.total_tokens:
            t_in = int(t.total_tokens.get("total_input_tokens", 0))
            t_out = int(t.total_tokens.get("total_output_tokens", 0))
            t_cache = int(t.total_tokens.get("total_cache_read_tokens", 0))
            total_input += t_in
            total_output += t_out
            total_cache_read += t_cache
            m = next(iter(models_seen), None)
            estimated_cost += float(
                t.total_tokens.get(
                    "estimated_cost_usd",
                    estimate_token_cost(t_in, t_out, m, cache_read_tokens=t_cache),
                )
            )
            uncached_cost += estimate_token_cost(t_in, t_out, m, cache_read_tokens=0)

    cache_hit_rate = round(total_cache_read / total_input, 4) if total_input else 0.0
    cache_savings_usd = max(0.0, uncached_cost - estimated_cost)

    # Quality & reliability
    quality = _collect_quality_summary(trajectories) or {
        "expected_proposals": 0,
        "parsed_proposals": 0,
        "dropped_proposals": 0,
        "proposal_capture_rate": 1.0,
        "parse_retries": 0,
        "fallback_resolutions": 0,
        "schema_warnings": 0,
        "schema_rejections": 0,
    }

    # Divergence & wildcards
    replay = _collect_replay_data(trajectories, run_dir)
    div = _collect_divergence_data(trajectories, replay, [])
    spreads = [entry["spread"] for entry in div.get("step_spread", [])]
    peak_spread = round(max(spreads), 4) if spreads else 0.0
    mean_spread = round(sum(spreads) / len(spreads), 4) if spreads else 0.0
    total_wildcards = sum(
        1 for r in replay for step in r.get("steps", []) if step.get("wildcard") is not None
    )

    return {
        "name": run_dir.name,
        "scenario": trajectories[0].scenario_name,
        "n_trajectories": n,
        "total_steps": total_steps,
        "mean_steps": round(mean_steps, 2),
        "outcomes": outcomes,
        "tokens": {
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "total_tokens": total_input + total_output,
            "cache_read_tokens": total_cache_read,
            "cache_hit_rate": cache_hit_rate,
            "estimated_cost_usd": round(estimated_cost, 4),
            "cost_per_trajectory_usd": round(estimated_cost / n, 4) if n else 0.0,
            "cache_savings_usd": round(cache_savings_usd, 4),
            "models": sorted(models_seen),
        },
        "quality": quality,
        "divergence": {
            "peak_spread": peak_spread,
            "mean_spread": mean_spread,
            "n_bifurcations": len(div.get("bifurcation_steps", [])),
            "wildcards_per_trajectory": round(total_wildcards / n, 2) if n else 0.0,
            "step_spread": div.get("step_spread", []),
        },
        "_trajectories": trajectories,
    }


def collect_experiment_comparison(
    run_dirs: list[Path],
    *,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Collect cross-run comparison metrics and pairwise statistical tests for 2+ runs."""
    if len(run_dirs) < 2:
        raise ValueError("At least two run directories are required for comparison")

    raw_runs = [_collect_run_metrics(Path(d)) for d in run_dirs]
    all_outcomes = sorted({cls for r in raw_runs for cls in r["outcomes"]})

    pairwise: list[dict[str, Any]] = []
    config_diffs: list[dict[str, Any]] = []
    for i in range(len(raw_runs)):
        for j in range(i + 1, len(raw_runs)):
            run_a = raw_runs[i]
            run_b = raw_runs[j]
            comp = compare_runs(
                run_a["_trajectories"],
                run_b["_trajectories"],
                name_a=run_a["name"],
                name_b=run_b["name"],
                alpha=alpha,
            )
            dumped = comp.model_dump()
            n_a = int(run_a["n_trajectories"])
            n_b = int(run_b["n_trajectories"])
            for oc in dumped.get("outcome_comparisons", []):
                cat = oc["category"]
                ka = int(run_a["outcomes"].get(cat, {}).get("count", 0))
                kb = int(run_b["outcomes"].get(cat, {}).get("count", 0))
                exact_p = fisher_exact_two_sided(ka, n_a, kb, n_b)
                oc["ci_a"] = list(wilson_ci(ka, n_a))
                oc["ci_b"] = list(wilson_ci(kb, n_b))
                oc["exact_p_value"] = exact_p
                oc["exact_significant"] = exact_p < alpha
            pairwise.append(dumped)
            try:
                config_diffs.append(diff_run_dirs(Path(run_dirs[i]), Path(run_dirs[j])))
            except (
                FileNotFoundError,
                ValueError,
                OSError,
                TypeError,
                RecursionError,
                yaml.YAMLError,
            ):
                pass

    runs = [{k: v for k, v in r.items() if k != "_trajectories"} for r in raw_runs]

    # Executive highlights
    costed = [r for r in runs if r["tokens"]["total_tokens"] > 0]
    lowest_cost = (
        min(costed, key=lambda r: r["tokens"]["cost_per_trajectory_usd"]) if costed else None
    )
    best_cache = max(runs, key=lambda r: r["tokens"]["cache_hit_rate"])
    best_reliability = max(runs, key=lambda r: r["quality"]["proposal_capture_rate"])
    most_divergent = max(runs, key=lambda r: r["divergence"]["peak_spread"])

    highlights = {
        "lowest_cost_run": lowest_cost["name"] if lowest_cost else None,
        "lowest_cost_per_traj": (
            lowest_cost["tokens"]["cost_per_trajectory_usd"] if lowest_cost else 0.0
        ),
        "best_cache_run": best_cache["name"]
        if best_cache["tokens"]["cache_hit_rate"] > 0
        else None,
        "best_cache_hit_rate": best_cache["tokens"]["cache_hit_rate"],
        "best_reliability_run": best_reliability["name"],
        "best_capture_rate": best_reliability["quality"]["proposal_capture_rate"],
        "most_divergent_run": most_divergent["name"],
        "highest_peak_spread": most_divergent["divergence"]["peak_spread"],
    }

    return {
        "runs": runs,
        "all_outcomes": all_outcomes,
        "pairwise": pairwise,
        "config_diffs": config_diffs,
        "highlights": highlights,
        "alpha": alpha,
    }


_COMPARE_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>minimal-agora — Experiment Comparator</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<style>
  :root[data-theme="dark"] {
    --bg: #080a0f;
    --bg-glow: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(229, 184, 75, 0.09), transparent 65%);
    --card-bg: #10141d;
    --card-bg-alt: #161c28;
    --text: #dce3ee;
    --text-heading: #f8fafc;
    --text-muted: #7c89a0;
    --text-secondary: #9fb0c8;
    --border: rgba(255, 255, 255, 0.07);
    --border-light: rgba(255, 255, 255, 0.14);
    --accent: #e5b84b;
    --accent-soft: rgba(229, 184, 75, 0.14);
    --teal: #38bdf8;
    --emerald: #34d399;
    --rose: #fb7185;
    --violet: #a78bfa;
    --grid: rgba(255, 255, 255, 0.06);
    --shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
  }
  :root[data-theme="light"] {
    --bg: #f6f5f0;
    --bg-glow: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(180, 130, 30, 0.07), transparent 65%);
    --card-bg: #ffffff;
    --card-bg-alt: #f1f0ea;
    --text: #1f2937;
    --text-heading: #0f172a;
    --text-muted: #64748b;
    --text-secondary: #475569;
    --border: rgba(15, 23, 42, 0.08);
    --border-light: rgba(15, 23, 42, 0.14);
    --accent: #b47b12;
    --accent-soft: rgba(180, 123, 18, 0.12);
    --teal: #0284c7;
    --emerald: #059669;
    --rose: #e11d48;
    --violet: #7c3aed;
    --grid: rgba(15, 23, 42, 0.07);
    --shadow: 0 4px 20px rgba(15, 23, 42, 0.06);
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', 'Segoe UI', system-ui, sans-serif;
    background: var(--bg);
    background-image: var(--bg-glow);
    background-attachment: fixed;
    color: var(--text);
    padding: 26px 32px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  .header {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 6px;
    flex-wrap: wrap;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 30px;
    height: 30px;
    border-radius: 8px;
    background: var(--accent-soft);
    border: 1px solid var(--accent);
    color: var(--accent);
    font-weight: 700;
  }
  h1 { font-size: 1.55rem; font-weight: 700; letter-spacing: -0.025em; color: var(--text-heading); }
  .subtitle { color: var(--text-muted); font-size: 0.85rem; margin-bottom: 22px; }
  .controls { margin-left: auto; display: flex; gap: 8px; }
  .btn {
    background: var(--card-bg-alt);
    color: var(--text);
    border: 1px solid var(--border-light);
    border-radius: 8px;
    padding: 6px 11px;
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
  }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  .highlights {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }
  .hl-card {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-top: 2px solid var(--accent);
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: var(--shadow);
  }
  .hl-kicker {
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-muted);
    margin-bottom: 4px;
  }
  .hl-val {
    font-size: 1.25rem;
    font-weight: 700;
    color: var(--text-heading);
    font-variant-numeric: tabular-nums;
  }
  .hl-sub { font-size: 0.76rem; color: var(--text-secondary); margin-top: 2px; }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
    gap: 18px;
    margin-bottom: 18px;
  }
  @media (max-width: 560px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 18px 20px;
    box-shadow: var(--shadow);
  }
  .card h2 {
    font-size: 0.78rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-secondary);
    margin-bottom: 14px;
  }
  canvas { max-height: 290px; }
  .table-wrap { overflow-x: auto; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.78rem;
    font-variant-numeric: tabular-nums;
  }
  th, td {
    padding: 9px 10px;
    text-align: left;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  th {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    color: var(--text-muted);
    font-weight: 700;
  }
  .pill {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.7rem;
    font-weight: 650;
  }
  .pill.good { background: rgba(52, 211, 153, 0.14); color: var(--emerald); }
  .pill.warn { background: var(--accent-soft); color: var(--accent); }
  .pill.sig { background: rgba(251, 113, 133, 0.15); color: var(--rose); }
  .footer { text-align: center; padding: 18px 0 4px; font-size: 0.72rem; color: var(--text-muted); }
</style>
</head>
<body>
<div class="header">
  <span class="brand">&#923;</span>
  <h1>Experiment Comparator</h1>
  <div class="controls">
    <button class="btn" id="print-btn" title="Print or save PDF">Print / PDF</button>
    <button class="btn" id="theme-btn" title="Toggle theme (T)">&#9790;</button>
  </div>
</div>
<p class="subtitle" id="subtitle"></p>

<section class="highlights" id="highlights"></section>

<div class="grid">
  <div class="card">
    <h2>Outcome Distribution Across Runs</h2>
    <canvas id="outcomes-chart"></canvas>
  </div>
  <div class="card">
    <h2>State-Space Divergence Over Time</h2>
    <canvas id="divergence-chart"></canvas>
  </div>
</div>

<div class="grid">
  <div class="card">
    <h2>Cost per Trajectory &amp; Prompt-Cache Savings</h2>
    <canvas id="cost-chart"></canvas>
  </div>
  <div class="card">
    <h2>Structured Output Reliability</h2>
    <canvas id="quality-chart"></canvas>
  </div>
</div>

<div class="card" style="margin-bottom:18px">
  <h2>Run-by-Run Scorecard</h2>
  <div class="table-wrap" id="scorecard-table"></div>
</div>

<div class="card" style="margin-bottom:18px">
  <h2>Pairwise Statistical Significance</h2>
  <div class="table-wrap" id="pairwise-table"></div>
</div>

<div class="card" id="config-diff-card">
  <h2>Scenario &amp; Config Diff</h2>
  <div class="table-wrap" id="config-diff-table"></div>
</div>

<div class="footer">minimal-agora Experiment Comparator &bull; press T to toggle theme</div>

<script>
const DATA = __DATA_PLACEHOLDER__;
const COLORS = ['#38bdf8', '#e5b84b', '#34d399', '#fb7185', '#a78bfa', '#f97316', '#2dd4bf'];
const charts = {};

function esc(s) {
  return String(s == null ? '' : s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function fmtTokens(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}

function getColors() {
  const cs = getComputedStyle(document.documentElement);
  return {
    grid: cs.getPropertyValue('--grid').trim(),
    text: cs.getPropertyValue('--text-secondary').trim(),
    muted: cs.getPropertyValue('--text-muted').trim(),
  };
}

function renderAll() {
  const runs = DATA.runs || [];
  const hl = DATA.highlights || {};
  const tc = getColors();

  document.getElementById('subtitle').textContent =
    `Comparing ${runs.length} runs: ${runs.map(r => r.name).join(' · ')} (alpha = ${DATA.alpha})`;

  // Executive highlights
  const cards = [];
  if (hl.lowest_cost_run) {
    cards.push(`<div class="hl-card"><div class="hl-kicker">Lowest Cost / Trajectory</div><div class="hl-val">$${hl.lowest_cost_per_traj.toFixed(4)}</div><div class="hl-sub">${esc(hl.lowest_cost_run)}</div></div>`);
  }
  cards.push(`<div class="hl-card"><div class="hl-kicker">Top Prompt-Cache Hit Rate</div><div class="hl-val">${(hl.best_cache_hit_rate * 100).toFixed(1)}%</div><div class="hl-sub">${esc(hl.best_cache_run || 'No cache hits recorded')}</div></div>`);
  cards.push(`<div class="hl-card"><div class="hl-kicker">Highest Proposal Capture</div><div class="hl-val">${(hl.best_capture_rate * 100).toFixed(1)}%</div><div class="hl-sub">${esc(hl.best_reliability_run)}</div></div>`);
  cards.push(`<div class="hl-card"><div class="hl-kicker">Highest Peak Divergence</div><div class="hl-val">${hl.highest_peak_spread.toFixed(3)}</div><div class="hl-sub">${esc(hl.most_divergent_run)}</div></div>`);
  document.getElementById('highlights').innerHTML = cards.join('');

  Object.values(charts).forEach(c => c.destroy());

  // 1. Outcome distributions
  const outcomes = DATA.all_outcomes || [];
  charts.outcomes = new Chart(document.getElementById('outcomes-chart'), {
    type: 'bar',
    data: {
      labels: outcomes.map(o => o.replaceAll('_', ' ')),
      datasets: runs.map((r, i) => ({
        label: r.name,
        data: outcomes.map(o => ((r.outcomes[o] ? r.outcomes[o].rate : 0) * 100)),
        backgroundColor: COLORS[i % COLORS.length] + 'aa',
        borderColor: COLORS[i % COLORS.length],
        borderWidth: 1,
        borderRadius: 5,
      })),
    },
    options: {
      responsive: true,
      scales: {
        x: { grid: { color: tc.grid }, ticks: { color: tc.text } },
        y: { min: 0, max: 100, grid: { color: tc.grid }, ticks: { color: tc.muted, callback: v => v + '%' } },
      },
      plugins: {
        legend: { labels: { color: tc.text } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const r = runs[ctx.datasetIndex];
              const key = outcomes[ctx.dataIndex];
              const info = r && r.outcomes ? r.outcomes[key] : null;
              const ci = info && info.ci_95 ? ` [95% CI ${(info.ci_95[0] * 100).toFixed(1)}%–${(info.ci_95[1] * 100).toFixed(1)}%]` : '';
              return `${ctx.dataset.label}: ${ctx.parsed.y.toFixed(1)}%${ci}`;
            },
          },
        },
      },
    },
  });

  // 2. Divergence timelines
  charts.div = new Chart(document.getElementById('divergence-chart'), {
    type: 'line',
    data: {
      datasets: runs.map((r, i) => ({
        label: r.name,
        data: (r.divergence.step_spread || []).map(s => ({ x: s.step, y: s.spread })),
        borderColor: COLORS[i % COLORS.length],
        backgroundColor: COLORS[i % COLORS.length] + '22',
        fill: false,
        tension: 0.3,
        borderWidth: 2.2,
        pointRadius: 2,
      })),
    },
    options: {
      responsive: true,
      scales: {
        x: { type: 'linear', grid: { color: tc.grid }, ticks: { color: tc.muted, callback: v => 'S' + v } },
        y: { min: 0, max: 1, grid: { color: tc.grid }, ticks: { color: tc.muted } },
      },
      plugins: { legend: { labels: { color: tc.text } } },
    },
  });

  // 3. Cost & Cache chart
  charts.cost = new Chart(document.getElementById('cost-chart'), {
    type: 'bar',
    data: {
      labels: runs.map(r => r.name),
      datasets: [
        {
          label: 'Est. Cost / Traj ($)',
          data: runs.map(r => r.tokens.cost_per_trajectory_usd),
          backgroundColor: '#38bdf8aa',
          borderColor: '#38bdf8',
          borderWidth: 1,
          borderRadius: 5,
          yAxisID: 'y',
        },
        {
          label: 'Cache Hit (%)',
          data: runs.map(r => r.tokens.cache_hit_rate * 100),
          backgroundColor: '#34d399aa',
          borderColor: '#34d399',
          borderWidth: 1,
          borderRadius: 5,
          yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      scales: {
        x: { grid: { color: tc.grid }, ticks: { color: tc.text } },
        y: { position: 'left', grid: { color: tc.grid }, ticks: { color: tc.muted, callback: v => '$' + v } },
        y1: { position: 'right', min: 0, max: 100, grid: { drawOnChartArea: false }, ticks: { color: tc.muted, callback: v => v + '%' } },
      },
      plugins: { legend: { labels: { color: tc.text } } },
    },
  });

  // 4. Quality chart
  charts.quality = new Chart(document.getElementById('quality-chart'), {
    type: 'bar',
    data: {
      labels: runs.map(r => r.name),
      datasets: [
        {
          label: 'Proposal Capture (%)',
          data: runs.map(r => r.quality.proposal_capture_rate * 100),
          backgroundColor: '#e5b84baa',
          borderColor: '#e5b84b',
          borderWidth: 1,
          borderRadius: 5,
        },
      ],
    },
    options: {
      responsive: true,
      scales: {
        x: { grid: { color: tc.grid }, ticks: { color: tc.text } },
        y: { min: 0, max: 100, grid: { color: tc.grid }, ticks: { color: tc.muted, callback: v => v + '%' } },
      },
      plugins: { legend: { labels: { color: tc.text } } },
    },
  });

  // Scorecard table
  const rows = runs.map(r => {
    const cap = (r.quality.proposal_capture_rate * 100).toFixed(1) + '%';
    const capClass = r.quality.proposal_capture_rate >= 0.95 ? 'good' : 'warn';
    const models = (r.tokens.models || []).join(', ') || '—';
    return `<tr>
      <td><strong>${esc(r.name)}</strong></td>
      <td>${esc(models)}</td>
      <td>${r.n_trajectories}</td>
      <td>${r.mean_steps.toFixed(1)}</td>
      <td>${fmtTokens(r.tokens.total_tokens)}</td>
      <td>${(r.tokens.cache_hit_rate * 100).toFixed(1)}% ($${r.tokens.cache_savings_usd.toFixed(4)} saved)</td>
      <td>$${r.tokens.estimated_cost_usd.toFixed(4)}</td>
      <td><span class="pill ${capClass}">${cap}</span></td>
      <td>${r.quality.fallback_resolutions} / ${r.quality.schema_warnings}</td>
      <td>${r.divergence.peak_spread.toFixed(3)}</td>
    </tr>`;
  }).join('');
  document.getElementById('scorecard-table').innerHTML = `<table>
    <thead><tr>
      <th>Run</th><th>Models</th><th>Traj</th><th>Mean Steps</th><th>Tokens</th>
      <th>Prompt Cache</th><th>Est. Cost</th><th>Capture</th><th>Fallbacks / Schema Warn</th><th>Peak Div</th>
    </tr></thead>
    <tbody>${rows}</tbody>
  </table>`;

  // Pairwise table
  const pairRows = [];
  (DATA.pairwise || []).forEach(p => {
    (p.outcome_comparisons || []).forEach(c => {
      const isSig = c.exact_significant != null
        ? Boolean(c.exact_significant)
        : Boolean(c.significant);
      const sigPill = isSig
        ? '<span class="pill sig">significant *</span>'
        : '<span class="pill good">n.s. (small-n)</span>';
      const ciA = c.ci_a ? ` [${(c.ci_a[0] * 100).toFixed(0)}%–${(c.ci_a[1] * 100).toFixed(0)}%]` : '';
      const ciB = c.ci_b ? ` [${(c.ci_b[0] * 100).toFixed(0)}%–${(c.ci_b[1] * 100).toFixed(0)}%]` : '';
      const exactNum = Number(c.exact_p_value);
      const exactP = c.exact_p_value != null && Number.isFinite(exactNum) ? `p = ${exactNum.toFixed(4)}` : '—';
      const zNum = Number(c.p_value);
      const zP = c.p_value != null && Number.isFinite(zNum) ? `p = ${zNum.toFixed(4)}` : '—';
      pairRows.push(`<tr>
        <td><strong>${esc(p.run_a_name)}</strong> vs <strong>${esc(p.run_b_name)}</strong></td>
        <td>${esc(c.category.replaceAll('_', ' '))}</td>
        <td>${(c.rate_a * 100).toFixed(1)}%${ciA} vs ${(c.rate_b * 100).toFixed(1)}%${ciB}</td>
        <td>${exactP}</td>
        <td>${zP}</td>
        <td>${sigPill}</td>
      </tr>`);
    });
  });
  document.getElementById('pairwise-table').innerHTML = pairRows.length
    ? `<table><thead><tr><th>Pair</th><th>Outcome</th><th>Rates (95% Wilson CI)</th><th>Exact p (Fisher)</th><th>z-test p</th><th>Significance</th></tr></thead><tbody>${pairRows.join('')}</tbody></table>`
    : '<p style="color:var(--text-muted);font-size:0.82rem">No pairwise comparisons available.</p>';

  // Scenario & Config Diff table
  const diffRows = [];
  const fmtVal = (v) => (typeof v === 'object' && v !== null) ? JSON.stringify(v) : String(v);
  (DATA.config_diffs || []).forEach(d => {
    const pairLabel = `<strong>${esc(d.scenario_a)}</strong> &rarr; <strong>${esc(d.scenario_b)}</strong>`;
    if (d.source === 'unavailable') {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">n/a</span></td><td colspan="3" style="color:var(--text-muted)">Config metadata unavailable for one or both runs</td></tr>`);
      return;
    }
    const srcLabel = d.source === 'scenario_yaml' ? 'scenario.yaml' : 'run metadata';
    if (!d.has_changes) {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill good">${esc(srcLabel)}</span></td><td colspan="3" style="color:var(--text-muted)">No structural config differences detected</td></tr>`);
      return;
    }
    (d.config || []).forEach(item => {
      if (item.details && typeof item.details === 'object') {
        const det = item.details;
        const parts = [];
        if ((det.added || []).length) parts.push(`+ ${det.added.join(', ')}`);
        if ((det.removed || []).length) parts.push(`- ${det.removed.join(', ')}`);
        Object.entries(det.changed || {}).forEach(([k, f]) => parts.push(`~ ${k} (${Object.keys(f).join(', ')})`));
        diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">config</span></td><td><code>${esc(item.field)}</code></td><td colspan="2">${esc(parts.join(' · ') || 'modified')}</td></tr>`);
      } else {
        diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">config</span></td><td><code>${esc(item.field)}</code></td><td>${esc(fmtVal(item.old))}</td><td>${esc(fmtVal(item.new))}</td></tr>`);
      }
    });
    const st = d.initial_state || {};
    Object.entries(st.added || {}).forEach(([k, v]) => {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill good">state +</span></td><td><code>${esc(k)}</code></td><td>&mdash;</td><td>${esc(fmtVal(v))}</td></tr>`);
    });
    Object.entries(st.removed || {}).forEach(([k, v]) => {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill sig">state -</span></td><td><code>${esc(k)}</code></td><td>${esc(fmtVal(v))}</td><td>&mdash;</td></tr>`);
    });
    Object.entries(st.changed || {}).forEach(([k, ch]) => {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">state ~</span></td><td><code>${esc(k)}</code></td><td>${esc(fmtVal(ch.old))}</td><td>${esc(fmtVal(ch.new))}</td></tr>`);
    });
    const ag = d.agents || {};
    (ag.added || []).forEach(n => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill good">agent +</span></td><td><code>${esc(n)}</code></td><td>&mdash;</td><td>added</td></tr>`));
    (ag.removed || []).forEach(n => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill sig">agent -</span></td><td><code>${esc(n)}</code></td><td>removed</td><td>&mdash;</td></tr>`));
    Object.entries(ag.changed || {}).forEach(([n, fields]) => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">agent ~</span></td><td><code>${esc(n)}</code></td><td colspan="2">${esc(Object.keys(fields).join(', '))}</td></tr>`));
    const wc = d.wildcards || {};
    (wc.added || []).forEach(n => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill good">wildcard +</span></td><td><code>${esc(n)}</code></td><td>&mdash;</td><td>added</td></tr>`));
    (wc.removed || []).forEach(n => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill sig">wildcard -</span></td><td><code>${esc(n)}</code></td><td>removed</td><td>&mdash;</td></tr>`));
    Object.entries(wc.changed || {}).forEach(([n, fields]) => diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">wildcard ~</span></td><td><code>${esc(n)}</code></td><td colspan="2">${esc(Object.keys(fields).join(', '))}</td></tr>`));
    if (wc.order_changed) {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">wildcard ~</span></td><td><code>order</code></td><td colspan="2">wildcard priority order changed</td></tr>`);
    }
    (d.termination || []).forEach(item => {
      diffRows.push(`<tr><td>${pairLabel}</td><td><span class="pill warn">termination</span></td><td><code>${esc(item.field)}</code></td><td>${esc(fmtVal(item.old))}</td><td>${esc(fmtVal(item.new))}</td></tr>`);
    });
  });
  document.getElementById('config-diff-table').innerHTML = diffRows.length
    ? `<table><thead><tr><th>Pair</th><th>Section</th><th>Field / Entity</th><th>Base (A)</th><th>Target (B)</th></tr></thead><tbody>${diffRows.join('')}</tbody></table>`
    : '<p style="color:var(--text-muted);font-size:0.82rem">No scenario or run config metadata available to diff.</p>';
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme');
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  document.getElementById('theme-btn').textContent = next === 'dark' ? '\\u263e' : '\\u2600';
  renderAll();
}
document.getElementById('theme-btn').addEventListener('click', toggleTheme);
document.getElementById('print-btn').addEventListener('click', () => window.print());
document.addEventListener('keydown', e => {
  if (e.key === 't' || e.key === 'T') toggleTheme();
});

renderAll();
</script>
</body>
</html>"""


def render_comparison_html(
    run_dirs: list[Path],
    *,
    alpha: float = 0.05,
) -> str:
    """Render standalone editorial HTML comparison dashboard for 2+ runs as a string."""
    data = collect_experiment_comparison(run_dirs, alpha=alpha)
    payload = json.dumps(data, default=str).replace("<", "\\u003c")
    return _COMPARE_HTML_TEMPLATE.replace("__DATA_PLACEHOLDER__", payload)


def generate_comparison_dashboard(
    run_dirs: list[Path],
    output_path: Path | None = None,
    *,
    alpha: float = 0.05,
) -> Path:
    """Generate a standalone editorial HTML comparison dashboard for 2+ runs."""
    html = render_comparison_html(run_dirs, alpha=alpha)
    out = output_path or (Path(run_dirs[0]).parent / "comparison_dashboard.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out
