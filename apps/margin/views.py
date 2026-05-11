"""views.py — Margin risk calculator API endpoints.

Endpoints:
  GET   /api/margin/account/            → get (or create) the user's margin account
  PATCH /api/margin/account/            → update name, elv, cash
  GET   /api/margin/positions/          → list all positions for the user's account
  POST  /api/margin/positions/          → create a new position
  PATCH /api/margin/positions/<pk>/     → partial update a position
  DELETE /api/margin/positions/<pk>/    → delete a position
  POST  /api/margin/stress-test/        → run stateless stress test (no DB writes)
"""

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from services.margin_service import compute_stress_test

from .models import MarginAccount, MarginPosition
from .serializers import (
    MarginAccountSerializer,
    MarginPositionSerializer,
    StressTestInputSerializer,
    StressTestResultSerializer,
)


class MarginAccountView(APIView):
    """GET /api/margin/account/ and PATCH /api/margin/account/."""

    permission_classes = [IsAuthenticated]

    def _get_account(self, request: Request) -> MarginAccount:
        """Return or create the single margin account for the authenticated user."""
        account, _ = MarginAccount.objects.get_or_create(
            user=request.user,
            defaults={"name": "My Portfolio", "elv": 0, "cash": 0},
        )
        return account

    def get(self, request: Request) -> Response:
        """Return the user's margin account including all nested positions."""
        account = self._get_account(request)
        serializer = MarginAccountSerializer(account)
        return Response(serializer.data)

    def patch(self, request: Request) -> Response:
        """Partial update of name, elv, or cash on the user's margin account."""
        account = self._get_account(request)
        serializer = MarginAccountSerializer(account, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class MarginPositionView(APIView):
    """GET /api/margin/positions/ and POST /api/margin/positions/."""

    permission_classes = [IsAuthenticated]

    def _get_account(self, request: Request) -> MarginAccount:
        account, _ = MarginAccount.objects.get_or_create(
            user=request.user,
            defaults={"name": "My Portfolio", "elv": 0, "cash": 0},
        )
        return account

    def get(self, request: Request) -> Response:
        """List all positions for the authenticated user's account."""
        account = self._get_account(request)
        positions = account.positions.all()
        serializer = MarginPositionSerializer(positions, many=True)
        return Response(serializer.data)

    def post(self, request: Request) -> Response:
        """Create a new position inside the user's margin account."""
        account = self._get_account(request)
        serializer = MarginPositionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(account=account)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class MarginPositionDetailView(APIView):
    """PATCH /api/margin/positions/<pk>/ and DELETE /api/margin/positions/<pk>/."""

    permission_classes = [IsAuthenticated]

    def _get_position(self, request: Request, pk: int) -> MarginPosition | None:
        """Fetch position only if it belongs to the authenticated user's account."""
        return MarginPosition.objects.filter(
            pk=pk,
            account__user=request.user,
        ).first()

    def patch(self, request: Request, pk: int) -> Response:
        """Partial update of quantity, price, mm_rate, or notes on a position."""
        position = self._get_position(request, pk)
        if position is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = MarginPositionSerializer(position, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request: Request, pk: int) -> Response:
        """Delete a position. Verifies ownership before deleting."""
        position = self._get_position(request, pk)
        if position is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        position.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class StressTestView(APIView):
    """POST /api/margin/stress-test/ — stateless margin call simulation."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        """Run a price shock stress test for the authenticated user's portfolio.

        Reads positions and account state from the DB, computes results on-the-fly,
        and returns without writing anything to the database.
        """
        input_serializer = StressTestInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        scenario_steps: list[float] = input_serializer.validated_data["scenario_steps"]
        extra_positions: list[dict] = input_serializer.validated_data.get("extra_positions", [])

        account = MarginAccount.objects.filter(user=request.user).first()
        if account is None:
            return Response({"detail": "No positions found."}, status=status.HTTP_400_BAD_REQUEST)

        positions_qs = account.positions.all()
        if not positions_qs.exists():
            return Response({"detail": "No positions found."}, status=status.HTTP_400_BAD_REQUEST)

        positions_dicts = list(
            positions_qs.values(
                "ticker", "position_type", "quantity", "current_price", "mm_rate", "fx_rate"
            )
        )

        # Append simulated positions (not in DB) sent from the frontend
        for ep in extra_positions:
            positions_dicts.append(
                {
                    "ticker": str(ep["ticker"]),
                    "position_type": str(ep["position_type"]),
                    "quantity": ep["quantity"],
                    "current_price": ep["current_price"],
                    "mm_rate": ep.get("mm_rate", "0.25"),
                    "fx_rate": ep.get("fx_rate", "1.0"),
                }
            )

        result = compute_stress_test(
            positions=positions_dicts,
            elv=account.elv,
            cash=account.cash,
            scenario_steps=scenario_steps,
        )

        out_serializer = StressTestResultSerializer(result)
        return Response(out_serializer.data)
