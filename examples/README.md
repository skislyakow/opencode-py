# Examples

Live scripts and demos live here instead of cluttering the repository root.
They require an installed `opencode-py` and a working OpenCode 2.x server /
model configuration.

```bash
# From the repository root, after `pip install -e ".[dev]"`:
python examples/demo.py                     # quick tour of the v2 API (12 steps)
python examples/resume.py                   # save a session id, resume in the next run
python examples/features.py                 # 1.3–1.6 features: resume, export/import, usage, failover, offline
python examples/structured.py               # client-side structured output with Pydantic
python examples/workflow_demo.py            # Planner -> Coder -> Reviewer loop in a temp dir
python examples/mcp_in_process.py           # transport-independent MCP bridge (no HTTP server)
python examples/live/live.py                # sync multi-turn dialog
python examples/live/live_async.py          # async multi-turn dialog
python examples/live/live_streaming.py      # streaming dialog
python examples/live/live_raw.py            # with_raw_response demo
python examples/live/live_stream_events.py "Hi"  # typed SSE inspection
python examples/live/live_ephemeral_ports.py      # automatic free-port selection
python examples/live/mcp_bridge.py          # MCP bridge loopback server registered with OpenCode
python examples/live/test_live.py           # live endpoint checks (38 checks)
python examples/live/test_live_v2.py        # v2 API smoke test
python examples/live/test_all.py            # run unit + selected live checks
```

## Where to look for a feature

| Feature | Example / docs |
|---|---|
| Basic v2 client, sessions, files, VCS | `examples/demo.py`, `examples/live/test_live.py` |
| Multi-turn in one process (`keep=True`) | `examples/live/live.py`, `examples/live/live_async.py` |
| SSE streaming, typed events, `collect=True` | `examples/live/live_streaming.py`, `examples/live/live_stream_events.py` |
| Resume a session by id (across restarts) | `examples/resume.py`, README «Resuming a session» |
| Structured output (`prompt_structured` / `ask_structured`) | `examples/structured.py`, README «Structured output» |
| Deterministic development workflow | `examples/workflow_demo.py`, README «Workflows» |
| Export/import, usage, inbox steer/cancel, proactive failover, offline | `examples/features.py`, README «Queue control and proactive failover» |
| Python callables as MCP tools | `examples/mcp_in_process.py`, `examples/live/mcp_bridge.py` |
| Web UI (browser chat on v2 + SSE) | `python web/server.py` → `http://127.0.0.1:3000` |

`examples/mcp_in_process.py` uses neutral names and standard MCP JSON-RPC —
no application-specific protocol.
