"""Causal multi-sleeve, multi-symbol portfolio risk merger and correlation analyzer."""

from collections import defaultdict
from dataclasses import dataclass, replace
import math
from typing import Any, Literal

import numpy as np
import pandas as pd

from quant_lab.config import PortfolioConfig
from quant_lab.engine.sessions import qt_day_id_from_ts_ms
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics

DropReason = Literal["MAX_OPEN_RISK", "DAILY_BREAKER"]


@dataclass(frozen=True)
class DroppedTrade:
    """Candidate trade rejected by portfolio-level open-risk cap or daily loss breaker."""

    leg: str
    trade: TradeRecord
    reason: DropReason


@dataclass
class PortfolioResult:
    """Merged portfolio trade log, dropped diagnostics, daily returns, and correlations."""

    trades: list[TradeRecord]
    dropped_trades: list[DroppedTrade]
    daily_returns: pd.Series
    correlation_matrix: dict[str, dict[str, float]]
    per_leg_trades: dict[str, list[TradeRecord]]
    per_leg_summary: dict[str, dict[str, Any]]


def _pairwise_corr(a: np.ndarray, b: np.ndarray) -> float:
    """Return finite Pearson correlation, falling back to 0.0 for short or zero-variance series."""
    if a.size < 2 or b.size < 2:
        return 0.0
    if float(np.ptp(a)) == 0.0 or float(np.ptp(b)) == 0.0:
        return 0.0
    if float(np.std(a)) <= 0.0 or float(np.std(b)) <= 0.0:
        return 0.0
    val = float(np.corrcoef(a, b)[0, 1])
    return val if math.isfinite(val) else 0.0


