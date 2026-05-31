"""
views.py — Views for apps.assistant (AI portfolio assistant).

Endpoints:
  POST   /api/assistant/chat              — SSE stream, JWT-protected
  GET    /api/assistant/sessions          — list user sessions
  GET    /api/assistant/sessions/<id>     — session detail + messages
  DELETE /api/assistant/sessions/<id>     — delete session
  GET    /api/assistant/portfolio         — list positions
  POST   /api/assistant/portfolio         — create position
  PATCH  /api/assistant/portfolio/<id>    — update position
  DELETE /api/assistant/portfolio/<id>    — delete position

All views use Django async View (not DRF APIView) for the SSE endpoint,
and DRF APIView for the CRUD endpoints — matching the existing pattern in apps/.

Rate limiting for the chat stream endpoint: max 20 requests per hour per user,
enforced via a simple in-memory counter (adequate for single-process dev/prod).
For multi-process deployments, replace with a Redis-backed solution.
"""

from __future__ import annotations

import json
import logging
import time
from collections import defaultdict

from asgiref.sync import sync_to_async
from django.http import StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.assistant.models import ChatMessage, ChatSession, PortfolioOptionLeg, PortfolioPosition
from apps.assistant.serializers import (
    ChatMessageRatingSerializer,
    ChatRequestSerializer,
    ChatSessionDetailSerializer,
    ChatSessionSerializer,
    PortfolioOptionLegSerializer,
    PortfolioPositionSerializer,
)
from services import cross_chat_context_service, portfolio_assistant_service

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Rate limiting — 20 chat requests per user per hour (in-memory)
# ---------------------------------------------------------------------------

# {user_id: [(timestamp, ...), ...]}
_rate_limit_store: dict[int, list[float]] = defaultdict(list)
_RATE_LIMIT_MAX = 20
_RATE_LIMIT_WINDOW = 3600  # seconds


def _check_rate_limit(user_id: int) -> bool:
    """Returns True if the request is allowed, False if rate limit exceeded.

    Slides a 1-hour window and keeps only timestamps within the window.

    Args:
        user_id (int): Authenticated user primary key.

    Returns:
        bool: True if under limit, False if over limit.
    """
    now = time.monotonic()
    cutoff = now - _RATE_LIMIT_WINDOW
    timestamps = _rate_limit_store[user_id]
    # Remove expired timestamps
    _rate_limit_store[user_id] = [t for t in timestamps if t > cutoff]
    if len(_rate_limit_store[user_id]) >= _RATE_LIMIT_MAX:
        return False
    _rate_limit_store[user_id].append(now)
    return True


# ---------------------------------------------------------------------------
# SSE helpers
# ---------------------------------------------------------------------------


def _sse_response(generator) -> StreamingHttpResponse:
    """Wraps an async generator in an SSE StreamingHttpResponse.

    Args:
        generator: Async generator yielding SSE-formatted strings.

    Returns:
        StreamingHttpResponse: With correct Content-Type and no-cache headers.
    """
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


