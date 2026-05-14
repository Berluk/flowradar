# FlowRadar — Earnings Analyzer Plan

> **Status:** Planned — not yet started
> **Created:** 2026-04-24

---

## What We're Building

A feature that allows users to upload company financial reports (earnings releases,
10-Q/10-K filings, investor presentations) in various formats, extract structured
key metrics from them, run an AI-powered analysis using Claude Opus 4.6, and continue
a multi-turn discussion about the report.

**User flow:**
1. User opens the **Earnings** tab in the app
2. Uploads **one or more files** (PDF, XLSX, CSV, DOCX, TXT) for the same ticker/period in a single operation
3. Provides ticker, company name, period (e.g. `Q1-2026`), report type
4. Backend extracts raw text from each file, merges into a single context block with per-file separators
5. Claude Opus 4.6 analyses the merged content and returns structured metrics + a narrative summary
6. Results are streamed back to the UI in real time (SSE — same pattern as existing endpoints)
7. User can ask follow-up questions — Claude retains full report context across the entire conversation

**Typical upload:** earnings press release PDF + supplemental XLSX + transcript TXT → analysed together as one report.

---

## Stack Additions

| Layer | Addition |
|---|---|
| Backend | `pdfplumber` (PDF extraction), `python-docx` (DOCX parsing) |
| Backend | `openpyxl` — verify if already present (pulled by yfinance) |
| AI | `services/earnings_analysis_service.py` — isolated Claude Opus 4.6 service (analysis + chat) |
| Storage | Local directory `earnings_reports/<user_id>/` — same pattern as `dark_pool_feed/` |
| DB | `EarningsChatSession`, `EarningsChatMessage` models — multi-turn chat history |
| Frontend | New Pinia store, new components, new view, new nav tab |

---

## Tasks

---

### Task 1 — Django app scaffold

**File:** create `apps/earnings/` directory with standard Django app structure.

Files to create:
- `apps/earnings/__init__.py`
- `apps/earnings/apps.py` — `EarningsConfig`, `name = "apps.earnings"`
- `apps/earnings/admin.py` — register all models: `EarningsReport`, `EarningsReportFile`, `EarningsAnalysis`
- `apps/earnings/migrations/__init__.py`

Register the app in `flowradar/settings/base.py` under `INSTALLED_APPS`.

---

### Task 2 — Django models

**File:** `apps/earnings/models.py`

**Model 1: `EarningsReport`** — the container (one per ticker/period analysis session)

```
user              ForeignKey → settings.AUTH_USER_MODEL (CASCADE)
ticker            CharField(max_length=10, db_index=True)
company_name      CharField(max_length=255)
period            CharField(max_length=20)   # e.g. "Q1-2026", "FY-2025"
report_type       CharField choices: quarterly / annual / other
uploaded_at       DateTimeField(auto_now_add=True)
status            CharField choices: pending / processing / done / error
                  default: pending
```

Meta: `db_table = "earnings_reports"`, `ordering = ["-uploaded_at"]`

**Model 2: `EarningsReportFile`** — one row per uploaded file (FK to `EarningsReport`)

```
report            ForeignKey → EarningsReport (CASCADE), related_name="files"
file_name         CharField(max_length=255)  # original filename
file_path         CharField(max_length=512)  # absolute local path
file_format       CharField choices: pdf / xlsx / csv / docx / txt
file_size_kb      IntegerField
uploaded_at       DateTimeField(auto_now_add=True)
```

Meta: `db_table = "earnings_report_files"`, `ordering = ["uploaded_at"]`

**Model 3: `EarningsAnalysis`**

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

**Model 4: `EarningsChatSession`**

```
report       ForeignKey → EarningsReport (CASCADE), related_name="chat_sessions"
user         ForeignKey → settings.AUTH_USER_MODEL (CASCADE)
created_at   DateTimeField(auto_now_add=True)
```

Meta: `db_table = "earnings_chat_sessions"`, `ordering = ["-created_at"]`

**Model 5: `EarningsChatMessage`**

```
session    ForeignKey → EarningsChatSession (CASCADE), related_name="messages"
role       CharField choices: user / assistant
content    TextField
created_at DateTimeField(auto_now_add=True)
```

Meta: `db_table = "earnings_chat_messages"`, `ordering = ["created_at"]`

After creating models run:
```
python manage.py makemigrations earnings
python manage.py migrate
```

---

### Task 3 — File parser service

**File:** `services/earnings_parser_service.py`

