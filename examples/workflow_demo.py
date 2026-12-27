#!/usr/bin/env python3
"""Planner -> Coder -> Reviewer workflow in an isolated scratch directory.

    python examples/workflow_demo.py

Uses the free ``opencode/big-pickle`` model and writes only inside a temporary
directory, so the repository is never modified.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from opencode import DevWorkflow, Opencode, WorkflowConfig

MODEL = "opencode/big-pickle"


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="opencode-workflow-") as scratch:
        root = Path(scratch)
        (root / "calc.py").write_text("def add(a, b):\n    return a + b\n")

        with Opencode(directory=str(root)) as ai:
            workflow = DevWorkflow(
                ai,
                directory=root,
                config=WorkflowConfig(
                    planner_model=MODEL,
                    coder_model=MODEL,
                    reviewer_model=MODEL,
                    failover_model=MODEL,
                    max_iterations=1,
                ),
                on_stage=lambda stage, iteration: print(f"[{stage}] iteration={iteration}"),
            )
            result = workflow.run("Add a subtract(a, b) function to calc.py")

        print(
            f"\napproved={result.approved} iterations={result.iterations} "
            f"cost={result.total_cost}"
        )
        print(f"plan: {result.plan.summary}")
        print(f"diff:\n{result.diff or '(empty)'}")
        print(f"review: {result.review.summary}")
        for issue in result.review.issues:
            print(f"  - {issue.severity}: {issue.file}:{issue.line} {issue.description}")


if __name__ == "__main__":
    main()
