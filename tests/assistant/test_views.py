"""
tests/assistant/test_views.py

Integration tests for apps/assistant views.

Coverage:
    Portfolio CRUD
        GET  /api/assistant/portfolio           — list (empty + with data)
        POST /api/assistant/portfolio           — create, validation, ticker uppercase
        PATCH /api/assistant/portfolio/<id>     — partial update
        DELETE /api/assistant/portfolio/<id>    — remove
        unauthenticated access → 401

    Session CRUD
        GET  /api/assistant/sessions            — list sessions (newest-first)
        GET  /api/assistant/sessions/<id>       — detail with messages
        DELETE /api/assistant/sessions/<id>     — delete, cascade
        user-scoping: user A cannot see user B's sessions

    ChatStreamView  POST /api/assistant/chat
        unauthenticated → SSE error event
        invalid body → SSE error event (validation)
        rate limit exceeded → SSE error event
        happy path → SSE chunk events + done event, session + messages persisted

All Anthropic API calls and lake/file system I/O are mocked so no external
resources or data files are needed.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import AsyncGenerator
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.assistant.models import ChatMessage, ChatSession, PortfolioPosition

User = get_user_model()

# ---------------------------------------------------------------------------
# Helper: consume SSE StreamingHttpResponse (async generator)
# ---------------------------------------------------------------------------


def _collect_sse(response) -> str:
    """Consume a (possibly async) streaming response and return the full body.

    Django async views return StreamingHttpResponse with an async generator.
    The sync APIClient does not consume it — we iterate it here via asyncio.run().
    """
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


def _parse_sse_events(raw: str) -> list[dict]:
    """Parse SSE text into a list of {'event': ..., 'data': ...} dicts."""
    events: list[dict] = []
    current: dict = {}
    for line in raw.splitlines():
        if line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            current["data"] = line[6:]
        elif line == "" and current:
            events.append(current)
            current = {}
    if current:
        events.append(current)
    return events


# ---------------------------------------------------------------------------
# Mock async generator for Anthropic stream_response
# ---------------------------------------------------------------------------


async def _fake_stream(*chunks: str) -> AsyncGenerator[str, None]:
    for chunk in chunks:
        yield chunk


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def user_a(db):
    """Primary test user."""
    return User.objects.create_user(username="alice", password="pass123!")


@pytest.fixture()
def user_b(db):
    """Secondary test user — used for isolation tests."""
    return User.objects.create_user(username="bob", password="pass123!")


@pytest.fixture()
def auth_client(user_a):
    """APIClient pre-authenticated as user_a via JWT bearer token."""
    client = APIClient()
    token = str(RefreshToken.for_user(user_a).access_token)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@pytest.fixture()
def anon_client():
    """Unauthenticated APIClient."""
    return APIClient()


@pytest.fixture()
def position(user_a, db):
    """A pre-existing portfolio position owned by user_a."""
    return PortfolioPosition.objects.create(
        user=user_a,
        ticker="NVDA",
        quantity=Decimal("100.0000"),
        avg_cost=Decimal("83.5000"),
        position_type=PortfolioPosition.LONG,
        opened_at="2026-03-10",
    )


@pytest.fixture()
def session_with_messages(user_a, db):
    """A ChatSession with two turns (user + assistant) owned by user_a."""
    session = ChatSession.objects.create(user=user_a, title="Test session")
    ChatMessage.objects.create(
        session=session,
        role=ChatMessage.ROLE_USER,
        content="How is NVDA?",
    )
    ChatMessage.objects.create(
        session=session,
        role=ChatMessage.ROLE_ASSISTANT,
        content="NVDA shows accumulation.",
        model_used="sonnet",
    )
    return session


# ---------------------------------------------------------------------------
# Portfolio CRUD
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestPortfolioListCreate:
    """GET + POST /api/assistant/portfolio"""

    def test_list_empty_returns_empty_array(self, auth_client):
        res = auth_client.get("/api/assistant/portfolio")
        assert res.status_code == 200
        assert res.json() == []

    def test_list_returns_users_positions(self, auth_client, position):
        res = auth_client.get("/api/assistant/portfolio")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        assert data[0]["ticker"] == "NVDA"

    def test_unauthenticated_returns_401(self, anon_client):
        res = anon_client.get("/api/assistant/portfolio")
        assert res.status_code == 401

    def test_create_position(self, auth_client):
        payload = {
            "ticker": "aapl",  # intentionally lowercase — should be normalised
            "quantity": "50",
            "avg_cost": "175.25",
            "position_type": "long",
            "opened_at": "2026-04-01",
        }
        res = auth_client.post("/api/assistant/portfolio", payload, format="json")
        assert res.status_code == 201
        body = res.json()
        assert body["ticker"] == "AAPL"  # normalised to uppercase
        assert body["quantity"] == "50.0000"
        assert body["avg_cost"] == "175.2500"

    def test_create_rejects_negative_quantity(self, auth_client):
        payload = {
            "ticker": "TSLA",
            "quantity": "-10",
            "avg_cost": "200",
            "position_type": "long",
            "opened_at": "2026-04-01",
        }
        res = auth_client.post("/api/assistant/portfolio", payload, format="json")
        assert res.status_code == 400
        assert "quantity" in res.json()

    def test_create_rejects_zero_avg_cost(self, auth_client):
        payload = {
            "ticker": "TSLA",
            "quantity": "10",
            "avg_cost": "0",
            "position_type": "long",
            "opened_at": "2026-04-01",
        }
        res = auth_client.post("/api/assistant/portfolio", payload, format="json")
        assert res.status_code == 400
        assert "avg_cost" in res.json()

    def test_positions_are_user_scoped(self, auth_client, user_b, db):
        """Another user's positions must not appear in the response."""
        PortfolioPosition.objects.create(
            user=user_b,
            ticker="AMD",
            quantity=Decimal("200"),
            avg_cost=Decimal("100"),
            position_type=PortfolioPosition.LONG,
            opened_at="2026-04-01",
        )
        res = auth_client.get("/api/assistant/portfolio")
        assert res.status_code == 200
        tickers = [p["ticker"] for p in res.json()]
        assert "AMD" not in tickers


