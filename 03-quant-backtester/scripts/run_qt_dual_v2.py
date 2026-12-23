"""QT-Dual v2 research & validation runner.

Implements `--phase stage1-py` (2020-2023 IS pre-screen across NAS100 and SP500
for Sleeve A `QT-Q1X` and Sleeve B `QT-TDO-MR`, <= 9 selection trials/sleeve,
logged exclusively in `reports/experiment_registry_v2.jsonl`).

Structured cleanly for future phases (`--phase stage1-st`, `--phase stage2`,
`--phase stage3-wf`) scheduled in Tasks 7-8.

Hard guardrails:
- NEVER modifies `reports/experiment_registry.jsonl` (v1 archive).
- NEVER touches 2024 WF or 2025-2026 Locked OOS in `--phase stage1-py`
  (slices bars strictly `< date_to_utc_ms("2024-01-01")`).
- Asserts 0 news-window violations (`window_min=5`) on every run across NQ & ES.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, fields, replace
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Callable, TypeVar

import numpy as np
import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import (  # noqa: E402
    CostConfig,
    PortfolioConfig,
    QtQ1xConfig,
    QtTdoMrConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.data_loader import normalize_bars_df  # noqa: E402
from quant_lab.engine.macro_calendar import count_news_window_violations  # noqa: E402
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import date_to_utc_ms, qt_day_date_str  # noqa: E402
from quant_lab.engine.simulator import BacktestResult  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.strategies.qt_q1x import run_qt_q1x_backtest  # noqa: E402
from quant_lab.strategies.qt_tdo_mr import run_qt_tdo_mr_backtest  # noqa: E402
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.prop_simulator import compute_inactivity_stats  # noqa: E402
from quant_lab.validation.regimes import compute_regime_attribution  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402

IS_START = "2020-01-01"
IS_END = "2023-12-31"
IS_CUTOFF_EXCLUSIVE = "2024-01-01"
IS_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023)
STARTING_BALANCE = 100_000.0

RULE0_MIN_PF_1X = 1.25
RULE0_MIN_PF_2X = 1.10
RULE0_MIN_POS_YEARS = 3
RULE0_MIN_TRADES = 200
RULE0_MAX_NEWS_VIOLATIONS = 0

MAX_SYNTH_CONFIGS = 2
MAX_TRIALS_PER_SLEEVE = 9
MAX_TOTAL_V2_TRIALS = 18

_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_DEFAULT_V2_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl"

_CFG_T = TypeVar("_CFG_T", QtQ1xConfig, QtTdoMrConfig)
_SUMMARY_EXCLUDE = frozenset(
    {"by_grade", "by_session", "by_trade_num", "deflated_sharpe_ratio"}
)


def _sanitize_json(obj: Any) -> Any:
    """Recursively replace non-finite floats with None and unwrap NumPy scalars/Paths."""
    if isinstance(obj, np.generic):
        return _sanitize_json(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _fmt_pf(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "inf"
    return f"{val:.3f}"


def _script_sha256_prefix() -> str:
    """Return a 16-char SHA-256 fingerprint across the v2 sleeves, portfolio, and runner."""
    hasher = hashlib.sha256()
    paths = (
        _PKG_ROOT / "quant_lab" / "strategies" / "qt_q1x.py",
        _PKG_ROOT / "quant_lab" / "strategies" / "qt_tdo_mr.py",
        _PKG_ROOT / "quant_lab" / "engine" / "portfolio.py",
        Path(__file__).resolve(),
    )
    for path in paths:
        if path.exists():
            hasher.update(path.name.encode("utf-8"))
            hasher.update(path.read_bytes())
    return hasher.hexdigest()[:16]


def assert_not_v1_registry(registry_path: Path) -> None:
    """Refuse to reset or write to the archived v1 experiment registry."""
    if Path(registry_path).resolve() == _V1_REGISTRY_PATH.resolve():
        raise ValueError(
            f"Refusing to modify archived v1 registry: {registry_path}. "
            "Use experiment_registry_v2.jsonl for QT-Dual v2 runs."
        )


def _registry_has_tag(registry: ExperimentRegistry, tag: str) -> bool:
    return any(row.get("tag") == tag for row in registry.load_all())


def slice_bars_is(bars: pd.DataFrame) -> pd.DataFrame:
    """Normalize bars and slice strictly `< 2024-01-01 00:00 UTC` (keeps 2019 warmup)."""
    cutoff_ms = date_to_utc_ms(IS_CUTOFF_EXCLUSIVE)
    norm = normalize_bars_df(bars)
    return norm.loc[norm["ts_ms"] < cutoff_ms].reset_index(drop=True)


def _load_is_bars(data_dir: Path, filename: str) -> pd.DataFrame:
    path = Path(data_dir) / filename
    if not path.exists():
        raise FileNotFoundError(f"Required market data parquet not found: {path}")
    return slice_bars_is(pd.read_parquet(path))


def build_sleeve_a_base_configs() -> list[tuple[str, QtQ1xConfig]]:
    """Return the exact pre-registered Sleeve A (QT-Q1X) anchor + 6 single-factor ablations."""
    anchor = QtQ1xConfig(
        box_bars=2,
        tdo_filter="none",
        sl_anchor="box_opposite",
        exit_mode="rr_2_0",
        management_mode="set_and_forget",
    )
    return [
        ("q1x_00_anchor", anchor),
        ("q1x_01_box1", replace(anchor, box_bars=1)),
        ("q1x_02_with_tdo", replace(anchor, tdo_filter="with_tdo")),
        ("q1x_03_box_mid", replace(anchor, sl_anchor="box_mid")),
        ("q1x_04_rr15", replace(anchor, exit_mode="rr_1_5")),
        ("q1x_05_time_eod", replace(anchor, exit_mode="time_eod")),
        ("q1x_06_be1r", replace(anchor, management_mode="be_1r")),
    ]


def build_sleeve_b_base_configs() -> list[tuple[str, QtTdoMrConfig]]:
    """Return the exact pre-registered Sleeve B (QT-TDO-MR) anchor + 6 single-factor ablations."""
    anchor = QtTdoMrConfig(
        reclaim_window=1,
        tdo_filter="none",
        target_mode="rr_1_5",
        session_scope="ny_only",
        management_mode="set_and_forget",
    )
    return [
        ("tdomr_00_anchor", anchor),
        ("tdomr_01_reclaim2", replace(anchor, reclaim_window=2)),
        ("tdomr_02_disc_prem", replace(anchor, tdo_filter="discount_premium")),
        ("tdomr_03_rr20", replace(anchor, target_mode="rr_2_0")),
        ("tdomr_04_tdo_or_rr", replace(anchor, target_mode="tdo_or_rr")),
        ("tdomr_05_london_ny", replace(anchor, session_scope="london_ny")),
        ("tdomr_06_be1r", replace(anchor, management_mode="be_1r")),
    ]


def _cfg_signature(cfg: QtQ1xConfig | QtTdoMrConfig) -> tuple[tuple[str, Any], ...]:
    return tuple(sorted(asdict(cfg).items()))


def synthesize_winners(
    *,
    sleeve_prefix: str,
    base_configs: list[tuple[str, _CFG_T]],
    sharpe_by_tag: dict[str, float],
    preferred_runner_up_dims: tuple[str, ...],
    max_synth: int = MAX_SYNTH_CONFIGS,
) -> list[tuple[str, _CFG_T]]:
    """Deterministically synthesize up to 2 combined configs from winning single-factor ablations.

    Rules (verbatim from spec §5.2 & §5.3):
    - Compare each ablation's combined NQ + ES 1x `sharpe_annual` strictly against anchor.
    - Group strictly winning ablations by their mutated factor field; pick the best
      level per dimension (ties broken deterministically by tag name).
    - If >= 2 independent dimensions beat anchor, emit `{prefix}_07_synth1` combining
      all winning factor values (if distinct from base configs).
    - If a runner-up level in `preferred_runner_up_dims` also strictly beat anchor,
      emit `{prefix}_08_synth2` substituting that runner-up (if distinct from base + synth1).
    - Never exceed `max_synth` or `MAX_TRIALS_PER_SLEEVE` total configs.
    """
    if len(base_configs) < 2:
        raise ValueError("base_configs must contain anchor plus at least one ablation")
    if max_synth < 0 or len(base_configs) + max_synth > MAX_TRIALS_PER_SLEEVE:
        raise ValueError(
            f"Trial budget exceeded: len(base)={len(base_configs)} + max_synth={max_synth} > {MAX_TRIALS_PER_SLEEVE}"
        )

    anchor_tag, anchor_cfg = base_configs[0]
    anchor_sr = float(sharpe_by_tag[anchor_tag])
    if not math.isfinite(anchor_sr):
        return []

    seen_sigs = {_cfg_signature(cfg) for _, cfg in base_configs}
    winners_by_dim: dict[str, list[tuple[float, str, Any]]] = {}

    for tag, cfg in base_configs[1:]:
        mutated = [
            (f.name, getattr(cfg, f.name))
            for f in fields(anchor_cfg)
            if getattr(cfg, f.name) != getattr(anchor_cfg, f.name)
        ]
        if len(mutated) != 1:
            raise ValueError(
                f"Ablation {tag!r} must mutate exactly 1 field from anchor {anchor_tag!r}, "
                f"found {len(mutated)}: {mutated}"
            )
        dim_name, val = mutated[0]
        raw_sr = sharpe_by_tag.get(tag)
        if raw_sr is None:
            continue
        sr = float(raw_sr)
        if math.isfinite(sr) and sr > anchor_sr:
            winners_by_dim.setdefault(dim_name, []).append((sr, tag, val))

    if len(winners_by_dim) < 2 or max_synth == 0:
        return []

    for opts in winners_by_dim.values():
        opts.sort(key=lambda item: (-item[0], item[1]))

    synth: list[tuple[str, _CFG_T]] = []
    synth1_overrides = {dim: opts[0][2] for dim, opts in winners_by_dim.items()}
    synth1_cfg = replace(anchor_cfg, **synth1_overrides)
    synth1_sig = _cfg_signature(synth1_cfg)
    if synth1_sig not in seen_sigs:
        synth.append((f"{sleeve_prefix}_07_synth1", synth1_cfg))
        seen_sigs.add(synth1_sig)

    if len(synth) < max_synth:
        for dim in preferred_runner_up_dims:
            opts = winners_by_dim.get(dim)
            if opts is None or len(opts) < 2:
                continue
            synth2_overrides = {**synth1_overrides, dim: opts[1][2]}
            synth2_cfg = replace(anchor_cfg, **synth2_overrides)
            synth2_sig = _cfg_signature(synth2_cfg)
            if synth2_sig not in seen_sigs:
                synth.append((f"{sleeve_prefix}_08_synth2", synth2_cfg))
                seen_sigs.add(synth2_sig)
                break

    if len(base_configs) + len(synth) > MAX_TRIALS_PER_SLEEVE:
        raise AssertionError("Synthesis violated <= 9 trials per sleeve budget")
    return synth


def build_yearly_attribution(
    trades: list[TradeRecord],
    *,
    bars: pd.DataFrame | None = None,
) -> tuple[dict[str, dict[str, Any]], int, float, bool]:
    """Compute exact 2020-2023 yearly attribution including net_pnl_usd and pos_years count."""
    regimes = compute_regime_attribution(trades, bars=bars)
    year_stats = regimes["year"]
    yearly: dict[str, dict[str, Any]] = {}
    pos_years = 0

    for yr in IS_YEARS:
        yr_str = str(yr)
        yr_trades = [t for t in trades if qt_day_date_str(t.qt_day_id).startswith(yr_str)]
        net_pnl_usd = float(sum(t.pnl_usd for t in yr_trades))
        if net_pnl_usd > 0.0:
            pos_years += 1
        base = year_stats.get(
            yr,
            {
                "count": 0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "total_r": 0.0,
                "expectancy_r": 0.0,
            },
        )
        yearly[yr_str] = {
            "count": int(base["count"]),
            "win_rate": float(base["win_rate"]),
            "profit_factor": float(base["profit_factor"]),
            "total_r": float(base["total_r"]),
            "expectancy_r": float(base["expectancy_r"]),
            "net_pnl_usd": net_pnl_usd,
        }

    return (
        yearly,
        pos_years,
        float(regimes["max_year_r_share"]),
        bool(regimes["passes_g7"]),
    )


def evaluate_rule0_gate(
    nas100: dict[str, Any],
    sp500: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate Rule 0 Zero Free-Riding independently across BOTH NAS100 and SP500."""
    failed_reasons: list[str] = []
    checks_by_symbol: dict[str, dict[str, bool]] = {}

    for symbol, stats in (("NAS100", nas100), ("SP500", sp500)):
        pf_1x = float(stats["pf_1x"])
        pf_2x = float(stats["pf_2x"])
        pos_years = int(stats["pos_years"])
        total_trades = int(stats["total_trades"])
        news_violations = int(stats["news_violations"])

        sym_checks = {
            "pf_1x": pf_1x >= RULE0_MIN_PF_1X,
            "pf_2x": pf_2x >= RULE0_MIN_PF_2X,
            "pos_years": pos_years >= RULE0_MIN_POS_YEARS,
            "total_trades": total_trades >= RULE0_MIN_TRADES,
            "news_violations": news_violations <= RULE0_MAX_NEWS_VIOLATIONS,
        }
        checks_by_symbol[symbol] = sym_checks

        if not sym_checks["pf_1x"]:
            failed_reasons.append(f"{symbol} pf_1x={pf_1x:.4f} < {RULE0_MIN_PF_1X:.2f}")
        if not sym_checks["pf_2x"]:
            failed_reasons.append(f"{symbol} pf_2x={pf_2x:.4f} < {RULE0_MIN_PF_2X:.2f}")
        if not sym_checks["pos_years"]:
            failed_reasons.append(f"{symbol} pos_years={pos_years} < {RULE0_MIN_POS_YEARS}")
        if not sym_checks["total_trades"]:
            failed_reasons.append(f"{symbol} total_trades={total_trades} < {RULE0_MIN_TRADES}")
        if not sym_checks["news_violations"]:
            failed_reasons.append(
                f"{symbol} news_violations={news_violations} > {RULE0_MAX_NEWS_VIOLATIONS}"
            )

    return {
        "pass": len(failed_reasons) == 0,
        "nas100_checks": checks_by_symbol["NAS100"],
        "sp500_checks": checks_by_symbol["SP500"],
        "failed_reasons": failed_reasons,
    }


