# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.14.0] - 2027-01-02

### Added
- **Screaming Buys Multi-Factor Confluence Engine (`financial_analyzer.py`, `streamlit_app.py`)**:
  - Added `classify_screaming_buy()` and `annotate_screaming_buys()` evaluating 4 stage-aware core gates (`Buy Score ≥ 75`, `Opportunity Rating == "Top Opportunity"`, Snowflake `≥ 20/30` standard or `≥ 16/24` early-stage, and `Very Cheap` or cash/upside-backed `Cheap` valuation) with safety disqualifiers (`High` dilution risk, `T3: Peak & Decline`, `Value Trap Risk`).
  - Added bonus catalyst scoring (`In Buy Zone`, `Metal Catch-up`, `Insider buying`, `Late Dev / Re-Rating`, `T1 Growth`, `Tier 1 Jurisdiction`), **`High Conviction` (3/4)** near-miss tracking with exact missing criteria, and `SCREAMING BUY (4/4 confluence)` triggers inside `evaluate_alerts()`.
  - Added a **Screaming buys** spotlight card row at the top of Analysis results, **`Screaming buys`** / **`High conviction (3/4)`** strategy pills, Opportunity Dossier badges, and color-coded `Conviction`, `Conviction Score`, `Core Criteria Hit`, and `Conviction Reasons` table columns.

---

## [1.13.0] - 2027-01-02

### Added
- **Lassonde Curve 2.0 (`financial_analyzer.py`, `streamlit_app.py`)**:
  - Added `detect_lassonde_market_regime()` (attached to `get_precious_metals_macro()`) scoring `GC=F`, `SI=F`, `HG=F`, `GDX`, and Gold/Oil / 3M Gold momentum to detect **Bull Market**, **Transitional**, or **Classic (Bear/Neutral)** regimes.
  - Added `classify_lassonde_curve_2()`, `annotate_lassonde_curve_2()`, and Catmull-Rom curve sampling (`sample_lassonde_curve_points()`) covering **Pre-Discovery**, **Discovery**, restored **Valley of Death**, **Late Dev / Re-Rating**, and three post-production trajectories (**T1: Sustained Growth**, **T2: Plateau**, **T3: Peak & Decline**).
  - Added `build_lassonde_curve_2_chart()` comparing Classic vs. Bull curves with a shaded Valley of Death band, plotted portfolio tickers, `Auto` / `Bull Market` / `Classic` `st.segmented_control`, regime KPIs, stage/trajectory counts, Opportunity Dossier badges, and table columns (`Lassonde 2.0 Stage`, `Lassonde Trajectory`, `Lassonde Action`).
- **Cross-Asset Macro Ratios (`financial_analyzer.py`, `streamlit_app.py`)**:
  - Extended `PRECIOUS_METALS_BENCHMARKS` and `get_precious_metals_macro()` with WTI Crude Oil (`CL=F`), US 10Y Treasury Yield (`^TNX`), TIPS Bond ETF (`TIP`), and S&P 500 (`^GSPC`).
  - Added Gold/Oil ratio (with AISC margin tailwind signal at `>= 30.0`), Gold/S&P 500 ratio, US 10Y Yield 1M change (falling yield signal at `<= -5.0%`), and TIPS 1M change as Row 3 of the Macro Pulse banner.
- **Auto-Load Latest Snapshot & Retry Failed Tickers**:
  - Added `snapshot_to_dataframe()` in `snapshot_manager.py` and updated `render_analysis_tab()` to automatically load the most recent saved snapshot on startup (with buy-target annotations and deltas vs. the prior scan).
  - Added a **`Retry failed tickers only`** button inside the `tickers with errors` expander to re-fetch only failed rows, merge them back into the active results, and save an updated snapshot.
