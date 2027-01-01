# NY AMDX + Quarterly Theory — Quant Experiment Log

**Last Updated:** 2026-12-23  
**Canonical Data Splits:** IS `2020-01-01..2023-12-31` | WF `2024-01-01..2024-12-31` | **Locked OOS `2025-01-01..2026-12-20` (untouched by automated backtests/sweeps; pre-existing manual replays `LeonQT22`/`LeonQT` are dated `2025`)**  
**Experiment Registry:** [experiment_registry.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry.jsonl) (Selection trial count `N = 55`, diagnostic runs = `186`, `0` OOS runs)

---

## 1. Empirical IC Markets Spread Calibration (`2023-06-01..2023-06-15`)

Source fixture: [icmarkets_m15_parity_fixture.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/icmarkets_m15_parity_fixture.json) (`Nasdaq 100`, `icmarkets`, M15, staged Tier-1 fixture window `2023-06-01..2023-06-15` with 400 warmup bars from `2023-05-25 11:00 UTC` – `2023-06-15 23:30 UTC`: `1,391` extracted M15 bars out of `1,411` total updates in that run; does **not** cover full June 1–30).

| NY Window | Sample Bars | Empirical p50 (pts) | Empirical p90 (pts) | Default `CostConfig` (pts) | Assessment |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **NY AM (`07:30–12:00`, ex-open)** | 187 | `1.0` | `2.0` | `1.5` | Kept conservative (midpoint of p50–p90) |
| **NY Cash Open (`09:25–09:45`)** | 11 | `1.0` | `2.0` | `2.5` | Kept conservative (+0.5 pt above p90) |
| **NY PM (`13:30–16:00`)** | 110 | `1.0` | `1.0` | `1.2` | Kept conservative (+0.2 pt above p90) |

**Decision:** Keep `CostConfig` defaults untouched (`spread_ny_am=1.5`, `spread_ny_open=2.5`, `spread_ny_pm=1.2`, `commission_rt_pts=0.5`, `slippage_per_side_pts=0.5`) because they sit conservatively between empirical p50 and p90 (and slightly above p90 at the Cash Open and PM), guarding against broker spread widening. For StrategyTune `2023` parity checks where StrategyTune charges spread only (no native commission/slippage), Tier-1 and Tier-2 use `CostConfig(spread=1.0, commission_rt_pts=0.0, slippage_per_side_pts=0.0)` matching the empirical IC Markets median spread.

---

## 2. Two-Tier Cross-Engine Parity Suite

Implementation: [parity.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/validation/parity.py) | Tests: [test_strategytune_parity.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_strategytune_parity.py)

### Tier 1 — Exact Logic Parity (`2023-06-01..2023-06-15`, 1,391 IC Markets M15 bars vs 7 StrategyTune fills)

| Mode | Verdict | Count (PY/ST) | Max ts diff | Side / Grade | Max SL diff | Exact TP | Borderline 3.0R TP Shifts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `spread = 0.0` (pure logic) | **PASS** | `7 / 7` | `756 ms` | `7/7` exact (`5 A+`, `2 B`) | `0.00 pts` | `6 / 7` | `1` (`ST_7`) |
| `spread = 1.0` (empirical p50) | **PASS** | `7 / 7` | `756 ms` | `7/7` exact (`5 A+`, `2 B`) | `0.00 pts` | `7 / 7` | `0` (`max TP diff = 0.00 pts`) |

* **Borderline 3.0R TP Shift Explanation (`ST_7`, `2023-06-06 15:30 UTC`, Short, Grade B):**
  * At `spread = 0.0`, Python's expected entry is bar close `14535.0`, SL `14578.8` (`43.8` pts), nearest target `14401.7` (`3.043R >= 3.0`).
  * StrategyTune's live next-tick fill was `14534.4` (`0.6` pt lower due to live bid spread + tick drift), raising SL distance to `44.4` pts so `14401.7` dropped to `2.989R < 3.0`. StrategyTune correctly skipped `14401.7` and selected the next HTF level `14392.4` (`3.198R >= 3.0`).
  * Under empirical p50 `spread = 1.0`, Python's expected entry becomes `14534.5` (`44.3` pts SL), yielding `2.998R < 3.0` on `14401.7` and matching `14392.4` to **`0.00 pts`** across all 7/7 trades!
  * Strict mode (`allow_next_target_on_borderline_rr=False`) passes at `spread=1.0` and properly fails at `spread=0.0`.

### Tier 2 — Full-Year `2023` Live-Feed Parity (`bars_15m.parquet` vs `st_v1_2023_icmarkets_trades.json`)

Dataset: `bars_15m.parquet` (`117,559` exact IC Markets M15 bars, `2019-12-31..2024-12-31`, sliced strictly `< 2024-01-01` for parity and filtered to `2023-01-01..2023-12-31`).

| Comparison | Verdict | Trades (PY vs ST) | Count Diff (`≤15%`) | A+ Share (PY vs ST) | Grade Diff (`≤10%`) | PF (PY vs ST) | PF Diff (`≤0.25`) | Net PnL (PY vs ST) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **PY (`spread=1.0, 0, 0`) vs Raw ST** | **PASS** | `155 vs 154` | `0.65%` | `62.6% (97/58) vs 62.3% (96/58)` | `0.24%` | `1.319 vs 1.144` | `0.176` | `$12,479.78 vs $5,910.31` |
| **PY (default `CostConfig`) vs Raw ST** | **PASS** | `154 vs 154` | `0.00%` | `62.3% (96/58) vs 62.3% (96/58)` | `0.00%` | `1.254 vs 1.144` | `0.111` | `$10,459.94 vs $5,910.31` |

* **Microstructure note:** Even with default `CostConfig` (`1.5/2.5/1.2` spread + `0.5` comm + `0.5`/side slip), Python `2023` (`PF 1.254`, `+$10,459.94`, `52W/102L`) slightly exceeds raw StrategyTune IC Markets tick fills (`PF 1.144`, `+$5,910.31`, `47W/107L`) because tick-level intra-bar bid/ask spikes trigger stop-outs that M15 OHLC bars do not capture (for context, in the measured `2023-06-01..2023-06-15` sample above, `spread_p90` reached `2.0` pts in NY AM and Cash Open; full-year `2023` tick-spread percentiles were not separately measured). All parity gates pass by wide margins (`count`, `grade`, and `PF`).

---

## 3. Milestone 0 — Manual Benchmark Analysis

Tear sheets:
- [milestone0_leonqt22.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone0_leonqt22.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone0_leonqt22.html)
- [milestone0_leonqt.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone0_leonqt.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone0_leonqt.html)

*(Note: Both exports are pre-existing manual StrategyTune replay benchmarks; CLI convention evaluates both against `starting_balance=$10,000`. `LeonQT22` risked `~$201.89`/trade ≈ `2.0%` of `$10k` (`+41.52%`); `LeonQT` risked `~$242.87`/trade ≈ `~1.0%` of `$25k` (`-3.45%` on `$25k` / `-8.62%` on `$10k` CLI ref). Prop MC sweeps fixed `%` of starting balance per 1R so pass/blowup rates are invariant to the reference dollar balance.)*

| Metric | `LeonQT22` (36 trades) | `LeonQT` (28 trades) |
| :--- | :---: | :---: |
| Wins / Losses (WR) | `13 / 23` (`36.1%`) | `6 / 22` (`21.4%`) |
| Profit Factor | `1.88` (`2× stress: 1.65`) | `0.84` (`2× stress: 0.75`) |
| Expectancy / Total R | `+0.555R` / `+19.97R` | `-0.070R` / `-1.95R` |
| Net PnL (on `$10k` ref) | `+$4,151.65` (`+41.52%`) | `-$861.90` (`-8.62%`; `-3.45%` on `$25k`) |
| Avg Win R / Avg Loss R | `+3.34R` / `-1.02R` | `+3.42R` / `-1.02R` |
| Avg SL Points | `50.55 pts` | `60.61 pts` |
| Max DD / Max Loss Streak | `11.42%` / `6` losses | `26.54%` / `13` losses |
| Trade #1 vs Trade #2 | T1: `34` (`PF 2.06`, `+21.98R`) / T2: `2` (`PF 0.00`, `-2.01R`) | T1: `26` (`PF 0.77`, `-3.04R`) / T2: `2` (`PF 2.43`, `+1.09R`) |
| Outside `NY_AM`/`NY_PM` (`OTHER`) | `6` trades (`+$2,382.14` of `+$4,151.65`!) | `10` trades |

### Prop-Firm Monte Carlo (10,000 paths, `4%` daily DD, `8%` static DD, `8%/5%` P1/P2, `126d` funded `6%` EOD trailing)

| Benchmark | Risk % | P1 Pass | Combined Pass | Challenge Blowup | 60d Pass | Median Days | Funded 126d Blowup | G4 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`LeonQT22`** | `0.25%` | `100.0%` | **`99.98%`** | **`0.0%`** | `1.2%` | `148` | **`0.4%`** | **PASS** |
| **`LeonQT22`** | `0.50%` | `99.0%` | **`98.1%`** | **`1.9%`** | `36.7%` | `71` | **`9.5%`** | **PASS** |
| **`LeonQT22`** | `1.00%` | `91.5%` | `84.1%` | `15.9%` | `73.0%` | `32` | `32.6%` | FAIL |
| **`LeonQT22`** | **`2.00%` (actual)** | `65.9%` | **`48.2%`** | **`51.8%`** | `48.2%` | `11` | **`97.9%`** | **FAIL** |
| **`LeonQT`** | `0.25%–2.00%` | `16.6%–39.5%` | `3.9%–19.1%` | `67.2%–84.4%` | `0.0%–16.2%` | `11–296` | `41.7%–99.8%` | FAIL |

**Key Milestone 0 Takeaways:**
1. Despite `LeonQT22`'s headline `+41.5%` return, risking `2.0%` per trade produces a **`51.8%` challenge blowup rate** and **`97.9%` funded 126-day trailing blowup rate**! Dropping to **`0.5%` risk** transforms the identical trade stream into **`98.1%` combined pass / `1.9%` blowup / `9.5%` funded blowup**.
2. `LeonQT22` took `6` of `36` trades outside `NY_AM`/`NY_PM` (London `03:41`, `04:30`; NY Q1 `06:11`, `06:44`; Midday `12:06`, `12:21`) accounting for `+$2,382.14` (`57.4%` of total PnL), reinforcing the need for a strict mechanical multi-year baseline.
3. `LeonQT` (avg SL `60.61` pts, 13-loss streak) confirms discretionary manual variance cannot validate edge.

---

## 4. Milestone 1 — Pure Manual Baseline (`v1.0`)

### 4.1 Python Engine IS (`2020-01-01..2023-12-31`, `2019-12-31` warmup, default `StrategyConfig` & `CostConfig`)

Tear sheet: [milestone1_v1_baseline_is.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone1_v1_baseline_is.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone1_v1_baseline_is.html)  
Registry IDs: `0a292ee606b44e9b8f871c3b86184d73` (`selection`, 1×) | `d7dd0fa6a71049b2a0817d5dd8fd42db` (`diagnostic`, 2×)

* **Bars:** `93,888` IC Markets M15 bars (`2019-12-31..2023-12-31`).
* **Headline (1× Default Cost):** `507` trades (`144W / 363L`, `28.4%` WR), **`PF = 1.03`**, **`E[R] = -0.013`**, **`Total R = -6.50R`**, **`Net PnL = +$3,856.98` (`+3.86%`)**, `Sharpe = 0.11`, `Sortino = 0.22`, `Max DD = 12.68%`, `Ulcer = 7.10`, `DSR = 0.588` (diagnostic), `Max Loss Streak = 12`, `Avg SL = 33.33 pts`.
  *(Why `Net PnL > 0` while `Total R < 0`: `A+` trades risk `$500`/1R and made `+$10,964.81` / `+21.93R`, whereas `B` trades risk `$250`/1R and lost `-$7,107.83` / `-28.43R`.)*
* **2× Cost Stress (`diagnostic`):** `493` trades, `27.2%` WR, **`PF = 0.93`**, `-$10,317.66` (`-41.02R`), `Max DD = 20.69%`, `Max Loss Streak = 14`.
* **Promotion Gates (IS):** G1 **FAIL** (`1.03 < 1.40`), G2 **DIAGNOSTIC** (`0.588`), G3 **N/A** (baseline not swept), G4 **FAIL** (best `0.25%`: `4.1%` pass / `14.6%` blowup / `4.7%` funded blowup; `0.50%`: `24.6%` pass / `57.7%` blowup / `48.8%` funded blowup; `1.00%`: `24.2%` pass / `75.8%` blowup / `84.0%` funded blowup), G5 **FAIL** (`0.93 < 1.15`), G6 **N/A**, G7 **FAIL** (negative overall R; `2023` positive `+16.80R`, `2020–2022` negative).
* **Skip Diagnostics (strictly `2020–2023`):**
  * **`SL_TOO_WIDE` (`> 50 pts`): `953`** — nearly **1.9×** the number of executed trades (`507`)!
  * `RR_BELOW_MIN` (`< 3.0`): `116` (`117` incl. `2019-12-31` warmup bar)
  * `DAILY_CAP` (`> 2/day`): `17`
  * `NO_HTF_TARGET`: `7` (`8` incl. warmup)
  * `SL_TOO_TIGHT`, `DAILY_BREAKER`, `B_DISABLED`: `0`

#### Separated Breakdown (`v1.0` IS `2020–2023`)

| Dimension | Bucket | Trades | W / L | Win Rate | PF | E[R] | Total R | Net PnL ($) | Avg Win R / Loss R | Max Loss Streak |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Grade** | **`A+` (5/5)** | `289` | `85 / 204` | `29.4%` | **`1.11`** | **`+0.076`** | **`+21.93R`** | **`+$10,964.81`** | `+2.64R / -0.99R` | `11` |
| **Grade** | **`B` (4/5)** | `218` | `59 / 159` | `27.1%` | `0.82` | `-0.130` | `-28.43R` | `-$7,107.83` | `+2.16R / -0.98R` | `11` |
| **Session** | **`NY_AM`** | `419` | `111 / 308` | `26.5%` | `1.05` | `+0.007` | `+2.95R` | `+$6,160.66` | `+2.86R / -1.02R` | `12` |
| **Session** | **`NY_PM`** | `88` | `33 / 55` | `37.5%` | `0.86` | `-0.107` | `-9.45R` | `-$2,303.67` | `+1.05R / -0.80R` | `6` |
| **Trade #** | **`Trade #1`** | `441` | `120 / 321` | `27.2%` | `1.06` | `+0.003` | `+1.35R` | `+$7,401.33` | `+2.70R / -1.00R` | `11` |
| **Trade #** | **`Trade #2`** | `66` | `24 / 42` | `36.4%` | `0.77` | `-0.119` | `-7.85R` | `-$3,544.35` | `+1.18R / -0.86R` | `8` |

#### Regime Attribution Highlights (`v1.0` IS `2020–2023`)

* **Calendar Year:** `2020`: `123` (`26.8%` WR, `PF 0.84`, `-14.88R`) | `2021`: `152` (`27.6%` WR, `PF 1.00`, `-8.24R`) | `2022`: `78` (`21.8%` WR, `PF 0.97`, `-0.18R` — notice `2022` volatility caused massive SL-cap skips!) | `2023`: `154` (`33.8%` WR, `PF 1.25`, `+16.80R`).
* **Day of Week:** Strong mid-week concentration! `Tue` (`93`, `PF 1.35`, `+18.87R`) and `Wed` (`105`, `PF 1.58`, `+40.36R`) vs **`Mon` (`104`, `17.3%` WR, `PF 0.52`, `-46.67R`)**, `Thu` (`106`, `PF 0.83`, `-17.91R`), `Fri` (`99`, `PF 1.07`, `-1.15R`).
* **H1 ATR(14) Tercile:** `LOW_VOL` (`256`, `PF 1.08`, `+4.36R`), `MID_VOL` (`186`, `PF 0.92`, `-10.92R`), `HIGH_VOL` (`65`, `PF 1.15`, `+0.05R` — only 65 trades because fixed 50-pt cap filters out high-vol regimes).
* **H4 Trend/Range:** `TREND` (`169`, `PF 1.11`, `+2.95R`) vs `RANGE` (`337`, `PF 0.99`, `-8.31R`).

### 4.2 StrategyTune IC Markets Empirical Baseline (`2023`)

Tear sheet (via `cli.py import-st`, 1× comm+slip overlay): [milestone1_st_2023_icmarkets.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone1_st_2023_icmarkets.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone1_st_2023_icmarkets.html)  
Raw fills: [st_v1_2023_icmarkets_trades.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_v1_2023_icmarkets_trades.json)

* **Raw ST Fills (spread only, `2023`):** `154` trades (`47W / 107L`, `30.5%` WR), **`PF = 1.144`**, `E[R] = +0.033`, `+5.12R`, **`+$5,910.31`**, `Max DD = 6.89%`, `Max Loss Streak = 10`, `skipped_sl = 204`.
* **With `CostConfig` 1× Overlay (`+0.5` comm + `0.5`/side slip, tear sheet):** `PF = 1.07`, `+$3,027.86` (`-2.02R`), `Max DD = 7.97%`.
* **With `CostConfig` 2× Overlay (incremental spread + 2× comm/slip):** `PF = 0.94`, `-$3,083.63`.
* **Separated Raw ST `2023` Breakdown (grades inferred from `risk_usd`: `$495.95–$500.00` = `A+`, `$245.39–$250.00` = `B`):**

| Dimension | Bucket | Trades | W / L | Win Rate | PF | E[R] | Total R | Net PnL ($) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Grade** | **`A+` (5/5)** | `96` | `33 / 63` | `34.4%` | **`1.30`** | **`+0.192`** | **`+18.47R`** | **`+$9,230.66`** |
| **Grade** | **`B` (4/5)** | `58` | `14 / 44` | `24.1%` | `0.68` | `-0.230` | `-13.35R` | `-$3,320.35` |
| **Session*** | `NY_AM` (exec `<12:00`) | `120` | `32 / 88` | `26.7%` | `1.02` | `-0.031` | `-3.74R` | `+$537.85` |
| **Session*** | `NY_PM` (exec `<15:30`) | `24` | `10 / 14` | `41.7%` | `2.20` | `+0.314` | `+7.54R` | `+$4,549.91` |
| **Trade #** | `Trade #1` | `126` | `37 / 89` | `29.4%` | `1.16` | `+0.034` | `+4.30R` | `+$5,528.66` |
| **Trade #** | `Trade #2` | `28` | `10 / 18` | `35.7%` | `1.06` | `+0.029` | `+0.82R` | `+$381.65` |

*\*Note on Session & Grade in `import-st`: `strategytune_importer.py` tags `grade="MANUAL"` and classifies `session_block` from next-bar **fill** timestamp `entry_ts_ms`. Consequently, `10` StrategyTune trades whose **signal** bar closed at `12:00:00` (5 `NY_AM` signals) or `15:30:00` (5 `NY_PM` signals) appear under `OTHER` in the raw tear sheet (`+$822.55` raw). In addition, raw `import-st` Prop MC treats `B` trades (`grade="MANUAL"`) at `1.0×` risk (`0.50%` tier: `23.7%` pass / `71.0%` blowup); grade-scaled Prop MC (`B = 0.5×`) improves `0.50%` to `51.1%` pass / `36.3%` blowup / `36.8%` funded blowup (still FAIL G4).*

---

## 5. Key Diagnostic Insights Entering Milestone 2 (IS `2020–2023` Hypotheses)

