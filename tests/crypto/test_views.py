"""
tests/crypto/test_views.py

Integration tests for apps.crypto views.

Coverage:
    CryptoMarketContextView      GET /api/crypto/market-context/
        - success returns JSON with tokens / rwa_tvl / fear_greed
        - unauthenticated returns 401
        - upstream failure returns 502

    CryptoSessionListCreateView  GET / POST /api/crypto/sessions/
        - list returns only own sessions (user scoping)
        - empty list for new user
        - unauthenticated returns 401
        - create session (market context mocked)
        - market context failure still creates session with empty snapshot

    CryptoSessionDetailView      GET / DELETE /api/crypto/sessions/<pk>/
        - get returns session with nested messages
        - get other user's session → 404
        - get missing session → 404
        - delete removes session and cascades messages
        - delete other user's session → 404

    CryptoChatView               POST /api/crypto/sessions/<pk>/chat/
        - unauthenticated → SSE [ERROR]
        - session not found → SSE [ERROR]
        - invalid body (missing message) → SSE [ERROR]
        - happy path: streams chunks, saves user + assistant messages
        - auto-title: session.title updated from first user message

    CryptoFileUploadView         POST /api/crypto/sessions/<pk>/upload/
        - no file → 400
        - invalid extension → 400
        - file too large → 400
        - session not found → 404
        - success: extracts text, creates user message, returns message_id

All external I/O (Anthropic API, CoinGecko, DefiLlama, Alternative.me,
file text extraction) is mocked — no network or disk access required.
"""

from __future__ import annotations

import asyncio
import inspect
import io
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.crypto.models import CryptoMessage, CryptoSession