- **Value-Weighted Portfolio Exposure & Risk Metrics (`calculate_portfolio_risk_metrics`)**:
  - Upgraded the Resource Portfolio Exposure expander to weight Lassonde stage and commodity exposure by EUR holding value when positions are tracked (falling back to equal ticker count otherwise) and display blended 90d metal beta, weighted ATR %, and tracked EUR value.
- **Persistent Per-Portfolio Smart Alert Thresholds**:
  - Extended `portfolio_manager.py` with `get_alert_rules()` and `save_alert_rules()` (preserving `alert_rules` in `save_portfolio()`) and wired the Smart Buying Alerts expander to load and persist thresholds per portfolio.
- **Single-Source-of-Truth Versioning & CI Workflow**:
  - Added `version.py` reading `project.version` from `pyproject.toml` via stdlib `tomllib`, wired into `api.py` (`FastAPI(version=APP_VERSION)` and `/health`) and the `streamlit_app.py` caption (`· v{APP_VERSION}`).
  - Added `.github/workflows/ci.yml` running `ruff check .` and `pytest -q` across Python `3.11`, `3.12`, and `3.13`.

---

## [1.12.0] - 2026-12-29

### Added
- **Personal Buy Targets, Buy Zone Flags & Thesis Notes**:
  - Extended `update_ticker_holdings` and `bulk_update_holdings` in `portfolio_manager.py` with optional `buy_target` and `notes` fields.
  - Added `annotate_buy_targets` in `financial_analyzer.py`, `BUY ZONE` column/badge styling, an **`In Buy Zone`** pill in Buying Opportunities, and automatic Buy Zone triggers inside `evaluate_alerts`.
  - Expanded the **Holdings, buy targets & thesis notes** `st.data_editor` in Build Portfolio.
- **Catalysts, Earnings Calendar & Tagged News (`get_ticker_catalysts`)**:
  - Fetches recent headlines (supporting both flat and nested `yfinance` news schemas) with mining keyword tagging (`Dilution / Financing`, `M&A / Deal`, `Earnings / Guidance`, `Dividend`, `Permitting / Risk`) and upcoming earnings/ex-dividend dates, falling back to `Primary Symbol` for regional listings.
  - Added a **Catalysts & recent news** expander in the Charts tab and `GET /catalysts/{yahoo_symbol}` in `api.py`.
- **90-Day Return Correlation Heatmap (`calculate_correlation_matrix`, `build_correlation_heatmap`)**:
  - Renders a Plotly correlation matrix alongside the multi-peer comparison chart in the Charts tab to assess real diversification across stocks and metal benchmarks.
- **Cross-Portfolio Scanner & API/Docker Polish**:
  - Added `GET /scan-all` in `api.py` to scan unique tickers across all saved portfolios and return ranked opportunities.
  - Synced FastAPI version to `1.12.0` and updated `docker-compose.yml` API healthcheck to hit `/health`.

---

## [1.11.0] - 2026-12-22

### Added
- **Historical Snapshot & Delta Tracking (`snapshot_manager.py`)**:
  - Added atomic JSON snapshot persistence under `portfolios/.snapshots/` (retains up to 30 scans per portfolio).
  - Added `compute_snapshot_deltas` computing `Δ Score`, `Δ Price (%)`, `Δ RSI`, and `Score Change` labels (`New Top Opp`, `New Dilution Risk`, `Up +N`, `Down -N`).
  - Added a "Changes since previous scan" summary banner in Analysis and a Historical Buy Score trend chart in the Charts tab.
- **Mining Jurisdiction Risk Engine (`determine_jurisdiction_risk`)**:
  - Classifies primary operating region and risk tier (`Tier 1 (Low Risk)`, `Tier 2 (Moderate)`, `Tier 3 (Elevated)`, `Diversified`) from company summaries and country metadata without extra network calls.
  - Added Jurisdiction Tier badges, table column styling, multi-select filtering, and elevated-risk notes in `_calculate_buy_score`.
