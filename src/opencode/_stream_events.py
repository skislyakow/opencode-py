import json
from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StreamEvent(BaseModel):
    """A single SSE event.

    OpenCode 1.x sends ``properties``; OpenCode 2.x sends ``data``. Both are
    exposed as ``properties`` (typed when the event type is known), while the
    untouched payload stays in ``raw`` for forward compatibility.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str = ""
    type: str
    properties: dict[str, Any] = {}
    raw: dict[str, Any] = Field(default_factory=dict)

    @property
    def canonical_type(self) -> str:
        """Event name in the 1.x ``session.next.*`` vocabulary, if known."""
        return V2_TO_V1_TYPES.get(self.type, self.type)


def _event_properties(raw: dict[str, Any]) -> dict[str, Any]:
    """Return the payload dict regardless of the 1.x/2.x field name."""
    if "properties" in raw:
        value = raw["properties"]
    elif "data" in raw:
        value = raw["data"]
    else:
        value = {}
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def parse_stream_event(data: str) -> StreamEvent:
    raw = json.loads(data)
    return StreamEvent(
        id=raw.get("id", ""),
        type=raw.get("type", ""),
        properties=_event_properties(raw),
        raw=raw,
    )


# ---------------------------------------------------------------------------
# 1. Server lifecycle
# ---------------------------------------------------------------------------


class ServerConnectedProps(BaseModel):
    pass


class ServerHeartbeatProps(BaseModel):
    pass


class ServerInstanceDisposedProps(BaseModel):
    directory: str = ""


class GlobalDisposedProps(BaseModel):
    pass


# ---------------------------------------------------------------------------
# 2. Session lifecycle
# ---------------------------------------------------------------------------


class SessionCreatedProps(BaseModel):
    sessionID: str = ""
    info: dict[str, Any] = {}


class SessionUpdatedProps(BaseModel):
    sessionID: str = ""
    info: dict[str, Any] = {}


class SessionDeletedProps(BaseModel):
    sessionID: str = ""
    info: dict[str, Any] = {}


class SessionStatusProps(BaseModel):
    sessionID: str = ""
    status: dict[str, Any] = {}


class SessionIdleProps(BaseModel):
    sessionID: str = ""


class SessionDiffEntry(BaseModel):
    file: str = ""
    patch: str = ""
    additions: int = 0
    deletions: int = 0
    status: str | None = None


class SessionDiffProps(BaseModel):
    sessionID: str = ""
    diff: list[dict[str, Any]] = []


class SessionErrorProps(BaseModel):
    sessionID: str | None = None
    error: dict[str, Any] | None = None


class SessionCompactedProps(BaseModel):
    sessionID: str = ""


# ---------------------------------------------------------------------------
# 3. Message & Part events (used by ask_stream)
# ---------------------------------------------------------------------------


class MessageUpdatedProps(BaseModel):
    sessionID: str = ""
    info: dict[str, Any] = {}


class MessageRemovedProps(BaseModel):
    sessionID: str = ""
    messageID: str = ""


class MessagePartUpdatedProps(BaseModel):
    sessionID: str = ""
    part: dict[str, Any] = {}
    time: float = 0.0


class MessagePartRemovedProps(BaseModel):
    sessionID: str = ""
    messageID: str = ""
    partID: str = ""


class MessagePartDeltaProps(BaseModel):
    sessionID: str = ""
    messageID: str = ""
    partID: str = ""
    field: str = ""
    delta: str = ""


# ---------------------------------------------------------------------------
# 4. Session.Next (granular streaming, core EventV2 system)
# ---------------------------------------------------------------------------


class SessionNextAgentSwitchedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    agent: str = ""


class SessionNextModelSwitchedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    model: dict[str, Any] = {}


class SessionNextPromptedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    prompt: dict[str, Any] = {}


class SessionNextSyntheticProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    text: str = ""


class SessionNextShellStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    command: str = ""


class SessionNextShellEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    output: str = ""


class SessionNextStepStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    agent: str = ""
    model: dict[str, Any] = {}
    snapshot: str | None = None


class SessionNextStepEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    finish: str = ""
    cost: float = 0.0
    tokens: dict[str, Any] = {}
    snapshot: str | None = None


class SessionNextStepFailedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    error: dict[str, Any] = {}


class SessionNextTextStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""


class SessionNextTextDeltaProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    delta: str = ""


class SessionNextTextEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    text: str = ""


class SessionNextReasoningStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    reasoningID: str = ""


class SessionNextReasoningDeltaProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    reasoningID: str = ""
    delta: str = ""


class SessionNextReasoningEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    reasoningID: str = ""
    text: str = ""


class SessionNextToolInputStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    name: str = ""


class SessionNextToolInputDeltaProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    delta: str = ""


class SessionNextToolInputEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    text: str = ""


class SessionNextToolCalledProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    tool: str = ""
    input: dict[str, Any] = {}
    provider: dict[str, Any] = {}


class SessionNextToolProgressProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    structured: Any = None
    content: list[dict[str, Any]] = []


class SessionNextToolSuccessProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    structured: Any = None
    content: list[dict[str, Any]] = []
    provider: dict[str, Any] = {}


class SessionNextToolFailedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    callID: str = ""
    error: dict[str, Any] = {}
    provider: dict[str, Any] = {}


class SessionNextRetriedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    attempt: int = 0
    error: dict[str, Any] = {}


class SessionNextCompactionStartedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    reason: str = ""


class SessionNextCompactionDeltaProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    text: str = ""


class SessionNextCompactionEndedProps(BaseModel):
    timestamp: float = 0.0
    sessionID: str = ""
    text: str = ""
    include: str | None = None


# ---------------------------------------------------------------------------
# 5. Account events
# ---------------------------------------------------------------------------


class AccountAddedProps(BaseModel):
    account: dict[str, Any] = {}


class AccountRemovedProps(BaseModel):
    account: dict[str, Any] = {}


class AccountSwitchedProps(BaseModel):
    serviceID: str = ""
    from_: str | None = None
    to: str | None = None


# ---------------------------------------------------------------------------
# 6. Catalog / Model events
# ---------------------------------------------------------------------------


class CatalogModelUpdatedProps(BaseModel):
    model: dict[str, Any] = {}


class ModelsDevRefreshedProps(BaseModel):
    pass


# ---------------------------------------------------------------------------
# 7. Permission events
# ---------------------------------------------------------------------------


class PermissionAskedProps(BaseModel):
    id: str = ""
    sessionID: str = ""
    permission: str = ""
    patterns: list[str] = []
    metadata: dict[str, Any] = {}
    always: bool = False
    tool: dict[str, Any] | None = None


class PermissionRepliedProps(BaseModel):
    sessionID: str = ""
    requestID: str = ""
    reply: str = ""


# ---------------------------------------------------------------------------
# 8. Question events
# ---------------------------------------------------------------------------


class QuestionAskedProps(BaseModel):
    id: str = ""
    sessionID: str = ""
    questions: list[dict[str, Any]] = []
    tool: dict[str, Any] | None = None


class QuestionRepliedProps(BaseModel):
    sessionID: str = ""
    requestID: str = ""
    answers: list[dict[str, Any]] = []


class QuestionRejectedProps(BaseModel):
    sessionID: str = ""
    requestID: str = ""


# ---------------------------------------------------------------------------
# 9. PTY events
# ---------------------------------------------------------------------------


class PtyCreatedProps(BaseModel):
    info: dict[str, Any] = {}


class PtyUpdatedProps(BaseModel):
    info: dict[str, Any] = {}


class PtyExitedProps(BaseModel):
    id: str = ""
    exitCode: int = 0


class PtyDeletedProps(BaseModel):
    id: str = ""


# ---------------------------------------------------------------------------
# 10. File events
# ---------------------------------------------------------------------------


class FileEditedProps(BaseModel):
    file: str = ""


class FileWatcherUpdatedProps(BaseModel):
    file: str = ""
    event: str = ""


# ---------------------------------------------------------------------------
# 11. VCS events
# ---------------------------------------------------------------------------


class VcsBranchUpdatedProps(BaseModel):
    branch: str | None = None


# ---------------------------------------------------------------------------
# 12. LSP events
# ---------------------------------------------------------------------------


class LspUpdatedProps(BaseModel):
    pass


class LspClientDiagnosticsProps(BaseModel):
    serverID: str = ""
    path: str = ""


# ---------------------------------------------------------------------------
# 13. MCP events
# ---------------------------------------------------------------------------


class McpToolsChangedProps(BaseModel):
    server: str = ""


class McpBrowserOpenFailedProps(BaseModel):
    mcpName: str = ""
    url: str = ""


# ---------------------------------------------------------------------------
# 14. Installation events
# ---------------------------------------------------------------------------


class InstallationUpdatedProps(BaseModel):
    version: str = ""


class InstallationUpdateAvailableProps(BaseModel):
    version: str = ""


# ---------------------------------------------------------------------------
# 15. Project / Command / Todo / Workspace / Worktree / IDE
# ---------------------------------------------------------------------------


class ProjectUpdatedProps(BaseModel):
    pass


class CommandExecutedProps(BaseModel):
    name: str = ""
    sessionID: str = ""
    arguments: str = ""
    messageID: str = ""


class TodoUpdatedProps(BaseModel):
    sessionID: str = ""
    todos: list[dict[str, Any]] = []


class WorkspaceReadyProps(BaseModel):
    name: str = ""


class WorkspaceFailedProps(BaseModel):
    message: str = ""


class WorkspaceStatusProps(BaseModel):
    workspaceID: str = ""
    status: str = ""


class WorktreeReadyProps(BaseModel):
    name: str = ""
    branch: str | None = None


class WorktreeFailedProps(BaseModel):
    message: str = ""


class IdeInstalledProps(BaseModel):
    ide: str = ""


# ---------------------------------------------------------------------------
# 15. OpenCode 2.x events (``data`` payload instead of ``properties``)
# ---------------------------------------------------------------------------


class V2EventProps(BaseModel):
    """Base for v2 payloads: keeps unknown fields for forward compatibility."""

    model_config = ConfigDict(extra="allow")

    sessionID: str = ""


class SessionV2PromptedProps(V2EventProps):
    text: str = ""


class SessionV2InboxProps(V2EventProps):
    text: str = ""


class SessionV2RenamedProps(V2EventProps):
    title: str = ""


class SessionV2AgentSwitchedProps(V2EventProps):
    agent: str = ""


class SessionV2ModelSwitchedProps(V2EventProps):
    model: dict[str, Any] = {}


class SessionV2TextDeltaProps(V2EventProps):
    delta: str = ""


class SessionV2TextEndedProps(V2EventProps):
    text: str = ""


class SessionV2ReasoningDeltaProps(V2EventProps):
    reasoningID: str = ""
    delta: str = ""


class SessionV2ReasoningEndedProps(V2EventProps):
    reasoningID: str = ""
    text: str = ""


class SessionV2StepStartedProps(V2EventProps):
    agent: str = ""
    model: dict[str, Any] = {}
    snapshot: str | None = None


class SessionV2StepEndedProps(V2EventProps):
    finish: str = ""
    cost: float = 0.0
    tokens: dict[str, Any] = {}
    snapshot: str | None = None


class SessionV2StepFailedProps(V2EventProps):
    error: Any = None


class SessionV2UsageUpdatedProps(V2EventProps):
    cost: float = 0.0
    tokens: dict[str, Any] = {}


class SessionV2ExecutionFailedProps(V2EventProps):
    error: Any = None


class SessionV2ExecutionSucceededProps(V2EventProps):
    pass


class SessionV2ToolInputStartedProps(V2EventProps):
    callID: str = ""
    name: str = ""


class SessionV2ToolInputEndedProps(V2EventProps):
    callID: str = ""
    text: str = ""


class SessionV2ToolCalledProps(V2EventProps):
    callID: str = ""
    tool: str = ""
    input: dict[str, Any] = {}
    provider: dict[str, Any] = {}


class SessionV2ToolProgressProps(V2EventProps):
    callID: str = ""
    content: Any = []
    structured: Any = None


class SessionV2ToolSuccessProps(V2EventProps):
    callID: str = ""
    content: Any = []
    structured: Any = None
    provider: dict[str, Any] = {}


class SessionV2ToolFailedProps(V2EventProps):
    callID: str = ""
    error: Any = None
    provider: dict[str, Any] = {}


class SessionV2PermissionAskedProps(V2EventProps):
    id: str = ""
    permission: str = ""
    action: str = ""
    tool: dict[str, Any] | None = None


class ToolCallEvent(BaseModel):
    """Normalized tool invocation, derived from ``tool.called`` events."""

    call_id: str
    tool: str
    input: dict[str, Any] = {}


class ToolResultEvent(BaseModel):
    """Normalized tool outcome, derived from ``tool.success``/``tool.failed``."""

    call_id: str
    tool: str = ""
    output: str = ""
    error: Any = None


# Canonical 1.x names for v2 event types, used by ``StreamEvent.canonical_type``.
V2_TO_V1_TYPES: dict[str, str] = {
    "session.text.started": "session.next.text.started",
    "session.text.delta": "session.next.text.delta",
    "session.text.ended": "session.next.text.ended",
    "session.reasoning.started": "session.next.reasoning.started",
    "session.reasoning.delta": "session.next.reasoning.delta",
    "session.reasoning.ended": "session.next.reasoning.ended",
    "session.step.started": "session.next.step.started",
    "session.step.ended": "session.next.step.ended",
    "session.step.failed": "session.next.step.failed",
    "session.execution.succeeded": "session.next.step.ended",
    "session.execution.failed": "session.next.step.failed",
    "session.tool.input.started": "session.next.tool.input.started",
    "session.tool.input.delta": "session.next.tool.input.delta",
    "session.tool.input.ended": "session.next.tool.input.ended",
    "session.tool.called": "session.next.tool.called",
    "session.tool.progress": "session.next.tool.progress",
    "session.tool.success": "session.next.tool.success",
    "session.tool.failed": "session.next.tool.failed",
    "session.compaction.started": "session.next.compaction.started",
    "session.compaction.delta": "session.next.compaction.delta",
    "session.compaction.ended": "session.next.compaction.ended",
    "session.agent.switched": "session.next.agent.switched",
    "session.model.switched": "session.next.model.switched",
}


def iter_tool_events(events: Iterator[StreamEvent]) -> Iterator[ToolCallEvent | ToolResultEvent]:
    """Yield normalized tool calls/results from a stream of typed events.

    Results may arrive before their matching ``tool.called`` event is seen,
    so the tool name is back-filled from ``call_id`` when available.
    """
    tools: dict[str, str] = {}
    for event in events:
        kind = event.canonical_type
        props = event.properties
        call_id = str(props.get("callID", ""))
        if kind == "session.next.tool.called":
            tool = str(props.get("tool", ""))
            tools[call_id] = tool
            yield ToolCallEvent(call_id=call_id, tool=tool, input=props.get("input") or {})
        elif kind in ("session.next.tool.success", "session.next.tool.failed"):
            tool = str(props.get("tool", "")) or tools.get(call_id, "")
            content = props.get("content") or []
            if isinstance(content, str):
                output = content
            elif isinstance(content, list):
                output = "".join(
                    str(part.get("text", ""))
                    for part in content
                    if isinstance(part, dict)
                )
            else:
                output = ""
            output = output or str(props.get("structured") or "")
            yield ToolResultEvent(
                call_id=call_id,
                tool=tool,
                output=output,
                error=props.get("error"),
            )


# ---------------------------------------------------------------------------
# Union of all property models — for discriminated parsing
# ---------------------------------------------------------------------------

# Mapping from event type string to property model class
EVENT_PROPS_REGISTRY: dict[str, type[BaseModel]] = {
    # Server lifecycle
    "server.connected": ServerConnectedProps,
    "server.heartbeat": ServerHeartbeatProps,
    "server.instance.disposed": ServerInstanceDisposedProps,
    "global.disposed": GlobalDisposedProps,
    # Session lifecycle
    "session.created": SessionCreatedProps,
    "session.updated": SessionUpdatedProps,
    "session.deleted": SessionDeletedProps,
    "session.status": SessionStatusProps,
    "session.idle": SessionIdleProps,
    "session.diff": SessionDiffProps,
    "session.error": SessionErrorProps,
    "session.compacted": SessionCompactedProps,
    # Message & Part
    "message.updated": MessageUpdatedProps,
    "message.removed": MessageRemovedProps,
    "message.part.updated": MessagePartUpdatedProps,
    "message.part.removed": MessagePartRemovedProps,
    "message.part.delta": MessagePartDeltaProps,
    # Session.Next
    "session.next.agent.switched": SessionNextAgentSwitchedProps,
    "session.next.model.switched": SessionNextModelSwitchedProps,
    "session.next.prompted": SessionNextPromptedProps,
    "session.next.synthetic": SessionNextSyntheticProps,
    "session.next.shell.started": SessionNextShellStartedProps,
    "session.next.shell.ended": SessionNextShellEndedProps,
    "session.next.step.started": SessionNextStepStartedProps,
    "session.next.step.ended": SessionNextStepEndedProps,
    "session.next.step.failed": SessionNextStepFailedProps,
    "session.next.text.started": SessionNextTextStartedProps,
    "session.next.text.delta": SessionNextTextDeltaProps,
    "session.next.text.ended": SessionNextTextEndedProps,
    "session.next.reasoning.started": SessionNextReasoningStartedProps,
    "session.next.reasoning.delta": SessionNextReasoningDeltaProps,
    "session.next.reasoning.ended": SessionNextReasoningEndedProps,
    "session.next.tool.input.started": SessionNextToolInputStartedProps,
    "session.next.tool.input.delta": SessionNextToolInputDeltaProps,
    "session.next.tool.input.ended": SessionNextToolInputEndedProps,
    "session.next.tool.called": SessionNextToolCalledProps,
    "session.next.tool.progress": SessionNextToolProgressProps,
    "session.next.tool.success": SessionNextToolSuccessProps,
    "session.next.tool.failed": SessionNextToolFailedProps,
    "session.next.retried": SessionNextRetriedProps,
    "session.next.compaction.started": SessionNextCompactionStartedProps,
    "session.next.compaction.delta": SessionNextCompactionDeltaProps,
    "session.next.compaction.ended": SessionNextCompactionEndedProps,
    # Account
    "account.added": AccountAddedProps,
    "account.removed": AccountRemovedProps,
    "account.switched": AccountSwitchedProps,
    # Catalog
    "catalog.model.updated": CatalogModelUpdatedProps,
    "models-dev.refreshed": ModelsDevRefreshedProps,
    # Permission
    "permission.asked": PermissionAskedProps,
    "permission.replied": PermissionRepliedProps,
    # Question
    "question.asked": QuestionAskedProps,
    "question.replied": QuestionRepliedProps,
    "question.rejected": QuestionRejectedProps,
    # PTY
    "pty.created": PtyCreatedProps,
    "pty.updated": PtyUpdatedProps,
    "pty.exited": PtyExitedProps,
    "pty.deleted": PtyDeletedProps,
    # File
    "file.edited": FileEditedProps,
    "file.watcher.updated": FileWatcherUpdatedProps,
    # VCS
    "vcs.branch.updated": VcsBranchUpdatedProps,
    # LSP
    "lsp.updated": LspUpdatedProps,
    "lsp.client.diagnostics": LspClientDiagnosticsProps,
    # MCP
    "mcp.tools.changed": McpToolsChangedProps,
    "mcp.browser.open.failed": McpBrowserOpenFailedProps,
    # Installation
    "installation.updated": InstallationUpdatedProps,
    "installation.update-available": InstallationUpdateAvailableProps,
    # Project
    "project.updated": ProjectUpdatedProps,
    # Command
    "command.executed": CommandExecutedProps,
    # Todo
    "todo.updated": TodoUpdatedProps,
    # Workspace
    "workspace.ready": WorkspaceReadyProps,
    "workspace.failed": WorkspaceFailedProps,
    "workspace.status": WorkspaceStatusProps,
    # Worktree
    "worktree.ready": WorktreeReadyProps,
    "worktree.failed": WorktreeFailedProps,
    # IDE
    "ide.installed": IdeInstalledProps,
    # OpenCode 2.x — same SSE stream, ``data`` instead of ``properties``
    "session.prompted": SessionV2PromptedProps,
    "session.inbox.enqueued": SessionV2InboxProps,
    "session.inbox.delivered": SessionV2InboxProps,
    "session.renamed": SessionV2RenamedProps,
    "session.agent.switched": SessionV2AgentSwitchedProps,
    "session.model.switched": SessionV2ModelSwitchedProps,
    "session.text.started": SessionV2TextDeltaProps,
    "session.text.delta": SessionV2TextDeltaProps,
    "session.text.ended": SessionV2TextEndedProps,
    "session.reasoning.started": SessionV2ReasoningDeltaProps,
    "session.reasoning.delta": SessionV2ReasoningDeltaProps,
    "session.reasoning.ended": SessionV2ReasoningEndedProps,
    "session.step.started": SessionV2StepStartedProps,
    "session.step.ended": SessionV2StepEndedProps,
    "session.step.failed": SessionV2StepFailedProps,
    "session.usage.updated": SessionV2UsageUpdatedProps,
    "session.execution.succeeded": SessionV2ExecutionSucceededProps,
    "session.execution.failed": SessionV2ExecutionFailedProps,
    "session.tool.input.started": SessionV2ToolInputStartedProps,
    "session.tool.input.delta": SessionV2TextDeltaProps,
    "session.tool.input.ended": SessionV2ToolInputEndedProps,
    "session.tool.called": SessionV2ToolCalledProps,
    "session.tool.progress": SessionV2ToolProgressProps,
    "session.tool.success": SessionV2ToolSuccessProps,
    "session.tool.failed": SessionV2ToolFailedProps,
    "session.permission.asked": SessionV2PermissionAskedProps,
    "session.permission.replied": PermissionRepliedProps,
    "session.question.asked": QuestionAskedProps,
    "session.question.replied": QuestionRepliedProps,
    "session.question.rejected": QuestionRejectedProps,
    "session.compaction.started": SessionNextCompactionStartedProps,
    "session.compaction.delta": SessionNextCompactionDeltaProps,
    "session.compaction.ended": SessionNextCompactionEndedProps,
}


def parse_typed_event(data: str) -> StreamEvent:
    """Parse an SSE event line into a typed ``StreamEvent``.

    Works with both 1.x (``properties``) and 2.x (``data``) payloads. If the
    event type is known, the payload is validated against the corresponding
    ``*Props`` model; the original JSON is kept in ``StreamEvent.raw``.
    """
    raw = json.loads(data)
    event_type = raw.get("type", "")
    props_raw = _event_properties(raw)

    props_cls = EVENT_PROPS_REGISTRY.get(event_type)
    if props_cls is not None:
        props = props_cls.model_construct(**props_raw)
        props_dict: dict[str, Any] = props.model_dump()
    else:
        props_dict = dict(props_raw)

    return StreamEvent(
        id=raw.get("id", ""),
        type=event_type,
        properties=props_dict,
        raw=raw,
    )
