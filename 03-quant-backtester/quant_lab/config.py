"""Canonical strategy, transaction-cost, and prop-firm configuration dataclasses."""

from dataclasses import dataclass
from typing import Literal

from quant_lab.engine.local_sessions import LocalSymbol
from quant_lab.engine.macro_calendar import MacroBlackoutMode


@dataclass(frozen=True)
class StrategyConfig:
    timeframe_minutes: int = 15
    max_sl_points: float = 50.0
    min_sl_points: float = 5.0
    sl_buffer_pts: float = 1.0
    sl_cap_mode: Literal["fixed_pts", "pct_price", "pct_price_capped", "atr_h1", "atr_d1"] = (
        "fixed_pts"
    )
    sl_cap_pct: float = 0.002
    sl_cap_atr_mult: float = 1.5
    sl_cap_d1_atr_mult: float = 0.20
    scale_mode: Literal["fixed_pts", "daily_atr", "pct_price"] = "fixed_pts"
    sl_buffer_atr_mult: float = 0.005
    min_sl_atr_mult: float = 0.025
    min_h1_fvg_atr_mult: float = 0.010
    min_ltf_fvg_atr_mult: float = 0.005
    sl_buffer_pct: float = 0.0001
    min_sl_pct: float = 0.0004
    min_h1_fvg_pct: float = 0.00015
    min_ltf_fvg_pct: float = 0.000075
    htf_close_timing: Literal["next_bucket", "bar_close"] = "next_bucket"
    early_close_eod: bool = True
    min_rr: float = 3.0
    max_tp_rr: float = 0.0
    base_risk_pct: float = 0.5
    b_setup_risk_mult: float = 0.5
    max_trades_per_day: int = 2
    reaction_lookback_bars: int = 8
    manipulation_fvg_lookback_bars: int = 12
    min_h1_fvg_pts: float = 2.0
    min_ltf_fvg_pts: float = 1.0
    h1_fvg_max_age: int = 72
    h1_swing_max_age: int = 120
    h4_swing_max_age: int = 60
    fractal_k: int = 1
    fvg_mitigation_mode: Literal["close_through", "ce_50"] = "close_through"
    liquidity_consumption_mode: Literal["24h", "ny_only"] = "24h"
    trade_ny_am: bool = True
    trade_ny_pm: bool = True
    trade_b_setups: bool = True
    daily_loss_breaker_pct: float = 3.0
    management_mode: Literal["set_and_forget", "be_1r", "be_1_5r", "partial_2r_be"] = (
        "set_and_forget"
    )
    ny_am_entry_start_min: int = 450
    ny_pm_entry_end_min: int = 930
    macro_blackout_mode: Literal["none", "window_flat", "session_block", "full_day"] = "none"
    reaction_source_mode: Literal[
        "all", "no_swings", "sessions_h1fvg", "sessions_only", "core_qt"
    ] = "all"


@dataclass(frozen=True)
class CostConfig:
    spread_ny_am: float = 1.5
    spread_ny_open: float = 2.5
    spread_ny_pm: float = 1.2
    commission_rt_pts: float = 0.5
    slippage_per_side_pts: float = 0.5
    stress_multiplier: float = 1.0
    spread_london: float | None = None
    swap_bps_per_night: float = 0.0


def cost_config_for_symbol(
    symbol: Literal[
        "NAS100",
        "SP500",
        "USDJPY",
        "EURUSD",
        "GBPUSD",
        "STOXX50",
        "FTSE100",
        "NK225",
    ],
    *,
    stress_multiplier: float = 1.0,
) -> CostConfig:
    """Return canonical transaction-cost presets for supported equity index and FX CFDs."""
    if symbol == "NAS100":
        return CostConfig(
            spread_ny_am=1.5,
            spread_ny_open=2.5,
            spread_ny_pm=1.2,
            commission_rt_pts=0.5,
            slippage_per_side_pts=0.5,
            stress_multiplier=stress_multiplier,
            spread_london=1.5,
        )
    if symbol == "SP500":
        return CostConfig(
            spread_ny_am=0.5,
            spread_ny_open=0.8,
            spread_ny_pm=0.4,
            commission_rt_pts=0.15,
            slippage_per_side_pts=0.15,
            stress_multiplier=stress_multiplier,
            spread_london=0.5,
        )
    if symbol == "EURUSD":
        return CostConfig(
            spread_ny_am=0.00002,
            spread_ny_open=0.00003,
            spread_ny_pm=0.00002,
            commission_rt_pts=0.00007,
            slippage_per_side_pts=0.00003,
            stress_multiplier=stress_multiplier,
            spread_london=0.00002,
            swap_bps_per_night=0.8,
        )
    if symbol == "GBPUSD":
        return CostConfig(
            spread_ny_am=0.00004,
            spread_ny_open=0.00005,
            spread_ny_pm=0.00004,
            commission_rt_pts=0.00007,
            slippage_per_side_pts=0.00004,
            stress_multiplier=stress_multiplier,
            spread_london=0.00004,
            swap_bps_per_night=0.8,
        )
    if symbol == "USDJPY":
        return CostConfig(
            spread_ny_am=0.003,
            spread_ny_open=0.004,
            spread_ny_pm=0.003,
            commission_rt_pts=0.007,
            slippage_per_side_pts=0.004,
            stress_multiplier=stress_multiplier,
            spread_london=0.003,
            swap_bps_per_night=0.8,
        )
    if symbol == "STOXX50":
        return CostConfig(
            spread_ny_am=1.6,
            spread_ny_open=2.0,
            spread_ny_pm=1.6,
            commission_rt_pts=0.3,
            slippage_per_side_pts=0.5,
            stress_multiplier=stress_multiplier,
            spread_london=1.6,
            swap_bps_per_night=0.0,
        )
    if symbol == "FTSE100":
        return CostConfig(
            spread_ny_am=1.5,
            spread_ny_open=2.0,
            spread_ny_pm=1.5,
            commission_rt_pts=0.4,
            slippage_per_side_pts=0.5,
            stress_multiplier=stress_multiplier,
            spread_london=1.5,
            swap_bps_per_night=0.0,
        )
    if symbol == "NK225":
        return CostConfig(
            spread_ny_am=8.0,
            spread_ny_open=12.0,
            spread_ny_pm=8.0,
            commission_rt_pts=2.0,
            slippage_per_side_pts=3.0,
            stress_multiplier=stress_multiplier,
            spread_london=8.0,
            swap_bps_per_night=0.0,
        )
    raise ValueError(f"Unsupported symbol: {symbol!r}")


