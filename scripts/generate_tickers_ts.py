"""
generate_tickers_ts.py
Reads scripts/ticker_meta.json and writes frontend/src/data/tickers.ts
"""
from __future__ import annotations

import json
import os
from pathlib import Path

INPUT_PATH = Path("scripts/ticker_meta.json")
OUTPUT_PATH = Path("frontend/src/data/tickers.ts")


def main() -> None:
    data = json.load(open(INPUT_PATH, encoding="utf-8"))
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []

    lines += [
        "// Auto-generated — DO NOT EDIT manually.",
        "// Source: FlowRadar lake top-frequency tickers resolved via yfinance.",
        "// Refresh: python scripts/fetch_ticker_names.py && python scripts/generate_tickers_ts.py",
        "",
        "export interface TickerMeta {",
        "  sym: string",
        "  name: string",
        "  sector: string",
        "  emoji: string",
        "}",
        "",
        "export const TICKER_DB: TickerMeta[] = [",
    ]

    for d in data:
        name_esc = d["name"].replace("\\", "\\\\").replace("'", "\\'")
        lines.append(
            f"  {{ sym: '{d['sym']}', name: '{name_esc}', sector: '{d['sector']}', emoji: '{d['emoji']}' }},"
        )

    lines += [
        "]",
        "",
        "/** Returns meta for a ticker sym, or null if not in DB. */",
        "export function findTickerMeta(sym: string): TickerMeta | null {",
        "  return TICKER_DB.find(t => t.sym === sym.toUpperCase()) ?? null",
        "}",
        "",
        "/**",
        " * Search by sym prefix OR company name substring (case-insensitive).",
        " * Sym-prefix matches come first, then name matches.",
        " */",
        "export function searchTickers(query: string, maxResults = 8): TickerMeta[] {",
        "  const q = query.trim().toUpperCase()",
        "  const qLower = query.trim().toLowerCase()",
        "  if (!q) return TICKER_DB.slice(0, maxResults)",
        "  const bySymPrefix = TICKER_DB.filter(t => t.sym.startsWith(q))",
        "  const byName = TICKER_DB.filter(",
        "    t => !t.sym.startsWith(q) && t.name.toLowerCase().includes(qLower),",
        "  )",
        "  return [...bySymPrefix, ...byName].slice(0, maxResults)",
        "}",
        "",
        "/**",
        " * Resolves typed input to a canonical ticker symbol.",
        " * Handles: exact sym, exact company name, unambiguous name prefix.",
        " * Falls back to input.toUpperCase() for unknown tickers.",
        " */",
        "export function resolveToTicker(input: string): string {",
        "  const trimmed = input.trim()",
        "  const asUpper = trimmed.toUpperCase()",
        "  if (!trimmed) return ''",
        "  // Exact sym match",
        "  if (TICKER_DB.some(t => t.sym === asUpper)) return asUpper",
        "  // Exact company name match (case-insensitive)",
        "  const byExactName = TICKER_DB.find(",
        "    t => t.name.toLowerCase() === trimmed.toLowerCase(),",
        "  )",
        "  if (byExactName) return byExactName.sym",
        "  // Unambiguous name-prefix match",
        "  const prefixMatches = TICKER_DB.filter(",
        "    t => t.name.toLowerCase().startsWith(trimmed.toLowerCase()),",
        "  )",
        "  if (prefixMatches.length === 1) return prefixMatches[0].sym",
        "  return asUpper",
        "}",
        "",
    ]

    OUTPUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    size = os.path.getsize(OUTPUT_PATH)
    print(f"Written {OUTPUT_PATH} — {len(data)} tickers, {size:,} bytes")


if __name__ == "__main__":
    main()

