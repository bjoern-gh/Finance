import os

os.environ["ARROW_DEFAULT_MEMORY_POOL"] = "system"

import configparser
import hashlib
import io
import json
import logging
import re
import warnings

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

# Suppress third-party deprecation warnings (e.g. yfinance internal inplace calls with pandas >= 3.0)
warnings.filterwarnings("ignore", category=DeprecationWarning, module="^yfinance")
warnings.filterwarnings("ignore", category=FutureWarning, module="^yfinance")
warnings.filterwarnings("ignore", message=".*inplace.*")
try:
    from pandas.errors import Pandas4Warning

    warnings.filterwarnings("ignore", category=Pandas4Warning)
except ImportError:
    pass

import portfolio_manager as pm
import snapshot_manager as sm
from agent import create_default_agent
from financial_analyzer import (
    COMMODITY_BENCHMARK_MAP,
    analyze_tickers,
    annotate_buy_targets,
    annotate_lassonde_curve_2,
    annotate_screaming_buys,
    calculate_capital_allocation_plan,
    calculate_correlation_matrix,
    calculate_portfolio_risk_metrics,
    detect_lassonde_market_regime,
    evaluate_alerts,
    find_duplicate_holdings,
    format_large_number,
    get_financial_metrics,
    get_precious_metals_macro,
    get_price_history,
    get_ticker_catalysts,
    parse_and_convert_tickers,
    sample_lassonde_curve_points,
)
from financial_analyzer import (
    search_company as search_company_backend,
)
from version import APP_VERSION

logger = logging.getLogger(__name__)

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    layout="wide", page_title="Financial Analysis", page_icon=":material/trending_up:"
)

# ── Auth ──────────────────────────────────────────────────────────────────────


_auth_warned = False


def _get_credentials() -> tuple[list[str], list[str]]:
    """
    Return (usernames, password_hashes) from env vars, config.ini [Auth], or sensible defaults.
    Priority: ENV vars > config.ini > built-in default (admin / 'admin').
    """
    global _auth_warned
    # 1) Environment variables (explicit override)
    usernames_raw = os.environ.get("AUTH_USERNAMES") or os.environ.get("AUTH_USERNAME")
    hashes_raw = os.environ.get("AUTH_PASSWORD_HASHES") or os.environ.get(
        "AUTH_PASSWORD_HASH"
    )
    if usernames_raw and hashes_raw:
        usernames = [u.strip().lower() for u in usernames_raw.split(",") if u.strip()]
        hashes = [h.strip() for h in hashes_raw.split(",") if h.strip()]
        return usernames, hashes

    # 2) config.ini [Auth] section
    try:
        cfg = configparser.ConfigParser()
        cfg.read("config.ini")
        if cfg.has_section("Auth"):
            usernames_raw = cfg.get("Auth", "usernames", fallback=None) or cfg.get(
                "Auth", "username", fallback=None
            )
            hashes_raw = cfg.get("Auth", "password_hashes", fallback=None) or cfg.get(
                "Auth", "password_hash", fallback=None
            )
            if usernames_raw and hashes_raw:
                usernames = [
                    u.strip().lower() for u in usernames_raw.split(",") if u.strip()
                ]
                hashes = [h.strip() for h in hashes_raw.split(",") if h.strip()]
                return usernames, hashes
    except (configparser.Error, OSError) as e:
        logger.debug(f"Failed to read auth config from config.ini: {e}")

    # 3) Fallback default account (local development only)
    # WARNING: These defaults are intentionally simple for local/dev use. Change them by setting
    # AUTH_USERNAME/AUTH_PASSWORD_HASH env vars or adding an [Auth] section to config.ini.
    default_user = "admin"
    default_pass = "admin"
    if not _auth_warned:
        logger.warning(
            "No auth configured; using default credentials 'admin' / 'admin'. Change immediately for production."
        )
        _auth_warned = True
    return [default_user], [_hash(default_pass)]


def _hash(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def check_password(username: str, password: str) -> bool:
    usernames, hashes = _get_credentials()
    entered_hash = _hash(password)
    for u, h in zip(usernames, hashes):
        if username.lower() == u and entered_hash == h:
            return True
    return False


def render_login():
    """Full-page login form. Returns True once authenticated."""
    if st.session_state.get("authenticated"):
        return True

    col = st.columns([1, 1.2, 1])[1]
    with col, st.container(border=True):
        st.title(":material/trending_up: Financial Analysis")
        st.subheader("Sign in")

        username = st.text_input("Username", key="login_username")
        password = st.text_input("Password", type="password", key="login_password")

        if st.button("Sign in", type="primary", width="stretch"):
            if check_password(username, password):
                st.session_state.authenticated = True
                st.session_state.auth_user = username
                st.rerun()
            else:
                st.error("Invalid username or password.")

    return False


# ── Caching & data loaders ───────────────────────────────────────────────────


@st.cache_data(ttl=60, max_entries=100)
def search_company(query: str) -> list[dict]:
    """Search Yahoo Finance for companies matching a name or ticker query."""
    return search_company_backend(query)


@st.cache_data(ttl=300, max_entries=20)
def run_analysis_cached(ticker_tuples: tuple) -> pd.DataFrame:
    """Cached wrapper around analyze_tickers. Cache invalidates every 5 minutes."""
    return analyze_tickers(list(ticker_tuples))


@st.cache_data(ttl=300, max_entries=100)
def get_price_history_cached(yahoo_symbol: str, period: str = "1y") -> pd.DataFrame:
    """Fetch and cache OHLCV history with indicators for charting."""
    return get_price_history(yahoo_symbol, period)


@st.cache_data(ttl=300, max_entries=100)
def get_single_ticker_metrics_cached(yahoo_symbol: str) -> dict:
    """Fetch and cache fundamental metrics and Snowflake scores for a single ticker."""
    return get_financial_metrics((yahoo_symbol, yahoo_symbol))


@st.cache_data(ttl=300, max_entries=5)
def get_precious_metals_macro_cached(period: str = "1y") -> dict:
    """Fetch and cache precious metals spot/ETF macro benchmarks and ratios."""
    return get_precious_metals_macro(period=period)


@st.cache_data(ttl=600, max_entries=100)
def get_ticker_catalysts_cached(
    yahoo_symbol: str, primary_symbol: str | None = None
) -> dict:
    """Fetch and cache recent tagged news headlines and earnings/dividend dates."""
    return get_ticker_catalysts(yahoo_symbol, primary_symbol=primary_symbol)


# ── Styling helpers ───────────────────────────────────────────────────────────

TREND_COLORS = {
    "STRONG BUY": "background-color: #1a7a1a; color: white",
    "BULLISH": "background-color: #4caf50; color: white",
    "OVERBOUGHT": "background-color: #ff9800; color: white",
    "OVERSOLD": "background-color: #2196f3; color: white",
    "HOLD": "background-color: #9e9e9e; color: white",
    "BEARISH": "background-color: #f44336; color: white",
    "STRONG SELL": "background-color: #b71c1c; color: white",
}

VALUATION_COLORS = {
    "Very Cheap (PEG)": "background-color: #1a7a1a; color: white",
    "Cheap": "background-color: #4caf50; color: white",
    "Fair (Good PEG)": "background-color: #8bc34a; color: white",
    "Fair": "background-color: #cddc39; color: black",
    "Fair (High PEG)": "background-color: #ffeb3b; color: black",
    "Cheap (High PEG)": "background-color: #ff9800; color: white",
    "Expensive": "background-color: #ff5722; color: white",
    "Very Expensive (PEG)": "background-color: #b71c1c; color: white",
}

OPPORTUNITY_COLORS = {
    "Top Opportunity": "background-color: #1b5e20; color: white; font-weight: bold;",
    "Good Opportunity": "background-color: #388e3c; color: white;",
    "Watchlist": "background-color: #f57c00; color: white;",
    "Value Trap Risk": "background-color: #b71c1c; color: white; font-weight: bold;",
    "Unfavorable": "background-color: #d32f2f; color: white;",
}

KNOWN_FLOAT_COLUMNS = {
    "Price",
    "Price (EUR)",
    "SMA200",
    "SMA50",
    "RSI",
    "P/E (KGV)",
    "EV/EBITDA",
    "P/FCF",
    "Metal Beta (90d)",
    "Metal Corr (90d)",
    "52W High (%)",
    "52W Low (%)",
    "D/E Ratio",
    "Revenue Growth (%)",
    "Profit Margin (%)",
    "Beta",
    "Dividend Yield (%)",
    "Target Price",
}


def format_2_decimals(val) -> str:
    """Format numeric value to 2 digits after the decimal separator (e.g. 1.20 not 1.200000)."""
    if pd.isna(val) or val is None or val in ("N/A", ""):
        return "N/A"
    try:
        return f"{float(val):.2f}"
    except (ValueError, TypeError):
        return str(val)


def format_target_upside(val) -> str:
    """Format Target Upside as full percentage without separator (e.g. 16% or -3%)."""
    if pd.isna(val) or val is None or val in ("N/A", ""):
        return "-"
    try:
        return f"{float(val):.0f}%"
    except (ValueError, TypeError):
        return str(val)


def get_column_config(df: pd.DataFrame) -> dict:
    """
    Generate automatic default column_config for Streamlit dataframe:
    - Target Upside: full percentage without separator (format='%.0f%%')
    - Floating point values: 2 digits after separator (format='%.2f')
    - Integer columns: integer format (format='%.0f')
    """
    config = {}
    for col in df.columns:
        col_lower = col.lower()
        if "target upside" in col_lower or col == "Upside":
            config[col] = st.column_config.NumberColumn(format="%.0f%%")
            continue

        if col == "Buy Score":
            config[col] = st.column_config.NumberColumn(format="%.0f")
            continue

        if col == "Snowflake Score":
            config[col] = st.column_config.ProgressColumn(
                "Snowflake",
                help="Simply Wall St style 5-pillar score (0-30)",
                format="%d/30",
                min_value=0,
                max_value=30,
            )
            continue

        if col == "Cash Runway (Mos)":
            config[col] = st.column_config.NumberColumn(
                "Cash Runway",
                help="Months of operational cash runway based on cash reserves and annual cash burn",
                format="%.0f mos",
            )
            continue

        if col in ["Net Cash Backing (%)", "Cash Backing (%)"]:
            config[col] = st.column_config.NumberColumn(
                col.replace(" (%)", ""),
                help="Cash reserves as a percentage of Market Cap",
                format="%.1f%%",
            )
            continue

        if col == "FCF Yield (%)":
            config[col] = st.column_config.NumberColumn(
                "FCF Yield",
                help="Free Cash Flow as a percentage of Market Cap",
                format="%.1f%%",
            )
            continue

        if col == "vs Metal 3M (%)":
            config[col] = st.column_config.NumberColumn(
                "vs Metal 3M",
                help="3-month stock return minus underlying commodity return",
                format="%.1f%%",
            )
            continue

        if col in ["Share Dilution 1Y (%)", "Insider Held (%)"]:
            config[col] = st.column_config.NumberColumn(
                col.replace(" (%)", ""),
                help="YoY change in share count or insider ownership %",
                format="%.1f%%",
            )
            continue

        if col in ["ATR (%)", "vs SMA50 (%)", "vs SMA200 (%)"]:
            config[col] = st.column_config.NumberColumn(
                col.replace(" (%)", ""),
                help="Volatility (14-day ATR %) or current price distance to moving average",
                format="%.1f%%",
            )
            continue

        if col == "Insider Net Shares (6M)":
            config[col] = st.column_config.NumberColumn(
                "Insider Net (6M)",
                help="Net shares purchased (sold) by insiders over the last 6 months",
                format="%.0f",
            )
            continue

        if col == "Δ Score":
            config[col] = st.column_config.NumberColumn(
                "Δ Score",
                help="Buy Score change vs. previous saved snapshot",
                format="%+.0f",
            )
            continue

        if col in ["Δ Price (%)", "Δ RSI"]:
            config[col] = st.column_config.NumberColumn(
                col,
                help="Change vs. previous saved snapshot",
                format="%+.1f%%" if "%" in col else "%+.1f",
            )
            continue

        if col in [
            "Mining Lifecycle",
            "Lassonde 2.0 Stage",
            "Lassonde Trajectory",
            "Lassonde Action",
            "Conviction",
            "Core Criteria Hit",
            "Conviction Reasons",
            "Commodity",
            "Commodity Category",
            "Dilution Risk",
            "Metal Benchmark",
            "Metal Divergence",
            "Burn Trend",
            "Insider Signal",
            "Jurisdiction",
            "Jurisdiction Tier",
            "Score Change",
            "Primary Symbol",
            "In Buy Zone",
            "Notes",
        ]:
            config[col] = st.column_config.TextColumn(
                col,
            )
            continue

        if col == "Buy Target":
            config[col] = st.column_config.NumberColumn(
                "Buy Target",
                help="Personal target buy price (in stock trading currency)",
                format="%.2f",
            )
            continue

        if col in KNOWN_FLOAT_COLUMNS:
            config[col] = st.column_config.NumberColumn(format="%.2f")
            continue

        # Automatic detection for any other numeric column
        s = df[col]
        non_null = s[s.notna() & (s != "N/A") & (s != "")]
        if non_null.empty:
            continue

        converted = pd.to_numeric(non_null, errors="coerce")
        if converted.notna().all():
            if (converted % 1 == 0).all():
                config[col] = st.column_config.NumberColumn(format="%.0f")
            else:
                config[col] = st.column_config.NumberColumn(format="%.2f")

    return config


def style_dataframe(df: pd.DataFrame):
    def color_trend(val):
        return TREND_COLORS.get(str(val), "")

    def color_valuation(val):
        return VALUATION_COLORS.get(str(val), "")

    def color_opportunity(val):
        return OPPORTUNITY_COLORS.get(str(val), "")

    def color_buy_score(val):
        try:
            v = float(val)
            if v >= 75:
                return "background-color: #1b5e20; color: white; font-weight: bold;"
            elif v >= 60:
                return "background-color: #388e3c; color: white; font-weight: bold;"
            elif v >= 40:
                return "background-color: #757575; color: white;"
            else:
                return "background-color: #c62828; color: white;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_target_upside(val):
        try:
            v = float(val)
            if v >= 25.0:
                return "color: #4caf50; font-weight: bold;"
            elif v > 0.0:
                return "color: #8bc34a;"
            elif v < 0.0:
                return "color: #f44336;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_rsi(val):
        try:
            v = float(val)
            if v > 70:
                return "background-color: #ff9800; color: white"
            elif v < 30:
                return "background-color: #2196f3; color: white"
        except (TypeError, ValueError):
            pass
        return ""

    def color_52w_high(val):
        try:
            v = float(val)
            if v >= -5:
                return "color: #f44336; font-weight: bold"
            elif v <= -30:
                return "color: #4caf50"
        except (TypeError, ValueError):
            pass
        return ""

    def color_52w_low(val):
        try:
            v = float(val)
            if v >= 100:
                return "color: #1a7a1a; font-weight: bold"
            elif v <= 10:
                return "color: #ff9800"
        except (TypeError, ValueError):
            pass
        return ""

    def color_business_model(val):
        v = str(val)
        if v == "Royalty & Streaming":
            return "background-color: #f3e5f5; color: #6a1b9a; font-weight: bold;"
        elif v == "Operating Miner":
            return "background-color: #fff3e0; color: #e65100; font-weight: bold;"
        return ""

    def color_metal_divergence(val):
        v = str(val)
        if v == "Lagging Metal (Setup)":
            return "background-color: #00695c; color: white; font-weight: bold;"
        elif v == "Lagging (Dilution Risk)":
            return "background-color: #e65100; color: white;"
        elif v == "Leading Metal":
            return "color: #4caf50; font-weight: bold;"
        return ""

    def color_fcf_yield(val):
        try:
            v = float(val)
            if v >= 5.0:
                return "color: #4caf50; font-weight: bold;"
            elif v < 0:
                return "color: #f44336;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_vs_metal(val):
        try:
            v = float(val)
            if v <= -5.0:
                return "color: #29b6f6; font-weight: bold;"
            elif v >= 5.0:
                return "color: #4caf50;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_share_dilution(val):
        try:
            v = float(val)
            if v > 20.0:
                return "background-color: #b71c1c; color: white; font-weight: bold;"
            elif v <= 2.0:
                return "color: #4caf50; font-weight: bold;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_insider_signal(val):
        v = str(val)
        if v == "Strong Buying":
            return "background-color: #1b5e20; color: white; font-weight: bold;"
        elif v == "Net Buying":
            return "color: #4caf50; font-weight: bold;"
        elif v == "Net Selling":
            return "color: #ff9800;"
        return ""

    def color_burn_trend(val):
        v = str(val)
        if v == "Accelerating Burn":
            return "color: #f44336; font-weight: bold;"
        elif v in ("Improving", "Cash Flow +"):
            return "color: #4caf50;"
        return ""

    def color_sma_dist(val):
        try:
            v = float(val)
            if -5.0 <= v <= 3.0:
                return "color: #29b6f6; font-weight: bold;"
            elif v >= 25.0:
                return "color: #ff9800;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_delta_score(val):
        try:
            v = float(val)
            if v >= 5:
                return "background-color: #1b5e20; color: white; font-weight: bold;"
            elif v > 0:
                return "color: #4caf50; font-weight: bold;"
            elif v <= -5:
                return "background-color: #b71c1c; color: white; font-weight: bold;"
            elif v < 0:
                return "color: #f44336;"
        except (TypeError, ValueError):
            pass
        return ""

    def color_jurisdiction(val):
        v = str(val)
        if v == "Tier 1 (Low Risk)":
            return "color: #4caf50; font-weight: bold;"
        elif v == "Tier 3 (Elevated)":
            return "background-color: #e65100; color: white; font-weight: bold;"
        elif v == "Diversified":
            return "color: #38bdf8;"
        return ""

    def color_buy_zone(val):
        if str(val) == "BUY ZONE":
            return "background-color: #1b5e20; color: white; font-weight: bold;"
        return ""

    def color_conviction(val):
        v = str(val)
        if v == "SCREAMING BUY":
            return "background-color: #065f46; color: white; font-weight: bold;"
        if v == "High Conviction":
            return "background-color: #0f766e; color: white; font-weight: bold;"
        return ""

    styler = df.style
    if "Conviction" in df.columns:
        styler = styler.map(color_conviction, subset=["Conviction"])
    if "Buy Score" in df.columns:
        styler = styler.map(color_buy_score, subset=["Buy Score"])
    if "Δ Score" in df.columns:
        styler = styler.map(color_delta_score, subset=["Δ Score"])
    if "Jurisdiction Tier" in df.columns:
        styler = styler.map(color_jurisdiction, subset=["Jurisdiction Tier"])
    if "In Buy Zone" in df.columns:
        styler = styler.map(color_buy_zone, subset=["In Buy Zone"])
    if "Opportunity Rating" in df.columns:
        styler = styler.map(color_opportunity, subset=["Opportunity Rating"])
    if "Target Upside (%)" in df.columns:
        styler = styler.map(color_target_upside, subset=["Target Upside (%)"])
    if "Trend" in df.columns:
        styler = styler.map(color_trend, subset=["Trend"])
    if "Valuation" in df.columns:
        styler = styler.map(color_valuation, subset=["Valuation"])
    if "RSI" in df.columns:
        styler = styler.map(color_rsi, subset=["RSI"])
    if "52W High (%)" in df.columns:
        styler = styler.map(color_52w_high, subset=["52W High (%)"])
    if "52W Low (%)" in df.columns:
        styler = styler.map(color_52w_low, subset=["52W Low (%)"])
    if "Business Model" in df.columns:
        styler = styler.map(color_business_model, subset=["Business Model"])
    if "Metal Divergence" in df.columns:
        styler = styler.map(color_metal_divergence, subset=["Metal Divergence"])
    if "FCF Yield (%)" in df.columns:
        styler = styler.map(color_fcf_yield, subset=["FCF Yield (%)"])
    if "vs Metal 3M (%)" in df.columns:
        styler = styler.map(color_vs_metal, subset=["vs Metal 3M (%)"])
    if "Share Dilution 1Y (%)" in df.columns:
        styler = styler.map(color_share_dilution, subset=["Share Dilution 1Y (%)"])
    if "Insider Signal" in df.columns:
        styler = styler.map(color_insider_signal, subset=["Insider Signal"])
    if "Burn Trend" in df.columns:
        styler = styler.map(color_burn_trend, subset=["Burn Trend"])
    if "vs SMA50 (%)" in df.columns:
        styler = styler.map(color_sma_dist, subset=["vs SMA50 (%)"])
    if "vs SMA200 (%)" in df.columns:
        styler = styler.map(color_sma_dist, subset=["vs SMA200 (%)"])

    # Automatic formatting as default:
    # Shorten values to 2 digits after separator (e.g. 1.20 not 1.200000)
    styler = styler.format(precision=2, na_rep="-")
    # For target upside: full percentage without separator is enough
    upside_cols = [
        c for c in df.columns if "target upside" in c.lower() or c == "Upside"
    ]
    if upside_cols:
        styler = styler.format(
            formatter=format_target_upside, subset=upside_cols, na_rep="-"
        )

    return styler


# ── Chart builder ─────────────────────────────────────────────────────────────


def build_price_chart(
    yahoo_symbol: str, company_name: str, period: str
) -> go.Figure | None:
    hist = get_price_history_cached(yahoo_symbol, period)
    if hist.empty:
        return None

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.7, 0.3],
        vertical_spacing=0.03,
        subplot_titles=(f"{company_name} ({yahoo_symbol})", "RSI (14)"),
    )

    # Candlestick
    fig.add_trace(
        go.Candlestick(
            x=hist.index,
            open=hist["Open"],
            high=hist["High"],
            low=hist["Low"],
            close=hist["Close"],
            name="Price",
            increasing_line_color="#4caf50",
            decreasing_line_color="#f44336",
        ),
        row=1,
        col=1,
    )

    # SMA200
    if "SMA200" in hist.columns:
        fig.add_trace(
            go.Scatter(
                x=hist.index,
                y=hist["SMA200"],
                name="SMA 200",
                line={"color": "#ff9800", "width": 1.5},
            ),
            row=1,
            col=1,
        )

    # SMA50
    if "SMA50" in hist.columns:
        fig.add_trace(
            go.Scatter(
                x=hist.index,
                y=hist["SMA50"],
                name="SMA 50",
                line={"color": "#2196f3", "width": 1.5},
            ),
            row=1,
            col=1,
        )

    # RSI (Wilder's Exponential Smoothing)
    delta = hist["Close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1.0 / 14, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss
    rsi_series = 100.0 - (100.0 / (1.0 + rs))
    rsi_series = rsi_series.where(avg_loss != 0, 100.0)
    rsi_series = rsi_series.where(avg_gain != 0, 0.0)

    fig.add_trace(
        go.Scatter(
            x=hist.index,
            y=rsi_series,
            name="RSI",
            line={"color": "#9c27b0", "width": 1.5},
        ),
        row=2,
        col=1,
    )
    fig.add_hline(y=70, line_dash="dash", line_color="#ff9800", row=2, col=1)
    fig.add_hline(y=30, line_dash="dash", line_color="#2196f3", row=2, col=1)

    # Volume as bar underneath price (optional overlay)
    fig.update_layout(
        height=600,
        xaxis_rangeslider_visible=False,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1,
        },
        margin={"l": 0, "r": 0, "t": 40, "b": 0},
    )
    fig.update_xaxes(
        gridcolor="rgba(148, 163, 184, 0.15)",
        zerolinecolor="rgba(148, 163, 184, 0.2)",
    )
    fig.update_yaxes(
        title_text="Price",
        row=1,
        col=1,
        gridcolor="rgba(148, 163, 184, 0.15)",
        zerolinecolor="rgba(148, 163, 184, 0.2)",
    )
    fig.update_yaxes(
        title_text="RSI",
        row=2,
        col=1,
        range=[0, 100],
        gridcolor="rgba(148, 163, 184, 0.15)",
        zerolinecolor="rgba(148, 163, 184, 0.2)",
    )

    return fig


