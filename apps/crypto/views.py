"""
views.py — Async Django views for apps.crypto (RWA tokenization assistant).

Endpoints:
  GET    /api/crypto/market-context/           — live RWA market data (JSON)
  GET    /api/crypto/sessions/                 — list user sessions
  POST   /api/crypto/sessions/                 — create new session
  GET    /api/crypto/sessions/<pk>/            — session detail + messages
  DELETE /api/crypto/sessions/<pk>/            — delete session
  POST   /api/crypto/sessions/<pk>/chat/       — SSE chat stream
  POST   /api/crypto/sessions/<pk>/upload/     — upload document into session

All views are JWT-protected. SSE views use Django async View subclasses.
REST views use DRF APIView.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.crypto.models import CryptoMessage, CryptoSession, CryptoSessionFile
from apps.crypto.serializers import (
    CryptoChatRequestSerializer,
    CryptoSessionDetailSerializer,
    CryptoSessionSerializer,
)
from services import (
    cross_chat_context_service,
    crypto_assistant_service,
    crypto_data_service,
    earnings_parser_service,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB
_ALLOWED_EXTENSIONS = {".pdf", ".txt", ".docx", ".md"}
_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".pdf": "pdf",
    ".txt": "txt",
    ".docx": "docx",
    ".md": "md",
}

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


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


def _sse_response(generator) -> StreamingHttpResponse:
    """Wrap an async generator in an SSE StreamingHttpResponse.

    Args:
        generator: Async generator yielding SSE-formatted strings.

    Returns:
        StreamingHttpResponse: With correct Content-Type and no-cache headers.
    """
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


# ---------------------------------------------------------------------------
# Market context endpoint — GET /api/crypto/market-context/
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class CryptoMarketContextView(View):
    """GET /api/crypto/market-context/ — fetch live RWA market data.

    Returns JSON with token prices (CoinGecko), RWA protocol TVL (DefiLlama),
    and the Fear & Greed Index (Alternative.me). JWT-protected.
    """

    async def get(self, request) -> JsonResponse:
        """Return live RWA market snapshot."""
        _user, error = await sync_to_async(_jwt_user_from_request)(request)
        if error:
            return JsonResponse({"detail": error}, status=401)

        try:
            context = await crypto_data_service.fetch_rwa_market_context()
        except Exception as exc:
            logger.exception("Failed to fetch RWA market context: %s", exc)
            return JsonResponse({"detail": "Failed to fetch market data."}, status=502)

        return JsonResponse(context)


# ---------------------------------------------------------------------------
# Session list / create — GET, POST /api/crypto/sessions/
# ---------------------------------------------------------------------------


class CryptoSessionListCreateView(APIView):
    """GET  /api/crypto/sessions/ — list user sessions (newest first).
    POST /api/crypto/sessions/ — create a new session with live market snapshot.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Return all sessions for the authenticated user."""
        sessions = CryptoSession.objects.filter(user=request.user)
        return Response(CryptoSessionSerializer(sessions, many=True).data)

    def post(self, request: Request) -> Response:
        """Create a new session. Fetches live market context synchronously.

        The title field is left empty at creation and will be set by the
        chat view on the first assistant reply.
        """
        import asyncio

        try:
            context = asyncio.run(crypto_data_service.fetch_rwa_market_context())
        except Exception as exc:
            logger.warning("Market context fetch failed at session creation: %s", exc)
            context = {}

        session = CryptoSession.objects.create(
            user=request.user,
            title="New session",
            market_snapshot=context,
        )
        return Response(CryptoSessionSerializer(session).data, status=201)


# ---------------------------------------------------------------------------
# Session detail / delete — GET, DELETE /api/crypto/sessions/<pk>/
# ---------------------------------------------------------------------------


class CryptoSessionDetailView(APIView):
    """GET    /api/crypto/sessions/<pk>/ — session detail with messages.
    DELETE /api/crypto/sessions/<pk>/ — delete session and all messages.
    """

    permission_classes = [IsAuthenticated]

    def _get_session(self, pk: int, user) -> CryptoSession | None:
        """Fetch session owned by this user or return None."""
        try:
            return CryptoSession.objects.prefetch_related("messages").get(pk=pk, user=user)
        except CryptoSession.DoesNotExist:
            return None

    def get(self, request: Request, pk: int) -> Response:
        """Return session detail with all messages."""
        session = self._get_session(pk, request.user)
        if session is None:
            return Response({"detail": "Session not found."}, status=404)
        return Response(CryptoSessionDetailSerializer(session).data)

    def delete(self, request: Request, pk: int) -> Response:
        """Delete session and all associated messages."""
        session = self._get_session(pk, request.user)
        if session is None:
            return Response({"detail": "Session not found."}, status=404)
        session.delete()
        return Response(status=204)


# ---------------------------------------------------------------------------
# Chat stream — POST /api/crypto/sessions/<pk>/chat/
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class CryptoChatView(View):
    """POST /api/crypto/sessions/<pk>/chat/ — SSE stream Claude reply.

    JWT-protected. Saves user message before streaming, persists assistant
    message after the stream completes.

    Request body (JSON):
        message (str):  User message (1–24000 chars).
        model (str):    'sonnet' (default) or 'opus'.
        locale (str):   'en' (default) or 'pl'.

    SSE events:
        data: <chunk>\\n\\n  — text delta from the model stream.
        data: [DONE]\\n\\n   — stream completed successfully.
        data: [ERROR] ...\\n\\n — error description.
    """

    async def post(self, request, pk: int) -> StreamingHttpResponse:
        """Handle a chat turn and stream Claude's reply."""
        user, error = await sync_to_async(_jwt_user_from_request)(request)
        if error:

            async def _auth_err():
                yield f"data: [ERROR] {error}\n\n"

            return _sse_response(_auth_err())

        # Parse body
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        chat_serializer = CryptoChatRequestSerializer(data=body)
        if not chat_serializer.is_valid():
            errors = json.dumps(chat_serializer.errors)

            async def _val_err():
                yield f"data: [ERROR] {errors}\n\n"

            return _sse_response(_val_err())

        validated = chat_serializer.validated_data  # type: ignore[assignment]
        user_message: str = validated["message"]
        model_key: str = validated["model"]
        locale: str = validated["locale"]

        # Load session
        try:
            session = await sync_to_async(lambda: CryptoSession.objects.get(pk=pk, user=user))()
        except CryptoSession.DoesNotExist:

            async def _not_found():
                yield "data: [ERROR] Session not found.\n\n"

            return _sse_response(_not_found())

        # Persist user message
        await sync_to_async(CryptoMessage.objects.create)(
            session=session,
            role=CryptoMessage.ROLE_USER,
            content=user_message,
        )

        # Build message history (last 50 turns, excluding just-saved user msg)
        all_messages = await sync_to_async(
            lambda: list(
                CryptoMessage.objects.filter(session=session)
                .order_by("created_at")
                .values("role", "content")
            )
        )()
        history_qs = all_messages[:-1] if all_messages else []
        message_history = [{"role": m["role"], "content": m["content"]} for m in history_qs[-50:]]

        # Build market context block from stored snapshot
        snapshot = session.market_snapshot or {}
        market_context_block = crypto_data_service.build_market_context_block(snapshot, [])

        # Fetch cross-domain context from other chat domains
        cross_snippets = await cross_chat_context_service.get_cross_context_for_user(
            user_id=user.id,
            exclude_domain="crypto",
        )
        cross_context_str = cross_chat_context_service.format_cross_context_section(cross_snippets)

        # Resolve model ID for DB storage
        model_id = crypto_assistant_service.MODELS.get(model_key, "claude-sonnet-4-6")

        async def event_stream():
            accumulated: list[str] = []
            try:
                async for chunk in crypto_assistant_service.stream_crypto_chat(
                    user_message=user_message,
                    message_history=message_history,
                    market_context_block=market_context_block,
                    model=model_key,
                    locale=locale,
                    cross_context=cross_context_str,
                ):
                    accumulated.append(chunk)
                    yield f"data: {chunk}\n\n"

                yield "data: [DONE]\n\n"

            except Exception as exc:
                logger.exception("Crypto chat stream error for session %d: %s", pk, exc)
                yield f"data: [ERROR] {exc}\n\n"
                return

            # Persist assistant reply
            assistant_text = "".join(accumulated)
            await sync_to_async(CryptoMessage.objects.create)(
                session=session,
                role=CryptoMessage.ROLE_ASSISTANT,
                content=assistant_text,
                model_used=model_id,
            )

            # Auto-title: set from first user message if still default
            if session.title == "New session":
                new_title = user_message[:80].strip()
                await sync_to_async(CryptoSession.objects.filter(pk=session.pk).update)(
                    title=new_title
                )

            # Generate and persist session summary (fire-and-forget)
            try:
                all_msgs = await sync_to_async(
                    lambda: list(
                        CryptoMessage.objects.filter(session=session)
                        .order_by("created_at")
                        .values("role", "content")[:100]
                    )
                )()
                msgs_dicts = [{"role": m["role"], "content": m["content"]} for m in all_msgs]
                transcript = cross_chat_context_service.build_transcript(msgs_dicts)
                summary = await cross_chat_context_service.generate_session_summary(
                    domain="crypto",
                    transcript=transcript,
                )
                if summary:
                    from django.utils import timezone as dj_tz

                    await sync_to_async(CryptoSession.objects.filter(pk=session.pk).update)(
                        summary=summary, summary_updated_at=dj_tz.now()
                    )
            except Exception as summary_exc:
                logger.warning("Crypto summary generation skipped: %s", summary_exc)

        return _sse_response(event_stream())