1. **`B` Setups Destroy Edge Across Both Engines:** IS `2020–2023` `A+` (`+21.93R`, `PF 1.11`, `+$10.96k`) vs `B` (`-28.43R`, `PF 0.82`, `-$7.11k`); confirmed independently on ST `2023` ticks (`A+`: `PF 1.30`, `+$9.23k` vs `B`: `PF 0.68`, `-$3.32k`). → **Prioritize H3 (`A+ only`).**
2. **Fixed `50 pt` SL Cap Drops `953` Setups (`65%` of valid triggers!):** Especially acute in high-vol `2022` (only `78` trades vs `152–154` in `2021`/`2023`). → **Prioritize H1 (`M5` iFVG entry refinement) & H2 (`%`-of-price / `ATR(14)` SL cap).**
3. **`NY_PM` & `Trade #2` Get Clipped by `16:00 NY` Flat:** In IS `2020–2023`, `NY_PM` avg winner is only `+1.05R` (`PF 0.86`) and `Trade #2` avg winner is `+1.18R` (`PF 0.77`) vs `NY_AM` `+2.86R` (`PF 1.05`) and `Trade #1` `+2.70R` (`PF 1.06`). *(Note: `2023` alone had unusually strong `NY_PM` `PF 2.20`, highlighting why multi-year IS testing matters!)* → **Test H3 (`NY AM only`, `max_trades_per_day=1`).**
4. **H4 / H5 Pending:** Test `ny_only` vs `24h` liquidity consumption, fractal `k=1` vs `k=2`, FVG `close_through` vs `ce_50`, and `be_1r`/`be_1_5r`/`partial_2r_be` strictly one variable at a time on IS `2020–2023`.
5. **Notable Attribution Observation:** `Mon` was severely negative in both IS `2020–2023` (`-46.67R`, `PF 0.52`) and ST `2023` (`-21.58R`, `PF 0.17`) — record for awareness, do **not** blind-filter Monday without checking mechanistic cause / WF `2024` stability to avoid data-mining!

---

## 6. Milestone 2 — Controlled IS Ablations (H1–H5 + Synthesis, `2020–2023` ONLY)

Script: [run_rd_suite.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_rd_suite.py) (`ny_amdx.py` SHA-256 prefix: `b45628b194ecd089`)  
Reports: [milestone2_rd_summary.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone2_rd_summary.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone2_rd_summary.html) | [milestone2_rd_summary.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone2_rd_summary.json)  
Top Candidate Tear Sheet: [milestone_2_top_is_candidate_m2_syn_pct030_aplus_be1r.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone_2_top_is_candidate_m2_syn_pct030_aplus_be1r.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone_2_top_is_candidate_m2_syn_pct030_aplus_be1r.html)  
Cumulative Registry: **`N = 28` selection trials** (`1` baseline + `1` H1 ST M5 + `11` H2 + `5` H3 + `3` H4 + `3` H5 + `4` Synthesis) | `6` diagnostic runs (`2024` WF and `2025–2026` Locked OOS strictly untouched).

> **Honest Verdict:** **NO IS candidate clears ALL three headline IS thresholds simultaneously (`PF >= 1.40` + `DSR >= 0.95` + `Prop MC >= 85%` combined pass).** However, the minimal 3-factor synthesis **`m2_syn_pct030_aplus_be1r`** clears **G1 (`PF 1.587`)**, **G5 (`2× PF 1.383`)**, and **G7 (`47.6%` max year share, all 4 years positive)**, with low Prop MC blowup (`8.4%`) and funded trailing blowup (`8.8%`) at `0.50%` risk. It fails **G2 (`DSR = 0.554 < 0.95` at `N = 28`)** and **G4 (`61.9% < 85%` combined pass in 500d)** primarily due to low trade frequency (`211` trades / 4 yrs ≈ `53/yr`).

### 6.1 Summary by Hypothesis (IS `2020–2023`, `DSR` recomputed at cumulative `N = 28`)

* **H1 — Refinement Timeframe (`M5` vs `M15`, StrategyTune IC Markets Real Ticks):**
  * `M5` ([h1_m5_is_2020_2023_summary.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/h1_m5_is_2020_2023_summary.json)): `1,506` trades (`351W / 1,153L`, `23.3%` WR), **`-$71,170.59`**, all 4 years negative (`2020: -$20,153.83`, `2021: -$14,416.23`, `2022: -$2,076.92`, `2023: -$34,523.61`). → **REJECTED; keep Rule 4 strictly on M15.**
* **H2 — SL Cap Normalization (from `fixed_pts=50.0`: `507` trades, `PF 1.027`, `-6.50R`, `+$3,856.98`):**
  * **Winner — `pct_price=0.0030` (`0.30%`):** `352` trades, `29.5%` WR, **`PF 1.232`**, **`+42.29R`**, **`+$22,302.80`**, `DD 8.59%`, `Avg SL 28.7 pts`, `skip_wide 1,209`.
  * Runners-up: `fixed_pts=40.0` (`358`, `PF 1.130`, `+23.29R`), `pct_price=0.0025` (`251`, `PF 1.133`, `+15.63R`).
  * Wider caps **all degraded** edge (`fixed=60`: `PF 0.999, -23.25R`; `fixed=80`: `PF 0.986, -28.06R`; `atr_h1=1.2/1.5/2.0`: `PF 1.022 / 0.920 / 0.960`, `-7.93R / -55.96R / -37.54R`). Very tight caps choked sample & magnified cost drag (`pct=0.0015`: `59`, `PF 0.868`; `pct=0.0020`: `145`, `PF 0.952`; `fixed=30`: `208`, `PF 0.993`).
* **H3 — Session, Grade & Daily Cap Attribution:**
  * **Winner — `trade_b_setups=False` (`A+` only):** `307` trades, `30.0%` WR, **`PF 1.144`**, **`+30.65R`**, **`+$15,325.86`**, `DD 9.62%`.
  * Modest gains: `ny_am_only` (`419`, `PF 1.050`, `+2.95R`), `max_trades_per_day=1` (`441`, `PF 1.059`, `+1.35R`), `aplus_ny_am` (`255`, `PF 1.122`, `+23.02R`), `aplus_ny_am_max1` (`242`, `PF 1.134`, `+24.02R`). Pruning `NY_PM` removed profitable `A+` PM trades.
* **H4 — HTF Liquidity & FVG Mechanics:**
  * **Winner — `fvg_mitigation_mode="ce_50"`:** `472` trades, `28.6%` WR, `PF 1.071`, `+10.74R`, `+$9,252.78`, `DD 11.39%`.
  * Modest gain: `fractal_k=2` (`499`, `PF 1.054`, `+7.17R`).
  * Rejected: `liquidity_consumption_mode="ny_only"` (`539`, `PF 0.975`, `-19.16R`, `DD 20.85%`).
