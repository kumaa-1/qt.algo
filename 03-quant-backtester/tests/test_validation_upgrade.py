"""Unit tests for overfitting diagnostics, random-entry baseline lift, and stress MC."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from quant_lab.config import CostConfig, PropConfig
from quant_lab.engine.sessions import get_us_eastern_offset
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.baseline_lift import evaluate_random_entry_baseline_lift
from quant_lab.validation.data_splits import OOSLockError
from quant_lab.validation.metrics import deflated_sharpe_ratio
from quant_lab.validation.overfitting import (
    combinatorial_purged_cv_pbo,
    effective_num_trials,
    min_track_record_length,
    probabilistic_sharpe_ratio,
    romano_wolf_stepdown,
)
from quant_lab.validation.prop_simulator import PropSimulator, prop_config_preset


def _ny_to_utc_ms(date_str: str, hour: int, minute: int) -> int:
    # Approximate UTC timestamp then adjust cleanly via canonical US Eastern offset.
    base_sec = int(pd.Timestamp(f"{date_str} {hour:02d}:{minute:02d}:00", tz="UTC").timestamp())
    est_sec = base_sec + 5 * 3600
    offset = get_us_eastern_offset(est_sec)
    utc_sec = base_sec - offset * 3600
    return utc_sec * 1000


def _make_synthetic_m15_bars(
    dates: list[str],
    directions: list[int],
    *,
    base_price: float = 4000.0,
    drift_per_bar: float = 1.5,
) -> pd.DataFrame:
    rows: list[dict[str, float | int]] = []
    for d_str, direction in zip(dates, directions):
        price = base_price
        for ny_min in range(570, 990, 15):  # 09:30 .. 16:15 NY
            h, m = divmod(ny_min, 60)
            ts_ms = _ny_to_utc_ms(d_str, h, m)
            o = price
            # Strong clean directional move starting at 10:00 NY (600) so oracle wins reliably
            step = drift_per_bar * direction if ny_min >= 600 else 0.0
            c = o + step
            hi = max(o, c) + 0.5
            lo = min(o, c) - 0.5
            rows.append(
                {
                    "ts_ms": ts_ms,
                    "open": o,
                    "high": hi,
                    "low": lo,
                    "close": c,
                    "volume": 100.0,
                }
            )
            price = c
    return pd.DataFrame(rows)


def _make_trade(
    trade_id: str,
    qt_day_id: int,
    entry_ts_ms: int,
    exit_ts_ms: int,
    side: str,
    realized_r: float,
    *,
    sl_points: float = 10.0,
    target_rr: float = 2.0,
    mae_pts: float = 5.0,
    risk_usd: float = 500.0,
) -> TradeRecord:
    return TradeRecord(
        trade_id=trade_id,
        side=side,  # type: ignore[arg-type]
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts_ms,
        exit_ts_ms=exit_ts_ms,
        qt_day_id=qt_day_id,
        entry_price=4000.0,
        exit_price=4000.0 + (sl_points * realized_r if side == "Long" else -sl_points * realized_r),
        sl_price=4000.0 - sl_points if side == "Long" else 4000.0 + sl_points,
        tp_price=4000.0 + sl_points * target_rr if side == "Long" else 4000.0 - sl_points * target_rr,
        sl_points=sl_points,
        target_rr=target_rr,
        risk_usd=risk_usd,
        pnl_usd=risk_usd * realized_r,
        realized_r=realized_r,
        mae_pts=mae_pts,
        exit_reason="TP" if realized_r > 0 else "SL",
    )


def test_psr_and_min_trl_analytical_and_monotonic_in_trials() -> None:
    rng = np.random.default_rng(123)
    returns = rng.normal(loc=0.0012, scale=0.01, size=1000)

    psr = probabilistic_sharpe_ratio(returns, sr_benchmark=0.0)
    dsr_1 = deflated_sharpe_ratio(returns, n_trials=1, sr_benchmark=0.0)
    assert psr == pytest.approx(dsr_1, abs=1e-12)
    assert 0.90 < psr < 1.0

    m1 = min_track_record_length(returns, n_trials=1, confidence=0.95)
    m5 = min_track_record_length(returns, n_trials=5, confidence=0.95, sr_trials_std=0.02)
    m20 = min_track_record_length(returns, n_trials=20, confidence=0.95, sr_trials_std=0.02)
    assert math.isfinite(m1["min_trl_days"])
    assert math.isfinite(m5["min_trl_days"])
    assert math.isfinite(m20["min_trl_days"])
    assert m1["min_trl_days"] < m5["min_trl_days"] < m20["min_trl_days"]
    assert m1["psr_or_dsr"] == pytest.approx(psr, abs=1e-12)
    assert m1["min_trl_years"] == pytest.approx(m1["min_trl_days"] / 252.0, abs=1e-12)

    bad = min_track_record_length(returns, sr_benchmark=0.5)
    assert math.isinf(bad["min_trl_days"])
    assert math.isinf(bad["min_trl_years"])
    assert bad["sufficient_sample"] is False


def test_effective_num_trials_bounds() -> None:
    rng = np.random.default_rng(7)
    base = rng.normal(0.0, 0.01, size=200)
    identical = np.column_stack([base * (i + 1) for i in range(8)])
    res_id = effective_num_trials(identical)
    assert res_id["n_raw"] == 8
    assert res_id["n_active"] == 8
    assert res_id["n_eff"] == pytest.approx(1.0, abs=1e-6)
    assert res_id["mean_offdiag_corr"] == pytest.approx(1.0, abs=1e-6)

    # Exact orthogonal columns constructed via QR decomposition
    q_mat, _ = np.linalg.qr(rng.normal(0.0, 1.0, size=(200, 6)))
    q_mat = q_mat - q_mat.mean(axis=0, keepdims=True)
    # Re-orthogonalize after centering
    q_orth, _ = np.linalg.qr(q_mat)
    res_orth = effective_num_trials(q_orth)
    assert res_orth["n_eff"] == pytest.approx(6.0, abs=1e-6)


def test_cscv_pbo_noise_vs_planted_alpha_and_purge_separation() -> None:
    rng = np.random.default_rng(2025)
    noise = rng.normal(0.0, 0.01, size=(200, 10))
    res_noise = combinatorial_purged_cv_pbo(noise, n_groups=10, purge_days=1)
    assert res_noise.n_combinations == 252
    assert 0.25 <= res_noise.pbo <= 0.85
    assert math.isfinite(res_noise.median_logit)

    planted = noise.copy()
    planted[:, 3] = rng.normal(0.004, 0.008, size=200)
    res_alpha = combinatorial_purged_cv_pbo(planted, n_groups=10, purge_days=1)
    assert res_alpha.pbo < 0.15
    assert res_alpha.prob_oos_loss < 0.10
    assert res_alpha.mean_oos_sr > 1.5

    with pytest.raises(ValueError, match="even integer >= 4"):
        combinatorial_purged_cv_pbo(noise, n_groups=5)
    with pytest.raises(ValueError, match="even integer >= 4"):
        combinatorial_purged_cv_pbo(noise, n_groups=2)


def test_romano_wolf_stepdown_detects_planted_alpha_and_preserves_monotonicity() -> None:
    rng = np.random.default_rng(99)
    mat = rng.normal(0.0, 0.01, size=(400, 10))
    mat[:, 2] = rng.normal(0.0035, 0.009, size=400)

    res = romano_wolf_stepdown(mat, n_bootstrap=500, block_length=5.0, seed=42)
    raw_p = np.array(res["raw_pvalues"])
    rw_p = np.array(res["rw_adjusted_pvalues"])
    order = res["order"]

    assert rw_p[2] < 0.05
    noise_cols = [i for i in range(10) if i != 2]
    assert np.all(rw_p[noise_cols] > 0.05)
    assert np.all(rw_p >= raw_p - 1e-12)
    # Adjusted p-values must be non-decreasing along descending t-stat order.
    ordered_rw = rw_p[order]
    assert np.all(np.diff(ordered_rw) >= -1e-12)


def test_baseline_lift_oos_guard_and_skill_vs_random_detection() -> None:
    dates = pd.bdate_range("2023-10-02", periods=30).strftime("%Y-%m-%d").tolist()
    directions = [1 if i % 2 == 0 else -1 for i in range(len(dates))]
    bars = _make_synthetic_m15_bars(dates, directions, base_price=4000.0, drift_per_bar=1.5)
    cost_cfg = CostConfig(
        spread_ny_am=0.2,
        spread_ny_open=0.3,
        spread_ny_pm=0.2,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )

    with pytest.raises(OOSLockError):
        evaluate_random_entry_baseline_lift(
            bars,
            [],
            cost_cfg,
            start_date="2023-10-02",
            end_date="2025-06-01",
        )

    oracle_trades: list[TradeRecord] = []
    random_trades: list[TradeRecord] = []
    rng = np.random.default_rng(11)
    for i, (d_str, direction) in enumerate(zip(dates, directions)):
        en_ms = _ny_to_utc_ms(d_str, 10, 0)
        ex_ms = _ny_to_utc_ms(d_str, 12, 0)
        qt_day = (en_ms // 1000 + get_us_eastern_offset(en_ms // 1000) * 3600 + 21600) // 86400
        oracle_trades.append(
            _make_trade(
                f"O_{i}",
                qt_day,
                en_ms,
                ex_ms,
                "Long" if direction > 0 else "Short",
                realized_r=2.0,
                sl_points=10.0,
                target_rr=2.0,
            )
        )
        rand_side = "Long" if rng.random() < 0.5 else "Short"
        rand_r = 2.0 if (rand_side == "Long") == (direction > 0) else -1.0
        random_trades.append(
            _make_trade(
                f"R_{i}",
                qt_day,
                en_ms,
                ex_ms,
                rand_side,
                realized_r=rand_r,
                sl_points=10.0,
                target_rr=2.0,
            )
        )

    res_oracle = evaluate_random_entry_baseline_lift(
        bars,
        oracle_trades,
        cost_cfg,
        label="oracle",
        entry_window_ny_min=(600, 720),
        eod_flat_min_ny=945,
        management_mode="be_1r",
        early_close_eod=True,
        start_date=dates[0],
        end_date=dates[-1],
        n_permutations=400,
        n_cluster_boot=400,
        seed=42,
    )
    assert res_oracle.matched_trades == len(dates)
    assert res_oracle.unmatched_trades == 0
    assert res_oracle.null_50_50_p_expectancy < 0.02
    assert res_oracle.null_50_50_lift_ci95[0] > 0.0
    assert res_oracle.null_drift_p_expectancy < 0.02

    res_rand = evaluate_random_entry_baseline_lift(
        bars,
        random_trades,
        cost_cfg,
        label="random",
        entry_window_ny_min=(600, 720),
        eod_flat_min_ny=945,
        management_mode="set_and_forget",
        early_close_eod=True,
        start_date=dates[0],
        end_date=dates[-1],
        n_permutations=400,
        n_cluster_boot=400,
        seed=42,
    )
    assert res_rand.null_50_50_p_expectancy > 0.10


def test_baseline_lift_early_close_flattens_at_1245_ny() -> None:
    # 2023-11-24 is Black Friday (CME 12:45 NY early close); huge adverse spike at 14:00 NY must NOT trigger SL.
    d_str = "2023-11-24"
    rows: list[dict[str, float | int]] = []
    for ny_min in range(600, 960, 15):
        h, m = divmod(ny_min, 60)
        ts_ms = _ny_to_utc_ms(d_str, h, m)
        if ny_min < 765:  # 10:00 .. 12:30 NY flat at 4000
            o, hi, lo, c = 4000.0, 4001.0, 3999.0, 4000.0
        else:  # 12:45 NY onward crashes hard (must already be flattened at 12:45 open = 4000!)
            o, hi, lo, c = 4000.0, 4000.0, 3800.0, 3800.0
        rows.append({"ts_ms": ts_ms, "open": o, "high": hi, "low": lo, "close": c, "volume": 100.0})
    bars = pd.DataFrame(rows)
    cost_cfg = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    en_ms = _ny_to_utc_ms(d_str, 10, 0)
    qt_day = (en_ms // 1000 + get_us_eastern_offset(en_ms // 1000) * 3600 + 21600) // 86400
    t = _make_trade("BF_1", qt_day, en_ms, en_ms + 3600_000, "Long", realized_r=0.0, sl_points=10.0)
    res = evaluate_random_entry_baseline_lift(
        bars,
        [t],
        cost_cfg,
        entry_window_ny_min=(600, 615),
        eod_flat_min_ny=945,
        early_close_eod=True,
        start_date=d_str,
        end_date=d_str,
        n_permutations=50,
        n_cluster_boot=50,
    )
    # Flattens at 12:45 NY open (0.0R), never hitting the 13:00+ crash (-1.0R).
    assert res.null_50_50_mean_expectancy_r == pytest.approx(0.0, abs=1e-9)


def test_prop_simulator_block_bootstrap_fat_tail_and_backward_compat() -> None:
    preset_swing = prop_config_preset("ftmo_swing", n_simulations=100, seed=7)
    assert preset_swing.daily_dd_pct == 5.0
    assert preset_swing.static_max_dd_pct == 10.0
    assert preset_swing.p1_target_pct == 10.0
    assert preset_swing.p2_target_pct == 5.0

    preset_fn = prop_config_preset("fundednext_2step", n_simulations=100, seed=7)
    assert preset_fn.daily_dd_pct == 5.0
    assert preset_fn.static_max_dd_pct == 10.0
    assert preset_fn.p1_target_pct == 8.0
    assert preset_fn.p2_target_pct == 5.0

    # Clustered drawdown block (14 consecutive -1R days) followed by winning block (20 +1R days)
    trades: list[TradeRecord] = []
    base_dates = pd.bdate_range("2023-01-02", periods=34).strftime("%Y-%m-%d").tolist()
    for i, d_str in enumerate(base_dates):
        en_ms = _ny_to_utc_ms(d_str, 10, 0)
        ex_ms = _ny_to_utc_ms(d_str, 11, 0)
        qt_day = (en_ms // 1000 + get_us_eastern_offset(en_ms // 1000) * 3600 + 21600) // 86400
        r_val = -1.0 if i < 14 else 1.0
        trades.append(
            _make_trade(
                f"T_{i}",
                qt_day,
                en_ms,
                ex_ms,
                "Long",
                realized_r=r_val,
                sl_points=10.0,
                mae_pts=10.0 if r_val < 0 else 2.0,
            )
        )

    sim = PropSimulator(PropConfig(n_simulations=4000, seed=42))
    s_default = sim.simulate_from_trades(trades, risk_pcts=(1.0,), max_challenge_days=200)[0]
    s_explicit = sim.simulate_from_trades(
        trades,
        risk_pcts=(1.0,),
        max_challenge_days=200,
        block_length=1.0,
        fat_tail_df=None,
    )[0]
    assert s_default == s_explicit

    s_block = sim.simulate_from_trades(
        trades,
        risk_pcts=(1.0,),
        max_challenge_days=200,
        block_length=15.0,
        fat_tail_df=None,
    )[0]
    assert s_block.blowup_rate > s_default.blowup_rate

    s_fat1 = sim.simulate_from_trades(
        trades,
        risk_pcts=(1.0,),
        max_challenge_days=200,
        block_length=5.0,
        fat_tail_df=3.5,
    )[0]
    s_fat2 = sim.simulate_from_trades(
        trades,
        risk_pcts=(1.0,),
        max_challenge_days=200,
        block_length=5.0,
        fat_tail_df=3.5,
    )[0]
    assert s_fat1 == s_fat2

    with pytest.raises(ValueError, match="block_length"):
        sim.simulate_from_trades(trades, risk_pcts=(1.0,), block_length=0.5)
    with pytest.raises(ValueError, match="fat_tail_df"):
        sim.simulate_from_trades(trades, risk_pcts=(1.0,), fat_tail_df=2.0)
