# Milestone 3 — Walk-Forward, Parameter Plateau & Multi-Broker Parity (`2020–2024`)

- **Evaluated Splits:** IS `2020-01-01..2023-12-31` (`2019-12-31` warmup) + WF `2024-01-01..2024-12-31` | **Locked OOS `2025–2026`:** **SEALED / UNTOUCHED**
- **StrategyTune `2024` Export Window:** `2024-01-01..2024-12-30` (365-day Free-tier leap-year cap; Dec 31 omitted; Python `2024-12-31` trades for C1: `0`, C2: `0`)
- **Strategy Hash (`ny_amdx.py` SHA-256 prefix):** `b45628b194ecd089` | **True Cumulative Selection Trials (`N`):** `28`
- **Frozen Primary Candidate (C1):** `m2_syn_pct030_aplus_be1r` (`pct_price=0.0030`, `trade_b_setups=False`, `management_mode=be_1r`)
- **Frozen Backup Candidate (C2):** `m2_syn_pct030_aplus_be1_5r` (`pct_price=0.0030`, `trade_b_setups=False`, `management_mode=be_1_5r`)
- **Reference Baseline (`set_and_forget`):** `m2_syn_pct030_aplus_sf` (matches ST diagnostic `2024` IC Markets `77` trades, `-$3,213.54`, MaxDD `$11,935.97`)

> **OOS Readiness Verdict:** **LOCKED / DO NOT UNLOCK OOS 2025–2026 YET — Milestone 3 does NOT clear all promotion gates. See exact PASS/FAIL breakdown across IS, WF 2024, IS+WF 2020–2024, and real-tick StrategyTune 2024 below.**

## 1. Per-Split Promotion Gate Scorecard (G1–G7, Primary C1)

