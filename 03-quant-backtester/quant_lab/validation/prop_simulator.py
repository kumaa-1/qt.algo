"""Vectorized 10,000-run prop-firm Monte Carlo challenge and funded simulator."""

from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Literal

import numpy as np
import pandas as pd

from quant_lab.config import PropConfig
from quant_lab.engine.sessions import qt_day_date_str, qt_day_id_from_ts_ms
from quant_lab.strategies.base import TradeRecord


def check_daily_dd_breach(
    sod_balance: float,
    sod_equity: float,
    equity: float,
    mae_usd: float,
    starting_balance: float,
    daily_dd_pct: float,
) -> bool:
    """Check FTMO-strict intraday daily loss breach relative to max(SOD balance, SOD equity)."""
    sod_ref = max(float(sod_balance), float(sod_equity))
    daily_floor = sod_ref - (float(daily_dd_pct) / 100.0) * float(starting_balance)
    trough = float(equity) - max(0.0, float(mae_usd))
    return trough <= daily_floor or float(equity) <= daily_floor


def update_eod_trailing_floor(
    hwm: float,
    eod_equity: float,
    starting_balance: float,
    funded_trailing_dd_pct: float,
) -> tuple[float, float]:
    """Update EOD high-water mark and trailing DD floor, locking at starting_balance."""
    new_hwm = max(float(hwm), float(eod_equity))
    trailing_dd_usd = (float(funded_trailing_dd_pct) / 100.0) * float(starting_balance)
    trailing_floor = min(float(starting_balance), new_hwm - trailing_dd_usd)
    return new_hwm, trailing_floor


@dataclass(frozen=True)
class PropSimSummary:
    """Aggregated Monte Carlo prop-firm challenge and funded survival statistics."""

    risk_pct: float
    p1_pass_rate: float
    p2_pass_rate: float
    combined_pass_rate: float
    blowup_rate: float
    pass_rate_60d: float
    median_days_to_pass: float
    funded_trailing_blowup_rate: float
    funded_median_return_pct: float
    passes_g4: bool


def prop_config_preset(
    preset: Literal["ftmo_strict", "ftmo_swing", "fundednext_2step"],
    *,
    n_simulations: int = 10_000,
    seed: int = 42,
) -> PropConfig:
    """Return canonical prop-firm challenge/funded rule configurations."""
    if preset == "ftmo_strict":
        return PropConfig(
            daily_dd_pct=4.0,
            static_max_dd_pct=8.0,
            p1_target_pct=8.0,
            p2_target_pct=5.0,
            funded_trailing_dd_pct=6.0,
            n_simulations=n_simulations,
            seed=seed,
        )
    if preset == "ftmo_swing":
        return PropConfig(
            daily_dd_pct=5.0,
            static_max_dd_pct=10.0,
            p1_target_pct=10.0,
            p2_target_pct=5.0,
            funded_trailing_dd_pct=6.0,
            n_simulations=n_simulations,
            seed=seed,
        )
    if preset == "fundednext_2step":
        return PropConfig(
            daily_dd_pct=5.0,
            static_max_dd_pct=10.0,
            p1_target_pct=8.0,
            p2_target_pct=5.0,
            funded_trailing_dd_pct=6.0,
            n_simulations=n_simulations,
            seed=seed,
        )
    raise ValueError(
        f"Unsupported prop preset {preset!r}; expected one of "
        "('ftmo_strict', 'ftmo_swing', 'fundednext_2step')"
    )


@dataclass(frozen=True)
class _DayPool:
    day_pnl_r: np.ndarray
    day_mae_r: np.ndarray
    day_active: np.ndarray
    day_cluster_size: np.ndarray | None = None
    day_leg_weights: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.day_cluster_size is None:
            object.__setattr__(
                self, "day_cluster_size", self.day_active.astype(np.int32)
            )

    @property
    def n_days(self) -> int:
        return int(self.day_pnl_r.shape[0])

    @property
    def max_trades_per_day(self) -> int:
        return int(self.day_pnl_r.shape[1])


