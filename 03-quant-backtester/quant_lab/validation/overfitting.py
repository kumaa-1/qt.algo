"""Institutional overfitting, multiple-testing, and track-record diagnostics.

Implements publication-exact routines in pure numpy/scipy (zero extra dependencies):
- Probabilistic Sharpe Ratio (PSR) — Bailey & López de Prado (2012)
- Minimum Track Record Length (MinTRL) — Bailey & López de Prado (2012/2014)
- Effective number of independent trials (participation ratio of correlation matrix)
- Combinatorial Purged Cross-Validation (CPCV) & Probability of Backtest Overfitting (PBO)
  — Bailey, Borwein, López de Prado & Zhu (2017)
- Romano-Wolf StepM multiple-testing step-down p-values with stationary block bootstrap
  — Romano & Wolf (2005) / Politis & Romano (1994)
"""

from __future__ import annotations

from dataclasses import dataclass
import itertools
import math
from typing import Any

import numpy as np
from scipy.stats import kurtosis, norm, rankdata, skew

_EULER_MASCHERONI = 0.5772156649
_TRADING_DAYS_PER_YEAR = 252.0


def _clean_1d(daily_returns: np.ndarray) -> np.ndarray:
    arr = np.asarray(daily_returns, dtype=np.float64).ravel()
    return arr[np.isfinite(arr)]


def _validate_2d_matrix(trial_returns_matrix: np.ndarray, *, min_days: int, min_trials: int) -> np.ndarray:
    mat = np.asarray(trial_returns_matrix, dtype=np.float64)
    if mat.ndim != 2:
        raise ValueError(f"trial_returns_matrix must be 2D (T, N), got shape {mat.shape}")
    if not np.all(np.isfinite(mat)):
        raise ValueError("trial_returns_matrix must contain only finite values")
    t_len, n_trials = int(mat.shape[0]), int(mat.shape[1])
    if t_len < min_days:
        raise ValueError(f"Need at least {min_days} days, got {t_len}")
    if n_trials < min_trials:
        raise ValueError(f"Need at least {min_trials} trials, got {n_trials}")
    return mat


def _col_sharpe_annual(mat: np.ndarray) -> np.ndarray:
    if mat.shape[0] < 2:
        return np.zeros(mat.shape[1], dtype=np.float64)
    means = np.mean(mat, axis=0)
    stds = np.std(mat, axis=0, ddof=1)
    out = np.zeros(mat.shape[1], dtype=np.float64)
    valid = stds > 0.0
    out[valid] = (means[valid] / stds[valid]) * math.sqrt(_TRADING_DAYS_PER_YEAR)
    return out


def probabilistic_sharpe_ratio(
    daily_returns: np.ndarray,
    sr_benchmark: float = 0.0,
) -> float:
    """Compute Bailey & López de Prado (2012) Probabilistic Sharpe Ratio (PSR)."""
    r = _clean_1d(daily_returns)
    t_len = int(r.size)
    if t_len < 5 or float(np.ptp(r)) == 0.0:
        return 0.0
    std = float(np.std(r, ddof=1))
    if std <= 0.0 or not math.isfinite(std):
        return 0.0

    sr = float(np.mean(r)) / std
    gamma3 = float(skew(r, bias=False))
    gamma4 = float(kurtosis(r, fisher=False, bias=False))
    if not (math.isfinite(gamma3) and math.isfinite(gamma4)):
        return 0.0

    var_sr = (1.0 - gamma3 * sr + ((gamma4 - 1.0) / 4.0) * (sr**2)) / (t_len - 1)
    denom = math.sqrt(max(1e-12, var_sr))
    return float(np.clip(norm.cdf((sr - float(sr_benchmark)) / denom), 0.0, 1.0))


