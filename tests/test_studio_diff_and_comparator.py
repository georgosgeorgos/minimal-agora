from __future__ import annotations

import copy
import http.client
import json
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

import yaml

from minimal_agora.compare_dashboard import (
    collect_experiment_comparison,
    render_comparison_html,
)
from minimal_agora.demo import generate_demo_run
from minimal_agora.scenario_diff import _find_contained_scenario_file, diff_run_dirs
from minimal_agora.studio import create_studio_server
from minimal_agora.templates import build_scenario_template


@contextmanager
def _studio_server(runs_dir: Path) -> Iterator[int]:
    """Start an ephemeral Studio server on port 0 and shut it down cleanly."""
    server, _ = create_studio_server(runs_dir, port=0, generate_briefs=False)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _http_get(port: int, path: str) -> tuple[int, http.client.HTTPMessage, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read()
        return resp.status, resp.headers, body
    finally:
        conn.close()


def test_diff_run_dirs_scenario_yaml_inferred_and_symlink_safety(tmp_path: Path) -> None:
    # 1. Structural diff from scenario.yaml
    cfg_a = build_scenario_template("geo", template="geopolitics")
    cfg_b = copy.deepcopy(cfg_a)
    cfg_b["prompt_caching"] = False
    cfg_b["step_budget"] = 35
    cfg_b["initial_state"]["diplomacy"]["escalation_risk"] = 0.75

    run_a = tmp_path / "run_a"
    run_b = tmp_path / "run_b"
    run_a.mkdir()
    run_b.mkdir()
    (run_a / "scenario.yaml").write_text(yaml.safe_dump(cfg_a, sort_keys=False), encoding="utf-8")
    (run_b / "scenario.yaml").write_text(yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8")

    yaml_diff = diff_run_dirs(run_a, run_b)
    assert yaml_diff["source"] == "scenario_yaml"
    assert yaml_diff["has_changes"] is True
    cfg_changes = {item["field"]: item for item in yaml_diff["config"]}
    assert cfg_changes["prompt_caching"] == {"field": "prompt_caching", "old": True, "new": False}
    assert cfg_changes["step_budget"] == {"field": "step_budget", "old": 25, "new": 35}
    assert "diplomacy.escalation_risk" in yaml_diff["initial_state"]["changed"]
    assert yaml_diff["initial_state"]["changed"]["diplomacy.escalation_risk"] == {
        "old": 0.35,
        "new": 0.75,
    }

    # 2. Fallback to inferred trajectory metadata when scenario.yaml is absent
    demos_root = tmp_path / "demos"
    demo_a = generate_demo_run(
        demos_root,
        n_trajectories=2,
        steps=4,
        seed=1,
        run_name="demo-cached",
        model_name="openrouter/deepseek/deepseek-v4.1-flash",
        prompt_caching=True,
    )
    demo_b = generate_demo_run(
        demos_root,
        n_trajectories=2,
        steps=4,
        seed=2,
        run_name="demo-uncached",
        model_name="claude-sonnet-4-20250514",
        prompt_caching=False,
    )

    inferred_diff = diff_run_dirs(Path(demo_a["run_dir"]), Path(demo_b["run_dir"]))
    assert inferred_diff["source"] == "inferred_metadata"
    assert inferred_diff["has_changes"] is True
    inferred_cfg = {item["field"]: item for item in inferred_diff["config"]}
    assert inferred_cfg["prompt_caching_observed"] == {
        "field": "prompt_caching_observed",
        "old": True,
        "new": False,
    }
    assert inferred_cfg["models"] == {
        "field": "models",
        "old": ["openrouter/deepseek/deepseek-v4.1-flash"],
        "new": ["claude-sonnet-4-20250514"],
    }

    # 3. Symlinked scenario.yaml pointing outside must be skipped safely
    outside_yaml = tmp_path / "outside_scenario.yaml"
    outside_yaml.write_text("name: [unclosed-malformed-yaml\n", encoding="utf-8")

    symlink_only_run = tmp_path / "symlink_only_run"
    symlink_only_run.mkdir()
    (symlink_only_run / "scenario.yaml").symlink_to(outside_yaml)

    assert _find_contained_scenario_file(symlink_only_run) is None
    skipped_diff = diff_run_dirs(run_a, symlink_only_run)
    assert skipped_diff["source"] == "unavailable"
    assert skipped_diff["has_changes"] is False

    # Even when trajectories exist alongside a symlinked scenario.yaml, outside file is ignored
    demo_b_dir = Path(demo_b["run_dir"])
    (demo_b_dir / "scenario.yaml").symlink_to(outside_yaml)
    assert _find_contained_scenario_file(demo_b_dir) is None
    fallback_diff = diff_run_dirs(Path(demo_a["run_dir"]), demo_b_dir)
    assert fallback_diff["source"] == "inferred_metadata"
    assert fallback_diff["has_changes"] is True


def test_compare_dashboard_embeds_config_diffs_and_valid_js(tmp_path: Path) -> None:
    run_a = generate_demo_run(
        tmp_path,
        n_trajectories=2,
        steps=4,
        seed=10,
        run_name="run-cached",
        model_name="openrouter/deepseek/deepseek-v4.1-flash",
        prompt_caching=True,
    )
    run_b = generate_demo_run(
        tmp_path,
        n_trajectories=2,
        steps=4,
        seed=20,
        run_name="run-uncached",
        model_name="openrouter/deepseek/deepseek-v4.1-flash",
        prompt_caching=False,
    )
    dirs = [Path(run_a["run_dir"]), Path(run_b["run_dir"])]

    comp = collect_experiment_comparison(dirs)
    assert len(comp["config_diffs"]) == 1
    assert comp["config_diffs"][0]["has_changes"] is True
    assert comp["config_diffs"][0]["source"] == "inferred_metadata"

    html = render_comparison_html(dirs)
    assert 'id="config-diff-card"' in html
    assert 'id="config-diff-table"' in html
    assert "Scenario &amp; Config Diff" in html

    inline_scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert len(inline_scripts) == 1
    js_path = tmp_path / "compare_dashboard.js"
    js_path.write_text(inline_scripts[0], encoding="utf-8")

    node_bin = shutil.which("node")
    assert node_bin is not None, "node binary is required to validate embedded JS syntax"
    proc = subprocess.run(
        [node_bin, "--check", str(js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_studio_api_diff_valid_security_and_errors(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    cfg_a = build_scenario_template("geo", template="geopolitics")
    cfg_b = copy.deepcopy(cfg_a)
    cfg_b["prompt_caching"] = False
    cfg_b["step_budget"] = 40

    run_a = runs_root / "run_a"
    run_b = runs_root / "run_b"
    run_a.mkdir()
    run_b.mkdir()
    (run_a / "scenario.yaml").write_text(yaml.safe_dump(cfg_a, sort_keys=False), encoding="utf-8")
    (run_b / "scenario.yaml").write_text(yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8")

    bad_yaml_run = runs_root / "bad_yaml_run"
    bad_yaml_run.mkdir()
    (bad_yaml_run / "scenario.yaml").write_text("name: [unclosed\n", encoding="utf-8")

    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "scenario.yaml").write_text(
        yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8"
    )
    (runs_root / "linked_run").symlink_to(outside_dir, target_is_directory=True)

    # Materialize traversal/hidden/nested targets on disk to ensure policy rejection (403, not 404)
    (tmp_path / "outside").mkdir()
    hidden_dir = runs_root / ".hidden"
    hidden_dir.mkdir()
    (hidden_dir / "scenario.yaml").write_text(
        yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8"
    )
    nested_dir = runs_root / "a" / "b"
    nested_dir.mkdir(parents=True)
    (nested_dir / "scenario.yaml").write_text(
        yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8"
    )

    with _studio_server(runs_root) as port:
        # Valid diff request
        status, headers, body = _http_get(port, "/api/diff?a=run_a&b=run_b")
        assert status == 200
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        assert headers.get("X-Content-Type-Options") == "nosniff"
        assert headers.get("Cache-Control") == "no-cache"
        payload = json.loads(body.decode("utf-8"))
        assert payload["source"] == "scenario_yaml"
        assert payload["has_changes"] is True

        # Traversal, dot, hidden, nested, overlong, and symlink targets -> 403
        forbidden_targets = ["../outside", ".", ".hidden", "a/b", "x" * 300, "linked_run"]
        for target in forbidden_targets:
            encoded = quote(target, safe="")
            for query in (f"a={encoded}&b=run_b", f"a=run_a&b={encoded}"):
                bad_status, _, _ = _http_get(port, f"/api/diff?{query}")
                assert bad_status == 403, f"Expected 403 for {query}, got {bad_status}"

        # Also verify unencoded traversal/nested forms
        for raw_query in (
            "a=../outside&b=run_b",
            "a=run_a&b=../outside",
            "a=a/b&b=run_b",
        ):
            raw_status, _, _ = _http_get(port, f"/api/diff?{raw_query}")
            assert raw_status == 403, f"Expected 403 for {raw_query}, got {raw_status}"

        # Non-existent run -> 404
        for query in ("a=does_not_exist&b=run_b", "a=run_a&b=does_not_exist"):
            nf_status, _, _ = _http_get(port, f"/api/diff?{query}")
            assert nf_status == 404

        # Missing or multiple a/b query parameters -> 400
        for invalid_path in (
            "/api/diff",
            "/api/diff?a=run_a",
            "/api/diff?b=run_b",
            "/api/diff?a=run_a&a=run_b&b=run_b",
            "/api/diff?a=run_a&b=run_b&b=run_a",
            "/api/diff?a=&b=run_b",
        ):
            bad_q_status, _, _ = _http_get(port, invalid_path)
            assert bad_q_status == 400, f"Expected 400 for {invalid_path}, got {bad_q_status}"

        # Malformed scenario.yaml -> 400 without leaking filesystem path
        malformed_status, _, malformed_body = _http_get(port, "/api/diff?a=run_a&b=bad_yaml_run")
        assert malformed_status == 400
        assert str(tmp_path) not in malformed_body.decode("utf-8", errors="replace")