| Split / Engine | Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- | --- |
| C1 IS (2020–2023) | G1 | Expectancy & PF | PASS | 1.59 | PF >= 1.40, A+ E[R] > 0, IS+WF >= 100 | PF=1.59, A+ E[R]=0.304 (n=211), IS+WF trades=287 |
| C1 IS (2020–2023) | G2 | Deflated Sharpe | DIAGNOSTIC | 0.554 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| C1 IS (2020–2023) | G3 | Parameter Plateau | PASS | 100.0% | >= 75% cells PF >= 1.20 | plateau_pass_rate=100.0% |
| C1 IS (2020–2023) | G4 | Prop Monte Carlo | FAIL | Pass 61.9% / Blowup 8.4% / Funded 8.8% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.3%, med_days=288 |
| C1 IS (2020–2023) | G5 | Cost Stress (2x) | PASS | 1.38 | 2x Stress PF >= 1.15 | stress2x_pf=1.38 |
| C1 IS (2020–2023) | G6 | Broker Parity | N/A | — | +/-10% trades, both PF >= 1.30 | N/A on IS |
| C1 IS (2020–2023) | G7 | Regime Stability | PASS | 47.6% | Multi-year max year <= 60% net R | max_year_r_share=47.6% |
| C1 WF (2024) | G1 | Expectancy & PF | FAIL | 0.96 | PF >= 1.25, A+ E[R] > 0, IS+WF >= 100 | PF=0.96, A+ E[R]=-0.023 (n=76), IS+WF trades=287 |
| C1 WF (2024) | G2 | Deflated Sharpe | FAIL | 0.016 | DSR >= 0.95 | DSR=0.016 |
| C1 WF (2024) | G3 | Parameter Plateau | N/A | 100.0% | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| C1 WF (2024) | G4 | Prop Monte Carlo | FAIL | Pass 0.4% / Blowup 11.3% / Funded 0.9% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=0.0%, med_days=388 |
| C1 WF (2024) | G5 | Cost Stress (2x) | FAIL | 0.84 | 2x Stress PF >= 1.15 | stress2x_pf=0.84 |
| C1 WF (2024) | G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | trade_diff=6.5% (77 vs 72), 1x PF IC=1.02/Pep=0.93 (raw IC=1.10/Pep=1.01) |
| C1 WF (2024) | G7 | Regime Stability | ATTRIBUTION | 0.0% | Multi-year max year <= 60% net R | Attribution only on single-year WF / StrategyTune |
| C1 IS+WF (2020–2024) | G1 | Expectancy & PF | PASS | 1.41 | PF >= 1.25, A+ E[R] > 0, IS+WF >= 100 | PF=1.41, A+ E[R]=0.218 (n=287), IS+WF trades=287 |
| C1 IS+WF (2020–2024) | G2 | Deflated Sharpe | FAIL | 0.442 | DSR >= 0.95 | DSR=0.442 |
| C1 IS+WF (2020–2024) | G3 | Parameter Plateau | PASS | 100.0% | >= 75% cells PF >= 1.20 | IS 2020-2023 plateau=54/54 (100.0%) |
| C1 IS+WF (2020–2024) | G4 | Prop Monte Carlo | FAIL | Pass 50.5% / Blowup 14.1% / Funded 13.6% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.2%, med_days=306 |
| C1 IS+WF (2020–2024) | G5 | Cost Stress (2x) | PASS | 1.24 | 2x Stress PF >= 1.15 | stress2x_pf=1.24 |
| C1 IS+WF (2020–2024) | G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | trade_diff=6.5% (77 vs 72), 1x PF IC=1.02/Pep=0.93 (raw IC=1.10/Pep=1.01) |
| C1 IS+WF (2020–2024) | G7 | Regime Stability | PASS | 48.9% | Multi-year max year <= 60% net R | IS+WF 2020-2024 max_year_r_share=48.9% |
| C1 ST IC 2024 (1×) | G1 | Expectancy & PF | FAIL | 1.02 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.02 |
| C1 ST IC 2024 (1×) | G2 | Deflated Sharpe | DIAGNOSTIC | 0.023 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| C1 ST IC 2024 (1×) | G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| C1 ST IC 2024 (1×) | G4 | Prop Monte Carlo | FAIL | Pass 1.1% / Blowup 8.3% / Funded 0.9% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=0.0%, med_days=414 |
| C1 ST IC 2024 (1×) | G5 | Cost Stress (2x) | FAIL | 0.87 | 2x Stress PF >= 1.15 | stress2x_pf=0.87 |
| C1 ST IC 2024 (1×) | G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | trade_diff=6.5% (77 vs 72), 1x PF IC=1.02/Pep=0.93 (raw IC=1.10/Pep=1.01) |
| C1 ST IC 2024 (1×) | G7 | Regime Stability | ATTRIBUTION | N/A | Multi-year max year <= 60% net R | Attribution only on single-year WF / StrategyTune |
| C1 ST Pep 2024 (1×) | G1 | Expectancy & PF | FAIL | 0.93 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=0.93 |
| C1 ST Pep 2024 (1×) | G2 | Deflated Sharpe | DIAGNOSTIC | 0.014 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| C1 ST Pep 2024 (1×) | G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| C1 ST Pep 2024 (1×) | G4 | Prop Monte Carlo | FAIL | Pass 0.4% / Blowup 12.4% / Funded 0.7% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=0.0%, med_days=405 |
| C1 ST Pep 2024 (1×) | G5 | Cost Stress (2x) | FAIL | 0.80 | 2x Stress PF >= 1.15 | stress2x_pf=0.80 |
| C1 ST Pep 2024 (1×) | G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | trade_diff=6.5% (77 vs 72), 1x PF IC=1.02/Pep=0.93 (raw IC=1.10/Pep=1.01) |
| C1 ST Pep 2024 (1×) | G7 | Regime Stability | ATTRIBUTION | N/A | Multi-year max year <= 60% net R | Attribution only on single-year WF / StrategyTune |

## 2. Frozen Candidates — IS vs WF `2024` vs Combined `IS+WF` (`2020–2024`, Python M15)

