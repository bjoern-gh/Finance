"""Unit tests for UI data representation formatting in streamlit_app."""

import pandas as pd

from streamlit_app import (
    KNOWN_FLOAT_COLUMNS,
    build_correlation_heatmap,
    build_lassonde_curve_2_chart,
    build_metal_comparison_chart,
    build_opportunity_scatter,
    build_peer_comparison_chart,
    build_snowflake_radar,
    format_2_decimals,
    format_target_upside,
    get_column_config,
    style_dataframe,
)


def test_format_2_decimals():
    assert format_2_decimals(1.2) == "1.20"
    assert format_2_decimals(1.200000) == "1.20"
    assert format_2_decimals(123.456) == "123.46"
    assert format_2_decimals(10) == "10.00"
    assert format_2_decimals(-5.1) == "-5.10"
    assert format_2_decimals(None) == "N/A"
    assert format_2_decimals(pd.NA) == "N/A"
    assert format_2_decimals("N/A") == "N/A"
    assert format_2_decimals("") == "N/A"
    assert format_2_decimals("invalid") == "invalid"


def test_format_target_upside():
    assert format_target_upside(15.6) == "16%"
    assert format_target_upside(25.0) == "25%"
    assert format_target_upside(-3.2) == "-3%"
    assert format_target_upside(0.0) == "0%"
    assert format_target_upside(None) == "-"
    assert format_target_upside(pd.NA) == "-"
    assert format_target_upside("N/A") == "-"
    assert format_target_upside("") == "-"


