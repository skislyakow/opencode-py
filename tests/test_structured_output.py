"""Client-side structured output (prompt_structured / ask_structured)."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest
from pydantic import BaseModel, Field, ValidationError

from opencode import (
    AsyncOpencode,
    AsyncSession,
    Opencode,
    OpencodeError,
    Session,
    StructuredOutputError,
)
from opencode._structured import extract_json


class Answer(BaseModel):
    name: str
    count: int = Field(ge=0)


def _reply(text: str) -> dict[str, Any]:
    return {"type": "assistant", "content": [{"type": "text", "text": text}]}


def _session() -> Session:
    return Session(None, "ses_1")  # type: ignore[arg-type]


def test_extract_json_handles_fences_and_surrounding_text() -> None:
    assert extract_json('{"name": "Ada", "count": 1}') == '{"name": "Ada", "count": 1}'
    assert extract_json('```json\n{"name": "Ada", "count": 1}\n```') == '{"name": "Ada", "count": 1}'
    assert extract_json('```\n{"name": "Ada", "count": 1}\n```') == '{"name": "Ada", "count": 1}'
    assert extract_json('Here you go:\n{"name": "Ada", "count": 1}\nThanks!') == '{"name": "Ada", "count": 1}'


def test_prompt_structured_clean_json() -> None:
    s = _session()
    with patch.object(s, "prompt", return_value=_reply('{"name": "Ada", "count": 3}')) as prompt:
        result = s.prompt_structured("Give an answer", Answer)
    assert result == Answer(name="Ada", count=3)
    prompt.assert_called_once()
    sent = prompt.call_args.args[0]
    assert "Give an answer" in sent
    assert "ONLY a valid JSON" in sent
    assert json.dumps(Answer.model_json_schema(), ensure_ascii=False) in sent


def test_prompt_structured_markdown_fence() -> None:
    s = _session()
    raw = '```json\n{"name": "Grace", "count": 2}\n```'
    with patch.object(s, "prompt", return_value=_reply(raw)):
        assert s.prompt_structured("Answer", Answer) == Answer(name="Grace", count=2)


def test_prompt_structured_retries_with_validation_error() -> None:
    s = _session()
    bad = _reply('{"name": "Ada", "count": -1}')
    good = _reply('```json\n{"name": "Ada", "count": 5}\n```')
    with patch.object(s, "prompt", side_effect=[bad, good]) as prompt:
        assert s.prompt_structured("Answer", Answer, max_retries=2) == Answer(name="Ada", count=5)
    assert prompt.call_count == 2
    correction = prompt.call_args_list[1].args[0]
    assert "Error:" in correction
    assert "greater than or equal to 0" in correction or "ge" in correction


def test_prompt_structured_exhausts_retries() -> None:
    s = _session()
    bad = _reply('{"name": "Ada", "count": "not-a-number"}')
    with patch.object(s, "prompt", return_value=bad) as prompt:
        with pytest.raises(StructuredOutputError) as exc_info:
            s.prompt_structured("Answer", Answer, max_retries=2)
    assert prompt.call_count == 3
    err = exc_info.value
    assert isinstance(err, OpencodeError)
    assert err.raw_response == '{"name": "Ada", "count": "not-a-number"}'
    assert isinstance(err.validation_error, ValidationError)


def test_prompt_structured_negative_retries_raises() -> None:
    s = _session()
    with pytest.raises(ValueError, match="max_retries"):
        s.prompt_structured("Answer", Answer, max_retries=-1)


def test_ask_structured_wrapper() -> None:
    ai = Opencode()
    s = _session()
    with (
        patch.object(ai, "create_session", return_value=s),
        patch.object(s, "prompt", return_value=_reply('{"name": "Ada", "count": 1}')),
    ):
        assert ai.ask_structured("Answer", Answer) == Answer(name="Ada", count=1)


@pytest.mark.asyncio
async def test_async_prompt_structured_and_ask_structured() -> None:
    async def fake_prompt(text: str, **kwargs: Any) -> dict[str, Any]:
        calls.append(text)
        return _reply('```json\n{"name": "Async", "count": 7}\n```')

    calls: list[str] = []
    s = AsyncSession(None, "ses_1")  # type: ignore[arg-type]
    ai = AsyncOpencode()
    with (
        patch.object(s, "prompt", side_effect=fake_prompt),
        patch.object(ai, "create_session", return_value=s),
    ):
        assert await s.prompt_structured("Answer", Answer) == Answer(name="Async", count=7)
        assert await ai.ask_structured("Answer", Answer) == Answer(name="Async", count=7)
    assert "ONLY a valid JSON" in calls[0]


@pytest.mark.asyncio
async def test_async_prompt_structured_exhausts_retries() -> None:
    async def fake_prompt(text: str, **kwargs: Any) -> dict[str, Any]:
        return _reply("not json at all")

    s = AsyncSession(None, "ses_1")  # type: ignore[arg-type]
    with patch.object(s, "prompt", side_effect=fake_prompt) as prompt:
        with pytest.raises(StructuredOutputError) as exc_info:
            await s.prompt_structured("Answer", Answer, max_retries=1)
    assert prompt.await_count == 2
    assert exc_info.value.raw_response == "not json at all"
