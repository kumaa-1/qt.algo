"""Comprehensive TDD test suite for Sleeve A: QT-Q1X (NY cash-open Q1 range expansion)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, QtQ1xConfig
from quant_lab.engine.macro_calendar import count_news_window_violations
from quant_lab.engine.sessions import get_us_eastern_offset
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.qt_q1x import QtQ1xStrategy, run_qt_q1x_backtest


def _ny_ts_ms(ny_date: str, hour: int, minute: int) -> int:
    """Convert NY wall-clock date/time to UTC epoch ms without requiring host tzdata."""
    y, m, d = (int(part) for part in ny_date.split("-"))
    naive_sec = int(datetime(y, m, d, hour, minute, tzinfo=timezone.utc).timestamp())
    offset = get_us_eastern_offset(naive_sec + 5 * 3600)
    return (naive_sec - offset * 3600) * 1000


def _ny_hm_from_ms(ts_ms: int) -> tuple[str, int, int]:
    """Return (ny_date, ny_hour, ny_minute) for a UTC epoch ms timestamp."""
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_dt = datetime.fromtimestamp(ts_sec + offset * 3600, tz=timezone.utc)
    return ny_dt.strftime("%Y-%m-%d"), ny_dt.hour, ny_dt.minute


def _zero_cost_cfg() -> CostConfig:
    return CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
        stress_multiplier=1.0,
        spread_london=0.0,
    )


def _bar_dict(
    ny_date: str,
    hour: int,
    minute: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float = 100.0,
) -> dict[str, int | float]:
    return {
        "ts_ms": _ny_ts_ms(ny_date, hour, minute),
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def _prior_day_bars(
    ny_date: str,
    base: float = 20_000.0,
    daily_range: float = 100.0,
) -> list[dict[str, int | float]]:
    """Build a prior QT day with exact high-low range == daily_range and close == base."""
    half = 0.5 * daily_range
    return [
        _bar_dict(ny_date, 9, 30, base, base + half, base - half, base),
        _bar_dict(ny_date, 10, 0, base, base + 5.0, base - 5.0, base),
        _bar_dict(ny_date, 15, 45, base, base + 5.0, base - 5.0, base),
    ]


def _intraday_grid(
    ny_date: str,
    start_hm: tuple[int, int],
    end_hm: tuple[int, int],
    price: float,
    overrides: dict[tuple[int, int], tuple[float, float, float, float]] | None = None,
) -> list[dict[str, int | float]]:
    """Build contiguous 15-minute bars from start_hm through end_hm inclusive."""
    overrides = overrides or {}
    start_dt = datetime(2024, 1, 1, start_hm[0], start_hm[1])
    end_dt = datetime(2024, 1, 1, end_hm[0], end_hm[1])
    rows: list[dict[str, int | float]] = []
    cur = start_dt
    while cur <= end_dt:
        key = (cur.hour, cur.minute)
        if key in overrides:
            o, h, l, c = overrides[key]
        else:
            o = h = l = c = price
        rows.append(_bar_dict(ny_date, key[0], key[1], o, h, l, c))
        cur += timedelta(minutes=15)
    return rows


def _bars_df(rows: list[dict[str, int | float]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _feed_bars(
    strategy: QtQ1xStrategy,
    rows: list[dict[str, int | float]],
    *,
    spread_pts: float = 0.0,
) -> list[tuple[dict[str, int | float], SignalEvent | SkippedEvent]]:
    events: list[tuple[dict[str, int | float], SignalEvent | SkippedEvent]] = []
    for row in rows:
        bar = Bar(
            ts_ms=int(row["ts_ms"]),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )
        ev = strategy.on_bar(bar, spread_pts)
        if ev is not None:
            events.append((row, ev))
    return events


def test_qt_q1x_box_formation_breakout_and_directional_consumption() -> None:
    """Verify box_bars=2 (09:30-10:00) box, SL anchor + buffer, and directional consumption."""
    # Part 1: Valid Long breakout at 10:00 NY close (entry expected next bar 10:15 NY)
    # Prior day range = 100.0 -> daily_atr14() = 100.0
    # Q1 box (09:30 + 09:45): high = 20010, low = 19995, range = 15.0 (0.15 * atr in [0.06, 0.35])
    # sl_buf = 0.005 * 100 = 0.5 -> sl_price = 19995 - 0.5 = 19994.5
    # 10:00 close = 20015 -> spread = 2.0 -> expected_entry = 20016.0 -> sl_points = 21.5
    # rr_2_0 -> tp_price = 20016.0 + 2.0 * 21.5 = 20059.0
    rows_long = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-08", 0, 0, 20_000.0, 20_001.0, 19_999.0, 20_000.0),
        _bar_dict("2024-07-08", 9, 30, 20_000.0, 20_010.0, 19_998.0, 20_005.0),
        _bar_dict("2024-07-08", 9, 45, 20_005.0, 20_008.0, 19_995.0, 20_000.0),
        _bar_dict("2024-07-08", 10, 0, 20_000.0, 20_018.0, 19_999.0, 20_015.0),
        # Subsequent Long breakout candle must be ignored (direction already consumed)
        _bar_dict("2024-07-08", 10, 15, 20_015.0, 20_025.0, 20_014.0, 20_022.0),
    ]
    strat_long = QtQ1xStrategy(
        QtQ1xConfig(
            box_bars=2,
            min_box_atr=0.06,
            max_box_atr=0.35,
            sl_anchor="box_opposite",
            sl_buffer_atr=0.005,
            exit_mode="rr_2_0",
            tdo_filter="none",
        )
    )
    evs_long = _feed_bars(strat_long, rows_long, spread_pts=2.0)
    assert len(evs_long) == 1
    sig_row, sig = evs_long[0]
    assert isinstance(sig, SignalEvent)
    assert _ny_hm_from_ms(int(sig_row["ts_ms"])) == ("2024-07-08", 10, 0)
    assert sig.side == "Long"
    assert sig.expected_entry_price == pytest.approx(20_016.0)
    assert sig.sl_price == pytest.approx(19_994.5)
    assert sig.sl_points == pytest.approx(21.5)
    assert sig.tp_price == pytest.approx(20_059.0)
    assert sig.target_rr == pytest.approx(2.0)
    assert sig.target_kind == "RR_2_0"
    assert sig.trade_num_in_day == 1

    # Part 2: Rejected first Long breakout (TDO_MISALIGNED) MUST consume Long for the day
    # while leaving the unbroken Short side eligible!
    # TDO = 20020.0 (from 00:00 open)
    # 10:00 close = 20015 > q1_high (20010), but 20015 <= TDO (20020) -> TDO_MISALIGNED
    # 10:15 close = 20030 > q1_high AND > TDO -> MUST NOT chase Long (returns None)!
    # 10:30 close = 19990 < q1_low (19995) AND < TDO -> Short IS still eligible and fires!
    rows_consume = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-08", 0, 0, 20_020.0, 20_021.0, 20_019.0, 20_020.0),
        _bar_dict("2024-07-08", 9, 30, 20_000.0, 20_010.0, 19_998.0, 20_005.0),
        _bar_dict("2024-07-08", 9, 45, 20_005.0, 20_008.0, 19_995.0, 20_000.0),
        _bar_dict("2024-07-08", 10, 0, 20_000.0, 20_018.0, 19_999.0, 20_015.0),
        _bar_dict("2024-07-08", 10, 15, 20_015.0, 20_032.0, 20_014.0, 20_030.0),
        _bar_dict("2024-07-08", 10, 30, 20_000.0, 20_002.0, 19_988.0, 19_990.0),
    ]
    strat_consume = QtQ1xStrategy(
        QtQ1xConfig(
            box_bars=2,
            tdo_filter="with_tdo",
            sl_anchor="box_opposite",
            sl_buffer_atr=0.005,
            exit_mode="rr_1_5",
            max_trades_per_day=1,
        )
    )
    evs_consume = _feed_bars(strat_consume, rows_consume, spread_pts=0.0)
    assert len(evs_consume) == 2

    skip_row, skip_ev = evs_consume[0]
    assert isinstance(skip_ev, SkippedEvent)
    assert _ny_hm_from_ms(int(skip_row["ts_ms"])) == ("2024-07-08", 10, 0)
    assert skip_ev.side == "Long"
    assert skip_ev.reason == "TDO_MISALIGNED"

    short_row, short_ev = evs_consume[1]
    assert isinstance(short_ev, SignalEvent)
    assert _ny_hm_from_ms(int(short_row["ts_ms"])) == ("2024-07-08", 10, 30)
    assert short_ev.side == "Short"
    assert short_ev.sl_price == pytest.approx(20_010.5)
    assert short_ev.sl_points == pytest.approx(20.5)
    assert short_ev.tp_price == pytest.approx(19_990.0 - 1.5 * 20.5)
    assert short_ev.target_kind == "RR_1_5"
    assert short_ev.trade_num_in_day == 1

    # Part 3: Rejected first Long breakouts via SL_TOO_WIDE, SL_TOO_TIGHT, has_open_position,
    # and daily_halted must each consume Long immediately without chasing later candles.
    for label, cfg_override, box_h, box_l, break_close, chase_close, kwargs, expected_reason in [
        (
            "sl_too_wide",
            dict(max_sl_atr=0.10, min_sl_atr=0.01),
            20_010.0,
            19_995.0,
            20_015.0,
            20_011.0,
            {},
            "SL_TOO_WIDE",
        ),
        (
            "sl_too_tight",
            dict(min_sl_atr=0.25, max_sl_atr=0.40),
            20_010.0,
            19_995.0,
            20_012.0,
            20_030.0,
            {},
            "SL_TOO_TIGHT",
        ),
        (
            "has_open_position",
            dict(),
            20_010.0,
            19_995.0,
            20_015.0,
            20_020.0,
            {"has_open_position": True},
            "BREAKOUT_CONSUMED",
        ),
        (
            "daily_halted",
            dict(),
            20_010.0,
            19_995.0,
            20_015.0,
            20_020.0,
            {"daily_halted": True},
            "DAILY_BREAKER",
        ),
    ]:
        s = QtQ1xStrategy(QtQ1xConfig(**cfg_override))
        test_rows = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
            _bar_dict("2024-07-08", 0, 0, 20_000.0, 20_001.0, 19_999.0, 20_000.0),
            _bar_dict("2024-07-08", 9, 30, 20_000.0, box_h, box_l, 20_002.0),
            _bar_dict("2024-07-08", 9, 45, 20_002.0, box_h - 1.0, box_l + 1.0, 20_000.0),
            _bar_dict("2024-07-08", 10, 0, 20_000.0, break_close + 2.0, 19_999.0, break_close),
            _bar_dict("2024-07-08", 10, 15, 20_005.0, chase_close + 2.0, 20_004.0, chase_close),
        ]
        results = []
        for idx, r in enumerate(test_rows):
            kw = kwargs if idx == len(test_rows) - 2 else {}
            ev = s.on_bar(
                Bar(
                    ts_ms=int(r["ts_ms"]),
                    open=float(r["open"]),
                    high=float(r["high"]),
                    low=float(r["low"]),
                    close=float(r["close"]),
                    volume=float(r["volume"]),
                ),
                0.0,
                **kw,
            )
            if ev is not None:
                results.append((idx, ev))
        assert len(results) == 1, f"{label}: expected 1 event (consumed), got {results}"
        assert isinstance(results[0][1], SkippedEvent), f"{label}: expected SkippedEvent"
        assert results[0][1].reason == expected_reason, f"{label}: wrong reason"


def test_qt_q1x_exact_5x_scale_invariance() -> None:
    """Scaling all OHLC prices by 5.0x yields identical trades, timestamps, R, and 5x SL."""
    rows_1x = (
        _prior_day_bars("2024-07-05", base=4_000.0, daily_range=40.0)
        + _intraday_grid(
            "2024-07-08",
            (9, 0),
            (15, 45),
            price=4_000.0,
            overrides={
                (9, 30): (4_000.0, 4_003.0, 3_999.0, 4_001.0),
                (9, 45): (4_001.0, 4_002.5, 3_998.0, 4_000.0),
                (10, 0): (4_000.0, 4_005.0, 3_999.5, 4_004.0),
                (10, 15): (4_004.0, 4_008.0, 4_003.0, 4_007.0),
                (10, 30): (4_007.0, 4_020.0, 4_006.0, 4_019.0),
            },
        )
        + _intraday_grid(
            "2024-07-09",
            (9, 0),
            (15, 45),
            price=4_010.0,
            overrides={
                (9, 30): (4_010.0, 4_012.0, 4_007.0, 4_009.0),
                (9, 45): (4_009.0, 4_011.0, 4_006.0, 4_008.0),
                (10, 0): (4_008.0, 4_009.0, 4_003.0, 4_004.0),
                (10, 15): (4_004.0, 4_005.0, 4_000.0, 4_001.0),
                (10, 30): (4_001.0, 4_015.0, 4_000.0, 4_014.0),
            },
        )
    )
    rows_5x = [
        {
            "ts_ms": r["ts_ms"],
            "open": float(r["open"]) * 5.0,
            "high": float(r["high"]) * 5.0,
            "low": float(r["low"]) * 5.0,
            "close": float(r["close"]) * 5.0,
            "volume": r["volume"],
        }
        for r in rows_1x
    ]

    cfg = QtQ1xConfig(
        box_bars=2,
        min_box_atr=0.06,
        max_box_atr=0.35,
        sl_anchor="box_opposite",
        sl_buffer_atr=0.005,
        min_sl_atr=0.03,
        max_sl_atr=0.30,
        exit_mode="rr_2_0",
        management_mode="set_and_forget",
        macro_blackout_mode="window_flat",
    )
    res_1x = run_qt_q1x_backtest(_bars_df(rows_1x), cfg, _zero_cost_cfg())
    res_5x = run_qt_q1x_backtest(_bars_df(rows_5x), cfg, _zero_cost_cfg())

    assert len(res_1x.trades) == 2
    assert len(res_5x.trades) == len(res_1x.trades)
    for t1, t5 in zip(res_1x.trades, res_5x.trades):
        assert t5.entry_ts_ms == t1.entry_ts_ms
        assert t5.exit_ts_ms == t1.exit_ts_ms
        assert t5.side == t1.side
        assert t5.exit_reason == t1.exit_reason
        assert t5.realized_r == pytest.approx(t1.realized_r, rel=1e-12, abs=1e-12)
        assert t5.sl_points == pytest.approx(t1.sl_points * 5.0, rel=1e-12, abs=1e-12)


def test_qt_q1x_time_eod_flattens_on_fomc_and_early_close() -> None:
    """Verify exit_mode='time_eod' flattens at 13:45 FOMC, 12:45 early close, and 15:45 normal."""
    rows = (
        # FOMC day 2024-06-12 (EDT) with prior day 2024-06-11
        _prior_day_bars("2024-06-11", base=20_000.0, daily_range=100.0)
        + _intraday_grid(
            "2024-06-12",
            (9, 0),
            (16, 0),
            price=20_000.0,
            overrides={
                (9, 30): (20_000.0, 20_008.0, 19_996.0, 20_004.0),
                (9, 45): (20_004.0, 20_006.0, 19_998.0, 20_002.0),
                (10, 0): (20_002.0, 20_014.0, 20_001.0, 20_012.0),
                (10, 15): (20_012.0, 20_015.0, 20_005.0, 20_010.0),
                (13, 45): (20_020.0, 20_022.0, 20_018.0, 20_020.0),
            },
        )
        # Early-close day 2024-07-03 (EDT, 13:00 ET halt -> 12:45 ET flatten)
        + _prior_day_bars("2024-07-02", base=20_000.0, daily_range=100.0)
        + _intraday_grid(
            "2024-07-03",
            (9, 0),
            (13, 15),
            price=20_000.0,
            overrides={
                (9, 30): (20_000.0, 20_008.0, 19_996.0, 20_004.0),
                (9, 45): (20_004.0, 20_006.0, 19_998.0, 20_002.0),
                (10, 0): (20_002.0, 20_014.0, 20_001.0, 20_012.0),
                (10, 15): (20_012.0, 20_015.0, 20_005.0, 20_010.0),
                (12, 45): (20_018.0, 20_020.0, 20_016.0, 20_018.0),
            },
        )
        # Normal day 2024-07-08 (EDT -> 15:45 ET flatten from eod_flat_min_ny=945)
        + _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0)
        + _intraday_grid(
            "2024-07-08",
            (9, 0),
            (16, 0),
            price=20_000.0,
            overrides={
                (9, 30): (20_000.0, 20_008.0, 19_996.0, 20_004.0),
                (9, 45): (20_004.0, 20_006.0, 19_998.0, 20_002.0),
                (10, 0): (20_002.0, 20_014.0, 20_001.0, 20_012.0),
                (10, 15): (20_012.0, 20_015.0, 20_005.0, 20_010.0),
                (15, 45): (20_025.0, 20_027.0, 20_023.0, 20_025.0),
            },
        )
    )

    cfg = QtQ1xConfig(
        box_bars=2,
        exit_mode="time_eod",
        eod_flat_min_ny=945,
        early_close_eod=True,
        macro_blackout_mode="window_flat",
    )
    res = run_qt_q1x_backtest(_bars_df(rows), cfg, _zero_cost_cfg())
    assert len(res.trades) == 3

    t_fomc, t_early, t_normal = res.trades
    assert t_fomc.tp_price is None
    assert t_fomc.target_rr == 0.0
    assert t_fomc.target_kind == "TIME_EOD"
    assert t_fomc.exit_reason == "MACRO_FLAT"
    assert _ny_hm_from_ms(t_fomc.exit_ts_ms) == ("2024-06-12", 13, 45)

    assert t_early.tp_price is None
    assert t_early.target_kind == "TIME_EOD"
    assert t_early.exit_reason == "EOD_FLAT"
    assert _ny_hm_from_ms(t_early.exit_ts_ms) == ("2024-07-03", 12, 45)

    assert t_normal.tp_price is None
    assert t_normal.target_kind == "TIME_EOD"
    assert t_normal.exit_reason == "EOD_FLAT"
    assert _ny_hm_from_ms(t_normal.exit_ts_ms) == ("2024-07-08", 15, 45)


def test_qt_q1x_dst_alignment_and_zero_news_violations() -> None:
    """Verify 09:30 NY box alignment across EST & EDT, zero news violations, and mode variants."""
    # EST 2024-02-13 (CPI 08:30 ET) + EDT 2024-06-12 (CPI 08:30 ET & FOMC 14:00 ET)
    rows = (
        _prior_day_bars("2024-02-12", base=20_000.0, daily_range=100.0)
        + _intraday_grid(
            "2024-02-13",
            (8, 0),
            (16, 0),
            price=20_000.0,
            overrides={
                (8, 30): (20_000.0, 20_040.0, 19_960.0, 20_000.0),
                (9, 30): (20_000.0, 20_009.0, 19_997.0, 20_005.0),
                (9, 45): (20_005.0, 20_008.0, 19_998.0, 20_002.0),
                (10, 0): (20_002.0, 20_015.0, 20_001.0, 20_013.0),
                (10, 15): (20_013.0, 20_016.0, 20_008.0, 20_014.0),
            },
        )
        + _prior_day_bars("2024-06-11", base=20_000.0, daily_range=100.0)
        + _intraday_grid(
            "2024-06-12",
            (8, 0),
            (16, 0),
            price=20_000.0,
            overrides={
                (8, 30): (20_000.0, 20_040.0, 19_960.0, 20_000.0),
                (9, 30): (20_000.0, 20_009.0, 19_997.0, 20_005.0),
                (9, 45): (20_005.0, 20_008.0, 19_998.0, 20_002.0),
                (10, 0): (20_002.0, 20_015.0, 20_001.0, 20_013.0),
                (10, 15): (20_013.0, 20_016.0, 20_008.0, 20_014.0),
            },
        )
    )

    cfg = QtQ1xConfig(
        box_bars=2,
        exit_mode="time_eod",
        eod_flat_min_ny=945,
        macro_blackout_mode="window_flat",
    )
    res = run_qt_q1x_backtest(_bars_df(rows), cfg, _zero_cost_cfg())
    assert len(res.trades) == 2
    assert _ny_hm_from_ms(res.trades[0].entry_ts_ms) == ("2024-02-13", 10, 15)
    assert _ny_hm_from_ms(res.trades[1].entry_ts_ms) == ("2024-06-12", 10, 15)
    assert count_news_window_violations(res.trades, window_min=5) == []

    # box_bars=1 + sl_anchor="box_mid": box is 09:30 only, breakout eligible at 09:45 NY
    # Box: high=20012, low=19992 -> mid=20002, range=20 (0.20 * 100)
    # sl_buf = 0.005 * 100 = 0.5 -> Long sl_price = 20002 - 0.5 = 20001.5
    rows_b1 = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-08", 0, 0, 19_990.0, 19_991.0, 19_989.0, 19_990.0),
        _bar_dict("2024-07-08", 9, 30, 20_000.0, 20_012.0, 19_992.0, 20_004.0),
        _bar_dict("2024-07-08", 9, 45, 20_004.0, 20_018.0, 20_002.0, 20_015.0),
    ]
    strat_b1 = QtQ1xStrategy(
        QtQ1xConfig(
            box_bars=1,
            sl_anchor="box_mid",
            sl_buffer_atr=0.005,
            tdo_filter="with_tdo",
            exit_mode="rr_2_0",
        )
    )
    evs_b1 = _feed_bars(strat_b1, rows_b1, spread_pts=0.0)
    assert len(evs_b1) == 1
    b1_row, b1_ev = evs_b1[0]
    assert isinstance(b1_ev, SignalEvent)
    assert _ny_hm_from_ms(int(b1_row["ts_ms"])) == ("2024-07-08", 9, 45)
    assert b1_ev.side == "Long"
    assert b1_ev.sl_price == pytest.approx(20_001.5)
    assert b1_ev.sl_points == pytest.approx(13.5)
    assert b1_ev.tp_price == pytest.approx(20_042.0)

    # BOX_OUT_OF_RANGE emitted once when finalized and disables the box for the day
    rows_tiny = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-08", 9, 30, 20_000.0, 20_002.0, 19_999.0, 20_001.0),
        _bar_dict("2024-07-08", 9, 45, 20_001.0, 20_002.0, 19_999.0, 20_000.0),
        _bar_dict("2024-07-08", 10, 0, 20_000.0, 20_015.0, 19_999.0, 20_012.0),
        _bar_dict("2024-07-08", 10, 15, 20_012.0, 20_020.0, 20_010.0, 20_018.0),
    ]
    strat_tiny = QtQ1xStrategy(QtQ1xConfig(box_bars=2, min_box_atr=0.06, max_box_atr=0.35))
    evs_tiny = _feed_bars(strat_tiny, rows_tiny, spread_pts=0.0)
    assert len(evs_tiny) == 1
    assert isinstance(evs_tiny[0][1], SkippedEvent)
    assert evs_tiny[0][1].reason == "BOX_OUT_OF_RANGE"
    assert strat_tiny.stats()["skipped_box_out_of_range"] == 1

    # MACRO_BLACKOUT enforced causally if entry_end_min_ny extends into FOMC window
    rows_fomc_entry = _prior_day_bars("2024-06-11", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-06-12", 9, 30, 20_000.0, 20_008.0, 19_996.0, 20_004.0),
        _bar_dict("2024-06-12", 9, 45, 20_004.0, 20_006.0, 19_998.0, 20_002.0),
        _bar_dict("2024-06-12", 13, 30, 20_002.0, 20_015.0, 20_001.0, 20_012.0),
    ]
    strat_fomc = QtQ1xStrategy(
        QtQ1xConfig(box_bars=2, entry_end_min_ny=930, macro_blackout_mode="window_flat")
    )
    evs_fomc = _feed_bars(strat_fomc, rows_fomc_entry, spread_pts=0.0)
    assert len(evs_fomc) == 1
    assert isinstance(evs_fomc[0][1], SkippedEvent)
    assert evs_fomc[0][1].reason == "MACRO_BLACKOUT"
    assert strat_fomc.stats()["skipped_macro_blackout"] == 1


def test_qt_q1x_survives_1800_ny_qt_day_rollover() -> None:
    """Evening Asia bars (18:00-23:45 NY) start the new QT day and must not invalidate the box."""
    rows = (
        _prior_day_bars("2024-07-07", base=20_000.0, daily_range=100.0)
        # QT day 2024-07-08 begins at 2024-07-07 18:00 NY (ny_min_of_day = 1080 >= entry_end_min_ny)
        + _intraday_grid("2024-07-07", (18, 0), (23, 45), price=20_000.0)
        + _intraday_grid(
            "2024-07-08",
            (9, 0),
            (15, 45),
            price=20_000.0,
            overrides={
                (9, 30): (20_000.0, 20_010.0, 19_998.0, 20_005.0),
                (9, 45): (20_005.0, 20_008.0, 19_995.0, 20_000.0),
                (10, 0): (20_000.0, 20_018.0, 19_999.0, 20_015.0),
                (10, 15): (20_015.0, 20_060.0, 20_014.0, 20_055.0),
            },
        )
        # QT day 2024-07-09 begins at 2024-07-08 18:00 NY
        + _intraday_grid("2024-07-08", (18, 0), (23, 45), price=20_050.0)
        + _intraday_grid(
            "2024-07-09",
            (9, 0),
            (15, 45),
            price=20_050.0,
            overrides={
                (9, 30): (20_050.0, 20_058.0, 20_046.0, 20_054.0),
                (9, 45): (20_054.0, 20_056.0, 20_045.0, 20_050.0),
                (10, 0): (20_050.0, 20_052.0, 20_038.0, 20_040.0),
                (10, 15): (20_040.0, 20_041.0, 19_995.0, 20_000.0),
            },
        )
    )
    cfg = QtQ1xConfig(box_bars=2, exit_mode="rr_2_0", macro_blackout_mode="window_flat")
    res = run_qt_q1x_backtest(_bars_df(rows), cfg, _zero_cost_cfg())
    assert len(res.trades) == 2
    assert _ny_hm_from_ms(res.trades[0].entry_ts_ms) == ("2024-07-08", 10, 15)
    assert res.trades[0].side == "Long"
    assert _ny_hm_from_ms(res.trades[1].entry_ts_ms) == ("2024-07-09", 10, 15)
    assert res.trades[1].side == "Short"
