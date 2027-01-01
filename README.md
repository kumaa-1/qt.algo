# QT.Algo — NY AMDX + Quarterly Theory Algorithmic Trading R&D

Institutional-grade research, dual-engine validation (**StrategyTune** real-tick TypeScript cloud engine + local Python `quant_lab` backtester), and prop-firm Monte Carlo risk engineering for the **NAS100 NY AMDX + Quarterly Theory** strategy.

## Repository Structure

| Folder | Purpose | Current Status |
| :--- | :--- | :--- |
| [01-ny-amdx-strategy-spec/](01-ny-amdx-strategy-spec/) | Canonical manual strategy rules, formal algorithm specification, research/promotion-gate plan, `QT-Dual v2`, `QT-Specialist v2.1`, & `QT-FX-Swing v3` specs/plans, and full chronological [experiment log](01-ny-amdx-strategy-spec/docs/experiment-log.md) (Iterations 1–11 & Red-Team Audit). | Archived — `v2.1` OOS `2025–2026` **FAIL** |
| [02-strategytune-algo/](02-strategytune-algo/) | StrategyTune TypeScript indicator, signals/filters (`v6`), `NY AMDX Strategy v8` (`historyBars: 1200`), `QT-Q1X Strategy v1` (`j570j8lb6vgxvxn7lv8cosvw`), `S&P 500` & `USDJPY`/`EURUSD`/`GBPUSD` `H1` IC Markets parity fixtures, and **7-year (`2020–2026`)** multi-broker real-tick trade exports (`IC Markets` & `Pepperstone`). | Synced & Validated (`v8` + `QT-Q1X v1`, `7Y` real ticks) |
| [03-quant-backtester/](03-quant-backtester/) | Local Python quant backtesting & validation suite (`quant_lab`): causal M15/H1/H4 engine with multi-day overnight/swap/trailing support (`BacktestSimulator`, `PortfolioSimulator`, `PropSimulator`), `NY AMDX` (`v1`), `QT-Q1X` & `QT-TDO-MR` (`v2`), `QtFxSwingStrategy` (`v3`), overlapping-MAE + per-leg jitter + block-bootstrap/Student-t prop Monte Carlo, `PSR`/`MinTRL`/`N_eff`/`CPCV-PBO`/`Romano-Wolf` (`overfitting.py`), random-entry timing baseline lift (`baseline_lift.py`), news-window G8 audit, tear sheets, `experiment_registry_v3.jsonl`, `experiment_registry_v4.jsonl`, forensic regime study (`2020–2026`), and `197` unit/parity tests. | `197 / 197` pytest passing |

## Current Research Snapshot (`2020–2026`, `v4` Stage 1 Falsified — **NO-GO / STOP**)

* **Non-US Cash-Open Expansion `v4` Stage 1 Python IS Falsification (`Iteration 12`, `2020–2023`, `N_v4 = 12`, `0` OOS):**
  * **Rule 0 Gate Verdict (`0 / 12` promoted, `0 / 36` market cells passed, `best = v4_03`):** Dimensionless local cash-open ORB across `STOXX50` (`09:00 CET`), `FTSE100` (`08:00 GMT`), and `NK225` (`09:00 JST`) (`0.25%/leg`, `$100,000 USD` start, `0` overnight holds, `0.00%` 30d inactivity breach) decisively failed on `< 2024-01-01` IS (`v4_03`: basket `1× PF 0.827`, `2× PF 0.640`, `-$11,323.48 USD`, `SR -0.860`, `DD 14.71%`).
  * **Diagnostics:** `N_eff = 1.87`, **`CPCV PBO = 0.6508`** (`> 0.30` FAIL), all `12 / 12` Romano-Wolf adj `p = 1.0000`, `DSR(N_all=107, emp) = 0.0029`, diagnostic drift-matched lift `+0.0266R` (`p = 0.2567`). On `v4_03`, `1× → 2×` `Δ expectancy_r` hit `-0.086R` to `-0.136R/t` (with `10.9%–19.7%` fewer `2×` trades as wider spreads pushed `sl_points > max_sl_atr = 0.30`); stopped cleanly before StrategyTune porting or `2024+` data (`OOS = 0`). Report: [nonus_cash_open_v4_stage1_is.md](03-quant-backtester/reports/nonus_cash_open_v4_stage1_is.md).

* **Zero-Retuning Forensic Regime Study (`Iteration 11`, `2020–2026`, `100.0%` Trade-to-Day Join, Registries/Parquets Untouched):**
  * **Root Cause:** Exact Oaxaca-Blinder decomposition proves decay is **within-regime alpha collapse**, NOT cost drag, macro news (`NQ` `2025–26` news trades actually made `+$1,121.25 USD`), `SL/ATR` drift (`0.11` `NQ`, `0.22–0.24` `ES`), or regime-mix shift (`vol_tercile` within-regime **`-0.595R`** vs mix `+0.010R` on `NQ`; **`-0.180R`** vs `+0.016R` on `ES`).
  * **Market Shift (`2022–23 → 2024–26`):** `D1 ATR14 %` fell (`p = 0.0005`), RTH Kaufman ER fell (`NQ p = 0.0080`, `ES p = 0.0270`), overnight move share surged on `NQ` (`40.0% → 46.3%`, `p = 0.0005`), and `ES` Q1 `+2R` hit rate dropped `15.0%` (`2023`) → `5.0%` (`2026`). Report: [qt_specialist_v2_1_forensic_regime_study.md](03-quant-backtester/reports/qt_specialist_v2_1_forensic_regime_study.md).

