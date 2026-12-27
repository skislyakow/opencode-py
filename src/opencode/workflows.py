"""Deterministic Planner -> Coder -> Reviewer orchestration on top of opencode."""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from opencode._async_opencode import AsyncOpencode
from opencode._async_session import AsyncSession
from opencode._opencode import Opencode
from opencode._session import Session
from opencode._tools import ToolExecutor

StageHook = Callable[[str, int], None]


class PlanStep(BaseModel):
    description: str
    target_files: list[str] = Field(default_factory=list)


class ImplementationPlan(BaseModel):
    summary: str
    files_to_modify: list[str]
    steps: list[PlanStep]
    verification_commands: list[str] = Field(default_factory=list)


class ReviewIssue(BaseModel):
    severity: Literal["critical", "major", "minor"]
    file: str
    line: int | None = None
    description: str
    suggestion: str | None = None


class ReviewVerdict(BaseModel):
    approved: bool
    summary: str
    issues: list[ReviewIssue] = Field(default_factory=list)


class WorkflowConfig(BaseModel):
    planner_model: str | None = None
    coder_model: str | None = None
    reviewer_model: str | None = None
    failover_model: str | None = None
    max_iterations: int = Field(default=2, ge=0)
    require_non_empty_diff: bool = True


class WorkflowResult(BaseModel):
    approved: bool
    plan: ImplementationPlan
    diff: str
    review: ReviewVerdict
    iterations: int
    total_cost: float = 0.0


_BLOCKING_SEVERITIES = frozenset({"critical", "major"})


def _diff_to_text(diff: Any) -> str:
    """Convert ``session.diff()`` (list of FileDiffResponse) into a patch string."""
    if isinstance(diff, str):
        return diff
    if not isinstance(diff, (list, tuple)):
        return str(diff) if diff else ""
    chunks: list[str] = []
    for item in diff:
        if isinstance(item, dict):
            patch = item.get("patch") or ""
            file = item.get("file") or ""
        else:
            patch = getattr(item, "patch", None) or ""
            file = getattr(item, "file", None) or ""
        if patch.strip():
            chunks.append(f"--- {file}\n{patch.strip()}" if file else patch.strip())
    return "\n\n".join(chunks)


def _empty_diff_verdict() -> ReviewVerdict:
    return ReviewVerdict(
        approved=False,
        summary="Empty diff",
        issues=[
            ReviewIssue(
                severity="critical",
                file="",
                description="No changes were produced by the coder.",
            )
        ],
    )


def _plan_prompt(task: str) -> str:
    return (
        "You are the Planner. Break down the following task into a concrete, "
        "deterministic implementation plan. Only inspect files; do not modify anything.\n\n"
        f"Task:\n{task}"
    )


def _review_prompt(diff: str, *, task: str, plan: ImplementationPlan | None) -> str:
    parts = [
        "You are the Reviewer. Inspect the diff below and return a verdict. "
        "Flag critical/major issues that must be fixed; minor issues are advisory."
    ]
    if task:
        parts.append(f"Task:\n{task}")
    if plan is not None:
        parts.append(f"Plan:\n{plan.model_dump_json(indent=2)}")
    parts.append(f"Diff:\n{diff}")
    return "\n\n".join(parts)


def _coder_prompt(
    task: str,
    plan: ImplementationPlan,
    *,
    issues: list[ReviewIssue] | None = None,
    empty_diff: bool = False,
) -> str:
    parts = [
        "You are the Coder. Implement the plan in the working directory and run "
        "verification checks. Do not modify files outside the project directory.",
        f"Task:\n{task}",
        f"Implementation plan (JSON):\n{plan.model_dump_json(indent=2)}",
    ]
    if issues:
        parts.append(
            "The reviewer found blocking issues. Fix all critical/major ones:\n"
            + json.dumps([i.model_dump() for i in issues], indent=2)
        )
    if empty_diff:
        parts.append("Your previous attempt produced no diff. Apply the required changes now.")
    if plan.verification_commands:
        commands = "\n".join(f"- {c}" for c in plan.verification_commands)
        parts.append(f"Verification commands to run:\n{commands}")
    return "\n\n".join(parts)


