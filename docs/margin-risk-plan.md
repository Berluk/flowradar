# FlowRadar — Margin Call Risk Calculator Plan

> **Status:** Approved — awaiting implementation
> **Created:** 2026-05-09
> **Scope v1:** Long Stock positions + Long LEAPS (passive, no MM impact)
> **Out of scope v1:** Short Options, IBKR Flex Query CSV import, stress test history

---

## What We're Building

A dedicated **Margin Risk** tab fully integrated into the FlowRadar app (Django + Vue 3).
The feature allows a trader to:

- Input their IBKR margin account state (ELV, Cash) and their stock positions
- See live portfolio summary: Total Stock Value, Total MM Requirement, current Excess Liquidity
- Run a stress test (price shock simulation) to find the exact price drop at which a margin call
  triggers (Excess Liquidity < 0)
- See a colour-coded scenario table (every -5% step) with SAFE / WARNING / DANGER classification

The backend engine is **stateless** — stress test results are computed on-the-fly and never persisted.
Portfolio positions and account data are persisted in PostgreSQL.

---

## Core Mathematics

### Definitions

| Symbol | Meaning |
|--------|---------|
| `S` | Total stock value = Σ (shares × price) for STOCK positions |
| `L` | Total LEAPS premium value = Σ (contracts × premium) for LEAPS positions |
| `cash` | Cash / free buying power (can be negative = margin debt) |
| `ELV` | Equity with Loan Value = S + L + cash |
| `MM` | Maintenance Margin requirement = Σ (shares × price × mm_rate) for STOCK only |
| `ExLiq` | Excess Liquidity = ELV − MM |

### Price shock scenario (factor k, e.g. k=0.80 means −20%)

```
new_S   = S × k
new_ELV = S×k + L + cash  =  ELV + S×(k − 1)
new_MM  = MM × k           (proportional — MM is % of stock value)
new_ExLiq = (ELV − S) + k × (S − MM)
```

### Analytical critical threshold (no loop needed)

Solve `new_ExLiq = 0` for k:

```
k_critical     = (S − ELV) / (S − MM)
               = −(L + cash) / (S − MM)

shock_pct      = (k_critical − 1) × 100      ← "auto-liquidation at −X%"
```

This gives an exact answer without iteration. The scenario table (every −5%) is generated
separately for display purposes using a list comprehension.

### Risk level classification

| Condition | Risk Level |
|-----------|-----------|
| `ExLiq / MM ≥ 0.5` | **SAFE** (green) |
| `0.0 < ExLiq / MM < 0.5` | **WARNING** (yellow) |
| `ExLiq ≤ 0` | **DANGER** (red) |

---

## IBKR MM Rate Reference

- **25%** — Reg T standard minimum (most stocks, enforced by FINRA/NYSE)
- **30–40%** — IBKR "house requirement" for volatile, concentrated, or low-price stocks

Implementation: `mm_rate` is stored **per position** (default `0.25`), so the user
can override it per ticker to match what IBKR actually shows on their account statement.

---

## Implementation Tasks

Each task below is a self-contained unit of work. After completing each task, the agent
**must stop and ask for confirmation before proceeding** to the next task.

---

### Task 1 — Scaffold Django app `apps/margin/`

**Files to create / modify:**

| Action | File |
|--------|------|
| CREATE | `apps/margin/__init__.py` |
| CREATE | `apps/margin/apps.py` |
| CREATE | `apps/margin/admin.py` |
| MODIFY | `flowradar/settings/base.py` — add `"apps.margin"` to `LOCAL_APPS` |

**Verification:** `python manage.py check` passes with no errors.

---

### Task 2 — Django models

**File:** `apps/margin/models.py`

#### `MarginAccount`

```
user          ForeignKey(settings.AUTH_USER_MODEL, CASCADE, related_name="margin_accounts")
name          CharField(max_length=64, default="My Portfolio")
elv           DecimalField(max_digits=14, decimal_places=2)   # Equity with Loan Value
cash          DecimalField(max_digits=14, decimal_places=2)   # can be negative (margin debt)
created_at    DateTimeField(auto_now_add=True)
updated_at    DateTimeField(auto_now=True)

Meta: db_table="margin_accounts", ordering=["-updated_at"]
```

#### `MarginPosition`

