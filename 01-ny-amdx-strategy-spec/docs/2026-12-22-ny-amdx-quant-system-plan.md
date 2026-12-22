# NY AMDX + Quarterly Theory Quant System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended, or parallel Swarm workers where dependency stages allow) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and validate a dual-engine NAS100 NY AMDX + Quarterly Theory algorithmic trading & hedge-fund quant research system spanning StrategyTune (TypeScript tick-level cloud backtesting + timeline signals) and a local Python 3.11 institutional backtesting, prop-firm Monte Carlo, and validation suite.

**Architecture:** A single canonical strategy specification drives two mirrored deterministic state machines: a fast local Python 3.11 simulator (`projects/03-quant-backtester/`) for unlimited IS sweeps, walk-forward, DSR, parameter-plateau stability, and 10,000-run prop simulations; and a StrategyTune TypeScript strategy + timeline annotation suite (`projects/02-strategytune-algo/`) for real IC Markets & Pepperstone tick-level verification. Both engines are bound by a two-tier cross-engine parity test suite and an immutable experiment registry enforcing a hard lock on the `2025–2026` OOS holdout.

**Tech Stack:** Python 3.11.9 (isolated `.venv`: `numpy`, `pandas`, `scipy`, `pyarrow`, `plotly`, `pytest`, `requests`), StrategyTune TypeScript scripts (via `strategytune` MCP), JSONL/Parquet storage.

**Spec:** [2026-12-22-ny-amdx-quant-system-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/2026-12-22-ny-amdx-quant-system-design.md)

## Global Constraints
- **Workspace isolation:** All created files live under `c:\Users\Admin\Downloads\Project 1\projects\`. Never modify or commit to the parent `Project 1/.git` (`trade-journal`) repo; initialize and commit exclusively inside `projects/.git`.
- **Strategy exclusions (non-negotiable):** Zero Fibonacci / 0.705 OTE, zero extra indicators/oscillators, zero post-iFVG confirmation delays, zero 90-minute cycles outside NY, zero FVG-edge stop-losses, zero H4 FVGs, zero PWH/PWL.
- **Units & clock:** All distances in NAS100 index points (`1.0` pt = `10` broker `0.1`-ticks; baseline `max_sl_points = 50.0`, `min_sl_points = 5.0`, `sl_buffer_pts = 1.0`, `min_rr = 3.0`). Automatic US Eastern DST matching `Quarterly BPQO`; trading day rolls at `18:00 NY`; TDO at `00:00 NY`; active windows `NY_AM` (`07:30–12:00 NY`) and `NY_PM` (`13:30–15:30 NY`); hard flat at `16:00 NY`.
- **Mandatory gates & grading:** Rules 2, 4, and 5 are mandatory. `A+ (5/5)` = `1.0x` base risk; `B (4/5, missing TDO only)` = `0.5x` base risk; `C (<=3/5)` = No Trade. Sizing basis = fixed `startingBalance` `$` risk. Max 1 open position; max 2 trades/NY day. Separate metrics strictly by `A+` vs `B`, `NY_AM` vs `NY_PM`, and `Trade #1` vs `Trade #2`.
- **Data hygiene:** IS = `2020-01-01..2023-12-31`, WF = `2024-01-01..2024-12-31`, Locked OOS = `2025-01-01..2026-12-20` (hard-locked in code; Gate 3 parameter sweeps permanently forbidden on Locked OOS). Every run logged immutably to `experiment_registry.jsonl` with `run_type: "selection" | "diagnostic"`.
- **StrategyTune platform contracts:** Strategy scripts cannot declare signals/filters; `ctx.time` is Unix ms; `ctx.bars` uses method accessors (`ctx.bars.close(1)`), never indexing; every annotation filter must be set on the first update; single-timeframe runs aggregate H1/H4 causally; free-tier runs capped at ~1 year/run and 10 min/day compute.

## Review Focus
1. **Early-close US holidays / weekend data gaps (`16:00 NY` bar missing):** An open position must never stay open across a trading-day rollover when a `16:00 NY` bar is absent → pinned in Task 2 (`test_dst_transitions_2020_to_2026`) and Task 5 (`test_eod_flat_on_early_close_holiday_gap`).
2. **Intra-bar dual SL/TP hit on volatile `09:30 NY` bars:** Simulator must pessimistically resolve SL before TP when one bar spans both levels → pinned in Task 5 (`test_sl_first_pessimistic_tie_break`).
3. **Zero look-ahead on H1/H4 aggregation and fractal swings:** Forming H1/H4 candles and unconfirmed right-side fractal bars must never enter active pools → pinned in Task 2 (`test_causal_htf_aggregation_and_fractal_lag`).
4. **Partial-lot closes in StrategyTune `get_session_trades` JSON:** Multiple rows sharing `openingFillId` must aggregate into one round-trip `TradeRecord` instead of inflating trade counts → pinned in Task 3 (`test_strategytune_importer_groups_partial_lots_by_opening_fill_id`).
5. **Accidental Locked OOS (`2025–2026`) contamination during sweeps:** Both `data_splits.py` and `sensitivity.py` must raise `OOSLockError` if pointed at `2025–2026` without explicit single-shot authorization (and `sensitivity.py` must refuse `2025–2026` unconditionally) → pinned in Task 1 (`test_oos_lock_blocks_2025_2026_without_unlock_token`) and Task 6 (`test_sensitivity_grid_always_forbids_locked_oos`).

---

## Parallelism Map (For Swarm / Subagent Orchestration)

```text
Stage 1 (Foundation):    Task 1
                           │
Stage 2 (Core Modules):  ┌─┴─────────┬──────────────┐
                         ▼           ▼              ▼
                      Task 2      Task 3          Task 8 (StrategyTune TS Scripts)
                         │           │              │
Stage 3 (Engines):    ┌──┴────┐      │              │
                      ▼       ▼      │              │
                   Task 4   Task 5 ◄─┘              │
                      └──┬────┘                     │
Stage 4 (Quant Lab):  ┌──┴────┐                     │
                      ▼       ▼                     │
                   Task 6   Task 7                  │
                      └──┬────┴─────────────────────┘
Stage 5 (Parity):        ▼
                      Task 9 (Two-Tier Parity + Milestone 0 & 1)
                         │
Stage 6 (R&D Loop):      ▼
                      Task 10 (Milestone 2 IS Ablations → Milestone 3 WF/Broker Parity → OOS Gate)
```

