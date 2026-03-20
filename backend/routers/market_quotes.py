"""
market_quotes.py — FastAPI router for real-time market index quotes.

Endpoint:
  GET /api/market-quotes — returns cached Yahoo Finance quotes for major indices.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.services.market_quotes_service import QuoteItem, get_quotes

router = APIRouter(prefix="/api", tags=["market-quotes"])


class QuoteResponse(BaseModel):
    """Response schema for a single market quote."""

    sym: str
    label: str
    price: float | None
    change_pct: float | None
    prev_close: float | None


@router.get("/market-quotes", response_model=list[QuoteResponse])
async def market_quotes() -> list[QuoteResponse]:
    """
    Returns real-time market quotes for major indices and assets.

    Backed by a 60-second in-memory cache — Yahoo Finance is called
    at most once per minute, regardless of frontend poll frequency.

    Returns:
        list[QuoteResponse]: Quotes for S&P 500, NASDAQ, DOW, VIX,
                             Russell 2000, Gold, Oil, BTC, EUR/USD.
    """
    try:
        quotes: list[QuoteItem] = await get_quotes()
        return [QuoteResponse(**q) for q in quotes]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Market quotes unavailable: {exc}")
