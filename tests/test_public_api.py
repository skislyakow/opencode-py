"""Public API surface: canonical names, re-export modules and legacy aliases."""

from __future__ import annotations

import importlib
from dataclasses import is_dataclass

import pytest
from pydantic import BaseModel

import opencode
from opencode import (
    AsyncOpencode,
    AsyncOpencodeClient,
    AsyncSession,
    Opencode,
    OpencodeClient,
    OpencodeResponse,
    Session,
    StreamEvent,
    ToolCallEvent,
    iter_tool_events,
    parse_stream_event,
    parse_typed_event,
)
from opencode import events as public_events
from opencode import models as public_models

LEGACY = [
    ("AsyncOpendcode", "AsyncOpencode", AsyncOpencode),
    ("AsyncOpendcodeClient", "AsyncOpencodeClient", AsyncOpencodeClient),
    ("OpendcodeResponse", "OpencodeResponse", OpencodeResponse),
]


@pytest.mark.parametrize("old,new,canonical", LEGACY)
def test_legacy_names_warn_and_resolve(old: str, new: str, canonical: type) -> None:
    with pytest.warns(DeprecationWarning, match=new):
        resolved = getattr(opencode, old)
    assert resolved is canonical

    with pytest.warns(DeprecationWarning, match=new):
        imported = getattr(importlib.import_module("opencode"), old)
    assert imported is canonical


@pytest.mark.parametrize(
    "module,old,canonical",
    [
        ("opencode._async_opencode", "AsyncOpendcode", AsyncOpencode),
        ("opencode._async_client", "AsyncOpendcodeClient", AsyncOpencodeClient),
        ("opencode._response_models", "OpendcodeResponse", OpencodeResponse),
        ("opencode.models", "OpendcodeResponse", OpencodeResponse),
    ],
)
def test_legacy_names_in_submodules_warn(module: str, old: str, canonical: type) -> None:
    with pytest.warns(DeprecationWarning):
        assert getattr(importlib.import_module(module), old) is canonical


def test_canonical_classes_are_exported_without_warnings() -> None:
    assert Opencode is opencode.Opencode
    assert AsyncOpencode is opencode.AsyncOpencode
    assert OpencodeClient is opencode.OpencodeClient
    assert AsyncOpencodeClient is opencode.AsyncOpencodeClient
    assert OpencodeResponse is opencode.OpencodeResponse
    assert is_dataclass(OpencodeResponse)
    assert Session is opencode.Session
    assert AsyncSession is opencode.AsyncSession


def test_models_module_exports_all_response_models() -> None:
    expected = {
        "StreamResult",
        "AsyncStreamResult",
        "RawResponse",
        "OpencodeResponse",
        "OpencodeBaseModel",
        "PageResponse",
        "ServerInfoResponse",
        "LocationResponse",
        "SessionResponse",
        "PromptResponse",
        "AgentResponse",
        "ModelV2Info",
        "ProviderV2Info",
        "IntegrationResponse",
        "MCPServerResponse",
        "CredentialResponse",
        "ProjectResponse",
        "PermissionRequestResponse",
        "FormResponse",
        "FileSystemEntry",
        "CommandResponse",
        "SkillResponse",
        "PtyResponse",
        "ShellResponse",
        "VcsInfo",
        "VcsFileStatus",
        "VcsBranchList",
        "FileDiffResponse",
        "WorktreeResponse",
        "ConfigEntry",
        "ConfigShellOption",
    }
    assert expected <= set(public_models.__all__)
    for name in public_models.__all__:
        obj = getattr(public_models, name)
        assert isinstance(obj, type)
    assert public_models.SessionResponse is opencode._response_models.SessionResponse


def test_events_module_exports_props_and_helpers() -> None:
    required = {
        "StreamEvent",
        "ToolCallEvent",
        "ToolResultEvent",
        "iter_tool_events",
        "parse_stream_event",
        "parse_typed_event",
        "EVENT_PROPS_REGISTRY",
        "SessionTextDeltaProps",
        "SessionReasoningDeltaProps",
        "SessionToolCalledProps",
        "SessionExecutionFailedProps",
        "PermissionAskedProps",
        "SessionStatusProps",
    }
    assert required <= set(public_events.__all__)
    props = [n for n in public_events.__all__ if n.endswith("Props")]
    assert len(props) >= 90
    for name in props:
        assert issubclass(getattr(public_events, name), BaseModel)
    assert public_events.StreamEvent is StreamEvent
    assert public_events.ToolCallEvent is ToolCallEvent
    assert public_events.iter_tool_events is iter_tool_events
    assert public_events.parse_stream_event is parse_stream_event
    assert public_events.parse_typed_event is parse_typed_event


def test_event_parsers_work_from_public_module() -> None:
    raw = '{"id": "e1", "type": "session.text.delta", "data": {"sessionID": "ses_1", "delta": "Hi"}}'
    assert public_events.parse_stream_event(raw).properties["delta"] == "Hi"
    assert public_events.parse_typed_event(raw).properties["delta"] == "Hi"