def min_track_record_length(
    daily_returns: np.ndarray,
    *,
    sr_benchmark: float = 0.0,
    confidence: float = 0.95,
    n_trials: int = 1,
    sr_trials_std: float | None = None,
) -> dict[str, Any]:
    """Compute Minimum Track Record Length (MinTRL) in trading days and years."""
    if not (0.5 < float(confidence) < 1.0):
        raise ValueError(f"confidence must be in (0.5, 1.0), got {confidence}")
    if int(n_trials) < 1:
        raise ValueError(f"n_trials must be >= 1, got {n_trials}")
    if sr_trials_std is not None and float(sr_trials_std) < 0.0:
        raise ValueError(f"sr_trials_std must be >= 0, got {sr_trials_std}")

    r = _clean_1d(daily_returns)
    t_len = int(r.size)
    n_t = int(n_trials)

    if t_len < 5 or float(np.ptp(r)) == 0.0:
        return {
            "observed_days": t_len,
            "sr_daily": 0.0,
            "sr_annual": 0.0,
            "sr_star_daily": float(sr_benchmark),
            "sr_star_annual": float(sr_benchmark) * math.sqrt(_TRADING_DAYS_PER_YEAR),
            "skewness": 0.0,
            "kurtosis": 3.0,
            "confidence": float(confidence),
            "n_trials": n_t,
            "psr_or_dsr": 0.0,
            "min_trl_days": math.inf,
            "min_trl_years": math.inf,
            "sufficient_sample": False,
        }

    std = float(np.std(r, ddof=1))
    if std <= 0.0 or not math.isfinite(std):
        return {
            "observed_days": t_len,
            "sr_daily": 0.0,
            "sr_annual": 0.0,
            "sr_star_daily": float(sr_benchmark),
            "sr_star_annual": float(sr_benchmark) * math.sqrt(_TRADING_DAYS_PER_YEAR),
            "skewness": 0.0,
            "kurtosis": 3.0,
            "confidence": float(confidence),
            "n_trials": n_t,
            "psr_or_dsr": 0.0,
            "min_trl_days": math.inf,
            "min_trl_years": math.inf,
            "sufficient_sample": False,
        }

    sr = float(np.mean(r)) / std
    gamma3 = float(skew(r, bias=False))
    gamma4 = float(kurtosis(r, fisher=False, bias=False))
    if not (math.isfinite(gamma3) and math.isfinite(gamma4)):
        return {
            "observed_days": t_len,
            "sr_daily": sr,
            "sr_annual": sr * math.sqrt(_TRADING_DAYS_PER_YEAR),
            "sr_star_daily": float(sr_benchmark),
            "sr_star_annual": float(sr_benchmark) * math.sqrt(_TRADING_DAYS_PER_YEAR),
            "skewness": 0.0,
            "kurtosis": 3.0,
            "confidence": float(confidence),
            "n_trials": n_t,
            "psr_or_dsr": 0.0,
            "min_trl_days": math.inf,
            "min_trl_years": math.inf,
            "sufficient_sample": False,
        }

    if n_t > 1:
        sr_std = (1.0 / math.sqrt(t_len - 1)) if sr_trials_std is None else float(sr_trials_std)
        z1 = float(norm.ppf(1.0 - 1.0 / n_t))
        z2 = float(norm.ppf(1.0 - 1.0 / (n_t * math.e)))
        sr_max_null = sr_std * ((1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)
        sr_star = max(float(sr_benchmark), sr_max_null)
    else:
        sr_star = float(sr_benchmark)

    psr_or_dsr = probabilistic_sharpe_ratio(r, sr_benchmark=sr_star)

    if sr <= sr_star:
        min_trl_days = math.inf
        min_trl_years = math.inf
        sufficient = False
    else:
        z_alpha = float(norm.ppf(float(confidence)))
        non_normal_mult = max(1e-12, 1.0 - gamma3 * sr + ((gamma4 - 1.0) / 4.0) * (sr**2))
        min_trl_days = float(1.0 + non_normal_mult * ((z_alpha / (sr - sr_star)) ** 2))
        min_trl_years = float(min_trl_days / _TRADING_DAYS_PER_YEAR)
        sufficient = bool(t_len >= min_trl_days)

    return {
        "observed_days": t_len,
        "sr_daily": float(sr),
        "sr_annual": float(sr * math.sqrt(_TRADING_DAYS_PER_YEAR)),
        "sr_star_daily": float(sr_star),
        "sr_star_annual": float(sr_star * math.sqrt(_TRADING_DAYS_PER_YEAR)),
        "skewness": float(gamma3),
        "kurtosis": float(gamma4),
        "confidence": float(confidence),
        "n_trials": n_t,
        "psr_or_dsr": float(psr_or_dsr),
        "min_trl_days": min_trl_days,
        "min_trl_years": min_trl_years,
        "sufficient_sample": sufficient,
    }


def effective_num_trials(trial_returns_matrix: np.ndarray) -> dict[str, Any]:
    """Compute effective number of independent trials via correlation eigenvalue ratio."""
    mat = _validate_2d_matrix(trial_returns_matrix, min_days=5, min_trials=1)
    n_raw = int(mat.shape[1])
    stds = np.std(mat, axis=0, ddof=1)
    active_mask = stds > 0.0
    n_active = int(np.sum(active_mask))

    if n_active <= 1:
        return {
            "n_raw": n_raw,
            "n_active": n_active,
            "n_eff": float(n_active),
            "mean_offdiag_corr": 0.0,
            "max_offdiag_corr": 0.0,
        }

    active = mat[:, active_mask]
    corr = np.corrcoef(active, rowvar=False)
    corr = np.clip(np.nan_to_num(corr, nan=0.0, posinf=1.0, neginf=-1.0), -1.0, 1.0)
    np.fill_diagonal(corr, 1.0)

    eig = np.maximum(0.0, np.linalg.eigvalsh(corr))
    denom = float(np.sum(eig**2))
    if denom > 0.0:
        n_eff = float(np.clip((float(np.sum(eig)) ** 2) / denom, 1.0, float(n_active)))
    else:
        n_eff = 1.0

    triu_idx = np.triu_indices(n_active, k=1)
    offdiag = corr[triu_idx]
    return {
        "n_raw": n_raw,
        "n_active": n_active,
        "n_eff": n_eff,
        "mean_offdiag_corr": float(np.mean(offdiag)),
        "max_offdiag_corr": float(np.max(offdiag)),
    }


@dataclass(frozen=True)
class CSCVPBOResult:
    """Aggregated Combinatorial Purged Cross-Validation (CPCV) & PBO statistics."""

    pbo: float
    prob_oos_loss: float
    median_logit: float
    mean_is_sr: float
    mean_oos_sr: float
    degradation_slope: float
    degradation_r2: float
    n_combinations: int
    n_trials: int
    n_days: int
    n_groups: int
    purge_days: int
    embargo_days: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "pbo": self.pbo,
            "prob_oos_loss": self.prob_oos_loss,
            "median_logit": self.median_logit,
            "mean_is_sr": self.mean_is_sr,
            "mean_oos_sr": self.mean_oos_sr,
            "degradation_slope": self.degradation_slope,
            "degradation_r2": self.degradation_r2,
            "n_combinations": self.n_combinations,
            "n_trials": self.n_trials,
            "n_days": self.n_days,
            "n_groups": self.n_groups,
            "purge_days": self.purge_days,
            "embargo_days": self.embargo_days,
        }