def compute_inactivity_stats(
    trades: list[TradeRecord],
    *,
    horizon_days: int = 126,
    max_idle_business_days: int = 21,
    n_simulations: int = 10_000,
    seed: int = 42,
) -> dict[str, float | int]:
    """Measure empirical calendar gaps between trades and MC 30-day inactivity breach odds."""
    if not trades:
        return {
            "max_gap_cal_days": 0,
            "gaps_ge_30d": 0,
            "gaps_ge_45d": 0,
            "active_day_rate": 0.0,
            "p_inactivity_breach": 1.0,
        }
    active_ids = sorted({int(t.qt_day_id) for t in trades})
    gaps = [active_ids[i] - active_ids[i - 1] for i in range(1, len(active_ids))]
    max_gap = max(gaps) if gaps else 0
    gaps_ge_30 = sum(1 for g in gaps if g >= 30)
    gaps_ge_45 = sum(1 for g in gaps if g >= 45)

    start_str = qt_day_date_str(active_ids[0])
    end_str = qt_day_date_str(active_ids[-1])
    weekday_dates = set(pd.bdate_range(start_str, end_str).strftime("%Y-%m-%d").tolist())
    weekday_dates.update(qt_day_date_str(d) for d in active_ids)
    total_days = max(len(active_ids), len(weekday_dates))
    p_active = len(active_ids) / float(total_days)

    rng = np.random.default_rng(seed)
    draws = rng.random((n_simulations, horizon_days)) < p_active
    breaches = 0
    for row in draws:
        streak = 0
        hit = False
        for traded in row:
            if traded:
                streak = 0
            else:
                streak += 1
                if streak >= max_idle_business_days:
                    hit = True
                    break
        if hit:
            breaches += 1
    return {
        "max_gap_cal_days": int(max_gap),
        "gaps_ge_30d": int(gaps_ge_30),
        "gaps_ge_45d": int(gaps_ge_45),
        "active_day_rate": round(float(p_active), 4),
        "p_inactivity_breach": round(float(breaches / n_simulations), 4),
    }


def _trade_pnl_mae_and_weight(
    trade: TradeRecord,
    *,
    all_mae_zero: bool,
    conservative_missing_mae: bool,
    starting_balance: float,
    use_trade_risk_usd: bool,
) -> tuple[float, float, float]:
    if use_trade_risk_usd:
        mult = (float(trade.risk_usd) / float(starting_balance)) * 100.0
    else:
        mult = 0.5 if trade.grade == "B" else 1.0
    pnl_r = float(trade.realized_r) * mult
    if float(trade.mae_pts) > 0.0 and trade.sl_points > 0.0:
        mae_r = (float(trade.mae_pts) / float(trade.sl_points)) * mult
    elif conservative_missing_mae and all_mae_zero:
        # External trade feeds (e.g. StrategyTune get_session_trades) omit intrabar MAE;
        # apply a conservative MAE floor so daily DD breaches are never masked.
        if trade.exit_reason == "SL" or trade.realized_r < 0.0:
            mae_r = max(1.0, abs(float(trade.realized_r))) * mult
        else:
            mae_r = 0.5 * mult
    else:
        mae_r = 0.0
    return pnl_r, mae_r, mult


