"""Tests for the decision-cases exporter."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from minimal_agora.backtest import run_backtest_suite
from minimal_agora.export_cases import SCHEMA_VERSION, export_decision_cases
from minimal_agora.models import Scenario
from minimal_agora.sweep import run_parameter_sweep
from minimal_agora.templates import build_scenario_template

BACKTEST_EXAMPLE = (
    Path(__file__).resolve().parent.parent / "scenarios" / "examples" / "historical_backtest.yaml"
)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "minimal_agora.cli", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _mock_run(out_dir: Path, *, n_trajectories: int, steps: int, seed: int) -> Path:
    config = build_scenario_template("export-test", template="geopolitics")
    config.update(n_trajectories=n_trajectories, step_budget=steps)
    config["termination"] = {"max_steps": steps}
    summary = run_parameter_sweep(
        Scenario.model_validate(config),
        {"prompt_caching": [True]},
        out_dir,
        mock=True,
        seed=seed,
    )
    return Path(summary["runs"][0]["run_dir"])


def test_export_decision_cases_single_run_and_schema(tmp_path: Path) -> None:
    run_dir = _mock_run(tmp_path / "sweep", n_trajectories=3, steps=4, seed=12)
    out_path = tmp_path / "run_cases.json"
    payload = export_decision_cases(run_dir, out_path)

    assert payload["schema_version"] == SCHEMA_VERSION == "minimal-agora.decision-cases/v1"
    assert payload["source_type"] == "run"
    assert payload["case_count"] == 1
    assert len(payload["cases"]) == 1

    case = payload["cases"][0]
    assert case["n_trajectories"] == 3
    assert case["actor_positions"]
    assert case["scenario_evidence"]["initial_state"]
    assert case["predicted_distribution"]
    for dist_entry in case["predicted_distribution"].values():
        assert isinstance(dist_entry["count"], int)
        p = dist_entry["probability"]
        lo, hi = dist_entry["ci_95"]
        assert 0.0 <= lo <= p <= hi <= 1.0
    assert case["ground_truth"] is None

    assert out_path.is_file()
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written == payload


def test_export_decision_cases_backtest_with_ground_truth(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt"
    run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        n_trajectories=2,
        steps=3,
        mock=True,
        seed=42,
    )
    out_path = tmp_path / "bt_cases.json"
    payload = export_decision_cases(bt_dir, out_path)

    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["source_type"] == "backtest"
    assert payload["case_count"] == 3
    assert len(payload["cases"]) == 3

    for case in payload["cases"]:
        gt = case["ground_truth"]
        assert isinstance(gt, dict)
        assert gt["actual_outcome"] is not None
        assert isinstance(gt["brier_score"], float)
        assert isinstance(gt["log_loss"], float)
        assert isinstance(gt["calibration_error"], float)
        assert isinstance(gt["top_hit"], bool)


def test_export_decision_cases_symlink_and_overwrite_protection(tmp_path: Path) -> None:
    run_dir = _mock_run(tmp_path / "sweep", n_trajectories=2, steps=3, seed=7)

    # 1. Symlink source_dir -> ValueError
    symlink_src = tmp_path / "symlink_src"
    symlink_src.symlink_to(run_dir)
    with pytest.raises(ValueError, match="symlink"):
        export_decision_cases(symlink_src, tmp_path / "out1.json")

    # 2. Symlink output_path -> ValueError
    real_target = tmp_path / "real_target.json"
    real_target.write_text("{}", encoding="utf-8")
    symlink_out = tmp_path / "symlink_out.json"
    symlink_out.symlink_to(real_target)
    with pytest.raises(ValueError, match="symlink"):
        export_decision_cases(run_dir, symlink_out)

    # 3. Attempting to write inside source_dir (e.g. overwriting report.json) -> ValueError
    with pytest.raises(ValueError, match="outside source directory"):
        export_decision_cases(run_dir, run_dir / "report.json")

    # 4. Symlinked trajectory_000 inside source_dir pointing outside is skipped
    outside_traj = tmp_path / "outside_traj"
    shutil.move(str(run_dir / "trajectory_000"), str(outside_traj))
    outside_data = json.loads((outside_traj / "trajectory.json").read_text(encoding="utf-8"))
    outside_data["outcome"] = {"classification": "symlink_sentinel_outcome", "confidence": 1.0}
    (outside_traj / "trajectory.json").write_text(json.dumps(outside_data), encoding="utf-8")
    (run_dir / "trajectory_000").symlink_to(outside_traj)

    payload = export_decision_cases(run_dir, tmp_path / "filtered_cases.json")
    assert payload["source_type"] == "run"
    assert payload["case_count"] == 1
    case = payload["cases"][0]
    assert case["n_trajectories"] == 1
    assert "symlink_sentinel_outcome" not in case["predicted_distribution"]

    # 5. Empty directory with no runs -> ValueError
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="No exportable"):
        export_decision_cases(empty_dir, tmp_path / "empty_cases.json")


def test_cli_export_cases_from_sweep(tmp_path: Path) -> None:
    sweep_dir = tmp_path / "sweep"
    _mock_run(sweep_dir, n_trajectories=2, steps=3, seed=3)
    cases_out = tmp_path / "cases.json"

    proc = _run_cli("export-cases", str(sweep_dir), "--out", str(cases_out), "--format", "json")

    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    assert json.loads(proc.stdout)["case_count"] == 1
    assert json.loads(cases_out.read_text(encoding="utf-8"))["schema_version"] == SCHEMA_VERSION
