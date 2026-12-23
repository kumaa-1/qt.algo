# QT-Specialist v2.1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port `ES QT-Q1X` (`q1x_02_with_tdo`) to StrategyTune TypeScript (`QT-Q1X Strategy v1`), harden per-leg cluster jitter in `PropSimulator`, verify `ES QT-Q1X` + `NQ NY-AMDX v8` (`QT-Specialist v2.1`) on authoritative `2020–2023` IC Markets real ticks and G3 IS plateau, and (ONLY if IS clears) execute a single-shot `2024` WF + 5-year (`2020–2024`) multi-broker (`IC Markets` + `Pepperstone`) validation keeping `2025–2026` Locked OOS 100% sealed.

**Architecture:** Leave `NY AMDX Strategy v8` (`st_i5_d1atr015_2020..2024_*`) untouched and reuse its 10 verified real-tick exports cleanly. Add per-leg cluster jitter (`day_cluster_size`) to `prop_simulator.py`, implement a 1:1 causal TypeScript port of `QtQ1xStrategy` (`historyBars: 1200`), verify Tier-2 Python↔StrategyTune parity on `2023`, gate `2024` WF behind authoritative `2020–2023` IC Markets IS + G3 plateau + IS Portfolio G4/G7/inactivity, then run single-shot `2024` WF + 5Y multi-broker tear sheets (`experiment_registry_v2.jsonl` `diagnostic` runs only; `N_v2` stays frozen at `17`).

**Tech Stack:** Python 3.11 (`pandas`, `numpy`, `scipy`, `plotly`, `pytest`), StrategyTune Cloud TypeScript Engine (M15 bars / real ticks), Git (`projects/.git` -> `https://github.com/kumaa-1/qt.algo`).

**Spec:** [2026-12-23-qt-specialist-v2-1-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2026-12-23-qt-specialist-v2-1-design.md)

## Global Constraints

