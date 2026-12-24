#!/usr/bin/env python3
"""Tour of high-level features added in 1.3–1.6.

Runs against the free ``opencode/big-pickle`` model; no API keys required:

    python examples/features.py

Shows session resume across server restarts, export/import, usage inspection,
queue control, proactive failover and offline server startup.
"""

from __future__ import annotations

import secrets

from opencode import Opencode, OpencodeClient, Session, create_opencode_server

MODEL = {"providerID": "opencode", "id": "big-pickle"}


def show_usage(session: Session) -> None:
    usage = session.usage()
    print(f"  agent={usage.state.agent} model={usage.state.model}")
    print(f"  context estimatedTotal={usage.context.get('estimatedTotal')}")
    print(f"  signed-in limits={'yes' if usage.limits else 'no (free/local mode)'}")


def main() -> None:
    # 1. Create a session and export its transcript.
    with Opencode() as ai:
        session = ai.create_session(agent="build", model=MODEL)
        saved_id = session.id
        transcript = session.export()
        print(f"created {saved_id}, export keys: {list(transcript)}")

    # 2. New server process: resume by id, import a copy, inspect usage.
    with Opencode() as ai:
        resumed = ai.resume(saved_id)
        print(f"resumed {resumed.id}")
        show_usage(resumed)

        copy_id = f"ses_example_copy_{secrets.token_hex(4)}"
        copied = ai.import_session(transcript, session_id=copy_id)
        print(f"imported copy {copied.id}")

        # 3. Queue control + proactive failover before a prompt.
        #    limits=None here, so the model stays; near exhaustion it would switch.
        resumed.prompt(
            "Hi from examples/features.py",
            wait=False,
            delivery="steer",
            failover_model="opencode/big-pickle",
        )
        print(f"inbox items: {len(resumed.inbox_items())}")
        for item in resumed.inbox_items():
            resumed.cancel_inbox(item["id"])

    # 4. Offline server: no binary download and no model-catalog fetch.
    server = create_opencode_server(offline=True)
    client = OpencodeClient(base_url=server.url, password=server.password)
    try:
        print(f"offline server: v{client.health().version}")
    finally:
        client.close()
        server.close()


if __name__ == "__main__":
    main()
