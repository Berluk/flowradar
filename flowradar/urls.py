"""
urls.py — Root URL configuration for FlowRadar (Django).

All /api/* prefixes are preserved so the Vue frontend requires zero changes.
New Django Admin is added at /admin/.

Chart static files are served from disk:
  /api/charts/main/*   → charts_whale/

  /api/charts/beta/*   → charts_whale_beta/
"""

from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from django.views.static import serve


def health(_request):
    """GET /api/health — simple liveness probe (replaces FastAPI /api/health)."""
    return JsonResponse({"status": "ok", "service": "flowradar-django"})


urlpatterns = [
    # ── Django Admin ───────────────────────────────────────────────────────────
    path("admin/", admin.site.urls),
    # ── Health check (same URL as FastAPI — no FE changes needed) ─────────────
    path("api/health", health),
    # ── Auth endpoints (Phase 2) ───────────────────────────────────────────────
    path("api/auth/", include("apps.accounts.urls")),
    # ── Analysis + History endpoints (Phase 3) ────────────────────────────────
    path("api/", include("apps.analysis.urls")),
    # ── Lake upload + status endpoints (Phase 3) ──────────────────────────────
    path("api/", include("apps.lake.urls")),
    # ── Market quotes (Phase 3) ───────────────────────────────────────────────
    path("api/", include("apps.market.urls")),
    # ── AI interpretation (Phase 3) ───────────────────────────────────────────
    path("api/", include("apps.ai.urls")),
    # ── OI Swing scanner (Phase 3) ────────────────────────────────────────────
    path("api/v1/", include("apps.oi_swing.urls")),
    # ── Portfolio AI Assistant (Phase 5) ──────────────────────────────────────
    path("api/assistant/", include("apps.assistant.urls")),
    # ── Watchlist (per-user DB-persisted ticker list) ──────────────────────────
    path("api/", include("apps.watchlist.urls")),
    # ── Margin Risk Calculator ─────────────────────────────────────────────────
    path("api/", include("apps.margin.urls")),
    # ── Earnings Analyzer ─────────────────────────────────────────────────────
    path("api/earnings/", include("apps.earnings.urls")),
    # ── Crypto / RWA tokenization assistant ────────────────────────────────────────
    path("api/crypto/", include("apps.crypto.urls")),
    # ── Chart static files (served by Django in dev, nginx/WhiteNoise in prod) ─
    path(
        "api/charts/main/<path:path>",
        serve,
        {"document_root": settings.CHARTS_DIR["main"]},
    ),
    path(
        "api/charts/beta/<path:path>",
        serve,
        {"document_root": settings.CHARTS_DIR["beta"]},
    ),
]
