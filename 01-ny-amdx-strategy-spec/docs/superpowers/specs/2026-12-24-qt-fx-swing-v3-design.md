# QT-FX-Swing v3 Design Specification — Multi-Day H1 G10 FX QT Expansion & Portfolio Assembly (`Triad` vs `Duo`)

**Date:** 2026-12-24  
**Repository:** `projects/` (GitHub: `https://github.com/kumaa-1/qt.algo`, branch `main`)  
**Status:** Approved — Implementation Plan Ready  
**Locked OOS Guard:** `2025-01-01..2026-12-20` remains **100% SEALED** (`oos_run_count() == 0` across `experiment_registry.jsonl`, `experiment_registry_v2.jsonl`, and dedicated `experiment_registry_v3.jsonl`).

---

## 1. Intent & Why

Seven iterations of real-tick multi-broker R&D (`IC Markets` + `Pepperstone`, `2020–2024`) produced a clean, uncorrelated 2-leg US equity-index portfolio (`QT-Specialist v2.1`: `NQ NY-AMDX v8` + `ES QT-Q1X v1`, `corr = -0.049`, `30d` inactivity `0.35%`, `1000d` G4 PASS `93.2%` IC / `86.4%` Pep), but single-shot `2024` WF exposed three concrete gaps preventing strict prop-desk promotion:
1. **Insufficient Portfolio Sharpe for `500d` G4 & G2 DSR:** `5Y` Sharpe of `1.365` IC / `1.103` Pep left `500d` G4 at `78.1%` / `67.4%` (`< 85%`) and empirical DSR below `0.95` (`0.9185` / `0.7612` on `N_v2=17`). Both existing legs trade US equity index M15 intraday patterns and dipped together during `2024`'s low-vol equity grind.
2. **M15 Cost Drag on Pepperstone `2×` Stress (G5):** M15 `ES QT-Q1X` lost `0.15–0.16` PF under `2×` stress, leaving Pepperstone combined `2×` PF at `1.139` (`< 1.15`).
3. **Need for True Non-Equity Macro Diversification:** Dual-broker catalog inspection confirmed full `2020–2026` real-tick coverage on BOTH IC Markets and Pepperstone across all major **G10 FX pairs** (`USDJPY`, `EURUSD`, `GBPUSD` — driven by BoJ/Fed/ECB rate & macro trend cycles, orthogonal to US equity cash opens; `Gold` lacks Pepperstone and `DAX` lacks 2020–2021).

**Goal of `QT-FX-Swing v3`:** Build and validate a pure price-action, 100% dimensionless **Multi-Day `H1` G10 FX Quarterly Theory Breakout & Trailing Expansion** sleeve across **`USDJPY + EURUSD + GBPUSD`** with identical rules across all 3 pairs, then compare **Triad (`NQ AMDX + ES Q1X + FX v3`)** vs **Duo (`NQ AMDX + FX v3`)** objectively on `2020–2023` IS before running a single-shot `2024` WF + 5-year multi-broker audit.

---

## 2. Approaches Considered & User Decisions

| Approach | Summary | Tradeoff | Decision |
| :--- | :--- | :--- | :--- |
| **1. `QT-FX-Swing v3` on `USDJPY + EURUSD + GBPUSD` (Multi-Day `H1` Swing)** | Pure price-action multi-day QT breakout & trailing expansion across 3 major G10 FX pairs; wide `Daily ATR(14)` stops neutralize `2×` spread drag; compares Triad (`NQ+ES+FX`) vs Duo (`NQ+FX`) on IS. | Holds overnight across sessions (targets **FTMO Swing / swap-tolerant prop accounts**, matching `NQ v8` Swing scope); requires staging local `2020–2024` FX H1 bars, overnight swap modeling, and multi-day simulator support. | **SELECTED BY USER** |
| **2. Time-Zone Orthogonal Intraday Indices (`Euro Stoxx 50` + `Nikkei 225` Q1X)** | Apply M15 `QT-Q1X` to EU/Tokyo cash opens (zero overnight holds). | Still equity-beta correlated during global risk-off days and still M15 spread-sensitive on `2×` stress. | Not selected |
| **3. Retire `ES QT-Q1X` Upfront & Build H1/H4 Cross-Asset Swing (`FX + ES`)** | Drops `ES QT-Q1X` immediately before testing Triad vs Duo. | Prematurely discards an already-validated `71` tr/yr uncorrelated sleeve before IS data compares Triad vs Duo. | Not selected |

