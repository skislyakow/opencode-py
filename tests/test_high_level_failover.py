"""High-level session helpers and proactive failover on usage limits."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from opencode import (
    AsyncOpendcode,
    AsyncOpendcodeClient,
    Opencode,
    OpencodeClient,
)
from opencode._session_state import SessionUsage, limits_exhausted

SID = "ses_1"


def _limits(percent: float, limited: bool = False) -> dict[str, Any]:
    meter = {"percent": percent, "limited": limited, "resetsAt": 0}
    return {
        "workspace": {"id": "w", "usageURL": ""},
        "go": {"rolling": meter, "weekly": meter, "monthly": meter},
        "budgets": [],
    }


def _handler(seen: list[tuple[str, str, Any]], *, percent: float = 10.0) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.url.path == "/api/experimental/usage/limits":
            return httpx.Response(200, json={"data": _limits(percent)})
        if request.url.path == "/api/experimental/session/import":
            return httpx.Response(200, json={"data": {"id": "ses_2"}})
        if request.method == "POST" and request.url.path.endswith("/prompt"):
            return httpx.Response(200, json={"data": {"id": "msg_1"}})
        if request.url.path == f"/api/session/{SID}/inbox":
            return httpx.Response(200, json={"data": [{"id": "msg_1"}]})
        if request.url.path.endswith("/context/usage"):
            return httpx.Response(200, json={"data": {"estimatedTotal": 10}})
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": SID,
                    "agent": "build",
                    "model": {"providerID": "opencode", "id": "big-pickle"},
                }
            },
        )

    return handler


def test_limits_exhausted_helper() -> None:
    assert limits_exhausted(None) is False
    assert limits_exhausted(_limits(50)) is False
    assert limits_exhausted(_limits(95)) is True
    assert limits_exhausted(_limits(10, limited=True)) is True
    assert limits_exhausted(_limits(95), threshold=99.0) is False


def _sync_ai(seen: list[tuple[str, str, Any]], *, percent: float = 10.0) -> Opencode:
    ai = Opencode()
    ai._client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_handler(seen, percent=percent))),
    )
    return ai


def test_session_export_inbox_and_usage() -> None:
    seen: list[tuple[str, str, Any]] = []
    ai = _sync_ai(seen)
    s = ai.resume(SID)
    assert s.export()["id"] == SID
    assert s.inbox_items() == [{"id": "msg_1"}]
    s.steer_inbox("msg_1")
    s.cancel_inbox("msg_1")
    usage = s.usage()
    assert isinstance(usage, SessionUsage)
    assert usage.context == {"estimatedTotal": 10}
    assert usage.limits is not None
    assert usage.state.agent == "build"
    assert ("PATCH", f"/api/session/{SID}/inbox/msg_1", {"delivery": "steer"}) in seen
    assert ("DELETE", f"/api/session/{SID}/inbox/msg_1", None) in seen


def test_proactive_failover_and_delivery() -> None:
    seen: list[tuple[str, str, Any]] = []
    s = _sync_ai(seen, percent=95.0).resume(SID)
    s.prompt("hi", wait=False, delivery="steer", failover_model="ollama/qwen")
    assert (
        "POST",
        f"/api/session/{SID}/model",
        {"model": {"providerID": "ollama", "id": "qwen"}},
    ) in seen
    assert ("POST", f"/api/session/{SID}/prompt", {"text": "hi", "delivery": "steer"}) in seen

    seen.clear()
    s = _sync_ai(seen, percent=10.0).resume(SID)
    s.prompt("hi", wait=False, failover_model="ollama/qwen")
    assert not any(path.endswith("/model") for _, path, _ in seen)


def test_import_session_sync() -> None:
    seen: list[tuple[str, str, Any]] = []
    ai = _sync_ai(seen)
    s = ai.import_session({"info": {"id": SID}, "messages": []}, session_id="ses_2")
    assert s.id == "ses_2"
    assert seen[-1][:2] == ("POST", "/api/experimental/session/import")
    assert seen[-1][2]["info"]["id"] == "ses_2"


@pytest.mark.asyncio
async def test_async_high_level_helpers_and_failover() -> None:
    seen: list[tuple[str, str, Any]] = []
    ai = AsyncOpendcode()
    ai._client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler(seen, percent=95.0))),
    )
    s = await ai.resume(SID)
    usage = await s.usage()
    assert isinstance(usage, SessionUsage)
    assert (await s.export())["id"] == SID
    await s.steer_inbox("msg_1")
    await s.cancel_inbox("msg_1")

    await s.prompt("hi", wait=False, failover_model="ollama/qwen")
    assert (
        "POST",
        f"/api/session/{SID}/model",
        {"model": {"providerID": "ollama", "id": "qwen"}},
    ) in seen

    imported = await ai.import_session({"info": {"id": SID}, "messages": []}, session_id="ses_2")
    assert imported.id == "ses_2"
