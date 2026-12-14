import argparse
import configparser
import logging
import os
import warnings

import pandas as pd
import requests

# Suppress third-party deprecation warnings (e.g. yfinance internal inplace calls with pandas >= 3.0)
warnings.filterwarnings("ignore", category=DeprecationWarning, module="^yfinance")
warnings.filterwarnings("ignore", category=FutureWarning, module="^yfinance")
warnings.filterwarnings("ignore", message=".*inplace.*")
try:
    from pandas.errors import Pandas4Warning

    warnings.filterwarnings("ignore", category=Pandas4Warning)
except ImportError:
    pass

# Import the main analysis function and parser
import portfolio_manager as pm
from financial_analyzer import (
    analyze_tickers,
    get_precious_metals_macro,
    parse_and_convert_tickers,
)

# --- Logger Configuration ---
logger = logging.getLogger(__name__)

# --- Load Configuration ---
config = configparser.ConfigParser()
config.read("config.ini")

# General settings relevant only for output in main.py
RAW_DATA = config.get("General", "raw_data")
OUTPUT_CSV = config.getboolean("General", "output_csv")
OUTPUT_CSV_FILENAME = config.get("General", "output_csv_filename")

# Metric settings (loaded in financial_analyzer.py, here only for display columns)
INCLUDE_DIVIDEND_YIELD = config.getboolean("Metrics", "include_dividend_yield")
INCLUDE_MARKET_CAP = config.getboolean("Metrics", "include_market_cap")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run financial & precious-metals opportunity screening."
    )
    parser.add_argument(
        "--portfolio",
        type=str,
        default="",
        help="Named portfolio from portfolios/ to analyze (defaults to config.ini raw_data).",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=0,
        help="Filter printed opportunities to Buy Score >= threshold.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=0,
        help="Limit output to top N opportunities sorted by Buy Score.",
    )
    parser.add_argument(
        "--exclude-high-dilution",
        action="store_true",
        help="Exclude tickers with High (< 12 mos) dilution risk.",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Send digest via ALERT_WEBHOOK_URL or TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID.",
    )
    return parser


def format_opportunity_digest(
    df: pd.DataFrame,
    portfolio_name: str = "",
    min_score: int = 65,
    top_n: int = 10,
    exclude_high_dilution: bool = True,
    macro: dict | None = None,
) -> str:
    """Format a concise precious-metals opportunity digest for console or webhook delivery."""
    if df is None or df.empty:
        return "No analyzed stocks available."

    sub = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
    if exclude_high_dilution and "Dilution Risk" in sub.columns:
        sub = sub[~sub["Dilution Risk"].astype(str).str.startswith("High")]
    if "Buy Score" in sub.columns:
        sub["_score"] = pd.to_numeric(sub["Buy Score"], errors="coerce").fillna(0)
        sub = sub[sub["_score"] >= min_score].sort_values(by="_score", ascending=False)

    title = f"Precious Metals Opportunity Digest{f' — {portfolio_name}' if portfolio_name else ''}"
    lines = [title]
    if macro and macro.get("ratios"):
        ratios = macro["ratios"]
        gsr = ratios.get("gold_silver_ratio")
        if gsr is not None:
            lines.append(
                f"Macro: Au/Ag Ratio {gsr}x ({ratios.get('gsr_signal', '')})"
            )

    if sub.empty:
        lines.append(f"No opportunities found with Buy Score >= {min_score}.")
        return "\n".join(lines)

    for _, r in sub.head(top_n).iterrows():
        lines.append(
            f"- {r.get('Company')} ({r.get('Yahoo Symbol')}): "
            f"Score {r.get('Buy Score')}/100 | {r.get('Mining Lifecycle', 'N/A')} | "
            f"{r.get('Commodity', 'N/A')} | vsMetal3M {r.get('vs Metal 3M (%)', 'N/A')}% | "
            f"Insider {r.get('Insider Signal', 'N/A')}"
        )
    return "\n".join(lines)


