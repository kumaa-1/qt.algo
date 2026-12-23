// QT-Q1X Strategy v1 (NY Cash-Open Q1 Range Expansion)
// Strictly causal TypeScript port of 03-quant-backtester/quant_lab/strategies/qt_q1x.py.
// Zero static point constants: box gates, SL buffer, and SL bounds scale 100% off
// completed-QT-day Wilder Daily ATR(14).

type SessionBlock =
  | "ASIA"
  | "LONDON"
  | "NY_Q1"
  | "NY_AM"
  | "NY_MIDDAY"
  | "NY_PM"
  | "AFTER_HOURS";

interface SessionInfo {
  qtDayId: number;
  nyHour: number;
  nyMinute: number;
  nyMinOfDay: number;
  nyDate: string;
  quarter90m: number;
  sessionBlock: SessionBlock;
  isEodFlat: boolean;
}

interface ActiveTradeMeta {
  side: "Long" | "Short";
  entryPrice: number;
  slDist: number;
  entryQtDayId: number;
  beMoved: boolean;
}

const BOX_OPEN_START_MIN = 570; // 09:30 NY
const BAR_MINUTES = 15;
const QTY_STEP = 0.1; // Index CFD size step per StrategyTune spec
const POINT_VALUE = 1.0; // Raw index units in quote currency (USD for S&P 500)

// Official CME Equity Index US Holiday Early-Close Dates (2020-2026) from quant_lab/engine/sessions.py
const US_EARLY_CLOSE_DATES = new Set<string>([
  "2020-01-20", "2020-02-17", "2020-05-25", "2020-07-03", "2020-09-07", "2020-11-26", "2020-11-27", "2020-12-24",
  "2021-01-18", "2021-02-15", "2021-05-31", "2021-07-05", "2021-09-06", "2021-11-25", "2021-11-26", "2021-12-24",
  "2022-01-17", "2022-02-21", "2022-05-30", "2022-06-20", "2022-07-04", "2022-09-05", "2022-11-24", "2022-11-25",
  "2023-01-16", "2023-02-20", "2023-05-29", "2023-06-19", "2023-07-03", "2023-07-04", "2023-09-04", "2023-11-23", "2023-11-24",
  "2024-01-15", "2024-02-19", "2024-05-27", "2024-06-19", "2024-07-03", "2024-07-04", "2024-09-02", "2024-11-28", "2024-11-29", "2024-12-24",
  "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19", "2025-07-03", "2025-07-04", "2025-09-01", "2025-11-27", "2025-11-28", "2025-12-24",
  "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-11-27", "2026-12-24",
]);

// Official BLS Consumer Price Index (CPI) release dates at 08:30 ET (2020-2026) from quant_lab/engine/macro_calendar.py
const CPI_DATES = new Set<string>([
  "2020-01-14", "2020-02-13", "2020-03-11", "2020-04-10", "2020-05-12", "2020-06-10", "2020-07-14", "2020-08-12", "2020-09-11", "2020-10-13", "2020-11-12", "2020-12-10",
  "2021-01-13", "2021-02-10", "2021-03-10", "2021-04-13", "2021-05-12", "2021-06-10", "2021-07-13", "2021-08-11", "2021-09-14", "2021-10-13", "2021-11-10", "2021-12-10",
  "2022-01-12", "2022-02-10", "2022-03-10", "2022-04-12", "2022-05-11", "2022-06-10", "2022-07-13", "2022-08-10", "2022-09-13", "2022-10-13", "2022-11-10", "2022-12-13",
  "2023-01-12", "2023-02-14", "2023-03-14", "2023-04-12", "2023-05-10", "2023-06-13", "2023-07-12", "2023-08-10", "2023-09-13", "2023-10-12", "2023-11-14", "2023-12-12",
  "2024-01-11", "2024-02-13", "2024-03-12", "2024-04-10", "2024-05-15", "2024-06-12", "2024-07-11", "2024-08-14", "2024-09-11", "2024-10-10", "2024-11-13", "2024-12-11",
  "2025-01-15", "2025-02-12", "2025-03-12", "2025-04-10", "2025-05-13", "2025-06-11", "2025-07-15", "2025-08-12", "2025-09-11", "2025-10-24", "2025-12-18",
  "2026-01-13", "2026-02-13", "2026-03-11", "2026-04-10", "2026-05-12", "2026-06-10", "2026-07-14", "2026-08-12", "2026-09-11", "2026-10-14", "2026-11-10", "2026-12-10",
]);

