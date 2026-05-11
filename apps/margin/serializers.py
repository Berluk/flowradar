"""serializers.py — Serializers for the margin risk calculator."""

from rest_framework import serializers

from .models import MarginAccount, MarginPosition


class MarginPositionSerializer(serializers.ModelSerializer):
    """Read/write serializer for a single margin position."""

    class Meta:
        model = MarginPosition
        fields = [
            "id",
            "ticker",
            "position_type",
            "quantity",
            "current_price",
            "mm_rate",
            "currency",
            "fx_rate",
            "notes",
        ]


class MarginAccountSerializer(serializers.ModelSerializer):
    """Read/write serializer for a margin account, including nested positions."""

    positions = MarginPositionSerializer(many=True, read_only=True)

    class Meta:
        model = MarginAccount
        fields = ["id", "name", "elv", "cash", "positions", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]


class ExtraPositionSerializer(serializers.Serializer):
    """One simulated (not persisted) position passed to the stress test."""

    ticker = serializers.CharField(max_length=16)
    position_type = serializers.ChoiceField(choices=["STOCK", "LEAPS"])
    quantity = serializers.DecimalField(max_digits=14, decimal_places=4)
    current_price = serializers.DecimalField(max_digits=14, decimal_places=4)
    mm_rate = serializers.DecimalField(max_digits=5, decimal_places=4, default="0.25")
    fx_rate = serializers.DecimalField(max_digits=12, decimal_places=6, default="1.0")


class StressTestInputSerializer(serializers.Serializer):
    """Validates the list of price-shock steps sent to the stress test endpoint."""

    scenario_steps = serializers.ListField(
        child=serializers.FloatField(min_value=-99.0, max_value=-1.0),
        min_length=1,
        max_length=30,
        default=[-5, -10, -15, -20, -25, -30, -35, -40, -45, -50],
    )
    extra_positions = ExtraPositionSerializer(many=True, required=False, default=list)


class ScenarioRowSerializer(serializers.Serializer):
    """One row in the stress test scenario table."""

    shock_pct = serializers.FloatField()
    new_elv = serializers.FloatField()
    new_mm = serializers.FloatField()
    new_exliq = serializers.FloatField()
    exliq_change = serializers.FloatField()


class StressTestResultSerializer(serializers.Serializer):
    """Full stress test result returned from StressTestView."""

    summary = serializers.DictField()
    critical_shock_pct = serializers.FloatField(allow_null=True)
    critical_price_per_position = serializers.ListField(child=serializers.DictField())
    scenarios = ScenarioRowSerializer(many=True)
    risk_level = serializers.CharField()
