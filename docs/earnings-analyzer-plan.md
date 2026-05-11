# FlowRadar — Earnings Analyzer Plan

> **Status:** Planned — not yet started
> **Created:** 2026-04-24

---

## What We're Building

A feature that allows users to upload company financial reports (earnings releases,
10-Q/10-K filings, investor presentations) in various formats, extract structured
key metrics from them, and run an AI-powered analysis using Gemini.

**User flow:**
1. User opens the **Earnings** tab in the app
2. Uploads a file (PDF, XLSX, CSV, DOCX, TXT)
3. Provides ticker, company name, period (e.g. `Q1-2026`), report type
4. Backend extracts raw text / tables from the file
5. Gemini analyses the extracted content and returns structured metrics + a narrative summary
6. Results are streamed back to the UI in real time (SSE — same pattern as existing endpoints)

---

## Stack Additions

| Layer | Addition |
|---|---|
| Backend | `pdfplumber` (PDF extraction), `python-docx` (DOCX parsing) |
| Backend | `openpyxl` — verify if already present (pulled by yfinance) |
| AI | `services/gemini_earnings_service.py` — new isolated Gemini service |
| Storage | Local directory `earnings_reports/<user_id>/` — same pattern as `dark_pool_feed/` |
| Frontend | New Pinia store, new components, new view, new nav tab |

---

## Tasks

---

### Task 1 — Django app scaffold

**File:** create `apps/earnings/` directory with standard Django app structure.

Files to create:
- `apps/earnings/__init__.py`
- `apps/earnings/apps.py` — `EarningsConfig`, `name = "apps.earnings"`
- `apps/earnings/admin.py` — register both models
- `apps/earnings/migrations/__init__.py`

Register the app in `flowradar/settings/base.py` under `INSTALLED_APPS`.

---

### Task 2 — Django models

**File:** `apps/earnings/models.py`

**Model 1: `EarningsReport`**

```
user              ForeignKey → settings.AUTH_USER_MODEL (CASCADE)
ticker            CharField(max_length=10, db_index=True)
company_name      CharField(max_length=255)
period            CharField(max_length=20)   # e.g. "Q1-2026", "FY-2025"
report_type       CharField choices: quarterly / annual / other
file_name         CharField(max_length=255)  # original filename
file_path         CharField(max_length=512)  # absolute local path
file_format       CharField choices: pdf / xlsx / csv / docx / txt
file_size_kb      IntegerField
uploaded_at       DateTimeField(auto_now_add=True)
status            CharField choices: pending / processing / done / error
                  default: pending
```

Meta: `db_table = "earnings_reports"`, `ordering = ["-uploaded_at"]`

**Model 2: `EarningsAnalysis`**

```
report            OneToOneField → EarningsReport (CASCADE), related_name="analysis"
raw_text          TextField           # full extracted text (may be large)
ai_summary        TextField(blank=True, default="")
key_metrics       JSONField(default=dict)
                  # structured: {"revenue": ..., "eps": ..., "guidance": ..., "beat_miss": ...}
sentiment         CharField choices: bullish / bearish / neutral / unknown
                  default: unknown
created_at        DateTimeField(auto_now_add=True)
updated_at        DateTimeField(auto_now=True)
```

Meta: `db_table = "earnings_analyses"`

After creating models run:
```
python manage.py makemigrations earnings
python manage.py migrate
```

---

### Task 3 — File parser service

**File:** `services/earnings_parser_service.py`

Dispatcher function that routes to the correct parser based on file extension.

**Public API:**

```python
def extract_text(file_path: str, file_format: str) -> str:
    """
    Extract raw text content from a financial report file.

    Args:
        file_path (str): Absolute path to the uploaded file.
        file_format (str): One of: pdf, xlsx, csv, docx, txt.

    Returns:
        str: Extracted plain text (tables are linearised with whitespace).

    Raises:
        ValueError: If file_format is unsupported.
        RuntimeError: If extraction fails (corrupted file, password-protected PDF, etc.).
    """
```

**Per-format implementation:**

- **PDF** → `pdfplumber`: iterate pages, extract text + tables (convert tables to TSV rows), join with `\n\n`
- **XLSX** → `openpyxl`: iterate all sheets, iterate rows, join cells with `\t`, sheets separated by `\n\n---\n\n`
- **CSV** → stdlib `csv.reader`: read all rows, join with `\n`
- **DOCX** → `python-docx`: extract paragraphs + table cells
- **TXT** → `open(file_path).read()`

Max text length returned: 120 000 characters (Gemini context limit safety margin).
If extracted text exceeds limit, truncate and append `\n[TRUNCATED — {n} chars omitted]`.

---

### Task 4 — Gemini earnings service