def _evaluate_symbol_is(
    *,
    symbol: str,
    tag: str,
    bars_is: pd.DataFrame,
    cfg: QtQ1xConfig | QtTdoMrConfig,
    run_fn: Callable[..., BacktestResult],
) -> tuple[dict[str, Any], list[TradeRecord], list[TradeRecord]]:
    cost1: CostConfig = cost_config_for_symbol(symbol, stress_multiplier=1.0)
    cost2: CostConfig = cost_config_for_symbol(symbol, stress_multiplier=2.0)

    res1 = run_fn(bars_is, cfg, cost1, starting_balance=STARTING_BALANCE)
    res2 = run_fn(bars_is, cfg, cost2, starting_balance=STARTING_BALANCE)

    t1 = [t for t in res1.trades if IS_START <= qt_day_date_str(t.qt_day_id) <= IS_END]
    t2 = [t for t in res2.trades if IS_START <= qt_day_date_str(t.qt_day_id) <= IS_END]

    viol_1x = count_news_window_violations(t1, window_min=5)
    viol_2x = count_news_window_violations(t2, window_min=5)
    if viol_1x or viol_2x:
        raise RuntimeError(
            f"G8 NEWS VIOLATION on {tag} ({symbol}): "
            f"1x={len(viol_1x)} ({viol_1x[:3]}), 2x={len(viol_2x)} ({viol_2x[:3]})"
        )

    dr1 = build_daily_returns_from_trades(t1, STARTING_BALANCE, start_date=IS_START, end_date=IS_END)
    dr2 = build_daily_returns_from_trades(t2, STARTING_BALANCE, start_date=IS_START, end_date=IS_END)
    m1 = compute_metrics(t1, dr1, starting_balance=STARTING_BALANCE)
    m2 = compute_metrics(t2, dr2, starting_balance=STARTING_BALANCE)

    yearly, pos_years, max_year_r_share, passes_g7 = build_yearly_attribution(t1, bars=bars_is)
    inact = compute_inactivity_stats(t1, horizon_days=126)

    summary: dict[str, Any] = {
        "symbol": symbol,
        "total_trades": int(m1["total_trades"]),
        "trades_2x": int(m2["total_trades"]),
        "win_rate": float(m1["win_rate"]),
        "pf_1x": float(m1["profit_factor"]),
        "pf_2x": float(m2["profit_factor"]),
        "expectancy_r": float(m1["expectancy_r"]),
        "total_r": float(m1["total_r"]),
        "total_r_2x": float(m2["total_r"]),
        "net_pnl_usd": float(m1["net_pnl_usd"]),
        "net_pnl_usd_2x": float(m2["net_pnl_usd"]),
        "sharpe_annual": float(m1["sharpe_annual"]),
        "max_dd_pct": float(m1["max_dd_pct"]),
        "avg_sl_pts": float(m1["avg_sl_pts"]),
        "max_consec_losses": int(m1["max_consec_losses"]),
        "pos_years": pos_years,
        "max_year_r_share": max_year_r_share,
        "passes_g7": passes_g7,
        "yearly": yearly,
        "inactivity": inact,
        "news_violations": 0,
        "news_violations_2x": 0,
        "strategy_stats_1x": res1.stats,
    }
    return summary, t1, t2


