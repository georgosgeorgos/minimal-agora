from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from minimal_agora.analysis import load_trajectories
from minimal_agora.demo import generate_demo_run


def test_generate_demo_run_produces_full_artifacts(tmp_path: Path) -> None:
    manifest = generate_demo_run(tmp_path, n_trajectories=3, steps=6, seed=7)
    run_dir = Path(manifest["run_dir"])

    assert run_dir.is_dir()
    assert Path(manifest["dashboard"]).is_file()
    assert Path(manifest["explorer_3d"]).is_file()
    assert (run_dir / "report.json").is_file()

    trajectories = load_trajectories(run_dir)
    assert len(trajectories) == 3
    assert all(len(t.steps) == 6 for t in trajectories)
    assert all(t.outcome is not None for t in trajectories)
    assert all(t.total_tokens is not None for t in trajectories)

    dashboard_html = Path(manifest["dashboard"]).read_text()
    assert "Agora Debate Replay" in dashboard_html
    assert "Trajectory Divergence" in dashboard_html
    assert "export-btn" in dashboard_html
    assert "demo-planetary-intelligence" in dashboard_html

    explorer_html = Path(manifest["explorer_3d"]).read_text()
    assert "TubeGeometry" in explorer_html


def test_cli_demo_command(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "demo",
            "-o",
            str(tmp_path),
            "-n",
            "2",
            "--steps",
            "4",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Demo run ready:" in proc.stdout
    assert "Dashboard:" in proc.stdout
    assert "3D Explorer:" in proc.stdout


def test_demo_studio_flag_generates_hub_and_launches_studio(tmp_path: Path) -> None:
    import argparse
    from unittest.mock import patch

    from minimal_agora.cli import cmd_demo

    args = argparse.Namespace(
        output=tmp_path,
        n_trajectories=2,
        steps=4,
        seed=5,
        compare=False,
        studio=True,
        serve=False,
        port=9876,
        open=True,
    )
    with patch("minimal_agora.studio.start_studio") as mock_studio:
        rc = cmd_demo(args)

    assert rc == 0
    assert (tmp_path / "index.html").is_file()
    assert (tmp_path / "comparison_dashboard.html").is_file()
    mock_studio.assert_called_once_with(
        tmp_path,
        port=9876,
        generate_briefs=True,
        open_browser=True,
    )


def test_validate_invalid_scenario_json_format_is_valid_json(tmp_path: Path) -> None:
    import json

    bad = tmp_path / "bad.yaml"
    bad.write_text("name: broken\n")
    proc = subprocess.run(
        [sys.executable, "-m", "minimal_agora.cli", "validate", str(bad), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["valid"] is False
    assert payload["errors"]
