"""Unit tests for snapshot_manager module."""

import pandas as pd

import snapshot_manager as sm


def test_save_load_and_prune_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(sm, "SNAPSHOTS_DIR", tmp_path / ".snapshots")

    df1 = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "WPM",
                "Company": "Wheaton Precious Metals",
                "Price": 50.0,
                "Buy Score": 68,
                "RSI": 48.0,
                "Dilution Risk": "Low (Cash Flow +)",
                "Status": "OK",
            }
        ]
    )
    df2 = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "WPM",
                "Company": "Wheaton Precious Metals",
                "Price": 55.0,
                "Buy Score": 78,
                "RSI": 54.0,
                "Dilution Risk": "Low (Cash Flow +)",
                "Status": "OK",
            }
        ]
    )

    s1 = sm.save_snapshot("Metals", df1, timestamp="2026-12-01T10:00:00+00:00", max_keep=2)
    s2 = sm.save_snapshot("Metals", df2, timestamp="2026-12-02T10:00:00+00:00", max_keep=2)
    assert s1 is not None and s2 is not None

    loaded = sm.load_snapshots("Metals")
    assert len(loaded) == 2

    # Pruning keeps most recent max_keep snapshots
    sm.save_snapshot("Metals", df2, timestamp="2026-12-03T10:00:00+00:00", max_keep=2)
    loaded_pruned = sm.load_snapshots("Metals")
    assert len(loaded_pruned) == 2
    assert loaded_pruned[0]["timestamp"] == "2026-12-02T10:00:00+00:00"

    hist = sm.get_symbol_score_history("Metals", "WPM")
    assert len(hist) == 2
    assert list(hist["Buy Score"]) == [78, 78]


def test_compute_snapshot_deltas():
    prev = {
        "timestamp": "2026-12-01T10:00:00+00:00",
        "rows": [
            {
                "Yahoo Symbol": "WPM",
                "Company": "Wheaton",
                "Price": 50.0,
                "Buy Score": 68,
                "RSI": 45.0,
                "Dilution Risk": "Low (Cash Flow +)",
            },
            {
                "Yahoo Symbol": "JNR.V",
                "Company": "JuniorCo",
                "Price": 1.0,
                "Buy Score": 55,
                "RSI": 40.0,
                "Dilution Risk": "Moderate (12–36 mos)",
            },
        ],
    }
    curr_df = pd.DataFrame(
        [
            {
                "Yahoo Symbol": "WPM",
                "Company": "Wheaton",
                "Price": 55.0,
                "Buy Score": 78,
                "RSI": 52.0,
                "Dilution Risk": "Low (Cash Flow +)",
                "Status": "OK",
            },
            {
                "Yahoo Symbol": "JNR.V",
                "Company": "JuniorCo",
                "Price": 0.85,
                "Buy Score": 38,
                "RSI": 29.0,
                "Dilution Risk": "High (< 12 mos)",
                "Status": "OK",
            },
            {
                "Yahoo Symbol": "NEW.TO",
                "Company": "NewMiner",
                "Price": 4.0,
                "Buy Score": 70,
                "RSI": 50.0,
                "Dilution Risk": "Low (> 36 mos)",
                "Status": "OK",
            },
        ]
    )

    out, summary = sm.compute_snapshot_deltas(curr_df, prev)
    assert summary["has_previous"] is True
    assert "Wheaton (WPM)" in summary["new_top_opportunities"]
    assert "JuniorCo (JNR.V)" in summary["new_high_dilution"]

    wpm = out[out["Yahoo Symbol"] == "WPM"].iloc[0]
    assert wpm["Δ Score"] == 10
    assert wpm["Δ Price (%)"] == 10.0
    assert wpm["Score Change"] == "New Top Opp"

    jnr = out[out["Yahoo Symbol"] == "JNR.V"].iloc[0]
    assert jnr["Δ Score"] == -17
    assert jnr["Score Change"] == "New Dilution Risk"

    new_row = out[out["Yahoo Symbol"] == "NEW.TO"].iloc[0]
    assert new_row["Score Change"] == "New"

    loaded_df = sm.snapshot_to_dataframe(prev)
    assert len(loaded_df) == 2
    assert (loaded_df["Status"] == "OK").all()
