# Financial Analysis App (v1.14.0)

A stock analysis application that fetches live data from Yahoo Finance, calculates key metrics, and lets you manage multiple watchlists/portfolios. Built with Streamlit (UI), FastAPI (REST API), and yfinance.

---

## Features

- **Portfolio management** — create multiple named watchlists, add/remove stocks, optionally track shares, average cost, and target weights (%), data persists across restarts
- **Curated market baskets** — one-click screening universes including Royalty & Streaming, Precious Metal Producers, Silver & Junior Explorers, Dividend Aristocrats, Global Quality Leaders, and European Stalwarts
- **Company search** — type a company name or ticker in the search box to find and add stocks; no need to know the exact symbol
- **File import** — upload a `.txt` or `.csv` with company names, plain tickers, or prefixed tickers; the app resolves them automatically
- **Metrics per stock** — Price, Currency, Price (EUR), SMA200, SMA50, ATR %, vs SMA50 %, vs SMA200 %, RSI, P/E, EV/EBITDA, FCF Yield %, P/FCF, Trend signal, Valuation, ATH/ATL, 52W High/Low %, Debt/Equity, Revenue Growth, Profit Margin, Beta, Sector, Business Model, Dividend Yield, Market Cap, Mining Lifecycle, Commodity, Cash Runway, Dilution Risk, Net Cash Backing %, Metal Benchmark, Metal Beta (90d), Metal Corr (90d), vs Metal 3M %, Metal Divergence, Share Dilution 1Y %, Burn Trend, Insider Signal, and Insider Held %
- **Cross-Listing Fundamental Enrichment & FX Normalization** — Automatically enriches European/German cross-listings (`.F`, `.DU`, `.MU`, `.SG`) from their North American primary listings (`PRIMARY_SYMBOL_MAP`) with 5-minute TTL caching and converts analyst target prices into the trading currency
- **Opportunity Map & Peer Comparison Charts** — Interactive `Buy Score vs. 3M Metal Spread` scatter plot in Analysis and multi-stock `Base = 100` peer comparison with optional metal benchmark overlay in Charts
- **AI Portfolio Analyst Tab (Free / Gemini)** — Built-in chat tab (`AI analyst`) powered by a zero-cost Local Portfolio Copilot by default, with optional free-tier **Google Gemini** (`GEMINI_API_KEY`) or local LLM (`LLM_BASE_URL`) multi-turn tool execution
- **Historical Snapshot Tracking & Score Deltas** — Persists up to 30 analysis snapshots per portfolio (`snapshot_manager.py`) to show `Δ Score`, `Δ Price (%)`, `Score Change`, a "What changed since last scan" banner, and historical Buy Score trend charts
- **Jurisdiction Risk Classification** — Tags mining stocks by operating region and risk tier (`Tier 1 (Low Risk)`, `Tier 2 (Moderate)`, `Tier 3 (Elevated)`, `Diversified`) from company summaries with zero extra API calls
- **Cross-Listed Duplicate Detection & Smart In-App Alerts** — Flags duplicate cross-listings sharing the same resolved `Primary Symbol` (e.g., `RG3.MU` & `RGLD`) and evaluates customizable in-app buying alert thresholds (`evaluate_alerts`)
- **Personal Buy Targets, Buy Zones & Thesis Notes** — Set target buy prices and investment notes per ticker in Build Portfolio; automatically flags `BUY ZONE` entries across tables, strategy pills, and Smart Buying Alerts
- **Catalysts, Earnings Calendar & Tagged News** — Fetches upcoming earnings/ex-dividend dates and recent headlines (`get_ticker_catalysts`) with automatic cross-listing fallback and mining catalyst tags (`Dilution / Financing`, `M&A / Deal`, `Earnings / Guidance`, `Dividend`, `Permitting / Risk`)
- **90-Day Return Correlation Heatmap** — Visualizes pairwise daily return correlation across selected peers and metal benchmarks (`GC=F`, `SI=F`, `PL=F`, `HG=F`) to verify genuine portfolio diversification
- **Automated CLI & API Opportunity Screening** — `main.py` CLI flags (`--portfolio`, `--min-score`, `--top`, `--exclude-high-dilution`, `--notify` via Discord/Slack/Telegram) plus FastAPI endpoints `/analyze`, `/macro`, `/opportunities`, `/scan-all`, `/catalysts/{symbol}`, `/alerts/{portfolio}`, `/snapshots/{portfolio}`, and `/health`
- **Precious Metals Macro Pulse** — Live spot/futures banner (`GC=F` Gold, `SI=F` Silver, `PL=F` Platinum, `PA=F` Palladium, `HG=F` Copper), mining ETFs (`GDX`, `GDXJ`, `SIL`), DXY, 30-day sparklines, Gold/Silver ratio, miners-vs-metal 1M spread signals, plus cross-asset macro ratios: Gold/Oil (`CL=F`), Gold/S&P 500 (`^GSPC`), US 10Y Yield (`^TNX`), and TIPS (`TIP`)
- **Metal-Relative Divergence & Beta Engine** — Computes 90-day rolling Beta/Correlation and 3-month return spread against each resource stock's primary metal (`GC=F`, `SI=F`, `PL=F`, `HG=F`), flagging `Lagging Metal (Setup)` catch-up opportunities and separating dilution-risk laggards
- **Share Dilution, Burn Trend & Insider Conviction** — Tracks YoY share count dilution % from balance sheets, quarterly cash-burn momentum (`Cash Flow +`, `Improving`, `Steady Burn`, `Accelerating Burn`), and 6-month open-market insider buying signals
- **Stage-Aware Buying Score** — Calibrates the 0–100 composite Buy Score along the Lassonde Curve (`Junior Explorer` / `Developer` weight net cash backing, cash runway, and insider buying instead of P/E or margins; `Producer` / `Royalty & Streaming` incorporate `EV/EBITDA` and `FCF Yield %`)
- **Capital Allocation & Deploy Planner (EUR)** — Computes EUR position values, unrealized P&L, weight drift vs. targets, and recommends how to deploy new EUR capital across underweight, low-dilution opportunities
- **Resource Portfolio Exposure, Risk Metrics & Strategy Pills** — Filter buying opportunities by `Metal laggards (Catch-up)`, `Insider net buying`, and `Low-dilution juniors`, inspect EUR value-weighted (or equal-weight) Lassonde stage and commodity mix charts, plus blended 90d metal beta, weighted ATR %, and tracked EUR value
- **Instant Startup Snapshot Auto-Load, Selective Retry & Persistent Alerts** — Automatically loads the latest saved snapshot with deltas on startup, lets you retry only failed tickers without re-scanning healthy rows, persists smart buying alert thresholds per portfolio (`alert_rules`), and keeps API/UI versions synced from `pyproject.toml` (`version.py`)
- **Simply Wall St 5-Pillar Snowflake Radar Chart** — Interactive polar visualization (Value, Future Growth, Past Performance, Financial Health, Dividend Sustainability; 0–30 score) embedded into opportunity dossiers and the charts tab
- **Screaming Buys Multi-Factor Confluence Engine** — Spots rare high-conviction setups passing all 4 gates (`Buy Score ≥ 75`, `Top Opportunity`, stage-aware Snowflake `≥ 20/30` or `≥ 16/24` early-stage, and `Very Cheap` / backed `Cheap` valuation) while blocking high-dilution, `T3: Peak & Decline`, and `Value Trap Risk` names; highlights near-misses (`High Conviction` 3/4) and integrates with Smart Buying Alerts
- **Lassonde Curve 2.0 Framework & Trajectory Engine** — Maps resource stocks onto Allan Barry Laboucan's *Lassonde Curve 2.0* with auto-detected **Classic vs. Bull Market** macro regimes (plus manual override), the shaded **Valley of Death** development discount window, **Late Dev / Re-Rating** phase, and three post-production trajectories (**T1: Sustained Growth**, **T2: Plateau**, **T3: Peak & Decline**)
- **Mining Lifecycle Classification (Lassonde Curve)** — Auto-classifies resource companies into **Junior Explorer**, **Developer**, **Producer**, or **Royalty & Streaming**, tailoring fundamental models for pre-revenue vs producing miners
- **Commodity & Mineral Exposure Tagging** — Identifies primary exposure to **Precious Metals** (Gold, Silver, PGMs), **Critical & Energy Transition Metals** (Copper, Uranium, Lithium, Nickel, Cobalt, Rare Earths, Graphite), and Base/Industrial Metals
- **Cash Runway & Dilution Risk Engine** — Calculates operating cash burn rate, months of cash runway, and net cash backing % of market cap for exploration companies, providing automated dilution risk alerts (`High (< 12 mos)` / `Moderate` / `Low`)
- **Business Model Categorization & Interactive Filtering** — Multi-select filtering across Mining Lifecycle, Commodity, Dilution Risk, Business Model, and Sector
- **Trend signals** — STRONG BUY / BULLISH / OVERBOUGHT / HOLD / OVERSOLD / BEARISH, based on dual SMA + RSI + P/E
- **EUR conversion** — prices in non-EUR currencies (USD, GBp, CAD, etc.) are auto-converted using live FX rates
- **Color-coded table** — trend, valuation, RSI, 52W distance, and progress bars are highlighted for quick scanning
- **Optimized data representation** — automatic default formatting in the UI shortens decimal metrics to 2 digits after the separator (e.g. `1.20` instead of `1.200000`), while displaying Target Upside as a clean whole integer percentage without decimal separator
- **Clean logging & diagnostics** — built-in suppression of upstream third-party deprecation warnings (`yfinance` / `pandas`), structured logging, and full `ruff` lint compliance
- **Interactive charts** — candlestick price chart with SMA200, SMA50, and RSI subplot per stock
- **Export** — download results as CSV or Excel
- **REST API** — `/analyze` endpoint for programmatic access