User = get_user_model()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_FAKE_MARKET_CONTEXT: dict = {
    "tokens": [
        {
            "symbol": "LINK",
            "name": "Chainlink",
            "price_usd": 12.5,
            "change_24h_pct": 1.2,
            "market_cap_usd": 8_000_000_000,
        }
    ],
    "rwa_tvl": [{"name": "Ondo Finance", "tvl_usd": 500_000_000}],
    "fear_greed": {"value": 55, "label": "Greed"},
    "fetched_at": "2026-05-17T12:00:00+00:00",
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_user(username: str) -> User:
    """Create and return a test user.

    Args:
        username (str): Unique username.

    Returns:
        User: Newly created user instance.
    """
    return User.objects.create_user(
        username=username,
        email=f"{username}@test.com",
        password="TestPass!1",
    )


def _auth_client(user) -> APIClient:
    """Return an APIClient pre-authenticated with a valid JWT bearer token.

    Args:
        user: Django user instance.

    Returns:
        APIClient: Authenticated client.
    """
    client = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def _collect_sse(response) -> str:
    """Consume a (possibly async) StreamingHttpResponse and return the full body.

    The sync APIClient does not consume async generators — we drain them here.

    Args:
        response: DRF / Django response object (streaming or regular).

    Returns:
        str: Full decoded response body.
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


async def _fake_stream_gen(*chunks: str) -> AsyncGenerator[str, None]:
    """Async generator that yields pre-defined string chunks.

    Args:
        *chunks (str): Text chunks to emit in order.

    Yields:
        str: Each chunk.
    """
    for chunk in chunks:
        yield chunk


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def user_a(db):
    """Primary test user."""
    return _make_user("crypto_alice")


@pytest.fixture()
def user_b(db):
    """Secondary test user — used for scoping / isolation tests."""
    return _make_user("crypto_bob")


@pytest.fixture()
def auth_client(user_a):
    """APIClient authenticated as user_a."""
    return _auth_client(user_a)


@pytest.fixture()
def anon_client():
    """Unauthenticated APIClient."""
    return APIClient()


@pytest.fixture()
def session(user_a, db):
    """A CryptoSession owned by user_a with a market snapshot."""
    return CryptoSession.objects.create(
        user=user_a,
        title="Test session",
        market_snapshot=_FAKE_MARKET_CONTEXT,
    )


@pytest.fixture()
def session_with_messages(session, db):
    """A CryptoSession with one user turn and one assistant turn."""
    CryptoMessage.objects.create(
        session=session,
        role=CryptoMessage.ROLE_USER,
        content="What is ONDO?",
    )
    CryptoMessage.objects.create(
        session=session,
        role=CryptoMessage.ROLE_ASSISTANT,
        content="ONDO Finance tokenises US Treasuries.",
        model_used="claude-sonnet-4-6",
    )
    return session


# ---------------------------------------------------------------------------
# CryptoMarketContextView — GET /api/crypto/market-context/
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestCryptoMarketContextView:
    """GET /api/crypto/market-context/ — live RWA market snapshot."""

    def test_unauthenticated_returns_401(self, anon_client):
        res = anon_client.get("/api/crypto/market-context/")
        assert res.status_code == 401

    def test_returns_market_context_json(self, auth_client):
        with patch(
            "apps.crypto.views.crypto_data_service.fetch_rwa_market_context",
            new=AsyncMock(return_value=_FAKE_MARKET_CONTEXT),
        ):
            res = auth_client.get("/api/crypto/market-context/")
        assert res.status_code == 200
        body = res.json()
        assert "tokens" in body
        assert "rwa_tvl" in body
        assert "fear_greed" in body
        assert body["tokens"][0]["symbol"] == "LINK"

    def test_upstream_failure_returns_502(self, auth_client):
        with patch(
            "apps.crypto.views.crypto_data_service.fetch_rwa_market_context",
            new=AsyncMock(side_effect=RuntimeError("CoinGecko down")),
        ):
            res = auth_client.get("/api/crypto/market-context/")
        assert res.status_code == 502
        assert "detail" in res.json()


# ---------------------------------------------------------------------------
# CryptoSessionListCreateView — GET / POST /api/crypto/sessions/
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestCryptoSessionList:
    """GET /api/crypto/sessions/ — list sessions for the authenticated user."""

    def test_empty_list_for_new_user(self, auth_client):
        res = auth_client.get("/api/crypto/sessions/")
        assert res.status_code == 200
        assert res.json() == []

    def test_lists_only_own_sessions(self, auth_client, session, user_b, db):
        other = CryptoSession.objects.create(user=user_b, title="Bob's session")
        res = auth_client.get("/api/crypto/sessions/")
        assert res.status_code == 200
        ids = [s["id"] for s in res.json()]
        assert session.id in ids
        assert other.id not in ids

    def test_unauthenticated_returns_401(self, anon_client):
        res = anon_client.get("/api/crypto/sessions/")
        assert res.status_code == 401


@pytest.mark.django_db
class TestCryptoSessionCreate:
    """POST /api/crypto/sessions/ — create a new session."""

    def test_creates_session_with_market_snapshot(self, auth_client):
        with patch(
            "apps.crypto.views.crypto_data_service.fetch_rwa_market_context",
            new=AsyncMock(return_value=_FAKE_MARKET_CONTEXT),
        ):
            res = auth_client.post("/api/crypto/sessions/")
        assert res.status_code == 201
        body = res.json()
        assert body["title"] == "New session"
        assert "id" in body
        assert body["market_snapshot"]["fear_greed"]["label"] == "Greed"

    def test_market_context_failure_still_creates_session(self, auth_client):
        """Session creation must succeed even when market APIs are unavailable."""
        with patch(
            "apps.crypto.views.crypto_data_service.fetch_rwa_market_context",
            new=AsyncMock(side_effect=RuntimeError("API down")),
        ):
            res = auth_client.post("/api/crypto/sessions/")
        assert res.status_code == 201
        assert res.json()["market_snapshot"] == {}

    def test_unauthenticated_returns_401(self, anon_client):
        res = anon_client.post("/api/crypto/sessions/")
        assert res.status_code == 401


# ---------------------------------------------------------------------------
# CryptoSessionDetailView — GET / DELETE /api/crypto/sessions/<pk>/
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestCryptoSessionDetail:
    """GET / DELETE /api/crypto/sessions/<pk>/"""

    def test_get_returns_session_with_messages(self, auth_client, session_with_messages):
        res = auth_client.get(f"/api/crypto/sessions/{session_with_messages.id}/")
        assert res.status_code == 200
        body = res.json()
        assert body["title"] == "Test session"
        assert len(body["messages"]) == 2
        roles = [m["role"] for m in body["messages"]]
        assert roles == [CryptoMessage.ROLE_USER, CryptoMessage.ROLE_ASSISTANT]

    def test_get_other_users_session_returns_404(self, user_b, session, db):
        client_b = _auth_client(user_b)
        res = client_b.get(f"/api/crypto/sessions/{session.id}/")
        assert res.status_code == 404

    def test_get_missing_session_returns_404(self, auth_client):
        res = auth_client.get("/api/crypto/sessions/99999/")
        assert res.status_code == 404

    def test_delete_removes_session_and_cascades_messages(self, auth_client, session_with_messages):
        session_id = session_with_messages.id
        res = auth_client.delete(f"/api/crypto/sessions/{session_id}/")
        assert res.status_code == 204
        assert not CryptoSession.objects.filter(id=session_id).exists()
        assert not CryptoMessage.objects.filter(session_id=session_id).exists()

    def test_delete_other_users_session_returns_404(self, user_b, session, db):
        client_b = _auth_client(user_b)
        res = client_b.delete(f"/api/crypto/sessions/{session.id}/")
        assert res.status_code == 404
        assert CryptoSession.objects.filter(id=session.id).exists()


# ---------------------------------------------------------------------------
# CryptoChatView — POST /api/crypto/sessions/<pk>/chat/
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestCryptoChatView:
    """POST /api/crypto/sessions/<pk>/chat/ — SSE streaming chat endpoint."""

    def test_unauthenticated_yields_sse_error(self, anon_client, session):
        res = anon_client.post(
            f"/api/crypto/sessions/{session.id}/chat/",
            data=b'{"message": "hello"}',
            content_type="application/json",
        )
        text = _collect_sse(res)
        assert "[ERROR]" in text

    def test_session_not_found_yields_sse_error(self, auth_client):
        res = auth_client.post(
            "/api/crypto/sessions/99999/chat/",
            data=b'{"message": "hello"}',
            content_type="application/json",
        )
        text = _collect_sse(res)
        assert "[ERROR]" in text
        assert "not found" in text.lower()

    def test_invalid_body_missing_message_yields_sse_error(self, auth_client, session):
        """Missing required 'message' field → serializer validation error → SSE error."""
        res = auth_client.post(
            f"/api/crypto/sessions/{session.id}/chat/",
            data=b'{"model": "sonnet"}',
            content_type="application/json",
        )
        text = _collect_sse(res)
        assert "[ERROR]" in text

    def test_happy_path_streams_chunks_and_saves_both_messages(self, auth_client, user_a, session):
        """Full round-trip: mocked Claude stream + verify SSE events + DB state."""

        async def _mock_stream(**kwargs) -> AsyncGenerator[str, None]:
            yield "RWA"
            yield " accumulation"
            yield " detected."

        with patch(
            "apps.crypto.views.crypto_assistant_service.stream_crypto_chat",
            side_effect=_mock_stream,
        ):
            res = auth_client.post(
                f"/api/crypto/sessions/{session.id}/chat/",
                data=b'{"message": "Tell me about RWA."}',
                content_type="application/json",
            )
            text = _collect_sse(res)

        # SSE output must contain streamed chunks and the done sentinel
        assert "RWA" in text
        assert "[DONE]" in text

        # Both user and assistant turns must be persisted
        messages = list(CryptoMessage.objects.filter(session=session).order_by("created_at"))
        assert len(messages) == 2
        assert messages[0].role == CryptoMessage.ROLE_USER
        assert messages[0].content == "Tell me about RWA."
        assert messages[1].role == CryptoMessage.ROLE_ASSISTANT
        assert "RWA" in messages[1].content

    def test_auto_title_updated_from_first_user_message(self, auth_client, user_a, session):
        """Session.title must be set from the first user message when still 'New session'."""
        session.title = "New session"
        session.save()

        async def _mock_stream(**kwargs) -> AsyncGenerator[str, None]:
            yield "ERC-3643 is a permissioned token standard."

        with patch(
            "apps.crypto.views.crypto_assistant_service.stream_crypto_chat",
            side_effect=_mock_stream,
        ):
            res = auth_client.post(
                f"/api/crypto/sessions/{session.id}/chat/",
                data=b'{"message": "What is ERC-3643?"}',
                content_type="application/json",
            )
            _collect_sse(res)

        session.refresh_from_db()
        assert session.title == "What is ERC-3643?"

    def test_existing_title_not_overwritten(self, auth_client, user_a, session):
        """Session.title must not change when it is already set."""

        async def _mock_stream(**kwargs) -> AsyncGenerator[str, None]:
            yield "Noted."

        with patch(
            "apps.crypto.views.crypto_assistant_service.stream_crypto_chat",
            side_effect=_mock_stream,
        ):
            res = auth_client.post(
                f"/api/crypto/sessions/{session.id}/chat/",
                data=b'{"message": "Follow-up question."}',
                content_type="application/json",
            )
            _collect_sse(res)

        session.refresh_from_db()
        # Original title from the fixture must be preserved
        assert session.title == "Test session"


# ---------------------------------------------------------------------------
# CryptoFileUploadView — POST /api/crypto/sessions/<pk>/upload/
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestCryptoFileUploadView:
    """POST /api/crypto/sessions/<pk>/upload/ — document upload."""

    def test_no_file_returns_400(self, auth_client, session):
        res = auth_client.post(f"/api/crypto/sessions/{session.id}/upload/", data={})
        assert res.status_code == 400
        assert "file" in res.json()["detail"].lower()

    def test_invalid_extension_returns_400(self, auth_client, session):
        f = io.BytesIO(b"binary content")
        f.name = "malware.exe"
        res = auth_client.post(
            f"/api/crypto/sessions/{session.id}/upload/",
            data={"file": f},
            format="multipart",
        )
        assert res.status_code == 400
        assert "not allowed" in res.json()["detail"].lower()

    def test_file_too_large_returns_400(self, auth_client, session):
        with patch("apps.crypto.views._MAX_FILE_SIZE_BYTES", 10):
            f = io.BytesIO(b"x" * 20)
            f.name = "big.txt"
            res = auth_client.post(
                f"/api/crypto/sessions/{session.id}/upload/",
                data={"file": f},
                format="multipart",
            )
        assert res.status_code == 400
        assert "limit" in res.json()["detail"].lower()

    def test_session_not_found_returns_404(self, auth_client):
        f = io.BytesIO(b"content")
        f.name = "notes.txt"
        res = auth_client.post(
            "/api/crypto/sessions/99999/upload/",
            data={"file": f},
            format="multipart",
        )
        assert res.status_code == 404

    def test_other_users_session_returns_404(self, user_b, session, db):
        client_b = _auth_client(user_b)
        f = io.BytesIO(b"content")
        f.name = "doc.txt"
        res = client_b.post(
            f"/api/crypto/sessions/{session.id}/upload/",
            data={"file": f},
            format="multipart",
        )
        assert res.status_code == 404

    def test_successful_txt_upload_creates_user_message(
        self, auth_client, session, tmp_path, settings
    ):
        settings.BASE_DIR = tmp_path
        extracted_text = "This is an RWA whitepaper overview."
        f = io.BytesIO(b"raw file bytes")
        f.name = "rwa_overview.txt"

        with patch(
            "apps.crypto.views.earnings_parser_service.extract_text",
            return_value=extracted_text,
        ):
            res = auth_client.post(
                f"/api/crypto/sessions/{session.id}/upload/",
                data={"file": f},
                format="multipart",
            )

        assert res.status_code == 201
        body = res.json()
        assert "message_id" in body
        assert "file_name" in body

        msg = CryptoMessage.objects.get(id=body["message_id"])
        assert msg.role == CryptoMessage.ROLE_USER
        assert "rwa_overview" in msg.content
        assert "RWA whitepaper" in msg.content
