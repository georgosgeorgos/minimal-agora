"""Multi-scenario benchmark suite runner for minimal-agora.

Runs all 5 built-in scenario templates (in fast deterministic ``--mock`` mode
or live LLM mode), computes cross-scenario metrics with Wilson 95% confidence
intervals, and writes ``benchmark_report.md``, ``benchmark_summary.json``, and
a Studio-ready ``index.html``.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from minimal_agora.analysis import aggregate_outcomes, save_artifacts, save_report
from minimal_agora.dashboard import generate_static_dashboard
from minimal_agora.models import Scenario
from minimal_agora.runner import run_batch, run_particle_filter
from minimal_agora.runs_index import generate_runs_index
from minimal_agora.stats_utils import wilson_ci
from minimal_agora.sweep import _md_cell, _run_mock_grid_point
from minimal_agora.templates import TEMPLATE_NAMES, build_scenario_template


def _format_benchmark_markdown(summary: dict[str, Any]) -> str:
    totals = summary["totals"]
    mode_label = "mock (offline deterministic)" if summary["mock"] else "live LLM"
    lines = [
        "# minimal-agora Multi-Scenario Benchmark Report",
        "",
        f"- **Generated:** {summary['generated_at']}",
        f"- **Execution Mode:** {mode_label}",
        f"- **Scenarios:** {totals['n_scenarios']} ({totals['total_trajectories']} total trajectories)",
        f"- **Mean Cache Hit Rate:** {totals['mean_cache_hit_rate']:.1%}",
        f"- **Total Est. Cost:** ${totals['total_estimated_cost_usd']:.4f}",
        f"- **Elapsed:** {totals['elapsed_seconds']:.2f}s",
        "",
        "## Cross-Scenario Results",
        "",
        "| Template | Mode | Dominant Outcome (95% Wilson CI) | Mean Steps | Cache Hit | Est. Cost | Capture |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for r in summary["scenarios"]:
        ci = r["dominant_ci_95"]
        lead = (
            f"{_md_cell(r['dominant_outcome'].replace('_', ' '))} "
            f"{r['dominant_rate']:.0%} [{ci[0]:.0%}–{ci[1]:.0%}]"
        )
        lines.append(
            f"| `{_md_cell(r['template'])}` | `{_md_cell(r['mode'])}` | {lead} "
            f"| {r['mean_steps']:.1f} | {r['cache_hit_rate']:.0%} "
            f"| ${r['estimated_cost_usd']:.4f} | {r['proposal_capture_rate']:.0%} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_benchmark_suite(
    output_dir: Path = Path("runs/benchmark"),
    *,
    templates: list[str] | None = None,
    n_trajectories: int = 3,
    steps: int = 6,
    concurrency: int = 2,
    agent_timeout: int = 300,
    mock: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Run the multi-scenario benchmark suite and write Markdown, JSON, and Runs Hub artifacts."""
    if n_trajectories < 1:
        raise ValueError(f"n_trajectories must be >= 1, got {n_trajectories}")
    if steps < 1:
        raise ValueError(f"steps must be >= 1, got {steps}")
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    if agent_timeout < 1:
        raise ValueError(f"agent_timeout must be >= 1, got {agent_timeout}")

    selected_templates = (
        list(TEMPLATE_NAMES) if templates is None else list(dict.fromkeys(templates))
    )
    if not selected_templates:
        raise ValueError("At least one scenario template must be selected")
    unknown = [t for t in selected_templates if t not in TEMPLATE_NAMES]
    if unknown:
        raise ValueError(
            f"Unknown template(s): {', '.join(unknown)}. Choose from: {', '.join(TEMPLATE_NAMES)}"
        )

    bench_dir = Path(output_dir)
    if bench_dir.is_symlink():
        raise ValueError(f"Refusing to write benchmark into symlink directory: {bench_dir}")
    bench_dir.mkdir(parents=True, exist_ok=True)
    bench_resolved = bench_dir.resolve()

    t0 = time.monotonic()
    scenario_rows: list[dict[str, Any]] = []
    completed_run_dirs: list[Path] = []

    for tpl_name in selected_templates:
        run_name = f"bench_{tpl_name}"
        run_dir = bench_dir / run_name
        if run_dir.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink directory: {run_dir}")
        if run_dir.exists():
            if not run_dir.resolve().is_relative_to(bench_resolved):
                raise ValueError(f"Run directory escapes benchmark output directory: {run_dir}")
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)

        cfg = build_scenario_template(f"bench-{tpl_name}", template=tpl_name)
        cfg["n_trajectories"] = int(n_trajectories)
        cfg["step_budget"] = int(steps)
        term = dict(cfg.get("termination") or {})
        term["max_steps"] = int(steps)
        cfg["termination"] = term
        scenario = Scenario.model_validate(cfg)

        (run_dir / "scenario.yaml").write_text(
            yaml.dump(cfg, default_flow_style=False, sort_keys=False),
            encoding="utf-8",
        )

        tpl_seed = seed + TEMPLATE_NAMES.index(tpl_name) * 31
        if mock:
            trajectories = _run_mock_grid_point(
                scenario,
                run_dir,
                overrides={"template": tpl_name},
                seed=tpl_seed,
            )
        elif scenario.resampling:
            trajectories = asyncio.run(
                run_particle_filter(scenario, run_dir, concurrency, agent_timeout)
            )
        else:
            trajectories = asyncio.run(run_batch(scenario, run_dir, concurrency, agent_timeout))

        if not trajectories:
            raise RuntimeError(f"All trajectories failed for benchmark template {tpl_name!r}")

        question = scenario.outcome.question if scenario.outcome else ""
        agg = aggregate_outcomes(trajectories, question)
        save_report(agg, run_dir)
        save_artifacts(trajectories, run_dir)
        completed_run_dirs.append(run_dir)

        n_traj = len(trajectories)
        mean_steps = round(sum(len(t.steps) for t in trajectories) / n_traj, 2) if n_traj else 0.0
        total_in = sum((t.total_tokens or {}).get("total_input_tokens", 0) for t in trajectories)
        total_out = sum((t.total_tokens or {}).get("total_output_tokens", 0) for t in trajectories)
        total_cache = sum(
            (t.total_tokens or {}).get("total_cache_read_tokens", 0) for t in trajectories
        )
        est_cost = sum((t.total_tokens or {}).get("estimated_cost_usd", 0.0) for t in trajectories)

        expected_props = 0
        parsed_props = 0
        for t in trajectories:
            q = (t.metadata or {}).get("quality") or {}
            expected_props += int(q.get("expected_proposals", 0))
            parsed_props += int(q.get("parsed_proposals", 0))
        capture_rate = round(parsed_props / expected_props, 4) if expected_props else 1.0

        outcomes_map = {
            k: {
                "count": v,
                "rate": round(v / max(1, n_traj), 4),
                "ci_95": list(wilson_ci(v, n_traj)),
            }
            for k, v in sorted(agg.outcomes.items(), key=lambda kv: (-kv[1], kv[0]))
        }
        if outcomes_map:
            dom_name, dom_info = next(iter(outcomes_map.items()))
        else:
            dom_name = "unclassified"
            dom_info = {"count": 0, "rate": 0.0, "ci_95": [0.0, 0.0]}

        scenario_rows.append(
            {
                "template": tpl_name,
                "scenario": scenario.name,
                "mode": scenario.mode.value,
                "run_name": run_name,
                "run_dir": str(run_dir),
                "n_trajectories": n_traj,
                "mean_steps": mean_steps,
                "dominant_outcome": dom_name,
                "dominant_count": dom_info["count"],
                "dominant_rate": dom_info["rate"],
                "dominant_ci_95": dom_info["ci_95"],
                "outcomes": outcomes_map,
                "total_tokens": total_in + total_out,
                "cache_hit_rate": round(total_cache / total_in, 4) if total_in else 0.0,
                "estimated_cost_usd": round(est_cost, 4),
                "proposal_capture_rate": capture_rate,
            }
        )

    # Generate static dashboards after all templates complete so sibling cards are complete
    for run_dir in completed_run_dirs:
        generate_static_dashboard(run_dir)

    elapsed = round(time.monotonic() - t0, 3)
    n_scens = len(scenario_rows)
    totals = {
        "n_scenarios": n_scens,
        "total_trajectories": sum(r["n_trajectories"] for r in scenario_rows),
        "mean_steps_overall": round(
            sum(r["mean_steps"] for r in scenario_rows) / max(1, n_scens), 2
        ),
        "mean_cache_hit_rate": round(
            sum(r["cache_hit_rate"] for r in scenario_rows) / max(1, n_scens), 4
        ),
        "total_estimated_cost_usd": round(sum(r["estimated_cost_usd"] for r in scenario_rows), 4),
        "mean_proposal_capture_rate": round(
            sum(r["proposal_capture_rate"] for r in scenario_rows) / max(1, n_scens), 4
        ),
        "elapsed_seconds": elapsed,
    }

    report_md_path = bench_dir / "benchmark_report.md"
    summary_json_path = bench_dir / "benchmark_summary.json"
    index_path = bench_dir / "index.html"
    for out_file in (report_md_path, summary_json_path, index_path):
        if out_file.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink output file: {out_file}")

    summary: dict[str, Any] = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "benchmark_dir": str(bench_dir),
        "mock": mock,
        "seed": seed,
        "templates": selected_templates,
        "totals": totals,
        "scenarios": scenario_rows,
        "benchmark_report": str(report_md_path),
        "benchmark_summary": str(summary_json_path),
        "runs_index": str(index_path),
    }

    summary_json_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    report_md_path.write_text(_format_benchmark_markdown(summary), encoding="utf-8")
    generate_runs_index(bench_dir, output_path=index_path, generate_briefs=True)
    return summary
