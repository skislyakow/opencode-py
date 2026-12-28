from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from opencode import Opencode, opencode
from opencode.workflows import CodeReviewer, ReviewVerdict, WorkflowConfig

SEVERITY_RANK = {"none": 0, "minor": 1, "major": 2, "critical": 3}
DEFAULT_REVIEW_MODEL = "opencode/big-pickle"


def _usage() -> None:
    print("Usage: opencode-py <prompt>")
    print("   or: python -m opencode <prompt>")
    print("   or: echo 'question' | opencode-py")
    print("   or: opencode-py review [--staged | --base <ref>] [options]")


def _build_prompt_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opencode-py",
        description="Ask an opencode agent a one-shot prompt (server starts and stops).",
        add_help=True,
    )
    parser.add_argument("prompt", nargs="*", help="Prompt text (or pipe via stdin)")
    parser.add_argument("--model", "-m", help="Model as provider/model")
    parser.add_argument(
        "--keep", "-k", action="store_true", help="Keep session alive between calls"
    )
    parser.add_argument("--auto-tools", action="store_true", help="Enable agentic tool execution")
    parser.add_argument("--directory", "-d", help="Working directory")
    parser.add_argument("--port", "-p", type=int, help="Server port (default: auto)")
    return parser


def _build_review_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opencode-py review",
        description="Review a git diff with an isolated CodeReviewer session.",
    )
    parser.add_argument(
        "--staged", action="store_true", help="Review staged changes (git diff --cached)"
    )
    parser.add_argument("--base", help="Review changes relative to a ref (git diff <ref>...HEAD)")
    parser.add_argument(
        "--diff-file", help="Read diff from a file, or '-' for stdin (instead of git)"
    )
    parser.add_argument("--mr", help="GitLab Merge Request URL to review")
    parser.add_argument(
        "--post", action="store_true", help="Post the markdown review to the GitLab MR"
    )
    parser.add_argument("--task", "-t", help="Task / PR description for context")
    parser.add_argument("--model", "-m", help="Reviewer model as provider/model")
    parser.add_argument("--directory", "-d", default=".", help="Repository directory (default: .)")
    parser.add_argument(
        "--format", "-f", choices=("text", "json", "markdown"), default="text", help="Output format"
    )
    parser.add_argument(
        "--raw", action="store_true", help="Force raw markdown output even in a terminal"
    )
    parser.add_argument(
        "--fail-on",
        choices=("none", "minor", "major", "critical"),
        default="critical",
        help="Exit 1 when issues of this severity or higher are found (default: critical)",
    )
    return parser


