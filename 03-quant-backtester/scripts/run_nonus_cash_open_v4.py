"""Non-US Cash-Open Expansion v4 — Stage 1 Python IS Screen (2020-2023, N_v4=12, 0 OOS).

Evaluates the pre-registered 12-trial dimensionless exchange-local opening-range
breakout matrix across STOXX50 (09:00 CET), FTSE100 (08:00 GMT), and NK225
(09:00 JST) on staged M15 parquets sealed strictly `< 2024-01-01 00:00 UTC`.

Hard guardrails:
- NEVER touches `experiment_registry.jsonl` (v1), `experiment_registry_v2.jsonl` (v2),
  or `experiment_registry_v3.jsonl` (v3).
- Writes exclusively to `reports/experiment_registry_v4.jsonl` with exactly 12
  `selection` rows (`split="IS"`, `OOS = 0`, ZERO `"deflated_sharpe_ratio"` keys).
- Enforces hard `< 2024-01-01` seal on every loaded parquet.
- All monetary figures are denominated and labeled in `USD`.
- Strict RFC 8259 JSON (`allow_nan=False` via `_sanitize_json`).
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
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
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import (  # noqa: E402
    NonUsCashOpenConfig,
    PortfolioConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.data_loader import normalize_bars_df  # noqa: E402
from quant_lab.engine.local_sessions import (  # noqa: E402
    LOCAL_SESSION_SPECS,
    LocalSymbol,
    make_local_clock_fn,
    make_local_spread_fn,
)
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import date_to_utc_ms  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.strategies.nonus_cash_open import run_nonus_cash_open_backtest  # noqa: E402
from quant_lab.validation.baseline_lift import (  # noqa: E402
    evaluate_basket_random_entry_baseline_lift,
)
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.overfitting import (  # noqa: E402
    combinatorial_purged_cv_pbo,
    effective_num_trials,
    min_track_record_length,
    romano_wolf_stepdown,
)
from quant_lab.validation.prop_simulator import compute_inactivity_stats  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry, _sanitize_json  # noqa: E402

IS_START = "2020-01-01"
IS_END = "2023-12-31"
IS_CUTOFF_EXCLUSIVE = "2024-01-01"
IS_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023)

SYMBOLS: tuple[LocalSymbol, ...] = ("STOXX50", "FTSE100", "NK225")
PARQUETS: dict[LocalSymbol, str] = {
    "STOXX50": "bars_15m_stoxx50.parquet",
    "FTSE100": "bars_15m_ftse100.parquet",
    "NK225": "bars_15m_nikkei225.parquet",
}

STARTING_BALANCE = 100_000.0
PER_LEG_RISK_PCT = 0.25
MAX_OPEN_RISK_PCT = 1.0
PORTFOLIO_DAILY_BREAKER_PCT = 2.0
SL_BUFFER_ATR = 0.005
MIN_SL_ATR = 0.03
MAX_SL_ATR = 0.30
MAX_TRADES_PER_DAY = 1
MIN_COMPLETED_DAY_BARS = 4

RULE0_MIN_PF_1X = 1.20
RULE0_MIN_PF_2X = 1.05
RULE0_MIN_TRADES = 120
RULE0_MIN_POS_YEARS = 3
RULE0_MAX_YEAR_R_SHARE = 0.60

PROMO_MIN_MARKETS = 2
PROMO_MAX_CPCV_PBO = 0.30
PROMO_MAX_DRIFT_P = 0.05
PROMO_MAX_INACTIVITY_30D_PCT = 0.05

N_V4_TRIALS = 12
N_PRIOR_TRIALS = 95  # v1=70 + v2=17 + v3=8
N_ALL_TRIALS = N_PRIOR_TRIALS + N_V4_TRIALS  # 107

_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_DEFAULT_V4_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v4.jsonl"
_LEGACY_REGISTRIES = (
    _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl",
    _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl",
    _DEFAULT_REPORTS_DIR / "experiment_registry_v3.jsonl",
)
_IMMUTABLE_FILES: tuple[tuple[str, Path, str], ...] = (
    (
        "experiment_registry.jsonl",
        _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl",
        "BA71CC399F1BBD21B65CC532A780C7906B83A1944DA9192B99B08EEE56155A9D",
    ),
    (
        "experiment_registry_v2.jsonl",
        _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl",
        "093E3287843D6FC728ACF8880E06AF697C62B03B0607EABDC108699E9E8E6E2B",
    ),
    (
        "experiment_registry_v3.jsonl",
        _DEFAULT_REPORTS_DIR / "experiment_registry_v3.jsonl",
        "13CE5D53B35B87D5C28978AC572EB281A7150699DA41049E3B94179B84724F30",
    ),
    (
        "bars_15m.parquet",
        _DEFAULT_DATA_DIR / "bars_15m.parquet",
        "349634BDB074819E1691EF388953410FA7BE88C97D9307CFECB3E818BF50999C",
    ),
    (
        "bars_15m_sp500.parquet",
        _DEFAULT_DATA_DIR / "bars_15m_sp500.parquet",
        "308DA683180A78AA5C8CF0501A400E44F73E334FEED039CC8521274F685D2A18",
    ),
)

_REGISTRY_EXCLUDE_KEYS = frozenset(
    {"by_grade", "by_session", "by_trade_num", "deflated_sharpe_ratio"}
)


def _sha256_upper(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _script_sha256_prefix() -> str:
    hasher = hashlib.sha256()
    paths = (
        _PKG_ROOT / "quant_lab" / "engine" / "local_sessions.py",
        _PKG_ROOT / "quant_lab" / "strategies" / "nonus_cash_open.py",
        _PKG_ROOT / "quant_lab" / "engine" / "simulator.py",
        _PKG_ROOT / "quant_lab" / "engine" / "portfolio.py",
        _PKG_ROOT / "quant_lab" / "config.py",
        Path(__file__).resolve(),
    )
    for path in paths:
        if path.exists():
            hasher.update(path.name.encode("utf-8"))
            hasher.update(path.read_bytes())
    return hasher.hexdigest()[:16]


def assert_not_legacy_registry(path: Path) -> None:
    """Refuse to touch immutable v1, v2, or v3 experiment registries."""
    resolved = Path(path).resolve()
    for legacy in _LEGACY_REGISTRIES:
        if resolved == legacy.resolve():
            raise ValueError(
                f"Refusing to modify archived immutable registry: {path}. "
                "Use experiment_registry_v4.jsonl for Non-US Cash-Open v4."
            )


def assert_is_seal(df: pd.DataFrame, *, symbol: str) -> None:
    """Hard-assert that loaded bars contain zero timestamps >= 2024-01-01 00:00 UTC."""
    if df.empty:
        raise ValueError(f"{symbol}: loaded parquet is empty")
    cutoff_ms = date_to_utc_ms(IS_CUTOFF_EXCLUSIVE)
    max_ts = int(df["ts_ms"].max())
    if max_ts >= cutoff_ms:
        raise ValueError(
            f"{symbol}: IS seal violated! max ts_ms={max_ts} >= {cutoff_ms} ({IS_CUTOFF_EXCLUSIVE})"
        )


def build_v4_trial_matrix() -> list[dict[str, Any]]:
    """Return the exact pre-registered N_v4 = 12 trial matrix (Spec §7)."""
    rows: list[dict[str, Any]] = [
        {
            "trial_id": "v4_01",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "none",
            "exit_mode": "rr_2_0",
            "hypothesis": "Baseline 30m ORB 2R",
        },
        {
            "trial_id": "v4_02",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_ldo",
            "exit_mode": "rr_2_0",
            "hypothesis": "30m ORB + local daily open bias",
        },
        {
            "trial_id": "v4_03",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_prev_close",
            "exit_mode": "rr_2_0",
            "hypothesis": "30m ORB + overnight gap / PDC bias",
        },
        {
            "trial_id": "v4_04",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "none",
            "exit_mode": "time_eod",
            "hypothesis": "Uncapped EOD drift baseline",
        },
        {
            "trial_id": "v4_05",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_ldo",
            "exit_mode": "time_eod",
            "hypothesis": "Uncapped EOD + LDO bias",
        },
        {
            "trial_id": "v4_06",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_prev_close",
            "exit_mode": "time_eod",
            "hypothesis": "Uncapped EOD + PDC bias",
        },
        {
            "trial_id": "v4_07",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_ldo",
            "exit_mode": "rr_3_0",
            "hypothesis": "3R asymmetry + LDO",
        },
        {
            "trial_id": "v4_08",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.35,
            "sl_anchor": "box_mid",
            "filter_mode": "with_ldo",
            "exit_mode": "rr_2_0",
            "hypothesis": "Tighter mid-box SL 2R + LDO",
        },
        {
            "trial_id": "v4_09",
            "box_bars": 1,
            "min_box_atr": 0.04,
            "max_box_atr": 0.28,
            "sl_anchor": "box_opposite",
            "filter_mode": "none",
            "exit_mode": "rr_2_0",
            "hypothesis": "Fast 15m opening drive 2R",
        },
        {
            "trial_id": "v4_10",
            "box_bars": 1,
            "min_box_atr": 0.04,
            "max_box_atr": 0.28,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_ldo",
            "exit_mode": "rr_2_0",
            "hypothesis": "Fast 15m opening drive + LDO",
        },
        {
            "trial_id": "v4_11",
            "box_bars": 1,
            "min_box_atr": 0.04,
            "max_box_atr": 0.28,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_prev_close",
            "exit_mode": "time_eod",
            "hypothesis": "Fast 15m drive + PDC + EOD hold",
        },
        {
            "trial_id": "v4_12",
            "box_bars": 2,
            "min_box_atr": 0.06,
            "max_box_atr": 0.25,
            "sl_anchor": "box_opposite",
            "filter_mode": "with_ldo",
            "exit_mode": "time_eod",
            "hypothesis": "Tight compression (NR-style) + LDO + EOD",
        },
    ]
    assert len(rows) == N_V4_TRIALS
    return rows


def make_symbol_config(trial: dict[str, Any], symbol: LocalSymbol) -> NonUsCashOpenConfig:
    """Instantiate NonUsCashOpenConfig with shared frozen defaults for a symbol."""
    return NonUsCashOpenConfig(
        symbol=symbol,
        box_bars=int(trial["box_bars"]),
        min_box_atr=float(trial["min_box_atr"]),
        max_box_atr=float(trial["max_box_atr"]),
        sl_anchor=trial["sl_anchor"],
        filter_mode=trial["filter_mode"],
        exit_mode=trial["exit_mode"],
        sl_buffer_atr=SL_BUFFER_ATR,
        min_sl_atr=MIN_SL_ATR,
        max_sl_atr=MAX_SL_ATR,
        base_risk_pct=PER_LEG_RISK_PCT,
        max_trades_per_day=MAX_TRADES_PER_DAY,
        min_completed_day_bars=MIN_COMPLETED_DAY_BARS,
    )


def evaluate_market_rule0(
    *,
    pf_1x: float,
    pf_2x: float,
    trades: int,
    yearly_r: dict[int, float],
) -> dict[str, Any]:
    """Evaluate standalone Cross-Market Rule 0 criteria for one market."""
    yr_vals = {y: float(yearly_r.get(y, 0.0)) for y in IS_YEARS}
    pos_years = sum(1 for y in IS_YEARS if yr_vals[y] > 0.0)
    total_r = float(sum(yr_vals.values()))
    if total_r <= 0.0:
        max_year_r_share = 1.0
    else:
        max_year_r_share = float(max(0.0, max(yr_vals.values())) / total_r)

    pf1_ok = (not math.isnan(pf_1x)) and float(pf_1x) >= RULE0_MIN_PF_1X
    pf2_ok = (not math.isnan(pf_2x)) and float(pf_2x) >= RULE0_MIN_PF_2X
    tr_ok = int(trades) >= RULE0_MIN_TRADES
    py_ok = pos_years >= RULE0_MIN_POS_YEARS
    share_ok = max_year_r_share <= RULE0_MAX_YEAR_R_SHARE

    checks = {
        "pf_1x_ge_1_20": pf1_ok,
        "pf_2x_ge_1_05": pf2_ok,
        "trades_ge_120": tr_ok,
        "pos_years_ge_3": py_ok,
        "max_year_r_share_le_0_60": share_ok,
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "pass": len(failed) == 0,
        "checks": checks,
        "failed_checks": failed,
        "pos_years": pos_years,
        "total_r": total_r,
        "max_year_r_share": max_year_r_share,
    }


def evaluate_portfolio_promotion(
    *,
    markets_passing_rule0: int,
    cpcv_pbo: float,
    null_drift_p_expectancy: float,
    overnight_hold_count: int,
    inactivity_30d_breach_pct: float,
) -> dict[str, Any]:
    """Evaluate portfolio-level promotion criteria (Spec §8)."""
    checks = {
        "markets_passing_rule0_ge_2": int(markets_passing_rule0) >= PROMO_MIN_MARKETS,
        "cpcv_pbo_le_0_30": (not math.isnan(cpcv_pbo)) and float(cpcv_pbo) <= PROMO_MAX_CPCV_PBO,
        "baseline_lift_p_le_0_05": (
            (not math.isnan(null_drift_p_expectancy))
            and float(null_drift_p_expectancy) <= PROMO_MAX_DRIFT_P
        ),
        "overnight_hold_count_eq_0": int(overnight_hold_count) == 0,
        "inactivity_30d_breach_pct_le_0_05": (
            (not math.isnan(inactivity_30d_breach_pct))
            and float(inactivity_30d_breach_pct) <= PROMO_MAX_INACTIVITY_30D_PCT
        ),
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "pass": len(failed) == 0,
        "checks": checks,
        "failed_checks": failed,
    }


def ranking_sort_key(entry: dict[str, Any]) -> tuple[int, float, float, str]:
    """Canonical tie-breaker: (markets_passing DESC, basket_pf_2x DESC, basket_sharpe_1x DESC)."""
    m_pass = int(entry["markets_passing_rule0"])
    pf_2x = float(entry["basket_2x"]["profit_factor"])
    sr_1x = float(entry["basket_1x"]["sharpe_annual"])
    pf_key = pf_2x if math.isfinite(pf_2x) else (1e9 if pf_2x > 0 else -1e9)
    sr_key = sr_1x if math.isfinite(sr_1x) else (1e9 if sr_1x > 0 else -1e9)
    return (-m_pass, -pf_key, -sr_key, str(entry["trial_id"]))


def compute_rolling_30d_inactivity(
    trades: list[TradeRecord],
    *,
    start_date: str = IS_START,
    end_date: str = IS_END,
    window_days: int = 30,
) -> dict[str, Any]:
    """Compute fraction of rolling 30-calendar-day windows with 0 trades."""
    start_day = date_to_utc_ms(start_date) // 86_400_000
    end_day = date_to_utc_ms(end_date) // 86_400_000
    n_days = end_day - start_day + 1
    if n_days < window_days:
        raise ValueError(f"Window ({window_days}d) exceeds date range ({n_days}d)")

    counts = np.zeros(n_days, dtype=np.int64)
    active_days: set[int] = set()
    for t in trades:
        d = int(t.qt_day_id)
        if start_day <= d <= end_day:
            counts[d - start_day] += 1
            active_days.add(d)

    prefix = np.concatenate(([0], np.cumsum(counts)))
    win_totals = prefix[window_days:] - prefix[:-window_days]
    total_windows = int(win_totals.shape[0])
    empty_windows = int(np.sum(win_totals == 0))
    breach_pct = float(empty_windows / total_windows) if total_windows > 0 else 1.0

    sorted_days = sorted(active_days)
    if len(sorted_days) >= 2:
        gaps = [sorted_days[i] - sorted_days[i - 1] for i in range(1, len(sorted_days))]
        max_gap = int(max(gaps))
        gaps_ge_30 = int(sum(1 for g in gaps if g >= 30))
    else:
        max_gap = int(n_days)
        gaps_ge_30 = int(n_days >= 30)

    return {
        "window_days": int(window_days),
        "total_windows": total_windows,
        "empty_windows": empty_windows,
        "breach_pct": breach_pct,
        "max_gap_cal_days": max_gap,
        "gaps_ge_30d": gaps_ge_30,
    }


def _filter_is_trades_and_check_overnight(
    trades: list[TradeRecord],
    symbol: LocalSymbol,
) -> tuple[list[TradeRecord], int]:
    clock_fn = make_local_clock_fn(LOCAL_SESSION_SPECS[symbol])
    kept: list[TradeRecord] = []
    overnight_count = 0
    for t in trades:
        entry_day, _, _, entry_date, _ = clock_fn(int(t.entry_ts_ms))
        exit_day, _, _, exit_date, _ = clock_fn(int(t.exit_ts_ms))
        if IS_START <= entry_date <= IS_END and IS_START <= exit_date <= IS_END:
            if entry_day != exit_day:
                overnight_count += 1
            kept.append(t)
    return kept, overnight_count


def _yearly_stats(
    trades: list[TradeRecord],
    symbol: LocalSymbol | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[int, float]]:
    if symbol is not None:
        clock_fn = make_local_clock_fn(LOCAL_SESSION_SPECS[symbol])
    else:
        clock_fn = None

    buckets: dict[int, list[TradeRecord]] = {y: [] for y in IS_YEARS}
    for t in trades:
        if clock_fn is not None:
            yr = int(clock_fn(int(t.entry_ts_ms))[3][:4])
        else:
            sym = t.trade_id.split("__", 1)[0]
            if sym in LOCAL_SESSION_SPECS:
                yr = int(make_local_clock_fn(LOCAL_SESSION_SPECS[sym])(int(t.entry_ts_ms))[3][:4])
            else:
                from quant_lab.engine.sessions import qt_day_date_str

                yr = int(qt_day_date_str(int(t.qt_day_id))[:4])
        if yr in buckets:
            buckets[yr].append(t)

    out: dict[str, dict[str, Any]] = {}
    yr_r: dict[int, float] = {}
    for y in IS_YEARS:
        tr = buckets[y]
        n = len(tr)
        gp = sum(t.pnl_usd for t in tr if t.pnl_usd > 0.0)
        gl = abs(sum(t.pnl_usd for t in tr if t.pnl_usd < 0.0))
        pf = float(gp / gl) if gl > 0.0 else (math.inf if gp > 0.0 else 0.0)
        tot_r = float(sum(t.realized_r for t in tr))
        net_usd = float(sum(t.pnl_usd for t in tr))
        wins = sum(1 for t in tr if t.pnl_usd > 0.0)
        yr_r[y] = tot_r
        out[str(y)] = {
            "trades": n,
            "wins": wins,
            "win_rate": float(wins / n) if n > 0 else 0.0,
            "profit_factor": pf,
            "total_r": tot_r,
            "net_pnl_usd": net_usd,
        }
    return out, yr_r


def _load_bars(data_dir: Path) -> tuple[dict[LocalSymbol, pd.DataFrame], dict[LocalSymbol, dict[str, Any]]]:
    bars: dict[LocalSymbol, pd.DataFrame] = {}
    meta: dict[LocalSymbol, dict[str, Any]] = {}
    for sym in SYMBOLS:
        path = data_dir / PARQUETS[sym]
        if not path.exists():
            raise FileNotFoundError(f"Missing staged parquet: {path}")
        df = normalize_bars_df(pd.read_parquet(path))
        assert_is_seal(df, symbol=sym)
        bars[sym] = df
        meta[sym] = {
            "path": str(path),
            "bars": int(len(df)),
            "min_ts_ms": int(df["ts_ms"].min()),
            "max_ts_ms": int(df["ts_ms"].max()),
            "sha256": _sha256_upper(path),
        }
    return bars, meta


def _fmt_pf(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "inf"
    return f"{val:.3f}"


def _fmt_usd(val: float) -> str:
    sign = "+" if val >= 0 else "-"
    return f"{sign}${abs(val):,.2f} USD"


def _fmt_opt_float(val: float | None, digits: int = 4) -> str:
    if val is None or not math.isfinite(val):
        return "n/a"
    return f"{val:.{digits}f}"


def _write_markdown_report(path: Path, payload: dict[str, Any]) -> None:
    ov = payload["overfitting"]
    promo_ids = payload["promoted_trial_ids"]
    verdict_str = (
        f"PASS ({len(promo_ids)} / 12 promoted: {', '.join(promo_ids)})"
        if promo_ids
        else "FAIL / STOP (0 / 12 promoted — do NOT port to StrategyTune or touch 2024+)"
    )

    lines: list[str] = [
        "# Non-US Cash-Open Expansion v4 — Stage 1 Python IS Screen (`2020–2023`, `N_v4 = 12`)",
        "",
        f"- **Verdict:** **{verdict_str}**",
        "- **Markets:** `STOXX50` (`09:00 CET`), `FTSE100` (`08:00 GMT`), `NK225` (`09:00 JST`)",
        "- **Account / Currency:** `$100,000.00 USD` starting balance, `0.25%` risk/leg (`$250.00 USD`), `1.00%` max open risk, `2.00%` daily breaker",
        f"- **IS Window:** `{IS_START}` .. `{IS_END}` (hard seal `< {IS_CUTOFF_EXCLUSIVE}`, late-2019 bars used strictly for ATR/PDC warmup)",
        f"- **Registry:** `experiment_registry_v4.jsonl` (`selection = {payload['n_v4_trials']}`, `OOS = {payload['oos_run_count']}`, `0` `deflated_sharpe_ratio` keys)",
        f"- **Overnight Holds (Total Across All 36 Legs):** `{payload['overnight_hold_count_total']}`",
        "",
        "## 1. Stage 1 Ranked Leaderboard (`N_v4 = 12`, `USD`)",
        "",
        "Tie-breaker: `(markets_passing_rule0 DESC, basket_pf_2x DESC, basket_sharpe_1x DESC)`.",
        "",
        "| Rank | Trial | Config | STOXX50 `1×/2×` (Tr, PY, MaxYrR) | FTSE100 `1×/2×` (Tr, PY, MaxYrR) | NK225 `1×/2×` (Tr, PY, MaxYrR) | Mkts Pass | Basket `1× PF` | Basket `2× PF` | Basket Net `1×` (`USD`) | SR `1×` | DD% `1×` | 30d Inact | RW Adj p | Promo |",
        "| :---: | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | ---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for rank, e in enumerate(payload["trials"], start=1):
        p = e["params"]
        cfg_lbl = f"b{p['box_bars']} [{p['min_box_atr']:.2f},{p['max_box_atr']:.2f}] {p['sl_anchor']} {p['filter_mode']} {p['exit_mode']}"
        mkt_cells: list[str] = []
        for sym in SYMBOLS:
            ms = e["markets"][sym]
            mark = "PASS" if ms["rule0"]["pass"] else "fail"
            mkt_cells.append(
                f"{_fmt_pf(ms['pf_1x'])}/{_fmt_pf(ms['pf_2x'])} "
                f"({ms['trades_1x']}t, {ms['rule0']['pos_years']}/4, {ms['rule0']['max_year_r_share']*100:.0f}% {mark})"
            )
        b1 = e["basket_1x"]
        b2 = e["basket_2x"]
        inact = e["inactivity_30d"]["breach_pct"] * 100.0
        rw_p = e["overfitting"]["rw_adjusted_pvalue"]
        promo = "**PASS**" if e["promotion"]["pass"] else "FAIL"
        lines.append(
            f"| {rank} | `{e['trial_id']}` | `{cfg_lbl}` "
            f"| {mkt_cells[0]} | {mkt_cells[1]} | {mkt_cells[2]} "
            f"| `{e['markets_passing_rule0']}/3` "
            f"| `{_fmt_pf(b1['profit_factor'])}` "
            f"| `{_fmt_pf(b2['profit_factor'])}` "
            f"| {_fmt_usd(b1['net_pnl_usd'])} "
            f"| `{b1['sharpe_annual']:.3f}` "
            f"| `{b1['max_dd_pct']:.2f}%` "
            f"| `{inact:.2f}%` "
            f"| `{rw_p:.3f}` "
            f"| {promo} |"
        )

    lines.extend(
        [
            "",
            "## 2. Basket Overfitting Diagnostics (`1×` Daily Return Matrix, `T × 12`)",
            "",
            f"- **Aligned Days `T`:** `{ov['n_days']}` (`{IS_START}` .. `{IS_END}`)",
            f"- **`N_eff` (participation ratio):** `{ov['n_eff']['n_eff']:.2f}` (rounded: `{ov['n_eff_rounded']}`, mean off-diag corr: `{ov['n_eff']['mean_offdiag_corr']:+.3f}`, max off-diag corr: `{ov['n_eff']['max_offdiag_corr']:+.3f}`)",
            f"- **CPCV PBO (`n_groups=10, purge=1, embargo=0`):** **`{ov['cpcv_pbo']['pbo']:.4f}`** (gate `<= 0.30`: **{'PASS' if ov['cpcv_pbo']['pbo'] <= 0.30 else 'FAIL'}**; prob OOS loss: `{ov['cpcv_pbo']['prob_oos_loss']:.4f}`, median logit: `{ov['cpcv_pbo']['median_logit']:.3f}`, mean IS SR: `{ov['cpcv_pbo']['mean_is_sr']:.3f}`, mean OOS SR: `{ov['cpcv_pbo']['mean_oos_sr']:.3f}`)",
            f"- **Empirical Cross-Trial Daily SR Std:** `{ov['empirical_sr_daily_std']:.6f}` (`annualized = {ov['empirical_sr_daily_std']*math.sqrt(252.0):.4f}`)",
            "",
            "| Trial | SR `1×` | `PSR (N=1)` | `MinTRL` (d / y) | `DSR (N_eff)` | `DSR (N_v4=12)` | `DSR (N_all=107, emp)` | `DSR (N_all=107, null)` | `RW raw p` | `RW adj p` |",
            "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )

    for e in payload["trials"]:
        eof = e["overfitting"]
        lines.append(
            f"| `{e['trial_id']}` | `{e['basket_1x']['sharpe_annual']:.3f}` "
            f"| `{eof['psr_n_1']:.4f}` "
            f"| `{_fmt_opt_float(eof['min_trl_days'], 0)}` / `{_fmt_opt_float(eof['min_trl_years'], 2)}` "
            f"| `{eof['dsr_n_eff']:.4f}` "
            f"| `{eof['dsr_n_v4_12']:.4f}` "
            f"| `{eof['dsr_n_all_107']:.4f}` "
            f"| `{eof['dsr_n_all_107_null']:.4f}` "
            f"| `{eof['rw_raw_pvalue']:.4f}` "
            f"| `{eof['rw_adjusted_pvalue']:.4f}` |"
        )

    lines.extend(
        [
            "",
            "## 3. Basket Drift-Matched Random-Entry Baseline Lift (`1,000` perms, `seed=42`)",
            "",
        ]
    )
    bl_map = payload["baseline_lift"]
    if not bl_map:
        lines.append("No baseline lift runs executed.")
    else:
        for tid, bl in bl_map.items():
            diag_tag = " *(diagnostic-only; `0/12` cleared >= 2/3 markets)*" if bl.get("diagnostic_only") else ""
            lines.append(f"### `{tid}`{diag_tag}")
            lines.append("")
            lines.append(
                f"- **Pooled Matched Trades:** `{bl['total_matched_trades']}` | "
                f"**Obs Exp R:** `{bl['observed_expectancy_r']:+.4f}R` | "
                f"**Drift Null Mean:** `{bl['null_drift_mean_expectancy_r']:+.4f}R` | "
                f"**Lift:** `{bl['null_drift_lift_r']:+.4f}R` (95% CI `[{bl['null_drift_lift_ci95'][0]:+.4f}R, {bl['null_drift_lift_ci95'][1]:+.4f}R]`) | "
                f"**`p_expectancy`:** **`{bl['null_drift_p_expectancy']:.4f}`** (gate `<= 0.05`)"
            )
            lines.append("")
            lines.append("| Market | Matched | Long% | Obs Exp R | Obs PF | Null 50/50 Exp R (p) | Null Drift Exp R (p) | Drift Lift (95% CI) |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
            for sym in SYMBOLS:
                pm = bl["per_market"].get(sym)
                if pm is None:
                    continue
                lines.append(
                    f"| `{sym}` | `{pm['matched_trades']}` | `{pm['observed_long_frac']*100:.1f}%` "
                    f"| `{pm['observed_expectancy_r']:+.4f}R` | `{_fmt_pf(pm['observed_pf'])}` "
                    f"| `{pm['null_50_50_mean_expectancy_r']:+.4f}R` (`{pm['null_50_50_p_expectancy']:.3f}`) "
                    f"| `{pm['null_drift_mean_expectancy_r']:+.4f}R` (`{pm['null_drift_p_expectancy']:.3f}`) "
                    f"| `{pm['null_drift_lift_r']:+.4f}R` (`[{pm['null_drift_lift_ci95'][0]:+.4f}, {pm['null_drift_lift_ci95'][1]:+.4f}]`) |"
                )
            lines.append("")

    top = payload["trials"][0]
    lines.extend(
        [
            f"## 4. Top-Ranked Trial Detail (`{top['trial_id']}` — Yearly R & Pairwise Correlation, `USD`)",
            "",
            "| Market | `2020 R` (`USD`) | `2021 R` (`USD`) | `2022 R` (`USD`) | `2023 R` (`USD`) | Total R (`1×`) | Total R (`2×`) | Net `1×` (`USD`) | Net `2×` (`USD`) | Overnight |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
        ]
    )
    for sym in SYMBOLS:
        ms = top["markets"][sym]
        yr = ms["yearly_1x"]
        lines.append(
            f"| `{sym}` "
            f"| `{yr['2020']['total_r']:+.2f}R` ({_fmt_usd(yr['2020']['net_pnl_usd'])}) "
            f"| `{yr['2021']['total_r']:+.2f}R` ({_fmt_usd(yr['2021']['net_pnl_usd'])}) "
            f"| `{yr['2022']['total_r']:+.2f}R` ({_fmt_usd(yr['2022']['net_pnl_usd'])}) "
            f"| `{yr['2023']['total_r']:+.2f}R` ({_fmt_usd(yr['2023']['net_pnl_usd'])}) "
            f"| `{ms['total_r_1x']:+.2f}R` | `{ms['total_r_2x']:+.2f}R` "
            f"| {_fmt_usd(ms['net_pnl_usd_1x'])} | {_fmt_usd(ms['net_pnl_usd_2x'])} "
            f"| `{ms['overnight_hold_count']}` |"
        )
    corr = top["correlation_matrix_1x"]
    lines.extend(
        [
            "",
            f"- **Top Trial Basket (`{top['trial_id']}`):** `1×` `{top['basket_1x']['total_trades']}`t (dropped `{top['basket_1x']['dropped_trades']}`), PF `{_fmt_pf(top['basket_1x']['profit_factor'])}`, Net {_fmt_usd(top['basket_1x']['net_pnl_usd'])}; `2×` PF `{_fmt_pf(top['basket_2x']['profit_factor'])}`, Net {_fmt_usd(top['basket_2x']['net_pnl_usd'])}.",
            f"- **Daily Return Correlations (`1×`):** `STOXX50-FTSE100 = {corr['STOXX50']['FTSE100']:+.3f}`, `STOXX50-NK225 = {corr['STOXX50']['NK225']:+.3f}`, `FTSE100-NK225 = {corr['FTSE100']['NK225']:+.3f}`.",
            "",
            "## 5. Immutable File SHA-256 Verification",
            "",
            "| File | Expected | Actual | Match |",
            "| :--- | :--- | :--- | :---: |",
        ]
    )
    for row in payload["immutable_sha256_checks"]:
        lines.append(
            f"| `{row['name']}` | `{row['expected']}` | `{row['actual']}` | **{'OK' if row['match'] else 'MISMATCH'}** |"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_stage1(
    *,
    data_dir: Path = _DEFAULT_DATA_DIR,
    reports_dir: Path = _DEFAULT_REPORTS_DIR,
    registry_path: Path = _DEFAULT_V4_REGISTRY_PATH,
    reset_v4_registry: bool = False,
) -> dict[str, Any]:
    """Execute Stage 1 N_v4=12 Python IS screen and Rule 0 verdict."""
    assert_range_allowed(IS_START, IS_END)
    assert_not_legacy_registry(registry_path)

    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry_path = Path(registry_path)

    if registry_path.exists():
        if reset_v4_registry:
            registry_path.unlink()
        else:
            raise FileExistsError(
                f"{registry_path} already exists; pass --reset-v4-registry to recreate cleanly "
                "with exactly 12 selection rows (never duplicate to 24)."
            )

    bars_by_symbol, data_meta = _load_bars(data_dir)
    matrix = build_v4_trial_matrix()
    script_hash = _script_sha256_prefix()

    port_sim = PortfolioSimulator(
        PortfolioConfig(
            starting_balance=STARTING_BALANCE,
            per_leg_risk_pct=PER_LEG_RISK_PCT,
            max_open_risk_pct=MAX_OPEN_RISK_PCT,
            portfolio_daily_breaker_pct=PORTFOLIO_DAILY_BREAKER_PCT,
            tie_break_order=SYMBOLS,
        )
    )

    entries: list[dict[str, Any]] = []
    daily_returns_by_trial: dict[str, pd.Series] = {}
    leg_trades_1x_by_trial: dict[str, dict[LocalSymbol, list[TradeRecord]]] = {}
    total_overnight_holds = 0

    for trial in matrix:
        tid = str(trial["trial_id"])
        market_results: dict[LocalSymbol, dict[str, Any]] = {}
        leg_t1: dict[str, list[TradeRecord]] = {}
        leg_t2: dict[str, list[TradeRecord]] = {}
        leg_t1_sym: dict[LocalSymbol, list[TradeRecord]] = {}
        trial_overnight = 0

        for sym in SYMBOLS:
            cfg = make_symbol_config(trial, sym)
            cost1 = cost_config_for_symbol(sym, stress_multiplier=1.0)
            cost2 = cost_config_for_symbol(sym, stress_multiplier=2.0)

            res1 = run_nonus_cash_open_backtest(
                bars_by_symbol[sym], cfg, cost1, starting_balance=STARTING_BALANCE
            )
            res2 = run_nonus_cash_open_backtest(
                bars_by_symbol[sym], cfg, cost2, starting_balance=STARTING_BALANCE
            )

            t1, ov1 = _filter_is_trades_and_check_overnight(res1.trades, sym)
            t2, ov2 = _filter_is_trades_and_check_overnight(res2.trades, sym)
            assert ov1 == 0 and ov2 == 0, f"{tid} {sym}: overnight hold detected (1x={ov1}, 2x={ov2})"
            trial_overnight += ov1 + ov2

            dr1 = build_daily_returns_from_trades(
                t1, STARTING_BALANCE, start_date=IS_START, end_date=IS_END
            )
            dr2 = build_daily_returns_from_trades(
                t2, STARTING_BALANCE, start_date=IS_START, end_date=IS_END
            )
            m1 = compute_metrics(t1, dr1, starting_balance=STARTING_BALANCE)
            m2 = compute_metrics(t2, dr2, starting_balance=STARTING_BALANCE)

            yearly_1x, yr_r_1x = _yearly_stats(t1, sym)
            rule0 = evaluate_market_rule0(
                pf_1x=float(m1["profit_factor"]),
                pf_2x=float(m2["profit_factor"]),
                trades=int(m1["total_trades"]),
                yearly_r=yr_r_1x,
            )

            market_results[sym] = {
                "symbol": sym,
                "trades_1x": int(m1["total_trades"]),
                "trades_2x": int(m2["total_trades"]),
                "win_rate_1x": float(m1["win_rate"]),
                "pf_1x": float(m1["profit_factor"]),
                "pf_2x": float(m2["profit_factor"]),
                "expectancy_r_1x": float(m1["expectancy_r"]),
                "expectancy_r_2x": float(m2["expectancy_r"]),
                "total_r_1x": float(m1["total_r"]),
                "total_r_2x": float(m2["total_r"]),
                "net_pnl_usd_1x": float(m1["net_pnl_usd"]),
                "net_pnl_usd_2x": float(m2["net_pnl_usd"]),
                "sharpe_annual_1x": float(m1["sharpe_annual"]),
                "max_dd_pct_1x": float(m1["max_dd_pct"]),
                "max_consec_losses_1x": int(m1["max_consec_losses"]),
                "overnight_hold_count": int(ov1),
                "exit_reasons_1x": dict(sorted(Counter(t.exit_reason for t in t1).items())),
                "strategy_stats_1x": res1.stats,
                "yearly_1x": yearly_1x,
                "rule0": rule0,
            }
            leg_t1[sym] = t1
            leg_t2[sym] = t2
            leg_t1_sym[sym] = t1

        total_overnight_holds += trial_overnight
        port_1x = port_sim.merge(leg_t1, start_date=IS_START, end_date=IS_END)
        port_2x = port_sim.merge(leg_t2, start_date=IS_START, end_date=IS_END)

        bm1 = compute_metrics(port_1x.trades, port_1x.daily_returns, starting_balance=STARTING_BALANCE)
        bm2 = compute_metrics(port_2x.trades, port_2x.daily_returns, starting_balance=STARTING_BALANCE)
        b_yearly_1x, b_yr_r_1x = _yearly_stats(port_1x.trades)
        inact_rolling = compute_rolling_30d_inactivity(
            port_1x.trades, start_date=IS_START, end_date=IS_END, window_days=30
        )
        inact_mc = compute_inactivity_stats(port_1x.trades, horizon_days=126)

        markets_passing = sum(1 for sym in SYMBOLS if market_results[sym]["rule0"]["pass"])
        daily_returns_by_trial[tid] = port_1x.daily_returns
        leg_trades_1x_by_trial[tid] = leg_t1_sym

        b1_summary = {
            k: v for k, v in bm1.items() if k not in _REGISTRY_EXCLUDE_KEYS
        }
        b1_summary["dropped_trades"] = len(port_1x.dropped_trades)
        b1_summary["pos_years"] = sum(1 for y in IS_YEARS if b_yr_r_1x[y] > 0.0)
        b2_summary = {
            k: v for k, v in bm2.items() if k not in _REGISTRY_EXCLUDE_KEYS
        }
        b2_summary["dropped_trades"] = len(port_2x.dropped_trades)

        entries.append(
            {
                "trial_id": tid,
                "params": {
                    "box_bars": trial["box_bars"],
                    "min_box_atr": trial["min_box_atr"],
                    "max_box_atr": trial["max_box_atr"],
                    "sl_anchor": trial["sl_anchor"],
                    "filter_mode": trial["filter_mode"],
                    "exit_mode": trial["exit_mode"],
                    "sl_buffer_atr": SL_BUFFER_ATR,
                    "min_sl_atr": MIN_SL_ATR,
                    "max_sl_atr": MAX_SL_ATR,
                    "base_risk_pct": PER_LEG_RISK_PCT,
                    "max_trades_per_day": MAX_TRADES_PER_DAY,
                    "min_completed_day_bars": MIN_COMPLETED_DAY_BARS,
                    "hypothesis": trial["hypothesis"],
                },
                "markets": market_results,
                "markets_passing_rule0": markets_passing,
                "overnight_hold_count": trial_overnight,
                "basket_1x": b1_summary,
                "basket_2x": b2_summary,
                "basket_yearly_1x": b_yearly_1x,
                "correlation_matrix_1x": port_1x.correlation_matrix,
                "per_leg_summary_1x": port_1x.per_leg_summary,
                "inactivity_30d": inact_rolling,
                "inactivity_mc_126d": inact_mc,
                "_dsr_single_trial": float(bm1["deflated_sharpe_ratio"]),
            }
        )

    # Build aligned (T, 12) daily return matrix in canonical trial order v4_01..v4_12
    all_dates = sorted({d for s in daily_returns_by_trial.values() for d in s.index})
    mat_cols = [
        daily_returns_by_trial[str(t["trial_id"])].reindex(all_dates, fill_value=0.0).to_numpy(dtype=np.float64)
        for t in matrix
    ]
    mat = np.column_stack(mat_cols)
    t_len = int(mat.shape[0])

    n_eff_info = effective_num_trials(mat)
    n_eff_rounded = max(1, int(round(float(n_eff_info["n_eff"]))))
    cpcv_res = combinatorial_purged_cv_pbo(mat, n_groups=10, purge_days=1, embargo_days=0)
    rw_res = romano_wolf_stepdown(mat, n_bootstrap=1000, block_length=5.0, seed=42)

    sr_daily_list: list[float] = []
    for col_idx in range(mat.shape[1]):
        col = mat[:, col_idx]
        std = float(np.std(col, ddof=1))
        sr_daily_list.append(float(np.mean(col)) / std if std > 0.0 else 0.0)
    emp_sr_std = float(np.std(np.asarray(sr_daily_list, dtype=np.float64), ddof=1))

    for col_idx, e in enumerate(entries):
        col = mat[:, col_idx]
        m_n1 = min_track_record_length(col, n_trials=1, sr_trials_std=emp_sr_std)
        dsr_eff = deflated_sharpe_ratio(col, n_trials=n_eff_rounded, sr_trials_std=emp_sr_std)
        dsr_v4_12 = deflated_sharpe_ratio(col, n_trials=N_V4_TRIALS, sr_trials_std=emp_sr_std)
        dsr_all_107 = deflated_sharpe_ratio(col, n_trials=N_ALL_TRIALS, sr_trials_std=emp_sr_std)
        dsr_all_107_null = deflated_sharpe_ratio(col, n_trials=N_ALL_TRIALS, sr_trials_std=None)
        e["overfitting"] = {
            "psr_n_1": float(m_n1["psr_or_dsr"]),
            "min_trl_days": float(m_n1["min_trl_days"]),
            "min_trl_years": float(m_n1["min_trl_years"]),
            "sufficient_sample": bool(m_n1["sufficient_sample"]),
            "dsr_n_eff": float(dsr_eff),
            "dsr_n_v4_12": float(dsr_v4_12),
            "dsr_n_all_107": float(dsr_all_107),
            "dsr_n_all_107_null": float(dsr_all_107_null),
            "rw_t_stat": float(rw_res["t_stats"][col_idx]),
            "rw_raw_pvalue": float(rw_res["raw_pvalues"][col_idx]),
            "rw_adjusted_pvalue": float(rw_res["rw_adjusted_pvalues"][col_idx]),
        }

    # Rank entries by canonical tie-breaker
    ranked = sorted(entries, key=ranking_sort_key)

    # Basket drift-matched baseline lift: all >= 2/3 markets passing, or top-ranked diagnostic-only
    candidate_ids = [
        str(e["trial_id"]) for e in ranked if int(e["markets_passing_rule0"]) >= PROMO_MIN_MARKETS
    ]
    diagnostic_only = False
    if not candidate_ids:
        candidate_ids = [str(ranked[0]["trial_id"])]
        diagnostic_only = True

    baseline_lift_results: dict[str, dict[str, Any]] = {}
    for tid in candidate_ids:
        t_row = next(r for r in matrix if r["trial_id"] == tid)
        legs: list[dict[str, Any]] = []
        for sym in SYMBOLS:
            spec = LOCAL_SESSION_SPECS[sym]
            cost_cfg = cost_config_for_symbol(sym, stress_multiplier=1.0)
            legs.append(
                {
                    "label": sym,
                    "bars": bars_by_symbol[sym],
                    "trades": leg_trades_1x_by_trial[tid][sym],
                    "cost_cfg": cost_cfg,
                    "start_date": IS_START,
                    "end_date": IS_END,
                    "management_mode": "set_and_forget",
                    "local_clock_fn": make_local_clock_fn(spec),
                    "spread_fn": make_local_spread_fn(
                        spec,
                        cost_cfg.spread_ny_open,
                        cost_cfg.spread_ny_am,
                        stress_multiplier=1.0,
                    ),
                    "entry_window_local_min": (
                        spec.cash_open_min + 15 * int(t_row["box_bars"]),
                        spec.entry_end_min,
                    ),
                }
            )
        bl_res = evaluate_basket_random_entry_baseline_lift(
            legs, n_permutations=1000, seed=42, label=tid
        )
        bl_res["diagnostic_only"] = diagnostic_only
        baseline_lift_results[tid] = bl_res

    promoted_ids: list[str] = []
    for e in ranked:
        tid = str(e["trial_id"])
        bl = baseline_lift_results.get(tid)
        null_p = float(bl["null_drift_p_expectancy"]) if bl is not None else 1.0
        promo = evaluate_portfolio_promotion(
            markets_passing_rule0=int(e["markets_passing_rule0"]),
            cpcv_pbo=float(cpcv_res.pbo),
            null_drift_p_expectancy=null_p,
            overnight_hold_count=int(e["overnight_hold_count"]),
            inactivity_30d_breach_pct=float(e["inactivity_30d"]["breach_pct"]),
        )
        e["promotion"] = promo
        if promo["pass"]:
            promoted_ids.append(tid)

    # Log strictly 12 selection rows to isolated experiment_registry_v4.jsonl
    registry = ExperimentRegistry(registry_path)
    for e in entries:
        b1 = e["basket_1x"]
        flat_metrics: dict[str, Any] = {
            **{k: v for k, v in b1.items() if k != "deflated_sharpe_ratio"},
            "dsr_single_trial": float(e["_dsr_single_trial"]),
            "sleeve": "NONUS_CASH_OPEN_V4",
            "currency": "USD",
            "metric_basis": "basket_equal_risk_0.25pct_nonus3_local_day_1x",
            "stress2x_pf": float(e["basket_2x"]["profit_factor"]),
            "markets_passing_rule0": int(e["markets_passing_rule0"]),
            "overnight_hold_count": int(e["overnight_hold_count"]),
            "inactivity_30d_breach_pct": float(e["inactivity_30d"]["breach_pct"]),
            "promotion_pass": bool(e["promotion"]["pass"]),
        }
        for sym in SYMBOLS:
            ms = e["markets"][sym]
            key = sym.lower()
            flat_metrics[f"{key}_pf_1x"] = float(ms["pf_1x"])
            flat_metrics[f"{key}_pf_2x"] = float(ms["pf_2x"])
            flat_metrics[f"{key}_trades"] = int(ms["trades_1x"])
            flat_metrics[f"{key}_pos_years"] = int(ms["rule0"]["pos_years"])
            flat_metrics[f"{key}_max_year_r_share"] = float(ms["rule0"]["max_year_r_share"])
            flat_metrics[f"{key}_rule0_pass"] = bool(ms["rule0"]["pass"])
        assert "deflated_sharpe_ratio" not in flat_metrics
        registry.log_run(
            run_type="selection",
            split="IS",
            params={
                "sleeve": "NONUS_CASH_OPEN_V4",
                "symbols": list(SYMBOLS),
                "currency": "USD",
                "starting_balance": STARTING_BALANCE,
                "per_leg_risk_pct": PER_LEG_RISK_PCT,
                "max_open_risk_pct": MAX_OPEN_RISK_PCT,
                "portfolio_daily_breaker_pct": PORTFOLIO_DAILY_BREAKER_PCT,
                "start": IS_START,
                "end": IS_END,
                "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
                **{k: v for k, v in e["params"].items() if k != "hypothesis"},
            },
            metrics=flat_metrics,
            tag=str(e["trial_id"]),
            script_hash=script_hash,
        )

    assert registry.selection_trial_count() == N_V4_TRIALS
    assert registry.oos_run_count() == 0

    sha_checks: list[dict[str, Any]] = []
    for name, path, expected in _IMMUTABLE_FILES:
        actual = _sha256_upper(path)
        sha_checks.append(
            {
                "name": name,
                "path": str(path),
                "expected": expected,
                "actual": actual,
                "match": actual == expected,
            }
        )

    # Strip private helper keys before JSON serialization
    public_trials = [
        {k: v for k, v in e.items() if not k.startswith("_")} for e in ranked
    ]

    payload: dict[str, Any] = {
        "study": "nonus_cash_open_v4_stage1_is",
        "currency": "USD",
        "starting_balance_usd": STARTING_BALANCE,
        "per_leg_risk_pct": PER_LEG_RISK_PCT,
        "max_open_risk_pct": MAX_OPEN_RISK_PCT,
        "portfolio_daily_breaker_pct": PORTFOLIO_DAILY_BREAKER_PCT,
        "is_start": IS_START,
        "is_end": IS_END,
        "is_cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
        "n_v4_trials": N_V4_TRIALS,
        "n_all_trials": N_ALL_TRIALS,
        "selection_trial_count": registry.selection_trial_count(),
        "oos_run_count": registry.oos_run_count(),
        "overnight_hold_count_total": total_overnight_holds,
        "promoted_trial_ids": promoted_ids,
        "best_trial_id": str(public_trials[0]["trial_id"]),
        "data_inputs": data_meta,
        "overfitting": {
            "n_days": t_len,
            "n_eff": n_eff_info,
            "n_eff_rounded": n_eff_rounded,
            "cpcv_pbo": cpcv_res.to_dict(),
            "empirical_sr_daily_std": emp_sr_std,
            "romano_wolf": {
                "n_bootstrap": rw_res["n_bootstrap"],
                "block_length": rw_res["block_length"],
                "order": [str(matrix[i]["trial_id"]) for i in rw_res["order"]],
                "raw_pvalues": {
                    str(matrix[i]["trial_id"]): float(rw_res["raw_pvalues"][i])
                    for i in range(N_V4_TRIALS)
                },
                "rw_adjusted_pvalues": {
                    str(matrix[i]["trial_id"]): float(rw_res["rw_adjusted_pvalues"][i])
                    for i in range(N_V4_TRIALS)
                },
            },
        },
        "baseline_lift": baseline_lift_results,
        "trials": public_trials,
        "immutable_sha256_checks": sha_checks,
    }

    json_path = reports_dir / "nonus_cash_open_v4_stage1_is.json"
    md_path = reports_dir / "nonus_cash_open_v4_stage1_is.md"
    json_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _write_markdown_report(md_path, _sanitize_json(payload))

    print(
        f"Completed Non-US Cash-Open v4 Stage 1 IS screen: "
        f"{len(promoted_ids)}/{N_V4_TRIALS} promoted | "
        f"best={payload['best_trial_id']} | "
        f"cpcv_pbo={cpcv_res.pbo:.4f} | "
        f"n_eff={n_eff_info['n_eff']:.2f} | "
        f"overnight={total_overnight_holds}"
    )
    return payload


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Non-US Cash-Open v4 Stage 1 IS screen.")
    parser.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA_DIR)
    parser.add_argument("--reports-dir", type=Path, default=_DEFAULT_REPORTS_DIR)
    parser.add_argument("--registry-path", type=Path, default=_DEFAULT_V4_REGISTRY_PATH)
    parser.add_argument(
        "--reset-v4-registry",
        action="store_true",
        help="Delete existing experiment_registry_v4.jsonl before logging exact 12 rows.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    run_stage1(
        data_dir=args.data_dir,
        reports_dir=args.reports_dir,
        registry_path=args.registry_path,
        reset_v4_registry=args.reset_v4_registry,
    )
