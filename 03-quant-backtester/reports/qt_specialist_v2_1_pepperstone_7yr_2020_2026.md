# QT-Specialist v2.1 Pepperstone 7yr 2020-2026

> **Scope, Currency & News-Rule Disclosure**
> - Single-shot authorized 2025-2026 Locked OOS appended to 2020-2024 on frozen ES QT-Q1X v1 + NQ NY-AMDX v8 (0.50%/leg, USD).
> - 2025-2026 OOS Combined: 233t, 1x PF=0.841, Net=$-9,135.85 USD.
> - ES news violations (2025-2026): 0; NQ v8 news overlaps (2025-2026): 4 (Swing/news-permissive tier only).


## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 756 |
| Win Rate | 38.0% |
| Profit Factor | 1.18 |
| Expectancy (R) | 0.086 |
| Total R | 65.20 |
| Net PnL ($) | 32601.65 |
| Return % | 32.60% |
| Sharpe (Ann.) | 0.64 |
| Sortino (Ann.) | 1.23 |
| Max DD % | 9.45% |
| Calmar | 0.48 |
| Ulcer Index | 3.41 |
| DSR | 0.003 |
| Max Loss Streak | 12 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | FAIL | 1.18 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.18, A+ E[R]=0.086 (n=756), IS+WF trades=756 |
| G2 | Deflated Sharpe | FAIL | 0.003 | DSR >= 0.95 | DSR=0.003 |
| G3 | Parameter Plateau | N/A | 100.0% | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 41.6% / Blowup 21.0% / Funded 19.7% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.1%, med_days=305 |
| G5 | Cost Stress (2x) | FAIL | 1.02 | 2x Stress PF >= 1.15 | stress2x_pf=1.02 |
| G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=0.7% (761 vs 756), IC 1x PF=1.261, Pep 1x PF=1.180 |
| G7 | Regime Stability | FAIL | 60.8% | Multi-year max year <= 60% net R | max_year_r_share=60.8% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 756 | 38.0% | 1.18 | 0.086 | 65.20 | 32601.65 | 12 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 716 | 37.8% | 1.16 | 0.078 | 55.89 | 27945.56 | 12 |
| NY_PM | 26 | 38.5% | 1.80 | 0.323 | 8.41 | 4202.56 | 3 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 742 | 38.0% | 1.16 | 0.079 | 58.50 | 29249.65 | 12 |
| 2 | 14 | 35.7% | 2.25 | 0.479 | 6.70 | 3352.00 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.50% | 67.8% | 61.3% | 41.6% | 21.0% | 0.1% | 305 | 19.7% | 2.02% | FAIL |

## Regime Attribution

- **Max Year R Share:** 60.8% (G7 Multi-Year Check: FAIL)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 139 | 36.0% | 1.07 | 4.45 | 0.032 |
| 2021 | 108 | 39.8% | 1.26 | 13.83 | 0.128 |
| 2022 | 83 | 45.8% | 2.03 | 31.11 | 0.375 |
| 2023 | 97 | 44.3% | 1.91 | 39.65 | 0.409 |
| 2024 | 96 | 31.2% | 0.90 | -5.57 | -0.058 |
| 2025 | 128 | 35.9% | 0.84 | -10.96 | -0.086 |
| 2026 | 105 | 35.2% | 0.85 | -7.31 | -0.070 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 716 | 37.8% | 1.16 | 55.89 | 0.078 |
| NY_PM | 26 | 38.5% | 1.80 | 8.41 | 0.323 |
| OTHER | 14 | 42.9% | 1.16 | 0.91 | 0.065 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 114 | 36.8% | 1.11 | 5.82 | 0.051 |
| Mon | 174 | 44.8% | 1.29 | 18.89 | 0.109 |
| Thu | 141 | 37.6% | 1.40 | 29.54 | 0.210 |
| Tue | 151 | 34.4% | 0.90 | -8.73 | -0.058 |
| Wed | 176 | 35.2% | 1.22 | 19.68 | 0.112 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 756 | 38.0% | 1.18 | 65.20 | 0.086 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 742 | 38.0% | 1.16 | 58.50 | 0.079 |
| 2 | 14 | 35.7% | 2.25 | 6.70 | 0.479 |