"""
models.py — Django ORM models for the AI portfolio assistant.

Three models:
  PortfolioPosition — user's current stock/option holdings
  ChatSession       — groups messages from a single conversation
  ChatMessage       — individual turns (user / assistant) within a session
"""

from decimal import Decimal

from django.conf import settings
from django.db import models


class PortfolioPosition(models.Model):
    """A single long or short position held by the user.

    Used to scope dark pool lake queries and build the context block
    that is injected into every Claude API call.
    """

    LONG = "long"
    SHORT = "short"
    POSITION_TYPE_CHOICES = [
        (LONG, "Long"),
        (SHORT, "Short"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="portfolio_positions",
    )
    ticker = models.CharField(max_length=10, db_index=True)
    quantity = models.DecimalField(
        max_digits=14,
        decimal_places=4,
        help_text="Number of shares or contracts.",
    )
    avg_cost = models.DecimalField(
        max_digits=14,
        decimal_places=4,
        help_text="Average cost basis per share/contract.",
    )
    position_type = models.CharField(
        max_length=5,
        choices=POSITION_TYPE_CHOICES,
        default=LONG,
    )
    opened_at = models.DateField()
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "assistant_portfolio_positions"
        ordering = ["ticker"]
        verbose_name = "Portfolio Position"
        verbose_name_plural = "Portfolio Positions"
        unique_together = [("user", "ticker")]

    def __str__(self) -> str:
        return f"{self.user} — {self.position_type.upper()} {self.quantity} {self.ticker} @ {self.avg_cost}"

    @property
    def market_value(self) -> Decimal:
        """Approximate cost-basis market value (quantity × avg_cost)."""
        return self.quantity * self.avg_cost


class PortfolioOptionLeg(models.Model):
    """A single options leg attached to a portfolio position.

    A position may have zero or more legs (calls, puts, spreads, LEAPS, etc.).
    Each leg is independent so mixed strategies like a call spread or a covered
    call can be represented with multiple rows.
    """

    CALL = "call"
    PUT = "put"
    OPTION_TYPE_CHOICES = [
        (CALL, "Call"),
        (PUT, "Put"),
    ]

    position = models.ForeignKey(
        PortfolioPosition,
        on_delete=models.CASCADE,
        related_name="option_legs",
    )
    option_type = models.CharField(
        max_length=4,
        choices=OPTION_TYPE_CHOICES,
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Number of contracts (positive = long, negative = short leg).",
    )
    strike = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Strike price of the option.",
    )
    expiry = models.DateField(
        help_text="Option expiration date.",
    )

    class Meta:
        db_table = "assistant_portfolio_option_legs"
        ordering = ["expiry", "strike"]
        verbose_name = "Portfolio Option Leg"
        verbose_name_plural = "Portfolio Option Legs"

    def __str__(self) -> str:
        return (
            f"{self.position.ticker} "
            f"{self.option_type.upper()} "
            f"x{self.quantity} ${self.strike} exp {self.expiry}"
        )


class ChatSession(models.Model):
    """Groups messages from a single conversation with the portfolio assistant.

    The title is auto-populated from the first user message (truncated).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_sessions",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    title = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "assistant_chat_sessions"
        ordering = ["-created_at"]
        verbose_name = "Chat Session"
        verbose_name_plural = "Chat Sessions"

    def __str__(self) -> str:
        label = self.title or f"Session {self.id}"
        return f"{self.user} — {label} ({self.created_at:%Y-%m-%d})"


class ChatMessage(models.Model):
    """A single turn (user or assistant) within a ChatSession.

    model_used is only populated for assistant messages — it records which
    Claude model (sonnet / opus) generated the response.
    """

    ROLE_USER = "user"
    ROLE_ASSISTANT = "assistant"
    ROLE_CHOICES = [
        (ROLE_USER, "User"),
        (ROLE_ASSISTANT, "Assistant"),
    ]

    RATING_UP = 1
    RATING_DOWN = -1
    RATING_CHOICES = [
        (RATING_UP, "Thumbs up"),
        (RATING_DOWN, "Thumbs down"),
    ]

    session = models.ForeignKey(
        ChatSession,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=12, choices=ROLE_CHOICES)
    content = models.TextField()
    model_used = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Only set on assistant messages: 'sonnet' or 'opus'.",
    )
    user_rating = models.SmallIntegerField(
        null=True,
        blank=True,
        choices=RATING_CHOICES,
        help_text="User feedback: 1 = thumbs up, -1 = thumbs down, null = not rated.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "assistant_chat_messages"
        ordering = ["created_at"]
        verbose_name = "Chat Message"
        verbose_name_plural = "Chat Messages"

    def __str__(self) -> str:
        preview = self.content[:60] + ("…" if len(self.content) > 60 else "")
        return f"[{self.role}] {preview}"
