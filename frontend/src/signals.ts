/**
 * Footprint signals, drawn on top of the price chart (candles or footprint). Every one can be switched on alone.
 *
 *   Stacked imbalance  N or more diagonal imbalances on consecutive rows (same rule and ratio as the footprint):
 *                      a bright strip at the right edge of the candle. Needs the footprint on (its rows).
 *   Absorption (A)     heavy one-sided aggression on high volume, and the candle closed the other way: passive
 *                      orders took it. Busiest row in the same half as the aggression (when the footprint is loaded).
 *   Divergence (D)     a new high (against the last N candles) with negative delta, or a new low with positive delta.
 *   Unfinished auction both buyers and sellers still traded at the candle's high or low (each side at least a quarter
 *                      of an average row): a short yellow dash. Needs the footprint on.
 *   Extend             untested stacked zones and unfinished auction levels run to the right until price returns.
 *
 * Red / violet tags above the candle are bearish, green tags below are bullish.
 */
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Logical, SeriesType, Time,
} from "lightweight-charts";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { Candles } from "./engine";
import type { FPCandle } from "./footprint";
import { ui } from "./ui";

export interface SignalSettings {
  stacked: boolean;
  stackN: number;     // rows in a row
  absorption: boolean;
  absMult: number;    // candle volume >= absMult x the average of the 20 candles before
  divergence: boolean;
  lookback: number;   // candles for a new high / low
  unfinished: boolean;
  extend: boolean;
}

export interface CandleSignals {
  stacked: { buy: boolean; lo: number; hi: number }[];
  absorb: number;  // +1 buyers absorbed at the top (bearish), -1 sellers absorbed at the bottom (bullish)
  div: number;     // +1 new high on net selling (bearish), -1 new low on net buying (bullish)
  ufHigh: boolean;
  ufLow: boolean;
}

const BUY = "#48da7d", SELL = "#a855f7";
const BUY_STRONG = "#8dffb6", SELL_STRONG = "#d8a8ff";
const UF = "#e8d36a";
const AVG_N = 20;
const EXTEND_BACK = 400; // candles before the screen whose zones may still reach into it

type Cells = (time: number) => { row: number; fp: FPCandle } | undefined;

export class SignalLayer {
  enabled = false;
  settings: SignalSettings = {
    stacked: false, stackN: 3, absorption: false, absMult: 2, divergence: false, lookback: 10, unfinished: false, extend: false,
  };
  /** diagonal imbalance ratio, shared with the footprint */
  ratio = 3;
  private prims: SignalPrimitive[] = [];

  constructor(private chart: IChartApi, private candles: () => Candles | null, private cells: Cells) {}

  attachTo(series: ISeriesApi<SeriesType, Time>) {
    const p = new SignalPrimitive(this, series);
    series.attachPrimitive(p);
    this.prims.push(p);
  }

  setEnabled(on: boolean) { this.enabled = on; this.redraw(); }
  update(s: Partial<SignalSettings>) { Object.assign(this.settings, s); this.redraw(); }
  redraw() { for (const p of this.prims) p.requestUpdate(); }

