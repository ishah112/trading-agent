# Trading Agent

AI-powered autonomous trading agent that scans markets, generates trade theses using Claude, and executes trades against a local paper portfolio with real market prices. Targets >20% annualized returns.

## Architecture

```
Market Scan (yfinance + FRED) → Price Alerts → Claude Analysis → Risk Gateway → Execute/Queue → Knowledge Store
     ↑                                                                                              |
     └──────────────────────────── Feedback Loop (outcomes → learnings → metrics) ─────────────────┘
```

### Components

| Component | Description |
|---|---|
| **Market Scanner** | Pulls live prices for indices, 11 sector ETFs, and a dynamic watchlist (core + top daily movers) via yfinance. Includes fundamentals (P/E, PEG, FCF, revenue growth, etc.) |
| **Macro Engine** | 13 FRED economic indicators: Fed Funds, CPI, unemployment, yield curve, VIX, financial conditions, etc. |
| **Event Calendar** | FOMC dates, earnings dates from yfinance — warns when binary events are imminent |
| **Strategy Engine** | Claude analyzes market snapshot + portfolio + trade history + learnings, returns structured trade theses with confidence scoring |
| **Risk Gateway** | Hard-coded rules (not LLM-controlled): position sizing, market regime, FOMC gate, momentum extension, theme concentration, drawdown control |
| **Price Alerts** | Watchlist with buy zones — triggers get injected into the LLM prompt when prices enter target range |
| **Local Broker** | Paper trading portfolio in SQLite — $100k starting cash, real market prices, simulated fills |
| **Knowledge Store** | SQLite DB tracking events, trades, outcomes, learnings, rule checks, equity snapshots, and price alerts |
| **Dashboard** | Portfolio view + equity chart over time |

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env with your LLM gateway credentials and FRED API key
```

### Environment variables

| Variable | Required | Description |
|---|---|---|
| `LLM_GATEWAY_URL` | Yes | Anthropic-compatible API base URL |
| `LLM_AUTH_TOKEN` | Yes | Bearer token for the LLM gateway |
| `FRED_API_KEY` | Recommended | Free from [FRED](https://fred.stlouisfed.org/docs/api/api_key.html) — enables macro data |
| `FMP_API_KEY` | Recommended | Free from [Financial Modeling Prep](https://financialmodelingprep.com/) — fallback data source |
| `BROKER` | No | `paper` (default) or `alpaca` |
| `STARTING_CASH` | No | Default `100000` |

## Usage

### Daily workflow

```bash
# 1. Scan runs automatically at 6:30 AM PT (or run manually)
python scan.py

# 2. Check what was recommended
cat logs/scan.log

# 3. Review and approve/reject pending trades
python review.py

# 4. View your portfolio and positions
python dashboard.py

# 5. Periodically evaluate trade outcomes and track performance
python feedback.py
```

### Commands

#### `python scan.py` — Market scan + trade recommendations
Pulls live market data (indices, sectors, watchlist, fundamentals, macro, calendar), checks price alerts, runs Claude analysis, applies all risk gates, and saves passing recommendations to the DB.

#### `python review.py` — Review pending recommendations
Shows all pending trades with live price vs scan price. Approve all (`a`), reject all (`r`), or cherry-pick by ID (e.g. `1,3`). Includes a **price staleness check** — if the price has drifted >5% since the scan, the trade is blocked and needs a re-scan.

#### `python dashboard.py` — Portfolio dashboard
Shows current positions with P&L, theme exposure breakdown, watchlist alerts, recent trades, and saves an equity chart to `logs/portfolio_chart.png`.

#### `python feedback.py` — Performance feedback loop
Evaluates open trades, calculates P&L, sends to Claude for thesis review, extracts learnings that feed into future scans. Prints four reports:
- **Performance summary** — win rate, avg win/loss, profit factor
- **Rule violation report** — which risk gates block trades most often, compliance rate
- **Overtrading check** — trades per week (target: 3-6)
- **Entry quality** — % of trades that went >3% against immediately

#### `python agent.py "event text"` — Manual event analysis
Analyze a specific market event interactively with trade-by-trade approval.

#### `python check_connection.py` — Smoke test
Verifies DB, market data (yfinance), and LLM gateway connections.

### Price alerts (watchlist with buy zones)

Add a stock to watch for a pullback to a target buy zone:
```bash
.venv/bin/python -c "
from data.knowledge import init_db, add_price_alert
init_db()
add_price_alert('MU', buy_below=520, buy_above=480, thesis='HBM demand play, wait for pullback')
"
```

When the stock enters the buy zone, the alert triggers during the next scan and injects the thesis into Claude's analysis.

### Scheduled daily scans (launchd)

A launchd job runs `scan.py` + `feedback.py` every weekday at 6:30 AM PT (before market open). If your laptop is asleep, macOS runs it as soon as you wake it.

```bash
# Activate
launchctl load ~/Library/LaunchAgents/com.trading-agent.scan.plist

