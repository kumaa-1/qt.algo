"""Unit tests for Task 4: Stage 0 Non-US index M15 stager (STOXX50, FTSE100, NK225)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

from quant_lab.engine.sessions import date_to_utc_ms

_PKG = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import stage_nonus_index_data  # noqa: E402


_BASE36_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _to_base36(n: int) -> str:
    if n == 0:
        return "0"
    sign = "-" if n < 0 else ""
    val = abs(n)
    chars: list[str] = []
    while val:
        val, rem = divmod(val, 36)
        chars.append(_BASE36_DIGITS[rem])
    return sign + "".join(reversed(chars))


def _encode_bars(
    bars: list[tuple[int, float, float, float, float, float]],
    *,
    base_ms: int,
    price_scale: float,
) -> tuple[str, int, int]:
    """Mirror StrategyTune TS exporter encoding for synthetic test vectors."""
    recs: list[str] = []
    prev_idx = -1
    prev_c = 0
    close_sum = 0
    for count, (ts_ms, o, h, lo, c, v) in enumerate(bars):
        idx = round((ts_ms - base_ms) / 900_000)
        oi = round(o * price_scale)
        hi = round(h * price_scale)
        li = round(lo * price_scale)
        ci = round(c * price_scale)
        vi = round(v)
        if count == 0:
            rec = f"{idx},{oi},{hi - oi},{oi - li},{ci - oi},{vi}"
        else:
            dt = idx - prev_idx
            dt_s = "" if dt == 1 else _to_base36(dt)
            v_s = "" if vi == 0 else _to_base36(vi)
            rec = (
                f"{dt_s},"
                f"{_to_base36(oi - prev_c)},"
                f"{_to_base36(hi - oi)},"
                f"{_to_base36(oi - li)},"
                f"{_to_base36(ci - oi)},"
                f"{v_s}"
            )
        prev_idx = idx
        prev_c = ci
        close_sum += ci
        recs.append(rec)
    return ";".join(recs), len(recs), close_sum


def _make_step_json(
    payload: str,
    count: int,
    close_sum: int,
    *,
    cs_chunk_size: int = 250,
    cs_max_keys: int = 95,
    log_line_size: int = 1500,
    warnings: list[str] | None = None,
    error_message: str | None = None,
    status: str = "success",
    log_prefix: str = "[2026-01-01T00:00:00Z INFO] ",
) -> dict[str, object]:
    cs_limit = cs_max_keys * cs_chunk_size
    cs_part = payload[:cs_limit]
    log_part = payload[cs_limit:]
    n_cs = (len(cs_part) + cs_chunk_size - 1) // cs_chunk_size if cs_part else 0
    n_log = (len(log_part) + log_line_size - 1) // log_line_size if log_part else 0
    custom_stats: dict[str, object] = {
        f"c{i:02d}": cs_part[i * cs_chunk_size : (i + 1) * cs_chunk_size]
        for i in range(n_cs)
    }
    custom_stats.update(
        {
            "count": count,
            "n_cs": n_cs,
            "n_log": n_log,
            "payload_len": len(payload),
            "close_sum": close_sum,
        }
    )
    logs = [
        f"{log_prefix}{i}|{log_part[i * log_line_size : (i + 1) * log_line_size]}"
        for i in range(n_log)
    ]
    res: dict[str, object] = {
        "status": status,
        "warnings": warnings or [],
        "errorMessage": error_message,
        "stats": {"customStats": custom_stats},
        "logs": logs,
    }
    return {"result": res}


def test_constants_and_symbol_specs() -> None:
    assert stage_nonus_index_data.IS_CUTOFF_MS == date_to_utc_ms("2024-01-01") == 1704067200000
    assert stage_nonus_index_data.BASE_MS == date_to_utc_ms("2019-12-31") == 1577750400000

    specs = stage_nonus_index_data.SYMBOL_SPECS
    assert set(specs.keys()) == {"STOXX50", "FTSE100", "NK225"}
    assert specs["STOXX50"]["ticker"] == "Euro Stoxx 50"
    assert specs["STOXX50"]["price_scale"] == pytest.approx(100.0)
    assert specs["STOXX50"]["out_parquet"] == "bars_15m_stoxx50.parquet"

    assert specs["FTSE100"]["ticker"] == "FTSE 100"
    assert specs["FTSE100"]["price_scale"] == pytest.approx(100.0)
    assert specs["FTSE100"]["out_parquet"] == "bars_15m_ftse100.parquet"

    assert specs["NK225"]["ticker"] == "Nikkei 225"
    assert specs["NK225"]["price_scale"] == pytest.approx(100.0)
    assert specs["NK225"]["out_parquet"] == "bars_15m_nikkei225.parquet"


@pytest.mark.parametrize(
    ("symbol", "expected_ticker"),
    [
        ("STOXX50", "Euro Stoxx 50"),
        ("FTSE100", "FTSE 100"),
        ("NK225", "Nikkei 225"),
    ],
)
def test_build_chunk_manifest_contiguous_and_is_sealed(symbol: str, expected_ticker: str) -> None:
    manifest = stage_nonus_index_data.build_chunk_manifest(symbol, chunk_days=90)
    assert len(manifest) > 0
    assert manifest[0]["start"] == 1577750400000
    assert manifest[-1]["end"] == 1704067200000
    for idx, chunk in enumerate(manifest):
        assert chunk["ticker"] == expected_ticker
        assert chunk["data_provider"] == "icmarkets"
        assert chunk["interval"] == 15
        assert chunk["history_bars"] == 1
        start_ms = int(chunk["start"])
        end_ms = int(chunk["end"])
        assert start_ms < end_ms <= 1704067200000
        assert end_ms - start_ms <= 90 * 86_400_000
        if idx > 0:
            assert start_ms == int(manifest[idx - 1]["end"])


def test_build_chunk_manifest_rejects_unknown_symbol() -> None:
    with pytest.raises(ValueError, match="Unknown symbol"):
        stage_nonus_index_data.build_chunk_manifest("NAS100")


def test_decode_chunk_payload_round_trip_and_cutoff_filter() -> None:
    base_ms = stage_nonus_index_data.BASE_MS
    cutoff_ms = stage_nonus_index_data.IS_CUTOFF_MS

    synthetic_bars = [
        # Bar 0: baseline
        (base_ms + 0 * 900_000, 4100.25, 4105.75, 4098.50, 4103.00, 120.0),
        # Bar 1: consecutive (dt=1), positive open delta, zero volume
        (base_ms + 1 * 900_000, 4103.50, 4106.00, 4101.25, 4102.00, 0.0),
        # Bar 2: gap dt=40 (multi-digit base36), negative open delta, negative close-open delta
        (base_ms + 41 * 900_000, 4088.10, 4092.40, 4085.00, 4086.25, 45.0),
        # Bar 3: exactly at IS cutoff -> MUST be dropped!
        (cutoff_ms, 4200.00, 4205.00, 4195.00, 4202.00, 10.0),
        # Bar 4: after IS cutoff -> MUST be dropped!
        (cutoff_ms + 900_000, 4202.00, 4210.00, 4200.00, 4208.00, 15.0),
    ]
    payload, _, _ = _encode_bars(synthetic_bars, base_ms=base_ms, price_scale=100.0)

    df = stage_nonus_index_data.decode_chunk_payload(
        payload, base_ms=base_ms, price_scale=100.0
    )
    assert len(df) == 3
    assert int(df["ts_ms"].max()) < cutoff_ms
    for row_idx, expected in enumerate(synthetic_bars[:3]):
        ts_ms, o, h, lo, c, v = expected
        assert int(df["ts_ms"].iloc[row_idx]) == ts_ms
        assert df["open"].iloc[row_idx] == pytest.approx(o)
        assert df["high"].iloc[row_idx] == pytest.approx(h)
        assert df["low"].iloc[row_idx] == pytest.approx(lo)
        assert df["close"].iloc[row_idx] == pytest.approx(c)
        assert df["volume"].iloc[row_idx] == pytest.approx(v)


def test_decode_chunk_payload_rejects_invalid_ohlc() -> None:
    base_ms = stage_nonus_index_data.BASE_MS
    # Negative high-open delta -> invalid OHLC (high < open)
    bad_payload = "0,400000,-5,10,0,10"
    with pytest.raises(ValueError, match="OHLC"):
        stage_nonus_index_data.decode_chunk_payload(
            bad_payload, base_ms=base_ms, price_scale=100.0
        )


def test_assemble_from_step_files_reconstructs_custom_stats_logs_and_writes_parquet(
    tmp_path: Path,
) -> None:
    base_ms = stage_nonus_index_data.BASE_MS
    # Build enough bars so payload overflows customStats (95*250 = 23,750 chars) into logs!
    # Also include an overlapping bar between step 0 and step 1 to verify deduplication.
    bars_all: list[tuple[int, float, float, float, float, float]] = []
    for idx in range(1800):
        px = 30000.0 + (idx % 50) * 1.25
        bars_all.append(
            (base_ms + idx * 900_000, px, px + 5.5, px - 4.25, px + 2.0, float(idx % 7))
        )

    chunk0_bars = bars_all[:1750]
    chunk1_bars = bars_all[1745:]  # 5 overlapping bars with chunk0

    p0, c0, s0 = _encode_bars(chunk0_bars, base_ms=base_ms, price_scale=100.0)
    assert len(p0) > 95 * 250 + 1500  # Force customStats c00..c94 + multiple console.log lines!
    p1, c1, s1 = _encode_bars(chunk1_bars, base_ms=base_ms, price_scale=100.0)

    step0 = tmp_path / "step_0.json"
    step1 = tmp_path / "step_1.json"
    # Intentionally pass step1 before step0 to verify chronological assembly & dedup
    step0.write_text(json.dumps(_make_step_json(p0, c0, s0)), encoding="utf-8")
    step1.write_text(json.dumps(_make_step_json(p1, c1, s1)), encoding="utf-8")

    out_pq = tmp_path / "bars_15m_nikkei225.parquet"
    summary = stage_nonus_index_data.assemble_from_step_files(
        "NK225", [step1, step0], out_path=out_pq
    )
    assert out_pq.exists()
    assert summary["symbol"] == "NK225"
    assert summary["quality"]["rows"] == 1800
    assert summary["quality"]["monotonic"] is True
    assert summary["quality"]["duplicate_ts"] == 0
    assert summary["quality"]["invalid_ohlc"] == 0

    reloaded = pd.read_parquet(out_pq)
    assert len(reloaded) == 1800
    assert int(reloaded["ts_ms"].max()) < stage_nonus_index_data.IS_CUTOFF_MS
    assert reloaded["close"].iloc[0] == pytest.approx(30002.0)
    assert reloaded["close"].iloc[-1] == pytest.approx(bars_all[-1][4])


def test_assemble_from_step_files_rejects_warnings_errors_and_bad_checksums(
    tmp_path: Path,
) -> None:
    base_ms = stage_nonus_index_data.BASE_MS
    bars = [
        (base_ms, 4000.0, 4010.0, 3995.0, 4005.0, 10.0),
        (base_ms + 900_000, 4005.0, 4012.0, 4001.0, 4008.0, 0.0),
    ]
    payload, count, close_sum = _encode_bars(bars, base_ms=base_ms, price_scale=100.0)

    # 1. Non-empty warnings must be rejected
    warn_file = tmp_path / "warn.json"
    warn_file.write_text(
        json.dumps(_make_step_json(payload, count, close_sum, warnings=["truncated history"])),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="warnings"):
        stage_nonus_index_data.assemble_from_step_files("STOXX50", [warn_file])

    # 2. Non-null errorMessage / failed status must be rejected
    err_file = tmp_path / "err.json"
    err_file.write_text(
        json.dumps(
            _make_step_json(
                payload, count, close_sum, status="error", error_message="runtime failure"
            )
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="runtime failure"):
        stage_nonus_index_data.assemble_from_step_files("STOXX50", [err_file])

    # 3. Mismatched close_sum must be rejected
    bad_sum_file = tmp_path / "bad_sum.json"
    bad_sum_file.write_text(
        json.dumps(_make_step_json(payload, count, close_sum + 1)),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="close_sum"):
        stage_nonus_index_data.assemble_from_step_files("STOXX50", [bad_sum_file])

    # 4. Mismatched payload_len must be rejected
    bad_len_obj = _make_step_json(payload, count, close_sum)
    bad_len_obj["result"]["stats"]["customStats"]["payload_len"] = len(payload) + 5  # type: ignore[index]
    bad_len_file = tmp_path / "bad_len.json"
    bad_len_file.write_text(json.dumps(bad_len_obj), encoding="utf-8")
    with pytest.raises(ValueError, match="payload_len"):
        stage_nonus_index_data.assemble_from_step_files("STOXX50", [bad_len_file])


def test_make_exporter_ts_and_cli(tmp_path: Path) -> None:
    ts_code = stage_nonus_index_data.make_exporter_ts(
        price_scale=100, cutoff_ms=1704067200000, base_ms=1577750400000
    )
    assert "1704067200000" in ts_code
    assert "1577750400000" in ts_code
    assert "95 * 250" in ts_code
    assert "1500" in ts_code
    assert "* 100" in ts_code

    base_ms = stage_nonus_index_data.BASE_MS
    bars = [(base_ms, 7500.0, 7510.0, 7490.0, 7505.0, 20.0)]
    payload, count, close_sum = _encode_bars(bars, base_ms=base_ms, price_scale=100.0)
    step_file = tmp_path / "ftse_step.json"
    step_file.write_text(
        json.dumps(_make_step_json(payload, count, close_sum)), encoding="utf-8"
    )
    out_pq = tmp_path / "ftse_cli.parquet"

    proc = subprocess.run(
        [
            sys.executable,
            str(_SCRIPTS_DIR / "stage_nonus_index_data.py"),
            "--symbol",
            "FTSE100",
            "--step-files",
            str(step_file),
            "--out",
            str(out_pq),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(proc.stdout)
    assert res["symbol"] == "FTSE100"
    assert res["quality"]["rows"] == 1
    assert out_pq.exists()
