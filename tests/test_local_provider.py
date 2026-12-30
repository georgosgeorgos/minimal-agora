"""The local provider talks to any OpenAI-compatible server (#39)."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from minimal_agora.loop import estimate_token_cost
from minimal_agora.providers.local_provider import LocalModelProvider


@pytest.fixture
def server():
    requests: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append({"path": self.path, "body": body})
            reply = {
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 3},
            }
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1", requests
    httpd.shutdown()
    httpd.server_close()


def test_invoke_sends_chat_request_and_reads_usage(server, monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    url, requests = server
    provider = LocalModelProvider(model="qwen", base_url=url, json_mode=True)

    result = asyncio.run(provider.invoke("hello", tmp_path, system_prompt="be brief"))

    assert result.output == '{"ok": true}'
    assert (result.input_tokens, result.output_tokens) == (11, 3)
    sent = requests[0]["body"]
    assert requests[0]["path"] == "/v1/chat/completions"
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    assert sent["response_format"] == {"type": "json_object"}
    assert estimate_token_cost(1000, 1000, result.model) == 0.0


def test_unreachable_server_is_a_retryable_error(tmp_path: Path):
    provider = LocalModelProvider(base_url="http://127.0.0.1:9/v1")
    with pytest.raises(RuntimeError, match="Local model server"):
        asyncio.run(provider.invoke("hello", tmp_path, timeout=2))
