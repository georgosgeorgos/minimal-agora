"""HTML/CSS/JS template for the minimal-agora interactive dashboard."""

from __future__ import annotations

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>minimal-agora — World Simulation Studio</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<script src="https://cdn.jsdelivr.net/npm/chartjs-plugin-annotation@3"></script>
<style>
  :root[data-theme="dark"] {
    --bg: #080a0f;
    --bg-glow: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(229, 184, 75, 0.08), transparent 65%);
    --card-bg: #10141d;
    --card-bg-alt: #161c28;
    --card-bg-hover: #1b2232;
    --text: #dce3ee;
    --text-heading: #f8fafc;
    --text-muted: #7c89a0;
    --text-secondary: #9fb0c8;
    --text-tertiary: #cbd5e1;
    --border: rgba(255, 255, 255, 0.07);
    --border-light: rgba(255, 255, 255, 0.13);
    --accent: #e5b84b;
    --accent-soft: rgba(229, 184, 75, 0.14);
    --teal: #38bdf8;
    --emerald: #34d399;
    --rose: #fb7185;
    --violet: #a78bfa;
    --grid: rgba(255, 255, 255, 0.06);
    --tooltip-bg: rgba(12, 16, 24, 0.96);
    --tooltip-border: rgba(255, 255, 255, 0.14);
    --event-gradient-end: #10141d;
    --event-bg-alt: #0c1018;
    --status-live-bg: rgba(52, 211, 153, 0.14);
    --status-done-bg: rgba(56, 189, 248, 0.14);
    --crosshair: rgba(229, 184, 75, 0.28);
    --shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
  }
  :root[data-theme="light"] {
    --bg: #f6f5f0;
    --bg-glow: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(180, 130, 30, 0.07), transparent 65%);
    --card-bg: #ffffff;
    --card-bg-alt: #f1f0ea;
    --card-bg-hover: #e8e6de;
    --text: #1f2937;
    --text-heading: #0f172a;
    --text-muted: #64748b;
    --text-secondary: #475569;
    --text-tertiary: #334155;
    --border: rgba(15, 23, 42, 0.08);
    --border-light: rgba(15, 23, 42, 0.14);
    --accent: #b47b12;
    --accent-soft: rgba(180, 123, 18, 0.12);
    --teal: #0284c7;
    --emerald: #059669;
    --rose: #e11d48;
    --violet: #7c3aed;
    --grid: rgba(15, 23, 42, 0.07);
    --tooltip-bg: rgba(255, 255, 255, 0.98);
    --tooltip-border: rgba(15, 23, 42, 0.14);
    --event-gradient-end: #ffffff;
    --event-bg-alt: #f8f7f3;
    --status-live-bg: rgba(5, 150, 105, 0.12);
    --status-done-bg: rgba(2, 132, 199, 0.12);
    --crosshair: rgba(15, 23, 42, 0.14);
    --shadow: 0 4px 20px rgba(15, 23, 42, 0.06);
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', 'Segoe UI', system-ui, sans-serif;
    background: var(--bg);
    background-image: var(--bg-glow);
    background-attachment: fixed;
    color: var(--text);
    padding: 24px 28px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
    transition: background-color 0.25s ease, color 0.25s ease;
  }
  h1 {
    font-size: 1.55rem;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: var(--text-heading);
  }
  .brand-mark {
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
    font-size: 0.9rem;
    flex-shrink: 0;
  }
  .subtitle {
    color: var(--text-muted);
    font-size: 0.85rem;
    margin-bottom: 22px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .header-bar {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 6px;
    flex-wrap: wrap;
  }
  .header-controls {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-left: auto;
  }
  .status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.02em;
  }
  .status.live { background: var(--status-live-bg); color: var(--emerald); }
  .status.live::before {
    content: '';
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--emerald);
    animation: pulse 2s ease-in-out infinite;
  }
  .status.done { background: var(--status-done-bg); color: var(--teal); }
  @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.45; transform: scale(0.85); } }

  .health-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    border: 1px solid var(--border-light);
    background: var(--card-bg-alt);
    color: var(--text-secondary);
  }
  .health-pill.good { color: var(--emerald); border-color: rgba(52, 211, 153, 0.35); background: rgba(52, 211, 153, 0.09); }
  .health-pill.warn { color: var(--accent); border-color: rgba(229, 184, 75, 0.35); background: var(--accent-soft); }

  .run-select, .theme-toggle, .field-select, .replay-btn, .search-input, .export-btn {
    background: var(--card-bg-alt);
    color: var(--text);
    border: 1px solid var(--border-light);
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 0.8rem;
    font-family: inherit;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }
  .run-select, .theme-toggle, .field-select, .replay-btn, .export-btn { cursor: pointer; }
  .run-select:hover, .theme-toggle:hover, .field-select:hover, .replay-btn:hover, .export-btn:hover {
    border-color: var(--accent);
    background: var(--card-bg-hover);
  }
  .export-btn {
    color: var(--accent);
    border-color: rgba(229, 184, 75, 0.4);
    background: var(--accent-soft);
    font-weight: 600;
  }
  .theme-toggle { font-size: 0.95rem; line-height: 1; padding: 6px 9px; }

  /* Side-by-side Divergence & Comparison Studio */
  .divergence-card {
    background: var(--card-bg);
    border: 1px solid var(--border-light);
    border-radius: 14px;
    padding: 18px 20px;
    margin-bottom: 20px;
    box-shadow: var(--shadow);
  }
  .div-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 12px;
  }
  .div-header h2 {
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--text-heading);
    letter-spacing: -0.01em;
    margin: 0;
  }
  .div-pair-controls {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .vs-pill {
    font-size: 0.7rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--accent);
    padding: 2px 7px;
    border-radius: 999px;
    background: var(--accent-soft);
  }
  .bifurcation-chips {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    margin-bottom: 12px;
  }
  .bif-chip {
    background: var(--card-bg-alt);
    border: 1px solid var(--border-light);
    color: var(--text-secondary);
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 0.73rem;
    font-weight: 600;
    cursor: pointer;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }
  .bif-chip:hover, .bif-chip.active {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--text-heading);
  }
  .div-chart-wrap {
    height: 150px;
    margin-bottom: 14px;
  }
  .compare-split {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 14px;
    margin-bottom: 16px;
  }
  @media (max-width: 820px) { .compare-split { grid-template-columns: 1fr; } }
  .compare-pane {
    background: var(--event-bg-alt);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 13px 14px;
  }
  .compare-pane-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }
  .compare-pane-title {
    font-size: 0.84rem;
    font-weight: 700;
    color: var(--text-heading);
  }
  .outcome-pill {
    font-size: 0.68rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.14);
    color: var(--teal);
  }
  .compare-narrative {
    font-size: 0.79rem;
    color: var(--text-tertiary);
    line-height: 1.5;
    margin-bottom: 10px;
    padding-bottom: 9px;
    border-bottom: 1px solid var(--border);
  }
  .diff-row.diverged {
    background: var(--accent-soft);
    border-left: 2px solid var(--accent);
  }
  .matrix-wrap { overflow-x: auto; }
  .matrix-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.77rem;
    font-variant-numeric: tabular-nums;
  }
  .matrix-table th, .matrix-table td {
    padding: 8px 10px;
    text-align: left;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  .matrix-table th {
    font-size: 0.69rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-muted);
    font-weight: 700;
  }
  .matrix-table tbody tr {
    cursor: pointer;
    transition: background-color 0.12s ease;
  }
  .matrix-table tbody tr:hover { background: var(--card-bg-alt); }

  .run-overview { margin-bottom: 18px; }
  .run-overview h2, .section-kicker {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    color: var(--text-muted);
    margin-bottom: 10px;
  }
  .run-cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 10px;
  }
  .run-card {
    text-align: left;
    background: var(--card-bg);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 13px 15px;
    cursor: pointer;
    font: inherit;
    min-width: 0;
    box-shadow: var(--shadow);
    transition: transform 0.15s ease, border-color 0.15s ease;
  }
  .run-card:hover, .run-card:focus-visible {
    border-color: var(--accent);
    transform: translateY(-1px);
    outline: none;
  }
  .run-card.active {
    border-color: var(--accent);
    box-shadow: inset 0 0 0 1px var(--accent), var(--shadow);
  }
  .run-card strong {
    display: block;
    color: var(--text-heading);
    font-size: 0.92rem;
    margin-bottom: 6px;
    overflow-wrap: anywhere;
  }
  .run-card span {
    display: block;
    font-size: 0.75rem;
    color: var(--text-muted);
    line-height: 1.45;
  }

  .summary-card {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: 14px;
    padding: 18px 20px;
    margin-bottom: 18px;
    box-shadow: var(--shadow);
  }
  .summary-question { color: var(--text-secondary); font-size: 0.84rem; margin-bottom: 4px; }
  .summary-headline {
    color: var(--text-heading);
    font-size: 1.12rem;
    font-weight: 650;
    letter-spacing: -0.015em;
  }
  .summary-detail, .summary-caveat { font-size: 0.82rem; margin-top: 6px; }
  .summary-caveat { color: var(--text-muted); }

  .page-layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 370px;
    gap: 22px;
    align-items: start;
  }
  @media (max-width: 1120px) { .page-layout { grid-template-columns: 1fr; } }

  .stats-row {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }
  .stat {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: var(--shadow);
    font-variant-numeric: tabular-nums;
  }
  .stat .value {
    font-size: 1.65rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--text-heading);
    line-height: 1.15;
  }
  .stat .label {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-muted);
    margin-top: 4px;
  }

  /* Agora Debate Replay Stage */
  .replay-card {
    background: var(--card-bg);
    border: 1px solid var(--border-light);
    border-radius: 14px;
    padding: 18px 20px;
    margin-bottom: 20px;
    box-shadow: var(--shadow);
  }
  .replay-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 14px;
  }
  .replay-title-wrap { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .replay-title-wrap h2 {
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--text-heading);
    letter-spacing: -0.01em;
    margin: 0;
  }
  .replay-mode-badge {
    font-size: 0.68rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--card-bg-alt);
    color: var(--text-secondary);
    border: 1px solid var(--border-light);
  }
  .replay-controls {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    padding: 10px 12px;
    border-radius: 10px;
    background: var(--card-bg-alt);
    border: 1px solid var(--border);
    margin-bottom: 14px;
  }
  .replay-slider {
    flex: 1;
    min-width: 140px;
    accent-color: var(--accent);
    cursor: pointer;
  }
  .replay-step-readout {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--text-heading);
    font-variant-numeric: tabular-nums;
    min-width: 82px;
    text-align: right;
  }
  .replay-wildcard-banner {
    display: none;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
    border-radius: 10px;
    background: var(--accent-soft);
    border: 1px solid var(--accent);
    color: var(--text-heading);
    font-size: 0.82rem;
    margin-bottom: 14px;
  }
  .replay-wildcard-banner strong { color: var(--accent); }
  .replay-stage {
    display: grid;
    grid-template-columns: 1.05fr 1.25fr 1fr;
    gap: 14px;
  }
  @media (max-width: 960px) { .replay-stage { grid-template-columns: 1fr; } }
  .stage-pane {
    background: var(--event-bg-alt);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 13px 14px;
    min-height: 185px;
    max-height: 360px;
    overflow-y: auto;
  }
  .stage-pane h3 {
    font-size: 0.7rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-muted);
    margin-bottom: 10px;
  }
  .diff-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    padding: 5px 7px;
    border-radius: 6px;
    font-size: 0.78rem;
    margin-bottom: 4px;
    font-variant-numeric: tabular-nums;
  }
  .diff-row.changed {
    background: rgba(52, 211, 153, 0.09);
    border-left: 2px solid var(--emerald);
  }
  .diff-key { color: var(--text-secondary); overflow-wrap: anywhere; }
  .diff-val { color: var(--text-heading); font-weight: 600; text-align: right; }
  .diff-old { color: var(--text-muted); text-decoration: line-through; font-weight: 400; margin-right: 4px; }
  .debate-card {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 9px 11px;
    margin-bottom: 8px;
  }
  .debate-card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-bottom: 5px;
  }
  .debate-agent { font-weight: 650; font-size: 0.8rem; color: var(--text-heading); }
  .debate-badge {
    font-size: 0.66rem;
    font-weight: 700;
    padding: 1px 7px;
    border-radius: 999px;
    text-transform: uppercase;
  }
  .debate-badge.accepted { background: rgba(52, 211, 153, 0.15); color: var(--emerald); }
  .debate-badge.rejected { background: rgba(251, 113, 133, 0.14); color: var(--rose); }
  .debate-reason { font-size: 0.77rem; color: var(--text-secondary); line-height: 1.45; }
  .conf-bar {
    height: 3px;
    border-radius: 999px;
    background: var(--card-bg-alt);
    margin-top: 7px;
    overflow: hidden;
  }
  .conf-fill { height: 100%; background: var(--teal); border-radius: 999px; }
  .critique-box {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
  }
  .score-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 0.72rem;
    margin-bottom: 5px;
    color: var(--text-secondary);
  }
  .score-label { width: 82px; text-transform: capitalize; }
  .score-track { flex: 1; height: 6px; border-radius: 999px; background: var(--card-bg-alt); overflow: hidden; }
  .score-fill { height: 100%; border-radius: 999px; background: var(--accent); }
  .chronicle-text {
    font-size: 0.83rem;
    color: var(--text-tertiary);
    line-height: 1.6;
  }
  .chronicle-reasoning {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
    font-size: 0.76rem;
    color: var(--text-muted);
    line-height: 1.5;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
    gap: 16px;
    margin-bottom: 18px;
  }
  @media (max-width: 520px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 18px;
    box-shadow: var(--shadow);
    transition: background-color 0.25s ease, border-color 0.25s ease;
  }
  .card h2 {
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--text-secondary);
    margin-bottom: 14px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
  }
  .outcome-bar { display: flex; align-items: center; margin: 8px 0; gap: 10px; }
  .outcome-bar .name {
    width: 138px;
    font-size: 0.82rem;
    color: var(--text-tertiary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .outcome-bar .bar-bg {
    flex: 1;
    height: 26px;
    background: var(--card-bg-alt);
    border-radius: 8px;
    overflow: hidden;
    position: relative;
  }
  .outcome-bar .bar-fill { height: 100%; border-radius: 8px; transition: width 0.45s ease; }
  .outcome-bar .bar-label {
    position: absolute;
    right: 10px;
    top: 4px;
    font-size: 0.75rem;
    color: #fff;
    font-weight: 600;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.5);
    font-variant-numeric: tabular-nums;
  }
  canvas { max-height: 320px; }
  .field-select { margin-bottom: 10px; }

  .wc-heatmap { width: 100%; border-collapse: collapse; margin-bottom: 12px; }
  .wc-heatmap td, .wc-heatmap th { padding: 2px 4px; font-size: 0.7rem; text-align: center; }
  .wc-heatmap th { color: var(--text-muted); font-weight: 500; }
  .wc-heatmap .wc-cell { width: 20px; height: 20px; border-radius: 4px; cursor: default; }
  .wc-heatmap .wc-hit { background: var(--accent); box-shadow: 0 0 8px rgba(229, 184, 75, 0.35); }
  .wc-heatmap .wc-miss { background: var(--card-bg-alt); }
  .wc-heatmap .traj-label { text-align: right; color: var(--text-muted); padding-right: 6px; }
  .wc-tooltip { position: relative; }
  .wc-tooltip:hover::after {
    content: attr(data-tip);
    position: absolute;
    bottom: 125%;
    left: 50%;
    transform: translateX(-50%);
    background: var(--tooltip-bg);
    color: var(--accent);
    border: 1px solid var(--tooltip-border);
    padding: 3px 8px;
    border-radius: 6px;
    font-size: 0.7rem;
    white-space: nowrap;
    z-index: 10;
    pointer-events: none;
  }
  .empty { color: var(--text-muted); font-style: italic; padding: 28px 16px; text-align: center; font-size: 0.82rem; }

  .event-log {
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px;
    height: calc(100vh - 96px);
    display: flex;
    flex-direction: column;
    position: sticky;
    top: 20px;
    box-shadow: var(--shadow);
  }
  .event-log h2 {
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--text-secondary);
    margin-bottom: 10px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
  }
  .event-search-row {
    display: flex;
    gap: 6px;
    margin-bottom: 10px;
  }
  .search-input { flex: 1; min-width: 0; }
  .search-input:focus { outline: none; border-color: var(--accent); }
  .event-filter { display: flex; gap: 5px; margin-bottom: 12px; flex-wrap: wrap; }
  .event-filter button {
    background: var(--card-bg-alt);
    border: 1px solid var(--border);
    color: var(--text-muted);
    padding: 3px 9px;
    border-radius: 999px;
    cursor: pointer;
    font-size: 0.69rem;
    font-weight: 600;
  }
  .event-filter button.active {
    border-color: var(--accent);
    color: var(--text-heading);
    background: var(--accent-soft);
  }
  #events { flex: 1; overflow-y: auto; padding-right: 4px; }
  .event {
    margin-bottom: 10px;
    padding: 9px 10px;
    border-radius: 9px;
    background: var(--event-bg-alt);
    border: 1px solid var(--border);
    cursor: pointer;
    transition: border-color 0.15s ease;
  }
  .event:hover { border-color: var(--border-light); }
  .event .meta {
    font-size: 0.69rem;
    color: var(--text-muted);
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .event .meta .tag {
    padding: 1px 6px;
    border-radius: 4px;
    font-weight: 700;
    font-size: 0.63rem;
    text-transform: uppercase;
  }
  .tag.narrative { background: rgba(56, 189, 248, 0.15); color: var(--teal); }
  .tag.proposal { background: rgba(52, 211, 153, 0.14); color: var(--emerald); }
  .tag.wildcard { background: var(--accent-soft); color: var(--accent); }
  .tag.outcome { background: rgba(167, 139, 250, 0.15); color: var(--violet); }
  .tag.validation { background: rgba(251, 113, 133, 0.14); color: var(--rose); }
  .event .text {
    font-size: 0.78rem;
    color: var(--text-tertiary);
    line-height: 1.45;
    max-height: 2.9em;
    overflow: hidden;
    position: relative;
  }
  .event .text.expanded { max-height: none; }
  .event .text:not(.expanded)::after {
    content: '...';
    position: absolute;
    right: 0;
    bottom: 0;
    background: linear-gradient(to right, transparent, var(--event-bg-alt) 45%);
    padding-left: 18px;
    color: var(--text-muted);
  }
  .proposal-fields { margin: 4px 0; font-size: 0.72rem; color: var(--text-muted); }
  .proposal-fields code {
    background: rgba(52, 211, 153, 0.12);
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 0.68rem;
    color: var(--emerald);
    margin-right: 4px;
  }
  .proposal-reasoning {
    margin: 5px 0 0 0;
    padding: 5px 9px;
    border-left: 2px solid var(--border-light);
    font-size: 0.75rem;
    color: var(--text-secondary);
    line-height: 1.45;
  }
  .proposal-status { margin-left: auto; font-weight: 650; font-size: 0.7rem; }
  .wc-legend {
    display: flex;
    gap: 12px;
    align-items: center;
    margin-top: 8px;
    font-size: 0.7rem;
    color: var(--text-muted);
  }
  .wc-legend-swatch {
    display: inline-block;
    width: 12px;
    height: 12px;
    border-radius: 3px;
    vertical-align: middle;
    margin-right: 4px;
  }
  .footer {
    text-align: center;
    padding: 20px 0 6px;
    font-size: 0.72rem;
    color: var(--text-muted);
  }
  .kbd {
    display: inline-block;
    padding: 1px 5px;
    border-radius: 4px;
    border: 1px solid var(--border-light);
    background: var(--card-bg-alt);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.68rem;
  }
</style>
</head>
<body>
<div class="header-bar">
  <span class="brand-mark" aria-hidden="true">&#923;</span>
  <h1 id="title">minimal-agora dashboard</h1>
  <span class="status live" id="status">connecting...</span>
  <span class="health-pill" id="health-pill" style="display:none"></span>
  <div class="header-controls">
    <select class="run-select" id="run-select" title="Switch simulation run"></select>
    <button class="export-btn" id="export-btn" title="Export standalone HTML report">&#8681; Export Report</button>
    <button class="theme-toggle" id="theme-toggle" title="Toggle light/dark mode (T)">&#9790;</button>
  </div>
</div>
<p class="subtitle" id="subtitle"></p>

<div class="page-layout">
<div class="main-col">
  <section class="run-overview" id="run-overview" style="display:none" aria-label="Simulation runs">
    <h2>Simulation runs</h2>
    <div class="run-cards" id="run-cards"></div>
  </section>

  <section class="summary-card" aria-label="Results summary">
    <div class="section-kicker">Results at a glance</div>
    <p class="summary-question" id="summary-question"></p>
    <p class="summary-headline" id="summary-headline">Loading results...</p>
    <p class="summary-detail" id="summary-detail"></p>
    <p class="summary-caveat" id="summary-caveat"></p>
  </section>

  <div class="stats-row" id="stats"></div>

  <section class="replay-card" id="replay-card" style="display:none" aria-label="Agora Debate Replay">
    <div class="replay-header">
      <div class="replay-title-wrap">
        <h2>Agora Debate Replay</h2>
        <span class="replay-mode-badge" id="replay-mode-badge">step</span>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <select class="field-select" id="replay-traj-select" style="margin:0" title="Select trajectory to replay"></select>
        <button class="replay-btn" id="replay-speed-btn" title="Playback speed">1x</button>
      </div>
    </div>
    <div class="replay-controls">
      <button class="replay-btn" id="replay-prev-btn" title="Previous step (Left arrow)">&#9664;</button>
      <button class="replay-btn" id="replay-play-btn" title="Play / Pause (Space)">&#9654;</button>
      <button class="replay-btn" id="replay-next-btn" title="Next step (Right arrow)">&#9654;&#xFE0E;</button>
      <input class="replay-slider" id="replay-slider" type="range" min="0" max="0" value="0" step="1">
      <span class="replay-step-readout" id="replay-step-readout">Step 0 / 0</span>
    </div>
    <div class="replay-wildcard-banner" id="replay-wildcard-banner"></div>
    <div class="replay-stage">
      <div class="stage-pane">
        <h3>World State &amp; Diff</h3>
        <div id="replay-state-diff"></div>
      </div>
      <div class="stage-pane">
        <h3>Actor Debate &amp; Constraints</h3>
        <div id="replay-debate"></div>
      </div>
      <div class="stage-pane">
        <h3>Historical Chronicle</h3>
        <div id="replay-chronicle"></div>
      </div>
    </div>
  </section>

  <section class="divergence-card" id="divergence-card" style="display:none" aria-label="Trajectory Divergence and Comparison">
    <div class="div-header">
      <h2>Trajectory Divergence &amp; Side-by-Side Comparison</h2>
      <div class="div-pair-controls">
        <select class="field-select" id="compare-a-select" style="margin:0" aria-label="Trajectory A"></select>
        <span class="vs-pill">vs</span>
        <select class="field-select" id="compare-b-select" style="margin:0" aria-label="Trajectory B"></select>
        <select class="field-select" id="compare-step-select" style="margin:0" aria-label="Comparison step"></select>
      </div>
    </div>
    <div class="bifurcation-chips" id="bifurcation-chips"></div>
    <div class="div-chart-wrap"><canvas id="divergence-chart"></canvas></div>
    <div class="compare-split" id="compare-split"></div>
    <div class="section-kicker" style="margin-top:4px">Final Outcomes &amp; Metrics Matrix</div>
    <div class="matrix-wrap" id="trajectory-matrix"></div>
  </section>

  <div class="grid">
    <div class="card" id="outcomes-card">
      <h2>Outcome Distribution</h2>
      <div id="outcomes"></div>
    </div>
    <div class="card">
      <h2>Steps to Outcome</h2>
      <canvas id="steps-chart"></canvas>
    </div>
  </div>
  <div class="grid">
    <div class="card" id="timelines-card" style="display:none">
      <h2 id="timelines-title">Field Timelines</h2>
      <select class="field-select" id="timeline-field-select" style="display:none"></select>
      <canvas id="timelines-chart"></canvas>
    </div>
    <div class="card" id="fitness-card" style="display:none">
      <h2>Fitness Tracking</h2>
      <canvas id="fitness-chart"></canvas>
    </div>
  </div>
  <div class="grid" id="pop-grid"></div>
  <div class="grid">
    <div class="card" id="traj-compare-card" style="display:none">
      <h2>Trajectory Comparison</h2>
      <select class="field-select" id="traj-field-select"></select>
      <canvas id="traj-compare-chart"></canvas>
    </div>
    <div class="card" id="agent-activity-card" style="display:none">
      <h2>Agent Activity</h2>
      <canvas id="agent-activity-chart"></canvas>
    </div>
  </div>
  <div class="grid">
    <div class="card" id="ess-card" style="display:none">
      <h2>Effective Sample Size (ESS)</h2>
      <canvas id="ess-chart"></canvas>
    </div>
    <div class="card" id="token-usage-card" style="display:none">
      <h2>Token Usage</h2>
      <canvas id="token-usage-chart"></canvas>
    </div>
    <div class="card" id="wildcard-impact-card" style="display:none">
      <h2>Wildcard Impact</h2>
      <div id="wc-heatmap-container"></div>
      <canvas id="wc-histogram-chart"></canvas>
    </div>
  </div>
</div>

<div class="event-log" id="event-log">
  <h2>Simulation Log</h2>
  <div class="event-search-row">
    <input class="search-input" id="event-search" type="search" placeholder="Search log... (/)" aria-label="Search simulation log">
    <select class="field-select" id="event-traj-filter" style="margin:0" aria-label="Filter by trajectory">
      <option value="all">All</option>
    </select>
  </div>
  <div class="event-filter" id="event-filter">
    <button class="active" data-type="all">All</button>
    <button class="active" data-type="narrative">Narrative</button>
    <button class="active" data-type="wildcard">Wildcards</button>
    <button class="active" data-type="outcome">Outcomes</button>
    <button class="active" data-type="proposal">Proposals</button>
    <button class="active" data-type="validation">Validation</button>
  </div>
  <div id="events"><div class="empty">waiting for events...</div></div>
</div>
</div>
<div class="footer">
  minimal-agora &bull;
  <span class="kbd">Space</span> play/pause &bull;
  <span class="kbd">&larr;</span>/<span class="kbd">&rarr;</span> step &bull;
  <span class="kbd">/</span> search &bull;
  <span class="kbd">T</span> theme
</div>

<script>
const EMBEDDED_RUNS = null;
const EMBEDDED_DATA = null;
const COLORS = ['#38bdf8','#e5b84b','#34d399','#fb7185','#a78bfa',
                '#f97316','#2dd4bf','#f472b6','#60a5fa','#94a3b8'];
const charts = {};

function getThemeColors() {
  const cs = getComputedStyle(document.documentElement);
  return {
    grid: cs.getPropertyValue('--grid').trim(),
    text: cs.getPropertyValue('--text').trim(),
    textMuted: cs.getPropertyValue('--text-muted').trim(),
    textSecondary: cs.getPropertyValue('--text-secondary').trim(),
    textTertiary: cs.getPropertyValue('--text-tertiary').trim(),
    textHeading: cs.getPropertyValue('--text-heading').trim(),
    tooltipBg: cs.getPropertyValue('--tooltip-bg').trim(),
    tooltipBorder: cs.getPropertyValue('--tooltip-border').trim(),
    crosshair: cs.getPropertyValue('--crosshair').trim(),
  };
}

function applyChartDefaults() {
  const tc = getThemeColors();
  Chart.defaults.animation.duration = 450;
  Chart.defaults.animation.easing = 'easeOutQuart';
  Chart.defaults.interaction.mode = 'index';
  Chart.defaults.interaction.intersect = false;
  Chart.defaults.plugins.tooltip.backgroundColor = tc.tooltipBg;
  Chart.defaults.plugins.tooltip.borderColor = tc.tooltipBorder;
  Chart.defaults.plugins.tooltip.borderWidth = 1;
  Chart.defaults.plugins.tooltip.titleColor = tc.textHeading;
  Chart.defaults.plugins.tooltip.bodyColor = tc.textTertiary;
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 8;
}
applyChartDefaults();

Chart.register({
  id: 'crosshair',
  afterDraw(chart) {
    if (chart.tooltip && chart.tooltip._active && chart.tooltip._active.length) {
      const x = chart.tooltip._active[0].element.x;
      const ctx = chart.ctx;
      const top = chart.chartArea.top;
      const bottom = chart.chartArea.bottom;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, bottom);
      ctx.lineWidth = 1;
      ctx.strokeStyle = getThemeColors().crosshair;
      ctx.stroke();
      ctx.restore();
    }
  }
});

