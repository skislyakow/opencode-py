"""GAP-06: offline mode never downloads a binary and disables updates."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from opencode import BinaryNotFoundError, Opencode, opencode
from opencode._binary import ensure_opencode
from opencode._opencode import _opencode_state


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