| Candidate | Period | Trades | WR | PF (1×) | PF (2×) | E[R] | Total R | Net PnL ($) | Max DD% | Sharpe | DSR (N=28) | Best Prop (Pass/Blow/Funded) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| m2_syn_pct030_aplus_be1r | IS 2020–23 | 211 | 27.5% | 1.587 | 1.383 | 0.304 | 64.22 | 32108.71 | 5.43 | 1.06 | 0.554 | 0.50%: 61.9%/8.4%/8.8% |
| m2_syn_pct030_aplus_be1r | WF 2024 | 76 | 21.1% | 0.957 | 0.837 | -0.023 | -1.77 | -885.16 | 7.57 | -0.13 | 0.016 | 0.25%: 0.4%/11.3%/0.9% |
| m2_syn_pct030_aplus_be1r | IS+WF 2020–24 | 287 | 25.8% | 1.414 | 1.238 | 0.218 | 62.45 | 31223.55 | 5.80 | 0.84 | 0.442 | 0.50%: 50.5%/14.1%/13.6% |
| m2_syn_pct030_aplus_be1_5r | IS 2020–23 | 211 | 28.0% | 1.447 | 1.293 | 0.259 | 54.75 | 27373.61 | 6.28 | 0.89 | 0.396 | 0.50%: 53.9%/13.6%/13.4% |
| m2_syn_pct030_aplus_be1_5r | WF 2024 | 76 | 21.1% | 0.825 | 0.773 | -0.111 | -8.42 | -4209.63 | 9.63 | -0.60 | 0.006 | 0.25%: 0.1%/31.4%/3.3% |
| m2_syn_pct030_aplus_be1_5r | IS+WF 2020–24 | 287 | 26.1% | 1.271 | 1.152 | 0.161 | 46.33 | 23163.98 | 7.62 | 0.61 | 0.241 | 0.50%: 39.4%/23.5%/19.8% |
| m2_syn_pct030_aplus_sf | IS 2020–23 | 210 | 30.5% | 1.308 | 1.167 | 0.216 | 45.32 | 22661.14 | 6.62 | 0.71 | 0.253 | 0.50%: 46.5%/23.1%/21.1% |
| m2_syn_pct030_aplus_sf | WF 2024 | 76 | 23.7% | 0.784 | 0.702 | -0.158 | -11.99 | -5995.98 | 9.92 | -0.83 | 0.004 | 0.25%: 0.1%/47.0%/6.9% |
| m2_syn_pct030_aplus_sf | IS+WF 2020–24 | 286 | 28.7% | 1.165 | 1.042 | 0.117 | 33.33 | 16665.17 | 8.12 | 0.42 | 0.127 | 0.25%: 5.1%/3.6%/0.5% |

### Calendar Year Stability (`IS+WF 2020–2024`)

| Candidate | Year | Trades | WR | PF | E[R] | Total R |
| --- | --- | --- | --- | --- | --- | --- |
| m2_syn_pct030_aplus_be1r | 2020 | 39 | 17.9% | 1.072 | 0.041 | 1.60 |
| m2_syn_pct030_aplus_be1r | 2021 | 69 | 27.5% | 1.681 | 0.322 | 22.21 |
| m2_syn_pct030_aplus_be1r | 2022 | 23 | 17.4% | 1.721 | 0.428 | 9.84 |
| m2_syn_pct030_aplus_be1r | 2023 | 80 | 35.0% | 1.747 | 0.382 | 30.57 |
| m2_syn_pct030_aplus_be1r | 2024 | 76 | 21.1% | 0.957 | -0.023 | -1.77 |
| m2_syn_pct030_aplus_be1_5r | 2020 | 39 | 17.9% | 0.906 | -0.064 | -2.48 |
| m2_syn_pct030_aplus_be1_5r | 2021 | 69 | 29.0% | 1.515 | 0.288 | 19.85 |
| m2_syn_pct030_aplus_be1_5r | 2022 | 23 | 17.4% | 1.497 | 0.339 | 7.80 |
| m2_syn_pct030_aplus_be1_5r | 2023 | 80 | 35.0% | 1.706 | 0.370 | 29.58 |
| m2_syn_pct030_aplus_be1_5r | 2024 | 76 | 21.1% | 0.825 | -0.111 | -8.42 |

- **C1 `IS+WF` Max Year R Share:** `48.9%` (`PASS`)
- **C2 `IS+WF` Max Year R Share:** `63.9%` (`FAIL`)

### `2024` Quarterly Walk-Forward (`Q1–Q4`)

| Candidate | Quarter | Trades | W/L | WR | PF | E[R] | Total R | Net PnL ($) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| m2_syn_pct030_aplus_be1r | Q1 | 31 | 9/22 | 29.0% | 1.371 | 0.178 | 5.52 | 2759.01 |
| m2_syn_pct030_aplus_be1r | Q2 | 17 | 4/13 | 23.5% | 0.800 | -0.123 | -2.09 | -1044.40 |
| m2_syn_pct030_aplus_be1r | Q3 | 15 | 1/14 | 6.7% | 0.575 | -0.209 | -3.13 | -1565.68 |
| m2_syn_pct030_aplus_be1r | Q4 | 13 | 2/11 | 15.4% | 0.766 | -0.159 | -2.07 | -1034.09 |
| m2_syn_pct030_aplus_be1_5r | Q1 | 31 | 9/22 | 29.0% | 1.170 | 0.095 | 2.96 | 1477.93 |
| m2_syn_pct030_aplus_be1_5r | Q2 | 17 | 4/13 | 23.5% | 0.728 | -0.183 | -3.12 | -1559.13 |
| m2_syn_pct030_aplus_be1_5r | Q3 | 15 | 1/14 | 6.7% | 0.450 | -0.345 | -5.18 | -2590.72 |
| m2_syn_pct030_aplus_be1_5r | Q4 | 13 | 2/11 | 15.4% | 0.688 | -0.237 | -3.08 | -1537.70 |
| m2_syn_pct030_aplus_sf | Q1 | 31 | 9/22 | 29.0% | 1.035 | 0.022 | 0.69 | 342.57 |
| m2_syn_pct030_aplus_sf | Q2 | 17 | 4/13 | 23.5% | 0.669 | -0.243 | -4.13 | -2065.58 |
| m2_syn_pct030_aplus_sf | Q3 | 15 | 2/13 | 13.3% | 0.448 | -0.494 | -7.40 | -3702.46 |
| m2_syn_pct030_aplus_sf | Q4 | 13 | 3/10 | 23.1% | 0.884 | -0.088 | -1.14 | -570.50 |

