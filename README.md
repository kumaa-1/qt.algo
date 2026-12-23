# QT.Algo — NY AMDX + Quarterly Theory Algorithmic Trading R&D

Institutional-grade research, dual-engine validation (**StrategyTune** real-tick TypeScript cloud engine + local Python `quant_lab` backtester), and prop-firm Monte Carlo risk engineering for the **NAS100 NY AMDX + Quarterly Theory** strategy.

## Repository Structure

| Folder | Purpose | Current Status |
| :--- | :--- | :--- |
| [01-ny-amdx-strategy-spec/](01-ny-amdx-strategy-spec/) | Canonical manual strategy rules, formal algorithm specification, research/promotion-gate plan, and full chronological [experiment log](01-ny-amdx-strategy-spec/docs/experiment-log.md) (Milestones 0–3 & Iterations 2–4). | Active — Frozen Iteration 3–4 Spec (`NAS100 cap45`) |
| [02-strategytune-algo/](02-strategytune-algo/) | StrategyTune TypeScript indicator, signals/filters (`v6`), versioned strategy (`v7`), and 5-year (`2020–2024`) multi-broker real-tick trade exports (`IC Markets` & `Pepperstone`). | Synced & Validated (`5Y` real ticks) |
| [03-quant-backtester/](03-quant-backtester/) | Local Python quant backtesting & validation suite (`quant_lab`): causal M15/H1/H4 engine, transaction-cost stress overlays (`1×`/`2×`), 10,000-path prop-firm Monte Carlo simulator, DSR & parameter plateau checks, interactive HTML/Markdown tear sheets, and `48` unit/parity tests. | `48 / 48` pytest passing |

## Current Research Snapshot (`2020–2024`, Locked OOS `2025–2026` Sealed)

* **Frozen Candidate (`NY AMDX Strategy v7` — `NAS100 cap45`):**
  * `sl_cap_mode = "pct_price_capped"` (`sl_cap_pct = 0.0030`, `max_sl_points = 45.0`), `A+ only` (`trade_b_setups = False`), `management_mode = "be_1r"`, entry window `08:00–14:30 NY`, `min_rr = 3.0` (uncapped opposing HTF liquidity target), `0.50%` fixed risk per trade, `-3.0%` daily loss breaker.
* **5-Year Multi-Broker Real-Tick Proof (`2020–2024`, ~350M ticks, `$100,000 USD` account):**
  * **IC Markets:** `197` trades, raw `PF 1.931` (`+$40,529.25 USD`), `1×` overlay `PF 1.738` (`+$35,243.65 USD`, `5 / 5` years positive), `2×` stress `PF 1.413`, `Max DD 4.81%`, unlimited-time Prop MC (`0.50%` risk) `89.3%` pass / `3.8%` blowup / `1.5%` funded blowup.
  * **Pepperstone:** `191` trades, raw `PF 1.781` (`+$34,471.24 USD`, `5 / 5` years raw positive), `1×` overlay `PF 1.609` (`+$29,364.94 USD`), `2×` stress `PF 1.315`, `Max DD 5.34%`.
  * **Multi-Broker Parity (Gate 6):** `3.0%` trade-count diff (`197` vs `191`), `98.4%` (`190 / 193`) 5-year bar-vs-tick match.
  * **Cross-Asset IS Screen (`2020–2023`, 36 runs):** `S&P 500`, `Dow Jones 30`, `Gold`, and `EURUSD` all failed IS (`0 / 4`) under both price-proportional and ADR-matched scaling — confirming the edge is specific to `Nasdaq 100`.
* **Data Discipline:** `experiment_registry.jsonl` tracks `N = 63` selection trials, `188` diagnostic runs, and **`0` OOS runs** (`2025-01-01..2026-12-20` remains strictly locked in code until explicit sign-off).

## Quickstart (Local Python Backtester)

```powershell
cd 03-quant-backtester
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\pytest tests -v
```