def _evaluate_config_dual_index(
    *,
    sleeve_key: str,
    tag: str,
    cfg: QtQ1xConfig | QtTdoMrConfig,
    bars_nq_is: pd.DataFrame,
    bars_es_is: pd.DataFrame,
    run_fn: Callable[..., BacktestResult],
) -> tuple[dict[str, Any], np.ndarray]:
    nq_summary, nq_t1, nq_t2 = _evaluate_symbol_is(
        symbol="NAS100",
        tag=tag,
        bars_is=bars_nq_is,
        cfg=cfg,
        run_fn=run_fn,
    )
    es_summary, es_t1, es_t2 = _evaluate_symbol_is(
        symbol="SP500",
        tag=tag,
        bars_is=bars_es_is,
        cfg=cfg,
        run_fn=run_fn,
    )

    leg_nq = f"{sleeve_key}:NAS100"
    leg_es = f"{sleeve_key}:SP500"
    port_cfg = PortfolioConfig(
        starting_balance=STARTING_BALANCE,
        per_leg_risk_pct=0.25,
        max_open_risk_pct=1.0,
        portfolio_daily_breaker_pct=2.0,
        tie_break_order=(leg_nq, leg_es),
    )
    port_sim = PortfolioSimulator(port_cfg)
    port_1x = port_sim.merge({leg_nq: nq_t1, leg_es: es_t1}, start_date=IS_START, end_date=IS_END)
    port_2x = port_sim.merge({leg_nq: nq_t2, leg_es: es_t2}, start_date=IS_START, end_date=IS_END)

    comb_m1 = compute_metrics(port_1x.trades, port_1x.daily_returns, starting_balance=STARTING_BALANCE)
    comb_m2 = compute_metrics(port_2x.trades, port_2x.daily_returns, starting_balance=STARTING_BALANCE)
    comb_inact = compute_inactivity_stats(port_1x.trades, horizon_days=126)
    comb_yearly, comb_pos_years, comb_max_yr_share, comb_passes_g7 = build_yearly_attribution(
        port_1x.trades, bars=None
    )
    nq_es_corr = float(port_1x.correlation_matrix[leg_nq][leg_es])

    rule0 = evaluate_rule0_gate(nq_summary, es_summary)

    combined = {
        "total_trades": int(comb_m1["total_trades"]),
        "dropped_trades": len(port_1x.dropped_trades),
        "win_rate": float(comb_m1["win_rate"]),
        "profit_factor": float(comb_m1["profit_factor"]),
        "stress2x_pf": float(comb_m2["profit_factor"]),
        "expectancy_r": float(comb_m1["expectancy_r"]),
        "total_r": float(comb_m1["total_r"]),
        "total_r_2x": float(comb_m2["total_r"]),
        "net_pnl_usd": float(comb_m1["net_pnl_usd"]),
        "net_pnl_usd_2x": float(comb_m2["net_pnl_usd"]),
        "return_pct": float(comb_m1["return_pct"]),
        "sharpe_annual": float(comb_m1["sharpe_annual"]),
        "sortino_annual": float(comb_m1["sortino_annual"]),
        "max_dd_pct": float(comb_m1["max_dd_pct"]),
        "calmar": float(comb_m1["calmar"]),
        "ulcer_index": float(comb_m1["ulcer_index"]),
        "max_consec_losses": int(comb_m1["max_consec_losses"]),
        "nq_es_daily_corr": nq_es_corr,
        "pos_years": comb_pos_years,
        "max_year_r_share": comb_max_yr_share,
        "passes_g7": comb_passes_g7,
        "yearly": comb_yearly,
        "inactivity": comb_inact,
        "per_leg_summary": port_1x.per_leg_summary,
        "dsr_null": 0.0,
        "dsr_emp": 0.0,
    }

    entry: dict[str, Any] = {
        "tag": tag,
        "sleeve": sleeve_key,
        "params": asdict(cfg),
        "nas100": nq_summary,
        "sp500": es_summary,
        "combined": combined,
        "rule0_pass": bool(rule0["pass"]),
        "rule0": rule0,
        "_comb_metrics_1x": comb_m1,
    }
    return entry, port_1x.daily_returns.to_numpy(dtype=np.float64)


