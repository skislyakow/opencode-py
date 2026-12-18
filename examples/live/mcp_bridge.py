"""Expose Python callables as MCP tools without a separate process.

Run: python examples/live/mcp_bridge.py
"""

from opencode import MCPToolBridge, Opencode

bridge = MCPToolBridge("tools")


@bridge.tool(
    "notes.search",
    description="Search local notes",
    input_schema={
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    },
)
def search(query: str) -> str:
    return f"Found nothing for {query!r} (replace with your own implementation)"


with Opencode(mcp_servers={"tools": bridge}) as ai:
    print("MCP servers:", ai.client.mcp_list())
    print(ai.ask("Use notes.search to look for 'meeting notes'"))
