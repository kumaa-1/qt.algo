"""Random-entry timing baseline lift and skill permutation test.

Inspired by `honest-signals`: replays matched-risk, matched-RR random entries
inside the exact same session window, NY trading day, cost model, and EOD/early-close
flattening schedule, then measures lift with week-clustered bootstrap 95% CIs and
one-sided permutation p-values against both 50/50 and drift-matched directional nulls.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
import math
from typing import Any, Literal

import numpy as np
import pandas as pd

from quant_lab.config import CostConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.data_loader import normalize_bars_df
from quant_lab.engine.sessions import (
    civil_from_days,
    date_to_utc_ms,
    get_us_eastern_offset,
    is_eod_flat_time,
    qt_day_date_str,
    qt_week_id_from_qt_day,
)
from quant_lab.strategies.base import Side, TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed


@dataclass(frozen=True)
class BaselineLiftResult:
    """Comparison of observed trades against matched random-entry timing baselines."""

    label: str
    start_date: str
    end_date: str
    total_observed_trades: int
    matched_trades: int
    unmatched_trades: int
    observed_long_frac: float
    observed_expectancy_r: float
    observed_pf: float
    observed_win_rate: float
    null_50_50_mean_expectancy_r: float
    null_50_50_mean_pf: float
    null_50_50_lift_r: float
    null_50_50_lift_ci95: tuple[float, float]
    null_50_50_p_expectancy: float
    null_50_50_p_pf: float
    null_drift_mean_expectancy_r: float
    null_drift_mean_pf: float
    null_drift_lift_r: float
    null_drift_lift_ci95: tuple[float, float]
    null_drift_p_expectancy: float
    null_drift_p_pf: float
    n_permutations: int
    n_week_clusters: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "total_observed_trades": self.total_observed_trades,
            "matched_trades": self.matched_trades,
            "unmatched_trades": self.unmatched_trades,
            "observed_long_frac": self.observed_long_frac,
            "observed_expectancy_r": self.observed_expectancy_r,
            "observed_pf": self.observed_pf,
            "observed_win_rate": self.observed_win_rate,
            "null_50_50_mean_expectancy_r": self.null_50_50_mean_expectancy_r,
            "null_50_50_mean_pf": self.null_50_50_mean_pf,
            "null_50_50_lift_r": self.null_50_50_lift_r,
            "null_50_50_lift_ci95": [
                self.null_50_50_lift_ci95[0],
                self.null_50_50_lift_ci95[1],
            ],
            "null_50_50_p_expectancy": self.null_50_50_p_expectancy,
            "null_50_50_p_pf": self.null_50_50_p_pf,
            "null_drift_mean_expectancy_r": self.null_drift_mean_expectancy_r,
            "null_drift_mean_pf": self.null_drift_mean_pf,
            "null_drift_lift_r": self.null_drift_lift_r,
            "null_drift_lift_ci95": [
                self.null_drift_lift_ci95[0],
                self.null_drift_lift_ci95[1],
            ],
            "null_drift_p_expectancy": self.null_drift_p_expectancy,
            "null_drift_p_pf": self.null_drift_p_pf,
            "n_permutations": self.n_permutations,
            "n_week_clusters": self.n_week_clusters,
        }


@dataclass(frozen=True)
class _DayBars:
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    ny_mins: np.ndarray
    spreads: np.ndarray
    is_eod_flat: np.ndarray


def _index_bars_by_qt_day(
    bars: pd.DataFrame,
    cost_model: CostModel,
    *,
    eod_flat_min_ny: int,
    early_close_eod: bool,
    local_clock_fn: Callable[[int], tuple[int, int, int, str, bool]] | None = None,
) -> dict[int, _DayBars]:
    grouped: dict[int, list[tuple[float, float, float, float, int, float, bool]]] = defaultdict(list)

    ts_arr = bars["ts_ms"].to_numpy(dtype=np.int64)
    open_arr = bars["open"].to_numpy(dtype=np.float64)
    high_arr = bars["high"].to_numpy(dtype=np.float64)
    low_arr = bars["low"].to_numpy(dtype=np.float64)
    close_arr = bars["close"].to_numpy(dtype=np.float64)

    if local_clock_fn is not None:
        for i in range(len(ts_arr)):
            day_id, local_hour, local_minute, _local_date, eod_flat = local_clock_fn(
                int(ts_arr[i])
            )
            local_min_of_day = local_hour * 60 + local_minute
            spread = cost_model.spread_at(local_hour, local_minute)
            grouped[day_id].append(
                (
                    open_arr[i],
                    high_arr[i],
                    low_arr[i],
                    close_arr[i],
                    local_min_of_day,
                    spread,
                    eod_flat,
                )
            )
    else:
        for i in range(len(ts_arr)):
            ts_sec = int(ts_arr[i]) // 1000
            offset = get_us_eastern_offset(ts_sec)
            ny_sec = ts_sec + offset * 3600
            ny_days = ny_sec // 86400
            ny_sec_in_day = ny_sec % 86400
            ny_hour = ny_sec_in_day // 3600
            ny_minute = (ny_sec_in_day % 3600) // 60
            ny_min_of_day = ny_hour * 60 + ny_minute
            y, m, d = civil_from_days(ny_days)
            ny_date = f"{y:04d}-{m:02d}-{d:02d}"
            qt_day_id = (ny_sec + 21600) // 86400
            spread = cost_model.spread_at(ny_hour, ny_minute)
            eod_flat = is_eod_flat_time(
                ny_date,
                ny_min_of_day,
                early_close_eod=early_close_eod,
                normal_flat_min=eod_flat_min_ny,
            )
            grouped[qt_day_id].append(
                (open_arr[i], high_arr[i], low_arr[i], close_arr[i], ny_min_of_day, spread, eod_flat)
            )

    out: dict[int, _DayBars] = {}
    for day_id, rows in grouped.items():
        out[day_id] = _DayBars(
            opens=np.array([r[0] for r in rows], dtype=np.float64),
            highs=np.array([r[1] for r in rows], dtype=np.float64),
            lows=np.array([r[2] for r in rows], dtype=np.float64),
            closes=np.array([r[3] for r in rows], dtype=np.float64),
            ny_mins=np.array([r[4] for r in rows], dtype=np.int32),
            spreads=np.array([r[5] for r in rows], dtype=np.float64),
            is_eod_flat=np.array([r[6] for r in rows], dtype=bool),
        )
    return out


def _simulate_random_entry_r(
    day: _DayBars,
    entry_idx: int,
    side: Side,
    sl_points: float,
    target_rr: float,
    cost_model: CostModel,
    management_mode: Literal["set_and_forget", "be_1r"],
) -> float:
    """Replay a single causal trade from entry_idx open with SL-first resolution."""
    half_spread = float(day.spreads[entry_idx]) * 0.5
    entry_slip = cost_model.entry_slippage_pts()
    sl_slip = cost_model.exit_slippage_pts("SL")
    eod_slip = cost_model.exit_slippage_pts("EOD_FLAT")
    comm_rt = cost_model.commission_rt_pts()

    is_long = side == "Long"
    if is_long:
        entry_price = float(day.opens[entry_idx]) + half_spread + entry_slip
        current_sl = entry_price - sl_points
        tp_price = (entry_price + target_rr * sl_points) if target_rr > 0.0 else None
    else:
        entry_price = float(day.opens[entry_idx]) - half_spread - entry_slip
        current_sl = entry_price + sl_points
        tp_price = (entry_price - target_rr * sl_points) if target_rr > 0.0 else None

    moved_to_be = False
    n_bars = int(day.opens.shape[0])
    for j in range(entry_idx, n_bars):
        if day.is_eod_flat[j]:
            exit_hs = float(day.spreads[j]) * 0.5
            exit_price = (
                float(day.opens[j]) - exit_hs - eod_slip
                if is_long
                else float(day.opens[j]) + exit_hs + eod_slip
            )
            gross_pts = (exit_price - entry_price) if is_long else (entry_price - exit_price)
            return float((gross_pts - comm_rt) / sl_points)

        o_j = float(day.opens[j])
        h_j = float(day.highs[j])
        l_j = float(day.lows[j])
        if is_long:
            sl_hit = l_j <= current_sl
            tp_hit = tp_price is not None and h_j >= tp_price
            favorable = max(0.0, h_j - entry_price)
        else:
            sl_hit = h_j >= current_sl
            tp_hit = tp_price is not None and l_j <= tp_price
            favorable = max(0.0, entry_price - l_j)

        if sl_hit:
            if is_long:
                exit_price = min(o_j, current_sl) - sl_slip
                gross_pts = exit_price - entry_price
            else:
                exit_price = max(o_j, current_sl) + sl_slip
                gross_pts = entry_price - exit_price
            return float((gross_pts - comm_rt) / sl_points)
        if tp_hit and tp_price is not None:
            gross_pts = (tp_price - entry_price) if is_long else (entry_price - tp_price)
            return float((gross_pts - comm_rt) / sl_points)
        if management_mode == "be_1r" and not moved_to_be and favorable >= sl_points:
            current_sl = entry_price
            moved_to_be = True

    last_hs = float(day.spreads[-1]) * 0.5
    exit_price = (
        float(day.closes[-1]) - last_hs - eod_slip
        if is_long
        else float(day.closes[-1]) + last_hs + eod_slip
    )
    gross_pts = (exit_price - entry_price) if is_long else (entry_price - exit_price)
    return float((gross_pts - comm_rt) / sl_points)


def _profit_factor(r_vals: np.ndarray) -> float:
    gp = float(np.sum(r_vals[r_vals > 0.0]))
    gl = float(np.abs(np.sum(r_vals[r_vals < 0.0])))
    if gl > 0.0:
        return gp / gl
    return math.inf if gp > 0.0 else 0.0


def _week_clustered_lift_ci95(
    lifts: np.ndarray,
    week_ids: list[int],
    *,
    n_cluster_boot: int,
    rng: np.random.Generator,
) -> tuple[float, float, int]:
    if lifts.size == 0:
        return 0.0, 0.0, 0
    week_sums: dict[int, float] = defaultdict(float)
    week_counts: dict[int, int] = defaultdict(int)
    for lift, wk in zip(lifts, week_ids):
        week_sums[wk] += float(lift)
        week_counts[wk] += 1

    keys = sorted(week_sums.keys())
    n_clusters = len(keys)
    sums_arr = np.array([week_sums[k] for k in keys], dtype=np.float64)
    counts_arr = np.array([week_counts[k] for k in keys], dtype=np.float64)

    if n_clusters == 1:
        pt = float(sums_arr[0] / counts_arr[0])
        return pt, pt, 1

    idx = rng.integers(0, n_clusters, size=(n_cluster_boot, n_clusters))
    boot_means = np.sum(sums_arr[idx], axis=1) / np.sum(counts_arr[idx], axis=1)
    lo, hi = np.percentile(boot_means, [2.5, 97.5])
    return float(lo), float(hi), n_clusters


def _run_null_permutations(
    outcomes_flat_long: np.ndarray,
    outcomes_flat_short: np.ndarray,
    offsets: np.ndarray,
    lengths: np.ndarray,
    *,
    p_long: float,
    obs_exp_r: float,
    obs_pf: float,
    n_permutations: int,
    rng: np.random.Generator,
    return_exps: bool = False,
) -> tuple[float, float, float, float] | tuple[float, float, float, float, np.ndarray]:
    n_trades = int(lengths.shape[0])
    null_exps = np.empty(n_permutations, dtype=np.float64)
    null_pfs = np.empty(n_permutations, dtype=np.float64)

    # Chunk permutations to stay memory-efficient while staying fully vectorized.
    chunk_size = max(1, min(n_permutations, 200_000 // max(1, n_trades)))
    done = 0
    while done < n_permutations:
        cur = min(chunk_size, n_permutations - done)
        bar_offsets = (rng.random((cur, n_trades)) * lengths[None, :]).astype(np.int64)
        pick_idx = offsets[None, :] + bar_offsets
        is_long = rng.random((cur, n_trades)) < p_long
        draws = np.where(
            is_long,
            outcomes_flat_long[pick_idx],
            outcomes_flat_short[pick_idx],
        )
        null_exps[done : done + cur] = np.mean(draws, axis=1)
        gp = np.sum(np.where(draws > 0.0, draws, 0.0), axis=1)
        gl = np.abs(np.sum(np.where(draws < 0.0, draws, 0.0), axis=1))
        null_pfs[done : done + cur] = np.where(
            gl > 0.0,
            gp / np.where(gl > 0.0, gl, 1.0),
            np.where(gp > 0.0, math.inf, 0.0),
        )
        done += cur

    p_exp = float((1.0 + np.sum(null_exps >= obs_exp_r)) / (n_permutations + 1.0))
    p_pf = float((1.0 + np.sum(null_pfs >= obs_pf)) / (n_permutations + 1.0))
    finite_pfs = null_pfs[np.isfinite(null_pfs)]
    mean_pf = float(np.mean(finite_pfs)) if finite_pfs.size > 0 else 0.0
    if return_exps:
        return float(np.mean(null_exps)), mean_pf, p_exp, p_pf, null_exps
    return float(np.mean(null_exps)), mean_pf, p_exp, p_pf


def _evaluate_single_baseline_lift(
    bars: pd.DataFrame,
    observed_trades: list[TradeRecord],
    cost_cfg: CostConfig,
    *,
    label: str = "",
    entry_window_ny_min: tuple[int, int] = (600, 720),
    eod_flat_min_ny: int = 945,
    management_mode: Literal["set_and_forget", "be_1r"] = "set_and_forget",
    early_close_eod: bool = True,
    start_date: str = "2020-01-01",
    end_date: str = "2024-12-31",
    n_permutations: int = 1000,
    n_cluster_boot: int = 1000,
    seed: int = 42,
    local_clock_fn: Callable[[int], tuple[int, int, int, str, bool]] | None = None,
    spread_fn: Callable[[int, int], float] | None = None,
    entry_window_local_min: tuple[int, int] | None = None,
) -> tuple[BaselineLiftResult, np.ndarray, np.ndarray, list[int]]:
    """Run single-market baseline lift and also return drift perm exps and trade lifts."""
    assert_range_allowed(start_date, end_date)
    if management_mode not in ("set_and_forget", "be_1r"):
        raise ValueError(f"Unsupported management_mode: {management_mode!r}")
    if local_clock_fn is not None:
        if entry_window_local_min is None:
            raise ValueError("entry_window_local_min is required when local_clock_fn is provided")
        win_lo, win_hi = int(entry_window_local_min[0]), int(entry_window_local_min[1])
        if win_lo >= win_hi:
            raise ValueError(f"Invalid entry_window_local_min: {entry_window_local_min!r}")
    else:
        if entry_window_ny_min[0] >= entry_window_ny_min[1]:
            raise ValueError(f"Invalid entry_window_ny_min: {entry_window_ny_min!r}")
        win_lo, win_hi = int(entry_window_ny_min[0]), int(entry_window_ny_min[1])
    if n_permutations < 10:
        raise ValueError(f"n_permutations must be >= 10, got {n_permutations}")
    if n_cluster_boot < 10:
        raise ValueError(f"n_cluster_boot must be >= 10, got {n_cluster_boot}")

    cost_model = CostModel(cost_cfg, spread_fn=spread_fn)
    norm = normalize_bars_df(bars)
    start_ms = date_to_utc_ms(start_date)
    end_excl_ms = date_to_utc_ms(end_date, end_of_day=True)
    if not norm.empty:
        norm = norm.loc[(norm["ts_ms"] >= start_ms) & (norm["ts_ms"] < end_excl_ms)].reset_index(
            drop=True
        )
    day_bars_map = _index_bars_by_qt_day(
        norm,
        cost_model,
        eod_flat_min_ny=eod_flat_min_ny,
        early_close_eod=early_close_eod,
        local_clock_fn=local_clock_fn,
    )

    window_trades = [
        t for t in observed_trades if start_date <= qt_day_date_str(t.qt_day_id) <= end_date
    ]
    total_obs = len(window_trades)

    obs_r_list: list[float] = []
    obs_sides: list[int] = []  # 1=Long, 0=Short
    week_ids: list[int] = []
    long_chunks: list[np.ndarray] = []
    short_chunks: list[np.ndarray] = []
    offsets_list: list[int] = []
    lengths_list: list[int] = []
    e_null_50_list: list[float] = []
    e_null_long_means: list[float] = []
    e_null_short_means: list[float] = []
    cursor = 0

    for trade in window_trades:
        if trade.sl_points <= 0.0:
            continue
        day = day_bars_map.get(int(trade.qt_day_id))
        if day is None:
            continue
        elig_idx = np.flatnonzero(
            (day.ny_mins >= win_lo) & (day.ny_mins < win_hi) & (~day.is_eod_flat)
        )
        if elig_idx.size == 0:
            continue

        sl_pts = float(trade.sl_points)
        target_rr = float(trade.target_rr) if float(trade.target_rr) > 0.0 else 0.0
        n_el = int(elig_idx.size)
        l_arr = np.empty(n_el, dtype=np.float64)
        s_arr = np.empty(n_el, dtype=np.float64)
        for pos_i, bar_idx in enumerate(elig_idx):
            b_i = int(bar_idx)
            l_arr[pos_i] = _simulate_random_entry_r(
                day, b_i, "Long", sl_pts, target_rr, cost_model, management_mode
            )
            s_arr[pos_i] = _simulate_random_entry_r(
                day, b_i, "Short", sl_pts, target_rr, cost_model, management_mode
            )

        obs_r_list.append(float(trade.realized_r))
        obs_sides.append(1 if trade.side == "Long" else 0)
        week_ids.append(qt_week_id_from_qt_day(int(trade.qt_day_id)))
        long_chunks.append(l_arr)
        short_chunks.append(s_arr)
        offsets_list.append(cursor)
        lengths_list.append(n_el)
        cursor += n_el
        l_mean = float(np.mean(l_arr))
        s_mean = float(np.mean(s_arr))
        e_null_long_means.append(l_mean)
        e_null_short_means.append(s_mean)
        e_null_50_list.append(0.5 * (l_mean + s_mean))

    matched = len(obs_r_list)
    unmatched = total_obs - matched
    if matched == 0:
        empty = np.empty(0, dtype=np.float64)
        res = BaselineLiftResult(
            label=label,
            start_date=start_date,
            end_date=end_date,
            total_observed_trades=total_obs,
            matched_trades=0,
            unmatched_trades=unmatched,
            observed_long_frac=0.0,
            observed_expectancy_r=0.0,
            observed_pf=0.0,
            observed_win_rate=0.0,
            null_50_50_mean_expectancy_r=0.0,
            null_50_50_mean_pf=0.0,
            null_50_50_lift_r=0.0,
            null_50_50_lift_ci95=(0.0, 0.0),
            null_50_50_p_expectancy=1.0,
            null_50_50_p_pf=1.0,
            null_drift_mean_expectancy_r=0.0,
            null_drift_mean_pf=0.0,
            null_drift_lift_r=0.0,
            null_drift_lift_ci95=(0.0, 0.0),
            null_drift_p_expectancy=1.0,
            null_drift_p_pf=1.0,
            n_permutations=int(n_permutations),
            n_week_clusters=0,
        )
        return res, np.zeros(n_permutations, dtype=np.float64), empty, []

    obs_r = np.array(obs_r_list, dtype=np.float64)
    obs_exp_r = float(np.mean(obs_r))
    obs_pf = _profit_factor(obs_r)
    obs_wr = float(np.mean(obs_r > 0.0))
    obs_long_frac = float(np.mean(obs_sides))

    flat_long = np.concatenate(long_chunks)
    flat_short = np.concatenate(short_chunks)
    offsets = np.array(offsets_list, dtype=np.int64)
    lengths = np.array(lengths_list, dtype=np.int64)

    rng = np.random.default_rng(seed)
    n50_exp, n50_pf, n50_p_exp, n50_p_pf = _run_null_permutations(
        flat_long,
        flat_short,
        offsets,
        lengths,
        p_long=0.5,
        obs_exp_r=obs_exp_r,
        obs_pf=obs_pf,
        n_permutations=n_permutations,
        rng=rng,
    )
    nd_exp, nd_pf, nd_p_exp, nd_p_pf, nd_exps = _run_null_permutations(
        flat_long,
        flat_short,
        offsets,
        lengths,
        p_long=obs_long_frac,
        obs_exp_r=obs_exp_r,
        obs_pf=obs_pf,
        n_permutations=n_permutations,
        rng=rng,
        return_exps=True,
    )

    e_null_50 = np.array(e_null_50_list, dtype=np.float64)
    e_null_drift = obs_long_frac * np.array(e_null_long_means, dtype=np.float64) + (
        1.0 - obs_long_frac
    ) * np.array(e_null_short_means, dtype=np.float64)
    lifts_50 = obs_r - e_null_50
    lifts_drift = obs_r - e_null_drift

    ci50_lo, ci50_hi, n_weeks = _week_clustered_lift_ci95(
        lifts_50, week_ids, n_cluster_boot=n_cluster_boot, rng=rng
    )
    cid_lo, cid_hi, _ = _week_clustered_lift_ci95(
        lifts_drift, week_ids, n_cluster_boot=n_cluster_boot, rng=rng
    )

    res = BaselineLiftResult(
        label=label,
        start_date=start_date,
        end_date=end_date,
        total_observed_trades=total_obs,
        matched_trades=matched,
        unmatched_trades=unmatched,
        observed_long_frac=obs_long_frac,
        observed_expectancy_r=obs_exp_r,
        observed_pf=obs_pf,
        observed_win_rate=obs_wr,
        null_50_50_mean_expectancy_r=n50_exp,
        null_50_50_mean_pf=n50_pf,
        null_50_50_lift_r=float(np.mean(lifts_50)),
        null_50_50_lift_ci95=(ci50_lo, ci50_hi),
        null_50_50_p_expectancy=n50_p_exp,
        null_50_50_p_pf=n50_p_pf,
        null_drift_mean_expectancy_r=nd_exp,
        null_drift_mean_pf=nd_pf,
        null_drift_lift_r=float(np.mean(lifts_drift)),
        null_drift_lift_ci95=(cid_lo, cid_hi),
        null_drift_p_expectancy=nd_p_exp,
        null_drift_p_pf=nd_p_pf,
        n_permutations=int(n_permutations),
        n_week_clusters=n_weeks,
    )
    return res, nd_exps, lifts_drift, week_ids


def evaluate_random_entry_baseline_lift(
    bars: pd.DataFrame,
    observed_trades: list[TradeRecord],
    cost_cfg: CostConfig,
    *,
    label: str = "",
    entry_window_ny_min: tuple[int, int] = (600, 720),
    eod_flat_min_ny: int = 945,
    management_mode: Literal["set_and_forget", "be_1r"] = "set_and_forget",
    early_close_eod: bool = True,
    start_date: str = "2020-01-01",
    end_date: str = "2024-12-31",
    n_permutations: int = 1000,
    n_cluster_boot: int = 1000,
    seed: int = 42,
    local_clock_fn: Callable[[int], tuple[int, int, int, str, bool]] | None = None,
    spread_fn: Callable[[int, int], float] | None = None,
    entry_window_local_min: tuple[int, int] | None = None,
) -> BaselineLiftResult:
    """Measure observed trade lift versus matched random-entry timing baselines."""
    res, _nd_exps, _lifts_drift, _week_ids = _evaluate_single_baseline_lift(
        bars,
        observed_trades,
        cost_cfg,
        label=label,
        entry_window_ny_min=entry_window_ny_min,
        eod_flat_min_ny=eod_flat_min_ny,
        management_mode=management_mode,
        early_close_eod=early_close_eod,
        start_date=start_date,
        end_date=end_date,
        n_permutations=n_permutations,
        n_cluster_boot=n_cluster_boot,
        seed=seed,
        local_clock_fn=local_clock_fn,
        spread_fn=spread_fn,
        entry_window_local_min=entry_window_local_min,
    )
    return res


def evaluate_basket_random_entry_baseline_lift(
    legs: list[dict[str, Any]],
    *,
    n_permutations: int = 1000,
    seed: int = 42,
    label: str = "v4_basket",
) -> dict[str, Any]:
    """Pool drift-matched random-entry null permutations across multiple markets by trade count."""
    if n_permutations < 10:
        raise ValueError(f"n_permutations must be >= 10, got {n_permutations}")

    per_market: dict[str, dict[str, Any]] = {}
    pooled_perm_total_r = np.zeros(n_permutations, dtype=np.float64)
    total_matched = 0
    obs_total_r = 0.0
    all_lifts_chunks: list[np.ndarray] = []
    all_week_ids: list[int] = []

    for idx, leg in enumerate(legs):
        leg_label = str(leg["label"])
        leg_res, leg_nd_exps, leg_lifts_drift, leg_week_ids = _evaluate_single_baseline_lift(
            leg["bars"],
            leg["trades"],
            leg["cost_cfg"],
            label=leg_label,
            start_date=str(leg["start_date"]),
            end_date=str(leg["end_date"]),
            management_mode=leg.get("management_mode", "set_and_forget"),
            n_permutations=n_permutations,
            n_cluster_boot=int(leg.get("n_cluster_boot", 1000)),
            seed=seed + idx * 1009,
            local_clock_fn=leg.get("local_clock_fn"),
            spread_fn=leg.get("spread_fn"),
            entry_window_local_min=leg.get("entry_window_local_min"),
        )
        per_market[leg_label] = leg_res.to_dict()
        if leg_res.matched_trades > 0:
            n_m = leg_res.matched_trades
            total_matched += n_m
            obs_total_r += leg_res.observed_expectancy_r * n_m
            pooled_perm_total_r += leg_nd_exps * float(n_m)
            all_lifts_chunks.append(leg_lifts_drift)
            all_week_ids.extend(leg_week_ids)

    if total_matched == 0:
        return {
            "label": label,
            "observed_expectancy_r": 0.0,
            "null_drift_mean_expectancy_r": 0.0,
            "null_drift_lift_r": 0.0,
            "null_drift_lift_ci95": [0.0, 0.0],
            "null_drift_p_expectancy": 1.0,
            "n_permutations": int(n_permutations),
            "total_matched_trades": 0,
            "per_market": per_market,
        }

    obs_exp_r = float(obs_total_r / float(total_matched))
    pooled_null_exps = pooled_perm_total_r / float(total_matched)
    null_mean_exp_r = float(np.mean(pooled_null_exps))
    lift_r = obs_exp_r - null_mean_exp_r
    exceed = int(np.sum(pooled_null_exps >= obs_exp_r))
    p_exp = float((exceed + 1) / (n_permutations + 1))

    all_lifts = np.concatenate(all_lifts_chunks)
    boot_rng = np.random.default_rng(seed + len(legs) * 1009)
    ci_lo, ci_hi, _n_weeks = _week_clustered_lift_ci95(
        all_lifts, all_week_ids, n_cluster_boot=1000, rng=boot_rng
    )

    return {
        "label": label,
        "observed_expectancy_r": obs_exp_r,
        "null_drift_mean_expectancy_r": null_mean_exp_r,
        "null_drift_lift_r": lift_r,
        "null_drift_lift_ci95": [ci_lo, ci_hi],
        "null_drift_p_expectancy": p_exp,
        "n_permutations": int(n_permutations),
        "total_matched_trades": int(total_matched),
        "per_market": per_market,
    }
