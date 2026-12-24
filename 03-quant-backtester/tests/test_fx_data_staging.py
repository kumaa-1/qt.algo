"""Tests for Task 2: Local H1 FX staging (USDJPY, EURUSD, GBPUSD), OOS seal, and IC Markets parity."""

import json
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

from quant_lab.engine.data_loader import validate_bar_quality
from quant_lab.engine.sessions import date_to_utc_ms
from quant_lab.engine.strategytune_importer import load_chart_data_fixture

_PKG = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG / "scripts"
_RUNS_DIR = _PKG.parent / "02-strategytune-algo" / "runs"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

_PAIR_SPECS = (
    ("USDJPY", "bars_1h_usdjpy.parquet", "icmarkets_usdjpy_h1_parity_fixture.json", 1e-3),
    ("EURUSD", "bars_1h_eurusd.parquet", "icmarkets_eurusd_h1_parity_fixture.json", 1e-5),
    ("GBPUSD", "bars_1h_gbpusd.parquet", "icmarkets_gbpusd_h1_parity_fixture.json", 1e-5),
)


@pytest.mark.parametrize(("ticker", "parquet_name", "fixture_name", "tol"), _PAIR_SPECS)
def test_fx_parquets_schema_oos_seal_and_icmarkets_parity(
    ticker: str,
    parquet_name: str,
    fixture_name: str,
    tol: float,
) -> None:
    parquet_path = _PKG / "data" / "processed" / parquet_name
    fixture_path = _RUNS_DIR / fixture_name
    assert parquet_path.exists(), f"Missing staged {ticker} H1 parquet: {parquet_path}"
    assert fixture_path.exists(), f"Missing {ticker} IC Markets parity fixture: {fixture_path}"

    df = pd.read_parquet(parquet_path)
    assert len(df) >= 28_000
    assert int(df["ts_ms"].min()) <= date_to_utc_ms("2020-01-03")
    assert int(df["ts_ms"].max()) < date_to_utc_ms("2025-01-01")  # Hard Locked OOS seal!

    q = validate_bar_quality(df)
    assert (
        q["monotonic"] is True
        and q["duplicate_ts"] == 0
        and q["nan_rows"] == 0
        and q["invalid_ohlc"] == 0
    )

    fix = load_chart_data_fixture(fixture_path)
    merged = pd.merge(df, fix, on="ts_ms", suffixes=("_local", "_ic"))
    assert len(merged) >= 0.95 * len(fix)
    median_abs_diff = float((merged["close_local"] - merged["close_ic"]).abs().median())
    assert median_abs_diff <= tol


def test_fx_exporter_manifest_is_contiguous_and_oos_sealed() -> None:
    import stage_fx_data

    manifest = stage_fx_data.STRATEGYTUNE_H1_CHUNK_MANIFEST
    assert len(manifest) == 18  # 6 chunks x 3 FX pairs

    expected_start = date_to_utc_ms("2019-12-31")
    oos_cutoff = date_to_utc_ms("2025-01-01")
    max_chunk_ms = 365 * 86_400_000

    for ticker in ("USDJPY", "EURUSD", "GBPUSD"):
        pair_chunks = [c for c in manifest if c["ticker"] == ticker]
        assert len(pair_chunks) == 6
        assert pair_chunks[0]["start"] == expected_start
        assert pair_chunks[-1]["end"] == oos_cutoff
        for idx, chunk in enumerate(pair_chunks):
            assert chunk["data_provider"] == "icmarkets"
            assert chunk["interval"] == 60
            start_ms = int(chunk["start"])
            end_ms = int(chunk["end"])
            assert start_ms < end_ms <= oos_cutoff
            assert end_ms - start_ms <= max_chunk_ms
            if idx > 0:
                assert start_ms == int(pair_chunks[idx - 1]["end"])

    assert "1735689600000" in stage_fx_data.STRATEGYTUNE_H1_EXPORTER_TS

    proc = subprocess.run(
        [sys.executable, str(_SCRIPTS_DIR / "stage_fx_data.py"), "--print-exporter"],
        capture_output=True,
        text=True,
        check=True,
    )
    exported = json.loads(proc.stdout)
    assert exported["exporter_ts"] == stage_fx_data.STRATEGYTUNE_H1_EXPORTER_TS
    assert exported["chunks"] == manifest


def test_decode_h1_step_and_stage_fx_parquet_enforces_checksums_and_oos_seal(
    tmp_path: Path,
) -> None:
    import stage_fx_data

    # Encode 2 sample EURUSD H1 bars (2019-12-30T00:00Z and 01:00Z) plus one post-2025 bar in DataFrame check
    rec0 = "0,112000,15,10,5,100"
    rec1 = ",0,k,5,a,3c"  # base-36: dh=20, dl=5, dc=10, vol=120
    payload = f"{rec0};{rec1}"
    step_file = tmp_path / "step_ok.json"
    step_file.write_text(
        json.dumps(
            {
                "result": {
                    "status": "success",
                    "stats": {
                        "customStats": {
                            "c00": payload,
                            "n_cs": 1,
                            "n_log": 0,
                            "payload_len": len(payload),
                            "count": 2,
                            "close_sum": 112005 + 112015,
                            "scale": 100000,
                        }
                    },
                    "logs": [],
                }
            }
        ),
        encoding="utf-8",
    )

    df = stage_fx_data.decode_strategytune_h1_step_file(step_file, price_scale=100_000)
    assert len(df) == 2
    assert df["close"].iloc[0] == pytest.approx(1.12005)
    assert df["close"].iloc[1] == pytest.approx(1.12015)

    # Corrupt close_sum -> raises ValueError
    bad_file = tmp_path / "step_bad_sum.json"
    bad_payload = json.loads(step_file.read_text(encoding="utf-8"))
    bad_payload["result"]["stats"]["customStats"]["close_sum"] = 999
    bad_file.write_text(json.dumps(bad_payload), encoding="utf-8")
    with pytest.raises(ValueError, match="close_sum"):
        stage_fx_data.decode_strategytune_h1_step_file(bad_file, price_scale=100_000)

    # Post-2025 bar passed to stage_fx_parquet MUST be stripped by Locked OOS seal
    df_with_oos = pd.concat(
        [
            df,
            pd.DataFrame(
                [
                    {
                        "ts_ms": date_to_utc_ms("2025-01-01"),
                        "open": 1.1,
                        "high": 1.11,
                        "low": 1.09,
                        "close": 1.105,
                        "volume": 10.0,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    out_pq = tmp_path / "sealed_eu.parquet"
    summary = stage_fx_data.stage_fx_parquet(
        df_with_oos,
        ticker="EURUSD",
        out_path=out_pq,
        fixture_path=tmp_path / "no_fixture.json",
    )
    assert summary["quality"]["rows"] == 2
    reloaded = pd.read_parquet(out_pq)
    assert int(reloaded["ts_ms"].max()) < date_to_utc_ms("2025-01-01")

