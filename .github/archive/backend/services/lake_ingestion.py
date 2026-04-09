"""
lake_ingestion.py — Universal CSV ingestion service for all three lakes.

A single trading session (CSV file) is always ingested into MAIN + LEGACY + BETA
lakes in one atomic operation, regardless of which FE tab triggered the upload.

Design rationale:
    The three lakes (main, legacy, beta) differ only in their processing algorithm,
    NOT in their input data. A missing session in any lake silently corrupts rolling
    20D CVD calculations. Separating ingestion per lake was the root cause of the
    phantom-date bug (2026-03-16 in main only). This module eliminates that risk.

SSE event shape:
    {"event": "log",       "data": "[MAIN] 🌊 Starting tiered-CVD ingestion..."}
    {"event": "integrity", "data": "🔬 Running post-ingest integrity checks..."}
    {"event": "done",      "data": "✅ All lakes updated. Main: 30, Legacy: 30, Beta: 30"}
    {"event": "error",     "data": "[LEGACY] ❌ Data lake update failed: ..."}
"""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncGenerator

import anyio

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.services import whale_beta_service, whale_legacy_service, whale_main_service
from lake_integrity import run_integrity_checks_silent

# Ordered list of (label, service_module) — ingested sequentially so a single
# temp file can be shared without race conditions.
_LAKES = [
    ("MAIN", whale_main_service),
    ("LEGACY", whale_legacy_service),
    ("BETA", whale_beta_service),
]


async def _run_integrity_async() -> tuple[bool, list[str]]:
    """
    Runs lake integrity checks off the event loop.

    Returns:
        tuple[bool, list[str]]: (all_passed, list of human-readable result lines)
    """
    return await anyio.to_thread.run_sync(lambda: run_integrity_checks_silent())


async def stream_all_lakes(csv_path: str) -> AsyncGenerator[dict, None]:
    """
    Ingests one CSV into MAIN, LEGACY, and BETA lakes sequentially, then runs
    integrity checks. Cleans up the temp file after all ingestions complete.

    Args:
        csv_path (str): Absolute path to the (temporary) uploaded CSV file.

    Yields:
        dict: SSE event dicts. Events: 'log', 'integrity', 'done', 'error'.
    """
    any_error = False

    try:
        for label, service in _LAKES:
            yield {"event": "log", "data": f"──── [{label}] Starting ingestion ────"}
            try:
                async for line in service.run_lake_update_stream(csv_path):
                    # Detect errors yielded as strings (caught inside run_lake_update_stream).
                    # Without this check, "❌ ERROR: ..." lines would silently pass as log
                    # events and any_error would stay False — hiding the failure entirely.
                    if line.startswith("❌") or ("❌" in line and "ERROR" in line.upper()):
                        any_error = True
                        yield {"event": "error", "data": f"[{label}] {line}"}
                    else:
                        yield {"event": "log", "data": f"[{label}] {line}"}
            except Exception as exc:
                yield {"event": "error", "data": f"[{label}] ❌ {exc}"}
                any_error = True
    finally:
        # Always clean up temp file — even if one lake failed mid-stream.
        try:
            os.remove(csv_path)
        except OSError:
            pass

    if any_error:
        yield {"event": "error", "data": "⚠️ One or more lakes failed — see errors above."}
        return

    # --- Post-ingest integrity checks ---
    yield {"event": "integrity", "data": "🔬 Running post-ingest integrity checks..."}
    try:
        passed, messages = await _run_integrity_async()
        for msg in messages:
            yield {"event": "integrity", "data": msg}
        status = (
            "✅ Integrity: ALL checks passed — data is clean."
            if passed
            else "❌ Integrity: SOME checks failed — see messages above."
        )
        yield {"event": "integrity", "data": status}
    except Exception as exc:
        yield {"event": "integrity", "data": f"⚠️ Integrity checks error: {exc}"}

    counts = {
        "main": whale_main_service.get_lake_session_count(),
        "legacy": whale_legacy_service.get_lake_session_count(),
        "beta": whale_beta_service.get_lake_session_count(),
    }
    yield {
        "event": "done",
        "data": (
            f"✅ All lakes updated. "
            f"Main: {counts['main']} | Legacy: {counts['legacy']} | Beta: {counts['beta']}"
        ),
    }