// Official BLS Employment Situation (NFP) release dates at 08:30 ET (2020-2026) from quant_lab/engine/macro_calendar.py
const NFP_DATES = new Set<string>([
  "2020-01-10", "2020-02-07", "2020-03-06", "2020-04-03", "2020-05-08", "2020-06-05", "2020-07-02", "2020-08-07", "2020-09-04", "2020-10-02", "2020-11-06", "2020-12-04",
  "2021-01-08", "2021-02-05", "2021-03-05", "2021-04-02", "2021-05-07", "2021-06-04", "2021-07-02", "2021-08-06", "2021-09-03", "2021-10-08", "2021-11-05", "2021-12-03",
  "2022-01-07", "2022-02-04", "2022-03-04", "2022-04-01", "2022-05-06", "2022-06-03", "2022-07-08", "2022-08-05", "2022-09-02", "2022-10-07", "2022-11-04", "2022-12-02",
  "2023-01-06", "2023-02-03", "2023-03-10", "2023-04-07", "2023-05-05", "2023-06-02", "2023-07-07", "2023-08-04", "2023-09-01", "2023-10-06", "2023-11-03", "2023-12-08",
  "2024-01-05", "2024-02-02", "2024-03-08", "2024-04-05", "2024-05-03", "2024-06-07", "2024-07-05", "2024-08-02", "2024-09-06", "2024-10-04", "2024-11-01", "2024-12-06",
  "2025-01-10", "2025-02-07", "2025-03-07", "2025-04-04", "2025-05-02", "2025-06-06", "2025-07-03", "2025-08-01", "2025-09-05", "2025-11-20", "2025-12-16",
  "2026-01-09", "2026-02-11", "2026-03-06", "2026-04-03", "2026-05-08", "2026-06-05", "2026-07-02", "2026-08-07", "2026-09-04", "2026-10-02", "2026-11-06", "2026-12-04",
]);

