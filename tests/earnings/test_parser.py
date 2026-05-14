"""
tests/earnings/test_parser.py

Unit tests for services/earnings_parser_service.py.

Tests:
  - extract_text: PDF, XLSX, CSV, DOCX, TXT
  - extract_text: unsupported format raises ValueError
  - merge_texts: separator headers present
  - merge_texts: proportional truncation
  - merge_texts: single file uses full budget
  - merge_texts: truncation notice appended
"""

from __future__ import annotations

import csv

import pytest

# ---------------------------------------------------------------------------
# Helpers — build minimal real files in a temp directory
# ---------------------------------------------------------------------------


def _write_txt(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _write_csv(path: str, rows: list[list[str]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        for row in rows:
            writer.writerow(row)


def _write_xlsx(path: str, sheets: dict[str, list[list]]) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    first = True
    for sheet_name, rows in sheets.items():
        if first:
            ws = wb.active
            ws.title = sheet_name
            first = False
        else:
            ws = wb.create_sheet(sheet_name)
        for row in rows:
            ws.append(row)
    wb.save(path)


def _write_docx(path: str, paragraphs: list[str]) -> None:
    import docx

    doc = docx.Document()
    for para in paragraphs:
        doc.add_paragraph(para)
    doc.save(path)


# ---------------------------------------------------------------------------
# extract_text tests
# ---------------------------------------------------------------------------


class TestExtractTextTxt:
    def test_reads_plain_content(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "report.txt"
        _write_txt(str(p), "Revenue: $10B\nEPS: $1.50")
        result = extract_text(str(p), "txt")
        assert "Revenue: $10B" in result
        assert "EPS: $1.50" in result


class TestExtractTextCsv:
    def test_reads_rows(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "data.csv"
        _write_csv(str(p), [["ticker", "revenue", "eps"], ["AAPL", "10B", "1.50"]])
        result = extract_text(str(p), "csv")
        assert "AAPL" in result
        assert "revenue" in result

    def test_tabs_separate_cells(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "data.csv"
        _write_csv(str(p), [["a", "b", "c"]])
        result = extract_text(str(p), "csv")
        assert "\t" in result


class TestExtractTextXlsx:
    def test_reads_single_sheet(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "report.xlsx"
        _write_xlsx(str(p), {"Sheet1": [["Revenue", "EPS"], ["10B", "1.50"]]})
        result = extract_text(str(p), "xlsx")
        assert "Revenue" in result
        assert "10B" in result

    def test_reads_multiple_sheets(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "report.xlsx"
        _write_xlsx(str(p), {"Income": [["Revenue", "10B"]], "Balance": [["Assets", "50B"]]})
        result = extract_text(str(p), "xlsx")
        assert "Revenue" in result
        assert "Assets" in result
        assert "Sheet: Income" in result
        assert "Sheet: Balance" in result


class TestExtractTextDocx:
    def test_reads_paragraphs(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "earnings.docx"
        _write_docx(str(p), ["Q1 2026 Results", "Revenue was $10B", "EPS beat at $1.50"])
        result = extract_text(str(p), "docx")
        assert "Q1 2026 Results" in result
        assert "EPS beat" in result


class TestExtractTextUnsupported:
    def test_raises_value_error(self, tmp_path):
        from services.earnings_parser_service import extract_text

        p = tmp_path / "bad.xyz"
        _write_txt(str(p), "content")
        with pytest.raises(ValueError, match="Unsupported file format"):
            extract_text(str(p), "xyz")


# ---------------------------------------------------------------------------
# merge_texts tests
# ---------------------------------------------------------------------------


class TestMergeTexts:
    def test_separator_headers_present(self, tmp_path):
        """Merged output contains '=== SOURCE: <filename> ===' headers."""
        from services.earnings_parser_service import merge_texts

        p1 = tmp_path / "file1.txt"
        p2 = tmp_path / "file2.txt"
        _write_txt(str(p1), "Content A")
        _write_txt(str(p2), "Content B")
        result = merge_texts([(str(p1), "txt"), (str(p2), "txt")])
        assert "=== SOURCE: file1.txt ===" in result
        assert "=== SOURCE: file2.txt ===" in result
        assert "Content A" in result
        assert "Content B" in result

    def test_merge_proportional_truncation(self, tmp_path):
        """Two files each 150k chars: each truncated to 100k (budget = 200k / 2)."""
        from services.earnings_parser_service import merge_texts

        p1 = tmp_path / "a.txt"
        p2 = tmp_path / "b.txt"
        _write_txt(str(p1), "A" * 150_000)
        _write_txt(str(p2), "B" * 150_000)
        result = merge_texts([(str(p1), "txt"), (str(p2), "txt")])
        assert len(result) <= 200_000 + 500  # small overhead for headers
        assert "[TRUNCATED" in result

    def test_merge_single_file_uses_full_budget(self, tmp_path):
        """One file gets the full 200k character budget."""
        from services.earnings_parser_service import merge_texts

        p = tmp_path / "big.txt"
        # 150k chars — well within the 200k budget
        _write_txt(str(p), "X" * 150_000)
        result = merge_texts([(str(p), "txt")])
        # Should NOT be truncated
        assert "[TRUNCATED" not in result
        assert "X" * 1000 in result

    def test_merge_truncation_notice_appended(self, tmp_path):
        """Truncated file has '[TRUNCATED — N chars omitted]' suffix."""
        from services.earnings_parser_service import merge_texts

        p = tmp_path / "huge.txt"
        _write_txt(str(p), "Z" * 250_000)
        result = merge_texts([(str(p), "txt")])
        assert "[TRUNCATED —" in result
        assert "chars omitted]" in result

    def test_empty_files_list_returns_empty_string(self):
        """merge_texts([]) returns empty string without error."""
        from services.earnings_parser_service import merge_texts

        assert merge_texts([]) == ""
