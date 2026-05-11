"""
urls.py — URL patterns for the margin risk calculator application.

Mounted at /api/ in flowradar/urls.py.

Endpoints:
  GET   /api/margin/account/           → MarginAccountView.get
  PATCH /api/margin/account/           → MarginAccountView.patch
  GET   /api/margin/positions/         → MarginPositionView.get
  POST  /api/margin/positions/         → MarginPositionView.post
  PATCH /api/margin/positions/<pk>/    → MarginPositionDetailView.patch
  DELETE /api/margin/positions/<pk>/   → MarginPositionDetailView.delete
  POST  /api/margin/stress-test/       → StressTestView.post
"""

from django.urls import path

from .views import MarginAccountView, MarginPositionDetailView, MarginPositionView, StressTestView

urlpatterns = [
    path("margin/account/", MarginAccountView.as_view(), name="margin-account"),
    path("margin/positions/", MarginPositionView.as_view(), name="margin-positions"),
    path(
        "margin/positions/<int:pk>/",
        MarginPositionDetailView.as_view(),
        name="margin-position-detail",
    ),
    path("margin/stress-test/", StressTestView.as_view(), name="margin-stress-test"),
]
