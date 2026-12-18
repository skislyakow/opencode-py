from opencode._async_client import AsyncOpendcodeClient
from opencode._async_opencode import AsyncOpendcode, async_opencode
from opencode._async_session import AsyncSession
from opencode._client import OpencodeClient
from opencode._errors import (
    APIConnectionError,
    APIError,
    APIResponseValidationError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    BinaryNotFoundError,
    ConflictError,
    InternalServerError,
    ModelNotFoundError,
    NotFoundError,
    OpencodeError,
    PermissionDeniedError,
    RateLimitError,
    ServerStartupTimeoutError,
    UnprocessableEntityError,
)
from opencode._logs import setup_logging
from opencode._mcp_bridge import MCPToolBridge
from opencode._models import (
    AssistantMessage,
    AssistantMessageReasoning,
    AssistantMessageText,
    AssistantMessageTool,
    SessionInfo,
    SessionMessage,
    UserMessage,
)
from opencode._opencode import Opencode, opencode
from opencode._response_models import (
    AsyncStreamResult,
    OpencodeResponse,
    PageResponse,
    RawResponse,
    SessionResponse,
    StreamResult,
)
from opencode._server import OpencodeServer, create_opencode_server
from opencode._session import Session
from opencode._session_state import (
    ExecutionFailure,
    SessionState,
    classify_failure,
)
from opencode._stream_events import (
    EVENT_PROPS_REGISTRY,
    SessionExecutionFailedProps,
    SessionStatusProps,
    SessionTextDeltaProps,
    StreamEvent,
    ToolCallEvent,
    ToolResultEvent,
    iter_tool_events,
    parse_stream_event,
    parse_typed_event,
)
from opencode._tools import ToolExecutor

setup_logging()

try:
    from importlib.metadata import version as _version

    __version__ = _version("opencode-py")
except:  # noqa: E722
    __version__ = "0.0.0"

__all__ = [
    "AsyncStreamResult",
    "StreamResult",
    "APIError",
    "APIConnectionError",
    "APIResponseValidationError",
    "APIStatusError",
    "APITimeoutError",
    "AuthenticationError",
    "AssistantMessage",
    "AssistantMessageReasoning",
    "AssistantMessageText",
    "AssistantMessageTool",
    "AsyncOpendcode",
    "AsyncOpendcodeClient",
    "AsyncSession",
    "async_opencode",
    "BadRequestError",
    "BinaryNotFoundError",
    "ConflictError",
    "InternalServerError",
    "NotFoundError",
    "ModelNotFoundError",
    "MCPToolBridge",
    "Opencode",
    "OpencodeClient",
    "OpencodeError",
    "OpencodeResponse",
    "OpencodeServer",
    "PermissionDeniedError",
    "RawResponse",
    "RateLimitError",
    "ServerStartupTimeoutError",
    "Session",
    "SessionState",
    "ExecutionFailure",
    "classify_failure",
    "EVENT_PROPS_REGISTRY",
    "PageResponse",
    "SessionExecutionFailedProps",
    "SessionResponse",
    "SessionStatusProps",
    "SessionTextDeltaProps",
    "StreamEvent",
    "ToolCallEvent",
    "ToolResultEvent",
    "iter_tool_events",
    "ToolExecutor",
    "SessionInfo",
    "SessionMessage",
    "UnprocessableEntityError",
    "UserMessage",
    "create_opencode_server",
    "opencode",
    "parse_stream_event",
    "parse_typed_event",
]
