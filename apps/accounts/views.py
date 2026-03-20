"""
views.py — Auth endpoint views for the accounts application.

Endpoints implemented here:
  POST /api/auth/register   → RegisterView
  POST /api/auth/login      → LoginView
  POST /api/auth/token/refresh → simplejwt TokenRefreshView (re-exported via urls.py)
  GET  /api/auth/me         → MeView (requires JWT)
"""

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from .serializers import LoginSerializer, RegisterSerializer, UserSerializer

User = get_user_model()


class RegisterView(APIView):
    """POST /api/auth/register — Create a new user account and return JWT tokens.

    Request body:
        email (str): Valid email address.
        username (str): Unique display name.
        password (str): Min 8 characters.
        password_confirm (str): Must match password.

    Returns:
        201: {"user": {...}, "access": "...", "refresh": "..."}
        400: Validation errors.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "user": UserSerializer(user).data,
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    """POST /api/auth/login — Authenticate and return JWT tokens.

    Request body:
        email (str): Registered email address.
        password (str): Account password.

    Returns:
        200: {"user": {...}, "access": "...", "refresh": "..."}
        400: Invalid credentials.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "user": UserSerializer(user).data,
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            }
        )


class MeView(APIView):
    """GET /api/auth/me — Return the current authenticated user's profile.

    Returns:
        200: UserSerializer data.
        401: Missing or invalid JWT.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(UserSerializer(request.user).data)
