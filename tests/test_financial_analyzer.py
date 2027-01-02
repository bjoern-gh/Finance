import os
import sys
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# Add the project root to the Python path to allow importing financial_analyzer
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from financial_analyzer import (
    _calculate_buy_score,
    _calculate_pe_ratio,
    _calculate_rsi,
    _calculate_sma,
    _determine_ath_atl_status,
    _determine_trend_status,
    _determine_valuation_status,
    _get_analyst_metrics,
    _get_optional_metrics,
    calculate_cash_runway,
    calculate_snowflake_scores,
    determine_business_model,
    determine_mining_lifecycle,
    determine_primary_commodity,
    format_large_number,
    get_financial_metrics,
    parse_and_convert_tickers,
)


# Test cases for parse_and_convert_tickers
@pytest.mark.parametrize(
    "input_string, expected_output",
    [
        ("FRA:R5A", [("FRA:R5A", "R5A.F")]),
        ("ETR:DAI", [("ETR:DAI", "DAI.DE")]),
        ("CVE:ACB", [("CVE:ACB", "ACB.V")]),
        ("NASDAQ:AAPL", [("NASDAQ:AAPL", "AAPL")]),
        ("FRA:R5AETR:DAI", [("FRA:R5A", "R5A.F"), ("ETR:DAI", "DAI.DE")]),
        (
            "Some text FRA:R5A more text NASDAQ:GOOGL end",
            [("FRA:R5A", "R5A.F"), ("NASDAQ:GOOGL", "GOOGL")],
        ),
        ("", []),
        ("No matching tickers here", []),
        (
            "FRA:R5A, ETR:DAI",
            [("FRA:R5A", "R5A.F"), ("ETR:DAI", "DAI.DE")],
        ),  # Supports comma-separated list
    ],
)
def test_parse_and_convert_tickers(input_string, expected_output):
    assert parse_and_convert_tickers(input_string) == expected_output


# Test cases for format_large_number
@pytest.mark.parametrize(
    "input_number, expected_output",
    [
        (1234, "1.23K"),
        (1234567, "1.23M"),
        (1234567890, "1.23B"),
        (123, "123.00"),  # No suffix for numbers less than 1000
        (0, "0.00"),
        (-1234, "-1.23K"),
        (1234567890123, "1.23T"),
        (123.45, "123.45"),
        ("not a number", "not a number"),  # Should return as is
        (None, None),  # Should return as is
    ],
)
def test_format_large_number(input_number, expected_output):
    assert format_large_number(input_number) == expected_output


# --- Tests for helper functions ---


@pytest.mark.parametrize(
    "close_prices, sma_period, expected_sma",
    [
        ([10, 11, 12, 13, 14], 3, 13.0),  # Basic SMA
        ([10, 11, 12, 13, 14], 5, 12.0),  # Full SMA
        ([10, 11], 3, pd.NA),  # Not enough data
        ([], 3, pd.NA),  # Empty data
        ([10, 11, 12], 3, 11.0),  # Exact match
    ],
)
def test_calculate_sma_value(close_prices, sma_period, expected_sma):
    hist_short = pd.DataFrame({"Close": close_prices})
    sma = _calculate_sma(hist_short, sma_period)
    if pd.isna(expected_sma):
        assert pd.isna(sma)
    else:
        assert sma == expected_sma


@pytest.mark.parametrize(
    "info, curr_p, expected_pe",
    [
        ({"trailingPE": 20.0}, 100, 20.0),
        ({"forwardPE": 18.0}, 100, 18.0),
        (
            {"trailingPE": None, "forwardPE": None, "trailingEps": 5.0},
            100,
            20.0,
        ),  # PE from EPS
        (
            {"trailingPE": None, "forwardPE": None, "trailingEps": 0},
            100,
            pd.NA,
        ),  # EPS is zero, changed to pd.NA
        (
            {"trailingPE": None, "forwardPE": None, "trailingEps": None},
            100,
            pd.NA,
        ),  # No PE, no EPS, changed to pd.NA
        (
            {
                "trailingPE": None,
                "forwardPE": None,
                "trailingEps": 2.0,
                "currency": "GBp",
                "financialCurrency": "GBP",
            },
            2000,
            10.0,
        ),  # Pence to Pounds normalization (2000p = £20 / £2 = 10)
        ({}, 100, pd.NA),  # Empty info, changed to pd.NA
    ],
)
def test_calculate_pe_ratio(info, curr_p, expected_pe):
    pe = _calculate_pe_ratio(info, curr_p)
    if pd.isna(expected_pe):
        assert pd.isna(pe)
    else:
        assert pe == expected_pe


@pytest.mark.parametrize(
    "close_prices, period, expected_rsi",
    [
        ([], 14, pd.NA),
        ([100], 14, pd.NA),
        ([100, 101, 102, 103, 104, 105], 14, 100.0),
        ([105, 104, 103, 102, 101, 100], 14, 0.0),
        ([100, 101, 102, 103, 104, 100], 14, 50.0),
    ],
)
def test_calculate_rsi(close_prices, period, expected_rsi):
    hist = pd.DataFrame({"Close": close_prices})
    rsi = _calculate_rsi(hist, period)
    if pd.isna(expected_rsi):
        assert pd.isna(rsi)
    else:
        assert rsi == expected_rsi


@pytest.mark.parametrize(
    "hist_max_data, curr_p, ath_atl_threshold_percent, expected_status",
    [
        (
            {"High": [100, 110, 120], "Low": [80, 85, 90]},
            118,
            5,
            "Near ATH",
        ),  # Near ATH
        ({"High": [100, 110, 120], "Low": [80, 85, 90]}, 82, 5, "Near ATL"),  # Near ATL
        ({"High": [100, 110, 120], "Low": [80, 85, 90]}, 100, 5, "Normal"),  # Normal
        (
            {"High": [100, 110, 120], "Low": [80, 85, 90]},
            120,
            0,
            "Near ATH",
        ),  # Exactly ATH, 0% threshold
        (
            {"High": [100, 110, 120], "Low": [80, 85, 90]},
            80,
            0,
            "Near ATL",
        ),  # Exactly ATL, 0% threshold
        ({"High": [], "Low": []}, 100, 5, "N/A"),  # Empty hist_max
    ],
)
def test_determine_ath_atl_status(
    hist_max_data, curr_p, ath_atl_threshold_percent, expected_status
):
    hist_max = pd.DataFrame(hist_max_data)
    status = _determine_ath_atl_status(hist_max, curr_p, ath_atl_threshold_percent)
    assert status == expected_status


@pytest.mark.parametrize(
    "pe_value, earnings_growth, expected_valuation",
    [
        (10.0, 0.20, "Very Cheap (PEG)"),  # Cheap PE, good PEG
        (10.0, 0.05, "Cheap (High PEG)"),  # Cheap PE, high PEG
        (20.0, 0.20, "Fair (Good PEG)"),  # Fair PE, good PEG
        (20.0, 0.05, "Fair (High PEG)"),  # Fair PE, high PEG
        (35.0, 0.40, "Expensive"),  # Expensive PE, good PEG (still expensive)
        (35.0, 0.05, "Very Expensive (PEG)"),  # Expensive PE, high PEG
        (10.0, None, "Cheap"),  # Cheap PE, no growth
        (20.0, None, "Fair"),  # Fair PE, no growth
        (35.0, None, "Expensive"),  # Expensive PE, no growth
        (pd.NA, 0.10, "N/A"),  # No PE, but growth, changed to pd.NA
        (pd.NA, None, "N/A"),  # No PE, no growth, changed to pd.NA
    ],
)
def test_determine_valuation_status(pe_value, earnings_growth, expected_valuation):
    info = {"earningsGrowth": earnings_growth}
    pe_cheap_threshold = 15.0
    pe_expensive_threshold = 30.0
    peg_max_threshold = 1.0

    valuation = _determine_valuation_status(
        pe_value, info, pe_cheap_threshold, pe_expensive_threshold, peg_max_threshold
    )
    assert valuation == expected_valuation


