"""
Migration: replace single option_* scalar fields on PortfolioPosition with
the new PortfolioOptionLeg model (many legs per position).
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assistant", "0002_portfolioposition_options"),
    ]

    operations = [
        # ── Remove the scalar option fields added in 0002 ─────────────────────
        migrations.RemoveField(
            model_name="portfolioposition",
            name="option_type",
        ),
        migrations.RemoveField(
            model_name="portfolioposition",
            name="option_strike",
        ),
        migrations.RemoveField(
            model_name="portfolioposition",
            name="option_expiry",
        ),
        # ── Add the new PortfolioOptionLeg model ──────────────────────────────
        migrations.CreateModel(
            name="PortfolioOptionLeg",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "option_type",
                    models.CharField(
                        choices=[("call", "Call"), ("put", "Put")],
                        max_length=4,
                    ),
                ),
                (
                    "quantity",
                    models.DecimalField(
                        decimal_places=2,
                        help_text="Number of contracts (positive = long, negative = short leg).",
                        max_digits=10,
                    ),
                ),
                (
                    "strike",
                    models.DecimalField(
                        decimal_places=2,
                        help_text="Strike price of the option.",
                        max_digits=10,
                    ),
                ),
                (
                    "expiry",
                    models.DateField(help_text="Option expiration date."),
                ),
                (
                    "position",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="option_legs",
                        to="assistant.portfolioposition",
                    ),
                ),
            ],
            options={
                "verbose_name": "Portfolio Option Leg",
                "verbose_name_plural": "Portfolio Option Legs",
                "db_table": "assistant_portfolio_option_legs",
                "ordering": ["expiry", "strike"],
            },
        ),
    ]
