import concurrent.futures
import configparser
import itertools
import logging
import re
import threading
import time
import warnings
from typing import Any

import pandas as pd
import requests
import yfinance as yf
from tqdm import tqdm

# Suppress third-party deprecation warnings (e.g. yfinance internal inplace calls with pandas >= 3.0)
warnings.filterwarnings("ignore", category=DeprecationWarning, module="^yfinance")
warnings.filterwarnings("ignore", category=FutureWarning, module="^yfinance")
warnings.filterwarnings("ignore", message=".*inplace.*")
try:
    from pandas.errors import Pandas4Warning

    warnings.filterwarnings("ignore", category=Pandas4Warning)
except ImportError:
    pass

# --- Logger setup ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

# --- Load configuration ---
config = configparser.ConfigParser()
config.read("config.ini")

# General settings
SMA_PERIOD = config.getint("General", "sma_period")
SMA_SHORT_PERIOD = config.getint("General", "sma_short_period", fallback=50)
RSI_PERIOD = config.getint("General", "rsi_period", fallback=14)
KGV_MAX_THRESHOLD = config.getint("General", "kgv_max_threshold")
MAX_WORKERS = config.getint("General", "max_workers")
HISTORY_PERIOD = config.get("General", "history_period")
RETRIES = config.getint("General", "retries")
RETRY_DELAY_SECONDS = config.getint("General", "retry_delay_seconds")
SORT_BY_COLUMN = config.get("General", "sort_by_column")
SORT_ASCENDING = config.getboolean("General", "sort_ascending")
ATH_ATL_THRESHOLD_PERCENT = config.getint("General", "ath_atl_threshold_percent")

PE_CHEAP_THRESHOLD = config.getfloat("General", "pe_cheap_threshold")
PE_EXPENSIVE_THRESHOLD = config.getfloat("General", "pe_expensive_threshold")
PEG_MAX_THRESHOLD = config.getfloat("General", "peg_max_threshold")

INCLUDE_DIVIDEND_YIELD = config.getboolean("Metrics", "include_dividend_yield")
INCLUDE_MARKET_CAP = config.getboolean("Metrics", "include_market_cap")

# ── EUR FX rate cache (fetched once per process, reused across tickers) ──────
_eur_rate_cache: dict[str, float] = {}
_eur_rate_lock = threading.Lock()


def _get_eur_rate(currency: str) -> float:
    """
    Return the rate to multiply a price in `currency` to get EUR.
    Caches results so each FX pair is fetched at most once per run.
    Special case: 'GBp' (pence) = GBP / 100.
    """
    if not currency or currency == "EUR":
        return 1.0

    # Normalise pence → GBP first, remember the /100 factor
    pence = currency == "GBp"
    lookup = "GBP" if pence else currency

    with _eur_rate_lock:
        if lookup in _eur_rate_cache:
            rate = _eur_rate_cache[lookup]
            return rate / 100 if pence else rate

    # Fetch outside lock to avoid blocking other threads during network I/O
    try:
        ticker = yf.Ticker(f"{lookup}EUR=X")
        hist = ticker.history(period="1d")
        if not hist.empty:
            rate = float(hist["Close"].iloc[-1])
        else:
            rate = 1.0  # fallback: treat as 1:1
            logger.warning(f"FX rate not found for {lookup}EUR=X, defaulting to 1.0")
    except Exception as e:
        rate = 1.0
        logger.warning(f"FX rate fetch failed for {lookup}: {e}", exc_info=True)

    with _eur_rate_lock:
        _eur_rate_cache[lookup] = rate

    return rate / 100 if pence else rate


# Exchange prefix → Yahoo Finance suffix mapping
EXCHANGE_MAP = {
    "FRA": ".F",  # Frankfurt
    "ETR": ".DE",  # XETRA (Deutsche Börse)
    "CVE": ".V",  # TSX Venture Exchange (Canada)
    "TSX": ".TO",  # Toronto Stock Exchange
    "NYSE": "",  # New York Stock Exchange (no suffix)
    "NASDAQ": "",  # NASDAQ (no suffix)
    "LSE": ".L",  # London Stock Exchange
    "EPA": ".PA",  # Euronext Paris
    "AMS": ".AS",  # Euronext Amsterdam
    "BIT": ".MI",  # Borsa Italiana (Milan)
    "BME": ".MC",  # Bolsa de Madrid
    "ASX": ".AX",  # Australian Securities Exchange
    "HKG": ".HK",  # Hong Kong Stock Exchange
    "TYO": ".T",  # Tokyo Stock Exchange
    "SWX": ".SW",  # SIX Swiss Exchange
}

# Build the prefix pattern dynamically - match uppercase letters only, not lowercase
_PREFIX_PATTERN = r"(?:" + "|".join(re.escape(p) for p in EXCHANGE_MAP) + r"):[A-Z0-9]+"


def format_large_number(num):
    """Format large numbers into human-readable form (e.g. 1.23B, 45.6M)."""
    if not isinstance(num, (int, float)):
        return num
    magnitude = 0
    while abs(num) >= 1000:
        magnitude += 1
        num /= 1000.0
    return "{:.2f}{}".format(num, ["", "K", "M", "B", "T"][magnitude])


def parse_and_convert_tickers(data_string: str) -> list[tuple[str, str]]:
    """
    Extract ticker symbols from a raw string and convert to Yahoo Finance format.
    Uses regex to find all valid tickers (exchange:symbol format).
    Returns list of (original_ticker, yahoo_symbol) tuples.
    Supports: FRA, ETR, CVE, TSX, NYSE, NASDAQ, LSE, EPA, AMS, BIT, BME, ASX, HKG, TYO, SWX.
    """
    converted = []
    # Use a prefix-scanning approach to correctly handle concatenated tickers
    prefixes = "|".join(re.escape(p) for p in EXCHANGE_MAP)
    prefix_re = re.compile(r"(?:" + prefixes + r"):")
    prefix_matches = list(prefix_re.finditer(data_string))
    if not prefix_matches:
        return converted

    for idx, pm in enumerate(prefix_matches):
        prefix = pm.group()[:-1]
        sym_start = pm.end()
        m_sym = re.match(r"[A-Z0-9]+", data_string[sym_start:])
        if not m_sym:
            continue
        sym_full = m_sym.group()
        next_prefix_start = None
        if idx + 1 < len(prefix_matches):
            next_prefix_start = prefix_matches[idx + 1].start()
        if next_prefix_start and next_prefix_start < sym_start + len(sym_full):
            symbol = data_string[sym_start:next_prefix_start]
        else:
            symbol = sym_full

        if symbol:
            full_ticker = f"{prefix}:{symbol}"
            suffix = EXCHANGE_MAP.get(prefix.upper(), "")
            yahoo_symbol = symbol + suffix
            converted.append((full_ticker, yahoo_symbol))

    return converted


# ── Metric calculation helpers ─────────────────────────────────���────────────


def _calculate_sma(hist: pd.DataFrame, period: int) -> float | Any:
    """Calculate Simple Moving Average for the given period."""
    if hist.empty or len(hist) < period:
        return pd.NA
    return hist["Close"].rolling(window=period).mean().iloc[-1]


def _calculate_rsi(hist: pd.DataFrame, period: int = 14) -> float | Any:
    """Calculate Relative Strength Index (RSI) using Wilder's Exponential Smoothing.

    For data with at least period + 1 bars, applies Wilder's smoothing (alpha = 1 / period).
    For shorter histories with at least 2 points, calculates RSI over all available deltas.
    """
    if hist.empty or len(hist) < 2:
        return pd.NA

    delta = hist["Close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    if len(hist) < period + 1:
        # Compute over all available deltas (skipping initial NaN)
        avg_gain = gain.iloc[1:].mean()
        avg_loss = loss.iloc[1:].mean()
    else:
        # Standard Wilder's exponential smoothing
        avg_gain = (
            gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False)
            .mean()
            .iloc[-1]
        )
        avg_loss = (
            loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False)
            .mean()
            .iloc[-1]
        )

    if pd.isna(avg_gain) or pd.isna(avg_loss):
        return pd.NA
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else pd.NA
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


# ── Primary Symbol Fallback Registry ──────────────────────────────────────

PRIMARY_SYMBOL_MAP = {
    # Royal Gold
    "FRA:RYL": "RGLD",
    "RYL.F": "RGLD",
    "RYL": "RGLD",
    "RG3.MU": "RGLD",
    # Franco-Nevada
    "FRA:R5A": "FNV",
    "R5A.F": "FNV",
    "R5A": "FNV",
    # Wheaton Precious Metals
    "FRA:WPM": "WPM",
    "WPM.F": "WPM",
    "WPM.L": "WPM",
    # Triple Flag
    "FRA:TFPM": "TFPM",
    "TFPM.F": "TFPM",
    "3Y0.F": "TFPM",
    # Sandstorm Gold
    "TSX:SSL": "SAND",
    "SSL.TO": "SAND",
    # Vox Royalties
    "CVE:VOX": "VOXR",
    "VOX.V": "VOXR",
    # Metalla
    "TSX:MTA": "MTA",
    "MTA.TO": "MTA",
    "X9C.F": "MTA",
    # Major & Mid-tier Precious Metals Miners
    "S9Y.DU": "SVM",
    "SVM.F": "SVM.AX",
    "2KY.F": "AUMB.V",
    "9PX.F": "PTX.V",
    "53G.F": "EMPR.V",
    "RXF.F": "SKE",
    "CDM1.F": "CDE",
    "GV6.F": "ASM",
    "NEM": "NEM",
    "9NH.F": "AUOZ.CN",
    "FPMB.SG": "FCX",
    "BAJ.F": "BYN.V",
    "AZ3.F": "AZT.V",
    "1AH.F": "ABRA.V",
    "FLM1.F": "AAG.V",
    "F85.F": "CTGO",
    "LLJA.F": "EMO.V",
    "HGR.F": "ECOR.L",
    "A980.F": "ELE.V",
    "B7U.F": "GAU",
    "32JP.F": "JAG.TO",
    "LY1.F": "LIO.V",
    "9MM1.F": "MMG.V",
    "5QG.F": "NFG.V",
    "RM2.F": "PSLV.V",
    "1SZ0.F": "SCZ.V",
    "8N6.F": "TIG.V",
    "5N91.F": "AGR.AX",
    "VTM.F": "ALS.TO",
    "T7C0.F": "DSLV.V",
    "RGG1.F": "HSTR.V",
    "3FX.F": "KTN.V",
    "C3J.F": "CBR.V",
    "2RX.F": "RDS.V",
    "RY9.F": "SGLD.V",
    "0G31.F": "VZLA",
    "1LRC.F": "EQX",
    "Y2F.F": "LG.V",
    "FR4.F": "FVL.TO",
    "GGD.F": "GGD.TO",
    "IVV1.F": "PWM.V",
    "5EV0.F": "OGN.V",
    "A240.F": "AAUC.TO",
    "Y96.F": "NRC.V",
    "6E2.F": "EDV.TO",
    "KIN2.F": "KGC",
    "1CU.F": "DSV.TO",
    "US8.F": "MUX",
    "MRG.F": "OCG.V",
    "55G.F": "GGA.V",
    "AGX.F": "AGX.V",
    "0HE1.F": "AYA.TO",
    "ABR0.F": "GOLD",
    "5BG.F": "BTG",
    "756.F": "GLDC.V",
    "IUQ.F": "DNN",
    "OEX.F": "ORE.TO",
    "YC40.F": "AGMR.V",
    "TRC.F": "NEXG.V",
    "1OC.F": "SLVR.V",
    "E35.F": "GSVR.V",
    "SVR.SG": "SVRS.V",
    "EJD.F": "EXK",
    "3XS0.F": "EXN.TO",
    "FMV.F": "AG",
    "W97.SG": "GMIN.TO",
    "RR7.F": "AAU",
    "T130.F": "PXS.V",
    "6PH.F": "VMET.V",
    "CJ6.F": "CCJ",
    "SZ7.F": "USAS",
    "HCHDF": "HOC.L",
    "AEM": "AEM",
    "PA2.F": "PAAS",
    "EOAA.F": "EOAN.DE",
    "DHL.F": "DHL.DE",
    "DTE.F": "DTE.DE",
    "LYIC.F": "LYC.AX",
    "4BY1.F": "1211.HK",
    "ZJS1.MU": "JKS",
}


_primary_info_cache: dict[str, tuple[float, dict, Any]] = {}
_primary_info_lock = threading.Lock()
_PRIMARY_CACHE_TTL_SECONDS = 300.0


def _get_cached_primary_ticker(primary_symbol: str) -> tuple[dict, Any]:
    """Fetch and cache primary-listing info and Ticker object (5-minute TTL)."""
    now = time.monotonic()
    with _primary_info_lock:
        cached = _primary_info_cache.get(primary_symbol)
        if cached and (now - cached[0]) < _PRIMARY_CACHE_TTL_SECONDS:
            return cached[1], cached[2]

    try:
        p_obj = yf.Ticker(primary_symbol)
        p_info = p_obj.info or {}
        if not isinstance(p_info, dict):
            p_info = {}
    except (
        requests.RequestException,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
    ) as e:
        logger.debug(
            f"Primary symbol fallback fetch failed for {primary_symbol}: {e}",
            exc_info=True,
        )
        return {}, None

    with _primary_info_lock:
        _primary_info_cache[primary_symbol] = (now, p_info, p_obj)
    return p_info, p_obj


def _enrich_stock_info(
    original_ticker: str,
    yahoo_symbol: str,
    info: dict,
    ticker_obj: yf.Ticker | None = None,
) -> dict:
    """
    Enrich `info` dictionary with missing valuation/metric fields using:
    1. Primary symbol mapping (e.g. RYL.F -> RGLD, R5A.F -> FNV, WPM.F -> WPM, TFPM.F -> TFPM)
    2. Primary ticker resolution by stripping regional exchange suffixes (.F, .DE, .V, .L, etc.)
    """
    enriched = dict(info) if isinstance(info, dict) else {}

    primary_symbol = PRIMARY_SYMBOL_MAP.get(original_ticker) or PRIMARY_SYMBOL_MAP.get(
        yahoo_symbol
    )

    if not primary_symbol and "." in yahoo_symbol:
        base = yahoo_symbol.split(".")[0]
        if base in PRIMARY_SYMBOL_MAP:
            primary_symbol = PRIMARY_SYMBOL_MAP[base]
        elif len(base) >= 3 and not base.isdigit():
            primary_symbol = base

    enriched["_primarySymbol"] = primary_symbol or yahoo_symbol

    if primary_symbol and primary_symbol != yahoo_symbol:
        p_info, _ = _get_cached_primary_ticker(primary_symbol)
        if p_info:
            enriched["_primaryCurrency"] = p_info.get("currency")
            had_target = enriched.get("targetMeanPrice") is not None
            for key, val in p_info.items():
                if val is not None and (
                    enriched.get(key) is None or enriched.get(key) == "N/A"
                ):
                    enriched[key] = val
            if not had_target and enriched.get("targetMeanPrice") is not None:
                enriched["_targetFromPrimary"] = True

    return enriched


def _calculate_pe_ratio(
    info: dict, curr_p: float, ticker_obj: yf.Ticker | None = None
) -> float | Any:
    """Calculate Price-to-Earnings ratio with multiple fallbacks."""
    if pd.isna(curr_p):
        return pd.NA

    # 1. Trailing P/E
    pe_v = info.get("trailingPE")
    if (
        pe_v is not None
        and pe_v != "None"
        and isinstance(pe_v, (int, float))
        and pe_v > 0
    ):
        return pe_v

    # 2. Forward P/E
    pe_v = info.get("forwardPE")
    if (
        pe_v is not None
        and pe_v != "None"
        and isinstance(pe_v, (int, float))
        and pe_v > 0
    ):
        return pe_v

    # 3. Trailing or Forward EPS
    eps = info.get("trailingEps") or info.get("forwardEps")
    if eps and isinstance(eps, (int, float)) and eps > 0:
        price = curr_p
        # Normalize GBp (pence) to GBP if financial currency is GBP
        curr = info.get("currency", "")
        fin_curr = info.get("financialCurrency", "")
        if curr == "GBp" and fin_curr == "GBP":
            price = curr_p / 100.0
        return price / eps

    # 4. Quarterly financial statement TTM calculation
    if ticker_obj is not None:
        try:
            q_inc = ticker_obj.quarterly_financials
            if not q_inc.empty and "Net Income" in q_inc.index:
                ttm_net = q_inc.loc["Net Income"].head(4).sum()
                mkt_cap = info.get("marketCap")
                if mkt_cap and isinstance(mkt_cap, (int, float)) and ttm_net > 0:
                    return mkt_cap / ttm_net
        except Exception:
            logger.debug(
                "Quarterly financial statement TTM calculation failed",
                exc_info=True,
            )

    return pd.NA


def _determine_ath_atl_status(
    hist_max: pd.DataFrame, curr_p: float, threshold_pct: int
) -> str:
    """Determine if current price is near All-Time High or Low."""
    if hist_max.empty or pd.isna(curr_p):
        return "N/A"
    all_time_high = hist_max["High"].max()
    all_time_low = hist_max["Low"].min()
    if curr_p >= all_time_high * (1 - threshold_pct / 100):
        return "Near ATH"
    elif curr_p <= all_time_low * (1 + threshold_pct / 100):
        return "Near ATL"
    return "Normal"


def _determine_valuation_status(
    pe_v, info: dict, pe_cheap: float, pe_expensive: float, peg_max: float
) -> str:
    """Determine valuation label based on P/E, PEG ratios, or fallback P/S / P/B ratios."""
    if isinstance(pe_v, (int, float)) and not pd.isna(pe_v) and pe_v > 0:
        if pe_v <= pe_cheap:
            status = "Cheap"
        elif pe_v >= pe_expensive:
            status = "Expensive"
        else:
            status = "Fair"

        earnings_growth = info.get("earningsGrowth")
        if earnings_growth and earnings_growth > 0:
            peg_v = pe_v / (earnings_growth * 100)
            if peg_v <= peg_max:
                if status == "Cheap":
                    status = "Very Cheap (PEG)"
                elif status == "Fair":
                    status = "Fair (Good PEG)"
            else:
                if status == "Cheap":
                    status = "Cheap (High PEG)"
                elif status == "Fair":
                    status = "Fair (High PEG)"
                elif status == "Expensive":
                    status = "Very Expensive (PEG)"
        return status

    # Fallback Tier 1: Price-to-Sales (P/S) ratio when P/E is uncomputed/missing
    ps_v = info.get("priceToSalesTrailing12Months")
    if ps_v is not None and isinstance(ps_v, (int, float)) and ps_v > 0:
        if ps_v <= 3.0:
            return "Cheap (P/S)"
        elif ps_v <= 8.0:
            return "Fair (P/S)"
        else:
            return "Expensive (P/S)"

    # Fallback Tier 2: Price-to-Book (P/B) ratio
    pb_v = info.get("priceToBook")
    if pb_v is not None and isinstance(pb_v, (int, float)) and pb_v > 0:
        if pb_v <= 1.5:
            return "Cheap (P/B)"
        elif pb_v <= 4.0:
            return "Fair (P/B)"
        else:
            return "Expensive (P/B)"

    return "N/A"


