"""
urls.py — URL patterns for the watchlist application.

Mounted at /api/ in flowradar/urls.py.

Endpoints:
  GET    /api/watchlist/       → WatchlistView.get
  POST   /api/watchlist/       → WatchlistView.post
  DELETE /api/watchlist/{sym}/ → WatchlistDetailView.delete
"""

from django.urls import path

from .views import WatchlistDetailView, WatchlistView

urlpatterns = [
    path("watchlist/", WatchlistView.as_view(), name="watchlist-list"),
    path("watchlist/<str:sym>/", WatchlistDetailView.as_view(), name="watchlist-detail"),
]
