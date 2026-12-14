"""Unit tests for FastAPI endpoints in api.py without requiring httpx."""

from unittest.mock import patch

import pandas as pd
import pytest

from api import (
    analyze_financial_data,
    get_macro_pulse,
    read_root,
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
