from dataclasses import replace
from datetime import datetime, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.strategies.base import TradeRecord


def _ny_edt_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    """Convert an EDT (UTC-4) wall-clock timestamp to UTC epoch milliseconds."""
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


def _seed_day_rows(
    day: tuple[int, int, int],
    *,
    prev_high: float = 19160.0,
    prev_low: float = 18950.0,
    tdo: float = 19100.0,
    asia_high: float = 19090.0,
    asia_low: float = 19050.0,
    london_high: float = 19085.0,
    london_low: float = 19055.0,
    ny_q1_high: float = 19080.0,
    ny_q1_low: float = 19060.0,
    include_prior_day: bool = True,
) -> list[dict[str, float | int]]:
    y, m, d = day
    prev_d = d - 1
    rows: list[dict[str, float | int]] = []
    if include_prior_day:
        rows.append(_row(y, m, prev_d - 1, 18, 0, 19050.0, prev_high, prev_low, 19050.0))
    rows.extend(
        [
            _row(y, m, prev_d, 18, 0, 19070.0, asia_high, asia_low, 19070.0),
            _row(y, m, d, 0, 0, tdo, london_high, london_low, 19072.0),
            _row(y, m, d, 6, 0, 19072.0, ny_q1_high, ny_q1_low, 19072.0),
        ]
    )
    return rows


def _am_long_trigger_rows(
    day: tuple[int, int, int],
    *,
    sweep_low: float = 19041.0,
    trigger_close: float = 19070.0,
) -> list[dict[str, float | int]]:
    """Build 4 NY_AM bars creating a bearish FVG [19060, 19068] and inverting it upward.

    With sl_buffer_pts=1.0, sweep_low=19041.0 gives sl_price=19040.0.
    With trigger_close=19070.0 (zero spread), sl_points=30.0.
    """
    y, m, d = day
    return [
        _row(y, m, d, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0),
        _row(y, m, d, 7, 45, 19069.0, 19070.0, sweep_low, 19062.0),
        _row(y, m, d, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0),
        _row(y, m, d, 8, 15, 19057.0, trigger_close + 1.0, 19056.0, trigger_close),
    ]


