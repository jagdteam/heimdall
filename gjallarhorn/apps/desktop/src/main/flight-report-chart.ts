import type { FlightEvent } from "./flight-types";

/** Make a value safe to put inside HTML text or an attribute. */
export function esc(v: unknown): string {
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** One kind of flight log event, picked by its type name. */
export type Ev<T extends FlightEvent["type"]> = Extract<FlightEvent, { type: T }>;
/** A point on a chart: x in seconds, y in the chart's unit. */
export type Pt = { x: number; y: number };
/** One line on a chart. */
export interface Series {
  name: string;
  color: string;
  pts: Pt[];
}
/** A dashed vertical line on a chart that marks one event. */
export interface Marker {
  x: number;
  label: string;
  kind: "ui" | "cmd" | "fail";
}

/** Chart size and inner padding, in SVG units. */
const W = 960;
const H = 170;
const PAD = { l: 52, r: 14, t: 22, b: 22 };
/** Marker colors: blue for pilot actions, amber for commands sent, red for failures. */
const KIND_COLOR = { ui: "#6aa9ff", cmd: "#f5b84b", fail: "#ff5c5c" } as const;

/** Show whole numbers as they are and others with d decimals. */
export const fmt = (n: number, d = 1) => (Number.isInteger(n) ? String(n) : n.toFixed(d));
/** Format a millisecond time stamp as "+1.23 s". */
export const secs = (ms: number) => `+${(ms / 1000).toFixed(2)} s`;

/** Read a field of an event as a finite number, or null when it is missing or not a number. */
export function num(e: Record<string, unknown>, k: string): number | null {
  const v = e[k];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** Widen a value range by 8% on each side so lines do not touch the chart edge (a flat range gets plus and minus 1). */
function niceRange(lo: number, hi: number): [number, number] {
  if (lo === hi) return [lo - 1, hi + 1];
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

/** The horizontal grid lines with their value labels (five lines). */
function gridParts(y0: number, y1: number, ys: (y: number) => number): string[] {
  const parts: string[] = [];
  for (let i = 0; i <= 4; i++) {
    const v = y0 + ((y1 - y0) * i) / 4;
    parts.push(
      `<line x1="${PAD.l}" x2="${W - PAD.r}" y1="${ys(v).toFixed(1)}" y2="${ys(v).toFixed(1)}" class="grid"/>` +
        `<text x="${PAD.l - 6}" y="${(ys(v) + 4).toFixed(1)}" class="axis" text-anchor="end">${esc(fmt(v, 1))}</text>`,
    );
  }
  return parts;
}

/** The time labels along the bottom edge (up to ten). */
function timeLabels(maxX: number, xs: (x: number) => number): string[] {
  const parts: string[] = [];
  const ticks = Math.min(10, Math.max(1, Math.floor(maxX)));
  for (let i = 0; i <= ticks; i++) {
    const x = (maxX * i) / ticks;
    parts.push(
      `<text x="${xs(x).toFixed(1)}" y="${H - 6}" class="axis" text-anchor="middle">${esc(fmt(x, 1))}s</text>`,
    );
  }
  return parts;
}

/** The dashed marker lines with their labels; labels step down three rows so neighbours do not overlap. */
function markerParts(markers: Marker[], maxX: number, xs: (x: number) => number): string[] {
  return markers.map((m, i) => {
    const x = xs(Math.min(m.x, maxX)).toFixed(1);
    return (
      `<g data-marker="${esc(m.label)}" data-marker-kind="${m.kind}">` +
      `<line x1="${x}" x2="${x}" y1="${PAD.t - 4}" y2="${H - PAD.b}" stroke="${KIND_COLOR[m.kind]}" stroke-width="1" stroke-dasharray="4 3"/>` +
      `<text x="${Number(x) + 3}" y="${PAD.t + 6 + (i % 3) * 10}" class="mark" fill="${KIND_COLOR[m.kind]}">${esc(m.label)}</text></g>`
    );
  });
}

/** One chart section: a title with a key, then an SVG with grid, time labels, markers and one polyline per series. */
export function chart(
  title: string,
  unit: string,
  series: Series[],
  markers: Marker[],
  maxX: number,
  fixedY?: [number, number],
): string {
  const all = series.flatMap((s) => s.pts);
  const head = `<h3>${esc(title)} <span class="unit">${esc(unit)}</span> ${series
    .map((s) => `<span class="key" style="color:${s.color}">&#9632; ${esc(s.name)}</span>`)
    .join(" ")}</h3>`;
  if (all.length === 0) return `<section class="chart">${head}<p class="muted">no data</p></section>`;
  const [y0, y1] = fixedY ?? niceRange(Math.min(...all.map((p) => p.y)), Math.max(...all.map((p) => p.y)));
  /** Map a time in seconds to an x position on the chart. */
  const xs = (x: number) => PAD.l + (maxX > 0 ? (x / maxX) * (W - PAD.l - PAD.r) : 0);
  /** Map a value to a y position on the chart (larger values are higher up). */
  const ys = (y: number) => H - PAD.b - ((y - y0) / (y1 - y0)) * (H - PAD.t - PAD.b);
  const parts = [...gridParts(y0, y1, ys), ...timeLabels(maxX, xs), ...markerParts(markers, maxX, xs)];
  for (const s of series) {
    const d = s.pts.map((p) => `${xs(p.x).toFixed(1)},${ys(p.y).toFixed(1)}`).join(" ");
    parts.push(`<polyline fill="none" stroke="${s.color}" stroke-width="1.6" points="${d}"/>`);
  }
  return `<section class="chart">${head}<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(title)}">${parts.join("")}</svg></section>`;
}
