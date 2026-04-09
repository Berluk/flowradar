"""
urls.py — URL patterns for apps/lake.
"""

from django.urls import path

from apps.lake import views

urlpatterns = [
    # ── Data readiness (NYSE-calendar-aware) ───────────────────────────────────
    path("readiness", views.ReadinessView.as_view(), name="readiness"),
    # ── Lake status ────────────────────────────────────────────────────────────
    path("lake/status", views.LakeStatusView.as_view(), name="lake-status"),
    # ── Lake upload ──────────────────────────────────────────────────────────────────────
    path("lake/upload/<str:mode>", views.LakeUploadView.as_view(), name="lake-upload"),
    # ── Beta lake ──────────────────────────────────────────────────────────────
    path("lake/beta/status", views.BetaLakeStatusView.as_view(), name="lake-beta-status"),
    path("lake/beta/upload", views.BetaLakeUploadView.as_view(), name="lake-beta-upload"),
]
