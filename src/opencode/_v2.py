"""Compatibility layer for opencode 2.x.

opencode 2 changed the HTTP API: all routes moved under ``/api``, JSON
responses are wrapped in ``{"data": ...}``, the server generates a Basic Auth
password at startup, and the SSE event names changed. This module adapts the
existing high-level API to that protocol while keeping the 1.x client intact.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any, cast

import httpx

from opencode._async_client import AsyncOpendcodeClient
from opencode._client import OpencodeClient
from opencode._errors import ModelNotFoundError, OpencodeError
from opencode._response_models import HealthResponse, SessionResponse, V1SessionResponse
from opencode._stream_events import StreamEvent, parse_typed_event
from opencode._v2_generated import AsyncV2GeneratedEndpoints, V2GeneratedEndpoints


def is_v2_client(client: Any) -> bool:
    """Check the real class, so MagicMock-based tests stay on the 1.x path."""
    return getattr(type(client), "is_v2", False) is True


def _v2_path(path: str) -> str:
    return path if path.startswith("/api/") else "/api" + path


def _unwrap(value: Any) -> Any:
    if isinstance(value, dict) and "data" in value:
        data = value["data"]
        if len(value) == 1 or isinstance(data, list):
            return data
    return value


def _body_text(body: Any) -> str:
    if isinstance(body, dict):
        if "text" in body:
            return str(body["text"])
        parts = body.get("parts")
        if isinstance(parts, list):
            return "".join(
                str(p.get("text", ""))
                for p in parts
                if isinstance(p, dict) and p.get("type") == "text"
            )
    return str(body)


# ---------------------------------------------------------------------------
# Model references (v1 uses ``modelID``, v2 uses ``id`` under ``model``)
# ---------------------------------------------------------------------------


def to_model_ref(model: str | dict[str, str]) -> dict[str, str]:
    """Normalize ``provider/model`` or either wire format to ``{providerID, id}``."""
    if isinstance(model, str):
        provider, _, model_id = model.partition("/")
        if not model_id:
            provider, model_id = "opencode", provider
        return {"providerID": provider, "id": model_id}
    provider = model.get("providerID") or model.get("provider") or "opencode"
    model_id = (
        model.get("id") or model.get("modelID") or model.get("model") or ""
    )
    return {"providerID": str(provider), "id": str(model_id)}


def to_v1_model(model: str | dict[str, str]) -> dict[str, str]:
    ref = to_model_ref(model)
    return {"providerID": ref["providerID"], "modelID": ref["id"]}


def to_v2_model(model: str | dict[str, str]) -> dict[str, str]:
    return to_model_ref(model)


def _model_matches(item: Any, ref: dict[str, str]) -> bool:
    if not isinstance(item, dict):
        return False
    item_id = str(item.get("id") or item.get("modelID") or "")
    provider = str(item.get("providerID") or item.get("provider") or "")
    return item_id == ref["id"] and (not provider or provider == ref["providerID"])


def wait_for_model(
    client: OpencodeClient,
    model: str | dict[str, str],
    *,
    timeout: float = 15.0,
    poll_interval: float = 0.25,
) -> dict[str, str]:
    """Wait until *model* appears in the server catalog (Ollama discovery is lazy)."""
    ref = to_model_ref(model)
    v2_client = cast(V2Client, client)
    deadline = time.monotonic() + timeout
    while True:
        models = v2_client.v2_api_model_list()
        if isinstance(models, dict):
            models = models.get("data", [])
        if any(_model_matches(item, ref) for item in models or []):
            return ref
        if time.monotonic() >= deadline:
            raise ModelNotFoundError(
                f"Model {ref['providerID']}/{ref['id']} not found in server catalog"
            )
        time.sleep(poll_interval)


async def async_wait_for_model(
    client: AsyncOpendcodeClient,
    model: str | dict[str, str],
    *,
    timeout: float = 15.0,
    poll_interval: float = 0.25,
) -> dict[str, str]:
    ref = to_model_ref(model)
    v2_client = cast(AsyncV2Client, client)
    deadline = time.monotonic() + timeout
    while True:
        models = await v2_client.v2_api_model_list()
        if isinstance(models, dict):
            models = models.get("data", [])
        if any(_model_matches(item, ref) for item in models or []):
            return ref
        if time.monotonic() >= deadline:
            raise ModelNotFoundError(
                f"Model {ref['providerID']}/{ref['id']} not found in server catalog"
            )
        await asyncio.sleep(poll_interval)


def _assistant_state(messages: Any) -> set[tuple[str, str]]:
    """Snapshot assistant messages so a previous turn is not mistaken for a reply."""
    if not isinstance(messages, list):
        return set()
    result: set[tuple[str, str]] = set()
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("type") != "assistant":
            continue
        text = "".join(
            str(p.get("text", ""))
            for p in (msg.get("content") or [])
            if isinstance(p, dict) and p.get("type") == "text"
        )
        result.add((str(msg.get("id", "")), text))
    return result


def _to_v1_response(
    messages: Any, known: set[tuple[str, str]]
) -> V1SessionResponse | None:
    if not isinstance(messages, list):
        return None
    assistant: dict[str, Any] | None = None
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("type") != "assistant":
            continue
        text = "".join(
            str(p.get("text", ""))
            for p in (msg.get("content") or [])
            if isinstance(p, dict) and p.get("type") == "text"
        )
        if (str(msg.get("id", "")), text) not in known:
            assistant = msg
    if assistant is None:
        return None
    parts: list[dict[str, Any]] = []
    has_text = False
    for part in assistant.get("content", []) or []:
        if isinstance(part, dict) and part.get("type") in ("text", "reasoning"):
            parts.append({"type": part["type"], "text": part.get("text", "")})
            if part["type"] == "text" and part.get("text"):
                has_text = True
    # Part placeholders are created empty before streaming; wait for real text
    # or a terminal finish marker.
    if not has_text and not assistant.get("finish"):
        return None
    info: dict[str, Any] = {
        "id": assistant.get("id", ""),
        "model": assistant.get("model"),
        "time": assistant.get("time", {}),
    }
    if assistant.get("finish"):
        info["finish"] = assistant["finish"]
    if assistant.get("error"):
        info["error"] = assistant["error"]
    return V1SessionResponse(parts=parts, info=info)


class V2Client(V2GeneratedEndpoints, OpencodeClient):
    """Sync client for the opencode 2.x HTTP API."""

    is_v2 = True

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:4096",
        directory: str | None = None,
        workspace: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 2,
        httpx_client: httpx.Client | None = None,
        password: str | None = None,
        username: str = "opencode",
        poll_interval: float = 0.2,
        poll_timeout: float = 300.0,
    ) -> None:
        super().__init__(
            base_url=base_url,
            directory=directory,
            workspace=workspace,
            timeout=timeout,
            max_retries=max_retries,
            httpx_client=httpx_client,
            password=password,
            username=username,
        )
        self._poll_interval = poll_interval
        self._poll_timeout = poll_timeout

    def _build_url(self, path: str) -> str:
        return super()._build_url(_v2_path(path))

    def _construct_type(self, model_class: Any, data: Any) -> Any:
        return super()._construct_type(model_class, _unwrap(data))

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        return _unwrap(super()._request(method, path, **kwargs))

    def session_create(self, **kwargs: Any) -> SessionResponse:
        return cast(
            SessionResponse,
            self._request(
                "POST", "/api/session", json_body=kwargs, cast_to=SessionResponse
            ),
        )

    def health(self) -> HealthResponse:
        try:
            location = self._request("GET", "/api/location")
        except Exception:
            return HealthResponse(ok=False, healthy=False)
        if isinstance(location, dict) and "directory" in location:
            return HealthResponse(ok=True, healthy=True)
        return HealthResponse(ok=False, healthy=False)

    def v2_session_prompt(
        self,
        session_id: str,
        prompt: Any,
        *,
        delivery: str = "steer",
        **kwargs: Any,
    ) -> Any:
        body: dict[str, Any] = dict(prompt) if isinstance(prompt, dict) else {"text": str(prompt)}
        body.update(kwargs)
        body.setdefault("delivery", delivery)
        return self._request("POST", f"/api/session/{session_id}/prompt", json_body=body)

    def session_send(self, session_id: str, body: Any) -> V1SessionResponse:
        known = _assistant_state(self.v2_session_messages(session_id))
        self.v2_session_prompt(session_id, {"text": _body_text(body)})
        deadline = time.monotonic() + self._poll_timeout
        while time.monotonic() < deadline:
            result = _to_v1_response(
                self.v2_session_messages(session_id), known
            )
            if result is not None:
                return result
            time.sleep(self._poll_interval)
        raise OpencodeError(f"Timed out waiting for session {session_id}")

    def session_update(self, session_id: str, **kwargs: Any) -> Any:
        """v2 has no ``PATCH /session/{id}``; route supported fields explicitly."""
        if "model" in kwargs:
            return self.v2_api_session_switch_model(
                session_id, {"model": to_v2_model(kwargs["model"])}
            )
        raise NotImplementedError(
            "session_update() on OpenCode 2.x supports only model=; "
            "use the v2_api_* endpoints for other fields"
        )

    def copy(self, **kwargs: Any) -> V2Client:
        defaults: dict[str, Any] = {
            "base_url": self.base_url,
            "directory": self.directory,
            "workspace": self.workspace,
            "timeout": self._timeout,
            "max_retries": self._max_retries,
            "httpx_client": self._client,
            "password": self._password,
            "username": self._username,
            "poll_interval": self._poll_interval,
            "poll_timeout": self._poll_timeout,
        }
        defaults.update(kwargs)
        return V2Client(**defaults)


class AsyncV2Client(AsyncV2GeneratedEndpoints, AsyncOpendcodeClient):
    """Async client for the opencode 2.x HTTP API."""

    is_v2 = True

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:4096",
        directory: str | None = None,
        workspace: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 2,
        httpx_client: httpx.AsyncClient | None = None,
        password: str | None = None,
        username: str = "opencode",
        poll_interval: float = 0.2,
        poll_timeout: float = 300.0,
    ) -> None:
        super().__init__(
            base_url=base_url,
            directory=directory,
            workspace=workspace,
            timeout=timeout,
            max_retries=max_retries,
            httpx_client=httpx_client,
            password=password,
            username=username,
        )
        self._poll_interval = poll_interval
        self._poll_timeout = poll_timeout

    def _build_url(self, path: str) -> str:
        return super()._build_url(_v2_path(path))

    def _construct_type(self, model_class: Any, data: Any) -> Any:
        return super()._construct_type(model_class, _unwrap(data))

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        return _unwrap(await super()._request(method, path, **kwargs))

    async def session_create(self, **kwargs: Any) -> SessionResponse:
        return cast(
            SessionResponse,
            await self._request(
                "POST", "/api/session", json_body=kwargs, cast_to=SessionResponse
            ),
        )

    async def health(self) -> HealthResponse:
        try:
            location = await self._request("GET", "/api/location")
        except Exception:
            return HealthResponse(ok=False, healthy=False)
        if isinstance(location, dict) and "directory" in location:
            return HealthResponse(ok=True, healthy=True)
        return HealthResponse(ok=False, healthy=False)

    async def v2_session_prompt(
        self,
        session_id: str,
        prompt: Any,
        *,
        delivery: str = "steer",
        **kwargs: Any,
    ) -> Any:
        body: dict[str, Any] = dict(prompt) if isinstance(prompt, dict) else {"text": str(prompt)}
        body.update(kwargs)
        body.setdefault("delivery", delivery)
        return await self._request(
            "POST", f"/api/session/{session_id}/prompt", json_body=body
        )

    async def session_send(self, session_id: str, body: Any) -> V1SessionResponse:
        known = _assistant_state(await self.v2_session_messages(session_id))
        await self.v2_session_prompt(session_id, {"text": _body_text(body)})
        deadline = time.monotonic() + self._poll_timeout
        while time.monotonic() < deadline:
            result = _to_v1_response(
                await self.v2_session_messages(session_id), known
            )
            if result is not None:
                return result
            await asyncio.sleep(self._poll_interval)
        raise OpencodeError(f"Timed out waiting for session {session_id}")

    async def session_update(self, session_id: str, **kwargs: Any) -> Any:
        """Async v2 shim for the session update endpoint."""
        if "model" in kwargs:
            return await self.v2_api_session_switch_model(
                session_id, {"model": to_v2_model(kwargs["model"])}
            )
        raise NotImplementedError(
            "session_update() on OpenCode 2.x supports only model=; "
            "use the v2_api_* endpoints for other fields"
        )

    def copy(self, **kwargs: Any) -> AsyncV2Client:
        defaults: dict[str, Any] = {
            "base_url": self.base_url,
            "directory": self.directory,
            "workspace": self.workspace,
            "timeout": self._timeout,
            "max_retries": self._max_retries,
            "httpx_client": self._client,
            "password": self._password,
            "username": self._username,
            "poll_interval": self._poll_interval,
            "poll_timeout": self._poll_timeout,
        }
        defaults.update(kwargs)
        return AsyncV2Client(**defaults)


def v2_stream_events(
    client: OpencodeClient,
    session_id: str,
    text: str,
    *,
    collect: bool = False,
    timeout: float = 300.0,
) -> Iterator[Any]:
    """Yield text deltas (or ``("event", StreamEvent)`` pairs) from a v2 prompt."""
    response = client.event_subscribe()
    client.v2_session_prompt(session_id, {"text": text})
    deadline = time.monotonic() + timeout
    try:
        for line in response.iter_lines():
            if time.monotonic() > deadline:
                break
            if not line.startswith("data: "):
                continue
            try:
                event = parse_typed_event(line[6:])
            except json.JSONDecodeError:
                continue
            sid = event.properties.get("sessionID")
            if sid not in (None, "", session_id):
                continue
            if collect:
                yield ("event", event)
            kind = event.type
            if kind == "session.text.delta" and event.properties.get("delta"):
                yield cast(str, event.properties["delta"])
            elif kind in (
                "session.execution.succeeded",
                "session.execution.failed",
                "session.next.step.ended",
            ):
                break
    finally:
        response.close()


async def async_v2_stream_events(
    client: AsyncOpendcodeClient,
    session_id: str,
    text: str,
    *,
    collect: bool = False,
    timeout: float = 300.0,
) -> AsyncIterator[Any]:
    response = await client.event_subscribe()
    await client.v2_session_prompt(session_id, {"text": text})
    deadline = time.monotonic() + timeout
    try:
        async for line in response.aiter_lines():
            if time.monotonic() > deadline:
                break
            if not line.startswith("data: "):
                continue
            try:
                event = parse_typed_event(line[6:])
            except json.JSONDecodeError:
                continue
            sid = event.properties.get("sessionID")
            if sid not in (None, "", session_id):
                continue
            if collect:
                yield ("event", event)
            kind = event.type
            if kind == "session.text.delta" and event.properties.get("delta"):
                yield cast(str, event.properties["delta"])
            elif kind in (
                "session.execution.succeeded",
                "session.execution.failed",
                "session.next.step.ended",
            ):
                break
    finally:
        await response.aclose()


def _permission_tool(data: dict[str, Any]) -> str:
    tool = data.get("tool")
    if isinstance(tool, dict) and tool.get("name"):
        return str(tool["name"])
    return str(data.get("action") or data.get("permission") or "unknown")


def _permission_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload = data.get("input") or data.get("metadata") or {}
    return payload if isinstance(payload, dict) else {}


def v2_ask(
    client: OpencodeClient,
    session_id: str,
    text: str,
    decide: Callable[[str, dict[str, Any]], str] | None = None,
    *,
    timeout: float = 300.0,
) -> tuple[dict[str, Any], list[StreamEvent]]:
    """Prompt with automatic permission replies; returns message and typed events."""
    response = client.event_subscribe()
    client.v2_session_prompt(session_id, {"text": text})
    events: list[StreamEvent] = []
    chunks: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        for line in response.iter_lines():
            if time.monotonic() > deadline:
                break
            if not line.startswith("data: "):
                continue
            try:
                event = parse_typed_event(line[6:])
            except json.JSONDecodeError:
                continue
            events.append(event)
            data = event.raw.get("data") or {}
            if not isinstance(data, dict):
                data = {}
            sid = event.properties.get("sessionID")
            if sid not in (None, "", session_id):
                continue
            kind = event.type
            if kind.endswith("permission.asked"):
                request_id = data.get("id") or data.get("requestID")
                if request_id:
                    tool = _permission_tool(data)
                    reply = (
                        decide(tool, _permission_payload(data)) if decide else "once"
                    )
                    client._request(
                        "POST",
                        f"/api/session/{session_id}/permission/{request_id}/reply",
                        json_body={"reply": reply},
                    )
            elif kind == "session.step.started":
                chunks.clear()
            elif kind == "session.text.delta" and event.properties.get("delta"):
                chunks.append(str(event.properties["delta"]))
            elif kind in ("session.execution.succeeded", "session.execution.failed"):
                break
    finally:
        response.close()
    message: dict[str, Any] = {
        "id": "",
        "type": "assistant",
        "content": [{"type": "text", "text": "".join(chunks)}],
    }
    return message, events


async def async_v2_ask(
    client: AsyncOpendcodeClient,
    session_id: str,
    text: str,
    decide: Callable[[str, dict[str, Any]], str] | None = None,
    *,
    timeout: float = 300.0,
) -> tuple[dict[str, Any], list[StreamEvent]]:
    response = await client.event_subscribe()
    await client.v2_session_prompt(session_id, {"text": text})
    events: list[StreamEvent] = []
    chunks: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        async for line in response.aiter_lines():
            if time.monotonic() > deadline:
                break
            if not line.startswith("data: "):
                continue
            try:
                event = parse_typed_event(line[6:])
            except json.JSONDecodeError:
                continue
            events.append(event)
            data = event.raw.get("data") or {}
            if not isinstance(data, dict):
                data = {}
            sid = event.properties.get("sessionID")
            if sid not in (None, "", session_id):
                continue
            kind = event.type
            if kind.endswith("permission.asked"):
                request_id = data.get("id") or data.get("requestID")
                if request_id:
                    tool = _permission_tool(data)
                    reply = (
                        decide(tool, _permission_payload(data)) if decide else "once"
                    )
                    await client._request(
                        "POST",
                        f"/api/session/{session_id}/permission/{request_id}/reply",
                        json_body={"reply": reply},
                    )
            elif kind == "session.step.started":
                chunks.clear()
            elif kind == "session.text.delta" and event.properties.get("delta"):
                chunks.append(str(event.properties["delta"]))
            elif kind in ("session.execution.succeeded", "session.execution.failed"):
                break
    finally:
        await response.aclose()
    message: dict[str, Any] = {
        "id": "",
        "type": "assistant",
        "content": [{"type": "text", "text": "".join(chunks)}],
    }
    return message, events
