// Key Levels + True Opens (StrategyTune / AssemblyScript)
// Minimalist Key Levels with optional Range Levels (PDH/PDL/PWH/PWL) + True Opens
// (DO, WO, TDO 00:00 NY, TNYO 07:30 NY, TWO Mon 18:00 NY) and Auto NY DST for PHT users.

// --- Daily state ---
let curDayId: i32 = -1;
let curDayOpen: f64 = NaN;
let curDayHigh: f64 = NaN;
let curDayLow: f64 = NaN;
let prevDayHigh: f64 = NaN;
let prevDayLow: f64 = NaN;

// --- True Day Open & True NY Open state ---
let cTrueDayOpen: f64 = NaN;
let cTrueNyOpen: f64 = NaN;

// --- Weekly state ---
let curWeekId: i32 = -1;
let curWeekOpen: f64 = NaN;
let curWeekHigh: f64 = NaN;
let curWeekLow: f64 = NaN;
let prevWeekHigh: f64 = NaN;
let prevWeekLow: f64 = NaN;
let cTrueWeekOpen: f64 = NaN;

// --- Monthly state ---
let curYm: i32 = -1;
let curMonthHigh: f64 = NaN;
let curMonthLow: f64 = NaN;
let prevMonthHigh: f64 = NaN;
let prevMonthLow: f64 = NaN;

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

function getYearMonth(days: i32): i32 {
    const z: i32 = days + 719468;
    const era: i32 = (z >= 0 ? z : z - 146096) / 146097;
    const doe: i32 = z - era * 146097;
    const yoe: i32 = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const y: i32 = yoe + era * 400;
    const doy: i32 = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const mp: i32 = (5 * doy + 2) / 153;
    const m: i32 = mp + (mp < 10 ? 3 : -9);
    const year: i32 = y + (m <= 2 ? 1 : 0);
    return year * 12 + m;
}

function minSinceDayOpen(localMin: i32, dayOpenMin: i32): i32 {
    let diff: i32 = localMin - dayOpenMin;
    if (diff < 0) diff += 1440;
    return diff;
}