@pytest.mark.parametrize(
    "info, include_dividend_yield, include_market_cap, expected_div_yield, expected_mkt_cap",
    [
        (
            {"dividendYield": 0.02, "marketCap": 1_000_000_000},
            True,
            True,
            2.00,
            "1.00B",
        ),
        (
            {"dividendYield": None, "marketCap": 500_000},
            True,
            True,
            pd.NA,
            "500.00K",
        ),  # Changed to pd.NA
        ({"dividendYield": 0.01}, True, False, 1.00, pd.NA),  # Changed to pd.NA
        (
            {"marketCap": 2_000_000_000_000},
            False,
            True,
            pd.NA,
            "2.00T",
        ),  # Changed to pd.NA
        ({}, False, False, pd.NA, pd.NA),  # Changed to pd.NA
    ],
)
def test_get_optional_metrics(
    info,
    include_dividend_yield,
    include_market_cap,
    expected_div_yield,
    expected_mkt_cap,
):
    # Mock the global config variables for these tests
    with (
        patch("financial_analyzer.INCLUDE_DIVIDEND_YIELD", include_dividend_yield),
        patch("financial_analyzer.INCLUDE_MARKET_CAP", include_market_cap),
    ):
        result = _get_optional_metrics(info)
        div_yield = result.get("Dividend Yield (%)")
        mkt_cap = result.get("Market Cap")

        if pd.isna(expected_div_yield):
            assert pd.isna(div_yield)
        else:
            assert div_yield == expected_div_yield

        if pd.isna(expected_mkt_cap):
            assert pd.isna(mkt_cap)
        else:
            assert mkt_cap == expected_mkt_cap


def test_get_analyst_metrics():
    info = {
        "targetMeanPrice": 150.0,
        "recommendationKey": "strong_buy",
        "numberOfAnalystOpinions": 24,
    }
    res = _get_analyst_metrics(info, 100.0)
    assert res["Target Price"] == 150.0
    assert res["Target Upside (%)"] == 50.0
    assert res["Recommendation"] == "Strong Buy (24)"

    # Missing info
    res_empty = _get_analyst_metrics({}, 100.0)
    assert pd.isna(res_empty["Target Price"])
    assert pd.isna(res_empty["Target Upside (%)"])
    assert res_empty["Recommendation"] == "N/A"


def test_calculate_buy_score():
    # Top opportunity setup
    top_stock = {
        "P/E (KGV)": 12.0,
        "Valuation": "Very Cheap (PEG)",
        "Trend": "STRONG BUY",
        "RSI": 45.0,
        "D/E Ratio": 0.4,
        "Profit Margin (%)": 25.0,
        "Revenue Growth (%)": 20.0,
        "Target Upside (%)": 35.0,
        "Recommendation": "Strong Buy (10)",
        "52W Low (%)": 5.0,
    }
    score, rating, strengths, risks = _calculate_buy_score(top_stock)
    assert score >= 75
    assert rating == "Top Opportunity"
    assert len(strengths) > 0
    assert len(risks) == 0

    # Value trap setup
    trap_stock = {
        "P/E (KGV)": 6.0,
        "Valuation": "Cheap",
        "Trend": "BEARISH",
        "RSI": 35.0,
        "D/E Ratio": 3.0,
        "Profit Margin (%)": -10.0,
        "Revenue Growth (%)": -15.0,
        "Target Upside (%)": 5.0,
        "Recommendation": "Hold (2)",
    }
    score, rating, strengths, risks = _calculate_buy_score(trap_stock)
    assert rating == "Value Trap Risk"
    assert any("Value Trap" in r for r in risks)


@pytest.mark.parametrize(
    "curr_p, sma200, sma50, rsi, pe_v, kgv_max_threshold, expected_trend",
    [
        (
            105,
            100,
            102,
            50,
            20,
            25,
            "STRONG BUY",
        ),  # Price > SMA50 > SMA200, RSI ok, PE ok
        (
            105,
            100,
            95,
            50,
            20,
            25,
            "BULLISH",
        ),  # Price > SMA200 but SMA50 < SMA200 (Death Cross), so BULLISH instead of STRONG BUY
        (
            105,
            100,
            100,
            50,
            20,
            25,
            "STRONG BUY",
        ),  # Price > SMA50 >= SMA200, RSI ok, PE ok
        (
            105,
            100,
            pd.NA,
            50,
            20,
            25,
            "BULLISH",
        ),  # Price > SMA200, SMA50 NA, RSI ok, PE ok
        (105, 100, 102, 80, 20, 25, "OVERBOUGHT"),  # Price > SMA200, RSI overbought
        (105, 100, 102, 50, 30, 25, "HOLD"),  # Price > SMA200, PE too high
        (95, 100, 98, 20, 20, 25, "OVERSOLD"),  # Price < SMA200, RSI oversold
        (95, 100, 98, 50, 20, 25, "BEARISH"),  # Price < SMA200
        (pd.NA, 100, 102, 50, 20, 25, "HOLD"),  # Current price is N/A
        (105, pd.NA, 102, 50, 20, 25, "HOLD"),  # SMA200 is N/A
    ],
)
def test_determine_trend_status(
    curr_p, sma200, sma50, rsi, pe_v, kgv_max_threshold, expected_trend
):
    trend = _determine_trend_status(curr_p, sma200, sma50, rsi, pe_v, kgv_max_threshold)
    assert trend == expected_trend


