"""Institutional validation deep audit for QT-Specialist v2.1 & QT-Dual v2.

Read-only audit (ZERO new selection trials, ZERO registry mutations, ZERO OOS access):
1. Reconstructs the 17 QT-Dual v2 IS selection trials (2020-2023) to measure:
   - Effective number of independent trials (N_eff)
   - Combinatorial Purged CV (CPCV) & Probability of Backtest Overfitting (PBO)
   - Romano-Wolf StepM multiple-testing-adjusted p-values
2. Computes PSR, MinTRL, and N_eff-adjusted DSR for QT-Specialist v2.1 (2020-2024
   real ticks, IC Markets & Pepperstone, 0.50%/leg, 1x cost overlay).
3. Runs random-entry timing baseline lift (1,000 permutations + week-clustered 95% CI)
   on both ES QT-Q1X v1 and NQ NY-AMDX v8 (Python 1x AND IC Markets StrategyTune 1x).
4. Runs fat-tail & stationary block-bootstrap prop-challenge stress MC (10,000 paths)
   across ftmo_strict, ftmo_swing, and fundednext_2step rule presets.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
for _p in (str(_PKG_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from quant_lab.config import (  # noqa: E402
    PortfolioConfig,
    QtQ1xConfig,
    QtTdoMrConfig,
    StrategyConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.data_loader import normalize_bars_df  # noqa: E402
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import date_to_utc_ms, qt_day_date_str  # noqa: E402
from quant_lab.engine.simulator import BacktestSimulator  # noqa: E402
from quant_lab.strategies.qt_q1x import run_qt_q1x_backtest  # noqa: E402
from quant_lab.strategies.qt_tdo_mr import run_qt_tdo_mr_backtest  # noqa: E402
from quant_lab.validation.baseline_lift import evaluate_random_entry_baseline_lift  # noqa: E402
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
)
from quant_lab.validation.overfitting import (  # noqa: E402
    combinatorial_purged_cv_pbo,
    effective_num_trials,
    min_track_record_length,
    romano_wolf_stepdown,
)
from quant_lab.validation.prop_simulator import PropSimulator, prop_config_preset  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402

import run_qt_specialist_v2_1 as v21  # noqa: E402

_DATA_DIR = _PKG_ROOT / "data" / "processed"
_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REG = _REPORTS_DIR / "experiment_registry.jsonl"
_V2_REG = _REPORTS_DIR / "experiment_registry_v2.jsonl"
_V3_REG = _REPORTS_DIR / "experiment_registry_v3.jsonl"

IS_START = "2020-01-01"
IS_END = "2023-12-31"
FIVE_YR_START = "2020-01-01"
FIVE_YR_END = "2024-12-31"
STARTING_BALANCE = 100_000.0


def _sanitize_json(obj: Any) -> Any:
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


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot_registries() -> dict[str, dict[str, Any]]:
    snap: dict[str, dict[str, Any]] = {}
    for label, p in (("v1", _V1_REG), ("v2", _V2_REG), ("v3", _V3_REG)):
        reg = ExperimentRegistry(p)
        snap[label] = {
            "path": p.name,
            "sha256": _sha256(p),
            "selection_trials": reg.selection_trial_count(),
            "oos_runs": reg.oos_run_count(),
            "empirical_sr_std": reg.empirical_trial_sr_std(),
        }
        if snap[label]["oos_runs"] != 0:
            raise AssertionError(f"OOS seal broken in {label}: {snap[label]['oos_runs']}")
    return snap


def _build_q1x_cfg_from_params(params: dict[str, Any]) -> QtQ1xConfig:
    return QtQ1xConfig(
        box_bars=int(params["box_bars"]),
        min_box_atr=float(params["min_box_atr"]),
        max_box_atr=float(params["max_box_atr"]),
        tdo_filter=params["tdo_filter"],
        sl_anchor=params["sl_anchor"],
        sl_buffer_atr=float(params["sl_buffer_atr"]),
        min_sl_atr=float(params["min_sl_atr"]),
        max_sl_atr=float(params["max_sl_atr"]),
        exit_mode=params["exit_mode"],
        management_mode=params["management_mode"],
        base_risk_pct=float(params["base_risk_pct"]),
        max_trades_per_day=int(params["max_trades_per_day"]),
        entry_end_min_ny=int(params["entry_end_min_ny"]),
        eod_flat_min_ny=int(params["eod_flat_min_ny"]),
        early_close_eod=bool(params["early_close_eod"]),
        macro_blackout_mode=params["macro_blackout_mode"],
    )


def _build_tdomr_cfg_from_params(params: dict[str, Any]) -> QtTdoMrConfig:
    return QtTdoMrConfig(
        reclaim_window=int(params["reclaim_window"]),
        tdo_filter=params["tdo_filter"],
        target_mode=params["target_mode"],
        session_scope=params["session_scope"],
        sl_buffer_atr=float(params["sl_buffer_atr"]),
        min_sl_atr=float(params["min_sl_atr"]),
        max_sl_atr=float(params["max_sl_atr"]),
        min_rr=float(params["min_rr"]),
        max_tp_rr=float(params["max_tp_rr"]),
        management_mode=params["management_mode"],
        base_risk_pct=float(params["base_risk_pct"]),
        max_trades_per_day=int(params["max_trades_per_day"]),
        eod_flat_min_ny=int(params["eod_flat_min_ny"]),
        early_close_eod=bool(params["early_close_eod"]),
        macro_blackout_mode=params["macro_blackout_mode"],
    )


def _analyze_trial_matrix(
    name: str,
    tags: list[str],
    series_list: list[pd.Series],
    *,
    calendar: pd.Index,
) -> dict[str, Any]:
    cols = [s.reindex(calendar, fill_value=0.0).to_numpy(dtype=np.float64) for s in series_list]
    mat = np.column_stack(cols)
    n_eff_info = effective_num_trials(mat)
    cscv = combinatorial_purged_cv_pbo(mat, n_groups=10, purge_days=1, embargo_days=0)
    rw = romano_wolf_stepdown(mat, n_bootstrap=1000, block_length=5.0, seed=42)

    ranked = []
    for idx in rw["order"]:
        ranked.append(
            {
                "tag": tags[idx],
                "sharpe_annual": float(
                    (np.mean(mat[:, idx]) / np.std(mat[:, idx], ddof=1)) * math.sqrt(252.0)
                    if np.std(mat[:, idx], ddof=1) > 0
                    else 0.0
                ),
                "t_stat": rw["t_stats"][idx],
                "raw_pvalue": rw["raw_pvalues"][idx],
                "rw_adjusted_pvalue": rw["rw_adjusted_pvalues"][idx],
            }
        )
    return {
        "name": name,
        "n_trials": len(tags),
        "n_days": int(mat.shape[0]),
        "effective_trials": n_eff_info,
        "cscv_pbo": cscv.to_dict(),
        "romano_wolf": {
            "n_bootstrap": rw["n_bootstrap"],
            "block_length": rw["block_length"],
            "top_5": ranked[:5],
            "all_trials": ranked,
        },
    }


def _audit_v2_trial_matrix(
    bars_nq_5y: pd.DataFrame,
    bars_es_5y: pd.DataFrame,
) -> tuple[dict[str, Any], dict[str, float]]:
    cutoff_ms = date_to_utc_ms("2024-01-01")
    bars_nq_is = bars_nq_5y.loc[bars_nq_5y["ts_ms"] < cutoff_ms].reset_index(drop=True)
    bars_es_is = bars_es_5y.loc[bars_es_5y["ts_ms"] < cutoff_ms].reset_index(drop=True)

    cost_nq = cost_config_for_symbol("NAS100")
    cost_es = cost_config_for_symbol("SP500")

    reg_rows = ExperimentRegistry(_V2_REG).load_all()
    sel_rows = [r for r in reg_rows if r.get("run_type") == "selection"]
    if len(sel_rows) != 17:
        raise AssertionError(f"Expected 17 selection rows in v2 registry, found {len(sel_rows)}")

    q1x_tags: list[str] = []
    q1x_es_series: list[pd.Series] = []
    all_tags: list[str] = []
    all_es_series: list[pd.Series] = []
    all_comb_series: list[pd.Series] = []
    parity_checks: list[dict[str, Any]] = []

    for row in sel_rows:
        tag = str(row["tag"])
        params = row["params"]
        sleeve = str(params["sleeve"])
        if sleeve == "QT_Q1X":
            cfg = _build_q1x_cfg_from_params(params)
            res_nq = run_qt_q1x_backtest(bars_nq_is, cfg, cost_nq, starting_balance=STARTING_BALANCE)
            res_es = run_qt_q1x_backtest(bars_es_is, cfg, cost_es, starting_balance=STARTING_BALANCE)
            leg_nq, leg_es = "QT_Q1X:NAS100", "QT_Q1X:SP500"
        elif sleeve == "QT_TDO_MR":
            cfg_b = _build_tdomr_cfg_from_params(params)
            res_nq = run_qt_tdo_mr_backtest(bars_nq_is, cfg_b, cost_nq, starting_balance=STARTING_BALANCE)
            res_es = run_qt_tdo_mr_backtest(bars_es_is, cfg_b, cost_es, starting_balance=STARTING_BALANCE)
            leg_nq, leg_es = "QT_TDO_MR:NAS100", "QT_TDO_MR:SP500"
        else:
            raise ValueError(f"Unexpected sleeve in v2 registry: {sleeve!r}")

        t_nq = [t for t in res_nq.trades if IS_START <= qt_day_date_str(t.qt_day_id) <= IS_END]
        t_es = [t for t in res_es.trades if IS_START <= qt_day_date_str(t.qt_day_id) <= IS_END]

        dr_es = build_daily_returns_from_trades(t_es, STARTING_BALANCE, start_date=IS_START, end_date=IS_END)
        m_es = compute_metrics(t_es, dr_es, starting_balance=STARTING_BALANCE)

        port_cfg = PortfolioConfig(
            starting_balance=STARTING_BALANCE,
            per_leg_risk_pct=0.25,
            max_open_risk_pct=1.0,
            portfolio_daily_breaker_pct=2.0,
            tie_break_order=(leg_nq, leg_es),
        )
        port_res = PortfolioSimulator(port_cfg).merge(
            {leg_nq: t_nq, leg_es: t_es}, start_date=IS_START, end_date=IS_END
        )
        m_comb = compute_metrics(port_res.trades, port_res.daily_returns, starting_balance=STARTING_BALANCE)

        logged_es_pf = float(row["metrics"]["es_pf_1x"])
        logged_comb_sr = float(row["metrics"]["sharpe_annual"])
        es_pf_diff = abs(float(m_es["profit_factor"]) - logged_es_pf)
        comb_sr_diff = abs(float(m_comb["sharpe_annual"]) - logged_comb_sr)
        parity_checks.append(
            {
                "tag": tag,
                "es_pf_diff": es_pf_diff,
                "comb_sr_diff": comb_sr_diff,
            }
        )
        if es_pf_diff > 1e-4 or comb_sr_diff > 1e-4:
            raise AssertionError(
                f"v2 reconstruction mismatch on {tag}: es_pf_diff={es_pf_diff:.6f}, "
                f"comb_sr_diff={comb_sr_diff:.6f}"
            )

        all_tags.append(tag)
        all_es_series.append(dr_es)
        all_comb_series.append(port_res.daily_returns)
        if sleeve == "QT_Q1X":
            q1x_tags.append(tag)
            q1x_es_series.append(dr_es)

    calendar = pd.Index(pd.bdate_range(IS_START, IS_END).strftime("%Y-%m-%d").tolist())
    # Include any weekend/holiday trade date observed across series
    extra_dates = set()
    for s in all_es_series + all_comb_series:
        extra_dates.update(s.index.tolist())
    full_cal = pd.Index(sorted(set(calendar.tolist()) | extra_dates))

    res_q1x_es = _analyze_trial_matrix("v2_es_q1x_only", q1x_tags, q1x_es_series, calendar=full_cal)
    res_all_es = _analyze_trial_matrix("v2_es_all_17", all_tags, all_es_series, calendar=full_cal)
    res_all_comb = _analyze_trial_matrix(
        "v2_combined_nq_es_all_17", all_tags, all_comb_series, calendar=full_cal
    )

    n_eff_map = {
        "v2_es_q1x_only": float(res_q1x_es["effective_trials"]["n_eff"]),
        "v2_es_all_17": float(res_all_es["effective_trials"]["n_eff"]),
        "v2_combined_nq_es_all_17": float(res_all_comb["effective_trials"]["n_eff"]),
    }
    payload = {
        "split": "IS (2020-2023)",
        "max_es_pf_diff": max(c["es_pf_diff"] for c in parity_checks),
        "max_comb_sr_diff": max(c["comb_sr_diff"] for c in parity_checks),
        "parity_all_within_1e4": True,
        "matrices": {
            "v2_es_q1x_only": res_q1x_es,
            "v2_es_all_17": res_all_es,
            "v2_combined_nq_es_all_17": res_all_comb,
        },
    }
    return payload, n_eff_map


def _fmt_num(val: float | None, digits: int = 3) -> str:
    if val is None or not math.isfinite(val):
        return "inf"
    return f"{val:.{digits}f}"


def _write_markdown_report(out_path: Path, data: dict[str, Any]) -> None:
    lines: list[str] = [
        "# QT-Specialist v2.1 — Institutional Validation Upgrade Audit (`2020–2024`)",
        "",
        "- **New Selection Trials:** `0` (all 3 registries verified byte-for-byte unchanged)",
        "- **Locked OOS (`2025–2026`):** `100% SEALED` (`oos_runs = 0` on `v1`, `v2`, `v3`)",
        "- **Currency:** `USD` (`$100,000` starting balance, `0.50%/leg`, `1×` costs)",
        "",
        "## 1. Effective Trials, CPCV / PBO & Romano-Wolf (`QT-Dual v2` IS `2020–2023`)",
        "",
        "| Matrix | Raw `N` | `N_eff` | Mean Corr | CPCV PBO | P(OOS Loss) | Mean IS→OOS SR | Top Trial (Raw p / RW p) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- |",
    ]
    for key in ("v2_es_q1x_only", "v2_es_all_17", "v2_combined_nq_es_all_17"):
        m = data["audit1_v2_trial_matrix"]["matrices"][key]
        eff = m["effective_trials"]
        pbo = m["cscv_pbo"]
        top = m["romano_wolf"]["top_5"][0]
        lines.append(
            f"| `{key}` | {m['n_trials']} | {eff['n_eff']:.2f} | {eff['mean_offdiag_corr']:.3f} "
            f"| {pbo['pbo']:.3f} | {pbo['prob_oos_loss']:.3f} "
            f"| {pbo['mean_is_sr']:.2f}→{pbo['mean_oos_sr']:.2f} "
            f"| `{top['tag']}` ({top['raw_pvalue']:.3f} / {top['rw_adjusted_pvalue']:.3f}) |"
        )

    lines.extend(
        [
            "",
            "## 2. PSR, MinTRL & `N_eff`-Adjusted DSR (`QT-Specialist v2.1`, `2020–2024` Real Ticks)",
            "",
            "| Broker | Leg | SR (Ann) | Skew / Kurt | PSR (`N=1`) | MinTRL (`N=1`) | DSR (`N_eff`) | DSR (`N_v2=17`) | DSR (Pooled `N=87`) |",
            "| :--- | :--- | ---: | :---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for bid in ("icmarkets", "pepperstone"):
        bl = data["audit2_psr_mintrl_dsr"][bid]
        for leg in ("combined", "es_q1x_v1", "nq_amdx_v8"):
            x = bl[leg]
            n1 = x["n_1"]
            neff = x["n_eff_v2_comb"]
            n17 = x["n_v2_17"]
            n87 = x["n_pooled_87"]
            lines.append(
                f"| {bid} | `{leg}` | {n1['sr_annual']:.3f} | {n1['skewness']:+.2f} / {n1['kurtosis']:.1f} "
                f"| {n1['psr_or_dsr']:.4f} | {_fmt_num(n1['min_trl_years'], 2)}y "
                f"| {neff['psr_or_dsr']:.4f} | {n17['psr_or_dsr']:.4f} | {n87['psr_or_dsr']:.4f} |"
            )

    lines.extend(
        [
            "",
            "## 3. Random-Entry Timing Baseline Lift (`1,000` perms, week-clustered 95% CI, `2020–2024`)",
            "",
            "| Series | Matched | Obs Exp R | Obs PF | 50/50 Null Exp R | 50/50 Lift R [95% CI] | 50/50 p | Drift Null Exp R | Drift Lift R [95% CI] | Drift p |",
            "| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: |",
        ]
    )
    for key in ("es_q1x_py_1x", "es_q1x_st_ic_1x", "nq_v8_py_1x", "nq_v8_st_ic_1x"):
        b = data["audit3_baseline_lift"][key]
        lines.append(
            f"| `{key}` | {b['matched_trades']}/{b['total_observed_trades']} "
            f"| {b['observed_expectancy_r']:+.3f} | {b['observed_pf']:.3f} "
            f"| {b['null_50_50_mean_expectancy_r']:+.3f} "
            f"| {b['null_50_50_lift_r']:+.3f} [{b['null_50_50_lift_ci95'][0]:+.3f}, {b['null_50_50_lift_ci95'][1]:+.3f}] "
            f"| {b['null_50_50_p_expectancy']:.4f} "
            f"| {b['null_drift_mean_expectancy_r']:+.3f} "
            f"| {b['null_drift_lift_r']:+.3f} [{b['null_drift_lift_ci95'][0]:+.3f}, {b['null_drift_lift_ci95'][1]:+.3f}] "
            f"| {b['null_drift_p_expectancy']:.4f} |"
        )

    lines.extend(
        [
            "",
            "## 4. Fat-Tail & Block-Bootstrap Prop MC (`10,000` paths, `0.50%/leg`, `2020–2024`)",
            "",
            "| Broker | Preset | Stress | `500d` Pass / Blow / fBlow (G4) | `1000d` Pass / Blow / fBlow (G4) |",
            "| :--- | :--- | :--- | :---: | :---: |",
        ]
    )
    for bid in ("icmarkets", "pepperstone"):
        for preset, scenarios in data["audit4_stress_prop_mc"][bid].items():
            for sc_name, sc in scenarios.items():
                p5 = sc["h_500d"]
                p10 = sc["h_1000d"]
                lines.append(
                    f"| {bid} | `{preset}` | `{sc_name}` "
                    f"| {p5['combined_pass_rate']*100:.1f}% / {p5['blowup_rate']*100:.1f}% / {p5['funded_trailing_blowup_rate']*100:.1f}% ({'PASS' if p5['passes_g4'] else 'FAIL'}) "
                    f"| {p10['combined_pass_rate']*100:.1f}% / {p10['blowup_rate']*100:.1f}% / {p10['funded_trailing_blowup_rate']*100:.1f}% ({'PASS' if p10['passes_g4'] else 'FAIL'}) |"
                )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    assert_range_allowed(FIVE_YR_START, FIVE_YR_END)
    reg_before = _snapshot_registries()

    bars_nq_5y = normalize_bars_df(pd.read_parquet(_DATA_DIR / "bars_15m.parquet"))
    bars_es_5y = normalize_bars_df(pd.read_parquet(_DATA_DIR / "bars_15m_sp500.parquet"))
    end_excl_ms = date_to_utc_ms(FIVE_YR_END, end_of_day=True)
    bars_nq_5y = bars_nq_5y.loc[bars_nq_5y["ts_ms"] < end_excl_ms].reset_index(drop=True)
    bars_es_5y = bars_es_5y.loc[bars_es_5y["ts_ms"] < end_excl_ms].reset_index(drop=True)

    # Audit 1: QT-Dual v2 IS 17-trial matrix
    audit1, n_eff_map = _audit_v2_trial_matrix(bars_nq_5y, bars_es_5y)
    n_eff_comb_int = max(1, int(round(n_eff_map["v2_combined_nq_es_all_17"])))
    n_eff_es_q1x_int = max(1, int(round(n_eff_map["v2_es_q1x_only"])))
    print(
        f"[Audit 1] v2 reconstruction parity max_es_pf_diff={audit1['max_es_pf_diff']:.2e}, "
        f"max_comb_sr_diff={audit1['max_comb_sr_diff']:.2e}"
    )

    # Load StrategyTune v2.1 5Y real-tick exports for IC Markets & Pepperstone
    pooled_stats = v21.compute_pooled_v1_v2_sr_stats(_V1_REG, _V2_REG)
    emp_std_v2 = pooled_stats["empirical_sr_std_v2"]
    emp_std_pooled = pooled_stats["empirical_sr_std_pooled"]

    audit2: dict[str, Any] = {}
    audit4: dict[str, Any] = {}
    ic_es_st_ov1 = []
    ic_nq_st_ov1 = []

    stress_matrix = {
        "ftmo_strict": [
            ("iid", 1.0, None),
            ("block10", 10.0, None),
            ("block20_t35", 20.0, 3.5),
        ],
        "ftmo_swing": [
            ("iid", 1.0, None),
            ("block10_t35", 10.0, 3.5),
        ],
        "fundednext_2step": [
            ("iid", 1.0, None),
            ("block10_t35", 10.0, 3.5),
        ],
    }

    for broker_id, _broker_label, prefix, _title in v21.BROKER_SPECS:
        es_by, _ = v21._load_st_year_exports(
            v21._DEFAULT_RUNS_DIR,
            f"st_v2_q1x_{{yr}}_sp500_{broker_id}_trades.json",
            id_prefix=f"ES_Q1X_{prefix}",
            expected_ticker="S&P 500",
            expected_provider=broker_id,
            grade="A+",
            years=v21.FIVE_YR_YEARS,
        )
        nq_by, _ = v21._load_st_year_exports(
            v21._DEFAULT_RUNS_DIR,
            f"st_i5_d1atr015_{{yr}}_{broker_id}_trades.json",
            id_prefix=f"NQ_AMDX_{prefix}",
            expected_ticker="Nasdaq 100",
            expected_provider=broker_id,
            grade="A+",
            years=v21.FIVE_YR_YEARS,
        )
        es_raw = v21._concat_years(es_by, years=v21.FIVE_YR_YEARS)
        nq_raw = v21._concat_years(nq_by, years=v21.FIVE_YR_YEARS)
        ov1 = v21.apply_per_symbol_overlay(
            {v21.LEG_ES: es_raw, v21.LEG_NQ: nq_raw}, stress_multiplier=1.0
        )
        if broker_id == "icmarkets":
            ic_es_st_ov1 = ov1[v21.LEG_ES]
            ic_nq_st_ov1 = ov1[v21.LEG_NQ]

        port_cfg = PortfolioConfig(
            starting_balance=STARTING_BALANCE,
            per_leg_risk_pct=v21.FROZEN_RISK_PCT,
            max_open_risk_pct=1.50,
            portfolio_daily_breaker_pct=2.0,
            tie_break_order=(v21.LEG_ES, v21.LEG_NQ),
        )
        port_res = PortfolioSimulator(port_cfg).merge(
            ov1, start_date=FIVE_YR_START, end_date=FIVE_YR_END
        )

        # Audit 2: PSR, MinTRL & N_eff-adjusted DSR
        leg_series = {
            "combined": port_res.daily_returns,
            "es_q1x_v1": build_daily_returns_from_trades(
                ov1[v21.LEG_ES], STARTING_BALANCE, start_date=FIVE_YR_START, end_date=FIVE_YR_END
            ),
            "nq_amdx_v8": build_daily_returns_from_trades(
                ov1[v21.LEG_NQ], STARTING_BALANCE, start_date=FIVE_YR_START, end_date=FIVE_YR_END
            ),
        }
        b_out: dict[str, Any] = {}
        for leg_name, ser in leg_series.items():
            arr = ser.to_numpy(dtype=np.float64)
            b_out[leg_name] = {
                "n_1": min_track_record_length(arr, n_trials=1, confidence=0.95),
                "n_eff_es_q1x": min_track_record_length(
                    arr, n_trials=n_eff_es_q1x_int, confidence=0.95, sr_trials_std=emp_std_v2
                ),
                "n_eff_v2_comb": min_track_record_length(
                    arr, n_trials=n_eff_comb_int, confidence=0.95, sr_trials_std=emp_std_v2
                ),
                "n_v2_17": min_track_record_length(
                    arr,
                    n_trials=int(pooled_stats["n_v2_selection"]),
                    confidence=0.95,
                    sr_trials_std=emp_std_v2,
                ),
                "n_pooled_87": min_track_record_length(
                    arr,
                    n_trials=int(pooled_stats["n_total_selection"]),
                    confidence=0.95,
                    sr_trials_std=emp_std_pooled,
                ),
            }
        audit2[broker_id] = b_out

        # Audit 4: Stress Prop MC across presets & block/fat-tail scenarios
        p_out: dict[str, Any] = {}
        for preset_name, scenarios in stress_matrix.items():
            p_cfg = prop_config_preset(preset_name, n_simulations=10_000, seed=42)  # type: ignore[arg-type]
            sim = PropSimulator(p_cfg)
            sc_out: dict[str, Any] = {}
            for sc_name, blk, df in scenarios:
                s500 = sim.simulate_from_trades(
                    port_res.trades,
                    risk_pcts=(v21.FROZEN_RISK_PCT,),
                    cost_jitter_r=0.05,
                    max_challenge_days=500,
                    conservative_missing_mae=True,
                    aggregate_overlapping_mae=True,
                    block_length=blk,
                    fat_tail_df=df,
                )[0]
                s1000 = sim.simulate_from_trades(
                    port_res.trades,
                    risk_pcts=(v21.FROZEN_RISK_PCT,),
                    cost_jitter_r=0.05,
                    max_challenge_days=1000,
                    conservative_missing_mae=True,
                    aggregate_overlapping_mae=True,
                    block_length=blk,
                    fat_tail_df=df,
                )[0]
                sc_out[sc_name] = {
                    "block_length": blk,
                    "fat_tail_df": df,
                    "h_500d": v21._prop_summary_dict(s500),
                    "h_1000d": v21._prop_summary_dict(s1000),
                }
            p_out[preset_name] = sc_out
        audit4[broker_id] = p_out
        print(f"[Audit 2 & 4] Completed {broker_id} ({len(port_res.trades)} trades)")

    # Audit 3: Random-entry timing baseline lift (Python 1x + ST IC Markets 1x)
    es_cfg_v1 = QtQ1xConfig(tdo_filter="with_tdo", base_risk_pct=0.50)
    es_py_res = run_qt_q1x_backtest(
        bars_es_5y, es_cfg_v1, cost_config_for_symbol("SP500"), starting_balance=STARTING_BALANCE
    )
    nq_cfg_v8 = replace(
        StrategyConfig(),
        scale_mode="daily_atr",
        sl_cap_mode="atr_d1",
        sl_cap_d1_atr_mult=0.15,
        trade_b_setups=False,
        management_mode="be_1r",
        ny_am_entry_start_min=480,
        ny_pm_entry_end_min=870,
        min_rr=3.0,
        htf_close_timing="bar_close",
        early_close_eod=True,
        base_risk_pct=0.50,
    )
    nq_py_res = BacktestSimulator(
        nq_cfg_v8, cost_config_for_symbol("NAS100"), starting_balance=STARTING_BALANCE
    ).run(bars_nq_5y)

    audit3 = {
        "es_q1x_py_1x": evaluate_random_entry_baseline_lift(
            bars_es_5y,
            es_py_res.trades,
            cost_config_for_symbol("SP500"),
            label="es_q1x_py_1x",
            entry_window_ny_min=(600, 720),
            eod_flat_min_ny=945,
            management_mode="set_and_forget",
            early_close_eod=True,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            n_permutations=1000,
            n_cluster_boot=1000,
            seed=42,
        ).to_dict(),
        "es_q1x_st_ic_1x": evaluate_random_entry_baseline_lift(
            bars_es_5y,
            ic_es_st_ov1,
            cost_config_for_symbol("SP500"),
            label="es_q1x_st_ic_1x",
            entry_window_ny_min=(600, 720),
            eod_flat_min_ny=945,
            management_mode="set_and_forget",
            early_close_eod=True,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            n_permutations=1000,
            n_cluster_boot=1000,
            seed=42,
        ).to_dict(),
        "nq_v8_py_1x": evaluate_random_entry_baseline_lift(
            bars_nq_5y,
            nq_py_res.trades,
            cost_config_for_symbol("NAS100"),
            label="nq_v8_py_1x",
            entry_window_ny_min=(480, 870),
            eod_flat_min_ny=960,
            management_mode="be_1r",
            early_close_eod=True,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            n_permutations=1000,
            n_cluster_boot=1000,
            seed=42,
        ).to_dict(),
        "nq_v8_st_ic_1x": evaluate_random_entry_baseline_lift(
            bars_nq_5y,
            ic_nq_st_ov1,
            cost_config_for_symbol("NAS100"),
            label="nq_v8_st_ic_1x",
            entry_window_ny_min=(480, 870),
            eod_flat_min_ny=960,
            management_mode="be_1r",
            early_close_eod=True,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            n_permutations=1000,
            n_cluster_boot=1000,
            seed=42,
        ).to_dict(),
    }
    print("[Audit 3] Random-entry baseline lift completed")

    # Verify all 3 registries are byte-for-byte unchanged and OOS == 0
    reg_after = _snapshot_registries()
    for label in ("v1", "v2", "v3"):
        if reg_before[label]["sha256"] != reg_after[label]["sha256"]:
            raise AssertionError(f"Registry {label} was modified during read-only audit!")

    payload = {
        "audit_name": "qt_specialist_v2_1_validation_audit",
        "window_is": f"{IS_START}..{IS_END}",
        "window_5y": f"{FIVE_YR_START}..{FIVE_YR_END}",
        "account_currency": "USD",
        "starting_balance_usd": STARTING_BALANCE,
        "frozen_risk_pct_per_leg": v21.FROZEN_RISK_PCT,
        "new_selection_trials": 0,
        "locked_oos_sealed": True,
        "registries_unchanged": True,
        "registries": reg_after,
        "n_eff_summary": n_eff_map,
        "audit1_v2_trial_matrix": audit1,
        "audit2_psr_mintrl_dsr": audit2,
        "audit3_baseline_lift": audit3,
        "audit4_stress_prop_mc": audit4,
    }

    json_path = _REPORTS_DIR / "qt_specialist_v2_1_validation_audit.json"
    md_path = _REPORTS_DIR / "qt_specialist_v2_1_validation_audit.md"
    json_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _write_markdown_report(md_path, _sanitize_json(payload))
    print(f"Saved: {json_path.name}, {md_path.name}")
    print(f"Registries unchanged (SHA-256 verified), OOS=0 across v1/v2/v3.")


if __name__ == "__main__":
    main()
