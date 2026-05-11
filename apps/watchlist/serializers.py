"""serializers.py — WatchlistItem serializer."""

from rest_framework import serializers

from .models import WatchlistItem

_TICKER_REGEX = r"^[A-Z]{1,8}$"


class WatchlistItemSerializer(serializers.ModelSerializer):
    """Read/write serializer for WatchlistItem."""

    sym = serializers.RegexField(
        regex=_TICKER_REGEX,
        max_length=8,
        error_messages={"invalid": "Ticker must be 1–8 uppercase letters."},
    )

    class Meta:
        model = WatchlistItem
        fields = ["sym", "name", "sector", "emoji", "added_at"]
        read_only_fields = ["added_at"]
