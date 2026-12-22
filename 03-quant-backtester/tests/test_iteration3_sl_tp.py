"""Unit tests for Iteration 3 hybrid SL cap (`pct_price_capped`) and optional TP R:R cap."""

from datetime import datetime, timezone

import pytest

from quant_lab.config import StrategyConfig
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.ny_amdx import NyAmdxStrategy


def _utc_ms(year: int, month: int, day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


def _build_high_price_setup_bars(sl_wick_drop: float = 54.0) -> list[Bar]:
    """Build synthetic M15 bars at NQ ~20,000 where SL distance is ~sl_wick_drop + 1 pt.

    London high = 20600, London low = 20000, TDO = 20100.
    At 08:00 NY (EST), BEAR FVG [20005..20020] inverts with close=20025 -> Long.
    SL wick = 20025 - sl_wick_drop, SL price = wick - 1 -> sl_points = sl_wick_drop + 1.
    Nearest opposing target = LONDON_H = 20600 -> dist = 575 pts (~10R+!).
    """

    def ny_ms(hour: int, minute: int) -> int:
        return _utc_ms(2024, 2, 14, hour + 5, minute)

    wick = 20025.0 - sl_wick_drop
    return [
        Bar(ny_ms(0, 0), 20100.0, 20600.0, 20000.0, 20120.0),
        Bar(ny_ms(5, 45), 20120.0, 20150.0, 20050.0, 20080.0),
        Bar(ny_ms(6, 0), 20080.0, 20090.0, 20010.0, 20040.0),
        Bar(ny_ms(7, 15), 20040.0, 20060.0, 20020.0, 20030.0),
        Bar(ny_ms(7, 30), 20030.0, 20035.0, wick, wick + 5.0),
        Bar(ny_ms(7, 45), wick + 5.0, 20005.0, wick + 2.0, 20000.0),
        Bar(ny_ms(8, 0), 20000.0, 20028.0, 19998.0, 20025.0),
    ]


def test_pct_price_capped_enforces_hard_ceiling_at_high_nq_prices() -> None:
    # At price 20,025, sl_cap_pct=0.0030 allows 60.075 pts, while max_sl_points=50.0 caps at 50.0!
    # Setup has sl_points = 54 + 1 = 55.0 pts (> 50, < 60.075).
    bars_55 = _build_high_price_setup_bars(sl_wick_drop=54.0)

    s_uncapped = NyAmdxStrategy(StrategyConfig(sl_cap_mode="pct_price", sl_cap_pct=0.0030))
    ev_uncapped = [s_uncapped.on_bar(b, 0.0) for b in bars_55]
    assert isinstance(ev_uncapped[-1], SignalEvent)
    assert ev_uncapped[-1].sl_points == pytest.approx(55.0)

    s_capped = NyAmdxStrategy(
        StrategyConfig(sl_cap_mode="pct_price_capped", sl_cap_pct=0.0030, max_sl_points=50.0)
    )
    ev_capped = [s_capped.on_bar(b, 0.0) for b in bars_55]
    assert isinstance(ev_capped[-1], SkippedEvent)
    assert ev_capped[-1].reason == "SL_TOO_WIDE"

    # At lower price (~10,000), pct_price (0.30% = 30.075 pts) is tighter than max_sl_points=50.0!
    def ny_ms(hour: int, minute: int) -> int:
        return _utc_ms(2024, 2, 14, hour + 5, minute)

    bars_low_price = [
        Bar(ny_ms(0, 0), 10100.0, 10600.0, 10000.0, 10120.0),
        Bar(ny_ms(5, 45), 10120.0, 10150.0, 10050.0, 10080.0),
        Bar(ny_ms(6, 0), 10080.0, 10090.0, 10010.0, 10040.0),
        Bar(ny_ms(7, 15), 10040.0, 10060.0, 10020.0, 10030.0),
        Bar(ny_ms(7, 30), 10030.0, 10035.0, 9985.0, 9995.0),  # sl_points = 10025 - 9984 = 41 pts
        Bar(ny_ms(7, 45), 9995.0, 10005.0, 9990.0, 10000.0),
        Bar(ny_ms(8, 0), 10000.0, 10028.0, 9998.0, 10025.0),
    ]
    s_low_capped = NyAmdxStrategy(
        StrategyConfig(sl_cap_mode="pct_price_capped", sl_cap_pct=0.0030, max_sl_points=50.0)
    )
    ev_low = [s_low_capped.on_bar(b, 0.0) for b in bars_low_price]
    assert isinstance(ev_low[-1], SkippedEvent)
    assert ev_low[-1].reason == "SL_TOO_WIDE"  # 41 pts > 30.075 pts (pct leg binds!)


def test_max_tp_rr_caps_distant_htf_target_without_fabricating_trades() -> None:
    # Setup has sl_points = 36.0 pts, LONDON_H = 20600 (15.97R!)
    bars_36 = _build_high_price_setup_bars(sl_wick_drop=35.0)

    # Default max_tp_rr=0.0 keeps exact HTF level 20600
    s_def = NyAmdxStrategy(StrategyConfig(max_tp_rr=0.0))
    ev_def = [s_def.on_bar(b, 0.0) for b in bars_36][-1]
    assert isinstance(ev_def, SignalEvent)
    assert ev_def.tp_price == pytest.approx(20600.0)
    assert ev_def.target_rr == pytest.approx(575.0 / 36.0)

    # max_tp_rr=3.0 caps TP at 20025 + 3.0 * 36 = 20133.0 while preserving target_kind="LONDON_H"
    s_cap = NyAmdxStrategy(StrategyConfig(min_rr=2.5, max_tp_rr=3.0))
    ev_cap = [s_cap.on_bar(b, 0.0) for b in bars_36][-1]
    assert isinstance(ev_cap, SignalEvent)
    assert ev_cap.tp_price == pytest.approx(20025.0 + 3.0 * 36.0)
    assert ev_cap.target_rr == pytest.approx(3.0)
    assert ev_cap.target_kind == "LONDON_H"


def test_invalid_max_tp_rr_raises() -> None:
    with pytest.raises(ValueError, match="max_tp_rr"):
        NyAmdxStrategy(StrategyConfig(min_rr=3.0, max_tp_rr=-1.0))
    with pytest.raises(ValueError, match="max_tp_rr"):
        NyAmdxStrategy(StrategyConfig(min_rr=3.0, max_tp_rr=2.5))