**File:** `services/gemini_earnings_service.py`

Pattern: same as `services/gemini_service.py` — isolated, no cross-imports with other services.

**Public API:**

```python
def stream_earnings_analysis(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
) -> Generator[str, None, None]:
    """
    Stream Gemini analysis of an earnings report.

    Args:
        raw_text (str): Extracted text from the report file.
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.

    Yields:
        str: SSE-formatted text chunks from Gemini.
    """
```

**Prompt structure:**

```
You are a senior equity research analyst. Analyse the following financial report.

Company: {company_name} ({ticker})
Period: {period}
Report type: {report_type}

--- REPORT TEXT ---
{raw_text}
-------------------

Extract and return:

1. KEY METRICS (structured JSON block):
{
  "revenue": {"value": ..., "yoy_pct": ..., "beat_miss": "beat|miss|inline|unknown"},
  "eps": {"value": ..., "estimate": ..., "beat_miss": "beat|miss|inline|unknown"},
  "gross_margin": ...,
  "guidance": {"direction": "raised|lowered|maintained|withdrawn|none", "detail": "..."},
  "free_cash_flow": ...
}

2. EXECUTIVE SUMMARY (3-5 sentences): overall quality of the quarter, management tone.

3. RISKS & RED FLAGS: list up to 5 bullet points.

4. BULL / BEAR VERDICT: one of bullish / bearish / neutral with one-line rationale.
```

**Model:** `gemini-2.0-flash` (earnings reports are factual extraction — Flash is sufficient and ~10x cheaper than Pro).
Temperature: `0.2` (low — structured extraction task, determinism preferred).

**Key metrics extraction:**
After the full stream is collected, parse the JSON block from the response and save
to `EarningsAnalysis.key_metrics`. Set `sentiment` from the BULL/BEAR VERDICT field.

---

### Task 5 — DRF serializers

**File:** `apps/earnings/serializers.py`

```
EarningsReportSerializer      — all fields read, file upload via request.FILES
EarningsReportCreateSerializer — write: ticker, company_name, period, report_type + file
EarningsAnalysisSerializer    — all fields read-only
```

File validation in `EarningsReportCreateSerializer.validate_file()`:
- Allowed MIME types: `application/pdf`, `application/vnd.openxmlformats-officedocument.*`,
  `text/csv`, `text/plain`, `application/vnd.ms-excel`
- Allowed extensions: `.pdf`, `.xlsx`, `.xls`, `.csv`, `.docx`, `.txt`
- Max size: 50 MB (raise `ValidationError` if exceeded)
- If MIME type and extension disagree → reject with clear error message

---

### Task 6 — DRF views and URLs

**File:** `apps/earnings/views.py`

All views require `IsAuthenticated` permission. Filter all querysets by `request.user`.

| View class | URL | Methods | Description |
|---|---|---|---|
| `EarningsReportListCreateView` | `/api/earnings/reports/` | GET, POST | List user's reports; upload new file |
| `EarningsReportDetailView` | `/api/earnings/reports/<int:pk>/` | GET, DELETE | Retrieve or delete a report (also deletes file from disk) |
| `EarningsAnalyzeView` | `/api/earnings/reports/<int:pk>/analyze/` | POST | Trigger extraction + Gemini analysis; saves `EarningsAnalysis` to DB; returns `{"status": "started"}` |
| `EarningsStreamView` | `/api/earnings/reports/<int:pk>/stream/` | GET | SSE stream — streams Gemini response; uses `StreamingHttpResponse` |
| `EarningsAnalysisDetailView` | `/api/earnings/reports/<int:pk>/analysis/` | GET | Return saved `EarningsAnalysis` (returns 404 if analysis not run yet) |

**File upload (POST `/api/earnings/reports/`):**
1. Validate file via serializer
2. Save file to `earnings_reports/<user_id>/<uuid4>_<safe_filename>`
3. Create `EarningsReport` record with `status="pending"`
4. Return 201 with the new report

**File delete (DELETE `/api/earnings/reports/<pk>/`):**
1. Get the report (must belong to request.user)
2. Delete physical file from disk (`os.path.exists` guard)
3. Delete DB record (cascades to `EarningsAnalysis`)
4. Return 204

**SSE stream (`EarningsStreamView`):**
Same pattern as `apps/analysis/views.py` — `StreamingHttpResponse` with `content_type="text/event-stream"`.
After stream completes, parse key_metrics JSON block from accumulated text and update `EarningsAnalysis` record.

**File:** `apps/earnings/urls.py`