def _log_selection_if_missing(
    *,
    registry: ExperimentRegistry,
    entry: dict[str, Any],
    script_hash: str,
) -> bool:
    tag = entry["tag"]
    if _registry_has_tag(registry, tag):
        return False

    comb = entry["combined"]
    raw_m = entry["_comb_metrics_1x"]
    flat_metrics = {k: v for k, v in raw_m.items() if k not in _SUMMARY_EXCLUDE}
    if "deflated_sharpe_ratio" in raw_m:
        flat_metrics["dsr_single_trial"] = float(raw_m["deflated_sharpe_ratio"])
    flat_metrics.update(
        {
            "sleeve": entry["sleeve"],
            "metric_basis": "combined_equal_risk_0.25pct_nq_es_1x",
            "stress2x_pf": comb["stress2x_pf"],
            "nq_pf_1x": entry["nas100"]["pf_1x"],
            "nq_pf_2x": entry["nas100"]["pf_2x"],
            "nq_total_trades": entry["nas100"]["total_trades"],
            "nq_pos_years": entry["nas100"]["pos_years"],
            "nq_news_violations": entry["nas100"]["news_violations"],
            "es_pf_1x": entry["sp500"]["pf_1x"],
            "es_pf_2x": entry["sp500"]["pf_2x"],
            "es_total_trades": entry["sp500"]["total_trades"],
            "es_pos_years": entry["sp500"]["pos_years"],
            "es_news_violations": entry["sp500"]["news_violations"],
            "nq_es_daily_corr": comb["nq_es_daily_corr"],
            "rule0_pass": entry["rule0_pass"],
        }
    )
    registry.log_run(
        run_type="selection",
        split="IS",
        params={
            "sleeve": entry["sleeve"],
            "symbols": ["NAS100", "SP500"],
            "per_leg_risk_pct": 0.25,
            "max_open_risk_pct": 1.0,
            "portfolio_daily_breaker_pct": 2.0,
            "start": IS_START,
            "end": IS_END,
            "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
            **entry["params"],
        },
        metrics=flat_metrics,
        tag=tag,
        script_hash=script_hash,
    )
    return True