function calc(ctx: Context): void {
    const t: i64 = <i64>ctx.bar.timestamp;

    const tzMode: i32 = ctx.inputs.tzMode;
    let offsetHours: i32 = -5;
    if (tzMode == 0) offsetHours = getUsEasternOffset(t);
    else if (tzMode == 1) offsetHours = -5;
    else if (tzMode == 2) offsetHours = -4;
    else offsetHours = ctx.inputs.customUtcOffset;

    const localSec: i64 = t + <i64>offsetHours * 3600;
    const dayOpenMin: i32 = ctx.inputs.dayOpenHour * 60 + ctx.inputs.dayOpenMin;
    const tdoTargetMin: i32 = ctx.inputs.trueDayOpenHour * 60 + ctx.inputs.trueDayOpenMin;
    const tnyoTargetMin: i32 = ctx.inputs.trueNyOpenHour * 60 + ctx.inputs.trueNyOpenMin;

    const shiftToDayStart: i64 = <i64>(1440 - dayOpenMin) * 60;
    const shiftedSec: i64 = localSec + shiftToDayStart;

    const dayId: i32 = <i32>(shiftedSec / 86400);
    const secInTradingDay: i32 = <i32>(shiftedSec % 86400);
    const minInTradingDay: i32 = secInTradingDay / 60;

    const dow: i32 = (dayId + 4) % 7;
    const weekId: i32 = (dayId + 3) / 7;
    const ym: i32 = getYearMonth(dayId);

    const open: f64 = ctx.bar.open;
    const high: f64 = ctx.bar.high;
    const low: f64 = ctx.bar.low;

    // --- Daily rollover ---
    if (ctx.isNewBar && dayId != curDayId) {
        if (curDayId != -1) {
            prevDayHigh = curDayHigh;
            prevDayLow = curDayLow;
        }
        curDayId = dayId;
        curDayOpen = open;
        curDayHigh = high;
        curDayLow = low;
        cTrueDayOpen = NaN;
        cTrueNyOpen = NaN;
    } else {
        if (isNaN(curDayHigh) || high > curDayHigh) curDayHigh = high;
        if (isNaN(curDayLow) || low < curDayLow) curDayLow = low;
    }

    const tdoOffsetMin: i32 = minSinceDayOpen(tdoTargetMin, dayOpenMin);
    if (minInTradingDay >= tdoOffsetMin && isNaN(cTrueDayOpen)) {
        cTrueDayOpen = open;
    }

    const tnyoOffsetMin: i32 = minSinceDayOpen(tnyoTargetMin, dayOpenMin);
    if (minInTradingDay >= tnyoOffsetMin && isNaN(cTrueNyOpen)) {
        cTrueNyOpen = open;
    }

    // --- Weekly rollover ---
    if (ctx.isNewBar && weekId != curWeekId) {
        if (curWeekId != -1) {
            prevWeekHigh = curWeekHigh;
            prevWeekLow = curWeekLow;
        }
        curWeekId = weekId;
        curWeekOpen = open;
        curWeekHigh = high;
        curWeekLow = low;
        cTrueWeekOpen = NaN;
    } else {
        if (isNaN(curWeekHigh) || high > curWeekHigh) curWeekHigh = high;
        if (isNaN(curWeekLow) || low < curWeekLow) curWeekLow = low;
    }

    if (dow >= 2 && isNaN(cTrueWeekOpen)) {
        cTrueWeekOpen = open;
    }

    // --- Monthly rollover ---
    if (ctx.isNewBar && ym != curYm) {
        if (curYm != -1) {
            prevMonthHigh = curMonthHigh;
            prevMonthLow = curMonthLow;
        }
        curYm = ym;
        curMonthHigh = high;
        curMonthLow = low;
    } else {
        if (isNaN(curMonthHigh) || high > curMonthHigh) curMonthHigh = high;
        if (isNaN(curMonthLow) || low < curMonthLow) curMonthLow = low;
    }

    // --- Plot Assignments ---
    const showRanges: bool = ctx.inputs.showRangeLevels == 1;

    // Opens (clean horizontal opens)
    if (ctx.inputs.showDayOpen == 1 && !isNaN(curDayOpen)) ctx.plots.dayOpen = curDayOpen;
    if (ctx.inputs.showWeekOpen == 1 && !isNaN(curWeekOpen)) ctx.plots.weekOpen = curWeekOpen;
    if (ctx.inputs.showTrueDayOpen == 1 && !isNaN(cTrueDayOpen)) ctx.plots.trueDayOpen = cTrueDayOpen;
    if (ctx.inputs.showTrueNyOpen == 1 && !isNaN(cTrueNyOpen)) ctx.plots.trueNyOpen = cTrueNyOpen;
    if (ctx.inputs.showTrueWeekOpen == 1 && !isNaN(cTrueWeekOpen)) ctx.plots.trueWeekOpen = cTrueWeekOpen;

    // Optional Previous High/Low Range Levels (gated by master showRangeLevels toggle)
    if (showRanges) {
        if (ctx.inputs.showPDH == 1 && !isNaN(prevDayHigh)) ctx.plots.pdh = prevDayHigh;
        if (ctx.inputs.showPDL == 1 && !isNaN(prevDayLow)) ctx.plots.pdl = prevDayLow;
        if (ctx.inputs.showDayEQ == 1 && !isNaN(prevDayHigh) && !isNaN(prevDayLow)) {
            ctx.plots.dayEq = (prevDayHigh + prevDayLow) * 0.5;
        }
        if (ctx.inputs.showPWH == 1 && !isNaN(prevWeekHigh)) ctx.plots.pwh = prevWeekHigh;
        if (ctx.inputs.showPWL == 1 && !isNaN(prevWeekLow)) ctx.plots.pwl = prevWeekLow;
        if (ctx.inputs.showWeekEQ == 1 && !isNaN(prevWeekHigh) && !isNaN(prevWeekLow)) {
            ctx.plots.weekEq = (prevWeekHigh + prevWeekLow) * 0.5;
        }
        if (ctx.inputs.showMonthly == 1) {
            if (!isNaN(prevMonthHigh)) ctx.plots.pmh = prevMonthHigh;
            if (!isNaN(prevMonthLow)) ctx.plots.pml = prevMonthLow;
        }
    }
}
