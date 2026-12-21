"""P0 continuity: typed tool events, model helpers and 0.x compatibility aliases."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from opencode import (
    AsyncOpendcodeClient,
    AsyncSession,
    OpencodeClient,
    Session,
    ToolCallEvent,
    ToolResultEvent,
    iter_tool_events,
    opencode,
    parse_stream_event,
)
from opencode._opencode import _opencode_state

SID = "ses_1"


def _event(type_: str, **data: Any) -> str:
    return "data: " + json.dumps(
        {"id": "evt", "type": type_, "data": {"sessionID": SID, **data}}
    )


def _client(handler: Any) -> OpencodeClient:
    return OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_parse_stream_event_keeps_typed_properties() -> None:
    event = parse_stream_event(_event("session.usage.updated", cost=0.02, tokens={"input": 10})[6:])
    assert event.type == "session.usage.updated"
    assert event.session_id == SID
    assert event.properties["cost"] == 0.02
    assert event.properties["tokens"] == {"input": 10}


def test_iter_tool_events_normalizes_calls_and_results() -> None:
    events = [
        parse_stream_event(
            _event(
                "session.tool.called",
                id="c1",
                input={"command": "echo hi"},
                native={"name": "shell"},
            )[6:]
        ),
        parse_stream_event(
            _event(
                "session.tool.success",
                id="c1",
                content=[{"type": "text", "text": "hi"}],
            )[6:]
        ),
    ]
    normalized = list(iter_tool_events(events))
    assert normalized[0] == ToolCallEvent(
        call_id="c1", tool="shell", input={"command": "echo hi"}
    )
    assert normalized[1] == ToolResultEvent(
        call_id="c1", tool="shell", output="hi", error=None
    )


def test_use_model_switches_session_with_correct_body() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/model") and request.method == "POST":
            seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {}})

    ref = Session(_client(handler), SID).use_model("ollama/qwen2.5:1.5b")
    assert ref == {"providerID": "ollama", "id": "qwen2.5:1.5b"}
    assert seen["body"] == {"model": ref}


def test_deprecated_v2_aliases() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/model":
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen2.5:1.5b", "providerID": "ollama"}]},
            )
        if path.endswith("/model") and request.method == "POST":
            seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {}})

    client = _client(handler)
    with pytest.warns(DeprecationWarning):
        assert len(client.v2_api_model_list()) == 1
    with pytest.warns(DeprecationWarning):
        client.v2_api_session_switch_model(
            SID, {"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}
        )
    assert seen["body"] == {"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}


def _alias_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/model":
        return httpx.Response(200, json={"data": []})
    if request.url.path.endswith("/prompt"):
        return httpx.Response(200, json={"data": {"id": "msg_1"}})
    if request.url.path.endswith("/context"):
        return httpx.Response(200, json={"data": []})
    return httpx.Response(200, json={"data": {}})


def test_v2_aliases_emit_deprecation_warnings() -> None:
    client = _client(_alias_handler)
    with pytest.warns(DeprecationWarning, match="use model_list"):
        client.v2_api_model_list()
    with pytest.warns(DeprecationWarning, match="use session_switch_model"):
        client.v2_api_session_switch_model(SID, {"model": {"id": "m", "providerID": "p"}})
    with pytest.warns(DeprecationWarning, match="use session_prompt"):
        client.v2_session_prompt(SID, {"text": "hi"})
    with pytest.warns(DeprecationWarning, match="use session_context"):
        client.v2_session_context(SID)


@pytest.mark.asyncio
async def test_async_v2_aliases_emit_deprecation_warnings() -> None:
    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_alias_handler)),
    )
    with pytest.warns(DeprecationWarning, match="use model_list"):
        await client.v2_api_model_list()
    with pytest.warns(DeprecationWarning, match="use session_switch_model"):
        await client.v2_api_session_switch_model(SID, {"model": {"id": "m", "providerID": "p"}})
    with pytest.warns(DeprecationWarning, match="use session_prompt"):
        await client.v2_session_prompt(SID, {"text": "hi"})
    with pytest.warns(DeprecationWarning, match="use session_context"):
        await client.v2_session_context(SID)


def test_keep_opencode_switches_model_instead_of_warning() -> None:
    _opencode_state.clear()
    mock_ai = MagicMock()
    mock_ai.start = MagicMock()
    mock_ai.close = MagicMock()
    mock_session = MagicMock()
    mock_session.id = SID
    mock_session.prompt.return_value = {"type": "assistant", "content": [], "time": {}}
    mock_ai.create_session.return_value = mock_session

    import opencode._opencode as module

    original = module.Opencode
    module.Opencode = MagicMock(return_value=mock_ai)
    try:
        opencode("first", keep=True, model="opencode/big-pickle")
        opencode("second", keep=True, model="ollama/qwen2.5:1.5b")
    finally:
        module.Opencode = original
        _opencode_state.clear()
    mock_session.use_model.assert_called_once_with("ollama/qwen2.5:1.5b")


@pytest.mark.asyncio
async def test_async_use_model_and_deprecated_alias() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/model") and request.method == "POST":
            seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {}})

    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    ref = await AsyncSession(client, SID).use_model("ollama/qwen2.5:1.5b")
    assert ref == {"providerID": "ollama", "id": "qwen2.5:1.5b"}
    assert seen["body"] == {"model": ref}