def build_snowflake_radar(
    snowflake_dict: dict, company_name: str = ""
) -> go.Figure | None:
    """Build a Simply Wall St style 5-pillar radar chart (Value, Future, Past, Health, Dividend)."""
    if not isinstance(snowflake_dict, dict) or not snowflake_dict:
        return None

    categories = ["Value", "Future", "Past", "Health", "Dividend"]
    values = [float(snowflake_dict.get(cat, 0)) for cat in categories]
    r_vals = values + [values[0]]
    theta_vals = categories + [categories[0]]

    fig = go.Figure()
    fig.add_trace(
        go.Scatterpolar(
            r=r_vals,
            theta=theta_vals,
            fill="toself",
            name=company_name or "Snowflake",
            fillcolor="rgba(56, 189, 248, 0.32)",
            line={"color": "#0284c7", "width": 2.5},
            marker={"size": 7, "color": "#38bdf8"},
            hovertemplate="%{theta}: <b>%{r:.0f}/6</b><extra></extra>",
        )
    )
    fig.update_layout(
        polar={
            "bgcolor": "rgba(0,0,0,0)",
            "radialaxis": {
                "visible": True,
                "range": [0, 6],
                "tickmode": "linear",
                "tick0": 0,
                "dtick": 2,
                "gridcolor": "rgba(148, 163, 184, 0.25)",
                "linecolor": "rgba(148, 163, 184, 0.25)",
                "tickfont": {"size": 9, "color": "#94a3b8"},
            },
            "angularaxis": {
                "gridcolor": "rgba(148, 163, 184, 0.25)",
                "linecolor": "rgba(148, 163, 184, 0.25)",
                "tickfont": {
                    "size": 11,
                    "color": "#94a3b8",
                    "family": "Inter, sans-serif",
                },
            },
        },
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 30, "r": 30, "t": 20, "b": 20},
        showlegend=False,
        height=260,
    )
    return fig


def build_metal_comparison_chart(
    yahoo_symbol: str,
    company_name: str,
    benchmark_symbol: str,
    period: str,
) -> go.Figure | None:
    """Build an indexed (base=100) relative performance & stock/metal ratio chart."""
    stock_hist = get_price_history_cached(yahoo_symbol, period)
    metal_hist = get_price_history_cached(benchmark_symbol, period)
    if stock_hist.empty or metal_hist.empty:
        return None

    s_close = stock_hist["Close"].copy()
    m_close = metal_hist["Close"].copy()
    if isinstance(s_close.index, pd.DatetimeIndex) and s_close.index.tz is not None:
        s_close.index = s_close.index.tz_localize(None)
    if isinstance(m_close.index, pd.DatetimeIndex) and m_close.index.tz is not None:
        m_close.index = m_close.index.tz_localize(None)
    s_close.index = s_close.index.normalize()
    m_close.index = m_close.index.normalize()

    aligned = pd.concat(
        [s_close.rename("stock"), m_close.rename("metal")], axis=1, join="inner"
    ).dropna()
    if len(aligned) < 2:
        return None

    s_idx = aligned["stock"] / aligned["stock"].iloc[0] * 100.0
    m_idx = aligned["metal"] / aligned["metal"].iloc[0] * 100.0
    rel_ratio = (s_idx / m_idx) * 100.0

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.65, 0.35],
        vertical_spacing=0.06,
        subplot_titles=(
            f"Indexed performance (Base = 100): {company_name} vs. {benchmark_symbol}",
            f"Relative strength ({yahoo_symbol} / {benchmark_symbol}, Base = 100)",
        ),
    )
    fig.add_trace(
        go.Scatter(
            x=aligned.index,
            y=s_idx,
            name=yahoo_symbol,
            line={"color": "#38bdf8", "width": 2},
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=aligned.index,
            y=m_idx,
            name=benchmark_symbol,
            line={"color": "#f59e0b", "width": 2},
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=aligned.index,
            y=rel_ratio,
            name="Relative Strength",
            line={"color": "#4caf50", "width": 1.8},
            fill="tozeroy",
            fillcolor="rgba(76, 175, 80, 0.12)",
        ),
        row=2,
        col=1,
    )
    fig.add_hline(y=100, line_dash="dash", line_color="#94a3b8", row=2, col=1)
    fig.update_layout(
        height=460,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.04,
            "xanchor": "right",
            "x": 1,
        },
        margin={"l": 0, "r": 0, "t": 40, "b": 0},
    )
    fig.update_xaxes(gridcolor="rgba(148, 163, 184, 0.15)")
    fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.15)")
    return fig


def build_opportunity_scatter(df: pd.DataFrame) -> go.Figure | None:
    """Build a Buy Score vs. Metal 3M Spread scatter map colored by Lassonde stage."""
    if df is None or df.empty:
        return None
    if "Buy Score" not in df.columns or "vs Metal 3M (%)" not in df.columns:
        return None

    plot_df = df.copy()
    plot_df["_x"] = pd.to_numeric(plot_df["vs Metal 3M (%)"], errors="coerce")
    plot_df["_y"] = pd.to_numeric(plot_df["Buy Score"], errors="coerce")
    plot_df = plot_df.dropna(subset=["_x", "_y"])
    if plot_df.empty:
        return None

    stage_colors = {
        "Royalty & Streaming": "#a855f7",
        "Producer": "#22c55e",
        "Developer": "#3b82f6",
        "Junior Explorer": "#f59e0b",
    }

    fig = go.Figure()
    stages = plot_df.get("Mining Lifecycle", pd.Series(["Other"] * len(plot_df)))
    for stage in stages.unique():
        sub = plot_df[stages == stage]
        hover_txt = [
            (
                f"<b>{r.get('Company', '')}</b> ({r.get('Yahoo Symbol', '')})<br>"
                f"Score: {r.get('Buy Score')}/100 | {r.get('Commodity', 'N/A')}<br>"
                f"vs Metal 3M: {r.get('vs Metal 3M (%)')}% | Runway: {r.get('Cash Runway (Mos)', 'N/A')}m<br>"
                f"Dilution: {r.get('Dilution Risk', 'N/A')} | Insider: {r.get('Insider Signal', 'N/A')}"
            )
            for _, r in sub.iterrows()
        ]
        fig.add_trace(
            go.Scatter(
                x=sub["_x"],
                y=sub["_y"],
                mode="markers+text",
                name=str(stage),
                text=sub["Yahoo Symbol"],
                textposition="top center",
                textfont={"size": 10},
                marker={
                    "size": 12,
                    "color": stage_colors.get(str(stage), "#94a3b8"),
                    "line": {"width": 1, "color": "white"},
                },
                hovertext=hover_txt,
                hoverinfo="text",
            )
        )

    fig.add_vline(x=-5, line_dash="dash", line_color="#14b8a6")
    fig.add_hline(y=60, line_dash="dash", line_color="#22c55e")
    fig.update_layout(
        title="Opportunity map: Buy Score vs. 3M metal spread (top-left = catch-up setups)",
        xaxis_title="vs Metal 3M (%)",
        yaxis_title="Buy Score (0–100)",
        height=440,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 10, "r": 10, "t": 45, "b": 10},
    )
    fig.update_xaxes(gridcolor="rgba(148, 163, 184, 0.15)")
    fig.update_yaxes(range=[0, 105], gridcolor="rgba(148, 163, 184, 0.15)")
    return fig


