# Earnings Analysis Quality Upgrade Plan

> **Status:** Approved — ready to implement
> **Created:** 2026-05-16
> **Scope:** `services/earnings_analysis_service.py`, `apps/earnings/models.py`, `apps/earnings/views.py`

---

## Problem Statement

The current AI earnings analysis returns very short responses — typically 3–5 sentences
per section with minimal depth. Root causes:

1. **System prompt forces minimal output** — only 4 sections with hard caps
   (3–5 sentences, max 5 bullets, 1 sentence verdict)
2. **Temperature 0.2** — too low for narrative generation; model is overly mechanical
3. **Key metrics schema is thin** — only 5 fields extracted (missing margins, QoQ,
   guidance numbers, cash flow, buybacks)
4. **No minimum length requirement** — model has no incentive to go deep

The chat is correctly connected to the analysis (`ai_summary` + `key_metrics` +
`raw_text` all injected into every chat turn). Improving the analysis prompt
automatically improves chat quality — no architectural changes needed in the chat layer.

---

## Phase 1 — Prompt, Temperature, Schema

**File:** `services/earnings_analysis_service.py`
**Estimated time:** ~70 min
**Expected impact:** 90% of total quality improvement

### 1.1 Replace `_ANALYSIS_SYSTEM_PROMPT` with 8-section version

Replace the current 4-section prompt with:

```
1. KEY METRICS JSON BLOCK  (fenced with ```json ... ```)
   See updated schema in §1.2.

2. EXECUTIVE SUMMARY
   Minimum 8–10 sentences. Cover: overall quality of the quarter, key result
   driver (positive or negative), management tone (cautious / optimistic /
   defensive), and how results compare to the prior quarter trend.

3. REVENUE & SEGMENT ANALYSIS
   Every reported revenue segment: YoY and QoQ growth, % of total revenue,
   whether the trend is accelerating or decelerating. If the report provides
   no segments, state explicitly why (single-segment reporting, etc.).
   Minimum 5 sentences.

4. PROFITABILITY DEEP DIVE
   Gross margin, operating margin, net margin — for each:
   (a) absolute value, (b) YoY change, (c) specific reason for the change
   (pricing power, fixed/variable cost structure, product mix, SG&A movement).
   Distinguish GAAP from non-GAAP where relevant.
   Minimum 5 sentences.

5. CASH FLOW & BALANCE SHEET
   Free cash flow vs. reported net income — is the profit "real"?
   Net cash / net debt position, debt/EBITDA if available.
   Capital return: buybacks and dividends — how much capital is returned to
   shareholders and at what pace.
   Minimum 4 sentences.

6. GUIDANCE & MANAGEMENT CREDIBILITY
   Full analysis of guidance: specific numbers vs. vague language.
   Compare prior guidance to actual results — does management deliver on
   its own forecasts? Note any signals from Q&A (if transcript available)
   — what topics were avoided or deflected?
   Minimum 4 sentences.

7. RISKS & RED FLAGS
   Minimum 5, maximum 10 bullet points. Each point must be specific, include
   a number or a direct quote from the document where possible. No generics.

8. BULL/BEAR VERDICT
   State exactly one of: bullish / bearish / neutral.
   Then write 4–6 sentences explaining the rationale and what would need
   to change to flip the verdict.

---
Write at minimum 800 words across all narrative sections (2–8 combined).
Depth and specificity over brevity. Every claim must reference a number from
the report. If the report does not contain data for a section, state explicitly
what is missing and why.
```

### 1.2 Expand `key_metrics` JSON schema

Replace the current 5-field schema with:

```json
{
  "revenue": {
    "value": "<number with unit>",
    "yoy_pct": "<number or null>",
    "qoq_pct": "<number or null>",
    "beat_miss": "<beat|miss|inline|unknown>"
  },
  "eps": {
    "value": "<number>",
    "estimate": "<number or null>",
    "beat_miss": "<beat|miss|inline|unknown>",
    "non_gaap": "<number or null>"
  },
  "gross_margin": "<percentage or null>",
  "operating_margin": "<percentage or null>",
  "net_margin": "<percentage or null>",
  "operating_income": "<number with unit or null>",
  "free_cash_flow": "<number with unit or null>",
  "net_cash_debt": "<number with unit or null>",
  "guidance": {
    "direction": "<raised|lowered|maintained|withdrawn|none>",
    "revenue_guide": "<number or null>",
    "eps_guide": "<number or null>",
    "detail": "<2–3 sentence summary>"
  },
  "buybacks_dividends": "<number with unit or null>",
  "employee_headcount_change": "<number or null — YoY>"
}
```

No migration required — `key_metrics` is a `JSONField` and accepts any shape.

### 1.3 Raise analysis temperature

```python
# Before
_ANALYSIS_TEMPERATURE = 0.2

# After
_ANALYSIS_TEMPERATURE = 0.35
```

### 1.4 Update `_CHAT_SYSTEM_TEMPLATE`

