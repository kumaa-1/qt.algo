# QT-Specialist v2.1 — Institutional Validation Upgrade Audit (`2020–2024`)

- **New Selection Trials:** `0` (all 3 registries verified byte-for-byte unchanged)
- **Locked OOS (`2025–2026`):** `100% SEALED` (`oos_runs = 0` on `v1`, `v2`, `v3`)
- **Currency:** `USD` (`$100,000` starting balance, `0.50%/leg`, `1×` costs)

## 1. Effective Trials, CPCV / PBO & Romano-Wolf (`QT-Dual v2` IS `2020–2023`)

| Matrix | Raw `N` | `N_eff` | Mean Corr | CPCV PBO | P(OOS Loss) | Mean IS→OOS SR | Top Trial (Raw p / RW p) |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- |
| `v2_es_q1x_only` | 8 | 1.74 | 0.700 | 0.087 | 0.028 | 1.25→1.11 | `q1x_02_with_tdo` (0.003 / 0.017) |
| `v2_es_all_17` | 17 | 3.75 | 0.302 | 0.071 | 0.028 | 1.25→1.11 | `q1x_02_with_tdo` (0.003 / 0.046) |
| `v2_combined_nq_es_all_17` | 17 | 3.76 | 0.303 | 0.226 | 0.234 | 0.75→0.28 | `q1x_02_with_tdo` (0.060 / 0.442) |

## 2. PSR, MinTRL & `N_eff`-Adjusted DSR (`QT-Specialist v2.1`, `2020–2024` Real Ticks)

| Broker | Leg | SR (Ann) | Skew / Kurt | PSR (`N=1`) | MinTRL (`N=1`) | DSR (`N_eff`) | DSR (`N_v2=17`) | DSR (Pooled `N=87`) |
| :--- | :--- | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| icmarkets | `combined` | 1.365 | +2.65 / 16.6 | 0.9997 | 1.17y | 0.9886 | 0.9185 | 0.2767 |
| icmarkets | `es_q1x_v1` | 0.721 | +1.20 / 6.9 | 0.9539 | 4.94y | 0.7212 | 0.4116 | 0.0202 |
| icmarkets | `nq_amdx_v8` | 1.129 | +5.17 / 39.0 | 0.9991 | 1.45y | 0.9654 | 0.8054 | 0.0975 |
| pepperstone | `combined` | 1.103 | +2.54 / 14.9 | 0.9969 | 1.87y | 0.9418 | 0.7612 | 0.1092 |
| pepperstone | `es_q1x_v1` | 0.523 | +1.18 / 6.9 | 0.8875 | 9.51y | 0.5492 | 0.2483 | 0.0063 |
| pepperstone | `nq_amdx_v8` | 0.967 | +5.11 / 36.9 | 0.9952 | 2.09y | 0.9084 | 0.6564 | 0.0454 |

## 3. Random-Entry Timing Baseline Lift (`1,000` perms, week-clustered 95% CI, `2020–2024`)

| Series | Matched | Obs Exp R | Obs PF | 50/50 Null Exp R | 50/50 Lift R [95% CI] | 50/50 p | Drift Null Exp R | Drift Lift R [95% CI] | Drift p |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: |
| `es_q1x_py_1x` | 354/354 | +0.122 | 1.283 | -0.028 | +0.153 [+0.051, +0.248] | 0.0020 | +0.012 | +0.115 [+0.015, +0.215] | 0.0230 |
| `es_q1x_st_ic_1x` | 357/357 | +0.099 | 1.220 | -0.033 | +0.132 [+0.024, +0.232] | 0.0120 | +0.003 | +0.095 [-0.003, +0.203] | 0.0420 |
| `nq_v8_py_1x` | 168/168 | +0.441 | 1.936 | -0.023 | +0.457 [+0.198, +0.718] | 0.0010 | -0.033 | +0.473 [+0.217, +0.736] | 0.0010 |
| `nq_v8_st_ic_1x` | 172/172 | +0.402 | 1.841 | -0.013 | +0.412 [+0.159, +0.703] | 0.0010 | -0.037 | +0.440 [+0.174, +0.701] | 0.0010 |

## 4. Fat-Tail & Block-Bootstrap Prop MC (`10,000` paths, `0.50%/leg`, `2020–2024`)

| Broker | Preset | Stress | `500d` Pass / Blow / fBlow (G4) | `1000d` Pass / Blow / fBlow (G4) |
| :--- | :--- | :--- | :---: | :---: |
| icmarkets | `ftmo_strict` | `iid` | 78.1% / 5.4% / 9.3% (FAIL) | 93.2% / 6.2% / 9.4% (PASS) |
| icmarkets | `ftmo_strict` | `block10` | 76.7% / 2.5% / 5.0% (FAIL) | 95.6% / 3.2% / 4.9% (PASS) |
| icmarkets | `ftmo_strict` | `block20_t35` | 70.5% / 1.8% / 4.4% (FAIL) | 94.5% / 2.5% / 4.2% (PASS) |
| icmarkets | `ftmo_swing` | `iid` | 73.4% / 2.1% / 8.9% (FAIL) | 95.8% / 2.5% / 8.9% (PASS) |
| icmarkets | `ftmo_swing` | `block10_t35` | 69.4% / 0.6% / 5.0% (FAIL) | 96.8% / 0.9% / 4.9% (PASS) |
| icmarkets | `fundednext_2step` | `iid` | 79.3% / 2.2% / 9.3% (FAIL) | 96.4% / 2.8% / 9.2% (PASS) |
| icmarkets | `fundednext_2step` | `block10_t35` | 76.2% / 0.8% / 5.2% (FAIL) | 97.3% / 1.1% / 5.1% (PASS) |
| pepperstone | `ftmo_strict` | `iid` | 67.4% / 9.8% / 13.4% (FAIL) | 86.4% / 12.0% / 12.7% (PASS) |
| pepperstone | `ftmo_strict` | `block10` | 61.7% / 10.0% / 12.2% (FAIL) | 83.5% / 12.9% / 11.6% (FAIL) |
| pepperstone | `ftmo_strict` | `block20_t35` | 58.4% / 10.0% / 12.5% (FAIL) | 81.0% / 14.0% / 12.3% (FAIL) |
| pepperstone | `ftmo_swing` | `iid` | 60.7% / 3.8% / 13.5% (FAIL) | 89.8% / 5.5% / 12.7% (PASS) |
| pepperstone | `ftmo_swing` | `block10_t35` | 56.1% / 4.1% / 11.5% (FAIL) | 87.3% / 6.0% / 11.7% (PASS) |
| pepperstone | `fundednext_2step` | `iid` | 68.6% / 4.4% / 12.5% (FAIL) | 91.3% / 6.0% / 13.1% (PASS) |
| pepperstone | `fundednext_2step` | `block10_t35` | 63.3% / 4.5% / 11.9% (FAIL) | 88.5% / 6.6% / 11.7% (PASS) |