```
account        ForeignKey(MarginAccount, CASCADE, related_name="positions")
ticker         CharField(max_length=16)
position_type  CharField(max_length=8, choices=[("STOCK","Stock"),("LEAPS","LEAPS")])
quantity       DecimalField(max_digits=14, decimal_places=4)   # shares or contracts
current_price  DecimalField(max_digits=14, decimal_places=4)   # current market price
mm_rate        DecimalField(max_digits=5, decimal_places=4, default=Decimal("0.25"))
               # ignored for LEAPS — stored for STOCK; editable per-ticker
notes          TextField(blank=True)

Meta: db_table="margin_positions", ordering=["ticker"]
```

**No stress test results are persisted — computed on-the-fly only.**

**After creating models:** run `python manage.py makemigrations margin && python manage.py migrate`

**Verification:** `python manage.py migrate --run-syncdb` and `python manage.py check` pass.

---

### Task 3 — Service layer `services/margin_service.py`

Pure Python, zero Django ORM. All inputs are plain Python types (no model instances).

#### Data structures (TypedDicts)

```python
class ScenarioRow(TypedDict):
    shock_pct: float       # e.g. -15.0
    new_elv: float
    new_mm: float
    new_exliq: float
    exliq_change: float    # delta vs current ExLiq

class CriticalPosition(TypedDict):
    ticker: str
    quantity: float
    current_price: float
    critical_price: float  # price at which this position alone triggers margin call
    shock_pct: float       # % drop from current_price to critical_price

class PortfolioSummary(TypedDict):
    total_stock_value: float
    total_leaps_value: float
    total_mm: float
    current_exliq: float
    risk_level: str        # "SAFE" | "WARNING" | "DANGER"

class StressTestResult(TypedDict):
    summary: PortfolioSummary
    critical_shock_pct: float | None   # None if no STOCK positions
    critical_price_per_position: list[CriticalPosition]
    scenarios: list[ScenarioRow]
    risk_level: str
```

#### Public functions

```python
def compute_portfolio_summary(
    positions: list[dict],   # list of MarginPosition dicts (ticker, position_type, quantity, current_price, mm_rate)
    elv: Decimal,
    cash: Decimal,
) -> PortfolioSummary: ...

def compute_stress_test(
    positions: list[dict],
    elv: Decimal,
    cash: Decimal,
    scenario_steps: list[float],  # e.g. [-5.0, -10.0, -15.0, ..., -50.0]
) -> StressTestResult: ...
```

#### Private helpers

```python
def _classify_risk_level(exliq: float, mm: float) -> str: ...
def _critical_shock_pct(S: float, elv: float, mm: float) -> float | None: ...
```

**Verification:** Write 3 inline assertions at the bottom under `if __name__ == "__main__"`:
1. Portfolio with 1 STOCK position, verify `critical_shock_pct` matches the analytical formula
2. LEAPS-only portfolio returns `critical_shock_pct = None`
3. `_classify_risk_level` returns correct levels at boundaries

---

### Task 4 — Serializers `apps/margin/serializers.py`

Pattern: follow `apps/watchlist/serializers.py`

```python
class MarginPositionSerializer(ModelSerializer):
    # fields: id, ticker, position_type, quantity, current_price, mm_rate, notes

class MarginAccountSerializer(ModelSerializer):
    positions = MarginPositionSerializer(many=True, read_only=True)
    # fields: id, name, elv, cash, positions, created_at, updated_at

class StressTestInputSerializer(Serializer):
    scenario_steps = ListField(
        child=FloatField(min_value=-99.0, max_value=-1.0),
        min_length=1,
        max_length=30,
    )
    # default scenario_steps: [-5,-10,-15,-20,-25,-30,-35,-40,-45,-50]

class ScenarioRowSerializer(Serializer):
    shock_pct = FloatField()
    new_elv = FloatField()
    new_mm = FloatField()
    new_exliq = FloatField()
    exliq_change = FloatField()

class StressTestResultSerializer(Serializer):
    summary = DictField()
    critical_shock_pct = FloatField(allow_null=True)
    critical_price_per_position = ListField(child=DictField())
    scenarios = ScenarioRowSerializer(many=True)
    risk_level = CharField()
```

---

### Task 5 — Views `apps/margin/views.py`

Pattern: `APIView + permission_classes = [IsAuthenticated]` (same as `apps/watchlist/views.py`)

#### `MarginAccountView`  —  `GET /api/margin/account/`  +  `PATCH /api/margin/account/`

