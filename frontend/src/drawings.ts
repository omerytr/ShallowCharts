/**
 * Drawing tools: trend line, ray, horizontal line and ray, vertical line, rectangle, Fibonacci retracement,
 * long / short position, measure (price, time, volume and delta of a range) and text note.
 *
 * Drawings belong to a symbol and are kept at their prices and times (UTC seconds), so they stay put on every
 * timeframe and in history, replay and live. They are saved on the server (data/drawings/<SYMBOL>.json), with
 * their style.
 *
 * Mouse: pick a tool, click to place (two-point tools: two clicks, or drag). With the pointer tool: drag a
 * drawing to move it, drag a handle to reshape it, double-click to write a label (or edit a note).
 * Shift while placing / reshaping a trend line: snaps it to horizontal, vertical or 45 degrees.
 * Keys: Delete removes the selected drawing, Esc deselects / cancels, Ctrl+Z / Ctrl+Y undo / redo,
 * Ctrl+C / Ctrl+V copy / paste, Ctrl+D duplicate.
 * A selected drawing shows a small style bar (colour, thickness, line style, extend to the right, label; fill for
 * rectangles; size and bold for notes) with duplicate, lock and delete. A new drawing gets the style last used.
 *
 * Magnet (can be switched off): a point goes to the middle of the candle under the mouse (where the wick is) and,
 * when it is within a few pixels of it, to that candle's open, high, low or close.
 */
import type { IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, SeriesType, Time } from "lightweight-charts";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import { ui } from "./ui";

export type Kind = "trend" | "hline" | "hray" | "vline" | "rect" | "fib" | "pos" | "measure" | "text";
export type Tool = "select" | "ray" | Kind;
export interface Pt { t: number; p: number }
export type Dash = "solid" | "dashed" | "dotted" | "none";
export interface Style {
  color: string;      // line / border / text colour
  width: number;      // 1..4 px
  dash: Dash;         // "none" only for rectangle borders
  fill: string;       // rectangles
  fillOpacity: number;
  size: number;       // notes: font size (px at Normal text size)
  bold: boolean;
  extend: boolean;    // trend lines (ray), rectangles and Fibonacci levels run to the right edge
}
export interface Drawing {
  id: string; kind: Kind; a: Pt; b?: Pt;
  c?: Pt;             // position: the stop
  text?: string;      // note text, or a label on the other drawings
  color: string; style?: Partial<Style>;
  locked?: boolean;
}

export const COLORS: Record<Kind, string> = {
  trend: "#48da7d", hline: "#ffd23f", hray: "#c9a4ff", vline: "#7fd8ff", rect: "#8b5cf6", fib: "#e8d36a",
  pos: "#48da7d", measure: "#5b9cff", text: "#f4f4f5",
};

const BASE: Style = { color: "#48da7d", width: 2, dash: "solid", fill: "#8b5cf6", fillOpacity: 0.12, size: 12, bold: false, extend: false };
export const DEFAULT_STYLE: Record<Kind, Style> = {
  trend: { ...BASE, color: COLORS.trend },
  hline: { ...BASE, color: COLORS.hline },
  hray: { ...BASE, color: COLORS.hray },
  vline: { ...BASE, color: COLORS.vline, width: 1, dash: "dashed" },
  rect: { ...BASE, color: COLORS.rect, width: 1, fill: COLORS.rect },
  fib: { ...BASE, color: COLORS.fib, width: 1 },
  pos: { ...BASE, color: COLORS.pos, width: 1 },
  measure: { ...BASE, color: COLORS.measure, width: 1 },
  text: { ...BASE, color: COLORS.text },
};

/** A drawing's full style (drawings saved before m18 have only a colour). */
export function styleOf(d: Drawing): Style {
  return { ...DEFAULT_STYLE[d.kind], color: d.color, ...d.style };
}

const TWO_POINT: Kind[] = ["trend", "rect", "fib", "pos", "measure"];
const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
const PROFIT = "#48da7d", LOSS = "#f0506e";
const STYLE_KEY = "orderflow.drawStyle";

/** The candles the measure and position tools read (the ones on the chart). */
export interface DrawCandles { t: number[]; h: number[]; l: number[]; bv: number[]; sv: number[] }

/** What the drawings need from the chart (all in CSS pixels of the price pane). */
export interface DrawingHost {
  x(t: number): number | null;
  y(p: number): number | null;
  t(x: number): number | null;
  p(y: number): number | null;
  /** the candle at time t (the one whose time span holds t): [open time, open, high, low, close, length in s] */
  candleAt(t: number): [number, number, number, number, number, number] | null;
  candles(): DrawCandles | null;
  paneHeight(): number;
  symbol(): string;
}

type Part = "a" | "b" | "c" | "body";
type Drag = { id: string; part: Part; from: { x: number; y: number }; orig: Drawing } | null;

export class Drawings {
  items: Drawing[] = [];
  tool: Tool = "select";
  magnet = true;
  /** keep the tool after placing a drawing (else back to the pointer) */
  stay = false;
  /** all drawings hidden (still saved) */
  hidden = false;
  selected: string | null = null;
  /** the style last used per tool (a new drawing starts with it); remembered in this browser */
  lastStyle: Record<Kind, Style>;
  private drag: Drag = null;
  private pending: Drawing | null = null;      // a two-point drawing waiting for its second point
  private prim: DrawPrimitive;
  private saveTimer: number | undefined;
  private loadedFor = "";
  private undo: Drawing[] | null = null;
  private bar: StyleBar;
  private width = 0;                           // pane width (CSS px) at the last draw
  // undo / redo history (JSON of the whole list)
  private past: string[] = [];
  private future: string[] = [];
  private committed = "[]";
  private lastPush = 0;
  private clip: Drawing | null = null;
  onChange: () => void = () => {};             // toolbar state (selected tool, undo button)

  constructor(private chart: IChartApi, private wrap: HTMLElement, private host: DrawingHost) {
    this.prim = new DrawPrimitive(this);
    wrap.addEventListener("pointerdown", this.down, true);
    wrap.addEventListener("pointermove", this.move, true);
    wrap.addEventListener("pointerup", this.up, true);
    wrap.addEventListener("dblclick", this.dbl, true);
    window.addEventListener("keydown", this.key);
    this.lastStyle = { ...DEFAULT_STYLE };
    try {
      const saved = JSON.parse(localStorage.getItem(STYLE_KEY) ?? "{}");
      for (const k of Object.keys(DEFAULT_STYLE) as Kind[]) if (saved[k]) this.lastStyle[k] = { ...DEFAULT_STYLE[k], ...saved[k] };
    } catch { /* defaults */ }
    this.bar = new StyleBar(wrap, (patch) => this.restyle(patch), (act) => this.action(act));
  }

