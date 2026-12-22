# milestone0_leonqt

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 28 |
| Win Rate | 21.4% |
| Profit Factor | 0.84 |
| Expectancy (R) | -0.070 |
| Total R | -1.95 |
| Net PnL ($) | -861.90 |
| Return % | -8.62% |
| Sharpe (Ann.) | -0.96 |
| Sortino (Ann.) | -1.85 |
| Max DD % | 26.54% |
| Calmar | -2.15 |
| Ulcer Index | 12.56 |
| DSR | 0.364 |
| Max Loss Streak | 13 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | FAIL | 0.84 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=0.84 |
| G2 | Deflated Sharpe | DIAGNOSTIC | 0.364 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| G3 | Parameter Plateau | FORBIDDEN | FORBIDDEN | >= 75% cells PF >= 1.20 | OOS lock: parameter sweeps forbidden on 2025-2026 |
| G4 | Prop Monte Carlo | FAIL | Pass 19.1% / Blowup 80.9% / Funded 91.6% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=1.00%, 60d=14.8%, med_days=37 |
| G5 | Cost Stress (2x) | FAIL | 0.75 | 2x Stress PF >= 1.15 | stress2x_pf=0.75 |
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
| NY_AM | 18 | 22.2% | 0.76 | -0.134 | -2.41 | -817.15 | 8 |
| NY_PM | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 26 | 19.2% | 0.77 | -0.117 | -3.04 | -1221.46 | 14 |
| 2 | 2 | 50.0% | 2.43 | 0.544 | 1.09 | 359.56 | 1 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25% | 16.6% | 23.4% | 3.9% | 67.2% | 0.0% | 296 | 41.7% | -2.18% | FAIL |
| 0.50% | 33.2% | 45.6% | 15.1% | 84.4% | 1.8% | 136 | 82.4% | -3.21% | FAIL |
| 1.00% | 39.5% | 48.4% | 19.1% | 80.9% | 14.8% | 37 | 91.6% | -3.09% | FAIL |
| 2.00% | 36.2% | 44.6% | 16.2% | 83.8% | 16.2% | 11 | 99.8% | -4.37% | FAIL |

## Regime Attribution

- **Max Year R Share:** 0.0% (G7 Multi-Year Check: ATTRIBUTION)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2025 | 28 | 21.4% | 0.84 | -1.95 | -0.070 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 18 | 22.2% | 0.76 | -2.41 | -0.134 |
| OTHER | 10 | 20.0% | 0.98 | 0.46 | 0.046 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 5 | 20.0% | 0.77 | -0.15 | -0.030 |
| Mon | 5 | 0.0% | 0.00 | -5.26 | -1.052 |
| Thu | 7 | 28.6% | 0.98 | 0.41 | 0.058 |
| Tue | 6 | 16.7% | 1.13 | 0.31 | 0.052 |
| Wed | 5 | 40.0% | 1.62 | 2.74 | 0.547 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| MANUAL | 28 | 21.4% | 0.84 | -1.95 | -0.070 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 26 | 19.2% | 0.77 | -3.04 | -0.117 |
| 2 | 2 | 50.0% | 2.43 | 1.09 | 0.544 |