function gradientBg(color) {
  return function(context) {
    if (!context.chart.chartArea) return color + '00';
    const {top, bottom} = context.chart.chartArea;
    const ctx = context.chart.ctx;
    const g = ctx.createLinearGradient(0, top, 0, bottom);
    g.addColorStop(0, color + '36');
    g.addColorStop(1, color + '00');
    return g;
  };
}

function lineDataset(label, data, color, fill) {
  return {
    label, data,
    borderColor: color,
    backgroundColor: fill !== false ? gradientBg(color) : color + '22',
    fill: fill !== false,
    tension: 0.32,
    pointRadius: 2,
    pointHoverRadius: 5,
    borderWidth: 2.2,
  };
}

function themedScales(opts) {
  const tc = getThemeColors();
  const result = {};
  for (const [axis, cfg] of Object.entries(opts)) {
    result[axis] = Object.assign({}, cfg, {
      grid: Object.assign({ color: tc.grid }, cfg.grid || {}),
      ticks: Object.assign({ color: axis === 'x' ? tc.textTertiary : tc.textMuted }, cfg.ticks || {}),
    });
    if (cfg.title) result[axis].title = Object.assign({}, cfg.title, { color: tc.textMuted });
  }
  return result;
}

function initChart(id, config) {
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart(document.getElementById(id), config);
  return charts[id];
}

