import configparser
import logging

from fastapi import FastAPI, Query

from financial_analyzer import (
    analyze_tickers,
    get_precious_metals_macro,
    parse_and_convert_tickers,
    search_company,
)

app = FastAPI(
    title="Financial Analyzer API",
    description="API for analyzing financial tickers using Yahoo Finance data.",
    version="2.0.0",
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
