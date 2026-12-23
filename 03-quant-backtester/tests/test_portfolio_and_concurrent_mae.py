"""Tests for PortfolioSimulator, concurrent overlapping MAE clustering, and generalized sensitivity."""

from pathlib import Path

import numpy as np
import pytest

from quant_lab.config import CostConfig, PortfolioConfig, PropConfig, QtQ1xConfig
from quant_lab.engine.portfolio import DroppedTrade, PortfolioResult, PortfolioSimulator
from quant_lab.engine.sessions import date_to_utc_ms, qt_day_date_str
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import OOSLockError
from quant_lab.validation.prop_simulator import PropSimulator
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.validation.sensitivity import run_sensitivity_grid


def _qt_day_id_from_date(date_str: str) -> int:
    """Return qt_day_id matching civil_from_days(qt_day_id) == date_str."""
    ms = date_to_utc_ms(date_str)
    return ms // 86_400_000


def _ny_ms(date_str: str, hour_utc: int, minute_utc: int = 0) -> int:
    """Return UTC epoch ms for date_str at hour_utc:minute_utc."""
    return date_to_utc_ms(date_str) + (hour_utc * 60 + minute_utc) * 60_000


def _make_trade(
    trade_id: str,
    date_str: str,
    entry_hour_utc: int,
    exit_hour_utc: int,
    *,
    entry_min_utc: int = 0,
    exit_min_utc: int = 0,
    realized_r: float = 1.0,
    sl_points: float = 20.0,
    mae_pts: float = 0.0,
    mfe_pts: float = 20.0,
    tp_price: float | None = 10040.0,
    exit_reason: str = "TP",
    grade: str = "A+",
    risk_usd: float = 500.0,
) -> TradeRecord:
    qt_day_id = _qt_day_id_from_date(date_str)
    assert qt_day_date_str(qt_day_id) == date_str
    return TradeRecord(
        trade_id=trade_id,
        side="Long",
        grade=grade,  # type: ignore[arg-type]
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_ny_ms(date_str, entry_hour_utc, entry_min_utc),
        exit_ts_ms=_ny_ms(date_str, exit_hour_utc, exit_min_utc),
        qt_day_id=qt_day_id,
        entry_price=10000.0,
        exit_price=10000.0 + realized_r * sl_points,
        sl_price=10000.0 - sl_points,
        tp_price=tp_price,
        sl_points=sl_points,
        target_rr=2.0,
        risk_usd=risk_usd,
        pnl_usd=realized_r * risk_usd,
        realized_r=realized_r,
        exit_reason=exit_reason,  # type: ignore[arg-type]
        mae_pts=mae_pts,
        mfe_pts=mfe_pts,
    )


