"""Find source gaps without turning retrieved pages into invented observations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import os
from urllib.parse import urlsplit, quote

from .ai_parameters import PARAMETERS
from .config.parameter_catalogue import RoleType
from .data.data_source_catalogue import PARAMETER_TO_DATA_SOURCE
from .data.nse_market import load_nifty100, download
from .full_catalogue import readiness
from .research_jobs import progress
from .strategy_builder import agent

OFFICIAL = {"www.nseindia.com", "nsearchives.nseindia.com", "www.bseindia.com",
            "api.bseindia.com", "www.sebi.gov.in", "www.rbi.org.in", "pib.gov.in", "www.pib.gov.in"}
FALLBACKS = [
    ("SEBI filings directory", "https://www.sebi.gov.in/curation/corporate_filings.html"),
    ("RBI releases", "https://www.rbi.org.in/pressreleases_rss.xml"),
    ("PIB releases", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"),
]
AUTOMATED = {
    "price_momentum_weekly", "price_momentum_monthly", "price_momentum_yearly",
    "liquidity_floor", "midcap_liquidity_score", "historical_price_series",
    "pe_ratio_vs_sector", "promoter_holding_pct", "company_news", "corporate_actions",
    "regulator_announcements", "bulk_block_deals", "corporate_action_dividends",
}
REQUIREMENTS = {
    "f_score": "Two comparable financial periods with profitability, cash flow, leverage, liquidity and share-count fields; calculate the nine F-score tests",
    "altman_z_score": "Dated working capital, retained earnings, EBIT, assets, liabilities, sales and market equity; apply an issuer-appropriate Z-score formula",
    "roe_trend": "Comparable equity and earnings history with period dates and a documented trend scoring policy",
    "earnings_trend": "Comparable reported earnings periods and a documented growth scoring policy",
    "promoter_pledging_pct": "Current issuer pledge percentage with the promoter-share denominator explicitly defined",
    "ownership_breakdown": "Current shareholding categories including promoter, government, institutions, mutual funds and individuals",
    "debt_equity_ratio": "Dated debt and equity totals from the same reporting period",
    "interest_coverage": "Dated EBIT and interest expense from the same period",
    "cash_flow_positive": "Operating cash flow from a dated statement; do not substitute net earnings",
    "cost_vs_edge_check": "Independently tested expected edge plus broker-specific commissions, taxes, slippage and available liquidity",
    "stt_rate_equity": "Verified tax schedule applicable to this instrument and transaction type",
    "stcg_tax_rate": "Verified capital-gains schedule and the applicable investor/holding-period assumptions",
    "brokerage_rate": "The connected broker's actual account tariff",
    "asm_gsm_surveillance": "Current complete surveillance lists and matching issuer identity; absence from an incomplete feed is not clearance",
    "legal_cases_directors": "Dated case records matched to directors and an explicit severity policy; missing cases are not a clean check",
    "legal_cases_company_promoters": "Dated case records matched to company/promoter identity and an explicit severity policy",
    "auditor_resignations": "Dated issuer auditor-change filings; no headline alone can establish absence of a resignation",
    "credit_rating_changes": "Dated agency rating actions with previous rating, new rating and outlook",
}


def gap_plan(coverage):
    rows = []
    for item in coverage["parameters"]:
        definition = PARAMETERS[item["key"]]
        source = PARAMETER_TO_DATA_SOURCE.get(item["key"])
        critical = definition.role_type in (RoleType.FILTER, RoleType.VETO)
        automated = item["key"] in AUTOMATED
        if item["ready"]:
            stage, action = "Validated", "Current evidence validated"
        elif item["invalid"] or item["conflicts"]:
            stage, action = "Validation blocked", "Resolve conflicting/invalid observations"
        elif item["available"]:
            stage, action = "Partial coverage", "Acquire valid observations for the remaining issuer identities; partial coverage is not full acceptance"
        elif automated:
            stage, action = "Connected source unavailable", "Retry the structured source and check the connector result below; pages alone do not replace its fields"
        else:
            stage, action = "Connector / extraction required", REQUIREMENTS.get(item["key"],
                "Connect dated issuer-specific evidence with a documented extraction/scoring policy matching the value contract")
        rows.append({**item, "sourceName": source.source_name if source else definition.source,
            "endpoint": source.api_endpoint if source else "", "refresh": definition.refresh_schedule,
            "priority": 1 if critical else 2 if definition.role_type == RoleType.SCORE else 3,
            "nextAction": action, "stage": stage, "automatedConnector": automated,
            "credentialRequired": bool(source and source.requires_auth),
            "credentialConfigured": bool(source and source.api_key_env_var and os.environ.get(source.api_key_env_var)),
        })
    return sorted(rows, key=lambda row: (row["ready"], row["priority"], row["key"]))


def hunt(payload, initial=None):
    progress("Hunter: refreshing primary and configured evidence feeds")
    if initial is None:
        frame, market = load_nifty100()
        coverage, _ = readiness(frame, market)
    else:
        frame, market, coverage = initial
    plan = gap_plan(coverage)
    # Probe one constituent per source, never imply that a probe covers all 100 stocks.
    symbol = sorted(frame.symbol)[0]
    from datetime import date
    day = date.fromisoformat(market["asOf"])
    probes = dict(FALLBACKS)
    blocked = []
    for row in plan:
        if row["ready"]:
            continue
        url = row["endpoint"]
        if row["credentialRequired"]:
            blocked.append({"source": row["sourceName"], "reason": "Use a configured normalized provider connector; credentials alone do not supply a parser."})
            continue
        if urlsplit(url).hostname not in OFFICIAL:
            continue
        for key, value in {"symbol": quote(symbol), "date": str(day), "from_date": str(day-timedelta(days=365)), "to_date": str(day)}.items():
            url = url.replace("{"+key+"}", value)
        if "{" not in url and len(probes) < 12:
            probes.setdefault(row["sourceName"], url)

    def fetch(item):
        name, url = item
        try:
            raw = download(url, 500_000)
            return {"source": name, "url": url, "status": "Retrieved candidate document",
                    "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                    "validation": "Not promoted to a factor value; dated field extraction and validation required"}
        except (OSError, ValueError):
            return {"source": name, "url": url, "status": "Unavailable or rejected", "bytes": 0,
                    "validation": "Retry through an approved connector or obtain the issuer filing"}

    progress("Hunter: checking alternate primary sources in parallel")
    with ThreadPoolExecutor(max_workers=4) as pool:
        attempts = list(pool.map(fetch, probes.items()))
    priority_method, ai_error = "Risk-first rules", ""
    model = payload.get("model")
    if model:
        progress("Hunter agent: prioritizing the missing research inputs")
        keys = [row["key"] for row in plan if not row["ready"]]
        if keys:
            try:
                result = agent(model, "Prioritize up to eight missing parameter keys for evidence acquisition. "
                    "Risk vetoes and filters come first. Never invent facts, claim source coverage or approve investments.",
                    {"gaps": [{k: row[k] for k in ("key", "role", "available", "expected", "priority")} for row in plan if not row["ready"]]},
                    {"type": "object", "required": ["priority"], "additionalProperties": False,
                     "properties": {"priority": {"type": "array", "maxItems": 8, "items": {"type": "string", "enum": keys}}}})
                selected = result.get("priority")
                if not isinstance(selected, list) or len(selected)>8 or any(key not in keys for key in selected):
                    raise ValueError("Invalid prioritization")
                order = {key: i for i, key in enumerate(dict.fromkeys(selected))}
                plan.sort(key=lambda row: (row["ready"], row["priority"], order.get(row["key"], 99)))
                priority_method = "AI-assisted, with mandatory risk-first ordering"
            except ValueError:
                ai_error = "AI prioritization unavailable; source retrieval and the risk-first work queue are retained."
    return {"market": market, "complete": coverage["complete"], "total": len(plan), "parameters": plan,
            "partial": sum(0 < row["available"] < row["expected"] for row in plan),
            "missing": sum(not row["available"] for row in plan),
            "connectorConfigured": coverage.get("providerConfigured", False), "coverageErrors": coverage.get("errors", []),
            "automatedConnectors": sum(row["automatedConnector"] for row in plan),
            "attempts": attempts, "blockers": list({row["source"]: row for row in blocked}.values()),
            "sourceFeeds": coverage["sourceFeeds"], "priorityMethod": priority_method, "aiError": ai_error,
            "probeSymbol": symbol, "tradeEligible": False,
            "note": "Coverage is calculated from validated structured observations across the current universe. "
                    "Directory probes below cover one issuer only and never increase coverage. Missing risk evidence remains unknown."}
