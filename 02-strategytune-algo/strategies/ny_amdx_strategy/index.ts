type SessionBlock =
  | "ASIA"
  | "LONDON"
  | "NY_Q1"
  | "NY_AM"
  | "NY_MIDDAY"
  | "NY_PM"
  | "AFTER_HOURS";

type LevelKind =
  | "PDH"
  | "PDL"
  | "ASIA_H"
  | "ASIA_L"
  | "LONDON_H"
  | "LONDON_L"
  | "NY_Q1_H"
  | "NY_Q1_L"
  | "NY_AM_H"
  | "NY_AM_L"
  | "H1_SWING_H"
  | "H1_SWING_L"
  | "H4_SWING_H"
  | "H4_SWING_L"
  | "H1_FVG_BULL"
  | "H1_FVG_BEAR";

type LevelSide = "HIGH" | "LOW" | "BULL_ZONE" | "BEAR_ZONE";

interface OhlcBar {
  open: number;
  high: number;
  low: number;
  close: number;
}

interface HtfLevel {
  kind: LevelKind;
  side: LevelSide;
  low: number;
  high: number;
  createdTsMs: number;
  ageBars: number;
  consumed: boolean;
  mitigated: boolean;
}

interface LtfFvg {
  dir: "BULL" | "BEAR";
  low: number;
  high: number;
  completedBarIdx: number;
  inverted: boolean;
}

interface LegState {
  active: boolean;
  earliestReactionBarIdx: number;
  latestReactionBarIdx: number;
  extremeWick: number;
  reactionKind: string;
}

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

const US_EARLY_CLOSE_DATES = new Set<string>([
  "2020-01-20", "2020-02-17", "2020-05-25", "2020-07-03", "2020-09-07", "2020-11-26", "2020-11-27", "2020-12-24",
  "2021-01-18", "2021-02-15", "2021-05-31", "2021-07-05", "2021-09-06", "2021-11-25", "2021-11-26", "2021-12-24",
  "2022-01-17", "2022-02-21", "2022-05-30", "2022-06-20", "2022-07-04", "2022-09-05", "2022-11-24", "2022-11-25",
  "2023-01-16", "2023-02-20", "2023-05-29", "2023-06-19", "2023-07-03", "2023-07-04", "2023-09-04", "2023-11-23", "2023-11-24",
  "2024-01-15", "2024-02-19", "2024-05-27", "2024-06-19", "2024-07-03", "2024-07-04", "2024-09-02", "2024-11-28", "2024-11-29", "2024-12-24",
  "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19", "2025-07-03", "2025-07-04", "2025-09-01", "2025-11-27", "2025-11-28", "2025-12-24",
  "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-11-27", "2026-12-24",
]);

function pad2(n: number): string {
  return n < 10 ? `0${n}` : `${n}`;
}

function isEodFlatTime(nyDate: string, nyMinOfDay: number, earlyCloseEod: boolean): boolean {
  if (nyMinOfDay >= 960 && nyMinOfDay < 1080) return true;
  if (earlyCloseEod && US_EARLY_CLOSE_DATES.has(nyDate) && nyMinOfDay >= 765 && nyMinOfDay < 1080) {
    return true;
  }
  return false;
}

