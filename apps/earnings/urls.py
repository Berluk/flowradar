"""
urls.py — URL patterns for apps.earnings.
"""

from django.urls import path

from apps.earnings.views import (
    EarningsAnalysisDetailView,
    EarningsAnalyzeView,
    EarningsChatCreateView,
    EarningsChatSessionDetailView,
    EarningsChatSessionListView,
    EarningsReportDetailView,
    EarningsReportListCreateView,
    EarningsStreamView,
)

urlpatterns = [
    path("reports/", EarningsReportListCreateView.as_view()),
    path("reports/<int:pk>/", EarningsReportDetailView.as_view()),
    path("reports/<int:pk>/analyze/", EarningsAnalyzeView.as_view()),
    path("reports/<int:pk>/stream/", EarningsStreamView.as_view()),
    path("reports/<int:pk>/analysis/", EarningsAnalysisDetailView.as_view()),
    path("reports/<int:pk>/chat/", EarningsChatCreateView.as_view()),
    path("reports/<int:pk>/sessions/", EarningsChatSessionListView.as_view()),
    path("sessions/<int:session_id>/", EarningsChatSessionDetailView.as_view()),
]
