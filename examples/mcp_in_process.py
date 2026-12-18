"""Universal in-process MCP tools: use dispatch() with any HTTP stack.

Run: python examples/mcp_in_process.py
"""

from __future__ import annotations

import asyncio

from opencode import MCPToolBridge

bridge = MCPToolBridge(
    "python-tools",
    config_overrides={"protocol": "auto", "codemode": False},
)


@bridge.tool("echo", description="Echo the given text")
def echo(text: str) -> str:
    return text


@bridge.tool("async_echo", description="Async handler example")
async def async_echo(text: str) -> str:
    await asyncio.sleep(0.01)
    return f"async:{text}"


def main() -> None:
    # No HTTP server needed — embed this in FastAPI/aiohttp/anything else.
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "echo", "arguments": {"text": "hello"}},
    }
    print("dispatch:", bridge.dispatch(request))

    # Or let the bridge run its own loopback HTTP server and register it.
    bridge.start()
    try:
        print("config:", bridge.config())
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()