# Disable
launchctl unload ~/Library/LaunchAgents/com.trading-agent.scan.plist

# Test manually
bash run_scan.sh && cat logs/scan.log
```

Logs: `logs/scan.log`, `logs/feedback.log`, `logs/launchd_err.log`.

## Strategy

### Investment philosophy
- **Growth-oriented**: favor companies with >15% YoY revenue/earnings growth
- **Momentum-aware**: ride trends, don't fight them
- **Second-order thinking**: find the *dependencies* of mega-trends (AI → memory, power, networking), not just the obvious winners
- **Core-satellite structure**: ~50% in index ETFs (VOO, QQQ) for baseline returns, ~50% in active picks for alpha

### Decision hierarchy (higher priority overrides lower)
1. **Macro + sector trend** — hostile macro = go defensive regardless of stock-level signals
2. **Momentum confirmation** — price action must confirm the thesis
3. **Fundamentals as filter** — valuation screens out traps, doesn't drive decisions
4. **Catalyst required** — every trade needs a specific trigger with a tier rating

### Trade classification
Every trade is labeled as:
- **Alpha** (company-specific edge): tighter stops (5%), smaller size
- **Beta** (macro/sector exposure): wider stops (7-8%), can size larger

### Catalyst tiers
- **Tier 1**: earnings beat + guidance raise, major macro shift, structural demand inflection
- **Tier 2**: sector momentum, analyst upgrades, technical breakout with volume
- **Tier 3**: narrative only — caps confidence at 65%

### Confidence scoring (structured, not guessed)
```
confidence = 0.30 × macro + 0.20 × sector + 0.20 × momentum + 0.20 × fundamentals + 0.10 × catalyst
```
Minimum 60% to recommend. Correlation penalty: -5% per duplicate theme in the same scan.

### Entry triggers (required — no vague entries)
- Breakout above 20/50-day high with above-average volume
- Pullback to 20/50 DMA in established uptrend with support holding
- Post-earnings gap + continuation
- Sector rotation: ETF breaking out while old sector breaks down

### Exit strategy (dollar levels required)
- Initial stop: 5-8% below entry
- At +10%: move stop to breakeven
- At +15%: take 50% profit, trail the rest at 5-7%

### Capital deployment
- Max 10-15% of equity per scan (2-3 new positions)
- Build to full allocation over 4-6 weeks
- VIX > 30: deploy more aggressively. VIX < 15: tighten up

## Risk Guardrails

All hard-coded in `core/risk.py` — the LLM cannot override these:

| Rule | Limit | Behavior |
|---|---|---|
| **Position size** | 5% of equity | Auto-sizes down to fit (not rejected) |
| **Daily loss** | 2% of starting equity | Halts all new trades |
| **Cash reserve** | 30% of equity | Blocks buys that would breach floor |
| **Portfolio drawdown** | 10% from peak | Halts all new buys, raise cash |
| **Losing streak** | 3 consecutive losses | Cuts position size by 50% |
| **Theme concentration** | 25% per theme | Blocks adding to overweight themes (AI, defense, energy, healthcare) |
| **Sector concentration** | 3 positions per sector | Blocks new positions in crowded sectors |
| **Market regime** | SPY vs 200/50 DMA | **Bearish**: no new longs. **Neutral**: half size, favor ETFs. **Bullish**: full size |
| **FOMC gate** | 3 days before FOMC | Max 2 positions at 3% each — auto-sizes down |
| **Momentum extension** | 20% above 50DMA | Rejects late-stage chasing |
| **Confidence floor** | 60% (55% after 5 dry scans) | Safety valve prevents over-filtering |
| **Price staleness** | 5% drift from scan price | Blocks stale recommendations at review time |

### Rule violation tracking
Every risk gate result (pass/fail) is logged per thesis in the `rule_checks` table. The feedback loop reports which rules block trades most often and the overall compliance rate.

## Project Structure

```
trading-agent/
├── agent.py             # Manual event → analysis → trade loop
├── scan.py              # Autonomous market scan → queue recommendations
├── dca.py               # Dollar-cost averaging with regime-aware scaling
├── review.py            # Review and execute pending recommendations
├── feedback.py          # Evaluate past trades, extract learnings
├── dashboard.py         # Portfolio view + equity chart
├── check_connection.py  # Smoke test for all connections
├── run_scan.sh          # Shell script for scheduled scans
├── core/
│   ├── config.py        # Environment config + broker factory
│   ├── broker.py        # BaseBroker interface + shared types
│   ├── broker_paper.py  # Local paper broker (SQLite + yfinance)
│   ├── broker_alpaca.py # Alpaca broker (real trading, plug-and-play)
│   ├── data_providers.py # yfinance + FMP fallback abstraction
│   ├── llm.py           # LLM client setup
│   ├── risk.py          # Risk gateway (13 hard-coded rules + macro shock detection)
│   ├── scanner.py       # Market data scanner (indices, sectors, watchlist, fundamentals)
│   ├── macro.py         # FRED macro data (13 economic indicators)
│   ├── calendar.py      # FOMC dates + earnings calendar
│   └── watchlist.py     # Core watchlist + discovery pool
├── data/
│   └── knowledge.py     # SQLite schema and data access (10 tables)
├── strategies/
│   ├── analyst.py       # Claude strategy engine (system prompt + structured output)
│   └── feedback.py      # Trade outcome review + performance metrics
├── logs/                # Scan logs, feedback logs, portfolio chart
└── knowledge.db         # SQLite database (auto-created)
```

## Switching to a Real Broker

The broker layer is plug-and-play. All commands work unchanged — just flip an env var.

```env
# Paper trading (default)
BROKER=paper