- **GET:** `get_or_create` account for `request.user` (name="My Portfolio", elv=0, cash=0 defaults)
- **PATCH:** update `name`, `elv`, `cash` — partial update, validate with `MarginAccountSerializer`

#### `MarginPositionView`  —  `GET /api/margin/positions/`  +  `POST /api/margin/positions/`

- **GET:** return all positions for the user's account, ordered by ticker
- **POST:** create new position, validate with `MarginPositionSerializer`

#### `MarginPositionDetailView`  —  `PATCH /api/margin/positions/<int:pk>/`  +  `DELETE /api/margin/positions/<int:pk>/`

- **PATCH:** partial update (price, quantity, mm_rate, notes)
- **DELETE:** delete position — verify it belongs to `request.user`'s account before deleting

#### `StressTestView`  —  `POST /api/margin/stress-test/`

1. Validate input with `StressTestInputSerializer`
2. Fetch account + positions from DB for `request.user`
3. If no positions → return `{"detail": "No positions found"}` with HTTP 400
4. Call `compute_stress_test(positions_dicts, account.elv, account.cash, scenario_steps)`
5. Serialize result with `StressTestResultSerializer` and return HTTP 200

**This view writes nothing to the database.**

---

### Task 6 — URLs `apps/margin/urls.py` + root registration

**`apps/margin/urls.py`:**

```python
urlpatterns = [
    path("margin/account/",             MarginAccountView.as_view(),        name="margin-account"),
    path("margin/positions/",           MarginPositionView.as_view(),        name="margin-positions"),
    path("margin/positions/<int:pk>/",  MarginPositionDetailView.as_view(),  name="margin-position-detail"),
    path("margin/stress-test/",         StressTestView.as_view(),            name="margin-stress-test"),
]
```

**`flowradar/urls.py`:** add `path("api/", include("apps.margin.urls"))` alongside existing apps.

**Verification:** `python manage.py show_urls | grep margin` shows all 4 endpoints.

---

### Task 7 — Pinia store `frontend/src/stores/marginStore.ts`

Pattern: composition API, same as `dataReadinessStore.ts`.

#### TypeScript interfaces

```typescript
interface MarginPosition {
  id: number
  ticker: string
  position_type: 'STOCK' | 'LEAPS'
  quantity: string          // DecimalField comes as string from DRF
  current_price: string
  mm_rate: string
  notes: string
}

interface MarginAccount {
  id: number
  name: string
  elv: string
  cash: string
  positions: MarginPosition[]
  updated_at: string
}

interface ScenarioRow {
  shock_pct: number
  new_elv: number
  new_mm: number
  new_exliq: number
  exliq_change: number
}

interface CriticalPosition {
  ticker: string
  quantity: number
  current_price: number
  critical_price: number
  shock_pct: number
}

interface PortfolioSummary {
  total_stock_value: number
  total_leaps_value: number
  total_mm: number
  current_exliq: number
  risk_level: 'SAFE' | 'WARNING' | 'DANGER'
}

interface StressTestResult {
  summary: PortfolioSummary
  critical_shock_pct: number | null
  critical_price_per_position: CriticalPosition[]
  scenarios: ScenarioRow[]
  risk_level: 'SAFE' | 'WARNING' | 'DANGER'
}
```

#### State + Actions

```
account:      MarginAccount | null
positions:    MarginPosition[]
stressResult: StressTestResult | null
loading:      { account: boolean, positions: boolean, stressTest: boolean }
error:        string | null

fetchAccount()                              → GET  /api/margin/account/
updateAccount(data: Partial<MarginAccount>) → PATCH /api/margin/account/
fetchPositions()                            → GET  /api/margin/positions/
addPosition(data)                           → POST /api/margin/positions/
updatePosition(id, data)                    → PATCH /api/margin/positions/<id>/
removePosition(id)                          → DELETE /api/margin/positions/<id>/
runStressTest(scenarioSteps: number[])      → POST /api/margin/stress-test/
```

All fetch calls use the JWT `Authorization: Bearer <token>` header — same pattern as
`assistantStore.ts` (use `useAuthStore().token`).

---

### Task 8 — Components `frontend/src/components/margin/`

Four components. All use Tailwind classes consistent with the rest of the app
(`panel`, `btn-primary`, `btn-secondary`, etc.).

#### `AccountPanel.vue`