def _jwt_user_from_request(request):
    """Extracts and validates the JWT user from the request.

    Args:
        request: Django request.

    Returns:
        tuple[user | None, str | None]: (user, error_message).
            On success: (user, None). On failure: (None, error_message).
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
# Chat stream endpoint — POST /api/assistant/chat
# ---------------------------------------------------------------------------


@method_decorator(csrf_exempt, name="dispatch")
class ChatStreamView(View):
    """POST /api/assistant/chat — streams Claude response via SSE.

    JWT-protected. Rate-limited to 20 requests per hour per user.

    Request body (JSON):
        message (str):      The user's question (max 24000 chars).
        session_id (int?):  Existing session ID to continue. If None, a new
                            session is created.
        model (str):        'sonnet' (default) or 'opus'.
        locale (str):       'en' (default) or 'pl'.

    SSE events:
        chunk  → JSON-encoded text delta from the model stream.
        done   → {"session_id": int} — stream completed.
        error  → plain-text error message.
    """

    async def post(self, request) -> StreamingHttpResponse:
        """Handle SSE chat stream request."""
        # ── Auth (manual JWT — View is not DRF-aware) ──────────────────────
        # sync_to_async: JWTAuthentication.authenticate() does sync ORM internally;
        # calling it directly from async context raises SynchronousOnlyOperation.
        user, auth_error = await sync_to_async(_jwt_user_from_request)(request)
        if user is None:

            async def _auth_err():
                yield f"event: error\ndata: {auth_error}\n\n"

            return _sse_response(_auth_err())

        # ── Rate limit ───────────────────────────────────────────────────────
        if not _check_rate_limit(user.id):

            async def _rate_err():
                yield "event: error\ndata: Rate limit exceeded (20 requests/hour). Please wait.\n\n"

            return _sse_response(_rate_err())

        # ── Parse & validate body ────────────────────────────────────────────
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        serializer = ChatRequestSerializer(data=body)
        if not serializer.is_valid():
            errors = json.dumps(serializer.errors)

            async def _val_err():
                yield f"event: error\ndata: {errors}\n\n"

            return _sse_response(_val_err())

        data: dict = serializer.validated_data  # type: ignore[assignment]
        message: str = data["message"]
        session_id: int | None = data["session_id"]
        model_key: str = data["model"]
        locale: str = data["locale"]
        extra_tickers: list[str] = data["extra_tickers"]
        attachments: list[dict] = data["attachments"]
        session_intent: dict = data.get("session_intent") or {}

        async def event_generator():
            try:
                # ── Resolve or create session ────────────────────────────────
                is_new_session = session_id is None
                session = await _get_or_create_session(user, session_id, message)

                # ── Persist session intent on new sessions ───────────────────
                if is_new_session and session_intent:
                    await ChatSession.objects.filter(pk=session.pk).aupdate(
                        intent_data=session_intent
                    )

                # ── Persist user message ─────────────────────────────────────
                await ChatMessage.objects.acreate(
                    session=session,
                    role=ChatMessage.ROLE_USER,
                    content=message,
                )

                # ── Build conversation history for Claude ────────────────────
                history = await _build_message_history(session)

                # ── Load portfolio positions ─────────────────────────────────
                positions = await _get_portfolio_positions(user)
                tickers = list({p["ticker"] for p in positions})

                # ── Fetch cross-domain context (other chat domains) ─────────
                cross_snippets = await cross_chat_context_service.get_cross_context_for_user(
                    user_id=user.id,
                    exclude_domain="assistant",
                )
                cross_context_str = cross_chat_context_service.format_cross_context_section(
                    cross_snippets
                )

                # ── Build system prompt (sync — CPU-bound Polars + FS) ───────
                import asyncio

                system_prompt = await asyncio.to_thread(
                    portfolio_assistant_service.build_system_prompt,
                    positions,
                    tickers,
                    extra_tickers,
                )

                # ── Build chart image blocks (first message of new session only) ──
                # Charts are injected only when history is empty (new session) to
                # avoid sending the same images on every follow-up turn. Claude
                # can reference them for visual CVD / price pattern confirmation.
                chart_blocks: list[dict] | None = None
                if not history:
                    all_tickers = list({*tickers, *extra_tickers})
                    chart_blocks = (
                        await asyncio.to_thread(
                            portfolio_assistant_service.build_chart_image_blocks,
                            all_tickers,
                        )
                        or None
                    )

                # ── Build attachment blocks from user-uploaded files ──────────
                attachment_blocks: list[dict] | None = None
                if attachments:
                    attachment_blocks = (
                        portfolio_assistant_service.build_attachment_blocks(attachments) or None
                    )

                # ── Append current user message to history for Claude ────────
                history.append({"role": "user", "content": message})

                # ── Stream Claude response ───────────────────────────────────
                full_response: list[str] = []

                async for chunk in portfolio_assistant_service.stream_response(
                    system_prompt=system_prompt,
                    messages=history,
                    model_key=model_key,
                    locale=locale,
                    chart_blocks=chart_blocks,
                    attachment_blocks=attachment_blocks,
                    cross_context=cross_context_str,
                    session_intent=session_intent,
                ):
                    full_response.append(chunk)
                    yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"

                # ── Persist assistant message ─────────────────────────────────
                assistant_text = "".join(full_response)
                await ChatMessage.objects.acreate(
                    session=session,
                    role=ChatMessage.ROLE_ASSISTANT,
                    content=assistant_text,
                    model_used=model_key,
                )

                # ── Generate and persist session summary (fire-and-forget) ─────
                try:
                    all_msgs = await _build_all_messages_for_summary(session)
                    transcript = cross_chat_context_service.build_transcript(all_msgs)
                    tickers_for_summary = ", ".join(tickers) if tickers else None
                    summary = await cross_chat_context_service.generate_session_summary(
                        domain="assistant",
                        transcript=transcript,
                        ticker=tickers_for_summary,
                    )
                    if summary:
                        from django.utils import timezone as dj_tz

                        await sync_to_async(ChatSession.objects.filter(pk=session.pk).update)(
                            summary=summary, summary_updated_at=dj_tz.now()
                        )
                except Exception as summary_exc:
                    logger.warning("Summary generation skipped: %s", summary_exc)

                yield f"event: done\ndata: {json.dumps({'session_id': session.id})}\n\n"

            except RuntimeError as exc:
                logger.error("Chat stream RuntimeError: %s", exc)
                yield f"event: error\ndata: {exc}\n\n"
            except Exception as exc:
                logger.exception("Chat stream unexpected error")
                yield f"event: error\ndata: Unexpected error: {exc}\n\n"

        return _sse_response(event_generator())


# ---------------------------------------------------------------------------
# Session helpers (async ORM)
# ---------------------------------------------------------------------------


async def _get_or_create_session(user, session_id: int | None, first_message: str) -> ChatSession:
    """Returns the requested session (validated to belong to user) or creates one.

    A new session gets its title from the first 80 chars of the first user message.

    Args:
        user: Authenticated User instance.
        session_id (int | None): Existing session PK, or None to create new.
        first_message (str): User message — used as session title when creating.

    Returns:
        ChatSession: Existing or newly created session.

    Raises:
        ValueError: If session_id is provided but doesn't belong to this user.
    """
    if session_id is not None:
        try:
            session = await ChatSession.objects.aget(id=session_id, user=user)
            return session
        except ChatSession.DoesNotExist as exc:
            raise ValueError(f"Session {session_id} not found.") from exc

    title = first_message[:80].strip()
    session = await ChatSession.objects.acreate(user=user, title=title)
    return session


async def _build_message_history(session: ChatSession) -> list[dict]:
    """Builds the Anthropic-format message list from DB history.

    Fetches up to the last 50 messages to stay within context window limits.
    Returns all messages EXCEPT the most recent (which is the current turn
    added by the caller just before this function is called).

    Args:
        session (ChatSession): The session to fetch messages for.

    Returns:
        list[dict]: [{"role": "user"|"assistant", "content": str}, ...]
    """
    messages: list[dict] = []
    # The current user turn has already been persisted to the DB before this
    # function is called.  We skip it here (offset 1) so the caller can append
    # it with any locale-specific suffix without creating a duplicate.
    # Fetching up to 50 prior messages keeps the context window manageable.
    async for msg in session.messages.order_by("-created_at").values("role", "content")[1:51]:
        messages.append({"role": msg["role"], "content": msg["content"]})
    # Reverse to chronological order
    messages.reverse()
    return messages


async def _build_all_messages_for_summary(session: ChatSession) -> list[dict]:
    """Fetches all messages (chronological) from a session for summary generation.

    Used by cross_chat_context_service.generate_session_summary() — includes
    all turns (no offset) to give Claude full conversation context.

    Args:
        session (ChatSession): The session to summarise.

    Returns:
        list[dict]: [{"role": "user"|"assistant", "content": str}, ...]
    """
    messages: list[dict] = []
    async for msg in session.messages.order_by("created_at").values("role", "content")[:100]:
        messages.append({"role": msg["role"], "content": msg["content"]})
    return messages


async def _get_portfolio_positions(user) -> list[dict]:
    """Fetches the user's portfolio positions as plain dicts for the service layer.

    Args:
        user: Authenticated User instance.

    Returns:
        list[dict]: List of position dicts with ticker, quantity, avg_cost,
            position_type, opened_at, notes, and option_legs keys.
    """
    positions: list[dict] = []
    async for pos in PortfolioPosition.objects.filter(user=user).values(
        "id", "ticker", "quantity", "avg_cost", "position_type", "opened_at", "notes"
    ):
        positions.append(dict(pos))

    # Attach option legs to each position (single batch query)
    if positions:
        pos_ids = [p["id"] for p in positions]
        legs_by_pos: dict[int, list[dict]] = {}
        async for leg in PortfolioOptionLeg.objects.filter(position_id__in=pos_ids).values(
            "position_id", "option_type", "quantity", "strike", "expiry"
        ):
            legs_by_pos.setdefault(leg["position_id"], []).append(leg)

        for pos in positions:
            pos["option_legs"] = legs_by_pos.get(pos["id"], [])

    return positions


# ---------------------------------------------------------------------------
# Session CRUD — GET/DELETE
# ---------------------------------------------------------------------------


class ChatSessionListView(APIView):
    """GET /api/assistant/sessions — list user's chat sessions (newest first)."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Returns a list of chat sessions for the authenticated user.

        Args:
            request: DRF request.

        Returns:
            Response: List of serialized ChatSession objects.
        """
        sessions = ChatSession.objects.filter(user=request.user).order_by("-created_at")
        serializer = ChatSessionSerializer(sessions, many=True)
        return Response(serializer.data)


class ChatSessionDetailView(APIView):
    """GET/DELETE /api/assistant/sessions/<id> — retrieve or delete a session."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request: Request, pk: int) -> Response:
        """Returns session detail with full message history.

        Args:
            request: DRF request.
            pk (int): Session primary key.

        Returns:
            Response: Serialized ChatSession with messages, or 404.
        """
        try:
            session = ChatSession.objects.prefetch_related("messages").get(id=pk, user=request.user)
        except ChatSession.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        serializer = ChatSessionDetailSerializer(session)
        return Response(serializer.data)

    def delete(self, request: Request, pk: int) -> Response:
        """Deletes a session and all its messages (cascade).

        Args:
            request: DRF request.
            pk (int): Session primary key.

        Returns:
            Response: 204 on success, 404 if not found.
        """
        try:
            session = ChatSession.objects.get(id=pk, user=request.user)
        except ChatSession.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        session.delete()
        return Response(status=204)


