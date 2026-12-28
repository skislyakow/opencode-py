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

## opencode 2.x only

Since 1.0.0 the SDK targets the **opencode 2.x HTTP API** (`/api/*` + HTTP Basic
auth). Version 0.9.x was the last release supporting opencode 1.x.

```python
from opencode import Opencode

with Opencode() as ai:
    print(ai.server.password)    # generated at startup
    print(ai.client.health())    # GET /api/info
    print(ai.ask("Hello"))
```

Every v2 operation is available as a typed low-level method (`session_create`,
`session_prompt`, `model_list`, `fs_list`, ...). `scripts/gen-async-client.py`
regenerates `_async_client.py` from `_client.py` after an opencode update, and
`python scripts/check-upstream.py` checks every SDK path against the server's
`/openapi.json`. `python scripts/bench-poll-vs-sse.py --runs 5` compares SSE and
polling prompt latency on a live server. All 127 stable v2 operations are covered;
`python scripts/check-upstream.py --missing` reports any uncovered upstream
operations. Runnable demos live in `examples/` — see `examples/README.md` for the
feature index.

### Model selection and failover

The v2 prompt body carries text only. Set the model when creating the session,
or switch it on an existing session without losing history:

```python
with Opencode() as ai:
    session = ai.create_session(model="ollama/qwen2.5:1.5b")
    print(session.prompt("Hi"))

    # Failover inside the same conversation:
    session.use_model("opencode/big-pickle")
```

`Opencode.ask(model=...)`, `ask_stream(model=...)`, `create_session(model=...)`,
`opencode(keep=True, model=...)` and their async counterparts use the same
helper. The 0.x names `v2_api_model_list()`, `v2_api_session_switch_model()`,
`v2_session_prompt()` and `v2_session_context()` remain as deprecated aliases.

`auto_tools=True` works as before: tools execute on the server, and permission
requests are answered according to the `ToolExecutor` policy
(`allow` → `once`, `deny` → `reject`, `ask` → confirm callback).

Run `python examples/live/test_live_v2.py` for a live smoke test against an installed v2
(requires a working model/provider configuration).

### Failover hook and session status

`Session.prompt()` / `ask()` (and their async versions) accept `on_event` — a
callback receiving every typed event of the run. It is the single place to
implement reactive failover (429/402, `session.execution.failed`) without
parsing SSE yourself. The session also accumulates a normalized state:

```python
from opencode import Opencode, SessionState, ExecutionFailure, classify_failure

def on_event(event):
    if event.type == "session.execution.failed":
        failure = classify_failure(event.properties.get("error"))
        if failure.kind in ("rate_limit", "quota"):
            failover_requested.set()

session = ai.create_session()
session.prompt("Hi", on_event=on_event)
state: SessionState = session.status()
print(state.agent, state.model, state.cost, state.last_failure)
```

`ExecutionFailure.kind` is one of `rate_limit`, `quota`, `auth`, `unavailable`,
`unknown`. OpenCode does not expose a "remaining quota" number, so the policy
stays reactive in the shell.

The same `on_event` and `tool_executor` arguments are available on
`Opencode.ask()`, `ask_stream()`, `opencode()` and all async counterparts;
`mcp_servers=` also works with the convenience functions.

### TUI-friendly permission callbacks

`ToolExecutor.confirm` may be an async callable. `AsyncSession` awaits it, so a
Textual app can show a modal dialog instead of blocking on `input()`:

```python
from opencode import AsyncOpencode, ToolExecutor

async def confirm(action, request):
    return await app.ask_permission(action, request)  # "once"/"always"/"reject" or bool

async with AsyncOpencode() as ai:
    session = await ai.create_session()
    await session.ask("Run tests", tool_executor=ToolExecutor(confirm=confirm))
```

The sync `Session` still uses `decide()`; passing an async callback there raises
a clear `TypeError`.

### In-process MCP tools

`MCPToolBridge` turns Python callables into MCP tools inside the same process —
no separate MCP server:

