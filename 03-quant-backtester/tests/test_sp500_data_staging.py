"""Tests for Task 2: Local S&P 500 M15 data staging, OOS seal, and IC Markets parity."""

from datetime import date
import inspect
import json
import lzma
from pathlib import Path
import struct
import subprocess
import sys

import pandas as pd
import pytest
import requests

from quant_lab.engine.data_loader import validate_bar_quality
from quant_lab.engine.sessions import date_to_utc_ms
from quant_lab.engine.strategytune_importer import load_chart_data_fixture

_PKG = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import stage_sp500_data  # noqa: E402

_SP500_PARQUET = _PKG / "data" / "processed" / "bars_15m_sp500.parquet"
_SP500_FIXTURE = (
    _PKG.parent / "02-strategytune-algo" / "runs" / "icmarkets_sp500_m15_parity_fixture.json"
)


class _StubResponse:
    def __init__(self, status_code: int, content: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class _StubSession:
    def __init__(self, outcomes: list[object]) -> None:
        self._outcomes = list(outcomes)
        self.calls = 0

    def get(self, url: str, timeout: int = 20) -> _StubResponse:
        self.calls += 1
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item  # type: ignore[return-value]


def _make_bi5_min1_payload() -> bytes:
    raw = struct.pack(">IIIIIf", 60, 4300_000, 4301_500, 4299_500, 4302_000, 12.0)
    return lzma.compress(raw)


def test_sp500_parquet_schema_oos_seal_and_icmarkets_bar_parity() -> None:
    assert _SP500_PARQUET.exists(), f"Missing staged SP500 parquet: {_SP500_PARQUET}"
    df = pd.read_parquet(_SP500_PARQUET)
    assert len(df) >= 100_000
    assert int(df["ts_ms"].max()) < date_to_utc_ms("2025-01-01")  # Hard OOS seal!
    assert int(df["ts_ms"].min()) <= date_to_utc_ms("2020-01-02")
    q = validate_bar_quality(df)
    assert (
        q["monotonic"] is True
        and q["duplicate_ts"] == 0
        and q["nan_rows"] == 0
        and q["invalid_ohlc"] == 0
    )

    # Cross-check price scale & UTC alignment against IC Markets fixture (2023-06-01..15)
    fix = load_chart_data_fixture(_SP500_FIXTURE)
    merged = pd.merge(df, fix, on="ts_ms", suffixes=("_local", "_ic"))
    assert len(merged) >= 0.85 * len(fix)
    median_abs_diff = float((merged["close_local"] - merged["close_ic"]).abs().median())
    assert median_abs_diff <= 2.5  # Same index scale (~4300) and UTC bar alignment


def test_fetch_dukascopy_day_retries_empty_429_500_and_handles_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stage_sp500_data.time, "sleep", lambda _s: None)
    sample_day = date(2023, 6, 5)

    # Empty-body 429 must retry and fail loudly instead of returning an empty frame
    sess_429 = _StubSession([_StubResponse(429, b""), _StubResponse(429, b""), _StubResponse(429, b"")])
    with pytest.raises(requests.HTTPError, match="429"):
        stage_sp500_data._fetch_dukascopy_day(
            sample_day, symbol="USA500IDXUSD", price_scale=1000.0, max_retries=3, session=sess_429  # type: ignore[arg-type]
        )
    assert sess_429.calls == 3

    # Empty-body 500 must retry and fail loudly on exhaustion
    sess_500 = _StubSession([_StubResponse(500, b""), _StubResponse(502, b"")])
    with pytest.raises(requests.HTTPError, match="502"):
        stage_sp500_data._fetch_dukascopy_day(
            sample_day, symbol="USA500IDXUSD", price_scale=1000.0, max_retries=2, session=sess_500  # type: ignore[arg-type]
        )
    assert sess_500.calls == 2

    # Empty-body 403 must fail immediately without retrying
    sess_403 = _StubSession([_StubResponse(403, b"")])
    with pytest.raises(requests.HTTPError, match="403"):
        stage_sp500_data._fetch_dukascopy_day(
            sample_day, symbol="USA500IDXUSD", price_scale=1000.0, max_retries=3, session=sess_403  # type: ignore[arg-type]
        )
    assert sess_403.calls == 1

    # 404 returns an empty DataFrame cleanly without raising
    sess_404 = _StubSession([_StubResponse(404, b"")])
    df_404 = stage_sp500_data._fetch_dukascopy_day(
        sample_day, symbol="USA500IDXUSD", price_scale=1000.0, max_retries=3, session=sess_404  # type: ignore[arg-type]
    )
    assert df_404.empty and sess_404.calls == 1

    # Transient RequestException + 500 recover on subsequent 200 payload
    sess_recover = _StubSession(
        [
            requests.ConnectionError("reset"),
            _StubResponse(500, b""),
            _StubResponse(200, _make_bi5_min1_payload()),
        ]
    )
    df_ok = stage_sp500_data._fetch_dukascopy_day(
        sample_day, symbol="USA500IDXUSD", price_scale=1000.0, max_retries=3, session=sess_recover  # type: ignore[arg-type]
    )
    assert len(df_ok) == 1 and sess_recover.calls == 3
    assert df_ok["close"].iloc[0] == pytest.approx(4301.5)

    assert inspect.signature(stage_sp500_data.fetch_dukascopy_m15).parameters["max_workers"].default == 4


def test_strategytune_exporter_manifest_is_contiguous_and_oos_sealed() -> None:
    manifest = stage_sp500_data.STRATEGYTUNE_CHUNK_MANIFEST
    assert len(manifest) == 27
    assert manifest[0]["start"] == date_to_utc_ms("2019-12-31")
    assert manifest[-1]["end"] == date_to_utc_ms("2025-01-01")
    for idx, chunk in enumerate(manifest):
        assert chunk["ticker"] == "S&P 500"
        assert chunk["data_provider"] == "icmarkets"
        assert chunk["interval"] == 15
        assert int(chunk["start"]) < int(chunk["end"]) <= date_to_utc_ms("2025-01-01")
        if idx > 0:
            assert chunk["start"] == manifest[idx - 1]["end"]

    assert "1735689600000" in stage_sp500_data.STRATEGYTUNE_EXPORTER_TS

    proc = subprocess.run(
        [sys.executable, str(_SCRIPTS_DIR / "stage_sp500_data.py"), "--print-exporter"],
        capture_output=True,
        text=True,
        check=True,
    )
    exported = json.loads(proc.stdout)
    assert exported["exporter_ts"] == stage_sp500_data.STRATEGYTUNE_EXPORTER_TS
    assert exported["chunks"] == manifest