# --- Original tests for get_financial_metrics (integration tests) ---


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")  # Mock the config to control settings
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_success(mock_logging, mock_config, MockTicker):
    # Setup mock config values
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,  # Added for SMA50
        ("General", "rsi_period"): 14,  # Added for RSI
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
        (
            "General",
            "kgv_max_threshold",
        ): 30,  # Adjusted for test_get_financial_metrics_valuation
    }.get((section, option), fallback)
    mock_config.getboolean.side_effect = lambda section, option: {
        ("Metrics", "include_dividend_yield"): True,
        ("Metrics", "include_market_cap"): True,
    }.get((section, option))
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    # Setup yfinance.Ticker mock
    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    # Mock ticker.info
    mock_ticker_instance.info = {
        "longName": "Apple Inc.",
        "trailingPE": 25.0,
        "forwardPE": 24.0,
        "dividendYield": 0.005,  # 0.5%
        "marketCap": 2_000_000_000_000,  # 2 Trillion
        "earningsGrowth": 0.10,  # 10% growth for PEG
        "currency": "USD",
        "fiftyTwoWeekHigh": 120,
        "fiftyTwoWeekLow": 80,
        "debtToEquity": 50,
        "revenueGrowth": 0.15,
        "profitMargins": 0.20,
        "beta": 1.2,
        "sector": "Technology",
    }

    # Mock ticker.history
    mock_hist_df_short = pd.DataFrame(
        {
            "Close": [100, 101, 102, 103, 104, 105],
            "High": [100, 101, 102, 103, 104, 105],
            "Low": [90, 91, 92, 93, 94, 95],
        },  # Enough data for SMA_PERIOD=2
        index=pd.to_datetime(
            [
                "2023-01-01",
                "2023-01-02",
                "2023-01-03",
                "2023-01-04",
                "2023-01-05",
                "2023-01-06",
            ]
        ),
    )
    mock_hist_df_max = pd.DataFrame(
        {"High": [100, 110, 120, 105], "Low": [80, 85, 90, 95]},  # For hist_max
        index=pd.to_datetime(["2022-01-01", "2022-01-02", "2022-01-03", "2022-01-04"]),
    )
    mock_ticker_instance.history.side_effect = [
        mock_hist_df_short,  # First call for HISTORY_PERIOD
        mock_hist_df_max,  # Second call for period="max"
    ]

    # Mock _get_eur_rate to return a fixed value for testing
    with patch("financial_analyzer._get_eur_rate", return_value=0.9):  # 1 USD = 0.9 EUR
        ticker_tuple = ("NASDAQ:AAPL", "AAPL")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:AAPL"
        assert result["Yahoo Symbol"] == "AAPL"
        assert result["Company"] == "Apple Inc."
        assert result["Price"] == 105.00
        assert result["Price (EUR)"] == 94.50  # 105 * 0.9
        assert result["SMA200"] == 104.50  # (104+105)/2
        assert result["SMA50"] == 104.50  # (104+105)/2
        assert result["RSI"] == 100.0  # Mocked data leads to this
        assert result["P/E (KGV)"] == 25.00
        assert (
            result["Trend"] == "STRONG BUY"
        )  # Price > SMA50 > SMA200, RSI ok, PE ok (25 < 30)
        assert (
            result["ATH/ATL"] == "Normal"
        )  # Current price 105, ATH 120, ATL 80. 5% threshold: 120*0.95 = 114, 80*1.05 = 84. 105 is between 84 and 114.
        assert (
            result["Valuation"] == "Fair (High PEG)"
        )  # PE 25 (Fair), PEG 25/(10*100) = 2.5 (High PEG)
        assert result["Status"] == "OK"
        assert result["Dividend Yield (%)"] == 0.50
        assert result["Market Cap"] == "2.00T"
        assert result["52W High (%)"] == -12.5
        assert result["52W Low (%)"] == 31.2
        assert result["D/E Ratio"] == 0.5
        assert result["Revenue Growth (%)"] == 15.0
        assert result["Profit Margin (%)"] == 20.0
        assert result["Beta"] == 1.2
        assert result["Sector"] == "Technology"


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_no_data(mock_logging, mock_config, MockTicker):
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,
        ("General", "rsi_period"): 14,
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
        ("General", "kgv_max_threshold"): 25,
    }.get((section, option), fallback)
    mock_config.getboolean.return_value = False  # Don't include optional metrics
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    mock_ticker_instance.info = {"longName": "No Data Co."}
    mock_ticker_instance.history.side_effect = [
        pd.DataFrame(),  # First call for hist_short (empty)
        pd.DataFrame(),  # Second call for period="max" (empty)
    ]

    with patch("financial_analyzer._get_eur_rate", return_value=1.0):
        ticker_tuple = ("NASDAQ:NODATA", "NODATA")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:NODATA"
        assert result["Yahoo Symbol"] == "NODATA"
        assert result["Company"] == "No Data Co."
        assert pd.isna(result["Price"])
        assert pd.isna(result["SMA200"])
        assert pd.isna(result["SMA50"])
        assert pd.isna(result["RSI"])
        assert pd.isna(result["P/E (KGV)"])
        assert result["Trend"] == "HOLD"  # Default for insufficient data
        assert result["ATH/ATL"] == "N/A"
        assert result["Valuation"] == "N/A"
        assert "Insufficient data (delisted or wrong symbol?)" in result["Status"]


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_api_error(mock_logging, mock_config, MockTicker):
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,
        ("General", "rsi_period"): 14,
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
        ("General", "kgv_max_threshold"): 25,
    }.get((section, option), fallback)
    mock_config.getboolean.return_value = False
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    # Mock ticker.info to succeed, but history to fail
    mock_ticker_instance.info = {"longName": "Error Co."}
    mock_ticker_instance.history.side_effect = Exception(
        "API Limit Exceeded"
    )  # Simulate API error on history fetch

    with patch("financial_analyzer._get_eur_rate", return_value=1.0):
        ticker_tuple = ("NASDAQ:ERROR", "ERROR")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:ERROR"
        assert result["Yahoo Symbol"] == "ERROR"
        assert result["Company"] == "Error Co."  # Company name should be available
        assert pd.isna(result["Price"])
        assert pd.isna(result["SMA200"])
        assert pd.isna(result["SMA50"])
        assert pd.isna(result["RSI"])
        assert pd.isna(result["P/E (KGV)"])
        assert result["Trend"] == "N/A"
        assert result["ATH/ATL"] == "N/A"
        assert result["Valuation"] == "N/A"
        assert "Failed after 1 attempts: API Limit Exceeded" in result["Status"]


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_kgv_threshold(mock_logging, mock_config, MockTicker):
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,
        ("General", "rsi_period"): 14,
        ("General", "kgv_max_threshold"): 20,  # Set a lower threshold
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
    }.get((section, option), fallback)
    mock_config.getboolean.return_value = False
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    mock_ticker_instance.info = {
        "longName": "High KGV Co.",
        "trailingPE": 25.0,  # KGV above threshold
        "earningsGrowth": 0.10,
        "currency": "USD",
        "fiftyTwoWeekHigh": 120,
        "fiftyTwoWeekLow": 80,
    }

    mock_hist_df_short = pd.DataFrame(
        {
            "Close": [100, 101, 102, 103, 104, 105],
            "High": [100, 110, 120, 105, 105, 105],
            "Low": [80, 85, 90, 95, 95, 95],
        },
        index=pd.to_datetime(
            [
                "2023-01-01",
                "2023-01-02",
                "2023-01-03",
                "2023-01-04",
                "2023-01-05",
                "2023-01-06",
            ]
        ),
    )
    mock_hist_df_max = pd.DataFrame(
        {"High": [100, 110, 120, 105], "Low": [80, 85, 90, 95]},  # For hist_max
        index=pd.to_datetime(["2022-01-01", "2022-01-02", "2022-01-03", "2022-01-04"]),
    )
    mock_ticker_instance.history.side_effect = [
        mock_hist_df_short,  # First call for HISTORY_PERIOD
        mock_hist_df_max,  # Second call for period="max"
    ]

    with patch("financial_analyzer._get_eur_rate", return_value=1.0):
        ticker_tuple = ("NASDAQ:HIGHKGV", "HIGHKGV")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:HIGHKGV"
        assert result["Yahoo Symbol"] == "HIGHKGV"
        assert result["Company"] == "High KGV Co."
        assert result["Price"] == 105.00
        assert result["SMA200"] == 104.50
        assert result["SMA50"] == 104.50
        assert result["RSI"] == 100.0
        assert result["P/E (KGV)"] == 25.00
        assert result["Trend"] == "HOLD"  # KGV is above threshold, so not BULLISH
        assert result["ATH/ATL"] == "Normal"
        assert (
            result["Valuation"] == "Fair (High PEG)"
        )  # PE 25 (Fair), PEG 2.5 (High PEG)
        assert result["Status"] == "OK"


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_no_pe_but_eps(mock_logging, mock_config, MockTicker):
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,
        ("General", "rsi_period"): 14,
        ("General", "kgv_max_threshold"): 30,
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
    }.get((section, option), fallback)
    mock_config.getboolean.return_value = False
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    mock_ticker_instance.info = {
        "longName": "EPS Only Co.",
        "trailingEps": 4.0,  # PE is missing, but EPS is present
        "trailingPE": None,
        "forwardPE": None,
        "earningsGrowth": 0.10,
        "currency": "USD",
        "fiftyTwoWeekHigh": 120,
        "fiftyTwoWeekLow": 80,
    }

    mock_hist_df_short = pd.DataFrame(
        {
            "Close": [100, 101, 102, 103, 104, 100],
            "High": [100, 110, 120, 105, 105, 105],
            "Low": [80, 85, 90, 95, 95, 95],
        },  # Price 100, EPS 4 -> KGV 25
        index=pd.to_datetime(
            [
                "2023-01-01",
                "2023-01-02",
                "2023-01-03",
                "2023-01-04",
                "2023-01-05",
                "2023-01-06",
            ]
        ),
    )
    mock_hist_df_max = pd.DataFrame(
        {"High": [100, 110, 120, 105], "Low": [80, 85, 90, 95]},  # For hist_max
        index=pd.to_datetime(["2022-01-01", "2022-01-02", "2022-01-03", "2022-01-04"]),
    )
    mock_ticker_instance.history.side_effect = [
        mock_hist_df_short,  # First call for HISTORY_PERIOD
        mock_hist_df_max,  # Second call for period="max"
    ]

    with patch("financial_analyzer._get_eur_rate", return_value=1.0):
        ticker_tuple = ("NASDAQ:EPSONLY", "EPSONLY")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:EPSONLY"
        assert result["Yahoo Symbol"] == "EPSONLY"
        assert result["Company"] == "EPS Only Co."
        assert result["Price"] == 100.00
        assert result["SMA200"] == 102.00  # (104+100)/2
        assert result["SMA50"] == 102.00
        assert (
            result["RSI"] == 50.0
        )  # Net change 0 over window (4 gains of +1, 1 loss of -4)
        assert result["P/E (KGV)"] == 25.00
        assert result["Trend"] == "BEARISH"  # Price 100 is not > SMA 102
        assert result["ATH/ATL"] == "Normal"
        assert (
            result["Valuation"] == "Fair (High PEG)"
        )  # PE 25 (Fair), PEG 2.5 (High PEG)
        assert result["Status"] == "OK"