---

### Task 1: Project Scaffolding, Isolated Git, Benchmark Exports & Config/Split Guards

**Files:**
- Create: `projects/.gitignore`
- Create: `projects/01-ny-amdx-strategy-spec/benchmarks/leonqt22_trades.json`
- Create: `projects/01-ny-amdx-strategy-spec/benchmarks/leonqt_trades.json`
- Create: `projects/02-strategytune-algo/indicators/quarterly_bpqo.as`
- Create: `projects/02-strategytune-algo/indicators/key_levels.as`
- Create: `projects/03-quant-backtester/pyproject.toml`
- Create: `projects/03-quant-backtester/quant_lab/__init__.py`
- Create: `projects/03-quant-backtester/quant_lab/config.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/__init__.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/data_splits.py`
- Test: `projects/03-quant-backtester/tests/test_config_and_splits.py`

**Interfaces:**
- Consumes: StrategyTune saved manual sessions (`LeonQT22`, `LeonQT`) and custom indicator code (`Quarterly BPQO`, `Key Levels`) already fetched in this session.
- Produces:
  - `StrategyConfig` (frozen dataclass with exact spec defaults: `timeframe_minutes=15`, `max_sl_points=50.0`, `min_sl_points=5.0`, `sl_buffer_pts=1.0`, `sl_cap_mode="fixed_pts"`, `sl_cap_pct=0.002`, `sl_cap_atr_mult=1.5`, `min_rr=3.0`, `base_risk_pct=0.5`, `b_setup_risk_mult=0.5`, `max_trades_per_day=2`, `reaction_lookback_bars=8`, `manipulation_fvg_lookback_bars=12`, `min_h1_fvg_pts=2.0`, `min_ltf_fvg_pts=1.0`, `h1_fvg_max_age=72`, `h1_swing_max_age=120`, `h4_swing_max_age=60`, `fractal_k=1`, `fvg_mitigation_mode="close_through"`, `liquidity_consumption_mode="24h"`, `trade_ny_am=True`, `trade_ny_pm=True`, `trade_b_setups=True`, `daily_loss_breaker_pct=3.0`, `management_mode="set_and_forget"`)
  - `CostConfig` (frozen dataclass: `spread_ny_am=1.5`, `spread_ny_open=2.5`, `spread_ny_pm=1.2`, `commission_rt_pts=0.5`, `slippage_per_side_pts=0.5`, `stress_multiplier=1.0`)
  - `PropConfig` (frozen dataclass: `starting_balance=100_000.0`, `daily_dd_pct=4.0`, `static_max_dd_pct=8.0`, `p1_target_pct=8.0`, `p2_target_pct=5.0`, `funded_trailing_dd_pct=6.0`, `funded_horizon_days=126`, `n_simulations=10_000`, `seed=42`)
  - `SplitName = Literal["IS", "WF", "OOS"]`, `OOSLockError(RuntimeError)`, `get_split_range(split: SplitName) -> tuple[str, str]`, `assert_range_allowed(start: str, end: str, *, allow_oos: bool = False, unlock_reason: str | None = None) -> SplitName`

- [ ] **Step 1: Initialize isolated `projects/.git`, `.venv`, benchmark exports, and `pyproject.toml`**
  Create `projects/.gitignore` (ignoring `.venv/`, `__pycache__/`, `*.parquet`, `.pytest_cache/`), export `leonqt22_trades.json`, `leonqt_trades.json`, `quarterly_bpqo.as`, and `key_levels.as` from the already-inspected StrategyTune records, initialize `git init` inside `projects/` (never touching parent `Project 1/.git`), create `projects/03-quant-backtester/.venv`, and install dependencies (`numpy`, `pandas`, `scipy`, `pyarrow`, `plotly`, `pytest`, `requests`) with editable install `pip install -e .`.

- [ ] **Step 2: Write the failing test `tests/test_config_and_splits.py`**
  ```python
  import pytest
  from quant_lab.config import StrategyConfig, CostConfig, PropConfig
  from quant_lab.validation.data_splits import (
      OOSLockError, get_split_range, assert_range_allowed
  )

  def test_default_configs_match_spec():
      s = StrategyConfig()
      assert s.max_sl_points == 50.0 and s.min_rr == 3.0 and s.max_trades_per_day == 2
      assert s.liquidity_consumption_mode == "24h" and s.fvg_mitigation_mode == "close_through"
      c = CostConfig()
      assert (c.spread_ny_am, c.spread_ny_open, c.spread_ny_pm) == (1.5, 2.5, 1.2)
      assert (c.commission_rt_pts, c.slippage_per_side_pts) == (0.5, 0.5)
      p = PropConfig()
      assert (p.daily_dd_pct, p.static_max_dd_pct, p.p1_target_pct, p.p2_target_pct) == (4.0, 8.0, 8.0, 5.0)

  def test_oos_lock_blocks_2025_2026_without_unlock_token():
      assert get_split_range("IS") == ("2020-01-01", "2023-12-31")
      assert get_split_range("WF") == ("2024-01-01", "2024-12-31")
      assert get_split_range("OOS") == ("2025-01-01", "2026-12-20")
      assert assert_range_allowed("2020-01-01", "2023-12-31") == "IS"
      assert assert_range_allowed("2024-01-01", "2024-12-31") == "WF"
      with pytest.raises(OOSLockError):
          assert_range_allowed("2025-01-01", "2025-06-30")
      with pytest.raises(OOSLockError):
          assert_range_allowed("2024-06-01", "2025-02-01")
      assert assert_range_allowed("2025-01-01", "2026-12-20", allow_oos=True, unlock_reason="final_approved_freeze") == "OOS"
  ```

- [ ] **Step 3: Run pytest to verify it fails**
  Run: `.venv\Scripts\pytest tests/test_config_and_splits.py -v`
  Expected: FAIL (`ModuleNotFoundError` for `quant_lab.config`).

- [ ] **Step 4: Implement `quant_lab/config.py` and `quant_lab/validation/data_splits.py`**
  Implement frozen dataclasses with exact defaults and `assert_range_allowed` raising `OOSLockError` whenever `end >= "2025-01-01"` unless `allow_oos=True` and non-empty `unlock_reason` is supplied.

