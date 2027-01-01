"""Verification tests for the single-shot 2025-2026 Locked OOS audit of QT-Specialist v2.1."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[1]
_PROJECTS_ROOT = _PKG_ROOT.parent
_RUNS_DIR = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
_REPORTS_DIR = _PKG_ROOT / "reports"
_SCRIPTS_DIR = _PKG_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from quant_lab.engine.macro_calendar import count_news_window_violations  # noqa: E402
from quant_lab.engine.sessions import US_EARLY_CLOSE_DATES, date_to_utc_ms  # noqa: E402
from quant_lab.engine.strategytune_importer import import_strategytune_trades  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402

import run_qt_specialist_v2_1 as v21  # noqa: E402
import run_qt_specialist_v2_1_oos as oos_runner  # noqa: E402

_EXPECTED_EXPORTS = (
    ("st_v2_q1x_2025_sp500_icmarkets_trades.json", "S&P 500", "icmarkets"),
    ("st_v2_q1x_2026_sp500_icmarkets_trades.json", "S&P 500", "icmarkets"),
    ("st_v2_q1x_2025_sp500_pepperstone_trades.json", "S&P 500", "pepperstone"),
    ("st_v2_q1x_2026_sp500_pepperstone_trades.json", "S&P 500", "pepperstone"),
    ("st_i5_d1atr015_2025_icmarkets_trades.json", "Nasdaq 100", "icmarkets"),
    ("st_i5_d1atr015_2026_icmarkets_trades.json", "Nasdaq 100", "icmarkets"),
    ("st_i5_d1atr015_2025_pepperstone_trades.json", "Nasdaq 100", "pepperstone"),
    ("st_i5_d1atr015_2026_pepperstone_trades.json", "Nasdaq 100", "pepperstone"),
)


def test_oos_exports_schema_currency_and_date_bounds() -> None:
    lo_ms = date_to_utc_ms("2025-01-01")
    hi_ms = date_to_utc_ms("2026-12-21", end_of_day=True)
    for fname, expected_ticker, expected_provider in _EXPECTED_EXPORTS:
        path = _RUNS_DIR / fname
        assert path.exists(), f"Missing OOS export: {path}"
        d = json.loads(path.read_text(encoding="utf-8"))
        assert d["hasMore"] is False
        assert d["currency"] == "USD"
        assert d["ticker"] == expected_ticker
        assert d["dataProvider"] == expected_provider
        assert len(d["trades"]) == d["total"]
        for row in d["trades"]:
            assert row["status"] == "Closed"
            assert lo_ms <= int(row["openTimestamp"]) <= hi_ms
            assert lo_ms <= int(row["closeTimestamp"]) <= hi_ms


def test_es_q1x_oos_intraday_early_close_and_news_safe() -> None:
    for provider in ("icmarkets", "pepperstone"):
        trades = []
        for yr in ("2025", "2026"):
            path = _RUNS_DIR / f"st_v2_q1x_{yr}_sp500_{provider}_trades.json"
            trades.extend(import_strategytune_trades(path, starting_balance=100_000.0))
        assert len(trades) > 0
        assert count_news_window_violations(trades, window_min=5) == []
        for trade in trades:
            en_day, _, _, _ = v21._ny_clock(trade.entry_ts_ms)
            ex_day, ex_date, ex_min, ex_sec = v21._ny_clock(trade.exit_ts_ms)
            assert en_day == ex_day, f"ES overnight hold on {trade.trade_id} ({provider})"
            max_min = 785 if ex_date in US_EARLY_CLOSE_DATES else 965
            assert (
                ex_min < max_min
                or (ex_min == max_min and ex_sec == 0 and trade.exit_ts_ms % 1000 == 0)
            ), f"ES late exit on {trade.trade_id} ({ex_date} {ex_min // 60:02d}:{ex_min % 60:02d})"


def test_oos_audit_json_strict_rfc8259_and_registry_integrity() -> None:
    audit_path = _REPORTS_DIR / "qt_specialist_v2_1_oos_2025_2026_audit.json"
    assert audit_path.exists()

    def _reject_non_finite(const: str) -> None:
        raise ValueError(f"Non-RFC8259 constant: {const}")

    data = json.loads(audit_path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)
    assert data["account_currency"] == "USD"
    assert data["oos_scorecard"]["verdict"] in ("PASS", "CONDITIONAL", "FAIL")

    v1_reg = ExperimentRegistry(_REPORTS_DIR / "experiment_registry.jsonl")
    v2_reg = ExperimentRegistry(_REPORTS_DIR / "experiment_registry_v2.jsonl")
    v3_reg = ExperimentRegistry(_REPORTS_DIR / "experiment_registry_v3.jsonl")
    assert v1_reg.oos_run_count() == 0
    assert v3_reg.oos_run_count() == 0
    assert v2_reg.selection_trial_count() == 17
    assert v2_reg.oos_run_count() == 2

    oos_rows = [r for r in v2_reg.load_all() if r.get("split") == "OOS"]
    assert len(oos_rows) == 2
    for row in oos_rows:
        assert row["run_type"] == "diagnostic"
        assert "deflated_sharpe_ratio" not in row["metrics"]


def test_oos_scorecard_evaluator_boundaries() -> None:
    ok = oos_runner.evaluate_oos_scorecard(
        ic_oos_pf_1x=1.15,
        pep_oos_pf_1x=1.15,
        broker_count_diff_pct=10.0,
        ic_es_news=0,
        pep_es_news=0,
        ic_inact_30d=0.05,
        pep_inact_30d=0.05,
    )
    assert ok["verdict"] == "PASS"
    assert ok["all_pass"] is True

    fail = oos_runner.evaluate_oos_scorecard(
        ic_oos_pf_1x=0.95,
        pep_oos_pf_1x=0.80,
        broker_count_diff_pct=2.0,
        ic_es_news=0,
        pep_es_news=0,
        ic_inact_30d=0.01,
        pep_inact_30d=0.01,
    )
    assert fail["verdict"] == "FAIL"
    assert fail["all_pass"] is False

    cond = oos_runner.evaluate_oos_scorecard(
        ic_oos_pf_1x=1.20,
        pep_oos_pf_1x=1.10,
        broker_count_diff_pct=2.0,
        ic_es_news=0,
        pep_es_news=0,
        ic_inact_30d=0.01,
        pep_inact_30d=0.01,
    )
    assert cond["verdict"] == "CONDITIONAL"
    assert cond["all_pass"] is False
