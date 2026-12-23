"""Comprehensive TDD test suite for Sleeve B: QT-TDO-MR (session-sweep CISD reclaim)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, QtTdoMrConfig
from quant_lab.engine.macro_calendar import count_news_window_violations
from quant_lab.engine.sessions import get_us_eastern_offset
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.qt_tdo_mr import QtTdoMrStrategy, run_qt_tdo_mr_backtest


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
        o, h, l, c = overrides.get(key, (price, price, price, price))
        rows.append(_bar_dict(ny_date, key[0], key[1], o, h, l, c))
        cur += timedelta(minutes=15)
    return rows


def _feed_bars(
    strategy: QtTdoMrStrategy,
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


def test_qt_tdo_mr_one_bar_reclaim_and_strict_tdo_or_rr_target() -> None:
    """Verify 1-bar reclaim, immediate consumption, TDO cap, unconsumed fallback, and skips."""
    # Part A: TDO in profit direction with tdo_rr > 2.5 -> targets TDO capped at 2.5R.
    # Prior day range = 100.0 -> daily_atr14 = 100.0, PDH = 20050, PDL = 19950, sl_buf = 0.5.
    # ASIA (2024-07-07 18:00): ASIA_H = 20010, ASIA_L = 19955.
    # 00:00 open sets TDO = 19960.
    # 09:00 bar sweeps ASIA_H (20015 > 20010), closes 20005 < 20010 & < open 20008.
    # sl_price = 20015.5, sl_points = 10.5, tdo_rr = 45/10.5 = 4.2857 -> capped at 2.5R.
    rows_tdo_cap = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_010.0, 19_955.0, 19_980.0),
        _bar_dict("2024-07-08", 0, 0, 19_960.0, 19_962.0, 19_958.0, 19_960.0),
        _bar_dict("2024-07-08", 2, 0, 19_980.0, 19_985.0, 19_975.0, 19_980.0),
        _bar_dict("2024-07-08", 6, 0, 19_980.0, 19_985.0, 19_975.0, 19_980.0),
        _bar_dict("2024-07-08", 9, 0, 20_008.0, 20_015.0, 20_002.0, 20_005.0),
        # Second raid of already-consumed ASIA_H must NOT trigger.
        _bar_dict("2024-07-08", 9, 15, 20_008.0, 20_014.0, 20_004.0, 20_005.0),
    ]
    strat_a = QtTdoMrStrategy(
        QtTdoMrConfig(
            reclaim_window=1,
            tdo_filter="none",
            target_mode="tdo_or_rr",
            session_scope="ny_only",
            min_rr=1.5,
            max_tp_rr=2.5,
            max_trades_per_day=2,
        )
    )
    evs_a = _feed_bars(strat_a, rows_tdo_cap)
    assert len(evs_a) == 1
    sig_row, sig_a = evs_a[0]
    assert isinstance(sig_a, SignalEvent)
    assert _ny_hm_from_ms(int(sig_row["ts_ms"])) == ("2024-07-08", 9, 0)
    assert sig_a.side == "Short"
    assert sig_a.session_block == "NY_AM"
    assert sig_a.expected_entry_price == pytest.approx(20_005.0)
    assert sig_a.sl_price == pytest.approx(20_015.5)
    assert sig_a.sl_points == pytest.approx(10.5)
    assert sig_a.target_rr == pytest.approx(2.5)
    assert sig_a.tp_price == pytest.approx(20_005.0 - 2.5 * 10.5)
    assert sig_a.target_kind == "TDO"
    assert sig_a.htf_reaction_kind == "ASIA_H_RECLAIM_1B"

    # Part B: TDO < 1.5R -> skips consumed ASIA_L (1.81R), ignores NY_Q1_L (1.43R),
    # picks nearest unconsumed qualifying opposing level LONDON_L (2.0R) over PDL (5.24R).
    rows_fallback = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_010.0, 19_986.0, 19_995.0),
        _bar_dict("2024-07-08", 0, 0, 19_995.0, 19_996.0, 19_994.0, 19_995.0),
        # London sweeps down to 19984 -> consumes ASIA_L (19986), publishes LONDON_L = 19984.
        _bar_dict("2024-07-08", 2, 0, 19_995.0, 19_996.0, 19_984.0, 19_995.0),
        # NY_Q1 low = 19990 (1.43R from 20005, < 1.5R).
        _bar_dict("2024-07-08", 6, 0, 19_992.0, 19_995.0, 19_990.0, 19_992.0),
        _bar_dict("2024-07-08", 9, 0, 20_008.0, 20_015.0, 20_002.0, 20_005.0),
    ]
    strat_b = QtTdoMrStrategy(
        QtTdoMrConfig(
            reclaim_window=1,
            target_mode="tdo_or_rr",
            session_scope="ny_only",
            min_rr=1.5,
            max_tp_rr=2.5,
        )
    )
    evs_b = _feed_bars(strat_b, rows_fallback)
    assert len(evs_b) == 1
    sig_b = evs_b[0][1]
    assert isinstance(sig_b, SignalEvent)
    assert sig_b.side == "Short"
    assert sig_b.target_kind == "LONDON_L"
    assert sig_b.target_rr == pytest.approx(2.0)
    assert sig_b.tp_price == pytest.approx(19_984.0)

    # Part C: All opposing LOW levels consumed and TDO < 1.5R -> strict skip RR_BELOW_MIN, 0 trades.
    rows_rr_skip = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_010.0, 19_975.0, 19_995.0),
        _bar_dict("2024-07-08", 0, 0, 19_995.0, 19_996.0, 19_994.0, 19_995.0),
        # Consumes ASIA_L (19975) & PDL (19950), sets LONDON_L = 19948.
        _bar_dict("2024-07-08", 2, 0, 19_995.0, 19_996.0, 19_948.0, 19_995.0),
        # Consumes LONDON_L (19948), sets NY_Q1_L = 19947.
        _bar_dict("2024-07-08", 6, 0, 19_995.0, 19_996.0, 19_947.0, 19_995.0),
        # Consumes NY_Q1_L (19947) before NY AM window.
        _bar_dict("2024-07-08", 7, 30, 19_995.0, 19_996.0, 19_946.0, 19_995.0),
        _bar_dict("2024-07-08", 9, 0, 20_008.0, 20_015.0, 20_002.0, 20_005.0),
        _bar_dict("2024-07-08", 9, 15, 20_005.0, 20_006.0, 19_990.0, 19_992.0),
    ]
    strat_c = QtTdoMrStrategy(
        QtTdoMrConfig(reclaim_window=1, target_mode="tdo_or_rr", session_scope="ny_only")
    )
    evs_c = _feed_bars(strat_c, rows_rr_skip)
    assert len(evs_c) == 1
    skip_c = evs_c[0][1]
    assert isinstance(skip_c, SkippedEvent)
    assert skip_c.reason == "RR_BELOW_MIN"
    assert skip_c.best_rr == pytest.approx(10.0 / 10.5)
    assert strat_c.stats()["skipped_rr_below_min"] == 1

    res_c = run_qt_tdo_mr_backtest(
        pd.DataFrame(rows_rr_skip),
        QtTdoMrConfig(reclaim_window=1, target_mode="tdo_or_rr", session_scope="ny_only"),
        _zero_cost_cfg(),
    )
    assert len(res_c.trades) == 0

    # Part D: TDO on wrong side and all opposing LOW levels consumed -> NO_HTF_TARGET.
    rows_no_target = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_015.0, 19_975.0, 20_010.0),
        _bar_dict("2024-07-08", 0, 0, 20_012.0, 20_013.0, 20_011.0, 20_012.0),
        _bar_dict("2024-07-08", 2, 0, 20_000.0, 20_005.0, 19_948.0, 20_000.0),
        _bar_dict("2024-07-08", 6, 0, 20_000.0, 20_005.0, 19_947.0, 20_000.0),
        _bar_dict("2024-07-08", 7, 30, 20_000.0, 20_005.0, 19_946.0, 20_000.0),
        _bar_dict("2024-07-08", 9, 0, 20_013.0, 20_020.0, 20_008.0, 20_010.0),
    ]
    strat_d = QtTdoMrStrategy(
        QtTdoMrConfig(reclaim_window=1, target_mode="tdo_or_rr", session_scope="ny_only")
    )
    evs_d = _feed_bars(strat_d, rows_no_target)
    assert len(evs_d) == 1
    skip_d = evs_d[0][1]
    assert isinstance(skip_d, SkippedEvent)
    assert skip_d.reason == "NO_HTF_TARGET"
    assert skip_d.best_rr is None
    assert strat_d.stats()["skipped_no_htf_target"] == 1


def test_qt_tdo_mr_two_bar_cisd_single_attempt_consumption() -> None:
    """Verify 2-bar CISD reclaim, max sweep extreme SL, single-attempt lock, and 1-bar expiry."""
    # Part A: Valid 2-bar Short CISD reclaim of LONDON_H (20010).
    rows_cisd = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 19_980.0, 19_985.0, 19_975.0, 19_980.0),
        _bar_dict("2024-07-08", 2, 0, 19_995.0, 20_010.0, 19_990.0, 20_000.0),
        _bar_dict("2024-07-08", 6, 0, 20_000.0, 20_005.0, 19_995.0, 20_000.0),
        # t-1 (09:30): sweeps LONDON_H (20010), closes above at 20012 -> consumes & arms pending.
        _bar_dict("2024-07-08", 9, 30, 20_007.0, 20_014.0, 20_006.0, 20_012.0),
        # t (09:45): closes below both 20010 and t-1.open (20007) -> triggers Short CISD.
        _bar_dict("2024-07-08", 9, 45, 20_012.0, 20_016.0, 20_003.0, 20_005.0),
        # t+1 (10:00): second raid of LONDON_H must NOT trigger again.
        _bar_dict("2024-07-08", 10, 0, 20_005.0, 20_015.0, 20_003.0, 20_004.0),
    ]
    strat_a = QtTdoMrStrategy(
        QtTdoMrConfig(
            reclaim_window=2,
            target_mode="rr_1_5",
            session_scope="ny_only",
            max_trades_per_day=2,
        )
    )
    evs_a = _feed_bars(strat_a, rows_cisd)
    assert len(evs_a) == 1
    sig_row, sig_a = evs_a[0]
    assert isinstance(sig_a, SignalEvent)
    assert _ny_hm_from_ms(int(sig_row["ts_ms"])) == ("2024-07-08", 9, 45)
    assert sig_a.side == "Short"
    assert sig_a.sl_price == pytest.approx(20_016.5)  # max(20014, 20016) + 0.005 * 100
    assert sig_a.sl_points == pytest.approx(11.5)
    assert sig_a.tp_price == pytest.approx(20_005.0 - 1.5 * 11.5)
    assert sig_a.target_kind == "RR_1_5"
    assert sig_a.htf_reaction_kind == "LONDON_H_CISD_2B"

    # Part B: If bar t fails to close below t-1.open, pending CISD expires and bar t+1 cannot trigger.
    rows_expire = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 19_980.0, 19_985.0, 19_975.0, 19_980.0),
        _bar_dict("2024-07-08", 2, 0, 19_995.0, 20_010.0, 19_990.0, 20_000.0),
        _bar_dict("2024-07-08", 6, 0, 20_000.0, 20_005.0, 19_995.0, 20_000.0),
        _bar_dict("2024-07-08", 9, 30, 20_007.0, 20_014.0, 20_006.0, 20_012.0),
        # Close 20008 < 20010, but NOT < t-1.open (20007) -> pending slot expires!
        _bar_dict("2024-07-08", 9, 45, 20_012.0, 20_013.0, 20_007.0, 20_008.0),
        # Next bar closes 20002 < 20010 and < 20007, but must NOT trigger.
        _bar_dict("2024-07-08", 10, 0, 20_008.0, 20_009.0, 20_001.0, 20_002.0),
    ]
    strat_b = QtTdoMrStrategy(QtTdoMrConfig(reclaim_window=2, target_mode="rr_1_5"))
    assert _feed_bars(strat_b, rows_expire) == []

    # Part C: Whiplash outside bar sweeping BOTH high and low consumes both levels and
    # evaluates only the closing body direction (bullish body -> Long off lowest swept low).
    rows_whiplash = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_006.0, 19_994.0, 20_000.0),
        _bar_dict("2024-07-08", 2, 0, 20_000.0, 20_004.0, 19_996.0, 20_000.0),
        _bar_dict("2024-07-08", 6, 0, 20_000.0, 20_003.0, 19_997.0, 20_000.0),
        # Outside bar sweeps ASIA_H (20006) AND ASIA_L (19994), bullish close 19999 > open 19997.
        _bar_dict("2024-07-08", 9, 0, 19_997.0, 20_009.0, 19_992.0, 19_999.0),
        # Subsequent Short raid of consumed ASIA_H must NOT fire.
        _bar_dict("2024-07-08", 9, 15, 20_004.0, 20_009.0, 20_000.0, 20_001.0),
    ]
    strat_c = QtTdoMrStrategy(QtTdoMrConfig(reclaim_window=1, target_mode="rr_2_0"))
    evs_c = _feed_bars(strat_c, rows_whiplash)
    assert len(evs_c) == 1
    sig_c = evs_c[0][1]
    assert isinstance(sig_c, SignalEvent)
    assert sig_c.side == "Long"
    assert sig_c.sl_price == pytest.approx(19_991.5)
    assert sig_c.target_rr == pytest.approx(2.0)
    assert sig_c.target_kind == "RR_2_0"


def test_qt_tdo_mr_london_ny_windows_session_cap_and_news_safety() -> None:
    """Verify session_scope caps, discount_premium TDO filter, and CPI/FOMC news safety."""
    # Part A: session_scope='london_ny' permits max 1 London + max 1 NY (AM+PM combined).
    rows_caps = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        # ASIA: high = 20010, low = 19990.
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_010.0, 19_990.0, 20_000.0),
        # 02:00 London: sweep ASIA_H -> Signal #1 (LONDON Short).
        _bar_dict("2024-07-08", 2, 0, 20_008.0, 20_015.0, 20_002.0, 20_005.0),
        # 03:00 London: sweep ASIA_L -> blocked by London cap (DAILY_CAP).
        _bar_dict("2024-07-08", 3, 0, 19_992.0, 19_998.0, 19_985.0, 19_995.0),
        # 06:00 NY_Q1: high = 20020, low = 19995.
        _bar_dict("2024-07-08", 6, 0, 20_005.0, 20_020.0, 19_995.0, 20_005.0),
        # 09:00 NY_AM: sweep NY_Q1_H (20020) -> Signal #2 (NY_AM Short).
        _bar_dict("2024-07-08", 9, 0, 20_018.0, 20_025.0, 20_012.0, 20_015.0),
        # 13:30 NY_PM: sweep NY_Q1_L (19995) -> blocked by NY combined cap (DAILY_CAP).
        _bar_dict("2024-07-08", 13, 30, 19_997.0, 20_003.0, 19_990.0, 20_000.0),
    ]
    strat_ln = QtTdoMrStrategy(
        QtTdoMrConfig(
            session_scope="london_ny",
            target_mode="rr_1_5",
            max_trades_per_day=2,
        )
    )
    evs_ln = _feed_bars(strat_ln, rows_caps)
    assert len(evs_ln) == 4
    assert isinstance(evs_ln[0][1], SignalEvent) and evs_ln[0][1].session_block == "LONDON"
    assert isinstance(evs_ln[1][1], SkippedEvent) and evs_ln[1][1].reason == "DAILY_CAP"
    assert isinstance(evs_ln[2][1], SignalEvent) and evs_ln[2][1].session_block == "NY_AM"
    assert isinstance(evs_ln[3][1], SkippedEvent) and evs_ln[3][1].reason == "DAILY_CAP"
    assert strat_ln.stats()["london_signals"] == 1
    assert strat_ln.stats()["ny_signals"] == 1

    # session_scope='ny_only' emits 0 London signals.
    strat_ny = QtTdoMrStrategy(
        QtTdoMrConfig(
            session_scope="ny_only",
            target_mode="rr_1_5",
            max_trades_per_day=2,
        )
    )
    evs_ny = _feed_bars(strat_ny, rows_caps)
    assert all(
        not (isinstance(ev, SignalEvent) and ev.session_block == "LONDON") for _, ev in evs_ny
    )
    assert strat_ny.stats()["london_signals"] == 0

    # Part B: tdo_filter='discount_premium' checks expected_entry (with half-spread) vs TDO.
    # TDO = 20004.5; bar.close = 20005.0, spread = 2.0 -> Short expected_entry = 20004.0 <= 20004.5
    # => TDO_MISALIGNED even though bar.close > TDO!
    rows_tdo_filter = _prior_day_bars("2024-07-05", base=20_000.0, daily_range=100.0) + [
        _bar_dict("2024-07-07", 18, 0, 20_000.0, 20_010.0, 19_990.0, 20_000.0),
        _bar_dict("2024-07-08", 0, 0, 20_004.5, 20_005.0, 20_004.0, 20_004.5),
        _bar_dict("2024-07-08", 9, 0, 20_008.0, 20_015.0, 20_002.0, 20_005.0),
    ]
    strat_tdo_skip = QtTdoMrStrategy(
        QtTdoMrConfig(tdo_filter="discount_premium", target_mode="rr_1_5")
    )
    evs_tdo_skip = _feed_bars(strat_tdo_skip, rows_tdo_filter, spread_pts=2.0)
    assert len(evs_tdo_skip) == 1
    assert isinstance(evs_tdo_skip[0][1], SkippedEvent)
    assert evs_tdo_skip[0][1].reason == "TDO_MISALIGNED"

    # With spread=0.0, Short expected_entry = 20005.0 > TDO (20004.5) => SignalEvent.
    strat_tdo_ok = QtTdoMrStrategy(
        QtTdoMrConfig(tdo_filter="discount_premium", target_mode="rr_1_5")
    )
    evs_tdo_ok = _feed_bars(strat_tdo_ok, rows_tdo_filter, spread_pts=0.0)
    assert len(evs_tdo_ok) == 1
    assert isinstance(evs_tdo_ok[0][1], SignalEvent)

    # Part C: CPI (2024-02-13 08:30 EST) & FOMC (2024-06-12 14:00 EDT) flatten & blackout safety.
    rows_news = (
        _prior_day_bars("2024-02-12", base=20_000.0, daily_range=100.0)
        + [_bar_dict("2024-02-12", 18, 0, 20_000.0, 20_010.0, 19_990.0, 20_000.0)]
        + _intraday_grid(
            "2024-02-13",
            (0, 0),
            (16, 0),
            price=20_002.0,
            overrides={
                # London sweep at 02:00 enters at 02:15 and stays open until 08:15 MACRO_FLAT.
                (2, 0): (20_008.0, 20_015.0, 20_002.0, 20_005.0),
                (8, 30): (20_005.0, 20_010.0, 19_995.0, 20_005.0),
            },
        )
        + _prior_day_bars("2024-06-11", base=20_000.0, daily_range=100.0)
        + [_bar_dict("2024-06-11", 18, 0, 20_000.0, 20_010.0, 19_990.0, 20_000.0)]
        + _intraday_grid(
            "2024-06-12",
            (0, 0),
            (16, 0),
            price=20_002.0,
            overrides={
                # NY AM sweep at 11:00 enters at 11:15 and stays open until 13:45 MACRO_FLAT.
                (11, 0): (20_008.0, 20_015.0, 20_002.0, 20_005.0),
                # FOMC-window sweep at 14:00 must be MACRO_BLACKOUT.
                (14, 0): (19_992.0, 19_998.0, 19_985.0, 19_995.0),
            },
        )
    )
    cfg_news = QtTdoMrConfig(
        session_scope="london_ny",
        target_mode="rr_2_0",
        macro_blackout_mode="window_flat",
        eod_flat_min_ny=945,
        early_close_eod=True,
    )
    res_news = run_qt_tdo_mr_backtest(pd.DataFrame(rows_news), cfg_news, _zero_cost_cfg())
    assert len(res_news.trades) == 2
    assert res_news.trades[0].exit_reason == "MACRO_FLAT"
    assert _ny_hm_from_ms(res_news.trades[0].exit_ts_ms) == ("2024-02-13", 8, 15)
    assert res_news.trades[1].exit_reason == "MACRO_FLAT"
    assert _ny_hm_from_ms(res_news.trades[1].exit_ts_ms) == ("2024-06-12", 13, 45)
    assert any(sk.reason == "MACRO_BLACKOUT" for sk in res_news.skipped)
    assert count_news_window_violations(res_news.trades, window_min=5) == []


def test_qt_tdo_mr_exact_5x_scale_invariance() -> None:
    """Scaling all OHLC prices by 5.0x yields identical trades, timestamps, R, target_rr, and 5x SL."""
    rows_1x = (
        _prior_day_bars("2024-07-05", base=4_000.0, daily_range=40.0)
        + [_bar_dict("2024-07-07", 18, 0, 4_000.0, 4_004.0, 3_996.0, 4_000.0)]
        + _intraday_grid(
            "2024-07-08",
            (0, 0),
            (15, 45),
            price=4_000.0,
            overrides={
                (0, 0): (3_986.0, 3_987.0, 3_985.0, 3_986.0),
                # 02:00 London Short sweep of ASIA_H (4004) targeting TDO (3986, capped at 2.5R).
                (2, 0): (4_003.2, 4_006.0, 4_001.0, 4_002.0),
                (2, 15): (4_002.0, 4_003.0, 3_990.0, 3_991.0),
                (6, 0): (3_991.0, 3_994.0, 3_988.0, 3_992.0),
                # 09:00 NY AM Long sweep of NY_Q1_L (3988) targeting NY_Q1_H (3994) -> or TDO?
                # Wait: TDO = 3986 (below entry). Sweep NY_Q1_L (3988), entry=3990, SL=3985.8 -> sl_pts=4.2.
                # Unconsumed LONDON_H? Set 02:00 high=4006 (consumed?), no 02:00 is LONDON_H=4006!
                # From 3990 to 4006 is 16.0 / 4.2 = 3.8R -> capped at 2.5R!
                (9, 0): (3_988.5, 3_991.0, 3_986.0, 3_990.0),
                (9, 15): (3_990.0, 4_003.0, 3_989.5, 4_002.0),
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

    cfg = QtTdoMrConfig(
        reclaim_window=1,
        tdo_filter="none",
        target_mode="tdo_or_rr",
        session_scope="london_ny",
        sl_buffer_atr=0.005,
        min_sl_atr=0.03,
        max_sl_atr=0.22,
        min_rr=1.5,
        max_tp_rr=2.5,
        management_mode="set_and_forget",
        max_trades_per_day=2,
        macro_blackout_mode="window_flat",
    )
    res_1x = run_qt_tdo_mr_backtest(pd.DataFrame(rows_1x), cfg, _zero_cost_cfg())
    res_5x = run_qt_tdo_mr_backtest(pd.DataFrame(rows_5x), cfg, _zero_cost_cfg())

    assert len(res_1x.trades) == 2
    assert len(res_5x.trades) == len(res_1x.trades)
    for t1, t5 in zip(res_1x.trades, res_5x.trades):
        assert t5.entry_ts_ms == t1.entry_ts_ms
        assert t5.exit_ts_ms == t1.exit_ts_ms
        assert t5.side == t1.side
        assert t5.exit_reason == t1.exit_reason
        assert t5.target_rr == pytest.approx(t1.target_rr, rel=1e-12, abs=1e-12)
        assert t5.realized_r == pytest.approx(t1.realized_r, rel=1e-12, abs=1e-12)
        assert t5.sl_points == pytest.approx(t1.sl_points * 5.0, rel=1e-12, abs=1e-12)
