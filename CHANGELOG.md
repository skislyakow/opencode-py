# Changelog

## 1.8.3 (unreleased)

- fix(cli): strip inline-code backticks in terminal review output via `_plain_text()` (no placeholder tokens, so no `_OP`-style artifacts from formatting); raw markdown (`--raw`, `--post`, pipe) and JSON keep the original verdict text
- test: 190 unit tests (inline-code rendering without artifacts)

## 1.8.2 (2026-12-28)

- feat(cli): readable terminal output for `opencode-py review` — `_format_console` with severity-colored tags (TTY only, `NO_COLOR` respected), wrapped descriptions/suggestions, severity counts, cost and elapsed time; `-f markdown` auto-formats in an interactive terminal while staying raw for pipes, `--post` and `--raw` (`stdout` clean for `-f json`/`-f markdown`); progress lines now go to `stderr`
- docs: describe console formatting, `--raw` and stderr progress in both READMEs
- test: 189 unit tests

## 1.8.1 (2026-12-28)

- fix(cli): GitLab token resolution no longer mistakes `glab auth` help text for a token; adds `glab config get token --host <host>` fallback and clear 404/401/403 hints about `GITLAB_TOKEN` scope
- fix(cli): `opencode-py review` uses `opencode/big-pickle` as the default reviewer model and does not inject client-level `directory` (which prevented `/api/event` from receiving session events and caused hangs)
- docs: document the default reviewer model and `glab config get token` fallback
- test: 187 unit tests

## 1.8.0 (2026-12-28)

- feat(cli): `opencode-py review --diff-file <path|->` reads a unified diff from a file or stdin; `--mr <url>` reviews a GitLab Merge Request (nested groups, REST API v4 via `httpx`, `GITLAB_TOKEN`/`GL_TOKEN`/`glab auth token`, `/changes` with `/diffs` fallback, MR title/description as task context); `--post` publishes the markdown report as an MR note
- docs: GitLab MR examples and GitLab CI snippet in both READMEs
- test: 185 unit tests (URL parsing, unified diff assembly, `--post`, 401/403, `--diff-file -`)

## 1.7.1 (2026-12-27)

- feat(cli): `opencode-py review` subcommand using `CodeReviewer` — `--staged`, `--base <ref>`, `--task`, `--model`, `--directory`, `--format text|json|markdown`, `--fail-on none|minor|major|critical`; empty diff exits 0 without starting OpenCode, git errors exit 2; one-shot `opencode-py "prompt"` and its flags stay backward compatible
- chore(pyproject): update package description (workflows, MCP, structured outputs)
- docs: CLI review reference and GitHub Actions example in both READMEs
- test: 178 unit tests (CLI compatibility, flags, formats, exit codes)

## 1.7.0 (2026-12-27)

- feat(workflows): new `opencode.workflows` module (re-exported from `opencode`) — deterministic Planner → Coder → Reviewer loop with Pydantic contracts (`PlanStep`, `ImplementationPlan`, `ReviewIssue`, `ReviewVerdict`, `WorkflowConfig`, `WorkflowResult`), `CodePlanner`/`AsyncCodePlanner`, `CodeReviewer`/`AsyncCodeReviewer`, `DevWorkflow`/`AsyncDevWorkflow`, role-scoped permissions (`read_only`/`safe_dev`), review-driven retries, `on_stage` hook and summed cost
- docs/examples: "Workflows" sections in both READMEs and `examples/workflow_demo.py`
- test: 167 unit tests (first-pass approval, revision loop, empty diff/exhaustion, standalone reviewer, async variants)

## 1.6.4 (2026-12-27)

- feat(session): client-side structured output for the v2 API (which has no native `format=`) — `Session.prompt_structured()`, `AsyncSession.prompt_structured()`, `Opencode.ask_structured()`, `AsyncOpencode.ask_structured()`; appends the Pydantic JSON Schema to the prompt, strips markdown fences, validates with `model_validate_json()` and retries up to `max_retries` with the validation error text
- feat(errors): `StructuredOutputError(OpencodeError)` carrying `.raw_response` and `.validation_error`
- docs/examples: structured-output section in both READMEs and `examples/structured.py`
- test: 158 unit tests (clean/fenced JSON, retry, exhaustion, async variants)

## 1.6.3 (2026-12-26)

