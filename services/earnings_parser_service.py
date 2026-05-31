"""
earnings_parser_service.py — File text extraction for financial reports.

Supports: PDF (pdfplumber), XLSX (openpyxl), CSV (stdlib), DOCX (python-docx), TXT.

Public API:
    extract_text(file_path, file_format) -> str
    merge_texts(files) -> str

Design:
  - No Django imports — importable from tests without Django setup.
  - No Pandas. All file ops use stdlib or dedicated libraries.
  - merge_texts caps total output at 200 000 characters, distributing the
    budget equally across files and appending a truncation notice per file.
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Total character budget for merged report context sent to Claude.
_MERGE_BUDGET = 200_000


def extract_text(file_path: str, file_format: str) -> str:
    """Extract raw text content from a single financial report file.

    Tables in PDF and XLSX are linearised with whitespace/tabs so Claude
    can read figures without losing column alignment.

    Args:
        file_path (str): Absolute path to the uploaded file.
        file_format (str): One of: pdf, xlsx, csv, docx, txt.

    Returns:
        str: Extracted plain text. No truncation applied — caller is
            responsible via merge_texts().

    Raises:
        ValueError: If file_format is unsupported.
        RuntimeError: If extraction fails (corrupted file, password-protected
            PDF, unreadable XLSX, etc.).
    """
    fmt = file_format.lower().strip()
    try:
        if fmt == "pdf":
            raw = _extract_pdf(file_path)
        elif fmt == "xlsx":
            raw = _extract_xlsx(file_path)
        elif fmt == "csv":
            raw = _extract_csv(file_path)
        elif fmt == "docx":
            raw = _extract_docx(file_path)
        elif fmt == "txt":
            raw = _extract_txt(file_path)
        else:
            raise ValueError(f"Unsupported file format: {fmt!r}")
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to extract text from {Path(file_path).name!r}: {exc}") from exc
    # Strip NUL bytes — PostgreSQL TEXT columns reject \x00 characters.
    return raw.replace("\x00", "")


def merge_texts(files: list[tuple[str, str]]) -> str:
    """Merge extracted texts from multiple files into a single context block.

    Each file receives an equal slice of the 200 000-character budget.
    Excess characters are dropped and a truncation notice is appended for
    that file. Files are separated by a header line so Claude can attribute
    figures to the correct source document.

    Args:
        files (list[tuple[str, str]]): List of (file_path, file_format) pairs
            in the order they should appear in the merged context.

    Returns:
        str: Merged text, max 200 000 characters total.
    """
    if not files:
        return ""

    per_file_limit = _MERGE_BUDGET // len(files)
    parts: list[str] = []

    for file_path, file_format in files:
        filename = Path(file_path).name
        try:
            text = extract_text(file_path, file_format)
        except Exception as exc:
            logger.warning("extract_text failed for %s: %s", filename, exc)
            text = f"[EXTRACTION FAILED: {exc}]"

        truncated = False
        if len(text) > per_file_limit:
            omitted = len(text) - per_file_limit
            text = text[:per_file_limit] + f"\n[TRUNCATED — {omitted} chars omitted]"
            truncated = True
            logger.debug("File %s truncated (%d chars omitted)", filename, omitted)

        parts.append(f"=== SOURCE: {filename} ===\n\n{text}")
        _ = truncated  # used for logging above

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Private per-format extractors
# ---------------------------------------------------------------------------


def _extract_pdf(file_path: str) -> str:
    """Extract text and tables from a PDF file using pdfplumber.

    Args:
        file_path (str): Absolute path to the PDF file.

    Returns:
        str: Extracted text with tables linearised as TSV rows.
    """
    import pdfplumber  # local import keeps module importable without pdfplumber

    pages: list[str] = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_parts: list[str] = []

            # Extract plain text first
            page_text = page.extract_text()
            if page_text:
                page_parts.append(page_text)

            # Extract tables and linearise as TSV
            for table in page.extract_tables():
                table_rows: list[str] = []
                for row in table:
                    cells = [str(cell) if cell is not None else "" for cell in row]
                    table_rows.append("\t".join(cells))
                if table_rows:
                    page_parts.append("\n".join(table_rows))

            if page_parts:
                pages.append("\n\n".join(page_parts))

    return "\n\n".join(pages)


def _extract_xlsx(file_path: str) -> str:
    """Extract text from all sheets of an XLSX workbook using openpyxl.

    Args:
        file_path (str): Absolute path to the XLSX file.

    Returns:
        str: All sheets concatenated; cells joined by tabs, sheets separated
            by a divider line.
    """
    import openpyxl  # local import

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    sheet_texts: list[str] = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows: list[str] = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(cell) if cell is not None else "" for cell in row]
            rows.append("\t".join(cells))
        if rows:
            sheet_texts.append(f"[Sheet: {sheet_name}]\n" + "\n".join(rows))

    wb.close()
    return "\n\n---\n\n".join(sheet_texts)


def _extract_csv(file_path: str) -> str:
    """Extract text from a CSV file using the stdlib csv module.

    Args:
        file_path (str): Absolute path to the CSV file.

    Returns:
        str: All rows joined by newlines; cells joined by tabs.
    """
    rows: list[str] = []
    with open(file_path, newline="", encoding="utf-8", errors="replace") as fh:
        reader = csv.reader(fh)
        for row in reader:
            rows.append("\t".join(row))
    return "\n".join(rows)


def _extract_docx(file_path: str) -> str:
    """Extract text from a DOCX file using python-docx.

    Extracts paragraphs and all table cell contents.

    Args:
        file_path (str): Absolute path to the DOCX file.

    Returns:
        str: Paragraphs and table cell text joined by newlines.
    """
    import docx  # python-docx exposes as 'docx' at import

    doc = docx.Document(file_path)
    parts: list[str] = []

    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text)

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            parts.append("\t".join(cells))

    return "\n".join(parts)


def _extract_txt(file_path: str) -> str:
    """Read a plain text file.

    Args:
        file_path (str): Absolute path to the TXT file.

    Returns:
        str: Raw file content.
    """
    with open(file_path, encoding="utf-8", errors="replace") as fh:
        return fh.read()