def _build_day_pool(
    trades: list[TradeRecord],
    *,
    conservative_missing_mae: bool = True,
    aggregate_overlapping_mae: bool = False,
    starting_balance: float = 100_000.0,
    use_trade_risk_usd: bool = False,
    span_multiday_overlaps: bool = False,
) -> _DayPool:
    """Group ordered intra-day/multi-day trade sequences and pad flat NY weekdays.

    Notes
    -----
    - When ``use_trade_risk_usd=True``, each trade's normalized weight is derived
      from ``(trade.risk_usd / starting_balance) * 100.0`` so downstream
      ``risk_pcts`` values act as dimensionless multipliers on ``trade.risk_usd``
      rather than a uniform percentage of ``starting_balance``.
    - When ``span_multiday_overlaps=True``, ``_build_day_pool`` always aggregates
      closing-day overlap clusters across weekday holding spans (superseding
      ``aggregate_overlapping_mae``, which is ignored in that mode) while booking
      realized PnL and cost jitter strictly on ``exit_qt_day_id``.
    """
    if use_trade_risk_usd and starting_balance <= 0.0:
        raise ValueError(f"starting_balance must be > 0, got {starting_balance}")

    if not trades:
        return _DayPool(
            day_pnl_r=np.zeros((0, 0), dtype=np.float64),
            day_mae_r=np.zeros((0, 0), dtype=np.float64),
            day_active=np.zeros((0, 0), dtype=bool),
            day_cluster_size=np.zeros((0, 0), dtype=np.int32),
            day_leg_weights=None,
        )

    all_mae_zero = all(float(t.mae_pts) <= 0.0 for t in trades)

    if span_multiday_overlaps:
        # Entry tuple: (idx, trade, entry_day, exit_day, days_held, pnl_r, mae_r, weight)
        closing_by_day: dict[int, list[tuple[int, TradeRecord, int, int, int, float, float, float]]] = defaultdict(list)
        active_by_day: dict[int, list[tuple[int, TradeRecord, int, int, int, float, float, float]]] = defaultdict(list)

        for idx, trade in enumerate(trades):
            entry_day = int(trade.qt_day_id)
            exit_day = max(entry_day, qt_day_id_from_ts_ms(trade.exit_ts_ms))
            # Exclude market-closed Saturday/Sunday QT days while always keeping entry/exit days.
            spanned_days = [
                d
                for d in range(entry_day, exit_day + 1)
                if (d + 3) % 7 < 5 or d == entry_day or d == exit_day
            ]
            days_held = max(1, len(spanned_days))
            pnl_r, mae_r, weight = _trade_pnl_mae_and_weight(
                trade,
                all_mae_zero=all_mae_zero,
                conservative_missing_mae=conservative_missing_mae,
                starting_balance=starting_balance,
                use_trade_risk_usd=use_trade_risk_usd,
            )
            rec = (idx, trade, entry_day, exit_day, days_held, pnl_r, mae_r, weight)
            closing_by_day[exit_day].append(rec)
            for d in spanned_days:
                active_by_day[d].append(rec)

        active_day_ids = sorted(active_by_day.keys())
        active_day_dates = {qt_day_date_str(day_id) for day_id in active_day_ids}
        start_str = qt_day_date_str(active_day_ids[0])
        end_str = qt_day_date_str(active_day_ids[-1])
        weekday_dates = set(pd.bdate_range(start_str, end_str).strftime("%Y-%m-%d").tolist())
        weekday_dates.update(active_day_dates)
        total_days = max(len(active_day_ids), len(weekday_dates))

        day_slots_w: list[list[tuple[float, float, int, list[float]]]] = []
        for day_id in active_day_ids:
            closing_recs = closing_by_day.get(day_id)
            if not closing_recs:
                # Intermediate holding day: concurrent floating MAE only, zero PnL & zero jitter.
                holding_mae = sum(rec[6] / float(rec[4]) for rec in active_by_day[day_id])
                day_slots_w.append([(0.0, holding_mae, 0, [])])
                continue

            ordered_recs = sorted(
                closing_recs,
                key=lambda r: (r[1].entry_ts_ms, r[1].exit_ts_ms, r[1].trade_id),
            )
            day_active_recs = active_by_day[day_id]
            clusters: list[tuple[int, int, float, float, int, set[int], list[float]]] = []
            cur_start = 0
            cur_end = 0
            cur_pnl = 0.0
            cur_mae = 0.0
            cur_count = 0
            cur_idxs: set[int] = set()
            cur_weights: list[float] = []

            for rec in ordered_recs:
                r_idx, r_trade, _, _, _, r_pnl, r_mae, r_weight = rec
                if not cur_idxs:
                    cur_start = r_trade.entry_ts_ms
                    cur_end = r_trade.exit_ts_ms
                    cur_pnl = r_pnl
                    cur_mae = r_mae
                    cur_count = 1
                    cur_idxs = {r_idx}
                    cur_weights = [r_weight]
                elif r_trade.entry_ts_ms < cur_end:
                    cur_end = max(cur_end, r_trade.exit_ts_ms)
                    cur_pnl += r_pnl
                    cur_mae += r_mae
                    cur_count += 1
                    cur_idxs.add(r_idx)
                    cur_weights.append(r_weight)
                else:
                    clusters.append(
                        (cur_start, cur_end, cur_pnl, cur_mae, cur_count, cur_idxs, cur_weights)
                    )
                    cur_start = r_trade.entry_ts_ms
                    cur_end = r_trade.exit_ts_ms
                    cur_pnl = r_pnl
                    cur_mae = r_mae
                    cur_count = 1
                    cur_idxs = {r_idx}
                    cur_weights = [r_weight]
            if cur_idxs:
                clusters.append(
                    (cur_start, cur_end, cur_pnl, cur_mae, cur_count, cur_idxs, cur_weights)
                )

            slots_w: list[tuple[float, float, int, list[float]]] = []
            for c_start, c_end, c_pnl, c_mae, c_count, c_idxs, c_weights in clusters:
                overlap_mae = sum(
                    o_rec[6] / float(o_rec[4])
                    for o_rec in day_active_recs
                    if o_rec[0] not in c_idxs
                    and o_rec[1].entry_ts_ms < c_end
                    and o_rec[1].exit_ts_ms > c_start
                )
                slots_w.append((c_pnl, c_mae + overlap_mae, c_count, c_weights))
            day_slots_w.append(slots_w)

        max_slots = max(len(slots) for slots in day_slots_w)
        day_pnl_r = np.zeros((total_days, max_slots), dtype=np.float64)
        day_mae_r = np.zeros((total_days, max_slots), dtype=np.float64)
        day_active = np.zeros((total_days, max_slots), dtype=bool)
        day_cluster_size = np.zeros((total_days, max_slots), dtype=np.int32)
        day_leg_weights: np.ndarray | None = None
        if use_trade_risk_usd:
            max_k = max(
                (len(w) for slots in day_slots_w for _, _, _, w in slots),
                default=0,
            )
            day_leg_weights = np.zeros((total_days, max_slots, max_k), dtype=np.float64)

        for row_idx, slots_w in enumerate(day_slots_w):
            for slot_idx, (pnl_r, mae_r, cluster_size, weights) in enumerate(slots_w):
                day_pnl_r[row_idx, slot_idx] = pnl_r
                day_mae_r[row_idx, slot_idx] = mae_r
                day_active[row_idx, slot_idx] = True
                day_cluster_size[row_idx, slot_idx] = cluster_size
                if day_leg_weights is not None and weights:
                    day_leg_weights[row_idx, slot_idx, : len(weights)] = weights

        return _DayPool(
            day_pnl_r=day_pnl_r,
            day_mae_r=day_mae_r,
            day_active=day_active,
            day_cluster_size=day_cluster_size,
            day_leg_weights=day_leg_weights,
        )

    by_day: dict[int, list[TradeRecord]] = defaultdict(list)
    for trade in trades:
        by_day[int(trade.qt_day_id)].append(trade)

    active_day_ids = sorted(by_day.keys())
    active_day_dates = {qt_day_date_str(day_id) for day_id in active_day_ids}
    start_str = qt_day_date_str(active_day_ids[0])
    end_str = qt_day_date_str(active_day_ids[-1])
    weekday_dates = set(pd.bdate_range(start_str, end_str).strftime("%Y-%m-%d").tolist())
    weekday_dates.update(active_day_dates)

    total_days = max(len(active_day_ids), len(weekday_dates))

    day_slots: list[list[tuple[float, float, int, list[float]]]] = []
    for day_id in active_day_ids:
        ordered = sorted(
            by_day[day_id],
            key=lambda t: (t.entry_ts_ms, t.exit_ts_ms, t.trade_id),
        )
        if not aggregate_overlapping_mae:
            slots = []
            for trade in ordered:
                pnl_r, mae_r, weight = _trade_pnl_mae_and_weight(
                    trade,
                    all_mae_zero=all_mae_zero,
                    conservative_missing_mae=conservative_missing_mae,
                    starting_balance=starting_balance,
                    use_trade_risk_usd=use_trade_risk_usd,
                )
                slots.append((pnl_r, mae_r, 1, [weight]))
        else:
            slots = []
            has_cluster = False
            cur_end = 0
            cur_pnl_r = 0.0
            cur_mae_r = 0.0
            cur_count = 0
            cur_weights = []
            for trade in ordered:
                pnl_r, mae_r, weight = _trade_pnl_mae_and_weight(
                    trade,
                    all_mae_zero=all_mae_zero,
                    conservative_missing_mae=conservative_missing_mae,
                    starting_balance=starting_balance,
                    use_trade_risk_usd=use_trade_risk_usd,
                )
                if not has_cluster:
                    has_cluster = True
                    cur_end = trade.exit_ts_ms
                    cur_pnl_r = pnl_r
                    cur_mae_r = mae_r
                    cur_count = 1
                    cur_weights = [weight]
                elif trade.entry_ts_ms < cur_end:
                    # Strict '<': simultaneous open interval merges; touching endpoints stay sequential.
                    cur_end = max(cur_end, trade.exit_ts_ms)
                    cur_pnl_r += pnl_r
                    cur_mae_r += mae_r
                    cur_count += 1
                    cur_weights.append(weight)
                else:
                    slots.append((cur_pnl_r, cur_mae_r, cur_count, cur_weights))
                    cur_end = trade.exit_ts_ms
                    cur_pnl_r = pnl_r
                    cur_mae_r = mae_r
                    cur_count = 1
                    cur_weights = [weight]
            if has_cluster:
                slots.append((cur_pnl_r, cur_mae_r, cur_count, cur_weights))
        day_slots.append(slots)

    max_slots = max(len(slots) for slots in day_slots)
    day_pnl_r = np.zeros((total_days, max_slots), dtype=np.float64)
    day_mae_r = np.zeros((total_days, max_slots), dtype=np.float64)
    day_active = np.zeros((total_days, max_slots), dtype=bool)
    day_cluster_size = np.zeros((total_days, max_slots), dtype=np.int32)
    day_leg_weights = None
    if use_trade_risk_usd:
        max_k = max(
            (len(w) for slots in day_slots for _, _, _, w in slots),
            default=0,
        )
        day_leg_weights = np.zeros((total_days, max_slots, max_k), dtype=np.float64)

    for row_idx, slots in enumerate(day_slots):
        for slot_idx, (pnl_r, mae_r, cluster_size, weights) in enumerate(slots):
            day_pnl_r[row_idx, slot_idx] = pnl_r
            day_mae_r[row_idx, slot_idx] = mae_r
            day_active[row_idx, slot_idx] = True
            day_cluster_size[row_idx, slot_idx] = cluster_size
            if day_leg_weights is not None and weights:
                day_leg_weights[row_idx, slot_idx, : len(weights)] = weights

    return _DayPool(
        day_pnl_r=day_pnl_r,
        day_mae_r=day_mae_r,
        day_active=day_active,
        day_cluster_size=day_cluster_size,
        day_leg_weights=day_leg_weights,
    )