  /** Signals of candle i (for the legend too). */
  at(i: number): CandleSignals | undefined {
    const c = this.candles();
    if (!c || i < 0 || i >= c.t.length) return undefined;
    const s = this.settings;
    const out: CandleSignals = { stacked: [], absorb: 0, div: 0, ufHigh: false, ufLow: false };
    const vol = c.bv[i] + c.sv[i], delta = c.bv[i] - c.sv[i];
    const hit = s.stacked || s.unfinished || s.absorption ? this.cells(c.t[i]) : undefined;

    if (s.stacked && hit) {
      const { fp, row } = hit;
      const n = fp.b.length;
      const floor = fp.maxSide * 0.01; // the footprint's rule: no "imbalance" against dust
      let run: { buy: boolean; k0: number; k1: number } | null = null;
      const close = () => {
        if (run && run.k1 - run.k0 + 1 >= s.stackN) {
          out.stacked.push({ buy: run.buy, lo: (fp.r0 + run.k0) * row, hi: (fp.r0 + run.k1 + 1) * row });
        }
        run = null;
      };
      for (let k = 0; k < n; k++) {
        const b = fp.b[k], sv = fp.s[k];
        const buyImb = b > 0 && b >= this.ratio * Math.max(k > 0 ? fp.s[k - 1] : 0, floor);
        const sellImb = sv > 0 && sv >= this.ratio * Math.max(k < n - 1 ? fp.b[k + 1] : 0, floor);
        const side = buyImb && !sellImb ? true : sellImb && !buyImb ? false : null;
        if (side === null) { close(); continue; }
        const cur = run as { buy: boolean; k0: number; k1: number } | null;
        if (cur && cur.buy === side && cur.k1 === k - 1) cur.k1 = k;
        else { close(); run = { buy: side, k0: k, k1: k }; }
      }
      close();
    }

    if (s.absorption && i >= 5 && vol > 0 && c.h[i] > c.l[i]) {
      let sum = 0, n = 0;
      for (let j = Math.max(0, i - AVG_N); j < i; j++) { sum += c.bv[j] + c.sv[j]; n++; }
      const avg = sum / n;
      if (avg > 0 && vol >= s.absMult * avg) {
        const mid = (c.h[i] + c.l[i]) / 2;
        const poc = hit ? (hit.fp.r0 + hit.fp.poc + 0.5) * hit.row : mid;
        if (delta >= 0.15 * vol && c.c[i] <= c.o[i] && poc >= mid) out.absorb = 1;
        else if (delta <= -0.15 * vol && c.c[i] >= c.o[i] && poc <= mid) out.absorb = -1;
      }
    }

    if (s.divergence && i >= s.lookback && vol > 0) {
      let hh = -Infinity, ll = Infinity;
      for (let j = i - s.lookback; j < i; j++) { hh = Math.max(hh, c.h[j]); ll = Math.min(ll, c.l[j]); }
      if (c.h[i] > hh && delta < 0) out.div = 1;
      else if (c.l[i] < ll && delta > 0) out.div = -1;
    }

    if (s.unfinished && hit && hit.fp.b.length >= 2) {
      const { fp } = hit;
      const n = fp.b.length;
      let rows = 0;
      for (let k = 0; k < n; k++) if (fp.b[k] + fp.s[k] > 0) rows++;
      const min = 0.25 * (vol / Math.max(1, rows)); // a few contracts on one side are noise
      let top = n - 1, bot = 0;
      while (top > 0 && fp.b[top] + fp.s[top] === 0) top--;
      while (bot < n - 1 && fp.b[bot] + fp.s[bot] === 0) bot++;
      out.ufHigh = fp.b[top] >= min && fp.s[top] >= min;
      out.ufLow = fp.b[bot] >= min && fp.s[bot] >= min;
    }
    return out;
  }

  /** First candle from j on whose range reaches into [lo, hi] (-1 = none yet). */
  private firstInto(c: Candles, j: number, lo: number, hi: number): number {
    for (let k = j; k < c.t.length && k < j + 5000; k++) if (c.l[k] <= hi && c.h[k] >= lo) return k;
    return -1;
  }

