from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from minimal_agora.cli import _print_run_telemetry_summary
from minimal_agora.doctor import format_doctor_report, run_doctor
from minimal_agora.models import Step, Trajectory, TrajectoryOutcome
from minimal_agora.runner import _format_trajectory_progress


def test_run_doctor_returns_healthy_report_and_hides_secrets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-super-secret-value")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-super-secret-value")
    (tmp_path / "scenarios" / "examples").mkdir(parents=True)
    (tmp_path / "scenarios" / "examples" / "sample.yaml").write_text("name: s\n")

    report = run_doctor(workspace=tmp_path)
    assert report.ok is True
    assert "demo" in report.ready_providers

    formatted = format_doctor_report(report)
    assert "minimal-agora doctor (HEALTHY)" in formatted
    assert "sk-ant-super-secret-value" not in formatted
    assert "sk-or-super-secret-value" not in formatted


def test_cli_doctor_json_and_text() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "minimal_agora.cli", "doctor", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert "demo" in payload["ready_providers"]
    assert isinstance(payload["checks"], list)


def test_trajectory_progress_and_telemetry_summary(tmp_path: Path, capsys) -> None:
    traj = Trajectory(
        scenario_name="demo",
        trajectory_id=0,
        steps=[Step(step_number=0), Step(step_number=1)],
        outcome=TrajectoryOutcome(classification="breakthrough", final_step=1, final_state={}),
        total_tokens={
            "total_input_tokens": 1000,
            "total_output_tokens": 200,
            "total_cache_read_tokens": 500,
            "estimated_cost_usd": 0.0042,
        },
        metadata={
            "quality": {
                "expected_proposals": 4,
                "parsed_proposals": 4,
                "parse_retries": 0,
                "fallback_resolutions": 0,
                "schema_warnings": 0,
            }
        },
    )
    line = _format_trajectory_progress(1, 3, traj)
    assert "[batch 1/3]" in line
    assert "breakthrough" in line
    assert "cache 50%" in line
    assert "$0.0042" in line
    assert "capture 100%" in line

    _print_run_telemetry_summary([traj], tmp_path)
    out = capsys.readouterr().out
    assert "cache hit 50%" in out
    assert "capture 4/4 (100%)" in out
    assert "file://" in out


def test_run_doctor_self_test_all_checks_pass(tmp_path: Path) -> None:
    expected_names = {
        "self-test:templates",
        "self-test:sweep",
        "self-test:bundle",
        "self-test:studio",
    }

    default_report = run_doctor(workspace=tmp_path)
    assert all(c.category != "self-test" for c in default_report.checks)
    assert not any(c.name in expected_names for c in default_report.checks)

    report = run_doctor(workspace=tmp_path, self_test=True)
    assert report.ok is True

    self_test_checks = {c.name: c for c in report.checks if c.category == "self-test"}
    assert set(self_test_checks.keys()) == expected_names
    for name in expected_names:
        assert self_test_checks[name].category == "self-test"
        assert self_test_checks[name].status == "ok"


def test_cli_doctor_self_test_json_purity_and_exit_code() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "minimal_agora.cli", "doctor", "--self-test", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True

    expected_names = {
        "self-test:templates",
        "self-test:sweep",
        "self-test:bundle",
        "self-test:studio",
    }
    self_test_checks = {c["name"]: c for c in payload["checks"] if c["category"] == "self-test"}
    assert set(self_test_checks.keys()) == expected_names
    for name in expected_names:
        assert self_test_checks[name]["status"] == "ok"


def test_run_self_test_failure_propagates_to_report_ok_false(tmp_path: Path, monkeypatch) -> None:
    def _failing_verify(_bundle_path: Path) -> dict[str, object]:
        return {"valid": False, "checked_files": 0, "errors": ["simulated hash mismatch"]}

    monkeypatch.setattr("minimal_agora.bundle.verify_research_bundle", _failing_verify)

    report = run_doctor(workspace=tmp_path, self_test=True)
    assert report.ok is False

    bundle_checks = [c for c in report.checks if c.name == "self-test:bundle"]
    assert len(bundle_checks) == 1
    assert bundle_checks[0].category == "self-test"
    assert bundle_checks[0].status == "fail"
    assert "simulated hash mismatch" in bundle_checks[0].detail
