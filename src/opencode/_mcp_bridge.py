"""Expose Python callables as MCP tools without a separate process.

The bridge speaks standard MCP JSON-RPC (``initialize``, ``tools/list``,
``tools/call``) and is transport-agnostic: :meth:`MCPToolBridge.dispatch` can be
used from any HTTP stack. A tiny loopback HTTP server is included for
convenience; :meth:`MCPToolBridge.config` produces the remote-server config
registered with OpenCode via ``mcp_add``.

No application-specific names or policies live here — callers choose the
server name, tool names and descriptions.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast


@dataclass
class _Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any]


class MCPToolBridge:
    """Registry of Python callables exposed as MCP tools over HTTP."""

    def __init__(
        self,
        name: str = "python-tools",
        *,
        config_overrides: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self._config_overrides = dict(config_overrides or {})
        self._tools: dict[str, _Tool] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def add_tool(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str = "",
        input_schema: dict[str, Any] | None = None,
    ) -> None:
        self._tools[name] = _Tool(
            name=name,
            description=description,
            input_schema=input_schema
            or {"type": "object", "properties": {}, "additionalProperties": True},
            handler=handler,
        )

    def tool(
        self,
        name: str,
        *,
        description: str = "",
        input_schema: dict[str, Any] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator form of :meth:`add_tool`."""

        def decorator(handler: Callable[..., Any]) -> Callable[..., Any]:
            self.add_tool(
                name, handler, description=description, input_schema=input_schema
            )
            return handler

        return decorator

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @property
    def url(self) -> str:
        if self._server is None:
            raise RuntimeError("MCPToolBridge is not started")
        host, port = self._server.server_address[:2]
        if isinstance(host, bytes):
            host = host.decode("ascii")
        return f"http://{host}:{port}/mcp"

    def config(self) -> dict[str, Any]:
        """Remote MCP config fragment; extra keys can be supplied by the caller."""
        return {
            "type": "remote",
            "url": self.url,
            "protocol": "legacy",
            **self._config_overrides,
        }

    def start(self) -> None:
        if self._server is not None:
            return
        bridge = self
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(
            target=self._loop.run_forever,
            daemon=True,
            name=f"mcp-{self.name}-loop",
        )
        self._loop_thread.start()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length", "0"))
                raw = self.rfile.read(length)
                try:
                    request = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    self._send(-32700, None, "Parse error")
                    return
                response = bridge.dispatch(request)
                if isinstance(response, list):
                    self._respond(response)
                    return
                if response.get("id") is None and "result" in response:
                    self.send_response(202)
                    self.end_headers()
                    return
                self._respond(response)

            def _respond(self, payload: Any) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send(self, code: int, request_id: Any, message: str) -> None:
                self._respond(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": code, "message": message},
                    }
                )

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True, name=f"mcp-{self.name}"
        )
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            if self._loop_thread is not None:
                self._loop_thread.join(timeout=2)
            self._loop.close()
        self._server = None
        self._thread = None
        self._loop = None
        self._loop_thread = None

    # ------------------------------------------------------------------
    # JSON-RPC — transport independent
    # ------------------------------------------------------------------

    def dispatch(self, request: Any) -> dict[str, Any] | list[dict[str, Any]]:
        """Handle a JSON-RPC request (or a batch) without any HTTP server.

        Use this to embed the bridge in FastAPI, aiohttp, or any other stack.
        """
        if isinstance(request, list):
            return [self._dispatch_one(item) for item in request]
        return self._dispatch_one(request)

    def _dispatch_one(self, request: Any) -> dict[str, Any]:
        if not isinstance(request, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        request_id = request.get("id")
        method = str(request.get("method", ""))
        params = request.get("params") or {}
        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.name, "version": "1.0"},
                }
            elif method == "notifications/initialized":
                result = {}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "inputSchema": tool.input_schema,
                        }
                        for tool in self._tools.values()
                    ]
                }
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": "Method not found"},
                }
        except Exception as exc:
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise ValueError("Invalid tool call params")
        name = str(params.get("name", ""))
        tool = self._tools.get(name)
        if tool is None:
            raise ValueError(f"Unknown tool: {name}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        signature = inspect.signature(tool.handler)
        parameters = list(signature.parameters.values())
        accepts_kwargs = any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters
        )
        named = [
            p.name
            for p in parameters
            if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        ]
        if accepts_kwargs or all(name in arguments for name in named):
            value = tool.handler(**arguments)
        else:
            value = tool.handler(arguments)
        if inspect.isawaitable(value):
            coroutine = cast("Coroutine[Any, Any, Any]", value)
            if self._loop is not None:
                value = asyncio.run_coroutine_threadsafe(coroutine, self._loop).result()
            else:
                value = asyncio.run(coroutine)
        return {"content": [{"type": "text", "text": str(value)}], "isError": False}