### Supported exchanges

| Prefix    | Exchange                       | Yahoo suffix |
|-----------|--------------------------------|--------------|
| `FRA:`    | Frankfurt                      | `.F`         |
| `ETR:`    | XETRA                          | `.DE`        |
| `NASDAQ:` | NASDAQ                         | *(none)*     |
| `NYSE:`   | New York Stock Exchange        | *(none)*     |
| `LSE:`    | London Stock Exchange          | `.L`         |
| `CVE:`    | TSX Venture (Canada)           | `.V`         |
| `TSX:`    | Toronto Stock Exchange         | `.TO`        |
| `EPA:`    | Euronext Paris                 | `.PA`        |
| `AMS:`    | Euronext Amsterdam             | `.AS`        |
| `BIT:`    | Borsa Italiana (Milan)         | `.MI`        |
| `BME:`    | Bolsa de Madrid                | `.MC`        |
| `ASX:`    | Australian Securities Exchange | `.AX`        |
| `HKG:`    | Hong Kong Stock Exchange       | `.HK`        |
| `TYO:`    | Tokyo Stock Exchange           | `.T`         |
| `SWX:`    | SIX Swiss Exchange             | `.SW`        |

Plain Yahoo Finance symbols (e.g. `AAPL`, `MSFT`) are also accepted without a prefix.