def test_cost_model_tiers_and_2x_stress() -> None:
    base = CostModel(CostConfig())
    assert base.spread_at(9, 24) == pytest.approx(1.5)
    assert base.spread_at(9, 25) == pytest.approx(2.5)
    assert base.spread_at(9, 44) == pytest.approx(2.5)
    assert base.spread_at(9, 45) == pytest.approx(1.5)
    assert base.spread_at(7, 30) == pytest.approx(1.5)
    assert base.spread_at(11, 59) == pytest.approx(1.5)
    assert base.spread_at(12, 30) == pytest.approx(1.5)
    assert base.spread_at(13, 30) == pytest.approx(1.2)
    assert base.spread_at(15, 59) == pytest.approx(1.2)
    assert base.spread_at(16, 0) == pytest.approx(1.5)
    assert base.spread_at(3, 0) == pytest.approx(1.5)

    assert base.entry_slippage_pts() == pytest.approx(0.5)
    assert base.exit_slippage_pts("SL") == pytest.approx(0.5)
    assert base.exit_slippage_pts("EOD_FLAT") == pytest.approx(0.5)
    assert base.exit_slippage_pts("TP") == pytest.approx(0.0)
    assert base.commission_rt_pts() == pytest.approx(0.5)

    stress = CostModel(CostConfig(stress_multiplier=2.0))
    assert stress.spread_at(9, 30) == pytest.approx(5.0)
    assert stress.spread_at(10, 0) == pytest.approx(3.0)
    assert stress.spread_at(14, 0) == pytest.approx(2.4)
    assert stress.entry_slippage_pts() == pytest.approx(1.0)
    assert stress.exit_slippage_pts("SL") == pytest.approx(1.0)
    assert stress.exit_slippage_pts("EOD_FLAT") == pytest.approx(1.0)
    assert stress.exit_slippage_pts("TP") == pytest.approx(0.0)
    assert stress.commission_rt_pts() == pytest.approx(1.0)

    # StrategyTune overlay: 1000 risk / 25 sl_points = 40 units
    sl_trade = TradeRecord(
        trade_id="T1",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_ny_edt_ms(2024, 7, 8, 10, 0),
        exit_ts_ms=_ny_edt_ms(2024, 7, 8, 10, 30),
        qt_day_id=19912,
        entry_price=19000.0,
        exit_price=18975.0,
        sl_price=18975.0,
        tp_price=19075.0,
        sl_points=25.0,
        target_rr=3.0,
        risk_usd=1000.0,
        pnl_usd=-1000.0,
        realized_r=-1.0,
        exit_reason="SL",
    )
    tp_trade = replace(
        sl_trade,
        trade_id="T2",
        entry_ts_ms=_ny_edt_ms(2024, 7, 8, 9, 30),
        exit_ts_ms=_ny_edt_ms(2024, 7, 8, 9, 40),
        exit_price=19075.0,
        pnl_usd=3000.0,
        realized_r=3.0,
        exit_reason="TP",
    )
    cross_session = replace(
        sl_trade,
        trade_id="T3",
        entry_ts_ms=_ny_edt_ms(2024, 7, 8, 10, 0),
        exit_ts_ms=_ny_edt_ms(2024, 7, 8, 14, 0),
        exit_reason="EOD_FLAT",
    )

    out_1x = base.apply_cost_overlay_to_trades([sl_trade, tp_trade], include_spread=False)
    # Original objects untouched
    assert sl_trade.costs_pts == 0.0
    assert sl_trade.pnl_usd == -1000.0
    # 1x overlay without spread: SL = 0.5+0.5+0.5 = 1.5 pts ($60); TP = 0.5+0.0+0.5 = 1.0 pt ($40)
    assert out_1x[0].costs_pts == pytest.approx(1.5)
    assert out_1x[0].pnl_usd == pytest.approx(-1060.0)
    assert out_1x[0].realized_r == pytest.approx(-1.06)
    assert out_1x[1].costs_pts == pytest.approx(1.0)
    assert out_1x[1].pnl_usd == pytest.approx(2960.0)
    assert out_1x[1].realized_r == pytest.approx(2.96)

    # Incremental include_spread=True is strictly monotonic across 1.0x, 1.5x, 2.0x:
    # 1.0x adds 0.0x extra spread; 1.5x adds 0.5x extra spread; 2.0x adds 1.0x extra spread.
    mid_stress = CostModel(CostConfig(stress_multiplier=1.5))
    out_1x_inc = base.apply_cost_overlay_to_trades([sl_trade], include_spread=True)
    out_15x_inc = mid_stress.apply_cost_overlay_to_trades([sl_trade], include_spread=True)
    out_2x = stress.apply_cost_overlay_to_trades(
        [sl_trade, tp_trade, cross_session], include_spread=True
    )
    # T1 (NY_AM 10:00->10:30, spread=1.5):
    # 1.0x: 1.5 + 0.0 = 1.5 pts; 1.5x: 2.25 + 0.75 = 3.0 pts; 2.0x: 3.0 + 1.5 = 4.5 pts
    assert out_1x_inc[0].costs_pts == pytest.approx(1.5)
    assert out_1x_inc[0].pnl_usd == pytest.approx(-1060.0)
    assert out_15x_inc[0].costs_pts == pytest.approx(3.0)
    assert out_15x_inc[0].pnl_usd == pytest.approx(-1120.0)
    assert out_2x[0].costs_pts == pytest.approx(4.5)
    assert out_2x[0].pnl_usd == pytest.approx(-1180.0)
    assert out_2x[0].realized_r == pytest.approx(-1.18)
    assert out_1x_inc[0].costs_pts < out_15x_inc[0].costs_pts < out_2x[0].costs_pts
    # T2 (NY_OPEN 09:30->09:40, spread=2.5, TP): 2.0 + 2.5 = 4.5 pts ($180)
    assert out_2x[1].costs_pts == pytest.approx(4.5)
    assert out_2x[1].pnl_usd == pytest.approx(2820.0)
    assert out_2x[1].realized_r == pytest.approx(2.82)
    # T3 (NY_AM 10:00 -> NY_PM 14:00, extra spread = 0.5*1.5 + 0.5*1.2 = 1.35): 3.0 + 1.35 = 4.35 pts ($174)
    assert out_2x[2].costs_pts == pytest.approx(4.35)
    assert out_2x[2].pnl_usd == pytest.approx(-1174.0)
    assert out_2x[2].realized_r == pytest.approx(-1.174)


