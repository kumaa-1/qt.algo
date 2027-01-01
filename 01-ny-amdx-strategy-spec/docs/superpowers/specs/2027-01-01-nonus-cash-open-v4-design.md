# Non-US Cash-Open Expansion `v4` (`STOXX50` + `NK225` + `FTSE100`) — Design Specification

- **Date:** `2027-01-01`
- **Status:** Approved by User (`2027-01-01`) — Moving to Implementation Plan
- **Iteration:** `12` (`v4` — fresh structural & geographic hypothesis after `v2.1` OOS `FAIL` and Iteration 11 Forensic Regime Study)
- **Registry:** `projects/03-quant-backtester/reports/experiment_registry_v4.jsonl` (**strictly isolated** from `v1`, `v2`, `v3`)

---

## 1. Intent & Why

Our Iteration 10 single-shot `2025–2026` Locked OOS test falsified `QT-Specialist v2.1` (`ES QT-Q1X v1 + NQ NY-AMDX v8`: IC Markets `1× PF 0.902`, Pepperstone `1× PF 0.841`), and our Iteration 11 zero-retuning Forensic Regime Study proved the failure was **within-regime alpha collapse** on US-index NY-session breakouts/iFVGs alongside rising US overnight move share (`40.0% → 46.3%`, `p = 0.0005`) and falling US RTH Kaufman efficiency (`p = 0.0080` / `0.0270`). Meanwhile, Iteration 8 (`QT-FX-Swing v3`) proved that multi-day overnight FX holding gets wiped out by overnight swap (`+35.19R` ex-swap → `-7.42R` net on `fx_06_rr30`).

**`v4` tests a clean, zero-swap, geographically diversified hypothesis:** Do **pure price-action cash-open expansion breakouts** work structurally across **non-US equity index cash opens** (`Euro Stoxx 50` in Europe, `Nikkei 225` in Tokyo, `FTSE 100` in London) with **zero overnight swap**, **strictly causal exchange-local clocks**, **a small pre-registered trial budget (`N_v4 = 12`)**, and **100% unspent `2025–2026` Locked OOS**?

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
1. **Strictly Intraday / Zero Overnight Swap:** Every position opens after its exchange's local cash-open range finalizes and flattens **strictly before** that exchange's local cash close (zero swap, zero weekend gap risk).
2. **Dual-Broker Coverage:** All three target indices carry full `2020–2026` tick coverage on both **`IC Markets`** and **`Pepperstone`** in StrategyTune:
   - `Euro Stoxx 50` (`EUR` quote currency, `cfd_index`)
   - `Nikkei 225` (`JPY` quote currency, `cfd_index`)
   - `FTSE 100` (`GBP` quote currency, `cfd_index`)
   *(Note: `DAX` is excluded because StrategyTune history starts `2021-09-19`; `Hang Seng 50` is excluded due to `HKD` conversion & midday lunch quirks.)*
3. **100% Dimensionless Causal Scaling:** Zero static point constants. Box compression gates, SL buffer, SL min/max bounds, and trend/session filters scale strictly off causal completed-local-day `Wilder ATR(14)`.
4. **Honest Multi-Market Falsification First (Rule 0):** Test a pre-registered `12`-config matrix on **`2020–2023` Python IS (`< 2024-01-01`)** across all 3 markets simultaneously. **At least `2` of `3` markets must clear standalone Rule 0 on the *same* config** before spending any StrategyTune cloud compute on TypeScript porting or unlocking `2024` WF.
5. **Preserve Unspent `2025–2026` Locked OOS:** Hard-block `>= 2025-01-01` in all Stage 1 staging, Python IS, and WF scripts (`OOS = 0` in `experiment_registry_v4.jsonl`).
6. **Institutional Validation Bar:** Report `PSR`, `MinTRL`, `N_eff`, `CPCV PBO`, `Romano-Wolf StepM`, random-entry timing baseline lift (`1,000` perms, week-clustered CI), `5%/10%` Swing Prop MC (`block10_t35`), AND both **`N_v4 = 12`** DSR and **grand pooled `N_all` DSR** (`v1=70 + v2=17 + v3=8 + v4=12 = 107`) honestly.

