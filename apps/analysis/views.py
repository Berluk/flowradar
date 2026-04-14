"""
views.py — Views for apps/analysis.

Sync views (history CRUD) use DRF APIView — auth, renderers, permissions included.
Async views (SSE analysis streams + compare) use Django's native View — DRF's
APIView.dispatch() is synchronous and cannot await async handler methods.
"""

from __future__ import annotations

import json
import os

import anyio
from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analysis.models import AnalysisRun
from apps.analysis.serializers import AnalysisRunSerializer
from services import whale_beta_service, whale_main_service

# ---------------------------------------------------------------------------
# History CRUD — sync, DRF APIView
# ---------------------------------------------------------------------------


class HistoryListView(APIView):
    """GET /api/history — paginated list of analysis run records."""

    def get(self, request: Request) -> Response:
        """
        Returns paginated analysis run history with optional filters.

        Args:
            request (Request): Query params: page, page_size, mode, ticker.

        Returns:
            Response: Paginated list of run records.
        """
        page = max(1, int(request.query_params.get("page", 1)))
        page_size = min(100, max(1, int(request.query_params.get("page_size", 20))))
        mode = request.query_params.get("mode")
        ticker = request.query_params.get("ticker")

        qs = AnalysisRun.objects.order_by("-run_at")
        if mode:
            qs = qs.filter(mode=mode)
        if ticker:
            qs = qs.filter(ticker=ticker.upper())

        offset = (page - 1) * page_size
        runs = qs[offset : offset + page_size]
        serializer = AnalysisRunSerializer(runs, many=True)
        return Response(serializer.data)


