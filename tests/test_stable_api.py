"""Full coverage of stable (non-experimental) v2 endpoints."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from opencode import AsyncOpendcodeClient, OpencodeClient


def _recorder(seen: dict[str, Any]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        seen["body"] = json.loads(request.content) if request.content else None
        return httpx.Response(200, json={"data": {"id": "1"}})

    return handler


def _client(seen: dict[str, Any]) -> OpencodeClient:
    return OpencodeClient(
        base_url="http://test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(_recorder(seen))),
    )


def _expect(seen: dict[str, Any], method: str, path: str) -> None:
    assert (seen["method"], seen["path"]) == (method, path)


def test_stable_endpoints_sync() -> None:
    seen: dict[str, Any] = {}
    c = _client(seen)

    c.session_form_create("ses_1", {"title": "t", "fields": []})
    _expect(seen, "POST", "/api/session/ses_1/form")

    c.mcp_resource_catalog()
    _expect(seen, "GET", "/api/mcp/resource")

    c.integration_command_connect("int_1", method_id="m1")
    _expect(seen, "POST", "/api/integration/int_1/connect/command")
    assert seen["body"] == {"methodID": "m1"}
    c.integration_command_status("int_1", "a1")
    _expect(seen, "GET", "/api/integration/int_1/connect/command/a1")
    c.integration_command_cancel("int_1", "a1")
    _expect(seen, "DELETE", "/api/integration/int_1/connect/command/a1")

    c.integration_connect_external("int_1", method_id="m1")
    _expect(seen, "POST", "/api/integration/int_1/connect/external")
    c.integration_oauth_connect("int_1", method_id="m1")
    _expect(seen, "POST", "/api/integration/int_1/connect/oauth")
    c.integration_oauth_status("int_1", "a1")
    _expect(seen, "GET", "/api/integration/int_1/connect/oauth/a1")
    c.integration_oauth_cancel("int_1", "a1")
    _expect(seen, "DELETE", "/api/integration/int_1/connect/oauth/a1")
    c.integration_oauth_complete("int_1", "a1", code="xyz")
    _expect(seen, "POST", "/api/integration/int_1/connect/oauth/a1/complete")
    assert seen["body"] == {"code": "xyz"}

    c.pty_connect("pty_1")
    _expect(seen, "GET", "/api/pty/pty_1/connect")
    c.pty_connect_token("pty_1")
    _expect(seen, "POST", "/api/pty/pty_1/connect-token")

    c.plugin_list()
    _expect(seen, "GET", "/api/plugin")
    c.plugin_gui("plug_1")
    _expect(seen, "GET", "/api/plugin/gui")
    assert seen["query"]["id"] == "plug_1"
    c.plugin_check(target="minor")
    _expect(seen, "POST", "/api/plugin/check")
    assert seen["body"] == {"target": "minor"}
    c.plugin_update(["plug_1"])
    _expect(seen, "POST", "/api/plugin/update")
    assert seen["body"] == {"targets": ["plug_1"]}

    c.reference_list()
    _expect(seen, "GET", "/api/reference")
    c.websearch_providers()
    _expect(seen, "GET", "/api/websearch/provider")
    c.websearch("hello", provider_id="p1")
    _expect(seen, "POST", "/api/websearch")
    assert seen["body"] == {"query": "hello", "providerID": "p1"}

    c.server_pair()
    _expect(seen, "POST", "/api/pair")
    c.server_connect("code1")
    _expect(seen, "GET", "/auth/connect/code1")
    c.rpc_call("rpc_1", "ping", input={"k": 1})
    _expect(seen, "POST", "/api/rpc/rpc_1/ping")
    assert seen["body"] == {"input": {"k": 1}}

    c.debug_location_list()
    _expect(seen, "GET", "/api/debug/location")
    c.debug_location_evict()
    _expect(seen, "DELETE", "/api/debug/location")
    c.debug_heap_dump()
    _expect(seen, "POST", "/api/debug/heap-dump")


@pytest.mark.asyncio
async def test_stable_endpoints_async_generated() -> None:
    seen: dict[str, Any] = {}
    client = AsyncOpendcodeClient(
        base_url="http://test",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(_recorder(seen))),
    )

    await client.websearch("hello")
    _expect(seen, "POST", "/api/websearch")
    await client.plugin_list()
    _expect(seen, "GET", "/api/plugin")
    await client.integration_oauth_complete("int_1", "a1", code="xyz")
    _expect(seen, "POST", "/api/integration/int_1/connect/oauth/a1/complete")
    await client.server_connect("code1")
    _expect(seen, "GET", "/auth/connect/code1")