def test_get_column_config():
    df = pd.DataFrame(
        {
            "Company": ["Apple", "Microsoft"],
            "Price": [1.2, 123.4567],
            "Buy Score": [85, 60],
            "Snowflake Score": [20, 15],
            "Target Upside (%)": [15.6, -3.2],
            "52W High (%)": [-5.12, -12.34],
            "Custom Float": [3.1415, 2.7182],
            "Custom Int": [1, 2],
            "Cash Runway (Mos)": [18, 6],
            "Net Cash Backing (%)": [24.5, 5.0],
            "Mining Lifecycle": ["Junior Explorer", "Producer"],
            "Commodity": ["Gold", "Copper"],
            "Dilution Risk": ["Moderate (12–36 mos)", "Low (> 36 mos)"],
            "Market Cap": ["2.50T", "45.6M"],
            "Valuation": ["Fair", "Cheap"],
        }
    )

    cfg = get_column_config(df)

    # Float columns -> %.2f
    assert cfg["Price"]["type_config"]["format"] == "%.2f"
    assert cfg["52W High (%)"]["type_config"]["format"] == "%.2f"
    assert cfg["Custom Float"]["type_config"]["format"] == "%.2f"

    # Target upside -> %.0f%% (full percentage without separator)
    assert cfg["Target Upside (%)"]["type_config"]["format"] == "%.0f%%"

    # Integer columns -> %.0f
    assert cfg["Buy Score"]["type_config"]["format"] == "%.0f"
    assert cfg["Custom Int"]["type_config"]["format"] == "%.0f"

    # Snowflake progress column
    assert cfg["Snowflake Score"]["type_config"]["type"] == "progress"
    assert cfg["Snowflake Score"]["type_config"]["max_value"] == 30

    # Mining & Cash Runway column configurations
    assert cfg["Cash Runway (Mos)"]["type_config"]["format"] == "%.0f mos"
    assert cfg["Net Cash Backing (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["Mining Lifecycle"]["type_config"]["type"] == "text"
    assert cfg["Commodity"]["type_config"]["type"] == "text"
    assert cfg["Dilution Risk"]["type_config"]["type"] == "text"

    # Non-numeric columns should not have number config
    assert "Company" not in cfg
    assert "Market Cap" not in cfg
    assert "Valuation" not in cfg


def test_style_dataframe_formatting():
    df = pd.DataFrame(
        {
            "Company": ["Apple", "Microsoft"],
            "Price": [1.2, 123.4567],
            "Target Upside (%)": [15.6, -3.2],
            "Valuation": ["Fair", "Cheap"],
            "Buy Score": [85, pd.NA],
        }
    )

    styler = style_dataframe(df)
    styler._compute()

    # Verify formatted values in styler display functions
    # Row 0: Apple, Price 1.20, Target Upside 16%
    assert styler._display_funcs[(0, 0)](df.iloc[0, 0]) == "Apple"
    assert styler._display_funcs[(0, 1)](df.iloc[0, 1]) == "1.20"
    assert styler._display_funcs[(0, 2)](df.iloc[0, 2]) == "16%"

    # Row 1: Microsoft, Price 123.46, Target Upside -3%, missing Buy Score '-'
    assert styler._display_funcs[(1, 0)](df.iloc[1, 0]) == "Microsoft"
    assert styler._display_funcs[(1, 1)](df.iloc[1, 1]) == "123.46"
    assert styler._display_funcs[(1, 2)](df.iloc[1, 2]) == "-3%"
    assert styler._display_funcs[(1, 4)](df.iloc[1, 4]) == "-"


def test_known_float_columns_all_configured():
    df = pd.DataFrame({col: [1.2, None] for col in KNOWN_FLOAT_COLUMNS})
    cfg = get_column_config(df)
    for col in KNOWN_FLOAT_COLUMNS:
        assert col in cfg
        assert cfg[col]["type_config"]["format"] == "%.2f"


def test_build_snowflake_radar():
    # Empty or invalid dictionary returns None
    assert build_snowflake_radar({}) is None
    assert build_snowflake_radar(None) is None

    # Valid dictionary returns Plotly figure
    sf = {"Value": 4, "Future": 5, "Past": 3, "Health": 6, "Dividend": 2, "Total": 20}
    fig = build_snowflake_radar(sf, "TestCo")
    assert fig is not None
    assert len(fig.data) == 1
    # Check 6 points (5 categories closed with 1st point)
    assert len(fig.data[0].r) == 6
    assert fig.data[0].r[0] == 4
    assert fig.data[0].r[-1] == 4


def test_get_column_config_mining_and_metal_columns():
    df = pd.DataFrame(
        {
            "EV/EBITDA": [6.5, 10.2],
            "FCF Yield (%)": [7.2, -1.5],
            "P/FCF": [13.8, None],
            "Metal Beta (90d)": [1.45, 0.85],
            "Metal Corr (90d)": [0.78, 0.62],
            "vs Metal 3M (%)": [-8.4, 6.2],
            "Metal Benchmark": ["GC=F", "SI=F"],
            "Metal Divergence": ["Lagging Metal (Setup)", "Leading Metal"],
            "Share Dilution 1Y (%)": [1.5, 28.0],
            "Insider Held (%)": [12.4, 3.1],
            "Insider Net Shares (6M)": [50000, -10000],
            "Burn Trend": ["Improving", "Accelerating Burn"],
            "Insider Signal": ["Strong Buying", "Net Selling"],
        }
    )
    cfg = get_column_config(df)
    assert cfg["EV/EBITDA"]["type_config"]["format"] == "%.2f"
    assert cfg["Metal Beta (90d)"]["type_config"]["format"] == "%.2f"
    assert cfg["FCF Yield (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["vs Metal 3M (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["Share Dilution 1Y (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["Insider Held (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["Insider Net Shares (6M)"]["type_config"]["format"] == "%.0f"
    assert cfg["Metal Benchmark"]["type_config"]["type"] == "text"
    assert cfg["Metal Divergence"]["type_config"]["type"] == "text"
    assert cfg["Burn Trend"]["type_config"]["type"] == "text"
    assert cfg["Insider Signal"]["type_config"]["type"] == "text"


def test_build_metal_comparison_chart(monkeypatch):
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    stock_df = pd.DataFrame({"Close": [10.0 + i * 0.5 for i in range(10)]}, index=dates)
    metal_df = pd.DataFrame({"Close": [2500.0 + i * 10 for i in range(10)]}, index=dates)

    def _fake_hist(sym, period="1y"):
        return metal_df if sym == "GC=F" else stock_df

    monkeypatch.setattr("streamlit_app.get_price_history_cached", _fake_hist)
    fig = build_metal_comparison_chart("WPM", "Wheaton Precious Metals", "GC=F", "1y")
    assert fig is not None
    assert len(fig.data) == 3
    assert fig.data[0].name == "WPM"
    assert fig.data[1].name == "GC=F"
    assert fig.data[2].name == "Relative Strength"


def test_streamlit_app_renders_macro_pulse_and_analysis(monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    import streamlit_app

    fake_macro = {
        "benchmarks": [],
        "by_symbol": {
            "GC=F": {
                "symbol": "GC=F",
                "name": "Gold",
                "status": "OK",
                "price": 2650.0,
                "price_eur": 2438.0,
                "chg_1m_pct": 4.2,
                "trend": "BULLISH",
                "sparkline": [2550.0, 2600.0, 2650.0],
            },
            "SI=F": {
                "symbol": "SI=F",
                "name": "Silver",
                "status": "OK",
                "price": 31.0,
                "price_eur": 28.52,
                "chg_1m_pct": 2.5,
                "trend": "BULLISH",
                "sparkline": [30.0, 30.5, 31.0],
            },
            "PL=F": {
                "symbol": "PL=F",
                "name": "Platinum",
                "status": "OK",
                "price": 980.0,
                "price_eur": 901.6,
                "chg_1m_pct": 1.0,
                "trend": "NEUTRAL",
                "sparkline": [970.0, 975.0, 980.0],
            },
            "GDX": {
                "symbol": "GDX",
                "name": "Gold Miners (GDX)",
                "status": "OK",
                "price": 39.5,
                "chg_1m_pct": -1.2,
                "trend": "HOLD",
                "sparkline": [40.5, 40.0, 39.5],
            },
            "GDXJ": {
                "symbol": "GDXJ",
                "name": "Junior Gold Miners (GDXJ)",
                "status": "OK",
                "price": 46.0,
                "chg_1m_pct": -2.0,
                "trend": "HOLD",
                "sparkline": [47.0, 46.5, 46.0],
            },
            "SIL": {
                "symbol": "SIL",
                "name": "Silver Miners (SIL)",
                "status": "OK",
                "price": 34.0,
                "chg_1m_pct": -3.1,
                "trend": "HOLD",
                "sparkline": [35.0, 34.5, 34.0],
            },
            "HG=F": {
                "symbol": "HG=F",
                "name": "Copper",
                "status": "OK",
                "price": 4.25,
                "chg_1m_pct": 1.8,
                "trend": "BULLISH",
                "sparkline": [4.15, 4.2, 4.25],
            },
            "DX-Y.NYB": {
                "symbol": "DX-Y.NYB",
                "name": "US Dollar Index (DXY)",
                "status": "OK",
                "price": 103.5,
                "chg_1m_pct": -0.8,
                "trend": "BEARISH",
                "sparkline": [104.2, 103.8, 103.5],
            },
        },
        "ratios": {
            "gold_silver_ratio": 85.48,
            "gsr_signal": "Silver Cheap (>80)",
            "gdx_gold_1m_spread": -5.4,
            "sil_silver_1m_spread": -5.6,
            "gdxj_gdx_1m_spread": -0.8,
        },
        "signals": ["Gold/Silver Ratio at 85.5 (>80): Silver historically cheap vs. Gold"],
        "eur_rate": 0.92,
    }
    streamlit_app.get_precious_metals_macro_cached.clear()
    monkeypatch.setattr(
        "financial_analyzer.get_precious_metals_macro", lambda period="1y": fake_macro
    )

    app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
    at = AppTest.from_file(app_path, default_timeout=15)
    at.session_state["authenticated"] = True
    at.session_state["auth_user"] = "tester"
    at.run()
    assert not at.exception
    assert any("Gold / Silver ratio" in m.label for m in at.metric)
    assert any("Gold/Silver Ratio" in info.value for info in at.info)
    assert any("AI portfolio analyst" in sh.value for sh in at.subheader)


def test_opportunity_scatter_and_peer_comparison_charts(monkeypatch):
    df = pd.DataFrame(
        [
            {
                "Company": "Wheaton",
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Commodity": "Gold",
                "Buy Score": 82,
                "vs Metal 3M (%)": -6.5,
                "Dilution Risk": "Low (Cash Flow +)",
                "Insider Signal": "Net Buying",
            },
            {
                "Company": "AbraSilver",
                "Yahoo Symbol": "ABRA.V",
                "Mining Lifecycle": "Developer",
                "Commodity": "Silver",
                "Buy Score": 74,
                "vs Metal 3M (%)": -9.0,
                "Dilution Risk": "Low (> 36 mos)",
                "Insider Signal": "Neutral",
            },
        ]
    )
    scatter = build_opportunity_scatter(df)
    assert scatter is not None
    assert len(scatter.data) == 2

    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    h1 = pd.DataFrame({"Close": [10.0 + i for i in range(10)]}, index=dates)
    h2 = pd.DataFrame({"Close": [20.0 + i * 0.5 for i in range(10)]}, index=dates)
    h3 = pd.DataFrame({"Close": [2500.0 + i * 5 for i in range(10)]}, index=dates)
    hist_map = {"WPM": h1, "RGLD": h2, "GC=F": h3}
    monkeypatch.setattr(
        "streamlit_app.get_price_history_cached", lambda sym, period="1y": hist_map[sym]
    )
    peer_fig = build_peer_comparison_chart(["WPM", "RGLD"], period="1y", benchmark_symbol="GC=F")
    assert peer_fig is not None
    assert len(peer_fig.data) == 3

    cfg_df = pd.DataFrame(
        {
            "ATR (%)": [4.2],
            "vs SMA50 (%)": [-2.5],
            "vs SMA200 (%)": [8.1],
            "Δ Score": [6],
            "Δ Price (%)": [4.2],
            "Δ RSI": [2.1],
            "Jurisdiction Tier": ["Tier 1 (Low Risk)"],
            "Jurisdiction": ["Canada"],
            "Score Change": ["Up +6"],
            "Primary Symbol": ["RGLD"],
        }
    )
    cfg = get_column_config(cfg_df)
    assert cfg["ATR (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["vs SMA50 (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["vs SMA200 (%)"]["type_config"]["format"] == "%.1f%%"
    assert cfg["Δ Score"]["type_config"]["format"] == "%+.0f"
    assert cfg["Δ Price (%)"]["type_config"]["format"] == "%+.1f%%"
    assert cfg["Jurisdiction Tier"]["type_config"]["type"] == "text"
    assert cfg["Score Change"]["type_config"]["type"] == "text"

    corr_df = pd.DataFrame([[1.0, 0.85], [0.85, 1.0]], index=["WPM", "GC=F"], columns=["WPM", "GC=F"])
    corr_fig = build_correlation_heatmap(corr_df)
    assert corr_fig is not None
    assert len(corr_fig.data) == 1

    bt_cfg = get_column_config(pd.DataFrame({"Buy Target": [50.0], "In Buy Zone": ["BUY ZONE"], "Notes": ["Add on dip"]}))
    assert bt_cfg["Buy Target"]["type_config"]["format"] == "%.2f"
    assert bt_cfg["In Buy Zone"]["type_config"]["type"] == "text"
    assert bt_cfg["Notes"]["type_config"]["type"] == "text"


def test_build_lassonde_curve_2_chart():
    from financial_analyzer import annotate_lassonde_curve_2

    df = pd.DataFrame(
        [
            {
                "Company": "Wheaton Precious",
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Buy Score": 78,
                "vs Metal 3M (%)": 4.0,
                "Dilution Risk": "Low (Cash Flow +)",
                "Cash Runway (Mos)": pd.NA,
            },
            {
                "Company": "Junior Dev Corp",
                "Yahoo Symbol": "DEV.V",
                "Mining Lifecycle": "Developer",
                "Buy Score": 54,
                "vs Metal 3M (%)": -15.0,
                "Dilution Risk": "High (< 12 mos)",
                "vs SMA200 (%)": -20.0,
                "Cash Runway (Mos)": 8.0,
            },
        ]
    )
    annotated = annotate_lassonde_curve_2(df, regime="Bull Market")
    fig = build_lassonde_curve_2_chart(annotated, active_mode="Bull Market", show_comparison=True)
    assert fig is not None
    # Active curve + 3 trajectories + 4 reference traces + 2 plotted stock stage traces
    assert len(fig.data) >= 8
    cfg = get_column_config(annotated)
    assert cfg["Lassonde 2.0 Stage"]["type_config"]["type"] == "text"
    assert cfg["Lassonde Trajectory"]["type_config"]["type"] == "text"
    assert cfg["Lassonde Action"]["type_config"]["type"] == "text"

    conv_df = pd.DataFrame(
        {
            "Conviction": ["SCREAMING BUY", "High Conviction"],
            "Conviction Score": [98, 72],
            "Core Criteria Hit": ["4/4", "3/4"],
            "Conviction Reasons": ["Score 82 · Top Opportunity", "Score 76"],
        }
    )
    conv_cfg = get_column_config(conv_df)
    assert conv_cfg["Conviction"]["type_config"]["type"] == "text"
    assert conv_cfg["Core Criteria Hit"]["type_config"]["type"] == "text"
    assert conv_cfg["Conviction Reasons"]["type_config"]["type"] == "text"
    styler = style_dataframe(conv_df)
    styler._compute()
    assert styler._display_funcs[(0, 0)](conv_df.iloc[0, 0]) == "SCREAMING BUY"