- **Locked OOS Seal:** `2025-01-01..2026-12-20` MUST remain 100% untouched (`oos_run_count() == 0` in BOTH `experiment_registry.jsonl` and `experiment_registry_v2.jsonl`).
- **Workspace & Git Boundary:** All edits and commits live exclusively inside `c:\Users\Admin\Downloads\Project 1\projects\` (on a dedicated feature branch `feat/qt-specialist-v2-1`). Never touch `c:\Users\Admin\Downloads\Project 1\.git`.
- **v1 & Trial Budget Preservation:** NEVER modify `NY AMDX Strategy v8`, `ny_amdx.py`, or `reports/experiment_registry.jsonl`. NEVER add new `selection` trials in `experiment_registry_v2.jsonl` (`N_v2` stays frozen at `17`; all v2.1 runs are `diagnostic`). All `84` existing pytest tests MUST stay green.
- **100% Dimensionless Scaling in `QT-Q1X Strategy v1`:** Zero static point constants; all thresholds scale strictly off causal completed-QT-day `Daily ATR(14)`.
- **Zero `2024` WF Peeking Before IS Clears:** Task 4 MUST NOT run any `2024` `S&P 500` backtest unless Task 3 clears ALL IS gates (`ES` real-tick IS + G3 plateau + combined IS G4/G7/inactivity).
- **Currency & News-Rule Transparency:** Quote `USD` explicitly on all StrategyTune monetary metrics; explicitly disclose per-leg `±5m` news counts (`ES = 0`, `NQ v8` disclosed for news-permissive/Swing prop tier) on every report and tear sheet.

## Review Focus

1. **Multi-Leg Concurrent Cluster Jitter Understatement:** When `k` overlapping legs collapse into 1 `_DayPool` slot, applying only `1× cost_jitter_r` understates execution-cost variance -> pinned by `test_concurrent_cluster_scales_cost_jitter_by_leg_count` in **Task 1**.
2. **TypeScript `18:00 NY` QT-Day Rollover & DST Alignment in `QT-Q1X Strategy v1`:** Reproducing the exact `qt_q1x.py` `nyMinOfDay >= 1080` guard and `getUsEasternOffset` DST calendar so 24h IC Markets ticks never silently suppress Q1 boxes -> pinned by `test_qt_q1x_tier2_2023_icmarkets_parity_and_news_safety` in **Task 2**.
3. **StrategyTune `QT-Q1X` Entry-Bar Execution & Fixed Starting-Balance Sizing:** Next-bar market entry (`onBarOpen` / immediate closed-bar order) must re-size `quantity` off actual entry fill distance `|fill - slPrice|` (`startingBalance * baseRiskPct / 100 / slDist`) and avoid `13:45` FOMC / `12:45` early-close / `15:45` EOD overnight holds -> pinned by `test_qt_q1x_tier2_2023_icmarkets_parity_and_news_safety` in **Task 2**.
4. **Pooled `v1 + v2` DSR Dispersion Accuracy:** Pooled `N = 87` (`70 + 17`) DSR MUST compute empirical trial Sharpe std across the union of `selection` entries from BOTH `experiment_registry.jsonl` and `experiment_registry_v2.jsonl` (not reusing `v1`-only or `v2`-only std) -> pinned by `test_pooled_v1_v2_empirical_sr_std` in **Task 3**.
5. **Symmetric Multi-Broker Cost Overlay (`SP500` vs `NAS100`):** When applying `1×` / `2×` StrategyTune overlays (`CostModel.apply_cost_overlay_to_trades`), `ES` trades MUST use `cost_config_for_symbol("SP500")` and `NQ` trades MUST use `cost_config_for_symbol("NAS100")` BEFORE merging in `PortfolioSimulator` (never applying `NAS100` spreads/commissions to `SP500`!) -> pinned by `test_per_symbol_cost_overlay_before_portfolio_merge` in **Task 3**.

---

## File Map

| File | Responsibility |
| :--- | :--- |
| `03-quant-backtester/quant_lab/config.py` & `quant_lab/strategies/qt_q1x.py` | Add backward-compatible `target_rr_override: float | None = None` on `QtQ1xConfig` so G3 plateau can test continuous `±20%` RR `[1.6, 2.0, 2.4]` cleanly. |
| `03-quant-backtester/quant_lab/validation/prop_simulator.py` | Track `day_cluster_size` in `_DayPool` and sum `k` independent `cost_jitter_r` draws per concurrent cluster when `aggregate_overlapping_mae=True`. |
| `03-quant-backtester/tests/test_portfolio_and_concurrent_mae.py` | Add cluster-size jitter scaling unit test. |
| `02-strategytune-algo/strategies/qt_q1x_strategy/index.ts` | 1:1 causal StrategyTune TypeScript port of `QtQ1xStrategy` (`historyBars: 1200`). |
| `02-strategytune-algo/strategies/qt_q1x_strategy/metadata.json` | StrategyTune schema & default inputs (`q1x_02_with_tdo` presets, `historyBars: 1200`). |
| `02-strategytune-algo/runs/st_v2_q1x_{2020..2024}_sp500_{icmarkets,pepperstone}_trades.json` | Authoritative real-tick StrategyTune trade exports (`2020–2023` IC in Tasks 2–3; `2024` IC + `2020–2024` Pep in Task 4 ONLY if Task 3 passes!). |
| `03-quant-backtester/tests/test_qt_q1x_parity.py` | Tier-2 `2023` IC Markets Python↔StrategyTune parity & `0` news-violation test for `QT-Q1X Strategy v1`. |
| `03-quant-backtester/scripts/run_qt_specialist_v2_1.py` | CLI orchestrating `--phase is-gate` (Task 3: `ES` real-tick IS + G3 plateau + IS portfolio G4/G7/inactivity) and `--phase wf-audit` (Task 4: 5Y IC & Pepperstone G1–G7, pooled DSR, HTML/MD tear sheets). |
| `03-quant-backtester/tests/test_qt_specialist_v2_1.py` | Unit tests for pooled `v1 + v2` DSR dispersion, per-symbol cost overlay prior to merge, IS gate evaluator, and OOS lock enforcement. |
| `01-ny-amdx-strategy-spec/docs/experiment-log.md` & `README.md` | Append §13 (`QT-Specialist v2.1` validation) and refresh project snapshot (Task 5). |

---

### Task 1: Per-Leg Cluster Jitter Hardening in `PropSimulator` & Continuous RR Override on `QtQ1xConfig`

**Files:**
- Modify: `03-quant-backtester/quant_lab/validation/prop_simulator.py:60-245, 310-325, 425-445`
- Modify: `03-quant-backtester/quant_lab/config.py:98-120`
- Modify: `03-quant-backtester/quant_lab/strategies/qt_q1x.py:155-175`
- Test: `03-quant-backtester/tests/test_portfolio_and_concurrent_mae.py`

**Interfaces:**
- Consumes: Existing `_DayPool`, `_build_day_pool`, `PropSimulator._simulate_challenge`, `PropSimulator._simulate_funded`, `QtQ1xConfig`, `QtQ1xStrategy`.
- Produces:
  - `_DayPool.day_cluster_size: np.ndarray` (int32 count of constituent trades in each slot; `1` for every active slot when `aggregate_overlapping_mae=False`, `len(cluster)` when `True`).
  - `_sample_cluster_jitter(rng: np.random.Generator, cluster_sizes: np.ndarray, cost_jitter_r: float) -> np.ndarray` (when `max(cluster_sizes) == 1`, calls exact single `rng.uniform(-cost_jitter_r, cost_jitter_r, size=n)` preserving bit-for-bit v1 RNG sequence; for `k > 1`, sums `k` independent `uniform(-cost_jitter_r, cost_jitter_r)` draws per slot!).
  - `QtQ1xConfig.target_rr_override: float | None = None` (when set and `> 0.0`, overrides `exit_mode` target RR cleanly in `QtQ1xStrategy` for continuous `±20%` G3 plateau sweeps; default `None` preserves 100% existing behavior).

- [ ] **Step 1: Write failing tests `test_concurrent_cluster_scales_cost_jitter_by_leg_count` and `test_qt_q1x_target_rr_override_continuous` in `03-quant-backtester/tests/test_portfolio_and_concurrent_mae.py`**
  - Verify `_build_day_pool(..., aggregate_overlapping_mae=True)` stores `day_cluster_size == 2` for 2 overlapping trades and `1` for non-overlapping trades.
  - Verify `_sample_cluster_jitter` with `cluster_sizes = np.full(20_000, 2)` has empirical std `≈ sqrt(2) * (jitter / sqrt(3))` and max abs `> 1.5 * jitter` (proving `> 1×` jitter span!), while `cluster_sizes = np.ones(n, dtype=np.int32)` produces bit-for-bit identical draws to `rng.uniform(-jitter, jitter, size=n)`.
  - Verify `QtQ1xConfig(target_rr_override=1.6)` emits `target_rr == pytest.approx(1.6)` and invalid `<= 0` raises `ValueError`.
- [ ] **Step 2: Run RED test (`.\.venv\Scripts\pytest tests/test_portfolio_and_concurrent_mae.py -k "jitter or target_rr_override" -v`)**
- [ ] **Step 3: Implement `day_cluster_size` + `_sample_cluster_jitter` in `prop_simulator.py` and `target_rr_override` in `config.py` / `qt_q1x.py`**
- [ ] **Step 4: Run full pytest suite (`.\.venv\Scripts\pytest tests -v`) — expected `86 passed`, zero warnings**
- [ ] **Step 5: Commit on `feat/qt-specialist-v2-1`**

---

### Task 2: StrategyTune TypeScript Port of `QT-Q1X Strategy v1` & `2023` Parity Test

**Files:**
- Create: `02-strategytune-algo/strategies/qt_q1x_strategy/index.ts`
- Create: `02-strategytune-algo/strategies/qt_q1x_strategy/metadata.json`
- Create: `02-strategytune-algo/runs/st_v2_q1x_2023_sp500_icmarkets_trades.json`
- Test: `03-quant-backtester/tests/test_qt_q1x_parity.py`

**Interfaces:**
- Consumes: `quant_lab/strategies/qt_q1x.py` (canonical 1:1 spec), `US_EARLY_CLOSE_DATES` from `sessions.py`, `CPI_DATES`/`NFP_DATES`/`FOMC_DATES` from `macro_calendar.py`, StrategyTune MCP (`get_knowledge("about-strategytune")`, `get_knowledge("writing-strategies")`, `save_script`, `run_backtest`, `get_session_trades`).
- Produces:
  - Compiled cloud script **`QT-Q1X Strategy`** (`v1`, `valid: true`, `historyBars: 1200`, `script_id` recorded in report) with inputs: `boxBars` (`2`), `minBoxAtr` (`0.06`), `maxBoxAtr` (`0.35`), `tdoFilter` (`"none" | "with_tdo"`, default `"with_tdo"`), `slAnchor` (`"box_opposite" | "box_mid"`, default `"box_opposite"`), `slBufferAtr` (`0.005`), `minSlAtr` (`0.03`), `maxSlAtr` (`0.30`), `exitMode` (`"rr_1_5" | "rr_2_0" | "time_eod"`, default `"rr_2_0"`), `managementMode` (`"set_and_forget" | "be_1r"`, default `"set_and_forget"`), `baseRiskPct` (`0.50`), `maxTradesPerDay` (`1`), `entryEndMinNy` (`720`), `eodFlatMinNy` (`945`), `earlyCloseEod` (`true`), `macroBlackoutMode` (`"none" | "window_flat"`, default `"window_flat"`).
  - `st_v2_q1x_2023_sp500_icmarkets_trades.json` + Tier-2 parity test proving `<= 10%` trade-count diff vs Python on `2023` `S&P 500`, `>= 85%` entry-timestamp match within `1` bar, and `0` news-window violations (`window_min=5`).

- [ ] **Step 1: Read StrategyTune MCP `get_knowledge("about-strategytune")` and `get_knowledge("writing-strategies")`, author `index.ts` + `metadata.json` (`historyBars: 1200`), and register/compile via `save_script` (`valid: true`)**
  - Match `qt_q1x.py` bar-for-bar: causal `Daily ATR(14)` over completed QT days (`18:00..17:59 NY`), `nyMinOfDay >= 1080` rollover guard, `09:30`/`09:45` Q1 box accumulation, directional 1-shot consumption before downstream filters, fixed starting-balance sizing (`Math.floor(qty * 10 + 1e-9) / 10` or instrument step matching `ny_amdx_strategy/index.ts`), `08:15`/`13:45` `MACRO_FLAT`, `12:45` early-close `EOD_FLAT`, `15:45` normal `EOD_FLAT`, and `be_1r` tick management.
- [ ] **Step 2: Run `2023-01-01..2023-12-30` IC Markets `S&P 500` real-tick backtest (`q1x_02_with_tdo`, `baseRiskPct=0.50`, `$100,000 USD`), export `st_v2_q1x_2023_sp500_icmarkets_trades.json` via `get_session_trades`**
- [ ] **Step 3: Write `tests/test_qt_q1x_parity.py` asserting Tier-2 parity (`<= 10%` trade-count diff, `>= 85%` timestamp match within 15m, `0` news violations, zero overnight/holiday holds) and verify GREEN (`pytest tests/test_qt_q1x_parity.py -v`)**
  - If trade diff `> 10%`, diagnose exact first divergent trade between Python & StrategyTune, fix the TS parity discrepancy (re-save `v2` if needed), and re-run `2023` until parity clears `<= 10%`!
- [ ] **Step 4: Run full pytest suite and commit on `feat/qt-specialist-v2-1`**

---

### Task 3: Authoritative `2020–2023` IS Real-Tick Audit (`ES QT-Q1X v1`), G3 `±20%` IS Plateau & Combined IS Portfolio Gate

**Files:**
- Create: `02-strategytune-algo/runs/st_v2_q1x_{2020,2021,2022}_sp500_icmarkets_trades.json`
- Create: `03-quant-backtester/scripts/run_qt_specialist_v2_1.py` (`--phase is-gate`)
- Create: `03-quant-backtester/reports/qt_specialist_v2_1_is_gate.json`
- Modify (append `diagnostic` entries ONLY): `03-quant-backtester/reports/experiment_registry_v2.jsonl` (`N_v2` selection count MUST remain `17`, `oos_run_count() == 0`)
- Test: `03-quant-backtester/tests/test_qt_specialist_v2_1.py`

**Interfaces:**
- Consumes: `st_v2_q1x_2020..2023_sp500_icmarkets_trades.json`, saved `st_i5_d1atr015_2020..2023_icmarkets_trades.json`, `CostModel.apply_cost_overlay_to_trades` (applied PER SYMBOL before merge: `SP500` cost config on `ES`, `NAS100` cost config on `NQ`!), `PortfolioSimulator`, `PropSimulator(..., aggregate_overlapping_mae=True, conservative_missing_mae=True)`, `run_sensitivity_grid`, `ExperimentRegistry` (`v1` read-only + `v2` diagnostic).
- Produces:
  - `compute_pooled_v1_v2_sr_stats(v1_path: Path, v2_path: Path) -> dict[str, Any]` (`n_total_selection`, `empirical_sr_std`, `oos_total`)
  - `apply_per_symbol_overlay(leg_trades: dict[str, list[TradeRecord]], *, stress_multiplier: float) -> dict[str, list[TradeRecord]]` (uses `include_spread=(stress_multiplier > 1.0)` so `1×` StrategyTune real ticks do NOT double-charge recorded bid/ask spread, while `2×` adds `1×` extra session spread + `2×` commission & slippage!)
  - `run_is_gate(...)` evaluating `ES` real-tick IS standalone, `ES` G3 `±20%` plateau (`27`-cell box/SL grid + `target_rr_override` `[1.6, 2.0, 2.4]` check, `pf_pass_threshold=1.15`), and combined `ES QT-Q1X v1 + NQ NY-AMDX v8` IS real-tick portfolio (`0.35% / 0.50% / 0.65%` diagnostic sizing sweep -> freeze **1** final `risk_pct`!).

- [ ] **Step 1: Write failing unit tests in `03-quant-backtester/tests/test_qt_specialist_v2_1.py` (RED)**
  - `test_pooled_v1_v2_empirical_sr_std`: verifies pooled `N_total = N_v1 + N_v2` and empirical std across union of both JSONLs without modifying `v1`.
  - `test_per_symbol_cost_overlay_before_portfolio_merge`: verifies `ES` leg receives `SP500` overlay while `NQ` leg receives `NAS100` overlay prior to `PortfolioSimulator.merge`.
  - `test_is_gate_blocks_wf_when_es_or_g3_or_g4_fails`: verifies strict gate logic & `OOSLockError` enforcement.
- [ ] **Step 2: Run RED test (`.\.venv\Scripts\pytest tests/test_qt_specialist_v2_1.py -v`)**
- [ ] **Step 3: Export `2020`, `2021`, `2022` IC Markets `S&P 500` real-tick runs via StrategyTune `run_backtest` + `get_session_trades` (`st_v2_q1x_{2020,2021,2022}_sp500_icmarkets_trades.json`)**
- [ ] **Step 4: Implement `--phase is-gate` in `scripts/run_qt_specialist_v2_1.py` and run `.\.venv\Scripts\python.exe scripts/run_qt_specialist_v2_1.py --phase is-gate`**
  - Verify `N_v2 == 17` (`selection` unchanged!), `v1` untouched, `oos_run_count() == 0`, `ES` news violations `== 0`, exact per-leg news disclosure printed.
  - **Hard Decision Gate:** Only proceed to Task 4 if `ES` real-tick IS clears standalone, G3 clears `>= 75%`, AND combined IS portfolio clears `500d` G4 + G7 + `<= 5%` inactivity! If IS fails, STOP here, skip Task 4, log §13 falsification in Task 5, and consult the user!
- [ ] **Step 5: Run full pytest suite and commit on `feat/qt-specialist-v2-1`**

---

### Task 4: Single-Shot `2024` WF & 5-Year (`2020–2024`) Multi-Broker Validation (`IC Markets` + `Pepperstone`)

*(Executed ONLY if Task 3 IS Gate PASSED!)*

**Files:**
- Create: `02-strategytune-algo/runs/st_v2_q1x_2024_sp500_icmarkets_trades.json`
- Create: `02-strategytune-algo/runs/st_v2_q1x_{2020,2021,2022,2023,2024}_sp500_pepperstone_trades.json`
- Modify: `03-quant-backtester/scripts/run_qt_specialist_v2_1.py` (`--phase wf-audit`)
- Output:
  - `03-quant-backtester/reports/qt_specialist_v2_1_5yr_multi_broker_audit.json`
  - `03-quant-backtester/reports/qt_specialist_v2_1_ic_markets_5yr_2020_2024.{html,md}`
  - `03-quant-backtester/reports/qt_specialist_v2_1_pepperstone_5yr_2020_2024.{html,md}`

**Interfaces:**
- Consumes: Frozen `risk_pct` from Task 3, all `2020–2024` IC Markets & Pepperstone exports for BOTH `ES QT-Q1X v1` and `NQ NY-AMDX v8`, `evaluate_promotion_gates`, `generate_tearsheet`, `compute_pooled_v1_v2_sr_stats`.
- Produces: Complete 5-year (`2020–2024`) + standalone `2024` WF multi-broker scorecard (G1, G2 on both `N_v2=17` and pooled `N=87`, G3, G4 `500d`/`1000d` with concurrent MAE + per-leg jitter, G5 `2×`, G6 IC vs Pepperstone parity, G7 `MaxYrShare`, 30-day inactivity, and explicit per-leg `±5m` news disclosure) + interactive HTML/MD tear sheets (`OOS = 0` strictly!).

- [ ] **Step 1: Run ONE-SHOT `2024` IC Markets + `2020–2024` Pepperstone `S&P 500` real-tick backtests on `QT-Q1X Strategy v1` and save trade JSONs (if StrategyTune daily compute quota runs out mid-way, save completed files cleanly and report BLOCKED with quota reset time!)**
- [ ] **Step 2: Implement `--phase wf-audit` in `scripts/run_qt_specialist_v2_1.py` and run `.\.venv\Scripts\python.exe scripts/run_qt_specialist_v2_1.py --phase wf-audit`**
  - Verify `OOS = 0` across both registries, `N_v2 = 17` selection unchanged, `v1` registry unchanged, and all monetary metrics quoted explicitly in `USD`.
- [ ] **Step 3: Commit exports, `--phase wf-audit`, JSON audit, and HTML/MD tear sheets on `feat/qt-specialist-v2-1`**

---

### Task 5: Documentation (`experiment-log.md` §13 & `README.md`) & Full Verification

**Files:**
- Modify: `01-ny-amdx-strategy-spec/docs/experiment-log.md` (append §13 `QT-Specialist v2.1` + fix minor `tdomr_06_be1r` `0.002 -> 0.001` and London spread `p50=0.5` note from prior review)
- Modify: `README.md`

- [ ] **Step 1: Append §13 (`QT-Specialist v2.1` IS Gate, G3 Plateau, Single-Shot `2024` WF & 5Y Multi-Broker Audit, Pooled DSR, and News-Permissive Account Disclosure) to `experiment-log.md` and update `README.md`**
- [ ] **Step 2: Run full fresh pytest suite (`.\.venv\Scripts\pytest tests -v`) confirming zero failures and zero warnings**
- [ ] **Step 3: Commit docs on `feat/qt-specialist-v2-1`**
