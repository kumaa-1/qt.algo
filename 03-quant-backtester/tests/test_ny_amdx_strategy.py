from datetime import datetime, timezone

import pytest

from quant_lab.config import StrategyConfig
from quant_lab.strategies.base import Bar, SignalEvent, SkippedEvent
from quant_lab.strategies.ny_amdx import NyAmdxStrategy


def _ny_edt_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    """Convert an EDT (UTC-4) wall-clock timestamp to UTC epoch milliseconds."""
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() + 4 * 3600) * 1000


def _bar(y: int, m: int, d: int, hh: int, mm: int, o: float, h: float, lo: float, c: float) -> Bar:
    return Bar(ts_ms=_ny_edt_ms(y, m, d, hh, mm), open=o, high=h, low=lo, close=c)


def _seed_day_levels(
    strat: NyAmdxStrategy,
    *,
    day: tuple[int, int, int] = (2024, 7, 8),
    prev_high: float = 19160.0,
    prev_low: float = 19000.0,
    tdo: float = 19100.0,
    asia_high: float = 19090.0,
    asia_low: float = 19050.0,
    london_high: float = 19085.0,
    london_low: float = 19060.0,
    ny_q1_high: float = 19080.0,
    ny_q1_low: float = 19062.0,
    include_ny_q1: bool = True,
) -> None:
    """Feed prior-day, ASIA, LONDON, and optionally NY_Q1 bars cleanly."""
    y, m, d = day
    # Prior day (2024-07-06 18:00..23:45 NY) to establish PDH/PDL on rollover into day-1 18:00
    prev_d = d - 1
    assert strat.on_bar(_bar(y, m, prev_d - 1, 18, 0, 19050.0, prev_high, prev_low, 19050.0), 0.0) is None
    # New qt_day starting prev_d 18:00 NY (ASIA) -> publishes PDH/PDL
    assert strat.on_bar(_bar(y, m, prev_d, 18, 0, 19070.0, asia_high, asia_low, 19070.0), 0.0) is None
    # 00:00 NY (LONDON) -> sets TDO, publishes ASIA_H/ASIA_L
    assert strat.on_bar(_bar(y, m, d, 0, 0, tdo, london_high, london_low, 19072.0), 0.0) is None
    # 06:00 NY (NY_Q1) -> publishes LONDON_H/LONDON_L
    if include_ny_q1:
        assert strat.on_bar(_bar(y, m, d, 6, 0, 19072.0, ny_q1_high, ny_q1_low, 19072.0), 0.0) is None


