"""
Snapshot Manager — stores lightweight timestamped analysis snapshots per portfolio
under portfolios/.snapshots/<name>.json so users can track Buy Score, Price, RSI,
and dilution/rating changes over time.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

SNAPSHOTS_DIR = Path("portfolios") / ".snapshots"
MAX_SNAPSHOTS_PER_PORTFOLIO = 30

_SNAPSHOT_FIELDS = (
    "Yahoo Symbol",
    "Original Ticker",
    "Company",
    "Primary Symbol",
    "Price",
    "Currency",
    "Buy Score",
    "Opportunity Rating",
    "RSI",
    "Trend",
    "Valuation",
    "Mining Lifecycle",
    "Commodity",
    "Dilution Risk",
    "vs Metal 3M (%)",
    "Metal Divergence",
    "Insider Signal",
    "Jurisdiction Tier",
)


def _safe_snapshot_path(portfolio_name: str) -> Path:
    clean_name = Path(portfolio_name).name.strip()
    if not clean_name:
        raise ValueError("Portfolio name cannot be empty.")
    return SNAPSHOTS_DIR / f"{clean_name}.json"


def _to_json_safe(val: Any) -> Any:
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(val, (int, float, str, bool)):
        return val
    return str(val)


def load_snapshots(portfolio_name: str) -> list[dict[str, Any]]:
    """Return list of saved snapshots (oldest -> newest) for `portfolio_name`."""
    try:
        path = _safe_snapshot_path(portfolio_name)
    except ValueError:
        return []
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(f"Failed to load snapshots for '{portfolio_name}': {e}")
    return []


def save_snapshot(
    portfolio_name: str,
    df: pd.DataFrame,
    timestamp: str | None = None,
    max_keep: int = MAX_SNAPSHOTS_PER_PORTFOLIO,
) -> dict[str, Any] | None:
    """
    Atomically append a compact analysis snapshot for `portfolio_name`.
    Returns the newly saved snapshot dict, or None if `df` has no OK rows.
    """
    if df is None or df.empty:
        return None
    ok_df = df[df["Status"] == "OK"] if "Status" in df.columns else df
    if ok_df.empty:
        return None

    rows: list[dict[str, Any]] = []
    for _, row in ok_df.iterrows():
        entry = {
            col: _to_json_safe(row.get(col))
            for col in _SNAPSHOT_FIELDS
            if col in ok_df.columns
        }
        if entry.get("Yahoo Symbol"):
            rows.append(entry)

    if not rows:
        return None

    ts = timestamp or datetime.now(UTC).isoformat(timespec="seconds")
    snapshot = {"timestamp": ts, "count": len(rows), "rows": rows}

    snapshots = load_snapshots(portfolio_name)
    snapshots.append(snapshot)
    if max_keep > 0 and len(snapshots) > max_keep:
        snapshots = snapshots[-max_keep:]

    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    path = _safe_snapshot_path(portfolio_name)
    temp_path = SNAPSHOTS_DIR / f".{path.name}.tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(snapshots, f, indent=2, ensure_ascii=False)
            f.flush()
        temp_path.replace(path)
    except OSError as e:
        if temp_path.exists():
            temp_path.unlink()
        logger.error(f"Error saving snapshot for '{portfolio_name}': {e}")
        return None

    return snapshot


def compute_snapshot_deltas(
    current_df: pd.DataFrame,
    previous_snapshot: dict[str, Any] | None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Enrich `current_df` with delta columns compared against `previous_snapshot`:
    - `Δ Score`: current Buy Score minus previous Buy Score
    - `Δ Price (%)`: percentage change in local trading price
    - `Δ RSI`: current RSI minus previous RSI
    - `Score Change`: human-readable summary (e.g. 'New Top Opp', 'Upgraded', 'New High Dilution')

    Returns (enriched_df, summary_dict).
    """
    summary: dict[str, Any] = {
        "has_previous": False,
        "previous_timestamp": None,
        "new_top_opportunities": [],
        "biggest_gainers": [],
        "biggest_drops": [],
        "new_high_dilution": [],
    }
    if current_df is None or current_df.empty:
        return current_df, summary

    out = current_df.copy()
    if not previous_snapshot or not previous_snapshot.get("rows"):
        return out, summary

    prev_map = {
        r["Yahoo Symbol"]: r
        for r in previous_snapshot["rows"]
        if isinstance(r, dict) and r.get("Yahoo Symbol")
    }
    if not prev_map:
        return out, summary

    summary["has_previous"] = True
    summary["previous_timestamp"] = previous_snapshot.get("timestamp")

    d_scores: list[Any] = []
    d_prices: list[Any] = []
    d_rsis: list[Any] = []
    change_labels: list[str] = []
    movers: list[tuple[str, str, float]] = []

    for _, row in out.iterrows():
        sym = str(row.get("Yahoo Symbol", ""))
        comp = str(row.get("Company", sym))
        prev = prev_map.get(sym)
        if not prev:
            d_scores.append(pd.NA)
            d_prices.append(pd.NA)
            d_rsis.append(pd.NA)
            change_labels.append("New")
            continue

        curr_score = pd.to_numeric(row.get("Buy Score"), errors="coerce")
        prev_score = pd.to_numeric(prev.get("Buy Score"), errors="coerce")
        if pd.notna(curr_score) and pd.notna(prev_score):
            ds = round(float(curr_score) - float(prev_score), 0)
            d_scores.append(int(ds))
            if ds != 0:
                movers.append((sym, comp, float(ds)))
            if float(curr_score) >= 75 and float(prev_score) < 75:
                summary["new_top_opportunities"].append(f"{comp} ({sym})")
        else:
            ds = None
            d_scores.append(pd.NA)

        curr_p = pd.to_numeric(row.get("Price"), errors="coerce")
        prev_p = pd.to_numeric(prev.get("Price"), errors="coerce")
        if pd.notna(curr_p) and pd.notna(prev_p) and float(prev_p) > 0:
            dp = round((float(curr_p) - float(prev_p)) / float(prev_p) * 100.0, 1)
            d_prices.append(dp)
        else:
            d_prices.append(pd.NA)

        curr_rsi = pd.to_numeric(row.get("RSI"), errors="coerce")
        prev_rsi = pd.to_numeric(prev.get("RSI"), errors="coerce")
        if pd.notna(curr_rsi) and pd.notna(prev_rsi):
            d_rsis.append(round(float(curr_rsi) - float(prev_rsi), 1))
        else:
            d_rsis.append(pd.NA)

        curr_dil = str(row.get("Dilution Risk", ""))
        prev_dil = str(prev.get("Dilution Risk", ""))
        is_new_high_dil = curr_dil.startswith("High") and not prev_dil.startswith("High")
        if is_new_high_dil:
            summary["new_high_dilution"].append(f"{comp} ({sym})")

        if is_new_high_dil:
            change_labels.append("New Dilution Risk")
        elif ds is not None and float(curr_score) >= 75 and float(prev_score) < 75:
            change_labels.append("New Top Opp")
        elif ds is not None and ds >= 5:
            change_labels.append(f"Up +{int(ds)}")
        elif ds is not None and ds <= -5:
            change_labels.append(f"Down {int(ds)}")
        else:
            change_labels.append("Steady")

    out["Δ Score"] = d_scores
    out["Δ Price (%)"] = d_prices
    out["Δ RSI"] = d_rsis
    out["Score Change"] = change_labels

    movers_sorted = sorted(movers, key=lambda x: x[2], reverse=True)
    summary["biggest_gainers"] = [
        f"{c} ({s}): {d:+.0f}" for s, c, d in movers_sorted if d > 0
    ][:3]
    summary["biggest_drops"] = [
        f"{c} ({s}): {d:+.0f}" for s, c, d in reversed(movers_sorted) if d < 0
    ][:3]

    return out, summary


def get_symbol_score_history(
    portfolio_name: str, yahoo_symbol: str
) -> pd.DataFrame:
    """Return historical timestamp, Price, and Buy Score series for one symbol."""
    snapshots = load_snapshots(portfolio_name)
    records = []
    for snap in snapshots:
        ts = snap.get("timestamp")
        for r in snap.get("rows", []):
            if r.get("Yahoo Symbol") == yahoo_symbol:
                records.append(
                    {
                        "Timestamp": ts,
                        "Buy Score": pd.to_numeric(r.get("Buy Score"), errors="coerce"),
                        "Price": pd.to_numeric(r.get("Price"), errors="coerce"),
                        "RSI": pd.to_numeric(r.get("RSI"), errors="coerce"),
                    }
                )
                break
    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records)


def snapshot_to_dataframe(snapshot: dict[str, Any] | None) -> pd.DataFrame:
    """Convert a saved snapshot dictionary into an analysis-compatible DataFrame."""
    if not snapshot or not snapshot.get("rows"):
        return pd.DataFrame()
    df = pd.DataFrame(snapshot["rows"])
    if "Status" not in df.columns:
        df["Status"] = "OK"
    return df
