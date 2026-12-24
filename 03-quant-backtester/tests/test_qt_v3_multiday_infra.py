"""Unit tests for QT-FX-Swing v3 Task 1: multi-day engine, swap cost, and prop MC infra."""

from datetime import datetime, timezone
import math

import numpy as np
import pandas as pd
import pytest

from quant_lab.config import (
    CostConfig,
    PortfolioConfig,
    PropConfig,
    QtFxSwingConfig,
    StrategyConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.portfolio import PortfolioSimulator
from quant_lab.engine.sessions import qt_day_id_from_ts_ms, qt_week_id_from_qt_day
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.strategies.base import Bar, SignalEvent, TradeRecord
from quant_lab.validation.metrics import build_daily_returns_from_trades
from quant_lab.validation.prop_simulator import (
    PropSimulator,
    _build_day_pool,
    _sample_cluster_jitter,
)


def _edt_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 4 * 3600) * 1000


def _est_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 5 * 3600) * 1000


def _make_trade(
    trade_id: str,
    entry_ts_ms: int,
    exit_ts_ms: int,
    *,
    side: str = "Long",
    grade: str = "A+",
    entry_price: float = 1.1000,
    sl_points: float = 0.0020,
    realized_r: float = 1.0,
    risk_usd: float = 500.0,
    mae_pts: float = 0.0010,
    exit_reason: str = "TP",
    costs_pts: float = 0.0,
) -> TradeRecord:
    qt_day_id = qt_day_id_from_ts_ms(entry_ts_ms)
    exit_price = (
        entry_price + realized_r * sl_points
        if side == "Long"
        else entry_price - realized_r * sl_points
    )
    sl_price = entry_price - sl_points if side == "Long" else entry_price + sl_points
    return TradeRecord(
        trade_id=trade_id,
        side=side,  # type: ignore[arg-type]
        grade=grade,  # type: ignore[arg-type]
        session_block="LONDON",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts_ms,
        exit_ts_ms=exit_ts_ms,
        qt_day_id=qt_day_id,
        entry_price=entry_price,
        exit_price=exit_price,
        sl_price=sl_price,
        tp_price=None,
        sl_points=sl_points,
        target_rr=0.0,
        risk_usd=risk_usd,
        pnl_usd=realized_r * risk_usd,
        realized_r=realized_r,
        exit_reason=exit_reason,  # type: ignore[arg-type]
        mae_pts=mae_pts,
        mfe_pts=max(0.0, realized_r * sl_points),
        costs_pts=costs_pts,
    )


