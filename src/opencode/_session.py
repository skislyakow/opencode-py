from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import closing
from typing import Any, TypeVar, cast

from pydantic import BaseModel

from opencode._client import OpencodeClient, model_ref
from opencode._errors import APITimeoutError, OpencodeError
from opencode._logs import logger
from opencode._models import SessionMessage
from opencode._response_models import OpencodeResponse, PageResponse, SessionResponse
from opencode._session_state import (
    SessionState,
    SessionUsage,
    limits_exhausted,
    state_from_info,
    update_state,
)
from opencode._stream_events import StreamEvent, parse_stream_event
from opencode._structured import (
    StructuredOutputError,
    correction_prompt,
    parse_structured,
    reply_text,
    structured_prompt,
)
from opencode._tools import ToolExecutor

_FINISHED_EVENTS = {"session.execution.succeeded", "session.execution.interrupted"}

EventHook = Callable[[StreamEvent], Any]
"""Callback receiving every typed event of a prompt (may be used for failover)."""

T = TypeVar("T", bound=BaseModel)


def _check_format(format: dict[str, Any] | None) -> None:
    if format is not None:
        raise OpencodeError(
            "Structured output (format=...) is not supported by the opencode v2 API"
        )


def _maybe_failover(
    client: OpencodeClient,
    session_id: str,
    failover_model: str | dict[str, str] | None,
    threshold: float,
) -> None:
    """Switch model before prompting when account usage limits are near exhaustion."""
    if failover_model is None:
        return
    try:
        limits = client.usage_limits()
    except OpencodeError:
        return
    if limits_exhausted(limits, threshold=threshold):
        client.session_switch_model(session_id, failover_model)


class _PromptWatch:
    """Tracks SSE events for one prompt until its execution finishes.

    Shared by :class:`Session` and :class:`AsyncSession`.
    """

    def __init__(self, session_id: str, prompt_id: str, *, collect: bool, quiet: bool):
        self.session_id = session_id
        self.prompt_id = prompt_id
        self.collect = collect
        self.quiet = quiet
        self.delivered = False
        self.done = False
        self.events: list[StreamEvent] = []

    def feed(self, line: str) -> StreamEvent | None:
        """Process one SSE line; returns the event if it belongs to this session."""
        if not line.startswith("data:"):
            return None
        event = parse_stream_event(line[5:].strip())
        if event.session_id != self.session_id:
            return None
        if self.collect:
            self.events.append(event)
        props = event.properties
        if event.type == "session.inbox.delivered" and props.get("inboxID") == self.prompt_id:
            self.delivered = True
        elif event.type == "session.tool.input.started" and not self.quiet:
            print(f"\033[33m[Tool] {props.get('name', '')}\033[0m")
        elif self.delivered and event.type in _FINISHED_EVENTS:
            self.done = True
        elif self.delivered and event.type == "session.execution.failed":
            error = props.get("error") or {}
            detail = error.get("message") if isinstance(error, dict) else None
            raise OpencodeError(f"Session {self.session_id} failed: {detail or error}")
        return event


def _permission_reply(event: StreamEvent | None, tool_executor: ToolExecutor | None) -> str | None:
    """Decision for a ``permission.asked`` event (``None`` for any other event)."""
    if event is None or event.type != "permission.asked":
        return None
    request = event.properties
    if tool_executor is not None:
        return tool_executor.decide(request)
    logger.warning(
        "Rejecting permission request %s (%s): no tool_executor given",
        request.get("id"),
        request.get("action"),
    )
    return "reject"


def _build_reply(messages: list[dict[str, Any]], prompt_id: str) -> SessionMessage:
    """Merge every assistant message after the prompt into one reply message."""
    ids = [m.get("id") for m in messages]
    if prompt_id in ids:
        start = ids.index(prompt_id) + 1
    else:
        users = [i for i, m in enumerate(messages) if m.get("type") == "user"]
        start = users[-1] + 1 if users else 0
    replies = [m for m in messages[start:] if m.get("type") == "assistant"]
    if not replies:
        return cast(SessionMessage, {"id": "", "type": "assistant", "content": [], "time": {}})
    content = [part for m in replies for part in m.get("content", [])]
    return cast(SessionMessage, {**replies[-1], "content": content})


def _user_message(sent: Any, text: str) -> SessionMessage:
    return cast(
        SessionMessage,
        {"id": sent.id or "", "type": "user", "text": text, "time": sent.time or {}},
    )


