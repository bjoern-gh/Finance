"""
Portfolio Manager — stores portfolios as JSON files in a local portfolios/ directory.

Each portfolio file: portfolios/<name>.json
Schema: {"name": str, "tickers": [{"original": str, "yahoo": str, "display_name": str}]}
"""

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PORTFOLIOS_DIR = Path("portfolios")


def _ensure_dir() -> None:
    PORTFOLIOS_DIR.mkdir(exist_ok=True)


def _safe_path(name: str) -> Path:
    """Return a safe Path object within PORTFOLIOS_DIR, preventing path traversal."""
    clean_name = Path(name).name.strip()
    if not clean_name:
        raise ValueError("Portfolio name cannot be empty.")
    return PORTFOLIOS_DIR / f"{clean_name}.json"


def list_portfolios() -> list[str]:
    """Return sorted list of portfolio names (without .json extension)."""
    _ensure_dir()
    return sorted(
        f.stem for f in PORTFOLIOS_DIR.glob("*.json") if not f.name.startswith(".")
    )


def portfolio_exists(name: str) -> bool:
    """Check if a portfolio exists."""
    try:
        return _safe_path(name).exists()
    except ValueError:
        return False


def load_portfolio(name: str) -> dict[str, Any]:
    """
    Load portfolio by name.
    Returns default empty portfolio dict if not found or corrupted.
    """
    _ensure_dir()
    empty_result = {"name": name, "tickers": []}
    try:
        path = _safe_path(name)
    except ValueError:
        return empty_result

    if not path.exists():
        return empty_result

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("tickers"), list):
            data.setdefault("name", name)
            return data
        logger.warning(f"Portfolio '{name}' has invalid structure, resetting to empty.")
        return empty_result
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(
            f"Failed to read portfolio '{name}': {e}. Returning empty portfolio."
        )
        return empty_result


def save_portfolio(
    name: str,
    tickers: list[dict[str, str]],
    alert_rules: dict[str, Any] | None = None,
) -> None:
    """
    Atomically save portfolio to disk (preserving optional alert_rules if present).
    tickers is a list of dicts: {"original": str, "yahoo": str, "display_name": str}
    """
    _ensure_dir()
    path = _safe_path(name)
    temp_path = PORTFOLIOS_DIR / f".{path.name}.tmp"

    if alert_rules is None and path.exists():
        try:
            with open(path, "r", encoding="utf-8") as existing_f:
                existing_data = json.load(existing_f)
            if isinstance(existing_data, dict) and isinstance(
                existing_data.get("alert_rules"), dict
            ):
                alert_rules = existing_data["alert_rules"]
        except (json.JSONDecodeError, OSError):
            pass

    payload: dict[str, Any] = {"name": name, "tickers": tickers}
    if isinstance(alert_rules, dict):
        payload["alert_rules"] = alert_rules
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.flush()
        temp_path.replace(path)
    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        logger.error(f"Error saving portfolio '{name}': {e}")
        raise


def get_alert_rules(name: str) -> dict[str, Any]:
    """Return saved alert rules for a portfolio (with sensible defaults)."""
    defaults: dict[str, Any] = {
        "min_buy_score": 75,
        "max_rsi": 35.0,
        "max_vs_metal_3m": -8.0,
        "require_low_dilution": True,
        "alert_insider_buying": True,
    }
    data = load_portfolio(name)
    saved = data.get("alert_rules")
    if isinstance(saved, dict):
        defaults.update(saved)
    return defaults


def save_alert_rules(name: str, rules: dict[str, Any]) -> None:
    """Persist smart alert rule thresholds inside the portfolio JSON."""
    data = load_portfolio(name)
    save_portfolio(name, data.get("tickers", []), alert_rules=dict(rules))


def delete_portfolio(name: str) -> bool:
    """Delete portfolio file. Returns True if deleted, False if not found."""
    try:
        path = _safe_path(name)
        if path.exists():
            path.unlink()
            return True
    except (ValueError, OSError) as e:
        logger.error(f"Error deleting portfolio '{name}': {e}")
    return False