  /** The drawings ride on the candle series that is shown (plain candles or footprint), so they are drawn on top
   * of it: drawn on the pane they would end up under the footprint cells. */
  private carrier: ISeriesApi<SeriesType, Time> | null = null;
  setCarrier(series: ISeriesApi<SeriesType, Time>) {
    if (series === this.carrier) return;
    this.carrier?.detachPrimitive(this.prim);
    this.carrier = series;
    series.attachPrimitive(this.prim);
  }
  redraw() { this.prim.requestUpdate(); }

  // ---------------------------------------------------------------- saving (per symbol, on the server)
  async load(symbol: string) {
    if (symbol === this.loadedFor) return;
    this.loadedFor = symbol;
    this.items = [];
    this.select(null);
    this.undo = null;
    try {
      const r = await fetch(`/api/drawings?${new URLSearchParams({ symbol })}`);
      if (r.ok && this.loadedFor === symbol) this.items = await r.json();
    } catch { /* none */ }
    this.past = []; this.future = []; this.committed = JSON.stringify(this.items);
    this.redraw();
    this.onChange();
  }

  private save() {
    const symbol = this.loadedFor, body = JSON.stringify(this.items);
    clearTimeout(this.saveTimer);
    this.saveTimer = window.setTimeout(() => {
      fetch(`/api/drawings?${new URLSearchParams({ symbol })}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body })
        .catch(() => {});
    }, 300);
  }

  /** After every finished change: remember it for undo, save, draw. `coalesce`: quick changes in a row (dragging a
   * colour picker) are one undo step. */
  private changed(coalesce = false) {
    const now = JSON.stringify(this.items);
    if (now !== this.committed) {
      const t = performance.now();
      if (!(coalesce && t - this.lastPush < 800)) {
        this.past.push(this.committed);
        if (this.past.length > 200) this.past.shift();
      }
      this.lastPush = t;
      this.future = [];
      this.committed = now;
    }
    this.save(); this.redraw(); this.onChange(); this.syncBar();
  }

  private restore(json: string) {
    this.items = JSON.parse(json);
    this.committed = json;
    if (this.selected && !this.items.some((d) => d.id === this.selected)) this.selected = null;
    this.save(); this.redraw(); this.onChange(); this.syncBar();
  }
  canStepBack() { return this.past.length > 0; }
  canStepForward() { return this.future.length > 0; }
  stepBack() { if (this.pending || !this.past.length) return; this.future.push(this.committed); this.restore(this.past.pop()!); }
  stepForward() { if (this.pending || !this.future.length) return; this.past.push(this.committed); this.restore(this.future.pop()!); }

  setTool(t: Tool) {
    if (this.pending) { this.items = this.items.filter((z) => z !== this.pending); this.pending = null; this.drag = null; this.release(); }
    this.tool = t;
    this.wrap.classList.toggle("drawing-tool", t !== "select");
    this.redraw();
    this.onChange();
  }

  setHidden(on: boolean) {
    this.hidden = on;
    if (on) { this.select(null); if (this.tool !== "select") this.setTool("select"); }
    this.redraw();
    this.onChange();
  }

  clearAll() {
    if (!this.items.length) return;
    this.undo = this.items;
    this.items = [];
    this.select(null);
    this.changed();
  }

  canUndo() { return this.undo !== null; }
  undoClear() { if (this.undo) { this.items = this.undo; this.undo = null; this.changed(); } }
  forgetUndo() { this.undo = null; this.onChange(); }

  remove(id: string) { this.items = this.items.filter((d) => d.id !== id); if (this.selected === id) this.select(null); this.changed(); }

  // ---------------------------------------------------------------- selection and style
  select(id: string | null) {
    this.selected = id;
    this.syncBar();
  }

  private sel() { return this.selected ? this.items.find((z) => z.id === this.selected) : undefined; }

  private syncBar() {
    const d = this.sel();
    this.bar.show(d && !this.drag && !this.hidden ? d : null);
  }

  /** Change the selected drawing's style; it also becomes the style for the next drawing of that tool. */
  restyle(patch: Partial<Style>) {
    const d = this.sel();
    if (!d) return;
    const s = { ...styleOf(d), ...patch };
    delete (s as Partial<Style> & { opacity?: number }).opacity; // (m18 had line opacity; lines are always opaque now)
    d.style = s;
    d.color = s.color;
    this.lastStyle[d.kind] = { ...s, extend: d.kind === "trend" ? this.lastStyle.trend.extend : s.extend };
    try { localStorage.setItem(STYLE_KEY, JSON.stringify(this.lastStyle)); } catch { /* not remembered */ }
    this.changed(true);
  }

  /** Buttons of the style bar. */
  private action(act: string) {
    const d = this.sel();
    if (!d) return;
    if (act === "del") this.remove(d.id);
    else if (act === "dup") this.paste(d);
    else if (act === "lock") { d.locked = !d.locked || undefined; this.changed(); }
    else if (act === "label") this.editText(d, false);
  }

  /** A copy of a drawing, a little to the right and down, selected. */
  private paste(src: Drawing) {
    const d: Drawing = JSON.parse(JSON.stringify(src));
    d.id = newId();
    delete d.locked;
    const k = 14 * ui.ts;
    d.a = this.shiftPt(d.a, k, k);
    if (d.b) d.b = this.shiftPt(d.b, k, k);
    if (d.c) d.c = this.shiftPt(d.c, k, k);
    this.items.push(d);
    this.selected = d.id;
    this.changed();
  }

  // ---------------------------------------------------------------- mouse
  private local(e: PointerEvent | MouseEvent) {
    const r = this.wrap.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  /** A point under the mouse. With the magnet: in the middle of the candle there (where its wick is), and on its
   * open, high, low or close when within a few pixels of one. `keepTime`: horizontal lines (only the price counts). */
  point(x: number, y: number, keepTime = false): Pt | null {
    const t = this.host.t(x), p = this.host.p(y);
    if (t === null || p === null) return null;
    if (!this.magnet) return { t, p };
    const c = this.host.candleAt(t);
    if (!c) return { t, p };
    const mid = keepTime ? t : c[0] + c[5] / 2;
    let best: Pt = { t: mid, p }, bestD = 12 * ui.ts;
    for (const v of c.slice(1, 5)) {
      const yy = this.host.y(v);
      if (yy !== null && Math.abs(yy - y) < bestD) { bestD = Math.abs(yy - y); best = { t: mid, p: v }; }
    }
    return best;
  }

  /** Shift held on a trend line's end: snap to 0 / 45 / 90 degrees from the other end (no magnet). */
  private snapped(d: Drawing, part: "a" | "b", x: number, y: number): Pt | null {
    const other = part === "b" ? d.a : d.b!;
    const ox = this.host.x(other.t), oy = this.host.y(other.p);
    if (ox === null || oy === null) return this.point(x, y);
    const dx = x - ox, dy = y - oy, len = Math.hypot(dx, dy);
    const ang = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4);
    const sx = Math.abs(Math.cos(ang)) < 1e-6 ? ox : ox + Math.cos(ang) * len;
    const sy = Math.abs(Math.sin(ang)) < 1e-6 ? oy : oy + Math.sin(ang) * len;
    const t = this.host.t(sx), p = this.host.p(sy);
    return t === null || p === null ? null : { t, p };
  }

  private shiftPt(pt: Pt, dx: number, dy: number): Pt {
    const xa = this.host.x(pt.t), ya = this.host.y(pt.p);
    const t = xa === null ? pt.t : this.host.t(xa + dx), p = ya === null ? pt.p : this.host.p(ya + dy);
    return { t: t ?? pt.t, p: p ?? pt.p };
  }

  private capture(e: PointerEvent) {
    e.preventDefault();
    e.stopPropagation();
    this.wrap.setPointerCapture(e.pointerId);
    this.chart.applyOptions({ handleScroll: false, handleScale: false });
  }

  private release() { this.chart.applyOptions({ handleScroll: true, handleScale: true }); }

  /** Picking a replay start or drawing a custom profile: those get the clicks, not the drawings. */
  private otherMode() { return this.wrap.classList.contains("picking") || this.wrap.classList.contains("drawing"); }

  private down = (e: PointerEvent) => {
    if (e.button !== 0 || this.hidden || (this.otherMode() && !this.pending)) return;
    const { x, y } = this.local(e);
    if (y > this.host.paneHeight() || (e.target as HTMLElement).closest(".draw-bar, .draw-style, .draw-input, .auto-scale, .lv-latest, .overlay")) return;
    if (this.tool !== "select") {
      const pt = this.point(x, y, this.tool === "hline");
      if (!pt) return;
      this.capture(e);
      if (this.pending) { // second click of a two-point drawing
        this.pending.b = (e.shiftKey && this.pending.kind === "trend" && this.snapped(this.pending, "b", x, y)) || pt;
        this.finishPending();
        return;
      }
      const kind: Kind = this.tool === "ray" ? "trend" : this.tool;
      const style = { ...this.lastStyle[kind] };
      if (kind === "trend") style.extend = this.tool === "ray";
      const d: Drawing = { id: newId(), kind, a: pt, color: style.color, style };
      if (TWO_POINT.includes(kind)) {
        d.b = { ...pt };
        this.pending = d;
        this.drag = { id: d.id, part: "b", from: { x, y }, orig: d };
        this.items.push(d);
        this.redraw();
        return;
      }
      this.items.push(d);
      this.select(d.id);
      if (!this.stay) this.setTool("select");
      if (kind === "text") { this.release(); this.editText(d, true); return; }
      this.release();
      this.changed();
      return;
    }
    const hit = this.hit(x, y);
    if (!hit) { if (this.selected) { this.select(null); this.redraw(); } return; }
    this.capture(e);
    this.selected = hit.id;
    const d = this.items.find((z) => z.id === hit.id)!;
    this.drag = d.locked ? null : { id: d.id, part: hit.part, from: { x, y }, orig: JSON.parse(JSON.stringify(d)) };
    if (!this.drag) this.release();
    this.syncBar();
    this.redraw();
  };

  private move = (e: PointerEvent) => {
    if (this.hidden) return;
    const { x, y } = this.local(e);
    if (this.pending && !this.drag) { // second point follows the mouse
      const pt = (e.shiftKey && this.pending.kind === "trend" && this.snapped(this.pending, "b", x, y)) || this.point(x, y);
      if (pt) { this.pending.b = pt; this.redraw(); }
      return;
    }
    if (!this.drag) {
      if (this.tool === "select") this.wrap.classList.toggle("over-drawing", !this.otherMode() && !!(y < this.host.paneHeight() && this.hit(x, y)));
      return;
    }
    e.stopPropagation();
    const d = this.items.find((z) => z.id === this.drag!.id);
    if (!d) return;
    const part = this.drag.part;
    if (part === "body") {
      const o = this.drag.orig, dx = x - this.drag.from.x, dy = y - this.drag.from.y;
      d.a = this.shiftPt(o.a, dx, dy);
      if (o.b) d.b = this.shiftPt(o.b, dx, dy);
      if (o.c) d.c = this.shiftPt(o.c, dx, dy);
    } else {
      const pt = (e.shiftKey && d.kind === "trend" && part !== "c" && this.snapped(d, part, x, y)) || this.point(x, y, d.kind === "hline");
      if (pt) {
        if (part === "a") d.a = pt;
        else if (part === "b") { d.b = pt; if (d.kind === "pos" && d.c) d.c = { t: pt.t, p: d.c.p }; }
        else d.c = { t: d.b!.t, p: pt.p };
      }
    }
    this.redraw();
  };

  private up = (e: PointerEvent) => {
    if (!this.drag) return;
    e.stopPropagation();
    const { x, y } = this.local(e);
    const moved = Math.hypot(x - this.drag.from.x, y - this.drag.from.y) > 4;
    this.drag = null;
    this.release();
    if (this.pending) {
      if (moved) this.finishPending(); // dragged out: done; else wait for the second click
      return;
    }
    this.changed();
  };

  private finishPending() {
    const d = this.pending!;
    this.pending = null;
    this.drag = null;
    this.release();
    const xa = this.host.x(d.a.t), xb = this.host.x(d.b!.t), ya = this.host.y(d.a.p), yb = this.host.y(d.b!.p);
    if (xa !== null && xb !== null && ya !== null && yb !== null && Math.hypot(xa - xb, ya - yb) < 3) {
      this.items = this.items.filter((z) => z !== d); // a click without a second point: nothing
    } else {
      this.selected = d.id;
      if (d.kind === "pos") d.c = { t: d.b!.t, p: stopOf(d) };
    }
    if (!this.stay) this.setTool("select");
    this.changed();
  }

  private dbl = (e: MouseEvent) => {
    if (this.otherMode() || this.hidden || this.tool !== "select") return;
    const { x, y } = this.local(e);
    const hit = this.hit(x, y);
    const d = hit && this.items.find((z) => z.id === hit.id);
    if (d && d.kind !== "measure" && d.kind !== "pos") { e.stopPropagation(); this.editText(d, false); }
  };

  private key = (e: KeyboardEvent) => {
    if (/^(INPUT|SELECT|TEXTAREA)$/.test((e.target as HTMLElement).tagName)) return;
    const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
    if (mod && k === "z" && !e.shiftKey) { e.preventDefault(); this.stepBack(); return; }
    if (mod && (k === "y" || (k === "z" && e.shiftKey))) { e.preventDefault(); this.stepForward(); return; }
    const d = this.sel();
    if (mod && k === "c" && d) { this.clip = JSON.parse(JSON.stringify(d)); return; }
    if (mod && k === "v" && this.clip && !this.hidden) { e.preventDefault(); this.paste(this.clip); this.clip = this.sel() ?? this.clip; return; }
    if (mod && k === "d" && d) { e.preventDefault(); this.paste(d); return; }
    if ((e.key === "Delete" || e.key === "Backspace") && d) { e.preventDefault(); this.remove(d.id); }
    if (e.key === "Escape") {
      this.select(null);
      if (this.tool !== "select") this.setTool("select"); else this.redraw();
    }
  };

  /** A small text box over the chart to type a note, or a label on another drawing. */
  private editText(d: Drawing, isNew: boolean) {
    let x = this.host.x(d.a.t), y = this.host.y(d.a.p);
    if (d.kind === "hline" || x === null) x = 60;
    if (d.kind === "vline") y = 40;
    if (y === null) return;
    const input = document.createElement("input");
    input.className = "draw-input";
    input.value = d.text ?? "";
    input.placeholder = d.kind === "text" ? "Note (Enter to place)" : "Label (Enter; empty = none)";
    input.style.left = `${x}px`;
    input.style.top = `${y - 14 * ui.ts}px`;
    this.wrap.appendChild(input);
    // focus once the click that placed the note is over (the mouse press would take the focus away again)
    setTimeout(() => { input.focus(); input.onblur = () => finish(true); }, 0);
    let done = false;
    const finish = (keep: boolean) => {
      if (done) return;
      done = true;
      const text = input.value.trim();
      input.remove();
      if (d.kind !== "text") {
        if (keep) { if (text) d.text = text; else delete d.text; }
      } else if (keep && text) d.text = text;
      else if (isNew || (keep && !text)) { this.items = this.items.filter((z) => z !== d); this.select(null); }
      this.changed();
    };
    input.onkeydown = (ev) => { ev.stopPropagation(); if (ev.key === "Enter") finish(true); if (ev.key === "Escape") finish(!isNew); };
  }

  // ---------------------------------------------------------------- geometry
  /** Screen geometry of a drawing (null if off screen in a way that cannot be drawn). */
  geom(d: Drawing) {
    const h = this.host;
    const xa = h.x(d.a.t), ya = h.y(d.a.p);
    const xb = d.b ? h.x(d.b.t) : null, yb = d.b ? h.y(d.b.p) : null;
    const yc = d.kind === "pos" && d.b ? h.y(stopOf(d)) : null;
    return { xa, ya, xb, yb, yc };
  }

  /** A trend line's far end: its second point, or the pane edge when it is extended. */
  private lineEnd(d: Drawing, xa: number, ya: number, xb: number, yb: number): [number, number] {
    if (!styleOf(d).extend || xb === xa) return [xb, yb];
    const edge = xb > xa ? Math.max(this.width, xb) : 0;
    return [edge, ya + (yb - ya) * (edge - xa) / (xb - xa)];
  }

  private fibY(d: Drawing, lvl: number) { return this.host.y(d.b!.p + (d.a.p - d.b!.p) * lvl); }

  private hit(x: number, y: number): { id: string; part: Part } | null {
    if (this.hidden) return null;
    const hr = 7 * ui.ts, W = this.width;
    for (let i = this.items.length - 1; i >= 0; i--) {
      const d = this.items[i], g = this.geom(d), tol = Math.max(6 * ui.ts, styleOf(d).width / 2 + 3);
      if (g.ya === null) continue;
      const near = (hx: number | null, hy: number | null) => hx !== null && hy !== null && Math.hypot(x - hx, y - hy) <= hr;
      if (d.kind === "pos" && near(g.xb, g.yc)) return { id: d.id, part: "c" };
      if (d.kind !== "hline" && d.kind !== "vline" && near(g.xa, g.ya)) return { id: d.id, part: "a" };
      if (near(g.xb, g.yb)) return { id: d.id, part: "b" };
      switch (d.kind) {
        case "hline": if (Math.abs(y - g.ya) <= tol) return { id: d.id, part: "body" }; break;
        case "hray": if (g.xa !== null && x >= g.xa - tol && Math.abs(y - g.ya) <= tol) return { id: d.id, part: "body" }; break;
        case "vline": if (g.xa !== null && Math.abs(x - g.xa) <= tol) return { id: d.id, part: "body" }; break;
        case "trend": {
          if (g.xa === null || g.xb === null || g.yb === null) break;
          const [ex, ey] = this.lineEnd(d, g.xa, g.ya, g.xb, g.yb);
          if (segDist(x, y, g.xa, g.ya, ex, ey) <= tol) return { id: d.id, part: "body" };
          break;
        }
        case "fib": {
          if (g.xa === null || g.xb === null || g.yb === null) break;
          const x0 = Math.min(g.xa, g.xb), x1 = styleOf(d).extend ? W : Math.max(g.xa, g.xb);
          if (x < x0 - tol || x > x1 + tol) break;
          for (const l of FIB_LEVELS) { const yy = this.fibY(d, l); if (yy !== null && Math.abs(y - yy) <= tol) return { id: d.id, part: "body" }; }
          break;
        }
        case "rect": case "measure": case "pos": {
          if (g.xa === null || g.xb === null || g.yb === null) break;
          const ys = [g.ya, g.yb, ...(g.yc !== null ? [g.yc] : [])];
          const x0 = Math.min(g.xa, g.xb), x1 = d.kind === "rect" && styleOf(d).extend ? W : Math.max(g.xa, g.xb);
          if (x >= x0 - tol && x <= x1 + tol && y >= Math.min(...ys) - tol && y <= Math.max(...ys) + tol) return { id: d.id, part: "body" };
          break;
        }
        case "text": {
          if (g.xa === null) break;
          const b = noteBox(d);
          if (x >= g.xa && x <= g.xa + b.w && y >= g.ya - b.h / 2 && y <= g.ya + b.h / 2) return { id: d.id, part: "body" };
        }
      }
    }
    return null;
  }

  // ---------------------------------------------------------------- drawing
  draw(target: CanvasRenderingTarget2D) {
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      this.width = mediaSize.width;
      if (!this.items.length || this.hidden) return;
      const W = mediaSize.width, H = mediaSize.height, k = ui.ts;
      ctx.save();
      for (const d of this.items) {
        const g = this.geom(d), sel = d.id === this.selected, s = styleOf(d);
        if (g.ya === null && d.kind !== "vline") continue;
        ctx.strokeStyle = s.color;
        ctx.lineWidth = s.width;
        ctx.globalAlpha = 1; // (lines and borders are always fully opaque)
        setDash(ctx, s.dash, s.width);
        ctx.beginPath();
        switch (d.kind) {
          case "hline":
            ctx.moveTo(0, g.ya!); ctx.lineTo(W, g.ya!); ctx.stroke();
            this.priceTag(ctx, W, g.ya!, d.a.p, s.color);
            if (d.text) this.label(ctx, d.text, 8 * k, g.ya! - 4 * k, s.color, "left");
            break;
          case "hray":
            if (g.xa === null) break;
            ctx.moveTo(g.xa, g.ya!); ctx.lineTo(W, g.ya!); ctx.stroke();
            this.priceTag(ctx, W, g.ya!, d.a.p, s.color);
            if (d.text) this.label(ctx, d.text, g.xa + 6 * k, g.ya! - 4 * k, s.color, "left");
            break;
          case "vline":
            if (g.xa === null) break;
            ctx.moveTo(g.xa, 0); ctx.lineTo(g.xa, H); ctx.stroke();
            this.timeTag(ctx, g.xa, H, d.a.t, s.color);
            if (d.text) this.label(ctx, d.text, g.xa + 5 * k, 16 * k, s.color, "left");
            break;
          case "trend": {
            if (g.xa === null || g.xb === null || g.yb === null) break;
            const [ex, ey] = this.lineEnd(d, g.xa, g.ya!, g.xb, g.yb);
            ctx.moveTo(g.xa, g.ya!); ctx.lineTo(ex, ey); ctx.stroke();
            if (d.text) this.label(ctx, d.text, (g.xa + g.xb) / 2, Math.min(g.ya!, g.yb) - 6 * k, s.color, "center");
            if (sel || this.pending === d) this.trendInfo(ctx, d, g.xb, g.yb);
            break;
          }
          case "rect": {
            if (g.xa === null || g.xb === null || g.yb === null) break;
            const x0 = Math.min(g.xa, g.xb), y0 = Math.min(g.ya!, g.yb), h = Math.abs(g.yb - g.ya!);
            const w = (s.extend ? W : Math.max(g.xa, g.xb)) - x0;
            if (s.fillOpacity > 0) { ctx.globalAlpha = s.fillOpacity; ctx.fillStyle = s.fill; ctx.fillRect(x0, y0, w, h); }
            ctx.globalAlpha = 1;
            if (s.dash !== "none") ctx.strokeRect(x0, y0, w, h);
            else if (sel) { ctx.globalAlpha = 0.6; ctx.lineWidth = 1; ctx.strokeStyle = "#48da7d"; ctx.setLineDash([3, 3]); ctx.strokeRect(x0, y0, w, h); }
            ctx.globalAlpha = 1;
            if (d.text) this.label(ctx, d.text, x0 + 5 * k, y0 + 13 * k, s.color, "left");
            break;
          }
          case "fib": this.drawFib(ctx, d, g, s, W); break;
          case "pos": this.drawPos(ctx, d, g); break;
          case "measure": this.drawMeasure(ctx, d, g); break;
          case "text": {
            if (g.xa === null) break;
            const b = noteBox(d);
            ctx.globalAlpha = 1;
            ctx.setLineDash([]);
            ctx.fillStyle = "rgba(11,11,11,0.88)";
            ctx.strokeStyle = sel ? "#48da7d" : "rgba(244,244,245,0.35)";
            ctx.lineWidth = Math.max(1, k);
            ctx.beginPath();
            ctx.roundRect(g.xa, g.ya! - b.h / 2, b.w, b.h, 4 * k);
            ctx.fill(); ctx.stroke();
            ctx.fillStyle = s.color;
            ctx.font = b.font;
            ctx.textBaseline = "middle";
            ctx.textAlign = "left";
            ctx.fillText(d.text ?? "", g.xa + 6 * k, g.ya! + 0.5);
            break;
          }
        }
        if (sel) { // handles
          ctx.globalAlpha = 1;
          ctx.setLineDash([]);
          ctx.lineWidth = 1.5 * k;
          ctx.fillStyle = d.locked ? "#3a3a3a" : "#0b0b0b";
          ctx.strokeStyle = d.kind === "pos" || d.kind === "measure" ? "#f4f4f5" : s.color;
          const hs: [number | null, number | null][] = d.kind === "hline" ? [[W / 2, g.ya]]
            : d.kind === "vline" ? [[g.xa, H / 2]]
            : [[g.xa, g.ya], [g.xb, g.yb], [g.xb, g.yc]];
          for (const [hx, hy] of hs) {
            if (hx === null || hy === null) continue;
            ctx.beginPath(); ctx.arc(hx, hy, 4.5 * k, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
          }
        }
      }
      ctx.restore();
    });
  }

  private drawFib(ctx: CanvasRenderingContext2D, d: Drawing, g: ReturnType<Drawings["geom"]>, s: Style, W: number) {
    if (g.xa === null || g.xb === null || g.yb === null || g.ya === null) return;
    const k = ui.ts, x0 = Math.min(g.xa, g.xb), x1 = s.extend ? W : Math.max(g.xa, g.xb);
    // the 0.382 - 0.618 zone, lightly filled
    const y382 = this.fibY(d, 0.382), y618 = this.fibY(d, 0.618);
    if (y382 !== null && y618 !== null) {
      ctx.globalAlpha = 0.07; ctx.fillStyle = s.color;
      ctx.fillRect(x0, Math.min(y382, y618), x1 - x0, Math.abs(y618 - y382));
      ctx.globalAlpha = 1;
    }
    ctx.setLineDash([3, 4]); ctx.lineWidth = 1; ctx.globalAlpha = 0.5;
    ctx.beginPath(); ctx.moveTo(g.xa, g.ya); ctx.lineTo(g.xb, g.yb); ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.font = `600 ${Math.round(10 * k)}px Inter, "Segoe UI", system-ui, sans-serif`;
    ctx.textBaseline = "bottom";
    ctx.textAlign = "left";
    for (const l of FIB_LEVELS) {
      const yy = this.fibY(d, l);
      if (yy === null) continue;
      setDash(ctx, s.dash, s.width);
      ctx.lineWidth = l === 0.5 || l === 0.618 ? s.width + 0.5 : s.width;
      ctx.beginPath(); ctx.moveTo(x0, yy); ctx.lineTo(x1, yy); ctx.stroke();
      const price = d.b!.p + (d.a.p - d.b!.p) * l;
      ctx.fillStyle = s.color;
      ctx.fillText(`${l} (${this.fmt(price)})`, x0 + 3 * k, yy - 1);
    }
    if (d.text) this.label(ctx, d.text, x0, Math.min(g.ya, g.yb) - 16 * k, s.color, "left");
  }

  /** Long / short position: entry, target (the second point) and stop; risk:reward and what happened next. */
  private drawPos(ctx: CanvasRenderingContext2D, d: Drawing, g: ReturnType<Drawings["geom"]>) {
    if (g.xa === null || g.xb === null || g.yb === null || g.ya === null || g.yc === null) return;
    const k = ui.ts, x0 = Math.min(g.xa, g.xb), x1 = Math.max(g.xa, g.xb), w = x1 - x0;
    const entry = d.a.p, target = d.b!.p, stop = stopOf(d), long = target >= entry;
    ctx.setLineDash([]);
    ctx.globalAlpha = 0.18; ctx.fillStyle = PROFIT; ctx.fillRect(x0, Math.min(g.ya, g.yb), w, Math.abs(g.yb - g.ya));
    ctx.fillStyle = LOSS; ctx.fillRect(x0, Math.min(g.ya, g.yc), w, Math.abs(g.yc - g.ya));
    ctx.globalAlpha = 1;
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(244,244,245,0.7)";
    ctx.beginPath(); ctx.moveTo(x0, g.ya); ctx.lineTo(x1, g.ya); ctx.stroke();
    ctx.strokeStyle = PROFIT; ctx.beginPath(); ctx.moveTo(x0, g.yb); ctx.lineTo(x1, g.yb); ctx.stroke();
    ctx.strokeStyle = LOSS; ctx.beginPath(); ctx.moveTo(x0, g.yc); ctx.lineTo(x1, g.yc); ctx.stroke();
    const pct = (p: number) => `${p >= entry ? "+" : ""}${((p / entry - 1) * 100).toFixed(2)}%`;
    const rr = Math.abs(entry - stop) > 0 ? Math.abs(target - entry) / Math.abs(entry - stop) : 0;
    const out = this.outcome(d, long);
    const mid = (x0 + x1) / 2, up = (a: number, b: number) => Math.min(a, b);
    this.box(ctx, `Target ${this.fmt(target)}  ${pct(target)}`, mid, long ? up(g.yb, g.ya) - 4 * k : Math.max(g.yb, g.ya) + 4 * k, PROFIT, long ? "above" : "below");
    this.box(ctx, `Stop ${this.fmt(stop)}  ${pct(stop)}`, mid, long ? Math.max(g.yc, g.ya) + 4 * k : up(g.yc, g.ya) - 4 * k, LOSS, long ? "below" : "above");
    const head = `${long ? "Long" : "Short"} ${this.fmt(entry)} · R:R ${rr.toFixed(2)}${d.text ? ` · ${d.text}` : ""}`;
    const tail = out === "target" ? " · target hit" : out === "stop" ? " · stopped" : out === "open" ? " · open" : "";
    this.box(ctx, head + tail, mid, g.ya, out === "target" ? PROFIT : out === "stop" ? LOSS : "#3a3a3a", "middle");
  }

  /** What the candles did after the entry, up to the position's right end: target first, stop first, or neither yet.
   * A candle that touches both counts as stopped (we cannot know the order inside it). */
  private outcome(d: Drawing, long: boolean): "target" | "stop" | "open" | null {
    const c = this.host.candles();
    if (!c || !c.t.length) return null;
    const t0 = Math.min(d.a.t, d.b!.t), t1 = Math.max(d.a.t, d.b!.t), target = d.b!.p, stop = stopOf(d);
    let i = lowerBound(c.t, t0);
    if (i > 0 && c.t[i - 1] <= t0 && (i >= c.t.length || c.t[i] > t0)) i--; // the entry candle itself
    for (; i < c.t.length && c.t[i] <= t1; i++) {
      const hitStop = long ? c.l[i] <= stop : c.h[i] >= stop;
      const hitTarget = long ? c.h[i] >= target : c.l[i] <= target;
      if (hitStop) return "stop";
      if (hitTarget) return "target";
    }
    return "open";
  }

  /** Measure: price and percent change, candles and time, volume and delta of the range. */
  private drawMeasure(ctx: CanvasRenderingContext2D, d: Drawing, g: ReturnType<Drawings["geom"]>) {
    if (g.xa === null || g.xb === null || g.yb === null || g.ya === null) return;
    const k = ui.ts, up = d.b!.p >= d.a.p, col = up ? "#5b9cff" : LOSS;
    const x0 = Math.min(g.xa, g.xb), x1 = Math.max(g.xa, g.xb), y0 = Math.min(g.ya, g.yb), y1 = Math.max(g.ya, g.yb);
    ctx.setLineDash([]);
    ctx.globalAlpha = 0.16; ctx.fillStyle = col; ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    ctx.globalAlpha = 1; ctx.strokeStyle = col; ctx.lineWidth = 1;
    const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
    arrow(ctx, mx, g.ya, mx, g.yb, 6 * k);
    arrow(ctx, g.xa, my, g.xb, my, 6 * k);
    const dp = d.b!.p - d.a.p;
    const t0 = Math.min(d.a.t, d.b!.t), t1 = Math.max(d.a.t, d.b!.t);
    const st = this.rangeStats(t0, t1);
    const line1 = `${dp >= 0 ? "+" : ""}${this.fmt(dp)} (${dp >= 0 ? "+" : ""}${((dp / d.a.p) * 100).toFixed(2)}%)`;
    const line2 = `${st ? `${st.bars} bars, ` : ""}${fmtDuration(t1 - t0)}`;
    const line3 = st ? `Vol ${fmtK(st.vol)} · Δ ${st.delta >= 0 ? "+" : ""}${fmtK(st.delta)}` : "";
    const yLab = up ? y0 - 4 * k : y1 + 4 * k;
    this.box(ctx, [line1, line2, line3].filter(Boolean).join("\n"), mx, yLab, col, up ? "above" : "below");
  }

  private rangeStats(t0: number, t1: number) {
    const c = this.host.candles();
    if (!c || !c.t.length) return null;
    let i = lowerBound(c.t, t0);
    if (i > 0 && c.t[i - 1] < t0 && (i >= c.t.length || c.t[i] > t0)) i--;
    let bars = 0, vol = 0, delta = 0;
    for (; i < c.t.length && c.t[i] <= t1; i++) { bars++; vol += c.bv[i] + c.sv[i]; delta += c.bv[i] - c.sv[i]; }
    return { bars, vol, delta };
  }

  /** While a trend line is drawn or selected: its price change and length at the second end. */
  private trendInfo(ctx: CanvasRenderingContext2D, d: Drawing, x: number, y: number) {
    const dp = d.b!.p - d.a.p, dt = Math.abs(d.b!.t - d.a.t);
    const txt = `${dp >= 0 ? "+" : ""}${this.fmt(dp)} (${dp >= 0 ? "+" : ""}${((dp / d.a.p) * 100).toFixed(2)}%) · ${fmtDuration(dt)}`;
    this.box(ctx, txt, x, y + (dp >= 0 ? -10 : 10) * ui.ts, "#1c1c1c", dp >= 0 ? "above" : "below");
  }

  /** A small filled label box (several lines with \n), centred on x. */
  private box(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, bg: string, where: "above" | "below" | "middle") {
    const k = ui.ts, lines = text.split("\n"), fs = Math.round(10.5 * k), lh = fs + 3 * k;
    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.font = `600 ${fs}px Inter, "Segoe UI", system-ui, sans-serif`;
    const w = Math.max(...lines.map((l) => ctx.measureText(l).width)) + 12 * k, h = lines.length * lh + 6 * k;
    const top = where === "above" ? y - h : where === "below" ? y : y - h / 2;
    if (this.width) x = Math.max(w / 2 + 2, Math.min(this.width - w / 2 - 2, x)); // stay inside the pane
    ctx.fillStyle = bg;
    ctx.beginPath(); ctx.roundRect(x - w / 2, top, w, h, 3 * k); ctx.fill();
    ctx.fillStyle = readableOn(bg);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    lines.forEach((l, i) => ctx.fillText(l, x, top + 3 * k + lh * (i + 0.5)));
    ctx.restore();
  }

  /** A label next to a line, with a dark outline so it reads over candles. */
  private label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, color: string, align: CanvasTextAlign) {
    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.font = `600 ${Math.round(11 * ui.ts)}px Inter, "Segoe UI", system-ui, sans-serif`;
    ctx.textAlign = align;
    ctx.textBaseline = "bottom";
    ctx.lineWidth = 3;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(6,7,10,0.9)";
    ctx.strokeText(text, x, y);
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
    ctx.restore();
  }

  private priceTag(ctx: CanvasRenderingContext2D, W: number, y: number, price: number, color: string) {
    const k = ui.ts, fs = Math.round(10.5 * k), text = this.fmt(price);
    ctx.save();
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    ctx.font = `600 ${fs}px Inter, "Segoe UI", system-ui, sans-serif`;
    const w = ctx.measureText(text).width + 8 * k, h = 16 * k;
    ctx.fillStyle = color;
    ctx.fillRect(W - w - 2, y - h / 2, w, h);
    ctx.fillStyle = readableOn(color);
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(text, W - 6 * k, y + 0.5);
    ctx.restore();
  }

  private timeTag(ctx: CanvasRenderingContext2D, x: number, H: number, t: number, color: string) {
    const k = ui.ts, fs = Math.round(10.5 * k);
    const open = this.magnet ? this.host.candleAt(t)?.[0] ?? t : t; // (the magnet puts it mid-candle: show the candle's time)
    const text = new Date(open * 1000).toISOString().slice(5, 16).replace("T", " ");
    ctx.save();
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    ctx.font = `600 ${fs}px Inter, "Segoe UI", system-ui, sans-serif`;
    const w = ctx.measureText(text).width + 8 * k, h = 16 * k;
    ctx.fillStyle = color;
    ctx.fillRect(x - w / 2, H - h - 2, w, h);
    ctx.fillStyle = readableOn(color);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, x, H - h / 2 - 1.5);
    ctx.restore();
  }

  fmt: (p: number) => string = (p) => p.toFixed(2);
}

function newId() { return Math.random().toString(36).slice(2, 10); }

/** A position's stop: set, or (while it is being placed) half the target distance on the other side. */
function stopOf(d: Drawing) { return d.c?.p ?? d.a.p - (d.b!.p - d.a.p) / 2; }

function lowerBound(a: number[], v: number) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < v) lo = m + 1; else hi = m; }
  return lo;
}

function fmtDuration(s: number) {
  s = Math.round(Math.abs(s));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${s}s`;
}

function fmtK(v: number) {
  const a = Math.abs(v), sg = v < 0 ? "-" : "";
  return a >= 1e6 ? `${sg}${(a / 1e6).toFixed(2)}M` : a >= 1e3 ? `${sg}${(a / 1e3).toFixed(1)}K` : `${sg}${a.toFixed(a >= 100 ? 0 : 1)}`;
}

function arrow(ctx: CanvasRenderingContext2D, x0: number, y0: number, x1: number, y1: number, head: number) {
  const len = Math.hypot(x1 - x0, y1 - y0);
  if (len < 2) return;
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
  if (len < head * 2) return;
  const ang = Math.atan2(y1 - y0, x1 - x0);
  ctx.beginPath();
  ctx.moveTo(x1, y1); ctx.lineTo(x1 - head * Math.cos(ang - 0.45), y1 - head * Math.sin(ang - 0.45));
  ctx.moveTo(x1, y1); ctx.lineTo(x1 - head * Math.cos(ang + 0.45), y1 - head * Math.sin(ang + 0.45));
  ctx.stroke();
}

function setDash(ctx: CanvasRenderingContext2D, dash: Dash, w: number) {
  ctx.lineCap = dash === "dotted" ? "round" : "butt";
  ctx.setLineDash(dash === "dashed" ? [4 * w + 2, 3 * w + 1] : dash === "dotted" ? [0.01, 2 * w + 2] : []);
}

/** Dark text on light colours, light text on dark ones (price tags). */
function readableOn(hex: string) {
  const n = parseInt(hex.slice(1), 16), r = n >> 16, g = (n >> 8) & 255, b = n & 255;
  return 0.299 * r + 0.587 * g + 0.114 * b > 140 ? "#0b0b0b" : "#f4f4f5";
}

/** A note's box: its font and size on screen (the font follows the note's size and the app's text size). */
function noteBox(d: Drawing) {
  const s = styleOf(d), k = ui.ts, fs = Math.round(s.size * k);
  const font = `${s.bold ? 700 : 400} ${fs}px Inter, "Segoe UI", system-ui, sans-serif`;
  measure ??= document.createElement("canvas").getContext("2d");
  measure!.font = font;
  return { font, w: measure!.measureText(d.text ?? "").width + 12 * k, h: fs + 8 * k };
}
let measure: CanvasRenderingContext2D | null = null;

// ---------------------------------------------------------------- the style bar of the selected drawing
const FILL_OPACITY = [0, 0.06, 0.12, 0.2, 0.3, 0.5, 0.7];
const SIZES = [10, 12, 14, 16, 20, 24, 32];
const pct = (v: number) => `${Math.round(v * 100)}%`;
const icon = (path: string) =>
  `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;
const ICONS = {
  extend: icon('<path d="M2 8h10M9 5l3 3-3 3"/><path d="M14 3v10"/>'),
  label: icon('<path d="M3 4h10M8 4v9"/>'),
  dup: icon('<rect x="5" y="5" width="8.5" height="8.5" rx="1"/><path d="M3 10.5V3.5A1 1 0 014 2.5h6.5"/>'),
  lock: icon('<rect x="3.5" y="7.5" width="9" height="6" rx="1"/><path d="M5.5 7.5V5.5a2.5 2.5 0 015 0v2"/>'),
  del: icon('<path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 9h5.6l.7-9"/>'),
};

class StyleBar {
  private el: HTMLDivElement;
  private shownFor: Drawing | null = null;

  constructor(wrap: HTMLElement, private apply: (patch: Partial<Style>) => void, private act: (a: string) => void) {
    this.el = document.createElement("div");
    this.el.className = "draw-style hidden";
    this.el.id = "draw-style";
    // (clicks and keys in the bar must not reach the chart)
    for (const ev of ["pointerdown", "mousedown", "wheel", "dblclick"]) this.el.addEventListener(ev, (e) => e.stopPropagation());
    wrap.appendChild(this.el);
  }

  show(d: Drawing | null) {
    if (!d) { this.el.classList.add("hidden"); this.shownFor = null; return; }
    const s = styleOf(d);
    if (this.shownFor !== d || this.el.dataset.kind !== d.kind) this.build(d.kind);
    this.shownFor = d;
    this.el.classList.remove("hidden");
    const set = (name: string, v: string) => { const e = this.el.querySelector<HTMLInputElement | HTMLSelectElement>(`[data-k="${name}"]`); if (e && document.activeElement !== e) e.value = v; };
    set("color", s.color); set("width", String(s.width)); set("dash", s.dash);
    set("fill", s.fill); set("fillOpacity", String(s.fillOpacity)); set("size", String(s.size));
    this.el.querySelector('[data-k="bold"]')?.classList.toggle("active", s.bold);
    this.el.querySelector('[data-k="extend"]')?.classList.toggle("active", s.extend);
    this.el.querySelector('[data-act="lock"]')?.classList.toggle("active", !!d.locked);
    this.el.querySelector('[data-act="label"]')?.classList.toggle("active", !!d.text);
  }

  private build(kind: Kind) {
    const sel = (k: string, title: string, opts: [string, string][]) =>
      `<select data-k="${k}" title="${title}">${opts.map(([v, t]) => `<option value="${v}">${t}</option>`).join("")}</select>`;
    const color = (k: string, title: string) => `<input type="color" data-k="${k}" title="${title}" />`;
    const label = (t: string) => `<span class="ds-label">${t}</span>`;
    const btn = (attr: string, title: string, inner: string) => `<button class="btn small ds-btn" ${attr} title="${title}">${inner}</button>`;
    const widths = sel("width", "Thickness", [1, 2, 3, 4].map((w) => [String(w), `${w} px`]));
    const dashes: [string, string][] = [["solid", "Solid"], ["dashed", "Dashed"], ["dotted", "Dotted"]];
    const extend = btn('data-k="extend"', "Extend to the right edge", ICONS.extend);
    const lbl = btn('data-act="label"', "Label (or double-click the drawing)", ICONS.label);
    let html = "";
    if (kind === "rect") {
      html = label("Border") + color("color", "Border colour") + widths + sel("dash", "Border style", [...dashes, ["none", "No border"]]) +
        label("Fill") + color("fill", "Fill colour") + sel("fillOpacity", "Fill opacity", FILL_OPACITY.map((v) => [String(v), v ? pct(v) : "None"])) +
        extend + lbl;
    } else if (kind === "text") {
      html = color("color", "Text colour") + sel("size", "Font size", SIZES.map((v) => [String(v), `${v} px`])) +
        `<button class="btn small ds-bold" data-k="bold" title="Bold">B</button>`;
    } else if (kind === "pos") {
      html = label("Long / short") + lbl;
    } else if (kind === "measure") {
      html = label("Measure");
    } else {
      html = color("color", "Colour") + widths + sel("dash", "Line style", dashes) +
        (kind === "trend" || kind === "fib" ? extend : "") + lbl;
    }
    html += '<span class="ds-sep"></span>' + btn('data-act="dup"', "Duplicate (Ctrl+D)", ICONS.dup) +
      btn('data-act="lock"', "Lock: cannot be moved by accident", ICONS.lock) + btn('data-act="del"', "Delete (Del)", ICONS.del);
    this.el.innerHTML = html;
    this.el.dataset.kind = kind;
    for (const e of this.el.querySelectorAll<HTMLElement>("[data-act]")) e.addEventListener("click", () => { e.blur(); this.act(e.dataset.act!); });
    for (const e of this.el.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-k]")) {
      const k = e.dataset.k as keyof Style;
      if (k === "bold" || k === "extend") {
        e.addEventListener("click", () => { e.blur(); this.apply({ [k]: !(this.shownFor && styleOf(this.shownFor)[k]) }); });
        continue;
      }
      const read = () => (k === "color" || k === "fill" || k === "dash" ? e.value : Number(e.value));
      e.addEventListener(e.type === "color" ? "input" : "change", () => { this.apply({ [k]: read() } as Partial<Style>); if (e.tagName === "SELECT") e.blur(); });
    }
  }
}

class DrawPrimitive implements ISeriesPrimitive<Time> {
  private req: (() => void) | null = null;
  private view: IPrimitivePaneView;
  constructor(owner: Drawings) {
    const renderer: IPrimitivePaneRenderer = { draw: (t) => owner.draw(t) };
    this.view = { zOrder: () => "top", renderer: () => renderer };
  }
  attached(p: { requestUpdate: () => void }) { this.req = p.requestUpdate; }
  detached() { this.req = null; }
  paneViews() { return [this.view]; }
  requestUpdate() { this.req?.(); }
}

function segDist(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}
