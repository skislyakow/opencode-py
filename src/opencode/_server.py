from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from opencode._binary import ensure_opencode
from opencode._errors import ServerStartupTimeoutError
from opencode._process import stop

SERVER_USERNAME = "opencode"


class OpencodeServer:
    def __init__(self, proc: subprocess.Popen[bytes], url: str, binary: str, password: str):
        self._proc = proc
        self.url = url
        self.binary = binary
        self.username = SERVER_USERNAME
        self.password = password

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
    password: str | None = None,
    offline: bool = False,
    models_path: str | Path | None = None,
    models_url: str | None = None,
    disable_models_fetch: bool | None = None,
) -> OpencodeServer:
    """Start ``opencode serve`` and wait until it is listening.

    The v2 server requires HTTP Basic auth (user ``opencode``) on ``/api/*``.
    A random password is generated unless ``password`` is given; it is passed
    to the server via ``OPENCODE_SERVER_PASSWORD`` and exposed as
    :attr:`OpencodeServer.password`. With ``offline=True`` no binary is
    downloaded, ``config["update"]`` is forced to ``"disable"`` and the model
    catalog is not fetched (``OPENCODE_DISABLE_MODELS_FETCH=1``).

    For air-gapped use, pass ``models_path`` pointing at a pre-seeded
    models.dev JSON file (``OPENCODE_MODELS_PATH``), ``models_url`` for an
    internal mirror (``OPENCODE_MODELS_URL``), or set
    ``disable_models_fetch=False`` to re-enable fetching explicitly.
    """
    binary = opencode_binary or ensure_opencode(allow_download=not offline)
    port = port if port is not None else _find_free_port(hostname)
    password = password or secrets.token_urlsafe(32)

    args = [binary, "serve", f"--hostname={hostname}", f"--port={port}"]
    env = os.environ.copy()
    env.pop("OPENCODE_PASSWORD", None)
    env["OPENCODE_SERVER_PASSWORD"] = password
    if offline:
        config = {**(config or {}), "update": "disable"}
        env["OPENCODE_DISABLE_MODELS_FETCH"] = "1"
    if disable_models_fetch is not None:
        env["OPENCODE_DISABLE_MODELS_FETCH"] = "1" if disable_models_fetch else "0"
    if models_path is not None:
        env["OPENCODE_MODELS_PATH"] = str(models_path)
    if models_url is not None:
        env["OPENCODE_MODELS_URL"] = models_url
    if config:
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)

    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )

    start_time = time.monotonic()
    output = ""
    url: str | None = None

    while time.monotonic() - start_time < timeout:
        line = proc.stdout.readline() if proc.stdout else b""
        if not line:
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
            continue

        decoded = line.decode("utf-8", errors="replace").strip()
        output += decoded + "\n"

        m = re.search(r"on\s+(https?://[^\s]+)", decoded)
        if m:
            url = m.group(1)
            break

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

    return OpencodeServer(proc, url, binary, password)
