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
    is_end_excl_ms = _date_to_utc_ms(date.fromisoformat(_IS_END) + timedelta(days=1))
    bars_is = bars_all.loc[bars_all["ts_ms"] < is_end_excl_ms].reset_index(drop=True)

    if args.candidate_json:
        cand_specs = json.loads(Path(args.candidate_json).read_text(encoding="utf-8"))
        candidate_cfg = StrategyConfig(**cand_specs["overrides"])
        cand_tag = cand_specs.get("tag", "frozen_candidate")
        param_axes = cand_specs.get(
            "param_axes",
            {
                "reaction_lookback_bars": [6, 8, 10],
                "manipulation_fvg_lookback_bars": [10, 12, 14],
            },
        )
    else:
        candidate_cfg = StrategyConfig()
        cand_tag = "v1_0_baseline"
        param_axes = {
            "reaction_lookback_bars": [6, 8, 10],
            "manipulation_fvg_lookback_bars": [10, 12, 14],
        }

    cost_1x = CostConfig(stress_multiplier=1.0)
    cost_2x = CostConfig(stress_multiplier=2.0)
    cum_n = max(1, registry.selection_trial_count())

    # IS plateau (strictly 2020-2023, diagnostic)
    plateau = run_sensitivity_grid(
        bars_is,
        candidate_cfg,
        cost_1x,
        start=_IS_START,
        end=_IS_END,
        param_axes=param_axes,
        starting_balance=starting_balance,
        registry=registry,
    )
    # 2024 Walk-Forward
    wf = run_quarterly_walk_forward(
        bars_all, candidate_cfg, cost_1x, year=2024, starting_balance=starting_balance
    )
    wf_2x = run_quarterly_walk_forward(
        bars_all, candidate_cfg, cost_2x, year=2024, starting_balance=starting_balance
    )
    # Anchored rolling refit audit (2020-2024)
    refit = run_rolling_refit_audit(
        bars_all,
        [StrategyConfig(), candidate_cfg],
        cost_1x,
        starting_balance=starting_balance,
    )
    # Recompute WF metrics with true cumulative N
    wf_daily = build_daily_returns_from_trades(
        wf["year_trades"], starting_balance, start_date=_WF_START, end_date=_WF_END
    )
    wf_metrics = compute_metrics(
        wf["year_trades"], wf_daily, starting_balance=starting_balance, selection_trials=cum_n
    )
    stress2x_pf = float(wf_2x["year"]["profit_factor"])
    prop_summaries = PropSimulator(
        PropConfig(
            starting_balance=starting_balance,
            n_simulations=args.n_simulations,
            seed=args.seed,
        )
    ).simulate_from_trades(wf["year_trades"], risk_pcts=risk_sweep)
    regimes = compute_regime_attribution(wf["year_trades"], bars=bars_all)

    # Optional StrategyTune multi-broker parity (2024 icmarkets & pepperstone)
    broker_parity: dict[str, Any] | None = None
    if args.st_icmarkets_json and args.st_pepperstone_json:
        ic_raw = import_strategytune_trades(
            Path(args.st_icmarkets_json), starting_balance=starting_balance
        )
        pep_raw = import_strategytune_trades(
            Path(args.st_pepperstone_json), starting_balance=starting_balance
        )
        overlay = CostModel(cost_1x)
        ic_t = overlay.apply_cost_overlay_to_trades(ic_raw, include_spread=False)
        pep_t = overlay.apply_cost_overlay_to_trades(pep_raw, include_spread=False)
        ic_m = compute_metrics(
            ic_t, build_daily_returns_from_trades(ic_t, starting_balance), starting_balance=starting_balance
        )
        pep_m = compute_metrics(
            pep_t, build_daily_returns_from_trades(pep_t, starting_balance), starting_balance=starting_balance
        )
        diff_pct = (
            abs(len(ic_t) - len(pep_t)) / max(1, max(len(ic_t), len(pep_t))) * 100.0
        )
        broker_parity = {
            "ic_trades": len(ic_t),
            "pep_trades": len(pep_t),
            "trade_diff_pct": diff_pct,
            "ic_pf": float(ic_m["profit_factor"]),
            "pep_pf": float(pep_m["profit_factor"]),
        }

    # Combine IS + WF trade count for G1
    _, is_trades, _, _, _ = _run_variant(
        bars_is,
        candidate_cfg,
        cost_1x,
        start=_IS_START,
        end=_IS_END,
        starting_balance=starting_balance,
        selection_trials=cum_n,
    )
    gates = evaluate_promotion_gates(
        "WF",
        wf_metrics,
        _pick_best_prop(prop_summaries),
        stress2x_pf=stress2x_pf,
        plateau_pass_rate=plateau["plateau_pass_rate"],
        broker_parity=broker_parity,
        regimes=regimes,
        combined_is_wf_trades=len(is_trades) + len(wf["year_trades"]),
    )
    registry.log_run(
        run_type="diagnostic",
        split="WF",
        tag=f"m3_wf_{cand_tag}",
        script_hash=script_hash,
        params={**asdict(candidate_cfg), **asdict(cost_1x), "start": _WF_START, "end": _WF_END},
        metrics=_flat_metrics(
            wf_metrics,
            stress2x_pf=stress2x_pf,
            plateau_pass_rate=plateau["plateau_pass_rate"],
            profitable_quarters=wf["profitable_quarters"],
            rolling_refit_wfe=refit["wfe"],
        ),
    )

    out_html, out_md = generate_tearsheet(
        f"Milestone 3 WF Validation — {cand_tag}",
        reports_dir,
        trades=wf["year_trades"],
        metrics=wf_metrics,
        prop_summaries=prop_summaries,
        regimes=regimes,
        gates=gates,
        plateau_df=plateau["grid_df"],
    )
    # Mirror canonical filenames requested in brief
    (reports_dir / "milestone3_wf_validation.html").write_text(
        out_html.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (reports_dir / "milestone3_wf_validation.md").write_text(
        out_md.read_text(encoding="utf-8"), encoding="utf-8"
    )
    print(f"[M3] Wrote milestone3_wf_validation.md/.html (N={cum_n}, WFE={refit['wfe']:.3f})")
    return 0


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
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.stage == "milestone2":
        return _run_milestone2(args)
    return _run_milestone3(args)


if __name__ == "__main__":
    raise SystemExit(main())