@patch("financial_analyzer.yf.Ticker")
@patch("financial_analyzer.config")
@patch(
    "financial_analyzer.logging"
)  # Mock logging to prevent console output during tests
def test_get_financial_metrics_no_pe_no_eps(mock_logging, mock_config, MockTicker):
    mock_config.get.return_value = "1y"
    mock_config.getint.side_effect = lambda section, option, fallback=None: {
        ("General", "sma_period"): 2,
        ("General", "sma_short_period"): 2,
        ("General", "rsi_period"): 14,
        ("General", "kgv_max_threshold"): 30,
        ("General", "retries"): 1,
        ("General", "retry_delay_seconds"): 0,
        ("General", "ath_atl_threshold_percent"): 5,
    }.get((section, option), fallback)
    mock_config.getboolean.return_value = False
    mock_config.getfloat.side_effect = lambda section, option: {
        ("General", "pe_cheap_threshold"): 15.0,
        ("General", "pe_expensive_threshold"): 30.0,
        ("General", "peg_max_threshold"): 1.0,
    }.get((section, option))

    mock_ticker_instance = MagicMock()
    MockTicker.return_value = mock_ticker_instance

    mock_ticker_instance.info = {
        "longName": "No PE/EPS Co.",
        "trailingEps": None,
        "trailingPE": None,
        "forwardPE": None,
        "earningsGrowth": None,  # No earnings growth
        "currency": "USD",
        "fiftyTwoWeekHigh": 120,
        "fiftyTwoWeekLow": 80,
    }

    mock_hist_df_short = pd.DataFrame(
        {
            "Close": [100, 101, 102, 103, 104, 105],
            "High": [100, 110, 120, 105, 105, 105],
            "Low": [80, 85, 90, 95, 95, 95],
        },
        index=pd.to_datetime(
            [
                "2023-01-01",
                "2023-01-02",
                "2023-01-03",
                "2023-01-04",
                "2023-01-05",
                "2023-01-06",
            ]
        ),
    )
    mock_hist_df_max = pd.DataFrame(
        {"High": [100, 110, 120, 105], "Low": [80, 85, 90, 95]},  # For hist_max
        index=pd.to_datetime(["2022-01-01", "2022-01-02", "2022-01-03", "2022-01-04"]),
    )
    mock_ticker_instance.history.side_effect = [
        mock_hist_df_short,  # First call for HISTORY_PERIOD
        mock_hist_df_max,  # Second call for period="max"
    ]

    with patch("financial_analyzer._get_eur_rate", return_value=1.0):
        ticker_tuple = ("NASDAQ:NOPEEPS", "NOPEEPS")
        result = get_financial_metrics(ticker_tuple)

        assert result["Original Ticker"] == "NASDAQ:NOPEEPS"
        assert result["Yahoo Symbol"] == "NOPEEPS"
        assert result["Company"] == "No PE/EPS Co."
        assert result["Price"] == 105.00
        assert result["SMA200"] == 104.50
        assert result["SMA50"] == 104.50
        assert result["RSI"] == 100.0
        assert pd.isna(result["P/E (KGV)"])
        assert (
            result["Trend"] == "BULLISH"
        )  # Price > SMA, and KGV is N/A (which is treated as not exceeding threshold)
        assert result["ATH/ATL"] == "Normal"
        assert result["Valuation"] == "N/A"  # No PE or EPS, so no valuation
        assert result["Status"] == "OK"


@pytest.mark.parametrize(
    "pe_value, earnings_growth, expected_valuation",
    [
        (10.0, 0.20, "Very Cheap (PEG)"),  # Cheap PE, good PEG
        (10.0, 0.05, "Cheap (High PEG)"),  # Cheap PE, high PEG
        (20.0, 0.20, "Fair (Good PEG)"),  # Fair PE, good PEG
        (20.0, 0.05, "Fair (High PEG)"),  # Fair PE, high PEG
        (35.0, 0.40, "Expensive"),  # Expensive PE, good PEG (still expensive)
        (35.0, 0.05, "Very Expensive (PEG)"),  # Expensive PE, high PEG
        (10.0, None, "Cheap"),  # Cheap PE, no growth
        (20.0, None, "Fair"),  # Fair PE, no growth
        (35.0, None, "Expensive"),  # Expensive PE, no growth
        (pd.NA, 0.10, "N/A"),  # No PE, but growth, changed to pd.NA
        (pd.NA, None, "N/A"),  # No PE, no growth, changed to pd.NA
    ],
)
def test_determine_valuation_status_helper(
    pe_value, earnings_growth, expected_valuation
):
    info = {"earningsGrowth": earnings_growth}
    pe_cheap_threshold = 15.0
    pe_expensive_threshold = 30.0
    peg_max_threshold = 1.0

    valuation = _determine_valuation_status(
        pe_value, info, pe_cheap_threshold, pe_expensive_threshold, peg_max_threshold
    )
    assert valuation == expected_valuation


@pytest.mark.parametrize(
    "orig_ticker, yahoo_symbol, info, expected_model",
    [
        ("NYSE:FNV", "FNV", {}, "Royalty & Streaming"),
        ("TSX:WPM", "WPM.TO", {}, "Royalty & Streaming"),
        ("VOXR", "VOXR", {}, "Royalty & Streaming"),
        ("TFPM", "TFPM.TO", {}, "Royalty & Streaming"),
        ("RGLD", "RGLD", {}, "Royalty & Streaming"),
        ("FRA:RYL", "RYL.F", {}, "Royalty & Streaming"),
        ("Royal Gold", "RGLD", {}, "Royalty & Streaming"),
        (
            "UNKNOWN",
            "UNKNOWN",
            {"longName": "Royal Gold, Inc.", "sector": "Basic Materials"},
            "Royalty & Streaming",
        ),
        (
            "UNKNOWN",
            "UNKNOWN",
            {
                "longBusinessSummary": "Holds net smelter return royalties on gold projects.",
                "sector": "Basic Materials",
            },
            "Royalty & Streaming",
        ),
        (
            "UNKNOWN",
            "UNKNOWN",
            {"industry": "Gold", "sector": "Basic Materials"},
            "Operating Miner",
        ),
        (
            "NASDAQ:AAPL",
            "AAPL",
            {"industry": "Consumer Electronics", "sector": "Technology"},
            "Operating Company",
        ),
        ("", "", {}, "N/A"),
    ],
)
def test_determine_business_model(orig_ticker, yahoo_symbol, info, expected_model):
    model = determine_business_model(orig_ticker, yahoo_symbol, info)
    assert model == expected_model


@pytest.mark.parametrize(
    "info, expected_commodity, expected_category",
    [
        ({"industry": "Gold"}, "Gold", "Precious Metals"),
        ({"industry": "Silver"}, "Silver", "Precious Metals"),
        (
            {
                "industry": "Other Industrial Metals & Mining",
                "longBusinessSummary": "Explores for gold deposits in Canada.",
            },
            "Gold",
            "Precious Metals",
        ),
        (
            {
                "longName": "Sprott Physical Uranium Trust",
                "industry": "Asset Management",
                "longBusinessSummary": "Holds physical U3O8 uranium.",
            },
            "Uranium",
            "Critical Metals",
        ),
        ({"industry": "Copper"}, "Copper", "Critical Metals"),
        (
            {"longBusinessSummary": "Developing hard-rock spodumene lithium deposits."},
            "Lithium",
            "Critical Metals",
        ),
        (
            {"longBusinessSummary": "Focuses on nickel-cobalt sulfide exploration."},
            "Nickel",
            "Critical Metals",
        ),
        (
            {
                "longBusinessSummary": "High-grade rare earth elements and magnet metals project."
            },
            "Rare Earths",
            "Critical Metals",
        ),
        ({"industry": "Aluminum"}, "Aluminum", "Base Metals"),
        (
            {"longBusinessSummary": "Operating iron ore pellet export terminal."},
            "Iron Ore",
            "Base Metals",
        ),
        (
            {"industry": "Consumer Electronics", "sector": "Technology"},
            "Non-Resource",
            "Non-Resource",
        ),
        ({}, "N/A", "N/A"),
        (None, "N/A", "N/A"),
    ],
)
def test_determine_primary_commodity(info, expected_commodity, expected_category):
    res = determine_primary_commodity(info)
    assert res["Commodity"] == expected_commodity
    assert res["Commodity Category"] == expected_category


@pytest.mark.parametrize(
    "orig, yahoo, info, expected_stage",
    [
        ("FNV", "FNV.TO", {"industry": "Gold"}, "Royalty & Streaming"),
        (
            "SKE.TO",
            "SKE.TO",
            {
                "industry": "Other Industrial Metals & Mining",
                "sector": "Basic Materials",
                "longBusinessSummary": "Exploration and development stage company engaged in feasibility study and permitting of gold property.",
                "totalRevenue": 0,
                "operatingCashflow": -48000000,
                "freeCashflow": -850000000,
            },
            "Developer",
        ),
        (
            "WA1.AX",
            "WA1.AX",
            {
                "industry": "Copper",
                "sector": "Basic Materials",
                "longBusinessSummary": "Junior exploration company drilling discovery targets.",
                "totalRevenue": 0,
                "operatingCashflow": -2000000,
                "freeCashflow": -5000000,
            },
            "Junior Explorer",
        ),
        (
            "NEM",
            "NEM",
            {
                "industry": "Gold",
                "sector": "Basic Materials",
                "longBusinessSummary": "Engages in the production and exploration of gold mines.",
                "totalRevenue": 15000000000,
                "operatingCashflow": 12000000000,
            },
            "Producer",
        ),
        (
            "AAPL",
            "AAPL",
            {"industry": "Consumer Electronics", "sector": "Technology"},
            "Non-Mining",
        ),
        ("", "", {}, "N/A"),
    ],
)
def test_determine_mining_lifecycle(orig, yahoo, info, expected_stage):
    stage = determine_mining_lifecycle(orig, yahoo, info)
    assert stage == expected_stage