# ---------------------------------------------------------------------------
# Message rating — PATCH /api/assistant/messages/<id>/rate
# ---------------------------------------------------------------------------


class ChatMessageRateView(APIView):
    """PATCH /api/assistant/messages/<id>/rate — rate an assistant message.

    Only assistant messages can be rated. Rating is idempotent — calling
    again with the same value is a no-op, calling with a different value
    updates it.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def patch(self, request: Request, pk: int) -> Response:
        """Sets user_rating on an assistant message.

        Args:
            request: DRF request with {"rating": 1} or {"rating": -1}.
            pk (int): ChatMessage primary key.

        Returns:
            Response: Updated rating value, 404 if not found, 400 on validation error.
        """
        try:
            message = ChatMessage.objects.select_related("session").get(
                id=pk,
                session__user=request.user,
                role=ChatMessage.ROLE_ASSISTANT,
            )
        except ChatMessage.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        serializer = ChatMessageRatingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        rating_data: dict = serializer.validated_data  # type: ignore[assignment]
        message.user_rating = rating_data["rating"]
        message.save(update_fields=["user_rating"])

        return Response({"id": message.id, "user_rating": message.user_rating})


# ---------------------------------------------------------------------------
# Portfolio CRUD
# ---------------------------------------------------------------------------


class PortfolioListView(APIView):
    """GET /api/assistant/portfolio  — list positions.
    POST /api/assistant/portfolio — create position.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Returns all portfolio positions for the authenticated user.

        Args:
            request: DRF request.

        Returns:
            Response: List of serialized PortfolioPosition objects.
        """
        positions = (
            PortfolioPosition.objects.filter(user=request.user)
            .prefetch_related("option_legs")
            .order_by("ticker")
        )
        serializer = PortfolioPositionSerializer(positions, many=True)
        return Response(serializer.data)

    def post(self, request: Request) -> Response:
        """Creates a new portfolio position.

        Args:
            request: DRF request with position data in body.

        Returns:
            Response: 201 with created position, or 400 on validation error.
        """
        serializer = PortfolioPositionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=201)


class PortfolioDetailView(APIView):
    """PATCH /api/assistant/portfolio/<id> — update.
    DELETE /api/assistant/portfolio/<id> — remove.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def _get_position(self, pk: int, user) -> PortfolioPosition | None:
        """Fetch a position owned by the given user.

        Args:
            pk (int): Position primary key.
            user: Authenticated User instance.

        Returns:
            PortfolioPosition | None: The position, or None if not found.
        """
        try:
            return PortfolioPosition.objects.prefetch_related("option_legs").get(id=pk, user=user)
        except PortfolioPosition.DoesNotExist:
            return None

    def patch(self, request: Request, pk: int) -> Response:
        """Partially updates a portfolio position (e.g. change quantity or cost).

        Args:
            request: DRF request.
            pk (int): Position primary key.

        Returns:
            Response: Updated position, 404 if not found, 400 on validation error.
        """
        position = self._get_position(pk, request.user)
        if position is None:
            return Response({"detail": "Not found."}, status=404)

        serializer = PortfolioPositionSerializer(position, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request: Request, pk: int) -> Response:
        """Removes a portfolio position.

        Args:
            request: DRF request.
            pk (int): Position primary key.

        Returns:
            Response: 204 on success, 404 if not found.
        """
        position = self._get_position(pk, request.user)
        if position is None:
            return Response({"detail": "Not found."}, status=404)

        position.delete()
        return Response(status=204)