```python
from opencode import MCPToolBridge, Opencode

bridge = MCPToolBridge("tools")

@bridge.tool("notes.search", description="Search notes")
def search(query: str) -> str:
    return f"results for {query}"

with Opencode(mcp_servers={"tools": bridge}) as ai:
    print(ai.client.mcp_list())
    print(ai.ask("Search my notes for 'meeting'"))
```

The protocol is transport-independent: `bridge.dispatch(request)` handles a
JSON-RPC request (or a batch) without any HTTP server, so the same registry can
be embedded in FastAPI, aiohttp or another stack. Tool handlers may be `async`;
`config_overrides={"protocol": "auto", ...}` adjusts the advertised config.
The bundled loopback server is optional. See `examples/mcp_in_process.py` and
`examples/live/mcp_bridge.py`.

### Offline mode

`offline=True` refuses to download the `opencode` binary (raising
`BinaryNotFoundError` if none is installed), forces `config["update"] =
"disable"` and sets `OPENCODE_DISABLE_MODELS_FETCH=1` so the server does not
refresh its model catalog. For a strictly air-gapped setup, preinstall the
binary and pass a pre-seeded models.dev JSON file via `models_path` (or point
`models_url` at an internal mirror):

```python
with Opencode(
    offline=True,
    opencode_binary="/usr/local/bin/opencode",
    models_path="/opt/opencode/models.json",
) as ai:
    print(ai.ask("Hello"))
```

`models_path`, `models_url` and `disable_models_fetch` are also available on
`AsyncOpencode` and `create_opencode_server()`. Pass
`disable_models_fetch=False` to re-enable catalog updates explicitly.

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

### `opencode-py review` — CI code review

Reviews a git diff with an isolated `CodeReviewer` session from `opencode.workflows`:

```bash
opencode-py review                                 # uncommitted (git diff HEAD, falls back to --cached)
opencode-py review --staged                        # staged changes (git diff --cached)
opencode-py review --base origin/main              # PR/MR diff (git diff origin/main...HEAD)
opencode-py review --diff-file changes.diff        # read diff from a file
cat changes.diff | opencode-py review --diff-file - # read diff from stdin
opencode-py review --mr "https://gitlab.com/org/team/repo/-/merge_requests/42"
GITLAB_TOKEN=glpat-... opencode-py review --mr "https://gitlab.com/org/team/repo/-/merge_requests/42" --post
opencode-py review --fail-on major -f json         # machine-readable report for scripts
```

| Flag | Description |
|------|-------------|
| `--staged` | Review `git diff --cached` |
| `--base <ref>` | Review `git diff <ref>...HEAD` |
| `--diff-file <path\|->` | Read a unified diff from a file or stdin (no git needed) |
| `--mr <url>` | Review a GitLab Merge Request via REST API v4 (nested groups supported) |
| `--post` | Post the markdown report as a note on the MR (requires `--mr`) |
| `--task` / `-t` | Task / PR description for context |
| `--model` / `-m` | Reviewer model (`WorkflowConfig(reviewer_model=...)`) |
| `--directory` / `-d` | Repository directory (default: `.`) |
| `--format` / `-f` | `text` (default), `json`, `markdown` |
| `--raw` | Force raw markdown even when printing to a terminal |
| `--fail-on` | `none`, `minor`, `major`, `critical` (default: `critical`) — exit `1` on matching issues or `approved=False` |

`-f text` renders a readable terminal report with severity colors (TTY only, respects
`NO_COLOR`), wrapped descriptions, suggestions, severity counts, cost and elapsed time.
`-f markdown` stays raw Markdown when piped, redirected or used with `--post`; in an
interactive terminal it is auto-formatted like `text` unless `--raw` is passed.
Progress lines go to `stderr`, so `stdout` stays clean for `-f json` / `-f markdown`.

