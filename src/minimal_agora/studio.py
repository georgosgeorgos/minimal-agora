"""Local multi-run Studio web server for minimal-agora.

Regenerates the Runs Hub (index.html) and serves index.html, per-run
dashboard.html, explorer.html, brief.md, report.json, and
comparison_dashboard.html using only Python's standard library, with strict
path-traversal and allowlist protection.
"""

from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from minimal_agora.runs_index import collect_runs_index, generate_runs_index

_ALLOWED_SUFFIXES = frozenset({".html", ".md", ".json", ".png", ".svg", ".css", ".js", ".txt"})

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


class PathTraversalError(PermissionError):
    """Raised when a requested path escapes the studio root or violates allowlist rules."""


def resolve_studio_path(runs_root: Path, raw_url_path: str) -> Path:
    """Safely resolve an HTTP URL path inside ``runs_root``.

    Raises ``PathTraversalError`` on traversal attempts, hidden dotfiles,
    symlinks escaping ``runs_root``, or disallowed file extensions.
    Raises ``FileNotFoundError`` when the safe target does not exist.
    """
    decoded = unquote(raw_url_path)
    if "\x00" in decoded or "\\" in decoded:
        raise PathTraversalError("Invalid characters in request path")

    rel = decoded.lstrip("/")
    if not rel:
        rel = "index.html"

    parts = [p for p in rel.split("/") if p]
    if any(part in (".", "..") or part.startswith(".") for part in parts):
        raise PathTraversalError("Path traversal or hidden file access denied")

    root_resolved = runs_root.resolve()
    candidate = (root_resolved / Path(*parts)).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PathTraversalError("Resolved path escapes studio root")

    if candidate.is_dir():
        candidate = (candidate / "index.html").resolve()
        if not candidate.is_relative_to(root_resolved):
            raise PathTraversalError("Resolved directory index escapes studio root")

    if candidate.suffix.lower() not in _ALLOWED_SUFFIXES:
        raise PathTraversalError(f"File type not allowed: {candidate.suffix or '(none)'}")

    if not candidate.is_file():
        raise FileNotFoundError(str(candidate))

    return candidate


def _content_type_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _CONTENT_TYPES:
        return _CONTENT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def make_studio_handler(
    runs_dir: Path,
    *,
    generate_briefs: bool = False,
) -> type[BaseHTTPRequestHandler]:
    """Create a request handler class bound to ``runs_dir``."""
    runs_root = Path(runs_dir).resolve()

    class StudioHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/index":
                self._serve_api_index()
                return

            try:
                target = resolve_studio_path(runs_root, path)
            except PathTraversalError:
                self.send_error(403, "Forbidden")
                return
            except FileNotFoundError:
                self.send_error(404, "Not Found")
                return

            try:
                body = target.read_bytes()
            except OSError:
                self.send_error(500, "Failed to read artifact")
                return

            self.send_response(200)
            self.send_header("Content-Type", _content_type_for(target))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def _serve_api_index(self) -> None:
            try:
                data = collect_runs_index(runs_root, generate_briefs=generate_briefs)
            except ValueError:
                self.send_error(404, "Runs directory not found")
                return
            body = json.dumps(data, default=str).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return StudioHandler


def create_studio_server(
    runs_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    generate_briefs: bool = False,
) -> tuple[ThreadingHTTPServer, Path]:
    """Regenerate the Runs Hub index and return a ready ``ThreadingHTTPServer``."""
    runs_root = Path(runs_dir)
    index_path = generate_runs_index(runs_root, generate_briefs=generate_briefs)
    handler_cls = make_studio_handler(runs_root, generate_briefs=generate_briefs)
    server = ThreadingHTTPServer((host, port), handler_cls)
    return server, index_path


def start_studio(
    runs_dir: Path,
    *,
    port: int = 8765,
    generate_briefs: bool = False,
    open_browser: bool = False,
) -> None:
    """Regenerate the Runs Hub index and serve the local Studio web UI."""
    server, index_path = create_studio_server(
        runs_dir,
        host="127.0.0.1",
        port=port,
        generate_briefs=generate_briefs,
    )
    bound_port = server.server_address[1]
    url = f"http://127.0.0.1:{bound_port}/"
    print(f"minimal-agora Studio: {url}")
    print(f"Serving runs hub:     {index_path.resolve()}")
    print("Press Ctrl+C to stop\n")

    if open_browser:
        import webbrowser

        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStudio stopped.")
    finally:
        server.server_close()
