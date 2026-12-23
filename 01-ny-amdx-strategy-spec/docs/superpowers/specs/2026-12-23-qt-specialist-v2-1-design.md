# QT-Specialist v2.1 Design Specification — Uncorrelated Specialist Portfolio (`ES QT-Q1X` + `NQ NY-AMDX v8`)

**Date:** 2026-12-23  
**Repository:** `projects/` (GitHub: `https://github.com/kumaa-1/qt.algo`, branch `main`)  
**Status:** Approved by User — Implementation Plan Ready  
**Locked OOS Guard:** `2025-01-01..2026-12-20` remains **100% SEALED** (`oos_run_count() == 0` across both `experiment_registry.jsonl` and `experiment_registry_v2.jsonl`).

---

## 1. Intent & Why

Stage 1 Python IS (`2020–2023`, `N_v2 = 17`) cleanly falsified Sleeve B (`QT-TDO-MR`) and revealed an unexpected mirror-image specialization between the two US equity indices:
- **`S&P 500` (`ES`) — `QT-Q1X` (`q1x_02_with_tdo`):** Opening-range breakout continuation aligned with `TDO` cleared all 5 Rule 0 criteria standalone on `S&P 500` (`1× PF 1.404`, `2× PF 1.196`, `283` trades = `71/yr`, `4/4` positive years `2020–2023`, `0` news violations) while failing on `Nasdaq 100`.
- **`Nasdaq 100` (`NQ`) — `NY AMDX v8` (`i5_d1atr_015`):** HTF-sweep manipulation-reversal cleared `5Y` real ticks on `Nasdaq 100` (`IC 1× PF 1.841`, `Pep 1× PF 1.682`, `5/5` IC pos yrs) while failing on `S&P 500` and suffering `63%` 30-day inactivity breach odds alone.
- **Portfolio Synergy (`2020–2023` Python IS Recon):** Combining both specialist sleeves yields **`-0.074` daily PnL correlation**, jumping Sharpe to **`1.835`** (`428` trades = `107/yr`), collapsing 30-day inactivity from `63%` to **`0.4%`** (`maxGap = 27d`), and clearing **`500d` G4 (`93.5%` pass, `1.5%` blowup)** under concurrent overlapping MAE!

**Goal:** Port `ES QT-Q1X` (`q1x_02_with_tdo`) to StrategyTune TypeScript (`QT-Q1X Strategy v1`), harden multi-leg cluster jitter in `PropSimulator`, verify `ES QT-Q1X` standalone on authoritative IC Markets `2020–2023` IS real ticks + G3 `±20%` IS plateau, and (ONLY if IS clears) run a single-shot `2024` WF + full 5-year (`2020–2024`) multi-broker (`IC Markets` + `Pepperstone`) audit of the combined `QT-Specialist v2.1` portfolio.

---

## 2. Approaches Considered & User Decision

| Approach | Summary | Tradeoff | Decision |
| :--- | :--- | :--- | :--- |
| **1. News-Safe Both Legs (`NQ v9 window_flat` + `ES QT-Q1X v1`)** | Port `ES QT-Q1X` AND upgrade `NY AMDX Strategy` to `v9` with `macroBlackoutMode="window_flat"` (`0` news violations on both legs; IS `SR 1.719`, `500d` pass `90.5%`). | Meets strict `±5m` news-restricted funded accounts, but requires re-porting & re-running 10 `NQ` real-tick backtests. | Not selected |
| **2. News-Permissive `NQ v8` + News-Safe `ES QT-Q1X v1` (Chosen)** | Reuse already-validated `2020–2024` `NQ NY-AMDX v8` real-tick exports (`st_i5_d1atr015_*`) as-is, and port ONLY `ES QT-Q1X v1` (`0` news violations on `ES`). | Zero `NQ` StrategyTune compute spend, leaves `v8` untouched, highest IS Sharpe (`1.835`); **target prop account MUST allow news holding** (e.g., FTMO Swing / news-permissive funded tier — `NQ v8` has `8` IS trades inside `±5m` CPI/NFP/FOMC, explicitly disclosed on all tear sheets). | **SELECTED BY USER** |

---

## 3. Goals, Non-Goals & Constraints

