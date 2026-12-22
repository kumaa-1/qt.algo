# NY AMDX + Quarterly Theory — Algorithmic R&D & Quant Validation System Design

**Date:** 2026-12-22  
**Status:** Approved (2026-12-22)  
**Workspace Root:** `c:\Users\Admin\Downloads\Project 1\projects\`

---

## 1. Intent & Why

Turn the manual NAS100 NY AMDX + Quarterly Theory strategy ([ny-amdx-quarterly-strategy.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/ny-amdx-quarterly-strategy.md)) into a **strictly mechanical, statistically verified, prop-firm-ready algorithmic trading system**.

Manual replay in StrategyTune (`LeonQT22`: 36 trades, +41.5% return, 36.1% win rate, 3.69 avg target R:R) showed encouraging payoff asymmetry, but manual samples of 30–50 trades cannot prove edge stability across multi-year regimes or survive prop-firm drawdown physics (e.g., `LeonQT22` risked ~2%/trade and hit a 6-loss streak, which breaches an 8–10% prop drawdown). This system pairs **StrategyTune's real recorded tick-level bid/ask backtesting** with an **institutional-grade local Python quant validation engine** so every rule, parameter, and refinement is stress-tested with hedge-fund rigor before any live prop capital is risked.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Zero-ambiguity mechanical encoding** of the 5-rule binary NY AMDX checklist across both StrategyTune (TypeScript) and a local Python 3.11 simulator, verified by an automated cross-engine parity test.
2. **Hedge-fund statistical validation** across `2020–2026` NAS100 data with strict In-Sample / Walk-Forward / Locked Out-of-Sample separation, an immutable experiment registry, Deflated Sharpe Ratio (DSR), parameter-plateau heatmaps, regime attribution, 1×–2× transaction-cost stress tests, and multi-broker parity (IC Markets vs. Pepperstone).
3. **Prop-firm survival optimization** via a 10,000-run Monte Carlo challenge simulator modeled on modern unlimited-time CFD prop rules (FundedNext / EquityEdge / FTMO baseline: 4% daily loss, 8% static max DD, 8% Phase 1 / 5% Phase 2 targets, fixed starting-balance `$` risk, plus a 126-day funded 6% EOD trailing-DD stress test locking at starting balance after +6%).
4. **Scientific R&D loop** starting from the pure manual baseline, then testing controlled hypotheses (M15 vs. M5 entry trigger, fixed-point vs. %-of-price/ATR SL cap, NY AM vs. NY PM attribution, and pure set-and-forget vs. BE/partials) until a variant clears all quantitative acceptance gates — or conclusively disproving hypotheses that don't hold up.

### Non-Goals (Out of Scope for This Phase)
* Building a live broker execution bot (MT5 EA / cTrader cBot / TradeLocker bridge) — deferred until a candidate passes the locked 2025–2026 OOS holdout and prop gauntlet.
* Multi-instrument portfolio expansion (e.g., US30, S&P 500, EURUSD) — focus is strictly `Nasdaq 100`.
* Modifying or disturbing the existing `trade-journal` repository at the root of `Project 1`.

### Anti-Goals (Failure Conditions Even If Backtest P&L Looks Good)
* **Curve-fitting / p-hacking:** Peeking at the `2025–2026` OOS holdout during R&D, tuning fragile single-point parameter spikes, or omitting failed experiments from the trial count used by Deflated Sharpe Ratio.
* **Strategy creep / rule violations:** Adding Fibonacci / 0.705 OTE, lagging oscillators/indicators, post-iFVG extra confirmations, 90-minute cycle rules outside NY, or FVG-edge stop-losses.
* **Unrealistic fills:** Evaluating tight 30–50 point stops without modeling bid/ask spread widening, commission, slippage, and pessimistic intra-bar SL-first resolution.
* **Look-ahead bias:** Using unconfirmed future fractal bars, partially formed HTF candles, or future session highs/lows.

---

## 3. Constraints & Hard Guardrails

### Strategy Guardrails (Non-Negotiable)
* **Mandatory Gates:** Rules 2 (HTF Reaction), 4 (iFVG Entry Trigger), and 5 (SL beyond manipulation wick within cap + `≥ 1:3` R:R to unmitigated HTF target) are mandatory. Any NO = automatic **No Trade**.
* **Grading:** `A+ (5/5)` = full base risk (`1.0×`); `B (4/5)` = half base risk (`0.5×`, ONLY True Daily Open alignment may be missed); `C (≤ 3/5)` = No Trade.
* **Metric Separation:** Every report and run must separate `A+ (5/5)` vs. `B (4/5)` metrics (plus `NY AM` vs. `NY PM` and `Trade #1` vs. `Trade #2`).
* **Excluded Tools:** Zero Fib/OTE, zero extra indicators, zero post-iFVG wait confirmations, zero non-NY 90m cycles, zero FVG-edge stops.

