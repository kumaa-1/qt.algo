# QT-Specialist v2.1 — Single-Shot `2025–2026` Locked OOS & 7-Year (`2020–2026`) Audit

- **OOS Scorecard Verdict (`5%/10%` Swing Scope):** **`FAIL`**
- **Checks:** `{"oos_1x_pf_both_ge_1_15": false, "oos_broker_count_diff_le_10pct": true, "oos_es_news_zero": true, "oos_inactivity_le_5pct": true}`
- **Account Currency:** `USD` (`$100,000` start, frozen `0.50%/leg`, zero parameter changes)
- **Registries:** `v1` untouched (`OOS=0`), `v3` untouched (`OOS=0`), `v2` selection=`17` (`OOS=2` diagnostic rows)

## 1. Locked OOS (`2025-01-01..2026-12-20`) Real-Tick Performance (`USD`)

| Broker | Leg / Portfolio | Trades | WR (`1×`) | PF Raw | PF `1×` | PF `2×` | Net Raw (`USD`) | Net `1×` (`USD`) | Net `2×` (`USD`) | SR (`1×`) | DD (`1×`) | `±5m` News |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| IC Markets | `ES QT-Q1X v1` | 146 | 47.3% | 1.049 | 0.990 | 0.879 | `$+1,396.05` | `$-302.82` | `$-3,818.52` | -0.037 | 4.88% | 0 |
| IC Markets | `NQ NY-AMDX v8` | 86 | 17.4% | 0.850 | 0.810 | 0.734 | `$-3,998.81` | `$-5,262.36` | `$-7,982.52` | -0.475 | 8.95% | 5 |
| IC Markets | **Combined (`0.50%/leg`)** | 232 | 36.2% | 0.952 | 0.902 | 0.808 | `$-2,639.93` | `$-5,611.33` | `$-11,866.17` | -0.402 | 10.72% | ES=0, NQ=5 |
| Pepperstone | `ES QT-Q1X v1` | 147 | 46.9% | 0.991 | 0.935 | 0.830 | `$-259.73` | `$-1,970.03` | `$-5,509.36` | -0.243 | 7.08% | 0 |
| Pepperstone | `NQ NY-AMDX v8` | 86 | 16.3% | 0.774 | 0.736 | 0.663 | `$-5,786.80` | `$-7,071.45` | `$-9,815.76` | -0.681 | 10.29% | 4 |
| Pepperstone | **Combined (`0.50%/leg`)** | 233 | 35.6% | 0.889 | 0.841 | 0.750 | `$-6,131.08` | `$-9,135.85` | `$-15,440.16` | -0.697 | 12.79% | ES=0, NQ=4 |

## 2. Full 7-Year (`2020-01-01..2026-12-20`) Real-Tick Performance (`USD`)

| Broker | Leg / Portfolio | Trades | PF Raw | PF `1×` | PF `2×` | Net `1×` (`USD`) | SR (`1×`) | DD (`1×`) | Pos Yrs | `30d` Inact |
| :--- | :--- | :---: | :---: | :---: | :---: | ---: | ---: | ---: | :---: | :---: |
| IC Markets | `ES QT-Q1X v1` | 503 | 1.237 | 1.158 | 1.010 | `$+17,292.52` | +0.531 | 6.08% | 4/7 | 3.25% |
| IC Markets | `NQ NY-AMDX v8` | 258 | 1.545 | 1.425 | 1.209 | `$+29,181.01` | +0.700 | 6.72% | 5/7 | 57.40% |
| IC Markets | **Combined (`0.50%/leg`)** | 761 | 1.353 | 1.261 | 1.090 | `$+46,584.81` | +0.891 | 7.15% | 5/7 | 0.32% |
| Pepperstone | `ES QT-Q1X v1` | 500 | 1.169 | 1.096 | 0.958 | `$+10,730.39` | +0.331 | 6.67% | 4/7 | 3.37% |
| Pepperstone | `NQ NY-AMDX v8` | 256 | 1.429 | 1.316 | 1.114 | `$+21,811.78` | +0.541 | 8.02% | 4/7 | 58.54% |
| Pepperstone | **Combined (`0.50%/leg`)** | 756 | 1.266 | 1.180 | 1.020 | `$+32,601.65` | +0.638 | 9.45% | 4/7 | 0.30% |

