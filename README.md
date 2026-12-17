# Opencode Python SDK

<p align="center">
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/v/opencode-py" alt="PyPI version"></a>
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/pyversions/opencode-py" alt="Python versions"></a>
  <a href="https://github.com/skislyakow/opencode-py/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/opencode-py" alt="License"></a>
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/dm/opencode-py" alt="Downloads"></a>
  <a href="https://github.com/skislyakow/opencode-py/actions/workflows/test.yml"><img src="https://github.com/skislyakow/opencode-py/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/build-hatchling-4051b5" alt="Hatchling">
  <img src="https://img.shields.io/badge/http-httpx-blue" alt="httpx">
  <img src="https://img.shields.io/badge/models-pydantic-E92063" alt="pydantic">
</p>

Python SDK for [Opencode](https://opencode.ai) — the open source AI coding agent.

```bash
pip install opencode-py
```

**Do I need Opencode pre-installed?** No. The SDK automatically downloads the
`opencode` binary for your OS (Windows/macOS/Linux, x64/arm64) on first use to
`~/.opencode/bin/`. The binary is only used internally by the SDK — it is NOT
added to PATH, NOT registered system-wide, and NOT shown in the Start Menu.

**What if I install the official Opencode later?** If you install Opencode
via `npm install -g opencode-ai` or another method, the SDK will use the
PATH version instead — no conflict.

*See [Binary management](#binary-management) for details.*

## opencode 2.x support

The SDK works with **both** opencode 1.x and 2.x. The version is detected
automatically at server startup:

| opencode | Client | Notes |
|----------|--------|-------|
| 2.x (tested with 2.2.7) | `V2Client` / `AsyncV2Client` | Basic Auth password is read from the server output, `/api/*` routes and `data` envelopes are handled automatically |
| 1.19.x (tested with 1.19.6) | `OpencodeClient` / `AsyncOpendcodeClient` | Original behavior; `1.17.x` cannot use the free tier (requires ≥1.18.0) |

```python
from opencode import Opencode

with Opencode() as ai:
    print(ai.server.is_v2)      # True for opencode 2.x
    print(ai.client.health())   # ok=True
    print(ai.ask("Hello"))
```

Direct clients can also be created explicitly:

```python
from opencode import V2Client, create_opencode_server

server = create_opencode_server()  # password captured automatically
client = V2Client(base_url=server.url, password=server.password)
```

All 58 `/api/*` operations from the spec are available as generated low-level
methods (`v2_api_*`), so v2 has full low-level coverage:

```python
with Opencode() as ai:
    location = ai.client.v2_api_location_get()
    session = ai.client.v2_api_session_create({"agent": "build"})["data"]
    ai.client.v2_api_session_get(session["id"])
```

Regenerate them after an opencode update:

```bash
python scripts/generate_v2_client.py path/to/openapi.json
```

`auto_tools=True` works on v2 too: tools are executed by the server, and
permission requests are answered according to the `ToolExecutor` policy
(`allow` → `once`, `deny` → `reject`, `ask` → confirm callback).

**Current v2 limitation:** the original v1 helper methods (files, VCS, LSP,
etc.) still target the 1.x API; use the generated `v2_api_*` equivalents on 2.x.

### Model and agent selection on v2

The v2 prompt body carries text only — `model=` in the body is ignored by the
server. Use the session switch endpoint instead; it keeps the conversation
history, which is what a failover at the session boundary needs:

```python
with Opencode() as ai:
    session = ai.create_session()
    # Accepts "provider/model", {"providerID", "modelID"} or
    # {"providerID", "id"}. Ollama models are waited for in the catalog.
    session.use_model("ollama/qwen2.5:1.5b", timeout=15)
    print(session.prompt("Hi"))

    # Failover inside a kept conversation:
    session.use_model("opencode/big-pickle")
```

`Opencode.ask(model=...)`, `Opencode.ask_stream(model=...)`,
`AsyncOpendcode` equivalents, `create_session(model=...)` and
`opencode(keep=True, model=...)` all route through the same helper. On v1,
`model=` is still sent in the request body. `V2Client.session_update(model=...)`
is a compatibility shim for `POST /api/session/{id}/model`; other fields raise
`NotImplementedError` (v2 has no `PATCH /session/{id}`).

Run `python test_live_v2.py` for a live smoke test against an installed v2
(requires a working model/provider configuration).

## CLI

After installation, the `opencode-py` command is available **system-wide** from any directory:

```bash
opencode-py "What is the capital of France?"   # one-shot prompt
echo "What is the capital of France?" | opencode-py  # via pipe
opencode-py --help                              # show all options
```

All CLI flags:

| Flag | Description |
|------|-------------|
| `prompt` (positional) | Prompt text or read from stdin |
| `--model` / `-m` | Model name (e.g. `opencode/big-pickle`) |
| `--keep` / `-k` | Keep session alive between calls |
| `--auto-tools` | Enable agentic tool execution |
| `--directory` / `-d` | Working directory |
| `--port` / `-p` | Server port (default: auto — first free port) |

You can also use `python -m opencode`:

```bash
python -m opencode "Explain dependency injection"
python -m opencode --model "opencode/big-pickle" "Hello"
```

## Client library reference

### One-shot (spawns server, asks, cleans up)

```python
from opencode import opencode

answer = opencode("What is the capital of France?")
print(answer)
```

### Context manager (recommended)

```python
from opencode import Opencode

with Opencode() as ai:
    answer = ai.ask("Explain dependency injection")
    print(answer)
```

### Streaming

```python
with Opencode() as ai:
    for chunk in ai.ask_stream("Write a Python function"):
        print(chunk, end="")
```

`ask_stream()` subscribes to the server's SSE (`/event`) endpoint, sends the
prompt, and yields each text chunk as it arrives. Reasoning blocks, user echo,
and duplicate text are automatically filtered out.

When called with `collect=True`, `ask_stream()` returns a `StreamResult`
wrapper (or `AsyncStreamResult` for async) that exposes `.events` and `.text`
after iteration:

```python
with Opencode() as ai:
    stream = ai.ask_stream("Write a function", collect=True)
    for chunk in stream:
        print(chunk, end="")
    # After consumption:
    print(stream.text)     # full response text
    print(stream.events)   # list[StreamEvent] (typed, v1 and v2)
```

`StreamEvent` normalizes both wire formats: 1.x `{type, properties}` and 2.x
`{type, data}`. Typed properties are available via `.properties`, the original
payload is kept in `.raw`, and `.canonical_type` maps v2 names to their 1.x
equivalents (e.g. `session.text.delta` → `session.next.text.delta`).

`Session.prompt()` uses the same `/event` SSE path on both v1 and v2: it sends
a non-blocking prompt and waits for a terminal step/execution event. V1
blocking prompt is used as a fallback when `model` or `format` is specified
(or when the SSE path fails).

#### Response with raw events (`collect`)

All high-level methods accept `collect=True` to return an `OpendcodeResponse`
dataclass containing both the response text and typed SSE events:

```python
from opencode import opencode

# Get text + raw events
response = opencode("Hello", collect=True)
print(response.text)       # "Hello! How can I help you?"
print(response.events)     # list[StreamEvent] received during the prompt
```

```python
from opencode import Opencode

with Opencode() as ai:
    session = ai.create_session()
    result = session.prompt("Say hi", collect=True)
    print(result.text)      # "Hi!"
    print(result.events)    # [StreamEvent, ...] — full event log
```

Works with: `Session.prompt()`, `Session.ask()`, `Opencode.ask()`,
`opencode()`, `async_opencode()`, `ask_stream(collect=True)`, and their
async counterparts.

#### Typed stream events

For advanced use, the SDK exposes the full SSE event stream as typed Pydantic
models via `parse_stream_event()`:

```python
from opencode._stream_events import (
    MessagePartDeltaProps,
    MessagePartUpdatedProps,
    MessageUpdatedProps,
    SessionStatusProps,
    parse_stream_event,
)

with Opencode() as ai:
    session = ai.create_session()
    response = ai.client.event_subscribe()  # raw SSE stream
    ai.client.session_send(session.id, {"parts": [{"type": "text", "text": "Hi"}]})

    for line in response.iter_lines():
        if not line.startswith("data: "):
            continue
        event = parse_stream_event(line[6:])
        props = event.properties

        # Skip events for other sessions
        if props.get("sessionID") not in (None, session.id):
            continue

        if event.type == "message.part.delta":
            p = MessagePartDeltaProps.model_construct(**props)
            print(p.delta, end="")  # typed access to .delta, .partID, etc.

        elif event.type == "session.status":
            p = SessionStatusProps.model_construct(**props)
            if p.status.get("type") == "idle":
                break
```

This works for all ~75 event types: `message.updated`, `session.status`,
`session.next.text.delta`, `permission.asked`, `question.asked`, `file.edited`,
and more.

> **Note**: The example above uses the V1 blocking prompt (`session_send`).
> `Session.prompt()` instead subscribes to `/event` first and waits for a
> terminal step/execution event; both `session.next.*` (1.x) and
> `session.*` (2.x) names are accepted.

Use `parse_typed_event()` for automatic property validation. See
[`live_stream_events.py`](#interactive-dialog) for a complete demo.

For TUI panels, `iter_tool_events()` reduces a mixed event log to just tool
calls and their results (both `session.tool.*` and `session.next.tool.*`):

```python
from opencode import ToolCallEvent, iter_tool_events

for item in iter_tool_events(response.events):
    if isinstance(item, ToolCallEvent):
        print("call", item.call_id, item.tool, item.input)
    else:
        print("result", item.call_id, item.output or item.error)
```

### Conversations

```python
with Opencode() as ai:
    session = ai.create_session()
    msg1 = session.prompt("Suggest a project name")
    print(f"AI: {msg1}")
    msg2 = session.prompt("Now write a tagline for it")
    print(f"AI: {msg2}")
```

`Session.prompt()` uses a non-blocking prompt + SSE subscription on both
versions. It falls back to the blocking endpoint when `model` or `format` is
specified (e.g. structured output) or when the SSE path fails.

### Session methods

Every `Session` object provides additional methods:

```python
with Opencode() as ai:
    session = ai.create_session()
    session.prompt("Hello")

    # Get conversation history
    ctx = session.context()        # list of all messages
    msgs = session.messages()      # paginated message list

    # Control
    session.abort()                # abort current generation
    session.delete_message("msg_xxx")  # permanently remove a message
    session.compact()              # compact conversation
    session.fork()                 # fork into new session

    # Inspect
    session.diff()                 # file changes made by AI
    session.todo()                 # remaining TODOs
```

Message deletion is permanent — the message and its parts are removed without reverting file changes. To undo changes made by a message, use `session.revert()` instead (or `session.fork()` to branch).

### Multi-turn (keep mode)

Reuses server and session across calls:

```python
from opencode import opencode

r1 = opencode("My name is Alice", keep=True)
r2 = opencode("What's my name?", keep=True)   # remembers conversation
r3 = opencode("That's all", keep=False)        # closes server

# Also accepts: model, format, port, directory, config, agent
```

### Auto-tools (agentic tool execution)

```python
r = opencode("Create a file called hello.txt", auto_tools=True)
```

Available tools: `bash`, `write`, `edit`, `read`, `glob`, `grep`.

By default `bash` asks for permission in the console, all others run without prompting.

Custom permissions via `Session.ask()`:

```python
from opencode import Opencode, ToolExecutor

with Opencode() as ai:
    session = ai.create_session()
    msg = session.ask(
        "Write test.py with print('hello')",
        tool_executor=ToolExecutor(
            permissions={"write": "allow"},
            workdir="/path/to/sandbox",      # restrict file operations
        ),
        max_tool_rounds=25,                    # safety limit
        quiet=True,                            # suppress tool logs
    )
```

The first AI response in `ask()` enters plan mode — the SDK auto-confirms with
`"Exit plan mode and proceed"` to make the model execute tools immediately.

### Low-level client (any endpoint)

```python
with Opencode() as ai:
    content = ai.client.file_read("src/main.py")
    diff = ai.client.vcs_diff("HEAD~3")
    config = ai.client.config_get()
    session = ai.client.session_create()
    ai.client.v2_session_prompt(session.id, {"text": "Hello"})
```

All client methods return typed Pydantic models — IDE autocomplete,
`.model_dump()`, `.model_dump_json()`.

#### Connecting to an existing server

Skip subprocess management by pointing at a running `opencode serve`:

```python
from opencode import OpencodeClient

client = OpencodeClient(base_url="http://127.0.0.1:4096", directory=".")
health = client.health()
```

```python
from opencode import AsyncOpendcodeClient

async with AsyncOpendcodeClient(base_url="http://127.0.0.1:4096") as client:
    health = await client.health()
```

#### Cloning a client

```python
client2 = client.copy(base_url="http://other:4096", timeout=60.0)

# Or via with_options:
faster = client.with_options(timeout=10.0, max_retries=0)
```

#### Raw HTTP response

Wraps any client method to also return the raw `httpx.Response`:

```python
from opencode import RawResponse

with client.with_raw_response:
    raw: RawResponse = client.health()

raw.status_code              # 200
raw.headers                  # httpx.Headers
raw.content                  # bytes
raw.parsed                   # HealthResponse (typed model)
raw.response                 # httpx.Response (full)
```

The context manager resets automatically after one call. Works with every
client method (sync and async). See `live_raw.py` for a full demo.

### Retry & error handling

Typed exception hierarchy. All errors are importable from `opencode`:

```python
from opencode import OpencodeClient, RateLimitError, InternalServerError

client = OpencodeClient(max_retries=3)  # exponential backoff with jitter

try:
    health = client.health()
    print(health.version)
except RateLimitError:
    print("too many requests — retried but failed")
except InternalServerError:
    print("server error")
```

Full error class hierarchy:

| Class | HTTP status | When raised |
|-------|-------------|-------------|
| `OpencodeError` | — | Base for all SDK errors |
| `APIConnectionError` | — | Network / connection failure |
| `APITimeoutError` | — | Request timed out |
| `APIResponseValidationError` | — | Response doesn't match schema |
| `APIStatusError` | 4xx/5xx | Base for HTTP error responses |
| `BadRequestError` | 400 | Malformed request |
| `AuthenticationError` | 401 | Invalid or missing API key |
| `PermissionDeniedError` | 403 | Access denied |
| `NotFoundError` | 404 | Resource not found |
| `ConflictError` | 409 | Resource conflict |
| `UnprocessableEntityError` | 422 | Validation error in request body |
| `RateLimitError` | 429 | Rate limit exceeded |
| `InternalServerError` | 500+ | Server-side error |
| `BinaryNotFoundError` | — | `opencode` binary not on PATH |
| `ServerStartupTimeoutError` | — | Server didn't start in time |

Retry policy: 408, 409, 429, 5xx and timeouts are retried with exponential
backoff + jitter. `Retry-After` and `retry-after-ms` headers are respected.

### Structured output

```python
with Opencode(model="anthropic/claude-sonnet-4") as ai:
    result = ai.ask(
        "Generate a user profile",
        format={
            "type": "json_schema",
            "schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "age": {"type": "integer"},
                },
                "required": ["name", "age"],
            },
        },
    )
    # result is a JSON string matching the schema
```

Works with `opencode()`, `async_opencode()`, `Session.prompt()`, and `Session.ask()`.

Requires a model that supports `tool_choice="required"` (Claude, GPT-4).
The free `opencode/big-pickle` (DeepSeek) does NOT support this.

### Debug logging

```bash
# Linux / macOS (bash/zsh)
OPENCODE_LOG=debug python my_script.py

# Windows (PowerShell)
$env:OPENCODE_LOG="debug"; python my_script.py

# Windows (cmd)
set OPENCODE_LOG=debug && python my_script.py
```

Shows all HTTP requests/responses with timing.

### Web UI (zero dependencies)

```bash
python web/server.py
# → open http://127.0.0.1:3000
```

Built-in HTTP server + proxy to `opencode serve` — no extra dependencies.

### Interactive dialog

```bash
python live.py            # sync multi-turn dialog
python live_async.py      # async multi-turn dialog
python live_streaming.py  # streaming dialog (reuse session)
python live_raw.py        # with_raw_response demo (7 scenarios)
python live_stream_events.py "Your prompt"  # typed SSE event inspection
python demo.py            # full API coverage test (38 endpoints)
```

All scripts clean up the server on exit via `atexit`.

### ToolExecutor reference

```python
from opencode import ToolExecutor

# Default permissions:
#   bash → "ask"   (prompts in console)
#   write → "allow"
#   edit  → "allow"
#   read  → "allow"
#   glob  → "allow"
#   grep  → "allow"

executor = ToolExecutor(
    permissions={
        "bash": "allow",      # always allow
        "write": "deny",       # always deny
        "grep": "ask",         # ask each time
    },
    workdir="/path/to/sandbox",  # restrict file operations here
    confirm=lambda name, inp: name != "bash",  # custom confirm function
)

# Use with Session.ask():
session.ask("Create a project", tool_executor=executor)
```

### Binary management

When `opencode` is not on PATH, the SDK auto-downloads it to
`~/.opencode/bin/opencode`.

Resolution order:
1. `PATH` — `shutil.which("opencode")`
2. `~/.opencode/bin/opencode` — previously downloaded copy
3. GitHub releases — download for current platform

Supported platforms: `win32-x64`, `win32-arm64`, `darwin-x64`, `darwin-arm64`,
`linux-x64`, `linux-arm64`.

Override the binary path directly:

```python
with Opencode(opencode_binary="/custom/path/opencode") as ai:
    ...
```

### OpencodeServer (low-level server control)

```python
from opencode import OpencodeServer, create_opencode_server

server = create_opencode_server(
    port=4096,
    hostname="127.0.0.1",
    timeout=30.0,
    config={"model": "opencode/big-pickle"},
    opencode_binary="/path/to/opencode",
)
print(server.url)  # "http://127.0.0.1:4096"

# Later:
server.close()  # kills the subprocess
```

## Configuration reference

All parameters for `Opendcode()` / `AsyncOpendcode()`:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `model` | `None` | Model name, e.g. `"opencode/big-pickle"` or `"provider/model"` |
| `hostname` | `"127.0.0.1"` | Bind address for the server |
| `port` | `None` (auto) | Port for the server; `None` picks first free port |
| `directory` | `None` | Working directory passed to all API calls |
| `workspace` | `None` | Workspace directory for the session |
| `server_timeout` | `30.0` | Seconds to wait for server startup |
| `client_timeout` | `300.0` | Seconds before HTTP request timeout |
| `config` | `None` | Server config dict (see opencode docs) |
| `opencode_binary` | `None` | Path to opencode binary (auto-downloaded if not set) |

All parameters are keyword-only.

## Async API

### Basic

```python
import asyncio
from opencode import AsyncOpendcode

async def main():
    async with AsyncOpendcode() as ai:
        answer = await ai.ask("Explain async/await in Python")
        print(answer)

asyncio.run(main())
```

### Async streaming

```python
async with AsyncOpendcode() as ai:
    async for chunk in ai.ask_stream("Write a poem"):
        print(chunk, end="")
```

Async streaming also supports `collect`:

```python
async with AsyncOpendcode() as ai:
    stream = ai.ask_stream("Write a poem", collect=True)
    async for chunk in stream:
        print(chunk, end="")
    print(stream.events)  # list[StreamEvent] (typed)
    print(stream.text)    # full response text
```

### Async conversations

```python
async with AsyncOpendcode() as ai:
    session = await ai.create_session()
    msg1 = await session.prompt("Suggest a project name")
    msg2 = await session.prompt("Now write a tagline for it")
```

### Async low-level client

```python
from opencode import AsyncOpendcodeClient

async with AsyncOpendcodeClient() as client:
    health = await client.health()
    print(health.version)  # typed Pydantic model
```

### Async convenience function

```python
from opencode import async_opencode

result = await async_opencode("Hello", keep=True)
result2 = await async_opencode("Still there?", keep=True)
result3 = await async_opencode("Bye")

# Also accepts: model, format, port, directory, config, agent, auto_tools
```

## Key types

### OpencodeResponse

```python
from opencode import OpencodeResponse

response = session.prompt("Hello", collect=True)
# response.text    -> str              (extracted response text)
# response.events  -> list[StreamEvent]  (typed; .raw holds original JSON)
```

Returned by `Session.prompt()`, `Session.ask()`, `Opencode.ask()`,
`opencode()`, `async_opencode()`, and their async counterparts when
`collect=True`.

### StreamResult / AsyncStreamResult

```python
from opencode import StreamResult, AsyncStreamResult

stream = ai.ask_stream("Hello", collect=True)
# for chunk in stream:    — iterate text chunks
# stream.events           -> list[StreamEvent]  (after iteration)
# stream.text             -> str                (full response text)
```

`StreamResult` (sync) and `AsyncStreamResult` (async) wrap the
`ask_stream(collect=True)` iteration, collecting all SSE events for
later inspection.

### Pydantic response models

```python
from opencode._response_models import HealthResponse, SessionResponse, FileContentResponse

# These are Pydantic BaseModel classes with:
#   .model_dump() -> dict
#   .model_dump_json() -> str
#   .model_validate(dict) -> classmethod
```

## Development

```bash
# Install in editable mode
pip install -e ".[dev]"

# Run tests
pytest

# Lint & typecheck
ruff check src/
mypy src/

# Build
python -m build --wheel
```
