"""
urls.py — URL patterns for apps.crypto (RWA tokenization assistant).

All paths are mounted under /api/crypto/ in flowradar/urls.py.
"""

from django.urls import path

from apps.crypto import views

urlpatterns = [
    # ── Market context ─────────────────────────────────────────────────────────
    path("market-context/", views.CryptoMarketContextView.as_view(), name="crypto-market-context"),
    # ── Session management ─────────────────────────────────────────────────────
    path("sessions/", views.CryptoSessionListCreateView.as_view(), name="crypto-sessions"),
    path(
        "sessions/<int:pk>/",
        views.CryptoSessionDetailView.as_view(),
        name="crypto-session-detail",
    ),
    # ── Chat stream ─────────────────────────────────────────────────────────────
    path(
        "sessions/<int:pk>/chat/",
        views.CryptoChatView.as_view(),
        name="crypto-chat",
    ),
    # ── Document upload ─────────────────────────────────────────────────────────
    path(
        "sessions/<int:pk>/upload/",
        views.CryptoFileUploadView.as_view(),
        name="crypto-upload",
    ),
]
