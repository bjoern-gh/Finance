"""Unit tests for portfolio_manager module."""

import json

import pytest

import portfolio_manager as pm


@pytest.fixture
def temp_portfolios_dir(tmp_path, monkeypatch):
    """Point PORTFOLIOS_DIR to a temporary directory for clean test isolation."""
    portfolios_dir = tmp_path / "portfolios"
    portfolios_dir.mkdir()
    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", portfolios_dir)
    return portfolios_dir


def test_list_portfolios_empty(temp_portfolios_dir):
    assert pm.list_portfolios() == []


def test_save_and_load_portfolio(temp_portfolios_dir):
    tickers = [
        {"original": "AAPL", "yahoo": "AAPL", "display_name": "Apple Inc."},
        {"original": "MSFT", "yahoo": "MSFT", "display_name": "Microsoft Corp."},
    ]
    pm.save_portfolio("Tech", tickers)

    assert pm.list_portfolios() == ["Tech"]
    assert pm.portfolio_exists("Tech") is True

    loaded = pm.load_portfolio("Tech")
    assert loaded["name"] == "Tech"
    assert loaded["tickers"] == tickers


def test_load_nonexistent_portfolio(temp_portfolios_dir):
    loaded = pm.load_portfolio("NonExistent")
    assert loaded == {"name": "NonExistent", "tickers": []}


def test_load_corrupted_json_portfolio(temp_portfolios_dir):
    corrupt_file = temp_portfolios_dir / "Corrupt.json"
    corrupt_file.write_text("This is not valid json! {", encoding="utf-8")

    loaded = pm.load_portfolio("Corrupt")
    assert loaded == {"name": "Corrupt", "tickers": []}


def test_load_invalid_structure_portfolio(temp_portfolios_dir):
    invalid_file = temp_portfolios_dir / "Invalid.json"
    invalid_file.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")

    loaded = pm.load_portfolio("Invalid")
    assert loaded == {"name": "Invalid", "tickers": []}


def test_delete_portfolio(temp_portfolios_dir):
    pm.save_portfolio("ToDelete", [])
    assert pm.portfolio_exists("ToDelete") is True

    deleted = pm.delete_portfolio("ToDelete")
    assert deleted is True
    assert pm.portfolio_exists("ToDelete") is False

    # Deleting again should return False
    assert pm.delete_portfolio("ToDelete") is False


def test_rename_portfolio(temp_portfolios_dir):
    tickers = [{"original": "NVDA", "yahoo": "NVDA", "display_name": "Nvidia"}]
    pm.save_portfolio("OldName", tickers)

    renamed = pm.rename_portfolio("OldName", "NewName")
    assert renamed is True
    assert pm.portfolio_exists("OldName") is False
    assert pm.portfolio_exists("NewName") is True

    loaded = pm.load_portfolio("NewName")
    assert loaded["name"] == "NewName"
    assert loaded["tickers"] == tickers


def test_rename_invalid_arguments(temp_portfolios_dir):
    assert pm.rename_portfolio("", "New") is False
    assert pm.rename_portfolio("Old", "") is False
    assert pm.rename_portfolio("Same", "Same") is False
    assert pm.rename_portfolio("NonExistent", "NewName") is False


def test_add_and_remove_ticker(temp_portfolios_dir):
    pm.save_portfolio("Watchlist", [])

    # Add first ticker
    added = pm.add_ticker("Watchlist", "AAPL", "AAPL", "Apple")
    assert added is True

    # Duplicate should return False
    added_again = pm.add_ticker("Watchlist", "AAPL", "AAPL", "Apple")
    assert added_again is False

    # Add second ticker
    pm.add_ticker("Watchlist", "TSLA", "TSLA", "Tesla")
    loaded = pm.load_portfolio("Watchlist")
    assert len(loaded["tickers"]) == 2

    # Remove first ticker
    pm.remove_ticker("Watchlist", "AAPL")
    loaded_after = pm.load_portfolio("Watchlist")
    assert len(loaded_after["tickers"]) == 1
    assert loaded_after["tickers"][0]["yahoo"] == "TSLA"


def test_update_ticker_holdings_and_bulk_update(temp_portfolios_dir):
    pm.save_portfolio(
        "Metals",
        [
            {"original": "WPM", "yahoo": "WPM", "display_name": "Wheaton"},
            {"original": "NEM", "yahoo": "NEM", "display_name": "Newmont"},
        ],
    )

    ok = pm.update_ticker_holdings("Metals", "WPM", shares=12.5, avg_cost=48.0, target_weight=40.0)
    assert ok is True
    assert pm.update_ticker_holdings("Metals", "MISSING", shares=5.0) is False

    loaded = pm.load_portfolio("Metals")
    wpm = next(t for t in loaded["tickers"] if t["yahoo"] == "WPM")
    assert wpm["shares"] == 12.5
    assert wpm["avg_cost"] == 48.0
    assert wpm["target_weight"] == 40.0

    changed = pm.bulk_update_holdings(
        "Metals",
        [{"yahoo": "NEM", "shares": 20.0, "avg_cost": 42.5, "target_weight": 60.0, "buy_target": 39.0, "notes": "Add on dip"}],
    )
    assert changed is True
    loaded2 = pm.load_portfolio("Metals")
    nem = next(t for t in loaded2["tickers"] if t["yahoo"] == "NEM")
    assert nem["shares"] == 20.0
    assert nem["target_weight"] == 60.0
    assert nem["buy_target"] == 39.0
    assert nem["notes"] == "Add on dip"


def test_alert_rules_persistence(temp_portfolios_dir):
    pm.save_portfolio("Metals", [{"original": "WPM", "yahoo": "WPM", "display_name": "Wheaton"}])
    defaults = pm.get_alert_rules("Metals")
    assert defaults["min_buy_score"] == 75

    pm.save_alert_rules(
        "Metals",
        {
            "min_buy_score": 80,
            "max_rsi": 30.0,
            "max_vs_metal_3m": -10.0,
            "require_low_dilution": True,
            "alert_insider_buying": True,
        },
    )
    # Updating tickers should preserve alert_rules
    pm.add_ticker("Metals", "NEM", "NEM", "Newmont")
    loaded_rules = pm.get_alert_rules("Metals")
    assert loaded_rules["min_buy_score"] == 80
    assert loaded_rules["max_rsi"] == 30.0