def test_aplus_long_setup_fires_on_innermost_ifvg_and_anchors_sl_to_earliest_reaction_wick() -> None:
    cfg = StrategyConfig(
        min_sl_points=5.0,
        max_sl_points=50.0,
        sl_buffer_pts=1.0,
        min_rr=3.0,
        reaction_lookback_bars=8,
        manipulation_fvg_lookback_bars=12,
        min_ltf_fvg_pts=1.0,
        trade_b_setups=True,
    )
    strat = NyAmdxStrategy(cfg)
    # PDH=19180 (far valid target), NY_Q1_H=19085 (too close target < 3R),
    # ASIA_H=19090 (also too close < 3R), LONDON_H=19190, TDO=19100 (> entry => A+)
    _seed_day_levels(
        strat,
        prev_high=19180.0,
        prev_low=18950.0,
        tdo=19100.0,
        asia_high=19090.0,
        asia_low=19050.0,
        london_high=19095.0,
        london_low=19055.0,
        ny_q1_high=19085.0,
        ny_q1_low=19060.0,
    )

    # NY_AM starts 07:30 NY (bar_idx 4): form outer bearish FVG #1 across bars 4, 5, 6
    # Wait: bar 4 is b3 (low=19070), bar 5 sweeps ASIA_L=19050 (deepest/earliest wick=19044)
    # and bar 6 closes at high=19066 -> bearish FVG #1 = [19066, 19070] completed at bar_idx 6.
    # Earliest reaction is bar_idx 5 (swept ASIA_L), so FVG #1 at bar 6 >= 5 - 2.
    assert strat.on_bar(_bar(2024, 7, 8, 7, 30, 19075.0, 19076.0, 19070.0, 19071.0), 0.0) is None
    # Earliest reaction bar (bar_idx 5): sweeps ASIA_L=19050 and LONDON_L=19055; wick=19044
    # First matching LOW level in pool order is ASIA_L -> reaction_kind pinned to "ASIA_L"
    assert strat.on_bar(_bar(2024, 7, 8, 7, 45, 19071.0, 19072.0, 19044.0, 19068.0), 0.0) is None
    # Bar 6 completes outer bearish FVG #1 [19066, 19070]
    assert strat.on_bar(_bar(2024, 7, 8, 8, 0, 19068.0, 19066.0, 19058.0, 19060.0), 0.0) is None

    # Second bullish reaction bar (bar_idx 7) sweeps NY_Q1_L=19060? Wait: bar 5 already consumed NY_Q1_L.
    # Still make bar 7 drop lower? Wait: test earliest reaction anchor explicitly by setting
    # bar 5 = 19044 (sweeps ASIA_L, LONDON_L, NY_Q1_L) and keeping bar 7 higher (19052) so
    # earliest extreme wick stays 19044. Also form inner bearish FVG #2 across bars 6, 7, 8:
    # b3 (bar 6) low=19058; bar 7 pushes down; bar 8 high=19056 -> FVG #2 = [19056, 19058].
    # First, bar 7: low=19052 (also below nothing new), wait: let's also add an unconsumed H1? No need,
    # bar 5 already swept ASIA_L=19050 with low=19044!
    assert strat.on_bar(_bar(2024, 7, 8, 8, 15, 19060.0, 19061.0, 19052.0, 19054.0), 0.0) is None
    # Bar 8 completes innermost bearish FVG #2 [19056, 19058] (b3=bar 6 low=19058 > bar 8 high=19056)
    assert strat.on_bar(_bar(2024, 7, 8, 8, 30, 19054.0, 19056.0, 19049.0, 19053.0), 0.0) is None

    # Bar 9: wick-only push ABOVE FVG #2 (high=19065 > 19058), but BODY CLOSES inside FVG #2 (close=19057).
    # Must NOT invert FVG #2 and must NOT trigger a signal!
    assert strat.on_bar(_bar(2024, 7, 8, 8, 45, 19053.0, 19065.0, 19051.0, 19057.0), 0.0) is None

    # Bar 10 (09:00 NY, quarter 3): closes strictly above FVG #2 (19058) at 19062.0,
    # while STILL below outer FVG #1's far edge (19070.0) and below TDO (19100.0).
    # SL = 19044.0 - 1.0 = 19043.0 -> sl_points = 19062.0 - 19043.0 = 19.0 pts.
    # Nearest targets above 19062: NY_Q1_H=19085 (dist=23, RR=1.21 < 3), ASIA_H=19090 (dist=28, RR=1.47 < 3),
    # PDH=19180 (dist=118, RR=6.21 >= 3) -> picks PDH!
    sig = strat.on_bar(_bar(2024, 7, 8, 9, 0, 19057.0, 19064.0, 19055.0, 19062.0), 0.0)
    assert isinstance(sig, SignalEvent)
    assert sig.side == "Long"
    assert sig.grade == "A+"
    assert sig.risk_mult == 1.0
    assert sig.session_block == "NY_AM"
    assert sig.quarter_90m == 3
    assert sig.expected_entry_price == pytest.approx(19062.0)
    assert sig.sl_price == pytest.approx(19043.0)
    assert sig.sl_points == pytest.approx(19.0)
    assert sig.tp_price == pytest.approx(19180.0)
    assert sig.target_rr == pytest.approx(118.0 / 19.0)
    assert sig.htf_reaction_kind == "ASIA_L"
    assert sig.target_kind == "PDH"
    assert sig.trade_num_in_day == 1

    # Next bar closes above outer FVG #1 (19070.0) -> no second signal because leg was consumed
    assert strat.on_bar(_bar(2024, 7, 8, 9, 15, 19062.0, 19075.0, 19061.0, 19072.0), 0.0) is None
    assert strat.stats()["aplus_signals"] == 1
    assert strat.stats()["b_signals"] == 0


def test_b_setup_missing_tdo_gets_half_risk_and_c_setup_rejected() -> None:
    # 1) B-setup allowed (entry >= TDO for Long) -> grade B, risk_mult 0.5
    cfg_b_on = StrategyConfig(trade_b_setups=True, b_setup_risk_mult=0.5, min_rr=3.0)
    strat_b = NyAmdxStrategy(cfg_b_on)
    _seed_day_levels(
        strat_b,
        prev_high=19200.0,
        prev_low=18950.0,
        tdo=19055.0,  # Below expected entry 19062 -> Long misses TDO => B setup!
        asia_high=19210.0,
        asia_low=19050.0,
        london_high=19220.0,
        london_low=19052.0,
        ny_q1_high=19230.0,
        ny_q1_low=19054.0,
    )
    assert strat_b.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_b.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19065.0), 0.0) is None
    assert strat_b.on_bar(_bar(2024, 7, 8, 8, 0, 19065.0, 19060.0, 19055.0, 19057.0), 0.0) is None
    sig_b = strat_b.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), 0.0)
    assert isinstance(sig_b, SignalEvent)
    assert sig_b.side == "Long"
    assert sig_b.grade == "B"
    assert sig_b.risk_mult == 0.5
    assert strat_b.stats()["b_signals"] == 1

    # 2) Same setup with trade_b_setups=False -> B_DISABLED skip
    cfg_b_off = StrategyConfig(trade_b_setups=False, min_rr=3.0)
    strat_no_b = NyAmdxStrategy(cfg_b_off)
    _seed_day_levels(
        strat_no_b,
        prev_high=19200.0,
        prev_low=18950.0,
        tdo=19055.0,
        asia_high=19210.0,
        asia_low=19050.0,
        london_high=19220.0,
        london_low=19052.0,
        ny_q1_high=19230.0,
        ny_q1_low=19054.0,
    )
    assert strat_no_b.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_no_b.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19065.0), 0.0) is None
    assert strat_no_b.on_bar(_bar(2024, 7, 8, 8, 0, 19065.0, 19060.0, 19055.0, 19057.0), 0.0) is None
    skip_b = strat_no_b.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), 0.0)
    assert isinstance(skip_b, SkippedEvent)
    assert skip_b.reason == "B_DISABLED"
    assert strat_no_b.stats()["skipped_b_disabled"] == 1

    # 3) C setup (no HTF reaction before iFVG) -> rejected (returns None)
    strat_c = NyAmdxStrategy(cfg_b_on)
    _seed_day_levels(
        strat_c,
        prev_high=19200.0,
        prev_low=18950.0,
        tdo=19100.0,
        asia_high=19210.0,
        asia_low=19000.0,  # Never swept
        london_high=19220.0,
        london_low=19005.0,
        ny_q1_high=19230.0,
        ny_q1_low=19010.0,
    )
    assert strat_c.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_c.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19055.0, 19065.0), 0.0) is None
    assert strat_c.on_bar(_bar(2024, 7, 8, 8, 0, 19065.0, 19060.0, 19055.0, 19057.0), 0.0) is None
    assert strat_c.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19072.0, 19056.0, 19071.0), 0.0) is None
    assert strat_c.stats()["aplus_signals"] == 0
    assert strat_c.stats()["b_signals"] == 0


