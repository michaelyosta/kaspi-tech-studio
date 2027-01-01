#!/usr/bin/env python3
"""Stdlib-only local development and QA server with Cloudflare Pages SPA parity.

Usage:
    .venv/bin/python serve.py [--port 8000] [--host 127.0.0.1] [--dir studio]

Tests can import `start_studio_server(studio_dir, host="127.0.0.1", port=0)` as a
context manager yielding the live `base_url`.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import sys
import threading
from typing import Iterator
from urllib.parse import unquote, urlsplit

try:
    from build_studio import CATEGORY_SLUGS as _STUDIO_CATEGORY_SLUGS
except Exception:
    _STUDIO_CATEGORY_SLUGS = (
        "monitors",
        "cpus",
        "gpus",
        "motherboards",
        "ram",
        "ssds",
        "hdds",
        "psu",
        "coolers",
        "cases",
        "laptops",
        "smartphones",
        "tablets",
        "tvs",
        "tv_boxes",
        "mice",
        "keyboards",
        "headphones",
        "controllers",
        "fridges",
        "washers",
        "vacuums",
        "robot_vacuums",
        "coffee",
        "kettles",
        "meat_grinders",
    )

LEGACY_HTML_SLUGS = frozenset(_STUDIO_CATEGORY_SLUGS)
LEGACY_GLOBAL_MONITORS_PATHS = frozenset({"/global_monitors", "/global_monitors.html"})
SINGLE_HTML_REDIRECT_RE = re.compile(r"^/([a-z0-9_]+)\.html$")

HIDDEN_METADATA_NAMES = frozenset({"_redirects", "_headers"})
ALLOWED_REPORT_REASONS = frozenset({"price_outdated", "wrong_spec", "duplicate", "scam_spam", "other"})
MAX_REPORT_BODY_BYTES = 8192
ALLOWED_EXACT_ORIGINS = frozenset({
    "https://pareto.showalove.ru",
    "https://bench.showalove.ru",
    "https://kaspi-tech-studio.pages.dev",
})


def _is_allowed_origin(origin: str) -> bool:
    if not origin:
        return True
    if origin in ALLOWED_EXACT_ORIGINS:
        return True
    try:
        parsed = urlsplit(origin)
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and host.endswith(".kaspi-tech-studio.pages.dev"):
            return True
        if parsed.scheme in {"http", "https"} and host in {"127.0.0.1", "localhost"}:
            return True
    except ValueError:
        return False
    return False

DEFAULT_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

STATIC_EXTENSIONS = frozenset(
    {
        ".js",
        ".mjs",
        ".css",
        ".json",
        ".html",
        ".htm",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".svg",
        ".ico",
        ".map",
        ".txt",
        ".xml",
        ".woff",
        ".woff2",
        ".ttf",
        ".wasm",
    }
)

MIME_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".xml": "application/xml; charset=utf-8",
    ".wasm": "application/wasm",
}


def _content_type_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_TYPES:
        return MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _is_forbidden_segment(segment: str) -> bool:
    return segment in {"..", ""} or segment.startswith(".") or segment in HIDDEN_METADATA_NAMES


def _cache_control_for(rel_posix: str) -> str:
    return "public, max-age=0, must-revalidate"


def _load_security_headers(studio_root: Path) -> dict[str, str]:
    """Mirror global /* security headers from studio/_headers with safe defaults."""
    headers = dict(DEFAULT_SECURITY_HEADERS)
    headers_path = studio_root / "_headers"
    if not headers_path.is_file():
        return headers
    try:
        in_global = False
        for raw_line in headers_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if not raw_line[0].isspace():
                in_global = stripped == "/*"
                continue
            if in_global and ":" in stripped:
                key, val = stripped.split(":", 1)
                key = key.strip()
                if key.lower() != "cache-control":
                    headers[key] = val.strip()
    except OSError:
        pass
    return headers


def _make_handler(studio_root: Path, *, quiet: bool = False) -> type[BaseHTTPRequestHandler]:
    resolved_root = studio_root.resolve()
    security_headers = _load_security_headers(resolved_root)

    class StudioRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            if not quiet:
                super().log_message(format, *args)

        def _write_security_headers(self) -> None:
            for key, val in security_headers.items():
                self.send_header(key, val)

        def _send_bytes(
            self,
            status: HTTPStatus,
            body: bytes,
            *,
            content_type: str,
            cache_control: str | None = None,
            head_only: bool = False,
        ) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self._write_security_headers()
                if cache_control:
                    self.send_header("Cache-Control", cache_control)
                self.end_headers()
                if not head_only and body:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_redirect(self, location: str, *, head_only: bool = False) -> None:
            try:
                self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self._write_security_headers()
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_204(self) -> None:
            try:
                self.send_response(HTTPStatus.NO_CONTENT)
                self._write_security_headers()
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_404(self, *, head_only: bool = False) -> None:
            self._send_bytes(
                HTTPStatus.NOT_FOUND,
                b"404 Not Found\n",
                content_type="text/plain; charset=utf-8",
                cache_control="no-store",
                head_only=head_only,
            )

        def _send_file(self, path: Path, rel_posix: str, *, head_only: bool = False) -> None:
            try:
                data = path.read_bytes()
            except OSError:
                self._send_404(head_only=head_only)
                return
            self._send_bytes(
                HTTPStatus.OK,
                data,
                content_type=_content_type_for(path),
                cache_control=_cache_control_for(rel_posix),
                head_only=head_only,
            )

        def _dispatch(self, *, head_only: bool) -> None:
            split = urlsplit(self.path)
            raw_path = unquote(split.path)
            query_suffix = f"?{split.query}" if split.query else ""

            if "\x00" in raw_path or "\\" in raw_path:
                self._send_404(head_only=head_only)
                return

            if raw_path == "/api/report":
                self._send_json(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"ok": False, "error": "method_not_allowed"},
                    {"Allow": "POST, OPTIONS"},
                )
                return
            if raw_path.startswith("/api/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
                return

            if raw_path == "/index.html":
                self._send_redirect(f"/{query_suffix}", head_only=head_only)
                return

            if raw_path in LEGACY_GLOBAL_MONITORS_PATHS:
                self._send_redirect(f"/monitors{query_suffix}", head_only=head_only)
                return

            html_match = SINGLE_HTML_REDIRECT_RE.match(raw_path)
            if html_match and html_match.group(1) in LEGACY_HTML_SLUGS:
                slug = html_match.group(1)
                self._send_redirect(f"/{slug}{query_suffix}", head_only=head_only)
                return

            stripped = raw_path.lstrip("/")
            if not stripped:
                index_path = (resolved_root / "index.html").resolve()
                if index_path.is_relative_to(resolved_root) and index_path.is_file():
                    self._send_file(index_path, "index.html", head_only=head_only)
                else:
                    self._send_404(head_only=head_only)
                return

            raw_segments = [seg for seg in stripped.split("/") if seg != ""]
            if any(_is_forbidden_segment(seg) for seg in raw_segments):
                self._send_404(head_only=head_only)
                return

            rel_candidate = "/".join(raw_segments)
            candidate = (resolved_root / rel_candidate).resolve()
            if not candidate.is_relative_to(resolved_root):
                self._send_404(head_only=head_only)
                return

            try:
                resolved_rel = candidate.relative_to(resolved_root)
            except ValueError:
                self._send_404(head_only=head_only)
                return

            first_seg = raw_segments[0].lower()
            if first_seg == "functions":
                self._send_404(head_only=head_only)
                return

            if any(part.startswith(".") or part in HIDDEN_METADATA_NAMES for part in resolved_rel.parts):
                self._send_404(head_only=head_only)
                return

            if candidate.is_file():
                self._send_file(candidate, resolved_rel.as_posix(), head_only=head_only)
                return

            if raw_path == "/favicon.ico":
                self._send_204()
                return

            first_seg = raw_segments[0]
            suffix = Path(raw_segments[-1]).suffix.lower()
            if first_seg in {"assets", "data"} or suffix in STATIC_EXTENSIONS:
                self._send_404(head_only=head_only)
                return

            index_path = (resolved_root / "index.html").resolve()
            if index_path.is_relative_to(resolved_root) and index_path.is_file():
                self._send_file(index_path, "index.html", head_only=head_only)
            else:
                self._send_404(head_only=head_only)

        def _send_json(self, status: HTTPStatus, payload: dict, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self._write_security_headers()
                self.send_header("Cache-Control", "no-store")
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.end_headers()
                if raw:
                    self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _cors_headers(self, origin: str) -> dict[str, str]:
            if not origin or not _is_allowed_origin(origin):
                return {}
            return {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "86400",
                "Vary": "Origin",
            }

        def _read_request_body(self) -> tuple[bytes | None, HTTPStatus | None, str | None]:
            te = (self.headers.get("Transfer-Encoding") or "").lower()
            if "chunked" in te:
                buf = bytearray()
                while True:
                    size_line = self.rfile.readline(1024)
                    if not size_line:
                        return None, HTTPStatus.BAD_REQUEST, "invalid_json"
                    try:
                        chunk_size = int(size_line.split(b";", 1)[0].strip(), 16)
                    except ValueError:
                        return None, HTTPStatus.BAD_REQUEST, "invalid_json"
                    if chunk_size == 0:
                        while True:
                            trailer = self.rfile.readline(1024)
                            if not trailer or trailer in (b"\r\n", b"\n"):
                                break
                        break
                    if chunk_size < 0 or len(buf) + chunk_size > MAX_REPORT_BODY_BYTES:
                        return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "payload_too_large"
                    chunk = self.rfile.read(chunk_size)
                    if len(chunk) != chunk_size:
                        return None, HTTPStatus.BAD_REQUEST, "invalid_json"
                    buf.extend(chunk)
                    crlf = self.rfile.read(2)
                    if crlf not in (b"\r\n", b"\n"):
                        return None, HTTPStatus.BAD_REQUEST, "invalid_json"
                if not buf:
                    return None, HTTPStatus.BAD_REQUEST, "empty_body"
                return bytes(buf), None, None
            try:
                content_len = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return None, HTTPStatus.BAD_REQUEST, "invalid_length"
            if content_len == 0:
                return None, HTTPStatus.BAD_REQUEST, "empty_body"
            if content_len < 0 or content_len > MAX_REPORT_BODY_BYTES:
                return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "payload_too_large"
            return self.rfile.read(content_len), None, None

        def do_GET(self) -> None:
            self._dispatch(head_only=False)

        def do_HEAD(self) -> None:
            self._dispatch(head_only=True)

        def _send_method_not_allowed_api(self) -> None:
            if unquote(urlsplit(self.path).path) == "/api/report":
                self._send_json(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"ok": False, "error": "method_not_allowed"},
                    {"Allow": "POST, OPTIONS"},
                )
            else:
                self._send_404(head_only=False)

        def do_PUT(self) -> None:
            self._send_method_not_allowed_api()

        def do_DELETE(self) -> None:
            self._send_method_not_allowed_api()

        def do_PATCH(self) -> None:
            self._send_method_not_allowed_api()

        def do_OPTIONS(self) -> None:
            split = urlsplit(self.path)
            if unquote(split.path) != "/api/report":
                self._send_404(head_only=False)
                return
            origin = self.headers.get("Origin") or ""
            if origin and not _is_allowed_origin(origin):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_origin"})
                return
            try:
                self.send_response(HTTPStatus.NO_CONTENT)
                self._write_security_headers()
                self.send_header("Cache-Control", "no-store")
                for hk, hv in self._cors_headers(origin).items():
                    self.send_header(hk, hv)
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self) -> None:
            split = urlsplit(self.path)
            raw_path = unquote(split.path)
            if raw_path != "/api/report":
                self._send_404(head_only=False)
                return
            origin = self.headers.get("Origin") or ""
            if origin and not _is_allowed_origin(origin):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_origin"})
                return
            ch = self._cors_headers(origin)
            ct = (self.headers.get("Content-Type") or "").lower()
            if "application/json" not in ct:
                self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"ok": False, "error": "invalid_content_type"}, ch)
                return
            try:
                raw_body, err_status, err_code = self._read_request_body()
                if err_status is not None:
                    self._send_json(err_status, {"ok": False, "error": err_code}, ch)
                    return
                body = json.loads((raw_body or b"").decode("utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_json"}, ch)
                return
            if not isinstance(body, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_payload"}, ch)
                return
            if isinstance(body.get("website"), str) and body["website"].strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_request"}, ch)
                return
            raw_cat = body.get("category")
            raw_item_id = body.get("item_id")
            raw_item_title = body.get("item_title")
            raw_reason = body.get("reason")
            if not all(isinstance(v, str) for v in (raw_cat, raw_item_id, raw_item_title, raw_reason)):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_payload"}, ch)
                return
            category = raw_cat.strip()
            item_id = raw_item_id.strip()
            item_title = raw_item_title.strip()
            reason = raw_reason.strip()
            if category not in LEGACY_HTML_SLUGS:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_category"}, ch)
                return
            if not item_id or not item_title:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing_item"}, ch)
                return
            if reason not in ALLOWED_REPORT_REASONS:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_reason"}, ch)
                return
            page_url = body.get("page_url")
            if page_url is not None:
                if not isinstance(page_url, str) or (page_url.strip() and not re.match(r"^https?://", page_url.strip(), re.I)):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_page_url"}, ch)
                    return
            store = getattr(self.server, "received_reports", None)
            lock = getattr(self.server, "reports_lock", None)
            report_id = 1
            if isinstance(store, list):
                if lock is not None:
                    with lock:
                        report_id = len(store) + 1
                        store.append({**body, "id": report_id})
                else:
                    report_id = len(store) + 1
                    store.append({**body, "id": report_id})
            self._send_json(HTTPStatus.CREATED, {"ok": True, "id": report_id}, ch)

    return StudioRequestHandler


class _StudioHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass):
        super().__init__(server_address, RequestHandlerClass)
        self.received_reports: list[dict] = []
        self.reports_lock = threading.Lock()


def _format_base_url(host: str, port: int) -> str:
    formatted_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"http://{formatted_host}:{port}"


@contextmanager
def start_studio_server(
    studio_dir: Path | str,
    host: str = "127.0.0.1",
    port: int = 0,
) -> Iterator[str]:
    """Start a background local server for `studio_dir` and yield its base URL."""
    studio_root = Path(studio_dir).resolve()
    handler_cls = _make_handler(studio_root, quiet=True)
    server = _StudioHTTPServer((host, port), handler_cls)
    actual_port = int(server.server_address[1])
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.1},
        name=f"kaspi-studio-server-{actual_port}",
        daemon=True,
    )
    thread.start()
    try:
        yield _format_base_url(host, actual_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Serve generated studio/ SPA locally with Cloudflare Pages routing parity."
    )
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000).")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind (default: 127.0.0.1).")
    parser.add_argument("--dir", dest="studio_dir", default="studio", help="Path to built studio dir (default: studio).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    studio_root = Path(args.studio_dir).resolve()
    if not studio_root.is_dir():
        print(f"ERROR: Directory does not exist: {studio_root}", file=sys.stderr)
        return 1
    if not (studio_root / "index.html").is_file():
        print(f"ERROR: Missing index.html in {studio_root}. Run build_studio.py first.", file=sys.stderr)
        return 1

    handler_cls = _make_handler(studio_root, quiet=False)
    server = _StudioHTTPServer((args.host, args.port), handler_cls)
    actual_port = int(server.server_address[1])
    base_url = _format_base_url(args.host, actual_port)
    print(f"Serving {studio_root} at {base_url} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
