"""Normalized session state derived from v2 SSE events.

TUI/CLI shells, agents and other downstream apps need a single place to read
the active agent/model, accumulated usage and the last execution failure.
OpenCode emits this data as separate events; these helpers fold it into one
Pydantic model without imposing any application-specific policy.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from opencode._stream_events import StreamEvent

FailureKind = Literal["rate_limit", "quota", "auth", "unavailable", "unknown"]


class ExecutionFailure(BaseModel):
    """Normalized ``session.execution.failed`` payload."""

    code: str = ""
    message: str = ""
    kind: FailureKind = "unknown"


class SessionState(BaseModel):
    """Current agent/model/usage of a session, as observed from its events."""

    model_config = ConfigDict(extra="allow")

    session_id: str = ""
    agent: str | None = None
    model: str | None = None
    provider: str | None = None
    cost: float = 0.0
    tokens: dict[str, Any] = {}
    last_failure: ExecutionFailure | None = None

    def model_ref(self) -> dict[str, str] | None:
        if not self.model or not self.provider:
            return None
        return {"providerID": self.provider, "id": self.model}


class SessionUsage(BaseModel):
    """Context occupancy, account limits and session state in one view."""

    model_config = ConfigDict(extra="allow")

    context: dict[str, Any] = {}
    limits: dict[str, Any] | None = None
    state: SessionState


def limits_exhausted(limits: dict[str, Any] | None, *, threshold: float = 90.0) -> bool:
    """True when any Go usage meter is limited or at/above *threshold* percent."""
    go = (limits or {}).get("go") or {}
    for name in ("rolling", "weekly", "monthly"):
        meter = go.get(name) or {}
        if meter.get("limited") or float(meter.get("percent") or 0) >= threshold:
            return True
    return False


def classify_failure(error: Any) -> ExecutionFailure:
    """Turn the server's structured error into a stable, hook-friendly shape."""
    code = ""
    message = ""
    if isinstance(error, dict):
        code = str(error.get("code") or error.get("name") or "")
        message = str(error.get("message") or error.get("data") or "")
    elif error is not None:
        message = str(error)
    text = f"{code} {message}".lower()
    kind: FailureKind = "unknown"
    if any(
        token in text
        for token in ("429", "rate_limit", "rate.limit", "rate-limit", "rate limit", "ratelimit")
    ):
        kind = "rate_limit"
    elif any(token in text for token in ("402", "quota", "limit reached", "insufficient")):
        kind = "quota"
    elif any(token in text for token in ("401", "403", "unauthorized", "auth")):
        kind = "auth"
    elif any(token in text for token in ("no-route", "unavailable", "not found", "404")):
        kind = "unavailable"
    return ExecutionFailure(code=code, message=message, kind=kind)


def update_state(state: SessionState, event: StreamEvent) -> SessionState:
    """Fold one typed event into *state* (mutates and returns it)."""
    props = event.properties
    if event.type == "session.agent.selected" and props.get("agent"):
        state.agent = str(props["agent"])
    elif event.type == "session.model.selected":
        model = props.get("model") or {}
        if isinstance(model, dict):
            state.provider = str(model.get("providerID") or state.provider or "")
            state.model = str(model.get("model") or model.get("id") or state.model or "")
        elif isinstance(model, str) and "/" in model:
            state.provider, state.model = model.split("/", 1)
    elif event.type == "session.usage.updated":
        state.cost = float(props.get("cost") or 0.0)
        tokens = props.get("tokens")
        if isinstance(tokens, dict):
            state.tokens = dict(tokens)
    elif event.type == "session.execution.failed":
        state.last_failure = classify_failure(props.get("error"))
    return state


def state_from_info(info: Any) -> SessionState:
    """Seed state from ``GET /api/session/{id}`` (server's persisted view)."""
    state = SessionState()
    if info is None:
        return state
    if not isinstance(info, dict):
        info = getattr(info, "model_dump", lambda: {})()
    state.session_id = str(info.get("id") or "")
    if info.get("agent"):
        state.agent = str(info["agent"])
    model = info.get("model")
    if isinstance(model, dict):
        state.provider = str(model.get("providerID") or "")
        state.model = str(model.get("model") or model.get("id") or "")
    elif isinstance(model, str) and "/" in model:
        state.provider, state.model = model.split("/", 1)
    return state
