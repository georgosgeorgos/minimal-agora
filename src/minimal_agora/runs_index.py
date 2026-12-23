"""Editorial HTML Runs Hub (index.html) generator for minimal-agora."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from minimal_agora.brief import generate_executive_brief
from minimal_agora.compare_dashboard import _collect_run_metrics
from minimal_agora.dashboard import _load_dashboard_trajectories
from minimal_agora.templates import list_scenario_templates


def _load_sweep_entry(sweep_dir: Path, runs_root: Path) -> dict[str, Any] | None:
    root_resolved = runs_root.resolve()
    sweep_resolved = sweep_dir.resolve()
    if not sweep_resolved.is_relative_to(root_resolved):
        return None
    summary_path = sweep_dir / "sweep_summary.json"
    if not summary_path.is_file() or not summary_path.resolve().is_relative_to(root_resolved):
        return None
    try:
        raw = json.loads(summary_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None

    rel_prefix = "" if sweep_resolved == root_resolved else f"{sweep_dir.name}/"
    raw_sensitivity = raw.get("sensitivity")
    sensitivity = raw_sensitivity if isinstance(raw_sensitivity, dict) else {}
    raw_params = sensitivity.get("parameters")
    params_map = raw_params if isinstance(raw_params, dict) else {}
    top_param = sensitivity.get("most_sensitive_parameter")
    top_swing = 0.0
    top_min_p: float | None = None
    top_significant = False
    if isinstance(top_param, str) and top_param in params_map:
        param_info = params_map[top_param]
        if isinstance(param_info, dict):
            top_swing = float(param_info.get("max_outcome_swing") or 0.0)
            raw_min_p = param_info.get("min_adjusted_p_value", param_info.get("min_p_value"))
            if isinstance(raw_min_p, (int, float)) and not isinstance(raw_min_p, bool):
                top_min_p = round(float(raw_min_p), 6)
            top_significant = bool(param_info.get("significant", False))

    raw_runs = raw.get("runs")
    run_items = [r for r in raw_runs if isinstance(r, dict)] if isinstance(raw_runs, list) else []

    return {
        "dirname": "." if not rel_prefix else sweep_dir.name,
        "scenario": str(raw.get("scenario") or sweep_dir.name),
        "mock": bool(raw.get("mock", False)),
        "n_grid_points": len(run_items),
        "grid": raw.get("grid") if isinstance(raw.get("grid"), dict) else {},
        "most_sensitive_parameter": top_param if isinstance(top_param, str) else None,
        "max_outcome_swing": round(top_swing, 4),
        "min_p_value": top_min_p,
        "significant": top_significant,
        "sensitivity": sensitivity,
        "runs": [
            {
                "name": str(r.get("name") or ""),
                "overrides": r.get("overrides") if isinstance(r.get("overrides"), dict) else {},
                "leading_outcome": str(r.get("leading_outcome") or "unclassified"),
                "leading_rate": float(r.get("leading_rate") or 0.0),
                "estimated_cost_usd": float(r.get("estimated_cost_usd") or 0.0),
                "cache_hit_rate": float(r.get("cache_hit_rate") or 0.0),
            }
            for r in run_items
        ],
        "links": {
            "index": f"{rel_prefix}index.html" if (sweep_dir / "index.html").is_file() else None,
            "comparison": (
                f"{rel_prefix}comparison_dashboard.html"
                if (sweep_dir / "comparison_dashboard.html").is_file()
                else None
            ),
            "summary_md": (
                f"{rel_prefix}sweep_summary.md"
                if (sweep_dir / "sweep_summary.md").is_file()
                else None
            ),
        },
    }


def collect_sweeps_index(runs_dir: Path) -> dict[str, Any]:
    """Discover all ``sweep_summary.json`` directories at or directly under ``runs_dir``."""
    runs_dir = Path(runs_dir)
    if not runs_dir.is_dir():
        raise ValueError(f"Runs directory not found: {runs_dir}")

    root_resolved = runs_dir.resolve()
    sweeps: list[dict[str, Any]] = []
    root_sweep = _load_sweep_entry(runs_dir, runs_dir)
    if root_sweep is not None:
        sweeps.append(root_sweep)

    for child in sorted(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if not child.resolve().is_relative_to(root_resolved):
            continue
        entry = _load_sweep_entry(child, runs_dir)
        if entry is not None:
            sweeps.append(entry)

    return {
        "runs_dir": runs_dir.name,
        "n_sweeps": len(sweeps),
        "sweeps": sweeps,
    }


def collect_runs_index(
    runs_dir: Path,
    *,
    generate_briefs: bool = False,
) -> dict[str, Any]:
    """Scan ``runs_dir`` and collect summary metrics and artifact links for every run."""
    runs_dir = Path(runs_dir)
    if not runs_dir.is_dir():
        raise ValueError(f"Runs directory not found: {runs_dir}")

    root_resolved = runs_dir.resolve()
    entries: list[dict[str, Any]] = []
    for child in sorted(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if not child.resolve().is_relative_to(root_resolved):
            continue
        trajectories = _load_dashboard_trajectories(child)
        if not trajectories:
            continue

        metrics = _collect_run_metrics(child)
        outcomes = metrics["outcomes"]
        if outcomes:
            lead_name, lead_info = next(iter(outcomes.items()))
            leading_outcome = lead_name
            leading_rate = lead_info["rate"]
        else:
            leading_outcome = "unclassified"
            leading_rate = 0.0

        brief_path = child / "brief.md"
        brief_text = ""
        if generate_briefs and not brief_path.is_file():
            brief_text = generate_executive_brief(child)
            brief_path.write_text(brief_text)
        elif brief_path.is_file():
            try:
                brief_text = brief_path.read_text()
            except OSError:
                brief_text = ""

        dash_rel = f"{child.name}/dashboard.html" if (child / "dashboard.html").is_file() else None
        exp_rel = f"{child.name}/explorer.html" if (child / "explorer.html").is_file() else None
        brief_rel = f"{child.name}/brief.md" if brief_path.is_file() else None
        report_rel = f"{child.name}/report.json" if (child / "report.json").is_file() else None

        updated_iso = datetime.fromtimestamp(child.stat().st_mtime, tz=UTC).strftime(
            "%Y-%m-%d %H:%M UTC"
        )

        entries.append(
            {
                "dirname": child.name,
                "scenario": metrics["scenario"],
                "n_trajectories": metrics["n_trajectories"],
                "mean_steps": metrics["mean_steps"],
                "total_steps": metrics["total_steps"],
                "updated_at": updated_iso,
                "mtime": child.stat().st_mtime,
                "leading_outcome": leading_outcome,
                "leading_rate": leading_rate,
                "outcomes": outcomes,
                "models": metrics["tokens"]["models"],
                "total_tokens": metrics["tokens"]["total_tokens"],
                "cache_hit_rate": metrics["tokens"]["cache_hit_rate"],
                "estimated_cost_usd": metrics["tokens"]["estimated_cost_usd"],
                "cache_savings_usd": metrics["tokens"]["cache_savings_usd"],
                "proposal_capture_rate": metrics["quality"]["proposal_capture_rate"],
                "peak_divergence": metrics["divergence"]["peak_spread"],
                "links": {
                    "dashboard": dash_rel,
                    "explorer": exp_rel,
                    "brief": brief_rel,
                    "report": report_rel,
                },
                "brief_markdown": brief_text[:6000] if brief_text else "",
            }
        )

    comparison_rel = (
        "comparison_dashboard.html" if (runs_dir / "comparison_dashboard.html").is_file() else None
    )

    totals = {
        "n_runs": len(entries),
        "total_trajectories": sum(e["n_trajectories"] for e in entries),
        "total_tokens": sum(e["total_tokens"] for e in entries),
        "total_cost_usd": round(sum(e["estimated_cost_usd"] for e in entries), 4),
        "total_cache_savings_usd": round(sum(e["cache_savings_usd"] for e in entries), 4),
    }

    sweeps = collect_sweeps_index(runs_dir)["sweeps"]

    return {
        "runs_dir": runs_dir.name,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "comparison_dashboard": comparison_rel,
        "totals": totals,
        "runs": entries,
        "sweeps": sweeps,
        "templates": list_scenario_templates(),
    }


_INDEX_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>minimal-agora — Runs Hub</title>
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
    --shadow: 0 4px 20px rgba(15, 23, 42, 0.06);
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', 'Segoe UI', system-ui, sans-serif;
    background: var(--bg);
    background-image: var(--bg-glow);
    background-attachment: fixed;
    color: var(--text);
    padding: 28px 34px;
    line-height: 1.5;
    max-width: 1380px;
    margin: 0 auto;
    -webkit-font-smoothing: antialiased;
  }
  .header { display: flex; align-items: center; gap: 12px; margin-bottom: 6px; flex-wrap: wrap; }
  .brand {
    display: inline-flex; align-items: center; justify-content: center;
    width: 32px; height: 32px; border-radius: 9px;
    background: var(--accent-soft); border: 1px solid var(--accent);
    color: var(--accent); font-weight: 700;
  }
  h1 { font-size: 1.65rem; font-weight: 750; letter-spacing: -0.025em; color: var(--text-heading); }
  .subtitle { color: var(--text-muted); font-size: 0.86rem; margin-bottom: 22px; }
  .header-actions { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .btn, .input, .select {
    background: var(--card-bg-alt); color: var(--text);
    border: 1px solid var(--border-light); border-radius: 8px;
    padding: 7px 11px; font-size: 0.82rem; font-family: inherit;
  }
  .btn, .select { cursor: pointer; }
  .btn:hover, .select:hover { border-color: var(--accent); color: var(--accent); }
  .btn-accent {
    background: var(--accent-soft); color: var(--accent);
    border-color: rgba(229, 184, 75, 0.45); font-weight: 650; text-decoration: none;
  }
  .kpis {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 12px; margin-bottom: 20px;
  }
  .kpi {
    background: var(--card-bg); border: 1px solid var(--border);
    border-top: 2px solid var(--accent); border-radius: 12px;
    padding: 14px 16px; box-shadow: var(--shadow);
    font-variant-numeric: tabular-nums;
  }
  .kpi-val { font-size: 1.55rem; font-weight: 750; color: var(--text-heading); }
  .kpi-lbl { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-muted); margin-top: 2px; }
  .toolbar {
    display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 18px;
  }
  .toolbar .input { flex: 1; min-width: 220px; }
  .toolbar .input:focus { outline: none; border-color: var(--accent); }
  .runs-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
    gap: 16px;
  }
  @media (max-width: 520px) { .runs-grid { grid-template-columns: 1fr; } }
  .run-card {
    background: var(--card-bg); border: 1px solid var(--border);
    border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow);
    display: flex; flex-direction: column; gap: 12px;
    transition: transform 0.15s ease, border-color 0.15s ease;
  }
  .run-card:hover { transform: translateY(-2px); border-color: var(--border-light); }
  .run-card.selected { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent), var(--shadow); }
  .run-select-wrap { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
  .run-check { width: 16px; height: 16px; accent-color: var(--accent); cursor: pointer; flex-shrink: 0; }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn:disabled:hover { border-color: var(--border-light); color: var(--text); }
  .sweep-section {
    background: var(--card-bg); border: 1px solid var(--border-light);
    border-top: 2px solid var(--teal); border-radius: 14px;
    padding: 18px 20px; margin-bottom: 20px; box-shadow: var(--shadow);
  }
  .sweep-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; flex-wrap: wrap; margin-bottom: 14px;
  }
  .sweep-head h2 {
    font-size: 0.96rem; font-weight: 700; color: var(--text-heading); letter-spacing: -0.01em;
  }
  .sweep-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .sweep-grid {
    display: grid; grid-template-columns: 1.1fr 1fr; gap: 16px;
  }
  @media (max-width: 900px) { .sweep-grid { grid-template-columns: 1fr; } }
  .sweep-pane {
    background: var(--card-bg-alt); border: 1px solid var(--border);
    border-radius: 10px; padding: 12px 14px; overflow-x: auto;
  }
  .sweep-pane h3 {
    font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.08em;
    color: var(--text-muted); margin-bottom: 10px;
  }
  .sweep-table {
    width: 100%; border-collapse: collapse; font-size: 0.76rem; font-variant-numeric: tabular-nums;
  }
  .sweep-table th, .sweep-table td {
    padding: 6px 8px; text-align: left; border-bottom: 1px solid var(--border); white-space: nowrap;
  }
  .sweep-table th {
    font-size: 0.67rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted);
  }
  .rate-bar {
    display: inline-block; width: 54px; height: 6px; border-radius: 999px;
    background: var(--bg); overflow: hidden; vertical-align: middle; margin-right: 6px;
  }
  .rate-bar-fill { display: block; height: 100%; background: var(--teal); border-radius: 999px; }
  .run-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  .run-title { font-size: 1.02rem; font-weight: 700; color: var(--text-heading); overflow-wrap: anywhere; }
  .run-sub { font-size: 0.74rem; color: var(--text-muted); margin-top: 2px; }
  .pill {
    display: inline-block; padding: 2px 9px; border-radius: 999px;
    font-size: 0.7rem; font-weight: 650; white-space: nowrap;
  }
  .pill-outcome { background: rgba(56, 189, 248, 0.14); color: var(--teal); }
  .pill-good { background: rgba(52, 211, 153, 0.14); color: var(--emerald); }
  .pill-warn { background: var(--accent-soft); color: var(--accent); }
  .meta-grid {
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px;
    padding: 10px 12px; border-radius: 10px; background: var(--card-bg-alt);
    font-variant-numeric: tabular-nums;
  }
  .meta-item span { display: block; font-size: 0.66rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-muted); }
  .meta-item strong { font-size: 0.86rem; color: var(--text-heading); }
  .models-row { font-size: 0.74rem; color: var(--text-secondary); overflow-wrap: anywhere; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: auto; padding-top: 4px; }
  .action-link {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 5px 10px; border-radius: 7px; font-size: 0.76rem; font-weight: 600;
    text-decoration: none; border: 1px solid var(--border-light);
    background: var(--card-bg-alt); color: var(--text); cursor: pointer;
  }
  .action-link:hover { border-color: var(--accent); color: var(--accent); }
  .action-link.primary { background: var(--accent-soft); color: var(--accent); border-color: rgba(229, 184, 75, 0.45); }
  .empty { text-align: center; padding: 48px 20px; color: var(--text-muted); font-style: italic; }
  .modal-backdrop {
    position: fixed; inset: 0; background: rgba(0,0,0,0.68);
    display: none; align-items: center; justify-content: center; padding: 24px; z-index: 50;
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    background: var(--card-bg); border: 1px solid var(--border-light);
    border-radius: 14px; max-width: 780px; width: 100%; max-height: 82vh;
    display: flex; flex-direction: column; box-shadow: var(--shadow);
  }
  .modal-head {
    display: flex; align-items: center; justify-content: space-between;
    padding: 14px 18px; border-bottom: 1px solid var(--border);
  }
  .modal-body {
    padding: 16px 18px; overflow-y: auto;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.79rem; white-space: pre-wrap; color: var(--text); line-height: 1.55;
  }
  .tpl-list {
    padding: 16px 18px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px;
  }
  .tpl-card {
    background: var(--card-bg-alt); border: 1px solid var(--border);
    border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px;
  }
  .tpl-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .tpl-title { font-weight: 700; color: var(--text-heading); font-size: 0.92rem; }
  .tpl-desc { font-size: 0.78rem; color: var(--text-secondary); }
  .tpl-cmd-row {
    display: flex; align-items: center; gap: 8px;
    background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 6px 9px;
  }
  .tpl-cmd-row code {
    flex: 1; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.73rem; color: var(--text); overflow-x: auto; white-space: nowrap;
  }
  .tpl-copy { padding: 3px 8px; font-size: 0.7rem; flex-shrink: 0; }
  .modal-tabs { display: flex; gap: 6px; padding: 10px 18px 0; border-bottom: 1px solid var(--border); }
  .tab-btn {
    background: transparent; color: var(--text-muted); border: none;
    border-bottom: 2px solid transparent; padding: 6px 10px 9px;
    font-size: 0.78rem; font-weight: 650; cursor: pointer;
  }
  .tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
  .val-pane { padding: 14px 18px 18px; overflow-y: auto; display: none; flex-direction: column; gap: 10px; }
  .val-pane.active { display: flex; }
  .val-bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .val-textarea {
    width: 100%; min-height: 200px; resize: vertical;
    background: var(--bg); color: var(--text); border: 1px solid var(--border-light);
    border-radius: 8px; padding: 10px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.76rem; line-height: 1.5;
  }
  .val-textarea:focus { outline: none; border-color: var(--accent); }
  .val-result {
    background: var(--card-bg-alt); border: 1px solid var(--border);
    border-radius: 9px; padding: 10px 12px; font-size: 0.78rem; display: none;
  }
  .val-result.open { display: block; }
  .val-issues { margin-top: 8px; padding-left: 16px; display: flex; flex-direction: column; gap: 4px; }
  .footer { text-align: center; padding: 26px 0 6px; font-size: 0.73rem; color: var(--text-muted); }
</style>
</head>
<body>
<div class="header">
  <span class="brand">&#923;</span>
  <h1>minimal-agora Runs Hub</h1>
  <div class="header-actions">
    <button class="btn" id="templates-btn" title="Scenario Templates &amp; Quick-Start Commands">Templates</button>
    <button class="btn" id="refresh-btn" style="display:none" title="Re-index runs directory">&#8635; Refresh Index</button>
    <a class="btn btn-accent" id="compare-link" style="display:none" href="#">Experiment Comparator &rarr;</a>
    <button class="btn" id="theme-btn" title="Toggle theme (T)">&#9790;</button>
  </div>
</div>
<p class="subtitle" id="subtitle"></p>

<section class="kpis" id="kpis"></section>

<section class="sweep-section" id="sweep-section" style="display:none" aria-label="Parameter Sweeps and Sensitivity">
  <div class="sweep-head">
    <h2 id="sweep-title">Parameter Sensitivity &amp; Cost-vs-Outcome</h2>
    <div class="sweep-controls">
      <select class="select" id="sweep-select" style="display:none" aria-label="Select parameter sweep"></select>
      <a class="action-link primary" id="sweep-compare-link" style="display:none" href="#">Sweep Comparator</a>
      <a class="action-link" id="sweep-hub-link" style="display:none" href="#">Open Sweep Hub</a>
      <a class="action-link" id="sweep-bundle-link" style="display:none" href="#" download>Download Bundle</a>
    </div>
  </div>
  <div class="sweep-grid">
    <div class="sweep-pane">
      <h3>Parameter Sensitivity (Outcome Swing &amp; Efficiency)</h3>
      <div id="sweep-sensitivity-table"></div>
    </div>
    <div class="sweep-pane">
      <h3>Cost vs. Outcome Grid</h3>
      <div id="sweep-cost-table"></div>
    </div>
  </div>
</section>

<div class="toolbar">
  <input class="input" id="search-input" type="search" placeholder="Filter by scenario, model, or outcome... (/)" aria-label="Filter runs">
  <select class="select" id="sort-select" aria-label="Sort runs">
    <option value="recent">Sort: Most Recent</option>
    <option value="cost">Sort: Lowest Cost</option>
    <option value="cache">Sort: Highest Cache Hit</option>
    <option value="trajectories">Sort: Most Trajectories</option>
  </select>
  <button class="btn btn-accent" id="compare-selected-btn" disabled title="Select 2 or more runs to compare">Compare Selected (0)</button>
</div>

<section class="runs-grid" id="runs-grid"></section>

<div class="modal-backdrop" id="brief-modal" role="dialog" aria-modal="true">
  <div class="modal">
    <div class="modal-head">
      <strong id="modal-title" style="color:var(--text-heading)">Executive Brief</strong>
      <div style="display:flex;gap:8px">
        <button class="btn" id="copy-brief-btn">Copy Markdown</button>
        <button class="btn" id="close-modal-btn">Close</button>
      </div>
    </div>
    <div class="modal-body" id="modal-body"></div>
  </div>
</div>

<div class="modal-backdrop" id="templates-modal" role="dialog" aria-modal="true" aria-label="Scenario Templates and Quick-Start Commands">
  <div class="modal">
    <div class="modal-head">
      <strong style="color:var(--text-heading)">Scenario Templates &amp; Quick-Start Commands</strong>
      <button class="btn" id="close-templates-btn">Close</button>
    </div>
    <div class="modal-tabs">
      <button type="button" class="tab-btn active" id="tab-templates-btn">Templates</button>
      <button type="button" class="tab-btn" id="tab-validate-btn" style="display:none">Validate YAML</button>
    </div>
    <div class="tpl-list" id="templates-list"></div>
    <div class="val-pane" id="validate-pane">
      <div class="val-bar">
        <select class="select" id="val-tpl-select" aria-label="Select template to load"></select>
        <button type="button" class="btn" id="val-load-btn">Load Template YAML</button>
        <label style="display:inline-flex;align-items:center;gap:5px;font-size:0.76rem;color:var(--text-secondary);margin-left:auto">
          <input type="checkbox" id="val-strict-chk"> Strict
        </label>
        <button type="button" class="btn btn-accent" id="val-run-btn">Validate</button>
      </div>
      <textarea class="val-textarea" id="val-yaml-input" placeholder="Paste scenario YAML or load a template above..." aria-label="Scenario YAML input"></textarea>
      <div class="val-result" id="val-result"></div>
    </div>
  </div>
</div>

<div class="footer">minimal-agora Runs Hub &bull; press / to search &bull; press T for theme</div>

<script>
let DATA = __DATA_PLACEHOLDER__;
const IS_STUDIO_SERVER = window.location.protocol === 'http:' || window.location.protocol === 'https:';
const HUB_PATH_PARTS = window.location.pathname.split('/').filter(Boolean);
const NESTED_HUB_DIR = HUB_PATH_PARTS.length >= 2 && HUB_PATH_PARTS[HUB_PATH_PARTS.length - 1] === 'index.html'
  ? HUB_PATH_PARTS.slice(0, -1).join('/')
  : (HUB_PATH_PARTS.length >= 1 && HUB_PATH_PARTS[0] !== 'index.html' ? HUB_PATH_PARTS.join('/') : '');
const selectedRuns = new Set();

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

function renderHeaderAndKpis() {
  const t = DATA.totals || {};
  document.getElementById('subtitle').textContent =
    `${t.n_runs || 0} runs indexed in ${DATA.runs_dir || 'runs'} · updated ${DATA.generated_at || ''}`;

  if (IS_STUDIO_SERVER && !NESTED_HUB_DIR) {
    document.getElementById('refresh-btn').style.display = '';
  }

  const link = document.getElementById('compare-link');
  if (DATA.comparison_dashboard) {
    link.href = DATA.comparison_dashboard;
    link.style.display = '';
  } else {
    link.href = '#';
    link.style.display = 'none';
  }

  document.getElementById('kpis').innerHTML = `
    <div class="kpi"><div class="kpi-val">${t.n_runs || 0}</div><div class="kpi-lbl">Saved Runs</div></div>
    <div class="kpi"><div class="kpi-val">${t.total_trajectories || 0}</div><div class="kpi-lbl">Total Trajectories</div></div>
    <div class="kpi"><div class="kpi-val">${fmtTokens(t.total_tokens || 0)}</div><div class="kpi-lbl">Total Tokens</div></div>
    <div class="kpi"><div class="kpi-val">$${Number(t.total_cost_usd || 0).toFixed(4)}</div><div class="kpi-lbl">Est. Total Cost</div></div>
    <div class="kpi"><div class="kpi-val" style="color:var(--emerald)">$${Number(t.total_cache_savings_usd || 0).toFixed(4)}</div><div class="kpi-lbl">Prompt-Cache Savings</div></div>
  `;
}

function renderSweeps() {
  const sweeps = DATA.sweeps || [];
  const section = document.getElementById('sweep-section');
  if (!sweeps.length) {
    section.style.display = 'none';
    return;
  }
  section.style.display = '';
  const sel = document.getElementById('sweep-select');
  const prev = sel.value;
  sel.replaceChildren(...sweeps.map((s, idx) => new Option(
    `${s.scenario} (${s.dirname === '.' ? 'current dir' : s.dirname} · ${s.n_grid_points} pts)`,
    String(idx),
    String(idx) === prev,
    String(idx) === prev
  )));
  sel.style.display = sweeps.length > 1 ? '' : 'none';
  const active = sweeps[Number(sel.value) || 0] || sweeps[0];

  const topParam = active.most_sensitive_parameter;
  const topNote = topParam
    ? ` · Most sensitive: ${topParam} (${Math.round((active.max_outcome_swing || 0) * 100)}% swing)`
    : '';
  document.getElementById('sweep-title').textContent =
    `Parameter Sweep: ${active.scenario}${topNote}`;

  const cmpLink = document.getElementById('sweep-compare-link');
  if (active.links && active.links.comparison) {
    cmpLink.href = active.links.comparison;
    cmpLink.style.display = '';
  } else {
    cmpLink.href = '#';
    cmpLink.style.display = 'none';
  }

  const hubLink = document.getElementById('sweep-hub-link');
  if (active.links && active.links.index && active.dirname !== '.') {
    hubLink.href = active.links.index;
    hubLink.style.display = '';
  } else {
    hubLink.href = '#';
    hubLink.style.display = 'none';
  }

  const bundleLink = document.getElementById('sweep-bundle-link');
  const sweepBundleTarget = active.dirname === '.' && NESTED_HUB_DIR ? NESTED_HUB_DIR : active.dirname;
  if (IS_STUDIO_SERVER && sweepBundleTarget && !sweepBundleTarget.includes('/')) {
    bundleLink.href = '/api/bundle?target=' + encodeURIComponent(sweepBundleTarget);
    bundleLink.style.display = '';
  } else {
    bundleLink.href = '#';
    bundleLink.style.display = 'none';
  }

  // Sensitivity table
  const params = (active.sensitivity && active.sensitivity.parameters) || {};
  const sensRows = [];
  for (const [param, info] of Object.entries(params)) {
    const swingPct = Math.round((info.max_outcome_swing || 0) * 100);
    const rawP = info.min_adjusted_p_value != null ? info.min_adjusted_p_value : info.min_p_value;
    const minP = rawP != null && Number.isFinite(Number(rawP)) ? Number(rawP) : null;
    const sigPill = minP == null
      ? '—'
      : (info.significant
        ? `<span class="pill pill-good">p=${minP.toFixed(4)} *</span>`
        : `<span class="pill pill-warn">p=${minP.toFixed(4)} n.s.</span>`);
    for (const [val, stats] of Object.entries(info.values || {})) {
      const cis = stats.outcome_cis || {};
      const ratesStr = Object.entries(stats.outcome_rates || {})
        .map(([k, r]) => {
          const ci = cis[k];
          const ciTxt = Array.isArray(ci) && ci.length === 2
            ? ` [${Math.round(ci[0] * 100)}%–${Math.round(ci[1] * 100)}%]`
            : '';
          return `${k.replaceAll('_', ' ')} ${Math.round(r * 100)}%${ciTxt}`;
        })
        .join(' · ');
      sensRows.push(`<tr>
        <td><strong>${esc(param)}</strong>=${esc(val)}</td>
        <td><span class="pill pill-outcome">${swingPct}% swing</span></td>
        <td>${sigPill}</td>
        <td>${esc(ratesStr || '—')}</td>
        <td>${Math.round((stats.mean_cache_hit_rate || 0) * 100)}%</td>
        <td>$${Number(stats.mean_cost_usd || 0).toFixed(4)}</td>
      </tr>`);
    }
  }
  document.getElementById('sweep-sensitivity-table').innerHTML = sensRows.length
    ? `<table class="sweep-table"><thead><tr><th>Parameter = Value</th><th>Max Swing</th><th>Exact p</th><th>Mean Outcomes (95% CI)</th><th>Cache</th><th>Mean Cost</th></tr></thead><tbody>${sensRows.join('')}</tbody></table>`
    : '<div class="empty">No sensitivity rows available.</div>';

  // Cost vs Outcome grid table
  const costRows = (active.runs || []).map(r => {
    const ov = Object.entries(r.overrides || {}).map(([k, v]) => `${k.split('.').pop()}=${v}`).join(', ');
    const pct = Math.round((r.leading_rate || 0) * 100);
    const outcomeText = String(r.leading_outcome || 'unclassified').replaceAll('_', ' ');
    return `<tr>
      <td><code>${esc(ov || r.name)}</code></td>
      <td><span class="rate-bar"><span class="rate-bar-fill" style="width:${pct}%"></span></span>${esc(outcomeText)} (${pct}%)</td>
      <td>${Math.round((r.cache_hit_rate || 0) * 100)}%</td>
      <td>$${Number(r.estimated_cost_usd || 0).toFixed(4)}</td>
    </tr>`;
  }).join('');
  document.getElementById('sweep-cost-table').innerHTML = costRows
    ? `<table class="sweep-table"><thead><tr><th>Overrides</th><th>Leading Outcome</th><th>Cache</th><th>Est. Cost</th></tr></thead><tbody>${costRows}</tbody></table>`
    : '<div class="empty">No grid runs available.</div>';
}

document.getElementById('sweep-select').addEventListener('change', renderSweeps);

function renderGrid() {
  const query = (document.getElementById('search-input').value || '').trim().toLowerCase();
  const sortMode = document.getElementById('sort-select').value;
  let runs = [...(DATA.runs || [])];

  if (query) {
    runs = runs.filter(r => {
      const hay = `${r.dirname} ${r.scenario} ${r.leading_outcome} ${(r.models || []).join(' ')}`.toLowerCase();
      return hay.includes(query);
    });
  }

  if (sortMode === 'cost') runs.sort((a, b) => a.estimated_cost_usd - b.estimated_cost_usd);
  else if (sortMode === 'cache') runs.sort((a, b) => b.cache_hit_rate - a.cache_hit_rate);
  else if (sortMode === 'trajectories') runs.sort((a, b) => b.n_trajectories - a.n_trajectories);
  else runs.sort((a, b) => (b.mtime || 0) - (a.mtime || 0));

  const grid = document.getElementById('runs-grid');
  if (!runs.length) {
    grid.innerHTML = '<div class="empty">No matching simulation runs found.</div>';
    return;
  }

  grid.innerHTML = runs.map(r => {
    const leadLabel = `${r.leading_outcome.replaceAll('_', ' ')} (${Math.round(r.leading_rate * 100)}%)`;
    const capPct = Math.round((r.proposal_capture_rate ?? 1) * 100);
    const capClass = capPct >= 95 ? 'pill-good' : 'pill-warn';
    const modelsText = (r.models && r.models.length) ? r.models.join(', ') : 'local / unspecified';
    const links = r.links || {};
    const btns = [];
    if (links.dashboard) btns.push(`<a class="action-link primary" href="${esc(links.dashboard)}">Dashboard</a>`);
    if (links.explorer) btns.push(`<a class="action-link" href="${esc(links.explorer)}">3D Explorer</a>`);
    if (r.brief_markdown) {
      btns.push(`<button type="button" class="action-link brief-btn" data-run="${esc(r.dirname)}">Brief</button>`);
    } else if (links.brief) {
      btns.push(`<a class="action-link" href="${esc(links.brief)}">Brief</a>`);
    }
    if (IS_STUDIO_SERVER && !NESTED_HUB_DIR) {
      btns.push(`<a class="action-link bundle-btn" href="/api/bundle?target=${esc(encodeURIComponent(r.dirname))}" download>Download Bundle</a>`);
    }

    const isSelected = selectedRuns.has(r.dirname);
    return `<article class="run-card${isSelected ? ' selected' : ''}" data-run-card="${esc(r.dirname)}">
      <div class="run-head">
        <label class="run-select-wrap">
          <input type="checkbox" class="run-check" data-run="${esc(r.dirname)}"${isSelected ? ' checked' : ''} aria-label="Select ${esc(r.dirname)} for comparison">
          <div>
            <div class="run-title">${esc(r.scenario)}</div>
            <div class="run-sub">${esc(r.dirname)} &middot; ${esc(r.updated_at)}</div>
          </div>
        </label>
        <span class="pill pill-outcome">${esc(leadLabel)}</span>
      </div>
      <div class="meta-grid">
        <div class="meta-item"><span>Trajectories</span><strong>${r.n_trajectories} &times; ${r.mean_steps.toFixed(0)}</strong></div>
        <div class="meta-item"><span>Cache Hit</span><strong>${Math.round(r.cache_hit_rate * 100)}%</strong></div>
        <div class="meta-item"><span>Est. Cost</span><strong>$${Number(r.estimated_cost_usd).toFixed(4)}</strong></div>
      </div>
      <div class="models-row">
        Models: <code>${esc(modelsText)}</code> &middot;
        <span class="pill ${capClass}">Capture ${capPct}%</span>
      </div>
      <div class="actions">${btns.join('') || '<span class="run-sub">Run dashboard/brief to generate HTML artifacts</span>'}</div>
    </article>`;
  }).join('');
}

function updateCompareButton() {
  const btn = document.getElementById('compare-selected-btn');
  const count = selectedRuns.size;
  btn.textContent = `Compare Selected (${count})`;
  btn.disabled = count < 2;
}

document.getElementById('runs-grid').addEventListener('change', (e) => {
  const cb = e.target.closest('.run-check');
  if (!cb) return;
  const name = cb.dataset.run;
  if (cb.checked) selectedRuns.add(name);
  else selectedRuns.delete(name);
  const card = cb.closest('.run-card');
  if (card) card.classList.toggle('selected', cb.checked);
  updateCompareButton();
});

document.getElementById('compare-selected-btn').addEventListener('click', () => {
  const names = [...selectedRuns];
  if (names.length < 2) return;
  if (IS_STUDIO_SERVER && !NESTED_HUB_DIR) {
    const url = '/api/compare?runs=' + names.map(encodeURIComponent).join(',');
    window.open(url, '_blank');
    return;
  }
  const baseDir = DATA.runs_dir || 'runs';
  const cmd = 'minimal-agora compare ' + names.map(n => `${baseDir}/${n}`).join(' ') + ' --html comparison.html --open';
  activeBriefText = '# Compare Selected Runs\\n\\nRun in terminal (or launch `minimal-agora studio` for one-click live comparison):\\n\\n```bash\\n' + cmd + '\\n```\\n';
  document.getElementById('modal-title').textContent = 'Compare Selected Runs';
  document.getElementById('modal-body').textContent = activeBriefText;
  document.getElementById('brief-modal').classList.add('open');
});

document.getElementById('refresh-btn').addEventListener('click', (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = 'Refreshing...';
  fetch('/api/refresh', { method: 'POST' })
    .then(r => r.json())
    .then(fresh => {
      DATA = fresh;
      const valid = new Set((DATA.runs || []).map(r => r.dirname));
      [...selectedRuns].forEach(n => { if (!valid.has(n)) selectedRuns.delete(n); });
      renderHeaderAndKpis();
      renderSweeps();
      renderGrid();
      updateCompareButton();
      btn.textContent = 'Refreshed!';
      setTimeout(() => { btn.textContent = '\\u21bb Refresh Index'; btn.disabled = false; }, 1200);
    })
    .catch(() => {
      btn.textContent = 'Refresh failed';
      setTimeout(() => { btn.textContent = '\\u21bb Refresh Index'; btn.disabled = false; }, 1400);
    });
});

let activeBriefText = '';
document.getElementById('runs-grid').addEventListener('click', (e) => {
  const btn = e.target.closest('.brief-btn');
  if (!btn) return;
  const run = (DATA.runs || []).find(r => r.dirname === btn.dataset.run);
  if (!run || !run.brief_markdown) return;
  activeBriefText = run.brief_markdown;
  document.getElementById('modal-title').textContent = `Executive Brief — ${run.scenario}`;
  document.getElementById('modal-body').textContent = activeBriefText;
  document.getElementById('brief-modal').classList.add('open');
});
document.getElementById('close-modal-btn').addEventListener('click', () => {
  document.getElementById('brief-modal').classList.remove('open');
});
document.getElementById('brief-modal').addEventListener('click', (e) => {
  if (e.target.id === 'brief-modal') e.target.classList.remove('open');
});
document.getElementById('copy-brief-btn').addEventListener('click', (e) => {
  if (!activeBriefText) return;
  if (navigator.clipboard) navigator.clipboard.writeText(activeBriefText).catch(() => {});
  e.target.textContent = 'Copied!';
  setTimeout(() => { e.target.textContent = 'Copy Markdown'; }, 1400);
});

let cachedTemplates = Array.isArray(DATA.templates) ? DATA.templates : [];
function renderTemplatesDrawer(templates) {
  const list = document.getElementById('templates-list');
  if (!templates || !templates.length) {
    list.innerHTML = '<div class="empty">No scenario templates available.</div>';
    return;
  }
  list.innerHTML = templates.map((t, idx) => {
    const cmds = t.commands || {};
    const cmdRows = [
      ['Init', cmds.init],
      ['Sweep', cmds.sweep],
      ['Run', cmds.run],
    ].filter(([, c]) => Boolean(c)).map(([lbl, cmd]) => `
      <div class="tpl-cmd-row">
        <span class="pill pill-outcome">${esc(lbl)}</span>
        <code>${esc(cmd)}</code>
        <button type="button" class="btn tpl-copy" data-tpl-idx="${idx}" data-cmd-key="${esc(lbl.toLowerCase())}">Copy</button>
      </div>
    `).join('');
    return `<div class="tpl-card">
      <div class="tpl-head">
        <span class="tpl-title">${esc(t.title || t.name)}</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <span class="pill pill-outcome">${esc(t.mode || 'counterfactual')}</span>
          <span class="pill pill-good">${Number(t.n_agents || 0)} agents (${Number(t.n_actors || 0)} actors)</span>
        </div>
      </div>
      <div class="tpl-desc">${esc(t.description || '')}</div>
      ${cmdRows}
    </div>`;
  }).join('');
}

function setTemplatesTab(tab) {
  const isVal = tab === 'validate' && IS_STUDIO_SERVER;
  document.getElementById('tab-templates-btn').classList.toggle('active', !isVal);
  document.getElementById('tab-validate-btn').classList.toggle('active', isVal);
  document.getElementById('templates-list').style.display = isVal ? 'none' : '';
  document.getElementById('validate-pane').classList.toggle('active', isVal);
}

function populateValidateSelect(templates) {
  const sel = document.getElementById('val-tpl-select');
  sel.replaceChildren(...(templates || []).map((t, idx) => new Option(
    `${t.title || t.name} (${t.mode || 'counterfactual'})`,
    String(idx)
  )));
}

document.getElementById('tab-templates-btn').addEventListener('click', () => setTemplatesTab('templates'));
document.getElementById('tab-validate-btn').addEventListener('click', () => setTemplatesTab('validate'));

let validateSeq = 0;
function clearValidateResult() {
  validateSeq += 1;
  const box = document.getElementById('val-result');
  box.classList.remove('open');
  box.innerHTML = '';
}

document.getElementById('val-load-btn').addEventListener('click', () => {
  const idx = Number(document.getElementById('val-tpl-select').value);
  const tpl = cachedTemplates[idx];
  if (tpl && typeof tpl.yaml === 'string') {
    document.getElementById('val-yaml-input').value = tpl.yaml;
    clearValidateResult();
  }
});
document.getElementById('val-yaml-input').addEventListener('input', clearValidateResult);
document.getElementById('val-strict-chk').addEventListener('change', clearValidateResult);

document.getElementById('val-run-btn').addEventListener('click', (e) => {
  const btn = e.currentTarget;
  const yamlText = document.getElementById('val-yaml-input').value;
  const strict = document.getElementById('val-strict-chk').checked;
  const box = document.getElementById('val-result');
  const seq = ++validateSeq;
  btn.disabled = true;
  btn.textContent = 'Validating...';
  fetch('/api/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ yaml: yamlText, strict }),
  })
    .then(r => {
      if (!r.ok) {
        return { ok: false, status: r.status, statusText: r.statusText || 'Request failed', body: null };
      }
      return r.json().then(body => ({ ok: true, status: r.status, statusText: '', body }));
    })
    .then(({ ok, status, statusText, body }) => {
      if (seq !== validateSeq) return;
      box.classList.add('open');
      if (!ok || !body || typeof body !== 'object') {
        box.innerHTML = `<span class="pill pill-warn">HTTP ${Number(status)}</span> ${esc(statusText || 'Validation request failed.')}`;
        return;
      }
      const badge = body.valid
        ? '<span class="pill pill-good">Valid</span>'
        : '<span class="pill pill-warn">Invalid</span>';
      const s = body.summary;
      const summaryLine = s
        ? ` <strong>${esc(s.scenario_name)}</strong> (${esc(s.mode)}) &middot; ${Number(s.n_trajectories)} &times; ${Number(s.step_budget)} steps &middot; ${Number(s.n_actors)} actors &middot; ${Number(s.n_state_fields)} fields`
        : '';
      const errs = (body.errors || []).map(m => `<li style="color:var(--rose)">${esc(m)}</li>`).join('');
      const warns = (body.warnings || []).map(m => `<li style="color:var(--accent)">${esc(m)}</li>`).join('');
      const issuesHtml = (errs || warns) ? `<ul class="val-issues">${errs}${warns}</ul>` : '';
      box.innerHTML = `<div>${badge}${summaryLine}</div>${issuesHtml}`;
    })
    .catch(() => {
      if (seq !== validateSeq) return;
      box.classList.add('open');
      box.innerHTML = '<span class="pill pill-warn">Error</span> Could not reach /api/validate.';
    })
    .finally(() => {
      if (seq === validateSeq) {
        btn.disabled = false;
        btn.textContent = 'Validate';
      }
    });
});

document.getElementById('templates-btn').addEventListener('click', () => {
  if (IS_STUDIO_SERVER) {
    document.getElementById('tab-validate-btn').style.display = '';
  }
  renderTemplatesDrawer(cachedTemplates);
  populateValidateSelect(cachedTemplates);
  setTemplatesTab('templates');
  document.getElementById('templates-modal').classList.add('open');
  if (IS_STUDIO_SERVER) {
    fetch('/api/templates')
      .then(r => r.ok ? r.json() : null)
      .then(payload => {
        if (payload && Array.isArray(payload.templates)) {
          cachedTemplates = payload.templates;
          renderTemplatesDrawer(cachedTemplates);
          populateValidateSelect(cachedTemplates);
        }
      })
      .catch(() => {});
  }
});
document.getElementById('close-templates-btn').addEventListener('click', () => {
  document.getElementById('templates-modal').classList.remove('open');
});
document.getElementById('templates-modal').addEventListener('click', (e) => {
  if (e.target.id === 'templates-modal') e.target.classList.remove('open');
});
document.getElementById('templates-list').addEventListener('click', (e) => {
  const btn = e.target.closest('.tpl-copy');
  if (!btn) return;
  const tpl = cachedTemplates[Number(btn.dataset.tplIdx)];
  const cmd = tpl && tpl.commands ? tpl.commands[btn.dataset.cmdKey] : '';
  if (!cmd) return;
  if (!navigator.clipboard || !navigator.clipboard.writeText) {
    btn.textContent = 'Unavailable';
    setTimeout(() => { btn.textContent = 'Copy'; }, 1200);
    return;
  }
  navigator.clipboard.writeText(cmd)
    .then(() => {
      btn.textContent = 'Copied!';
      setTimeout(() => { btn.textContent = 'Copy'; }, 1200);
    })
    .catch(() => {
      btn.textContent = 'Copy failed';
      setTimeout(() => { btn.textContent = 'Copy'; }, 1200);
    });
});

document.getElementById('search-input').addEventListener('input', renderGrid);
document.getElementById('sort-select').addEventListener('change', renderGrid);

function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme');
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  document.getElementById('theme-btn').textContent = next === 'dark' ? '\\u263e' : '\\u2600';
}
document.getElementById('theme-btn').addEventListener('click', toggleTheme);
document.addEventListener('keydown', (e) => {
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA')) {
    if (e.key === 'Escape') e.target.blur();
    return;
  }
  if (e.key === '/') { e.preventDefault(); document.getElementById('search-input').focus(); }
  else if (e.key === 't' || e.key === 'T') toggleTheme();
  else if (e.key === 'Escape') {
    document.getElementById('brief-modal').classList.remove('open');
    document.getElementById('templates-modal').classList.remove('open');
  }
});

renderHeaderAndKpis();
renderSweeps();
renderGrid();
</script>
</body>
</html>"""


def generate_runs_index(
    runs_dir: Path,
    output_path: Path | None = None,
    *,
    generate_briefs: bool = False,
) -> Path:
    """Generate a standalone editorial Runs Hub HTML page at ``<runs_dir>/index.html``."""
    runs_dir = Path(runs_dir)
    data = collect_runs_index(runs_dir, generate_briefs=generate_briefs)
    payload = json.dumps(data, default=str).replace("<", "\\u003c")
    html = _INDEX_HTML_TEMPLATE.replace("__DATA_PLACEHOLDER__", payload)
    out = output_path or (runs_dir / "index.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out