### Non-Goals
- No US indices (`NAS100`, `SP500`, `US30`) and no retuning of `v1`/`v2`/`v2.1`/`v3`.
- No overnight holds, no pyramiding/martingale, no external macro indicators or ML models.
- No live broker execution wiring.
- No `2025–2026` data staged or inspected during `v4` Stage 1–3.

### Anti-Goals (Failure Even If Backtest Shows Positive P&L)
- Promoting a single-market fluke (e.g., works only on `Nikkei 225` while failing `Euro Stoxx 50` & `FTSE 100`) — Rule 0 explicitly rejects single-market specialists for `v4`.
- Overwriting or altering `experiment_registry.jsonl`, `experiment_registry_v2.jsonl`, `experiment_registry_v3.jsonl`, or `bars_15m*.parquet`.
- Exceeding `N_v4 = 12` selection trials on `2020–2023` IS.
- No new `NK225` entries at or after `11:15 JST` (existing morning positions on the continuously trading Nikkei CFD may hold across the `11:30–12:30 JST` cash lunch break through `14:45 JST`), and never hold past Tokyo's pre-`2024-11-05` `15:00 JST` close.
- Relying on fragile costs that fail `2×` spread/slippage/commission stress.

---

## 3. Hard Constraints

1. **Git Boundary:** All code, specs, plans, fixtures, reports, and registries live strictly inside `projects/.git` (`origin` = `https://github.com/kumaa-1/qt.algo.git`). Never touch `c:\Users\Admin\Downloads\Project 1\.git`.
2. **Account Currency & Risk:** **`USD`** account currency, `$100,000 USD` starting balance, `0.25%` risk per leg in Stage 1 standalone/basket evaluation (portfolio max open risk `1.0%`, daily breaker `2.0%`; sizing tier checked at `0.25%` / `0.35%` / `0.50%` only if a config survives Rule 0 into WF/5Y).
3. **Locked OOS Guardrail:** Local staged M15 parquets (`bars_15m_stoxx50.parquet`, `bars_15m_nikkei225.parquet`, `bars_15m_ftse100.parquet`) are strictly filtered to **`ts_ms < date_to_utc_ms("2024-01-01")`** for Stage 1 IS (keeping `2024` WF and `2025–2026` Locked OOS untouched!).
   - *Design choice (`my call`):* Stage `2020–2023` (`< 2024-01-01`) first for Stage 1 IS rather than `2020–2024`, keeping both `2024` WF and `2025–2026` sealed AND cutting StrategyTune cloud staging compute by ~20%.
4. **StrategyTune Compute Reality:** Daily compute resets at `00:00 UTC`; `134 / 600s` used today (`466s` remaining on `2027-01-01`). Data staging uses lightweight `run_code` delta-encoded M15 exports (matching `stage_sp500_data.py`), which may span 1–2 compute days if needed.
5. **Prop-Firm Scope:** `5%/10%` Swing / news-permissive accounts (`ftmo_swing`, `fundednext_2step`) as primary evaluation scope, while also reporting `ftmo_strict` (`4%/8%`) for transparency. Note European/Tokyo indices are not directly exposed to `08:30 ET` US CPI/NFP during Asian/morning European opens (though `Euro Stoxx 50` & `FTSE 100` afternoon windows overlap `08:30 ET` = `13:30 UTC` / `14:30 CET` / `13:30 GMT` — explicitly audit `±5m` US/EU/UK/JP macro overlaps in Stage 2!).
6. **RFC 8259 JSON & Existing Test Suite:** All JSON outputs pass `_sanitize_json` (`allow_nan=False`), zero `"deflated_sharpe_ratio"` keys written to registries, and all existing `150` pytest tests must remain passing.

---

## 4. Exchange-Local Session Clocks & DST Rules (100% Causal)

Each market uses its own exact integer calendar clock (`civil_from_days`-style, zero external timezone library drift):

