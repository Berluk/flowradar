"""models.py — MarginAccount and MarginPosition models for margin risk calculator."""

from decimal import Decimal

from django.conf import settings
from django.db import models


class MarginAccount(models.Model):
    """Per-user margin account state: ELV and cash balance.

    Each user has exactly one account (get_or_create pattern in views).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="margin_accounts",
    )
    name = models.CharField(max_length=64, default="My Portfolio")
    elv = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Equity with Loan Value — total account equity reported by IBKR.",
    )
    cash = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Cash / free buying power. Negative = margin debt.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "margin_accounts"
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return f"{self.user} — {self.name}"


class MarginPosition(models.Model):
    """Individual stock or LEAPS position inside a MarginAccount."""

    STOCK = "STOCK"
    LEAPS = "LEAPS"
    POSITION_TYPE_CHOICES = [
        (STOCK, "Stock"),
        (LEAPS, "LEAPS"),
    ]

    CURRENCY_CHOICES = [
        ("USD", "USD"),
        ("EUR", "EUR"),
        ("GBP", "GBP"),
        ("JPY", "JPY"),
        ("CHF", "CHF"),
        ("CAD", "CAD"),
        ("AUD", "AUD"),
        ("HKD", "HKD"),
        ("SGD", "SGD"),
        ("SEK", "SEK"),
    ]

    account = models.ForeignKey(
        MarginAccount,
        on_delete=models.CASCADE,
        related_name="positions",
    )
    ticker = models.CharField(max_length=16)
    position_type = models.CharField(
        max_length=8,
        choices=POSITION_TYPE_CHOICES,
        default=STOCK,
    )
    quantity = models.DecimalField(
        max_digits=14,
        decimal_places=4,
        help_text="Number of shares (STOCK) or contracts (LEAPS).",
    )
    current_price = models.DecimalField(
        max_digits=14,
        decimal_places=4,
        help_text="Current market price per share or LEAPS premium per contract.",
    )
    mm_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal("0.25"),
        help_text="Maintenance margin rate (e.g. 0.25 = 25%). Ignored for LEAPS.",
    )
    currency = models.CharField(
        max_length=3,
        choices=CURRENCY_CHOICES,
        default="USD",
        help_text="Currency of the position's price (e.g. JPY for Japanese stocks).",
    )
    fx_rate = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        default=Decimal("1.0"),
        help_text="FX rate: how many USD = 1 unit of currency. USD positions use 1.0.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "margin_positions"
        ordering = ["ticker"]

    def __str__(self) -> str:
        return f"{self.ticker} ({self.position_type}) — {self.account}"
