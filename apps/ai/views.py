"""
views.py — Views for apps/ai.

All views use Django native View (async) — DRF's APIView.dispatch() is sync-only.
"""

from __future__ import annotations

import json
import logging

from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.analysis.models import AnalysisFeedback, AnalysisRun
from services import dark_pool_ai_service

logger = logging.getLogger(__name__)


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
            volume_profile (dict | None): Optional VolumeProfilePayload dict
                (from /api/market/volume-profile/<ticker>). Formatted into a
                concise text block and injected into the prompt so the model
                can cross-reference WHERE institutions traded (POC, top nodes)
                against the CVD directional signals.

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
        volume_profile: dict | None = body.get("volume_profile") or None

        # Build a concise VP summary string for the prompt (None if no VP data sent)
        volume_profile_summary: str | None = (
            _build_vp_summary(volume_profile, summary_json) if volume_profile else None
        )

        if not ticker:

            async def _err():
                yield "event: error\ndata: ticker is required\n\n"

            return _sse_response(_err())

        async def event_generator():
            full_response: list[str] = []
            try:
                async for chunk in dark_pool_ai_service.stream_ai_interpretation(
                    ticker=ticker,
                    summary_json=summary_json,
                    raw_logs=raw_logs,
                    locale=locale,
                    history_snapshot=history_snapshot,
                    volume_profile_summary=volume_profile_summary,
                ):
                    full_response.append(chunk)
                    yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"

                yield f"event: done\ndata: {json.dumps({'status': 'ok', 'ticker': ticker.upper()})}\n\n"

                # Save feedback record after stream completes (best-effort, non-blocking)
                await _save_dp_feedback(
                    ticker=ticker,
                    summary_json_str=summary_json,
                    ai_interpretation="".join(full_response),
                    volume_profile=volume_profile,
                )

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


_REGIME_TO_VERDICT: dict[str, str] = {
    "SWING ACCUMULATION": AnalysisFeedback.VERDICT_BULLISH,
    "ACCUMULATION": AnalysisFeedback.VERDICT_BULLISH,
    "SWING DISTRIBUTION": AnalysisFeedback.VERDICT_BEARISH,
    "DISTRIBUTION": AnalysisFeedback.VERDICT_BEARISH,
    "NEUTRAL / NOISE": AnalysisFeedback.VERDICT_NEUTRAL,
    "NEUTRAL": AnalysisFeedback.VERDICT_NEUTRAL,
}

_REGIME_NORMALISED: dict[str, str] = {
    "SWING ACCUMULATION": AnalysisFeedback.REGIME_ACCUMULATION,
    "ACCUMULATION": AnalysisFeedback.REGIME_ACCUMULATION,
    "SWING DISTRIBUTION": AnalysisFeedback.REGIME_DISTRIBUTION,
    "DISTRIBUTION": AnalysisFeedback.REGIME_DISTRIBUTION,
    "NEUTRAL / NOISE": AnalysisFeedback.REGIME_NEUTRAL,
    "NEUTRAL": AnalysisFeedback.REGIME_NEUTRAL,
}


async def _save_dp_feedback(
    ticker: str,
    summary_json_str: str,
    ai_interpretation: str = "",
    volume_profile: dict | None = None,
) -> None:
    """
    Creates an AnalysisFeedback record after a dark pool AI analysis completes.

    Extracts regime, regime_score, and regime_streak from summary_json.
    Infers ai_verdict from the regime direction.  Silently logs and returns
    on any error so that a persistence failure never breaks the SSE stream.

    Args:
        ticker (str): Stock ticker symbol.
        summary_json_str (str): JSON string of whale_pool_feed summary metrics.
        ai_interpretation (str): Full Gemini response text (joined chunks).
        volume_profile (dict | None): VolumeProfilePayload dict if sent with the request.
    """
    import datetime

    try:
        summary: dict = json.loads(summary_json_str) if summary_json_str else {}
    except (json.JSONDecodeError, ValueError):
        summary = {}

    raw_regime: str = summary.get("regime", "NEUTRAL")
    regime = _REGIME_NORMALISED.get(raw_regime, AnalysisFeedback.REGIME_NEUTRAL)
    ai_verdict = _REGIME_TO_VERDICT.get(raw_regime, AnalysisFeedback.VERDICT_NEUTRAL)

    # regime_score: cvd_block_20d normalised by dynamic_noise_floor, capped at [-10, 10]
    regime_score: float | None = None
    cvd_block = summary.get("cvd_block_20d")
    noise_floor = summary.get("dynamic_noise_floor_usd")
    if cvd_block is not None and noise_floor and float(noise_floor) > 0:
        raw_score = float(cvd_block) / float(noise_floor)
        regime_score = max(-10.0, min(10.0, raw_score))

    regime_streak: int | None = summary.get("regime_streak_sessions")

    # Determine analysis_date: use last_date from summary, else today
    last_date_str: str | None = summary.get("last_date")
    try:
        analysis_date = (
            datetime.date.fromisoformat(last_date_str) if last_date_str else datetime.date.today()
        )
    except ValueError:
        analysis_date = datetime.date.today()

    vp_json: str | None = None
    if volume_profile:
        try:
            vp_json = json.dumps(volume_profile)
        except (TypeError, ValueError):
            pass

    try:
        await AnalysisFeedback.objects.acreate(
            ticker=ticker.upper(),
            analysis_date=analysis_date,
            analysis_type=AnalysisFeedback.ANALYSIS_TYPE_DP,
            regime=regime,
            regime_score=regime_score,
            regime_streak=regime_streak,
            ai_verdict=ai_verdict,
            ai_model=AnalysisFeedback.MODEL_GEMINI,
            ai_interpretation=ai_interpretation or None,
            summary_json=summary_json_str or None,
            volume_profile_json=vp_json,
        )
    except Exception as exc:
        logger.warning("AnalysisFeedback save failed for %s: %s", ticker, exc)


