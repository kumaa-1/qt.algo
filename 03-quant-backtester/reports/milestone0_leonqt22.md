# milestone0_leonqt22

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 36 |
| Win Rate | 36.1% |
| Profit Factor | 1.88 |
| Expectancy (R) | 0.555 |
| Total R | 19.97 |
| Net PnL ($) | 4151.65 |
| Return % | 41.52% |
| Sharpe (Ann.) | 3.19 |
| Sortino (Ann.) | 8.18 |
| Max DD % | 11.42% |
| Calmar | 16.07 |
| Ulcer Index | 4.02 |
| DSR | 0.956 |
| Max Loss Streak | 6 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.88 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.88 |
| G2 | Deflated Sharpe | DIAGNOSTIC | 0.956 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| G3 | Parameter Plateau | FORBIDDEN | FORBIDDEN | >= 75% cells PF >= 1.20 | OOS lock: parameter sweeps forbidden on 2025-2026 |
| G4 | Prop Monte Carlo | PASS | Pass 100.0% / Blowup 0.0% / Funded 0.4% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=1.2%, med_days=148 |
| G5 | Cost Stress (2x) | PASS | 1.65 | 2x Stress PF >= 1.15 | stress2x_pf=1.65 |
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
| NY_AM | 30 | 30.0% | 1.41 | 0.285 | 8.54 | 1769.51 | 6 |
| NY_PM | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 34 | 38.2% | 2.06 | 0.647 | 21.98 | 4560.84 | 5 |
| 2 | 2 | 0.0% | 0.00 | -1.007 | -2.01 | -409.19 | 2 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25% | 100.0% | 100.0% | 100.0% | 0.0% | 1.2% | 148 | 0.4% | 10.92% | PASS |
| 0.50% | 99.0% | 99.1% | 98.1% | 1.9% | 36.7% | 71 | 9.5% | 21.63% | PASS |
| 1.00% | 91.5% | 91.9% | 84.1% | 15.9% | 73.0% | 32 | 32.6% | 37.17% | FAIL |
| 2.00% | 65.9% | 73.1% | 48.2% | 51.8% | 48.2% | 11 | 97.9% | 1.94% | FAIL |

## Regime Attribution

- **Max Year R Share:** 0.0% (G7 Multi-Year Check: ATTRIBUTION)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2025 | 36 | 36.1% | 1.88 | 19.97 | 0.555 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 30 | 30.0% | 1.41 | 8.54 | 0.285 |
| OTHER | 6 | 66.7% | 7.05 | 11.43 | 1.905 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 5 | 40.0% | 2.46 | 4.63 | 0.927 |
| Mon | 8 | 12.5% | 0.42 | -3.99 | -0.499 |
| Thu | 6 | 33.3% | 1.96 | 3.42 | 0.570 |
| Tue | 9 | 44.4% | 2.35 | 6.51 | 0.724 |
| Wed | 8 | 50.0% | 3.41 | 9.40 | 1.175 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| MANUAL | 36 | 36.1% | 1.88 | 19.97 | 0.555 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 34 | 38.2% | 2.06 | 21.98 | 0.647 |
| 2 | 2 | 0.0% | 0.00 | -2.01 | -1.007 |
