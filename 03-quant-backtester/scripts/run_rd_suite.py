"""Reproducible Controlled Scientific R&D Suite (Milestones 2 & 3).

Strict data guardrails:
- Milestone 2 operates exclusively on IS (2020-01-01..2023-12-31, with 2019-12-31 warmup).
- Milestone 3 evaluates frozen candidates on IS plateau (2020-2023) + WF (2024) + optional
  StrategyTune multi-broker parity (2024 icmarkets & pepperstone).
- Locked OOS (2025-01-01..2026-12-20) is NEVER touched by this script.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, fields, replace
from datetime import date, datetime, timedelta, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.data_loader import load_or_build_parquet
from quant_lab.engine.sessions import _civil_from_days
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import (
    _build_equity_figure,
    _build_plateau_figure,
    _build_prop_figure,
    _fmt_num,
    _fmt_pct,
    _render_html_table,
    _render_md_table,
    evaluate_promotion_gates,
    generate_tearsheet,
)
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import PropSimSummary, PropSimulator
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.validation.sensitivity import run_sensitivity_grid
from quant_lab.validation.walk_forward import (
    run_quarterly_walk_forward,
    run_rolling_refit_audit,
)

_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_DEFAULT_REGISTRY = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_DEFAULT_H1_SUMMARY = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "h1_m5_is_2020_2023_summary.json"
)
_STRATEGY_FILE = _PKG_ROOT / "quant_lab" / "strategies" / "ny_amdx.py"

_IS_START = "2020-01-01"
_IS_END = "2023-12-31"
_WARMUP_START = "2019-12-31"
_WF_START = "2024-01-01"
_WF_END = "2024-12-31"

_SUMMARY_EXCLUDE = {"by_grade", "by_session", "by_trade_num"}
_VALID_STRATEGY_FIELDS = {f.name for f in fields(StrategyConfig)}

# Single-factor controlled ablations relative to StrategyConfig() v1.0 defaults.
# Tuple format: (hypothesis_group, tag, overrides_dict)
SINGLE_FACTOR_ABLATIONS: list[tuple[str, str, dict[str, Any]]] = [
    # H2 — SL Cap Normalization
    ("H2", "m2_h2_fixed_30", {"sl_cap_mode": "fixed_pts", "max_sl_points": 30.0}),
    ("H2", "m2_h2_fixed_40", {"sl_cap_mode": "fixed_pts", "max_sl_points": 40.0}),
    ("H2", "m2_h2_fixed_60", {"sl_cap_mode": "fixed_pts", "max_sl_points": 60.0}),
    ("H2", "m2_h2_fixed_80_diag_cap", {"sl_cap_mode": "fixed_pts", "max_sl_points": 80.0}),
    ("H2", "m2_h2_pct_015", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0015}),
    ("H2", "m2_h2_pct_020", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0020}),
    ("H2", "m2_h2_pct_025", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0025}),
    ("H2", "m2_h2_pct_030", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0030}),
    ("H2", "m2_h2_atr_1_2", {"sl_cap_mode": "atr_h1", "sl_cap_atr_mult": 1.2}),
    ("H2", "m2_h2_atr_1_5", {"sl_cap_mode": "atr_h1", "sl_cap_atr_mult": 1.5}),
    ("H2", "m2_h2_atr_2_0", {"sl_cap_mode": "atr_h1", "sl_cap_atr_mult": 2.0}),
    # H3 — Session, Grade & Daily Cap Attribution
    ("H3", "m2_h3_ny_am_only", {"trade_ny_pm": False}),
    ("H3", "m2_h3_aplus_only", {"trade_b_setups": False}),
    ("H3", "m2_h3_max1_per_day", {"max_trades_per_day": 1}),
    ("H3", "m2_h3_aplus_ny_am", {"trade_b_setups": False, "trade_ny_pm": False}),
    (
        "H3",
        "m2_h3_aplus_ny_am_max1",
        {"trade_b_setups": False, "trade_ny_pm": False, "max_trades_per_day": 1},
    ),
    # H4 — HTF Liquidity & FVG Mechanics
    ("H4", "m2_h4_liq_ny_only", {"liquidity_consumption_mode": "ny_only"}),
    ("H4", "m2_h4_fractal_k2", {"fractal_k": 2}),
    ("H4", "m2_h4_fvg_ce50", {"fvg_mitigation_mode": "ce_50"}),
    # H5 — In-Trade Management
    ("H5", "m2_h5_be_1r", {"management_mode": "be_1r"}),
    ("H5", "m2_h5_be_1_5r", {"management_mode": "be_1_5r"}),
    ("H5", "m2_h5_partial_2r_be", {"management_mode": "partial_2r_be"}),
]

# Disciplined top-hypothesis synthesis (populated strictly from winning H2-H5 single factors).
# Winners: H2=pct_030 (+42.29R, PF 1.232), H3=aplus_only (+30.65R, PF 1.144),
# H4=fvg_ce50 (+10.74R, PF 1.071), H5=be_1r (+27.98R, PF 1.171; runner-up be_1_5r +27.01R, DD 7.67%).
SYNTHESIS_CONFIGS: list[tuple[str, str, dict[str, Any]]] = [
    (
        "SYN",
        "m2_syn_pct030_aplus",
        {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0030, "trade_b_setups": False},
    ),
    (
        "SYN",
        "m2_syn_pct030_aplus_be1r",
        {
            "sl_cap_mode": "pct_price",
            "sl_cap_pct": 0.0030,
            "trade_b_setups": False,
            "management_mode": "be_1r",
        },
    ),
    (
        "SYN",
        "m2_syn_pct030_aplus_be1_5r",
        {
            "sl_cap_mode": "pct_price",
            "sl_cap_pct": 0.0030,
            "trade_b_setups": False,
            "management_mode": "be_1_5r",
        },
    ),
    (
        "SYN",
        "m2_syn_pct030_aplus_ce50_be1r",
        {
            "sl_cap_mode": "pct_price",
            "sl_cap_pct": 0.0030,
            "trade_b_setups": False,
            "fvg_mitigation_mode": "ce_50",
            "management_mode": "be_1r",
        },
    ),
]


def _qt_day_date_str(qt_day_id: int) -> str:
    y, m, d = _civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def _date_to_utc_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def _strategy_sha256_prefix(length: int = 16) -> str:
    return hashlib.sha256(_STRATEGY_FILE.read_bytes()).hexdigest()[:length]


def _parse_risk_sweep(raw: str) -> tuple[float, ...]:
    vals = tuple(float(p.strip()) for p in raw.split(",") if p.strip())
    if not vals or any(v <= 0.0 for v in vals):
        raise ValueError(f"--risk-sweep must contain positive numbers, got {raw!r}")
    return vals


def _pick_best_prop(summaries: list[PropSimSummary]) -> PropSimSummary:
    return max(
        summaries,
        key=lambda s: (1 if s.passes_g4 else 0, s.combined_pass_rate - s.blowup_rate),
    )


def _level_family(kind: str) -> str:
    if kind in ("PDH", "PDL"):
        return "PDH/PDL"
    if kind in ("ASIA_H", "ASIA_L"):
        return "ASIA"
    if kind in ("LONDON_H", "LONDON_L"):
        return "LONDON"
    if kind in ("NY_Q1_H", "NY_Q1_L"):
        return "NY_Q1"
    if kind in ("NY_AM_H", "NY_AM_L"):
        return "NY_AM"
    if kind.startswith("H1_FVG"):
        return "H1_FVG"
    if kind.startswith("H1_SWING"):
        return "H1_SWING"
    if kind.startswith("H4_SWING"):
        return "H4_SWING"
    return kind or "UNKNOWN"


def _subset_diag_stats(trades: list[TradeRecord]) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "pf": 0.0,
            "avg_r": 0.0,
            "total_r": 0.0,
            "net_pnl": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "avg_sl_pts": 0.0,
        }
    wins_list = [t for t in trades if t.pnl_usd > 0.0]
    loss_list = [t for t in trades if t.pnl_usd < 0.0]
    gp = sum(t.pnl_usd for t in wins_list)
    gl = abs(sum(t.pnl_usd for t in loss_list))
    pf = float(gp / gl) if gl > 0.0 else (math.inf if gp > 0.0 else 0.0)
    total_r = float(sum(t.realized_r for t in trades))
    return {
        "trades": n,
        "wins": len(wins_list),
        "losses": len(loss_list),
        "win_rate": len(wins_list) / n,
        "pf": pf,
        "avg_r": total_r / n,
        "total_r": total_r,
        "net_pnl": float(sum(t.pnl_usd for t in trades)),
        "avg_win_r": (
            float(sum(t.realized_r for t in wins_list) / len(wins_list)) if wins_list else 0.0
        ),
        "avg_loss_r": (
            float(sum(t.realized_r for t in loss_list) / len(loss_list)) if loss_list else 0.0
        ),
        "avg_sl_pts": float(sum(t.sl_points for t in trades) / n),
    }


def _group_diag(trades: list[TradeRecord], key_fn: Any) -> list[tuple[str, dict[str, Any]]]:
    buckets: dict[str, list[TradeRecord]] = defaultdict(list)
    for t in trades:
        buckets[str(key_fn(t))].append(t)
    rows = [(k, _subset_diag_stats(v)) for k, v in buckets.items()]
    rows.sort(key=lambda item: item[1]["total_r"], reverse=True)
    return rows


def _sl_quartile_groups(trades: list[TradeRecord]) -> list[tuple[str, dict[str, Any]]]:
    if not trades:
        return []
    sl_vals = np.array([float(t.sl_points) for t in trades], dtype=float)
    q25, q50, q75 = np.quantile(sl_vals, [0.25, 0.50, 0.75])
    labels = [
        f"Q1 (<={q25:.1f} pts)",
        f"Q2 ({q25:.1f}–{q50:.1f} pts)",
        f"Q3 ({q50:.1f}–{q75:.1f} pts)",
        f"Q4 (>{q75:.1f} pts)",
    ]
    buckets: dict[str, list[TradeRecord]] = {lbl: [] for lbl in labels}
    for t in trades:
        v = float(t.sl_points)
        if v <= q25:
            buckets[labels[0]].append(t)
        elif v <= q50:
            buckets[labels[1]].append(t)
        elif v <= q75:
            buckets[labels[2]].append(t)
        else:
            buckets[labels[3]].append(t)
    return [(lbl, _subset_diag_stats(buckets[lbl])) for lbl in labels]


def _entry_ny_hour_label(ts_ms: int) -> str:
    from quant_lab.engine.sessions import get_us_eastern_offset

    ts_sec = ts_ms // 1000
    ny_sec = ts_sec + get_us_eastern_offset(ts_sec) * 3600
    ny_sec_in_day = ny_sec % 86400
    h = ny_sec_in_day // 3600
    m = (ny_sec_in_day % 3600) // 60
    bucket_m = (m // 30) * 30
    return f"{h:02d}:{bucket_m:02d} NY"


def _compute_deep_attribution(
    trades: list[TradeRecord],
    bars_upto: pd.DataFrame,
) -> dict[str, Any]:
    year_rows = sorted(
        _group_diag(trades, lambda t: _civil_from_days(t.qt_day_id)[0]),
        key=lambda item: item[0],
    )
    half_hour_rows = sorted(
        _group_diag(trades, lambda t: _entry_ny_hour_label(t.entry_ts_ms)),
        key=lambda item: item[0],
    )
    from quant_lab.engine.sessions import _civil_from_days as _cfd

    dow_order = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
    dow_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    dow_rows = sorted(
        _group_diag(
            trades,
            lambda t: dow_names[date(*_cfd(t.qt_day_id)).weekday()],
        ),
        key=lambda item: dow_order.get(item[0], 9),
    )

    eod_trades = [t for t in trades if t.exit_reason == "EOD_FLAT"]
    eod_by_session = _group_diag(eod_trades, lambda t: t.session_block)
    mfe_ge_2r_eod = sum(
        1 for t in eod_trades if t.sl_points > 0.0 and (t.mfe_pts / t.sl_points) >= 2.0
    )
    mfe_ge_1_5r_non_tp = sum(
        1
        for t in trades
        if t.exit_reason != "TP" and t.sl_points > 0.0 and (t.mfe_pts / t.sl_points) >= 1.5
    )
    mfe_ge_2r_sl = sum(
        1
        for t in trades
        if t.exit_reason == "SL" and t.sl_points > 0.0 and (t.mfe_pts / t.sl_points) >= 2.0
    )

    return {
        "reaction_family": _group_diag(trades, lambda t: _level_family(t.htf_reaction_kind)),
        "reaction_exact": _group_diag(trades, lambda t: t.htf_reaction_kind),
        "target_family": _group_diag(trades, lambda t: _level_family(t.target_kind)),
        "target_exact": _group_diag(trades, lambda t: t.target_kind),
        "exit_reason": _group_diag(trades, lambda t: t.exit_reason),
        "eod_by_session": eod_by_session,
        "session_block": _group_diag(trades, lambda t: t.session_block),
        "grade": _group_diag(trades, lambda t: t.grade),
        "trade_num_in_day": sorted(
            _group_diag(trades, lambda t: t.trade_num_in_day), key=lambda item: item[0]
        ),
        "side": _group_diag(trades, lambda t: t.side),
        "year": year_rows,
        "dow": dow_rows,
        "ny_30m_entry": half_hour_rows,
        "sl_quartiles": _sl_quartile_groups(trades),
        "mfe_diagnostics": {
            "eod_count": len(eod_trades),
            "eod_mfe_ge_2r": mfe_ge_2r_eod,
            "non_tp_mfe_ge_1_5r": mfe_ge_1_5r_non_tp,
            "sl_after_mfe_ge_2r": mfe_ge_2r_sl,
        },
        "regimes": compute_regime_attribution(trades, bars=bars_upto),
    }


def _load_is_bars(data_dir: Path) -> pd.DataFrame:
    assert_range_allowed(_IS_START, _IS_END)
    bars = load_or_build_parquet(15, data_dir, start=_WARMUP_START, end=_IS_END)
    end_excl_ms = _date_to_utc_ms(date.fromisoformat(_IS_END) + timedelta(days=1))
    return bars.loc[bars["ts_ms"] < end_excl_ms].reset_index(drop=True)


def _run_variant(
    bars_upto: pd.DataFrame,
    cfg: StrategyConfig,
    cost_cfg: CostConfig,
    *,
    start: str,
    end: str,
    starting_balance: float,
    selection_trials: int,
) -> tuple[BacktestResult, list[TradeRecord], dict[str, Any], dict[str, int], pd.Series]:
    res = BacktestSimulator(cfg, cost_cfg, starting_balance=starting_balance).run(bars_upto)
    trades = [t for t in res.trades if start <= _qt_day_date_str(t.qt_day_id) <= end]
    skipped_in_range = [e for e in res.skipped if start <= _qt_day_date_str(e.qt_day_id) <= end]
    skip_counts = dict(Counter(e.reason for e in skipped_in_range))
    daily_returns = build_daily_returns_from_trades(
        trades, starting_balance, start_date=start, end_date=end
    )
    metrics = compute_metrics(
        trades,
        daily_returns,
        starting_balance=starting_balance,
        selection_trials=selection_trials,
    )
    return res, trades, metrics, skip_counts, daily_returns


def _flat_metrics(metrics: dict[str, Any], **extra: Any) -> dict[str, Any]:
    out = {k: v for k, v in metrics.items() if k not in _SUMMARY_EXCLUDE}
    out.update(extra)
    return out


def _log_h1_if_needed(
    registry: ExperimentRegistry,
    existing_tags: set[str],
    h1_path: Path,
    script_hash: str,
) -> dict[str, Any] | None:
    if not h1_path.exists():
        return None
    h1_data = json.loads(h1_path.read_text(encoding="utf-8"))
    tag = "m2_h1_m5_strategytune_is"
    if tag not in existing_tags:
        totals = h1_data["totals"]
        years = h1_data["years"]
        neg_years = sum(1 for y in years if float(y["totalPnlUsd"]) < 0.0)
        registry.log_run(
            run_type="selection",
            split="IS",
            tag=tag,
            script_hash=script_hash,
            params={
                "source": "strategytune_icmarkets",
                "script_id": h1_data.get("script_id"),
                "script_version": h1_data.get("script_version"),
                "timeframe_minutes": h1_data.get("interval_minutes", 5),
                "inputs": h1_data.get("inputs", {}),
                "start": _IS_START,
                "end": _IS_END,
                "data_provider": h1_data.get("data_provider", "icmarkets"),
            },
            metrics={
                "total_trades": int(totals["trades"]),
                "wins": int(totals["wins"]),
                "losses": int(totals["losses"]),
                "win_rate": float(totals["winRate"]),
                "net_pnl_usd": float(totals["totalPnlUsd"]),
                "return_pct": float(totals["totalPnlUsd"])
                / float(h1_data.get("starting_balance_usd", 100_000.0))
                * 100.0,
                "negative_years": neg_years,
                "verdict": totals.get("verdict", "REJECTED"),
            },
        )
        existing_tags.add(tag)
    return h1_data


def _diag_rows_to_table(rows: list[tuple[str, dict[str, Any]]]) -> list[list[str]]:
    out: list[list[str]] = []
    for label, s in rows:
        out.append(
            [
                label,
                str(s["trades"]),
                f"{s['wins']}/{s['losses']}",
                _fmt_pct(s["win_rate"]),
                _fmt_num(s["pf"]),
                _fmt_num(s["avg_r"], 3),
                _fmt_num(s["total_r"]),
                _fmt_num(s["net_pnl"]),
                _fmt_num(s["avg_win_r"]),
                _fmt_num(s["avg_loss_r"]),
                _fmt_num(s["avg_sl_pts"], 1),
            ]
        )
    return out


def _build_m2_comparison_chart(records: list[dict[str, Any]]) -> go.Figure:
    labels = [r["tag"].replace("m2_", "") for r in records]
    total_rs = [float(r["metrics"]["total_r"]) for r in records]
    pfs = [float(r["metrics"]["profit_factor"]) for r in records]
    colors = [
        "#16a34a" if r_val > 0 else "#dc2626" for r_val in total_rs
    ]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=labels,
            y=total_rs,
            name="Total R (IS 2020–2023)",
            marker_color=colors,
            text=[f"PF {pf:.2f}" for pf in pfs],
            textposition="outside",
        )
    )
    fig.add_hline(y=0.0, line_color="#334155", line_width=1)
    fig.update_layout(
        title="Milestone 2 — Controlled IS Ablations (Total R & Profit Factor, 2020–2023)",
        template="plotly_white",
        height=440,
        margin=dict(l=55, r=25, t=55, b=135),
        yaxis_title="Total R",
        xaxis_tickangle=-40,
    )
    return fig


def _build_attribution_chart(title: str, rows: list[tuple[str, dict[str, Any]]]) -> go.Figure:
    labels = [k for k, _ in rows]
    vals = [float(s["total_r"]) for _, s in rows]
    colors = ["#16a34a" if v > 0 else "#dc2626" for v in vals]
    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=vals,
                marker_color=colors,
                text=[f"n={s['trades']}" for _, s in rows],
                textposition="outside",
            )
        ]
    )
    fig.add_hline(y=0.0, line_color="#334155", line_width=1)
    fig.update_layout(
        title=title,
        template="plotly_white",
        height=340,
        margin=dict(l=55, r=25, t=50, b=80),
        yaxis_title="Total R",
    )
    return fig


def _candidate_rank_key(r: dict[str, Any]) -> tuple[float, float, float]:
    """Disciplined ranking: prefer meaningful sample (>=100 trades), then E[R], PF, Sharpe."""
    m = r["metrics"]
    trades = int(m["total_trades"])
    sample_ok = 1.0 if trades >= 100 else 0.0
    return (sample_ok, float(m["total_r"]), float(m["profit_factor"]))


def _run_milestone2(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    reports_dir = Path(args.reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry = ExperimentRegistry(Path(args.registry))
    script_hash = _strategy_sha256_prefix()
    risk_sweep = _parse_risk_sweep(args.risk_sweep)
    starting_balance = float(args.starting_balance)

    existing_records = registry.load_all()
    existing_tags = {str(r.get("tag", "")) for r in existing_records}

    print(f"[M2] Loading IS bars ({_WARMUP_START}..{_IS_END}) from {data_dir} ...")
    bars_upto = _load_is_bars(data_dir)
    print(f"[M2] Loaded {len(bars_upto):,} M15 bars (strictly < 2024-01-01). script_hash={script_hash}")

    # 1. Log H1 (StrategyTune real ticks M5 IS 2020-2023) as a selection trial once.
    h1_data = _log_h1_if_needed(registry, existing_tags, Path(args.h1_summary), script_hash)

    cost_1x = CostConfig(stress_multiplier=1.0)
    cost_2x = CostConfig(stress_multiplier=2.0)
    base_cfg = StrategyConfig()

    # 2. Re-run v1.0 baseline in-memory (already logged as milestone1_v1_baseline_is; do NOT duplicate).
    _, base_trades, base_metrics, base_skips, base_daily = _run_variant(
        bars_upto,
        base_cfg,
        cost_1x,
        start=_IS_START,
        end=_IS_END,
        starting_balance=starting_balance,
        selection_trials=max(1, registry.selection_trial_count()),
    )
    print(
        f"[M2] Baseline v1.0 (not re-logged): trades={base_metrics['total_trades']} "
        f"WR={base_metrics['win_rate']*100:.1f}% PF={base_metrics['profit_factor']:.3f} "
        f"TotalR={base_metrics['total_r']:+.2f} NetPnL=${base_metrics['net_pnl_usd']:+,.2f}"
    )

    all_results: list[dict[str, Any]] = [
        {
            "group": "Baseline",
            "tag": "v1_0_baseline",
            "overrides": {},
            "cfg": base_cfg,
            "trades": base_trades,
            "metrics": base_metrics,
            "daily_returns": base_daily,
            "skips": base_skips,
            "stress2x_pf": None,
            "prop_summaries": None,
        }
    ]

    # 3. Single-factor H2-H5 ablations + optional synthesis combinations
    plan: list[tuple[str, str, dict[str, Any]]] = list(SINGLE_FACTOR_ABLATIONS)
    if args.phase == "all":
        plan.extend(SYNTHESIS_CONFIGS)

    for group, tag, overrides in plan:
        for k in overrides:
            if k not in _VALID_STRATEGY_FIELDS:
                raise ValueError(f"Unknown StrategyConfig override field: {k!r}")
        cfg = replace(base_cfg, **overrides)
        n_before = registry.selection_trial_count()
        n_eval = max(1, n_before + (0 if tag in existing_tags else 1))
        _, trades, metrics, skips, daily = _run_variant(
            bars_upto,
            cfg,
            cost_1x,
            start=_IS_START,
            end=_IS_END,
            starting_balance=starting_balance,
            selection_trials=n_eval,
        )
        if tag not in existing_tags:
            registry.log_run(
                run_type="selection",
                split="IS",
                tag=tag,
                script_hash=script_hash,
                params={
                    **asdict(cfg),
                    **asdict(cost_1x),
                    "hypothesis_group": group,
                    "overrides": overrides,
                    "start": _IS_START,
                    "end": _IS_END,
                    "warmup_start": _WARMUP_START,
                },
                metrics=_flat_metrics(metrics, skips=skips),
            )
            existing_tags.add(tag)

        print(
            f"[M2] {group:5s} | {tag:28s} | n={metrics['total_trades']:4d} "
            f"WR={metrics['win_rate']*100:4.1f}% PF={metrics['profit_factor']:.3f} "
            f"E[R]={metrics['expectancy_r']:+.3f} R={metrics['total_r']:+7.2f} "
            f"PnL=${metrics['net_pnl_usd']:+10,.2f} DD={metrics['max_dd_pct']:5.2f}% "
            f"AvgSL={metrics['avg_sl_pts']:5.1f} skipW={skips.get('SL_TOO_WIDE', 0):4d}"
        )
        all_results.append(
            {
                "group": group,
                "tag": tag,
                "overrides": overrides,
                "cfg": cfg,
                "trades": trades,
                "metrics": metrics,
                "daily_returns": daily,
                "skips": skips,
                "stress2x_pf": None,
                "prop_summaries": None,
            }
        )

    # 4. Recompute DSR using the TRUE cumulative selection trial count N from experiment_registry.jsonl.
    cum_n = max(1, registry.selection_trial_count())
    print(f"[M2] True cumulative selection trial count N = {cum_n}")
    for r in all_results:
        r["metrics"] = compute_metrics(
            r["trades"],
            r["daily_returns"],
            starting_balance=starting_balance,
            selection_trials=cum_n,
        )

    # 5. Deep attribution on baseline (pure diagnostic — zero selection trials)
    base_attr = _compute_deep_attribution(base_trades, bars_upto)

    # 6. Identify top 2 non-baseline IS candidates (prefer >= 100 trades) and run diagnostic checks
    non_base = [r for r in all_results if r["group"] != "Baseline"]
    ranked = sorted(non_base, key=_candidate_rank_key, reverse=True)
    top2 = ranked[:2]

    # Also compute diagnostic 2x stress + 10k Prop MC for baseline + top 2 candidates
    diag_targets: list[dict[str, Any]] = [all_results[0]] + [
        r for r in top2 if r["tag"] != all_results[0]["tag"]
    ]
    prop_sim = PropSimulator(
        PropConfig(
            starting_balance=starting_balance,
            n_simulations=args.n_simulations,
            seed=args.seed,
        )
    )

    top_attributions: dict[str, dict[str, Any]] = {"v1_0_baseline": base_attr}
    for r in diag_targets:
        tag = r["tag"]
        _, t_2x, m_2x, _, _ = _run_variant(
            bars_upto,
            r["cfg"],
            cost_2x,
            start=_IS_START,
            end=_IS_END,
            starting_balance=starting_balance,
            selection_trials=cum_n,
        )
        r["stress2x_pf"] = float(m_2x["profit_factor"])
        r["stress2x_metrics"] = m_2x
        r["prop_summaries"] = prop_sim.simulate_from_trades(r["trades"], risk_pcts=risk_sweep)
        if tag != "v1_0_baseline":
            top_attributions[tag] = _compute_deep_attribution(r["trades"], bars_upto)
        diag_tag = f"diag_stress2x_{tag}"
        if diag_tag not in existing_tags:
            registry.log_run(
                run_type="diagnostic",
                split="IS",
                tag=diag_tag,
                script_hash=script_hash,
                params={
                    **asdict(r["cfg"]),
                    **asdict(cost_2x),
                    "start": _IS_START,
                    "end": _IS_END,
                },
                metrics=_flat_metrics(m_2x, parent_tag=tag),
            )
            existing_tags.add(diag_tag)

        best_p = _pick_best_prop(r["prop_summaries"])
        print(
            f"[M2][DIAG] {tag:28s} | PF={r['metrics']['profit_factor']:.3f} "
            f"2xPF={r['stress2x_pf']:.3f} DSR(N={cum_n})={r['metrics']['deflated_sharpe_ratio']:.3f} "
            f"BestProp({best_p.risk_pct:.2f}%): pass={best_p.combined_pass_rate*100:.1f}% "
            f"blow={best_p.blowup_rate*100:.1f}% funded_blow={best_p.funded_trailing_blowup_rate*100:.1f}%"
        )

    # 7. Print compact diagnostic attribution for baseline + top candidate
    print("\n[M2][ATTR] Baseline v1.0 — By HTF Reaction Family:")
    for lbl, s in base_attr["reaction_family"]:
        print(
            f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print("[M2][ATTR] Baseline v1.0 — By Exit Reason:")
    for lbl, s in base_attr["exit_reason"]:
        print(
            f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print("[M2][ATTR] Baseline v1.0 — By Year:")
    for lbl, s in base_attr["year"]:
        print(
            f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print("[M2][ATTR] Baseline v1.0 — By SL Points Quartile:")
    for lbl, s in base_attr["sl_quartiles"]:
        print(
            f"  {lbl:20s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print("[M2][ATTR] Baseline v1.0 — By Target Family:")
    for lbl, s in base_attr["target_family"]:
        print(
            f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print("[M2][ATTR] Baseline v1.0 — By 30m NY Entry Bucket:")
    for lbl, s in base_attr["ny_30m_entry"]:
        print(
            f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
            f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
        )
    print(f"[M2][ATTR] Baseline MFE Diagnostics: {base_attr['mfe_diagnostics']}")
    print("[M2][ATTR] Baseline Skip Counts:", base_skips)

    # 4b. Also print compact summary for the top candidate attribution & yearly breakdown
    if top2:
        t1_tag = top2[0]["tag"]
        if t1_tag in top_attributions:
            t1_attr = top_attributions[t1_tag]
            print(f"\n[M2][ATTR] Top IS Candidate ({t1_tag}) — By Year:")
            for lbl, s in t1_attr["year"]:
                print(
                    f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
                    f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
                )
            print(f"[M2][ATTR] Top IS Candidate ({t1_tag}) — By HTF Reaction Family:")
            for lbl, s in t1_attr["reaction_family"]:
                print(
                    f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
                    f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
                )
            print(f"[M2][ATTR] Top IS Candidate ({t1_tag}) — By Exit Reason:")
            for lbl, s in t1_attr["exit_reason"]:
                print(
                    f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
                    f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
                )
            print(f"[M2][ATTR] Top IS Candidate ({t1_tag}) — By 30m NY Entry Bucket:")
            for lbl, s in t1_attr["ny_30m_entry"]:
                print(
                    f"  {lbl:10s} n={s['trades']:3d} W/L={s['wins']:2d}/{s['losses']:3d} "
                    f"WR={s['win_rate']*100:4.1f}% PF={s['pf']:.2f} avgR={s['avg_r']:+.3f} totR={s['total_r']:+6.2f}"
                )

    # 8. If phase == "ablations", stop cleanly before finalizing reports so synthesis configs can be inspected.
    if args.phase == "ablations":
        print("\n[M2] Completed --phase ablations. Inspect winners above before populating SYNTHESIS_CONFIGS.")
        return 0

    # 9. Generate tear sheet for top IS candidate
    top1 = top2[0]
    top1_gates = evaluate_promotion_gates(
        "IS",
        top1["metrics"],
        _pick_best_prop(top1["prop_summaries"]),
        stress2x_pf=float(top1["stress2x_pf"]),
        regimes=top_attributions[top1["tag"]]["regimes"],
    )
    ts_html, ts_md = generate_tearsheet(
        f"Milestone 2 Top IS Candidate — {top1['tag']}",
        reports_dir,
        trades=top1["trades"],
        metrics=top1["metrics"],
        prop_summaries=top1["prop_summaries"],
        regimes=top_attributions[top1["tag"]]["regimes"],
        gates=top1_gates,
    )
    print(f"[M2] Wrote top candidate tear sheet: {ts_md} | {ts_html}")

    # 10. Save structured JSON snapshot for downstream Milestone 3 & auditability
    summary_json_path = reports_dir / "milestone2_rd_summary.json"
    summary_payload = {
        "split": "IS",
        "range": f"{_IS_START}..{_IS_END}",
        "warmup_start": _WARMUP_START,
        "script_hash": script_hash,
        "cumulative_selection_trials": cum_n,
        "h1_strategytune": h1_data,
        "results": [
            {
                "group": r["group"],
                "tag": r["tag"],
                "overrides": r["overrides"],
                "metrics": _flat_metrics(r["metrics"]),
                "by_grade": r["metrics"].get("by_grade", {}),
                "by_session": r["metrics"].get("by_session", {}),
                "by_trade_num": r["metrics"].get("by_trade_num", {}),
                "skips": r["skips"],
                "stress2x_pf": r["stress2x_pf"],
                "prop_summaries": (
                    [asdict(s) for s in r["prop_summaries"]]
                    if r["prop_summaries"] is not None
                    else None
                ),
            }
            for r in all_results
        ],
        "top2_tags": [r["tag"] for r in top2],
        "attributions": {
            k: {ak: av for ak, av in v.items() if ak != "regimes"}
            for k, v in top_attributions.items()
        },
    }
    summary_json_path.write_text(json.dumps(summary_payload, indent=2, default=str), encoding="utf-8")

    # 11. Write comparative Markdown + standalone Plotly HTML report
    _write_milestone2_report(
        reports_dir=reports_dir,
        script_hash=script_hash,
        cum_n=cum_n,
        h1_data=h1_data,
        all_results=all_results,
        top2=top2,
        top_attributions=top_attributions,
        tearsheet_md=ts_md,
        tearsheet_html=ts_html,
    )
    print(f"[M2] Wrote Milestone 2 summary reports in {reports_dir}")
    return 0


def _write_milestone2_report(
    *,
    reports_dir: Path,
    script_hash: str,
    cum_n: int,
    h1_data: dict[str, Any] | None,
    all_results: list[dict[str, Any]],
    top2: list[dict[str, Any]],
    top_attributions: dict[str, dict[str, Any]],
    tearsheet_md: Path,
    tearsheet_html: Path,
) -> None:
    ablation_headers = [
        "Group",
        "Tag",
        "Trades",
        "W/L",
        "WR",
        "PF",
        "E[R]",
        "Total R",
        "Net PnL ($)",
        "Sharpe",
        "Max DD%",
        "Avg SL",
        "Skip Wide",
        f"DSR (N={cum_n})",
    ]
    ablation_rows: list[list[str]] = []
    for r in all_results:
        m = r["metrics"]
        ablation_rows.append(
            [
                r["group"],
                r["tag"],
                str(int(m["total_trades"])),
                f"{int(m['wins'])}/{int(m['losses'])}",
                _fmt_pct(m["win_rate"]),
                _fmt_num(m["profit_factor"], 3),
                _fmt_num(m["expectancy_r"], 3),
                _fmt_num(m["total_r"]),
                _fmt_num(m["net_pnl_usd"]),
                _fmt_num(m["sharpe_annual"]),
                _fmt_num(m["max_dd_pct"]),
                _fmt_num(m["avg_sl_pts"], 1),
                str(r["skips"].get("SL_TOO_WIDE", 0)),
                _fmt_num(m["deflated_sharpe_ratio"], 3),
            ]
        )

    top_headers = [
        "Candidate",
        "Trades",
        "WR",
        "PF (1x)",
        "PF (2x)",
        "E[R]",
        "Total R",
        "Net PnL ($)",
        "Max DD%",
        f"DSR (N={cum_n})",
        "Best Risk %",
        "Combined Pass",
        "Blowup",
        "Funded Blowup",
        "G4",
    ]
    diag_list = [all_results[0]] + [r for r in top2 if r["tag"] != all_results[0]["tag"]]
    top_rows: list[list[str]] = []
    prop_detail_rows: list[list[str]] = []
    for r in diag_list:
        m = r["metrics"]
        bp = _pick_best_prop(r["prop_summaries"])
        top_rows.append(
            [
                r["tag"],
                str(int(m["total_trades"])),
                _fmt_pct(m["win_rate"]),
                _fmt_num(m["profit_factor"], 3),
                _fmt_num(r["stress2x_pf"], 3),
                _fmt_num(m["expectancy_r"], 3),
                _fmt_num(m["total_r"]),
                _fmt_num(m["net_pnl_usd"]),
                _fmt_num(m["max_dd_pct"]),
                _fmt_num(m["deflated_sharpe_ratio"], 3),
                f"{bp.risk_pct:.2f}%",
                _fmt_pct(bp.combined_pass_rate),
                _fmt_pct(bp.blowup_rate),
                _fmt_pct(bp.funded_trailing_blowup_rate),
                "PASS" if bp.passes_g4 else "FAIL",
            ]
        )
        for s in r["prop_summaries"]:
            prop_detail_rows.append(
                [
                    r["tag"],
                    f"{s.risk_pct:.2f}%",
                    _fmt_pct(s.p1_pass_rate),
                    _fmt_pct(s.p2_pass_rate),
                    _fmt_pct(s.combined_pass_rate),
                    _fmt_pct(s.blowup_rate),
                    _fmt_pct(s.pass_rate_60d),
                    _fmt_num(s.median_days_to_pass, 0),
                    _fmt_pct(s.funded_trailing_blowup_rate),
                    f"{_fmt_num(s.funded_median_return_pct)}%",
                    "PASS" if s.passes_g4 else "FAIL",
                ]
            )

    h1_rows: list[list[str]] = []
    h1_summary_line = "H1 summary JSON not found."
    if h1_data is not None:
        for y in h1_data["years"]:
            h1_rows.append(
                [
                    str(y["year"]),
                    str(y["trades"]),
                    f"{y['wins']}/{y['losses']}",
                    _fmt_pct(y["wins"] / y["trades"] if y["trades"] else 0.0),
                    _fmt_num(y["totalPnlUsd"]),
                    _fmt_num(y["maxDrawdownUsd"]),
                    str(y["skippedSl"]),
                    str(y["eodFlats"]),
                ]
            )
        t = h1_data["totals"]
        h1_summary_line = (
            f"StrategyTune real IC Markets M5 ticks (2020–2023): **{t['trades']} trades** "
            f"({t['wins']}W / {t['losses']}L, **{t['winRate']*100:.1f}% WR**), "
            f"**${t['totalPnlUsd']:+,.2f}**, all 4 years negative → **REJECTED (keep Rule 4 on M15)**."
        )

    attr_headers = [
        "Bucket",
        "Trades",
        "W/L",
        "WR",
        "PF",
        "Avg R",
        "Total R",
        "Net PnL ($)",
        "Avg Win R",
        "Avg Loss R",
        "Avg SL",
    ]

    any_pass_gates = any(
        float(r["metrics"]["profit_factor"]) >= 1.40
        and float(r["metrics"]["deflated_sharpe_ratio"]) >= 0.95
        and _pick_best_prop(r["prop_summaries"]).passes_g4
        for r in top2
    )
    verdict_banner = (
        "At least one IS candidate clears PF >= 1.40, DSR >= 0.95, and Prop MC G4."
        if any_pass_gates
        else (
            "**NO IS candidate clears PF >= 1.40 / DSR >= 0.95 / Prop MC >= 85% pass.** "
            "Do NOT proceed blindly to WF tuning without reviewing the structural diagnostic leaks below."
        )
    )

    md_lines = [
        "# Milestone 2 — Controlled IS Ablations (H1–H5, `2020–2023` ONLY)",
        "",
        f"- **Split:** IS `{_IS_START}..{_IS_END}` (`{_WARMUP_START}` warmup; strictly `< 2024-01-01`; `2024` WF & `2025–2026` Locked OOS untouched)",
        f"- **Strategy Hash (`ny_amdx.py` SHA-256 prefix):** `{script_hash}`",
        f"- **True Cumulative Selection Trial Count (`N`):** `{cum_n}` (1 baseline + 1 H1 ST M5 + 11 H2 + 5 H3 + 3 H4 + 3 H5 + {len(SYNTHESIS_CONFIGS)} Synthesis)",
        f"- **Top Candidate Tear Sheet:** [{tearsheet_md.name}](file:///{tearsheet_md.as_posix()}) | [HTML](file:///{tearsheet_html.as_posix()})",
        "- **Strict Exclusions Enforced:** Zero Fib/OTE, zero extra indicators/oscillators, zero post-iFVG confirmations, zero non-NY 90m cycles, zero FVG-edge stops, zero H4 FVGs, zero PWH/PWL.",
        "",
        f"> **Honest Bottom Line:** {verdict_banner}",
        "",
        "## H1 — Refinement Timeframe (`M5` vs `M15`, StrategyTune Real IC Markets Ticks)",
        "",
        h1_summary_line,
        "",
        _render_md_table(
            ["Year", "Trades", "W/L", "WR", "Net PnL ($)", "Max DD ($)", "Skipped SL", "EOD Flats"],
            h1_rows,
        ),
        "",
        "## Controlled IS Ablation Table (H2–H5 & Synthesis, `2020–2023`)",
        "",
        _render_md_table(ablation_headers, ablation_rows),
        "",
        "## Baseline + Top 2 IS Candidates — Stress, DSR & Prop MC (10,000 Paths)",
        "",
        _render_md_table(top_headers, top_rows),
        "",
        "### Full Prop-Firm Monte Carlo Risk Sweep (`0.25% / 0.50% / 1.00%`)",
        "",
        _render_md_table(
            [
                "Candidate",
                "Risk %",
                "P1 Pass",
                "P2 (cond.)",
                "Combined Pass",
                "Blowup",
                "60d Pass",
                "Med Days",
                "Funded 126d Blowup",
                "Funded Med Ret",
                "G4",
            ],
            prop_detail_rows,
        ),
        "",
        "## Deep Diagnostic Attribution (`run_type=diagnostic` — Inspection Only)",
        "",
    ]

    for tag in [r["tag"] for r in diag_list]:
        attr = top_attributions[tag]
        mfe = attr["mfe_diagnostics"]
        md_lines.extend(
            [
                f"### `{tag}`",
                "",
                f"*MFE Diagnostics:* `EOD_FLAT={mfe['eod_count']}` (with `MFE >= 2R`: `{mfe['eod_mfe_ge_2r']}`), "
                f"`non-TP with MFE >= 1.5R`: `{mfe['non_tp_mfe_ge_1_5r']}`, "
                f"`SL after MFE >= 2R`: `{mfe['sl_after_mfe_ge_2r']}`.",
                "",
                "#### By HTF Reaction Family",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["reaction_family"])),
                "",
                "#### By Target Family",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["target_family"])),
                "",
                "#### By Exit Reason",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["exit_reason"])),
                "",
                "#### By Session Block / Grade / Trade #",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["session_block"])),
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["grade"])),
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["trade_num_in_day"])),
                "",
                "#### By Calendar Year",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["year"])),
                "",
                "#### By SL Points Quartile",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["sl_quartiles"])),
                "",
                "#### By 30-Minute NY Entry Window",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["ny_30m_entry"])),
                "",
                "#### By Side & Day of Week",
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["side"])),
                "",
                _render_md_table(attr_headers, _diag_rows_to_table(attr["dow"])),
                "",
            ]
        )

    md_path = reports_dir / "milestone2_rd_summary.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # Standalone HTML report with interactive Plotly charts
    comp_div = _build_m2_comparison_chart(all_results).to_html(
        full_html=False, include_plotlyjs=False
    )
    base_attr = top_attributions["v1_0_baseline"]
    react_div = _build_attribution_chart(
        "Baseline v1.0 — Total R by HTF Reaction Family (IS 2020–2023)",
        base_attr["reaction_family"],
    ).to_html(full_html=False, include_plotlyjs=False)
    exit_div = _build_attribution_chart(
        "Baseline v1.0 — Total R by Exit Reason (IS 2020–2023)",
        base_attr["exit_reason"],
    ).to_html(full_html=False, include_plotlyjs=False)
    slq_div = _build_attribution_chart(
        "Baseline v1.0 — Total R by SL Points Quartile (IS 2020–2023)",
        base_attr["sl_quartiles"],
    ).to_html(full_html=False, include_plotlyjs=False)
    tod_div = _build_attribution_chart(
        "Baseline v1.0 — Total R by 30m NY Entry Bucket (IS 2020–2023)",
        base_attr["ny_30m_entry"],
    ).to_html(full_html=False, include_plotlyjs=False)

    top_attr_html = ""
    for tag in [r["tag"] for r in diag_list]:
        attr = top_attributions[tag]
        mfe = attr["mfe_diagnostics"]
        top_attr_html += (
            f"<section><h2>Deep Attribution — {escape(tag)}</h2>"
            f"<p class='muted'>MFE diagnostics: EOD_FLAT={mfe['eod_count']} "
            f"(MFE&ge;2R: {mfe['eod_mfe_ge_2r']}), non-TP MFE&ge;1.5R: {mfe['non_tp_mfe_ge_1_5r']}, "
            f"SL after MFE&ge;2R: {mfe['sl_after_mfe_ge_2r']}</p>"
            f"<h3>By HTF Reaction Family</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['reaction_family']))}"
            f"<h3>By Target Family</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['target_family']))}"
            f"<h3>By Exit Reason</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['exit_reason']))}"
            f"<h3>By Session / Grade / Trade #</h3>"
            f"{_render_html_table(attr_headers, _diag_rows_to_table(attr['session_block']))}"
            f"{_render_html_table(attr_headers, _diag_rows_to_table(attr['grade']))}"
            f"{_render_html_table(attr_headers, _diag_rows_to_table(attr['trade_num_in_day']))}"
            f"<h3>By Calendar Year</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['year']))}"
            f"<h3>By SL Points Quartile</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['sl_quartiles']))}"
            f"<h3>By 30m NY Entry Bucket</h3>{_render_html_table(attr_headers, _diag_rows_to_table(attr['ny_30m_entry']))}"
            f"</section>"
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Milestone 2 — Controlled IS Ablations (H1–H5)</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 24px 32px; background: #f8fafc; color: #0f172a; line-height: 1.45; }}
    h1 {{ margin: 0 0 6px 0; font-size: 1.7rem; }}
    h2 {{ margin: 22px 0 10px 0; font-size: 1.2rem; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
    h3 {{ margin: 14px 0 6px 0; font-size: 0.98rem; color: #334155; }}
    section {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px 20px; margin-bottom: 18px; }}
    .banner {{ background: #fff7ed; border-left: 4px solid #ea580c; padding: 12px 16px; border-radius: 4px; margin: 14px 0; }}
    .chart-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 8px 0 12px 0; font-size: 0.84rem; }}
    th, td {{ border: 1px solid #e2e8f0; padding: 6px 8px; text-align: left; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    tr:nth-child(even) td {{ background: #f8fafc; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
    .badge-pass {{ background: #dcfce7; color: #166534; }}
    .badge-fail {{ background: #fee2e2; color: #991b1b; }}
    .muted {{ color: #64748b; font-size: 0.88rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Milestone 2 — Controlled IS Ablations (H1–H5)</h1>
    <p class="muted">IS {_IS_START}..{_IS_END} (warmup {_WARMUP_START}) | ny_amdx.py hash: {escape(script_hash)} | Cumulative Selection N = {cum_n} | WF 2024 &amp; Locked OOS 2025–2026 Untouched</p>
    <div class="banner">{escape(verdict_banner.replace('**', ''))}</div>
  </header>
  <section>
    <h2>H1 — M5 vs M15 (StrategyTune IC Markets Real Ticks)</h2>
    <p>{escape(h1_summary_line.replace('**', ''))}</p>
    {_render_html_table(["Year", "Trades", "W/L", "WR", "Net PnL ($)", "Max DD ($)", "Skipped SL", "EOD Flats"], h1_rows)}
  </section>
  <section>
    <h2>Controlled Ablations Comparison (H2–H5 &amp; Synthesis)</h2>
    {comp_div}
    {_render_html_table(ablation_headers, ablation_rows)}
  </section>
  <section>
    <h2>Baseline + Top 2 Candidates — Stress, DSR &amp; Prop MC</h2>
    {_render_html_table(top_headers, top_rows, status_col=14)}
    <h3>Full Prop-Firm MC Sweep</h3>
    {_render_html_table(["Candidate", "Risk %", "P1 Pass", "P2 (cond.)", "Combined Pass", "Blowup", "60d Pass", "Med Days", "Funded 126d Blowup", "Funded Med Ret", "G4"], prop_detail_rows, status_col=10)}
  </section>
  <section>
    <h2>Baseline v1.0 Diagnostic Charts</h2>
    <div class="chart-grid">
      <div>{react_div}</div>
      <div>{exit_div}</div>
      <div>{slq_div}</div>
      <div>{tod_div}</div>
    </div>
  </section>
  {top_attr_html}
</body>
</html>
"""
    html_path = reports_dir / "milestone2_rd_summary.html"
    html_path.write_text(html_doc, encoding="utf-8")


