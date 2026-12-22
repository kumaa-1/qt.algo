"""Regime and calendar attribution with Gate 7 single-year concentration check."""

from collections import defaultdict
from datetime import date
import math
from typing import Any

import numpy as np
import pandas as pd

from quant_lab.engine.data_loader import normalize_bars_df, resample_bars
from quant_lab.engine.sessions import _civil_from_days, get_us_eastern_offset
from quant_lab.strategies.base import TradeRecord

_DOW_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_H4_ER_WINDOW = 20
_H4_TREND_THRESHOLD = 0.30


def _group_stats(trades: list[TradeRecord]) -> dict[str, int | float]:
    count = len(trades)
    if count == 0:
        return {
            "count": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "total_r": 0.0,
            "expectancy_r": 0.0,
        }
    wins = sum(1 for t in trades if t.pnl_usd > 0.0)
    gross_profit = sum(t.pnl_usd for t in trades if t.pnl_usd > 0.0)
    gross_loss = abs(sum(t.pnl_usd for t in trades if t.pnl_usd < 0.0))
    if gross_loss > 0.0:
        profit_factor = float(gross_profit / gross_loss)
    elif gross_profit > 0.0:
        profit_factor = math.inf
    else:
        profit_factor = 0.0
    total_r = float(sum(t.realized_r for t in trades))
    return {
        "count": count,
        "win_rate": float(wins / count),
        "profit_factor": profit_factor,
        "total_r": total_r,
        "expectancy_r": float(total_r / count),
    }


def _group_by_key(
    trades: list[TradeRecord],
    keys: list[Any],
) -> dict[Any, dict[str, int | float]]:
    buckets: dict[Any, list[TradeRecord]] = defaultdict(list)
    for trade, key in zip(trades, keys):
        if key is not None:
            buckets[key].append(trade)
    return {k: _group_stats(buckets[k]) for k in sorted(buckets.keys())}