### Platform & Data Constraints
* **StrategyTune:**
  * Tick-level recorded bid/ask quotes for `Nasdaq 100` on **IC Markets** (`2019-12-30` to `2026-12-21`) and **Pepperstone** (`2019-12-30` to `2026-12-21`), quoted to `0.1` index points (`1.0` index point = `10` broker ticks).
  * **Single-timeframe per run:** Scripts cannot query another timeframe API; H1 and H4 OHLC bars must be aggregated deterministically inside the M15/M5 strategy from closed base bars.
  * **No native commission/slippage model:** Fills happen at recorded bid/ask; commission/slippage stress tests are layered in Python on top of StrategyTune's exported fills.
  * **Free-tier compute limits:** 10 minutes/day cloud compute and ~1-year max range per run (`save_session: true` required to export individual trades via `get_session_trades`). Multi-year runs execute as annual chunks (`2020`, `2021`, `2022`, `2023`, `2024`, `2025`, `2026`) and are stitched cleanly in Python.
* **Local Machine:** Windows, Python 3.11.9, Node 26.5.0. All work lives under `c:\Users\Admin\Downloads\Project 1\projects\`.

---

## 4. Architectural Approaches Considered & Picked

| Approach | Summary | Trade-Offs | Verdict |
| :--- | :--- | :--- | :--- |
| **1. Shared-Spec Dual-Engine Quant Lab** | Single canonical rule spec drives BOTH a fast local Python bar/M1 engine (Dukascopy + MT5/CSV loader) for unlimited sweeps/WF/ablations AND a mirrored StrategyTune TypeScript strategy + timeline signals for real tick-level bid/ask verification and IC Markets vs. Pepperstone parity, linked by an automated parity suite. | Higher upfront build cost to maintain logic in Python + TS with parity checks, **but** enables unlimited institutional sweeps without burning StrategyTune's 10-min/day compute quota while validating real NY-open spread dynamics early. Cleanly parallelizable via Swarm. | **Picked (User Approved)** |
| **2. StrategyTune Execution Only + Local Python Validator** | Strategy code lives only in StrategyTune TypeScript; Python only ingests `get_session_trades` JSON for Monte Carlo, Prop, DSR, and tear sheets. | Zero parity drift, **but** every parameter grid, ablation, and walk-forward fold burns StrategyTune cloud quota and is capped to 1-year chunks on Free tier. | Rejected |
| **3. Local Python First → Late StrategyTune Port** | 100% R&D in Python; port to StrategyTune only after passing all quant gates. | Fast early sweeps, **but** no early visual chart verification and late discovery of real tick-spread stop-outs around NY open. | Rejected |

---

## 5. Canonical Algorithmic Strategy Specification

Both the StrategyTune TypeScript engine and the Python engine implement this exact deterministic state machine.

### 5.1 Units, Clock & Timezone
* **Price Units:** All stop/target distances are expressed in **NAS100 index points** (`1.0` index point = `10` broker `0.1`-ticks). Thus the updated "30–50 pips (300–500 broker points)" rule = **`30.0` to `50.0` index points** (baseline cap `maxSlPoints = 50.0`, also testing `30.0`, `40.0`, `60.0` and `%`-of-price/ATR-scaled variants in R&D).
* **Timezone:** Automatic **US Eastern Time (America/New_York)** with exact DST transitions (matching the user's `Quarterly BPQO` and `Key Levels` `getUsEasternOffset` calendar formula: 2nd Sunday of March 07:00 UTC → EDT `-4`; 1st Sunday of November 06:00 UTC → EST `-5`).
* **Quarterly Trading Day:** Rolls over at **`18:00 NY`** (`shiftedSec = nyLocalSec + 6h`), matching `Quarterly BPQO` and `Key Levels`.
* **True Daily Open (TDO):** Open price of the first bar at or after **`00:00 NY`** each trading day.
* **Daily Session Boundaries (NY Time):**
  * **Asia:** `18:00–00:00 NY`
  * **London:** `00:00–06:00 NY`
  * **NY Q1 (Accumulation):** `06:00–07:30 NY`
  * **NY AM Active Window:** `07:30–12:00 NY` (covers Q2 `07:30–09:00`, NY Equities Open `09:30`, Q3 `09:00–10:30`, and Q4 `10:30–12:00`)
  * **NY Midday Dead Zone (No Entries):** `12:00–13:30 NY`
  * **NY PM Active Window:** `13:30–15:30 NY` (tagged separately from NY AM)
  * **Hard End-of-Day Flat:** `16:00 NY` — any open position is closed at market at the first tick/bar at or after `16:00 NY` (prevents overnight swap/gap risk and complies with prop intraday rules).

### 5.2 Causal HTF Aggregation (Zero Look-Ahead)
Running on base timeframe `M15` (or `M5` in the Rule 4 refinement test):
* **H1 Bars:** Aggregated on exact UTC/NY clock-hour boundaries (`HH:00`). An H1 bar is committed to closed H1 history **only** when the first base bar of the next hour opens.
* **H4 Bars:** Aggregated on exact `4h` boundaries aligned to `18:00 NY` (`18:00, 22:00, 02:00, 06:00, 10:00, 14:00 NY`). Committed **only** on completion.
* Neither engine ever inspects the currently forming H1/H4 bar when detecting completed HTF FVGs or confirmed HTF fractal swings.

### 5.3 Rule-by-Rule Mechanical Definitions

#### Rule 1 — NY Manipulation Window (`windowPass`)
* **YES** when the iFVG entry candle **closes** inside **NY AM (`07:30–12:00 NY`)** or **NY PM (`13:30–15:30 NY`)**, AND the preceding HTF reaction (Rule 2) occurred within the same active session (or within the manipulation lookback window immediately preceding the entry, default `reactionLookbackBars = 8` on M15 / `24` on M5, bounded to the current trading day's NY window or NY Q1→Q2 transition).
* Every trade is tagged `session_block = "NY_AM"` or `"NY_PM"` (and exact NY quarter `Q2`/`Q3`/`Q4`/`PM`).

#### Rule 2 — HTF Reaction (`htfReactionPass`) — **Mandatory Gate**
Valid HTF levels maintained in causal pools (each level tracks `price` / `[low, high]`, `createdAt`, `type`, `mitigated`):
1. **Previous Day High / Low (`PDH`, `PDL`):** Completed high/low of the prior `18:00–18:00 NY` trading day.
2. **Prior Session High / Low:** Completed `Asia H/L` (`18:00–00:00`), `London H/L` (`00:00–06:00`), `NY Q1 H/L` (`06:00–07:30`), and (for `NY PM` entries only) completed `NY AM H/L` (`07:30–12:00`).
3. **Unmitigated H1 Fair Value Gaps (`H1_FVG`):**
   * Bullish H1 FVG: `H1[i-2].high < H1[i].low` → zone `[H1[i-2].high, H1[i].low]`.
   * Bearish H1 FVG: `H1[i-2].low > H1[i].high` → zone `[H1[i].high, H1[i-2].low]`.
   * Minimum gap width filter (`minH1FvgPts`, default `2.0` index pts) to exclude 0.1-pt tick artifacts.
   * **Tap condition:** Price wicks into the unmitigated zone (`bar.low <= fvg.high` for bullish FVG / long bias; `bar.high >= fvg.low` for bearish FVG / short bias).
   * **Mitigation condition (R&D parameter, default `"close_through"`):** Marked mitigated once a closed H1 bar closes strictly beyond the far edge (`close < fvg.low` for bullish; `close > fvg.high` for bearish); `"ce_50"` (wick crosses midpoint) tested as a controlled R&D sensitivity variable. Max active pool age: `72` H1 bars (~3 trading days).
4. **Unmitigated H1 & H4 Swing Highs / Lows (`H1_SWING`, `H4_SWING`):**
   * Causal fractal pivot with left=right=`k` bars (`k=1` → 3-bar fractal default; `k=2` → 5-bar fractal tested in R&D). A pivot at bar `t` enters the active unmitigated liquidity pool **strictly after bar `t + k` closes** (zero look-ahead).
   * **[Agent Call — Pool Lifetimes]:** Max active age caps keep pools bounded and consistent across both engines: `H1_FVG = 72` H1 bars (~3 trading days), `H1_SWING = 120` H1 bars (~5 trading days), `H4_SWING = 60` H4 bars (~10 trading days).
   * **Sweep condition:** For a **Long** setup, price wicks below an unmitigated liquidity low (`bar.low < level.price`); for a **Short** setup, price wicks above an unmitigated liquidity high (`bar.high > level.price`).
   * **Liquidity consumption (User Decision + R&D Ablation):** Baseline consumes swept liquidity levels **24/7** (`liquidityConsumptionMode = "24h"` — if London sweeps `Asia Low` or `PDH` before `07:30 NY`, it is removed from both Rule 2 triggers and Rule 3 targets); Milestone 2 tests `"ny_only"` consumption as a controlled R&D ablation. A swept level remains active as the current manipulation leg's reaction trigger for `reactionLookbackBars`.
   * **[Agent Call — Multi-Reaction Anchor & H1 FVG Re-taps]:** If one continuous directional move taps/sweeps multiple HTF levels (e.g., `H1_FVG` at bar `t` then `PDL` at `t+2`), the manipulation-wick SL anchor stays pinned to the **earliest** reaction start bar of the unbroken leg (so SL always covers the full manipulation extreme), while the `reactionLookbackBars` freshness timer resets to the newer reaction bar. An unmitigated `H1_FVG` remains in the pool until `close_through`/`ce_50` mitigates it, so a *subsequent* separate move back into it in a later leg can trigger again.
   * **Concurrent Opposite Sweeps (User Decision):** Long and Short reaction states are tracked **concurrently** (essential around 09:30 NY whipsaws). Whichever direction prints the first clean iFVG wins and clears the opposite directional state.
* **Excluded explicitly:** H4 FVGs and PWH/PWL (per user interview).

#### Rule 3 — True Daily Open + Unmitigated HTF Target (`tdoPass`, `targetPass`)
* **[Agent Call — Spread-Adjusted Entry Gate Price]:** Both engines evaluate `tdoPass`, `slDist <= maxSlPoints`, and `targetDist / slDist >= 3.0` against the **expected execution fill price** (`ask` for Long, `bid` for Short — `ctx.ask`/`ctx.bid` at bar-open tick in StrategyTune; `bar.close + spread/2` for Long and `bar.close - spread/2` for Short in Python) so tight stops reflect real spread economics.
* **True Daily Open Alignment (`tdoPass`, ONLY non-mandatory rule for Grade B):**
  * Long: `expectedEntryPrice < TDO`
  * Short: `expectedEntryPrice > TDO`
* **Opposing Unmitigated HTF Target (`targetPass` — Required for BOTH A+ and B):**
  * Drawn strictly from the active unmitigated HTF pools in the trade direction: opposing `PDH/PDL`, `Asia/London/NY-Q1/(NY-AM) H/L`, **near edge** of opposing unmitigated `H1_FVG` (`fvg.low` for longs targeting bearish FVG; `fvg.high` for shorts targeting bullish FVG), or opposing unmitigated `H1_SWING`/`H4_SWING`.
  * **Target selection rule:** Sort all candidate opposing unmitigated HTF levels above entry (Long) or below entry (Short) by distance ascending. Pick the **nearest** level whose reward-to-risk `(targetDist / slDist) >= minRR` (`3.0`). If no unmitigated HTF level achieves `>= 3.0 R:R`, setup is invalid (**No Trade**).

#### Rule 4 — Entry Trigger: M15 (or M5) iFVG Close (`ifvgPass`) — **Mandatory Gate**
* On the execution timeframe (`M15` baseline; `M5` tested in R&D):
  * Track opposing 3-bar FVGs formed **during the manipulation leg** (specifically, an opposing FVG whose 3rd candle completed from `2` bars before the HTF reaction start bar through the reaction bar and up to the inversion bar, capped at `12` base bars so stale prior-session FVGs are never inverted).
    * For a **Long** setup (after a bullish HTF reaction / sell-side sweep or bullish H1 FVG tap): look for a **bearish** M15/M5 FVG (`bars[j-2].low > bars[j].high`, zone `[bars[j].high, bars[j-2].low]`, width `>= minLtfFvgPts`, default `1.0` pt).
    * For a **Short** setup (after a bearish HTF reaction / buy-side sweep or bearish H1 FVG tap): look for a **bullish** M15/M5 FVG (`bars[j-2].high < bars[j].low`, zone `[bars[j-2].high, bars[j].low]`, width `>= minLtfFvgPts`).
  * **Multiple Opposing FVGs & Clean Inversion (User Decision + Agent Call):** When 2+ opposing FVGs form in one leg, check the **most recent (innermost)** qualifying opposing FVG first; closing strictly beyond its far edge (`close > bearishFvg.high` for Long; `close < bullishFvg.low` for Short) triggers the setup. **[Agent Call]:** An opposing FVG remains valid for inversion even if earlier candles wicked into/through it, provided no prior bar **body-closed** beyond its far edge.
  * **Manipulation-Leg Consumption (User Decision):** Any iFVG trigger — whether **filled** OR **skipped** (`SL > cap` or `RR < 3`) — **consumes** that directional manipulation leg (and, if filled, clears the opposite directional state as well), requiring a fresh Rule 2 HTF reaction before another entry can fire.
  * **Execution:** Immediate market order on the close of the iFVG candle (i.e., first tick of the next bar in StrategyTune; next bar's open adjusted for spread + slippage in Python). No extra waiting or secondary confirmation.

#### Rule 5 — Risk, Invalidation & Trade Management (`riskPass`) — **Mandatory Gate**
* **Stop-Loss Placement:** Strictly beyond the **manipulation swing wick** — defined mechanically as the extreme lowest low (Long) or highest high (Short) across all bars from the earliest HTF reaction start bar of the leg through the iFVG confirmation candle, plus `slBufferPts` (default `1.0` index point to clear normal bid/ask spread). Never placed at the FVG edge.
* **Stop-Loss Distance Cap:**
  * `slDist = |expectedEntryPrice - slPrice|`
  * Baseline cap: `maxSlPoints = 50.0` index points (with `minSlPoints = 5.0` floor against broken 0-width ticks; R&D sweeps `30, 40, 50, 60` points AND `%`-of-price `0.15%–0.30%` / `ATR`-scaled caps to normalize NAS100's 2× price growth from 2020 to 2026).
  * If `slDist > maxSlPoints`, skip the trade, increment `skipped_sl_too_wide` (`Skipped (SL > cap)`), and consume the leg.
* **Minimum R:R:** `>= 3.0` to the selected unmitigated HTF target. If `< 3.0`, skip, increment `skipped_rr_below_3`, and consume the leg.
* **Setup Grading & Risk Sizing (User Decision):**
  * **Sizing Basis:** **Fixed starting-balance `$` risk** (`risk: { percent: baseRiskPct, basis: "startingBalance" }` in StrategyTune; constant `$` per 1R in Python) — matching standard prop-firm challenge risk management.
  * `A+ (5/5)`: All 5 rules YES → `1.0 × baseRiskPct`.
  * `B (4/5)`: Rules 1, 2, 4, 5 YES, opposing HTF target YES, ONLY `tdoPass == false` → `0.5 × baseRiskPct`.
  * `C (≤ 3/5)`: No Trade.
* **Position & Daily Limits:**
  * Max **1 open position** at a time (no pyramiding or hedging).
  * Max **2 trades per NY day** (`trade_num_in_day` = 1 or 2, tracked separately).
  * **[Agent Call — Daily Prop Breaker]:** An optional `-3.0%` realized daily loss breaker blocks **new** entries for the rest of the day (never prematurely kills an open Set-and-Forget trade unless an explicit prop emergency hard-stop `-3.8%` is enabled in prop-mode stress testing).
* **In-Trade Management:**
  * **Baseline:** Pure **Set-and-Forget** (immutable SL and HTF TP; market close at `16:00 NY` if still open).
  * **Controlled R&D Experiment (Phase 2):** Test BE at `+1R`/`+1.5R` and `50%` partial at `+2R` + BE strictly as separate experiments against the set-and-forget baseline.

### 5.4 Cost Model & Cross-Engine Parity Contract `[Agent Call]`
* **Point-Denominated Cost Calibration (`cost_model.py` & StrategyTune overlay):** All costs are defined strictly in **NAS100 index points** (avoiding broker-dependent `$/lot` contract-multiplier ambiguity):
  * **Dynamic Spread Baseline:** `1.5` pts during NY AM (`07:30–09:25`, `09:45–12:00`), `2.5` pts during NY Cash Open spike (`09:25–09:45`), `1.2` pts during NY PM (`13:30–16:00`) — re-calibrated against empirical IC Markets median NY spreads pulled from StrategyTune ticks during Milestone 0.
  * **Commission Equivalent:** `0.5` index points round-trip (applied on every trade in Python and overlaid onto StrategyTune exports, since StrategyTune models bid/ask spread only).
  * **Slippage:** `0.5` index points **per market/stop fill side** (`1.0` pt round-trip on SL or `16:00` EOD market exits; `0.5` pt total on TP limit exits, assuming resting TP limits fill without adverse slippage).
  * **2× Stress Test (Gate 5):** Multiplies spread, commission equivalent, and per-side slippage all by `2.0×`.
* **Two-Tier Parity Contract (`test_strategytune_parity.py`):**
  * **Tier 1 — Exact Logic Parity:** Export a ~500-bar M15 OHLC fixture from StrategyTune IC Markets (`get_chart_data`), feed those exact bars into `ny_amdx.py` (spread=0 logic mode), and assert **100% match** on detected HTF levels, signals, grades (`A+`/`B`), and SL/TP prices (tolerance `≤ 0.2` index pts).
  * **Tier 2 — Live Feed Parity (Full-Year `2023`):** Compare Python (Dukascopy M1/M15 + calibrated cost model) vs. StrategyTune (IC Markets tick data) → require trade count within `±15%`, A+/B grade mix within `±10%`, and Profit Factor within `±0.25` (same directional verdict).

---

## 6. System & Folder Architecture

All code, data, and reports live systematically under `c:\Users\Admin\Downloads\Project 1\projects\`:

```text
projects/
├── README.md
├── 01-ny-amdx-strategy-spec/
│   ├── ny-amdx-quarterly-strategy.md                # Canonical manual rulebook (updated SL cap: 30-50 index pts)
│   ├── docs/
│   │   ├── 2026-12-22-ny-amdx-quant-system-design.md # This design document
│   │   └── experiment-log.md                         # Human-readable R&D research journal
│   └── benchmarks/
│       ├── leonqt22_trades.json                      # Exported manual session (+41.5%, 36 trades)
│       └── leonqt_trades.json                        # Exported manual session (-3.4%, 28 trades)
├── 02-strategytune-algo/
│   ├── indicators/                                   # Local backups of Quarterly BPQO & Key Levels
│   ├── signals-filters/
│   │   └── ny_amdx_signals/                          # metadata.json + index.ts (timeline tracks for visual QA)
│   ├── strategies/
│   │   └── ny_amdx_strategy/                         # metadata.json + index.ts (full strategy + ctx.stats.custom)
│   └── runs/                                         # Saved StrategyTune run manifests & get_session_trades exports
└── 03-quant-backtester/
    ├── pyproject.toml                                # Python 3.11 project config (numpy, pandas, pyarrow, scipy, plotly, pytest)
    ├── data/
    │   ├── raw/                                      # Dukascopy bi5 / MT5 CSV raw files
    │   └── processed/                                # Cleaned UTC Parquet bars (M1, M5, M15) with data-quality manifest
    ├── engine/
    │   ├── data_loader.py                            # Dukascopy USATECHIDXUSD downloader + MT5/TradingView CSV adapter + Parquet cache
    │   ├── cost_model.py                             # Dynamic NY-session spread + commission + slippage + 1x/1.5x/2x stress multiplier
    │   ├── simulator.py                              # Strictly causal event-driven bar simulator (SL-first pessimistic intra-bar rule)
    │   └── strategytune_importer.py                  # Ingests get_session_trades JSON & StrategyTune run reports into unified TradeRecord schema
    ├── strategies/
    │   ├── base.py                                   # Strategy interface + TradeRecord / SignalEvent dataclasses
    │   └── ny_amdx.py                                # Exact mirror of StrategyTune NY AMDX state machine
    ├── validation/
    │   ├── registry.py                               # Immutable SQLite/JSONL Experiment Registry (true trial counter N for DSR)
    │   ├── data_splits.py                            # Enforces IS (2020-2023) / WF (2024) / Locked OOS (2025-2026) guardrails
    │   ├── metrics.py                                # Sharpe, Sortino, PF, Expectancy, Calmar, MaxDD, Ulcer, Deflated Sharpe Ratio (DSR)
    │   ├── walk_forward.py                           # Rolling & anchored walk-forward engine
    │   ├── sensitivity.py                            # Parameter-plateau grid runner & neighborhood stability scorer
    │   ├── prop_simulator.py                         # 10,000-run Monte Carlo (i.i.d. + block-day bootstrap + cost jitter) for CFD prop challenges
    │   ├── regimes.py                                # Attribution by year, ATR vol tercile, H4 trend/range, AM vs PM, DoW, A+ vs B, Trade #1 vs #2
    │   └── parity.py                                 # Compares Python SignalEvents/Trades against StrategyTune trades on shared window
    ├── reports/
    │   └── tearsheet.py                              # Generates standalone interactive HTML + Markdown quant tear sheets
    └── tests/
        ├── test_dst_and_sessions.py                  # Verifies NY DST transitions (2020-2026) & quarterly clocks
        ├── test_htf_and_fvg.py                       # Strict zero-look-ahead tests for H1/H4 aggregation, fractals, FVGs, iFVGs
        ├── test_simulator_and_costs.py               # Verifies SL-first tie-breaking, 16:00 flat, spread/commission/slippage math
        ├── test_prop_and_dsr.py                      # Unit tests for FundedNext/FTMO daily/static/trailing DD rules & DSR formula
        └── test_strategytune_parity.py               # Cross-engine parity verification harness