def test_fx_cost_presets_and_swap_overlay() -> None:
    # Existing index presets keep swap_bps_per_night == 0.0 (v1/v2 preservation)
    assert cost_config_for_symbol("NAS100").swap_bps_per_night == pytest.approx(0.0)
    assert cost_config_for_symbol("SP500").swap_bps_per_night == pytest.approx(0.0)

    # Canonical FX presets and stress scaling
    eu = cost_config_for_symbol("EURUSD")
    gu = cost_config_for_symbol("GBPUSD")
    uj = cost_config_for_symbol("USDJPY")
    assert eu.spread_ny_am == pytest.approx(0.00008)
    assert eu.spread_ny_open == pytest.approx(0.00012)
    assert eu.spread_ny_pm == pytest.approx(0.00008)
    assert eu.spread_london == pytest.approx(0.00008)
    assert eu.commission_rt_pts == pytest.approx(0.00007)
    assert eu.slippage_per_side_pts == pytest.approx(0.00003)
    assert eu.swap_bps_per_night == pytest.approx(0.8)

    assert gu.spread_ny_am == pytest.approx(0.00010)
    assert gu.spread_ny_open == pytest.approx(0.00015)
    assert gu.spread_ny_pm == pytest.approx(0.00010)
    assert gu.spread_london == pytest.approx(0.00010)
    assert gu.commission_rt_pts == pytest.approx(0.00007)
    assert gu.slippage_per_side_pts == pytest.approx(0.00004)
    assert gu.swap_bps_per_night == pytest.approx(0.8)

    assert uj.spread_ny_am == pytest.approx(0.010)
    assert uj.spread_ny_open == pytest.approx(0.015)
    assert uj.spread_ny_pm == pytest.approx(0.010)
    assert uj.spread_london == pytest.approx(0.010)
    assert uj.commission_rt_pts == pytest.approx(0.007)
    assert uj.slippage_per_side_pts == pytest.approx(0.004)
    assert uj.swap_bps_per_night == pytest.approx(0.8)

    # QT day & week helper consistency across Sun 18:00 NY roll (2024-07-07 -> Mon 2024-07-08 QT day)
    sun_1759 = _edt_ms(2024, 7, 7, 17, 59)
    sun_1800 = _edt_ms(2024, 7, 7, 18, 0)
    mon_1000 = _edt_ms(2024, 7, 8, 10, 0)
    fri_1759 = _edt_ms(2024, 7, 12, 17, 59)
    next_sun_1800 = _edt_ms(2024, 7, 14, 18, 0)
    assert qt_day_id_from_ts_ms(sun_1800) == qt_day_id_from_ts_ms(sun_1759) + 1
    assert qt_day_id_from_ts_ms(sun_1800) == qt_day_id_from_ts_ms(mon_1000)
    assert qt_week_id_from_qt_day(qt_day_id_from_ts_ms(sun_1800)) == qt_week_id_from_qt_day(
        qt_day_id_from_ts_ms(fri_1759)
    )
    assert qt_week_id_from_qt_day(qt_day_id_from_ts_ms(next_sun_1800)) == (
        qt_week_id_from_qt_day(qt_day_id_from_ts_ms(fri_1759)) + 1
    )

    # Swap calculation & overlay on multi-day trade (2 nights held, both Long & Short pay)
    eu_15x = cost_config_for_symbol("EURUSD", stress_multiplier=1.5)
    cm = CostModel(eu_15x)
    assert cm.swap_pts(1.1000, 0) == 0.0
    assert cm.swap_pts(1.1000, -1) == 0.0
    assert cm.swap_pts(0.0, 2) == 0.0
    expected_swap_2n = 1.1000 * (0.8 / 10_000.0) * 2.0 * 1.5
    assert cm.swap_pts(1.1000, 2) == pytest.approx(expected_swap_2n)

    # Swap disabled returns 0.0
    cm_zero = CostModel(CostConfig(swap_bps_per_night=0.0))
    assert cm_zero.swap_pts(1.1000, 5) == 0.0

    entry_mon = _edt_ms(2024, 7, 8, 9, 0)
    exit_wed = _edt_ms(2024, 7, 10, 9, 0)
    t_long = _make_trade("L1", entry_mon, exit_wed, side="Long", entry_price=1.1000, sl_points=0.0020, realized_r=2.0, risk_usd=250.0)
    t_short = _make_trade("S1", entry_mon, exit_wed, side="Short", entry_price=1.1000, sl_points=0.0020, realized_r=2.0, risk_usd=250.0)

    overlay_trades = cm.apply_cost_overlay_to_trades([t_long, t_short], include_spread=False)
    base_extra = cm.entry_slippage_pts() + cm.exit_slippage_pts("TP") + cm.commission_rt_pts()
    expected_extra = base_extra + expected_swap_2n
    units = 250.0 / 0.0020
    for orig, adj in zip([t_long, t_short], overlay_trades):
        assert adj.costs_pts == pytest.approx(orig.costs_pts + expected_extra)
        assert adj.pnl_usd == pytest.approx(orig.pnl_usd - expected_extra * units)
        assert adj.realized_r == pytest.approx((orig.pnl_usd - expected_extra * units) / 250.0)

    # Default CostConfig overlay adds zero swap (bit-for-bit v1/v2)
    zero_swap_cm = CostModel(CostConfig(0.0, 0.0, 0.0, 0.0, 0.0, swap_bps_per_night=0.0))
    unchanged = zero_swap_cm.apply_cost_overlay_to_trades([t_long], include_spread=False)[0]
    assert unchanged.costs_pts == t_long.costs_pts
    assert unchanged.pnl_usd == t_long.pnl_usd

    # Verify QtFxSwingConfig defaults instantiate cleanly
    fx_cfg = QtFxSwingConfig()
    assert fx_cfg.lookback_days == 5
    assert fx_cfg.exit_mode == "trail_2d_hl"
    assert fx_cfg.macro_blackout_mode == "none"


