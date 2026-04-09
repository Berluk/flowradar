"""
urls.py — URL patterns for apps/ai.
"""

from django.urls import path

from apps.ai import views

urlpatterns = [
    path("ai/interpret", views.AiInterpretView.as_view(), name="ai-interpret"),
    path("ai/save/<int:run_id>", views.AiSaveView.as_view(), name="ai-save"),
]