def _sample_cluster_jitter(
    rng: np.random.Generator,
    cluster_sizes: np.ndarray,
    cost_jitter_r: float,
    *,
    leg_weights: np.ndarray | None = None,
    fat_tail_df: float | None = None,
) -> np.ndarray:
    """Sample independent uniform (or unit-variance Student-t) cost jitters summed over slots."""
    if cost_jitter_r <= 0.0 or cluster_sizes.size == 0:
        return np.zeros(cluster_sizes.size, dtype=np.float64)

    def _draw(size: int | tuple[int, ...]) -> np.ndarray:
        if fat_tail_df is None:
            return rng.uniform(-cost_jitter_r, cost_jitter_r, size=size)
        scale = math.sqrt((fat_tail_df - 2.0) / fat_tail_df) * cost_jitter_r
        return rng.standard_t(df=fat_tail_df, size=size) * scale

    if leg_weights is not None:
        max_k = int(leg_weights.shape[1]) if leg_weights.ndim == 2 else 0
        if max_k <= 0:
            return np.zeros(cluster_sizes.size, dtype=np.float64)
        draws = _draw((cluster_sizes.size, max_k))
        return (draws * leg_weights).sum(axis=1)
    max_k = int(cluster_sizes.max())
    if max_k <= 0:
        return np.zeros(cluster_sizes.size, dtype=np.float64)
    if max_k <= 1:
        draws = _draw(cluster_sizes.size)
        return np.where(cluster_sizes > 0, draws, 0.0)
    draws = _draw((cluster_sizes.size, max_k))
    cols = np.arange(max_k, dtype=np.int32)[None, :]
    mask = cols < cluster_sizes[:, None]
    return np.where(mask, draws, 0.0).sum(axis=1)