Two-layer design: a per-file extractor (`extract_text`) + a multi-file merger (`merge_texts`).

**Public API:**

```python
def extract_text(file_path: str, file_format: str) -> str:
    """
    Extract raw text content from a single financial report file.

    Args:
        file_path (str): Absolute path to the uploaded file.
        file_format (str): One of: pdf, xlsx, csv, docx, txt.

    Returns:
        str: Extracted plain text (tables are linearised with whitespace).
             No truncation applied — caller is responsible via merge_texts().

    Raises:
        ValueError: If file_format is unsupported.
        RuntimeError: If extraction fails (corrupted file, password-protected PDF, etc.).
    """


def merge_texts(files: list[tuple[str, str]]) -> str:
    """
    Merge extracted texts from multiple files into a single context block.

    Each file is assigned an equal slice of the 200 000-character budget.
    If a file's extracted text exceeds its slice, the excess is dropped and
    a truncation notice is appended for that file only.

    Files are separated by a clear header so Claude can attribute figures
    to the correct source document.

    Args:
        files (list[tuple[str, str]]): List of (file_path, file_format) pairs
            in the order they should appear in the merged context.

    Returns:
        str: Merged text, max 200 000 characters total.
    """
```

**Per-format implementation (`extract_text`):**

- **PDF** → `pdfplumber`: iterate pages, extract text + tables (convert tables to TSV rows), join with `\n\n`
- **XLSX** → `openpyxl`: iterate all sheets, iterate rows, join cells with `\t`, sheets separated by `\n\n---\n\n`
- **CSV** → stdlib `csv.reader`: read all rows, join with `\n`
- **DOCX** → `python-docx`: extract paragraphs + table cells
- **TXT** → `open(file_path).read()`

**Merge logic (`merge_texts`):**
- `per_file_limit = 200_000 // len(files)`
- For each file: call `extract_text()`, truncate to `per_file_limit` if needed, append `\n[TRUNCATED — {n} chars omitted]` when truncated
- Separate files with: `\n\n=== SOURCE: {filename} ===\n\n`
- Total merged output guaranteed ≤ 200 000 characters

---

### Task 4 — Claude earnings analysis service

**File:** `services/earnings_analysis_service.py`

Pattern: same as `services/portfolio_assistant_service.py` — isolated, Anthropic SDK, no cross-imports with other services.

```python
import anthropic
_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
_DEFAULT_MODEL = "claude-opus-4-6"
```

**Why Opus 4.6:** earnings reports + multi-turn discussion require retaining a large, structured document in context across many turns. Smaller/cheaper models lose track of specific numbers and metrics after a few exchanges — unacceptable when the user asks follow-up questions referencing specific figures.

**Public API — two functions:**

```python
def stream_earnings_analysis(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
) -> Generator[str, None, None]:
    """
    Stream Claude initial structured analysis of an earnings report.

    Args:
        raw_text (str): Extracted text from the report file.
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.

    Yields:
        str: SSE-formatted text chunks from Claude.
    """


def stream_earnings_chat(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
    ai_summary: str,
    key_metrics: dict,
    message_history: list[dict],
    user_message: str,
) -> Generator[str, None, None]:
    """
    Stream a follow-up chat turn about the earnings report.

    Injects the full report text, extracted metrics, and prior summary
    into the system prompt so Claude never loses context between turns.

    Args:
        raw_text (str): Full extracted report text.
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.
        ai_summary (str): Previously generated executive summary.
        key_metrics (dict): Previously extracted key_metrics JSON.
        message_history (list[dict]): Prior turns as [{"role": "user"|"assistant", "content": "..."}].
                                      Last 40 turns maximum.
        user_message (str): Current user question.

    Yields:
        str: SSE-formatted text chunks from Claude.
    """
```

**Initial analysis prompt structure:**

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

**Chat system prompt:**

```
You are a senior equity research analyst with access to a full earnings report.

Company: {company_name} ({ticker}) — {period} {report_type} report.

## Previously extracted analysis
{ai_summary}

## Key metrics (JSON)
{key_metrics}

## Full report text (for reference)
{raw_text}

---
Answer the user's follow-up question accurately. Reference specific numbers from the
report where relevant. Do not repeat the full analysis unless asked.
```

**Temperature:** `0.2` for initial analysis (deterministic extraction), `0.4` for chat turns (more natural conversation).