- feat(tools): security presets on `ToolExecutor` — `read_only(directory=None)` allows only local read actions (with optional root containment and `.env`/`*.pem`/`*.key`/`~/.ssh/*` guard), `safe_dev(directory)` allows in-root reads/edits plus an allowlist of dev shell commands, rejecting operator chains and dangerous commands; both are deny-by-default and work with `decide()`/`adecide()`
- docs: describe and show both presets in `README.md` and `README.ru.md`
- test: 149 unit tests (path traversal, sensitive files, command injection, allowed actions and async decisions)

## 1.6.2 (2026-12-24)

- refactor(api): fix class-name typos — `AsyncOpencode`, `AsyncOpencodeClient`, `OpencodeResponse` are now canonical; `AsyncOpendcode`, `AsyncOpendcodeClient` and `OpendcodeResponse` remain as deprecated aliases emitting `DeprecationWarning` on access
- feat(api): public re-export modules `opencode.models` (all response Pydantic models + result wrappers) and `opencode.events` (`StreamEvent`, tool-event helpers, parsers and all `*Props` models)
- docs: use canonical names and public imports in both READMEs, `AGENTS.md`, `examples/` and scripts

## 1.6.1 (2026-12-24)

- docs(examples): refresh `examples/README.md` with full script list and a feature index; fix stale «17 tests» label in `examples/live/test_all.py` and use the active interpreter; add `examples/features.py` showcasing resume, export/import, usage, inbox/failover and offline mode; link the examples catalog from both READMEs

## 1.6.0 (2026-12-24)

- feat(session): high-level helpers on `Session` / `AsyncSession` — `export()`, `inbox_items()`, `steer_inbox()`, `cancel_inbox()` and `usage()` returning typed `SessionUsage` (context + account limits + `SessionState`); `Opencode.import_session()` / `AsyncOpendcode.import_session()` pair with `export()` and `resume()`
- feat(failover): proactive failover via `failover_model=` on `Session.prompt()/ask()`, `Opencode.ask()/ask_stream()` and their async counterparts — checks `usage_limits()` before prompting and switches model when any Go meter is limited or at/above `failover_threshold` (default 90%); `delivery=` is also exposed on these APIs
- test: 116 unit tests (high-level helpers, import, proactive failover, async variants)

## 1.5.0 (2026-12-23)

- feat(client): complete coverage of all 25 remaining stable upstream endpoints (127 total, 100% of non-experimental API; sync + generated async):
  `session_form_create()`, `mcp_resource_catalog()`, integration connect OAuth/command/external (8 methods),
  `pty_connect()` / `pty_connect_token()`, `plugin_list()` / `plugin_gui()` / `plugin_check()` / `plugin_update()`,
  `reference_list()`, `websearch_providers()` / `websearch()`, `server_pair()` / `server_connect()`,
  `rpc_call()`, `debug_location_list()` / `debug_location_evict()` / `debug_heap_dump()`
- test: 111 unit tests (all new endpoints + generated async variants)

## 1.4.0 (2026-12-23)

- feat(client): catch up with upstream v2 session control and usage API (sync + generated async):
  `session_inbox_update()` / `session_inbox_cancel()`, `session_permission_get()` /
  `session_permission_create()`, `permission_saved_update()`, `session_view()`,
  `session_environment()`, `session_form_get()`, `session_export()` /
  `session_import()` (with `session_id=` to import as a copy),
  `session_context_usage()`, `usage_limits()`, `session_stats()`
- feat(scripts): `python scripts/check-upstream.py --missing` lists upstream operations not covered by the SDK (stable vs experimental)
- test: 109 unit tests (MockTransport coverage for all new methods and generated async variants)

## 1.3.0 (2026-12-23)

- feat(session): `Opencode.resume(session_id)` and `AsyncOpendcode.resume()` reattach to an existing session — persisted by the opencode server, so the conversation survives process and server restarts; state (agent/model/provider) is seeded from `session_get()`, `model=` switches the model, unknown ids raise `OpencodeError`
- docs: "Resuming a session" in both READMEs and `examples/resume.py` (save the id, continue in the next run)
- test: 106 unit tests (sync/async resume, state seeding, 404, model switch)

## 1.2.1 (2026-12-21)

- feat(client): deprecated 0.x aliases (`v2_api_model_list`, `v2_api_session_switch_model`, `v2_session_prompt`, `v2_session_context`) now emit `DeprecationWarning` with a replacement hint; sync and async clients stay compatible
- test: 102 unit tests (deprecation warnings for sync/async aliases)

## 1.2.0 (2026-12-21)