- [ ] **Step 5: Verify tests pass and commit inside `projects/.git`**
  Run: `.venv\Scripts\pytest tests/test_config_and_splits.py -v`
  Expected: `2 passed`. Commit inside `projects/`.

---

### Task 2: NY DST Clock, Quarterly Sessions & Causal HTF Aggregator

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/engine/__init__.py`
- Create: `projects/03-quant-backtester/quant_lab/engine/sessions.py`
- Create: `projects/03-quant-backtester/quant_lab/engine/htf.py`
- Test: `projects/03-quant-backtester/tests/test_dst_and_htf.py`

**Interfaces:**
- Consumes: `StrategyConfig` from Task 1.
- Produces:
  - `get_us_eastern_offset(ts_sec: int) -> int` (exact calendar port of `Quarterly BPQO`: `-4` EDT / `-5` EST)
  - `SessionInfo` dataclass (`qt_day_id: int`, `ny_hour: int`, `ny_minute: int`, `quarter_90m: int`, `session_block: Literal["ASIA","LONDON","NY_Q1","NY_AM","NY_MIDDAY","NY_PM","AFTER_HOURS"]`, `is_eod_flat: bool`)
  - `SessionTracker.update(ts_ms: int, open_: float, high: float, low: float, close: float) -> SessionInfo` plus properties `tdo`, `pdh`, `pdl`, `asia_high`, `asia_low`, `london_high`, `london_low`, `ny_q1_high`, `ny_q1_low`, `ny_am_high`, `ny_am_low`, and `active_session_levels(for_ny_pm: bool) -> list[HTFLevel]`
  - `HTFLevel` dataclass (`level_id: str`, `kind: Literal["PDH","PDL","ASIA_H","ASIA_L","LONDON_H","LONDON_L","NY_Q1_H","NY_Q1_L","NY_AM_H","NY_AM_L","H1_SWING_H","H1_SWING_L","H4_SWING_H","H4_SWING_L","H1_FVG_BULL","H1_FVG_BEAR"]`, `side: Literal["HIGH","LOW","BULL_ZONE","BEAR_ZONE"]`, `low: float`, `high: float`, `created_ts_ms: int`, `age_bars: int`, `consumed: bool`, `mitigated: bool`)
  - `HTFAggregator(cfg: StrategyConfig)` with `update(ts_ms: int, open_: float, high: float, low: float, close: float) -> None`, `active_h1_fvgs() -> list[HTFLevel]`, `active_swings() -> list[HTFLevel]`, `atr14_h1() -> float | None`

- [ ] **Step 1: Write the failing test `tests/test_dst_and_htf.py`**
  ```python
  from datetime import datetime, timezone
  from quant_lab.config import StrategyConfig
  from quant_lab.engine.sessions import get_us_eastern_offset, SessionTracker
  from quant_lab.engine.htf import HTFAggregator

  def _ts(y, m, d, h, mi=0):
      return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp())

  def test_dst_transitions_2020_to_2026():
      # 2023 spring forward: Mar 12 07:00 UTC -> -4; fall back: Nov 5 06:00 UTC -> -5
      assert get_us_eastern_offset(_ts(2023, 3, 12, 6, 45)) == -5
      assert get_us_eastern_offset(_ts(2023, 3, 12, 7, 0)) == -4
      assert get_us_eastern_offset(_ts(2023, 11, 5, 5, 45)) == -4
      assert get_us_eastern_offset(_ts(2023, 11, 5, 6, 0)) == -5
      # 2026 spring forward: Mar 8 07:00 UTC -> -4
      assert get_us_eastern_offset(_ts(2026, 3, 8, 6, 45)) == -5
      assert get_us_eastern_offset(_ts(2026, 3, 8, 7, 0)) == -4

  def test_session_tracker_tdo_and_windows():
      tr = SessionTracker()
      # 2023-06-15 EDT (-4): 00:00 NY = 04:00 UTC, 07:30 NY = 11:30 UTC, 16:00 NY = 20:00 UTC
      info_tdo = tr.update(_ts(2023, 6, 15, 4, 0) * 1000, 15000.0, 15010.0, 14995.0, 15005.0)
      assert tr.tdo == 15000.0 and info_tdo.session_block == "LONDON"
      info_am = tr.update(_ts(2023, 6, 15, 11, 30) * 1000, 15005.0, 15020.0, 15000.0, 15015.0)
      assert info_am.session_block == "NY_AM" and not info_am.is_eod_flat
      info_flat = tr.update(_ts(2023, 6, 15, 20, 0) * 1000, 15015.0, 15020.0, 15010.0, 15012.0)
      assert info_flat.is_eod_flat

  def test_causal_htf_aggregation_and_fractal_lag():
      agg = HTFAggregator(StrategyConfig(fractal_k=1, min_h1_fvg_pts=2.0))
      # Feed 4 complete hours of M15 bars creating an H1 bullish FVG (H[0]=100, L[2]=105) and H1 swing high at hour 1 (high=120)
      # Verify: during hour 2 (forming), neither H1 FVG nor swing at hour 1 is visible yet.
      # Only once the first bar of hour 3 arrives (closing hour 2) do both enter active pools.
      base = _ts(2023, 6, 15, 4, 0) * 1000
      h1_specs = [
          (95, 100, 94, 99),    # H0
          (100, 120, 100, 118), # H1 (middle impulse, swing high candidate)
          (118, 119, 105, 110), # H2 (completes bullish FVG [100, 105] & confirms H1 swing high once closed)
          (110, 112, 108, 111), # H3 open triggers H2 close
      ]
      for hi, (o, h, l, c) in enumerate(h1_specs):
          for q in range(4):
              agg.update(base + (hi * 4 + q) * 900_000, o, h, l, c)
              if hi == 2:
                  assert len(agg.active_h1_fvgs()) == 0
                  assert len(agg.active_swings()) == 0
      assert any(f.kind == "H1_FVG_BULL" and f.low == 100.0 and f.high == 105.0 for f in agg.active_h1_fvgs())
      assert any(s.kind == "H1_SWING_H" and s.high == 120.0 for s in agg.active_swings())
  ```

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_dst_and_htf.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `sessions.py` and `htf.py`**
  Port exact integer calendar `get_us_eastern_offset` from `Quarterly BPQO`; track `18:00 NY` trading day, completed `PDH/PDL`, `Asia/London/NY_Q1/NY_AM` highs/lows, and `TDO`; aggregate H1 (`HH:00`) and H4 (`18:00 NY`-aligned 4h) bars strictly on next-bucket rollover; enforce `h1_fvg_max_age=72`, `h1_swing_max_age=120`, `h4_swing_max_age=60`, `close_through` vs `ce_50` mitigation, and strictly causal `k`-bar fractal confirmation.

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_dst_and_htf.py -v`
  Expected: `3 passed`. Commit inside `projects/`.

