"""
serializers.py — DRF serializers for apps/analysis.

Replaces the Pydantic RunSchema from backend/routers/history.py.
"""

from __future__ import annotations

from rest_framework import serializers

from apps.analysis.models import AnalysisRun


class AnalysisRunSerializer(serializers.ModelSerializer):
    """Full serializer for AnalysisRun — used in list and detail views."""

    run_at = serializers.DateTimeField(format="%Y-%m-%dT%H:%M:%S.%fZ", read_only=True)

    class Meta:
        model = AnalysisRun
        fields = [
            "id",
            "run_at",
            "ticker",
            "mode",
            "min_dom",
            "chart_path",
            "status",
            "summary_json",
            "ai_interpretation",
        ]
        read_only_fields = ["id", "run_at"]
