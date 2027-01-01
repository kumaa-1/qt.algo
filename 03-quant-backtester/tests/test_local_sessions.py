"""Unit tests for Non-US Cash Open v4 Task 1: local clocks, cost presets, and LocalSessionTracker."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from quant_lab.config import CostConfig, NonUsCashOpenConfig, cost_config_for_symbol
from quant_lab.engine.local_sessions import (
    LOCAL_SESSION_SPECS,
    LSE_HALF_DAYS,
    LocalSessionInfo,
    LocalSessionSpec,
    LocalSessionTracker,
    get_eu_cet_offset,
    get_jst_offset,
    get_uk_gmt_offset,
    make_local_clock_fn,
    make_local_spread_fn,
)
from quant_lab.engine.sessions import get_us_eastern_offset


def _utc_sec(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp())


def _utc_ms(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return _utc_sec(y, m, d, hh, mm, ss) * 1000


def test_eu_cet_offset_transitions() -> None:
    # Exact 2023 spring-forward & fall-back boundaries (01:00 UTC)
    spring_2023 = _utc_sec(2023, 3, 26, 1, 0, 0)
    assert get_eu_cet_offset(spring_2023 - 1) == 1  # 2023-03-26 00:59:59 UTC
    assert get_eu_cet_offset(spring_2023) == 2  # 2023-03-26 01:00:00 UTC

    fall_2023 = _utc_sec(2023, 10, 29, 1, 0, 0)
    assert get_eu_cet_offset(fall_2023 - 1) == 2  # 2023-10-29 00:59:59 UTC
    assert get_eu_cet_offset(fall_2023) == 1  # 2023-10-29 01:00:00 UTC

    # Verify all last-Sunday transitions 2020-2026
    transitions = [
        (2020, 3, 29, 10, 25),
        (2021, 3, 28, 10, 31),
        (2022, 3, 27, 10, 30),
        (2023, 3, 26, 10, 29),
        (2024, 3, 31, 10, 27),
        (2025, 3, 30, 10, 26),
        (2026, 3, 29, 10, 25),
    ]
    for year, sm, sd, fm, fd in transitions:
        assert datetime(year, sm, sd, tzinfo=timezone.utc).weekday() == 6
        assert datetime(year, fm, fd, tzinfo=timezone.utc).weekday() == 6
        s_ts = _utc_sec(year, sm, sd, 1, 0, 0)
        f_ts = _utc_sec(year, fm, fd, 1, 0, 0)
        assert get_eu_cet_offset(s_ts - 1) == 1
        assert get_eu_cet_offset(s_ts) == 2
        assert get_eu_cet_offset(f_ts - 1) == 2
        assert get_eu_cet_offset(f_ts) == 1


def test_uk_gmt_offset_transitions_and_us_dst_mismatch() -> None:
    spring_2023 = _utc_sec(2023, 3, 26, 1, 0, 0)
    assert get_uk_gmt_offset(spring_2023 - 1) == 0  # 2023-03-26 00:59:59 UTC
    assert get_uk_gmt_offset(spring_2023) == 1  # 2023-03-26 01:00:00 UTC

    fall_2023 = _utc_sec(2023, 10, 29, 1, 0, 0)
    assert get_uk_gmt_offset(fall_2023 - 1) == 1  # 2023-10-29 00:59:59 UTC
    assert get_uk_gmt_offset(fall_2023) == 0  # 2023-10-29 01:00:00 UTC

    # Mismatch vs US DST on 2023-03-13 12:00:00 UTC (US sprung forward Mar 12; EU/UK still winter)
    mismatch_ts = _utc_sec(2023, 3, 13, 12, 0, 0)
    assert get_us_eastern_offset(mismatch_ts) == -4
    assert get_uk_gmt_offset(mismatch_ts) == 0
    assert get_eu_cet_offset(mismatch_ts) == 1


def test_jst_offset_constant() -> None:
    for month in (3, 7, 10, 12):
        assert get_jst_offset(_utc_sec(2023, month, 15, 12, 0, 0)) == 9


def test_lse_half_days_and_clock_fn() -> None:
    expected_half_days = frozenset(
        {
            "2020-12-24",
            "2020-12-31",
            "2021-12-24",
            "2021-12-31",
            "2022-12-23",
            "2022-12-30",
            "2023-12-22",
            "2023-12-29",
            "2024-12-24",
            "2024-12-31",
            "2025-12-24",
            "2025-12-31",
            "2026-12-24",
            "2026-12-31",
        }
    )
    assert LSE_HALF_DAYS == expected_half_days

    ftse_spec = LOCAL_SESSION_SPECS["FTSE100"]
    assert ftse_spec.cash_open_min == 480
    assert ftse_spec.entry_end_min == 690
    assert ftse_spec.eod_flat_min == 960
    assert ftse_spec.half_days == LSE_HALF_DAYS
    assert ftse_spec.half_day_flat_min == 735
    assert ftse_spec.min_completed_day_bars == 4

    stoxx_spec = LOCAL_SESSION_SPECS["STOXX50"]
    assert stoxx_spec == LocalSessionSpec(
        symbol="STOXX50",
        cash_open_min=540,
        entry_end_min=750,
        eod_flat_min=1020,
        open_spread_window_min=30,
        half_days=frozenset(),
        half_day_flat_min=None,
        min_completed_day_bars=4,
    )

    nk_spec = LOCAL_SESSION_SPECS["NK225"]
    assert nk_spec == LocalSessionSpec(
        symbol="NK225",
        cash_open_min=540,
        entry_end_min=675,
        eod_flat_min=885,
        open_spread_window_min=30,
        half_days=frozenset(),
        half_day_flat_min=None,
        min_completed_day_bars=4,
    )

    ftse_clock = make_local_clock_fn(ftse_spec)
    for date_str, (y, m, d) in (
        ("2021-12-24", (2021, 12, 24)),
        ("2021-12-31", (2021, 12, 31)),
    ):
        day_id_1200, hh_1200, mm_1200, d_1200, flat_1200 = ftse_clock(_utc_ms(y, m, d, 12, 0))
        day_id_1215, hh_1215, mm_1215, d_1215, flat_1215 = ftse_clock(_utc_ms(y, m, d, 12, 15))
        assert d_1200 == date_str
        assert d_1215 == date_str
        assert day_id_1200 == day_id_1215
        assert (hh_1200, mm_1200) == (12, 0)
        assert (hh_1215, mm_1215) == (12, 15)
        assert flat_1200 is False
        assert flat_1215 is True

    # Non-half-day (2021-12-23) stays open at 12:15 GMT and flattens at 16:00 GMT
    assert ftse_clock(_utc_ms(2021, 12, 23, 12, 15))[4] is False
    assert ftse_clock(_utc_ms(2021, 12, 23, 15, 45))[4] is False
    assert ftse_clock(_utc_ms(2021, 12, 23, 16, 0))[4] is True


def test_local_session_tracker_stub_days_pdc_ldo_and_wilder_atr14() -> None:
    spec = LOCAL_SESSION_SPECS["STOXX50"]
    tracker = LocalSessionTracker(spec)

    assert tracker.ldo() is None
    assert tracker.pdc() is None
    assert tracker.daily_atr14() is None

    # Helper: feed CET winter bar (UTC = CET - 1)
    def feed_cet(y: int, m: int, d: int, hh: int, mm: int, o: float, h: float, lo: float, c: float) -> LocalSessionInfo:
        return tracker.update(_utc_ms(y, m, d, hh - 1, mm), o, h, lo, c)

    # Day 1 (2023-01-02): stub day with only 3 bars (< 4)
    info0 = feed_cet(2023, 1, 2, 9, 0, 4000.0, 4010.0, 3995.0, 4005.0)
    assert isinstance(info0, LocalSessionInfo)
    with pytest.raises(FrozenInstanceError):
        info0.local_hour = 10  # type: ignore[misc]
    assert info0.local_date == "2023-01-02"
    assert info0.local_hour == 9
    assert info0.local_minute == 0
    assert info0.local_min_of_day == 540
    assert info0.is_eod_flat is False
    assert tracker.ldo() == pytest.approx(4000.0)

    feed_cet(2023, 1, 2, 9, 15, 4005.0, 4015.0, 4000.0, 4012.0)
    feed_cet(2023, 1, 2, 16, 45, 4012.0, 4020.0, 4010.0, 4018.0)

    # Day 2 (2023-01-03): rollover from 3-bar stub MUST NOT roll ATR or set PDC
    info_d2 = feed_cet(2023, 1, 3, 8, 0, 4025.0, 4030.0, 4020.0, 4028.0)
    assert info_d2.local_date == "2023-01-03"
    assert tracker.ldo() == pytest.approx(4025.0)
    assert tracker.pdc() is None
    assert tracker.daily_atr14() is None

    # Complete Day 2 with pre-flat bars through 16:45 plus post-flat bars 17:00 & 17:15
    feed_cet(2023, 1, 3, 9, 0, 4028.0, 4040.0, 4022.0, 4035.0)
    feed_cet(2023, 1, 3, 12, 0, 4035.0, 4050.0, 4010.0, 4045.0)  # day H=4050, L=4010
    info_1645 = feed_cet(2023, 1, 3, 16, 45, 4045.0, 4048.0, 4030.0, 4037.5)
    assert info_1645.is_eod_flat is False
    info_1700 = feed_cet(2023, 1, 3, 17, 0, 4037.5, 4042.0, 4032.0, 4041.0)
    assert info_1700.is_eod_flat is True
    feed_cet(2023, 1, 3, 17, 15, 4041.0, 4044.0, 4038.0, 4043.0)

    # Day 3 (2023-01-04): rolls Day 2 -> PDC must be 16:45 close (4037.5), NOT 17:15 close (4043.0)
    feed_cet(2023, 1, 4, 9, 0, 4044.0, 4055.0, 4040.0, 4050.0)
    assert tracker.ldo() == pytest.approx(4044.0)
    assert tracker.pdc() == pytest.approx(4037.5)
    assert tracker.daily_atr14() == pytest.approx(4050.0 - 4010.0)  # 40.0

    # Day 3 is also a 3-bar stub day -> must NOT overwrite PDC or roll ATR
    feed_cet(2023, 1, 4, 9, 15, 4050.0, 4100.0, 4000.0, 4090.0)
    feed_cet(2023, 1, 4, 16, 45, 4090.0, 4095.0, 4085.0, 4092.0)

    # Day 4 (2023-01-05): check PDC & ATR unchanged from Day 2
    feed_cet(2023, 1, 5, 9, 0, 4042.0, 4046.0, 4038.0, 4041.0)
    assert tracker.pdc() == pytest.approx(4037.5)
    assert tracker.daily_atr14() == pytest.approx(40.0)

    # Reset and verify exact Wilder 14-day ATR across 15 valid completed days
    tracker_w = LocalSessionTracker(spec)
    daily_ohlc = [
        (4000.0 + i * 5.0, 4020.0 + i * 7.0, 3990.0 + i * 3.0, 4010.0 + i * 6.0)
        for i in range(15)
    ]
    base_day = datetime(2023, 1, 2, tzinfo=timezone.utc)
    expected_trs: list[float] = []
    prev_c: float | None = None
    for idx, (o, h, lo, c) in enumerate(daily_ohlc):
        d_cur = base_day.replace(day=2 + idx)
        # 4 valid bars per day in CET winter
        for bar_i, hour in enumerate((9, 10, 11, 16)):
            bar_o = o if bar_i == 0 else (o + c) * 0.5
            bar_h = h if bar_i == 1 else bar_o + 1.0
            bar_lo = lo if bar_i == 2 else bar_o - 1.0
            bar_c = c if bar_i == 3 else bar_o
            tracker_w.update(_utc_ms(d_cur.year, d_cur.month, d_cur.day, hour - 1, 45), bar_o, bar_h, bar_lo, bar_c)

        if prev_c is None:
            tr = h - lo
        else:
            tr = max(h - lo, abs(h - prev_c), abs(lo - prev_c))
        expected_trs.append(tr)
        prev_c = c

    # Trigger rollover of Day 15 by feeding Day 16 bar 1
    d16 = base_day.replace(day=2 + 15)
    tracker_w.update(_utc_ms(d16.year, d16.month, d16.day, 8, 0), 4100.0, 4105.0, 4095.0, 4102.0)

    # First 14 days give seed mean, 15th day applies Wilder smoothing
    atr14 = sum(expected_trs[:14]) / 14.0
    atr15 = (atr14 * 13.0 + expected_trs[14]) / 14.0
    assert tracker_w.daily_atr14() == pytest.approx(atr15)


def test_make_local_spread_fn_window_and_stress() -> None:
    stoxx_spec = LOCAL_SESSION_SPECS["STOXX50"]  # cash_open_min=540 (09:00), window=30m
    spread_fn = make_local_spread_fn(stoxx_spec, open_spread=2.0, session_spread=1.5, stress_multiplier=1.0)
    assert spread_fn(8, 45) == pytest.approx(1.5)
    assert spread_fn(8, 59) == pytest.approx(1.5)
    assert spread_fn(9, 0) == pytest.approx(2.0)
    assert spread_fn(9, 15) == pytest.approx(2.0)
    assert spread_fn(9, 29) == pytest.approx(2.0)
    assert spread_fn(9, 30) == pytest.approx(1.5)
    assert spread_fn(12, 0) == pytest.approx(1.5)

    stressed_fn = make_local_spread_fn(stoxx_spec, open_spread=2.0, session_spread=1.5, stress_multiplier=1.5)
    assert stressed_fn(9, 0) == pytest.approx(3.0)
    assert stressed_fn(9, 15) == pytest.approx(3.0)
    assert stressed_fn(9, 30) == pytest.approx(2.25)


def test_nonus_cost_presets_and_config_defaults() -> None:
    stoxx = cost_config_for_symbol("STOXX50")
    assert stoxx == CostConfig(
        spread_ny_am=1.6,
        spread_ny_open=2.0,
        spread_ny_pm=1.6,
        commission_rt_pts=0.3,
        slippage_per_side_pts=0.5,
        stress_multiplier=1.0,
        spread_london=1.6,
        swap_bps_per_night=0.0,
    )

    ftse = cost_config_for_symbol("FTSE100")
    assert ftse == CostConfig(
        spread_ny_am=1.5,
        spread_ny_open=2.0,
        spread_ny_pm=1.5,
        commission_rt_pts=0.4,
        slippage_per_side_pts=0.5,
        stress_multiplier=1.0,
        spread_london=1.5,
        swap_bps_per_night=0.0,
    )

    nk = cost_config_for_symbol("NK225")
    assert nk == CostConfig(
        spread_ny_am=8.0,
        spread_ny_open=12.0,
        spread_ny_pm=8.0,
        commission_rt_pts=2.0,
        slippage_per_side_pts=3.0,
        stress_multiplier=1.0,
        spread_london=8.0,
        swap_bps_per_night=0.0,
    )

    nk_15x = cost_config_for_symbol("NK225", stress_multiplier=1.5)
    assert nk_15x.stress_multiplier == pytest.approx(1.5)
    assert nk_15x.swap_bps_per_night == pytest.approx(0.0)

    cfg = NonUsCashOpenConfig(symbol="STOXX50")
    assert cfg.box_bars == 2
    assert cfg.min_box_atr == pytest.approx(0.06)
    assert cfg.max_box_atr == pytest.approx(0.35)
    assert cfg.sl_anchor == "box_opposite"
    assert cfg.filter_mode == "none"
    assert cfg.exit_mode == "rr_2_0"
    assert cfg.sl_buffer_atr == pytest.approx(0.005)
    assert cfg.min_sl_atr == pytest.approx(0.03)
    assert cfg.max_sl_atr == pytest.approx(0.30)
    assert cfg.base_risk_pct == pytest.approx(0.25)
    assert cfg.max_trades_per_day == 1
    assert cfg.min_completed_day_bars == 4
    with pytest.raises(FrozenInstanceError):
        cfg.box_bars = 3  # type: ignore[misc]


def _make_bars_df(rows: list[tuple[int, float, float, float, float, float]]) -> "pd.DataFrame":
    import pandas as pd

    return pd.DataFrame(rows, columns=["ts_ms", "open", "high", "low", "close", "volume"])


def test_cost_model_local_spread_fn_no_double_multiplication() -> None:
    from dataclasses import replace

    from quant_lab.engine.cost_model import CostModel

    cfg = CostConfig(
        spread_ny_am=9.9,
        spread_ny_open=9.9,
        spread_ny_pm=9.9,
        commission_rt_pts=0.3,
        slippage_per_side_pts=0.5,
        stress_multiplier=1.0,
        spread_london=9.9,
        swap_bps_per_night=0.0,
    )
    # Pass unstressed base spread_fn; CostModel.spread_at multiplies by cfg.stress_multiplier ONCE.
    spread_fn = make_local_spread_fn(LOCAL_SESSION_SPECS["STOXX50"], 2.0, 1.5)
    cm = CostModel(cfg, spread_fn=spread_fn)
    assert cm.spread_at(9, 0) == pytest.approx(2.0)
    assert cm.spread_at(9, 29) == pytest.approx(2.0)
    assert cm.spread_at(9, 30) == pytest.approx(1.5)

    cm_2x = CostModel(replace(cfg, stress_multiplier=2.0), spread_fn=spread_fn)
    assert cm_2x.spread_at(9, 0) == pytest.approx(4.0)
    assert cm_2x.spread_at(9, 29) == pytest.approx(4.0)
    assert cm_2x.spread_at(9, 30) == pytest.approx(3.0)


def test_simulator_local_clock_stoxx50_flattens_at_1700_cet() -> None:
    from quant_lab.config import StrategyConfig
    from quant_lab.engine.simulator import BacktestSimulator
    from quant_lab.strategies.base import Bar, SignalEvent

    spec = LOCAL_SESSION_SPECS["STOXX50"]
    clock_fn = make_local_clock_fn(spec)
    spread_fn = make_local_spread_fn(spec, open_spread=2.0, session_spread=1.5)
    cost_cfg = cost_config_for_symbol("STOXX50")

    target_signal_ts = _utc_ms(2023, 1, 10, 8, 30)  # 09:30 CET
    expected_entry_ts = _utc_ms(2023, 1, 10, 8, 45)  # 09:45 CET (next bar open)
    expected_flat_ts = _utc_ms(2023, 1, 10, 16, 0)  # 17:00 CET (11:00 NY, NOT 16:00 NY)
    expected_day_id = clock_fn(target_signal_ts)[0]

    seen_spreads: dict[int, float] = {}

    class _OneShotLongStrategy:
        def __init__(self) -> None:
            self._fired = False

        def on_bar(
            self,
            bar: Bar,
            expected_spread_pts: float,
            *,
            has_open_position: bool = False,
            daily_halted: bool = False,
        ) -> SignalEvent | None:
            del has_open_position, daily_halted
            seen_spreads[bar.ts_ms] = expected_spread_pts
            if not self._fired and bar.ts_ms == target_signal_ts:
                self._fired = True
                return SignalEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=clock_fn(bar.ts_ms)[0],
                    side="Long",
                    grade="A+",
                    risk_mult=1.0,
                    session_block="LONDON",
                    quarter_90m=1,
                    expected_entry_price=bar.close,
                    sl_price=bar.close - 500.0,
                    tp_price=bar.close + 1000.0,
                    sl_points=500.0,
                    target_rr=2.0,
                    htf_reaction_kind="STUB",
                    target_kind="RR",
                    trade_num_in_day=1,
                )
            return None

    # Build 15m bars from 09:00 CET (08:00 UTC) through 22:00 CET (21:00 UTC / 16:00 NY)
    rows: list[tuple[int, float, float, float, float, float]] = []
    start_ms = _utc_ms(2023, 1, 10, 8, 0)
    for step in range(57):  # 14h * 4 + 1 bar
        ts = start_ms + step * 15 * 60 * 1000
        rows.append((ts, 4000.0, 4005.0, 3995.0, 4002.0, 100.0))
    bars = _make_bars_df(rows)

    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(),
        cost_cfg=cost_cfg,
        starting_balance=100_000.0,
        strategy_factory=_OneShotLongStrategy,
        local_clock_fn=clock_fn,
        spread_fn=spread_fn,
    )
    res = sim.run(bars)

    assert seen_spreads[_utc_ms(2023, 1, 10, 8, 0)] == pytest.approx(2.0)  # 09:00 CET
    assert seen_spreads[_utc_ms(2023, 1, 10, 8, 15)] == pytest.approx(2.0)  # 09:15 CET
    assert seen_spreads[_utc_ms(2023, 1, 10, 8, 30)] == pytest.approx(1.5)  # 09:30 CET

    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade.entry_ts_ms == expected_entry_ts
    assert trade.exit_ts_ms == expected_flat_ts
    assert trade.exit_reason == "EOD_FLAT"
    assert trade.qt_day_id == expected_day_id
    assert clock_fn(trade.exit_ts_ms)[0] == trade.qt_day_id  # 0 overnight holds


def test_baseline_lift_local_clock_matches_local_trades() -> None:
    from quant_lab.strategies.base import TradeRecord
    from quant_lab.validation.baseline_lift import evaluate_random_entry_baseline_lift

    spec = LOCAL_SESSION_SPECS["STOXX50"]
    clock_fn = make_local_clock_fn(spec)
    spread_fn = make_local_spread_fn(spec, open_spread=2.0, session_spread=1.5)
    cost_cfg = cost_config_for_symbol("STOXX50")

    rows: list[tuple[int, float, float, float, float, float]] = []
    trades: list[TradeRecord] = []
    for day_offset, day in enumerate((9, 10, 11, 12, 13)):  # Mon-Fri 2023-01-09..13 (CET winter)
        base_ms = _utc_ms(2023, 1, day, 8, 0)  # 09:00 CET
        for step in range(34):  # 09:00..17:15 CET
            ts = base_ms + step * 15 * 60 * 1000
            px = 4000.0 + step * 1.5
            rows.append((ts, px, px + 3.0, px - 2.0, px + 1.0, 100.0))
        entry_ts = base_ms + 2 * 15 * 60 * 1000  # 09:30 CET
        exit_ts = base_ms + 20 * 15 * 60 * 1000  # 14:00 CET
        day_id = clock_fn(entry_ts)[0]
        trades.append(
            TradeRecord(
                trade_id=f"T_{day_offset}",
                side="Long",
                grade="A+",
                session_block="LONDON",
                trade_num_in_day=1,
                entry_ts_ms=entry_ts,
                exit_ts_ms=exit_ts,
                qt_day_id=day_id,
                entry_price=4003.0,
                exit_price=4023.0,
                sl_price=3993.0,
                tp_price=4023.0,
                sl_points=10.0,
                target_rr=2.0,
                risk_usd=250.0,
                pnl_usd=500.0,
                realized_r=2.0,
                exit_reason="TP",
            )
        )

    bars = _make_bars_df(rows)
    res = evaluate_random_entry_baseline_lift(
        bars,
        trades,
        cost_cfg,
        label="STOXX50_synth",
        start_date="2023-01-09",
        end_date="2023-01-13",
        n_permutations=100,
        n_cluster_boot=100,
        seed=42,
        local_clock_fn=clock_fn,
        spread_fn=spread_fn,
        entry_window_local_min=(570, 750),  # 09:30..12:30 CET
    )
    assert res.matched_trades == 5
    assert res.unmatched_trades == 0
    assert res.observed_expectancy_r == pytest.approx(2.0)
    assert 0.0 < res.null_drift_p_expectancy <= 1.0
    assert res.n_week_clusters == 1

    # Window outside local bars yields 0 matched trades (proves local window is honored)
    res_empty = evaluate_random_entry_baseline_lift(
        bars,
        trades,
        cost_cfg,
        label="STOXX50_empty",
        start_date="2023-01-09",
        end_date="2023-01-13",
        n_permutations=100,
        n_cluster_boot=100,
        seed=42,
        local_clock_fn=clock_fn,
        spread_fn=spread_fn,
        entry_window_local_min=(60, 120),  # 01:00..02:00 CET
    )
    assert res_empty.matched_trades == 0


def test_basket_baseline_lift_three_synthetic_legs() -> None:
    import math

    from quant_lab.strategies.base import TradeRecord
    from quant_lab.validation.baseline_lift import (
        evaluate_basket_random_entry_baseline_lift,
        evaluate_random_entry_baseline_lift,
    )

    def _build_leg(
        symbol: str,
        utc_open_hour: int,
        open_spread: float,
        session_spread: float,
        days: tuple[int, ...],
        realized_rs: list[float],
    ) -> dict[str, object]:
        spec = LOCAL_SESSION_SPECS[symbol]  # type: ignore[index]
        clock_fn = make_local_clock_fn(spec)
        spread_fn = make_local_spread_fn(spec, open_spread=open_spread, session_spread=session_spread)
        cost_cfg = cost_config_for_symbol(symbol)  # type: ignore[arg-type]
        rows: list[tuple[int, float, float, float, float, float]] = []
        trades: list[TradeRecord] = []
        for idx, (day, rr) in enumerate(zip(days, realized_rs)):
            base_ms = _utc_ms(2023, 1, day, utc_open_hour, 0)
            for step in range(28):
                ts = base_ms + step * 15 * 60 * 1000
                px = 4000.0 + (step if idx % 2 == 0 else -0.5 * step)
                rows.append((ts, px, px + 4.0, px - 4.0, px + 0.5, 100.0))
            entry_ts = base_ms + 2 * 15 * 60 * 1000
            exit_ts = base_ms + 12 * 15 * 60 * 1000
            day_id = clock_fn(entry_ts)[0]
            trades.append(
                TradeRecord(
                    trade_id=f"{symbol}_{idx}",
                    side="Long" if idx % 2 == 0 else "Short",
                    grade="A+",
                    session_block="LONDON",
                    trade_num_in_day=1,
                    entry_ts_ms=entry_ts,
                    exit_ts_ms=exit_ts,
                    qt_day_id=day_id,
                    entry_price=4000.0,
                    exit_price=4000.0 + rr * 10.0,
                    sl_price=3990.0,
                    tp_price=4020.0,
                    sl_points=10.0,
                    target_rr=2.0,
                    risk_usd=250.0,
                    pnl_usd=250.0 * rr,
                    realized_r=rr,
                    exit_reason="TP" if rr > 0 else "SL",
                )
            )
        return {
            "label": symbol,
            "trades": trades,
            "bars": _make_bars_df(rows),
            "cost_cfg": cost_cfg,
            "start_date": "2023-01-09",
            "end_date": "2023-01-20",
            "local_clock_fn": clock_fn,
            "spread_fn": spread_fn,
            "entry_window_local_min": (spec.cash_open_min + 30, spec.entry_end_min),
            "management_mode": "set_and_forget",
        }

    legs = [
        _build_leg("STOXX50", 8, 2.0, 1.5, (9, 10), [2.0, -1.0]),
        _build_leg("FTSE100", 8, 2.0, 1.5, (9, 10, 16), [1.5, 2.0, -0.5]),
        _build_leg("NK225", 0, 12.0, 8.0, (9, 10, 11, 16, 17), [2.0, 1.0, -1.0, 1.5, 0.5]),
    ]

    basket = evaluate_basket_random_entry_baseline_lift(
        legs,
        n_permutations=100,
        seed=42,
        label="test_basket",
    )

    assert basket["label"] == "test_basket"
    assert basket["n_permutations"] == 100
    assert basket["total_matched_trades"] == 10
    assert len(basket["per_market"]) == 3
    assert set(basket["per_market"].keys()) == {"STOXX50", "FTSE100", "NK225"}
    assert 0.0 < basket["null_drift_p_expectancy"] <= 1.0

    ci_lo, ci_hi = basket["null_drift_lift_ci95"]
    assert math.isfinite(ci_lo) and math.isfinite(ci_hi)
    assert ci_lo <= ci_hi

    # Check exact trade-count-weighted pooling vs standalone per-leg results with seed + idx * 1009
    weights = [2, 3, 5]
    standalone = [
        evaluate_random_entry_baseline_lift(
            leg["bars"],  # type: ignore[arg-type]
            leg["trades"],  # type: ignore[arg-type]
            leg["cost_cfg"],  # type: ignore[arg-type]
            label=leg["label"],  # type: ignore[arg-type]
            start_date=leg["start_date"],  # type: ignore[arg-type]
            end_date=leg["end_date"],  # type: ignore[arg-type]
            n_permutations=100,
            seed=42 + idx * 1009,
            local_clock_fn=leg["local_clock_fn"],  # type: ignore[arg-type]
            spread_fn=leg["spread_fn"],  # type: ignore[arg-type]
            entry_window_local_min=leg["entry_window_local_min"],  # type: ignore[arg-type]
            management_mode=leg["management_mode"],  # type: ignore[arg-type]
        )
        for idx, leg in enumerate(legs)
    ]
    expected_obs = sum(w * s.observed_expectancy_r for w, s in zip(weights, standalone)) / 10.0
    expected_null = sum(w * s.null_drift_mean_expectancy_r for w, s in zip(weights, standalone)) / 10.0
    assert basket["observed_expectancy_r"] == pytest.approx(expected_obs)
    assert basket["null_drift_mean_expectancy_r"] == pytest.approx(expected_null)
    assert basket["null_drift_lift_r"] == pytest.approx(expected_obs - expected_null)


def test_cost_model_overlay_rejects_local_spread_fn_with_incremental_spread() -> None:
    from quant_lab.engine.cost_model import CostModel
    from quant_lab.strategies.base import TradeRecord

    spread_fn = make_local_spread_fn(LOCAL_SESSION_SPECS["STOXX50"], 2.0, 1.5)
    entry_ts = _utc_ms(2023, 1, 10, 8, 30)
    exit_ts = _utc_ms(2023, 1, 10, 10, 0)
    trade = TradeRecord(
        trade_id="T_OVERLAY",
        side="Long",
        grade="A+",
        session_block="LONDON",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts,
        exit_ts_ms=exit_ts,
        qt_day_id=make_local_clock_fn(LOCAL_SESSION_SPECS["STOXX50"])(entry_ts)[0],
        entry_price=4000.0,
        exit_price=4020.0,
        sl_price=3990.0,
        tp_price=4020.0,
        sl_points=10.0,
        target_rr=2.0,
        risk_usd=250.0,
        pnl_usd=500.0,
        realized_r=2.0,
        exit_reason="TP",
    )

    cm_stressed = CostModel(cost_config_for_symbol("STOXX50", stress_multiplier=1.5), spread_fn=spread_fn)
    with pytest.raises(ValueError, match="apply_cost_overlay_to_trades with spread_fn"):
        cm_stressed.apply_cost_overlay_to_trades([trade], include_spread=True)

    # Disabling incremental spread still works cleanly
    out = cm_stressed.apply_cost_overlay_to_trades([trade], include_spread=False)
    assert len(out) == 1
    assert out[0].costs_pts > 0.0

    # At 1.0x (spread_factor == 0.0) no spread lookup is performed, so it does not raise
    cm_1x = CostModel(cost_config_for_symbol("STOXX50", stress_multiplier=1.0), spread_fn=spread_fn)
    out_1x = cm_1x.apply_cost_overlay_to_trades([trade], include_spread=True)
    assert len(out_1x) == 1


def test_simulator_swap_pts_uses_local_clock_day_id() -> None:
    from quant_lab.config import StrategyConfig
    from quant_lab.engine.sessions import qt_day_id_from_ts_ms
    from quant_lab.engine.simulator import BacktestSimulator, _OpenPosition

    nk_spec = LOCAL_SESSION_SPECS["NK225"]
    nk_clock = make_local_clock_fn(nk_spec)
    cost_cfg = CostConfig(
        spread_ny_am=8.0,
        spread_ny_open=12.0,
        spread_ny_pm=8.0,
        commission_rt_pts=2.0,
        slippage_per_side_pts=3.0,
        stress_multiplier=1.0,
        spread_london=8.0,
        swap_bps_per_night=1.0,
    )
    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(),
        cost_cfg=cost_cfg,
        allow_overnight=True,
        local_clock_fn=nk_clock,
    )

    # 2023-01-10 00:30 UTC = 09:30 JST (day D) | 2023-01-09 19:30 NY (QT day D)
    entry_ts = _utc_ms(2023, 1, 10, 0, 30)
    # 2023-01-10 15:30 UTC = 2023-01-11 00:30 JST (day D+1) | 2023-01-10 10:30 NY (still same QT day!)
    exit_ts = _utc_ms(2023, 1, 10, 15, 30)
    entry_local_day = nk_clock(entry_ts)[0]
    exit_local_day = nk_clock(exit_ts)[0]
    assert exit_local_day - entry_local_day == 1
    assert qt_day_id_from_ts_ms(exit_ts) - entry_local_day != 1

    pos = _OpenPosition(
        trade_id="T_SWAP",
        side="Long",
        grade="A+",
        session_block="ASIA",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts,
        qt_day_id=entry_local_day,
        entry_price=30_000.0,
        initial_sl=29_800.0,
        current_sl=29_800.0,
        tp_price=30_400.0,
        sl_points=200.0,
        target_rr=2.0,
        risk_usd=250.0,
        initial_units=1.25,
        remaining_units=1.25,
        htf_reaction_kind="STUB",
        target_kind="RR",
        entry_half_spread=6.0,
        entry_slippage=3.0,
    )
    # 1 night at 1 bp on 30,000 = 3.0 pts (would be wrong if mixed with NY QT day id)
    assert sim._swap_pts_for_close(pos, exit_ts) == pytest.approx(3.0)


def test_baseline_lift_requires_entry_window_local_min_with_local_clock_fn() -> None:
    from quant_lab.validation.baseline_lift import evaluate_random_entry_baseline_lift

    spec = LOCAL_SESSION_SPECS["STOXX50"]
    clock_fn = make_local_clock_fn(spec)
    bars = _make_bars_df([(_utc_ms(2023, 1, 9, 8, 0), 4000.0, 4005.0, 3995.0, 4002.0, 100.0)])

    with pytest.raises(ValueError, match="entry_window_local_min is required"):
        evaluate_random_entry_baseline_lift(
            bars,
            [],
            cost_config_for_symbol("STOXX50"),
            label="missing_local_window",
            start_date="2023-01-09",
            end_date="2023-01-13",
            n_permutations=100,
            n_cluster_boot=100,
            seed=42,
            local_clock_fn=clock_fn,
        )