_DEFAULT_ST_RUNS_DIR = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
_DEFAULT_ST_C1_IC = _DEFAULT_ST_RUNS_DIR / "st_m3_c1_be1r_2024_icmarkets_trades.json"
_DEFAULT_ST_C1_PEP = _DEFAULT_ST_RUNS_DIR / "st_m3_c1_be1r_2024_pepperstone_trades.json"
_DEFAULT_ST_C2_IC = _DEFAULT_ST_RUNS_DIR / "st_m3_c2_be1_5r_2024_icmarkets_trades.json"
_DEFAULT_ST_C2_PEP = _DEFAULT_ST_RUNS_DIR / "st_m3_c2_be1_5r_2024_pepperstone_trades.json"

_M3_PARAM_AXES: dict[str, list[Any]] = {
    "sl_cap_pct": [0.0024, 0.0030, 0.0036],
    "reaction_lookback_bars": [6, 8, 10],
    "min_h1_fvg_pts": [1.6, 2.0, 2.4],
    "fractal_k": [1, 2],
}

_M3_REFIT_CANDIDATES: list[tuple[str, StrategyConfig]] = [
    ("v1_0_baseline", StrategyConfig()),
    ("pct_025", StrategyConfig(sl_cap_mode="pct_price", sl_cap_pct=0.0025)),
    ("pct_030", StrategyConfig(sl_cap_mode="pct_price", sl_cap_pct=0.0030)),
    ("fixed_40", StrategyConfig(sl_cap_mode="fixed_pts", max_sl_points=40.0)),
    ("aplus_only", StrategyConfig(trade_b_setups=False)),
    (
        "pct030_aplus",
        StrategyConfig(sl_cap_mode="pct_price", sl_cap_pct=0.0030, trade_b_setups=False),
    ),
    (
        "pct030_aplus_be1r",
        StrategyConfig(
            sl_cap_mode="pct_price",
            sl_cap_pct=0.0030,
            trade_b_setups=False,
            management_mode="be_1r",
        ),
    ),
    (
        "pct030_aplus_be1_5r",
        StrategyConfig(
            sl_cap_mode="pct_price",
            sl_cap_pct=0.0030,
            trade_b_setups=False,
            management_mode="be_1_5r",
        ),
    ),
]


