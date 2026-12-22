from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from quant_lab.config import StrategyConfig
from quant_lab.engine.htf import HTFAggregator
from quant_lab.engine.sessions import (
    HTFLevel,
    SessionInfo,
    SessionTracker,
    get_us_eastern_offset,
)


def _utc_sec(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp())


def _utc_ms(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return _utc_sec(y, m, d, hh, mm, ss) * 1000


def test_dst_transitions_2020_to_2026() -> None:
    transitions = [
        # (year, spring_month, spring_day, fall_month, fall_day)
        (2020, 3, 8, 11, 1),
        (2021, 3, 14, 11, 7),
        (2022, 3, 13, 11, 6),
        (2023, 3, 12, 11, 5),
        (2024, 3, 10, 11, 3),
        (2025, 3, 9, 11, 2),
        (2026, 3, 8, 11, 1),
    ]
    for year, sm, sd, fm, fd in transitions:
        # Sanity-check exact Sunday dates
        assert datetime(year, sm, sd, tzinfo=timezone.utc).weekday() == 6
        assert 8 <= sd <= 14
        assert datetime(year, fm, fd, tzinfo=timezone.utc).weekday() == 6
        assert 1 <= fd <= 7

        # Mid-winter (EST) and mid-summer (EDT)
        assert get_us_eastern_offset(_utc_sec(year, 1, 15, 12)) == -5
        assert get_us_eastern_offset(_utc_sec(year, 7, 15, 12)) == -4

        # Spring forward: 2nd Sunday of March at 07:00 UTC -> -4
        spring_ts = _utc_sec(year, sm, sd, 7, 0, 0)
        assert get_us_eastern_offset(spring_ts - 3600) == -5
        assert get_us_eastern_offset(spring_ts - 1) == -5
        assert get_us_eastern_offset(spring_ts) == -4
        assert get_us_eastern_offset(spring_ts + 1) == -4
        assert get_us_eastern_offset(spring_ts + 3600) == -4

        # Day before spring forward and day after
        assert get_us_eastern_offset(_utc_sec(year, sm, sd, 0, 0, 0) - 1) == -5
        assert get_us_eastern_offset(_utc_sec(year, sm, sd + 1, 0, 0, 0)) == -4

        # Fall back: 1st Sunday of November at 06:00 UTC -> -5
        fall_ts = _utc_sec(year, fm, fd, 6, 0, 0)
        assert get_us_eastern_offset(fall_ts - 3600) == -4
        assert get_us_eastern_offset(fall_ts - 1) == -4
        assert get_us_eastern_offset(fall_ts) == -5
        assert get_us_eastern_offset(fall_ts + 1) == -5
        assert get_us_eastern_offset(fall_ts + 3600) == -5

        # Day before fall back and day after
        assert get_us_eastern_offset(_utc_sec(year, fm, fd, 0, 0, 0) - 1) == -4
        assert get_us_eastern_offset(_utc_sec(year, fm, fd + 1, 0, 0, 0)) == -5


def test_session_tracker_tdo_and_windows() -> None:
    tracker = SessionTracker()

    # Check HTFLevel mutability & price property, and SessionInfo immutability
    lvl_h = HTFLevel("h", "PDH", "HIGH", 100.0, 100.0, 0)
    lvl_l = HTFLevel("l", "PDL", "LOW", 90.0, 90.0, 0)
    lvl_bull = HTFLevel("b", "H1_FVG_BULL", "BULL_ZONE", 100.0, 104.0, 0)
    lvl_bear = HTFLevel("r", "H1_FVG_BEAR", "BEAR_ZONE", 110.0, 116.0, 0)
    assert lvl_h.price == 100.0
    assert lvl_l.price == 90.0
    assert lvl_bull.price == 102.0
    assert lvl_bear.price == 113.0
    lvl_h.consumed = True
    lvl_bull.mitigated = True
    assert lvl_h.consumed is True
    assert lvl_bull.mitigated is True

    # EDT day: 2024-07-07 18:00 NY == 2024-07-07 22:00 UTC
    t0 = _utc_ms(2024, 7, 7, 22, 0)
    info = tracker.update(t0, 100.0, 110.0, 95.0, 105.0)
    assert isinstance(info, SessionInfo)
    with pytest.raises(FrozenInstanceError):
        info.ny_hour = 12  # type: ignore[misc]

    day1_qt = info.qt_day_id
    assert info.ny_date == "2024-07-07"
    assert (info.ny_hour, info.ny_minute) == (18, 0)
    assert info.quarter_90m == 1
    assert info.session_block == "ASIA"
    assert info.is_eod_flat is False
    assert tracker.tdo is None
    assert tracker.active_session_levels() == []

    # Step through remaining 15m bars across all 7 blocks up to next 18:00 NY
    # Helper to send a bar given offset in minutes from 2024-07-07 18:00 NY
    def bar_at(mins_from_1800: int, o: float, h: float, lo: float, c: float) -> SessionInfo:
        return tracker.update(t0 + mins_from_1800 * 60_000, o, h, lo, c)

    # Quarter checks inside ASIA (18:00-23:59)
    assert bar_at(90, 105.0, 112.0, 98.0, 106.0).quarter_90m == 2  # 19:30 NY
    assert bar_at(180, 106.0, 108.0, 92.0, 100.0).quarter_90m == 3  # 21:00 NY
    i_2230 = bar_at(270, 100.0, 107.0, 97.0, 104.0)  # 22:30 NY
    assert i_2230.quarter_90m == 4
    i_2345 = bar_at(345, 104.0, 109.0, 96.0, 103.0)  # 23:45 NY
    assert i_2345.session_block == "ASIA"
    assert i_2345.ny_date == "2024-07-07"
    assert i_2345.qt_day_id == day1_qt
    assert tracker.asia_high is None
    assert tracker.active_session_levels() == []

    # 00:00 NY (360 min): LONDON starts, TDO set, ASIA_H/L published (excluding 00:00 bar)
    i_0000 = bar_at(360, 103.5, 130.0, 80.0, 105.0)
    assert i_0000.ny_date == "2024-07-08"
    assert (i_0000.ny_hour, i_0000.ny_minute) == (0, 0)
    assert i_0000.qt_day_id == day1_qt
    assert i_0000.quarter_90m == 1
    assert i_0000.session_block == "LONDON"
    assert i_0000.is_eod_flat is False
    assert tracker.tdo == 103.5
    assert (tracker.asia_high, tracker.asia_low) == (112.0, 92.0)
    assert tracker.london_high is None
    levels = {lvl.kind: lvl for lvl in tracker.active_session_levels()}
    assert set(levels.keys()) == {"ASIA_H", "ASIA_L"}
    assert levels["ASIA_H"].price == 112.0
    assert levels["ASIA_L"].price == 92.0
    assert levels["ASIA_H"].created_ts_ms == t0 + 360 * 60_000

    # 05:45 NY: still LONDON, not yet published
    i_0545 = bar_at(705, 105.0, 125.0, 82.0, 110.0)
    assert i_0545.session_block == "LONDON"
    assert tracker.london_high is None

    # 06:00 NY (720 min): NY_Q1 starts, LONDON_H/L published (excluding 06:00 bar)
    i_0600 = bar_at(720, 110.0, 140.0, 75.0, 115.0)
    assert i_0600.session_block == "NY_Q1"
    assert i_0600.quarter_90m == 1
    assert (tracker.london_high, tracker.london_low) == (130.0, 80.0)
    assert tracker.ny_q1_high is None
    assert tracker.tdo == 103.5

    # 07:15 NY: still NY_Q1
    i_0715 = bar_at(795, 115.0, 138.0, 78.0, 120.0)
    assert i_0715.session_block == "NY_Q1"
    assert tracker.ny_q1_high is None

    # 07:30 NY (810 min): NY_AM starts, NY_Q1_H/L published (excluding 07:30 bar)
    i_0730 = bar_at(810, 120.0, 150.0, 70.0, 125.0)
    assert i_0730.session_block == "NY_AM"
    assert i_0730.quarter_90m == 2
    assert (tracker.ny_q1_high, tracker.ny_q1_low) == (140.0, 75.0)
    assert tracker.ny_am_high is None

    # 11:45 NY (1065 min): still NY_AM
    i_1145 = bar_at(1065, 125.0, 148.0, 72.0, 130.0)
    assert i_1145.session_block == "NY_AM"
    assert i_1145.quarter_90m == 4
    assert tracker.ny_am_high is None

    # 12:00 NY (1080 min): NY_MIDDAY starts, NY_AM_H/L published (only exposed for_ny_pm=True)
    i_1200 = bar_at(1080, 130.0, 160.0, 65.0, 135.0)
    assert i_1200.session_block == "NY_MIDDAY"
    assert i_1200.quarter_90m == 1
    assert (tracker.ny_am_high, tracker.ny_am_low) == (150.0, 70.0)
    assert set(lvl.kind for lvl in tracker.active_session_levels(for_ny_pm=False)) == {
        "ASIA_H",
        "ASIA_L",
        "LONDON_H",
        "LONDON_L",
        "NY_Q1_H",
        "NY_Q1_L",
    }
    pm_levels = {lvl.kind: lvl for lvl in tracker.active_session_levels(for_ny_pm=True)}
    assert set(pm_levels.keys()) == {
        "ASIA_H",
        "ASIA_L",
        "LONDON_H",
        "LONDON_L",
        "NY_Q1_H",
        "NY_Q1_L",
        "NY_AM_H",
        "NY_AM_L",
    }
    assert pm_levels["NY_AM_H"].price == 150.0
    assert pm_levels["NY_AM_L"].price == 70.0

    # Mark ASIA_H consumed via returned mutable object (Ruling 2)
    pm_levels["ASIA_H"].consumed = True
    assert "ASIA_H" not in {lvl.kind for lvl in tracker.active_session_levels(for_ny_pm=True)}

    # 13:15 NY: still NY_MIDDAY
    assert bar_at(1155, 135.0, 136.0, 134.0, 135.0).session_block == "NY_MIDDAY"

    # 13:30 NY (1170 min): NY_PM starts
    i_1330 = bar_at(1170, 135.0, 145.0, 125.0, 140.0)
    assert i_1330.session_block == "NY_PM"
    assert i_1330.quarter_90m == 2
    assert i_1330.is_eod_flat is False

    # 15:15 NY (1275 min): still NY_PM
    assert bar_at(1275, 140.0, 142.0, 138.0, 141.0).session_block == "NY_PM"

    # 15:30 NY (1290 min): AFTER_HOURS, not yet EOD flat
    i_1530 = bar_at(1290, 141.0, 143.0, 139.0, 140.0)
    assert i_1530.session_block == "AFTER_HOURS"
    assert i_1530.is_eod_flat is False

    # 15:45 NY (1305 min): still not EOD flat
    assert bar_at(1305, 140.0, 141.0, 139.0, 140.0).is_eod_flat is False

    # 16:00 NY (1320 min) through 17:45 NY (1425 min): AFTER_HOURS and is_eod_flat=True
    i_1600 = bar_at(1320, 140.0, 141.0, 139.0, 140.0)
    assert i_1600.session_block == "AFTER_HOURS"
    assert i_1600.is_eod_flat is True
    i_1745 = bar_at(1425, 140.0, 141.0, 139.0, 140.0)
    assert i_1745.session_block == "AFTER_HOURS"
    assert i_1745.is_eod_flat is True

    # 18:00 NY next day (1440 min): qt_day_id rolls, PDH/PDL published (160.0 / 65.0)
    i_next = bar_at(1440, 140.0, 200.0, 10.0, 140.0)
    assert i_next.qt_day_id == day1_qt + 1
    assert i_next.ny_date == "2024-07-08"
    assert (i_next.ny_hour, i_next.ny_minute) == (18, 0)
    assert i_next.session_block == "ASIA"
    assert i_next.is_eod_flat is False
    assert tracker.tdo is None
    assert tracker.asia_high is None
    assert tracker.london_high is None
    assert tracker.ny_q1_high is None
    assert tracker.ny_am_high is None
    assert (tracker.pdh, tracker.pdl) == (160.0, 65.0)
    day2_levels = {lvl.kind: lvl for lvl in tracker.active_session_levels(for_ny_pm=True)}
    assert set(day2_levels.keys()) == {"PDH", "PDL"}
    assert day2_levels["PDH"].price == 160.0
    assert day2_levels["PDL"].price == 65.0
    assert day2_levels["PDH"].consumed is False

    # EST check: 2024-01-15 23:00 UTC == 18:00 EST
    est_tracker = SessionTracker()
    est_info = est_tracker.update(_utc_ms(2024, 1, 15, 23, 0), 50.0, 51.0, 49.0, 50.5)
    assert (est_info.ny_hour, est_info.ny_minute) == (18, 0)
    assert est_info.session_block == "ASIA"
    assert est_info.quarter_90m == 1


def _feed_h1_bar(
    agg: HTFAggregator,
    start_ms: int,
    o: float,
    h: float,
    lo: float,
    c: float,
) -> None:
    """Feed four 15m bars forming a single H1 bar."""
    agg.update(start_ms, o, o, o, o)
    agg.update(start_ms + 15 * 60_000, o, h, o, o)
    agg.update(start_ms + 30 * 60_000, o, o, lo, c)
    agg.update(start_ms + 45 * 60_000, c, c, c, c)


def test_causal_htf_aggregation_and_fractal_lag() -> None:
    # Start at 2024-07-07 18:00 NY == 2024-07-07 22:00 UTC (aligned to both H1 and H4!)
    t0 = _utc_ms(2024, 7, 7, 22, 0)
    hr = 3600_000

    cfg_k1 = StrategyConfig(fractal_k=1, min_h1_fvg_pts=2.0)
    agg1 = HTFAggregator(cfg_k1)

    # Bar 0 (18:00-18:59 NY): high=102, low=98
    agg1.update(t0, 100.0, 101.0, 99.0, 100.0)
    agg1.update(t0 + 15 * 60_000, 100.0, 102.0, 98.0, 101.0)
    agg1.update(t0 + 30 * 60_000, 101.0, 101.0, 99.0, 100.0)
    agg1.update(t0 + 45 * 60_000, 100.0, 100.5, 99.5, 100.0)
    # Still inside H1[0] -> zero committed bars
    assert agg1.h1_bars_count() == 0
    assert agg1.h4_bars_count() == 0
    assert agg1.atr14_h1() is None

    # First tick of H1[1] (19:00 NY) commits H1[0]
    agg1.update(t0 + 1 * hr, 100.0, 108.0, 99.0, 107.0)
    assert agg1.h1_bars_count() == 1
    assert agg1.h4_bars_count() == 0

    # Finish H1[1] (19:00-19:59 NY): impulse up, high=115, low=99
    agg1.update(t0 + 1 * hr + 15 * 60_000, 107.0, 115.0, 106.0, 114.0)
    agg1.update(t0 + 1 * hr + 30 * 60_000, 114.0, 114.0, 110.0, 112.0)
    agg1.update(t0 + 1 * hr + 45 * 60_000, 112.0, 113.0, 111.0, 112.0)
    assert agg1.h1_bars_count() == 1

    # H1[2] (20:00-20:59 NY): low=105 > H1[0].high=102 -> Bull FVG [102, 105] (gap=3.0 >= 2.0)
    # Also H1[2].high=112 < H1[1].high=115 -> H1[1] is a k=1 swing high (115)!
    agg1.update(t0 + 2 * hr, 110.0, 112.0, 105.0, 108.0)  # commits H1[1]
    assert agg1.h1_bars_count() == 2
    assert agg1.active_h1_fvgs() == []  # H1[2] not yet closed -> NO look-ahead!
    assert agg1.active_swings() == []  # H1[2] not yet closed -> NO fractal look-ahead!

    agg1.update(t0 + 2 * hr + 45 * 60_000, 108.0, 109.0, 106.0, 107.0)
    assert agg1.active_h1_fvgs() == []
    assert agg1.active_swings() == []

    # Start H1[3] (21:00 NY) -> commits H1[2]! Both FVG and k=1 swing high appear NOW.
    agg1.update(t0 + 3 * hr, 107.0, 107.5, 106.5, 107.0)
    assert agg1.h1_bars_count() == 3
    fvgs = agg1.active_h1_fvgs()
    assert len(fvgs) == 1
    assert fvgs[0].kind == "H1_FVG_BULL"
    assert fvgs[0].side == "BULL_ZONE"
    assert (fvgs[0].low, fvgs[0].high) == (102.0, 105.0)
    assert fvgs[0].price == 103.5
    assert fvgs[0].created_ts_ms == t0 + 3 * hr

    swings = agg1.active_swings()
    assert len(swings) == 1
    assert swings[0].kind == "H1_SWING_H"
    assert swings[0].price == 115.0
    assert swings[0].created_ts_ms == t0 + 3 * hr

    # Verify Ruling 2 mutability on swings
    swings[0].consumed = True
    assert agg1.active_swings() == []

    # Check H4 alignment: at 21:45 NY still 0 H4 bars; at 22:00 NY (t0 + 4*hr) H4[0] commits!
    agg1.update(t0 + 3 * hr + 45 * 60_000, 107.0, 107.5, 106.5, 107.0)
    assert agg1.h4_bars_count() == 0
    agg1.update(t0 + 4 * hr, 107.0, 110.0, 100.0, 105.0)
    assert agg1.h4_bars_count() == 1

    # Verify k=2 lag on H1 AND H4 fractal + NO H4 FVGs ever!
    agg2 = HTFAggregator(StrategyConfig(fractal_k=2, min_h1_fvg_pts=2.0))
    # H1 highs: 100, 101, 110 (pivot idx=2), 105, 104, 103
    h1_seq = [
        (95, 100, 90, 95),
        (96, 101, 91, 96),
        (100, 110, 92, 108),  # idx=2 peak
        (102, 105, 93, 100),  # idx=3
        (99, 104, 94, 98),  # idx=4 -> commits peak at idx=2 ONLY when idx=5 starts!
        (98, 103, 95, 97),  # idx=5
    ]
    for i, (o, h, lo, c) in enumerate(h1_seq):
        _feed_h1_bar(agg2, t0 + i * hr, o, h, lo, c)
        if i <= 4:
            # idx=4 has NOT closed yet until idx=5 starts
            assert [s for s in agg2.active_swings() if s.kind == "H1_SWING_H"] == []
    # When idx=5 closed at start of idx=6? Wait: idx=4 committed when idx=5 started!
    h1_highs = [s for s in agg2.active_swings() if s.kind == "H1_SWING_H"]
    assert len(h1_highs) == 1
    assert h1_highs[0].price == 110.0
    assert h1_highs[0].created_ts_ms == t0 + 5 * hr

    # Verify H4 fractal (k=1) and ZERO H4 FVGs despite huge 50-pt gap!
    agg_h4 = HTFAggregator(StrategyConfig(fractal_k=1, min_h1_fvg_pts=2.0))
    # Construct 4 H4 bars aligned to 18:00 NY (t0 + b*4*hr)
    h4_specs = [
        (100, 105, 95, 100),  # H4[0]
        (110, 160, 108, 155),  # H4[1]: huge peak 160
        (170, 180, 165, 175),  # H4[2]: wait, make H4[1] peak lower/higher properly
    ]
    # Better: H4[0] high=100, H4[1] high=200 (low=150 -> huge gap vs H4[0]!), H4[2] high=190 (low=160 -> huge gap vs H4[0]!)
    h4_specs = [
        (95, 100, 90, 98),
        (150, 200, 149, 190),  # H4[1] peak=200
        (165, 190, 160, 170),  # H4[2] creates massive 60pt H4 gap [100, 160]
    ]
    for b, (o, h, lo, c) in enumerate(h4_specs):
        # Single bar in each 4h bucket (commit happens at next bucket start)
        agg_h4.update(t0 + b * 4 * hr, o, h, lo, c)
    # Only H4[0] and H4[1] have closed so far -> H4 swing high 200 must NOT exist yet
    assert [s for s in agg_h4.active_swings() if s.kind == "H4_SWING_H"] == []
    # Trigger H4[2] close by sending start of H4[3]
    agg_h4.update(t0 + 3 * 4 * hr, 170, 175, 165, 170)
    assert agg_h4.h4_bars_count() == 3
    h4_swings = [s for s in agg_h4.active_swings() if s.kind == "H4_SWING_H"]
    assert len(h4_swings) == 1
    assert h4_swings[0].price == 200.0
    # Ensure NO H4 FVG kind was ever emitted
    assert all(not f.kind.startswith("H4") for f in agg_h4.active_h1_fvgs())

    # Verify small H1 FVG (< min_h1_fvg_pts) is ignored
    agg_small = HTFAggregator(StrategyConfig(min_h1_fvg_pts=2.0))
    _feed_h1_bar(agg_small, t0 + 0 * hr, 100, 102.0, 98, 101)
    _feed_h1_bar(agg_small, t0 + 1 * hr, 101, 110.0, 100, 109)
    _feed_h1_bar(agg_small, t0 + 2 * hr, 105, 108.0, 103.9, 107)  # gap = 1.9 < 2.0
    agg_small.update(t0 + 3 * hr, 107, 107, 107, 107)
    assert agg_small.active_h1_fvgs() == []

    # Verify Wilder ATR(14) calculation
    agg_atr = HTFAggregator(StrategyConfig())
    # Feed 15 closed H1 bars: first 14 have TR = 10.0 (high-low=10, flat close), 15th has TR = 24.0
    for i in range(14):
        _feed_h1_bar(agg_atr, t0 + i * hr, 100.0, 105.0, 95.0, 100.0)
        if i < 13:
            # At start of bar i, only i bars have closed (max 13 closed before bar 14 starts)
            assert agg_atr.atr14_h1() is None
    # Start bar 14 -> commits bar 13 (14th closed H1 bar) -> ATR14 = 10.0
    agg_atr.update(t0 + 14 * hr, 100.0, 112.0, 88.0, 100.0)  # TR=24
    assert agg_atr.h1_bars_count() == 14
    assert agg_atr.atr14_h1() == pytest.approx(10.0)
    # Start bar 15 -> commits bar 14 -> Wilder ATR = (10*13 + 24)/14 = 11.0
    agg_atr.update(t0 + 15 * hr, 100.0, 101.0, 99.0, 100.0)
    assert agg_atr.h1_bars_count() == 15
    assert agg_atr.atr14_h1() == pytest.approx(11.0)

    # Verify EST H4 alignment: 2024-01-15 23:00 UTC == 18:00 EST -> commits at 03:00 UTC (22:00 EST)
    agg_est = HTFAggregator(StrategyConfig())
    est_t0 = _utc_ms(2024, 1, 15, 23, 0)
    agg_est.update(est_t0, 100.0, 105.0, 95.0, 102.0)
    agg_est.update(est_t0 + 3 * hr + 45 * 60_000, 102.0, 104.0, 96.0, 100.0)
    assert agg_est.h4_bars_count() == 0
    agg_est.update(est_t0 + 4 * hr, 100.0, 101.0, 99.0, 100.0)
    assert agg_est.h4_bars_count() == 1


def test_h1_fvg_mitigation_close_through_vs_ce50_and_pool_expiry() -> None:
    t0 = _utc_ms(2024, 7, 7, 22, 0)
    hr = 3600_000

    # --- close_through mode (BULL FVG [100, 110]) ---
    agg_ct_bull = HTFAggregator(StrategyConfig(fvg_mitigation_mode="close_through"))
    _feed_h1_bar(agg_ct_bull, t0 + 0 * hr, 95, 100, 90, 98)
    _feed_h1_bar(agg_ct_bull, t0 + 1 * hr, 100, 120, 99, 118)
    _feed_h1_bar(agg_ct_bull, t0 + 2 * hr, 115, 120, 110, 116)
    # Bar 3 dips below 100 (low=99) but closes inside at 101 -> NOT mitigated
    _feed_h1_bar(agg_ct_bull, t0 + 3 * hr, 112, 114, 99, 101)
    agg_ct_bull.update(t0 + 4 * hr, 101, 101, 95, 99.9)
    assert [f.kind for f in agg_ct_bull.active_h1_fvgs()] == ["H1_FVG_BULL"]
    # Bar 4 closes at 99.9 < 100.0 -> NOT mitigated until bar 5 starts!
    assert [f.kind for f in agg_ct_bull.active_h1_fvgs()] == ["H1_FVG_BULL"]
    agg_ct_bull.update(t0 + 5 * hr, 100, 100, 100, 100)
    assert [f for f in agg_ct_bull.active_h1_fvgs() if f.kind == "H1_FVG_BULL"] == []

    # --- close_through mode (BEAR FVG [100, 110]) ---
    agg_ct_bear = HTFAggregator(StrategyConfig(fvg_mitigation_mode="close_through"))
    _feed_h1_bar(agg_ct_bear, t0 + 0 * hr, 115, 120, 110, 112)
    _feed_h1_bar(agg_ct_bear, t0 + 1 * hr, 110, 111, 90, 92)
    _feed_h1_bar(agg_ct_bear, t0 + 2 * hr, 95, 100, 90, 94)
    # Bar 3 spikes above 110 (high=112) but closes at 109.5 -> NOT mitigated
    _feed_h1_bar(agg_ct_bear, t0 + 3 * hr, 96, 112, 95, 109.5)
    agg_ct_bear.update(t0 + 4 * hr, 109, 113, 108, 110.1)
    assert [f.kind for f in agg_ct_bear.active_h1_fvgs()] == ["H1_FVG_BEAR"]
    # Bar 4 closes at 110.1 > 110.0 -> mitigated on bar 5 start
    agg_ct_bear.update(t0 + 5 * hr, 110, 110, 110, 110)
    assert [f for f in agg_ct_bear.active_h1_fvgs() if f.kind == "H1_FVG_BEAR"] == []

    # --- ce_50 mode (BULL FVG [100, 110], ce=105) ---
    agg_ce_bull = HTFAggregator(StrategyConfig(fvg_mitigation_mode="ce_50"))
    _feed_h1_bar(agg_ce_bull, t0 + 0 * hr, 95, 100, 90, 98)
    _feed_h1_bar(agg_ce_bull, t0 + 1 * hr, 100, 120, 99, 118)
    _feed_h1_bar(agg_ce_bull, t0 + 2 * hr, 115, 120, 110, 116)
    _feed_h1_bar(agg_ce_bull, t0 + 3 * hr, 112, 114, 105.1, 112)  # above ce
    agg_ce_bull.update(t0 + 4 * hr, 112, 115, 105.0, 114)  # touches ce=105.0
    assert [f.kind for f in agg_ce_bull.active_h1_fvgs()] == ["H1_FVG_BULL"]
    agg_ce_bull.update(t0 + 5 * hr, 114, 114, 114, 114)  # commits bar 4 -> mitigated!
    assert [f for f in agg_ce_bull.active_h1_fvgs() if f.kind == "H1_FVG_BULL"] == []

    # --- ce_50 mode (BEAR FVG [100, 110], ce=105) ---
    agg_ce_bear = HTFAggregator(StrategyConfig(fvg_mitigation_mode="ce_50"))
    _feed_h1_bar(agg_ce_bear, t0 + 0 * hr, 115, 120, 110, 112)
    _feed_h1_bar(agg_ce_bear, t0 + 1 * hr, 110, 111, 90, 92)
    _feed_h1_bar(agg_ce_bear, t0 + 2 * hr, 95, 100, 90, 94)
    _feed_h1_bar(agg_ce_bear, t0 + 3 * hr, 96, 104.9, 95, 97)  # below ce
    agg_ce_bear.update(t0 + 4 * hr, 97, 105.0, 96, 98)  # touches ce=105.0
    assert [f.kind for f in agg_ce_bear.active_h1_fvgs()] == ["H1_FVG_BEAR"]
    agg_ce_bear.update(t0 + 5 * hr, 98, 98, 98, 98)
    assert [f for f in agg_ce_bear.active_h1_fvgs() if f.kind == "H1_FVG_BEAR"] == []

    # --- Pool expiry for H1 FVG, H1 Swing, and H4 Swing ---
    agg_exp = HTFAggregator(
        StrategyConfig(
            h1_fvg_max_age=3,
            h1_swing_max_age=3,
            h4_swing_max_age=2,
            fractal_k=1,
            min_h1_fvg_pts=2.0,
        )
    )
    # Create H1 Bull FVG [100, 110] and H1 Swing High 120 when H1[2] closes (at t0 + 3*hr)
    _feed_h1_bar(agg_exp, t0 + 0 * hr, 95, 100, 90, 98)
    _feed_h1_bar(agg_exp, t0 + 1 * hr, 100, 120, 99, 118)
    _feed_h1_bar(agg_exp, t0 + 2 * hr, 115, 119, 110, 116)
    agg_exp.update(t0 + 3 * hr, 116, 117, 115, 116)
    assert len(agg_exp.active_h1_fvgs()) == 1
    assert agg_exp.active_h1_fvgs()[0].age_bars == 0
    assert [s.price for s in agg_exp.active_swings() if s.kind == "H1_SWING_H"] == [120.0]

    # Advance 3 more H1 closes -> age_bars == 3 -> still alive!
    for h in range(4, 7):
        agg_exp.update(t0 + h * hr, 116, 116.5, 115.5, 116)
    assert len(agg_exp.active_h1_fvgs()) == 1
    assert agg_exp.active_h1_fvgs()[0].age_bars == 3
    assert [s.price for s in agg_exp.active_swings() if s.kind == "H1_SWING_H"] == [120.0]

    # One more H1 close -> age_bars == 4 > 3 -> BOTH H1 FVG and H1 Swing evicted!
    agg_exp.update(t0 + 7 * hr, 116, 116.5, 115.5, 116)
    assert agg_exp.active_h1_fvgs() == []
    assert [s for s in agg_exp.active_swings() if s.kind == "H1_SWING_H"] == []

    # Test H4 swing expiry (h4_swing_max_age=2)
    agg_h4_exp = HTFAggregator(StrategyConfig(h4_swing_max_age=2, fractal_k=1))
    agg_h4_exp.update(t0 + 0 * 4 * hr, 100, 105, 95, 100)
    agg_h4_exp.update(t0 + 1 * 4 * hr, 100, 150, 98, 120)  # peak=150
    agg_h4_exp.update(t0 + 2 * 4 * hr, 120, 130, 110, 120)
    agg_h4_exp.update(t0 + 3 * 4 * hr, 120, 125, 115, 120)  # commits H4[2] -> swing age 0
    h4_s = [s for s in agg_h4_exp.active_swings() if s.kind == "H4_SWING_H"]
    assert len(h4_s) == 1 and h4_s[0].price == 150.0 and h4_s[0].age_bars == 0

    agg_h4_exp.update(t0 + 4 * 4 * hr, 120, 125, 115, 120)  # age 1
    agg_h4_exp.update(t0 + 5 * 4 * hr, 120, 125, 115, 120)  # age 2 -> still alive
    h4_s = [s for s in agg_h4_exp.active_swings() if s.kind == "H4_SWING_H"]
    assert len(h4_s) == 1 and h4_s[0].age_bars == 2

    agg_h4_exp.update(t0 + 6 * 4 * hr, 120, 125, 115, 120)  # age 3 > 2 -> evicted!
    assert [s for s in agg_h4_exp.active_swings() if s.kind == "H4_SWING_H"] == []