def _build_vp_summary(vp: dict, summary_json_str: str) -> str:
    """
    Formats a VolumeProfilePayload dict into a concise human-readable text block
    for injection into the Gemini prompt.

    Extracts the POC, its relationship to the current price (from summary_json),
    and the top-5 price concentration nodes.  Returns an empty string on any
    parsing failure so the prompt is never broken by bad/missing VP data.

    Args:
        vp (dict): VolumeProfilePayload dict from volume_profile_service.
        summary_json_str (str): JSON string of the whale_pool_feed summary
            (used to read ``last_price`` for the POC-vs-price calculation).

    Returns:
        str: Multi-line formatted text block, or '' on failure.
    """
    try:
        bars: list[dict] = vp.get("bars", [])
        poc_price: float = float(vp.get("poc_price", 0) or 0)
        total_dp_size: int = int(vp.get("total_dp_size", 1) or 1)
        days: int = int(vp.get("days", 30) or 30)
        date_range: dict = vp.get("date_range", {})
        from_date: str = date_range.get("from_date", "")
        to_date: str = date_range.get("to_date", "")

        if not bars or not poc_price:
            return ""

        # Pull current price from summary_json for POC-vs-price relationship
        last_price: float | None = None
        try:
            summary = json.loads(summary_json_str)
            lp = float(summary.get("last_price", 0) or 0)
            if lp > 0:
                last_price = lp
        except Exception:
            pass

        # Top-5 nodes sorted by dark pool volume (descending)
        top_bars = sorted(bars, key=lambda b: b["dp_size"], reverse=True)[:5]

        # POC positioning — directional interpretation vs current market price
        poc_context = ""
        if last_price and poc_price:
            diff = last_price - poc_price
            diff_pct = (diff / poc_price) * 100
            if abs(diff_pct) < 0.5:
                poc_context = (
                    f"≈ AT current price (${last_price:.2f}) — active anchor zone; "
                    "institutions are likely defending this level right now"
                )
            elif diff > 0:
                poc_context = (
                    f"${abs(diff):.2f} ({abs(diff_pct):.1f}%) BELOW current price (${last_price:.2f})"
                    " → institutions accumulated BELOW market; POC = future support on pullback"
                )
            else:
                poc_context = (
                    f"${abs(diff):.2f} ({abs(diff_pct):.1f}%) ABOVE current price (${last_price:.2f})"
                    " → institutions distributed ABOVE market; POC = overhead resistance / supply zone"
                )

        lines: list[str] = [
            f"Period: last {days} trading days  |  {from_date} → {to_date}",
            f"Total dark pool volume in period: {total_dp_size:,} shares",
            "",
            f"POC (Point of Control): ${poc_price:.2f}",
        ]
        if poc_context:
            lines.append(f"POC positioning: {poc_context}")

        lines += [
            "",
            "Top-5 dark pool price concentration nodes (ranked by volume):",
            f"  {'Price':>8}  {'DP Volume':>13}  {'% of Total':>11}  {'Prints':>7}",
            "  " + "─" * 46,
        ]
        for bar in top_bars:
            pct = (bar["dp_size"] / total_dp_size) * 100
            marker = "  ← POC" if bar.get("is_poc") else ""
            lines.append(
                f"  ${bar['price']:>7.2f}  {bar['dp_size']:>13,}  {pct:>10.1f}%  {bar['dp_prints']:>7}{marker}"
            )

        lines += [
            "",
            "Note: gaps between high-volume nodes are thin-liquidity zones (fast price movement).",
            "      Nodes above the POC = potential supply (overhead resistance).",
            "      Nodes below the POC = potential demand (support on pullback).",
        ]

        return "\n".join(lines)

    except Exception:
        return ""