def test_calculate_cash_runway_positive_cashflow():
    info = {
        "totalCash": 500000000,
        "totalDebt": 100000000,
        "operatingCashflow": 300000000,
        "freeCashflow": 200000000,
        "marketCap": 2000000000,
    }
    res = calculate_cash_runway(info)
    assert res["Annual Cash Burn"] == 0.0
    assert pd.isna(res["Cash Runway (Mos)"])
    assert res["Dilution Risk"] == "Low (Cash Flow +)"
    assert res["Net Cash"] == 400000000
    assert res["Net Cash Backing (%)"] == 20.0
    assert res["Cash Backing (%)"] == 25.0


def test_calculate_cash_runway_burning_cash_safe():
    info = {
        "totalCash": 100000000,
        "totalDebt": 0,
        "operatingCashflow": -10000000,
        "freeCashflow": -20000000,
        "marketCap": 200000000,
    }
    res = calculate_cash_runway(info)
    # Annual burn = 20M, Cash = 100M -> 5 years = 60 months
    assert res["Annual Cash Burn"] == 20000000.0
    assert res["Cash Runway (Mos)"] == 60.0
    assert res["Dilution Risk"] == "Low (> 36 mos)"
    assert res["Net Cash Backing (%)"] == 50.0


def test_calculate_cash_runway_moderate():
    info = {
        "totalCash": 25000000,
        "totalDebt": 5000000,
        "operatingCashflow": -15000000,
        "freeCashflow": -20000000,
        "marketCap": 100000000,
    }
    res = calculate_cash_runway(info)
    # Burn = 20M, Cash = 25M -> 1.25 years = 15 months
    assert res["Cash Runway (Mos)"] == 15.0
    assert res["Dilution Risk"] == "Moderate (12–36 mos)"


def test_calculate_cash_runway_high_dilution():
    info = {
        "totalCash": 5000000,
        "totalDebt": 2000000,
        "operatingCashflow": -10000000,
        "freeCashflow": -12000000,
        "marketCap": 30000000,
    }
    res = calculate_cash_runway(info)
    # Burn = 12M, Cash = 5M -> 5/12 * 12 = 5 months
    assert res["Cash Runway (Mos)"] == 5.0
    assert res["Dilution Risk"] == "High (< 12 mos)"


def test_calculate_cash_runway_empty():
    res = calculate_cash_runway(None)
    assert res["Dilution Risk"] == "N/A"
    assert pd.isna(res["Cash Runway (Mos)"])


def test_calculate_snowflake_scores_for_junior_explorer():
    # Junior explorer with strong runway and net cash backing
    metrics = {
        "Mining Lifecycle": "Junior Explorer",
        "P/E (KGV)": pd.NA,
        "Valuation": "N/A",
        "Target Upside (%)": 45.0,
        "Recommendation": "strong buy",
        "Trend": "STRONG BUY",
        "52W High (%)": -10.0,
        "Profit Margin (%)": pd.NA,
        "Cash Runway (Mos)": 30.0,
        "Net Cash": 50000000,
        "Net Cash Backing (%)": 35.0,
        "D/E Ratio": 0.05,
        "Beta": 0.95,
        "Dividend Yield (%)": pd.NA,
    }
    scores = calculate_snowflake_scores(metrics)
    assert scores["Dividend"] == 0
    assert scores["Value"] >= 4
    assert scores["Future"] >= 4
    assert scores["Past"] >= 4
    assert scores["Health"] >= 5
    assert scores["Total"] >= 17


def test_buy_score_high_dilution_flag():
    metrics = {
        "Price": 1.0,
        "Trend": "HOLD",
        "Dilution Risk": "High (< 12 mos)",
        "Cash Runway (Mos)": 4.0,
        "Net Cash Backing (%)": 2.0,
        "Target Upside (%)": 10.0,
        "Recommendation": "Hold",
    }
    _, _, _, risks = _calculate_buy_score(metrics)
    assert any("High Dilution Risk" in r for r in risks)


def test_calculate_buy_score_stage_aware_junior_and_producer():
    # Junior Explorer with strong cash backing, runway, low debt, and lagging metal setup
    junior = {
        "Mining Lifecycle": "Junior Explorer",
        "Valuation": "Cheap",
        "Trend": "BULLISH",
        "RSI": 42.0,
        "D/E Ratio": 0.05,
        "Profit Margin (%)": -120.0,
        "Revenue Growth (%)": -50.0,
        "Target Upside (%)": 40.0,
        "Recommendation": "Buy (3)",
        "52W Low (%)": 8.0,
        "Cash Runway (Mos)": 30.0,
        "Dilution Risk": "Moderate (12–36 mos)",
        "Net Cash Backing (%)": 32.0,
        "Metal Divergence": "Lagging Metal (Setup)",
    }
    j_score, j_rating, j_strengths, j_risks = _calculate_buy_score(junior)
    assert j_score >= 75
    assert j_rating == "Top Opportunity"
    assert not any("Value Trap" in r for r in j_risks)
    assert any("Lagging rising spot metal" in s for s in j_strengths)

    # Producer with attractive EV/EBITDA and FCF Yield
    producer = {
        "Mining Lifecycle": "Producer",
        "Business Model": "Operating Miner",
        "P/E (KGV)": 14.0,
        "EV/EBITDA": 6.5,
        "FCF Yield (%)": 8.5,
        "Valuation": "Cheap",
        "Trend": "STRONG BUY",
        "RSI": 48.0,
        "D/E Ratio": 0.3,
        "Profit Margin (%)": 22.0,
        "Revenue Growth (%)": 18.0,
        "Target Upside (%)": 25.0,
        "Recommendation": "Strong Buy (8)",
    }
    p_score, p_rating, p_strengths, _ = _calculate_buy_score(producer)
    assert p_score >= 75
    assert p_rating == "Top Opportunity"
    assert any("EV/EBITDA" in s for s in p_strengths)
    assert any("FCF yield" in s for s in p_strengths)


def test_get_optional_metrics_mining_multiples():
    from financial_analyzer import _get_optional_metrics

    info = {
        "sector": "Basic Materials",
        "industry": "Gold",
        "marketCap": 1_000_000_000,
        "freeCashflow": 80_000_000,
        "enterpriseToEbitda": 7.25,
        "totalCash": 200_000_000,
        "totalDebt": 50_000_000,
        "totalRevenue": 500_000_000,
        "operatingCashflow": 120_000_000,
    }
    res = _get_optional_metrics(info, original_ticker="NEM", yahoo_symbol="NEM")
    assert res["EV/EBITDA"] == 7.25
    assert res["FCF Yield (%)"] == 8.0
    assert res["P/FCF"] == 12.5
    assert res["Commodity"] == "Gold"
    assert res["Mining Lifecycle"] == "Producer"


def test_calculate_metal_relative_metrics():
    import numpy as np

    from financial_analyzer import calculate_metal_relative_metrics

    dates = pd.date_range("2025-01-01", periods=100, freq="B")
    # Metal trends steadily up (+20% over window with small oscillations)
    noise = np.sin(np.arange(100) * 0.4) * 2.0
    metal_close = np.linspace(2000.0, 2400.0, 100) + noise * 10.0
    # Stock lags behind metal (-10% over 3M while sharing daily oscillations)
    stock_close = np.linspace(10.0, 9.0, 100) + noise * 0.1

    metal_df = pd.DataFrame({"Close": metal_close}, index=dates)
    stock_df = pd.DataFrame({"Close": stock_close}, index=dates)

    res = calculate_metal_relative_metrics(
        stock_df, "Gold", dilution_risk="Low (> 36 mos)", benchmark_hist=metal_df
    )
    assert res["Metal Benchmark"] == "GC=F"
    assert pd.notna(res["Metal Beta (90d)"])
    assert pd.notna(res["Metal Corr (90d)"])
    assert res["vs Metal 3M (%)"] < -5.0
    assert res["Metal Divergence"] == "Lagging Metal (Setup)"

    res_high_dil = calculate_metal_relative_metrics(
        stock_df, "Gold", dilution_risk="High (< 12 mos)", benchmark_hist=metal_df
    )
    assert res_high_dil["Metal Divergence"] == "Lagging (Dilution Risk)"