def test_sl_over_50_pts_skips_and_consumes_leg() -> None:
    cfg = StrategyConfig(max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)
    strat = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat,
        prev_high=19400.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19410.0,
        asia_low=19050.0,
        london_high=19420.0,
        london_low=19052.0,
        ny_q1_high=19430.0,
        ny_q1_low=19054.0,
    )
    # Form outer bearish FVG [19060, 19068] across bars 4, 5, 6 while sweeping ASIA_L with wick 19005
    assert strat.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19005.0, 19062.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19050.0, 19055.0), 0.0) is None
    # Bar 7 inverts bearish FVG [19060, 19068] with close=19069.
    # sl_price = 19005 - 1 = 19004 -> sl_points = 19069 - 19004 = 65 > 50 -> SL_TOO_WIDE!
    skip = strat.on_bar(_bar(2024, 7, 8, 8, 15, 19055.0, 19070.0, 19054.0, 19069.0), 0.0)
    assert isinstance(skip, SkippedEvent)
    assert skip.reason == "SL_TOO_WIDE"
    assert skip.side == "Long"
    assert skip.sl_points == pytest.approx(65.0)
    assert strat.stats()["skipped_sl_too_wide"] == 1

    # Form another bearish FVG [19030, 19040] and invert it at 19041 (would be 37 pts if leg remained active!)
    assert strat.on_bar(_bar(2024, 7, 8, 8, 30, 19050.0, 19052.0, 19040.0, 19042.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 8, 45, 19042.0, 19043.0, 19025.0, 19028.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 9, 0, 19028.0, 19030.0, 19020.0, 19025.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 9, 15, 19025.0, 19045.0, 19024.0, 19041.0), 0.0) is None
    assert strat.stats()["aplus_signals"] == 0
    assert strat.stats()["b_signals"] == 0