- feat(offline): `offline=True` now also sets `OPENCODE_DISABLE_MODELS_FETCH=1` so the v2 server does not refresh the model catalog
- feat(server): `models_path`, `models_url` and `disable_models_fetch` options on `create_opencode_server()`, `Opencode()` and `AsyncOpendcode()` — seed the catalog from a local models.dev JSON file or an internal mirror for air-gapped use
- test: 100 unit tests (offline catalog env, high-level option pass-through)

## 1.1.1 (2026-12-18)

- fix(web): port the Web UI to the v2 API — `/api/*` endpoints, Basic Auth injection in the proxy, streaming SSE responses and a threaded proxy so prompts work while `/api/event` is open; server-side tools are auto-approved, model is selectable via the header field or `?model=`
- test: 97 unit tests (state/failover hook, async permissions, transport-independent MCP bridge, offline mode, high-level pass-through, Web UI proxy)

## 1.1.0 (2026-12-18)

- feat(session): `on_event` hook on `Session.prompt()/ask()` and async versions — one place for reactive failover on 429/402 and `session.execution.failed`
- feat(session): `Session.status()` / `AsyncSession.status()` return a normalized `SessionState` (agent, model, provider, cost, tokens, `last_failure`); `ExecutionFailure.kind` classifies `rate_limit`/`quota`/`auth`/`unavailable`/`unknown`
- feat(tools): `ToolExecutor.confirm` may be async; `AsyncSession` awaits it (`adecide()`), enabling Textual permission dialogs instead of console `input()`
- feat(mcp): `MCPToolBridge` exposes Python callables as standard MCP tools in the same process; `dispatch()` is transport-independent, handlers may be async, `config_overrides` tunes the remote config; neutral server/tool naming, no app-specific API; `Opencode(mcp_servers=...)` / `AsyncOpendcode(mcp_servers=...)` manage its lifecycle
- feat(offline): `offline=True` refuses to download the binary and forces `config["update"] = "disable"`; `ensure_opencode(allow_download=False)` added
- chore(repo): move all live/demo scripts from the repository root into `examples/` and `examples/live/`; update documentation links
- feat(api): `on_event`, `tool_executor` and `mcp_servers` are available on high-level `Opencode.ask()`/`ask_stream()`/`opencode()` and their async counterparts, not only on `Session`
- test: 94 unit tests (state/failover hook, async permissions, transport-independent MCP bridge, offline mode, high-level pass-through)

## 1.0.0 (2026-12-18) — opencode v2 API (breaking)

opencode v2 (tested with v2.3.2) removed the v1 HTTP API: every endpoint now
lives under `/api/*` behind HTTP Basic auth, so v1 calls such as
`POST /session` fail with `405 Method Not Allowed`.

- fix(server): `create_opencode_server()` generates a password, passes it via
  `OPENCODE_SERVER_PASSWORD` and exposes `server.password` / `server.username`
- feat(client): `password` / `username` on `OpencodeClient` and
  `AsyncOpendcodeClient` (Basic auth; defaults to `$OPENCODE_SERVER_PASSWORD`)
- fix(client): all methods rewritten for the v2 API; `{"data": ...}` envelope
  unwrapped, paginated lists return `PageResponse`, `directory` sent as
  `location[directory]`, SSE subscribe raises on HTTP errors
- fix(client): `copy()` / `with_options()` ignored overrides (inverted `is_given`)
- refactor(client): `_async_client.py` is generated from `_client.py` by
  `scripts/gen-async-client.py`; a regression in that generator (non-UTF-8
  output) is fixed
- fix(session): `Session.prompt()` uses `POST /api/session/{id}/prompt` + `/api/event`
  until `session.execution.*`; multi-step assistant messages are merged; execution
  failures raise `OpencodeError`; `wait=False` returns the queued user message
- fix(opencode): `Opencode(model=...)` sets the model at session creation;
  `prompt(model=...)` switches it via `POST /api/session/{id}/model`
- fix(stream): `ask_stream()` yields `session.text.delta`
- refactor(tools): tools run on the server; `ToolExecutor` now answers
  `permission.asked` requests (`decide()`), local tool execution removed
- refactor(models): response models and ~100 SSE event models regenerated from
  the v2 `/openapi.json`
- chore(scripts): `check-upstream.py` checks every SDK endpoint against a spec
  (default: the local `opencode serve`)
- compat: 0.x call sites keep working via `Session.use_model()`,
  `v2_api_model_list()`, `v2_api_session_switch_model()`, `v2_session_prompt()`,
  `v2_session_context()` aliases and `model=` on `ask()`/`ask_stream()`/keep mode
