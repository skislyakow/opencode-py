"""
Manual test script — run each section after committing changes.

Usage:
    python test_all.py          # run all tests
    python test_all.py --unit   # only unit tests
    python test_all.py --live   # live integration (requires opencode binary)
"""

import shlex
import subprocess
import sys

PY = shlex.quote(sys.executable)


def run(cmd: str, label: str) -> int:
    print(f"\n{'=' * 60}")
    print(f"  {label}")
    print(f"{'=' * 60}")
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    print(result.stdout)
    if result.returncode != 0:
        print(result.stderr)
        print(f"  FAILED (exit code {result.returncode})")
    else:
        print("  OK")
    return result.returncode


def main() -> int:
    tests = []

    if "--unit" in sys.argv or not any(a.startswith("--") for a in sys.argv[1:]):
        tests.append((f"{PY} -m pytest tests/ -v", "Unit tests (116 tests)"))

    if "--live" in sys.argv or not any(a.startswith("--") for a in sys.argv[1:]):
        tests.extend(
            [
                (f"{PY} examples/demo.py", "Demo (12 steps, v2 API)"),
                (f"{PY} examples/resume.py", "Session resume (save/restore id)"),
                (f"{PY} examples/features.py", "High-level features (export, usage, failover)"),
                (f"{PY} examples/live/test_live.py", "Live endpoint checks (38 checks)"),
                (f"{PY} examples/live/test_live_v2.py", "v2 API smoke test"),
            ]
        )

    failed = 0
    for cmd, label in tests:
        rc = run(cmd, label)
        if rc != 0:
            failed += 1

    print(f"\n{'=' * 60}")
    if failed:
        print(f"  {failed} test(s) FAILED")
    else:
        print("  All tests passed!")
    print(f"{'=' * 60}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