def test_get_precious_metals_macro():
    import financial_analyzer as fa

    dates = pd.date_range("2025-01-01", periods=220, freq="B")

    def _make_hist(start: float, end: float, last_month_mult: float = 1.0) -> pd.DataFrame:
        vals = pd.Series(
            [start + (end - start) * i / 219 for i in range(220)], index=dates
        )
        if last_month_mult != 1.0:
            vals.iloc[-1] = vals.iloc[-22] * last_month_mult
        return pd.DataFrame({"Close": vals, "High": vals * 1.01, "Low": vals * 0.99})

    mock_histories = {
        "GC=F": _make_hist(2200.0, 2700.0, last_month_mult=1.08),
        "SI=F": _make_hist(25.0, 30.0, last_month_mult=1.06),  # GSR ~ 90 (>80)
        "PL=F": _make_hist(950.0, 1000.0),
        "PA=F": _make_hist(900.0, 950.0),
        "HG=F": _make_hist(4.0, 4.3),
        "GDX": _make_hist(35.0, 40.0, last_month_mult=1.01),  # Lags Gold 1M
        "GDXJ": _make_hist(42.0, 48.0, last_month_mult=1.00),
        "SIL": _make_hist(30.0, 34.0, last_month_mult=0.98),  # Lags Silver 1M
        "DX-Y.NYB": _make_hist(104.0, 102.0),
        "CL=F": _make_hist(75.0, 70.0),  # Gold/Oil > 35 (AISC margin tailwind)
        "^TNX": _make_hist(4.5, 4.1, last_month_mult=0.92),  # Falling 10Y yield
        "TIP": _make_hist(106.0, 109.0),
        "^GSPC": _make_hist(5200.0, 5800.0),
    }

    with (
        patch.object(
            fa, "_get_benchmark_history", side_effect=lambda sym, period="1y": mock_histories[sym]
        ),
        patch.object(fa, "_get_eur_rate", return_value=0.92),
    ):
        macro = fa.get_precious_metals_macro()

    assert macro["ratios"]["gold_silver_ratio"] > 80.0
    assert macro["ratios"]["gsr_signal"] == "Silver Cheap (>80)"
    assert macro["ratios"]["gdx_gold_1m_spread"] <= -3.0
    assert macro["ratios"]["sil_silver_1m_spread"] <= -3.0
    assert macro["ratios"]["gold_oil_ratio"] >= 30.0
    assert "gold_sp500_ratio" in macro["ratios"]
    assert macro["ratios"]["tnx_1m_chg_pct"] < -5.0
    assert any("Gold/Silver Ratio" in s for s in macro["signals"])
    assert any("Gold/Oil Ratio" in s for s in macro["signals"])
    assert any("GDX" in s for s in macro["signals"])


def test_dilution_burn_and_insider_helpers():
    import financial_analyzer as fa

    # 1. Share dilution: 100M -> 125M over 1 year = +25.0%
    q_bs = pd.DataFrame(
        {
            pd.Timestamp("2026-09-30"): [125_000_000],
            pd.Timestamp("2026-06-30"): [120_000_000],
            pd.Timestamp("2025-09-30"): [100_000_000],
        },
        index=["Ordinary Shares Number"],
    )
    assert fa._compute_share_dilution_pct(q_bs) == 25.0

    # 2. Burn trend: recent 2 quarters burn (-8M) vs prior 2 quarters (-4M) -> Accelerating Burn
    q_cf_accel = pd.DataFrame(
        {
            pd.Timestamp("2026-09-30"): [-4_000_000],
            pd.Timestamp("2026-06-30"): [-4_000_000],
            pd.Timestamp("2026-03-31"): [-2_000_000],
            pd.Timestamp("2025-12-31"): [-2_000_000],
        },
        index=["Free Cash Flow"],
    )
    assert fa._compute_burn_trend(q_cf_accel) == "Accelerating Burn"

    q_cf_pos = pd.DataFrame(
        {
            pd.Timestamp("2026-09-30"): [5_000_000],
            pd.Timestamp("2026-06-30"): [3_000_000],
        },
        index=["Free Cash Flow"],
    )
    assert fa._compute_burn_trend(q_cf_pos) == "Cash Flow +"

    # 3. Insider signal
    ins_df = pd.DataFrame(
        {
            "Insider Purchases Last 6m": ["Purchases", "Sales", "Net Shares Purchased (Sold)"],
            "Shares": [150_000, 10_000, 140_000],
            "Trans": [4, 1, 5],
        }
    )
    sig, net_sh = fa._compute_insider_signal(ins_df)
    assert sig == "Strong Buying"
    assert net_sh == 140_000

    # End-to-end wrapper
    mock_ticker = MagicMock()
    mock_ticker.quarterly_balance_sheet = q_bs
    mock_ticker.quarterly_cashflow = q_cf_accel
    mock_ticker.insider_purchases = ins_df
    res = fa.calculate_dilution_and_insider_signals(
        mock_ticker, info={"heldPercentInsiders": 0.145}, fetch_statements=True
    )
    assert res["Share Dilution 1Y (%)"] == 25.0
    assert res["Burn Trend"] == "Accelerating Burn"
    assert res["Insider Signal"] == "Strong Buying"
    assert res["Insider Held (%)"] == 14.5


def test_buy_score_dilution_and_insider_adjustments():
    metrics = {
        "Mining Lifecycle": "Junior Explorer",
        "Valuation": "Cheap",
        "Trend": "BULLISH",
        "RSI": 45.0,
        "D/E Ratio": 0.1,
        "Cash Runway (Mos)": 28.0,
        "Dilution Risk": "Low (> 36 mos)",
        "Net Cash Backing (%)": 25.0,
        "Target Upside (%)": 35.0,
        "Recommendation": "Buy",
        "Share Dilution 1Y (%)": 35.0,
        "Burn Trend": "Accelerating Burn",
        "Insider Signal": "Strong Buying",
    }
    _, _, strengths, risks = _calculate_buy_score(metrics)
    assert any("Heavy Share Dilution" in r for r in risks)
    assert any("Accelerating quarterly cash burn" in r for r in risks)
    assert any("Strong insider open-market buying" in s for s in strengths)


def test_calculate_capital_allocation_plan():
    from financial_analyzer import calculate_capital_allocation_plan

    analysis_df = pd.DataFrame(
        [
            {
                "Company": "Wheaton Precious Metals",
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Commodity": "Gold",
                "Buy Score": 82,
                "Dilution Risk": "Low (Cash Flow +)",
                "Metal Divergence": "Lagging Metal (Setup)",
                "Currency": "USD",
                "Price": 60.0,
                "Price (EUR)": 55.0,
                "Status": "OK",
            },
            {
                "Company": "Dilutive Junior",
                "Yahoo Symbol": "DIL.V",
                "Mining Lifecycle": "Junior Explorer",
                "Commodity": "Silver",
                "Buy Score": 45,
                "Dilution Risk": "High (< 12 mos)",
                "Metal Divergence": "Lagging (Dilution Risk)",
                "Currency": "EUR",
                "Price": 1.0,
                "Price (EUR)": pd.NA,
                "Status": "OK",
            },
        ]
    )
    tickers = [
        {
            "original": "WPM",
            "yahoo": "WPM",
            "display_name": "Wheaton",
            "shares": 10.0,
            "avg_cost": 50.0,
            "target_weight": 80.0,
        },
        {
            "original": "DIL.V",
            "yahoo": "DIL.V",
            "display_name": "Dilutive Junior",
            "shares": 100.0,
            "avg_cost": 1.2,
            "target_weight": 20.0,
        },
    ]

    plan_df, summary = calculate_capital_allocation_plan(
        analysis_df, tickers, deploy_amount_eur=1000.0
    )
    assert summary["total_value_eur"] == 650.0
    assert summary["has_holdings"] is True
    wpm_row = plan_df[plan_df["Yahoo Symbol"] == "WPM"].iloc[0]
    dil_row = plan_df[plan_df["Yahoo Symbol"] == "DIL.V"].iloc[0]
    assert wpm_row["Deploy (EUR)"] == 1000.0
    assert dil_row["Deploy (EUR)"] == 0.0
    assert wpm_row["Est. Shares"] > 18.0


