"""Performance metrics, daily return construction, and Deflated Sharpe Ratio."""

from collections import defaultdict
import math
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew

from quant_lab.engine.sessions import qt_day_date_str, qt_day_id_from_ts_ms
from quant_lab.strategies.base import TradeRecord

_EULER_MASCHERONI = 0.5772156649
_TRADING_DAYS_PER_YEAR = 252.0


def deflated_sharpe_ratio(
    daily_returns: np.ndarray,
    n_trials: int,
    sr_benchmark: float = 0.0,
    sr_trials_std: float | None = None,
) -> float:
    """Compute Bailey & López de Prado (2014) Deflated Sharpe Ratio over all NY trading days."""
    if n_trials < 1:
        raise ValueError(f"n_trials must be >= 1, got {n_trials}")

    r = np.asarray(daily_returns, dtype=float)
    if r.size < 5:
        return 0.0
    r = r[np.isfinite(r)]
    t_len = int(r.size)
    if t_len < 5:
        return 0.0

    if float(np.ptp(r)) == 0.0:
        return 0.0
    std = float(np.std(r, ddof=1))
    if std <= 0.0 or not math.isfinite(std):
        return 0.0

    sr = float(np.mean(r)) / std
    gamma3 = float(skew(r, bias=False))
    gamma4 = float(kurtosis(r, fisher=False, bias=False))
    if not (math.isfinite(gamma3) and math.isfinite(gamma4)):
        return 0.0

    if n_trials > 1:
        if sr_trials_std is None:
            sr_std = 1.0 / math.sqrt(t_len - 1)
        else:
            sr_std = float(sr_trials_std)
            if sr_std < 0.0:
                raise ValueError(f"sr_trials_std must be >= 0, got {sr_trials_std}")
        z1 = float(norm.ppf(1.0 - 1.0 / n_trials))
        z2 = float(norm.ppf(1.0 - 1.0 / (n_trials * math.e)))
        sr_max_null = sr_std * ((1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)
        sr_star = max(float(sr_benchmark), sr_max_null)
    else:
        sr_star = float(sr_benchmark)

    var_sr = (1.0 - gamma3 * sr + ((gamma4 - 1.0) / 4.0) * (sr**2)) / (t_len - 1)
    denom = math.sqrt(max(1e-12, var_sr))
    return float(np.clip(norm.cdf((sr - sr_star) / denom), 0.0, 1.0))


def build_daily_returns_from_trades(
    trades: list[TradeRecord],
    starting_balance: float,
    start_date: str | None = None,
    end_date: str | None = None,
    book_on_exit_day: bool = False,
) -> pd.Series:
    """Build a weekday NY-trading-day return series padded with 0.0 on flat weekdays."""
    if starting_balance <= 0.0:
        raise ValueError(f"starting_balance must be > 0, got {starting_balance}")

    if not trades and (start_date is None or end_date is None):
        return pd.Series(dtype="float64")

    pnl_by_date: dict[str, float] = defaultdict(float)
    for trade in trades:
        day_id = (
            qt_day_id_from_ts_ms(trade.exit_ts_ms)
            if book_on_exit_day
            else trade.qt_day_id
        )
        d_str = qt_day_date_str(day_id)
        if start_date is not None and d_str < start_date:
            continue
        if end_date is not None and d_str > end_date:
            continue
        pnl_by_date[d_str] += float(trade.pnl_usd)

    if start_date is not None:
        start_str = start_date
    elif pnl_by_date:
        start_str = min(pnl_by_date.keys())
    else:
        return pd.Series(dtype="float64")

    if end_date is not None:
        end_str = end_date
    elif pnl_by_date:
        end_str = max(pnl_by_date.keys())
    else:
        return pd.Series(dtype="float64")

    if start_str > end_str:
        raise ValueError(f"start_date ({start_str}) must be <= end_date ({end_str})")

    all_dates = set(pd.bdate_range(start_str, end_str).strftime("%Y-%m-%d").tolist())
    all_dates.update(pnl_by_date.keys())
    sorted_dates = sorted(all_dates)

    daily_pnl = [pnl_by_date.get(d, 0.0) / float(starting_balance) for d in sorted_dates]
    return pd.Series(daily_pnl, index=sorted_dates, dtype="float64")


def _max_consecutive_losses(trades: list[TradeRecord]) -> int:
    if not trades:
        return 0
    ordered = sorted(trades, key=lambda t: (t.exit_ts_ms, t.entry_ts_ms, t.trade_id))
    best = 0
    cur = 0
    for trade in ordered:
        if trade.pnl_usd < 0.0:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def _compute_trade_subset_metrics(
    trades: list[TradeRecord],
    starting_balance: float,
) -> dict[str, int | float]:
    total_trades = len(trades)
    if total_trades == 0:
        return {
            "total_trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "total_r": 0.0,
            "net_pnl_usd": 0.0,
            "return_pct": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "avg_sl_pts": 0.0,
            "max_consec_losses": 0,
        }

    win_trades = [t for t in trades if t.pnl_usd > 0.0]
    loss_trades = [t for t in trades if t.pnl_usd < 0.0]
    wins = len(win_trades)
    losses = len(loss_trades)
    gross_profit = sum(t.pnl_usd for t in win_trades)
    gross_loss = abs(sum(t.pnl_usd for t in loss_trades))
    if gross_loss > 0.0:
        profit_factor = float(gross_profit / gross_loss)
    elif gross_profit > 0.0:
        profit_factor = math.inf
    else:
        profit_factor = 0.0

    total_r = float(sum(t.realized_r for t in trades))
    net_pnl_usd = float(sum(t.pnl_usd for t in trades))
    return {
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "win_rate": float(wins / total_trades),
        "profit_factor": profit_factor,
        "expectancy_r": float(total_r / total_trades),
        "total_r": total_r,
        "net_pnl_usd": net_pnl_usd,
        "return_pct": float(net_pnl_usd / starting_balance * 100.0),
        "avg_win_r": float(sum(t.realized_r for t in win_trades) / wins) if wins else 0.0,
        "avg_loss_r": float(sum(t.realized_r for t in loss_trades) / losses) if losses else 0.0,
        "avg_sl_pts": float(sum(t.sl_points for t in trades) / total_trades),
        "max_consec_losses": _max_consecutive_losses(trades),
    }


def compute_metrics(
    trades: list[TradeRecord],
    daily_returns: pd.Series,
    *,
    starting_balance: float = 100_000.0,
    selection_trials: int = 1,
    sr_trials_std: float | None = None,
) -> dict[str, Any]:
    """Compute overall strategy metrics plus strictly separated grade/session/trade_num blocks."""
    if starting_balance <= 0.0:
        raise ValueError(f"starting_balance must be > 0, got {starting_balance}")

    base = _compute_trade_subset_metrics(trades, starting_balance)
    r = daily_returns.to_numpy(dtype=float) if len(daily_returns) else np.array([], dtype=float)
    r = r[np.isfinite(r)]

    if r.size >= 2 and float(np.ptp(r)) > 0.0:
        mean_r = float(np.mean(r))
        std_r = float(np.std(r, ddof=1))
        sharpe_annual = (mean_r / std_r) * math.sqrt(_TRADING_DAYS_PER_YEAR) if std_r > 0.0 else 0.0
        downside_dev = math.sqrt(float(np.mean(np.minimum(r, 0.0) ** 2)))
        sortino_annual = (
            (mean_r / downside_dev) * math.sqrt(_TRADING_DAYS_PER_YEAR) if downside_dev > 0.0 else 0.0
        )
    else:
        sharpe_annual = 0.0
        sortino_annual = 0.0

    if r.size > 0:
        equity = starting_balance * (1.0 + np.cumsum(r))
        running_peak = np.maximum.accumulate(np.maximum(starting_balance, equity))
        dd_pct = np.where(running_peak > 0.0, (running_peak - equity) / running_peak * 100.0, 0.0)
        max_dd_pct = float(dd_pct.max())
        ulcer_index = math.sqrt(float(np.mean(dd_pct**2)))
        ann_return_pct = float(base["return_pct"]) * (_TRADING_DAYS_PER_YEAR / r.size)
        if max_dd_pct > 0.0:
            calmar = float(ann_return_pct / max_dd_pct)
        elif ann_return_pct > 0.0:
            calmar = math.inf
        else:
            calmar = 0.0
    else:
        max_dd_pct = 0.0
        ulcer_index = 0.0
        calmar = 0.0

    dsr = deflated_sharpe_ratio(
        r,
        max(1, int(selection_trials)),
        sr_trials_std=sr_trials_std,
    )

    by_grade = {
        grade: _compute_trade_subset_metrics(
            [t for t in trades if t.grade == grade], starting_balance
        )
        for grade in ("A+", "B")
    }
    by_session = {
        session: _compute_trade_subset_metrics(
            [t for t in trades if t.session_block == session], starting_balance
        )
        for session in ("NY_AM", "NY_PM")
    }
    by_trade_num = {
        trade_num: _compute_trade_subset_metrics(
            [t for t in trades if t.trade_num_in_day == trade_num], starting_balance
        )
        for trade_num in (1, 2)
    }

    return {
        **base,
        "sharpe_annual": float(sharpe_annual),
        "sortino_annual": float(sortino_annual),
        "max_dd_pct": max_dd_pct,
        "calmar": calmar,
        "ulcer_index": ulcer_index,
        "deflated_sharpe_ratio": dsr,
        "by_grade": by_grade,
        "by_session": by_session,
        "by_trade_num": by_trade_num,
    }
