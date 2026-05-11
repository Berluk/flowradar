"""margin_service.py — Stateless margin call risk calculator.

All inputs are plain Python types (no Django ORM objects).
No results are persisted — computed on-the-fly by the caller.

Mathematics reference (from docs/margin-risk-plan.md):
    S       = total stock value = Σ (shares × price) for STOCK positions
    L       = total LEAPS premium value = Σ (contracts × premium) for LEAPS
    cash    = cash / buying power (can be negative = margin debt)
    ELV     = Equity with Loan Value = S + L + cash
    MM      = Maintenance Margin = Σ (shares × price × mm_rate) for STOCK only
    ExLiq   = Excess Liquidity = ELV − MM

    Under price shock factor k (e.g. k=0.80 means −20%):
        new_ExLiq = (ELV − S) + k × (S − MM)

    Analytical margin call threshold (solve new_ExLiq = 0 for k):
        k_critical = (S − ELV) / (S − MM)  →  shock_pct = (k_critical − 1) × 100
"""

from decimal import Decimal
from typing import TypedDict

# ── TypedDicts ────────────────────────────────────────────────────────────────


class ScenarioRow(TypedDict):
    shock_pct: float
    new_elv: float
    new_mm: float
    new_exliq: float
    exliq_change: float


class CriticalPosition(TypedDict):
    ticker: str
    quantity: float
    current_price: float
    critical_price: float
    shock_pct: float


class PortfolioSummary(TypedDict):
    total_stock_value: float
    total_leaps_value: float
    total_mm: float
    current_exliq: float
    risk_level: str


class StressTestResult(TypedDict):
    summary: PortfolioSummary
    critical_shock_pct: float | None
    critical_price_per_position: list[CriticalPosition]
    scenarios: list[ScenarioRow]
    risk_level: str


# ── Private helpers ───────────────────────────────────────────────────────────


def _classify_risk_level(exliq: float, mm: float) -> str:
    """Return risk level string based on Excess Liquidity vs Maintenance Margin.

    Args:
        exliq: Current Excess Liquidity (ELV − MM).
        mm: Total Maintenance Margin requirement.

    Returns:
        "SAFE", "WARNING", or "DANGER".
    """
    if exliq <= 0:
        return "DANGER"
    if mm > 0 and (exliq / mm) < 0.5:
        return "WARNING"
    return "SAFE"


def _critical_shock_pct(S: float, elv: float, mm: float) -> float | None:
    """Compute the analytical price drop % at which Excess Liquidity reaches zero.

    Args:
        S: Total stock value.
        elv: Equity with Loan Value.
        mm: Total Maintenance Margin requirement.

    Returns:
        Shock percentage (negative float, e.g. -32.5) or None when S == MM
        (denominator zero — impossible threshold) or when there are no STOCK positions.
    """
    denominator = S - mm
    if S == 0 or denominator == 0:
        return None
    k_critical = (S - elv) / denominator
    return (k_critical - 1.0) * 100.0


# ── Public API ────────────────────────────────────────────────────────────────


def compute_portfolio_summary(
    positions: list[dict],
    elv: Decimal,
    cash: Decimal,
) -> PortfolioSummary:
    """Compute the current portfolio summary from account state and positions.

    Args:
        positions: List of position dicts with keys: ticker, position_type,
            quantity (Decimal), current_price (Decimal), mm_rate (Decimal).
        elv: Equity with Loan Value from the margin account.
        cash: Cash / free buying power (can be negative).

    Returns:
        PortfolioSummary with totals and risk level.
    """
    total_stock_value = 0.0
    total_leaps_value = 0.0
    total_mm = 0.0

    for pos in positions:
        qty = float(pos["quantity"])
        price = float(pos["current_price"])
        fx = float(pos.get("fx_rate", 1.0))  # converts local currency → USD
        value = qty * price * fx

        if pos["position_type"] == "STOCK":
            total_stock_value += value
            total_mm += value * float(pos["mm_rate"])
        else:
            total_leaps_value += value

    elv_f = float(elv)
    current_exliq = elv_f - total_mm
    risk_level = _classify_risk_level(current_exliq, total_mm)

    return PortfolioSummary(
        total_stock_value=total_stock_value,
        total_leaps_value=total_leaps_value,
        total_mm=total_mm,
        current_exliq=current_exliq,
        risk_level=risk_level,
    )