## 3. 7-Year PSR / MinTRL / DSR (`2020–2026`, `0.50%/leg`, `1×` Costs)

| Broker | Leg | SR (Ann) | PSR (`N=1`) | MinTRL (`N=1`) | DSR (`N_eff=4`) | DSR (`N_v2=17`) | DSR (`N=87`) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| icmarkets | `combined` | 0.891 | 0.9949 | 2.95y | 0.8878 | 0.5850 | 0.0206 |
| icmarkets | `es_q1x_v1` | 0.531 | 0.9268 | 9.25y | 0.5661 | 0.2171 | 0.0017 |
| icmarkets | `nq_amdx_v8` | 0.700 | 0.9825 | 4.39y | 0.7560 | 0.3633 | 0.0034 |
| pepperstone | `combined` | 0.638 | 0.9642 | 6.02y | 0.6824 | 0.3072 | 0.0034 |
| pepperstone | `es_q1x_v1` | 0.331 | 0.8155 | 24.19y | 0.3525 | 0.0934 | 0.0003 |
| pepperstone | `nq_amdx_v8` | 0.541 | 0.9437 | 7.75y | 0.5821 | 0.2090 | 0.0010 |

## 4. 7-Year Block/Fat-Tail Stress Prop MC (`10,000` paths, `0.50%/leg`)

| Broker | Preset | Stress | `500d` Pass / Blow / fBlow (G4) | `1000d` Pass / Blow / fBlow (G4) |
| :--- | :--- | :--- | :---: | :---: |
| icmarkets | `ftmo_strict` | `iid` | 56.0% / 14.9% / 16.4% (FAIL) | 77.3% / 19.2% / 15.9% (FAIL) |
| icmarkets | `ftmo_strict` | `block10` | 52.5% / 10.6% / 11.8% (FAIL) | 79.1% / 14.8% / 12.0% (FAIL) |
| icmarkets | `ftmo_strict` | `block20_t35` | 49.8% / 10.6% / 11.4% (FAIL) | 75.8% / 15.3% / 11.0% (FAIL) |
| icmarkets | `ftmo_swing` | `iid` | 48.2% / 7.1% / 16.1% (FAIL) | 79.9% / 11.3% / 16.3% (FAIL) |
| icmarkets | `ftmo_swing` | `block10_t35` | 44.6% / 4.5% / 11.8% (FAIL) | 79.4% / 7.9% / 11.7% (FAIL) |
| icmarkets | `fundednext_2step` | `iid` | 57.2% / 7.0% / 16.2% (FAIL) | 84.0% / 10.3% / 15.6% (FAIL) |
| icmarkets | `fundednext_2step` | `block10_t35` | 53.2% / 4.7% / 12.0% (FAIL) | 83.4% / 7.7% / 11.6% (FAIL) |
| pepperstone | `ftmo_strict` | `iid` | 41.6% / 21.0% / 19.7% (FAIL) | 64.6% / 29.0% / 19.2% (FAIL) |
| pepperstone | `ftmo_strict` | `block10` | 39.1% / 20.2% / 17.5% (FAIL) | 61.8% / 29.2% / 17.0% (FAIL) |
| pepperstone | `ftmo_strict` | `block20_t35` | 36.6% / 22.2% / 17.8% (FAIL) | 56.4% / 33.0% / 17.8% (FAIL) |
| pepperstone | `ftmo_swing` | `iid` | 34.0% / 11.3% / 20.0% (FAIL) | 65.5% / 19.0% / 19.6% (FAIL) |
| pepperstone | `ftmo_swing` | `block10_t35` | 33.0% / 11.4% / 17.2% (FAIL) | 61.6% / 19.6% / 16.8% (FAIL) |
| pepperstone | `fundednext_2step` | `iid` | 43.2% / 11.7% / 20.4% (FAIL) | 70.8% / 18.6% / 20.3% (FAIL) |
| pepperstone | `fundednext_2step` | `block10_t35` | 40.4% / 11.7% / 17.7% (FAIL) | 66.6% / 19.6% / 17.3% (FAIL) |