interface ActiveTradeMeta {
  side: "Long" | "Short";
  grade: "A+" | "B";
  sessionBlock: "NY_AM" | "NY_PM";
  entryPrice: number;
  slDist: number;
  startClosedPnl: number;
  entryQtDayId: number;
  beMoved: boolean;
  partialDone: boolean;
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

function classifyClock(tsMs: number, earlyCloseEod: boolean): SessionInfo {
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
  const isEodFlat = isEodFlatTime(nyDate, nyMinOfDay, earlyCloseEod);
  return { qtDayId, nyHour, nyMinute, nyMinOfDay, nyDate, quarter90m, sessionBlock, isEodFlat };
}

function makeLevel(
  kind: LevelKind,
  side: LevelSide,
  low: number,
  high: number,
  createdTsMs: number
): HtfLevel {
  return { kind, side, low, high, createdTsMs, ageBars: 0, consumed: false, mitigated: false };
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
  private curAsiaHigh: number | null = null;
  private curAsiaLow: number | null = null;
  private curLondonHigh: number | null = null;
  private curLondonLow: number | null = null;
  private curNyQ1High: number | null = null;
  private curNyQ1Low: number | null = null;
  private curNyAmHigh: number | null = null;
  private curNyAmLow: number | null = null;

  private asiaPublished = false;
  private londonPublished = false;
  private nyQ1Published = false;
  private nyAmPublished = false;

  private pdhLvl: HtfLevel | null = null;
  private pdlLvl: HtfLevel | null = null;
  private asiaHLvl: HtfLevel | null = null;
  private asiaLLvl: HtfLevel | null = null;
  private londonHLvl: HtfLevel | null = null;
  private londonLLvl: HtfLevel | null = null;
  private nyQ1HLvl: HtfLevel | null = null;
  private nyQ1LLvl: HtfLevel | null = null;
  private nyAmHLvl: HtfLevel | null = null;
  private nyAmLLvl: HtfLevel | null = null;

  private rollDay(tsMs: number): void {
    if (this.curDayHigh !== null && this.curDayLow !== null) {
      this.pdhLvl = makeLevel("PDH", "HIGH", this.curDayHigh, this.curDayHigh, tsMs);
      this.pdlLvl = makeLevel("PDL", "LOW", this.curDayLow, this.curDayLow, tsMs);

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
    this.curAsiaHigh = null;
    this.curAsiaLow = null;
    this.curLondonHigh = null;
    this.curLondonLow = null;
    this.curNyQ1High = null;
    this.curNyQ1Low = null;
    this.curNyAmHigh = null;
    this.curNyAmLow = null;

    this.asiaPublished = false;
    this.londonPublished = false;
    this.nyQ1Published = false;
    this.nyAmPublished = false;

    this.asiaHLvl = null;
    this.asiaLLvl = null;
    this.londonHLvl = null;
    this.londonLLvl = null;
    this.nyQ1HLvl = null;
    this.nyQ1LLvl = null;
    this.nyAmHLvl = null;
    this.nyAmLLvl = null;
  }

  update(
    tsMs: number,
    open: number,
    high: number,
    low: number,
    close: number,
    earlyCloseEod: boolean
  ): SessionInfo {
    const info = classifyClock(tsMs, earlyCloseEod);

    if (this.curQtDayId !== null && info.qtDayId !== this.curQtDayId) {
      this.rollDay(tsMs);
    }
    this.curQtDayId = info.qtDayId;

    // Publish completed intraday sessions strictly before accumulating the new bar
    if (info.nyMinOfDay < 1080) {
      if (this.tdo === null) {
        this.tdo = open;
      }
      if (!this.asiaPublished && this.curAsiaHigh !== null && this.curAsiaLow !== null) {
        this.asiaPublished = true;
        this.asiaHLvl = makeLevel("ASIA_H", "HIGH", this.curAsiaHigh, this.curAsiaHigh, tsMs);
        this.asiaLLvl = makeLevel("ASIA_L", "LOW", this.curAsiaLow, this.curAsiaLow, tsMs);
      }
    }
    if (info.nyMinOfDay >= 360 && info.nyMinOfDay < 1080) {
      if (!this.londonPublished && this.curLondonHigh !== null && this.curLondonLow !== null) {
        this.londonPublished = true;
        this.londonHLvl = makeLevel("LONDON_H", "HIGH", this.curLondonHigh, this.curLondonHigh, tsMs);
        this.londonLLvl = makeLevel("LONDON_L", "LOW", this.curLondonLow, this.curLondonLow, tsMs);
      }
    }
    if (info.nyMinOfDay >= 450 && info.nyMinOfDay < 1080) {
      if (!this.nyQ1Published && this.curNyQ1High !== null && this.curNyQ1Low !== null) {
        this.nyQ1Published = true;
        this.nyQ1HLvl = makeLevel("NY_Q1_H", "HIGH", this.curNyQ1High, this.curNyQ1High, tsMs);
        this.nyQ1LLvl = makeLevel("NY_Q1_L", "LOW", this.curNyQ1Low, this.curNyQ1Low, tsMs);
      }
    }
    if (info.nyMinOfDay >= 720 && info.nyMinOfDay < 1080) {
      if (!this.nyAmPublished && this.curNyAmHigh !== null && this.curNyAmLow !== null) {
        this.nyAmPublished = true;
        this.nyAmHLvl = makeLevel("NY_AM_H", "HIGH", this.curNyAmHigh, this.curNyAmHigh, tsMs);
        this.nyAmLLvl = makeLevel("NY_AM_L", "LOW", this.curNyAmLow, this.curNyAmLow, tsMs);
      }
    }

    if (this.curDayHigh === null || high > this.curDayHigh) this.curDayHigh = high;
    if (this.curDayLow === null || low < this.curDayLow) this.curDayLow = low;
    this.curDayClose = close;

    if (info.sessionBlock === "ASIA") {
      if (this.curAsiaHigh === null || high > this.curAsiaHigh) this.curAsiaHigh = high;
      if (this.curAsiaLow === null || low < this.curAsiaLow) this.curAsiaLow = low;
    } else if (info.sessionBlock === "LONDON") {
      if (this.curLondonHigh === null || high > this.curLondonHigh) this.curLondonHigh = high;
      if (this.curLondonLow === null || low < this.curLondonLow) this.curLondonLow = low;
    } else if (info.sessionBlock === "NY_Q1") {
      if (this.curNyQ1High === null || high > this.curNyQ1High) this.curNyQ1High = high;
      if (this.curNyQ1Low === null || low < this.curNyQ1Low) this.curNyQ1Low = low;
    } else if (info.sessionBlock === "NY_AM") {
      if (this.curNyAmHigh === null || high > this.curNyAmHigh) this.curNyAmHigh = high;
      if (this.curNyAmLow === null || low < this.curNyAmLow) this.curNyAmLow = low;
    }

    return info;
  }

  activeSessionLevels(forNyPm: boolean): HtfLevel[] {
    const raw: Array<HtfLevel | null> = [
      this.pdhLvl,
      this.pdlLvl,
      this.asiaHLvl,
      this.asiaLLvl,
      this.londonHLvl,
      this.londonLLvl,
      this.nyQ1HLvl,
      this.nyQ1LLvl,
    ];
    if (forNyPm) {
      raw.push(this.nyAmHLvl, this.nyAmLLvl);
    }
    const out: HtfLevel[] = [];
    for (let i = 0; i < raw.length; i++) {
      const lvl = raw[i];
      if (lvl !== null && !lvl.consumed) out.push(lvl);
    }
    return out;
  }

  dailyAtr14(): number | null {
    if (this.atr14D1 !== null) return this.atr14D1;
    if (this.d1TrCount > 0) return this.d1TrSeedSum / this.d1TrCount;
    return null;
  }
}

class HtfAggregator {
  private h1Bucket: number | null = null;
  private curH1: OhlcBar | null = null;
  private h1Bars: OhlcBar[] = [];
  private h1Fvgs: HtfLevel[] = [];
  private h1Swings: HtfLevel[] = [];
  h1Count = 0;

  private h4Bucket: number | null = null;
  private curH4: OhlcBar | null = null;
  private h4Bars: OhlcBar[] = [];
  private h4Swings: HtfLevel[] = [];
  h4Count = 0;

  private prevH1Close: number | null = null;
  private trCount = 0;
  private trSeedSum = 0;
  private atr14: number | null = null;

  constructor(
    private readonly fractalK: number,
    private readonly minH1FvgPts: number,
    private readonly h1FvgMaxAge: number,
    private readonly h1SwingMaxAge: number,
    private readonly h4SwingMaxAge: number,
    private readonly fvgMitigationMode: string,
    private readonly htfCloseTiming: string
  ) {}

  update(
    tsMs: number,
    open: number,
    high: number,
    low: number,
    close: number,
    minH1FvgPtsOverride?: number
  ): void {
    const effMinH1 =
      minH1FvgPtsOverride !== undefined ? minH1FvgPtsOverride : this.minH1FvgPts;
    const barCloseMode = this.htfCloseTiming === "bar_close";
    const barSec = 900;
    const tsSec = Math.floor(tsMs / 1000);
    const h1Bucket = Math.floor(tsSec / 3600);
    if (this.h1Bucket === null || this.curH1 === null) {
      this.h1Bucket = h1Bucket;
      this.curH1 = { open, high, low, close };
    } else if (h1Bucket !== this.h1Bucket) {
      const closed = this.curH1;
      this.h1Bucket = h1Bucket;
      this.curH1 = { open, high, low, close };
      this.onH1Close(closed, tsMs, effMinH1);
    } else {
      if (high > this.curH1.high) this.curH1.high = high;
      if (low < this.curH1.low) this.curH1.low = low;
      this.curH1.close = close;
    }

    const secInH1 = ((tsSec % 3600) + 3600) % 3600;
    if (barCloseMode && this.curH1 !== null && secInH1 + barSec >= 3600) {
      const closed = this.curH1;
      this.h1Bucket = null;
      this.curH1 = null;
      this.onH1Close(closed, tsMs + barSec * 1000, effMinH1);
    }

    const shiftedSec = tsSec + getUsEasternOffset(tsSec) * 3600 + 21600;
    const h4Bucket = Math.floor(shiftedSec / 14400);
    if (this.h4Bucket === null || this.curH4 === null) {
      this.h4Bucket = h4Bucket;
      this.curH4 = { open, high, low, close };
    } else if (h4Bucket !== this.h4Bucket) {
      const closed = this.curH4;
      this.h4Bucket = h4Bucket;
      this.curH4 = { open, high, low, close };
      this.onH4Close(closed, tsMs);
    } else {
      if (high > this.curH4.high) this.curH4.high = high;
      if (low < this.curH4.low) this.curH4.low = low;
      this.curH4.close = close;
    }

    const secInH4 = ((shiftedSec % 14400) + 14400) % 14400;
    if (barCloseMode && this.curH4 !== null && secInH4 + barSec >= 14400) {
      const closed = this.curH4;
      this.h4Bucket = null;
      this.curH4 = null;
      this.onH4Close(closed, tsMs + barSec * 1000);
    }
  }

  private isFvgMitigated(fvg: HtfLevel, bar: OhlcBar): boolean {
    if (fvg.mitigated) return true;
    if (this.fvgMitigationMode === "close_through") {
      return fvg.side === "BULL_ZONE" ? bar.close < fvg.low : bar.close > fvg.high;
    }
    const ce = (fvg.low + fvg.high) * 0.5;
    return fvg.side === "BULL_ZONE" ? bar.low <= ce : bar.high >= ce;
  }

  private detectSwings(
    bars: OhlcBar[],
    highKind: LevelKind,
    lowKind: LevelKind,
    commitTsMs: number
  ): HtfLevel[] {
    const k = this.fractalK;
    if (bars.length < 2 * k + 1) return [];
    const idx = bars.length - 1 - k;
    const pivot = bars[idx];
    let isHigh = true;
    let isLow = true;
    for (let i = idx - k; i <= idx + k; i++) {
      if (i === idx) continue;
      if (pivot.high <= bars[i].high) isHigh = false;
      if (pivot.low >= bars[i].low) isLow = false;
    }
    const found: HtfLevel[] = [];
    if (isHigh) found.push(makeLevel(highKind, "HIGH", pivot.high, pivot.high, commitTsMs));
    if (isLow) found.push(makeLevel(lowKind, "LOW", pivot.low, pivot.low, commitTsMs));
    return found;
  }

  private updateAtr14(bar: OhlcBar): void {
    const tr =
      this.prevH1Close === null
        ? bar.high - bar.low
        : Math.max(
            bar.high - bar.low,
            Math.abs(bar.high - this.prevH1Close),
            Math.abs(bar.low - this.prevH1Close)
          );
    this.prevH1Close = bar.close;
    this.trCount += 1;
    if (this.trCount < 14) {
      this.trSeedSum += tr;
    } else if (this.trCount === 14) {
      this.trSeedSum += tr;
      this.atr14 = this.trSeedSum / 14;
    } else if (this.atr14 !== null) {
      this.atr14 = (this.atr14 * 13 + tr) / 14;
    }
  }

  private onH1Close(bar: OhlcBar, commitTsMs: number, minH1FvgPts: number): void {
    this.h1Count += 1;
    this.h1Bars.push(bar);
    const maxKeep = Math.max(10, 2 * this.fractalK + 5);
    if (this.h1Bars.length > maxKeep) this.h1Bars.shift();

    const nextFvgs: HtfLevel[] = [];
    for (let i = 0; i < this.h1Fvgs.length; i++) {
      const fvg = this.h1Fvgs[i];
      fvg.ageBars += 1;
      if (fvg.ageBars > this.h1FvgMaxAge) continue;
      if (this.isFvgMitigated(fvg, bar)) {
        fvg.mitigated = true;
        continue;
      }
      nextFvgs.push(fvg);
    }
    this.h1Fvgs = nextFvgs;

    const nextSwings: HtfLevel[] = [];
    for (let i = 0; i < this.h1Swings.length; i++) {
      const sw = this.h1Swings[i];
      sw.ageBars += 1;
      if (sw.ageBars > this.h1SwingMaxAge || sw.consumed) continue;
      nextSwings.push(sw);
    }
    this.h1Swings = nextSwings;

    const len = this.h1Bars.length;
    if (len >= 3) {
      const b3 = this.h1Bars[len - 3];
      const b1 = this.h1Bars[len - 1];
      if (b3.high < b1.low && b1.low - b3.high >= minH1FvgPts) {
        this.h1Fvgs.push(makeLevel("H1_FVG_BULL", "BULL_ZONE", b3.high, b1.low, commitTsMs));
      }
      if (b3.low > b1.high && b3.low - b1.high >= minH1FvgPts) {
        this.h1Fvgs.push(makeLevel("H1_FVG_BEAR", "BEAR_ZONE", b1.high, b3.low, commitTsMs));
      }
    }

    const swings = this.detectSwings(this.h1Bars, "H1_SWING_H", "H1_SWING_L", commitTsMs);
    for (let i = 0; i < swings.length; i++) this.h1Swings.push(swings[i]);

    this.updateAtr14(bar);
  }

  private onH4Close(bar: OhlcBar, commitTsMs: number): void {
    this.h4Count += 1;
    this.h4Bars.push(bar);
    const maxKeep = Math.max(10, 2 * this.fractalK + 5);
    if (this.h4Bars.length > maxKeep) this.h4Bars.shift();

    const nextSwings: HtfLevel[] = [];
    for (let i = 0; i < this.h4Swings.length; i++) {
      const sw = this.h4Swings[i];
      sw.ageBars += 1;
      if (sw.ageBars > this.h4SwingMaxAge || sw.consumed) continue;
      nextSwings.push(sw);
    }
    this.h4Swings = nextSwings;

    // Explicit spec rule: H4 detects fractal swings only, never H4 FVGs.
    const swings = this.detectSwings(this.h4Bars, "H4_SWING_H", "H4_SWING_L", commitTsMs);
    for (let i = 0; i < swings.length; i++) this.h4Swings.push(swings[i]);
  }

  activeH1Fvgs(): HtfLevel[] {
    const out: HtfLevel[] = [];
    for (let i = 0; i < this.h1Fvgs.length; i++) {
      if (!this.h1Fvgs[i].mitigated) out.push(this.h1Fvgs[i]);
    }
    return out;
  }

  activeSwings(): HtfLevel[] {
    const out: HtfLevel[] = [];
    for (let i = 0; i < this.h1Swings.length; i++) {
      if (!this.h1Swings[i].consumed) out.push(this.h1Swings[i]);
    }
    for (let i = 0; i < this.h4Swings.length; i++) {
      if (!this.h4Swings[i].consumed) out.push(this.h4Swings[i]);
    }
    return out;
  }

  atr14H1(): number | null {
    return this.atr14;
  }
}

function isReactionSourceAllowed(mode: string, kind: LevelKind): boolean {
  if (mode === "all") return true;
  if (mode === "no_swings") {
    return (
      kind !== "H1_SWING_H" &&
      kind !== "H1_SWING_L" &&
      kind !== "H4_SWING_H" &&
      kind !== "H4_SWING_L"
    );
  }
  if (mode === "sessions_h1fvg") {
    return (
      kind === "ASIA_H" ||
      kind === "ASIA_L" ||
      kind === "LONDON_H" ||
      kind === "LONDON_L" ||
      kind === "NY_Q1_H" ||
      kind === "NY_Q1_L" ||
      kind === "NY_AM_H" ||
      kind === "NY_AM_L" ||
      kind === "H1_FVG_BULL" ||
      kind === "H1_FVG_BEAR"
    );
  }
  if (mode === "sessions_only") {
    return (
      kind === "PDH" ||
      kind === "PDL" ||
      kind === "ASIA_H" ||
      kind === "ASIA_L" ||
      kind === "LONDON_H" ||
      kind === "LONDON_L" ||
      kind === "NY_Q1_H" ||
      kind === "NY_Q1_L" ||
      kind === "NY_AM_H" ||
      kind === "NY_AM_L"
    );
  }
  if (mode === "core_qt") {
    return (
      kind === "LONDON_H" ||
      kind === "LONDON_L" ||
      kind === "NY_Q1_H" ||
      kind === "NY_Q1_L" ||
      kind === "NY_AM_H" ||
      kind === "NY_AM_L" ||
      kind === "H1_FVG_BULL" ||
      kind === "H1_FVG_BEAR"
    );
  }
  return true;
}

function emptyLeg(): LegState {
  return {
    active: false,
    earliestReactionBarIdx: -1,
    latestReactionBarIdx: -1,
    extremeWick: NaN,
    reactionKind: "",
  };
}

export default class implements Script {
  private sessions = new SessionTracker();
  private htf!: HtfAggregator;
  private hydrated = false;
  private lastProcessedBarTime = -1;
  private barIdx = -1;
  private curQtDayId: number | null = null;
  private tradesToday = 0;
  private dayStartClosedPnl = 0;
  private dailyHalted = false;
  private activeTrade: ActiveTradeMeta | null = null;

  private recentLtfBars: OhlcBar[] = [];
  private ltfFvgs: LtfFvg[] = [];
  private longLeg: LegState = emptyLeg();
  private shortLeg: LegState = emptyLeg();

  // Diagnostics & custom stats
  private warmupBars = 0;
  private aplusTrades = 0;
  private aplusWins = 0;
  private bTrades = 0;
  private bWins = 0;
  private nyAmTrades = 0;
  private nyPmTrades = 0;
  private skippedSl = 0;
  private skippedRr = 0;
  private skippedTarget = 0;
  private skippedDailyCap = 0;
  private skippedDailyBreaker = 0;
  private skippedBDisabled = 0;
  private eodFlats = 0;

  onInit(ctx: InitContext): void {
    this.htf = new HtfAggregator(
      ctx.inputs.fractalK,
      ctx.inputs.minH1FvgPts,
      ctx.inputs.h1FvgMaxAge,
      ctx.inputs.h1SwingMaxAge,
      ctx.inputs.h4SwingMaxAge,
      ctx.inputs.fvgMitigationMode,
      ctx.inputs.htfCloseTiming
    );
  }

  private resolveSlBuffer(ctx: Context, refPrice: number): number {
    if (ctx.inputs.scaleMode === "daily_atr") {
      const d1 = this.sessions.dailyAtr14();
      if (d1 !== null && d1 > 0) return d1 * ctx.inputs.slBufferAtrMult;
    } else if (ctx.inputs.scaleMode === "pct_price") {
      return refPrice * ctx.inputs.slBufferPct;
    }
    return ctx.inputs.slBufferPts;
  }

  private resolveMinSl(ctx: Context, refPrice: number): number {
    if (ctx.inputs.scaleMode === "daily_atr") {
      const d1 = this.sessions.dailyAtr14();
      if (d1 !== null && d1 > 0) return d1 * ctx.inputs.minSlAtrMult;
    } else if (ctx.inputs.scaleMode === "pct_price") {
      return refPrice * ctx.inputs.minSlPct;
    }
    return ctx.inputs.minSlPoints;
  }

  private resolveMinH1Fvg(ctx: Context, refPrice: number): number {
    if (ctx.inputs.scaleMode === "daily_atr") {
      const d1 = this.sessions.dailyAtr14();
      if (d1 !== null && d1 > 0) return d1 * ctx.inputs.minH1FvgAtrMult;
    } else if (ctx.inputs.scaleMode === "pct_price") {
      return refPrice * ctx.inputs.minH1FvgPct;
    }
    return ctx.inputs.minH1FvgPts;
  }

  private resolveMinLtfFvg(ctx: Context, refPrice: number): number {
    if (ctx.inputs.scaleMode === "daily_atr") {
      const d1 = this.sessions.dailyAtr14();
      if (d1 !== null && d1 > 0) return d1 * ctx.inputs.minLtfFvgAtrMult;
    } else if (ctx.inputs.scaleMode === "pct_price") {
      return refPrice * ctx.inputs.minLtfFvgPct;
    }
    return ctx.inputs.minLtfFvgPts;
  }

  private resetLeg(leg: LegState): void {
    leg.active = false;
    leg.earliestReactionBarIdx = -1;
    leg.latestReactionBarIdx = -1;
    leg.extremeWick = NaN;
    leg.reactionKind = "";
  }

  private finalizeClosedTradeIfFlat(ctx: Context): void {
    if (this.activeTrade === null) return;
    if (ctx.account.position !== 0) return;

    const pnl = ctx.account.closedPnl - this.activeTrade.startClosedPnl;
    if (this.activeTrade.grade === "A+") {
      this.aplusTrades += 1;
      if (pnl > 0) this.aplusWins += 1;
    } else {
      this.bTrades += 1;
      if (pnl > 0) this.bWins += 1;
    }
    if (this.activeTrade.sessionBlock === "NY_AM") this.nyAmTrades += 1;
    else this.nyPmTrades += 1;

    this.activeTrade = null;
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

  private manageOpenPosition(ctx: Context): void {
    if (this.activeTrade === null || ctx.inputs.managementMode === "set_and_forget") return;
    const lots = ctx.account.lots;
    if (lots.length === 0) return;
    const lot = lots[0];
    const meta = this.activeTrade;
    if (meta.slDist <= 0) return;

    const rNow =
      meta.side === "Long"
        ? (ctx.bid - meta.entryPrice) / meta.slDist
        : (meta.entryPrice - ctx.ask) / meta.slDist;

    const mode = ctx.inputs.managementMode;
    if ((mode === "be_1r" || mode === "be_1_5r") && !meta.beMoved) {
      const thresh = mode === "be_1r" ? 1.0 : 1.5;
      if (rNow >= thresh) {
        ctx.orders.setLotStops(lot.lotId, {
          slPrice: meta.entryPrice,
          tpPrice: lot.takeProfitPrice,
        });
        meta.beMoved = true;
      }
    } else if (mode === "partial_2r_be" && !meta.partialDone && rNow >= 2.0) {
      const half = Math.floor(lot.quantity * 5 + 1e-9) / 10;
      if (half >= 0.1 - 1e-9 && lot.quantity - half >= 0.1 - 1e-9) {
        ctx.orders.closeLot(lot.lotId, half);
      }
      ctx.orders.setLotStops(lot.lotId, {
        slPrice: meta.entryPrice,
        tpPrice: lot.takeProfitPrice,
      });
      meta.partialDone = true;
      meta.beMoved = true;
    }
  }

  private findInnermostInversion(
    dir: "BULL" | "BEAR",
    leg: LegState,
    closePrice: number,
    lookback: number
  ): LtfFvg | null {
    for (let i = this.ltfFvgs.length - 1; i >= 0; i--) {
      const f = this.ltfFvgs[i];
      if (f.dir !== dir || f.inverted) continue;
      if (f.completedBarIdx >= this.barIdx) continue;
      if (f.completedBarIdx < leg.earliestReactionBarIdx - 2) continue;
      if (this.barIdx - f.completedBarIdx > lookback) continue;
      if (dir === "BEAR" && closePrice > f.high) return f;
      if (dir === "BULL" && closePrice < f.low) return f;
    }
    return null;
  }

  private markInvertedFvgs(closePrice: number): void {
    for (let i = 0; i < this.ltfFvgs.length; i++) {
      const f = this.ltfFvgs[i];
      if (f.inverted || f.completedBarIdx >= this.barIdx) continue;
      if (f.dir === "BEAR" && closePrice > f.high) f.inverted = true;
      else if (f.dir === "BULL" && closePrice < f.low) f.inverted = true;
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
    this.barIdx += 1;

    const info = this.sessions.update(
      barTimeMs,
      open,
      high,
      low,
      close,
      ctx.inputs.earlyCloseEod
    );
    this.htf.update(barTimeMs, open, high, low, close, this.resolveMinH1Fvg(ctx, close));

    if (this.curQtDayId !== null && info.qtDayId !== this.curQtDayId) {
      if (!isWarmup && ctx.account.position !== 0) {
        ctx.orders.closePosition();
        this.eodFlats += 1;
        this.finalizeClosedTradeIfFlat(ctx);
      }
      this.tradesToday = 0;
      this.dayStartClosedPnl = ctx.account.closedPnl;
      this.dailyHalted = false;
      this.resetLeg(this.longLeg);
      this.resetLeg(this.shortLeg);
    }
    this.curQtDayId = info.qtDayId;

    // Expire stale directional legs and extend active manipulation wicks
    const reactionLookback = ctx.inputs.reactionLookbackBars;
    if (this.longLeg.active) {
      if (this.barIdx - this.longLeg.latestReactionBarIdx > reactionLookback) {
        this.resetLeg(this.longLeg);
      } else if (low < this.longLeg.extremeWick) {
        this.longLeg.extremeWick = low;
      }
    }
    if (this.shortLeg.active) {
      if (this.barIdx - this.shortLeg.latestReactionBarIdx > reactionLookback) {
        this.resetLeg(this.shortLeg);
      } else if (high > this.shortLeg.extremeWick) {
        this.shortLeg.extremeWick = high;
      }
    }

    // Rule 2: HTF reaction detection & liquidity consumption
    const pool: HtfLevel[] = [];
    const sessLvls = this.sessions.activeSessionLevels(
      info.sessionBlock === "NY_MIDDAY" || info.sessionBlock === "NY_PM"
    );
    const swingLvls = this.htf.activeSwings();
    const h1Fvgs = this.htf.activeH1Fvgs();
    for (let i = 0; i < sessLvls.length; i++) pool.push(sessLvls[i]);
    for (let i = 0; i < swingLvls.length; i++) pool.push(swingLvls[i]);
    for (let i = 0; i < h1Fvgs.length; i++) pool.push(h1Fvgs[i]);

    const inNySessionWindow = info.sessionBlock === "NY_AM" || info.sessionBlock === "NY_PM";
    const is24hConsumption = ctx.inputs.liquidityConsumptionMode === "24h";
    const inReactionWindow = is24hConsumption
      ? inNySessionWindow || info.sessionBlock === "NY_Q1"
      : inNySessionWindow;
    const consumeAllowed = is24hConsumption || inNySessionWindow;

    let bullKind: string | null = null;
    let bearKind: string | null = null;
    const reactMode = ctx.inputs.reactionSourceMode;
    for (let i = 0; i < pool.length; i++) {
      const lvl = pool[i];
      const allowedReact = isReactionSourceAllowed(reactMode, lvl.kind);
      if (lvl.side === "LOW") {
        if (low < lvl.low) {
          if (consumeAllowed) lvl.consumed = true;
          if (inReactionWindow && allowedReact && bullKind === null) bullKind = lvl.kind;
        }
      } else if (lvl.side === "HIGH") {
        if (high > lvl.high) {
          if (consumeAllowed) lvl.consumed = true;
          if (inReactionWindow && allowedReact && bearKind === null) bearKind = lvl.kind;
        }
      } else if (lvl.side === "BULL_ZONE") {
        if (
          inReactionWindow &&
          allowedReact &&
          low <= lvl.high &&
          high >= lvl.low &&
          bullKind === null
        ) {
          bullKind = lvl.kind;
        }
      } else if (lvl.side === "BEAR_ZONE") {
        if (
          inReactionWindow &&
          allowedReact &&
          high >= lvl.low &&
          low <= lvl.high &&
          bearKind === null
        ) {
          bearKind = lvl.kind;
        }
      }
    }

    if (bullKind !== null) {
      if (!this.longLeg.active) {
        this.longLeg.active = true;
        this.longLeg.earliestReactionBarIdx = this.barIdx;
        this.longLeg.latestReactionBarIdx = this.barIdx;
        this.longLeg.extremeWick = low;
        this.longLeg.reactionKind = bullKind;
      } else {
        this.longLeg.latestReactionBarIdx = this.barIdx;
        if (low < this.longLeg.extremeWick) this.longLeg.extremeWick = low;
      }
    }

    if (bearKind !== null) {
      if (!this.shortLeg.active) {
        this.shortLeg.active = true;
        this.shortLeg.earliestReactionBarIdx = this.barIdx;
        this.shortLeg.latestReactionBarIdx = this.barIdx;
        this.shortLeg.extremeWick = high;
        this.shortLeg.reactionKind = bearKind;
      } else {
        this.shortLeg.latestReactionBarIdx = this.barIdx;
        if (high > this.shortLeg.extremeWick) this.shortLeg.extremeWick = high;
      }
    }

    // Rule 1 & Rule 4: innermost opposing iFVG trigger
    const inEntryWindow =
      (info.sessionBlock === "NY_AM" &&
        ctx.inputs.tradeNyAm &&
        info.nyMinOfDay >= ctx.inputs.nyAmEntryStartMin) ||
      (info.sessionBlock === "NY_PM" &&
        ctx.inputs.tradeNyPm &&
        info.nyMinOfDay < ctx.inputs.nyPmEntryEndMin);

    if (!isWarmup) {
      this.finalizeClosedTradeIfFlat(ctx);
      this.checkDailyBreaker(ctx);
    }

    if (!isWarmup && inEntryWindow && !info.isEodFlat && ctx.account.position === 0) {
      const liveInfo = classifyClock(ctx.time, ctx.inputs.earlyCloseEod);
      if (!liveInfo.isEodFlat && liveInfo.qtDayId === info.qtDayId) {
        const fvgLookback = ctx.inputs.manipulationFvgLookbackBars;
        const longInv = this.longLeg.active
          ? this.findInnermostInversion("BEAR", this.longLeg, close, fvgLookback)
          : null;
        const shortInv = this.shortLeg.active
          ? this.findInnermostInversion("BULL", this.shortLeg, close, fvgLookback)
          : null;

        let chosenSide: "Long" | "Short" | null = null;
        if (longInv !== null && shortInv !== null) {
          chosenSide =
            this.shortLeg.latestReactionBarIdx > this.longLeg.latestReactionBarIdx
              ? "Short"
              : "Long";
        } else if (longInv !== null) {
          chosenSide = "Long";
        } else if (shortInv !== null) {
          chosenSide = "Short";
        }

        if (chosenSide !== null) {
          const leg = chosenSide === "Long" ? this.longLeg : this.shortLeg;
          const extremeWick = leg.extremeWick;
          // Consume directional leg on any iFVG trigger (filled or skipped)
          this.resetLeg(leg);

          const expectedEntry =
            chosenSide === "Long"
              ? Number.isFinite(ctx.ask) && ctx.ask > 0
                ? ctx.ask
                : close
              : Number.isFinite(ctx.bid) && ctx.bid > 0
                ? ctx.bid
                : close;
          const slBuffer = this.resolveSlBuffer(ctx, expectedEntry);
          const minSlPts = this.resolveMinSl(ctx, expectedEntry);
          const slPrice =
            chosenSide === "Long" ? extremeWick - slBuffer : extremeWick + slBuffer;
          const slPoints =
            chosenSide === "Long" ? expectedEntry - slPrice : slPrice - expectedEntry;

          let slCap = ctx.inputs.maxSlPoints;
          if (ctx.inputs.slCapMode === "pct_price") {
            slCap = expectedEntry * ctx.inputs.slCapPct;
          } else if (ctx.inputs.slCapMode === "pct_price_capped") {
            slCap = Math.min(expectedEntry * ctx.inputs.slCapPct, ctx.inputs.maxSlPoints);
          } else if (ctx.inputs.slCapMode === "atr_h1") {
            const atr = this.htf.atr14H1();
            slCap = (atr !== null ? atr : ctx.inputs.maxSlPoints) * ctx.inputs.slCapAtrMult;
          } else if (ctx.inputs.slCapMode === "atr_d1") {
            const d1Atr = this.sessions.dailyAtr14();
            slCap =
              d1Atr !== null && d1Atr > 0
                ? d1Atr * ctx.inputs.slCapD1AtrMult
                : expectedEntry * ctx.inputs.slCapPct;
          }

          if (this.dailyHalted) {
            this.skippedDailyBreaker += 1;
          } else if (this.tradesToday >= ctx.inputs.maxTradesPerDay) {
            this.skippedDailyCap += 1;
          } else if (slPoints < minSlPts || slPoints > slCap) {
            this.skippedSl += 1;
          } else {
            const targetPrices: number[] = [];
            for (let i = 0; i < pool.length; i++) {
              const lvl = pool[i];
              if (chosenSide === "Long") {
                if (lvl.side === "HIGH" && !lvl.consumed && lvl.high > expectedEntry) {
                  targetPrices.push(lvl.high);
                } else if (lvl.side === "BEAR_ZONE" && !lvl.mitigated && lvl.low > expectedEntry) {
                  targetPrices.push(lvl.low);
                }
              } else {
                if (lvl.side === "LOW" && !lvl.consumed && lvl.low < expectedEntry) {
                  targetPrices.push(lvl.low);
                } else if (lvl.side === "BULL_ZONE" && !lvl.mitigated && lvl.high < expectedEntry) {
                  targetPrices.push(lvl.high);
                }
              }
            }

            if (targetPrices.length === 0) {
              this.skippedTarget += 1;
            } else {
              targetPrices.sort(
                (a, b) => Math.abs(a - expectedEntry) - Math.abs(b - expectedEntry)
              );
              let tpPrice: number | null = null;
              for (let i = 0; i < targetPrices.length; i++) {
                const dist = Math.abs(targetPrices[i] - expectedEntry);
                if (dist / slPoints >= ctx.inputs.minRr) {
                  tpPrice = targetPrices[i];
                  break;
                }
              }

              if (tpPrice === null) {
                this.skippedRr += 1;
              } else {
                const maxTpRr = ctx.inputs.maxTpRr;
                if (maxTpRr > 0 && Math.abs(tpPrice - expectedEntry) / slPoints > maxTpRr) {
                  tpPrice =
                    chosenSide === "Long"
                      ? expectedEntry + maxTpRr * slPoints
                      : expectedEntry - maxTpRr * slPoints;
                }
                const tdo = this.sessions.tdo;
                const tdoPass =
                  tdo !== null &&
                  (chosenSide === "Long" ? expectedEntry < tdo : expectedEntry > tdo);

                if (!tdoPass && !ctx.inputs.tradeBSetups) {
                  this.skippedBDisabled += 1;
                } else {
                  const grade: "A+" | "B" = tdoPass ? "A+" : "B";
                  const effRiskPct = tdoPass
                    ? ctx.inputs.baseRiskPct
                    : ctx.inputs.baseRiskPct * ctx.inputs.bSetupRiskMult;

                  if (effRiskPct > 0) {
                    const closedBefore = ctx.account.closedPnl;
                    const fill = ctx.orders.marketOrder({
                      side: chosenSide,
                      risk: { percent: effRiskPct, basis: "startingBalance" },
                      slPrice,
                      tpPrice,
                    });
                    if (fill.lotIds.length > 0) {
                      this.tradesToday += 1;
                      this.resetLeg(this.longLeg);
                      this.resetLeg(this.shortLeg);
                      const filledSlDist =
                        chosenSide === "Long"
                          ? fill.fillPrice - slPrice
                          : slPrice - fill.fillPrice;
                      this.activeTrade = {
                        side: chosenSide,
                        grade,
                        sessionBlock: info.sessionBlock === "NY_PM" ? "NY_PM" : "NY_AM",
                        entryPrice: fill.fillPrice,
                        slDist: filledSlDist > 0 ? filledSlDist : slPoints,
                        startClosedPnl: closedBefore,
                        entryQtDayId: info.qtDayId,
                        beMoved: false,
                        partialDone: false,
                      };
                    }
                  }
                }
              }
            }
          }
        }
      }
    }

    // Mark LTF FVGs inverted by this closed bar even outside active windows
    this.markInvertedFvgs(close);

    // Record closed bar & detect new 3-bar LTF FVGs (ring buffer of last 30)
    this.recentLtfBars.push({ open, high, low, close });
    if (this.recentLtfBars.length > 5) this.recentLtfBars.shift();

    const rLen = this.recentLtfBars.length;
    if (rLen >= 3) {
      const b3 = this.recentLtfBars[rLen - 3];
      const b1 = this.recentLtfBars[rLen - 1];
      const minLtf = this.resolveMinLtfFvg(ctx, close);
      if (b3.low > b1.high && b3.low - b1.high >= minLtf) {
        this.ltfFvgs.push({
          dir: "BEAR",
          low: b1.high,
          high: b3.low,
          completedBarIdx: this.barIdx,
          inverted: false,
        });
      }
      if (b3.high < b1.low && b1.low - b3.high >= minLtf) {
        this.ltfFvgs.push({
          dir: "BULL",
          low: b3.high,
          high: b1.low,
          completedBarIdx: this.barIdx,
          inverted: false,
        });
      }
      while (this.ltfFvgs.length > 30) this.ltfFvgs.shift();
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

    // Hard 16:00 NY flat + 12:45 CME holiday early-close flat + unexpected rollover flat
    if (ctx.account.position !== 0) {
      const liveInfo = classifyClock(ctx.time, ctx.inputs.earlyCloseEod);
      const crossedDay =
        this.activeTrade !== null && liveInfo.qtDayId !== this.activeTrade.entryQtDayId;
      if (liveInfo.isEodFlat || crossedDay) {
        ctx.orders.closePosition();
        this.eodFlats += 1;
        this.finalizeClosedTradeIfFlat(ctx);
        if (crossedDay) {
          this.tradesToday = 0;
          this.dayStartClosedPnl = ctx.account.closedPnl;
          this.dailyHalted = false;
          this.resetLeg(this.longLeg);
          this.resetLeg(this.shortLeg);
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

    ctx.stats.custom.set("aplus_trades", this.aplusTrades);
    ctx.stats.custom.set("aplus_wins", this.aplusWins);
    ctx.stats.custom.set("b_trades", this.bTrades);
    ctx.stats.custom.set("b_wins", this.bWins);
    ctx.stats.custom.set("ny_am_trades", this.nyAmTrades);
    ctx.stats.custom.set("ny_pm_trades", this.nyPmTrades);
    ctx.stats.custom.set("skipped_sl", this.skippedSl);
    ctx.stats.custom.set("skipped_rr", this.skippedRr);
    ctx.stats.custom.set("skipped_target", this.skippedTarget);
    ctx.stats.custom.set("skipped_daily_cap", this.skippedDailyCap);
    ctx.stats.custom.set("skipped_daily_breaker", this.skippedDailyBreaker);
    ctx.stats.custom.set("skipped_b_disabled", this.skippedBDisabled);
    ctx.stats.custom.set("eod_flats", this.eodFlats);
    ctx.stats.custom.set("warmup_bars", this.warmupBars);
    ctx.stats.custom.set("h1_bars", this.htf ? this.htf.h1Count : 0);
    ctx.stats.custom.set("h4_bars", this.htf ? this.htf.h4Count : 0);
  }
}
