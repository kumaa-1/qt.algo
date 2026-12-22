# milestone1_st_2023_icmarkets

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 154 |
| Win Rate | 29.9% |
| Profit Factor | 1.07 |
| Expectancy (R) | -0.013 |
| Total R | -2.02 |
| Net PnL ($) | 3027.86 |
| Return % | 3.03% |
| Sharpe (Ann.) | 0.31 |
| Sortino (Ann.) | 0.62 |
| Max DD % | 7.97% |
| Calmar | 0.37 |
| Ulcer Index | 3.93 |
| DSR | 0.627 |
| Max Loss Streak | 10 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | FAIL | 1.07 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.07 |
| G2 | Deflated Sharpe | DIAGNOSTIC | 0.627 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 5.7% / Blowup 33.1% / Funded 15.8% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=0.0%, med_days=348 |
| G5 | Cost Stress (2x) | FAIL | 0.94 | 2x Stress PF >= 1.15 | stress2x_pf=0.94 |
| G6 | Broker Parity | N/A | — | +/-10% trades, both PF >= 1.30 | Parity data not provided |
| G7 | Regime Stability | ATTRIBUTION | 0.0% | Multi-year max year <= 60% net R | Attribution only on single-year WF / StrategyTune |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 120 | 25.8% | 0.95 | -0.079 | -9.50 | -1783.70 | 18 |
| NY_PM | 24 | 41.7% | 2.04 | 0.272 | 6.52 | 4154.41 | 5 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 126 | 28.6% | 1.09 | -0.013 | -1.69 | 3137.36 | 11 |
| 2 | 28 | 35.7% | 0.98 | -0.012 | -0.32 | -109.50 | 6 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25% | 22.9% | 25.1% | 5.7% | 33.1% | 0.0% | 348 | 15.8% | -0.34% | FAIL |
| 0.50% | 44.4% | 53.3% | 23.7% | 71.0% | 1.0% | 198 | 65.6% | -2.21% | FAIL |
| 1.00% | 46.2% | 55.7% | 25.8% | 74.2% | 13.6% | 58 | 84.9% | -2.74% | FAIL |

## Regime Attribution

- **Max Year R Share:** 0.0% (G7 Multi-Year Check: ATTRIBUTION)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2023 | 154 | 29.9% | 1.07 | -2.02 | -0.013 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 120 | 25.8% | 0.95 | -9.50 | -0.079 |
| NY_PM | 24 | 41.7% | 2.04 | 6.52 | 0.272 |
| OTHER | 10 | 50.0% | 1.33 | 0.95 | 0.095 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 25 | 32.0% | 1.26 | 1.23 | 0.049 |
| Mon | 28 | 14.3% | 0.17 | -21.58 | -0.771 |
| Thu | 30 | 33.3% | 1.36 | 3.44 | 0.115 |
| Tue | 33 | 36.4% | 1.43 | 8.60 | 0.261 |
| Wed | 38 | 31.6% | 1.29 | 6.29 | 0.165 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| MANUAL | 154 | 29.9% | 1.07 | -2.02 | -0.013 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 126 | 28.6% | 1.09 | -1.69 | -0.013 |
| 2 | 28 | 35.7% | 0.98 | -0.32 | -0.012 |
