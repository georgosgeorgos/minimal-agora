from __future__ import annotations

import http.client
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

import pytest

import minimal_agora.studio as studio_mod
from minimal_agora.bundle import verify_research_bundle
from minimal_agora.demo import generate_demo_run
from minimal_agora.runs_index import generate_runs_index
from minimal_agora.scenario import load_scenario
from minimal_agora.studio import (
    PathTraversalError,
    _sanitize_download_stem,
    create_studio_server,
    resolve_studio_bundle_target,
)
from minimal_agora.sweep import parse_vary_specs, run_parameter_sweep

REPO_ROOT = Path(__file__).parent.parent
INTELLIGENCE_SCENARIO = REPO_ROOT / "scenarios" / "examples" / "intelligence.yaml"


@contextmanager
def _studio_server(runs_dir: Path, *, generate_briefs: bool = False) -> Iterator[int]:
    """Start an ephemeral Studio server on port 0 and shut it down cleanly."""
    server, _ = create_studio_server(runs_dir, port=0, generate_briefs=generate_briefs)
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


def _assert_zip_download_headers(headers: http.client.HTTPMessage, body: bytes) -> None:
    assert headers.get("Content-Type") == "application/zip"
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("Cache-Control") == "no-store"
    disposition = headers.get("Content-Disposition") or ""
    assert disposition.startswith('attachment; filename="')
    assert disposition.endswith('.zip"')
    assert int(headers.get("Content-Length") or "0") == len(body)