def test_sl_first_pessimistic_tie_break() -> None:
    cfg = StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)
    # prev_high=19170 keeps RR >= 3.0 even after the 1.5-pt NY_AM spread shifts expected entry to 19070.75
    rows = _seed_day_rows((2024, 7, 8), prev_high=19170.0)
    rows.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    # Entry bar (08:30 NY): opens at 19070.0, spans BOTH SL (19040.0) and TP (19170.0)!
    rows.append(_row(2024, 7, 8, 8, 30, 19070.0, 19180.0, 19035.0, 19150.0))

    df = pd.DataFrame(rows)
    sim = BacktestSimulator(cfg, CostConfig(), starting_balance=100_000.0)
    res = sim.run(df)
    assert isinstance(res, BacktestResult)
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.side == "Long"
    assert t.exit_reason == "SL"
    # Entry = 19070 + 0.75 + 0.5 = 19071.25; SL exit = 19040 - 0.5 = 19039.5; comm = 0.5
    assert t.entry_price == pytest.approx(19071.25)
    assert t.exit_price == pytest.approx(19039.5)
    assert t.realized_r < -1.0
    # Stop-bar MAE is clamped to actual stop exit fill (never phantom post-stop wick 19035.0)
    assert t.mae_pts == pytest.approx(t.entry_price - t.exit_price)
    assert t.mfe_pts >= 19180.0 - t.entry_price

    # Check exact costs_pts accounting: half_spread(0.75) + entry_slip(0.5) + exit_slip(0.5) + comm(0.5)
    assert t.costs_pts == pytest.approx(2.25)

    # Zero-cost check: exact -1.0R
    zero_cost = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    res_zero = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(df)
    assert res_zero.trades[0].exit_reason == "SL"
    assert res_zero.trades[0].realized_r == pytest.approx(-1.0)

    # Management check (be_1r): must NOT save the same bar that hits original SL,
    # and MUST protect the subsequent bar after moving SL to entry on +1R MFE.
    be_cfg = replace(cfg, management_mode="be_1r")
    res_be_same_bar = BacktestSimulator(be_cfg, zero_cost, starting_balance=100_000.0).run(df)
    assert res_be_same_bar.trades[0].exit_reason == "SL"
    assert res_be_same_bar.trades[0].realized_r == pytest.approx(-1.0)

    # Short dual-hit tie-break: both SL and TP spanned inside one bar -> SL ALWAYS wins
    rows_sh = _seed_day_rows(
        (2024, 7, 8),
        prev_high=19200.0,
        prev_low=18900.0,
        tdo=19040.0,
        asia_high=19080.0,
        asia_low=19040.0,
        london_high=19082.0,
        london_low=19038.0,
        ny_q1_high=19085.0,
        ny_q1_low=19035.0,
    )
    rows_sh.extend(
        [
            _row(2024, 7, 8, 7, 30, 19050.0, 19055.0, 19048.0, 19054.0),
            _row(2024, 7, 8, 7, 45, 19054.0, 19088.0, 19049.0, 19070.0),
            _row(2024, 7, 8, 8, 0, 19070.0, 19078.0, 19065.0, 19074.0),
            _row(2024, 7, 8, 8, 15, 19074.0, 19075.0, 19052.0, 19054.0),
            # Entry bar spans BOTH Short SL (19089.0) and TP (18900.0)
            _row(2024, 7, 8, 8, 30, 19054.0, 19095.0, 18890.0, 18910.0),
        ]
    )
    res_sh = BacktestSimulator(cfg, CostConfig(), starting_balance=100_000.0).run(
        pd.DataFrame(rows_sh)
    )
    assert len(res_sh.trades) == 1
    assert res_sh.trades[0].side == "Short"
    assert res_sh.trades[0].exit_reason == "SL"
    assert res_sh.trades[0].exit_price == pytest.approx(19089.5)
    assert res_sh.trades[0].realized_r < -1.0

    rows_be = _seed_day_rows((2024, 7, 8), prev_high=19160.0)
    rows_be.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    # 08:30 bar hits +1.2R (19106) without touching SL (19040) -> moves SL to entry (19070)
    rows_be.append(_row(2024, 7, 8, 8, 30, 19070.0, 19106.0, 19065.0, 19090.0))
    # 08:45 bar drops back through 19070 -> stopped at breakeven (0.0R)!
    rows_be.append(_row(2024, 7, 8, 8, 45, 19090.0, 19092.0, 19060.0, 19062.0))
    res_be_next = BacktestSimulator(be_cfg, zero_cost, starting_balance=100_000.0).run(
        pd.DataFrame(rows_be)
    )
    assert len(res_be_next.trades) == 1
    assert res_be_next.trades[0].exit_reason == "SL"
    assert res_be_next.trades[0].exit_price == pytest.approx(19070.0)
    assert res_be_next.trades[0].realized_r == pytest.approx(0.0)

    # Management check (partial_2r_be): realize 50% at +2.0R (19130), move SL to entry (19070),
    # then stop remaining 50% at entry -> combined +1.0R at zero costs.
    p_cfg = replace(cfg, management_mode="partial_2r_be")
    rows_p = _seed_day_rows((2024, 7, 8), prev_high=19160.0)
    rows_p.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    rows_p.append(_row(2024, 7, 8, 8, 30, 19070.0, 19135.0, 19065.0, 19110.0))
    rows_p.append(_row(2024, 7, 8, 8, 45, 19110.0, 19112.0, 19060.0, 19065.0))
    res_p = BacktestSimulator(p_cfg, zero_cost, starting_balance=100_000.0).run(pd.DataFrame(rows_p))
    assert len(res_p.trades) == 1
    assert res_p.trades[0].exit_reason == "SL"
    assert res_p.trades[0].realized_r == pytest.approx(1.0)


    # Check empty input DataFrame returns clean empty BacktestResult
    empty_res = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(
        pd.DataFrame(columns=["ts_ms", "open", "high", "low", "close", "volume"])
    )
    assert empty_res.trades == []
    assert empty_res.daily_returns.empty
    assert empty_res.equity_curve.empty
    assert empty_res.stats["total_trades"] == 0
    assert empty_res.stats["final_equity"] == pytest.approx(100_000.0)


