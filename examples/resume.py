#!/usr/bin/env python3
"""Resume a conversation in a new process using its saved session id.

First run creates a session and remembers a name:

    python examples/resume.py

Next run continues the same conversation, even after a server restart:

    python examples/resume.py "What is my name?"

Delete ``examples/resume.session.id`` to start over.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from opencode import Opencode

SESSION_FILE = Path(__file__).with_suffix(".session.id")
DEFAULT_PROMPT = "My name is Alice. Remember it."


def reply_text(message: dict[str, Any]) -> str:
    return "\n".join(
        part.get("text", "") for part in message.get("content", []) if part.get("type") == "text"
    )


def main() -> None:
    prompt = " ".join(sys.argv[1:]) or DEFAULT_PROMPT
    with Opencode() as ai:
        if SESSION_FILE.exists() and prompt != DEFAULT_PROMPT:
            session = ai.resume(SESSION_FILE.read_text().strip())
            print(f"Resumed session {session.id}")
        else:
            session = ai.create_session(
                agent="build", model={"providerID": "opencode", "id": "big-pickle"}
            )
            SESSION_FILE.write_text(session.id)
            print(f"Created session {session.id}")

        print("Assistant:", reply_text(session.prompt(prompt)))


if __name__ == "__main__":
    main()