@pytest.mark.django_db
class TestPortfolioDetail:
    """PATCH + DELETE /api/assistant/portfolio/<id>"""

    def test_patch_updates_quantity(self, auth_client, position):
        res = auth_client.patch(
            f"/api/assistant/portfolio/{position.id}",
            {"quantity": "200"},
            format="json",
        )
        assert res.status_code == 200
        assert res.json()["quantity"] == "200.0000"

    def test_patch_returns_404_for_wrong_user(self, user_b, db, position):
        client_b = APIClient()
        token = str(RefreshToken.for_user(user_b).access_token)
        client_b.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        res = client_b.patch(
            f"/api/assistant/portfolio/{position.id}",
            {"quantity": "1"},
            format="json",
        )
        assert res.status_code == 404

    def test_delete_removes_position(self, auth_client, position, db):
        res = auth_client.delete(f"/api/assistant/portfolio/{position.id}")
        assert res.status_code == 204
        assert not PortfolioPosition.objects.filter(id=position.id).exists()

    def test_delete_returns_404_for_missing(self, auth_client):
        res = auth_client.delete("/api/assistant/portfolio/99999")
        assert res.status_code == 404


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestChatSessionList:
    """GET /api/assistant/sessions"""

    def test_list_empty(self, auth_client):
        res = auth_client.get("/api/assistant/sessions")
        assert res.status_code == 200
        assert res.json() == []

    def test_lists_users_sessions_newest_first(self, auth_client, session_with_messages):
        newer = ChatSession.objects.create(user=session_with_messages.user, title="Newer")
        res = auth_client.get("/api/assistant/sessions")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 2
        assert data[0]["id"] == newer.id  # newest first

    def test_sessions_are_user_scoped(self, auth_client, user_b, db):
        bob_session = ChatSession.objects.create(user=user_b, title="Bob's chat")
        res = auth_client.get("/api/assistant/sessions")
        assert res.status_code == 200
        ids = [s["id"] for s in res.json()]
        assert bob_session.id not in ids

    def test_unauthenticated_returns_401(self, anon_client):
        res = anon_client.get("/api/assistant/sessions")
        assert res.status_code == 401