def _compute_h1_atr_series(norm_bars: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Return (commit_ts_ms, atr14_values) for causally closed H1 bars."""
    h1 = resample_bars(norm_bars, 60)
    if len(h1) < 15:
        return np.array([], dtype="int64"), np.array([], dtype="float64")

    ts = h1["ts_ms"].to_numpy(dtype=np.int64)
    highs = h1["high"].to_numpy(dtype=float)
    lows = h1["low"].to_numpy(dtype=float)
    closes = h1["close"].to_numpy(dtype=float)

    # Close H1 bar i causally at the open timestamp of H1 bar i+1.
    commit_ts: list[int] = []
    atrs: list[float] = []
    prev_close: float | None = None
    tr_seed_sum = 0.0
    atr: float | None = None

    for i in range(len(h1) - 1):
        if prev_close is None:
            tr = highs[i] - lows[i]
        else:
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - prev_close),
                abs(lows[i] - prev_close),
            )
        prev_close = closes[i]
        count = i + 1
        if count < 14:
            tr_seed_sum += tr
        elif count == 14:
            tr_seed_sum += tr
            atr = tr_seed_sum / 14.0
            commit_ts.append(int(ts[i + 1]))
            atrs.append(float(atr))
        else:
            assert atr is not None
            atr = (atr * 13.0 + tr) / 14.0
            commit_ts.append(int(ts[i + 1]))
            atrs.append(float(atr))

    return np.asarray(commit_ts, dtype=np.int64), np.asarray(atrs, dtype=float)


def _compute_h4_er_series(norm_bars: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Return (commit_ts_ms, efficiency_ratio) over trailing 20 closed NY-aligned H4 bars."""
    ts_list = norm_bars["ts_ms"].tolist()
    close_list = norm_bars["close"].tolist()
    if not ts_list:
        return np.array([], dtype="int64"), np.array([], dtype="float64")

    h4_closes: list[float] = []
    h4_commit_ts: list[int] = []
    cur_bucket: int | None = None
    cur_close = 0.0

    for ts_ms, close in zip(ts_list, close_list):
        ts_sec = int(ts_ms) // 1000
        shifted_sec = ts_sec + get_us_eastern_offset(ts_sec) * 3600 + 21600
        bucket = shifted_sec // 14400
        if cur_bucket is None:
            cur_bucket = bucket
            cur_close = float(close)
        elif bucket != cur_bucket:
            h4_closes.append(cur_close)
            h4_commit_ts.append(int(ts_ms))
            cur_bucket = bucket
            cur_close = float(close)
        else:
            cur_close = float(close)

    if len(h4_closes) <= _H4_ER_WINDOW:
        return np.array([], dtype="int64"), np.array([], dtype="float64")

    closes_arr = np.asarray(h4_closes, dtype=float)
    out_ts: list[int] = []
    out_er: list[float] = []
    for i in range(_H4_ER_WINDOW, len(closes_arr)):
        direction = abs(closes_arr[i] - closes_arr[i - _H4_ER_WINDOW])
        volatility = float(np.sum(np.abs(np.diff(closes_arr[i - _H4_ER_WINDOW : i + 1]))))
        er = float(direction / volatility) if volatility > 0.0 else 0.0
        out_ts.append(h4_commit_ts[i])
        out_er.append(er)

    return np.asarray(out_ts, dtype=np.int64), np.asarray(out_er, dtype=float)


def compute_regime_attribution(
    trades: list[TradeRecord],
    bars: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute trade performance attribution across calendar/setup/market regimes."""
    years: list[int] = []
    dows: list[str] = []
    sessions: list[str] = []
    grades: list[str] = []
    trade_nums: list[int] = []

    year_net_r: dict[int, float] = defaultdict(float)
    for trade in trades:
        y, m, d = _civil_from_days(trade.qt_day_id)
        years.append(y)
        dows.append(_DOW_NAMES[date(y, m, d).weekday()])
        sessions.append(trade.session_block)
        grades.append(trade.grade)
        trade_nums.append(trade.trade_num_in_day)
        year_net_r[y] += float(trade.realized_r)

    total_r = float(sum(t.realized_r for t in trades))
    pos_year_rs = [r for r in year_net_r.values() if r > 0.0]
    if len(year_net_r) >= 2 and total_r > 0.0 and pos_year_rs:
        max_year_r_share = float(max(pos_year_rs) / total_r)
    else:
        max_year_r_share = 0.0
    passes_g7 = bool(len(year_net_r) >= 2 and total_r > 0.0 and max_year_r_share <= 0.60)

    out: dict[str, Any] = {
        "year": _group_by_key(trades, years),
        "session_block": _group_by_key(trades, sessions),
        "day_of_week": _group_by_key(trades, dows),
        "grade": _group_by_key(trades, grades),
        "trade_num_in_day": _group_by_key(trades, trade_nums),
        "max_year_r_share": max_year_r_share,
        "passes_g7": passes_g7,
    }

    if bars is not None and not bars.empty:
        norm = normalize_bars_df(bars)
        atr_ts, atr_vals = _compute_h1_atr_series(norm)
        atr_labels: list[str | None] = []
        if atr_vals.size >= 3:
            q33, q67 = np.percentile(atr_vals, [100.0 / 3.0, 200.0 / 3.0])
            for trade in trades:
                idx = int(np.searchsorted(atr_ts, trade.entry_ts_ms, side="right")) - 1
                if idx < 0:
                    atr_labels.append(None)
                elif atr_vals[idx] <= q33:
                    atr_labels.append("LOW_VOL")
                elif atr_vals[idx] <= q67:
                    atr_labels.append("MID_VOL")
                else:
                    atr_labels.append("HIGH_VOL")
        else:
            atr_labels = [None] * len(trades)

        er_ts, er_vals = _compute_h4_er_series(norm)
        h4_labels: list[str | None] = []
        if er_vals.size > 0:
            for trade in trades:
                idx = int(np.searchsorted(er_ts, trade.entry_ts_ms, side="right")) - 1
                if idx < 0:
                    h4_labels.append(None)
                elif er_vals[idx] >= _H4_TREND_THRESHOLD:
                    h4_labels.append("TREND")
                else:
                    h4_labels.append("RANGE")
        else:
            h4_labels = [None] * len(trades)

        out["atr_tercile"] = _group_by_key(trades, atr_labels)
        out["h4_regime"] = _group_by_key(trades, h4_labels)

    return out