// Scheduled Federal Reserve FOMC policy statement dates at 14:00 ET (2020-2026) from quant_lab/engine/macro_calendar.py
const FOMC_DATES = new Set<string>([
  "2020-01-29", "2020-04-29", "2020-06-10", "2020-07-29", "2020-09-16", "2020-11-05", "2020-12-16",
  "2021-01-27", "2021-03-17", "2021-04-28", "2021-06-16", "2021-07-28", "2021-09-22", "2021-11-03", "2021-12-15",
  "2022-01-26", "2022-03-16", "2022-05-04", "2022-06-15", "2022-07-27", "2022-09-21", "2022-11-02", "2022-12-14",
  "2023-02-01", "2023-03-22", "2023-05-03", "2023-06-14", "2023-07-26", "2023-09-20", "2023-11-01", "2023-12-13",
  "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
  "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
  "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]);

function pad2(n: number): string {
  return n < 10 ? `0${n}` : `${n}`;
}

function isAmMacroDate(nyDate: string): boolean {
  return CPI_DATES.has(nyDate) || NFP_DATES.has(nyDate);
}

function isMacroEntryBlocked(
  mode: "none" | "window_flat",
  nyDate: string,
  nyMinOfDay: number
): boolean {
  if (mode === "none") return false;
  if (isAmMacroDate(nyDate) && nyMinOfDay >= 480 && nyMinOfDay < 525) return true;
  if (FOMC_DATES.has(nyDate) && nyMinOfDay >= 810 && nyMinOfDay < 885) return true;
  return false;
}

function shouldMacroFlatten(
  mode: "none" | "window_flat",
  nyDate: string,
  nyMinOfDay: number
): boolean {
  if (mode === "none") return false;
  if (isAmMacroDate(nyDate) && nyMinOfDay >= 495 && nyMinOfDay < 525) return true;
  if (FOMC_DATES.has(nyDate) && nyMinOfDay >= 825 && nyMinOfDay < 885) return true;
  return false;
}

function isEodFlatTime(
  nyDate: string,
  nyMinOfDay: number,
  earlyCloseEod: boolean,
  normalFlatMin: number
): boolean {
  if (nyMinOfDay >= normalFlatMin && nyMinOfDay < 1080) return true;
  if (earlyCloseEod && US_EARLY_CLOSE_DATES.has(nyDate) && nyMinOfDay >= 765 && nyMinOfDay < 1080) {
    return true;
  }
  return false;
}

function civilFromDays(days: number): { y: number; m: number; d: number } {
  const z = days + 719468;
  const era = Math.floor(z / 146097);
  const doe = z - era * 146097;
  const yoe = Math.floor(
    (doe - Math.floor(doe / 1460) + Math.floor(doe / 36524) - Math.floor(doe / 146096)) / 365
  );
  const doy = doe - (365 * yoe + Math.floor(yoe / 4) - Math.floor(yoe / 100));
  const mp = Math.floor((5 * doy + 2) / 153);
  const d = doy - Math.floor((153 * mp + 2) / 5) + 1;
  const m = mp + (mp < 10 ? 3 : -9);
  const y = yoe + era * 400 + (m <= 2 ? 1 : 0);
  return { y, m, d };
}

// Exact integer calendar port of Quarterly BPQO getUsEasternOffset(t)
function getUsEasternOffset(tsSec: number): number {
  const days = Math.floor(tsSec / 86400);
  const utcHour = Math.floor((((tsSec % 86400) + 86400) % 86400) / 3600);
  const dow = (((days + 4) % 7) + 7) % 7;

  const { m, d } = civilFromDays(days);
  if (m < 3 || m > 11) return -5;
  if (m > 3 && m < 11) return -4;

  const prevSun = d - dow;
  if (m === 3) {
    if (prevSun < 8) return -5;
    if (dow === 0 && d <= 14) return utcHour >= 7 ? -4 : -5;
    return -4;
  }

  if (prevSun <= 0) return -4;
  if (dow === 0 && d <= 7) return utcHour < 6 ? -4 : -5;
  return -5;
}

function classifySessionBlock(nyMinOfDay: number): SessionBlock {
  if (nyMinOfDay >= 1080) return "ASIA";
  if (nyMinOfDay < 360) return "LONDON";
  if (nyMinOfDay < 450) return "NY_Q1";
  if (nyMinOfDay < 720) return "NY_AM";
  if (nyMinOfDay < 810) return "NY_MIDDAY";
  if (nyMinOfDay < 930) return "NY_PM";
  return "AFTER_HOURS";
}

function classifyClock(
  tsMs: number,
  earlyCloseEod: boolean,
  normalFlatMin: number
): SessionInfo {
  const tsSec = Math.floor(tsMs / 1000);
  const offset = getUsEasternOffset(tsSec);
  const nySec = tsSec + offset * 3600;
  const nyDays = Math.floor(nySec / 86400);
  const nySecInDay = ((nySec % 86400) + 86400) % 86400;
  const nyHour = Math.floor(nySecInDay / 3600);
  const nyMinute = Math.floor((nySecInDay % 3600) / 60);
  const { y, m, d } = civilFromDays(nyDays);
  const nyDate = `${y}-${pad2(m)}-${pad2(d)}`;
  const shiftedSec = nySec + 21600;
  const qtDayId = Math.floor(shiftedSec / 86400);
  const quarter90m = Math.floor((((shiftedSec % 21600) + 21600) % 21600) / 5400) + 1;
  const nyMinOfDay = nyHour * 60 + nyMinute;
  const sessionBlock = classifySessionBlock(nyMinOfDay);
  const isEodFlat = isEodFlatTime(nyDate, nyMinOfDay, earlyCloseEod, normalFlatMin);
  return { qtDayId, nyHour, nyMinute, nyMinOfDay, nyDate, quarter90m, sessionBlock, isEodFlat };
}

class SessionTracker {
  private curQtDayId: number | null = null;
  tdo: number | null = null;

  private curDayHigh: number | null = null;
  private curDayLow: number | null = null;
  private curDayClose: number | null = null;
  private prevDayClose: number | null = null;
  private d1TrCount = 0;
  private d1TrSeedSum = 0;
  private atr14D1: number | null = null;

  private rollDay(): void {
    if (this.curDayHigh !== null && this.curDayLow !== null) {
      const tr =
        this.prevDayClose === null
          ? this.curDayHigh - this.curDayLow
          : Math.max(
              this.curDayHigh - this.curDayLow,
              Math.abs(this.curDayHigh - this.prevDayClose),
              Math.abs(this.curDayLow - this.prevDayClose)
            );
      if (this.curDayClose !== null) {
        this.prevDayClose = this.curDayClose;
      }
      this.d1TrCount += 1;
      if (this.d1TrCount < 14) {
        this.d1TrSeedSum += tr;
      } else if (this.d1TrCount === 14) {
        this.d1TrSeedSum += tr;
        this.atr14D1 = this.d1TrSeedSum / 14;
      } else if (this.atr14D1 !== null) {
        this.atr14D1 = (this.atr14D1 * 13 + tr) / 14;
      }
    }

    this.tdo = null;
    this.curDayHigh = null;
    this.curDayLow = null;
    this.curDayClose = null;
  }

  update(
    tsMs: number,
    open: number,
    high: number,
    low: number,
    close: number,
    earlyCloseEod: boolean,
    normalFlatMin: number
  ): SessionInfo {
    const info = classifyClock(tsMs, earlyCloseEod, normalFlatMin);

    if (this.curQtDayId !== null && info.qtDayId !== this.curQtDayId) {
      this.rollDay();
    }
    this.curQtDayId = info.qtDayId;

    // Capture TDO on first bar at or after 00:00 NY (nyMinOfDay < 1080)
    if (info.nyMinOfDay < 1080 && this.tdo === null) {
      this.tdo = open;
    }

    if (this.curDayHigh === null || high > this.curDayHigh) this.curDayHigh = high;
    if (this.curDayLow === null || low < this.curDayLow) this.curDayLow = low;
    this.curDayClose = close;

    return info;
  }

  dailyAtr14(): number | null {
    if (this.atr14D1 !== null) return this.atr14D1;
    if (this.d1TrCount > 0) return this.d1TrSeedSum / this.d1TrCount;
    return null;
  }
}

export default class implements Script {
  private sessions = new SessionTracker();
  private hydrated = false;
  private lastProcessedBarTime = -1;
  private entryStartMin = BOX_OPEN_START_MIN + BAR_MINUTES * 2;

  private curQtDayId: number | null = null;
  private tradesToday = 0;
  private dayStartClosedPnl = 0;
  private dailyHalted = false;
  private activeTrade: ActiveTradeMeta | null = null;

  // Daily Q1 box state (exact mirror of QtQ1xStrategy)
  private boxBarCount = 0;
  private seenBoxMins = new Set<number>();
  private boxHigh: number | null = null;
  private boxLow: number | null = null;
  private boxMid = 0;
  private boxAtr = 0;
  private boxFinalized = false;
  private boxValid = false;
  private longConsumed = false;
  private shortConsumed = false;

  // Diagnostics (exported via ctx.stats.custom)
  private warmupBars = 0;
  private signals = 0;
  private longSignals = 0;
  private shortSignals = 0;
  private skippedBoxRange = 0;
  private skippedTdo = 0;
  private skippedSlTight = 0;
  private skippedSlWide = 0;
  private skippedMacro = 0;
  private skippedDailyBreaker = 0;
  private skippedDailyCap = 0;
  private skippedGap = 0;
  private skippedMinQty = 0;
  private eodFlats = 0;
  private macroFlats = 0;

  onInit(ctx: InitContext): void {
    this.entryStartMin = BOX_OPEN_START_MIN + BAR_MINUTES * ctx.inputs.boxBars;
  }

  private resetDayState(): void {
    this.tradesToday = 0;
    this.boxBarCount = 0;
    this.seenBoxMins.clear();
    this.boxHigh = null;
    this.boxLow = null;
    this.boxMid = 0;
    this.boxAtr = 0;
    this.boxFinalized = false;
    this.boxValid = false;
    this.longConsumed = false;
    this.shortConsumed = false;
  }

  private finalizeBox(ctx: Context): boolean {
    this.boxFinalized = true;
    if (
      this.boxBarCount !== ctx.inputs.boxBars ||
      this.boxHigh === null ||
      this.boxLow === null
    ) {
      this.boxValid = false;
      return false;
    }

    const atr = this.sessions.dailyAtr14();
    if (atr === null || atr <= 0) {
      this.boxValid = false;
      return false;
    }

    const q1Range = this.boxHigh - this.boxLow;
    const ratio = q1Range / atr;
    if (ratio < ctx.inputs.minBoxAtr || ratio > ctx.inputs.maxBoxAtr) {
      this.boxValid = false;
      this.skippedBoxRange += 1;
      return false;
    }

    this.boxMid = 0.5 * (this.boxHigh + this.boxLow);
    this.boxAtr = atr;
    this.boxValid = true;
    return true;
  }

  private resolveTarget(
    ctx: Context,
    side: "Long" | "Short",
    expectedEntry: number,
    slPoints: number
  ): number | null {
    const mode = ctx.inputs.exitMode;
    if (mode === "rr_1_5") {
      return side === "Long" ? expectedEntry + 1.5 * slPoints : expectedEntry - 1.5 * slPoints;
    }
    if (mode === "rr_2_0") {
      return side === "Long" ? expectedEntry + 2.0 * slPoints : expectedEntry - 2.0 * slPoints;
    }
    return null;
  }

  private checkDailyBreaker(ctx: Context): void {
    const breakerPct = ctx.inputs.dailyLossBreakerPct;
    if (breakerPct <= 0 || this.dailyHalted) return;
    const realizedPct =
      ((ctx.account.closedPnl - this.dayStartClosedPnl) / ctx.account.startingBalance) * 100;
    if (realizedPct <= -breakerPct) {
      this.dailyHalted = true;
    }
  }

  private finalizeClosedTradeIfFlat(ctx: Context): void {
    if (this.activeTrade === null) return;
    if (ctx.account.position !== 0) return;
    this.activeTrade = null;
  }

  private manageOpenPosition(ctx: Context): void {
    if (this.activeTrade === null || ctx.inputs.managementMode === "set_and_forget") return;
    const lots = ctx.account.lots;
    if (lots.length === 0) return;
    const lot = lots[0];
    const meta = this.activeTrade;
    if (meta.slDist <= 0 || meta.beMoved) return;

    const rNow =
      meta.side === "Long"
        ? (ctx.bid - meta.entryPrice) / meta.slDist
        : (meta.entryPrice - ctx.ask) / meta.slDist;

    if (rNow >= 1.0) {
      ctx.orders.setLotStops(lot.lotId, {
        slPrice: meta.entryPrice,
        tpPrice: lot.takeProfitPrice,
      });
      meta.beMoved = true;
    }
  }

  private processClosedBar(
    ctx: Context,
    barTimeMs: number,
    open: number,
    high: number,
    low: number,
    close: number,
    isWarmup: boolean
  ): void {
    if (barTimeMs === this.lastProcessedBarTime) return;
    this.lastProcessedBarTime = barTimeMs;

    const info = this.sessions.update(
      barTimeMs,
      open,
      high,
      low,
      close,
      ctx.inputs.earlyCloseEod,
      ctx.inputs.eodFlatMinNy
    );
    const nyMinOfDay = info.nyMinOfDay;

    if (this.curQtDayId !== null && info.qtDayId !== this.curQtDayId) {
      if (!isWarmup && ctx.account.position !== 0) {
        ctx.orders.closePosition();
        this.eodFlats += 1;
        this.finalizeClosedTradeIfFlat(ctx);
      }
      this.resetDayState();
      this.dayStartClosedPnl = ctx.account.closedPnl;
      this.dailyHalted = false;
    }
    this.curQtDayId = info.qtDayId;

    // 1. Accumulate causal Q1 box bars (09:30 NY, and 09:45 NY when boxBars == 2)
    if (nyMinOfDay >= BOX_OPEN_START_MIN && nyMinOfDay < this.entryStartMin) {
      if (
        (nyMinOfDay - BOX_OPEN_START_MIN) % BAR_MINUTES === 0 &&
        !this.seenBoxMins.has(nyMinOfDay)
      ) {
        this.seenBoxMins.add(nyMinOfDay);
        this.boxBarCount += 1;
        this.boxHigh = this.boxHigh === null ? high : Math.max(this.boxHigh, high);
        this.boxLow = this.boxLow === null ? low : Math.min(this.boxLow, low);
      }
      return;
    }

    // CRITICAL 24h rollover guard: QT days roll at 18:00 NY (1080); evening Asia bars
    // precede the next morning's Q1 box and MUST NEVER finalize/invalidate it.
    if (nyMinOfDay >= 1080 || nyMinOfDay < this.entryStartMin) {
      return;
    }

    if (nyMinOfDay >= ctx.inputs.entryEndMinNy) {
      if (!this.boxFinalized) {
        this.boxFinalized = true;
        this.boxValid = false;
      }
      return;
    }

    // 2. Finalize box once on the first eligible entry-window bar
    if (!this.boxFinalized) {
      if (!this.finalizeBox(ctx)) return;
    }

    if (!this.boxValid || this.boxHigh === null || this.boxLow === null) {
      return;
    }

    if (info.isEodFlat) {
      return;
    }

    // 3. Directional breakout trigger with immediate one-shot consumption per side
    let side: "Long" | "Short" | null = null;
    if (!this.longConsumed && close > this.boxHigh) {
      side = "Long";
      this.longConsumed = true;
    } else if (!this.shortConsumed && close < this.boxLow) {
      side = "Short";
      this.shortConsumed = true;
    }
    if (side === null) {
      return;
    }

    if (isWarmup) {
      return;
    }

    this.finalizeClosedTradeIfFlat(ctx);
    this.checkDailyBreaker(ctx);

    const hasOpenPosition = ctx.account.position !== 0;

    // 4. Compute bar-open executable fill estimate, SL anchor + buffer, and risk filters
    const liveSpread =
      Number.isFinite(ctx.ask) && Number.isFinite(ctx.bid) && ctx.ask >= ctx.bid
        ? ctx.ask - ctx.bid
        : 0;
    const expectedEntry =
      side === "Long" ? close + 0.5 * liveSpread : close - 0.5 * liveSpread;
    const fillEst =
      side === "Long"
        ? Number.isFinite(ctx.ask) && ctx.ask > 0
          ? ctx.ask
          : close
        : Number.isFinite(ctx.bid) && ctx.bid > 0
          ? ctx.bid
          : close;

    const anchor =
      ctx.inputs.slAnchor === "box_mid"
        ? this.boxMid
        : side === "Long"
          ? this.boxLow
          : this.boxHigh;
    const slBuf = ctx.inputs.slBufferAtr * this.boxAtr;
    const slPrice = side === "Long" ? anchor - slBuf : anchor + slBuf;
    const slPoints =
      side === "Long" ? expectedEntry - slPrice : slPrice - expectedEntry;

    if (isMacroEntryBlocked(ctx.inputs.macroBlackoutMode, info.nyDate, nyMinOfDay)) {
      this.skippedMacro += 1;
      return;
    }

    if (this.dailyHalted) {
      this.skippedDailyBreaker += 1;
      return;
    }

    if (this.tradesToday >= ctx.inputs.maxTradesPerDay) {
      this.skippedDailyCap += 1;
      return;
    }

    if (hasOpenPosition) {
      return;
    }

    if (ctx.inputs.tdoFilter === "with_tdo") {
      const tdo = this.sessions.tdo;
      const tdoOk = tdo !== null && (side === "Long" ? close > tdo : close < tdo);
      if (!tdoOk) {
        this.skippedTdo += 1;
        return;
      }
    }

    if (slPoints <= 0 || slPoints < ctx.inputs.minSlAtr * this.boxAtr) {
      this.skippedSlTight += 1;
      return;
    }

    if (slPoints > ctx.inputs.maxSlAtr * this.boxAtr) {
      this.skippedSlWide += 1;
      return;
    }

    const tpPrice = this.resolveTarget(ctx, side, expectedEntry, slPoints);

    // Gate live execution at bar t+1 open against EOD/macro flat windows and rollover
    const liveInfo = classifyClock(
      ctx.time,
      ctx.inputs.earlyCloseEod,
      ctx.inputs.eodFlatMinNy
    );
    if (
      liveInfo.qtDayId !== info.qtDayId ||
      liveInfo.isEodFlat ||
      shouldMacroFlatten(ctx.inputs.macroBlackoutMode, liveInfo.nyDate, liveInfo.nyMinOfDay)
    ) {
      this.skippedMacro += liveInfo.isEodFlat ? 0 : 1;
      return;
    }

    // Re-compute actual SL/TP distances at bar t+1 open fill estimate and skip gaps through SL/TP
    const actualSlDist = side === "Long" ? fillEst - slPrice : slPrice - fillEst;
    const tpInvalid =
      tpPrice !== null && (side === "Long" ? tpPrice <= fillEst : tpPrice >= fillEst);
    if (actualSlDist <= 0 || tpInvalid) {
      this.skippedGap += 1;
      return;
    }

    const riskUsd = ctx.account.startingBalance * (ctx.inputs.baseRiskPct / 100);
    const steps = Math.floor((riskUsd / (actualSlDist * POINT_VALUE)) / QTY_STEP + 1e-9);
    const qty = Math.round(steps) * QTY_STEP;
    if (qty < QTY_STEP - 1e-9) {
      this.skippedMinQty += 1;
      return;
    }

    const fill =
      tpPrice !== null
        ? ctx.orders.marketOrder({ side, size: qty, slPrice, tpPrice })
        : ctx.orders.marketOrder({ side, size: qty, slPrice });

    if (fill.lotIds.length > 0) {
      this.tradesToday += 1;
      this.signals += 1;
      if (side === "Long") this.longSignals += 1;
      else this.shortSignals += 1;
      const filledSlDist =
        side === "Long" ? fill.fillPrice - slPrice : slPrice - fill.fillPrice;
      this.activeTrade = {
        side,
        entryPrice: fill.fillPrice,
        slDist: filledSlDist > 0 ? filledSlDist : actualSlDist,
        entryQtDayId: info.qtDayId,
        beMoved: false,
      };
    }
  }

  onUpdate(ctx: Context): void {
    if (!this.hydrated) {
      this.hydrated = true;
      for (let bb = ctx.bars.count - 1; bb >= 1; bb--) {
        this.warmupBars += 1;
        this.processClosedBar(
          ctx,
          ctx.bars.time(bb),
          ctx.bars.open(bb),
          ctx.bars.high(bb),
          ctx.bars.low(bb),
          ctx.bars.close(bb),
          true
        );
      }
      this.tradesToday = 0;
      this.dayStartClosedPnl = ctx.account.closedPnl;
      this.dailyHalted = false;
    }

    this.finalizeClosedTradeIfFlat(ctx);
    this.checkDailyBreaker(ctx);

    // Causal flattening on every tick: EOD (15:45 normal / 12:45 early-close), pre-news macro, or unexpected rollover
    if (ctx.account.position !== 0) {
      const liveInfo = classifyClock(
        ctx.time,
        ctx.inputs.earlyCloseEod,
        ctx.inputs.eodFlatMinNy
      );
      const crossedDay =
        this.activeTrade !== null && liveInfo.qtDayId !== this.activeTrade.entryQtDayId;
      const macroFlat = shouldMacroFlatten(
        ctx.inputs.macroBlackoutMode,
        liveInfo.nyDate,
        liveInfo.nyMinOfDay
      );
      if (liveInfo.isEodFlat || macroFlat || crossedDay) {
        ctx.orders.closePosition();
        if (macroFlat) this.macroFlats += 1;
        else this.eodFlats += 1;
        this.finalizeClosedTradeIfFlat(ctx);
        if (crossedDay) {
          this.tradesToday = 0;
          this.dayStartClosedPnl = ctx.account.closedPnl;
          this.dailyHalted = false;
        }
      } else {
        this.manageOpenPosition(ctx);
      }
    }

    if (ctx.isNewBar && ctx.bars.count > 1) {
      this.processClosedBar(
        ctx,
        ctx.bars.time(1),
        ctx.bars.open(1),
        ctx.bars.high(1),
        ctx.bars.low(1),
        ctx.bars.close(1),
        false
      );
    }
  }

  onFinish(ctx: Context): void {
    if (ctx.account.position !== 0) {
      ctx.orders.closePosition();
      this.eodFlats += 1;
    }
    this.finalizeClosedTradeIfFlat(ctx);

    ctx.stats.custom.set("signals", this.signals);
    ctx.stats.custom.set("longSignals", this.longSignals);
    ctx.stats.custom.set("shortSignals", this.shortSignals);
    ctx.stats.custom.set("skippedBoxRange", this.skippedBoxRange);
    ctx.stats.custom.set("skippedTdo", this.skippedTdo);
    ctx.stats.custom.set("skippedSlTight", this.skippedSlTight);
    ctx.stats.custom.set("skippedSlWide", this.skippedSlWide);
    ctx.stats.custom.set("skippedMacro", this.skippedMacro);
    ctx.stats.custom.set("skippedDailyBreaker", this.skippedDailyBreaker);
    ctx.stats.custom.set("skippedDailyCap", this.skippedDailyCap);
    ctx.stats.custom.set("skippedGap", this.skippedGap);
    ctx.stats.custom.set("skippedMinQty", this.skippedMinQty);
    ctx.stats.custom.set("eodFlats", this.eodFlats);
    ctx.stats.custom.set("macroFlats", this.macroFlats);
    ctx.stats.custom.set("warmupBars", this.warmupBars);
  }
}
