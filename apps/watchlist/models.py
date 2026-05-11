"""
models.py — WatchlistItem model.

Each row represents one ticker saved by a specific user.
Metadata (name, sector, emoji) is resolved client-side from the tickers registry
and stored here so the API can return rich data without re-resolving it.
"""

from django.conf import settings
from django.db import models


class WatchlistItem(models.Model):
    """One ticker in a user's watchlist."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="watchlist_items",
    )
    sym = models.CharField(max_length=8, help_text="Ticker symbol (uppercase, 1–8 chars).")
    name = models.CharField(max_length=128, help_text="Company or ETF name.")
    sector = models.CharField(max_length=64, default="Custom")
    emoji = models.CharField(max_length=8, default="⭐")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "watchlist_items"
        unique_together = [("user", "sym")]
        ordering = ["added_at"]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.sym}"