def _run_sleeve_stage1(
    *,
    sleeve_key: str,
    sleeve_prefix: str,
    base_configs: list[tuple[str, _CFG_T]],
    preferred_runner_up_dims: tuple[str, ...],
    bars_nq_is: pd.DataFrame,
    bars_es_is: pd.DataFrame,
    run_fn: Callable[..., BacktestResult],
    registry: ExperimentRegistry,
    script_hash: str,
) -> tuple[list[dict[str, Any]], dict[str, np.ndarray]]:
    entries: list[dict[str, Any]] = []
    daily_returns_by_tag: dict[str, np.ndarray] = {}
    sharpe_by_tag: dict[str, float] = {}

    for tag, cfg in base_configs:
        entry, dr = _evaluate_config_dual_index(
            sleeve_key=sleeve_key,
            tag=tag,
            cfg=cfg,
            bars_nq_is=bars_nq_is,
            bars_es_is=bars_es_is,
            run_fn=run_fn,
        )
        _log_selection_if_missing(registry=registry, entry=entry, script_hash=script_hash)
        entries.append(entry)
        daily_returns_by_tag[tag] = dr
        sharpe_by_tag[tag] = float(entry["combined"]["sharpe_annual"])

    synth_configs = synthesize_winners(
        sleeve_prefix=sleeve_prefix,
        base_configs=base_configs,
        sharpe_by_tag=sharpe_by_tag,
        preferred_runner_up_dims=preferred_runner_up_dims,
        max_synth=MAX_SYNTH_CONFIGS,
    )
    for tag, cfg in synth_configs:
        entry, dr = _evaluate_config_dual_index(
            sleeve_key=sleeve_key,
            tag=tag,
            cfg=cfg,
            bars_nq_is=bars_nq_is,
            bars_es_is=bars_es_is,
            run_fn=run_fn,
        )
        _log_selection_if_missing(registry=registry, entry=entry, script_hash=script_hash)
        entries.append(entry)
        daily_returns_by_tag[tag] = dr

    if len(entries) > MAX_TRIALS_PER_SLEEVE:
        raise AssertionError(f"{sleeve_key} exceeded trial cap: {len(entries)} > {MAX_TRIALS_PER_SLEEVE}")
    return entries, daily_returns_by_tag