def send_webhook_alert(message: str) -> bool:
    """Send digest to configured Discord/Slack webhook or Telegram bot. Returns True if sent."""
    sent = False
    webhook_url = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
    if webhook_url:
        try:
            resp = requests.post(
                webhook_url,
                json={"content": message, "text": message},
                timeout=10,
            )
            resp.raise_for_status()
            sent = True
        except requests.RequestException as e:
            logger.warning(f"Webhook delivery failed: {e}")

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat:
        try:
            resp = requests.post(
                f"https://api.telegram.org/bot{tg_token}/sendMessage",
                json={"chat_id": tg_chat, "text": message},
                timeout=10,
            )
            resp.raise_for_status()
            sent = True
        except requests.RequestException as e:
            logger.warning(f"Telegram delivery failed: {e}")

    return sent


def main(argv: list[str] | None = None):
    args = build_arg_parser().parse_args(argv if argv is not None else [])
    logger.info("Starting financial analysis application.")

    if args.portfolio:
        p_data = pm.load_portfolio(args.portfolio)
        ticker_tuples = [
            (t.get("original", t.get("yahoo")), t.get("yahoo"))
            for t in p_data.get("tickers", [])
        ]
    else:
        ticker_tuples = parse_and_convert_tickers(RAW_DATA)

    # Call the analysis function from the module
    df = analyze_tickers(ticker_tuples)

    logger.info("\n--- ANALYSIS RESULTS ---")

    if not df.empty:
        # Separate successful and failed queries
        successful_df = df[df["Status"] == "OK"].copy()
        failed_df = df[df["Status"] != "OK"].copy()

        if args.exclude_high_dilution and "Dilution Risk" in successful_df.columns:
            successful_df = successful_df[
                ~successful_df["Dilution Risk"].astype(str).str.startswith("High")
            ]
        if args.min_score > 0 and "Buy Score" in successful_df.columns:
            scores = pd.to_numeric(successful_df["Buy Score"], errors="coerce").fillna(0)
            successful_df = successful_df[scores >= args.min_score]
        if args.top > 0 and "Buy Score" in successful_df.columns:
            successful_df = successful_df.sort_values(
                by="Buy Score", ascending=False, na_position="last"
            ).head(args.top)

        if not successful_df.empty:
            logger.info("\n--- Successfully loaded tickers ---")
            display_cols = [
                "Original Ticker",
                "Yahoo Symbol",
                "Company",
                "Mining Lifecycle",
                "Commodity",
                "Buy Score",
                "Price",
                "SMA200",
                "SMA50",
                "ATR (%)",
                "RSI",
                "P/E (KGV)",
                "FCF Yield (%)",
                "vs Metal 3M (%)",
                "Metal Divergence",
                "Dilution Risk",
                "Insider Signal",
                "Trend",
                "ATH/ATL",
                "Valuation",
            ]
            if INCLUDE_DIVIDEND_YIELD:
                display_cols.append("Dividend Yield (%)")
            if INCLUDE_MARKET_CAP:
                display_cols.append("Market Cap")

            # Ensure all columns exist before selecting them
            existing_cols = [
                col for col in display_cols if col in successful_df.columns
            ]

            # Output the DataFrame as a string
            logger.info("\n" + successful_df[existing_cols].to_string(index=False))
        else:
            logger.warning("\nNo tickers were successfully loaded.")

        if args.notify:
            macro = get_precious_metals_macro()
            digest = format_opportunity_digest(
                df,
                portfolio_name=args.portfolio,
                min_score=max(65, args.min_score),
                top_n=args.top if args.top > 0 else 10,
                exclude_high_dilution=args.exclude_high_dilution or True,
                macro=macro,
            )
            send_webhook_alert(digest)

        if not failed_df.empty:
            logger.warning("\n--- Tickers with errors ---")
            error_cols = ["Original Ticker", "Yahoo Symbol", "Company", "Status"]
            existing_error_cols = [
                col for col in error_cols if col in failed_df.columns
            ]
            # Output the DataFrame as a string
            logger.warning("\n" + failed_df[existing_error_cols].to_string(index=False))
            logger.warning(f"\n({len(failed_df)} tickers could not be loaded.)")
    else:
        logger.error("No data found or errors in all queries.")

    # Optional: Save results to CSV
    if OUTPUT_CSV and not df.empty:
        try:
            df.to_csv(OUTPUT_CSV_FILENAME, index=False, encoding="utf-8")
            logger.info(f"Results successfully saved to '{OUTPUT_CSV_FILENAME}'.")
        except Exception:
            logger.exception("Error saving CSV file")


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
