from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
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
    ):
        self._permissions = {**DEFAULT_PERMISSIONS, **(permissions or {})}
        self._confirm = confirm or _default_confirm

    def _raw_decide(self, request: dict[str, Any]) -> Decision | Awaitable[Decision]:
        action = str(request.get("action", ""))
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