def _determine_trend_status(curr_p, sma200, sma50, rsi, pe_v, kgv_max: int) -> str:
    """
    Determine trend signal using SMA200, SMA50, RSI and P/E.
    Signals: STRONG BUY | BULLISH | OVERBOUGHT | HOLD | BEARISH
    """
    if pd.isna(curr_p) or pd.isna(sma200):
        return "HOLD"

    above_sma200 = curr_p > sma200
    # Golden cross alignment: Price > SMA50 >= SMA200, with valid P/E below threshold
    golden_cross = (
        (not pd.isna(sma50))
        and (curr_p > sma50)
        and (sma50 >= sma200)
        and (not pd.isna(pe_v))
    )
    rsi_ok = pd.isna(rsi) or (30 <= rsi <= 70)
    rsi_overbought = (not pd.isna(rsi)) and rsi > 70
    rsi_oversold = (not pd.isna(rsi)) and rsi < 30
    pe_ok = pd.isna(pe_v) or (isinstance(pe_v, (int, float)) and pe_v < kgv_max)

    if above_sma200 and golden_cross and rsi_ok and pe_ok:
        return "STRONG BUY"
    elif above_sma200 and rsi_ok and pe_ok:
        return "BULLISH"
    elif above_sma200 and rsi_overbought:
        return "OVERBOUGHT"
    elif above_sma200 and not pe_ok:
        return "HOLD"
    elif not above_sma200 and rsi_oversold:
        return "OVERSOLD"
    elif not above_sma200:
        return "BEARISH"
    return "HOLD"


# ── Known Royalty & Streaming Tickers & Keywords ──────────────────────────

ROYALTY_STREAMING_REGISTRY = {
    # Royal Gold
    "RGLD",
    "NASDAQ:RGLD",
    "FRA:RYL",
    "RYL.F",
    "RYL",
    "RG3.MU",
    # Franco-Nevada
    "FNV",
    "FNV.TO",
    "NYSE:FNV",
    "TSX:FNV",
    "FRA:R5A",
    "R5A.F",
    # Wheaton Precious Metals
    "WPM",
    "WPM.TO",
    "NYSE:WPM",
    "TSX:WPM",
    "LSE:WPM",
    "WPM.L",
    "FRA:WPM",
    # Triple Flag Precious Metals
    "TFPM",
    "TFPM.TO",
    "NYSE:TFPM",
    "TSX:TFPM",
    "3Y0.F",
    # Osisko Gold Royalties
    "OR",
    "OR.TO",
    "NYSE:OR",
    "TSX:OR",
    # Sandstorm Gold Royalties
    "SAND",
    "SSL.TO",
    "NYSE:SAND",
    "TSX:SSL",
    # Vox Royalties
    "VOXR",
    "VOXR.TO",
    "NASDAQ:VOXR",
    "TSX:VOXR",
    "VOX.V",
    "CVE:VOX",
    "VOX",
    # Metalla Royalty & Streaming
    "MTA",
    "MTA.TO",
    "NYSE:MTA",
    "TSX:MTA",
    "X9C.F",
    # Empress Royalty
    "EMPR",
    "EMPR.V",
    "53G.F",
    # Altius Minerals
    "ALS.TO",
    "TSX:ALS",
    "ALS",
    # Freehold Royalties
    "FRU.TO",
    "TSX:FRU",
    "FRU",
    # Lithium Royalty Corp
    "LRC.TO",
    "TSX:LRC",
    "LRC",
    # Ecora Resources (Anglo Pacific Group)
    "ECOR.L",
    "LSE:ECOR",
    "ECOR",
    # EMX Royalty
    "EMX",
    "EMX.TO",
    "NYSE:EMX",
    "TSX:EMX",
    # Elemental Altus Royalties
    "ELE.V",
    "CVE:ELE",
    "ELE",
    # Star Royalties
    "STRR.V",
    "CVE:STRR",
    # Orogen Royalties
    "OGN.V",
    "CVE:OGN",
    # Additional cross-listed & junior royalty companies
    "Y96.F",
    "6PH.F",
    "QS0.F",
    "SUMMF",
}

ROYALTY_COMPANY_NAMES = [
    "royal gold",
    "franco-nevada",
    "franco nevada",
    "wheaton precious",
    "triple flag",
    "vox royalties",
    "vox royalty",
    "osisko gold royalties",
    "osisko gold",
    "sandstorm gold",
    "metalla royalty",
    "altius minerals",
    "freehold royalties",
    "lithium royalty",
    "ecora resources",
    "ecora royalties",
    "deterra royalties",
    "emx royalty",
    "elemental altus",
    "elemental royalty",
    "star royalties",
    "orogen royalties",
    "nations royalty",
    "versamet royalties",
    "silver crown royalties",
    "summit royalties",
]

ROYALTY_KEYWORDS = [
    "royalty",
    "royalties",
    "streaming company",
    "streaming agreements",
    "stream agreement",
    "net smelter return",
    "nsr",
    "gross revenue royalty",
    "precious metals stream",
    "purchase agreements to acquire",
    "free cash flow streaming",
]


def determine_business_model(
    original_ticker: str = "", yahoo_symbol: str = "", info: dict | None = None
) -> str:
    """
    Determine the business model:
    - 'Royalty & Streaming': Non-operating resource capital providers receiving streams/NSR.
    - 'Operating Miner': Mining operators in Basic Materials / Energy.
    - 'Operating Company': General non-resource operating firms.
    - 'N/A': Missing metadata or empty input.
    """
    if info is None:
        info = {}

    orig_clean = (original_ticker or "").upper().strip()
    yahoo_clean = (yahoo_symbol or "").upper().strip()
    base_symbol = yahoo_clean.split(".")[0] if yahoo_clean else ""

    orig_lower = (original_ticker or "").lower().strip()
    company_name = (
        (info.get("longName") or info.get("shortName") or "").lower()
        if isinstance(info, dict)
        else ""
    )

    # 1. Check curated ticker registry
    if (
        orig_clean in ROYALTY_STREAMING_REGISTRY
        or yahoo_clean in ROYALTY_STREAMING_REGISTRY
        or (base_symbol and base_symbol in ROYALTY_STREAMING_REGISTRY)
    ):
        return "Royalty & Streaming"

    # 2. Check known company names and phrases
    if any(name in orig_lower for name in ROYALTY_COMPANY_NAMES) or any(
        name in company_name for name in ROYALTY_COMPANY_NAMES
    ):
        return "Royalty & Streaming"

    # 3. NLP check on company summary, industry, and name
    summary = (
        (info.get("longBusinessSummary") or "").lower()
        if isinstance(info, dict)
        else ""
    )
    industry = (info.get("industry") or "").lower() if isinstance(info, dict) else ""
    sector = (info.get("sector") or "").lower() if isinstance(info, dict) else ""

    if (
        any(kw in summary for kw in ROYALTY_KEYWORDS)
        or "royalty" in industry
        or "streaming" in industry
        or "royalty" in company_name
        or "royalties" in company_name
    ):
        return "Royalty & Streaming"

    # 3. Basic Materials / Metals & Mining heuristic vs general operating company
    if (
        sector in ["basic materials", "energy"]
        or "mining" in industry
        or "precious metals" in industry
        or "gold" in industry
        or "silver" in industry
    ):
        return "Operating Miner"

    if sector or industry or company_name:
        return "Operating Company"

    return "N/A"


def determine_primary_commodity(info: dict | None = None) -> dict[str, str]:
    """
    Detect primary commodity and broad commodity category from industry, sector,
    and business description.
    """
    if not isinstance(info, dict) or not info:
        return {"Commodity": "N/A", "Commodity Category": "N/A"}

    industry = (info.get("industry") or "").lower().strip()
    sector = (info.get("sector") or "").lower().strip()
    summary = (info.get("longBusinessSummary") or "").lower()
    name = (info.get("longName") or info.get("shortName") or "").lower()
    text = f"{industry} {name} {summary}"

    # 1. Precious Metals
    if "gold" in industry or re.search(r"\bgold\b", text):
        return {"Commodity": "Gold", "Commodity Category": "Precious Metals"}
    if "silver" in industry or re.search(r"\bsilver\b", text):
        return {"Commodity": "Silver", "Commodity Category": "Precious Metals"}
    if re.search(r"\b(platinum|palladium|pgm|rhodium)\b", text):
        return {"Commodity": "PGM", "Commodity Category": "Precious Metals"}

    # 2. Critical & Energy Transition Metals
    if "uranium" in industry or re.search(r"\b(uranium|u3o8|yellowcake)\b", text):
        return {"Commodity": "Uranium", "Commodity Category": "Critical Metals"}
    if "copper" in industry or re.search(r"\bcopper\b", text):
        return {"Commodity": "Copper", "Commodity Category": "Critical Metals"}
    if re.search(r"\b(lithium|spodumene|brine)\b", text):
        return {"Commodity": "Lithium", "Commodity Category": "Critical Metals"}
    if re.search(r"\bnickel\b", text):
        return {"Commodity": "Nickel", "Commodity Category": "Critical Metals"}
    if re.search(r"\bcobalt\b", text):
        return {"Commodity": "Cobalt", "Commodity Category": "Critical Metals"}
    if re.search(r"\b(rare earth|ree|neodymium|praseodymium|dysprosium)\b", text):
        return {"Commodity": "Rare Earths", "Commodity Category": "Critical Metals"}
    if re.search(r"\bgraphite\b", text):
        return {"Commodity": "Graphite", "Commodity Category": "Critical Metals"}

    # 3. Base & Industrial Metals
    if "aluminum" in industry or re.search(r"\b(aluminum|bauxite)\b", text):
        return {"Commodity": "Aluminum", "Commodity Category": "Base Metals"}
    if re.search(r"\b(iron ore|hematite|magnetite|iron ore pellet)\b", text):
        return {"Commodity": "Iron Ore", "Commodity Category": "Base Metals"}
    if re.search(r"\b(zinc|lead)\b", text):
        return {"Commodity": "Zinc & Lead", "Commodity Category": "Base Metals"}
    if "steel" in industry or re.search(r"\bsteel\b", text):
        return {"Commodity": "Steel", "Commodity Category": "Base Metals"}

    # 4. Energy & Bulks
    if "coal" in industry or re.search(
        r"\b(thermal coal|metallurgical coal|coking coal)\b", text
    ):
        return {"Commodity": "Coal", "Commodity Category": "Bulks & Energy"}
    if re.search(r"\b(potash|phosphate|fertilizer)\b", text):
        return {
            "Commodity": "Fertilizers / Potash",
            "Commodity Category": "Bulks & Energy",
        }

    # 5. Generic mining / resources
    if (
        sector in ["basic materials", "energy"]
        or "mining" in industry
        or "metals" in industry
        or "mineral" in text
    ):
        return {
            "Commodity": "Diversified Mining",
            "Commodity Category": "Diversified Resources",
        }

    return {"Commodity": "Non-Resource", "Commodity Category": "Non-Resource"}


def determine_mining_lifecycle(
    original_ticker: str = "",
    yahoo_symbol: str = "",
    info: dict | None = None,
    business_model: str | None = None,
) -> str:
    """
    Determine the mining lifecycle stage along the Lassonde Curve:
    - 'Royalty & Streaming': Non-operating capital providers receiving NSR / streams.
    - 'Junior Explorer': Pre-revenue or exploration/drilling stage.
    - 'Developer': Feasibility, permitting, or mine construction stage.
    - 'Producer': Active commercial mining with meaningful revenue or operating cashflow.
    - 'Non-Mining': Companies outside Basic Materials / Mining.
    - 'N/A': Missing metadata.
    """
    if info is None:
        info = {}

    if business_model is None:
        business_model = determine_business_model(original_ticker, yahoo_symbol, info)

    if business_model == "Royalty & Streaming":
        return "Royalty & Streaming"

    industry = (info.get("industry") or "").lower()
    sector = (info.get("sector") or "").lower()
    summary = (info.get("longBusinessSummary") or "").lower()
    name = (info.get("longName") or info.get("shortName") or "").lower()

    is_resource = (
        business_model == "Operating Miner"
        or sector in ["basic materials", "energy"]
        or any(
            k in industry
            for k in ["mining", "metals", "gold", "silver", "copper", "uranium"]
        )
        or any(
            k in name
            for k in [
                "gold",
                "silver",
                "mining",
                "minerals",
                "resources",
                "metals",
                "exploration",
            ]
        )
    )

    if not is_resource:
        return "Non-Mining" if (sector or industry or name) else "N/A"

    rev = info.get("totalRevenue")
    ocf = info.get("operatingCashflow")
    fcf = info.get("freeCashflow")

    # Has significant commercial revenue (> $25M) or high positive OCF (> $10M)
    has_commercial_production = (
        isinstance(rev, (int, float)) and rev >= 25_000_000
    ) or (isinstance(ocf, (int, float)) and ocf >= 10_000_000)

    # Keywords indicative of developers
    developer_keywords = [
        "development stage",
        "under development",
        "feasibility study",
        "pre-feasibility",
        "preliminary economic assessment",
        "definitive feasibility",
        "construction of",
        "mine construction",
        "permitting phase",
        "mine development",
        "in-construction",
    ]
    is_dev_text = any(kw in summary for kw in developer_keywords)

    # Keywords indicative of junior exploration
    explorer_keywords = [
        "exploration stage",
        "exploration company",
        "exploration and evaluation",
        "mineral exploration",
        "exploration of mineral properties",
        "prospecting",
        "drill program",
        "drilling program",
        "early stage exploration",
        "greenfield",
    ]
    is_exp_text = any(kw in summary for kw in explorer_keywords)

    if has_commercial_production and not is_dev_text:
        return "Producer"

    if is_dev_text or (
        isinstance(fcf, (int, float))
        and fcf < -50_000_000
        and not has_commercial_production
    ):
        return "Developer"

    if (
        is_exp_text
        or (isinstance(rev, (int, float)) and rev < 10_000_000)
        or rev is None
        or rev == 0
    ):
        return "Junior Explorer"

    if has_commercial_production:
        return "Producer"

    return "Developer" if is_dev_text else "Junior Explorer"


# ── Lassonde Curve 2.0 (Allan Barry Laboucan framework) ─────────────────────

LASSONDE_CLASSIC_ANCHORS: list[tuple[float, float]] = [
    (0.0, 10.0),
    (12.0, 16.0),
    (24.0, 62.0),
    (34.0, 30.0),
    (44.0, 14.0),
    (54.0, 22.0),
    (64.0, 48.0),
    (72.0, 62.0),
]

LASSONDE_CLASSIC_TRAJECTORIES: dict[str, list[tuple[float, float]]] = {
    "T1: Sustained Growth": [(72.0, 62.0), (82.0, 74.0), (92.0, 86.0), (100.0, 96.0)],
    "T2: Plateau": [(72.0, 62.0), (82.0, 64.0), (91.0, 60.0), (100.0, 44.0)],
    "T3: Peak & Decline": [(72.0, 62.0), (80.0, 54.0), (90.0, 30.0), (100.0, 14.0)],
}

LASSONDE_BULL_ANCHORS: list[tuple[float, float]] = [
    (0.0, 16.0),
    (12.0, 26.0),
    (24.0, 88.0),
    (34.0, 52.0),
    (44.0, 34.0),
    (54.0, 46.0),
    (64.0, 76.0),
    (72.0, 90.0),
]

LASSONDE_BULL_TRAJECTORIES: dict[str, list[tuple[float, float]]] = {
    "T1: Sustained Growth": [
        (72.0, 90.0),
        (82.0, 106.0),
        (92.0, 120.0),
        (100.0, 132.0),
    ],
    "T2: Plateau": [(72.0, 90.0), (82.0, 92.0), (91.0, 87.0), (100.0, 68.0)],
    "T3: Peak & Decline": [(72.0, 90.0), (80.0, 80.0), (90.0, 52.0), (100.0, 30.0)],
}


def _interp_curve_y(x: float, anchors: list[tuple[float, float]]) -> float:
    """Linearly interpolate a y-value on a sorted list of (x, y) anchor points."""
    if not anchors:
        return 0.0
    if x <= anchors[0][0]:
        return float(anchors[0][1])
    if x >= anchors[-1][0]:
        return float(anchors[-1][1])
    for (x0, y0), (x1, y1) in itertools.pairwise(anchors):
        if x0 <= x <= x1:
            t = (x - x0) / (x1 - x0) if x1 != x0 else 0.0
            return round(y0 + t * (y1 - y0), 2)
    return float(anchors[-1][1])


