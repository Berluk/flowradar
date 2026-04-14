"""
views.py — Views for apps/market.

Async view uses Django native View — DRF's APIView.dispatch() is sync-only.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from services.market_quotes_service import QuoteItem, get_quotes
from services.volume_profile_service import get_volume_profile


@method_decorator(csrf_exempt, name="dispatch")
class MarketQuotesView(View):
    """GET /api/market-quotes — cached Yahoo Finance quotes for major indices."""

    async def get(self, request) -> JsonResponse:
        """
        Returns cached market quotes for major indices and assets.

        Backed by a 60-second in-memory cache — Yahoo Finance is called at most
        once per minute regardless of frontend poll frequency.

        Returns:
            JsonResponse: List of quote dicts (sym, label, price, change_pct, prev_close).
        """
        try:
            quotes: list[QuoteItem] = await get_quotes()
            return JsonResponse(quotes, safe=False)
        except Exception as exc:
            return JsonResponse(
                {"detail": f"Market quotes unavailable: {exc}"},
                status=503,
            )


@method_decorator(csrf_exempt, name="dispatch")
class VolumeProfileView(View):
    """GET /api/market/volume-profile/<ticker> — Dark Pool Volume-at-Price profile.

    Query params:
        days   (int)   : Number of recent trading-day files to include. One of 7 / 14 / 30.
                         Defaults to 30.
        bucket (float) : Price bin width in dollars. One of 0.5 / 1.0 / 2.0.
                         Defaults to 1.0.

    Returns:
        200: VolumeProfilePayload JSON with ``bars``, ``poc_price``, ``date_range``.
        400: If ticker param is missing.
        404: If ticker has no prints in the requested window.
        503: If the dark_pool_feed directory is missing or unreadable.
    """

    async def get(self, request, ticker: str) -> JsonResponse:
        """
        Returns Dark Pool Volume Profile for a given ticker.

        Args:
            request: Django HTTP request.
            ticker:  Equity ticker symbol from URL path.

        Returns:
            JsonResponse with VolumeProfilePayload or error detail.
        """
        try:
            days = int(request.GET.get("days", 30))
        except (TypeError, ValueError):
            days = 30

        try:
            raw_bucket = request.GET.get("bucket", "auto")
            bucket = 0.0 if raw_bucket == "auto" else float(raw_bucket)
        except (TypeError, ValueError):
            bucket = 0.0

        try:
            payload = await get_volume_profile(ticker=ticker, days=days, bucket=bucket)
            return JsonResponse(payload)
        except ValueError as exc:
            return JsonResponse({"detail": str(exc)}, status=404)
        except FileNotFoundError as exc:
            return JsonResponse({"detail": str(exc)}, status=503)
        except Exception as exc:
            return JsonResponse(
                {"detail": f"Volume profile unavailable: {exc}"},
                status=503,
            )
