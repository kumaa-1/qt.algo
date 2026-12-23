# QT-Dual v2 Design Specification — Dual-Sleeve, News-Safe, Cross-Index Quarterly Theory Portfolio

**Date:** 2026-12-23  
**Repository:** `projects/` (GitHub: `https://github.com/kumaa-1/qt.algo`, branch `main`)  
**Status:** Approved — Implementation Plan Ready  
**Locked OOS Guard:** `2025-01-01..2026-12-20` remains **100% SEALED** (`OOS = 0` runs) throughout all v2 IS and WF development.

---

## 1. Intent & Why

Five iterations of rigorous dual-engine research (`70` selection trials, `54/54` tests, `~1.1B` real ticks across IC Markets & Pepperstone) established that our `v1` strategy (`NY AMDX + M15 iFVG + >=3R opposing HTF target`) suffers from three structural barriers to standard 2-step CFD prop trading:

1. **Cross-Index Failure:** Even after fixing all engine bugs and eliminating every static point constant via causal `Daily ATR(14)` (`NY AMDX Strategy v8`), `S&P 500` failed IS (`-$4,866` at `0.15×`, `-$19,757` at `0.20×`), while unmodified base rules were negative (`-27.55R`).
2. **Low Frequency & Prop Inactivity Risk:** `~34–39` trades/yr produces `63%–64%` 30-day inactivity breach probability in a 126-day funded window (`max 42–71d` calendar gaps), fails the 500-day G4 challenge horizon, and keeps empirical `DSR` stuck at `0.18–0.30` against cumulative trials.
3. **News-Rule Fragility:** Holding open stops across `08:30` CPI/NFP & `14:00` FOMC triggers both funded-account profit confiscation (`-19%` to `-25%` of 5Y net) and severe `-2.11R` real-tick stop gaps.

**Goal of `QT-Dual v2`:** Build a brand-new, minimal-parameter, **pure price-action Quarterly Theory** dual-sleeve architecture engineered from day one to be:
- **Cross-index transferable** across **`Nasdaq 100` (`NQ`)** and **`S&P 500` (`ES`)** with identical dimensionless rules (zero per-asset manual constants),
- **High-frequency & prop-native** (`150–300+` combined trades/yr → `< 5%` 30-day inactivity breach probability, `500d` G4 pass `>= 85%`),
- **100% news-safe by construction** (zero fills or open exposure inside `±15 min` of official BLS CPI/NFP & scheduled FOMC releases), and
- **Statistically disciplined** (fresh lean `QT-Dual` selection trial budget `N <= 24`, empirical cross-trial `DSR >= 0.95`, single-shot `2024` WF only AFTER standalone `NQ + ES` IS clearance).

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Pure Price-Action QT DNA:** Zero lagging indicators or oscillators (no RSI, MACD, Stochastics, EMA crossovers, Bollinger Bands, or Fibonacci/OTE retracements). Every trigger derives strictly from QT session ranges (`Asia`, `London`, `NY Q1`, `NY Cash Open`), True Day Open (`TDO`), prior-day extremes (`PDH/PDL`), completed-day `Daily ATR(14)` normalization, and candle structure (range breakouts, liquidity sweeps, CISD closes).
- **Standalone Sleeve Proof First:** Both **Sleeve A (`QT-Q1X`)** and **Sleeve B (`QT-TDO-MR`)** are built, unit-tested, parity-checked against StrategyTune real ticks, and evaluated **independently** on `2020–2023` IS across **both `Nasdaq 100` AND `S&P 500`**.
- **Portfolio Risk Control:** Combine only passing sleeves inside a causal multi-symbol, multi-sleeve `PortfolioSimulator` enforcing combined daily DD circuit breakers, max correlated open risk caps, and empirical intraday MAE accounting.
- **Full Dual-Engine Parity:** Every sleeve runs identically in local Python (`quant_lab`) and StrategyTune TypeScript (`02-strategytune-algo`) on M15 bars / real ticks.

