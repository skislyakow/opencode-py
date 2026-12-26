from __future__ import annotations

import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TypeVar, cast

from pydantic import BaseModel

from opencode._client import OpencodeClient, model_ref
from opencode._errors import NotFoundError, OpencodeError
from opencode._mcp_bridge import MCPToolBridge
from opencode._models import SessionMessage
from opencode._response_models import OpencodeResponse, StreamResult
from opencode._server import OpencodeServer, create_opencode_server
from opencode._session import (
    EventHook,
    Session,
    _maybe_failover,
    _permission_reply,
    _PromptWatch,
)
from opencode._session_state import state_from_info
from opencode._tools import ToolExecutor

_opencode_state: dict[str, Any] = {}

T = TypeVar("T", bound=BaseModel)


def _resolve_model(
    model: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    model_str = model
    if not model_str and config:
        model_str = config.get("model")
    return model_ref(model_str) if model_str else None


class Opencode:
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
        self._client: OpencodeClient | None = None

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> Opencode:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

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
        client = OpencodeClient(
            base_url=server.url,
            directory=self._directory,
            password=server.password,
            username=server.username,
            timeout=self._client_timeout,
        )
        for name, bridge in self._mcp_servers.items():
            client.mcp_add(name, bridge.config())
        self._server = server
        self._client = client

    def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
        if self._server:
            self._server.close()
            self._server = None
        for bridge in self._mcp_servers.values():
            bridge.stop()

    @property
    def client(self) -> OpencodeClient:
        self.start()
        assert self._client is not None
        return self._client

    @property
    def server(self) -> OpencodeServer:
        self.start()
        assert self._server is not None
        return self._server

    # ------------------------------------------------------------------
    # High-level API
    # ------------------------------------------------------------------

    def create_session(self, agent: str | None = None, **kwargs: Any) -> Session:
        """Create a session using this instance's ``model`` unless ``model=`` is given."""
        kwargs.setdefault("model", self._resolve_model())
        raw = self.client.session_create(agent=agent, **kwargs)
        return Session(self.client, raw.id or "")

    def resume(self, session_id: str, *, model: str | dict[str, str] | None = None) -> Session:
        """Attach to an existing session and continue its conversation.

        Sessions persist in the opencode server's database, so the id can be
        saved and reused after the process (or even the server) restarts.
        State (agent, model, provider) is seeded from the server's session info.
        """
        try:
            info = self.client.session_get(session_id)
        except NotFoundError as exc:
            raise OpencodeError(f"Session {session_id} not found") from exc
        session = Session(self.client, session_id)
        session._state = state_from_info(info)
        if model is not None:
            session.use_model(model)
        return session

    def import_session(
        self,
        transcript: dict[str, Any],
        *,
        session_id: str | None = None,
        directory: str | None = None,
        parent_id: str | None = None,
    ) -> Session:
        """Import an exported transcript and return the resulting :class:`Session`."""
        raw = self.client.session_import(
            transcript, session_id=session_id, directory=directory, parent_id=parent_id
        )
        return Session(self.client, raw.id or "")

    def _resolve_model(self) -> dict[str, str] | None:
        return _resolve_model(model=self._model, config=self._config)

    def ask(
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
        if model is not None:
            session = self.create_session(agent=agent, model=model)
        else:
            session = self.create_session(agent=agent)
        if auto_tools or tool_executor is not None:
            msg = session.ask(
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
            msg = session.prompt(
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

    def ask_structured(
        self,
        prompt: str,
        response_model: type[T],
        *,
        max_retries: int = 2,
        **kwargs: Any,
    ) -> T:
        """Create a session and return a Pydantic-validated structured response.

        Convenience wrapper around :meth:`Session.prompt_structured`.
        """
        return self.create_session().prompt_structured(
            prompt, response_model, max_retries=max_retries, **kwargs
        )

    def ask_stream(
        self,
        prompt: str,
        *,
        files: list[dict[str, Any]] | None = None,
        session: Session | None = None,
        model: str | dict[str, str] | None = None,
        collect: bool = False,
        delivery: str | None = None,
        failover_model: str | dict[str, str] | None = None,
        failover_threshold: float = 90.0,
        on_event: EventHook | None = None,
    ) -> Iterator[str]:
        """Yield assistant text deltas (``session.text.delta``) as they arrive.

        Reasoning is not yielded. Permission requests are rejected. With
        ``collect=True`` a :class:`StreamResult` exposing ``.events`` and
        ``.text`` is returned.
        """
        if session is None:
            if model is not None:
                session = self.create_session(model=model)
            else:
                session = self.create_session()
        elif model is not None:
            session.use_model(model)
        sid = session.id
        client = self.client
        _maybe_failover(client, sid, failover_model, failover_threshold)
        # Subscribe before sending so no events are missed
        stream = client.event_subscribe()
        sent = client.session_prompt(sid, prompt, files=files, delivery=delivery)
        watch = _PromptWatch(sid, sent.id or "", collect=False, quiet=True)

        def gen() -> Iterator[Any]:
            try:
                for line in stream.iter_lines():
                    event = watch.feed(line)
                    if event is None:
                        continue
                    if on_event is not None:
                        on_event(event)
                    if collect:
                        yield ("event", event)
                    decision = _permission_reply(event, None)
                    if decision is not None:
                        client.session_permission_reply(sid, event.properties["id"], decision)
                    elif event.type == "session.text.delta" and watch.delivered:
                        delta = event.properties.get("delta", "")
                        if delta:
                            yield delta
                    if watch.done:
                        break
            finally:
                stream.close()

        raw = gen()
        if collect:
            return StreamResult(raw)
        return cast(Iterator[str], raw)


def _extract_text(msg: SessionMessage) -> str:
    if isinstance(msg, dict) and msg.get("type") == "assistant":
        parts: list[dict[str, Any]] = cast("list[dict[str, Any]]", msg.get("content", []))
        texts: list[str] = []
        for part in parts:
            if isinstance(part, dict) and part.get("type") == "text":
                texts.append(part.get("text", ""))
        return "\n".join(texts)
    if isinstance(msg, dict) and msg.get("type") == "user":
        return cast(str, msg.get("text", ""))
    return str(msg)


def opencode(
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
    global _opencode_state
    state = _opencode_state

    if not state:
        cfg = dict(config or {})
        resolved_agent = agent or ("build" if auto_tools else None)
        ai = Opencode(
            port=port,
            directory=directory,
            config=cfg or None,
            model=model,
            offline=offline,
            mcp_servers=mcp_servers,
        )
        ai.start()
        session = ai.create_session(agent=resolved_agent)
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
                # Failover at the session boundary preserves the conversation.
                session.use_model(model)
                state["model"] = model
            if new_cfg != state.get("config", {}):
                warnings.warn("Ignoring new config — using existing session")

    if auto_tools or tool_executor is not None:
        msg = session.ask(
            prompt,
            format=format,
            collect=collect,
            on_event=on_event,
            tool_executor=tool_executor or ToolExecutor(),
        )
    else:
        msg = session.prompt(prompt, format=format, collect=collect, on_event=on_event)
    if collect:
        assert isinstance(msg, OpencodeResponse)
        if not keep:
            ai.close()
            state.clear()
        return msg

    if not keep:
        ai.close()
        state.clear()
    return _extract_text(cast("SessionMessage", msg))