## 3. Gate 3 — IS `±20%` Parameter-Plateau Grid (`2020–2023`, Diagnostic Only)

**Result:** `54 / 54` cells (`100.0%`) achieved `PF >= 1.20` and `total_r > 0` → **PASS** (Threshold: `>= 75%`).

### Per-Axis Marginal Plateau Stability

| Axis | Value | Cells | Pass/Tot | Pass % | Mean PF | Min PF | Max PF | Mean Total R |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sl_cap_pct | 0.0024 | 18 | 18/18 | 100.0% | 1.589 | 1.501 | 1.655 | 41.01 |
| sl_cap_pct | 0.003 | 18 | 18/18 | 100.0% | 1.567 | 1.511 | 1.628 | 61.25 |
| sl_cap_pct | 0.0036 | 18 | 18/18 | 100.0% | 1.432 | 1.392 | 1.476 | 58.00 |
| reaction_lookback_bars | 6 | 18 | 18/18 | 100.0% | 1.495 | 1.392 | 1.588 | 49.33 |
| reaction_lookback_bars | 8 | 18 | 18/18 | 100.0% | 1.572 | 1.446 | 1.655 | 56.78 |
| reaction_lookback_bars | 10 | 18 | 18/18 | 100.0% | 1.521 | 1.414 | 1.604 | 54.15 |
| min_h1_fvg_pts | 1.6 | 18 | 18/18 | 100.0% | 1.529 | 1.392 | 1.655 | 53.42 |
| min_h1_fvg_pts | 2.0 | 18 | 18/18 | 100.0% | 1.529 | 1.392 | 1.655 | 53.42 |
| min_h1_fvg_pts | 2.4 | 18 | 18/18 | 100.0% | 1.529 | 1.392 | 1.655 | 53.42 |
| fractal_k | 1 | 27 | 27/27 | 100.0% | 1.512 | 1.392 | 1.638 | 52.55 |
| fractal_k | 2 | 27 | 27/27 | 100.0% | 1.547 | 1.415 | 1.655 | 54.30 |

## 4. Anchored Rolling-Refit Audit (`2020–2024`, 8 Pre-Registered Candidates)

**Overall WFE:** `0.836` | **Mean IS Sharpe:** `0.906` | **Mean OOS Sharpe:** `0.758` | **Stitched OOS (`2022–2024`):** `179` trades, `PF 1.402`, `Total R 38.64`.

| Fold | IS Window | OOS Window | Selected | IS Sharpe | OOS Sharpe | OOS PF | OOS Total R | Fold WFE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Fold 1 | 2020-01-01..2021-12-31 | 2022-01-01..2022-12-31 | pct030_aplus_be1r | 0.84 | 0.75 | 1.721 | 9.84 | 0.886 |
| Fold 2 | 2020-01-01..2022-12-31 | 2023-01-01..2023-12-31 | pct030_aplus_be1r | 0.81 | 1.66 | 1.747 | 30.57 | 2.037 |
| Fold 3 | 2020-01-01..2023-12-31 | 2024-01-01..2024-12-31 | pct030_aplus_be1r | 1.06 | -0.13 | 0.957 | -1.77 | -0.122 |

## 5. Gate 6 — StrategyTune `2024` Real-Tick Multi-Broker Parity (`IC Markets` vs `Pepperstone`)