For `--mr`, set `GITLAB_TOKEN` (or `GL_TOKEN`) with `read_api` scope, or `api` scope
for `--post`; if unset, `glab auth token` / `glab config get token --host <host>` are
tried, then an unauthenticated request (public projects). `title` and `description`
of the MR are added to the review context. The reviewer uses `opencode/big-pickle`
by default (override with `--model`). An empty diff exits `0` without starting
OpenCode; git/API errors exit `2`.

GitHub Actions example:

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- run: pip install opencode-py
- name: AI code review
  env:
    OPENCODE_SERVER_PASSWORD: ${{ secrets.OPENCODE_SERVER_PASSWORD }}
  run: |
    opencode-py review --base origin/${{ github.base_ref }} \
      -t "${{ github.event.pull_request.title }}" \
      -f markdown --fail-on critical >> review.md
- name: Post review comment
  if: always()
  run: gh pr comment ${{ github.event.pull_request.number }} --body-file review.md
  env:
    GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

GitLab CI example:

```yaml
ai-review:
  stage: test
  image: python:3.12
  variables:
    GITLAB_TOKEN: $CI_JOB_TOKEN  # or a project/personal token with api scope
  script:
    - pip install opencode-py
    - opencode-py review --mr "$CI_MERGE_REQUEST_PROJECT_URL/-/merge_requests/$CI_MERGE_REQUEST_IID" --post --fail-on major
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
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

`ask_stream()` subscribes to the server's SSE endpoint (`GET /api/event`), sends
the prompt, and yields each `session.text.delta` chunk as it arrives. Reasoning
is not yielded.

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

`StreamEvent` exposes typed event payloads via `.properties` (the `data`
object of the v2 SSE frame) plus `.id`, `.type`, `.location` and `.created`.
Events for other sessions are ignored automatically.

`Session.prompt()` also uses the event stream internally - it sends
`POST /api/session/{id}/prompt`, follows `/api/event` until the run ends
(`session.execution.succeeded` / `interrupted`, or raises on `failed`), then
reads the reply from `GET /api/session/{id}/context`.

#### Response with raw events (`collect`)

All high-level methods accept `collect=True` to return an `OpencodeResponse`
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
from opencode.events import SessionTextDeltaProps, parse_stream_event

with Opencode() as ai:
    session = ai.create_session()
    stream = ai.client.event_subscribe()        # raw SSE stream (GET /api/event)
    ai.client.session_prompt(session.id, "Hi")  # non-blocking

    for line in stream.iter_lines():
        if not line.startswith("data:"):
            continue
        event = parse_stream_event(line[5:].strip())
        if event.session_id != session.id:     # skip other sessions
            continue
        if event.type == "session.text.delta":
            p = SessionTextDeltaProps.model_construct(**event.properties)
            print(p.delta, end="")              # typed access to .delta
        elif event.type in ("session.execution.succeeded", "session.execution.failed"):
            break
    stream.close()
```

Models exist for all ~100 v2 event types (generated from the server's
`/openapi.json`): `session.text.delta`, `session.tool.called`,
`session.execution.succeeded`, `permission.asked`, `form.created`, ...
`StreamEvent.properties` holds the event's `data` object.

Use `parse_typed_event()` for automatic property validation. See
[`examples/live/live_stream_events.py`](#interactive-dialog) for a complete demo.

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

The session's model is fixed when it is created (`Opencode(model=...)` or
`create_session(model=...)`); `session.prompt(text, model=...)` switches it
first. `wait=False` only queues the prompt and returns the user message.
`Opencode.ask(model=...)`, `ask_stream(model=...)`, `session.use_model()` and
`opencode(keep=True, model=...)` are kept as convenience APIs for failover
between providers without losing the conversation.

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
    session.abort()                # interrupt current execution
    session.compact()              # compact conversation
    session.fork()                 # fork into new session
    session.delete()               # delete the session

    # Inspect
    session.info()                 # SessionResponse (model, cost, tokens, ...)
    session.diff()                 # file changes made by AI
```

Reverting is available on the client: `session_revert_stage()`,
`session_revert_commit()`, `session_revert_clear()`.

### Multi-turn (keep mode)

Reuses server and session across calls:

```python
from opencode import opencode