def test_multiday_exit_day_accounting_swap_and_daily_breaker() -> None:
    # 1. allow_overnight holds through EOD & day rollover, applies causal next-bar trailing stop,
    #    deducts swap on exit, and triggers weekend_flat at Friday 15:00 NY.
    class _TrailSwingLong:
        def __init__(self, entry_day_id: int) -> None:
            self.fired = False
            self.entry_day_id = entry_day_id

        def on_bar(
            self,
            bar: Bar,
            spread: float,
            *,
            has_open_position: bool = False,
            daily_halted: bool = False,
        ):
            if not self.fired:
                self.fired = True
                return SignalEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=self.entry_day_id,
                    side="Long",
                    grade="A+",
                    risk_mult=1.0,
                    session_block="LONDON",
                    quarter_90m=1,
                    expected_entry_price=bar.close,
                    sl_price=1.0950,
                    tp_price=None,
                    sl_points=0.0050,
                    target_rr=0.0,
                    htf_reaction_kind="SWING_5D",
                    target_kind="TRAIL_2D",
                    trade_num_in_day=1,
                )
            return None

        def update_trailing_stop(
            self,
            bar: Bar,
            side: str,
            entry_price: float,
            current_sl: float,
            initial_sl: float,
        ) -> float | None:
            # Attempt a crossing stop (above close) on bar 3 -> must be ignored!
            if bar.ts_ms == _edt_ms(2024, 7, 10, 10, 0):
                return bar.close + 0.0010
            # Valid monotonic ratchet on Wed 12:00 -> applies starting Thu 09:00!
            if bar.ts_ms == _edt_ms(2024, 7, 10, 12, 0):
                return 1.1020
            # Attempt backward loosening on Thu 09:00 -> must be ignored!
            if bar.ts_ms == _edt_ms(2024, 7, 11, 9, 0):
                return 1.0980
            return None

    def _bar_dict(y: int, m: int, d: int, hh: int, mm: int, o: float, h: float, lo: float, c: float) -> dict[str, float | int]:
        return {"ts_ms": _edt_ms(y, m, d, hh, mm), "open": o, "high": h, "low": lo, "close": c, "volume": 100.0}

    wed_day = qt_day_id_from_ts_ms(_edt_ms(2024, 7, 10, 9, 0))
    cost_cfg = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
        spread_london=0.0,
        swap_bps_per_night=0.8,
    )
    bars_trail = pd.DataFrame(
        [
            # Wed 2024-07-10: signal at 09:00, fill at 09:15 open=1.1000
            _bar_dict(2024, 7, 10, 9, 0, 1.1000, 1.1005, 1.0995, 1.1000),
            _bar_dict(2024, 7, 10, 9, 15, 1.1000, 1.1030, 1.0990, 1.1020),
            # Crossing trail attempt ignored (1.1040 > close 1.1030)
            _bar_dict(2024, 7, 10, 10, 0, 1.1020, 1.1040, 1.1010, 1.1030),
            # Valid ratchet to 1.1020 at Wed 12:00 close (does NOT trigger intrabar even though low=1.1010!)
            _bar_dict(2024, 7, 10, 12, 0, 1.1030, 1.1050, 1.1010, 1.1045),
            # Survives Wed 16:00 EOD because allow_overnight=True!
            _bar_dict(2024, 7, 10, 16, 0, 1.1045, 1.1055, 1.1030, 1.1040),
            # Thu 2024-07-11 (1 night held): loosening attempt ignored; bar drops to 1.1015 hitting trailed SL 1.1020!
            _bar_dict(2024, 7, 11, 9, 0, 1.1040, 1.1045, 1.1025, 1.1035),
            _bar_dict(2024, 7, 11, 10, 0, 1.1035, 1.1040, 1.1015, 1.1020),
        ]
    )
    res_trail = BacktestSimulator(
        StrategyConfig(),
        cost_cfg,
        starting_balance=100_000.0,
        strategy_factory=lambda: _TrailSwingLong(wed_day),
        base_risk_pct=0.5,
        daily_loss_breaker_pct=2.0,
        allow_overnight=True,
        weekend_flat=True,
    ).run(bars_trail)
    assert len(res_trail.trades) == 1
    tr = res_trail.trades[0]
    assert tr.exit_reason == "SL"
    assert tr.exit_price == pytest.approx(1.1020)
    expected_swap = 1.1000 * (0.8 / 10_000.0) * 1.0
    units = 500.0 / 0.0050
    assert tr.costs_pts == pytest.approx(expected_swap)
    assert tr.pnl_usd == pytest.approx((0.0020 - expected_swap) * units)
    # Booked strictly on exit day (Thu 2024-07-11), NOT entry day (Wed 2024-07-10)
    assert res_trail.daily_returns.loc["2024-07-10"] == pytest.approx(0.0)
    assert res_trail.daily_returns.loc["2024-07-11"] == pytest.approx(tr.pnl_usd / 100_000.0)
    assert res_trail.equity_curve.loc["2024-07-11"] == pytest.approx(100_000.0 + tr.pnl_usd)

    # 2. Weekend flat fires at Friday >= 15:00 NY, NOT before Friday 15:00 NY
    fri_day = qt_day_id_from_ts_ms(_edt_ms(2024, 7, 12, 10, 0))
    bars_wknd = pd.DataFrame(
        [
            _bar_dict(2024, 7, 12, 10, 0, 1.1000, 1.1010, 1.0990, 1.1000),
            _bar_dict(2024, 7, 12, 10, 15, 1.1000, 1.1020, 1.0995, 1.1015),
            _bar_dict(2024, 7, 12, 14, 45, 1.1015, 1.1025, 1.1010, 1.1020),
            _bar_dict(2024, 7, 12, 15, 0, 1.1030, 1.1040, 1.1025, 1.1035),
        ]
    )
    res_wknd = BacktestSimulator(
        StrategyConfig(),
        CostConfig(0.0, 0.0, 0.0, 0.0, 0.0, spread_london=0.0, swap_bps_per_night=0.0),
        strategy_factory=lambda: _TrailSwingLong(fri_day),
        allow_overnight=True,
        weekend_flat=True,
    ).run(bars_wknd)
    assert len(res_wknd.trades) == 1
    assert res_wknd.trades[0].exit_reason == "EOD_FLAT"
    assert res_wknd.trades[0].exit_ts_ms == _edt_ms(2024, 7, 12, 15, 0)
    assert res_wknd.trades[0].exit_price == pytest.approx(1.1030)

    # 3. Exit-day daily loss breaker halts NEW entries on exit day (not entry day)
    halted_seen: dict[int, bool] = {}

    class _LossExitDayProbe:
        def __init__(self) -> None:
            self.fired = False

        def on_bar(
            self,
            bar: Bar,
            spread: float,
            *,
            has_open_position: bool = False,
            daily_halted: bool = False,
        ):
            halted_seen[bar.ts_ms] = daily_halted
            if not self.fired:
                self.fired = True
                return SignalEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=qt_day_id_from_ts_ms(bar.ts_ms),
                    side="Long",
                    grade="A+",
                    risk_mult=1.0,
                    session_block="LONDON",
                    quarter_90m=1,
                    expected_entry_price=bar.close,
                    sl_price=1.0950,
                    tp_price=None,
                    sl_points=0.0050,
                    target_rr=0.0,
                    htf_reaction_kind="SWING_5D",
                    target_kind="TRAIL_2D",
                    trade_num_in_day=1,
                )
            return None

    bars_brk = pd.DataFrame(
        [
            _bar_dict(2024, 7, 10, 9, 0, 1.1000, 1.1005, 1.0995, 1.1000),
            _bar_dict(2024, 7, 10, 9, 15, 1.1000, 1.1010, 1.0990, 1.1005),
            _bar_dict(2024, 7, 11, 9, 0, 1.1005, 1.1010, 1.0940, 1.0950),  # Hits SL (-2.0%) on Thu!
            _bar_dict(2024, 7, 12, 9, 0, 1.0950, 1.0960, 1.0945, 1.0955),  # Fri resets breaker
        ]
    )
    BacktestSimulator(
        StrategyConfig(),
        CostConfig(0.0, 0.0, 0.0, 0.0, 0.0, spread_london=0.0, swap_bps_per_night=0.0),
        strategy_factory=_LossExitDayProbe,
        base_risk_pct=2.0,
        daily_loss_breaker_pct=2.0,
        allow_overnight=True,
    ).run(bars_brk)
    assert halted_seen[_edt_ms(2024, 7, 10, 9, 15)] is False
    assert halted_seen[_edt_ms(2024, 7, 11, 9, 0)] is True
    assert halted_seen[_edt_ms(2024, 7, 12, 9, 0)] is False

    # 4. build_daily_returns_from_trades exit-day attribution vs default entry-day
    t_cross = _make_trade("X1", _edt_ms(2024, 7, 10, 9, 0), _edt_ms(2024, 7, 12, 9, 0), realized_r=2.0, risk_usd=500.0)
    dr_entry = build_daily_returns_from_trades([t_cross], 100_000.0, start_date="2024-07-10", end_date="2024-07-12")
    dr_exit = build_daily_returns_from_trades([t_cross], 100_000.0, start_date="2024-07-10", end_date="2024-07-12", book_on_exit_day=True)
    assert dr_entry.loc["2024-07-10"] == pytest.approx(0.01)
    assert dr_entry.loc["2024-07-12"] == pytest.approx(0.0)
    assert dr_exit.loc["2024-07-10"] == pytest.approx(0.0)
    assert dr_exit.loc["2024-07-12"] == pytest.approx(0.01)

    # 5. PortfolioSimulator: heterogeneous leg_risk_pct_map, validation, and exit-day DAILY_BREAKER + correlation
    with pytest.raises(ValueError, match="leg_risk_pct_map"):
        PortfolioSimulator(PortfolioConfig(leg_risk_pct_map={"LEG_A": 0.0}))
    with pytest.raises(ValueError, match="leg_risk_pct_map"):
        PortfolioSimulator(PortfolioConfig(leg_risk_pct_map={"LEG_A": float("nan")}))

    p_cfg = PortfolioConfig(
        starting_balance=100_000.0,
        per_leg_risk_pct=0.25,
        max_open_risk_pct=1.0,
        portfolio_daily_breaker_pct=1.0,
        leg_risk_pct_map={"SWING:EURUSD": 0.50},
    )
    p_cfg_exit = PortfolioConfig(
        starting_balance=100_000.0,
        per_leg_risk_pct=0.25,
        max_open_risk_pct=1.0,
        portfolio_daily_breaker_pct=1.0,
        leg_risk_pct_map={"SWING:EURUSD": 0.50},
        book_on_exit_day=True,
    )
    leg_trades = {
        # Enters Wed, exits Thu at -2.0R * 0.50% = -$1,000 (-1.0% hits breaker on Thu!)
        "SWING:EURUSD": [
            _make_trade("eu1", _edt_ms(2024, 7, 10, 9, 0), _edt_ms(2024, 7, 11, 9, 0), realized_r=-2.0, risk_usd=999.0),
        ],
        # Uses default per_leg_risk_pct=0.25%; enters Thu 10:00 (after eu1 closed Thu 09:00) -> blocked on Thu!
        "Q1X:NAS100": [
            _make_trade("nq1", _edt_ms(2024, 7, 11, 10, 0), _edt_ms(2024, 7, 11, 12, 0), realized_r=2.0, risk_usd=999.0),
            _make_trade("nq2", _edt_ms(2024, 7, 12, 10, 0), _edt_ms(2024, 7, 12, 12, 0), realized_r=2.0, risk_usd=999.0),
        ],
    }
    res_entry_book = PortfolioSimulator(p_cfg).merge(leg_trades, start_date="2024-07-10", end_date="2024-07-12")
    assert len(res_entry_book.dropped_trades) == 0  # Loss credited to Wed, NOT Thu
    assert res_entry_book.per_leg_trades["SWING:EURUSD"][0].risk_usd == pytest.approx(500.0)
    assert res_entry_book.per_leg_trades["Q1X:NAS100"][0].risk_usd == pytest.approx(250.0)

    res_exit_book = PortfolioSimulator(p_cfg_exit).merge(leg_trades, start_date="2024-07-10", end_date="2024-07-12")
    assert [(d.leg, d.trade.trade_id, d.reason) for d in res_exit_book.dropped_trades] == [
        ("Q1X:NAS100", "nq1", "DAILY_BREAKER")
    ]
    assert res_exit_book.daily_returns.loc["2024-07-10"] == pytest.approx(0.0)
    assert res_exit_book.daily_returns.loc["2024-07-11"] == pytest.approx(-0.01)
    assert res_exit_book.daily_returns.loc["2024-07-12"] == pytest.approx(0.005)
    assert math.isfinite(res_exit_book.correlation_matrix["SWING:EURUSD"]["Q1X:NAS100"])
    expected_corr = float(
        np.corrcoef(
            np.array([0.0, -0.01, 0.0]),
            np.array([0.0, 0.0, 0.005]),
        )[0, 1]
    )
    assert res_exit_book.correlation_matrix["SWING:EURUSD"]["Q1X:NAS100"] == pytest.approx(expected_corr)