def _compute_axis_marginals(grid_df: pd.DataFrame, param_axes: dict[str, list[Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for axis, values in param_axes.items():
        for val in values:
            sub = grid_df.loc[grid_df[axis] == val]
            if sub.empty:
                continue
            rows.append(
                [
                    axis,
                    str(val),
                    str(len(sub)),
                    f"{int(sub['passed'].sum())}/{len(sub)}",
                    _fmt_pct(float(sub["passed"].mean())),
                    _fmt_num(float(sub["profit_factor"].mean()), 3),
                    _fmt_num(float(sub["profit_factor"].min()), 3),
                    _fmt_num(float(sub["profit_factor"].max()), 3),
                    _fmt_num(float(sub["total_r"].mean()), 2),
                ]
            )
    return rows


def _analyze_st_export(
    path: Path,
    *,
    starting_balance: float,
    prop_sim: PropSimulator,
    risk_sweep: tuple[float, ...],
    selection_trials: int,
) -> dict[str, Any]:
    raw_trades = import_strategytune_trades(path, starting_balance=starting_balance)
    cost_1x = CostModel(CostConfig(stress_multiplier=1.0))
    cost_2x = CostModel(CostConfig(stress_multiplier=2.0))
    t_1x = cost_1x.apply_cost_overlay_to_trades(raw_trades, include_spread=False)
    t_2x = cost_2x.apply_cost_overlay_to_trades(raw_trades, include_spread=True)

    d_raw = build_daily_returns_from_trades(
        raw_trades, starting_balance, start_date=_WF_START, end_date="2024-12-30"
    )
    d_1x = build_daily_returns_from_trades(
        t_1x, starting_balance, start_date=_WF_START, end_date="2024-12-30"
    )
    d_2x = build_daily_returns_from_trades(
        t_2x, starting_balance, start_date=_WF_START, end_date="2024-12-30"
    )

    m_raw = compute_metrics(
        raw_trades, d_raw, starting_balance=starting_balance, selection_trials=selection_trials
    )
    m_1x = compute_metrics(
        t_1x, d_1x, starting_balance=starting_balance, selection_trials=selection_trials
    )
    m_2x = compute_metrics(
        t_2x, d_2x, starting_balance=starting_balance, selection_trials=selection_trials
    )
    prop_1x = prop_sim.simulate_from_trades(t_1x, risk_pcts=risk_sweep)
    risks = [float(t.risk_usd) for t in raw_trades]
    be_like_losses = sum(
        1 for t in raw_trades if t.pnl_usd <= 0.0 and -0.25 <= t.realized_r <= 0.05
    )
    small_be_wins = sum(
        1 for t in raw_trades if t.pnl_usd > 0.0 and 0.0 < t.realized_r <= 0.25
    )
    return {
        "path": path,
        "raw_trades": raw_trades,
        "trades_1x": t_1x,
        "trades_2x": t_2x,
        "metrics_raw": m_raw,
        "metrics_1x": m_1x,
        "metrics_2x": m_2x,
        "prop_1x": prop_1x,
        "risk_min": min(risks) if risks else 0.0,
        "risk_max": max(risks) if risks else 0.0,
        "be_like_losses": be_like_losses,
        "small_be_wins": small_be_wins,
    }


def _match_py_vs_st(
    py_trades: list[TradeRecord],
    st_trades: list[TradeRecord],
    *,
    max_entry_diff_ms: int = 30 * 60_000,
) -> dict[str, Any]:
    """Match Python M15 trades to StrategyTune tick trades to diagnose bar-vs-tick BE/SL shifts."""
    used_st: set[int] = set()
    matched: list[tuple[TradeRecord, TradeRecord]] = []
    unmatched_py: list[TradeRecord] = []

    for pt in py_trades:
        best_idx = -1
        best_diff = max_entry_diff_ms + 1
        for idx, st in enumerate(st_trades):
            if idx in used_st or st.side != pt.side:
                continue
            diff = abs(int(st.entry_ts_ms) - int(pt.entry_ts_ms))
            if diff <= max_entry_diff_ms and diff < best_diff:
                best_diff = diff
                best_idx = idx
        if best_idx >= 0:
            used_st.add(best_idx)
            matched.append((pt, st_trades[best_idx]))
        else:
            unmatched_py.append(pt)

    unmatched_st = [st for i, st in enumerate(st_trades) if i not in used_st]

    def _classify_outcome(t: TradeRecord) -> str:
        if t.exit_reason == "TP":
            return "TP"
        if t.exit_reason == "EOD_FLAT":
            return "EOD"
        if t.realized_r >= -0.25:
            return "BE_STOP"
        return "FULL_SL"

    transitions: Counter[str] = Counter()
    r_diffs: list[float] = []
    big_divergences: list[dict[str, Any]] = []
    for pt, st in matched:
        po = _classify_outcome(pt)
        so = _classify_outcome(st)
        transitions[f"PY:{po} -> ST:{so}"] += 1
        dr = float(st.realized_r) - float(pt.realized_r)
        r_diffs.append(dr)
        if abs(dr) >= 0.75:
            big_divergences.append(
                {
                    "date": _qt_day_date_str(pt.qt_day_id),
                    "side": pt.side,
                    "py_out": po,
                    "py_r": float(pt.realized_r),
                    "st_out": so,
                    "st_r": float(st.realized_r),
                    "delta_r": dr,
                }
            )
    big_divergences.sort(key=lambda x: x["delta_r"])
    return {
        "py_count": len(py_trades),
        "st_count": len(st_trades),
        "matched": len(matched),
        "unmatched_py": len(unmatched_py),
        "unmatched_st": len(unmatched_st),
        "sum_py_r_matched": float(sum(p.realized_r for p, _ in matched)),
        "sum_st_r_matched": float(sum(s.realized_r for _, s in matched)),
        "mean_delta_r": float(np.mean(r_diffs)) if r_diffs else 0.0,
        "transitions": dict(transitions.most_common()),
        "big_divergences": big_divergences,
    }


def _gate_table_rows(label: str, gates: dict[str, dict[str, Any]]) -> list[list[str]]:
    return [
        [
            label,
            gid,
            str(g.get("name", "")),
            str(g.get("status", "")),
            str(g.get("actual", "")),
            str(g.get("threshold", "")),
            str(g.get("detail", "")),
        ]
        for gid, g in gates.items()
    ]


def _run_milestone3(args: argparse.Namespace) -> int:
    """Frozen candidate validation: IS ±20% plateau + 2024 WF + rolling refit + ST broker parity."""
    data_dir = Path(args.data_dir)
    reports_dir = Path(args.reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry = ExperimentRegistry(Path(args.registry))
    script_hash = _strategy_sha256_prefix()
    risk_sweep = _parse_risk_sweep(args.risk_sweep)
    starting_balance = float(args.starting_balance)

    assert_range_allowed(_IS_START, _WF_END)
    bars_all = load_or_build_parquet(15, data_dir, start=_WARMUP_START, end=_WF_END)
    end_excl_ms = _date_to_utc_ms(date.fromisoformat(_WF_END) + timedelta(days=1))
    bars_all = bars_all.loc[bars_all["ts_ms"] < end_excl_ms].reset_index(drop=True)
    oos_ts_ms = _date_to_utc_ms(date(2025, 1, 1))
    if int((bars_all["ts_ms"] >= oos_ts_ms).sum()) > 0:
        raise RuntimeError("Locked OOS bar leaked into Milestone 3 dataset!")
    is_end_excl_ms = _date_to_utc_ms(date.fromisoformat(_IS_END) + timedelta(days=1))
    bars_is = bars_all.loc[bars_all["ts_ms"] < is_end_excl_ms].reset_index(drop=True)

    c1_tag = "m2_syn_pct030_aplus_be1r"
    c1_cfg = StrategyConfig(
        sl_cap_mode="pct_price",
        sl_cap_pct=0.0030,
        trade_b_setups=False,
        management_mode="be_1r",
    )
    c2_tag = "m2_syn_pct030_aplus_be1_5r"
    c2_cfg = StrategyConfig(
        sl_cap_mode="pct_price",
        sl_cap_pct=0.0030,
        trade_b_setups=False,
        management_mode="be_1_5r",
    )
    c0_tag = "m2_syn_pct030_aplus_sf"
    c0_cfg = StrategyConfig(
        sl_cap_mode="pct_price",
        sl_cap_pct=0.0030,
        trade_b_setups=False,
        management_mode="set_and_forget",
    )

    cost_1x = CostConfig(stress_multiplier=1.0)
    cost_2x = CostConfig(stress_multiplier=2.0)
    cum_n = max(1, registry.selection_trial_count())
    existing_rows = registry.load_all()
    existing_tags = {str(r.get("tag", "")) for r in existing_rows}
    g3_existing_count = sum(1 for r in existing_rows if r.get("tag") == "g3_sensitivity")

    prop_sim = PropSimulator(
        PropConfig(
            starting_balance=starting_balance,
            n_simulations=args.n_simulations,
            seed=args.seed,
        )
    )

    print(
        f"[M3] Loaded {len(bars_all):,} M15 bars (2019-12-31..2024-12-31, 0 OOS bars). "
        f"True cumulative selection N={cum_n}. script_hash={script_hash}"
    )

    # 1. Gate 3: IS ±20% Parameter Plateau Grid (strictly IS 2020-2023, diagnostic only)
    expected_cells = 1
    for vals in _M3_PARAM_AXES.values():
        expected_cells *= len(vals)
    print(f"[M3] Running Gate 3 IS plateau grid ({expected_cells} cells, diagnostic only)...")
    plateau = run_sensitivity_grid(
        bars_is,
        c1_cfg,
        cost_1x,
        start=_IS_START,
        end=_IS_END,
        param_axes=_M3_PARAM_AXES,
        starting_balance=starting_balance,
        registry=None if g3_existing_count >= expected_cells else registry,
    )
    axis_marginals = _compute_axis_marginals(plateau["grid_df"], _M3_PARAM_AXES)
    print(
        f"[M3] Gate 3 Plateau: {plateau['passing_cells']}/{plateau['total_cells']} cells "
        f"({plateau['plateau_pass_rate']*100:.1f}%) pass (PF>=1.20 & R>0) -> "
        f"{'PASS' if plateau['passes_g3'] else 'FAIL'}"
    )

    # 2. Quarterly Walk-Forward (2024) + IS (2020-2023) + Combined IS+WF (2020-2024)
    def _eval_full_candidate(tag: str, cfg: StrategyConfig) -> dict[str, Any]:
        wf_1x = run_quarterly_walk_forward(
            bars_all, cfg, cost_1x, year=2024, starting_balance=starting_balance
        )
        wf_2x = run_quarterly_walk_forward(
            bars_all, cfg, cost_2x, year=2024, starting_balance=starting_balance
        )
        _, is_trades_1x, is_m_1x, is_skips, _ = _run_variant(
            bars_is,
            cfg,
            cost_1x,
            start=_IS_START,
            end=_IS_END,
            starting_balance=starting_balance,
            selection_trials=cum_n,
        )
        _, is_trades_2x, is_m_2x, _, _ = _run_variant(
            bars_is,
            cfg,
            cost_2x,
            start=_IS_START,
            end=_IS_END,
            starting_balance=starting_balance,
            selection_trials=cum_n,
        )
        wf_trades_1x = wf_1x["year_trades"]
        wf_trades_2x = wf_2x["year_trades"]
        wf_daily_1x = build_daily_returns_from_trades(
            wf_trades_1x, starting_balance, start_date=_WF_START, end_date=_WF_END
        )
        wf_m_1x = compute_metrics(
            wf_trades_1x, wf_daily_1x, starting_balance=starting_balance, selection_trials=cum_n
        )
        wf_daily_2x = build_daily_returns_from_trades(
            wf_trades_2x, starting_balance, start_date=_WF_START, end_date=_WF_END
        )
        wf_m_2x = compute_metrics(
            wf_trades_2x, wf_daily_2x, starting_balance=starting_balance, selection_trials=cum_n
        )

        # Python 2024-01-01..2024-12-30 subset (matches ST leap-year 365d cap)
        wf_trades_365 = [
            t for t in wf_trades_1x if _WF_START <= _qt_day_date_str(t.qt_day_id) <= "2024-12-30"
        ]
        dec31_trades = [t for t in wf_trades_1x if _qt_day_date_str(t.qt_day_id) == "2024-12-31"]
        wf_daily_365 = build_daily_returns_from_trades(
            wf_trades_365, starting_balance, start_date=_WF_START, end_date="2024-12-30"
        )
        wf_m_365 = compute_metrics(
            wf_trades_365, wf_daily_365, starting_balance=starting_balance, selection_trials=cum_n
        )

        comb_trades_1x = is_trades_1x + wf_trades_1x
        comb_trades_2x = is_trades_2x + wf_trades_2x
        comb_daily_1x = build_daily_returns_from_trades(
            comb_trades_1x, starting_balance, start_date=_IS_START, end_date=_WF_END
        )
        comb_m_1x = compute_metrics(
            comb_trades_1x, comb_daily_1x, starting_balance=starting_balance, selection_trials=cum_n
        )
        comb_daily_2x = build_daily_returns_from_trades(
            comb_trades_2x, starting_balance, start_date=_IS_START, end_date=_WF_END
        )
        comb_m_2x = compute_metrics(
            comb_trades_2x, comb_daily_2x, starting_balance=starting_balance, selection_trials=cum_n
        )

        prop_is = prop_sim.simulate_from_trades(is_trades_1x, risk_pcts=risk_sweep)
        prop_wf = prop_sim.simulate_from_trades(wf_trades_1x, risk_pcts=risk_sweep)
        prop_comb = prop_sim.simulate_from_trades(comb_trades_1x, risk_pcts=risk_sweep)
        reg_is = compute_regime_attribution(is_trades_1x, bars=bars_is)
        reg_wf = compute_regime_attribution(wf_trades_1x, bars=bars_all)
        reg_comb = compute_regime_attribution(comb_trades_1x, bars=bars_all)

        print(
            f"[M3][WF] {tag:28s} | WF24: n={wf_m_1x['total_trades']:3d} WR={wf_m_1x['win_rate']*100:4.1f}% "
            f"PF={wf_m_1x['profit_factor']:.3f} 2xPF={wf_m_2x['profit_factor']:.3f} "
            f"R={wf_m_1x['total_r']:+6.2f} PnL=${wf_m_1x['net_pnl_usd']:+9,.2f} "
            f"Q+={wf_1x['profitable_quarters']}/4 | "
            f"IS+WF: n={comb_m_1x['total_trades']:3d} PF={comb_m_1x['profit_factor']:.3f} "
            f"2xPF={comb_m_2x['profit_factor']:.3f} R={comb_m_1x['total_r']:+6.2f} "
            f"DSR(N={cum_n})={comb_m_1x['deflated_sharpe_ratio']:.3f} "
            f"G7={reg_comb['max_year_r_share']*100:.1f}%({'PASS' if reg_comb['passes_g7'] else 'FAIL'})"
        )
        diag_tag = f"m3_wf_{tag}"
        if diag_tag not in existing_tags:
            registry.log_run(
                run_type="diagnostic",
                split="WF",
                tag=diag_tag,
                script_hash=script_hash,
                params={**asdict(cfg), **asdict(cost_1x), "start": _WF_START, "end": _WF_END},
                metrics=_flat_metrics(
                    wf_m_1x,
                    stress2x_pf=float(wf_m_2x["profit_factor"]),
                    is_wf_pf=float(comb_m_1x["profit_factor"]),
                    is_wf_2x_pf=float(comb_m_2x["profit_factor"]),
                    is_wf_dsr=float(comb_m_1x["deflated_sharpe_ratio"]),
                    profitable_quarters=int(wf_1x["profitable_quarters"]),
                    dec31_trade_count=len(dec31_trades),
                ),
            )
            existing_tags.add(diag_tag)

        return {
            "tag": tag,
            "cfg": cfg,
            "wf_1x": wf_1x,
            "wf_2x": wf_2x,
            "wf_m_1x": wf_m_1x,
            "wf_m_2x": wf_m_2x,
            "wf_m_365": wf_m_365,
            "wf_trades_365": wf_trades_365,
            "dec31_trades": dec31_trades,
            "is_trades_1x": is_trades_1x,
            "is_m_1x": is_m_1x,
            "is_m_2x": is_m_2x,
            "is_skips": is_skips,
            "comb_trades_1x": comb_trades_1x,
            "comb_m_1x": comb_m_1x,
            "comb_m_2x": comb_m_2x,
            "prop_is": prop_is,
            "prop_wf": prop_wf,
            "prop_comb": prop_comb,
            "reg_is": reg_is,
            "reg_wf": reg_wf,
            "reg_comb": reg_comb,
        }

    c1_eval = _eval_full_candidate(c1_tag, c1_cfg)
    c2_eval = _eval_full_candidate(c2_tag, c2_cfg)
    c0_eval = _eval_full_candidate(c0_tag, c0_cfg)

    # 3. Anchored Rolling-Refit Audit (2020-2024, 8 pre-registered candidates)
    print(f"[M3] Running anchored rolling-refit audit across {len(_M3_REFIT_CANDIDATES)} candidates...")
    refit_names = [name for name, _ in _M3_REFIT_CANDIDATES]
    refit_cfgs = [cfg for _, cfg in _M3_REFIT_CANDIDATES]
    refit = run_rolling_refit_audit(
        bars_all,
        refit_cfgs,
        cost_1x,
        starting_balance=starting_balance,
    )
    print(
        f"[M3][REFIT] WFE={refit['wfe']:.3f} | Mean IS Sharpe={refit['mean_is_sharpe']:.3f} "
        f"| Mean OOS Sharpe={refit['mean_oos_sharpe']:.3f} | "
        f"Stitched OOS: n={refit['stitched_oos_metrics']['total_trades']} "
        f"PF={refit['stitched_oos_metrics']['profit_factor']:.3f} "
        f"R={refit['stitched_oos_metrics']['total_r']:+.2f}"
    )
    refit_tag = "m3_rolling_refit_audit_2020_2024"
    if refit_tag not in existing_tags:
        registry.log_run(
            run_type="diagnostic",
            split="WF",
            tag=refit_tag,
            script_hash=script_hash,
            params={
                "candidates": refit_names,
                "start": _IS_START,
                "end": _WF_END,
                "note": "Folds 1-2 overlap IS-discovered candidates; Fold 3 (2024) is strictly post-selection.",
            },
            metrics=_flat_metrics(
                refit["stitched_oos_metrics"],
                wfe=float(refit["wfe"]),
                mean_is_sharpe=float(refit["mean_is_sharpe"]),
                mean_oos_sharpe=float(refit["mean_oos_sharpe"]),
                folds=[
                    {
                        "fold": f["fold"],
                        "oos_range": f"{f['oos_start']}..{f['oos_end']}",
                        "selected_tag": refit_names[f["selected_index"]],
                        "is_sharpe": float(f["is_metrics"]["sharpe_annual"]),
                        "oos_sharpe": float(f["oos_metrics"]["sharpe_annual"]),
                        "oos_pf": float(f["oos_metrics"]["profit_factor"]),
                        "oos_r": float(f["oos_metrics"]["total_r"]),
                        "wfe": float(f["wfe"]),
                    }
                    for f in refit["folds"]
                ],
            ),
        )
        existing_tags.add(refit_tag)

    # 4. Gate 6: Multi-Broker Tick Parity (2024 IC Markets vs Pepperstone, 4 staged JSONs)
    st_c1_ic_path = Path(args.st_icmarkets_json) if args.st_icmarkets_json else _DEFAULT_ST_C1_IC
    st_c1_pep_path = Path(args.st_pepperstone_json) if args.st_pepperstone_json else _DEFAULT_ST_C1_PEP
    st_c2_ic_path = Path(args.st_c2_icmarkets_json) if args.st_c2_icmarkets_json else _DEFAULT_ST_C2_IC
    st_c2_pep_path = Path(args.st_c2_pepperstone_json) if args.st_c2_pepperstone_json else _DEFAULT_ST_C2_PEP

    st_tag_map = {
        "c1_ic": ("m3_st_c1_be1r_2024_icmarkets", "icmarkets", c1_cfg),
        "c1_pep": ("m3_st_c1_be1r_2024_pepperstone", "pepperstone", c1_cfg),
        "c2_ic": ("m3_st_c2_be1_5r_2024_icmarkets", "icmarkets", c2_cfg),
        "c2_pep": ("m3_st_c2_be1_5r_2024_pepperstone", "pepperstone", c2_cfg),
    }

    st_results: dict[str, dict[str, Any]] = {}
    for key, pth in (
        ("c1_ic", st_c1_ic_path),
        ("c1_pep", st_c1_pep_path),
        ("c2_ic", st_c2_ic_path),
        ("c2_pep", st_c2_pep_path),
    ):
        if pth.exists():
            res_st = _analyze_st_export(
                pth,
                starting_balance=starting_balance,
                prop_sim=prop_sim,
                risk_sweep=risk_sweep,
                selection_trials=cum_n,
            )
            st_results[key] = res_st
            mr, m1, m2 = res_st["metrics_raw"], res_st["metrics_1x"], res_st["metrics_2x"]
            bp = _pick_best_prop(res_st["prop_1x"])
            st_tag, broker, st_cfg = st_tag_map[key]
            if st_tag not in existing_tags:
                registry.log_run(
                    run_type="diagnostic",
                    split="WF",
                    tag=st_tag,
                    script_hash=script_hash,
                    params={
                        **asdict(st_cfg),
                        "source": f"strategytune_{broker}",
                        "broker": broker,
                        "trades_json": str(pth.name),
                        "start": _WF_START,
                        "end": "2024-12-30",
                    },
                    metrics=_flat_metrics(
                        m1,
                        raw_pf=float(mr["profit_factor"]),
                        raw_net_pnl_usd=float(mr["net_pnl_usd"]),
                        stress2x_pf=float(m2["profit_factor"]),
                        stress2x_net_pnl_usd=float(m2["net_pnl_usd"]),
                        be_like_losses=int(res_st["be_like_losses"]),
                        small_be_wins=int(res_st["small_be_wins"]),
                    ),
                )
                existing_tags.add(st_tag)
            print(
                f"[M3][ST] {key:7s} | n={mr['total_trades']:2d} WR={mr['win_rate']*100:4.1f}% "
                f"RawPF={mr['profit_factor']:.3f} (${mr['net_pnl_usd']:+,.2f}) | "
                f"1xPF={m1['profit_factor']:.3f} (${m1['net_pnl_usd']:+,.2f}) | "
                f"2xPF={m2['profit_factor']:.3f} (${m2['net_pnl_usd']:+,.2f}) | "
                f"risk=${res_st['risk_min']:.0f}..${res_st['risk_max']:.0f} "
                f"BE_loss={res_st['be_like_losses']} BE_win={res_st['small_be_wins']} | "
                f"BestProp({bp.risk_pct:.2f}%): {bp.combined_pass_rate*100:.1f}%/{bp.blowup_rate*100:.1f}%/{bp.funded_trailing_blowup_rate*100:.1f}%"
            )

    def _pair_parity(ic_key: str, pep_key: str) -> dict[str, Any] | None:
        if ic_key not in st_results or pep_key not in st_results:
            return None
        ic_r, pep_r = st_results[ic_key], st_results[pep_key]
        n_ic = int(ic_r["metrics_1x"]["total_trades"])
        n_pep = int(pep_r["metrics_1x"]["total_trades"])
        diff_pct = abs(n_ic - n_pep) / max(1, max(n_ic, n_pep)) * 100.0
        ic_pf_raw = float(ic_r["metrics_raw"]["profit_factor"])
        pep_pf_raw = float(pep_r["metrics_raw"]["profit_factor"])
        ic_pf_1x = float(ic_r["metrics_1x"]["profit_factor"])
        pep_pf_1x = float(pep_r["metrics_1x"]["profit_factor"])
        passes_raw = diff_pct <= 10.0 and ic_pf_raw >= 1.30 and pep_pf_raw >= 1.30
        passes_1x = diff_pct <= 10.0 and ic_pf_1x >= 1.30 and pep_pf_1x >= 1.30
        return {
            "ic_trades": n_ic,
            "pep_trades": n_pep,
            "trade_diff_pct": diff_pct,
            "ic_pf_raw": ic_pf_raw,
            "pep_pf_raw": pep_pf_raw,
            "ic_pf": ic_pf_1x,
            "pep_pf": pep_pf_1x,
            "passes_raw": passes_raw,
            "passes_g6": passes_1x,
            "detail": (
                f"trade_diff={diff_pct:.1f}% ({n_ic} vs {n_pep}), "
                f"1x PF IC={ic_pf_1x:.2f}/Pep={pep_pf_1x:.2f} "
                f"(raw IC={ic_pf_raw:.2f}/Pep={pep_pf_raw:.2f})"
            ),
        }

    c1_parity = _pair_parity("c1_ic", "c1_pep")
    c2_parity = _pair_parity("c2_ic", "c2_pep")

    # Bar-vs-tick BE/SL divergence diagnostics (Python M15 2024-01-01..2024-12-30 vs ST IC Markets)
    c1_match_raw = (
        _match_py_vs_st(c1_eval["wf_trades_365"], st_results["c1_ic"]["raw_trades"])
        if "c1_ic" in st_results
        else None
    )
    c1_match_1x = (
        _match_py_vs_st(c1_eval["wf_trades_365"], st_results["c1_ic"]["trades_1x"])
        if "c1_ic" in st_results
        else None
    )
    c2_match_raw = (
        _match_py_vs_st(c2_eval["wf_trades_365"], st_results["c2_ic"]["raw_trades"])
        if "c2_ic" in st_results
        else None
    )
    if c1_match_raw:
        print(
            f"[M3][BAR-vs-TICK] C1 be_1r IC: matched={c1_match_raw['matched']}/{c1_match_raw['py_count']} PY "
            f"(vs {c1_match_raw['st_count']} ST) | matched R: PY={c1_match_raw['sum_py_r_matched']:+.2f} "
            f"vs ST_raw={c1_match_raw['sum_st_r_matched']:+.2f} "
            f"(mean ΔR={c1_match_raw['mean_delta_r']:+.3f}) | top transitions: {c1_match_raw['transitions']}"
        )
    if c2_match_raw:
        print(
            f"[M3][BAR-vs-TICK] C2 be_1_5r IC: matched={c2_match_raw['matched']}/{c2_match_raw['py_count']} PY "
            f"(vs {c2_match_raw['st_count']} ST) | matched R: PY={c2_match_raw['sum_py_r_matched']:+.2f} "
            f"vs ST_raw={c2_match_raw['sum_st_r_matched']:+.2f} "
            f"(mean ΔR={c2_match_raw['mean_delta_r']:+.3f}) | top transitions: {c2_match_raw['transitions']}"
        )

    # 5. Complete G1-G7 Scorecard across IS, WF 2024, IS+WF 2020-2024, and ST 2024 IC/Pep
    comb_n_c1 = len(c1_eval["comb_trades_1x"])
    gates_c1_is = evaluate_promotion_gates(
        "IS",
        c1_eval["is_m_1x"],
        _pick_best_prop(c1_eval["prop_is"]),
        stress2x_pf=float(c1_eval["is_m_2x"]["profit_factor"]),
        plateau_pass_rate=plateau["plateau_pass_rate"],
        regimes=c1_eval["reg_is"],
        combined_is_wf_trades=comb_n_c1,
    )
    gates_c1_wf = evaluate_promotion_gates(
        "WF",
        c1_eval["wf_m_1x"],
        _pick_best_prop(c1_eval["prop_wf"]),
        stress2x_pf=float(c1_eval["wf_m_2x"]["profit_factor"]),
        plateau_pass_rate=plateau["plateau_pass_rate"],
        broker_parity=c1_parity,
        regimes=c1_eval["reg_wf"],
        combined_is_wf_trades=comb_n_c1,
    )
    gates_c1_comb = evaluate_promotion_gates(
        "WF",
        c1_eval["comb_m_1x"],
        _pick_best_prop(c1_eval["prop_comb"]),
        stress2x_pf=float(c1_eval["comb_m_2x"]["profit_factor"]),
        plateau_pass_rate=plateau["plateau_pass_rate"],
        broker_parity=c1_parity,
        regimes=c1_eval["reg_comb"],
        combined_is_wf_trades=comb_n_c1,
    )
    # Override G7 status on multi-year IS+WF combined scorecard accurately
    gates_c1_comb["G7"]["status"] = "PASS" if c1_eval["reg_comb"]["passes_g7"] else "FAIL"
    gates_c1_comb["G7"]["detail"] = (
        f"IS+WF 2020-2024 max_year_r_share={c1_eval['reg_comb']['max_year_r_share']*100:.1f}%"
    )
    gates_c1_comb["G3"]["status"] = "PASS" if plateau["passes_g3"] else "FAIL"
    gates_c1_comb["G3"]["actual"] = _fmt_pct(plateau["plateau_pass_rate"])
    gates_c1_comb["G3"]["detail"] = (
        f"IS 2020-2023 plateau={plateau['passing_cells']}/{plateau['total_cells']} "
        f"({_fmt_pct(plateau['plateau_pass_rate'])})"
    )

    gates_c1_st_ic = (
        evaluate_promotion_gates(
            "WF",
            st_results["c1_ic"]["metrics_1x"],
            _pick_best_prop(st_results["c1_ic"]["prop_1x"]),
            stress2x_pf=float(st_results["c1_ic"]["metrics_2x"]["profit_factor"]),
            broker_parity=c1_parity,
            is_strategytune=True,
        )
        if "c1_ic" in st_results
        else None
    )
    gates_c1_st_pep = (
        evaluate_promotion_gates(
            "WF",
            st_results["c1_pep"]["metrics_1x"],
            _pick_best_prop(st_results["c1_pep"]["prop_1x"]),
            stress2x_pf=float(st_results["c1_pep"]["metrics_2x"]["profit_factor"]),
            broker_parity=c1_parity,
            is_strategytune=True,
        )
        if "c1_pep" in st_results
        else None
    )

    # Save structured JSON snapshot
    json_path = reports_dir / "milestone3_wf_validation.json"
    json_payload = {
        "split_evaluated": "IS_2020_2023 + WF_2024 (Locked OOS 2025-2026 UNTOUCHED)",
        "script_hash": script_hash,
        "cumulative_selection_trials": cum_n,
        "plateau": {
            "total_cells": plateau["total_cells"],
            "passing_cells": plateau["passing_cells"],
            "plateau_pass_rate": plateau["plateau_pass_rate"],
            "passes_g3": plateau["passes_g3"],
            "axes": _M3_PARAM_AXES,
        },
        "candidates": {
            ev["tag"]: {
                "is_metrics": _flat_metrics(ev["is_m_1x"]),
                "is_2x_pf": float(ev["is_m_2x"]["profit_factor"]),
                "wf_2024_metrics": _flat_metrics(ev["wf_m_1x"]),
                "wf_2024_2x_pf": float(ev["wf_m_2x"]["profit_factor"]),
                "wf_2024_365_metrics": _flat_metrics(ev["wf_m_365"]),
                "dec31_trade_count": len(ev["dec31_trades"]),
                "profitable_quarters": int(ev["wf_1x"]["profitable_quarters"]),
                "quarters": {
                    q: _flat_metrics(qm) for q, qm in ev["wf_1x"]["quarters"].items()
                },
                "is_wf_metrics": _flat_metrics(ev["comb_m_1x"]),
                "is_wf_2x_pf": float(ev["comb_m_2x"]["profit_factor"]),
                "is_wf_max_year_r_share": float(ev["reg_comb"]["max_year_r_share"]),
                "is_wf_passes_g7": bool(ev["reg_comb"]["passes_g7"]),
                "prop_is": [asdict(s) for s in ev["prop_is"]],
                "prop_wf": [asdict(s) for s in ev["prop_wf"]],
                "prop_comb": [asdict(s) for s in ev["prop_comb"]],
            }
            for ev in (c1_eval, c2_eval, c0_eval)
        },
        "rolling_refit": {
            "candidates": refit_names,
            "mean_is_sharpe": refit["mean_is_sharpe"],
            "mean_oos_sharpe": refit["mean_oos_sharpe"],
            "wfe": refit["wfe"],
            "stitched_oos_metrics": _flat_metrics(refit["stitched_oos_metrics"]),
            "folds": [
                {
                    "fold": f["fold"],
                    "is_range": f"{f['is_start']}..{f['is_end']}",
                    "oos_range": f"{f['oos_start']}..{f['oos_end']}",
                    "selected_tag": refit_names[f["selected_index"]],
                    "is_sharpe": float(f["is_metrics"]["sharpe_annual"]),
                    "oos_sharpe": float(f["oos_metrics"]["sharpe_annual"]),
                    "oos_pf": float(f["oos_metrics"]["profit_factor"]),
                    "oos_r": float(f["oos_metrics"]["total_r"]),
                    "wfe": float(f["wfe"]),
                }
                for f in refit["folds"]
            ],
        },
        "strategytune_2024": {
            k: {
                "path": str(v["path"]),
                "raw": _flat_metrics(v["metrics_raw"]),
                "overlay_1x": _flat_metrics(v["metrics_1x"]),
                "overlay_2x": _flat_metrics(v["metrics_2x"]),
                "prop_1x": [asdict(s) for s in v["prop_1x"]],
                "be_like_losses": v["be_like_losses"],
                "small_be_wins": v["small_be_wins"],
            }
            for k, v in st_results.items()
        },
        "broker_parity": {"c1_be1r": c1_parity, "c2_be1_5r": c2_parity},
        "bar_vs_tick": {
            "c1_be1r_raw": c1_match_raw,
            "c1_be1r_1x": c1_match_1x,
            "c2_be1_5r_raw": c2_match_raw,
        },
        "gates_c1": {
            "IS": gates_c1_is,
            "WF_2024": gates_c1_wf,
            "IS_WF_2020_2024": gates_c1_comb,
            "ST_IC_2024": gates_c1_st_ic,
            "ST_PEP_2024": gates_c1_st_pep,
        },
    }
    json_path.write_text(json.dumps(json_payload, indent=2, default=str), encoding="utf-8")

    # Standalone tearsheet for Primary C1 IS+WF 2020-2024 (using generate_tearsheet + plateau heatmap)
    generate_tearsheet(
        "Milestone 3 C1 be1r IS+WF 2020-2024",
        reports_dir,
        trades=c1_eval["comb_trades_1x"],
        metrics=c1_eval["comb_m_1x"],
        prop_summaries=c1_eval["prop_comb"],
        regimes=c1_eval["reg_comb"],
        gates=gates_c1_comb,
        plateau_df=plateau["grid_df"],
    )

    # Write comprehensive canonical milestone3_wf_validation.md & .html
    _write_milestone3_report(
        reports_dir=reports_dir,
        script_hash=script_hash,
        cum_n=cum_n,
        plateau=plateau,
        axis_marginals=axis_marginals,
        c1_eval=c1_eval,
        c2_eval=c2_eval,
        c0_eval=c0_eval,
        refit=refit,
        refit_names=refit_names,
        st_results=st_results,
        c1_parity=c1_parity,
        c2_parity=c2_parity,
        c1_match_raw=c1_match_raw,
        c1_match_1x=c1_match_1x,
        c2_match_raw=c2_match_raw,
        gates_c1_is=gates_c1_is,
        gates_c1_wf=gates_c1_wf,
        gates_c1_comb=gates_c1_comb,
        gates_c1_st_ic=gates_c1_st_ic,
        gates_c1_st_pep=gates_c1_st_pep,
    )
    print(f"[M3] Wrote milestone3_wf_validation.md/.html/.json (N={cum_n}, WFE={refit['wfe']:.3f})")
    return 0


def _write_milestone3_report(
    *,
    reports_dir: Path,
    script_hash: str,
    cum_n: int,
    plateau: dict[str, Any],
    axis_marginals: list[list[str]],
    c1_eval: dict[str, Any],
    c2_eval: dict[str, Any],
    c0_eval: dict[str, Any],
    refit: dict[str, Any],
    refit_names: list[str],
    st_results: dict[str, dict[str, Any]],
    c1_parity: dict[str, Any] | None,
    c2_parity: dict[str, Any] | None,
    c1_match_raw: dict[str, Any] | None,
    c1_match_1x: dict[str, Any] | None,
    c2_match_raw: dict[str, Any] | None,
    gates_c1_is: dict[str, dict[str, Any]],
    gates_c1_wf: dict[str, dict[str, Any]],
    gates_c1_comb: dict[str, dict[str, Any]],
    gates_c1_st_ic: dict[str, dict[str, Any]] | None,
    gates_c1_st_pep: dict[str, dict[str, Any]] | None,
) -> None:
    # Determine strict OOS unlock verdict
    key_pass = (
        plateau["passes_g3"]
        and gates_c1_wf["G1"]["status"] == "PASS"
        and gates_c1_comb["G2"]["status"] == "PASS"
        and gates_c1_comb["G4"]["status"] == "PASS"
        and gates_c1_wf["G5"]["status"] == "PASS"
        and (c1_parity is not None and bool(c1_parity["passes_g6"]))
        and bool(c1_eval["reg_comb"]["passes_g7"])
    )
    verdict_text = (
        "ALL Milestone 3 gates PASSED — eligible for explicit user sign-off to unlock OOS 2025–2026."
        if key_pass
        else (
            "LOCKED / DO NOT UNLOCK OOS 2025–2026 YET — Milestone 3 does NOT clear all promotion gates. "
            "See exact PASS/FAIL breakdown across IS, WF 2024, IS+WF 2020–2024, and real-tick StrategyTune 2024 below."
        )
    )

    scorecard_rows: list[list[str]] = []
    scorecard_rows.extend(_gate_table_rows("C1 IS (2020–2023)", gates_c1_is))
    scorecard_rows.extend(_gate_table_rows("C1 WF (2024)", gates_c1_wf))
    scorecard_rows.extend(_gate_table_rows("C1 IS+WF (2020–2024)", gates_c1_comb))
    if gates_c1_st_ic is not None:
        scorecard_rows.extend(_gate_table_rows("C1 ST IC 2024 (1×)", gates_c1_st_ic))
    if gates_c1_st_pep is not None:
        scorecard_rows.extend(_gate_table_rows("C1 ST Pep 2024 (1×)", gates_c1_st_pep))

    comp_rows: list[list[str]] = []
    for ev in (c1_eval, c2_eval, c0_eval):
        for period, m, m2x, prop_list in (
            ("IS 2020–23", ev["is_m_1x"], ev["is_m_2x"], ev["prop_is"]),
            ("WF 2024", ev["wf_m_1x"], ev["wf_m_2x"], ev["prop_wf"]),
            ("IS+WF 2020–24", ev["comb_m_1x"], ev["comb_m_2x"], ev["prop_comb"]),
        ):
            bp = _pick_best_prop(prop_list)
            comp_rows.append(
                [
                    ev["tag"],
                    period,
                    str(int(m["total_trades"])),
                    _fmt_pct(m["win_rate"]),
                    _fmt_num(m["profit_factor"], 3),
                    _fmt_num(m2x["profit_factor"], 3),
                    _fmt_num(m["expectancy_r"], 3),
                    _fmt_num(m["total_r"]),
                    _fmt_num(m["net_pnl_usd"]),
                    _fmt_num(m["max_dd_pct"]),
                    _fmt_num(m["sharpe_annual"]),
                    _fmt_num(m["deflated_sharpe_ratio"], 3),
                    f"{bp.risk_pct:.2f}%: {_fmt_pct(bp.combined_pass_rate)}/{_fmt_pct(bp.blowup_rate)}/{_fmt_pct(bp.funded_trailing_blowup_rate)}",
                ]
            )

    q_rows: list[list[str]] = []
    for ev in (c1_eval, c2_eval, c0_eval):
        for q_name in ("Q1", "Q2", "Q3", "Q4"):
            qm = ev["wf_1x"]["quarters"][q_name]
            q_rows.append(
                [
                    ev["tag"],
                    q_name,
                    str(int(qm["total_trades"])),
                    f"{int(qm['wins'])}/{int(qm['losses'])}",
                    _fmt_pct(qm["win_rate"]),
                    _fmt_num(qm["profit_factor"], 3),
                    _fmt_num(qm["expectancy_r"], 3),
                    _fmt_num(qm["total_r"]),
                    _fmt_num(qm["net_pnl_usd"]),
                ]
            )

    year_rows_comb: list[list[str]] = []
    for ev in (c1_eval, c2_eval):
        for yr, stats in sorted(ev["reg_comb"]["year"].items()):
            year_rows_comb.append(
                [
                    ev["tag"],
                    str(yr),
                    str(int(stats["count"])),
                    _fmt_pct(stats["win_rate"]),
                    _fmt_num(stats["profit_factor"], 3),
                    _fmt_num(stats["expectancy_r"], 3),
                    _fmt_num(stats["total_r"]),
                ]
            )

    refit_rows: list[list[str]] = [
        [
            f"Fold {f['fold']}",
            f"{f['is_start']}..{f['is_end']}",
            f"{f['oos_start']}..{f['oos_end']}",
            refit_names[f["selected_index"]],
            _fmt_num(f["is_metrics"]["sharpe_annual"]),
            _fmt_num(f["oos_metrics"]["sharpe_annual"]),
            _fmt_num(f["oos_metrics"]["profit_factor"], 3),
            _fmt_num(f["oos_metrics"]["total_r"]),
            _fmt_num(f["wfe"], 3),
        ]
        for f in refit["folds"]
    ]

    st_rows: list[list[str]] = []
    st_prop_rows: list[list[str]] = []
    for key, label in (
        ("c1_ic", "C1 be_1r — IC Markets"),
        ("c1_pep", "C1 be_1r — Pepperstone"),
        ("c2_ic", "C2 be_1_5r — IC Markets"),
        ("c2_pep", "C2 be_1_5r — Pepperstone"),
    ):
        if key not in st_results:
            continue
        r = st_results[key]
        mr, m1, m2 = r["metrics_raw"], r["metrics_1x"], r["metrics_2x"]
        st_rows.append(
            [
                label,
                str(int(mr["total_trades"])),
                f"{int(mr['wins'])}/{int(mr['losses'])}",
                _fmt_pct(mr["win_rate"]),
                f"{_fmt_num(mr['profit_factor'], 3)} (${_fmt_num(mr['net_pnl_usd'])})",
                f"{_fmt_num(m1['profit_factor'], 3)} (${_fmt_num(m1['net_pnl_usd'])})",
                f"{_fmt_num(m2['profit_factor'], 3)} (${_fmt_num(m2['net_pnl_usd'])})",
                _fmt_num(m1["max_dd_pct"]),
                f"{r['be_like_losses']} / {r['small_be_wins']}",
            ]
        )
        for s in r["prop_1x"]:
            st_prop_rows.append(
                [
                    label,
                    f"{s.risk_pct:.2f}%",
                    _fmt_pct(s.p1_pass_rate),
                    _fmt_pct(s.p2_pass_rate),
                    _fmt_pct(s.combined_pass_rate),
                    _fmt_pct(s.blowup_rate),
                    _fmt_pct(s.pass_rate_60d),
                    _fmt_num(s.median_days_to_pass, 0),
                    _fmt_pct(s.funded_trailing_blowup_rate),
                    "PASS" if s.passes_g4 else "FAIL",
                ]
            )

    parity_rows: list[list[str]] = []
    for name, par in (("C1 be_1r (IC vs Pep)", c1_parity), ("C2 be_1_5r (IC vs Pep)", c2_parity)):
        if par is None:
            continue
        parity_rows.append(
            [
                name,
                f"{par['ic_trades']} vs {par['pep_trades']} ({par['trade_diff_pct']:.1f}%)",
                f"{par['ic_pf_raw']:.3f} vs {par['pep_pf_raw']:.3f}",
                f"{par['ic_pf']:.3f} vs {par['pep_pf']:.3f}",
                "PASS" if par["passes_raw"] else "FAIL",
                "PASS" if par["passes_g6"] else "FAIL",
            ]
        )

    bvt_rows: list[list[str]] = []
    for label, match in (
        ("C1 be_1r (PY 365d vs ST IC Raw)", c1_match_raw),
        ("C1 be_1r (PY 365d vs ST IC 1×)", c1_match_1x),
        ("C2 be_1_5r (PY 365d vs ST IC Raw)", c2_match_raw),
    ):
        if match is None:
            continue
        bvt_rows.append(
            [
                label,
                f"{match['py_count']} / {match['st_count']}",
                str(match["matched"]),
                _fmt_num(match["sum_py_r_matched"]),
                _fmt_num(match["sum_st_r_matched"]),
                _fmt_num(match["mean_delta_r"], 3),
                "; ".join(f"{k}: {v}" for k, v in match["transitions"].items()),
            ]
        )

    big_div_rows: list[list[str]] = []
    if c1_match_raw and c1_match_raw["big_divergences"]:
        for d in c1_match_raw["big_divergences"][:12]:
            big_div_rows.append(
                [
                    d["date"],
                    d["side"],
                    f"{d['py_out']} ({d['py_r']:+.2f}R)",
                    f"{d['st_out']} ({d['st_r']:+.2f}R)",
                    f"{d['delta_r']:+.2f}R",
                ]
            )

    prop_py_rows: list[list[str]] = []
    for lbl, plist in (
        ("C1 IS 2020–23", c1_eval["prop_is"]),
        ("C1 WF 2024", c1_eval["prop_wf"]),
        ("C1 IS+WF 2020–24", c1_eval["prop_comb"]),
        ("C2 IS+WF 2020–24", c2_eval["prop_comb"]),
    ):
        for s in plist:
            prop_py_rows.append(
                [
                    lbl,
                    f"{s.risk_pct:.2f}%",
                    _fmt_pct(s.p1_pass_rate),
                    _fmt_pct(s.p2_pass_rate),
                    _fmt_pct(s.combined_pass_rate),
                    _fmt_pct(s.blowup_rate),
                    _fmt_pct(s.pass_rate_60d),
                    _fmt_num(s.median_days_to_pass, 0),
                    _fmt_pct(s.funded_trailing_blowup_rate),
                    "PASS" if s.passes_g4 else "FAIL",
                ]
            )

    grid_df = plateau["grid_df"]
    grid_headers = list(grid_df.columns)
    grid_rows = [
        [_fmt_num(v, 4) if isinstance(v, (float, np.floating)) and c == "sl_cap_pct" else (_fmt_num(v, 3) if isinstance(v, (float, np.floating)) else str(v)) for c, v in zip(grid_headers, row)]
        for row in grid_df.itertuples(index=False, name=None)
    ]

    md_lines = [
        "# Milestone 3 — Walk-Forward, Parameter Plateau & Multi-Broker Parity (`2020–2024`)",
        "",
        f"- **Evaluated Splits:** IS `{_IS_START}..{_IS_END}` (`{_WARMUP_START}` warmup) + WF `{_WF_START}..{_WF_END}` | **Locked OOS `2025–2026`:** **SEALED / UNTOUCHED**",
        f"- **StrategyTune `2024` Export Window:** `2024-01-01..2024-12-30` (365-day Free-tier leap-year cap; Dec 31 omitted; Python `2024-12-31` trades for C1: `{len(c1_eval['dec31_trades'])}`, C2: `{len(c2_eval['dec31_trades'])}`)",
        f"- **Strategy Hash (`ny_amdx.py` SHA-256 prefix):** `{script_hash}` | **True Cumulative Selection Trials (`N`):** `{cum_n}`",
        "- **Frozen Primary Candidate (C1):** `m2_syn_pct030_aplus_be1r` (`pct_price=0.0030`, `trade_b_setups=False`, `management_mode=be_1r`)",
        "- **Frozen Backup Candidate (C2):** `m2_syn_pct030_aplus_be1_5r` (`pct_price=0.0030`, `trade_b_setups=False`, `management_mode=be_1_5r`)",
        "- **Reference Baseline (`set_and_forget`):** `m2_syn_pct030_aplus_sf` (matches ST diagnostic `2024` IC Markets `77` trades, `-$3,213.54`, MaxDD `$11,935.97`)",
        "",
        f"> **OOS Readiness Verdict:** **{verdict_text}**",
        "",
        "## 1. Per-Split Promotion Gate Scorecard (G1–G7, Primary C1)",
        "",
        _render_md_table(["Split / Engine", "Gate", "Name", "Status", "Actual", "Threshold", "Detail"], scorecard_rows),
        "",
        "## 2. Frozen Candidates — IS vs WF `2024` vs Combined `IS+WF` (`2020–2024`, Python M15)",
        "",
        _render_md_table(
            ["Candidate", "Period", "Trades", "WR", "PF (1×)", "PF (2×)", "E[R]", "Total R", "Net PnL ($)", "Max DD%", "Sharpe", f"DSR (N={cum_n})", "Best Prop (Pass/Blow/Funded)"],
            comp_rows,
        ),
        "",
        "### Calendar Year Stability (`IS+WF 2020–2024`)",
        "",
        _render_md_table(["Candidate", "Year", "Trades", "WR", "PF", "E[R]", "Total R"], year_rows_comb),
        "",
        f"- **C1 `IS+WF` Max Year R Share:** `{c1_eval['reg_comb']['max_year_r_share']*100:.1f}%` (`{'PASS' if c1_eval['reg_comb']['passes_g7'] else 'FAIL'}`)",
        f"- **C2 `IS+WF` Max Year R Share:** `{c2_eval['reg_comb']['max_year_r_share']*100:.1f}%` (`{'PASS' if c2_eval['reg_comb']['passes_g7'] else 'FAIL'}`)",
        "",
        "### `2024` Quarterly Walk-Forward (`Q1–Q4`)",
        "",
        _render_md_table(["Candidate", "Quarter", "Trades", "W/L", "WR", "PF", "E[R]", "Total R", "Net PnL ($)"], q_rows),
        "",
        "## 3. Gate 3 — IS `±20%` Parameter-Plateau Grid (`2020–2023`, Diagnostic Only)",
        "",
        f"**Result:** `{plateau['passing_cells']} / {plateau['total_cells']}` cells (`{plateau['plateau_pass_rate']*100:.1f}%`) achieved `PF >= 1.20` and `total_r > 0` → **{'PASS' if plateau['passes_g3'] else 'FAIL'}** (Threshold: `>= 75%`).",
        "",
        "### Per-Axis Marginal Plateau Stability",
        "",
        _render_md_table(["Axis", "Value", "Cells", "Pass/Tot", "Pass %", "Mean PF", "Min PF", "Max PF", "Mean Total R"], axis_marginals),
        "",
        "## 4. Anchored Rolling-Refit Audit (`2020–2024`, 8 Pre-Registered Candidates)",
        "",
        f"**Overall WFE:** `{refit['wfe']:.3f}` | **Mean IS Sharpe:** `{refit['mean_is_sharpe']:.3f}` | **Mean OOS Sharpe:** `{refit['mean_oos_sharpe']:.3f}` | **Stitched OOS (`2022–2024`):** `{refit['stitched_oos_metrics']['total_trades']}` trades, `PF {_fmt_num(refit['stitched_oos_metrics']['profit_factor'], 3)}`, `Total R {_fmt_num(refit['stitched_oos_metrics']['total_r'])}`.",
        "",
        _render_md_table(["Fold", "IS Window", "OOS Window", "Selected", "IS Sharpe", "OOS Sharpe", "OOS PF", "OOS Total R", "Fold WFE"], refit_rows),
        "",
        "## 5. Gate 6 — StrategyTune `2024` Real-Tick Multi-Broker Parity (`IC Markets` vs `Pepperstone`)",
        "",
        _render_md_table(["Run", "Trades", "W/L", "WR", "Raw PF ($)", "1× Overlay PF ($)", "2× Stress PF ($)", "1× Max DD%", "BE Loss / Small BE Win"], st_rows),
        "",
        "### Broker Parity Verdict (`±10%` trades AND both `PF >= 1.30`)",
        "",
        _render_md_table(["Pair", "Trades (IC vs Pep, Diff)", "Raw PF (IC vs Pep)", "1× Overlay PF (IC vs Pep)", "Raw G6", "1× G6"], parity_rows),
        "",
        "### Bar-vs-Tick `be_1r` / `be_1_5r` Divergence Diagnostics (`PY 2024-01-01..2024-12-30` vs `ST IC Markets`)",
        "",
        _render_md_table(["Comparison", "Trades (PY/ST)", "Matched", "PY Matched R", "ST Matched R", "Mean ΔR", "Outcome Transitions"], bvt_rows),
        "",
        "#### Largest C1 `be_1r` Divergences (`|ΔR| >= 0.75R`, sorted most negative first)",
        "",
        _render_md_table(["Date", "Side", "Python M15", "ST IC Raw", "ΔR (ST−PY)"], big_div_rows),
        "",
        "## 6. Prop-Firm Monte Carlo Risk Sweep (`10,000` Paths, `0.25% / 0.50% / 1.00%`)",
        "",
        "### Python Engine (`IS`, `WF 2024`, `IS+WF 2020–2024`)",
        "",
        _render_md_table(["Cohort", "Risk %", "P1 Pass", "P2 (cond.)", "Combined Pass", "Blowup", "60d Pass", "Med Days", "Funded 126d Blowup", "G4"], prop_py_rows),
        "",
        "### StrategyTune `2024` Real Ticks (`1×` Cost Overlay)",
        "",
        _render_md_table(["Broker Run", "Risk %", "P1 Pass", "P2 (cond.)", "Combined Pass", "Blowup", "60d Pass", "Med Days", "Funded 126d Blowup", "G4"], st_prop_rows),
        "",
        "## 7. Full 54-Cell Gate 3 IS Sensitivity Grid (`2020–2023`)",
        "",
        _render_md_table(grid_headers, grid_rows),
        "",
    ]
    md_path = reports_dir / "milestone3_wf_validation.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # Standalone Plotly HTML report
    eq_div = _build_equity_figure(c1_eval["comb_trades_1x"]).to_html(
        full_html=False, include_plotlyjs=False
    )
    prop_div = _build_prop_figure(c1_eval["prop_comb"]).to_html(
        full_html=False, include_plotlyjs=False
    )
    plateau_fig = _build_plateau_figure(grid_df)
    plateau_div = (
        plateau_fig.to_html(full_html=False, include_plotlyjs=False)
        if plateau_fig is not None
        else ""
    )
    st_eq_div = (
        _build_equity_figure(st_results["c1_ic"]["trades_1x"]).to_html(
            full_html=False, include_plotlyjs=False
        )
        if "c1_ic" in st_results
        else ""
    )

    banner_bg = "#dcfce7" if key_pass else "#fef2f2"
    banner_border = "#16a34a" if key_pass else "#dc2626"

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Milestone 3 — Walk-Forward, Plateau &amp; Multi-Broker Parity</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 24px 32px; background: #f8fafc; color: #0f172a; line-height: 1.45; }}
    h1 {{ margin: 0 0 6px 0; font-size: 1.7rem; }}
    h2 {{ margin: 22px 0 10px 0; font-size: 1.2rem; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
    h3 {{ margin: 14px 0 6px 0; font-size: 0.98rem; color: #334155; }}
    section {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px 20px; margin-bottom: 18px; }}
    .banner {{ background: {banner_bg}; border-left: 4px solid {banner_border}; padding: 12px 16px; border-radius: 4px; margin: 14px 0; font-weight: 600; }}
    table {{ width: 100%; border-collapse: collapse; margin: 8px 0 12px 0; font-size: 0.82rem; }}
    th, td {{ border: 1px solid #e2e8f0; padding: 6px 8px; text-align: left; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    tr:nth-child(even) td {{ background: #f8fafc; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 600; }}
    .badge-pass {{ background: #dcfce7; color: #166534; }}
    .badge-fail {{ background: #fee2e2; color: #991b1b; }}
    .badge-diagnostic, .badge-attribution {{ background: #dbeafe; color: #1e40af; }}
    .badge-n-a {{ background: #e2e8f0; color: #475569; }}
    .muted {{ color: #64748b; font-size: 0.88rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Milestone 3 — Walk-Forward, Parameter Plateau &amp; Multi-Broker Parity</h1>
    <p class="muted">IS 2020–2023 + WF 2024 | ny_amdx.py hash: {escape(script_hash)} | Cumulative Selection N = {cum_n} | Locked OOS 2025–2026 SEALED</p>
    <div class="banner">{escape(verdict_text)}</div>
  </header>
  <section>
    <h2>1. Promotion Gate Scorecard (G1–G7, Primary C1)</h2>
    {_render_html_table(["Split / Engine", "Gate", "Name", "Status", "Actual", "Threshold", "Detail"], scorecard_rows, status_col=3)}
  </section>
  <section>
    <h2>2. Frozen Candidates — IS / WF 2024 / IS+WF 2020–2024</h2>
    {eq_div}
    {_render_html_table(["Candidate", "Period", "Trades", "WR", "PF (1×)", "PF (2×)", "E[R]", "Total R", "Net PnL ($)", "Max DD%", "Sharpe", f"DSR (N={cum_n})", "Best Prop (Pass/Blow/Funded)"], comp_rows)}
    <h3>Calendar Year Stability</h3>
    {_render_html_table(["Candidate", "Year", "Trades", "WR", "PF", "E[R]", "Total R"], year_rows_comb)}
    <h3>2024 Quarterly Walk-Forward</h3>
    {_render_html_table(["Candidate", "Quarter", "Trades", "W/L", "WR", "PF", "E[R]", "Total R", "Net PnL ($)"], q_rows)}
  </section>
  <section>
    <h2>3. Gate 3 — IS ±20% Parameter Plateau ({plateau['passing_cells']}/{plateau['total_cells']} = {plateau['plateau_pass_rate']*100:.1f}%)</h2>
    {plateau_div}
    <h3>Per-Axis Marginal Summary</h3>
    {_render_html_table(["Axis", "Value", "Cells", "Pass/Tot", "Pass %", "Mean PF", "Min PF", "Max PF", "Mean Total R"], axis_marginals)}
  </section>
  <section>
    <h2>4. Anchored Rolling-Refit Audit (WFE = {refit['wfe']:.3f})</h2>
    {_render_html_table(["Fold", "IS Window", "OOS Window", "Selected", "IS Sharpe", "OOS Sharpe", "OOS PF", "OOS Total R", "Fold WFE"], refit_rows)}
  </section>
  <section>
    <h2>5. Gate 6 — StrategyTune 2024 Multi-Broker Real-Tick Parity</h2>
    {st_eq_div}
    {_render_html_table(["Run", "Trades", "W/L", "WR", "Raw PF ($)", "1× Overlay PF ($)", "2× Stress PF ($)", "1× Max DD%", "BE Loss / Small BE Win"], st_rows)}
    <h3>Broker Parity Verdict</h3>
    {_render_html_table(["Pair", "Trades (IC vs Pep, Diff)", "Raw PF (IC vs Pep)", "1× Overlay PF (IC vs Pep)", "Raw G6", "1× G6"], parity_rows, status_col=5)}
    <h3>Bar-vs-Tick BE Divergence Diagnostics</h3>
    {_render_html_table(["Comparison", "Trades (PY/ST)", "Matched", "PY Matched R", "ST Matched R", "Mean ΔR", "Outcome Transitions"], bvt_rows)}
    <h3>Largest C1 be_1r Divergences (|ΔR| &ge; 0.75R)</h3>
    {_render_html_table(["Date", "Side", "Python M15", "ST IC Raw", "ΔR (ST−PY)"], big_div_rows)}
  </section>
  <section>
    <h2>6. Prop-Firm Monte Carlo Risk Sweep (10,000 Paths)</h2>
    {prop_div}
    <h3>Python Engine</h3>
    {_render_html_table(["Cohort", "Risk %", "P1 Pass", "P2 (cond.)", "Combined Pass", "Blowup", "60d Pass", "Med Days", "Funded 126d Blowup", "G4"], prop_py_rows, status_col=9)}
    <h3>StrategyTune 2024 Real Ticks (1× Overlay)</h3>
    {_render_html_table(["Broker Run", "Risk %", "P1 Pass", "P2 (cond.)", "Combined Pass", "Blowup", "60d Pass", "Med Days", "Funded 126d Blowup", "G4"], st_prop_rows, status_col=9)}
  </section>
  <section>
    <h2>7. Full 54-Cell Gate 3 IS Sensitivity Grid</h2>
    {_render_html_table(grid_headers, grid_rows)}
  </section>
</body>
</html>
"""
    html_path = reports_dir / "milestone3_wf_validation.html"
    html_path.write_text(html_doc, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/run_rd_suite.py",
        description="NY AMDX + Quarterly Theory Controlled Scientific R&D Suite",
    )
    parser.add_argument("--stage", choices=("milestone2", "milestone3"), required=True)
    parser.add_argument("--phase", choices=("ablations", "all"), default="all")
    parser.add_argument("--data-dir", default=str(_DEFAULT_DATA_DIR))
    parser.add_argument("--reports-dir", default=str(_DEFAULT_REPORTS_DIR))
    parser.add_argument("--registry", default=str(_DEFAULT_REGISTRY))
    parser.add_argument("--h1-summary", default=str(_DEFAULT_H1_SUMMARY))
    parser.add_argument("--starting-balance", type=float, default=100_000.0)
    parser.add_argument("--n-simulations", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--risk-sweep", default="0.25,0.5,1.0")
    parser.add_argument("--candidate-json", default=None)
    parser.add_argument("--st-icmarkets-json", default=None)
    parser.add_argument("--st-pepperstone-json", default=None)
    parser.add_argument("--st-c2-icmarkets-json", default=None)
    parser.add_argument("--st-c2-pepperstone-json", default=None)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.stage == "milestone2":
        return _run_milestone2(args)
    return _run_milestone3(args)


if __name__ == "__main__":
    raise SystemExit(main())
