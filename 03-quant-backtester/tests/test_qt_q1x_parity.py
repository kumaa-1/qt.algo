"""Tier-2 cross-engine parity tests: Python QT-Q1X vs StrategyTune IC Markets S&P 500 (2023).

Cloud strategy registration:
- Name: `QT-Q1X Strategy` (shortName: `QT-Q1X`)
- script_id: `j570j8lb6vgxvxn7lv8cosvw`
- version: `1` (`valid: true`, `historyBars: 1200`)
- Verification run: `e06d1077-7c11-4cd6-8ce7-cb9a9bf2e3b8` (`recordId: ij1ff1use71qrz9mu5uy05io`)
- Instrument: `S&P 500` (`icmarkets`, M15 real ticks, `2023-01-01..2023-12-30`, `$100,000 USD`)
"""

import json
from pathlib import Path
import re

import pandas as pd
import pytest

from quant_lab.config import QtQ1xConfig, cost_config_for_symbol
from quant_lab.engine.macro_calendar import (
    CPI_DATES,
    FOMC_DATES,
    NFP_DATES,
    count_news_window_violations,
)
from quant_lab.engine.sessions import (
    US_EARLY_CLOSE_DATES,
    civil_from_days,
    get_us_eastern_offset,
    qt_day_date_str,
)
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.strategies.qt_q1x import run_qt_q1x_backtest

_PKG_ROOT = Path(__file__).resolve().parents[1]
_PROJECTS_ROOT = _PKG_ROOT.parent
_STRAT_DIR = _PROJECTS_ROOT / "02-strategytune-algo" / "strategies" / "qt_q1x_strategy"
_INDEX_TS = _STRAT_DIR / "index.ts"
_METADATA_JSON = _STRAT_DIR / "metadata.json"
_ST_2023_PATH = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "st_v2_q1x_2023_sp500_icmarkets_trades.json"
)
_PARQUET_SP500_15M = _PKG_ROOT / "data" / "processed" / "bars_15m_sp500.parquet"
_END_IS_EXCL_MS = int(pd.Timestamp("2024-01-01", tz="UTC").timestamp() * 1000)


