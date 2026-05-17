"""
tests/crypto/test_crypto_data_service.py

Unit tests for services.crypto_data_service.

Coverage:
    fetch_rwa_market_context
        - returns dict with required keys: tokens / rwa_tvl / fear_greed / fetched_at
        - individual API failures are swallowed internally (returns empty collections)
        - fetched_at is an ISO 8601 string

    build_market_context_block
        - includes formatted token prices (symbol, price, 24h change)
        - includes RWA protocol TVL in human-readable units (B/M)
        - includes Fear & Greed label
        - handles completely empty context without raising

All HTTP calls are mocked — no network access required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services import crypto_data_service

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_async_client_ctx(mock_client: MagicMock):
    """Build a mock httpx.AsyncClient context manager.

    Args:
        mock_client (MagicMock): The client object yielded by __aenter__.

    Returns:
        MagicMock: Context manager mock compatible with ``async with`` syntax.
    """
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_client)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


# ---------------------------------------------------------------------------
# fetch_rwa_market_context
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_rwa_market_context_returns_all_keys():
    """Happy path: all three sources respond — result has all four expected keys."""
    fake_tokens = [{"symbol": "LINK", "price_usd": 12.5, "change_24h_pct": 1.2}]
    fake_tvl = [{"name": "Ondo Finance", "tvl_usd": 500_000_000}]
    fake_fg = {"value": 60, "label": "Greed"}
    mock_client = MagicMock()

    with (
        patch(
            "services.crypto_data_service._get_coingecko_prices",
            new=AsyncMock(return_value=fake_tokens),
        ),
        patch(
            "services.crypto_data_service._get_defillama_rwa_tvl",
            new=AsyncMock(return_value=fake_tvl),
        ),
        patch(
            "services.crypto_data_service._get_fear_greed_index",
            new=AsyncMock(return_value=fake_fg),
        ),
        patch(
            "services.crypto_data_service.httpx.AsyncClient",
            return_value=_make_async_client_ctx(mock_client),
        ),
    ):
        result = await crypto_data_service.fetch_rwa_market_context()

    assert result["tokens"] == fake_tokens
    assert result["rwa_tvl"] == fake_tvl
    assert result["fear_greed"] == fake_fg
    assert "fetched_at" in result
    assert isinstance(result["fetched_at"], str)
    # Must be a valid ISO timestamp (contains 'T' separator)
    assert "T" in result["fetched_at"]


@pytest.mark.asyncio
async def test_fetch_rwa_market_context_coingecko_failure_returns_empty_tokens():
    """When CoinGecko is unavailable, tokens is [] — function does not raise."""
    mock_client = MagicMock()

    with (
        patch(
            "services.crypto_data_service._get_coingecko_prices",
            # Internal helpers already catch exceptions and return [] —
            # simulate the helper itself returning empty list
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "services.crypto_data_service._get_defillama_rwa_tvl",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "services.crypto_data_service._get_fear_greed_index",
            new=AsyncMock(return_value={}),
        ),
        patch(
            "services.crypto_data_service.httpx.AsyncClient",
            return_value=_make_async_client_ctx(mock_client),
        ),
    ):
        result = await crypto_data_service.fetch_rwa_market_context()

    assert result["tokens"] == []
    assert result["rwa_tvl"] == []
    assert result["fear_greed"] == {}


@pytest.mark.asyncio
async def test_fetch_rwa_market_context_fetched_at_is_iso_utc():
    """fetched_at must end with UTC offset marker (+00:00 or Z)."""
    mock_client = MagicMock()

    with (
        patch(
            "services.crypto_data_service._get_coingecko_prices",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "services.crypto_data_service._get_defillama_rwa_tvl",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "services.crypto_data_service._get_fear_greed_index",
            new=AsyncMock(return_value={}),
        ),
        patch(
            "services.crypto_data_service.httpx.AsyncClient",
            return_value=_make_async_client_ctx(mock_client),
        ),
    ):
        result = await crypto_data_service.fetch_rwa_market_context()

    fetched_at = result["fetched_at"]
    assert "+00:00" in fetched_at or fetched_at.endswith("Z"), (
        f"fetched_at must be UTC: {fetched_at}"
    )


# ---------------------------------------------------------------------------
# build_market_context_block
# ---------------------------------------------------------------------------


def test_build_market_context_block_formats_token_prices():
    """Token price block must include symbol, USD price, and 24h change."""
    context = {
        "tokens": [
            {
                "symbol": "LINK",
                "name": "Chainlink",
                "price_usd": 12.5,
                "change_24h_pct": 1.2,
            }
        ],
        "rwa_tvl": [],
        "fear_greed": {},
        "fetched_at": "2026-05-17T12:00:00+00:00",
    }
    block = crypto_data_service.build_market_context_block(context, [])
    assert "LINK" in block
    assert "$12.5000" in block
    assert "+1.20%" in block


def test_build_market_context_block_formats_tvl_in_billions():
    """TVL >= 1B must be displayed in $X.XXB format."""
    context = {
        "tokens": [],
        "rwa_tvl": [{"name": "Ondo Finance", "tvl_usd": 1_500_000_000}],
        "fear_greed": {},
        "fetched_at": "2026-05-17T12:00:00+00:00",
    }
    block = crypto_data_service.build_market_context_block(context, [])
    assert "Ondo Finance" in block
    assert "$1.50B" in block


def test_build_market_context_block_formats_tvl_in_millions():
    """TVL < 1B must be displayed in $X.XM format."""
    context = {
        "tokens": [],
        "rwa_tvl": [{"name": "Maple Finance", "tvl_usd": 75_000_000}],
        "fear_greed": {},
        "fetched_at": "2026-05-17T12:00:00+00:00",
    }
    block = crypto_data_service.build_market_context_block(context, [])
    assert "Maple Finance" in block
    assert "$75.0M" in block


def test_build_market_context_block_includes_fear_greed():
    """Fear & Greed index value and label must appear in the block."""
    context = {
        "tokens": [],
        "rwa_tvl": [],
        "fear_greed": {"value": 55, "label": "Greed"},
        "fetched_at": "2026-05-17T12:00:00+00:00",
    }
    block = crypto_data_service.build_market_context_block(context, [])
    assert "Greed" in block
    assert "55" in block


def test_build_market_context_block_handles_empty_context():
    """Empty context must not raise — returns a non-empty string."""
    block = crypto_data_service.build_market_context_block({}, [])
    assert isinstance(block, str)
    assert len(block) > 0


def test_build_market_context_block_handles_none_price():
    """Token with price_usd=None must not raise — shows N/A."""
    context = {
        "tokens": [{"symbol": "XYZ", "name": "Unknown", "price_usd": None, "change_24h_pct": None}],
        "rwa_tvl": [],
        "fear_greed": {},
        "fetched_at": "2026-05-17T12:00:00+00:00",
    }
    block = crypto_data_service.build_market_context_block(context, [])
    assert "XYZ" in block
    assert "N/A" in block
