# QT-Specialist v2.1 Pepperstone 5Yr 2020-2024

> **Scope, Currency & News-Rule Disclosure**
> - Broker: Pepperstone (pepperstone) | Window: 2020-01-01 to 2024-12-31 (single-shot 2024 WF, leap years end 12-30 per StrategyTune 365d cap) | Account Currency: USD ($100,000 start) | Frozen Risk: 0.50%/leg (max open 1.50%, daily breaker 2.0%).
> - Locked OOS (2025-2026) remains 100% untouched (OOS runs = 0). Selection trial budget untouched (N_v1 = 70, N_v2 = 17, pooled N = 87).
> - Standalone 2024 WF (1x overlay, USD): ES QT-Q1X v1 n=74 PF=0.895 Net=$-2169.85 | NQ v8 n=22 PF=0.907 Net=$-625.61 | Combined n=96 PF=0.898 Net=$-2786.31.
> - Dual DSR (5Y daily returns, empirical std): N_v2=17 -> 0.7612 (null 0.7711) | Conservative Pooled N=87 -> 0.1092 (null 0.5119); tear sheet G2 uses pooled N=87.
> - G3 Reference (IS 2020-2023): ES QT-Q1X 27/27 box/SL + 3/3 RR (100%), NQ v8 54/54 (100%).
> - Per-leg +-5m CPI/NFP/FOMC news counts (5Y): ES QT-Q1X v1 = 0 (news-safe); NQ NY-AMDX v8 = 10 standalone (10 admitted) — Swing / news-permissive prop account tier only.
> - Inactivity (5Y combined 0.50%/leg): 30d breach prob = 0.33% (max gap = 33 cal days, gaps>=30d = 1). Daily PnL corr (ES vs NQ) = -0.039.
> - Note on tear sheet template thresholds: Task 4 G1/G6 specify PF >= 1.25; tearsheet.py's built-in G1 label checks PF >= 1.30 (generic StrategyTune default) and G6 text prints 1.30 while honoring Task 4's passes_g6 boolean.


## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 523 |
| Win Rate | 39.0% |
| Profit Factor | 1.34 |
| Expectancy (R) | 0.160 |
| Total R | 83.48 |
| Net PnL ($) | 41737.50 |
| Return % | 41.74% |
| Sharpe (Ann.) | 1.10 |
| Sortino (Ann.) | 2.27 |
| Max DD % | 7.61% |
| Calmar | 1.06 |
| Ulcer Index | 2.11 |
| DSR | 0.109 |
| Max Loss Streak | 12 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.34 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.34, A+ E[R]=0.160 (n=523), IS+WF trades=523 |
| G2 | Deflated Sharpe | FAIL | 0.109 | DSR >= 0.95 | DSR=0.109 |
| G3 | Parameter Plateau | N/A | 100.0% | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 67.4% / Blowup 9.8% / Funded 13.4% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.2%, med_days=276 |
| G5 | Cost Stress (2x) | FAIL | 1.14 | 2x Stress PF >= 1.15 | stress2x_pf=1.14 |
| G6 | Broker Parity | PASS | Match | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=1.1% (529 vs 523), IC 1x PF=1.431, Pep 1x PF=1.336 |
| G7 | Regime Stability | PASS | 47.5% | Multi-year max year <= 60% net R | max_year_r_share=47.5% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 523 | 39.0% | 1.34 | 0.160 | 83.48 | 41737.50 | 12 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 505 | 38.8% | 1.31 | 0.148 | 74.58 | 37289.47 | 12 |
| NY_PM | 13 | 46.2% | 2.76 | 0.686 | 8.91 | 4456.03 | 2 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 515 | 39.2% | 1.32 | 0.151 | 77.74 | 38870.04 | 12 |
| 2 | 8 | 25.0% | 2.80 | 0.717 | 5.73 | 2867.47 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.35% | 77.5% | 58.3% | 45.1% | 2.4% | 0.0% | 351 | 2.3% | 2.73% | FAIL |
| 0.50% | 86.1% | 78.3% | 67.4% | 9.8% | 0.2% | 276 | 13.4% | 3.94% | FAIL |
| 0.65% | 86.3% | 84.1% | 72.5% | 19.5% | 1.8% | 214 | 27.4% | 4.52% | FAIL |

## Regime Attribution

- **Max Year R Share:** 47.5% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 139 | 36.0% | 1.07 | 4.45 | 0.032 |
| 2021 | 108 | 39.8% | 1.26 | 13.83 | 0.128 |
| 2022 | 83 | 45.8% | 2.03 | 31.11 | 0.375 |
| 2023 | 97 | 44.3% | 1.91 | 39.65 | 0.409 |
| 2024 | 96 | 31.2% | 0.90 | -5.57 | -0.058 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 505 | 38.8% | 1.31 | 74.58 | 0.148 |
| NY_PM | 13 | 46.2% | 2.76 | 8.91 | 0.686 |
| OTHER | 5 | 40.0% | 0.99 | -0.02 | -0.003 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 76 | 36.8% | 1.21 | 7.51 | 0.099 |
| Mon | 119 | 46.2% | 1.61 | 25.16 | 0.211 |
| Thu | 104 | 39.4% | 1.43 | 23.03 | 0.221 |
| Tue | 97 | 36.1% | 0.98 | -0.88 | -0.009 |
| Wed | 127 | 35.4% | 1.45 | 28.65 | 0.226 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 523 | 39.0% | 1.34 | 83.48 | 0.160 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 515 | 39.2% | 1.32 | 77.74 | 0.151 |
| 2 | 8 | 25.0% | 2.80 | 5.73 | 0.717 |