---

### Task 3: Market Data Loader (Dukascopy + CSV/Parquet) & StrategyTune Trade Importer

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/strategies/__init__.py`
- Create: `projects/03-quant-backtester/quant_lab/strategies/base.py`
- Create: `projects/03-quant-backtester/quant_lab/engine/data_loader.py`
- Create: `projects/03-quant-backtester/quant_lab/engine/strategytune_importer.py`
- Test: `projects/03-quant-backtester/tests/test_data_and_importer.py`

**Interfaces:**
- Consumes: `projects/01-ny-amdx-strategy-spec/benchmarks/leonqt22_trades.json` from Task 1.
- Produces:
  - `base.py`: `Bar`, `SignalEvent`, `SkippedEvent`, `TradeRecord` (unified schema used by local simulator, StrategyTune importer, metrics, prop simulator, regimes, parity, and tear sheets), `StrategyProtocol`
  - `data_loader.py`: `load_csv_bars(path: Path) -> pd.DataFrame`, `resample_bars(df: pd.DataFrame, interval_min: int) -> pd.DataFrame`, `download_dukascopy_bars(start: str, end: str, cache_dir: Path, symbol: str = "USATECHIDXUSD") -> pd.DataFrame`, `load_or_build_parquet(interval_min: int, data_dir: Path) -> pd.DataFrame`, `validate_bar_quality(df: pd.DataFrame) -> dict`
  - `strategytune_importer.py`: `import_strategytune_trades(json_path: Path, starting_balance: float, risk_pct_per_1r: float | None = None) -> list[TradeRecord]`, `load_chart_data_fixture(json_path: Path) -> pd.DataFrame`

- [ ] **Step 1: Write the failing test `tests/test_data_and_importer.py`**
  ```python
  import json
  from pathlib import Path
  from quant_lab.engine.data_loader import load_csv_bars, resample_bars, validate_bar_quality
  from quant_lab.engine.strategytune_importer import import_strategytune_trades

  def test_strategytune_importer_groups_partial_lots_by_opening_fill_id(tmp_path: Path):
      sample = {
          "recordId": "rec1", "ticker": "Nasdaq 100", "currency": "USD",
          "trades": [
              {"status": "Closed", "side": "Long", "quantity": 2.0, "openingFillId": 10, "closingFillId": 11,
               "openTimestamp": 1765980000000, "closeTimestamp": 1765981000000,
               "openPrice": 25000.0, "closePrice": 25050.0, "pnl": 100.0,
               "stopLossAtEntry": 24975.0, "takeProfitAtEntry": 25100.0,
               "stopLossAtClose": 24975.0, "takeProfitAtClose": 25100.0, "exitReason": "market"},
              {"status": "Closed", "side": "Long", "quantity": 2.0, "openingFillId": 10, "closingFillId": 12,
               "openTimestamp": 1765980000000, "closeTimestamp": 1765982000000,
               "openPrice": 25000.0, "closePrice": 25100.0, "pnl": 200.0,
               "stopLossAtEntry": 24975.0, "takeProfitAtEntry": 25100.0,
               "stopLossAtClose": 24975.0, "takeProfitAtClose": 25100.0, "exitReason": "stop-loss/take-profit"},
          ]
      }
      p = tmp_path / "partial.json"
      p.write_text(json.dumps(sample))
      trades = import_strategytune_trades(p, starting_balance=10_000.0)
      assert len(trades) == 1
      assert trades[0].pnl_usd == 300.0 and trades[0].sl_points == 25.0 and abs(trades[0].realized_r - 3.0) < 1e-6

  def test_imports_real_leonqt22_benchmark():
      p = Path(__file__).resolve().parents[2] / "01-ny-amdx-strategy-spec" / "benchmarks" / "leonqt22_trades.json"
      trades = import_strategytune_trades(p, starting_balance=10_000.0)
      assert len(trades) == 36
      assert abs(sum(t.pnl_usd for t in trades) - 4151.65) < 1.0

  def test_csv_load_resample_and_quality(tmp_path: Path):
      csv = tmp_path / "m5.csv"
      csv.write_text("timestamp,open,high,low,close,volume\n"
                     "2023-06-15T13:30:00Z,15000,15010,14995,15005,10\n"
                     "2023-06-15T13:35:00Z,15005,15020,15000,15015,12\n"
                     "2023-06-15T13:40:00Z,15015,15018,15010,15012,8\n")
      df5 = load_csv_bars(csv)
      df15 = resample_bars(df5, 15)
      assert len(df15) == 1 and df15.iloc[0]["high"] == 15020.0 and df15.iloc[0]["close"] == 15012.0
      q = validate_bar_quality(df15)
      assert q["monotonic"] is True and q["nan_rows"] == 0
  ```

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_data_and_importer.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `base.py`, `data_loader.py`, and `strategytune_importer.py`**
  Implement unified `TradeRecord` schema, generic MT5/TradingView/ISO CSV loader, Dukascopy `.bi5` LZMA tick/M1 downloader with automatic Parquet caching & graceful offline/fallback errors, UTC right-closed resampling, and `openingFillId`-grouped StrategyTune trade ingestion (deriving `sl_points`, `target_rr`, `realized_r`, `session_block`, `trade_num_in_day`).

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_data_and_importer.py -v`
  Expected: `3 passed`. Commit inside `projects/`.

---