def _run_git(directory: Path, *args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=directory, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = (getattr(exc, "stderr", "") or "").strip() or str(exc)
        print(f"git diff failed: {detail}", file=sys.stderr)
        raise SystemExit(2) from exc
    return proc.stdout


def _read_diff(directory: Path, *, staged: bool, base: str | None) -> str:
    if base:
        return _run_git(directory, "diff", f"{base}...HEAD")
    if staged:
        return _run_git(directory, "diff", "--cached")

    # Default: uncommitted changes vs HEAD; fall back to staged (also handles a
    # fresh repository with no HEAD commit yet).
    try:
        proc = subprocess.run(
            ["git", "diff", "HEAD"], cwd=directory, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return _run_git(directory, "diff", "--cached")
    return proc.stdout or _run_git(directory, "diff", "--cached")


def _parse_gitlab_mr_url(url: str) -> tuple[str, str, int]:
    """Return ``(origin, url-encoded project path, MR iid)`` for a GitLab MR URL."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(
            "Invalid GitLab MR URL (expected https://<host>/.../-/merge_requests/<iid>)"
        )
    segments = [s for s in parts.path.split("/") if s]
    try:
        marker = segments.index("-")
    except ValueError as exc:
        raise ValueError("Invalid GitLab MR URL: missing '/-/merge_requests/<iid>'") from exc
    if (
        marker < 2
        or segments[marker + 1 : marker + 2] != ["merge_requests"]
        or len(segments) < marker + 3
    ):
        raise ValueError("Invalid GitLab MR URL: missing '/-/merge_requests/<iid>'")
    try:
        iid = int(segments[marker + 2])
    except ValueError as exc:
        raise ValueError("Invalid GitLab MR iid") from exc
    return f"{parts.scheme}://{parts.netloc}", quote("/".join(segments[:marker]), safe=""), iid


def _clean_token(value: str) -> str | None:
    """Accept a single-line token; reject help text printed by some glab versions."""
    token = value.strip()
    if token and not any(ch.isspace() for ch in token):
        return token
    return None


def _gitlab_token(host: str | None = None) -> str | None:
    token = _clean_token(os.environ.get("GITLAB_TOKEN") or os.environ.get("GL_TOKEN") or "")
    if token:
        return token
    commands = [["glab", "auth", "token"]]
    if host:
        commands.append(["glab", "config", "get", "token", "--host", host])
    for cmd in commands:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            continue
        token = _clean_token(proc.stdout)
        if token:
            return token
    return None


def _gitlab_call(
    client: httpx.Client,
    method: str,
    url: str,
    token: str | None,
    *,
    json_body: dict[str, str] | None = None,
    allow_404: bool = False,
) -> httpx.Response | None:
    headers = {"PRIVATE-TOKEN": token} if token else {}
    try:
        response = client.request(method, url, headers=headers, json=json_body)
        if allow_404 and response.status_code == 404:
            return None
        if response.status_code == 404 and token is None:
            print(
                "GitLab returned 404 (the project may be private). "
                "Set GITLAB_TOKEN (or GL_TOKEN) with 'read_api' scope "
                "(or 'api' for --post).",
                file=sys.stderr,
            )
            raise SystemExit(2)
        if response.status_code in (401, 403):
            scope = "api" if method == "POST" else "read_api"
            print(
                f"GitLab authentication failed ({response.status_code}). "
                f"Set GITLAB_TOKEN (or GL_TOKEN) with '{scope}' scope, "
                "or authenticate via 'glab auth login'.",
                file=sys.stderr,
            )
            raise SystemExit(2)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"GitLab API request failed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    return response


def _gitlab_unified_diff(changes: list[dict[str, Any]]) -> str:
    chunks: list[str] = []
    for change in changes:
        old_path = change.get("old_path") or change.get("new_path") or ""
        new_path = change.get("new_path") or old_path
        old_header = "/dev/null" if change.get("new_file") else f"a/{old_path}"
        new_header = "/dev/null" if change.get("deleted_file") else f"b/{new_path}"
        lines: list[str] = []
        seen_hunk = False
        for line in (change.get("diff") or "").splitlines():
            if not seen_hunk and (line.startswith("--- ") or line.startswith("+++ ")):
                continue
            if line.startswith("@@"):
                seen_hunk = True
            lines.append(line)
        chunk = f"diff --git a/{old_path} b/{new_path}\n--- {old_header}\n+++ {new_header}"
        if lines:
            chunk += "\n" + "\n".join(lines)
        chunks.append(chunk)
    return "\n".join(chunks)


def _fetch_gitlab_mr(mr_url: str, task: str | None) -> tuple[str, str, str, str | None]:
    try:
        host, project, iid = _parse_gitlab_mr_url(mr_url)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
    base = f"{host}/api/v4/projects/{project}/merge_requests/{iid}"
    token = _gitlab_token(urlsplit(host).netloc)
    with httpx.Client(timeout=30.0) as client:
        info_resp = _gitlab_call(client, "GET", base, token)
        assert info_resp is not None
        info = info_resp.json()
        changes_resp = _gitlab_call(client, "GET", f"{base}/changes", token, allow_404=True)
        payload = changes_resp.json() if changes_resp is not None else {}
        if isinstance(payload, dict) and "changes" in payload:
            changes = payload["changes"]
        else:
            diffs_resp = _gitlab_call(client, "GET", f"{base}/diffs", token)
            assert diffs_resp is not None
            changes = diffs_resp.json()
    title = f"MR title: {info['title']}" if info.get("title") else ""
    description = f"MR description:\n{info['description']}" if info.get("description") else ""
    parts = [p for p in (task, title, description) if p]
    return _gitlab_unified_diff(changes), "\n\n".join(parts), f"{base}/notes", token


def _post_gitlab_note(notes_url: str, token: str | None, body: str) -> None:
    with httpx.Client(timeout=30.0) as client:
        _gitlab_call(client, "POST", notes_url, token, json_body={"body": body})


_SEVERITY_COLOR = {
    "critical": "\033[31m",
    "major": "\033[33m",
    "minor": "\033[90m",
}
_RESET = "\033[0m"
_BOLD = "\033[1m"
_OK = "\033[32m"


def _format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    return f"{int(seconds // 60)}m{int(seconds % 60):02d}s"


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _color_enabled() -> bool:
    return (
        sys.stdout.isatty()
        and not os.environ.get("NO_COLOR")
        and os.environ.get("TERM") != "dumb"
    )


_INLINE_CODE = re.compile(r"`([^`]+)`")


def _plain_text(text: str) -> str:
    """Strip inline-code backticks for terminal rendering without placeholder tokens."""
    return _INLINE_CODE.sub(r"\1", text)


def _paint(code: str, text: str, enabled: bool) -> str:
    return f"{code}{text}{_RESET}" if enabled else text


def _format_console(
    verdict: ReviewVerdict,
    cost: float,
    *,
    elapsed: float | None = None,
    width: int | None = None,
) -> str:
    use_color = _color_enabled()
    cols = max(60, min(width or shutil.get_terminal_size((100, 24)).columns, 110))
    status = "✅ APPROVED" if verdict.approved else "❌ CHANGES REQUESTED"
    lines = [
        _paint(_OK if verdict.approved else "\033[31m", status, use_color),
        "",
        textwrap.fill(_plain_text(verdict.summary), width=cols),
        "",
    ]
    counts = Counter(issue.severity for issue in verdict.issues)
    if verdict.issues:
        lines.append(_paint(_BOLD, f"Findings ({len(verdict.issues)}):", use_color))
        for issue in verdict.issues:
            location = f"{issue.file}:{issue.line}" if issue.line else issue.file
            tag = _paint(
                _SEVERITY_COLOR.get(issue.severity, ""), f"[{issue.severity.upper()}]", use_color
            )
            lines.append("")
            lines.append(f"  {tag} {location}")
            lines.append(
                textwrap.fill(
                    _plain_text(issue.description),
                    width=cols - 4,
                    initial_indent="    ",
                    subsequent_indent="    ",
                )
            )
            if issue.suggestion:
                lines.append(
                    textwrap.fill(
                        "→ " + _plain_text(issue.suggestion),
                        width=cols - 4,
                        initial_indent="    ",
                        subsequent_indent="    ",
                    )
                )
    else:
        lines.append("No issues found.")
    footer = f"Cost: ${cost:.4f}"
    if elapsed is not None:
        footer += f"  •  {_format_duration(elapsed)}"
    ordered = sorted(counts.items(), key=lambda kv: -SEVERITY_RANK.get(kv[0], 0))
    if ordered:
        footer += "  •  " + ", ".join(f"{n} {s}" for s, n in ordered)
    lines.extend(["", footer])
    return "\n".join(lines)


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _format_markdown(verdict: ReviewVerdict, cost: float) -> str:
    status = "✅ Approved" if verdict.approved else "❌ Changes requested"
    lines = [f"## Code Review — {status}", "", verdict.summary, ""]
    if verdict.issues:
        lines.extend(
            [
                "| Severity | File | Line | Description | Suggestion |",
                "|---|---|---|---|---|",
            ]
        )
        for issue in verdict.issues:
            cells = (
                issue.severity,
                issue.file,
                str(issue.line or ""),
                issue.description,
                issue.suggestion or "",
            )
            lines.append("| " + " | ".join(_escape_cell(c) for c in cells) + " |")
    else:
        lines.append("No issues found.")
    lines.extend(["", f"_Session cost: ${cost:.4f}_"])
    return "\n".join(lines)


def _should_fail(verdict: ReviewVerdict, fail_on: str) -> bool:
    if fail_on == "none":
        return False
    if not verdict.approved:
        return True
    threshold = SEVERITY_RANK[fail_on]
    return any(SEVERITY_RANK.get(i.severity, 0) >= threshold for i in verdict.issues)


def _prompt_main(argv: list[str]) -> None:
    parser = _build_prompt_parser()
    args = parser.parse_args(argv)
    prompt = " ".join(args.prompt).strip()
    if not prompt and not sys.stdin.isatty():
        prompt = sys.stdin.read().strip()
    if not prompt:
        _usage()
        raise SystemExit(1)
    result = opencode(
        prompt,
        keep=args.keep,
        auto_tools=args.auto_tools,
        model=args.model,
        directory=args.directory,
        port=args.port,
    )
    print(result)


def _review_main(argv: list[str]) -> None:
    args = _build_review_parser().parse_args(argv)
    if args.mr and args.diff_file:
        print("--mr and --diff-file cannot be combined", file=sys.stderr)
        raise SystemExit(2)
    if args.post and not args.mr:
        print("--post requires --mr <url>", file=sys.stderr)
        raise SystemExit(2)

    directory = Path(args.directory).expanduser().resolve()
    if not directory.is_dir():
        print(f"Not a directory: {directory}", file=sys.stderr)
        raise SystemExit(2)

    started = time.monotonic()
    notes_url: str | None = None
    token: str | None = None
    if args.mr:
        diff, task_context, notes_url, token = _fetch_gitlab_mr(args.mr, args.task)
    elif args.diff_file is not None:
        try:
            diff = sys.stdin.read() if args.diff_file == "-" else Path(args.diff_file).read_text()
        except OSError as exc:
            print(f"Cannot read diff: {exc}", file=sys.stderr)
            raise SystemExit(2) from exc
        task_context = args.task or ""
    else:
        diff = _read_diff(directory, staged=args.staged, base=args.base)
        task_context = args.task or ""

    if not diff.strip():
        print("No changes to review.")
        raise SystemExit(0)

    model = args.model or DEFAULT_REVIEW_MODEL
    _progress(f"Fetched diff ({len(diff.splitlines())} lines, {len(diff) / 1024:.1f} KB)")
    _progress(f"Reviewing with {model}...")

    # Do not pass directory to Opencode(): client-level location[directory] is
    # also injected into GET /api/event and can prevent session events from
    # reaching the SSE watch. CodeReviewer scopes the session and permissions.
    with Opencode() as ai:
        reviewer = CodeReviewer(ai, config=WorkflowConfig(reviewer_model=model))
        verdict = reviewer.review_diff(diff, task=task_context, directory=directory)
        cost = sum(s.status().cost for s in reviewer.sessions)

    elapsed = time.monotonic() - started
    _progress(f"Done in {_format_duration(elapsed)}")

    report = _format_markdown(verdict, cost)
    if args.format == "json":
        print(verdict.model_dump_json(indent=2))
    elif args.format == "markdown" and (args.post or args.raw or not sys.stdout.isatty()):
        print(report)
    else:
        print(_format_console(verdict, cost, elapsed=elapsed))

    if args.post and notes_url is not None:
        _post_gitlab_note(notes_url, token, report)

    if _should_fail(verdict, args.fail_on):
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "review":
        _review_main(args[1:])
    else:
        _prompt_main(args)


if __name__ == "__main__":
    main()
