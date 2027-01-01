# Non-US Cash-Open Expansion `v4` (`STOXX50` + `NK225` + `FTSE100`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage `< 2024-01-01` IC Markets M15 data for `Euro Stoxx 50`, `Nikkei 225`, and `FTSE 100`, add backward-compatible exchange-local clock/cost/simulation hooks to `quant_lab`, implement `NonUsCashOpenStrategy`, and run the pre-registered `N_v4 = 12` Stage 1 Python IS screen (`2020–2023`) with strict Cross-Market Rule 0 gating.

**Architecture:** Clean layered extension of `quant_lab` — a pure-integer `local_sessions.py` module drives `STOXX50` (`CET/CEST`), `FTSE100` (`GMT/BST`), and `NK225` (`JST`, no DST) clocks, causal `Wilder ATR(14)`, `LDO`, `PDC`, and curated LSE half-days. Optional `local_clock_fn` / `eod_flat_fn` / `spread_fn` hooks in `CostModel`, `BacktestSimulator`, and `baseline_lift.py` default to `None` so all `150` existing tests stay unchanged. `run_nonus_cash_open_v4.py` executes the exact `12`-trial matrix into isolated `experiment_registry_v4.jsonl`, evaluates Cross-Market Rule 0 (`>= 2/3` markets same config), `CPCV PBO`, and basket drift-matched baseline lift, and halts cleanly before Stage 2/3 if `0/12` pass.

**Tech Stack:** Python 3.11 (`03-quant-backtester/.venv`), `pandas`, `numpy`, `pytest`, StrategyTune MCP `run_code` (read-only M15 data staging + spread probe, zero saved strategies in Stage 0–1).

**Spec:** [2027-01-01-nonus-cash-open-v4-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2027-01-01-nonus-cash-open-v4-design.md)

## Global Constraints

- **Git boundary:** Strictly inside `projects/.git`. Never touch `c:\Users\Admin\Downloads\Project 1\.git`.
- **Registry isolation:** Log `v4` trials ONLY to `projects/03-quant-backtester/reports/experiment_registry_v4.jsonl` (`N_v4 = 12` selection trials, `OOS = 0`, zero `"deflated_sharpe_ratio"` keys). `v1` (`N=70/OOS=0`), `v2` (`N=17/OOS=2`), `v3` (`N=8/OOS=0`), and `bars_15m.parquet` / `bars_15m_sp500.parquet` remain byte-for-byte unchanged.
- **Locked OOS & WF seal:** Stage 0 parquets (`bars_15m_stoxx50.parquet`, `bars_15m_nikkei225.parquet`, `bars_15m_ftse100.parquet`) strictly enforce `ts_ms < date_to_utc_ms("2024-01-01")` (`2024` WF and `2025–2026` Locked OOS untouched).
- **Zero static point constants:** All box compression gates, SL buffer, and SL bounds scale strictly off causal completed-local-day `Wilder ATR(14)`.
- **Account currency & risk:** `USD`, `$100,000 USD` starting balance, `0.25%` risk per leg in Stage 1 (`max_open_risk_pct = 1.0`, `portfolio_daily_breaker_pct = 2.0`), zero overnight swap (`0.0`).
- **Session clocks:** `STOXX50` (`09:00 CET/CEST`, entry `< 12:30`, flat `17:00`), `FTSE100` (`08:00 GMT/BST`, entry `< 11:30`, flat `16:00`, LSE half-days `12:15 GMT`), `NK225` (`09:00 JST` no DST, entry `< 11:15`, holds across `11:30–12:30 JST` lunch continuously, flat `14:45 JST`). `min_completed_day_bars = 4`.
- **Open spread window:** `[cash_open, cash_open + 30m)` local time; defaults `STOXX50` `2.0/1.5/0.3/0.5`, `FTSE100` `2.0/1.5/0.4/0.5`, `NK225` `12.0/8.0/2.0/3.0` (raise if live IC Markets spread probe proves wider — never lower).
- **Stage 1 Rule 0 (per standalone market):** `pf_1x >= 1.20`, `pf_2x >= 1.05`, `trades >= 120`, `pos_years >= 3`, `max_year_r_share <= 0.60`. Portfolio promotion: `>= 2/3` markets same config + `CPCV PBO <= 0.30` + basket drift-matched baseline lift `p <= 0.05` (`1,000` perms, per-market drift match, trade-count-weighted pooled R) + zero overnight holds + `30d` inactivity `<= 5%`. Tie-breaker: `(markets_passing_rule0 DESC, basket_pf_2x DESC, basket_sharpe_1x DESC)`.
- **JSON hygiene:** Strict RFC 8259 (`allow_nan=False`). All existing `150` pytest tests must remain passing with `0` warnings.
- **PowerShell 5.1:** Use `& '.\projects\03-quant-backtester\.venv\Scripts\python.exe'` and `;` (never `&&`).

