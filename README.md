# SI-Trader

A local research and paper-trading workspace for Nifty 100. It includes an NSE watchlist, a 48-parameter feed coverage screen, Ollama strategy research, and a monthly backtest and paper pilot.

**Strategy workspace** connects the migrated strategy hub, Arena review, risk-sized plan preview and paper execution pipeline. It supports existing MA templates or the saved AI model, shows evidence gaps explicitly, and persists simulated fills and audit reports. No live broker execution is exposed. See the [workspace journey](nifty100_weekly/USER_JOURNEY.md#strategy-workspace-migrated-hub-arena-and-paper-orders).

## Repository and source layout

The maintained repository is [prakashchinnadurai1408/SI-trader](https://github.com/prakashchinnadurai1408/SI-trader), on **main**. Both trading source histories are consolidated here.

- `nifty100_weekly/` contains the current application launched by `npm run start`.
- `legacy/phase-platform/` preserves the earlier phase-platform source from `master` for review and selective migration. It is not imported by the current application. See its [integration status](legacy/phase-platform/README.md).

The former `si-trader-app` and `master` branches are retained for compatibility and history. Start new development from `main`.

## Run locally

Use Python 3.12 or newer and run from the checkout root. The npm command also requires Node.js.

```powershell
python -m pip install -r requirements.txt
npm run start
```

To launch directly with Python, run `python -X utf8 -m nifty100_weekly.nifty100_adapter.web_app`.

Cloud model requests allow 600 seconds (10 minutes) by default. Ollama defaults to 900 seconds (15 minutes) for model loading and CPU prompt processing. Set `SI_TRADER_OLLAMA_TIMEOUT_SECONDS` from 30 to 1800 to override only local inference; otherwise an explicitly configured shared `SI_TRADER_LLM_TIMEOUT_SECONDS` still applies to Ollama. Set `SI_TRADER_LLM_TIMEOUT_SECONDS` to an integer from 30 to 1800 before starting the server to change that limit. Weekly strategy, monthly builder, full-catalogue and committee runs use background jobs with short authenticated polling requests and progress updates, so the browser does not hold a long inference connection open. Two research jobs can run at once; duplicate request IDs reuse the same job. Jobs are kept in memory for up to one hour after completion and are lost on server restart. Feed collection already runs independent source requests concurrently. The UI distinguishes parameters checked from parameters with complete evidence; a longer timeout does not create missing observations. Provider timeouts return HTTP 504 with recovery guidance; connectivity failures return HTTP 502. Requests are not automatically retried, and a failed weekly model call produces no new basket or paper fills. NVIDIA GLM-5.3 connections reserve output tokens for both reasoning and the final answer, following the [NVIDIA model API documentation](https://docs.api.nvidia.com/nim/reference/z-ai-glm-5-3-flash).

Open http://127.0.0.1:8765. The local sign-in screen shows the demo credentials. Open **LLM Configuration** to add, test, and select local Ollama models or cloud connections for AI research. See the [model setup guide](nifty100_weekly/USER_JOURNEY.md#add-and-manage-cloud-models) for providers and API key management. **Data feeds** and its **Refresh data feeds** action work without a model.

By default the service binds to loopback and uses a demo sign-in. Keep that mode local. For a private hosted deployment, use the separate authenticated mode and reverse-proxy setup in the [deployment guide](deploy/README.md). InvestRight account views require INVESTRIGHT_API_KEY and INVESTRIGHT_ACCESS_TOKEN in the server environment. They are read-only. Keep account credentials and local evidence files outside Git.

- [Catalogue feed setup](nifty100_weekly/CATALOGUE_FEEDS.md)
- [Monthly backtesting and strategy comparison](nifty100_weekly/MONTHLY_BACKTEST.md)
- [Gate G1](nifty100_weekly/GATE_G1.md)
- [Six-rebalance paper pilot and screenshot review](nifty100_weekly/PAPER_PILOT.md)
- [Agent tools and filing review workflow](nifty100_weekly/AGENT_TOOLS.md)
- [CI, hosted authentication, Docker and Stormkit deployment](deploy/README.md)


## Evidence hunting and quantitative research

- Open **Data feeds**, **Full 48 research**, or **Three-agent review** and choose **Hunt missing evidence**. The hunter refreshes validated feeds and probes up to 12 approved primary-source documents using four workers. It maps all 48 parameter gaps to sources, refresh schedules, required value contracts and remaining acquisition work. Optional LLM prioritization can order work; it cannot manufacture observations or override risk checks.
- Three-agent review automatically runs acquisition probes when coverage is incomplete. Retrieved pages remain candidate documents until a dated parser/normalized connector validates the actual fields. A probe of one constituent never means coverage for all 100. Configure `SI_TRADER_SOURCE_MANIFEST` with approved normalized feed endpoints as described in [catalogue feeds](nifty100_weekly/CATALOGUE_FEEDS.md). Legacy source-registry endpoint templates are discovery hints, not proof that a feed is connected. Licensed, legal-case and issuer-report data can remain unavailable.
- Open **Strategy Lab** for **Greeks & Monte Carlo scenario lab**. It computes European Black–Scholes delta, gamma, theta per calendar day, vega per volatility percentage point and rho per rate percentage point, plus 10,000 seeded GBM paths and scenario VaR/expected shortfall. All inputs are explicitly hypothetical assumptions; there is no automatic option-chain/IV connection. Calculated scenarios are included in the next three-agent review as hypothetical context, never as verified stock evidence.
- Historical stock Monte Carlo diagnostics still require `SI_TRADER_STRATEGY_BUNDLE` with 127 aligned stock/benchmark sessions. Missing price history is reported rather than synthesized.
- `POST /api/broker/connect` with `{}` or `{"platform":"paper"}` connects only the existing paper workspace. It requires no broker credentials and does not invent cash balances. `investright`/`hdfc_securities` verifies configured HDFC API funds in read-only mode; execution routes use only the in-memory paper adapter. External broker funds remain read-only.
- `POST /api/broker/connect` with `{"platform":"nse_mcp"}` connects the read-only NSE market-data MCP service independently of the paper broker. Discover capabilities at `/api/broker/nse-mcp/tools`, retrieve a quote at `/api/broker/nse-mcp/quote` with `{"symbol":"TCS"}`, or call a discovered tool at `/api/broker/nse-mcp/call` with `{"tool":"TOOL_NAME","arguments":{}}`. The original hyphenated routes are also supported. Historical requests work only if the service advertises a `historical` tool; the current service may offer live data only. Disconnect with `/api/broker/disconnect` and `{"platform":"nse_mcp"}`. A market-data connection does not supply broker cash, enable orders, or count as validated 48-parameter evidence.

Greeks background: [Federal Reserve trading manual](https://www.federalreserve.gov/publications/files/trading.pdf). Source discovery: [SEBI corporate-filings directory](https://www.sebi.gov.in/curation/corporate_filings.html), [RBI RSS](https://www.rbi.org.in/Scripts/rss.aspx), [PIB RSS](https://www.pib.gov.in/ViewRss.aspx?lang=1&reg=1).

## Development model request recovery

Cloud inference defaults to 600 seconds; local Ollama inference defaults to 900 seconds. Set `SI_TRADER_LLM_TIMEOUT_SECONDS` from 30 to 1800 for the shared limit, and `SI_TRADER_OLLAMA_TIMEOUT_SECONDS` in the same range to override Ollama independently. Explicit local settings take precedence; the local default applies when neither setting is configured. Model tests, committee research, full-catalogue research and monthly proposals use bounded background jobs and short authenticated status polling; broker/order/webhook operations are never queued by this mechanism. Provider timeouts are HTTP 504, and upstream connection failures are HTTP 502, rather than invalid-input HTTP 400.

Committee requests accept the legacy `model` field or `models` with `maker`, `checker`, `umpire` (or `default`). Each role can use a saved `profile:<id>`/installed local model, or an explicit fallback list of up to three models. All selected models are validated before inference. Fallbacks may mix saved cloud profiles and local Ollama models. No additional model is selected automatically when no fallback list was configured.

## Model workflow and calculation validation

Run `python -B -m unittest discover -s tests -p 'test_*.py' -v` and `npm run test:browser` for deterministic API, arithmetic, all-48 evidence contract, grounded committee, halt/retry and browser checks. These replace external model transports and market sources with test fixtures; passing them does not measure prediction accuracy.

For an explicitly authorized live model evaluation, run `python -B -m scripts.evaluate_models --live --model MODEL_ID --output PATH_TO_REPORT.json`. This uses the configured model connection with synthetic dated market evidence in an isolated HTTP server and research store. It exercises full-48 ranking, a weekly paper basket, monthly Maker/Checker, Maker/Checker/Umpire with citations, and optional three-agent reviews on both strategy results. `--workflow weekly|monthly|committee|full48` reruns one workflow. It can incur provider charges and take several minutes. No real broker is connected and no production paper ledger is modified. An unavailable model blocks downstream model tests rather than substituting another model.

Individual-stock scores use static catalogue weights and peer percentile ranks, with lower P/E-to-sector ratios ranked higher. Scores express relative observed signal strength, not expected ROI. Liquidity uses the configured catalogue floor. Missing/invalid evidence remains blocked. Ollama memory-loading failures are reported as upstream errors; choose a smaller model or free memory on the Ollama host. A malformed weekly plan gets one repair attempt against the same frozen candidates and constraints before sizing; provider timeouts are not retried by this repair.

Predictive performance requires a validated point-in-time historical bundle, an unseen holdout period, corporate-action-adjusted prices, realistic costs, and comparison against the frozen monthly baseline and Nifty 100 TRI. Current coverage counts, synthetic workflow success and Monte Carlo scenarios are not substitutes for that evaluation.

Tax exports are base estimates for listed STT-paid equity: supported FY2018-19 through FY2023-24 use legacy rates; FY2025-26 onwards use 20% STCG, 12.5% LTCG and the ₹125,000 LTCG exemption. The FY2024-25 rate-transition year is explicitly unsupported. Calculations net current-year losses, match FIFO lots, allocate brokerage once, and classify holdings by calendar months. Cess, surcharge, personal exemptions, grandfathered cost and prior-year carryforwards are excluded. Rate and holding-period reference: [Income Tax Department — sale of shares](https://www.incometaxindia.gov.in/en/sale-of-shares).

## Day trader skills (merged from Jakeschincariol/day-trader-skill)

This optional Claude Code/CLI pack lives in `./.claude/skills/`; the plugin
manifest lists its eleven `trader-*` directories explicitly. It includes US-market examples and USD risk
settings. The Nifty 100 web application continues to use its existing strategy,
data and broker adapters. The imported scripts are available for explicit use;
merging them does not wire their results into the web application.

Upstream attribution: [Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill).
The MIT notice is preserved at [.claude/skills/LICENSE](.claude/skills/LICENSE).

To install this repository's plugin in Claude Code:
`/plugin install day-trader-skill --marketplace prakashchinnadurai1408/SI-trader`.

Eleven day-trading skills are included under `.claude/skills/`. Each skill directory contains `SKILL.md` (the Claude Code skill definition) and one or more Python modules that read free public data (Yahoo Finance charts, Nasdaq Trader symbol lists, SEC EDGAR, House Clerk PTRs). Nothing places an order on its own; paper trading is the default.

| Skill | Command | What it does |
|-------|---------|--------------|
| `/trader-scanner` | Chart Scanner | Scans thousands of charts for opening-range breakouts, flags, oversold bounces |
| `/trader-news` | News Monitor | Tracks breaking news, 8-K filings, and distance from yesterday's close per ticker |
| `/trader-entry` | Entry Timer | Watches a setup bar by bar; calls entry on first completed bar closing above range high |
| `/trader-exit` | Exit Planner | Sets stop and target before entry; writes stop/target plan for budget/risk review |
| `/trader-timemachine` | Time Machine | Replays trade outcomes 10,000× from a stock's own 5-minute bars over 60 days |
| `/trader-risk` | Risk Manager | Blocks trades over limits: stop required, max loss per trade, R:R minimum, daily risk, trades per day |
| `/trader-budget` | Budget Manager | Sizes every position to budget and max loss per trade; writes one bracket order |
| `/trader-broker` | Order Executor | Sends approved orders to broker (paper by default); never without your explicit yes |
| `/trader-alerts` | Price Alerts | Rings on stop, target, or flat-by-close; each alert rings once |
| `/trader-analyst` | Earnings Analyst | Reads SEC EDGAR XBRL company facts and earnings call transcripts; summarizes changes |
| `/trader-pelosi` | Pelosi Tracker | Reads House Clerk PTRs as posted; turns each filing into clean rows; flags trades in stocks you hold |

The skills work in sequence:
```
scanner -> news -> entry -> exit -> timemachine -> budget -> risk -> broker   (one trade)
alerts: stop, target, flat by the close                                       (while open)
news / analyst / pelosi                                                        (on a schedule)
```

Run the skill tests:
```powershell
python -m unittest discover -s tests -v
```

The day-trader tests run offline on fixtures including TSLA 5-minute bars,
Yahoo/Stooq snapshots, House Clerk PTRs, and SEC EDGAR data.
