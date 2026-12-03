"""Indian equity capital-gains and tax reporting (dependency-free).

Computes short-term (STCG) and long-term (LTCG) capital gains using FIFO
lot matching, and produces a Financial-Year (April-March) capital-gains
statement with tax liability.

Indian equity tax rules modelled:
- Current listed STT-paid equity base rates: STCG 20%; LTCG 12.5% above
  Rs 125,000. Legacy financial years through FY2023-24 use 15%/10%/100,000.
- The FY2024-25 transition is unsupported rather than estimated with one rate.
  - No indexation benefit
  - Grandfathering not applied (pre-31-Jan-2018 cost treated as actual buy
    price for simplicity; production should use grandfathered cost)

All monetary values in INR.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from calendar import monthrange
from datetime import date, datetime, timedelta
import math
import re
from typing import Dict, List, Optional

# Indian equity tax rates
STCG_RATE = 0.20
LTCG_RATE = 0.125
LTCG_EXEMPTION = 125000.0


@dataclass
class TaxLot:
    """A buy lot awaiting (partial or full) sale matching."""
    buy_date: date
    symbol: str
    quantity: int
    buy_price: float
    brokerage: float = 0.0
    isin: Optional[str] = None

    @property
    def remaining(self) -> int:
        return self.quantity

    @property
    def total_cost(self) -> float:
        return self.quantity * self.buy_price + self.brokerage


@dataclass
class Trade:
    """A completed trade (buy or sell)."""
    trade_date: date
    symbol: str
    side: str            # "BUY" or "SELL"
    quantity: int
    price: float
    brokerage: float = 0.0
    isin: Optional[str] = None


@dataclass
class CapitalGain:
    """A single gain/loss lot result from a sale."""
    symbol: str
    sell_date: date
    buy_date: date
    quantity: int
    buy_price: float
    sell_price: float
    buy_brokerage: float
    sell_brokerage: float
    holding_days: int
    term: str              # "STCG" or "LTCG"
    gross_gain: float
    net_gain: float        # after brokerage on both legs
    tax: float             # tax payable on this lot

    def to_dict(self) -> Dict[str, object]:
        return {
            "symbol": self.symbol,
            "sell_date": self.sell_date.isoformat(),
            "buy_date": self.buy_date.isoformat(),
            "quantity": self.quantity,
            "buy_price": round(self.buy_price, 2),
            "sell_price": round(self.sell_price, 2),
            "buy_brokerage": round(self.buy_brokerage, 2),
            "sell_brokerage": round(self.sell_brokerage, 2),
            "holding_days": self.holding_days,
            "term": self.term,
            "gross_gain": round(self.gross_gain, 2),
            "net_gain": round(self.net_gain, 2),
            "tax": round(self.tax, 2),
        }


@dataclass
class FYStatement:
    """Financial-year capital-gains statement."""
    financial_year: str   # e.g. "FY2025-26"
    fy_start: date
    fy_end: date
    gains: List[CapitalGain] = field(default_factory=list)
    stcg_total: float = 0.0
    stcg_tax: float = 0.0
    ltcg_total: float = 0.0
    ltcg_tax: float = 0.0
    total_gain: float = 0.0
    total_tax: float = 0.0
    ltcg_exemption_used: float = 0.0
    stcg_rate: float = STCG_RATE
    ltcg_rate: float = LTCG_RATE
    ltcg_exemption: float = LTCG_EXEMPTION

    @property
    def net_gain_after_tax(self) -> float:
        return self.total_gain - self.total_tax

    def to_dict(self) -> Dict[str, object]:
        return {
            "financial_year": self.financial_year,
            "fy_start": self.fy_start.isoformat(),
            "fy_end": self.fy_end.isoformat(),
            "stcg_total": round(self.stcg_total, 2),
            "stcg_tax": round(self.stcg_tax, 2),
            "ltcg_total": round(self.ltcg_total, 2),
            "ltcg_tax": round(self.ltcg_tax, 2),
            "ltcg_exemption_used": round(self.ltcg_exemption_used, 2),
            "total_gain": round(self.total_gain, 2),
            "total_tax": round(self.total_tax, 2),
            "net_gain_after_tax": round(self.net_gain_after_tax, 2),
            "num_gain_lots": len(self.gains),
            "gains": [g.to_dict() for g in self.gains],
            "tax_scope": {"kind": "listed_STT_paid_equity_base_estimate", "stcg_rate": self.stcg_rate,
                "ltcg_rate": self.ltcg_rate, "ltcg_exemption": self.ltcg_exemption,
                "source": "https://www.incometaxindia.gov.in/en/sale-of-shares",
                "excluded": ["cess and surcharge", "personal basic-income exemption", "prior-year loss carryforwards",
                    "grandfathered cost", "non-equity and non-STT-paid transactions"]},
        }


def _fy_for(d: date) -> str:
    """Financial year label for a date (April-March FY)."""
    year = d.year if d.month >= 4 else d.year - 1
    return f"FY{year}-{year + 1}"


def _fy_bounds(fy_label: str) -> tuple[date, date]:
    """Start and end dates for an FY label like 'FY2025-26'."""
    match = re.fullmatch(r"FY(\d{4})-(\d{2}|\d{4})", fy_label) if isinstance(fy_label,str) else None
    if not match:
        raise ValueError("Use a financial year such as FY2025-26.")
    start_year = int(match[1])
    if start_year<2018:
        raise ValueError("This listed-equity base estimator supports FY2018-19 onwards, excluding the FY2024-25 transition.")
    if match[2] not in (str(start_year+1),f"{(start_year+1)%100:02}"):
        raise ValueError("Financial year end must follow its start year.")
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def _classify(buy_date: date, sell_date: date) -> str:
    anniversary = date(buy_date.year+1,buy_date.month,min(buy_date.day,monthrange(buy_date.year+1,buy_date.month)[1]))
    return "LTCG" if sell_date > anniversary else "STCG"


class CapitalGainsEngine:
    """FIFO lot-matching capital-gains engine.

    Processes trades in chronological order, maintaining buy lots per symbol.
    On a SELL, matches against the oldest buy lots first (FIFO), emitting a
    CapitalGain per matched lot with term classification and tax.
    """

    def __init__(self):
        self._buy_lots: Dict[str, List[TaxLot]] = {}
        self.gains: List[CapitalGain] = []

    def _lots_for(self, symbol: str) -> List[TaxLot]:
        return self._buy_lots.setdefault(symbol, [])

    def add_trade(self, trade: Trade) -> Optional[List[CapitalGain]]:
        """Add a trade. On SELL, emit CapitalGain lots (FIFO match)."""
        if (type(trade.trade_date) is not date or not isinstance(trade.symbol,str) or not trade.symbol.strip()
            or not isinstance(trade.side,str) or trade.side.upper() not in ("BUY","SELL")
            or type(trade.quantity) is not int or trade.quantity<=0
            or type(trade.price) not in (int,float) or not math.isfinite(trade.price) or trade.price<=0
            or type(trade.brokerage) not in (int,float) or not math.isfinite(trade.brokerage) or trade.brokerage<0):
            raise ValueError("Trades require a date, symbol, BUY/SELL side, positive integer quantity and price, and finite nonnegative brokerage.")
        symbol = trade.symbol.strip().upper()
        if trade.side.upper()=="SELL" and sum(lot.remaining for lot in self._lots_for(symbol) if lot.buy_date<=trade.trade_date)<trade.quantity:
            raise ValueError("Sale quantity exceeds supported preceding buy lots; provide complete chronological trade history.")
        if trade.side.upper() == "BUY":
            self._lots_for(symbol).append(TaxLot(
                buy_date=trade.trade_date,
                symbol=symbol,
                quantity=trade.quantity,
                buy_price=trade.price,
                brokerage=trade.brokerage,
                isin=trade.isin,
            ))
            self._lots_for(symbol).sort(key=lambda lot:lot.buy_date)
            return None

        # SELL: FIFO match
        lots = self._lots_for(symbol)
        remaining = trade.quantity
        emitted: List[CapitalGain] = []
        i = 0
        while remaining > 0 and i < len(lots):
            lot = lots[i]
            if lot.remaining <= 0:
                i += 1
                continue
            match_qty = min(remaining, lot.remaining)
            sell_price = trade.price
            buy_price = lot.buy_price
            holding_days = (trade.trade_date - lot.buy_date).days
            term = _classify(lot.buy_date,trade.trade_date)

            gross_gain = (sell_price - buy_price) * match_qty
            # Brokerage allocated pro-rata to matched quantity
            lot_brokerage = (lot.brokerage / lot.quantity) * match_qty if lot.quantity else 0.0
            sell_brokerage = (trade.brokerage / trade.quantity) * match_qty if trade.quantity else 0.0
            net_gain = gross_gain - lot_brokerage - sell_brokerage

            # Tax
            if term == "STCG":
                tax = max(net_gain, 0.0) * (STCG_RATE if trade.trade_date>=date(2024,7,23) else .15)
            else:
                tax = 0.0  # LTCG tax computed at FY level after exemption
            emitted.append(CapitalGain(
                symbol=symbol,
                sell_date=trade.trade_date,
                buy_date=lot.buy_date,
                quantity=match_qty,
                buy_price=buy_price,
                sell_price=sell_price,
                buy_brokerage=lot_brokerage,
                sell_brokerage=sell_brokerage,
                holding_days=holding_days,
                term=term,
                gross_gain=gross_gain,
                net_gain=net_gain,
                tax=tax,
            ))
            self.gains.append(emitted[-1])

            lot.brokerage -= lot_brokerage
            lot.quantity -= match_qty  # reduce lot remaining and its unallocated brokerage
            remaining -= match_qty
            if lot.remaining <= 0:
                i += 1

        return emitted

    def fy_statement(self, fy_label: str) -> FYStatement:
        """Build capital-gains statement for a financial year."""
        fy_start, fy_end = _fy_bounds(fy_label)
        if fy_start.year==2024:
            raise ValueError("FY2024-25 spans the 23 July 2024 rate transition. This base estimator does not support that mixed-rate year.")
        stcg_rate,ltcg_rate,exemption = ((STCG_RATE,LTCG_RATE,LTCG_EXEMPTION) if fy_start.year>=2025 else (.15,.10,100000.))
        stmt = FYStatement(
            financial_year=fy_label, fy_start=fy_start, fy_end=fy_end,
            stcg_rate=stcg_rate,ltcg_rate=ltcg_rate,ltcg_exemption=exemption,
        )

        # Gains whose sell date falls in this FY
        fy_gains = [
            g for g in self.gains
            if fy_start <= g.sell_date <= fy_end
        ]
        stmt.gains = [replace(g) for g in sorted(fy_gains, key=lambda g: g.sell_date)]

        stcg_gains = [g for g in stmt.gains if g.term == "STCG"]
        ltcg_gains = [g for g in stmt.gains if g.term == "LTCG"]

        stmt.stcg_total = sum(g.net_gain for g in stcg_gains)
        stmt.stcg_tax = max(stmt.stcg_total,0.)*stcg_rate

        # Aggregate current-year gains and apply the supported FY policy.
        ltcg_net = sum(g.net_gain for g in ltcg_gains)
        stmt.ltcg_total = ltcg_net
        # Current-year short-term loss may offset long-term gain, but a
        # long-term loss cannot offset short-term gain. No carryforward inputs.
        remaining_ltcg = max(ltcg_net+min(stmt.stcg_total,0.),0.)
        taxable_ltcg = max(remaining_ltcg-exemption,0.)
        stmt.ltcg_exemption_used = min(remaining_ltcg,exemption)
        stmt.ltcg_tax = taxable_ltcg*ltcg_rate
        for gains,tax in ((stcg_gains,stmt.stcg_tax),(ltcg_gains,stmt.ltcg_tax)):
            positive=sum(max(g.net_gain,0.) for g in gains)
            for gain in gains:
                gain.tax=tax*max(gain.net_gain,0.)/positive if positive else 0.

        stmt.total_gain = stmt.stcg_total + stmt.ltcg_total
        stmt.total_tax = stmt.stcg_tax + stmt.ltcg_tax
        return stmt


def capital_gains_for_trades(
    trades: List[Trade],
    fy_label: str,
) -> FYStatement:
    """Convenience: process a list of trades and return the FY statement."""
    engine = CapitalGainsEngine()
    _fy_bounds(fy_label)
    for t in sorted(trades,key=lambda trade:trade.trade_date):
        engine.add_trade(t)
    return engine.fy_statement(fy_label)


__all__ = [
    "STCG_RATE", "LTCG_RATE", "LTCG_EXEMPTION",
    "TaxLot", "Trade", "CapitalGain", "FYStatement",
    "CapitalGainsEngine", "capital_gains_for_trades",
]