| Run | Trades | W/L | WR | Raw PF ($) | 1× Overlay PF ($) | 2× Stress PF ($) | 1× Max DD% | BE Loss / Small BE Win |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1 be_1r — IC Markets | 77 | 19/56 | 24.7% | 1.103 ($2079.90) | 1.018 ($379.20) | 0.869 ($-3191.88) | 7.28 | 19 / 3 |
| C1 be_1r — Pepperstone | 72 | 14/52 | 19.4% | 1.013 ($236.19) | 0.934 ($-1313.91) | 0.797 ($-4596.93) | 5.62 | 21 / 3 |
| C2 be_1_5r — IC Markets | 77 | 19/58 | 24.7% | 0.930 ($-1666.66) | 0.867 ($-3367.36) | 0.754 ($-6936.97) | 9.82 | 11 / 3 |
| C2 be_1_5r — Pepperstone | 72 | 16/52 | 22.2% | 0.825 ($-4041.29) | 0.771 ($-5591.39) | 0.673 ($-8881.96) | 8.29 | 10 / 4 |

### Broker Parity Verdict (`±10%` trades AND both `PF >= 1.30`)

| Pair | Trades (IC vs Pep, Diff) | Raw PF (IC vs Pep) | 1× Overlay PF (IC vs Pep) | Raw G6 | 1× G6 |
| --- | --- | --- | --- | --- | --- |
| C1 be_1r (IC vs Pep) | 77 vs 72 (6.5%) | 1.103 vs 1.013 | 1.018 vs 0.934 | FAIL | FAIL |
| C2 be_1_5r (IC vs Pep) | 77 vs 72 (6.5%) | 0.930 vs 0.825 | 0.867 vs 0.771 | FAIL | FAIL |

### Bar-vs-Tick `be_1r` / `be_1_5r` Divergence Diagnostics (`PY 2024-01-01..2024-12-30` vs `ST IC Markets`)

| Comparison | Trades (PY/ST) | Matched | PY Matched R | ST Matched R | Mean ΔR | Outcome Transitions |
| --- | --- | --- | --- | --- | --- | --- |
| C1 be_1r (PY 365d vs ST IC Raw) | 76 / 77 | 75 | -1.75 | 4.12 | 0.078 | PY:FULL_SL -> ST:FULL_SL: 37; PY:BE_STOP -> ST:BE_STOP: 16; PY:EOD -> ST:EOD: 12; PY:TP -> ST:TP: 8; PY:FULL_SL -> ST:TP: 1; PY:FULL_SL -> ST:BE_STOP: 1 |
| C1 be_1r (PY 365d vs ST IC 1×) | 76 / 77 | 75 | -1.75 | 0.82 | 0.034 | PY:FULL_SL -> ST:FULL_SL: 37; PY:BE_STOP -> ST:BE_STOP: 16; PY:EOD -> ST:EOD: 12; PY:TP -> ST:TP: 8; PY:FULL_SL -> ST:TP: 1; PY:FULL_SL -> ST:BE_STOP: 1 |
| C2 be_1_5r (PY 365d vs ST IC Raw) | 76 / 77 | 75 | -8.40 | -3.39 | 0.067 | PY:FULL_SL -> ST:FULL_SL: 44; PY:EOD -> ST:EOD: 13; PY:BE_STOP -> ST:BE_STOP: 9; PY:TP -> ST:TP: 8; PY:FULL_SL -> ST:TP: 1 |

#### Largest C1 `be_1r` Divergences (`|ΔR| >= 0.75R`, sorted most negative first)

| Date | Side | Python M15 | ST IC Raw | ΔR (ST−PY) |
| --- | --- | --- | --- | --- |
| 2024-02-13 | Long | FULL_SL (-1.03R) | FULL_SL (-2.12R) | -1.09R |
| 2024-11-28 | Short | FULL_SL (-1.17R) | BE_STOP (+0.00R) | +1.17R |
| 2024-04-05 | Short | FULL_SL (-1.04R) | TP (+3.40R) | +4.43R |

## 6. Prop-Firm Monte Carlo Risk Sweep (`10,000` Paths, `0.25% / 0.50% / 1.00%`)

### Python Engine (`IS`, `WF 2024`, `IS+WF 2020–2024`)

