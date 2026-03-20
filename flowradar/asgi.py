"""
asgi.py — ASGI entry point for FlowRadar (Django 5+).

Replaces backend/main.py after Phase 3 completes.
Start with: uvicorn flowradar.asgi:application --port 8000 --reload
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "flowradar.settings.development")

application = get_asgi_application()
