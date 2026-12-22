// Quarterly BPQO (StrategyTune / AssemblyScript)
// Minimalist monochrome imitation of @riteshrathod/quarterly-bpqo:
// - Hollow Outer Cycle Box (#aeaeb2 solid thin border, no fill)
// - 4 Shaded Inner Quarter Boxes (Q1-Q4 in #6e6e73, stepLineWithBreaks + subtle fill,
//   alternating odd/even plot pairs so adjacent quarters never connect diagonally)
// - 5th Quarter Box (#673ab7 purple) for Friday on 4h+ (optional on intraday)
// - Auto-adapts to chart timeframe (<=5m: 90m/6h, 15m-1h: 6h/Daily, >=4h: Daily/Weekly)
// - Auto US Eastern DST (handles EDT/EST shifts automatically for PHT users)
// - Pure monochrome by default; True Open & Manipulation Sweeps available as optional toggles.

let prevBarTs: i64 = -1;
let detectedBarSec: i32 = 900;

// --- Inner cycle state ---
let curInnerCycleId: i32 = -1;
let curInnerQ: i32 = -1;
let innerQH: f64 = NaN;
let innerQL: f64 = NaN;

let cQ1High: f64 = NaN;
let cQ1Low: f64 = NaN;
let cTrueOpen: f64 = NaN;
let bullSweepBar: i32 = -1;
let bearSweepBar: i32 = -1;

// --- Outer cycle state ---
let curOuterId: i32 = -1;
let outerH: f64 = NaN;
let outerL: f64 = NaN;

function getUsEasternOffset(t: i64): i32 {
    const days: i32 = <i32>(t / 86400);
    const utcHour: i32 = <i32>((t % 86400) / 3600);
    const dow: i32 = (days + 4) % 7;

    const z: i32 = days + 719468;
    const era: i32 = (z >= 0 ? z : z - 146096) / 146097;
    const doe: i32 = z - era * 146097;
    const yoe: i32 = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const doy: i32 = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const mp: i32 = (5 * doy + 2) / 153;
    const d: i32 = doy - (153 * mp + 2) / 5 + 1;
    const m: i32 = mp + (mp < 10 ? 3 : -9);

    if (m < 3 || m > 11) return -5;
    if (m > 3 && m < 11) return -4;

    const prevSun: i32 = d - dow;
    if (m == 3) {
        if (prevSun < 8) return -5;
        if (dow == 0 && d <= 14) return utcHour >= 7 ? -4 : -5;
        return -4;
    }

    if (prevSun <= 0) return -4;
    if (dow == 0 && d <= 7) return utcHour < 6 ? -4 : -5;
    return -5;
}