## Review Focus

1. **EU/UK DST boundary mismatch vs US DST:** March/October weeks where EU/UK DST differs from US DST by 1 hour — verify `cet_cest_offset(ts_sec)` and `gmt_bst_offset(ts_sec)` switch strictly at last Sunday `01:00 UTC` (not US 2nd Sunday Mar / 1st Sunday Nov) and `jst_offset` stays `+9` year-round.
2. **Partial/Sunday micro-session corrupting `Daily ATR(14)` or `PDC`:** A day with `< 4` completed bars (e.g., holiday open/maintenance stub) must NOT roll `Daily ATR(14)` or overwrite `PDC`.
3. **LSE half-day (`24 Dec` / `31 Dec`) unintended hold:** Open `FTSE100` trade on `2021-12-24` or `2021-12-31` must flatten at `12:15 GMT`, not wait for `16:00 GMT`.
4. **`NK225` lunch-window entry leakage & pre-`2024-11-05` close:** No new `NK225` signal emitted at or after `11:15 JST` (exclusive); open morning positions DO survive `11:30–12:30 JST` and flatten at `14:45 JST` (before pre-Nov-2024 `15:00` close).
5. **Backward compatibility of optional hooks:** Calling `CostModel`, `BacktestSimulator`, and `evaluate_random_entry_baseline_lift` with default arguments produces identical outputs to pre-`v4` on `NAS100`/`SP500`.

---

## File Structure

- Create: `projects/03-quant-backtester/quant_lab/engine/local_sessions.py` — Pure integer EU/UK/JP clocks, DST transitions, LSE half-days, `LocalSessionConfig`, `LocalSessionInfo`, `LocalSessionTracker`, `make_local_clock_fn`, `make_local_spread_fn`, `make_local_eod_flat_fn`.
- Modify: `projects/03-quant-backtester/quant_lab/config.py` — Extend `cost_config_for_symbol` with `STOXX50`, `FTSE100`, `NK225`; add `NonUsCashOpenConfig`.
- Modify: `projects/03-quant-backtester/quant_lab/engine/cost_model.py` — Add optional `spread_fn` parameter to `CostModel.__init__` and `apply_cost_overlay_to_trades` support.
- Modify: `projects/03-quant-backtester/quant_lab/engine/simulator.py` — Add optional `local_clock_fn` parameter to `BacktestSimulator.__init__` (routing `qt_day_id`, `(hour, minute)`, `local_date`, `is_eod_flat` cleanly when provided, keeping `_bar_clock` as default).
- Modify: `projects/03-quant-backtester/quant_lab/validation/baseline_lift.py` — Add optional `local_clock_fn` / `eod_flat_fn` / `spread_fn` hooks to `evaluate_random_entry_baseline_lift`, plus `evaluate_basket_random_entry_baseline_lift`.
- Create: `projects/03-quant-backtester/quant_lab/strategies/nonus_cash_open.py` — `NonUsCashOpenStrategy` & `run_nonus_cash_open_backtest`.
- Create: `projects/03-quant-backtester/scripts/stage_nonus_index_data.py` — StrategyTune `run_code` delta-encoded M15 staging (`< 2024-01-01` hard seal) + spread probe decoder.
- Create: `projects/03-quant-backtester/scripts/run_nonus_cash_open_v4.py` — Pre-registered `N_v4 = 12` Stage 1 Python IS screen, Rule 0, `CPCV PBO`, basket `baseline_lift`, tie-breaker, `experiment_registry_v4.jsonl` writer, JSON/MD reporter.
- Create tests:
  - `projects/03-quant-backtester/tests/test_local_sessions.py`
  - `projects/03-quant-backtester/tests/test_nonus_cash_open.py`
  - `projects/03-quant-backtester/tests/test_nonus_cash_open_v4_stage1.py`

