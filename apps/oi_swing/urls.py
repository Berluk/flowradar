"""
urls.py — URL patterns for apps/oi_swing.
"""

from django.urls import path

from apps.oi_swing import views

urlpatterns = [
    path("swing/files", views.SwingFilesView.as_view(), name="swing-files"),
    path("swing/scan", views.SwingScanView.as_view(), name="swing-scan"),
    path(
        "swing/scan-from-disk", views.SwingScanFromDiskView.as_view(), name="swing-scan-from-disk"
    ),
    path("swing/analyze/batch", views.SwingAnalyzeBatchView.as_view(), name="swing-analyze-batch"),
    path(
        "swing/analyze/ticker", views.SwingAnalyzeTickerView.as_view(), name="swing-analyze-ticker"
    ),
    path("swing/search", views.SwingSearchView.as_view(), name="swing-search"),
    path(
        "swing/search/analyze", views.SwingSearchAnalyzeView.as_view(), name="swing-search-analyze"
    ),
]
