"""Reproducible price research from dated NSE cash-market reports.

Returns are unadjusted close-to-close changes, not total returns or forecasts.
Historical membership is not inferred from today's constituent list.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
import json
import math

from .nse_market import ARCHIVES, equity_session
from .catalogue_evidence import observation


def report_url(day):
    return f"{ARCHIVES}/content/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


@lru_cache(maxsize=64)
def archived_session(day, instruments):
    # Final historical reports only; exceptions are never cached.
    return equity_session(day, dict.fromkeys(instruments))


def collect_price_records(frame, day):
    """Read at most seven calendar dates per horizon, with bounded concurrency."""
    instruments = frame.attrs.get("nse_instruments")
    if not instruments:
        return {}, []  # Caller-supplied snapshots have no archive identity contract.
    instruments = tuple(sorted(instruments))
    latest = frame.set_index("symbol")

    def horizon(spec):
        key, days = spec
        failure = "No matching historical session in the seven-day window"
        for offset in range(7):
            baseline = day - timedelta(days=days + offset)
            if baseline.weekday() >= 5:
                continue
            try:
                prices = archived_session(baseline, instruments)
                if prices is None:
                    continue
                records = {}
                for identity, (close, _) in prices.items():
                    isin, symbol, _ = identity
                    if symbol not in latest.index or latest.loc[symbol, "isin"] != isin:
                        continue
                    value = (float(latest.loc[symbol, "close"]) / close - 1) * 100
                    if math.isfinite(value):
                        records[symbol] = {**observation(symbol, value, day, report_url(day)),
                            "evidence": [{"source": report_url(day), "asOf": day.isoformat()},
                                         {"source": report_url(baseline), "asOf": baseline.isoformat()}],
                            "basis": "Unadjusted close change; corporate actions can distort this measure",
                            "baselineDate": baseline.isoformat()}
                return key, records, {"name": f"NSE {days}-day price change", "status": "Retrieved",
                    "observations": len(records), "baselineDate": baseline.isoformat()}
            except (OSError, ValueError, KeyError, TypeError):
                failure = "Archive unavailable or rejected; no historical values were substituted"
                break  # A transport/schema outage is not a missing trading date.
        return key, {}, {"name": f"NSE {days}-day price change", "status": failure, "observations": 0}

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(horizon, (("price_momentum_monthly", 30), ("price_momentum_yearly", 365))))
    records = {key: rows for key, rows, _ in results}
    records["historical_price_series"] = {}
    for row in frame.itertuples(index=False):
        history = frame.attrs.get("nse_price_history", {}).get(row.symbol, [])
        if len(history) >= 6:
            records["historical_price_series"][row.symbol] = {
                **observation(row.symbol, json.dumps({"basis": "Unadjusted closes", "sessions": history,
                    "scope": "Recent trading sessions only; not a full annual series"}), day, report_url(day)),
                "evidence": [{"source": report_url(date.fromisoformat(point['date'])),
                              "asOf": point['date']} for point in history]}
    return records, [status for _, _, status in results]