### Non-Goals
- Do **not** build an automated live broker execution bridge (MT5/cTrader/FIX) in this phase; research, validation, StrategyTune cloud backtesting, and prop-MC verification come first.
- Do **not** add Gold, EURUSD, Dow Jones 30, or crypto during initial `v2` IS validation (keep initial scope tightly focused on `Nasdaq 100` + `S&P 500` to protect our trial budget; optional multi-asset expansion only AFTER `NQ + ES` passes).
- Do **not** modify or delete `v1` (`NyAmdxStrategy` / `NY AMDX Strategy v8` / existing `54` tests) — `v2` lives cleanly alongside `v1` as new strategy modules and separate StrategyTune scripts (`QT-Q1X` and `QT-TDO-MR`).

### Anti-Goals (Hard Failure Modes We Refuse to Tolerate)
- **Zero Free-Riding:** NEVER bundle a failing sleeve with a passing sleeve to disguise negative standalone expectancy. If only 1 sleeve clears standalone `NQ + ES` IS, drop the other and advance the survivor alone. If neither clears both indices, HALT before touching `2024` WF or `2025–2026` OOS.
- **Zero Static Point Constants:** NEVER hardcode point-denominated SL caps, buffers, or range thresholds (`45 pts`, `2 pts`, etc.). Every price threshold scales strictly off causal completed-QT-day `Daily ATR(14)`.
- **Zero News-Window Exposure:** NEVER allow entries or open positions inside `[release - 15m, release + 15m]` of official BLS CPI (`08:30 ET`), BLS NFP (`08:30 ET`), or scheduled FOMC (`14:00 ET`).
- **Zero WF / OOS Peeking:** `2024` WF is a **single-shot** verification run only on frozen IS winners (never iteratively re-tuned on `2024`). `2025–2026` Locked OOS remains **100% sealed** until explicit user sign-off after G1–G8 pass.

---

## 3. Constraints & Prop-Firm Ruleset

- **Target Prop Profile:** Standard 2-Step CFD Prop Firm (FTMO / FundedNext style):
  - Starting Balance: `$100,000 USD` (fixed starting-balance risk sizing)
  - Daily Loss Limit: `4.0%` intraday (`max(SOD balance, SOD equity) - $4,000`)
  - Static Max Drawdown: `8.0%` (`$92,000` floor during challenge)
  - Phase 1 / Phase 2 Targets: `+8.0%` / `+5.0%`
  - Funded Trailing Drawdown: `6.0%` EOD trailing, permanently locking at `$100,000`
  - **Inactivity Rule:** `<= 5.0%` probability of hitting `21` consecutive idle business days (~`30` calendar days) over a `126`-day funded window (and `0` historical calendar gaps `>= 30` days preferred).
  - **News Rule:** `0` fills or exits within `±5 min` of official CPI/NFP/FOMC releases (`±15 min` operational buffer enforced in code).
  - **No Overnight / Holiday Holds:** Mandatory causal flatten at `15:45 NY` on normal days and `12:45 NY` on official CME US holiday early-close days (`US_EARLY_CLOSE_DATES`).
