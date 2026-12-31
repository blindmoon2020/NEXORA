"""Market-data models, gateway, provider routing, FX and quality controls."""
from .models import Candle
from .postgres_rights_registry import PostgresRightsTrustRegistry
from .postgres_store import (
    MarketObservationCursor, MarketObservationPage,
    PostgresMarketObservation, PostgresMarketObservationStore,
    PostgresMarketObservationWriter,
)
from .quality import DataQualityReport, inspect_candles
from .gateway import DataGateway, GatewayResult, MarketDataProvider
from .sqlite_store import SQLiteCandleStore
from .entitlements import (
    DataEntitlement, DataEntitlementDecision, DataEntitlementError,
    DataUsePurpose, EntitlementStatus, EntitlementAwareDataGateway,
    EntitlementAwareCandleStore,
    evaluate_data_entitlement, PostgresDataEntitlementResolver,
)
from .providers import (
    MarketDataProvider as QuoteDataProvider,
    MarketQuote, MarketDataRouter, ProviderRegistry,
    ProviderAttempt, ProviderUnavailableError, RoutedQuote,
)
from .fx import (
    FxQuote, FxRateProvider, FxConversionAttempt, FxConversionResult,
    FxConversionError, FxProviderRegistry, FxConversionService,
)
from .instruments import (
    Instrument, Venue, InstrumentRegistry, UnknownInstrumentError,
    UnverifiedInstrumentError,
)
from .news import (
    NewsItem, CalendarEvent, CalendarSnapshot, CalendarCoverage, EventImpact,
    EventRiskDecision, parse_feed, evaluate_event_risk,
)

__all__ = [
    "Candle", "MarketObservationCursor", "MarketObservationPage",
    "PostgresMarketObservation", "PostgresMarketObservationStore",
    "PostgresMarketObservationWriter", "PostgresRightsTrustRegistry", "DataQualityReport", "inspect_candles", "DataGateway",
    "GatewayResult", "MarketDataProvider", "SQLiteCandleStore",
    "DataEntitlement", "DataEntitlementDecision", "DataEntitlementError",
    "DataUsePurpose", "EntitlementStatus", "EntitlementAwareDataGateway",
    "EntitlementAwareCandleStore",
    "evaluate_data_entitlement", "PostgresDataEntitlementResolver",
    "QuoteDataProvider", "MarketQuote", "MarketDataRouter",
    "ProviderRegistry", "ProviderAttempt", "ProviderUnavailableError",
    "RoutedQuote", "Instrument", "Venue", "InstrumentRegistry",
    "UnknownInstrumentError", "UnverifiedInstrumentError",
    "FxQuote", "FxRateProvider", "FxConversionAttempt", "FxConversionResult",
    "FxConversionError", "FxProviderRegistry", "FxConversionService", "NewsItem",
    "CalendarEvent", "CalendarSnapshot", "CalendarCoverage", "EventImpact",
    "EventRiskDecision", "parse_feed", "evaluate_event_risk",
]