function formatTokens(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}

function formatVal(v) {
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(2);
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  if (v === null || v === undefined) return 'null';
  return String(v);
}

function renderHealth(data) {
  const pill = document.getElementById('health-pill');
  const q = data.quality;
  if (!q) { pill.style.display = 'none'; return; }
  const pct = Math.round((q.proposal_capture_rate ?? 1) * 100);
  const issues = (q.dropped_proposals || 0) + (q.fallback_resolutions || 0) + (q.schema_rejections || 0);
  pill.style.display = '';
  pill.className = 'health-pill ' + (issues === 0 ? 'good' : 'warn');
  pill.textContent = issues === 0
    ? `Health: ${pct}% capture`
    : `Health: ${pct}% capture · ${issues} issues`;
}

function renderStats(data) {
  const el = document.getElementById('stats');
  const n = data.n_trajectories || 0;
  const totalSteps = data.total_steps || 0;
  const nOutcomes = Object.keys(data.outcomes || {}).length;
  const nValidation = (data.events || []).filter(e => e.type === 'validation').length;
  const ts = data.token_summary || {};
  const q = data.quality || null;

  const cards = [
    `<div class="stat"><div class="value">${n}</div><div class="label">Trajectories</div></div>`,
    `<div class="stat"><div class="value">${totalSteps}</div><div class="label">Total Steps</div></div>`,
    `<div class="stat"><div class="value">${nOutcomes}</div><div class="label">Outcomes</div></div>`,
  ];
  if (q && q.expected_proposals > 0) {
    const pct = Math.round((q.proposal_capture_rate || 0) * 100);
    cards.push(`<div class="stat"><div class="value" style="color:var(--emerald)">${pct}%</div><div class="label">Proposal Capture</div></div>`);
  }
  if (nValidation > 0) {
    cards.push(`<div class="stat"><div class="value" style="color:var(--accent)">${nValidation}</div><div class="label">Schema Warnings</div></div>`);
  }
  if (ts.total_tokens > 0) {
    cards.push(`<div class="stat"><div class="value">${formatTokens(ts.total_tokens)}</div><div class="label">Total Tokens</div></div>`);
    if (ts.estimated_cost_usd > 0) {
      cards.push(`<div class="stat"><div class="value">$${ts.estimated_cost_usd.toFixed(3)}</div><div class="label">Est. Cost</div></div>`);
    }
  }
  el.innerHTML = cards.join('');
}

