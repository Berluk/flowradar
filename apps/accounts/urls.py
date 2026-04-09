"""
urls.py — URL patterns for the accounts application.

Mounted at /api/auth/ in flowradar/urls.py.

Endpoints:
  POST /api/auth/register        → RegisterView
  POST /api/auth/login           → LoginView
  POST /api/auth/token/refresh   → simplejwt TokenRefreshView
  GET  /api/auth/me              → MeView
"""

from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import LoginView, MeView, RegisterView

urlpatterns = [
    path("register", RegisterView.as_view(), name="auth-register"),
    path("login", LoginView.as_view(), name="auth-login"),
    path("token/refresh", TokenRefreshView.as_view(), name="auth-token-refresh"),
    path("me", MeView.as_view(), name="auth-me"),
]