**User Holding-Horizon Decision:** **Multi-Day `H1`/`H4` Swing** (allows overnight holds — matching FTMO Swing / news-permissive prop accounts, maximizing `2×` cost resilience and trend convexity).

---

## 3. Goals, Non-Goals & Anti-Goals

### Goals
- **Pure Price-Action Quarterly Theory DNA:** Zero lagging indicators or oscillators (no RSI, MACD, Stochastics, EMA/SMA crossovers, Bollinger Bands, or Fibs). Every signal and trailing stop uses strictly completed QT-day highs/lows (`N`-day liquidity pools), True Week Open (`TWO`), True Day Open (`TDO`), and causal completed-QT-day Wilder `Daily ATR(14)`.
- **100% Dimensionless Cross-Pair Portability:** Identical parameter set across **`USDJPY` (`~140.00`), `EURUSD` (`~1.0800`), and `GBPUSD` (`~1.2700`)** — zero static pip or price constants anywhere.
- **Honest Overnight Swap & Multi-Day Risk Modeling:** Model conservative overnight swap/financing drag per rollover night held AND exact cross-day concurrent open-risk / MAE clustering in `PortfolioSimulator` and `PropSimulator`.
- **Standalone FX Proof First (Rule 0):** `QT-FX-Swing v3` MUST pass standalone across the 3-pair G10 FX basket on `2020–2023` IS (Python pre-screen `<= 9` trials -> authoritative IC Markets real ticks + G3 `±20%` IS plateau) BEFORE combining with `NQ`/`ES` or touching `2024` WF.

### Non-Goals & Anti-Goals
- Do **not** modify `v1` (`NyAmdxStrategy`, `NY AMDX Strategy v8`, `experiment_registry.jsonl`), `v2` (`QtQ1xStrategy`, `QT-Q1X Strategy v1`, `QtTdoMrStrategy`, `experiment_registry_v2.jsonl`), or any existing `95` pytest tests.
- Do **not** per-pair tune `USDJPY`, `EURUSD`, or `GBPUSD` separately (all 3 pairs run identical dimensionless parameters).
- Do **not** optimize Triad vs Duo on `2024` WF — Triad vs Duo is settled **strictly on `2020–2023` IS**, freezing **1** final portfolio + sizing tier before single-shot `2024` WF.
- Do **not** touch `2025–2026` Locked OOS (`oos_run_count() == 0` across all 3 registries, local FX parquets strictly `< 2025-01-01T00:00:00Z`).

---

## 4. Detailed Strategy & Infrastructure Design

### 4.1 Multi-Pair Local `H1` Market Data & Cost/Swap Presets (`2019-11-01..2024-12-31` ONLY)

1. **Local Data Staging (`< 2025-01-01T00:00:00Z` Hard-Sealed):**
   - Stage `data/processed/bars_1h_usdjpy.parquet`, `data/processed/bars_1h_eurusd.parquet`, and `data/processed/bars_1h_gbpusd.parquet` from lossless IC Markets `H1` (`interval=60`) StrategyTune `run_code` chunks covering **`2019-11-01..2024-12-31`** (extra 2-month warmup so `Daily ATR(14)` and `10`-day lookbacks are 100% warm on `2020-01-02`!), strictly filtered `< date_to_utc_ms("2025-01-01")`.
   - Export empirical `2023-06` IC Markets `spreadStats` fixtures (`icmarkets_{usdjpy,eurusd,gbpusd}_h1_parity_fixture.json`) to calibrate each pair's `CostConfig` preset.
