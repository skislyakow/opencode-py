"""CLI backward compatibility and the `opencode-py review` subcommand."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from opencode import ReviewIssue, ReviewVerdict
from opencode.__main__ import main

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


def test_one_shot_backward_compatibility(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: dict[str, object] = {}
    fake = MagicMock(return_value="Hello back")

    def fake_opencode(prompt: str, **kwargs: object) -> str:
        seen["prompt"] = prompt
        seen.update(kwargs)
        return fake(prompt)

    monkeypatch.setattr("opencode.__main__.opencode", fake_opencode)
    main(["Hello", "--model", "opencode/big-pickle", "--auto-tools", "--keep", "-d", "/tmp", "-p", "4096"])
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
    assert fake_reviewer.review_diff.call_args.kwargs["task"] == "Fix bug"
    assert fake_reviewer.review_diff.call_args.args[0] == PATCH
    assert "APPROVED" in capsys.readouterr().out


def test_review_base(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git_calls, _, fake_reviewer, _ = _setup(
        monkeypatch, git_outputs={("git", "diff", "main...HEAD"): PATCH}
    )
    main(["review", "--base", "main"])
    assert git_calls == [["git", "diff", "main...HEAD"]]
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
        assert "[critical] app.py:4 — Division by zero" in out
        assert "Suggestion: Guard denominator" in out
        assert "Cost: $0.0123" in out


def test_review_fail_on_levels(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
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