class Session:
    def __init__(self, client: OpencodeClient, session_id: str):
        self._client = client
        self.id = session_id
        self._state = SessionState(session_id=session_id)

    def prompt(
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
        """Send a prompt and (by default) wait for the assistant's reply.

        Uses ``POST /api/session/{id}/prompt`` and follows ``/api/event`` until
        the execution finishes. ``model`` switches the session model first;
        ``failover_model`` switches it proactively when usage limits are near
        exhaustion. Permission requests are answered by ``tool_executor``
        (rejected if ``None``). With ``wait=False`` the queued user message is
        returned.
        """
        _check_format(format)
        _maybe_failover(self._client, self.id, failover_model, failover_threshold)
        if model is not None:
            self._client.session_switch_model(self.id, model)
        if not wait:
            sent = self._client.session_prompt(
                self.id, text, files=files, agents=agents, skills=skills, delivery=delivery
            )
            return _user_message(sent, text)

        deadline = time.monotonic() + poll_timeout
        with closing(self._client.event_subscribe()) as stream:
            sent = self._client.session_prompt(
                self.id, text, files=files, agents=agents, skills=skills, delivery=delivery
            )
            watch = _PromptWatch(self.id, sent.id or "", collect=collect, quiet=quiet)
            for line in stream.iter_lines():
                event = watch.feed(line)
                if event is not None:
                    update_state(self._state, event)
                    if on_event is not None:
                        on_event(event)
                decision = _permission_reply(event, tool_executor)
                if event is not None and decision is not None:
                    self._client.session_permission_reply(self.id, event.properties["id"], decision)
                if watch.done:
                    break
                if time.monotonic() > deadline:
                    raise APITimeoutError(
                        f"No reply from session {self.id} within {poll_timeout}s",
                        request=stream.request,
                    )
            else:
                raise OpencodeError(f"Event stream closed before session {self.id} finished")

        reply = _build_reply(self._client.session_context(self.id), sent.id or "")
        if collect:
            from opencode._opencode import _extract_text

            return OpencodeResponse(text=_extract_text(reply), events=list(watch.events))
        return reply

    def ask(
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
        """Like :meth:`prompt`, answering permission requests with ``tool_executor``
        (default :class:`ToolExecutor`, which asks on the console before shell commands)."""
        return self.prompt(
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

    def prompt_structured(
        self,
        prompt: str,
        response_model: type[T],
        *,
        max_retries: int = 2,
        **kwargs: Any,
    ) -> T:
        """Prompt the session and validate the reply against *response_model*.

        opencode v2 has no native ``format=``, so the JSON Schema is appended to
        the prompt. Invalid JSON or a Pydantic validation error triggers up to
        *max_retries* follow-up prompts in the same session with the error text.
        """
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        schema = response_model.model_json_schema()
        current = structured_prompt(prompt, schema)
        last_error: StructuredOutputError | None = None
        for attempt in range(max_retries + 1):
            raw = reply_text(self.prompt(current, **kwargs))
            try:
                return parse_structured(raw, response_model)
            except StructuredOutputError as exc:
                last_error = exc
                if attempt < max_retries:
                    current = correction_prompt(exc, schema)
        assert last_error is not None
        raise last_error

    def status(self) -> SessionState:
        """Current agent/model/usage/failure as a single typed object.

        Event-derived fields are merged with the server's persisted session info.
        """
        state = state_from_info(self._client.session_get(self.id))
        state.agent = state.agent or self._state.agent
        state.model = state.model or self._state.model
        state.provider = state.provider or self._state.provider
        state.cost = self._state.cost or state.cost
        state.tokens = self._state.tokens or state.tokens
        state.last_failure = self._state.last_failure
        self._state = state
        return state

    def use_model(self, model: str | dict[str, str]) -> dict[str, str]:
        """Switch this session's model without losing its history (0.x API)."""
        ref = model_ref(model)
        assert ref is not None
        self._client.session_switch_model(self.id, ref)
        return ref

    def info(self) -> SessionResponse:
        return self._client.session_get(self.id)

    def export(self, *, sanitize: bool | None = None) -> dict[str, Any]:
        """Export a complete projected transcript (experimental server endpoint)."""
        return self._client.session_export(self.id, sanitize=sanitize)

    def inbox_items(self) -> list[dict[str, Any]]:
        """Pending inbox items of this session."""
        return self._client.session_inbox(self.id)

    def steer_inbox(self, inbox_id: str) -> None:
        """Change a pending inbox item's delivery to ``steer``."""
        self._client.session_inbox_update(self.id, inbox_id, "steer")

    def cancel_inbox(self, inbox_id: str) -> None:
        """Cancel a pending inbox item that has not yet been delivered."""
        self._client.session_inbox_cancel(self.id, inbox_id)

    def usage(self) -> SessionUsage:
        """Context occupancy, account usage limits and normalized session state."""
        return SessionUsage(
            context=self._client.session_context_usage(self.id),
            limits=self._client.usage_limits(),
            state=self.status(),
        )

    def messages(self, **params: Any) -> PageResponse:
        return self._client.session_messages(self.id, **params)

    def context(self) -> list[SessionMessage]:
        return cast("list[SessionMessage]", self._client.session_context(self.id))

    def compact(self) -> Any:
        return self._client.session_compact(self.id)

    def abort(self) -> Any:
        return self._client.session_interrupt(self.id)

    def fork(self, *, before: str | None = None) -> SessionResponse:
        return self._client.session_fork(self.id, before=before)

    def diff(self) -> Any:
        return self._client.session_diff(self.id)

    def delete(self) -> None:
        self._client.session_delete(self.id)
