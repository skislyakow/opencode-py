"""Unit tests for deterministic Planner -> Coder -> Reviewer workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from opencode import (
    AsyncDevWorkflow,
    AsyncOpencode,
    CodePlanner,
    CodeReviewer,
    DevWorkflow,
    ImplementationPlan,
    Opencode,
    PlanStep,
    ReviewIssue,
    ReviewVerdict,
    SessionState,
    WorkflowConfig,
)

PLAN = ImplementationPlan(
    summary="Add greet()",
    files_to_modify=["app.py"],
    steps=[PlanStep(description="Implement greet", target_files=["app.py"])],
    verification_commands=["pytest -q"],
)
APPROVED = ReviewVerdict(approved=True, summary="Looks good")
CRITICAL = ReviewVerdict(
    approved=False,
    summary="Needs fixes",
    issues=[
        ReviewIssue(
            severity="critical",
            file="app.py",
            line=3,
            description="Division by zero",
            suggestion="Guard denominator",
        )
    ],
)
PATCH = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-def greet(): pass\n+def greet(): return 'hi'"


class _FakeSession:
    def __init__(
        self,
        *,
        plan: ImplementationPlan = PLAN,
        verdicts: list[ReviewVerdict] | None = None,
        diff: Any = PATCH,
        cost: float = 0.0,
    ):
        self.plan = plan
        self.verdicts = list(verdicts or [APPROVED])
        self._diff = diff
        self.cost = cost
        self.prompts: list[str] = []
        self.structured: list[tuple[str, type[BaseModel], dict[str, Any]]] = []

    def prompt_structured(
        self, prompt: str, response_model: type[Any], **kwargs: Any
    ) -> Any:
        self.structured.append((prompt, response_model, kwargs))
        if response_model is ImplementationPlan:
            return self.plan
        if response_model is ReviewVerdict:
            return self.verdicts.pop(0)
        raise AssertionError(f"Unexpected model {response_model}")

    def prompt(self, text: str, **kwargs: Any) -> None:
        self.prompts.append(text)
        self.prompt_kwargs = kwargs

    def diff(self) -> Any:
        if isinstance(self._diff, list):
            return self._diff.pop(0)
        return self._diff

    def status(self) -> SessionState:
        return SessionState(session_id="ses_fake", cost=self.cost)


class _AsyncFakeSession(_FakeSession):
    async def prompt_structured(self, prompt: str, response_model: type[Any], **kwargs: Any) -> Any:
        return super().prompt_structured(prompt, response_model, **kwargs)

    async def prompt(self, text: str, **kwargs: Any) -> None:
        super().prompt(text, **kwargs)

    async def diff(self) -> Any:
        return super().diff()

    async def status(self) -> SessionState:
        return super().status()


def _client(
    sessions: list[_FakeSession], seen_kwargs: list[dict[str, Any]] | None = None
) -> Opencode:
    ai = Opencode()
    ai._client = None  # type: ignore[assignment]

    def create_session(**kwargs: Any) -> _FakeSession:
        if seen_kwargs is not None:
            seen_kwargs.append(kwargs)
        return sessions.pop(0)

    ai.create_session = create_session  # type: ignore[method-assign]
    return ai


def _async_client(sessions: list[_AsyncFakeSession]) -> AsyncOpencode:
    ai = AsyncOpencode()
    ai._client = None  # type: ignore[assignment]

    async def create_session(**kwargs: Any) -> _AsyncFakeSession:
        return sessions.pop(0)

    ai.create_session = create_session  # type: ignore[method-assign]
    return ai


def test_code_planner_uses_read_only_and_planner_model(tmp_path: Path) -> None:
    planner_session = _FakeSession(cost=0.3)
    ai = _client([planner_session])
    plan = CodePlanner(ai, config=WorkflowConfig(planner_model="opencode/big-pickle")).plan(
        "Add greet()", directory=tmp_path
    )
    assert plan == PLAN
    assert planner_session.structured[0][2]["tool_executor"] is not None
    assert "Add greet()" in planner_session.structured[0][0]


def test_code_reviewer_empty_diff_short_circuits() -> None:
    reviewer = CodeReviewer(_client([]))
    verdict = reviewer.review_diff("   \n")
    assert verdict.approved is False
    assert verdict.summary == "Empty diff"
    assert verdict.issues[0].severity == "critical"


def test_code_reviewer_review_diff(tmp_path: Path) -> None:
    review_session = _FakeSession(verdicts=[APPROVED], cost=0.2)
    ai = _client([review_session])
    verdict = CodeReviewer(ai, config=WorkflowConfig(reviewer_model="opencode/big-pickle")).review_diff(
        PATCH, task="Add greet()", plan=PLAN, directory=tmp_path
    )
    assert verdict == APPROVED
    assert "Add greet()" in review_session.structured[0][0]
    assert PATCH in review_session.structured[0][0]
    assert review_session.structured[0][2]["tool_executor"] is not None


def test_workflow_success_first_iteration(tmp_path: Path) -> None:
    stages: list[tuple[str, int]] = []
    planner_session = _FakeSession(cost=0.1)
    coder_session = _FakeSession(cost=0.4)
    review_session = _FakeSession(verdicts=[APPROVED], cost=0.2)
    created: list[dict[str, Any]] = []
    ai = _client([planner_session, coder_session, review_session], created)

    result = DevWorkflow(
        ai,
        directory=tmp_path,
        config=WorkflowConfig(
            planner_model="p", coder_model="c", reviewer_model="r", failover_model="f"
        ),
        on_stage=lambda stage, iteration: stages.append((stage, iteration)),
    ).run("Add greet()")

    assert result.approved is True
    assert result.plan == PLAN
    assert result.iterations == 1
    assert result.diff == PATCH
    assert result.review == APPROVED
    assert result.total_cost == pytest.approx(0.7)
    assert stages == [("planning", 0), ("coding", 0), ("reviewing", 0)]
    assert "Add greet()" in coder_session.prompts[0]
    assert "pytest -q" in coder_session.prompts[0]
    assert coder_session.prompt_kwargs["tool_executor"] is not None
    assert coder_session.prompt_kwargs["failover_model"] == "f"
    assert all(k["directory"] == str(tmp_path.resolve()) for k in created)
    assert [k["model"] for k in created] == ["p", "c", "r"]


def test_workflow_revision_loop(tmp_path: Path) -> None:
    stages: list[tuple[str, int]] = []
    planner_session = _FakeSession()
    coder_session = _FakeSession(diff=[PATCH, PATCH])
    review_bad = _FakeSession(verdicts=[CRITICAL])
    review_ok = _FakeSession(verdicts=[APPROVED])
    ai = _client([planner_session, coder_session, review_bad, review_ok])

    result = DevWorkflow(
        ai, directory=tmp_path, on_stage=lambda s, i: stages.append((s, i))
    ).run("Add greet()")

    assert result.approved is True
    assert result.iterations == 2
    assert len(coder_session.prompts) == 2
    assert "Division by zero" in coder_session.prompts[1]
    assert stages == [
        ("planning", 0),
        ("coding", 0),
        ("reviewing", 0),
        ("coding", 1),
        ("reviewing", 1),
    ]


def test_workflow_empty_diff_without_retries(tmp_path: Path) -> None:
    planner_session = _FakeSession()
    coder_session = _FakeSession(diff="")
    ai = _client([planner_session, coder_session])

    result = DevWorkflow(
        ai, directory=tmp_path, config=WorkflowConfig(max_iterations=0)
    ).run("Add greet()")

    assert result.approved is False
    assert result.iterations == 1
    assert result.review.summary == "Empty diff"
    assert result.diff == ""


def test_workflow_empty_diff_retry_then_success(tmp_path: Path) -> None:
    planner_session = _FakeSession()
    coder_session = _FakeSession(diff=["", PATCH])
    review_session = _FakeSession(verdicts=[APPROVED])
    ai = _client([planner_session, coder_session, review_session])

    result = DevWorkflow(
        ai, directory=tmp_path, config=WorkflowConfig(max_iterations=1)
    ).run("Add greet()")

    assert result.approved is True
    assert result.iterations == 2
    assert "produced no diff" in coder_session.prompts[1]


def test_workflow_exhausts_max_iterations(tmp_path: Path) -> None:
    planner_session = _FakeSession()
    coder_session = _FakeSession(diff=[PATCH, PATCH])
    ai = _client([planner_session, coder_session, _FakeSession(verdicts=[CRITICAL]), _FakeSession(verdicts=[CRITICAL])])

    result = DevWorkflow(
        ai, directory=tmp_path, config=WorkflowConfig(max_iterations=1)
    ).run("Add greet()")

    assert result.approved is False
    assert result.iterations == 2
    assert result.review == CRITICAL


@pytest.mark.asyncio
async def test_async_workflow_and_reviewer(tmp_path: Path) -> None:
    stages: list[tuple[str, int]] = []
    planner_session = _AsyncFakeSession(cost=0.2)
    coder_session = _AsyncFakeSession(diff=[PATCH, PATCH], cost=0.5)
    review_bad = _AsyncFakeSession(verdicts=[CRITICAL], cost=0.1)
    review_ok = _AsyncFakeSession(verdicts=[APPROVED], cost=0.1)
    ai = _async_client([planner_session, coder_session, review_bad, review_ok])

    async def on_stage(stage: str, iteration: int) -> None:
        stages.append((stage, iteration))

    result = await AsyncDevWorkflow(
        ai, directory=tmp_path, on_stage=on_stage
    ).run("Add greet()")

    assert result.approved is True
    assert result.iterations == 2
    assert result.total_cost == pytest.approx(0.9)
    assert stages[0] == ("planning", 0)
    assert len(coder_session.prompts) == 2
