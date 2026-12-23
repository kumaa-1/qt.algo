"""Gate 3 parameter sensitivity plateau sweep with unconditional Locked OOS block."""

from collections.abc import Callable
from dataclasses import fields, is_dataclass, replace
import itertools
from typing import Any

import pandas as pd

from quant_lab.config import CostConfig
from quant_lab.engine.data_loader import normalize_bars_df
from quant_lab.engine.sessions import date_to_utc_ms, qt_day_date_str
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import OOSLockError, assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.registry import ExperimentRegistry

_SUMMARY_EXCLUDE = {"by_grade", "by_session", "by_trade_num"}


def run_sensitivity_grid(
    bars: pd.DataFrame | None,
    base_cfg: Any,
    cost_cfg: CostConfig,
    *,
    start: str,
    end: str,
    param_axes: dict[str, list[Any]],
    starting_balance: float = 100_000.0,
    registry: ExperimentRegistry | None = None,
    simulator_fn: Callable[[Any, pd.DataFrame | None], list[TradeRecord]] | None = None,
    pf_pass_threshold: float = 1.20,
) -> dict[str, Any]:
    """Run a Cartesian parameter sensitivity sweep strictly outside Locked OOS 2025-2026."""
    if end >= "2025-01-01":
        raise OOSLockError(
            "Gate 3 parameter sensitivity sweeps are permanently forbidden on Locked OOS 2025–2026."
        )
    split = assert_range_allowed(start, end)

    if not is_dataclass(base_cfg) or isinstance(base_cfg, type):
        raise TypeError(f"base_cfg must be a dataclass instance, got {type(base_cfg).__name__}")
    valid_fields = {f.name for f in fields(base_cfg)}

    for key, values in param_axes.items():
        if key not in valid_fields:
            raise ValueError(f"Unknown {type(base_cfg).__name__} field in param_axes: {key!r}")
        if not values:
            raise ValueError(f"param_axes[{key!r}] must not be empty")

    if simulator_fn is None and bars is None:
        raise ValueError("bars must not be None when simulator_fn is None")

    if bars is not None:
        norm = normalize_bars_df(bars)
        if not norm.empty:
            end_excl_ms = date_to_utc_ms(end, end_of_day=True)
            bars_upto: pd.DataFrame | None = norm.loc[norm["ts_ms"] < end_excl_ms].reset_index(
                drop=True
            )
        else:
            bars_upto = norm
    else:
        bars_upto = None

    axes_keys = list(param_axes.keys())
    axes_values = [param_axes[k] for k in axes_keys]

    rows: list[dict[str, Any]] = []
    for combo_vals in itertools.product(*axes_values):
        combo = dict(zip(axes_keys, combo_vals))
        cfg = replace(base_cfg, **combo)
        if simulator_fn is None:
            assert bars_upto is not None
            raw_trades = BacktestSimulator(
                cfg,
                cost_cfg,
                starting_balance=starting_balance,
            ).run(bars_upto).trades
        else:
            raw_trades = simulator_fn(cfg, bars_upto)
        cell_trades = [t for t in raw_trades if start <= qt_day_date_str(t.qt_day_id) <= end]
        cell_daily = build_daily_returns_from_trades(
            cell_trades,
            starting_balance,
            start_date=start,
            end_date=end,
        )
        m = compute_metrics(cell_trades, cell_daily, starting_balance=starting_balance)
        passed = bool(float(m["profit_factor"]) >= pf_pass_threshold and float(m["total_r"]) > 0.0)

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
