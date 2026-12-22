from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from minimal_agora.compare_dashboard import (
    collect_experiment_comparison,
    generate_comparison_dashboard,
)
from minimal_agora.demo import generate_demo_comparison, generate_demo_run


def test_collect_and_render_multi_run_comparison(tmp_path: Path) -> None:
    run_a = generate_demo_run(
        tmp_path,
        n_trajectories=3,
        steps=6,
        seed=1,
        run_name="run-deepseek-cached",
        model_name="openrouter/deepseek/deepseek-v4.1-flash",
        prompt_caching=True,
    )
    run_b = generate_demo_run(
        tmp_path,
        n_trajectories=3,
        steps=6,
        seed=2,
        run_name="run-sonnet-uncached",
        model_name="claude-sonnet-4-20250514",
        prompt_caching=False,
    )
    run_c = generate_demo_run(
        tmp_path,
        n_trajectories=3,
        steps=6,
        seed=3,
        run_name="run-haiku-cached",
        model_name="claude-haiku-4-5",
        prompt_caching=True,
    )

    dirs = [Path(run_a["run_dir"]), Path(run_b["run_dir"]), Path(run_c["run_dir"])]
    comp = collect_experiment_comparison(dirs)

    assert len(comp["runs"]) == 3
    assert len(comp["pairwise"]) == 3  # 3 choose 2
    by_name = {r["name"]: r for r in comp["runs"]}
    assert by_name["run-deepseek-cached"]["tokens"]["cache_hit_rate"] > 0
    assert by_name["run-sonnet-uncached"]["tokens"]["cache_hit_rate"] == 0.0
    assert (
        by_name["run-deepseek-cached"]["tokens"]["estimated_cost_usd"]
        < by_name["run-sonnet-uncached"]["tokens"]["estimated_cost_usd"]
    )
    assert comp["highlights"]["lowest_cost_run"] == "run-deepseek-cached"

    html_path = generate_comparison_dashboard(dirs, output_path=tmp_path / "exp_compare.html")
    assert html_path.is_file()
    html = html_path.read_text()
    assert "Experiment Comparator" in html
    assert "run-deepseek-cached" in html
    assert "run-haiku-cached" in html


def test_cli_compare_multi_run_html_and_demo_compare(tmp_path: Path) -> None:
    demo_comp = generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=11)
    assert Path(demo_comp["comparison_dashboard"]).is_file()

    dir_a = demo_comp["runs"][0]["run_dir"]
    dir_b = demo_comp["runs"][1]["run_dir"]
    out_html = tmp_path / "cli_compare.html"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "compare",
            dir_a,
            dir_b,
            "--html",
            str(out_html),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_html.is_file()
    assert "Comparison dashboard:" in proc.stdout
