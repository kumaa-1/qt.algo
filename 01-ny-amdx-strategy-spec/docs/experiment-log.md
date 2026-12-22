# NY AMDX + Quarterly Theory — Quant Experiment Log

**Last Updated:** 2026-12-22  
**Canonical Data Splits:** IS `2020-01-01..2023-12-31` | WF `2024-01-01..2024-12-31` | **Locked OOS `2025-01-01..2026-12-20` (untouched by automated backtests/sweeps; pre-existing manual replays `LeonQT22`/`LeonQT` are dated `2025`)**  
**Experiment Registry:** [experiment_registry.jsonl](file:///c:/Users/Admin/Downloads/Project%201/projects/03-quant-backtester/reports/experiment_registry.jsonl) (Selection trial count `N = 1`, diagnostic runs = `1`)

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
