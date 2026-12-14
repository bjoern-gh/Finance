"""Unit tests for tools and search_company modules."""

from unittest.mock import MagicMock, patch

import portfolio_manager as pm
import tools
from financial_analyzer import search_company


def test_search_company_empty_query():
    assert search_company("") == []
    assert search_company("   ") == []
    assert search_company("a") == []  # under 2 chars


def test_search_company_mocked_success():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "quotes": [
            {
                "symbol": "AAPL",
                "longname": "Apple Inc.",
                "exchDisp": "NASDAQ",
                "quoteType": "EQUITY",
            },
            {
                "symbol": "AAPL.DE",
                "longname": "Apple Inc. (XETRA)",
                "exchDisp": "XETRA",
                "quoteType": "EQUITY",
            },
            {
                "symbol": "IGNORED",
                "quoteType": "CRYPTOCURRENCY",  # Should be filtered out
            },
        ]
    }

    with patch("requests.get", return_value=mock_response):
        results = search_company("Apple")
        assert len(results) == 2
        assert results[0]["symbol"] == "AAPL"
        assert results[0]["name"] == "Apple Inc."
        assert results[1]["symbol"] == "AAPL.DE"


def test_tools_list_portfolios(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", tmp_path)
    # Empty
    assert "No portfolios found" in tools.list_portfolios()

    # With portfolios
    pm.save_portfolio("Tech", [])
    pm.save_portfolio("Mining", [])
    result = tools.list_portfolios()
    assert "Mining" in result
    assert "Tech" in result


def test_tools_get_portfolio_info(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", tmp_path)
    pm.save_portfolio(
        "Divs",
        [
            {
                "original": "JNJ",
                "yahoo": "JNJ",
                "display_name": "Johnson & Johnson",
            }
        ],
    )

    info = tools.get_portfolio_info("Divs")
    assert "Johnson & Johnson" in info
    assert "JNJ" in info

    empty_info = tools.get_portfolio_info("NonExistent")
    assert "is empty" in empty_info


def test_tools_add_and_remove_ticker(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", tmp_path)
    pm.save_portfolio("PortfolioA", [])

    add_res = tools.add_ticker_to_portfolio("PortfolioA", "AAPL", "AAPL", "Apple Inc.")
    assert "Successfully added" in add_res

    # Try duplicate
    add_dup = tools.add_ticker_to_portfolio("PortfolioA", "AAPL", "AAPL", "Apple Inc.")
    assert "Failed to add" in add_dup

    # Remove
    rem_res = tools.remove_ticker_from_portfolio("PortfolioA", "AAPL")
    assert "Successfully removed" in rem_res


def test_tools_get_market_search():
    with patch(
        "tools.search_company",
        return_value=[
            {
                "symbol": "NVDA",
                "name": "NVIDIA Corporation",
                "exchange": "NASDAQ",
            }
        ],
    ):
        res = tools.get_market_search("Nvidia")
        assert "NVIDIA Corporation" in res
        assert "NVDA" in res


def test_tools_get_analysis_for_ticker():
    mock_metric = {
        "Company": "Apple Inc.",
        "Yahoo Symbol": "AAPL",
        "Price": 150.0,
        "Currency": "USD",
        "Buy Score": 85,
        "Opportunity Rating": "Top Opportunity",
        "Target Upside (%)": 25.0,
        "Trend": "STRONG BUY",
        "Valuation": "Fair",
        "RSI": 50.0,
        "SMA200": 140.0,
        "Business Model": "Operating Company",
        "Status": "OK",
    }
    with patch("tools.get_financial_metrics", return_value=mock_metric):
        res = tools.get_analysis_for_ticker(("AAPL", "AAPL"))
        assert "Apple Inc." in res
        assert "Buy Score: 85/100" in res
        assert "Target Upside: 25.0%" in res


def test_tools_run_bulk_analysis(tmp_path, monkeypatch):
    import pandas as pd

    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", tmp_path)
    pm.save_portfolio(
        "Tech",
        [{"original": "AAPL", "yahoo": "AAPL", "display_name": "Apple"}],
    )
    mock_df = pd.DataFrame(
        [
            {
                "Company": "Apple Inc.",
                "Yahoo Symbol": "AAPL",
                "Price": 150.0,
                "Buy Score": 85,
                "Trend": "STRONG BUY",
                "Valuation": "Fair",
            }
        ]
    )
    with patch("tools.analyze_tickers", return_value=mock_df):
        res = tools.run_bulk_analysis("Tech")
        assert "Apple Inc." in res
        assert "Buy Score=85/100" in res


def test_tools_get_macro_pulse_summary():
    mock_macro = {
        "by_symbol": {
            "GC=F": {"name": "Gold", "status": "OK", "price": 2650.0, "chg_1m_pct": 4.0, "trend": "BULLISH"},
            "SI=F": {"name": "Silver", "status": "OK", "price": 31.0, "chg_1m_pct": 2.5, "trend": "BULLISH"},
        },
        "ratios": {"gold_silver_ratio": 85.48, "gsr_signal": "Silver Cheap (>80)"},
        "signals": ["Gold/Silver Ratio at 85.5 (>80): Silver historically cheap vs. Gold"],
    }
    with patch("tools.get_precious_metals_macro", return_value=mock_macro):
        res = tools.get_macro_pulse_summary()
        assert "Gold (GC=F)" in res
        assert "85.48x" in res


def test_tools_screen_buying_opportunities(tmp_path, monkeypatch):
    import pandas as pd

    monkeypatch.setattr(pm, "PORTFOLIOS_DIR", tmp_path)
    pm.save_portfolio(
        "Metals",
        [
            {"original": "WPM", "yahoo": "WPM", "display_name": "Wheaton"},
            {"original": "BAD", "yahoo": "BAD", "display_name": "Dilutive"},
        ],
    )
    mock_df = pd.DataFrame(
        [
            {
                "Company": "Wheaton",
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Commodity": "Gold",
                "Buy Score": 82,
                "Dilution Risk": "Low (Cash Flow +)",
                "vs Metal 3M (%)": -6.0,
                "Metal Divergence": "Lagging Metal (Setup)",
                "Cash Runway (Mos)": pd.NA,
                "Insider Signal": "Net Buying",
                "Status": "OK",
            },
            {
                "Company": "Dilutive",
                "Yahoo Symbol": "BAD",
                "Mining Lifecycle": "Junior Explorer",
                "Commodity": "Gold",
                "Buy Score": 70,
                "Dilution Risk": "High (< 12 mos)",
                "Status": "OK",
            },
        ]
    )
    with patch("tools.analyze_tickers", return_value=mock_df):
        res = tools.screen_buying_opportunities("Metals", commodity="Gold", min_score=65)
        assert "Wheaton" in res
        assert "Dilutive" not in res


def test_main_opportunity_digest_and_webhook(monkeypatch):
    import pandas as pd

    import main as cli_main

    df = pd.DataFrame(
        [
            {
                "Company": "Silvercorp",
                "Yahoo Symbol": "SVM",
                "Mining Lifecycle": "Producer",
                "Commodity": "Silver",
                "Buy Score": 78,
                "Dilution Risk": "Low (Cash Flow +)",
                "vs Metal 3M (%)": -7.5,
                "Insider Signal": "Net Buying",
                "Status": "OK",
            }
        ]
    )
    digest = cli_main.format_opportunity_digest(
        df, portfolio_name="Metals", macro={"ratios": {"gold_silver_ratio": 84.0, "gsr_signal": "Silver Cheap (>80)"}}
    )
    assert "Silvercorp" in digest
    assert "84.0x" in digest

    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://example.com/webhook")
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    with patch("main.requests.post", return_value=mock_resp) as mock_post:
        assert cli_main.send_webhook_alert(digest) is True
        mock_post.assert_called_once()
