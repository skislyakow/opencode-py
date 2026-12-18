"""High-level convenience APIs expose the session hooks and MCP bridges."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from opencode import MCPToolBridge, ToolExecutor, async_opencode, opencode
from opencode._async_opencode import _async_opencode_state
from opencode._opencode import Opencode, _opencode_state


def test_opencode_ask_forwards_hooks() -> None:
    ai = Opencode()
    session = MagicMock()
    session.prompt.return_value = {"type": "assistant", "content": [], "time": {}}
    ai.create_session = MagicMock(return_value=session)
    hook = MagicMock()
    executor = ToolExecutor()

    ai.ask("hi", on_event=hook, tool_executor=executor)

    kwargs = session.ask.call_args.kwargs
    assert kwargs["on_event"] is hook
    assert kwargs["tool_executor"] is executor


def test_opencode_convenience_forwards_mcp_and_hooks() -> None:
    _opencode_state.clear()
    bridge = MCPToolBridge("tools")
    session = MagicMock()
    session.id = "ses_1"
    session.prompt.return_value = {"type": "assistant", "content": [], "time": {}}
    session.ask.return_value = {"type": "assistant", "content": [], "time": {}}
    hook = MagicMock()
    executor = ToolExecutor()

    with patch("opencode._opencode.Opencode") as cls:
        ai = cls.return_value
        ai.create_session.return_value = session
        opencode(
            "hi",
            on_event=hook,
            tool_executor=executor,
            mcp_servers={"tools": bridge},
        )

    assert cls.call_args.kwargs["mcp_servers"] == {"tools": bridge}
    assert session.ask.call_args.kwargs["on_event"] is hook
    assert session.ask.call_args.kwargs["tool_executor"] is executor
    _opencode_state.clear()


@pytest.mark.asyncio
async def test_async_opencode_forwards_hooks_and_bridge() -> None:
    _async_opencode_state.clear()
    bridge = MCPToolBridge("tools")
    session = AsyncMock()
    session.id = "ses_1"
    session.prompt.return_value = {"type": "assistant", "content": [], "time": {}}
    session.ask.return_value = {"type": "assistant", "content": [], "time": {}}
    hook = MagicMock()
    executor = ToolExecutor()

    with patch("opencode._async_opencode.AsyncOpendcode") as cls:
        ai = cls.return_value
        ai.create_session = AsyncMock(return_value=session)
        ai.register_mcp_servers = AsyncMock()
        ai.close = AsyncMock()
        await async_opencode(
            "hi",
            on_event=hook,
            tool_executor=executor,
            mcp_servers={"tools": bridge},
        )

    assert cls.call_args.kwargs["mcp_servers"] == {"tools": bridge}
    ai.register_mcp_servers.assert_awaited_once()
    assert session.ask.call_args.kwargs["on_event"] is hook
    assert session.ask.call_args.kwargs["tool_executor"] is executor
    _async_opencode_state.clear()
