# Iteration 5 NAS100 DailyATR015 Pepperstone 5Yr 2020 2024

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 170 |
| Win Rate | 24.1% |
| Profit Factor | 1.68 |
| Expectancy (R) | 0.341 |
| Total R | 58.02 |
| Net PnL ($) | 28883.23 |
| Return % | 28.88% |
| Sharpe (Ann.) | 0.97 |
| Sortino (Ann.) | 2.63 |
| Max DD % | 6.25% |
| Calmar | 0.89 |
| Ulcer Index | 2.06 |
| DSR | 0.175 |
| Max Loss Streak | 13 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.68 | PF >= 1.30, A+ E[R] > 0, IS+WF >= 100 | PF=1.68, A+ E[R]=0.341 (n=170), IS+WF trades=170 |
| G2 | Deflated Sharpe | FAIL | 0.175 | DSR >= 0.95 | DSR=0.175 |
| G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Evaluated on IS only |
| G4 | Prop Monte Carlo | FAIL | Pass 57.6% / Blowup 9.1% / Funded 7.3% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.65%, 60d=0.4%, med_days=291 |
| G5 | Cost Stress (2x) | PASS | 1.37 | 2x Stress PF >= 1.15 | stress2x_pf=1.37 |
| G6 | Broker Parity | PASS | Match | +/-10% trades, both PF >= 1.30 | 5Y trade_diff=1.2% (172 vs 170), IC 1x PF=1.841, Pep 1x PF=1.682 |
| G7 | Regime Stability | PASS | 45.4% | Multi-year max year <= 60% net R | max_year_r_share=45.4% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 170 | 24.1% | 1.68 | 0.341 | 58.02 | 28883.23 | 13 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 156 | 22.4% | 1.64 | 0.322 | 50.21 | 24989.24 | 24 |
| NY_PM | 13 | 46.2% | 2.76 | 0.686 | 8.91 | 4441.73 | 2 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 162 | 24.1% | 1.64 | 0.323 | 52.29 | 26023.34 | 13 |
| 2 | 8 | 25.0% | 2.80 | 0.717 | 5.73 | 2859.89 | 5 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.50% | 73.4% | 58.4% | 42.9% | 3.0% | 0.0% | 344 | 1.5% | 2.59% | FAIL |
| 0.65% | 80.4% | 71.6% | 57.6% | 9.1% | 0.4% | 291 | 7.3% | 3.29% | FAIL |
| 0.75% | 82.2% | 76.4% | 62.8% | 14.8% | 1.0% | 262 | 13.0% | 3.64% | FAIL |

## Regime Attribution

- **Max Year R Share:** 45.4% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 43 | 20.9% | 1.17 | 3.43 | 0.080 |
| 2021 | 36 | 25.0% | 1.65 | 13.36 | 0.371 |
| 2022 | 32 | 21.9% | 2.12 | 16.11 | 0.504 |
| 2023 | 37 | 35.1% | 2.59 | 26.35 | 0.712 |
| 2024 | 22 | 13.6% | 0.91 | -1.23 | -0.056 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 156 | 22.4% | 1.64 | 50.21 | 0.322 |
| NY_PM | 13 | 46.2% | 2.76 | 8.91 | 0.686 |
| OTHER | 1 | 0.0% | 0.00 | -1.10 | -1.098 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 23 | 8.7% | 0.87 | -1.49 | -0.065 |
| Mon | 39 | 20.5% | 1.18 | 3.16 | 0.081 |
| Thu | 37 | 29.7% | 2.01 | 19.47 | 0.526 |
| Tue | 26 | 30.8% | 1.74 | 9.65 | 0.371 |
| Wed | 45 | 26.7% | 2.14 | 27.23 | 0.605 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 170 | 24.1% | 1.68 | 58.02 | 0.341 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 162 | 24.1% | 1.64 | 52.29 | 0.323 |
| 2 | 8 | 25.0% | 2.80 | 5.73 | 0.717 |

### By H1 ATR(14) Tercile

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| HIGH_VOL | 23 | 30.4% | 3.02 | 17.92 | 0.779 |
| LOW_VOL | 89 | 25.8% | 1.64 | 32.15 | 0.361 |
| MID_VOL | 58 | 19.0% | 1.30 | 7.96 | 0.137 |

### By H4 Trend / Range Regime

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| RANGE | 114 | 21.1% | 1.44 | 25.25 | 0.221 |
| TREND | 55 | 30.9% | 2.29 | 33.93 | 0.617 |