- **Cross-Listed Duplicate Detection & Smart Alert Rules**:
  - Added `find_duplicate_holdings` flagging duplicate tickers sharing the same resolved `Primary Symbol` (e.g., `RG3.MU` & `RGLD`).
  - Added `evaluate_alerts` and an interactive **Smart buying alerts** threshold panel in Analysis.
  - Expanded `PRIMARY_SYMBOL_MAP` (`PA2.F -> PAAS`, `EOAA.F -> EOAN.DE`, `DHL.F -> DHL.DE`, `DTE.F -> DTE.DE`, `LYIC.F -> LYC.AX`, `4BY1.F -> 1211.HK`, `ZJS1.MU -> JKS`) and `ROYALTY_STREAMING_REGISTRY` / `ROYALTY_COMPANY_NAMES`.
- **API & AI Analyst Enhancements**:
  - Added `GET /health`, `GET /snapshots/{portfolio}`, and `GET /alerts/{portfolio}` endpoints in `api.py` and synced API version to `1.11.0`.
  - Extended `LocalPortfolioCopilot` in `agent.py` with `"What changed since last scan?"` and `"Compare Tier 1 vs Tier 3 jurisdictions"` intents and starter pills.

---

## [1.10.0] - 2026-12-14

### Added
- **Cross-Listing Fundamental Enrichment & FX Target Conversion (`_enrich_stock_info`, `_get_cached_primary_ticker`)**:
  - Activated primary-listing enrichment in `get_financial_metrics` with a thread-safe 5-minute TTL cache so `.F`, `.DU`, `.MU`, and `.SG` listings inherit missing fundamentals, cash runway, dilution history, and insider buying signals from their North American primary listings (`PRIMARY_SYMBOL_MAP`).
  - Added FX conversion in `_get_analyst_metrics` when primary-listing analyst target prices (`_primaryCurrency`) differ from the stock's trading currency.
  - Expanded `ROYALTY_STREAMING_REGISTRY` with cross-listed symbols (`RG3.MU`, `3Y0.F`, `X9C.F`, `53G.F`, `EMPR.V`, `EMPR`).
- **Entry Timing Metrics (`_calculate_entry_timing_metrics`)**:
  - Added `ATR (%)` (14-day volatility), `vs SMA50 (%)`, and `vs SMA200 (%)` computed directly from daily OHLCV history with pullback zone color highlighting.
- **Opportunity Map & Multi-Peer Comparison Charts**:
  - Added `build_opportunity_scatter` (`Buy Score` vs. `vs Metal 3M (%)` colored by Lassonde stage) in the Analysis tab.
  - Added `build_peer_comparison_chart` in the Charts tab for comparing up to 5 tickers (`Base = 100`) with an optional commodity benchmark overlay.
- **AI Portfolio Analyst Tab & Free-First Agent Architecture**:
  - Added `LocalPortfolioCopilot` (zero-cost, offline default) and upgraded `OpenAIClient` + `FinancialAgent.run` in `agent.py` to support multi-turn tool calls via **Google Gemini** (`GEMINI_API_KEY`) or local OpenAI-compatible endpoints (`LLM_BASE_URL`).
  - Added `screen_buying_opportunities` and `format_opportunities_summary` in `tools.py`.
  - Added a 4th Streamlit tab (`:material/smart_toy: AI analyst`) using `st.chat_message`, `st.chat_input`, `st.status(..., type="compact")`, and quick suggestion pills.
- **CLI Opportunity Screening, Alerts & API Endpoint**:
  - Added `--portfolio`, `--min-score`, `--top`, `--exclude-high-dilution`, and `--notify` (`ALERT_WEBHOOK_URL` / `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`) to `main.py`.
  - Added `GET /opportunities` endpoint to `api.py`.

---

## [1.9.0] - 2026-12-06

