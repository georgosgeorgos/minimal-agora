from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from minimal_agora.demo import generate_demo_comparison, generate_demo_run
from minimal_agora.studio import (
    PathTraversalError,
    create_studio_server,
    resolve_studio_path,
    resolve_studio_run_dir,
)


def test_resolve_studio_path_valid_targets(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "my-run"
    run_dir.mkdir(parents=True)

    index_file = runs_root / "index.html"
    index_file.write_text("<html>hub</html>", encoding="utf-8")
    comparison_file = runs_root / "comparison_dashboard.html"
    comparison_file.write_text("<html>compare</html>", encoding="utf-8")
    dashboard_file = run_dir / "dashboard.html"
    dashboard_file.write_text("<html>dash</html>", encoding="utf-8")
    explorer_file = run_dir / "explorer.html"
    explorer_file.write_text("<html>explorer</html>", encoding="utf-8")
    brief_file = run_dir / "brief.md"
    brief_file.write_text("# Brief\n", encoding="utf-8")

    assert resolve_studio_path(runs_root, "/") == index_file.resolve()
    assert resolve_studio_path(runs_root, "/index.html") == index_file.resolve()
    assert resolve_studio_path(runs_root, "/my-run/dashboard.html") == dashboard_file.resolve()
    assert resolve_studio_path(runs_root, "/my-run/explorer.html") == explorer_file.resolve()
    assert resolve_studio_path(runs_root, "/my-run/brief.md") == brief_file.resolve()
    assert resolve_studio_path(runs_root, "/comparison_dashboard.html") == comparison_file.resolve()


@pytest.mark.parametrize(
    "raw_path",
    [
        "/../etc/passwd",
        "/%2e%2e/secret.txt",
        "/run/../../secret.html",
        "/foo\\bar.html",
        "/index.html%00.png",
        "/.env",
        "/run/.hidden.json",
        "/run/script.py",
    ],
)
def test_resolve_studio_path_rejects_traversal_dotfiles_and_disallowed_extensions(
    tmp_path: Path, raw_path: str
) -> None:
    runs_root = tmp_path / "runs"
    (runs_root / "run").mkdir(parents=True)
    (runs_root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (runs_root / "run" / ".hidden.json").write_text("{}", encoding="utf-8")
    (runs_root / "run" / "script.py").write_text("print('hi')\n", encoding="utf-8")

    with pytest.raises(PathTraversalError):
        resolve_studio_path(runs_root, raw_path)


def test_resolve_studio_path_rejects_symlink_escaping_root(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    outside_file = tmp_path / "secret.html"
    outside_file.write_text("<html>secret</html>", encoding="utf-8")

    escaping_link = runs_root / "escape.html"
    escaping_link.symlink_to(outside_file)

    with pytest.raises(PathTraversalError):
        resolve_studio_path(runs_root, "/escape.html")


def test_resolve_studio_path_missing_allowed_file_raises_not_found(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    with pytest.raises(FileNotFoundError):
        resolve_studio_path(runs_root, "/nonexistent.html")


def test_studio_server_routes_and_security(tmp_path: Path) -> None:
    generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=13)
    server, _ = create_studio_server(tmp_path, port=0, generate_briefs=True)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("text/html")
            assert resp.getheader("X-Content-Type-Options") == "nosniff"
            assert "minimal-agora Runs Hub" in body

            conn.request("GET", "/comparison_dashboard.html")
            resp = conn.getresponse()
            resp.read()
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("text/html")

            for route, expected_prefix in [
                ("/demo-deepseek-cached/dashboard.html", "text/html"),
                ("/demo-deepseek-cached/explorer.html", "text/html"),
                ("/demo-deepseek-cached/brief.md", "text/markdown"),
            ]:
                conn.request("GET", route)
                resp = conn.getresponse()
                resp.read()
                assert resp.status == 200
                assert resp.getheader("Content-Type", "").startswith(expected_prefix)

            conn.request("GET", "/api/index")
            resp = conn.getresponse()
            payload = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("application/json")
            assert payload["totals"]["n_runs"] == 2

            for forbidden_route in ["/../etc/passwd", "/%2e%2e/secret.html", "/.env"]:
                conn.request("GET", forbidden_route)
                resp = conn.getresponse()
                resp.read()
                assert resp.status == 403

            conn.request("GET", "/missing.html")
            resp = conn.getresponse()
            resp.read()
            assert resp.status == 404
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_resolve_studio_run_dir_valid(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "my-run"
    run_dir.mkdir(parents=True)

    assert resolve_studio_run_dir(runs_root, "my-run") == run_dir.resolve()


@pytest.mark.parametrize(
    "raw_run_name",
    [
        "../etc",
        "a/b",
        "a\\b",
        ".hidden",
        "..",
        "",
        "run\x00",
        "%2e%2e",
        ".",
    ],
)
def test_resolve_studio_run_dir_rejects_invalid_and_traversal_names(
    tmp_path: Path, raw_run_name: str
) -> None:
    runs_root = tmp_path / "runs"
    (runs_root / ".hidden").mkdir(parents=True)

    with pytest.raises(PathTraversalError):
        resolve_studio_run_dir(runs_root, raw_run_name)


def test_resolve_studio_run_dir_rejects_symlink_escaping_root(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    outside_dir = tmp_path / "outside-run"
    outside_dir.mkdir()

    escaping_link = runs_root / "escape-run"
    escaping_link.symlink_to(outside_dir)

    with pytest.raises(PathTraversalError):
        resolve_studio_run_dir(runs_root, "escape-run")


def test_resolve_studio_run_dir_missing_raises_not_found(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    with pytest.raises(FileNotFoundError):
        resolve_studio_run_dir(runs_root, "nonexistent-run")


def test_studio_server_compare_and_refresh_endpoints(tmp_path: Path) -> None:
    generate_demo_comparison(tmp_path, n_trajectories=2, steps=4, seed=13)
    server, _ = create_studio_server(tmp_path, port=0, generate_briefs=True)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(
                "GET",
                "/api/compare?runs=demo-deepseek-cached,demo-sonnet-high-shock",
            )
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("text/html")
            assert resp.getheader("X-Content-Type-Options") == "nosniff"
            assert "Experiment Comparator" in body
            assert "demo-deepseek-cached" in body
            assert "demo-sonnet-high-shock" in body

            conn.request("GET", "/api/compare?runs=demo-deepseek-cached")
            resp = conn.getresponse()
            resp.read()
            assert resp.status == 400

            for forbidden_query in [
                "/api/compare?runs=demo-deepseek-cached,../etc",
                "/api/compare?runs=demo-deepseek-cached,.env",
            ]:
                conn.request("GET", forbidden_query)
                resp = conn.getresponse()
                resp.read()
                assert resp.status == 403

            conn.request("GET", "/api/compare?runs=demo-deepseek-cached,nonexistent-run")
            resp = conn.getresponse()
            resp.read()
            assert resp.status == 404

            generate_demo_run(
                tmp_path,
                n_trajectories=2,
                steps=4,
                seed=99,
                run_name="demo-newly-added",
            )

            conn.request("POST", "/api/refresh")
            resp = conn.getresponse()
            payload = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith("application/json")
            assert resp.getheader("X-Content-Type-Options") == "nosniff"
            assert payload["totals"]["n_runs"] == 3

            conn.request("GET", "/")
            resp = conn.getresponse()
            hub_body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "demo-newly-added" in hub_body
            assert "compare-selected-btn" in hub_body
            assert "refresh-btn" in hub_body
            assert "run-check" in hub_body
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