def test_prop_simulator_heterogeneous_risk_and_multiday_overlap_mae() -> None:
    prop_cfg = PropConfig(
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
        static_max_dd_pct=8.0,
        funded_trailing_dd_pct=6.0,
        funded_horizon_days=5,
        n_simulations=500,
        seed=11,
    )
    sim = PropSimulator(prop_cfg)

    # 1. Heterogeneous risk_usd weighting (0.50% vs 0.25%) with grade="B" (NO double-halving!)
    t_a = _make_trade(
        "A",
        _edt_ms(2024, 7, 8, 9, 0),
        _edt_ms(2024, 7, 8, 12, 0),
        grade="A+",
        realized_r=2.0,
        risk_usd=500.0,  # 0.50%
        sl_points=0.0020,
        mae_pts=0.0010,  # 0.5R -> 0.25%
    )
    t_b = _make_trade(
        "B",
        _edt_ms(2024, 7, 8, 10, 0),
        _edt_ms(2024, 7, 8, 13, 0),
        grade="B",
        realized_r=2.0,
        risk_usd=250.0,  # 0.25% (already halved in trade.risk_usd!)
        sl_points=0.0020,
        mae_pts=0.0010,  # 0.5R -> 0.125%
    )
    pool_w = _build_day_pool(
        [t_a, t_b],
        starting_balance=100_000.0,
        use_trade_risk_usd=True,
        aggregate_overlapping_mae=True,
    )
    assert pool_w.day_pnl_r[0, 0] == pytest.approx(1.0 + 0.5)   # 0.50*2 + 0.25*2 = 1.50 (% at risk_pct=1.0)
    assert pool_w.day_mae_r[0, 0] == pytest.approx(0.25 + 0.125)
    assert pool_w.day_leg_weights is not None
    np.testing.assert_allclose(pool_w.day_leg_weights[0, 0, :2], np.array([0.50, 0.25]))

    # Exact leg-weighted jitter variance check: sqrt(0.50^2 + 0.25^2) * (0.05 / sqrt(3))
    w_mat = np.tile(np.array([[0.50, 0.25]]), (40_000, 1))
    j_out = _sample_cluster_jitter(
        np.random.default_rng(99),
        np.full(40_000, 2, dtype=np.int32),
        0.05,
        leg_weights=w_mat,
    )
    expected_std = math.sqrt(0.50**2 + 0.25**2) * (0.05 / math.sqrt(3.0))
    assert abs(float(np.std(j_out)) - expected_std) <= 0.05 * expected_std

    # 2. span_multiday_overlaps=True:
    #    Trade M1 spans Mon..Wed (3 days), mae=6.0R (2.0R/day) at 1.0% risk -> $2,000/day floating MAE
    #    Trade M2 spans Mon..Wed (3 days), mae=6.6R (2.2R/day) at 1.0% risk -> $2,200/day floating MAE
    #    Combined floating MAE on Tuesday (intermediate holding day) = 4.2R = $4,200 > $4,000 daily DD floor!
    m1 = _make_trade(
        "M1",
        _edt_ms(2024, 7, 8, 9, 0),
        _edt_ms(2024, 7, 10, 9, 0),
        realized_r=1.0,
        risk_usd=1_000.0,
        sl_points=0.0020,
        mae_pts=0.0120,  # 6.0R
    )
    m2 = _make_trade(
        "M2",
        _edt_ms(2024, 7, 8, 10, 0),
        _edt_ms(2024, 7, 10, 10, 0),
        realized_r=1.0,
        risk_usd=1_000.0,
        sl_points=0.0020,
        mae_pts=0.0132,  # 6.6R
    )
    pool_span = _build_day_pool(
        [m1, m2],
        starting_balance=100_000.0,
        use_trade_risk_usd=True,
        span_multiday_overlaps=True,
    )
    # 3 active days: Mon (holding), Tue (holding), Wed (closing cluster [M1, M2])
    assert pool_span.n_days == 3
    # Holding days Mon & Tue: 0 PnL, 0 cluster_size, 0 jitter weights, 4.2R concurrent MAE
    for d_idx in (0, 1):
        assert pool_span.day_pnl_r[d_idx, 0] == pytest.approx(0.0)
        assert pool_span.day_mae_r[d_idx, 0] == pytest.approx(4.2)
        assert pool_span.day_cluster_size[d_idx, 0] == 0
        assert pool_span.day_leg_weights is not None
        np.testing.assert_array_equal(pool_span.day_leg_weights[d_idx, 0, :], np.array([0.0, 0.0]))
    # Zero phantom jitter on holding-only days (even with non-zero cost_jitter_r)
    j_hold = _sample_cluster_jitter(
        np.random.default_rng(7),
        np.zeros(100, dtype=np.int32),
        0.50,
    )
    np.testing.assert_array_equal(j_hold, np.zeros(100, dtype=np.float64))
    # Closing day Wed: full PnL=2.0, full MAE=12.6, cluster_size=2, exact weights [1.0, 1.0]
    assert pool_span.day_pnl_r[2, 0] == pytest.approx(2.0)
    assert pool_span.day_mae_r[2, 0] == pytest.approx(12.6)
    assert pool_span.day_cluster_size[2, 0] == 2
    np.testing.assert_allclose(pool_span.day_leg_weights[2, 0, :2], np.array([1.0, 1.0]))

    # Intermediate holding-day overlapping MAE triggers daily DD breach even when only holding days exist
    # Use a 2-trade test where closing day is Wed and Tue is holding day with 4.2% floating DD
    res_span = sim.simulate_from_trades(
        [m1, m2],
        risk_pcts=(1.0,),
        cost_jitter_r=0.0,
        max_challenge_days=20,
        use_trade_risk_usd=True,
        span_multiday_overlaps=True,
    )[0]
    assert res_span.blowup_rate == pytest.approx(1.0)

    # Default flags (False, False) remain bit-for-bit identical to explicit legacy call
    res_default = sim.simulate_from_trades([t_a, t_b], risk_pcts=(0.5,), cost_jitter_r=0.05, max_challenge_days=20)
    res_explicit_false = sim.simulate_from_trades(
        [t_a, t_b],
        risk_pcts=(0.5,),
        cost_jitter_r=0.05,
        max_challenge_days=20,
        use_trade_risk_usd=False,
        span_multiday_overlaps=False,
    )
    assert res_default == res_explicit_false
    # Legacy default still halves grade="B" (1.0*2 + 0.5*2 = 3.0R across 2 slots)
    pool_legacy = _build_day_pool([t_a, t_b])
    assert pool_legacy.day_pnl_r[0, 0] == pytest.approx(2.0)
    assert pool_legacy.day_pnl_r[0, 1] == pytest.approx(1.0)
    assert pool_legacy.day_leg_weights is None


