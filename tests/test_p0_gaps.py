"""P0 gaps: typed SSE events (GAP-01), v2 model control (GAP-02), 0.9.0 (GAP-07)."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from opencode import (
    AsyncV2Client,
    Opencode,
    OpencodeResponse,
    Session,
    StreamEvent,
    ToolCallEvent,
    ToolResultEvent,
    V2Client,
    iter_tool_events,
    opencode,
    parse_typed_event,
)
from opencode._opencode import _opencode_state

SSE = (
    'data: {"type":"session.text.delta","data":'
    '{"sessionID":"ses_1","delta":"Hello"}}\n\n'
    'data: {"type":"session.tool.called","data":'
    '{"sessionID":"ses_1","callID":"c1","tool":"glob",'
    '"input":{"pattern":"*.py"}}}\n\n'
    'data: {"type":"session.tool.success","data":'
    '{"sessionID":"ses_1","callID":"c1","structured":null,'
    '"content":[{"type":"text","text":"a.py"}]}}\n\n'
    'data: {"type":"session.execution.succeeded","data":'
    '{"sessionID":"ses_1"}}\n\n'
)


def _client(handler: Any) -> V2Client:
    return V2Client(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
        password="secret",
    )


def test_v2_event_is_parsed_into_typed_pydantic_model() -> None:
    event = parse_typed_event(
        '{"type":"session.usage.updated","data":'
        '{"sessionID":"ses_1","cost":0.02,"tokens":{"input":10},"extra":1}}'
    )
    assert isinstance(event, StreamEvent)
    assert event.properties["sessionID"] == "ses_1"
    assert event.properties["cost"] == 0.02
    assert event.properties["tokens"] == {"input": 10}
    assert event.raw["data"]["extra"] == 1
    assert event.canonical_type == "session.usage.updated"


def test_v2_text_event_canonical_name() -> None:
    event = parse_typed_event(
        '{"type":"session.text.delta","data":'
        '{"sessionID":"ses_1","delta":"hi"}}'
    )
    assert event.canonical_type == "session.next.text.delta"


def test_prompt_collect_returns_typed_events_from_sse() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/event"):
            return httpx.Response(
                200, text=SSE, headers={"content-type": "text/event-stream"}
            )
        if path.endswith("/prompt"):
            return httpx.Response(200, json={"data": {"ok": True}})
        if path.endswith("/context"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "msg_1",
                            "type": "assistant",
                            "content": [{"type": "text", "text": "Hello"}],
                            "model": {"id": "qwen", "providerID": "ollama"},
                            "time": {},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"data": {}})

    result = Session(_client(handler), "ses_1").prompt("hi", collect=True)
    assert isinstance(result, OpencodeResponse)
    assert result.text == "Hello"
    assert [e.type for e in result.events] == [
        "session.text.delta",
        "session.tool.called",
        "session.tool.success",
        "session.execution.succeeded",
    ]
    assert all(isinstance(e, StreamEvent) for e in result.events)
    assert result.events[0].properties["delta"] == "Hello"


def test_iter_tool_events_normalizes_calls_and_results() -> None:
    events = [parse_typed_event(line[6:]) for line in SSE.splitlines() if line]
    normalized = list(iter_tool_events(events))
    assert normalized[0] == ToolCallEvent(
        call_id="c1", tool="glob", input={"pattern": "*.py"}
    )
    assert normalized[1] == ToolResultEvent(
        call_id="c1", tool="glob", output="a.py", error=None
    )


def test_ask_stream_collect_yields_typed_events_on_v2() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/session") and request.method == "POST":
            return httpx.Response(200, json={"data": {"id": "ses_1"}})
        if path.endswith("/event"):
            return httpx.Response(
                200, text=SSE, headers={"content-type": "text/event-stream"}
            )
        if path.endswith("/prompt"):
            return httpx.Response(200, json={"data": {"ok": True}})
        return httpx.Response(200, json={"data": {}})

    ai = Opencode()
    ai._client = _client(handler)
    stream = ai.ask_stream("hi", collect=True)
    assert "".join(stream) == "Hello"
    assert stream.events
    assert all(isinstance(e, StreamEvent) for e in stream.events)


def test_use_model_switches_v2_session_with_correct_body() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/model"):
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json={"data": [{"id": "qwen2.5:1.5b", "providerID": "ollama"}]},
                )
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"data": {"ok": True}})
        return httpx.Response(200, json={"data": []})

    session = Session(_client(handler), "ses_1")
    session.use_model("ollama/qwen2.5:1.5b")
    assert bodies == [{"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}]


def test_prompt_with_model_switches_before_sending_on_v2() -> None:
    switched: list[dict[str, Any]] = []
    prompted = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal prompted
        path = request.url.path
        if path.endswith("/model") and request.method == "GET":
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen2.5:1.5b", "providerID": "ollama"}]},
            )
        if path.endswith("/model"):
            switched.append(json.loads(request.content))
            return httpx.Response(200, json={"data": {"ok": True}})
        if path.endswith("/prompt"):
            prompted = True
            return httpx.Response(200, json={"data": {"ok": True}})
        if path.endswith("/message"):
            messages: list[dict[str, Any]] = []
            if prompted:
                messages.append(
                    {
                        "id": "msg_1",
                        "type": "assistant",
                        "content": [{"type": "text", "text": "Hi"}],
                        "finish": "stop",
                    }
                )
            return httpx.Response(200, json={"data": messages})
        return httpx.Response(200, json={"data": {}})

    result = Session(_client(handler), "ses_1").prompt(
        "hi", model={"providerID": "ollama", "modelID": "qwen2.5:1.5b"}
    )
    assert result["content"][0]["text"] == "Hi"
    assert switched == [{"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}]


def test_v2_session_update_shim_routes_model() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {"ok": True}})

    _client(handler).session_update("ses_1", model="ollama/qwen2.5:1.5b")
    assert seen["path"] == "/api/session/ses_1/model"
    assert seen["body"] == {"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}


def test_keep_opencode_switches_model_instead_of_warning() -> None:
    _opencode_state.clear()
    mock_ai = MagicMock()
    mock_ai.start = MagicMock()
    mock_ai.close = MagicMock()
    mock_session = MagicMock()
    mock_session.id = "ses_1"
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
    assert mock_session.use_model.call_count == 1
    mock_session.use_model.assert_called_once_with("ollama/qwen2.5:1.5b")


@pytest.mark.asyncio
async def test_async_use_model_and_stream_events() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/model") and request.method == "GET":
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen2.5:1.5b", "providerID": "ollama"}]},
            )
        if path.endswith("/model"):
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"data": {"ok": True}})
        if path.endswith("/event"):
            return httpx.Response(
                200, text=SSE, headers={"content-type": "text/event-stream"}
            )
        if path.endswith("/prompt"):
            return httpx.Response(200, json={"data": {"ok": True}})
        if path.endswith("/context"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "msg_1",
                            "type": "assistant",
                            "content": [{"type": "text", "text": "Hello"}],
                            "model": {"id": "qwen", "providerID": "ollama"},
                            "time": {},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"data": {}})

    client = AsyncV2Client(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        password="secret",
    )
    from opencode import AsyncSession

    session = AsyncSession(client, "ses_1")
    await session.use_model("ollama/qwen2.5:1.5b")
    assert bodies == [{"model": {"id": "qwen2.5:1.5b", "providerID": "ollama"}}]

    events: list[StreamEvent] = []
    message = await session._prompt_v2("hi", events=events)
    assert message is not None
    assert all(isinstance(e, StreamEvent) for e in events)
    assert events[0].properties["delta"] == "Hello"