### Task 4: Canonical NY AMDX Strategy State Machine (`ny_amdx.py`)

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/strategies/ny_amdx.py`
- Test: `projects/03-quant-backtester/tests/test_ny_amdx_strategy.py`

**Interfaces:**
- Consumes: `StrategyConfig` (Task 1), `SessionTracker` & `HTFAggregator` (Task 2), `Bar`, `SignalEvent`, `SkippedEvent` (Task 3).
- Produces:
  - `NyAmdxStrategy(cfg: StrategyConfig)` with `on_bar(bar: Bar, expected_spread_pts: float) -> SignalEvent | SkippedEvent | None` and diagnostic counters `stats() -> dict[str, int]` (`aplus_signals`, `b_signals`, `skipped_sl_too_wide`, `skipped_rr_below_3`, `skipped_no_target`, `skipped_daily_cap`).

- [ ] **Step 1: Write the failing test `tests/test_ny_amdx_strategy.py`**
  Write targeted synthetic bar-sequence tests asserting every spec transition:
  - `test_aplus_long_setup_fires_on_innermost_ifvg_and_anchors_sl_to_earliest_reaction_wick` (bullish PDL sweep → bearish M15 FVG during manipulation leg → clean body close above FVG while below TDO → emits `grade="A+"`, `risk_mult=1.0`, `sl_price = leg_low - 1.0`, `tp_price = nearest_htf_level >= 3R`, consumes leg).
  - `test_b_setup_missing_tdo_gets_half_risk_and_c_setup_rejected` (entry above TDO on Long → `grade="B"`, `risk_mult=0.5`; missing Rule 2 reaction → `None`).
  - `test_sl_over_50_pts_skips_and_consumes_leg` (manipulation wick 55 pts away → returns `SkippedEvent(reason="SL_TOO_WIDE")` and subsequent bar cannot re-trigger same leg).
  - `test_concurrent_opposite_whipsaw_first_clean_ifvg_wins` (both PDH and PDL swept within 2 bars → Long and Short states both active; whichever prints clean iFVG first emits signal and clears opposite state).
  - `test_liquidity_consumption_24h_vs_ny_only` (London sweeps Asia Low before `07:30 NY`: under `"24h"` Asia Low is unavailable at `08:00 NY`; under `"ny_only"` it still triggers Rule 2).
  - `test_spread_adjusted_entry_gate_rejects_borderline_sl_or_rr` (Long with bid close 49.5 pts above SL passes at `spread=0` but fails `>50.0` pts when `spread=2.5` shifts ask by `+1.25`).

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_ny_amdx_strategy.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `quant_lab/strategies/ny_amdx.py`**
  Implement exact deterministic state machine matching Spec Section 5.3: concurrent `LongLegState` / `ShortLegState`, earliest-reaction SL wick anchor, freshness timer reset on deeper same-direction sweep, `24h` vs `ny_only` consumption, innermost opposing LTF FVG inversion (body close strictly beyond far edge; wicked FVG stays valid), leg consumption on fill OR skip, spread-adjusted expected entry price gate (`close + spread/2` Long / `close - spread/2` Short), fixed / `%`-of-price / `ATR` SL cap modes, nearest opposing unmitigated HTF target with `>= min_rr`, and `A+` / `B` grading.

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_ny_amdx_strategy.py -v`
  Expected: `6 passed`. Commit inside `projects/`.

---

### Task 5: Causal Event Simulator & Point-Denominated Cost Model

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/engine/cost_model.py`
- Create: `projects/03-quant-backtester/quant_lab/engine/simulator.py`
- Test: `projects/03-quant-backtester/tests/test_simulator_and_costs.py`

**Interfaces:**
- Consumes: `StrategyConfig`, `CostConfig`, `PropConfig` (Task 1), `SessionInfo` (Task 2), `Bar`, `SignalEvent`, `TradeRecord` (Task 3), `NyAmdxStrategy` (Task 4).
- Produces:
  - `CostModel(cfg: CostConfig)`: `spread_at(ny_hour: int, ny_minute: int) -> float`, `entry_cost_pts(ny_hour: int, ny_minute: int) -> float`, `exit_cost_pts(exit_reason: Literal["SL","TP","EOD_FLAT"]) -> float`, `apply_cost_overlay_to_trades(trades: list[TradeRecord], include_spread: bool = False) -> list[TradeRecord]`
  - `BacktestResult` dataclass (`trades: list[TradeRecord]`, `skipped: list[SkippedEvent]`, `daily_returns: pd.Series`, `equity_curve: pd.Series`, `stats: dict`)
  - `BacktestSimulator(strategy_cfg: StrategyConfig, cost_cfg: CostConfig, starting_balance: float = 100_000.0)`: `run(bars: pd.DataFrame) -> BacktestResult`

- [ ] **Step 1: Write the failing test `tests/test_simulator_and_costs.py`**
  ```python
  def test_cost_model_tiers_and_2x_stress():
      # 09:30 NY -> 2.5 pts spread; 10:00 NY -> 1.5 pts; 14:00 NY -> 1.2 pts
      # SL exit incurs 0.5 slippage + 0.5 RT comm; TP limit exit incurs 0.0 exit slippage + 0.5 RT comm
      # stress_multiplier=2.0 doubles spread, commission, and slippage

  def test_sl_first_pessimistic_tie_break():
      # Open Long at 15000, SL=14970, TP=15090. Next bar has low=14965 AND high=15100.
      # Assert exit_reason == "SL" (never optimistic TP) and realized_r <= -1.0.

  def test_eod_flat_on_early_close_holiday_gap():
      # Open Long at 10:00 NY; data ends at 12:45 NY (holiday early close) and next bar is next day 00:00 NY.
      # Assert position is flattened at 12:45 NY close (not carried across gap into next day).

  def test_fixed_starting_balance_sizing_and_daily_breaker():
      # Starting balance $100,000, base_risk_pct=1.0% ($1,000/1R). After winning +$3,000, next A+ loss is still -$1,000 (not -$1,030).
      # When daily realized loss reaches -3.0%, subsequent signal same day is blocked without closing open trades prematurely.
  ```

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_simulator_and_costs.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `cost_model.py` and `simulator.py`**
  Implement exact point-denominated costs, bar-by-bar execution (signal on closed bar `i` enters at bar `i+1` open adjusted for half-spread + entry slippage), SL-first tie-breaking, `16:00 NY` flat + day-rollover gap protection, fixed `starting_balance` dollar sizing, `-3.0%` daily realized new-entry breaker, optional Phase-2 `be_1r` / `be_1_5r` / `partial_2r_be` management modes, `mae_pts` / `mfe_pts`, and daily return series across all NY trading days in the input span.

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_simulator_and_costs.py -v`
  Expected: `4 passed`. Commit inside `projects/`.