| Cohort | Risk % | P1 Pass | P2 (cond.) | Combined Pass | Blowup | 60d Pass | Med Days | Funded 126d Blowup | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1 IS 2020–23 | 0.25% | 54.1% | 29.2% | 15.8% | 0.2% | 0.0% | 409 | 0.0% | FAIL |
| C1 IS 2020–23 | 0.50% | 83.0% | 74.6% | 61.9% | 8.4% | 0.3% | 288 | 8.8% | FAIL |
| C1 IS 2020–23 | 1.00% | 62.0% | 69.7% | 43.3% | 56.6% | 7.6% | 116 | 60.2% | FAIL |
| C1 WF 2024 | 0.25% | 6.6% | 5.3% | 0.4% | 11.3% | 0.0% | 388 | 0.9% | FAIL |
| C1 WF 2024 | 0.50% | 30.1% | 35.2% | 10.6% | 54.0% | 0.0% | 308 | 36.2% | FAIL |
| C1 WF 2024 | 1.00% | 31.4% | 42.7% | 13.4% | 86.5% | 2.6% | 106 | 85.0% | FAIL |
| C1 IS+WF 2020–24 | 0.25% | 42.9% | 23.6% | 10.2% | 0.7% | 0.0% | 409 | 0.1% | FAIL |
| C1 IS+WF 2020–24 | 0.50% | 75.5% | 66.9% | 50.5% | 14.1% | 0.2% | 306 | 13.6% | FAIL |
| C1 IS+WF 2020–24 | 1.00% | 55.8% | 65.5% | 36.5% | 63.3% | 6.6% | 115 | 66.0% | FAIL |
| C2 IS+WF 2020–24 | 0.25% | 32.6% | 19.7% | 6.4% | 1.3% | 0.0% | 406 | 0.2% | FAIL |
| C2 IS+WF 2020–24 | 0.50% | 66.0% | 59.8% | 39.4% | 23.5% | 0.2% | 299 | 19.8% | FAIL |
| C2 IS+WF 2020–24 | 1.00% | 50.6% | 60.7% | 30.7% | 69.1% | 6.0% | 111 | 71.0% | FAIL |

### StrategyTune `2024` Real Ticks (`1×` Cost Overlay)

| Broker Run | Risk % | P1 Pass | P2 (cond.) | Combined Pass | Blowup | 60d Pass | Med Days | Funded 126d Blowup | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1 be_1r — IC Markets | 0.25% | 12.0% | 9.6% | 1.1% | 8.3% | 0.0% | 414 | 0.9% | FAIL |
| C1 be_1r — IC Markets | 0.50% | 41.1% | 43.1% | 17.7% | 44.6% | 0.1% | 306 | 28.8% | FAIL |
| C1 be_1r — IC Markets | 1.00% | 49.6% | 57.5% | 28.5% | 70.9% | 3.7% | 135 | 70.5% | FAIL |
| C1 be_1r — Pepperstone | 0.25% | 6.0% | 6.0% | 0.4% | 12.4% | 0.0% | 405 | 0.7% | FAIL |
| C1 be_1r — Pepperstone | 0.50% | 27.8% | 32.3% | 9.0% | 53.7% | 0.0% | 315 | 30.9% | FAIL |
| C1 be_1r — Pepperstone | 1.00% | 40.5% | 50.5% | 20.5% | 78.7% | 2.6% | 137 | 73.4% | FAIL |
| C2 be_1_5r — IC Markets | 0.25% | 4.0% | 5.3% | 0.2% | 26.9% | 0.0% | 418 | 3.0% | FAIL |
| C2 be_1_5r — IC Markets | 0.50% | 21.8% | 29.8% | 6.5% | 71.3% | 0.0% | 280 | 45.7% | FAIL |
| C2 be_1_5r — IC Markets | 1.00% | 34.8% | 46.0% | 16.0% | 83.7% | 3.1% | 112 | 81.2% | FAIL |
| C2 be_1_5r — Pepperstone | 0.25% | 1.3% | 4.7% | 0.1% | 41.8% | 0.0% | 411 | 4.1% | FAIL |
| C2 be_1_5r — Pepperstone | 0.50% | 12.3% | 21.2% | 2.6% | 83.1% | 0.0% | 271 | 51.9% | FAIL |
| C2 be_1_5r — Pepperstone | 1.00% | 25.2% | 35.7% | 9.0% | 90.8% | 1.9% | 113 | 86.0% | FAIL |

## 7. Full 54-Cell Gate 3 IS Sensitivity Grid (`2020–2023`)

