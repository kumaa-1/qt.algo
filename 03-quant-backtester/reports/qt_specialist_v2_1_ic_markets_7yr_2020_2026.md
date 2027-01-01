# QT-Specialist v2.1 IC Markets 7yr 2020-2026

> **Scope, Currency & News-Rule Disclosure**
> - Single-shot authorized 2025-2026 Locked OOS appended to 2020-2024 on frozen ES QT-Q1X v1 + NQ NY-AMDX v8 (0.50%/leg, USD).
> - 2025-2026 OOS Combined: 232t, 1x PF=0.902, Net=$-5,611.33 USD.
> - ES news violations (2025-2026): 0; NQ v8 news overlaps (2025-2026): 5 (Swing/news-permissive tier only).


## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 761 |
| Win Rate | 39.4% |
| Profit Factor | 1.26 |
| Expectancy (R) | 0.122 |
| Total R | 93.17 |
| Net PnL ($) | 46584.81 |
| Return % | 46.58% |
| Sharpe (Ann.) | 0.89 |
| Sortino (Ann.) | 1.77 |
| Max DD % | 7.15% |
| Calmar | 0.90 |
| Ulcer Index | 2.52 |
| DSR | 0.021 |
| Max Loss Streak | 11 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | FAIL | 1.26 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.26, A+ E[R]=0.122 (n=761), IS+WF trades=761 |
| G2 | Deflated Sharpe | FAIL | 0.021 | DSR >= 0.95 | DSR=0.021 |
| G3 | Parameter Plateau | N/A | 100.0% | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 56.0% / Blowup 14.9% / Funded 16.4% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.2%, med_days=293 |
| G5 | Cost Stress (2x) | FAIL | 1.09 | 2x Stress PF >= 1.15 | stress2x_pf=1.09 |
| G6 | Broker Parity | FAIL | Mismatch | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=0.7% (761 vs 756), IC 1x PF=1.261, Pep 1x PF=1.180 |
| G7 | Regime Stability | PASS | 43.3% | Multi-year max year <= 60% net R | max_year_r_share=43.3% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 761 | 39.4% | 1.26 | 0.122 | 93.17 | 46584.81 | 11 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 718 | 39.4% | 1.25 | 0.117 | 84.02 | 42012.48 | 11 |
| NY_PM | 26 | 34.6% | 1.59 | 0.265 | 6.88 | 3441.37 | 7 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 748 | 39.6% | 1.25 | 0.117 | 87.74 | 43872.35 | 11 |
| 2 | 13 | 30.8% | 1.87 | 0.417 | 5.42 | 2712.46 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.50% | 78.5% | 71.3% | 56.0% | 14.9% | 0.2% | 293 | 16.4% | 2.88% | FAIL |

## Regime Attribution

- **Max Year R Share:** 43.3% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 143 | 37.8% | 1.03 | 2.33 | 0.016 |
| 2021 | 104 | 42.3% | 1.38 | 18.38 | 0.177 |
| 2022 | 88 | 45.5% | 2.14 | 36.19 | 0.411 |
| 2023 | 98 | 44.9% | 1.96 | 40.36 | 0.412 |
| 2024 | 96 | 35.4% | 1.14 | 7.13 | 0.074 |
| 2025 | 126 | 36.5% | 0.92 | -5.25 | -0.042 |
| 2026 | 106 | 35.8% | 0.88 | -5.97 | -0.056 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 718 | 39.4% | 1.25 | 84.02 | 0.117 |
| NY_PM | 26 | 34.6% | 1.59 | 6.88 | 0.265 |
| OTHER | 17 | 47.1% | 1.32 | 2.26 | 0.133 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 116 | 38.8% | 1.29 | 14.89 | 0.128 |
| Mon | 184 | 45.7% | 1.46 | 31.33 | 0.170 |
| Thu | 138 | 39.1% | 1.48 | 32.98 | 0.239 |
| Tue | 149 | 35.6% | 0.89 | -8.96 | -0.060 |
| Wed | 174 | 36.8% | 1.27 | 22.93 | 0.132 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 761 | 39.4% | 1.26 | 93.17 | 0.122 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 748 | 39.6% | 1.25 | 87.74 | 0.117 |
| 2 | 13 | 30.8% | 1.87 | 5.42 | 0.417 |