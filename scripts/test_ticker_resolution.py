"""
test_ticker_resolution.py — quick smoke-test for resolveToTicker logic
mirroring the TypeScript implementation in frontend/src/data/tickers.ts
"""
import json

data = json.load(open("scripts/ticker_meta.json"))

def search_tickers(query: str, max_results: int = 8) -> list[dict]:
    q = query.strip().upper()
    q_lower = query.strip().lower()
    if not q:
        return data[:max_results]
    by_sym = [t for t in data if t["sym"].startswith(q)]
    by_name = [t for t in data if not t["sym"].startswith(q) and q_lower in t["name"].lower()]
    return (by_sym + by_name)[:max_results]

def resolve_to_ticker(inp: str) -> str:
    trimmed = inp.strip()
    as_upper = trimmed.upper()
    if not trimmed:
        return ""
    if any(t["sym"] == as_upper for t in data):
        return as_upper
    exact = next((t for t in data if t["name"].lower() == trimmed.lower()), None)
    if exact:
        return exact["sym"]
    prefix = [t for t in data if t["name"].lower().startswith(trimmed.lower())]
    if len(prefix) == 1:
        return prefix[0]["sym"]
    return as_upper

# ── Tests ──────────────────────────────────────────────────────────────────────
tests = [
    # (input, expected_output)
    ("AAPL",               "AAPL"),      # exact sym passthrough
    ("aapl",               "AAPL"),      # lowercase sym
    ("Apple Inc.",         "AAPL"),      # exact full name
    ("apple",              "AAPL"),      # unambiguous prefix
    ("NVDA",               "NVDA"),
    ("nvidia",             "NVDA"),      # prefix resolve
    ("Palantir",           "PLTR"),
    ("Microsoft",          "MSFT"),
    ("Tesla",              "TSLA"),
    ("Goldman",            "GOLDMAN"),  # ambiguous prefix (GS, GCOR, GSST…) → passthrough
    ("GOOGL",              "GOOGL"),     # passthrough
    ("UNKNOWNTICKER",      "UNKNOWNTICKER"),  # unknown — passthrough uppercase
]

print("resolveToTicker smoke tests:")
all_ok = True
for inp, expected in tests:
    result = resolve_to_ticker(inp)
    status = "✅" if result == expected else "❌"
    if result != expected:
        all_ok = False
    print(f"  {status} '{inp}' → '{result}' (expected '{expected}')")

print()
print("searchTickers smoke tests:")
for q in ["apple", "palantir", "NV", "gold", "tesla"]:
    hits = search_tickers(q, 4)
    print(f"  '{q}' → {[h['sym'] + ' (' + h['name'][:20] + ')' for h in hits]}")

print()
print("✅ All passed!" if all_ok else "❌ Some tests FAILED!")
