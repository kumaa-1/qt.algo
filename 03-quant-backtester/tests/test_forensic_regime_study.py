"""Verification tests for Iteration 11 zero-retuning Forensic Regime Study."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import pandas as pd
import pytest

_PKG_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _PKG_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from quant_lab.engine.sessions import date_to_utc_ms  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402
from run_forensic_regime_study import oaxaca_blinder_threefold  # noqa: E402

_REPORTS_DIR = _PKG_ROOT / "reports"
_DAILY_JSON = _REPORTS_DIR / "forensic_regime_daily_icmarkets_2020_2026.json"
_STUDY_JSON = _REPORTS_DIR / "qt_specialist_v2_1_forensic_regime_study.json"
_DATA_DIR = _PKG_ROOT / "data" / "processed"


def _strict_loads(path: Path) -> dict:
    def _reject_nonfinite(tok: str) -> None:
        raise ValueError(f"Non-RFC-8259 token {tok!r} in {path}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_nonfinite)


def test_oaxaca_blinder_synthetic_identity() -> None:
    ref = [
        {"g": "A", "r_1x": 1.0},
        {"g": "A", "r_1x": 0.5},
        {"g": "B", "r_1x": -0.5},
        {"g": "B", "r_1x": 0.2},
    ]
    dec = [
        {"g": "A", "r_1x": -0.2},
        {"g": "B", "r_1x": -0.8},
        {"g": "B", "r_1x": 0.1},
        {"g": "C", "r_1x": 0.4},
    ]
    res = oaxaca_blinder_threefold(ref, dec, "g", "r_1x")
    recon = res["composition"] + res["within_regime"] + res["interaction"]
    assert math.isclose(recon, res["delta_e"], abs_tol=1e-12)
    assert res["identity_err"] < 1e-12


def test_forensic_json_files_are_strict_rfc8259() -> None:
    daily = _strict_loads(_DAILY_JSON)
    study = _strict_loads(_STUDY_JSON)
    assert len(daily["symbols"]["NAS100"]) >= 1700
    assert len(daily["symbols"]["SP500"]) >= 1700
    assert study["account_currency"] == "USD"


def test_oaxaca_identities_and_trade_join_parity() -> None:
    study = _strict_loads(_STUDY_JSON)
    pc = study["pillar_c_causal_oaxaca"]

    assert pc["icmarkets"]["ES"]["total_trades"] == 503
    assert pc["icmarkets"]["NQ"]["total_trades"] == 258
    assert pc["pepperstone"]["ES"]["total_trades"] == 500
    assert pc["pepperstone"]["NQ"]["total_trades"] == 256

    for broker in ("icmarkets", "pepperstone"):
        for leg in ("ES", "NQ"):
            node = pc[broker][leg]
            match_rate = node["matched_trades"] / node["total_trades"]
            assert match_rate >= 0.99, f"{broker} {leg} match_rate={match_rate:.4f}"
            for cname, groups in node["oaxaca_blinder"].items():
                for gk, ob in groups.items():
                    recon = ob["composition"] + ob["within_regime"] + ob["interaction"]
                    assert math.isclose(
                        recon, ob["delta_e"], abs_tol=1e-12
                    ), f"{broker}/{leg}/{cname}/{gk} identity mismatch"


def test_oos_parquets_and_registries_unmodified() -> None:
    cutoff_ms = date_to_utc_ms("2025-01-01")
    for fname in ("bars_15m.parquet", "bars_15m_sp500.parquet"):
        df = pd.read_parquet(_DATA_DIR / fname)
        assert int(df["ts_ms"].max()) < cutoff_ms, f"{fname} leaked >= 2025-01-01"

    v1 = ExperimentRegistry(_REPORTS_DIR / "experiment_registry.jsonl")
    v2 = ExperimentRegistry(_REPORTS_DIR / "experiment_registry_v2.jsonl")
    v3 = ExperimentRegistry(_REPORTS_DIR / "experiment_registry_v3.jsonl")
    assert v1.selection_trial_count() == 70
    assert v1.oos_run_count() == 0
    assert v2.selection_trial_count() == 17
    assert v2.oos_run_count() == 2
    assert v3.selection_trial_count() == 8
    assert v3.oos_run_count() == 0