def test_enrich_stock_info_and_fx_target_conversion():
    import financial_analyzer as fa

    fa._primary_info_cache.clear()
    primary_info = {
        "currency": "USD",
        "targetMeanPrice": 200.0,
        "recommendationKey": "buy",
        "numberOfAnalystOpinions": 10,
        "totalCash": 500_000_000,
    }

    with (
        patch.object(fa, "_get_cached_primary_ticker", return_value=(primary_info, MagicMock())),
        patch.object(fa, "_get_eur_rate", side_effect=lambda c: 0.90 if c == "USD" else 1.0),
    ):
        eur_info = {"longName": "Royal Gold Inc", "currency": "EUR"}
        enriched = fa._enrich_stock_info("RG3.MU", "RG3.MU", eur_info)
        assert enriched["_primarySymbol"] == "RGLD"
        assert enriched["_targetFromPrimary"] is True
        assert enriched["totalCash"] == 500_000_000

        # 200 USD * 0.90 EUR/USD = 180 EUR; against 150 EUR price => +20.0% upside
        analyst = fa._get_analyst_metrics(enriched, curr_p=150.0)
        assert analyst["Target Price"] == 180.0
        assert analyst["Target Upside (%)"] == 20.0


def test_calculate_entry_timing_metrics():
    from financial_analyzer import _calculate_entry_timing_metrics

    dates = pd.date_range("2026-01-01", periods=30, freq="B")
    hist = pd.DataFrame(
        {
            "High": [102.0] * 30,
            "Low": [98.0] * 30,
            "Close": [100.0] * 30,
        },
        index=dates,
    )
    res = _calculate_entry_timing_metrics(hist, curr_p=100.0, sma50=95.0, sma200=80.0)
    assert res["ATR (%)"] == 4.0
    assert res["vs SMA50 (%)"] == 5.3
    assert res["vs SMA200 (%)"] == 25.0


def test_jurisdiction_duplicates_and_alerts():
    from financial_analyzer import (
        determine_jurisdiction_risk,
        evaluate_alerts,
        find_duplicate_holdings,
    )

    # Jurisdiction risk tiers
    t1 = determine_jurisdiction_risk(
        {"country": "Canada", "longBusinessSummary": "Operates gold mines in Ontario and Quebec."}
    )
    assert t1["Jurisdiction Tier"] == "Tier 1 (Low Risk)"

    t3 = determine_jurisdiction_risk(
        {"country": "Canada", "longBusinessSummary": "Gold exploration project located in Mali."}
    )
    assert t3["Jurisdiction Tier"] == "Tier 3 (Elevated)"

    div = determine_jurisdiction_risk(
        {"country": "Canada", "longBusinessSummary": "Holds a diverse portfolio of royalties globally."}
    )
    assert div["Jurisdiction Tier"] == "Diversified"

    # Cross-listed duplicate detection
    df = pd.DataFrame(
        [
            {"Yahoo Symbol": "RG3.MU", "Primary Symbol": "RGLD", "Company": "Royal Gold", "Buy Score": 80, "RSI": 45.0, "vs Metal 3M (%)": -9.0, "Metal Divergence": "Lagging Metal (Setup)", "Dilution Risk": "Low (Cash Flow +)", "Insider Signal": "Net Buying", "Status": "OK"},
            {"Yahoo Symbol": "RGLD", "Primary Symbol": "RGLD", "Company": "Royal Gold", "Buy Score": 80, "RSI": 45.0, "vs Metal 3M (%)": -9.0, "Metal Divergence": "Lagging Metal (Setup)", "Dilution Risk": "Low (Cash Flow +)", "Insider Signal": "Net Buying", "Status": "OK"},
            {"Yahoo Symbol": "BAD.V", "Primary Symbol": "BAD.V", "Company": "Bad Junior", "Buy Score": 82, "RSI": 25.0, "vs Metal 3M (%)": -15.0, "Metal Divergence": "Lagging (Dilution Risk)", "Dilution Risk": "High (< 12 mos)", "Insider Signal": "Neutral", "Status": "OK"},
        ]
    )
    dupes = find_duplicate_holdings(df)
    assert len(dupes) == 1
    assert dupes[0]["primary_symbol"] == "RGLD"
    assert set(dupes[0]["symbols"]) == {"RG3.MU", "RGLD"}

    alerts = evaluate_alerts(df, rules={"min_buy_score": 75, "require_low_dilution": True})
    assert all(a["Yahoo Symbol"] != "BAD.V" for a in alerts)
    assert any("Lagging metal" in a["Reasons"] for a in alerts)


def test_catalysts_correlation_and_buy_targets():
    import numpy as np

    from financial_analyzer import (
        annotate_buy_targets,
        calculate_correlation_matrix,
        evaluate_alerts,
        get_ticker_catalysts,
    )

    # 1. Buy target annotation & alert trigger
    df = pd.DataFrame(
        [
            {"Yahoo Symbol": "WPM", "Company": "Wheaton", "Price": 48.0, "Buy Score": 60, "Dilution Risk": "Low (Cash Flow +)", "Status": "OK"},
            {"Yahoo Symbol": "NEM", "Company": "Newmont", "Price": 55.0, "Buy Score": 58, "Dilution Risk": "Low (Cash Flow +)", "Status": "OK"},
        ]
    )
    meta = [
        {"yahoo": "WPM", "buy_target": 50.0, "notes": "Core royalty add"},
        {"yahoo": "NEM", "buy_target": 45.0, "notes": "Wait for pullback"},
    ]
    ann = annotate_buy_targets(df, meta)
    assert ann[ann["Yahoo Symbol"] == "WPM"].iloc[0]["In Buy Zone"] == "BUY ZONE"
    assert "above" in ann[ann["Yahoo Symbol"] == "NEM"].iloc[0]["In Buy Zone"]
    alerts = evaluate_alerts(ann, rules={"min_buy_score": 90, "max_rsi": 10.0, "max_vs_metal_3m": -50.0})
    assert len(alerts) == 1
    assert "In Buy Zone" in alerts[0]["Reasons"]

    # 2. Correlation matrix
    dates = pd.date_range("2026-01-01", periods=30, freq="B")
    rng = np.random.default_rng(42)
    base = 100 + np.cumsum(rng.normal(0.1, 1.0, 30))
    corr_df = calculate_correlation_matrix(
        {
            "WPM": pd.DataFrame({"Close": base}, index=dates),
            "GC=F": pd.DataFrame({"Close": base * 25.0}, index=dates),
        },
        lookback_days=25,
    )
    assert corr_df.shape == (2, 2)
    assert corr_df.loc["WPM", "GC=F"] == 1.0

    # 3. Ticker catalysts (news tagging + calendar fallback to primary symbol)
    mock_de = MagicMock()
    mock_de.news = []
    mock_de.calendar = {}
    mock_primary = MagicMock()
    mock_primary.news = [
        {
            "content": {
                "title": "Miner closes $20M bought deal financing",
                "provider": {"displayName": "MiningNews"},
                "pubDate": "2026-12-20T10:00:00Z",
                "canonicalUrl": {"url": "https://example.com/news"},
            }
        }
    ]
    mock_primary.calendar = {"Earnings Date": ["2027-02-15"]}
    with patch("financial_analyzer.yf.Ticker", side_effect=[mock_de, mock_primary]):
        cats = get_ticker_catalysts("X9C.F", primary_symbol="MTA")
        assert len(cats["news"]) == 1
        assert "Dilution / Financing" in cats["news"][0]["tags"]
        assert cats["calendar"]["Earnings Date"] == "2027-02-15"


def test_calculate_portfolio_risk_metrics():
    from financial_analyzer import calculate_portfolio_risk_metrics

    df = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Commodity": "Gold",
                "Currency": "EUR",
                "Price": 50.0,
                "Price (EUR)": pd.NA,
                "Metal Beta (90d)": 1.0,
                "ATR (%)": 2.0,
                "Status": "OK",
            },
            {
                "Yahoo Symbol": "AG",
                "Mining Lifecycle": "Producer",
                "Commodity": "Silver",
                "Currency": "EUR",
                "Price": 10.0,
                "Price (EUR)": pd.NA,
                "Metal Beta (90d)": 2.0,
                "ATR (%)": 6.0,
                "Status": "OK",
            },
        ]
    )
    tickers = [
        {"yahoo": "WPM", "shares": 10.0},  # 500 EUR
        {"yahoo": "AG", "shares": 50.0},   # 500 EUR
    ]
    res = calculate_portfolio_risk_metrics(df, tickers)
    assert res["weighted"] is True
    assert res["total_value_eur"] == 1000.0
    assert res["blended_metal_beta"] == 1.5
    assert res["weighted_atr_pct"] == 4.0
    assert len(res["lifecycle_exposure"]) == 2
    assert len(res["commodity_exposure"]) == 2


