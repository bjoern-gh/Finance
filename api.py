import configparser
import logging

import pandas as pd
from fastapi import FastAPI, Query

import portfolio_manager as pm
import snapshot_manager as sm
from financial_analyzer import (
    analyze_tickers,
    evaluate_alerts,
    get_precious_metals_macro,
    get_ticker_catalysts,
    parse_and_convert_tickers,
    search_company,
)
from version import APP_VERSION

app = FastAPI(
    title="Financial Analyzer API",
    description="API for analyzing financial tickers using Yahoo Finance data.",
    version=APP_VERSION,
)

logger = logging.getLogger(__name__)

config = configparser.ConfigParser()
config.read("config.ini")
DEFAULT_RAW_DATA = config.get("General", "raw_data")


@app.get("/")
async def read_root():
    return {
        "message": "Welcome to the Financial Analyzer API! Visit /docs for API documentation."
    }


@app.get("/search", response_model=list[dict])
async def search_tickers(
    q: str = Query(..., min_length=2, description="Company name or ticker query"),
):
    """
    Search Yahoo Finance for companies matching a query string.
    """
    return search_company(q)


@app.get("/analyze", response_model=list[dict])
async def analyze_financial_data(
    tickers: str | None = Query(
        None,
        description=(
            "Comma-separated ticker symbols with optional exchange prefix "
            "(e.g. 'FRA:RWE,ETR:SAP,NASDAQ:AAPL,NYSE:IBM'). "
            "If not provided, uses the default list from config.ini."
        ),
    ),
):
    """
    Analyze a list of financial tickers and return computed metrics.
    """
    raw_string = tickers if tickers else DEFAULT_RAW_DATA
    logger.info(f"Analyzing tickers from string: {raw_string[:80]}...")

    # Parse raw string into (original, yahoo) tuples before passing to analyzer
    ticker_tuples = parse_and_convert_tickers(raw_string)

    if not ticker_tuples:
        logger.warning("No valid ticker symbols found in input.")
        return []

    df_results = analyze_tickers(ticker_tuples)
    return df_results.to_dict(orient="records")


@app.get("/macro", response_model=dict)
async def get_macro_pulse(
    period: str = Query(
        "1y", description="Historical window for macro benchmarks (e.g. '6mo', '1y', '2y')."
    ),
):
    """
    Return live precious metals spot/futures prices, Gold/Silver ratio,
    mining ETFs (GDX, GDXJ, SIL), and miners-vs-metal spreads.
    """
    return get_precious_metals_macro(period=period)


@app.get("/opportunities", response_model=dict)
async def screen_opportunities(
    portfolio: str | None = Query(
        None, description="Named portfolio in portfolios/ to screen."
    ),
    tickers: str | None = Query(
        None,
        description="Comma-separated ticker symbols (used when portfolio is omitted).",
    ),
    min_score: int = Query(60, ge=0, le=100, description="Minimum Buy Score (0–100)."),
    commodity: str | None = Query(
        None, description="Optional commodity filter (e.g. 'Gold', 'Silver', 'PGM')."
    ),
    lifecycle: str | None = Query(
        None,
        description="Optional Lassonde lifecycle filter (e.g. 'Producer', 'Royalty & Streaming').",
    ),
    exclude_high_dilution: bool = Query(
        True, description="Exclude stocks with High (< 12 mos) dilution risk."
    ),
):
    """
    Screen a portfolio or ticker list for ranked buying opportunities.
    """
    if portfolio:
        p_data = pm.load_portfolio(portfolio)
        ticker_tuples = [
            (t.get("original", t.get("yahoo")), t.get("yahoo"))
            for t in p_data.get("tickers", [])
        ]
    else:
        raw_string = tickers if tickers else DEFAULT_RAW_DATA
        ticker_tuples = parse_and_convert_tickers(raw_string)

    if not ticker_tuples:
        return {"count": 0, "opportunities": []}

    df = analyze_tickers(ticker_tuples)
    if df.empty:
        return {"count": 0, "opportunities": []}

    sub = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
    if exclude_high_dilution and "Dilution Risk" in sub.columns:
        sub = sub[~sub["Dilution Risk"].astype(str).str.startswith("High")]
    if commodity and "Commodity" in sub.columns:
        sub = sub[sub["Commodity"].astype(str).str.contains(commodity, case=False, na=False)]
    if lifecycle and "Mining Lifecycle" in sub.columns:
        sub = sub[
            sub["Mining Lifecycle"].astype(str).str.contains(lifecycle, case=False, na=False)
        ]
    if "Buy Score" in sub.columns:
        sub["_score"] = pd.to_numeric(sub["Buy Score"], errors="coerce").fillna(0)
        sub = sub[sub["_score"] >= min_score].sort_values(by="_score", ascending=False)
        sub = sub.drop(columns=["_score"])

    return {
        "count": len(sub),
        "opportunities": sub.to_dict(orient="records"),
    }