---

### Task 6: Quant Validation Suite (Registry, Metrics/DSR, Walk-Forward, Sensitivity, Regimes)

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/validation/registry.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/metrics.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/walk_forward.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/sensitivity.py`
- Create: `projects/03-quant-backtester/quant_lab/validation/regimes.py`
- Test: `projects/03-quant-backtester/tests/test_validation_suite.py`

**Interfaces:**
- Consumes: `StrategyConfig`, `CostConfig`, `assert_range_allowed`, `OOSLockError` (Task 1), `TradeRecord` (Task 3), `BacktestSimulator`, `BacktestResult` (Task 5).
- Produces:
  - `ExperimentRegistry(path: Path)`: `log_run(run_type: Literal["selection","diagnostic"], split: SplitName, params: dict, metrics: dict, tag: str) -> str`, `selection_trial_count() -> int`, `load_all() -> list[dict]`
  - `compute_metrics(trades: list[TradeRecord], daily_returns: pd.Series, selection_trials: int = 1) -> dict` (includes `profit_factor`, `expectancy_r`, `win_rate`, `sharpe_annual`, `sortino_annual`, `max_dd_pct`, `calmar`, `ulcer_index`, `deflated_sharpe_ratio`, plus separate `aplus_*` and `b_*` blocks)
  - `deflated_sharpe_ratio(daily_returns: np.ndarray, n_trials: int, sr_benchmark: float = 0.0) -> float` (Bailey & López de Prado 2014 exact formula using skewness & kurtosis over all NY trading days)
  - `run_quarterly_walk_forward(bars: pd.DataFrame, strategy_cfg: StrategyConfig, cost_cfg: CostConfig, year: int = 2024) -> dict` and `run_rolling_refit_audit(bars: pd.DataFrame, candidate_configs: list[StrategyConfig], cost_cfg: CostConfig) -> dict` (returns `wfe`)
  - `run_sensitivity_grid(bars: pd.DataFrame, base_cfg: StrategyConfig, cost_cfg: CostConfig, start: str, end: str, param_axes: dict[str, list]) -> dict` (returns `plateau_pass_rate`, `grid_df`; unconditionally raises `OOSLockError` if `end >= "2025-01-01"`)
  - `compute_regime_attribution(trades: list[TradeRecord], bars: pd.DataFrame | None = None) -> dict` (tables by `year`, `atr_tercile`, `h4_regime`, `session_block`, `day_of_week`, `grade`, `trade_num_in_day`, plus `max_year_r_share` and `passes_g7`)

- [ ] **Step 1: Write the failing test `tests/test_validation_suite.py`**
  ```python
  def test_registry_separates_selection_and_diagnostic_trial_counts(tmp_path):
      # Log 3 "selection" runs and 5 "diagnostic" runs -> selection_trial_count() == 3, len(load_all()) == 8

  def test_deflated_sharpe_penalizes_high_trial_count():
      # Same positive daily return series: dsr(n_trials=1) > dsr(n_trials=50) > dsr(n_trials=500);
      # strongly positive consistent series gives DSR >= 0.95 at n_trials=5; zero-mean noise gives DSR < 0.60

  def test_sensitivity_grid_always_forbids_locked_oos():
      # Calling run_sensitivity_grid with end="2025-06-01" raises OOSLockError unconditionally

  def test_regime_attribution_flags_single_year_concentration():
      # Synthetic trades with 75% of R in 2022 -> max_year_r_share == 0.75, passes_g7 is False;
      # evenly split across 3 years -> max_year_r_share <= 0.40, passes_g7 is True
  ```

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_validation_suite.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `registry.py`, `metrics.py`, `walk_forward.py`, `sensitivity.py`, and `regimes.py`**
  Implement Bailey & López de Prado (2014) DSR with exact expected max Sharpe approximation `SR_0 = sqrt(V[SR]) * ((1 - gamma) * Phi^-1(1 - 1/N) + gamma * Phi^-1(1 - 1/(N*e)))` and variance of Sharpe adjusted for skewness and excess kurtosis; enforce unconditional `OOSLockError` in `sensitivity.py`; separate `A+` vs `B` and `NY_AM` vs `NY_PM` in all outputs.

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_validation_suite.py -v`
  Expected: `4 passed`. Commit inside `projects/`.

---

