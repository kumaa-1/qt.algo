"""Command-line interface for benchmark analysis, local backtests, and StrategyTune imports."""

import argparse
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.data_loader import load_csv_bars, load_or_build_parquet
from quant_lab.engine.sessions import _civil_from_days
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet
from quant_lab.validation.data_splits import assert_range_allowed, get_split_range
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import PropSimSummary, PropSimulator
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry

_PKG_ROOT = Path(__file__).resolve().parents[1]
_PROJECTS_ROOT = _PKG_ROOT.parent
_DEFAULT_BENCHMARKS_DIR = _PROJECTS_ROOT / "01-ny-amdx-strategy-spec" / "benchmarks"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REGISTRY = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_SUMMARY_EXCLUDE = {"by_grade", "by_session", "by_trade_num"}


def _qt_day_date_str(qt_day_id: int) -> str:
    y, m, d = _civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def _parse_risk_sweep(raw: str) -> tuple[float, ...]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise ValueError("--risk-sweep must contain at least one positive number")
    values = tuple(float(p) for p in parts)
    if any(v <= 0.0 for v in values):
        raise ValueError(f"--risk-sweep values must be > 0, got {values}")
    return values


def _pick_best_prop(summaries: list[PropSimSummary]) -> PropSimSummary:
    return max(
        summaries,
        key=lambda s: (1 if s.passes_g4 else 0, s.combined_pass_rate - s.blowup_rate),
    )


def _date_to_utc_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def _run_benchmark(args: argparse.Namespace) -> int:
    bench_dir = Path(args.benchmarks_dir)
    out_dir = Path(args.out_dir)
    risk_sweep = _parse_risk_sweep(args.risk_sweep)
    prop_cfg = PropConfig(
        starting_balance=100_000.0,
        n_simulations=args.n_simulations,
        seed=args.seed,
    )
    sim = PropSimulator(prop_cfg)
    stress_model = CostModel(CostConfig(stress_multiplier=2.0))

    targets = [
        ("LeonQT22 Benchmark", bench_dir / "leonqt22_trades.json"),
        ("LeonQT Benchmark", bench_dir / "leonqt_trades.json"),
    ]
    for title, path in targets:
        if not path.exists():
            raise FileNotFoundError(f"Benchmark trade file not found: {path}")
        trades = import_strategytune_trades(path, starting_balance=args.starting_balance)
        daily_returns = build_daily_returns_from_trades(
            trades, starting_balance=args.starting_balance
        )
        metrics = compute_metrics(
            trades, daily_returns, starting_balance=args.starting_balance
        )
        stress_trades = stress_model.apply_cost_overlay_to_trades(
            trades, include_spread=True
        )
        stress_daily = build_daily_returns_from_trades(
            stress_trades, starting_balance=args.starting_balance
        )
        stress2x_pf = float(
            compute_metrics(
                stress_trades, stress_daily, starting_balance=args.starting_balance
            )["profit_factor"]
        )
        prop_summaries = sim.simulate_from_trades(trades, risk_pcts=risk_sweep)
        regimes = compute_regime_attribution(trades)
        gates = evaluate_promotion_gates(
            "OOS",
            metrics,
            _pick_best_prop(prop_summaries),
            stress2x_pf=stress2x_pf,
            regimes=regimes,
            is_strategytune=True,
        )
        generate_tearsheet(
            title,
            out_dir,
            trades=trades,
            metrics=metrics,
            prop_summaries=prop_summaries,
            regimes=regimes,
            gates=gates,
        )
    return 0