@dataclass(frozen=True)
class QtQ1xConfig:
    """Configuration for the QT-Q1X opening-range breakout sleeve."""

    box_bars: int = 2
    min_box_atr: float = 0.06
    max_box_atr: float = 0.35
    tdo_filter: str = "none"
    sl_anchor: str = "box_opposite"
    sl_buffer_atr: float = 0.005
    min_sl_atr: float = 0.03
    max_sl_atr: float = 0.30
    exit_mode: str = "rr_2_0"
    management_mode: str = "set_and_forget"
    base_risk_pct: float = 0.25
    max_trades_per_day: int = 1
    entry_end_min_ny: int = 720
    eod_flat_min_ny: int = 945
    early_close_eod: bool = True
    macro_blackout_mode: Literal["none", "window_flat", "session_block", "full_day"] = (
        "window_flat"
    )
    target_rr_override: float | None = None


@dataclass(frozen=True)
class QtTdoMrConfig:
    """Configuration for the QT-TDO-MR mean-reversion reclaim sleeve."""

    reclaim_window: int = 1
    tdo_filter: str = "none"
    target_mode: str = "rr_1_5"
    session_scope: str = "ny_only"
    sl_buffer_atr: float = 0.005
    min_sl_atr: float = 0.03
    max_sl_atr: float = 0.22
    min_rr: float = 1.5
    max_tp_rr: float = 2.5
    management_mode: str = "set_and_forget"
    base_risk_pct: float = 0.25
    max_trades_per_day: int = 2
    eod_flat_min_ny: int = 945
    early_close_eod: bool = True
    macro_blackout_mode: Literal["none", "window_flat", "session_block", "full_day"] = (
        "window_flat"
    )


@dataclass(frozen=True)
class QtFxSwingConfig:
    """Configuration for the multi-day QT-FX-Swing breakout/trend sleeve."""

    lookback_days: int = 5
    open_filter: Literal["none", "with_two", "with_tdo"] = "none"
    sl_atr_mult: float = 0.75
    exit_mode: Literal["trail_2d_hl", "trail_3d_hl", "trail_atr_1_5", "rr_3_0"] = "trail_2d_hl"
    trail_buf_atr: float = 0.05
    trail_atr_mult: float = 1.5
    max_chase_atr: float = 0.50
    target_rr_override: float | None = None
    entry_session_filter: Literal["london_ny", "all_24h"] = "london_ny"
    weekend_flat: bool = False
    base_risk_pct: float = 0.25
    max_trades_per_day: int = 1
    macro_blackout_mode: MacroBlackoutMode = "none"
    min_completed_day_bars: int = 4


@dataclass(frozen=True)
class NonUsCashOpenConfig:
    """Configuration for the Non-US Cash Open v4 sleeve (STOXX50, FTSE100, NK225)."""

    symbol: LocalSymbol
    box_bars: int = 2
    min_box_atr: float = 0.06
    max_box_atr: float = 0.35
    sl_anchor: Literal["box_opposite", "box_mid"] = "box_opposite"
    filter_mode: Literal["none", "with_ldo", "with_prev_close"] = "none"
    exit_mode: Literal["rr_2_0", "rr_3_0", "time_eod"] = "rr_2_0"
    sl_buffer_atr: float = 0.005
    min_sl_atr: float = 0.03
    max_sl_atr: float = 0.30
    base_risk_pct: float = 0.25
    max_trades_per_day: int = 1
    min_completed_day_bars: int = 4


@dataclass(frozen=True)
class PortfolioConfig:
    """Configuration for the multi-sleeve, multi-symbol QT-Dual v2 portfolio."""

    starting_balance: float = 100_000.0
    per_leg_risk_pct: float = 0.25
    max_open_risk_pct: float = 1.0
    portfolio_daily_breaker_pct: float = 2.0
    tie_break_order: tuple[str, ...] = (
        "QT_Q1X:NAS100",
        "QT_Q1X:SP500",
        "QT_TDO_MR:NAS100",
        "QT_TDO_MR:SP500",
    )
    leg_risk_pct_map: dict[str, float] | None = None
    book_on_exit_day: bool = False


@dataclass(frozen=True)
class PropConfig:
    starting_balance: float = 100_000.0
    daily_dd_pct: float = 4.0
    static_max_dd_pct: float = 8.0
    p1_target_pct: float = 8.0
    p2_target_pct: float = 5.0
    funded_trailing_dd_pct: float = 6.0
    funded_horizon_days: int = 126
    n_simulations: int = 10_000
    seed: int = 42