class PortfolioSimulator:
    """Chronological, strictly causal merger enforcing portfolio risk caps and breakers."""

    def __init__(self, cfg: PortfolioConfig) -> None:
        if cfg.starting_balance <= 0.0:
            raise ValueError(f"starting_balance must be > 0, got {cfg.starting_balance}")
        if cfg.per_leg_risk_pct <= 0.0:
            raise ValueError(f"per_leg_risk_pct must be > 0, got {cfg.per_leg_risk_pct}")
        if cfg.max_open_risk_pct <= 0.0:
            raise ValueError(f"max_open_risk_pct must be > 0, got {cfg.max_open_risk_pct}")
        if cfg.portfolio_daily_breaker_pct <= 0.0:
            raise ValueError(
                f"portfolio_daily_breaker_pct must be > 0, got {cfg.portfolio_daily_breaker_pct}"
            )
        if cfg.leg_risk_pct_map is not None:
            for leg_name, risk_val in cfg.leg_risk_pct_map.items():
                if not math.isfinite(risk_val) or risk_val <= 0.0:
                    raise ValueError(
                        f"leg_risk_pct_map[{leg_name!r}] must be finite and > 0, got {risk_val}"
                    )
        self.cfg = cfg
        self._tie_rank = {leg: idx for idx, leg in enumerate(cfg.tie_break_order)}

    def merge(
        self,
        leg_trades: dict[str, list[TradeRecord]],
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> PortfolioResult:
        """Merge leg trade lists causally with deterministic priority and R-preserving rescaling."""
        cfg = self.cfg
        starting_balance = float(cfg.starting_balance)
        default_leg_risk_pct = float(cfg.per_leg_risk_pct)
        max_open_risk_pct = float(cfg.max_open_risk_pct)
        breaker_usd = starting_balance * (float(cfg.portfolio_daily_breaker_pct) / 100.0)
        default_rank = len(cfg.tie_break_order)
        book_on_exit_day = bool(cfg.book_on_exit_day)

        leg_keys = list(leg_trades.keys())
        candidates = [
            (leg, trade) for leg in leg_keys for trade in leg_trades[leg]
        ]
        candidates.sort(
            key=lambda item: (
                item[1].entry_ts_ms,
                self._tie_rank.get(item[0], default_rank),
                item[0],
                item[1].exit_ts_ms,
                item[1].trade_id,
            )
        )

        # Tracks (exit_ts_ms, qt_day_id, leg_risk_pct, rescaled_pnl_usd) for currently open positions.
        active_open: list[tuple[int, int, float, float]] = []
        realized_day_pnl_usd: dict[int, float] = defaultdict(float)

        admitted: list[TradeRecord] = []
        dropped_trades: list[DroppedTrade] = []
        per_leg_trades: dict[str, list[TradeRecord]] = {leg: [] for leg in leg_keys}
        dropped_counts: dict[str, int] = {leg: 0 for leg in leg_keys}

        for leg, trade in candidates:
            # 1. Causal release of trades closed on or before this candidate's entry timestamp.
            still_open: list[tuple[int, int, float, float]] = []
            for act_exit_ts, act_day_id, act_risk_pct, act_pnl_usd in active_open:
                if act_exit_ts <= trade.entry_ts_ms:
                    realized_day_pnl_usd[act_day_id] += act_pnl_usd
                else:
                    still_open.append((act_exit_ts, act_day_id, act_risk_pct, act_pnl_usd))
            active_open = still_open
            open_risk_pct = sum(item[2] for item in active_open)

            leg_risk_pct = (
                float(cfg.leg_risk_pct_map[leg])
                if cfg.leg_risk_pct_map is not None and leg in cfg.leg_risk_pct_map
                else default_leg_risk_pct
            )
            cand_day_id = (
                qt_day_id_from_ts_ms(trade.entry_ts_ms)
                if book_on_exit_day
                else int(trade.qt_day_id)
            )

            # 2. Portfolio daily loss breaker on realized PnL for this day.
            if realized_day_pnl_usd[cand_day_id] <= -breaker_usd + 1e-9:
                dropped_trades.append(DroppedTrade(leg=leg, trade=trade, reason="DAILY_BREAKER"))
                dropped_counts[leg] += 1
                continue

            # 3. Maximum concurrent open risk cap.
            if open_risk_pct + leg_risk_pct > max_open_risk_pct + 1e-9:
                dropped_trades.append(DroppedTrade(leg=leg, trade=trade, reason="MAX_OPEN_RISK"))
                dropped_counts[leg] += 1
                continue

            # 4. Admit and rescale risk/PnL while preserving realized_r, MAE/MFE, SL, and tp_price.
            risk_usd = starting_balance * (leg_risk_pct / 100.0)
            pnl_usd = float(trade.realized_r) * risk_usd
            rescaled = replace(
                trade,
                trade_id=f"{leg}__{trade.trade_id}",
                risk_usd=risk_usd,
                pnl_usd=pnl_usd,
            )
            exit_day_id = (
                qt_day_id_from_ts_ms(rescaled.exit_ts_ms)
                if book_on_exit_day
                else int(rescaled.qt_day_id)
            )
            active_open.append((rescaled.exit_ts_ms, exit_day_id, leg_risk_pct, pnl_usd))
            admitted.append(rescaled)
            per_leg_trades[leg].append(rescaled)

        daily_returns = build_daily_returns_from_trades(
            admitted,
            starting_balance,
            start_date=start_date,
            end_date=end_date,
            book_on_exit_day=book_on_exit_day,
        )

        corr_start = (
            start_date
            if start_date is not None
            else (str(daily_returns.index[0]) if len(daily_returns) else None)
        )
        corr_end = (
            end_date
            if end_date is not None
            else (str(daily_returns.index[-1]) if len(daily_returns) else None)
        )

        leg_daily: dict[str, pd.Series] = {}
        leg_arrays: dict[str, np.ndarray] = {}
        for leg in leg_keys:
            series = build_daily_returns_from_trades(
                per_leg_trades[leg],
                starting_balance,
                start_date=corr_start,
                end_date=corr_end,
                book_on_exit_day=book_on_exit_day,
            )
            leg_daily[leg] = series
            if len(daily_returns) > 0:
                leg_arrays[leg] = series.reindex(daily_returns.index, fill_value=0.0).to_numpy(
                    dtype=np.float64
                )
            else:
                leg_arrays[leg] = np.array([], dtype=np.float64)

        correlation_matrix: dict[str, dict[str, float]] = {}
        for leg_a in leg_keys:
            row: dict[str, float] = {}
            for leg_b in leg_keys:
                if leg_a == leg_b:
                    row[leg_b] = 1.0
                else:
                    row[leg_b] = _pairwise_corr(leg_arrays[leg_a], leg_arrays[leg_b])
            correlation_matrix[leg_a] = row

        per_leg_summary: dict[str, dict[str, Any]] = {}
        for leg in leg_keys:
            leg_admitted = per_leg_trades[leg]
            m = compute_metrics(
                leg_admitted,
                leg_daily[leg],
                starting_balance=starting_balance,
            )
            per_leg_summary[leg] = {
                "admitted": len(leg_admitted),
                "dropped": dropped_counts[leg],
                "total_r": float(m["total_r"]),
                "net_pnl_usd": float(m["net_pnl_usd"]),
                "profit_factor": float(m["profit_factor"]),
            }

        return PortfolioResult(
            trades=admitted,
            dropped_trades=dropped_trades,
            daily_returns=daily_returns,
            correlation_matrix=correlation_matrix,
            per_leg_trades=per_leg_trades,
            per_leg_summary=per_leg_summary,
        )
