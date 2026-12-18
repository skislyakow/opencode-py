#!/usr/bin/env python3
"""Compare SSE and polling latency for a v2 session prompt.

Both paths send the same prompt to a fresh session against a real
``opencode serve``. For each run we measure:

* ``first`` — time until assistant text becomes visible (first ``session.text.delta``
  for SSE, first context response containing text for polling);
* ``total`` — time until the final reply is available.

Usage::

    python scripts/bench-poll-vs-sse.py --runs 5
    python scripts/bench-poll-vs-sse.py --runs 5 --json /tmp/bench.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

from opencode import OpencodeClient, Session, create_opencode_server
from opencode._stream_events import StreamEvent

PROMPT = "Reply with exactly: OK"
DEFAULT_MODEL = "opencode/big-pickle"


def _reply_text(messages: list[dict[str, Any]], prompt_id: str) -> str:
    """Assistant text parts produced after the given prompt message."""
    ids = [m.get("id") for m in messages]
    start = ids.index(prompt_id) + 1 if prompt_id in ids else 0
    parts = [
        p.get("text", "")
        for m in messages[start:]
        if m.get("type") == "assistant"
        for p in m.get("content", [])
        if p.get("type") == "text"
    ]
    return "\n".join(parts)


def _new_session(client: OpencodeClient, model: str) -> str:
    return client.session_create(model=model, agent="build").id or ""


def _run_sse(client: OpencodeClient, session_id: str) -> tuple[float, float]:
    first = 0.0
    started = time.perf_counter()

    def on_event(event: StreamEvent) -> None:
        nonlocal first
        if not first and event.type == "session.text.delta":
            first = time.perf_counter() - started

    reply = Session(client, session_id).prompt(PROMPT, on_event=on_event, quiet=True)
    total = time.perf_counter() - started
    if not _reply_text([reply], ""):
        raise RuntimeError("SSE run produced no assistant text")
    return first or total, total


def _run_poll(client: OpencodeClient, session_id: str, interval: float) -> tuple[float, float]:
    started = time.perf_counter()
    prompt_id = client.session_prompt(session_id, PROMPT).id or ""
    deadline = started + 180.0
    first = 0.0
    text = ""
    text_previous = ""
    stable = 0
    while time.perf_counter() < deadline:
        text = _reply_text(client.session_context(session_id), prompt_id)
        elapsed = time.perf_counter() - started
        if text and not first:
            first = elapsed
        stable = stable + 1 if text and text == text_previous else 0
        if stable >= 3:
            return first, elapsed
        text_previous = text
        time.sleep(interval)
    raise RuntimeError("Polling run did not settle within 180s")


def _summary(rows: list[tuple[float, float]]) -> dict[str, float]:
    return {
        "first_median": statistics.median(r[0] for r in rows),
        "total_median": statistics.median(r[1] for r in rows),
        "total_mean": statistics.mean(r[1] for r in rows),
        "total_min": min(r[1] for r in rows),
        "total_max": max(r[1] for r in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5, help="runs per method (default: 5)")
    parser.add_argument("--interval", type=float, default=0.1, help="poll interval in seconds")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="model as provider/id")
    parser.add_argument("--json", type=Path, help="write raw measurements to this file")
    args = parser.parse_args()

    server = create_opencode_server()
    client = OpencodeClient(base_url=server.url, password=server.password)
    results: dict[str, list[tuple[float, float]]] = {"sse": [], "poll": []}
    print(f"model={args.model} prompt={PROMPT!r} runs={args.runs} interval={args.interval}s")
    print(f"server={server.url} version={client.health().version}")
    try:
        for i in range(args.runs):
            for method in ("sse", "poll") if i % 2 == 0 else ("poll", "sse"):
                session_id = _new_session(client, args.model)
                try:
                    if method == "sse":
                        row = _run_sse(client, session_id)
                    else:
                        row = _run_poll(client, session_id, args.interval)
                finally:
                    client.session_delete(session_id)
                results[method].append(row)
                print(f"  {i + 1}/{args.runs} {method:4} first={row[0]:.2f}s total={row[1]:.2f}s")
    finally:
        client.close()
        server.close()

    sse, poll = _summary(results["sse"]), _summary(results["poll"])
    print("\n                    first(s)   total(s)   mean(s)   min(s)   max(s)")
    for name, s in (("SSE", sse), ("polling", poll)):
        print(
            f"  {name:9}       {s['first_median']:8.2f}   {s['total_median']:8.2f}"
            f"   {s['total_mean']:8.2f}   {s['total_min']:7.2f}   {s['total_max']:7.2f}"
        )
    diff = poll["total_median"] - sse["total_median"]
    pct = diff / sse["total_median"] * 100
    print(f"\nmedian total difference (polling - SSE): {diff:+.2f}s ({pct:+.1f}%)")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n")
        print(f"raw measurements: {args.json}")


if __name__ == "__main__":
    main()