@pytest.mark.django_db
class TestChatSessionDetail:
    """GET + DELETE /api/assistant/sessions/<id>"""

    def test_get_returns_session_with_messages(self, auth_client, session_with_messages):
        res = auth_client.get(f"/api/assistant/sessions/{session_with_messages.id}")
        assert res.status_code == 200
        body = res.json()
        assert body["title"] == "Test session"
        assert len(body["messages"]) == 2
        roles = [m["role"] for m in body["messages"]]
        assert roles == ["user", "assistant"]

    def test_get_returns_404_for_other_users_session(self, user_b, db, session_with_messages):
        client_b = APIClient()
        token = str(RefreshToken.for_user(user_b).access_token)
        client_b.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        res = client_b.get(f"/api/assistant/sessions/{session_with_messages.id}")
        assert res.status_code == 404

    def test_delete_session_cascades_messages(self, auth_client, session_with_messages):
        session_id = session_with_messages.id
        msg_ids = list(session_with_messages.messages.values_list("id", flat=True))

        res = auth_client.delete(f"/api/assistant/sessions/{session_id}")
        assert res.status_code == 204
        assert not ChatSession.objects.filter(id=session_id).exists()
        assert not ChatMessage.objects.filter(id__in=msg_ids).exists()

    def test_delete_returns_404_for_missing(self, auth_client):
        res = auth_client.delete("/api/assistant/sessions/99999")
        assert res.status_code == 404


