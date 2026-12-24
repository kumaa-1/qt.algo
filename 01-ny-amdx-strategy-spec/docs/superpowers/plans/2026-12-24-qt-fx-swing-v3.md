# QT-FX-Swing v3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, validate, and multi-broker parity-test a pure price-action, 100% dimensionless **Multi-Day `H1` G10 FX Quarterly Theory Breakout & Trailing Expansion** sleeve (**`QT-FX-Swing v3`** across `USDJPY + EURUSD + GBPUSD`), compare **Triad (`NQ + ES + FX`)** vs **Duo (`NQ + FX`)** strictly on `2020–2023` IS, and (ONLY if IS clears) execute a single-shot `2024` WF + 5-year multi-broker (`IC Markets` + `Pepperstone`) audit under the Strict Pooled G2 DSR bar while keeping `2025–2026` Locked OOS 100% sealed.

**Architecture:** Extend `quant_lab`'s causal engine with backward-compatible multi-day Swing support (`CostConfig.swap_bps_per_night`, `BacktestSimulator(allow_overnight, weekend_flat)` + causal `update_trailing_stop` hook + `exit_qt_day_id` accounting, `PortfolioSimulator(leg_risk_pct_map, book_on_exit_day)`, and `PropSimulator(use_trade_risk_usd, span_multiday_overlaps)`). Stage lossless IC Markets `H1` FX data (`2019-11-01..2024-12-31`, `< 2025-01-01`), screen `<= 9` pre-registered coordinate trials in dedicated `experiment_registry_v3.jsonl`, and gate StrategyTune TypeScript porting (`QT-FX-Swing Strategy v1`), G3 dynamic plateau, Triad vs Duo IS assembly, and single-shot `2024` WF strictly on standalone Cross-Pair Rule 0 clearance.

**Tech Stack:** Python 3.11 (`pandas`, `numpy`, `scipy`, `plotly`, `pytest`), StrategyTune Cloud TypeScript Engine (`H1` / real ticks), Git (`projects/.git` -> `https://github.com/kumaa-1/qt.algo`).

**Spec:** [2026-12-24-qt-fx-swing-v3-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2026-12-24-qt-fx-swing-v3-design.md)

## Global Constraints

