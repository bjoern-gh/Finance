# Release Notes — Version 1.14.0

**Release Date:** January 2, 2027  
**Build:** v1.14.0  
**Test Suite:** 189 passing tests (`1.67s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.14.0 introduces the **Screaming Buys multi-factor confluence engine** to spotlight rare, highest-conviction setups where **Buy Score**, **Opportunity Rating**, **stage-aware Snowflake score**, and **Very Cheap / backed Cheap valuation** all align — while automatically blocking high-dilution, `T3: Peak & Decline`, and value-trap stocks.

---

## Key Highlights & Improvements

### 1. Screaming Buys Confluence Engine (`financial_analyzer.py`)
- **4 Core Gates (`classify_screaming_buy`, `annotate_screaming_buys`)**:
  - `Buy Score ≥ 75`
  - `Opportunity Rating = Top Opportunity` (excludes `Value Trap Risk`)
  - Stage-aware Snowflake: `≥ 20/30` (Producers / Royalty / Non-Mining) or `≥ 16/24` (early-stage Juniors & Developers)
  - Valuation: `"Very Cheap"` or `"Cheap"` backed by `Target Upside ≥ 25%`, `FCF Yield ≥ 6%`, `EV/EBITDA ≤ 8x`, or `Net Cash Backing ≥ 25%`
- **Safety Disqualifiers**: Blocks `High (< 12 mos)` dilution risk, Lassonde 2.0 `T3: Peak & Decline`, and `Value Trap Risk`.
- **Bonus Catalysts & Near-Misses**: Scores `In Buy Zone`, `Metal Catch-up`, `Insider buying`, `Late Dev / Re-Rating`, `T1 Growth`, and `Tier 1 Jurisdiction`; surfaces `High Conviction (3/4)` near-misses with the exact missing criterion.
- **Alerts Integration**: `evaluate_alerts()` prepends `SCREAMING BUY (4/4 confluence)` when triggered.

### 2. UI Spotlight, Strategy Pills & Table Columns (`streamlit_app.py`)
- **Screaming Buys Spotlight**: Prominent top-of-results cards (up to 4) or a calm `0 Screaming buys · N High Conviction` summary when nothing meets all 4 gates.
- **Strategy Pills & Badges**: New **`Screaming buys`** (auto-selected when present) and **`High conviction (3/4)`** pills, Opportunity Dossier badges, and color-coded `Conviction`, `Conviction Score`, `Core Criteria Hit`, and `Conviction Reasons` columns.

---

# Release Notes — Version 1.13.0

**Release Date:** January 2, 2027  
**Build:** v1.13.0  
**Test Suite:** 188 passing tests (`1.14s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.13.0 introduces **Lassonde Curve 2.0** (Classic vs. Bull Market regime detection, restored Valley of Death discount window, and three post-production trajectories), rounds out the macro backdrop with **cross-asset precious metals ratios** (Gold/Oil, Gold/S&P 500, US 10Y Yield, TIPS), speeds up daily workflows via **auto-loading the latest saved snapshot** and **selective failed-ticker retries**, upgrades portfolio exposure to **EUR value-weighted allocations and risk metrics** (blended metal beta & weighted ATR %), adds **persistent per-portfolio smart alert thresholds**, and introduces **single-source-of-truth versioning** plus **GitHub Actions CI**.

---

## Key Highlights & Improvements

### 1. Lassonde Curve 2.0 (`financial_analyzer.py`, `streamlit_app.py`)
- **Market Regime Detection (`detect_lassonde_market_regime`)**: Evaluates `GC=F`, `SI=F`, `HG=F`, `GDX`, and Gold/Oil / 3M Gold momentum to classify **Bull Market**, **Transitional**, or **Classic (Bear/Neutral)** regimes with zero extra API calls.
- **Stage & Post-Production Trajectory Engine (`classify_lassonde_curve_2`, `annotate_lassonde_curve_2`)**: Maps resource tickers across **Pre-Discovery**, **Discovery**, restored **Valley of Death**, **Late Dev / Re-Rating**, and the three post-production trajectories (**T1: Sustained Growth**, **T2: Plateau**, **T3: Peak & Decline**).
- **Interactive Curve Visualization (`build_lassonde_curve_2_chart`)**: Overlays Classic and Bull curves with a shaded Valley of Death window, `Auto` / `Bull Market` / `Classic` `st.segmented_control`, regime KPIs, trajectory counts, Opportunity Dossier badges, and synced table columns (`Lassonde 2.0 Stage`, `Lassonde Trajectory`, `Lassonde Action`).

### 2. Cross-Asset Macro Ratios (`financial_analyzer.py`, `streamlit_app.py`)
- **Expanded Benchmarks**: Added `CL=F` (WTI Crude Oil), `^TNX` (US 10Y Yield), `TIP` (TIPS Bond ETF), and `^GSPC` (S&P 500) to `PRECIOUS_METALS_BENCHMARKS`.
- **Actionable Miner Margin & Rate Signals**: Computes Gold/Oil ratio (flagging AISC margin tailwinds at `>= 30.0`), Gold/S&P 500 ratio, US 10Y yield 1M change (highlighting easing rate headwinds at `<= -5.0%`), and TIPS 1M trend in Row 3 of Macro Pulse.

### 3. Instant Startup Snapshots & Selective Retry
- **Auto-Load on Startup (`snapshot_to_dataframe`)**: Displays the most recent saved snapshot immediately when opening the Analysis tab, complete with buy-target annotations and delta comparisons against the previous scan.
- **Retry Failed Tickers Only**: Re-fetches only rows in the error expander, merges recovered tickers into the current analysis results, and saves an updated snapshot without wasting calls on healthy symbols.

### 4. Value-Weighted Portfolio Exposure & Risk Metrics
- **Position-Aware Mix (`calculate_portfolio_risk_metrics`)**: Weights Lassonde lifecycle stage and commodity exposure by EUR position value when holdings exist (equal ticker weight otherwise).
- **Portfolio Risk KPIs**: Surfaces `Blended metal beta (90d)`, `Avg / weighted ATR (%)`, and `Tracked EUR value`.

### 5. Persistent Smart Alert Thresholds
- **Saved Rules per Portfolio (`get_alert_rules`, `save_alert_rules`)**: Stores smart alert thresholds (`min_buy_score`, `max_rsi`, `max_vs_metal_3m`, `require_low_dilution`, `alert_insider_buying`) inside each portfolio JSON and preserves them across saves.

### 6. Single-Source-of-Truth Versioning & CI
- **Dynamic Version Loading (`version.py`)**: Reads `project.version` from `pyproject.toml` via stdlib `tomllib` and feeds `FastAPI`, `/health`, and the Streamlit header caption.
- **GitHub Actions CI (`.github/workflows/ci.yml`)**: Runs `ruff check .` and `pytest -q` across Python `3.11`, `3.12`, and `3.13` on pushes and PRs to `main`.

---

# Release Notes — Version 1.12.0

**Release Date:** December 29, 2026  
**Build:** v1.12.0  
**Test Suite:** 184 passing tests (`3.51s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.12.0 introduces **personal Buy Targets & thesis notes with automatic `BUY ZONE` alerts**, a **mining catalysts & tagged news panel** (earnings, ex-dividend, financing/dilution headlines with cross-listing fallback), a **90-day return correlation heatmap** for peer diversification checks, and a **cross-portfolio `/scan-all` API endpoint** alongside a Docker `/health` check upgrade.

---

## Key Highlights & Improvements

### 1. Personal Buy Targets, Buy Zones & Thesis Notes
- **Editable Thesis Fields (`portfolio_manager.py`)**: Track optional `buy_target` price and `notes` per ticker in the Build Portfolio editor.
- **Automatic `BUY ZONE` Detection (`annotate_buy_targets`, `evaluate_alerts`)**: Flags stocks trading at or below your target price, surfaces an **`In Buy Zone`** strategy pill in Buying Opportunities, and fires smart alerts automatically.

### 2. Mining Catalysts, Earnings Calendar & Tagged News
- **Headlines & Calendar (`get_ticker_catalysts`)**: Pulls recent news (handling nested `yfinance` schemas) and upcoming earnings/ex-dividend dates with automatic fallback to `Primary Symbol` for regional listings.
- **Keyword Risk Tagging**: Highlights `Dilution / Financing`, `M&A / Deal`, `Earnings / Guidance`, `Dividend`, and `Permitting / Risk` headlines directly inside the Charts tab and via `GET /catalysts/{yahoo_symbol}`.

### 3. 90-Day Return Correlation Heatmap
- **Diversification Matrix (`calculate_correlation_matrix`, `build_correlation_heatmap`)**: Displays pairwise daily return correlations across compared peers and metal benchmarks (`GC=F`, `SI=F`, `PL=F`, `HG=F`).

### 4. Multi-Portfolio Scanning & Docker Polish
- **Cross-Portfolio Scan (`GET /scan-all`)**: Deduplicates tickers across all saved portfolios and returns ranked buying opportunities.
- **Healthcheck Upgrade**: Pointed `docker-compose.yml` API healthcheck to `/health` and synced API version to `1.12.0`.

---

# Release Notes — Version 1.11.0

**Release Date:** December 22, 2026  
**Build:** v1.11.0  
**Test Suite:** 183 passing tests (`0.86s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.11.0 adds **historical Buy Score & snapshot delta tracking**, **mining jurisdiction risk classification**, **cross-listed duplicate ticker detection**, **configurable in-app and REST smart alerts**, and **expanded cross-listing/royalty mappings**. It turns each scan from a one-off snapshot into a longitudinal tracker that highlights newly emerging buying setups and risk shifts over time.

---

## Key Highlights & Improvements

### 1. Historical Snapshots & Delta Tracking (`snapshot_manager.py`)
- **Persistent Scan History**: Saves compact timestamped snapshots under `portfolios/.snapshots/` (up to 30 per portfolio) with atomic writes.
- **Score & Price Deltas**: Automatically computes `Δ Score`, `Δ Price (%)`, `Δ RSI`, and `Score Change` labels, highlights new Top Opportunities and new High-Dilution flags, and renders a **Historical Buy Score trend** chart in the Charts tab.

### 2. Mining Jurisdiction Risk Engine
- **Zero-Latency Classification (`determine_jurisdiction_risk`)**: Parses company summaries and country metadata to assign `Tier 1 (Low Risk)`, `Tier 2 (Moderate)`, `Tier 3 (Elevated)`, or `Diversified` tiers.
- **UI & Buy Score Integration**: Adds Jurisdiction Tier badges, color-coded columns, multi-select filtering, and elevated-risk flags in Opportunity Dossiers.

### 3. Duplicate Detection, Smart Alerts & Expanded Registries
- **Cross-Listed Duplicate Warnings (`find_duplicate_holdings`)**: Flags duplicate listings pointing to the same underlying company (e.g., `RG3.MU` & `RGLD`).
- **Configurable Alert Rules (`evaluate_alerts`)**: Interactive threshold expander in Analysis (min Buy Score, max RSI, metal-lagging spread, exclude high dilution, insider buying).
- **Mapping Upgrades**: Added `PA2.F`, `EOAA.F`, `DHL.F`, `DTE.F`, `LYIC.F`, `4BY1.F`, `ZJS1.MU` to `PRIMARY_SYMBOL_MAP` and added junior royalty issuers (`Nations Royalty`, `Versamet Royalties`, `Silver Crown Royalties`, `Summit Royalties`) to royalty registries.

### 4. REST API & AI Analyst Updates
- **New FastAPI Endpoints**: Added `GET /health`, `GET /snapshots/{portfolio}`, and `GET /alerts/{portfolio}`, and synced API `version` to `1.11.0`.
- **AI Analyst Upgrades**: Added snapshot delta and jurisdiction-comparison intents and starter pills to `LocalPortfolioCopilot`.

---

# Release Notes — Version 1.10.0

**Release Date:** December 14, 2026  
**Build:** v1.10.0  
**Test Suite:** 179 passing tests (`0.83s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.10.0 activates **cross-listing fundamental enrichment with FX-normalized analyst targets**, adds **volatility and moving-average entry timing metrics**, introduces interactive **Opportunity Map** and **multi-peer comparison** charts, launches a zero-cost **AI Portfolio Analyst** tab (offline Local Copilot by default, with optional free-tier Google Gemini or local LLM support), and delivers **automated CLI/webhook and REST API opportunity screening**.

---

## Key Highlights & Improvements

### 1. Cross-Listing Fundamental Enrichment & FX Target Normalization
- **Primary Listing Enrichment (`_enrich_stock_info`)**: Regional tickers (`.F`, `.DU`, `.MU`, `.SG`) now automatically inherit missing `info` fields, balance-sheet share counts, cash-flow statements, and insider buying data from their primary North American listings via `_get_cached_primary_ticker` (5-minute TTL cache).
- **FX-Safe Analyst Targets**: `_get_analyst_metrics` converts cross-listed analyst targets from `_primaryCurrency` to the stock's trading currency before computing `Target Upside (%)`.

### 2. Entry Timing Indicators & Visual Charts
- **Entry Timing (`_calculate_entry_timing_metrics`)**: Computes `ATR (%)` (14-day), `vs SMA50 (%)`, and `vs SMA200 (%)` directly on cached price history with pullback zone highlighting.
- **Opportunity Map (`build_opportunity_scatter`)**: Interactive scatter plot of `Buy Score` vs. `vs Metal 3M (%)` colored by Lassonde Curve stage.
- **Multi-Peer Comparison (`build_peer_comparison_chart`)**: Compare multiple portfolio peers on an indexed `Base = 100` chart alongside `GC=F`, `SI=F`, `PL=F`, or `HG=F`.

### 3. AI Portfolio Analyst Tab (Free / Gemini-First)
- **Zero-Cost Default (`LocalPortfolioCopilot`)**: Answers macro, catch-up setup, cash runway/dilution, insider buying, and EUR deployment queries immediately with no paid API keys.
- **Gemini & Local LLM Multi-Turn Loop**: Supports `GEMINI_API_KEY` (via Gemini's OpenAI-compatible endpoint) or `LLM_BASE_URL` with a multi-turn tool-execution loop (`screen_buying_opportunities`, `get_macro_pulse_summary`, etc.).

### 4. Automated CLI Alerts & `/opportunities` API
- **CLI Screening & Notifications (`main.py`)**: Supports `--portfolio`, `--min-score`, `--top`, `--exclude-high-dilution`, and `--notify` (Discord/Slack webhook or Telegram Bot).
- **REST Screening (`GET /opportunities`)**: Programmatic endpoint in `api.py` filtering by portfolio, minimum Buy Score, commodity, lifecycle, and dilution safety.

---

# Release Notes — Version 1.9.0

**Release Date:** December 6, 2026  
**Build:** v1.9.0  
**Test Suite:** 172 passing tests (`0.78s`)  
**Code Quality:** 0 Ruff violations  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (tested with 1.67+), FastAPI 0.108+  

---

## Executive Summary

Version 1.9.0 upgrades the platform from isolated single-stock analysis to **metal-relative precious metals cycle analysis, dilution/insider conviction tracking, and stage-aware capital allocation**. It introduces a live Precious Metals Macro Pulse (spot metals, Gold/Silver ratio, and miners-vs-spot spreads), a 90-day Metal Beta & Divergence engine to surface catch-up setups, YoY share dilution & 6M insider buying signals, mining cash-flow multiples (`EV/EBITDA`, `FCF Yield %`, `P/FCF`), a Lassonde-Curve-aware Buy Score, optional holdings & EUR capital deployment planning, and an interactive Stock vs. Metal relative strength chart.

---

## Key Highlights & Improvements

### 1. Precious Metals Macro Pulse & Cross-Metal Ratios
- **Live Macro Banner (`render_macro_pulse`)**: Toggleable `@st.fragment` header on the Analysis tab displaying spot futures (`GC=F` Gold, `SI=F` Silver, `PL=F` Platinum, `HG=F` Copper), mining ETFs (`GDX`, `GDXJ`, `SIL`), and the US Dollar Index (`DX-Y.NYB`) with USD/EUR prices, 1M deltas, and 30-day trend sparklines.
- **Cycle Timing Signals**: Automatically computes the **Gold/Silver Ratio** (flagging `Silver Cheap (>80)` windows), **Gold/Platinum Ratio**, and **Miners vs. Spot 1M Spreads** (`GDX vs Gold`, `SIL vs Silver`, `GDXJ vs GDX`) to highlight when mining equities lag rising spot metals.
- **API & Agent Integration**: Added `GET /macro` in `api.py` and `get_macro_pulse_summary` in `tools.py` / `agent.py`.

### 2. Metal-Relative Divergence & Beta Engine
- **Underlying Benchmark Alignment**: `calculate_metal_relative_metrics` maps each resource stock's primary `Commodity` (`Gold`, `Silver`, `PGM`, `Copper`) to its futures benchmark (`GC=F`, `SI=F`, `PL=F`, `HG=F`) and computes **90-day Metal Beta**, **90-day Correlation**, and **vs Metal 3M (%)**.
- **Catch-Up Setup Detection**: Flags stocks underperforming a rising spot metal by ≥ 5% over 3 months as `Lagging Metal (Setup)` when cash runway is healthy, or `Lagging (Dilution Risk)` when runway is < 12 months.

### 3. Share Dilution History, Burn Trend & Insider Buying Signals
- **YoY Share Dilution (`Share Dilution 1Y (%)`)**: Computed from `quarterly_balance_sheet` / `balance_sheet` share counts, rewarding disciplined issuers (`<= 2%`) and flagging heavy diluters (`> 20%`).
- **Quarterly Burn Trend (`Burn Trend`)**: Compares recent 2 quarters vs. prior 2 quarters of cash flow (`Cash Flow +`, `Improving`, `Steady Burn`, `Accelerating Burn`).
- **Insider Conviction (`Insider Signal`)**: Surfaces 6-month open-market `Strong Buying` / `Net Buying` / `Net Selling` signals and insider ownership % (`Insider Held (%)`).

### 4. Stage-Aware Buy Score & Mining Cash-Flow Multiples
- **EV/EBITDA, FCF Yield & P/FCF**: Added mining-appropriate valuation multiples in `_get_optional_metrics`, Opportunity Dossiers, analysis tables, and `tools.py`.
- **Lassonde-Calibrated `_calculate_buy_score`**:
  - *Junior Explorers & Developers*: Evaluated on Net Cash Backing %, Cash Runway (months), low leverage, insider buying, and metal-lagging setups without unfair penalties for absent P/E or negative operating margins.
  - *Producers & Royalty/Streaming*: Incorporates `EV/EBITDA`, `FCF Yield (%)`, and business-model-adjusted margin tiers.

### 5. Holdings Mode, Capital Deploy Planner & Screening Views
- **Holdings & Target Weights (`portfolio_manager.py`)**: Backward-compatible optional `shares`, `avg_cost`, and `target_weight` tracking with an inline `st.data_editor` in Build Portfolio.
- **Capital Allocation & Deploy Planner (`calculate_capital_allocation_plan`)**: Computes EUR position values, unrealized P&L, weight drift, and suggested EUR / share allocations across underweight, low-dilution opportunities.
- **Curated Mining Baskets & Strategy Pills**: Added `Precious metal producers` and `Silver & junior explorers` baskets, **`Metal laggards (Catch-up)`**, **`Insider net buying`**, and **`Low-dilution juniors`** pills, a Lassonde/Commodity exposure breakdown, and the **Compare vs. metal** relative strength chart (`build_metal_comparison_chart`).

---

# Release Notes — Version 1.8.0

**Release Date:** November 12, 2026  
**Build:** v1.8.0  
**Test Suite:** 159 passing tests (`0.56s`)  
**Code Quality:** 0 Ruff violations (Ruff 0.17+)  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (optimized for 1.66+), FastAPI 0.108+  

---

## Executive Summary

Version 1.8.0 introduces an advanced evaluation suite for raw materials, precious metals, miners, and exploration companies, alongside interactive Simply Wall St style Snowflake radar charts. It integrates Lassonde Curve lifecycle classification (Junior Explorers, Developers, Producers, and Royalty & Streaming), automatic primary commodity exposure detection (Gold, Silver, PGMs, Copper, Uranium, Lithium, etc.), and a cash runway and dilution risk engine tailored specifically for early-stage and pre-revenue resource companies.

---

## Key Highlights & Improvements

### 1. Simply Wall St Style Snowflake Radar Chart
- **Interactive Polar Visualization**: Added `build_snowflake_radar` to render 5-pillar polar charts (Value, Future Growth, Past Performance, Financial Health, Dividend Sustainability; 0–30 scale) with custom hover tooltips, theme-aware palette, and transparent background embedding.
- **Embedded Dossier & Chart Integration**: Visualized directly within Opportunity Dossier cards and the single-stock fundamentals overview in the Charts tab.
- **Progress Column**: Configured Streamlit `st.column_config.ProgressColumn` for Snowflake score in the main results table.

### 2. Lassonde Curve Mining Lifecycle Classification
- **Automated Lifecycle Staging**: Implemented `determine_mining_lifecycle` to classify resource companies along the classic Lassonde Curve:
  - *Junior Explorer*: Discovery and drilling stage, pre-revenue, negative operating cash flows.
  - *Developer*: Defined mineral resources, feasibility studies (PEA/PFS/DFS), permitting, and mine construction.
  - *Producer*: Commercial extraction with significant revenue and positive operational cash flows.
  - *Royalty & Streaming*: Capital providers receiving NSR or metal streams (60–80% cash margins).
- **Recalibrated Snowflake Scoring**: Early-stage explorers are no longer unfairly penalized for lacking P/E multiples or dividends. Health evaluates Cash Runway and Net Cash backing; Value assesses Net Cash % of market cap and analyst target upside.

### 3. Primary Commodity & Mineral Exposure Engine
- **Resource Tagging**: Implemented `determine_primary_commodity` parsing industry, sector, name, and operational summaries to identify primary commodity exposure:
  - *Precious Metals*: Gold ($\text{Au}$), Silver ($\text{Ag}$), PGMs (Platinum, Palladium).
  - *Critical & Energy Transition*: Copper ($\text{Cu}$), Uranium ($\text{U}_3\text{O}_8$), Lithium ($\text{Li}$), Nickel ($\text{Ni}$), Cobalt ($\text{Co}$), Rare Earths ($\text{REE}$), Graphite.
  - *Base & Industrial Metals*: Aluminum, Iron Ore, Zinc & Lead.
  - *Bulks & Energy*: Coal, Potash, and Fertilizers.

### 4. Cash Runway & Dilution Risk Engine
- **Exploration Burn & Runway**: Implemented `calculate_cash_runway` calculating annual cash burn rate, cash runway (months), and Net Cash ($\text{Cash} - \text{Debt}$).
- **Net Cash Backing %**: Calculates Net Cash as a percentage of Market Cap ($\frac{\text{Net Cash}}{\text{Market Cap}} \times 100\%$) to identify deep-value juniors trading near cash value.
- **Automated Dilution Risk Flagging**: Classifies companies into *Low (Cash Flow +)*, *Low (> 36 mos)*, *Moderate (12–36 mos)*, and *High (< 12 mos)*. Injects automated `⚠️ High Dilution Risk` warnings into the composite Buy Score engine for companies facing imminent capital raises.

### 5. Multi-Dimension Filtering & Visual Polish
- **Advanced Resource Filters**: Added multi-select filters across Mining Lifecycle, Commodity / Mineral, Dilution Risk, and Business Model.
- **Resource Badges**: Added Material Symbol status badges (`:material/terrain: Junior Explorer`, `:material/diamond: Gold`, `:material/warning: Dilution: High`, `:material/savings: Net Cash`) and a dedicated exploration KPI grid to Opportunity Dossiers and the Charts tab.

---

# Release Notes — Version 1.7.0

**Release Date:** November 4, 2026  
**Build:** v1.7.0  
**Test Suite:** 132 passing tests (`0.52s`)  
**Code Quality:** 0 Ruff violations (Ruff 0.17+)  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+ (optimized for 1.66+), FastAPI 0.108+  

---

## Executive Summary

Version 1.7.0 introduces modern UI design and performance architectures to the Financial Analysis platform. It introduces a custom dense dual-mode theme with Google Fonts, replaces emojis with native Material Symbols, transitions chart and dossier views to bordered container cards, accelerates interactivity with `@st.fragment` partial reruns, adds bounded in-memory caching with price history caching, and integrates a 5-pillar Simply Wall St style Snowflake scoring engine.

---

## Key Highlights & Improvements

### 1. Modern Dense Dual-Mode Theming (`.streamlit/config.toml`)
- **Typography**: Streamlit-native integration of Google Fonts (`Inter` for UI headers/body and `JetBrains Mono` for ticker symbols and codes).
- **Dense Dashboard Palette**: Configured compact padding (`paddingTop = 0.5rem`) for high information-density KPI layouts, slate backgrounds, and custom financial indicators while preserving the light/dark user appearance toggle.
- **Micro-Styling**: Subtle 6px rounded borders on widgets and containers with widget and sidebar borders enabled.

### 2. High-Performance Partial Reruns (`@st.fragment`)
- **Instant Chart Interaction**: Wrapped `render_charts_tab` in `@st.fragment` so switching stock symbols or period intervals updates only the chart view without triggering full-app reruns.
- **Fast Analysis Filtering**: Isolated `render_analysis_results` in `@st.fragment` so opportunity strategy pills (*All opportunities*, *Top confluence*, *High upside*, *Value bargains*, *Value trap warnings*) and multiselect controls update tables in memory with zero network delay.
- **Live Search Isolation**: Isolated company search queries in `@st.fragment` within the portfolio builder.

### 3. Price History Caching & Bounded Caches
- **Sub-Millisecond Chart Browsing**: Added `@st.cache_data(ttl=300, max_entries=100)` for `get_price_history_cached`, caching OHLCV data and technical indicators.
- **Bounded Cache Storage**: Configured `max_entries` limits across data loading functions to prevent memory leaks during long-running sessions.

### 4. UI Modernization & Accessibility
- **Material Symbols**: Fully transitioned from raw emojis to native Material Symbols (`:material/trending_up:`, `:material/crown:`, `:material/shield:`, `:material/rocket_launch:`, `:material/diamond:`, `:material/warning:`).
- **Opportunity Dossier Cards**: Replaced horizontal dividers with individual bordered container cards (`st.container(border=True)`) and dynamic Target Upside delta indicators.
- **Responsive 8-KPI Overview**: Upgraded the stock chart view with a balanced 8-metric KPI card.
- **Plotly Integration**: Applied transparent background rendering and synchronized font styling for charts.

### 5. 5-Pillar Snowflake Scoring
- Added `calculate_snowflake_scores` in `financial_analyzer.py` evaluating Value, Future Growth, Past Performance, Financial Health, and Dividend Sustainability (0–30 total score).

---

# Release Notes — Version 1.6.0

**Release Date:** October 27, 2026  
**Build:** v1.6.0  
**Test Suite:** 132 passing tests (`0.51s`)  
**Code Quality:** 0 Ruff violations (Ruff 0.17+)  
**Compatibility:** Python 3.11–3.13, Streamlit 1.31+, FastAPI 0.108+  

---

## Executive Summary

Version 1.6.0 is a maintenance and stability release focused on code quality, clean logging, upstream warning mitigation, and dependency reliability. It eliminates all 40 `ruff` lint violations across the codebase, suppresses noisy internal `Pandas4Warning` deprecations originating from `yfinance` operations on pandas 3.1+, and improves Streamlit startup and auth logging.

---

## Key Highlights & Improvements

### 1. Zero-Warning Clean Console Experience
- **Upstream Deprecation Suppression**: Intercepted and filtered `Pandas4Warning` and `DeprecationWarning` triggered by `yfinance` internal `.sort_index(inplace=True)`, `.set_index(..., inplace=True)`, and `.drop(..., inplace=True)` methods on pandas 3.1+.
- **Clean Streamlit CLI Startup**: Added `watchdog` to production dependencies in `pyproject.toml`, resolving macOS filesystem watcher warnings on `streamlit run`.
- **Deduplicated Auth Notice**: Guarded the fallback development authentication warning so it alerts only once per process rather than repeating on every UI rerun.

### 2. Full Linter Compliance & Code Quality
- **Ruff Compliance**: Resolved all 40 lint violations across `agent.py`, `financial_analyzer.py`, `main.py`, and `streamlit_app.py`.
- **Structured Module Logging (`LOG015`)**: Transitioned from global root logger calls (`logging.info`, `logging.warning`, etc.) to dedicated module loggers (`logging.getLogger(__name__)`).
- **Robust Exception Handling (`BLE001`, `S110`, `G201`, `TRY401`)**: Replaced blind `except Exception:` blocks with structured exception logging (`logger.exception` and `exc_info=True`), and narrowed file-parsing exceptions in `streamlit_app.py`.
- **Simplified Branch Logic (`SIM102`)**: Combined nested conditional checks in Streamlit action handlers into clean single-line `if ... and ...:` conditions.

### 3. Dependency Alignment
- Added `watchdog>=6.0.0` and `openai>=3.39.0` directly to `pyproject.toml` dependencies.
- Updated `uv.lock` to reflect version 1.6.0.

---

# Release Notes — Version 1.5.0

**Release Date:** October 20, 2026  
**Build:** v1.5.0  
**Test Suite:** 132 passing tests (`0.52s`)  
**Compatibility:** Python 3.11+, Streamlit 1.31+ (optimized for 1.60+), FastAPI 0.108+  

---

## Executive Summary

Version 1.5.0 enhances the presentation layer of the Financial Analysis application with intelligent, automatic number formatting across Streamlit pandas DataFrames and metric card components. All floating-point and currency metrics default to 2 decimal places, while Target Upside displays as a clean whole integer percentage without decimal separators.

---

## Key Highlights & Improvements

### 1. Automatic Default Number Formatting for Streamlit DataFrames
- **2-Decimal Standard (`%.2f`)**: Floating-point values (e.g. `Price`, `SMA200`, `SMA50`, `RSI`, `P/E (KGV)`, `52W High (%)`, `52W Low (%)`, `Beta`, `Dividend Yield (%)`, `Target Price`) are automatically formatted to two decimal digits (e.g., `1.20` instead of `1.200000`).
- **Target Upside as Full Percentage (`%.0f%%`)**: Target Upside is automatically formatted as a whole integer percentage without decimal separator (e.g., `16%` or `-3%` instead of `15.60%` or `15.600000`).
- **Integer Clarity (`%.0f`)**: Integer values (such as `Buy Score`) maintain clean whole-number formatting.
- **Native Column Configuration**: Introduced `get_column_config(df)` leveraging Streamlit's native `st.column_config.NumberColumn` for both Buying Opportunities and Full Portfolio Analysis tables.

### 2. UI-Only Scope & Data Integrity
- **Calculation Precision Preserved**: Underlying raw float data remains unmodified in backend processing, sorting algorithms, and Excel/CSV exports.
- **Unified Styler Integration**: `style_dataframe` sets baseline Styler formatting (`precision=2`, `na_rep="-"`) and dedicated Target Upside formatting alongside cell background and text color rules.

### 3. Metric Cards Harmonization
- Aligned `Current Price`, `Target Upside`, and 52W range metrics in Opportunity Dossiers and Charts with 2-decimal and whole-percentage display conventions.

### 4. Expanded Test Suite
- Added dedicated test suite `tests/test_ui_formatting.py` covering formatting helpers, column configurations, Styler outputs, and missing/null values.
- Total test suite expanded to **132 passing tests** (100% passing in 0.52s).

---

## Upgrade & Migration Notes

- **Zero Breaking Changes**: All public interfaces in `financial_analyzer`, `portfolio_manager`, `api.py`, and `streamlit_app.py` maintain full backward compatibility.
- **Automatic Behavior**: No configuration changes required; formatting is enabled automatically on table and metric rendering.