* **Single-Shot `2025–2026` Locked OOS Verdict on `QT-Specialist v2.1` (`Iteration 10`, `ES QT-Q1X v1 + NQ NY-AMDX v8`, `0.50%/leg`, `USD`) — `FAIL` / NO-GO:**
  * **Locked OOS (`2025-01-01..2026-12-20`, `0.43%` broker diff, `0` ES news/overnight violations):** IC Markets Combined `232`t, **`1× PF 0.902` (`-$5,611.33 USD`, `DD 10.72%`)** (`ES -$302.82`, `NQ -$5,262.36`); Pepperstone Combined `233`t, **`1× PF 0.841` (`-$9,135.85 USD`, `DD 12.79%`)** (`ES -$1,970.03`, `NQ -$7,071.45`).
  * **7-Year (`2020–2026`) Summary:** IC `761`t, `1× PF 1.261` (`+$46,584.81 USD`, `DSR N=87: 0.0206`); Pep `756`t, `1× PF 1.180` (`+$32,601.65 USD`, `DSR N=87: 0.0034`). **`0 / 14`** `500d`/`1000d` stress Prop MC combos pass G4.
  * **Takeaway:** Strict pooled `N=87` DSR had already flagged the risk (`0.2767` / `0.1092`). Alpha peaked in `2022–2023` and decayed monotonically across `2024–2026`. **Do NOT deploy live or retune on spent `2025–2026`.** Report: [qt_specialist_v2_1_oos_2025_2026_audit.md](03-quant-backtester/reports/qt_specialist_v2_1_oos_2025_2026_audit.md).

* **Institutional Validation Upgrade Audit on `QT-Specialist v2.1` (`Iteration 9`, `0` New Trials, `0` OOS, Registries Byte-for-Byte Unchanged):**
  * **Overfitting (`v2` 17-trial IS, `0.00e+00` parity):** `N_eff = 1.74` (`QT-Q1X`) / `3.75` (all `17` ES); **CPCV PBO = `0.087` / `0.071`**; `q1x_02_with_tdo` stays significant under **Romano-Wolf StepM (`p = 0.017` / `0.046`)**.
  * **PSR / MinTRL / `N_eff`-DSR (`5Y` real ticks):** IC Markets combined `PSR = 0.9997` (`MinTRL = 1.17y`), **`DSR(N_eff=4) = 0.9886`** (`N_v2=17`: `0.9185`; pooled `N=87`: `0.2767`); Pepperstone `PSR = 0.9969` (`MinTRL = 1.87y`), `DSR(N_eff=4) = 0.9418` (`N_v2=17`: `0.7612`; pooled `N=87`: `0.1092`).
  * **Random-Entry Timing Baseline Lift (`1,000` perms, week-clustered 95% CI):** **`NQ NY-AMDX v8`** beats matched random entries by **`+0.440R–+0.473R` (`p = 0.001`, only `22–26%` Long)**; **`ES QT-Q1X v1`** lifts **`+0.132R–+0.153R` vs 50/50 (`p = 0.002–0.012`)** and **`+0.095R–+0.115R` vs drift-matched (`p = 0.023–0.042`)**.
  * **Block/Fat-Tail Stress Prop MC (`10,000` paths, `0.50%/leg`):** `ftmo_strict` (`4%/8%`) fails `1000d` G4 on Pepperstone under `block10`/`block20_t35` (`83.5%` / `81.0%`), whereas **`5%/10%` Swing presets** (`ftmo_swing`, `fundednext_2step`) **pass `1000d` G4 on both brokers even under `block10_t35`** (`96.8–97.3%` IC / `87.3–88.5%` Pep; `0.9–6.6%` blowup). Report: [qt_specialist_v2_1_validation_audit.md](03-quant-backtester/reports/qt_specialist_v2_1_validation_audit.md).

* **`QT-FX-Swing v3` Stage 1 Python IS Falsification (`Iteration 8`, `2020–2023`, `N_v3 = 8`, `0` OOS):**
  * **Rule 0 Gate Verdict (`0 / 8` PASS, `finalist = None`, `synth_generated = []`):** Pure price-action multi-day `H1` G10 FX breakout/trailing sleeve (`USDJPY + EURUSD + GBPUSD`, `0.25%/leg`, `$100,000 USD` start, `24,916` IS H1 bars/pair `< 2024-01-01`, conservative `0.8` / `1.6 bps/night` overnight swap) decisively falsified on standalone IS (`0 / 8` cleared Cross-Pair Rule 0).
  * **Root Causes:** `7 / 8` trailing-stop and weekend-flat configs were negative even ex-swap (`-3.40R` to `-21.28R`, basket `1× PF 0.820–0.921`); the sole ex-swap positive config (`fx_06_rr30`: `+35.19R` ex-swap `1×`, `+22.98R` `2×`) incurred `$10,653.43 USD` (`42.61R`) in `1×` swap across `2,938` total nights (`6.06` avg nights), flipping net-negative (`-7.42R`, `-$1,854.84 USD`, `1× PF 0.980`, `2× PF 0.850`).
  * **Decision Gate Honored:** Pre-registered gate cleanly **skipped Tasks 5–7** (StrategyTune TypeScript port, Stage 2–3 real-tick IS, single-shot `2024` WF), preserving `527 / 600s` daily StrategyTune compute quota and keeping `2024` WF & `2025–2026` Locked OOS untouched (`0` OOS).