- **Existing Codebase Boundaries:**
  - All work stays strictly inside `c:\Users\Admin\Downloads\Project 1\projects\` (`projects/.git`, pushed to `kumaa-1/qt.algo` `main`). Never touch `Project 1/.git` (`trade-journal`).
  - Reuses hardened `quant_lab` modules (`sessions.py`, `macro_calendar.py`, `simulator.py`, `prop_simulator.py`, `metrics.py`, `registry.py`, `tearsheet.py`) and keeps all `54` existing tests green.
  - Uses a **dedicated v2 experiment registry** (`reports/experiment_registry_v2.jsonl`) for `QT-Dual v2` selection trials (while archiving `experiment_registry.jsonl` for `v1` history intact and also reporting pooled `v1 + v2` DSR as a conservative sensitivity check!).

---

## 4. Approaches Considered & Decision

| Approach | Summary | Tradeoff | Decision |
| :--- | :--- | :--- | :--- |
| **1. `QT-Q1X` Only** | Single sleeve: NY Cash-Open Q1 range breakout (`09:30–12:00 NY`) on `NQ + ES`. | Simplest (3–4 params), naturally news-safe, but single-regime (vulnerable in low-vol range/chop periods). | Incorporated as **Sleeve A** |
| **2. `QT-TDO-MR` Only** | Single sleeve: London + NY session-sweep CISD reclaim back to `TDO` / midpoint (`1.5R–2.0R`). | Purest QT manipulation reversal, suited to `ES`, but bleeds on strong one-way trend days. | Incorporated as **Sleeve B** |
| **3. `QT-Dual` (Chosen)** | Build & validate **BOTH Sleeve A (`QT-Q1X`) and Sleeve B (`QT-TDO-MR`) standalone** on `NQ + ES` (`2020–2023` IS), then combine passing sleeves with portfolio DD/correlation guards. | Higher upfront engineering scope (2 sleeves + `PortfolioSimulator` + local `SP500` data), mitigated by strict Rule 0 (standalone kill/keep before combining). | **SELECTED BY USER** |

---

## 5. Detailed System & Strategy Design

### 5.1 Shared Data, Cost Presets & News-Safe Infrastructure

1. **Multi-Instrument Local Market Data (`2020–2024` ONLY — Zero `2025–2026` Data on Disk):**
   - Retain `data/processed/bars_15m.parquet` (`Nasdaq 100`, `2019-12-31..2024-12-31`, IC Markets M15).
   - Stage `data/processed/bars_15m_sp500.parquet` (`S&P 500`, `2019-12-31..2024-12-31` M15) via Dukascopy (`USA500IDXUSD`) or StrategyTune chart export, strictly filtered `< 2025-01-01T00:00:00Z` with automated quality & bar-parity checks against IC Markets real-tick fixtures.
   - Instrument cost presets (`CostConfig` factory `cost_config_for_symbol(symbol)`):
     - **`NAS100`:** `spread_ny_am=1.5`, `spread_ny_open=2.5`, `spread_ny_pm=1.2`, `commission_rt_pts=0.5`, `slippage_per_side_pts=0.5` (existing spec).
     - **`SP500`:** Scaled to IC Markets CFD spreads & commissions (verified against live StrategyTune `S&P 500` ticks before freezing; initial baseline `spread_ny_am=0.5`, `spread_ny_open=0.8`, `spread_ny_pm=0.4`, `commission_rt_pts=0.15`, `slippage_per_side_pts=0.15`, plus `2×` stress multiplier). *(Note: exact empirical median `S&P 500` IC Markets spread will be measured on a 2023 sample fixture during implementation.)*
     - **London-Session Spread Tier:** Add `spread_london` to `CostConfig` (defaulting to `spread_ny_am` for 100% backward compatibility with `v1` tests; calibrated to empirical London CFD spreads for `NAS100` and `SP500`).
2. **Causal News-Safe Guard (`macro_calendar.py` + TypeScript mirror):**
   - Reuse verified official 2020–2026 `CPI_DATES`, `NFP_DATES`, and `FOMC_DATES`.
   - Enforce a **strict `±15 min` operational blackout** in BOTH Python and StrategyTune:
     - **CPI / NFP (`08:30 ET`):** No entries in `08:15–08:45 ET`; mandatory market flatten at `08:15 ET` if any London/early-NY trade is still open.
     - **FOMC (`14:00 ET`):** No entries in `13:45–14:15 ET` (or block all NY PM entries on FOMC days); mandatory market flatten at `13:45 ET` if any position is still open.
   - **Verification Invariant:** Automated test & audit check asserting `0` trades have `entry_ts_ms` OR `exit_ts_ms` within `±5 min` of any CPI/NFP/FOMC timestamp (and `0` trades held across a release!).
3. **Causal Daily ATR(14) & Early-Close EOD:**
   - Reuse hardened `SessionTracker.daily_atr14()` (completed QT days `18:00..17:59 NY`, Wilder ATR(14)) and `US_EARLY_CLOSE_DATES` (`12:45 NY` flatten; `15:45 NY` normal EOD flatten so live fills finish cleanly ahead of the `16:00 NY` close-auction spread spike).

---

### 5.2 Sleeve A — `QT-Q1X` (NY Cash-Open Q1 Range Expansion)

**Pure Price-Action QT Mechanism:** Captures Q2/Q3 directional expansion breaking out of the NY equity cash-open accumulation range (`Q1 Box`), aligned with the day's True Open (`TDO`) and normalized by `Daily ATR(14)`.

- **Timeframe:** M15 closed bars (1:1 identical in Python and StrategyTune).
- **Q1 Accumulation Box (strictly causal):**
  - Default **`box_bars = 2`**: `09:30–10:00 NY` (bars opening at `09:30` and `09:45`, complete at `10:00:00 NY`). Pre-registered IS ablation also tests **`box_bars = 1`** (`09:30–09:45 NY`, complete at `09:45:00 NY`).
  - `q1_high = max(high)`, `q1_low = min(low)`, `q1_mid = (q1_high + q1_low) / 2`, `q1_range = q1_high - q1_low`.
  - **Compression Gate (Dimensionless):** Require `min_box_atr <= q1_range / daily_atr14 <= max_box_atr` (defaults: `min_box_atr = 0.06`, `max_box_atr = 0.35`). Skips dead half-day chop and already-exhausted huge openings.
- **Entry Window:** After Q1 box completes until `12:00 NY` (`[10:00..11:45]` bar opens for `box_bars=2`, `[09:45..11:45]` for `box_bars=1`). Strictly AFTER `08:30` CPI/NFP and well BEFORE `13:45` FOMC flatten. Max **`1` trade per symbol per NY day**.
- **Entry Trigger (Pure Price Action):**
  - **Long:** First M15 bar closing strictly above `q1_high` (`bar.close > q1_high`).
  - **Short:** First M15 bar closing strictly below `q1_low` (`bar.close < q1_low`).
  - **Directional Breakout Consumption (User Decision):** If the first bar closing outside `q1_high` (Long) or `q1_low` (Short) is rejected by `sl_points` caps or `tdo_filter`, **that direction's breakout is consumed for the day** (the strategy does NOT stay armed to chase late candles on that side; the opposite side remains eligible if unbroken).
  - **Optional `TDO` Alignment (`tdo_filter`):** Pre-registered clean 2-way IS test (`"none"` vs `"with_tdo"`, where `"with_tdo"` requires Long `close > TDO` and Short `close < TDO` — momentum continuation from True Day Open).
- **Stop-Loss (Dimensionless):**
  - Anchor at **`sl_anchor = "box_mid"`** (`q1_mid`) or **`"box_opposite"`** (`q1_low` for Long / `q1_high` for Short) — pre-registered 2-way IS choice — plus `0.005 × daily_atr14` buffer.
  - Skip if `sl_points < 0.03 × daily_atr14` or `sl_points > max_sl_atr × daily_atr14` (default `0.30`).
- **Exit / Target (Pre-registered small set):**
  - Fixed **`target_rr`** in `{1.5, 2.0}` OR **`time_eod`** (`15:45 NY` / `13:45` FOMC / `12:45` early-close — capturing full Q2–Q3 cash-session trend!).
  - Optional management: `"set_and_forget"` vs `"be_1r"` (pre-registered 2-way IS choice, counted inside the Sleeve A trial cap).
- **Pre-Registered Coordinate Search Shortlist (Builder Call — `<= 9` Selection Trials):**
  - **Anchor:** `box_bars=2`, `tdo_filter="none"`, `sl_anchor="box_opposite"`, `exit_mode="rr_2_0"`, `management="set_and_forget"`.
  - **1-Factor Ablations (6 runs):** (1) `box_bars=1`, (2) `tdo_filter="with_tdo"`, (3) `sl_anchor="box_mid"`, (4) `exit_mode="rr_1_5"`, (5) `exit_mode="time_eod"`, (6) `management="be_1r"`.
  - **Synthesis (up to 2 runs):** Combine only individually positive single-factor winners → **`<= 9` selection trials total** (never a 48-cell grid search).

---

### 5.3 Sleeve B — `QT-TDO-MR` (Session-Sweep CISD Reclaim to True Open)

**Pure Price-Action QT Mechanism:** Captures Q2 Judas liquidity raids beyond completed QT session extremes that snap back inside the range (Change in State of Delivery / CISD) and rotate toward `TDO` or opposite session liquidity.

- **Timeframe:** M15 closed bars.
- **Eligible Liquidity Levels (strictly completed prior pools, 1-shot consumption):**
  - **London Window (`02:00–05:30 NY`):** Completed `PDH/PDL` and `ASIA_H/ASIA_L` (24h consumption).
  - **NY Window (`09:00–12:00 NY` and `13:30–14:45 NY`, strictly outside `±15m` CPI/NFP/FOMC):** Completed `PDH/PDL`, `ASIA_H/ASIA_L`, `LONDON_H/LONDON_L`, and `NY_Q1_H/NY_Q1_L` (plus `NY_AM_H/NY_AM_L` during NY PM).
  - Each level can trigger **at most 1 trade attempt** (consumed immediately upon raid — prevents catching a falling knife repeatedly on trend days!).
- **Sweep + CISD Reclaim Trigger (Pure Price Action — Zero FVG Bottleneck):**
  - **1-Bar Reclaim (Rejection Sweep):** Bar `t` wicks strictly beyond an unconsumed level (`high > lvl_high` for Short; `low < lvl_low` for Long), closes back **inside** the swept level (`close < lvl_high` Short / `close > lvl_low` Long), AND prints a confirming directional body (`close < open` Short / `close > open` Long).
  - **2-Bar CISD Reclaim (Optional pre-registered ablation `reclaim_window = 1 vs 2`):** Bar `t-1` sweeps beyond `lvl` (even if `t-1` closed outside), and bar `t` closes cleanly back inside `lvl` AND beyond bar `t-1`'s open (classic ICT/QT 2-candle CISD).
  - **Optional `TDO` Valuation Filter (`tdo_filter`):** Pre-registered 2-way test (`"none"` vs `"discount_premium"`, where Longs require `entry < TDO` and Shorts require `entry > TDO` — directly reverting toward `TDO`).
- **Stop-Loss (Dimensionless):**
  - Extreme wick of the sweep (`t` or `max/min(t-1, t)`) `+ 0.005 × daily_atr14` buffer.
  - Skip if `sl_points < 0.03 × daily_atr14` or `sl_points > max_sl_atr × daily_atr14` (default `0.22`).
- **Target / Exit (Realistic, Reversion-Native):**
  - Pre-registered 2-way choice:
    - **`fixed_rr`** (`1.5R` or `2.0R`), OR
    - **`tdo_or_rr` (User Decision — Strict Structural Target):** Target `TDO` if `distance(entry, TDO) / sl_points >= 1.5` (capped at `2.5R` if `TDO` is farther so trades finish before EOD), otherwise target the nearest **unconsumed** opposite completed session extreme `>= 1.5R` (also capped at `2.5R`). Already-consumed levels are excluded. If neither `TDO` nor an unconsumed opposing extreme reaches `>= 1.5R`, **skip the trade** (`NO_TARGET` / `RR_BELOW_MIN`; no artificial fixed fallback).
  - Max **`1` trade per session window** (`max 2/day` per symbol: 1 London, 1 NY). Flattened causally before `08:15` CPI/NFP, `13:45` FOMC, `12:45` early-close holidays, and `15:45 NY` normal EOD.
- **Pre-Registered Coordinate Search Shortlist (Builder Call — `<= 9` Selection Trials):**
  - **Anchor:** `reclaim_window=1`, `tdo_filter="none"`, `target_mode="rr_1_5"`, `session_scope="ny_only"`, `management="set_and_forget"`.
  - **1-Factor Ablations (6 runs):** (1) `reclaim_window=2`, (2) `tdo_filter="discount_premium"`, (3) `target_mode="rr_2_0"`, (4) `target_mode="tdo_or_rr"`, (5) `session_scope="london_ny"`, (6) `management="be_1r"`.
  - **Synthesis (up to 2 runs):** Combine only individually positive single-factor winners → **`<= 9` selection trials total** (combined `Sleeve A + Sleeve B <= 18` trials, comfortably inside `N <= 24`).

---

### 5.4 Portfolio Risk Engine (`PortfolioSimulator`) — Builder Calls

Because `Nasdaq 100` and `S&P 500` are ~`0.90` correlated, naive independent stacking could breach FTMO's `-4%` daily DD if both symbols stop out simultaneously on the same candle. `PortfolioSimulator` enforces strict prop-desk risk hygiene:

1. **Architecture — Post-Hoc Causal Merger Over Standalone `list[TradeRecord]` Streams:** Operates identically on Python `BacktestSimulator` trade streams AND on StrategyTune's 4 independent single-symbol real-tick trade exports (guaranteeing 1:1 Python ↔ StrategyTune portfolio parity; blocked entries do not re-arm intra-session entries, and open risk stays reserved until trade close).
2. **Split Per-Trade Sizing:** Base risk sweep across `0.20% / 0.25% / 0.35% / 0.50%` per trade (`$200–$500` on `$100k`) logged as **`diagnostic`** runs (Sharpe-invariant fixed-% scaling does not consume selection trials).
3. **Portfolio-Wide Risk Guards & Deterministic Tie-Breaking:**
   - **Max Concurrent Open Risk Cap (`max_open_risk_pct = 1.0%`):** Tracks active open intervals `[entry_ts_ms, exit_ts_ms]` chronologically; blocks admitting a new leg if aggregate open nominal risk exceeds `1.0%` of starting balance. When identical `entry_ts_ms` entries collide against the cap, deterministic priority admits **Sleeve A before Sleeve B, then `NQ` before `ES`** (at `<= 0.25%` per leg, all 4 legs fit simultaneously without collision).
   - **Portfolio Daily Loss Breaker (`portfolio_daily_breaker_pct = 2.0%`):** Halts all new entries across ALL sleeves and symbols for the rest of the QT day if realized portfolio PnL hits `-2.0%`.
4. **Concurrent Intraday MAE Aggregation in `PropSimulator`:** Extend `_build_day_pool` with `aggregate_overlapping_mae: bool = True` so trades whose `[entry_ts_ms, exit_ts_ms]` intervals overlap on the same QT day are grouped into a single concurrent risk cluster whose floating adverse excursion equals the **sum of overlapping MAE** (preventing sequential slot accounting from masking correlated `NQ + ES` simultaneous dips; StrategyTune imports continue applying our conservative missing-MAE floor inside each overlapping cluster!).
5. **Portfolio Diagnostics & `registry_v2` DSR Discipline:**
   - Each parameter config evaluated jointly on equal-risk `NQ + ES` logs **1** `selection` trial in `experiment_registry_v2.jsonl` using the combined equal-risk `NQ + ES` daily Sharpe (keeping all logged Sharpes on one consistent volatility scale for `empirical_trial_sr_std()`!).
   - Pairwise daily PnL correlation matrix (`Q1X-NQ`, `Q1X-ES`, `TDO-MR-NQ`, `TDO-MR-ES`), unified `10,000`-path Prop MC (`500d` & `1000d`), and combined 30-day inactivity breach probability (`compute_inactivity_stats`).

---

## 6. Strict Pre-Registered Validation Pipeline & Kill/Keep Gates

| Stage | Dataset | Rules & Kill/Keep Thresholds (Builder-Checked) |
| :--- | :--- | :--- |
| **Stage 1: Standalone Sleeve IS** | `2020–2023` (`NQ` + `ES`, Python pre-screen → **IC Markets real ticks authoritative**) | **Rule 0 Gate (Per Sleeve):** Python pre-screens `<= 9` coordinate configs per sleeve; finalist MUST pass on **IC Markets real ticks (`1×` cost overlay)** across **BOTH `NQ` AND `ES`** with identical dimensionless rules: `PF 1× >= 1.25`, `PF 2× >= 1.10`, `>= 3/4` positive IS years on EACH index, `>= 50` trades/yr per index, `0` news-window violations. Failing sleeve is **KILLED** immediately. |
| **Stage 2: IS Plateau & Portfolio Assembly** | `2020–2023` (`NQ + ES`) | Passing sleeve(s) must pass **G3 (`>= 75%` cells `PF >= 1.15` on combined `NQ + ES`, with per-index pass rates printed)** over continuous dimensionless `±20%` axes — Sleeve A (`27` cells): `min_box_atr [0.048/0.060/0.072]` × `max_box_atr [0.28/0.35/0.42]` × `max_sl_atr [0.24/0.30/0.36]` (plus `target_rr ±20%` if fixed RR); Sleeve B (`18` cells): `min_sl_atr [0.024/0.030/0.036]` × `max_sl_atr [0.176/0.220/0.264]` × `target_rr/cap ±20%`. Portfolio must clear **G4 (`500d` Pass `>= 85%`, Blowup `<= 15%`, Funded `< 15%` with concurrent MAE)**, **G7 (`<= 60%` max year share)**, and **G8 (`30-day inactivity <= 5%`, `0` news-window fills)**. Freeze **1** final config! |
| **Stage 3: Single-Shot `2024` WF & Multi-Broker Parity** | `2024-01-01..2024-12-30` (IC Markets + Pepperstone real ticks) | **ONE-SHOT ONLY** (zero re-tuning after viewing `2024`!). Evaluated on the **combined portfolio** (`G1 PF >= 1.25`, `G2` empirical `DSR >= 0.95` on `2020–2024` `registry_v2`, `G5 2× PF >= 1.15`, `G6` IC vs Pep `<= 10%` trade diff & both `1× PF >= 1.25`), PLUS a per-index sanity floor (`NQ` and `ES` each `1× PF >= 1.15` over `2020–2024` combined so neither index free-rides). |
| **Stage 4: Single-Shot Locked OOS** | `2025-01-01..2026-12-20` (IC Markets + Pepperstone) | **STRICTLY SEALED** until Stages 1–3 pass AND the user gives explicit written sign-off to unlock. |

---

## 7. Builder Calls & Items Left to Implementation Planning

- **Exact `S&P 500` Local Bar Acquisition:** Fetch `2019-12-31..2024-12-31` M15 `USA500IDXUSD` via Dukascopy (using our existing `quant_lab/engine/data_loader.py` decoder!) or export cleanly from StrategyTune `get_chart_data`, verifying zero `2025+` rows and checking median IC Markets `S&P 500` spread before setting `SP500` `CostConfig`.
- **Module Organization (Builder's Call):**
  - Python strategies: `quant_lab/strategies/qt_q1x.py` (Sleeve A), `quant_lab/strategies/qt_tdo_mr.py` (Sleeve B), generalized `BacktestSimulator` accepting any strategy implementing the `Strategy` protocol, and `quant_lab/engine/portfolio.py` (`PortfolioSimulator`).
  - StrategyTune scripts: `02-strategytune-algo/strategies/qt_q1x_strategy/` and `02-strategytune-algo/strategies/qt_tdo_mr_strategy/` (registered cleanly as separate cloud scripts so `NY AMDX Strategy v8` stays untouched).
  - Clean separation of `experiment_registry_v2.jsonl` from `experiment_registry.jsonl` (`v1`).
- **Pre-Registered Diagnostic Check Before Building Full Portfolio:** Before building StrategyTune TypeScript ports, run Stage 1 Python IS (`2020–2023`, `NQ + ES`) on both sleeves to verify standalone cross-index edge FIRST — saving StrategyTune compute quota if a sleeve fails Rule 0!
