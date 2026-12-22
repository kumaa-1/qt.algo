"""Reproducible Iteration 2 Principled Structural R&D Suite (2020-2024 ONLY).

Builds cleanly on Milestone 2/3 Anchor C1:
    sl_cap_mode="pct_price", sl_cap_pct=0.0030, trade_b_setups=False, management_mode="be_1r"

Strict data guardrails:
- `--phase is-ablations` and `--phase is-synthesis` operate EXCLUSIVELY on IS
  (`2020-01-01..2023-12-31`, warmup `2019-12-31`).
- `--phase wf` evaluates ONLY frozen Iteration 2 candidate(s) on Gate 3 IS plateau,
  `2024` WF (second-pass WF transparently noted), and StrategyTune `2024` multi-broker parity.
- Locked OOS (`2025-01-01..2026-12-20`) is NEVER touched by this script.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.data_loader import load_or_build_parquet
from quant_lab.engine.sessions import (
    civil_from_days,
    date_to_utc_ms,
    get_us_eastern_offset,
    qt_day_date_str,
)
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import (
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.prop_simulator import PropSimSummary, PropSimulator
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.validation.sensitivity import run_sensitivity_grid
from quant_lab.validation.walk_forward import run_quarterly_walk_forward

_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_DEFAULT_REGISTRY = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_STRATEGY_FILE = _PKG_ROOT / "quant_lab" / "strategies" / "ny_amdx.py"

_IS_START = "2020-01-01"
_IS_END = "2023-12-31"
_WARMUP_START = "2019-12-31"
_WF_START = "2024-01-01"
_WF_END = "2024-12-31"

_SUMMARY_EXCLUDE = {"by_grade", "by_session", "by_trade_num"}

# Milestone 2/3 Anchor C1 (strictly frozen starting point for Iteration 2)
ANCHOR_C1_OVERRIDES: dict[str, Any] = {
    "sl_cap_mode": "pct_price",
    "sl_cap_pct": 0.0030,
    "trade_b_setups": False,
    "management_mode": "be_1r",
}

# 12 pre-registered single-factor structural ablations relative to Anchor C1
I2_SINGLE_FACTOR_ABLATIONS: list[tuple[str, str, dict[str, Any]]] = [
    # I2-A: Entry-window timing precision (keeping session/HTF tracking intact)
    ("I2-A", "i2_a_am_0800", {"ny_am_entry_start_min": 480}),
    ("I2-A", "i2_a_am_0830", {"ny_am_entry_start_min": 510}),
    ("I2-A", "i2_a_am_0900", {"ny_am_entry_start_min": 540}),
    ("I2-A", "i2_a_pm_1500", {"ny_pm_entry_end_min": 900}),
    ("I2-A", "i2_a_pm_1430", {"ny_pm_entry_end_min": 870}),
    # I2-B: Official US macro-news blackout (CPI 08:30, NFP 08:30, FOMC 14:00)
    ("I2-B", "i2_b_macro_window_flat", {"macro_blackout_mode": "window_flat"}),
    ("I2-B", "i2_b_macro_session_block", {"macro_blackout_mode": "session_block"}),
    ("I2-B", "i2_b_macro_full_day", {"macro_blackout_mode": "full_day"}),
    # I2-C: HTF reaction-source quality (preserving full Rule 3 opposing target pool)
    ("I2-C", "i2_c_react_no_swings", {"reaction_source_mode": "no_swings"}),
    ("I2-C", "i2_c_react_sessions_h1fvg", {"reaction_source_mode": "sessions_h1fvg"}),
    ("I2-C", "i2_c_react_sessions_only", {"reaction_source_mode": "sessions_only"}),
    ("I2-C", "i2_c_react_core_qt", {"reaction_source_mode": "core_qt"}),
]

# Populated strictly from winning single-factor IS ablations (I2-A: am_0800, pm_1430/pm_1500;
# I2-C: no_swings; I2-B macro blackout rejected on IS as net-negative across all 3 modes).
I2_SYNTHESIS_CONFIGS: list[tuple[str, str, dict[str, Any]]] = [
    (
        "I2-SYN",
        "i2_syn_am0800_pm1430",
        {"ny_am_entry_start_min": 480, "ny_pm_entry_end_min": 870},
    ),
    (
        "I2-SYN",
        "i2_syn_am0800_pm1500",
        {"ny_am_entry_start_min": 480, "ny_pm_entry_end_min": 900},
    ),
    (
        "I2-SYN",
        "i2_syn_am0800_pm1430_noswings",
        {
            "ny_am_entry_start_min": 480,
            "ny_pm_entry_end_min": 870,
            "reaction_source_mode": "no_swings",
        },
    ),
]


def _strategy_sha256_prefix(length: int = 16) -> str:
    return hashlib.sha256(_STRATEGY_FILE.read_bytes()).hexdigest()[:length]


def _load_bars_upto(data_dir: Path, end: str) -> pd.DataFrame:
    assert_range_allowed(_IS_START, end)
    bars = load_or_build_parquet(
        interval_min=15,
        data_dir=data_dir,
        start=_WARMUP_START,
        end=end,
    )
    end_excl_ms = date_to_utc_ms(end, end_of_day=True)
    return bars.loc[bars["ts_ms"] < end_excl_ms].reset_index(drop=True)


def _filter_trades(trades: list[TradeRecord], start: str, end: str) -> list[TradeRecord]:
    return [t for t in trades if start <= qt_day_date_str(t.qt_day_id) <= end]


def _evaluate_run(
    bars: pd.DataFrame,
    cfg: StrategyConfig,
    cost_cfg: CostConfig,
    *,
    start: str,
    end: str,
    starting_balance: float = 100_000.0,
    n_trials_for_dsr: int = 1,
    run_prop: bool = False,
    run_stress2x: bool = False,
) -> dict[str, Any]:
    res: BacktestResult = BacktestSimulator(cfg, cost_cfg, starting_balance=starting_balance).run(
        bars
    )
    trades = _filter_trades(res.trades, start, end)
    daily = build_daily_returns_from_trades(
        trades, starting_balance, start_date=start, end_date=end
    )
    m = compute_metrics(
        trades,
        daily,
        starting_balance=starting_balance,
        selection_trials=max(1, n_trials_for_dsr),
    )
    regimes = compute_regime_attribution(trades, bars=bars)
    macro_flats = sum(1 for t in trades if t.exit_reason == "MACRO_FLAT")
    eod_flats = sum(1 for t in trades if t.exit_reason == "EOD_FLAT")

    out: dict[str, Any] = {
        "trades": trades,
        "daily": daily,
        "metrics": m,
        "regimes": regimes,
        "stats": res.stats,
        "macro_flats": macro_flats,
        "eod_flats": eod_flats,
    }

    if run_stress2x:
        cost2 = replace(cost_cfg, stress_multiplier=2.0)
        res2 = BacktestSimulator(cfg, cost2, starting_balance=starting_balance).run(bars)
        trades2 = _filter_trades(res2.trades, start, end)
        daily2 = build_daily_returns_from_trades(
            trades2, starting_balance, start_date=start, end_date=end
        )
        m2 = compute_metrics(
            trades2,
            daily2,
            starting_balance=starting_balance,
            selection_trials=max(1, n_trials_for_dsr),
        )
        out["stress2x_metrics"] = m2

    if run_prop:
        prop_cfg = PropConfig(starting_balance=starting_balance)
        prop_list = PropSimulator(prop_cfg).simulate_from_trades(
            trades,
            risk_pcts=(0.25, 0.5, 1.0),
        )
        out["prop_map"] = {s.risk_pct: s for s in prop_list}

    return out


def _compact_row(
    group: str,
    tag: str,
    overrides: dict[str, Any],
    ev: dict[str, Any],
    n_trials: int,
) -> dict[str, Any]:
    m = ev["metrics"]
    daily = ev["daily"]
    dsr_val = float(deflated_sharpe_ratio(daily, n_trials=max(1, n_trials)))
    m2 = ev.get("stress2x_metrics")
    prop_map: dict[float, PropSimSummary] | None = ev.get("prop_map")
    regimes = ev["regimes"]
    max_yr_share = regimes.get("max_year_r_share")

    row: dict[str, Any] = {
        "group": group,
        "tag": tag,
        "overrides": overrides,
        "trades": int(m["total_trades"]),
        "wins": int(m["wins"]),
        "win_rate": float(m["win_rate"]),
        "pf_1x": float(m["profit_factor"]),
        "pf_2x": float(m2["profit_factor"]) if m2 is not None else None,
        "exp_r": float(m["expectancy_r"]),
        "total_r": float(m["total_r"]),
        "net_pnl_usd": float(m["net_pnl_usd"]),
        "sharpe": float(m["sharpe_annual"]),
        "sortino": float(m["sortino_annual"]),
        "max_dd_pct": float(m["max_dd_pct"]),
        "max_loss_streak": int(m["max_consec_losses"]),
        "dsr": dsr_val,
        "max_year_r_share": float(max_yr_share) if max_yr_share is not None else None,
        "skipped_macro": int(ev["stats"].get("skipped_macro_blackout", 0)),
        "macro_flats": int(ev["macro_flats"]),
        "eod_flats": int(ev["eod_flats"]),
        "by_year": {
            str(yr): {
                "trades": int(d["count"]),
                "pf": float(d["profit_factor"]) if math.isfinite(float(d["profit_factor"])) else 99.9,
                "total_r": float(d["total_r"]),
            }
            for yr, d in regimes.get("year", {}).items()
        },
        "by_session": {
            sess: {
                "trades": int(d["total_trades"]),
                "pf": float(d["profit_factor"]),
                "total_r": float(d["total_r"]),
            }
            for sess, d in m.get("by_session", {}).items()
        },
    }
    if prop_map is not None:
        row["prop"] = {
            f"{r:.2f}": {
                "pass": float(s.combined_pass_rate),
                "blow": float(s.blowup_rate),
                "funded_blow": float(s.funded_trailing_blowup_rate),
                "median_days": float(s.median_days_to_pass)
                if math.isfinite(s.median_days_to_pass)
                else None,
                "g4_pass": bool(s.passes_g4),
            }
            for r, s in prop_map.items()
        }
    return row


def _print_table(rows: list[dict[str, Any]], n_trials: int) -> None:
    header = (
        f"{'Group':<6} {'Tag':<30} {'Tr':>4} {'WR%':>5} {'PF1x':>6} {'PF2x':>6} "
        f"{'E[R]':>7} {'TotR':>7} {'Shrp':>5} {'DD%':>5} {'DSR':>5} {'YrShr':>6} "
        f"{'P0.5%':>11} {'P1.0%':>11}"
    )
    print(f"\n=== Iteration 2 IS Summary (2020-2023, N={n_trials} cumulative selection trials) ===")
    print(header)
    print("-" * len(header))
    for r in rows:
        pf2 = f"{r['pf_2x']:.3f}" if r["pf_2x"] is not None else "   -  "
        ysh = (
            f"{r['max_year_r_share'] * 100:5.1f}%"
            if r["max_year_r_share"] is not None
            else "   -  "
        )
        p05 = "     -     "
        p10 = "     -     "
        if "prop" in r:
            d05 = r["prop"]["0.50"]
            d10 = r["prop"]["1.00"]
            p05 = f"{d05['pass']*100:4.1f}/{d05['blow']*100:4.1f}%"
            p10 = f"{d10['pass']*100:4.1f}/{d10['blow']*100:4.1f}%"
        print(
            f"{r['group']:<6} {r['tag']:<30} {r['trades']:>4} {r['win_rate']*100:>5.1f} "
            f"{r['pf_1x']:>6.3f} {pf2:>6} {r['exp_r']:>+7.3f} {r['total_r']:>+7.2f} "
            f"{r['sharpe']:>5.2f} {r['max_dd_pct']:>5.2f} {r['dsr']:>5.3f} {ysh:>6} "
            f"{p05:>11} {p10:>11}"
        )


def _registry_has_tag(registry: ExperimentRegistry, tag: str) -> bool:
    return any(r.get("tag") == tag for r in registry.load_all())


def run_is_ablations(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    assert_range_allowed(_IS_START, _IS_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()

    # Diagnostic anchor evaluation (already logged in Milestone 2 as m2_syn_pct030_aplus_be1r)
    anchor_cfg = replace(StrategyConfig(), **ANCHOR_C1_OVERRIDES)
    raw_evs: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []

    anchor_ev = _evaluate_run(
        bars_is,
        anchor_cfg,
        cost_cfg,
        start=_IS_START,
        end=_IS_END,
        run_prop=True,
        run_stress2x=True,
    )
    raw_evs.append(("ANCHOR", "anchor_c1_pct030_aplus_be1r", ANCHOR_C1_OVERRIDES, anchor_ev))

    for group, tag, delta in I2_SINGLE_FACTOR_ABLATIONS:
        merged = {**ANCHOR_C1_OVERRIDES, **delta}
        cfg = replace(StrategyConfig(), **merged)
        ev = _evaluate_run(
            bars_is,
            cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            run_prop=True,
            run_stress2x=True,
        )
        raw_evs.append((group, tag, delta, ev))

        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev["stress2x_metrics"]["profit_factor"])
            flat_m["skipped_macro_blackout"] = int(ev["stats"].get("skipped_macro_blackout", 0))
            flat_m["macro_flats"] = int(ev["macro_flats"])
            registry.log_run(
                run_type="selection",
                split="IS",
                params={**asdict(cfg), "start": _IS_START, "end": _IS_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    rows = [_compact_row(g, t, d, ev, n_trials) for g, t, d, ev in raw_evs]
    _print_table(rows, n_trials)

    # Also print year-by-year and session breakdown for quick inspection
    print("\n--- Per-Year Total R (2020 / 2021 / 2022 / 2023) & Macro Skips/Flats ---")
    for r in rows:
        yrs = r["by_year"]
        y_str = " | ".join(
            f"{y}: {yrs.get(y, {}).get('total_r', 0.0):+6.2f}R ({yrs.get(y, {}).get('trades', 0):2d}t)"
            for y in ("2020", "2021", "2022", "2023")
        )
        print(
            f"{r['tag']:<30} {y_str} | skMacro={r['skipped_macro']:2d} mFlat={r['macro_flats']:2d} eod={r['eod_flats']:2d}"
        )

    out_json = reports_dir / "iteration2_is_ablations.json"
    out_json.write_text(
        json.dumps({"n_selection_trials": n_trials, "rows": rows}, indent=2),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_json}")
    return {"n_selection_trials": n_trials, "rows": rows}


def run_is_synthesis(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    if not I2_SYNTHESIS_CONFIGS:
        raise RuntimeError(
            "I2_SYNTHESIS_CONFIGS is empty; populate from winning single-factor ablations first."
        )
    assert_range_allowed(_IS_START, _IS_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()

    anchor_cfg = replace(StrategyConfig(), **ANCHOR_C1_OVERRIDES)
    raw_evs: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = [
        (
            "ANCHOR",
            "anchor_c1_pct030_aplus_be1r",
            ANCHOR_C1_OVERRIDES,
            _evaluate_run(
                bars_is,
                anchor_cfg,
                cost_cfg,
                start=_IS_START,
                end=_IS_END,
                run_prop=True,
                run_stress2x=True,
            ),
        )
    ]

    for group, tag, delta in I2_SYNTHESIS_CONFIGS:
        merged = {**ANCHOR_C1_OVERRIDES, **delta}
        cfg = replace(StrategyConfig(), **merged)
        ev = _evaluate_run(
            bars_is,
            cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            run_prop=True,
            run_stress2x=True,
        )
        raw_evs.append((group, tag, delta, ev))
        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev["stress2x_metrics"]["profit_factor"])
            flat_m["skipped_macro_blackout"] = int(ev["stats"].get("skipped_macro_blackout", 0))
            flat_m["macro_flats"] = int(ev["macro_flats"])
            registry.log_run(
                run_type="selection",
                split="IS",
                params={**asdict(cfg), "start": _IS_START, "end": _IS_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    rows = [_compact_row(g, t, d, ev, n_trials) for g, t, d, ev in raw_evs]
    _print_table(rows, n_trials)

    print("\n--- Synthesis Per-Year & Funded Blowup Details ---")
    for r in rows:
        yrs = r["by_year"]
        y_str = " | ".join(
            f"{y}: {yrs.get(y, {}).get('total_r', 0.0):+6.2f}R (PF {yrs.get(y, {}).get('pf', 0.0):.2f})"
            for y in ("2020", "2021", "2022", "2023")
        )
        p05 = r["prop"]["0.50"]
        p10 = r["prop"]["1.00"]
        print(
            f"{r['tag']:<32} {y_str}\n"
            f"    Prop 0.50%: pass={p05['pass']*100:.1f}% blow={p05['blow']*100:.1f}% funded_blow={p05['funded_blow']*100:.1f}% medDays={p05['median_days']}\n"
            f"    Prop 1.00%: pass={p10['pass']*100:.1f}% blow={p10['blow']*100:.1f}% funded_blow={p10['funded_blow']*100:.1f}% medDays={p10['median_days']}"
        )

    out_json = reports_dir / "iteration2_is_synthesis.json"
    out_json.write_text(
        json.dumps({"n_selection_trials": n_trials, "rows": rows}, indent=2),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_json}")
    return {"n_selection_trials": n_trials, "rows": rows}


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


def _ny_entry_bucket(ts_ms: int) -> str:
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec_in_day = (ts_sec + offset * 3600) % 86400
    h = ny_sec_in_day // 3600
    m = (ny_sec_in_day % 3600) // 60
    slot = (m // 30) * 30
    return f"{h:02d}:{slot:02d}"


def _subset_diag(trades: list[TradeRecord]) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0, "w": 0, "wr": 0.0, "pf": 0.0, "tot_r": 0.0, "avg_r": 0.0}
    wins = sum(1 for t in trades if t.pnl_usd > 0.0)
    gp = sum(t.pnl_usd for t in trades if t.pnl_usd > 0.0)
    gl = abs(sum(t.pnl_usd for t in trades if t.pnl_usd < 0.0))
    pf = float(gp / gl) if gl > 0.0 else (99.9 if gp > 0.0 else 0.0)
    tot_r = float(sum(t.realized_r for t in trades))
    return {
        "n": n,
        "w": wins,
        "wr": float(wins / n),
        "pf": pf,
        "tot_r": tot_r,
        "avg_r": float(tot_r / n),
    }


def _forensic_breakdown(label: str, trades: list[TradeRecord]) -> dict[str, Any]:
    from collections import defaultdict

    by_side: dict[str, list[TradeRecord]] = defaultdict(list)
    by_sess: dict[str, list[TradeRecord]] = defaultdict(list)
    by_bucket: dict[str, list[TradeRecord]] = defaultdict(list)
    by_react: dict[str, list[TradeRecord]] = defaultdict(list)
    by_exit: dict[str, list[TradeRecord]] = defaultdict(list)
    by_sl: dict[str, list[TradeRecord]] = defaultdict(list)

    mfe_ge_1r = 0
    mfe_ge_15r = 0
    mfe_ge_2r = 0
    mfe_ge_25r = 0
    mfe_ge_3r = 0
    be_stops = 0
    full_sls = 0

    for t in trades:
        by_side[t.side].append(t)
        by_sess[t.session_block].append(t)
        by_bucket[_ny_entry_bucket(t.entry_ts_ms)].append(t)
        by_react[_level_family(t.htf_reaction_kind)].append(t)
        by_exit[t.exit_reason].append(t)
        sl_b = (
            "<20"
            if t.sl_points < 20.0
            else "20-35"
            if t.sl_points < 35.0
            else "35-50"
            if t.sl_points < 50.0
            else ">=50"
        )
        by_sl[sl_b].append(t)
        mfe_r = (t.mfe_pts / t.sl_points) if t.sl_points > 0.0 else 0.0
        if mfe_r >= 1.0:
            mfe_ge_1r += 1
        if mfe_r >= 1.5:
            mfe_ge_15r += 1
        if mfe_r >= 2.0:
            mfe_ge_2r += 1
        if mfe_r >= 2.5:
            mfe_ge_25r += 1
        if mfe_r >= 3.0:
            mfe_ge_3r += 1
        if t.exit_reason == "SL":
            if abs(t.realized_r) <= 0.25:
                be_stops += 1
            else:
                full_sls += 1

    out = {
        "label": label,
        "total": len(trades),
        "avg_sl_pts": float(sum(t.sl_points for t in trades) / len(trades)) if trades else 0.0,
        "avg_target_rr": float(sum(t.target_rr for t in trades) / len(trades)) if trades else 0.0,
        "mfe_counts": {
            ">=1.0R": mfe_ge_1r,
            ">=1.5R": mfe_ge_15r,
            ">=2.0R": mfe_ge_2r,
            ">=2.5R": mfe_ge_25r,
            ">=3.0R": mfe_ge_3r,
        },
        "sl_split": {"be_stops": be_stops, "full_sls": full_sls},
        "by_side": {k: _subset_diag(v) for k, v in sorted(by_side.items())},
        "by_session": {k: _subset_diag(v) for k, v in sorted(by_sess.items())},
        "by_entry_bucket": {k: _subset_diag(v) for k, v in sorted(by_bucket.items())},
        "by_reaction": {k: _subset_diag(v) for k, v in sorted(by_react.items())},
        "by_sl_bucket": {k: _subset_diag(v) for k, v in sorted(by_sl.items())},
        "by_exit": {k: _subset_diag(v) for k, v in sorted(by_exit.items())},
    }
    return out


def _pick_best_prop(summaries: list[PropSimSummary]) -> PropSimSummary:
    return max(
        summaries,
        key=lambda s: (1 if s.passes_g4 else 0, s.combined_pass_rate - s.blowup_rate),
    )


def _match_py_vs_st(
    py_trades: list[TradeRecord],
    st_trades: list[TradeRecord],
) -> dict[str, Any]:
    used: set[int] = set()
    matched = 0
    outcome_pairs: dict[str, int] = {}
    delta_rs: list[float] = []

    def bucket(t: TradeRecord) -> str:
        if t.exit_reason == "TP":
            return "TP"
        if t.exit_reason == "EOD_FLAT":
            return "EOD"
        if abs(t.realized_r) <= 0.25:
            return "BE_STOP"
        if t.pnl_usd > 0.0:
            return "TP"
        return "FULL_SL"

    for pt in py_trades:
        best_j = -1
        best_dt = 10**18
        for j, st in enumerate(st_trades):
            if j in used or st.side != pt.side:
                continue
            dt = abs(st.entry_ts_ms - pt.entry_ts_ms)
            if dt <= 15 * 60 * 1000 and dt < best_dt:
                best_dt = dt
                best_j = j
        if best_j >= 0:
            used.add(best_j)
            matched += 1
            st = st_trades[best_j]
            key = f"PY:{bucket(pt)}->ST:{bucket(st)}"
            outcome_pairs[key] = outcome_pairs.get(key, 0) + 1
            delta_rs.append(float(st.realized_r - pt.realized_r))

    return {
        "py_trades": len(py_trades),
        "st_trades": len(st_trades),
        "matched": matched,
        "mean_delta_r_st_minus_py": float(sum(delta_rs) / len(delta_rs)) if delta_rs else 0.0,
        "outcome_pairs": dict(sorted(outcome_pairs.items())),
    }


def run_wf_validation(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    assert_range_allowed(_IS_START, _WF_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    bars_all = _load_bars_upto(data_dir, _WF_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()
    n_trials = registry.selection_trial_count()

    primary_overrides = {
        **ANCHOR_C1_OVERRIDES,
        "ny_am_entry_start_min": 480,
        "ny_pm_entry_end_min": 870,
    }
    backup_overrides = {
        **ANCHOR_C1_OVERRIDES,
        "ny_am_entry_start_min": 480,
        "ny_pm_entry_end_min": 900,
    }
    primary_cfg = replace(StrategyConfig(), **primary_overrides)
    backup_cfg = replace(StrategyConfig(), **backup_overrides)

    # 1. Gate 3 IS Parameter Plateau (54 distinct cells including entry-start boundary!)
    existing_i2_g3 = [
        r
        for r in registry.load_all()
        if r.get("tag") == "g3_sensitivity" and "ny_am_entry_start_min" in (r.get("params") or {})
    ]
    if len(existing_i2_g3) == 54:
        print("Reusing 54 logged Gate 3 IS plateau cells from experiment_registry.jsonl...")
        grid_rows = []
        for r in existing_i2_g3:
            p = r["params"]
            m = r["metrics"]
            grid_rows.append(
                {
                    **p,
                    "total_trades": int(m["total_trades"]),
                    "win_rate": float(m["win_rate"]),
                    "profit_factor": float(m["profit_factor"]),
                    "expectancy_r": float(m["expectancy_r"]),
                    "total_r": float(m["total_r"]),
                    "net_pnl_usd": float(m["net_pnl_usd"]),
                    "sharpe_annual": float(m["sharpe_annual"]),
                    "max_dd_pct": float(m["max_dd_pct"]),
                    "passed": bool(m["passed"]),
                }
            )
        grid_df = pd.DataFrame(grid_rows)
        passing_cells = int(grid_df["passed"].sum())
        plateau = {
            "grid_df": grid_df,
            "total_cells": len(grid_df),
            "passing_cells": passing_cells,
            "plateau_pass_rate": float(passing_cells / len(grid_df)),
            "passes_g3": bool(passing_cells / len(grid_df) >= 0.75),
        }
    else:
        print("Running Gate 3 IS +-20% Parameter Plateau (54 distinct cells)...")
        plateau = run_sensitivity_grid(
            bars_is,
            primary_cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            param_axes={
                "sl_cap_pct": [0.0024, 0.0030, 0.0036],
                "reaction_lookback_bars": [6, 8, 10],
                "fractal_k": [1, 2],
                "ny_am_entry_start_min": [465, 480, 495],
            },
            registry=registry,
        )
        grid_df = plateau["grid_df"]
    print(
        f"Gate 3 Plateau: {plateau['passing_cells']}/{plateau['total_cells']} "
        f"({plateau['plateau_pass_rate']*100:.1f}%) PASS | "
        f"PF min={grid_df['profit_factor'].min():.3f}, max={grid_df['profit_factor'].max():.3f}"
    )

    # 2. Evaluate Primary & Backup across IS (2020-2023), WF (2024), and IS+WF (2020-2024)
    ev_is = _evaluate_run(
        bars_is,
        primary_cfg,
        cost_cfg,
        start=_IS_START,
        end=_IS_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )
    ev_wf = _evaluate_run(
        bars_all,
        primary_cfg,
        cost_cfg,
        start=_WF_START,
        end=_WF_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )
    ev_iswf = _evaluate_run(
        bars_all,
        primary_cfg,
        cost_cfg,
        start=_IS_START,
        end=_WF_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )
    ev_bkp_wf = _evaluate_run(
        bars_all,
        backup_cfg,
        cost_cfg,
        start=_WF_START,
        end=_WF_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )
    ev_bkp_iswf = _evaluate_run(
        bars_all,
        backup_cfg,
        cost_cfg,
        start=_IS_START,
        end=_WF_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )

    # Also check diagnostic 0.75% risk tier on IS and IS+WF (non-gating sizing sensitivity)
    prop_075_is = PropSimulator(PropConfig()).simulate_from_trades(
        ev_is["trades"], risk_pcts=(0.65, 0.75)
    )
    prop_075_iswf = PropSimulator(PropConfig()).simulate_from_trades(
        ev_iswf["trades"], risk_pcts=(0.65, 0.75)
    )

    # Quarterly WF breakdown (2024)
    q_wf = run_quarterly_walk_forward(bars_all, primary_cfg, cost_cfg, year=2024)

    # Log diagnostic WF runs to registry (idempotent by tag)
    for tag, cfg_obj, ev_obj in [
        ("i2_wf_2024_primary_am0800_pm1430", primary_cfg, ev_wf),
        ("i2_wf_2024_backup_am0800_pm1500", backup_cfg, ev_bkp_wf),
    ]:
        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev_obj["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev_obj["stress2x_metrics"]["profit_factor"])
            registry.log_run(
                run_type="diagnostic",
                split="WF",
                params={**asdict(cfg_obj), "start": _WF_START, "end": _WF_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    # 3. StrategyTune 2024 Multi-Broker Real-Tick Parity (IC Markets & Pepperstone)
    runs_dir = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
    ic_path = runs_dir / "st_i2_am0800_pm1430_2024_icmarkets_trades.json"
    pep_path = runs_dir / "st_i2_am0800_pm1430_2024_pepperstone_trades.json"

    st_summary: dict[str, Any] = {}
    broker_parity: dict[str, Any] | None = None
    if ic_path.exists() and pep_path.exists():
        cost1_ov = CostModel(cost_cfg)
        cost2_ov = CostModel(replace(cost_cfg, stress_multiplier=2.0))
        broker_evals: dict[str, dict[str, Any]] = {}
        for b_key, b_path in [("icmarkets", ic_path), ("pepperstone", pep_path)]:
            raw_trades = import_strategytune_trades(b_path, starting_balance=100_000.0)
            ov1_trades = cost1_ov.apply_cost_overlay_to_trades(raw_trades, include_spread=False)
            ov2_trades = cost2_ov.apply_cost_overlay_to_trades(raw_trades, include_spread=True)
            daily_raw = build_daily_returns_from_trades(
                raw_trades, 100_000.0, start_date=_WF_START, end_date="2024-12-30"
            )
            daily_ov1 = build_daily_returns_from_trades(
                ov1_trades, 100_000.0, start_date=_WF_START, end_date="2024-12-30"
            )
            daily_ov2 = build_daily_returns_from_trades(
                ov2_trades, 100_000.0, start_date=_WF_START, end_date="2024-12-30"
            )
            m_raw = compute_metrics(raw_trades, daily_raw, starting_balance=100_000.0, selection_trials=n_trials)
            m_ov1 = compute_metrics(ov1_trades, daily_ov1, starting_balance=100_000.0, selection_trials=n_trials)
            m_ov2 = compute_metrics(ov2_trades, daily_ov2, starting_balance=100_000.0, selection_trials=n_trials)
            prop_ov1 = PropSimulator(PropConfig()).simulate_from_trades(
                ov1_trades, risk_pcts=(0.25, 0.5, 1.0)
            )
            broker_evals[b_key] = {
                "raw_trades": raw_trades,
                "m_raw": m_raw,
                "m_ov1": m_ov1,
                "m_ov2": m_ov2,
                "prop_ov1": prop_ov1,
            }
            tag_b = f"i2_st_2024_{b_key}_am0800_pm1430"
            if not _registry_has_tag(registry, tag_b):
                flat_b = {k: v for k, v in m_ov1.items() if k not in _SUMMARY_EXCLUDE}
                flat_b["raw_pf"] = float(m_raw["profit_factor"])
                flat_b["raw_net_pnl_usd"] = float(m_raw["net_pnl_usd"])
                flat_b["stress2x_pf"] = float(m_ov2["profit_factor"])
                registry.log_run(
                    run_type="diagnostic",
                    split="WF",
                    params={
                        **asdict(primary_cfg),
                        "source": f"strategytune_{b_key}",
                        "start": _WF_START,
                        "end": "2024-12-30",
                    },
                    metrics=flat_b,
                    tag=tag_b,
                    script_hash=script_hash,
                )

        ic_n = int(broker_evals["icmarkets"]["m_raw"]["total_trades"])
        pep_n = int(broker_evals["pepperstone"]["m_raw"]["total_trades"])
        trade_diff_pct = abs(ic_n - pep_n) / max(1, ic_n) * 100.0
        ic_pf_ov1 = float(broker_evals["icmarkets"]["m_ov1"]["profit_factor"])
        pep_pf_ov1 = float(broker_evals["pepperstone"]["m_ov1"]["profit_factor"])
        broker_parity = {
            "trade_count_diff_pct": trade_diff_pct,
            "ic_trades": ic_n,
            "pep_trades": pep_n,
            "ic_pf_raw": float(broker_evals["icmarkets"]["m_raw"]["profit_factor"]),
            "pep_pf_raw": float(broker_evals["pepperstone"]["m_raw"]["profit_factor"]),
            "ic_pf": ic_pf_ov1,
            "pep_pf": pep_pf_ov1,
        }
        py_365 = [t for t in ev_wf["trades"] if qt_day_date_str(t.qt_day_id) <= "2024-12-30"]
        bar_vs_tick = _match_py_vs_st(py_365, broker_evals["icmarkets"]["raw_trades"])
        st_summary = {
            "broker_parity": broker_parity,
            "bar_vs_tick_ic": bar_vs_tick,
            "icmarkets": {
                "trades": ic_n,
                "wr_raw": float(broker_evals["icmarkets"]["m_raw"]["win_rate"]),
                "pf_raw": float(broker_evals["icmarkets"]["m_raw"]["profit_factor"]),
                "pnl_raw": float(broker_evals["icmarkets"]["m_raw"]["net_pnl_usd"]),
                "pf_1x": ic_pf_ov1,
                "pnl_1x": float(broker_evals["icmarkets"]["m_ov1"]["net_pnl_usd"]),
                "pf_2x": float(broker_evals["icmarkets"]["m_ov2"]["profit_factor"]),
            },
            "pepperstone": {
                "trades": pep_n,
                "wr_raw": float(broker_evals["pepperstone"]["m_raw"]["win_rate"]),
                "pf_raw": float(broker_evals["pepperstone"]["m_raw"]["profit_factor"]),
                "pnl_raw": float(broker_evals["pepperstone"]["m_raw"]["net_pnl_usd"]),
                "pf_1x": pep_pf_ov1,
                "pnl_1x": float(broker_evals["pepperstone"]["m_ov1"]["net_pnl_usd"]),
                "pf_2x": float(broker_evals["pepperstone"]["m_ov2"]["profit_factor"]),
            },
        }

    # 4. Generate Interactive Tear Sheets for Primary IS and Primary IS+WF
    prop_is_list = list(ev_is["prop_map"].values())
    prop_iswf_list = list(ev_iswf["prop_map"].values())
    gates_is = evaluate_promotion_gates(
        "IS",
        ev_is["metrics"],
        _pick_best_prop(prop_is_list),
        float(ev_is["stress2x_metrics"]["profit_factor"]),
        plateau_pass_rate=float(plateau["plateau_pass_rate"]),
        broker_parity=None,
        regimes=ev_is["regimes"],
        combined_is_wf_trades=len(ev_iswf["trades"]),
    )
    gates_iswf = evaluate_promotion_gates(
        "WF",
        ev_iswf["metrics"],
        _pick_best_prop(prop_iswf_list),
        float(ev_iswf["stress2x_metrics"]["profit_factor"]),
        plateau_pass_rate=float(plateau["plateau_pass_rate"]),
        broker_parity=broker_parity,
        regimes=ev_iswf["regimes"],
        combined_is_wf_trades=len(ev_iswf["trades"]),
    )
    ts_is_html, ts_is_md = generate_tearsheet(
        "Iteration 2 Primary IS 2020 2023",
        reports_dir,
        trades=ev_is["trades"],
        metrics=ev_is["metrics"],
        prop_summaries=prop_is_list,
        regimes=ev_is["regimes"],
        gates=gates_is,
        plateau_df=grid_df,
    )
    ts_iswf_html, ts_iswf_md = generate_tearsheet(
        "Iteration 2 Primary IS WF 2020 2024",
        reports_dir,
        trades=ev_iswf["trades"],
        metrics=ev_iswf["metrics"],
        prop_summaries=prop_iswf_list,
        regimes=ev_iswf["regimes"],
        gates=gates_iswf,
        plateau_df=grid_df,
    )

    # 5. Forensic Comparison: IS 2020-2023 vs WF 2024
    forensic_is = _forensic_breakdown("IS_2020_2023", ev_is["trades"])
    forensic_wf = _forensic_breakdown("WF_2024", ev_wf["trades"])

    # Print crisp console report
    print("\n================ ITERATION 2 VALIDATION SUMMARY ================")
    for lbl, ev_o in [
        ("Primary IS (2020-2023)", ev_is),
        ("Primary WF (2024)", ev_wf),
        ("Primary IS+WF (2020-2024)", ev_iswf),
        ("Backup pm1500 WF (2024)", ev_bkp_wf),
        ("Backup pm1500 IS+WF", ev_bkp_iswf),
    ]:
        m = ev_o["metrics"]
        m2 = ev_o["stress2x_metrics"]
        p05 = ev_o["prop_map"][0.5]
        p10 = ev_o["prop_map"][1.0]
        print(
            f"{lbl:<26} n={m['total_trades']:3d} WR={m['win_rate']*100:4.1f}% "
            f"PF1x={m['profit_factor']:.3f} PF2x={m2['profit_factor']:.3f} "
            f"TotR={m['total_r']:+6.2f}R Net=${m['net_pnl_usd']:+9.2f} "
            f"DD={m['max_dd_pct']:4.2f}% DSR={m['deflated_sharpe_ratio']:.3f} | "
            f"P0.5={p05.combined_pass_rate*100:4.1f}/{p05.blowup_rate*100:4.1f}/{p05.funded_trailing_blowup_rate*100:4.1f}% "
            f"P1.0={p10.combined_pass_rate*100:4.1f}/{p10.blowup_rate*100:4.1f}%"
        )

    print("\n--- Diagnostic Prop Sizing Sensitivity (0.65% / 0.75% Risk) ---")
    for lbl, plist in [("IS 2020-2023", prop_075_is), ("IS+WF 2020-2024", prop_075_iswf)]:
        for s in plist:
            print(
                f"  {lbl:<16} risk={s.risk_pct:.2f}% -> pass={s.combined_pass_rate*100:5.1f}% "
                f"blow={s.blowup_rate*100:4.1f}% funded_blow={s.funded_trailing_blowup_rate*100:4.1f}% "
                f"60d={s.pass_rate_60d*100:4.1f}% medDays={s.median_days_to_pass:.0f} G4={s.passes_g4}"
            )

    print("\n--- Primary 2024 Quarterly Breakdown ---")
    q_clean: list[dict[str, Any]] = []
    for q_name, q_row in q_wf["quarters"].items():
        pf_val = float(q_row["profit_factor"])
        pf_clean = pf_val if math.isfinite(pf_val) else 99.9
        q_clean.append(
            {
                "quarter": q_name,
                "total_trades": int(q_row["total_trades"]),
                "win_rate": float(q_row["win_rate"]),
                "profit_factor": pf_clean,
                "total_r": float(q_row["total_r"]),
                "net_pnl_usd": float(q_row["net_pnl_usd"]),
            }
        )
        print(
            f"  {q_name}: n={q_row['total_trades']:2d} WR={q_row['win_rate']*100:4.1f}% "
            f"PF={pf_clean:.3f} TotR={q_row['total_r']:+6.2f}R"
        )

    print("\n--- Gate 3 Marginal Profit Factors (IS 2020-2023) ---")
    for col in ("sl_cap_pct", "reaction_lookback_bars", "fractal_k", "ny_am_entry_start_min"):
        marg = grid_df.groupby(col)["profit_factor"].agg(["mean", "min", "max"])
        parts = [
            f"{idx}: mean={r['mean']:.3f} [{r['min']:.3f}..{r['max']:.3f}]"
            for idx, r in marg.iterrows()
        ]
        print(f"  {col}: " + " | ".join(parts))

    if st_summary:
        print("\n--- Gate 6 Multi-Broker 2024 Parity (IC Markets vs Pepperstone) ---")
        bp = st_summary["broker_parity"]
        ic_s = st_summary["icmarkets"]
        pep_s = st_summary["pepperstone"]
        bvt = st_summary["bar_vs_tick_ic"]
        print(
            f"  IC Markets : {ic_s['trades']}t | raw PF={ic_s['pf_raw']:.3f} (${ic_s['pnl_raw']:+.2f}) | "
            f"1x PF={ic_s['pf_1x']:.3f} (${ic_s['pnl_1x']:+.2f}) | 2x PF={ic_s['pf_2x']:.3f}"
        )
        print(
            f"  Pepperstone: {pep_s['trades']}t | raw PF={pep_s['pf_raw']:.3f} (${pep_s['pnl_raw']:+.2f}) | "
            f"1x PF={pep_s['pf_1x']:.3f} (${pep_s['pnl_1x']:+.2f}) | 2x PF={pep_s['pf_2x']:.3f}"
        )
        print(
            f"  Count diff: {bp['trade_count_diff_pct']:.1f}% | Bar-vs-Tick IC: {bvt['matched']}/{bvt['py_trades']} "
            f"mean dR={bvt['mean_delta_r_st_minus_py']:+.3f}R | pairs={bvt['outcome_pairs']}"
        )

    print("\n--- Forensic Comparison: IS (2020-2023) vs WF (2024) ---")
    for fobj in (forensic_is, forensic_wf):
        print(
            f"  [{fobj['label']}] n={fobj['total']} avgSL={fobj['avg_sl_pts']:.1f}pts "
            f"avgRR={fobj['avg_target_rr']:.2f} SL_split={fobj['sl_split']} MFE={fobj['mfe_counts']}"
        )
        print(f"    Side   : {fobj['by_side']}")
        print(f"    Session: {fobj['by_session']}")
        print(f"    SL Bkt : {fobj['by_sl_bucket']}")
        print(f"    React  : {fobj['by_reaction']}")
        print(f"    Hour   : {fobj['by_entry_bucket']}")

    summary_payload = {
        "n_selection_trials": n_trials,
        "plateau": {
            "total_cells": int(plateau["total_cells"]),
            "passing_cells": int(plateau["passing_cells"]),
            "plateau_pass_rate": float(plateau["plateau_pass_rate"]),
            "passes_g3": bool(plateau["passes_g3"]),
            "min_pf": float(grid_df["profit_factor"].min()),
            "max_pf": float(grid_df["profit_factor"].max()),
        },
        "primary_is": _compact_row("I2-PRI", "i2_primary_is", primary_overrides, ev_is, n_trials),
        "primary_wf": _compact_row("I2-PRI", "i2_primary_wf", primary_overrides, ev_wf, n_trials),
        "primary_iswf": _compact_row(
            "I2-PRI", "i2_primary_iswf", primary_overrides, ev_iswf, n_trials
        ),
        "backup_wf": _compact_row("I2-BKP", "i2_backup_wf", backup_overrides, ev_bkp_wf, n_trials),
        "backup_iswf": _compact_row(
            "I2-BKP", "i2_backup_iswf", backup_overrides, ev_bkp_iswf, n_trials
        ),
        "quarterly_wf_2024": q_clean,
        "strategytune_2024": st_summary,
        "forensic_is": forensic_is,
        "forensic_wf": forensic_wf,
        "tearsheets": {
            "is_html": str(ts_is_html),
            "is_md": str(ts_is_md),
            "iswf_html": str(ts_iswf_html),
            "iswf_md": str(ts_iswf_md),
        },
    }
    out_json = reports_dir / "iteration2_wf_validation.json"
    out_json.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    print(f"\nSaved: {out_json}\nTearsheets: {ts_is_html}, {ts_iswf_html}")
    return summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Iteration 2 Principled Structural R&D Suite")
    parser.add_argument(
        "--phase",
        choices=["is-ablations", "is-synthesis", "wf"],
        required=True,
    )
    parser.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA_DIR)
    parser.add_argument("--reports-dir", type=Path, default=_DEFAULT_REPORTS_DIR)
    parser.add_argument("--registry", type=Path, default=_DEFAULT_REGISTRY)
    args = parser.parse_args()

    if args.phase == "is-ablations":
        run_is_ablations(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )
    elif args.phase == "is-synthesis":
        run_is_synthesis(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )
    elif args.phase == "wf":
        run_wf_validation(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )


if __name__ == "__main__":
    main()
