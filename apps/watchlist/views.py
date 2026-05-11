"""
views.py — Watchlist API endpoints.

Endpoints:
  GET    /api/watchlist/      → list all items for the authenticated user
  POST   /api/watchlist/      → add a ticker (body: {sym, name, sector, emoji})
  DELETE /api/watchlist/{sym}/ → remove a ticker
"""

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import WatchlistItem
from .serializers import WatchlistItemSerializer


class WatchlistView(APIView):
    """GET /api/watchlist/ and POST /api/watchlist/."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Return all watchlist items for the authenticated user."""
        items = WatchlistItem.objects.filter(user=request.user)
        serializer = WatchlistItemSerializer(items, many=True)
        return Response(serializer.data)

    def post(self, request: Request) -> Response:
        """Add a ticker to the watchlist. Idempotent — returns 200 if already present."""
        serializer = WatchlistItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        item, created = WatchlistItem.objects.get_or_create(
            user=request.user,
            sym=serializer.validated_data["sym"],
            defaults={
                "name": serializer.validated_data.get("name", serializer.validated_data["sym"]),
                "sector": serializer.validated_data.get("sector", "Custom"),
                "emoji": serializer.validated_data.get("emoji", "⭐"),
            },
        )
        out_serializer = WatchlistItemSerializer(item)
        return Response(
            out_serializer.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WatchlistDetailView(APIView):
    """DELETE /api/watchlist/{sym}/."""

    permission_classes = [IsAuthenticated]

    def delete(self, request: Request, sym: str) -> Response:
        """Remove a ticker from the watchlist. Returns 204 even if not found."""
        WatchlistItem.objects.filter(user=request.user, sym=sym.upper()).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
