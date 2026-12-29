"""Unit tests for FastAPI endpoints in api.py without requiring httpx."""

from unittest.mock import patch

import pandas as pd
import pytest

from api import (
    analyze_financial_data,
    get_catalysts_endpoint,
    get_macro_pulse,
    get_portfolio_alerts,
    get_portfolio_snapshots,
    health_check,
    read_root,
    scan_all_portfolios,
    screen_opportunities,
    search_tickers,
)


@pytest.mark.anyio
async def test_read_root():
    res = await read_root()
    assert "message" in res
    assert "Financial Analyzer API" in res["message"]


@pytest.mark.anyio
async def test_search_tickers():
    with patch(
        "api.search_company",
        return_value=[
            {
                "symbol": "SAP",
                "name": "SAP SE",
                "exchange": "ETR",
                "type": "EQUITY",
            }
        ],
    ):
        res = await search_tickers("SAP")
        assert len(res) == 1
        assert res[0]["symbol"] == "SAP"


@pytest.mark.anyio
async def test_analyze_financial_data_custom():
    mock_df = pd.DataFrame(
        [
            {
                "Original Ticker": "AAPL",
                "Yahoo Symbol": "AAPL",
                "Price": 150.0,
                "Status": "OK",
            }
        ]
    )

    with patch("api.analyze_tickers", return_value=mock_df):
        res = await analyze_financial_data(tickers="NASDAQ:AAPL")
        assert len(res) == 1
        assert res[0]["Original Ticker"] == "AAPL"


@pytest.mark.anyio
async def test_analyze_financial_data_no_valid_tickers():
    res = await analyze_financial_data(tickers="NO_VALID_TICKERS_HERE")
    assert res == []


@pytest.mark.anyio
async def test_analyze_financial_data_default():
    mock_df = pd.DataFrame([{"Company": "Mocked", "Status": "OK"}])
    with patch("api.analyze_tickers", return_value=mock_df):
        res = await analyze_financial_data(tickers=None)
        assert len(res) == 1
        assert res[0]["Company"] == "Mocked"


@pytest.mark.anyio
async def test_get_macro_pulse():
    mock_macro = {
        "ratios": {"gold_silver_ratio": 84.2, "gsr_signal": "Silver Cheap (>80)"},
        "signals": ["Gold/Silver Ratio at 84.2 (>80)"],
    }
    with patch("api.get_precious_metals_macro", return_value=mock_macro):
        res = await get_macro_pulse(period="1y")
        assert res["ratios"]["gold_silver_ratio"] == 84.2


@pytest.mark.anyio
async def test_screen_opportunities_endpoint():
    mock_df = pd.DataFrame(
        [
            {
                "Company": "Wheaton",
                "Yahoo Symbol": "WPM",
                "Commodity": "Gold",
                "Mining Lifecycle": "Royalty & Streaming",
                "Buy Score": 85,
                "Dilution Risk": "Low (Cash Flow +)",
                "Status": "OK",
            },
            {
                "Company": "Risky Junior",
                "Yahoo Symbol": "RSK.V",
                "Commodity": "Gold",
                "Mining Lifecycle": "Junior Explorer",
                "Buy Score": 72,
                "Dilution Risk": "High (< 12 mos)",
                "Status": "OK",
            },
        ]
    )
    with patch("api.analyze_tickers", return_value=mock_df):
        res = await screen_opportunities(
            portfolio=None,
            tickers="NYSE:WPM",
            min_score=65,
            commodity="Gold",
            lifecycle=None,
            exclude_high_dilution=True,
        )
        assert res["count"] == 1
        assert res["opportunities"][0]["Yahoo Symbol"] == "WPM"


@pytest.mark.anyio
async def test_health_snapshots_and_alerts_endpoints():
    from version import APP_VERSION

    health = await health_check()
    assert health["status"] == "ok"
    assert health["version"] == APP_VERSION

    with patch("api.get_ticker_catalysts", return_value={"symbol": "WPM", "news": [], "calendar": {}}):
        cats = await get_catalysts_endpoint("WPM", primary_symbol=None)
        assert cats["symbol"] == "WPM"

    with (
        patch("api.pm.list_portfolios", return_value=["Metals", "Tech"]),
        patch("api.pm.load_portfolio", side_effect=[{"tickers": [{"original": "WPM", "yahoo": "WPM"}]}, {"tickers": [{"original": "WPM", "yahoo": "WPM"}]}]),
        patch("api.analyze_tickers", return_value=pd.DataFrame([{"Yahoo Symbol": "WPM", "Buy Score": 82, "Dilution Risk": "Low (Cash Flow +)", "Status": "OK"}])),
    ):
        scan = await scan_all_portfolios(min_score=70, exclude_high_dilution=True)
        assert scan["portfolios_scanned"] == 2
        assert scan["unique_tickers"] == 1
        assert scan["count"] == 1

    with patch("api.sm.load_snapshots", return_value=[{"timestamp": "2026-12-01", "rows": []}]):
        snaps = await get_portfolio_snapshots("Metals")
        assert snaps["count"] == 1

    mock_df = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "WPM",
                "Company": "Wheaton",
                "Buy Score": 82,
                "RSI": 30.0,
                "vs Metal 3M (%)": -9.0,
                "Metal Divergence": "Lagging Metal (Setup)",
                "Dilution Risk": "Low (Cash Flow +)",
                "Insider Signal": "Net Buying",
                "Status": "OK",
            }
        ]
    )
    with (
        patch("api.pm.load_portfolio", return_value={"tickers": [{"original": "WPM", "yahoo": "WPM"}]}),
        patch("api.analyze_tickers", return_value=mock_df),
    ):
        res = await get_portfolio_alerts(
            "Metals",
            min_buy_score=75,
            max_rsi=35.0,
            max_vs_metal_3m=-8.0,
            require_low_dilution=True,
        )
        assert res["count"] == 1
        assert res["alerts"][0]["Yahoo Symbol"] == "WPM"