| Symbol | Local Timezone & DST Rule | Cash Open | Opening Range Box (M15) | Entry Window (Local) | Safe EOD Flat (Local) | Exchange-Local Day Rollover |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **`STOXX50`** (`Euro Stoxx 50`, `EUR`) | `CET/CEST` (`UTC+1` winter / `UTC+2` summer; EU DST = last Sun Mar `01:00 UTC` → last Sun Oct `01:00 UTC`) | `09:00` | `09:00` (`box_bars=1`) or `09:00–09:15` (`box_bars=2`) | After box through `12:30` (3.0–3.25h) | `17:00` (`30m` before `17:30` close) | `00:00 CET/CEST` |
| **`FTSE100`** (`FTSE 100`, `GBP`) | `GMT/BST` (`UTC+0` winter / `UTC+1` summer; UK DST = last Sun Mar `01:00 UTC` → last Sun Oct `01:00 UTC`) | `08:00` | `08:00` (`box_bars=1`) or `08:00–08:15` (`box_bars=2`) | After box through `11:30` (3.0–3.25h) | `16:00` (`30m` before `16:30` close) | `00:00 GMT/BST` |
| **`NK225`** (`Nikkei 225`, `JPY`) | `JST` (`UTC+9`, **no DST**) | `09:00` | `09:00` (`box_bars=1`) or `09:00–09:15` (`box_bars=2`) | After box through **`11:15`** (stops **before** `11:30–12:30` lunch break!) | **`14:45`** (safely before pre-`2024-11-05` `15:00 JST` close *and* post-`2024-11-05` `15:30 JST` close) | `00:00 JST` |