def build_lassonde_curve_2_chart(
    df: pd.DataFrame,
    active_mode: str = "Bull Market",
    show_comparison: bool = True,
) -> go.Figure | None:
    """
    Build Allan Barry Laboucan's interactive Lassonde Curve 2.0 chart:
    - Classic vs. Bull Market reference curves
    - Restored Development Discount Window ("Valley of Death")
    - Three post-production trajectories (T1 Growth, T2 Plateau, T3 Decline)
    - Active portfolio resource tickers plotted directly on the curve
    """
    is_bull = str(active_mode).lower().startswith("bull")
    classic_curves = sample_lassonde_curve_points("Classic")
    bull_curves = sample_lassonde_curve_points("Bull Market")

    active_curves = bull_curves if is_bull else classic_curves
    other_curves = classic_curves if is_bull else bull_curves
    active_label = "Bull Market" if is_bull else "Classic"
    other_label = "Classic" if is_bull else "Bull Market"
    active_color = "#f59e0b" if is_bull else "#38bdf8"

    fig = go.Figure()

    # Shaded restored "Valley of Death" development discount window
    fig.add_vrect(
        x0=34,
        x1=54,
        fillcolor="rgba(239, 68, 68, 0.10)",
        line_width=1,
        line_dash="dot",
        line_color="rgba(239, 68, 68, 0.45)",
        annotation_text="Valley of Death<br>(Dev Discount)",
        annotation_position="top",
        annotation_font={"size": 10, "color": "#fca5a5"},
    )

    # Inactive comparison curve (subtle dashed baseline)
    if show_comparison:
        ox, oy = other_curves["main"]
        fig.add_trace(
            go.Scatter(
                x=ox,
                y=oy,
                mode="lines",
                name=f"{other_label} version (ref)",
                line={"color": "rgba(148, 163, 184, 0.45)", "width": 2, "dash": "dash"},
                hoverinfo="skip",
            )
        )
        for traj_name, traj_style in [
            ("T1: Sustained Growth", "rgba(34, 197, 94, 0.30)"),
            ("T2: Plateau", "rgba(245, 158, 11, 0.25)"),
            ("T3: Peak & Decline", "rgba(239, 68, 68, 0.25)"),
        ]:
            tx, ty = other_curves[traj_name]
            fig.add_trace(
                go.Scatter(
                    x=tx,
                    y=ty,
                    mode="lines",
                    name=f"{other_label} {traj_name}",
                    line={"color": traj_style, "width": 1.3, "dash": "dot"},
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

    # Active main lifecycle curve
    ax, ay = active_curves["main"]
    fig.add_trace(
        go.Scatter(
            x=ax,
            y=ay,
            mode="lines",
            name=f"{active_label} curve (active)",
            line={"color": active_color, "width": 3.5},
            hoverinfo="skip",
        )
    )

    # Three post-production trajectories
    traj_styles = {
        "T1: Sustained Growth": ("#22c55e", "solid"),
        "T2: Plateau": ("#f59e0b", "dash"),
        "T3: Peak & Decline": ("#ef4444", "dot"),
    }
    for traj_name, (t_color, t_dash) in traj_styles.items():
        tx, ty = active_curves[traj_name]
        fig.add_trace(
            go.Scatter(
                x=tx,
                y=ty,
                mode="lines",
                name=traj_name,
                line={"color": t_color, "width": 2.8, "dash": t_dash},
                hovertemplate=f"<b>{traj_name}</b><extra></extra>",
            )
        )

    # Stage phase annotations along the bottom axis
    y_max = 142 if (is_bull or show_comparison) else 108
    for px, lbl in [
        (10, "Pre-<br>Discovery"),
        (24, "Discovery"),
        (44, "Orphan /<br>Feasibility"),
        (60, "Late Dev<br>Re-Rating"),
        (72, "Production"),
        (89, "Post-Production<br>Trajectories"),
    ]:
        fig.add_annotation(
            x=px,
            y=3,
            text=lbl,
            showarrow=False,
            font={"size": 10, "color": "#cbd5e1"},
            yanchor="bottom",
        )

    # Plot portfolio resource stocks on the active curve
    stage_colors = {
        "Pre-Discovery": "#94a3b8",
        "Discovery": "#f59e0b",
        "Valley of Death": "#ef4444",
        "Late Dev / Re-Rating": "#3b82f6",
        "Producer — T1 Growth": "#22c55e",
        "Producer — T2 Plateau": "#eab308",
        "Producer — T3 Decline": "#f87171",
        "Royalty (T1 Growth)": "#a855f7",
    }

    if df is not None and not df.empty and "Lassonde X" in df.columns:
        plot_df = df.copy()
        plot_df["_lx"] = pd.to_numeric(plot_df["Lassonde X"], errors="coerce")
        plot_df["_ly"] = pd.to_numeric(plot_df["Lassonde Y"], errors="coerce")
        plot_df = plot_df.dropna(subset=["_lx", "_ly"])

        # Add gentle vertical jitter when markers share nearly identical X coordinates
        if not plot_df.empty:
            plot_df = plot_df.sort_values("_lx").reset_index(drop=True)
            placed: list[tuple[float, float]] = []
            adj_y: list[float] = []
            for _, row in plot_df.iterrows():
                rx, ry = float(row["_lx"]), float(row["_ly"])
                offset = 0.0
                for px, py in placed:
                    if abs(rx - px) < 4.5 and abs((ry + offset) - py) < 6.0:
                        offset += 7.0 if len(placed) % 2 == 0 else -7.0
                final_y = max(8.0, min(y_max - 8.0, ry + offset))
                placed.append((rx, final_y))
                adj_y.append(final_y)
            plot_df["_plot_y"] = adj_y

            for stage_name in plot_df["Lassonde 2.0 Stage"].unique():
                sub = plot_df[plot_df["Lassonde 2.0 Stage"] == stage_name]
                hover_txt = [
                    (
                        f"<b>{r.get('Company', '')}</b> ({r.get('Yahoo Symbol', '')})<br>"
                        f"Stage: <b>{r.get('Lassonde 2.0 Stage', 'N/A')}</b><br>"
                        f"Trajectory: {r.get('Lassonde Trajectory', 'N/A')}<br>"
                        f"Buy Score: {r.get('Buy Score', 'N/A')}/100 | "
                        f"vs Metal 3M: {r.get('vs Metal 3M (%)', 'N/A')}%<br>"
                        f"Dilution: {r.get('Dilution Risk', 'N/A')} | "
                        f"Runway: {r.get('Cash Runway (Mos)', 'N/A')}m<br>"
                        f"Action: {r.get('Lassonde Action', '')}"
                    )
                    for _, r in sub.iterrows()
                ]
                fig.add_trace(
                    go.Scatter(
                        x=sub["_lx"],
                        y=sub["_plot_y"],
                        mode="markers+text",
                        name=str(stage_name),
                        text=sub["Yahoo Symbol"],
                        textposition="top center",
                        textfont={"size": 10, "color": "white"},
                        marker={
                            "size": 12,
                            "color": stage_colors.get(str(stage_name), "#38bdf8"),
                            "line": {"width": 1.5, "color": "white"},
                        },
                        hovertext=hover_txt,
                        hoverinfo="text",
                    )
                )

    fig.update_layout(
        title=f"Lassonde Curve 2.0 — {active_label} regime (with Classic vs. Bull comparison)",
        xaxis_title="Mining project lifecycle stage (concept → post-production)",
        yaxis_title="Illustrative valuation index",
        height=490,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.16,
            "xanchor": "left",
            "x": 0,
            "font": {"size": 11},
        },
        margin={"l": 12, "r": 12, "t": 48, "b": 80},
    )
    fig.update_xaxes(
        range=[-2, 103],
        showticklabels=False,
        gridcolor="rgba(148, 163, 184, 0.12)",
    )
    fig.update_yaxes(
        range=[0, y_max],
        gridcolor="rgba(148, 163, 184, 0.15)",
    )
    return fig


def build_peer_comparison_chart(
    symbols: list[str], period: str = "1y", benchmark_symbol: str | None = None
) -> go.Figure | None:
    """Build an indexed (Base = 100) relative performance chart across multiple peers."""
    all_syms = list(dict.fromkeys([s for s in symbols if s]))
    if benchmark_symbol and benchmark_symbol not in all_syms:
        all_syms.append(benchmark_symbol)
    if len(all_syms) < 2:
        return None

    series_list = []
    for sym in all_syms:
        h = get_price_history_cached(sym, period)
        if h.empty or "Close" not in h.columns:
            continue
        s = h["Close"].dropna().copy()
        if isinstance(s.index, pd.DatetimeIndex) and s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        s.index = s.index.normalize()
        s = s[~s.index.duplicated(keep="last")]
        series_list.append(s.rename(sym))

    if len(series_list) < 2:
        return None

    aligned = pd.concat(series_list, axis=1, join="inner").dropna()
    if len(aligned) < 2:
        return None

    fig = go.Figure()
    for col in aligned.columns:
        base = float(aligned[col].iloc[0])
        if base <= 0:
            continue
        norm = aligned[col] / base * 100.0
        is_bench = col == benchmark_symbol
        fig.add_trace(
            go.Scatter(
                x=aligned.index,
                y=norm,
                name=f"{col} (Benchmark)" if is_bench else col,
                line={
                    "width": 2.5 if is_bench else 2.0,
                    "dash": "dash" if is_bench else "solid",
                },
            )
        )

    fig.add_hline(y=100, line_dash="dot", line_color="#94a3b8")
    fig.update_layout(
        title=f"Indexed peer comparison (Base = 100 · {period})",
        yaxis_title="Indexed Price (Base = 100)",
        height=420,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1,
        },
        margin={"l": 10, "r": 10, "t": 45, "b": 10},
    )
    fig.update_xaxes(gridcolor="rgba(148, 163, 184, 0.15)")
    fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.15)")
    return fig


def build_correlation_heatmap(corr_df: pd.DataFrame) -> go.Figure | None:
    """Build a Plotly correlation heatmap across stocks and metal benchmarks."""
    if corr_df is None or corr_df.empty or corr_df.shape[0] < 2:
        return None

    fig = go.Figure(
        data=go.Heatmap(
            z=corr_df.values,
            x=list(corr_df.columns),
            y=list(corr_df.index),
            zmin=-1.0,
            zmax=1.0,
            colorscale="RdBu",
            reversescale=True,
            text=corr_df.values,
            texttemplate="%{text:.2f}",
            hovertemplate="%{x} vs %{y}: <b>%{z:.2f}</b><extra></extra>",
        )
    )
    fig.update_layout(
        title="90-day return correlation matrix (diversification check)",
        height=380,
        template="plotly_dark",
        font={"family": "Inter, -apple-system, BlinkMacSystemFont, sans-serif"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 10, "r": 10, "t": 45, "b": 10},
    )
    return fig


def render_resource_badges_and_metrics(row: dict):
    """Render Simply Wall St / Mining lifecycle badges and cash runway metrics if applicable."""
    badge_parts = []
    conviction_val = row.get("Conviction")
    if conviction_val == "SCREAMING BUY":
        badge_parts.append(
            ":green-badge[:material/local_fire_department: SCREAMING BUY (4/4)]"
        )
    elif conviction_val == "High Conviction":
        badge_parts.append(":blue-badge[:material/star: High Conviction (3/4)]")
    lifecycle_val = row.get("Mining Lifecycle")
    if pd.notna(lifecycle_val) and lifecycle_val not in ["N/A", "Non-Mining"]:
        if lifecycle_val == "Junior Explorer":
            badge_parts.append(":violet-badge[:material/terrain: Junior Explorer]")
        elif lifecycle_val == "Developer":
            badge_parts.append(":blue-badge[:material/construction: Developer]")
        elif lifecycle_val == "Producer":
            badge_parts.append(":green-badge[:material/factory: Producer]")
        elif lifecycle_val == "Royalty & Streaming":
            badge_parts.append(
                ":orange-badge[:material/handshake: Royalty & Streaming]"
            )

    l2_stage = row.get("Lassonde 2.0 Stage")
    if pd.notna(l2_stage) and l2_stage not in ("N/A", ""):
        l2_str = str(l2_stage)
        if "T1" in l2_str:
            badge_parts.append(f":green-badge[:material/show_chart: {l2_str}]")
        elif "T3" in l2_str or "Valley" in l2_str:
            badge_parts.append(f":red-badge[:material/trending_down: {l2_str}]")
        elif "Late Dev" in l2_str:
            badge_parts.append(f":blue-badge[:material/rocket_launch: {l2_str}]")
        else:
            badge_parts.append(f":yellow-badge[:material/timeline: {l2_str}]")

    commodity_val = row.get("Commodity")
    if pd.notna(commodity_val) and commodity_val not in ["N/A", "Non-Resource"]:
        cat_val = row.get("Commodity Category", "")
        cat_txt = f" ({cat_val})" if cat_val and cat_val != "N/A" else ""
        badge_parts.append(
            f":yellow-badge[:material/diamond: {commodity_val}{cat_txt}]"
        )

    dilution_val = row.get("Dilution Risk")
    if pd.notna(dilution_val) and dilution_val != "N/A":
        if "High" in str(dilution_val):
            badge_parts.append(
                f":red-badge[:material/warning: Dilution: {dilution_val}]"
            )
        elif "Moderate" in str(dilution_val):
            badge_parts.append(
                f":orange-badge[:material/timelapse: Dilution: {dilution_val}]"
            )
        elif "Low" in str(dilution_val):
            badge_parts.append(
                f":green-badge[:material/shield: Dilution: {dilution_val}]"
            )

    net_cash_pct = row.get("Net Cash Backing (%)")
    if (
        pd.notna(net_cash_pct)
        and isinstance(net_cash_pct, (int, float))
        and net_cash_pct > 15.0
    ):
        badge_parts.append(
            f":green-badge[:material/savings: Net Cash: {net_cash_pct:.1f}% of Cap]"
        )

    jur_tier = row.get("Jurisdiction Tier")
    jur_name = row.get("Jurisdiction")
    if pd.notna(jur_tier) and jur_tier not in ("N/A", "Unclassified"):
        j_lbl = f"{jur_tier}: {jur_name}" if jur_name and jur_name != "N/A" else str(jur_tier)
        if jur_tier == "Tier 1 (Low Risk)":
            badge_parts.append(f":green-badge[:material/public: {j_lbl}]")
        elif jur_tier == "Tier 3 (Elevated)":
            badge_parts.append(f":red-badge[:material/flag: {j_lbl}]")
        elif jur_tier == "Diversified":
            badge_parts.append(f":blue-badge[:material/language: {j_lbl}]")
        else:
            badge_parts.append(f":orange-badge[:material/location_on: {j_lbl}]")

    if badge_parts:
        st.markdown(" ".join(badge_parts))

    div_val = row.get("Metal Divergence")
    vs_metal_val = row.get("vs Metal 3M (%)")
    metal_beta = row.get("Metal Beta (90d)")
    fcf_yield = row.get("FCF Yield (%)")
    ev_ebitda = row.get("EV/EBITDA")

    if div_val == "Lagging Metal (Setup)":
        st.markdown(
            ":teal-badge[:material/trending_up: Catch-up setup: lagging rising spot metal]"
        )
    elif div_val == "Leading Metal":
        st.markdown(":green-badge[:material/bolt: Outperforming spot metal (3M)]")

    insider_sig = row.get("Insider Signal")
    dil_1y = row.get("Share Dilution 1Y (%)")
    burn_trend = row.get("Burn Trend")
    insider_held = row.get("Insider Held (%)")

    signal_badges = []
    if insider_sig in ("Strong Buying", "Net Buying"):
        signal_badges.append(
            f":green-badge[:material/person_check: Insider: {insider_sig}]"
        )
    if pd.notna(dil_1y) and isinstance(dil_1y, (int, float)) and dil_1y > 20.0:
        signal_badges.append(
            f":red-badge[:material/layers: YoY Dilution: +{dil_1y:.1f}%]"
        )
    if pd.notna(insider_held) and isinstance(insider_held, (int, float)) and insider_held >= 10.0:
        signal_badges.append(
            f":blue-badge[:material/verified_user: Insider Ownership: {insider_held:.1f}%]"
        )
    if signal_badges:
        st.markdown(" ".join(signal_badges))

    has_metal_or_cf = any(
        pd.notna(v) for v in (fcf_yield, ev_ebitda, metal_beta, vs_metal_val)
    )
    if has_metal_or_cf:
        mc1, mc2, mc3, mc4 = st.columns(4)
        mc1.metric(
            "EV/EBITDA",
            f"{float(ev_ebitda):.2f}x" if pd.notna(ev_ebitda) else "N/A",
        )
        mc2.metric(
            "FCF yield",
            f"{float(fcf_yield):.1f}%" if pd.notna(fcf_yield) else "N/A",
        )
        mc3.metric(
            "Metal beta (90d)",
            f"{float(metal_beta):.2f}" if pd.notna(metal_beta) else "N/A",
        )
        mc4.metric(
            "vs. metal (3M)",
            f"{float(vs_metal_val):+.1f}%" if pd.notna(vs_metal_val) else "N/A",
        )

    if any(
        (pd.notna(v) and v != "N/A") for v in (dil_1y, burn_trend, insider_sig)
    ):
        di1, di2, di3, di4 = st.columns(4)
        di1.metric(
            "Share dilution (1Y)",
            f"{float(dil_1y):+.1f}%" if pd.notna(dil_1y) else "N/A",
        )
        di2.metric("Burn trend", str(burn_trend) if pd.notna(burn_trend) else "N/A")
        di3.metric("Insider signal", str(insider_sig) if pd.notna(insider_sig) else "N/A")
        di4.metric(
            "Insider held",
            f"{float(insider_held):.1f}%" if pd.notna(insider_held) else "N/A",
        )

    runway_val = row.get("Cash Runway (Mos)")
    if pd.notna(runway_val) or (
        pd.notna(lifecycle_val) and lifecycle_val in ["Junior Explorer", "Developer"]
    ):
        cr1, cr2, cr3, cr4 = st.columns(4)
        runway_str = (
            f"{float(runway_val):.0f} mos"
            if pd.notna(runway_val)
            else ("Self-Funded" if "Cash Flow +" in str(dilution_val) else "N/A")
        )
        cr1.metric("Cash runway", runway_str)
        cr2.metric(
            "Dilution risk", str(dilution_val) if pd.notna(dilution_val) else "N/A"
        )
        cr3.metric(
            "Net cash backing",
            f"{float(net_cash_pct):.1f}%" if pd.notna(net_cash_pct) else "N/A",
        )
        burn_val = row.get("Annual Cash Burn")
        burn_str = (
            f"${format_large_number(burn_val)}"
            if pd.notna(burn_val) and burn_val > 0
            else ("Cash +" if "Cash Flow +" in str(dilution_val) else "N/A")
        )
        cr4.metric("Annual burn", burn_str)


