from __future__ import annotations

import base64
import http.server
import importlib.util
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

WEB_SERVER = Path(__file__).resolve().parent.parent / "web" / "server.py"
_spec = importlib.util.spec_from_file_location("opencode_web_server", WEB_SERVER)
assert _spec is not None and _spec.loader is not None
_web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_web)


class _Upstream(http.server.BaseHTTPRequestHandler):
    auth_headers: list[str | None] = []

    def do_GET(self) -> None:
        self.auth_headers.append(self.headers.get("Authorization"))
        if self.path == "/api/info":
            body = b'{"version":"test"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/event":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: first\n\n")
            self.wfile.flush()
            time.sleep(1.0)
            self.wfile.write(b"data: second\n\n")
            self.wfile.flush()
        else:
            self.send_error(404)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def proxy() -> Iterator[str]:
    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()

    class Handler(_web.ProxyHandler):
        opencode_port = upstream.server_address[1]
        opencode_username = "opencode"
        opencode_password = "secret"

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    upstream.shutdown()
    upstream.server_close()


def test_proxy_injects_basic_auth(proxy: str) -> None:
    _Upstream.auth_headers.clear()
    with urllib.request.urlopen(proxy + "/api/info") as resp:
        assert resp.read() == b'{"version":"test"}'
    expected = "Basic " + base64.b64encode(b"opencode:secret").decode()
    assert _Upstream.auth_headers == [expected]


def test_proxy_streams_sse_without_waiting_for_close(proxy: str) -> None:
    started = time.monotonic()
    with urllib.request.urlopen(proxy + "/api/event") as resp:
        assert resp.readline() == b"data: first\n"
        assert time.monotonic() - started < 0.5


def test_static_path_traversal_is_not_served(proxy: str) -> None:
    host, port = proxy.removeprefix("http://").rsplit(":", 1)
    with socket.create_connection((host, int(port))) as conn:
        conn.sendall(b"GET /../pyproject.toml HTTP/1.0\r\n\r\n")
        response = conn.recv(4096)
    assert response.split(b"\r\n", 1)[0].endswith(b"404 Not Found")
