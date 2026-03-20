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