```python
urlpatterns = [
    path("reports/", EarningsReportListCreateView.as_view()),
    path("reports/<int:pk>/", EarningsReportDetailView.as_view()),
    path("reports/<int:pk>/analyze/", EarningsAnalyzeView.as_view()),
    path("reports/<int:pk>/stream/", EarningsStreamView.as_view()),
    path("reports/<int:pk>/analysis/", EarningsAnalysisDetailView.as_view()),
]
```

Register in `flowradar/urls.py`:
```python
path("api/earnings/", include("apps.earnings.urls")),
```

---

### Task 7 — Storage directory setup

**File:** create `earnings_reports/.gitkeep` (like `dark_pool_feed/` pattern).

Add `earnings_reports/` to `.gitignore` (keep `.gitkeep` but ignore actual files).

Helper function in `apps/earnings/views.py` (private, not exposed):

```python
def _save_uploaded_file(user_id: int, file: InMemoryUploadedFile) -> tuple[str, str]:
    """
    Persist an uploaded file to disk.

    Returns:
        tuple[str, str]: (absolute file_path, safe file_name)
    """
```

Filename sanitisation: `uuid4()` prefix + `re.sub(r"[^\w\.\-]", "_", original_name)`.

---

### Task 8 — Frontend Pinia store

**File:** `frontend/src/stores/earningsStore.ts`

```typescript
interface EarningsReport {
  id: number
  ticker: string
  company_name: string
  period: string
  report_type: "quarterly" | "annual" | "other"
  file_name: string
  file_format: string
  file_size_kb: number
  uploaded_at: string
  status: "pending" | "processing" | "done" | "error"
  analysis?: EarningsAnalysis
}

interface EarningsAnalysis {
  id: number
  ai_summary: string
  key_metrics: Record<string, unknown>
  sentiment: "bullish" | "bearish" | "neutral" | "unknown"
  created_at: string
}

interface EarningsState {
  reports: EarningsReport[]
  selectedReport: EarningsReport | null
  isUploading: boolean
  isStreaming: boolean
  streamBuffer: string
  error: string | null
}
```

**Actions:**
- `fetchReports()` — GET `/api/earnings/reports/`
- `uploadReport(formData: FormData)` — POST `/api/earnings/reports/`
- `deleteReport(id: number)` — DELETE `/api/earnings/reports/<id>/`
- `runAnalysis(id: number)` — POST `/api/earnings/reports/<id>/analyze/`
- `streamAnalysis(id: number)` — GET SSE `/api/earnings/reports/<id>/stream/` via `useSSE` composable
- `fetchAnalysis(id: number)` — GET `/api/earnings/reports/<id>/analysis/`
- `selectReport(report: EarningsReport)` — sets `selectedReport`

All actions must include `Authorization: Bearer <token>` header (from `authStore`).

---

### Task 9 — Frontend components

All components use dark theme (`bg-gray-900`, `text-gray-100`), TypeScript strict, `<script setup lang="ts">`.

**`EarningsUpload.vue`**
- Drag-and-drop zone + click-to-browse fallback
- Shows accepted formats: PDF, XLSX, CSV, DOCX, TXT
- Form fields: ticker (uppercase enforced), company name, period, report type (select)
- Client-side validation: file size ≤ 50 MB, extension check
- Upload progress indication (button spinner)
- Emits `uploaded` event on success → parent refreshes list

**`EarningsReportList.vue`**
- Receives `reports: EarningsReport[]` as prop
- Each row: file icon by format, ticker badge, period, status badge (color-coded), delete button
- Status badges: `pending` grey, `processing` amber pulse, `done` green, `error` red
- Click on row → emit `select` event
- Empty state: "No reports uploaded yet"

**`EarningsMetricCard.vue`**
- Props: `label: string`, `value: string | number`, `beatMiss?: "beat" | "miss" | "inline" | "unknown"`
- Beat = green badge, Miss = red badge, Inline = grey badge

**`EarningsAnalysisPanel.vue`**
- Shows `EarningsMetricCard` grid for key_metrics (revenue, EPS, gross margin, FCF, guidance)
- Shows AI summary text (streamed in real time via `streamBuffer` from store)
- Shows sentiment badge (bullish = green, bearish = red, neutral = grey)
- Shows "Risks & Red Flags" section (parsed from ai_summary)
- "Run Analysis" button → calls `runAnalysis` then starts `streamAnalysis`
- Streaming: renders text progressively, auto-scroll to bottom

---

### Task 10 — EarningsView and navigation

**File:** `frontend/src/views/EarningsView.vue`

Layout (two-panel, same structure as `MainView.vue`):
- Left panel (1/3 width): `EarningsUpload` + `EarningsReportList`
- Right panel (2/3 width): `EarningsAnalysisPanel` (shown when `selectedReport` is not null)
- Empty right state: centered placeholder "Select a report to view analysis"

