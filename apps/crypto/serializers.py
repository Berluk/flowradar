"""
serializers.py — DRF serializers for apps.crypto.

Covers:
  CryptoSessionSerializer       — session list / create output
  CryptoMessageSerializer       — message read output
  CryptoSessionDetailSerializer — session + nested messages
  CryptoChatRequestSerializer   — validated input for the chat stream endpoint
"""

from __future__ import annotations

from rest_framework import serializers

from apps.crypto.models import CryptoMessage, CryptoSession
from services.crypto_assistant_service import MODELS


class CryptoMessageSerializer(serializers.ModelSerializer):
    """Read-only serializer for a single conversation turn."""

    class Meta:
        model = CryptoMessage
        fields = ["id", "role", "content", "model_used", "created_at"]
        read_only_fields = ["id", "role", "content", "model_used", "created_at"]


class CryptoSessionSerializer(serializers.ModelSerializer):
    """Serializer for session list and creation response."""

    class Meta:
        model = CryptoSession
        fields = ["id", "title", "market_snapshot", "created_at", "updated_at"]
        read_only_fields = ["id", "title", "market_snapshot", "created_at", "updated_at"]


class CryptoSessionDetailSerializer(serializers.ModelSerializer):
    """Session detail with nested messages."""

    messages = CryptoMessageSerializer(many=True, read_only=True)

    class Meta:
        model = CryptoSession
        fields = ["id", "title", "market_snapshot", "created_at", "updated_at", "messages"]
        read_only_fields = fields


class CryptoChatRequestSerializer(serializers.Serializer):
    """Validated input for POST /api/crypto/sessions/<pk>/chat/."""

    message = serializers.CharField(
        min_length=1,
        max_length=24_000,
        help_text="User message for this turn.",
    )
    model = serializers.ChoiceField(
        choices=list(MODELS.keys()),
        default="sonnet",
        help_text="'sonnet' (default) or 'opus'.",
    )
    locale = serializers.ChoiceField(
        choices=["en", "pl"],
        default="en",
        help_text="Response language: 'en' or 'pl'.",
    )