def _sort_key(entry: dict[str, Any]) -> tuple[float, float, str]:
    c = entry["combined"]
    sr = float(c["sharpe_annual"]) if math.isfinite(float(c["sharpe_annual"])) else -1e9
    pf = float(c["profit_factor"]) if math.isfinite(float(c["profit_factor"])) else -1e9
    return (-sr, -pf, entry["tag"])


def _print_sleeve_table(title: str, entries: list[dict[str, Any]]) -> None:
    print(f"\n### {title}\n")
    print(
        "| Tag | NQ 1x PF | NQ 2x PF | NQ Tr | NQ PosY | ES 1x PF | ES 2x PF | ES Tr | ES PosY "
        "| Comb SR | Comb PF | Comb 2x PF | Comb R | DD% | Corr | Inact% | Rule 0 |"
    )
    print(
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"
    )
    for e in entries:
        nq = e["nas100"]
        es = e["sp500"]
        c = e["combined"]
        verdict = "PASS" if e["rule0_pass"] else "FAIL"
        print(
            f"| `{e['tag']}` | {_fmt_pf(nq['pf_1x'])} | {_fmt_pf(nq['pf_2x'])} | {nq['total_trades']} | {nq['pos_years']}/4 "
            f"| {_fmt_pf(es['pf_1x'])} | {_fmt_pf(es['pf_2x'])} | {es['total_trades']} | {es['pos_years']}/4 "
            f"| {c['sharpe_annual']:.3f} | {_fmt_pf(c['profit_factor'])} | {_fmt_pf(c['stress2x_pf'])} "
            f"| {c['total_r']:+.2f}R | {c['max_dd_pct']:.2f}% | {c['nq_es_daily_corr']:+.3f} "
            f"| {c['inactivity']['p_inactivity_breach'] * 100:.1f}% | {verdict} |"
        )


