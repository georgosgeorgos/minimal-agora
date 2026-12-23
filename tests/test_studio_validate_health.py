from __future__ import annotations

import http.client
import json
import re
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import minimal_agora.studio as studio_mod
from minimal_agora.runs_index import generate_runs_index
from minimal_agora.studio import create_studio_server
from minimal_agora.templates import list_scenario_templates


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


def _http_request(
    port: int,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, http.client.HTTPMessage, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        resp_body = resp.read()
        return resp.status, resp.headers, resp_body
    finally:
        conn.close()


def _post_validate_json(
    port: int,
    payload: dict[str, Any],
) -> tuple[int, http.client.HTTPMessage, dict[str, Any]]:
    raw_body = json.dumps(payload).encode("utf-8")
    status, headers, resp_bytes = _http_request(
        port,
        "POST",
        "/api/validate",
        body=raw_body,
        headers={"Content-Type": "application/json"},
    )
    return status, headers, json.loads(resp_bytes.decode("utf-8"))


def _raw_http_status(port: int, raw_request: bytes) -> int:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(raw_request)
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    response = b"".join(chunks).decode("latin-1")
    status_line = response.splitlines()[0]
    return int(status_line.split()[1])


def test_api_health_reports_version_runs_and_sweeps(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    run_dir = runs_root / "run_a"
    run_dir.mkdir()
    (run_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")

    sweep_dir = runs_root / "sweep_a"
    sweep_dir.mkdir()
    (sweep_dir / "sweep_summary.json").write_text(
        '{"scenario": "sweep-a", "runs": []}\n',
        encoding="utf-8",
    )

    outside_dir = tmp_path / "outside_target"
    outside_dir.mkdir()
    (outside_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")
    (outside_dir / "sweep_summary.json").write_text(
        '{"scenario": "outside-sweep", "runs": []}\n',
        encoding="utf-8",
    )
    (runs_root / "escaped_symlink").symlink_to(outside_dir, target_is_directory=True)

    with _studio_server(runs_root) as port:
        status, headers, body = _http_request(port, "GET", "/api/health")

    assert status == 200
    assert headers.get("Content-Type") == "application/json; charset=utf-8"
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("Cache-Control") == "no-cache"

    data = json.loads(body.decode("utf-8"))
    assert data["status"] == "ok"
    assert isinstance(data["version"], str) and data["version"].strip()
    assert data["runs_count"] == 1
    assert data["sweeps_count"] == 1


def test_api_validate_valid_yaml_json_and_strict_mode(tmp_path: Path) -> None:
    templates = list_scenario_templates()
    tpl = next(item for item in templates if item["name"] == "geopolitics")

    warning_yaml = (
        "name: warn_scenario\n"
        "mode: counterfactual\n"
        "n_trajectories: 2\n"
        "step_budget: 5\n"
        "initial_state:\n"
        "  world:\n"
        "    stability: 0.5\n"
        "wildcards_enabled: true\n"
        "wildcards:\n"
        "  - name: dormant_shock\n"
        "    probability: 0\n"
        "    description: Never fires\n"
        "agents:\n"
        "  - role: actor\n"
        "    name: actor_one\n"
        "    perspective: Acts on world.\n"
    )

    with _studio_server(tmp_path) as port:
        status, headers, data = _post_validate_json(
            port,
            {"yaml": tpl["yaml"], "strict": True},
        )
        assert status == 200
        assert headers.get("Content-Type") == "application/json; charset=utf-8"
        assert headers.get("X-Content-Type-Options") == "nosniff"
        assert headers.get("Cache-Control") == "no-store"
        assert data["valid"] is True
        assert data["errors"] == []
        assert data["warnings"] == []
        assert data["summary"]["scenario_name"] == "geopolitics"
        assert data["summary"]["n_actors"] == 3
        assert len(data["summary"]["cost_estimates"]) > 0

        raw_status, raw_headers, raw_body = _http_request(
            port,
            "POST",
            "/api/validate",
            body=tpl["yaml"].encode("utf-8"),
            headers={"Content-Type": "application/x-yaml"},
        )
        assert raw_status == 200
        assert raw_headers.get("Cache-Control") == "no-store"
        raw_data = json.loads(raw_body.decode("utf-8"))
        assert raw_data["valid"] is True
        assert raw_data["errors"] == []

        warn_status, _, warn_non_strict = _post_validate_json(
            port,
            {"yaml": warning_yaml, "strict": False},
        )
        assert warn_status == 200
        assert warn_non_strict["valid"] is True
        assert warn_non_strict["warnings"]

        strict_status, _, warn_strict = _post_validate_json(
            port,
            {"yaml": warning_yaml, "strict": True},
        )
        assert strict_status == 200
        assert warn_strict["valid"] is False
        assert warn_strict["warnings"]


def test_api_validate_invalid_yaml_pydantic_and_security_caps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _studio_server(tmp_path) as port:
        status, headers, malformed = _post_validate_json(
            port,
            {"yaml": "name: [unclosed", "strict": False},
        )
        assert status == 200
        assert headers.get("Cache-Control") == "no-store"
        assert malformed["valid"] is False
        assert any("parse error" in err.lower() for err in malformed["errors"])
        assert malformed["summary"] is None

        status, _, non_mapping = _post_validate_json(
            port,
            {"yaml": "- item1\n- item2", "strict": False},
        )
        assert status == 200
        assert non_mapping["valid"] is False
        assert non_mapping["errors"]
        assert non_mapping["summary"] is None

        status, _, bad_schema = _post_validate_json(
            port,
            {"yaml": "name: bad\nmode: invalid_mode\n", "strict": False},
        )
        assert status == 200
        assert bad_schema["valid"] is False
        assert bad_schema["errors"]
        assert bad_schema["summary"] is None

        # YAML alias bomb must be rejected without expanding
        status, _, alias_bomb = _post_validate_json(
            port,
            {"yaml": "a: &a [1, 2]\nb: *a\n", "strict": False},
        )
        assert status == 200
        assert alias_bomb["valid"] is False
        assert any("alias" in err.lower() for err in alias_bomb["errors"])

        # Non-boolean strict field must be rejected
        status, _, bad_strict = _post_validate_json(
            port,
            {"yaml": "name: ok\n", "strict": "false"},
        )
        assert status == 200
        assert bad_strict["valid"] is False
        assert any("strict" in err.lower() for err in bad_strict["errors"])

        # Empty termination condition dict must not falsely validate
        status, _, bad_term = _post_validate_json(
            port,
            {
                "yaml": (
                    "name: bad-term\n"
                    "mode: counterfactual\n"
                    "initial_state:\n  x: 1\n"
                    "agents:\n  - role: actor\n    name: a1\n    perspective: p\n"
                    "termination:\n  max_steps: 5\n  conditions: [{}]\n"
                ),
                "strict": False,
            },
        )
        assert status == 200
        assert bad_term["valid"] is False
        assert any("termination.conditions" in err for err in bad_term["errors"])

        missing_cl_req = (
            b"POST /api/validate HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Type: application/x-yaml\r\n"
            b"Connection: close\r\n\r\n"
        )
        assert _raw_http_status(port, missing_cl_req) == 400

        for bad_cl in (b"abc", b"-5", b"+10", b"1_0"):
            invalid_cl_req = (
                b"POST /api/validate HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/x-yaml\r\n"
                b"Content-Length: " + bad_cl + b"\r\n"
                b"Connection: close\r\n\r\n"
            )
            assert _raw_http_status(port, invalid_cl_req) == 400

        non_utf8_status, _, _ = _http_request(
            port,
            "POST",
            "/api/validate",
            body=b"\xff\xfe",
            headers={"Content-Type": "application/x-yaml"},
        )
        assert non_utf8_status == 400

        monkeypatch.setattr(studio_mod, "_MAX_VALIDATE_BODY_BYTES", 64)
        oversized_status, _, _ = _http_request(
            port,
            "POST",
            "/api/validate",
            body=b"name: oversized\n" + (b"x" * 128),
            headers={"Content-Type": "application/x-yaml"},
        )
        assert oversized_status == 413


def test_runs_hub_validate_yaml_tab_and_valid_js(tmp_path: Path) -> None:
    index_path = generate_runs_index(tmp_path)
    html = index_path.read_text(encoding="utf-8")

    assert 'id="tab-validate-btn"' in html
    assert 'id="validate-pane"' in html
    assert 'id="val-yaml-input"' in html
    assert "/api/validate" in html

    keydown_match = re.search(
        r"document\.addEventListener\('keydown',\s*\(e\)\s*=>\s*\{(.*?)\}\);",
        html,
        re.DOTALL,
    )
    assert keydown_match is not None
    assert "TEXTAREA" in keydown_match.group(1)

    script_match = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
    assert script_match is not None
    js_path = tmp_path / "runs_hub.js"
    js_path.write_text(script_match.group(1), encoding="utf-8")

    node_bin = shutil.which("node")
    assert node_bin is not None, "node binary is required to validate embedded JS syntax"
    proc = subprocess.run(
        [node_bin, "--check", str(js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
