from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
import json
import lzma
from pathlib import Path
import struct

import numpy as np
import pandas as pd
import pytest

from quant_lab.engine import data_loader
from quant_lab.engine.data_loader import (
    decode_dukascopy_bi5_ticks,
    download_dukascopy_bars,
    load_csv_bars,
    load_or_build_parquet,
    resample_bars,
    validate_bar_quality,
)
from quant_lab.engine.strategytune_importer import (
    import_strategytune_trades,
    load_chart_data_fixture,
)
from quant_lab.strategies.base import (
    Bar,
    SignalEvent,
    SkippedEvent,
    StrategyProtocol,
    TradeRecord,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARKS_DIR = REPO_ROOT / "01-ny-amdx-strategy-spec" / "benchmarks"


def _utc_ms(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp() * 1000)


def test_strategy_base_dataclasses_and_protocol() -> None:
    bar = Bar(ts_ms=1_700_000_000_000, open=100.0, high=105.0, low=99.0, close=104.0)
    assert bar.volume == 0.0
    with pytest.raises(FrozenInstanceError):
        bar.close = 101.0  # type: ignore[misc]

    sig = SignalEvent(
        ts_ms=bar.ts_ms,
        qt_day_id=19675,
        side="Long",
        grade="A+",
        risk_mult=1.0,
        session_block="NY_AM",
        quarter_90m=2,
        expected_entry_price=104.0,
        sl_price=94.0,
        tp_price=134.0,
        sl_points=10.0,
        target_rr=3.0,
        htf_reaction_kind="H1_FVG_BULL",
        target_kind="PDH",
        trade_num_in_day=1,
    )
    with pytest.raises(FrozenInstanceError):
        sig.grade = "B"  # type: ignore[misc]

    skip = SkippedEvent(
        ts_ms=bar.ts_ms,
        qt_day_id=19675,
        side="Short",
        session_block="NY_PM",
        reason="SL_TOO_WIDE",
        sl_points=62.5,
    )
    assert skip.best_rr is None
    with pytest.raises(FrozenInstanceError):
        skip.reason = "DAILY_CAP"  # type: ignore[misc]

    tr = TradeRecord(
        trade_id="T1",
        side="Long",
        grade="MANUAL",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=bar.ts_ms,
        exit_ts_ms=bar.ts_ms + 60_000,
        qt_day_id=19675,
        entry_price=100.0,
        exit_price=130.0,
        sl_price=90.0,
        tp_price=130.0,
        sl_points=10.0,
        target_rr=3.0,
        risk_usd=500.0,
        pnl_usd=1500.0,
        realized_r=3.0,
        exit_reason="TP",
    )
    tr.mae_pts = 2.5
    assert tr.mae_pts == 2.5
    assert tr.htf_reaction_kind == ""
    assert tr.target_kind == ""
    assert tr.mfe_pts == 0.0
    assert tr.costs_pts == 0.0
    assert hasattr(StrategyProtocol, "on_bar")


def test_strategytune_importer_groups_partial_lots_by_opening_fill_id(tmp_path: Path) -> None:
    # 2024-07-08 is EDT (UTC-4):
    #   09:30 NY = 13:30 UTC (NY_AM)
    #   14:00 NY = 18:00 UTC (NY_PM)
    #   15:59 NY = 19:59 UTC (EOD_FLAT threshold)
    #   16:30 NY = 20:30 UTC (OTHER)
    #   18:00 NY = 22:00 UTC (rolls to next qt_day_id)
    payload = {
        "name": "SyntheticPartialTest",
        "trades": [
            # Multi-lot partial closes sharing openingFillId=101 (NY_AM)
            {
                "status": "Closed",
                "side": "Long",
                "quantity": 2.0,
                "openingFillId": 101,
                "closingFillId": 102,
                "openTimestamp": _utc_ms(2024, 7, 8, 13, 30),
                "closeTimestamp": _utc_ms(2024, 7, 8, 14, 0),
                "openPrice": 20000.0,
                "closePrice": 20100.0,
                "pnl": 200.0,
                "stopLossAtEntry": 19950.0,
                "takeProfitAtEntry": 20150.0,
                "exitReason": "market",
            },
            {
                "status": "Closed",
                "side": "Long",
                "quantity": 3.0,
                "openingFillId": 101,
                "closingFillId": 103,
                "openTimestamp": _utc_ms(2024, 7, 8, 13, 30),
                "closeTimestamp": _utc_ms(2024, 7, 8, 14, 45),
                "openPrice": 20000.0,
                "closePrice": 20150.0,
                "pnl": 450.0,
                "stopLossAtEntry": 19950.0,
                "takeProfitAtEntry": 20150.0,
                "exitReason": "stop-loss/take-profit",
            },
            # Open row — must be skipped cleanly
            {
                "status": "Open",
                "side": "Long",
                "quantity": 1.0,
                "openingFillId": 999,
                "closingFillId": None,
                "openTimestamp": _utc_ms(2024, 7, 8, 15, 0),
                "closeTimestamp": None,
                "openPrice": 20200.0,
                "closePrice": None,
                "pnl": 0.0,
                "stopLossAtEntry": 20150.0,
                "takeProfitAtEntry": 20350.0,
                "exitReason": None,
            },
            # Losing SL trade same qt_day_id in NY_PM
            {
                "status": "Closed",
                "side": "Short",
                "quantity": 4.0,
                "openingFillId": 201,
                "closingFillId": 202,
                "openTimestamp": _utc_ms(2024, 7, 8, 18, 0),  # 14:00 NY
                "closeTimestamp": _utc_ms(2024, 7, 8, 18, 30),  # 14:30 NY
                "openPrice": 20100.0,
                "closePrice": 20140.0,
                "pnl": -160.0,
                "stopLossAtEntry": 20140.0,
                "takeProfitAtEntry": 19980.0,
                "exitReason": "stop-loss/take-profit",
            },
            # Market exit before 15:59 NY -> MANUAL (same qt_day_id)
            {
                "status": "Closed",
                "side": "Long",
                "quantity": 1.0,
                "openingFillId": 301,
                "closingFillId": 302,
                "openTimestamp": _utc_ms(2024, 7, 8, 19, 0),  # 15:00 NY
                "closeTimestamp": _utc_ms(2024, 7, 8, 19, 58),  # 15:58 NY
                "openPrice": 20120.0,
                "closePrice": 20130.0,
                "pnl": 10.0,
                "stopLossAtEntry": 20100.0,
                "takeProfitAtEntry": 20180.0,
                "exitReason": "market",
            },
            # Market exit at 15:59 NY -> EOD_FLAT (same qt_day_id)
            {
                "status": "Closed",
                "side": "Long",
                "quantity": 2.0,
                "openingFillId": 401,
                "closingFillId": 402,
                "openTimestamp": _utc_ms(2024, 7, 8, 19, 10),  # 15:10 NY
                "closeTimestamp": _utc_ms(2024, 7, 8, 19, 59),  # 15:59 NY
                "openPrice": 20125.0,
                "closePrice": 20135.0,
                "pnl": 20.0,
                "stopLossAtEntry": 20105.0,
                "takeProfitAtEntry": 20185.0,
                "exitReason": "market",
            },
            # Next qt_day_id (18:00 NY = 22:00 UTC) -> OTHER, trade_num_in_day resets to 1
            {
                "status": "Closed",
                "side": "Short",
                "quantity": 1.0,
                "openingFillId": 501,
                "closingFillId": 502,
                "openTimestamp": _utc_ms(2024, 7, 8, 22, 0),  # 18:00 NY
                "closeTimestamp": _utc_ms(2024, 7, 8, 23, 0),  # 19:00 NY
                "openPrice": 20200.0,
                "closePrice": 20150.0,
                "pnl": 50.0,
                "stopLossAtEntry": 20225.0,
                "takeProfitAtEntry": 20125.0,
                "exitReason": "stop-loss/take-profit",
            },
        ],
    }

    path = tmp_path / "synthetic_trades.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    trades = import_strategytune_trades(path, starting_balance=100_000.0)
    assert len(trades) == 5

    # Trade 0: grouped partial closes 101
    t0 = trades[0]
    assert t0.trade_id == "ST_101"
    assert t0.side == "Long"
    assert t0.grade == "MANUAL"
    assert t0.session_block == "NY_AM"
    assert t0.trade_num_in_day == 1
    assert t0.entry_ts_ms == _utc_ms(2024, 7, 8, 13, 30)
    assert t0.exit_ts_ms == _utc_ms(2024, 7, 8, 14, 45)
    assert t0.entry_price == pytest.approx(20000.0)
    assert t0.exit_price == pytest.approx((20100.0 * 2.0 + 20150.0 * 3.0) / 5.0)
    assert t0.sl_points == pytest.approx(50.0)
    assert t0.target_rr == pytest.approx(3.0)
    assert t0.risk_usd == pytest.approx(250.0)
    assert t0.pnl_usd == pytest.approx(650.0)
    assert t0.realized_r == pytest.approx(650.0 / 250.0)
    assert t0.exit_reason == "TP"

    # Trade 1: SL in NY_PM
    t1 = trades[1]
    assert t1.session_block == "NY_PM"
    assert t1.trade_num_in_day == 2
    assert t1.qt_day_id == t0.qt_day_id
    assert t1.exit_reason == "SL"
    assert t1.risk_usd == pytest.approx(160.0)
    assert t1.realized_r == pytest.approx(-1.0)

    # Trade 2: market exit at 15:58 NY -> MANUAL
    t2 = trades[2]
    assert t2.trade_num_in_day == 3
    assert t2.exit_reason == "MANUAL"

    # Trade 3: market exit at 15:59 NY -> EOD_FLAT
    t3 = trades[3]
    assert t3.trade_num_in_day == 4
    assert t3.exit_reason == "EOD_FLAT"

    # Trade 4: 18:00 NY rolls qt_day_id and resets trade_num_in_day to 1
    t4 = trades[4]
    assert t4.session_block == "OTHER"
    assert t4.qt_day_id == t0.qt_day_id + 1
    assert t4.trade_num_in_day == 1
    assert t4.exit_reason == "TP"

    # risk_pct_per_1r override (0.5% of 100k = $500)
    override_trades = import_strategytune_trades(
        path, starting_balance=100_000.0, risk_pct_per_1r=0.5
    )
    assert override_trades[0].risk_usd == pytest.approx(500.0)
    assert override_trades[0].realized_r == pytest.approx(650.0 / 500.0)


def test_imports_real_leonqt22_benchmark() -> None:
    trades_22 = import_strategytune_trades(
        BENCHMARKS_DIR / "leonqt22_trades.json", starting_balance=100_000.0
    )
    assert len(trades_22) == 36
    assert sum(t.pnl_usd for t in trades_22) == pytest.approx(4151.65, abs=0.01)
    assert all(isinstance(t, TradeRecord) for t in trades_22)
    assert [t.entry_ts_ms for t in trades_22] == sorted(t.entry_ts_ms for t in trades_22)
    assert all(t.side in ("Long", "Short") for t in trades_22)
    assert all(t.grade == "MANUAL" for t in trades_22)
    assert all(t.session_block in ("NY_AM", "NY_PM", "OTHER") for t in trades_22)
    assert all(t.sl_points > 0 and t.risk_usd > 0 for t in trades_22)
    assert all(t.exit_reason in ("TP", "SL", "EOD_FLAT", "MANUAL", "OTHER") for t in trades_22)

    trades_qt = import_strategytune_trades(
        BENCHMARKS_DIR / "leonqt_trades.json", starting_balance=100_000.0
    )
    assert len(trades_qt) == 28


def test_csv_load_resample_and_quality(tmp_path: Path) -> None:
    expected_cols = ["ts_ms", "open", "high", "low", "close", "volume"]

    # 1. ISO UTC CSV with duplicate & unsorted rows
    iso_csv = tmp_path / "iso.csv"
    iso_csv.write_text(
        "\n".join(
            [
                "timestamp,open,high,low,close,volume",
                "2024-01-02T14:31:00Z,101,106,100,105,20",
                "2024-01-02T14:30:00Z,100,102,99,101,10",
                "2024-01-02T14:30:00Z,100,103,99,102,15",  # duplicate ts
                "2024-01-02T14:35:00Z,105,110,104,108,30",
                "2024-01-02T14:46:00Z,108,112,107,111,40",
            ]
        ),
        encoding="utf-8",
    )
    df_iso = load_csv_bars(iso_csv)
    assert list(df_iso.columns) == expected_cols
    assert df_iso["ts_ms"].dtype == np.int64
    for col in ["open", "high", "low", "close", "volume"]:
        assert df_iso[col].dtype == np.float64
    assert len(df_iso) == 4
    assert df_iso["ts_ms"].is_monotonic_increasing
    assert df_iso.iloc[0]["close"] == pytest.approx(102.0)

    # 2. Unix seconds and Unix milliseconds `time` column
    t0_ms = _utc_ms(2024, 1, 2, 14, 30)
    sec_csv = tmp_path / "unix_sec.csv"
    sec_csv.write_text(
        f"time,open,high,low,close,volume\n{t0_ms // 1000},10,12,9,11,5\n",
        encoding="utf-8",
    )
    df_sec = load_csv_bars(sec_csv)
    assert df_sec.iloc[0]["ts_ms"] == t0_ms

    ms_csv = tmp_path / "unix_ms.csv"
    ms_csv.write_text(
        f"time,open,high,low,close,volume\n{t0_ms},10,12,9,11,5\n",
        encoding="utf-8",
    )
    df_ms = load_csv_bars(ms_csv)
    assert df_ms.iloc[0]["ts_ms"] == t0_ms

    # 3. MT5 DATE+TIME tab-delimited format with angle-bracket headers
    mt5_csv = tmp_path / "mt5.csv"
    mt5_csv.write_text(
        "\n".join(
            [
                "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>",
                "2024.01.02\t14:30:00\t100.0\t105.0\t98.0\t103.0\t42",
            ]
        ),
        encoding="utf-8",
    )
    df_mt5 = load_csv_bars(mt5_csv)
    assert df_mt5.iloc[0]["ts_ms"] == t0_ms
    assert df_mt5.iloc[0]["volume"] == pytest.approx(42.0)

    # 4. Resample to 15m (left-labeled UTC clock-aligned, drops empty bars)
    df_15m = resample_bars(df_iso, 15)
    assert list(df_15m.columns) == expected_cols
    assert len(df_15m) == 2
    assert df_15m.iloc[0]["ts_ms"] == _utc_ms(2024, 1, 2, 14, 30)
    assert df_15m.iloc[0]["open"] == pytest.approx(100.0)
    assert df_15m.iloc[0]["high"] == pytest.approx(110.0)
    assert df_15m.iloc[0]["low"] == pytest.approx(99.0)
    assert df_15m.iloc[0]["close"] == pytest.approx(108.0)
    assert df_15m.iloc[0]["volume"] == pytest.approx(65.0)
    assert df_15m.iloc[1]["ts_ms"] == _utc_ms(2024, 1, 2, 14, 45)
    assert df_15m.iloc[1]["open"] == pytest.approx(108.0)

    # 5. Quality checks on clean, dirty, and empty frames
    q_clean = validate_bar_quality(df_iso)
    assert set(q_clean.keys()) == {
        "rows",
        "monotonic",
        "duplicate_ts",
        "nan_rows",
        "invalid_ohlc",
        "max_gap_minutes",
        "start_utc",
        "end_utc",
    }
    assert q_clean["rows"] == 4
    assert q_clean["monotonic"] is True
    assert q_clean["duplicate_ts"] == 0
    assert q_clean["nan_rows"] == 0
    assert q_clean["invalid_ohlc"] == 0
    assert q_clean["max_gap_minutes"] == pytest.approx(11.0)
    assert q_clean["start_utc"].startswith("2024-01-02T14:30:00")
    assert q_clean["end_utc"].startswith("2024-01-02T14:46:00")

    dirty = pd.DataFrame(
        [
            {"ts_ms": t0_ms + 60_000, "open": 100.0, "high": 95.0, "low": 99.0, "close": 98.0, "volume": 1.0},
            {"ts_ms": t0_ms, "open": 100.0, "high": 101.0, "low": 99.0, "close": float("nan"), "volume": 1.0},
            {"ts_ms": t0_ms, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1.0},
        ]
    )
    q_dirty = validate_bar_quality(dirty)
    assert q_dirty["monotonic"] is False
    assert q_dirty["duplicate_ts"] == 1
    assert q_dirty["nan_rows"] == 1
    assert q_dirty["invalid_ohlc"] == 1

    q_empty = validate_bar_quality(df_iso.iloc[0:0])
    assert q_empty["rows"] == 0
    assert q_empty["monotonic"] is True
    assert q_empty["start_utc"] is None
    assert q_empty["end_utc"] is None

    # 6. load_or_build_parquet from 1m shards + date filter + missing dir error
    pq_dir = tmp_path / "pq"
    pq_dir.mkdir()
    df_iso.to_parquet(pq_dir / "USATECHIDXUSD_2024-01_1m.parquet", index=False)
    loaded = load_or_build_parquet(15, pq_dir, start="2024-01-02", end="2024-01-02")
    assert len(loaded) == 2
    assert loaded.iloc[0]["ts_ms"] == _utc_ms(2024, 1, 2, 14, 30)

    empty_dir = tmp_path / "empty_pq"
    empty_dir.mkdir()
    with pytest.raises(FileNotFoundError):
        load_or_build_parquet(15, empty_dir)

    # 7. StrategyTune chart data fixture loader
    fixture_path = tmp_path / "chart_fixture.json"
    fixture_path.write_text(
        json.dumps(
            {
                "bars": [
                    {"time": t0_ms, "open": 20000.0, "high": 20010.0, "low": 19995.0, "close": 20005.0, "volume": 12.0},
                    {"time": t0_ms + 60_000, "o": 20005.0, "h": 20020.0, "l": 20000.0, "c": 20015.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    df_fix = load_chart_data_fixture(fixture_path)
    assert list(df_fix.columns) == expected_cols
    assert len(df_fix) == 2
    assert df_fix.iloc[1]["close"] == pytest.approx(20015.0)
    assert df_fix.iloc[1]["volume"] == pytest.approx(0.0)


def test_decode_dukascopy_bi5_ticks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hour_start_ms = _utc_ms(2024, 3, 15, 14, 0)
    records = [
        (500, 18_123_450, 18_121_950, 1.5, 2.25),
        (12_345, 18_125_000, 18_123_000, 3.0, 4.0),
        (65_000, 18_120_500, 18_119_500, 0.5, 1.0),
    ]
    raw_uncompressed = b"".join(struct.pack(">3I2f", *rec) for rec in records)
    bi5_bytes = lzma.compress(raw_uncompressed, format=lzma.FORMAT_ALONE)

    ticks = decode_dukascopy_bi5_ticks(bi5_bytes, hour_start_ms, price_scale=1000.0)
    assert list(ticks.columns) == ["ts_ms", "ask", "bid", "ask_vol", "bid_vol"]
    assert ticks["ts_ms"].dtype == np.int64
    assert len(ticks) == 3

    assert ticks.iloc[0]["ts_ms"] == hour_start_ms + 500
    assert ticks.iloc[0]["ask"] == pytest.approx(18123.45)
    assert ticks.iloc[0]["bid"] == pytest.approx(18121.95)
    assert ticks.iloc[0]["ask_vol"] == pytest.approx(1.5)
    assert ticks.iloc[0]["bid_vol"] == pytest.approx(2.25)

    assert ticks.iloc[2]["ts_ms"] == hour_start_ms + 65_000
    assert ticks.iloc[2]["ask"] == pytest.approx(18120.5)
    assert ticks.iloc[2]["bid"] == pytest.approx(18119.5)

    # Empty bytes return empty typed DataFrame
    empty_ticks = decode_dukascopy_bi5_ticks(b"", hour_start_ms)
    assert len(empty_ticks) == 0
    assert list(empty_ticks.columns) == ["ts_ms", "ask", "bid", "ask_vol", "bid_vol"]

    # Truncated payload raises ValueError
    bad_bi5 = lzma.compress(b"\x00" * 19, format=lzma.FORMAT_ALONE)
    with pytest.raises(ValueError, match="multiple of 20"):
        decode_dukascopy_bi5_ticks(bad_bi5, hour_start_ms)

    # Verify download_dukascopy_bars uses 0-indexed month URL, skips 404/empty, caches per-day Parquet
    requested_urls: list[str] = []

    class FakeResponse:
        def __init__(self, status_code: int, content: bytes) -> None:
            self.status_code = status_code
            self.content = content

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, url: str, timeout: int = 20) -> FakeResponse:
            requested_urls.append(url)
            if url.endswith("/15/14h_ticks.bi5") or url.endswith("/16/10h_ticks.bi5"):
                return FakeResponse(200, bi5_bytes)
            if url.endswith("/15/15h_ticks.bi5"):
                return FakeResponse(200, b"")
            return FakeResponse(404, b"")

    monkeypatch.setattr(data_loader.requests, "Session", FakeSession)
    cache_dir = tmp_path / "duka_cache"
    bars = download_dukascopy_bars(
        "2024-03-15",
        "2024-03-15",
        cache_dir=cache_dir,
        symbol="USATECHIDXUSD",
        interval_min=1,
        price_scale=1000.0,
    )
    assert any("USATECHIDXUSD/2024/02/15/14h_ticks.bi5" in u for u in requested_urls)
    assert len(requested_urls) == 24
    assert len(bars) == 2
    assert (cache_dir / "USATECHIDXUSD_2024-03-15_1m.parquet").exists()
    # Mid price of first tick: (18123.45 + 18121.95) / 2 = 18122.70
    assert bars.iloc[0]["open"] == pytest.approx(18122.70)
    assert bars.iloc[0]["close"] == pytest.approx(18124.00)
    assert bars.iloc[0]["volume"] == pytest.approx(1.5 + 2.25 + 3.0 + 4.0)

    # Second run for the same day must hit the Parquet cache with zero network requests
    requested_urls.clear()
    bars_cached = download_dukascopy_bars(
        "2024-03-15",
        "2024-03-15",
        cache_dir=cache_dir,
        symbol="USATECHIDXUSD",
        interval_min=5,
        price_scale=1000.0,
    )
    assert requested_urls == []
    assert len(bars_cached) == 1

    # Regression: widening to a multi-day range in the same month must NOT return only day 15
    requested_urls.clear()
    bars_wide = download_dukascopy_bars(
        "2024-03-15",
        "2024-03-16",
        cache_dir=cache_dir,
        symbol="USATECHIDXUSD",
        interval_min=1,
        price_scale=1000.0,
    )
    assert len(requested_urls) == 24
    assert all("/2024/02/16/" in u for u in requested_urls)
    assert (cache_dir / "USATECHIDXUSD_2024-03-16_1m.parquet").exists()
    assert len(bars_wide) == 4
    assert bars_wide.iloc[0]["ts_ms"] == _utc_ms(2024, 3, 15, 14, 0)
    assert bars_wide.iloc[2]["ts_ms"] == _utc_ms(2024, 3, 16, 10, 0)

    # load_or_build_parquet must seamlessly aggregate all per-day 1m shards
    bars_pq = load_or_build_parquet(1, cache_dir, start="2024-03-01", end="2024-03-31")
    assert len(bars_pq) == 4
