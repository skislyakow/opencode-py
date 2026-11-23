from __future__ import annotations

import base64
import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from opencode import AsyncV2Client, V2Client
from opencode._response_models import V1SessionResponse
from opencode._v2 import (
    async_v2_stream_events,
    is_v2_client,
    v2_stream_events,
)


def _client(handler: Any, **kwargs: Any) -> V2Client:
    return V2Client(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
        password=kwargs.pop("password", "secret"),
        poll_interval=0.0,
        **kwargs,
    )


def test_v2_path_and_basic_auth() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"ok": True})

    client = _client(handler)
    client._request("GET", "/session")
    token = base64.b64encode(b"opencode:secret").decode()
    assert seen["url"] == "http://test/api/session"
    assert seen["auth"] == f"Basic {token}"


def test_v2_session_create_unwraps_envelope() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        return httpx.Response(200, json={"data": {"id": "ses_1", "agent": "build"}})

    session = _client(handler).session_create()
    assert session.id == "ses_1"
    assert session.agent == "build"
    assert json.loads(seen["body"]) == {}


def test_v2_prompt_body_is_flat() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"data": {"id": "msg_1"}})

    result = _client(handler).v2_session_prompt("ses_1", {"text": "hello"})
    assert result == {"id": "msg_1"}
    assert seen["body"] == {"text": "hello", "delivery": "steer"}
    assert seen["url"] == "http://test/api/session/ses_1/prompt"


def test_v2_session_send_waits_for_text() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.method == "POST":
            return httpx.Response(200, json={"data": {"id": "msg_u"}})
        calls += 1
        if calls < 2:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "msg_u", "type": "user", "text": "hi"},
                        {
                            "id": "msg_a",
                            "type": "assistant",
                            "content": [{"type": "text", "text": ""}],
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "msg_u", "type": "user", "text": "hi"},
                    {
                        "id": "msg_a",
                        "type": "assistant",
                        "finish": "stop",
                        "content": [{"type": "text", "text": "Hello"}],
                    },
                    {"id": "msg_idle", "type": "idle"},
                ]
            },
        )

    result = _client(handler).session_send(
        "ses_1", {"parts": [{"type": "text", "text": "hi"}]}
    )
    assert isinstance(result, V1SessionResponse)
    assert result.parts[0]["text"] == "Hello"


def test_v2_health_uses_location() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/location"
        return httpx.Response(200, json={"directory": "/work"})

    health = _client(handler).health()
    assert health.ok is True
    assert health.healthy is True


def test_is_v2_client_ignores_mocks() -> None:
    assert is_v2_client(MagicMock()) is False
    assert is_v2_client(V2Client(base_url="http://test")) is True


def test_v2_stream_events_yields_deltas() -> None:
    sse = (
        'data: {"type":"session.text.delta","data":{"sessionID":"ses_1","delta":"Hel"}}\n\n'
        'data: {"type":"session.text.delta","data":{"sessionID":"ses_other","delta":"NO"}}\n\n'
        'data: {"type":"session.text.delta","data":{"sessionID":"ses_1","delta":"lo"}}\n\n'
        'data: {"type":"session.step.ended","data":{"sessionID":"ses_1"}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                text=sse,
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(200, json={"data": {"id": "msg_1"}})

    client = _client(handler)
    assert list(v2_stream_events(client, "ses_1", "hi")) == ["Hel", "lo"]


@pytest.mark.asyncio
async def test_async_v2_session_send_and_prompt() -> None:
    seen: dict[str, Any] = {}
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        seen["url"] = str(request.url)
        if request.method == "POST":
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"data": {"id": "msg_u"}})
        calls += 1
        if calls < 2:
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "msg_a",
                        "type": "assistant",
                        "finish": "stop",
                        "content": [{"type": "text", "text": "Async"}],
                    }
                ]
            },
        )

    client = AsyncV2Client(
        base_url="http://test",
        password="secret",
        poll_interval=0.0,
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    result = await client.session_send(
        "ses_1", {"parts": [{"type": "text", "text": "hi"}]}
    )
    assert result.parts[0]["text"] == "Async"
    assert seen["body"] == {"text": "hi", "delivery": "steer"}
    await client.close()


@pytest.mark.asyncio
async def test_async_v2_stream_events() -> None:
    sse = (
        'data: {"type":"session.text.delta","data":{"sessionID":"ses_1","delta":"Hi"}}\n\n'
        'data: {"type":"session.execution.succeeded","data":{"sessionID":"ses_1"}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, text=sse, headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(200, json={"data": {"id": "msg_1"}})

    client = AsyncV2Client(
        base_url="http://test",
        password="secret",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    chunks = [chunk async for chunk in async_v2_stream_events(client, "ses_1", "hi")]
    assert chunks == ["Hi"]
    await client.close()