def test_api_bundle_single_run_downloads_verified_zip(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    generate_demo_run(
        runs_dir,
        n_trajectories=2,
        steps=3,
        seed=17,
        run_name="demo-bundle-run",
    )
    (runs_dir / "demo-bundle-run" / "scenario.yaml").write_text(
        "name: demo-bundle-run\nmode: counterfactual\n",
        encoding="utf-8",
    )

    with _studio_server(runs_dir, generate_briefs=True) as port:
        status, headers, body = _http_get(port, "/api/bundle?target=demo-bundle-run")
        assert status == 200
        _assert_zip_download_headers(headers, body)
        assert headers.get("Content-Disposition") == 'attachment; filename="demo-bundle-run.zip"'

        downloaded = tmp_path / "downloaded.zip"
        downloaded.write_bytes(body)
        verification = verify_research_bundle(downloaded)
        assert verification["valid"] is True
        manifest = verification["manifest"]
        assert manifest is not None
        assert manifest["bundle_type"] == "run"
        packaged_paths = {entry["path"] for entry in manifest["files"]}
        assert {"dashboard.html", "brief.md", "report.json", "scenario.yaml"} <= packaged_paths
        assert "trajectory_000/trajectory.json" not in packaged_paths

        traj_status, traj_headers, traj_body = _http_get(
            port,
            "/api/bundle?target=demo-bundle-run&include_trajectories=1",
        )
        assert traj_status == 200
        _assert_zip_download_headers(traj_headers, traj_body)
        traj_zip = tmp_path / "downloaded_with_traj.zip"
        traj_zip.write_bytes(traj_body)
        traj_verification = verify_research_bundle(traj_zip)
        assert traj_verification["valid"] is True
        traj_paths = {entry["path"] for entry in traj_verification["manifest"]["files"]}
        assert "trajectory_000/trajectory.json" in traj_paths


def test_api_bundle_sweep_nested_and_direct_root(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    sweep_dir = runs_root / "sweep-alpha"
    scenario = load_scenario(INTELLIGENCE_SCENARIO)
    scenario.n_trajectories = 2
    scenario.step_budget = 2
    scenario.termination["max_steps"] = 2
    vary_specs = parse_vary_specs(["prompt_caching=true,false"])
    run_parameter_sweep(scenario, vary_specs, sweep_dir, mock=True)

    with _studio_server(runs_root) as port:
        status, headers, body = _http_get(port, "/api/bundle?target=sweep-alpha")
        assert status == 200
        _assert_zip_download_headers(headers, body)
        nested_zip = tmp_path / "sweep_nested.zip"
        nested_zip.write_bytes(body)
        nested_ver = verify_research_bundle(nested_zip)
        assert nested_ver["valid"] is True
        assert nested_ver["manifest"] is not None
        assert nested_ver["manifest"]["bundle_type"] == "sweep"

    with _studio_server(sweep_dir) as port:
        status, headers, body = _http_get(port, "/api/bundle?target=.")
        assert status == 200
        _assert_zip_download_headers(headers, body)
        assert headers.get("Content-Disposition") == 'attachment; filename="sweep-alpha.zip"'
        direct_zip = tmp_path / "sweep_direct.zip"
        direct_zip.write_bytes(body)
        direct_ver = verify_research_bundle(direct_zip)
        assert direct_ver["valid"] is True
        assert direct_ver["manifest"] is not None
        assert direct_ver["manifest"]["bundle_type"] == "sweep"


@pytest.mark.parametrize(
    "raw_target",
    [
        "../outside",
        "a/b",
        ".hidden",
        "%2e%2e",
        "a\\b",
        "a" * 300,
    ],
)
def test_api_bundle_rejects_traversal_hidden_and_nested_targets(
    tmp_path: Path,
    raw_target: str,
) -> None:
    runs_root = tmp_path / "runs"
    (runs_root / ".hidden").mkdir(parents=True)
    (runs_root / ".hidden" / "report.json").write_text('{"ok": true}\n', encoding="utf-8")
    (runs_root / "a" / "b").mkdir(parents=True)
    (runs_root / "a" / "b" / "report.json").write_text('{"ok": true}\n', encoding="utf-8")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "report.json").write_text('{"secret": true}\n', encoding="utf-8")

    # Preserve literal %2e%2e if already percent-encoded; encode backslashes.
    query_val = raw_target if "%" in raw_target else quote(raw_target, safe="")
    with _studio_server(runs_root) as port:
        status, _, _ = _http_get(port, f"/api/bundle?target={query_val}")
        assert status == 403


def test_api_bundle_does_not_double_decode_percent_encoded_dot(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    (runs_root / "report.json").write_text('{"root": true}\n', encoding="utf-8")
    with _studio_server(runs_root) as port:
        # %252e decodes once to literal "%2e" — must NOT double-decode to "." (root)
        status, _, _ = _http_get(port, "/api/bundle?target=%252e")
        assert status == 404


def test_api_bundle_rejects_symlink_child_and_symlink_root(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "report.json").write_text('{"secret": true}\n', encoding="utf-8")

    child_link = runs_root / "linked_outside"
    child_link.symlink_to(outside, target_is_directory=True)

    with _studio_server(runs_root) as port:
        status, _, _ = _http_get(port, "/api/bundle?target=linked_outside")
        assert status == 403

    symlink_root = tmp_path / "symlink_root"
    symlink_root.symlink_to(outside, target_is_directory=True)
    with pytest.raises(PathTraversalError):
        resolve_studio_bundle_target(symlink_root, ".")


def test_api_bundle_missing_target_returns_404(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    with _studio_server(runs_root) as port:
        status, _, _ = _http_get(port, "/api/bundle?target=nonexistent-run")
        assert status == 404


def test_api_bundle_missing_or_multiple_targets_returns_400(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    for name in ("run_a", "run_b"):
        run_dir = runs_root / name
        run_dir.mkdir(parents=True)
        (run_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")

    with _studio_server(runs_root) as port:
        for path in (
            "/api/bundle",
            "/api/bundle?target=",
            "/api/bundle?target=run_a&target=run_b",
        ):
            status, _, _ = _http_get(port, path)
            assert status == 400


def test_api_bundle_empty_directory_returns_400_without_leaking_path(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    (runs_root / "empty_dir").mkdir(parents=True)

    with _studio_server(runs_root) as port:
        status, _, body = _http_get(port, "/api/bundle?target=empty_dir")
        text = body.decode("utf-8", errors="replace")
        assert status == 400
        assert str(tmp_path) not in text
        assert str(tmp_path.resolve()) not in text


def test_api_bundle_enforces_streaming_size_cap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "oversized-run"
    run_dir.mkdir(parents=True)
    (run_dir / "dashboard.html").write_text(
        "<html><body>Dashboard</body></html>\n", encoding="utf-8"
    )
    (run_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")

    monkeypatch.setattr(studio_mod, "_MAX_STUDIO_BUNDLE_BYTES", 10)

    with _studio_server(runs_root) as port:
        status, _, _ = _http_get(port, "/api/bundle?target=oversized-run")
        assert status == 413


def test_sanitize_download_stem() -> None:
    sanitized = _sanitize_download_stem('evil\r\n"name;with/slashes')
    assert "\r" not in sanitized
    assert "\n" not in sanitized
    assert '"' not in sanitized
    assert ";" not in sanitized
    assert "/" not in sanitized
    assert sanitized == "evil-name-with-slashes"

    for empty_or_dot in ("", ".", "..", "...", "---", '.\r\n"/;.'):
        assert _sanitize_download_stem(empty_or_dot) == "research-bundle"

    long_stem = _sanitize_download_stem("a" * 150)
    assert len(long_stem) == 96
    assert long_stem == "a" * 96

    assert _sanitize_download_stem("demo_run-01.v2") == "demo_run-01.v2"


def test_runs_hub_html_gates_bundle_links_and_has_valid_js(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "sample-run"
    run_dir.mkdir(parents=True)
    (run_dir / "dashboard.html").write_text("<html></html>\n", encoding="utf-8")
    (run_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")

    index_path = generate_runs_index(runs_root)
    html = index_path.read_text(encoding="utf-8")

    assert 'id="sweep-bundle-link"' in html
    assert "/api/bundle?target=" in html
    assert "Download Bundle" in html
    assert "IS_STUDIO_SERVER" in html

    # Verify both the sweep bundle link and per-run bundle button are gated behind IS_STUDIO_SERVER.
    sweep_gate = re.search(
        r"const bundleLink = document\.getElementById\('sweep-bundle-link'\);[\s\S]*?"
        r"if \(IS_STUDIO_SERVER && sweepBundleTarget",
        html,
    )
    assert sweep_gate is not None
    run_gate = re.search(
        r"if \(IS_STUDIO_SERVER && !NESTED_HUB_DIR\) \{\s*"
        r"btns\.push\(`<a class=\"action-link bundle-btn\" href=\"/api/bundle\?target=",
        html,
    )
    assert run_gate is not None

    script_match = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
    assert script_match is not None
    js_path = tmp_path / "runs_hub.js"
    js_path.write_text(script_match.group(1), encoding="utf-8")

    node_bin = shutil.which("node")
    if node_bin:
        proc = subprocess.run(
            [node_bin, "--check", str(js_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