### Added
- **Precious Metals Macro Pulse (`get_precious_metals_macro`)**:
  - Fetches live benchmarks in parallel (`GC=F` Gold, `SI=F` Silver, `PL=F` Platinum, `PA=F` Palladium, `HG=F` Copper, `GDX`, `GDXJ`, `SIL`, `DX-Y.NYB` DXY) with thread-safe 5-minute TTL caching (`_get_benchmark_history`).
  - Calculates USD and EUR spot prices, 1M/3M performance, SMA50/SMA200 trend status, 30-day sparklines, Gold/Silver ratio, Gold/Platinum ratio, and miners-vs-metal 1M spreads (`GDX vs Gold`, `SIL vs Silver`, `GDXJ vs GDX`).
  - Integrated `render_macro_pulse` as a toggleable `@st.fragment` banner at the top of the Analysis tab with actionable macro callouts.
  - Exposed via `GET /macro` in `api.py` and `get_macro_pulse_summary` in `tools.py` / `agent.py`.
- **Metal-Relative Divergence & Beta Engine (`calculate_metal_relative_metrics`)**:
  - Computes 90-day rolling Beta (`Metal Beta (90d)`), Pearson Correlation (`Metal Corr (90d)`), 3-month return spread (`vs Metal 3M (%)`), and divergence status (`Lagging Metal (Setup)`, `Lagging (Dilution Risk)`, `Leading Metal`, `In-Line`) against `GC=F`, `SI=F`, `PL=F`, or `HG=F`.
- **Share Dilution History, Burn Trend & Insider Conviction (`calculate_dilution_and_insider_signals`)**:
  - Extracts YoY share count dilution % (`Share Dilution 1Y (%)`) from `quarterly_balance_sheet` / `balance_sheet`.
  - Evaluates quarterly cash burn momentum (`Burn Trend`: `Cash Flow +`, `Improving`, `Steady Burn`, `Accelerating Burn`) from `quarterly_cashflow`.
  - Summarizes 6-month open-market insider conviction (`Insider Signal`, `Insider Net Shares (6M)`, `Insider Held (%)`).
- **Mining Cash-Flow & Valuation Multiples**:
  - Added `EV/EBITDA`, `FCF Yield (%)`, and `P/FCF` to `_get_optional_metrics`, analysis tables, Opportunity Dossiers, and `tools.py` (`get_analysis_for_ticker`).
- **Holdings Mode & Capital Allocation Planner (`calculate_capital_allocation_plan`)**:
  - Added optional `shares`, `avg_cost`, and `target_weight` persistence in `portfolio_manager.py` (`update_ticker_holdings`, `bulk_update_holdings`) and an editable `st.data_editor` in the Build Portfolio tab.
  - Added a **Capital allocation & deploy planner (EUR)** expander in Analysis computing EUR position values, unrealized P&L, weight drift, and suggested EUR / share allocations across low-dilution opportunities.
- **Precious-Metals Strategy Filters, Baskets, Exposure Mix & Comparison Chart**:
  - Added `Precious metal producers` and `Silver & junior explorers` curated baskets in Build Portfolio.
  - Added `Metal laggards (Catch-up)`, `Insider net buying`, and `Low-dilution juniors` strategy pills in Buying Opportunities.
  - Added a Resource Portfolio Exposure expander (`st.bar_chart`) visualizing Lassonde Curve stage and commodity mix.
  - Added a **Compare vs. metal** toggle and `build_metal_comparison_chart` in the Charts tab displaying indexed (`Base = 100`) performance and relative strength (`Stock / Metal`).

### Changed
- **Stage-Aware Composite Buy Score (`_calculate_buy_score`)**:
  - Recalibrated scoring along the Lassonde Curve so `Junior Explorer` and `Developer` companies are scored on `Net Cash Backing (%)`, `Cash Runway (Mos)`, low leverage, `Insider Signal`, and `Lagging Metal (Setup)` instead of being penalized for missing P/E or negative operating margins, while penalizing heavy YoY share dilution (`> 20%`), accelerating burn, and `< 12 mos` cash runway.
  - Enhanced `Producer` and `Royalty & Streaming` scoring with `EV/EBITDA`, `FCF Yield (%)`, and business-model-adjusted margin thresholds.

