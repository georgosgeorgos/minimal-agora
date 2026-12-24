from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from minimal_agora.benchmark import run_benchmark_suite
from minimal_agora.templates import TEMPLATE_NAMES


def test_run_benchmark_suite_mock_all_five_templates(tmp_path: Path) -> None:
    bench_dir = tmp_path / "bench"
    summary = run_benchmark_suite(bench_dir, mock=True, n_trajectories=2, steps=4, seed=7)

    assert summary["mock"] is True
    assert summary["templates"] == list(TEMPLATE_NAMES)
    assert summary["totals"]["n_scenarios"] == len(TEMPLATE_NAMES) == 5
    assert summary["totals"]["total_trajectories"] == 10

    scenarios_by_tpl = {row["template"]: row for row in summary["scenarios"]}
    assert set(scenarios_by_tpl.keys()) == set(TEMPLATE_NAMES)

    for tpl in TEMPLATE_NAMES:
        row = scenarios_by_tpl[tpl]
        assert isinstance(row["dominant_outcome"], str) and row["dominant_outcome"] != ""
        lo, hi = row["dominant_ci_95"]
        rate = row["dominant_rate"]
        assert 0.0 <= lo <= rate <= hi <= 1.0
        assert row["mean_steps"] > 0
        assert row["cache_hit_rate"] >= 0.0
        assert row["estimated_cost_usd"] >= 0.0
        assert row["proposal_capture_rate"] == 1.0

        run_dir = Path(row["run_dir"])
        assert (run_dir / "scenario.yaml").is_file()
        assert (run_dir / "dashboard.html").is_file()
        assert (run_dir / "brief.md").is_file()

    report_md = Path(summary["benchmark_report"])
    summary_json = Path(summary["benchmark_summary"])
    index_html = Path(summary["runs_index"])

    assert report_md == bench_dir / "benchmark_report.md"
    assert summary_json == bench_dir / "benchmark_summary.json"
    assert index_html == bench_dir / "index.html"
    assert report_md.is_file()
    assert summary_json.is_file()
    assert index_html.is_file()

    report_text = report_md.read_text(encoding="utf-8")
    assert "95% Wilson CI" in report_text
    assert "[" in report_text and "]" in report_text
    for tpl in TEMPLATE_NAMES:
        assert tpl in report_text
        ci = scenarios_by_tpl[tpl]["dominant_ci_95"]
        assert f"[{ci[0]:.0%}–{ci[1]:.0%}]" in report_text

    parsed_summary = json.loads(summary_json.read_text(encoding="utf-8"))
    assert [r["template"] for r in parsed_summary["scenarios"]] == list(TEMPLATE_NAMES)
    for row in parsed_summary["scenarios"]:
        assert len(row["dominant_ci_95"]) == 2

    index_text = index_html.read_text(encoding="utf-8")
    assert "minimal-agora Runs Hub" in index_text
    for tpl in TEMPLATE_NAMES:
        assert tpl in index_text

    match = re.search(r"let DATA = (\{.*?\});\n", index_text)
    assert match is not None
    embedded = json.loads(match.group(1))
    assert len(embedded["runs"]) == 5


def test_run_benchmark_suite_subset_validation_and_rerun_cleanup(tmp_path: Path) -> None:
    bench_dir = tmp_path / "subset_bench"
    subset = ["geopolitics", "tech-adoption"]

    first = run_benchmark_suite(
        bench_dir,
        templates=subset,
        n_trajectories=3,
        steps=3,
        seed=11,
        mock=True,
    )
    assert first["totals"]["n_scenarios"] == 2
    for tpl in subset:
        run_dir = bench_dir / f"bench_{tpl}"
        assert (run_dir / "trajectory_000").is_dir()
        assert (run_dir / "trajectory_001").is_dir()
        assert (run_dir / "trajectory_002").is_dir()

    second = run_benchmark_suite(
        bench_dir,
        templates=subset,
        n_trajectories=1,
        steps=3,
        seed=11,
        mock=True,
    )
    assert second["totals"]["n_scenarios"] == 2
    assert second["totals"]["total_trajectories"] == 2
    for row in second["scenarios"]:
        assert row["n_trajectories"] == 1
        run_dir = Path(row["run_dir"])
        assert (run_dir / "trajectory_000").is_dir()
        assert not (run_dir / "trajectory_001").exists()
        assert not (run_dir / "trajectory_002").exists()

    with pytest.raises(ValueError, match="Unknown template"):
        run_benchmark_suite(tmp_path / "bad_tpl", templates=["not-a-template"], mock=True)

    with pytest.raises(ValueError, match="n_trajectories"):
        run_benchmark_suite(tmp_path / "bad_n", n_trajectories=0, mock=True)

    with pytest.raises(ValueError, match="steps"):
        run_benchmark_suite(tmp_path / "bad_steps", steps=0, mock=True)

    with pytest.raises(ValueError, match="concurrency"):
        run_benchmark_suite(tmp_path / "bad_conc", concurrency=0, mock=True)

    real_target = tmp_path / "real_dir"
    real_target.mkdir()
    symlink_dir = tmp_path / "sym_bench"
    symlink_dir.symlink_to(real_target)
    with pytest.raises(ValueError, match="symlink"):
        run_benchmark_suite(symlink_dir, mock=True)


def test_cli_benchmark_mock_json_purity_and_text_output(tmp_path: Path) -> None:
    json_out = tmp_path / "cli_json"
    proc_json = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "benchmark",
            "--mock",
            "--out",
            str(json_out),
            "-n",
            "2",
            "--steps",
            "3",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stderr
    assert proc_json.stderr == ""
    payload = json.loads(proc_json.stdout)
    assert payload["totals"]["n_scenarios"] == 5

    text_out = tmp_path / "cli_text"
    proc_text = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "benchmark",
            "--mock",
            "--out",
            str(text_out),
            "-n",
            "2",
            "--steps",
            "3",
            "--format",
            "text",
            "--templates",
            "geopolitics,policy-debate",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_text.returncode == 0, proc_text.stderr
    assert "Benchmark complete" in proc_text.stdout
    assert "Report MD:" in proc_text.stdout
    assert "Summary JSON:" in proc_text.stdout
    assert "Runs Hub:" in proc_text.stdout
    assert "geopolitics" in proc_text.stdout
    assert "policy-debate" in proc_text.stdout

    proc_err = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "benchmark",
            "--templates",
            "nope",
            "--mock",
            "--out",
            str(tmp_path / "cli_err"),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_err.returncode == 1
    err_payload = json.loads(proc_err.stdout)
    assert "error" in err_payload
    assert "nope" in err_payload["error"]