def _run_backtest(args: argparse.Namespace) -> int:
    if bool(args.start) != bool(args.end):
        raise ValueError("Both --start and --end must be specified together.")
    if args.start and args.end:
        start, end = args.start, args.end
    else:
        start, end = get_split_range(args.split)

    resolved_split = assert_range_allowed(
        start,
        end,
        allow_oos=bool(args.allow_oos),
        unlock_reason=args.unlock_reason,
    )

    if args.csv:
        bars = load_csv_bars(Path(args.csv))
    else:
        bars = load_or_build_parquet(
            args.interval_min,
            Path(args.data_dir),
            start=start,
            end=end,
        )

    end_excl_ms = _date_to_utc_ms(date.fromisoformat(end) + timedelta(days=1))
    bars_upto = bars.loc[bars["ts_ms"] < end_excl_ms].reset_index(drop=True)

    strat_cfg = StrategyConfig()
    cost_1x = CostConfig(stress_multiplier=1.0)
    cost_2x = CostConfig(stress_multiplier=2.0)

    res_1x = BacktestSimulator(
        strat_cfg, cost_1x, starting_balance=args.starting_balance
    ).run(bars_upto)
    res_2x = BacktestSimulator(
        strat_cfg, cost_2x, starting_balance=args.starting_balance
    ).run(bars_upto)

    trades = [t for t in res_1x.trades if start <= _qt_day_date_str(t.qt_day_id) <= end]
    trades_2x = [t for t in res_2x.trades if start <= _qt_day_date_str(t.qt_day_id) <= end]

    daily_returns = build_daily_returns_from_trades(
        trades, args.starting_balance, start_date=start, end_date=end
    )
    daily_2x = build_daily_returns_from_trades(
        trades_2x, args.starting_balance, start_date=start, end_date=end
    )

    registry = ExperimentRegistry(Path(args.registry))
    prior_trials = registry.selection_trial_count()
    selection_trials = max(1, prior_trials + (1 if args.run_type == "selection" else 0))

    metrics = compute_metrics(
        trades,
        daily_returns,
        starting_balance=args.starting_balance,
        selection_trials=selection_trials,
    )
    stress2x_pf = float(
        compute_metrics(trades_2x, daily_2x, starting_balance=args.starting_balance)[
            "profit_factor"
        ]
    )
    risk_sweep = _parse_risk_sweep(args.risk_sweep)
    prop_summaries = PropSimulator(
        PropConfig(
            starting_balance=args.starting_balance,
            n_simulations=args.n_simulations,
            seed=args.seed,
        )
    ).simulate_from_trades(trades, risk_pcts=risk_sweep)
    regimes = compute_regime_attribution(trades, bars=bars_upto)

    tag = args.tag or f"backtest_{resolved_split.lower()}"
    flat_metrics = {k: v for k, v in metrics.items() if k not in _SUMMARY_EXCLUDE}
    flat_metrics["stress2x_pf"] = stress2x_pf
    registry.log_run(
        run_type=args.run_type,
        split=resolved_split,
        params={**asdict(strat_cfg), "start": start, "end": end},
        metrics=flat_metrics,
        tag=tag,
    )

    gates = evaluate_promotion_gates(
        resolved_split,
        metrics,
        _pick_best_prop(prop_summaries),
        stress2x_pf=stress2x_pf,
        regimes=regimes,
    )
    generate_tearsheet(
        tag,
        Path(args.out_dir),
        trades=trades,
        metrics=metrics,
        prop_summaries=prop_summaries,
        regimes=regimes,
        gates=gates,
    )
    return 0