| sl_cap_pct | reaction_lookback_bars | min_h1_fvg_pts | fractal_k | total_trades | win_rate | profit_factor | expectancy_r | total_r | net_pnl_usd | sharpe_annual | max_dd_pct | passed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.0024 | 6 | 1.600 | 1 | 132 | 0.235 | 1.501 | 0.271 | 35.816 | 17907.897 | 0.744 | 6.241 | True |
| 0.0024 | 6 | 1.600 | 2 | 129 | 0.233 | 1.546 | 0.293 | 37.823 | 18911.348 | 0.768 | 6.084 | True |
| 0.0024 | 6 | 2.000 | 1 | 132 | 0.235 | 1.501 | 0.271 | 35.816 | 17907.897 | 0.744 | 6.241 | True |
| 0.0024 | 6 | 2.000 | 2 | 129 | 0.233 | 1.546 | 0.293 | 37.823 | 18911.348 | 0.768 | 6.084 | True |
| 0.0024 | 6 | 2.400 | 1 | 132 | 0.235 | 1.501 | 0.271 | 35.816 | 17907.897 | 0.744 | 6.241 | True |
| 0.0024 | 6 | 2.400 | 2 | 129 | 0.233 | 1.546 | 0.293 | 37.823 | 18911.348 | 0.768 | 6.084 | True |
| 0.0024 | 8 | 1.600 | 1 | 133 | 0.241 | 1.638 | 0.333 | 44.330 | 22164.893 | 0.888 | 5.808 | True |
| 0.0024 | 8 | 1.600 | 2 | 130 | 0.238 | 1.655 | 0.339 | 44.028 | 22013.904 | 0.888 | 5.689 | True |
| 0.0024 | 8 | 2.000 | 1 | 133 | 0.241 | 1.638 | 0.333 | 44.330 | 22164.893 | 0.888 | 5.808 | True |
| 0.0024 | 8 | 2.000 | 2 | 130 | 0.238 | 1.655 | 0.339 | 44.028 | 22013.904 | 0.888 | 5.689 | True |
| 0.0024 | 8 | 2.400 | 1 | 133 | 0.241 | 1.638 | 0.333 | 44.330 | 22164.893 | 0.888 | 5.808 | True |
| 0.0024 | 8 | 2.400 | 2 | 130 | 0.238 | 1.655 | 0.339 | 44.028 | 22013.904 | 0.888 | 5.689 | True |
| 0.0024 | 10 | 1.600 | 1 | 137 | 0.234 | 1.589 | 0.308 | 42.196 | 21098.081 | 0.844 | 5.808 | True |
| 0.0024 | 10 | 1.600 | 2 | 134 | 0.231 | 1.604 | 0.313 | 41.894 | 20947.092 | 0.843 | 5.689 | True |
| 0.0024 | 10 | 2.000 | 1 | 137 | 0.234 | 1.589 | 0.308 | 42.196 | 21098.081 | 0.844 | 5.808 | True |
| 0.0024 | 10 | 2.000 | 2 | 134 | 0.231 | 1.604 | 0.313 | 41.894 | 20947.092 | 0.843 | 5.689 | True |
| 0.0024 | 10 | 2.400 | 1 | 137 | 0.234 | 1.589 | 0.308 | 42.196 | 21098.081 | 0.844 | 5.808 | True |
| 0.0024 | 10 | 2.400 | 2 | 134 | 0.231 | 1.604 | 0.313 | 41.894 | 20947.092 | 0.843 | 5.689 | True |
| 0.0030 | 6 | 1.600 | 1 | 203 | 0.276 | 1.527 | 0.280 | 56.806 | 28402.987 | 0.970 | 5.459 | True |
| 0.0030 | 6 | 1.600 | 2 | 197 | 0.274 | 1.588 | 0.309 | 60.868 | 30433.900 | 1.025 | 5.387 | True |
| 0.0030 | 6 | 2.000 | 1 | 203 | 0.276 | 1.527 | 0.280 | 56.806 | 28402.987 | 0.970 | 5.459 | True |
| 0.0030 | 6 | 2.000 | 2 | 197 | 0.274 | 1.588 | 0.309 | 60.868 | 30433.900 | 1.025 | 5.387 | True |
| 0.0030 | 6 | 2.400 | 1 | 203 | 0.276 | 1.527 | 0.280 | 56.806 | 28402.987 | 0.970 | 5.459 | True |
| 0.0030 | 6 | 2.400 | 2 | 197 | 0.274 | 1.588 | 0.309 | 60.868 | 30433.900 | 1.025 | 5.387 | True |
| 0.0030 | 8 | 1.600 | 1 | 211 | 0.275 | 1.587 | 0.304 | 64.217 | 32108.710 | 1.062 | 5.428 | True |
| 0.0030 | 8 | 1.600 | 2 | 205 | 0.273 | 1.628 | 0.322 | 65.970 | 32985.183 | 1.099 | 5.357 | True |
| 0.0030 | 8 | 2.000 | 1 | 211 | 0.275 | 1.587 | 0.304 | 64.217 | 32108.710 | 1.062 | 5.428 | True |
| 0.0030 | 8 | 2.000 | 2 | 205 | 0.273 | 1.628 | 0.322 | 65.970 | 32985.183 | 1.099 | 5.357 | True |
| 0.0030 | 8 | 2.400 | 1 | 211 | 0.275 | 1.587 | 0.304 | 64.217 | 32108.710 | 1.062 | 5.428 | True |
| 0.0030 | 8 | 2.400 | 2 | 205 | 0.273 | 1.628 | 0.322 | 65.970 | 32985.183 | 1.099 | 5.357 | True |
| 0.0030 | 10 | 1.600 | 1 | 217 | 0.263 | 1.511 | 0.270 | 58.541 | 29270.550 | 0.966 | 5.983 | True |
| 0.0030 | 10 | 1.600 | 2 | 210 | 0.262 | 1.559 | 0.291 | 61.115 | 30557.482 | 1.015 | 5.881 | True |
| 0.0030 | 10 | 2.000 | 1 | 217 | 0.263 | 1.511 | 0.270 | 58.541 | 29270.550 | 0.966 | 5.983 | True |
| 0.0030 | 10 | 2.000 | 2 | 210 | 0.262 | 1.559 | 0.291 | 61.115 | 30557.482 | 1.015 | 5.881 | True |
| 0.0030 | 10 | 2.400 | 1 | 217 | 0.263 | 1.511 | 0.270 | 58.541 | 29270.550 | 0.966 | 5.983 | True |
| 0.0030 | 10 | 2.400 | 2 | 210 | 0.262 | 1.559 | 0.291 | 61.115 | 30557.482 | 1.015 | 5.881 | True |
| 0.0036 | 6 | 1.600 | 1 | 255 | 0.271 | 1.392 | 0.203 | 51.767 | 25883.569 | 0.855 | 6.698 | True |
| 0.0036 | 6 | 1.600 | 2 | 249 | 0.269 | 1.415 | 0.213 | 52.922 | 26460.925 | 0.867 | 6.607 | True |
| 0.0036 | 6 | 2.000 | 1 | 255 | 0.271 | 1.392 | 0.203 | 51.767 | 25883.569 | 0.855 | 6.698 | True |
| 0.0036 | 6 | 2.000 | 2 | 249 | 0.269 | 1.415 | 0.213 | 52.922 | 26460.925 | 0.867 | 6.607 | True |
| 0.0036 | 6 | 2.400 | 1 | 255 | 0.271 | 1.392 | 0.203 | 51.767 | 25883.569 | 0.855 | 6.698 | True |
| 0.0036 | 6 | 2.400 | 2 | 249 | 0.269 | 1.415 | 0.213 | 52.922 | 26460.925 | 0.867 | 6.607 | True |
| 0.0036 | 8 | 1.600 | 1 | 269 | 0.271 | 1.446 | 0.223 | 60.088 | 30044.159 | 0.962 | 5.625 | True |
| 0.0036 | 8 | 1.600 | 2 | 264 | 0.273 | 1.476 | 0.235 | 62.063 | 31031.677 | 0.999 | 5.474 | True |
| 0.0036 | 8 | 2.000 | 1 | 269 | 0.271 | 1.446 | 0.223 | 60.088 | 30044.159 | 0.962 | 5.625 | True |
| 0.0036 | 8 | 2.000 | 2 | 264 | 0.273 | 1.476 | 0.235 | 62.063 | 31031.677 | 0.999 | 5.474 | True |
| 0.0036 | 8 | 2.400 | 1 | 269 | 0.271 | 1.446 | 0.223 | 60.088 | 30044.159 | 0.962 | 5.625 | True |
| 0.0036 | 8 | 2.400 | 2 | 264 | 0.273 | 1.476 | 0.235 | 62.063 | 31031.677 | 0.999 | 5.474 | True |
| 0.0036 | 10 | 1.600 | 1 | 282 | 0.266 | 1.414 | 0.210 | 59.184 | 29591.954 | 0.931 | 6.088 | True |
| 0.0036 | 10 | 1.600 | 2 | 276 | 0.268 | 1.450 | 0.225 | 61.980 | 30989.930 | 0.981 | 5.919 | True |
| 0.0036 | 10 | 2.000 | 1 | 282 | 0.266 | 1.414 | 0.210 | 59.184 | 29591.954 | 0.931 | 6.088 | True |
| 0.0036 | 10 | 2.000 | 2 | 276 | 0.268 | 1.450 | 0.225 | 61.980 | 30989.930 | 0.981 | 5.919 | True |
| 0.0036 | 10 | 2.400 | 1 | 282 | 0.266 | 1.414 | 0.210 | 59.184 | 29591.954 | 0.931 | 6.088 | True |
| 0.0036 | 10 | 2.400 | 2 | 276 | 0.268 | 1.450 | 0.225 | 61.980 | 30989.930 | 0.981 | 5.919 | True |