2. **FX Instrument Cost & Conservative Swap Presets (`cost_config_for_symbol`):**
   - Extend `CostConfig` with backward-compatible **`swap_bps_per_night: float = 0.0`** (default `0.0` leaves all `95` v1/v2 tests 100% untouched!) and support `"USDJPY"`, `"EURUSD"`, `"GBPUSD"` in `cost_config_for_symbol`.
   - FX spreads, commissions (`$7/lot` round-trip ≈ `0.7` pips = `0.00007` on `EURUSD`/`GBPUSD`, `0.007` on `USDJPY`), and conservative slippage (`0.3` pips/side) calibrated against empirical IC Markets `spreadStats` fixtures; `2×` stress doubles spread + commission + slippage + swap.
   - **Conservative Overnight Swap Drag (Verified Zero Double-Counting):** Confirmed via StrategyTune `about-strategytune` (`fills happen at the recorded bid/ask` — no broker swap, commission, or slippage deducted). Default **`swap_bps_per_night = 0.8`** (`0.008%` of position notional per QT-day rollover night held, applied conservatively as a **cost** on BOTH Long and Short holds — never assuming positive carry windfalls — so `1×` deducts `0.8 bps × nights` and `2×` deducts `1.6 bps × nights` identically in Python simulation and StrategyTune cost overlays!).
   - **FX Quote-Currency Conversion (`USDJPY`):** On `EURUSD` & `GBPUSD` (quote = `USD`), `$1` per unit per `1.0` price move (`point_value = 1.0`, lot risk `risk_usd / sl_points` directly in base units); on `USDJPY` (quote = `JPY`), StrategyTune automatically converts JPY PnL to USD (`account_currency = "USD"`), while in Python `realized_r = (raw_pts - costs_pts) / sl_points` is **100% currency-invariant** (since both numerator and denominator are in JPY, their ratio `R` is exact in USD, and `pnl_usd = realized_r * risk_usd`!).

### 4.2 Causal Multi-Day Engine Enhancements (`BacktestSimulator`, `PortfolioSimulator`, `PropSimulator`) — Builder Calls

1. **`BacktestSimulator` Multi-Day Swing Mode (`allow_overnight: bool = False`):**
   - Default `allow_overnight=False` preserves 100% exact v1/v2 intraday behavior.
   - When `allow_overnight=True`:
     - Disables daily `is_eod_flat` and `qt_day_id` rollover flattening (positions stay open cleanly across days!), while keeping `macro_blackout_mode` explicit (default `"none"` on `QtFxSwingConfig` under Swing/news-permissive prop scope, matching `NQ v8`, while respecting `"window_flat"` if explicitly requested — zero hidden side effects!).
     - Supports optional **`weekend_flat: bool = False`**: when `True`, flattens open positions causally at Friday `>= 15:00 NY` (`ny_dow == 4 and ny_min >= 900`) and cancels pending weekend signals.
     - Supports optional **causal trailing-stop hook** on strategies (`update_trailing_stop(bar, pos_side, entry_price, current_sl, initial_sl) -> float | None`): evaluated strictly AFTER each closed bar (never intrabar lookahead!), tightening `current_sl` monotonically (`max` for Long, `min` for Short) for the NEXT bar's stop check!
     - Applies overnight swap cost (`swap_pts = entry_price * (swap_bps_per_night / 10_000.0) * nights_held * stress_multiplier`, where `nights_held = max(0, exit_qt_day_id - entry_qt_day_id)`) cleanly at exit into `costs_pts`, `pnl_usd`, and `realized_r`!
     - **Exit-Day Accounting (`book_on_exit_day`):** `TradeRecord.qt_day_id` remains entry QT day (100% backward compatible for v1/v2!). When `allow_overnight=True`, realized daily PnL (`day_realized_pnl`), `DAILY_BREAKER` (`halted_days`), and `daily_returns` book on causal **`exit_qt_day_id`** derived from `exit_ts_ms` so multi-day realized losses trip `DAILY_BREAKER` on the actual close day!