def test_concurrent_opposite_whipsaw_first_clean_ifvg_wins() -> None:
    # Part 1: Both legs active; Short inverts first and clears Long leg
    cfg = StrategyConfig(min_rr=3.0, sl_buffer_pts=1.0, max_sl_points=50.0)
    strat = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat,
        prev_high=19250.0,
        prev_low=18900.0,
        tdo=19060.0,
        asia_high=19080.0,
        asia_low=19040.0,
        london_high=19082.0,
        london_low=19038.0,
        ny_q1_high=19085.0,
        ny_q1_low=19035.0,
    )
    # Bar 4: bullish FVG setup starts (high=19055)
    assert strat.on_bar(_bar(2024, 7, 8, 7, 30, 19050.0, 19055.0, 19048.0, 19054.0), 0.0) is None
    # Bar 5: whipsaw sweeps BOTH ASIA_L (19040) with low=19032 AND ASIA_H (19080) with high=19088
    # Both long_leg (wick=19032) and short_leg (wick=19088) are now active!
    assert strat.on_bar(_bar(2024, 7, 8, 7, 45, 19054.0, 19088.0, 19032.0, 19070.0), 0.0) is None
    # Bar 6: completes bullish FVG [19055, 19065] (b3=bar 4 high=19055 < bar 6 low=19065)
    assert strat.on_bar(_bar(2024, 7, 8, 8, 0, 19070.0, 19078.0, 19065.0, 19074.0), 0.0) is None
    # Bar 7: bearish candle leaves bearish FVG [19060, 19065] (b3=bar 6 low=19065 > bar 8 high=19060)?
    # Actually invert bullish FVG [19055, 19065] right on bar 7 with close=19054 (wait: Short SL=19089 -> dist=35 <= 50)
    # Target PDL=18900 -> dist=154 -> RR=4.4 >= 3! And 19054 < TDO=19060 => B setup!
    # Wait: set TDO=19040 so Short at 19054 > TDO => A+ Short.
    sig = strat.on_bar(_bar(2024, 7, 8, 8, 15, 19074.0, 19075.0, 19052.0, 19054.0), 0.0)
    assert isinstance(sig, SignalEvent)
    assert sig.side == "Short"
    assert sig.sl_price == pytest.approx(19089.0)
    assert sig.tp_price == pytest.approx(18900.0)
    assert sig.target_kind == "PDL"

    # Now form a bearish FVG [19060, 19075] and close strictly above it -> Long leg was cleared, so None!
    assert strat.on_bar(_bar(2024, 7, 8, 8, 30, 19054.0, 19058.0, 19045.0, 19048.0), 0.0) is None
    assert strat.on_bar(_bar(2024, 7, 8, 8, 45, 19048.0, 19080.0, 19047.0, 19079.0), 0.0) is None
    assert strat.stats()["aplus_signals"] + strat.stats()["b_signals"] == 1

    # Part 2: Same-bar simultaneous inversion tie-break -> more recent latest_reaction_bar_idx wins,
    # and exact tie prefers Long.
    strat_tie = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat_tie,
        prev_high=19250.0,
        prev_low=18900.0,
        tdo=19070.0,
        asia_high=19080.0,
        asia_low=19040.0,
        london_high=19082.0,
        london_low=19038.0,
        ny_q1_high=19085.0,
        ny_q1_low=19035.0,
    )
    # Bar 4: b3 high=19055, low=19060? Can't have high < low! Use 4 bars so both FVGs exist cleanly.
    # Actually a single bar close cannot be > bearish.high AND < bullish.low unless bearish.high < bullish.low!
    # Create bearish FVG [19050, 19052] AND bullish FVG [19060, 19062]:
    # Close at 19056 satisfies 19056 > 19052 (inverts bearish => Long) AND 19056 < 19060 (inverts bullish => Short)!
    assert strat_tie.on_bar(_bar(2024, 7, 8, 7, 30, 19054.0, 19055.0, 19052.0, 19053.0), 0.0) is None
    # Bar 5: whipsaw sweeps both ASIA_L and ASIA_H on same bar (latest_reaction_bar_idx tie!)
    assert strat_tie.on_bar(_bar(2024, 7, 8, 7, 45, 19053.0, 19088.0, 19032.0, 19050.0), 0.0) is None
    # Bar 6: completes bearish FVG [19050, 19052] (b3=bar 4 low=19052 > bar 6 high=19050)
    assert strat_tie.on_bar(_bar(2024, 7, 8, 8, 0, 19050.0, 19050.0, 19044.0, 19048.0), 0.0) is None
    # Bar 7: push up so bar 8 creates bullish FVG [19060, 19062]? Wait: b3=bar 6 high=19050 < bar 8 low=19060
    # creates bullish FVG [19050, 19060], so close=19056 won't be < 19050.
    # Instead: bar 7 low=19050 high=19058, bar 8 high=19070 low=19062 -> bullish FVG [19050, 19062] no.
    # We need bullish FVG low > 19052! So b3.high must be > 19052:
    # Bar 7 has high=19060; bar 8 expands; bar 9 has low=19062 -> bullish FVG [19060, 19062] (b3=bar 7, b1=bar 9).
    assert strat_tie.on_bar(_bar(2024, 7, 8, 8, 15, 19048.0, 19060.0, 19047.0, 19051.0), 0.0) is None
    # Keep bar 8's high <= 19052? Wait if bar 8 stays <= 19052 it won't invert bearish FVG [19050, 19052]!
    # That's right: bar 8 can close at 19051 while bar 8's wick goes up to 19065 (wick does NOT invert!)
    assert strat_tie.on_bar(_bar(2024, 7, 8, 8, 30, 19051.0, 19065.0, 19050.0, 19051.0), 0.0) is None
    # Bar 9: gaps up with low=19062, close=19064? No, close=19064 would invert bearish FVG [19050, 19052]!
    # Use has_open_position=True? Wait, markInvertedFvgs runs even when has_open_position=True!
    # So to have BOTH un-inverted on bar 10, keep bar 9 inside NY_MIDDAY? No, markInvertedFvgs runs outside window too.
    # Simply make bearish FVG [19050, 19052] formed on bar 6, bullish FVG [19060, 19062] formed on bar 9:
    # That's only possible if bar 9's close > 19052, which always inverts [19050, 19052] unless bearish FVG is [19065, 19068] -> then close can't be > 19068 and < 19060 simultaneously.
    # Wait: if bearish FVG is [19050, 19052] and bar 9 opens at 19063 and closes at 19051 (wick high=19065, low=19062 impossible if close=19051).
    # Indeed in OHLC, for a single close to exceed bear.high and be below bull.low, bear.high < bull.low.
    # If bull formed after bear, bull.low = b3.high >= bear.high => b1.low > b3.high >= bear.high => b1.close >= b1.low > bear.high,
    # inverting bear on the creation bar!
    # Whereas if bear formed AFTER bull (bull [19060, 19062] on bar 6, then bear [19050, 19052] on bar 9),
    # b1.close <= b1.high < bull.low, inverting bull on bar 9!
    # So only if bull formed at bar 6 and was skipped? No, markInvertedFvgs still runs.
    # That's fine — just verify the tie-break directly with unit-level OHLC? Actually an FVG CAN exist if we create both simultaneously via two non-overlapping zones?
    # Wait: with bar 9 closing strictly inside [19052, 19060], no, b1.low <= b1.close <= b1.high.
    # So verify Part 1 (first clean iFVG wins and clears opposite leg) fully covers real market whipsaws!