**Key metrics extraction:**
After the full initial analysis stream is collected, parse the JSON block from the response and save
to `EarningsAnalysis.key_metrics`. Set `sentiment` from the BULL/BEAR VERDICT field.

---

### Task 5 — DRF serializers

**File:** `apps/earnings/serializers.py`

```
EarningsReportSerializer        — all fields read; includes nested files: EarningsReportFileSerializer[]
EarningsReportCreateSerializer  — write: ticker, company_name, period, report_type
                                  (files handled separately at the view layer via request.FILES.getlist)
EarningsReportFileSerializer    — id, file_name, file_format, file_size_kb, uploaded_at (read-only)
EarningsAnalysisSerializer      — all fields read-only
EarningsChatSessionSerializer   — id, report_id, created_at, messages (nested read-only)
EarningsChatMessageSerializer   — id, role, content, created_at (read-only)
EarningsChatRequestSerializer   — write: message (TextField, required)
```

File validation — standalone helper `_validate_file(file)` called once per file in the view:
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
| `EarningsAnalyzeView` | `/api/earnings/reports/<int:pk>/analyze/` | POST | Trigger extraction + Claude analysis; saves `EarningsAnalysis` to DB; returns `{"status": "started"}` |
| `EarningsStreamView` | `/api/earnings/reports/<int:pk>/stream/` | GET | SSE stream — streams Claude initial analysis response; uses `StreamingHttpResponse` |
| `EarningsAnalysisDetailView` | `/api/earnings/reports/<int:pk>/analysis/` | GET | Return saved `EarningsAnalysis` (returns 404 if analysis not run yet) |
| `EarningsChatCreateView` | `/api/earnings/reports/<int:pk>/chat/` | POST | SSE stream — sends user message, streams Claude reply, saves both turns to DB |
| `EarningsChatSessionListView` | `/api/earnings/reports/<int:pk>/sessions/` | GET | List chat sessions for a report |
| `EarningsChatSessionDetailView` | `/api/earnings/sessions/<int:session_id>/` | GET, DELETE | Full message history; DELETE clears the session |

**File upload (POST `/api/earnings/reports/`):**
1. Validate report metadata via `EarningsReportCreateSerializer`
2. Call `request.FILES.getlist('files')` — require ≥ 1 file, max 10 files (return 400 otherwise)
3. Validate each file independently: MIME type, extension, size (≤ 50 MB per file)
4. Create `EarningsReport` record with `status="pending"`
5. For each file: save to `earnings_reports/<user_id>/<uuid4>_<safe_filename>`, create `EarningsReportFile` record
6. Return 201 with the new report (including nested `files` list)

**File delete (DELETE `/api/earnings/reports/<pk>/`):**
1. Get the report (must belong to request.user)
2. For each `EarningsReportFile` linked to the report: delete physical file from disk (`os.path.exists` guard)
3. Delete `EarningsReport` DB record (cascades to all `EarningsReportFile` + `EarningsAnalysis`)
4. Return 204

**`EarningsAnalyzeView` (POST `/api/earnings/reports/<pk>/analyze/`):**
1. Get all `EarningsReportFile` records for this report
2. Build `files` list of `(file_path, file_format)` tuples (in upload order)
3. Call `merge_texts(files)` from `earnings_parser_service` → `raw_text`
4. Create or update `EarningsAnalysis(report=report, raw_text=raw_text)` with `status="processing"`
5. Return `{"status": "started"}`

**SSE stream (`EarningsStreamView`):**
Same pattern as `apps/analysis/views.py` — `StreamingHttpResponse` with `content_type="text/event-stream"`.
After stream completes, parse key_metrics JSON block from accumulated text and update `EarningsAnalysis` record.

**SSE chat (`EarningsChatCreateView` — POST → SSE):**
1. Get `EarningsReport` + `EarningsAnalysis` (must exist — 400 if analysis not yet run)
2. Get or create `EarningsChatSession` for this report and user (latest session reused; new session created if none exists)
3. Save `EarningsChatMessage(role="user", content=...)`
4. Fetch last 40 message turns from the session for `message_history`
5. Call `stream_earnings_chat()` from `earnings_analysis_service` — passes `raw_text`, `ai_summary`, `key_metrics`, history, user message
6. Accumulate full response, save `EarningsChatMessage(role="assistant", content=accumulated)`
7. Return `StreamingHttpResponse` with `content_type="text/event-stream"`

**File:** `apps/earnings/urls.py`