# ---------------------------------------------------------------------------
# Option Legs CRUD — POST/DELETE /api/assistant/portfolio/<id>/legs
# ---------------------------------------------------------------------------


class PortfolioLegListView(APIView):
    """POST /api/assistant/portfolio/<position_id>/legs — add an option leg."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def _get_position(self, pk: int, user) -> PortfolioPosition | None:
        try:
            return PortfolioPosition.objects.get(id=pk, user=user)
        except PortfolioPosition.DoesNotExist:
            return None

    def post(self, request: Request, position_id: int) -> Response:
        """Adds a new option leg to the given position.

        Args:
            request: DRF request with leg data (option_type, quantity, strike, expiry).
            position_id (int): Parent position primary key.

        Returns:
            Response: 201 with created leg, 400 on validation error, 404 if position not found.
        """
        position = self._get_position(position_id, request.user)
        if position is None:
            return Response({"detail": "Not found."}, status=404)

        serializer = PortfolioOptionLegSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(position=position)
        return Response(serializer.data, status=201)


class PortfolioLegDetailView(APIView):
    """DELETE /api/assistant/portfolio/legs/<leg_id> — remove an option leg."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def delete(self, request: Request, leg_id: int) -> Response:
        """Deletes a single option leg.

        Validates ownership via the parent position's user FK.

        Args:
            request: DRF request.
            leg_id (int): Option leg primary key.

        Returns:
            Response: 204 on success, 404 if not found or not owned by user.
        """
        try:
            leg = PortfolioOptionLeg.objects.select_related("position").get(
                id=leg_id, position__user=request.user
            )
        except PortfolioOptionLeg.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        leg.delete()
        return Response(status=204)