function calc(ctx: Context): void {
    const t: i64 = <i64>ctx.bar.timestamp;

    // Auto-detect chart timeframe
    if (ctx.isNewBar) {
        if (prevBarTs > 0 && t > prevBarTs) {
            const diff: i32 = <i32>(t - prevBarTs);
            if (diff >= 60 && diff <= 86400) {
                if (ctx.barIndex <= 2 || diff < detectedBarSec) {
                    detectedBarSec = diff;
                }
            }
        }
        prevBarTs = t;
    }

    // Timezone offset: 0=Auto NY DST, 1=EST (-5), 2=EDT (-4)
    const tzMode: i32 = ctx.inputs.tzMode;
    let offsetHours: i32 = -5;
    if (tzMode == 0) offsetHours = getUsEasternOffset(t);
    else if (tzMode == 1) offsetHours = -5;
    else offsetHours = -4;

    // Shift NY time forward by 6h so 18:00 NY = 00:00 of the Quarterly Trading Day
    const shiftedSec: i64 = t + <i64>offsetHours * 3600 + 21600;
    const qtDay: i32 = <i32>(shiftedSec / 86400);
    const secInQtDay: i32 = <i32>(shiftedSec % 86400);
    const qtDow: i32 = (qtDay + 4) % 7; // 1=Mon..5=Fri
    const qtWeek: i32 = (qtDay + 3) / 7;

    // Resolve cycle mode:
    // 0 = Auto (<=5m: 90m/6h, 15m-1h: 6h/Daily, >=4h: Daily/Weekly)
    // 1 = 90m Inner / 6h Session Outer
    // 2 = 6h Session Inner / Daily Outer
    // 3 = Daily Inner (Mon-Fri) / Weekly Outer
    let activeMode: i32 = ctx.inputs.cycleMode;
    if (activeMode == 0) {
        if (detectedBarSec <= 300) activeMode = 1;
        else if (detectedBarSec <= 3600) activeMode = 2;
        else activeMode = 3;
    }

    let innerCycleId: i32 = qtDay;
    let innerQ: i32 = secInQtDay / 21600;
    let outerId: i32 = qtDay;

    if (activeMode == 1) {
        innerCycleId = <i32>(shiftedSec / 21600);
        innerQ = <i32>((shiftedSec % 21600) / 5400);
        outerId = innerCycleId;
    } else if (activeMode == 2) {
        innerCycleId = qtDay;
        innerQ = secInQtDay / 21600;
        outerId = qtDay;
    } else {
        innerCycleId = qtWeek;
        innerQ = qtDow - 1;
        if (innerQ < 0) innerQ = 0;
        outerId = qtWeek;
    }

    const isFifthQuarterDay: bool = (qtDow == 5);
    const open: f64 = ctx.bar.open;
    const high: f64 = ctx.bar.high;
    const low: f64 = ctx.bar.low;

    // --- Inner Cycle ---
    if (ctx.isNewBar && innerCycleId != curInnerCycleId) {
        curInnerCycleId = innerCycleId;
        curInnerQ = innerQ;
        innerQH = high;
        innerQL = low;
        cQ1High = NaN;
        cQ1Low = NaN;
        cTrueOpen = NaN;
        bullSweepBar = -1;
        bearSweepBar = -1;
    } else if (ctx.isNewBar && innerQ != curInnerQ) {
        curInnerQ = innerQ;
        innerQH = high;
        innerQL = low;
    } else {
        if (isNaN(innerQH) || high > innerQH) innerQH = high;
        if (isNaN(innerQL) || low < innerQL) innerQL = low;
    }

    if (innerQ == 0) {
        if (isNaN(cQ1High) || high > cQ1High) cQ1High = high;
        if (isNaN(cQ1Low) || low < cQ1Low) cQ1Low = low;
    } else if (innerQ <= 3) {
        if (isNaN(cTrueOpen) && innerQ == 1) {
            cTrueOpen = open;
        }
        if ((innerQ == 1 || innerQ == 2) && !isNaN(cQ1High) && !isNaN(cQ1Low)) {
            if (bullSweepBar == -1 && low < cQ1Low) bullSweepBar = ctx.barIndex;
            if (bearSweepBar == -1 && high > cQ1High) bearSweepBar = ctx.barIndex;
        }
    }

    // --- Outer Cycle ---
    if (ctx.isNewBar && outerId != curOuterId) {
        curOuterId = outerId;
        outerH = high;
        outerL = low;
    } else {
        if (isNaN(outerH) || high > outerH) outerH = high;
        if (isNaN(outerL) || low < outerL) outerL = low;
    }

    // --- Plot Assignments ---
    const boxMode: i32 = ctx.inputs.boxMode; // 0=All Q1-Q4, 1=Q1 Only
    const showInner: bool = ctx.inputs.showInnerBoxes == 1;
    const showOuter: bool = ctx.inputs.showOuterBoxes == 1;
    const showQ5: bool = ctx.inputs.showFifthQuarter == 1;

    // 1. Shaded Inner Quarter Boxes (monochrome #6e6e73, alternating pairs to avoid diagonal joins)
    if (showInner && !isNaN(innerQH) && !isNaN(innerQL)) {
        const useQ5Purple: bool = showQ5 && ((activeMode == 3 && innerQ == 4) || (ctx.inputs.highlightFridayInner == 1 && isFifthQuarterDay));
        if (useQ5Purple) {
            ctx.plots.q5High = innerQH;
            ctx.plots.q5Low = innerQL;
        } else if (boxMode == 1) {
            if (innerQ == 0) {
                ctx.plots.innerOddHigh = innerQH;
                ctx.plots.innerOddLow = innerQL;
            }
        } else {
            if (innerQ == 0 || innerQ == 2) {
                ctx.plots.innerOddHigh = innerQH;
                ctx.plots.innerOddLow = innerQL;
            } else if (innerQ == 1 || innerQ == 3) {
                ctx.plots.innerEvenHigh = innerQH;
                ctx.plots.innerEvenLow = innerQL;
            }
        }
    }

    // 2. Hollow Outer Cycle Box (#aeaeb2 thin solid border, no fill)
    if (showOuter && !isNaN(outerH) && !isNaN(outerL)) {
        if ((outerId & 1) == 0) {
            ctx.plots.outerEvenHigh = outerH;
            ctx.plots.outerEvenLow = outerL;
        } else {
            ctx.plots.outerOddHigh = outerH;
            ctx.plots.outerOddLow = outerL;
        }
    }

    // 3. Optional True Open (OFF by default for pure monochrome)
    if (ctx.inputs.showTrueOpen == 1 && innerQ >= 1 && innerQ <= 3 && !isNaN(cTrueOpen)) {
        ctx.plots.trueOpen = cTrueOpen;
        let biasColor: i32 = 0;
        if (ctx.inputs.colorTrueOpenBySweep == 1) {
            if (bullSweepBar != -1 && bearSweepBar == -1) biasColor = 1;
            else if (bearSweepBar != -1 && bullSweepBar == -1) biasColor = 2;
        }
        ctx.plots.trueOpenColor = biasColor;
    }

    // 4. Optional Manipulation Sweep Markers (OFF by default)
    if (ctx.inputs.showSweeps == 1) {
        if (bullSweepBar == ctx.barIndex) ctx.plots.bullSweep = low;
        if (bearSweepBar == ctx.barIndex) ctx.plots.bearSweep = high;
    }
}
