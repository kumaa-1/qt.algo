"""Tests for Task 2: Local S&P 500 M15 data staging, OOS seal, and IC Markets parity."""

from pathlib import Path

import pandas as pd

from quant_lab.engine.data_loader import validate_bar_quality
from quant_lab.engine.sessions import date_to_utc_ms
from quant_lab.engine.strategytune_importer import load_chart_data_fixture

_PKG = Path(__file__).resolve().parents[1]
_SP500_PARQUET = _PKG / "data" / "processed" / "bars_15m_sp500.parquet"
_SP500_FIXTURE = (
    _PKG.parent / "02-strategytune-algo" / "runs" / "icmarkets_sp500_m15_parity_fixture.json"
)


def test_sp500_parquet_schema_oos_seal_and_icmarkets_bar_parity() -> None:
    assert _SP500_PARQUET.exists(), f"Missing staged SP500 parquet: {_SP500_PARQUET}"
    df = pd.read_parquet(_SP500_PARQUET)
    assert len(df) >= 100_000
    assert int(df["ts_ms"].max()) < date_to_utc_ms("2025-01-01")  # Hard OOS seal!
    assert int(df["ts_ms"].min()) <= date_to_utc_ms("2020-01-02")
    q = validate_bar_quality(df)
    assert q["monotonic"] is True and q["duplicate_ts"] == 0 and q["invalid_ohlc"] == 0

    # Cross-check price scale & UTC alignment against IC Markets fixture (2023-06-01..15)
    fix = load_chart_data_fixture(_SP500_FIXTURE)
    merged = pd.merge(df, fix, on="ts_ms", suffixes=("_local", "_ic"))
    assert len(merged) >= 0.85 * len(fix)
    median_abs_diff = float((merged["close_local"] - merged["close_ic"]).abs().median())
    assert median_abs_diff <= 2.5  # Same index scale (~4300) and UTC bar alignment