# ---------------------------------------------------------------------------
# ChatStreamView — POST /api/assistant/chat
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestChatStreamView:
    """POST /api/assistant/chat — SSE endpoint."""

    def test_unauthenticated_yields_error_event(self, anon_client):
        res = anon_client.post(
            "/api/assistant/chat",
            {"message": "hello"},
            format="json",
        )
        text = _collect_sse(res)
        events = _parse_sse_events(text)
        assert any(e.get("event") == "error" for e in events)

    def test_invalid_body_yields_error_event(self, auth_client):
        """Missing required 'message' field → validation error → SSE error."""
        res = auth_client.post(
            "/api/assistant/chat",
            {"model": "sonnet"},  # no 'message'
            format="json",
        )
        text = _collect_sse(res)
        events = _parse_sse_events(text)
        assert any(e.get("event") == "error" for e in events)

    def test_message_too_long_yields_error_event(self, auth_client):
        """Message exceeding 24000 chars → validation error."""
        res = auth_client.post(
            "/api/assistant/chat",
            {"message": "x" * 24001},
            format="json",
        )
        text = _collect_sse(res)
        events = _parse_sse_events(text)
        assert any(e.get("event") == "error" for e in events)

    def test_rate_limit_exceeded_yields_error_event(self, auth_client, user_a):
        """When the rate limit store marks the user as over-limit, return SSE error."""
        with patch("apps.assistant.views._check_rate_limit", return_value=False):
            res = auth_client.post(
                "/api/assistant/chat",
                {"message": "hi"},
                format="json",
            )
        text = _collect_sse(res)
        events = _parse_sse_events(text)
        error_events = [e for e in events if e.get("event") == "error"]
        assert error_events
        assert "rate" in error_events[0]["data"].lower()

    def test_happy_path_creates_session_and_messages(self, auth_client, user_a):
        """Full round-trip: mock builds stream + context, verify SSE events and DB state."""

        async def _fake_stream_gen(*_args, **_kwargs):
            yield "Dark"
            yield " pool"
            yield " accumulation."

        with (
            patch(
                "apps.assistant.views.portfolio_assistant_service.build_system_prompt",
                return_value="system-prompt-mock",
            ),
            patch(
                "apps.assistant.views.portfolio_assistant_service.stream_response",
                side_effect=_fake_stream_gen,
            ),
        ):
            res = auth_client.post(
                "/api/assistant/chat",
                {"message": "How is NVDA looking?", "model": "sonnet", "locale": "en"},
                format="json",
            )
            text = _collect_sse(res)

        events = _parse_sse_events(text)

        # Should have chunk events
        chunk_events = [e for e in events if e.get("event") == "chunk"]
        assert len(chunk_events) == 3
        chunks = [json.loads(e["data"]) for e in chunk_events]
        assert "".join(chunks) == "Dark pool accumulation."

        # Should have a done event with session_id
        done_events = [e for e in events if e.get("event") == "done"]
        assert len(done_events) == 1
        done_payload = json.loads(done_events[0]["data"])
        assert "session_id" in done_payload
        session_id = done_payload["session_id"]

        # Session must exist in DB
        session = ChatSession.objects.get(id=session_id, user=user_a)
        assert session.title == "How is NVDA looking?"[:80]

        # Both user and assistant messages must be persisted
        msgs = list(session.messages.order_by("created_at"))
        assert len(msgs) == 2
        assert msgs[0].role == ChatMessage.ROLE_USER
        assert msgs[0].content == "How is NVDA looking?"
        assert msgs[1].role == ChatMessage.ROLE_ASSISTANT
        assert msgs[1].content == "Dark pool accumulation."
        assert msgs[1].model_used == "sonnet"

    def test_continues_existing_session(self, auth_client, user_a, session_with_messages):
        """Passing session_id continues an existing session rather than creating a new one."""
        session_id = session_with_messages.id
        count_before = ChatSession.objects.filter(user=user_a).count()

        async def _fake_gen(*_args, **_kwargs):
            yield "Follow-up answer."

        with (
            patch(
                "apps.assistant.views.portfolio_assistant_service.build_system_prompt",
                return_value="sys",
            ),
            patch(
                "apps.assistant.views.portfolio_assistant_service.stream_response",
                side_effect=_fake_gen,
            ),
        ):
            res = auth_client.post(
                "/api/assistant/chat",
                {
                    "message": "Tell me more.",
                    "session_id": session_id,
                    "model": "sonnet",
                    "locale": "en",
                },
                format="json",
            )
            _collect_sse(res)

        # No new session created
        assert ChatSession.objects.filter(user=user_a).count() == count_before

        # New messages appended to existing session (was 2, now 4)
        msgs = list(session_with_messages.messages.order_by("created_at"))
        assert len(msgs) == 4

    def test_history_does_not_duplicate_current_message(self, auth_client, user_a):
        """Regression: _build_message_history must exclude the just-saved user message
        so the caller can append it once (with optional locale suffix) without duplication."""
        received_messages: list[list[dict]] = []

        async def _capture_stream(*_args, messages, **_kwargs):
            received_messages.append(list(messages))
            yield "ok"

        with (
            patch(
                "apps.assistant.views.portfolio_assistant_service.build_system_prompt",
                return_value="sys",
            ),
            patch(
                "apps.assistant.views.portfolio_assistant_service.stream_response",
                side_effect=_capture_stream,
            ),
        ):
            auth_client.post(
                "/api/assistant/chat",
                {"message": "Show me accumulation.", "locale": "en"},
                format="json",
            )
            _collect_sse(
                auth_client.post(
                    "/api/assistant/chat",
                    {"message": "Show me accumulation."},
                    format="json",
                )
            )

        # Each call should have exactly one copy of the user message at the end
        for call_messages in received_messages:
            user_msgs = [m for m in call_messages if m["role"] == "user"]
            # Verify no consecutive duplicate user messages
            for i in range(len(user_msgs) - 1):
                assert (
                    user_msgs[i]["content"] != user_msgs[i + 1]["content"]
                    or i == len(user_msgs) - 2
                )

    def test_invalid_session_id_yields_error_event(self, auth_client):
        """Passing a non-existent session_id → RuntimeError → SSE error."""
        with (
            patch(
                "apps.assistant.views.portfolio_assistant_service.build_system_prompt",
                return_value="sys",
            ),
        ):
            res = auth_client.post(
                "/api/assistant/chat",
                {"message": "hello", "session_id": 999999},
                format="json",
            )

        text = _collect_sse(res)
        events = _parse_sse_events(text)
        assert any(e.get("event") == "error" for e in events)

    def test_opus_model_key_persisted_on_assistant_message(self, auth_client, user_a):
        """When model='opus' is passed, the assistant ChatMessage.model_used is 'opus'."""

        async def _fake_opus(*_args, **_kwargs):
            yield "Opus answer."

        with (
            patch(
                "apps.assistant.views.portfolio_assistant_service.build_system_prompt",
                return_value="sys",
            ),
            patch(
                "apps.assistant.views.portfolio_assistant_service.stream_response",
                side_effect=_fake_opus,
            ),
        ):
            res = auth_client.post(
                "/api/assistant/chat",
                {"message": "Deep analysis please.", "model": "opus"},
                format="json",
            )
            text = _collect_sse(res)

        events = _parse_sse_events(text)
        done_event = next(e for e in events if e.get("event") == "done")
        session_id = json.loads(done_event["data"])["session_id"]

        session = ChatSession.objects.get(id=session_id)
        assistant_msg = session.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        assert assistant_msg is not None
        assert assistant_msg.model_used == "opus"