# ── Import parser ─────────────────────────────────────────────────────────────


def parse_import_file(content: str) -> list[str]:
    """Parse uploaded file content — one entry per line, strip blanks/comments."""
    lines = []
    for line in content.splitlines():
        line = line.strip().strip(",")
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def resolve_import_entries(entries: list[str]) -> tuple[list[dict], list[str]]:
    """
    Try to resolve each entry as either:
    1. A prefixed ticker (FRA:XXX, ETR:XXX, NASDAQ:XXX, etc.)
    2. A plain Yahoo symbol (AAPL, MSFT)
    3. A company name → search Yahoo Finance

    Returns (resolved: list of ticker dicts, unresolved: list of strings)
    """
    resolved = []
    unresolved = []
    PREFIX_RE = re.compile(
        r"^(?:FRA|ETR|CVE|TSX|NYSE|NASDAQ|LSE|EPA|AMS|BIT|BME|ASX|HKG|TYO|SWX):[A-Z0-9]+$"
    )
    PLAIN_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z]{1,2})?$")

    for entry in entries:
        upper = entry.strip().upper()
        if PREFIX_RE.match(upper):
            pairs = parse_and_convert_tickers(upper)
            if pairs:
                orig, yahoo = pairs[0]
                resolved.append(
                    {"original": orig, "yahoo": yahoo, "display_name": orig}
                )
        elif PLAIN_RE.match(upper):
            resolved.append({"original": upper, "yahoo": upper, "display_name": upper})
        else:
            # Try company name search
            results = search_company(entry)
            if results:
                r = results[0]
                resolved.append(
                    {
                        "original": r["symbol"],
                        "yahoo": r["symbol"],
                        "display_name": r["name"],
                    }
                )
            else:
                unresolved.append(entry)

    return resolved, unresolved


# ── Session state init ────────────────────────────────────────────────────────


def init_state():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "auth_user" not in st.session_state:
        st.session_state.auth_user = ""
    if "current_portfolio" not in st.session_state:
        portfolios = pm.list_portfolios()
        st.session_state.current_portfolio = portfolios[0] if portfolios else None
    if "analysis_results" not in st.session_state:
        st.session_state.analysis_results = None
    if "snapshot_summary" not in st.session_state:
        st.session_state.snapshot_summary = None
    if "last_analyzed_portfolio" not in st.session_state:
        st.session_state.last_analyzed_portfolio = None
    if "creating_portfolio" not in st.session_state:
        st.session_state.creating_portfolio = False
    if "renaming_portfolio" not in st.session_state:
        st.session_state.renaming_portfolio = False
    if "import_preview" not in st.session_state:
        st.session_state.import_preview = None
    if "portfolio_import_preview" not in st.session_state:
        st.session_state.portfolio_import_preview = None


def get_current_tickers() -> list[dict]:
    if not st.session_state.current_portfolio:
        return []
    return pm.load_portfolio(st.session_state.current_portfolio)["tickers"]


# ── Sidebar — portfolio management ───────────────────────────────────────────


def render_sidebar():
    # User info + logout
    st.sidebar.caption(f"Signed in as **{st.session_state.auth_user}**")
    if st.sidebar.button(":material/logout: Sign out", width="stretch"):
        st.session_state.authenticated = False
        st.session_state.auth_user = ""
        st.rerun()

    st.sidebar.subheader(":material/folder: Portfolios")

    portfolios = pm.list_portfolios()

    if not portfolios:
        st.sidebar.info("No portfolios yet. Create one below.")
        st.session_state.current_portfolio = None
    else:
        selected = st.sidebar.selectbox(
            "Active portfolio",
            portfolios,
            index=(
                portfolios.index(st.session_state.current_portfolio)
                if st.session_state.current_portfolio in portfolios
                else 0
            ),
            key="portfolio_selector",
        )
        if selected != st.session_state.current_portfolio:
            st.session_state.current_portfolio = selected
            st.session_state.analysis_results = None
            st.rerun()

        tickers = get_current_tickers()
        st.sidebar.caption(f"{len(tickers)} stock{'s' if len(tickers) != 1 else ''}")

    col1, col2 = st.sidebar.columns(2)
    if col1.button(":material/add: New", width="stretch"):
        st.session_state.creating_portfolio = True
        st.session_state.renaming_portfolio = False

    if st.session_state.current_portfolio and col2.button(
        ":material/edit: Rename", width="stretch"
    ):
        st.session_state.renaming_portfolio = True
        st.session_state.creating_portfolio = False

    if st.session_state.creating_portfolio:
        new_name = st.sidebar.text_input("Portfolio name", key="new_portfolio_name")
        if (
            st.sidebar.button(
                "Create portfolio",
                type="primary",
                width="stretch",
                key="confirm_create",
            )
            and new_name.strip()
        ):
            pm.save_portfolio(new_name.strip(), [])
            st.session_state.current_portfolio = new_name.strip()
            st.session_state.creating_portfolio = False
            st.rerun()

    if st.session_state.renaming_portfolio and st.session_state.current_portfolio:
        rename_to = st.sidebar.text_input(
            "New name", value=st.session_state.current_portfolio, key="rename_input"
        )
        if st.sidebar.button(
            "Save name", type="primary", width="stretch", key="confirm_rename"
        ) and (
            rename_to.strip()
            and rename_to.strip() != st.session_state.current_portfolio
        ):
            pm.rename_portfolio(st.session_state.current_portfolio, rename_to.strip())
            st.session_state.current_portfolio = rename_to.strip()
            st.session_state.renaming_portfolio = False
            st.rerun()

    if st.session_state.current_portfolio and st.sidebar.button(
        f":material/delete: Delete '{st.session_state.current_portfolio}'",
        type="secondary",
        width="stretch",
    ):
        pm.delete_portfolio(st.session_state.current_portfolio)
        remaining = pm.list_portfolios()
        st.session_state.current_portfolio = remaining[0] if remaining else None
        st.session_state.analysis_results = None
        st.rerun()


# ── Tab: Build Portfolio ──────────────────────────────────────────────────────


@st.fragment
def render_company_search(portfolio_name: str, tickers: list[dict]):
    with st.container(border=True):
        st.subheader(":material/search: Search & add companies")
        search_col, _ = st.columns([3, 1])
        with search_col:
            query = st.text_input(
                "Search by company name or ticker symbol",
                placeholder="e.g. Apple, SAP, ASML, NVDA...",
                key="company_search",
            )

        if query:
            with st.spinner("Searching..."):
                results = search_company(query)

            if results:
                for r in results[:8]:
                    c1, c2 = st.columns([4, 1], vertical_alignment="center")
                    c1.markdown(
                        f"**{r['name']}** &nbsp; `{r['symbol']}` &nbsp; *{r['exchange']}* &nbsp; {r['type']}"
                    )
                    already = any(t["yahoo"] == r["symbol"] for t in tickers)
                    if already:
                        c2.caption("Added")
                    else:
                        if c2.button(
                            ":material/add: Add",
                            key=f"add_{r['symbol']}",
                            width="stretch",
                        ):
                            pm.add_ticker(
                                portfolio_name, r["symbol"], r["symbol"], r["name"]
                            )
                            st.session_state.analysis_results = None
                            st.rerun()
            else:
                st.caption("No results found.")


