"""GAP-04: in-process Python-callable → MCP tool bridge."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import httpx

from opencode import MCPToolBridge, Opencode


def _rpc(url: str, method: str, params: Any = None, request_id: int = 1) -> dict[str, Any]:
    body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "id": request_id}
    if params is not None:
        body["params"] = params
    response = httpx.post(url, json=body, timeout=5)
    assert response.status_code == 200
    return response.json()


def test_bridge_exposes_tools_over_json_rpc() -> None:
    bridge = MCPToolBridge("test")
    calls: list[dict[str, Any]] = []

    @bridge.tool("notes.search", description="Search notes")
    def search(query: str) -> str:
        calls.append({"query": query})
        return f"found:{query}"

    bridge.start()
    try:
        init = _rpc(bridge.url, "initialize", {"protocolVersion": "2025-11-25"})
        assert init["result"]["capabilities"]["tools"] == {}

        tools = _rpc(bridge.url, "tools/list")
        assert tools["result"]["tools"][0]["name"] == "notes.search"
        assert tools["result"]["tools"][0]["description"] == "Search notes"

        called = _rpc(
            bridge.url,
            "tools/call",
            {"name": "notes.search", "arguments": {"query": "hello"}},
        )
        assert called["result"]["isError"] is False
        assert called["result"]["content"][0]["text"] == "found:hello"
        assert calls == [{"query": "hello"}]

        missing = _rpc(
            bridge.url, "tools/call", {"name": "unknown"}, request_id=2
        )
        assert missing["result"]["isError"] is True
    finally:
        bridge.stop()


def test_bridge_config_is_remote_and_loopback() -> None:
    bridge = MCPToolBridge("tools")
    bridge.start()
    try:
        config = bridge.config()
        assert config["type"] == "remote"
        assert config["url"].startswith("http://127.0.0.1:")
        assert config["protocol"] == "legacy"
    finally:
        bridge.stop()


def test_opencode_registers_bridge_with_the_server() -> None:
    bridge = MCPToolBridge("tools")
    with (
        patch("opencode._opencode.create_opencode_server") as create,
        patch("opencode._opencode.OpencodeClient") as client_cls,
    ):
        create.return_value.url = "http://127.0.0.1:4096"
        create.return_value.password = "secret"
        create.return_value.username = "opencode"
        ai = Opencode(mcp_servers={"tools": bridge})
        ai.start()
        client_cls.return_value.mcp_add.assert_called_once_with(
            "tools", bridge.config()
        )
        assert bridge._server is not None
        ai.close()
    assert bridge._server is None


def test_dispatch_is_transport_independent() -> None:
    bridge = MCPToolBridge("tools", config_overrides={"protocol": "auto"})

    @bridge.tool("echo")
    def echo(text: str) -> str:
        return text

    single = bridge.dispatch(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "echo", "arguments": {"text": "hi"}},
        }
    )
    assert single["result"]["content"][0]["text"] == "hi"

    batch = bridge.dispatch([{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}])
    assert isinstance(batch, list)
    assert batch[0]["result"]["tools"][0]["name"] == "echo"

    bridge.start()
    try:
        assert bridge.config()["protocol"] == "auto"
    finally:
        bridge.stop()


def test_async_tool_handler() -> None:
    bridge = MCPToolBridge("tools")

    @bridge.tool("async_echo")
    async def async_echo(text: str) -> str:
        return f"async:{text}"

    bridge.start()
    try:
        response = bridge.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "async_echo", "arguments": {"text": "hi"}},
            }
        )
        assert response["result"]["content"][0]["text"] == "async:hi"
    finally:
        bridge.stop()