/* ---------- AGORA DEBATE REPLAY ---------- */
let replayState = { trajId: null, stepIdx: 0, playing: false, timer: null, speedIdx: 0 };
const REPLAY_SPEEDS = [1200, 600, 280];
const REPLAY_SPEED_LABELS = ['1x', '2x', '4x'];

function stopReplayPlayback() {
  replayState.playing = false;
  if (replayState.timer) { clearInterval(replayState.timer); replayState.timer = null; }
  const btn = document.getElementById('replay-play-btn');
  if (btn) btn.innerHTML = '&#9654;';
}

function getSelectedReplayTrajectory(data) {
  const replay = data.replay || [];
  if (!replay.length) return null;
  let traj = replay.find(t => String(t.trajectory_id) === String(replayState.trajId));
  if (!traj) {
    traj = replay[0];
    replayState.trajId = String(traj.trajectory_id);
  }
  return traj;
}

function renderReplay(data) {
  const replay = data.replay || [];
  const card = document.getElementById('replay-card');
  if (!replay.length) { card.style.display = 'none'; stopReplayPlayback(); return; }
  card.style.display = '';

  const sel = document.getElementById('replay-traj-select');
  const prev = replayState.trajId ?? String(replay[0].trajectory_id);
  sel.replaceChildren(...replay.map(t => new Option(
    `T${t.trajectory_id} — ${t.outcome.replaceAll('_', ' ')} (${t.steps.length} steps)`,
    String(t.trajectory_id),
    String(t.trajectory_id) === prev,
    String(t.trajectory_id) === prev
  )));

  const traj = getSelectedReplayTrajectory(data);
  if (!traj || !traj.steps.length) return;
  const maxIdx = traj.steps.length - 1;
  if (replayState.stepIdx > maxIdx) replayState.stepIdx = maxIdx;
  if (replayState.stepIdx < 0) replayState.stepIdx = 0;

  const slider = document.getElementById('replay-slider');
  slider.max = String(maxIdx);
  slider.value = String(replayState.stepIdx);
  renderReplayStep(traj, replayState.stepIdx);
}

function renderReplayStep(traj, idx) {
  const step = traj.steps[idx];
  if (!step) return;
  const maxIdx = traj.steps.length - 1;
  document.getElementById('replay-step-readout').textContent = `Step ${step.step_number} / ${traj.steps[maxIdx].step_number}`;
  document.getElementById('replay-mode-badge').textContent = step.path_label || step.execution_mode || 'reasoned';

  // Wildcard banner
  const wcEl = document.getElementById('replay-wildcard-banner');
  if (step.wildcard) {
    wcEl.style.display = 'flex';
    wcEl.innerHTML = `<strong>&#9889; Wildcard: ${escapeHtml(step.wildcard.name)}</strong><span>${escapeHtml(step.wildcard.description || '')}</span>`;
  } else {
    wcEl.style.display = 'none';
  }

  // Pane 1: State & Diff
  const stateEl = document.getElementById('replay-state-diff');
  const entries = step.state_entries || [];
  if (!entries.length) {
    stateEl.innerHTML = '<div class="empty">No state snapshot recorded.</div>';
  } else {
    const sorted = [...entries].sort((a, b) => (b.changed ? 1 : 0) - (a.changed ? 1 : 0));
    stateEl.innerHTML = sorted.slice(0, 24).map(e => {
      const oldHtml = e.changed && e.before !== undefined
        ? `<span class="diff-old">${escapeHtml(formatVal(e.before))}</span>&rarr; `
        : '';
      return `<div class="diff-row ${e.changed ? 'changed' : ''}">
        <span class="diff-key">${escapeHtml(e.key)}</span>
        <span class="diff-val">${oldHtml}${escapeHtml(formatVal(e.after))}</span>
      </div>`;
    }).join('');
  }

  // Pane 2: Actor Debate & Constraints
  const debateEl = document.getElementById('replay-debate');
  const props = step.proposals || [];
  let debateHtml = '';
  if (!props.length) {
    debateHtml = '<div class="empty">No actor proposals on this step.</div>';
  } else {
    debateHtml = props.map(p => {
      const badge = p.accepted
        ? '<span class="debate-badge accepted">accepted</span>'
        : '<span class="debate-badge rejected">not merged</span>';
      const fields = (p.fields || []).map(f => `<code>${escapeHtml(f)}</code>`).join(' ');
      const pct = Math.max(0, Math.min(100, Math.round((p.confidence ?? 0.5) * 100)));
      return `<div class="debate-card">
        <div class="debate-card-head">
          <span class="debate-agent">${escapeHtml(p.agent)}</span>
          ${badge}
        </div>
        ${fields ? `<div class="proposal-fields">${fields}</div>` : ''}
        <div class="debate-reason">${escapeHtml(p.reasoning || '(no reasoning)')}</div>
        <div class="conf-bar" title="Confidence: ${pct}%"><div class="conf-fill" style="width:${pct}%"></div></div>
      </div>`;
    }).join('');
  }

  const critiques = step.critiques || [];
  if (critiques.length) {
    debateHtml += '<div class="critique-box">';
    critiques.forEach(c => {
      const scores = c.scores || {};
      const bars = Object.entries(scores).map(([k, v]) => {
        const pct = Math.max(0, Math.min(100, Math.round(Number(v) * 100)));
        return `<div class="score-row">
          <span class="score-label">${escapeHtml(k)}</span>
          <div class="score-track"><div class="score-fill" style="width:${pct}%"></div></div>
          <span>${pct}%</span>
        </div>`;
      }).join('');
      const issues = (c.issues || []).map(i => `<div class="debate-reason">&#x26a0; ${escapeHtml(i)}</div>`).join('');
      debateHtml += `<div class="debate-card">
        <div class="debate-card-head">
          <span class="debate-agent">${escapeHtml(c.agent)}</span>
          <span class="replay-mode-badge">plausibility ${Math.round((c.plausibility ?? 0.5) * 100)}%</span>
        </div>
        ${bars}${issues}
      </div>`;
    });
    debateHtml += '</div>';
  }
  debateEl.innerHTML = debateHtml;

  // Pane 3: Historical Chronicle
  const chronEl = document.getElementById('replay-chronicle');
  const nar = step.narrative || 'No narrative recorded for this step.';
  let chronHtml = `<p class="chronicle-text">${escapeHtml(nar)}</p>`;
  if (step.reasoning) {
    chronHtml += `<div class="chronicle-reasoning"><strong>Resolver rationale:</strong> ${escapeHtml(step.reasoning)}</div>`;
  }
  if (step.validation_warnings && step.validation_warnings.length) {
    chronHtml += `<div class="chronicle-reasoning" style="color:var(--rose)"><strong>Schema warnings:</strong> ${step.validation_warnings.map(escapeHtml).join(' · ')}</div>`;
  }
  chronEl.innerHTML = chronHtml;
}

