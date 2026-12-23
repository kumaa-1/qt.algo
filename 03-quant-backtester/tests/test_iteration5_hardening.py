"""Regression tests for Iteration 5 engine hardening, bug fixes, and scale-invariant Daily ATR."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.htf import HTFAggregator
from quant_lab.engine.sessions import SessionTracker, is_eod_flat_time
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.reports.tearsheet import evaluate_promotion_gates
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.metrics import compute_metrics
from quant_lab.validation.prop_simulator import (
    PropSimSummary,
    PropSimulator,
    compute_inactivity_stats,
)
from quant_lab.validation.registry import ExperimentRegistry


def _ny_edt_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 4 * 3600) * 1000


def _row(
    y: int,
    m: int,
    d: int,
    hh: int,
    mm: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    v: float = 100.0,
) -> dict[str, float | int]:
    return {
        "ts_ms": _ny_edt_ms(y, m, d, hh, mm),
        "open": o,
        "high": h,
        "low": lo,
        "close": c,
        "volume": v,
    }


def _seed_day_and_long_trigger(day: tuple[int, int, int]) -> list[dict[str, float | int]]:
    y, m, d = day
    prev_d = d - 1
    return [
        _row(y, m, prev_d - 1, 18, 0, 19050.0, 19200.0, 18950.0, 19050.0),
        _row(y, m, prev_d, 18, 0, 19070.0, 19090.0, 19050.0, 19070.0),
        _row(y, m, d, 0, 0, 19100.0, 19085.0, 19055.0, 19072.0),
        _row(y, m, d, 6, 0, 19072.0, 19080.0, 19060.0, 19072.0),
        _row(y, m, d, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0),
        _row(y, m, d, 7, 45, 19069.0, 19070.0, 19041.0, 19062.0),
        _row(y, m, d, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0),
        _row(y, m, d, 8, 15, 19057.0, 19071.0, 19056.0, 19070.0),
    ]


def test_stop_bar_mae_clamped_and_entry_gap_resizes_units() -> None:
    cfg = StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)
    zero_cost = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    rows = _seed_day_and_long_trigger((2024, 7, 8))
    # Entry bar opens +10 pts higher (19080 vs 19070 signal close) and suffers a giant -250pt CPI spike!
    # Actual SL distance = 19080 - 19040 = 40.0 pts (not stale 30.0 pts).
    rows.append(_row(2024, 7, 8, 8, 30, 19080.0, 19085.0, 18830.0, 18840.0))

    res = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(pd.DataFrame(rows))
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.exit_reason == "SL"
    assert t.sl_points == pytest.approx(40.0)
    assert t.realized_r == pytest.approx(-1.0)  # Re-sized off actual 40pt SL!
    assert t.mae_pts == pytest.approx(40.0)  # Clamped to SL exit, NOT 250.0 pts (6.25R phantom)!


def test_unexpected_non_holiday_rollover_flattens_causally_at_next_bar_open() -> None:
    cfg = StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)
    zero_cost = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    # 2024-07-08 is NOT a holiday, yet feed drops after 12:45 and jumps to 2024-07-09 00:00 at 19010.0.
    rows = _seed_day_and_long_trigger((2024, 7, 8))
    rows.append(_row(2024, 7, 8, 8, 30, 19070.0, 19085.0, 19065.0, 19080.0))
    rows.append(_row(2024, 7, 8, 12, 45, 19080.0, 19095.0, 19078.0, 19090.0))
    rows.append(_row(2024, 7, 9, 0, 0, 19010.0, 19020.0, 19005.0, 19015.0))

    res = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(pd.DataFrame(rows))
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.exit_reason == "EOD_FLAT"
    assert t.exit_ts_ms == _ny_edt_ms(2024, 7, 9, 0, 0)
    assert t.exit_price == pytest.approx(19010.0)  # Causal next-bar open, NOT retroactive 19090.0!


def test_early_close_calendar_triggers_1245_ny() -> None:
    assert is_eod_flat_time("2024-06-19", 764, early_close_eod=True) is False
    assert is_eod_flat_time("2024-06-19", 765, early_close_eod=True) is True
    assert is_eod_flat_time("2024-06-19", 765, early_close_eod=False) is False
    assert is_eod_flat_time("2024-07-08", 765, early_close_eod=True) is False
    assert is_eod_flat_time("2024-07-08", 960, early_close_eod=True) is True


def test_htf_bar_close_commits_on_45_without_double_commit() -> None:
    t0 = _ny_edt_ms(2024, 7, 7, 18, 0)  # Aligned to both H1 and H4
    m15 = 15 * 60_000
    agg = HTFAggregator(StrategyConfig(htf_close_timing="bar_close", fractal_k=1, min_h1_fvg_pts=2.0))

    # First 3 M15 bars (18:00, 18:15, 18:30): H1 still open
    for i in range(3):
        agg.update(t0 + i * m15, 100.0, 102.0, 98.0, 101.0)
    assert agg.h1_bars_count() == 0

    # 18:45 M15 bar closes at 19:00 -> H1[0] commits IMMEDIATELY!
    agg.update(t0 + 3 * m15, 101.0, 103.0, 99.0, 102.0)
    assert agg.h1_bars_count() == 1
    assert agg.h4_bars_count() == 0

    # Next 19:00 bar starts H1[1] cleanly without double-committing H1[0]
    agg.update(t0 + 4 * m15, 102.0, 105.0, 101.0, 104.0)
    assert agg.h1_bars_count() == 1

    # Jump to 21:45 (final M15 bar of H4[0]): commits H1[1] (partial rollover on 21:45 bucket) + H1[2] + H4[0]
    agg.update(t0 + 15 * m15, 104.0, 106.0, 103.0, 105.0)
    assert agg.h4_bars_count() == 1

    # 22:00 bar starts H4[1] without double-committing H4[0]
    agg.update(t0 + 16 * m15, 105.0, 107.0, 104.0, 106.0)
    assert agg.h4_bars_count() == 1


def test_daily_atr14_scale_invariance_is_exact_under_price_rescaling() -> None:
    # Build 20 synthetic days + a clean setup on Day 21, then verify scaling ALL OHLC prices by 5.0x
    # produces identical signal, realized_r, and target_rr under `scale_mode="daily_atr", sl_cap_mode="atr_d1"`!
    rows_1x: list[dict[str, float | int]] = []
    tracker = SessionTracker()
    for d in range(1, 20):
        # 2024-06-01..19 (daily TR = 100.0)
        ts = _ny_edt_ms(2024, 6, d, 0, 0)
        rows_1x.append({"ts_ms": ts, "open": 4000.0, "high": 4050.0, "low": 3950.0, "close": 4000.0, "volume": 100.0})
        tracker.update(ts, 4000.0, 4050.0, 3950.0, 4000.0)
    assert tracker.daily_atr14() == pytest.approx(100.0)

    # Day 20 (2024-06-20) clean A+ Long setup with SL = 12.0 <= 0.25 * 100 = 25.0
    rows_1x.extend(
        [
            _row(2024, 6, 19, 18, 0, 4000.0, 4020.0, 3990.0, 4000.0),
            _row(2024, 6, 20, 0, 0, 4025.0, 4018.0, 3992.0, 4002.0),
            _row(2024, 6, 20, 6, 0, 4002.0, 4015.0, 3995.0, 4002.0),
            _row(2024, 6, 20, 7, 30, 4002.0, 4004.0, 4000.0, 4001.0),
            _row(2024, 6, 20, 7, 45, 4001.0, 4002.0, 3989.0, 3996.0),
            _row(2024, 6, 20, 8, 0, 3996.0, 3994.0, 3991.0, 3992.0),
            _row(2024, 6, 20, 8, 15, 3992.0, 4003.0, 3991.5, 4002.0),
            _row(2024, 6, 20, 8, 30, 4002.0, 4060.0, 4001.0, 4055.0),
        ]
    )

    df_1x = pd.DataFrame(rows_1x)
    df_5x = df_1x.copy()
    for col in ("open", "high", "low", "close"):
        df_5x[col] = df_5x[col] * 5.0

    cfg = StrategyConfig(
        scale_mode="daily_atr",
        sl_cap_mode="atr_d1",
        sl_cap_d1_atr_mult=0.25,
        htf_close_timing="bar_close",
        trade_b_setups=False,
        management_mode="be_1r",
        ny_am_entry_start_min=480,
        ny_pm_entry_end_min=870,
        min_rr=3.0,
    )
    zero_cost = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    res_1x = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(df_1x)
    res_5x = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(df_5x)

    assert len(res_1x.trades) == 1
    assert len(res_5x.trades) == 1
    assert res_1x.trades[0].exit_reason == "TP"
    assert res_5x.trades[0].exit_reason == "TP"
    assert res_5x.trades[0].sl_points == pytest.approx(res_1x.trades[0].sl_points * 5.0)
    assert res_5x.trades[0].realized_r == pytest.approx(res_1x.trades[0].realized_r)
    assert res_5x.trades[0].target_rr == pytest.approx(res_1x.trades[0].target_rr)


def test_conservative_missing_mae_inactivity_empirical_dsr_and_multiyear_gates(tmp_path: Path) -> None:
    # 1. Conservative missing-MAE catches -2.5R gap loss when all trades have mae_pts=0.0
    gap_trades = [
        TradeRecord(
            trade_id=f"T{i}",
            side="Long",
            grade="A+",
            session_block="NY_AM",
            trade_num_in_day=1,
            entry_ts_ms=1_704_204_000_000 + i * 35 * 86_400_000,
            exit_ts_ms=1_704_204_900_000 + i * 35 * 86_400_000,
            qt_day_id=19_724 + i * 35,
            entry_price=17000.0,
            exit_price=16950.0,
            sl_price=16980.0,
            tp_price=17060.0,
            sl_points=20.0,
            target_rr=3.0,
            risk_usd=500.0,
            pnl_usd=-1250.0 if i % 2 == 0 else 1500.0,
            realized_r=-2.5 if i % 2 == 0 else 3.0,
            exit_reason="SL" if i % 2 == 0 else "TP",
            mae_pts=0.0,
        )
        for i in range(6)
    ]
    sim = PropSimulator(PropConfig(n_simulations=500, seed=7))
    # At 2.0% risk, -2.5R loss = -5.0% > 4% daily DD -> high blowup; conservative MAE also guards pre-trade trough
    res_cons = sim.simulate_from_trades(gap_trades, risk_pcts=(2.0,), conservative_missing_mae=True)[0]
    assert res_cons.blowup_rate > 0.50

    inact = compute_inactivity_stats(gap_trades, horizon_days=126, n_simulations=1000, seed=7)
    assert inact["max_gap_cal_days"] == 35
    assert inact["gaps_ge_30d"] == 5
    assert inact["p_inactivity_breach"] > 0.90

    # 2. Empirical trial SR std from ExperimentRegistry lowers optimistic null DSR
    reg = ExperimentRegistry(tmp_path / "reg.jsonl")
    for idx, sr in enumerate([-0.5, 0.2, 0.8, 1.5, 1.8]):
        reg.log_run(run_type="selection", split="IS", params={"i": idx}, metrics={"sharpe_annual": sr}, tag=f"s{idx}")
    emp_std = reg.empirical_trial_sr_std()
    assert emp_std is not None and emp_std > 0.04
    assert reg.oos_run_count() == 0

    rng = np.random.default_rng(123)
    dr = pd.Series(rng.normal(0.0008, 0.01, size=500))
    m_null = compute_metrics([], dr, selection_trials=50, sr_trials_std=None)
    m_emp = compute_metrics([], dr, selection_trials=50, sr_trials_std=emp_std)
    assert m_emp["deflated_sharpe_ratio"] < m_null["deflated_sharpe_ratio"]

    # 3. Multi-year StrategyTune runs do NOT suppress G2/G7 (verified with real compute_regime_attribution!)
    from quant_lab.validation.regimes import compute_regime_attribution

    multi_yr_trades = [
        TradeRecord(
            trade_id="Y20", side="Long", grade="A+", session_block="NY_AM", trade_num_in_day=1,
            entry_ts_ms=1_580_000_000_000, exit_ts_ms=1_580_000_900_000, qt_day_id=18_287,
            entry_price=9000.0, exit_price=9020.0, sl_price=8980.0, tp_price=9060.0,
            sl_points=20.0, target_rr=3.0, risk_usd=500.0, pnl_usd=500.0, realized_r=1.0, exit_reason="TP",
        ),
        TradeRecord(
            trade_id="Y23", side="Long", grade="A+", session_block="NY_AM", trade_num_in_day=1,
            entry_ts_ms=1_680_000_000_000, exit_ts_ms=1_680_000_900_000, qt_day_id=19_444,
            entry_price=13000.0, exit_price=13060.0, sl_price=12980.0, tp_price=13060.0,
            sl_points=20.0, target_rr=3.0, risk_usd=500.0, pnl_usd=1500.0, realized_r=3.0, exit_reason="TP",
        ),
    ]
    real_regimes = compute_regime_attribution(multi_yr_trades)
    assert real_regimes["max_year_r_share"] == pytest.approx(0.75)
    assert real_regimes["passes_g7"] is False
    pass_prop = PropSimSummary(0.5, 0.95, 0.95, 0.90, 0.05, 0.50, 40.0, 0.04, 15.0, True)
    gates_5y_st = evaluate_promotion_gates(
        "WF",
        {"profit_factor": 1.61, "deflated_sharpe_ratio": 0.41, "by_grade": {}},
        pass_prop,
        stress2x_pf=1.32,
        regimes=real_regimes,
        is_strategytune=True,
    )
    assert gates_5y_st["G2"]["status"] == "FAIL"
    assert gates_5y_st["G7"]["status"] == "FAIL"
