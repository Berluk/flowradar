"""
urls.py — URL patterns for apps/market.
"""

from django.urls import path

from apps.market import views

urlpatterns = [
    path("market-quotes", views.MarketQuotesView.as_view(), name="market-quotes"),
]