def render_build_tab():
    if not st.session_state.current_portfolio:
        st.info("Create a portfolio in the sidebar to get started.")
        return

    tickers = get_current_tickers()
    portfolio_name = st.session_state.current_portfolio

    # ── Search ──
    render_company_search(portfolio_name, tickers)

    # ── Import ──
    with st.container(border=True):
        st.subheader(":material/upload_file: Import from file")
        st.caption(
            "Upload a .txt or .csv with one entry per line: "
            "company names, plain tickers (AAPL), or prefixed tickers (FRA:SAP, NASDAQ:NVDA)."
        )
        uploaded = st.file_uploader(
            "Choose file", type=["txt", "csv"], label_visibility="collapsed"
        )

        if uploaded and st.session_state.import_preview is None:
            content = uploaded.read().decode("utf-8", errors="ignore")
            entries = parse_import_file(content)
            if entries:
                with st.spinner(f"Resolving {len(entries)} entries..."):
                    resolved, unresolved = resolve_import_entries(entries)
                st.session_state.import_preview = {
                    "resolved": resolved,
                    "unresolved": unresolved,
                }
                st.rerun()

        if st.session_state.import_preview:
            preview = st.session_state.import_preview
            resolved = preview["resolved"]
            unresolved = preview["unresolved"]

            st.markdown(f"**Found {len(resolved)} matches:**")
            if resolved:
                preview_df = pd.DataFrame(resolved)[
                    ["display_name", "yahoo", "original"]
                ]
                preview_df.columns = ["Company Name", "Yahoo Symbol", "Original"]
                st.dataframe(preview_df, width="stretch", hide_index=True)

                if st.button(":material/check: Add all to portfolio", type="primary"):
                    added = 0
                    for t in resolved:
                        if pm.add_ticker(
                            portfolio_name,
                            t["original"],
                            t["yahoo"],
                            t["display_name"],
                        ):
                            added += 1
                    st.session_state.import_preview = None
                    st.session_state.analysis_results = None
                    st.success(f"Added {added} new tickers.")
                    st.rerun()

            if unresolved:
                st.warning(
                    f"Could not resolve {len(unresolved)} entries: {', '.join(unresolved)}"
                )

            if st.button("Cancel import"):
                st.session_state.import_preview = None
                st.rerun()

    # ── Curated Market Baskets ──
    with st.container(border=True):
        st.subheader(":material/explore: Curated market baskets")
        st.caption(
            "Quickly load vetted screening universes into your watchlist to scan for buying opportunities."
        )

        curated_baskets = {
            ":material/crown: Royalty & streaming": [
                ("FNV", "FNV", "Franco-Nevada"),
                ("WPM", "WPM", "Wheaton Precious Metals"),
                ("RGLD", "RGLD", "Royal Gold"),
                ("TFPM", "TFPM", "Triple Flag Precious"),
                ("SAND", "SAND", "Sandstorm Gold"),
                ("VOXR", "VOXR", "Vox Royalties"),
                ("TSX:OR", "OR.TO", "Osisko Gold Royalties"),
                ("TSX:MTA", "MTA.TO", "Metalla Royalty"),
            ],
            ":material/factory: Precious metal producers": [
                ("NEM", "NEM", "Newmont Corporation"),
                ("AEM", "AEM", "Agnico Eagle Mines"),
                ("KGC", "KGC", "Kinross Gold"),
                ("PAAS", "PAAS", "Pan American Silver"),
                ("AGI", "AGI", "Alamos Gold"),
                ("HL", "HL", "Hecla Mining"),
                ("CDE", "CDE", "Coeur Mining"),
                ("SVM", "SVM", "Silvercorp Metals"),
            ],
            ":material/terrain: Silver & junior explorers": [
                ("EXK", "EXK", "Endeavour Silver"),
                ("ASM", "ASM", "Avino Silver & Gold"),
                ("TSX:SKE", "SKE.TO", "Skeena Resources"),
                ("CVE:ABRA", "ABRA.V", "AbraSilver Resource"),
                ("CVE:BYN", "BYN.V", "Banyan Gold"),
                ("CVE:AAG", "AAG.V", "Aftermath Silver"),
                ("CVE:AZT", "AZT.V", "Aztec Minerals"),
            ],
            ":material/shield: Dividend aristocrats": [
                ("JNJ", "JNJ", "Johnson & Johnson"),
                ("PG", "PG", "Procter & Gamble"),
                ("PEP", "PEP", "PepsiCo"),
                ("KO", "KO", "Coca-Cola"),
                ("ABBV", "ABBV", "AbbVie"),
                ("MCD", "MCD", "McDonald's"),
                ("CAT", "CAT", "Caterpillar"),
                ("CVX", "CVX", "Chevron"),
            ],
            ":material/rocket_launch: Global quality leaders": [
                ("MSFT", "MSFT", "Microsoft"),
                ("AAPL", "AAPL", "Apple"),
                ("GOOGL", "GOOGL", "Alphabet"),
                ("NVDA", "NVDA", "NVIDIA"),
                ("ASML", "ASML", "ASML Holding"),
                ("ETR:SAP", "SAP.DE", "SAP SE"),
                ("TSM", "TSM", "TSMC"),
            ],
            ":material/diamond: European stalwarts": [
                ("ETR:SAP", "SAP.DE", "SAP"),
                ("ETR:ALV", "ALV.DE", "Allianz"),
                ("ETR:SIE", "SIE.DE", "Siemens"),
                ("EPA:MC", "MC.PA", "LVMH"),
                ("EPA:OR", "OR.PA", "L'Oréal"),
                ("AMS:ASML", "ASML.AS", "ASML"),
                ("LSE:SHEL", "SHEL.L", "Shell"),
                ("LSE:AZN", "AZN.L", "AstraZeneca"),
            ],
        }

        b_cols = st.columns(3)
        for idx, (b_name, b_tickers) in enumerate(curated_baskets.items()):
            with b_cols[idx % 3]:
                st.markdown(f"**{b_name}**")
                st.caption(f"{len(b_tickers)} stocks")
                if st.button(
                    ":material/add_circle: Add basket",
                    key=f"add_basket_{idx}",
                    width="stretch",
                ):
                    added = 0
                    for orig, y_sym, name in b_tickers:
                        if pm.add_ticker(portfolio_name, orig, y_sym, name):
                            added += 1
                    st.session_state.analysis_results = None
                    st.success(f"Added {added} stocks from {b_name}!")
                    st.rerun()

    # ── Current portfolio list & optional holdings sizing ──
    with st.container(border=True):
        st.subheader(
            f":material/list_alt: Current portfolio — {portfolio_name} ({len(tickers)} stocks)"
        )

        if not tickers:
            st.info("No stocks yet. Search above or import a file.")
        else:
            for i, t in enumerate(tickers):
                c1, c2, c3 = st.columns([2, 5, 1], vertical_alignment="center")
                c1.code(t["yahoo"])
                c2.write(t.get("display_name") or t["original"])
                if c3.button(
                    ":material/close:",
                    key=f"remove_{t['yahoo']}_{i}",
                    help="Remove",
                ):
                    pm.remove_ticker(portfolio_name, t["yahoo"])
                    st.session_state.analysis_results = None
                    st.rerun()

            with st.expander(
                ":material/account_balance_wallet: Holdings, buy targets & thesis notes (optional)",
                expanded=False,
            ):
                st.caption(
                    "Optionally enter shares, average buy price, target weight (%), "
                    "personal **Buy Target** price (in stock currency), and thesis notes."
                )
                holdings_df = pd.DataFrame(
                    [
                        {
                            "yahoo": t["yahoo"],
                            "Company": t.get("display_name") or t["original"],
                            "shares": float(t.get("shares") or 0.0),
                            "avg_cost": float(t.get("avg_cost") or 0.0),
                            "target_weight": float(t.get("target_weight") or 0.0),
                            "buy_target": float(t.get("buy_target") or 0.0),
                            "notes": str(t.get("notes") or ""),
                        }
                        for t in tickers
                    ]
                )
                edited_holdings = st.data_editor(
                    holdings_df,
                    key=f"holdings_editor_{portfolio_name}",
                    disabled=["yahoo", "Company"],
                    column_config={
                        "yahoo": st.column_config.TextColumn("Symbol"),
                        "Company": st.column_config.TextColumn("Company"),
                        "shares": st.column_config.NumberColumn(
                            "Shares", min_value=0.0, step=1.0, format="%.2f"
                        ),
                        "avg_cost": st.column_config.NumberColumn(
                            "Avg Cost", min_value=0.0, step=0.1, format="%.2f"
                        ),
                        "target_weight": st.column_config.NumberColumn(
                            "Target Weight (%)",
                            min_value=0.0,
                            max_value=100.0,
                            step=1.0,
                            format="%.1f%%",
                        ),
                        "buy_target": st.column_config.NumberColumn(
                            "Buy Target", min_value=0.0, step=0.1, format="%.2f"
                        ),
                        "notes": st.column_config.TextColumn(
                            "Thesis Notes", width="medium"
                        ),
                    },
                    width="stretch",
                    hide_index=True,
                )
                if st.button(
                    ":material/save: Save holdings, buy targets & notes",
                    key=f"save_holdings_{portfolio_name}",
                ):
                    pm.bulk_update_holdings(
                        portfolio_name, edited_holdings.to_dict(orient="records")
                    )
                    st.success("Saved holdings, buy targets & thesis notes.")
                    st.rerun()

    # ── Portfolio export / import ──
    with st.container(border=True):
        st.subheader(":material/sync_alt: Export / import portfolio")
        exp_col, imp_col = st.columns(2)

        with exp_col:
            st.markdown("**Export**")
            st.caption("Download this portfolio as a JSON file to share or back up.")
            portfolio_data = pm.load_portfolio(portfolio_name)
            export_bytes = json.dumps(
                portfolio_data, indent=2, ensure_ascii=False
            ).encode("utf-8")
            st.download_button(
                label=f":material/download: Export '{portfolio_name}'",
                data=export_bytes,
                file_name=f"{portfolio_name}.json",
                mime="application/json",
                width="stretch",
            )

        with imp_col:
            st.markdown("**Import portfolio from file**")
            st.caption(
                "Upload a previously exported portfolio JSON. You can rename it before saving."
            )
            portfolio_file = st.file_uploader(
                "Choose portfolio JSON",
                type=["json"],
                key="portfolio_json_upload",
                label_visibility="collapsed",
            )

            if portfolio_file and st.session_state.portfolio_import_preview is None:
                try:
                    raw = json.loads(portfolio_file.read().decode("utf-8"))
                    # Validate basic schema
                    if not isinstance(raw.get("tickers"), list):
                        st.error("Invalid portfolio file: missing 'tickers' list.")
                    else:
                        st.session_state.portfolio_import_preview = raw
                        st.rerun()
                except (
                    json.JSONDecodeError,
                    UnicodeDecodeError,
                    ValueError,
                    AttributeError,
                ) as e:
                    st.error(f"Could not read file: {e}")

            if st.session_state.portfolio_import_preview:
                raw = st.session_state.portfolio_import_preview
                suggested_name = raw.get("name", "Imported Portfolio")
                existing = pm.list_portfolios()

                import_name = st.text_input(
                    "Save as:", value=suggested_name, key="portfolio_import_name"
                )
                ticker_count = len(raw.get("tickers", []))
                st.caption(
                    f"{ticker_count} stock{'s' if ticker_count != 1 else ''} in this portfolio"
                )

                warn = import_name.strip() in existing
                if warn:
                    st.warning(
                        f"A portfolio named '{import_name.strip()}' already exists — it will be overwritten."
                    )

                ci1, ci2 = st.columns(2)
                if (
                    ci1.button(":material/check: Save", type="primary", width="stretch")
                    and import_name.strip()
                ):
                    pm.save_portfolio(import_name.strip(), raw["tickers"])
                    st.session_state.current_portfolio = import_name.strip()
                    st.session_state.portfolio_import_preview = None
                    st.session_state.analysis_results = None
                    st.success(f"Portfolio '{import_name.strip()}' imported.")
                    st.rerun()
                if ci2.button("Cancel", width="stretch"):
                    st.session_state.portfolio_import_preview = None
                    st.rerun()


# ── Tab: Analysis ─────────────────────────────────────────────────────────────


@st.fragment
def render_macro_pulse():
    """Render live Precious Metals Macro Pulse (spot prices, GSR, miner spreads)."""
    show_macro = st.toggle(
        ":material/diamond: Precious metals macro pulse (Spot, Gold/Silver ratio & miner spreads)",
        value=True,
        key="show_macro_pulse",
    )
    if not show_macro:
        return

    with st.spinner("Loading precious metals macro pulse..."):
        macro = get_precious_metals_macro_cached("1y")
    st.session_state["last_macro_data"] = macro

    by_sym = macro.get("by_symbol", {})
    ratios = macro.get("ratios", {})
    signals = macro.get("signals", [])

    if not by_sym:
        return

    with st.container(border=True):
        st.caption(
            "Spot futures & mining ETFs (1M change & 30-day trend sparkline) · Cached 5 min"
        )
        m_cols = st.columns(5)

        # Row 1: Gold, Silver, Platinum, Gold/Silver Ratio, DXY
        for idx, sym in enumerate(["GC=F", "SI=F", "PL=F"]):
            b = by_sym.get(sym, {})
            if b.get("status") == "OK" and b.get("price") is not None:
                chg_1m = b.get("chg_1m_pct")
                eur_p = b.get("price_eur")
                val_str = (
                    f"${b['price']:,.2f} (€{eur_p:,.0f})"
                    if eur_p is not None
                    else f"${b['price']:,.2f}"
                )
                m_cols[idx].metric(
                    f"{b['name']} · {b.get('trend', '')}",
                    val_str,
                    delta=f"{chg_1m:+.1f}% (1M)" if chg_1m is not None else None,
                    chart_data=b.get("sparkline") or None,
                    chart_type="line",
                    border=True,
                    height="stretch",
                )
            else:
                m_cols[idx].metric(
                    b.get("name", sym), "N/A", border=True, height="stretch"
                )

        gsr = ratios.get("gold_silver_ratio")
        gsr_sig = ratios.get("gsr_signal", "")
        m_cols[3].metric(
            "Gold / Silver ratio",
            f"{gsr:.1f}x" if gsr is not None else "N/A",
            delta=gsr_sig or None,
            delta_color="off",
            border=True,
            height="stretch",
        )

        dxy = by_sym.get("DX-Y.NYB", {})
        if dxy.get("status") == "OK" and dxy.get("price") is not None:
            dxy_1m = dxy.get("chg_1m_pct")
            m_cols[4].metric(
                f"DXY · {dxy.get('trend', '')}",
                f"{dxy['price']:.2f}",
                delta=f"{dxy_1m:+.1f}% (1M)" if dxy_1m is not None else None,
                delta_color="inverse",
                chart_data=dxy.get("sparkline") or None,
                chart_type="line",
                border=True,
                height="stretch",
            )
        else:
            m_cols[4].metric("US Dollar (DXY)", "N/A", border=True, height="stretch")

        # Row 2: Miner ETFs & Spot vs. Miner Spreads
        etf_cols = st.columns(4)
        etf_specs = [
            ("GDX", "gdx_gold_1m_spread", "vs Gold 1M"),
            ("GDXJ", "gdxj_gdx_1m_spread", "vs GDX 1M"),
            ("SIL", "sil_silver_1m_spread", "vs Silver 1M"),
            ("HG=F", None, None),
        ]
        for col, (sym, spread_key, spread_lbl) in zip(etf_cols, etf_specs):
            b = by_sym.get(sym, {})
            if b.get("status") == "OK" and b.get("price") is not None:
                chg_1m = b.get("chg_1m_pct")
                spread_val = ratios.get(spread_key) if spread_key else None
                delta_parts = []
                if chg_1m is not None:
                    delta_parts.append(f"{chg_1m:+.1f}% (1M)")
                if spread_val is not None:
                    delta_parts.append(f"{spread_lbl}: {spread_val:+.1f}%")
                col.metric(
                    f"{b['name']}",
                    f"${b['price']:,.2f}",
                    delta=" · ".join(delta_parts) if delta_parts else None,
                    chart_data=b.get("sparkline") or None,
                    chart_type="line",
                    border=True,
                    height="stretch",
                )
            else:
                col.metric(b.get("name", sym), "N/A", border=True, height="stretch")

        # Row 3: Miner Margin & Macro Rotation Ratios (Gold/Oil, Gold/S&P, 10Y Yield, TIPS)
        macro_cols = st.columns(4)
        go_ratio = ratios.get("gold_oil_ratio")
        macro_cols[0].metric(
            "Gold / Oil ratio",
            f"{go_ratio:.1f}x" if go_ratio is not None else "N/A",
            delta="AISC margin tailwind" if go_ratio and go_ratio >= 30 else None,
            delta_color="off",
            border=True,
            height="stretch",
        )
        gsp_ratio = ratios.get("gold_sp500_ratio")
        macro_cols[1].metric(
            "Gold / S&P 500",
            f"{gsp_ratio:.3f}" if gsp_ratio is not None else "N/A",
            border=True,
            height="stretch",
        )
        tnx = by_sym.get("^TNX", {})
        if tnx.get("status") == "OK" and tnx.get("price") is not None:
            tnx_1m = tnx.get("chg_1m_pct")
            macro_cols[2].metric(
                "US 10Y yield",
                f"{tnx['price']:.2f}%",
                delta=f"{tnx_1m:+.1f}% (1M)" if tnx_1m is not None else None,
                delta_color="inverse",
                chart_data=tnx.get("sparkline") or None,
                chart_type="line",
                border=True,
                height="stretch",
            )
        else:
            macro_cols[2].metric("US 10Y yield", "N/A", border=True, height="stretch")
        tip = by_sym.get("TIP", {})
        if tip.get("status") == "OK" and tip.get("price") is not None:
            tip_1m = tip.get("chg_1m_pct")
            macro_cols[3].metric(
                "TIPS bond ETF",
                f"${tip['price']:,.2f}",
                delta=f"{tip_1m:+.1f}% (1M)" if tip_1m is not None else None,
                chart_data=tip.get("sparkline") or None,
                chart_type="line",
                border=True,
                height="stretch",
            )
        else:
            macro_cols[3].metric("TIPS bond ETF", "N/A", border=True, height="stretch")

        if signals:
            st.info(
                " · ".join(signals),
                icon=":material/lightbulb:",
            )


def render_analysis_tab():
    render_macro_pulse()

    if not st.session_state.current_portfolio:
        st.info("Create a portfolio first.")
        return

    tickers = get_current_tickers()
    if not tickers:
        st.info("Add stocks to your portfolio in the **Build Portfolio** tab.")
        return

    portfolio_name = st.session_state.current_portfolio
    ticker_tuples = tuple((t["original"], t["yahoo"]) for t in tickers)

    col1, col2 = st.columns([2, 5])
    run = col1.button(
        ":material/play_arrow: Run Analysis", type="primary", width="stretch"
    )
    col2.caption(f"Analyzing {len(tickers)} stocks · Results cached for 5 min")

    if run:
        with st.spinner("Fetching data from Yahoo Finance..."):
            raw_df = run_analysis_cached(ticker_tuples)
        raw_df = annotate_buy_targets(raw_df, tickers)
        prev_snaps = sm.load_snapshots(portfolio_name)
        prev_snap = prev_snaps[-1] if prev_snaps else None
        enriched_df, snap_summary = sm.compute_snapshot_deltas(raw_df, prev_snap)
        sm.save_snapshot(portfolio_name, raw_df)
        st.session_state.analysis_results = enriched_df
        st.session_state.snapshot_summary = snap_summary
        st.session_state.last_analyzed_portfolio = portfolio_name
        st.session_state.loaded_from_snapshot_ts = None

    df = st.session_state.analysis_results
    if df is not None and st.session_state.last_analyzed_portfolio != portfolio_name:
        st.session_state.analysis_results = None
        st.session_state.snapshot_summary = None
        st.session_state.loaded_from_snapshot_ts = None
        df = None

    # Auto-load the latest saved snapshot for instant startup UX
    if df is None or df.empty:
        saved_snaps = sm.load_snapshots(portfolio_name)
        if saved_snaps:
            latest_snap = saved_snaps[-1]
            snap_df = sm.snapshot_to_dataframe(latest_snap)
            if not snap_df.empty:
                snap_df = annotate_buy_targets(snap_df, tickers)
                prev_snap = saved_snaps[-2] if len(saved_snaps) >= 2 else None
                enriched_df, snap_summary = sm.compute_snapshot_deltas(
                    snap_df, prev_snap
                )
                st.session_state.analysis_results = enriched_df
                st.session_state.snapshot_summary = snap_summary
                st.session_state.last_analyzed_portfolio = portfolio_name
                st.session_state.loaded_from_snapshot_ts = latest_snap.get("timestamp")
                df = enriched_df
        if df is None or df.empty:
            return

    loaded_ts = st.session_state.get("loaded_from_snapshot_ts")
    if loaded_ts:
        st.caption(
            f":material/history: Showing last saved snapshot (`{loaded_ts}`). "
            "Click **Run Analysis** above to fetch fresh live prices."
        )

    success_df = df[df["Status"] == "OK"].copy()
    failed_df = df[df["Status"] != "OK"].copy()

    render_analysis_results(success_df, failed_df, portfolio_name)