---

## Quick start with Docker (recommended)

Requires [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/).

### Step 1 — Clone the repo

```bash
git clone <repository_url>
cd Finance
```

### Step 2 — Set up user accounts

Copy the credentials template:

```bash
cp .env.example .env
```

Open `.env` in any text editor. You'll see:

```
AUTH_USERNAME=admin
AUTH_PASSWORD_HASH=your_sha256_hash_here
```

Replace `admin` with your chosen username, then generate a hash for your password:

```bash
python3 -c "import hashlib; print(hashlib.sha256(b'yourpassword').hexdigest())"
```

Paste the output as the value of `AUTH_PASSWORD_HASH`. Example finished `.env`:

```
AUTH_USERNAME=mladen
AUTH_PASSWORD_HASH=5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8
```

**Two accounts** (e.g. you and a friend) — use the plural keys with comma-separated values, keeping the order consistent:

```
AUTH_USERNAMES=mladen,friend
AUTH_PASSWORD_HASHES=<hash_for_mladen>,<hash_for_friend>
```

> `.env` is listed in `.gitignore` and `.dockerignore` — it will never be committed to git or baked into the Docker image.

### Step 3 — Build and start

```bash
docker-compose up --build -d
```

| Service            | URL                        |
|--------------------|----------------------------|
| Streamlit UI       | http://localhost:8501      |
| FastAPI            | http://localhost:8000      |
| API docs (Swagger) | http://localhost:8000/docs |

Portfolio data is stored in a named Docker volume (`finance_portfolios`) and survives container restarts.

### Common commands

```bash
# Start (already built)
docker-compose up -d

# View live logs
docker-compose logs -f

# View logs for one service only
docker-compose logs -f streamlit
docker-compose logs -f api

# Stop containers (portfolio data is kept)
docker-compose down

# Rebuild after code changes
docker-compose up --build -d

# Stop and delete all portfolio data
docker-compose down -v
```

