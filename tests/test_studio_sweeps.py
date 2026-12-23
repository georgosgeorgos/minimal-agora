from __future__ import annotations

import http.client
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from minimal_agora.runs_index import (
    _INDEX_HTML_TEMPLATE,
    collect_runs_index,
    collect_sweeps_index,
    generate_runs_index,
)
from minimal_agora.scenario import load_scenario
from minimal_agora.studio import create_studio_server
from minimal_agora.sweep import parse_vary_specs, run_parameter_sweep

REPO_ROOT = Path(__file__).parent.parent
INTELLIGENCE_SCENARIO = REPO_ROOT / "scenarios" / "examples" / "intelligence.yaml"


@pytest.fixture(scope="module")
def sweep_workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Run a small 2-point mock sweep inside ``tmp_path / 'sweep-alpha'``."""
    workspace = tmp_path_factory.mktemp("studio_sweeps")
    scenario = load_scenario(INTELLIGENCE_SCENARIO)
    scenario.n_trajectories = 2
    scenario.step_budget = 3
    scenario.termination["max_steps"] = 3
    vary_specs = parse_vary_specs(["prompt_caching=true,false"])
    run_parameter_sweep(scenario, vary_specs, workspace / "sweep-alpha", mock=True)
    return workspace


def test_collect_sweeps_index_nested_and_root(sweep_workspace: Path) -> None:
    nested = collect_sweeps_index(sweep_workspace)
    assert nested["n_sweeps"] == 1
    assert len(nested["sweeps"]) == 1

    sweep = nested["sweeps"][0]
    assert sweep["dirname"] == "sweep-alpha"
    assert sweep["n_grid_points"] == 2
    assert sweep["links"]["comparison"] == "sweep-alpha/comparison_dashboard.html"
    assert "min_p_value" in sweep
    assert isinstance(sweep["min_p_value"], float)
    assert "significant" in sweep
    assert isinstance(sweep["significant"], bool)

    root = collect_sweeps_index(sweep_workspace / "sweep-alpha")
    assert root["n_sweeps"] == 1
    assert root["sweeps"][0]["dirname"] == "."
    assert root["sweeps"][0]["n_grid_points"] == 2
    assert root["sweeps"][0]["links"]["comparison"] == "comparison_dashboard.html"


def test_collect_runs_index_and_sensitivity_ui(sweep_workspace: Path) -> None:
    runs_data = collect_runs_index(sweep_workspace)
    assert len(runs_data["sweeps"]) == 1
    assert runs_data["sweeps"][0]["dirname"] == "sweep-alpha"

    index_path = generate_runs_index(sweep_workspace)
    assert index_path.is_file()
    html = index_path.read_text(encoding="utf-8")
    assert "sweep-section" in html
    assert "sweep-sensitivity-table" in html
    assert "sweep-cost-table" in html
    assert "Parameter Sensitivity" in html
    assert "Mean Outcomes (95% CI)" in html
    assert "Exact p" in html


def test_studio_server_sweeps_endpoints(sweep_workspace: Path) -> None:
    server, _ = create_studio_server(sweep_workspace, port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/sweeps")
            resp = conn.getresponse()
            payload = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("application/json")
            assert resp.getheader("X-Content-Type-Options") == "nosniff"
            assert payload["n_sweeps"] == 1
            assert payload["sweeps"][0]["dirname"] == "sweep-alpha"

            for route in (
                "/sweep-alpha/comparison_dashboard.html",
                "/sweep-alpha/index.html",
            ):
                conn.request("GET", route)
                resp = conn.getresponse()
                resp.read()
                assert resp.status == 200
                assert resp.getheader("Content-Type", "").startswith("text/html")

            conn.request("GET", "/")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("text/html")
            assert "sweep-alpha" in body
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_sweep_own_index_embeds_sweeps_and_parameter_sensitivity(sweep_workspace: Path) -> None:
    index_path = sweep_workspace / "sweep-alpha" / "index.html"
    assert index_path.is_file()
    html = index_path.read_text(encoding="utf-8")
    assert "Parameter Sensitivity" in html

    match = re.search(r"let DATA = (\{.*?\});", html)
    assert match is not None
    embedded = json.loads(match.group(1))
    assert isinstance(embedded.get("sweeps"), list)
    assert len(embedded["sweeps"]) == 1
    assert embedded["sweeps"][0]["dirname"] == "."
    assert embedded["sweeps"][0]["n_grid_points"] == 2


def test_collect_sweeps_index_ignores_escaping_symlink(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    outside = tmp_path / "outside_sweep"
    outside.mkdir()
    (outside / "sweep_summary.json").write_text(
        json.dumps({"scenario": "escaped", "runs": []}),
        encoding="utf-8",
    )
    (runs_dir / "escape").symlink_to(outside, target_is_directory=True)

    result = collect_sweeps_index(runs_dir)
    assert result["n_sweeps"] == 0
    assert result["sweeps"] == []


def test_collect_sweeps_index_handles_malformed_summary(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    list_dir = runs_dir / "list-sweep"
    list_dir.mkdir(parents=True)
    (list_dir / "sweep_summary.json").write_text("[]", encoding="utf-8")

    null_dir = runs_dir / "null-fields-sweep"
    null_dir.mkdir(parents=True)
    (null_dir / "sweep_summary.json").write_text(
        json.dumps(
            {
                "scenario": "null-test",
                "sensitivity": None,
                "runs": [
                    {
                        "name": "r0",
                        "overrides": None,
                        "leading_outcome": None,
                        "leading_rate": None,
                        "estimated_cost_usd": None,
                        "cache_hit_rate": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    result = collect_sweeps_index(runs_dir)
    assert result["n_sweeps"] == 1
    entry = result["sweeps"][0]
    assert entry["dirname"] == "null-fields-sweep"
    assert entry["n_grid_points"] == 1
    assert entry["runs"][0]["leading_outcome"] == "unclassified"
    assert entry["runs"][0]["leading_rate"] == 0.0
    assert entry["runs"][0]["estimated_cost_usd"] == 0.0
    assert entry["runs"][0]["cache_hit_rate"] == 0.0


def test_runs_index_esc_escapes_double_and_single_quotes() -> None:
    match = re.search(r"function esc\(s\)\s*\{.*?\n\}", _INDEX_HTML_TEMPLATE, re.DOTALL)
    assert match is not None
    esc_src = match.group(0)
    assert "&quot;" in esc_src
    assert "&#39;" in esc_src

    if shutil.which("node"):
        js = esc_src + "\nconsole.log(JSON.stringify(esc(process.argv[1])));\n"
        proc = subprocess.run(
            ["node", "-e", js, """a"b'c<>&"""],
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(proc.stdout) == "a&quot;b&#39;c&lt;&gt;&amp;"


def test_api_compare_empty_dirs_returns_400_without_leaking_path(tmp_path: Path) -> None:
    (tmp_path / "empty_a").mkdir()
    (tmp_path / "empty_b").mkdir()

    server, _ = create_studio_server(tmp_path, port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/compare?runs=empty_a,empty_b")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            assert resp.status == 400
            assert str(tmp_path) not in body
            assert str(tmp_path.resolve()) not in body
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
