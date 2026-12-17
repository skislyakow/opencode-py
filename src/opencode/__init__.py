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
    RawResponse,
    StreamResult,
)
from opencode._server import OpencodeServer, create_opencode_server
from opencode._session import Session
from opencode._stream_events import (
    MessagePartDeltaProps,
    MessagePartUpdatedProps,
    MessageUpdatedProps,
    SessionStatusProps,
    StreamEvent,
    ToolCallEvent,
    ToolResultEvent,
    iter_tool_events,
    parse_stream_event,
    parse_typed_event,
)
from opencode._tools import ToolExecutor
from opencode._v2 import AsyncV2Client, V2Client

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
    "MessagePartDeltaProps",
    "MessagePartUpdatedProps",
    "MessageUpdatedProps",
    "SessionStatusProps",
    "StreamEvent",
    "ToolCallEvent",
    "ToolResultEvent",
    "iter_tool_events",
    "ToolExecutor",
    "SessionInfo",
    "SessionMessage",
    "UnprocessableEntityError",
    "UserMessage",
    "V2Client",
    "AsyncV2Client",
    "create_opencode_server",
    "opencode",
    "parse_stream_event",
    "parse_typed_event",
]