def test_portfolio_merger_enforces_open_risk_cap_priority_and_daily_breaker() -> None:
    d1 = "2024-03-04"  # Monday
    d2 = "2024-03-05"  # Tuesday
    d3 = "2024-03-06"  # Wednesday

    # Deliberately scramble dict insertion order to confirm tie_break_order governs ties.
    leg_trades = {
        "QT_TDO_MR:SP500": [
            _make_trade("t1", d1, 14, 15, realized_r=1.0),
            # Opens while d1 15:00-16:00 trade is still open; realized day loss is only -$350.
            _make_trade("t2", d1, 15, 16, entry_min_utc=15, exit_min_utc=15, realized_r=0.0, exit_reason="EOD_FLAT"),
        ],
        "QT_TDO_MR:NAS100": [
            _make_trade("t1", d1, 14, 15, realized_r=1.0),
            # Opens exactly when the 14:00-15:00 pair closes causally (-$1,050 + $700 = -$350 > -$2,000).
            # Realizing -$1,750 at 16:00 pushes day PnL to -$2,100 <= -$2,000 breaker.
            _make_trade("t2", d1, 15, 16, realized_r=-5.0, exit_reason="SL"),
        ],
        "QT_Q1X:SP500": [
            _make_trade("t1", d1, 14, 15, realized_r=2.0),
            _make_trade("t2", d2, 14, 15, realized_r=1.0),
            _make_trade("t3", d3, 14, 15, realized_r=-1.0, exit_reason="SL"),
        ],
        "QT_Q1X:NAS100": [
            _make_trade("t1", d1, 14, 15, realized_r=-3.0, tp_price=None, exit_reason="EOD_FLAT"),
            # Blocked by DAILY_BREAKER after 16:00 loss hits -$2,100 on d1.
            _make_trade("t2", d1, 16, 17, realized_r=2.0),
            # Next day resets breaker and admits again.
            _make_trade("t3", d2, 14, 15, realized_r=2.0),
            _make_trade("t4", d3, 14, 15, realized_r=1.0),
        ],
    }

    cfg = PortfolioConfig(
        starting_balance=100_000.0,
        per_leg_risk_pct=0.35,
        max_open_risk_pct=1.0,
        portfolio_daily_breaker_pct=2.0,
    )
    sim = PortfolioSimulator(cfg)
    result = sim.merge(leg_trades, start_date=d1, end_date=d3)

    assert isinstance(result, PortfolioResult)

    admitted_ids = [t.trade_id for t in result.trades]
    assert admitted_ids == [
        "QT_Q1X:NAS100__t1",
        "QT_Q1X:SP500__t1",
        "QT_TDO_MR:NAS100__t2",
        "QT_TDO_MR:SP500__t2",
        "QT_Q1X:NAS100__t3",
        "QT_Q1X:SP500__t2",
        "QT_Q1X:NAS100__t4",
        "QT_Q1X:SP500__t3",
    ]
    assert len(admitted_ids) == len(set(admitted_ids))

    # tp_price=None must pass through cleanly, and risk/PnL must be rescaled to 0.35% ($350).
    nas_t1 = result.trades[0]
    assert nas_t1.tp_price is None
    assert nas_t1.risk_usd == pytest.approx(350.0)
    assert nas_t1.pnl_usd == pytest.approx(-1050.0)
    assert nas_t1.realized_r == pytest.approx(-3.0)

    # Verify dropped trades and exact reasons.
    dropped_map = {(d.leg, d.trade.trade_id): d.reason for d in result.dropped_trades}
    assert dropped_map == {
        ("QT_TDO_MR:NAS100", "t1"): "MAX_OPEN_RISK",
        ("QT_TDO_MR:SP500", "t1"): "MAX_OPEN_RISK",
        ("QT_Q1X:NAS100", "t2"): "DAILY_BREAKER",
    }
    assert all(isinstance(d, DroppedTrade) for d in result.dropped_trades)

    # Verify daily returns across d1, d2, d3.
    # d1: (-3 + 2 - 5 + 0) * 350 = -2100 (-0.021)
    # d2: (2 + 1) * 350 = +1050 (+0.0105)
    # d3: (1 - 1) * 350 = 0.0
    assert list(result.daily_returns.index) == [d1, d2, d3]
    np.testing.assert_allclose(
        result.daily_returns.to_numpy(),
        np.array([-0.021, 0.0105, 0.0]),
        atol=1e-12,
    )

    # Verify correlation matrix: 1.0 diagonal, exact Pearson off-diagonal, 0.0 for zero-variance leg.
    corr = result.correlation_matrix
    assert set(corr.keys()) == set(leg_trades.keys())
    for leg in leg_trades:
        assert corr[leg][leg] == pytest.approx(1.0)
        for other in leg_trades:
            assert np.isfinite(corr[leg][other])

    expected_nas_sp_corr = float(
        np.corrcoef(
            np.array([-3.0 * 350.0, 2.0 * 350.0, 1.0 * 350.0]) / 100_000.0,
            np.array([2.0 * 350.0, 1.0 * 350.0, -1.0 * 350.0]) / 100_000.0,
        )[0, 1]
    )
    assert corr["QT_Q1X:NAS100"]["QT_Q1X:SP500"] == pytest.approx(expected_nas_sp_corr)
    assert corr["QT_Q1X:SP500"]["QT_Q1X:NAS100"] == pytest.approx(expected_nas_sp_corr)
    # QT_TDO_MR:SP500 only admitted a 0.0R trade -> zero variance -> 0.0, never NaN.
    assert corr["QT_TDO_MR:SP500"]["QT_Q1X:NAS100"] == 0.0
    assert corr["QT_Q1X:NAS100"]["QT_TDO_MR:SP500"] == 0.0

    # Verify per_leg_summary fields.
    assert result.per_leg_summary["QT_Q1X:NAS100"] == {
        "admitted": 3,
        "dropped": 1,
        "total_r": pytest.approx(0.0),
        "net_pnl_usd": pytest.approx(0.0),
        "profit_factor": pytest.approx(1.0),
    }
    assert result.per_leg_summary["QT_TDO_MR:NAS100"]["admitted"] == 1
    assert result.per_leg_summary["QT_TDO_MR:NAS100"]["dropped"] == 1
    assert result.per_leg_summary["QT_TDO_MR:NAS100"]["total_r"] == pytest.approx(-5.0)
    assert result.per_leg_summary["QT_TDO_MR:NAS100"]["net_pnl_usd"] == pytest.approx(-1750.0)
    assert result.per_leg_summary["QT_TDO_MR:NAS100"]["profit_factor"] == pytest.approx(0.0)