### Task 7: 10,000-Run Prop-Firm Monte Carlo Simulator, Tear Sheet & CLI

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/validation/prop_simulator.py`
- Create: `projects/03-quant-backtester/quant_lab/reports/__init__.py`
- Create: `projects/03-quant-backtester/quant_lab/reports/tearsheet.py`
- Create: `projects/03-quant-backtester/quant_lab/cli.py`
- Test: `projects/03-quant-backtester/tests/test_prop_and_tearsheet.py`

**Interfaces:**
- Consumes: `PropConfig` (Task 1), `TradeRecord` (Task 3), `compute_metrics`, `compute_regime_attribution` (Task 6).
- Produces:
  - `PropSimSummary` dataclass (`risk_pct`, `p1_pass_rate`, `p2_pass_rate`, `combined_pass_rate`, `blowup_rate`, `pass_rate_60d`, `median_days_to_pass`, `funded_trailing_blowup_rate`, `funded_median_return_pct`, `passes_g4`)
  - `PropSimulator(cfg: PropConfig)`: `simulate_from_trades(trades: list[TradeRecord], risk_pcts: tuple[float,...] = (0.25, 0.5, 1.0), cost_jitter_r: float = 0.05) -> list[PropSimSummary]`
  - `evaluate_promotion_gates(split: SplitName, metrics: dict, prop_best: PropSimSummary, stress2x_pf: float, plateau_pass_rate: float | None = None, broker_parity: dict | None = None, regimes: dict | None = None) -> dict[str, dict]`
  - `generate_tearsheet(title: str, out_dir: Path, trades: list[TradeRecord], metrics: dict, prop_summaries: list[PropSimSummary], regimes: dict, gates: dict, plateau_df: pd.DataFrame | None = None) -> tuple[Path, Path]` (returns `(html_path, md_path)`)

- [ ] **Step 1: Write the failing test `tests/test_prop_and_tearsheet.py`**
  ```python
  def test_prop_simulator_intraday_daily_dd_and_trailing_lock():
      # Verify FTMO intraday 4% daily DD triggers blowup on max(SOD_bal, SOD_eq)
      # Verify 6% EOD trailing DD floor locks permanently at starting_balance once EOD equity hits +6%
      # Verify high-expectancy trades (+3.2R wins at 45% WR, 0.5% risk) achieve combined_pass_rate >= 0.85 and blowup_rate <= 0.15
      # Verify negative-expectancy trades achieve blowup_rate > 0.90

  def test_prop_simulator_on_real_leonqt22_and_tearsheet_generation(tmp_path):
      # Run PropSimulator on real leonqt22_trades.json across (0.25%, 0.5%, 1.0%, 2.0%)
      # Assert 2.0% risk has materially higher blowup rate than 0.5% risk
      # Generate HTML + Markdown tear sheet -> assert both files exist and contain Gate G1-G7 scorecard
  ```

- [ ] **Step 2: Run pytest to verify failure**
  Run: `.venv\Scripts\pytest tests/test_prop_and_tearsheet.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `prop_simulator.py`, `tearsheet.py`, and `cli.py`**
  Implement vectorized NumPy 10,000-path block-day bootstrap (sampling full trading days with intra-day trade sequences preserved so same-day multi-trade drawdown clusters are captured accurately, plus cost jitter), exact FTMO `max(SOD_bal, SOD_eq)` intraday `4%` daily DD, unlimited-time P1 (`8%`) + P2 (`5%`) with `8%` static DD (tracking `60d` pass rate and median calendar trading days to pass), 126-day funded `6%` EOD trailing DD locking at starting balance after `+6%`, per-split G1–G7 scorecard evaluator, and standalone interactive Plotly HTML + Markdown tear-sheet generator.

- [ ] **Step 4: Run pytest to verify pass and commit**
  Run: `.venv\Scripts\pytest tests/test_prop_and_tearsheet.py -v`
  Expected: `2 passed`. Commit inside `projects/`.

---

### Task 8: StrategyTune Timeline Annotation Script & Strategy Script (TypeScript)

**Files:**
- Create: `projects/02-strategytune-algo/signals-filters/ny_amdx_signals/metadata.json`
- Create: `projects/02-strategytune-algo/signals-filters/ny_amdx_signals/index.ts`
- Create: `projects/02-strategytune-algo/strategies/ny_amdx_strategy/metadata.json`
- Create: `projects/02-strategytune-algo/strategies/ny_amdx_strategy/index.ts`

**Interfaces:**
- Consumes: Canonical Spec Section 5 (`StrategyConfig` defaults & exact transitions) and StrategyTune `writing-signals-filters` / `writing-strategies` contracts.
- Produces:
  - Saved & compiled StrategyTune annotation script `"NY AMDX Signals"` (`filters`: `inNyAm`, `inNyPm`; `signals`: `htfReactionBull`, `htfReactionBear`, `ifvgLongAPlus`, `ifvgLongB`, `ifvgShortAPlus`, `ifvgShortB`)
  - Saved & compiled StrategyTune strategy script `"NY AMDX Strategy"` (`strategy: {}`, full configurable `inputs` mirroring `StrategyConfig`, fixed starting-balance sizing `risk: { percent, basis: "startingBalance" }`, `16:00 NY` flat timer/check, `-3.0%` daily realized new-entry breaker, `ctx.stats.custom` summary counters: `aplus_trades`, `aplus_wins`, `b_trades`, `b_wins`, `ny_am_trades`, `ny_pm_trades`, `skipped_sl`, `skipped_rr`, `skipped_target`, `skipped_daily_cap`)

- [ ] **Step 1: Author `ny_amdx_signals` metadata + TypeScript class and compile on StrategyTune**
  Write local files, call `strategytune:save_script` (creating `"NY AMDX Signals"`), verify `valid: true` with zero diagnostics, and check `get_script(types: true)` if any API typing needs adjustment. Ensure both filters (`inNyAm`, `inNyPm`) are set on the first update (StrategyTune first-update rule) and timers handle weekend/holiday gaps.

- [ ] **Step 2: Author `ny_amdx_strategy` metadata + TypeScript class and compile on StrategyTune**
  Mirror the exact canonical NY AMDX state machine from Spec Section 5 (same `getUsEasternOffset`, causal H1/H4 aggregator, HTF pools & max ages, concurrent Long/Short states, earliest-reaction SL wick anchor, innermost opposing iFVG close, spread-adjusted `ctx.ask`/`ctx.bid` gate check, leg consumption on fill OR skip, `16:00 NY` hard flat, fixed `startingBalance` risk sizing). Call `strategytune:save_script`, verify `valid: true` with zero diagnostics.

- [ ] **Step 3: Smoke-test `"NY AMDX Strategy"` on a short 1-month IC Markets window (`save_session: false`)**
  Run `strategytune:run_backtest` on `Nasdaq 100` (`icmarkets`, `interval: 15`, `2023-06-01` to `2023-06-30`, `starting_balance: 100000`, `save_session: false`, `wait_seconds: 30`).
  Expected: Clean completion with zero `warnings`, populated `ctx.stats.custom` counters, and realistic SL/TP fills. Record `computeMs` to budget remaining daily compute.

- [ ] **Step 4: Commit local TS/metadata files inside `projects/.git`**

---

