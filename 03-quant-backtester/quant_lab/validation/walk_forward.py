"""Quarterly frozen-parameter walk-forward and anchored rolling refit audit."""

from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.data_loader import normalize_bars_df
from quant_lab.engine.sessions import _civil_from_days
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics

_ANCHORED_FOLDS: tuple[tuple[str, str, str, str], ...] = (
    ("2020-01-01", "2021-12-31", "2022-01-01", "2022-12-31"),
    ("2020-01-01", "2022-12-31", "2023-01-01", "2023-12-31"),
    ("2020-01-01", "2023-12-31", "2024-01-01", "2024-12-31"),
)


def _date_to_utc_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def _ts_ms_to_utc_date_str(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")


def _qt_day_date_str(qt_day_id: int) -> str:
    y, m, d = _civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def _filter_trades_by_date(
    trades: list[TradeRecord],
    start: str,
    end: str,
) -> list[TradeRecord]:
    return [t for t in trades if start <= _qt_day_date_str(t.qt_day_id) <= end]


def run_quarterly_walk_forward(
    bars: pd.DataFrame,
    strategy_cfg: StrategyConfig,
    cost_cfg: CostConfig,
    *,
    year: int = 2024,
    starting_balance: float = 100_000.0,
) -> dict[str, Any]:
    """Evaluate frozen strategy_cfg across Q1-Q4 of year using prior warmup bars."""
    norm = normalize_bars_df(bars)
    if not norm.empty:
        end_excl_ms = _date_to_utc_ms(date(year + 1, 1, 1))
        bars_upto = norm.loc[norm["ts_ms"] < end_excl_ms].reset_index(drop=True)
    else:
        bars_upto = norm

    res = BacktestSimulator(
        strategy_cfg,
        cost_cfg,
        starting_balance=starting_balance,
    ).run(bars_upto)

    quarter_ranges = {
        "Q1": (f"{year:04d}-01-01", f"{year:04d}-03-31"),
        "Q2": (f"{year:04d}-04-01", f"{year:04d}-06-30"),
        "Q3": (f"{year:04d}-07-01", f"{year:04d}-09-30"),
        "Q4": (f"{year:04d}-10-01", f"{year:04d}-12-31"),
    }

    quarters_out: dict[str, dict[str, Any]] = {}
    for q_name, (q_start, q_end) in quarter_ranges.items():
        q_trades = _filter_trades_by_date(res.trades, q_start, q_end)
        q_daily = build_daily_returns_from_trades(
            q_trades,
            starting_balance,
            start_date=q_start,
            end_date=q_end,
        )
        quarters_out[q_name] = compute_metrics(
            q_trades,
            q_daily,
            starting_balance=starting_balance,
        )

    year_start = f"{year:04d}-01-01"
    year_end = f"{year:04d}-12-31"
    year_trades = _filter_trades_by_date(res.trades, year_start, year_end)
    year_daily = build_daily_returns_from_trades(
        year_trades,
        starting_balance,
        start_date=year_start,
        end_date=year_end,
    )
    year_metrics = compute_metrics(
        year_trades,
        year_daily,
        starting_balance=starting_balance,
    )
    profitable_quarters = sum(
        1 for m in quarters_out.values() if float(m["net_pnl_usd"]) > 0.0
    )

    return {
        "year": year_metrics,
        "quarters": quarters_out,
        "profitable_quarters": profitable_quarters,
        "year_trades": year_trades,
    }


def run_rolling_refit_audit(
    bars: pd.DataFrame,
    candidate_configs: list[StrategyConfig],
    cost_cfg: CostConfig,
    *,
    starting_balance: float = 100_000.0,
) -> dict[str, Any]:
    """Run anchored expanding-window refit audit strictly inside 2020-2024."""
    if not candidate_configs:
        raise ValueError("candidate_configs must not be empty")

    norm = normalize_bars_df(bars)
    if not norm.empty:
        min_date = _ts_ms_to_utc_date_str(int(norm["ts_ms"].iloc[0]))
        max_date = _ts_ms_to_utc_date_str(int(norm["ts_ms"].iloc[-1]))
        assert_range_allowed(min_date, max_date)

    # BacktestSimulator is strictly causal, so one pass per candidate yields exact prefix trades.
    candidate_trades = [
        BacktestSimulator(cfg, cost_cfg, starting_balance=starting_balance).run(norm).trades
        for cfg in candidate_configs
    ]

    folds_out: list[dict[str, Any]] = []
    stitched_oos_trades: list[TradeRecord] = []

    for fold_idx, (is_start, is_end, oos_start, oos_end) in enumerate(_ANCHORED_FOLDS, start=1):
        assert_range_allowed(is_start, oos_end)
        if norm.empty:
            continue
        is_start_ms = _date_to_utc_ms(date.fromisoformat(is_start))
        is_end_excl_ms = _date_to_utc_ms(date.fromisoformat(is_end)) + 86_400_000
        oos_start_ms = _date_to_utc_ms(date.fromisoformat(oos_start))
        oos_end_excl_ms = _date_to_utc_ms(date.fromisoformat(oos_end)) + 86_400_000

        has_is = bool(((norm["ts_ms"] >= is_start_ms) & (norm["ts_ms"] < is_end_excl_ms)).any())
        has_oos = bool(((norm["ts_ms"] >= oos_start_ms) & (norm["ts_ms"] < oos_end_excl_ms)).any())
        if not (has_is and has_oos):
            continue

        best_idx = 0
        best_is_metrics: dict[str, Any] | None = None
        for idx, all_trades in enumerate(candidate_trades):
            is_trades = _filter_trades_by_date(all_trades, is_start, is_end)
            is_daily = build_daily_returns_from_trades(
                is_trades,
                starting_balance,
                start_date=is_start,
                end_date=is_end,
            )
            is_metrics = compute_metrics(
                is_trades,
                is_daily,
                starting_balance=starting_balance,
            )
            if best_is_metrics is None or (
                float(is_metrics["sharpe_annual"]) > float(best_is_metrics["sharpe_annual"])
            ):
                best_idx = idx
                best_is_metrics = is_metrics

        assert best_is_metrics is not None
        oos_trades = _filter_trades_by_date(candidate_trades[best_idx], oos_start, oos_end)
        oos_daily = build_daily_returns_from_trades(
            oos_trades,
            starting_balance,
            start_date=oos_start,
            end_date=oos_end,
        )
        oos_metrics = compute_metrics(
            oos_trades,
            oos_daily,
            starting_balance=starting_balance,
        )
        is_sharpe = float(best_is_metrics["sharpe_annual"])
        oos_sharpe = float(oos_metrics["sharpe_annual"])
        fold_wfe = oos_sharpe / is_sharpe if is_sharpe > 0.0 else 0.0

        stitched_oos_trades.extend(oos_trades)
        folds_out.append(
            {
                "fold": fold_idx,
                "is_start": is_start,
                "is_end": is_end,
                "oos_start": oos_start,
                "oos_end": oos_end,
                "selected_index": best_idx,
                "selected_config": candidate_configs[best_idx],
                "is_metrics": best_is_metrics,
                "oos_metrics": oos_metrics,
                "wfe": float(fold_wfe),
            }
        )

    if folds_out:
        mean_is_sharpe = float(
            sum(float(f["is_metrics"]["sharpe_annual"]) for f in folds_out) / len(folds_out)
        )
        mean_oos_sharpe = float(
            sum(float(f["oos_metrics"]["sharpe_annual"]) for f in folds_out) / len(folds_out)
        )
        wfe = float(mean_oos_sharpe / mean_is_sharpe) if mean_is_sharpe > 0.0 else 0.0
        stitched_daily = build_daily_returns_from_trades(
            stitched_oos_trades,
            starting_balance,
            start_date=folds_out[0]["oos_start"],
            end_date=folds_out[-1]["oos_end"],
        )
    else:
        mean_is_sharpe = 0.0
        mean_oos_sharpe = 0.0
        wfe = 0.0
        stitched_daily = pd.Series(dtype="float64")

    stitched_oos_metrics = compute_metrics(
        stitched_oos_trades,
        stitched_daily,
        starting_balance=starting_balance,
    )

    return {
        "folds": folds_out,
        "stitched_oos_trades": stitched_oos_trades,
        "stitched_oos_metrics": stitched_oos_metrics,
        "mean_is_sharpe": mean_is_sharpe,
        "mean_oos_sharpe": mean_oos_sharpe,
        "wfe": wfe,
    }