def sample_lassonde_curve_points(
    mode: str = "Classic", num_points: int = 80
) -> dict[str, tuple[list[float], list[float]]]:
    """Return smooth sampled (xs, ys) series for the main curve and 3 post-production trajectories."""
    is_bull = str(mode).lower().startswith("bull")
    anchors = LASSONDE_BULL_ANCHORS if is_bull else LASSONDE_CLASSIC_ANCHORS
    trajs = LASSONDE_BULL_TRAJECTORIES if is_bull else LASSONDE_CLASSIC_TRAJECTORIES

    def _catmull_rom(
        pts: list[tuple[float, float]], samples_per_seg: int = 12
    ) -> tuple[list[float], list[float]]:
        if len(pts) < 2:
            return [p[0] for p in pts], [p[1] for p in pts]
        ext = [pts[0], *pts, pts[-1]]
        xs: list[float] = []
        ys: list[float] = []
        for i in range(1, len(ext) - 2):
            p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
            steps = samples_per_seg if i < len(ext) - 3 else samples_per_seg + 1
            for s in range(steps):
                t = s / samples_per_seg
                t2 = t * t
                t3 = t2 * t
                x = 0.5 * (
                    (2 * p1[0])
                    + (-p0[0] + p2[0]) * t
                    + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                    + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
                )
                y = 0.5 * (
                    (2 * p1[1])
                    + (-p0[1] + p2[1]) * t
                    + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                    + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
                )
                xs.append(round(x, 2))
                ys.append(round(max(2.0, y), 2))
        return xs, ys

    seg_density = max(6, num_points // max(1, len(anchors) - 1))
    result: dict[str, tuple[list[float], list[float]]] = {
        "main": _catmull_rom(anchors, samples_per_seg=seg_density)
    }
    for traj_name, traj_pts in trajs.items():
        result[traj_name] = _catmull_rom(traj_pts, samples_per_seg=10)
    return result


def detect_lassonde_market_regime(
    macro_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Determine whether precious metals/mining are currently in a Classic
    (bear/neutral) or Bull Market Lassonde Curve 2.0 regime using live macro data.
    """
    if not macro_data or not isinstance(macro_data, dict):
        return {
            "regime": "Classic (Bear/Neutral)",
            "curve_mode": "Classic",
            "score": 0,
            "max_score": 5,
            "drivers": ["Macro data unavailable — defaulting to Classic regime"],
            "description": "Evaluated with strict Classic bear/neutral valuation assumptions.",
        }

    by_sym = macro_data.get("by_symbol") or {}
    ratios = macro_data.get("ratios") or {}
    score = 0
    drivers: list[str] = []

    for sym, label in [
        ("GC=F", "Gold"),
        ("SI=F", "Silver"),
        ("HG=F", "Copper"),
        ("GDX", "GDX miners"),
    ]:
        entry = by_sym.get(sym) or {}
        trend = str(entry.get("trend", ""))
        if trend in ("STRONG BUY", "BULLISH"):
            score += 1
            drivers.append(f"{label} {trend}")

    go_ratio = ratios.get("gold_oil_ratio")
    gold_3m = (by_sym.get("GC=F") or {}).get("chg_3m_pct")
    if isinstance(go_ratio, (int, float)) and go_ratio >= 30.0:
        score += 1
        drivers.append(f"Gold/Oil {go_ratio:.1f}x (margin tailwind)")
    elif isinstance(gold_3m, (int, float)) and gold_3m >= 8.0:
        score += 1
        drivers.append(f"Gold 3M {gold_3m:+.1f}%")

    if score >= 4:
        regime = "Bull Market"
        curve_mode = "Bull Market"
        desc = "Secular re-rating across all Lassonde stages — shallower orphan discount & higher trajectory peaks."
    elif score >= 2:
        regime = "Transitional"
        curve_mode = "Bull Market" if (by_sym.get("GC=F") or {}).get("trend") in ("STRONG BUY", "BULLISH") else "Classic"
        desc = "Mixed macro signals — selective re-rating favors funded developers and T1 producers."
    else:
        regime = "Classic (Bear/Neutral)"
        curve_mode = "Classic"
        desc = "Classic bear/neutral regime — deep Valley of Death discount; prioritize cash runway & low dilution."

    return {
        "regime": regime,
        "curve_mode": curve_mode,
        "score": score,
        "max_score": 5,
        "drivers": drivers,
        "description": desc,
    }


def _to_float_or_none(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not pd.isna(val):
        return float(val)
    try:
        if val is None or val in ("", "N/A"):
            return None
        parsed = float(val)
        return None if pd.isna(parsed) else parsed
    except (TypeError, ValueError):
        return None


def classify_lassonde_curve_2(
    row: dict[str, Any], regime: str = "Classic"
) -> dict[str, Any]:
    """
    Map a resource stock onto Allan Barry Laboucan's Lassonde Curve 2.0 framework:
    - Early stages: Pre-Discovery, Discovery, Orphan Period (Valley of Death), Late Dev / Re-Rating
    - Post-production trajectories: T1 Sustained Growth, T2 Plateau, T3 Peak & Decline
    """
    lifecycle = str(row.get("Mining Lifecycle") or "N/A")
    if lifecycle in ("N/A", "Non-Mining", ""):
        return {
            "Lassonde 2.0 Stage": "N/A",
            "Lassonde Trajectory": "N/A",
            "Lassonde X": pd.NA,
            "Lassonde Y": pd.NA,
            "Lassonde Action": "Non-resource stock",
        }

    is_bull = str(regime).lower().startswith("bull")
    anchors = LASSONDE_BULL_ANCHORS if is_bull else LASSONDE_CLASSIC_ANCHORS
    trajs = LASSONDE_BULL_TRAJECTORIES if is_bull else LASSONDE_CLASSIC_TRAJECTORIES

    trend = str(row.get("Trend") or "")
    dilution = str(row.get("Dilution Risk") or "")
    burn_trend = str(row.get("Burn Trend") or "")
    insider = str(row.get("Insider Signal") or "")
    runway = _to_float_or_none(row.get("Cash Runway (Mos)"))
    rev_growth = _to_float_or_none(row.get("Revenue Growth (%)"))
    margin = _to_float_or_none(row.get("Profit Margin (%)"))
    fcf_yield = _to_float_or_none(row.get("FCF Yield (%)"))
    de_ratio = _to_float_or_none(row.get("D/E Ratio"))
    vs_sma200 = _to_float_or_none(row.get("vs SMA200 (%)"))
    w52_low = _to_float_or_none(row.get("52W Low (%)"))
    w52_high = _to_float_or_none(row.get("52W High (%)"))
    vs_metal_3m = _to_float_or_none(row.get("vs Metal 3M (%)"))
    buy_score = _to_float_or_none(row.get("Buy Score")) or 50.0

    # Royalty & Streaming companies act as multi-asset Trajectory 1 compounders
    if lifecycle == "Royalty & Streaming":
        x = 89.0
        return {
            "Lassonde 2.0 Stage": "Royalty (T1 Growth)",
            "Lassonde Trajectory": "T1: Sustained Growth",
            "Lassonde X": x,
            "Lassonde Y": _interp_curve_y(x, trajs["T1: Sustained Growth"]),
            "Lassonde Action": "Multi-asset compounder — add on dips",
        }

    # Producing miners split into the 3 Lassonde 2.0 post-production trajectories
    if lifecycle == "Producer":
        t1_score = 0
        t3_score = 0
        if rev_growth is not None:
            if rev_growth >= 10.0:
                t1_score += 2
            elif rev_growth < -5.0:
                t3_score += 2
        if fcf_yield is not None:
            if fcf_yield >= 4.0:
                t1_score += 1
            elif fcf_yield < -3.0:
                t3_score += 2
        if margin is not None:
            if margin >= 10.0:
                t1_score += 1
            elif margin < 0.0:
                t3_score += 1
        if de_ratio is not None and de_ratio > 1.2:
            t3_score += 1
        if burn_trend == "Accelerating Burn":
            t3_score += 1
        if trend in ("STRONG BUY", "BULLISH"):
            t1_score += 1
        elif trend in ("BEARISH", "OVERSOLD"):
            t3_score += 1

        if t3_score >= 3 and t3_score > t1_score:
            traj = "T3: Peak & Decline"
            x = round(min(95.0, max(82.0, 86.0 + t3_score * 1.5)), 1)
            stage_lbl = "Producer — T3 Decline"
            action = "Depletion/operational risk — caution"
        elif t1_score >= 3 and t1_score > t3_score:
            traj = "T1: Sustained Growth"
            x = round(min(96.0, max(82.0, 84.0 + (buy_score - 50.0) * 0.2)), 1)
            stage_lbl = "Producer — T1 Growth"
            action = "Sustained growth platform — hold/accumulate"
        else:
            traj = "T2: Plateau"
            x = round(min(92.0, max(80.0, 85.0 + (buy_score - 50.0) * 0.12)), 1)
            stage_lbl = "Producer — T2 Plateau"
            action = "Range-bound cash generator — watch reserve life"

        return {
            "Lassonde 2.0 Stage": stage_lbl,
            "Lassonde Trajectory": traj,
            "Lassonde X": x,
            "Lassonde Y": _interp_curve_y(x, trajs[traj]),
            "Lassonde Action": action,
        }

    # Developers sit across the restored Valley of Death vs. Late Dev Re-Rating
    if lifecycle == "Developer":
        valley_flags = 0
        rerate_flags = 0
        if dilution.startswith("High"):
            valley_flags += 2
        if burn_trend == "Accelerating Burn":
            valley_flags += 1
        if vs_sma200 is not None and vs_sma200 <= -10.0:
            valley_flags += 1
        if w52_high is not None and w52_high <= -30.0:
            valley_flags += 1

        if trend in ("STRONG BUY", "BULLISH") and not dilution.startswith("High"):
            rerate_flags += 2
        if vs_sma200 is not None and vs_sma200 >= 0.0:
            rerate_flags += 1
        if runway is not None and runway >= 12.0:
            rerate_flags += 1
        if insider in ("Strong Buying", "Net Buying"):
            rerate_flags += 1

        if rerate_flags > valley_flags:
            x = round(min(66.0, max(56.0, 58.0 + (buy_score - 50.0) * 0.15)), 1)
            stage_lbl = "Late Dev / Re-Rating"
            action = "Pre-production re-rating window — verify funding"
        else:
            x = round(min(50.0, max(38.0, 44.0 + (rerate_flags - valley_flags) * 2.0)), 1)
            stage_lbl = "Valley of Death"
            action = (
                "Deep orphan discount — high dilution risk"
                if dilution.startswith("High")
                else "Orphan period discount — watch feasibility/financing"
            )

        return {
            "Lassonde 2.0 Stage": stage_lbl,
            "Lassonde Trajectory": "N/A",
            "Lassonde X": x,
            "Lassonde Y": _interp_curve_y(x, anchors),
            "Lassonde Action": action,
        }

    # Junior Explorers map to Pre-Discovery vs. Discovery Spike
    is_discovery = (
        (w52_low is not None and w52_low >= 60.0)
        or (vs_metal_3m is not None and vs_metal_3m >= 10.0)
        or (trend in ("STRONG BUY", "BULLISH", "OVERBOUGHT") and buy_score >= 60.0)
    )
    if is_discovery:
        x = round(min(28.0, max(20.0, 24.0 + ((vs_metal_3m or 0.0) * 0.08))), 1)
        return {
            "Lassonde 2.0 Stage": "Discovery",
            "Lassonde Trajectory": "N/A",
            "Lassonde X": x,
            "Lassonde Y": _interp_curve_y(x, anchors),
            "Lassonde Action": "Discovery excitement — manage spike/pullback risk",
        }

    x = round(min(17.0, max(7.0, 12.0 + (buy_score - 50.0) * 0.1)), 1)
    return {
        "Lassonde 2.0 Stage": "Pre-Discovery",
        "Lassonde Trajectory": "N/A",
        "Lassonde X": x,
        "Lassonde Y": _interp_curve_y(x, anchors),
        "Lassonde Action": "Early exploration — verify cash runway & drill catalysts",
    }


def annotate_lassonde_curve_2(
    df: pd.DataFrame, regime: str = "Classic"
) -> pd.DataFrame:
    """Attach Lassonde Curve 2.0 stage, trajectory, coordinates, and action cue to a DataFrame."""
    if df is None or df.empty:
        return df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()

    out = df.copy()
    records = [
        classify_lassonde_curve_2(row.to_dict(), regime=regime)
        for _, row in out.iterrows()
    ]
    lc_df = pd.DataFrame(records, index=out.index)
    for col in lc_df.columns:
        out[col] = lc_df[col]
    return out


def calculate_cash_runway(info: dict | None = None) -> dict[str, Any]:
    """
    Calculate cash reserves, annual cash burn rate, cash runway (months),
    dilution risk, and cash backing percentages.
    """
    _empty = {
        "Total Cash": pd.NA,
        "Total Debt": pd.NA,
        "Net Cash": pd.NA,
        "Annual Cash Burn": pd.NA,
        "Cash Runway (Mos)": pd.NA,
        "Dilution Risk": "N/A",
        "Cash Backing (%)": pd.NA,
        "Net Cash Backing (%)": pd.NA,
    }
    if not isinstance(info, dict) or not info:
        return _empty

    cash = info.get("totalCash")
    debt = info.get("totalDebt")
    ocf = info.get("operatingCashflow")
    fcf = info.get("freeCashflow")
    mcap = info.get("marketCap")

    cash_val = (
        float(cash) if isinstance(cash, (int, float)) and not pd.isna(cash) else None
    )
    debt_val = (
        float(debt) if isinstance(debt, (int, float)) and not pd.isna(debt) else 0.0
    )

    net_cash_val = (cash_val - debt_val) if cash_val is not None else None

    # Calculate annual cash burn
    annual_burn = None
    if isinstance(fcf, (int, float)) and fcf < 0:
        annual_burn = abs(float(fcf))
    elif isinstance(ocf, (int, float)) and ocf < 0:
        annual_burn = abs(float(ocf))
    elif (isinstance(fcf, (int, float)) and fcf >= 0) or (
        isinstance(ocf, (int, float)) and ocf >= 0
    ):
        annual_burn = 0.0

    # Cash runway in months
    runway_mos = pd.NA
    dilution_risk = "N/A"

    if annual_burn is not None:
        if annual_burn == 0.0:
            dilution_risk = "Low (Cash Flow +)"
        elif cash_val is not None and cash_val > 0:
            months = round((cash_val / annual_burn) * 12, 1)
            runway_mos = months
            if months >= 36.0:
                dilution_risk = "Low (> 36 mos)"
            elif months >= 12.0:
                dilution_risk = "Moderate (12–36 mos)"
            else:
                dilution_risk = "High (< 12 mos)"
        else:
            runway_mos = 0.0
            dilution_risk = "High (< 12 mos)"

    # Cash backing % of market cap
    cash_backing_pct = pd.NA
    net_cash_backing_pct = pd.NA
    if isinstance(mcap, (int, float)) and mcap > 0:
        if cash_val is not None:
            cash_backing_pct = round((cash_val / mcap) * 100, 1)
        if net_cash_val is not None:
            net_cash_backing_pct = round((net_cash_val / mcap) * 100, 1)

    return {
        "Total Cash": cash_val if cash_val is not None else pd.NA,
        "Total Debt": debt_val if debt is not None else pd.NA,
        "Net Cash": net_cash_val if net_cash_val is not None else pd.NA,
        "Annual Cash Burn": annual_burn if annual_burn is not None else pd.NA,
        "Cash Runway (Mos)": runway_mos,
        "Dilution Risk": dilution_risk,
        "Cash Backing (%)": cash_backing_pct,
        "Net Cash Backing (%)": net_cash_backing_pct,
    }


# ── Precious Metals Macro Pulse & Metal-Relative Metrics ─────────────────────

PRECIOUS_METALS_BENCHMARKS = [
    {"symbol": "GC=F", "name": "Gold", "unit": "USD/oz", "category": "Metal"},
    {"symbol": "SI=F", "name": "Silver", "unit": "USD/oz", "category": "Metal"},
    {"symbol": "PL=F", "name": "Platinum", "unit": "USD/oz", "category": "Metal"},
    {"symbol": "PA=F", "name": "Palladium", "unit": "USD/oz", "category": "Metal"},
    {"symbol": "HG=F", "name": "Copper", "unit": "USD/lb", "category": "Metal"},
    {"symbol": "GDX", "name": "Gold Miners (GDX)", "unit": "USD", "category": "ETF"},
    {
        "symbol": "GDXJ",
        "name": "Junior Gold Miners (GDXJ)",
        "unit": "USD",
        "category": "ETF",
    },
    {"symbol": "SIL", "name": "Silver Miners (SIL)", "unit": "USD", "category": "ETF"},
    {
        "symbol": "DX-Y.NYB",
        "name": "US Dollar Index (DXY)",
        "unit": "pts",
        "category": "Macro",
    },
    {
        "symbol": "CL=F",
        "name": "WTI Crude Oil",
        "unit": "USD/bbl",
        "category": "Macro",
    },
    {
        "symbol": "^TNX",
        "name": "US 10Y Yield",
        "unit": "%",
        "category": "Macro",
    },
    {
        "symbol": "TIP",
        "name": "TIPS Bond ETF",
        "unit": "USD",
        "category": "Macro",
    },
    {
        "symbol": "^GSPC",
        "name": "S&P 500",
        "unit": "pts",
        "category": "Macro",
    },
]

COMMODITY_BENCHMARK_MAP = {
    "Gold": "GC=F",
    "Silver": "SI=F",
    "PGM": "PL=F",
    "Copper": "HG=F",
}

_benchmark_hist_cache: dict[str, tuple[float, pd.DataFrame]] = {}
_benchmark_hist_lock = threading.Lock()
_BENCHMARK_CACHE_TTL_SECONDS = 300.0


def _normalize_hist_index(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize DataFrame DatetimeIndex to timezone-naive normalized dates for alignment."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.index, pd.DatetimeIndex):
        idx = out.index
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        out.index = idx.normalize()
    out = out[~out.index.duplicated(keep="last")]
    return out.sort_index()


def _get_benchmark_history(symbol: str, period: str = "1y") -> pd.DataFrame:
    """Fetch and cache benchmark OHLCV history (thread-safe, 5-minute TTL)."""
    cache_key = f"{symbol}:{period}"
    now = time.monotonic()
    with _benchmark_hist_lock:
        cached = _benchmark_hist_cache.get(cache_key)
        if cached and (now - cached[0]) < _BENCHMARK_CACHE_TTL_SECONDS:
            return cached[1]

    try:
        hist = yf.Ticker(symbol).history(period=period)
        if hist is None or hist.empty:
            return pd.DataFrame()
        hist = _normalize_hist_index(hist)
    except (
        requests.RequestException,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        StopIteration,
    ) as e:
        logger.debug(f"Benchmark history fetch failed for {symbol}: {e}")
        return pd.DataFrame()

    with _benchmark_hist_lock:
        _benchmark_hist_cache[cache_key] = (now, hist)
    return hist


def _pct_change_over_bars(closes: pd.Series, bars: int) -> float | None:
    """Compute percentage return over the last `bars` trading sessions."""
    if closes is None or len(closes) <= bars:
        return None
    prev = closes.iloc[-(bars + 1)]
    curr = closes.iloc[-1]
    if pd.isna(prev) or pd.isna(curr) or prev <= 0:
        return None
    return round(float((curr - prev) / prev * 100.0), 2)


def get_precious_metals_macro(period: str = "1y") -> dict[str, Any]:
    """
    Fetch spot/futures precious metals, mining ETFs, and DXY macro indicators,
    plus cross-metal ratios (Gold/Silver, Gold/Platinum, Miners vs. Spot spreads).
    """
    eur_rate = _get_eur_rate("USD")

    def _fetch_one(spec: dict[str, str]) -> dict[str, Any]:
        sym = spec["symbol"]
        hist = _get_benchmark_history(sym, period=period)
        if hist.empty or "Close" not in hist.columns:
            return {**spec, "status": "unavailable", "price": None}

        closes = hist["Close"].dropna()
        if closes.empty:
            return {**spec, "status": "unavailable", "price": None}

        curr_p = float(closes.iloc[-1])
        sma50 = _calculate_sma(hist, 50)
        sma200 = _calculate_sma(hist, 200)
        rsi_val = _calculate_rsi(hist, 14)

        chg_1d = _pct_change_over_bars(closes, 1)
        chg_1m = _pct_change_over_bars(closes, 21)
        chg_3m = _pct_change_over_bars(closes, 63)

        if (
            not pd.isna(sma200)
            and not pd.isna(sma50)
            and curr_p > sma50 >= sma200
        ):
            trend = "STRONG BUY"
        elif not pd.isna(sma200) and curr_p > sma200:
            trend = "BULLISH"
        elif not pd.isna(rsi_val) and rsi_val < 30:
            trend = "OVERSOLD"
        elif not pd.isna(sma200) and curr_p < sma200:
            trend = "BEARISH"
        else:
            trend = "NEUTRAL"

        if not pd.isna(rsi_val) and rsi_val > 70 and trend in ("STRONG BUY", "BULLISH"):
            trend = "OVERBOUGHT"

        price_eur = (
            round(curr_p * eur_rate, 2)
            if spec["category"] != "Macro" and eur_rate
            else None
        )

        return {
            **spec,
            "status": "OK",
            "price": round(curr_p, 2),
            "price_eur": price_eur,
            "chg_1d_pct": chg_1d,
            "chg_1m_pct": chg_1m,
            "chg_3m_pct": chg_3m,
            "sma50": round(float(sma50), 2) if not pd.isna(sma50) else None,
            "sma200": round(float(sma200), 2) if not pd.isna(sma200) else None,
            "rsi": round(float(rsi_val), 1) if not pd.isna(rsi_val) else None,
            "trend": trend,
            "sparkline": [round(float(x), 2) for x in closes.tail(30).tolist()],
        }

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=len(PRECIOUS_METALS_BENCHMARKS)
    ) as executor:
        benchmarks = list(executor.map(_fetch_one, PRECIOUS_METALS_BENCHMARKS))

    by_sym = {b["symbol"]: b for b in benchmarks}
    gold = by_sym.get("GC=F", {})
    silver = by_sym.get("SI=F", {})
    platinum = by_sym.get("PL=F", {})
    gdx = by_sym.get("GDX", {})
    gdxj = by_sym.get("GDXJ", {})
    sil = by_sym.get("SIL", {})

    ratios: dict[str, Any] = {}
    signals: list[str] = []

    gold_p = gold.get("price")
    silver_p = silver.get("price")
    plat_p = platinum.get("price")

    if gold_p and silver_p and silver_p > 0:
        gsr = round(gold_p / silver_p, 2)
        ratios["gold_silver_ratio"] = gsr
        if gsr >= 80.0:
            ratios["gsr_signal"] = "Silver Cheap (>80)"
            signals.append(
                f"Gold/Silver Ratio at {gsr:.1f} (>80): Silver historically cheap vs. Gold"
            )
        elif gsr <= 65.0:
            ratios["gsr_signal"] = "Silver Rich (<65)"
        else:
            ratios["gsr_signal"] = "Balanced (65–80)"

    if gold_p and plat_p and plat_p > 0:
        ratios["gold_platinum_ratio"] = round(gold_p / plat_p, 2)

    if gdx.get("chg_1m_pct") is not None and gold.get("chg_1m_pct") is not None:
        spread = round(gdx["chg_1m_pct"] - gold["chg_1m_pct"], 2)
        ratios["gdx_gold_1m_spread"] = spread
        if gold["chg_1m_pct"] > 0 and spread <= -3.0:
            signals.append(
                f"Gold miners (GDX) lagging spot Gold by {abs(spread):.1f}% over 1M — catch-up setup"
            )

    if sil.get("chg_1m_pct") is not None and silver.get("chg_1m_pct") is not None:
        spread = round(sil["chg_1m_pct"] - silver["chg_1m_pct"], 2)
        ratios["sil_silver_1m_spread"] = spread
        if silver["chg_1m_pct"] > 0 and spread <= -3.0:
            signals.append(
                f"Silver miners (SIL) lagging spot Silver by {abs(spread):.1f}% over 1M — catch-up setup"
            )

    if gdxj.get("chg_1m_pct") is not None and gdx.get("chg_1m_pct") is not None:
        ratios["gdxj_gdx_1m_spread"] = round(gdxj["chg_1m_pct"] - gdx["chg_1m_pct"], 2)

    if gold.get("trend") in ("STRONG BUY", "BULLISH"):
        signals.append(f"Gold trend is {gold['trend']} above 200-day SMA")
    if silver.get("trend") in ("STRONG BUY", "BULLISH"):
        signals.append(f"Silver trend is {silver['trend']} above 200-day SMA")

    # Miner margin & macro rotation ratios (Gold/Oil, Gold/S&P 500, 10Y Yield, TIPS)
    oil = by_sym.get("CL=F", {})
    sp500 = by_sym.get("^GSPC", {})
    tnx = by_sym.get("^TNX", {})
    tip = by_sym.get("TIP", {})

    oil_p = oil.get("price")
    if gold_p and oil_p and oil_p > 0:
        go_ratio = round(gold_p / oil_p, 1)
        ratios["gold_oil_ratio"] = go_ratio
        if go_ratio >= 30.0:
            signals.append(
                f"Gold/Oil Ratio at {go_ratio:.1f}x (≥30): strong AISC margin tailwind for miners"
            )

    sp_p = sp500.get("price")
    if gold_p and sp_p and sp_p > 0:
        ratios["gold_sp500_ratio"] = round(gold_p / sp_p, 3)

    if tnx.get("chg_1m_pct") is not None:
        ratios["tnx_yield"] = tnx.get("price")
        ratios["tnx_1m_chg_pct"] = tnx.get("chg_1m_pct")
        if tnx["chg_1m_pct"] <= -5.0:
            signals.append(
                f"US 10Y Yield falling ({tnx['chg_1m_pct']:+.1f}% 1M): supportive for gold & miners"
            )

    if tip.get("chg_1m_pct") is not None:
        ratios["tip_1m_chg_pct"] = tip.get("chg_1m_pct")

    result = {
        "benchmarks": benchmarks,
        "by_symbol": by_sym,
        "ratios": ratios,
        "signals": signals,
        "eur_rate": eur_rate,
    }
    result["lassonde_regime"] = detect_lassonde_market_regime(result)
    return result


def calculate_metal_relative_metrics(
    stock_hist: pd.DataFrame,
    commodity: str,
    dilution_risk: str = "N/A",
    benchmark_hist: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """
    Compare a resource stock against its primary underlying commodity benchmark
    to compute 90-day metal beta, correlation, 3-month relative performance,
    and lagging divergence setup flags.
    """
    _empty = {
        "Metal Benchmark": "N/A",
        "Metal Beta (90d)": pd.NA,
        "Metal Corr (90d)": pd.NA,
        "vs Metal 3M (%)": pd.NA,
        "Metal Divergence": "N/A",
    }

    benchmark_sym = COMMODITY_BENCHMARK_MAP.get(commodity)
    if not benchmark_sym or stock_hist is None or stock_hist.empty:
        return _empty

    if benchmark_hist is None:
        benchmark_hist = _get_benchmark_history(benchmark_sym, period="1y")

    if benchmark_hist is None or benchmark_hist.empty:
        return {**_empty, "Metal Benchmark": benchmark_sym}

    s_norm = _normalize_hist_index(stock_hist)
    b_norm = _normalize_hist_index(benchmark_hist)

    if "Close" not in s_norm.columns or "Close" not in b_norm.columns:
        return {**_empty, "Metal Benchmark": benchmark_sym}

    aligned = pd.concat(
        [s_norm["Close"].rename("stock"), b_norm["Close"].rename("metal")],
        axis=1,
        join="inner",
    ).dropna()

    if len(aligned) < 20:
        return {**_empty, "Metal Benchmark": benchmark_sym}

    returns = aligned.pct_change().dropna().tail(90)
    beta_val: Any = pd.NA
    corr_val: Any = pd.NA
    if len(returns) >= 20:
        metal_var = float(returns["metal"].var())
        if metal_var > 0:
            cov = float(returns["stock"].cov(returns["metal"]))
            beta_val = round(cov / metal_var, 2)
        corr = returns["stock"].corr(returns["metal"])
        if pd.notna(corr):
            corr_val = round(float(corr), 2)

    vs_metal_3m: Any = pd.NA
    divergence = "In-Line"
    lookback = min(63, len(aligned) - 1)
    if lookback >= 20:
        s_start = float(aligned["stock"].iloc[-(lookback + 1)])
        s_end = float(aligned["stock"].iloc[-1])
        m_start = float(aligned["metal"].iloc[-(lookback + 1)])
        m_end = float(aligned["metal"].iloc[-1])
        if s_start > 0 and m_start > 0:
            s_ret = (s_end - s_start) / s_start * 100.0
            m_ret = (m_end - m_start) / m_start * 100.0
            spread = round(s_ret - m_ret, 1)
            vs_metal_3m = spread
            if m_ret > 0 and spread <= -5.0:
                if str(dilution_risk).startswith("High"):
                    divergence = "Lagging (Dilution Risk)"
                else:
                    divergence = "Lagging Metal (Setup)"
            elif spread >= 5.0:
                divergence = "Leading Metal"

    return {
        "Metal Benchmark": benchmark_sym,
        "Metal Beta (90d)": beta_val,
        "Metal Corr (90d)": corr_val,
        "vs Metal 3M (%)": vs_metal_3m,
        "Metal Divergence": divergence,
    }


def _compute_share_dilution_pct(balance_sheet: pd.DataFrame | None) -> Any:
    """Compute YoY share count dilution (%) from balance sheet share rows."""
    if not isinstance(balance_sheet, pd.DataFrame) or balance_sheet.empty:
        return pd.NA

    row = None
    for key in ("Ordinary Shares Number", "Share Issued"):
        if key in balance_sheet.index:
            row = balance_sheet.loc[key]
            break
    if row is None:
        return pd.NA

    if isinstance(row, pd.DataFrame):
        row = row.iloc[0]

    series = pd.to_numeric(row, errors="coerce").dropna()
    series = series[series > 0]
    if len(series) < 2:
        return pd.NA

    try:
        series.index = pd.to_datetime(series.index)
        series = series.sort_index(ascending=False)
    except (ValueError, TypeError):
        pass

    latest_val = float(series.iloc[0])
    latest_dt = series.index[0]
    prior_val = None

    if isinstance(latest_dt, pd.Timestamp):
        target_dt = latest_dt - pd.Timedelta(days=365)
        best_diff = None
        for dt, val in list(series.items())[1:]:
            days_apart = (latest_dt - dt).days
            if days_apart < 60:
                continue
            diff = abs((dt - target_dt).days)
            if best_diff is None or diff < best_diff:
                best_diff = diff
                prior_val = float(val)
    else:
        prior_val = float(series.iloc[-1])

    if not prior_val or prior_val <= 0:
        return pd.NA

    return round((latest_val - prior_val) / prior_val * 100.0, 1)


def _compute_burn_trend(quarterly_cashflow: pd.DataFrame | None) -> str:
    """Evaluate whether quarterly cash burn is improving, steady, accelerating, or cash-flow positive."""
    if not isinstance(quarterly_cashflow, pd.DataFrame) or quarterly_cashflow.empty:
        return "N/A"

    row = None
    for key in ("Free Cash Flow", "Operating Cash Flow"):
        if key in quarterly_cashflow.index:
            row = quarterly_cashflow.loc[key]
            break
    if row is None:
        return "N/A"

    if isinstance(row, pd.DataFrame):
        row = row.iloc[0]

    series = pd.to_numeric(row, errors="coerce").dropna()
    if len(series) < 2:
        return "N/A"

    try:
        series.index = pd.to_datetime(series.index)
        series = series.sort_index(ascending=False)
    except (ValueError, TypeError):
        pass

    recent_sum = float(series.iloc[:2].sum())
    if recent_sum >= 0:
        return "Cash Flow +"

    if len(series) < 4:
        return "Cash Burn"

    prior_sum = float(series.iloc[2:4].sum())
    recent_burn = abs(recent_sum)
    if prior_sum >= 0:
        return "Accelerating Burn"
    prior_burn = abs(prior_sum)
    if prior_burn == 0:
        return "Accelerating Burn" if recent_burn > 0 else "Cash Flow +"
    if recent_burn > prior_burn * 1.15:
        return "Accelerating Burn"
    if recent_burn < prior_burn * 0.85:
        return "Improving"
    return "Steady Burn"


def _compute_insider_signal(
    insider_purchases: pd.DataFrame | None,
    insider_transactions: pd.DataFrame | None = None,
) -> tuple[str, Any]:
    """Summarize 6-month open-market insider conviction from Yahoo Finance tables."""
    if isinstance(insider_purchases, pd.DataFrame) and not insider_purchases.empty:
        df = insider_purchases.copy()
        text_col = None
        for col in df.columns:
            if df[col].astype(str).str.contains("Purchases|Sales|Net Shares", case=False, na=False).any():
                text_col = col
                break
        if text_col is not None and "Shares" in df.columns:
            purchases_shares = 0.0
            sales_shares = 0.0
            net_shares = None
            purchases_tx = 0
            for _, r in df.iterrows():
                label = str(r[text_col]).lower()
                sh = pd.to_numeric(r.get("Shares"), errors="coerce")
                tx = pd.to_numeric(r.get("Trans"), errors="coerce")
                if "net shares" in label and pd.notna(sh):
                    net_shares = float(sh)
                elif "purchases" in label:
                    if pd.notna(sh):
                        purchases_shares = float(sh)
                    if pd.notna(tx):
                        purchases_tx = int(tx)
                elif "sales" in label and pd.notna(sh):
                    sales_shares = float(sh)
            if net_shares is None and (purchases_shares or sales_shares):
                net_shares = purchases_shares - abs(sales_shares)
            if net_shares is not None:
                if net_shares > 0:
                    sig = "Strong Buying" if purchases_tx >= 3 else "Net Buying"
                    return sig, round(net_shares)
                if net_shares < 0:
                    return "Net Selling", round(net_shares)
                return "Neutral", 0

    if isinstance(insider_transactions, pd.DataFrame) and not insider_transactions.empty:
        tx_col = next(
            (c for c in ("Transaction", "Text") if c in insider_transactions.columns),
            None,
        )
        if tx_col and "Shares" in insider_transactions.columns:
            recent = insider_transactions.head(30)
            buys = 0.0
            sells = 0.0
            buy_count = 0
            for _, r in recent.iterrows():
                desc = str(r.get(tx_col, "")).lower()
                sh = pd.to_numeric(r.get("Shares"), errors="coerce")
                if pd.isna(sh) or sh <= 0:
                    continue
                if "purchase" in desc or "buy" in desc:
                    buys += float(sh)
                    buy_count += 1
                elif "sale" in desc or "sell" in desc:
                    sells += float(sh)
            net = buys - sells
            if net > 0:
                return ("Strong Buying" if buy_count >= 3 else "Net Buying"), round(net)
            if net < 0:
                return "Net Selling", round(net)
            if buys > 0 or sells > 0:
                return "Neutral", 0

    return "N/A", pd.NA


def calculate_dilution_and_insider_signals(
    ticker_obj: Any,
    info: dict | None = None,
    fetch_statements: bool = True,
    fallback_ticker_obj: Any = None,
) -> dict[str, Any]:
    """
    Extract YoY share dilution %, quarterly cash burn trend, and 6-month
    insider buying conviction for a ticker (falling back to primary listing if needed).
    """
    held_insiders = (info or {}).get("heldPercentInsiders")
    insider_held_pct = (
        round(float(held_insiders) * 100.0, 1)
        if isinstance(held_insiders, (int, float)) and not pd.isna(held_insiders)
        else pd.NA
    )

    result: dict[str, Any] = {
        "Share Dilution 1Y (%)": pd.NA,
        "Burn Trend": "N/A",
        "Insider Signal": "N/A",
        "Insider Net Shares (6M)": pd.NA,
        "Insider Held (%)": insider_held_pct,
    }
    if not fetch_statements or (ticker_obj is None and fallback_ticker_obj is None):
        return result

    candidates = [obj for obj in (ticker_obj, fallback_ticker_obj) if obj is not None]

    for obj in candidates:
        if pd.notna(result["Share Dilution 1Y (%)"]):
            break
        try:
            q_bs = getattr(obj, "quarterly_balance_sheet", None)
            dil = _compute_share_dilution_pct(q_bs)
            if pd.isna(dil):
                ann_bs = getattr(obj, "balance_sheet", None)
                dil = _compute_share_dilution_pct(ann_bs)
            result["Share Dilution 1Y (%)"] = dil
        except (
            requests.RequestException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as e:
            logger.debug(f"Share dilution fetch failed: {e}")

    for obj in candidates:
        if result["Burn Trend"] != "N/A":
            break
        try:
            q_cf = getattr(obj, "quarterly_cashflow", None)
            result["Burn Trend"] = _compute_burn_trend(q_cf)
        except (
            requests.RequestException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as e:
            logger.debug(f"Quarterly cashflow fetch failed: {e}")

    for obj in candidates:
        if result["Insider Signal"] != "N/A":
            break
        try:
            ins_purch = getattr(obj, "insider_purchases", None)
            ins_tx = None
            if not isinstance(ins_purch, pd.DataFrame) or ins_purch.empty:
                ins_tx = getattr(obj, "insider_transactions", None)
            sig, net_sh = _compute_insider_signal(ins_purch, ins_tx)
            result["Insider Signal"] = sig
            result["Insider Net Shares (6M)"] = net_sh
        except (
            requests.RequestException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as e:
            logger.debug(f"Insider activity fetch failed: {e}")

    return result


def calculate_capital_allocation_plan(
    analysis_df: pd.DataFrame,
    portfolio_tickers: list[dict[str, Any]],
    deploy_amount_eur: float = 1000.0,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Combine analyzed metrics with portfolio holdings (shares, avg_cost, target_weight)
    to compute position values, unrealized P&L in EUR, weight drift, and a smart
    EUR capital deployment plan prioritizing underweight / high-conviction opportunities.
    """
    summary = {
        "total_value_eur": 0.0,
        "total_cost_eur": 0.0,
        "total_pnl_eur": 0.0,
        "total_pnl_pct": 0.0,
        "deploy_amount_eur": float(deploy_amount_eur or 0.0),
        "has_holdings": False,
    }
    if analysis_df is None or analysis_df.empty:
        return pd.DataFrame(), summary

    holdings_map = {
        t.get("yahoo"): {
            "shares": float(t.get("shares") or 0.0),
            "avg_cost": float(t.get("avg_cost") or 0.0),
            "target_weight": float(t.get("target_weight") or 0.0),
        }
        for t in portfolio_tickers
        if t.get("yahoo")
    }

    rows: list[dict[str, Any]] = []
    for _, row in analysis_df.iterrows():
        if row.get("Status") != "OK":
            continue
        sym = str(row.get("Yahoo Symbol", ""))
        h = holdings_map.get(sym, {"shares": 0.0, "avg_cost": 0.0, "target_weight": 0.0})
        shares = h["shares"]
        avg_cost = h["avg_cost"]
        target_w = h["target_weight"]

        curr = str(row.get("Currency", ""))
        price_local = pd.to_numeric(row.get("Price"), errors="coerce")
        price_eur_col = pd.to_numeric(row.get("Price (EUR)"), errors="coerce")
        if curr == "EUR":
            price_eur = float(price_local) if pd.notna(price_local) else 0.0
        elif pd.notna(price_eur_col):
            price_eur = float(price_eur_col)
        elif pd.notna(price_local):
            price_eur = float(price_local) * _get_eur_rate(curr)
        else:
            price_eur = 0.0

        fx_ratio = (
            price_eur / float(price_local)
            if pd.notna(price_local) and float(price_local) > 0 and price_eur > 0
            else 1.0
        )

        pos_val_eur = round(shares * price_eur, 2)
        cost_basis_eur = round(shares * avg_cost * fx_ratio, 2) if avg_cost > 0 else 0.0
        pnl_eur = (
            round(pos_val_eur - cost_basis_eur, 2) if cost_basis_eur > 0 else pd.NA
        )
        pnl_pct = (
            round((pos_val_eur - cost_basis_eur) / cost_basis_eur * 100.0, 1)
            if cost_basis_eur > 0
            else pd.NA
        )

        rows.append(
            {
                "Company": row.get("Company", sym),
                "Yahoo Symbol": sym,
                "Mining Lifecycle": row.get("Mining Lifecycle", "N/A"),
                "Commodity": row.get("Commodity", "N/A"),
                "Buy Score": pd.to_numeric(row.get("Buy Score"), errors="coerce"),
                "Dilution Risk": str(row.get("Dilution Risk", "N/A")),
                "Metal Divergence": str(row.get("Metal Divergence", "N/A")),
                "Price (EUR)": round(price_eur, 2) if price_eur > 0 else pd.NA,
                "Shares": shares,
                "Value (EUR)": pos_val_eur,
                "Cost (EUR)": cost_basis_eur,
                "P&L (EUR)": pnl_eur,
                "P&L (%)": pnl_pct,
                "Target (%)": target_w,
            }
        )

    if not rows:
        return pd.DataFrame(), summary

    plan_df = pd.DataFrame(rows)
    total_val = float(plan_df["Value (EUR)"].sum())
    total_cost = float(plan_df["Cost (EUR)"].sum())
    summary["total_value_eur"] = round(total_val, 2)
    summary["total_cost_eur"] = round(total_cost, 2)
    summary["has_holdings"] = total_val > 0 or (plan_df["Target (%)"] > 0).any()
    if total_cost > 0:
        summary["total_pnl_eur"] = round(total_val - total_cost, 2)
        summary["total_pnl_pct"] = round(
            (total_val - total_cost) / total_cost * 100.0, 1
        )

    if total_val > 0:
        plan_df["Weight (%)"] = (plan_df["Value (EUR)"] / total_val * 100.0).round(1)
    else:
        plan_df["Weight (%)"] = 0.0

    plan_df["Drift (%)"] = (plan_df["Target (%)"] - plan_df["Weight (%)"]).round(1)

    # Smart capital deployment scoring: underweight drift + Buy Score + metal catch-up
    alloc_weights: list[float] = []
    for _, r in plan_df.iterrows():
        dil = str(r["Dilution Risk"])
        if dil.startswith("High"):
            alloc_weights.append(0.0)
            continue
        score_val = float(r["Buy Score"]) if pd.notna(r["Buy Score"]) else 0.0
        drift_val = float(r["Drift (%)"]) if pd.notna(r["Drift (%)"]) else 0.0
        has_targets = (plan_df["Target (%)"] > 0).any()

        if has_targets:
            if drift_val <= 0 and score_val < 70:
                alloc_weights.append(0.0)
                continue
            w = max(drift_val, 0.0) * 2.0 + max(score_val - 50.0, 0.0) / 10.0
        else:
            if score_val < 60 and r["Metal Divergence"] != "Lagging Metal (Setup)":
                alloc_weights.append(0.0)
                continue
            w = max(score_val - 45.0, 1.0)
            if r["Metal Divergence"] == "Lagging Metal (Setup)":
                w *= 1.25
        alloc_weights.append(w)

    total_w = sum(alloc_weights)
    deploy_amt = max(0.0, float(deploy_amount_eur or 0.0))
    if total_w > 0 and deploy_amt > 0:
        suggested_eur = [round(deploy_amt * (w / total_w), 2) for w in alloc_weights]
    else:
        suggested_eur = [0.0 for _ in alloc_weights]

    plan_df["Deploy (EUR)"] = suggested_eur
    plan_df["Est. Shares"] = [
        round(eur / float(p), 2) if eur > 0 and pd.notna(p) and float(p) > 0 else 0.0
        for eur, p in zip(suggested_eur, plan_df["Price (EUR)"])
    ]
    plan_df = plan_df.sort_values(
        by=["Deploy (EUR)", "Buy Score"], ascending=[False, False], na_position="last"
    ).reset_index(drop=True)
    return plan_df, summary


_TIER_1_JURISDICTIONS = {
    "canada",
    "ontario",
    "quebec",
    "british columbia",
    "yukon",
    "saskatchewan",
    "manitoba",
    "united states",
    "nevada",
    "alaska",
    "arizona",
    "idaho",
    "utah",
    "colorado",
    "montana",
    "australia",
    "western australia",
    "finland",
    "sweden",
    "norway",
    "ireland",
    "new zealand",
}
_TIER_2_JURISDICTIONS = {
    "mexico",
    "peru",
    "chile",
    "brazil",
    "namibia",
    "botswana",
    "morocco",
    "spain",
    "portugal",
    "serbia",
    "greece",
    "fiji",
    "ecuador",
    "colombia",
    "argentina",
    "guyana",
    "suriname",
    "nicaragua",
}
_TIER_3_JURISDICTIONS = {
    "mali",
    "burkina faso",
    "niger",
    "guinea",
    "drc",
    "congo",
    "tanzania",
    "zimbabwe",
    "south africa",
    "russia",
    "belarus",
    "venezuela",
    "papua new guinea",
    "mongolia",
    "ghana",
    "ivory coast",
    "cote d'ivoire",
    "côte d'ivoire",
    "senegal",
    "turkey",
    "türkiye",
    "kazakhstan",
    "uzbekistan",
    "kyrgyzstan",
    "panama",
    "guatemala",
    "bolivia",
}


def determine_jurisdiction_risk(info: dict | None = None) -> dict[str, str]:
    """
    Estimate primary operating jurisdiction and mining risk tier from
    company summary and country metadata (zero extra network calls).
    """
    if not isinstance(info, dict) or not info:
        return {"Jurisdiction": "N/A", "Jurisdiction Tier": "N/A"}

    summary = (info.get("longBusinessSummary") or "").lower()
    country = (info.get("country") or "").strip()

    # Check if diversified royalty/major operating across many regions
    if any(
        k in summary
        for k in (
            "globally",
            "worldwide",
            "diverse portfolio of",
            "across the americas",
            "multiple jurisdictions",
        )
    ):
        return {
            "Jurisdiction": "Global / Multi",
            "Jurisdiction Tier": "Diversified",
        }

    def _find_matches(names: set[str]) -> list[str]:
        found = []
        for n in sorted(names):
            if re.search(rf"\b{re.escape(n)}\b", summary):
                found.append(n.title())
        return found

    t3 = _find_matches(_TIER_3_JURISDICTIONS)
    t2 = _find_matches(_TIER_2_JURISDICTIONS)
    t1 = _find_matches(_TIER_1_JURISDICTIONS)

    # Prefer explicit summary operating mentions over HQ country (many juniors are HQ'd in Canada)
    if t3 and not (t1 or t2):
        return {
            "Jurisdiction": ", ".join(t3[:2]),
            "Jurisdiction Tier": "Tier 3 (Elevated)",
        }
    if t3 and (t1 or t2):
        if len(t1) + len(t2) >= 2:
            return {
                "Jurisdiction": f"{', '.join((t1 + t2 + t3)[:2])}+",
                "Jurisdiction Tier": "Diversified",
            }
        return {
            "Jurisdiction": ", ".join(t3[:2]),
            "Jurisdiction Tier": "Tier 3 (Elevated)",
        }
    if t2:
        if len(t2) >= 2 or t1:
            primary = ", ".join((t2 + t1)[:2])
            return {
                "Jurisdiction": primary,
                "Jurisdiction Tier": "Tier 2 (Moderate)",
            }
        return {"Jurisdiction": t2[0], "Jurisdiction Tier": "Tier 2 (Moderate)"}
    if t1:
        return {
            "Jurisdiction": ", ".join(t1[:2]),
            "Jurisdiction Tier": "Tier 1 (Low Risk)",
        }

    if country:
        c_low = country.lower()
        if c_low in _TIER_1_JURISDICTIONS:
            return {"Jurisdiction": country, "Jurisdiction Tier": "Tier 1 (Low Risk)"}
        if c_low in _TIER_2_JURISDICTIONS:
            return {"Jurisdiction": country, "Jurisdiction Tier": "Tier 2 (Moderate)"}
        if c_low in _TIER_3_JURISDICTIONS:
            return {"Jurisdiction": country, "Jurisdiction Tier": "Tier 3 (Elevated)"}
        return {"Jurisdiction": country, "Jurisdiction Tier": "Unclassified"}

    return {"Jurisdiction": "N/A", "Jurisdiction Tier": "N/A"}


def find_duplicate_holdings(df: pd.DataFrame) -> list[dict[str, Any]]:
    """
    Detect cross-listed duplicate tickers sharing the same resolved Primary Symbol
    (e.g., RG3.MU and RGLD both resolving to RGLD).
    """
    if df is None or df.empty or "Yahoo Symbol" not in df.columns:
        return []

    groups: dict[str, list[str]] = {}
    for _, row in df.iterrows():
        sym = str(row.get("Yahoo Symbol", "")).strip()
        if not sym:
            continue
        primary = str(row.get("Primary Symbol") or "").strip()
        if not primary or primary == "N/A":
            primary = PRIMARY_SYMBOL_MAP.get(sym, sym)
        groups.setdefault(primary, []).append(sym)

    duplicates: list[dict[str, Any]] = []
    for primary, syms in sorted(groups.items()):
        unique_syms = list(dict.fromkeys(syms))
        if len(unique_syms) > 1:
            duplicates.append({"primary_symbol": primary, "symbols": unique_syms})
    return duplicates


def classify_screaming_buy(
    row: dict[str, Any],
    *,
    min_buy_score: float = 75.0,
    min_snowflake_standard: float = 20.0,
    min_snowflake_early: float = 16.0,
) -> dict[str, Any]:
    """
    Evaluate whether a stock is a multi-factor "SCREAMING BUY" confluence setup.

    Core pillars (all 4 required + no toxic red flags for SCREAMING BUY):
    1. High Buy Score (>= 75)
    2. Top Opportunity rating (excludes Value Trap Risk)
    3. High Snowflake rating (>= 20/30 standard, >= 16/24 early-stage where Dividend=0)
    4. Very Cheap valuation (or Cheap + strong FCF Yield / EV/EBITDA / Net Cash / Target Upside)

    Disqualifiers:
    - High dilution risk (< 12 mos runway)
    - Lassonde 2.0 Trajectory T3 (Peak & Decline)
    """
    lifecycle = str(row.get("Mining Lifecycle") or "")
    is_early_stage = lifecycle in ("Junior Explorer", "Developer")

    buy_score = _to_float_or_none(row.get("Buy Score"))
    snowflake = _to_float_or_none(row.get("Snowflake Score"))
    opp_rating = str(row.get("Opportunity Rating") or "")
    valuation = str(row.get("Valuation") or "")
    dilution = str(row.get("Dilution Risk") or "")
    l2_stage = str(row.get("Lassonde 2.0 Stage") or "")
    l2_traj = str(row.get("Lassonde Trajectory") or "")
    upside = _to_float_or_none(row.get("Target Upside (%)"))
    fcf_yield = _to_float_or_none(row.get("FCF Yield (%)"))
    ev_ebitda = _to_float_or_none(row.get("EV/EBITDA"))
    net_cash_pct = _to_float_or_none(row.get("Net Cash Backing (%)"))
    metal_div = str(row.get("Metal Divergence") or "")
    insider = str(row.get("Insider Signal") or "")
    buy_zone = str(row.get("In Buy Zone") or "")
    jur_tier = str(row.get("Jurisdiction Tier") or "")

    # Disqualifiers prevent false screaming buys
    disqualifiers: list[str] = []
    if dilution.startswith("High"):
        disqualifiers.append("High dilution risk")
    if l2_traj == "T3: Peak & Decline":
        disqualifiers.append("T3 Peak & Decline")
    if opp_rating == "Value Trap Risk":
        disqualifiers.append("Value Trap Risk")

    # 4 core pillars
    hit_score = buy_score is not None and buy_score >= min_buy_score
    hit_rating = opp_rating == "Top Opportunity"
    sf_threshold = min_snowflake_early if is_early_stage else min_snowflake_standard
    hit_snowflake = snowflake is not None and snowflake >= sf_threshold

    is_very_cheap = "Very Cheap" in valuation
    is_cheap_backed = "Cheap" in valuation and (
        (upside is not None and upside >= 25.0)
        or (fcf_yield is not None and fcf_yield >= 6.0)
        or (ev_ebitda is not None and 0 < ev_ebitda <= 8.0)
        or (net_cash_pct is not None and net_cash_pct >= 25.0)
    )
    hit_valuation = is_very_cheap or is_cheap_backed

    core_reasons: list[str] = []
    missing_reasons: list[str] = []

    if hit_score and buy_score is not None:
        core_reasons.append(f"Score {round(buy_score)}")
    else:
        missing_reasons.append(f"Score < {int(min_buy_score)}")

    if hit_rating:
        core_reasons.append("Top Opportunity")
    else:
        missing_reasons.append("Not Top Opportunity")

    sf_max = 24 if is_early_stage else 30
    if hit_snowflake and snowflake is not None:
        core_reasons.append(f"Snowflake {round(snowflake)}/{sf_max}")
    else:
        missing_reasons.append(f"Snowflake < {int(sf_threshold)}/{sf_max}")

    if is_very_cheap:
        core_reasons.append(valuation)
    elif is_cheap_backed:
        core_reasons.append(f"{valuation} + cash/upside")
    else:
        missing_reasons.append("Not Very Cheap")

    # Bonus precious-metals & Lassonde 2.0 catalysts
    bonus_tags: list[str] = []
    bonus_pts = 0
    if buy_zone == "BUY ZONE":
        bonus_tags.append("In Buy Zone")
        bonus_pts += 6
    if metal_div == "Lagging Metal (Setup)":
        bonus_tags.append("Metal Catch-up")
        bonus_pts += 5
    if insider in ("Strong Buying", "Net Buying"):
        bonus_tags.append(f"Insider: {insider}")
        bonus_pts += 5
    if l2_stage in (
        "Late Dev / Re-Rating",
        "Producer — T1 Growth",
        "Royalty (T1 Growth)",
    ):
        bonus_tags.append(l2_stage)
        bonus_pts += 4
    if jur_tier == "Tier 1 (Low Risk)":
        bonus_tags.append("Tier 1 Jurisdiction")
        bonus_pts += 3

    core_hits = sum([hit_score, hit_rating, hit_snowflake, hit_valuation])
    conviction_score = min(100, core_hits * 20 + bonus_pts)
    if disqualifiers:
        conviction_score = max(0, conviction_score - 25)

    if core_hits == 4 and not disqualifiers:
        tier = "SCREAMING BUY"
        summary = " · ".join(core_reasons + bonus_tags)
    elif (
        core_hits == 3
        and not disqualifiers
        and buy_score is not None
        and buy_score >= 70.0
    ):
        tier = "High Conviction"
        miss_txt = missing_reasons[0] if missing_reasons else "1 criterion"
        summary = " · ".join(core_reasons) + f" (missing: {miss_txt})"
    else:
        tier = "Standard"
        if disqualifiers:
            summary = "Blocked: " + ", ".join(disqualifiers)
        else:
            summary = " · ".join(core_reasons) if core_reasons else ""

    return {
        "Conviction": tier,
        "Conviction Score": int(conviction_score),
        "Core Criteria Hit": f"{core_hits}/4",
        "Conviction Reasons": summary,
        "Conviction Bonus": " · ".join(bonus_tags),
    }


def annotate_screaming_buys(df: pd.DataFrame) -> pd.DataFrame:
    """Attach multi-factor Screaming Buy conviction columns to an analysis DataFrame."""
    if df is None or df.empty:
        return df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()

    out = df.copy()
    records = [classify_screaming_buy(row.to_dict()) for _, row in out.iterrows()]
    conv_df = pd.DataFrame(records, index=out.index)
    for col in conv_df.columns:
        out[col] = conv_df[col]
    return out


def evaluate_alerts(
    df: pd.DataFrame, rules: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """
    Evaluate configurable buying-opportunity alert rules against analyzed results.
    """
    if df is None or df.empty:
        return []

    cfg = {
        "min_buy_score": 75,
        "max_rsi": 35.0,
        "max_vs_metal_3m": -8.0,
        "require_low_dilution": True,
        "alert_insider_buying": True,
    }
    if isinstance(rules, dict):
        cfg.update(rules)

    ok_df = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
    alerts: list[dict[str, Any]] = []

    for _, row in ok_df.iterrows():
        sym = str(row.get("Yahoo Symbol", ""))
        comp = str(row.get("Company", sym))
        dil = str(row.get("Dilution Risk", ""))
        if cfg["require_low_dilution"] and dil.startswith("High"):
            continue

        reasons: list[str] = []
        score = pd.to_numeric(row.get("Buy Score"), errors="coerce")
        if pd.notna(score) and float(score) >= float(cfg["min_buy_score"]):
            reasons.append(f"Buy Score {int(score)} ≥ {int(cfg['min_buy_score'])}")

        rsi = pd.to_numeric(row.get("RSI"), errors="coerce")
        if pd.notna(rsi) and float(rsi) <= float(cfg["max_rsi"]):
            reasons.append(f"Oversold RSI {float(rsi):.1f} ≤ {float(cfg['max_rsi']):.0f}")

        vs_m = pd.to_numeric(row.get("vs Metal 3M (%)"), errors="coerce")
        if (
            pd.notna(vs_m)
            and float(vs_m) <= float(cfg["max_vs_metal_3m"])
            and str(row.get("Metal Divergence", "")) == "Lagging Metal (Setup)"
        ):
            reasons.append(f"Lagging metal {float(vs_m):+.1f}%")

        if cfg["alert_insider_buying"] and str(row.get("Insider Signal", "")) in (
            "Strong Buying",
            "Net Buying",
        ):
            reasons.append(f"Insider: {row.get('Insider Signal')}")

        buy_target = pd.to_numeric(row.get("Buy Target"), errors="coerce")
        curr_p = pd.to_numeric(row.get("Price"), errors="coerce")
        if (
            pd.notna(buy_target)
            and float(buy_target) > 0
            and pd.notna(curr_p)
            and float(curr_p) <= float(buy_target)
        ):
            reasons.append(f"In Buy Zone ({float(curr_p):.2f} ≤ {float(buy_target):.2f})")

        if str(row.get("Conviction", "")) == "SCREAMING BUY":
            reasons.insert(0, "SCREAMING BUY (4/4 confluence)")

        if reasons:
            alerts.append(
                {
                    "Yahoo Symbol": sym,
                    "Company": comp,
                    "Buy Score": int(score) if pd.notna(score) else None,
                    "Reasons": " · ".join(reasons),
                }
            )

    alerts.sort(key=lambda a: (a["Buy Score"] or 0), reverse=True)
    return alerts


_CATALYST_TAG_KEYWORDS = {
    "Dilution / Financing": (
        "offering",
        "bought deal",
        "private placement",
        "equity raise",
        "financing",
        "warrant",
        "share issuance",
    ),
    "M&A / Deal": ("acquisition", "merger", "acquire", "stream agreement", "royalty"),
    "Earnings / Guidance": ("earnings", "results", "guidance", "production", "q1", "q2", "q3", "q4"),
    "Dividend": ("dividend", "payout", "ex-dividend"),
    "Permitting / Risk": ("halt", "suspend", "delay", "permit", "lawsuit", "strike"),
}


def _tag_headline(title: str) -> list[str]:
    low = (title or "").lower()
    return [
        tag
        for tag, kws in _CATALYST_TAG_KEYWORDS.items()
        if any(kw in low for kw in kws)
    ]


def get_ticker_catalysts(
    yahoo_symbol: str, primary_symbol: str | None = None, max_news: int = 8
) -> dict[str, Any]:
    """
    Fetch recent news headlines (with mining catalyst tags) and upcoming
    earnings/ex-dividend dates for a ticker, falling back to `primary_symbol`
    when a regional listing lacks news or calendar data.
    """
    candidates = [yahoo_symbol]
    if primary_symbol and primary_symbol != yahoo_symbol:
        candidates.append(primary_symbol)

    news_items: list[dict[str, Any]] = []
    calendar_info: dict[str, str] = {}

    for sym in candidates:
        try:
            t_obj = yf.Ticker(sym)
        except (OSError, ValueError, TypeError, RuntimeError):
            continue

        if not news_items:
            try:
                raw_news = getattr(t_obj, "news", None) or []
                if isinstance(raw_news, list):
                    for item in raw_news[:max_news]:
                        if not isinstance(item, dict):
                            continue
                        content = item.get("content") if isinstance(item.get("content"), dict) else {}
                        title = item.get("title") or content.get("title") or ""
                        if not title:
                            continue
                        link = (
                            item.get("link")
                            or (content.get("canonicalUrl") or {}).get("url")
                            or (content.get("clickThroughUrl") or {}).get("url")
                            or ""
                        )
                        publisher = (
                            item.get("publisher")
                            or (content.get("provider") or {}).get("displayName")
                            or ""
                        )
                        pub_date = content.get("pubDate") or ""
                        if not pub_date and item.get("providerPublishTime"):
                            try:
                                pub_date = pd.to_datetime(
                                    item["providerPublishTime"], unit="s", utc=True
                                ).strftime("%Y-%m-%d")
                            except (ValueError, TypeError):
                                pub_date = ""
                        elif len(str(pub_date)) >= 10:
                            pub_date = str(pub_date)[:10]

                        news_items.append(
                            {
                                "title": str(title),
                                "publisher": str(publisher),
                                "date": str(pub_date),
                                "link": str(link),
                                "tags": _tag_headline(str(title)),
                            }
                        )
            except (
                requests.RequestException,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                RuntimeError,
            ) as e:
                logger.debug(f"News fetch failed for {sym}: {e}")

        if not calendar_info:
            try:
                cal = getattr(t_obj, "calendar", None)
                if isinstance(cal, dict):
                    ed = cal.get("Earnings Date")
                    if ed:
                        first_ed = ed[0] if isinstance(ed, (list, tuple)) else ed
                        calendar_info["Earnings Date"] = str(first_ed)[:10]
                    ex_div = cal.get("Ex-Dividend Date")
                    if ex_div:
                        calendar_info["Ex-Dividend Date"] = str(ex_div)[:10]
            except (
                requests.RequestException,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                RuntimeError,
            ) as e:
                logger.debug(f"Calendar fetch failed for {sym}: {e}")

        if news_items and calendar_info:
            break

    return {
        "symbol": yahoo_symbol,
        "news": news_items,
        "calendar": calendar_info,
    }


def calculate_correlation_matrix(
    histories: dict[str, pd.DataFrame], lookback_days: int = 90
) -> pd.DataFrame:
    """
    Compute Pearson correlation matrix of daily returns across multiple symbols
    (stocks and/or metal benchmarks like GC=F, SI=F).
    """
    series_list = []
    for sym, hist in histories.items():
        if not isinstance(hist, pd.DataFrame) or hist.empty or "Close" not in hist.columns:
            continue
        s = pd.to_numeric(hist["Close"], errors="coerce").dropna().copy()
        if isinstance(s.index, pd.DatetimeIndex) and s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        if isinstance(s.index, pd.DatetimeIndex):
            s.index = s.index.normalize()
        s = s[~s.index.duplicated(keep="last")]
        if len(s) >= 10:
            series_list.append(s.rename(sym))

    if len(series_list) < 2:
        return pd.DataFrame()

    aligned = pd.concat(series_list, axis=1, join="inner").dropna()
    if len(aligned) < 10:
        return pd.DataFrame()

    returns = aligned.pct_change().dropna().tail(lookback_days)
    if len(returns) < 5:
        return pd.DataFrame()

    return returns.corr().round(2)


def annotate_buy_targets(
    df: pd.DataFrame, portfolio_tickers: list[dict[str, Any]]
) -> pd.DataFrame:
    """
    Merge user-defined `buy_target` and `notes` from portfolio JSON onto an analysis
    DataFrame, adding `Buy Target`, `In Buy Zone`, and `Notes` columns.
    """
    if df is None or df.empty:
        return df

    meta = {
        t.get("yahoo"): {
            "buy_target": float(t.get("buy_target") or 0.0),
            "notes": str(t.get("notes") or "").strip(),
        }
        for t in (portfolio_tickers or [])
        if t.get("yahoo")
    }
    out = df.copy()
    targets = []
    in_zone = []
    notes = []

    for _, row in out.iterrows():
        sym = str(row.get("Yahoo Symbol", ""))
        m = meta.get(sym, {"buy_target": 0.0, "notes": ""})
        bt = m["buy_target"]
        curr_p = pd.to_numeric(row.get("Price"), errors="coerce")
        targets.append(round(bt, 2) if bt > 0 else pd.NA)
        if bt > 0 and pd.notna(curr_p):
            in_zone.append("BUY ZONE" if float(curr_p) <= bt else f"{((float(curr_p) - bt) / bt * 100.0):+.1f}% above")
        else:
            in_zone.append("N/A")
        notes.append(m["notes"])

    out["Buy Target"] = targets
    out["In Buy Zone"] = in_zone
    out["Notes"] = notes
    return out


def calculate_portfolio_risk_metrics(
    analysis_df: pd.DataFrame, portfolio_tickers: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    Compute value-weighted exposure (by EUR invested when holdings exist,
    falling back to equal ticker counts), blended Metal Beta, and weighted ATR (%).
    """
    if analysis_df is None or analysis_df.empty:
        return {
            "weighted": False,
            "total_value_eur": 0.0,
            "blended_metal_beta": None,
            "weighted_atr_pct": None,
            "lifecycle_exposure": pd.DataFrame(),
            "commodity_exposure": pd.DataFrame(),
        }

    ok_df = (
        analysis_df[analysis_df["Status"] == "OK"].copy()
        if "Status" in analysis_df.columns
        else analysis_df.copy()
    )
    holdings_map = {
        t.get("yahoo"): float(t.get("shares") or 0.0)
        for t in (portfolio_tickers or [])
        if t.get("yahoo")
    }

    vals: list[float] = []
    for _, r in ok_df.iterrows():
        sym = str(r.get("Yahoo Symbol", ""))
        sh = holdings_map.get(sym, 0.0)
        curr = str(r.get("Currency", ""))
        p_local = pd.to_numeric(r.get("Price"), errors="coerce")
        p_eur_col = pd.to_numeric(r.get("Price (EUR)"), errors="coerce")
        if curr == "EUR" and pd.notna(p_local):
            p_eur = float(p_local)
        elif pd.notna(p_eur_col):
            p_eur = float(p_eur_col)
        else:
            p_eur = 0.0
        vals.append(sh * p_eur if sh > 0 and p_eur > 0 else 0.0)

    ok_df["_val_eur"] = vals
    total_val = float(sum(vals))
    is_weighted = total_val > 0

    def _group_exposure(col: str, exclude: tuple[str, ...]) -> pd.DataFrame:
        if col not in ok_df.columns:
            return pd.DataFrame()
        sub = ok_df[~ok_df[col].isin(exclude)].copy()
        if sub.empty:
            return pd.DataFrame()
        if is_weighted:
            grp = (
                sub.groupby(col)["_val_eur"]
                .sum()
                .reset_index(name="Value")
                .sort_values("Value", ascending=False)
            )
            return grp[grp["Value"] > 0]
        return (
            sub[col]
            .value_counts()
            .rename_axis(col)
            .reset_index(name="Value")
        )

    blended_beta = None
    if "Metal Beta (90d)" in ok_df.columns:
        b_vals = pd.to_numeric(ok_df["Metal Beta (90d)"], errors="coerce")
        valid = b_vals.notna()
        if valid.any():
            if is_weighted and ok_df.loc[valid, "_val_eur"].sum() > 0:
                w = ok_df.loc[valid, "_val_eur"]
                blended_beta = round(float((b_vals[valid] * w).sum() / w.sum()), 2)
            else:
                blended_beta = round(float(b_vals[valid].mean()), 2)

    weighted_atr = None
    if "ATR (%)" in ok_df.columns:
        a_vals = pd.to_numeric(ok_df["ATR (%)"], errors="coerce")
        valid_a = a_vals.notna()
        if valid_a.any():
            if is_weighted and ok_df.loc[valid_a, "_val_eur"].sum() > 0:
                w = ok_df.loc[valid_a, "_val_eur"]
                weighted_atr = round(float((a_vals[valid_a] * w).sum() / w.sum()), 1)
            else:
                weighted_atr = round(float(a_vals[valid_a].mean()), 1)

    return {
        "weighted": is_weighted,
        "total_value_eur": round(total_val, 2),
        "blended_metal_beta": blended_beta,
        "weighted_atr_pct": weighted_atr,
        "lifecycle_exposure": _group_exposure("Mining Lifecycle", ("N/A", "Non-Mining")),
        "commodity_exposure": _group_exposure("Commodity", ("N/A", "Non-Resource")),
    }


def _get_optional_metrics(
    info: dict,
    include_dividend: bool | None = None,
    include_market_cap: bool | None = None,
    original_ticker: str = "",
    yahoo_symbol: str = "",
) -> dict:
    """Fetch optional metrics: dividend yield, market cap, D/E, growth, margin, beta, EV/EBITDA, FCF yield, sector, business model, lifecycle, commodity, cash runway."""
    result = {}

    # Use provided flags if given, otherwise fall back to module-level defaults
    if include_dividend is None:
        include_dividend = INCLUDE_DIVIDEND_YIELD
    if include_market_cap is None:
        include_market_cap = INCLUDE_MARKET_CAP

    if include_dividend:
        div = info.get("dividendYield")
        result["Dividend Yield (%)"] = round(div * 100, 2) if div else pd.NA

    if include_market_cap:
        cap = info.get("marketCap")
        result["Market Cap"] = format_large_number(cap) if cap else pd.NA

    # Debt-to-Equity
    de = info.get("debtToEquity")
    result["D/E Ratio"] = round(de / 100, 2) if de else pd.NA

    # Revenue Growth (YoY %)
    rg = info.get("revenueGrowth")
    result["Revenue Growth (%)"] = round(rg * 100, 1) if rg is not None else pd.NA

    # Profit Margin (%)
    pm = info.get("profitMargins")
    result["Profit Margin (%)"] = round(pm * 100, 1) if pm is not None else pd.NA

    # Beta
    beta = info.get("beta")
    result["Beta"] = round(beta, 2) if beta else pd.NA

    # Mining & cash-flow valuation multiples (EV/EBITDA, FCF Yield %, P/FCF)
    ev_ebitda = info.get("enterpriseToEbitda")
    result["EV/EBITDA"] = (
        round(float(ev_ebitda), 2)
        if isinstance(ev_ebitda, (int, float))
        and not pd.isna(ev_ebitda)
        and ev_ebitda > 0
        else pd.NA
    )

    fcf = info.get("freeCashflow")
    mcap_raw = info.get("marketCap")
    if (
        isinstance(fcf, (int, float))
        and not pd.isna(fcf)
        and isinstance(mcap_raw, (int, float))
        and not pd.isna(mcap_raw)
        and mcap_raw > 0
    ):
        result["FCF Yield (%)"] = round((float(fcf) / float(mcap_raw)) * 100.0, 2)
        result["P/FCF"] = round(float(mcap_raw) / float(fcf), 2) if fcf > 0 else pd.NA
    else:
        result["FCF Yield (%)"] = pd.NA
        result["P/FCF"] = pd.NA

    # Sector
    result["Sector"] = info.get("sector", "N/A") or "N/A"

    # Business Model
    biz_model = determine_business_model(original_ticker, yahoo_symbol, info)
    result["Business Model"] = biz_model

    # Mining & Resource Taxonomy
    lifecycle = determine_mining_lifecycle(
        original_ticker, yahoo_symbol, info, business_model=biz_model
    )
    result["Mining Lifecycle"] = lifecycle

    comm_info = determine_primary_commodity(info)
    result["Commodity"] = comm_info["Commodity"]
    result["Commodity Category"] = comm_info["Commodity Category"]

    jur_info = determine_jurisdiction_risk(info)
    result["Jurisdiction"] = jur_info["Jurisdiction"]
    result["Jurisdiction Tier"] = jur_info["Jurisdiction Tier"]

    # Simply Wall St style Cash Runway & Dilution Risk
    runway_data = calculate_cash_runway(info)
    result.update(runway_data)

    return result


def _get_52w_metrics(info: dict, curr_p: float) -> dict:
    """Calculate 52-week high/low distance metrics."""
    high52 = info.get("fiftyTwoWeekHigh")
    low52 = info.get("fiftyTwoWeekLow")
    result = {}
    if high52 and not pd.isna(curr_p):
        result["52W High (%)"] = round((curr_p - high52) / high52 * 100, 1)
    else:
        result["52W High (%)"] = pd.NA
    if low52 and not pd.isna(curr_p):
        result["52W Low (%)"] = round((curr_p - low52) / low52 * 100, 1)
    else:
        result["52W Low (%)"] = pd.NA
    return result


def _calculate_entry_timing_metrics(
    hist: pd.DataFrame, curr_p: float, sma50: Any, sma200: Any
) -> dict[str, Any]:
    """Calculate volatility-normalized ATR (%) and distances to SMA50/SMA200."""
    atr_pct: Any = pd.NA
    vs_sma50: Any = pd.NA
    vs_sma200: Any = pd.NA

    if (
        isinstance(hist, pd.DataFrame)
        and not hist.empty
        and {"High", "Low", "Close"}.issubset(hist.columns)
        and len(hist) >= 15
        and pd.notna(curr_p)
        and float(curr_p) > 0
    ):
        high = pd.to_numeric(hist["High"], errors="coerce")
        low = pd.to_numeric(hist["Low"], errors="coerce")
        close = pd.to_numeric(hist["Close"], errors="coerce")
        prev_close = close.shift(1)
        tr = pd.concat(
            [
                (high - low).abs(),
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr14 = tr.ewm(alpha=1.0 / 14, min_periods=14, adjust=False).mean().iloc[-1]
        if pd.notna(atr14) and float(atr14) >= 0:
            atr_pct = round(float(atr14) / float(curr_p) * 100.0, 1)

    if pd.notna(curr_p):
        if isinstance(sma50, (int, float)) and not pd.isna(sma50) and float(sma50) > 0:
            vs_sma50 = round((float(curr_p) - float(sma50)) / float(sma50) * 100.0, 1)
        if isinstance(sma200, (int, float)) and not pd.isna(sma200) and float(sma200) > 0:
            vs_sma200 = round((float(curr_p) - float(sma200)) / float(sma200) * 100.0, 1)

    return {
        "ATR (%)": atr_pct,
        "vs SMA50 (%)": vs_sma50,
        "vs SMA200 (%)": vs_sma200,
    }


# ── Analyst consensus & Buy score calculations ──────────────────────────────


def _get_analyst_metrics(info: dict, curr_p: float) -> dict:
    """Fetch analyst consensus target price, upside potential, and recommendation."""
    target_mean = info.get("targetMeanPrice")
    rec_key = info.get("recommendationKey")
    num_analysts = info.get("numberOfAnalystOpinions")

    result = {
        "Target Price": pd.NA,
        "Target Upside (%)": pd.NA,
        "Recommendation": "N/A",
    }

    if (
        target_mean is not None
        and isinstance(target_mean, (int, float))
        and target_mean > 0
    ):
        target_val = float(target_mean)
        # Convert primary listing target currency to trading currency when enriched across listings
        if info.get("_targetFromPrimary"):
            target_curr = info.get("_primaryCurrency")
            trade_curr = info.get("currency")
            if target_curr and trade_curr and target_curr != trade_curr:
                rate_target_eur = _get_eur_rate(target_curr)
                rate_trade_eur = _get_eur_rate(trade_curr)
                if rate_target_eur > 0 and rate_trade_eur > 0:
                    target_val = target_val * (rate_target_eur / rate_trade_eur)

        result["Target Price"] = round(target_val, 2)
        if not pd.isna(curr_p) and curr_p > 0:
            upside = ((target_val - curr_p) / curr_p) * 100
            result["Target Upside (%)"] = round(upside, 1)

    if rec_key and isinstance(rec_key, str) and rec_key != "none":
        rec_clean = rec_key.replace("_", " ").title()
        if num_analysts and isinstance(num_analysts, int) and num_analysts > 0:
            result["Recommendation"] = f"{rec_clean} ({num_analysts})"
        else:
            result["Recommendation"] = rec_clean

    return result


def _calculate_buy_score(metrics: dict) -> tuple[int, str, list[str], list[str]]:
    """
    Compute a composite 0-100 Buying Opportunity Score, rating label,
    and lists of identified strengths and risk flags.

    Adapts weighting to the Lassonde Curve `Mining Lifecycle`:
    - Junior Explorer / Developer: rewards Net Cash Backing, Cash Runway, low debt,
      metal-lagging setups, and analyst catalysts rather than penalizing missing P/E or margins.
    - Producer / Royalty & Streaming: incorporates EV/EBITDA and FCF Yield (%) alongside P/E,
      margins, balance sheet health, and metal-relative positioning.
    - Non-Mining / Generic: classic 4-pillar equity scoring (25 pts each).
    """
    score = 0
    strengths = []
    risks = []

    lifecycle = str(metrics.get("Mining Lifecycle", ""))
    biz_model = str(metrics.get("Business Model", ""))
    pe = metrics.get("P/E (KGV)")
    ev_ebitda = metrics.get("EV/EBITDA")
    fcf_yield = metrics.get("FCF Yield (%)")
    val_status = str(metrics.get("Valuation", ""))
    trend = str(metrics.get("Trend", ""))
    rsi = metrics.get("RSI")
    de = metrics.get("D/E Ratio")
    margin = metrics.get("Profit Margin (%)")
    growth = metrics.get("Revenue Growth (%)")
    upside = metrics.get("Target Upside (%)")
    rec = str(metrics.get("Recommendation", ""))
    w52_low = metrics.get("52W Low (%)")
    dilution = str(metrics.get("Dilution Risk", ""))
    runway = metrics.get("Cash Runway (Mos)")
    net_cash_pct = metrics.get("Net Cash Backing (%)")
    metal_div = str(metrics.get("Metal Divergence", ""))
    dilution_1y = metrics.get("Share Dilution 1Y (%)")
    burn_trend = str(metrics.get("Burn Trend", ""))
    insider_sig = str(metrics.get("Insider Signal", ""))

    is_early_stage = lifecycle in ("Junior Explorer", "Developer")
    is_cashflow_miner = lifecycle in ("Producer", "Royalty & Streaming")

    # ── 1. Valuation (max 25 pts) ──
    val_pts = 0
    if is_early_stage:
        if isinstance(net_cash_pct, (int, float)) and not pd.isna(net_cash_pct):
            if net_cash_pct >= 30.0:
                val_pts += 15
            elif net_cash_pct >= 15.0:
                val_pts += 10
            elif net_cash_pct > 0:
                val_pts += 5
        if "Cheap" in val_status:
            val_pts += 10
            strengths.append("Attractive asset/book valuation")
        elif "Fair" in val_status or (
            isinstance(upside, (int, float)) and not pd.isna(upside) and upside >= 30
        ):
            val_pts += 6
    else:
        if isinstance(pe, (int, float)) and not pd.isna(pe) and pe > 0:
            if pe <= 15:
                val_pts += 18 if not is_cashflow_miner else 14
                strengths.append(f"Low P/E multiple ({pe:.1f})")
            elif pe <= 25:
                val_pts += 12 if not is_cashflow_miner else 9
            elif pe <= 35:
                val_pts += 5 if not is_cashflow_miner else 4
            else:
                risks.append(f"Elevated P/E multiple ({pe:.1f})")

            if "PEG" in val_status:
                if "Very Cheap" in val_status or "Good PEG" in val_status:
                    val_pts += 7 if not is_cashflow_miner else 5
                    strengths.append("Attractive PEG growth ratio")
                elif "High PEG" in val_status:
                    risks.append("High PEG ratio relative to growth")
        elif "Cheap" in val_status:
            val_pts += 15 if not is_cashflow_miner else 11
            strengths.append("Favorable asset/sales valuation")
        elif "Fair" in val_status:
            val_pts += 10 if not is_cashflow_miner else 7

        if is_cashflow_miner:
            if (
                isinstance(ev_ebitda, (int, float))
                and not pd.isna(ev_ebitda)
                and ev_ebitda > 0
            ):
                if ev_ebitda <= 8.0:
                    val_pts += 6
                    strengths.append(f"Attractive EV/EBITDA ({ev_ebitda:.1f}x)")
                elif ev_ebitda <= 12.0:
                    val_pts += 3
                elif ev_ebitda > 20.0:
                    risks.append(f"Rich EV/EBITDA multiple ({ev_ebitda:.1f}x)")
            if isinstance(fcf_yield, (int, float)) and not pd.isna(fcf_yield):
                if fcf_yield >= 6.0:
                    val_pts += 7
                    strengths.append(f"Strong FCF yield ({fcf_yield:.1f}%)")
                elif fcf_yield >= 3.0:
                    val_pts += 4
                elif fcf_yield < -5.0:
                    risks.append(f"Negative FCF yield ({fcf_yield:.1f}%)")
    score += min(25, val_pts)

    # ── 2. Trend & Momentum (max 25 pts) ──
    trend_pts = 0
    if trend == "STRONG BUY":
        trend_pts += 25 if not (is_early_stage or is_cashflow_miner) else 22
        strengths.append("Strong Golden Cross trend alignment")
    elif trend == "BULLISH":
        trend_pts += 18 if not (is_early_stage or is_cashflow_miner) else 16
        strengths.append("Trading above 200-day moving average")
    elif trend == "OVERSOLD":
        trend_pts += 12
        strengths.append("Oversold technical bounce potential")
    elif trend == "HOLD":
        trend_pts += 8
    elif trend == "BEARISH":
        risks.append("Downtrend below 200-day moving average")

    if isinstance(rsi, (int, float)) and not pd.isna(rsi):
        if 30 <= rsi <= 55:
            trend_pts += 5
        elif rsi > 70:
            risks.append(f"Overbought RSI ({rsi:.1f})")

    if metal_div == "Lagging Metal (Setup)":
        trend_pts += 5
        strengths.append("Lagging rising spot metal — catch-up setup")
    elif metal_div == "Leading Metal":
        trend_pts += 2
    score += min(25, trend_pts)

    # ── 3. Financial Health & Quality (max 25 pts) ──
    health_pts = 0
    if is_early_stage:
        if "Cash Flow +" in dilution:
            health_pts += 15
        elif isinstance(runway, (int, float)) and not pd.isna(runway):
            if runway >= 36.0:
                health_pts += 15
            elif runway >= 24.0:
                health_pts += 12
            elif runway >= 12.0:
                health_pts += 7

        if isinstance(de, (int, float)) and not pd.isna(de):
            if de <= 0.3:
                health_pts += 10
                strengths.append(f"Minimal leverage (D/E {de:.2f})")
            elif de <= 0.8:
                health_pts += 6
            elif de > 1.5:
                risks.append(f"Elevated debt-to-equity ({de:.2f})")
        elif "High" not in dilution:
            health_pts += 5
    else:
        if isinstance(de, (int, float)) and not pd.isna(de):
            if de <= 0.8:
                health_pts += 10
                strengths.append(f"Conservative debt profile (D/E {de:.2f})")
            elif de <= 1.5:
                health_pts += 6
            else:
                risks.append(f"Elevated debt-to-equity ({de:.2f})")

        margin_high = 35.0 if biz_model == "Royalty & Streaming" else 20.0
        margin_mid = 18.0 if biz_model == "Royalty & Streaming" else 8.0
        if isinstance(margin, (int, float)) and not pd.isna(margin):
            if margin >= margin_high:
                health_pts += 10
                strengths.append(f"High profit margin ({margin:.1f}%)")
            elif margin >= margin_mid:
                health_pts += 6
            elif margin < 0:
                risks.append(f"Negative profit margin ({margin:.1f}%)")

        if isinstance(growth, (int, float)) and not pd.isna(growth):
            if growth >= 15.0:
                health_pts += 5
                strengths.append(f"Strong YoY revenue expansion ({growth:.1f}%)")
            elif growth >= 0:
                health_pts += 3
            else:
                risks.append(f"Contracting revenue ({growth:.1f}%)")
    score += min(25, health_pts)

    # ── 4. Catalysts & Margin of Safety (max 25 pts) ──
    cat_pts = 0
    if isinstance(upside, (int, float)) and not pd.isna(upside):
        if upside >= 30.0:
            cat_pts += 15
            strengths.append(f"Significant analyst upside (+{upside:.1f}%)")
        elif upside >= 15.0:
            cat_pts += 10
            strengths.append(f"Moderate analyst upside (+{upside:.1f}%)")
        elif upside > 0:
            cat_pts += 5
        else:
            risks.append(f"Trading above analyst target ({upside:.1f}%)")

    if any(k in rec.lower() for k in ["strong buy", "buy"]):
        cat_pts += 10
        strengths.append(f"Consensus recommendation: {rec}")

    if isinstance(w52_low, (int, float)) and not pd.isna(w52_low) and w52_low <= 10.0:
        cat_pts += 5
        strengths.append("Trading near 52-week support")

    if insider_sig == "Strong Buying":
        cat_pts += 5
        strengths.append("Strong insider open-market buying (6M)")
    elif insider_sig == "Net Buying":
        cat_pts += 3
        strengths.append("Net insider buying (6M)")
    score += min(25, cat_pts)

    # ── Value Trap Detection (skip negative-margin flag for pre-revenue explorers) ──
    is_value_trap = False
    if not is_early_stage and "Cheap" in val_status and trend in ["BEARISH", "HOLD"]:
        red_flags = 0
        if isinstance(de, (int, float)) and not pd.isna(de) and de > 2.0:
            red_flags += 1
        if isinstance(margin, (int, float)) and not pd.isna(margin) and margin < 0:
            red_flags += 1
        if isinstance(growth, (int, float)) and not pd.isna(growth) and growth < -10.0:
            red_flags += 1
        if red_flags >= 1:
            is_value_trap = True
            risks.insert(
                0,
                "⚠️ Value Trap Risk: Low valuation accompanied by weak fundamentals & downtrend",
            )
            score = max(0, score - 20)

    # ── Mining & Dilution Risk Adjustments ──
    if dilution.startswith("High"):
        if isinstance(runway, (int, float)) and not pd.isna(runway):
            risks.insert(
                0, f"⚠️ High Dilution Risk: Cash runway < 12 mos ({runway:.0f} mos)"
            )
        else:
            risks.insert(0, "⚠️ High Dilution Risk: Cash runway < 12 mos")
        score = max(0, score - 15)
    elif isinstance(runway, (int, float)) and not pd.isna(runway) and runway >= 24.0:
        strengths.append(f"Strong cash runway ({runway:.0f} mos)")

    if (
        isinstance(net_cash_pct, (int, float))
        and not pd.isna(net_cash_pct)
        and net_cash_pct >= 20.0
    ):
        strengths.append(
            f"Significant net cash backing ({net_cash_pct:.1f}% of market cap)"
        )

    if isinstance(dilution_1y, (int, float)) and not pd.isna(dilution_1y):
        if dilution_1y <= 2.0:
            score = min(100, score + 3)
            strengths.append(f"Disciplined share count ({dilution_1y:+.1f}% YoY)")
        elif dilution_1y > 20.0:
            score = max(0, score - 8)
            risks.insert(
                0, f"⚠️ Heavy Share Dilution (+{dilution_1y:.1f}% YoY shares)"
            )

    if burn_trend == "Accelerating Burn":
        score = max(0, score - 4)
        risks.append("Accelerating quarterly cash burn")
    elif burn_trend == "Improving" and is_early_stage:
        strengths.append("Improving quarterly cash burn")

    jur_tier = str(metrics.get("Jurisdiction Tier", ""))
    if jur_tier == "Tier 3 (Elevated)":
        jur_name = metrics.get("Jurisdiction", "Higher-Risk Region")
        risks.append(f"Elevated jurisdiction risk ({jur_name})")

    # Overall Opportunity Rating
    if is_value_trap:
        rating = "Value Trap Risk"
    elif score >= 75:
        rating = "Top Opportunity"
    elif score >= 60:
        rating = "Good Opportunity"
    elif score >= 40:
        rating = "Watchlist"
    else:
        rating = "Unfavorable"

    return score, rating, strengths, risks


def calculate_snowflake_scores(metrics: dict) -> dict[str, Any]:
    """
    Calculate 5-pillar Simply Wall St style scores (0-6 each):
    - Value (0-6): P/E multiple, PEG/Valuation status, Net Cash Backing, and Target Upside.
    - Future (0-6): Revenue growth, consensus recommendation, and analyst upside.
    - Past (0-6): Operating profit margins, dual-SMA trend momentum, and 52W high proximity.
    - Health (0-6): Balance sheet leverage (D/E), Cash Runway (for explorers), operating profitability, and beta.
    - Dividend (0-6): Dividend yield and payout sustainability from net margin.
    Total: 0-30 points.
    """
    scores = {"Value": 0, "Future": 0, "Past": 0, "Health": 0, "Dividend": 0}

    lifecycle = str(metrics.get("Mining Lifecycle", ""))
    pe = metrics.get("P/E (KGV)")
    val = str(metrics.get("Valuation", ""))
    upside = metrics.get("Target Upside (%)")
    rev_growth = metrics.get("Revenue Growth (%)")
    rec = str(metrics.get("Recommendation", "")).lower()
    margin = metrics.get("Profit Margin (%)")
    trend = str(metrics.get("Trend", ""))
    w52_high = metrics.get("52W High (%)")
    biz_model = str(metrics.get("Business Model", ""))
    de = metrics.get("D/E Ratio")
    beta = metrics.get("Beta")
    div_yield = metrics.get("Dividend Yield (%)")

    # ── Tailored evaluation for pre-revenue Junior Explorers & Developers ──
    if lifecycle in ["Junior Explorer", "Developer"]:
        # 1. Value (0-6): Net Cash backing & Target Upside
        v_pts = 0
        net_cash_pct = metrics.get("Net Cash Backing (%)")
        if isinstance(net_cash_pct, (int, float)) and not pd.isna(net_cash_pct):
            if net_cash_pct >= 25.0:
                v_pts += 3
            elif net_cash_pct >= 10.0:
                v_pts += 2
            elif net_cash_pct > 0:
                v_pts += 1

        if isinstance(upside, (int, float)) and not pd.isna(upside):
            if upside >= 30.0:
                v_pts += 2
            elif upside >= 15.0:
                v_pts += 1

        if "Cheap" in val:
            v_pts += 1
        scores["Value"] = min(6, v_pts)

        # 2. Future (0-6): Discovery potential, Analyst Target Upside & Recommendation
        f_pts = 0
        if isinstance(upside, (int, float)) and not pd.isna(upside):
            if upside >= 35.0:
                f_pts += 3
            elif upside >= 15.0:
                f_pts += 2
            elif upside > 0:
                f_pts += 1

        if any(k in rec for k in ["strong buy", "buy"]):
            f_pts += 2
        elif "hold" in rec:
            f_pts += 1

        if trend in ["STRONG BUY", "BULLISH"]:
            f_pts += 1
        scores["Future"] = min(6, f_pts)

        # 3. Past / Momentum (0-6): Dual-SMA trend alignment & 52W high proximity
        p_pts = 0
        if trend in ["STRONG BUY", "BULLISH"]:
            p_pts += 3
        elif trend == "HOLD":
            p_pts += 1

        if isinstance(w52_high, (int, float)) and not pd.isna(w52_high):
            if w52_high >= -15.0:
                p_pts += 2
            elif w52_high >= -35.0:
                p_pts += 1

        if isinstance(margin, (int, float)) and not pd.isna(margin) and margin > 0:
            p_pts += 1
        scores["Past"] = min(6, p_pts)

        # 4. Financial Health (0-6): Cash Runway, Net Cash & Low Debt Overhang
        h_pts = 0
        runway = metrics.get("Cash Runway (Mos)")
        dilution_r = str(metrics.get("Dilution Risk", ""))
        if isinstance(runway, (int, float)) and not pd.isna(runway):
            if runway >= 24.0:
                h_pts += 3
            elif runway >= 12.0:
                h_pts += 2
            elif runway >= 6.0:
                h_pts += 1
        elif "Cash Flow +" in dilution_r:
            h_pts += 3

        net_cash = metrics.get("Net Cash")
        if (
            isinstance(net_cash, (int, float))
            and not pd.isna(net_cash)
            and net_cash > 0
        ):
            h_pts += 2

        if isinstance(de, (int, float)) and not pd.isna(de) and de <= 0.3:
            h_pts += 1
        if isinstance(beta, (int, float)) and not pd.isna(beta) and beta <= 1.2:
            h_pts += 1
        scores["Health"] = min(6, h_pts)

        # 5. Dividend (0-6): 0 for early stage exploration/development
        scores["Dividend"] = 0
        scores["Total"] = sum(scores.values())
        return scores

    # ── Standard evaluation for Producers, Royalty & Operating Companies ──
    # ── 1. Value (0-6) ──
    v_pts = 0
    if "Cheap" in val:
        v_pts += 3
    elif "Fair" in val:
        v_pts += 2
    elif "Expensive" in val:
        v_pts += 0
    else:
        v_pts += 1

    if isinstance(pe, (int, float)) and not pd.isna(pe):
        if 0 < pe <= 15:
            v_pts += 2
        elif 15 < pe <= 25:
            v_pts += 1

    if isinstance(upside, (int, float)) and not pd.isna(upside) and upside >= 15:
        v_pts += 1
    scores["Value"] = min(6, v_pts)

    # ── 2. Future Growth (0-6) ──
    f_pts = 0
    if isinstance(rev_growth, (int, float)) and not pd.isna(rev_growth):
        if rev_growth >= 20:
            f_pts += 3
        elif rev_growth >= 10:
            f_pts += 2
        elif rev_growth > 0:
            f_pts += 1

    if any(k in rec for k in ["strong buy", "buy"]):
        f_pts += 2
    elif "hold" in rec:
        f_pts += 1

    if isinstance(upside, (int, float)) and not pd.isna(upside) and upside >= 25:
        f_pts += 1
    scores["Future"] = min(6, f_pts)

    # ── 3. Past Performance (0-6) ──
    p_pts = 0
    margin_threshold = 40.0 if biz_model == "Royalty & Streaming" else 15.0
    if isinstance(margin, (int, float)) and not pd.isna(margin):
        if margin >= margin_threshold:
            p_pts += 3
        elif margin >= (margin_threshold / 2):
            p_pts += 2
        elif margin > 0:
            p_pts += 1

    if trend in ["STRONG BUY", "BULLISH"]:
        p_pts += 2
    elif trend == "HOLD":
        p_pts += 1

    if isinstance(w52_high, (int, float)) and not pd.isna(w52_high) and w52_high >= -15:
        p_pts += 1
    scores["Past"] = min(6, p_pts)

    # ── 4. Financial Health (0-6) ──
    h_pts = 0
    if biz_model == "Royalty & Streaming":
        h_pts += 3
    elif isinstance(de, (int, float)) and not pd.isna(de):
        if de <= 0.4:
            h_pts += 3
        elif de <= 1.0:
            h_pts += 2
        elif de <= 1.8:
            h_pts += 1

    if isinstance(margin, (int, float)) and not pd.isna(margin) and margin > 0:
        h_pts += 2

    if isinstance(beta, (int, float)) and not pd.isna(beta) and beta <= 1.1:
        h_pts += 1
    scores["Health"] = min(6, h_pts)

    # ── 5. Dividend (0-6) ──
    d_pts = 0
    if isinstance(div_yield, (int, float)) and not pd.isna(div_yield) and div_yield > 0:
        if div_yield >= 4.0:
            d_pts += 4
        elif div_yield >= 2.0:
            d_pts += 3
        else:
            d_pts += 2
        if isinstance(margin, (int, float)) and not pd.isna(margin) and margin > 10:
            d_pts += 2
    scores["Dividend"] = min(6, d_pts)

    scores["Total"] = sum(
        scores[k] for k in ["Value", "Future", "Past", "Health", "Dividend"]
    )
    return scores


# ── Main data fetcher ────────────────────────────────────────────────────────


def get_financial_metrics(ticker_tuple: tuple[str, str]) -> dict:
    """
    Fetch data from Yahoo Finance and compute all metrics for one ticker.
    Expects (original_ticker, yahoo_symbol) tuple.
    Implements retry logic.
    """
    original_ticker, yahoo_symbol = ticker_tuple

    _empty = {
        "Original Ticker": original_ticker,
        "Yahoo Symbol": yahoo_symbol,
        "Primary Symbol": PRIMARY_SYMBOL_MAP.get(original_ticker)
        or PRIMARY_SYMBOL_MAP.get(yahoo_symbol)
        or yahoo_symbol,
        "Company": "N/A",
        "Price": pd.NA,
        "SMA200": pd.NA,
        "SMA50": pd.NA,
        "ATR (%)": pd.NA,
        "vs SMA50 (%)": pd.NA,
        "vs SMA200 (%)": pd.NA,
        "RSI": pd.NA,
        "P/E (KGV)": pd.NA,
        "Trend": "N/A",
        "ATH/ATL": "N/A",
        "Valuation": "N/A",
        "Buy Score": pd.NA,
        "Opportunity Rating": "N/A",
        "Snowflake Score": pd.NA,
        "Snowflake Details": {},
        "Target Price": pd.NA,
        "Target Upside (%)": pd.NA,
        "Recommendation": "N/A",
        "Currency": "N/A",
        "Price (EUR)": pd.NA,
        "52W High (%)": pd.NA,
        "52W Low (%)": pd.NA,
        "D/E Ratio": pd.NA,
        "Revenue Growth (%)": pd.NA,
        "Profit Margin (%)": pd.NA,
        "Beta": pd.NA,
        "Sector": "N/A",
        "Business Model": "N/A",
        "Mining Lifecycle": "N/A",
        "Commodity": "N/A",
        "Commodity Category": "N/A",
        "Jurisdiction": "N/A",
        "Jurisdiction Tier": "N/A",
        "Total Cash": pd.NA,
        "Total Debt": pd.NA,
        "Net Cash": pd.NA,
        "Annual Cash Burn": pd.NA,
        "Cash Runway (Mos)": pd.NA,
        "Dilution Risk": "N/A",
        "Cash Backing (%)": pd.NA,
        "Net Cash Backing (%)": pd.NA,
        "EV/EBITDA": pd.NA,
        "FCF Yield (%)": pd.NA,
        "P/FCF": pd.NA,
        "Metal Benchmark": "N/A",
        "Metal Beta (90d)": pd.NA,
        "Metal Corr (90d)": pd.NA,
        "vs Metal 3M (%)": pd.NA,
        "Metal Divergence": "N/A",
        "Share Dilution 1Y (%)": pd.NA,
        "Burn Trend": "N/A",
        "Insider Signal": "N/A",
        "Insider Net Shares (6M)": pd.NA,
        "Insider Held (%)": pd.NA,
        "Key Strengths": "",
        "Key Risks": "",
    }
    if INCLUDE_DIVIDEND_YIELD:
        _empty["Dividend Yield (%)"] = pd.NA
    if INCLUDE_MARKET_CAP:
        _empty["Market Cap"] = pd.NA

    company_name = "N/A"
    info = {}

    try:
        ticker_obj = yf.Ticker(yahoo_symbol)
        raw_info = ticker_obj.info
        info = _enrich_stock_info(original_ticker, yahoo_symbol, raw_info, ticker_obj)
        company_name = info.get("longName") or info.get("shortName", "N/A")
    except Exception as e:
        logger.warning(f"[{original_ticker}] Info fetch failed: {e}", exc_info=True)
        return {**_empty, "Company": company_name, "Status": f"Info fetch failed: {e}"}

    primary_sym = info.get("_primarySymbol")
    primary_ticker_obj = None
    if primary_sym and primary_sym != yahoo_symbol:
        _, primary_ticker_obj = _get_cached_primary_ticker(primary_sym)

    # Read config values at call time so tests can patch `financial_analyzer.config`
    sma_period = config.getint("General", "sma_period", fallback=SMA_PERIOD)
    sma_short_period = config.getint(
        "General", "sma_short_period", fallback=SMA_SHORT_PERIOD
    )
    rsi_period = config.getint("General", "rsi_period", fallback=RSI_PERIOD)
    kgv_max = config.getint("General", "kgv_max_threshold", fallback=KGV_MAX_THRESHOLD)
    history_period = config.get("General", "history_period", fallback=HISTORY_PERIOD)
    retries_local = config.getint("General", "retries", fallback=RETRIES)
    retry_delay_local = config.getint(
        "General", "retry_delay_seconds", fallback=RETRY_DELAY_SECONDS
    )
    ath_threshold = config.getint(
        "General", "ath_atl_threshold_percent", fallback=ATH_ATL_THRESHOLD_PERCENT
    )
    try:
        pe_cheap = config.getfloat("General", "pe_cheap_threshold")
    except TypeError:
        pe_cheap = PE_CHEAP_THRESHOLD
    try:
        pe_expensive = config.getfloat("General", "pe_expensive_threshold")
    except TypeError:
        pe_expensive = PE_EXPENSIVE_THRESHOLD
    try:
        peg_max = config.getfloat("General", "peg_max_threshold")
    except TypeError:
        peg_max = PEG_MAX_THRESHOLD
    # Respect test mocks that patch config.getboolean without fallback
    include_dividend = (
        config.getboolean("Metrics", "include_dividend_yield")
        if hasattr(config, "getboolean")
        else INCLUDE_DIVIDEND_YIELD
    )
    include_marketcap = (
        config.getboolean("Metrics", "include_market_cap")
        if hasattr(config, "getboolean")
        else INCLUDE_MARKET_CAP
    )

    for attempt in range(retries_local):
        try:
            hist_short = ticker_obj.history(period=history_period)
            hist_max = ticker_obj.history(period="max")

            if hist_short.empty or len(hist_short) < sma_period:
                logger.warning(
                    f"[{original_ticker}] Insufficient data (attempt {attempt + 1}/{retries_local})."
                )
                return {
                    **_empty,
                    "Company": company_name,
                    "Trend": "HOLD",
                    "Status": "Insufficient data (delisted or wrong symbol?)",
                }

            curr_p = hist_short["Close"].iloc[-1]
            currency = info.get("currency", "N/A") or "N/A"
            eur_rate = _get_eur_rate(currency)
            price_eur = round(curr_p * eur_rate, 2) if not pd.isna(curr_p) else pd.NA

            sma200 = _calculate_sma(hist_short, sma_period)
            sma50 = _calculate_sma(hist_short, sma_short_period)
            rsi_reported = _calculate_rsi(hist_short, rsi_period)
            # For trend decisions, only use RSI if we have a full period available
            rsi_for_trend = rsi_reported if len(hist_short) >= rsi_period + 1 else pd.NA
            pe_v = _calculate_pe_ratio(info, curr_p)
            ath_atl = _determine_ath_atl_status(hist_max, curr_p, ath_threshold)
            valuation = _determine_valuation_status(
                pe_v, info, pe_cheap, pe_expensive, peg_max
            )
            trend = _determine_trend_status(
                curr_p, sma200, sma50, rsi_for_trend, pe_v, kgv_max
            )
            optional = _get_optional_metrics(
                info,
                include_dividend,
                include_marketcap,
                original_ticker,
                yahoo_symbol,
            )
            w52 = _get_52w_metrics(info, curr_p)
            entry_timing = _calculate_entry_timing_metrics(
                hist_short, curr_p, sma50, sma200
            )
            analyst = _get_analyst_metrics(info, curr_p)
            metal_rel = calculate_metal_relative_metrics(
                hist_short,
                str(optional.get("Commodity", "N/A")),
                dilution_risk=str(optional.get("Dilution Risk", "N/A")),
            )
            is_resource_stock = optional.get("Commodity") not in ("N/A", "Non-Resource")
            dilution_insider = calculate_dilution_and_insider_signals(
                ticker_obj,
                info=info,
                fetch_statements=is_resource_stock,
                fallback_ticker_obj=primary_ticker_obj,
            )

            interim = {
                "Price": curr_p,
                "P/E (KGV)": pe_v,
                "Valuation": valuation,
                "Trend": trend,
                "RSI": rsi_reported,
                **w52,
                **entry_timing,
                **optional,
                **analyst,
                **metal_rel,
                **dilution_insider,
            }
            buy_score, opp_rating, strengths, risks = _calculate_buy_score(interim)
            snowflake_metrics = {
                **interim,
                "Business Model": optional.get("Business Model", ""),
                "Mining Lifecycle": optional.get("Mining Lifecycle", ""),
            }
            snowflake = calculate_snowflake_scores(snowflake_metrics)

            result = {
                "Original Ticker": original_ticker,
                "Yahoo Symbol": yahoo_symbol,
                "Primary Symbol": info.get("_primarySymbol") or yahoo_symbol,
                "Company": company_name,
                "Price": round(curr_p, 2) if not pd.isna(curr_p) else pd.NA,
                "Currency": currency,
                "Price (EUR)": price_eur if currency != "EUR" else pd.NA,
                "SMA200": round(sma200, 2) if not pd.isna(sma200) else pd.NA,
                "SMA50": round(sma50, 2) if not pd.isna(sma50) else pd.NA,
                **entry_timing,
                "RSI": rsi_reported,
                "P/E (KGV)": (
                    round(pe_v, 2)
                    if isinstance(pe_v, (int, float)) and not pd.isna(pe_v)
                    else pd.NA
                ),
                "Trend": trend,
                "ATH/ATL": ath_atl,
                "Valuation": valuation,
                "Buy Score": buy_score,
                "Opportunity Rating": opp_rating,
                "Snowflake Score": snowflake["Total"],
                "Snowflake Details": snowflake,
                **analyst,
                **w52,
                **optional,
                **metal_rel,
                **dilution_insider,
                "Key Strengths": "; ".join(strengths),
                "Key Risks": "; ".join(risks),
                "Status": "OK",
            }
            return result

        except Exception as e:
            logger.exception(
                f"[{original_ticker}] Error attempt {attempt + 1}/{retries_local}"
            )
            if attempt < retries_local - 1:
                time.sleep(retry_delay_local)
            else:
                return {
                    **_empty,
                    "Company": company_name,
                    "Status": f"Failed after {retries_local} attempts: {e}",
                }

    return {**_empty, "Company": company_name, "Status": "Unknown error"}


# ── Batch analyzer ─────────────────────────────────────────────────────────


def analyze_tickers(ticker_tuples_list: list[tuple[str, str]]) -> pd.DataFrame:
    """
    Analyze a list of (original_ticker, yahoo_symbol) tuples in parallel.
    Returns a sorted DataFrame with all metrics.
    """
    if not ticker_tuples_list:
        logger.warning("No tickers provided.")
        return pd.DataFrame()

    max_workers = config.getint("General", "max_workers", fallback=MAX_WORKERS)
    num_tickers = len(ticker_tuples_list)

    if max_workers > 1 and num_tickers > 1:
        workers = min(max_workers, num_tickers)
        logger.info(f"Analyzing {num_tickers} tickers in parallel ({workers} workers).")
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            results = list(
                tqdm(
                    executor.map(get_financial_metrics, ticker_tuples_list),
                    total=num_tickers,
                    desc="Processing tickers",
                )
            )
    else:
        logger.info(f"Analyzing {num_tickers} tickers (sequential).")
        results = []
        for ticker_tuple in tqdm(ticker_tuples_list, desc="Processing tickers"):
            res = get_financial_metrics(ticker_tuple)
            results.append(res)

    df = pd.DataFrame(results)

    sort_column = config.get("General", "sort_by_column", fallback=SORT_BY_COLUMN)
    sort_ascending = config.getboolean(
        "General", "sort_ascending", fallback=SORT_ASCENDING
    )
    alias_map = {
        "KGV": "P/E (KGV)",
        "PE": "P/E (KGV)",
        "P/E": "P/E (KGV)",
        "Score": "Buy Score",
        "BuyScore": "Buy Score",
        "Upside": "Target Upside (%)",
        "Ticker": "Original Ticker",
        "Symbol": "Yahoo Symbol",
    }
    if sort_column in alias_map:
        sort_column = alias_map[sort_column]

    if sort_column in df.columns:
        numeric_cols = [
            "Price",
            "Price (EUR)",
            "SMA200",
            "SMA50",
            "ATR (%)",
            "vs SMA50 (%)",
            "vs SMA200 (%)",
            "RSI",
            "P/E (KGV)",
            "EV/EBITDA",
            "FCF Yield (%)",
            "P/FCF",
            "Metal Beta (90d)",
            "Metal Corr (90d)",
            "vs Metal 3M (%)",
            "Share Dilution 1Y (%)",
            "Insider Net Shares (6M)",
            "Insider Held (%)",
            "Buy Score",
            "Target Price",
            "Target Upside (%)",
            "Dividend Yield (%)",
            "52W High (%)",
            "52W Low (%)",
            "D/E Ratio",
            "Revenue Growth (%)",
            "Profit Margin (%)",
            "Beta",
        ]
        try:
            df = df.sort_values(
                by=sort_column,
                ascending=sort_ascending,
                na_position="last",
                key=lambda col: (
                    pd.to_numeric(col, errors="coerce")
                    if col.name in numeric_cols
                    else col
                ),
            )
        except Exception:
            logger.debug(
                f"Custom sort failed for column '{sort_column}', falling back to default sort",
                exc_info=True,
            )
            df = df.sort_values(
                by=sort_column, ascending=sort_ascending, na_position="last"
            )
    else:
        logger.warning(f"Sort column '{sort_column}' not found.")

    return df


def get_price_history(yahoo_symbol: str, period: str = "1y") -> pd.DataFrame:
    """
    Fetch OHLCV history for a single ticker — used by the chart view.
    Returns DataFrame with Close, SMA200, SMA50 columns added.
    """
    try:
        ticker = yf.Ticker(yahoo_symbol)
        hist = ticker.history(period=period)
        if not hist.empty:
            hist["SMA200"] = hist["Close"].rolling(window=200).mean()
            hist["SMA50"] = hist["Close"].rolling(window=50).mean()
        return hist
    except Exception:
        logger.exception(f"History fetch failed for {yahoo_symbol}")
        return pd.DataFrame()


def search_company(query: str) -> list[dict]:
    """
    Search Yahoo Finance for companies matching a name or ticker query.
    Returns a list of dicts with symbol, name, exchange, and type.
    """
    if not query or len(query.strip()) < 2:
        return []
    url = "https://query2.finance.yahoo.com/v1/finance/search"
    params = {
        "q": query.strip(),
        "lang": "en-US",
        "region": "US",
        "quotesCount": 10,
        "newsCount": 0,
        "enableFuzzyQuery": "false",
    }
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        results = []
        for q in data.get("quotes", []):
            if q.get("quoteType") in ("EQUITY", "ETF", "MUTUALFUND"):
                results.append(
                    {
                        "symbol": q.get("symbol", ""),
                        "name": (
                            q.get("longname")
                            or q.get("shortname")
                            or q.get("symbol", "")
                        ),
                        "exchange": q.get("exchDisp") or q.get("exchange", ""),
                        "type": q.get("quoteType", ""),
                    }
                )
        return results
    except Exception as e:
        logger.debug(f"Company search failed for '{query}': {e}", exc_info=True)
        return []