- **Locked OOS Seal:** `2025-01-01..2026-12-20` MUST remain 100% untouched (`oos_run_count() == 0` across `experiment_registry.jsonl`, `experiment_registry_v2.jsonl`, and `experiment_registry_v3.jsonl`; all local FX parquets strictly satisfy `ts_ms < date_to_utc_ms("2025-01-01")`).
- **Workspace & Git Boundary:** All edits and commits live exclusively inside `c:\Users\Admin\Downloads\Project 1\projects\` on branch `feat/qt-fx-swing-v3`. Never touch `c:\Users\Admin\Downloads\Project 1\.git`.
- **v1 & v2 Preservation:** Existing `NyAmdxStrategy`, `NY AMDX Strategy v8`, `QtQ1xStrategy`, `QT-Q1X Strategy v1`, `QtTdoMrStrategy`, `experiment_registry.jsonl` (`N_v1=70`), `experiment_registry_v2.jsonl` (`N_v2=17`), and all `95` existing pytest tests MUST remain intact and green.
- **Pure Price-Action QT DNA & Zero Static Pips:** Zero lagging indicators/oscillators; identical dimensionless `Daily ATR(14)` rules across `USDJPY`, `EURUSD`, and `GBPUSD` (no per-pair parameter tuning).
- **Lean Selection Trial Budget:** `<= 9` selection trials in dedicated `experiment_registry_v3.jsonl` (`1` combined equal-risk 3-pair FX Sharpe trial per config; Stage 2–4 runs are `diagnostic` only).
- **Zero Swap Double-Counting & Conservative Financing:** StrategyTune deducts zero swap (`fills happen at recorded bid/ask`); apply conservative `swap_bps_per_night = 0.8` (`1×`) / `1.6` (`2×`) identically on both Long and Short holds in Python AND StrategyTune cost overlays.
- **Strict Pooled G2 DSR Bar (User Decision):** Promotion requires `>= 0.95` on BOTH `N_v3 (<= 9)` AND full pooled `v1 + v2 + v3` (`N <= 96`) empirical DSR.
- **Currency Reporting:** Explicitly quote `USD` on all StrategyTune monetary metrics.

## Review Focus

1. **Multi-Day `DAILY_BREAKER` & Daily-Return Booking on Entry Day Instead of Exit Day:** Booking a 5-day swing loss on its entry day misses `DAILY_BREAKER` on the close day and misaligns daily PnL correlation with intraday `NQ`/`ES` -> pinned by `test_multiday_exit_day_accounting_swap_and_daily_breaker` in **Task 1**.
2. **Heterogeneous Leg Risk Scaling & Cross-Day Overlapping MAE in `PropSimulator`:** Using scalar `risk_pct` silently simulates `0.25%` FX legs at `0.50%`, and entry-day-only clustering hides simultaneous `USDJPY + EURUSD + GBPUSD + NQ + ES` floating dips across holding days -> pinned by `test_prop_simulator_heterogeneous_risk_and_multiday_overlap_mae` in **Task 1**.
3. **Sunday `17:00 NY` 1-Bar FX Stub Corrupting `Daily ATR(14)` & Prior-Day Highs/Lows:** FX feeds open Sunday `17:00 NY` (1 bar before the `18:00 NY` QT-day rollover); committing that 1-bar stub would ruin `Daily ATR(14)` and `completed_days` -> pinned by `test_qt_fx_swing_sunday_stub_guard_and_two_rollover` in **Task 3**.
4. **Causal Trailing-Stop Lookahead or Stop Widening:** A trailing stop updated from current bar's close must ONLY take effect on the NEXT bar, must NEVER widen `current_sl`, and must NEVER cross current `bar.close` -> pinned by `test_qt_fx_swing_causal_trailing_stop_and_5x_scale_invariance` in **Task 3**.
5. **`USDJPY` JPY-Quoted Position Sizing vs USD Risk in StrategyTune TypeScript:** On `USDJPY`, quote currency is `JPY` (not `USD`); dividing USD risk by raw JPY `slDist` without `USDJPY` conversion would oversize positions by `~150×`! -> pinned by `test_qt_fx_swing_2023_three_pair_parity_and_usd_risk_sizing` in **Task 5**.

---

## File Map

| File | Responsibility |
| :--- | :--- |
| `03-quant-backtester/quant_lab/config.py` | Add `CostConfig.swap_bps_per_night = 0.0`, FX presets (`USDJPY`, `EURUSD`, `GBPUSD`) in `cost_config_for_symbol`, `QtFxSwingConfig`, `PortfolioConfig.leg_risk_pct_map` & `book_on_exit_day`. |
| `03-quant-backtester/quant_lab/engine/sessions.py` | Add `qt_day_id_from_ts_ms(ts_ms)` and `qt_week_id_from_qt_day(qt_day_id)`. |
| `03-quant-backtester/quant_lab/engine/cost_model.py` | Add `swap_pts(entry_price, nights_held)` and apply overnight swap in `apply_cost_overlay_to_trades` when `swap_bps_per_night > 0`. |
| `03-quant-backtester/quant_lab/engine/simulator.py` | Add `allow_overnight`, `weekend_flat`, causal `update_trailing_stop` hook, overnight swap deduction, and `exit_qt_day_id` accounting. |
| `03-quant-backtester/quant_lab/engine/portfolio.py` | Support `leg_risk_pct_map` and `book_on_exit_day=True` (exit-day realized PnL, `DAILY_BREAKER`, daily returns, correlation). |
| `03-quant-backtester/quant_lab/validation/metrics.py` | Add `book_on_exit_day: bool = False` to `build_daily_returns_from_trades` so multi-day Swing realized PnL aligns on `exit_qt_day_id` while keeping v1/v2 `False` default untouched. |
| `03-quant-backtester/quant_lab/validation/prop_simulator.py` | Add `use_trade_risk_usd=False` and `span_multiday_overlaps=False` (exact per-leg PnL/MAE/jitter + cross-day prorated overlap MAE with zero phantom holding-day jitter). |
| `03-quant-backtester/scripts/stage_fx_data.py` | Stage lossless IC Markets `H1` bars (`2019-11-01..2024-12-31`, strictly `< 2025-01-01`) + `2023-06` empirical spread fixtures for `USDJPY`, `EURUSD`, `GBPUSD`. |
| `03-quant-backtester/quant_lab/strategies/qt_fx_swing.py` | Pure price-action `H1` `QtFxSwingStrategy` + `run_qt_fx_swing_backtest` wrapper. |
| `03-quant-backtester/scripts/run_qt_fx_swing_v3.py` | CLI orchestrating `--phase stage1-py` (Task 4), `--phase stage2-3-is` (Task 6), and `--phase stage4-wf` (Task 7) against `reports/experiment_registry_v3.jsonl`. |
| `02-strategytune-algo/strategies/qt_fx_swing_strategy/{index.ts,metadata.json}` | 1:1 causal StrategyTune TypeScript port (`historyBars: 1000`, USD-risk-accurate for BOTH USD-quoted and JPY-quoted pairs; created only if Task 4 passes!). |
| `01-ny-amdx-strategy-spec/docs/experiment-log.md` & `README.md` | Append §14 (`QT-FX-Swing v3`) and refresh project snapshot (Task 8). |

---

### Task 1: Multi-Day Overnight Engine, Swap Cost Model & Multi-Day Prop MC Infrastructure

**Files:**
- Modify: `03-quant-backtester/quant_lab/config.py:55-175`
- Modify: `03-quant-backtester/quant_lab/engine/sessions.py:50-100`
- Modify: `03-quant-backtester/quant_lab/engine/cost_model.py:45-111`
- Modify: `03-quant-backtester/quant_lab/engine/simulator.py:25-493`
- Modify: `03-quant-backtester/quant_lab/engine/portfolio.py:15-212`
- Modify: `03-quant-backtester/quant_lab/validation/metrics.py:60-110`
- Modify: `03-quant-backtester/quant_lab/validation/prop_simulator.py:60-484`
- Test: `03-quant-backtester/tests/test_qt_v3_multiday_infra.py`

**Interfaces:**
- Produces:
  - `CostConfig.swap_bps_per_night: float = 0.0`
  - `cost_config_for_symbol(symbol: Literal["NAS100", "SP500", "USDJPY", "EURUSD", "GBPUSD"], *, stress_multiplier: float = 1.0) -> CostConfig`
  - `QtFxSwingConfig` frozen dataclass (`lookback_days=5`, `open_filter="none"`, `sl_atr_mult=0.75`, `exit_mode="trail_2d_hl"`, `trail_buf_atr=0.05`, `trail_atr_mult=1.5`, `max_chase_atr=0.50`, `target_rr_override=None`, `entry_session_filter="london_ny"`, `weekend_flat=False`, `base_risk_pct=0.25`, `max_trades_per_day=1`, `macro_blackout_mode="none"`, `min_completed_day_bars=4`)
  - `PortfolioConfig.leg_risk_pct_map: dict[str, float] | None = None` and `PortfolioConfig.book_on_exit_day: bool = False`
  - `qt_day_id_from_ts_ms(ts_ms: int) -> int` and `qt_week_id_from_qt_day(qt_day_id: int) -> int` (`(qt_day_id + 3) // 7`) in `sessions.py`
  - `CostModel.swap_pts(entry_price: float, nights_held: int) -> float` and automatic swap overlay in `CostModel.apply_cost_overlay_to_trades` when `cfg.swap_bps_per_night > 0.0`
  - `BacktestSimulator(..., allow_overnight: bool = False, weekend_flat: bool = False)` calling optional `strategy.update_trailing_stop(bar, pos.side, pos.entry_price, pos.current_sl, pos.initial_sl) -> float | None` strictly after bar close (monotonic tightening only, clamped to never cross `bar.close`!)
  - `build_daily_returns_from_trades(..., book_on_exit_day: bool = False)` in `metrics.py` (when `True`, indexes each trade's realized PnL on `qt_day_id_from_ts_ms(trade.exit_ts_ms)` instead of `trade.qt_day_id`)
  - `PropSimulator.simulate_from_trades(..., use_trade_risk_usd: bool = False, span_multiday_overlaps: bool = False)` (keeping all `False` defaults bit-for-bit identical for v1/v2!)

- [ ] **Step 1: Write failing tests in `03-quant-backtester/tests/test_qt_v3_multiday_infra.py` (RED)**
  1. `test_fx_cost_presets_and_swap_overlay`: verifies `USDJPY`/`EURUSD`/`GBPUSD` presets, `swap_pts` (`0.8 bps * nights * stress`), and `CostModel.apply_cost_overlay_to_trades` deducting exact swap on multi-day trades (`nights = exit_qt_day - entry_qt_day`) while `swap_bps_per_night=0.0` leaves v1/v2 untouched.
  2. `test_multiday_exit_day_accounting_swap_and_daily_breaker`: simulates a 3-day Long trade with `allow_overnight=True` + causal `update_trailing_stop` hook + `weekend_flat=True` (verifying Friday `15:00 NY` flatten, monotonic SL tightening taking effect on the NEXT bar only, overnight swap deducted at exit, and `PortfolioSimulator(book_on_exit_day=True, leg_risk_pct_map=...)` triggering `DAILY_BREAKER` on `exit_qt_day_id`!).
  3. `test_prop_simulator_heterogeneous_risk_and_multiday_overlap_mae`: verifies `use_trade_risk_usd=True` scales a `0.50%` leg vs `0.25%` leg accurately (no `grade=="B"` double-halving, exact leg-weighted `cost_jitter_r`), AND verifies `span_multiday_overlaps=True` books realized PnL & jitter strictly on `exit_qt_day_id` (`0` jitter on holding days) while summing prorated concurrent MAE across multi-day overlapping legs to trigger `-4%` daily DD breach!
- [ ] **Step 2: Run RED test (`.\.venv\Scripts\pytest tests/test_qt_v3_multiday_infra.py -v`)**
- [ ] **Step 3: Implement Task 1 changes across `config.py`, `sessions.py`, `cost_model.py`, `simulator.py`, `portfolio.py`, and `prop_simulator.py`**
- [ ] **Step 4: Run full pytest suite (`.\.venv\Scripts\pytest tests -v`) — expected `98 passed`, zero warnings**
- [ ] **Step 5: Commit on `feat/qt-fx-swing-v3`**

---

### Task 2: Local `H1` FX Staging (`USDJPY`, `EURUSD`, `GBPUSD`, `2019-11-01..2024-12-31` Strictly `< 2025-01-01`) & Spread Calibration

**Files:**
- Create: `03-quant-backtester/scripts/stage_fx_data.py`
- Create: `02-strategytune-algo/runs/icmarkets_{usdjpy,eurusd,gbpusd}_h1_parity_fixture.json` (`2023-06-01..2023-06-15` IC Markets `H1` bars + empirical `spreadStats`)
- Create (gitignored `*.parquet`): `03-quant-backtester/data/processed/bars_1h_{usdjpy,eurusd,gbpusd}.parquet`
- Modify: `03-quant-backtester/quant_lab/config.py` (calibrate empirical `USDJPY`, `EURUSD`, `GBPUSD` spread tiers in `cost_config_for_symbol` if needed)
- Test: `03-quant-backtester/tests/test_fx_data_staging.py`

**Interfaces:**
- Consumes: StrategyTune MCP (`get_knowledge("about-strategytune")`, `get_knowledge("writing-strategies")`, `run_code` on `interval=60`, `data_provider="icmarkets"`), `validate_bar_quality`, `normalize_bars_df`, `load_chart_data_fixture`.
- Produces: 3 lossless IC Markets `H1` parquets (`>= 28,000` bars each, `2019-11-01..2024-12-31` strictly `< date_to_utc_ms("2025-01-01")`, `nan_rows == 0`, `0.0` median parity diff vs fixtures), embedded reproducible exporter manifest (`--print-exporter`), and empirically calibrated `CostConfig` FX presets.

- [ ] **Step 1: Export `2023-06-01..2023-06-15` IC Markets `H1` parity + `spreadStats` fixtures for `USDJPY`, `EURUSD`, and `GBPUSD` via StrategyTune `run_code`**
- [ ] **Step 2: Write failing test `test_fx_parquets_schema_oos_seal_and_icmarkets_parity` in `03-quant-backtester/tests/test_fx_data_staging.py` (RED)**
- [ ] **Step 3: Implement `scripts/stage_fx_data.py` (with embedded `STRATEGYTUNE_H1_EXPORTER_TS` + OOS-sealed chunk manifest!) and stage all 3 `bars_1h_*.parquet` files strictly `< 2025-01-01`, calibrating `cost_config_for_symbol` FX spreads against empirical `spreadStats`**
- [ ] **Step 4: Run full pytest suite (`.\.venv\Scripts\pytest tests -v`) — GREEN, zero warnings, zero `.parquet` files tracked**
- [ ] **Step 5: Commit on `feat/qt-fx-swing-v3`**

---

### Task 3: `QT-FX-Swing v3` Pure Price-Action Strategy in Python

**Files:**
- Create: `03-quant-backtester/quant_lab/strategies/qt_fx_swing.py`
- Test: `03-quant-backtester/tests/test_qt_fx_swing.py`

**Interfaces:**
- Consumes: `QtFxSwingConfig`, `qt_day_id_from_ts_ms`, `qt_week_id_from_qt_day`, `get_us_eastern_offset`, `civil_from_days`, `BacktestSimulator(..., allow_overnight=True, weekend_flat=cfg.weekend_flat)`.
- Produces:
  - `QtFxSwingStrategy(cfg: QtFxSwingConfig)` implementing `on_bar(...)`, `update_trailing_stop(...)`, and `stats()`.
  - `run_qt_fx_swing_backtest(bars: pd.DataFrame, cfg: QtFxSwingConfig, cost_cfg: CostConfig, *, starting_balance: float = 100_000.0) -> BacktestResult`.

- [ ] **Step 1: Write failing tests in `03-quant-backtester/tests/test_qt_fx_swing.py` (RED)**
  1. `test_qt_fx_swing_sunday_stub_guard_and_two_rollover`: verifies 1-bar Sunday `17:00 NY` FX stub (`< 4` bars) is excluded from `completed_days` and Wilder `Daily ATR(14)`, while `Sun 18:00 NY` cleanly rolls `qt_week_id` and captures `TWO`.
  2. `test_qt_fx_swing_breakout_open_filter_chase_guard_and_rollover_block`: verifies `lookback_days` breakout, `open_filter="with_two"`, `max_chase_atr=0.50` rejection, rollover `16:00–19:00 NY` & Friday `>= 14:00 NY` entry block.
  3. `test_qt_fx_swing_causal_trailing_stop_and_5x_scale_invariance`: verifies `"trail_2d_hl"`, `"trail_3d_hl"`, `"trail_atr_1_5"`, and `"rr_3_0"` monotonic causal stop updates (next-bar only, never widens, never crosses close) AND exact `5.0×` scale invariance (zero static pip constants!).
  4. `test_qt_fx_swing_weekend_flat_and_overnight_swap`: verifies `weekend_flat=True` flattens Friday `15:00 NY` and `swap_bps_per_night > 0` deducts exact swap on multi-day holds.
- [ ] **Step 2: Run RED test (`.\.venv\Scripts\pytest tests/test_qt_fx_swing.py -v`)**
- [ ] **Step 3: Implement `QtFxSwingStrategy` and `run_qt_fx_swing_backtest` in `quant_lab/strategies/qt_fx_swing.py`**
- [ ] **Step 4: Run full pytest suite (`.\.venv\Scripts\pytest tests -v`) — GREEN, zero warnings**
- [ ] **Step 5: Commit on `feat/qt-fx-swing-v3`**

---

### Task 4: Stage 1 Standalone FX Python IS Pre-Screen (`2020–2023`, `USDJPY + EURUSD + GBPUSD`, `<= 9` Trials)

**Files:**
- Create: `03-quant-backtester/scripts/run_qt_fx_swing_v3.py` (`--phase stage1-py`)
- Create: `03-quant-backtester/tests/test_qt_fx_swing_v3.py`
- Output: `03-quant-backtester/reports/experiment_registry_v3.jsonl` (`N_v3 <= 9`, `oos_run_count == 0`)
- Output: `03-quant-backtester/reports/qt_fx_swing_v3_stage1_py_is.json`

**Interfaces:**
- Consumes: `bars_1h_{usdjpy,eurusd,gbpusd}.parquet` (strictly sliced `< date_to_utc_ms("2024-01-01")`), `run_qt_fx_swing_backtest`, `cost_config_for_symbol` (`1×` & `2×`, with conservative `0.8` / `1.6 bps/night` swap!), `PortfolioSimulator(book_on_exit_day=True)`, `ExperimentRegistry(reports/experiment_registry_v3.jsonl)`.
- Produces: Exact `<= 9` coordinate IS leaderboard (`fx_00_anchor`, 7 single-factor ablations, up to 1 strictly positive `sr > anchor_sr and sr > 0.0` synthesis) and exact **Cross-Pair Rule 0** verdict!

- [ ] **Step 1: Write unit tests in `tests/test_qt_fx_swing_v3.py` (RED)** — exact 8 base configs, `<= 9` trial budget, strictly-positive synthesis (`sr > anchor_sr and sr > 0.0`), Cross-Pair Rule 0 evaluator (`1× PF >= 1.25`, `2× PF >= 1.15`, `>= 3/4` pos yrs, `>= 150` combined trades, `>= 2/3` pairs `>= 1.10`, `min pair >= 0.90`), `< 2024-01-01` bar slicing, v1/v2 registry protection, and zero `deflated_sharpe_ratio` key logged to `experiment_registry_v3.jsonl`.
- [ ] **Step 2: Run RED test (`.\.venv\Scripts\pytest tests/test_qt_fx_swing_v3.py -v`)**
- [ ] **Step 3: Implement `--phase stage1-py` in `scripts/run_qt_fx_swing_v3.py` and run `.\.venv\Scripts\python.exe scripts/run_qt_fx_swing_v3.py --phase stage1-py --reset-v3-registry`**
  - **Hard Decision Gate:** Only sleeves clearing Cross-Pair Rule 0 on Python IS proceed to Task 5! If `QT-FX-Swing v3` FAILS Cross-Pair Rule 0, **STOP HERE**, skip Tasks 5–7, log clean falsification in Task 8 (`experiment-log.md` §14 + `README.md`), run Final Whole-Branch Review, and consult the user before spending StrategyTune compute!
- [ ] **Step 4: Run full pytest suite and commit on `feat/qt-fx-swing-v3`**

---

### Task 5: StrategyTune `QT-FX-Swing Strategy v1` TypeScript Port & `2023` 3-Pair Parity

*(Executed ONLY if Task 4 cleared Cross-Pair Rule 0!)*

**Files:**
- Create: `02-strategytune-algo/strategies/qt_fx_swing_strategy/{index.ts,metadata.json}` (`historyBars: 1000`)
- Create: `02-strategytune-algo/runs/st_v3_fx_2023_{usdjpy,eurusd,gbpusd}_icmarkets_trades.json`
- Test: `03-quant-backtester/tests/test_qt_fx_swing_parity.py`

- [ ] **Step 1: Verify exact FX contract/lot specs & JPY→USD sizing on StrategyTune (`find_instruments` + quick `run_code` check on `USDJPY`, `EURUSD`, `GBPUSD`), author `index.ts` + `metadata.json` (`historyBars: 1000`), compile via `save_script` (`valid: true`)**
  - CRITICAL: On JPY-quoted `USDJPY` (`account_currency="USD"`), convert risk sizing cleanly (`qty = riskUsd * entryPrice / slDist` or exact verified `ctx.account` / instrument conversion!) and assert actual filled risk USD per trade is `<= $250` (`0.25%`) on ALL 3 pairs (`USDJPY`, `EURUSD`, `GBPUSD`)!
- [ ] **Step 2: Run `2023` IC Markets real ticks on `USDJPY`, `EURUSD`, and `GBPUSD`, export JSONs, and verify `<= 10%` trade count parity + exact USD risk bounds in `tests/test_qt_fx_swing_parity.py`**
- [ ] **Step 3: Run full pytest suite and commit on `feat/qt-fx-swing-v3`**

---

### Task 6: Stage 2 Authoritative FX Real-Tick IS + Dynamic `27`-Cell G3 Plateau & Stage 3 `Triad` vs `Duo` IS Selection

*(Executed ONLY if Task 5 cleared 3-pair parity!)*

**Files:**
- Create: `02-strategytune-algo/runs/st_v3_fx_{2020,2021,2022}_{usdjpy,eurusd,gbpusd}_icmarkets_trades.json` + `st_v3_fx_{2020..2023}_{usdjpy,eurusd,gbpusd}_pepperstone_trades.json`
- Modify: `03-quant-backtester/scripts/run_qt_fx_swing_v3.py` (`--phase stage2-3-is`) & `tests/test_qt_fx_swing_v3.py`
- Output: `03-quant-backtester/reports/qt_fx_swing_v3_stage2_3_is.json` & `diagnostic` entries in `experiment_registry_v3.jsonl` (`N_v3` selection unchanged!)

- [ ] **Step 1: Export `2020–2022` IC Markets + `2020–2023` Pepperstone `H1` real ticks on all 3 FX pairs (`hasMore == false`, `currency == "USD"`, `expected_provider` verified!)**
- [ ] **Step 2: Implement & run `--phase stage2-3-is`:**
  1. Authoritative IC Markets `2020–2023` real-tick 3-pair FX Cross-Pair Rule 0 check (with per-pair `1×`/`2×` + `0.8`/`1.6 bps/night` swap overlay!).
  2. Dynamic `27`-cell G3 `±20%` plateau (`sl_atr_mult` × `max_chase_atr` × winning exit axis; `>= 75%` cells `PF >= 1.15`).
  3. **Stage 3 (`Triad` vs `Duo`) Pre-Registered 2-Option IS Comparison** on IC Markets IS + Pepperstone IS sanity check (`PropSimulator` with `use_trade_risk_usd=True, span_multiday_overlaps=True, aggregate_overlapping_mae=True, conservative_missing_mae=True`):
     - **Triad:** `NQ 0.50% + ES 0.50% + USDJPY/EURUSD/GBPUSD 0.25%` (`max_open = 1.75% <= 2.0%`)
     - **Duo:** `NQ 0.50% + USDJPY/EURUSD/GBPUSD 0.35%` (`max_open = 1.55% <= 2.0%`)
     - Deterministically freeze **1** winning portfolio (higher `1×` IS Sharpe among passing candidates). **Hard Gate:** If neither passes IS (`500d` G4 `>= 85%`, `2× PF >= 1.15`, G7 `<= 60%`, `30d` inactivity `<= 5%`), STOP cleanly before Task 7!
- [ ] **Step 3: Run full pytest suite and commit on `feat/qt-fx-swing-v3`**

---

### Task 7: Stage 4 Single-Shot `2024` WF & 5-Year (`2020–2024`) Multi-Broker Audit (`IC Markets` + `Pepperstone`)

*(Executed ONLY if Task 6 cleared Stage 2 & Stage 3!)*

**Files:**
- Create: `02-strategytune-algo/runs/st_v3_fx_2024_{usdjpy,eurusd,gbpusd}_{icmarkets,pepperstone}_trades.json`
- Modify: `03-quant-backtester/scripts/run_qt_fx_swing_v3.py` (`--phase stage4-wf`)
- Output: `qt_fx_swing_v3_5yr_multi_broker_audit.json` + interactive HTML & Markdown tear sheets for IC Markets & Pepperstone (`2020–2024`)

- [ ] **Step 1: Run ONE-SHOT `2024` IC Markets + Pepperstone real ticks on all 3 FX pairs (zero edits after seeing `2024`!)**
- [ ] **Step 2: Implement & run `--phase stage4-wf` evaluating G1–G7 + Strict Pooled G2 DSR (`N_v3 <= 9` AND full pooled `N_v1+v2+v3 <= 96` >= 0.95!) + `500d`/`1000d` Prop MC + multi-asset daily correlation matrix + tear sheets (`OOS = 0` across all 3 registries!)**
- [ ] **Step 3: Run full pytest suite and commit on `feat/qt-fx-swing-v3`**

---

### Task 8: Documentation (`experiment-log.md` §14 & `README.md`) & Full Verification

**Files:**
- Modify: `01-ny-amdx-strategy-spec/docs/experiment-log.md` (append §14 `QT-FX-Swing v3` + clarify §13.1 `DD 3.08%` vs `2.89%` note)
- Modify: `README.md`

- [ ] **Step 1: Append §14 with penny-exact `USD` numbers, verifiable `file:///` links, and honest go/no-go verdict (`2025–2026` Locked OOS STILL 100% SEALED), and update `README.md`**
- [ ] **Step 2: Run full fresh `.\.venv\Scripts\pytest tests -v` confirming zero failures and zero warnings**
- [ ] **Step 3: Commit docs on `feat/qt-fx-swing-v3`**