- feat(events): `prompt(collect=True)` and `ask_stream(collect=True)` return typed
  `StreamEvent` objects; `ToolCallEvent`/`ToolResultEvent` and
  `iter_tool_events()` remain available for TUI panels

Removed (no v2 equivalent): `workspace` option, structured output (`format=` now
raises), `session_send` / v1 message endpoints, `session_delete_message`,
`session_todo`, share/unshare, LSP/formatter/tool-list/question/TUI/sync/workspace
endpoints, `max_tool_rounds` / `poll_interval` / `references` parameters.
Renamed: `v2_session_*` -> `session_*`, `file_*` -> `fs_*`, `app_agents` ->
`agent_list`, `v2_model_list` -> `model_list`, `v2_provider_*` -> `provider_*`,
`session_abort` -> `session_interrupt`, `global_event` -> `event_subscribe`;
`health()` now returns `ServerInfoResponse` from `GET /api/info`.

Migration: use `session_*` client methods, `fs_*` for files, `session_interrupt()`
instead of `abort()`, and set the model when creating the session. The old
`v2_*` aliases above are deprecated and will be removed in a future release.

Thanks to Mark Starikov (@mark-starikov-lynxx) for the v2 protocol work this
release is based on.

## v0.9.0 (2026-11-23)

- feat(events): normalize v1 `properties` and v2 `data` SSE payloads into typed `StreamEvent` Pydantic models; `parse_typed_event()` now knows the v2 event vocabulary (`session.text.*`, `session.tool.*`, `session.usage.updated`, `session.execution.failed`, ...), with `.raw` and `.canonical_type` for compatibility
- feat(events): `prompt(collect=True)` now returns the events captured during the SSE prompt instead of `events=[]`; `ask_stream(collect=True)` yields `StreamEvent` objects on both v1 and v2
- feat(events): add `ToolCallEvent`/`ToolResultEvent` and `iter_tool_events()` for TUI panels
- feat(v2): `Session.use_model()` / `AsyncSession.use_model()` switch models on the session boundary; high-level `model=` routes through it
- feat(v2): support opencode 2.x out of the box — Basic Auth from the generated password, `/api` routes, `{"data": ...}` envelopes, flat prompt body, v2 SSE events
- feat(server): capture generated password at startup and detect v1 vs v2 automatically
- feat(client): `password`/`username` options on sync and async clients; `V2Client`/`AsyncV2Client` exported
- feat(stream): sync/async streaming adapted to `session.text.delta` and `session.step.ended` events
- fix(session): skip the v1-only SSE prompt path when connected to a v2 server; poll messages until real text or finish marker
- feat(v2): server-side tool execution — permission requests are auto-replied according to `ToolExecutor` policy ("once"/"reject"), so `auto_tools=True` now works on 2.x
- feat(client): 58 generated low-level `/api/*` methods via `scripts/generate_v2_client.py`
- feat(tools): `ToolExecutor.permission_for()` and `confirm_tool()` public helpers
- test(v2): 12 unit tests for auth, paths, envelopes, polling, streaming, generated endpoints and permissions; `test_live_v2.py` live smoke test
- docs(readme): document v1/v2 version matrix, generated endpoints and limitations

## v0.5.1 (2026-07-05)

- feat(client): add `session_delete_message()` endpoint (`DELETE /session/{sessionID}/message/{messageID}`) — low-level + `Session.delete_message()` / `AsyncSession.delete_message()` convenience methods
- fix(client): replace `# type: ignore` with `cast()` for `RawResponse` return (mypy clean)
- docs(readme): document `session.delete_message()` with usage note about permanent deletion vs `revert()`/`fork()`
- chore(vscode): add `python.defaultInterpreterPath` for Pylance import resolution

## v0.5.0 (2026-07-05)

- feat(stream): add typed Pydantic models for all SSE events (~75 types) — `StreamEvent`, `parse_stream_event()`, `parse_typed_event()`, and `*Props` models for server lifecycle, session, message/part, `session.next.*`, account, catalog, permission, question, PTY, file, VCS, LSP, MCP, installation, project, command, todo, workspace, worktree, and IDE event categories
- refactor(stream): update `ask_stream` (sync + async) to use typed property models (`MessageUpdatedProps`, `MessagePartUpdatedProps`, `MessagePartDeltaProps`, `SessionStatusProps`)
- fix(client): add explicit type annotation for `_response` in `RawResponse`
- feat(demo): add `live_stream_events.py` — typed SSE event inspection demo
- docs(readme): document typed SSE events, `RawResponse`/`with_raw_response`, all demo scripts, `ruff`/`mypy` development commands
- chore(pyproject): ignore N815 in `_stream_events.py`
- chore(vscode): add `.vscode/settings.json` for mypy extension

