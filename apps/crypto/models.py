"""
models.py — Django ORM models for the crypto / RWA tokenization assistant.

Three models:
  CryptoSession     — groups messages from a single thematic conversation
  CryptoSessionFile — optional document uploaded into a session (PDF, TXT, DOCX)
  CryptoMessage     — individual turns (user / assistant) within a session
"""

from django.conf import settings
from django.db import models


class CryptoSession(models.Model):
    """A single tokenization / RWA thematic conversation session.

    The market_snapshot field persists the live market context (token prices,
    TVL, Fear & Greed) captured at session creation so the system prompt can
    always be rebuilt consistently even when the live APIs are unavailable.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="crypto_sessions",
    )
    title = models.CharField(
        max_length=255,
        help_text="Auto-generated from the first user message (first 80 chars).",
    )
    market_snapshot = models.JSONField(
        default=dict,
        help_text="Market context dict at session creation (tokens, TVL, F&G).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    summary = models.TextField(
        blank=True,
        default="",
        help_text="Auto-generated Claude summary of this session. Injected as cross-chat context.",
    )
    summary_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the summary was last regenerated.",
    )

    class Meta:
        db_table = "crypto_sessions"
        ordering = ["-updated_at"]
        verbose_name = "Crypto Session"
        verbose_name_plural = "Crypto Sessions"

    def __str__(self) -> str:
        return f"{self.user} — {self.title[:60]}"


class CryptoSessionFile(models.Model):
    """A document uploaded into a CryptoSession for context injection.

    Extracted text is injected into the conversation as a user turn prefixed
    with ``=== DOCUMENT: filename ===`` — identical to the earnings assistant
    convention. No raw_text field is stored here; the text flows naturally
    into CryptoMessage records.
    """

    FORMAT_PDF = "pdf"
    FORMAT_TXT = "txt"
    FORMAT_DOCX = "docx"
    FORMAT_MD = "md"

    FORMAT_CHOICES = [
        (FORMAT_PDF, "PDF"),
        (FORMAT_TXT, "TXT"),
        (FORMAT_DOCX, "DOCX"),
        (FORMAT_MD, "Markdown"),
    ]

    session = models.ForeignKey(
        CryptoSession,
        on_delete=models.CASCADE,
        related_name="files",
    )
    file_name = models.CharField(max_length=255)
    file_path = models.CharField(max_length=512)
    file_format = models.CharField(max_length=4, choices=FORMAT_CHOICES)
    file_size_kb = models.IntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "crypto_session_files"
        ordering = ["uploaded_at"]
        verbose_name = "Crypto Session File"
        verbose_name_plural = "Crypto Session Files"

    def __str__(self) -> str:
        return f"{self.session_id} — {self.file_name}"


class CryptoMessage(models.Model):
    """A single turn in a CryptoSession conversation.

    Role is either 'user' or 'assistant'. The model_used field records which
    Claude variant generated the assistant turn.
    """

    ROLE_USER = "user"
    ROLE_ASSISTANT = "assistant"
    ROLE_CHOICES = [
        (ROLE_USER, "User"),
        (ROLE_ASSISTANT, "Assistant"),
    ]

    session = models.ForeignKey(
        CryptoSession,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    content = models.TextField()
    model_used = models.CharField(
        max_length=30,
        blank=True,
        default="",
        help_text="Anthropic model ID for assistant turns, e.g. 'claude-sonnet-4-6'.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "crypto_messages"
        ordering = ["created_at"]
        verbose_name = "Crypto Message"
        verbose_name_plural = "Crypto Messages"

    def __str__(self) -> str:
        return f"[{self.role}] session={self.session_id} — {self.content[:60]}"
