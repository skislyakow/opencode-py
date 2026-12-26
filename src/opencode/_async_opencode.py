from __future__ import annotations

import inspect
import warnings
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, TypeVar, cast

from pydantic import BaseModel

from opencode._async_client import AsyncOpencodeClient
from opencode._async_session import AsyncSession, _maybe_failover
from opencode._errors import NotFoundError, OpencodeError
from opencode._mcp_bridge import MCPToolBridge
from opencode._models import SessionMessage
from opencode._opencode import _extract_text, _resolve_model
from opencode._response_models import AsyncStreamResult, OpencodeResponse
from opencode._server import OpencodeServer, create_opencode_server
from opencode._session import EventHook, _permission_reply, _PromptWatch
from opencode._session_state import state_from_info
from opencode._tools import ToolExecutor

_async_opencode_state: dict[str, Any] = {}

T = TypeVar("T", bound=BaseModel)


class AsyncOpencode:
    def __init__(
        self,
        *,
        model: str | None = None,
        hostname: str = "127.0.0.1",
        port: int | None = None,
        directory: str | None = None,
        server_timeout: float = 30.0,
        client_timeout: float = 300.0,
        config: dict[str, Any] | None = None,
        opencode_binary: str | None = None,
        offline: bool = False,
        models_path: str | Path | None = None,
        models_url: str | None = None,
        disable_models_fetch: bool | None = None,
        mcp_servers: dict[str, MCPToolBridge] | None = None,
    ):
        self._model = model
        self._hostname = hostname
        self._port = port
        self._directory = directory
        self._server_timeout = server_timeout
        self._client_timeout = client_timeout
        self._config = config
        self._opencode_binary = opencode_binary
        self._offline = offline
        self._models_path = models_path
        self._models_url = models_url
        self._disable_models_fetch = disable_models_fetch
        self._mcp_servers = mcp_servers or {}

        self._server: OpencodeServer | None = None
        self._client: AsyncOpencodeClient | None = None

    # ------------------------------------------------------------------
    # Async context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> AsyncOpencode:
        self.start()
        await self.register_mcp_servers()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Server / Client lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._client is not None:
            return
        for bridge in self._mcp_servers.values():
            bridge.start()
        server = create_opencode_server(
            hostname=self._hostname,
            port=self._port,
            timeout=self._server_timeout,
            config=self._config,
            opencode_binary=self._opencode_binary,
            offline=self._offline,
            models_path=self._models_path,
            models_url=self._models_url,
            disable_models_fetch=self._disable_models_fetch,
        )
        client = AsyncOpencodeClient(
            base_url=server.url,
            directory=self._directory,
            password=server.password,
            username=server.username,
            timeout=self._client_timeout,
        )
        self._server = server
        self._client = client

    async def register_mcp_servers(self) -> None:
        """Register in-process bridges with the running async server.

        Called automatically by ``async with AsyncOpencode(...)``. Call it
        manually after :meth:`start` when not using the context manager.
        """
        assert self._client is not None
        for name, bridge in self._mcp_servers.items():
            await self._client.mcp_add(name, bridge.config())

    async def close(self) -> None:
        if self._client:
            await self._client.close()
            self._client = None
        if self._server:
            self._server.close()
            self._server = None
        for bridge in self._mcp_servers.values():
            bridge.stop()

    @property
    def client(self) -> AsyncOpencodeClient:
        assert self._client is not None
        return self._client

    @property
    def server(self) -> OpencodeServer:
        assert self._server is not None
        return self._server

    # ------------------------------------------------------------------
    # High-level API
    # ------------------------------------------------------------------

    async def create_session(self, agent: str | None = None, **kwargs: Any) -> AsyncSession:
        """Create a session using this instance's ``model`` unless ``model=`` is given."""
        kwargs.setdefault("model", _resolve_model(model=self._model, config=self._config))
        raw = await self.client.session_create(agent=agent, **kwargs)
        return AsyncSession(self.client, raw.id or "")

    async def resume(
        self, session_id: str, *, model: str | dict[str, str] | None = None
    ) -> AsyncSession:
        """Async version of :meth:`Opencode.resume`."""
        try:
            info = await self.client.session_get(session_id)
        except NotFoundError as exc:
            raise OpencodeError(f"Session {session_id} not found") from exc
        session = AsyncSession(self.client, session_id)
        session._state = state_from_info(info)
        if model is not None:
            await session.use_model(model)
        return session

    async def import_session(
        self,
        transcript: dict[str, Any],
        *,
        session_id: str | None = None,
        directory: str | None = None,
        parent_id: str | None = None,
    ) -> AsyncSession:
        """Async version of :meth:`Opencode.import_session`."""
        raw = await self.client.session_import(
            transcript, session_id=session_id, directory=directory, parent_id=parent_id
        )
        return AsyncSession(self.client, raw.id or "")

    async def ask(
        self,
        prompt: str,
        *,
        files: list[dict[str, Any]] | None = None,
        auto_tools: bool = False,
        agent: str | None = None,
        model: str | dict[str, str] | None = None,
        format: dict[str, Any] | None = None,
        wait: bool = True,
        poll_timeout: float = 600.0,
        collect: bool = False,
        delivery: str | None = None,
        failover_model: str | dict[str, str] | None = None,
        failover_threshold: float = 90.0,
        on_event: EventHook | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> str | OpencodeResponse:
        session = (
            await self.create_session(agent=agent, model=model)
            if model is not None
            else await self.create_session(agent=agent)
        )
        if auto_tools or tool_executor is not None:
            msg = await session.ask(
                prompt,
                files=files,
                format=format,
                poll_timeout=poll_timeout,
                collect=collect,
                delivery=delivery,
                failover_model=failover_model,
                failover_threshold=failover_threshold,
                on_event=on_event,
                tool_executor=tool_executor or ToolExecutor(),
            )
        else:
            msg = await session.prompt(
                prompt,
                files=files,
                wait=wait,
                format=format,
                poll_timeout=poll_timeout,
                collect=collect,
                delivery=delivery,
                failover_model=failover_model,
                failover_threshold=failover_threshold,
                on_event=on_event,
            )
        if collect:
            assert isinstance(msg, OpencodeResponse)
            return msg
        return _extract_text(cast("SessionMessage", msg))

    async def ask_structured(
        self,
        prompt: str,
        response_model: type[T],
        *,
        max_retries: int = 2,
        **kwargs: Any,
    ) -> T:
        """Async version of :meth:`Opencode.ask_structured`."""
        session = await self.create_session()
        return await session.prompt_structured(
            prompt, response_model, max_retries=max_retries, **kwargs
        )

    def ask_stream(
        self,
        prompt: str,
        *,
        files: list[dict[str, Any]] | None = None,
        session: AsyncSession | None = None,
        model: str | dict[str, str] | None = None,
        collect: bool = False,
        delivery: str | None = None,
        failover_model: str | dict[str, str] | None = None,
        failover_threshold: float = 90.0,
        on_event: EventHook | None = None,
    ) -> AsyncIterator[str]:
        """Async version of :meth:`Opencode.ask_stream` (``session`` is required)."""
        if session is None:
            raise TypeError("session is required for async ask_stream")
        sid = session.id
        client = self.client

        async def gen() -> AsyncIterator[Any]:
            if model is not None:
                await session.use_model(model)
            await _maybe_failover(client, sid, failover_model, failover_threshold)
            # Subscribe before sending so no events are missed
            stream = await client.event_subscribe()
            try:
                sent = await client.session_prompt(sid, prompt, files=files, delivery=delivery)
                watch = _PromptWatch(sid, sent.id or "", collect=False, quiet=True)
                async for line in stream.aiter_lines():
                    event = watch.feed(line)
                    if event is None:
                        continue
                    if on_event is not None:
                        result = on_event(event)
                        if inspect.isawaitable(result):
                            await result
                    if collect:
                        yield ("event", event)
                    decision = _permission_reply(event, None)
                    if decision is not None:
                        await client.session_permission_reply(
                            sid, event.properties["id"], decision
                        )
                    elif event.type == "session.text.delta" and watch.delivered:
                        delta = event.properties.get("delta", "")
                        if delta:
                            yield delta
                    if watch.done:
                        break
            finally:
                await stream.aclose()

        raw = gen()
        if collect:
            return AsyncStreamResult(raw)
        return cast(AsyncIterator[str], raw)


async def async_opencode(
    prompt: str,
    *,
    keep: bool = False,
    auto_tools: bool = False,
    agent: str | None = None,
    model: str | None = None,
    format: dict[str, Any] | None = None,
    port: int | None = None,
    directory: str | None = None,
    config: dict[str, Any] | None = None,
    offline: bool = False,
    on_event: EventHook | None = None,
    tool_executor: ToolExecutor | None = None,
    mcp_servers: dict[str, MCPToolBridge] | None = None,
    collect: bool = False,
) -> str | OpencodeResponse:
    global _async_opencode_state
    state = _async_opencode_state

    if not state:
        cfg = dict(config or {})
        resolved_agent = agent or ("build" if auto_tools else None)
        ai = AsyncOpencode(
            port=port,
            directory=directory,
            config=cfg or None,
            model=model,
            offline=offline,
            mcp_servers=mcp_servers,
        )
        ai.start()
        await ai.register_mcp_servers()
        session = await ai.create_session(agent=resolved_agent)
        state["ai"] = ai
        state["session"] = session
        state["config"] = cfg
        state["model"] = model
    else:
        ai = state["ai"]
        session = state["session"]
        if model is not None or config is not None:
            new_cfg = dict(config or {})
            if model is not None and model != state.get("model"):
                await session.use_model(model)
                state["model"] = model
            if new_cfg != state.get("config", {}):
                warnings.warn("Ignoring new config - using existing session")

    if auto_tools or tool_executor is not None:
        msg = await session.ask(
            prompt,
            format=format,
            collect=collect,
            on_event=on_event,
            tool_executor=tool_executor or ToolExecutor(),
        )
    else:
        msg = await session.prompt(prompt, format=format, collect=collect, on_event=on_event)
    if collect:
        assert isinstance(msg, OpencodeResponse)
        if not keep:
            await ai.close()
            state.clear()
        return msg

    if not keep:
        await ai.close()
        state.clear()
    return _extract_text(cast("SessionMessage", msg))


def __getattr__(name: str) -> Any:
    if name == "AsyncOpendcode":
        warnings.warn(
            "AsyncOpendcode is deprecated (typo); use AsyncOpencode instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return AsyncOpencode
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
