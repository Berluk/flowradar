"""
crypto_data_service.py — External market data fetcher for the RWA / tokenization assistant.

Fetches data from four free-tier public APIs concurrently:
  1. CoinGecko — token prices for key RWA/infrastructure assets
  2. DefiLlama — TVL per RWA protocol
  3. Alternative.me — Crypto Fear & Greed Index
  4. CryptoPanic — latest news filtered by tokenization / RWA topics

No API keys are required for any of the sources.

Environment variables:
    None required.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_COINGECKO_URL = "https://api.coingecko.com/api/v3/coins/markets"
_DEFILLAMA_URL = "https://api.llama.fi/protocols"
_FNG_URL = "https://api.alternative.me/fng/"
_CRYPTOPANIC_URL = "https://cryptopanic.com/api/v1/posts/"

# RWA / tokenization infrastructure token IDs (CoinGecko IDs)
_RWA_TOKEN_IDS: list[str] = [
    "chainlink",  # LINK — oracle / CCIP
    "ondo-finance",  # ONDO — tokenised US treasuries
    "maker",  # MKR — DAI / RWA vaults
    "mantra-dao",  # MANTRA (OM) — RWA chain
    "realio-network",  # RIO — Realio Network
    "centrifuge",  # CFG — Centrifuge (real-world assets on-chain)
    "maple",  # MPL — Maple Finance
    "iota",  # IOTA — enterprise DLT / tokenization
]

# DefiLlama category filter
_DEFILLAMA_RWA_CATEGORY = "RWA"

# Protocols of interest (lowercase match)
_DEFILLAMA_PROTOCOLS: set[str] = {
    "ondo finance",
    "superstate",
    "franklin onchain",
    "securitize",
    "buidl",
    "centrifuge",
    "maple finance",
}

# CryptoPanic currencies filter
_CRYPTOPANIC_CURRENCIES = "LINK,ONDO,MKR"

# HTTP timeouts (seconds)
_TIMEOUT = 10.0

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _get_coingecko_prices(client: httpx.AsyncClient) -> list[dict]:
    """Fetch token prices from CoinGecko public /coins/markets endpoint.

    Args:
        client (httpx.AsyncClient): Shared HTTP client.

    Returns:
        list[dict]: One item per token with symbol, name, price, and 24h change.
    """
    try:
        resp = await client.get(
            _COINGECKO_URL,
            params={
                "vs_currency": "usd",
                "ids": ",".join(_RWA_TOKEN_IDS),
                "order": "market_cap_desc",
                "per_page": len(_RWA_TOKEN_IDS),
                "page": 1,
                "sparkline": False,
            },
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        data: list[dict] = resp.json()
        return [
            {
                "id": item.get("id"),
                "symbol": item.get("symbol", "").upper(),
                "name": item.get("name"),
                "price_usd": item.get("current_price"),
                "change_24h_pct": item.get("price_change_percentage_24h"),
                "market_cap_usd": item.get("market_cap"),
            }
            for item in data
        ]
    except Exception as exc:
        logger.warning("CoinGecko fetch failed: %s", exc)
        return []


async def _get_defillama_rwa_tvl(client: httpx.AsyncClient) -> list[dict]:
    """Fetch RWA protocol TVL from DefiLlama /protocols endpoint.

    Filters protocols by category == 'RWA' and returns only the protocols
    tracked in ``_DEFILLAMA_PROTOCOLS``.

    Args:
        client (httpx.AsyncClient): Shared HTTP client.

    Returns:
        list[dict]: Protocol name + TVL (USD).
    """
    try:
        resp = await client.get(_DEFILLAMA_URL, timeout=_TIMEOUT)
        resp.raise_for_status()
        all_protocols: list[dict] = resp.json()

        results: list[dict] = []
        for proto in all_protocols:
            name_lower = (proto.get("name") or "").lower()
            if any(tracked in name_lower for tracked in _DEFILLAMA_PROTOCOLS):
                results.append(
                    {
                        "name": proto.get("name"),
                        "tvl_usd": proto.get("tvl"),
                        "category": proto.get("category"),
                    }
                )
        return results
    except Exception as exc:
        logger.warning("DefiLlama fetch failed: %s", exc)
        return []


async def _get_fear_greed_index(client: httpx.AsyncClient) -> dict:
    """Fetch the current Crypto Fear & Greed Index from Alternative.me.

    Args:
        client (httpx.AsyncClient): Shared HTTP client.

    Returns:
        dict: Keys ``value`` (int) and ``label`` (str), e.g. {"value": 62, "label": "Greed"}.
              Returns empty dict on failure.
    """
    try:
        resp = await client.get(_FNG_URL, params={"limit": 1}, timeout=_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        entry = payload.get("data", [{}])[0]
        return {
            "value": int(entry.get("value", 0)),
            "label": entry.get("value_classification", "Unknown"),
            "timestamp": entry.get("timestamp"),
        }
    except Exception as exc:
        logger.warning("Fear & Greed fetch failed: %s", exc)
        return {}


async def _get_rwa_news(client: httpx.AsyncClient, limit: int) -> list[dict]:
    """Fetch latest RWA / tokenization news from CryptoPanic public API.

    Args:
        client (httpx.AsyncClient): Shared HTTP client.
        limit (int): Maximum number of news items to return.

    Returns:
        list[dict]: News items — title, source, url, published_at.
    """
    try:
        resp = await client.get(
            _CRYPTOPANIC_URL,
            params={
                "auth_token": "anonymous",
                "currencies": _CRYPTOPANIC_CURRENCIES,
                "public": "true",
            },
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
        results_raw: list[dict] = payload.get("results", [])
        return [
            {
                "title": item.get("title"),
                "source": (item.get("source") or {}).get("title"),
                "url": item.get("url"),
                "published_at": item.get("published_at"),
            }
            for item in results_raw[:limit]
        ]
    except Exception as exc:
        logger.warning("CryptoPanic fetch failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def fetch_rwa_market_context() -> dict:
    """Fetch RWA market data concurrently from CoinGecko, DefiLlama, and Alternative.me.

    Fires all three HTTP requests in parallel and aggregates results.
    Individual failures are logged and replaced with empty collections —
    the function never raises even if all sources fail.

    Returns:
        dict: Aggregated market snapshot with keys:
            - ``tokens`` (list[dict]) — token prices from CoinGecko.
            - ``rwa_tvl`` (list[dict]) — RWA protocol TVL from DefiLlama.
            - ``fear_greed`` (dict) — current Fear & Greed index.
            - ``fetched_at`` (str) — ISO 8601 UTC timestamp of the fetch.
    """
    async with httpx.AsyncClient() as client:
        tokens, rwa_tvl, fear_greed = await asyncio.gather(
            _get_coingecko_prices(client),
            _get_defillama_rwa_tvl(client),
            _get_fear_greed_index(client),
        )

    return {
        "tokens": tokens,
        "rwa_tvl": rwa_tvl,
        "fear_greed": fear_greed,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


async def fetch_rwa_news(limit: int = 10) -> list[dict]:
    """Fetch recent RWA / tokenization news headlines from CryptoPanic.

    Args:
        limit (int): Maximum number of items to return. Defaults to 10.

    Returns:
        list[dict]: Each item has ``title``, ``source``, ``url``, ``published_at``.
                    Returns empty list on network or parse failure.
    """
    async with httpx.AsyncClient() as client:
        return await _get_rwa_news(client, limit)


def build_market_context_block(context: dict, news: list[dict]) -> str:
    """Format fetched market data into a structured string for Claude's system prompt.

    Mirrors ``_build_lake_context_block()`` in ``portfolio_assistant_service.py``.
    Produces a human-readable block with token prices, RWA TVL, Fear & Greed,
    and latest news headlines.

    Args:
        context (dict): Output of ``fetch_rwa_market_context()``.
        news (list[dict]): Output of ``fetch_rwa_news()``.

    Returns:
        str: Formatted context block ready for injection into the system prompt.
    """
    lines: list[str] = [
        "=== LIVE MARKET CONTEXT ===",
        f"Fetched at: {context.get('fetched_at', 'N/A')}",
        "",
    ]

    # Token prices
    tokens: list[dict] = context.get("tokens", [])
    if tokens:
        lines.append("## RWA & Infrastructure Token Prices")
        for tok in tokens:
            price = tok.get("price_usd")
            chg = tok.get("change_24h_pct")
            price_str = f"${price:,.4f}" if price is not None else "N/A"
            chg_str = f"{chg:+.2f}%" if chg is not None else "N/A"
            lines.append(
                f"  {tok.get('symbol', '?'):>6} ({tok.get('name', '')}): {price_str}  24h: {chg_str}"
            )
        lines.append("")

    # RWA TVL
    rwa_tvl: list[dict] = context.get("rwa_tvl", [])
    if rwa_tvl:
        lines.append("## RWA Protocol TVL (DefiLlama)")
        for proto in rwa_tvl:
            tvl = proto.get("tvl_usd")
            tvl_str = (
                f"${tvl / 1e9:.2f}B"
                if tvl and tvl >= 1e9
                else (f"${tvl / 1e6:.1f}M" if tvl else "N/A")
            )
            lines.append(f"  {proto.get('name', '?')}: {tvl_str}")
        lines.append("")

    # Fear & Greed
    fg: dict = context.get("fear_greed", {})
    if fg:
        lines.append("## Crypto Fear & Greed Index")
        lines.append(f"  Value: {fg.get('value', 'N/A')} / 100 — {fg.get('label', 'N/A')}")
        lines.append("")

    # News
    if news:
        lines.append("## Recent RWA / Tokenization News")
        for item in news:
            pub = item.get("published_at", "")[:10]
            lines.append(f"  [{pub}] {item.get('title', '')} — {item.get('source', '')}")
        lines.append("")

    lines.append("=== END MARKET CONTEXT ===")
    return "\n".join(lines)