* **H5 — In-Trade Management:**
  * **Winner — `management_mode="be_1r"`:** `512` trades, `23.0%` WR, **`PF 1.171`**, **`+27.98R`**, **`+$17,733.19`**, `DD 9.27%`, `avg_loss_r -0.664R` (saves baseline's `43` SL-after-`MFE>=2R` reversals).
  * Runner-up: `be_1_5r` (`509`, `25.9%` WR, `PF 1.136`, `+27.01R`, `DD 7.67%`).
  * Weak: `partial_2r_be` (`507`, `36.5%` WR, `PF 1.050`, `+8.31R`, `DD 13.41%` — truncates `3.8R+` TP tail).

### 6.2 Disciplined Top-Hypothesis Synthesis & Stress / Prop MC (10,000 Paths)

| Candidate | Trades | WR | PF (1×) | PF (2×) | E[R] | Total R | Net PnL ($) | Max DD% | DSR (`N=28`) | Best Risk % | Pass / Blow / Funded | G4 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `v1_0_baseline` | `507` | `28.4%` | `1.027` | `0.928` | `-0.013` | `-6.50` | `+$3,856.98` | `12.68%` | `0.033` | `0.25%` | `4.1% / 14.6% / 4.7%` | **FAIL** |
| `m2_syn_pct030_aplus` | `210` | `30.5%` | `1.308` | — | `+0.216` | `+45.32` | `+$22,661.14` | `6.62%` | `0.253` | — | — | — |
| `m2_syn_pct030_aplus_be1_5r` | `211` | `28.0%` | `1.447` | — | `+0.259` | `+54.75` | `+$27,373.61` | `6.28%` | `0.396` | — | — | — |
| **`m2_syn_pct030_aplus_be1r`** | **`211`** | **`27.5%`** | **`1.587`** | **`1.383`** | **`+0.304`** | **`+64.22`** | **`+$32,108.71`** | **`5.43%`** | **`0.554`** | **`0.50%`** | **`61.9% / 8.4% / 8.8%`** | **FAIL** |
| `m2_syn_pct030_aplus_ce50_be1r` | `198` | `26.3%` | `1.552` | `1.344` | `+0.291` | `+57.55` | `+$28,776.67` | `5.50%` | `0.489` | `0.50%` | `56.2% / 8.5% / 8.7%` | **FAIL** |

### 6.3 Robustness Profile of `m2_syn_pct030_aplus_be1r` (Zero Time/DOW/Reaction Filters Applied)

* **Calendar Year (all 4 positive; G7 PASS `47.6%` max share):** `2020: 39` (`PF 1.07, +1.60R`) | `2021: 69` (`PF 1.68, +22.21R`) | `2022: 23` (`PF 1.72, +9.84R`) | `2023: 80` (`PF 1.75, +30.57R`).
* **Side (both strong):** `Long: 61` (`PF 1.78, +26.28R`) | `Short: 150` (`PF 1.50, +37.94R` — flipped from baseline `-52.05R`!).
* **Day of Week (all 5 positive):** `Mon +3.95R (1.15)`, `Tue +10.67R (1.51)`, `Wed +31.59R (2.46)`, `Thu +4.15R (1.17)`, `Fri +13.85R (1.91)`.
* **Session / Trade # / Regime (all positive):** `NY_AM +54.99R (1.57)`, `NY_PM +9.22R (1.73)`; `T1 +58.23R (1.60)`, `T2 +5.99R (1.49)`; `LOW/MID/HIGH_VOL` all `PF >= 1.43`; `RANGE +38.69R (1.53)`, `TREND +26.67R (1.75)`.
* **HTF Reaction Family:** `NY_Q1: 40` (`PF 2.59, +28.58R`), `LONDON: 78` (`PF 1.59, +20.30R`), `H1_FVG: 65` (`PF 1.41, +17.58R`), `ASIA: 8` (`+0.80R`), `NY_AM: 5` (`+0.70R`), `PDH/PDL: 3` (`-1.80R`), `H1_SWING: 12` (`-1.94R`).

### 6.4 Key Diagnostic Leaks & Pre-Milestone-3 Caveats

1. **Pre-08:30 NY Noise (Baseline Diagnostic):** In baseline `v1.0`, `07:30 NY` (`-21.74R, PF 0.39`) and `08:00 NY` (`-33.06R, PF 0.66`) leaked `-54.80R` vs `08:30–10:00 NY` (`+47.18R`). In `m2_syn_pct030_aplus_be1r`, `07:30 NY` remained negative (`-7.38R, PF 0.32`) while `08:00 NY` turned slightly positive (`+3.78R, PF 1.16`). Do **not** add an ad-hoc `08:30` filter without testing on `2024` WF first.
2. **Upper Edge of `pct_price` Grid:** `0.30%` was the highest `pct_price` tested (`fixed_40` = `+23.29R`, `fixed_50` = `-6.50R`). Milestone 3's `±20%` IS plateau sweep on `sl_cap_pct` (`0.0024 / 0.0030 / 0.0036`) will directly test whether `0.30%` sits on a broad plateau rather than a knife edge.
3. **`be_1r` Tick-Level Risk:** In Python M15 OHLC simulation, `be_1r` activates after a closed bar achieves `>= 1.0R` MFE without hitting SL (`avg_loss_r` improves `-0.99R → -0.72R`). Intra-bar tick whipsaws on StrategyTune (`icmarkets` & `pepperstone`) may stop out BE trades more frequently — Milestone 3 MUST implement `pct_price` + `be_1r` in StrategyTune TypeScript and run Gate 6 multi-broker `2024` tick parity!
4. **Low Trade Frequency Drives G2 & G4 Failures:** At `~53` trades/yr, 500 business days gives `~105` trades, so `29.7%` of `0.50%`-risk MC paths time out without blowing up (`8.4%` blowup, `8.8%` funded blowup) or clearing both phases (`61.9%`). Next step: inspect `m2_syn_pct030_aplus_be1r` (and backup `m2_syn_pct030_aplus_ce50_be1r` / `m2_syn_pct030_aplus_be1_5r`) in **Milestone 3** (`±20%` IS plateau + frozen `2024` WF + StrategyTune `icmarkets`/`pepperstone` tick parity), keeping Locked OOS `2025–2026` sealed!

---

## 7. Milestone 3 — Walk-Forward, Parameter Plateau & Multi-Broker Parity (`2020–2024`)

Reports: [milestone3_wf_validation.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone3_wf_validation.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone3_wf_validation.html) | [milestone3_wf_validation.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone3_wf_validation.json)  
Primary C1 `IS+WF` Tear Sheet: [milestone_3_c1_be1r_is_wf_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone_3_c1_be1r_is_wf_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/milestone_3_c1_be1r_is_wf_2020_2024.html)  
StrategyTune `2024` Exports (`2024-01-01..2024-12-30`, 365d Free-tier leap-year cap; Python had `0` trades on `2024-12-31`):
- [st_m3_c1_be1r_2024_icmarkets_trades.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_m3_c1_be1r_2024_icmarkets_trades.json) | [Pepperstone](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_m3_c1_be1r_2024_pepperstone_trades.json)
- [st_m3_c2_be1_5r_2024_icmarkets_trades.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_m3_c2_be1_5r_2024_icmarkets_trades.json) | [Pepperstone](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_m3_c2_be1_5r_2024_pepperstone_trades.json)

Registry: **`N = 28` selection trials** (frozen — zero new selection trials in Milestone 3) | `68` diagnostic runs (`54` G3 plateau + `3` WF + `4` ST `2024` parity + `1` rolling-refit summary + `6` prior) | **`0` OOS runs (`2025–2026` SEALED)**.

> **OOS Readiness Verdict: LOCKED / DO NOT UNLOCK `2025–2026` YET.**  
> Primary C1 (`m2_syn_pct030_aplus_be1r`) proves the Milestone 2 gains are **NOT** a parameter knife-edge (`54/54` = `100%` IS plateau, rolling-refit `WFE = 0.836`, real-tick `be_1r` cleanly matches bar-level logic across `75/76` trades and beats both `be_1_5r` and `set_and_forget` on both brokers!). **However, `2024` WF was flat-to-negative** (`PF 0.957` PY / `1.018` ST IC 1× / `0.934` ST Pep 1×), failing **G1 (WF)**, **G2 (`DSR = 0.442 < 0.95`)**, **G4 (Prop MC)**, **G5 (WF 2×)**, and **G6 (both brokers `< 1.30`)**.

### 7.1 Per-Split Scorecard (Primary C1: `pct_price=0.0030, A+, be_1r`)

| Split / Engine | Trades | WR | PF (1×) | PF (2×) | Total R | DSR (`N=28`) | G1 | G2 | G3 | G4 | G5 | G6 | G7 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IS `2020–2023`** | `211` | `27.5%` | `1.587` | `1.383` | `+64.22R` | `0.554` | PASS | DIAG | **PASS (`100%`)** | FAIL (`61.9%`) | PASS | N/A | PASS (`47.6%`) |
| **WF `2024` (PY)** | `76` | `21.1%` | `0.957` | `0.837` | `-1.77R` | `0.016` | **FAIL** | **FAIL** | N/A | **FAIL (`0.4%`)** | **FAIL** | **FAIL** | ATTR |
| **IS+WF `2020–2024`** | `287` | `25.8%` | `1.414` | `1.238` | `+62.45R` | `0.442` | PASS | **FAIL** | PASS (`100%`) | **FAIL (`50.5%`)** | PASS | **FAIL** | PASS (`48.9%`) |
| **ST IC `2024` (1×)** | `77` | `24.7%` | `1.018` | `0.869` | `+$379` | `0.023` | **FAIL** | DIAG | N/A | **FAIL (`1.1%`)** | **FAIL** | **FAIL** | ATTR |
| **ST Pep `2024` (1×)** | `72` | `19.4%` | `0.934` | `0.797` | `-$1,314` | `0.014` | **FAIL** | DIAG | N/A | **FAIL (`0.4%`)** | **FAIL** | **FAIL** | ATTR |

* **Backup C2 (`be_1_5r`) & Reference (`set_and_forget`) `2024` WF (PY):** C2 `PF 0.825` (`-8.42R`, `IS+WF PF 1.271`, `G7 FAIL 63.9%`); `set_and_forget` `PF 0.784` (`-11.99R`, `IS+WF PF 1.165`, `G7 FAIL 74.6%`). **Quarterly `2024` C1:** `Q1: +5.52R (PF 1.371)` | `Q2: -2.09R (0.800)` | `Q3: -3.13R (0.575, 1/15 wins)` | `Q4: -2.07R (0.766)` (`1/4` profitable quarters).

### 7.2 Gate 3 IS `±20%` Parameter Plateau & Anchored Rolling-Refit Audit

* **Gate 3 (`2020–2023`, 54 cells = `3×3×3×2`):** **`54 / 54` (`100.0%`) PASS** (`PF >= 1.20` and `total_r > 0`; min PF `1.392`, max PF `1.655`).
  * Marginals: `sl_cap_pct`: `0.0024` (`mean PF 1.589`), `0.0030` (`1.567`), `0.0036` (`1.432`) | `reaction_lookback_bars`: `6` (`1.495`), `8` (`1.572`), `10` (`1.521`) | `fractal_k`: `1` (`1.512`), `2` (`1.547`) | `min_h1_fvg_pts` (`1.6/2.0/2.4`): **identical** (`1.529` — H1 FVGs virtually never sit inside `1.6–2.4` pts on NQ, so there are `18` effectively distinct cells, all `18/18` passing!).
* **Anchored Rolling-Refit (`2020–2024`, 8 pre-registered candidates):** All 3 folds independently selected `pct030_aplus_be1r`!
  * Fold 1 (`2022` OOS): `PF 1.721, +9.84R, WFE 0.886` | Fold 2 (`2023` OOS): `PF 1.747, +30.57R, WFE 2.037` | Fold 3 (`2024` OOS): `PF 0.957, -1.77R, WFE -0.122`.
  * **Overall `WFE = 0.836`** (`Mean IS Sharpe 0.906`, `Mean OOS Sharpe 0.758`, Stitched OOS `2022–2024`: `179` trades, `PF 1.402`, `+38.64R`).
  * *Caveat:* `_M3_REFIT_CANDIDATES` included IS-discovered winners overlapping Folds 1 (`2022`) and 2 (`2023`), so **only Fold 3 (`2024`, `WFE = -0.122`) is strictly post-selection**.

### 7.3 Gate 6 — Multi-Broker Tick Parity & Bar-vs-Tick `be_1r` Verification (`2024`)

* **C1 `be_1r` Raw (spread-only):** IC `77` (`PF 1.103`, `+$2,079.90`) vs Pep `72` (`PF 1.013`, `+$236.19`) → trade diff **`6.5%` (`PASS <= 10%`)**, PF `< 1.30` (**`G6 FAIL`**).
* **C2 `be_1_5r` Raw:** IC `77` (`PF 0.930`, `-$1,666.66`) vs Pep `72` (`PF 0.825`, `-$4,041.29`) → **`G6 FAIL`**. Reference IC `set_and_forget` `2024`: `77` trades, `-$3,213.54`. **`be_1r` beat `be_1_5r` and `set_and_forget` on real ticks across both brokers!**
* **Bar-vs-Tick `be_1r` (`PY 365d` vs `ST IC Raw`):** **`75 / 76` Python trades matched** (`37` FULL_SL, `16` BE_STOP, `12` EOD, `8` TP exact — **zero** `PY:TP -> ST:BE_STOP` whipsaws!). Mean ΔR = **`+0.078R`** favoring ST (`+4.12R` vs `-1.75R`), with 3 notable divergences: `2024-02-13` CPI gap slippage (`-1.03R → -2.12R`, `-1.09R`), `2024-11-28` (`-1.17R → +0.00R`), and `2024-04-05` (`-1.04R → +3.40R`).

### 7.4 Decision & Recommended Next R&D Step
- **Keep Locked OOS `2025–2026` SEALED.** C1 does **not** yet pass G1 (WF), G2 (DSR), G4 (Prop MC), G5 (WF 2×), or G6 (both brokers `>= 1.30`).
- **Key diagnostic observation:** `2024` broke down sharply in `Q3` (`1/15` wins) and experienced `2024-02-13` CPI macro slippage (`-2.12R`), while NQ climbed toward `21,000+` (making `0.30%` ≈ `63 pts`). Before spending any more selection trials, investigate **purely principled structural questions** on `2020–2024` (e.g., whether news/macro-release windows like `08:30` CPI/NFP or `07:30–08:30` pre-open chop explain `2024` losses, OR whether `NY_Q1`-anchored / `min_sl` floor improvements generalize across `2020–2024`) while tracking every new selection trial transparently in `experiment_registry.jsonl`!

---

## 8. Iteration 2 — Principled Structural R&D (`2020–2024`, Second-Pass WF)

Script: [run_iteration2_rd.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_iteration2_rd.py) | Calendar: [macro_calendar.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/engine/macro_calendar.py)  
Reports & Tear Sheets:
- Primary IS (`2020–2023`): [iteration_2_primary_is_2020_2023.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_2_primary_is_2020_2023.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_2_primary_is_2020_2023.html)
- Primary IS+WF (`2020–2024`): [iteration_2_primary_is_wf_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_2_primary_is_wf_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_2_primary_is_wf_2020_2024.html)
- Raw JSON: [iteration2_is_ablations.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration2_is_ablations.json) | [iteration2_is_synthesis.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration2_is_synthesis.json) | [iteration2_wf_validation.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration2_wf_validation.json)
- StrategyTune `2024` Exports (`NY AMDX Strategy` v5, `NY AMDX Signals` v4): [IC Markets](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i2_am0800_pm1430_2024_icmarkets_trades.json) (`ri73rsg414fmixp93zyfffpd`) | [Pepperstone](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i2_am0800_pm1430_2024_pepperstone_trades.json) (`p4p52o96he17hlp2cqtjkpu0`)

Registry: **`N = 43` cumulative selection trials** (`+12` single-factor ablations + `+3` synthesis) | `126` diagnostic runs (`+54` Gate 3 plateau + `+2` WF + `+2` ST `2024` parity) | **`0` OOS runs (`2025–2026` SEALED)**.

> **Honest Verdict: MAJOR STRUCTURAL GAIN OVER 5 YEARS (`PF 1.414 → 1.800`, `2× PF 1.238 → 1.564`), BUT KEEP LOCKED OOS `2025–2026` SEALED.**  
> Two pure session-window boundaries (**`ny_am_entry_start_min = 480` [`08:00 NY`]** and **`ny_pm_entry_end_min = 870` [`14:30 NY`]**) lifted IS `2020–2023` to **`PF 2.098` (`2× PF 1.823`, `+85.97R`, `DSR 0.849`)** with a **`54 / 54` (`100.0%`) Gate 3 plateau (`PF 1.578–2.491`)**, improved `2024` Q1–Q3 cleanly (`Q1 +1.76R`, `Q2 +1.84R`, `Q3 -0.05R`), and cut 5-year Prop MC blowup by **4×** (`14.1% → 3.4%` at `0.50%` risk). However, **`2024` overall remained flat (`-1.15R` PY / `+$2,125 USD` IC raw / `-$470 USD` Pep raw)** due to **`Q4 2024` (`-4.70R`)**, failing **G1 (WF)**, **G2 (`DSR 0.757 < 0.95`)**, **G4 (`66.5% < 85%` 500d pass)**, and **G6 (multi-broker PF `< 1.30`)**.

### 8.1 Controlled IS Ablations Relative to Anchor `C1` (`2020–2023`, `N = 43`)

| Group | Variant | Trades | WR% | PF (`1×`) | PF (`2×`) | E[R] | Total R | Sharpe | DD% | DSR (`N=40/43`) | Prop `0.50%` (Pass/Blow) | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **ANCHOR** | `C1 (pct030 + A+ + be_1r)` | `211` | `27.5%` | `1.587` | `1.383` | `+0.304` | `+64.22R` | `1.06` | `5.43%` | `0.473` | `61.9% / 8.4%` | Reference |
| **I2-A** | **`am_0800` (`>= 08:00 NY`)** | **`180`** | **`31.1%`** | **`1.866`** | **`1.627`** | **`+0.427`** | **`+76.86R`** | **`1.31`** | **`5.31%`** | **`0.722`** | **`72.2% / 3.4%`** | **WINNER (all 4 yrs up)** |
| I2-A | `am_0830` (`>= 08:30 NY`) | `137` | `32.8%` | `1.804` | `1.583` | `+0.402` | `+55.11R` | `1.15` | `6.05%` | `0.567` | `52.0% / 2.1%` | Cuts `2022` to 6t |
| I2-A | `am_0900` (`>= 09:00 NY`) | `106` | `37.7%` | `1.978` | `1.804` | `+0.472` | `+49.99R` | `1.18` | `3.49%` | `0.604` | `43.9% / 0.7%` | Too sparse (`4t` in `2022`) |
| I2-A | `pm_1500` (`< 15:00 NY`) | `202` | `27.7%` | `1.662` | `1.451` | `+0.342` | `+69.00R` | `1.15` | `5.13%` | `0.568` | `65.6% / 6.6%` | Runner-up |
| **I2-A** | **`pm_1430` (`< 14:30 NY`)** | **`192`** | **`27.6%`** | **`1.741`** | **`1.513`** | **`+0.382`** | **`+73.32R`** | **`1.23`** | **`5.05%`** | **`0.646`** | **`68.7% / 5.1%`** | **WINNER (EOD `32→20`)** |
| I2-B | `macro_window_flat` | `204` | `27.0%` | `1.447` | `1.290` | `+0.236` | `+48.10R` | `0.83` | `5.43%` | `0.286` | `48.1% / 11.3%` | **REJECTED (`-16.12R`)** |
| I2-B | `macro_session_block` | `200` | `27.5%` | `1.487` | `1.326` | `+0.255` | `+51.01R` | `0.88` | `5.40%` | `0.326` | `50.1% / 10.2%` | **REJECTED (`-13.21R`)** |
| I2-B | `macro_full_day` | `187` | `26.7%` | `1.390` | `1.241` | `+0.210` | `+39.32R` | `0.71` | `5.34%` | `0.200` | `38.8% / 13.7%` | **REJECTED (`-24.90R`)** |
| **I2-C** | **`react_no_swings`** | `205` | `27.3%` | `1.635` | `1.426` | `+0.328` | `+67.31R` | `1.12` | `5.37%` | `0.539` | `65.1% / 6.8%` | Modest gain (`+3.09R`) |
| I2-C | `react_sessions_h1fvg` / `core_qt` | `203` | `26.6%` | `1.606` | `1.400` | `+0.316` | `+64.23R` | `1.07` | `5.37%` | `0.494` | `62.4% / 8.5%` | Neutral |
| I2-C | `react_sessions_only` | `170` | `25.9%` | `1.646` | `1.414` | `+0.340` | `+57.78R` | `1.05` | `5.28%` | `0.472` | `55.6% / 5.8%` | Lower Total R & Sharpe |
| **I2-SYN** | **`i2_syn_am0800_pm1430`** | **`161`** | **`31.7%`** | **`2.098`** | **`1.823`** | **`+0.534`** | **`+85.97R`** | **`1.49`** | **`4.95%`** | **`0.849`** | **`79.1% / 1.6%`** | **PRIMARY WINNER** |
| I2-SYN | `i2_syn_am0800_pm1500` | `171` | `31.6%` | `1.977` | `1.728` | `+0.477` | `+81.65R` | `1.40` | `5.02%` | `0.786` | `75.9% / 2.6%` | Backup |
| I2-SYN | `i2_syn_am0800_pm1430_noswings` | `160` | `31.2%` | `2.096` | `1.821` | `+0.536` | `+85.75R` | `1.48` | `4.95%` | `0.847` | `78.4% / 1.8%` | Redundant (`-1` trade) |

* **Key Macro Finding (`I2-B`):** Official BLS CPI (`08:30`), BLS NFP (`08:30`), and FOMC (`14:00`) releases are **net-positive AMDX catalysts** across `2020–2023` — blocking them cost `-13.21R` to `-24.90R` without lowering Max DD. Keep trading macro days unless a specific prop firm contractually prohibits news-window fills.

### 8.2 Gate 3 Plateau, Second-Pass `2024` WF & Multi-Broker Real-Tick Parity (`i2_syn_am0800_pm1430`)

* **Gate 3 IS Plateau (`2020–2023`, `54` distinct cells across `sl_cap_pct [0.0024/0.0030/0.0036]` × `reaction_lookback [6/8/10]` × `fractal_k [1/2]` × `ny_am_entry_start_min [465/480/495]`):** **`54 / 54` (`100.0%`) PASS**, **`PF min = 1.578`, `max = 2.491`**. Notably, tighter **`sl_cap_pct = 0.0024`** led the plateau (`mean PF 2.149 [1.829..2.491]`) vs `0.0030` (`1.994`) and `0.0036` (`1.720`).
* **Per-Split Scorecard (`N = 43`):**
  * **IS `2020–2023`:** `161` trades, `31.7%` WR, **`PF 2.098`** (`2× PF 1.823`), **`+85.97R` (`+$42,984.25 USD`)**, `DD 4.95%`, `DSR 0.849`, `G7 PASS (46.4%)`, `Prop 0.50% = 79.1% pass / 1.6% blow / 2.5% funded blow` (`2020: +9.34R PF 1.64`, `2021: +26.10R PF 1.93`, `2022: +10.60R PF 2.28`, `2023: +39.92R PF 2.46`).
  * **WF `2024` (Second-Pass, PY):** `53` trades, `18.9%` WR, `PF 0.959` (`2× PF 0.802`), `-1.15R` (`-$572.71 USD`), `DD 4.75%`. Quarters: **`Q1 +1.76R (PF 1.186)`**, **`Q2 +1.84R (PF 1.295)`**, **`Q3 -0.05R (PF 0.989)`**, **`Q4 -4.70R (PF 0.400, 1/11 wins)`**.
  * **Combined `IS+WF 2020–2024` (PY):** `214` trades, `28.5%` WR, **`PF 1.800`** (`2× PF 1.564`), **`+84.82R` (`+$42,411.53 USD`)**, `DD 4.95%`, `DSR 0.757` (FAIL), `G7 PASS (47.1%)`, `Prop 0.50% = 66.5% pass / 3.4% blow / 3.8% funded blow` (FAIL G4 due to 500d timeout at `~43` trades/yr).
  * **Gate 6 Multi-Broker `2024` (`2024-01-01..2024-12-30`, real ticks):**
    * **IC Markets:** `54` trades, raw **`PF 1.158` (`+$2,125.07 USD`)**, `1× PF 1.067` (`+$961.37 USD`), `2× PF 0.910`.
    * **Pepperstone:** `50` trades, raw `PF 0.964` (`-$470.20 USD`), `1× PF 0.891` (`-$1,508.70 USD`), `2× PF 0.764`.
    * Count diff **`7.4%` (`PASS <= 10%`)**, **PF `< 1.30` (`G6 FAIL`)**. Bar-vs-tick IC Markets match: **`52 / 53` Python trades matched** (`24` FULL_SL, `13` BE_STOP, `8` EOD, `5` TP exact, **0 `PY:TP -> ST:BE_STOP` whipsaws**, mean `ΔR = +0.103R` favoring ST ticks!).

### 8.3 `2024` Forensic Diagnosis — Two Structural Levers Surfaced for Iteration 3

1. **SL-Width Creep Above `50` Points (`SL >= 50 pts`):** On IS (`2020–2023`, NQ `8k–16.5k`), `0.30%` never exceeded `50` pts (`avgSL = 28.7 pts`; `20–35 pts` printed `PF 2.65, +69.65R`). In `2024`, NQ surged past `17k–22k`, lifting `avgSL` to **`40.1 pts`** and allowing `11` trades with **`SL >= 50 pts`**, which lost **`-4.09R` (`PF 0.337`)** — while `SL 20–35 pts` STILL printed **`PF 1.739` (`+4.39R`)** and `35–50 pts` printed **`PF 1.058` (`+0.79R`)**! Meanwhile Gate 3 already showed `sl_cap_pct = 0.0024` (`~48 pts` at `20k`) topped IS (`mean PF 2.149`). → **Test a hybrid SL cap (`min(pct_price, 50 pts)`) / tighter `pct_price` (`0.0024`) + `min_sl_points` floor.**
2. **Target Completion vs Trade Frequency (`min_rr = 3.0` → actual `avgRR = 3.98–4.03R`):** Because Rule 3 skips any opposing HTF level below `3.0R`, actual selected targets average **`~4.0R`**. In `2024`, `27/53` (`50.9%`) trades reached `>= 1.0R`, `15/53` (`28.3%`) reached `>= 2.0R`, `12/53` (`22.6%`) reached `>= 2.5R`, yet **`14` trades reversed back to `BE_STOP`** waiting for a `4.0R` HTF target! Simultaneously, `~43` trades/yr caps 500-day Prop MC pass rate at `66.5%` even with only `3.4%` blowup. → **Test `min_rr` (`2.0 / 2.5` vs `3.0`) strictly on IS (`2020–2023`)** to check whether cleaner target completion + higher trade count simultaneously improves `2024` consistency, lifts `DSR >= 0.95`, and pushes Prop MC `>= 85%` pass!

---

## 9. Iteration 3 — Hybrid SL Cap & Target R:R Ablations (`2020–2024`, Third-Pass WF)

Script: [run_iteration3_rd.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_iteration3_rd.py) | Tests: [test_iteration3_sl_tp.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_iteration3_sl_tp.py)  
Reports & Tear Sheets:
- Primary IS (`2020–2023`): [iteration_3_hybrid_cap45_is_2020_2023.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_3_hybrid_cap45_is_2020_2023.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_3_hybrid_cap45_is_2020_2023.html)
- Primary IS+WF (`2020–2024`): [iteration_3_hybrid_cap45_is_wf_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_3_hybrid_cap45_is_wf_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_3_hybrid_cap45_is_wf_2020_2024.html)
- Raw JSON: [iteration3_is_ablations.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration3_is_ablations.json) | [iteration3_wf_validation.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration3_wf_validation.json)
- StrategyTune `2024` Exports (`NY AMDX Strategy` v6, `NY AMDX Signals` v5):
  - `cap45`: [IC Markets](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap45_2024_icmarkets_trades.json) (`ak6xh6flkb7l97xcvvb2mewd`) | [Pepperstone](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap45_2024_pepperstone_trades.json) (`q3ezdf18kfn87zsszl4vl19s`)
  - `cap50`: [IC Markets](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap50_2024_icmarkets_trades.json) (`w69lhqzz0cih89hysskxtg0w`) | [Pepperstone](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap50_2024_pepperstone_trades.json) (`nkaykcfm92ovlsp6b15if23m`)

Registry: **`N = 55` cumulative selection trials** (`+12` single-factor ablations; synthesis skipped to preserve DSR budget after `I3-B` was cleanly rejected) | `186` diagnostic runs (`+54` Gate 3 plateau + `+2` WF + `+4` ST `2024` broker runs) | **`0` OOS runs (`2025–2026` SEALED)**.

> **Breakthrough Milestone (`i3_a_hybrid_pct030_cap45`):**  
> Adding a hard ceiling to percentage SL scaling (**`sl_cap_mode = "pct_price_capped"`, `sl_cap_pct = 0.0030`, `max_sl_points = 45.0`**) while preserving **strict `min_rr = 3.0` uncapped HTF targets** achieved:
> - **ALL 5 CALENDAR YEARS POSITIVE (`2020–2024`):** `194` trades, **`PF 1.979` (`1×`)**, **`PF 1.638` (`2×`)**, **`+92.02R` (`+$46,008.24 USD`)**, `Max DD 4.95%`, `G7 PASS` (`44.2%` max year share).
> - **Gate 3 IS Plateau:** **`54 / 54` (`100.0%`) PASS** (`PF min = 1.698`, `max = 2.284`).
> - **`2024` WF CLEARED G1 (`PF 1.280 >= 1.25`, `3 / 4` quarters profitable, `+4.81R`, `DD 3.06%`)**, and **IC Markets `2024` real ticks (`37.3M` ticks)** printed **raw `PF 1.534` (`+$4,605.77 USD`, `DD 3.69%`)**, **`1× PF 1.391` (`+$3,675.02 USD`)**, **`2× PF 1.155`**, with **`36 / 36` (`100%`) Python bar-vs-tick trade match**!
> - **Remaining Single-Instrument Bottlenecks (why Locked OOS `2025–2026` remains SEALED until user sign-off):** (1) Low single-symbol frequency (`~39` trades/yr) leaves `27.2%` of `0.50%`-risk Prop MC paths unfinished at 500 days (`70.8%` pass / `2.0%` blowup / `2.8%` funded blowup) and keeps `DSR(N=55) = 0.827 < 0.95`; (2) Pepperstone `2024` (`n=34`, raw `PF 1.053`, `+$423.29 USD`, `1× PF 0.956`) trailed IC Markets due to small-sample spread differences on 1–3 trades (`1` `TP->SL` swing + `4` borderline 45-pt cap skips, count diff `10.5%`; `cap50` had `2.3%` count diff and raw `PF 1.333` IC / `1.034` Pep).

### 9.1 Controlled IS Ablations Relative to Iteration 2 Anchor (`2020–2023`, `N = 55`)

| Group | Variant | Trades | WR% | PF (`1×`) | PF (`2×`) | Total R | Sharpe | DD% | DSR (`N=55`) | Prop `0.50%` (Pass/Blow/Funded) | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **ANCHOR** | `I2 (pct030 + am0800 + pm1430)` | `161` | `31.7%` | `2.098` | `1.823` | `+85.97R` | `1.49` | `4.95%` | `0.819` | `79.1% / 1.6% / 2.5%` | Reference |
| I3-A | `pct024` (pure) | `99` | `30.3%` | `2.284` | `2.085` | `+61.28R` | `1.28` | `3.96%` | `0.653` | `56.9% / 0.9% / 0.8%` | Chokes `2020`/`2022` |
| I3-A | `pct026` (pure) | `120` | `30.8%` | `2.243` | `1.967` | `+70.02R` | `1.39` | `4.02%` | `0.747` | `66.5% / 1.0% / 1.2%` | Chokes `2022` (`5t`) |
| I3-A | `hybrid_pct030_cap50` | `161` | `31.7%` | `2.098` | `1.823` | `+85.97R` | `1.49` | `4.95%` | `0.819` | `79.1% / 1.6% / 2.5%` | Backup (caps `2024+` at `50` pts) |
| **I3-A** | **`hybrid_pct030_cap45`** | **`158`** | **`31.6%`** | **`2.136`** | **`1.833`** | **`+87.20R`** | **`1.51`** | **`4.95%`** | **`0.835`** | **`79.9% / 1.4% / 2.1%`** | **WINNER (all 4 yrs up/tied)** |
| I3-A | `min_sl_15` | `154` | `31.8%` | `2.111` | `1.812` | `+81.82R` | `1.45` | `4.46%` | `0.792` | `77.6% / 1.6% / 2.3%` | Lower Total R (`-4.15R`) |
| I3-B | `min_rr = 2.0` | `173` | `32.4%` | `1.452` | `1.319` | `+38.39R` | `0.90` | `6.35%` | `0.298` | `33.5% / 4.3% / 3.8%` | **REJECTED (`-47.58R`)** |
| I3-B | `min_rr = 2.5` | `167` | `33.5%` | `1.805` | `1.612` | `+65.78R` | `1.34` | `5.52%` | `0.692` | `65.1% / 1.8% / 2.6%` | **REJECTED (`-20.19R`)** |
| I3-B | `tp_cap = 3.0` | `161` | `33.5%` | `1.708` | `1.528` | `+55.27R` | `1.23` | `4.95%` | `0.583` | `53.1% / 1.9% / 2.6%` | **REJECTED (`-30.70R`)** |
| I3-B | `tp_cap = 3.5` | `161` | `32.9%` | `1.876` | `1.661` | `+68.44R` | `1.38` | `4.91%` | `0.725` | `67.8% / 1.7% / 2.4%` | **REJECTED (`-17.53R`)** |
| I3-B | `min_rr 2.0/2.5 + tp_cap 2.0–3.0` | `167–173` | `34.1–37.0%` | `1.324–1.670` | `1.156–1.519` | `+27.42R` to `+54.73R` | `0.76–1.23` | `5.35–5.49%` | `0.213–0.582` | `17.9–52.9%` pass | **ALL REJECTED** |

* **Key Structural Proof (`I3-B`):** NY AMDX alpha is overwhelmingly driven by **right-tail positive skew (`4.0R+` HTF liquidity expansions)**. Lowering `min_rr` added only `6–12` trades over 4 years while forfeiting `-20R` to `-58R` of trend expansion. Keep Rule 3 strictly at **`min_rr = 3.0`, uncapped opposing HTF target**.

### 9.2 Five-Year Trajectory (`2020–2024`) & Multi-Broker `2024` Parity

| Split / Engine (`i3_a_hybrid_pct030_cap45`) | Trades | WR | PF (`1×`) | PF (`2×`) | Total R / Net USD | Max DD | DSR (`N=55`) | Prop `0.50%` (Pass/Blow/Funded) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IS `2020–2023` (PY)** | `158` | `31.6%` | **`2.136`** | **`1.833`** | `+87.20R` (`+$43,602 USD`) | `4.95%` | `0.835` | `79.9% / 1.4% / 2.1%` |
| **WF `2024` (PY)** | `36` | `19.4%` | **`1.280`** | `0.763` | `+4.81R` (`+$2,407 USD`) | `3.06%` | `0.025` | `14.5% / 9.2% / 3.8%` (`3/4` Qs profitable) |
| **IS+WF `2020–2024` (PY)** | `194` | `29.4%` | **`1.979`** | **`1.638`** | `+92.02R` (`+$46,008 USD`) | `4.95%` | `0.827` | `70.8% / 2.0% / 2.8%` (`5/5` yrs positive) |
| **ST IC Markets `2024` (Raw / `1×`)** | `38` | `23.7%` | **`1.534 / 1.391`** | **`1.155`** | `+$4,606 / +$3,675 USD` | `3.69%` | — | `36 / 36` (`100%`) bar-vs-tick matched |
| **ST Pepperstone `2024` (Raw / `1×`)** | `34` | `17.6%` | `1.053 / 0.956` | `0.796` | `+$423 / -$383 USD` | `5.19%` | — | `32 / 38` matched vs IC (`1` TP->SL swing) |

* **Next Natural Lever:** Single-instrument NAS100 now has a rock-solid `~2.0` PF, `100%` plateau, `5/5` positive years, and `2.0%` blowup — the sole mathematical bottleneck is **`~39` trades/yr**. Running the **exact same `NY AMDX Strategy v6` engine across 2–3 liquid NY-session instruments** (e.g., `US500`, `US30`, `XAUUSD`, `EURUSD`) on `2020–2024` (keeping `2025–2026` Locked OOS sealed) can test cross-market universality while lifting portfolio frequency to `80–120` trades/yr, DSR `>= 0.95`, and Prop MC pass rate `>= 90%`!

---

## 10. Iteration 4 — Cross-Asset IS Screen & 5-Year Multi-Broker Real-Tick Audit (`2020–2024`)

Script: [run_iteration4_audit.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_iteration4_audit.py) | Metadata updates: [NY AMDX Strategy v7](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/strategies/ny_amdx_strategy/metadata.json) (`nykh2x96ohuwacqpfzqlbh7u`), [NY AMDX Signals v6](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/signals-filters/ny_amdx_signals/metadata.json) (`roxceettu6ycr4npbhov5rvc`)  
Reports & Tear Sheets (`2020–2024` Real Ticks, `1×` Commission + Slippage Overlay):
- IC Markets 5-Year Real Ticks: [iteration_4_nas100_ic_markets_5yr_real_ticks_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_4_nas100_ic_markets_5yr_real_ticks_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_4_nas100_ic_markets_5yr_real_ticks_2020_2024.html)
- Pepperstone 5-Year Real Ticks: [iteration_4_nas100_pepperstone_5yr_real_ticks_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_4_nas100_pepperstone_5yr_real_ticks_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_4_nas100_pepperstone_5yr_real_ticks_2020_2024.html)
- Raw JSON Summary: [iteration4_multi_asset_and_broker_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration4_multi_asset_and_broker_audit.json)
- 5-Year Real-Tick Trade Exports (`2020–2023` + `2024`):
  - IC Markets: [2020](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2020_icmarkets_trades.json) (`mrfysv599ffpfsz1n8m1e7pk`) | [2021](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2021_icmarkets_trades.json) (`dzovxyusd5ukrl3j2zzqtrbi`) | [2022](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2022_icmarkets_trades.json) (`xf1jle11cl0tlwvaeqo40z6k`) | [2023](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2023_icmarkets_trades.json) (`cm4dgjj2saxhnt6ykwvdejn2`) | [2024](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap45_2024_icmarkets_trades.json) (`ak6xh6flkb7l97xcvvb2mewd`)
  - Pepperstone: [2020](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2020_pepperstone_trades.json) (`w1x5keb4eg44xvv9m77hfht5`) | [2021](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2021_pepperstone_trades.json) (`oadvwetrcytgyokrux94tldd`) | [2022](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2022_pepperstone_trades.json) (`n6zmymcppsh8wuik2rvo0f5b`) | [2023](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i4_cap45_2023_pepperstone_trades.json) (`uccyqttvnnvf3ck5j8gq726d`) | [2024](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/st_i3_cap45_2024_pepperstone_trades.json) (`q3ezdf18kfn87zsszl4vl19s`)

Registry: **`N = 63` cumulative selection trials** (`+8` cross-asset IS screens across `4` instruments × `2` scaling laws) | `188` diagnostic runs (`+2` five-year multi-broker real-tick audits) | **`0` OOS runs (`2025–2026` STILL 100% SEALED)**.

> **Two-Part Empirical Discovery:**
> 1. **Cross-Asset Universality Falsified (`0 / 4` Candidates Passed IS):** Across `36` full-year IC Markets real-tick backtests (`2020–2023`, `~800M` ticks, USD account currency) covering both price-proportional (`0.30%`) and ADR-matched (`0.20 × ADR`) scaling, **`S&P 500`, `Dow Jones 30`, `Gold`, and `EURUSD` ALL failed IS** — proving the frozen NY AMDX edge is specifically a **high-beta `Nasdaq 100` (`NQ`) NY cash-session expansion microstructure edge**. Forcing weaker assets into a portfolio would dilute and degrade capital.
> 2. **5-Year Multi-Broker Real-Tick Edge Decisively Confirmed (`10 / 10` Broker-Years Raw Positive, Gate 6 PASS):** Testing the frozen Iteration 3 winner (`cap45`) across **ALL FIVE YEARS (`2020–2024`, `~350M` ticks)** on **two independent brokers** eliminated single-year `2024` sample variance (`n=34`):
>    - **IC Markets `5Y`:** `197` trades, raw **`PF 1.931` (`+$40,529.25 USD`)**, **`1× PF 1.738` (`+$35,243.65 USD`, `5 / 5` years positive even after `1×` overlay!)**, **`2× PF 1.413` (`+$23,544.10 USD`, G5 PASS)**, `Max DD 4.81%`.
>    - **Pepperstone `5Y`:** `191` trades, raw **`PF 1.781` (`+$34,471.24 USD`, `5 / 5` years raw positive!)**, **`1× PF 1.609` (`+$29,364.94 USD`, `4 / 5` years positive)**, **`2× PF 1.315` (`+$18,053.65 USD`, G5 PASS)**, `Max DD 5.34%`.
>    - **Gate 6 (`5Y 1×`):** **PASS** (`3.0%` trade diff `<= 10%`; both brokers `>= 1.30` PF after `1×` commission + slippage!). **5-Year Bar-vs-Tick match (`PY` vs `ST IC`):** `190 / 193` (`98.4%`), `mean ΔR = -0.052R`, only `4` `PY:TP -> ST:BE_STOP` whipsaws across 5 years.

### 10.1 Cross-Asset IS Real-Tick Screen (`2020–2023`, IC Markets, `$100,000 USD` Account, `0.50%` Risk)

| Instrument | Scaling Law | Trades | EOD% | 2020 (USD) | 2021 (USD) | 2022 (USD) | 2023 (USD) | IS Total (USD) | Pos Yrs | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`Nasdaq 100`** | **`0.30% / cap 45` (`~0.20×ADR`)** | **`159`** | **`11.3%`** | **`+$1,373`** | **`+$13,523`** | **`+$1,061`** | **`+$19,966`** | **`+$35,923.48`** | **`4 / 4`** | **BENCHMARK PASS (`5/5` w/ `2024`)** |
| `S&P 500` | `0.30% / cap 14` (price-prop) | `240` | `11.7%` | `-$462` | `-$2,649` | `-$951` | `-$2,007` | `-$6,068.95` | `0 / 4` | **FAIL** |
| `S&P 500` | `0.20% / cap 9` (`~0.20×ADR`) | `121` | `9.1%` | `-$2,182` | `-$5,338` | `-$504` | `-$5,517` | `-$13,541.43` | `0 / 4` | **FAIL** |
| `Dow Jones 30` | `0.30% / cap 105` (price-prop) | `281` | `12.8%` | `-$8,771` | `+$5,249` | `-$3,224` | `-$3,691` | `-$10,437.90` | `1 / 4` | **FAIL** |
| `Dow Jones 30` | `0.19% / cap 65` (`~0.20×ADR`) | `116` | `11.2%` | `-$2,112` | `+$5,476` | `+$572` | `-$3,406` | `+$530.20` | `2 / 4` | **FAIL (flat)** |
| `Gold` | `0.30% / cap 6.5` (price-prop) | `188` | `36.7%` | `-$2,090` | `+$2,478` | `-$2,163` | `-$942` | `-$2,717.30` | `1 / 4` | **FAIL** |
| `Gold` | `0.20% / cap 4.2` (`~0.20×ADR`) | `64` | `28.1%` | `-$524` | `-$4,848` | `-$3,420` | `+$2,327` | `-$6,465.25` | `1 / 4` | **FAIL** |
| `EURUSD` | `0.30% / cap 33p` (price-prop) | `423` | `45.4%` | `+$2,353` | `-$2,918` | `-$4,662` | `+$4,235` | `-$991.92` | `2 / 4` | **FAIL** |
| `EURUSD` | `0.13% / cap 14p` (`~0.20×ADR`) | `124` | `36.3%` | `-$7,555` | `+$1,122` | `+$299` | `-$2,442` | `-$8,575.69` | `2 / 4` | **FAIL** |

### 10.2 Five-Year Multi-Broker Real-Tick Verification (`Nasdaq 100`, `cap45`, `2020–2024`, `N = 63`)

| Year / Split | IC Markets Raw / `1×` (USD) | IC PF (`Raw / 1× / 2×`) | Pepperstone Raw / `1×` (USD) | Pep PF (`Raw / 1× / 2×`) | Trades (`IC / Pep`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`2020`** | `+$1,373` / `+$327` | `1.224 / 1.046 / 0.775` | `+$3,134` / `+$2,068` | `1.527 / 1.300 / 0.960` | `29 / 30` |
| **`2021`** | `+$13,523` / `+$11,999` | `2.018 / 1.831 / 1.509` | `+$9,402` / `+$7,886` | `1.629 / 1.488 / 1.243` | `58 / 59` |
| **`2022`** | `+$1,061` / `+$724` | `1.259 / 1.164 / 0.990` | `+$1,925` / `+$1,636` | `1.616 / 1.483 / 1.243` | `14 / 12` |
| **`2023`** | `+$19,966` / `+$18,520` | `2.754 / 2.491 / 2.043` | `+$19,587` / `+$18,158` | `2.623 / 2.390 / 1.984` | `58 / 56` |
| **`2024` (WF)** | `+$4,606` / `+$3,675` | `1.534 / 1.391 / 1.155` | `+$423` / `-$383` | `1.053 / 0.956 / 0.796` | `38 / 34` |
| **IS `2020–2023`** | **`+$35,923` / `+$31,569`** | **`2.029 / 1.823 / 1.475`** | **`+$34,048` / `+$29,748`** | **`1.943 / 1.753 / 1.429`** | `159 / 157` |
| **5Y `2020–2024`** | **`+$40,529` / `+$35,244`** | **`1.931 / 1.738 / 1.413`** | **`+$34,471` / `+$29,365`** | **`1.781 / 1.609 / 1.315`** | **`197 / 191` (`3.0%` diff)** |

### 10.3 Prop Monte Carlo Sizing Reality (`10,000` Paths, `2020–2024` Empirical `1×` Trades) & Honest Tradeoffs

| Source (`1×` Cost Overlay) | Horizon | `0.50%` Risk (`Pass / Blow / FundedBlow / MedDays`) | `0.65%` Risk (`Pass / Blow / FundedBlow / MedDays`) | `1.00%` Risk (`Pass / Blow / FundedBlow`) |
| :--- | :---: | :---: | :---: | :---: |
| **IC Markets `5Y 1×` Real Ticks** | `500d` (Spec) | `54.3% / 2.5% / 1.5% / 323d` | `68.7% / 7.0% / 6.5% / 277d` | `74.3% / 21.0% / 22.9%` |
| **IC Markets `5Y 1×` Real Ticks** | **`1000d` (No-Limit)** | **`89.3% / 3.8% / 1.5% / 433d` (G4 PASS)** | **`89.2% / 8.9% / 6.0% / 329d` (G4 PASS)** | `78.0% / 21.9% / 23.0%` |
| **Pepperstone `5Y 1×` Real Ticks** | `1000d` (No-Limit) | `82.3% / 6.0% / 1.7% / 477d` | `82.7% / 13.2% / 7.2% / 361d` | `71.8% / 28.1% / 25.7%` |
| **Python `5Y 1×` Bars (w/ intrabar MAE)** | **`1000d` (No-Limit)** | **`95.6% / 2.7% / 2.7% / 356d` (G4 PASS)** | `74.4% / 25.4% / 17.2% / 250d` *(MAE DD risk!)* | `50.1% / 49.9% / 49.1%` |

* **Critical Sizing Caveat (`0.50%` vs `0.65%+`):** Because `get_session_trades` does not emit intrabar tick MAE, StrategyTune MC slightly understates intraday `-4%` daily-DD breaches at `>= 0.65%` risk compared to Python's intrabar-MAE simulator (`25.4%` blowup at `0.65%` vs `2.7%` at `0.50%`). **`0.50%` fixed risk** is therefore the only universally safe sizing tier (`1.5%–2.7%` funded trailing blowup across all three feeds!).
* **Honest Residual Gaps Before Unlocking Locked OOS (`2025–2026`):**
  * **Passes:** **G1 (`1× PF 1.738` IC / `1.609` Pep / `1.979` PY)**, **G3 (`54/54 = 100%` IS plateau)**, **G5 (`2× PF 1.413` IC / `1.315` Pep / `1.638` PY)**, **G6 (`5Y` multi-broker parity `3.0%` diff, both `> 1.60` `1×` PF)**, and **unlimited-time G4 at `0.50%` risk (`89.3%` IC / `95.6%` PY pass, `1.5%–2.7%` funded blowup)**.
  * **Honest Constraints:** Low frequency (`~39` trades/yr → slow `~356–433` trading-day median P1+P2 pass time; fails 500-day G4 due to unfinished timeouts, not blowups), `DSR(N=63)` sits at `0.810` (PY) / `0.581` (IC `1×`) / `0.414` (Pep `1×`) `< 0.95` solely from finite sample size `n=197` against `N=63` selection trials, and `2023` contributes `52.5%` (IC `1×`) / `44.2%` (PY) of 5-year profit. **Locked OOS (`2025–2026`) remains 100% SEALED awaiting explicit user sign-off.**

---

## 11. Adversarial Red-Team Audit & Iteration 5 — Engine Hardening + Scale-Invariant `Daily ATR(14)` Kill/Keep Test (`2020–2024`)

Script: [run_iteration5_kill_keep.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_iteration5_kill_keep.py) | Tests: [test_iteration5_hardening.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_iteration5_hardening.py) (`54 / 54` pytest passing)  
StrategyTune Cloud Sync: **`NY AMDX Strategy` v8** (`nykh2x96ohuwacqpfzqlbh7u`, `valid: true`, `historyBars: 1200`)  
Reports & Tear Sheets (`2020–2024` Real Ticks, `i5_d1atr_015`, `1×` Commission + Slippage Overlay, Conservative MAE & Empirical DSR):
- IC Markets 5-Year Real Ticks: [iteration_5_nas100_dailyatr015_ic_markets_5yr_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_5_nas100_dailyatr015_ic_markets_5yr_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_5_nas100_dailyatr015_ic_markets_5yr_2020_2024.html)
- Pepperstone 5-Year Real Ticks: [iteration_5_nas100_dailyatr015_pepperstone_5yr_2020_2024.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_5_nas100_dailyatr015_pepperstone_5yr_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration_5_nas100_dailyatr015_pepperstone_5yr_2020_2024.html)
- Raw JSON: [iteration5_python_is_screen.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration5_python_is_screen.json) | [iteration5_real_tick_kill_keep_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/iteration5_real_tick_kill_keep_audit.json)

Registry: **`N = 70` cumulative selection trials** (`+5` scale-invariant NAS100 IS configs + `+2` scale-invariant S&P 500 kill-test configs; `empirical_trial_sr_std = 0.03453`) | `190` diagnostic runs (`+2` five-year v8 real-tick audits) | **`0` OOS runs (`2025–2026` STILL 100% SEALED)**.

### 11.1 Verified Engine & Metric Fixes Applied Before Testing (From Dual Red-Team Audit)
1. **Unclamped Stop-Bar MAE Bug Fixed (`simulator.py`):** Clamped exit-bar `mae_pts` to actual stop fill (plus gap-through open fills), eliminating phantom `6.509R` CPI stop-bar MAE and re-sizing `units` off actual filled SL distance.
2. **Opposite Zero-MAE Blind Spot Fixed (`prop_simulator.py`):** Added conservative missing-MAE floor (`max(1.0R, |realized_r|)` on SL losses, `0.5R` on non-SL trades) when external feeds omit tick MAE, plus explicit `compute_inactivity_stats` (30-day inactivity breach probability).
3. **Retroactive Holiday Lookahead vs Overnight Holds Fixed (`sessions.py`, `simulator.py`, `index.ts`):** Added verified 2020–2026 CME US early-close holiday calendar (`12:45 NY` causal flatten) and removed retroactive `prev_bar.close` rollover flattening in `simulator.py` (now flattens causally at next bar `open`).
4. **`:45` H1/H4 Candle-Close Staleness & Warmup Fixed (`htf.py`, `index.ts`, `metadata.json`):** Added `htf_close_timing = "bar_close"` committing H1/H4 candles immediately on `:45` bar close without double-commit, and raised StrategyTune `historyBars` from `400 → 1200`.
5. **Empirical DSR & Multi-Year G2/G7 Enforcement (`registry.py`, `metrics.py`, `tearsheet.py`):** Added `ExperimentRegistry.empirical_trial_sr_std()` (`0.03453` vs optimistic white-noise `0.0277`) and stopped suppressing G2/G7 on multi-year StrategyTune runs.
6. **100% Scale-Invariant `Daily ATR(14)` Normalization (`sessions.py`, `ny_amdx.py`, `index.ts`):** Replaced static `maxSlPoints = 45.0` (which rots above `NQ = 15,000`) and all static point floors/buffers with causal completed-QT-day `Daily ATR(14)` multipliers (`slCapMode = "atr_d1"`, `scaleMode = "daily_atr"`).

### 11.2 Pre-Registered Scale-Invariant `S&P 500` Kill/Keep Test (`2020–2023` IS Real Ticks, Zero Per-Asset Constants)

| Config (`v8`, `scaleMode="daily_atr"`, `bar_close`, `earlyCloseEod=true`) | Asset | Trades | 2020 (USD) | 2021 (USD) | 2022 (USD) | 2023 (USD) | IS Total (USD) | Pos Yrs | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`i5_d1atr_015` (`0.15 × D1 ATR`)** | **`Nasdaq 100`** | **`147`** | **`+$2,735`** | **`+$7,290`** | **`+$10,209`** | **`+$13,069`** | **`+$33,302.71`** | **`4 / 4`** | **NAS100 PASS (all 4 regimes uniform)** |
| `i5_sp500_d1atr_015` (`0.15 × D1 ATR`) | `S&P 500` | `156` | `+$3,409` | `-$3,272` | `+$1,421` | `-$6,424` | `-$4,866.06` | `2 / 4` | **KILL FAIL** *(only vol years `20/22` pos)* |
| `i5_sp500_d1atr_020` (`0.20 × D1 ATR`) | `S&P 500` | `285` | `-$3,553` | `-$5,404` | `-$4,333` | `-$6,467` | `-$19,756.94` | `0 / 4` | **KILL FAIL** |

* **Kill/Keep Verdict on Cross-Index Transferability:** **KILL CONFIRMED.** Even after fixing all 5 engine bugs and removing every static point constant, `S&P 500` failed across all 4 scalings tested (`pct 0.30%`, `adr 0.20%`, `d1atr 0.15`, `d1atr 0.20`), and unmodified `v1.0` base rules under `Daily ATR(14)` (`DIAG_v1_base_d1atr020_IS`) printed `PF 0.967 (-27.55R, 523t)`.

### 11.3 Hardened 5-Year Real-Tick Audit of Scale-Invariant `i5_d1atr_015` on `Nasdaq 100` (`2020–2024`, `N = 70`)

| Metric (`$100,000 USD`, `0.50%` Risk, Conservative MAE) | IC Markets (`v8` Real Ticks) | Pepperstone (`v8` Real Ticks) | Comparison vs Old `cap45` |
| :--- | :---: | :---: | :--- |
| **Trades (`5Y`) & Multi-Broker Parity (G6)** | `172` (`1.2%` diff — **G6 PASS**) | `170` (`161/167` PY-vs-IC match) | Tighter parity (`1.2%` vs `3.0%`), zero `45 pt` cap decay! |
| **Raw / `1×` / `2×` PF** | **`2.041 / 1.841 / 1.501`** (G1 & G5 PASS) | **`1.862 / 1.682 / 1.374`** (G1 & G5 PASS) | **Higher PF on BOTH brokers across all cost tiers!** |
| **Raw / `1×` / `2×` Net PnL (USD)** | `+$38,898` / `+$34,443` / `+$24,489` | `+$33,368` / `+$28,883` / `+$18,867` | `2022` bear market jumped **10×** (`+$1k → +$10.2k` IC)! |
| **Per-Year `1×` Net PnL (`20/21/22/23/24`)** | `+$1.5k / +$6.3k / +$9.6k / +$12.0k / +$5.0k` (**`5/5` pos**) | `+$1.7k / +$6.6k / +$8.0k / +$13.1k / -$0.6k` (`4/5` pos) | `2024` WF beat `cap45` on IC (`+$5,024` vs `+$3,675`) with **zero `2024` peeking** |
| **Max Year Profit Share (G7 `<= 60%`)** | **`34.9%` (G7 PASS)** | **`45.4%` (G7 PASS)** | Solved `2023` concentration on BOTH brokers (`61.9% → 45.4%` Pep)! |
| **Empirical DSR (`N = 70`, `emp_std = 0.03453`)** | **`0.303` (G2 FAIL)** *(null: `0.579`)* | **`0.175` (G2 FAIL)** *(null: `0.406`)* | Still fails strict G2 due to low frequency (`~34t/yr`) vs `N = 70` |
| **Prop MC `0.50%` (`500d` / `1000d` No-Limit)** | `53.3% / 89.7%` pass (`3.5%` blow, `1.2%` fBlow) | `42.9% / 81.9%` pass (`5.5%` blow, `1.5%` fBlow) | Fails `500d` G4; **30-day inactivity breach = `62.9%–64.0%`** (`max 42–71d`) |
| **Fragility (`1×` Excl Top 10 / Excl `2023`)** | `+$8,319` (`PF 1.203`) / `+$22,407` (`PF 1.671`) | `+$2,155` (`PF 1.051`) / `+$15,744` (`PF 1.461`) | Still survives ex-2023 strongly (`PF 1.46–1.67`), unlike `cap45` |

* **Honest Bottom Line:** Replacing `cap45` with **`i5_d1atr_015`** fixed **every single structural/code defect** (zero static-point decay at `NQ 25k+`, `10×` stronger `2022` bear-market profit, G7 PASS on both brokers, higher `1×` & `2×` PF on both brokers, `1.2%` broker diff), **BUT** the pre-registered `S&P 500` cross-index test **FAILED (`-$4.9k` / `-$19.8k`)**, empirical **`DSR(N=70)` remains `0.175–0.303`**, and `~34` trades/yr still causes **`63%–64%` 30-day inactivity breach odds** on strict prop firms. **Locked OOS (`2025–2026`) remains 100% SEALED awaiting user decision.**

---

## 12. Iteration 6 — `QT-Dual v2` Stage 1 Python IS Pre-Screen & Rule 0 Falsification (`2020–2023`, `NQ + ES`)

Design Spec: [2026-12-23-qt-dual-v2-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2026-12-23-qt-dual-v2-design.md) | Plan: [2026-12-23-qt-dual-v2.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/plans/2026-12-23-qt-dual-v2.md)  
Runner: [run_qt_dual_v2.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_qt_dual_v2.py) | Results JSON: [qt_dual_v2_stage1_py_is.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_dual_v2_stage1_py_is.json)  
Dedicated v2 Registry: [experiment_registry_v2.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry_v2.jsonl) (`N_v2 = 17` selection trials: `8` Sleeve A + `9` Sleeve B, `empirical_trial_sr_std = 0.02814`, **`0` OOS runs**; `2024` WF untouched; v1 archive `experiment_registry.jsonl` 100% unmodified at `N = 70`, `OOS = 0`).

### 12.1 Architecture & Data Built (Tasks 1–6, `84 / 84` Pytest Passing)
* **Local `S&P 500` Staging:** Staged `117,587` lossless IC Markets `S&P 500` M15 bars (`2019-12-31..2024-12-31`, strictly `< 2025-01-01`, `0.0` median diff vs IC Markets parity fixture; empirical IC Markets `S&P 500` spread `NY p50 = 0.2, p90 = 0.5; London p50 = 0.5`).
* **Two Pure Price-Action, 100% Scale-Invariant (`Daily ATR(14)`) Sleeves:**
  * **Sleeve A (`QT-Q1X`):** NY Cash-Open Q1 box breakout (`09:30–10:00` or `09:30–09:45`), 1-shot directional breakout consumption, `time_eod` (`15:45 NY` / `13:45` FOMC / `12:45` early-close) or fixed RR (`1.5R`/`2.0R`), verified exact `5.0×` scale invariance and `18:00 NY` QT-day rollover fix (`c9343dd`).
  * **Sleeve B (`QT-TDO-MR`):** Session-sweep 1-bar / 2-bar CISD reclaim with 1-shot level consumption and strict `tdo_or_rr` targeting (`1.5R–2.5R`, unconsumed opposing levels only, zero fixed fallback).
* **Portfolio & Concurrent MAE Risk Engine:** Causal post-hoc `PortfolioSimulator` (`0.25%/leg`, `1.0%` max open risk cap, `2.0%` daily breaker, deterministic priority) + overlapping-interval MAE clustering in `PropSimulator` + `±5m` news-window audit (`0` violations across all `68` Stage 1 runs!).

### 12.2 Pre-Registered Stage 1 Python IS Leaderboard (`2020–2023` Strictly `< 2024-01-01`, Equal-Risk `0.25%/leg`)

#### Sleeve A — `QT-Q1X` (`8 / 9` Trials, Rule 0: **FAIL** across `NQ + ES`)

| Config | NQ `1×` PF | NQ `2×` PF | NQ Tr | NQ PosY | ES `1×` PF | ES `2×` PF | ES Tr | ES PosY | Comb SR | Comb `1×` PF | Comb R | Inact% | DSR (`emp`) | Rule 0 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `q1x_00_anchor` (`box2`, `opp`, `2R`) | `0.788` | `0.717` | `210` | `1/4` | `1.205` | `1.044` | `370` | `3/4` | `+0.234` | `1.053` | `+13.43R` | `0.1%` | `0.116` | **FAIL** |
| `q1x_01_box1` (`box_bars=1`) | `0.915` | `0.850` | `372` | `1/4` | `1.135` | `1.028` | `558` | `3/4` | `+0.273` | `1.048` | `+22.18R` | `0.0%` | `0.133` | **FAIL** |
| **`q1x_02_with_tdo` (`with_tdo`)** | `0.810` | `0.744` | `156` | `1/4` | **`1.404`** | **`1.196`** | **`283`** | **`4/4`** | **`+0.666`** | **`1.183`** | **`+33.55R`** | **`1.0%`** | `0.377` | **FAIL (ES PASS / NQ FAIL)** |
| `q1x_03_box_mid` (`sl_anchor=mid`) | `0.962` | `0.866` | `488` | `2/4` | `1.011` | `0.932` | `638` | `3/4` | `-0.062` | `0.990` | `-6.23R` | `0.0%` | `0.037` | **FAIL** |
| `q1x_04_rr15` (`1.5R`) | `0.855` | `0.787` | `210` | `1/4` | `1.151` | `1.017` | `370` | `3/4` | `+0.207` | `1.044` | `+11.04R` | `0.1%` | `0.107` | **FAIL** |
| `q1x_05_time_eod` (`time_eod`) | `0.724` | `0.650` | `210` | `1/4` | `1.173` | `1.023` | `370` | `3/4` | `+0.043` | `1.010` | `+2.60R` | `0.1%` | `0.057` | **FAIL** |
| `q1x_06_be1r` (`be_1r`) | `0.837` | `0.763` | `210` | `1/4` | `1.235` | `1.056` | `370` | `3/4` | `+0.382` | `1.090` | `+21.20R` | `0.1%` | `0.185` | **FAIL** |
| `q1x_07_synth1` (`box1+tdo+be1r`) | `0.974` | `0.904` | `283` | `2/4` | `1.144` | `1.015` | `425` | `4/4` | `+0.370` | `1.077` | `+24.62R` | `0.0%` | `0.179` | **FAIL** |

#### Sleeve B — `QT-TDO-MR` (`9 / 9` Trials, Rule 0: **FAIL** across `NQ + ES`)

| Config | NQ `1×` PF | NQ `2×` PF | NQ Tr | NQ PosY | ES `1×` PF | ES `2×` PF | ES Tr | ES PosY | Comb SR | Comb `1×` PF | Comb R | Inact% | DSR (`emp`) | Rule 0 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `tdomr_00_anchor` (`1b`, `1.5R`, `ny`) | `0.877` | `0.757` | `148` | `1/4` | `0.871` | `0.759` | `139` | `2/4` | `-0.550` | `0.874` | `-22.46R` | `7.1%` | `0.003` | **FAIL** |
| **`tdomr_01_reclaim2` (`2-bar CISD`)** | **`1.025`** | `0.909` | `250` | `2/4` | `0.978` | `0.879` | `225` | `2/4` | **`+0.013`** | **`1.003`** | **`+0.71R`** | `0.1%` | `0.051` | **FAIL** |
| `tdomr_02_disc_prem` (`disc/prem`) | `0.853` | `0.708` | `90` | `1/4` | `0.914` | `0.768` | `91` | `2/4` | `-0.397` | `0.884` | `-13.21R` | `38.6%` | `0.007` | **FAIL** |
| `tdomr_03_rr20` (`2.0R`) | `0.882` | `0.734` | `148` | `1/4` | `0.864` | `0.732` | `139` | `2/4` | `-0.530` | `0.873` | `-24.33R` | `7.1%` | `0.004` | **FAIL** |
| `tdomr_04_tdo_or_rr` (`tdo_or_rr`) | `0.828` | `0.796` | `114` | `1/4` | `1.025` | `0.892` | `111` | `2/4` | `-0.277` | `0.922` | `-11.95R` | `18.3%` | `0.014` | **FAIL** |
| `tdomr_05_london_ny` (`london+ny`) | `0.939` | `0.793` | `208` | `1/4` | `0.878` | `0.765` | `214` | `1/4` | `-0.466` | `0.908` | `-23.99R` | `0.9%` | `0.005` | **FAIL** |
| `tdomr_06_be1r` (`be_1r`) | `0.805` | `0.689` | `148` | `1/4` | `0.874` | `0.777` | `139` | `2/4` | `-0.668` | `0.838` | `-25.46R` | `7.1%` | `0.001` | **FAIL** |
| `tdomr_07_synth1` | `0.913` | `0.800` | `241` | `3/4` | `0.929` | `0.808` | `242` | `1/4` | `-0.392` | `0.921` | `-25.97R` | `0.3%` | `0.008` | **FAIL** |
| `tdomr_08_synth2` | `0.808` | `0.653` | `264` | `0/4` | `0.843` | `0.685` | `262` | `1/4` | `-0.957` | `0.826` | `-63.41R` | `0.1%` | `0.000` | **FAIL** |

### 12.3 Decision Gate Verdict & Key Scientific Discovery
* **Pre-Registered Rule 0 Decision Gate Honored:** **STOPPED before Task 7 (StrategyTune TS porting) and Task 8 (`2024` WF).** Neither sleeve cleared standalone cross-index `NQ + ES` IS simultaneously (`passing_sleeves = []`), saving StrategyTune cloud compute, keeping `2024` WF clean, and keeping **`2025–2026` Locked OOS 100% SEALED (`OOS = 0`)**.
* **Clean Falsification of Sleeve B (`QT-TDO-MR`):** Unfiltered M15 session-sweep CISD mean reversion has zero net edge after real CFD costs on both `NQ` and `ES` (`best Comb 1× PF 1.003`, `2× PF 0.895`).
* **Mirror-Image Structural Discovery on `ES` vs `NQ`:**
  * **`QT-Q1X` (`q1x_02_with_tdo`)** cleared **ALL 5 Rule 0 criteria standalone on `S&P 500`** (`1× PF 1.404`, `2× PF 1.196`, `283` trades = `71/yr`, **`4 / 4` positive years `2020–2023`**: `+$1,633 / +$1,566 / +$4,075 / +$4,340`, `0` news violations, `<= 1%` inactivity) while failing on `Nasdaq 100` (`1× PF 0.810`, `156` trades — where `444` boxes skipped out-of-range vs `285` on `ES` because `NQ`'s cash-open 30m range consumes a structurally larger fraction of its `Daily ATR(14)`).
  * Conversely, hardened **`v1 NY AMDX` (`i5_d1atr_015`)** was strong standalone on **`Nasdaq 100`** (`5Y` IC Markets `1× PF 1.841`, `2× PF 1.501`, `5/5` pos yrs) while failing on `S&P 500`.
  * Awaiting explicit user decision on whether to (a) test `q1x_02_with_tdo` on `S&P 500` in StrategyTune (and/or investigate an **asset-specialized uncorrelated dual-sleeve** `ES QT-Q1X + NQ NY-AMDX` vs a **fresh cross-index mechanism**), or (b) pivot to a new structural family (e.g., H1/D1 swing trend, volatility-regime breakout, or cross-session London→NY momentum).

---

## 13. Iteration 7 — `QT-Specialist v2.1`: `ES QT-Q1X v1 + NQ NY-AMDX v8` Multi-Broker Real-Tick Audit (`2020–2024`)

Design Spec: [2026-12-23-qt-specialist-v2-1-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2026-12-23-qt-specialist-v2-1-design.md) | Plan: [2026-12-23-qt-specialist-v2-1.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/plans/2026-12-23-qt-specialist-v2-1.md)  
StrategyTune Script (`ES`): `QT-Q1X Strategy v1` (`script_id: j570j8lb6vgxvxn7lv8cosvw`, `valid: true`, `historyBars: 1200`, `USD`, `baseRiskPct=0.50`) — [index.ts](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/strategies/qt_q1x_strategy/index.ts) | [metadata.json](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/strategies/qt_q1x_strategy/metadata.json)  
Runner: [run_qt_specialist_v2_1.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_qt_specialist_v2_1.py) | JSONs: [qt_specialist_v2_1_is_gate.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_is_gate.json) & [qt_specialist_v2_1_5yr_multi_broker_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_5yr_multi_broker_audit.json)  
Tear Sheets: IC Markets ([MD](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_ic_markets_5yr_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_ic_markets_5yr_2020_2024.html)) & Pepperstone ([MD](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_pepperstone_5yr_2020_2024.md) | [HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_pepperstone_5yr_2020_2024.html))  
Registries: [experiment_registry_v2.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry_v2.jsonl) (`N_v2 = 17` selection unchanged, `7` diagnostic, **`0` OOS**) | [experiment_registry.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry.jsonl) (`N_v1 = 70` selection, `190` diagnostic, **`0` OOS**, SHA-256 unchanged).

### 13.1 `2023` `S&P 500` Parity, `2020–2023` IC Markets IS Gate & G3 `100%` Plateaus (`USD`, `$100,000` Start)
* **`2023` IC Markets `S&P 500` Parity (`2023-01-01..2023-12-30`, [test_qt_q1x_parity.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_qt_q1x_parity.py)):**
  * StrategyTune raw `61` trades (`32W/29L`, `52.46%` WR, `PF 1.721`, `+$9,170.72 USD`, tick MTM DD `3.57%`) vs Python `1×` (`59` trades, `31W/28L`, `52.54%` WR, `PF 1.717`, `+$8,680.09 USD`, DD `2.89%` peak-relative / `3.08%` of `$100k` start): **`3.39%`** trade-count diff (`<= 10%`), **`100.00%`** (`59/59`) PY match / **`96.72%`** (`59/61`) ST match within `<= 15m` (`max ts diff = 43.3s`), **`0.000` pts avg / `0.005` pts max** SL diff, `0` overnight holds, `0` late/early-close exits, and `0` `±5m` news violations (the 2 unmatched ST trades were pure `Daily ATR(14)` warmup/live-spread boundary differences on `maxSlAtr = 0.30`).
* **Standalone `ES QT-Q1X v1` IC Markets IS (`2020–2023`, `2020` ends `12-30` per 365d cap):** `286` trades (`50.70%` raw / `50.35%` `1×` WR), raw `PF 1.411` (`+$23,795.03 USD`), `1×` overlay `PF 1.316` (`+$19,063.09 USD`, `+38.23R`, `SR 0.993`, `DD 3.70%`, `3/4` pos yrs: `-$341.71` / `+$2,900.48` / `+$8,394.42` / `+$8,109.89`), `2×` stress `PF 1.139` (`+$9,129.55 USD`), **`0` `±5m` news violations**, `0` overnight/late exits — **IS Standalone PASS**.
* **Gate 3 `±20%` IS Plateaus (`93,918` `S&P 500` M15 bars `< 2024-01-01`, `1×` costs, `PF >= 1.15`):**
  * **27-cell Box/SL grid** (`min_box_atr` `{0.048, 0.060, 0.072}` × `max_box_atr` `{0.28, 0.35, 0.42}` × `max_sl_atr` `{0.24, 0.30, 0.36}`): **`27 / 27 (100.0%)` PASS** (`15 / 15` distinct trade-count/PF regimes all passing, **`min PF = 1.227`**, `median = 1.256`, `max = 1.404`); **`NQ v8` IS ref** `54 / 54 (100.0%)`.
  * **3-point continuous RR check** (`target_rr_override` `{1.6, 2.0, 2.4}`, `283` trades each): **`3 / 3 (100.0%)` PASS** (`PF 1.339 / 1.404 / 1.347`, `+$19,490.48 / +$23,227.65 / +$20,265.66 USD`).
* **Combined IS Portfolio Gate (`ES QT-Q1X v1 + NQ NY-AMDX v8`, IC Markets `2020–2023`, frozen `0.50%/leg`, `1.50%` max open, `2.0%` daily breaker):**
  * `433` admitted (`0` dropped, `16` concurrent multi-leg clusters), `1× PF 1.508` (`+$48,629.66 USD`, `+97.26R`, `SR 1.568`, `DD 5.31%`, `4/4` pos yrs, `corr = -0.063`), `2× PF 1.277`, `30d` inactivity `0.35%` (max gap `27d`, `0` gaps `>= 30d`), `500d` Prop MC **`87.1%` pass / `3.4%` blow / `7.5%` fBlow** (**G4 PASS**), `1000d` **`95.9%` pass** (**G4 PASS**), `DSR_emp(N_v2=17) = 0.9597` vs pooled `DSR_emp(N=87) = 0.4719` (`all_is_gates_pass = true`).

### 13.2 Single-Shot `2024` Walk-Forward (`IC Markets` vs `Pepperstone`, `0.50%/leg`, `USD`)

Executed strictly single-shot on frozen `QT-Q1X Strategy v1` (`q1x_02_with_tdo`) + `NQ NY-AMDX v8` with zero parameter changes after viewing `2024` (`2024` leap year ends `12-30` per 365d StrategyTune cap).

| Broker | Leg / Portfolio | Trades | WR (Raw / `1×`) | PF Raw | PF `1×` | PF `2×` | Net Raw (`USD`) | Net `1×` (`USD`) | Net `2×` (`USD`) | Total R (`1×`) | SR (`1×`) | Max DD (`1×`) | `±5m` News |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IC Markets** | `ES QT-Q1X v1` | `71` | `39.4% / 39.4%` | `0.987` | `0.925` | `0.807` | `-$241.83` | `-$1,467.75` | `-$4,091.71` | `-2.95R` | `-0.283` | `7.24%` | **`0`** |
| **IC Markets** | `NQ NY-AMDX v8` | `25` | `24.0% / 24.0%` | `2.047` | `1.864` | `1.558` | `+$5,595.26` | `+$5,024.21` | `+$3,801.96` | `+10.09R` | `+1.029` | `3.20%` | `1` |
| **IC Markets** | **Combined (`0.50%/leg`)** | **`96`** | `35.4% / 35.4%` | **`1.222`** | **`1.140`** | **`0.990`** | **`+$5,366.88`** | **`+$3,566.48`** | **`-$287.12`** | **`+7.13R`** | **`+0.496`** | **`7.14%`** | `ES=0, NQ=1` |
| **Pepperstone** | `ES QT-Q1X v1` | `74` | `39.2% / 36.5%` | `0.954` | `0.895` | `0.783` | `-$920.38` | `-$2,169.85` | `-$4,850.00` | `-4.34R` | `-0.411` | `7.65%` | **`0`** |
| **Pepperstone** | `NQ NY-AMDX v8` | `22` | `13.6% / 13.6%` | `0.975` | `0.907` | `0.784` | `-$156.16` | `-$625.61` | `-$1,647.46` | `-1.23R` | `-0.152` | `3.51%` | `1` |
| **Pepperstone** | **Combined (`0.50%/leg`)** | **`96`** | `33.3% / 31.3%` | **`0.959`** | **`0.898`** | **`0.784`** | **`-$1,064.39`** | **`-$2,786.31`** | **`-$6,494.86`** | **`-5.57R`** | **`-0.417`** | **`10.13%`** | `ES=0, NQ=1` |

### 13.3 5-Year (`2020–2024`) Multi-Broker Real-Tick Portfolio, G1–G7, Dual DSR & Prop MC (`USD`)

| Broker | Leg / Portfolio | Trades (Drop) | WR (Raw / `1×`) | PF Raw | PF `1×` | PF `2×` | Net Raw (`USD`) | Net `1×` (`USD`) | Net `2×` (`USD`) | Total R (`1×`) | SR (`1×`) | DD (`1× / 2×`) | Pos Yrs (`1×`) | `±5m` News |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IC Markets** | `ES QT-Q1X v1` | `357` | `48.5% / 48.2%` | `1.307` | `1.220` | `1.058` | `+$23,553.20` | `+$17,595.34` | `+$5,037.84` | `+35.27R` | `0.721` | `6.08% / 8.38%` | `3 / 5` | **`0`** |
| **IC Markets** | `NQ NY-AMDX v8` | `172` | `25.6% / 25.6%` | `2.041` | `1.841` | `1.501` | `+$38,897.97` | `+$34,443.37` | `+$24,489.36` | `+69.12R` | `1.129` | `6.28% / 8.80%` | `5 / 5` | `9` |
| **IC Markets** | **Combined (`0.50%/leg`)** | **`529 (0)`** | `41.0% / 40.8%` | **`1.548`** | **`1.431`** | **`1.218`** | **`+$62,628.52`** | **`+$52,196.13`** | **`+$29,641.33`** | **`+104.39R`** | **`1.365`** | **`5.31% / 10.13%`** | **`5 / 5`** | `ES=0, NQ=9` |
| **Pepperstone** | `ES QT-Q1X v1` | `353` | `47.3% / 46.2%` | `1.236` | `1.156` | `1.005` | `+$18,509.29` | `+$12,700.42` | `+$451.53` | `+25.45R` | `0.523` | `6.67% / 9.21%` | `4 / 5` | **`0`** |
| **Pepperstone** | `NQ NY-AMDX v8` | `170` | `24.1% / 24.1%` | `1.862` | `1.682` | `1.374` | `+$33,368.43` | `+$28,883.23` | `+$18,867.26` | `+58.02R` | `0.967` | `6.25% / 8.06%` | `4 / 5` | `10` |
| **Pepperstone** | **Combined (`0.50%/leg`)** | **`523 (0)`** | `39.8% / 39.0%` | **`1.444`** | **`1.336`** | **`1.139`** | **`+$52,050.92`** | **`+$41,737.50`** | **`+$19,430.57`** | **`+83.48R`** | **`1.103`** | **`7.61% / 11.86%`** | **`4 / 5`** | `ES=0, NQ=10` |

> *Rescaling note:* Portfolio USD nets (`+$52,196.13` IC / `+$41,737.50` Pep; `+$48,629.66` IS) exceed un-rescaled standalone leg sums by `+$26–$128` per leg (`ES` `+$40.30` IC / `+$26.13` Pep; `NQ` `+$117.13` IC / `+$127.72` Pep; combined `+$157.43` IC / `+$153.85` Pep; IS `+$147.41`) solely because StrategyTune's `0.1`-unit CFD `qtyStep` down-rounds slightly below `$500.00` (`0.50%`) risk per trade whereas `PortfolioSimulator` rescales each trade's `R` to exact `$500.00` (`0.50%`). `ES` 5Y intraday/early-close audit: `overnight_holds = 0`, `late_exits = 0`, `news_violations = 0` on both brokers. Overlapping clusters (`0.50%/leg`): `18` IC Markets / `15` Pepperstone (`0` trades dropped).

| Gate / Diagnostic (`2020–2024`, `0.50%/leg`) | Threshold | IC Markets (`2020–2024`) | Pepperstone (`2020–2024`) | Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **G1** (5Y `1×` PF) | `>= 1.25` | `1.431` (`2024` WF: `1.140`, `+$3,566.48 USD`) | `1.336` (`2024` WF: `0.898`, `-$2,786.31 USD`) | **PASS / PASS** |
| **G2** (`N_v2 = 17` emp DSR) | `>= 0.95` | `0.9185` (null `0.9234`) | `0.7612` (null `0.7711`) | **FAIL / FAIL** |
| **G2** (Pooled `N = 87` emp DSR) | `>= 0.95` | `0.2767` (null `0.7576`) | `0.1092` (null `0.5119`) | **FAIL / FAIL** |
| **G3** (IS Plateaus Ref) | `>= 75%` | `ES 27/27 + 3/3 = 100%`, `NQ 54/54 = 100%` | same IS refs | **PASS / PASS** |
| **G4** (`500d` Prop MC, conc. MAE + leg jitter) | Pass `>= 85%`, Blow `<= 15%`, fBlow `< 15%` | Pass `78.1%`, Blow `5.4%`, fBlow `9.3%`, med `258d` | Pass `67.4%`, Blow `9.8%`, fBlow `13.4%`, med `276d` | **FAIL / FAIL** |
| **G4** (`1000d` Prop MC, conc. MAE + leg jitter) | Pass `>= 85%`, Blow `<= 15%`, fBlow `< 15%` | Pass `93.2%`, Blow `6.2%`, fBlow `9.4%`, med `291d` | Pass `86.4%`, Blow `12.0%`, fBlow `12.7%`, med `325d` | **PASS / PASS** |
| **G5** (5Y `2×` PF) | `>= 1.15` | `1.218` (`+$29,641.33 USD`) | `1.139` (`+$19,430.57 USD`) | **PASS / FAIL** (`-0.011`) |
| **G6** (`ES` Standalone 5Y) | `<= 10%` diff, both `1× PF >= 1.25` | `1.1%` diff (`357` vs `353`), IC `1.220`, Pep `1.156` | — | **FAIL** (both PF `< 1.25`) |
| **G6** (Portfolio 5Y) | `<= 10%` diff, both `1× PF >= 1.25` | `1.1%` diff (`529` vs `523`), IC `1.431`, Pep `1.336` | — | **PASS** |
| **G7** (MaxYrShare 5Y) | `<= 60%` | `38.7%` (`2023`, `5/5` pos yrs) | `47.5%` (`2023`, `4/5` pos yrs) | **PASS / PASS** |
| **Inactivity** (`30d` breach, `126d`) | `<= 5%` | `0.35%` (max gap `27d`, `0` `>= 30d`; `ES 3.37%`, `NQ 62.87%`) | `0.33%` (max gap `33d`, `1` `>= 30d`; `ES 3.62%`, `NQ 63.99%`) | **PASS / PASS** |
| **Daily PnL Corr (`ES` vs `NQ`)** | — | **`-0.049`** | **`-0.039`** | Uncorrelated diversification |
| **`±5m` News (`ES` / `NQ v8`)** | `ES == 0`; disclose `NQ` | `ES = 0`, `NQ = 9` (`9` admitted) | `ES = 0`, `NQ = 10` (`10` admitted) | **ES PASS**; `NQ` Swing only |

* **Prop MC Risk Sweep (`10,000` paths, `cost_jitter_r=0.05`, concurrent MAE + per-leg jitter):**
  * `0.35%/leg`: IC `500d` `59.9% / 0.9% / 1.5%` (FAIL), `1000d` `94.9%` (PASS) | Pep `500d` `45.1% / 2.4% / 2.3%` (FAIL), `1000d` `86.7%` (PASS).
  * `0.50%/leg` (**frozen**): IC `500d` `78.1% / 5.4% / 9.3%` (FAIL), `1000d` `93.2%` (PASS) | Pep `500d` `67.4% / 9.8% / 13.4%` (FAIL), `1000d` `86.4%` (PASS).
  * `0.65%/leg`: IC `500d` `82.2% / 12.3% / 21.4%` (FAIL), `1000d` `86.9% / 21.4% fBlow` (FAIL) | Pep `500d` `72.5% / 19.5% / 27.4%` (FAIL), `1000d` `78.9% / 27.8% fBlow` (FAIL).
* **Explicit `NQ NY-AMDX v8` `±5m` CPI/NFP/FOMC Overlap Disclosure (Swing / News-Permissive Tier Only):**
  * **IC Markets (`9`):** `2020-01-10` NFP, `2022-03-10` CPI, `2022-05-06` NFP, `2022-12-02` NFP, `2023-02-01` FOMC, `2023-04-12` CPI, `2023-06-02` NFP, `2023-12-13` FOMC, `2024-02-02` NFP.
  * **Pepperstone (`10`):** same 9 dates + `2023-09-20` FOMC. (`ES QT-Q1X v1` = **`0`** on both brokers.)

### 13.4 Honest Go / No-Go Status
* **Mixed / Conditional Verdict (NOT all gates passed after `2024` WF):**
  * **What Worked:** Asset-specialized diversification (`corr = -0.049` / `-0.039`) eliminated `NQ`'s fatal `~63%` 30-day inactivity breach (`0.35%` IC / `0.33%` Pep), preserved `1.1%` multi-broker count parity (`529` vs `523`), passed `G1` (`1.431` / `1.336`), `G3` (`100%`), `G6 Portfolio` (`PASS`), `G7` (`38.7%` / `47.5%`), and `1000d` Prop MC (`93.2%` / `86.4%`), with `ES` showing `0` overnight holds, `0` late exits, and `0` macro news violations across 5 years on both brokers.
  * **What Failed After Single-Shot `2024` WF:** `2024` weakened `ES` on both brokers (`1× PF 0.925` IC / `0.895` Pep) and `NQ` on Pepperstone (`1× PF 0.907`), causing `5Y` **G2** to fail under both `N_v2 = 17` (`0.9185` IC / `0.7612` Pep) and pooled `N = 87` (`0.2767` IC / `0.1092` Pep), **`500d` G4** to fail (`78.1%` IC / `67.4%` Pep vs `>= 85%`), **G5** to marginally miss on Pepperstone (`1.139` vs `1.15`), and **`ES` standalone G6** to slip below `1.25` (`1.220` IC / `1.156` Pep), while `NQ v8` remains restricted to **Swing / news-permissive** prop accounts (`9`/`10` macro overlaps).
* **Locked OOS (`2025–2026`) Remains 100% SEALED (`OOS = 0`):** Zero `2025+` runs have been executed. Do NOT retune on `2024` — awaiting explicit user decision whether to (a) evaluate `2025–2026` Locked OOS once as a final single-shot check in **Swing / news-permissive** (`1000d`/unlimited horizon) scope, or (b) archive `v2.1` and pivot research.

---

## 14. Iteration 8 — `QT-FX-Swing v3`: Multi-Day `H1` G10 FX Pre-Screen & Rule 0 Falsification (`2020–2023`)

Design Spec: [2026-12-24-qt-fx-swing-v3-design.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/specs/2026-12-24-qt-fx-swing-v3-design.md) | Plan: [2026-12-24-qt-fx-swing-v3.md](file:///c:/Users/Admin/Downloads/Project%201/projects/01-ny-amdx-strategy-spec/docs/superpowers/plans/2026-12-24-qt-fx-swing-v3.md)  
Strategy: [qt_fx_swing.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/strategies/qt_fx_swing.py) | Data Staging: [stage_fx_data.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/stage_fx_data.py) & IC Markets `H1` Parity Fixtures ([USDJPY](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/icmarkets_usdjpy_h1_parity_fixture.json) | [EURUSD](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/icmarkets_eurusd_h1_parity_fixture.json) | [GBPUSD](file:///c:/Users/Admin/Downloads/Project%201/projects/02-strategytune-algo/runs/icmarkets_gbpusd_h1_parity_fixture.json))  
Runner: [run_qt_fx_swing_v3.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_qt_fx_swing_v3.py) | Results JSON: [qt_fx_swing_v3_stage1_py_is.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_fx_swing_v3_stage1_py_is.json)  
Dedicated v3 Registry: [experiment_registry_v3.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry_v3.jsonl) (`N_v3 = 8` selection `<= 9`, `0` diagnostic, **`0` OOS**, `emp_sr_std = 0.01437`, zero `"deflated_sharpe_ratio"` keys, `script_hash = adccf0e18cab5055`), while [experiment_registry_v2.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry_v2.jsonl) (`N_v2 = 17` selection, `7` diagnostic, **`0` OOS**) and [experiment_registry.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry.jsonl) (`N_v1 = 70` selection, `190` diagnostic, **`0` OOS**) remain 100% untouched.

### 14.1 Infrastructure & Lossless `H1` FX Data Staging (`2019-12-31..2024-12-31`, `< 2025-01-01`)
* **Backward-Compatible Multi-Day Engine Extensions (`135 / 135` pytest passing):**
  * **`CostConfig.swap_bps_per_night` & Empirical FX Presets ([config.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/config.py)):** Default `swap_bps_per_night = 0.0` leaves `v1`/`v2` untouched; FX presets calibrated to IC Markets `2023-06` empirical `p90` spreads (`USDJPY 0.003/0.004/0.003` + `0.007` RT comm + `0.004` slip/side; `EURUSD 0.00002/0.00003/0.00002` + `0.00007` RT comm + `0.00003` slip/side; `GBPUSD 0.00004/0.00005/0.00004` + `0.00007` RT comm + `0.00004` slip/side) plus conservative symmetric **`0.8` (`1×`) / `1.6` (`2×`) `bps/night`** overnight swap applied on both Long and Short holds.
  * **Multi-Day Causal Simulators:** `BacktestSimulator(allow_overnight, weekend_flat)` with causal next-bar `update_trailing_stop` hook, exit-day realized PnL / `DAILY_BREAKER` accounting, and Friday `15:00 NY` flatten option; `PortfolioSimulator(leg_risk_pct_map, book_on_exit_day=True)` aligning daily PnL, breakers, and correlations on `exit_qt_day_id`; `PropSimulator(use_trade_risk_usd, span_multiday_overlaps)` with weekday-only spans (cross-day prorated overlapping MAE and zero phantom holding-day jitter).
* **Lossless IC Markets `H1` Staging (`< 2025-01-01` Sealed):** Staged **`31,156`** H1 bars/pair (`2019-12-31T00:00:00+00:00..2024-12-31T21:00:00+00:00`, strictly `< 2025-01-01T00:00:00Z`, `nan_rows = 0`, `0.0` median & max abs diff across `264 / 264` bars vs `2023-06` parity fixtures). Stage 1 IS strictly sliced `< 2024-01-01` (**`24,916`** H1 bars/pair, `2019-12-31T00:00:00+00:00..2023-12-29T21:00:00+00:00`), with trades filtered so both entry and exit QT days fall inside `2020-01-01..2023-12-31`.

### 14.2 Stage 1 Standalone FX Python IS Pre-Screen (`2020–2023`, `USDJPY + EURUSD + GBPUSD`, `0.25%/leg`, `$100,000 USD` Start)

| Tag | Mutation | `USDJPY` `1×` PF (Tr) | `EURUSD` `1×` PF (Tr) | `GBPUSD` `1×` PF (Tr) | Basket `1×` PF | Basket `2×` PF | Tr (Drop) | Pos Yrs | Net `1×` (`USD`) | Avg Nights | Swap `1×` (`USD` / R) | Ex-Swap R (`1×` / `2×`) | SR (`1×`) | DD (`1×`) | MaxCorr | DSR (Null / Emp) | Rule 0 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `fx_00_anchor` | `lb=5`, `trail_2d_hl` | `1.152 (156)` | `0.744 (178)` | `0.622 (176)` | `0.820` | `0.691` | `510 (0)` | `1/4` | `-$14,182.38` | `4.62` | `$8,863.10 / 35.45R` | `-21.28R / -34.29R` | `-0.733` | `22.85%` | `+0.008` | `0.004 / 0.024` | **FAIL** |
| `fx_01_lb3` | `lookback_days=3` | `1.133 (203)` | `0.791 (220)` | `0.652 (226)` | `0.841` | `0.712` | `649 (0)` | `2/4` | `-$15,985.30` | `4.67` | `$11,308.65 / 45.23R` | `-18.71R / -34.27R` | `-0.717` | `27.31%` | `+0.011` | `0.004 / 0.025` | **FAIL** |
| `fx_02_lb10` | `lookback_days=10` | `1.045 (110)` | `0.929 (123)` | `0.649 (135)` | `0.857` | `0.729` | `368 (0)` | `1/4` | `-$8,234.48` | `4.54` | `$6,348.91 / 25.40R` | `-7.54R / -16.33R` | `-0.499` | `16.45%` | `+0.026` | `0.010 / 0.056` | **FAIL** |
| `fx_03_with_two` | `open_filter="with_two"` | `1.152 (156)` | `0.744 (178)` | `0.622 (176)` | `0.820` | `0.691` | `510 (0)` | `1/4` | `-$14,182.38` | `4.62` | `$8,863.10 / 35.45R` | `-21.28R / -34.29R` | `-0.733` | `22.85%` | `+0.008` | `0.004 / 0.024` | **FAIL** |
| `fx_04_trail3d` | `exit_mode="trail_3d_hl"` | `1.033 (148)` | `0.845 (157)` | `0.688 (152)` | `0.856` | `0.708` | `457 (0)` | `1/4` | `-$11,117.61` | `5.99` | `$10,266.48 / 41.07R` | `-3.40R / -15.19R` | `-0.482` | `19.31%` | `+0.172` | `0.014 / 0.068` | **FAIL** |
| `fx_05_trail_atr` | `exit_mode="trail_atr_1_5"` | `1.033 (153)` | `0.677 (167)` | `0.828 (153)` | `0.840` | `0.705` | `473 (0)` | `1/4` | `-$12,409.58` | `5.42` | `$9,319.65 / 37.28R` | `-12.36R / -24.49R` | `-0.620` | `20.37%` | `+0.163` | `0.006 / 0.037` | **FAIL** |
| **`fx_06_rr30`** | `exit_mode="rr_3_0"` | `1.112 (157)` | `1.064 (165)` | `0.785 (163)` | **`0.980`** | **`0.850`** | `485 (0)` | `2/4` | **`-$1,854.84`** | `6.06` | `$10,653.43 / 42.61R` | **`+35.19R / +22.98R`** | **`-0.092`** | `12.02%` | `+0.075` | `0.051 / 0.194` | **FAIL** |
| `fx_07_wknd_flat` | `weekend_flat=True` | `1.068 (219)` | `0.878 (233)` | `0.835 (230)` | `0.921` | `0.828` | `682 (0)` | `2/4` | `-$6,634.27` | `1.62` | `$4,166.30 / 16.67R` | `-9.87R / -28.07R` | `-0.319` | `17.97%` | `+0.378` | `0.022 / 0.102` | **FAIL** |

* **Synthesis Gate (`synth_generated = []`):** `0` synthesis trials were created because no ablation cleared `sr > 0.0` (anchor `fx_00_anchor` `SR = -0.733`; top ablation `fx_06_rr30` `SR = -0.092`), keeping `N_v3 = 8` (`<= 9`).
* **`fx_03_with_two` Exact Tie:** Identical to `fx_00_anchor` (`0` trades filtered by `TWO` across all 3 pairs, because a 5-completed-day breakout close is structurally guaranteed to be on the breakout side of `TWO` on Tue–Fri once Monday's bar containing `TWO` enters `completed_days[-5:]`, and zero Monday weekend-gap exceptions triggered in `2020–2023` with `skipped_tdo_misaligned == 0` across all 3 pairs).
* **Causal `2×` Trade-Count Path Dependence (`trades_2x` vs `trades_1x`):** `0` portfolio drops occurred across all 8 configs at both `1×` and `2×`; `2×` stop-outs occasionally freed a pair's 1-position slot earlier, adding `+1` or `+2` causal trades (`fx_00_anchor`/`fx_03_with_two`: `510 -> 511` on `USDJPY 156 -> 157`; `fx_04_trail3d`: `457 -> 458` on `USDJPY 148 -> 149`; `fx_05_trail_atr`: `473 -> 474` on `USDJPY 153 -> 154`; `fx_06_rr30`: `485 -> 487` on `USDJPY 157 -> 158` & `EURUSD 165 -> 166`; `fx_07_wknd_flat`: `682 -> 683` on `USDJPY 219 -> 220`).

### 14.3 Root-Cause Diagnosis & Pre-Registered Decision Gate (Clean Falsification)
* **Hard Decision Gate Triggered:** **`0 / 8` configs cleared Cross-Pair Rule 0** (`finalist = None`) -> **Tasks 5 (StrategyTune TS port), 6 (Stage 2–3 real-tick IS), and 7 (single-shot `2024` WF) SKIPPED per pre-registered plan**, preserving **`527 / 600s`** daily StrategyTune compute quota, leaving `2024` WF untouched, and keeping **`2025–2026` Locked OOS 100% SEALED (`OOS = 0`)**.
* **Two Structural Failure Causes (High-Value Quant Findings):**
  1. **Breakout Mean-Reversion Chop Ex-Swap (`7 / 8` configs negative even BEFORE swap):** All trailing-stop (`trail_2d_hl`, `trail_3d_hl`, `trail_atr_1_5`) and weekend-flat variants lost `-3.40R` to `-21.28R` at `1×` ex-swap (`EURUSD 1× PF 0.677–0.929`, `GBPUSD 0.622–0.835`; only `USDJPY` barely positive `1.033–1.152` at `1×` and `< 1.0` at `2×`). Even `fx_07_wknd_flat` (which cut `1×` swap from `$8,863.10 USD` to `$4,166.30 USD` and `AvgN` from `4.62` to `1.62`, while raising `MaxCorr` to `+0.378` via synchronized Friday `15:00 NY` flattening) still lost `-9.87R` ex-swap (`-$6,634.27 USD` net, `1× PF 0.921`).
  2. **Overnight Swap Drag Kills Fixed-RR Multi-Day FX (`fx_06_rr30`):** The sole ex-swap positive config (`exit_mode = "rr_3_0"`, `+35.19R` ex-swap `1×`, `+22.98R` ex-swap `2×`) held `6.06` average nights (`2,938` total nights across `485` trades), incurring **`$10,653.43 USD` (`42.61R`, `0.088R/trade`)** in conservative `0.8 bps/night` swap at `1×` (`$21,035.94 USD` / `84.14R` at `2×`), flipping `+35.19R` ex-swap into **`-7.42R` (`-$1,854.84 USD`, `1× PF 0.980`, `2× PF 0.850`)** net.
* **Implication for Next Research Direction:** Avoid overnight-swap-exposed multi-day FX breakouts; future diversification sleeves should either eliminate overnight swap entirely (e.g., intraday multi-timezone index sessions such as London Open `Euro Stoxx 50` / Tokyo Open `Nikkei 225`, or intraday zero-swap FX sessions flattened before rollover) OR explicitly evaluate frozen `QT-Specialist v2.1` on Locked OOS only upon explicit user sign-off.

---

## 15. Iteration 9 — Institutional Validation Upgrade (`awesome-quant` Methods) & `QT-Specialist v2.1` Deep Audit (`2020–2024`)

New Modules: [overfitting.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/validation/overfitting.py) (`PSR`, `MinTRL`, `N_eff`, `CPCV/PBO`, `Romano-Wolf StepM`) | [baseline_lift.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/validation/baseline_lift.py) (causal random-entry timing baseline lift + week-clustered 95% CIs) | [prop_simulator.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/quant_lab/validation/prop_simulator.py) (`prop_config_preset`, `block_length`, Student-t `fat_tail_df`)  
Tests: [test_validation_upgrade.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_validation_upgrade.py) | Runner: [run_validation_audit_v2_1.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_validation_audit_v2_1.py)  
Audit Reports: [qt_specialist_v2_1_validation_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_validation_audit.json) | [qt_specialist_v2_1_validation_audit.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_validation_audit.md)  
**Zero New Selection Trials & Unchanged Registries (SHA-256 Verified):** `v1` (`N_v1 = 70`, `OOS = 0`), `v2` (`N_v2 = 17`, `OOS = 0`), and `v3` (`N_v3 = 8`, `OOS = 0`) remain byte-for-byte untouched; **`2025–2026` Locked OOS remains 100% SEALED**. All routines are implemented in pure `numpy`/`scipy`/`pandas` (zero new PyPI dependencies).

### 15.1 Effective Trials (`N_eff`), CPCV / PBO & Romano-Wolf StepM (`QT-Dual v2` IS `2020–2023`, `0.00e+00` Reconstruction Parity)
All `17` `v2` selection trials were reconstructed cleanly from `experiment_registry_v2.jsonl` (`max_es_pf_diff = 0.00e+00`, `max_comb_sr_diff = 0.00e+00`) and evaluated across `1,043` aligned weekdays (`S = 10`, `252` exact purged CPCV splits, `purge_days = 1`; Romano-Wolf `1,000` stationary block bootstraps, `block_length = 5.0`).

| Trial Matrix | Raw `N` | `N_eff` | Mean Off-Diag Corr | CPCV PBO | P(OOS Loss) | Mean IS→OOS SR | Top Trial (Raw p / RW Adj p) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `v2_es_q1x_only` | `8` | **`1.74`** | `0.700` | **`0.087`** | `0.028` | `1.25 → 1.11` | `q1x_02_with_tdo` (`0.003` / **`0.017`**) |
| `v2_es_all_17` | `17` | **`3.75`** | `0.302` | **`0.071`** | `0.028` | `1.25 → 1.11` | `q1x_02_with_tdo` (`0.003` / **`0.046`**) |
| `v2_combined_nq_es_all_17` | `17` | `3.76` | `0.303` | `0.226` | `0.234` | `0.75 → 0.28` | `q1x_02_with_tdo` (`0.060` / `0.442`) |

### 15.2 PSR, MinTRL & `N_eff`-Adjusted DSR (`QT-Specialist v2.1`, `2020–2024` Real Ticks, `USD`, `0.50%/leg`, `1×` Costs)

| Broker | Leg | SR (Ann) | Skew / Kurt | PSR (`N=1`) | MinTRL (`N=1`) | DSR (`N_eff=2` / `N_eff=4`) | DSR (`N_v2=17`) | DSR (Pooled `N=87`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IC Markets** | `combined` | `1.365` | `+2.65 / 16.6` | **`0.9997`** | **`1.17 yrs`** | `0.9980` / **`0.9886`** | `0.9185` | `0.2767` |
| **IC Markets** | `es_q1x_v1` | `0.721` | `+1.20 / 6.9` | `0.9539` | `4.94 yrs` | `0.8733` / `0.7212` | `0.4116` | `0.0202` |
| **IC Markets** | `nq_amdx_v8` | `1.129` | `+5.17 / 39.0` | **`0.9991`** | **`1.45 yrs`** | `0.9933` / **`0.9654`** | `0.8054` | `0.0975` |
| **Pepperstone** | `combined` | `1.103` | `+2.54 / 14.9` | **`0.9969`** | **`1.87 yrs`** | `0.9846` / `0.9418` | `0.7612` | `0.1092` |
| **Pepperstone** | `es_q1x_v1` | `0.523` | `+1.18 / 6.9` | `0.8875` | `9.51 yrs` | `0.7502` / `0.5492` | `0.2483` | `0.0063` |
| **Pepperstone** | `nq_amdx_v8` | `0.967` | `+5.11 / 36.9` | `0.9952` | `2.09 yrs` | `0.9754` / `0.9084` | `0.6564` | `0.0454` |

### 15.3 Random-Entry Timing Baseline Lift (`1,000` perms, week-clustered 95% CI, `2020–2024`, `1×` Costs)

| Series | Matched | Long % | Obs Exp R (PF) | 50/50 Null Exp R | 50/50 Lift R [95% CI] | 50/50 `p` | Drift Null Exp R | Drift Lift R [95% CI] | Drift `p` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `es_q1x_py_1x` | `354/354` | `62.4%` | `+0.122 (1.283)` | `-0.028` | `+0.153 [+0.051, +0.248]` | **`0.0020`** | `+0.012` | `+0.115 [+0.015, +0.215]` | **`0.0230`** |
| `es_q1x_st_ic_1x` | `357/357` | `62.2%` | `+0.099 (1.220)` | `-0.033` | `+0.132 [+0.024, +0.232]` | **`0.0120`** | `+0.003` | `+0.095 [-0.003, +0.203]` | **`0.0420`** |
| `nq_v8_py_1x` | `168/168` | `25.6%` | `+0.441 (1.936)` | `-0.023` | **`+0.457 [+0.198, +0.718]`** | **`0.0010`** | `-0.033` | **`+0.473 [+0.217, +0.736]`** | **`0.0010`** |
| `nq_v8_st_ic_1x` | `172/172` | `22.1%` | `+0.402 (1.841)` | `-0.013` | **`+0.412 [+0.159, +0.703]`** | **`0.0010`** | `-0.037` | **`+0.440 [+0.174, +0.701]`** | **`0.0010`** |

### 15.4 Fat-Tail & Stationary Block-Bootstrap Prop MC (`10,000` paths, `0.50%/leg`, `2020–2024`, `USD`)

| Broker | Preset (`daily/max, P1/P2`) | Stress (`blk, df`) | `500d` Pass / Blow / fBlow (G4) | `1000d` Pass / Blow / fBlow (G4) |
| :--- | :--- | :--- | :---: | :---: |
| **IC Markets** | `ftmo_strict` (`4/8, 8/5`) | `iid` (`1, None`) | `78.1% / 5.4% / 9.3%` (FAIL) | `93.2% / 6.2% / 9.4%` (**PASS**) |
| **IC Markets** | `ftmo_strict` (`4/8, 8/5`) | `block10` (`10, None`) | `76.7% / 2.5% / 5.0%` (FAIL) | `95.6% / 3.2% / 4.9%` (**PASS**) |
| **IC Markets** | `ftmo_strict` (`4/8, 8/5`) | `block20_t35` (`20, 3.5`) | `70.5% / 1.8% / 4.4%` (FAIL) | `94.5% / 2.5% / 4.2%` (**PASS**) |
| **IC Markets** | `ftmo_swing` (`5/10, 10/5`) | `block10_t35` (`10, 3.5`) | `69.4% / 0.6% / 5.0%` (FAIL) | **`96.8% / 0.9% / 4.9%` (PASS)** |
| **IC Markets** | `fundednext_2step` (`5/10, 8/5`) | `block10_t35` (`10, 3.5`) | `76.2% / 0.8% / 5.2%` (FAIL) | **`97.3% / 1.1% / 5.1%` (PASS)** |
| **Pepperstone** | `ftmo_strict` (`4/8, 8/5`) | `iid` (`1, None`) | `67.4% / 9.8% / 13.4%` (FAIL) | `86.4% / 12.0% / 12.7%` (**PASS**) |
| **Pepperstone** | `ftmo_strict` (`4/8, 8/5`) | `block10` (`10, None`) | `61.7% / 10.0% / 12.2%` (FAIL) | `83.5% / 12.9% / 11.6%` (**FAIL**) |
| **Pepperstone** | `ftmo_strict` (`4/8, 8/5`) | `block20_t35` (`20, 3.5`) | `58.4% / 10.0% / 12.5%` (FAIL) | `81.0% / 14.0% / 12.3%` (**FAIL**) |
| **Pepperstone** | `ftmo_swing` (`5/10, 10/5`) | `block10_t35` (`10, 3.5`) | `56.1% / 4.1% / 11.5%` (FAIL) | **`87.3% / 6.0% / 11.7%` (PASS)** |
| **Pepperstone** | `fundednext_2step` (`5/10, 8/5`) | `block10_t35` (`10, 3.5`) | `63.3% / 4.5% / 11.9%` (FAIL) | **`88.5% / 6.6% / 11.7%` (PASS)** |

*(Full `iid` rows for `ftmo_swing` and `fundednext_2step` are archived in [qt_specialist_v2_1_validation_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_validation_audit.json).)*

### 15.5 Key Synthesis — What This Deep Audit Changes
1. **Timing Edge Is Real (Not Bull-Market Beta):** `NQ NY-AMDX v8` beats matched random-entry timing by **`+0.44R` to `+0.47R` per trade (`p = 0.001`)** with only `22–26%` Long trades. `ES QT-Q1X v1` also beats 50/50 and drift-matched baselines (`p = 0.002–0.042`), though its `62%` Long tilt accounts for roughly a quarter of raw expectancy and its week-clustered drift-matched CI barely touches zero on ST IC (`[-0.003, +0.203]`).
2. **Low In-Sample Overfitting for `ES QT-Q1X`:** Within the correlated `v2` trial family (`N_eff = 1.74` Q1X / `3.75` all-17), CPCV PBO is only **`7.1–8.7%`** and `q1x_02_with_tdo` remains significant under Romano-Wolf StepM (`p = 0.017` / `0.046`). Combined IC Markets `DSR(N_eff=4) = 0.9886` passes, whereas strict pooled `N = 87` DSR (`0.2767` IC / `0.1092` Pep) still **fails** — meaning `2025–2026` Locked OOS remains the decisive arbiter.
3. **Prop-Firm Account Selection Insight:** Tight `4%/8%` `ftmo_strict` accounts fail `1000d` G4 on Pepperstone under block/fat-tail clustering (`81.0%–83.5%`, `12.9%–14.0%` blowup). **`5%/10%` Swing / news-permissive accounts** (`ftmo_swing`, `fundednext_2step`) pass `1000d` G4 on **both brokers even under `block10_t35` heavy-tail stress** (`96.8–97.3%` IC / `87.3–88.5%` Pep; `0.9–6.6%` blowup).
4. **Locked OOS (`2025–2026`) Remains 100% SEALED (`OOS = 0`).**

---

## 16. Iteration 10 — Single-Shot `2025–2026` Locked OOS Verdict & 7-Year (`2020–2026`) Audit (`QT-Specialist v2.1`)

> **Irreversible OOS Authorization:** Explicitly unlocked by the user on `2027-01-01` strictly as a **single-shot evaluation** of frozen `QT-Specialist v2.1` (`ES QT-Q1X Strategy v1` `j570j8lb6vgxvxn7lv8cosvw` + `NQ NY-AMDX Strategy v8` `nykh2x96ohuwacqpfzqlbh7u`, `0.50%/leg`, `$100,000 USD` start, zero parameter/code edits) in `5%/10%` Swing / news-permissive scope.

Runner: [run_qt_specialist_v2_1_oos.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_qt_specialist_v2_1_oos.py) | Tests: [test_qt_specialist_v2_1_oos.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_qt_specialist_v2_1_oos.py)  
Reports: [qt_specialist_v2_1_oos_2025_2026_audit.json](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_oos_2025_2026_audit.json) | [qt_specialist_v2_1_oos_2025_2026_audit.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_oos_2025_2026_audit.md)  
7-Year Tear Sheets: IC Markets ([HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_ic_markets_7yr_2020_2026.html) | [MD](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_ic_markets_7yr_2020_2026.md)) & Pepperstone ([HTML](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_pepperstone_7yr_2020_2026.html) | [MD](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_pepperstone_7yr_2020_2026.md))  
Registries: `v1` (`N=70`, **`OOS=0`**, SHA-256 unchanged) | `v3` (`N=8`, **`OOS=0`**, SHA-256 unchanged) | `v2` (`selection=17` unchanged, **`2` diagnostic `OOS` rows logged**: `v2_1_oos_2025_2026_icmarkets`, `v2_1_oos_2025_2026_pepperstone`, zero `"deflated_sharpe_ratio"` keys).

### 16.1 Single-Shot Locked OOS (`2025-01-01..2026-12-20`) Real-Tick Results (`USD`, `0.50%/leg`)

**OOS Scorecard Verdict (`5%/10%` Swing Scope): `FAIL`**
* `oos_1x_pf_both_ge_1_15`: **`FAIL`** (`IC = 0.902`, `Pep = 0.841`)
* `oos_broker_count_diff_le_10pct`: **`PASS`** (`0.43%`, `232` vs `233`)
* `oos_es_news_zero`: **`PASS`** (`ES = 0` on both brokers; `0` overnight holds, `0` late exits)
* `oos_inactivity_le_5pct`: **`PASS`** (`0.20%` on both brokers, max gap `34d`)

| Broker | Leg / Portfolio | Trades | WR (`1×`) | PF Raw | PF `1×` | PF `2×` | Net Raw (`USD`) | Net `1×` (`USD`) | Net `2×` (`USD`) | SR (`1×`) | DD (`1×`) | `±5m` News |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **IC Markets** | `ES QT-Q1X v1` | `146` | `47.3%` | `1.049` | `0.990` | `0.879` | `+$1,396.05` | `-$302.82` | `-$3,818.52` | `-0.037` | `4.88%` | **`0`** |
| **IC Markets** | `NQ NY-AMDX v8` | `86` | `17.4%` | `0.850` | `0.810` | `0.734` | `-$3,998.81` | `-$5,262.36` | `-$7,982.52` | `-0.475` | `8.95%` | `5` |
| **IC Markets** | **Combined (`0.50%/leg`)** | **`232`** | `36.2%` | **`0.952`** | **`0.902`** | **`0.808`** | **`-$2,639.93`** | **`-$5,611.33`** | **`-$11,866.17`** | **`-0.402`** | **`10.72%`** | `ES=0, NQ=5` |
| **Pepperstone** | `ES QT-Q1X v1` | `147` | `46.9%` | `0.991` | `0.935` | `0.830` | `-$259.73` | `-$1,970.03` | `-$5,509.36` | `-0.243` | `7.08%` | **`0`** |
| **Pepperstone** | `NQ NY-AMDX v8` | `86` | `16.3%` | `0.774` | `0.736` | `0.663` | `-$5,786.80` | `-$7,071.45` | `-$9,815.76` | `-0.681` | `10.29%` | `4` |
| **Pepperstone** | **Combined (`0.50%/leg`)** | **`233`** | `35.6%` | **`0.889`** | **`0.841`** | **`0.750`** | **`-$6,131.08`** | **`-$9,135.85`** | **`-$15,440.16`** | **`-0.697`** | **`12.79%`** | `ES=0, NQ=4` |

* **Per-Year OOS (`1×` `USD`):**
  * IC Markets: `ES` `2025` `+$248.05` (`PF 1.014`) / `2026` `-$550.86` (`PF 0.954`); `NQ v8` `2025` `-$2,829.47` (`PF 0.809`) / `2026` `-$2,432.89` (`PF 0.811`); Combined `2025` `-$2,626.09` (`PF 0.919`) / `2026` `-$2,985.24` (`PF 0.881`).
  * Pepperstone: `ES` `2025` `-$715.37` (`PF 0.960`) / `2026` `-$1,254.65` (`PF 0.900`); `NQ v8` `2025` `-$4,728.76` (`PF 0.691`) / `2026` `-$2,342.69` (`PF 0.795`); Combined `2025` `-$5,480.96` (`PF 0.835`) / `2026` `-$3,654.89` (`PF 0.849`).
* **`NQ v8` OOS `±5m` Macro Overlaps:** IC Markets (`5`): `2025-02-12` CPI, `2025-06-18` FOMC, `2025-12-16` NFP, `2026-03-18` FOMC, `2026-09-04` NFP. Pepperstone (`4`): same minus `2025-02-12` CPI.

### 16.2 Full 7-Year (`2020–2026`) Audit, DSR Collapse & Prop MC Reversal (`USD`, `0.50%/leg`, `1×` Costs)

| Broker | Leg / Portfolio | Trades | PF Raw | PF `1×` | PF `2×` | Net `1×` (`USD`) | SR (`1×`) | DD (`1×`) | Pos Yrs | `30d` Inact | `PSR (N=1)` | `DSR (N_eff=4 / N_v2=17 / N=87)` |
| :--- | :--- | :---: | :---: | :---: | :---: | ---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **IC Markets** | **Combined** | `761` | `1.353` | `1.261` | `1.090` | `+$46,584.81` | `+0.891` | `7.15%` | `5/7` | `0.32%` | `0.9949` (`2.95y`) | `0.8878 / 0.5850 / 0.0206` |
| **Pepperstone** | **Combined** | `756` | `1.266` | `1.180` | `1.020` | `+$32,601.65` | `+0.638` | `9.45%` | `4/7` | `0.30%` | `0.9642` (`6.02y`) | `0.6824 / 0.3072 / 0.0034` |

* **7-Year `G6` Multi-Broker Parity (`PF >= 1.25`):** `0.66%` trade diff (`761` vs `756`), **`FAIL`** because Pepperstone `1× PF = 1.180 < 1.25`. Pepperstone `max_yr_share = 60.8%` (`2023`, **`G7` FAIL**); IC Markets `43.3%` (`G7` PASS).
* **7-Year Stress Prop MC (`10,000` paths, `0.50%/leg`):** **`0 / 14` preset/stress combinations pass `500d` OR `1000d` G4** (`ftmo_swing` `1000d` `block10_t35`: IC `79.4% / 7.9% / 11.7%`, Pep `61.6% / 19.6% / 16.8%`; `fundednext_2step` `1000d` `block10_t35`: IC `83.4% / 7.7% / 11.6%`, Pep `66.6% / 19.6% / 17.3%`).
* **7-Year Combined Yearly Trajectory (`1×` `USD`):**
  * IC Markets: `2020 +$1,164` | `2021 +$9,190` | `2022 +$18,096` | `2023 +$20,179` | `2024 +$3,566` | `2025 -$2,626` | `2026 -$2,985`.
  * Pepperstone: `2020 +$2,223` | `2021 +$6,917` | `2022 +$15,557` | `2023 +$19,826` | `2024 -$2,786` | `2025 -$5,481` | `2026 -$3,655`.

### 16.3 Bottom-Line Quant Lesson (Do NOT Deploy `QT-Specialist v2.1` Live)
1. **Strict Pooled DSR Was Right:** Every single-broker execution invariant held (`0.43%` broker parity, `0` ES news/overnight violations), confirming this is **NOT** a bug or data quirk — it is a genuine **`2024–2026` alpha decay / regime shift**. Both `ES QT-Q1X v1` and `NQ NY-AMDX v8` peaked in the high-volatility `2022–2023` tightening/bear-to-recovery regime and decayed monotonically across `2024`, `2025`, and `2026`.
2. **Do NOT Retune `QT-Specialist v2.1` on `2025–2026`:** `2025–2026` is now **SPENT** as an OOS split for `v2.1`. Retuning parameters on `2025–2026` would destroy statistical integrity.
3. **Go/No-Go Decision:** **NO-GO for prop-firm capital deployment on `QT-Specialist v2.1`.** Archive `v2.1` as a completed, rigorously falsified R&D line; any future work must start with a **structurally new hypothesis** (and recognize that `2025–2026` is now historical for `ES`/`NQ`!).

---

## 17. Iteration 11 — Zero-Retuning Forensic Regime Study (`2020–2026`, `NQ` & `ES`)

> **Strictly Diagnostic / Zero Retuning:** Zero edits to `quant_lab/strategies/*`, `02-strategytune-algo/strategies/*`, or saved StrategyTune scripts; zero parameter or threshold optimization. All 3 experiment registries (`v1`/`v2`/`v3`) and both M15 parquets (`< 2025-01-01`) remain byte-for-byte unchanged.

Runner: [run_forensic_regime_study.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_forensic_regime_study.py) | Tests: [test_forensic_regime_study.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_forensic_regime_study.py)  
Reports: [qt_specialist_v2_1_forensic_regime_study.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_forensic_regime_study.md) | [JSON](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/qt_specialist_v2_1_forensic_regime_study.json) | [Daily Features JSON](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/forensic_regime_daily_icmarkets_2020_2026.json)  
Data coverage: `1,798` IC Markets trading days/symbol (`2020-01-02..2026-12-18`, extracted via 14 single-year read-only StrategyTune `run_code` calls, `134/600s` compute used, `0` warnings) joined **100.0%** onto all `761` IC Markets & `756` Pepperstone trades.

### 17.1 What Did NOT Cause the `2024–2026` Decay
* **Not Cost / Spread Drag:** Per-trade cost drag fell (`NQ`: `0.060R → 0.030R`, `ES`: `0.036R → 0.023R`); raw and `1×` expectancy decayed identically.
* **Not Macro News:** In `2025–2026`, `NQ v8`'s `5` `±5m` news trades **earned `+$1,121.25 USD`** (`+0.452R/t`), while the `81` non-news trades **lost `-$6,383.61 USD`** (`-0.159R/t`, `1× PF 0.760`). `ES` had `0` news trades.
* **Not Stop-Geometry Drift:** `SL / causal D1 ATR(14)` remained constant across every era (`0.11` `NQ`, `0.22–0.24` `ES`).
* **Not Broker Artifact:** IC Markets and Pepperstone degraded identically (`2025–2026` diff `0.43%`; `ES ΔExp R +0.023R`, `NQ ΔExp R +0.043R`).

### 17.2 Underlying Market Regime Shift (`2022–2023` vs `2024–2026`, `2,000` perms)
* **Volatility compressed:** `D1 ATR14 %` fell on `NAS100` (`2.34% → 1.82%`, `p = 0.0005`) and `SP500` (`1.74% → 1.29%`, `p = 0.0005`).
* **Intraday trend cleanliness dropped while overnight drift rose:** RTH Kaufman ER fell on `NAS100` (`0.246 → 0.222`, `p = 0.0080`) and `SP500` (`0.241 → 0.219`, `p = 0.0270`); overnight share of `|move|` surged on `NAS100` (`40.0% → 46.3%`, `p = 0.0005`; `SP500` `42.6% → 45.5%`, `p = 0.0530`).
* **Q1 breakout follow-through dried up:** `ES` unconditional `+2R` hit rate fell from `15.0%` (`2023`) to `5.0%` (`2026`); `NQ` fell from `9.9%` (`2024`) to `3.4%` (`2026`). London sweep reversal rates stayed flatly low (`7–12%`, `p = 0.34–0.75`).

### 17.3 Decisive Oaxaca-Blinder Decomposition (`2020–2023` IS → `2024–2026`, IC Markets `1×`)
* **`NQ NY-AMDX v8` (`+0.409R → -0.005R`, `Δ = -0.414R`):** `vol_tercile` within-regime **`-0.595R`** (mix `+0.010R`, inter `+0.171R`); `vol_x_trend_2x2` within **`-0.536R`** (mix `+0.057R`, inter `+0.065R`); `trend_bucket` within **`-0.373R`** (mix `-0.085R`); `side` within **`-0.394R`** (mix `+0.015R`). Former flagship `HIGH_VOL_NON_BULL` flipped from `+0.441R` (`n=34`) to `-0.546R` (`n=23`).
* **`ES QT-Q1X v1` (`+0.138R → -0.016R`, `Δ = -0.154R`):** `vol_tercile` within-regime **`-0.180R`** (mix `+0.016R`, inter `+0.012R`); `trend_bucket` within **`-0.153R`** (mix `0.000R`); `side` within **`-0.141R`** (mix `-0.006R`).
* **Conclusion:** Adding a volatility or trend filter to `QT-Specialist v2.1` would **NOT** rescue it — decay is overwhelmingly **within-regime alpha collapse**. Archive the US-index NY-session QT-breakout/iFVG line permanently and pivot future R&D to fresh markets (`2025–2026` unspent) or overnight/mean-reversion mechanisms.

---

## 18. Iteration 12 — Non-US Cash-Open Expansion v4 Stage 1 Python IS Screen (2020–2023, N_v4 = 12, 0 OOS)

> **Pre-Registered Falsification / Clean Stop:** Evaluated strictly on `2020-01-01..2023-12-31` (`< 2024-01-01` hard seal; 2019-12-31 warmup bars on FTSE100/NK225; STOXX50 begins 2020-01-02T07:00Z). **`0 / 12`** configs cleared portfolio promotion and **`0 / 36`** standalone market-trial cells passed Cross-Market Rule 0. Pre-registered gate **STOPPED** before StrategyTune TypeScript porting, `2024` WF, or `2025–2026` Locked OOS (`OOS = 0`).

Runner: [run_nonus_cash_open_v4.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/scripts/run_nonus_cash_open_v4.py) | Tests: [test_nonus_cash_open_v4_stage1.py](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/tests/test_nonus_cash_open_v4_stage1.py)  
Reports: [nonus_cash_open_v4_stage1_is.md](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/nonus_cash_open_v4_stage1_is.md) | [JSON](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/nonus_cash_open_v4_stage1_is.json)  
Registry: [experiment_registry_v4.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry_v4.jsonl) (`N_v4 = 12` `selection` rows, `split = "IS"`, **`OOS = 0`**, `0` `"deflated_sharpe_ratio"` keys). All 5 legacy immutable files (`v1`/`v2`/`v3` registries + `NAS100`/`SP500` parquets) verified byte-for-byte identical via SHA-256.

### 18.1 Stage 1 Scorecard Summary (`USD`, `$100,000.00` Start, `0.25%/leg`, `1.00%` Max Open, `2.00%` Daily Breaker)

* **Execution Invariants:** `0` overnight holds across all `36` legs (`1×` and `2×`), `0.00%` rolling 30-day inactivity breach across all `12` baskets, `0` dropped trades on top-ranked `v4_03`.
* **Data Inputs (`< 2024-01-01` verified):** `STOXX50` (`57,054` bars, live-calibrated `1.6` session spread), `FTSE100` (`91,104` bars, incl. observed Friday LSE half-days), `NK225` (`93,532` bars).

| Rank | Trial | Config | STOXX50 `1×/2×` (Tr, PY) | FTSE100 `1×/2×` (Tr, PY) | NK225 `1×/2×` (Tr, PY) | Mkts Pass | Basket `1× PF` | Basket `2× PF` | Net `1×` (`USD`) | SR `1×` | DD% `1×` | Promo |
| :---: | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | ---: | :---: | :---: | :---: |
| 1 | `v4_03` | `b2 [0.06,0.35] box_opp with_prev_close rr_2_0` | `0.763/0.570` (218, 1/4) | `0.812/0.680` (132, 1/4) | `0.969/0.731` (147, 2/4) | `0/3` | `0.827` | `0.640` | `-$11,323.48` | `-0.860` | `14.71%` | **FAIL** |
| 2 | `v4_01` | `b2 [0.06,0.35] box_opp none rr_2_0` | `0.862/0.640` (315, 1/4) | `0.753/0.686` (193, 0/4) | `0.773/0.576` (226, 0/4) | `0/3` | `0.808` | `0.634` | `-$18,677.40` | `-1.216` | `21.16%` | **FAIL** |
| 3 | `v4_09` | `b1 [0.04,0.28] box_opp none rr_2_0` | `0.733/0.568` (510, 0/4) | `0.899/0.724` (341, 0/4) | `0.853/0.638` (370, 0/4) | `0/3` | `0.810` | `0.629` | `-$32,907.87` | `-1.507` | `36.17%` | **FAIL** |
| 4 | `v4_08` | `b2 [0.06,0.35] box_mid with_ldo rr_2_0` | `0.813/0.613` (540, 0/4) | `0.745/0.596` (342, 0/4) | `0.887/0.681` (367, 1/4) | `0/3` | `0.813` | `0.626` | `-$36,642.12` | `-1.572` | `40.50%` | **FAIL** |
| 5 | `v4_10` | `b1 [0.04,0.28] box_opp with_ldo rr_2_0` | `0.677/0.510` (436, 0/4) | `0.823/0.721` (267, 0/4) | `1.022/0.776` (263, 2/4) | `0/3` | `0.794` | `0.626` | `-$28,148.16` | `-1.494` | `32.45%` | **FAIL** |
| 6 | `v4_02` | `b2 [0.06,0.35] box_opp with_ldo rr_2_0` | `0.775/0.558` (272, 0/4) | `0.760/0.717` (154, 0/4) | `0.878/0.638` (153, 1/4) | `0/3` | `0.794` | `0.616` | `-$15,688.49` | `-1.131` | `20.46%` | **FAIL** |
| 7 | `v4_11` | `b1 [0.04,0.28] box_opp with_prev_close time_eod` | `0.695/0.512` (362, 0/4) | `0.824/0.678` (226, 1/4) | `1.027/0.747` (251, 3/4) | `0/3` | `0.809` | `0.613` | `-$23,237.70` | `-1.101` | `23.62%` | **FAIL** |
| 8 | `v4_04` | `b2 [0.06,0.35] box_opp none time_eod` | `0.819/0.605` (315, 0/4) | `0.664/0.601` (193, 0/4) | `0.793/0.573` (226, 0/4) | `0/3` | `0.769` | `0.595` | `-$22,640.72` | `-1.418` | `22.94%` | **FAIL** |
| 9 | `v4_07` | `b2 [0.06,0.35] box_opp with_ldo rr_3_0` | `0.763/0.561` (272, 0/4) | `0.679/0.650` (154, 0/4) | `0.867/0.609` (153, 1/4) | `0/3` | `0.763` | `0.594` | `-$18,120.80` | `-1.294` | `22.32%` | **FAIL** |
| 10 | `v4_06` | `b2 [0.06,0.35] box_opp with_prev_close time_eod` | `0.687/0.500` (218, 0/4) | `0.762/0.640` (132, 0/4) | `0.994/0.722` (147, 2/4) | `0/3` | `0.782` | `0.592` | `-$14,490.07` | `-1.059` | `16.76%` | **FAIL** |
| 11 | `v4_05` | `b2 [0.06,0.35] box_opp with_ldo time_eod` | `0.762/0.542` (272, 0/4) | `0.677/0.635` (154, 0/4) | `0.865/0.603` (153, 1/4) | `0/3` | `0.762` | `0.579` | `-$18,308.29` | `-1.274` | `22.03%` | **FAIL** |
| 12 | `v4_12` | `b2 [0.06,0.25] box_opp with_ldo time_eod` | `0.763/0.535` (263, 0/4) | `0.691/0.599` (126, 0/4) | `0.831/0.615` (139, 0/4) | `0/3` | `0.760` | `0.568` | `-$16,836.85` | `-1.221` | `20.04%` | **FAIL** |

### 18.2 Overfitting, Timing Lift & Why It Failed
* **Overfitting (`1,043` aligned days × `12` trials):** `N_eff = 1.87` (rounded `2`, mean corr `+0.685`, max `+0.974`), **`CPCV PBO = 0.6508`** (`> 0.30` **FAIL**; `prob_oos_loss = 1.0000`, mean IS SR `-0.715`, mean OOS SR `-1.451`), **all `12 / 12` Romano-Wolf adjusted `p = 1.0000`**, best `v4_03` `PSR(N=1) = 0.0447`, `DSR(N_eff=2) = 0.0278`, `DSR(N_v4=12) = 0.0084`, `DSR(N_all=107, emp) = 0.0029` (`null = 0.0000`).
* **Diagnostic Basket Drift-Matched Baseline Lift (`v4_03`, `497` matched trades, `1,000` perms, `seed=42`):** Obs Exp `-0.0911R` vs Drift Null `-0.1178R` → Lift `+0.0266R` (`95% CI [-0.0587R, +0.1131R]`, **`p = 0.2567`**, **FAIL**). Per-market drift lift `p`: `STOXX50 0.468`, `FTSE100 0.428`, `NK225 0.196`.
* **Root Causes (Structural Falsification, Zero Retuning):**
  1. **Both raw signal and costs fail:** On `v4_03`, `1× → 2×` expectancy degraded by **`-0.1359R/t` on `STOXX50`** (`-0.1363R → -0.2721R`; `218 → 190` trades, `-12.8%`), **`-0.0863R/t` on `FTSE100`** (`-0.1030R → -0.1893R`; `132 → 106` trades, `-19.7%`), and **`-0.1177R/t` on `NK225`** (`-0.0135R → -0.1313R`; `147 → 131` trades, `-10.9%`), where doubling spread also widens `sl_points` past `max_sl_atr = 0.30` and drops `10.9%–19.7%` of borderline trades, while even drift-matched random entries lost `-0.1178R/t`. Even approximately gross of costs, `STOXX50` and `FTSE100` remain negative, and `NK225`'s best cell (`v4_11`: `1× PF 1.027`, `2× PF 0.747`, `max_year_r_share = 235.8%`) is overwhelmed by spreads.
  2. **No Cross-Market Portability:** Opening-range breakout at local cash open (`09:00 CET` / `08:00 GMT` / `09:00 JST`) does **not** carry the `2020–2023` US `S&P 500` edge — confirming the `v2` `ES` cash-open breakout was market/era-specific rather than a universal equity-index law.
* **Decision Gate Honored:** **STOP cleanly.** Do NOT port `NonUsCashOpenStrategy` to StrategyTune and do NOT touch `2024` WF or `2025–2026` Locked OOS (`OOS = 0`).