function jumpToReplay(trajId, stepNumber) {
  const replay = lastData.replay || [];
  const traj = replay.find(t => String(t.trajectory_id) === String(trajId));
  if (!traj) return;
  const idx = traj.steps.findIndex(s => s.step_number === stepNumber);
  if (idx < 0) return;
  stopReplayPlayback();
  replayState.trajId = String(trajId);
  replayState.stepIdx = idx;
  renderReplay(lastData);
  document.getElementById('replay-card').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

/* ---------- TRAJECTORY DIVERGENCE & SIDE-BY-SIDE COMPARISON ---------- */
let compareState = { trajA: null, trajB: null, stepNum: null };

function renderDivergence(data) {
  const div = data.divergence;
  const replay = data.replay || [];
  const card = document.getElementById('divergence-card');
  if (!div || !div.available || replay.length < 2) {
    card.style.display = 'none';
    return;
  }
  card.style.display = '';

  const selA = document.getElementById('compare-a-select');
  const selB = document.getElementById('compare-b-select');
  const selStep = document.getElementById('compare-step-select');

  const defaultPair = div.default_pair || [replay[0].trajectory_id, replay[1].trajectory_id];
  if (compareState.trajA === null || !replay.some(t => String(t.trajectory_id) === String(compareState.trajA))) {
    compareState.trajA = String(defaultPair[0]);
  }
  if (compareState.trajB === null || !replay.some(t => String(t.trajectory_id) === String(compareState.trajB))) {
    compareState.trajB = String(defaultPair[1]);
  }

  selA.replaceChildren(...replay.map(t => new Option(
    `T${t.trajectory_id} (${t.outcome.replaceAll('_', ' ')})`,
    String(t.trajectory_id),
    String(t.trajectory_id) === compareState.trajA,
    String(t.trajectory_id) === compareState.trajA
  )));
  selB.replaceChildren(...replay.map(t => new Option(
    `T${t.trajectory_id} (${t.outcome.replaceAll('_', ' ')})`,
    String(t.trajectory_id),
    String(t.trajectory_id) === compareState.trajB,
    String(t.trajectory_id) === compareState.trajB
  )));

  const spreadSeries = div.step_spread || [];
  const steps = spreadSeries.map(s => s.step);
  const bifs = div.bifurcation_steps || [];
  if (compareState.stepNum === null || !steps.includes(compareState.stepNum)) {
    compareState.stepNum = bifs.length ? bifs[0].step : (steps[steps.length - 1] ?? 0);
  }
  selStep.replaceChildren(...steps.map(s => new Option(
    `Step ${s}`,
    String(s),
    s === compareState.stepNum,
    s === compareState.stepNum
  )));

  // Bifurcation callout chips
  const chipsEl = document.getElementById('bifurcation-chips');
  if (bifs.length) {
    chipsEl.innerHTML = '<span style="font-size:0.72rem;color:var(--text-muted);margin-right:4px">Key divergences:</span>' +
      bifs.map(b => {
        const active = b.step === compareState.stepNum ? ' active' : '';
        return `<button type="button" class="bif-chip${active}" data-step="${b.step}">Step ${b.step} &middot; ${escapeHtml(b.reason)}</button>`;
      }).join('');
  } else {
    chipsEl.innerHTML = '';
  }

  // Divergence spread chart
  const tc = getThemeColors();
  const bifSet = new Set(bifs.map(b => b.step));
  initChart('divergence-chart', {
    type: 'line',
    data: {
      datasets: [{
        label: 'State-space divergence',
        data: spreadSeries.map(s => ({ x: s.step, y: s.spread })),
        borderColor: '#e5b84b',
        backgroundColor: gradientBg('#e5b84b'),
        fill: true,
        tension: 0.3,
        borderWidth: 2.2,
        pointRadius: spreadSeries.map(s => bifSet.has(s.step) ? 5 : 2),
        pointBackgroundColor: spreadSeries.map(s => bifSet.has(s.step) ? '#e5b84b' : '#38bdf8'),
        pointHoverRadius: 6,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      onClick: (_evt, elements) => {
        if (elements && elements.length) {
          const idx = elements[0].index;
          if (spreadSeries[idx]) {
            compareState.stepNum = spreadSeries[idx].step;
            renderDivergence(lastData);
          }
        }
      },
      scales: themedScales({
        x: { type: 'linear', ticks: { callback: v => 'S' + v } },
        y: { min: 0, max: 1, title: { display: true, text: 'spread' } }
      }),
      plugins: { legend: { display: false } }
    }
  });

  renderSideBySidePanes(data);
  renderTrajectoryMatrix(div);
}

function renderSideBySidePanes(data) {
  const replay = data.replay || [];
  const trajA = replay.find(t => String(t.trajectory_id) === String(compareState.trajA));
  const trajB = replay.find(t => String(t.trajectory_id) === String(compareState.trajB));
  const container = document.getElementById('compare-split');
  if (!trajA || !trajB) { container.innerHTML = ''; return; }

  const stepA = trajA.steps.find(s => s.step_number === compareState.stepNum) || trajA.steps[trajA.steps.length - 1];
  const stepB = trajB.steps.find(s => s.step_number === compareState.stepNum) || trajB.steps[trajB.steps.length - 1];

  const mapA = {};
  (stepA ? stepA.state_entries : []).forEach(e => { mapA[e.key] = e.after; });
  const mapB = {};
  (stepB ? stepB.state_entries : []).forEach(e => { mapB[e.key] = e.after; });
  const allKeys = [...new Set([...Object.keys(mapA), ...Object.keys(mapB)])].sort((k1, k2) => {
    const d1 = mapA[k1] !== mapB[k1] ? 1 : 0;
    const d2 = mapA[k2] !== mapB[k2] ? 1 : 0;
    return d2 - d1 || k1.localeCompare(k2);
  });

  function paneHtml(traj, step, ownMap, otherMap) {
    const wc = step && step.wildcard
      ? `<div class="replay-wildcard-banner" style="display:flex;margin-bottom:8px;padding:6px 10px;font-size:0.74rem"><strong>&#9889; ${escapeHtml(step.wildcard.name)}</strong></div>`
      : '';
    const nar = (step && step.narrative) ? step.narrative : 'No narrative recorded for this step.';
    const rows = allKeys.slice(0, 14).map(k => {
      const val = ownMap[k];
      const other = otherMap[k];
      const diverged = val !== other;
      let deltaTag = '';
      if (diverged && typeof val === 'number' && typeof other === 'number') {
        const diff = val - other;
        const sign = diff > 0 ? '+' : '';
        deltaTag = ` <span style="color:var(--accent);font-size:0.7rem">(${sign}${diff.toFixed(2)})</span>`;
      }
      return `<div class="diff-row ${diverged ? 'diverged' : ''}">
        <span class="diff-key">${escapeHtml(k)}</span>
        <span class="diff-val">${escapeHtml(formatVal(val))}${deltaTag}</span>
      </div>`;
    }).join('');
    return `<div class="compare-pane">
      <div class="compare-pane-head">
        <span class="compare-pane-title">Trajectory T${traj.trajectory_id} &middot; Step ${step ? step.step_number : '-'}</span>
        <span class="outcome-pill">${escapeHtml(traj.outcome.replaceAll('_', ' '))}</span>
      </div>
      ${wc}
      <div class="compare-narrative">${escapeHtml(nar)}</div>
      ${rows}
    </div>`;
  }

  container.innerHTML = paneHtml(trajA, stepA, mapA, mapB) + paneHtml(trajB, stepB, mapB, mapA);
}

function renderTrajectoryMatrix(div) {
  const rows = div.trajectory_matrix || [];
  const mFields = div.metric_fields || [];
  const el = document.getElementById('trajectory-matrix');
  if (!rows.length) { el.innerHTML = ''; return; }

  const headers = ['Trajectory', 'Outcome', 'Steps', 'Wildcards', ...mFields.map(f => f.split('.').pop())];
  const body = rows.map(r => {
    const cells = mFields.map(f => `<td>${escapeHtml(formatVal(r.final_metrics[f]))}</td>`).join('');
    return `<tr data-traj="${r.trajectory_id}">
      <td><strong>T${r.trajectory_id}</strong></td>
      <td><span class="outcome-pill">${escapeHtml(r.outcome.replaceAll('_', ' '))}</span></td>
      <td>${r.n_steps}</td>
      <td>${r.wildcards}</td>
      ${cells}
    </tr>`;
  }).join('');

  el.innerHTML = `<table class="matrix-table">
    <thead><tr>${headers.map(h => `<th>${escapeHtml(h)}</th>`).join('')}</tr></thead>
    <tbody>${body}</tbody>
  </table>`;
}

function renderOutcomes(data) {
  const el = document.getElementById('outcomes');
  const outcomes = data.outcomes || {};
  const n = data.n_trajectories || 1;
  const sorted = Object.entries(outcomes).sort((a,b) => b[1].count - a[1].count);
  if (!sorted.length) { el.innerHTML = '<div class="empty">waiting for trajectories...</div>'; return; }

  el.innerHTML = sorted.map(([name, o], i) => {
    const pct = (o.rate * 100).toFixed(1);
    const color = COLORS[i % COLORS.length];
    return `<div class="outcome-bar">
      <span class="name" title="${escapeHtml(name)}">${escapeHtml(name.replaceAll('_', ' '))}</span>
      <div class="bar-bg">
        <div class="bar-fill" style="width:${pct}%;background:${color}"></div>
        <span class="bar-label">${o.count}/${n} (${pct}%)</span>
      </div>
    </div>`;
  }).join('');
}

function renderStepsChart(data) {
  const outcomes = data.outcomes || {};
  const labels = Object.keys(outcomes).sort();
  if (!labels.length) return;
  const tc = getThemeColors();
  const values = labels.map(l => outcomes[l].mean_steps);
  initChart('steps-chart', {
    type: 'bar',
    data: {
      labels: labels.map(l => l.replaceAll('_', ' ')),
      datasets: [{
        data: values,
        backgroundColor: labels.map((_, i) => COLORS[i % COLORS.length] + '99'),
        borderColor: labels.map((_, i) => COLORS[i % COLORS.length]),
        borderWidth: 1,
        borderRadius: 6
      }]
    },
    options: {
      responsive: true, plugins: { legend: { display: false } },
      scales: themedScales({
        y: { title: { display: true, text: 'mean steps' } },
        x: {}
      })
    },
    plugins: [{
      afterDatasetsDraw(chart) {
        const ctx = chart.ctx;
        chart.getDatasetMeta(0).data.forEach((bar, i) => {
          if (values[i] == null) return;
          ctx.save();
          ctx.fillStyle = tc.textTertiary;
          ctx.font = '600 11px -apple-system, system-ui, sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'bottom';
          ctx.fillText(values[i].toFixed(1), bar.x, bar.y - 4);
          ctx.restore();
        });
      }
    }]
  });
}

function renderTimelines(data) {
  const tt = data.trajectory_timelines || {};
  const timelines = data.timelines || {};
  const fields = Object.keys(tt);
  if (!fields.length) return;

  document.getElementById('timelines-card').style.display = '';
  const sel = document.getElementById('timeline-field-select');
  const prev = sel.value;
  sel.replaceChildren(...fields.map(f => new Option(f, f, f === prev, f === prev)));
  sel.style.display = fields.length > 1 ? '' : 'none';
  const field = sel.value || fields[0];
  document.getElementById('timelines-title').textContent = 'Field Timelines: ' + field;

  const trajData = tt[field] || {};
  const tids = Object.keys(trajData);
  if (!tids.length) return;

  const datasets = [];
  const tc = getThemeColors();

  tids.forEach((tid, i) => {
    const color = COLORS[i % COLORS.length];
    datasets.push({
      label: 'T' + tid,
      data: trajData[tid].map(p => ({x: p.step, y: p.value})),
      borderColor: color + 'aa',
      backgroundColor: color + '18',
      fill: false,
      tension: 0.3,
      pointRadius: 1.5,
      pointHoverRadius: 5,
      borderWidth: 1.7,
    });
  });

  const meanSeries = timelines[field];
  if (meanSeries && meanSeries.length) {
    datasets.push({
      label: 'mean',
      data: meanSeries.map(s => ({x: s.step, y: s.mean})),
      borderColor: tc.textHeading,
      backgroundColor: 'transparent',
      fill: false,
      tension: 0.3,
      pointRadius: 0,
      pointHoverRadius: 4,
      borderWidth: 2.8,
    });
  }

  const wcEvents = (data.events || []).filter(e => e.type === 'wildcard');
  const wcSteps = {};
  wcEvents.forEach(e => { wcSteps[e.step] = e.name || 'wildcard'; });
  const wcAnnotations = {};
  Object.entries(wcSteps).forEach(([step, name]) => {
    wcAnnotations['wc' + step] = {
      type: 'line', xMin: +step, xMax: +step,
      borderColor: '#e5b84b88', borderWidth: 1.5, borderDash: [5, 3],
      label: { display: true, content: name, position: 'start',
               color: '#e5b84b', backgroundColor: 'rgba(16,20,29,0.88)',
               font: { size: 9 }, padding: 3 }
    };
  });
  const hasAnnotations = Object.keys(wcAnnotations).length > 0;

  initChart('timelines-chart', {
    type: 'line',
    data: { datasets },
    options: {
      responsive: true,
      scales: themedScales({
        x: { type: 'linear', title: { display: true, text: 'step' },
             ticks: { callback: function(v) { return 'Step ' + v; } } },
        y: { title: { display: true, text: field } }
      }),
      plugins: {
        legend: { labels: { color: tc.textTertiary } },
        annotation: hasAnnotations ? { annotations: wcAnnotations } : undefined
      }
    }
  });
}

function renderFitness(data) {
  const fitness = data.fitness || [];
  if (!fitness.length) return;
  const tc = getThemeColors();
  document.getElementById('fitness-card').style.display = '';
  initChart('fitness-chart', {
    type: 'line',
    data: {
      datasets: [
        lineDataset('mean', fitness.map(f => ({x: f.step, y: f.mean})), '#34d399'),
        { label: 'range', data: fitness.map(f => ({x: f.step, y: f.max})),
          borderColor: '#34d39944', backgroundColor: '#34d39914',
          fill: { target: '+1', above: '#34d39914' }, tension: 0.3, pointRadius: 0, borderWidth: 1 },
        { label: '_min', data: fitness.map(f => ({x: f.step, y: f.min})),
          borderColor: '#34d39944', fill: false, tension: 0.3, pointRadius: 0, borderWidth: 1 }
      ]
    },
    options: {
      responsive: true,
      scales: themedScales({
        x: { type: 'linear', title: { display: true, text: 'step' } },
        y: { title: { display: true, text: 'fitness' } }
      }),
      plugins: { legend: { labels: { color: tc.textTertiary, filter: (item) => !item.text.startsWith('_') } } }
    }
  });
}

function renderPopulations(data) {
  const pops = data.populations || {};
  const popNames = Object.keys(pops);
  if (!popNames.length) return;
  const tc = getThemeColors();
  const grid = document.getElementById('pop-grid');
  const scoreFields = new Set();
  popNames.forEach(p => Object.keys(pops[p]).forEach(s => scoreFields.add(s)));

  scoreFields.forEach(sf => {
    let cardId = `pop-${sf}`;
    let card = document.getElementById(cardId);
    if (!card) {
      card = document.createElement('div');
      card.className = 'card';
      card.id = cardId;
      card.innerHTML = `<h2>Population: ${escapeHtml(sf)}</h2><canvas id="pop-chart-${escapeHtml(sf)}"></canvas>`;
      grid.appendChild(card);
    }

    const datasets = popNames.map((pop, i) => {
      const series = pops[pop][sf] || [];
      const color = COLORS[i % COLORS.length];
      return lineDataset(pop, series.map(s => ({x: s.step, y: s.mean})), color);
    });

    initChart(`pop-chart-${sf}`, {
      type: 'line',
      data: { datasets },
      options: {
        responsive: true,
        scales: themedScales({
          x: { type: 'linear', title: { display: true, text: 'step' } },
          y: { title: { display: true, text: sf } }
        }),
        plugins: { legend: { labels: { color: tc.textTertiary } } }
      }
    });
  });
}

function renderTrajectoryComparison(data) {
  const tt = data.trajectory_timelines || {};
  const fields = Object.keys(tt);
  if (!fields.length) return;
  const tc = getThemeColors();
  document.getElementById('traj-compare-card').style.display = '';
  const sel = document.getElementById('traj-field-select');
  const prev = sel.value;
  sel.replaceChildren(...fields.map(f => new Option(f, f, f === prev, f === prev)));
  const field = sel.value || fields[0];
  const trajData = tt[field] || {};
  const tids = Object.keys(trajData);
  if (!tids.length) return;

  const datasets = tids.map((tid, i) => {
    const color = COLORS[i % COLORS.length];
    return lineDataset('T' + tid, trajData[tid].map(p => ({x: p.step, y: p.value})), color);
  });

  initChart('traj-compare-chart', {
    type: 'line',
    data: { datasets },
    options: {
      responsive: true,
      scales: themedScales({
        x: { type: 'linear', title: { display: true, text: 'step' } },
        y: { title: { display: true, text: field } }
      }),
      plugins: { legend: { labels: { color: tc.textTertiary } } }
    }
  });
}

function renderWildcardImpact(data) {
  const events = (data.events || []).filter(e => e.type === 'wildcard');
  if (!events.length) return;

  document.getElementById('wildcard-impact-card').style.display = '';

  const tids = [...new Set(events.map(e => e.trajectory))].sort((a,b) => a - b);
  const maxStep = Math.max(...events.map(e => e.step));
  const steps = Array.from({length: maxStep + 1}, (_, i) => i);

  const wcMap = {};
  events.forEach(e => { wcMap[e.trajectory + '-' + e.step] = e.name || e.text.split(':')[0]; });

  const headerCells = steps.map(s => `<th>${s}</th>`).join('');
  const rows = tids.map(tid => {
    const cells = steps.map(s => {
      const key = tid + '-' + s;
      const name = wcMap[key];
      if (name) return `<td><div class="wc-cell wc-hit wc-tooltip" data-tip="${escapeHtml(name)}"></div></td>`;
      return `<td><div class="wc-cell wc-miss"></div></td>`;
    }).join('');
    return `<tr><td class="traj-label">T${tid}</td>${cells}</tr>`;
  }).join('');

  document.getElementById('wc-heatmap-container').innerHTML =
    `<div style="overflow-x:auto"><table class="wc-heatmap"><tr><th></th>${headerCells}</tr>${rows}</table></div>` +
    `<div class="wc-legend"><span><span class="wc-legend-swatch" style="background:var(--accent)"></span>Wildcard fired</span>` +
    `<span><span class="wc-legend-swatch" style="background:var(--card-bg-alt);border:1px solid var(--border-light)"></span>No wildcard</span></div>`;

  const freq = new Array(maxStep + 1).fill(0);
  events.forEach(e => { freq[e.step] = (freq[e.step] || 0) + 1; });

  initChart('wc-histogram-chart', {
    type: 'bar',
    data: {
      labels: steps.map(s => 'Step ' + s),
      datasets: [{
        label: 'Wildcards fired',
        data: freq,
        backgroundColor: '#e5b84b99',
        borderColor: '#e5b84b',
        borderRadius: 5,
        borderWidth: 1
      }]
    },
    options: {
      responsive: true,
      scales: themedScales({
        y: { title: { display: true, text: 'count' }, ticks: { stepSize: 1 } },
        x: {}
      }),
      plugins: { legend: { display: false } }
    }
  });
}

function renderAgentActivity(data) {
  const proposals = (data.events || []).filter(e => e.type === 'proposal');
  if (!proposals.length) return;
  const tc = getThemeColors();
  document.getElementById('agent-activity-card').style.display = '';

  const agentStats = {};
  proposals.forEach(e => {
    if (!agentStats[e.agent]) agentStats[e.agent] = { total: 0, accepted: 0 };
    agentStats[e.agent].total++;
    if (e.accepted) agentStats[e.agent].accepted++;
  });

  const agents = Object.keys(agentStats).sort();
  const totals = agents.map(a => agentStats[a].total);
  const accepted = agents.map(a => agentStats[a].accepted);
  const rates = agents.map(a => {
    const s = agentStats[a];
    return s.total ? Math.round(s.accepted / s.total * 100) : 0;
  });

  initChart('agent-activity-chart', {
    type: 'bar',
    data: {
      labels: agents,
      datasets: [
        { label: 'Total proposals', data: totals,
          backgroundColor: COLORS[0] + '88', borderColor: COLORS[0], borderWidth: 1, borderRadius: 5 },
        { label: 'Accepted', data: accepted,
          backgroundColor: COLORS[2] + 'aa', borderColor: COLORS[2], borderWidth: 1, borderRadius: 5 }
      ]
    },
    options: {
      indexAxis: 'y', responsive: true,
      scales: themedScales({
        x: { title: { display: true, text: 'count' }, ticks: { stepSize: 1 } },
        y: {}
      }),
      plugins: { legend: { labels: { color: tc.textTertiary } } }
    },
    plugins: [{
      afterDatasetsDraw(chart) {
        const meta = chart.getDatasetMeta(1);
        const ctx = chart.ctx;
        meta.data.forEach((bar, i) => {
          ctx.save();
          ctx.fillStyle = tc.textSecondary;
          ctx.font = '600 11px -apple-system, system-ui, sans-serif';
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.fillText(rates[i] + '%', bar.x + 6, bar.y);
          ctx.restore();
        });
      }
    }]
  });
}

function renderESSChart(data) {
  const ess = data.ess_timeline || [];
  if (!ess.length) return;
  document.getElementById('ess-card').style.display = '';
  const tc = getThemeColors();
  const n = data.n_trajectories || 1;
  const threshold = n * 0.5;
  initChart('ess-chart', {
    type: 'line',
    data: {
      datasets: [
        lineDataset('ESS', ess.map(e => ({x: e.step, y: e.mean})), '#38bdf8'),
      ]
    },
    options: {
      responsive: true,
      scales: themedScales({
        x: { type: 'linear', title: { display: true, text: 'step' } },
        y: { title: { display: true, text: 'ESS' }, min: 0 }
      }),
      plugins: {
        legend: { labels: { color: tc.textTertiary } },
        annotation: {
          annotations: {
            threshold: {
              type: 'line', yMin: threshold, yMax: threshold,
              borderColor: '#fb718588', borderWidth: 2, borderDash: [6, 3],
              label: { display: true, content: 'threshold (N/2)', position: 'end',
                       color: '#fb7185', backgroundColor: 'rgba(16,20,29,0.85)',
                       font: { size: 10 }, padding: 3 }
            }
          }
        }
      }
    }
  });
}

function renderTokenUsage(data) {
  const timeline = data.token_timeline || [];
  const summary = data.token_summary || {};
  const perRole = summary.per_role || {};
  if (!timeline.length && !Object.keys(perRole).length) return;

  document.getElementById('token-usage-card').style.display = '';
  const tc = getThemeColors();

  if (timeline.length) {
    initChart('token-usage-chart', {
      type: 'bar',
      data: {
        labels: timeline.map(t => 'Step ' + t.step),
        datasets: [
          { label: 'Input tokens', data: timeline.map(t => t.input_tokens),
            backgroundColor: COLORS[0] + '99', borderColor: COLORS[0], borderWidth: 1, borderRadius: 4 },
          { label: 'Output tokens', data: timeline.map(t => t.output_tokens),
            backgroundColor: COLORS[1] + 'aa', borderColor: COLORS[1], borderWidth: 1, borderRadius: 4 },
        ]
      },
      options: {
        responsive: true,
        scales: themedScales({
          x: { stacked: true },
          y: { stacked: true, title: { display: true, text: 'tokens' } }
        }),
        plugins: { legend: { labels: { color: tc.textTertiary } } }
      }
    });
  }
}

let activeFilters = new Set(['narrative', 'wildcard', 'outcome', 'proposal', 'validation']);
let allEvents = [];

function updateEventTrajOptions(events) {
  const sel = document.getElementById('event-traj-filter');
  const prev = sel.value || 'all';
  const tids = [...new Set(events.map(e => String(e.trajectory)))].sort((a, b) => Number(a) - Number(b));
  const opts = [new Option('All', 'all', prev === 'all', prev === 'all')];
  tids.forEach(tid => opts.push(new Option('T' + tid, tid, prev === tid, prev === tid)));
  sel.replaceChildren(...opts);
}

function renderEvents(data) {
  if (data.events) {
    allEvents = data.events;
    updateEventTrajOptions(allEvents);
  }
  const el = document.getElementById('events');
  const query = (document.getElementById('event-search').value || '').trim().toLowerCase();
  const trajFilter = document.getElementById('event-traj-filter').value || 'all';

  const filtered = allEvents.filter(e => {
    if (!activeFilters.has(e.type)) return false;
    if (trajFilter !== 'all' && String(e.trajectory) !== trajFilter) return false;
    if (query) {
      const hay = `${e.agent || ''} ${e.name || ''} ${e.text || ''} ${(e.proposed_fields || []).join(' ')}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    el.innerHTML = '<div class="empty">No matching events.</div>';
    return;
  }

  el.innerHTML = filtered.map(e => {
    if (e.type === 'proposal') {
      const status = e.accepted
        ? '<span class="proposal-status" style="color:var(--emerald)">&#x2713; accepted</span>'
        : '<span class="proposal-status" style="color:var(--rose)">&#x2717; not merged</span>';
      const fields = (e.proposed_fields || []).map(f =>
        '<code>' + escapeHtml(f) + '</code>').join(' ');
      return `<div class="event" data-traj="${e.trajectory}" data-step="${e.step}">
        <div class="meta">
          <span class="tag proposal">${escapeHtml(e.agent)}</span>
          <span>T${e.trajectory} &middot; Step ${e.step}</span>
          ${status}
        </div>
        ${fields ? '<div class="proposal-fields">' + fields + '</div>' : ''}
        <div class="proposal-reasoning">${escapeHtml(e.text)}</div>
      </div>`;
    }
    return `<div class="event" data-traj="${e.trajectory}" data-step="${e.step}">
      <div class="meta">
        <span class="tag ${e.type}">${e.type}</span>
        <span>T${e.trajectory} &middot; Step ${e.step}</span>
      </div>
      <div class="text">${escapeHtml(e.text)}</div>
    </div>`;
  }).join('');
}

function escapeHtml(s) {
  const div = document.createElement('div');
  div.textContent = s == null ? '' : String(s);
  return div.innerHTML;
}

document.getElementById('event-filter').addEventListener('click', (e) => {
  if (e.target.tagName !== 'BUTTON') return;
  const type = e.target.dataset.type;
  if (type === 'all') {
    const allActive = ['narrative','wildcard','outcome','proposal','validation'].every(t => activeFilters.has(t));
    if (allActive) { activeFilters.clear(); }
    else { activeFilters = new Set(['narrative','wildcard','outcome','proposal','validation']); }
  } else {
    activeFilters.has(type) ? activeFilters.delete(type) : activeFilters.add(type);
  }
  document.querySelectorAll('#event-filter button').forEach(b => {
    if (b.dataset.type === 'all') {
      b.classList.toggle('active', activeFilters.size === 5);
    } else {
      b.classList.toggle('active', activeFilters.has(b.dataset.type));
    }
  });
  renderEvents({});
});

document.getElementById('event-search').addEventListener('input', () => renderEvents({}));
document.getElementById('event-traj-filter').addEventListener('change', () => renderEvents({}));

document.getElementById('events').addEventListener('click', (e) => {
  const textEl = e.target.closest('.event .text');
  if (textEl) textEl.classList.toggle('expanded');
  const eventEl = e.target.closest('.event');
  if (eventEl && eventEl.dataset.traj !== undefined && eventEl.dataset.step !== undefined) {
    jumpToReplay(eventEl.dataset.traj, Number(eventEl.dataset.step));
  }
});

// Replay controls
document.getElementById('replay-traj-select').addEventListener('change', (e) => {
  stopReplayPlayback();
  replayState.trajId = e.target.value;
  replayState.stepIdx = 0;
  renderReplay(lastData);
});
document.getElementById('replay-slider').addEventListener('input', (e) => {
  stopReplayPlayback();
  replayState.stepIdx = Number(e.target.value);
  const traj = getSelectedReplayTrajectory(lastData);
  if (traj) renderReplayStep(traj, replayState.stepIdx);
});
document.getElementById('replay-prev-btn').addEventListener('click', () => {
  stopReplayPlayback();
  const traj = getSelectedReplayTrajectory(lastData);
  if (!traj) return;
  replayState.stepIdx = Math.max(0, replayState.stepIdx - 1);
  document.getElementById('replay-slider').value = String(replayState.stepIdx);
  renderReplayStep(traj, replayState.stepIdx);
});
document.getElementById('replay-next-btn').addEventListener('click', () => {
  stopReplayPlayback();
  const traj = getSelectedReplayTrajectory(lastData);
  if (!traj) return;
  replayState.stepIdx = Math.min(traj.steps.length - 1, replayState.stepIdx + 1);
  document.getElementById('replay-slider').value = String(replayState.stepIdx);
  renderReplayStep(traj, replayState.stepIdx);
});
document.getElementById('replay-speed-btn').addEventListener('click', (e) => {
  replayState.speedIdx = (replayState.speedIdx + 1) % REPLAY_SPEEDS.length;
  e.target.textContent = REPLAY_SPEED_LABELS[replayState.speedIdx];
  if (replayState.playing) {
    stopReplayPlayback();
    document.getElementById('replay-play-btn').click();
  }
});
document.getElementById('replay-play-btn').addEventListener('click', () => {
  const traj = getSelectedReplayTrajectory(lastData);
  if (!traj || !traj.steps.length) return;
  if (replayState.playing) { stopReplayPlayback(); return; }
  replayState.playing = true;
  document.getElementById('replay-play-btn').innerHTML = '&#10074;&#10074;';
  if (replayState.stepIdx >= traj.steps.length - 1) replayState.stepIdx = 0;
  replayState.timer = setInterval(() => {
    const activeTraj = getSelectedReplayTrajectory(lastData);
    if (!activeTraj) { stopReplayPlayback(); return; }
    if (replayState.stepIdx >= activeTraj.steps.length - 1) {
      stopReplayPlayback();
      return;
    }
    replayState.stepIdx += 1;
    document.getElementById('replay-slider').value = String(replayState.stepIdx);
    renderReplayStep(activeTraj, replayState.stepIdx);
  }, REPLAY_SPEEDS[replayState.speedIdx]);
});

// Keyboard shortcuts
document.addEventListener('keydown', (e) => {
  const tag = (e.target && e.target.tagName) || '';
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
    if (e.key === 'Escape') e.target.blur();
    return;
  }
  if (e.key === '/') {
    e.preventDefault();
    document.getElementById('event-search').focus();
  } else if (e.key === 't' || e.key === 'T') {
    document.getElementById('theme-toggle').click();
  } else if (e.key === ' ') {
    if (lastData.replay && lastData.replay.length) {
      e.preventDefault();
      document.getElementById('replay-play-btn').click();
    }
  } else if (e.key === 'ArrowLeft') {
    document.getElementById('replay-prev-btn').click();
  } else if (e.key === 'ArrowRight') {
    document.getElementById('replay-next-btn').click();
  }
});

let lastData = {};
let currentRunDir = null;
let evtSource = null;

function render(data) {
  if (lastData.run_dir && data.run_dir !== lastData.run_dir) {
    stopReplayPlayback();
    replayState.trajId = null;
    replayState.stepIdx = 0;
    compareState = { trajA: null, trajB: null, stepNum: null };
    Object.values(charts).forEach(chart => chart.destroy());
    Object.keys(charts).forEach(key => delete charts[key]);
    ['timelines-card', 'fitness-card', 'traj-compare-card', 'agent-activity-card',
     'ess-card', 'token-usage-card', 'wildcard-impact-card', 'divergence-card'].forEach(id => {
      document.getElementById(id).style.display = 'none';
    });
    document.getElementById('pop-grid').replaceChildren();
  }
  lastData = data;
  if (data.run_dir) {
    currentRunDir = data.run_dir;
    const sel = document.getElementById('run-select');
    if (sel.value !== currentRunDir) sel.value = currentRunDir;
    document.querySelectorAll('.run-card').forEach(card => {
      const active = card.dataset.run === currentRunDir;
      card.classList.toggle('active', active);
      card.setAttribute('aria-pressed', String(active));
    });
  }
  document.getElementById('title').textContent = data.scenario || 'minimal-agora dashboard';
  document.getElementById('subtitle').textContent =
    `${data.n_trajectories || 0} trajectories` + (data.run_dir ? ` \\u2014 ${data.run_dir}` : '');
  const summary = data.summary || {};
  document.getElementById('summary-question').textContent = data.question || '';
  document.getElementById('summary-headline').textContent = summary.headline || 'Waiting for results...';
  document.getElementById('summary-detail').textContent = summary.detail || '';
  document.getElementById('summary-caveat').textContent = summary.caveat || '';
  renderHealth(data);
  renderStats(data);
  renderReplay(data);
  renderDivergence(data);
  renderOutcomes(data);
  renderStepsChart(data);
  renderTimelines(data);
  renderFitness(data);
  renderPopulations(data);
  renderTrajectoryComparison(data);
  renderESSChart(data);
  renderTokenUsage(data);
  renderWildcardImpact(data);
  renderAgentActivity(data);
  renderEvents(data);
}

function reRenderAll() {
  applyChartDefaults();
  if (lastData && lastData.n_trajectories) render(lastData);
}

// Theme toggle
function setTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  document.getElementById('theme-toggle').textContent = theme === 'dark' ? '\\u263e' : '\\u2600';
  try { localStorage.setItem('agora-theme', theme); } catch(e) {}
  reRenderAll();
}
(function initTheme() {
  let saved = null;
  try { saved = localStorage.getItem('agora-theme'); } catch(e) {}
  setTheme(saved || 'dark');
})();
document.getElementById('theme-toggle').addEventListener('click', () => {
  const current = document.documentElement.getAttribute('data-theme');
  setTheme(current === 'dark' ? 'light' : 'dark');
});

document.getElementById('timeline-field-select').addEventListener('change', () => {
  if (lastData.trajectory_timelines) renderTimelines(lastData);
});
document.getElementById('traj-field-select').addEventListener('change', () => {
  if (lastData.trajectory_timelines) renderTrajectoryComparison(lastData);
});

// Divergence & comparison controls
document.getElementById('compare-a-select').addEventListener('change', (e) => {
  compareState.trajA = e.target.value;
  renderSideBySidePanes(lastData);
});
document.getElementById('compare-b-select').addEventListener('change', (e) => {
  compareState.trajB = e.target.value;
  renderSideBySidePanes(lastData);
});
document.getElementById('compare-step-select').addEventListener('change', (e) => {
  compareState.stepNum = Number(e.target.value);
  renderDivergence(lastData);
});
document.getElementById('bifurcation-chips').addEventListener('click', (e) => {
  const chip = e.target.closest('.bif-chip');
  if (!chip) return;
  compareState.stepNum = Number(chip.dataset.step);
  renderDivergence(lastData);
});
document.getElementById('trajectory-matrix').addEventListener('click', (e) => {
  const row = e.target.closest('tr[data-traj]');
  if (!row) return;
  jumpToReplay(row.dataset.traj, compareState.stepNum ?? 0);
});

// One-click standalone HTML report export
document.getElementById('export-btn').addEventListener('click', () => {
  const runName = currentRunDir || (lastData.scenario || 'minimal-agora');
  if (!EMBEDDED_DATA) {
    const a = document.createElement('a');
    a.href = '/api/export?run=' + encodeURIComponent(runName);
    a.download = runName + '-report.html';
    document.body.appendChild(a);
    a.click();
    a.remove();
    return;
  }
  const html = '<!DOCTYPE html>\\n' + document.documentElement.outerHTML;
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = runName + '-report.html';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

function loadRuns() {
  function showRuns(runs) {
    const sel = document.getElementById('run-select');
    sel.replaceChildren(...runs.map(r => new Option(
      `${r.scenario} (${r.n_trajectories} trajectories)`, r.dirname, r.current, r.current
    )));
    const overview = document.getElementById('run-overview');
    const cards = document.getElementById('run-cards');
    overview.style.display = runs.length > 1 ? '' : 'none';
    const selected = currentRunDir || (runs.find(r => r.current) || {}).dirname;
    cards.replaceChildren(...runs.map(r => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'run-card' + (r.dirname === selected ? ' active' : '');
      card.dataset.run = r.dirname;
      card.setAttribute('aria-pressed', String(r.dirname === selected));
      const title = document.createElement('strong');
      title.textContent = r.scenario;
      const count = document.createElement('span');
      count.textContent = `${r.n_trajectories} trajectories`;
      const outcomes = document.createElement('span');
      outcomes.textContent = Object.entries(r.outcomes || {})
        .map(([name, n]) => `${name.replaceAll('_', ' ')} ${n}/${r.n_trajectories}`)
        .join(' · ') || 'Outcomes available in run detail';
      card.append(title, count, outcomes);
      card.addEventListener('click', () => switchRun(r.dirname));
      return card;
    }));
    if (selected) { currentRunDir = selected; sel.value = selected; }
  }
  if (EMBEDDED_RUNS) showRuns(EMBEDDED_RUNS);
  else fetch('/api/runs').then(r => r.json()).then(showRuns).catch(() => {});
}
loadRuns();

function switchRun(dirname) {
  if (dirname === currentRunDir) return;
  currentRunDir = dirname;
  if (EMBEDDED_DATA) {
    render(EMBEDDED_DATA[dirname]);
    return;
  }
  if (evtSource) { evtSource.close(); evtSource = null; }
  document.getElementById('status').textContent = 'loading...';
  document.getElementById('status').className = 'status done';
  fetch('/api/data?run=' + encodeURIComponent(dirname))
    .then(r => r.json())
    .then(data => { render(data); connectSSE(); })
    .catch(() => {
      document.getElementById('status').textContent = 'load failed';
    });
}
document.getElementById('run-select').addEventListener('change', (e) => switchRun(e.target.value));

function connectSSE() {
  const run = currentRunDir ? '?run=' + encodeURIComponent(currentRunDir) : '';
  evtSource = new EventSource('/api/stream' + run);
  evtSource.onmessage = (e) => {
    const data = JSON.parse(e.data);
    document.getElementById('status').textContent = 'connected';
    document.getElementById('status').className = 'status live';
    render(data);
  };
  evtSource.onerror = () => {
    document.getElementById('status').textContent = 'disconnected';
    document.getElementById('status').className = 'status done';
  };
}
if (EMBEDDED_DATA) {
  const initial = EMBEDDED_RUNS.find(r => r.current) || EMBEDDED_RUNS[0];
  if (initial) render(EMBEDDED_DATA[initial.dirname]);
  document.getElementById('status').textContent = 'saved snapshot';
  document.getElementById('status').className = 'status done';
} else {
  connectSSE();
  fetch('/api/data').then(r => r.json()).then(render).catch(() => {});
}
</script>
</body>
</html>"""
