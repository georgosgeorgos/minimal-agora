from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from minimal_agora.demo import generate_demo_comparison
from minimal_agora.runs_index import collect_runs_index, generate_runs_index


def test_collect_runs_index_and_demo_comparison_runs_index(tmp_path: Path) -> None:
    demo_comp = generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=9)
    runs_index_path = Path(demo_comp["runs_index"])
    assert runs_index_path.is_file()
    assert runs_index_path.name == "index.html"

    index_data = collect_runs_index(tmp_path, generate_briefs=True)
    assert index_data["totals"]["n_runs"] == 2
    assert index_data["comparison_dashboard"] == "comparison_dashboard.html"
    assert len(index_data["runs"]) == 2

    for run in index_data["runs"]:
        assert run["links"]["dashboard"]
        assert run["links"]["explorer"]
        assert run["links"]["brief"]
        assert isinstance(run["brief_markdown"], str)
        assert run["brief_markdown"].strip() != ""
        assert "cache_hit_rate" in run
        assert isinstance(run["cache_hit_rate"], (int, float))
        assert "estimated_cost_usd" in run
        assert isinstance(run["estimated_cost_usd"], (int, float))


def test_generate_runs_index_html(tmp_path: Path) -> None:
    generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=9)
    out_path = generate_runs_index(tmp_path, generate_briefs=True)

    assert out_path == tmp_path / "index.html"
    assert out_path.is_file()
    html = out_path.read_text()
    assert "minimal-agora Runs Hub" in html
    assert "demo-deepseek-cached" in html
    assert "demo-sonnet-high-shock" in html
    assert "comparison_dashboard.html" in html


def test_cli_index_command(tmp_path: Path) -> None:
    generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=9)
    out_html = tmp_path / "custom_index.html"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "index",
            str(tmp_path),
            "--with-briefs",
            "-o",
            str(out_html),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Runs Hub generated:" in proc.stdout
    assert out_html.is_file()
