# Milestone 2 Top IS Candidate — m2_syn_pct030_aplus_be1r

## Headline Metrics

| Metric | Value |
| --- | --- |
| Trades | 211 |
| Win Rate | 27.5% |
| Profit Factor | 1.59 |
| Expectancy (R) | 0.304 |
| Total R | 64.22 |
| Net PnL ($) | 32108.71 |
| Return % | 32.11% |
| Sharpe (Ann.) | 1.06 |
| Sortino (Ann.) | 2.79 |
| Max DD % | 5.43% |
| Calmar | 1.43 |
| Ulcer Index | 2.22 |
| DSR | 0.554 |
| Max Loss Streak | 12 |

## Promotion Gate Scorecard (G1-G7)

| Gate | Name | Status | Actual | Threshold | Detail |
| --- | --- | --- | --- | --- | --- |
| G1 | Expectancy & PF | PASS | 1.59 | PF >= 1.40, A+ E[R] > 0, IS+WF >= 100 | PF=1.59, A+ E[R]=0.304 (n=211) |
| G2 | Deflated Sharpe | DIAGNOSTIC | 0.554 | DSR >= 0.95 | Diagnostic only on IS/StrategyTune |
| G3 | Parameter Plateau | N/A | — | >= 75% cells PF >= 1.20 | Not computed |
| G4 | Prop Monte Carlo | FAIL | Pass 61.9% / Blowup 8.4% / Funded 8.8% | Pass >= 85%, Blowup <= 15%, Funded < 15% | Best risk=0.50%, 60d=0.3%, med_days=288 |
| G5 | Cost Stress (2x) | PASS | 1.38 | 2x Stress PF >= 1.15 | stress2x_pf=1.38 |
| G6 | Broker Parity | N/A | — | +/-10% trades, both PF >= 1.30 | N/A on IS |
| G7 | Regime Stability | PASS | 47.6% | Multi-year max year <= 60% net R | max_year_r_share=47.6% |

## Separated Performance Breakdown

### A+ (5/5) vs B (4/5)

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A+ | 211 | 27.5% | 1.59 | 0.304 | 64.22 | 32108.71 | 12 |
| B | 0 | 0.0% | 0.00 | 0.000 | 0.00 | 0.00 | 0 |

### NY AM vs NY PM

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NY_AM | 180 | 25.0% | 1.57 | 0.306 | 54.99 | 27497.16 | 12 |
| NY_PM | 31 | 41.9% | 1.73 | 0.298 | 9.22 | 4611.55 | 6 |

### Trade #1 vs Trade #2

| Bucket | Trades | Win Rate | PF | E[R] | Total R | Net PnL ($) | Max Loss Streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 193 | 27.5% | 1.60 | 0.302 | 58.23 | 29113.14 | 12 |
| 2 | 18 | 27.8% | 1.49 | 0.333 | 5.99 | 2995.57 | 6 |

## Prop-Firm Monte Carlo Risk Sweep

| Risk % | P1 Pass | P2 Pass (cond.) | Combined Pass | Blowup | 60d Pass | Median Days | Funded 126d Blowup | Funded Med Return | G4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25% | 54.1% | 29.2% | 15.8% | 0.2% | 0.0% | 409 | 0.0% | 1.78% | FAIL |
| 0.50% | 83.0% | 74.6% | 61.9% | 8.4% | 0.3% | 288 | 8.8% | 3.49% | FAIL |
| 1.00% | 62.0% | 69.7% | 43.3% | 56.6% | 7.6% | 116 | 60.2% | -0.28% | FAIL |

## Regime Attribution

- **Max Year R Share:** 47.6% (G7 Multi-Year Check: PASS)

### By Calendar Year

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 2020 | 39 | 17.9% | 1.07 | 1.60 | 0.041 |
| 2021 | 69 | 27.5% | 1.68 | 22.21 | 0.322 |
| 2022 | 23 | 17.4% | 1.72 | 9.84 | 0.428 |
| 2023 | 80 | 35.0% | 1.75 | 30.57 | 0.382 |

### By Session Block

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| NY_AM | 180 | 25.0% | 1.57 | 54.99 | 0.306 |
| NY_PM | 31 | 41.9% | 1.73 | 9.22 | 0.298 |

### By Day of Week

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| Fri | 34 | 32.4% | 1.91 | 13.85 | 0.407 |
| Mon | 52 | 19.2% | 1.15 | 3.95 | 0.076 |
| Thu | 46 | 23.9% | 1.17 | 4.15 | 0.090 |
| Tue | 37 | 32.4% | 1.51 | 10.67 | 0.288 |
| Wed | 42 | 33.3% | 2.46 | 31.59 | 0.752 |

### By Setup Grade

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| A+ | 211 | 27.5% | 1.59 | 64.22 | 0.304 |

### By Trade Number in Day

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| 1 | 193 | 27.5% | 1.60 | 58.23 | 0.302 |
| 2 | 18 | 27.8% | 1.49 | 5.99 | 0.333 |

### By H1 ATR(14) Tercile

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| HIGH_VOL | 13 | 38.5% | 4.35 | 17.91 | 1.377 |
| LOW_VOL | 125 | 27.2% | 1.43 | 29.26 | 0.234 |
| MID_VOL | 73 | 26.0% | 1.48 | 17.05 | 0.234 |

### By H4 Trend / Range Regime

| Regime | Trades | Win Rate | PF | Total R | E[R] |
| --- | --- | --- | --- | --- | --- |
| RANGE | 136 | 25.0% | 1.53 | 38.69 | 0.284 |
| TREND | 74 | 32.4% | 1.75 | 26.67 | 0.360 |