def rename_portfolio(old_name: str, new_name: str) -> bool:
    """Rename a portfolio. Returns True on success."""
    if not old_name or not new_name or old_name.strip() == new_name.strip():
        return False
    try:
        old_path = _safe_path(old_name)
        if not old_path.exists():
            return False
        data = load_portfolio(old_name)
        data["name"] = new_name.strip()
        save_portfolio(new_name.strip(), data.get("tickers", []))
        old_path.unlink()
        return True
    except (ValueError, OSError) as e:
        logger.error(f"Error renaming portfolio '{old_name}' to '{new_name}': {e}")
        return False


def add_ticker(name: str, original: str, yahoo: str, display_name: str) -> bool:
    """
    Add a ticker to a portfolio. Returns False if already present.
    """
    portfolio = load_portfolio(name)
    existing_yahoo = {t.get("yahoo") for t in portfolio.get("tickers", [])}
    if yahoo in existing_yahoo:
        return False
    portfolio["tickers"].append(
        {"original": original, "yahoo": yahoo, "display_name": display_name}
    )
    save_portfolio(name, portfolio["tickers"])
    return True


def remove_ticker(name: str, yahoo_symbol: str) -> None:
    """Remove a ticker from a portfolio by its Yahoo symbol."""
    portfolio = load_portfolio(name)
    portfolio["tickers"] = [
        t for t in portfolio.get("tickers", []) if t.get("yahoo") != yahoo_symbol
    ]
    save_portfolio(name, portfolio["tickers"])


def update_ticker_holdings(
    name: str,
    yahoo_symbol: str,
    shares: float = 0.0,
    avg_cost: float = 0.0,
    target_weight: float = 0.0,
    buy_target: float = 0.0,
    notes: str = "",
) -> bool:
    """
    Update optional position sizing, buy target price, and thesis notes
    for an existing ticker in a portfolio. Returns True if ticker was found.
    """
    portfolio = load_portfolio(name)
    tickers = portfolio.get("tickers", [])
    updated = False
    for t in tickers:
        if t.get("yahoo") == yahoo_symbol:
            t["shares"] = max(0.0, round(float(shares or 0.0), 6))
            t["avg_cost"] = max(0.0, round(float(avg_cost or 0.0), 4))
            t["target_weight"] = max(0.0, min(100.0, round(float(target_weight or 0.0), 2)))
            t["buy_target"] = max(0.0, round(float(buy_target or 0.0), 4))
            t["notes"] = str(notes or "").strip()
            updated = True
            break
    if updated:
        save_portfolio(name, tickers)
    return updated


def bulk_update_holdings(name: str, updates: list[dict[str, Any]]) -> bool:
    """
    Batch-update holdings fields (shares, avg_cost, target_weight, buy_target, notes)
    keyed by yahoo symbol. Returns True if portfolio had matching tickers updated.
    """
    portfolio = load_portfolio(name)
    tickers = portfolio.get("tickers", [])
    by_yahoo = {u.get("yahoo"): u for u in updates if u.get("yahoo")}
    changed = False
    for t in tickers:
        u = by_yahoo.get(t.get("yahoo"))
        if u is not None:
            t["shares"] = max(0.0, round(float(u.get("shares") or 0.0), 6))
            t["avg_cost"] = max(0.0, round(float(u.get("avg_cost") or 0.0), 4))
            t["target_weight"] = max(
                0.0, min(100.0, round(float(u.get("target_weight") or 0.0), 2))
            )
            if "buy_target" in u:
                t["buy_target"] = max(0.0, round(float(u.get("buy_target") or 0.0), 4))
            if "notes" in u:
                t["notes"] = str(u.get("notes") or "").strip()
            changed = True
    if changed:
        save_portfolio(name, tickers)
    return changed
