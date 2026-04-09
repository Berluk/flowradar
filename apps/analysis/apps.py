"""
apps.py — AppConfig for apps.analysis.

Registers the analysis app under the apps/ namespace so Django resolves it
as `apps.analysis` rather than just `analysis`.
"""

import threading

from django.apps import AppConfig


class AnalysisConfig(AppConfig):
    """Django app config for the analysis domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.analysis"
    verbose_name = "Analysis"

    def ready(self) -> None:
        """Trigger forward-return backfill in background on every server startup."""
        import sys

        # Skip during management command introspection (makemigrations, etc.)
        # and during test runs to avoid hitting yfinance in CI.
        if "runserver" not in sys.argv and "uvicorn" not in " ".join(sys.argv):
            return

        def _run_backfill() -> None:
            import time

            # Brief delay so DB connections are fully ready before we query.
            time.sleep(8)
            try:
                from django.core.management import call_command

                call_command("backfill_forward_returns", verbosity=0)
            except Exception:
                pass  # Never crash the server on backfill failure

        thread = threading.Thread(target=_run_backfill, daemon=True, name="backfill-fwd-returns")
        thread.start()
