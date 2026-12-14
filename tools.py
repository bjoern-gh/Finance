import portfolio_manager as pm
from financial_analyzer import (
    analyze_tickers,
    get_financial_metrics,
    get_precious_metals_macro,
    search_company,
)

# This module provides tools for the Financial Analysis Agent.
# Each function is designed to be called by an LLM to perform specific actions.


def get_portfolio_info(portfolio_name: str) -> str:
    """
    Returns the current portfolio name and a list of tickers.
    Use this to understand what stocks are currently being tracked.
    """
    data = pm.load_portfolio(portfolio_name)
    tickers = data.get("tickers", [])
    if not tickers:
        return f"Portfolio '{portfolio_name}' is empty."
    lines = [f"Portfolio: {portfolio_name} ({len(tickers)} stocks):"]
    for t in tickers:
        name = t.get("display_name") or t.get("original")
        lines.append(f"- {name} ({t.get('yahoo')})")
    return "\n".join(lines)


def get_macro_pulse_summary() -> str:
    """
    Fetches live precious metals spot prices, Gold/Silver ratio, and mining ETF spreads.
    Use this to gauge whether the broader precious metals cycle favors buying miners.
    """
    macro = get_precious_metals_macro()
    by_sym = macro.get("by_symbol", {})
    ratios = macro.get("ratios", {})
    signals = macro.get("signals", [])

    lines = ["Precious Metals Macro Pulse:"]
    for sym in ("GC=F", "SI=F", "PL=F", "GDX", "SIL", "DX-Y.NYB"):
        b = by_sym.get(sym, {})
        if b.get("status") == "OK":
            lines.append(
                f"- {b.get('name')} ({sym}): ${b.get('price')} | 1M: {b.get('chg_1m_pct')}% | Trend: {b.get('trend')}"
            )
    if "gold_silver_ratio" in ratios:
        lines.append(
            f"- Gold/Silver Ratio: {ratios['gold_silver_ratio']}x ({ratios.get('gsr_signal', '')})"
        )
    if "gdx_gold_1m_spread" in ratios:
        lines.append(f"- GDX vs Gold (1M): {ratios['gdx_gold_1m_spread']}%")
    if "sil_silver_1m_spread" in ratios:
        lines.append(f"- SIL vs Silver (1M): {ratios['sil_silver_1m_spread']}%")
    for sig in signals:
        lines.append(f"* Signal: {sig}")
    return "\n".join(lines)


def list_portfolios() -> str:
    """
    Returns a list of all available portfolio names.
    Use this to see which portfolios exist.
    """
    portfolios = pm.list_portfolios()
    if not portfolios:
        return "No portfolios found."
    return "Available portfolios: " + ", ".join(portfolios)


def get_analysis_for_ticker(ticker_tuple: tuple[str, str]) -> str:
    """
    Fetches financial metrics for a specific ticker (original_ticker, yahoo_symbol).
    Returns a summary of the metrics.
    """
    result = get_financial_metrics(ticker_tuple)
    if result.get("Status") != "OK":
        return f"Error analyzing {ticker_tuple[0]}: {result.get('Status')}"

    # Convert to a readable string for the agent
    summary = f"Metrics for {result.get('Company')} ({result.get('Yahoo Symbol')}):\n"
    summary += f"- Price: {result.get('Price')} {result.get('Currency', '')}\n"
    summary += f"- Buy Score: {result.get('Buy Score')}/100 ({result.get('Opportunity Rating')})\n"
    summary += f"- Target Upside: {result.get('Target Upside (%)')}%\n"
    summary += f"- Trend: {result.get('Trend')}\n"
    summary += f"- Valuation: {result.get('Valuation')}\n"
    summary += f"- RSI: {result.get('RSI')}\n"
    summary += f"- SMA200: {result.get('SMA200')}\n"
    summary += f"- Business Model: {result.get('Business Model')}\n"
    if result.get("Mining Lifecycle") not in (None, "N/A", "Non-Mining"):
        summary += f"- Mining Lifecycle: {result.get('Mining Lifecycle')} ({result.get('Commodity')})\n"
    if result.get("FCF Yield (%)") is not None and str(result.get("FCF Yield (%)")) != "<NA>":
        summary += f"- FCF Yield: {result.get('FCF Yield (%)')}%\n"
    if result.get("EV/EBITDA") is not None and str(result.get("EV/EBITDA")) != "<NA>":
        summary += f"- EV/EBITDA: {result.get('EV/EBITDA')}x\n"
    if result.get("Metal Divergence") not in (None, "N/A"):
        summary += f"- vs Metal 3M: {result.get('vs Metal 3M (%)')}% ({result.get('Metal Divergence')})\n"
    if (
        result.get("Share Dilution 1Y (%)") is not None
        and str(result.get("Share Dilution 1Y (%)")) != "<NA>"
    ):
        summary += f"- Share Dilution 1Y: {result.get('Share Dilution 1Y (%)')}%\n"
    if result.get("Burn Trend") not in (None, "N/A"):
        summary += f"- Burn Trend: {result.get('Burn Trend')}\n"
    if result.get("Insider Signal") not in (None, "N/A"):
        summary += f"- Insider Signal: {result.get('Insider Signal')}\n"
    return summary


