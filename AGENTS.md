# Opencode Python SDK — AGENTS.md

## Project Overview

Python SDK for [Opencode](https://opencode.ai) — a PyPI package (`opencode-py`) that launches an `opencode serve` subprocess and provides both high-level and low-level APIs.

**Current version**: 1.8.3
**Python**: >=3.10
**Dependencies**: `httpx>=0.27.0`, `pydantic>=2.0.0`, `typing-extensions>=4.6.0`
**Build**: hatchling

## Repository

- `C:\Code\opencode-py\` (local)
- GitHub: https://github.com/[user]/opencode-py
- Upstream opencode: https://github.com/anomalyco/opencode
  - OpenAPI spec: `packages/sdk/openapi.json` (committed)
  - Raw URL: `https://raw.githubusercontent.com/anomalyco/opencode/dev/packages/sdk/openapi.json`
  - Local copy of this repo: `C:\Code\opencode\`

## File Structure

```
opencode-py/
├── src/opencode/
│   ├── __init__.py            # Public API exports, calls setup_logging()
│   ├── __main__.py            # python -m opencode "question"
│   ├── models.py              # Public re-exports of response Pydantic models
│   ├── events.py              # Public re-exports of typed SSE events and helpers
│   ├── _opencode.py           # Opencode class + opencode() convenience fn
│   ├── _async_opencode.py     # AsyncOpencode class + async_opencode()
│   ├── _client.py             # OpencodeClient — sync REST (typed models, retry)
│   ├── _async_client.py       # AsyncOpencodeClient — async REST (typed models, retry)
│   ├── _server.py             # OpencodeServer — subprocess lifecycle
│   ├── _structured.py         # Client-side structured output (JSON extraction, retries, StructuredOutputError)
│   ├── _session.py            # Session — sync conversation management
│   ├── _async_session.py      # AsyncSession — async conversation management
│   ├── _binary.py             # Binary find in PATH + GitHub download
│   ├── _process.py            # Cross-platform process termination
│   ├── _models.py             # TypedDict types (SessionMessage, etc.)
│   ├── _response_models.py    # Pydantic BaseModel response types (all endpoints)
│   ├── _types.py              # NotGiven sentinel
│   ├── _logs.py               # Logging via OPENCODE_LOG env var
│   ├── _stream_events.py       # ~100 typed v2 SSE event models (from /openapi.json) + tool normalization
│   ├── _tools.py              # ToolExecutor — answers server permission requests
│   ├── workflows.py           # Planner -> Coder -> Reviewer orchestration (sync + async)
│   ├── _errors.py             # Typed exception hierarchy (10+ classes)
│   └── py.typed               # PEP 561 marker for type checkers
├── tests/
│   ├── test_client.py         # sync client tests (httpx MockTransport)
│   ├── test_async_client.py   # async client tests (httpx MockTransport)
│   ├── test_opencode.py       # sessions, SSE, permissions, streaming
│   ├── test_p0_gaps.py        # typed tool events, model helpers, 0.x aliases
│   ├── test_session_features.py # state, failover hook, async permissions
│   ├── test_mcp_bridge.py     # in-process MCP bridge
│   ├── test_offline.py        # offline flag
│   └── test_cli_review.py     # CLI one-shot compat and `opencode-py review`
├── scripts/
│   ├── check-upstream.py      # Verify SDK paths against the running server's /openapi.json
│   ├── gen-async-client.py    # Generate _async_client.py from _client.py
│   └── bench-poll-vs-sse.py   # Compare SSE and polling prompt latency on a live server
├── examples/
│   ├── README.md              # How to run the live scripts
│   ├── demo.py                # Quick tour of the v2 API
│   ├── resume.py              # Save a session id and resume it in a new process
│   ├── features.py            # Tour of 1.3–1.6 features (export/import, usage, failover, offline)
│   ├── structured.py          # Client-side structured output with Pydantic
│   ├── workflow_demo.py       # Isolated Planner -> Coder -> Reviewer demo
│   └── live/                  # live.py, live_async.py, streaming, raw, SSE,
│                              # mcp_bridge.py, test_live*.py, test_all.py
├── web/
│   ├── server.py              # Start opencode + proxy for web UI
│   └── index.html             # Chat interface (vanilla JS)
├── AGENTS.md                  # This file
├── README.md
├── README.ru.md
├── pyproject.toml
├── .gitignore
└── docs/
    └── opencode-docs-ru.md    # Russian docs from opencode.ai
```

## opencode v2 API (since opencode v2.x)

opencode v2 (tested v2.3.2) dropped the v1 HTTP API. Facts the SDK relies on:
- Every endpoint is under `/api/*` and needs HTTP Basic auth, user `opencode`,
  password from `OPENCODE_SERVER_PASSWORD` (or `OPENCODE_PASSWORD`). Without a
  password env var `opencode serve` generates one and prints `server password ...`.
- The spec is served by the running server at `GET /openapi.json` (auth required).
  `python scripts/check-upstream.py` starts a server and checks every SDK path exists.
- Responses are wrapped `{"data": ..., "location": {...}}`; paginated ones add `cursor`.
- Directory scoping: `location[directory]=...` query param (deepObject); extra query
  params are tolerated by every endpoint. Session create also takes `location` in the body.
- The model is part of the session (`POST /api/session {model: {providerID, id}}`,
  switch with `POST /api/session/{id}/model`). The prompt body is just `{text, files,
  agents, skills, delivery}` — no model, no structured-output `format`.
- `GET /api/event` SSE: `data: {"id","type","location","data": {...}}`, `: heartbeat` every 15s.
  A prompt run: `session.inbox.enqueued` → `session.execution.started` →
  `session.inbox.delivered` (inboxID = prompt message id) → step/text/reasoning/tool
  events → `session.execution.succeeded|failed|interrupted`.
- Tools run on the server. With an `ask` permission rule the server emits
  `permission.asked`; reply via `POST /api/session/{id}/permission/{requestID}/reply`
  `{decision: once|always|reject}`. A reject ends the run (`execution.interrupted`).
- `POST /api/experimental/session/{id}/wait` blocks until idle (204).

## Current State (commit history)

```
44d23f0 feat(session): V2 session prompt via SSE subscription
491c3d4 feat(opencode): add OpencodeResponse dataclass with collect param
e14ea7b docs: update AGENTS.md for v0.6.0 and Task 2 completion
014fe7f feat(server): ephemeral port selection — auto-pick free port when port=None
685a77c chore(release): bump to v0.5.1
56d3522 feat(client): add session_delete_message endpoint
20ca9a7 fix(client): replace type: ignore with cast for RawResponse return
```

### What works
- Server starts/stops via subprocess (`opencode serve`)
- Binary auto-detection: PATH -> `~/.opencode/bin/` -> GitHub download
- Full REST API coverage (V1 + V2):
  - Global, config, sessions, files, VCS, find, MCP, auth, providers, models, LSP, formatter, tools, permissions, questions, PTY, worktree, workspace, sync, TUI
- Session prompt via V2 SSE subscription (`POST /api/session/{id}/prompt` + `/event`), falls back to V1 blocking prompt when model/format is specified
- `Opencode(config={"model": "opencode/big-pickle"}).ask("...")` — works end-to-end with free model
- `opencode(prompt, keep=True)` — multi-turn conversation in same session
- `opencode(prompt, auto_tools=True)` — agentic tool execution (bash, write, edit, read, glob, grep) with permission system
- `async_opencode(prompt, keep=True)` — async version of `opencode()`
- Structured output — v2 has no native `format=` (it raises `OpencodeError`); client-side `Session.prompt_structured()` / `AsyncSession.prompt_structured()` and `Opencode.ask_structured()` / `AsyncOpencode.ask_structured()` validate replies with Pydantic, strip markdown fences and retry with validation errors; `StructuredOutputError` carries `.raw_response` and `.validation_error`
- Async full support — `AsyncOpencode`, `AsyncOpencodeClient`, `AsyncSession`
- Streaming — `ask_stream()` (sync + async) via `GET /api/event`, typed event models (`opencode.events`, ~100 v2 types generated from `/openapi.json`), `collect=True` via `StreamResult`/`AsyncStreamResult`
- Session prompt via SSE — `Session.prompt()` sends `POST /api/session/{id}/prompt` and follows `session.execution.*`; `OpencodeError` on execution failure; `wait=False` returns the queued user message
- Typed events — `StreamEvent.properties` + `.session_id`/`.location`/`.created`; `ToolCallEvent`/`ToolResultEvent` and `iter_tool_events()` for TUI panels
- Session model control — `Session.use_model()` / `AsyncSession.use_model()`, model at `create_session(model=...)`, high-level `model=` and `opencode(keep=True, model=...)` for boundary failover; `v2_api_*` aliases kept for 0.x call sites
- Ephemeral port — auto-picks free port when `port=None` (default)
- `scripts/check-upstream.py` — verifies every SDK path against the running server's `/openapi.json`; `--missing` lists upstream operations not covered by the SDK
- **Upstream catch-up (1.4–1.5)** — 127 covered operations = **100% of stable endpoints**: session control/export/import/usage, integrations OAuth/command/external, plugins, websearch, references, MCP resource catalog, PTY connect, pairing/RPC, debug; remaining 87 `/api/experimental/*` platform endpoints (artifacts/blobs, automations, push, machine, space, persistent-pty, voice, generate/*) are intentionally out of scope
- `scripts/gen-async-client.py` — regenerates `_async_client.py` from `_client.py` (never edit the async client by hand)
- `OpencodeResponse` dataclass with `collect=True` — returns `text` + typed `StreamEvent` list from all high-level APIs
- `collect` param on `Session.prompt()`, `Session.ask()`, `AsyncSession.prompt()`, `AsyncSession.ask()`, `opencode()`, `async_opencode()`
- 190 unit tests passing (sync + async, incl. Web UI proxy, air-gapped catalog env, deprecation warnings, public API surface, session resume, full stable API, proactive failover, ToolExecutor security presets, client-side structured output, workflows and `opencode-py review` CLI); live smoke: `python examples/live/test_live_v2.py`
- **Web UI on v2** — `web/index.html` uses `/api/*` + SSE; `web/server.py` injects Basic Auth, streams SSE and serves requests concurrently (threaded proxy); model is selectable via input or `?model=` URL param
- Python 3.10 compatibility (`NotRequired` via `typing_extensions`)
- `examples/live/live.py`, `examples/live/live_async.py`, `examples/live/live_streaming.py`, `examples/live/live_raw.py`, `examples/live/live_stream_events.py` — interactive dialog scripts with `atexit` cleanup
- **Pydantic response models** — `ServerInfoResponse`, `SessionResponse`, `PageResponse`, `ModelV2Info`, `ProviderV2Info` and more
- **Retry logic** — exponential backoff with jitter, retries on 408/409/429/5xx and timeouts
- **Typed error hierarchy** — `APIStatusError` → `BadRequestError`, `RateLimitError`, `InternalServerError`, etc.
- **Logging** — `OPENCODE_LOG=debug` enables httpx debug logging
- **`py.typed` marker** — PEP 561 compliance for type checkers
- **`copy()`/`with_options()`** — immutable client cloning with overrides
- **Failover-ready sessions** — `on_event` hook, normalized `SessionState` / `ExecutionFailure`, `Session.status()`; async permission callbacks; `on_event`/`tool_executor`/`mcp_servers` also available on high-level `ask`/`ask_stream`/`opencode()` APIs
- **MCP bridge** — `MCPToolBridge` exposes Python callables as standard MCP JSON-RPC tools; `dispatch()` is transport-independent, handlers may be async, `config_overrides` tunes the remote config; neutral naming, no app-specific API
- **Offline mode** — `offline=True` blocks binary download, disables server self-update and model-catalog fetch (`OPENCODE_DISABLE_MODELS_FETCH=1`); `models_path` / `models_url` / `disable_models_fetch` on `create_opencode_server()`, `Opencode()` and `AsyncOpencode()` seed the catalog from a local file or internal mirror
- **Session resume** — `Opencode.resume(session_id)` / `AsyncOpencode.resume()` reattach to a persisted session (survives process and server restarts), seed `SessionState` from `session_get()` and optionally switch the model; `examples/resume.py` shows the round-trip
- **High-level session control and proactive failover** — `Session.export()` / `Opencode.import_session()`, `inbox_items()` / `steer_inbox()` / `cancel_inbox()`, `Session.usage()` (`SessionUsage` = context + limits + state), `delivery=` and `failover_model=` (switch model before prompting when Go usage meters reach `failover_threshold`, default 90%)
- **ToolExecutor security presets** — `ToolExecutor.read_only(directory=None)` (local read tools only, optional root + sensitive-file guard) and `ToolExecutor.safe_dev(directory)` (in-root reads/edits + allowlisted dev shell commands, operator chains and dangerous commands rejected); deny-by-default
- **Workflows** — `src/opencode/workflows.py` (re-exported from `opencode`): Pydantic contracts (`PlanStep`, `ImplementationPlan`, `ReviewIssue`, `ReviewVerdict`, `WorkflowConfig`, `WorkflowResult`), `CodePlanner`/`AsyncCodePlanner`, `CodeReviewer`/`AsyncCodeReviewer` and `DevWorkflow`/`AsyncDevWorkflow` with structured output, role-scoped permissions, review-driven retries, `on_stage` hook and summed cost; `examples/workflow_demo.py`
- **CLI review** — `opencode-py review` (entry `opencode.__main__:main`) uses `CodeReviewer` on `git diff HEAD` / `--cached` / `--base <ref>` / `--diff-file <path|->` / GitLab MR `--mr <url>` (REST v4 via `httpx`, `GITLAB_TOKEN`/`GL_TOKEN`/`glab`, `--post` to MR notes), formats `text|json|markdown` (readable console view with colors and progress in stderr; raw markdown for CI/`--post`/`--raw`), `--fail-on none|minor|major|critical`; one-shot `opencode-py "prompt"` and all its flags stay compatible

### Known issues to fix

1. **(fixed)** `web/index.html` now uses the v2 API (`/api/*` + SSE); `web/server.py` proxies with Basic Auth and streams events.

2. **Deprecated 0.x aliases** (`v2_api_*`, `v2_session_*`) now emit `DeprecationWarning` with a replacement hint; removal is deliberately deferred (no user-facing benefit, breaking for 0.x call sites).

3. **(fixed)** `offline=True` now also disables model-catalog fetch; `models_path` / `models_url` seed the catalog from a local file or internal mirror.

## Architecture

### Opencode (high-level, context manager)
```
Opencode.__enter__()
  → OpencodeServer.start()          # subprocess: opencode serve --port=N
  → OpencodeClient(base_url, ...)   # httpx client
  → return self
Opencode.ask(prompt)
  → create_session()                        # POST /api/session {model, location}
  → Session.prompt(text)
    → event_subscribe()                     # GET /api/event (before prompting)
    → session_prompt()                      # POST /api/session/{id}/prompt
    → _PromptWatch                          # until session.execution.* for our prompt
    → session_context() + _build_reply()    # merge assistant messages after the prompt
  → _extract_text(message)                  # join text parts
Opencode.__exit__()
  → OpencodeClient.close()
  → OpencodeServer.close()          # taskkill /T /F (win32) or SIGTERM (unix)
```

### opencode() — convenience function with keep
```
_opencode_state = {"ai": ..., "session": ..., "config": ...}
opencode(prompt, keep=True)
  → reuse existing session.prompt(prompt)
  → return _extract_text(msg)            # server stays alive
opencode(prompt)            # keep=False by default
  → Opencode.__enter__()
  → create_session().prompt(prompt)
  → _extract_text(msg)
  → Opencode.__exit__()                  # server closed
```
When `keep=True`, state is reused across calls (same session, same server).
Switches the session model when a new `model=` is passed; warns if config changed. Clean up with `atexit` in scripts.

### async_opencode() — async convenience function
Identical to `opencode()` but uses `AsyncOpencode` and `await`.
Module-level `_async_opencode_state` for server/session reuse.
```python
r1 = await async_opencode("hello", keep=True)
r2 = await async_opencode("what's my name?", keep=True)
r3 = await async_opencode("bye")
```

### OpencodeClient (low-level)
All HTTP methods follow the pattern:
```
_request("GET"|"POST"|"DELETE"|"PATCH", path, params, json_body)
```
with automatic `directory`/`workspace` query param injection via `_merge_params()`.

### Correct API paths (OpenAPI spec)
Core session operations (all under `/api`, Basic auth):
```
POST /api/session                                — create (model, agent, location, permissions)
POST /api/session/{sessionID}/prompt             — enqueue prompt (returns user message)
POST /api/experimental/session/{sessionID}/wait  — block until idle (204)
GET  /api/session/{sessionID}/context            — context messages (chronological)
GET  /api/session/{sessionID}/message            — messages (paginated, newest first)
POST /api/session/{sessionID}/model              — switch model
POST /api/session/{sessionID}/interrupt          — abort
GET  /api/event                                  — SSE event stream
```

`_async_client.py` is generated from `_client.py` by a mechanical sync→async
transform — edit `_client.py`, then run `python scripts/gen-async-client.py` and
`ruff format src/opencode/_async_client.py`; never
edit the async client by hand.

### Tool Execution
```
Tools run on the opencode server.
Session.prompt(text, tool_executor=...)   # Session.ask() defaults to ToolExecutor()
  → on permission.asked: tool_executor.decide(request) -> "once" | "reject"
  → no tool_executor: reject (logged)

ToolExecutor:
  - permissions: allow/ask/deny per permission action (shell, edit, ...)
  - default: shell/bash=ask, others=allow
```

### Structured Output
Not available in the opencode v2 API; `format=` raises `OpencodeError`.

## Binary Management

```python
# Resolution order:
1. find_in_path() — shutil.which("opencode")
   - On Windows: resolves .cmd wrappers to actual .exe via _resolve_wrapper()
2. find_local()  — ~/.opencode/bin/opencode
3. download_opencode() — GitHub releases
```

**Key Windows fix**: `shutil.which("opencode")` returns `opencode.cmd` (npm wrapper). `_resolve_wrapper()` reads the .cmd file and extracts the `.exe` path from the line `"%dp0%\node_modules\opencode-ai\bin\opencode.exe"`.

Platform detection for download:
- `win32-x64`, `win32-arm64`, `darwin-x64`, `darwin-arm64`, `linux-x64`, `linux-arm64`

## Testing

```bash
# Install
pip install -e ".[dev]"

# Unit tests (no server needed)
pytest tests/ -v

# Check upstream openapi for changes
python scripts/check-upstream.py

# Live test (requires opencode in PATH or npm global install)
python examples/live/test_live.py

# Demo
python examples/demo.py

# Interactive dialog
python examples/live/live.py          # sync
python examples/live/live_async.py    # async
python examples/live/live_streaming.py

# Web UI (zero deps, opens browser)
python web/server.py
```

## Release Process

Run `python scripts/check-release.py` to check if a new PyPI release is needed.
The script compares the version in `pyproject.toml` with the latest git tag
and reports unreleased commits.

**Release checklist:**
- [ ] `python scripts/check-release.py -v` — confirms release is due
- [ ] `git log --oneline v1.1.0..HEAD` — review unreleased changes
- [ ] Version bumped in `pyproject.toml`
- [ ] CI green on master
- [ ] `python -m build && twine check dist/*` — wheel is valid

**Proactive behavior**: 
- At the start of each session, I will run `python scripts/check-release.py`
  automatically and alert you if a release is due (commits since last tag
  without version bump).
- **Before every commit**, I will check if the staged changes include anything
  "user-facing" (feat, fix, refactor, or dependency changes — anything beyond
  chore/docs/style). If there has been no version bump since the last tagged
  release, I will warn you and ask whether to bump the version before
  committing.

### Step J: Compare with official SDK ✅ (2026-12-18)

Evaluated `opencode-ai` 0.1.0a36 ("The official Python library for the opencode API",
Stainless-generated). **Conclusion: do not adopt it as the low-level layer.**

| | `opencode-ai` 0.1.0a36 | `opencode-py` 1.1.1 |
|---|---|---|
| API generation | v1 (`app`, `config`, `event`, `file`, `find`, `session`, `tui`; `session.chat()`/`abort()`/`share()`) | v2 (`/api/*`, `session_prompt()`/`context`/`wait`/`model`/`permission`) |
| Auth | no Basic Auth option in `Client()` | generated password + HTTP Basic Auth |
| Server lifecycle | none | binary detection/download, `create_opencode_server`, offline mode |
| Streaming | Stainless `Stream` over v1 events | ~100 typed v2 events, `ask_stream()`, `collect=True` |
| High-level API | none (raw generated resources) | `Opencode`, `opencode()`, failover, tools, MCP bridge |
| Sync/async, retries, typed models | yes (Stainless, 2 retries) | yes (generated async client, backoff + jitter, Pydantic v2) |

Also: last PyPI upload 2025-08-27 (still alpha), and the repository listed on
PyPI (`sst/opencode-sdk-python`) returns 404. Upstream `anomalyco/opencode`
`packages/sdk` is TypeScript-only (`@opencode/sdk`, an in-memory host), not a
Python network client.

Ideas worth borrowing later (no dependency): Stainless-style
`with_raw_response`/`with_streaming_response` wrappers — our `raw_response` mode
covers most of that; `default_headers`/`default_query` — covered by
`copy()`/`with_options()`.

## Style Guide

- Keep in one function unless composable/reusable
- No single-use helpers preemptively
- Avoid try/except where possible
- Prefer httpx over urllib/requests (HTTP client), except for `_binary.py` which uses `urllib.request` for download (stdlib, no extra deps)
- Method naming: snake_case, category prefix (e.g., `v2_session_*`, `file_*`, `config_*`)
- Type hints everywhere
- Avoid `Any` where possible — use Pydantic models from `opencode.models` (public re-export of `_response_models.py`)

## Commit Convention

```
type(scope): summary
```

Types: feat, fix, docs, chore, refactor, test
Always include package scope.

Examples:
```
feat(server): add async context manager support
fix(binary): resolve npm .cmd wrappers to real .exe on Windows
refactor(client): extract error handling to _handle()
```

## Borrow from opencode-runtime — plan

### Task 1: Ephemeral port selection ✅
- [x] `port=None` → auto-pick free port via `socket.bind(("", 0))`
- [x] Explicit port still works (backward compat)
- [x] README updated

### Task 2: Response dataclass with raw events ✅
- [x] Add `OpencodeResponse` dataclass: `text: str`, `events: list[Any]`
- [x] `ask_stream()` collect via `StreamResult`/`AsyncStreamResult`
- [x] Add `collect=True/False` param
- [x] `Session.prompt()` can optionally return `OpencodeResponse` instead of bare string
- [x] Tests for event collection

### Task 3: V2 session prompt via SSE (replace V1 polling) ✅
- [x] Audit `/global/event` SSE endpoint reliability in current opencode server
- [x] If reliable: rework `Session.prompt()` to use `POST /api/session/{id}/prompt` + `/event` subscription
- [x] Keep V1 as fallback (when model/format specified or SSE fails)
- [x] Benchmark: polling vs SSE latency difference — `scripts/bench-poll-vs-sse.py` (results below)

#### Benchmark results (2026-12-18, opencode v2.6.4, `opencode/big-pickle`, 5 runs each)

Command: `python scripts/bench-poll-vs-sse.py --runs 5`

| Path | First text (median) | Final reply (median) | Mean | Min–Max |
|---|---|---|---|---|
| SSE (`Session.prompt()`) | 2.43 s | 2.44 s | 2.40 s | 1.75–3.20 s |
| Polling (`GET /session/{id}/context`, 100 ms) | 2.35 s | 2.67 s | 2.67 s | 2.23–3.19 s |

Final reply: polling is ~0.23 s slower (9.3%). First-text latency is effectively
the same (within noise). Most of the difference is the polling settle window
(3 × 100 ms) needed to detect that generation stopped; SSE learns it from
`session.execution.succeeded`. LLM generation (~2 s) dominates both numbers, so
protocol overhead is small at this prompt size.

### Not planned
- Multi-tenant pool, HOME isolation, registry, materials CLI fleet management — overkill for single-user SDK

## Quick Reference for New Agent

```
# Setup
git clone <repo>  # or cd C:\Code\opencode-py
pip install -e ".[dev]"

# Check opencode availability
opencode serve --help           # should work
python -c "from opencode._binary import ensure_opencode; print(ensure_opencode())"

# Run live test
python examples/live/test_live.py

# Run demo
python examples/demo.py

# Try a simple interactive test
python -c "
from opencode import OpencodeClient, create_opencode_server
s = create_opencode_server()  # auto-port + random password
c = OpencodeClient(base_url=s.url, password=s.password)
print('Health:', c.health())
c.close()
s.close()
"
```

## Future ideas

### TUI application (opencode-py[tui])

A full-featured TUI chat client using [Textual](https://textual.textualize.io/), powered entirely by `opencode-py` as backend — no Node.js required:

- Chat input/output, SSE streaming, tool execution, file changes view
- Modal permission dialogs instead of console prompts
- Optional dependency: `pip install opencode-py[tui]`
- Separate project that consumes `opencode-py` as a library

Prerequisites: Task 3 (V2 SSE prompt). **Decision (2026-12-21): not planned** — duplicates the upstream opencode TUI; the library API and Web UI remain the supported interfaces.