Inputs: Name (text), ELV (number), Cash (number)
Displays below inputs (read-only, computed from store):
- Total Stock Value, Total LEAPS Value, Total MM Requirement
- Excess Liquidity with colour badge matching risk level

Risk level badge colours:
- SAFE → `text-emerald-400 bg-emerald-400/10 border-emerald-400/20`
- WARNING → `text-amber-400 bg-amber-400/10 border-amber-400/20`
- DANGER → `text-red-400 bg-red-400/10 border-red-400/20`

Save button: calls `store.updateAccount(...)` on click.

#### `PositionForm.vue`

Inline form (not a modal) for adding a new position:
- Ticker input (auto-uppercase on input event)
- Type toggle: STOCK | LEAPS (two buttons, styled like tab pills)
- Quantity (number input, step=1)
- Current Price (number input, step=0.01)
- MM Rate (number input, step=0.01, default 0.25) — visible only when type=STOCK
- Notes (optional text input)
- Add button: calls `store.addPosition(...)`, clears form on success

Validation: ticker non-empty, quantity > 0, price > 0. Show inline error if validation fails.

#### `PositionList.vue`

Table columns: Ticker | Type | Qty | Price | Value | MM Req | Actions

- Value = quantity × current_price
- MM Req = Value × mm_rate (shown only for STOCK, "—" for LEAPS)
- Actions: Edit (pencil icon, opens inline edit row) + Delete (trash icon, confirms before calling `store.removePosition`)
- Footer row: **Total** | — | — | — | Σ Value | Σ MM | —

#### `StressTestControls.vue`

- Slider: max shock % from −5% to −70% (step 1). Label shows selected value.
- Auto-generates `scenarioSteps` as array from −5% down to selected max in −5% steps.
- "Run Stress Test" button: `disabled` while `store.loading.stressTest`
- Calls `store.runStressTest(scenarioSteps)` on click.

#### `StressTestResults.vue`

Shown only when `store.stressResult !== null`.

**Critical Threshold card** (top):
```
Auto-liquidation triggered at:  −X.X% price drop
```
If `critical_shock_pct === null`: "No stock positions — no margin call risk."

**Scenario table:**
Columns: Shock % | New ELV | New MM | Excess Liquidity | Δ ExLiq

Row colouring:
- `new_exliq > mm * 0.5` → normal
- `0 < new_exliq ≤ mm * 0.5` → `bg-amber-400/5 text-amber-300`
- `new_exliq ≤ 0` → `bg-red-400/10 text-red-400 font-semibold` + border-left red

The first row where `new_exliq ≤ 0` gets a "MARGIN CALL" pill in the Shock% column.

---

### Task 9 — View `frontend/src/views/MarginView.vue`

Layout:
```
<div class="space-y-6">
  <!-- Header: ShieldAlert icon + title + subtitle -->

  <!-- Two-column grid on large screens -->
  <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">

    <!-- Left column -->
    <div class="space-y-4">
      <AccountPanel />
      <PositionForm />
      <PositionList />
    </div>

    <!-- Right column -->
    <div class="space-y-4">
      <StressTestControls />
      <StressTestResults />
    </div>

  </div>
</div>
```

`onMounted`: call `store.fetchAccount()` then `store.fetchPositions()`.

---

### Task 10 — Router + Nav tab

**`frontend/src/router/index.ts`:** add route:
```typescript
{ path: '/margin', component: MarginView, meta: { requiresAuth: true } }
```

**`frontend/src/App.vue`:** add tab to the `tabs` array:
```typescript
{ name: 'margin', labelKey: 'nav.margin', path: '/margin', icon: ShieldAlert, accent: 'text-red-400' }
```
Import `ShieldAlert` from `lucide-vue-next`.

---

### Task 11 — i18n keys `en.ts` + `pl.ts`

Add the following keys to both files:

