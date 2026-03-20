"""
lake_integrity.py — Programmatic runner for lake integrity checks.

Called automatically after every update_data_lake() invocation — both from
bulk_udpate_db_data.py (CLI) and from the FastAPI backend (upload endpoint).

Design:
    - Runs pytest in-process via pytest.main() — no subprocess overhead.
    - Only runs the tests/integration/ suite (fast: pure Parquet reads, no analysis).
    - Prints a structured summary with ✅/❌/⚠️ per check.
    - On failure: prints actionable fix commands, does NOT raise — callers decide
      whether to abort or just warn.

Usage:
    from lake_integrity import run_integrity_checks

    success, report = run_integrity_checks()
    if not success:
        print(report)   # detailed failure report already printed to stdout
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parent
INTEGRATION_TESTS_DIR = REPO_ROOT / "tests" / "integration"

# These are the test node IDs we want to run — ordered by severity
_SUITES = [
    "tests/integration/test_lake_completeness.py",
    "tests/integration/test_lake_data_quality.py",
    "tests/integration/test_lake_calendar_integrity.py",
]


def run_integrity_checks(verbose: bool = True) -> tuple[bool, str]:
    """
    Runs all lake integrity tests programmatically via pytest.main().

    Designed to be called inline after every data lake update so that
    data quality issues are surfaced immediately, not discovered hours later
    during analysis.

    Args:
        verbose (bool): If True, prints a per-check summary to stdout.

    Returns:
        tuple[bool, str]:
            - bool: True if ALL checks passed, False if any failed.
            - str:  Human-readable summary report.
    """
    print("\n" + "=" * 60)
    print("🔬 [Lake Integrity] Running post-ingest validation checks...")
    print("=" * 60)

    # Capture pytest output
    buf = io.StringIO()
    old_stdout = sys.stdout

    pytest_args = [
        *_SUITES,
        "-m",
        "integration",
        "--tb=short",
        "--no-header",
        "-q",
        f"--rootdir={REPO_ROOT}",
    ]

    # Run from repo root so relative paths resolve correctly
    old_cwd = os.getcwd()
    try:
        os.chdir(REPO_ROOT)
        if verbose:
            # Print directly to real stdout for streaming (SSE / terminal)
            exit_code = pytest.main(pytest_args)
        else:
            sys.stdout = buf
            try:
                exit_code = pytest.main(pytest_args)
            finally:
                sys.stdout = old_stdout
    finally:
        os.chdir(old_cwd)

    output = buf.getvalue() if not verbose else ""
    passed = exit_code == 0

    # ---------------------------------------------------------------------------
    # Summary banner
    # ---------------------------------------------------------------------------
    print("\n" + "=" * 60)
    if passed:
        print("✅ [Lake Integrity] ALL checks PASSED — data is clean.")
    else:
        print("❌ [Lake Integrity] SOME checks FAILED — see details above.")
        print("")
        print("   Common fixes:")
        print("   • Missing CSV dates    → make build")
        print("   • Legacy lake outdated → make buildall")
        print("   • Schema mismatch      → make build  (rebuilds from scratch)")
    print("=" * 60 + "\n")

    return passed, output


def run_integrity_checks_silent() -> tuple[bool, list[str]]:
    """
    Runs integrity checks and returns a structured list of failure messages.

    Suitable for the FastAPI backend: no stdout pollution, returns structured
    data that can be included in SSE events.

    Returns:
        tuple[bool, list[str]]:
            - bool: True if all passed.
            - list[str]: List of failure/warning messages (empty if all passed).
    """
    buf = io.StringIO()
    old_stdout, old_stderr = sys.stdout, sys.stderr
    sys.stdout = buf
    sys.stderr = buf

    old_cwd = os.getcwd()
    try:
        os.chdir(REPO_ROOT)
        exit_code = pytest.main(
            [
                *_SUITES,
                "-m",
                "integration",
                "--tb=line",  # minimal output
                "--no-header",
                "-q",
                f"--rootdir={REPO_ROOT}",
            ]
        )
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr
        os.chdir(old_cwd)

    output = buf.getvalue()
    passed = exit_code == 0

    # Extract only FAILED / ERROR lines for structured output
    messages: list[str] = []
    for line in output.splitlines():
        line_stripped = line.strip()
        if line_stripped.startswith("FAILED") or line_stripped.startswith("ERROR"):
            messages.append(line_stripped)
        elif "❌" in line_stripped or "⚠️" in line_stripped:
            messages.append(line_stripped)

    if passed:
        messages = ["✅ All lake integrity checks passed."]

    return passed, messages


if __name__ == "__main__":
    success, _ = run_integrity_checks(verbose=True)
    sys.exit(0 if success else 1)