* **`QT-Specialist v2.1` (`ES QT-Q1X Strategy v1` + `NQ NY-AMDX v8`, `2020–2024` Multi-Broker Real-Tick Audit, `$100,000 USD` start, `0.50%/leg`, `0` OOS):**
  * **IS Gate (`2020–2023` IC Markets): PASS (`all_is_gates_pass = true`)** — `ES` standalone `286` trades, `1× PF 1.316` (`+$19,063.09 USD`), `2× PF 1.139`, `0` news; G3 `100%` plateaus (`27/27` box/SL `min PF 1.227` + `3/3` RR + `NQ 54/54`); Combined `0.50%/leg` `1× PF 1.508` (`+$48,629.66 USD`), `500d` Prop MC `87.1%` pass / `3.4%` blow / `7.5%` fBlow, `30d` inactivity `0.35%`.
  * **Single-Shot `2024` WF (`0.50%/leg`, zero param changes):** IC Markets Combined `96` trades (`71 ES + 25 NQ`), `1× PF 1.140` (`+$3,566.48 USD`; `ES -$1,467.75`, `NQ +$5,024.21`); Pepperstone Combined `96` trades (`74 ES + 22 NQ`), `1× PF 0.898` (`-$2,786.31 USD`; `ES -$2,169.85`, `NQ -$625.61`).
  * **5Y (`2020–2024`) Combined Portfolio (`0.50%/leg`, `0` dropped):**
    * **IC Markets:** `529` trades, raw `PF 1.548` (`+$62,628.52 USD`), `1× PF 1.431` (`+$52,196.13 USD`, `5/5` pos yrs, `SR 1.365`, `Max DD 5.31%`), `2× PF 1.218` (**G5 PASS**), `MaxYrShare 38.7%` (**G7 PASS**), `30d` inactivity **`0.35%`** (**PASS**, corr `-0.049`), `1000d` Prop MC **`93.2%`** (**PASS**) vs `500d` `78.1%` (**FAIL**).
    * **Pepperstone:** `523` trades, raw `PF 1.444` (`+$52,050.92 USD`), `1× PF 1.336` (`+$41,737.50 USD`, `4/5` pos yrs, `SR 1.103`, `Max DD 7.61%`), `2× PF 1.139` (**G5 FAIL** by `-0.011`), `MaxYrShare 47.5%` (**G7 PASS**), `30d` inactivity **`0.33%`** (**PASS**, corr `-0.039`), `1000d` Prop MC **`86.4%`** (**PASS**) vs `500d` `67.4%` (**FAIL**).
  * **Honest Gate & Scope Summary (Mixed / Conditional — NOT all gates pass):** `G1` (`1.431`/`1.336`), `G3` (`100%`), `G6 Portfolio` (`1.1%` trade diff), `G7`, `1000d` G4, and `30d` inactivity all **PASS** on both brokers, **BUT** `5Y` **G2** (`DSR >= 0.95`) **FAILS** under both `N_v2 = 17` (`0.9185` IC / `0.7612` Pep) and pooled `N = 87` (`0.2767` IC / `0.1092` Pep), **`500d` G4 FAILS** (`78.1%` / `67.4%`), Pepperstone **G5** misses by `0.011`, **`ES` standalone G6** falls below `1.25` (`1.220` / `1.156`), and `NQ v8` carries `9` IC / `10` Pep `±5m` macro overlaps (**Swing / news-permissive prop tier only**; `ES = 0` news violations). Portfolio USD sums reflect `+$26–$128`/leg (`+$157.43` IC / `+$153.85` Pep combined) rescaling from `0.1`-unit CFD down-rounding to exact `$500` (`0.50%`) risk.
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
* **Data Discipline:** `experiment_registry.jsonl` (`v1`: `N = 70` selection, `190` diagnostic, **`0` OOS**), `experiment_registry_v2.jsonl` (`v2`: `N_v2 = 17` selection, `7` diagnostic, **`0` OOS**), and `experiment_registry_v3.jsonl` (`v3`: `N_v3 = 8` selection, `0` diagnostic, **`0` OOS**). `2025-01-01..2026-12-20` remains strictly locked in code (`100% SEALED`) until explicit user sign-off.

## Quickstart (Local Python Backtester)

```powershell
cd 03-quant-backtester
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\pytest tests -v
```
