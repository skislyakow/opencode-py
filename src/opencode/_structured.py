"""Client-side structured output for the v2 API (which has no ``format=``)."""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from opencode._errors import OpencodeError
from opencode._response_models import OpencodeResponse

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL | re.IGNORECASE)


class StructuredOutputError(OpencodeError):
    """The model did not produce JSON matching the requested Pydantic schema."""

    def __init__(
        self,
        message: str,
        *,
        raw_response: str = "",
        validation_error: Exception | None = None,
    ):
        self.raw_response = raw_response
        self.validation_error = validation_error
        super().__init__(message, body=raw_response)


def extract_json(text: str) -> str:
    """Strip markdown fences and surrounding text, returning the JSON payload."""
    cleaned = text.strip()
    fenced = _FENCE.match(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            return cleaned[start : end + 1]
    return cleaned


def parse_structured(raw: str, response_model: type[T]) -> T:
    """Validate *raw* against *response_model* or raise :class:`StructuredOutputError`."""
    try:
        return response_model.model_validate_json(extract_json(raw))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise StructuredOutputError(
            f"Structured output validation failed: {exc}",
            raw_response=raw,
            validation_error=exc,
        ) from exc


def structured_prompt(prompt: str, schema: dict[str, Any]) -> str:
    """Append a strict JSON-only instruction with the model's JSON Schema."""
    return (
        f"{prompt}\n\n"
        "Respond with ONLY a valid JSON object that strictly conforms to this JSON Schema. "
        "Do not include explanations, markdown code fences, or any extra text.\n"
        f"JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
    )


def correction_prompt(error: StructuredOutputError, schema: dict[str, Any]) -> str:
    """Ask the model to fix the last invalid JSON response."""
    detail = str(error.validation_error or error)
    return (
        "Your previous response could not be validated. "
        f"Error: {detail}\n"
        "Return ONLY corrected, valid JSON matching the schema below, "
        "without explanations or markdown fences.\n"
        f"JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
    )


def reply_text(reply: Any) -> str:
    """Extract assistant text from a ``Session.prompt()`` result."""
    if isinstance(reply, OpencodeResponse):
        return reply.text
    if isinstance(reply, dict) and reply.get("type") == "assistant":
        parts = reply.get("content") or []
        return "\n".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(reply)