def add_ticker_to_portfolio(
    portfolio_name: str, original_ticker: str, yahoo_symbol: str, display_name: str
) -> str:
    """
    Adds a new ticker to a specific portfolio.
    """
    success = pm.add_ticker(portfolio_name, original_ticker, yahoo_symbol, display_name)
    if success:
        return (
            f"Successfully added {display_name} ({yahoo_symbol}) to {portfolio_name}."
        )
    return f"Failed to add {display_name} to {portfolio_name}."


def remove_ticker_from_portfolio(portfolio_name: str, yahoo_symbol: str) -> str:
    """
    Removes a ticker from a portfolio.
    """
    pm.remove_ticker(portfolio_name, yahoo_symbol)
    return f"Successfully removed {yahoo_symbol} from {portfolio_name}."


def get_market_search(query: str) -> str:
    """
    Searches Yahoo Finance for companies matching a query.
    Returns a list of symbols and names.
    """
    if not query:
        return "Please provide a search query."

    search_results = search_company(query)
    if not search_results:
        return f"No results found for '{query}'."

    summary = f"Found {len(search_results)} matches for '{query}':\n"
    for r in search_results[:5]:
        summary += f"- {r.get('name')} ({r.get('symbol')}) - {r.get('exchange')}\n"
    return summary.strip()


def run_bulk_analysis(portfolio_name: str) -> str:
    """
    Runs a full analysis on all tickers in the specified portfolio.
    Returns a summary of the results.
    """
    data = pm.load_portfolio(portfolio_name)
    tickers = data.get("tickers", [])
    if not tickers:
        return f"Portfolio '{portfolio_name}' has no tickers to analyze."

    ticker_tuples = [
        (t.get("original", t.get("yahoo")), t.get("yahoo")) for t in tickers
    ]
    df = analyze_tickers(ticker_tuples)
    if df.empty:
        return f"No analysis results returned for '{portfolio_name}'."

    lines = [f"Analysis results for '{portfolio_name}':"]
    for _, row in df.iterrows():
        lines.append(
            f"- {row.get('Company')} ({row.get('Yahoo Symbol')}): Price={row.get('Price')}, "
            f"Buy Score={row.get('Buy Score')}/100, Trend={row.get('Trend')}, Valuation={row.get('Valuation')}"
        )
    return "\n".join(lines)


def format_opportunities_summary(
    df,
    portfolio_name: str = "",
    commodity: str = "",
    min_score: int = 60,
    exclude_high_dilution: bool = True,
    limit: int = 10,
) -> str:
    """Format ranked buying opportunities from an already-analyzed DataFrame."""
    import pandas as pd

    if df is None or df.empty:
        return "No analyzed data available."

    sub = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
    if commodity and "Commodity" in sub.columns:
        sub = sub[sub["Commodity"].astype(str).str.contains(commodity, case=False, na=False)]
    if exclude_high_dilution and "Dilution Risk" in sub.columns:
        sub = sub[~sub["Dilution Risk"].astype(str).str.startswith("High")]
    if "Buy Score" in sub.columns:
        sub["_score"] = pd.to_numeric(sub["Buy Score"], errors="coerce").fillna(0)
        sub = sub[sub["_score"] >= min_score].sort_values(by="_score", ascending=False)

    if sub.empty:
        return f"No stocks matched min_score={min_score} (commodity='{commodity or 'Any'}')."

    header = f"Top buying opportunities{f' in {portfolio_name}' if portfolio_name else ''}:"
    lines = [header]
    for _, r in sub.head(limit).iterrows():
        lines.append(
            f"- {r.get('Company')} ({r.get('Yahoo Symbol')}): "
            f"Score={r.get('Buy Score')}/100 | {r.get('Mining Lifecycle', 'N/A')} | "
            f"{r.get('Commodity', 'N/A')} | vsMetal3M={r.get('vs Metal 3M (%)', 'N/A')}% "
            f"({r.get('Metal Divergence', 'N/A')}) | Runway={r.get('Cash Runway (Mos)', 'N/A')}m | "
            f"Insider={r.get('Insider Signal', 'N/A')}"
        )
    return "\n".join(lines)


def screen_buying_opportunities(
    portfolio_name: str,
    commodity: str = "",
    min_score: int = 60,
    exclude_high_dilution: bool = True,
) -> str:
    """
    Screens a portfolio for buying opportunities matching a minimum Buy Score,
    optional commodity filter (e.g. 'Gold', 'Silver'), and dilution safety filter.
    """
    data = pm.load_portfolio(portfolio_name)
    tickers = data.get("tickers", [])
    if not tickers:
        return f"Portfolio '{portfolio_name}' has no tickers to screen."

    ticker_tuples = [
        (t.get("original", t.get("yahoo")), t.get("yahoo")) for t in tickers
    ]
    df = analyze_tickers(ticker_tuples)
    return format_opportunities_summary(
        df,
        portfolio_name=portfolio_name,
        commodity=commodity,
        min_score=min_score,
        exclude_high_dilution=exclude_high_dilution,
    )
