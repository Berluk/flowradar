"""
tests/earnings/test_views.py

Integration tests for apps/earnings views.

Coverage:
  Upload
    - test_upload_multi_file_success       — POST 3 files → 201 + DB records + files on disk
    - test_upload_no_files                 — 400
    - test_upload_invalid_extension        — 400, no files saved
    - test_upload_file_too_large           — 400
    - test_upload_unauthenticated          — 401

  Delete
    - test_delete_report_removes_all_files — 204 + physical files gone
    - test_delete_other_user_report        — 404 (ownership guard)

  Analysis
    - test_analysis_detail_not_found       — 404 before analyze
    - test_list_returns_only_own_reports   — multi-user isolation

  Stream
    - test_stream_returns_sse_content_type — text/event-stream header
    - test_stream_requires_analyze_first  — 400 if no EarningsAnalysis exists

  Chat
    - test_chat_requires_analysis_to_exist — 400
    - test_chat_creates_session_on_first_message
    - test_chat_returns_sse_content_type
    - test_chat_saves_both_turns_to_db
    - test_chat_isolation_between_users

All external I/O (Anthropic API, parser service) is mocked.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import os
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.earnings.models import (
    EarningsAnalysis,
    EarningsChatSession,
    EarningsReport,
    EarningsReportFile,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_user(username: str, password: str = "TestPass!1"):
    return User.objects.create_user(
        username=username, email=f"{username}@test.com", password=password
    )


def _auth_client(user) -> APIClient:
    client = APIClient()
    refresh = RefreshToken.for_user(user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
    return client


def _fake_file(
    name: str = "report.txt", content: bytes = b"Revenue: $10B", content_type: str = "text/plain"
):
    return io.BytesIO(content), name, content_type


def _upload_file(name: str, content: bytes = b"data", content_type: str = "text/plain"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, content, content_type=content_type)


def _collect_sse(response) -> str:
    """Consume a streaming response (sync or async generator)."""
    if hasattr(response, "streaming_content"):
        content = response.streaming_content
        if inspect.isasyncgen(content):

            async def _drain() -> bytes:
                parts: list[bytes] = []
                async for chunk in content:
                    parts.append(chunk if isinstance(chunk, bytes) else chunk.encode())
                return b"".join(parts)

            return asyncio.run(_drain()).decode()
        return b"".join(content).decode()
    return response.content.decode()


# ---------------------------------------------------------------------------
# Upload tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestUploadReport:
    def test_upload_multi_file_success(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("uploader")
        client = _auth_client(user)

        files = [
            _upload_file("report.pdf", b"%PDF-1.4 content", "application/pdf"),
            _upload_file(
                "data.xlsx",
                b"xlsx data",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            _upload_file("notes.txt", b"notes", "text/plain"),
        ]
        data = {
            "ticker": "AAPL",
            "company_name": "Apple Inc.",
            "period": "Q1-2026",
            "report_type": "quarterly",
        }
        for _f in files:
            data.setdefault("files", [])
            if not isinstance(data.get("files"), list):
                data["files"] = []
        # Use format='multipart' and pass files directly
        response = client.post(
            "/api/earnings/reports/",
            data={
                "ticker": "AAPL",
                "company_name": "Apple Inc.",
                "period": "Q1-2026",
                "report_type": "quarterly",
                "files": files,
            },
            format="multipart",
        )
        assert response.status_code == 201
        assert EarningsReport.objects.filter(user=user).count() == 1
        assert EarningsReportFile.objects.filter(report__user=user).count() == 3

        # Verify files on disk
        report = EarningsReport.objects.get(user=user)
        for rf in report.files.all():
            assert os.path.exists(rf.file_path), f"Expected file on disk: {rf.file_path}"

    def test_upload_no_files(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("nofiler")
        client = _auth_client(user)

        response = client.post(
            "/api/earnings/reports/",
            data={
                "ticker": "AAPL",
                "company_name": "Apple Inc.",
                "period": "Q1-2026",
                "report_type": "quarterly",
            },
            format="multipart",
        )
        assert response.status_code == 400

    def test_upload_invalid_extension(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("badext")
        client = _auth_client(user)

        f = _upload_file("malware.exe", b"binary", "application/octet-stream")
        response = client.post(
            "/api/earnings/reports/",
            data={
                "ticker": "AAPL",
                "company_name": "Apple Inc.",
                "period": "Q1-2026",
                "report_type": "quarterly",
                "files": [f],
            },
            format="multipart",
        )
        assert response.status_code == 400
        # No DB records or disk files should have been created
        assert EarningsReport.objects.filter(user=user).count() == 0

    def test_upload_file_too_large(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("toolarge")
        client = _auth_client(user)

        # Patch the size check instead of allocating 50 MB
        with patch("apps.earnings.views._MAX_FILE_SIZE_BYTES", 10):
            f = _upload_file("big.txt", b"x" * 20, "text/plain")
            response = client.post(
                "/api/earnings/reports/",
                data={
                    "ticker": "AAPL",
                    "company_name": "Apple Inc.",
                    "period": "Q1-2026",
                    "report_type": "quarterly",
                    "files": [f],
                },
                format="multipart",
            )
        assert response.status_code == 400

    def test_upload_unauthenticated(self):
        client = APIClient()
        response = client.post(
            "/api/earnings/reports/",
            data={
                "ticker": "AAPL",
                "company_name": "X",
                "period": "Q1",
                "report_type": "quarterly",
            },
            format="multipart",
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# Delete tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestDeleteReport:
    def _create_report_with_files(self, user, tmp_path):
        """Create an EarningsReport with one real file on disk."""
        report = EarningsReport.objects.create(
            user=user,
            ticker="AAPL",
            company_name="Apple Inc.",
            period="Q1-2026",
            report_type="quarterly",
        )
        file_path = tmp_path / "test_file.txt"
        file_path.write_text("content")
        EarningsReportFile.objects.create(
            report=report,
            file_name="test_file.txt",
            file_path=str(file_path),
            file_format="txt",
            file_size_kb=1,
        )
        return report, str(file_path)

    def test_delete_report_removes_all_files(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("deleter")
        client = _auth_client(user)
        report, file_path = self._create_report_with_files(user, tmp_path)

        response = client.delete(f"/api/earnings/reports/{report.id}/")
        assert response.status_code == 204
        assert not EarningsReport.objects.filter(pk=report.id).exists()
        assert not os.path.exists(file_path)

    def test_delete_other_user_report(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        owner = _make_user("owner")
        attacker = _make_user("attacker")
        report, _ = self._create_report_with_files(owner, tmp_path)

        client = _auth_client(attacker)
        response = client.delete(f"/api/earnings/reports/{report.id}/")
        assert response.status_code == 404
        assert EarningsReport.objects.filter(pk=report.id).exists()


# ---------------------------------------------------------------------------
# Analysis detail tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestAnalysisDetail:
    def test_analysis_detail_not_found_before_analyze(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("analyst")
        client = _auth_client(user)
        report = EarningsReport.objects.create(
            user=user,
            ticker="MSFT",
            company_name="Microsoft",
            period="Q2-2026",
            report_type="quarterly",
        )
        response = client.get(f"/api/earnings/reports/{report.id}/analysis/")
        assert response.status_code == 404

    def test_list_returns_only_own_reports(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user_a = _make_user("usera")
        user_b = _make_user("userb")

        EarningsReport.objects.create(
            user=user_a, ticker="AAPL", company_name="Apple", period="Q1", report_type="quarterly"
        )
        EarningsReport.objects.create(
            user=user_b,
            ticker="MSFT",
            company_name="Microsoft",
            period="Q1",
            report_type="quarterly",
        )

        client_a = _auth_client(user_a)
        response = client_a.get("/api/earnings/reports/")
        assert response.status_code == 200
        tickers = [r["ticker"] for r in response.json()]
        assert "AAPL" in tickers
        assert "MSFT" not in tickers


# ---------------------------------------------------------------------------
# Stream view tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestStreamView:
    def _make_report_with_analysis(self, user) -> tuple[EarningsReport, EarningsAnalysis]:
        report = EarningsReport.objects.create(
            user=user,
            ticker="AAPL",
            company_name="Apple",
            period="Q1-2026",
            report_type="quarterly",
        )
        analysis = EarningsAnalysis.objects.create(
            report=report,
            raw_text="Revenue $10B.",
        )
        return report, analysis

    def test_stream_requires_analyze_first(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("streamer")
        client = _auth_client(user)
        report = EarningsReport.objects.create(
            user=user, ticker="AAPL", company_name="Apple", period="Q1", report_type="quarterly"
        )
        response = client.get(f"/api/earnings/reports/{report.id}/stream/")
        assert response.status_code == 400

    def test_stream_returns_sse_content_type(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("sse_user")
        report, _ = self._make_report_with_analysis(user)
        client = _auth_client(user)

        def _fake_gen(*args, **kwargs):
            yield "data: Hello\n\n"
            yield "data: [DONE]\n\n"

        with patch(
            "apps.earnings.views.earnings_analysis_service.stream_earnings_analysis",
            side_effect=_fake_gen,
        ):
            response = client.get(f"/api/earnings/reports/{report.id}/stream/")

        assert response.status_code == 200
        assert "text/event-stream" in response.get("Content-Type", "")


# ---------------------------------------------------------------------------
# Chat view tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestChatView:
    def _make_report_with_analysis(self, user) -> tuple[EarningsReport, EarningsAnalysis]:
        report = EarningsReport.objects.create(
            user=user,
            ticker="AAPL",
            company_name="Apple",
            period="Q1-2026",
            report_type="quarterly",
        )
        analysis = EarningsAnalysis.objects.create(
            report=report,
            raw_text="Revenue $10B.",
            ai_summary="Strong quarter.",
            key_metrics={"revenue": {"value": "$10B"}},
            sentiment="bullish",
        )
        return report, analysis

    def test_chat_requires_analysis_to_exist(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("chat_no_analysis")
        report = EarningsReport.objects.create(
            user=user, ticker="AAPL", company_name="Apple", period="Q1", report_type="quarterly"
        )
        client = _auth_client(user)
        response = client.post(
            f"/api/earnings/reports/{report.id}/chat/",
            data={"message": "What drove revenue?"},
            format="json",
        )
        assert response.status_code == 400

    def test_chat_returns_sse_content_type(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("chat_sse")
        report, _ = self._make_report_with_analysis(user)
        client = _auth_client(user)

        async def _fake_chat(*args, **kwargs):
            yield "data: Great question\n\n"
            yield "data: [DONE]\n\n"

        with patch(
            "apps.earnings.views.earnings_analysis_service.stream_earnings_chat",
            side_effect=_fake_chat,
        ):
            response = client.post(
                f"/api/earnings/reports/{report.id}/chat/",
                data={"message": "What drove revenue?"},
                format="json",
            )

        assert response.status_code == 200
        assert "text/event-stream" in response.get("Content-Type", "")

    def test_chat_creates_session_on_first_message(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("chat_session")
        report, _ = self._make_report_with_analysis(user)
        client = _auth_client(user)

        async def _fake_chat(*args, **kwargs):
            yield "data: Answer\n\n"
            yield "data: [DONE]\n\n"

        with patch(
            "apps.earnings.views.earnings_analysis_service.stream_earnings_chat",
            side_effect=_fake_chat,
        ):
            response = client.post(
                f"/api/earnings/reports/{report.id}/chat/",
                data={"message": "Tell me about EPS."},
                format="json",
            )

        _collect_sse(response)
        assert EarningsChatSession.objects.filter(report=report, user=user).count() == 1

    def test_chat_saves_both_turns_to_db(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        user = _make_user("chat_save")
        report, _ = self._make_report_with_analysis(user)
        client = _auth_client(user)

        async def _fake_chat(*args, **kwargs):
            yield "data: The revenue grew\n\n"
            yield "data:  due to services.\n\n"
            yield "data: [DONE]\n\n"

        with patch(
            "apps.earnings.views.earnings_analysis_service.stream_earnings_chat",
            side_effect=_fake_chat,
        ):
            response = client.post(
                f"/api/earnings/reports/{report.id}/chat/",
                data={"message": "Why did revenue grow?"},
                format="json",
            )
            _collect_sse(response)

        session = EarningsChatSession.objects.get(report=report, user=user)
        messages = list(session.messages.order_by("created_at"))
        assert len(messages) == 2
        assert messages[0].role == "user"
        assert messages[0].content == "Why did revenue grow?"
        assert messages[1].role == "assistant"
        assert "revenue grew" in messages[1].content

    def test_chat_isolation_between_users(self, tmp_path, settings):
        settings.BASE_DIR = tmp_path
        owner = _make_user("chat_owner")
        attacker = _make_user("chat_attacker")
        report, _ = self._make_report_with_analysis(owner)

        client_b = _auth_client(attacker)
        response = client_b.post(
            f"/api/earnings/reports/{report.id}/chat/",
            data={"message": "Steal data."},
            format="json",
        )
        assert response.status_code in (400, 404)