---

## [1.8.0] - 2026-11-12

### Added
- **Simply Wall St Style Snowflake Radar Chart**:
  - Implemented `build_snowflake_radar` rendering interactive 5-pillar polar charts (Value, Future Growth, Past Performance, Financial Health, Dividend Sustainability; 0–30 scale).
  - Integrated radar charts into Opportunity Dossiers and single-stock fundamentals view in the Charts tab.
  - Added Streamlit progress bar column configuration for Snowflake score in the main analysis table.
- **Lassonde Curve Mining Lifecycle Classifier**:
  - Added `determine_mining_lifecycle` auto-classifying companies into `Junior Explorer`, `Developer`, `Producer`, `Royalty & Streaming`, and `Non-Mining`.
  - Recalibrated Snowflake scores for pre-revenue and early-stage resource companies: assesses Cash Runway and Net Cash surplus instead of penalizing absent earnings or dividends.
- **Primary Commodity & Mineral Exposure Engine**:
  - Added `determine_primary_commodity` classifying exposure to Precious Metals (Gold, Silver, PGMs), Critical & Energy Transition Metals (Copper, Uranium, Lithium, Nickel, Cobalt, Rare Earths, Graphite), and Base/Industrial Metals.
- **Cash Runway & Dilution Risk Engine**:
  - Added `calculate_cash_runway` tracking cash reserves, annual cash burn, months of runway, dilution risk levels (`Low (Cash Flow +)`, `Low (> 36 mos)`, `Moderate (12–36 mos)`, `High (< 12 mos)`), and Net Cash Backing % of market cap.
  - Integrated automated `⚠️ High Dilution Risk` warnings into the composite Buy Score engine for explorers with < 12 months runway.
- **Interactive Multi-Dimension Filtering & Badges**:
  - Added multi-select filters for Mining Lifecycle, Commodity, and Dilution Risk in the analysis tab.
  - Added Material Symbol badges (`:material/terrain:`, `:material/diamond:`, `:material/warning:`, `:material/savings:`) to opportunity dossiers and charts view.

---

## [1.7.0] - 2026-11-04

### Added
- **Modern Dense Dual-Mode Theming**:
  - Configured project-wide Streamlit theme in `.streamlit/config.toml` featuring Google Fonts (`Inter` and `JetBrains Mono`), slate background palette, semantic financial indicator colors, 6px subtle radii, and compact dashboard layout padding (`paddingTop = 0.5rem`).
  - Preserved the user-facing light/dark mode settings toggle.
- **Partial Reruns with `@st.fragment`**:
  - Isolated the Charts tab (`render_charts_tab`) into an `@st.fragment`: timeframe changes and stock switching update instantly without re-evaluating the rest of the application.
  - Isolated Analysis filtering (`render_analysis_results`) into an `@st.fragment`: strategy pill filtering and business model / sector multiselects rerun in-memory without invoking network queries.
  - Isolated live ticker searching (`render_company_search`) into an `@st.fragment` within the portfolio builder.
- **Bounded Caching & Price History Caching**:
  - Added `@st.cache_data(ttl=300, max_entries=100)` for `get_price_history_cached`, eliminating redundant network latency when browsing stock histories.
  - Added `max_entries` bounds across cached data operations to safeguard against long-session memory leaks.
- **5-Pillar Snowflake Scoring Engine**:
  - Added `calculate_snowflake_scores` in `financial_analyzer.py` providing Simply Wall St style multi-pillar scoring (Value, Future Growth, Past Performance, Financial Health, Dividend Sustainability; 0–30 total score).

