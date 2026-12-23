# QT-Specialist v2.1 IC Markets 5Yr 2020-2024

> **Scope, Currency & News-Rule Disclosure**
> - Broker: IC Markets (icmarkets) | Window: 2020-01-01 to 2024-12-31 (single-shot 2024 WF, leap years end 12-30 per StrategyTune 365d cap) | Account Currency: USD ($100,000 start) | Frozen Risk: 0.50%/leg (max open 1.50%, daily breaker 2.0%).
> - Locked OOS (2025-2026) remains 100% untouched (OOS runs = 0). Selection trial budget untouched (N_v1 = 70, N_v2 = 17, pooled N = 87).
> - Standalone 2024 WF (1x overlay, USD): ES QT-Q1X v1 n=71 PF=0.925 Net=$-1467.75 | NQ v8 n=25 PF=1.864 Net=$+5024.21 | Combined n=96 PF=1.140 Net=$+3566.48.
> - Dual DSR (5Y daily returns, empirical std): N_v2=17 -> 0.9185 (null 0.9234) | Conservative Pooled N=87 -> 0.2767 (null 0.7576); tear sheet G2 uses pooled N=87.
> - G3 Reference (IS 2020-2023): ES QT-Q1X 27/27 box/SL + 3/3 RR (100%), NQ v8 54/54 (100%).
> - Per-leg +-5m CPI/NFP/FOMC news counts (5Y): ES QT-Q1X v1 = 0 (news-safe); NQ NY-AMDX v8 = 9 standalone (9 admitted) — Swing / news-permissive prop account tier only.
> - Inactivity (5Y combined 0.50%/leg): 30d breach prob = 0.35% (max gap = 27 cal days, gaps>=30d = 0). Daily PnL corr (ES vs NQ) = -0.049.
> - Note on tear sheet template thresholds: Task 4 G1/G6 specify PF >= 1.25; tearsheet.py's built-in G1 label checks PF >= 1.30 (generic StrategyTune default) and G6 text prints 1.30 while honoring Task 4's passes_g6 boolean.


## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 529 |
| Win Rate | 40.8% |
| Profit Factor | 1.43 |
| Expectancy (R) | 0.197 |
| Total R | 104.39 |
| Net PnL ($) | 52196.13 |
| Return % | 52.20% |
| Sharpe (Ann.) | 1.37 |
| Sortino (Ann.) | 2.89 |
| Max DD % | 5.31% |
| Calmar | 1.90 |
| Ulcer Index | 1.54 |
| DSR | 0.277 |
| Max Loss Streak | 11 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.43 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.43, A+ E[R]=0.197 (n=529), IS+WF trades=529 |
| G2 | Deflated Sharpe | FAIL | 0.277 | DSR >= 0.95 | DSR=0.277 |
| G3 | Parameter Plateau | N/A | 100.0% | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 78.1% / Blowup 5.4% / Funded 9.3% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.4%, med_days=258 |
| G5 | Cost Stress (2x) | PASS | 1.22 | 2x Stress PF >= 1.15 | stress2x_pf=1.22 |
| G6 | Broker Parity | PASS | Match | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=1.1% (529 vs 523), IC 1x PF=1.431, Pep 1x PF=1.336 |
| G7 | Regime Stability | PASS | 38.7% | Multi-year max year <= 60% net R | max_year_r_share=38.7% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 529 | 40.8% | 1.43 | 0.197 | 104.39 | 52196.13 | 11 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 506 | 40.7% | 1.40 | 0.184 | 93.17 | 46582.96 | 11 |
| NY_PM | 14 | 42.9% | 3.05 | 0.736 | 10.30 | 5149.54 | 2 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 521 | 41.1% | 1.41 | 0.188 | 98.10 | 49050.64 | 11 |
| 2 | 8 | 25.0% | 2.57 | 0.786 | 6.29 | 3145.50 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.35% | 86.6% | 69.1% | 59.9% | 0.9% | 0.0% | 337 | 1.5% | 3.43% | FAIL |
| 0.50% | 91.8% | 85.1% | 78.1% | 5.4% | 0.4% | 258 | 9.3% | 4.89% | FAIL |
| 0.65% | 91.5% | 89.9% | 82.2% | 12.3% | 2.4% | 202 | 21.4% | 5.96% | FAIL |

## Regime Attribution

- **Max Year R Share:** 38.7% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 143 | 37.8% | 1.03 | 2.33 | 0.016 |
| 2021 | 104 | 42.3% | 1.38 | 18.38 | 0.177 |
| 2022 | 88 | 45.5% | 2.14 | 36.19 | 0.411 |
| 2023 | 98 | 44.9% | 1.96 | 40.36 | 0.412 |
| 2024 | 96 | 35.4% | 1.14 | 7.13 | 0.074 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 506 | 40.7% | 1.40 | 93.17 | 0.184 |
| NY_PM | 14 | 42.9% | 3.05 | 10.30 | 0.736 |
| OTHER | 9 | 44.4% | 1.22 | 0.93 | 0.103 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 78 | 39.7% | 1.48 | 17.13 | 0.220 |
| Mon | 129 | 48.1% | 1.81 | 35.93 | 0.279 |
| Thu | 102 | 41.2% | 1.55 | 26.75 | 0.262 |
| Tue | 99 | 36.4% | 0.95 | -2.67 | -0.027 |
| Wed | 121 | 37.2% | 1.46 | 27.24 | 0.225 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 529 | 40.8% | 1.43 | 104.39 | 0.197 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 521 | 41.1% | 1.41 | 98.10 | 0.188 |
| 2 | 8 | 25.0% | 2.57 | 6.29 | 0.786 |