  draw(ctx: CanvasRenderingContext2D, series: ISeriesApi<SeriesType, Time>, width: number, height: number) {
    const c = this.candles();
    const s = this.settings;
    if (!this.enabled || !c || c.t.length === 0) return;
    if (!s.stacked && !s.absorption && !s.divergence && !s.unfinished) return;
    const ts = this.chart.timeScale();
    const lr = ts.getVisibleLogicalRange();
    if (!lr) return;
    const n = c.t.length;
    const i0 = Math.max(0, Math.floor(lr.from) - 1), i1 = Math.min(n - 1, Math.ceil(lr.to) + 1);
    if (i1 < i0) return;
    const sp = ts.options().barSpacing;
    const xOf = (i: number) => ts.logicalToCoordinate(i as Logical);
    const yOf = (p: number) => series.priceToCoordinate(p);
    ctx.save();

    // untested zones and levels, carried to the right
    if (s.extend && (s.stacked || s.unfinished)) {
      for (let i = Math.max(0, i0 - EXTEND_BACK); i <= i1; i++) {
        const sg = this.at(i);
        const x = xOf(i);
        if (!sg || x === null) continue;
        const xs = x + sp / 2;
        if (s.stacked) {
          for (const z of sg.stacked) {
            const hit = this.firstInto(c, i + 1, z.lo, z.hi);
            if (hit === i + 1) continue;
            const xe = hit >= 0 ? (xOf(hit) ?? width) - sp / 2 : width;
            const y0 = yOf(z.hi), y1 = yOf(z.lo);
            if (xe < 0 || y0 === null || y1 === null || y1 < 0 || y0 > height) continue;
            ctx.fillStyle = z.buy ? "rgba(72,218,125,0.13)" : "rgba(168,85,247,0.15)";
            ctx.fillRect(xs, y0, xe - xs, Math.max(2, y1 - y0));
          }
        }
        if (s.unfinished) {
          for (const [on, price, up] of [[sg.ufHigh, c.h[i], true], [sg.ufLow, c.l[i], false]] as [boolean, number, boolean][]) {
            if (!on) continue;
            let open = true;
            for (let k = i + 1; k < n && k < i + 5000; k++) if (up ? c.h[k] > price : c.l[k] < price) { open = false; break; }
            const y = yOf(price);
            if (!open || y === null || y < 0 || y > height) continue;
            ctx.strokeStyle = UF;
            ctx.globalAlpha = 0.8;
            ctx.setLineDash([5, 4]);
            ctx.beginPath();
            ctx.moveTo(Math.max(0, x - sp / 2), Math.round(y) + 0.5);
            ctx.lineTo(width, Math.round(y) + 0.5);
            ctx.stroke();
            ctx.setLineDash([]);
            ctx.globalAlpha = 1;
          }
        }
      }
    }

    const size = Math.max(11, Math.min(15, sp * 0.8)) * ui.ts;
    ctx.font = `700 ${(size * 0.7).toFixed(1)}px Inter, "Segoe UI", system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (let i = i0; i <= i1; i++) {
      const sg = this.at(i);
      const x = xOf(i);
      if (!sg || x === null) continue;
      if (s.stacked && sp >= 4) {
        const sw = Math.max(2, Math.min(4, sp * 0.1));
        for (const z of sg.stacked) {
          const y0 = yOf(z.hi), y1 = yOf(z.lo);
          if (y0 === null || y1 === null) continue;
          ctx.fillStyle = z.buy ? BUY_STRONG : SELL_STRONG;
          ctx.fillRect(Math.round(x + sp / 2 - sw - 1), y0, sw, Math.max(2, y1 - y0));
        }
      }
      if (s.unfinished && sp >= 4) {
        ctx.fillStyle = UF;
        const w = Math.max(4, sp * 0.5);
        const yh = yOf(c.h[i]), yl = yOf(c.l[i]);
        if (sg.ufHigh && yh !== null) ctx.fillRect(x - w / 2, Math.round(yh) - 2, w, 2);
        if (sg.ufLow && yl !== null) ctx.fillRect(x - w / 2, Math.round(yl), w, 2);
      }
      if (sp < 3) continue;
      const above: string[] = [], below: string[] = [];
      if (sg.absorb) (sg.absorb > 0 ? above : below).push("A");
      if (sg.div) (sg.div > 0 ? above : below).push("D");
      if (!above.length && !below.length) continue;
      const yh = yOf(c.h[i]), yl = yOf(c.l[i]);
      if (yh === null || yl === null) continue;
      const tag = (label: string, y: number, bear: boolean) => {
        ctx.fillStyle = bear ? SELL : BUY;
        ctx.beginPath();
        ctx.roundRect(x - size / 2, y - size / 2, size, size, 3);
        ctx.fill();
        ctx.fillStyle = "#06070a";
        ctx.fillText(label, x, y + 0.5);
      };
      above.forEach((l, j) => tag(l, yh - 6 - size / 2 - j * (size + 2), true));
      below.forEach((l, j) => tag(l, yl + 6 + size / 2 + j * (size + 2), false));
    }
    ctx.restore();
  }
}

/** One line per signal of a candle, for the legend. */
export function describeSignals(s: CandleSignals): string[] {
  const out: string[] = [];
  if (s.absorb > 0) out.push("Absorption: buyers absorbed at the top");
  if (s.absorb < 0) out.push("Absorption: sellers absorbed at the bottom");
  if (s.div > 0) out.push("Delta divergence: new high on net selling");
  if (s.div < 0) out.push("Delta divergence: new low on net buying");
  const buys = s.stacked.filter((z) => z.buy).length, sells = s.stacked.length - buys;
  if (buys) out.push(`Stacked buy imbalance${buys > 1 ? ` ×${buys}` : ""}`);
  if (sells) out.push(`Stacked sell imbalance${sells > 1 ? ` ×${sells}` : ""}`);
  if (s.ufHigh) out.push("Unfinished auction at the high");
  if (s.ufLow) out.push("Unfinished auction at the low");
  return out;
}

class SignalPrimitive implements ISeriesPrimitive<Time> {
  private requestUpdateFn: (() => void) | null = null;
  private view: IPrimitivePaneView;

  constructor(layer: SignalLayer, series: ISeriesApi<SeriesType, Time>) {
    const renderer: IPrimitivePaneRenderer = {
      draw: (target: CanvasRenderingTarget2D) => {
        if (!series.options().visible) return; // attached to both candles and footprint: draw once
        target.useMediaCoordinateSpace(({ context, mediaSize }) => layer.draw(context, series, mediaSize.width, mediaSize.height));
      },
    };
    this.view = { zOrder: () => "top", renderer: () => renderer };
  }
  attached(p: { requestUpdate: () => void }) { this.requestUpdateFn = p.requestUpdate; }
  detached() { this.requestUpdateFn = null; }
  paneViews() { return [this.view]; }
  requestUpdate() { this.requestUpdateFn?.(); }
}
