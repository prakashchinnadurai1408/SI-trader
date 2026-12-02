"""Technical analysis indicators for SI-Trader charting.

All indicators are dependency-free (stdlib only) and operate on lists of
daily bars. Each bar is a dict with at least a ``close`` key; some
indicators also use ``high`` / ``low``.

Returns are lists aligned to the input bars (earliest first), with
``None`` for bars where the indicator is not yet defined.
"""

from __future__ import annotations

from statistics import mean
from typing import Dict, List, Optional


def _closes(bars: List[Dict[str, float]]) -> List[float]:
    return [float(b["close"]) for b in bars]


def sma(values: List[float], period: int) -> List[Optional[float]]:
    """Simple Moving Average."""
    out: List[Optional[float]] = []
    for i in range(len(values)):
        if i + 1 < period:
            out.append(None)
        else:
            out.append(round(mean(values[i + 1 - period : i + 1]), 4))
    return out


def ema(values: List[float], period: int) -> List[Optional[float]]:
    """Exponential Moving Average."""
    if period <= 0:
        return [None] * len(values)
    out: List[Optional[float]] = [None] * len(values)
    k = 2.0 / (period + 1.0)
    ema_val: Optional[float] = None
    for i, v in enumerate(values):
        if ema_val is None:
            ema_val = v
        else:
            ema_val = v * k + ema_val * (1 - k)
        out[i] = round(ema_val, 4)
    return out


def rsi(values: List[float], period: int = 14) -> List[Optional[float]]:
    """Relative Strength Index (Wilder's smoothing)."""
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < period + 1:
        return out

    gains: List[float] = []
    losses: List[float] = []
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    # Wilder's seed: simple average of first `period` changes
    avg_gain = mean(gains[:period])
    avg_loss = mean(losses[:period])

    def rsi_from(ag: float, al: float) -> float:
        if al == 0:
            return 100.0
        rs = ag / al
        return round(100.0 - (100.0 / (1.0 + rs)), 2)

    out[period] = rsi_from(avg_gain, avg_loss)

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = rsi_from(avg_gain, avg_loss)
    return out


def macd(
    values: List[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Dict[str, List[Optional[float]]]:
    """MACD line, signal line, and histogram."""
    ema_fast = ema(values, fast)
    ema_slow = ema(values, slow)
    macd_line: List[Optional[float]] = [None] * len(values)
    for i in range(len(values)):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            macd_line[i] = round(ema_fast[i] - ema_slow[i], 4)

    # Signal line = EMA of MACD line (only over defined values)
    signal_line: List[Optional[float]] = [None] * len(values)
    signal_vals: List[float] = []
    signal_idx: List[int] = []
    for i, v in enumerate(macd_line):
        if v is not None:
            signal_vals.append(v)
            signal_idx.append(i)
    signal_ema = ema(signal_vals, signal)
    for j, idx in enumerate(signal_idx):
        signal_line[idx] = signal_ema[j]

    histogram: List[Optional[float]] = [None] * len(values)
    for i in range(len(values)):
        if macd_line[i] is not None and signal_line[i] is not None:
            histogram[i] = round(macd_line[i] - signal_line[i], 4)

    return {"macd": macd_line, "signal": signal_line, "histogram": histogram}


def bollinger_bands(
    values: List[float], period: int = 20, std_dev: float = 2.0
) -> Dict[str, List[Optional[float]]]:
    """Bollinger Bands: middle (SMA), upper, lower."""
    from statistics import stdev

    middle = sma(values, period)
    upper: List[Optional[float]] = [None] * len(values)
    lower: List[Optional[float]] = [None] * len(values)
    for i in range(len(values)):
        if middle[i] is not None:
            window = values[i + 1 - period : i + 1]
            sd = stdev(window) if len(window) > 1 else 0.0
            upper[i] = round(middle[i] + std_dev * sd, 4)
            lower[i] = round(middle[i] - std_dev * sd, 4)
    return {"middle": middle, "upper": upper, "lower": lower}


def atr(
    bars: List[Dict[str, float]], period: int = 14
) -> List[Optional[float]]:
    """Average True Range (Wilder's smoothing)."""
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if n < 2:
        return out

    true_ranges: List[float] = []
    for i in range(1, n):
        high = float(bars[i].get("high", bars[i]["close"]))
        low = float(bars[i].get("low", bars[i]["close"]))
        prev_close = float(bars[i - 1]["close"])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(tr)

    if len(true_ranges) < period:
        return out

    # Wilder's seed: simple average of first `period` TRs
    atr_val = mean(true_ranges[:period])
    out[period] = round(atr_val, 4)

    for i in range(period, len(true_ranges)):
        atr_val = (atr_val * (period - 1) + true_ranges[i]) / period
        out[i + 1] = round(atr_val, 4)
    return out


def pivot_points(
    bars: List[Dict[str, float]]
) -> Dict[str, Optional[float]]:
    """Classic floor-trader pivot points from the most recent complete bar."""
    if len(bars) < 2:
        return {"pivot": None, "r1": None, "r2": None, "r3": None,
                "s1": None, "s2": None, "s3": None}
    prev = bars[-2]
    high = float(prev.get("high", prev["close"]))
    low = float(prev.get("low", prev["close"]))
    close = float(prev["close"])
    pivot = round((high + low + close) / 3, 4)
    r1 = round(2 * pivot - low, 4)
    r2 = round(pivot + (high - low), 4)
    r3 = round(high + 2 * (pivot - low), 4)
    s1 = round(2 * pivot - high, 4)
    s2 = round(pivot - (high - low), 4)
    s3 = round(low - 2 * (high - pivot), 4)
    return {"pivot": pivot, "r1": r1, "r2": r2, "r3": r3,
            "s1": s1, "s2": s2, "s3": s3}


def indicators(bars: List[Dict[str, float]]) -> Dict[str, object]:
    """Compute all standard indicators for a bar list (earliest first).

    Returns a dict with per-indicator series plus the latest values.
    """
    closes = _closes(bars)
    result: Dict[str, object] = {
        "sma20": sma(closes, 20),
        "sma50": sma(closes, 50),
        "ema12": ema(closes, 12),
        "ema26": ema(closes, 26),
        "rsi14": rsi(closes, 14),
        "macd": macd(closes),
        "bollinger": bollinger_bands(closes),
        "atr14": atr(bars, 14),
        "pivot": pivot_points(bars),
    }
    # Latest snapshot
    latest: Dict[str, object] = {}
    for key in ("sma20", "sma50", "ema12", "ema26", "rsi14", "atr14"):
        series = result[key]
        latest[key] = series[-1] if series else None
    macd_series = result["macd"]
    latest["macd"] = {
        "macd": macd_series["macd"][-1] if macd_series["macd"] else None,
        "signal": macd_series["signal"][-1] if macd_series["signal"] else None,
        "histogram": macd_series["histogram"][-1] if macd_series["histogram"] else None,
    }
    bb = result["bollinger"]
    latest["bollinger"] = {
        "middle": bb["middle"][-1] if bb["middle"] else None,
        "upper": bb["upper"][-1] if bb["upper"] else None,
        "lower": bb["lower"][-1] if bb["lower"] else None,
    }
    latest["pivot"] = result["pivot"]
    result["latest"] = latest
    return result


__all__ = [
    "sma", "ema", "rsi", "macd", "bollinger_bands", "atr", "pivot_points",
    "indicators",
]
