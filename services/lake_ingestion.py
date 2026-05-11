"""
lake_ingestion.py — CSV ingestion service for the main lake.

A single trading session (CSV file) is ingested into the MAIN lake.
BETA lake ingestion is disabled — beta algorithm will be redesigned before re-enabling.

SSE event shape:
    {"event": "log",       "data": "[MAIN] 🌊 Starting tiered-CVD ingestion..."}
    {"event": "integrity", "data": "🔬 Running post-ingest integrity checks..."}
    {"event": "done",      "data": "✅ Lake updated. Main: 30"}
    {"event": "error",     "data": "[MAIN] ❌ Data lake update failed: ..."}
"""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncGenerator

import anyio
import anyio.to_thread

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from lake_integrity import run_integrity_checks_silent
from services import whale_main_service

# BETA lake ingestion disabled — beta algorithm will be redesigned before re-enabling.
_LAKES = [
    ("MAIN", whale_main_service),
]


async def _run_integrity_async() -> tuple[bool, list[str]]:
    """
    Runs lake integrity checks off the event loop.

    Returns:
        tuple[bool, list[str]]: (all_passed, list of human-readable result lines)
    """
    return await anyio.to_thread.run_sync(run_integrity_checks_silent)


async def stream_all_lakes(csv_path: str) -> AsyncGenerator[dict, None]:
    """
    Ingests one CSV into the MAIN lake, then runs integrity checks.
    Cleans up the temp file after ingestion completes.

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

    main_count = whale_main_service.get_lake_session_count()
    yield {
        "event": "done",
        "data": f"✅ Lake updated. Main: {main_count}",
    }
