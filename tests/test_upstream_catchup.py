"""Catch-up methods for upstream v2 session control and usage endpoints."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from opencode import AsyncOpendcodeClient, OpencodeClient

SID = "ses_1"


def _recorder(seen: dict[str, Any]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        seen["body"] = json.loads(request.content) if request.content else None
        return httpx.Response(200, json={"data": {"id": SID}})

    return handler


def test_new_session_control_methods() -> None:
    seen: dict[str, Any] = {}
    client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_recorder(seen))),
    )

    assert client.session_form_get(SID, "frm_1")["id"] == SID
    assert (seen["method"], seen["path"]) == ("GET", f"/api/session/{SID}/form/frm_1")

    client.session_inbox_update(SID, "msg_1", "steer")
    assert (seen["method"], seen["path"], seen["body"]) == (
        "PATCH",
        f"/api/session/{SID}/inbox/msg_1",
        {"delivery": "steer"},
    )

    client.session_inbox_cancel(SID, "msg_1")
    assert (seen["method"], seen["path"]) == ("DELETE", f"/api/session/{SID}/inbox/msg_1")

    assert client.session_permission_get(SID, "per_1")["id"] == SID
    assert seen["path"] == f"/api/session/{SID}/permission/per_1"

    client.session_permission_create(SID, action="bash", resources=["*"])
    assert (seen["method"], seen["body"]) == ("POST", {"action": "bash", "resources": ["*"]})

    client.session_view(SID, idle=1.5)
    assert (seen["method"], seen["path"], seen["body"]) == (
        "POST",
        f"/api/session/{SID}/view",
        {"idle": 1.5},
    )

    client.session_environment(SID, {"FOO": "bar"})
    assert (seen["method"], seen["body"]) == ("PUT", {"variables": {"FOO": "bar"}})

    client.permission_saved_update("perm_1", action="allow")
    assert (seen["method"], seen["path"], seen["body"]) == (
        "PATCH",
        "/api/permission/saved/perm_1",
        {"action": "allow"},
    )


def test_new_experimental_methods() -> None:
    seen: dict[str, Any] = {}
    client = OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_recorder(seen))),
    )

    client.session_export(SID, sanitize=True)
    assert (seen["method"], seen["path"], seen["query"]) == (
        "GET",
        f"/api/experimental/session/{SID}/export",
        {"sanitize": "true"},
    )

    client.session_import(
        {"info": {"id": SID}, "messages": []}, session_id="ses_copy", directory="/work"
    )
    assert (seen["method"], seen["path"]) == ("POST", "/api/experimental/session/import")
    assert seen["body"]["info"]["id"] == "ses_copy"
    assert seen["body"]["location"] == {"directory": "/work"}

    client.session_context_usage(SID, topItems=5)
    assert seen["path"] == f"/api/experimental/session/{SID}/context/usage"
    assert seen["query"] == {"topItems": "5"}

    client.session_stats()
    assert seen["path"] == "/api/experimental/session/stats"

    client.usage_limits()
    assert seen["path"] == "/api/experimental/usage/limits"


@pytest.mark.asyncio
async def test_generated_async_variants() -> None:
    seen: dict[str, Any] = {}
    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_recorder(seen))),
    )

    assert (await client.session_export(SID))["id"] == SID
    assert seen["path"] == f"/api/experimental/session/{SID}/export"

    await client.session_inbox_update(SID, "msg_1", "queue")
    assert seen["body"] == {"delivery": "queue"}

    await client.usage_limits()
    assert seen["path"] == "/api/experimental/usage/limits"
