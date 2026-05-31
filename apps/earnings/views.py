"""
views.py — DRF views for apps.earnings (Earnings Analyzer).

Endpoints:
  GET, POST   /api/earnings/reports/                        — list / upload
  GET, DELETE /api/earnings/reports/<pk>/                   — detail / delete
  POST        /api/earnings/reports/<pk>/analyze/           — trigger extraction
  GET         /api/earnings/reports/<pk>/stream/            — SSE analysis stream
  GET         /api/earnings/reports/<pk>/analysis/          — saved analysis
  POST        /api/earnings/reports/<pk>/chat/              — SSE chat turn
  GET         /api/earnings/reports/<pk>/sessions/          — list sessions
  GET, DELETE /api/earnings/sessions/<session_id>/          — session detail / delete

All views require IsAuthenticated. Querysets are always filtered by request.user.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from pathlib import Path
from typing import Any

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.earnings.models import (
    EarningsAnalysis,
    EarningsChatMessage,
    EarningsChatSession,
    EarningsReport,
    EarningsReportFile,
)
from apps.earnings.serializers import (
    EarningsChatRequestSerializer,
    EarningsChatSessionSerializer,
    EarningsReportCreateSerializer,
    EarningsReportSerializer,
)
from services import cross_chat_context_service, earnings_analysis_service, earnings_parser_service

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_FILES = 10
_MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB

_ALLOWED_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".csv", ".docx", ".txt"}

_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".pdf": "pdf",
    ".xlsx": "xlsx",
    ".xls": "xlsx",
    ".csv": "csv",
    ".docx": "docx",
    ".txt": "txt",
}

_ALLOWED_MIME_PREFIXES = (
    "application/pdf",
    "application/vnd.openxmlformats-officedocument",
    "application/vnd.ms-excel",
    "text/csv",
    "text/plain",
)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _validate_file(file: Any) -> None:
    """Validate a single uploaded file: MIME type, extension, and size.

    Args:
        file: Django InMemoryUploadedFile / TemporaryUploadedFile instance.

    Raises:
        ValidationError: If the file fails any check.
    """
    ext = Path(file.name).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"File {file.name!r}: extension {ext!r} is not allowed. "
            f"Accepted: {', '.join(sorted(_ALLOWED_EXTENSIONS))}"
        )

    content_type: str = getattr(file, "content_type", "") or ""
    mime_ok = any(content_type.startswith(prefix) for prefix in _ALLOWED_MIME_PREFIXES)
    # Some browsers send generic MIME for xlsx — be lenient if extension is valid.
    if not mime_ok and content_type not in ("application/octet-stream", ""):
        raise ValidationError(f"File {file.name!r}: MIME type {content_type!r} is not allowed.")

    # Extension/MIME mismatch detection (strict only when MIME is specific)
    if content_type.startswith("application/pdf") and ext != ".pdf":
        raise ValidationError(f"File {file.name!r}: MIME type says PDF but extension is {ext!r}.")
    if content_type.startswith("text/csv") and ext not in (".csv", ".txt"):
        raise ValidationError(f"File {file.name!r}: MIME type says CSV but extension is {ext!r}.")

    if file.size > _MAX_FILE_SIZE_BYTES:
        size_mb = file.size / (1024 * 1024)
        raise ValidationError(f"File {file.name!r}: size {size_mb:.1f} MB exceeds the 50 MB limit.")


def _save_uploaded_file(user_id: int, file: Any) -> tuple[str, str]:
    """Persist a single uploaded file to disk under earnings_reports/<user_id>/.

    The filename is sanitised: a uuid4 prefix is prepended and special
    characters are replaced with underscores.

    Args:
        user_id (int): Authenticated user primary key.
        file: Django InMemoryUploadedFile / TemporaryUploadedFile instance.

    Returns:
        tuple[str, str]: (absolute_file_path, safe_file_name)
    """
    base_dir = Path(settings.BASE_DIR) / "earnings_reports" / str(user_id)
    base_dir.mkdir(parents=True, exist_ok=True)

    safe_name = re.sub(r"[^\w.\-]", "_", file.name)
    unique_name = f"{uuid.uuid4().hex}_{safe_name}"
    dest_path = base_dir / unique_name

    with open(dest_path, "wb") as fh:
        for chunk in file.chunks():
            fh.write(chunk)

    return str(dest_path), safe_name


def _sse_response(generator) -> StreamingHttpResponse:
    """Wrap a generator in an SSE StreamingHttpResponse.

    Args:
        generator: Generator yielding SSE-formatted strings.

    Returns:
        StreamingHttpResponse: With correct Content-Type and no-cache headers.
    """
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


def _jwt_user_from_request(request):
    """Extract and validate the JWT user from a raw Django request.

    Args:
        request: Django HttpRequest.

    Returns:
        tuple[user | None, str | None]: (user, error_message).
    """
    try:
        auth = JWTAuthentication()
        result = auth.authenticate(request)
        if result is None:
            return None, "Authentication credentials were not provided."
        user, _ = result
        return user, None
    except Exception as exc:
        return None, str(exc)


# ---------------------------------------------------------------------------
# REST views
# ---------------------------------------------------------------------------


class EarningsReportListCreateView(APIView):
    """GET /api/earnings/reports/  — list user's reports.
    POST /api/earnings/reports/  — upload new report with one or more files.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request: Request) -> Response:
        """Return all reports belonging to the authenticated user."""
        reports = EarningsReport.objects.filter(user=request.user).prefetch_related(
            "files", "analysis"
        )
        serializer = EarningsReportSerializer(reports, many=True)
        return Response(serializer.data)

    def post(self, request: Request) -> Response:
        """Create a new EarningsReport and save all uploaded files to disk."""
        # Validate report metadata
        meta_serializer = EarningsReportCreateSerializer(data=request.data)
        meta_serializer.is_valid(raise_exception=True)

        # Validate file count
        files = request.FILES.getlist("files")
        if not files:
            raise ValidationError("At least one file is required.")
        if len(files) > _MAX_FILES:
            raise ValidationError(f"Maximum {_MAX_FILES} files per upload.")

        # Validate each file before writing anything
        for f in files:
            _validate_file(f)

        # Create report
        report = EarningsReport.objects.create(
            user=request.user,
            **meta_serializer.validated_data,
            status=EarningsReport.PENDING,
        )

        # Save files to disk and create DB records
        for f in files:
            ext = Path(f.name).suffix.lower()
            file_format = _EXTENSION_TO_FORMAT.get(ext, "txt")
            file_path, safe_name = _save_uploaded_file(request.user.pk, f)
            EarningsReportFile.objects.create(
                report=report,
                file_name=safe_name,
                file_path=file_path,
                file_format=file_format,
                file_size_kb=max(1, f.size // 1024),
            )

        report.refresh_from_db()
        serializer = EarningsReportSerializer(report)
        return Response(serializer.data, status=201)


class EarningsReportDetailView(APIView):
    """GET /api/earnings/reports/<pk>/  — retrieve a report.
    DELETE /api/earnings/reports/<pk>/  — delete report + files from disk.
    """

    permission_classes = [IsAuthenticated]

    def _get_report(self, pk: int, user) -> EarningsReport:
        try:
            return EarningsReport.objects.prefetch_related("files", "analysis").get(
                pk=pk, user=user
            )
        except EarningsReport.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Report not found.") from err

    def get(self, request: Request, pk: int) -> Response:
        """Return a single report."""
        report = self._get_report(pk, request.user)
        return Response(EarningsReportSerializer(report).data)

    def delete(self, request: Request, pk: int) -> Response:
        """Delete report and all associated files from disk."""
        report = self._get_report(pk, request.user)
        for report_file in report.files.all():
            if os.path.exists(report_file.file_path):
                try:
                    os.remove(report_file.file_path)
                except OSError as exc:
                    logger.warning("Could not delete file %s: %s", report_file.file_path, exc)
        report.delete()
        return Response(status=204)


class EarningsAnalyzeView(APIView):
    """POST /api/earnings/reports/<pk>/analyze/ — trigger text extraction.

    Reads all uploaded files, merges them into raw_text, and stores an
    EarningsAnalysis record with status="processing". The actual Claude
    streaming is triggered separately via EarningsStreamView.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request, pk: int) -> Response:
        """Merge uploaded files and create/update EarningsAnalysis."""
        try:
            report = EarningsReport.objects.prefetch_related("files").get(pk=pk, user=request.user)
        except EarningsReport.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Report not found.") from err

        report_files = list(report.files.order_by("uploaded_at"))
        if not report_files:
            raise ValidationError("No files attached to this report.")

        files = [(rf.file_path, rf.file_format) for rf in report_files]
        raw_text = earnings_parser_service.merge_texts(files)

        EarningsAnalysis.objects.update_or_create(
            report=report,
            defaults={
                "raw_text": raw_text,
                "ai_summary": "",
                "key_metrics": {},
                "sentiment": EarningsAnalysis.UNKNOWN,
            },
        )
        report.status = EarningsReport.PROCESSING
        report.save(update_fields=["status"])

        return Response({"status": "started"})


class EarningsAnalysisDetailView(APIView):
    """GET /api/earnings/reports/<pk>/analysis/ — return saved analysis."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, pk: int) -> Response:
        """Return the EarningsAnalysis for this report."""
        try:
            report = EarningsReport.objects.get(pk=pk, user=request.user)
        except EarningsReport.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Report not found.") from err

        try:
            analysis = report.analysis
        except EarningsAnalysis.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Analysis has not been run yet.") from err

        from apps.earnings.serializers import EarningsAnalysisSerializer

        return Response(EarningsAnalysisSerializer(analysis).data)


# ---------------------------------------------------------------------------
# SSE views — Django async Views (not DRF APIView)
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class EarningsStreamView(View):
    """GET /api/earnings/reports/<pk>/stream/ — SSE initial analysis stream.

    After the stream completes, parses key_metrics and sentiment from the
    accumulated text and updates the EarningsAnalysis record.
    """

    async def get(self, request, pk: int):
        """Stream Claude analysis and persist results on completion."""
        user, error = await sync_to_async(_jwt_user_from_request)(request)
        if error:
            return JsonResponse({"detail": error}, status=401)

        try:
            report = await sync_to_async(
                lambda: EarningsReport.objects.select_related("analysis").get(pk=pk, user=user)
            )()
        except EarningsReport.DoesNotExist:
            return JsonResponse({"detail": "Report not found."}, status=404)

        try:
            analysis = await sync_to_async(lambda: report.analysis)()
        except EarningsAnalysis.DoesNotExist:
            return JsonResponse(
                {"detail": "Run /analyze/ first to extract report text."}, status=400
            )

        locale: str = request.GET.get("locale", "en")
        if locale not in ("en", "pl"):
            locale = "en"

        extended_thinking: bool = request.GET.get("extended_thinking", "") in ("1", "true", "yes")

        async def event_stream():
            accumulated = []
            token_usage: dict = {}
            try:
                gen = earnings_analysis_service.stream_earnings_analysis(
                    raw_text=analysis.raw_text,
                    ticker=report.ticker,
                    company_name=report.company_name,
                    period=report.period,
                    report_type=report.report_type,
                    locale=locale,
                    extended_thinking=extended_thinking,
                )
                async for chunk in gen:
                    if chunk.startswith("event: usage\n"):
                        # Parse token usage — do NOT forward to client
                        data_line = chunk.split("data: ", 1)[-1].strip()
                        try:
                            import json as _json_usage

                            token_usage = _json_usage.loads(data_line)
                        except Exception:
                            pass
                        continue
                    accumulated.append(chunk)
                    yield chunk
            except Exception as exc:
                logger.exception("Earnings stream error for report %d: %s", pk, exc)
                yield f"data: [ERROR] {exc}\n\n"
                return

            # Persist results after stream completes
            full_text = "".join(
                chunk.removeprefix("data: ").removesuffix("\n\n")
                for chunk in accumulated
                if chunk not in ("data: [DONE]\n\n",)
            )
            key_metrics = earnings_analysis_service.parse_key_metrics(full_text)
            sentiment = earnings_analysis_service.parse_sentiment(full_text)

            from django.utils import timezone as _tz

            await sync_to_async(EarningsAnalysis.objects.filter(pk=analysis.pk).update)(
                ai_summary=full_text,
                key_metrics=key_metrics,
                sentiment=sentiment,
                token_usage=token_usage,
                # QuerySet.update() bypasses auto_now=True — set explicitly so
                # cross_chat_context_service can find this record by updated_at.
                updated_at=_tz.now(),
            )
            await sync_to_async(EarningsReport.objects.filter(pk=report.pk).update)(
                status=EarningsReport.DONE
            )
            await sync_to_async(EarningsReport.objects.filter(pk=report.pk).update)(
                status=EarningsReport.DONE
            )

        response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


@method_decorator(csrf_exempt, name="dispatch")
class EarningsChatCreateView(View):
    """POST /api/earnings/reports/<pk>/chat/ — SSE follow-up chat turn.

    Requires an existing EarningsAnalysis for the report.
    Reuses the latest EarningsChatSession or creates a new one.
    Saves both user and assistant messages to the DB after streaming.
    """

    async def post(self, request, pk: int):
        """Handle a chat message and stream Claude's reply."""
        user, error = await sync_to_async(_jwt_user_from_request)(request)
        if error:
            return JsonResponse({"detail": error}, status=401)

        # Parse request body
        import json as _json

        try:
            body = _json.loads(request.body)
        except _json.JSONDecodeError:
            return JsonResponse({"detail": "Invalid JSON body."}, status=400)

        chat_serializer = EarningsChatRequestSerializer(data=body)
        if not chat_serializer.is_valid():
            return JsonResponse(chat_serializer.errors, status=400)

        user_message_text: str = chat_serializer.validated_data["message"]
        locale: str = body.get("locale", "en")
        if locale not in ("en", "pl"):
            locale = "en"
        # Optional inline file attachments (base64-encoded, not persisted)
        raw_files = body.get("files", [])
        chat_files: list[dict] = [
            f
            for f in raw_files
            if isinstance(f, dict)
            and isinstance(f.get("media_type"), str)
            and isinstance(f.get("data"), str)
        ][:5]  # cap at 5 attachments per message

        # Load report
        try:
            report = await sync_to_async(
                lambda: EarningsReport.objects.select_related("analysis").get(pk=pk, user=user)
            )()
        except EarningsReport.DoesNotExist:
            return JsonResponse({"detail": "Report not found."}, status=404)

        # Require existing analysis
        try:
            analysis = await sync_to_async(lambda: report.analysis)()
        except EarningsAnalysis.DoesNotExist:
            return JsonResponse(
                {"detail": "Run the analysis first to enable discussion."}, status=400
            )

        if not analysis.ai_summary:
            return JsonResponse(
                {"detail": "Run the analysis first to enable discussion."}, status=400
            )

        # Get or create session (reuse latest)
        session = await sync_to_async(
            lambda: EarningsChatSession.objects.filter(report=report, user=user).first()
        )()
        if session is None:
            session = await sync_to_async(EarningsChatSession.objects.create)(
                report=report, user=user
            )

        # Save user message
        await sync_to_async(EarningsChatMessage.objects.create)(
            session=session,
            role=EarningsChatMessage.USER,
            content=user_message_text,
        )

        # Build message history (last 40 turns, excluding just-saved user msg)
        all_messages = await sync_to_async(
            lambda: list(
                EarningsChatMessage.objects.filter(session=session)
                .order_by("created_at")
                .values("role", "content")
            )
        )()
        # Drop the last entry (the user message we just inserted)
        history_qs = all_messages[:-1] if all_messages else []
        message_history = [{"role": m["role"], "content": m["content"]} for m in history_qs[-40:]]

        # Fetch cross-domain context from other chat domains
        cross_snippets = await cross_chat_context_service.get_cross_context_for_user(
            user_id=user.id,
            exclude_domain="earnings",
        )
        cross_context_str = cross_chat_context_service.format_cross_context_section(cross_snippets)

        async def event_stream():
            accumulated_chunks: list[str] = []
            try:
                gen = earnings_analysis_service.stream_earnings_chat(
                    raw_text=analysis.raw_text,
                    ticker=report.ticker,
                    company_name=report.company_name,
                    period=report.period,
                    report_type=report.report_type,
                    ai_summary=analysis.ai_summary,
                    key_metrics=analysis.key_metrics,
                    message_history=message_history,
                    user_message=user_message_text,
                    locale=locale,
                    files=chat_files if chat_files else None,
                    cross_context=cross_context_str,
                )
                async for chunk in gen:
                    accumulated_chunks.append(chunk)
                    yield chunk
            except Exception as exc:
                logger.exception("Earnings chat stream error for report %d: %s", pk, exc)
                yield f"data: [ERROR] {exc}\n\n"
                return

            # Persist assistant reply
            assistant_text = "".join(
                chunk.removeprefix("data: ").removesuffix("\n\n")
                for chunk in accumulated_chunks
                if chunk not in ("data: [DONE]\n\n",)
            )
            await sync_to_async(EarningsChatMessage.objects.create)(
                session=session,
                role=EarningsChatMessage.ASSISTANT,
                content=assistant_text,
            )

            # Generate and persist session summary (fire-and-forget)
            try:
                all_msgs_for_summary = await sync_to_async(
                    lambda: list(
                        EarningsChatMessage.objects.filter(session=session)
                        .order_by("created_at")
                        .values("role", "content")[:100]
                    )
                )()
                msgs_dicts = [
                    {"role": m["role"], "content": m["content"]} for m in all_msgs_for_summary
                ]
                # Prepend the initial structured analysis so Haiku can summarise
                # the full picture — not just the follow-up chat.
                analysis_prefix = (
                    f"ASSISTANT: [Initial structured earnings analysis]\n"
                    f"{analysis.ai_summary[:3000]}\n\n"
                )
                transcript = analysis_prefix + cross_chat_context_service.build_transcript(
                    msgs_dicts
                )
                summary = await cross_chat_context_service.generate_session_summary(
                    domain="earnings",
                    transcript=transcript,
                    ticker=report.ticker,
                )
                if summary:
                    from django.utils import timezone as dj_tz

                    await sync_to_async(EarningsChatSession.objects.filter(pk=session.pk).update)(
                        summary=summary, summary_updated_at=dj_tz.now()
                    )
            except Exception as summary_exc:
                logger.warning("Earnings summary generation skipped: %s", summary_exc)

        response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


# ---------------------------------------------------------------------------
# Chat session views
# ---------------------------------------------------------------------------


class EarningsChatSessionListView(APIView):
    """GET /api/earnings/reports/<pk>/sessions/ — list sessions for a report."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, pk: int) -> Response:
        """Return all chat sessions for this report."""
        try:
            report = EarningsReport.objects.get(pk=pk, user=request.user)
        except EarningsReport.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Report not found.") from err

        sessions = EarningsChatSession.objects.filter(
            report=report, user=request.user
        ).prefetch_related("messages")
        serializer = EarningsChatSessionSerializer(sessions, many=True)
        return Response(serializer.data)


class EarningsChatSessionDetailView(APIView):
    """GET /api/earnings/sessions/<session_id>/ — session detail + messages.
    DELETE /api/earnings/sessions/<session_id>/ — delete session.
    """

    permission_classes = [IsAuthenticated]

    def _get_session(self, session_id: int, user) -> EarningsChatSession:
        try:
            return EarningsChatSession.objects.prefetch_related("messages").get(
                pk=session_id, user=user
            )
        except EarningsChatSession.DoesNotExist as err:
            from rest_framework.exceptions import NotFound

            raise NotFound("Session not found.") from err

    def get(self, request: Request, session_id: int) -> Response:
        """Return session with full message history."""
        session = self._get_session(session_id, request.user)
        return Response(EarningsChatSessionSerializer(session).data)

    def delete(self, request: Request, session_id: int) -> Response:
        """Delete session and all its messages."""
        session = self._get_session(session_id, request.user)
        session.delete()
        return Response(status=204)