2. **Per-Leg Risk Budgets & Exit-Day Portfolio Accounting (`PortfolioSimulator`):**
   - Extend `PortfolioConfig` / `PortfolioSimulator` with optional **`leg_risk_pct_map: dict[str, float] | None = None`** (falling back to uniform `per_leg_risk_pct`) and **`book_on_exit_day: bool = False`** (set `True` for multi-day Swing portfolios so `realized_day_pnl_usd`, `DAILY_BREAKER`, `daily_returns`, and `correlation_matrix` align on `exit_qt_day_id`!).
   - **Hard Open-Risk Cap & Tie-Break Order:** `max_open_risk_pct = 2.0%` (half of FTMO's `4%` daily DD ceiling). Both pre-registered Stage 3 portfolios keep maximum simultaneous sum strictly `<= 2.0%` (`Triad = 0.50 + 0.50 + 3×0.25 = 1.75%`, `Duo = 0.50 + 3×0.35 = 1.55%`), so multi-day FX holds NEVER starve intraday `NQ`/`ES` signals; `tie_break_order = ("NQ_AMDX:NAS100", "ES_Q1X:SP500", "FX_SWING:USDJPY", "FX_SWING:EURUSD", "FX_SWING:GBPUSD")`.
3. **Heterogeneous Leg Risk & Cross-Day Multi-Day Overlap Accounting (`PropSimulator`):**
   - Stay `TradeRecord`-only (works identically on Python AND StrategyTune trade exports!) with two backward-compatible opt-in flags (both default `False`, keeping all `95` existing v1/v2 tests bit-for-bit identical!):
     - **`use_trade_risk_usd: bool = False`:** When `True`, computes each trade's `pnl_pct = trade.pnl_usd / start_bal` and `mae_pct = (mae_r * trade.risk_usd) / start_bal` directly from `trade.risk_usd` (no `grade == "B"` double-halving, since `PortfolioSimulator` already sized `risk_usd`), and scales `cost_jitter_r` per constituent leg by its exact `risk_usd / start_bal` (`sum(jitter_i * leg_risk_pct_i)` inside concurrent clusters!).
     - **`span_multiday_overlaps: bool = False`:** When `True`:
       - Realized `pnl` and `cost_jitter` are booked strictly on **`exit_qt_day_id`** (zero phantom jitter on `0`-PnL intermediate holding days!).
       - On each trade's `exit_qt_day_id`, floating trough includes its own full `mae` PLUS the daily-prorated floating risk (`other_mae / max(1, other_days_held)`) of every OTHER trade whose `[entry_ts_ms, exit_ts_ms]` spans that day; on intermediate holding days `entry_qt_day_id <= d < exit_qt_day_id` with no close, a `0`-PnL, `0`-jitter slot carries the summed daily-prorated floating trough (`sum(active_mae / max(1, active_days_held))`) of all concurrently open trades! That prevents simultaneous multi-day `USDJPY + EURUSD + GBPUSD + NQ + ES` dips from hiding behind separate `entry_qt_day_id` buckets while avoiding `5×` double-counting of a 5-day winner's MAE.

### 4.3 `QT-FX-Swing v3` Strategy Rules (Pure Price Action, `H1` Closed Bars)

- **Timeframe:** `H1` closed bars (identical in Python and StrategyTune TypeScript, `historyBars: 1000`).
- **Causal QT Day/Week Tracker & Sunday Stub Filter:**
  - Rolls `qt_day_id` at `18:00 NY`.
  - **Sunday Stub Guard:** Only commits a completed QT day into `completed_days` and Wilder `Daily ATR(14)` if `cur_day_bar_count >= 4` (prevents 1-hour Sunday `17:00–17:59 NY` FX opens from corrupting `Daily ATR(14)` or injecting fake 1-bar daily highs/lows!).
  - Captures **`TWO` (True Week Open)** on the first bar of each new `qt_week_id = (qt_day_id + 3) // 7` (`Sunday 18:00 NY` open) and **`TDO` (True Day Open)** on the first bar `< 1080` (`00:00 NY`).
- **Entry Trigger (Pure Price Action):**
  - Require `len(completed_days) >= lookback_days` AND `atr = daily_atr14() > 0`.
  - `level_high = max(d.high for d in completed_days[-lookback_days:])`
  - `level_low = min(d.low for d in completed_days[-lookback_days:])`
  - **Session & Rollover Safety:** Block new entries during daily FX rollover spread spike (`16:00–19:00 NY`: `960 <= ny_min < 1140`) and Friday afternoon (`dow == Friday and ny_min >= 840`, `14:00 NY`). Default `entry_session_filter = "london_ny"` allows H1 closes opening `02:00–15:00 NY` (`120 <= ny_min < 900`).
  - **Long:** `bar.close > level_high` AND (if `open_filter == "with_two"`: `bar.close > TWO`; if `"with_tdo"`: `bar.close > TDO`) AND `(bar.close - level_high) <= 0.50 * atr` (prevents chasing exhausted spike candles!).
  - **Short:** `bar.close < level_low` AND (if `open_filter == "with_two"`: `bar.close < TWO`; if `"with_tdo"`: `bar.close < TDO`) AND `(level_low - bar.close) <= 0.50 * atr`.
  - Max `1` open position per pair at a time; max `1` new entry per pair per QT day.
- **Initial Stop-Loss (100% Dimensionless):**
  - `sl_points = sl_atr_mult * atr` (default `0.75 * daily_atr14`), `sl_price = expected_entry - sl_points` (Long) or `expected_entry + sl_points` (Short).
- **Exit / Trailing Modes (Pure Price Action):**
  - **`"trail_2d_hl"` (Anchor):** `tp_price = None`; after each H1 bar close, compute `trail_low = min(d.low for d in completed_days[-2:]) - 0.05 * atr` (Long) or `trail_high = max(d.high for d in completed_days[-2:]) + 0.05 * atr` (Short), monotonically tightening `current_sl` (never widening, and guarded so stop never crosses current `bar.close`).
  - **`"trail_3d_hl"`:** Same using last `3` completed QT days.
  - **`"trail_atr_1_5"`:** Causal Chandelier trail `max_high_since_entry - 1.5 * atr` (Long) / `min_low_since_entry + 1.5 * atr` (Short), updated on H1 bar close, monotonically tightening.
  - **`"rr_3_0"`:** Fixed `3.0R` take profit (`be_1r` optional).
- **Pre-Registered Lean Coordinate Search (`<= 9` Selection Trials in `experiment_registry_v3.jsonl`):**
  - **Anchor (`fx_00_anchor`):** `lookback_days=5, open_filter="none", sl_atr_mult=0.75, exit_mode="trail_2d_hl", weekend_flat=False`.
  - **7 Single-Factor Ablations:**
    1. `fx_01_lb3`: `lookback_days=3`
    2. `fx_02_lb10`: `lookback_days=10`
    3. `fx_03_with_two`: `open_filter="with_two"`
    4. `fx_04_trail3d`: `exit_mode="trail_3d_hl"`
    5. `fx_05_trail_atr`: `exit_mode="trail_atr_1_5"`
    6. `fx_06_rr30`: `exit_mode="rr_3_0"`
    7. `fx_07_wknd_flat`: `weekend_flat=True`
  - **Synthesis (up to 1 run, `fx_08_synth1`):** Combine strictly positive (`sr > anchor_sr` AND `sr > 0.0`) independent factor winners -> **`<= 9` selection trials total** (fixing our earlier negative-anchor synthesis note!).

---

## 5. Pre-Registered Validation Gates & Kill/Keep Pipeline

| Stage | Dataset | Strict Kill/Keep Criteria |
| :--- | :--- | :--- |
| **Stage 1: FX Standalone Python IS (`<= 9` trials)** | `2020–2023` (`USDJPY + EURUSD + GBPUSD`, strictly `< 2024-01-01`) | **Cross-Pair Rule 0:** Combined 3-pair basket (`1×` + swap): `1× PF >= 1.25`, `2× PF >= 1.15`, `>= 3/4` pos IS yrs, `>= 150` combined IS trades, `>= 2/3` pairs `1× PF >= 1.10`, `min pair 1× PF >= 0.90`. Failing Rule 0 **HALTS before StrategyTune porting!** |
| **Stage 2: StrategyTune `QT-FX-Swing v1` Port, Parity, Real-Tick IS & G3 Plateau** | `2020–2023` IC Markets real ticks (`3` pairs) + `±20%` G3 plateau | `<= 10%` PY↔ST parity on `2023` across all 3 pairs; IC Markets `2020–2023` real-tick basket clears Cross-Pair Rule 0; **G3 continuous `27`-cell plateau (`>= 75%` cells `PF >= 1.15` on 3-pair basket, Builder Call dynamic 3rd axis):** `sl_atr_mult [0.60/0.75/0.90]` × `max_chase_atr [0.40/0.50/0.60]` × (`trail_buf_atr [0.04/0.05/0.06]` for `trail_2d/3d_hl`, OR `trail_atr_mult [1.20/1.50/1.80]` if `trail_atr_1_5` wins, OR `target_rr_override [2.40/3.00/3.60]` if `rr_3_0` wins). |
| **Stage 3: IS Portfolio Assembly (`Triad` vs `Duo`) — User Decision** | `2020–2023` IC Markets IS + Pepperstone IS sanity check (`diagnostic`, `0` selection trials) | Pre-registered **2-option menu ONLY** (zero free weight tuning): **(A) Triad** (`NQ 0.50% + ES 0.50% + USDJPY/EURUSD/GBPUSD 0.25%` each, `max_open = 1.75% <= 2.0%`) vs **(B) Duo** (`NQ 0.50% + USDJPY/EURUSD/GBPUSD 0.35%` each, `max_open = 1.55% <= 2.0%`). Each must pass **`500d` G4 (`>= 85%` pass, `<= 15%` blow, `< 15%` fBlow)**, **G5 (`2× PF >= 1.15`)**, **G7 (`<= 60%`)**, and **`<= 5%` `30d` inactivity** on IC Markets IS (with Pepperstone IS sanity check confirming no `2×` collapse); if both pass, deterministically pick **higher combined `1×` IS Sharpe**. If neither passes IS, HALT before `2024` WF! |
| **Stage 4: Single-Shot `2024` WF & 5Y Multi-Broker Audit — User Decision** | `2020–2024` (`IC Markets` + `Pepperstone` real ticks across ALL legs) | **ONE-SHOT ONLY** (`0` parameter edits after seeing `2024`). **Strict Pooled Promotion Standard (ALL required on BOTH brokers before unlocking OOS):** G1 (`1× PF >= 1.25`), **G2 Strict Pooled DSR (`>= 0.95` on BOTH `N_v3 <= 9` AND full pooled `N_v1+v2+v3 <= 96`!)**, G3 (`>= 75%`), G4 (`500d >= 85%`, `blow <= 15%`, `fBlow < 15%`), G5 (`2× PF >= 1.15`), G6 (`<= 10%` diff, both `>= 1.25`), G7 (`<= 60%`), Inactivity (`<= 5%`). |
| **Stage 5: Locked OOS (`2025–2026`)** | `2025-01-01..2026-12-20` | **100% SEALED** until explicit user written sign-off after Stage 4! |

---

## 6. Items Explicitly Left to Builder / Implementation Plan

- Exact StrategyTune TypeScript `QT-FX-Swing v1` lot sizing for `EURUSD`, `GBPUSD` (USD quote), and `USDJPY` (JPY quote — verify exact `find_instruments` contract specs & USD conversion in `run_code` before compiling!).
- Exact empirical IC Markets `spreadStats` calibration for `USDJPY`, `EURUSD`, and `GBPUSD` during local H1 data staging.
- Module paths (`quant_lab/strategies/qt_fx_swing.py`, `scripts/stage_fx_data.py`, `scripts/run_qt_fx_swing_v3.py`, `02-strategytune-algo/strategies/qt_fx_swing_strategy/`).
