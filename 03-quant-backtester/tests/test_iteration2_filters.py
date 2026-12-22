"""Unit tests for Iteration 2 principled structural filters (window, macro blackout, reaction sources)."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.macro_calendar import (
    CPI_DATES,
    FOMC_DATES,
    NFP_DATES,
    is_macro_entry_blocked,
    should_macro_flatten,
)
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.ny_amdx import NyAmdxStrategy


def _utc_ms(year: int, month: int, day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


def test_macro_calendar_verified_dates_and_windows() -> None:
    # Known verified dates across 2020-2026 (including 2024-02-13 CPI & 2023-08-10 CPI)
    assert "2024-02-13" in CPI_DATES
    assert "2023-08-10" in CPI_DATES
    assert "2023-08-16" not in CPI_DATES
    assert "2024-04-05" in NFP_DATES
    assert "2024-06-12" in FOMC_DATES
    assert "2024-06-12" in CPI_DATES  # Famous June 12, 2024 dual CPI + FOMC day

    # CPI day (2024-02-13, EST): 08:30 ET release
    assert is_macro_entry_blocked("none", "2024-02-13", 510) is False
    assert is_macro_entry_blocked("window_flat", "2024-02-13", 465) is False  # 07:45 allowed
    assert is_macro_entry_blocked("window_flat", "2024-02-13", 480) is True  # 08:00 blocked
    assert is_macro_entry_blocked("window_flat", "2024-02-13", 495) is True  # 08:15 blocked
    assert is_macro_entry_blocked("window_flat", "2024-02-13", 510) is True  # 08:30 blocked
    assert is_macro_entry_blocked("window_flat", "2024-02-13", 525) is False  # 08:45 allowed
    assert should_macro_flatten("window_flat", "2024-02-13", 480) is False  # 08:00 not yet flat
    assert should_macro_flatten("window_flat", "2024-02-13", 495) is True  # 08:15 pre-release flat

    # session_block on CPI blocks all NY_AM, keeps NY_PM open
    assert is_macro_entry_blocked("session_block", "2024-02-13", 450) is True
    assert is_macro_entry_blocked("session_block", "2024-02-13", 705) is True
    assert is_macro_entry_blocked("session_block", "2024-02-13", 810) is False

    # FOMC day (2024-03-20): 14:00 ET release
    assert is_macro_entry_blocked("window_flat", "2024-03-20", 600) is False  # NY_AM allowed
    assert is_macro_entry_blocked("window_flat", "2024-03-20", 810) is True  # 13:30 blocked
    assert is_macro_entry_blocked("window_flat", "2024-03-20", 870) is True  # 14:30 blocked
    assert is_macro_entry_blocked("window_flat", "2024-03-20", 885) is False  # 14:45 allowed
    assert should_macro_flatten("window_flat", "2024-03-20", 810) is False
    assert should_macro_flatten("window_flat", "2024-03-20", 825) is True  # 13:45 flat before FOMC
    assert should_macro_flatten("session_block", "2024-03-20", 825) is True

    # full_day blocks both AM and PM on any macro date
    assert is_macro_entry_blocked("full_day", "2024-02-13", 840) is True
    assert is_macro_entry_blocked("full_day", "2024-03-20", 540) is True
    assert is_macro_entry_blocked("full_day", "2024-02-14", 510) is False


def _build_am_setup_bars(year: int, month: int, day: int, utc_offset_hours: int) -> list[Bar]:
    """Build synthetic M15 bars producing an A+ Long setup firing on the 08:00 NY bar.

    utc_offset_hours = 5 for EST (Feb), 4 for EDT (Jun).
    - London high = 10300, London low = 10000; TDO = 10100.
    - 07:30 NY sweeps London low (9990) -> activates long leg (reaction_kind = LONDON_L).
    - 07:30..07:45..08:00 sequence forms a BEAR LTF FVG and inverts cleanly on 08:00 NY bar!
    """

    def ny_ms(hour: int, minute: int) -> int:
        return _utc_ms(year, month, day, hour + utc_offset_hours, minute)

    bars = [
        # Midnight NY (TDO = 10100) + London range [10000, 10300]
        Bar(ny_ms(0, 0), 10100.0, 10300.0, 10000.0, 10120.0),
        Bar(ny_ms(5, 45), 10120.0, 10150.0, 10050.0, 10080.0),
        # NY_Q1 [06:00, 07:30): stays strictly inside [10010, 10090]
        Bar(ny_ms(6, 0), 10080.0, 10090.0, 10010.0, 10040.0),
        Bar(ny_ms(7, 15), 10040.0, 10060.0, 10020.0, 10030.0),
        # 07:30 NY (450): bar b3 of BEAR FVG (low=10015), sweeps nothing yet; wait let's sweep at 07:30!
        # Let's make 07:15 high-low create b3 (low=10015), 07:30 drop sweeps LONDON_L (9990) as middle bar,
        # 07:45 completes BEAR FVG [high=10005, low=9992] -> gap [10005..10015] (10 pts >= 1 pt),
        # and 08:00 NY (480) closes at 10020 (> 10015) -> A+ Long!
        # Entry=10020 (< TDO 10100), SL=9990-1=9989 (31 pts <= 50), Target=LONDON_H 10300 (9.0R >= 3.0).
        Bar(ny_ms(7, 30), 10030.0, 10035.0, 9990.0, 9995.0),
        Bar(ny_ms(7, 45), 9995.0, 10005.0, 9992.0, 10000.0),
        Bar(ny_ms(8, 0), 10000.0, 10028.0, 9998.0, 10025.0),
        # Post-entry bar at 08:15 NY (495) and 08:30 NY (510)
        Bar(ny_ms(8, 15), 10025.0, 10030.0, 10010.0, 10025.0),
        Bar(ny_ms(8, 30), 10025.0, 10040.0, 9950.0, 9960.0),  # 08:30 spike down past SL!
    ]
    return bars


def test_ny_am_entry_start_min_gates_entries_without_breaking_defaults() -> None:
    # Non-macro date: 2024-02-14 (EST = UTC-5)
    bars = _build_am_setup_bars(2024, 2, 14, utc_offset_hours=5)

    # Default ny_am_entry_start_min=450 (07:30): signal fires on 08:00 bar (480)
    strat_default = NyAmdxStrategy(StrategyConfig())
    events_default = [strat_default.on_bar(b, 0.0) for b in bars[:7]]
    assert isinstance(events_default[-1], SignalEvent)
    assert events_default[-1].side == "Long"
    assert events_default[-1].grade == "A+"

    # Trimmed ny_am_entry_start_min=510 (08:30): 08:00 bar is gated out
    strat_trimmed = NyAmdxStrategy(StrategyConfig(ny_am_entry_start_min=510))
    events_trimmed = [strat_trimmed.on_bar(b, 0.0) for b in bars[:7]]
    assert events_trimmed[-1] is None


def test_macro_blackout_blocks_entry_and_flattens_pre_release_position() -> None:
    # CPI date: 2024-02-13 (EST = UTC-5), 08:30 ET CPI print
    bars = _build_am_setup_bars(2024, 2, 13, utc_offset_hours=5)

    # 1. Under window_flat, signal firing on 08:00 bar (480) is blocked with MACRO_BLACKOUT
    strat_wf = NyAmdxStrategy(StrategyConfig(macro_blackout_mode="window_flat"))
    events_wf = [strat_wf.on_bar(b, 0.0) for b in bars[:7]]
    assert isinstance(events_wf[-1], SkippedEvent)
    assert events_wf[-1].reason == "MACRO_BLACKOUT"
    assert strat_wf.stats()["skipped_macro_blackout"] == 1

    # 2. If a trade is already open from an earlier 07:45 signal bar (filled at 08:00 open),
    #    simulator flattens it at 08:15 open with exit_reason="MACRO_FLAT" BEFORE the 08:30 spike!
    def ny_ms(hour: int, minute: int) -> int:
        return _utc_ms(2024, 2, 13, hour + 5, minute)

    early_bars = [
        Bar(ny_ms(0, 0), 10100.0, 10300.0, 10000.0, 10120.0),
        Bar(ny_ms(5, 45), 10120.0, 10150.0, 10050.0, 10080.0),
        Bar(ny_ms(6, 0), 10080.0, 10090.0, 10010.0, 10040.0),
        Bar(ny_ms(7, 0), 10040.0, 10060.0, 10020.0, 10030.0),
        Bar(ny_ms(7, 15), 10030.0, 10035.0, 9990.0, 9995.0),  # sweeps LONDON_L during NY_Q1
        Bar(ny_ms(7, 30), 9995.0, 10005.0, 9992.0, 10000.0),  # completes BEAR FVG [10005..10020]
        Bar(ny_ms(7, 45), 10000.0, 10025.0, 9998.0, 10022.0),  # 07:45 signal -> fills at 08:00 open
        Bar(ny_ms(8, 0), 10022.0, 10028.0, 10015.0, 10024.0),  # live at 08:00
        Bar(ny_ms(8, 15), 10024.0, 10026.0, 10018.0, 10020.0),  # flattened at 08:15 open!
        Bar(ny_ms(8, 30), 10020.0, 10025.0, 9900.0, 9910.0),  # 08:30 CPI crash avoided!
    ]
    df = pd.DataFrame(
        [
            {
                "ts_ms": b.ts_ms,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": 1.0,
            }
            for b in early_bars
        ]
    )
    res = BacktestSimulator(
        StrategyConfig(macro_blackout_mode="window_flat"),
        CostConfig(
            spread_ny_am=0.0,
            spread_ny_open=0.0,
            spread_ny_pm=0.0,
            commission_rt_pts=0.0,
            slippage_per_side_pts=0.0,
        ),
    ).run(df)
    assert len(res.trades) == 1
    assert res.trades[0].exit_reason == "MACRO_FLAT"
    assert res.trades[0].exit_ts_ms == ny_ms(8, 15)
    assert res.trades[0].exit_price == pytest.approx(10024.0)


def test_reaction_source_mode_filters_triggers_while_preserving_consumption_and_targets() -> None:
    # Build a day where ONLY PDH/PDL triggers a reaction (no London/Asia/NY_Q1 sweep)
    def ny_ms(day: int, hour: int, minute: int) -> int:
        return _utc_ms(2024, 2, day, hour + 5, minute)

    bars_pdl_only = [
        Bar(ny_ms(14, 10, 0), 10200.0, 10400.0, 10000.0, 10250.0),
        Bar(ny_ms(15, 7, 30), 10150.0, 10160.0, 10030.0, 10040.0),  # TDO=10150, b3 low=10030
        Bar(ny_ms(15, 7, 45), 10040.0, 10045.0, 9990.0, 9995.0),  # sweeps ONLY PDL=10000!
        Bar(ny_ms(15, 8, 0), 9995.0, 10010.0, 9992.0, 10005.0),  # completes BEAR FVG [10010..10030]
        Bar(ny_ms(15, 8, 15), 10005.0, 10038.0, 10002.0, 10035.0),  # inverts BEAR FVG!
    ]

    # Under "all", PDL reaction triggers Long targeting PDH (10400)
    s_all = NyAmdxStrategy(StrategyConfig(reaction_source_mode="all"))
    ev_all = [s_all.on_bar(b, 0.0) for b in bars_pdl_only]
    assert isinstance(ev_all[-1], SignalEvent)
    assert ev_all[-1].htf_reaction_kind == "PDL"
    assert ev_all[-1].target_kind == "PDH"

    # Under "sessions_h1fvg", PDL is NOT an allowed reaction source -> no signal fires!
    s_sh = NyAmdxStrategy(StrategyConfig(reaction_source_mode="sessions_h1fvg"))
    ev_sh = [s_sh.on_bar(b, 0.0) for b in bars_pdl_only]
    assert ev_sh[-1] is None
    # Yet PDL WAS swept and MUST still be marked consumed!
    assert s_sh._sessions._pdl_lvl is not None
    assert s_sh._sessions._pdl_lvl.consumed is True


def test_ny_pm_entry_end_min_gates_late_pm_entries() -> None:
    def ny_ms(hour: int, minute: int) -> int:
        return _utc_ms(2024, 2, 14, hour + 5, minute)

    bars = [
        Bar(ny_ms(0, 0), 10100.0, 10300.0, 10000.0, 10120.0),  # TDO=10100, London [10000, 10300]
        Bar(ny_ms(14, 15), 10040.0, 10050.0, 10020.0, 10030.0),  # b3 low=10020
        Bar(ny_ms(14, 30), 10030.0, 10035.0, 9990.0, 9995.0),  # sweeps LONDON_L
        Bar(ny_ms(14, 45), 9995.0, 10005.0, 9992.0, 10000.0),  # BEAR FVG [10005..10020]
        Bar(ny_ms(15, 0), 10000.0, 10028.0, 9998.0, 10025.0),  # 15:00 bar (ny_min=900) inverts!
    ]
    s_default = NyAmdxStrategy(StrategyConfig())
    ev_def = [s_default.on_bar(b, 0.0) for b in bars]
    assert isinstance(ev_def[-1], SignalEvent)
    assert ev_def[-1].session_block == "NY_PM"

    s_trim = NyAmdxStrategy(StrategyConfig(ny_pm_entry_end_min=900))
    ev_trim = [s_trim.on_bar(b, 0.0) for b in bars]
    assert ev_trim[-1] is None


def test_invalid_iteration2_config_values_raise() -> None:
    with pytest.raises(ValueError, match="ny_am_entry_start_min"):
        NyAmdxStrategy(StrategyConfig(ny_am_entry_start_min=400))
    with pytest.raises(ValueError, match="ny_pm_entry_end_min"):
        NyAmdxStrategy(StrategyConfig(ny_pm_entry_end_min=960))
    with pytest.raises(ValueError, match="macro_blackout_mode"):
        NyAmdxStrategy(StrategyConfig(macro_blackout_mode="bad"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reaction_source_mode"):
        NyAmdxStrategy(StrategyConfig(reaction_source_mode="bad"))  # type: ignore[arg-type]