Replace the final instruction line:

```python
# Before
"Do not repeat the full analysis unless explicitly asked."

# After
"Reference specific numbers from the report and the analysis above.
 Be detailed — the user expects analyst-level depth, not a summary.
 If the user asks about a specific section, provide full context including
 comparisons, trends, and your assessment."
```

---

## Phase 2 — Extended Thinking (optional toggle)

**File:** `services/earnings_analysis_service.py`
**Estimated time:** ~30 min
**Default:** disabled

Claude Opus 4.6 supports a `thinking` parameter that enables deeper reasoning
before generating the response. Activated via ENV variable — opt-in only.

### 2.1 Add ENV variables

```bash
# .env
EARNINGS_EXTENDED_THINKING=false          # set to true to enable
EARNINGS_THINKING_BUDGET_TOKENS=5000      # thinking token budget (default: 5000)
```

### 2.2 Implementation in `stream_earnings_analysis()`

```python
_EXTENDED_THINKING = os.getenv("EARNINGS_EXTENDED_THINKING", "false").lower() == "true"
_THINKING_BUDGET = int(os.getenv("EARNINGS_THINKING_BUDGET_TOKENS", "5000"))

# In the streaming call:
if _EXTENDED_THINKING:
    extra_params = {
        "thinking": {"type": "enabled", "budget_tokens": _THINKING_BUDGET},
        "temperature": 1,  # Anthropic API requires temperature=1 when thinking is enabled
        "betas": ["interleaved-thinking-2025-05-14"],
    }
else:
    extra_params = {"temperature": _ANALYSIS_TEMPERATURE}
```

### 2.3 Cost estimate per analysis

| Mode | Input tokens | Output tokens | Thinking tokens | Cost/analysis |
|---|---|---|---|---|
| Current (4 sections, temp 0.2) | ~50k | ~600 | 0 | ~$0.80 |
| After Phase 1 (8 sections, temp 0.35) | ~50k | ~2500 | 0 | ~$0.94 |
| + Extended Thinking 5k tokens | ~50k | ~2500 | 5000 | ~$1.31 |
| + Extended Thinking 10k tokens | ~50k | ~2500 | 10000 | ~$1.69 |

Phase 1 alone adds ~$0.14/analysis. Extended Thinking adds ~$0.37–$0.75 on top.

---

## Phase 3 — Token Usage Monitoring

**Files:** `apps/earnings/models.py`, `apps/earnings/views.py`, `services/earnings_analysis_service.py`
**Estimated time:** ~45 min

### 3.1 Add `token_usage` field to `EarningsAnalysis`

```python
# apps/earnings/models.py
token_usage = models.JSONField(default=dict, blank=True)
# Stores: {"input_tokens": N, "output_tokens": N, "thinking_tokens": N}
```

Run migration:
```bash
python manage.py makemigrations earnings
python manage.py migrate
```

### 3.2 Yield token usage as SSE event

In `stream_earnings_analysis()`, after the stream completes:

```python
final = await stream.get_final_message()
usage = {
    "input_tokens": final.usage.input_tokens,
    "output_tokens": final.usage.output_tokens,
}
yield f"event: usage\ndata: {json.dumps(usage)}\n\n"
```

### 3.3 Capture and persist in `EarningsStreamView`

In `event_stream()` inside `EarningsStreamView`, capture the `usage` event
and include `token_usage` in the `EarningsAnalysis.objects.filter(...).update()` call.

---

## Files Changed

| File | Changes |
|---|---|
| `services/earnings_analysis_service.py` | System prompt (8 sections), key_metrics schema, temperature, extended thinking, token usage yield, chat prompt update |
| `apps/earnings/models.py` | Add `token_usage = JSONField` |
| `apps/earnings/views.py` | Capture usage SSE event, persist `token_usage` |

---

## Out of Scope (intentional)

| Item | Reason |
|---|---|
| `earnings_parser_service.py` | Works correctly — `merge_texts()` already labels sources with `=== SOURCE: filename ===` headers |
| Chat architecture (`EarningsChatCreateView`) | Correctly connected — passes `ai_summary` + `key_metrics` + `raw_text` to every turn |
| Analysis lost when user closes tab mid-stream | Requires Celery background task — separate initiative |
| Frontend changes | SSE streaming is unchanged; new sections appear automatically |

---

## Verification Checklist

- [ ] Run analysis on a real earnings report — response has 8 sections and 800+ words
- [ ] DB check: `EarningsAnalysis.ai_summary` contains all sections
- [ ] DB check: `EarningsAnalysis.key_metrics` contains new fields (`operating_margin`, `net_cash_debt`, etc.)
- [ ] Chat test: answers reference specific numbers from the report
- [ ] Set `EARNINGS_EXTENDED_THINKING=true` — verify analysis runs and `token_usage` saved to DB
- [ ] `pytest tests/earnings/` — update mocks if they assert on specific section structure
