from __future__ import annotations

import inspect
import shlex
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

Permission = str
PERMIT_ALLOW: Permission = "allow"
PERMIT_ASK: Permission = "ask"
PERMIT_DENY: Permission = "deny"

# Keyed by the permission ``action`` the server asks about (usually the tool name).
DEFAULT_PERMISSIONS: dict[str, Permission] = {
    "bash": PERMIT_ASK,
    "shell": PERMIT_ASK,
}

Decision = bool | str
ConfirmCallback = Callable[[str, dict[str, Any]], Decision | Awaitable[Decision]]


def _default_confirm(action: str, request: dict[str, Any]) -> bool:
    resources = ", ".join(request.get("resources", []))
    print(f"\n\033[33m[Permission] {action}: {resources}\033[0m")
    answer = input("  Allow? [Y/n] ").strip().lower()
    return answer not in ("n", "no")


def _normalize(decision: Decision) -> str:
    """Map a user callback result to the server's ``decision`` field."""
    if isinstance(decision, bool):
        return "once" if decision else "reject"
    value = str(decision).lower()
    return value if value in ("once", "always", "reject") else "reject"


# Tool permission actions emitted by the opencode v2 server.
_READ_ACTIONS = frozenset({"read", "list", "glob", "grep", "search"})
_WRITE_ACTIONS = frozenset({"edit", "write"})
_SHELL_ACTIONS = frozenset({"bash", "shell"})

_SAFE_COMMANDS = frozenset({"pytest", "ruff", "mypy", "ls", "dir"})
_SAFE_GIT = frozenset({"status", "diff", "log"})
_SHELL_OPERATORS = ("&&", "||", ";", "|", "`", "$(")
_DANGEROUS_TOKENS = frozenset({"rm", "curl", "wget", "sudo", "chmod", "chown"})
_DANGEROUS_SEQUENCES: tuple[tuple[str, ...], ...] = (
    ("git", "push"),
    ("git", "reset", "--hard"),
)


def _resolve_root(directory: str | Path) -> Path:
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Not a directory: {directory}")
    return root


def _is_sensitive(path: Path, raw: str) -> bool:
    lowered = raw.lower().replace("\\", "/")
    if (
        ".ssh" in [p.lower() for p in path.parts]
        or "/.ssh/" in lowered
        or lowered.startswith(".ssh/")
    ):
        return True
    name = path.name.lower()
    raw_name = lowered.rsplit("/", 1)[-1]
    for candidate in (name, raw_name):
        if candidate == ".env" or candidate.startswith(".env."):
            return True
        if candidate.endswith((".pem", ".key")):
            return True
    return False


def _request_paths(request: dict[str, Any]) -> list[str]:
    paths = [item for item in request.get("resources") or [] if isinstance(item, str)]
    metadata = request.get("metadata")
    if isinstance(metadata, dict):
        for key in ("filepath", "path", "file"):
            value = metadata.get(key)
            if isinstance(value, str):
                paths.append(value)
    return paths


def _paths_allowed(request: dict[str, Any], root: Path) -> bool:
    raw_paths = _request_paths(request)
    if not raw_paths:
        return True
    for raw in raw_paths:
        candidate = Path(raw).expanduser()
        resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if _is_sensitive(resolved, raw) or not resolved.is_relative_to(root):
            return False
    return True


def _command_allowed(request: dict[str, Any]) -> bool:
    raw = " ".join(_request_paths(request))
    if not raw.strip():
        metadata = request.get("metadata")
        if isinstance(metadata, dict) and isinstance(metadata.get("command"), str):
            raw = metadata["command"]
    if not raw.strip() or any(op in raw for op in _SHELL_OPERATORS):
        return False
    try:
        tokens = shlex.split(raw)
    except ValueError:
        return False
    if not tokens:
        return False
    lowered = [t.lower() for t in tokens]
    if any(t in _DANGEROUS_TOKENS for t in lowered):
        return False
    if any(
        lowered[i : i + len(seq)] == list(seq)
        for seq in _DANGEROUS_SEQUENCES
        for i in range(len(lowered))
    ):
        return False
    if lowered[0] in _SAFE_COMMANDS:
        return True
    if lowered[0] in ("python", "python3") and lowered[1:3] == ["-m", "pytest"]:
        return True
    if lowered[0] == "git" and len(lowered) >= 2 and lowered[1] in _SAFE_GIT:
        return True
    return False


class ToolExecutor:
    """Answers permission requests raised by the opencode server while it runs tools.

    Tools execute on the server. When a permission rule says ``ask``, the server
    emits ``permission.asked``; the session forwards it here. ``permissions``
    maps an action (``shell``, ``edit``, ...) to ``allow``, ``ask`` or ``deny``.

    ``confirm`` may be a plain function or an async callable — the latter lets a
    Textual UI show a modal dialog instead of blocking on ``input()``. Use
    :meth:`adecide` from ``AsyncSession`` and :meth:`decide` from ``Session``.
    """

    def __init__(
        self,
        permissions: dict[str, Permission] | None = None,
        confirm: ConfirmCallback | None = None,
        *,
        _check: Callable[[str, dict[str, Any]], bool] | None = None,
    ):
        self._permissions = {**DEFAULT_PERMISSIONS, **(permissions or {})}
        self._confirm = confirm or _default_confirm
        self._check = _check

    @classmethod
    def read_only(cls, directory: str | Path | None = None) -> ToolExecutor:
        """Allow only local read tools; reject writes, shells and every other action.

        With *directory*, file paths must resolve inside it and sensitive files
        (``.env``, ``.env.*``, ``*.pem``, ``*.key``, ``~/.ssh/*``) are blocked.
        """
        root = _resolve_root(directory) if directory is not None else None

        def check(action: str, request: dict[str, Any]) -> bool:
            if action not in _READ_ACTIONS:
                return False
            return root is None or _paths_allowed(request, root)

        return cls(_check=check)

    @classmethod
    def safe_dev(cls, directory: str | Path) -> ToolExecutor:
        """Allow reads/edits inside *directory* and a short allowlist of dev commands.

        Path traversal and sensitive files are blocked; shell commands may not
        chain operators or run dangerous utilities. Everything else is rejected.
        """
        root = _resolve_root(directory)

        def check(action: str, request: dict[str, Any]) -> bool:
            if action in _READ_ACTIONS or action in _WRITE_ACTIONS:
                return _paths_allowed(request, root)
            if action in _SHELL_ACTIONS:
                return _command_allowed(request)
            return False

        return cls(_check=check)

    def _raw_decide(self, request: dict[str, Any]) -> Decision | Awaitable[Decision]:
        action = str(request.get("action", ""))
        if self._check is not None:
            return "once" if self._check(action, request) else "reject"
        permit = self._permissions.get(action, PERMIT_ALLOW)
        if permit == PERMIT_DENY:
            return "reject"
        if permit == PERMIT_ASK:
            return self._confirm(action, request)
        return "once"

    def decide(self, request: dict[str, Any]) -> str:
        """Sync decision. Raises ``TypeError`` if *confirm* is async."""
        result = self._raw_decide(request)
        if inspect.isawaitable(result):
            cast(Any, result).close()
            raise TypeError(
                "Async permission callback needs AsyncSession; "
                "await ToolExecutor.adecide() instead"
            )
        return _normalize(result)

    async def adecide(self, request: dict[str, Any]) -> str:
        """Async decision — awaits an async *confirm* callback when needed."""
        result = self._raw_decide(request)
        if inspect.isawaitable(result):
            result = await result
        return _normalize(result)