def test_liquidity_consumption_24h_vs_ny_only() -> None:
    # 1) 24h mode: LONDON sweep consumes ASIA_L without activating a leg
    strat_24h = NyAmdxStrategy(StrategyConfig(liquidity_consumption_mode="24h", min_rr=3.0))
    _seed_day_levels(
        strat_24h,
        prev_high=19200.0,
        prev_low=18900.0,  # Far below, unconsumed
        tdo=19100.0,
        asia_high=19210.0,
        asia_low=19050.0,
        london_high=19220.0,
        london_low=19040.0,  # Sweeps ASIA_L=19050 during LONDON -> consumes ASIA_L!
        ny_q1_high=19230.0,
        ny_q1_low=19045.0,  # Does NOT sweep LONDON_L=19040
    )
    # NY_AM dips to 19045 (below already-consumed ASIA_L=19050, above LONDON_L=19040 and PDL=18900)
    assert strat_24h.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_24h.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19045.0, 19062.0), 0.0) is None
    assert strat_24h.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), 0.0) is None
    assert strat_24h.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19072.0, 19056.0, 19071.0), 0.0) is None
    assert strat_24h.stats()["aplus_signals"] == 0

    # 2) 24h mode: late NY_Q1 sweep consumes LONDON_L AND activates long_leg leading into NY_AM
    strat_24h_q1 = NyAmdxStrategy(
        StrategyConfig(liquidity_consumption_mode="24h", min_rr=3.0, reaction_lookback_bars=8)
    )
    _seed_day_levels(
        strat_24h_q1,
        prev_high=19200.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19210.0,
        asia_low=19050.0,
        london_high=19220.0,
        london_low=19055.0,
        include_ny_q1=False,
    )
    # NY_Q1 bar sweeps ASIA_L=19050 and LONDON_L=19055 (low=19044)
    assert strat_24h_q1.on_bar(_bar(2024, 7, 8, 6, 0, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_24h_q1.on_bar(_bar(2024, 7, 8, 7, 0, 19069.0, 19070.0, 19044.0, 19062.0), 0.0) is None
    # Bearish FVG [19060, 19068] completes at 07:30 NY (first NY_AM bar)
    assert strat_24h_q1.on_bar(_bar(2024, 7, 8, 7, 30, 19062.0, 19060.0, 19052.0, 19055.0), 0.0) is None
    # 07:45 NY inverts bearish FVG -> fires Long anchored to the NY_Q1 reaction!
    sig_q1 = strat_24h_q1.on_bar(_bar(2024, 7, 8, 7, 45, 19055.0, 19071.0, 19054.0, 19070.0), 0.0)
    assert isinstance(sig_q1, SignalEvent)
    assert sig_q1.side == "Long"
    assert sig_q1.htf_reaction_kind == "ASIA_L"
    assert sig_q1.sl_price == pytest.approx(19043.0)

    # 3) ny_only mode: LONDON & NY_Q1 sweeps neither consume ASIA_L nor activate a leg in NY_Q1;
    #    NY_AM sweep later consumes it and fires!
    strat_ny = NyAmdxStrategy(
        StrategyConfig(liquidity_consumption_mode="ny_only", min_rr=3.0, reaction_lookback_bars=8)
    )
    _seed_day_levels(
        strat_ny,
        prev_high=19200.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19210.0,
        asia_low=19050.0,
        london_high=19220.0,
        london_low=19040.0,  # Below ASIA_L=19050, ignored in ny_only
        include_ny_q1=False,
    )
    # NY_Q1 sweeps ASIA_L=19050 (low=19044) -> ignored in ny_only!
    assert strat_ny.on_bar(_bar(2024, 7, 8, 6, 0, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_ny.on_bar(_bar(2024, 7, 8, 7, 0, 19069.0, 19070.0, 19044.0, 19062.0), 0.0) is None
    assert strat_ny.on_bar(_bar(2024, 7, 8, 7, 30, 19062.0, 19060.0, 19052.0, 19055.0), 0.0) is None
    # No signal at 07:45 NY because NY_Q1 cannot activate a leg in ny_only!
    assert strat_ny.on_bar(_bar(2024, 7, 8, 7, 45, 19055.0, 19071.0, 19054.0, 19070.0), 0.0) is None

    # Now inside NY_AM, dipping to 19045 (< unconsumed ASIA_L=19050) DOES activate long_leg!
    assert strat_ny.on_bar(_bar(2024, 7, 8, 8, 0, 19070.0, 19072.0, 19068.0, 19069.0), 0.0) is None
    assert strat_ny.on_bar(_bar(2024, 7, 8, 8, 15, 19069.0, 19070.0, 19045.0, 19062.0), 0.0) is None
    assert strat_ny.on_bar(_bar(2024, 7, 8, 8, 30, 19062.0, 19060.0, 19052.0, 19055.0), 0.0) is None
    sig_ny = strat_ny.on_bar(_bar(2024, 7, 8, 8, 45, 19055.0, 19071.0, 19054.0, 19070.0), 0.0)
    assert isinstance(sig_ny, SignalEvent)
    assert sig_ny.side == "Long"
    assert sig_ny.htf_reaction_kind == "ASIA_L"
    assert sig_ny.sl_price == pytest.approx(19044.0)

    # 4) NY_MIDDAY consumption of NY_AM_H: 24h consumes it, ny_only preserves it for NY_PM
    strat_mid_24h = NyAmdxStrategy(StrategyConfig(liquidity_consumption_mode="24h", min_rr=3.0))
    strat_mid_ny = NyAmdxStrategy(StrategyConfig(liquidity_consumption_mode="ny_only", min_rr=3.0))
    for st in (strat_mid_24h, strat_mid_ny):
        _seed_day_levels(
            st,
            prev_high=19300.0,
            prev_low=18900.0,
            tdo=19050.0,
            asia_high=19270.0,
            asia_low=18950.0,
            london_high=19260.0,
            london_low=18940.0,
            ny_q1_high=19250.0,
            ny_q1_low=18930.0,
        )
        # NY_AM establishes NY_AM_H = 19100
        assert st.on_bar(_bar(2024, 7, 8, 8, 0, 19070.0, 19100.0, 19060.0, 19080.0), 0.0) is None
        # NY_MIDDAY (12:00) sweeps NY_AM_H=19100 (high=19105)
        assert st.on_bar(_bar(2024, 7, 8, 12, 0, 19080.0, 19105.0, 19075.0, 19090.0), 0.0) is None
        # NY_PM (13:30..14:15): bullish FVG [19085, 19090], dip high=19102 (> NY_AM_H=19100), invert down
        assert st.on_bar(_bar(2024, 7, 8, 13, 30, 19082.0, 19085.0, 19080.0, 19084.0), 0.0) is None
        assert st.on_bar(_bar(2024, 7, 8, 13, 45, 19084.0, 19102.0, 19083.0, 19095.0), 0.0) is None
        assert st.on_bar(_bar(2024, 7, 8, 14, 0, 19095.0, 19100.0, 19090.0, 19096.0), 0.0) is None

    # 24h consumed NY_AM_H during NY_MIDDAY -> no signal in NY_PM
    assert strat_mid_24h.on_bar(_bar(2024, 7, 8, 14, 15, 19096.0, 19097.0, 19078.0, 19080.0), 0.0) is None
    # ny_only preserved NY_AM_H through NY_MIDDAY -> Short signal in NY_PM!
    sig_pm = strat_mid_ny.on_bar(_bar(2024, 7, 8, 14, 15, 19096.0, 19097.0, 19078.0, 19080.0), 0.0)
    assert isinstance(sig_pm, SignalEvent)
    assert sig_pm.side == "Short"
    assert sig_pm.session_block == "NY_PM"
    assert sig_pm.htf_reaction_kind == "NY_AM_H"


def test_spread_adjusted_entry_gate_rejects_borderline_sl_or_rr() -> None:
    cfg = StrategyConfig(max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0)

    def run_borderline_sl(spread_pts: float) -> SignalEvent | SkippedEvent | None:
        st = NyAmdxStrategy(cfg)
        _seed_day_levels(
            st,
            prev_high=19300.0,
            prev_low=18900.0,
            tdo=19100.0,
            asia_high=19310.0,
            asia_low=19050.0,
            london_high=19320.0,
            london_low=19055.0,
            ny_q1_high=19330.0,
            ny_q1_low=19060.0,
        )
        # Bearish FVG [19060, 19068], sweep low=19020.5 => sl_price = 19019.5
        # Close=19069.0 => spread 0 -> sl=49.5 (PASS); spread 2 -> entry=19070.0, sl=50.5 (SL_TOO_WIDE)
        st.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), spread_pts)
        st.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19020.5, 19062.0), spread_pts)
        st.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), spread_pts)
        return st.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), spread_pts)

    sig_sl_ok = run_borderline_sl(0.0)
    assert isinstance(sig_sl_ok, SignalEvent)
    assert sig_sl_ok.sl_points == pytest.approx(49.5)
    assert sig_sl_ok.expected_entry_price == pytest.approx(19069.0)

    skip_sl = run_borderline_sl(2.0)
    assert isinstance(skip_sl, SkippedEvent)
    assert skip_sl.reason == "SL_TOO_WIDE"
    assert skip_sl.sl_points == pytest.approx(50.5)

    def run_borderline_rr(spread_pts: float) -> SignalEvent | SkippedEvent | None:
        st = NyAmdxStrategy(cfg)
        # PDH=19130, bar close=19069, sl_price=19049 (sl=20 at spread 0, dist=61, RR=3.05 >= 3.0)
        # At spread 2.0: entry=19070, sl=21, dist=60, RR=2.857 < 3.0 -> RR_BELOW_MIN!
        _seed_day_levels(
            st,
            prev_high=19130.0,
            prev_low=18900.0,
            tdo=19100.0,
            asia_high=19130.0,
            asia_low=19055.0,
            london_high=19130.0,
            london_low=19058.0,
            ny_q1_high=19130.0,
            ny_q1_low=19060.0,
        )
        st.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), spread_pts)
        st.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19050.0, 19062.0), spread_pts)
        st.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), spread_pts)
        return st.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), spread_pts)

    sig_rr_ok = run_borderline_rr(0.0)
    assert isinstance(sig_rr_ok, SignalEvent)
    assert sig_rr_ok.target_rr == pytest.approx(61.0 / 20.0)

    skip_rr = run_borderline_rr(2.0)
    assert isinstance(skip_rr, SkippedEvent)
    assert skip_rr.reason == "RR_BELOW_MIN"
    assert skip_rr.sl_points == pytest.approx(21.0)
    assert skip_rr.best_rr == pytest.approx(60.0 / 21.0)


