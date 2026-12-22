# milestone1_v1_baseline_is

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 507 |
| Win Rate | 28.4% |
| Profit Factor | 1.03 |
| Expectancy (R) | -0.013 |
| Total R | -6.50 |
| Net PnL ($) | 3856.98 |
| Return % | 3.86% |
| Sharpe (Ann.) | 0.11 |
| Sortino (Ann.) | 0.22 |
| Max DD % | 12.68% |
| Calmar | 0.07 |
| Ulcer Index | 7.10 |
| DSR | 0.588 |
| Max Loss Streak | 12 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | FAIL | 1.03 | PF >= 1.40, A+ E[R] > 0, IS+WF >= 100 | PF=1.03, A+ E[R]=0.076 (n=289) |
| G2 | Deflated Sharpe | DIAGNOSTIC | 0.588 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Not computed |
| G4 | Prop Monte Carlo | FAIL | Pass 4.1% / Blowup 14.6% / Funded 4.7% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.25%, 60d=0.0%, med_days=381 |
| G5 | Cost Stress (2x) | FAIL | 0.93 | 2x Stress PF >= 1.15 | stress2x_pf=0.93 |
| G6 | Broker Parity | N/A | — | +/-10% trades, both PF >= 1.30 | N/A on IS |
| G7 | Regime Stability | FAIL | 0.0% | Multi-year max year <= 60% net R | max_year_r_share=0.0% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 289 | 29.4% | 1.11 | 0.076 | 21.93 | 10964.81 | 11 |
| B | 218 | 27.1% | 0.82 | -0.130 | -28.43 | -7107.83 | 11 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 419 | 26.5% | 1.05 | 0.007 | 2.95 | 6160.66 | 12 |
| NY_PM | 88 | 37.5% | 0.86 | -0.107 | -9.45 | -2303.67 | 6 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 441 | 27.2% | 1.06 | 0.003 | 1.35 | 7401.33 | 11 |
| 2 | 66 | 36.4% | 0.77 | -0.119 | -7.85 | -3544.35 | 8 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25% | 21.1% | 19.3% | 4.1% | 14.6% | 0.0% | 381 | 4.7% | 0.08% | FAIL |
| 0.50% | 48.1% | 51.1% | 24.6% | 57.7% | 0.4% | 255 | 48.8% | -1.15% | FAIL |
| 1.00% | 43.6% | 55.3% | 24.2% | 75.8% | 8.5% | 79 | 84.0% | -3.23% | FAIL |

## Regime Attribution

- **Max Year R Share:** 0.0% (G7 Multi-Year Check: FAIL)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 123 | 26.8% | 0.84 | -14.88 | -0.121 |
| 2021 | 152 | 27.6% | 1.00 | -8.24 | -0.054 |
| 2022 | 78 | 21.8% | 0.97 | -0.18 | -0.002 |
| 2023 | 154 | 33.8% | 1.25 | 16.80 | 0.109 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 419 | 26.5% | 1.05 | 2.95 | 0.007 |
| NY_PM | 88 | 37.5% | 0.86 | -9.45 | -0.107 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 99 | 28.3% | 1.07 | -1.15 | -0.012 |
| Mon | 104 | 17.3% | 0.52 | -46.67 | -0.449 |
| Thu | 106 | 24.5% | 0.83 | -17.91 | -0.169 |
| Tue | 93 | 37.6% | 1.35 | 18.87 | 0.203 |
| Wed | 105 | 35.2% | 1.58 | 40.36 | 0.384 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 289 | 29.4% | 1.11 | 21.93 | 0.076 |
| B | 218 | 27.1% | 0.82 | -28.43 | -0.130 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 441 | 27.2% | 1.06 | 1.35 | 0.003 |
| 2 | 66 | 36.4% | 0.77 | -7.85 | -0.119 |

### By H1 ATR(14) Tercile

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| HIGH_VOL | 65 | 27.7% | 1.15 | 0.05 | 0.001 |
| LOW_VOL | 256 | 30.5% | 1.08 | 4.36 | 0.017 |
| MID_VOL | 186 | 25.8% | 0.92 | -10.92 | -0.059 |

### By H4 Trend / Range Regime

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| RANGE | 337 | 27.6% | 0.99 | -8.31 | -0.025 |
| TREND | 169 | 30.2% | 1.11 | 2.95 | 0.017 |