### Editing settings without rebuilding

`config.ini` is mounted read-only from the host into both containers, so you can change any setting and restart without a rebuild:

```bash
# Edit config.ini, then:
docker-compose restart
```

---

## Local development (without Docker)

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (recommended for 10x-100x faster package installation) or standard Python `pip`

### Setup

#### Option A: Using `uv` (Recommended)

```bash
git clone <repository_url>
cd Finance

# Create the virtualenv
uv venv --python 3.14

# Activate the venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

# Install all dependencies instantly
uv pip install -r requirements.txt -r dev-requirements.txt
```

#### Option B: Using standard Python (`venv` / `pip`)

```bash
git clone <repository_url>
cd Finance

python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -r requirements.txt
pip install -r dev-requirements.txt   # optional, for tests and linting
```

### Run the Streamlit app

```bash
streamlit run streamlit_app.py
```

Opens at http://localhost:8501.

### Run the API

```bash
uvicorn api:app --reload
```

Opens at http://localhost:8000. Interactive docs at http://localhost:8000/docs.

### Run the console analyser

```bash
python main.py
# Or screen a specific portfolio with webhook alerts:
python main.py --portfolio "Björn Klimpel" --min-score 65 --top 10 --exclude-high-dilution --notify
```

Reads tickers from `config.ini` → `raw_data` (or `--portfolio`), prints results to the terminal, and optionally sends alerts to `ALERT_WEBHOOK_URL` or `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`.

---

## Using the app

### 1. Create a portfolio

Open the sidebar and click **＋ New**, give it a name, and click **Create**. You can have as many portfolios as you like and switch between them in the dropdown.

### 2. Add stocks

Go to the **Build Portfolio** tab.

**Search by name or ticker** — type anything in the search box (e.g. "Apple", "SAP", "ASML") and pick from the live results.

**Import from file** — upload a plain text or CSV file with one entry per line. Supported formats per line:

```
# Company names
Apple Inc
ASML Holding

# Plain Yahoo symbols
AAPL
MSFT

# Prefixed symbols
NASDAQ:NVDA
ETR:SAP
FRA:RWE
LSE:SHEL
```

The app will search unrecognised lines as company names and show you a confirmation table before adding anything.

### 3. Export and share a portfolio

At the bottom of the **Build Portfolio** tab there is an **Export / Import** section.

- **Export** — downloads the current portfolio as a `<name>.json` file. Send this file to a colleague or import it on another instance.
- **Import** — upload a previously exported `.json` file. You can rename it before saving. If a portfolio with that name already exists you will be warned before it is overwritten.

### 4. Run analysis

Switch to the **Analysis** tab and click **▶ Run Analysis**. Results are cached for 5 minutes — clicking the button again within that window returns instantly. Download the table as CSV or Excel using the buttons below the results.

**Trend signals explained:**

| Signal     | Meaning                                                |
|------------|--------------------------------------------------------|
| STRONG BUY | Price > SMA50 > SMA200, RSI 30–70, P/E below threshold |
| BULLISH    | Price > SMA200, RSI 30–70, P/E below threshold         |
| OVERBOUGHT | Price > SMA200 but RSI > 70                            |
| HOLD       | In uptrend but P/E too high, or neutral conditions     |
| OVERSOLD   | Price < SMA200 and RSI < 30                            |
| BEARISH    | Price < SMA200                                         |

**Valuation labels** are based on P/E ratio (configurable thresholds) refined by PEG ratio when earnings growth data is available.

### 4. Charts

Switch to the **Charts** tab, pick a stock from the dropdown and a time period. The chart shows a candlestick with SMA200 and SMA50 overlaid, plus an RSI subplot. Toggle **Compare vs. metal** to overlay indexed (`Base = 100`) performance and relative strength (`Stock / Metal`) against the stock's primary commodity benchmark (`GC=F`, `SI=F`, `PL=F`, or `HG=F`). If you have run the analysis, key metrics are shown above the chart.

### 5. API access

The `/analyze` endpoint accepts a comma-separated list of tickers:

```
GET http://localhost:8000/analyze?tickers=NASDAQ:AAPL,ETR:SAP,LSE:SHEL
```

The `/macro` endpoint returns live precious metals spot/futures benchmarks, Gold/Silver & Gold/Platinum ratios, and miners-vs-metal 1M spreads:

