"""Comprehensive TDD test suite for QT-FX-Swing v3 pure price-action strategy."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, QtFxSwingConfig
from quant_lab.engine.sessions import (
    get_us_eastern_offset,
    qt_day_id_from_ts_ms,
    qt_week_id_from_qt_day,
)
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.qt_fx_swing import QtFxSwingStrategy, run_qt_fx_swing_backtest


def _ny_ts_ms(ny_date: str, hour: int, minute: int = 0) -> int:
    """Convert NY wall-clock date/time to UTC epoch ms without requiring host tzdata."""
    y, m, d = (int(part) for part in ny_date.split("-"))
    naive_sec = int(datetime(y, m, d, hour, minute, tzinfo=timezone.utc).timestamp())
    offset = get_us_eastern_offset(naive_sec + 5 * 3600)
    return (naive_sec - offset * 3600) * 1000


def _bar_dict(
    ny_date: str,
    hour: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float = 100.0,
) -> dict[str, int | float]:
    return {
        "ts_ms": _ny_ts_ms(ny_date, hour, 0),
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def _to_bar(row: dict[str, int | float]) -> Bar:
    return Bar(
        ts_ms=int(row["ts_ms"]),
        open=float(row["open"]),
        high=float(row["high"]),
        low=float(row["low"]),
        close=float(row["close"]),
        volume=float(row["volume"]),
    )


def _zero_cost_cfg(*, swap_bps_per_night: float = 0.0) -> CostConfig:
    return CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
        stress_multiplier=1.0,
        spread_london=0.0,
        swap_bps_per_night=swap_bps_per_night,
    )


def _make_valid_day_bars(
    ny_date: str,
    high: float,
    low: float,
    close: float,
    open_: float | None = None,
) -> list[dict[str, int | float]]:
    """Create 4 H1 bars inside one QT day (00:00..14:00 NY) meeting min_completed_day_bars=4."""
    o = close if open_ is None else open_
    mid = 0.5 * (high + low)
    return [
        _bar_dict(ny_date, 0, o, mid, low, mid),
        _bar_dict(ny_date, 4, mid, high, mid, mid),
        _bar_dict(ny_date, 9, mid, mid, mid, mid),
        _bar_dict(ny_date, 14, mid, mid, mid, close),
    ]


def _warmup_14_days(
    *,
    base: float = 1.1000,
    half_range: float = 0.0050,
    end_date: str = "2024-07-05",
) -> list[dict[str, int | float]]:
    """Generate 14 weekday QT days ending on end_date (Fri 2024-07-05) with constant range."""
    end_d = datetime.fromisoformat(end_date).date()
    dates: list[str] = []
    cur = end_d
    while len(dates) < 14:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()
    rows: list[dict[str, int | float]] = []
    for d_str in dates:
        rows.extend(
            _make_valid_day_bars(
                d_str,
                high=base + half_range,
                low=base - half_range,
                close=base,
            )
        )
    return rows


def _scale_bars_df(df: pd.DataFrame, factor: float) -> pd.DataFrame:
    scaled = df.copy()
    for col in ("open", "high", "low", "close"):
        scaled[col] = scaled[col] * factor
    return scaled


def _scale_cost_cfg(cfg: CostConfig, factor: float) -> CostConfig:
    return CostConfig(
        spread_ny_am=cfg.spread_ny_am * factor,
        spread_ny_open=cfg.spread_ny_open * factor,
        spread_ny_pm=cfg.spread_ny_pm * factor,
        commission_rt_pts=cfg.commission_rt_pts * factor,
        slippage_per_side_pts=cfg.slippage_per_side_pts * factor,
        stress_multiplier=cfg.stress_multiplier,
        spread_london=(cfg.spread_london * factor) if cfg.spread_london is not None else None,
        swap_bps_per_night=cfg.swap_bps_per_night,
    )


def test_qt_fx_swing_sunday_stub_guard_and_two_rollover() -> None:
    """Sunday 17:00 NY 1-bar stub must not enter completed_days or daily_atr14(); Sun 18:00 NY rolls TWO."""
    cfg = QtFxSwingConfig(lookback_days=5, open_filter="with_two", min_completed_day_bars=4)
    strat = QtFxSwingStrategy(cfg)

    for row in _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-05"):
        ev = strat.on_bar(_to_bar(row), 0.0)
        assert ev is None

    # Friday (14th day) is still open until Sunday 17:00 NY rolls qt_day_id from Fri -> Sun.
    assert len(strat._completed_days) == 13
    assert strat._atr14_d1 is None

    # Sunday 2024-07-07 17:00 NY: 1-bar stub with extreme range (0.3000 = 30x normal ATR!)
    sun_1700 = _bar_dict("2024-07-07", 17, 1.1000, 1.2500, 0.9500, 1.1000)
    ev_stub = strat.on_bar(_to_bar(sun_1700), 0.0)
    assert ev_stub is None
    # Rolling into Sun 17:00 commits the 14th valid day (Fri 2024-07-05).
    assert len(strat._completed_days) == 14
    assert strat._atr14_d1 == pytest.approx(0.0100)
    assert strat.daily_atr14() == pytest.approx(0.0100)
    week_before = qt_week_id_from_qt_day(qt_day_id_from_ts_ms(int(sun_1700["ts_ms"])))

    # Sunday 2024-07-07 18:00 NY: rolls qt_day_id to Monday QT day & qt_week_id to new week!
    # Stub MUST be discarded (len stays 14, ATR stays 0.0100), and TWO captures 1.1055.
    sun_1800 = _bar_dict("2024-07-07", 18, 1.1055, 1.1060, 1.1050, 1.1058)
    week_after = qt_week_id_from_qt_day(qt_day_id_from_ts_ms(int(sun_1800["ts_ms"])))
    assert week_after == week_before + 1
    ev_open = strat.on_bar(_to_bar(sun_1800), 0.0)
    assert ev_open is None
    assert len(strat._completed_days) == 14
    assert strat.stats()["discarded_stub_days"] == 1
    assert strat._atr14_d1 == pytest.approx(0.0100)
    assert strat.daily_atr14() == pytest.approx(0.0100)
    assert strat._two == pytest.approx(1.1055)
    assert strat._tdo is None

    # Monday 2024-07-08 00:00 NY captures TDO = 1.1022
    mon_0000 = _bar_dict("2024-07-08", 0, 1.1022, 1.1025, 1.1018, 1.1020)
    assert strat.on_bar(_to_bar(mon_0000), 0.0) is None
    assert strat._tdo == pytest.approx(1.1022)
    assert strat._two == pytest.approx(1.1055)

    # Confirm 5-day low is 1.0950 (NOT stub's 0.9500): close at 1.0940 (< 1.0950 and < TWO 1.1055) fires Short!
    mon_0300 = _bar_dict("2024-07-08", 3, 1.0960, 1.0965, 1.0938, 1.0940)
    sig = strat.on_bar(_to_bar(mon_0300), 0.0)
    assert isinstance(sig, SignalEvent)
    assert sig.side == "Short"
    assert sig.sl_points == pytest.approx(0.0075)
    assert sig.sl_price == pytest.approx(1.0940 + 0.0075)


def test_qt_fx_swing_breakout_open_filter_chase_guard_and_rollover_block() -> None:
    """Verify lookback breakout, with_two/with_tdo, chase guard, rollover, Fri>=14:00, and Sat blocks."""
    warmup = _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-05")
    # 1. with_two rejects Long breakout below TWO (1.1060)
    s_two = QtFxSwingStrategy(
        QtFxSwingConfig(lookback_days=5, open_filter="with_two", max_chase_atr=0.50)
    )
    for row in warmup:
        assert s_two.on_bar(_to_bar(row), 0.0) is None
    assert s_two.on_bar(_to_bar(_bar_dict("2024-07-07", 18, 1.1060, 1.1062, 1.1058, 1.1060)), 0.0) is None
    ev_two = s_two.on_bar(_to_bar(_bar_dict("2024-07-08", 3, 1.1045, 1.1058, 1.1040, 1.1055)), 0.0)
    assert isinstance(ev_two, SkippedEvent)
    assert ev_two.reason == "TDO_MISALIGNED"
    assert s_two.stats()["skipped_tdo_misaligned"] == 1

    # 2. with_tdo rejects Long breakout below TDO (1.1070)
    s_tdo = QtFxSwingStrategy(
        QtFxSwingConfig(lookback_days=5, open_filter="with_tdo", max_chase_atr=0.50)
    )
    for row in warmup:
        assert s_tdo.on_bar(_to_bar(row), 0.0) is None
    assert s_tdo.on_bar(_to_bar(_bar_dict("2024-07-07", 18, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    assert s_tdo.on_bar(_to_bar(_bar_dict("2024-07-08", 0, 1.1070, 1.1072, 1.1068, 1.1070)), 0.0) is None
    ev_tdo = s_tdo.on_bar(_to_bar(_bar_dict("2024-07-08", 3, 1.1045, 1.1058, 1.1040, 1.1055)), 0.0)
    assert isinstance(ev_tdo, SkippedEvent)
    assert ev_tdo.reason == "TDO_MISALIGNED"

    # 3. Chase guard rejects breakout > 0.50 * ATR (0.0050) beyond level_high (1.1050)
    s_chase = QtFxSwingStrategy(
        QtFxSwingConfig(lookback_days=5, open_filter="none", max_chase_atr=0.50, entry_session_filter="all_24h")
    )
    for row in warmup:
        assert s_chase.on_bar(_to_bar(row), 0.0) is None
    assert s_chase.on_bar(_to_bar(_bar_dict("2024-07-07", 18, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    ev_chase = s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 4, 1.1045, 1.1105, 1.1040, 1.1101)), 0.0)
    assert isinstance(ev_chase, SkippedEvent)
    assert ev_chase.reason == "BOX_OUT_OF_RANGE"

    # 4. Rollover block (16:00, 17:00, 18:00 NY) even under all_24h; 19:00 NY allowed!
    assert s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 16, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None
    assert s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 17, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None
    # 18:00 NY rolls QT day from Mon -> Tue (committing Mon high=1.1105 into 5d lookback).
    assert s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 18, 1.1110, 1.1120, 1.1108, 1.1115)), 0.0) is None
    sig_1900 = s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 19, 1.1110, 1.1120, 1.1108, 1.1115)), 0.0002)
    assert isinstance(sig_1900, SignalEvent)
    assert sig_1900.side == "Long"
    assert sig_1900.expected_entry_price == pytest.approx(1.1116)
    assert sig_1900.sl_points == pytest.approx(0.75 * s_chase._atr14_d1)
    assert sig_1900.sl_price == pytest.approx(1.1116 - sig_1900.sl_points)
    # Daily cap blocks second trade on same QT day (19:00 Mon belongs to Tue QT day)
    ev_cap = s_chase.on_bar(_to_bar(_bar_dict("2024-07-08", 20, 1.1110, 1.1120, 1.1108, 1.1115)), 0.0)
    assert isinstance(ev_cap, SkippedEvent)
    assert ev_cap.reason == "DAILY_CAP"
    # has_open_position returns None
    assert (
        s_chase.on_bar(
            _to_bar(_bar_dict("2024-07-08", 21, 1.1110, 1.1120, 1.1108, 1.1115)),
            0.0,
            has_open_position=True,
        )
        is None
    )

    # 5. london_ny blocks 01:00 and 15:00 NY, allows 02:00 NY; blocks Fri>=14:00 & Saturday
    s_lny = QtFxSwingStrategy(
        QtFxSwingConfig(
            lookback_days=5,
            open_filter="none",
            entry_session_filter="london_ny",
            macro_blackout_mode="full_day",
        )
    )
    for row in warmup:
        assert s_lny.on_bar(_to_bar(row), 0.0) is None
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-07", 18, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-08", 1, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None
    sig_lny = s_lny.on_bar(_to_bar(_bar_dict("2024-07-08", 2, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0)
    assert isinstance(sig_lny, SignalEvent)
    assert sig_lny.session_block == "LONDON"
    # Tue 2024-07-09 15:00 NY is outside london_ny window (02:00..14:59 NY) -> returns None (not DAILY_CAP)
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-09", 15, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None

    # CPI date 2024-07-11 triggers MACRO_BLACKOUT under full_day
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-11", 0, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-11", 1, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-11", 2, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    ev_macro = s_lny.on_bar(_to_bar(_bar_dict("2024-07-11", 3, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0)
    assert isinstance(ev_macro, SkippedEvent)
    assert ev_macro.reason == "MACRO_BLACKOUT"

    # Advance into Friday 2024-07-12 (Thu committed high=1.1070), verify daily_halted & Fri>=14:00 & Sat block
    assert s_lny.on_bar(_to_bar(_bar_dict("2024-07-12", 0, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0) is None
    ev_brk = s_lny.on_bar(
        _to_bar(_bar_dict("2024-07-12", 3, 1.1070, 1.1085, 1.1065, 1.1080)),
        0.0,
        daily_halted=True,
    )
    assert isinstance(ev_brk, SkippedEvent)
    assert ev_brk.reason == "DAILY_BREAKER"

    s_fri = QtFxSwingStrategy(
        QtFxSwingConfig(lookback_days=5, open_filter="none", entry_session_filter="all_24h")
    )
    for row in warmup:
        assert s_fri.on_bar(_to_bar(row), 0.0) is None
    assert s_fri.on_bar(_to_bar(_bar_dict("2024-07-12", 14, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None
    assert s_fri.on_bar(_to_bar(_bar_dict("2024-07-12", 15, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None
    assert s_fri.on_bar(_to_bar(_bar_dict("2024-07-13", 10, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0) is None


def test_qt_fx_swing_causal_trailing_stop_and_5x_scale_invariance() -> None:
    """Verify trail_2d_hl, trail_3d_hl, trail_atr_1_5, rr_3_0, target_rr_override, and 5x scale invariance."""
    # Distinct last 3 completed days (Wed/Thu/Fri) ending Fri 2024-07-05:
    # Wed 2024-07-03: H=1.1040, L=1.0960
    # Thu 2024-07-04: H=1.1050, L=1.0970
    # Fri 2024-07-05: H=1.1060, L=1.0980
    # First 11 days have H=1.1050, L=1.0950 (range 0.0100)
    warmup_11 = _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-02")[3 * 4 :]
    tail_3 = (
        _make_valid_day_bars("2024-07-03", high=1.1040, low=1.0960, close=1.1000)
        + _make_valid_day_bars("2024-07-04", high=1.1050, low=1.0970, close=1.1000)
        + _make_valid_day_bars("2024-07-05", high=1.1060, low=1.0980, close=1.1000)
    )
    rows_14 = warmup_11 + tail_3

    # trail_2d_hl & trail_3d_hl (Long and Short)
    for mode, expected_long_low, expected_short_high in (
        ("trail_2d_hl", 1.0970, 1.1060),
        ("trail_3d_hl", 1.0960, 1.1060),
    ):
        strat = QtFxSwingStrategy(
            QtFxSwingConfig(lookback_days=5, exit_mode=mode, trail_buf_atr=0.05)  # type: ignore[arg-type]
        )
        for row in rows_14:
            strat.on_bar(_to_bar(row), 0.0)
        # Flush Friday by feeding Sunday 17:00 NY
        strat.on_bar(_to_bar(_bar_dict("2024-07-07", 17, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0)
        atr = strat._atr14_d1
        assert atr is not None
        buf = 0.05 * atr

        long_sl = strat.update_trailing_stop(
            _to_bar(_bar_dict("2024-07-08", 4, 1.1060, 1.1080, 1.1050, 1.1070)),
            "Long",
            entry_price=1.1060,
            current_sl=1.0900,
            initial_sl=1.0900,
        )
        assert long_sl == pytest.approx(expected_long_low - buf)
        # Backward loosening ignored
        assert (
            strat.update_trailing_stop(
                _to_bar(_bar_dict("2024-07-08", 5, 1.1070, 1.1080, 1.1060, 1.1075)),
                "Long",
                entry_price=1.1060,
                current_sl=1.1010,
                initial_sl=1.0900,
            )
            is None
        )

        short_sl = strat.update_trailing_stop(
            _to_bar(_bar_dict("2024-07-08", 4, 1.0940, 1.0950, 1.0920, 1.0930)),
            "Short",
            entry_price=1.0940,
            current_sl=1.1200,
            initial_sl=1.1200,
        )
        assert short_sl == pytest.approx(expected_short_high + buf)

    # trail_atr_1_5 Chandelier monotonic extremes & reset on not has_open_position
    s_ch = QtFxSwingStrategy(
        QtFxSwingConfig(lookback_days=5, exit_mode="trail_atr_1_5", trail_atr_mult=1.5)
    )
    for row in rows_14:
        s_ch.on_bar(_to_bar(row), 0.0)
    s_ch.on_bar(_to_bar(_bar_dict("2024-07-07", 17, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0)
    atr_ch = s_ch._atr14_d1
    assert atr_ch is not None
    sl1 = s_ch.update_trailing_stop(
        _to_bar(_bar_dict("2024-07-08", 4, 1.1060, 1.1150, 1.1050, 1.1140)),
        "Long",
        entry_price=1.1060,
        current_sl=1.0900,
        initial_sl=1.0900,
    )
    assert sl1 == pytest.approx(1.1150 - 1.5 * atr_ch)
    # Lower bar high must keep _pos_max_high at 1.1150 (returns None since equal to current_sl)
    assert (
        s_ch.update_trailing_stop(
            _to_bar(_bar_dict("2024-07-08", 5, 1.1140, 1.1120, 1.1100, 1.1110)),
            "Long",
            entry_price=1.1060,
            current_sl=float(sl1),
            initial_sl=1.0900,
        )
        is None
    )
    # Reset when has_open_position=False, then test Short Chandelier
    s_ch.on_bar(_to_bar(_bar_dict("2024-07-08", 6, 1.1110, 1.1120, 1.1090, 1.1100)), 0.0, has_open_position=False)
    assert s_ch._pos_max_high is None
    assert s_ch._pos_min_low is None
    sl_short = s_ch.update_trailing_stop(
        _to_bar(_bar_dict("2024-07-08", 7, 1.0940, 1.0950, 1.0850, 1.0860)),
        "Short",
        entry_price=1.0940,
        current_sl=1.1150,
        initial_sl=1.1150,
    )
    assert sl_short == pytest.approx(1.0850 + 1.5 * atr_ch)

    # rr_3_0 and target_rr_override emit fixed TP and disable trailing stop
    for rr_cfg, exp_rr, exp_kind in (
        (QtFxSwingConfig(lookback_days=5, exit_mode="rr_3_0"), 3.0, "RR_3_0"),
        (QtFxSwingConfig(lookback_days=5, exit_mode="trail_2d_hl", target_rr_override=2.5), 2.5, "RR_2.50"),
    ):
        s_rr = QtFxSwingStrategy(rr_cfg)
        for row in _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-05"):
            s_rr.on_bar(_to_bar(row), 0.0)
        s_rr.on_bar(_to_bar(_bar_dict("2024-07-07", 18, 1.1000, 1.1005, 1.0995, 1.1000)), 0.0)
        sig_rr = s_rr.on_bar(_to_bar(_bar_dict("2024-07-08", 3, 1.1050, 1.1070, 1.1045, 1.1060)), 0.0)
        assert isinstance(sig_rr, SignalEvent)
        assert sig_rr.target_rr == pytest.approx(exp_rr)
        assert sig_rr.target_kind == exp_kind
        assert sig_rr.tp_price == pytest.approx(1.1060 + exp_rr * sig_rr.sl_points)
        assert (
            s_rr.update_trailing_stop(
                _to_bar(_bar_dict("2024-07-08", 4, 1.1060, 1.1200, 1.1055, 1.1190)),
                "Long",
                1.1060,
                sig_rr.sl_price,
                sig_rr.sl_price,
            )
            is None
        )

    # End-to-end 5.0x scale invariance (rel=1e-12) across Long & Short with non-zero costs & swap
    sim_rows = (
        _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-05")
        + [
            # Sun 18:00 NY (low=1.1045 belongs to Mon QT day)
            _bar_dict("2024-07-07", 18, 1.1048, 1.1050, 1.1045, 1.1048),
            # Mon 03:00 NY Long breakout (> 1.1050) -> fills Mon 04:00
            _bar_dict("2024-07-08", 3, 1.1048, 1.1065, 1.1045, 1.1060),
            # Mon 04:00 fills Long ~1.1062, rallies cleanly
            _bar_dict("2024-07-08", 4, 1.1060, 1.1090, 1.1055, 1.1085),
            _bar_dict("2024-07-08", 9, 1.1085, 1.1100, 1.1080, 1.1090),
            _bar_dict("2024-07-08", 14, 1.1090, 1.1095, 1.1070, 1.1080),
            # Tue QT day: commits Mon (low=1.1045); trail_2d_hl still sees Fri low=1.0950
            _bar_dict("2024-07-09", 0, 1.1080, 1.1110, 1.1075, 1.1100),
            _bar_dict("2024-07-09", 4, 1.1100, 1.1120, 1.1090, 1.1110),
            _bar_dict("2024-07-09", 9, 1.1110, 1.1125, 1.1095, 1.1115),
            _bar_dict("2024-07-09", 14, 1.1115, 1.1120, 1.1100, 1.1110),
            # Wed QT day: commits Tue (low=1.1075) -> trail_2d_hl = min(1.1045, 1.1075) - 0.05*atr (~1.1040)!
            _bar_dict("2024-07-10", 0, 1.1110, 1.1115, 1.1090, 1.1100),
            # Next bar drops through trailed SL cleanly (next-bar-only causal exit!)
            _bar_dict("2024-07-10", 4, 1.1100, 1.1105, 1.1020, 1.1030),
        ]
    )
    df_1x = pd.DataFrame(sim_rows)
    cost_1x = CostConfig(
        spread_ny_am=0.0002,
        spread_ny_open=0.0003,
        spread_ny_pm=0.0002,
        commission_rt_pts=0.0001,
        slippage_per_side_pts=0.0001,
        stress_multiplier=1.0,
        spread_london=0.0002,
        swap_bps_per_night=0.8,
    )
    swing_cfg = QtFxSwingConfig(lookback_days=5, exit_mode="trail_2d_hl", trail_buf_atr=0.05)
    res_1x = run_qt_fx_swing_backtest(df_1x, swing_cfg, cost_1x)
    res_5x = run_qt_fx_swing_backtest(
        _scale_bars_df(df_1x, 5.0),
        swing_cfg,
        _scale_cost_cfg(cost_1x, 5.0),
    )

    assert len(res_1x.trades) == 1
    assert len(res_5x.trades) == 1
    t1, t5 = res_1x.trades[0], res_5x.trades[0]
    assert t1.exit_reason == "SL"
    assert t1.exit_ts_ms == _ny_ts_ms("2024-07-10", 4)
    assert t5.side == t1.side
    assert t5.exit_reason == t1.exit_reason
    assert t5.entry_ts_ms == t1.entry_ts_ms
    assert t5.exit_ts_ms == t1.exit_ts_ms
    assert t5.entry_price == pytest.approx(5.0 * t1.entry_price, rel=1e-12)
    assert t5.exit_price == pytest.approx(5.0 * t1.exit_price, rel=1e-12)
    assert t5.sl_points == pytest.approx(5.0 * t1.sl_points, rel=1e-12)
    assert t5.costs_pts == pytest.approx(5.0 * t1.costs_pts, rel=1e-12)
    assert t5.pnl_usd == pytest.approx(t1.pnl_usd, rel=1e-12)
    assert t5.realized_r == pytest.approx(t1.realized_r, rel=1e-12)
    pd.testing.assert_series_equal(res_5x.daily_returns, res_1x.daily_returns, rtol=1e-12, atol=1e-15)
    pd.testing.assert_series_equal(res_5x.equity_curve, res_1x.equity_curve, rtol=1e-12, atol=1e-12)


def test_qt_fx_swing_weekend_flat_and_overnight_swap() -> None:
    """Verify weekend_flat=True flattens Fri 15:00 NY and deducts exact overnight swap."""
    rows = _warmup_14_days(base=1.1000, half_range=0.0050, end_date="2024-07-10") + [
        # Thu 2024-07-11 03:00 NY Long breakout -> fills Thu 04:00 NY at 1.1060
        _bar_dict("2024-07-11", 3, 1.1048, 1.1065, 1.1045, 1.1060),
        _bar_dict("2024-07-11", 4, 1.1060, 1.1075, 1.1055, 1.1070),
        _bar_dict("2024-07-11", 9, 1.1070, 1.1080, 1.1065, 1.1075),
        _bar_dict("2024-07-11", 14, 1.1075, 1.1085, 1.1070, 1.1080),
        # Fri 2024-07-12 (1 night held)
        _bar_dict("2024-07-12", 4, 1.1080, 1.1090, 1.1075, 1.1085),
        _bar_dict("2024-07-12", 14, 1.1085, 1.1095, 1.1080, 1.1090),
        _bar_dict("2024-07-12", 15, 1.1100, 1.1105, 1.1095, 1.1102),
        # Mon 2024-07-15 (only reached when weekend_flat=False)
        _bar_dict("2024-07-15", 4, 1.1110, 1.1115, 1.1105, 1.1112),
    ]
    df = pd.DataFrame(rows)
    cost_cfg = _zero_cost_cfg(swap_bps_per_night=0.8)

    res_flat = run_qt_fx_swing_backtest(
        df,
        QtFxSwingConfig(lookback_days=5, exit_mode="trail_2d_hl", weekend_flat=True, base_risk_pct=0.25),
        cost_cfg,
        starting_balance=100_000.0,
    )
    assert len(res_flat.trades) == 1
    tf = res_flat.trades[0]
    assert tf.exit_reason == "EOD_FLAT"
    assert tf.exit_ts_ms == _ny_ts_ms("2024-07-12", 15)
    assert tf.entry_price == pytest.approx(1.1060)
    assert tf.exit_price == pytest.approx(1.1100)
    expected_swap_1n = 1.1060 * (0.8 / 10_000.0) * 1.0
    assert tf.costs_pts == pytest.approx(expected_swap_1n)
    units = 250.0 / (0.75 * 0.0100)
    assert tf.pnl_usd == pytest.approx(((1.1100 - 1.1060) - expected_swap_1n) * units)

    res_hold = run_qt_fx_swing_backtest(
        df,
        QtFxSwingConfig(lookback_days=5, exit_mode="trail_2d_hl", weekend_flat=False, base_risk_pct=0.25),
        cost_cfg,
        starting_balance=100_000.0,
    )
    assert len(res_hold.trades) == 1
    th = res_hold.trades[0]
    assert th.exit_ts_ms == _ny_ts_ms("2024-07-15", 4)
    nights = qt_day_id_from_ts_ms(th.exit_ts_ms) - qt_day_id_from_ts_ms(th.entry_ts_ms)
    assert nights == 4
    expected_swap_4n = 1.1060 * (0.8 / 10_000.0) * float(nights)
    assert th.costs_pts == pytest.approx(expected_swap_4n)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"lookback_days": 0},
        {"lookback_days": True},
        {"open_filter": "bad"},
        {"exit_mode": "bad"},
        {"entry_session_filter": "bad"},
        {"min_completed_day_bars": 0},
        {"min_completed_day_bars": False},
        {"max_trades_per_day": 0},
        {"max_trades_per_day": True},
        {"macro_blackout_mode": "bad"},
        {"sl_atr_mult": 0.0},
        {"sl_atr_mult": float("nan")},
        {"max_chase_atr": -0.1},
        {"trail_atr_mult": float("inf")},
        {"base_risk_pct": 0.0},
        {"trail_buf_atr": -0.01},
        {"trail_buf_atr": float("nan")},
        {"target_rr_override": 0.0},
        {"target_rr_override": float("inf")},
    ],
)
def test_qt_fx_swing_config_validation(kwargs: dict[str, object]) -> None:
    """Reject invalid QtFxSwingConfig values eagerly."""
    with pytest.raises(ValueError):
        QtFxSwingStrategy(QtFxSwingConfig(**kwargs))  # type: ignore[arg-type]
