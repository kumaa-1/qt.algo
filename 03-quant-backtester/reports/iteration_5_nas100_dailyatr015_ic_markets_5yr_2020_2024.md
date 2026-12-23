# Iteration 5 NAS100 DailyATR015 IC Markets 5Yr 2020 2024

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 172 |
| Win Rate | 25.6% |
| Profit Factor | 1.84 |
| Expectancy (R) | 0.402 |
| Total R | 69.12 |
| Net PnL ($) | 34443.37 |
| Return % | 34.44% |
| Sharpe (Ann.) | 1.13 |
| Sortino (Ann.) | 3.16 |
| Max DD % | 6.28% |
| Calmar | 1.06 |
| Ulcer Index | 2.29 |
| DSR | 0.303 |
| Max Loss Streak | 14 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.84 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.84, A+ E[R]=0.402 (n=172), IS+WF trades=172 |
| G2 | Deflated Sharpe | FAIL | 0.303 | DSR >= 0.95 | DSR=0.303 |
| G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 72.3% / Blowup 10.2% / Funded 10.3% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.75%, 60d=1.4%, med_days=253 |
| G5 | Cost Stress (2x) | PASS | 1.50 | 2x Stress PF >= 1.15 | stress2x_pf=1.50 |
| G6 | Broker Parity | PASS | Match | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=1.2% (172 vs 170), IC 1x PF=1.841, Pep 1x PF=1.682 |
| G7 | Regime Stability | PASS | 34.9% | Multi-year max year <= 60% net R | max_year_r_share=34.9% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 172 | 25.6% | 1.84 | 0.402 | 69.12 | 34443.37 | 14 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 157 | 24.2% | 1.79 | 0.382 | 59.92 | 29839.93 | 18 |
| NY_PM | 14 | 42.9% | 3.06 | 0.736 | 10.30 | 5153.58 | 2 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 164 | 25.6% | 1.80 | 0.383 | 62.83 | 31294.03 | 14 |
| 2 | 8 | 25.0% | 2.58 | 0.786 | 6.29 | 3149.34 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.50% | 81.9% | 65.1% | 53.3% | 2.2% | 0.1% | 331 | 1.2% | 3.06% | FAIL |
| 0.65% | 86.6% | 77.9% | 67.5% | 6.6% | 0.5% | 281 | 6.3% | 3.93% | FAIL |
| 0.75% | 87.7% | 82.4% | 72.3% | 10.2% | 1.4% | 253 | 10.3% | 4.43% | FAIL |

## Regime Attribution

- **Max Year R Share:** 34.9% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 42 | 21.4% | 1.15 | 2.98 | 0.071 |
| 2021 | 34 | 26.5% | 1.65 | 12.57 | 0.370 |
| 2022 | 34 | 23.5% | 2.24 | 19.37 | 0.570 |
| 2023 | 37 | 32.4% | 2.59 | 24.11 | 0.652 |
| 2024 | 25 | 24.0% | 1.86 | 10.09 | 0.403 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 157 | 24.2% | 1.79 | 59.92 | 0.382 |
| NY_PM | 14 | 42.9% | 3.06 | 10.30 | 0.736 |
| OTHER | 1 | 0.0% | 0.00 | -1.10 | -1.102 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 23 | 17.4% | 1.81 | 8.19 | 0.356 |
| Mon | 45 | 24.4% | 1.65 | 12.06 | 0.268 |
| Thu | 41 | 26.8% | 1.89 | 17.91 | 0.437 |
| Tue | 24 | 29.2% | 1.46 | 6.09 | 0.254 |
| Wed | 39 | 28.2% | 2.22 | 24.87 | 0.638 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 172 | 25.6% | 1.84 | 69.12 | 0.402 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 164 | 25.6% | 1.80 | 62.83 | 0.383 |
| 2 | 8 | 25.0% | 2.58 | 6.29 | 0.786 |

### By H1 ATR(14) Tercile

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| HIGH_VOL | 26 | 30.8% | 3.15 | 21.30 | 0.819 |
| LOW_VOL | 87 | 25.3% | 1.53 | 25.75 | 0.296 |
| MID_VOL | 59 | 23.7% | 1.94 | 22.07 | 0.374 |

### By H4 Trend / Range Regime

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| RANGE | 118 | 23.7% | 1.76 | 41.95 | 0.355 |
| TREND | 53 | 30.2% | 2.11 | 28.36 | 0.535 |
