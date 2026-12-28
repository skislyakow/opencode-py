"""CLI backward compatibility and the `opencode-py review` subcommand."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from opencode import ReviewIssue, ReviewVerdict
from opencode.__main__ import _gitlab_token, _parse_gitlab_mr_url, main

PATCH = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"
APPROVED = ReviewVerdict(approved=True, summary="Looks good")
CRITICAL = ReviewVerdict(
    approved=False,
    summary="Blocking bug",
    issues=[
        ReviewIssue(
            severity="critical",
            file="app.py",
            line=4,
            description="Division by zero",
            suggestion="Guard denominator",
        )
    ],
)
MINOR_ONLY = ReviewVerdict(
    approved=True,
    summary="Minor nit",
    issues=[ReviewIssue(severity="minor", file="app.py", description="Rename variable")],
)


def _setup(
    monkeypatch: pytest.MonkeyPatch,
    *,
    git_outputs: dict[tuple[str, ...], str] | None = None,
    verdict: ReviewVerdict = APPROVED,
    cost: float = 0.0,
) -> tuple[list[list[str]], MagicMock, MagicMock, MagicMock]:
    git_calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        git_calls.append(cmd)
        return SimpleNamespace(stdout=(git_outputs or {}).get(tuple(cmd), ""), stderr="")

    fake_session = MagicMock()
    fake_session.status.return_value.cost = cost
    fake_reviewer = MagicMock()
    fake_reviewer.review_diff.return_value = verdict
    fake_reviewer.sessions = [fake_session]

    ai_cls = MagicMock()
    ai_cls.return_value.__enter__.return_value = MagicMock()
    reviewer_cls = MagicMock(return_value=fake_reviewer)

    monkeypatch.setattr("opencode.__main__.subprocess.run", fake_run)
    monkeypatch.setattr("opencode.__main__.Opencode", ai_cls)
    monkeypatch.setattr("opencode.__main__.CodeReviewer", reviewer_cls)
    return git_calls, reviewer_cls, fake_reviewer, ai_cls


def test_one_shot_backward_compatibility(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}
    fake = MagicMock(return_value="Hello back")

    def fake_opencode(prompt: str, **kwargs: object) -> str:
        seen["prompt"] = prompt
        seen.update(kwargs)
        return fake(prompt)

    monkeypatch.setattr("opencode.__main__.opencode", fake_opencode)
    main(
        [
            "Hello",
            "--model",
            "opencode/big-pickle",
            "--auto-tools",
            "--keep",
            "-d",
            "/tmp",
            "-p",
            "4096",
        ]
    )
    assert seen == {
        "prompt": "Hello",
        "keep": True,
        "auto_tools": True,
        "model": "opencode/big-pickle",
        "directory": "/tmp",
        "port": 4096,
    }
    assert "Hello back" in capsys.readouterr().out


def test_review_staged(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git_calls, reviewer_cls, fake_reviewer, _ = _setup(
        monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}
    )
    main(["review", "--staged", "-t", "Fix bug", "-m", "opencode/big-pickle"])
    assert git_calls == [["git", "diff", "--cached"]]
    assert reviewer_cls.call_args.kwargs["config"].reviewer_model == "opencode/big-pickle"
    assert fake_reviewer.review_diff.call_args.kwargs["directory"] == Path.cwd().resolve()
    assert fake_reviewer.review_diff.call_args.kwargs["task"] == "Fix bug"
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH
    assert "APPROVED" in capsys.readouterr().out


def test_review_base(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git_calls, reviewer_cls, fake_reviewer, _ = _setup(
        monkeypatch, git_outputs={("git", "diff", "main...HEAD"): PATCH}
    )
    main(["review", "--base", "main"])
    assert git_calls == [["git", "diff", "main...HEAD"]]
    assert reviewer_cls.call_args.kwargs["config"].reviewer_model == "opencode/big-pickle"
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH
    assert "Looks good" in capsys.readouterr().out


@pytest.mark.parametrize("fmt", ["json", "markdown", "text"])
def test_review_formats(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    _setup(
        monkeypatch,
        git_outputs={("git", "diff", "--cached"): PATCH},
        verdict=CRITICAL,
        cost=0.0123,
    )
    with pytest.raises(SystemExit) as exc:
        main(["review", "--staged", "--format", fmt])
    assert exc.value.code == 1  # default --fail-on critical
    out = capsys.readouterr().out
    if fmt == "json":
        assert ReviewVerdict.model_validate_json(out) == CRITICAL
    elif fmt == "markdown":
        assert "## Code Review" in out
        assert "| critical | app.py | 4 | Division by zero | Guard denominator |" in out
        assert "$0.0123" in out
    else:
        assert "❌ CHANGES REQUESTED" in out
        assert "[CRITICAL] app.py:4" in out
        assert "Division by zero" in out
        assert "→ Guard denominator" in out
        assert "Cost: $0.0123" in out
        assert "1 critical" in out


def test_review_fail_on_levels(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}, verdict=MINOR_ONLY)
    main(["review", "--staged", "--fail-on", "critical"])
    assert "APPROVED" in capsys.readouterr().out

    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}, verdict=CRITICAL)
    main(["review", "--staged", "--fail-on", "none"])
    assert "CHANGES REQUESTED" in capsys.readouterr().out

    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}, verdict=CRITICAL)
    with pytest.raises(SystemExit) as exc:
        main(["review", "--staged", "--fail-on", "major"])
    assert exc.value.code == 1


def test_review_default_falls_back_to_staged(monkeypatch: pytest.MonkeyPatch) -> None:
    git_calls, _, fake_reviewer, _ = _setup(
        monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}
    )
    main(["review"])
    assert git_calls == [["git", "diff", "HEAD"], ["git", "diff", "--cached"]]
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH


def test_review_empty_diff_skips_llm(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, _, ai_cls = _setup(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        main(["review"])
    assert exc.value.code == 0
    assert "No changes to review" in capsys.readouterr().out
    ai_cls.assert_not_called()


def test_review_git_error_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        raise subprocess.CalledProcessError(128, cmd, stderr="fatal: not a git repository")

    monkeypatch.setattr("opencode.__main__.subprocess.run", failing_run)
    with pytest.raises(SystemExit) as exc:
        main(["review", "--staged"])
    assert exc.value.code == 2
    assert "not a git repository" in capsys.readouterr().err


def test_review_json_is_script_friendly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}, verdict=APPROVED)
    main(["review", "--staged", "-f", "json"])
    assert json.loads(capsys.readouterr().out)["approved"] is True


class _FakeHttpxClient:
    def __init__(self, handler: Any):
        self.handler = handler
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def __enter__(self) -> _FakeHttpxClient:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self.calls.append((method, url, kwargs))
        return self.handler(method, url, kwargs)


def _response(method: str, url: str, *, status: int = 200, payload: Any = None) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request(method, url))


def _setup_gitlab(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
    *,
    token: str | None = "glpat-test",
    verdict: ReviewVerdict = APPROVED,
) -> tuple[_FakeHttpxClient, list[list[str]], MagicMock, MagicMock]:
    git_calls, _, fake_reviewer, ai_cls = _setup(monkeypatch, verdict=verdict)
    client = _FakeHttpxClient(handler)
    monkeypatch.setattr("opencode.__main__.httpx.Client", lambda **kwargs: client)
    if token:
        monkeypatch.setenv("GITLAB_TOKEN", token)
    else:
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        monkeypatch.delenv("GL_TOKEN", raising=False)
    return client, git_calls, fake_reviewer, ai_cls


def test_parse_gitlab_mr_url_nested_groups() -> None:
    host, project, iid = _parse_gitlab_mr_url(
        "https://gitlab.example.com/org/team/subteam/project/-/merge_requests/42?tab=diffs#notes"
    )
    assert host == "https://gitlab.example.com"
    assert project == "org%2Fteam%2Fsubteam%2Fproject"
    assert iid == 42


def test_gitlab_mr_diff_and_context(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        if url.endswith("/merge_requests/42"):
            return _response(
                method, url, payload={"title": "Fix login", "description": "Closes #7"}
            )
        if url.endswith("/changes"):
            return _response(
                method,
                url,
                payload={
                    "changes": [
                        {
                            "old_path": "app.py",
                            "new_path": "app.py",
                            "diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y",
                        },
                        {
                            "old_path": "new.txt",
                            "new_path": "new.txt",
                            "new_file": True,
                            "diff": "@@ -0,0 +1 @@\n+hello",
                        },
                        {
                            "old_path": "old.txt",
                            "new_path": "old.txt",
                            "deleted_file": True,
                            "diff": "@@ -1 +0,0 @@\n-bye",
                        },
                    ]
                },
            )
        return _response(method, url, status=404)

    client, git_calls, fake_reviewer, _ = _setup_gitlab(monkeypatch, handler)
    main(
        [
            "review",
            "--mr",
            "https://gitlab.example.com/org/team/subteam/project/-/merge_requests/42",
            "-t",
            "PR context",
        ]
    )
    assert git_calls == []  # no local git needed
    assert len(client.calls) == 2
    assert client.calls[0][2]["headers"] == {"PRIVATE-TOKEN": "glpat-test"}
    diff = fake_reviewer.review_diff.call_args.args[0]
    assert "--- a/app.py\n+++ b/app.py" in diff
    assert "--- /dev/null\n+++ b/new.txt" in diff
    assert "--- a/old.txt\n+++ /dev/null" in diff
    task = fake_reviewer.review_diff.call_args.kwargs["task"]
    assert "PR context" in task
    assert "MR title: Fix login" in task
    assert "Closes #7" in task
    assert "APPROVED" in capsys.readouterr().out


def test_gitlab_mr_post_comment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        if url.endswith("/merge_requests/7"):
            return _response(method, url, payload={"title": "MR", "description": ""})
        if url.endswith("/changes"):
            return _response(
                method,
                url,
                payload={
                    "changes": [
                        {"old_path": "a.py", "new_path": "a.py", "diff": "@@ -1 +1 @@\n-a\n+b"}
                    ]
                },
            )
        if url.endswith("/notes"):
            return _response(method, url, status=201, payload={"id": 1})
        return _response(method, url, status=404)

    client, _, fake_reviewer, _ = _setup_gitlab(monkeypatch, handler, verdict=CRITICAL)
    with pytest.raises(SystemExit) as exc:
        main(
            ["review", "--mr", "https://gl.test/g/p/-/merge_requests/7", "--post", "-f", "markdown"]
        )
    assert exc.value.code == 1
    notes = [c for c in client.calls if c[0] == "POST" and c[1].endswith("/notes")]
    assert len(notes) == 1
    assert notes[0][2]["headers"] == {"PRIVATE-TOKEN": "glpat-test"}
    assert "Division by zero" in notes[0][2]["json"]["body"]
    assert "## Code Review" in notes[0][2]["json"]["body"]
    assert fake_reviewer.review_diff.called


def test_gitlab_mr_401_without_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        return _response(method, url, status=401, payload={"message": "401 Unauthorized"})

    client, _, _, ai_cls = _setup_gitlab(monkeypatch, handler, token=None)
    with pytest.raises(SystemExit) as exc:
        main(["review", "--mr", "https://gl.test/g/p/-/merge_requests/7"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "GITLAB_TOKEN" in err
    assert "read_api" in err
    assert "PRIVATE-TOKEN" not in client.calls[0][2]["headers"]
    ai_cls.assert_not_called()


def test_gitlab_mr_diffs_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        if url.endswith("/merge_requests/3"):
            return _response(method, url, payload={"title": "T", "description": "D"})
        if url.endswith("/changes"):
            return _response(method, url, status=404)
        if url.endswith("/diffs"):
            return _response(
                method,
                url,
                payload=[{"old_path": "x.py", "new_path": "x.py", "diff": "@@ -1 +1 @@\n-1\n+2"}],
            )
        return _response(method, url, status=404)

    client, _, fake_reviewer, _ = _setup_gitlab(monkeypatch, handler)
    main(["review", "--mr", "https://gl.test/g/p/-/merge_requests/3"])
    assert [c[1].rsplit("/", 1)[-1] for c in client.calls] == ["3", "changes", "diffs"]
    assert "--- a/x.py" in fake_reviewer.review_diff.call_args.args[0]


def test_diff_file_stdin_and_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, fake_reviewer, ai_cls = _setup(monkeypatch)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(read=lambda: PATCH))
    main(["review", "--diff-file", "-"])
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH
    assert "APPROVED" in capsys.readouterr().out

    ai_cls.reset_mock()
    monkeypatch.setattr("sys.stdin", SimpleNamespace(read=lambda: "  \n"))
    with pytest.raises(SystemExit) as exc:
        main(["review", "--diff-file", "-"])
    assert exc.value.code == 0
    assert "No changes to review" in capsys.readouterr().out
    ai_cls.assert_not_called()


def test_diff_file_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(PATCH)
    _, _, fake_reviewer, _ = _setup(monkeypatch)
    main(["review", "--diff-file", str(diff_path)])
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH


def test_gitlab_token_rejects_glab_help_and_uses_host_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    monkeypatch.delenv("GL_TOKEN", raising=False)

    def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        if cmd[:3] == ["glab", "auth", "token"]:
            return SimpleNamespace(stdout="USAGE\n  glab auth <command>\n", stderr="")
        if cmd[:3] == ["glab", "config", "get"]:
            return SimpleNamespace(stdout="glpat-host-token\n", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr("opencode.__main__.subprocess.run", fake_run)
    assert _gitlab_token("gitlab.example.com") == "glpat-host-token"


def test_gitlab_404_without_token_hints_scope(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        return _response(method, url, status=404, payload={"message": "404 Project Not Found"})

    _, _, _, ai_cls = _setup_gitlab(monkeypatch, handler, token=None)
    with pytest.raises(SystemExit) as exc:
        main(["review", "--mr", "https://gl.test/g/p/-/merge_requests/7"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "private" in err
    assert "GITLAB_TOKEN" in err
    ai_cls.assert_not_called()


def test_markdown_auto_formats_in_tty_but_raw_with_raw_or_post(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    _setup(
        monkeypatch,
        git_outputs={("git", "diff", "--cached"): PATCH},
        verdict=CRITICAL,
    )

    main(["review", "--staged", "-f", "markdown", "--fail-on", "none"])
    out = capsys.readouterr().out
    assert "| Severity |" not in out
    assert "[CRITICAL] app.py:4" in re.sub(r"\033\[[0-9;]*m", "", out)
    assert "\033[" in out  # ANSI colors enabled in a TTY

    main(["review", "--staged", "-f", "markdown", "--raw", "--fail-on", "none"])
    out = capsys.readouterr().out
    assert "| Severity |" in out
    assert "\033[" not in out


def test_console_inline_code_has_no_op_artifact(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    verdict = ReviewVerdict(
        approved=True,
        summary="Проверка `SecretStr` и `if not value:`",
        issues=[
            ReviewIssue(
                severity="minor",
                file="03_field_post_validators.py",
                line=90,
                description="Проверка `if not value:` на `SecretStr` зависит от `__len__`",
                suggestion="Использовать `get_secret_value()`",
            )
        ],
    )
    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH}, verdict=verdict)
    main(["review", "--staged", "-f", "text", "--fail-on", "none"])
    out = capsys.readouterr().out
    assert "_OP" not in out
    assert "`" not in out
    assert "SecretStr" in out
    assert "if not value:" in out
    assert "get_secret_value()" in out

    # Raw markdown keeps original backticks for PR comments.
    main(["review", "--staged", "-f", "markdown", "--raw", "--fail-on", "none"])
    assert "`SecretStr`" in capsys.readouterr().out


def test_progress_lines_in_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup(monkeypatch, git_outputs={("git", "diff", "--cached"): PATCH})
    main(["review", "--staged"])
    captured = capsys.readouterr()
    assert "Fetched diff" in captured.err
    assert "Reviewing with opencode/big-pickle..." in captured.err
    assert "Done in" in captured.err
    assert "Fetched diff" not in captured.out