@st.fragment
def render_analysis_results(
    success_df: pd.DataFrame, failed_df: pd.DataFrame, portfolio_name: str
):
    if not success_df.empty:
        # Compute Lassonde Curve 2.0 stage, trajectory & coordinates upfront so
        # dossiers, opportunity views, and tables all reflect the active regime.
        _macro_snap = st.session_state.get("last_macro_data")
        _regime_info = (
            _macro_snap.get("lassonde_regime")
            if isinstance(_macro_snap, dict) and _macro_snap.get("lassonde_regime")
            else detect_lassonde_market_regime(_macro_snap)
        )
        _auto_l2_mode = _regime_info.get("curve_mode", "Classic")
        _saved_l2_opt = st.session_state.get(f"lassonde2_mode_{portfolio_name}")
        _active_l2_mode = (
            _auto_l2_mode
            if not _saved_l2_opt or str(_saved_l2_opt).startswith("Auto")
            else str(_saved_l2_opt)
        )
        success_df = annotate_lassonde_curve_2(success_df, regime=_active_l2_mode)
        success_df = annotate_screaming_buys(success_df)

        st.subheader(
            f":material/check_circle: Results — {len(success_df)} stocks loaded"
        )

        # ── Screaming Buys Spotlight ──
        if "Conviction" in success_df.columns:
            sb_df = (
                success_df[success_df["Conviction"] == "SCREAMING BUY"]
                .sort_values(by="Conviction Score", ascending=False)
            )
            hc_df = success_df[success_df["Conviction"] == "High Conviction"]
            if not sb_df.empty:
                st.markdown(
                    f"### :material/local_fire_department: Screaming buys ({len(sb_df)})"
                )
                st.caption(
                    "Passed all **4 core confluence gates** (Buy Score ≥ 75 · Top Opportunity · "
                    "High Snowflake ≥ 20/30 or ≥ 16/24 early-stage · Very Cheap / backed Cheap valuation) "
                    "with **zero** dilution or T3 decline disqualifiers."
                )
                sb_show = sb_df.head(4)
                sb_cols = st.columns(len(sb_show))
                for col, (_, srow) in zip(sb_cols, sb_show.iterrows()):
                    with col, st.container(border=True, height="stretch"):
                        sym_txt = srow.get("Yahoo Symbol", "")
                        comp_txt = srow.get("Company", sym_txt)
                        st.markdown(
                            f":green-badge[:material/local_fire_department: SCREAMING BUY] **`{sym_txt}`**"
                        )
                        st.markdown(f"**{comp_txt}**")
                        sf_max = (
                            24
                            if srow.get("Mining Lifecycle")
                            in ("Junior Explorer", "Developer")
                            else 30
                        )
                        k1, k2 = st.columns(2)
                        k1.metric("Buy Score", f"{srow.get('Buy Score', '-')}/100")
                        k2.metric(
                            "Snowflake", f"{srow.get('Snowflake Score', '-')}/{sf_max}"
                        )
                        st.caption(
                            f"**{srow.get('Valuation', 'N/A')}** · "
                            f"{srow.get('Lassonde 2.0 Stage', srow.get('Mining Lifecycle', 'N/A'))}"
                        )
                        bonus_txt = str(srow.get("Conviction Bonus") or "").strip()
                        if bonus_txt:
                            st.caption(f":material/bolt: {bonus_txt}")
            else:
                st.caption(
                    f":material/search: **0 Screaming buys** right now (strict 4/4 confluence) · "
                    f"**{len(hc_df)} High Conviction** near-miss(es) passing 3/4 criteria."
                )

        # ── Cross-listed duplicate warning ──
        dupes = find_duplicate_holdings(success_df)
        if dupes:
            dupe_txt = " · ".join(
                f"{', '.join(d['symbols'])} → `{d['primary_symbol']}`" for d in dupes
            )
            st.warning(
                f"Detected {len(dupes)} cross-listed duplicate group(s) pointing to the same underlying company: {dupe_txt}",
                icon=":material/content_copy:",
            )

        # ── Snapshot delta summary ("What changed since last scan") ──
        snap_summary = st.session_state.get("snapshot_summary") or {}
        if snap_summary.get("has_previous"):
            change_parts = []
            if snap_summary.get("new_top_opportunities"):
                change_parts.append(
                    "New Top Opps: " + ", ".join(snap_summary["new_top_opportunities"][:4])
                )
            if snap_summary.get("biggest_gainers"):
                change_parts.append(
                    "Biggest gainers: " + ", ".join(snap_summary["biggest_gainers"])
                )
            if snap_summary.get("biggest_drops"):
                change_parts.append(
                    "Biggest drops: " + ", ".join(snap_summary["biggest_drops"])
                )
            if snap_summary.get("new_high_dilution"):
                change_parts.append(
                    "New High Dilution: " + ", ".join(snap_summary["new_high_dilution"][:3])
                )
            if change_parts:
                prev_ts = snap_summary.get("previous_timestamp", "previous scan")
                st.info(
                    f"Changes since `{prev_ts}`: " + " · ".join(change_parts),
                    icon=":material/history:",
                )

        # ── Configurable in-app alert banner (persisted per portfolio) ──
        saved_rules = pm.get_alert_rules(portfolio_name)
        with st.expander(
            ":material/notifications_active: Smart buying alerts (customize & save thresholds)",
            expanded=False,
        ):
            ac1, ac2, ac3, ac4 = st.columns(4)
            alert_min_score = ac1.number_input(
                "Min Buy Score",
                min_value=0,
                max_value=100,
                value=int(saved_rules.get("min_buy_score", 75)),
                step=5,
                key=f"alert_score_{portfolio_name}",
            )
            alert_max_rsi = ac2.number_input(
                "Max Oversold RSI",
                min_value=10.0,
                max_value=60.0,
                value=float(saved_rules.get("max_rsi", 35.0)),
                step=5.0,
                key=f"alert_rsi_{portfolio_name}",
            )
            alert_lag = ac3.number_input(
                "Max vs Metal 3M (%)",
                min_value=-50.0,
                max_value=0.0,
                value=float(saved_rules.get("max_vs_metal_3m", -8.0)),
                step=1.0,
                key=f"alert_lag_{portfolio_name}",
            )
            alert_safe_only = ac4.toggle(
                "Exclude High Dilution",
                value=bool(saved_rules.get("require_low_dilution", True)),
                key=f"alert_safe_{portfolio_name}",
            )
            active_rules = {
                "min_buy_score": int(alert_min_score),
                "max_rsi": float(alert_max_rsi),
                "max_vs_metal_3m": float(alert_lag),
                "require_low_dilution": bool(alert_safe_only),
                "alert_insider_buying": True,
            }
            if st.button(
                ":material/save: Save alert rules",
                key=f"save_alert_rules_{portfolio_name}",
            ):
                pm.save_alert_rules(portfolio_name, active_rules)
                st.success("Alert thresholds saved for this portfolio.")
            triggered = evaluate_alerts(success_df, rules=active_rules)
            if triggered:
                st.success(f"{len(triggered)} alert(s) triggered!")
                st.dataframe(pd.DataFrame(triggered), width="stretch", hide_index=True)
            else:
                st.caption("No stocks currently trigger these alert rules.")

        display_cols = [
            "Company",
            "Yahoo Symbol",
            "Conviction",
            "Conviction Score",
            "Core Criteria Hit",
            "Conviction Reasons",
            "Business Model",
            "Mining Lifecycle",
            "Lassonde 2.0 Stage",
            "Lassonde Trajectory",
            "Lassonde Action",
            "Commodity",
            "Jurisdiction Tier",
            "Jurisdiction",
            "Buy Score",
            "Δ Score",
            "Δ Price (%)",
            "Score Change",
            "Buy Target",
            "In Buy Zone",
            "Snowflake Score",
            "Opportunity Rating",
            "Target Upside (%)",
            "EV/EBITDA",
            "FCF Yield (%)",
            "Metal Beta (90d)",
            "vs Metal 3M (%)",
            "Metal Divergence",
            "Share Dilution 1Y (%)",
            "Burn Trend",
            "Insider Signal",
            "Cash Runway (Mos)",
            "Dilution Risk",
            "Net Cash Backing (%)",
            "Recommendation",
            "Price",
            "Currency",
            "Price (EUR)",
            "SMA200",
            "SMA50",
            "ATR (%)",
            "vs SMA50 (%)",
            "vs SMA200 (%)",
            "RSI",
            "P/E (KGV)",
            "Trend",
            "Valuation",
            "ATH/ATL",
            "52W High (%)",
            "52W Low (%)",
            "D/E Ratio",
            "Revenue Growth (%)",
            "Profit Margin (%)",
            "Beta",
            "Sector",
        ]
        optional_cols = ["Dividend Yield (%)", "Market Cap", "Target Price"]
        display_cols += [c for c in optional_cols if c in success_df.columns]
        existing_cols = [c for c in display_cols if c in success_df.columns]

        # ── Interactive Filter Controls ──
        view_df = success_df.copy()
        has_lifecycle = "Mining Lifecycle" in success_df.columns
        has_commodity = "Commodity" in success_df.columns
        has_dilution = "Dilution Risk" in success_df.columns
        has_model = "Business Model" in success_df.columns

        if (
            has_lifecycle
            or has_commodity
            or has_dilution
            or has_model
            or "Sector" in success_df.columns
        ):
            with st.expander(
                ":material/filter_list: Filter options (Mining lifecycle, commodity, dilution & sector)",
                expanded=False,
            ):
                f1, f2, f3, f4 = st.columns(4)

                if has_lifecycle:
                    avail_lifecycles = sorted(
                        [
                            m
                            for m in success_df["Mining Lifecycle"].unique()
                            if m and m != "N/A"
                        ]
                    )
                    if avail_lifecycles:
                        selected_lifecycles = f1.multiselect(
                            "Mining lifecycle:",
                            options=avail_lifecycles,
                            default=avail_lifecycles,
                            help="Filter by Lassonde curve stage: Junior Explorer, Developer, Producer, Royalty & Streaming",
                        )
                        if selected_lifecycles:
                            view_df = view_df[
                                view_df["Mining Lifecycle"].isin(selected_lifecycles)
                                | (view_df["Mining Lifecycle"] == "N/A")
                            ]

                if has_commodity:
                    avail_commodities = sorted(
                        [
                            c
                            for c in success_df["Commodity"].unique()
                            if c and c not in ("N/A", "Non-Resource")
                        ]
                    )
                    if avail_commodities:
                        selected_commodities = f2.multiselect(
                            "Commodity / Mineral:",
                            options=avail_commodities,
                            default=avail_commodities,
                            help="Filter by primary resource: Gold, Silver, Copper, Uranium, Lithium, etc.",
                        )
                        if selected_commodities:
                            view_df = view_df[
                                view_df["Commodity"].isin(selected_commodities)
                                | (view_df["Commodity"].isin(["N/A", "Non-Resource"]))
                            ]

                if has_dilution:
                    avail_dilution = sorted(
                        [
                            d
                            for d in success_df["Dilution Risk"].unique()
                            if d and d != "N/A"
                        ]
                    )
                    if avail_dilution:
                        selected_dilution = f3.multiselect(
                            "Dilution risk:",
                            options=avail_dilution,
                            default=avail_dilution,
                            help="Filter by cash runway risk: High (< 12 mos), Moderate (12–36 mos), Low (> 36 mos)",
                        )
                        if selected_dilution:
                            view_df = view_df[
                                view_df["Dilution Risk"].isin(selected_dilution)
                                | (view_df["Dilution Risk"] == "N/A")
                            ]

                if has_model:
                    avail_models = sorted(
                        [
                            m
                            for m in success_df["Business Model"].unique()
                            if m and m != "N/A"
                        ]
                    )
                    if avail_models:
                        selected_models = f4.multiselect(
                            "Business model:",
                            options=avail_models,
                            default=avail_models,
                            help="Filter between Royalty & Streaming, Operating Miner, and Operating Company",
                        )
                        if selected_models:
                            view_df = view_df[
                                view_df["Business Model"].isin(selected_models)
                                | (view_df["Business Model"] == "N/A")
                            ]

                if "Jurisdiction Tier" in success_df.columns:
                    avail_jur = sorted(
                        [
                            j
                            for j in success_df["Jurisdiction Tier"].unique()
                            if j and j != "N/A"
                        ]
                    )
                    if avail_jur:
                        selected_jur = st.multiselect(
                            "Jurisdiction tier:",
                            options=avail_jur,
                            default=avail_jur,
                            help="Filter by mining operating jurisdiction risk tier",
                        )
                        if selected_jur:
                            view_df = view_df[
                                view_df["Jurisdiction Tier"].isin(selected_jur)
                                | (view_df["Jurisdiction Tier"] == "N/A")
                            ]

        # ── Smart Buying Opportunities Filter ──
        has_score = "Buy Score" in view_df.columns
        if has_score:
            score_series = pd.to_numeric(view_df["Buy Score"], errors="coerce").fillna(
                0
            )
            is_opp = (score_series >= 60) | (
                view_df["Valuation"]
                .astype(str)
                .str.contains("Cheap", case=False, na=False)
                & (view_df.get("Opportunity Rating", "") != "Value Trap Risk")
            )
        else:
            is_opp = (
                view_df["Valuation"]
                .astype(str)
                .str.contains("Cheap", case=False, na=False)
            )

        recommended_df = view_df[is_opp].copy()

        if not recommended_df.empty:
            if has_score:
                recommended_df = recommended_df.sort_values(
                    by="Buy Score", ascending=False, na_position="last"
                )
            elif "P/E (KGV)" in recommended_df.columns:
                recommended_df["kvg_group"] = recommended_df["P/E (KGV)"].apply(
                    lambda x: 1 if pd.notna(x) and x <= 0 else 0
                )
                recommended_df = recommended_df.sort_values(
                    by=["kvg_group", "P/E (KGV)"], ascending=[True, True]
                ).drop(columns=["kvg_group"])

            st.subheader(":material/local_fire_department: Buying opportunities")
            st.caption(
                "Ranked by **composite buy score (0–100)** incorporating valuation, trend momentum, balance sheet health, and analyst target upside."
            )

            # Strategy view selection
            opp_views = [
                "All opportunities",
                "Top confluence (Score ≥ 75)",
                "Metal laggards (Catch-up)",
                "Insider net buying",
                "Low-dilution juniors",
                "High upside (> 20%)",
                "Value bargains (P/E < 15)",
            ]
            if (
                "Conviction" in view_df.columns
                and (view_df["Conviction"] == "High Conviction").any()
            ):
                opp_views.insert(1, "High conviction (3/4)")
            if (
                "Conviction" in view_df.columns
                and (view_df["Conviction"] == "SCREAMING BUY").any()
            ):
                opp_views.insert(0, ":material/local_fire_department: Screaming buys")
            if (
                "In Buy Zone" in view_df.columns
                and (view_df["In Buy Zone"] == "BUY ZONE").any()
            ):
                opp_views.insert(1, "In Buy Zone")
            if (
                "Opportunity Rating" in view_df.columns
                and (view_df["Opportunity Rating"] == "Value Trap Risk").any()
            ):
                opp_views.append(":material/warning: Value trap warnings")

            selected_opp_view = st.pills(
                "Filter opportunities:",
                options=opp_views,
                default=(
                    ":material/local_fire_department: Screaming buys"
                    if ":material/local_fire_department: Screaming buys" in opp_views
                    else "All opportunities"
                ),
                label_visibility="collapsed",
            )

            display_rec_df = recommended_df.copy()
            if (
                selected_opp_view == ":material/local_fire_department: Screaming buys"
                and "Conviction" in view_df.columns
            ):
                display_rec_df = view_df[
                    view_df["Conviction"] == "SCREAMING BUY"
                ].copy()
                if "Conviction Score" in display_rec_df.columns:
                    display_rec_df = display_rec_df.sort_values(
                        by="Conviction Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "High conviction (3/4)"
                and "Conviction" in view_df.columns
            ):
                display_rec_df = view_df[
                    view_df["Conviction"] == "High Conviction"
                ].copy()
                if "Conviction Score" in display_rec_df.columns:
                    display_rec_df = display_rec_df.sort_values(
                        by="Conviction Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "Top confluence (Score ≥ 75)"
                and "Buy Score" in display_rec_df.columns
            ):
                display_rec_df = display_rec_df[
                    pd.to_numeric(display_rec_df["Buy Score"], errors="coerce") >= 75
                ]
            elif (
                selected_opp_view == "Metal laggards (Catch-up)"
                and "Metal Divergence" in view_df.columns
            ):
                display_rec_df = view_df[
                    view_df["Metal Divergence"] == "Lagging Metal (Setup)"
                ].copy()
                if has_score:
                    display_rec_df = display_rec_df.sort_values(
                        by="Buy Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "Insider net buying"
                and "Insider Signal" in view_df.columns
            ):
                display_rec_df = view_df[
                    view_df["Insider Signal"].isin(["Strong Buying", "Net Buying"])
                ].copy()
                if has_score:
                    display_rec_df = display_rec_df.sort_values(
                        by="Buy Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "Low-dilution juniors"
                and "Mining Lifecycle" in view_df.columns
            ):
                display_rec_df = view_df[
                    view_df["Mining Lifecycle"].isin(["Junior Explorer", "Developer"])
                    & ~view_df["Dilution Risk"]
                    .astype(str)
                    .str.startswith("High")
                ].copy()
                if has_score:
                    display_rec_df = display_rec_df.sort_values(
                        by="Buy Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "In Buy Zone"
                and "In Buy Zone" in view_df.columns
            ):
                display_rec_df = view_df[view_df["In Buy Zone"] == "BUY ZONE"].copy()
                if has_score:
                    display_rec_df = display_rec_df.sort_values(
                        by="Buy Score", ascending=False, na_position="last"
                    )
            elif (
                selected_opp_view == "High upside (> 20%)"
                and "Target Upside (%)" in display_rec_df.columns
            ):
                display_rec_df = display_rec_df[
                    pd.to_numeric(display_rec_df["Target Upside (%)"], errors="coerce")
                    >= 20.0
                ]
            elif (
                selected_opp_view == "Value bargains (P/E < 15)"
                and "P/E (KGV)" in display_rec_df.columns
            ):
                pe_nums = pd.to_numeric(display_rec_df["P/E (KGV)"], errors="coerce")
                display_rec_df = display_rec_df[(pe_nums > 0) & (pe_nums <= 15.0)]
            elif selected_opp_view == ":material/warning: Value trap warnings":
                display_rec_df = view_df[
                    view_df["Opportunity Rating"] == "Value Trap Risk"
                ].copy()

            if not display_rec_df.empty:
                rec_styled = style_dataframe(display_rec_df[existing_cols])
                st.dataframe(
                    rec_styled,
                    column_config=get_column_config(display_rec_df[existing_cols]),
                    width="stretch",
                    hide_index=True,
                )

                # Opportunity Dossier / Deep Dive expander
                if (
                    "Key Strengths" in display_rec_df.columns
                    or "Key Risks" in display_rec_df.columns
                ):
                    with st.expander(
                        ":material/insights: Opportunity dossiers & risk analysis",
                        expanded=False,
                    ):
                        for _, row in display_rec_df.head(6).iterrows():
                            company_label = f"**{row.get('Company')}** (`{row.get('Yahoo Symbol')}`)"
                            rating_label = row.get("Opportunity Rating", "N/A")
                            score_val = row.get("Buy Score", "N/A")

                            with st.container(border=True):
                                col_info, col_radar = st.columns(
                                    [1.7, 1.1], vertical_alignment="center"
                                )
                                with col_info:
                                    sf_score = row.get("Snowflake Score")
                                    sf_badge = (
                                        f" · Snowflake: **{sf_score}/30**"
                                        if pd.notna(sf_score)
                                        else ""
                                    )
                                    st.markdown(
                                        f"#### {company_label} · Score: **{score_val}/100** ({rating_label}){sf_badge}"
                                    )

                                    render_resource_badges_and_metrics(
                                        row.to_dict()
                                        if hasattr(row, "to_dict")
                                        else dict(row)
                                    )

                                    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
                                    price_formatted = format_2_decimals(
                                        row.get("Price")
                                    )
                                    col_m1.metric(
                                        "Current price",
                                        f"{price_formatted} {row.get('Currency', '')}".strip(),
                                    )
                                    upside_raw = row.get("Target Upside (%)")
                                    upside_formatted = (
                                        format_target_upside(upside_raw)
                                        if pd.notna(upside_raw)
                                        and upside_raw not in ("N/A", "")
                                        else "-"
                                    )
                                    col_m2.metric(
                                        "Target upside",
                                        upside_formatted,
                                        delta=upside_formatted
                                        if upside_formatted != "-"
                                        else None,
                                    )
                                    col_m3.metric(
                                        "Valuation", str(row.get("Valuation", "N/A"))
                                    )
                                    col_m4.metric("Trend", str(row.get("Trend", "N/A")))

                                    strengths_text = str(
                                        row.get("Key Strengths", "")
                                    ).strip()
                                    risks_text = str(row.get("Key Risks", "")).strip()

                                    d_col1, d_col2 = st.columns(2)
                                    with d_col1:
                                        st.markdown(
                                            "**:material/check_circle: Bullish catalysts & strengths:**"
                                        )
                                        if strengths_text:
                                            for item in strengths_text.split("; "):
                                                if item:
                                                    st.markdown(f"- {item}")
                                        else:
                                            st.caption("None flagged.")
                                    with d_col2:
                                        st.markdown(
                                            "**:material/warning: Risk factors & headwinds:**"
                                        )
                                        if risks_text:
                                            for item in risks_text.split("; "):
                                                if item:
                                                    st.markdown(f"- {item}")
                                        else:
                                            st.caption("No major red flags identified.")

                                with col_radar:
                                    sf_details = row.get("Snowflake Details")
                                    if isinstance(sf_details, dict) and sf_details:
                                        radar_fig = build_snowflake_radar(
                                            sf_details, row.get("Company", "")
                                        )
                                        if radar_fig:
                                            st.plotly_chart(radar_fig, width="stretch")
                                            st.caption(
                                                f"**Snowflake: {sf_details.get('Total', 'N/A')}/30** · "
                                                f"V:{sf_details.get('Value', 0)}/6 "
                                                f"F:{sf_details.get('Future', 0)}/6 "
                                                f"P:{sf_details.get('Past', 0)}/6 "
                                                f"H:{sf_details.get('Health', 0)}/6 "
                                                f"D:{sf_details.get('Dividend', 0)}/6"
                                            )
            else:
                st.info(
                    f"No stocks currently match the filter: **{selected_opp_view}**."
                )

        st.subheader(":material/table_chart: Full Portfolio Analysis")
        show_opp_map = st.toggle(
            ":material/scatter_plot: Show opportunity map (Buy Score vs. metal spread)",
            value=False,
            key=f"show_opp_map_{portfolio_name}",
        )
        if show_opp_map:
            scatter_fig = build_opportunity_scatter(view_df)
            if scatter_fig:
                st.plotly_chart(
                    scatter_fig,
                    width="stretch",
                    alt="Opportunity map plotting Buy Score against 3-month metal performance spread",
                )
            else:
                st.info(
                    "Not enough resource metal-relative data to plot the opportunity map."
                )

        if (
            "Mining Lifecycle" in view_df.columns
            and not view_df[
                ~view_df["Mining Lifecycle"].isin(["N/A", "Non-Mining"])
            ].empty
        ):
            macro_snapshot = st.session_state.get("last_macro_data")
            regime_info = (
                macro_snapshot.get("lassonde_regime")
                if isinstance(macro_snapshot, dict)
                and macro_snapshot.get("lassonde_regime")
                else detect_lassonde_market_regime(macro_snapshot)
            )
            with st.expander(
                ":material/show_chart: Lassonde Curve 2.0 — market regime, Valley of Death & post-production trajectories",
                expanded=True,
            ):
                lc_ctrl1, lc_ctrl2, lc_ctrl3 = st.columns(
                    [1.6, 1.0, 1.2], vertical_alignment="bottom"
                )
                auto_mode = regime_info.get("curve_mode", "Classic")
                selected_mode_opt = lc_ctrl1.segmented_control(
                    "Curve valuation regime",
                    options=[f"Auto ({auto_mode})", "Bull Market", "Classic"],
                    default=f"Auto ({auto_mode})",
                    key=f"lassonde2_mode_{portfolio_name}",
                )
                active_mode = (
                    auto_mode
                    if not selected_mode_opt or selected_mode_opt.startswith("Auto")
                    else selected_mode_opt
                )
                show_ref_curve = lc_ctrl2.toggle(
                    "Compare Classic vs. Bull",
                    value=True,
                    key=f"lassonde2_cmp_{portfolio_name}",
                )
                lc_ctrl3.metric(
                    f"Detected regime ({regime_info.get('score', 0)}/{regime_info.get('max_score', 5)})",
                    str(regime_info.get("regime", "Classic (Bear/Neutral)")),
                    border=True,
                )

                # Re-compute Lassonde 2.0 coordinates dynamically for the selected curve mode
                view_df_l2 = annotate_lassonde_curve_2(view_df, regime=active_mode)
                # Keep table & dossiers synced with the active regime
                for col in [
                    "Lassonde 2.0 Stage",
                    "Lassonde Trajectory",
                    "Lassonde X",
                    "Lassonde Y",
                    "Lassonde Action",
                ]:
                    if col in view_df_l2.columns:
                        view_df[col] = view_df_l2[col]

                drivers = regime_info.get("drivers") or []
                drivers_txt = " · ".join(drivers) if drivers else "No bullish macro triggers"
                st.caption(
                    f"{regime_info.get('description', '')} **Macro drivers:** {drivers_txt} · "
                    "Framework inspired by Allan Barry Laboucan (*Lassonde Curve 2.0*)."
                )

                l2_fig = build_lassonde_curve_2_chart(
                    view_df_l2,
                    active_mode=active_mode,
                    show_comparison=show_ref_curve,
                )
                if l2_fig:
                    st.plotly_chart(
                        l2_fig,
                        width="stretch",
                        alt=(
                            f"Lassonde Curve 2.0 ({active_mode} regime) showing Classic vs. Bull curves, "
                            "Valley of Death window, three post-production trajectories, and portfolio tickers"
                        ),
                    )

                # Stage & post-production trajectory summary counts
                res_l2 = view_df_l2[
                    ~view_df_l2["Lassonde 2.0 Stage"].isin(["N/A", ""])
                ]
                if not res_l2.empty:
                    sk1, sk2, sk3, sk4, sk5 = st.columns(5)
                    sk1.metric(
                        "Discovery / Pre-Disc",
                        int(
                            res_l2["Lassonde 2.0 Stage"]
                            .isin(["Pre-Discovery", "Discovery"])
                            .sum()
                        ),
                        border=True,
                    )
                    sk2.metric(
                        "Valley of Death",
                        int((res_l2["Lassonde 2.0 Stage"] == "Valley of Death").sum()),
                        border=True,
                    )
                    sk3.metric(
                        "Late Dev Re-Rating",
                        int(
                            (
                                res_l2["Lassonde 2.0 Stage"]
                                == "Late Dev / Re-Rating"
                            ).sum()
                        ),
                        border=True,
                    )
                    sk4.metric(
                        "T1 Growth / Royalty",
                        int(
                            (
                                res_l2["Lassonde Trajectory"] == "T1: Sustained Growth"
                            ).sum()
                        ),
                        border=True,
                    )
                    sk5.metric(
                        "T2 Plateau / T3 Decline",
                        int(
                            res_l2["Lassonde Trajectory"]
                            .isin(["T2: Plateau", "T3: Peak & Decline"])
                            .sum()
                        ),
                        border=True,
                    )

        if (
            "Mining Lifecycle" in view_df.columns
            and "Commodity" in view_df.columns
            and not view_df[
                ~view_df["Mining Lifecycle"].isin(["N/A", "Non-Mining"])
            ].empty
        ):
            with st.expander(
                ":material/pie_chart: Resource portfolio exposure & risk (Lassonde stage & commodity mix)",
                expanded=False,
            ):
                portfolio_tickers_exp = pm.load_portfolio(portfolio_name).get(
                    "tickers", []
                )
                risk_stats = calculate_portfolio_risk_metrics(
                    view_df, portfolio_tickers_exp
                )
                mode_lbl = (
                    "EUR value-weighted"
                    if risk_stats["weighted"]
                    else "Ticker-count equal weight (add shares in Build portfolio for EUR weighting)"
                )
                st.caption(f"Exposure basis: **{mode_lbl}**")
                rk1, rk2, rk3 = st.columns(3)
                rk1.metric(
                    "Blended metal beta (90d)",
                    f"{risk_stats['blended_metal_beta']:.2f}"
                    if risk_stats["blended_metal_beta"] is not None
                    else "N/A",
                )
                rk2.metric(
                    "Avg / weighted ATR (%)",
                    f"{risk_stats['weighted_atr_pct']:.1f}%"
                    if risk_stats["weighted_atr_pct"] is not None
                    else "N/A",
                )
                rk3.metric(
                    "Tracked EUR value",
                    f"€{risk_stats['total_value_eur']:,.2f}"
                    if risk_stats["weighted"]
                    else "Watchlist only",
                )
                exp1, exp2 = st.columns(2)
                lc_df = risk_stats["lifecycle_exposure"]
                comm_df = risk_stats["commodity_exposure"]
                with exp1:
                    st.caption("Lassonde curve stages")
                    if not lc_df.empty:
                        st.bar_chart(
                            lc_df,
                            x="Mining Lifecycle",
                            y="Value",
                            horizontal=True,
                            alt="Mining lifecycle stage distribution",
                        )
                with exp2:
                    st.caption("Primary commodity exposure")
                    if not comm_df.empty:
                        st.bar_chart(
                            comm_df,
                            x="Commodity",
                            y="Value",
                            horizontal=True,
                            alt="Commodity exposure distribution",
                        )

        styled = style_dataframe(view_df[existing_cols])
        st.dataframe(
            styled,
            column_config=get_column_config(view_df[existing_cols]),
            width="stretch",
            hide_index=True,
        )

        # ── Capital Allocation & Deploy Planner ──
        with st.expander(
            ":material/savings: Capital allocation & deploy planner (EUR)",
            expanded=False,
        ):
            deploy_col, _ = st.columns([1.5, 3.5])
            deploy_eur = deploy_col.number_input(
                "Capital to deploy (EUR)",
                min_value=0.0,
                value=1000.0,
                step=250.0,
                key=f"deploy_eur_{portfolio_name}",
            )
            portfolio_tickers = pm.load_portfolio(portfolio_name).get("tickers", [])
            alloc_df, alloc_summary = calculate_capital_allocation_plan(
                success_df, portfolio_tickers, deploy_amount_eur=deploy_eur
            )
            if not alloc_df.empty:
                if alloc_summary["total_value_eur"] > 0:
                    s1, s2, s3 = st.columns(3)
                    s1.metric(
                        "Portfolio value",
                        f"€{alloc_summary['total_value_eur']:,.2f}",
                    )
                    s2.metric(
                        "Cost basis",
                        f"€{alloc_summary['total_cost_eur']:,.2f}"
                        if alloc_summary["total_cost_eur"] > 0
                        else "N/A",
                    )
                    pnl_e = alloc_summary["total_pnl_eur"]
                    pnl_p = alloc_summary["total_pnl_pct"]
                    s3.metric(
                        "Unrealized P&L",
                        f"€{pnl_e:,.2f}" if alloc_summary["total_cost_eur"] > 0 else "N/A",
                        delta=f"{pnl_p:+.1f}%"
                        if alloc_summary["total_cost_eur"] > 0
                        else None,
                    )
                else:
                    st.caption(
                        "Tip: Add shares & target weights in **Build portfolio** to track P&L and weight drift. "
                        "Allocation below currently ranks top low-dilution opportunities."
                    )

                alloc_cfg = {
                    "Price (EUR)": st.column_config.NumberColumn(format="€%.2f"),
                    "Shares": st.column_config.NumberColumn(format="%.2f"),
                    "Value (EUR)": st.column_config.NumberColumn(format="€%.2f"),
                    "Cost (EUR)": st.column_config.NumberColumn(format="€%.2f"),
                    "P&L (EUR)": st.column_config.NumberColumn(format="€%.2f"),
                    "P&L (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Weight (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Target (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Drift (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "Deploy (EUR)": st.column_config.NumberColumn(format="€%.2f"),
                    "Est. Shares": st.column_config.NumberColumn(format="%.2f"),
                    "Buy Score": st.column_config.NumberColumn(format="%.0f"),
                }
                st.dataframe(
                    alloc_df,
                    column_config=alloc_cfg,
                    width="stretch",
                    hide_index=True,
                )

        # ── Download buttons ──
        dl1, dl2, _ = st.columns([1, 1, 4])
        csv_data = success_df[existing_cols].to_csv(index=False).encode("utf-8")
        dl1.download_button(
            ":material/download: CSV",
            data=csv_data,
            file_name=f"{portfolio_name}_analysis.csv",
            mime="text/csv",
            width="stretch",
        )

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            success_df[existing_cols].to_excel(
                writer, index=False, sheet_name="Analysis"
            )
            if not recommended_df.empty:
                recommended_df[existing_cols].to_excel(
                    writer, index=False, sheet_name="Recommended Buys"
                )
        dl2.download_button(
            ":material/download: Excel",
            data=buffer.getvalue(),
            file_name=f"{portfolio_name}_analysis.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )

    if not failed_df.empty:
        with st.expander(f":material/warning: {len(failed_df)} tickers with errors"):
            st.dataframe(
                failed_df[["Original Ticker", "Yahoo Symbol", "Company", "Status"]],
                width="stretch",
                hide_index=True,
            )
            if st.button(
                ":material/refresh: Retry failed tickers only",
                key=f"retry_failed_{portfolio_name}",
            ):
                retry_tuples = [
                    (r["Original Ticker"], r["Yahoo Symbol"])
                    for _, r in failed_df.iterrows()
                ]
                with st.spinner(f"Retrying {len(retry_tuples)} failed ticker(s)..."):
                    retry_df = analyze_tickers(retry_tuples)
                if not retry_df.empty:
                    existing_all = st.session_state.analysis_results
                    if existing_all is not None and not existing_all.empty:
                        retry_syms = set(retry_df["Yahoo Symbol"])
                        kept = existing_all[
                            ~existing_all["Yahoo Symbol"].isin(retry_syms)
                        ]
                        merged = pd.concat([kept, retry_df], ignore_index=True)
                        merged = annotate_buy_targets(
                            merged, pm.load_portfolio(portfolio_name).get("tickers", [])
                        )
                        st.session_state.analysis_results = merged
                        sm.save_snapshot(portfolio_name, merged)
                    st.rerun()


# ── Tab: Charts ───────────────────────────────────────────────────────────────


@st.fragment
def render_charts_tab():
    if not st.session_state.current_portfolio:
        st.info("Create a portfolio first.")
        return

    tickers = get_current_tickers()
    if not tickers:
        st.info("Add stocks to your portfolio in the **Build Portfolio** tab.")
        return

    df = st.session_state.analysis_results
    options = {
        f"{t.get('display_name') or t['yahoo']} ({t['yahoo']})": t["yahoo"]
        for t in tickers
    }

    c1, c2, c3 = st.columns([2.6, 2.0, 1.4], vertical_alignment="bottom")
    selected_label = c1.selectbox("Select stock", list(options.keys()))
    period = c2.segmented_control(
        "Period",
        ["6mo", "1y", "2y", "5y", "max"],
        default="1y",
        selection_mode="single",
    )
    if not period:
        period = "1y"
    compare_metal = c3.toggle(
        "Compare vs. metal",
        value=False,
        key="chart_compare_metal",
        help="Overlay normalized performance against the primary commodity benchmark (Gold/Silver/Platinum/Copper)",
    )

    yahoo_symbol = options[selected_label]
    company_name = selected_label.split("(")[0].strip()

    # Show current metrics & Snowflake if available (or fetch single ticker)
    r = None
    if df is not None and not df.empty and "Yahoo Symbol" in df.columns:
        row = df[df["Yahoo Symbol"] == yahoo_symbol]
        if not row.empty:
            r = row.iloc[0].to_dict()

    if r is None:
        with st.spinner(f"Loading {company_name} fundamentals..."):
            r = get_single_ticker_metrics_cached(yahoo_symbol)

    if r and r.get("Status") == "OK":
        with st.container(border=True):
            col_kpis, col_radar = st.columns([1.7, 1.1], vertical_alignment="center")
            with col_kpis:
                render_resource_badges_and_metrics(r)
                m1, m2, m3, m4 = st.columns(4)
                price_val = format_2_decimals(r.get("Price"))
                curr = r.get("Currency", "")
                m1.metric("Current price", f"{price_val} {curr}".strip())
                m2.metric("RSI (14)", format_2_decimals(r.get("RSI")))
                m3.metric("P/E (KGV)", format_2_decimals(r.get("P/E (KGV)")))
                m4.metric("Trend", str(r.get("Trend", "N/A")))

                m5, m6, m7, m8 = st.columns(4)
                buy_score = r.get("Buy Score")
                m5.metric(
                    "Buy score",
                    f"{format_2_decimals(buy_score)}" if pd.notna(buy_score) else "N/A",
                )
                upside_raw = r.get("Target Upside (%)")
                upside_str = (
                    format_target_upside(upside_raw) if pd.notna(upside_raw) else "-"
                )
                m6.metric(
                    "Target upside",
                    upside_str,
                    delta=upside_str if upside_str != "-" else None,
                )
                w52_h = format_2_decimals(r.get("52W High (%)"))
                m7.metric("52W high", f"{w52_h}%" if w52_h != "N/A" else "N/A")
                w52_l = format_2_decimals(r.get("52W Low (%)"))
                m8.metric("52W low", f"{w52_l}%" if w52_l != "N/A" else "N/A")

            with col_radar:
                sf_details = r.get("Snowflake Details")
                if isinstance(sf_details, dict) and sf_details:
                    radar_fig = build_snowflake_radar(sf_details, company_name)
                    if radar_fig:
                        st.plotly_chart(radar_fig, width="stretch")
                        st.caption(
                            f"**Snowflake: {sf_details.get('Total', 'N/A')}/30** · "
                            f"V:{sf_details.get('Value', 0)}/6 "
                            f"F:{sf_details.get('Future', 0)}/6 "
                            f"P:{sf_details.get('Past', 0)}/6 "
                            f"H:{sf_details.get('Health', 0)}/6 "
                            f"D:{sf_details.get('Dividend', 0)}/6"
                        )

    with st.spinner("Loading chart..."):
        fig = build_price_chart(yahoo_symbol, company_name, period)

    if fig:
        st.plotly_chart(fig, width="stretch")
    else:
        st.error(f"Could not load chart data for {yahoo_symbol}.")

    if compare_metal:
        commodity = r.get("Commodity", "Gold") if isinstance(r, dict) else "Gold"
        benchmark_sym = COMMODITY_BENCHMARK_MAP.get(str(commodity), "GC=F")
        with st.spinner(f"Comparing {yahoo_symbol} vs. {benchmark_sym}..."):
            comp_fig = build_metal_comparison_chart(
                yahoo_symbol, company_name, benchmark_sym, period
            )
        if comp_fig:
            st.plotly_chart(comp_fig, width="stretch")
        else:
            st.info(
                f"Not enough overlapping data to compare {yahoo_symbol} with {benchmark_sym}."
            )

    # Multi-stock peer comparison
    peer_candidates = [sym for sym in options.values() if sym != yahoo_symbol]
    if peer_candidates:
        with st.container(border=True):
            p1, p2 = st.columns([3, 1.5], vertical_alignment="bottom")
            selected_peers = p1.multiselect(
                "Compare peers (indexed Base = 100)",
                options=peer_candidates,
                default=[],
                max_selections=4,
                key="chart_peer_multiselect",
            )
            peer_bench = p2.selectbox(
                "Overlay metal benchmark",
                options=["None", "GC=F", "SI=F", "PL=F", "HG=F"],
                index=1,
                key="chart_peer_benchmark",
            )
            if selected_peers:
                bench_arg = None if peer_bench == "None" else peer_bench
                with st.spinner("Building peer comparison..."):
                    peer_fig = build_peer_comparison_chart(
                        [yahoo_symbol, *selected_peers],
                        period=period,
                        benchmark_symbol=bench_arg,
                    )
                if peer_fig:
                    st.plotly_chart(
                        peer_fig,
                        width="stretch",
                        alt="Indexed peer comparison chart",
                    )
                else:
                    st.info("Insufficient overlapping price history for selected peers.")

                corr_histories = {}
                corr_syms = [yahoo_symbol, *selected_peers]
                if bench_arg:
                    corr_syms.append(bench_arg)
                for c_sym in dict.fromkeys(corr_syms):
                    h = get_price_history_cached(c_sym, period)
                    if not h.empty:
                        corr_histories[c_sym] = h
                corr_df = calculate_correlation_matrix(corr_histories, lookback_days=90)
                corr_fig = build_correlation_heatmap(corr_df)
                if corr_fig:
                    st.plotly_chart(
                        corr_fig,
                        width="stretch",
                        alt="90-day return correlation heatmap",
                    )

    # Catalysts: upcoming earnings/ex-dividend dates & tagged news headlines
    with st.expander(
        f":material/newspaper: Catalysts & recent news for {yahoo_symbol}",
        expanded=False,
    ):
        primary_sym = r.get("Primary Symbol") if isinstance(r, dict) else None
        cats = get_ticker_catalysts_cached(yahoo_symbol, primary_symbol=primary_sym)
        cal = cats.get("calendar") or {}
        if cal:
            cc_cols = st.columns(len(cal))
            for col, (k, v) in zip(cc_cols, cal.items()):
                col.metric(k, v)
        news_list = cats.get("news") or []
        if news_list:
            for item in news_list:
                tag_str = " ".join(f"`{t}`" for t in item.get("tags", []))
                date_str = item.get("date") or ""
                pub_str = item.get("publisher") or ""
                meta = " · ".join(x for x in (date_str, pub_str) if x)
                link = item.get("link")
                title_md = f"[{item['title']}]({link})" if link else f"**{item['title']}**"
                st.markdown(f"- {title_md} {tag_str}  \n  *{meta}*")
        else:
            st.caption("No recent headlines available for this listing.")

    # Historical Buy Score trend from saved snapshots
    score_hist_df = sm.get_symbol_score_history(
        st.session_state.current_portfolio, yahoo_symbol
    )
    if len(score_hist_df) >= 2:
        with st.container(border=True):
            st.caption(
                f"Historical Buy Score trend for **{yahoo_symbol}** ({len(score_hist_df)} snapshots)"
            )
            st.line_chart(
                score_hist_df,
                x="Timestamp",
                y="Buy Score",
                alt="Historical Buy Score trend",
            )


# ── Tab: AI Analyst ───────────────────────────────────────────────────────────


def _safe_secret(name: str) -> str:
    """Read optional secret from st.secrets without crashing if secrets.toml is absent."""
    try:
        from streamlit.errors import StreamlitAPIException

        try:
            return str(st.secrets.get(name, "") or "")
        except (StreamlitAPIException, FileNotFoundError, KeyError, AttributeError, OSError):
            return ""
    except ImportError:
        return ""


@st.fragment
def render_ai_analyst_tab():
    """Interactive AI portfolio analyst (free Local Copilot by default, optional Gemini/local LLM)."""
    st.subheader(":material/smart_toy: AI portfolio analyst")
    st.caption(
        "Runs **free & offline** via the built-in Local Portfolio Copilot by default, "
        "or connects to **Google Gemini** (`GEMINI_API_KEY`) / a local OpenAI-compatible endpoint (`LLM_BASE_URL`)."
    )

    with st.expander(":material/tune: Optional Gemini / local LLM settings", expanded=False):
        c1, c2 = st.columns(2)
        custom_key = c1.text_input(
            "Gemini API key (optional, free tier)",
            value="",
            type="password",
            key="ai_gemini_key",
            help="Leave empty to use GEMINI_API_KEY env/secrets or the zero-cost Local Copilot.",
        )
        custom_url = c2.text_input(
            "Custom OpenAI-compatible base URL (optional)",
            value="",
            placeholder="e.g. http://localhost:11434/v1",
            key="ai_custom_base_url",
        )

    effective_key = custom_key.strip() or os.environ.get("GEMINI_API_KEY", "").strip() or _safe_secret("GEMINI_API_KEY")
    effective_url = custom_url.strip() or os.environ.get("LLM_BASE_URL", "").strip() or _safe_secret("LLM_BASE_URL")

    portfolio_name = st.session_state.current_portfolio
    analysis_df = st.session_state.analysis_results

    agent, backend_label = create_default_agent(
        analysis_df=analysis_df,
        gemini_api_key=effective_key or None,
        base_url=effective_url or None,
    )
    st.caption(f"Active backend: **{backend_label}** · Portfolio: **{portfolio_name or 'None'}**")

    if "ai_messages" not in st.session_state:
        st.session_state.ai_messages = []

    suggestions = [
        "Summarize precious metals macro",
        "What changed since last scan?",
        "Top catch-up setups lagging metal",
        "Compare Tier 1 vs Tier 3 jurisdictions",
        "Check cash runway & dilution risks",
        "Which stocks have insider buying?",
        "Where should I deploy €1,000?",
    ]
    picked_suggestion = None
    if not st.session_state.ai_messages:
        picked_suggestion = st.pills(
            "Quick questions:",
            options=suggestions,
            default=None,
            key="ai_suggestion_pills",
        )

    for msg in st.session_state.ai_messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    user_prompt = st.chat_input(
        "Ask about macro ratios, lagging miners, dilution risks, insider buys, or EUR deployment...",
        submit_mode="disable",
        key="ai_analyst_chat_input",
    )
    prompt_to_run = user_prompt or picked_suggestion

    if prompt_to_run:
        st.session_state.ai_messages.append({"role": "user", "content": prompt_to_run})
        with st.chat_message("user"):
            st.markdown(prompt_to_run)

        with st.chat_message("assistant"):
            with st.status(":shimmer[Analyzing portfolio & metal signals]", type="compact") as status:
                reply = agent.run(
                    prompt_to_run,
                    current_portfolio=portfolio_name,
                    analysis_df=analysis_df,
                )
                status.update(label="Analysis complete", state="complete")
            st.markdown(reply)

        st.session_state.ai_messages.append({"role": "assistant", "content": reply})

    if st.session_state.ai_messages and st.button(
        ":material/delete_sweep: Clear chat", key="clear_ai_chat"
    ):
        st.session_state.ai_messages = []
        st.rerun()


# ── Main ──────────────────────────────────────────────────────────────────────


def main():
    init_state()

    if not render_login():
        return

    render_sidebar()

    st.title(":material/trending_up: Financial Analysis")
    st.caption(f"Powered by Yahoo Finance · yfinance · Streamlit · v{APP_VERSION}")

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            ":material/add_circle: Build portfolio",
            ":material/analytics: Analysis",
            ":material/show_chart: Charts",
            ":material/smart_toy: AI analyst",
        ]
    )
    with tab1:
        render_build_tab()
    with tab2:
        render_analysis_tab()
    with tab3:
        render_charts_tab()
    with tab4:
        render_ai_analyst_tab()


if __name__ == "__main__":
    main()
