"""
Migration: add option_type, option_strike, option_expiry to PortfolioPosition.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assistant", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="portfolioposition",
            name="option_type",
            field=models.CharField(
                blank=True,
                choices=[("call", "Call"), ("put", "Put")],
                default="",
                help_text="Option leg type: 'call', 'put', or blank if no options.",
                max_length=4,
            ),
        ),
        migrations.AddField(
            model_name="portfolioposition",
            name="option_strike",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Option strike price. Only relevant if option_type is set.",
                max_digits=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="portfolioposition",
            name="option_expiry",
            field=models.DateField(
                blank=True,
                help_text="Option expiration date.",
                null=True,
            ),
        ),
    ]