### Task 9: Two-Tier Cross-Engine Parity Suite, Empirical Spread Calibration & Milestone 0–1 Baselines

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/validation/parity.py`
- Create: `projects/03-quant-backtester/tests/test_strategytune_parity.py`
- Create: `projects/02-strategytune-algo/runs/icmarkets_m15_parity_fixture.json`
- Create: `projects/02-strategytune-algo/runs/st_v1_2023_icmarkets_trades.json`
- Create: `projects/01-ny-amdx-strategy-spec/docs/experiment-log.md`

**Interfaces:**
- Consumes: `data_loader.py`, `strategytune_importer.py` (Task 3), `NyAmdxStrategy` (Task 4), `BacktestSimulator`, `CostModel` (Task 5), `PropSimulator`, `generate_tearsheet` (Task 7), compiled `"NY AMDX Strategy"` (Task 8).
- Produces:
  - `check_tier1_logic_parity(py_signals: list[SignalEvent], st_trades: list[TradeRecord], tol_pts: float = 0.2) -> dict` (asserts 100% signal timestamp/direction/grade match & SL/TP within `<= 0.2` pts)
  - `check_tier2_live_feed_parity(py_trades: list[TradeRecord], st_trades: list[TradeRecord]) -> dict` (asserts trade count within `±15%`, A+/B grade mix within `±10%`, PF within `±0.25`)
  - Calibrated empirical NY spread metrics from IC Markets ticks via `strategytune:run_code`
  - Milestone 0 Tear Sheet (`LeonQT22` & `LeonQT`) + Milestone 1 `v1.0` Baseline Tear Sheet (`2020–2023` Python IS + `2023` StrategyTune IC Markets tick parity)

- [ ] **Step 1: Measure empirical IC Markets NY spreads & export Tier-1 parity fixture**
  Run a fast `strategytune:run_code` over 1 month (`2023-06-01` to `2023-06-30`, `interval: 15`) on `Nasdaq 100` (`icmarkets`) that logs median/p90 spreads for NY AM, `09:25–09:45` NY Open, and NY PM into `ctx.stats.custom`, plus pull the ~500-bar OHLC fixture (`get_chart_data` or compact `run_code` dump) saved to `icmarkets_m15_parity_fixture.json`. Update `CostConfig` defaults if empirical spreads differ materially from `1.5 / 2.5 / 1.2`.

- [ ] **Step 2: Write the failing test `tests/test_strategytune_parity.py` and implement `parity.py`**
  Test Tier-1 exact logic parity (`100%` match, `<= 0.2` pt SL/TP diff) on the `2023-06` StrategyTune fixture vs `ny_amdx.py` (with `spread=0` logic mode vs StrategyTune `slBufferPts`), plus Tier-2 feed parity verifier on `2023` full year.

- [ ] **Step 3: Download/cache `2020–2024` NAS100 M1/M5/M15 history (Dukascopy `USATECHIDXUSD`) & run Milestone 0 + Milestone 1**
  - Run Milestone 0 on `leonqt22_trades.json` & `leonqt_trades.json` → generate `reports/milestone0_manual_benchmark.html`.
  - Run `"NY AMDX Strategy"` `v1.0` on StrategyTune `2023` (`icmarkets`, `save_session: true`), export trades via `get_session_trades` → `st_v1_2023_icmarkets_trades.json`.
  - Run `pytest tests/test_strategytune_parity.py -v` and fix any logic divergence until Tier-1 hits 100% match!
  - Run `v1.0` baseline across IS `2020–2023` in Python, log into `experiment_registry.jsonl` (`run_type="selection"`), and record findings in `experiment-log.md`.

- [ ] **Step 4: Run full test suite (`pytest -v`) and commit inside `projects/.git`**
  Expected: All unit & parity tests PASS.

---

### Task 10: Controlled Scientific R&D Loop (Milestones 2 → 3 → Gated Milestone 4)

**Files:**
- Create: `projects/03-quant-backtester/scripts/run_rd_suite.py`
- Modify: `projects/01-ny-amdx-strategy-spec/docs/experiment-log.md`
- Output: `projects/03-quant-backtester/reports/milestone2_rd_summary.html` & `milestone3_wf_validation.html`

**Interfaces:**
- Consumes: All modules from Tasks 1–9.
- Produces: Complete controlled ablation evidence for **H1–H5** on IS `2020–2023`, frozen candidate selection, **Milestone 3** Walk-Forward (`2024`) + IS `±20%` parameter-plateau + 2× cost stress + StrategyTune **IC Markets vs. Pepperstone `2024` multi-broker parity**, and a formal **OOS Unlock Readiness Brief** (stopping before touching Locked OOS `2025–2026` until user explicitly approves!).

- [ ] **Step 1: Execute Milestone 2 controlled hypotheses strictly on IS (`2020–2023`)**
  Test one variable at a time (every selection trial logged in `experiment_registry.jsonl`):
  - **H1:** `M15` vs. `M5` Rule 4 entry trigger
  - **H2:** SL cap (`30 / 40 / 50 / 60` fixed pts vs. `0.15% / 0.20% / 0.25%` of price vs. `1.2× / 1.5× / 2.0×` H1 ATR)
  - **H3:** Session & grade attribution (`NY_AM` only vs `NY_AM + NY_PM`, `A+` only vs `A+ & B`, `max 1` vs `max 2` trades/day)
  - **H4:** Liquidity & FVG mechanics (`24h` vs `ny_only` consumption, `k=1` 3-bar vs `k=2` 5-bar fractals, `close_through` vs `ce_50`)
  - **H5:** Trade management (`set_and_forget` vs `be_1r` vs `be_1_5r` vs `partial_2r_be`)
  *(Never add excluded tools — zero Fib/OTE, zero extra indicators, zero FVG-edge stops.)*

- [ ] **Step 2: Freeze top 1–2 IS candidates and run Milestone 3 (WF `2024` + Plateau + Broker Parity)**
  - Run `run_sensitivity_grid` (`±20%`, `run_type="diagnostic"`) on IS `2020–2023` → verify Gate 3 (`≥ 75%` cells profitable with `PF ≥ 1.20`).
  - Run `run_quarterly_walk_forward` on `2024` + `run_rolling_refit_audit` (`2020–2024`) → verify Gates 1, 2 (`DSR ≥ 0.95`), 4 (Prop MC), 5 (2× stress), and 7 (Regimes).
  - Sync frozen candidate parameters to `"NY AMDX Strategy"` on StrategyTune and run `2024` on **both `icmarkets` and `pepperstone`** (`save_session: true`) → export fills, run Python Prop MC & cost overlay, verify Gate 6 (Broker Parity `±10%` trades, both `PF ≥ 1.30`).

- [ ] **Step 3: Generate Milestone 3 Tear Sheet & pause at Locked OOS (`2025–2026`) Gate**
  Present complete empirical evidence (whether a candidate passed all Milestone 3 gates or which rules failed and why) and request explicit user sign-off before unlocking `2025–2026` for the single-shot Milestone 4 final holdout test.
