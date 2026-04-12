"""
urls.py — URL patterns for apps.assistant (AI portfolio assistant).

All paths are mounted under /api/assistant/ in flowradar/urls.py.
"""

from django.urls import path

from apps.assistant import views

urlpatterns = [
    # ── Chat stream ───────────────────────────────────────────────────────────
    path("chat", views.ChatStreamView.as_view(), name="assistant-chat"),
    # ── Session management ────────────────────────────────────────────────────
    path("sessions", views.ChatSessionListView.as_view(), name="assistant-sessions"),
    path(
        "sessions/<int:pk>",
        views.ChatSessionDetailView.as_view(),
        name="assistant-session-detail",
    ),  # ── Message rating ────────────────────────────────────────────────────────────
    path(
        "messages/<int:pk>/rate",
        views.ChatMessageRateView.as_view(),
        name="assistant-message-rate",
    ),  # ── Portfolio CRUD ────────────────────────────────────────────────────────
    path("portfolio", views.PortfolioListView.as_view(), name="assistant-portfolio"),
    path(
        "portfolio/<int:pk>",
        views.PortfolioDetailView.as_view(),
        name="assistant-portfolio-detail",
    ),
    # ── Option legs ───────────────────────────────────────────────────────────
    path(
        "portfolio/<int:position_id>/legs",
        views.PortfolioLegListView.as_view(),
        name="assistant-portfolio-legs",
    ),
    path(
        "portfolio/legs/<int:leg_id>",
        views.PortfolioLegDetailView.as_view(),
        name="assistant-portfolio-leg-detail",
    ),
]
