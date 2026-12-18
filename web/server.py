from __future__ import annotations

import base64
import http.server
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from opencode._server import OpencodeServer, create_opencode_server

HERE = Path(__file__).parent.resolve()


class ProxyHandler(http.server.SimpleHTTPRequestHandler):
    opencode_port: int = 4096
    opencode_username: str = "opencode"
    opencode_password: str = ""

    def do_GET(self) -> None:
        if self._serve_static():
            return
        self._proxy("GET")

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._proxy("POST", body)

    def do_DELETE(self) -> None:
        self._proxy("DELETE")

    def do_PATCH(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._proxy("PATCH", body)

    def _serve_static(self) -> bool:
        path = self.path.split("?")[0]
        if path == "/":
            path = "/index.html"
        file_path = (HERE / path.lstrip("/")).resolve()
        if file_path.is_relative_to(HERE) and file_path.is_file():
            self._serve_file(file_path)
            return True
        return False

    def _serve_file(self, file_path: Path) -> None:
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".json": "application/json",
            ".png": "image/png",
            ".svg": "image/svg+xml",
        }
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header(
            "Content-Type", content_types.get(file_path.suffix, "application/octet-stream")
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _auth_header(self) -> str:
        token = base64.b64encode(
            f"{self.opencode_username}:{self.opencode_password}".encode()
        ).decode()
        return f"Basic {token}"

    def _proxy(self, method: str, body: bytes | None = None) -> None:
        target = f"http://127.0.0.1:{self.opencode_port}{self.path}"
        req = urllib.request.Request(target, data=body, method=method)
        req.add_header("Authorization", self._auth_header())
        for key in ("Content-Type", "Content-Length"):
            if key in self.headers:
                req.add_header(key, self.headers[key])
        try:
            resp = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            self._send(e.code, e.headers.get("Content-Type", "application/json"), e.read())
            return
        except urllib.error.URLError as e:
            self._send(
                502, "application/json", f'{{"error": "opencode unreachable: {e.reason}"}}'.encode()
            )
            return

        content_type = resp.headers.get("Content-Type", "application/json")
        if "text/event-stream" in content_type:
            # Stream SSE line by line: heartbeats and deltas must reach the browser
            # immediately, and urllib.read() would block until the stream closes.
            self.send_response(resp.status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                for line in resp:
                    self.wfile.write(line)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                resp.close()
            return

        self._send(resp.status, content_type, resp.read())
        resp.close()

    def _send(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    # Suppress default logging
    def log_message(self, format: str, *args: Any) -> None:
        pass


def main() -> None:
    opencode_port = 4096
    web_port = 3000

    args = sys.argv[1:]
    if args:
        web_port = int(args[0])
    if len(args) > 1:
        opencode_port = int(args[1])

    print(f"Starting opencode server on port {opencode_port}...")
    server_info: OpencodeServer = create_opencode_server(port=opencode_port)

    ProxyHandler.opencode_port = opencode_port
    ProxyHandler.opencode_username = server_info.username
    ProxyHandler.opencode_password = server_info.password
    # SSE occupies a worker for the whole stream; prompts must be served in parallel.
    server = http.server.ThreadingHTTPServer(("127.0.0.1", web_port), ProxyHandler)
    server.daemon_threads = True

    print(f"Web UI: http://127.0.0.1:{web_port}")
    print("Press Ctrl+C to stop")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server_info.close()


if __name__ == "__main__":
    main()
