"""TDD unit and causality tests for NonUsCashOpenStrategy (Task 3)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, NonUsCashOpenConfig, cost_config_for_symbol
from quant_lab.engine.local_sessions import (
    LOCAL_SESSION_SPECS,
    LocalSymbol,
    get_eu_cet_offset,
    get_jst_offset,
    get_uk_gmt_offset,
    make_local_clock_fn,
)
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.nonus_cash_open import (
    NonUsCashOpenStrategy,
    run_nonus_cash_open_backtest,
)


def _local_offset(symbol: LocalSymbol, ts_sec: int) -> int:
    if symbol == "STOXX50":
        return get_eu_cet_offset(ts_sec)
    if symbol == "FTSE100":
        return get_uk_gmt_offset(ts_sec)
    if symbol == "NK225":
        return get_jst_offset(ts_sec)
    raise ValueError(symbol)


def _local_ts_ms(symbol: LocalSymbol, local_date: str, hour: int, minute: int) -> int:
    """Convert exchange-local wall-clock date/time to UTC epoch ms."""
    y, m, d = (int(part) for part in local_date.split("-"))
    naive_sec = int(datetime(y, m, d, hour, minute, tzinfo=timezone.utc).timestamp())
    approx_offset = _local_offset(symbol, naive_sec)
    utc_sec = naive_sec - approx_offset * 3600
    true_offset = _local_offset(symbol, utc_sec)
    return (naive_sec - true_offset * 3600) * 1000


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
    symbol: LocalSymbol,
    local_date: str,
    hour: int,
    minute: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float = 100.0,
) -> dict[str, int | float]:
    return {
        "ts_ms": _local_ts_ms(symbol, local_date, hour, minute),
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def _prior_local_day_bars(
    symbol: LocalSymbol,
    local_date: str,
    *,
    base: float = 4000.0,
    daily_range: float = 100.0,
    pdc: float | None = None,
) -> list[dict[str, int | float]]:
    """Build a prior completed local day (>= 4 bars) with exact range and pre-flat PDC."""
    spec = LOCAL_SESSION_SPECS[symbol]
    half = 0.5 * daily_range
    end_close = base if pdc is None else pdc
    open_h, open_m = divmod(spec.cash_open_min, 60)
    pre_flat_min = spec.eod_flat_min - 15
    pf_h, pf_m = divmod(pre_flat_min, 60)
    return [
        _bar_dict(symbol, local_date, open_h, open_m, base, base + half, base - half, base),
        _bar_dict(symbol, local_date, open_h, open_m + 15, base, base + 5.0, base - 5.0, base),
        _bar_dict(symbol, local_date, open_h, open_m + 30, base, base + 5.0, base - 5.0, base),
        _bar_dict(symbol, local_date, pf_h, pf_m, base, base + 5.0, base - 5.0, end_close),
    ]


def _intraday_grid(
    symbol: LocalSymbol,
    local_date: str,
    start_hm: tuple[int, int],
    end_hm: tuple[int, int],
    price: float,
    overrides: dict[tuple[int, int], tuple[float, float, float, float]] | None = None,
) -> list[dict[str, int | float]]:
    """Build contiguous 15-minute local bars from start_hm through end_hm inclusive."""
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
        rows.append(_bar_dict(symbol, local_date, key[0], key[1], o, h, l, c))
        cur += timedelta(minutes=15)
    return rows


def _feed_bars(
    strategy: NonUsCashOpenStrategy,
    rows: list[dict[str, int | float]],
    *,
    spread_pts: float = 0.0,
    has_open_position: bool = False,
    daily_halted: bool = False,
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
        ev = strategy.on_bar(
            bar,
            spread_pts,
            has_open_position=has_open_position,
            daily_halted=daily_halted,
        )
        if ev is not None:
            events.append((row, ev))
    return events


def test_config_validation() -> None:
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="NAS100"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", box_bars=3))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", sl_anchor="invalid"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", filter_mode="with_tdo"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", exit_mode="rr_1_5"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", min_box_atr=-0.01))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", min_box_atr=0.3, max_box_atr=0.2))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", sl_buffer_atr=-0.1))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", min_sl_atr=0.4, max_sl_atr=0.2))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", max_trades_per_day=0))
    with pytest.raises(ValueError):
        NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", min_completed_day_bars=0))


@pytest.mark.parametrize(
    ("symbol", "local_date", "open_hm", "bar2_hm", "bar3_hm"),
    [
        ("STOXX50", "2023-01-17", (9, 0), (9, 15), (9, 30)),   # winter CET (+1)
        ("STOXX50", "2023-07-17", (9, 0), (9, 15), (9, 30)),   # summer CEST (+2)
        ("FTSE100", "2023-01-17", (8, 0), (8, 15), (8, 30)),   # winter GMT (0)
        ("FTSE100", "2023-07-17", (8, 0), (8, 15), (8, 30)),   # summer BST (+1)
        ("NK225", "2023-01-17", (9, 0), (9, 15), (9, 30)),     # JST (+9)
    ],
)
def test_box_bars_1_vs_2_builds_strictly_on_local_cash_open(
    symbol: LocalSymbol,
    local_date: str,
    open_hm: tuple[int, int],
    bar2_hm: tuple[int, int],
    bar3_hm: tuple[int, int],
) -> None:
    prior_date = "2023-01-16" if local_date.startswith("2023-01") else "2023-07-16"
    base = 4000.0
    # Prior ATR = 100.0. Pre-open bar has wild range (ignored by box).
    pre_h, pre_m = open_hm[0], open_hm[1] - 15
    if pre_m < 0:
        pre_h -= 1
        pre_m += 60

    overrides = {
        (pre_h, pre_m): (base, base + 80.0, base - 80.0, base),
        open_hm: (base, base + 10.0, base - 10.0, base + 2.0),  # box1: [3990, 4010], width=20 (0.20 ATR)
        bar2_hm: (base + 2.0, base + 12.0, base - 10.0, base + 11.0),  # closes > 4010 for box_bars=1
        bar3_hm: (base + 11.0, base + 15.0, base + 10.0, base + 14.0),  # closes > 4012 for box_bars=2
    }
    rows = _prior_local_day_bars(symbol, prior_date, base=base, daily_range=100.0)
    rows += _intraday_grid(symbol, local_date, (pre_h, pre_m), bar3_hm, base, overrides=overrides)

    # box_bars=1: box is [3990, 4010], signal emits on bar2_hm (open_hm + 15m)
    strat1 = NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol=symbol, box_bars=1))
    events1 = _feed_bars(strat1, rows)
    assert len(events1) == 1
    row1, ev1 = events1[0]
    assert isinstance(ev1, SignalEvent)
    assert row1["ts_ms"] == _local_ts_ms(symbol, local_date, bar2_hm[0], bar2_hm[1])
    assert ev1.sl_price == pytest.approx(3990.0 - 0.005 * 100.0)
    assert ev1.htf_reaction_kind == f"{symbol}_BOX_1"

    # box_bars=2: box is [3990, 4012], bar2_hm is part of box, signal emits on bar3_hm (open_hm + 30m)
    strat2 = NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol=symbol, box_bars=2))
    events2 = _feed_bars(strat2, rows)
    assert len(events2) == 1
    row2, ev2 = events2[0]
    assert isinstance(ev2, SignalEvent)
    assert row2["ts_ms"] == _local_ts_ms(symbol, local_date, bar3_hm[0], bar3_hm[1])
    assert ev2.sl_price == pytest.approx(3990.0 - 0.005 * 100.0)
    assert ev2.htf_reaction_kind == f"{symbol}_BOX_2"


def test_nk225_blocks_1115_allows_1100_holds_lunch_and_flattens_1445() -> None:
    base = 30_000.0
    atr = 500.0
    cfg = NonUsCashOpenConfig(
        symbol="NK225",
        box_bars=2,
        exit_mode="time_eod",
        min_box_atr=0.05,
        max_box_atr=0.40,
        min_sl_atr=0.02,
        max_sl_atr=0.50,
    )

    # Case A: breakout at 11:15 JST (entry_end_min = 675, exclusive) -> NO signal
    rows_blocked = _prior_local_day_bars("NK225", "2023-05-15", base=base, daily_range=atr)
    rows_blocked += _intraday_grid(
        "NK225",
        "2023-05-16",
        (9, 0),
        (15, 0),
        base,
        overrides={
            (9, 0): (base, base + 40.0, base - 40.0, base),
            (9, 15): (base, base + 40.0, base - 40.0, base),
            (11, 15): (base, base + 60.0, base - 5.0, base + 55.0),
            (12, 30): (base + 55.0, base + 70.0, base + 40.0, base + 65.0),
        },
    )
    res_blocked = run_nonus_cash_open_backtest(pd.DataFrame(rows_blocked), cfg, _zero_cost_cfg())
    assert len(res_blocked.trades) == 0

    # Case B: breakout on 11:00 JST bar -> executes at 11:15 JST open,
    # holds continuously across 11:30-12:30 JST, and flattens at 14:45 JST.
    rows_allowed = _prior_local_day_bars("NK225", "2023-05-15", base=base, daily_range=atr)
    rows_allowed += _intraday_grid(
        "NK225",
        "2023-05-16",
        (9, 0),
        (15, 0),
        base + 45.0,
        overrides={
            (9, 0): (base, base + 40.0, base - 40.0, base),
            (9, 15): (base, base + 40.0, base - 40.0, base),
            (9, 30): (base, base + 10.0, base - 10.0, base),
            (9, 45): (base, base + 10.0, base - 10.0, base),
            (10, 0): (base, base + 10.0, base - 10.0, base),
            (10, 15): (base, base + 10.0, base - 10.0, base),
            (10, 30): (base, base + 10.0, base - 10.0, base),
            (10, 45): (base, base + 10.0, base - 10.0, base),
            (11, 0): (base, base + 55.0, base - 5.0, base + 50.0),
            # 11:15 executes Long at 30,045; 11:30..12:30 stay safely above SL
            (14, 45): (base + 80.0, base + 85.0, base + 75.0, base + 80.0),
        },
    )
    res_allowed = run_nonus_cash_open_backtest(pd.DataFrame(rows_allowed), cfg, _zero_cost_cfg())
    assert len(res_allowed.trades) == 1
    tr = res_allowed.trades[0]
    assert tr.entry_ts_ms == _local_ts_ms("NK225", "2023-05-16", 11, 15)
    assert tr.exit_ts_ms == _local_ts_ms("NK225", "2023-05-16", 14, 45)
    assert tr.exit_reason == "EOD_FLAT"
    assert tr.exit_price == pytest.approx(base + 80.0)


def test_ftse100_half_day_flattens_at_1215_gmt() -> None:
    base = 7400.0
    atr = 100.0
    cfg = NonUsCashOpenConfig(
        symbol="FTSE100",
        box_bars=2,
        exit_mode="time_eod",
    )
    rows = _prior_local_day_bars("FTSE100", "2021-12-23", base=base, daily_range=atr)
    rows += _intraday_grid(
        "FTSE100",
        "2021-12-24",  # LSE_HALF_DAYS
        (8, 0),
        (13, 0),
        base + 15.0,
        overrides={
            (8, 0): (base, base + 10.0, base - 10.0, base),
            (8, 15): (base, base + 10.0, base - 10.0, base),
            (8, 30): (base, base + 20.0, base - 2.0, base + 18.0),
            (12, 15): (base + 30.0, base + 35.0, base + 25.0, base + 30.0),
        },
    )
    res = run_nonus_cash_open_backtest(pd.DataFrame(rows), cfg, _zero_cost_cfg())
    assert len(res.trades) == 1
    tr = res.trades[0]
    assert tr.entry_ts_ms == _local_ts_ms("FTSE100", "2021-12-24", 8, 45)
    assert tr.exit_ts_ms == _local_ts_ms("FTSE100", "2021-12-24", 12, 15)
    assert tr.exit_reason == "EOD_FLAT"
    assert tr.exit_price == pytest.approx(base + 30.0)


@pytest.mark.parametrize("filter_mode", ["with_ldo", "with_prev_close"])
def test_one_shot_consumption_when_first_breakout_blocked_by_filter(
    filter_mode: str,
) -> None:
    # Build prior day with PDC = 4050.0 and ATR = 100.0.
    # On signal day: 00:00 LDO = 4050.0 (so both LDO and PDC = 4050.0).
    # Box at 09:00-09:15 CET is [3990, 4010] (width=20 = 0.20 ATR).
    # Bar 1 at 09:30 CET closes at 4020 (> 4010 box_high, but <= 4050 LDO/PDC) -> blocked!
    # Bar 2 at 09:45 CET closes at 4060 (> 4010 AND > 4050) -> MUST emit NO signal (consumed)!
    # Bar 3 at 10:00 CET closes at 3980 (< 3990 box_low AND < 4050) -> Short is NOT consumed -> emits Short!
    base = 4000.0
    rows = _prior_local_day_bars("STOXX50", "2023-01-16", base=base, daily_range=100.0, pdc=4050.0)
    rows += [
        _bar_dict("STOXX50", "2023-01-17", 0, 0, 4050.0, 4055.0, 4045.0, 4045.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 0, 4000.0, 4010.0, 3990.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 15, 4000.0, 4010.0, 3990.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 30, 4000.0, 4025.0, 3995.0, 4020.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 45, 4020.0, 4065.0, 4015.0, 4060.0),
        _bar_dict("STOXX50", "2023-01-17", 10, 0, 3995.0, 4000.0, 3975.0, 3980.0),
    ]
    cfg = NonUsCashOpenConfig(
        symbol="STOXX50",
        box_bars=2,
        filter_mode=filter_mode,  # type: ignore[arg-type]
        max_trades_per_day=2,
        max_sl_atr=0.50,
    )
    strat = NonUsCashOpenStrategy(cfg)
    events = _feed_bars(strat, rows)
    assert len(events) == 2

    row_skip, ev_skip = events[0]
    assert row_skip["ts_ms"] == _local_ts_ms("STOXX50", "2023-01-17", 9, 30)
    assert isinstance(ev_skip, SkippedEvent)
    assert ev_skip.side == "Long"
    assert ev_skip.reason == "TDO_MISALIGNED"

    # Second Long breakout at 09:45 CET emitted NOTHING; Short at 10:00 CET succeeded
    row_short, ev_short = events[1]
    assert row_short["ts_ms"] == _local_ts_ms("STOXX50", "2023-01-17", 10, 0)
    assert isinstance(ev_short, SignalEvent)
    assert ev_short.side == "Short"


def test_one_shot_consumption_across_other_rejections_and_box_sl_modes() -> None:
    base = 4000.0
    rows = _prior_local_day_bars("STOXX50", "2023-01-16", base=base, daily_range=100.0)
    rows += [
        _bar_dict("STOXX50", "2023-01-17", 9, 0, 4000.0, 4010.0, 3990.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 15, 4000.0, 4010.0, 3990.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 30, 4000.0, 4018.0, 3998.0, 4015.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 45, 4015.0, 4020.0, 4012.0, 4016.0),
    ]

    # When has_open_position=True on bar 09:30, Long is consumed -> 09:45 emits None even if flat
    strat_pos = NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", box_bars=2))
    for i, row in enumerate(rows):
        bar = Bar(
            ts_ms=int(row["ts_ms"]),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
        )
        ev = strat_pos.on_bar(bar, 0.0, has_open_position=(i == 6))
        if i == 6:
            assert isinstance(ev, SkippedEvent)
            assert ev.reason == "BREAKOUT_CONSUMED"
        elif i == 7:
            assert ev is None

    # Check box_mid SL anchor and rr_3_0 TP
    strat_mid = NonUsCashOpenStrategy(
        NonUsCashOpenConfig(
            symbol="STOXX50",
            box_bars=2,
            sl_anchor="box_mid",
            exit_mode="rr_3_0",
            sl_buffer_atr=0.01,
        )
    )
    events = _feed_bars(strat_mid, rows, spread_pts=2.0)
    assert len(events) == 1
    _, sig = events[0]
    assert isinstance(sig, SignalEvent)
    assert sig.expected_entry_price == pytest.approx(4015.0 + 1.0)
    assert sig.sl_price == pytest.approx(4000.0 - 0.01 * 100.0)
    assert sig.sl_points == pytest.approx(17.0)
    assert sig.target_rr == pytest.approx(3.0)
    assert sig.tp_price == pytest.approx(4016.0 + 3.0 * 17.0)
    assert sig.target_kind == "RR_3_0"

    # Box out-of-range skip
    rows_wide_box = _prior_local_day_bars("STOXX50", "2023-01-16", base=base, daily_range=100.0)
    rows_wide_box += [
        _bar_dict("STOXX50", "2023-01-17", 9, 0, 4000.0, 4030.0, 3970.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 15, 4000.0, 4030.0, 3970.0, 4000.0),
        _bar_dict("STOXX50", "2023-01-17", 9, 30, 4000.0, 4040.0, 3995.0, 4035.0),
    ]
    strat_wide = NonUsCashOpenStrategy(NonUsCashOpenConfig(symbol="STOXX50", max_box_atr=0.35))
    ev_wide = _feed_bars(strat_wide, rows_wide_box)
    assert len(ev_wide) == 1
    assert isinstance(ev_wide[0][1], SkippedEvent)
    assert ev_wide[0][1].reason == "BOX_OUT_OF_RANGE"


def _build_multi_day_trending_bars(
    symbol: LocalSymbol = "STOXX50",
    *,
    scale: float = 1.0,
) -> pd.DataFrame:
    dates = ["2023-01-16", "2023-01-17", "2023-01-18", "2023-01-19"]
    base = 4000.0 * scale
    atr = 100.0 * scale
    rows: list[dict[str, int | float]] = _prior_local_day_bars(
        symbol, dates[0], base=base, daily_range=atr, pdc=base
    )
    for idx, d_str in enumerate(dates[1:]):
        box_half = 10.0 * scale
        sign = 1.0 if idx % 2 == 0 else -1.0
        overrides: dict[tuple[int, int], tuple[float, float, float, float]] = {
            (9, 0): (base, base + box_half, base - box_half, base),
            (9, 15): (base, base + box_half, base - box_half, base),
            (9, 30): (
                base,
                base + (15.0 * scale if sign > 0 else 5.0 * scale),
                base - (5.0 * scale if sign > 0 else 15.0 * scale),
                base + sign * 14.0 * scale,
            ),
        }
        day_rows = _intraday_grid(symbol, d_str, (9, 0), (17, 15), base, overrides=overrides)
        # Trend cleanly from 09:45 CET without hitting SL, hitting 2R TP at 10:00 CET
        for r in day_rows:
            ts = int(r["ts_ms"])
            if ts == _local_ts_ms(symbol, d_str, 9, 45):
                entry_open = base + sign * 14.0 * scale
                bar_close = base + sign * 25.0 * scale
                r["open"] = entry_open
                r["high"] = max(entry_open, bar_close) + (2.0 * scale if sign > 0 else 0.0)
                r["low"] = min(entry_open, bar_close) - (2.0 * scale if sign < 0 else 0.0)
                r["close"] = bar_close
            elif ts >= _local_ts_ms(symbol, d_str, 10, 0):
                target = base + sign * 90.0 * scale
                r["open"] = base + sign * 25.0 * scale
                r["high"] = max(float(r["open"]), target) + 5.0 * scale
                r["low"] = min(float(r["open"]), target) - 5.0 * scale
                r["close"] = target
        rows.extend(day_rows)
    return pd.DataFrame(rows)


def test_10x_price_scaling_invariance() -> None:
    cfg = NonUsCashOpenConfig(symbol="STOXX50", box_bars=2, exit_mode="rr_2_0")
    cost_1x = cost_config_for_symbol("STOXX50", stress_multiplier=1.0)
    cost_10x = CostConfig(
        spread_ny_am=cost_1x.spread_ny_am * 10.0,
        spread_ny_open=cost_1x.spread_ny_open * 10.0,
        spread_ny_pm=cost_1x.spread_ny_pm * 10.0,
        commission_rt_pts=cost_1x.commission_rt_pts * 10.0,
        slippage_per_side_pts=cost_1x.slippage_per_side_pts * 10.0,
        stress_multiplier=cost_1x.stress_multiplier,
        spread_london=(cost_1x.spread_london * 10.0 if cost_1x.spread_london is not None else None),
    )

    df_1x = _build_multi_day_trending_bars("STOXX50", scale=1.0)
    df_10x = _build_multi_day_trending_bars("STOXX50", scale=10.0)

    res_1x = run_nonus_cash_open_backtest(df_1x, cfg, cost_1x)
    res_10x = run_nonus_cash_open_backtest(df_10x, cfg, cost_10x)

    assert len(res_1x.trades) == 3
    assert len(res_10x.trades) == len(res_1x.trades)
    for t1, t10 in zip(res_1x.trades, res_10x.trades):
        assert t1.side == t10.side
        assert t1.exit_reason == t10.exit_reason
        assert t1.entry_ts_ms == t10.entry_ts_ms
        assert t1.exit_ts_ms == t10.exit_ts_ms
        assert t10.realized_r == pytest.approx(t1.realized_r, abs=1e-9)
        assert t10.pnl_usd == pytest.approx(t1.pnl_usd, abs=1e-6)


def test_2x_cost_stress_strictly_lowers_net_pnl_without_double_multiplication() -> None:
    cfg = NonUsCashOpenConfig(symbol="STOXX50", box_bars=2, exit_mode="rr_2_0")
    df = _build_multi_day_trending_bars("STOXX50", scale=1.0)
    cost_1x = cost_config_for_symbol("STOXX50", stress_multiplier=1.0)
    cost_2x = cost_config_for_symbol("STOXX50", stress_multiplier=2.0)

    res_1x = run_nonus_cash_open_backtest(df, cfg, cost_1x)
    res_2x = run_nonus_cash_open_backtest(df, cfg, cost_2x)

    assert len(res_1x.trades) == 3
    assert len(res_2x.trades) == 3
    assert float(res_2x.stats["net_pnl"]) < float(res_1x.stats["net_pnl"])

    # Verify single (not double) multiplication of stress_multiplier on spread at 09:45 CET:
    # 09:45 CET is outside [09:00, 09:30) open spread window -> spread_ny_am = 1.5 pts (1x) vs 3.0 pts (2x).
    # Entry at 09:45 bar open (4014.0) adds 0.5 * spread + slippage_per_side (0.5 at 1x, 1.0 at 2x):
    # Long 1x entry = 4014 + 0.75 + 0.5 = 4015.25; Long 2x entry = 4014 + 1.50 + 1.0 = 4016.50.
    t1 = res_1x.trades[0]
    t2 = res_2x.trades[0]
    assert t1.side == "Long"
    assert t1.entry_price == pytest.approx(4015.25)
    assert t2.entry_price == pytest.approx(4016.50)


@pytest.mark.parametrize(
    ("symbol", "dates"),
    [
        ("STOXX50", ["2023-01-16", "2023-01-17", "2023-01-18"]),
        ("FTSE100", ["2021-12-23", "2021-12-24", "2021-12-27"]),
        ("NK225", ["2023-05-15", "2023-05-16", "2023-05-17"]),
    ],
)
def test_zero_overnight_holds_across_all_symbols(
    symbol: LocalSymbol,
    dates: list[str],
) -> None:
    spec = LOCAL_SESSION_SPECS[symbol]
    clock_fn = make_local_clock_fn(spec)
    cfg = NonUsCashOpenConfig(symbol=symbol, box_bars=2, exit_mode="time_eod")
    cost_cfg = cost_config_for_symbol(symbol, stress_multiplier=1.0)

    base = 5000.0
    rows = _prior_local_day_bars(symbol, dates[0], base=base, daily_range=100.0)
    open_h, open_m = divmod(spec.cash_open_min, 60)
    entry_h, entry_m = divmod(spec.cash_open_min + 30, 60)
    flat_h, flat_m = divmod(spec.eod_flat_min, 60)
    if symbol == "FTSE100":
        end_hm = (16, 15)
    elif symbol == "STOXX50":
        end_hm = (17, 15)
    else:
        end_hm = (15, 0)

    for d_str in dates[1:]:
        overrides = {
            (open_h, open_m): (base, base + 10.0, base - 10.0, base),
            (open_h, open_m + 15): (base, base + 10.0, base - 10.0, base),
            (entry_h, entry_m): (base, base + 20.0, base - 5.0, base + 15.0),
        }
        day_rows = _intraday_grid(symbol, d_str, (open_h, open_m), end_hm, base + 15.0, overrides=overrides)
        rows.extend(day_rows)

    res = run_nonus_cash_open_backtest(pd.DataFrame(rows), cfg, cost_cfg)
    assert len(res.trades) >= 1
    for tr in res.trades:
        entry_day = clock_fn(tr.entry_ts_ms)[0]
        exit_day = clock_fn(tr.exit_ts_ms)[0]
        assert entry_day == exit_day
        assert tr.qt_day_id == entry_day
