from __future__ import annotations

import http.client
import json
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from minimal_agora.demo import generate_demo_sweep
from minimal_agora.studio import create_studio_server
from minimal_agora.templates import TEMPLATE_NAMES, list_scenario_templates


def test_list_scenario_templates_metadata_and_commands() -> None:
    templates = list_scenario_templates()
    expected_names = ("default", "geopolitics", "market-shock", "policy-debate", "tech-adoption")
    assert tuple(TEMPLATE_NAMES) == expected_names
    assert [t["name"] for t in templates] == list(expected_names)

    for entry in templates:
        assert isinstance(entry["name"], str) and entry["name"].strip()
        assert isinstance(entry["title"], str) and entry["title"].strip()
        assert isinstance(entry["description"], str) and entry["description"].strip()
        assert isinstance(entry["mode"], str) and entry["mode"].strip()
        assert isinstance(entry["n_agents"], int) and entry["n_agents"] >= 4
        assert isinstance(entry["n_actors"], int) and entry["n_actors"] >= 2

        commands = entry["commands"]
        assert isinstance(commands, dict)
        for cmd_key in ("init", "validate", "sweep", "run"):
            assert cmd_key in commands
            assert isinstance(commands[cmd_key], str)
            assert commands[cmd_key].strip()
        assert f"--template {entry['name']}" in commands["init"]


def test_generate_demo_sweep_artifacts_and_cis(tmp_path: Path) -> None:
    summary = generate_demo_sweep(tmp_path, n_trajectories=2, steps=4, seed=7)

    sweep_dir = tmp_path / "demo-sweep"
    assert Path(summary["sweep_dir"]) == sweep_dir
    assert len(summary["runs"]) == 4

    for run_entry in summary["runs"]:
        run_dir = Path(run_entry["run_dir"])
        assert run_dir.is_dir()
        assert (run_dir / "report.json").is_file()
        assert (run_dir / "dashboard.html").is_file()

    assert (sweep_dir / "scenario.yaml").is_file()
    assert (sweep_dir / "sweep_summary.json").is_file()
    assert (sweep_dir / "sweep_summary.md").is_file()
    assert (sweep_dir / "comparison_dashboard.html").is_file()
    assert (sweep_dir / "index.html").is_file()

    parent_index = tmp_path / "index.html"
    assert Path(summary["parent_index"]) == parent_index
    assert parent_index.is_file()

    summary_disk = json.loads((sweep_dir / "sweep_summary.json").read_text(encoding="utf-8"))
    assert len(summary_disk["runs"]) == 4

    sensitivity = summary_disk["sensitivity"]
    params = sensitivity["parameters"]
    assert len(params) == 2
    for param_info in params.values():
        assert isinstance(param_info["pairwise_tests"], list)
        assert len(param_info["pairwise_tests"]) >= 1
        assert isinstance(param_info["min_adjusted_p_value"], float)
        for val_stats in param_info["values"].values():
            outcome_cis = val_stats["outcome_cis"]
            assert isinstance(outcome_cis, dict)
            assert len(outcome_cis) >= 1
            for bounds in outcome_cis.values():
                assert isinstance(bounds, list) and len(bounds) == 2
                assert 0.0 <= bounds[0] <= bounds[1] <= 1.0

    parent_html = parent_index.read_text(encoding="utf-8")
    match = re.search(r"let DATA = (\{.*?\});", parent_html)
    assert match is not None
    embedded = json.loads(match.group(1))

    assert isinstance(embedded.get("sweeps"), list)
    assert len(embedded["sweeps"]) == 1
    assert embedded["sweeps"][0]["dirname"] == "demo-sweep"
    assert embedded["sweeps"][0]["n_grid_points"] == 4

    assert isinstance(embedded.get("templates"), list)
    assert len(embedded["templates"]) == len(TEMPLATE_NAMES)
    assert [t["name"] for t in embedded["templates"]] == list(TEMPLATE_NAMES)


def test_cli_demo_sweep_runs_end_to_end(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "demo",
            "--sweep",
            "-o",
            str(tmp_path),
            "-n",
            "2",
            "--steps",
            "3",
            "--seed",
            "11",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Demo 2x2 parameter sweep ready" in proc.stdout
    assert "Comparison Dashboard" in proc.stdout
    assert "Sweep Runs Hub" in proc.stdout
    assert "Studio Runs Hub" in proc.stdout

    assert (tmp_path / "demo-sweep" / "sweep_summary.json").is_file()
    assert (tmp_path / "demo-sweep" / "comparison_dashboard.html").is_file()
    assert (tmp_path / "demo-sweep" / "index.html").is_file()
    assert (tmp_path / "index.html").is_file()


def test_studio_api_templates_and_runs_hub_drawer(tmp_path: Path) -> None:
    server, _ = create_studio_server(tmp_path, port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/templates")
            resp = conn.getresponse()
            raw_body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert resp.getheader("Content-Type") == "application/json; charset=utf-8"
            assert resp.getheader("X-Content-Type-Options") == "nosniff"
            assert resp.getheader("Cache-Control") == "no-cache"

            payload = json.loads(raw_body)
            assert isinstance(payload.get("templates"), list)
            assert len(payload["templates"]) == len(TEMPLATE_NAMES)
            assert [t["name"] for t in payload["templates"]] == list(TEMPLATE_NAMES)

            conn.request("GET", "/")
            index_resp = conn.getresponse()
            html = index_resp.read().decode("utf-8")
            assert index_resp.status == 200
            assert 'id="templates-btn"' in html
            assert 'id="templates-modal"' in html
            assert "/api/templates" in html
            assert "Scenario Templates" in html

            script_match = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
            assert script_match is not None
            js_path = tmp_path / "runs_hub.js"
            js_path.write_text(script_match.group(1), encoding="utf-8")

            node_bin = shutil.which("node")
            assert node_bin is not None
            check_proc = subprocess.run(
                [node_bin, "--check", str(js_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert check_proc.returncode == 0, check_proc.stderr
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