def run_stage1_py(
    *,
    data_dir: Path = _DEFAULT_DATA_DIR,
    reports_dir: Path = _DEFAULT_REPORTS_DIR,
    registry_path: Path = _DEFAULT_V2_REGISTRY_PATH,
    reset_v2_registry: bool = False,
) -> dict[str, Any]:
    """Execute Stage 1 Python IS pre-screen (2020-2023 ONLY, NQ + ES, <= 9 trials/sleeve)."""
    assert_range_allowed(IS_START, IS_END)
    assert_not_v1_registry(registry_path)

    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry_path = Path(registry_path)
    if reset_v2_registry and registry_path.exists():
        registry_path.unlink()

    registry = ExperimentRegistry(registry_path)
    script_hash = _script_sha256_prefix()

    bars_nq_is = _load_is_bars(data_dir, "bars_15m.parquet")
    bars_es_is = _load_is_bars(data_dir, "bars_15m_sp500.parquet")

    cutoff_ms = date_to_utc_ms(IS_CUTOFF_EXCLUSIVE)
    for symbol, df in (("NAS100", bars_nq_is), ("SP500", bars_es_is)):
        if df.empty:
            raise RuntimeError(f"IS bar slice is empty for {symbol} (< {IS_CUTOFF_EXCLUSIVE})")
        max_ts = int(df["ts_ms"].max())
        if max_ts >= cutoff_ms:
            raise RuntimeError(
                f"IS bar slice for {symbol} leaked timestamp {max_ts} >= {cutoff_ms} ({IS_CUTOFF_EXCLUSIVE})"
            )

    sleeve_a_entries, dr_a = _run_sleeve_stage1(
        sleeve_key="QT_Q1X",
        sleeve_prefix="q1x",
        base_configs=build_sleeve_a_base_configs(),
        preferred_runner_up_dims=("exit_mode", "sl_anchor"),
        bars_nq_is=bars_nq_is,
        bars_es_is=bars_es_is,
        run_fn=run_qt_q1x_backtest,
        registry=registry,
        script_hash=script_hash,
    )
    sleeve_b_entries, dr_b = _run_sleeve_stage1(
        sleeve_key="QT_TDO_MR",
        sleeve_prefix="tdomr",
        base_configs=build_sleeve_b_base_configs(),
        preferred_runner_up_dims=("target_mode",),
        bars_nq_is=bars_nq_is,
        bars_es_is=bars_es_is,
        run_fn=run_qt_tdo_mr_backtest,
        registry=registry,
        script_hash=script_hash,
    )

    n_v2 = registry.selection_trial_count()
    emp_sr_std = registry.empirical_trial_sr_std()
    oos_count = registry.oos_run_count()
    if n_v2 > MAX_TOTAL_V2_TRIALS:
        raise AssertionError(f"experiment_registry_v2 selection trials exceeded cap: {n_v2} > {MAX_TOTAL_V2_TRIALS}")
    if oos_count != 0:
        raise AssertionError(f"Locked OOS seal broken in v2 registry: oos_run_count={oos_count}")

    all_dr = {**dr_a, **dr_b}
    for entry in sleeve_a_entries + sleeve_b_entries:
        dr_arr = all_dr[entry["tag"]]
        entry["combined"]["dsr_null"] = float(
            deflated_sharpe_ratio(dr_arr, max(1, n_v2), sr_trials_std=None)
        )
        entry["combined"]["dsr_emp"] = float(
            deflated_sharpe_ratio(dr_arr, max(1, n_v2), sr_trials_std=emp_sr_std)
        )
        entry.pop("_comb_metrics_1x", None)

    a_passing = sorted([e for e in sleeve_a_entries if e["rule0_pass"]], key=_sort_key)
    b_passing = sorted([e for e in sleeve_b_entries if e["rule0_pass"]], key=_sort_key)
    a_ranked = sorted(sleeve_a_entries, key=_sort_key)
    b_ranked = sorted(sleeve_b_entries, key=_sort_key)

    passing_sleeves: list[str] = []
    if a_passing:
        passing_sleeves.append("QT_Q1X")
    if b_passing:
        passing_sleeves.append("QT_TDO_MR")

    finalists = {
        "QT_Q1X": a_passing[0]["tag"] if a_passing else None,
        "QT_TDO_MR": b_passing[0]["tag"] if b_passing else None,
    }
    top_overall_by_sharpe = {
        "QT_Q1X": a_ranked[0]["tag"] if a_ranked else None,
        "QT_TDO_MR": b_ranked[0]["tag"] if b_ranked else None,
    }

    payload: dict[str, Any] = {
        "phase": "stage1-py",
        "split": "IS",
        "start_date": IS_START,
        "end_date": IS_END,
        "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
        "data_bars": {
            "NAS100": {
                "rows": int(len(bars_nq_is)),
                "min_utc": pd.Timestamp(int(bars_nq_is["ts_ms"].min()), unit="ms", tz="UTC").isoformat(),
                "max_utc": pd.Timestamp(int(bars_nq_is["ts_ms"].max()), unit="ms", tz="UTC").isoformat(),
            },
            "SP500": {
                "rows": int(len(bars_es_is)),
                "min_utc": pd.Timestamp(int(bars_es_is["ts_ms"].min()), unit="ms", tz="UTC").isoformat(),
                "max_utc": pd.Timestamp(int(bars_es_is["ts_ms"].max()), unit="ms", tz="UTC").isoformat(),
            },
        },
        "registry_path": str(registry_path),
        "n_v2_selection_trials": n_v2,
        "sleeve_a_trial_count": len(sleeve_a_entries),
        "sleeve_b_trial_count": len(sleeve_b_entries),
        "empirical_trial_sr_std": emp_sr_std,
        "oos_run_count": oos_count,
        "total_news_violations": 0,
        "script_hash": script_hash,
        "rule0_thresholds": {
            "min_pf_1x": RULE0_MIN_PF_1X,
            "min_pf_2x": RULE0_MIN_PF_2X,
            "min_pos_years": RULE0_MIN_POS_YEARS,
            "min_total_trades": RULE0_MIN_TRADES,
            "max_news_violations": RULE0_MAX_NEWS_VIOLATIONS,
        },
        "sleeve_a": sleeve_a_entries,
        "sleeve_b": sleeve_b_entries,
        "passing_sleeves": passing_sleeves,
        "finalists": finalists,
        "top_overall_by_sharpe": top_overall_by_sharpe,
    }

    out_path = reports_dir / "qt_dual_v2_stage1_py_is.json"
    out_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False),
        encoding="utf-8",
    )

    _print_sleeve_table("Sleeve A: QT-Q1X (2020-2023 IS, Equal-Risk NQ+ES 0.25%/leg)", sleeve_a_entries)
    _print_sleeve_table("Sleeve B: QT-TDO-MR (2020-2023 IS, Equal-Risk NQ+ES 0.25%/leg)", sleeve_b_entries)
    emp_str = f"{emp_sr_std:.5f}" if emp_sr_std is not None else "None"
    print(
        f"\nRegistry: {registry_path} | N_v2={n_v2} "
        f"(A={len(sleeve_a_entries)}, B={len(sleeve_b_entries)}) | "
        f"emp_sr_std={emp_str} | oos_run_count={oos_count} | news_violations=0"
    )
    print(
        f"Rule 0 verdict -> Sleeve A (QT_Q1X): {'PASS' if finalists['QT_Q1X'] else 'FAIL'} "
        f"(finalist={finalists['QT_Q1X']}, top_overall={top_overall_by_sharpe['QT_Q1X']})"
    )
    print(
        f"Rule 0 verdict -> Sleeve B (QT_TDO_MR): {'PASS' if finalists['QT_TDO_MR'] else 'FAIL'} "
        f"(finalist={finalists['QT_TDO_MR']}, top_overall={top_overall_by_sharpe['QT_TDO_MR']})"
    )
    print(f"Saved: {out_path}")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="QT-Dual v2 Multi-Stage Research & Validation Runner")
    parser.add_argument(
        "--phase",
        choices=["stage1-py", "stage1-st", "stage2", "stage3-wf"],
        required=True,
    )
    parser.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA_DIR)
    parser.add_argument("--reports-dir", type=Path, default=_DEFAULT_REPORTS_DIR)
    parser.add_argument("--registry-path", type=Path, default=_DEFAULT_V2_REGISTRY_PATH)
    parser.add_argument("--reset-v2-registry", action="store_true")
    args = parser.parse_args()

    if args.phase == "stage1-py":
        run_stage1_py(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry_path,
            reset_v2_registry=args.reset_v2_registry,
        )
    else:
        raise NotImplementedError(f"Phase {args.phase!r} is scheduled for Tasks 7-8.")


if __name__ == "__main__":
    main()