def test_lassonde_curve_2_regime_and_classification():
    from financial_analyzer import (
        annotate_lassonde_curve_2,
        classify_lassonde_curve_2,
        detect_lassonde_market_regime,
        sample_lassonde_curve_points,
    )

    bull_macro = {
        "by_symbol": {
            "GC=F": {"trend": "STRONG BUY", "chg_3m_pct": 12.0},
            "SI=F": {"trend": "BULLISH", "chg_3m_pct": 10.0},
            "HG=F": {"trend": "BULLISH"},
            "GDX": {"trend": "STRONG BUY"},
        },
        "ratios": {"gold_oil_ratio": 34.0},
    }
    bull_reg = detect_lassonde_market_regime(bull_macro)
    assert bull_reg["regime"] == "Bull Market"
    assert bull_reg["curve_mode"] == "Bull Market"
    assert bull_reg["score"] == 5

    bear_reg = detect_lassonde_market_regime({"by_symbol": {}, "ratios": {}})
    assert bear_reg["regime"] == "Classic (Bear/Neutral)"
    assert bear_reg["curve_mode"] == "Classic"

    sampled_bull = sample_lassonde_curve_points("Bull Market")
    sampled_classic = sample_lassonde_curve_points("Classic")
    assert set(sampled_bull.keys()) == {
        "main",
        "T1: Sustained Growth",
        "T2: Plateau",
        "T3: Peak & Decline",
    }
    # Bull Market version re-rates higher than Classic across the lifecycle
    assert max(sampled_bull["main"][1]) > max(sampled_classic["main"][1])

    # Producer T1 Growth vs. T3 Decline
    t1_row = classify_lassonde_curve_2(
        {
            "Mining Lifecycle": "Producer",
            "Revenue Growth (%)": 22.0,
            "FCF Yield (%)": 6.5,
            "Profit Margin (%)": 18.0,
            "Trend": "STRONG BUY",
            "Buy Score": 82,
        },
        regime="Bull Market",
    )
    assert t1_row["Lassonde Trajectory"] == "T1: Sustained Growth"
    assert t1_row["Lassonde 2.0 Stage"] == "Producer — T1 Growth"

    t3_row = classify_lassonde_curve_2(
        {
            "Mining Lifecycle": "Producer",
            "Revenue Growth (%)": -12.0,
            "FCF Yield (%)": -5.0,
            "Profit Margin (%)": -4.0,
            "D/E Ratio": 1.6,
            "Trend": "BEARISH",
        },
        regime="Classic",
    )
    assert t3_row["Lassonde Trajectory"] == "T3: Peak & Decline"

    # Developer Valley of Death vs. Late Dev Re-Rating
    valley_row = classify_lassonde_curve_2(
        {
            "Mining Lifecycle": "Developer",
            "Dilution Risk": "High (< 12 mos)",
            "vs SMA200 (%)": -22.0,
            "52W High (%)": -45.0,
            "Trend": "BEARISH",
        },
        regime="Classic",
    )
    assert valley_row["Lassonde 2.0 Stage"] == "Valley of Death"
    assert 34.0 <= valley_row["Lassonde X"] <= 54.0

    rerate_row = classify_lassonde_curve_2(
        {
            "Mining Lifecycle": "Developer",
            "Dilution Risk": "Low (> 36 mos)",
            "Cash Runway (Mos)": 40.0,
            "vs SMA200 (%)": 12.0,
            "Trend": "STRONG BUY",
            "Insider Signal": "Net Buying",
        },
        regime="Bull Market",
    )
    assert rerate_row["Lassonde 2.0 Stage"] == "Late Dev / Re-Rating"
    assert rerate_row["Lassonde X"] > valley_row["Lassonde X"]

    # DataFrame annotation skips non-mining rows cleanly
    df = pd.DataFrame(
        [
            {"Yahoo Symbol": "WPM", "Mining Lifecycle": "Royalty & Streaming"},
            {"Yahoo Symbol": "AAPL", "Mining Lifecycle": "Non-Mining"},
        ]
    )
    annotated = annotate_lassonde_curve_2(df, regime="Bull Market")
    assert annotated.loc[0, "Lassonde 2.0 Stage"] == "Royalty (T1 Growth)"
    assert annotated.loc[1, "Lassonde 2.0 Stage"] == "N/A"
    assert pd.isna(annotated.loc[1, "Lassonde X"])


def test_screaming_buys_confluence_and_disqualifiers():
    from financial_analyzer import (
        annotate_screaming_buys,
        classify_screaming_buy,
        evaluate_alerts,
    )

    # 1. Producer hitting all 4 core gates + bonus catalysts -> SCREAMING BUY
    sb = classify_screaming_buy(
        {
            "Mining Lifecycle": "Producer",
            "Buy Score": 82,
            "Opportunity Rating": "Top Opportunity",
            "Snowflake Score": 22,
            "Valuation": "Very Cheap (PEG)",
            "Dilution Risk": "Low (Cash Flow +)",
            "Lassonde 2.0 Stage": "Producer — T1 Growth",
            "Lassonde Trajectory": "T1: Sustained Growth",
            "Metal Divergence": "Lagging Metal (Setup)",
            "Insider Signal": "Strong Buying",
            "In Buy Zone": "BUY ZONE",
            "Jurisdiction Tier": "Tier 1 (Low Risk)",
        }
    )
    assert sb["Conviction"] == "SCREAMING BUY"
    assert sb["Core Criteria Hit"] == "4/4"
    assert sb["Conviction Score"] >= 95
    assert "In Buy Zone" in sb["Conviction Bonus"]
    assert "Metal Catch-up" in sb["Conviction Bonus"]

    # 2. Early-stage developer uses 16/24 Snowflake threshold + Net Cash Backing
    early_sb = classify_screaming_buy(
        {
            "Mining Lifecycle": "Developer",
            "Buy Score": 78,
            "Opportunity Rating": "Top Opportunity",
            "Snowflake Score": 17,
            "Valuation": "Cheap (P/B)",
            "Net Cash Backing (%)": 32.0,
            "Dilution Risk": "Low (> 36 mos)",
            "Lassonde 2.0 Stage": "Late Dev / Re-Rating",
        }
    )
    assert early_sb["Conviction"] == "SCREAMING BUY"
    assert "17/24" in early_sb["Conviction Reasons"]

    # 3. Disqualifier (High dilution or T3 Peak & Decline) blocks SCREAMING BUY
    blocked = classify_screaming_buy(
        {
            "Mining Lifecycle": "Producer",
            "Buy Score": 80,
            "Opportunity Rating": "Top Opportunity",
            "Snowflake Score": 23,
            "Valuation": "Very Cheap (PEG)",
            "Dilution Risk": "High (< 12 mos)",
            "Lassonde Trajectory": "T3: Peak & Decline",
        }
    )
    assert blocked["Conviction"] == "Standard"
    assert "Blocked:" in blocked["Conviction Reasons"]

    # 4. Near-miss (3/4 criteria, Buy Score >= 70) -> High Conviction
    near = classify_screaming_buy(
        {
            "Mining Lifecycle": "Producer",
            "Buy Score": 76,
            "Opportunity Rating": "Top Opportunity",
            "Snowflake Score": 18,  # below 20/30
            "Valuation": "Very Cheap (PEG)",
            "Dilution Risk": "Low (Cash Flow +)",
        }
    )
    assert near["Conviction"] == "High Conviction"
    assert near["Core Criteria Hit"] == "3/4"
    assert "missing:" in near["Conviction Reasons"]

    # 5. DataFrame annotation + evaluate_alerts integration
    df = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "AGI",
                "Company": "Alamos Gold",
                "Mining Lifecycle": "Producer",
                "Buy Score": 84,
                "Opportunity Rating": "Top Opportunity",
                "Snowflake Score": 23,
                "Valuation": "Very Cheap (PEG)",
                "Dilution Risk": "Low (Cash Flow +)",
                "Status": "OK",
            }
        ]
    )
    ann = annotate_screaming_buys(df)
    assert ann.loc[0, "Conviction"] == "SCREAMING BUY"
    alerts = evaluate_alerts(ann)
    assert len(alerts) == 1
    assert "SCREAMING BUY (4/4 confluence)" in alerts[0]["Reasons"]
