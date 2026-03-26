"""
views.py — Views for apps/ai.

All views use Django native View (async) — DRF's APIView.dispatch() is sync-only.
"""

from __future__ import annotations

import json

from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.analysis.models import AnalysisRun
from services import gemini_service


@method_decorator(csrf_exempt, name="dispatch")
class AiInterpretView(View):
    """POST /api/ai/interpret — SSE stream of Gemini interpretation."""

    async def post(self, request) -> StreamingHttpResponse:
        """
        Streams Gemini Flash interpretation of dark pool analysis via SSE.

        Request body (JSON):
            ticker (str): Stock ticker symbol.
            summary_json (str): Full JSON summary from whale_pool_feed analysis.
            raw_logs (list[str]): Raw terminal output lines.
            locale (str): Response language — 'en' or 'pl' (default 'en').
            history_snapshot (str | None): Optional plain-text summary of the
                last ~20 trading sessions. Injected verbatim into the prompt
                (never filtered) so the model can detect gradual trend shifts.

        SSE events:
            chunk → append JSON.parse(data) to displayed text
            done  → interpretation complete
            error → display error message

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        ticker: str = body.get("ticker", "")
        summary_json: str = body.get("summary_json", "")
        raw_logs: list[str] = body.get("raw_logs", [])
        locale: str = body.get("locale", "en")
        history_snapshot: str | None = body.get("history_snapshot") or None

        if not ticker:

            async def _err():
                yield "event: error\ndata: ticker is required\n\n"

            return _sse_response(_err())

        async def event_generator():
            try:
                async for chunk in gemini_service.stream_ai_interpretation(
                    ticker=ticker,
                    summary_json=summary_json,
                    raw_logs=raw_logs,
                    locale=locale,
                    history_snapshot=history_snapshot,
                ):
                    yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"

                yield f"event: done\ndata: {json.dumps({'status': 'ok', 'ticker': ticker.upper()})}\n\n"

            except RuntimeError as exc:
                yield f"event: error\ndata: {exc}\n\n"
            except Exception as exc:
                yield f"event: error\ndata: Unexpected error: {exc}\n\n"

        return _sse_response(event_generator())


@method_decorator(csrf_exempt, name="dispatch")
class AiSaveView(View):
    """PATCH /api/ai/save/<run_id> — persist AI interpretation to AnalysisRun."""

    async def patch(self, request, run_id: int) -> JsonResponse:
        """
        Persists finished AI interpretation text to the analysis_runs record.

        Args:
            request: Django request. JSON body with 'ai_interpretation' field.
            run_id (int): Primary key of the AnalysisRun record.

        Returns:
            JsonResponse: Confirmation or 404.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        ai_interpretation: str = body.get("ai_interpretation", "")
        if not ai_interpretation:
            return JsonResponse({"detail": "ai_interpretation is required."}, status=400)

        updated = await AnalysisRun.objects.filter(pk=run_id).aupdate(
            ai_interpretation=ai_interpretation
        )
        if not updated:
            return JsonResponse({"detail": f"Run {run_id} not found."}, status=404)
        return JsonResponse({"status": "saved", "run_id": str(run_id)})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse_response(generator) -> StreamingHttpResponse:
    """Wraps an async generator in a StreamingHttpResponse with SSE headers."""
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
