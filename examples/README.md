# Examples

Live scripts and demos live here instead of cluttering the repository root.
They all require an installed `opencode-py` and a working OpenCode 2.x server /
model configuration.

```bash
# From the repository root, after `pip install -e ".[dev]"`:
python examples/demo.py                     # quick tour of the v2 API
python examples/resume.py                   # save a session id, resume in the next run
python examples/live/live.py                # sync multi-turn dialog
python examples/live/live_async.py          # async multi-turn dialog
python examples/live/live_streaming.py      # streaming dialog
python examples/live/live_raw.py            # with_raw_response demo
python examples/live/live_stream_events.py "Hi"  # typed SSE inspection
python examples/live/test_live.py           # live endpoint checks
python examples/live/test_live_v2.py        # v2 smoke test
python examples/live/test_all.py            # all live checks
```

`examples/mcp_in_process.py` shows the transport-independent MCP API
(`dispatch()` with any HTTP stack), and `examples/live/mcp_bridge.py` shows the
bundled loopback server registered with OpenCode. Both use neutral names and
standard MCP JSON-RPC — no application-specific protocol.