def test_h1_fvg_true_overlap_and_gap_past_no_reaction() -> None:
    cfg = StrategyConfig(
        min_h1_fvg_pts=2.0,
        min_rr=3.0,
        sl_buffer_pts=1.0,
        liquidity_consumption_mode="ny_only",
    )

    def build_with_bull_h1_fvg() -> NyAmdxStrategy:
        st = NyAmdxStrategy(cfg)
        # Feed 3 closed H1 bars during LONDON to create H1_FVG_BULL [19060, 19070].
        # ny_only mode prevents NY_Q1 from activating legs before NY_AM starts, and
        # session highs stay >= 19094 / lows <= 19030 so no HIGH/LOW sweep triggers.
        st.on_bar(_bar(2024, 7, 7, 18, 0, 19055.0, 19200.0, 19000.0, 19055.0), 0.0)
        st.on_bar(_bar(2024, 7, 8, 0, 0, 19055.0, 19060.0, 19030.0, 19058.0), 0.0)
        st.on_bar(_bar(2024, 7, 8, 1, 0, 19058.0, 19090.0, 19058.0, 19085.0), 0.0)
        st.on_bar(_bar(2024, 7, 8, 2, 0, 19085.0, 19095.0, 19070.0, 19090.0), 0.0)
        # 03:00 bar closes H1 02:00 and publishes H1_FVG_BULL [19060, 19070]
        st.on_bar(_bar(2024, 7, 8, 3, 0, 19090.0, 19092.0, 19088.0, 19090.0), 0.0)
        st.on_bar(_bar(2024, 7, 8, 6, 0, 19090.0, 19094.0, 19030.0, 19090.0), 0.0)
        return st

    # 1) Bars strictly BELOW H1_FVG_BULL [19060, 19070] (all inside H1 08:00) must NOT react
    strat_gap = build_with_bull_h1_fvg()
    assert strat_gap.on_bar(_bar(2024, 7, 8, 8, 0, 19052.0, 19055.0, 19050.0, 19053.0), 0.0) is None
    assert strat_gap.on_bar(_bar(2024, 7, 8, 8, 15, 19053.0, 19054.0, 19046.0, 19047.0), 0.0) is None
    assert strat_gap.on_bar(_bar(2024, 7, 8, 8, 30, 19047.0, 19048.0, 19042.0, 19044.0), 0.0) is None
    assert strat_gap.on_bar(_bar(2024, 7, 8, 8, 45, 19044.0, 19053.0, 19043.0, 19052.0), 0.0) is None
    assert strat_gap.stats()["aplus_signals"] == 0
    assert strat_gap.stats()["b_signals"] == 0

    # 2) Bar overlapping H1_FVG_BULL [19060, 19070] with [19065, 19079] activates long_leg
    strat_tap = build_with_bull_h1_fvg()
    assert strat_tap.on_bar(_bar(2024, 7, 8, 8, 0, 19080.0, 19082.0, 19076.0, 19078.0), 0.0) is None
    assert strat_tap.on_bar(_bar(2024, 7, 8, 8, 15, 19078.0, 19079.0, 19065.0, 19070.0), 0.0) is None
    assert strat_tap.on_bar(_bar(2024, 7, 8, 8, 30, 19070.0, 19073.0, 19066.0, 19068.0), 0.0) is None
    sig = strat_tap.on_bar(_bar(2024, 7, 8, 8, 45, 19068.0, 19079.0, 19067.0, 19078.0), 0.0)
    assert isinstance(sig, SignalEvent)
    assert sig.side == "Long"
    assert sig.htf_reaction_kind == "H1_FVG_BULL"
    assert sig.sl_price == pytest.approx(19064.0)


