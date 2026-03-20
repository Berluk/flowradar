"""
urls.py — URL patterns for apps/analysis.

All prefixes match the FastAPI router exactly so the Vue frontend needs
zero URL changes.
"""

from django.urls import path

from apps.analysis import views

urlpatterns = [
    # ── History CRUD ──────────────────────────────────────────────────────────
    path("history", views.HistoryListView.as_view(), name="history-list"),
    path("history/<int:pk>", views.HistoryDetailView.as_view(), name="history-detail"),
    # ── Main + Legacy analysis SSE ────────────────────────────────────────────
    path(
        "analysis/run/<str:mode>",
        views.AnalysisStreamView.as_view(),
        name="analysis-stream",
    ),
    # ── Beta analysis SSE ─────────────────────────────────────────────────────
    path("analysis/beta/run", views.BetaAnalysisStreamView.as_view(), name="analysis-beta-run"),
    path(
        "analysis/beta/validate",
        views.BetaValidatorStreamView.as_view(),
        name="analysis-beta-validate",
    ),
    path("analysis/beta/compare", views.BetaCompareView.as_view(), name="analysis-beta-compare"),
]