def combinatorial_purged_cv_pbo(
    trial_returns_matrix: np.ndarray,
    *,
    n_groups: int = 10,
    purge_days: int = 1,
    embargo_days: int = 0,
    max_combinations: int | None = None,
    seed: int = 42,
) -> CSCVPBOResult:
    """Run Combinatorial Purged Cross-Validation (CSCV) to estimate PBO."""
    if not isinstance(n_groups, int) or isinstance(n_groups, bool) or n_groups < 4 or n_groups % 2 != 0:
        raise ValueError(f"n_groups must be an even integer >= 4, got {n_groups!r}")
    if purge_days < 0:
        raise ValueError(f"purge_days must be >= 0, got {purge_days}")
    if embargo_days < 0:
        raise ValueError(f"embargo_days must be >= 0, got {embargo_days}")
    min_days = n_groups * (purge_days + embargo_days + 5)
    mat = _validate_2d_matrix(trial_returns_matrix, min_days=min_days, min_trials=2)
    t_len, n_trials = int(mat.shape[0]), int(mat.shape[1])

    groups = np.array_split(np.arange(t_len, dtype=np.int64), n_groups)
    all_combos = list(itertools.combinations(range(n_groups), n_groups // 2))
    if max_combinations is not None:
        if max_combinations < 1:
            raise ValueError(f"max_combinations must be >= 1, got {max_combinations}")
        if max_combinations < len(all_combos):
            rng = np.random.default_rng(seed)
            pick = np.sort(rng.choice(len(all_combos), size=max_combinations, replace=False))
            combos = [all_combos[int(i)] for i in pick]
        else:
            combos = all_combos
    else:
        combos = all_combos

    is_star_srs = np.empty(len(combos), dtype=np.float64)
    oos_star_srs = np.empty(len(combos), dtype=np.float64)
    logits = np.empty(len(combos), dtype=np.float64)

    all_group_set = set(range(n_groups))
    for idx, is_groups in enumerate(combos):
        is_set = set(is_groups)
        oos_set = all_group_set - is_set
        oos_groups = sorted(oos_set)

        oos_idx = np.concatenate([groups[g] for g in oos_groups])
        is_chunks: list[np.ndarray] = []
        for g in is_groups:
            chunk = groups[g]
            left_trim = (purge_days + embargo_days) if (g - 1) in oos_set else 0
            right_trim = purge_days if (g + 1) in oos_set else 0
            end_pos = len(chunk) - right_trim if right_trim > 0 else len(chunk)
            if end_pos > left_trim:
                is_chunks.append(chunk[left_trim:end_pos])
        is_idx = np.concatenate(is_chunks) if is_chunks else np.array([], dtype=np.int64)

        is_srs = _col_sharpe_annual(mat[is_idx])
        oos_srs = _col_sharpe_annual(mat[oos_idx])

        n_star = int(np.argmax(is_srs))
        ranks = rankdata(oos_srs, method="average")
        omega = float(ranks[n_star] / (n_trials + 1.0))
        logit = math.log(omega / (1.0 - omega))

        is_star_srs[idx] = float(is_srs[n_star])
        oos_star_srs[idx] = float(oos_srs[n_star])
        logits[idx] = logit

    pbo = float(np.mean(logits <= 0.0))
    prob_oos_loss = float(np.mean(oos_star_srs <= 0.0))
    median_logit = float(np.median(logits))
    mean_is_sr = float(np.mean(is_star_srs))
    mean_oos_sr = float(np.mean(oos_star_srs))

    if float(np.ptp(is_star_srs)) > 0.0 and float(np.std(is_star_srs, ddof=1)) > 0.0:
        x = is_star_srs
        y = oos_star_srs
        x_centered = x - np.mean(x)
        y_centered = y - np.mean(y)
        ss_xx = float(np.sum(x_centered**2))
        slope = float(np.sum(x_centered * y_centered) / ss_xx) if ss_xx > 0.0 else 0.0
        intercept = float(np.mean(y)) - slope * float(np.mean(x))
        resid = y - (slope * x + intercept)
        ss_tot = float(np.sum(y_centered**2))
        r2 = float(1.0 - np.sum(resid**2) / ss_tot) if ss_tot > 0.0 else 0.0
    else:
        slope = 0.0
        r2 = 0.0

    return CSCVPBOResult(
        pbo=pbo,
        prob_oos_loss=prob_oos_loss,
        median_logit=median_logit,
        mean_is_sr=mean_is_sr,
        mean_oos_sr=mean_oos_sr,
        degradation_slope=slope,
        degradation_r2=r2,
        n_combinations=len(combos),
        n_trials=n_trials,
        n_days=t_len,
        n_groups=n_groups,
        purge_days=purge_days,
        embargo_days=embargo_days,
    )


def _stationary_bootstrap_indices(
    t_len: int,
    block_length: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Draw a Politis-Romano (1994) stationary bootstrap index sequence of length t_len."""
    p_jump = 1.0 / float(block_length)
    indices = np.empty(t_len, dtype=np.int64)
    indices[0] = int(rng.integers(0, t_len))
    if t_len == 1:
        return indices
    jumps = rng.random(t_len - 1) < p_jump
    rand_starts = rng.integers(0, t_len, size=t_len - 1)
    for t in range(1, t_len):
        if jumps[t - 1]:
            indices[t] = int(rand_starts[t - 1])
        else:
            indices[t] = (indices[t - 1] + 1) % t_len
    return indices


def romano_wolf_stepdown(
    trial_returns_matrix: np.ndarray,
    *,
    n_bootstrap: int = 1000,
    block_length: float = 5.0,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute Romano-Wolf StepM multiple-testing-adjusted p-values across trials."""
    if n_bootstrap < 100:
        raise ValueError(f"n_bootstrap must be >= 100, got {n_bootstrap}")
    if block_length < 1.0:
        raise ValueError(f"block_length must be >= 1.0, got {block_length}")
    mat = _validate_2d_matrix(trial_returns_matrix, min_days=10, min_trials=1)
    t_len, n_trials = int(mat.shape[0]), int(mat.shape[1])

    obs_means = np.mean(mat, axis=0)
    obs_stds = np.std(mat, axis=0, ddof=1)
    t_obs = np.zeros(n_trials, dtype=np.float64)
    valid = obs_stds > 0.0
    t_obs[valid] = math.sqrt(t_len) * obs_means[valid] / obs_stds[valid]

    centered = mat - obs_means[None, :]
    rng = np.random.default_rng(seed)
    t_boot = np.zeros((n_bootstrap, n_trials), dtype=np.float64)

    sqrt_t = math.sqrt(t_len)
    for b in range(n_bootstrap):
        idx = _stationary_bootstrap_indices(t_len, block_length, rng)
        sample = centered[idx]
        b_means = np.mean(sample, axis=0)
        b_stds = np.std(sample, axis=0, ddof=1)
        b_valid = b_stds > 1e-15
        t_boot[b, b_valid] = sqrt_t * b_means[b_valid] / b_stds[b_valid]

    raw_pvalues = (1.0 + np.sum(t_boot >= t_obs[None, :], axis=0)) / (n_bootstrap + 1.0)

    order = np.argsort(-t_obs, kind="mergesort")
    p_rw = np.empty(n_trials, dtype=np.float64)
    running_max_p = 0.0
    for k in range(n_trials):
        active_set = order[k:]
        max_t_boot = np.max(t_boot[:, active_set], axis=1)
        col = int(order[k])
        p_step = float((1.0 + np.sum(max_t_boot >= t_obs[col])) / (n_bootstrap + 1.0))
        running_max_p = max(running_max_p, p_step) if k > 0 else p_step
        p_rw[col] = min(1.0, running_max_p)

    return {
        "t_stats": [float(v) for v in t_obs],
        "raw_pvalues": [float(v) for v in raw_pvalues],
        "rw_adjusted_pvalues": [float(v) for v in p_rw],
        "order": [int(i) for i in order],
        "n_bootstrap": int(n_bootstrap),
        "block_length": float(block_length),
    }
