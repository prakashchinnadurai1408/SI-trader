"""Broker core types and adapter base class for SI-Trader.

Single source of truth for order/position/config abstractions shared by all
broker adapters (OpenAlgo, Kite Connect, Fenix, Zerodha, HDFC, ...).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum

class OrderSide(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"
    SLM = "SLM"


class ProductType(Enum):
    CNC = "CNC"   # Cash and Carry - delivery (SI-Trader default)
    NRML = "NRML"  # Futures / options carry-forward
    MIS = "MIS"    # Intraday


class OrderStatus(Enum):
    OPEN = "OPEN"
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    COMPLETE = "COMPLETE"


class BrokerPlatform(Enum):
    """Supported broker gateways."""
    PAPER = "paper"
    ZERODHA_KITE = "zerodha_kite"
    OPEN_ALGO = "open_algo"        # Multi-broker gateway (AGPL v3.0)
    FENIX = "fenix"                # Lightweight multi-broker (15+)
    HDFC_SECURITIES = "hdfc_securities"
    ANGEL_ONE = "angel_one"
    UPSTOX = "upstox"
    FYERS = "fyers"


class Exchange(Enum):
    """Stock exchanges supported for multi-asset trading."""
    NSE = "NSE"        # National Stock Exchange - equity, F&O
    BSE = "BSE"        # Bombay Stock Exchange - equity
    NSE_FO = "NSE_FO"  # NSE Futures & Options
    BSE_FO = "BSE_FO"  # BSE Futures & Options
    MCX = "MCX"        # Multi Commodity Exchange - commodities
    CURRENCY = "CURRENCY"  # Currency derivatives


class AssetClass(Enum):
    """Asset class classification."""
    EQUITY = "EQUITY"        # Stocks/shares
    FUTURES = "FUTURES"      # Futures contracts
    OPTIONS = "OPTIONS"      # Options contracts
    COMMODITY = "COMMODITY"  # Commodities (gold, crude, etc.)
    CURRENCY = "CURRENCY"    # Currency pairs (USDINR, etc.)
    INDEX = "INDEX"          # Index (Nifty, BankNifty, etc.)


@dataclass
class BrokerConfig:
    """Broker API credentials and settings."""
    platform: BrokerPlatform = BrokerPlatform.ZERODHA_KITE
    client_id: str = ""
    api_key: str = ""
    secret_key: str = ""
    access_token: str = ""
    redirect_uri: str = ""
    base_url: str = ""
    enable_auto_order: bool = False
    static_ip_required: bool = True
    api_timeout: int = 30
    rate_limit_per_minute: int = 60


@dataclass
class OrderRequest:
    """Standardised order specification."""
    symbol: str
    action: OrderSide = OrderSide.BUY
    quantity: int = 1
    price: Optional[float] = None
    order_type: OrderType = OrderType.MARKET
    product: ProductType = ProductType.CNC
    validity: str = "DAY"
    tag: Optional[str] = None
    strategy_id: Optional[str] = None
    stop_loss: Optional[float] = None
    target: Optional[float] = None
    exchange: Exchange = Exchange.NSE
    asset_class: AssetClass = AssetClass.EQUITY


@dataclass
class OrderResponse:
    """Broker execution result."""
    order_id: str
    algo_id: str
    status: OrderStatus = OrderStatus.OPEN
    filled_quantity: int = 0
    average_price: float = 0.0
    brokerage: float = 0.0
    exchange: Exchange = Exchange.NSE
    timestamp: Optional[str] = None
    error_message: Optional[str] = None
    asset_class: AssetClass = AssetClass.EQUITY

    @property
    def is_filled(self) -> bool:
        return self.status in (OrderStatus.FILLED, OrderStatus.COMPLETE)

    @property
    def total_value(self) -> float:
        return self.filled_quantity * self.average_price


@dataclass
class Position:
    """Current holding in a stock."""
    symbol: str
    quantity: int
    average_price: float
    current_price: float = 0.0
    pnl: float = 0.0
    pnl_percent: float = 0.0
    product: ProductType = ProductType.CNC
    exchange: Exchange = Exchange.NSE
    asset_class: AssetClass = AssetClass.EQUITY

    @property
    def total_value(self) -> float:
        return self.quantity * self.current_price

    def update_pnl(self, current_price: float) -> None:
        self.current_price = current_price
        self.pnl = (current_price - self.average_price) * self.quantity
        self.pnl_percent = (
            (current_price - self.average_price) / self.average_price * 100
            if self.average_price else 0.0
        )


@dataclass
class PortfolioSnapshot:
    """Portfolio state at a point in time."""
    total_capital: float = 25000.0
    available_cash: float = 25000.0
    positions: Dict[str, Position] = field(default_factory=dict)
    total_pnl: float = 0.0
    total_pnl_percent: float = 0.0
    daily_trades: int = 0
    weekly_trades: int = 0

    @property
    def position_count(self) -> int:
        return len(self.positions)

    def update_totals(self) -> None:
        self.total_pnl = sum(p.pnl for p in self.positions.values())
        if self.total_capital:
            self.total_pnl_percent = self.total_pnl / self.total_capital * 100
        self.available_cash = self.total_capital - sum(
            p.quantity * p.average_price for p in self.positions.values()
        )


class BrokerAdapter:
    """Base class every broker adapter implements."""

    def __init__(self, config: BrokerConfig):
        self.config = config
        self._connected = False
        self.account_id: Optional[str] = None

    def connect(self) -> bool:
        raise NotImplementedError

    def place_order(self, order: OrderRequest) -> Optional[OrderResponse]:
        raise NotImplementedError

    def cancel_order(self, order_id: str) -> bool:
        raise NotImplementedError

    def get_positions(self) -> List[Position]:
        raise NotImplementedError

    def get_quote(self, symbol: str) -> Dict[str, Any]:
        raise NotImplementedError

    def get_historical_data(self, symbol: str, interval: str = "day",
                            from_date: str = "", to_date: str = "") -> List[Dict[str, Any]]:
        raise NotImplementedError

    def get_margins(self) -> Optional[Margin]:
        """Fetch available cash / used margin. Returns None if unsupported."""
        raise NotImplementedError

    def get_orders(self) -> List[Order]:
        """Fetch the order book. Returns empty list if unsupported."""
        raise NotImplementedError

    def get_trades(self) -> List[Trade]:
        """Fetch trade fills. Returns empty list if unsupported."""
        raise NotImplementedError

    def is_connected(self) -> bool:
        return self._connected

    def disconnect(self) -> None:
        self._connected = False
        self.account_id = None

    def __repr__(self) -> str:
        platform = self.config.platform.value if hasattr(self.config, "platform") else "?"
        return f"{self.__class__.__name__}(platform={platform}, connected={self._connected})"


@dataclass
class Margin:
    """Broker margin/funds snapshot."""
    available_cash: float = 0.0
    used_margin: float = 0.0
    total_margin: float = 0.0
    collateral: float = 0.0
    exchange: str = "NSE"
    segment: str = "equity"
    timestamp: Optional[str] = None


@dataclass
class Order:
    """Full order record (broker order book entry)."""
    order_id: str
    algo_id: str
    symbol: str
    action: OrderSide = OrderSide.BUY
    quantity: int = 0
    price: float = 0.0
    order_type: OrderType = OrderType.MARKET
    product: ProductType = ProductType.CNC
    status: OrderStatus = OrderStatus.OPEN
    filled_quantity: int = 0
    average_price: float = 0.0
    brokerage: float = 0.0
    exchange: str = "NSE"
    timestamp: Optional[str] = None
    error_message: Optional[str] = None
    stop_loss: Optional[float] = None
    target: Optional[float] = None
    asset_class: AssetClass = AssetClass.EQUITY

    @property
    def is_filled(self) -> bool:
        return self.status in (OrderStatus.FILLED, OrderStatus.COMPLETE)

    @property
    def total_value(self) -> float:
        return self.filled_quantity * self.average_price


@dataclass
class Trade:
    """Trade fill record."""
    trade_id: str
    order_id: str
    symbol: str
    action: OrderSide = OrderSide.BUY
    quantity: int = 0
    price: float = 0.0
    timestamp: Optional[str] = None
    brokerage: float = 0.0
    exchange: Exchange = Exchange.NSE


__all__ = [
    "OrderSide", "OrderType", "ProductType", "OrderStatus", "BrokerPlatform",
    "Exchange", "AssetClass",
    "BrokerConfig", "OrderRequest", "OrderResponse", "Order", "Trade",
    "Position", "Margin", "PortfolioSnapshot", "BrokerAdapter",
]