```
nav.margin                       "Margin Risk"           /  "Ryzyko Margin"

margin.title                     "Margin Risk Calculator"  /  "Kalkulator Ryzyka Margin"
margin.subtitle                  "Simulate margin call threshold under price shock scenarios"
                                 /  "Symuluj próg margin call przy scenariuszach szokowych"

margin.account.name              "Portfolio Name"        /  "Nazwa portfela"
margin.account.elv               "Equity with Loan Value (ELV)"  /  "Wartość kapitału (ELV)"
margin.account.cash              "Cash / Free Funds"     /  "Gotówka / Wolne środki"
margin.account.save              "Save Account"          /  "Zapisz konto"
margin.account.saved             "Saved"                 /  "Zapisano"

margin.position.add              "Add Position"          /  "Dodaj pozycję"
margin.position.ticker           "Ticker"                /  "Ticker"
margin.position.type             "Type"                  /  "Typ"
margin.position.stock            "Stock"                 /  "Akcje"
margin.position.leaps            "LEAPS"                 /  "LEAPS"
margin.position.quantity         "Quantity"              /  "Ilość"
margin.position.price            "Current Price"         /  "Aktualna cena"
margin.position.mmRate           "MM Rate"               /  "Stawka MM"
margin.position.notes            "Notes"                 /  "Notatki"
margin.position.remove           "Remove"                /  "Usuń"
margin.position.confirmRemove    "Remove this position?" /  "Usunąć tę pozycję?"
margin.position.empty            "No positions added yet."  /  "Brak pozycji."

margin.summary.totalStockValue   "Total Stock Value"     /  "Wartość akcji"
margin.summary.totalLeaps        "Total LEAPS Value"     /  "Wartość LEAPS"
margin.summary.totalMM           "Total MM Requirement"  /  "Wymóg Maintenance Margin"
margin.summary.currentExLiq      "Excess Liquidity"      /  "Excess Liquidity"

margin.stressTest.title          "Stress Test"           /  "Test warunków skrajnych"
margin.stressTest.priceShock     "Max Price Shock"       /  "Maksymalny szok cenowy"
margin.stressTest.run            "Run Stress Test"       /  "Uruchom test"
margin.stressTest.running        "Running…"              /  "Obliczanie…"

margin.results.noPositions       "Add stock positions to run a stress test."
                                 /  "Dodaj pozycje akcji, aby uruchomić test."
margin.results.noData            "Run a stress test to see results."
                                 /  "Uruchom test, aby zobaczyć wyniki."
margin.results.criticalAt        "Auto-liquidation at"   /  "Auto-likwidacja przy"
margin.results.noCritical        "No stock positions — no margin call risk."
                                 /  "Brak akcji — brak ryzyka margin call."

margin.riskLevel.safe            "SAFE"                  /  "BEZPIECZNY"
margin.riskLevel.warning         "WARNING"               /  "OSTRZEŻENIE"
margin.riskLevel.danger          "DANGER"                /  "NIEBEZPIECZEŃSTWO"
```

---

## File Map (all new or modified files)

| Action | File |
|--------|------|
| CREATE | `apps/margin/__init__.py` |
| CREATE | `apps/margin/apps.py` |
| CREATE | `apps/margin/admin.py` |
| CREATE | `apps/margin/models.py` |
| CREATE | `apps/margin/serializers.py` |
| CREATE | `apps/margin/views.py` |
| CREATE | `apps/margin/urls.py` |
| CREATE | `apps/margin/migrations/0001_initial.py` (auto-generated) |
| CREATE | `services/margin_service.py` |
| CREATE | `frontend/src/stores/marginStore.ts` |
| CREATE | `frontend/src/views/MarginView.vue` |
| CREATE | `frontend/src/components/margin/AccountPanel.vue` |
| CREATE | `frontend/src/components/margin/PositionForm.vue` |
| CREATE | `frontend/src/components/margin/PositionList.vue` |
| CREATE | `frontend/src/components/margin/StressTestControls.vue` |
| CREATE | `frontend/src/components/margin/StressTestResults.vue` |
| MODIFY | `flowradar/settings/base.py` — add `"apps.margin"` to `LOCAL_APPS` |
| MODIFY | `flowradar/urls.py` — include `apps.margin.urls` |
| MODIFY | `frontend/src/router/index.ts` — add `/margin` route |
| MODIFY | `frontend/src/App.vue` — add `ShieldAlert` tab |
| MODIFY | `frontend/src/i18n/en.ts` — add `margin.*` keys |
| MODIFY | `frontend/src/i18n/pl.ts` — add `margin.*` keys |

---

## Scope Out (v2)

- IBKR Flex Query CSV import (parse ELV/IM/MM from static IBKR report)
- Short Options: delta/vega heuristic MM impact (non-linear risk)
- Stress test history persistence
- Export to PDF / CSV
- Per-position critical price chart (matplotlib or Chart.js)