def test_eod_flat_on_early_close_holiday_gap() -> None:
    cfg = StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)
    cost_cfg = CostConfig()
    rows = _seed_day_rows((2024, 7, 3), prev_high=19170.0)
    rows.extend(_am_long_trigger_rows((2024, 7, 3), sweep_low=19041.0, trigger_close=19070.0))
    # Entry at 08:30 NY, remains open through 12:45 NY holiday early close (close=19090.0)
    rows.append(_row(2024, 7, 3, 8, 30, 19070.0, 19085.0, 19065.0, 19080.0))
    rows.append(_row(2024, 7, 3, 12, 45, 19080.0, 19095.0, 19078.0, 19090.0))
    # No 16:00 NY bar! Next bar jumps straight to 2024-07-04 00:00 NY with huge gap down below SL
    rows.append(_row(2024, 7, 4, 0, 0, 18900.0, 18910.0, 18890.0, 18905.0))

    res = BacktestSimulator(cfg, cost_cfg, starting_balance=100_000.0).run(pd.DataFrame(rows))
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.exit_reason == "EOD_FLAT"
    assert t.exit_ts_ms == _ny_edt_ms(2024, 7, 3, 12, 45)
    # 2024-07-03 is a scheduled CME US early-close holiday -> causal flatten at 12:45 NY bar OPEN (19080.0),
    # NOT retroactive prev_bar.close (19090.0)! spread_at(12, 45)=1.5 -> half_spread=0.75, exit_slip=0.5.
    assert t.exit_price == pytest.approx(19080.0 - 0.75 - 0.5)

    # Also verify hard 16:00 NY flat exits at 16:00 bar open (not TP inside 16:00 bar)
    rows_1600 = _seed_day_rows((2024, 7, 8), prev_high=19170.0)
    rows_1600.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    rows_1600.append(_row(2024, 7, 8, 8, 30, 19070.0, 19085.0, 19065.0, 19080.0))
    rows_1600.append(_row(2024, 7, 8, 16, 0, 19095.0, 19300.0, 19090.0, 19250.0))
    res_1600 = BacktestSimulator(cfg, cost_cfg, starting_balance=100_000.0).run(
        pd.DataFrame(rows_1600)
    )
    assert len(res_1600.trades) == 1
    t2 = res_1600.trades[0]
    assert t2.exit_reason == "EOD_FLAT"
    assert t2.exit_ts_ms == _ny_edt_ms(2024, 7, 8, 16, 0)
    assert t2.exit_price == pytest.approx(19095.0 - 0.75 - 0.5)