- **Causal `Daily ATR(14)` & Partial-Day Guard *(builder-check call)*:** Wilder 14-period ATR computed strictly across completed exchange-local days with `min_completed_day_bars = 4` before rolling a completed day into `Daily ATR(14)` or `PDC` (prevents Sunday/holiday micro-sessions from distorting ATR or `PDC`).
- **Curated Half-Day Closures *(builder-check call)*:** `local_sessions.py` includes curated `2020–2026` LSE half-days (Christmas Eve & New Year's Eve -> `12:15 GMT` safe flat, 15m before `12:30` close) and skips opening-range boxes whenever fewer than `box_bars` cash-open bars exist.
- **Exact Bar-Open & Filter Semantics *(builder-check call)*:** Matches `QtQ1xStrategy` 1:1 — `entry_end` is **exclusive** (`local_min < entry_end_local_min`: last signal bar `12:15` on `STOXX50` entering `12:30`, `11:15` on `FTSE100` entering `11:30`, `11:00` on `NK225` entering `11:15`). **`NK225` holds open morning positions continuously across `11:30–12:30 JST` through `14:45 JST` *(decided by user)*.** **`PDC`** = `close` of the last pre-flat M15 bar (`16:45` `STOXX50`, `15:45` `FTSE100`, `14:30` `NK225`).
- **Causal `LDO` (Local-Day Open):** First bar `open` of that exchange-local calendar day (`00:00` local, analogous to `TDO`).
- **`TradeRecord.qt_day_id` Semantics *(builder-check call)*:** Stores the **exchange-local calendar day id** (consistent with `local_sessions.py` and `BacktestSimulator` intraday breaker/accounting; all three exchanges' intraday sessions share matching calendar dates in `UTC`/`GMT/BST`/`CET/CEST`/`JST`).
- **Currency-Converted PnL in Python:** Because StrategyTune runs in `USD` account currency, Python `quant_lab` sizes risk in **`R` and `USD`** (`risk_usd = balance * risk_pct / 100`), applying spread/slippage/commission in **local index points** directly inside `R = (exit - entry - costs_pts) / sl_pts`. That makes per-trade R and `USD` P&L exact and dimensionless without needing FX conversion tables inside Python!

---

## 5. Transaction-Cost Presets (Conservative IC Markets / Prop Baseline)

Verify actual IC Markets live spread distributions on `Euro Stoxx 50`, `Nikkei 225`, and `FTSE 100` during Stage 1 data staging; use conservative defaults below unless live spreads prove *wider* (if wider, **raise** defaults to match reality — never lower them!):

| Symbol | Quote Currency | Typical Index Level (`2020–2023`) | Open Spread (pts) | Session Spread (pts) | Commission RT (pts) | Slippage / Side (pts) | Overnight Swap |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`STOXX50`** | `EUR` | `~3,300–4,500` | `2.0` | `1.5` | `0.3` | `0.5` | **`0.0` (intraday flat)** |
| **`FTSE100`** | `GBP` | `~5,600–8,000` | `2.0` | `1.5` | `0.4` | `0.5` | **`0.0` (intraday flat)** |
| **`NK225`** | `JPY` | `~20,000–33,500` | `12.0` | `8.0` | `2.0` | `3.0` | **`0.0` (intraday flat)** |

- **Backward-Compatible Shared-Engine Hooks *(builder-check call)*:** Extend `BacktestSimulator`, `CostModel`, and `evaluate_random_entry_baseline_lift` with strictly optional `local_clock_fn`, `eod_flat_fn`, and `spread_fn` hooks (default `None` preserves 100% of existing US/NY behavior and all `150` tests untouched). Local open spread applies strictly on **`[cash_open, cash_open + 30m)`** local time.
- **Both `1×` (baseline) and `2×` (all spread + commission + slippage doubled) must be computed.**

---

## 6. Approaches Considered

| Approach | Summary | Trade-off | Verdict |
| :--- | :--- | :--- | :--- |
| **A. Non-US Index Cash-Open Expansion (`STOXX50` + `NK225` + `FTSE100`)** | Pure price-action opening-range breakout / volatility-expansion at Tokyo & European cash opens, flat before local close (`0` swap). | Cleanest geographic test of intraday expansion with zero swap and exact M15 StrategyTune parity; requires staging 3 new `< 2024-01-01` M15 datasets via `run_code`. | **Selected by user** |
| **B. Intraday Mean-Reversion / Fade-the-Extreme** | Fade stretched intraday extensions back to session mean (`EUR`/`UK` indices + `EURUSD`/`GBPUSD`). | Matches falling US RTH ER, but high sensitivity to `2×` spread/slippage (similar to falsified `v2 Sleeve B`). | Rejected |
| **C. Session-Handover Flow (`Asia → London → NY`)** | Condition London/NY entries on prior-session range/return without crossing `17:00 NY` swap. | Clean economic thesis, but lower trade frequency per market (higher inactivity risk). | Rejected |

---

## 7. Strategy Architecture & Pre-Registered `N_v4 = 12` Trial Matrix

### Core Mechanics (`NonUsCashOpenStrategy`, strictly causal M15)
1. **Opening Range Box:** Built from the first `box_bars` (`1` = 15m, `2` = 30m) closed M15 bars starting at local cash open (`09:00 CET/CEST`, `08:00 GMT/BST`, `09:00 JST`).
2. **Dimensionless Compression Gate:** `min_box_atr <= (box_high - box_low) / causal_d1_atr14 <= max_box_atr`.
3. **One-Shot Directional Breakout Consumption:** On the first closed M15 bar inside the entry window closing `> box_high` (`Long`) or `< box_low` (`Short`), **immediately consume that side for the day** (even if blocked by filter/SL-bounds/breaker). Max `1` trade per market per day (configurable only if needed — fixed at `1` across all 12 trials).
4. **Stop-Loss Anchor:** Either `box_opposite` (with `0.005 × d1_atr14` buffer) or `box_mid` (with `0.005 × d1_atr14` buffer), subject to `0.03 × d1_atr14 <= sl_pts <= 0.30 × d1_atr14`.
5. **Contextual Filter Axis (3 pre-registered modes):**
   - `none`: Unfiltered breakout.
   - `with_ldo`: Trade `Long` only if breakout `close > LDO` (`00:00` local open); `Short` only if `close < LDO`.
   - `with_prev_close`: Trade `Long` only if breakout `close > PDC` (prior day's local cash close — aligns intraday breakout with overnight gap/bias!); `Short` only if `close < PDC`.
6. **Exit Modes (3 pre-registered modes, always flat at local EOD):**
   - `rr_2_0`: Fixed `2.0R` TP or SL or local EOD flat.
   - `rr_3_0`: Fixed `3.0R` TP or SL or local EOD flat.
   - `time_eod`: Pure stop + hold to local EOD flat (uncapped right tail — tests whether European/Tokyo opens deliver persistent trend days!).

### Exact `12`-Trial Matrix (`N_v4 = 12` — Zero Ad-Hoc Additions!)

| Trial ID | `box_bars` | `min/max_box_atr` | `sl_anchor` | `filter_mode` | `exit_mode` | Hypothesis Tested |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `v4_01` | `2` | `0.06 / 0.35` | `box_opposite` | `none` | `rr_2_0` | Baseline 30m ORB `2R` |
| `v4_02` | `2` | `0.06 / 0.35` | `box_opposite` | `with_ldo` | `rr_2_0` | 30m ORB + local daily open bias |
| `v4_03` | `2` | `0.06 / 0.35` | `box_opposite` | `with_prev_close` | `rr_2_0` | 30m ORB + overnight gap / PDC bias |
| `v4_04` | `2` | `0.06 / 0.35` | `box_opposite` | `none` | `time_eod` | Uncapped EOD drift baseline |
| `v4_05` | `2` | `0.06 / 0.35` | `box_opposite` | `with_ldo` | `time_eod` | Uncapped EOD + LDO bias |
| `v4_06` | `2` | `0.06 / 0.35` | `box_opposite` | `with_prev_close` | `time_eod` | Uncapped EOD + PDC bias |
| `v4_07` | `2` | `0.06 / 0.35` | `box_opposite` | `with_ldo` | `rr_3_0` | `3R` asymmetry + LDO |
| `v4_08` | `2` | `0.06 / 0.35` | `box_mid` | `with_ldo` | `rr_2_0` | Tighter mid-box SL `2R` + LDO |
| `v4_09` | `1` | `0.04 / 0.28` | `box_opposite` | `none` | `rr_2_0` | Fast 15m opening drive `2R` |
| `v4_10` | `1` | `0.04 / 0.28` | `box_opposite` | `with_ldo` | `rr_2_0` | Fast 15m opening drive + LDO |
| `v4_11` | `1` | `0.04 / 0.28` | `box_opposite` | `with_prev_close` | `time_eod` | Fast 15m drive + PDC + EOD hold |
| `v4_12` | `2` | `0.06 / 0.25` | `box_opposite` | `with_ldo` | `time_eod` | Tight compression (NR-style) + LDO + EOD |

---

## 8. Phased Workflow & Strict Go/No-Go Gates

### Stage 0 — Data Staging (`< 2024-01-01` Only, Zero OOS Leakage)
- Build `scripts/stage_nonus_index_data.py` extending the proven lossless delta-encoded StrategyTune `run_code` exporter pattern from `stage_sp500_data.py` with hard cutoff `ts_ms < date_to_utc_ms("2024-01-01")`.
- Stage **`bars_15m_stoxx50.parquet`**, **`bars_15m_nikkei225.parquet`**, and **`bars_15m_ftse100.parquet`** (IC Markets `M15`, `2020-01-01..2023-12-31` plus late-2019 warmup if available — note StrategyTune `dataSince` is `2019-12-30`).
- Verify bar quality (`validate_bar_quality`), zero timestamps `>= 2024-01-01`, and inspect actual live IC Markets open/session spreads via `run_code` probe (`ctx.spread` / bid-ask sample) to confirm or tighten Section 5 cost presets before running a single backtest.

### Stage 1 — Python IS Screen (`2020–2023`, `N_v4 = 12`, `0` OOS)
- Implement `quant_lab/engine/local_sessions.py` (exact `CET/CEST`, `GMT/BST`, `JST` clocks + causal `D1 ATR(14)` + `LDO` + `PDC` + `is_local_eod_flat`), `quant_lab/strategies/nonus_cash_open.py` (`NonUsCashOpenStrategy`), and `scripts/run_nonus_cash_open_v4.py`.
- Evaluate all 12 configs across all 3 markets independently (`36` market-runs, `12` logged `selection` rows in `experiment_registry_v4.jsonl`, scored on the equal-weight `3`-market basket + standalone per-market metrics).
- **Pre-Registered Cross-Market Rule 0 Gate (Per Standalone Market, `2020–2023`):**
  1. `pf_1x >= 1.20`
  2. `pf_2x >= 1.05`
  3. `trades >= 120` (`>= 30/yr`)
  4. `pos_years >= 3 / 4` (`2020–2023`)
  5. `max_year_r_share <= 0.60` (no single-year fluke)
- **Portfolio Promotion Gate:** At least **`2` of `3` markets** must clear all 5 Rule 0 criteria on the **same config** — AND that config's basket must also pass:
  - `CPCV PBO <= 0.30` (over the `12`-trial aligned daily matrix)
  - Random-entry timing baseline lift (`1,000` perms, **drift-matched `p_long` per market, combined by trade-count-weighted pooled R across the 3 markets** *(builder-check call)*, `p <= 0.05`)
  - Zero overnight holds & `30d` inactivity `<= 5%`
- **Winner Tie-Breaker Rule *(decided by user)*:** If `> 1` config clears all Stage 1 gates, rank strictly by **`(markets_passing_rule0 DESC, basket_pf_2x DESC, basket_sharpe_1x DESC)`** (stress-resilience first, zero post-hoc cherry-picking).
- **Hard Stop Rule:** If **`0 / 12` configs** clear Stage 1, **STOP cleanly**, skip Stages 2–4, record the falsification in `experiment-log.md`, and keep `2024` WF & `2025–2026` Locked OOS untouched!

### Stage 2 — StrategyTune TypeScript Port & Real-Tick IS Verification *(Only If Stage 1 Passes)*
- Port the winning frozen config (zero parameter edits) to a single parameterized StrategyTune TypeScript strategy (`nonus_cash_open_strategy/index.ts`), verifying `>= 95%` bar-vs-tick trade parity on `2020–2023` IC Markets real ticks (`USD`).
- Run `G3 ±20%` sensitivity plateaus (`min_box_atr`, `max_box_atr`, `sl_buffer_atr`, `min/max_sl_atr`, `RR`) on Python IS (`>= 75%` cells `PF >= 1.15`).
- Run `±5m` macro release overlap check (US CPI/NFP/FOMC plus major ECB/BoE/BoJ timestamps noted honestly).

### Stage 3 — Single-Shot `2024` Walk-Forward & Dual-Broker `5Y` (`2020–2024`) Audit *(Only If Stage 2 Passes)*
- Unlock **`2024` WF** on **both** `IC Markets` and `Pepperstone` real ticks (zero edits).
- Full `5Y` (`2020–2024`) multi-broker audit: `G1` (`PF 1× >= 1.25`), `G5` (`PF 2× >= 1.15`), `G6` (`<= 10%` broker trade diff & both `PF >= 1.25`), `G7` (`<= 60%` max year share), `PSR`/`MinTRL`/`DSR` (reporting `N_eff`, `N_v4 = 12`, and **pooled `N = 107`**!), `block10_t35` `5%/10%` Swing Prop MC (`500d` & `1000d`, `10,000` paths).

### Stage 4 — Locked OOS (`2025–2026`)
- Remains **100% SEALED** until explicit user authorization in a future turn, *only* if Stage 3 earns promotion.

---

## 9. What's Left to the Builder
- Exact internal dataclass/helper naming for `local_sessions.py` and `nonus_cash_open.py` (following `quant_lab/engine/sessions.py` and `quant_lab/strategies/qt_q1x.py` conventions).
- Exact chunk sizes and retry/verification logic inside `stage_nonus_index_data.py` (following `stage_sp500_data.py`, handling `ctx.stats.custom` `c00..c94` + overflow `console.log` cleanly).
- Exact pytest fixture construction (synthetic EU/UK DST transition dates, JST no-DST & pre-/post-`2024-11-05` close safety, `NonUsCashOpenStrategy` causality & one-shot consumption tests, Rule 0 & registry isolation tests).
- Exact formatting of JSON/Markdown Stage 1 summary report (`reports/nonus_cash_open_v4_stage1_is.{json,md}`).
