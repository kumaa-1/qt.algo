# NY AMDX + Quarterly Theory — Quant Experiment Log

**Last Updated:** 2026-12-22  
**Canonical Data Splits:** IS `2020-01-01..2023-12-31` | WF `2024-01-01..2024-12-31` | **Locked OOS `2025-01-01..2026-12-20` (untouched by automated backtests/sweeps; pre-existing manual replays `LeonQT22`/`LeonQT` are dated `2025`)**  
**Experiment Registry:** [experiment_registry.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry.jsonl) (Selection trial count `N = 28`, diagnostic runs = `68`, `0` OOS runs)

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