def test_concurrent_overlapping_mae_triggers_daily_dd_breach() -> None:
    d1 = "2024-03-04"
    prop_cfg = PropConfig(
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
        static_max_dd_pct=8.0,
        funded_trailing_dd_pct=6.0,
        funded_horizon_days=5,
        n_simulations=500,
        seed=7,
    )
    sim = PropSimulator(prop_cfg)

    # 1. Simultaneous overlapping trades dipping -2.5R intraday and closing +1.0R (with tp_price=None).
    overlapping = [
        _make_trade("ov1", d1, 14, 15, realized_r=1.0, sl_points=20.0, mae_pts=50.0, tp_price=None),
        _make_trade("ov2", d1, 14, 15, realized_r=1.0, sl_points=20.0, mae_pts=50.0),
    ]
    res_unagg = sim.simulate_from_trades(
        overlapping,
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        aggregate_overlapping_mae=False,
    )[0]
    res_agg = sim.simulate_from_trades(
        overlapping,
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        aggregate_overlapping_mae=True,
    )[0]
    assert res_unagg.blowup_rate == pytest.approx(0.0)
    assert res_agg.blowup_rate == pytest.approx(1.0)

    # 2. Sequential touching trades [14:00, 15:00] and [15:00, 16:00] are NOT concurrent.
    sequential = [
        _make_trade("sq1", d1, 14, 15, realized_r=1.0, sl_points=20.0, mae_pts=50.0),
        _make_trade("sq2", d1, 15, 16, realized_r=1.0, sl_points=20.0, mae_pts=50.0),
    ]
    res_seq = sim.simulate_from_trades(
        sequential,
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        aggregate_overlapping_mae=True,
    )[0]
    assert res_seq.blowup_rate == pytest.approx(0.0)

    # 3. Transitive overlap chain: [14:00, 15:30], [14:30, 16:00], [15:45, 16:30].
    chain = [
        _make_trade("ch1", d1, 14, 15, exit_min_utc=30, realized_r=1.0, sl_points=20.0, mae_pts=30.0),
        _make_trade("ch2", d1, 14, 16, entry_min_utc=30, realized_r=1.0, sl_points=20.0, mae_pts=30.0),
        _make_trade("ch3", d1, 15, 16, entry_min_utc=45, exit_min_utc=30, realized_r=1.0, sl_points=20.0, mae_pts=30.0),
    ]
    res_chain_off = sim.simulate_from_trades(
        chain,
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        aggregate_overlapping_mae=False,
    )[0]
    res_chain_on = sim.simulate_from_trades(
        chain,
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        aggregate_overlapping_mae=True,
    )[0]
    assert res_chain_off.blowup_rate == pytest.approx(0.0)
    assert res_chain_on.blowup_rate == pytest.approx(1.0)

    # 4. Zero-MAE import with conservative_missing_mae=True sums conservative MAE floors (0.5R + 0.5R = 1.0R).
    zero_mae = [
        _make_trade("zm1", d1, 14, 15, realized_r=1.0, sl_points=20.0, mae_pts=0.0),
        _make_trade("zm2", d1, 14, 15, realized_r=1.0, sl_points=20.0, mae_pts=0.0),
    ]
    res_zm_off = sim.simulate_from_trades(
        zero_mae,
        risk_pcts=(4.0,),
        cost_jitter_r=0.0,
        max_challenge_days=5,
        conservative_missing_mae=True,
        aggregate_overlapping_mae=False,
    )[0]
    res_zm_on = sim.simulate_from_trades(
        zero_mae,
        risk_pcts=(4.0,),
        cost_jitter_r=0.0,
        max_challenge_days=5,
        conservative_missing_mae=True,
        aggregate_overlapping_mae=True,
    )[0]
    assert res_zm_off.blowup_rate == pytest.approx(0.0)
    assert res_zm_on.blowup_rate == pytest.approx(1.0)


