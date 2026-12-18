"""GAP-03/05/08: session state, failover hook and async permission callbacks."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from opencode import (
    AsyncOpendcodeClient,
    AsyncSession,
    ExecutionFailure,
    OpencodeClient,
    Session,
    SessionState,
    ToolExecutor,
    classify_failure,
    parse_stream_event,
)
from opencode._session_state import update_state

SID = "ses_1"
PROMPT_ID = "msg_u"


def _event(type_: str, **data: Any) -> str:
    return "data: " + json.dumps(
        {"id": "evt", "type": type_, "data": {"sessionID": SID, **data}}
    )


def _sse(*lines: str) -> str:
    return "".join(f"{line}\n\n" for line in lines)


TURN = [
    _event("session.inbox.enqueued", inboxID=PROMPT_ID),
    _event("session.inbox.delivered", inboxID=PROMPT_ID),
    _event("session.agent.selected", agent="build"),
    _event("session.model.selected", model={"providerID": "ollama", "model": "qwen2.5:1.5b"}),
    _event("session.usage.updated", cost=0.01, tokens={"input": 12, "output": 5}),
    _event("session.text.delta", delta="Hi"),
    _event("session.execution.succeeded"),
]


def _handler(events: list[str], seen: dict[str, Any] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/event":
            return httpx.Response(
                200, text=_sse(*events), headers={"content-type": "text/event-stream"}
            )
        if path.endswith("/prompt"):
            return httpx.Response(200, json={"data": {"id": PROMPT_ID, "type": "user"}})
        if path.endswith("/context"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": PROMPT_ID, "type": "user", "text": "hi"},
                        {
                            "id": "msg_a",
                            "type": "assistant",
                            "content": [{"type": "text", "text": "Hi"}],
                        },
                    ]
                },
            )
        if path.endswith(f"/session/{SID}"):
            return httpx.Response(200, json={"data": {"id": SID, "agent": "build"}})
        return httpx.Response(200, json={"data": {}})

    return handler


def test_classify_failure_kinds() -> None:
    assert classify_failure({"code": "rate.limit"}).kind == "rate_limit"
    assert classify_failure({"code": "quota_exceeded"}).kind == "quota"
    assert classify_failure({"message": "unauthorized"}).kind == "auth"
    assert classify_failure({"code": "provider.no-route"}).kind == "unavailable"
    assert classify_failure(None).kind == "unknown"


def test_update_state_from_events() -> None:
    state = SessionState(session_id=SID)
    for line in TURN:
        update_state(state, parse_stream_event(line[6:]))
    assert state.agent == "build"
    assert state.model == "qwen2.5:1.5b"
    assert state.provider == "ollama"
    assert state.cost == 0.01
    assert state.tokens == {"input": 12, "output": 5}
    assert state.model_ref() == {"providerID": "ollama", "id": "qwen2.5:1.5b"}


def test_on_event_hook_and_status() -> None:
    client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler(TURN))),
    )
    session = Session(client, SID)
    seen: list[str] = []
    session.prompt("hi", on_event=lambda event: seen.append(event.type))
    assert "session.usage.updated" in seen
    state = session.status()
    assert state.agent == "build"
    assert state.model == "qwen2.5:1.5b"
    assert state.cost == 0.01
    assert state.session_id == SID


def test_execution_failure_recorded_in_state() -> None:
    events = TURN[:-1] + [_event("session.execution.failed", error={"code": "rate.limit"})]
    client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler(events))),
    )
    with pytest.raises(Exception):
        Session(client, SID).prompt("hi")
    # The failure is still observable via the hook-collected state
    state = SessionState(session_id=SID)
    for line in events:
        update_state(state, parse_stream_event(line[6:]))
    assert state.last_failure == ExecutionFailure(
        code="rate.limit", message="", kind="rate_limit"
    )


def test_sync_decide_rejects_async_callback() -> None:
    async def confirm(_action: str, _request: dict[str, Any]) -> bool:
        return True

    executor = ToolExecutor(confirm=confirm)
    with pytest.raises(TypeError, match="AsyncSession"):
        executor.decide({"action": "shell"})


@pytest.mark.asyncio
async def test_async_permission_callback_is_awaited() -> None:
    replies: list[dict[str, Any]] = []
    calls: list[str] = []

    events = [
        _event("session.inbox.enqueued", inboxID=PROMPT_ID),
        _event("session.inbox.delivered", inboxID=PROMPT_ID),
        _event("permission.asked", id="perm_1", action="shell", resources=["echo hi"]),
        _event("session.execution.succeeded"),
    ]
    handler = _handler(events)

    def routed(request: httpx.Request) -> httpx.Response:
        if "/permission/" in request.url.path:
            replies.append(json.loads(request.content))
            return httpx.Response(200, json={"data": {}})
        return handler(request)

    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(routed)),
    )

    async def confirm(action: str, _request: dict[str, Any]) -> str:
        calls.append(action)
        return "always"

    session = AsyncSession(client, SID)
    await session.prompt("hi", tool_executor=ToolExecutor(confirm=confirm))
    assert calls == ["shell"]
    assert replies == [{"decision": "always"}]


@pytest.mark.asyncio
async def test_async_hook_may_be_a_coroutine() -> None:
    seen: list[str] = []
    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler(TURN))),
    )

    async def hook(event: Any) -> None:
        seen.append(event.type)

    await AsyncSession(client, SID).prompt("hi", on_event=hook)
    assert "session.usage.updated" in seen