def _has_blocking_issues(verdict: ReviewVerdict) -> bool:
    return any(issue.severity in _BLOCKING_SEVERITIES for issue in verdict.issues)


def _session_kwargs(model: str | None, directory: str | Path | None) -> dict[str, Any]:
    """Scope the session's location to the same directory its ToolExecutor guards."""
    kwargs: dict[str, Any] = {"model": model}
    if directory is not None:
        kwargs["directory"] = str(Path(directory).expanduser().resolve())
    return kwargs


async def _maybe_await(value: Any) -> None:
    if inspect.isawaitable(value):
        await value


class CodePlanner:
    """Produces an :class:`ImplementationPlan` using a read-only session."""

    def __init__(self, client: Opencode, *, config: WorkflowConfig | None = None):
        self._client = client
        self._config = config or WorkflowConfig()
        self.sessions: list[Session] = []

    def plan(self, task: str, *, directory: str | Path | None = None) -> ImplementationPlan:
        session = self._client.create_session(
            **_session_kwargs(self._config.planner_model, directory)
        )
        self.sessions.append(session)
        return session.prompt_structured(
            _plan_prompt(task),
            ImplementationPlan,
            tool_executor=ToolExecutor.read_only(directory),
            failover_model=self._config.failover_model,
        )


class AsyncCodePlanner:
    """Async counterpart of :class:`CodePlanner`."""

    def __init__(self, client: AsyncOpencode, *, config: WorkflowConfig | None = None):
        self._client = client
        self._config = config or WorkflowConfig()
        self.sessions: list[AsyncSession] = []

    async def plan(self, task: str, *, directory: str | Path | None = None) -> ImplementationPlan:
        session = await self._client.create_session(
            **_session_kwargs(self._config.planner_model, directory)
        )
        self.sessions.append(session)
        return await session.prompt_structured(
            _plan_prompt(task),
            ImplementationPlan,
            tool_executor=ToolExecutor.read_only(directory),
            failover_model=self._config.failover_model,
        )


class CodeReviewer:
    """Reviews a diff in an isolated read-only session."""

    def __init__(self, client: Opencode, *, config: WorkflowConfig | None = None):
        self._client = client
        self._config = config or WorkflowConfig()
        self.sessions: list[Session] = []

    def review_diff(
        self,
        diff: str,
        *,
        task: str = "",
        plan: ImplementationPlan | None = None,
        directory: str | Path | None = None,
    ) -> ReviewVerdict:
        if not diff.strip():
            return _empty_diff_verdict()
        session = self._client.create_session(
            **_session_kwargs(self._config.reviewer_model, directory)
        )
        self.sessions.append(session)
        return session.prompt_structured(
            _review_prompt(diff, task=task, plan=plan),
            ReviewVerdict,
            tool_executor=ToolExecutor.read_only(directory),
            failover_model=self._config.failover_model,
        )


class AsyncCodeReviewer:
    """Async counterpart of :class:`CodeReviewer`."""

    def __init__(self, client: AsyncOpencode, *, config: WorkflowConfig | None = None):
        self._client = client
        self._config = config or WorkflowConfig()
        self.sessions: list[AsyncSession] = []

    async def review_diff(
        self,
        diff: str,
        *,
        task: str = "",
        plan: ImplementationPlan | None = None,
        directory: str | Path | None = None,
    ) -> ReviewVerdict:
        if not diff.strip():
            return _empty_diff_verdict()
        session = await self._client.create_session(
            **_session_kwargs(self._config.reviewer_model, directory)
        )
        self.sessions.append(session)
        return await session.prompt_structured(
            _review_prompt(diff, task=task, plan=plan),
            ReviewVerdict,
            tool_executor=ToolExecutor.read_only(directory),
            failover_model=self._config.failover_model,
        )


