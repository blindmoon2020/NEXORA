"""Market-data models, gateway, provider routing and quality controls."""
from .models import Candle
from .quality import DataQualityReport, inspect_candles
from .gateway import DataGateway, GatewayResult, MarketDataProvider
from .sqlite_store import SQLiteCandleStore
from .providers import (
    MarketDataProvider as QuoteDataProvider,
    MarketQuote, MarketDataRouter, ProviderRegistry,
    ProviderAttempt, ProviderUnavailableError, RoutedQuote,
)

__all__ = [
    "Candle", "DataQualityReport", "inspect_candles", "DataGateway",
    "GatewayResult", "MarketDataProvider", "SQLiteCandleStore",
    "QuoteDataProvider", "MarketQuote", "MarketDataRouter",
    "ProviderRegistry", "ProviderAttempt", "ProviderUnavailableError",
    "RoutedQuote",
]
