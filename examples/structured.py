#!/usr/bin/env python3
"""Client-side structured output with Pydantic.

opencode v2 has no native ``format=`` parameter, so ``prompt_structured``
appends the model's JSON Schema to the prompt, parses the reply and retries
with the validation error if needed:

    python examples/structured.py
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from opencode import Opencode, StructuredOutputError

MODEL = {"providerID": "opencode", "id": "big-pickle"}


class TaskSummary(BaseModel):
    title: str
    priority: int = Field(ge=1, le=5, description="1 = low, 5 = high")
    tags: list[str] = Field(default_factory=list)


def main() -> None:
    with Opencode() as ai:
        try:
            result = ai.ask_structured(
                "Summarize this task: fix the failing login test before the release.",
                TaskSummary,
                model=MODEL,
                max_retries=2,
            )
        except StructuredOutputError as exc:
            print(f"Structured output failed: {exc}")
            print(f"Last raw response: {exc.raw_response}")
            return
        print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