def compute_stress_test(
    positions: list[dict],
    elv: Decimal,
    cash: Decimal,
    scenario_steps: list[float],
) -> StressTestResult:
    """Run a price shock stress test and return the full result.

    Args:
        positions: List of position dicts (same format as compute_portfolio_summary).
        elv: Equity with Loan Value from the margin account.
        cash: Cash / free buying power (can be negative).
        scenario_steps: List of shock percentages to simulate, e.g. [-5.0, -10.0, ...].
            Values must be negative (price drops).

    Returns:
        StressTestResult with portfolio summary, analytical critical threshold,
        per-position critical prices, and the full scenario table.
    """
    summary = compute_portfolio_summary(positions, elv, cash)

    S = summary["total_stock_value"]
    elv_f = float(elv)
    mm = summary["total_mm"]
    current_exliq = summary["current_exliq"]

    # Analytical critical threshold for the whole portfolio
    critical_shock_pct = _critical_shock_pct(S, elv_f, mm)

    # Per-position critical prices (STOCK only)
    # Each position can trigger a margin call by itself if enough of the portfolio
    # drops. We compute the price at which this individual position's contribution
    # causes overall ExLiq = 0, holding other positions constant.
    critical_price_per_position: list[CriticalPosition] = []
    for pos in positions:
        if pos["position_type"] != "STOCK":
            continue
        qty = float(pos["quantity"])
        price = float(pos["current_price"])  # in local currency
        mm_rate = float(pos["mm_rate"])
        fx = float(pos.get("fx_rate", 1.0))  # local → USD
        pos_value = qty * price * fx  # USD
        pos_mm = pos_value * mm_rate

        # Per-position critical price (in local currency of the position).
        # Solve new_ExLiq = 0 when only this position's local price changes to p_new:
        #   new_ELV = (elv_f - pos_value) + qty * p_new * fx
        #   new_MM  = other_MM + qty * p_new * fx * mm_rate
        #   new_ExLiq = new_ELV - new_MM = 0
        #   => p_new_local = (elv_f - other_MM) / (qty * fx * (1 - mm_rate))
        other_MM = mm - pos_mm
        denom = qty * fx * (1.0 - mm_rate)
        if denom == 0:
            continue
        critical_price_local = (elv_f - other_MM) / denom
        if critical_price_local <= 0 or critical_price_local >= price:
            # No realistic risk from this position alone (already dangerous or impossible)
            continue
        pos_shock_pct = (critical_price_local / price - 1.0) * 100.0
        critical_price_per_position.append(
            CriticalPosition(
                ticker=pos["ticker"],
                quantity=qty,
                current_price=price,
                critical_price=round(critical_price_local, 4),
                shock_pct=round(pos_shock_pct, 2),
            )
        )

    critical_price_per_position.sort(key=lambda x: x["shock_pct"], reverse=True)

    # Scenario table
    scenarios: list[ScenarioRow] = []
    for shock_pct in scenario_steps:
        k = 1.0 + shock_pct / 100.0
        new_elv = elv_f + S * (k - 1.0)
        new_mm = mm * k
        new_exliq = (elv_f - S) + k * (S - mm)
        scenarios.append(
            ScenarioRow(
                shock_pct=shock_pct,
                new_elv=round(new_elv, 2),
                new_mm=round(new_mm, 2),
                new_exliq=round(new_exliq, 2),
                exliq_change=round(new_exliq - current_exliq, 2),
            )
        )

    return StressTestResult(
        summary=summary,
        critical_shock_pct=round(critical_shock_pct, 2) if critical_shock_pct is not None else None,
        critical_price_per_position=critical_price_per_position,
        scenarios=scenarios,
        risk_level=summary["risk_level"],
    )


# ── Inline verification ───────────────────────────────────────────────────────

if __name__ == "__main__":
    from decimal import Decimal as D

    # Assertion 1: Single STOCK position — verify critical_shock_pct matches formula
    positions_stock = [
        {
            "ticker": "AAPL",
            "position_type": "STOCK",
            "quantity": D("100"),
            "current_price": D("200.00"),
            "mm_rate": D("0.25"),
        }
    ]
    # S=20000, MM=5000, ELV=15000, cash=-5000
    # k_critical = (20000-15000)/(20000-5000) = 5000/15000 = 0.3333
    # shock = (0.3333-1)*100 = -66.67%
    elv = D("15000")
    cash = D("-5000")
    result = compute_stress_test(positions_stock, elv, cash, [-5.0, -10.0])
    expected_k = (20000 - 15000) / (20000 - 5000)
    expected_shock = round((expected_k - 1.0) * 100.0, 2)
    assert result["critical_shock_pct"] == expected_shock, (
        f"Expected {expected_shock}, got {result['critical_shock_pct']}"
    )
    print(f"[OK] Assertion 1 — critical_shock_pct = {result['critical_shock_pct']}%")

    # Assertion 2: LEAPS-only portfolio returns critical_shock_pct = None
    positions_leaps = [
        {
            "ticker": "SPY",
            "position_type": "LEAPS",
            "quantity": D("10"),
            "current_price": D("50.00"),
            "mm_rate": D("0.25"),
        }
    ]
    result_leaps = compute_stress_test(positions_leaps, D("10000"), D("1000"), [-10.0])
    assert result_leaps["critical_shock_pct"] is None, "Expected None for LEAPS-only portfolio"
    print("[OK] Assertion 2 — LEAPS-only → critical_shock_pct is None")

    # Assertion 3: _classify_risk_level boundaries
    assert _classify_risk_level(0.0, 10000.0) == "DANGER"
    assert _classify_risk_level(-1.0, 10000.0) == "DANGER"
    assert _classify_risk_level(4999.0, 10000.0) == "WARNING"
    assert _classify_risk_level(5000.0, 10000.0) == "SAFE"
    assert _classify_risk_level(10000.0, 10000.0) == "SAFE"
    print("[OK] Assertion 3 — _classify_risk_level boundaries correct")

    print("\nAll assertions passed.")
