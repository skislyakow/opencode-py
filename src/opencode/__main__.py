from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from opencode import Opencode, opencode
from opencode.workflows import CodeReviewer, ReviewVerdict, WorkflowConfig

SEVERITY_RANK = {"none": 0, "minor": 1, "major": 2, "critical": 3}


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
    parser.add_argument("--task", "-t", help="Task / PR description for context")
    parser.add_argument("--model", "-m", help="Reviewer model as provider/model")
    parser.add_argument("--directory", "-d", default=".", help="Repository directory (default: .)")
    parser.add_argument(
        "--format", "-f", choices=("text", "json", "markdown"), default="text", help="Output format"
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


def _format_text(verdict: ReviewVerdict, cost: float) -> str:
    lines = [
        "Review: " + ("APPROVED" if verdict.approved else "CHANGES REQUESTED"),
        verdict.summary,
    ]
    if verdict.issues:
        lines.append("")
        lines.append(f"Issues ({len(verdict.issues)}):")
        for issue in verdict.issues:
            location = f"{issue.file}:{issue.line}" if issue.line else issue.file
            lines.append(f"  [{issue.severity}] {location} — {issue.description}")
            if issue.suggestion:
                lines.append(f"    Suggestion: {issue.suggestion}")
    else:
        lines.append("No issues.")
    lines.append(f"Cost: ${cost:.4f}")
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
    directory = Path(args.directory).expanduser().resolve()
    if not directory.is_dir():
        print(f"Not a directory: {directory}", file=sys.stderr)
        raise SystemExit(2)

    diff = _read_diff(directory, staged=args.staged, base=args.base)
    if not diff.strip():
        print("No changes to review.")
        raise SystemExit(0)

    with Opencode(directory=str(directory)) as ai:
        reviewer = CodeReviewer(ai, config=WorkflowConfig(reviewer_model=args.model))
        verdict = reviewer.review_diff(diff, task=args.task or "", directory=directory)
        cost = sum(s.status().cost for s in reviewer.sessions)

    if args.format == "json":
        print(verdict.model_dump_json(indent=2))
    elif args.format == "markdown":
        print(_format_markdown(verdict, cost))
    else:
        print(_format_text(verdict, cost))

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