### Goals
- **Per-Leg Cluster Jitter Hardening (`prop_simulator.py`):** Track `day_cluster_size` in `_DayPool` so `aggregate_overlapping_mae=True` applies `k` independent `cost_jitter_r` draws per concurrent multi-leg cluster (keeping `aggregate_overlapping_mae=False` bit-for-bit identical for v1).
- **1:1 StrategyTune Port of `QT-Q1X Strategy v1` (`02-strategytune-algo/strategies/qt_q1x_strategy/`):** Exact causal mirror of `qt_q1x.py` (`historyBars: 1200`, completed-QT-day `Daily ATR(14)`, `18:00 NY` rollover guard, directional 1-shot consumption, `US_EARLY_CLOSE_DATES` `12:45 NY` flatten, `CPI/NFP/FOMC` `13:45 NY` pre-flatten, `15:45 NY` normal EOD flat, zero static point constants).
- **Strict IS Gate Before `2024` WF:** `ES QT-Q1X v1` must pass `2020–2023` IC Markets real ticks (`1× PF >= 1.25`, `2× PF >= 1.10`, `>= 3/4` pos yrs, `>= 50` tr/yr, `0` news violations) AND G3 `±20%` continuous IS plateau (`>= 75%` cells `PF >= 1.15`), and the combined `QT-Specialist` IS portfolio must clear `500d` G4 (`>= 85%` pass, `<= 15%` blowup, `< 15%` funded blowup), G7 (`<= 60%`), and `<= 5%` 30-day inactivity BEFORE touching `2024` WF.
- **Single-Shot `2024` WF & Full 5-Year (`2020–2024`) Multi-Broker Audit:** Run one-shot `2024` real-tick WF on `S&P 500` across IC Markets & Pepperstone (plus `2020–2023` Pepperstone `S&P 500`), evaluate combined `G1–G7`, report BOTH `registry_v2` (`N_v2 = 17`) empirical DSR AND conservative pooled `v1 + v2` (`N = 87`) empirical DSR, and generate interactive HTML + Markdown tear sheets.

### Non-Goals & Anti-Goals
- Do **not** modify `NY AMDX Strategy v8` (`02-strategytune-algo/strategies/ny_amdx_strategy/`), `ny_amdx.py`, `experiment_registry.jsonl`, or any existing `84` pytest tests.
- Do **not** run any new selection parameter searches on `ES` or `NQ` (`N_v2` selection count remains frozen at `17`; all v2.1 runs are `diagnostic` verification / plateau / sizing audits).
- Do **not** touch `2025–2026` Locked OOS (`oos_run_count() == 0` strictly enforced).
- Explicit **News-Rule Transparency:** Never claim `0` news violations for the combined portfolio when `NQ v8` has `±5m` news fills — report per-leg (`ES = 0`, `NQ = K`) and combined news-window trade counts explicitly on every report and tear sheet!

---

## 4. Exact Pre-Registered Validation Criteria (`QT-Specialist v2.1`)

| Gate | Requirement | Notes |
| :--- | :--- | :--- |
| **IS Standalone (`ES QT-Q1X v1`, `2020–2023` IC Real Ticks)** | `1× PF >= 1.25`, `2× PF >= 1.10`, `>= 3/4` pos yrs, `>= 200` trades (`50/yr`), `0` news violations, `<= 10%` PY↔ST trade diff on `2023` | Hard gate before `2024` WF! |
| **G3 Plateau (`ES QT-Q1X`, `2020–2023` Python IS)** | `>= 75%` cells `PF >= 1.15` across `min_box_atr [0.048/0.060/0.072]` × `max_box_atr [0.28/0.35/0.42]` × `max_sl_atr [0.24/0.30/0.36]` (`27` cells) + `target_rr [1.6/2.0/2.4]` sensitivity check | `NQ v8` already cleared `100%` G3 (`54/54`). |
| **G1 / G5 (`2020–2024` Combined Real Ticks)** | `1× PF >= 1.25`, `2× PF >= 1.15` on BOTH IC Markets and Pepperstone | `0.50%/leg` (or frozen IS sizing tier). |
| **G2 Empirical DSR (`2020–2024`)** | Report BOTH `registry_v2` (`N_v2 = 17`) AND pooled `v1 + v2` (`N = 87`, empirical dispersion across both registries) | Target `>= 0.95`! |
| **G4 Prop MC (`500d` & `1000d`, Concurrent MAE + Per-Leg Jitter)** | `500d` Pass `>= 85%`, Blowup `<= 15%`, Funded Trailing Blowup `< 15%` (`conservative_missing_mae=True, aggregate_overlapping_mae=True`) | Tested across `0.35% / 0.50% / 0.65%` per leg. |
| **G6 Multi-Broker Parity (`2020–2024`)** | `<= 10%` IC vs Pepperstone trade-count diff on BOTH `ES` and combined portfolio, both `1× PF >= 1.25` | `NQ v8` already at `1.2%` diff. |
| **G7 & Inactivity / News Disclosure** | `MaxYrShare <= 60%`, `30d` inactivity breach `<= 5%`, explicit per-leg `±5m` news count (`ES = 0`, `NQ` disclosed for Swing/news-permissive prop tier) | `2025–2026` OOS stays 100% SEALED. |