class PropSimulator:
    """Block-day bootstrap Monte Carlo simulator for FundedNext/FTMO prop rules."""

    def __init__(self, cfg: PropConfig) -> None:
        if cfg.starting_balance <= 0.0:
            raise ValueError(f"starting_balance must be > 0, got {cfg.starting_balance}")
        if cfg.n_simulations < 1:
            raise ValueError(f"n_simulations must be >= 1, got {cfg.n_simulations}")
        if cfg.daily_dd_pct <= 0.0:
            raise ValueError(f"daily_dd_pct must be > 0, got {cfg.daily_dd_pct}")
        if cfg.static_max_dd_pct <= 0.0:
            raise ValueError(f"static_max_dd_pct must be > 0, got {cfg.static_max_dd_pct}")
        if cfg.funded_trailing_dd_pct <= 0.0:
            raise ValueError(
                f"funded_trailing_dd_pct must be > 0, got {cfg.funded_trailing_dd_pct}"
            )
        if cfg.funded_horizon_days < 1:
            raise ValueError(
                f"funded_horizon_days must be >= 1, got {cfg.funded_horizon_days}"
            )
        self.cfg = cfg

    def _simulate_challenge(
        self,
        pool: _DayPool,
        risk_pct: float,
        cost_jitter_r: float,
        max_challenge_days: int,
        rng: np.random.Generator,
        *,
        block_length: float = 1.0,
        fat_tail_df: float | None = None,
    ) -> tuple[float, float, float, float, float, float]:
        cfg = self.cfg
        n_sim = cfg.n_simulations
        start_bal = float(cfg.starting_balance)
        one_r_usd = start_bal * (risk_pct / 100.0)
        daily_dd_usd = start_bal * (cfg.daily_dd_pct / 100.0)
        static_floor = start_bal * (1.0 - cfg.static_max_dd_pct / 100.0)
        p1_target = start_bal * (1.0 + cfg.p1_target_pct / 100.0)
        p2_target = start_bal * (1.0 + cfg.p2_target_pct / 100.0)

        # phase: 1=P1, 2=P2, 3=PASSED, -1=BLOWN
        phase = np.ones(n_sim, dtype=np.int8)
        p1_passed = np.zeros(n_sim, dtype=bool)
        balance = np.full(n_sim, start_bal, dtype=np.float64)
        equity = np.full(n_sim, start_bal, dtype=np.float64)
        days_to_pass = np.zeros(n_sim, dtype=np.int32)
        use_block = block_length > 1.0
        p_jump = (1.0 / block_length) if use_block else 1.0
        prev_day_idx = np.full(n_sim, -1, dtype=np.int64) if use_block else None

        day_pnl_r = pool.day_pnl_r
        day_mae_r = pool.day_mae_r
        day_active = pool.day_active
        day_cluster_size = (
            pool.day_cluster_size
            if pool.day_cluster_size is not None
            else day_active.astype(np.int32)
        )
        day_leg_weights = pool.day_leg_weights
        n_days = pool.n_days
        max_trades = pool.max_trades_per_day

        for day_idx in range(1, max_challenge_days + 1):
            active = np.flatnonzero((phase == 1) | (phase == 2))
            if active.size == 0:
                break

            if not use_block or prev_day_idx is None:
                sampled_days = rng.integers(0, n_days, size=active.size)
            elif day_idx == 1:
                sampled_days = rng.integers(0, n_days, size=active.size)
                prev_day_idx[active] = sampled_days
            else:
                prev_a = prev_day_idx[active]
                jump = (prev_a < 0) | (rng.random(active.size) < p_jump)
                sampled_days = np.where(
                    jump,
                    rng.integers(0, n_days, size=active.size),
                    (prev_a + 1) % n_days,
                )
                prev_day_idx[active] = sampled_days
            bal_a = balance[active]
            eq_a = equity[active]
            ph_a = phase[active]
            daily_floor = np.maximum(bal_a, eq_a) - daily_dd_usd

            alive = np.ones(active.size, dtype=bool)
            transitioned = np.zeros(active.size, dtype=bool)

            for slot in range(max_trades):
                sub = np.flatnonzero(alive & (~transitioned) & day_active[sampled_days, slot])
                if sub.size == 0:
                    continue

                s_days = sampled_days[sub]
                pnl_r = day_pnl_r[s_days, slot]
                mae_r = day_mae_r[s_days, slot]
                if cost_jitter_r > 0.0:
                    leg_w_sub = (
                        day_leg_weights[s_days, slot, :]
                        if day_leg_weights is not None
                        else None
                    )
                    pnl_r = pnl_r + _sample_cluster_jitter(
                        rng,
                        day_cluster_size[s_days, slot],
                        cost_jitter_r,
                        leg_weights=leg_w_sub,
                        fat_tail_df=fat_tail_df,
                    )

                eq_s = eq_a[sub]
                df_s = daily_floor[sub]
                trough = eq_s - mae_r * one_r_usd
                bust_pre = (trough <= df_s) | (trough <= static_floor)
                eq_after = eq_s + pnl_r * one_r_usd
                bust_post = (eq_after <= df_s) | (eq_after <= static_floor)
                bust = bust_pre | bust_post

                eq_recorded = np.where(bust_pre, trough, eq_after)
                eq_a[sub] = eq_recorded
                alive[sub] = ~bust

                surv = ~bust
                if not np.any(surv):
                    continue

                ph_s = ph_a[sub]
                is_p1 = ph_s == 1
                is_p2 = ph_s == 2

                p1_hit = surv & is_p1 & (eq_after >= p1_target)
                if np.any(p1_hit):
                    hit_idx = sub[p1_hit]
                    ph_a[hit_idx] = 2
                    p1_passed[active[hit_idx]] = True
                    bal_a[hit_idx] = start_bal
                    eq_a[hit_idx] = start_bal
                    transitioned[hit_idx] = True

                p2_hit = surv & is_p2 & (eq_after >= p2_target)
                if np.any(p2_hit):
                    hit_idx = sub[p2_hit]
                    ph_a[hit_idx] = 3
                    days_to_pass[active[hit_idx]] = day_idx
                    transitioned[hit_idx] = True

            eod_keep = alive & (~transitioned)
            if np.any(eod_keep):
                bal_a[eod_keep] = eq_a[eod_keep]

            phase[active] = np.where(alive, ph_a, -1)
            balance[active] = bal_a
            equity[active] = eq_a

        p1_passed_count = int(np.sum(p1_passed))
        combined_passed_count = int(np.sum(phase == 3))
        blowup_count = int(np.sum(phase == -1))

        p1_pass_rate = float(p1_passed_count / n_sim)
        p2_pass_rate = (
            float(combined_passed_count / p1_passed_count) if p1_passed_count > 0 else 0.0
        )
        combined_pass_rate = float(combined_passed_count / n_sim)
        blowup_rate = float(blowup_count / n_sim)

        passed_days = days_to_pass[phase == 3]
        pass_rate_60d = float(np.sum(passed_days <= 60) / n_sim) if passed_days.size > 0 else 0.0
        median_days_to_pass = (
            float(np.median(passed_days)) if passed_days.size > 0 else math.inf
        )
        return (
            p1_pass_rate,
            p2_pass_rate,
            combined_pass_rate,
            blowup_rate,
            pass_rate_60d,
            median_days_to_pass,
        )

    def _simulate_funded(
        self,
        pool: _DayPool,
        risk_pct: float,
        cost_jitter_r: float,
        rng: np.random.Generator,
        *,
        block_length: float = 1.0,
        fat_tail_df: float | None = None,
    ) -> tuple[float, float]:
        cfg = self.cfg
        n_sim = cfg.n_simulations
        start_bal = float(cfg.starting_balance)
        one_r_usd = start_bal * (risk_pct / 100.0)
        daily_dd_usd = start_bal * (cfg.daily_dd_pct / 100.0)
        trailing_dd_usd = start_bal * (cfg.funded_trailing_dd_pct / 100.0)

        alive_mask = np.ones(n_sim, dtype=bool)
        balance = np.full(n_sim, start_bal, dtype=np.float64)
        equity = np.full(n_sim, start_bal, dtype=np.float64)
        hwm = np.full(n_sim, start_bal, dtype=np.float64)
        trailing_floor = np.full(n_sim, start_bal - trailing_dd_usd, dtype=np.float64)
        use_block = block_length > 1.0
        p_jump = (1.0 / block_length) if use_block else 1.0
        prev_day_idx = np.full(n_sim, -1, dtype=np.int64) if use_block else None

        day_pnl_r = pool.day_pnl_r
        day_mae_r = pool.day_mae_r
        day_active = pool.day_active
        day_cluster_size = (
            pool.day_cluster_size
            if pool.day_cluster_size is not None
            else day_active.astype(np.int32)
        )
        day_leg_weights = pool.day_leg_weights
        n_days = pool.n_days
        max_trades = pool.max_trades_per_day

        for day_i in range(cfg.funded_horizon_days):
            active = np.flatnonzero(alive_mask)
            if active.size == 0:
                break

            if not use_block or prev_day_idx is None:
                sampled_days = rng.integers(0, n_days, size=active.size)
            elif day_i == 0:
                sampled_days = rng.integers(0, n_days, size=active.size)
                prev_day_idx[active] = sampled_days
            else:
                prev_a = prev_day_idx[active]
                jump = (prev_a < 0) | (rng.random(active.size) < p_jump)
                sampled_days = np.where(
                    jump,
                    rng.integers(0, n_days, size=active.size),
                    (prev_a + 1) % n_days,
                )
                prev_day_idx[active] = sampled_days
            bal_a = balance[active]
            eq_a = equity[active]
            hwm_a = hwm[active]
            tf_a = trailing_floor[active]
            daily_floor = np.maximum(bal_a, eq_a) - daily_dd_usd
            alive = np.ones(active.size, dtype=bool)

            for slot in range(max_trades):
                sub = np.flatnonzero(alive & day_active[sampled_days, slot])
                if sub.size == 0:
                    continue

                s_days = sampled_days[sub]
                pnl_r = day_pnl_r[s_days, slot]
                mae_r = day_mae_r[s_days, slot]
                if cost_jitter_r > 0.0:
                    leg_w_sub = (
                        day_leg_weights[s_days, slot, :]
                        if day_leg_weights is not None
                        else None
                    )
                    pnl_r = pnl_r + _sample_cluster_jitter(
                        rng,
                        day_cluster_size[s_days, slot],
                        cost_jitter_r,
                        leg_weights=leg_w_sub,
                        fat_tail_df=fat_tail_df,
                    )

                eq_s = eq_a[sub]
                df_s = daily_floor[sub]
                tf_s = tf_a[sub]
                trough = eq_s - mae_r * one_r_usd
                bust_pre = (trough <= df_s) | (trough <= tf_s)
                eq_after = eq_s + pnl_r * one_r_usd
                bust_post = (eq_after <= df_s) | (eq_after <= tf_s)
                bust = bust_pre | bust_post

                eq_a[sub] = np.where(bust_pre, trough, eq_after)
                alive[sub] = ~bust

            if np.any(alive):
                bal_a[alive] = eq_a[alive]
                hwm_a[alive] = np.maximum(hwm_a[alive], eq_a[alive])
                tf_a[alive] = np.minimum(start_bal, hwm_a[alive] - trailing_dd_usd)

            alive_mask[active] = alive
            balance[active] = bal_a
            equity[active] = eq_a
            hwm[active] = hwm_a
            trailing_floor[active] = tf_a

        funded_blowup_rate = float(np.sum(~alive_mask) / n_sim)
        funded_median_return_pct = float(np.median((equity - start_bal) / start_bal * 100.0))
        return funded_blowup_rate, funded_median_return_pct

    def simulate_from_trades(
        self,
        trades: list[TradeRecord],
        *,
        risk_pcts: tuple[float, ...] = (0.25, 0.5, 1.0),
        cost_jitter_r: float = 0.05,
        max_challenge_days: int = 500,
        conservative_missing_mae: bool = True,
        aggregate_overlapping_mae: bool = False,
        use_trade_risk_usd: bool = False,
        span_multiday_overlaps: bool = False,
        block_length: float = 1.0,
        fat_tail_df: float | None = None,
    ) -> list[PropSimSummary]:
        """Run deterministic block-day bootstrap Monte Carlo sweeps across risk tiers.

        Notes
        -----
        - When ``use_trade_risk_usd=True``, ``risk_pcts`` acts as a dimensionless
          multiplier on each trade's ``trade.risk_usd`` (so callers must pass
          ``risk_pcts=(1.0,)`` for exact ``trade.risk_usd`` sizing; e.g., passing
          ``(0.5,)`` halves every leg's risk), rather than interpreting
          ``risk_pcts`` as a uniform ``%`` of ``starting_balance``.
        - When ``span_multiday_overlaps=True``, ``_build_day_pool`` always
          aggregates closing-day overlap clusters across weekday holding spans
          (superseding ``aggregate_overlapping_mae``, which is ignored in that
          mode) while booking realized PnL and cost jitter strictly on
          ``exit_qt_day_id``.
        - Setting ``block_length > 1.0`` enables a Politis-Romano stationary
          day-block bootstrap to preserve drawdown/volatility clustering;
          ``block_length == 1.0`` preserves exact i.i.d. day sampling.
        - Setting ``fat_tail_df > 2.0`` replaces uniform cost jitter with
          unit-variance Student-t jitter scaled by ``cost_jitter_r``.
        """
        if cost_jitter_r < 0.0:
            raise ValueError(f"cost_jitter_r must be >= 0, got {cost_jitter_r}")
        if max_challenge_days < 1:
            raise ValueError(f"max_challenge_days must be >= 1, got {max_challenge_days}")
        if block_length < 1.0:
            raise ValueError(f"block_length must be >= 1.0, got {block_length}")
        if fat_tail_df is not None and (not math.isfinite(fat_tail_df) or fat_tail_df <= 2.0):
            raise ValueError(f"fat_tail_df must be finite and > 2.0, got {fat_tail_df}")

        pool = _build_day_pool(
            trades,
            conservative_missing_mae=conservative_missing_mae,
            aggregate_overlapping_mae=aggregate_overlapping_mae,
            starting_balance=self.cfg.starting_balance,
            use_trade_risk_usd=use_trade_risk_usd,
            span_multiday_overlaps=span_multiday_overlaps,
        )
        summaries: list[PropSimSummary] = []

        for raw_risk in risk_pcts:
            risk_pct = float(raw_risk)
            if risk_pct <= 0.0:
                raise ValueError(f"Each risk_pct must be > 0, got {risk_pct}")

            if pool.n_days == 0 or pool.max_trades_per_day == 0:
                summaries.append(
                    PropSimSummary(
                        risk_pct=risk_pct,
                        p1_pass_rate=0.0,
                        p2_pass_rate=0.0,
                        combined_pass_rate=0.0,
                        blowup_rate=0.0,
                        pass_rate_60d=0.0,
                        median_days_to_pass=math.inf,
                        funded_trailing_blowup_rate=0.0,
                        funded_median_return_pct=0.0,
                        passes_g4=False,
                    )
                )
                continue

            # Common Random Numbers across risk tiers minimize comparative MC variance.
            rng = np.random.default_rng(self.cfg.seed)
            (
                p1_pass_rate,
                p2_pass_rate,
                combined_pass_rate,
                blowup_rate,
                pass_rate_60d,
                median_days_to_pass,
            ) = self._simulate_challenge(
                pool,
                risk_pct,
                cost_jitter_r,
                max_challenge_days,
                rng,
                block_length=block_length,
                fat_tail_df=fat_tail_df,
            )
            funded_blowup_rate, funded_median_return_pct = self._simulate_funded(
                pool,
                risk_pct,
                cost_jitter_r,
                rng,
                block_length=block_length,
                fat_tail_df=fat_tail_df,
            )
            passes_g4 = bool(
                combined_pass_rate >= 0.85
                and blowup_rate <= 0.15
                and funded_blowup_rate < 0.15
            )
            summaries.append(
                PropSimSummary(
                    risk_pct=risk_pct,
                    p1_pass_rate=p1_pass_rate,
                    p2_pass_rate=p2_pass_rate,
                    combined_pass_rate=combined_pass_rate,
                    blowup_rate=blowup_rate,
                    pass_rate_60d=pass_rate_60d,
                    median_days_to_pass=median_days_to_pass,
                    funded_trailing_blowup_rate=funded_blowup_rate,
                    funded_median_return_pct=funded_median_return_pct,
                    passes_g4=passes_g4,
                )
            )

        return summaries