```python
urlpatterns = [
    path("reports/", EarningsReportListCreateView.as_view()),
    path("reports/<int:pk>/", EarningsReportDetailView.as_view()),
    path("reports/<int:pk>/analyze/", EarningsAnalyzeView.as_view()),
    path("reports/<int:pk>/stream/", EarningsStreamView.as_view()),
    path("reports/<int:pk>/analysis/", EarningsAnalysisDetailView.as_view()),
    path("reports/<int:pk>/chat/", EarningsChatCreateView.as_view()),
    path("reports/<int:pk>/sessions/", EarningsChatSessionListView.as_view()),
    path("sessions/<int:session_id>/", EarningsChatSessionDetailView.as_view()),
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

Helper functions in `apps/earnings/views.py` (private, not exposed):

```python
def _save_uploaded_file(user_id: int, file: InMemoryUploadedFile) -> tuple[str, str]:
    """
    Persist a single uploaded file to disk under earnings_reports/<user_id>/.

    Returns:
        tuple[str, str]: (absolute file_path, safe file_name)
    """


def _validate_file(file: InMemoryUploadedFile) -> None:
    """
    Validate a single uploaded file: MIME type, extension, size.

    Raises:
        ValidationError: If file fails any check.
    """
```

Filename sanitisation: `uuid4()` prefix + `re.sub(r"[^\w\.\-]", "_", original_name)`.

**Allowed MIME types:** `application/pdf`, `application/vnd.openxmlformats-officedocument.*`,
`text/csv`, `text/plain`, `application/vnd.ms-excel`
**Allowed extensions:** `.pdf`, `.xlsx`, `.xls`, `.csv`, `.docx`, `.txt`
**Max size per file:** 50 MB — raise `ValidationError` if exceeded
**MIME / extension mismatch** → reject with clear error message

---

### Task 8 — Frontend Pinia store

**File:** `frontend/src/stores/earningsStore.ts`

```typescript
interface EarningsReportFile {
  id: number
  file_name: string
  file_format: string
  file_size_kb: number
  uploaded_at: string
}

