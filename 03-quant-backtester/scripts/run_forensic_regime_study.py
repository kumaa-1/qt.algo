"""Zero-retuning Forensic Regime Study (2020-2026) for QT-Specialist v2.1.

Strictly diagnostic / descriptive:
- ZERO strategy edits, ZERO parameter changes, ZERO threshold optimization.
- ZERO modifications to v1/v2/v3 experiment registries or M15 parquets.
- Cross-links all 7-year real-tick StrategyTune trades (IC Markets & Pepperstone)
  with single-source IC Markets daily regime & QT-mechanism features.
- Performs exact threefold Oaxaca-Blinder decomposition (Composition /
  Within-Regime Decay / Interaction) using strictly causal 2020-2023 IS
  regime thresholds.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
for _p in (str(_PKG_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from quant_lab.engine.macro_calendar import count_news_window_violations  # noqa: E402
from quant_lab.engine.sessions import civil_from_days, qt_day_date_str  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402

import run_qt_specialist_v2_1 as v21  # noqa: E402

ALL_YEARS: tuple[str, ...] = ("2020", "2021", "2022", "2023", "2024", "2025", "2026")
ERAS: dict[str, tuple[str, ...]] = {
    "2020-2021": ("2020", "2021"),
    "2022-2023": ("2022", "2023"),
    "2024": ("2024",),
    "2025-2026": ("2025", "2026"),
    "2024-2026": ("2024", "2025", "2026"),
    "2020-2023": ("2020", "2021", "2022", "2023"),
    "2020-2026": ALL_YEARS,
}
DISPLAY_ERAS: tuple[str, ...] = ("2020-2021", "2022-2023", "2024", "2025-2026", "2024-2026")

_DOW_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_REPORTS_DIR = _PKG_ROOT / "reports"
_RUNS_DIR = v21._DEFAULT_RUNS_DIR
_DAILY_JSON = _REPORTS_DIR / "forensic_regime_daily_icmarkets_2020_2026.json"
_OUT_JSON = _REPORTS_DIR / "qt_specialist_v2_1_forensic_regime_study.json"
_OUT_MD = _REPORTS_DIR / "qt_specialist_v2_1_forensic_regime_study.md"
_SEED = 42
_N_PERMS = 2000


def _pf_from_rs(rs: list[float]) -> float:
    gp = sum(x for x in rs if x > 0.0)
    gl = abs(sum(x for x in rs if x < 0.0))
    if gl > 0.0:
        return float(gp / gl)
    return math.inf if gp > 0.0 else 0.0


def _mean(vals: list[float]) -> float | None:
    if not vals:
        return None
    return float(sum(vals) / len(vals))


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    return float(np.median(np.asarray(vals, dtype=float)))


def _perm_diff_test(
    a: list[float],
    b: list[float],
    *,
    n_perms: int = _N_PERMS,
    seed: int = _SEED,
) -> dict[str, Any]:
    """Two-sided permutation test for mean(b) - mean(a) + bootstrap 95% CI."""
    if len(a) < 2 or len(b) < 2:
        return {
            "n_a": len(a),
            "n_b": len(b),
            "mean_a": _mean(a),
            "mean_b": _mean(b),
            "diff": None,
            "ci95": None,
            "p_value": None,
        }
    arr_a = np.asarray(a, dtype=float)
    arr_b = np.asarray(b, dtype=float)
    obs = float(arr_b.mean() - arr_a.mean())
    pooled = np.concatenate([arr_a, arr_b])
    n_a = len(arr_a)
    rng = np.random.default_rng(seed)

    exceed = 0
    for _ in range(n_perms):
        perm = rng.permutation(pooled)
        diff = float(perm[n_a:].mean() - perm[:n_a].mean())
        if abs(diff) >= abs(obs) - 1e-12:
            exceed += 1
    p_val = float((exceed + 1) / (n_perms + 1))

    boot_diffs = np.empty(n_perms, dtype=float)
    for i in range(n_perms):
        sa = arr_a[rng.integers(0, n_a, size=n_a)].mean()
        sb = arr_b[rng.integers(0, len(arr_b), size=len(arr_b))].mean()
        boot_diffs[i] = sb - sa
    lo, hi = np.percentile(boot_diffs, [2.5, 97.5])
    return {
        "n_a": int(n_a),
        "n_b": int(len(arr_b)),
        "mean_a": float(arr_a.mean()),
        "mean_b": float(arr_b.mean()),
        "diff": obs,
        "ci95": [float(lo), float(hi)],
        "p_value": p_val,
    }


def oaxaca_blinder_threefold(
    ref_rows: list[dict[str, Any]],
    decay_rows: list[dict[str, Any]],
    group_key: str,
    value_key: str = "r_1x",
) -> dict[str, Any]:
    """Exact threefold Oaxaca-Blinder decomposition of mean(decay) - mean(ref).

    Delta E = E_decay - E_ref = composition + within_regime + interaction.
    Handles groups present in only one period cleanly by using the overall group
    fallback or zero-weight contribution while preserving the exact identity:
      sum_g (w1 - w0) * mu0 + sum_g w0 * (mu1 - mu0) + sum_g (w1 - w0) * (mu1 - mu0)
      = sum_g w1 * mu1 - sum_g w0 * mu0 = E_decay - E_ref.
    """
    ref_g: dict[str, list[float]] = defaultdict(list)
    dec_g: dict[str, list[float]] = defaultdict(list)
    for r in ref_rows:
        g = r.get(group_key)
        v = r.get(value_key)
        if g is not None and v is not None and math.isfinite(float(v)):
            ref_g[str(g)].append(float(v))
    for r in decay_rows:
        g = r.get(group_key)
        v = r.get(value_key)
        if g is not None and v is not None and math.isfinite(float(v)):
            dec_g[str(g)].append(float(v))

    n_ref = sum(len(vs) for vs in ref_g.values())
    n_dec = sum(len(vs) for vs in dec_g.values())
    if n_ref == 0 or n_dec == 0:
        return {"error": "empty_group", "n_ref": n_ref, "n_decay": n_dec}

    e_ref = sum(sum(vs) for vs in ref_g.values()) / n_ref
    e_dec = sum(sum(vs) for vs in dec_g.values()) / n_dec
    delta_e = e_dec - e_ref

    groups = sorted(set(ref_g.keys()) | set(dec_g.keys()))
    comp = 0.0
    within = 0.0
    inter = 0.0
    detail: dict[str, Any] = {}
    for g in groups:
        rv = ref_g.get(g, [])
        dv = dec_g.get(g, [])
        w0 = len(rv) / n_ref
        w1 = len(dv) / n_dec
        mu0 = (sum(rv) / len(rv)) if rv else 0.0
        mu1 = (sum(dv) / len(dv)) if dv else 0.0
        g_comp = (w1 - w0) * mu0
        g_within = w0 * (mu1 - mu0)
        g_inter = (w1 - w0) * (mu1 - mu0)
        comp += g_comp
        within += g_within
        inter += g_inter
        detail[g] = {
            "n_ref": len(rv),
            "n_decay": len(dv),
            "w_ref": float(w0),
            "w_decay": float(w1),
            "mu_ref": float(mu0) if rv else None,
            "mu_decay": float(mu1) if dv else None,
            "delta_mu": float(mu1 - mu0) if (rv and dv) else None,
            "composition": float(g_comp),
            "within_regime": float(g_within),
            "interaction": float(g_inter),
        }

    identity_err = abs((comp + within + inter) - delta_e)
    if identity_err >= 1e-12:
        raise AssertionError(
            f"Oaxaca-Blinder identity violation for {group_key}: err={identity_err:.3e}"
        )

    denom = abs(delta_e) if abs(delta_e) > 1e-12 else None
    return {
        "group_key": group_key,
        "n_ref": int(n_ref),
        "n_decay": int(n_dec),
        "e_ref": float(e_ref),
        "e_decay": float(e_dec),
        "delta_e": float(delta_e),
        "composition": float(comp),
        "within_regime": float(within),
        "interaction": float(inter),
        "identity_err": float(identity_err),
        "pct_composition_of_drop": float(comp / delta_e * 100.0) if denom else None,
        "pct_within_of_drop": float(within / delta_e * 100.0) if denom else None,
        "pct_interaction_of_drop": float(inter / delta_e * 100.0) if denom else None,
        "groups": detail,
    }


def _summarize_trade_rows(rows: list[dict[str, Any]], *, years_span: float = 1.0) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"trades": 0}
    r_raw = [r["r_raw"] for r in rows]
    r_1x = [r["r_1x"] for r in rows]
    r_2x = [r["r_2x"] for r in rows]
    pnl_raw = [r["pnl_raw_usd"] for r in rows]
    pnl_1x = [r["pnl_1x_usd"] for r in rows]
    pnl_2x = [r["pnl_2x_usd"] for r in rows]

    wins_1x = [x for x in r_1x if x > 0.0]
    losses_1x = [x for x in r_1x if x <= 0.0]
    wins_raw = [x for x in r_raw if x > 0.0]
    avg_win_1x = _mean(wins_1x) or 0.0
    avg_loss_1x = _mean(losses_1x) or 0.0
    payoff_1x = (avg_win_1x / abs(avg_loss_1x)) if avg_loss_1x < 0.0 else None

    target_rrs = [r["target_rr"] for r in rows if r["target_rr"] > 0.0]
    realized_win_rr_ratio = (
        (avg_win_1x / float(np.median(target_rrs))) if (wins_1x and target_rrs) else None
    )
    cost_drag_r = [r["r_raw"] - r["r_1x"] for r in rows]
    gp_raw = sum(x for x in r_raw if x > 0.0)
    total_drag_r = sum(cost_drag_r)

    sl_pts = [r["sl_points"] for r in rows if r["sl_points"] > 0.0]
    sl_pct = [r["sl_pct_of_price"] for r in rows if r["sl_pct_of_price"] is not None]
    sl_atr = [r["sl_to_d1_atr"] for r in rows if r["sl_to_d1_atr"] is not None]
    holds = [r["hold_min"] for r in rows]

    exit_counts: dict[str, int] = defaultdict(int)
    for r in rows:
        exit_counts[r["exit_reason"]] += 1

    return {
        "trades": int(n),
        "trades_per_yr": float(n / years_span) if years_span > 0 else float(n),
        "wr_raw": float(len(wins_raw) / n),
        "wr_1x": float(len(wins_1x) / n),
        "avg_win_r_1x": float(avg_win_1x) if wins_1x else None,
        "avg_loss_r_1x": float(avg_loss_1x) if losses_1x else None,
        "payoff_ratio_1x": float(payoff_1x) if payoff_1x is not None else None,
        "exp_r_raw": float(sum(r_raw) / n),
        "exp_r_1x": float(sum(r_1x) / n),
        "exp_r_2x": float(sum(r_2x) / n),
        "total_r_raw": float(sum(r_raw)),
        "total_r_1x": float(sum(r_1x)),
        "total_r_2x": float(sum(r_2x)),
        "pf_raw": _pf_from_rs(r_raw),
        "pf_1x": _pf_from_rs(r_1x),
        "pf_2x": _pf_from_rs(r_2x),
        "net_raw_usd": float(sum(pnl_raw)),
        "net_1x_usd": float(sum(pnl_1x)),
        "net_2x_usd": float(sum(pnl_2x)),
        "cost_drag_r_per_trade": float(total_drag_r / n),
        "cost_drag_pct_of_gross_pos_r": (
            float(total_drag_r / gp_raw * 100.0) if gp_raw > 0.0 else None
        ),
        "target_rr_mean": _mean(target_rrs),
        "target_rr_median": _median(target_rrs),
        "realized_win_to_target_rr": float(realized_win_rr_ratio)
        if realized_win_rr_ratio is not None
        else None,
        "sl_pts_mean": _mean(sl_pts),
        "sl_pts_median": _median(sl_pts),
        "sl_pct_mean": _mean(sl_pct),
        "sl_pct_median": _median(sl_pct),
        "sl_to_d1_atr_mean": _mean(sl_atr),
        "sl_to_d1_atr_median": _median(sl_atr),
        "hold_min_mean": _mean(holds),
        "hold_min_median": _median(holds),
        "exit_reasons": {k: int(v) for k, v in sorted(exit_counts.items())},
        "exit_reason_pct": {k: float(v / n * 100.0) for k, v in sorted(exit_counts.items())},
    }


def _ny_hour_bucket(ny_min: int) -> str:
    hr = ny_min // 60
    if hr <= 8:
        return "08"
    if hr == 9:
        return "09"
    if hr == 10:
        return "10"
    if hr == 11:
        return "11"
    if hr in (12, 13):
        return "12-13"
    return "14-15"


def _rr_bucket(rr: float) -> str:
    if rr < 3.0:
        return "<3.0"
    if rr <= 4.5:
        return "3.0-4.5"
    return ">4.5"


def _load_broker_leg_rows(
    *,
    broker_id: str,
    prefix: str,
    leg: str,
    daily_by_sym: dict[str, dict[str, dict[str, Any]]],
    is_thresholds: dict[str, dict[str, float]],
) -> list[dict[str, Any]]:
    if leg == "ES":
        pat = f"st_v2_q1x_{{yr}}_sp500_{broker_id}_trades.json"
        ticker = "S&P 500"
        leg_key = v21.LEG_ES
        sym_key = "SP500"
        id_pfx = f"ES_Q1X_{prefix}"
        grade = "Q1X"
    else:
        pat = f"st_i5_d1atr015_{{yr}}_{broker_id}_trades.json"
        ticker = "Nasdaq 100"
        leg_key = v21.LEG_NQ
        sym_key = "NAS100"
        id_pfx = f"NQ_AMDX_{prefix}"
        grade = None

    by_yr, _ = v21._load_st_year_exports(
        _RUNS_DIR,
        pat,
        id_prefix=id_pfx,
        expected_ticker=ticker,
        expected_provider=broker_id,
        grade=grade,
        years=ALL_YEARS,
    )
    raw_all: list[TradeRecord] = [t for yr in ALL_YEARS for t in by_yr[yr]]
    t_1x = v21.apply_per_symbol_overlay({leg_key: raw_all}, stress_multiplier=1.0)[leg_key]
    t_2x = v21.apply_per_symbol_overlay({leg_key: raw_all}, stress_multiplier=2.0)[leg_key]
    assert len(raw_all) == len(t_1x) == len(t_2x)
    news_hits: dict[str, str] = {}
    for v in count_news_window_violations(raw_all, window_min=5):
        news_hits.setdefault(str(v["trade_id"]), str(v["release_type"]))

    dmap = daily_by_sym[sym_key]
    th = is_thresholds[sym_key]

    rows: list[dict[str, Any]] = []
    for r0, r1, r2 in zip(raw_all, t_1x, t_2x):
        qt_date = qt_day_date_str(r0.qt_day_id)
        yr = qt_date[:4]
        _, _, ny_min, _ = v21._ny_clock(r0.entry_ts_ms)
        y, m, d = civil_from_days(r0.qt_day_id)
        dow = _DOW_NAMES[date(y, m, d).weekday()]
        news_type = news_hits.get(r0.trade_id)
        day = dmap.get(qt_date)
        atr_pct = day.get("atr14_pct") if day else None
        atr_pts = day.get("d1_atr_pts") if day else None
        ret20 = day.get("ret20_pct") if day else None
        er_rth = day.get("er_rth") if day else None
        q1_rng_atr = day.get("q1_rng_atr") if day else None
        lon_swp = day.get("lon_swp_code") if day else None

        vol_tercile: str | None = None
        vol_med_bin: str | None = None
        if atr_pct is not None:
            if atr_pct <= th["atr_q33"]:
                vol_tercile = "LOW_VOL"
            elif atr_pct <= th["atr_q67"]:
                vol_tercile = "MID_VOL"
            else:
                vol_tercile = "HIGH_VOL"
            vol_med_bin = "LOW_VOL" if atr_pct <= th["atr_q50"] else "HIGH_VOL"

        trend_bucket: str | None = None
        trend_bin: str | None = None
        trend_alignment: str | None = None
        if ret20 is not None:
            if ret20 < -1.5:
                trend_bucket = "DOWN_TREND"
            elif ret20 > 1.5:
                trend_bucket = "UP_TREND"
            else:
                trend_bucket = "RANGE"
            trend_bin = "BULL" if ret20 > 0.0 else "NON_BULL"
            if (r0.side == "Long" and ret20 > 0.0) or (r0.side == "Short" and ret20 < 0.0):
                trend_alignment = "WITH_TREND"
            else:
                trend_alignment = "COUNTER_TREND"

        vol_x_trend_2x2 = (
            f"{vol_med_bin}_{trend_bin}" if (vol_med_bin is not None and trend_bin is not None) else None
        )

        sl_pct = (r0.sl_points / r0.entry_price * 100.0) if r0.entry_price > 0 else None
        sl_atr = (
            (r0.sl_points / atr_pts) if (atr_pts is not None and atr_pts > 0.0) else None
        )

        rows.append(
            {
                "trade_id": r0.trade_id,
                "broker": broker_id,
                "leg": leg,
                "year": yr,
                "qt_date": qt_date,
                "side": r0.side,
                "session_block": r0.session_block,
                "ny_hour_bucket": _ny_hour_bucket(ny_min),
                "dow": dow,
                "exit_reason": r0.exit_reason,
                "hold_min": float((r0.exit_ts_ms - r0.entry_ts_ms) / 60_000.0),
                "entry_price": float(r0.entry_price),
                "sl_points": float(r0.sl_points),
                "sl_pct_of_price": float(sl_pct) if sl_pct is not None else None,
                "sl_to_d1_atr": float(sl_atr) if sl_atr is not None else None,
                "target_rr": float(r0.target_rr),
                "rr_bucket": _rr_bucket(float(r0.target_rr)),
                "r_raw": float(r0.realized_r),
                "r_1x": float(r1.realized_r),
                "r_2x": float(r2.realized_r),
                "pnl_raw_usd": float(r0.pnl_usd),
                "pnl_1x_usd": float(r1.pnl_usd),
                "pnl_2x_usd": float(r2.pnl_usd),
                "news_5m": bool(news_type is not None),
                "news_type": news_type,
                "matched_day": bool(day is not None),
                "atr14_pct": atr_pct,
                "ret20_pct": ret20,
                "er_rth": er_rth,
                "q1_rng_atr": q1_rng_atr,
                "lon_swp_code": lon_swp,
                "vol_tercile": vol_tercile,
                "trend_bucket": trend_bucket,
                "vol_x_trend_2x2": vol_x_trend_2x2,
                "trend_alignment": trend_alignment,
            }
        )
    return rows


def _summarize_daily_slice(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"days": 0}
    atr = [r["atr14_pct"] for r in rows if r["atr14_pct"] is not None]
    rng = [r["rth_rng_pct"] for r in rows if r["rth_rng_pct"] is not None]
    er = [r["er_rth"] for r in rows if r["er_rth"] is not None]
    abs_gap = [abs(r["gap_pct"]) for r in rows if r["gap_pct"] is not None]
    abs_rth = [abs(r["rth_ret_pct"]) for r in rows if r["rth_ret_pct"] is not None]
    gaps = [r["gap_pct"] for r in rows if r["gap_pct"] is not None]
    rths = [r["rth_ret_pct"] for r in rows if r["rth_ret_pct"] is not None]
    r20 = [r["ret20_pct"] for r in rows if r["ret20_pct"] is not None]
    lnr = [r["lon_ny_ratio"] for r in rows if r["lon_ny_ratio"] is not None]

    mean_abs_gap = _mean(abs_gap) or 0.0
    mean_abs_rth = _mean(abs_rth) or 0.0
    overnight_share = (
        mean_abs_gap / (mean_abs_gap + mean_abs_rth)
        if (mean_abs_gap + mean_abs_rth) > 0.0
        else None
    )

    q1_vals = [r["q1_rng_atr"] for r in rows if r["q1_rng_atr"] is not None]
    q1_pass = [1.0 if 0.12 <= v <= 0.45 else 0.0 for v in q1_vals]
    q1_brk = [r for r in rows if r["q1_brk_dir"] != 0 and r["q1_eod_r"] is not None]

    def _q1_cap_r(r: dict[str, Any]) -> float:
        out = int(r["q1_outcome"])
        if out == 1:
            return 2.0
        if out == -1:
            return -1.0
        return float(r["q1_eod_r"])

    q1_eod_rs = [float(r["q1_eod_r"]) for r in q1_brk]
    q1_cap_rs = [_q1_cap_r(r) for r in q1_brk]
    tdo_pos = [_q1_cap_r(r) for r in q1_brk if r["tdo_aligned"] == 1]
    tdo_neg = [_q1_cap_r(r) for r in q1_brk if r["tdo_aligned"] == -1]

    swp_rows = [r["lon_swp_code"] for r in rows if r["lon_swp_code"] is not None]
    swp_counts: dict[str, int] = defaultdict(int)
    for code in swp_rows:
        swp_counts[str(code)] += 1
    n_swp = len(swp_rows)
    n_swept = sum(1 for c in swp_rows if c != 0)
    n_rev = sum(1 for c in swp_rows if c in (1, -1))
    n_cont = sum(1 for c in swp_rows if c in (2, -2))
    n_whip = sum(1 for c in swp_rows if c == 3)

    return {
        "days": int(n),
        "atr14_pct_mean": _mean(atr),
        "atr14_pct_median": _median(atr),
        "rth_rng_pct_mean": _mean(rng),
        "rth_rng_pct_median": _median(rng),
        "er_rth_mean": _mean(er),
        "er_rth_median": _median(er),
        "abs_gap_pct_mean": _mean(abs_gap),
        "abs_rth_ret_pct_mean": _mean(abs_rth),
        "overnight_share": float(overnight_share) if overnight_share is not None else None,
        "cum_gap_pct": float(sum(gaps)),
        "cum_rth_ret_pct": float(sum(rths)),
        "ret20_pct_mean": _mean(r20),
        "pct_days_ret20_pos": float(sum(1 for x in r20 if x > 0.0) / len(r20) * 100.0)
        if r20
        else None,
        "lon_ny_ratio_mean": _mean(lnr),
        "q1_rng_atr_mean": _mean(q1_vals),
        "q1_box_pass_pct": float(sum(q1_pass) / len(q1_pass) * 100.0) if q1_pass else None,
        "q1_brk_days": int(len(q1_brk)),
        "q1_hit_2r_pct": float(sum(1 for r in q1_brk if r["q1_outcome"] == 1) / len(q1_brk) * 100.0)
        if q1_brk
        else None,
        "q1_hit_sl_pct": float(
            sum(1 for r in q1_brk if r["q1_outcome"] == -1) / len(q1_brk) * 100.0
        )
        if q1_brk
        else None,
        "q1_eod_pct": float(sum(1 for r in q1_brk if r["q1_outcome"] == 0) / len(q1_brk) * 100.0)
        if q1_brk
        else None,
        "q1_eod_r_mean": _mean(q1_eod_rs),
        "q1_2r_cap_r_mean": _mean(q1_cap_rs),
        "q1_tdo_aligned_r": _mean(tdo_pos),
        "q1_tdo_aligned_n": int(len(tdo_pos)),
        "q1_tdo_opposed_r": _mean(tdo_neg),
        "q1_tdo_opposed_n": int(len(tdo_neg)),
        "q1_tdo_lift_r": (
            float((_mean(tdo_pos) or 0.0) - (_mean(tdo_neg) or 0.0))
            if (tdo_pos and tdo_neg)
            else None
        ),
        "lon_swp_counts": {k: int(v) for k, v in sorted(swp_counts.items())},
        "lon_swp_pct": {k: float(v / n_swp * 100.0) for k, v in sorted(swp_counts.items())}
        if n_swp
        else {},
        "lon_swept_days": int(n_swept),
        "lon_sweep_rev_rate": float(n_rev / n_swept) if n_swept else None,
        "lon_sweep_cont_rate": float(n_cont / n_swept) if n_swept else None,
        "lon_sweep_whip_rate": float(n_whip / n_swept) if n_swept else None,
    }


def _daily_metric_list(rows: list[dict[str, Any]], key: str) -> list[float]:
    out: list[float] = []
    for r in rows:
        if key == "overnight_share":
            g = r["gap_pct"]
            rt = r["rth_ret_pct"]
            if g is not None and rt is not None and (abs(g) + abs(rt)) > 0.0:
                out.append(abs(g) / (abs(g) + abs(rt)))
        elif key == "lon_sweep_rev_rate":
            c = r["lon_swp_code"]
            if c is not None and c != 0:
                out.append(1.0 if c in (1, -1) else 0.0)
        elif key == "q1_eod_r":
            if r["q1_brk_dir"] != 0 and r["q1_eod_r"] is not None:
                out.append(float(r["q1_eod_r"]))
        else:
            v = r.get(key)
            if v is not None:
                out.append(float(v))
    return out


def _group_trade_summary(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        val = r.get(key)
        if val is not None:
            buckets[str(val)].append(r)
    return {k: _summarize_trade_rows(buckets[k], years_span=1.0) for k in sorted(buckets.keys())}


def _compute_pillar_a_leg(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_year = {
        yr: _summarize_trade_rows([r for r in rows if r["year"] == yr], years_span=1.0)
        for yr in ALL_YEARS
    }
    by_era = {
        era: _summarize_trade_rows(
            [r for r in rows if r["year"] in yrs], years_span=float(len(yrs))
        )
        for era, yrs in ERAS.items()
    }
    dir_by_era = {}
    for era, yrs in ERAS.items():
        sub = [r for r in rows if r["year"] in yrs]
        dir_by_era[era] = {
            side: _summarize_trade_rows([r for r in sub if r["side"] == side], years_span=float(len(yrs)))
            for side in ("Long", "Short")
        }
    dir_by_year = {}
    for yr in ALL_YEARS:
        sub = [r for r in rows if r["year"] == yr]
        dir_by_year[yr] = {
            side: _summarize_trade_rows([r for r in sub if r["side"] == side], years_span=1.0)
            for side in ("Long", "Short")
        }
    news_by_era = {}
    for era in ("2020-2023", "2024-2026", "2025-2026", "2020-2026"):
        yrs = ERAS[era]
        sub = [r for r in rows if r["year"] in yrs]
        news_by_era[era] = {
            "news_5m": _summarize_trade_rows([r for r in sub if r["news_5m"]], years_span=float(len(yrs))),
            "non_news": _summarize_trade_rows([r for r in sub if not r["news_5m"]], years_span=float(len(yrs))),
        }
    return {
        "total_trades": len(rows),
        "matched_days": sum(1 for r in rows if r["matched_day"]),
        "by_year": by_year,
        "by_era": by_era,
        "direction_by_era": dir_by_era,
        "direction_by_year": dir_by_year,
        "news_by_era": news_by_era,
        "session_block_by_era": {
            era: _group_trade_summary([r for r in rows if r["year"] in ERAS[era]], "session_block")
            for era in ("2020-2023", "2024-2026")
        },
        "ny_hour_by_era": {
            era: _group_trade_summary([r for r in rows if r["year"] in ERAS[era]], "ny_hour_bucket")
            for era in ("2020-2023", "2024-2026")
        },
        "dow_by_era": {
            era: _group_trade_summary([r for r in rows if r["year"] in ERAS[era]], "dow")
            for era in ("2020-2023", "2024-2026")
        },
        "rr_bucket_by_era": {
            era: _group_trade_summary([r for r in rows if r["year"] in ERAS[era]], "rr_bucket")
            for era in ("2020-2023", "2024-2026")
        },
    }


def _build_study() -> dict[str, Any]:
    daily_payload = json.loads(_DAILY_JSON.read_text(encoding="utf-8"))
    daily_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    is_thresholds: dict[str, dict[str, float]] = {}

    for sym in ("NAS100", "SP500"):
        s_rows = daily_payload["symbols"][sym]
        daily_by_sym[sym] = {r["d"]: r for r in s_rows}
        is_atrs = [
            float(r["atr14_pct"])
            for r in s_rows
            if r["d"][:4] in ERAS["2020-2023"] and r["atr14_pct"] is not None
        ]
        q33, q50, q67 = np.percentile(np.asarray(is_atrs, dtype=float), [100.0 / 3.0, 50.0, 200.0 / 3.0])
        is_thresholds[sym] = {
            "atr_q33": float(q33),
            "atr_q50": float(q50),
            "atr_q67": float(q67),
            "ret20_low": -1.5,
            "ret20_high": 1.5,
        }

    # Pillar A — trade rows for both brokers & both legs
    trade_rows: dict[str, dict[str, list[dict[str, Any]]]] = {}
    pillar_a: dict[str, dict[str, Any]] = {}
    broker_divergence: dict[str, Any] = {}
    for broker_id, _, pfx, _ in v21.BROKER_SPECS:
        trade_rows[broker_id] = {}
        pillar_a[broker_id] = {}
        for leg in ("ES", "NQ"):
            rows = _load_broker_leg_rows(
                broker_id=broker_id,
                prefix=pfx,
                leg=leg,
                daily_by_sym=daily_by_sym,
                is_thresholds=is_thresholds,
            )
            trade_rows[broker_id][leg] = rows
            pillar_a[broker_id][leg] = _compute_pillar_a_leg(rows)

    for leg in ("ES", "NQ"):
        broker_divergence[leg] = {}
        for era in DISPLAY_ERAS:
            ic_e = pillar_a["icmarkets"][leg]["by_era"][era]
            pep_e = pillar_a["pepperstone"][leg]["by_era"][era]
            broker_divergence[leg][era] = {
                "ic_trades": ic_e["trades"],
                "pep_trades": pep_e["trades"],
                "wr_diff_ic_minus_pep": float(ic_e["wr_1x"] - pep_e["wr_1x"]),
                "exp_r_diff_ic_minus_pep": float(ic_e["exp_r_1x"] - pep_e["exp_r_1x"]),
                "pf_diff_ic_minus_pep": float(ic_e["pf_1x"] - pep_e["pf_1x"]),
            }

    # Pillar B — market regime & QT-mechanism shifts (IC Markets single source)
    pillar_b: dict[str, Any] = {}
    shift_metrics = (
        "atr14_pct",
        "er_rth",
        "overnight_share",
        "q1_rng_atr",
        "q1_eod_r",
        "lon_sweep_rev_rate",
        "ret20_pct",
    )
    for sym in ("NAS100", "SP500"):
        s_rows = daily_payload["symbols"][sym]
        by_year = {
            yr: _summarize_daily_slice([r for r in s_rows if r["d"][:4] == yr]) for yr in ALL_YEARS
        }
        by_era = {
            era: _summarize_daily_slice([r for r in s_rows if r["d"][:4] in yrs])
            for era, yrs in ERAS.items()
        }
        tests_peak_vs_decay = {}
        tests_is_vs_decay = {}
        for mk in shift_metrics:
            a_peak = _daily_metric_list([r for r in s_rows if r["d"][:4] in ERAS["2022-2023"]], mk)
            a_is = _daily_metric_list([r for r in s_rows if r["d"][:4] in ERAS["2020-2023"]], mk)
            b_dec = _daily_metric_list([r for r in s_rows if r["d"][:4] in ERAS["2024-2026"]], mk)
            tests_peak_vs_decay[mk] = _perm_diff_test(a_peak, b_dec, seed=_SEED)
            tests_is_vs_decay[mk] = _perm_diff_test(a_is, b_dec, seed=_SEED + 1)
        pillar_b[sym] = {
            "total_days": len(s_rows),
            "by_year": by_year,
            "by_era": by_era,
            "shift_tests_2022_23_vs_2024_26": tests_peak_vs_decay,
            "shift_tests_2020_23_vs_2024_26": tests_is_vs_decay,
        }

    # Pillar C — causal cross-link & Oaxaca-Blinder decomposition (IC Markets primary, Pep parity check)
    pillar_c: dict[str, Any] = {}
    group_keys = ("vol_tercile", "trend_bucket", "vol_x_trend_2x2", "side", "trend_alignment")
    comparisons = (
        ("is_2020_23_vs_decay_2024_26", "2020-2023", "2024-2026"),
        ("is_2020_23_vs_oos_2025_26", "2020-2023", "2025-2026"),
        ("peak_2022_23_vs_decay_2024_26", "2022-2023", "2024-2026"),
        ("peak_2022_23_vs_oos_2025_26", "2022-2023", "2025-2026"),
    )
    for broker_id in ("icmarkets", "pepperstone"):
        pillar_c[broker_id] = {}
        for leg in ("ES", "NQ"):
            rows = trade_rows[broker_id][leg]
            cond_tables = {}
            for gk in group_keys:
                cond_tables[gk] = {
                    era: _group_trade_summary([r for r in rows if r["year"] in ERAS[era]], gk)
                    for era in ("2020-2023", "2022-2023", "2024-2026", "2025-2026")
                }
            oaxaca = {}
            for cname, ref_era, dec_era in comparisons:
                ref_r = [r for r in rows if r["year"] in ERAS[ref_era]]
                dec_r = [r for r in rows if r["year"] in ERAS[dec_era]]
                oaxaca[cname] = {
                    gk: oaxaca_blinder_threefold(ref_r, dec_r, gk, "r_1x") for gk in group_keys
                }
            decay_tests = {
                "2020_23_vs_2024_26": _perm_diff_test(
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2020-2023"]],
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2024-2026"]],
                    seed=_SEED + 10,
                ),
                "2020_23_vs_2025_26": _perm_diff_test(
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2020-2023"]],
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2025-2026"]],
                    seed=_SEED + 11,
                ),
                "2022_23_vs_2024_26": _perm_diff_test(
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2022-2023"]],
                    [r["r_1x"] for r in rows if r["year"] in ERAS["2024-2026"]],
                    seed=_SEED + 12,
                ),
            }
            pillar_c[broker_id][leg] = {
                "matched_trades": sum(1 for r in rows if r["matched_day"]),
                "total_trades": len(rows),
                "conditional_tables": cond_tables,
                "oaxaca_blinder": oaxaca,
                "decay_significance": decay_tests,
            }

    return v21._sanitize_json(
        {
            "audit_name": "qt_specialist_v2_1_forensic_regime_study",
            "scope": "ZERO retuning / diagnostic only — QT-Specialist v2.1 (2020-2026)",
            "account_currency": "USD",
            "is_thresholds_2020_2023": is_thresholds,
            "daily_source": _DAILY_JSON.name,
            "pillar_a_trade_autopsy": pillar_a,
            "broker_divergence": broker_divergence,
            "pillar_b_market_regime": pillar_b,
            "pillar_c_causal_oaxaca": pillar_c,
        }
    )


def _fmt_f(v: float | None, dec: int = 3) -> str:
    return "n/a" if v is None or not math.isfinite(v) else f"{v:.{dec}f}"


def _fmt_pct(v: float | None, dec: int = 1) -> str:
    return "n/a" if v is None or not math.isfinite(v) else f"{v:.{dec}f}%"


def _fmt_usd(v: float | None) -> str:
    return "n/a" if v is None or not math.isfinite(v) else f"`${v:+,.2f}`"


def _write_markdown_report(study: dict[str, Any], path: Path) -> None:
    lines: list[str] = [
        "# QT-Specialist v2.1 — Zero-Retuning Forensic Regime Study (`2020–2026`)",
        "",
        "- **Scope:** Strictly diagnostic / descriptive (zero edits, zero parameter tuning, registries untouched).",
        "- **Data:** 28 StrategyTune real-tick trade exports (`IC Markets` & `Pepperstone`, `USD`) cross-linked to single-source IC Markets daily regime features (`1,798` days/symbol, `2020-01-02..2026-12-18`).",
        "",
        "## 1. Pillar A — Yearly & Era Trade Anatomy (IC Markets, `1×` Costs, `USD`)",
        "",
    ]
    for leg, label in (("NQ", "NQ NY-AMDX v8"), ("ES", "ES QT-Q1X v1")):
        lines.append(f"### {label} — By Era (IC Markets)")
        lines.append("")
        lines.append(
            "| Era | Trades | WR (`1×`) | Avg Win R | Avg Loss R | Payoff | Exp R (`1×`) | PF (`1×`) | Net (`USD`) | Drag R/t | `SL %` Px | `SL/ATR` | Hold (m) |"
        )
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | ---: | :---: | :---: | :---: | :---: |")
        for era in DISPLAY_ERAS:
            e = study["pillar_a_trade_autopsy"]["icmarkets"][leg]["by_era"][era]
            lines.append(
                f"| `{era}` | {e['trades']} | {_fmt_pct(e['wr_1x']*100)} | {_fmt_f(e['avg_win_r_1x'],2)} | "
                f"{_fmt_f(e['avg_loss_r_1x'],2)} | {_fmt_f(e['payoff_ratio_1x'],2)} | "
                f"{_fmt_f(e['exp_r_1x'],3)} | {_fmt_f(e['pf_1x'],3)} | {_fmt_usd(e['net_1x_usd'])} | "
                f"{_fmt_f(e['cost_drag_r_per_trade'],3)} | {_fmt_pct(e['sl_pct_mean'],2)} | "
                f"{_fmt_f(e['sl_to_d1_atr_mean'],2)} | {_fmt_f(e['hold_min_mean'],0)} |"
            )
        lines.append("")
        lines.append(f"### {label} — Long vs Short by Era (IC Markets, `1×`)")
        lines.append("")
        lines.append("| Era | Side | Trades | Share | WR (`1×`) | Exp R (`1×`) | PF (`1×`) | Net (`USD`) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |")
        for era in ("2020-2021", "2022-2023", "2024", "2025-2026", "2024-2026"):
            tot = study["pillar_a_trade_autopsy"]["icmarkets"][leg]["by_era"][era]["trades"]
            for side in ("Long", "Short"):
                s = study["pillar_a_trade_autopsy"]["icmarkets"][leg]["direction_by_era"][era][side]
                if s["trades"] == 0:
                    continue
                sh = s["trades"] / tot * 100.0 if tot else 0.0
                lines.append(
                    f"| `{era}` | {side} | {s['trades']} | {sh:.1f}% | {_fmt_pct(s['wr_1x']*100)} | "
                    f"{_fmt_f(s['exp_r_1x'],3)} | {_fmt_f(s['pf_1x'],3)} | {_fmt_usd(s['net_1x_usd'])} |"
                )
        lines.append("")

    # Macro news check on NQ v8
    lines.append("### Macro News (`±5m`) Impact Check — `NQ NY-AMDX v8` (IC Markets)")
    lines.append("")
    lines.append("| Era | News Trades | News Exp R (`1×`) | News Net (`USD`) | Non-News Trades | Non-News Exp R (`1×`) | Non-News PF (`1×`) |")
    lines.append("| :--- | :---: | :---: | ---: | :---: | :---: | :---: |")
    for era in ("2020-2023", "2024-2026", "2025-2026"):
        nb = study["pillar_a_trade_autopsy"]["icmarkets"]["NQ"]["news_by_era"][era]
        n1, n0 = nb["news_5m"], nb["non_news"]
        lines.append(
            f"| `{era}` | {n1['trades']} | {_fmt_f(n1.get('exp_r_1x'),3)} | {_fmt_usd(n1.get('net_1x_usd'))} | "
            f"{n0['trades']} | {_fmt_f(n0.get('exp_r_1x'),3)} | {_fmt_f(n0.get('pf_1x'),3)} |"
        )
    lines.append("")

    # Pillar B
    lines.append("## 2. Pillar B — Market Regime & QT-Mechanism Shift (`2020–2026`, IC Markets)")
    lines.append("")
    for sym in ("NAS100", "SP500"):
        lines.append(f"### {sym} — By Era")
        lines.append("")
        lines.append(
            "| Era | Days | `ATR14 %` | `RTH Rng %` | `ER RTH` | Ovn Share | `Q1/ATR` | Q1 2R% | Q1 TDO Lift R | Lon Rev% | Lon Whip% | `Ret20 > 0%` |"
        )
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for era in DISPLAY_ERAS:
            b = study["pillar_b_market_regime"][sym]["by_era"][era]
            lines.append(
                f"| `{era}` | {b['days']} | {_fmt_pct(b['atr14_pct_mean'],2)} | {_fmt_pct(b['rth_rng_pct_mean'],2)} | "
                f"{_fmt_f(b['er_rth_mean'],3)} | {_fmt_pct((b['overnight_share'] or 0)*100,1)} | "
                f"{_fmt_f(b['q1_rng_atr_mean'],3)} | {_fmt_pct(b['q1_hit_2r_pct'],1)} | "
                f"{_fmt_f(b['q1_tdo_lift_r'],3)} | {_fmt_pct((b['lon_sweep_rev_rate'] or 0)*100,1)} | "
                f"{_fmt_pct((b['lon_sweep_whip_rate'] or 0)*100,1)} | {_fmt_pct(b['pct_days_ret20_pos'],1)} |"
            )
        lines.append("")
        lines.append(f"### {sym} — Shift Significance (`2022–2023` vs `2024–2026`, 2,000 perms)")
        lines.append("")
        lines.append("| Metric | `2022–2023` | `2024–2026` | Diff | 95% CI | `p`-value |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
        for mk, t in study["pillar_b_market_regime"][sym]["shift_tests_2022_23_vs_2024_26"].items():
            ci = f"[{t['ci95'][0]:+.4f}, {t['ci95'][1]:+.4f}]" if t["ci95"] else "n/a"
            lines.append(
                f"| `{mk}` | {_fmt_f(t['mean_a'],4)} | {_fmt_f(t['mean_b'],4)} | {_fmt_f(t['diff'],4)} | {ci} | {_fmt_f(t['p_value'],4)} |"
            )
        lines.append("")

    # Pillar C
    lines.append("## 3. Pillar C — Oaxaca-Blinder Decomposition (IC Markets, `1×` Expectancy R)")
    lines.append("")
    for leg, label in (("NQ", "NQ NY-AMDX v8"), ("ES", "ES QT-Q1X v1")):
        sig = study["pillar_c_causal_oaxaca"]["icmarkets"][leg]["decay_significance"]
        lines.append(f"### {label} — Decay Significance & Decomposition")
        lines.append("")
        for sk, sv in sig.items():
            ci = f"[{sv['ci95'][0]:+.3f}, {sv['ci95'][1]:+.3f}]" if sv["ci95"] else "n/a"
            lines.append(
                f"- `{sk}`: `E_ref={_fmt_f(sv['mean_a'],3)}` → `E_dec={_fmt_f(sv['mean_b'],3)}` "
                f"(`Δ={_fmt_f(sv['diff'],3)}R`, 95% CI `{ci}`, `p={_fmt_f(sv['p_value'],4)}`)"
            )
        lines.append("")
        lines.append("| Comparison | Grouping | `E_ref` | `E_dec` | `ΔE` | Composition (Mix) | Within-Regime | Interaction |")
        lines.append("| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for cname in ("is_2020_23_vs_decay_2024_26", "peak_2022_23_vs_decay_2024_26"):
            for gk in ("vol_tercile", "trend_bucket", "vol_x_trend_2x2", "side", "trend_alignment"):
                ob = study["pillar_c_causal_oaxaca"]["icmarkets"][leg]["oaxaca_blinder"][cname][gk]
                lines.append(
                    f"| `{cname}` | `{gk}` | {_fmt_f(ob['e_ref'],3)} | {_fmt_f(ob['e_decay'],3)} | "
                    f"{_fmt_f(ob['delta_e'],3)} | {_fmt_f(ob['composition'],3)} | "
                    f"{_fmt_f(ob['within_regime'],3)} | {_fmt_f(ob['interaction'],3)} |"
                )
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


def _generate_charts(study: dict[str, Any], charts_dir: Path, pylibs: Path | None) -> None:
    if pylibs is not None and str(pylibs) not in sys.path:
        sys.path.insert(0, str(pylibs))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "figure.facecolor": "#0f141c",
            "axes.facecolor": "#151c26",
            "axes.edgecolor": "#2c384a",
            "axes.labelcolor": "#dce4ef",
            "text.color": "#dce4ef",
            "xtick.color": "#b4c0d0",
            "ytick.color": "#b4c0d0",
            "grid.color": "#263242",
            "grid.alpha": 0.65,
            "legend.facecolor": "#151c26",
            "legend.edgecolor": "#2c384a",
            "font.size": 9.5,
        }
    )

    c_nq = "#38bdf8"  # sky blue
    c_es = "#a78bfa"  # violet
    c_pos = "#34d399"  # emerald
    c_neg = "#f87171"  # coral red
    c_amber = "#fbbf24"
    c_muted = "#94a3b8"

    charts_dir.mkdir(parents=True, exist_ok=True)
    yrs = list(ALL_YEARS)
    x = np.arange(len(yrs))
    w = 0.36

    # Chart 1: Yearly Decay Anatomy (2x2)
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2), dpi=160)
    fig.suptitle(
        "Forensic Chart 1 — Yearly Trade Decay Anatomy (IC Markets, 2020–2026, Zero Retuning)",
        fontsize=13,
        fontweight="bold",
        y=0.97,
    )
    nq_y = [study["pillar_a_trade_autopsy"]["icmarkets"]["NQ"]["by_year"][y] for y in yrs]
    es_y = [study["pillar_a_trade_autopsy"]["icmarkets"]["ES"]["by_year"][y] for y in yrs]

    ax = axes[0, 0]
    ax.bar(x - w / 2, [d["total_r_1x"] for d in nq_y], width=w, color=c_nq, label="NQ NY-AMDX v8")
    ax.bar(x + w / 2, [d["total_r_1x"] for d in es_y], width=w, color=c_es, label="ES QT-Q1X v1")
    ax.axhline(0, color=c_muted, lw=1)
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.text(3.55, ax.get_ylim()[1] * 0.88, "2024–26\nDecay", color=c_amber, fontsize=7.5)
    ax.set_title("Net Realized R (1× Costs)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Total R")
    ax.grid(True, axis="y")
    ax.legend(loc="upper left", fontsize=8)

    ax = axes[0, 1]
    ax.plot(x, [d["wr_1x"] * 100 for d in nq_y], "-o", color=c_nq, lw=2, label="NQ Win Rate %")
    ax.plot(x, [d["wr_1x"] * 100 for d in es_y], "-s", color=c_es, lw=2, label="ES Win Rate %")
    ax2 = ax.twinx()
    ax2.plot(x, [d["payoff_ratio_1x"] or 0 for d in nq_y], "--^", color="#7dd3fc", lw=1.4, label="NQ Payoff (RHS)")
    ax2.plot(x, [d["payoff_ratio_1x"] or 0 for d in es_y], "--v", color="#ddd6fe", lw=1.4, label="ES Payoff (RHS)")
    ax2.tick_params(colors="#b4c0d0")
    ax2.set_ylabel("Payoff Ratio (AvgW / |AvgL|)", color="#b4c0d0")
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Win Rate vs Payoff Ratio (1×)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Win Rate (%)")
    ax.grid(True, axis="y")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=7.2)

    ax = axes[1, 0]
    ax.bar(x - w / 2, [d["trades"] for d in nq_y], width=w, color=c_nq, label="NQ v8 Trades")
    ax.bar(x + w / 2, [d["trades"] for d in es_y], width=w, color=c_es, label="ES Q1X Trades")
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Annual Trade Frequency")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Trades / Year")
    ax.grid(True, axis="y")
    ax.legend(loc="upper left", fontsize=8)

    ax = axes[1, 1]
    ax.plot(x, [d["exp_r_raw"] for d in nq_y], "--o", color="#7dd3fc", lw=1.5, label="NQ Raw Exp R")
    ax.plot(x, [d["exp_r_1x"] for d in nq_y], "-o", color=c_nq, lw=2.2, label="NQ 1× Exp R")
    ax.plot(x, [d["exp_r_raw"] for d in es_y], "--s", color="#ddd6fe", lw=1.5, label="ES Raw Exp R")
    ax.plot(x, [d["exp_r_1x"] for d in es_y], "-s", color=c_es, lw=2.2, label="ES 1× Exp R")
    ax.axhline(0, color=c_muted, lw=1)
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Expectancy R: Raw vs 1× Costs (Rules Out Cost Drag)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Expectancy (R / trade)")
    ax.grid(True, axis="y")
    ax.legend(loc="lower left", fontsize=7.5, ncol=2)

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(charts_dir / "forensic_chart1_yearly_decay_anatomy.png")
    plt.close(fig)

    # Chart 2: Direction & Geometry Shifts
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2), dpi=160)
    fig.suptitle(
        "Forensic Chart 2 — Directional Split, Stop Geometry & Exit Mix (IC Markets, 1×)",
        fontsize=13,
        fontweight="bold",
        y=0.97,
    )
    era_labels = ["2020-21", "2022-23", "2024", "2025-26"]
    era_keys = ["2020-2021", "2022-2023", "2024", "2025-2026"]
    xe = np.arange(len(era_keys))

    for idx, (leg, title) in enumerate((("NQ", "NQ NY-AMDX v8 — Long vs Short Exp R"), ("ES", "ES QT-Q1X v1 — Long vs Short Exp R"))):
        ax = axes[0, idx]
        l_vals = [study["pillar_a_trade_autopsy"]["icmarkets"][leg]["direction_by_era"][ek]["Long"].get("exp_r_1x") or 0 for ek in era_keys]
        s_vals = [study["pillar_a_trade_autopsy"]["icmarkets"][leg]["direction_by_era"][ek]["Short"].get("exp_r_1x") or 0 for ek in era_keys]
        l_n = [study["pillar_a_trade_autopsy"]["icmarkets"][leg]["direction_by_era"][ek]["Long"]["trades"] for ek in era_keys]
        s_n = [study["pillar_a_trade_autopsy"]["icmarkets"][leg]["direction_by_era"][ek]["Short"]["trades"] for ek in era_keys]
        ax.bar(xe - w / 2, l_vals, width=w, color=c_pos, label="Long")
        ax.bar(xe + w / 2, s_vals, width=w, color=c_neg, label="Short")
        all_v = l_vals + s_vals + [0.0]
        span = max(all_v) - min(all_v)
        ax.set_ylim(min(all_v) - span * 0.19, max(all_v) + span * 0.17)
        for i in range(len(xe)):
            ax.text(xe[i] - w / 2, l_vals[i] + (span * 0.03 if l_vals[i] >= 0 else -span * 0.08), f"n={l_n[i]}", ha="center", fontsize=7)
            ax.text(xe[i] + w / 2, s_vals[i] + (span * 0.03 if s_vals[i] >= 0 else -span * 0.08), f"n={s_n[i]}", ha="center", fontsize=7)
        ax.axhline(0, color=c_muted, lw=1)
        ax.set_title(title)
        ax.set_xticks(xe, era_labels)
        ax.set_ylabel("Expectancy R (1×)")
        ax.grid(True, axis="y")
        ax.legend(loc="upper right", fontsize=8)

    ax = axes[1, 0]
    ax.plot(x, [d["sl_pct_mean"] for d in nq_y], "-o", color=c_nq, lw=2, label="NQ SL % of Price")
    ax.plot(x, [d["sl_pct_mean"] for d in es_y], "-s", color=c_es, lw=2, label="ES SL % of Price")
    ax2 = ax.twinx()
    ax2.plot(x, [d["sl_to_d1_atr_mean"] for d in nq_y], "--^", color="#7dd3fc", lw=1.4, label="NQ SL/D1-ATR (RHS)")
    ax2.plot(x, [d["sl_to_d1_atr_mean"] for d in es_y], "--v", color="#ddd6fe", lw=1.4, label="ES SL/D1-ATR (RHS)")
    ax2.set_ylim(0.06, 0.30)
    ax2.tick_params(colors="#b4c0d0")
    ax2.set_ylabel("SL / Causal D1 ATR14", color="#b4c0d0")
    ax.set_ylim(0.14, 0.62)
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Stop-Loss Sizing (Price % & ATR Ratio)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("SL % of Entry Price")
    ax.grid(True, axis="y")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", ncol=2, fontsize=7.2)

    ax = axes[1, 1]
    def _exit_row(leg_name: str, era_name: str) -> list[float]:
        ep = study["pillar_a_trade_autopsy"]["icmarkets"][leg_name]["by_era"][era_name]["exit_reason_pct"]
        return [ep.get("TP", 0.0), ep.get("SL", 0.0), ep.get("EOD_FLAT", 0.0) + ep.get("MANUAL", 0.0)]
    labels_ex = ["NQ 20-23", "NQ 24-26", "ES 20-23", "ES 24-26"]
    mat = np.array([
        _exit_row("NQ", "2020-2023"),
        _exit_row("NQ", "2024-2026"),
        _exit_row("ES", "2020-2023"),
        _exit_row("ES", "2024-2026"),
    ])
    bottom = np.zeros(4)
    for ci, (cname, col) in enumerate(zip(["TP", "SL", "EOD / Time"], [c_pos, c_neg, c_amber])):
        ax.bar(np.arange(4), mat[:, ci], bottom=bottom, width=0.55, color=col, label=cname)
        for ri in range(4):
            if mat[ri, ci] >= 6:
                ax.text(ri, bottom[ri] + mat[ri, ci] / 2, f"{mat[ri, ci]:.0f}%", ha="center", va="center", color="#0f141c", fontsize=8, fontweight="bold")
        bottom += mat[:, ci]
    ax.set_ylim(0, 113)
    ax.set_title("Exit Reason Mix: IS (20–23) vs Decay (24–26)")
    ax.set_xticks(np.arange(4), labels_ex)
    ax.set_ylabel("% of Trades")
    ax.legend(loc="upper center", ncol=3, fontsize=8)

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(charts_dir / "forensic_chart2_direction_and_geometry.png")
    plt.close(fig)

    # Chart 3: Underlying Market Regime & QT Mechanism Shift
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2), dpi=160)
    fig.suptitle(
        "Forensic Chart 3 — Underlying Market Regime & QT-Mechanism Health (IC Markets, 2020–2026)",
        fontsize=13,
        fontweight="bold",
        y=0.97,
    )
    nq_b = [study["pillar_b_market_regime"]["NAS100"]["by_year"][y] for y in yrs]
    es_b = [study["pillar_b_market_regime"]["SP500"]["by_year"][y] for y in yrs]

    ax = axes[0, 0]
    ax.plot(x, [d["atr14_pct_mean"] for d in nq_b], "-o", color=c_nq, lw=2, label="NAS100 D1 ATR14 %")
    ax.plot(x, [d["atr14_pct_mean"] for d in es_b], "-s", color=c_es, lw=2, label="SP500 D1 ATR14 %")
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Realized Volatility (Causal D1 ATR14 / Close %)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("ATR14 (%)")
    ax.grid(True, axis="y")
    ax.legend(fontsize=8)

    ax = axes[0, 1]
    ax.plot(x, [d["er_rth_mean"] for d in nq_b], "-o", color=c_nq, lw=2, label="NAS100 RTH ER")
    ax.plot(x, [d["er_rth_mean"] for d in es_b], "-s", color=c_es, lw=2, label="SP500 RTH ER")
    ax2 = ax.twinx()
    ax2.plot(x, [(d["overnight_share"] or 0) * 100 for d in nq_b], "--^", color="#7dd3fc", lw=1.4, label="NQ Overnight % (RHS)")
    ax2.plot(x, [(d["overnight_share"] or 0) * 100 for d in es_b], "--v", color="#ddd6fe", lw=1.4, label="ES Overnight % (RHS)")
    ax2.tick_params(colors="#b4c0d0")
    ax2.set_ylabel("Overnight Share of |Move| (%)", color="#b4c0d0")
    ax.set_ylim(0.205, 0.278)
    ax2.set_ylim(35, 56)
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Intraday Trend Efficiency vs Overnight Move Share")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Kaufman ER (RTH M15)")
    ax.grid(True, axis="y")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", ncol=2, fontsize=7.0)

    ax = axes[1, 0]
    ax.bar(x - w / 2, [d["q1_hit_2r_pct"] or 0 for d in es_b], width=w, color=c_es, label="ES Q1 Hit +2R %")
    ax.bar(x + w / 2, [d["q1_hit_2r_pct"] or 0 for d in nq_b], width=w, color=c_nq, label="NQ Q1 Hit +2R %")
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("Unconditional Q1 Breakout +2R Hit Rate (No Tuning)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("Days Hitting +2R First (%)")
    ax.grid(True, axis="y")
    ax.legend(fontsize=8)

    ax = axes[1, 1]
    ax.plot(x, [(d["lon_sweep_rev_rate"] or 0) * 100 for d in nq_b], "-o", color=c_nq, lw=2, label="NQ Lon Sweep Reversal %")
    ax.plot(x, [(d["lon_sweep_rev_rate"] or 0) * 100 for d in es_b], "-s", color=c_es, lw=2, label="ES Lon Sweep Reversal %")
    ax.plot(x, [(d["lon_sweep_whip_rate"] or 0) * 100 for d in nq_b], "--^", color=c_neg, lw=1.6, label="NQ 2-Sided Whipsaw %")
    ax.axvline(3.5, color=c_amber, ls="--", lw=1.1, alpha=0.8)
    ax.set_title("London Liquidity Sweep Fate (Reversal vs Whipsaw)")
    ax.set_xticks(x, yrs)
    ax.set_ylabel("% of Swept Days")
    ax.grid(True, axis="y")
    ax.legend(fontsize=7.6)

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(charts_dir / "forensic_chart3_market_regime_shift.png")
    plt.close(fig)

    # Chart 4: Conditional Expectancy + Oaxaca-Blinder Decomposition
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2), dpi=160)
    fig.suptitle(
        "Forensic Chart 4 — Causal Regime Attribution & Oaxaca-Blinder Decomposition (IC Markets, 1×)",
        fontsize=13,
        fontweight="bold",
        y=0.97,
    )

    for idx, (leg, title) in enumerate((("NQ", "NQ v8 — Exp R by IS Vol×Trend Regime"), ("ES", "ES Q1X — Exp R by IS Vol×Trend Regime"))):
        ax = axes[0, idx]
        ct = study["pillar_c_causal_oaxaca"]["icmarkets"][leg]["conditional_tables"]["vol_x_trend_2x2"]
        reg_keys = ["LOW_VOL_BULL", "LOW_VOL_NON_BULL", "HIGH_VOL_BULL", "HIGH_VOL_NON_BULL"]
        reg_lbls = ["LowVol\nBull", "LowVol\nNonBull", "HighVol\nBull", "HighVol\nNonBull"]
        xr = np.arange(len(reg_keys))
        v_is = [ct["2020-2023"].get(k, {}).get("exp_r_1x") or 0 for k in reg_keys]
        v_dec = [ct["2024-2026"].get(k, {}).get("exp_r_1x") or 0 for k in reg_keys]
        n_is = [ct["2020-2023"].get(k, {}).get("trades", 0) for k in reg_keys]
        n_dec = [ct["2024-2026"].get(k, {}).get("trades", 0) for k in reg_keys]
        ax.bar(xr - w / 2, v_is, width=w, color=c_pos, label="2020–2023 (IS)")
        ax.bar(xr + w / 2, v_dec, width=w, color=c_neg, label="2024–2026 (Decay)")
        all_v = v_is + v_dec + [0.0]
        span = max(all_v) - min(all_v)
        ax.set_ylim(min(all_v) - span * 0.20, max(all_v) + span * 0.18)
        for i in range(len(xr)):
            ax.text(xr[i] - w / 2, v_is[i] + (span * 0.03 if v_is[i] >= 0 else -span * 0.085), f"n={n_is[i]}", ha="center", fontsize=6.8)
            ax.text(xr[i] + w / 2, v_dec[i] + (span * 0.03 if v_dec[i] >= 0 else -span * 0.085), f"n={n_dec[i]}", ha="center", fontsize=6.8)
        ax.axhline(0, color=c_muted, lw=1)
        ax.set_title(title)
        ax.set_xticks(xr, reg_lbls)
        ax.set_ylabel("Expectancy R (1×)")
        ax.grid(True, axis="y")
        ax.legend(fontsize=8)

    for idx, (leg, title) in enumerate((("NQ", "NQ v8 — Oaxaca-Blinder Waterfall (20–23 → 24–26)"), ("ES", "ES Q1X — Oaxaca-Blinder Waterfall (20–23 → 24–26)"))):
        ax = axes[1, idx]
        ob = study["pillar_c_causal_oaxaca"]["icmarkets"][leg]["oaxaca_blinder"]["is_2020_23_vs_decay_2024_26"]["vol_x_trend_2x2"]
        steps = [
            ("IS\nMean R", ob["e_ref"], 0.0, c_pos),
            ("Regime\nMix Shift", ob["composition"], ob["e_ref"], c_amber),
            ("Within-\nRegime", ob["within_regime"], ob["e_ref"] + ob["composition"], c_neg),
            ("Inter-\naction", ob["interaction"], ob["e_ref"] + ob["composition"] + ob["within_regime"], "#64748b"),
            ("2024–26\nMean R", ob["e_decay"], 0.0, c_nq if leg == "NQ" else c_es),
        ]
        tops = [max(bot, bot + val) for _, val, bot, _ in steps] + [0.0]
        bots = [min(bot, bot + val) for _, val, bot, _ in steps] + [0.0]
        span = max(tops) - min(bots)
        ax.set_ylim(min(bots) - span * 0.22, max(tops) + span * 0.18)
        for i, (lbl, val, bot, col) in enumerate(steps):
            ax.bar(i, val, bottom=bot, width=0.58, color=col, edgecolor="#0f141c", lw=0.8)
            if val >= 0:
                txt_y = bot + val + span * 0.03
                va = "bottom"
            else:
                txt_y = bot + val - span * 0.035
                va = "top"
            ax.text(i, txt_y, f"{val:+.3f}R", ha="center", va=va, fontsize=8, fontweight="bold")
        ax.axhline(0, color=c_muted, lw=1)
        ax.set_title(title)
        ax.set_xticks(np.arange(len(steps)), [s[0] for s in steps])
        ax.set_ylabel("Expectancy (R / trade)")
        ax.grid(True, axis="y")

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(charts_dir / "forensic_chart4_oaxaca_decomposition.png")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run zero-retuning Forensic Regime Study (2020-2026).")
    parser.add_argument("--charts-dir", type=Path, default=None, help="Directory to write 4 PNG charts.")
    parser.add_argument("--pylibs", type=Path, default=None, help="Optional extra sys.path for matplotlib.")
    args = parser.parse_args()

    study = _build_study()
    _OUT_JSON.write_text(json.dumps(study, indent=2, allow_nan=False), encoding="utf-8")
    _write_markdown_report(study, _OUT_MD)
    print(f"Wrote {_OUT_JSON} ({_OUT_JSON.stat().st_size} bytes)")
    print(f"Wrote {_OUT_MD} ({_OUT_MD.stat().st_size} bytes)")

    if args.charts_dir is not None:
        _generate_charts(study, args.charts_dir, args.pylibs)
        print(f"Wrote 4 charts to {args.charts_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
