"""Synthetic dated evidence for contract tests; never market observations."""
import pandas as pd
from nifty100_weekly.nifty100_adapter import full_catalogue as catalogue


def complete_research(count=3):
    day="2026-12-02"
    frame=pd.DataFrame([dict(symbol=f"TEST{i:03}",company_name=f"Synthetic company {i}",
        industry="Synthetic",isin=f"SYNTHETIC{i}",close=100.+i,
        price_momentum_daily=float(i),price_momentum_weekly=5.+i,daily_turnover_crore=100.+i)
        for i in range(count)])
    records={key:{} for key in catalogue.PARAMETERS}
    for key,definition in catalogue.PARAMETERS.items():
        role=definition.role_type
        for i,symbol in enumerate(["*"] if key in catalogue.MARKET_FACTORS else frame.symbol):
            if key in catalogue.PRICE_RETURNS: value=5.+i
            elif key in catalogue.RATES: value=.1
            elif key=="liquidity_floor": value=100.+i
            elif key=="debt_equity_ratio": value=.2
            elif key=="interest_coverage": value=10.
            elif key=="promoter_holding_pct": value=60.
            elif key=="promoter_pledging_pct": value=0.
            elif key=="pe_ratio_vs_sector": value=2.-i/max(count,1)
            elif key=="cost_vs_edge_check": value=2.
            elif role==catalogue.RoleType.SCORE: value=20.+60*i/max(count-1,1)
            elif role==catalogue.RoleType.MARKET_DIAL: value=80.
            elif role==catalogue.RoleType.FILTER: value=True
            elif role in (catalogue.RoleType.VETO,catalogue.RoleType.FLAG): value=False
            else: value=f"Synthetic test evidence for {key}; not a real company finding."
            assert catalogue.valid_value(key,role,value),(key,value)
            records[key][symbol]={"symbol":symbol,"value":value,"asOf":day,
                "source":"https://www.nseindia.com/synthetic-test-fixture","basis":"Synthetic test data"}
    parameters=[dict(key=key,label=d.display_name,role=d.role_type.value,
        expected=len(records[key]),available=len(records[key]),ready=True,invalid=0,conflicts=0)
        for key,d in catalogue.PARAMETERS.items()]
    evidence={"market":{"asOf":day,"source":"SYNTHETIC TEST FIXTURE","covered":count,"universeSize":count,
        "unverifiedChecks":[]},"ready":True,"complete":48,"total":48,"errors":[],
        "parameters":parameters,"sourceFeeds":[]}
    return frame,evidence,records