interface EarningsReport {
  id: number
  ticker: string
  company_name: string
  period: string
  report_type: "quarterly" | "annual" | "other"
  uploaded_at: string
  status: "pending" | "processing" | "done" | "error"
  files: EarningsReportFile[]   // always populated, min 1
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
- `uploadReport(formData: FormData)` — POST `/api/earnings/reports/` — `formData` must include ≥ 1 file under key `files` (use `formData.append('files', file)` for each file)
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
- Drag-and-drop zone accepts **multiple files** in a single drop; click-to-browse uses `<input multiple>`
- Shows accepted formats: PDF, XLSX, CSV, DOCX, TXT
- Staged file list below the drop zone: each queued file shown with icon, name, size, and a ✕ remove button
- Form fields: ticker (uppercase enforced), company name, period, report type (select)
- Client-side validation per file: size ≤ 50 MB, extension check — invalid files shown with red border + error, not silently dropped
- Upload button disabled until ≥ 1 valid file + all required fields filled
- Upload progress indication (button spinner)
- Emits `uploaded` event on success → parent refreshes list

**`EarningsReportList.vue`**
- Receives `reports: EarningsReport[]` as prop
- Each row: ticker badge, period, file count badge (e.g. "3 files"), status badge (color-coded), delete button
- Expand row on click → shows nested file list with individual file icons by format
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

**`EarningsChatPanel.vue`**
- Identical UI pattern to `ChatPanel.vue` in the assistant module (dark theme, same message bubble layout)
- Scrollable message list: user messages right-aligned, assistant messages left-aligned
- Textarea + Send button (also triggers on Enter); disabled while `isStreaming` or `isChatStreaming`
- Assistant reply streams progressively in real time via `chatBuffer` from store
- On mount: calls `fetchChatSessions(selectedReport.id)` and loads the latest session
- Guard: if `selectedReport.analysis` is null (analysis not yet run), shows centred message: "Run the analysis first to enable discussion."
- Empty session state: "Ask your first question about this report..."

---

### Task 10 — EarningsView and navigation

**File:** `frontend/src/views/EarningsView.vue`

Layout (two-panel with tabbed right side, same outer structure as `MainView.vue`):
- Left panel (1/3 width): `EarningsUpload` + `EarningsReportList`
- Right panel (2/3 width): two tabs when `selectedReport` is not null:
  - **"Analysis"** tab → `EarningsAnalysisPanel`
  - **"Discussion"** tab → `EarningsChatPanel`
- Empty right state (no report selected): centred placeholder "Select a report to view analysis"
- Tab switching is local state — switching tabs does not re-fetch data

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
    dragDrop: "Drag & drop files or click to browse",
    accepted: "Accepted: PDF, XLSX, CSV, DOCX, TXT · max 50 MB per file · up to 10 files",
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
    tabAnalysis: "Analysis",
    tabDiscussion: "Discussion",
  },
  chat: {
    placeholder: "Ask a follow-up question about this report...",
    send: "Send",
    noAnalysis: "Run the analysis first to enable discussion.",
    empty: "Ask your first question about this report...",
    deleteSession: "Clear conversation",
    deleteConfirm: "Clear the entire conversation history for this report?",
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
- Test unsupported format raises `ValueError`

**Additional tests in the same file:**
- `test_merge_two_files_concatenated_with_separator` — merged output contains `=== SOURCE: ===` headers
- `test_merge_proportional_truncation` — if two files each have 150k chars, each is truncated to 100k
- `test_merge_single_file_uses_full_budget` — one file gets full 200k chars
- `test_merge_truncation_notice_appended` — truncated file has `[TRUNCATED` suffix

**File:** `tests/earnings/test_earnings_analysis_service.py`
- Mock Anthropic API response (patch `anthropic.Anthropic`)
- Test structured JSON block is correctly parsed from streamed initial analysis output
- Test initial analysis prompt contains ticker, company, period, raw_text
- Test chat system prompt injects ai_summary, key_metrics, and raw_text
- Test message_history is capped at 40 turns

**File:** `tests/earnings/test_views.py`
- `test_upload_multi_file_success` — POST with 3 files (PDF + XLSX + TXT), assert 201 + all 3 files on disk + 3 `EarningsReportFile` records
- `test_upload_no_files` — POST with zero files → 400
- `test_upload_invalid_extension` — one file has invalid extension → 400, no files saved
- `test_upload_file_too_large` — assert 400
- `test_delete_report_removes_all_files` — DELETE report → assert 204 + all physical files gone
- `test_delete_other_user_report` — assert 404 (ownership guard)
- `test_analysis_detail_not_found` — GET analysis before running → 404
- `test_stream_returns_sse_content_type` — assert `text/event-stream` header
- `test_list_returns_only_own_reports` — multi-user isolation
- `test_chat_requires_analysis_to_exist` — POST chat before analysis → 400
- `test_chat_creates_session_on_first_message` — first message creates `EarningsChatSession`
- `test_chat_returns_sse_content_type` — assert `text/event-stream` header
- `test_chat_saves_both_turns_to_db` — user + assistant messages saved after stream completes
- `test_chat_isolation_between_users` — user B cannot POST to user A's report chat

---

## Implementation Order

| # | Task | Estimated effort |
|---|---|---|
| 1 | App scaffold + INSTALLED_APPS | 10 min |
| 2 | Models + migration (EarningsReport + EarningsReportFile + EarningsAnalysis + chat) | 35 min |
| 3 | Parser service — extract_text + merge_texts with proportional truncation | 55 min |
| 4 | Claude earnings service (analysis + chat functions) | 50 min |
| 5 | Serializers + file validation (incl. chat serializers) | 25 min |
| 6 | DRF views + URLs (incl. 3 chat endpoints) | 60 min |
| 7 | Storage directory + filename sanitisation | 10 min |
| 8 | Frontend Pinia store (incl. chat state + actions) | 40 min |
| 9 | Frontend components (5 components incl. multi-file EarningsUpload + EarningsChatPanel) | 90 min |
| 10 | EarningsView tabbed layout + router + nav tab + i18n | 35 min |
| 11 | Install dependencies | 5 min |
| 12 | Tests (incl. multi-file upload, merge/truncation, chat view + service tests) | 85 min |

---

## Non-Negotiable Rules (apply to all tasks above)

- All Python functions: type hints + Google-style docstrings
- No Pandas — use stdlib or openpyxl directly for file ops
- No `for` loops over DataFrames if Polars is used anywhere in the pipeline
- File uploads: always validate MIME type + extension + size at the DRF serializer layer
- Uploaded files stored outside `MEDIA_ROOT` — local path pattern same as `dark_pool_feed/`
- Claude service (`earnings_analysis_service.py`) fully isolated — no imports from other services
- All DRF views filter by `request.user` — never expose other users' reports
- Frontend: no `any` in TypeScript, all refs typed, dark theme only
