"""Resuming an existing session by id, sync and async."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from opencode import AsyncOpendcode, AsyncOpendcodeClient, Opencode, OpencodeClient, OpencodeError

SID = "ses_1"
INFO = {
    "id": SID,
    "agent": "build",
    "model": {"providerID": "opencode", "id": "big-pickle"},
}


def _handler(seen: dict[str, Any], *, found: bool = True) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if not found:
            return httpx.Response(404, json={"message": "Session not found"})
        if request.method == "GET" and request.url.path == f"/api/session/{SID}":
            return httpx.Response(200, json={"data": INFO})
        if request.method == "POST" and request.url.path.endswith("/model"):
            seen["model"] = json.loads(request.content)
            return httpx.Response(200, json={"data": {}})
        return httpx.Response(200, json={"data": {}})

    return handler


def test_resume_seeds_state_from_server() -> None:
    ai = Opencode()
    ai._client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler({}))),
    )
    session = ai.resume(SID)
    assert session.id == SID
    assert session._state.agent == "build"
    assert session._state.provider == "opencode"
    assert session._state.model == "big-pickle"


def test_resume_reports_missing_session() -> None:
    ai = Opencode()
    ai._client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler({}, found=False))),
    )
    with pytest.raises(OpencodeError, match="not found"):
        ai.resume(SID)


def test_resume_can_switch_model() -> None:
    seen: dict[str, Any] = {}
    ai = Opencode()
    ai._client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler(seen))),
    )
    ai.resume(SID, model="ollama/qwen")
    assert seen["model"] == {"model": {"providerID": "ollama", "id": "qwen"}}


@pytest.mark.asyncio
async def test_async_resume_seeds_state_and_reports_missing() -> None:
    ai = AsyncOpendcode()
    ai._client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler({}))),
    )
    session = await ai.resume(SID)
    assert session.id == SID
    assert session._state.model == "big-pickle"

    ai._client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler({}, found=False))),
    )
    with pytest.raises(OpencodeError, match="not found"):
        await ai.resume(SID)
