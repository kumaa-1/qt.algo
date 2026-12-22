# NY AMDX + Quarterly Theory Trading Strategy (NAS100)

## Strategy Overview

* **Instrument:** NAS100
* **Active Session:** New York (NY) session only (high-volatility window)
* **Framework:** Daily AMDX structure + 90-minute Quarterly Theory cycles (applied in NY only)
* **Core Objective:** Eliminate analysis paralysis and impulse trades using a strict 5-rule binary checklist and mechanical setup grading.
* **Status:** Active Backtesting (30 to 50 trade sample)

## Excluded Tools (Do Not Use)

* No Fibonacci retracements or 0.705 OTE zones
* No waiting for extra confirmations after the M15 iFVG close
* No 90-minute cycle analysis outside the NY session
* No placing stop-losses at FVG edges

## The 5-Rule Binary Checklist

Every trade must be evaluated against these 5 YES/NO rules before execution. Rules 2, 4, and 5 are **mandatory gates**. If any mandatory gate is NO, the setup is invalid.

| \# | Rule | Requirement (YES Condition) | Mandatory Gate |
| :--- | :--- | :--- | :--- |
| 1 | NY Manipulation Window | Price is inside the NY session during a 90-minute manipulation quarter (or NY open manipulation sweep). | No |
| 2 | HTF Reaction | Price sweeps a previous session high/low OR taps an H1/H4 FVG or unmitigated liquidity level. | **Yes** |
| 3 | True Daily Open + Target | Price is on the right side of the True Daily Open (above for sells, below for buys) with a clear, unmitigated HTF level (FVG or liquidity) as the target. | No (TDO only) |
| 4 | Entry Trigger | An M15 candle closes cleanly to form an inverted Fair Value Gap (iFVG) in the trade direction. Enter immediately on close. | **Yes** |
| 5 | Risk & Invalidation | Stop-loss is placed strictly past the manipulation swing wick (max 30 to 50 pips = 30–50 NAS100 index points / 300–500 broker 0.1-ticks) and targeting the unmitigated HTF level yields at least 1:3 R:R. | **Yes** |

## Setup Grading & Execution Rules

Grade every potential setup out of 5 before clicking:

* **A+ Setup (5/5):** All 5 rules are YES. Execute immediately on the M15 iFVG close with full planned risk.
* **B Setup (4/5):** Half risk, or skip completely during prop firm evaluation recovery. The **only** rule allowed to be missed is True Daily Open alignment (an unmitigated HTF target and all mandatory gates must still be YES).
* **C Setup / Impulse Trade (3/5 or lower):** 0% risk. No trade. Log as a saved trade if tempted.

## Execution & Risk Parameters

* **Entry:** Market execution immediately on the M15 iFVG candle close.
* **Stop-Loss:** Strictly beyond the manipulation swing wick.
* **Max Stop-Loss Size:** 30 to 50 pips (`30–50` NAS100 index points / `300–500` broker `0.1`-ticks). If the manipulation wick requires a stop wider than 50 points, skip the trade and log it as `Skipped (SL > 50 pts)`.
* **Take-Profit:** Strictly the unmitigated HTF FVG or unmitigated liquidity level.
* **Minimum Risk-to-Reward:** 1:3 or higher.

## Backtesting Protocol (30 to 50 Trades)

Do not assume a theoretical win rate. Quantify real A+ vs. B probability through replay data:

1. Run 30 to 50 trades on NAS100 without modifying rules mid-sample.
2. Log these fields for every trade:
   * Date & NY Time
   * Setup Grade (`A+ 5/5`, `B 4/5`, or `Skipped (SL > 30 pips)`)
   * Direction (Long / Short)
   * Stop-Loss Size (pips)
   * R:R Achieved
   * Outcome (Win / Loss / Breakeven)
   * Max Drawdown in Pips
3. **Timeframe Refinement Rule (Review After 2 to 3 Weeks of Replay):**
   * If the 30-pip cap still produces enough A+ setups per week, keep Rule 4 on M15.
   * If M15 manipulation wicks frequently exceed 30 pips and filter out too many valid setups, keep Rules 1, 2, 3, and 5 identical and drop **Rule 4 (iFVG entry)** from **M15 to M5**.

## Notes for Antigravity (Agent Context)

When assisting with backtesting, trade journaling, scripting, or pre-trade reviews for this strategy:

* Enforce the 5-rule binary checklist strictly and flag any missing mandatory gates (Rules 2, 4, or 5) as an automatic No Trade.
* Never suggest adding OTE, Fibonacci levels, extra indicators, or additional confirmations.
* Flag any setup with a stop-loss wider than 30 pips or R:R below 1:3 as a skip.
* Separate performance metrics strictly by `A+ (5/5)` vs. `B (4/5)` to track empirical win rate and expectancy.
