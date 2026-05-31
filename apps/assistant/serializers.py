"""
serializers.py — DRF serializers for apps.assistant.

Covers:
  PortfolioPosition — CRUD input/output
  ChatSession       — list and detail output
  ChatMessage       — read output
  ChatRequest       — validated input for the chat stream endpoint
  Attachment        — validated file attachment (base64-encoded, Claude-supported formats)
"""

from __future__ import annotations

import base64

from rest_framework import serializers

from apps.assistant.models import ChatMessage, ChatSession, PortfolioOptionLeg, PortfolioPosition
from services.portfolio_assistant_service import MODELS

# Supported file types for Claude Sonnet / Opus (images + PDF).
ALLOWED_ATTACHMENT_MEDIA_TYPES = [
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
]

# Hard cap per attachment — 20 MB decoded.
_MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


class PortfolioOptionLegSerializer(serializers.ModelSerializer):
    """Serializer for a single option leg — used nested inside PortfolioPositionSerializer."""

    class Meta:
        model = PortfolioOptionLeg
        fields = ["id", "option_type", "quantity", "strike", "expiry"]
        read_only_fields = ["id"]

    def validate_quantity(self, value):
        if value == 0:
            raise serializers.ValidationError("Quantity cannot be zero.")
        return value

    def validate_strike(self, value):
        if value <= 0:
            raise serializers.ValidationError("Strike must be greater than zero.")
        return value


class PortfolioPositionSerializer(serializers.ModelSerializer):
    """Full serializer for PortfolioPosition — CRUD."""

    option_legs = PortfolioOptionLegSerializer(many=True, read_only=True)

    class Meta:
        model = PortfolioPosition
        fields = [
            "id",
            "ticker",
            "quantity",
            "avg_cost",
            "position_type",
            "opened_at",
            "notes",
            "option_legs",
        ]
        read_only_fields = ["id", "option_legs"]

    def validate_ticker(self, value: str) -> str:
        """Normalise ticker to uppercase."""
        return value.strip().upper()

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError("Quantity must be greater than zero.")
        return value

    def validate_avg_cost(self, value):
        if value <= 0:
            raise serializers.ValidationError("Average cost must be greater than zero.")
        return value


class ChatMessageSerializer(serializers.ModelSerializer):
    """Read-only serializer for a single chat turn."""

    class Meta:
        model = ChatMessage
        fields = ["id", "role", "content", "model_used", "user_rating", "created_at"]
        read_only_fields = ["id", "role", "content", "model_used", "user_rating", "created_at"]


class ChatSessionSerializer(serializers.ModelSerializer):
    """List-level serializer — no messages included."""

    class Meta:
        model = ChatSession
        fields = ["id", "title", "created_at"]
        read_only_fields = ["id", "title", "created_at"]


class ChatSessionDetailSerializer(serializers.ModelSerializer):
    """Detail-level serializer — includes full message history."""

    messages = ChatMessageSerializer(many=True, read_only=True)

    class Meta:
        model = ChatSession
        fields = ["id", "title", "created_at", "messages"]
        read_only_fields = ["id", "title", "created_at", "messages"]


class AttachmentSerializer(serializers.Serializer):
    """Validates a single file attachment for the chat endpoint.

    Accepts base64-encoded file content.  Only Claude-compatible formats are
    allowed: JPEG / PNG / GIF / WebP images and PDF documents.
    """

    name = serializers.CharField(max_length=255)
    media_type = serializers.ChoiceField(choices=ALLOWED_ATTACHMENT_MEDIA_TYPES)
    data = serializers.CharField()  # base64-encoded file content

    def validate_data(self, value: str) -> str:
        """Ensure data is valid base64 and within the 20 MB per-file limit.

        Args:
            value (str): Raw base64 string from the request body.

        Returns:
            str: The validated base64 string (unchanged).

        Raises:
            ValidationError: On bad encoding or oversized payload.
        """
        try:
            decoded = base64.b64decode(value, validate=True)
        except Exception as exc:
            raise serializers.ValidationError("Invalid base64 encoding.") from exc
        if len(decoded) > _MAX_ATTACHMENT_BYTES:
            max_mb = _MAX_ATTACHMENT_BYTES // (1024 * 1024)
            raise serializers.ValidationError(f"File too large (max {max_mb} MB).")
        return value


class SessionIntentSerializer(serializers.Serializer):
    """Validates the optional session intent block sent on the first message of a new session.

    All fields are optional — an empty dict is valid (user skipped the modal).
    """

    VALID_GOALS = [
        "ticker_entry",
        "ticker_exit",
        "portfolio_review",
        "hedge",
        "thesis_check",
        "free_analysis",
    ]
    VALID_HORIZONS = ["swing", "positional", "long_term"]

    goal = serializers.ChoiceField(choices=VALID_GOALS, default="free_analysis", required=False)
    focus_ticker = serializers.CharField(
        max_length=10, required=False, allow_blank=True, default=""
    )
    user_context = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default=""
    )
    horizon = serializers.ChoiceField(choices=VALID_HORIZONS, default="positional", required=False)
    risk_flag = serializers.BooleanField(required=False, default=False)

    def validate_focus_ticker(self, value: str) -> str:
        """Normalise focus ticker to uppercase."""
        return value.strip().upper()


class ChatRequestSerializer(serializers.Serializer):
    """Validates the request body for POST /api/assistant/chat."""

    VALID_MODELS = list(MODELS.keys())
    VALID_LOCALES = ["en", "pl"]

    message = serializers.CharField(min_length=1, max_length=24000)
    session_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    model = serializers.ChoiceField(choices=VALID_MODELS, default="sonnet")
    locale = serializers.ChoiceField(choices=VALID_LOCALES, default="en")
    extra_tickers = serializers.ListField(
        child=serializers.CharField(max_length=10),
        required=False,
        default=list,
        max_length=10,
    )
    attachments = serializers.ListField(
        child=AttachmentSerializer(),
        required=False,
        default=list,
        max_length=5,
    )
    session_intent = SessionIntentSerializer(required=False, default=dict)

    def validate_extra_tickers(self, value: list[str]) -> list[str]:
        """Normalise extra tickers to uppercase and deduplicate."""
        return list(dict.fromkeys(t.strip().upper() for t in value if t.strip()))


class ChatMessageRatingSerializer(serializers.Serializer):
    """Validates the request body for PATCH /api/assistant/messages/<id>/rate."""

    VALID_RATINGS = [ChatMessage.RATING_UP, ChatMessage.RATING_DOWN]

    rating = serializers.IntegerField()

    def validate_rating(self, value: int) -> int:
        """Ensures rating is either 1 (thumbs up) or -1 (thumbs down).

        Args:
            value (int): Rating value.

        Returns:
            int: Validated rating.

        Raises:
            ValidationError: If value is not 1 or -1.
        """
        if value not in self.VALID_RATINGS:
            raise serializers.ValidationError("Rating must be 1 (thumbs up) or -1 (thumbs down).")
        return value
