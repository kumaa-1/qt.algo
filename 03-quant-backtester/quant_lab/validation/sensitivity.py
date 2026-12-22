"""Gate 3 parameter sensitivity plateau sweep with unconditional Locked OOS block."""

from dataclasses import fields, replace
from datetime import date, datetime, timedelta, timezone
import itertools
from typing import Any

import pandas as pd

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.data_loader import normalize_bars_df
from quant_lab.engine.sessions import _civil_from_days
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.validation.data_splits import OOSLockError, assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.registry import ExperimentRegistry

_VALID_STRATEGY_FIELDS = {f.name for f in fields(StrategyConfig)}
_SUMMARY_EXCLUDE = {"by_grade", "by_session", "by_trade_num"}


def _qt_day_date_str(qt_day_id: int) -> str:
    y, m, d = _civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def _date_to_utc_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def run_sensitivity_grid(
    bars: pd.DataFrame,
    base_cfg: StrategyConfig,
    cost_cfg: CostConfig,
    *,
    start: str,
    end: str,
    param_axes: dict[str, list[Any]],
    starting_balance: float = 100_000.0,
    registry: ExperimentRegistry | None = None,
) -> dict[str, Any]:
    """Run a Cartesian parameter sensitivity sweep strictly outside Locked OOS 2025-2026."""
    if end >= "2025-01-01":
        raise OOSLockError(
            "Gate 3 parameter sensitivity sweeps are permanently forbidden on Locked OOS 2025–2026."
        )
    split = assert_range_allowed(start, end)

    for key, values in param_axes.items():
        if key not in _VALID_STRATEGY_FIELDS:
            raise ValueError(f"Unknown StrategyConfig field in param_axes: {key!r}")
        if not values:
            raise ValueError(f"param_axes[{key!r}] must not be empty")

    norm = normalize_bars_df(bars)
    if not norm.empty:
        end_excl_ms = _date_to_utc_ms(date.fromisoformat(end) + timedelta(days=1))
        bars_upto = norm.loc[norm["ts_ms"] < end_excl_ms].reset_index(drop=True)
    else:
        bars_upto = norm

    axes_keys = list(param_axes.keys())
    axes_values = [param_axes[k] for k in axes_keys]

    rows: list[dict[str, Any]] = []
    for combo_vals in itertools.product(*axes_values):
        combo = dict(zip(axes_keys, combo_vals))
        cfg = replace(base_cfg, **combo)
        res = BacktestSimulator(
            cfg,
            cost_cfg,
            starting_balance=starting_balance,
        ).run(bars_upto)
        cell_trades = [t for t in res.trades if start <= _qt_day_date_str(t.qt_day_id) <= end]
        cell_daily = build_daily_returns_from_trades(
            cell_trades,
            starting_balance,
            start_date=start,
            end_date=end,
        )
        m = compute_metrics(cell_trades, cell_daily, starting_balance=starting_balance)
        passed = bool(float(m["profit_factor"]) >= 1.20 and float(m["total_r"]) > 0.0)

        row: dict[str, Any] = {
            **combo,
            "total_trades": int(m["total_trades"]),
            "win_rate": float(m["win_rate"]),
            "profit_factor": float(m["profit_factor"]),
            "expectancy_r": float(m["expectancy_r"]),
            "total_r": float(m["total_r"]),
            "net_pnl_usd": float(m["net_pnl_usd"]),
            "sharpe_annual": float(m["sharpe_annual"]),
            "max_dd_pct": float(m["max_dd_pct"]),
            "passed": passed,
        }
        rows.append(row)

        if registry is not None:
            flat_metrics = {k: v for k, v in m.items() if k not in _SUMMARY_EXCLUDE}
            flat_metrics["passed"] = passed
            registry.log_run(
                run_type="diagnostic",
                split=split,
                params=combo,
                metrics=flat_metrics,
                tag="g3_sensitivity",
            )

    grid_df = pd.DataFrame(rows)
    total_cells = len(rows)
    passing_cells = sum(1 for r in rows if r["passed"])
    plateau_pass_rate = float(passing_cells / total_cells) if total_cells > 0 else 0.0
    passes_g3 = bool(total_cells > 0 and plateau_pass_rate >= 0.75)

    return {
        "grid_df": grid_df,
        "total_cells": total_cells,
        "passing_cells": passing_cells,
        "plateau_pass_rate": plateau_pass_rate,
        "passes_g3": passes_g3,
    }