def _run_import_st(args: argparse.Namespace) -> int:
    trades_raw = import_strategytune_trades(
        Path(args.trades_json),
        starting_balance=args.starting_balance,
        risk_pct_per_1r=args.risk_pct_per_1r,
    )
    overlay_1x = CostModel(CostConfig(stress_multiplier=1.0)).apply_cost_overlay_to_trades(
        trades_raw, include_spread=False
    )
    overlay_2x = CostModel(CostConfig(stress_multiplier=2.0)).apply_cost_overlay_to_trades(
        trades_raw, include_spread=True
    )

    daily_returns = build_daily_returns_from_trades(
        overlay_1x, starting_balance=args.starting_balance
    )
    daily_2x = build_daily_returns_from_trades(
        overlay_2x, starting_balance=args.starting_balance
    )

    selection_trials = 1
    if args.registry:
        selection_trials = max(1, ExperimentRegistry(Path(args.registry)).selection_trial_count())

    metrics = compute_metrics(
        overlay_1x,
        daily_returns,
        starting_balance=args.starting_balance,
        selection_trials=selection_trials,
    )
    stress2x_pf = float(
        compute_metrics(overlay_2x, daily_2x, starting_balance=args.starting_balance)[
            "profit_factor"
        ]
    )
    risk_sweep = _parse_risk_sweep(args.risk_sweep)
    prop_summaries = PropSimulator(
        PropConfig(
            starting_balance=100_000.0,
            n_simulations=args.n_simulations,
            seed=args.seed,
        )
    ).simulate_from_trades(overlay_1x, risk_pcts=risk_sweep)
    regimes = compute_regime_attribution(overlay_1x)
    gates = evaluate_promotion_gates(
        args.split,
        metrics,
        _pick_best_prop(prop_summaries),
        stress2x_pf=stress2x_pf,
        regimes=regimes,
        is_strategytune=True,
    )
    title = args.title or Path(args.trades_json).stem
    generate_tearsheet(
        title,
        Path(args.out_dir),
        trades=overlay_1x,
        metrics=metrics,
        prop_summaries=prop_summaries,
        regimes=regimes,
        gates=gates,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level quant_lab argparse CLI parser."""
    parser = argparse.ArgumentParser(
        prog="python -m quant_lab.cli",
        description="NY AMDX + Quarterly Theory Quant Validation Lab CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_bench = sub.add_parser(
        "benchmark",
        help="Milestone 0: analyze LeonQT22 & LeonQT manual StrategyTune benchmarks",
    )
    p_bench.add_argument("--benchmarks-dir", default=str(_DEFAULT_BENCHMARKS_DIR))
    p_bench.add_argument("--out-dir", default=str(_DEFAULT_REPORTS_DIR))
    p_bench.add_argument("--starting-balance", type=float, default=10_000.0)
    p_bench.add_argument("--n-simulations", type=int, default=10_000)
    p_bench.add_argument("--seed", type=int, default=42)
    p_bench.add_argument("--risk-sweep", default="0.25,0.5,1.0,2.0")
    p_bench.set_defaults(func=_run_benchmark)

    p_bt = sub.add_parser(
        "backtest",
        help="Run causal Python backtest on a date split with OOS lock guard and registry logging",
    )
    p_bt.add_argument("--split", choices=("IS", "WF", "OOS"), default="IS")
    p_bt.add_argument("--start", default=None)
    p_bt.add_argument("--end", default=None)
    p_bt.add_argument("--allow-oos", action="store_true")
    p_bt.add_argument("--unlock-reason", default=None)
    p_bt.add_argument("--csv", default=None)
    p_bt.add_argument("--data-dir", default=str(_DEFAULT_DATA_DIR))
    p_bt.add_argument("--interval-min", type=int, default=15)
    p_bt.add_argument("--starting-balance", type=float, default=100_000.0)
    p_bt.add_argument("--out-dir", default=str(_DEFAULT_REPORTS_DIR))
    p_bt.add_argument("--registry", default=str(_DEFAULT_REGISTRY))
    p_bt.add_argument("--tag", default=None)
    p_bt.add_argument("--run-type", choices=("selection", "diagnostic"), default="selection")
    p_bt.add_argument("--n-simulations", type=int, default=10_000)
    p_bt.add_argument("--seed", type=int, default=42)
    p_bt.add_argument("--risk-sweep", default="0.25,0.5,1.0")
    p_bt.set_defaults(func=_run_backtest)

    p_st = sub.add_parser(
        "import-st",
        help="Analyze StrategyTune get_session_trades JSON with cost overlay, DSR, and prop MC",
    )
    p_st.add_argument("--trades-json", required=True)
    p_st.add_argument("--title", default=None)
    p_st.add_argument("--split", choices=("IS", "WF", "OOS"), default="WF")
    p_st.add_argument("--out-dir", default=str(_DEFAULT_REPORTS_DIR))
    p_st.add_argument("--registry", default=None)
    p_st.add_argument("--starting-balance", type=float, default=100_000.0)
    p_st.add_argument("--risk-pct-per-1r", type=float, default=None)
    p_st.add_argument("--n-simulations", type=int, default=10_000)
    p_st.add_argument("--seed", type=int, default=42)
    p_st.add_argument("--risk-sweep", default="0.25,0.5,1.0")
    p_st.set_defaults(func=_run_import_st)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entrypoint for `python -m quant_lab.cli`."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
