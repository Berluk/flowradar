"""
urls.py — URL patterns for apps/lake.
"""

from django.urls import path

from apps.lake import views

urlpatterns = [
    # ── Lake status ────────────────────────────────────────────────────────────
    path("lake/status", views.LakeStatusView.as_view(), name="lake-status"),
    # ── Lake upload (main + legacy share one view, mode injected from URL) ────
    path("lake/upload/<str:mode>", views.LakeUploadView.as_view(), name="lake-upload"),
    # ── Beta lake ──────────────────────────────────────────────────────────────
    path("lake/beta/status", views.BetaLakeStatusView.as_view(), name="lake-beta-status"),
    path("lake/beta/upload", views.BetaLakeUploadView.as_view(), name="lake-beta-upload"),
]