class DevWorkflow:
    """Run the full Planner -> Coder -> Reviewer loop synchronously."""

    def __init__(
        self,
        client: Opencode,
        *,
        directory: str | Path,
        config: WorkflowConfig | None = None,
        on_stage: StageHook | None = None,
    ):
        self._client = client
        self.directory = Path(directory).expanduser().resolve()
        self.config = config or WorkflowConfig()
        self.on_stage = on_stage

    def _stage(self, name: str, iteration: int) -> None:
        if self.on_stage is not None:
            self.on_stage(name, iteration)

    def run(self, task: str) -> WorkflowResult:
        self._stage("planning", 0)
        planner = CodePlanner(self._client, config=self.config)
        plan = planner.plan(task, directory=self.directory)

        coder = self._client.create_session(
            **_session_kwargs(self.config.coder_model, self.directory)
        )
        reviewer = CodeReviewer(self._client, config=self.config)

        issues: list[ReviewIssue] = []
        empty_diff = False
        diff = ""
        verdict = _empty_diff_verdict()
        approved = False
        iterations = 0

        for iteration in range(self.config.max_iterations + 1):
            iterations = iteration + 1
            self._stage("coding", iteration)
            prompt = _coder_prompt(task, plan, issues=issues, empty_diff=empty_diff)
            coder.prompt(
                prompt,
                tool_executor=ToolExecutor.safe_dev(self.directory),
                failover_model=self.config.failover_model,
            )

            diff = _diff_to_text(coder.diff())
            empty_diff = self.config.require_non_empty_diff and not diff.strip()
            if empty_diff and iteration == self.config.max_iterations:
                verdict = _empty_diff_verdict()
                break

            self._stage("reviewing", iteration)
            verdict = reviewer.review_diff(
                diff, task=task, plan=plan, directory=self.directory
            )
            if verdict.approved or not _has_blocking_issues(verdict):
                approved = True
                break
            issues = [i for i in verdict.issues if i.severity in _BLOCKING_SEVERITIES]

        total_cost = sum(
            s.status().cost
            for s in [*planner.sessions, coder, *reviewer.sessions]
        )
        return WorkflowResult(
            approved=approved,
            plan=plan,
            diff=diff,
            review=verdict,
            iterations=iterations,
            total_cost=total_cost,
        )


class AsyncDevWorkflow:
    """Async counterpart of :class:`DevWorkflow`."""

    def __init__(
        self,
        client: AsyncOpencode,
        *,
        directory: str | Path,
        config: WorkflowConfig | None = None,
        on_stage: StageHook | None = None,
    ):
        self._client = client
        self.directory = Path(directory).expanduser().resolve()
        self.config = config or WorkflowConfig()
        self.on_stage = on_stage

    async def _stage(self, name: str, iteration: int) -> None:
        if self.on_stage is not None:
            await _maybe_await(self.on_stage(name, iteration))

    async def run(self, task: str) -> WorkflowResult:
        await self._stage("planning", 0)
        planner = AsyncCodePlanner(self._client, config=self.config)
        plan = await planner.plan(task, directory=self.directory)

        coder = await self._client.create_session(
            **_session_kwargs(self.config.coder_model, self.directory)
        )
        reviewer = AsyncCodeReviewer(self._client, config=self.config)

        issues: list[ReviewIssue] = []
        empty_diff = False
        diff = ""
        verdict = _empty_diff_verdict()
        approved = False
        iterations = 0

        for iteration in range(self.config.max_iterations + 1):
            iterations = iteration + 1
            await self._stage("coding", iteration)
            prompt = _coder_prompt(task, plan, issues=issues, empty_diff=empty_diff)
            await coder.prompt(
                prompt,
                tool_executor=ToolExecutor.safe_dev(self.directory),
                failover_model=self.config.failover_model,
            )

            diff = _diff_to_text(await coder.diff())
            empty_diff = self.config.require_non_empty_diff and not diff.strip()
            if empty_diff and iteration == self.config.max_iterations:
                verdict = _empty_diff_verdict()
                break

            await self._stage("reviewing", iteration)
            verdict = await reviewer.review_diff(
                diff, task=task, plan=plan, directory=self.directory
            )
            if verdict.approved or not _has_blocking_issues(verdict):
                approved = True
                break
            issues = [i for i in verdict.issues if i.severity in _BLOCKING_SEVERITIES]

        costs = [
            (await s.status()).cost
            for s in [*planner.sessions, coder, *reviewer.sessions]
        ]
        return WorkflowResult(
            approved=approved,
            plan=plan,
            diff=diff,
            review=verdict,
            iterations=iterations,
            total_cost=sum(costs),
        )