def test_prop_simulator_span_multiday_excludes_weekend_qt_days() -> None:
    # Fri 2024-07-12 09:00 EDT -> Mon 2024-07-15 09:00 EDT (2 trading days: Fri & Mon; Sat/Sun excluded!)
    fri_mon = _make_trade(
        "FM1",
        _edt_ms(2024, 7, 12, 9, 0),
        _edt_ms(2024, 7, 15, 9, 0),
        realized_r=2.0,
        risk_usd=500.0,  # 0.50%
        sl_points=0.0020,
        mae_pts=0.0040,  # 2.0R -> 1.0% total MAE -> 0.50%/day over 2 trading days (NOT 0.25%/day over 4!)
    )
    pool = _build_day_pool(
        [fri_mon],
        starting_balance=100_000.0,
        use_trade_risk_usd=True,
        span_multiday_overlaps=True,
    )
    assert pool.n_days == 2
    assert pool.day_pnl_r[0, 0] == pytest.approx(0.0)
    assert pool.day_mae_r[0, 0] == pytest.approx(0.50)
    assert pool.day_cluster_size[0, 0] == 0
    assert pool.day_leg_weights is not None
    np.testing.assert_array_equal(pool.day_leg_weights[0, 0, :], np.array([0.0]))
    # Zero phantom jitter on Friday holding-only day even with large cost_jitter_r
    j_fri = _sample_cluster_jitter(
        np.random.default_rng(13),
        pool.day_cluster_size[0:1, 0],
        1.0,
        leg_weights=pool.day_leg_weights[0:1, 0, :],
    )
    np.testing.assert_array_equal(j_fri, np.array([0.0]))
    # Monday closing day carries full PnL, full MAE, cluster_size=1, and exact leg weight 0.50
    assert pool.day_pnl_r[1, 0] == pytest.approx(1.0)
    assert pool.day_mae_r[1, 0] == pytest.approx(1.0)
    assert pool.day_cluster_size[1, 0] == 1
    np.testing.assert_allclose(pool.day_leg_weights[1, 0, :], np.array([0.50]))
