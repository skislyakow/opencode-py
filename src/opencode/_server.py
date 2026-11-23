from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
from typing import Any

from opencode._binary import ensure_opencode
from opencode._errors import ServerStartupTimeoutError
from opencode._process import stop


class OpencodeServer:
    def __init__(
        self,
        proc: subprocess.Popen[bytes],
        url: str,
        binary: str,
        password: str | None = None,
        is_v2: bool = False,
    ):
        self._proc = proc
        self.url = url
        self.binary = binary
        self.password = password
        self.is_v2 = is_v2

    def close(self) -> None:
        stop(self._proc)

    @property
    def pid(self) -> int | None:
        return self._proc.pid

    @property
    def running(self) -> bool:
        return self._proc.poll() is None


def _find_free_port(hostname: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((hostname, 0))
        return int(s.getsockname()[1])


def create_opencode_server(
    *,
    hostname: str = "127.0.0.1",
    port: int | None = None,
    timeout: float = 30.0,
    config: dict[str, Any] | None = None,
    opencode_binary: str | None = None,
) -> OpencodeServer:
    binary = opencode_binary or ensure_opencode()
    port = port if port is not None else _find_free_port(hostname)

    args = [binary, "serve", f"--hostname={hostname}", f"--port={port}"]
    env = os.environ.copy()
    if config:
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)

    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )

    stdout_lines: list[str] = []

    def _collect_stdout() -> None:
        if proc.stdout:
            for raw in proc.stdout:
                stdout_lines.append(raw.decode("utf-8", errors="replace").strip())

    threading.Thread(target=_collect_stdout, daemon=True).start()

    env_password = os.environ.get("OPENCODE_SERVER_PASSWORD") or None
    password = env_password
    saw_password_line = False
    start_time = time.monotonic()
    output = ""
    url: str | None = None
    index = 0

    def _consume_line(decoded: str) -> None:
        nonlocal url, password, saw_password_line, output
        output_line = decoded + "\n"
        output += output_line
        m = re.search(r"on\s+(https?://[^\s]+)", decoded)
        if m:
            url = m.group(1)
        pw = re.search(r"server password (\S+)", decoded)
        if pw:
            password = pw.group(1)
            saw_password_line = True

    while time.monotonic() - start_time < timeout:
        while index < len(stdout_lines):
            decoded = stdout_lines[index]
            index += 1
            _consume_line(decoded)
        if url:
            break
        if proc.poll() is not None:
            stderr_output = ""
            if proc.stderr:
                stderr_output = proc.stderr.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"opencode exited with code {proc.returncode}"
                f"\nstdout: {output}"
                f"\nstderr: {stderr_output}"
            )
        time.sleep(0.05)

    if not url:
        stop(proc)
        stderr_output = ""
        if proc.stderr:
            try:
                stderr_output = proc.stderr.read().decode("utf-8", errors="replace")
            except Exception:
                pass
        raise ServerStartupTimeoutError(
            f"Timeout waiting for opencode server after {timeout}s"
            f"\nstdout: {output}"
            f"\nstderr: {stderr_output}",
        )

    # v2 prints a generated password right after the listening line.
    if not password:
        deadline = time.monotonic() + 0.75
        while time.monotonic() < deadline and index < len(stdout_lines):
            decoded = stdout_lines[index]
            index += 1
            _consume_line(decoded)
            if password:
                break

    is_v2 = saw_password_line
    if not is_v2 and password:
        # A password supplied via env is also used by v1; probe to disambiguate.
        import httpx

        try:
            probe = httpx.get(
                f"{url}/api/location",
                auth=("opencode", password),
                timeout=2.0,
            )
            is_v2 = probe.status_code == 200 and "json" in probe.headers.get(
                "content-type", ""
            )
        except Exception:
            is_v2 = False

    return OpencodeServer(proc, url, binary, password=password, is_v2=is_v2)
