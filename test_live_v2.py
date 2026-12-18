"""Live smoke test against an installed opencode 2.x.

Requires `opencode` v2 on PATH and a working model/provider configuration.
Run manually: python test_live_v2.py
"""

from __future__ import annotations

import asyncio

from opencode import AsyncOpendcode, Opencode, OpencodeClient

checks: list[str] = []


def check(label: str, fn: object) -> None:
    try:
        result = fn()  # type: ignore[operator]
        checks.append(f"[OK]   {label}: {str(result)[:120]}")
    except Exception as exc:
        checks.append(f"[FAIL] {label}: {type(exc).__name__}: {exc}")


def main() -> None:
    with Opencode(server_timeout=30, client_timeout=120) as ai:
        check("server password generated", lambda: bool(ai.server.password))
        check("client is OpencodeClient", lambda: isinstance(ai.client, OpencodeClient))
        check("health", lambda: ai.client.health())
        check("session create", lambda: ai.client.session_create().id)
        check("ask", lambda: ai.ask("Reply with just: OK"))
        check("multi-turn", lambda: ai.ask("What is 2+2? One number."))
        session = ai.create_session()
        check(
            "streaming",
            lambda: "".join(ai.ask_stream("Reply with just: STREAM", session=session)),
        )
        check("collect", lambda: ai.ask("Reply with just: COLLECT", collect=True).text)
        check(
            "auto_tools (server-side bash)",
            lambda: ai.ask(
                "Run the bash command `echo LIVE_V2` and report its output.",
                auto_tools=True,
            )[:120],
        )

    async def async_checks() -> None:
        async with AsyncOpendcode(client_timeout=120) as ai:
            checks.append(f"[OK]   async ask: {await ai.ask('Reply with just: ASYNC')}")

    asyncio.run(async_checks())

    print("\n".join(checks))
    if any(line.startswith("[FAIL]") for line in checks):
        raise SystemExit(1)
    print("opencode v2 SDK is working correctly!")


if __name__ == "__main__":
    main()