### Changed
- **UI Component & Visual Modernization**:
  - Replaced legacy emojis with native Material Symbols (`:material/trending_up:`, `:material/crown:`, `:material/shield:`, `:material/rocket_launch:`, `:material/diamond:`, `:material/warning:`).
  - Upgraded Opportunity Dossiers with individual bordered container cards (`st.container(border=True)`) and added dynamic Target Upside delta indicators.
  - Redesigned stock chart header with an 8-KPI responsive metrics overview and bottom-aligned selector controls.
  - Styled Plotly charts with transparent background embedding and coordinated grid lines.
  - Standardized all titles, section labels, and action buttons to clean sentence casing.

### Security
- Added `.streamlit/secrets.toml` to `.gitignore` to prevent credential exposure.

---

## [1.6.0] - 2026-10-27

### Added
- **Dependency Enhancements**:
  - Added `watchdog` to application dependencies in `pyproject.toml` for high-performance filesystem monitoring and eliminating Streamlit startup warnings on macOS.
  - Formally included `openai` dependency in `pyproject.toml` supporting `agent.py` financial assistant workflows.

### Changed
- **Modular Logging Architecture**:
  - Migrated from direct root `logging` calls (`logging.info`, `logging.warning`, `logging.error`) to dedicated module loggers (`logging.getLogger(__name__)`) across `agent.py`, `financial_analyzer.py`, `main.py`, and `streamlit_app.py`.
  - Deduplicated the development authentication fallback warning in `streamlit_app.py` so it alerts only once per process rather than repeating on every rerun.

### Fixed
- **Third-Party Deprecation Warnings Suppression**:
  - Filtered out `Pandas4Warning` and `DeprecationWarning` emitted by `yfinance` internal `inplace=True` operations on pandas >= 3.0/3.1, eliminating terminal warning noise during batch analysis and chart loading.
- **Code Quality & Linter Compliance**:
  - Resolved all 40 `ruff` rule violations across the codebase (`BLE001`, `LOG015`, `S110`, `SIM102`, `G201`, `TRY401`).
  - Replaced broad blind exception handling with explicit error logging (`logger.exception` and `exc_info=True`) and narrowed UI file import exception boundaries.
  - Simplified nested conditional branches in Streamlit UI action handlers.

---

## [1.5.0] - 2026-10-20

### Added
- **Automatic UI Data Representation & Number Formatting**:
  - Implemented automatic default number formatting in Streamlit pandas dataframes (`st.dataframe`):
    - Float and price metrics are automatically shortened to 2 digits after the decimal separator (`%.2f`, e.g., `1.20` instead of `1.200000`).
    - Target Upside is represented as a whole integer percentage without decimal separator (`%.0f%%`, e.g., `16%` instead of `15.60%` or `15.600000`).
    - Integer metrics (like Buy Score) retain clean integer display (`%.0f`).
  - Added centralized column configuration generator (`get_column_config`) integrating Streamlit's native `st.column_config.NumberColumn`.
  - Added dedicated UI unit test suite in `tests/test_ui_formatting.py` covering formatting helpers, column configurations, Styler output, and null handling (132 total passing tests).

### Changed
- **Consistent Metric Card Formatting**:
  - Aligned Opportunity Dossiers and Chart metrics in Streamlit (`Current Price`, `Target Upside`, `RSI`, `P/E`, `52W High`, `52W Low`) with 2-decimal and full-percentage formatting.
  - Preserved raw underlying data precision in calculations, sorting, and Excel/CSV exports while enforcing clean UI formatting.

---

## [1.4.0] - 2026-09-30

### Added
- **Multi-threaded Batch Analysis**:
  - Implemented parallel execution in `financial_analyzer.analyze_tickers` using `concurrent.futures.ThreadPoolExecutor` and `max_workers` from `config.ini`, delivering ~5-10x performance improvement for large portfolios.
  - Added thread-safe synchronization for the in-memory FX rates cache (`_eur_rate_cache`) with `threading.Lock`.
