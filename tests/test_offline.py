"""GAP-06: offline mode never downloads a binary and disables updates."""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

import pytest

from opencode import AsyncOpendcode, BinaryNotFoundError, Opencode, opencode
from opencode._async_opencode import _async_opencode_state
from opencode._binary import ensure_opencode
from opencode._opencode import _opencode_state
from opencode._server import create_opencode_server


def _capture_env(captured: dict[str, str]):
    def popen(args: list[str], **kwargs: object) -> MagicMock:
        captured.update(kwargs["env"])
        proc = MagicMock()
        proc.stdout.readline.side_effect = [b"opencode on http://127.0.0.1:4096\n"]
        proc.poll.return_value = None
        return proc

    return popen


def _server_env(**kwargs: object) -> dict[str, str]:
    captured: dict[str, str] = {}
    with (
        patch.dict(os.environ, {}, clear=True),
        patch("opencode._server.ensure_opencode", return_value="/fake/opencode"),
        patch("opencode._server.subprocess.Popen", side_effect=_capture_env(captured)),
    ):
        create_opencode_server(**kwargs)
    return captured


def test_ensure_opencode_offline_never_downloads() -> None:
    with (
        patch("opencode._binary.find_in_path", return_value=None),
        patch("opencode._binary.find_local", return_value=None),
        patch("opencode._binary.download_opencode") as download,
    ):
        with pytest.raises(BinaryNotFoundError, match="offline"):
            ensure_opencode(allow_download=False)
        download.assert_not_called()


def test_opencode_passes_offline_to_server() -> None:
    with patch("opencode._opencode.create_opencode_server") as create:
        create.return_value.url = "http://127.0.0.1:4096"
        create.return_value.password = "secret"
        create.return_value.username = "opencode"
        ai = Opencode(offline=True)
        ai.start()
    assert create.call_args.kwargs["offline"] is True


def test_opencode_convenience_passes_offline() -> None:
    _opencode_state.clear()
    with (
        patch("opencode._opencode.create_opencode_server") as create,
        patch("opencode._opencode.Opencode") as cls,
    ):
        cls.return_value = MagicMock()
        cls.return_value.create_session.return_value = MagicMock()
        cls.return_value.create_session.return_value.prompt.return_value = None
        opencode("hi", offline=True)
    assert cls.call_args.kwargs["offline"] is True
    assert create.called is False
    _opencode_state.clear()


def test_offline_disables_model_catalog_fetch() -> None:
    env = _server_env(offline=True)
    assert env["OPENCODE_DISABLE_MODELS_FETCH"] == "1"
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["update"] == "disable"


def test_model_catalog_env_overrides() -> None:
    env = _server_env(
        offline=True,
        models_path="/cache/models.json",
        models_url="http://mirror/models.json",
        disable_models_fetch=False,
    )
    assert env["OPENCODE_MODELS_PATH"] == "/cache/models.json"
    assert env["OPENCODE_MODELS_URL"] == "http://mirror/models.json"
    assert env["OPENCODE_DISABLE_MODELS_FETCH"] == "0"


def test_high_level_apis_pass_catalog_options() -> None:
    options = {"models_path": "/cache/models.json", "disable_models_fetch": True}
    with patch("opencode._opencode.create_opencode_server") as create:
        create.return_value.url = "http://127.0.0.1:4096"
        create.return_value.password = "secret"
        create.return_value.username = "opencode"
        Opencode(**options).start()
    for key, value in options.items():
        assert create.call_args.kwargs[key] == value

    _async_opencode_state.clear()
    with patch("opencode._async_opencode.create_opencode_server") as create:
        create.return_value.url = "http://127.0.0.1:4096"
        create.return_value.password = "secret"
        create.return_value.username = "opencode"
        AsyncOpendcode(**options).start()
    assert create.call_args.kwargs["models_path"] == "/cache/models.json"
    assert create.call_args.kwargs["disable_models_fetch"] is True
