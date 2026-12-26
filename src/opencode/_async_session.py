from __future__ import annotations

import inspect
import time
from typing import Any, TypeVar, cast

from pydantic import BaseModel

from opencode._async_client import AsyncOpencodeClient
from opencode._client import model_ref
from opencode._errors import APITimeoutError, OpencodeError
from opencode._models import SessionMessage
from opencode._opencode import _extract_text
from opencode._response_models import OpencodeResponse, PageResponse, SessionResponse
from opencode._session import (
    EventHook,
    _build_reply,
    _check_format,
    _PromptWatch,
    _user_message,
)
from opencode._session_state import (
    SessionState,
    SessionUsage,
    limits_exhausted,
    state_from_info,
    update_state,
)
from opencode._structured import (
    StructuredOutputError,
    correction_prompt,
    parse_structured,
    reply_text,
    structured_prompt,
)
from opencode._tools import ToolExecutor


async def _maybe_failover(
    client: AsyncOpencodeClient,
    session_id: str,
    failover_model: str | dict[str, str] | None,
    threshold: float,
) -> None:
    """Async version of :func:`opencode._session._maybe_failover`."""
    if failover_model is None:
        return
    try:
        limits = await client.usage_limits()
    except OpencodeError:
        return
    if limits_exhausted(limits, threshold=threshold):
        await client.session_switch_model(session_id, failover_model)


T = TypeVar("T", bound=BaseModel)