def test_generalized_sensitivity_grid_accepts_v2_config_and_forbids_oos(tmp_path: Path) -> None:
    d1 = "2024-03-04"
    d2 = "2024-03-05"
    base_cfg = QtQ1xConfig()
    cost_cfg = CostConfig()
    reg_path = tmp_path / "exp_reg.jsonl"
    registry = ExperimentRegistry(reg_path)

    # Synthetic PF mapping:
    # (2, 0.05) -> win 2.0, loss -1.0 -> PF 2.00 (PASS)
    # (2, 0.08) -> win 1.5, loss -1.0 -> PF 1.50 (PASS)
    # (3, 0.05) -> win 1.18, loss -1.0 -> PF 1.18 (PASS at 1.15, FAIL at 1.20)
    # (3, 0.08) -> win 0.80, loss -1.0 -> PF 0.80 (FAIL)
    win_r_map = {
        (2, 0.05): 2.0,
        (2, 0.08): 1.5,
        (3, 0.05): 1.18,
        (3, 0.08): 0.80,
    }

    def custom_sim(cfg: QtQ1xConfig, _bars: object) -> list[TradeRecord]:
        win_r = win_r_map[(cfg.box_bars, cfg.min_box_atr)]
        return [
            _make_trade("w", d1, 14, 15, realized_r=win_r, tp_price=None),
            _make_trade("l", d2, 14, 15, realized_r=-1.0, exit_reason="SL"),
        ]

    res_v2 = run_sensitivity_grid(
        None,
        base_cfg,
        cost_cfg,
        start=d1,
        end=d2,
        param_axes={"box_bars": [2, 3], "min_box_atr": [0.05, 0.08]},
        registry=registry,
        simulator_fn=custom_sim,
        pf_pass_threshold=1.15,
    )
    assert res_v2["total_cells"] == 4
    assert res_v2["passing_cells"] == 3
    assert res_v2["plateau_pass_rate"] == pytest.approx(0.75)
    assert res_v2["passes_g3"] is True
    assert len(res_v2["grid_df"]) == 4

    records = registry.load_all()
    assert len(records) == 4
    assert all(r["run_type"] == "diagnostic" for r in records)
    assert all(r["tag"] == "g3_sensitivity" for r in records)
    assert registry.selection_trial_count() == 0

    # Default v1 threshold (1.20) fails the 1.18 cell, dropping plateau below 75%.
    res_v1_thresh = run_sensitivity_grid(
        None,
        base_cfg,
        cost_cfg,
        start=d1,
        end=d2,
        param_axes={"box_bars": [2, 3], "min_box_atr": [0.05, 0.08]},
        simulator_fn=custom_sim,
    )
    assert res_v1_thresh["passing_cells"] == 2
    assert res_v1_thresh["passes_g3"] is False

    # Locked OOS must raise unconditionally even with bars=None and custom simulator_fn.
    with pytest.raises(OOSLockError):
        run_sensitivity_grid(
            None,
            base_cfg,
            cost_cfg,
            start="2024-12-01",
            end="2025-01-01",
            param_axes={"box_bars": [2]},
            simulator_fn=custom_sim,
        )

    # Unknown dataclass field raises ValueError.
    with pytest.raises(ValueError, match="Unknown QtQ1xConfig field"):
        run_sensitivity_grid(
            None,
            base_cfg,
            cost_cfg,
            start=d1,
            end=d2,
            param_axes={"nonexistent_param": [1]},
            simulator_fn=custom_sim,
        )

    # Missing bars when simulator_fn is None raises ValueError.
    with pytest.raises(ValueError, match="bars must not be None"):
        run_sensitivity_grid(
            None,
            base_cfg,
            cost_cfg,
            start=d1,
            end=d2,
            param_axes={"box_bars": [2]},
        )
