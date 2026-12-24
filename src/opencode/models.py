"""Public Pydantic response models and result wrappers.

Re-exports every response type from the private ``_response_models`` module so
applications can write ``from opencode.models import SessionResponse`` instead
of importing from a private module.
"""

from __future__ import annotations

import warnings
from typing import Any

from opencode._response_models import (
    AgentResponse,
    AsyncStreamResult,
    CommandResponse,
    ConfigEntry,
    ConfigShellOption,
    CredentialResponse,
    FileDiffResponse,
    FileSystemEntry,
    FormResponse,
    IntegrationResponse,
    LocationResponse,
    MCPServerResponse,
    ModelV2Info,
    OpencodeBaseModel,
    OpencodeResponse,
    PageResponse,
    PermissionRequestResponse,
    ProjectResponse,
    PromptResponse,
    ProviderV2Info,
    PtyResponse,
    RawResponse,
    ServerInfoResponse,
    SessionResponse,
    ShellResponse,
    SkillResponse,
    StreamResult,
    VcsBranchList,
    VcsFileStatus,
    VcsInfo,
    WorktreeResponse,
)

__all__ = [
    "AgentResponse",
    "AsyncStreamResult",
    "CommandResponse",
    "ConfigEntry",
    "ConfigShellOption",
    "CredentialResponse",
    "FileDiffResponse",
    "FileSystemEntry",
    "FormResponse",
    "IntegrationResponse",
    "LocationResponse",
    "MCPServerResponse",
    "ModelV2Info",
    "OpencodeBaseModel",
    "OpencodeResponse",
    "PageResponse",
    "PermissionRequestResponse",
    "ProjectResponse",
    "PromptResponse",
    "ProviderV2Info",
    "PtyResponse",
    "RawResponse",
    "ServerInfoResponse",
    "SessionResponse",
    "ShellResponse",
    "SkillResponse",
    "StreamResult",
    "VcsBranchList",
    "VcsFileStatus",
    "VcsInfo",
    "WorktreeResponse",
]


def __getattr__(name: str) -> Any:
    if name == "OpendcodeResponse":
        warnings.warn(
            "OpendcodeResponse is deprecated (typo); use OpencodeResponse instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return OpencodeResponse
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