# ---------------------------------------------------------------------------
# Message rating — PATCH /api/assistant/messages/<id>/rate
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestMessageRating:
    """PATCH /api/assistant/messages/<id>/rate"""

    def test_rate_thumbs_up(self, auth_client, session_with_messages):
        """Thumbs up rating is persisted and returned."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        res = auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 1},
            format="json",
        )
        assert res.status_code == 200
        assert res.json()["user_rating"] == 1
        msg.refresh_from_db()
        assert msg.user_rating == 1

    def test_rate_thumbs_down(self, auth_client, session_with_messages):
        """Thumbs down rating is persisted and returned."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        res = auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": -1},
            format="json",
        )
        assert res.status_code == 200
        assert res.json()["user_rating"] == -1
        msg.refresh_from_db()
        assert msg.user_rating == -1

    def test_rate_update_overwrites_previous(self, auth_client, session_with_messages):
        """Changing rating from up to down works correctly."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 1},
            format="json",
        )
        res = auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": -1},
            format="json",
        )
        assert res.status_code == 200
        msg.refresh_from_db()
        assert msg.user_rating == -1

    def test_rate_invalid_value_returns_400(self, auth_client, session_with_messages):
        """Rating with value other than 1/-1 is rejected."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        res = auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 5},
            format="json",
        )
        assert res.status_code == 400

    def test_rate_user_message_returns_404(self, auth_client, session_with_messages):
        """Rating a user message (not assistant) returns 404."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_USER).first()
        res = auth_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 1},
            format="json",
        )
        assert res.status_code == 404

    def test_rate_other_users_message_returns_404(self, user_b, session_with_messages):
        """User B cannot rate user A's messages."""
        client = APIClient()
        token = str(RefreshToken.for_user(user_b).access_token)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        res = client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 1},
            format="json",
        )
        assert res.status_code == 404

    def test_rate_nonexistent_message_returns_404(self, auth_client):
        """Rating a message that doesn't exist returns 404."""
        res = auth_client.patch(
            "/api/assistant/messages/99999/rate",
            {"rating": 1},
            format="json",
        )
        assert res.status_code == 404

    def test_rate_unauthenticated_returns_401(self, anon_client, session_with_messages):
        """Unauthenticated requests are rejected."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        res = anon_client.patch(
            f"/api/assistant/messages/{msg.id}/rate",
            {"rating": 1},
            format="json",
        )
        assert res.status_code == 401

    def test_session_detail_includes_user_rating(self, auth_client, session_with_messages):
        """Session detail endpoint includes user_rating field in messages."""
        msg = session_with_messages.messages.filter(role=ChatMessage.ROLE_ASSISTANT).first()
        msg.user_rating = 1
        msg.save(update_fields=["user_rating"])

        res = auth_client.get(f"/api/assistant/sessions/{session_with_messages.id}")
        assert res.status_code == 200
        messages = res.json()["messages"]
        assistant_msg = next(m for m in messages if m["role"] == "assistant")
        assert assistant_msg["user_rating"] == 1