r1 = opencode("My name is Alice", keep=True)
r2 = opencode("What's my name?", keep=True)   # remembers conversation
r3 = opencode("That's all", keep=False)        # closes server

# Also accepts: model, port, directory, config, agent
```

### Resuming a session

`keep=True` lives only inside one Python process. Session IDs, however, are
persisted by the opencode server, so a conversation can be continued in another
run — even after the server restarts:

```python
from pathlib import Path
from opencode import Opencode

with Opencode() as ai:
    session = ai.create_session()
    session.prompt("My name is Alice")
    Path("session.id").write_text(session.id)

# later, in another process:
with Opencode() as ai:
    session = ai.resume(Path("session.id").read_text())
    print(session.prompt("What's my name?"))
```

`AsyncOpencode.resume()` is the async counterpart; pass `model=` to switch the
model when resuming. An unknown id raises `OpencodeError`. See
`examples/resume.py` for a complete round-trip.

For moving transcripts between machines, use `session.export()` and
`ai.import_session(transcript, session_id=...)` (or the low-level
`session_export()` / `session_import()`). `session.usage()` returns a typed
`SessionUsage` with context occupancy, account limits and session state.

### Queue control and proactive failover

```python
with Opencode() as ai:
    session = ai.resume(saved_id)

    # Inspect / steer / cancel pending prompts
    for item in session.inbox_items():
        ...
    session.steer_inbox(item["id"])
    session.cancel_inbox(other_id)

    # Switch model before prompting if usage limits are near exhaustion
    usage = session.usage()
    reply = session.prompt(
        "Continue",
        delivery="steer",
        failover_model="opencode/big-pickle",
        failover_threshold=90.0,
    )
```

`failover_model=` and `delivery=` are also available on `Session.ask()`,
`Opencode.ask()`, `ask_stream()` and their async counterparts. When a Go usage
meter is `limited` or reaches `failover_threshold` percent, the session switches
to `failover_model` before sending the prompt; otherwise the current model is
kept. Reactive failover via `on_event` still works as before.

### Workflows (Planner → Coder → Reviewer)

`DevWorkflow` / `AsyncDevWorkflow` orchestrate a deterministic development loop
with structured contracts and role-specific permissions:

```python
import tempfile
from opencode import DevWorkflow, Opencode, WorkflowConfig

with tempfile.TemporaryDirectory() as root, Opencode() as ai:
    workflow = DevWorkflow(
        ai,
        directory=root,
        config=WorkflowConfig(planner_model="opencode/big-pickle", max_iterations=2),
        on_stage=lambda stage, iteration: print(stage, iteration),
    )
    result = workflow.run("Add a subtract(a, b) function to calc.py")
    print(result.approved, result.iterations, result.total_cost, result.diff)
```

- **Planner** (`CodePlanner` / `AsyncCodePlanner`) uses `ToolExecutor.read_only(directory)`
  and `prompt_structured(..., ImplementationPlan)`.
- **Coder** uses `ToolExecutor.safe_dev(directory)`; on the first iteration it gets
  the task + JSON plan, on later iterations the reviewer's blocking issues.
- **Reviewer** (`CodeReviewer` / `AsyncCodeReviewer`) inspects the diff in a fresh
  read-only session and returns `ReviewVerdict`; an empty diff short-circuits without
  an LLM call.
- `WorkflowConfig` sets per-role models, `failover_model`, `max_iterations` (follow-up
  rounds after review) and `require_non_empty_diff`. `WorkflowResult` includes the
  approved flag, plan, diff, verdict, iteration count and summed `total_cost`.

See `examples/workflow_demo.py` for a complete isolated run.

### Tools and permissions

Tools (`shell`, `write`, `edit`, `read`, ...) run **on the opencode server**.
When the server's permission rules say `ask`, it emits `permission.asked`;
`Session.prompt()` answers it with the given `tool_executor`, and rejects it
when there is none. A rejected permission ends the run.

```python
r = opencode("Create a file called hello.txt", auto_tools=True)
```

`auto_tools=True` (and `Session.ask()`) use a default `ToolExecutor`, which
asks in the console before `shell`/`bash` and allows everything else.

```python
from opencode import Opencode, ToolExecutor