class AsyncSession:
    def __init__(self, client: AsyncOpencodeClient, session_id: str):
        self._client = client
        self.id = session_id
        self._state = SessionState(session_id=session_id)

    async def prompt(
        self,
        text: str,
        *,
        files: list[dict[str, Any]] | None = None,
        agents: list[dict[str, Any]] | None = None,
        skills: list[dict[str, Any]] | None = None,
        model: str | dict[str, str] | None = None,
        format: dict[str, Any] | None = None,
        wait: bool = True,
        poll_timeout: float = 600.0,
        collect: bool = False,
        delivery: str | None = None,
        failover_model: str | dict[str, str] | None = None,
        failover_threshold: float = 90.0,
        tool_executor: ToolExecutor | None = None,
        quiet: bool = True,
        on_event: EventHook | None = None,
    ) -> OpencodeResponse | SessionMessage:
        """Async version of :meth:`Session.prompt`; *on_event* may be async."""
        _check_format(format)
        await _maybe_failover(self._client, self.id, failover_model, failover_threshold)
        if model is not None:
            await self._client.session_switch_model(self.id, model)
        if not wait:
            sent = await self._client.session_prompt(
                self.id, text, files=files, agents=agents, skills=skills, delivery=delivery
            )
            return _user_message(sent, text)

        deadline = time.monotonic() + poll_timeout
        stream = await self._client.event_subscribe()
        try:
            sent = await self._client.session_prompt(
                self.id, text, files=files, agents=agents, skills=skills, delivery=delivery
            )
            watch = _PromptWatch(self.id, sent.id or "", collect=collect, quiet=quiet)
            async for line in stream.aiter_lines():
                event = watch.feed(line)
                if event is not None:
                    update_state(self._state, event)
                    if on_event is not None:
                        result = on_event(event)
                        if inspect.isawaitable(result):
                            await result
                decision: str | None = None
                if event is not None and event.type == "permission.asked":
                    if tool_executor is not None:
                        decision = await tool_executor.adecide(event.properties)
                    else:
                        decision = "reject"
                if decision is not None and event is not None:
                    await self._client.session_permission_reply(
                        self.id, event.properties["id"], decision
                    )
                if watch.done:
                    break
                if time.monotonic() > deadline:
                    raise APITimeoutError(
                        f"No reply from session {self.id} within {poll_timeout}s",
                        request=stream.request,
                    )
            else:
                raise OpencodeError(f"Event stream closed before session {self.id} finished")
        finally:
            await stream.aclose()

        reply = _build_reply(await self._client.session_context(self.id), sent.id or "")
        if collect:
            return OpencodeResponse(text=_extract_text(reply), events=list(watch.events))
        return reply

    async def ask(
        self,
        text: str,
        *,
        files: list[dict[str, Any]] | None = None,
        model: str | dict[str, str] | None = None,
        format: dict[str, Any] | None = None,
        tool_executor: ToolExecutor | None = None,
        quiet: bool = False,
        poll_timeout: float = 600.0,
        collect: bool = False,
        delivery: str | None = None,
        failover_model: str | dict[str, str] | None = None,
        failover_threshold: float = 90.0,
        on_event: EventHook | None = None,
    ) -> OpencodeResponse | SessionMessage:
        """Async version of :meth:`Session.ask`."""
        return await self.prompt(
            text,
            files=files,
            model=model,
            format=format,
            poll_timeout=poll_timeout,
            collect=collect,
            delivery=delivery,
            failover_model=failover_model,
            failover_threshold=failover_threshold,
            tool_executor=tool_executor or ToolExecutor(),
            quiet=quiet,
            on_event=on_event,
        )

    async def prompt_structured(
        self,
        prompt: str,
        response_model: type[T],
        *,
        max_retries: int = 2,
        **kwargs: Any,
    ) -> T:
        """Async version of :meth:`Session.prompt_structured`."""
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        schema = response_model.model_json_schema()
        current = structured_prompt(prompt, schema)
        last_error: StructuredOutputError | None = None
        for attempt in range(max_retries + 1):
            raw = reply_text(await self.prompt(current, **kwargs))
            try:
                return parse_structured(raw, response_model)
            except StructuredOutputError as exc:
                last_error = exc
                if attempt < max_retries:
                    current = correction_prompt(exc, schema)
        assert last_error is not None
        raise last_error

    async def status(self) -> SessionState:
        """Async version of :meth:`Session.status`."""
        state = state_from_info(await self._client.session_get(self.id))
        state.agent = state.agent or self._state.agent
        state.model = state.model or self._state.model
        state.provider = state.provider or self._state.provider
        state.cost = self._state.cost or state.cost
        state.tokens = self._state.tokens or state.tokens
        state.last_failure = self._state.last_failure
        self._state = state
        return state

    async def use_model(self, model: str | dict[str, str]) -> dict[str, str]:
        """Async version of :meth:`Session.use_model`."""
        ref = model_ref(model)
        assert ref is not None
        await self._client.session_switch_model(self.id, ref)
        return ref

    async def info(self) -> SessionResponse:
        return await self._client.session_get(self.id)

    async def export(self, *, sanitize: bool | None = None) -> dict[str, Any]:
        """Async version of :meth:`Session.export`."""
        return await self._client.session_export(self.id, sanitize=sanitize)

    async def inbox_items(self) -> list[dict[str, Any]]:
        return await self._client.session_inbox(self.id)

    async def steer_inbox(self, inbox_id: str) -> None:
        await self._client.session_inbox_update(self.id, inbox_id, "steer")

    async def cancel_inbox(self, inbox_id: str) -> None:
        await self._client.session_inbox_cancel(self.id, inbox_id)

    async def usage(self) -> SessionUsage:
        """Async version of :meth:`Session.usage`."""
        return SessionUsage(
            context=await self._client.session_context_usage(self.id),
            limits=await self._client.usage_limits(),
            state=await self.status(),
        )

    async def messages(self, **params: Any) -> PageResponse:
        return await self._client.session_messages(self.id, **params)

    async def context(self) -> list[SessionMessage]:
        return cast("list[SessionMessage]", await self._client.session_context(self.id))

    async def compact(self) -> Any:
        return await self._client.session_compact(self.id)

    async def abort(self) -> Any:
        return await self._client.session_interrupt(self.id)

    async def fork(self, *, before: str | None = None) -> SessionResponse:
        return await self._client.session_fork(self.id, before=before)

    async def diff(self) -> Any:
        return await self._client.session_diff(self.id)

    async def delete(self) -> None:
        await self._client.session_delete(self.id)
