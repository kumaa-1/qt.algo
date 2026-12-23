# QT.Algo — NY AMDX + Quarterly Theory Algorithmic Trading R&D

Institutional-grade research, dual-engine validation (**StrategyTune** real-tick TypeScript cloud engine + local Python `quant_lab` backtester), and prop-firm Monte Carlo risk engineering for the **NAS100 NY AMDX + Quarterly Theory** strategy.

## Repository Structure

| Folder | Purpose | Current Status |
| :--- | :--- | :--- |
| [01-ny-amdx-strategy-spec/](01-ny-amdx-strategy-spec/) | Canonical manual strategy rules, formal algorithm specification, research/promotion-gate plan, and full chronological [experiment log](01-ny-amdx-strategy-spec/docs/experiment-log.md) (Milestones 0–3, Iterations 2–5, and Red-Team Audit). | Active — Hardened Scale-Invariant `v8` (`i5_d1atr_015`) |
| [02-strategytune-algo/](02-strategytune-algo/) | StrategyTune TypeScript indicator, signals/filters (`v6`), hardened scale-invariant strategy (`v8`, `historyBars: 1200`), and 5-year (`2020–2024`) multi-broker real-tick trade exports (`IC Markets` & `Pepperstone`). | Synced & Validated (`v8`, `5Y` real ticks) |
| [03-quant-backtester/](03-quant-backtester/) | Local Python quant backtesting & validation suite (`quant_lab`): causal M15/H1/H4 engine (`bar_close` `:45` commits, CME holiday early-close flattening, clamped stop-bar MAE, entry-gap re-sizing), transaction-cost stress overlays (`1×`/`2×`), conservative-MAE prop-firm Monte Carlo & 30-day inactivity analyzer, empirical DSR, interactive HTML/Markdown tear sheets, and `54` unit/parity tests. | `54 / 54` pytest passing |

## Current Research Snapshot (`2020–2024`, Locked OOS `2025–2026` Sealed)

* **Hardened Scale-Invariant Candidate (`NY AMDX Strategy v8` — `i5_d1atr_015`):**
  * `scale_mode = "daily_atr"`, `sl_cap_mode = "atr_d1"` (`0.15 × Daily ATR(14)`), `htf_close_timing = "bar_close"`, `early_close_eod = True` (`12:45 NY` on CME holidays), `A+ only`, `be_1r`, `08:00–14:30 NY`, `min_rr = 3.0` (uncapped HTF target), `0.50%` fixed risk — **zero static point constants**.
* **5-Year Multi-Broker Real-Tick Audit (`2020–2024`, ~350M ticks, `$100,000 USD` account):**
  * **IC Markets:** `172` trades, raw `PF 2.041` (`+$38,897.97 USD`), `1×` overlay `PF 1.841` (`+$34,443.37 USD`, **`5 / 5` years positive**, `2022` bear market `+$9,638 USD`), `2×` stress `PF 1.501`, `MaxYrShare 34.9%` (**G7 PASS**), `Max DD 6.28%`.
  * **Pepperstone:** `170` trades, raw `PF 1.862` (`+$33,368.43 USD`), `1×` overlay `PF 1.682` (`+$28,883.23 USD`, `4 / 5` years positive), `2×` stress `PF 1.374`, `MaxYrShare 45.4%` (**G7 PASS**), `Max DD 6.25%`.
  * **Gate 6 Parity:** `1.2%` trade-count diff (`172` vs `170`), `96.4%` (`161 / 167`) bar-vs-tick match (`mean ΔR = +0.009R`).
* **Honest Residual Red-Team Flags:**
  * **Cross-Index Kill/Keep Test (`2020–2023` IS):** `S&P 500` failed under exact dimensionless `Daily ATR(14)` (`-$4,866 USD` at `0.15×`, `-$19,757 USD` at `0.20×`), confirming NAS100-only specificity.
  * **Empirical DSR (`N = 70`, `emp_std = 0.03453`):** `0.303` (IC `1×`) / `0.175` (Pep `1×`) — **G2 FAIL** from low frequency (`~34` trades/yr) vs cumulative trials.
  * **30-Day Inactivity:** `62.9%–64.0%` breach odds in a 126d funded window (`max 42–71d` calendar gap).
* **Data Discipline:** `experiment_registry.jsonl` tracks `N = 70` selection trials, `190` diagnostic runs, and **`0` OOS runs** (`2025-01-01..2026-12-20` remains strictly locked in code until explicit sign-off).

## Quickstart (Local Python Backtester)

```powershell
cd 03-quant-backtester
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\pytest tests -v
```