```

---

## 7. Quant Validation & Anti-Overfitting Protocol (Hedge-Fund Standard)

### 7.1 Strict Data Hygiene & Split Lock
| Split | Date Window | Purpose | Access Rule |
| :--- | :--- | :--- | :--- |
| **In-Sample (IS)** | `2020-01-01` – `2023-12-31` | Baseline development, ablations, hypothesis testing, parameter-plateau mapping | Open during R&D |
| **Walk-Forward (WF)** | `2024-01-01` – `2024-12-31` | Out-of-sample validation of IS-selected parameter sets across 4 quarterly folds | Accessed only after each hypothesis freezes |
| **Locked OOS Holdout** | `2025-01-01` – `2026-12-20` | Final uncontaminated proof (includes the `LeonQT22` timeframe!) | **HARD LOCKED** in `data_splits.py` until user approves final frozen candidate |

### 7.2 Immutable Experiment Registry, DSR & Walk-Forward Semantics `[Agent Call]`
* **Registry & Trial Tagging (`registry.py`):** Every run appends an immutable record to `03-quant-backtester/reports/experiment_registry.jsonl` with script hash, parameters, split, metrics, `is_oos`, and `run_type`:
  * `run_type = "selection"` — distinct IS hypothesis or parameter-choice trials; **increments cumulative trial count `N`** used in Deflated Sharpe Ratio.
  * `run_type = "diagnostic"` — `±20%` sensitivity-plateau neighbors, 1.5×/2× cost stress, parity checks, and broker replication; logged immutably for auditability without artificially inflating `N`.
* **Deflated Sharpe Ratio (`metrics.py`):** Computed on **all NY calendar trading days** (~252 days/year, including `0%` flat days) using Bailey & López de Prado (2014) non-normal skewness/kurtosis adjustment against cumulative `selection` trial count `N`.
* **Walk-Forward (`walk_forward.py`):** Supports two modes:
  1. **Primary (IS-Frozen Quarterly WF):** Evaluates IS-frozen top 1–2 hypotheses across 4 quarterly out-of-sample slices of `2024` (zero parameter refitting on `2024`).
  2. **Rolling-Refit Audit Mode:** Anchored/rolling IS→OOS selection over a small pre-registered hypothesis table (≤ 12 candidates from H1–H5, strictly inside `2020–2024`, optimizing Sharpe/SQN) to verify Walk-Forward Efficiency (`WFE = OOS_Sharpe / IS_Sharpe ≥ 0.50`).

### 7.3 Promotion Gates & Per-Split Applicability Matrix
A strategy candidate is ONLY declared prop-ready if it clears its applicable gates across **IS**, **WF (`2024`)**, **Locked OOS (`2025–2026`)**, and **StrategyTune (IC Markets & Pepperstone)**:

| Gate | Requirement | IS (`2020–2023`) | WF (`2024`) | Locked OOS (`2025–2026`) | StrategyTune Tick |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **G1. Expectancy & PF** | Net `PF ≥ 1.40` (after point-calibrated spread + `0.5` pt comm + `0.5` pt/side slippage), positive `A+` expectancy, `≥ 100` trades across `IS+WF` (`WF` standalone `PF ≥ 1.25`). | Yes | Yes (`≥1.25`) | Yes (`≥1.40`) | Yes (`≥1.30`) |
| **G2. Deflated Sharpe** | `DSR ≥ 0.95` on all NY trading days using cumulative `selection` trial count `N`. | Diagnostic | Yes (`IS+WF`) | Yes (`Full`) | Diagnostic |
| **G3. Parameter Plateau** | `≥ 75%` of `±20%` neighbor grid cells stay profitable with `PF ≥ 1.20`. | **Yes** | — | **Forbidden** (OOS lock) | — |
| **G4. Prop Monte Carlo** | 10,000 block-day bootstrap paths, **fixed starting-balance `$` risk** (`0.25%/0.5%/1.0%` sweep), FTMO intraday `4%` daily DD (`max(SOD_bal, SOD_eq)`):<br>• Unlimited-time P1 (`8%`) + P2 (`5%`), `8%` static DD: **combined pass `≥ 85%` / blowup `≤ 15%`** (also report 60-day pass % & median days).<br>• Funded 126-day `6%` EOD trailing DD (locks at starting balance after `+6%`): **blowup `< 15%`**. | Yes | Yes | Yes | Yes (from exported fills) |
| **G5. Cost Stress (2×)** | Profitable (`PF ≥ 1.15`) at `2×` spread + `2×` commission + `2×` slippage. | Yes | Yes | Yes | Yes (overlaid) |
| **G6. Broker Parity** | StrategyTune **IC Markets** vs. **Pepperstone** agree within `±10%` trades and both achieve `PF ≥ 1.30`. | — | Yes (`2024`) | Yes (`2025–2026`) | **Yes** |
| **G7. Regime Stability** | No single calendar year > 60% of multi-year net R; explicit attribution across ATR vol terciles, H4 trend/range, NY AM vs. PM, DoW, A+ vs. B, Trade #1 vs. #2. | Yes (`2020–23`) | Attribution only | Yes (`2020–26` combined) | Attribution only |

---

## 8. Controlled R&D Research Roadmap (Post-Build)

Once both engines pass unit tests and cross-engine parity:
1. **Milestone 0 — Manual Benchmark Analysis:** Run `LeonQT22` & `LeonQT` trades through `prop_simulator.py` and `regimes.py` to establish exact manual baseline metrics (and show why 2% risk fails prop rules despite +41.5% return).
2. **Milestone 1 — Pure Manual Baseline (`v1.0`):** Run exact baseline rules (`M15` iFVG, `maxSlPoints = 50`, `minRR = 3.0`, Set-and-Forget + `16:00` flat, `NY AM + NY PM`) on IS `2020–2023` locally + 1-year StrategyTune parity check (`2023` IC Markets).
3. **Milestone 2 — Controlled Hypotheses (IS `2020–2023` only, one variable at a time):**
   * **H1 (Refinement Rule):** `M15` vs. `M5` for Rule 4 (iFVG entry trigger) — directly testing the spec's hypothesis about `Skipped (SL > cap)` trade volume vs. signal quality.
   * **H2 (SL Normalization):** Fixed `30 / 40 / 50 / 60` pts vs. `%`-of-price (`0.15%–0.25%`) vs. `ATR(14)` cap across 2020–2023.
   * **H3 (Session & Grade Attribution):** Compare `NY AM only` vs. `NY AM + NY PM`, `A+ only` vs. `A+ & B`, and `Max 1 trade/day` vs. `Max 2 trades/day`.
   * **H4 (HTF Liquidity & FVG Mechanics):** `24/7` vs. `NY-only` liquidity consumption; 3-bar vs. 5-bar H1/H4 fractals; H1 FVG mitigation (`close_through` vs. `ce_50`).
   * **H5 (In-Trade Management):** Set-and-forget vs. BE at `+1R`/`+1.5R` vs. `50%` partial at `+2R` + BE.
4. **Milestone 3 — Walk-Forward (`2024`) & Parameter-Plateau Stability:** Freeze top 1–2 hypotheses, run WF `2024`, cost stress (1×/1.5×/2×), and StrategyTune IC Markets + Pepperstone tick verification.
5. **Milestone 4 — Final Locked OOS Holdout (`2025–2026`):** Unlock ONLY with explicit user sign-off; run single final validation in Python + StrategyTune (IC Markets & Pepperstone) and generate the final Prop-Readiness Tear Sheet.

---

## 9. Left to the Builder (Implementation Discretion)

The following engineering details are intentionally delegated to implementation without needing design re-approval:
* Exact Python package versions and CLI entrypoint syntax (`python -m quant_lab ...`).
* Exact Parquet column names, internal caching structure, and Dukascopy HTTP download retry/chunking implementation (plus fallback to user-provided MT5/CSV if network download of Dukascopy is unavailable/throttled).
* Exact TypeScript helper class decomposition inside StrategyTune's single-file script format and `ctx.stats.custom` key naming (staying well within the 100-key limit).
* HTML tear-sheet layout, chart library (`plotly` standalone HTML or embedded SVG/Canvas), and styling.
* Exact Swarm worker split during implementation (e.g., Worker A: local Python engine + data + tests; Worker B: quant validation + prop simulator + tear sheets; Worker C: StrategyTune TypeScript strategy + timeline signals + parity bridge).