```
GET http://localhost:8000/macro?period=1y
```

The `/opportunities` endpoint screens a portfolio or ticker list for ranked buying opportunities:

```
GET http://localhost:8000/opportunities?portfolio=Bj%C3%B6rn%20Klimpel&min_score=65&commodity=Silver
```

If no `tickers` parameter is provided to `/analyze` it uses the default list from `config.ini`. Full parameter documentation is available at `/docs`.

---

## Configuration

All settings live in `config.ini`. The file is mounted into Docker containers so changes take effect after a `docker-compose restart` without rebuilding.

```ini
[General]
# Default ticker list used by the API when no tickers are supplied
raw_data = NASDAQ:AAPL,ETR:SAP

sma_period = 200            # Long SMA period (days)
sma_short_period = 50       # Short SMA period (days)
rsi_period = 14             # RSI period (days)
kgv_max_threshold = 25      # Max P/E for BULLISH signal
history_period = 1y         # History window for SMA calculation

retries = 3                 # Yahoo Finance retry attempts per ticker
retry_delay_seconds = 5     # Delay between retries
max_workers = 10            # Parallel fetch threads

sort_by_column = KGV        # Column to sort results by (use English column names)
sort_ascending = True

ath_atl_threshold_percent = 5   # % proximity to ATH/ATL to trigger Near ATH/ATL label
pe_cheap_threshold = 15         # P/E below this → Cheap
pe_expensive_threshold = 30     # P/E above this → Expensive
peg_max_threshold = 1.0         # PEG below this → good PEG label

[Metrics]
include_dividend_yield = True
include_market_cap = True
```

---

## Project structure

```
Finance/
├── streamlit_app.py       # Streamlit UI — portfolios, search, analysis, charts
├── financial_analyzer.py  # Core logic — data fetch, metric calculation, categorization
├── portfolio_manager.py   # Portfolio CRUD & persistent alert rules — JSON files in portfolios/
├── snapshot_manager.py    # Historical scan snapshots & delta calculations
├── version.py             # Single-source-of-truth APP_VERSION loader (from pyproject.toml)
├── .github/workflows/     # GitHub Actions CI (ruff + pytest on Python 3.11–3.13)
├── api.py                 # FastAPI REST endpoint
├── main.py                # Console entry point
├── agent.py               # AI Agent functionality (POC)
├── tools.py               # Agent tools & financial analysis integrations
├── config.ini             # All configurable settings
├── pyproject.toml         # Hatchling build & dev tooling configuration
├── uv.lock                # Lockfile for reproducible uv environment
├── requirements.txt       # Python dependencies
├── dev-requirements.txt   # Dev/test dependencies
├── Changelog.md           # Project version history and release notes
├── RELEASE_NOTES.md       # Detailed release notes per version
├── Dockerfile             # Single image for both services
├── docker-compose.yml     # Orchestrates Streamlit + API + volume
├── .dockerignore
├── tests/
│   ├── test_financial_analyzer.py
│   ├── test_portfolio_manager.py
│   ├── test_analyze_tickers.py
│   ├── test_tools.py
│   ├── test_agent.py
│   ├── test_api.py
│   └── test_ui_formatting.py
└── portfolios/            # Created at runtime, gitignored
    └── <name>.json        # One file per portfolio
```

---

## 🛠️ Development Roadmap & Maintenance Plan

This project uses modern Python dependency management (`pyproject.toml`, `uv.lock`) for guaranteed reproducibility.

**Current Stability Baseline:**
The codebase is stable and fully tested with Python versions **3.11 through 3.13**. This range is supported by current library releases (`yfinance`, `pandas`).

**Future Maintenance Goal (Next Phase):**
The next goal is to investigate and implement compatibility with Python 3.14/3.15, pending major library releases for `yfinance` and `pandas`. This ensures the application stays modern while maintaining production stability.

---

## Running tests

```bash
# Activate venv first
pytest
```

## Code quality

```bash
black .           # Format
ruff check .      # Lint
ruff check . --fix  # Auto-fix lint issues
```

## Contributing
Your help is appreciated! If you find a bug or have a suggestion for improvement, please open an issue. To contribute code changes:
1. Fork the repository.
2. Create a new branch (`git checkout -b feature/AmazingFeature`).
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`).
4. Push to the branch (`git push origin feature/AmazingFeature`).
5. Open a Pull Request.
```
