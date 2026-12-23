"""Unit tests for Task 1: Shared v2 engine infrastructure."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from quant_lab.config import (
    CostConfig,
    PortfolioConfig,
    QtQ1xConfig,
    QtTdoMrConfig,
    StrategyConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.macro_calendar import count_news_window_violations
from quant_lab.engine.sessions import is_eod_flat_time
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.strategies.base import Bar, SignalEvent, TradeRecord


def _edt_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 4 * 3600) * 1000


def _est_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 5 * 3600) * 1000


def test_cost_presets_and_london_spread_tier() -> None:
    nq = cost_config_for_symbol("NAS100")
    es = cost_config_for_symbol("SP500")
    assert nq.spread_ny_am == pytest.approx(1.5)
    assert nq.spread_london == pytest.approx(1.5)
    assert es.spread_ny_am < nq.spread_ny_am
    assert es.spread_ny_am == pytest.approx(0.5)
    assert es.spread_london == pytest.approx(0.5)

    nq_2x = cost_config_for_symbol("NAS100", stress_multiplier=2.0)
    assert nq_2x.stress_multiplier == pytest.approx(2.0)
    assert CostModel(nq_2x).spread_at(3, 0) == pytest.approx(3.0)

    cm = CostModel(CostConfig(spread_ny_am=1.5, spread_london=2.0))
    assert cm.spread_at(3, 0) == pytest.approx(2.0)   # London 03:00 NY
    assert cm.spread_at(10, 0) == pytest.approx(1.5)  # NY AM
    # Backward compatibility when spread_london is None
    assert CostModel(CostConfig()).spread_at(3, 0) == pytest.approx(1.5)


def test_simulator_pluggable_strategy_tp_none_and_1545_eod() -> None:
    class _OneShotLong:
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
            if not self.fired:
                self.fired = True
                return SignalEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=19912,
                    side="Long",
                    grade="A+",
                    risk_mult=1.0,
                    session_block="NY_AM",
                    quarter_90m=2,
                    expected_entry_price=bar.close,
                    sl_price=bar.close - 20.0,
                    tp_price=None,
                    sl_points=20.0,
                    target_rr=0.0,
                    htf_reaction_kind="Q1_BOX",
                    target_kind="TIME_EOD",
                    trade_num_in_day=1,
                )
            return None

    def _r(hh: int, mm: int, o: float, h: float, lo: float, c: float) -> dict[str, float | int]:
        return {
            "ts_ms": _edt_ms(2024, 7, 8, hh, mm),
            "open": o,
            "high": h,
            "low": lo,
            "close": c,
            "volume": 100.0,
        }

    df = pd.DataFrame(
        [
            _r(10, 0, 19000, 19010, 18995, 19005),
            _r(10, 15, 19005, 19060, 19000, 19050),  # Entry fill at 19005 open; no TP cap -> stays open
            _r(15, 45, 19080, 19090, 19075, 19085),  # Hard 15:45 EOD flat at 19080 open!
        ]
    )
    zero = CostConfig(0.0, 0.0, 0.0, 0.0, 0.0)
    res = BacktestSimulator(
        StrategyConfig(), zero, strategy_factory=_OneShotLong, eod_flat_min_ny=945
    ).run(df)
    assert len(res.trades) == 1
    assert res.trades[0].exit_reason == "EOD_FLAT"
    assert res.trades[0].tp_price is None
    assert res.trades[0].exit_price == pytest.approx(19080.0)
    assert res.trades[0].realized_r == pytest.approx((19080.0 - 19005.0) / 20.0)


def test_simulator_tp_none_with_be_1r_and_override_kwargs() -> None:
    class _OneShotShort:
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
            if not self.fired:
                self.fired = True
                return SignalEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=19912,
                    side="Short",
                    grade="A+",
                    risk_mult=1.0,
                    session_block="LONDON",
                    quarter_90m=1,
                    expected_entry_price=bar.close,
                    sl_price=bar.close + 20.0,
                    tp_price=None,
                    sl_points=20.0,
                    target_rr=0.0,
                    htf_reaction_kind="Q1_BOX",
                    target_kind="TIME_EOD",
                    trade_num_in_day=1,
                )
            return None

    def _r(hh: int, mm: int, o: float, h: float, lo: float, c: float) -> dict[str, float | int]:
        return {
            "ts_ms": _edt_ms(2024, 7, 8, hh, mm),
            "open": o,
            "high": h,
            "low": lo,
            "close": c,
            "volume": 100.0,
        }

    df = pd.DataFrame(
        [
            _r(3, 0, 19000, 19010, 18995, 19000),
            _r(3, 15, 19000, 19005, 18975, 18985),  # Entry at 19000, favorable=25 >= 20 (1R) -> moves SL to BE
            _r(3, 30, 18985, 19002, 18980, 18995),  # Hits BE SL at 19000!
        ]
    )
    zero = CostConfig(0.0, 0.0, 0.0, 0.0, 0.0)
    res = BacktestSimulator(
        StrategyConfig(),
        zero,
        strategy_factory=_OneShotShort,
        eod_flat_min_ny=945,
        macro_blackout_mode="window_flat",
        management_mode="be_1r",
        base_risk_pct=0.25,
        daily_loss_breaker_pct=2.0,
        early_close_eod=True,
    ).run(df)
    assert len(res.trades) == 1
    assert res.trades[0].session_block == "LONDON"
    assert res.trades[0].exit_reason == "SL"
    assert res.trades[0].exit_price == pytest.approx(19000.0)
    assert res.trades[0].risk_usd == pytest.approx(250.0)
    assert res.trades[0].realized_r == pytest.approx(0.0)


def test_news_safe_invariant_rejects_plus_minus_5m_fills() -> None:
    # 2024-02-13 is an official CPI date (08:30 EST)
    cpi_open_hold = TradeRecord(
        trade_id="BAD_HOLD",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_est_ms(2024, 2, 13, 8, 15),
        exit_ts_ms=_est_ms(2024, 2, 13, 8, 40),
        qt_day_id=19766,
        entry_price=17700.0,
        exit_price=17650.0,
        sl_price=17680.0,
        tp_price=17760.0,
        sl_points=20.0,
        target_rr=3.0,
        risk_usd=500.0,
        pnl_usd=-1250.0,
        realized_r=-2.5,
        exit_reason="SL",
    )
    cpi_entry_3m = TradeRecord(
        trade_id="BAD_ENTRY",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_est_ms(2024, 2, 13, 8, 33),
        exit_ts_ms=_est_ms(2024, 2, 13, 9, 15),
        qt_day_id=19766,
        entry_price=17700.0,
        exit_price=17760.0,
        sl_price=17680.0,
        tp_price=17760.0,
        sl_points=20.0,
        target_rr=3.0,
        risk_usd=500.0,
        pnl_usd=1500.0,
        realized_r=3.0,
        exit_reason="TP",
    )
    clean_trade = TradeRecord(
        trade_id="OK",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_est_ms(2024, 2, 13, 10, 0),
        exit_ts_ms=_est_ms(2024, 2, 13, 11, 0),
        qt_day_id=19766,
        entry_price=17700.0,
        exit_price=17740.0,
        sl_price=17680.0,
        tp_price=17740.0,
        sl_points=20.0,
        target_rr=2.0,
        risk_usd=500.0,
        pnl_usd=1000.0,
        realized_r=2.0,
        exit_reason="TP",
    )
    # 2024-06-12 is a dual CPI (08:30 EDT) + FOMC (14:00 EDT) date
    fomc_bad = TradeRecord(
        trade_id="BAD_FOMC",
        side="Short",
        grade="A+",
        session_block="NY_PM",
        trade_num_in_day=1,
        entry_ts_ms=_edt_ms(2024, 6, 12, 13, 55),
        exit_ts_ms=_edt_ms(2024, 6, 12, 14, 15),
        qt_day_id=19886,
        entry_price=19500.0,
        exit_price=19480.0,
        sl_price=19520.0,
        tp_price=None,
        sl_points=20.0,
        target_rr=0.0,
        risk_usd=500.0,
        pnl_usd=500.0,
        realized_r=1.0,
        exit_reason="EOD_FLAT",
    )
    pre_news_flat_ok = TradeRecord(
        trade_id="FLAT_0815_OK",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=_est_ms(2024, 2, 13, 7, 45),
        exit_ts_ms=_est_ms(2024, 2, 13, 8, 15),
        qt_day_id=19766,
        entry_price=17700.0,
        exit_price=17710.0,
        sl_price=17680.0,
        tp_price=None,
        sl_points=20.0,
        target_rr=0.0,
        risk_usd=500.0,
        pnl_usd=250.0,
        realized_r=0.5,
        exit_reason="MACRO_FLAT",
    )

    bad = count_news_window_violations(
        [cpi_open_hold, cpi_entry_3m, clean_trade, fomc_bad, pre_news_flat_ok], window_min=5
    )
    assert {v["trade_id"] for v in bad} == {"BAD_HOLD", "BAD_ENTRY", "BAD_FOMC"}
    # Wider window_min=15 catches the 08:15 MACRO_FLAT boundary too
    bad_15 = count_news_window_violations([pre_news_flat_ok], window_min=15)
    assert {v["trade_id"] for v in bad_15} == {"FLAT_0815_OK"}

    assert is_eod_flat_time("2024-07-08", 944, normal_flat_min=945) is False
    assert is_eod_flat_time("2024-07-08", 945, normal_flat_min=945) is True

    assert isinstance(QtQ1xConfig(), QtQ1xConfig)
    assert isinstance(QtTdoMrConfig(), QtTdoMrConfig)
    assert isinstance(PortfolioConfig(), PortfolioConfig)