# Alpaca (real or paper)
BROKER=alpaca
ALPACA_API_KEY=PK...
ALPACA_SECRET_KEY=...
```

Both brokers implement the same `BaseBroker` interface. Adding a new broker (e.g., IBKR) means implementing one class with four methods.

## DCA (Dollar-Cost Averaging)

Regime-aware daily accumulation for structural conviction plays. Runs daily via cron alongside scans.

```bash
# Manage DCA plans
python dca.py                          # show active plans
python dca.py add SYMBOL AMOUNT THESIS # add a plan
python dca.py pause SYMBOL             # pause a plan
python dca.py resume SYMBOL            # resume a plan
python dca.py remove SYMBOL            # delete a plan
python dca.py run                      # execute today's buys
```

### Regime-Aware Scaling

DCA amounts are scaled based on market conditions:

| Condition | Scaling | Logic |
|---|---|---|
| SPY below 20DMA + semis -3% over 5d | **0.0x (PAUSE)** | Breakdown in progress, wait |
| SPY drops >2%/day but holds 20DMA | **2.0x** | Dip buy opportunity |
| SPY above 20DMA + semis bouncing from dip | **1.5x** | Bounce buy |
| SPY >5% above 20DMA | **0.5x** | Extended, slow down |
| Normal | **1.0x** | Standard DCA |

Supports fractional shares for expensive stocks ($600-$1400+).

## Claude Integration (Advanced Features)

### Prompt Caching
The ~5500-token system prompt is cached using Anthropic's `cache_control: ephemeral`. After the first call in each 5-minute window, subsequent calls serve from cache at 90% cost reduction.

### Structured Outputs (Tool Use)
Trade recommendations use forced tool use (`tool_choice`) with strict JSON schemas instead of regex-based parsing. This guarantees valid output with enum validation on fields like `side`, `strategy_bucket`, `catalyst_tier`.

### Data Provider Fallback
Primary: yfinance (free, real-time). Fallback: Financial Modeling Prep (`FMP_API_KEY` in `.env`). The `FallbackProvider` automatically switches when yfinance fails (common `KeyError: 'currentTradingPeriod'` bug).

### Macro Shock Detection
`check_macro_shock()` detects rate-driven selloffs and CPI shocks:
- SPY below 20DMA + semis -3% over 5d → blocks all new trades
- Both SPY and SMH down >2% intraday → blocks all new trades
- SMH down >2% while SPY <1% down → halves semi position sizes (rate rotation)

## Roadmap

### Phase 1: Swing Trading + DCA (current)
Stock-based swing trades + daily DCA targeting >20% annualized returns. Growth + momentum + supply chain plays with structured risk management.

**Validation criteria (30-60 days of paper trading):**
- Win rate: 45-60%
- Avg win > avg loss (1.5x+)
- Max drawdown < 10-12%
- No major rule violations
- Consistent rule compliance (>80%)

### Phase 2: Agentic Tool Use
Replace bulk data fetching with Claude tool-use loop. Claude calls tools (`get_stock_snapshot`, `get_fundamentals`, `get_technical_indicators`) on demand — fetches only what it needs for targeted analysis.

### Phase 3: Multi-Agent Screening
Use Haiku for cheap pre-screening (60+ stocks → 3-7 candidates), then Sonnet for deep thesis generation. 30-50% cost reduction.

### Phase 4: Options Trading
Event-driven options strategies for earnings, Fed decisions, and geopolitical catalysts.
- Earnings straddles/strangles
- Directional spreads on macro events
- Covered calls on existing positions
- Requires options data source and Greeks-aware risk gateway

### Phase 5: Tax-Optimized Strategy
- Tax-lot accounting with cost basis per lot
- Long-term vs short-term awareness in exit decisions
- Tax-loss harvesting
- Wash sale avoidance

### Phase 6: Full Autonomy
- Email/Slack notifications for recommendations
- Auto-execute below confidence/dollar thresholds
- Connect to real broker after proven paper track record