@app.get("/health", response_model=dict)
async def health_check():
    """Lightweight health check endpoint for container monitoring."""
    return {"status": "ok", "version": APP_VERSION}


@app.get("/catalysts/{yahoo_symbol}", response_model=dict)
async def get_catalysts_endpoint(
    yahoo_symbol: str,
    primary_symbol: str | None = Query(
        None, description="Optional primary listing fallback for news/calendar."
    ),
):
    """Return tagged news headlines and upcoming earnings/ex-dividend dates."""
    return get_ticker_catalysts(yahoo_symbol, primary_symbol=primary_symbol)


@app.get("/scan-all", response_model=dict)
async def scan_all_portfolios(
    min_score: int = Query(70, ge=0, le=100, description="Minimum Buy Score (0–100)."),
    exclude_high_dilution: bool = Query(True),
):
    """Scan unique tickers across all saved portfolios and return ranked opportunities."""
    seen: set[str] = set()
    all_tuples: list[tuple[str, str]] = []
    portfolio_names = pm.list_portfolios()
    for name in portfolio_names:
        for t in pm.load_portfolio(name).get("tickers", []):
            y = t.get("yahoo")
            if y and y not in seen:
                seen.add(y)
                all_tuples.append((t.get("original", y), y))

    if not all_tuples:
        return {"portfolios_scanned": len(portfolio_names), "count": 0, "opportunities": []}

    df = analyze_tickers(all_tuples)
    if df.empty:
        return {"portfolios_scanned": len(portfolio_names), "count": 0, "opportunities": []}

    sub = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
    if exclude_high_dilution and "Dilution Risk" in sub.columns:
        sub = sub[~sub["Dilution Risk"].astype(str).str.startswith("High")]
    if "Buy Score" in sub.columns:
        sub["_score"] = pd.to_numeric(sub["Buy Score"], errors="coerce").fillna(0)
        sub = sub[sub["_score"] >= min_score].sort_values(by="_score", ascending=False)
        sub = sub.drop(columns=["_score"])

    return {
        "portfolios_scanned": len(portfolio_names),
        "unique_tickers": len(all_tuples),
        "count": len(sub),
        "opportunities": sub.to_dict(orient="records"),
    }


@app.get("/snapshots/{portfolio}", response_model=dict)
async def get_portfolio_snapshots(portfolio: str):
    """Return historical Buy Score & Price snapshots stored for a portfolio."""
    snaps = sm.load_snapshots(portfolio)
    return {"portfolio": portfolio, "count": len(snaps), "snapshots": snaps}


@app.get("/alerts/{portfolio}", response_model=dict)
async def get_portfolio_alerts(
    portfolio: str,
    min_buy_score: int = Query(75, ge=0, le=100),
    max_rsi: float = Query(35.0, ge=0.0, le=100.0),
    max_vs_metal_3m: float = Query(-8.0),
    require_low_dilution: bool = Query(True),
):
    """Evaluate buying-opportunity alert rules against a portfolio's live data."""
    p_data = pm.load_portfolio(portfolio)
    ticker_tuples = [
        (t.get("original", t.get("yahoo")), t.get("yahoo"))
        for t in p_data.get("tickers", [])
    ]
    if not ticker_tuples:
        return {"portfolio": portfolio, "count": 0, "alerts": []}

    df = analyze_tickers(ticker_tuples)
    alerts = evaluate_alerts(
        df,
        rules={
            "min_buy_score": min_buy_score,
            "max_rsi": max_rsi,
            "max_vs_metal_3m": max_vs_metal_3m,
            "require_low_dilution": require_low_dilution,
        },
    )
    return {"portfolio": portfolio, "count": len(alerts), "alerts": alerts}
