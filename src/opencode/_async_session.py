from __future__ import annotations

import asyncio
from typing import Any, cast

from opencode._async_client import AsyncOpendcodeClient
from opencode._models import SessionMessage
from opencode._opencode import _extract_text
from opencode._response_models import OpencodeResponse, V1SessionResponse
from opencode._stream_events import StreamEvent, parse_typed_event
from opencode._tools import ToolExecutor
from opencode._v2 import (
    AsyncV2Client,
    async_wait_for_model,
    is_v2_client,
    to_model_ref,
    to_v1_model,
    to_v2_model,
)


class AsyncSession:
    def __init__(self, client: AsyncOpendcodeClient, session_id: str):
        self._client = client
        self.id = session_id
        self._auto_confirmed: bool = False

    async def _prompt_v2(
        self,
        text: str,
        *,
        files: list[dict[str, Any]] | None = None,
        agents: list[dict[str, Any]] | None = None,
        references: list[dict[str, Any]] | None = None,
        timeout: float = 600.0,
        events: list[StreamEvent] | None = None,
    ) -> SessionMessage | None:
        """Async v2 prompt via SSE; appends typed events when *events* is given."""
        import time as _time

        import httpx

        try:
            response = await self._client.event_subscribe()
            assert isinstance(response, httpx.Response)

            prompt_body: dict[str, Any] = {"text": text}
            if files:
                prompt_body["files"] = files
            if agents:
                prompt_body["agents"] = agents
            if references:
                prompt_body["references"] = references

            await self._client.v2_session_prompt(self.id, prompt_body, delivery="queue")

            start = _time.time()
            our_prompt_seen = False

            async for line in response.aiter_lines():
                if _time.time() - start > timeout:
                    break

                if not line.startswith("data: "):
                    continue

                event = parse_typed_event(line[6:])
                props = event.properties

                sid = props.get("sessionID")
                if sid not in (None, "", self.id):
                    continue
                if events is not None:
                    events.append(event)

                if event.type in ("session.next.prompted", "session.prompted"):
                    our_prompt_seen = True
                elif sid == self.id:
                    our_prompt_seen = True

                if (
                    event.type
                    in (
                        "session.next.step.ended",
                        "session.execution.succeeded",
                        "session.execution.failed",
                    )
                    and our_prompt_seen
                ):
                    await asyncio.sleep(0.2)
                    break

            if not our_prompt_seen:
                return None

            ctx = await self._client.v2_session_context(self.id)
            messages: list[Any] = ctx.get("data", []) if isinstance(ctx, dict) else ctx

            for msg in reversed(messages):
                if isinstance(msg, dict) and msg.get("type") == "assistant":
                    parts_list: list[dict[str, Any]] = []
                    for p in msg.get("content", []):
                        ptype = p.get("type", "")
                        if ptype in ("text", "reasoning", "tool"):
                            parts_list.append({"type": ptype, "text": p.get("text", "")})

                    return cast(SessionMessage, {
                        "id": msg.get("id", ""),
                        "type": "assistant",
                        "content": parts_list,
                        "model": msg.get("model"),
                        "time": msg.get("time", {}),
                    })

            return None

        except Exception:
            return None

    async def prompt(
        self,
        text: str,
        *,
        files: list[dict[str, Any]] | None = None,
        agents: list[dict[str, Any]] | None = None,
        references: list[dict[str, Any]] | None = None,
        model: dict[str, str] | None = None,
        format: dict[str, Any] | None = None,
        wait: bool = True,
        poll_interval: float = 0.5,
        poll_timeout: float = 600.0,
        collect: bool = False,
    ) -> OpencodeResponse | SessionMessage:
        # SSE path works on both v1 and v2 servers.
        if wait and model is None and format is None:
            events: list[StreamEvent] = []
            v2_result = await self._prompt_v2(
                text,
                files=files,
                agents=agents,
                references=references,
                timeout=poll_timeout,
                events=events if collect else None,
            )
            if v2_result is not None:
                if collect:
                    return OpencodeResponse(
                        text=_extract_text(v2_result), events=events
                    )
                return v2_result

        if model and is_v2_client(self._client):
            await self.use_model(model)

        # Fall back to V1
        parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
        body: dict[str, Any] = {"parts": parts}
        if model:
            body["model"] = model
        if format:
            body["format"] = format

        result = await self._client.session_send(self.id, body)

        parts_list = (
            result.parts if isinstance(result, V1SessionResponse) else result.get("parts", [])
        )
        info = result.info if isinstance(result, V1SessionResponse) else result.get("info", {})
        structured = getattr(result, "structured", None) or info.get("structured")
        text_parts: list[dict[str, Any]] = []
        for p in parts_list:
            ptype = p.get("type", "")
            if ptype in ("text", "reasoning", "tool"):
                text_parts.append(
                    {"type": ptype, "text": p.get("text", "")}
                )
        msg: dict[str, Any] = {
            "id": info.get("id", ""),
            "type": "assistant",
            "content": text_parts,
            "model": info.get("model"),
            "time": info.get("time", {}),
        }
        if structured is not None:
            msg["structured"] = structured
        result_msg = cast(SessionMessage, msg)
        if collect:
            return OpencodeResponse(text=_extract_text(result_msg))
        return result_msg

    async def ask(
        self,
        text: str,
        *,
        files: list[dict[str, Any]] | None = None,
        model: dict[str, str] | None = None,
        format: dict[str, Any] | None = None,
        max_tool_rounds: int = 25,
        tool_executor: ToolExecutor | None = None,
        quiet: bool = False,
        collect: bool = False,
    ) -> OpencodeResponse | SessionMessage:
        if tool_executor is None:
            tool_executor = ToolExecutor()

        if model and is_v2_client(self._client):
            await self.use_model(model)

        if is_v2_client(self._client):
            from opencode._v2 import async_v2_ask

            def decide(action: str, payload: dict[str, Any]) -> str:
                permit = tool_executor.permission_for(action)
                if permit == "deny":
                    return "reject"
                if permit == "ask":
                    return (
                        "once"
                        if tool_executor.confirm_tool(action, payload)
                        else "reject"
                    )
                return "once"

            message, events = await async_v2_ask(self._client, self.id, text, decide)
            result_msg = cast(SessionMessage, message)
            if collect:
                return OpencodeResponse(text=_extract_text(result_msg), events=events)
            return result_msg

        parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
        if files:
            parts.extend(files)

        for _round in range(max_tool_rounds):
            body: dict[str, Any] = {"parts": parts}
            if model:
                body["model"] = model
            if format:
                body["format"] = format

            result = await self._client.session_send(self.id, body)
            if not isinstance(result, V1SessionResponse) and not isinstance(result, dict):
                early_msg = cast(SessionMessage, result)
                if collect:
                    return OpencodeResponse(text=_extract_text(early_msg))
                return early_msg

            parts_list = (
                result.parts if isinstance(result, V1SessionResponse) else result.get("parts", [])
            )
            info = result.info if isinstance(result, V1SessionResponse) else result.get("info", {})

            tool_uses = [p for p in parts_list if p.get("type") == "tool-use"]
            if tool_uses:
                self._auto_confirmed = True
                results: list[dict[str, Any]] = []
                for tu in tool_uses:
                    tool_name = tu.get("tool", {}).get("name", "")
                    tool_input = tu.get("tool", {}).get("input", {})
                    tool_id = tu.get("toolUseID", "")
                    if not quiet:
                        print(f"\033[33m[Tool] {tool_name}\033[0m")
                    output = tool_executor.execute(tool_name, tool_input)
                    results.append(
                        {
                            "type": "tool-result",
                            "toolUseID": tool_id,
                            "tool": {"name": tool_name},
                            "output": output,
                        }
                    )

                parts = results
                continue

            if not self._auto_confirmed:
                self._auto_confirmed = True
                parts = [
                    {
                        "type": "text",
                        "text": "Exit plan mode and proceed. Use tools as needed.",
                    }
                ]
                continue

            text_parts: list[dict[str, Any]] = []
            for p in parts_list:
                ptype = p.get("type", "")
                if ptype in ("text", "reasoning", "tool"):
                    text_parts.append(
                        {"type": ptype, "text": p.get("text", "")}
                    )
            msg: dict[str, Any] = {
                "id": info.get("id", ""),
                "type": "assistant",
                "content": text_parts,
                "model": info.get("model"),
                "time": info.get("time", {}),
            }
            structured = getattr(result, "structured", None) or info.get("structured")
            if structured is not None:
                msg["structured"] = structured
            result_msg = cast(SessionMessage, msg)
            if collect:
                return OpencodeResponse(text=_extract_text(result_msg))
            return result_msg

        raise RuntimeError(f"Tool loop exceeded {max_tool_rounds} rounds")

    async def use_model(
        self,
        model: str | dict[str, str],
        *,
        wait_for_discovery: bool = True,
        timeout: float = 15.0,
    ) -> dict[str, str]:
        """Async version of :meth:`Session.use_model`."""
        is_v2 = is_v2_client(self._client)
        if is_v2 and wait_for_discovery:
            ref = await async_wait_for_model(self._client, model, timeout=timeout)
        else:
            ref = to_model_ref(model)
        if is_v2:
            await cast(AsyncV2Client, self._client).v2_api_session_switch_model(
                self.id, {"model": to_v2_model(ref)}
            )
        else:
            await self._client.session_update(self.id, model=to_v1_model(ref))
        return ref

    async def messages(self, **kwargs: Any) -> Any:
        return await self._client.v2_session_messages(self.id, **kwargs)

    async def context(self, **kwargs: Any) -> list[SessionMessage]:
        ctx = await self._client.v2_session_context(self.id, **kwargs)
        messages = ctx.get("data", []) if isinstance(ctx, dict) else ctx
        return cast("list[SessionMessage]", messages)

    async def delete_message(self, message_id: str, **kwargs: Any) -> Any:
        return await self._client.session_delete_message(self.id, message_id, **kwargs)

    async def compact(self) -> Any:
        return await self._client.v2_session_compact(self.id)

    async def abort(self) -> Any:
        return await self._client.session_abort(self.id)

    async def fork(self, **kwargs: Any) -> Any:
        return await self._client.session_fork(self.id, **kwargs)

    async def diff(self) -> Any:
        return await self._client.session_diff(self.id)

    async def todo(self) -> Any:
        return await self._client.session_todo(self.id)