- **Backend Service Unification**:
  - Moved `search_company` to `financial_analyzer.py` as a shared core service used by Streamlit, FastAPI, and Agent tools.
  - Added `/search` REST endpoint in `api.py`.
- **Tooling & Agent Capabilities**:
  - Fixed broken `search_company` import in `tools.py`.
  - Implemented `get_portfolio_info` and `run_bulk_analysis` tool functions.
  - Registered all tool definitions in `agent.py` and improved error handling during tool execution.
- **Robust Storage**:
  - Added atomic file write operations in `portfolio_manager.py` using temporary swap files.
  - Implemented graceful error recovery for corrupted or empty JSON portfolio files.
  - Added path traversal protection for portfolio names.
- **Expanded Test Suite**:
  - Increased unit test coverage from 89 to 115 tests.
  - Added test suites for portfolio manager (`test_portfolio_manager.py`), batch analysis concurrency (`test_analyze_tickers.py`), agent and tools (`test_tools.py`, `test_agent.py`), and FastAPI routes (`test_api.py`).

### Changed
- **Streamlit Modernization**:
  - Modernized UI layout with Material Symbols icons (`:material/...:`).
  - Adopted bordered container grouping (`st.container(border=True)`) across search, import, portfolio list, and export views.
  - Replaced period dropdown in charts with Streamlit's native `st.segmented_control`.
  - Removed raw HTML line break hacks in favor of native Streamlit spacing.

---

## [1.3.0] - 2026-08-10

### Added
- **Business Model Categorization & Filtering**:
  - Added automatic detection and classification for company business models (e.g., distinguishing non-operating **Royalty & Streaming** companies like Franco-Nevada, Wheaton Precious Metals, Vox Royalties, Triple Flag from **Operating Miners** and general operating companies).
  - Added interactive filtering by Business Model in the Streamlit UI.
  - Added comprehensive test suite coverage (89 tests) for metric calculations, valuation rules, and business model categorization.
- **Agentic AI Integration (Proof of Concept)**:
  - Introduced `agent.py` and `tools.py` providing LLM agent capabilities and tool definitions for financial analysis.
  - Added custom Streamlit development skill (`.agents/skills/developing-with-streamlit`).
- **Modern `uv` Development Environment**:
  - Integrated `pyproject.toml` configuration using `hatchling` build backend and defined dev dependencies (`black`, `pytest`, `pytest-mock`, `ruff`).
  - Added reproducible lockfile `uv.lock`.

### Changed
- Refined valuation and sorting rules for financial indicators (positive lowest P/E / KGV ranked first, extended buying opportunities logic).
- Updated documentation and project structure representation in `README.md`.

---

## [1.2.0] - 2026-07-23

### Added
- Standardized `uv` virtual environment setup and project tooling configuration (`pyproject.toml`).
- Extended valuation classification logic (Cheap and Very Cheap buying opportunities).

### Changed
- Adjusted sorting algorithm to rank positive lowest KGV first.

---

## [1.1.0] - 2026-07-17

### Fixed
- **Segmentation Fault Fix (Python 3.14 + PyArrow Conflict)**:
  - Resolved mimalloc memory allocator conflict between Python 3.14 and PyArrow by setting `ARROW_DEFAULT_MEMORY_POOL=system` across entry points (`streamlit_app.py`, `financial_analyzer.py`, `conftest.py`) and `.venv/bin/activate`.
- **Sort Column Warning & Data Mutation Fix**:
  - Resolved `WARNING - Sort column 'KGV' not found` by implementing alias mapping (mapping "KGV", "PE", "P/E" to `"P/E (KGV)"`).
  - Fixed non-destructive sorting logic so sorting by text columns (e.g. Company, Sector) no longer converts strings to `NaN`.

### Added
- Added `Changelog.md` and contributing guidelines in `README.md`.