## v0.4.1 (2026-07-05)

- perf(client): use `model_construct()` instead of `model_validate()` for faster deserialization
- fix(demo): inline ternary to fix mypy assignment type error
- test(client): add 16 `with_raw_response` unit tests (sync + async)
- test(opencode): add 7 `ask_stream` unit tests
- chore(pyproject): ignore E501 (line length) in test files

## v0.4.0 (2026-07-05)

- feat(client): add `with_raw_response` context manager — returns `RawResponse[T]` with `.parsed`, `.status_code`, `.headers`, `.content` for every client method
- feat(client): add `RawResponse[T]` generic wrapper class (sync + async support)
- fix(streaming): filter out `"reasoning"` deltas, user message echo, and duplicate text in `ask_stream`
- chore(demo): add `live_raw.py` — interactive demo of `with_raw_response` with 7 scenarios

## v0.3.0 (2026-07-05)

- feat(client): add typed Pydantic response models (`cast_to`) to all ~75 client methods
- feat(client): add 30+ response model classes (AgentResponse, CommandResponse, ConfigResponse, FileNode, FindMatch, VcsInfo, PtyResponse, WorktreeResponse, WorkspaceResponse, etc.)
- feat(client): `_construct_type` handles generic `list[X]` via `get_origin/get_args` and `{"data": [...]}` response format
- fix(client): `AgentResponse.permission` changed from `dict` to `Any` (server returns list)
- fix(scripts): resolve mypy `no-any-return` in check-upstream.py
- fix(docs): correct web UI port in VERIFY.md (3000, not 8000)
- fix(tests): import SessionMessage from `_models`, not `_session`
- chore(lint): suppress N815 camelCase warnings for `_response_models.py`
- chore(docs): add VERIFY.md release checklist

## v0.2.2 (2026-07-04)

- docs: comprehensive README documentation in EN and RU (CLI flags, structured output, session methods, error hierarchy, ToolExecutor, binary management, OpencodeServer, config reference, async API, response models)
- fix(demo): Pydantic model compatibility
- fix(scripts): mypy errors in check-upstream.py
- docs(readme): clarify binary auto-download behavior (NOT system-wide, NOT in PATH)

## v0.2.1 (2026-07-04)

- fix: rename entry point to `opencode-py` to avoid conflict with the real `opencode` binary

## v0.2.0 (2026-07-03)

- feat: Pydantic response models (HealthResponse, SessionResponse, FileContentResponse, V1SessionResponse)
- feat: retry logic with exponential backoff and jitter
- feat: typed error hierarchy (15+ classes)
- feat: logging via OPENCODE_LOG env var
- feat: async full support (AsyncOpendcodeClient, AsyncSession, AsyncOpendcode)
- feat: streaming (ask_stream sync + async)
- feat: auto_tools mode with ToolExecutor and permissions
- feat: web UI with proxy server (zero dependencies)
- feat: structured output (format parameter)
- feat: OpencodeServer lifecycle management
- feat: binary auto-download (PATH → ~/.opencode/bin/ → GitHub)
- feat: check-upstream.py script for monitoring openapi.json changes
- feat: `.copy()` / `.with_options()` for immutable client cloning
- feat: py.typed marker for PEP 561 compliance

## v0.1.1 (2026-07-03)

- chore: add keywords to pyproject.toml and .gitattributes
- docs: add badges to README and MIT license file
- feat(tests): add Docker smoke test for clean-machine scenario
- chore: use importlib.metadata for `__version__`
- chore: bump version to 0.1.1 for author/URLs fix
- fix(publish): set author to Sergey Kislyakov, fix URLs

## v0.1.0 (2026-06-30)

- feat: initial Python SDK for Opencode
- fix: resolve npm .cmd wrappers to real .exe binary on Windows
- fix(session): use V1 sync prompt with model support instead of V2
- feat(sdk): add keep parameter for multi-turn conversations
- feat(sdk): add auto_tools mode with ToolExecutor and permissions
- feat(web): add zero-dependency web UI with proxy server
- feat(async): add AsyncOpendcodeClient, AsyncSession, AsyncOpendcode
- feat(stream): add live_streaming.py, SSE streaming via ask_stream
- feat(sdk): add async_opencode, structured output, check-upstream