def test_fixed_starting_balance_sizing_and_daily_breaker() -> None:
    zero_cost = CostConfig(
        spread_ny_am=0.0,
        spread_ny_open=0.0,
        spread_ny_pm=0.0,
        commission_rt_pts=0.0,
        slippage_per_side_pts=0.0,
    )
    cfg = StrategyConfig(
        min_sl_points=5.0,
        max_sl_points=50.0,
        sl_buffer_pts=1.0,
        min_rr=3.0,
        base_risk_pct=1.0,
        max_trades_per_day=2,
        daily_loss_breaker_pct=3.0,
    )

    # Part A: Fixed starting_balance sizing across days with a flat weekday (Wed 2024-07-10) in between
    rows = _seed_day_rows((2024, 7, 8), prev_high=19160.0)
    rows.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    # Day 1 (Mon 2024-07-08): A+ Long wins exactly +3.0R = +$3,000
    rows.append(_row(2024, 7, 8, 8, 30, 19070.0, 19165.0, 19065.0, 19162.0))
    # Day 2 (Tue 2024-07-09): Fresh A+ Long loses exactly -1.0R = -$1,000 (NOT -$1,030!)
    # Prior day (2024-07-08) high reached 19165 -> PDH=19165 (valid >= 3R target from 19070 with 30pt SL)
    rows.extend(_seed_day_rows((2024, 7, 9), include_prior_day=False))
    rows.extend(_am_long_trigger_rows((2024, 7, 9), sweep_low=19041.0, trigger_close=19070.0))
    rows.append(_row(2024, 7, 9, 8, 30, 19070.0, 19075.0, 19035.0, 19038.0))
    # Day 4 (Thu 2024-07-11): quiet bar so Wed 2024-07-10 is a flat weekday in the span
    rows.append(_row(2024, 7, 11, 8, 0, 19050.0, 19055.0, 19045.0, 19052.0))

    res = BacktestSimulator(cfg, zero_cost, starting_balance=100_000.0).run(pd.DataFrame(rows))
    assert len(res.trades) == 2
    assert res.trades[0].risk_usd == pytest.approx(1000.0)
    assert res.trades[0].pnl_usd == pytest.approx(3000.0)
    assert res.trades[1].risk_usd == pytest.approx(1000.0)
    assert res.trades[1].pnl_usd == pytest.approx(-1000.0)
    assert res.trades[1].realized_r == pytest.approx(-1.0)

    # daily_returns indexed by NY trading day YYYY-MM-DD, including 0.0 on flat weekdays
    assert "2024-07-08" in res.daily_returns.index
    assert "2024-07-09" in res.daily_returns.index
    assert "2024-07-10" in res.daily_returns.index
    assert "2024-07-11" in res.daily_returns.index
    assert res.daily_returns["2024-07-08"] == pytest.approx(0.03)
    assert res.daily_returns["2024-07-09"] == pytest.approx(-0.01)
    assert res.daily_returns["2024-07-10"] == pytest.approx(0.0)
    assert res.daily_returns["2024-07-11"] == pytest.approx(0.0)
    assert res.equity_curve["2024-07-08"] == pytest.approx(103_000.0)
    assert res.equity_curve["2024-07-09"] == pytest.approx(102_000.0)
    assert res.stats["total_trades"] == 2
    assert res.stats["wins"] == 1
    assert res.stats["losses"] == 1
    assert res.stats["net_pnl"] == pytest.approx(2000.0)
    assert res.stats["max_dd_pct"] == pytest.approx(1000.0 / 103_000.0 * 100.0)

    # Part B: Daily realized loss breaker (-3.0%) blocks subsequent NY_PM entry on same day
    brk_cfg = replace(cfg, base_risk_pct=3.0, daily_loss_breaker_pct=3.0, max_trades_per_day=2)
    rows_brk = _seed_day_rows(
        (2024, 7, 8),
        prev_high=19200.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19190.0,
        asia_low=19050.0,
        london_high=19185.0,
        london_low=19055.0,
        ny_q1_high=19180.0,
        ny_q1_low=19060.0,
    )
    rows_brk.extend(_am_long_trigger_rows((2024, 7, 8), sweep_low=19041.0, trigger_close=19070.0))
    # Trade #1 stops out at 08:30 NY for -$3,000 (-3.0%) -> trips daily breaker
    rows_brk.append(_row(2024, 7, 8, 8, 30, 19070.0, 19075.0, 19035.0, 19038.0))
    # Establish NY_AM_H=19100 and sweep it in NY_PM with a bearish iFVG (would enter Short if not halted)
    rows_brk.append(_row(2024, 7, 8, 10, 0, 19080.0, 19100.0, 19070.0, 19090.0))
    rows_brk.append(_row(2024, 7, 8, 13, 30, 19082.0, 19085.0, 19080.0, 19084.0))
    rows_brk.append(_row(2024, 7, 8, 13, 45, 19084.0, 19105.0, 19083.0, 19095.0))
    rows_brk.append(_row(2024, 7, 8, 14, 0, 19095.0, 19100.0, 19090.0, 19096.0))
    rows_brk.append(_row(2024, 7, 8, 14, 15, 19096.0, 19097.0, 19078.0, 19080.0))
    # Next day resets breaker and allows a fresh NY_AM Long trade
    rows_brk.extend(
        _seed_day_rows(
            (2024, 7, 9),
            include_prior_day=False,
            tdo=19100.0,
            asia_high=19190.0,
            asia_low=19050.0,
            london_high=19185.0,
            london_low=19055.0,
            ny_q1_high=19180.0,
            ny_q1_low=19060.0,
        )
    )
    rows_brk.extend(_am_long_trigger_rows((2024, 7, 9), sweep_low=19041.0, trigger_close=19070.0))
    rows_brk.append(_row(2024, 7, 9, 8, 30, 19070.0, 19210.0, 19065.0, 19205.0))

    res_brk = BacktestSimulator(brk_cfg, zero_cost, starting_balance=100_000.0).run(
        pd.DataFrame(rows_brk)
    )
    assert len(res_brk.trades) == 2
    assert res_brk.trades[0].pnl_usd == pytest.approx(-3000.0)
    assert any(s.reason == "DAILY_BREAKER" for s in res_brk.skipped)
    assert res_brk.stats["skipped_daily_breaker"] == 1
    assert res_brk.trades[1].qt_day_id != res_brk.trades[0].qt_day_id
    assert res_brk.trades[1].exit_reason == "TP"
