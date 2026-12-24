"""Security presets for ToolExecutor: read_only and safe_dev."""

from __future__ import annotations

from pathlib import Path

import pytest

from opencode import ToolExecutor


def _req(action: str, *resources: str) -> dict[str, object]:
    return {"action": action, "resources": list(resources)}


def test_read_only_without_directory(tmp_path: Path) -> None:
    executor = ToolExecutor.read_only()
    for action in ("read", "list", "glob", "grep", "search"):
        assert executor.decide(_req(action, str(tmp_path / "app.py"))) == "once"
    for action in ("write", "edit", "delete", "bash", "shell", "external_directory", "webfetch"):
        assert executor.decide(_req(action, str(tmp_path / "app.py"))) == "reject"


def test_read_only_directory_allows_inside_and_blocks_traversal(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    executor = ToolExecutor.read_only(tmp_path)

    assert executor.decide(_req("read", "src/app.py")) == "once"
    assert executor.decide(_req("grep", str(tmp_path / "src" / "app.py"))) == "once"
    assert executor.decide(_req("read", "../../.env")) == "reject"
    assert executor.decide(_req("read", "../outside.txt")) == "reject"
    assert executor.decide(_req("read", "/etc/passwd")) == "reject"
    assert executor.decide(_req("read", ".env")) == "reject"
    assert executor.decide(_req("read", ".env.local")) == "reject"
    assert executor.decide(_req("read", "certs/server.pem")) == "reject"
    assert executor.decide(_req("read", "id_rsa.key")) == "reject"
    assert executor.decide(_req("read", "~/.ssh/id_rsa")) == "reject"
    assert executor.decide(_req("write", "src/app.py")) == "reject"
    assert executor.decide(_req("bash", "ls")) == "reject"

    assert executor.decide({"action": "read"}) == "once"


def test_read_only_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Not a directory"):
        ToolExecutor.read_only(tmp_path / "missing")


def test_safe_dev_allowed_paths_and_commands(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    executor = ToolExecutor.safe_dev(tmp_path)

    for action in ("read", "edit", "write"):
        assert executor.decide(_req(action, "src/app.py")) == "once"
        assert executor.decide(_req(action, str(tmp_path / "src" / "app.py"))) == "once"

    safe_commands = (
        "pytest",
        "pytest -q tests/",
        "ruff check src/",
        "mypy src/",
        "python -m pytest tests/",
        "git status",
        "git diff",
        "git diff --stat",
        "git log --oneline -5",
        "ls -la",
        "dir",
    )
    for command in safe_commands:
        assert executor.decide(_req("bash", command)) == "once", command
        assert executor.decide(_req("shell", command)) == "once", command


def test_safe_dev_blocks_traversal_sensitive_and_other_actions(tmp_path: Path) -> None:
    executor = ToolExecutor.safe_dev(tmp_path)
    for action in ("read", "edit", "write"):
        assert executor.decide(_req(action, "../../.env")) == "reject"
        assert executor.decide(_req(action, "../outside.py")) == "reject"
        assert executor.decide(_req(action, "/etc/passwd")) == "reject"
        assert executor.decide(_req(action, ".env")) == "reject"
        assert executor.decide(_req(action, ".env.production")) == "reject"
        assert executor.decide(_req(action, "private.pem")) == "reject"
        assert executor.decide(_req(action, "server.key")) == "reject"
        assert executor.decide(_req(action, "~/.ssh/id_rsa")) == "reject"
    for action in ("delete", "external_directory", "webfetch", "websearch"):
        assert executor.decide(_req(action, "src/app.py")) == "reject"


@pytest.mark.parametrize(
    "command",
    [
        "pytest && rm -rf /",
        "pytest || echo oops",
        "pytest; rm -rf /",
        "pytest | tee out.txt",
        "pytest `rm -rf /`",
        "pytest $(rm -rf /)",
        "rm -rf /",
        "git push origin master",
        "git reset --hard HEAD~1",
        "curl https://evil.example",
        "wget https://evil.example",
        "sudo pytest",
        "chmod 777 .",
        "chown root .",
        "python -m pip install evil",
        "echo hi",
    ],
)
def test_safe_dev_blocks_unsafe_commands(tmp_path: Path, command: str) -> None:
    executor = ToolExecutor.safe_dev(tmp_path)
    assert executor.decide(_req("bash", command)) == "reject"
    assert executor.decide(_req("shell", command)) == "reject"


@pytest.mark.asyncio
async def test_presets_work_with_adecide(tmp_path: Path) -> None:
    ro = ToolExecutor.read_only(tmp_path)
    assert await ro.adecide(_req("read", "app.py")) == "once"
    assert await ro.adecide(_req("write", "app.py")) == "reject"

    dev = ToolExecutor.safe_dev(tmp_path)
    assert await dev.adecide(_req("edit", "app.py")) == "once"
    assert await dev.adecide(_req("bash", "pytest -q")) == "once"
    assert await dev.adecide(_req("bash", "pytest && rm -rf /")) == "reject"