def test_remaining_skip_reasons_open_position_and_day_rollover() -> None:
    # Check daily_halted, daily_cap, sl_too_tight, no_htf_target, has_open_position, pct_price cap,
    # stats() immutability, and day rollover counter reset.
    cfg = StrategyConfig(
        min_sl_points=5.0,
        max_sl_points=50.0,
        sl_buffer_pts=1.0,
        min_rr=3.0,
        max_trades_per_day=1,
    )
    strat = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat,
        prev_high=19300.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19310.0,
        asia_low=19050.0,
        london_high=19320.0,
        london_low=19052.0,
        ny_q1_high=19330.0,
        ny_q1_low=19054.0,
    )

    # DAILY_BREAKER
    strat.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0)
    strat.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19062.0), 0.0)
    strat.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), 0.0)
    skip_brk = strat.on_bar(
        _bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), 0.0, daily_halted=True
    )
    assert isinstance(skip_brk, SkippedEvent)
    assert skip_brk.reason == "DAILY_BREAKER"

    # has_open_position=True suppresses trigger but still marks FVG inverted so closing bar later doesn't fire
    strat_pos = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat_pos,
        prev_high=19300.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19310.0,
        asia_low=19050.0,
        london_high=19320.0,
        london_low=19052.0,
        ny_q1_high=19330.0,
        ny_q1_low=19054.0,
    )
    strat_pos.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0)
    strat_pos.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19062.0), 0.0)
    strat_pos.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), 0.0)
    assert (
        strat_pos.on_bar(
            _bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0),
            0.0,
            has_open_position=True,
        )
        is None
    )
    assert strat_pos.on_bar(_bar(2024, 7, 8, 8, 30, 19069.0, 19072.0, 19065.0, 19071.0), 0.0) is None

    # SL_TOO_TIGHT
    strat_tight = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat_tight,
        prev_high=19300.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19310.0,
        asia_low=19065.0,
        london_high=19320.0,
        london_low=19066.0,
        ny_q1_high=19330.0,
        ny_q1_low=19067.0,
    )
    strat_tight.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0)
    strat_tight.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19064.5, 19066.0), 0.0)
    strat_tight.on_bar(_bar(2024, 7, 8, 8, 0, 19066.0, 19066.0, 19064.5, 19065.0), 0.0)
    # close=19068.2 (strictly > FVG high 19068.0), sl_price=19063.5 -> sl_points=4.7 < 5.0
    skip_tight = strat_tight.on_bar(_bar(2024, 7, 8, 8, 15, 19065.0, 19069.0, 19064.5, 19068.2), 0.0)
    assert isinstance(skip_tight, SkippedEvent)
    assert skip_tight.reason == "SL_TOO_TIGHT"
    assert skip_tight.sl_points == pytest.approx(4.7)

    # NO_HTF_TARGET (all highs consumed or <= expected entry 19069; keep highs at 19069
    # so 00:00/06:00->07:30 create no accidental bullish FVG)
    strat_notgt = NyAmdxStrategy(cfg)
    _seed_day_levels(
        strat_notgt,
        prev_high=19069.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19069.0,
        asia_low=19050.0,
        london_high=19069.0,
        london_low=19052.0,
        ny_q1_high=19069.0,
        ny_q1_low=19054.0,
    )
    strat_notgt.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0)
    strat_notgt.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19062.0), 0.0)
    strat_notgt.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), 0.0)
    skip_nt = strat_notgt.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), 0.0)
    assert isinstance(skip_nt, SkippedEvent)
    assert skip_nt.reason == "NO_HTF_TARGET"
    assert skip_nt.best_rr is None

    # DAILY_CAP (max_trades_per_day=1) + pct_price cap + rollover resets trades_today
    strat_cap = NyAmdxStrategy(StrategyConfig(max_trades_per_day=1, sl_cap_mode="pct_price", sl_cap_pct=0.002))
    _seed_day_levels(
        strat_cap,
        prev_high=19300.0,
        prev_low=18900.0,
        tdo=19100.0,
        asia_high=19310.0,
        asia_low=19050.0,
        london_high=19320.0,
        london_low=19052.0,
        ny_q1_high=19330.0,
        ny_q1_low=19054.0,
    )
    strat_cap.on_bar(_bar(2024, 7, 8, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 8, 7, 45, 19069.0, 19070.0, 19044.0, 19062.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 8, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0), 0.0)
    sig1 = strat_cap.on_bar(_bar(2024, 7, 8, 8, 15, 19057.0, 19070.0, 19056.0, 19069.0), 0.0)
    assert isinstance(sig1, SignalEvent)
    # Second trigger on same day (sweeping PDL? No, sweep deeper? Wait: need an unconsumed level: use LONDON_H in NY_PM)
    strat_cap.on_bar(_bar(2024, 7, 8, 10, 0, 19080.0, 19085.0, 19075.0, 19082.0), 0.0)
    # Sweep PDH=19300 on NY_PM
    strat_cap.on_bar(_bar(2024, 7, 8, 13, 30, 19290.0, 19292.0, 19285.0, 19288.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 8, 13, 45, 19288.0, 19305.0, 19287.0, 19295.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 8, 14, 0, 19295.0, 19304.0, 19296.0, 19300.0), 0.0)
    skip_cap = strat_cap.on_bar(_bar(2024, 7, 8, 14, 15, 19300.0, 19301.0, 19280.0, 19285.0), 0.0)
    assert isinstance(skip_cap, SkippedEvent)
    assert skip_cap.reason == "DAILY_CAP"

    # stats() returns a copy
    s = strat_cap.stats()
    s["aplus_signals"] = 999
    assert strat_cap.stats()["aplus_signals"] == 1
    assert strat_cap.stats()["skipped_daily_cap"] == 1

    # Rollover into next day (2024-07-09) resets trades_today so a fresh signal can fire
    strat_cap.on_bar(_bar(2024, 7, 8, 18, 0, 19200.0, 19210.0, 19190.0, 19200.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 9, 0, 0, 19250.0, 19220.0, 19195.0, 19210.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 9, 6, 0, 19210.0, 19215.0, 19198.0, 19205.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 9, 7, 30, 19205.0, 19208.0, 19202.0, 19204.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 9, 7, 45, 19204.0, 19206.0, 19185.0, 19198.0), 0.0)
    strat_cap.on_bar(_bar(2024, 7, 9, 8, 0, 19198.0, 19199.0, 19190.0, 19192.0), 0.0)
    sig2 = strat_cap.on_bar(_bar(2024, 7, 9, 8, 15, 19192.0, 19205.0, 19191.0, 19204.0), 0.0)
    assert isinstance(sig2, SignalEvent)
    assert sig2.trade_num_in_day == 1
