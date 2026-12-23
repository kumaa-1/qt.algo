# QT.Algo — NY AMDX + Quarterly Theory Algorithmic Trading R&D

Institutional-grade research, dual-engine validation (**StrategyTune** real-tick TypeScript cloud engine + local Python `quant_lab` backtester), and prop-firm Monte Carlo risk engineering for the **NAS100 NY AMDX + Quarterly Theory** strategy.

## Repository Structure

| Folder | Purpose | Current Status |
| :--- | :--- | :--- |
| [01-ny-amdx-strategy-spec/](01-ny-amdx-strategy-spec/) | Canonical manual strategy rules, formal algorithm specification, research/promotion-gate plan, `QT-Dual v2` design spec & plan, and full chronological [experiment log](01-ny-amdx-strategy-spec/docs/experiment-log.md) (Iterations 1–6 & Red-Team Audit). | Active — `v1` (`v8`) & `v2` Stage 1 Logged |
| [02-strategytune-algo/](02-strategytune-algo/) | StrategyTune TypeScript indicator, signals/filters (`v6`), hardened scale-invariant strategy (`v8`, `historyBars: 1200`), `S&P 500` IC Markets parity fixture, and 5-year (`2020–2024`) multi-broker real-tick trade exports (`IC Markets` & `Pepperstone`). | Synced & Validated (`v8`, `5Y` real ticks) |
| [03-quant-backtester/](03-quant-backtester/) | Local Python quant backtesting & validation suite (`quant_lab`): causal M15/H1/H4 engine, `NY AMDX` (`v1`), `QT-Q1X` & `QT-TDO-MR` (`v2`), causal multi-sleeve `PortfolioSimulator`, overlapping-MAE prop Monte Carlo & 30-day inactivity analyzer, news-window G8 audit, empirical DSR, tear sheets, and `84` unit/parity tests. | `84 / 84` pytest passing |

## Current Research Snapshot (`2020–2024`, Locked OOS `2025–2026` Sealed)

* **`QT-Dual v2` Stage 1 Python IS Pre-Screen (`2020–2023`, `N_v2 = 17` trials, `0` news violations, `0` OOS):**
  * **Rule 0 Gate Verdict:** Neither pure-PA sleeve cleared standalone `NQ + ES` cross-index IS simultaneously (`passing_sleeves = []`), halting cleanly before StrategyTune porting and `2024` WF.
  * **Sleeve B (`QT-TDO-MR`):** Decisively falsified on both indices (`best Comb 1× PF 1.003`, `2× PF 0.895`).
  * **Sleeve A (`QT-Q1X`):** **`q1x_02_with_tdo`** cleared **all 5 Rule 0 criteria standalone on `S&P 500`** (`1× PF 1.404`, `2× PF 1.196`, `283` trades = `71/yr`, **`4 / 4` positive years `2020–2023`**, `0` news violations, `<= 1%` 30d inactivity) while failing on `Nasdaq 100` (`1× PF 0.810`, `156` trades) — the exact mirror image of `v1 NY AMDX`!
* **Hardened `v1` Baseline (`NY AMDX Strategy v8` — `i5_d1atr_015`, `NAS100` `2020–2024`):**
  * `scale_mode = "daily_atr"`, `sl_cap_mode = "atr_d1"` (`0.15 × Daily ATR(14)`), `htf_close_timing = "bar_close"`, `early_close_eod = True` (`12:45 NY` on CME holidays), `A+ only`, `be_1r`, `08:00–14:30 NY`, `min_rr = 3.0` (uncapped HTF target), `0.50%` fixed risk — **zero static point constants**.
* **5-Year Multi-Broker Real-Tick Audit (`2020–2024`, ~350M ticks, `$100,000 USD` account):**
  * **IC Markets:** `172` trades, raw `PF 2.041` (`+$38,897.97 USD`), `1×` overlay `PF 1.841` (`+$34,443.37 USD`, **`5 / 5` years positive**, `2022` bear market `+$9,638 USD`), `2×` stress `PF 1.501`, `MaxYrShare 34.9%` (**G7 PASS**), `Max DD 6.28%`.
  * **Pepperstone:** `170` trades, raw `PF 1.862` (`+$33,368.43 USD`), `1×` overlay `PF 1.682` (`+$28,883.23 USD`, `4 / 5` years positive), `2×` stress `PF 1.374`, `MaxYrShare 45.4%` (**G7 PASS**), `Max DD 6.25%`.
  * **Gate 6 Parity:** `1.2%` trade-count diff (`172` vs `170`), `96.4%` (`161 / 167`) bar-vs-tick match (`mean ΔR = +0.009R`).
* **Data Discipline:** `experiment_registry.jsonl` (`v1`: `N = 70` selection, `190` diagnostic, **`0` OOS**) and `experiment_registry_v2.jsonl` (`v2`: `N_v2 = 17` selection, **`0` OOS**). `2025-01-01..2026-12-20` remains strictly locked in code until explicit user sign-off.

## Quickstart (Local Python Backtester)

```powershell
cd 03-quant-backtester
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\pytest tests -v
```
