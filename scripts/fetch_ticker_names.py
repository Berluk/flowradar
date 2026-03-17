"""
fetch_ticker_names.py
Fetches longName + sector from yfinance for top N tickers from the lake.
Saves result to scripts/ticker_meta.json for later use in the frontend.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import polars as pl
import yfinance as yf

# ── Config ─────────────────────────────────────────────────────────────────────
LAKE_FILES = ["whale_pool_lake.parquet", "whale_pool_lake_legacy.parquet"]
TOP_N = 350
MAX_WORKERS = 8          # parallel yfinance calls
OUTPUT_PATH = Path("scripts/ticker_meta.json")

# Tickers that MUST be included regardless of lake frequency
MUST_INCLUDE = [
    "NVDA", "AAPL", "MSFT", "TSLA", "SPY", "QQQ", "META", "AMZN",
    "GOOGL", "AMD", "PLTR", "COIN", "SMCI", "MSTR", "NOW", "GS",
    "JPM", "BAC", "NFLX", "CRM", "UBER", "SHOP", "SQ", "RBLX",
]

SECTOR_EMOJI: dict[str, str] = {
    "Technology":             "💻",
    "Communication Services": "📡",
    "Consumer Cyclical":      "🛍",
    "Consumer Defensive":     "🛒",
    "Healthcare":             "💊",
    "Financial Services":     "🏦",
    "Industrials":            "🏭",
    "Basic Materials":        "⛏",
    "Energy":                 "⚡",
    "Real Estate":            "🏠",
    "Utilities":              "🔌",
    "ETF":                    "📊",
    "Index":                  "📈",
    "Crypto":                 "🪙",
    "Unknown":                "⭐",
}

SECTOR_SHORT: dict[str, str] = {
    "Technology":             "Tech",
    "Communication Services": "Media",
    "Consumer Cyclical":      "Consumer",
    "Consumer Defensive":     "Staples",
    "Healthcare":             "Health",
    "Financial Services":     "Finance",
    "Industrials":            "Industrial",
    "Basic Materials":        "Materials",
    "Energy":                 "Energy",
    "Real Estate":            "REIT",
    "Utilities":              "Utilities",
    "ETF":                    "ETF",
    "Index":                  "Index",
    "Crypto":                 "Crypto",
    "Unknown":                "Custom",
}


def get_top_tickers(top_n: int) -> list[str]:
    """Extract top N tickers by row frequency from lake files."""
    counts: dict[str, int] = {}
    for lake_file in LAKE_FILES:
        try:
            df = pl.read_parquet(lake_file)
            col = next((c for c in df.columns if c.lower() in ["ticker", "symbol", "sym"]), None)
            if not col:
                continue
            for sym, n in df.group_by(col).agg(pl.len().alias("n")).iter_rows():
                if sym and isinstance(sym, str):
                    counts[sym] = counts.get(sym, 0) + n
        except Exception as e:
            print(f"[WARN] Could not read {lake_file}: {e}")

    top = sorted(counts.items(), key=lambda x: -x[1])[:top_n]
    result = list(dict.fromkeys([t[0] for t in top] + MUST_INCLUDE))
    return result


def fetch_single(sym: str) -> dict | None:
    """Fetch longName and sector for a single ticker via yfinance."""
    try:
        ticker = yf.Ticker(sym)
        info = ticker.info
        long_name = info.get("longName") or info.get("shortName") or ""
        quote_type = info.get("quoteType", "").upper()  # EQUITY, ETF, INDEX, CRYPTOCURRENCY
        sector_raw = info.get("sector", "")

        # Determine sector label
        if quote_type == "ETF":
            sector_label = "ETF"
        elif quote_type in ("INDEX", "MUTUALFUND"):
            sector_label = "Index"
        elif quote_type == "CRYPTOCURRENCY":
            sector_label = "Crypto"
        elif sector_raw:
            sector_label = sector_raw
        else:
            sector_label = "Unknown"

        if not long_name:
            return None  # yfinance returned nothing useful — skip

        return {
            "sym": sym,
            "name": long_name,
            "sector": SECTOR_SHORT.get(sector_label, sector_label[:10]),
            "emoji": SECTOR_EMOJI.get(sector_label, "⭐"),
        }
    except Exception:
        return None


def main() -> None:
    print(f"[1/3] Reading lake files for top {TOP_N} tickers…")
    tickers = get_top_tickers(TOP_N)
    print(f"      → {len(tickers)} tickers to process")

    print(f"[2/3] Fetching names from yfinance (workers={MAX_WORKERS})…")
    results: list[dict] = []
    failed: list[str] = []

    start = time.time()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_single, sym): sym for sym in tickers}
        done_count = 0
        for future in as_completed(futures):
            sym = futures[future]
            done_count += 1
            result = future.result()
            if result:
                results.append(result)
                print(f"  [{done_count:>3}/{len(tickers)}] ✅ {sym:<8} → {result['name'][:50]}")
            else:
                failed.append(sym)
                print(f"  [{done_count:>3}/{len(tickers)}] ⚠️  {sym:<8} → no data")

    elapsed = time.time() - start
    print(f"\n      Fetched {len(results)} names, {len(failed)} failed — {elapsed:.1f}s")
    if failed:
        print(f"      Failed tickers: {failed[:20]}")

    # Sort by sym alphabetically for clean output
    results.sort(key=lambda x: x["sym"])

    print(f"[3/3] Saving to {OUTPUT_PATH}…")
    OUTPUT_PATH.parent.mkdir(exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Done! {len(results)} tickers saved to {OUTPUT_PATH}")
    print("\nSample output:")
    for r in results[:5]:
        print(f"  {r}")


if __name__ == "__main__":
    main()