# ---------------------------------------------------------------------------
# File upload — POST /api/crypto/sessions/<pk>/upload/
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class CryptoFileUploadView(APIView):
    """POST /api/crypto/sessions/<pk>/upload/ — upload document into session.

    Accepts PDF, TXT, DOCX, MD. Extracts text via
    ``earnings_parser_service.extract_text()`` and injects it as a user
    message prefixed with ``=== DOCUMENT: filename ===``.

    Returns JSON with the created CryptoMessage id.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request: Request, pk: int) -> Response:
        """Handle document upload, extract text, inject as user message."""
        try:
            session = CryptoSession.objects.get(pk=pk, user=request.user)
        except CryptoSession.DoesNotExist:
            return Response({"detail": "Session not found."}, status=404)

        file = request.FILES.get("file")
        if file is None:
            return Response({"detail": "No file provided. Use 'file' form field."}, status=400)

        ext = Path(file.name).suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            return Response(
                {
                    "detail": (
                        f"Extension {ext!r} is not allowed. "
                        f"Accepted: {', '.join(sorted(_ALLOWED_EXTENSIONS))}"
                    )
                },
                status=400,
            )

        if file.size > _MAX_FILE_SIZE_BYTES:
            size_mb = file.size / (1024 * 1024)
            return Response(
                {"detail": f"File size {size_mb:.1f} MB exceeds the 20 MB limit."},
                status=400,
            )

        # Save to disk
        base_dir = Path(settings.BASE_DIR) / "crypto_uploads" / str(request.user.pk)
        base_dir.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^\w.\-]", "_", file.name)
        unique_name = f"{uuid.uuid4().hex}_{safe_name}"
        dest_path = base_dir / unique_name

        with open(dest_path, "wb") as fh:
            for chunk in file.chunks():
                fh.write(chunk)

        file_format = _EXTENSION_TO_FORMAT[ext]
        file_size_kb = max(1, file.size // 1024)

        # Extract text
        try:
            raw_text = earnings_parser_service.extract_text(str(dest_path), file_format)
        except Exception as exc:
            logger.exception("Text extraction failed for %s: %s", file.name, exc)
            return Response({"detail": f"Could not extract text from the file: {exc}"}, status=422)

        # Save file record
        CryptoSessionFile.objects.create(
            session=session,
            file_name=safe_name,
            file_path=str(dest_path),
            file_format=file_format,
            file_size_kb=file_size_kb,
        )

        # Inject extracted text as user message
        document_message = f"=== DOCUMENT: {safe_name} ===\n\n{raw_text}"
        msg = CryptoMessage.objects.create(
            session=session,
            role=CryptoMessage.ROLE_USER,
            content=document_message,
        )

        return Response(
            {
                "message_id": msg.pk,
                "file_name": safe_name,
                "chars_extracted": len(raw_text),
            },
            status=201,
        )