class HistoryDetailView(APIView):
    """GET /api/history/<pk>  — detail, DELETE /api/history/<pk>  — delete."""

    def _get_run(self, pk: int) -> AnalysisRun | None:
        try:
            return AnalysisRun.objects.get(pk=pk)
        except AnalysisRun.DoesNotExist:
            return None

    def get(self, request: Request, pk: int) -> Response:
        """
        Returns details for a single analysis run.

        Args:
            request (Request): HTTP request.
            pk (int): Run primary key.

        Returns:
            Response: Run detail or 404.
        """
        run = self._get_run(pk)
        if run is None:
            return Response({"detail": f"Run {pk} not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(AnalysisRunSerializer(run).data)

    def delete(self, request: Request, pk: int) -> Response:
        """
        Deletes a single analysis run record.

        Args:
            request (Request): HTTP request.
            pk (int): Run primary key.

        Returns:
            Response: Confirmation message or 404.
        """
        run = self._get_run(pk)
        if run is None:
            return Response({"detail": f"Run {pk} not found."}, status=status.HTTP_404_NOT_FOUND)
        run.delete()
        return Response({"detail": f"Run {pk} deleted."})


# ---------------------------------------------------------------------------
# Analysis SSE streams — async, Django native View
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class AnalysisStreamView(View):
    """
    GET /api/analysis/run/main → SSE: main whale analysis
    """

    async def get(self, request, mode: str) -> StreamingHttpResponse:
        """
        Streams whale analysis output as Server-Sent Events.

        Args:
            request: Django request. Query params: ticker (required), min_dom.
            mode (str): Expected 'main' — injected from URL pattern.

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        ticker = request.GET.get("ticker", "").upper()
        if not ticker:

            async def _err():
                yield "event: error\ndata: ticker query parameter is required\n\n"

            return _sse_response(_err())

        try:
            min_dom = float(request.GET.get("min_dom", 15.0))
        except (ValueError, TypeError):
            min_dom = 15.0
        force_min_dom: bool = request.GET.get("force_min_dom", "0") == "1"

        service = whale_main_service

        async def event_generator():
            run = await AnalysisRun.objects.acreate(
                ticker=ticker,
                mode=mode,
                min_dom=min_dom,
                status=AnalysisRun.STATUS_PENDING,
            )

            error_occurred = False
            try:
                async for line in service.run_analysis_stream(
                    ticker, min_dom=min_dom, force_min_dom=force_min_dom
                ):
                    yield f"event: log\ndata: {line}\n\n"
            except Exception as exc:
                yield f"event: error\ndata: {exc}\n\n"
                error_occurred = True

            chart_rel: str | None = await anyio.to_thread.run_sync(
                lambda: service.get_latest_chart(ticker)
            )
            # Append run_id as cache-buster so the browser always fetches the
            # freshly generated PNG rather than serving a stale cached version.
            chart_url = (
                f"/api/charts/{mode}/{os.path.basename(chart_rel)}?t={run.pk}"
                if chart_rel
                else None
            )

            summary_json: str | None = None
            history_snapshot: str | None = None
            if not error_occurred and mode == "main":
                summary_json = await anyio.to_thread.run_sync(
                    lambda: whale_main_service.build_summary_json(
                        ticker, min_dom, force_min_dom=force_min_dom
                    )
                )
                history_snapshot = (
                    await anyio.to_thread.run_sync(
                        lambda: whale_main_service.build_history_snapshot(ticker)
                    )
                    or None
                )

            run.status = AnalysisRun.STATUS_ERROR if error_occurred else AnalysisRun.STATUS_DONE
            run.chart_path = chart_url
            run.summary_json = summary_json
            await run.asave()

            yield (
                f"event: done\n"
                f"data: {json.dumps({'run_id': run.pk, 'ticker': ticker, 'chart_url': chart_url, 'status': run.status, 'summary_json': summary_json, 'history_snapshot': history_snapshot})}\n\n"
            )

        return _sse_response(event_generator())


@method_decorator(csrf_exempt, name="dispatch")
class BetaAnalysisStreamView(View):
    """GET /api/analysis/beta/run — SSE: beta whale analysis."""

    async def get(self, request) -> StreamingHttpResponse:
        """
        Streams beta whale analysis output as SSE.

        Args:
            request: Django request. Query params: ticker, min_dom, lang.

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        ticker = request.GET.get("ticker", "").upper()
        if not ticker:

            async def _err():
                yield "event: error\ndata: ticker query parameter is required\n\n"

            return _sse_response(_err())

        try:
            min_dom = float(request.GET.get("min_dom", 15.0))
        except (ValueError, TypeError):
            min_dom = 15.0
        lang = request.GET.get("lang", "en")
        force_min_dom: bool = request.GET.get("force_min_dom", "0") == "1"

        async def event_generator():
            run = await AnalysisRun.objects.acreate(
                ticker=ticker,
                mode=AnalysisRun.MODE_BETA,
                min_dom=min_dom,
                status=AnalysisRun.STATUS_PENDING,
            )

            error_occurred = False
            try:
                async for line in whale_beta_service.run_analysis_stream(
                    ticker, min_dom=min_dom, lang=lang, force_min_dom=force_min_dom
                ):
                    yield f"event: log\ndata: {line}\n\n"
            except Exception as exc:
                yield f"event: error\ndata: {exc}\n\n"
                error_occurred = True

            chart_rel: str | None = await anyio.to_thread.run_sync(
                lambda: whale_beta_service.get_latest_chart(ticker)
            )
            chart_url = (
                f"/api/charts/beta/{os.path.basename(chart_rel)}?t={run.pk}" if chart_rel else None
            )
            audit_json: str | None = await anyio.to_thread.run_sync(
                whale_beta_service.get_last_audit_json
            )

            run.status = AnalysisRun.STATUS_ERROR if error_occurred else AnalysisRun.STATUS_DONE
            run.chart_path = chart_url
            if not error_occurred:
                run.summary_json = await anyio.to_thread.run_sync(
                    lambda: whale_beta_service.build_summary_json(
                        ticker, min_dom, force_min_dom=force_min_dom
                    )
                )
            await run.asave()

            yield (
                f"event: done\n"
                f"data: {json.dumps({'run_id': run.pk, 'ticker': ticker, 'chart_url': chart_url, 'status': run.status, 'audit_json': audit_json, 'mode': 'beta'})}\n\n"
            )

        return _sse_response(event_generator())


@method_decorator(csrf_exempt, name="dispatch")
class BetaValidatorStreamView(View):
    """GET /api/analysis/beta/validate — SSE: cross-sectional CVD validator."""

    async def get(self, request) -> StreamingHttpResponse:
        """
        Streams CVD predictiveness validator output as SSE.

        Args:
            request: Django request. Query params: min_sessions, min_adv_usd, top_n.

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        try:
            min_sessions = int(request.GET.get("min_sessions", 10))
        except (ValueError, TypeError):
            min_sessions = 10
        try:
            min_adv_usd = float(request.GET.get("min_adv_usd", 1_000_000.0))
        except (ValueError, TypeError):
            min_adv_usd = 1_000_000.0
        try:
            top_n = int(request.GET.get("top_n", 50))
        except (ValueError, TypeError):
            top_n = 50

        async def event_generator():
            async for line in whale_beta_service.run_validator_stream(
                min_sessions=min_sessions,
                min_adv_usd=min_adv_usd,
                top_n=top_n,
            ):
                if line.startswith("__VALIDATOR_RESULT__"):
                    payload = line.replace("__VALIDATOR_RESULT__", "")
                    yield f"event: validator\ndata: {payload}\n\n"
                else:
                    yield f"event: log\ndata: {line}\n\n"
            yield f"event: done\ndata: {json.dumps({'status': 'done'})}\n\n"

        return _sse_response(event_generator())


@method_decorator(csrf_exempt, name="dispatch")
class BetaCompareView(View):
    """GET /api/analysis/beta/compare — JSON diff of Main vs Beta metrics."""

    async def get(self, request) -> JsonResponse:
        """
        Returns a JSON comparison of Main vs Beta key metrics for a ticker.

        Args:
            request: Django request. Query param: ticker (required).

        Returns:
            JsonResponse: Metrics dict or error.
        """
        ticker = request.GET.get("ticker", "").upper()
        if not ticker:
            return JsonResponse(
                {"detail": "ticker query parameter is required."},
                status=400,
            )
        try:
            result = await whale_beta_service.compute_compare_metrics(ticker)
            return JsonResponse(result)
        except Exception as exc:
            return JsonResponse({"detail": str(exc)}, status=500)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse_response(generator) -> StreamingHttpResponse:
    """
    Wraps an async generator in a StreamingHttpResponse with SSE headers.

    Args:
        generator: Async generator yielding SSE-formatted strings.

    Returns:
        StreamingHttpResponse: Ready-to-return SSE response.
    """
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