**Router** — `frontend/src/router/index.ts`:
```typescript
{
  path: "/earnings",
  name: "earnings",
  component: () => import("../views/EarningsView.vue"),
  meta: { requiresAuth: true },
}
```

**Navigation** — `frontend/src/App.vue` tabs array, add after `swing`:
```typescript
{
  name: "earnings",
  labelKey: "nav.earnings",
  path: "/earnings",
  icon: FileText,   // from lucide-vue-next
  accent: "text-violet-400",
}
```

Import `FileText` from `lucide-vue-next` in `App.vue`.

**i18n** — add to `frontend/src/i18n/en.ts` and `frontend/src/i18n/pl.ts`:

```typescript
// en.ts additions
earnings: {
  title: "Earnings Analyzer",
  upload: {
    dragDrop: "Drag & drop a file or click to browse",
    accepted: "Accepted: PDF, XLSX, CSV, DOCX, TXT (max 50 MB)",
    ticker: "Ticker",
    company: "Company name",
    period: "Period (e.g. Q1-2026)",
    reportType: "Report type",
    quarterly: "Quarterly",
    annual: "Annual",
    other: "Other",
    submit: "Upload",
    uploading: "Uploading...",
  },
  list: {
    empty: "No reports uploaded yet.",
    deleteConfirm: "Delete this report and its analysis?",
  },
  analysis: {
    run: "Run Analysis",
    running: "Analysing...",
    noReport: "Select a report to view analysis.",
    summary: "AI Summary",
    metrics: "Key Metrics",
    risks: "Risks & Red Flags",
    sentiment: "Verdict",
    revenue: "Revenue",
    eps: "EPS",
    grossMargin: "Gross Margin",
    fcf: "Free Cash Flow",
    guidance: "Guidance",
    beat: "Beat",
    miss: "Miss",
    inline: "In-line",
  },
}

// pl.ts additions — Polish translations for all keys above
```

---

### Task 11 — Install new Python dependencies

```bash
uv add pdfplumber python-docx
```

Verify `openpyxl` is already present:
```bash
python -c "import openpyxl; print(openpyxl.__version__)"
```

If missing: `uv add openpyxl`.

---

### Task 12 — Tests

**File:** `tests/earnings/test_parser.py`
- Test PDF extraction (use a minimal real PDF fixture)
- Test XLSX extraction (openpyxl write + extract roundtrip)
- Test CSV extraction
- Test TXT extraction
- Test truncation at 120 000 chars
- Test unsupported format raises `ValueError`

**File:** `tests/earnings/test_gemini_earnings_service.py`
- Mock Gemini API response
- Test structured JSON block is correctly parsed from streamed output
- Test prompt contains ticker, company, period, raw_text

**File:** `tests/earnings/test_views.py`
- `test_upload_pdf_success` — POST with valid PDF, assert 201 + file on disk
- `test_upload_invalid_extension` — assert 400
- `test_upload_file_too_large` — assert 400
- `test_delete_report_removes_file` — assert 204 + file gone
- `test_delete_other_user_report` — assert 404 (ownership guard)
- `test_analysis_detail_not_found` — GET analysis before running → 404
- `test_stream_returns_sse_content_type` — assert `text/event-stream` header
- `test_list_returns_only_own_reports` — multi-user isolation

---

## Implementation Order

| # | Task | Estimated effort |
|---|---|---|
| 1 | App scaffold + INSTALLED_APPS | 10 min |
| 2 | Models + migration | 20 min |
| 3 | Parser service (pdfplumber, openpyxl, etc.) | 45 min |
| 4 | Gemini earnings service | 30 min |
| 5 | Serializers + file validation | 20 min |
| 6 | DRF views + URLs | 45 min |
| 7 | Storage directory + filename sanitisation | 10 min |
| 8 | Frontend Pinia store | 30 min |
| 9 | Frontend components (4 components) | 60 min |
| 10 | EarningsView + router + nav tab + i18n | 30 min |
| 11 | Install dependencies | 5 min |
| 12 | Tests | 60 min |

---

## Non-Negotiable Rules (apply to all tasks above)

- All Python functions: type hints + Google-style docstrings
- No Pandas — use stdlib or openpyxl directly for file ops
- No `for` loops over DataFrames if Polars is used anywhere in the pipeline
- File uploads: always validate MIME type + extension + size at the DRF serializer layer
- Uploaded files stored outside `MEDIA_ROOT` — local path pattern same as `dark_pool_feed/`
- Gemini service fully isolated — no imports from other services
- All DRF views filter by `request.user` — never expose other users' reports
- Frontend: no `any` in TypeScript, all refs typed, dark theme only