*(Note: Stages 2–4 TypeScript porting, `2024` WF, and `2025–2026` Locked OOS are intentionally NOT planned until Stage 1 passes Rule 0.)*

---

### Task 1: Exchange-Local Clocks, Cost Presets & `LocalSessionTracker`

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/engine/local_sessions.py`
- Modify: `projects/03-quant-backtester/quant_lab/config.py`
- Test: `projects/03-quant-backtester/tests/test_local_sessions.py`

**Interfaces:**
- Produces in `quant_lab/engine/local_sessions.py`:
  - `LocalSymbol = Literal["STOXX50", "FTSE100", "NK225"]`
  - `LSE_HALF_DAYS: frozenset[str]` (curated `2020–2026` Christmas Eve & NYE weekdays)
  - `get_eu_cet_offset(ts_sec: int) -> int` (`1` or `2`)
  - `get_uk_gmt_offset(ts_sec: int) -> int` (`0` or `1`)
  - `get_jst_offset(ts_sec: int) -> int` (always `9`)
  - `LocalSessionSpec` frozen dataclass: `symbol`, `cash_open_min`, `entry_end_min`, `eod_flat_min`, `open_spread_window_min=30`, `half_days`, `half_day_flat_min`, `min_completed_day_bars=4`
  - `LOCAL_SESSION_SPECS: dict[LocalSymbol, LocalSessionSpec]`
  - `LocalSessionInfo` frozen dataclass: `local_day_id: int`, `local_date: str`, `local_hour: int`, `local_minute: int`, `local_min_of_day: int`, `is_eod_flat: bool`
  - `LocalSessionTracker(spec: LocalSessionSpec)`: `.update(ts_ms, open, high, low, close) -> LocalSessionInfo`, `.daily_atr14() -> float | None`, `.ldo() -> float | None`, `.pdc() -> float | None`
  - `make_local_clock_fn(spec: LocalSessionSpec) -> Callable[[int], tuple[int, int, int, str, bool]]`
  - `make_local_spread_fn(spec: LocalSessionSpec, open_spread: float, session_spread: float, stress_multiplier: float = 1.0) -> Callable[[int, int], float]`
- Produces in `quant_lab/config.py`:
  - `cost_config_for_symbol` extended for `"STOXX50"`, `"FTSE100"`, `"NK225"` (plus optional `spread_open_override` not needed since `make_local_spread_fn` uses `cfg.spread_ny_open` / `cfg.spread_ny_am` or explicit args!)
  - `NonUsCashOpenConfig` frozen dataclass: `symbol: LocalSymbol`, `box_bars: int = 2`, `min_box_atr: float = 0.06`, `max_box_atr: float = 0.35`, `sl_anchor: Literal["box_opposite", "box_mid"] = "box_opposite"`, `filter_mode: Literal["none", "with_ldo", "with_prev_close"] = "none"`, `exit_mode: Literal["rr_2_0", "rr_3_0", "time_eod"] = "rr_2_0"`, `sl_buffer_atr: float = 0.005`, `min_sl_atr: float = 0.03`, `max_sl_atr: float = 0.30`, `base_risk_pct: float = 0.25`, `max_trades_per_day: int = 1`, `min_completed_day_bars: int = 4`.

- [ ] **Step 1: Write failing tests in `tests/test_local_sessions.py`**
  - Verify `get_eu_cet_offset` transitions at `2023-03-26 00:59:59 UTC -> 1`, `01:00:00 UTC -> 2`, `2023-10-29 00:59:59 UTC -> 2`, `01:00:00 UTC -> 1` (and `get_uk_gmt_offset` `0 <-> 1` at identical UTC moments, differing from US DST week `2023-03-13`!).
  - Verify `get_jst_offset` returns `9` across March, July, October, December.
  - Verify `LSE_HALF_DAYS` triggers `is_eod_flat=True` at `12:15 GMT` on `2021-12-24` and `2021-12-31` (and `False` at `12:00 GMT`).
  - Verify `LocalSessionTracker` does NOT roll `daily_atr14()` or overwrite `pdc()` on a day with `3` bars (`< min_completed_day_bars=4`), and DOES record `pdc()` as the exact close of the last bar with `local_min_of_day < eod_flat_min` (`16:45` bar close for `STOXX50`).
  - Verify `make_local_spread_fn` applies `open_spread` on `[cash_open, cash_open + 30m)` and `session_spread` outside it.
  - Verify `cost_config_for_symbol` returns exact defaults (`STOXX50`: `2.0/1.5/0.3/0.5/0.0`, `FTSE100`: `2.0/1.5/0.4/0.5/0.0`, `NK225`: `12.0/8.0/2.0/3.0/0.0`).
- [ ] **Step 2: Run pytest to verify failure**
  - Run: `& '.\projects\03-quant-backtester\.venv\Scripts\python.exe' -m pytest projects/03-quant-backtester/tests/test_local_sessions.py -q`
  - Expected: `ModuleNotFoundError` / `ImportError`.
- [ ] **Step 3: Implement `local_sessions.py` and extend `config.py`**
- [ ] **Step 4: Run `test_local_sessions.py` and confirm PASS**
- [ ] **Step 5: Commit Task 1** (`feat(v4): add EU/UK/JP local session clocks, ATR/PDC tracker, and cost presets`)

---

### Task 2: Backward-Compatible Local-Clock Hooks in `CostModel`, `BacktestSimulator` & `baseline_lift.py`

**Files:**
- Modify: `projects/03-quant-backtester/quant_lab/engine/cost_model.py`
- Modify: `projects/03-quant-backtester/quant_lab/engine/simulator.py`
- Modify: `projects/03-quant-backtester/quant_lab/validation/baseline_lift.py`
- Test: `projects/03-quant-backtester/tests/test_local_sessions.py` (append integration tests)

**Interfaces:**
- Consumes: `make_local_clock_fn`, `make_local_spread_fn` from Task 1.
- Produces:
  - `CostModel(cfg: CostConfig, *, spread_fn: Callable[[int, int], float] | None = None)`: when `spread_fn` is provided, `spread_at(h, m)` returns `spread_fn(h, m) * cfg.stress_multiplier`. (Also `base_spread_at(h, m)` respects `spread_fn` when provided!)
  - `BacktestSimulator.__init__(..., local_clock_fn: Callable[[int], tuple[int, int, int, str, bool]] | None = None)`: when provided, uses it for every bar's `(day_id, hour, minute, date_str, is_eod_flat)` and skips US-specific `should_macro_flatten` / `_is_weekend_flat_time` (since intraday non-US indices flatten every local day before local close!).
  - `evaluate_random_entry_baseline_lift(..., local_clock_fn=None, spread_fn=None, entry_window_local_min: tuple[int, int] | None = None)` — backward compatible when `None`.
  - `evaluate_basket_random_entry_baseline_lift(legs: list[dict[str, Any]], *, n_permutations: int = 1000, seed: int = 42, label: str = "v4_basket") -> dict[str, Any]` — drift-matches `p_long` **per market** and aggregates each permutation via **trade-count-weighted pooled R across all 3 markets** (returns `observed_expectancy_r`, `null_drift_mean_expectancy_r`, `null_drift_lift_r`, `null_drift_lift_ci95`, `null_drift_p_expectancy`, `per_market`).

- [ ] **Step 1: Write failing hook tests** (custom `local_clock_fn` flattens `STOXX50` at `17:00 CET` instead of `16:00 NY`, `spread_fn` charges open spread strictly at `09:00–09:29 CET`, and `evaluate_basket_random_entry_baseline_lift` returns valid pooled R + `p_value` in `(0, 1]` across 3 synthetic markets).
- [ ] **Step 2: Run pytest to verify failure**
- [ ] **Step 3: Implement optional hooks cleanly in `cost_model.py`, `simulator.py`, `baseline_lift.py`** (zero changes to default code paths!).
- [ ] **Step 4: Run `test_local_sessions.py` AND full existing test suite (`150+` passing, `0` warnings)**
- [ ] **Step 5: Commit Task 2** (`feat(v4): add optional local-clock and spread hooks to simulator, cost model, and baseline lift`)

---

### Task 3: `NonUsCashOpenStrategy` & Unit/Causality Tests

**Files:**
- Create: `projects/03-quant-backtester/quant_lab/strategies/nonus_cash_open.py`
- Test: `projects/03-quant-backtester/tests/test_nonus_cash_open.py`

**Interfaces:**
- Consumes: `NonUsCashOpenConfig`, `LOCAL_SESSION_SPECS`, `LocalSessionTracker`, `make_local_clock_fn`, `make_local_spread_fn`, `BacktestSimulator`, `CostModel`.
- Produces:
  - `NonUsCashOpenStrategy(cfg: NonUsCashOpenConfig)` implementing `StrategyProtocol` (`.on_bar(bar, expected_spread_pts, *, has_open_position=False, daily_halted=False) -> SignalEvent | SkippedEvent | None`, `.stats() -> dict[str, int]`).
  - `run_nonus_cash_open_backtest(bars: pd.DataFrame, cfg: NonUsCashOpenConfig, cost_cfg: CostConfig, *, starting_balance: float = 100_000.0) -> BacktestResult` — automatically wires `LOCAL_SESSION_SPECS[cfg.symbol]` into `make_local_clock_fn` and `make_local_spread_fn` (using `cost_cfg.spread_ny_open` and `cost_cfg.spread_ny_am` with `stress_multiplier=1.0` inside `spread_fn`, because `CostModel.spread_at` multiplies by `stress_multiplier`!).
  - *Exact rule alignment:* `entry_end` exclusive (`local_min < spec.entry_end_min`); `NK225` stops new entries at `11:15 JST` exclusive while holding open positions continuously to `14:45 JST`; one-shot side consumption even when blocked by filter/SL bounds/daily breaker; zero static point constants; `sl_buffer = 0.005 * atr`, `0.03 * atr <= sl_pts <= 0.30 * atr`; `with_ldo` checks `close > ldo` / `< ldo`, `with_prev_close` checks `close > pdc` / `< pdc`.

- [ ] **Step 1: Write failing tests in `tests/test_nonus_cash_open.py`**
  - Verify `box_bars=1` vs `box_bars=2` builds box strictly on local cash open (`09:00 CET`, `08:00 GMT`, `09:00 JST`).
  - Verify `NK225` blocks new signal at `11:15 JST` (`local_min == 675`), permits signal at `11:00 JST`, holds morning position across `11:30–12:30 JST`, and flattens at `14:45 JST`.
  - Verify `FTSE100` flattens at `12:15 GMT` on `2021-12-24`.
  - Verify one-shot side consumption when first breakout is blocked by `with_ldo` or `with_prev_close` (second breakout same side same day emits NO signal).
  - Verify causal `Daily ATR(14)` & SL scaling invariance (multiplying all prices by `10×` produces identical trade count and `R` multiples!).
  - Verify `2×` cost stress strictly lowers net P&L vs `1×` on synthetic trending bars.
  - Verify `0` overnight holds across every simulated trade.
- [ ] **Step 2: Run pytest to verify failure**
- [ ] **Step 3: Implement `quant_lab/strategies/nonus_cash_open.py`**
- [ ] **Step 4: Run `test_nonus_cash_open.py` and confirm PASS**
- [ ] **Step 5: Commit Task 3** (`feat(v4): implement causal NonUsCashOpenStrategy and unit tests`)

---

### Task 4: Stage 0 Data Staging (`< 2024-01-01` IC Markets M15) & Spread Verification

**Files:**
- Create: `projects/03-quant-backtester/scripts/stage_nonus_index_data.py`
- Data outputs (gitignored or repo-convention matching `bars_15m*.parquet`):
  - `projects/03-quant-backtester/data/processed/bars_15m_stoxx50.parquet`
  - `projects/03-quant-backtester/data/processed/bars_15m_nikkei225.parquet`
  - `projects/03-quant-backtester/data/processed/bars_15m_ftse100.parquet`

**Notes:**
- Follow `stage_sp500_data.py`'s proven delta-encoded `run_code` exporter (`c00..c94` 250 chars + overflow `console.log` 1500 chars), **hard-capped to `ts_ms < date_to_utc_ms("2024-01-01")`** (keeping `2024` WF and `2025–2026` Locked OOS untouched!).
- Also probe actual IC Markets open/session spreads via a lightweight read-only `run_code` snippet (`ctx.spread` sampled at local open vs mid-session) on each of the 3 indices. If observed spreads exceed Section 5 defaults (`STOXX50 2.0/1.5`, `FTSE100 2.0/1.5`, `NK225 12.0/8.0`), **raise** `cost_config_for_symbol` defaults immediately before Stage 1 (never lower!).
- Watch daily StrategyTune compute (`466s` remaining on `2027-01-01`, resets `00:00 UTC`). If quota gets tight, stage `STOXX50` + `NK225` + `FTSE100` cleanly across sessions; verify `warnings` absent, `len(full) == payload_len`, `count == expected_count`, and `max(ts_ms) < 2024-01-01` on every parquet!

- [ ] **Step 1: Write `scripts/stage_nonus_index_data.py`** with symbol manifest (`Euro Stoxx 50`, `Nikkei 225`, `FTSE 100`), lossless delta decoder, hard `< 2024-01-01` filter, and `validate_bar_quality` check.
- [ ] **Step 2: Run read-only StrategyTune `run_code` spread probe** across all 3 indices and confirm/raise Section 5 cost presets if needed.
- [ ] **Step 3: Export & assemble all 3 IC Markets `< 2024-01-01` M15 parquets** (verify zero warnings, exact close-sum / bar-count checksums, `validate_bar_quality` PASS, `max(ts_ms) < date_to_utc_ms("2024-01-01")`).
- [ ] **Step 4: Commit `stage_nonus_index_data.py` (and updated cost presets if raised)** (`chore(v4): add Stage 0 non-US index M15 stager and verify live spreads`)

---

### Task 5: Stage 1 `N_v4 = 12` Python IS Screen, Rule 0 Gate & Documentation

**Files:**
- Create: `projects/03-quant-backtester/scripts/run_nonus_cash_open_v4.py`
- Create: `projects/03-quant-backtester/tests/test_nonus_cash_open_v4_stage1.py`
- Outputs:
  - `projects/03-quant-backtester/reports/experiment_registry_v4.jsonl` (`N_v4 = 12` selection rows, `OOS = 0`, zero `"deflated_sharpe_ratio"` keys)
  - `projects/03-quant-backtester/reports/nonus_cash_open_v4_stage1_is.{json,md}` (strict RFC 8259)
- Modify (after Stage 1 completes): `projects/01-ny-amdx-strategy-spec/docs/experiment-log.md` (§18) and `projects/README.md` top snapshot.

**Interfaces:**
- Exact 12-trial matrix from Spec Section 7 (`v4_01..v4_12`).
- Evaluates `12 × 3 = 36` standalone runs (`2020–2023`, `1×` and `2×` costs) + `12` equal-risk `0.25%/leg` `PortfolioSimulator` baskets.
- Applies exact Rule 0 per standalone market (`pf_1x >= 1.20`, `pf_2x >= 1.05`, `trades >= 120`, `pos_years >= 3`, `max_year_r_share <= 0.60`), `>= 2/3` markets same config, `CPCV PBO <= 0.30` (using `combinatorial_purged_cv_pbo` over `12`-trial aligned daily returns), `N_eff`, `Romano-Wolf StepM`, `evaluate_basket_random_entry_baseline_lift` (`1,000` perms, drift-matched `p <= 0.05` for passing candidates), zero overnight holds, `30d` inactivity `<= 5%`.
- Tie-breaker: `(markets_passing_rule0 DESC, basket_pf_2x DESC, basket_sharpe_1x DESC)`.
- Reports **`N_v4 = 12` DSR AND grand pooled `N_all = 107` DSR** honestly!

- [ ] **Step 1: Write failing tests in `tests/test_nonus_cash_open_v4_stage1.py`** verifying exact `12`-trial matrix, Rule 0 edge cases, tie-breaker ordering, hard `< 2024-01-01` date check, strict RFC 8259 JSON, and `v1`/`v2`/`v3` registry immutability.
- [ ] **Step 2: Run pytest to verify failure**
- [ ] **Step 3: Implement & run `scripts/run_nonus_cash_open_v4.py`**
- [ ] **Step 4: Run full pytest suite** (confirm all tests pass, `0` warnings) and re-verify SHA-256 of `v1`/`v2`/`v3` registries and `bars_15m*.parquet`.
- [ ] **Step 5: Record Stage 1 verdict in `experiment-log.md` §18 & `README.md`**, commit strictly inside `projects/.git`.
  - **STOP cleanly if `0 / 12` pass** — do NOT proceed to Stage 2/3 or touch `2024` WF / `2025–2026` Locked OOS!