with Opencode() as ai:
    session = ai.create_session(
        # optional: make the server ask before every shell command
        permissions=[{"action": "shell", "resource": "*", "effect": "ask"}],
    )
    msg = session.ask(
        "Write test.py with print('hello') and run it",
        tool_executor=ToolExecutor(permissions={"shell": "allow"}),
        quiet=True,                            # suppress tool logs
    )
```

### Low-level client (any endpoint)

```python
with Opencode() as ai:
    content = ai.client.fs_read("src/main.py")
    diff = ai.client.vcs_diff()
    models = ai.client.model_list()
    session = ai.client.session_create(model="opencode/big-pickle")
    ai.client.session_prompt(session.id, "Hello")   # non-blocking
    ai.client.session_wait(session.id)              # block until idle
    messages = ai.client.session_context(session.id)
```

All client methods target the opencode v2 API (`/api/*`) and return typed
Pydantic models — IDE autocomplete, `.model_dump()`, `.model_dump_json()`.
The `{"data": ...}` envelope is unwrapped; paginated lists
(`session_list()`, `session_messages()`) return a `PageResponse` with `.data`
and `.cursor`. The client's `directory` is sent as `location[directory]`.

#### Connecting to an existing server

Skip subprocess management by pointing at a running `opencode serve`. The v2
server requires HTTP Basic auth (user `opencode`); pass the server password or
set `OPENCODE_SERVER_PASSWORD`:

```python
from opencode import OpencodeClient

client = OpencodeClient(base_url="http://127.0.0.1:4096", password="...", directory=".")
info = client.health()   # GET /api/info -> ServerInfoResponse
```

```python
from opencode import AsyncOpencodeClient

async with AsyncOpencodeClient(base_url="http://127.0.0.1:4096", password="...") as client:
    info = await client.health()
```

`create_opencode_server()` generates a random password and exposes it as
`server.password`:

```python
from opencode import OpencodeClient, create_opencode_server

server = create_opencode_server()
client = OpencodeClient(base_url=server.url, password=server.password)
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
raw.parsed                   # ServerInfoResponse (typed model)
raw.response                 # httpx.Response (full)
```

The context manager resets automatically after one call. Works with every
client method (sync and async). See `examples/live/live_raw.py` for a full demo.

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
| `AuthenticationError` | 401 | Missing or wrong server password |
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

The opencode v2 API has no native `format=` parameter (passing it raises
`OpencodeError`), but the SDK provides **client-side structured output** with
Pydantic:

```python
from pydantic import BaseModel, Field
from opencode import Opencode, StructuredOutputError

class TaskSummary(BaseModel):
    title: str
    priority: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list)

with Opencode() as ai:
    summary = ai.ask_structured(
        "Summarize: fix the failing login test before release",
        TaskSummary,
        max_retries=2,
    )
    print(summary.priority, summary.title)
```

`Session.prompt_structured()` / `AsyncSession.prompt_structured()` (and
`Opencode.ask_structured()` / `AsyncOpencode.ask_structured()`) append the
model's JSON Schema to the prompt, strip markdown fences if present, validate
with `model_validate_json()` and retry in the same session (up to `max_retries`)
with the validation error text. When all attempts fail, `StructuredOutputError`
is raised with `.raw_response` and `.validation_error`. See
`examples/structured.py`.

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

Built-in HTTP server + proxy to `opencode serve` — no extra dependencies. The UI uses the v2 `/api/*` endpoints: the proxy injects Basic Auth and streams `/api/event` (SSE) so replies appear as they are generated. Server-side tools are auto-approved; set the model in the header field or via `?model=provider/model` (defaults to `opencode/big-pickle`).

### Interactive dialog

```bash
python examples/live/live.py            # sync multi-turn dialog
python examples/live/live_async.py      # async multi-turn dialog
python examples/live/live_streaming.py  # streaming dialog (reuse session)
python examples/live/live_raw.py        # with_raw_response demo (7 scenarios)
python examples/live/live_stream_events.py "Your prompt"  # typed SSE event inspection
python examples/demo.py            # quick tour of the v2 API
python examples/live/test_live.py       # live check of 36 non-LLM endpoints
```

All scripts clean up the server on exit via `atexit`.

### ToolExecutor reference

```python
from opencode import ToolExecutor

# Keyed by the permission action the server asks about.
# Default: shell/bash -> "ask" (console prompt), everything else -> "allow".
executor = ToolExecutor(
    permissions={
        "shell": "allow",     # always allow
        "edit": "deny",       # always reject
        "read": "ask",        # call confirm()
    },
    confirm=lambda action, request: "rm" not in " ".join(request["resources"]),
)

session.ask("Create a project", tool_executor=executor)
executor.decide({"action": "edit"})   # -> "reject"
```

#### Security presets

For unattended runs, use a deny-by-default preset instead of interactive prompts:

```python
from opencode import Opencode, ToolExecutor

# Read-only audit: local reads only; optional directory root blocks traversal
# and .env / *.pem / *.key / ~/.ssh/* files.
with Opencode() as ai:
    ai.ask("Review README.md", tool_executor=ToolExecutor.read_only("/workspace/project"))

# Development inside /workspace/project: reads and edits stay in the directory,
# shell allows only pytest / ruff / mypy / python -m pytest / git status|diff|log
# / ls / dir, with operator chains and dangerous commands rejected.
with Opencode() as ai:
    ai.ask("Fix failing tests", tool_executor=ToolExecutor.safe_dev("/workspace/project"))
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

All parameters for `Opencode()` / `AsyncOpencode()`:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `model` | `None` | Model name, e.g. `"opencode/big-pickle"` or `"provider/model"` |
| `hostname` | `"127.0.0.1"` | Bind address for the server |
| `port` | `None` (auto) | Port for the server; `None` picks first free port |
| `directory` | `None` | Working directory (session `location` and `location[directory]` on all API calls) |
| `server_timeout` | `30.0` | Seconds to wait for server startup |
| `client_timeout` | `300.0` | Seconds before HTTP request timeout |
| `config` | `None` | Server config dict (see opencode docs) |
| `opencode_binary` | `None` | Path to opencode binary (auto-downloaded if not set) |

All parameters are keyword-only.

## Async API

### Basic

```python
import asyncio
from opencode import AsyncOpencode

async def main():
    async with AsyncOpencode() as ai:
        answer = await ai.ask("Explain async/await in Python")
        print(answer)

asyncio.run(main())
```

### Async streaming

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()   # async ask_stream needs a session
    async for chunk in ai.ask_stream("Write a poem", session=session):
        print(chunk, end="")
```

Async streaming also supports `collect`:

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()
    stream = ai.ask_stream("Write a poem", session=session, collect=True)
    async for chunk in stream:
        print(chunk, end="")
    print(stream.events)  # list[StreamEvent] (typed)
    print(stream.text)    # full response text
```

### Async conversations

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()
    msg1 = await session.prompt("Suggest a project name")
    msg2 = await session.prompt("Now write a tagline for it")
```

### Async low-level client

```python
from opencode import AsyncOpencodeClient

async with AsyncOpencodeClient() as client:
    health = await client.health()
    print(health.version)  # typed Pydantic model
```

### Async convenience function

```python
from opencode import async_opencode

result = await async_opencode("Hello", keep=True)
result2 = await async_opencode("Still there?", keep=True)
result3 = await async_opencode("Bye")

# Also accepts: model, port, directory, config, agent, auto_tools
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
from opencode.models import ServerInfoResponse, SessionResponse, PageResponse

# Generated from the server's /openapi.json; all fields optional, extras kept.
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