def _ny_clock(ts_ms: int) -> tuple[int, str, int, int]:
    """Return (qt_day_id, ny_date, ny_min_of_day, sec_in_min) via canonical sessions.py clock."""
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec = ts_sec + offset * 3600
    y, m, d = civil_from_days(ny_sec // 86400)
    sec_in_day = ny_sec % 86400
    qt_day_id = (ny_sec + 21600) // 86400
    return qt_day_id, f"{y:04d}-{m:02d}-{d:02d}", sec_in_day // 60, sec_in_day % 60


def test_qt_q1x_strategytune_metadata_and_calendars_match_python() -> None:
    meta = json.loads(_METADATA_JSON.read_text(encoding="utf-8"))
    assert meta["name"] == "QT-Q1X Strategy"
    assert meta["shortName"] == "QT-Q1X"
    assert meta["historyBars"] == 1200
    assert meta["strategy"] == {}

    inputs = meta["inputs"]
    expected_defaults = {
        "boxBars": 2,
        "minBoxAtr": 0.06,
        "maxBoxAtr": 0.35,
        "tdoFilter": "with_tdo",
        "slAnchor": "box_opposite",
        "slBufferAtr": 0.005,
        "minSlAtr": 0.03,
        "maxSlAtr": 0.30,
        "exitMode": "rr_2_0",
        "managementMode": "set_and_forget",
        "baseRiskPct": 0.50,
        "maxTradesPerDay": 1,
        "entryEndMinNy": 720,
        "eodFlatMinNy": 945,
        "earlyCloseEod": True,
        "macroBlackoutMode": "window_flat",
        "dailyLossBreakerPct": 3.0,
    }
    for key, val in expected_defaults.items():
        assert key in inputs, f"Missing input: {key}"
        assert inputs[key]["default"] == val, f"{key}: {inputs[key]['default']} != {val}"

    ts_src = _INDEX_TS.read_text(encoding="utf-8")
    for const_name, expected_dates in (
        ("US_EARLY_CLOSE_DATES", US_EARLY_CLOSE_DATES),
        ("CPI_DATES", CPI_DATES),
        ("NFP_DATES", NFP_DATES),
        ("FOMC_DATES", FOMC_DATES),
    ):
        match = re.search(rf"const {const_name} = new Set<string>\(\[(.*?)\]\);", ts_src, re.S)
        assert match is not None, f"Missing calendar set {const_name} in index.ts"
        actual_dates = set(re.findall(r'"(\d{4}-\d{2}-\d{2})"', match.group(1)))
        assert actual_dates == expected_dates, f"{const_name} drifted from Python calendar"


def test_qt_q1x_tier2_live_feed_parity_2023_sp500_icmarkets() -> None:
    if not _PARQUET_SP500_15M.exists():
        pytest.skip(f"Market parquet not staged: {_PARQUET_SP500_15M}")

    raw_payload = json.loads(_ST_2023_PATH.read_text(encoding="utf-8"))
    assert raw_payload["currency"] == "USD"
    assert raw_payload["dataProvider"] == "icmarkets"
    assert raw_payload["ticker"] == "S&P 500"
    assert raw_payload["hasMore"] is False

    # Validate raw CFD lot sizing and linear USD PnL formula (pointValue = 1.0, qtyStep = 0.1)
    for row in raw_payload["trades"]:
        assert row["status"] == "Closed"
        qty = float(row["quantity"])
        assert qty >= 0.1
        assert abs(round(qty * 10) - qty * 10) < 1e-6
        sign = 1.0 if row["side"] == "Long" else -1.0
        expected_pnl = (float(row["closePrice"]) - float(row["openPrice"])) * qty * sign
        assert float(row["pnl"]) == pytest.approx(expected_pnl, abs=1e-6)

    bars = pd.read_parquet(_PARQUET_SP500_15M)
    bars_is = bars.loc[bars["ts_ms"] < _END_IS_EXCL_MS].reset_index(drop=True)
    cfg = QtQ1xConfig(tdo_filter="with_tdo", base_risk_pct=0.50)
    py_res = run_qt_q1x_backtest(bars_is, cfg, cost_config_for_symbol("SP500"))
    py_2023 = [
        t for t in py_res.trades if "2023-01-01" <= qt_day_date_str(t.qt_day_id) <= "2023-12-30"
    ]
    st_2023 = import_strategytune_trades(_ST_2023_PATH, starting_balance=100_000.0)

    assert len(py_2023) > 0
    assert len(st_2023) > 0

    count_diff_pct = abs(len(py_2023) - len(st_2023)) / float(len(py_2023))
    assert count_diff_pct <= 0.10, (
        f"Trade count diff {count_diff_pct * 100:.2f}% > 10% "
        f"(py={len(py_2023)}, st={len(st_2023)})"
    )

    # Greedy closest-timestamp 1-to-1 match within 15 min (1 M15 bar) with identical side
    candidates: list[tuple[int, int, int]] = []
    for py_idx, pt in enumerate(py_2023):
        for st_idx, st in enumerate(st_2023):
            if pt.side != st.side:
                continue
            diff_ms = abs(int(pt.entry_ts_ms) - int(st.entry_ts_ms))
            if diff_ms <= 900_000:
                candidates.append((diff_ms, py_idx, st_idx))
    candidates.sort()

    matched_py: set[int] = set()
    matched_st: set[int] = set()
    matched_pairs: list[tuple[int, int, int]] = []
    for diff_ms, py_idx, st_idx in candidates:
        if py_idx in matched_py or st_idx in matched_st:
            continue
        matched_py.add(py_idx)
        matched_st.add(st_idx)
        matched_pairs.append((py_idx, st_idx, diff_ms))

    py_match_rate = len(matched_pairs) / float(len(py_2023))
    st_match_rate = len(matched_pairs) / float(len(st_2023))
    assert py_match_rate >= 0.85, f"PY entry match rate {py_match_rate * 100:.2f}% < 85%"
    assert st_match_rate >= 0.85, f"ST entry match rate {st_match_rate * 100:.2f}% < 85%"

    max_sl_diff = max(abs(py_2023[p].sl_price - st_2023[s].sl_price) for p, s, _ in matched_pairs)
    assert max_sl_diff <= 0.1, f"Matched SL divergence {max_sl_diff:.4f} pts > 0.1"

    # News-safe invariant: 0 trades entering, exiting, or open within +-5 min of CPI/NFP/FOMC
    assert count_news_window_violations(st_2023, window_min=5) == []

    # Overnight / early-close invariant: 0 multi-day holds and 0 exits past 16:05 (13:05 early close)
    for trade in st_2023:
        entry_qt_day, _, _, _ = _ny_clock(trade.entry_ts_ms)
        exit_qt_day, exit_ny_date, exit_ny_min, exit_sec_in_min = _ny_clock(trade.exit_ts_ms)
        assert entry_qt_day == exit_qt_day, (
            f"Overnight hold detected on {trade.trade_id}: "
            f"entry_qt_day={entry_qt_day} != exit_qt_day={exit_qt_day}"
        )
        max_exit_min = 785 if exit_ny_date in US_EARLY_CLOSE_DATES else 965
        assert (
            exit_ny_min < max_exit_min
            or (exit_ny_min == max_exit_min and exit_sec_in_min == 0 and trade.exit_ts_ms % 1000 == 0)
        ), (
            f"Late exit detected on {trade.trade_id} ({exit_ny_date}): "
            f"{exit_ny_min // 60:02d}:{exit_ny_min % 60:02d}:{exit_sec_in_min:02d} NY"
        )
