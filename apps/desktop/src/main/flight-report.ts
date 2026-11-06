import type { FlightEvent } from "./flight-types";

/** Parse a .jsonl flight log. Lines that are not JSON objects with a string `type` and numeric `ms` are skipped. */
export function parseFlightLog(jsonl: string): FlightEvent[] {
  const out: FlightEvent[] = [];
  for (const line of jsonl.split(/\r?\n/)) {
    if (line.trim() === "") continue;
    try {
      const v: unknown = JSON.parse(line);
      if (typeof v !== "object" || v === null || Array.isArray(v)) continue;
      const o = v as Record<string, unknown>;
      if (typeof o.type !== "string" || typeof o.ms !== "number") continue;
      out.push(o as unknown as FlightEvent);
    } catch {
      // skip a corrupt line
    }
  }
  return out;
}

function esc(v: unknown): string {
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

type Ev<T extends FlightEvent["type"]> = Extract<FlightEvent, { type: T }>;
type Pt = { x: number; y: number };
interface Series {
  name: string;
  color: string;
  pts: Pt[];
}
interface Marker {
  x: number;
  label: string;
  kind: "ui" | "cmd" | "fail";
}

const W = 960;
const H = 170;
const PAD = { l: 52, r: 14, t: 22, b: 22 };
const KIND_COLOR = { ui: "#6aa9ff", cmd: "#f5b84b", fail: "#ff5c5c" } as const;

const fmt = (n: number, d = 1) => (Number.isInteger(n) ? String(n) : n.toFixed(d));
const secs = (ms: number) => `+${(ms / 1000).toFixed(2)} s`;

function num(e: Record<string, unknown>, k: string): number | null {
  const v = e[k];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function niceRange(lo: number, hi: number): [number, number] {
  if (lo === hi) return [lo - 1, hi + 1];
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

function chart(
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
  const xs = (x: number) => PAD.l + (maxX > 0 ? (x / maxX) * (W - PAD.l - PAD.r) : 0);
  const ys = (y: number) => H - PAD.b - ((y - y0) / (y1 - y0)) * (H - PAD.t - PAD.b);
  const parts: string[] = [];
  for (let i = 0; i <= 4; i++) {
    const v = y0 + ((y1 - y0) * i) / 4;
    parts.push(
      `<line x1="${PAD.l}" x2="${W - PAD.r}" y1="${ys(v).toFixed(1)}" y2="${ys(v).toFixed(1)}" class="grid"/>` +
        `<text x="${PAD.l - 6}" y="${(ys(v) + 4).toFixed(1)}" class="axis" text-anchor="end">${esc(fmt(v, 1))}</text>`,
    );
  }
  const ticks = Math.min(10, Math.max(1, Math.floor(maxX)));
  for (let i = 0; i <= ticks; i++) {
    const x = (maxX * i) / ticks;
    parts.push(
      `<text x="${xs(x).toFixed(1)}" y="${H - 6}" class="axis" text-anchor="middle">${esc(fmt(x, 1))}s</text>`,
    );
  }
  markers.forEach((m, i) => {
    const x = xs(Math.min(m.x, maxX)).toFixed(1);
    parts.push(
      `<g data-marker="${esc(m.label)}" data-marker-kind="${m.kind}">` +
        `<line x1="${x}" x2="${x}" y1="${PAD.t - 4}" y2="${H - PAD.b}" stroke="${KIND_COLOR[m.kind]}" stroke-width="1" stroke-dasharray="4 3"/>` +
        `<text x="${Number(x) + 3}" y="${PAD.t + 6 + (i % 3) * 10}" class="mark" fill="${KIND_COLOR[m.kind]}">${esc(m.label)}</text></g>`,
    );
  });
  for (const s of series) {
    const d = s.pts.map((p) => `${xs(p.x).toFixed(1)},${ys(p.y).toFixed(1)}`).join(" ");
    parts.push(`<polyline fill="none" stroke="${s.color}" stroke-width="1.6" points="${d}"/>`);
  }
  return `<section class="chart">${head}<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(title)}">${parts.join("")}</svg></section>`;
}

function details(e: FlightEvent): string {
  switch (e.type) {
    case "session":
      return `${e.mode} drone ${e.droneIp} (command ${e.commandPort}, state ${e.statePort}) app ${e.appVersion}`;
    case "ui":
      return `${e.action} (${e.source})`;
    case "send":
      return `port ${e.port}: ${e.text}`;
    case "recv":
      return `port ${e.port}: ${e.text}${e.hex ? ` [hex ${e.hex}]` : ""}`;
    case "result":
      return `${e.command} ${e.ok ? "ok" : "FAILED"}${e.reason ? ` (${e.reason})` : ""}${
        e.reply !== undefined ? ` reply: ${e.reply}` : ""
      } in ${e.latencyMs} ms`;
    case "phase":
      return `${e.phase} (base ${e.basePhase})`;
    case "link":
      return e.status;
    case "wifi":
      return `${e.connected ? (e.ssid ?? "connected") : "not connected"}${e.signalPct !== null ? ` ${e.signalPct}%` : ""}`;
    case "hint":
    case "alert":
      return e.text ?? "(cleared)";
    case "error":
      return e.message;
    case "log":
      return e.text;
    default:
      return "";
  }
}

const CSS = `
:root{color-scheme:dark}
body{background:#12151b;color:#dde3ee;font:14px/1.45 system-ui,Segoe UI,sans-serif;margin:0;padding:24px;max-width:1040px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #2a303c;padding-bottom:4px}
h3{font-size:13px;margin:14px 0 2px;font-weight:600}.unit{color:#8a93a6;font-weight:400}.key{margin-left:10px;font-weight:400}
.muted{color:#8a93a6}.bad{color:#ff7b7b}
dl.sum{display:grid;grid-template-columns:max-content 1fr;gap:4px 18px}dl.sum dt{color:#8a93a6}dl.sum dd{margin:0}
ul{margin:2px 0;padding-left:20px}
svg{background:#181c24;border:1px solid #262c38;border-radius:4px}
.grid{stroke:#262c38;stroke-width:1}.axis{fill:#8a93a6;font-size:10px}.mark{font-size:9px}
table{border-collapse:collapse;width:100%;font-size:12.5px}td,th{text-align:left;padding:3px 8px;border-bottom:1px solid #222834;vertical-align:top}
th{color:#8a93a6}td.t{white-space:nowrap;font-variant-numeric:tabular-nums}td.k{white-space:nowrap}tr.fail td{color:#ff7b7b}
`;

export function renderFlightReport(events: FlightEvent[], title: string): string {
  const session = events.find((e): e is Ev<"session"> => e.type === "session");
  const endMs = events.reduce((m, e) => Math.max(m, e.ms), 0);
  const maxX = endMs / 1000;

  // ---- series ----
  const states = events.filter((e): e is Ev<"state"> => e.type === "state");
  const pts = (get: (e: Ev<"state">) => number | null): Pt[] => {
    const out: Pt[] = [];
    for (const e of states) {
      const y = get(e);
      if (y !== null) out.push({ x: e.ms / 1000, y });
    }
    return out;
  };
  const key = (k: string) => (e: Ev<"state">) => num(e, k);
  const accel = (e: Ev<"state">): number | null => {
    const a = num(e, "agx");
    const b = num(e, "agy");
    const c = num(e, "agz");
    return a === null || b === null || c === null ? null : Math.sqrt(a * a + b * b + c * c);
  };
  const wifiPts: Pt[] = [];
  for (const e of events) if (e.type === "wifi" && e.signalPct !== null) wifiPts.push({ x: e.ms / 1000, y: e.signalPct });

  // ---- markers ----
  const markers: Marker[] = [];
  for (const e of events) {
    const x = e.ms / 1000;
    if (e.type === "ui") markers.push({ x, label: `ui ${e.action}`, kind: "ui" });
    else if (e.type === "send" && (e.text === "takeoff" || e.text === "land" || e.text === "emergency"))
      markers.push({ x, label: `send ${e.text}`, kind: "cmd" });
    else if (e.type === "result" && !e.ok) markers.push({ x, label: `failed ${e.command}`, kind: "fail" });
    else if (e.type === "link" && e.status === "lost") markers.push({ x, label: "link lost", kind: "fail" });
    else if (e.type === "error") markers.push({ x, label: "error", kind: "fail" });
  }

  // ---- summary ----
  const heights = states.map((e) => num(e, "h")).filter((v): v is number => v !== null);
  const bats = states.map((e) => num(e, "bat")).filter((v): v is number => v !== null);
  const results = events.filter((e): e is Ev<"result"> => e.type === "result");
  const failed = results.filter((r) => !r.ok);
  const lostPeriods: Array<{ start: number; len: number; open: boolean }> = [];
  let lostAt: number | null = null;
  for (const e of events) {
    if (e.type !== "link") continue;
    if (e.status === "lost" && lostAt === null) lostAt = e.ms;
    else if (e.status !== "lost" && lostAt !== null) {
      lostPeriods.push({ start: lostAt, len: e.ms - lostAt, open: false });
      lostAt = null;
    }
  }
  if (lostAt !== null) lostPeriods.push({ start: lostAt, len: endMs - lostAt, open: true });
  const wifis = events.filter((e): e is Ev<"wifi"> => e.type === "wifi");
  const alerts = events.filter((e): e is Extract<FlightEvent, { type: "hint" | "alert" }> => e.type === "alert" && e.text !== null);

  const list = (items: string[]) => (items.length ? `<ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul>` : "none");
  const summary = `<dl class="sum">
<dt>Started</dt><dd>${esc(session?.t ?? events[0]?.t ?? "unknown")}</dd>
<dt>Duration</dt><dd>${esc((endMs / 1000).toFixed(1))} s</dd>
<dt>Mode</dt><dd>${esc(session?.mode ?? "unknown")}</dd>
<dt>Drone IP</dt><dd>${esc(session?.droneIp ?? "unknown")}</dd>
<dt>Max height</dt><dd>${heights.length ? `${esc(Math.max(...heights))} cm` : "no data"}</dd>
<dt>Min battery</dt><dd>${bats.length ? `${esc(Math.min(...bats))} %` : "no data"}</dd>
<dt>Commands</dt><dd>${results.length}</dd>
<dt>Failed results</dt><dd class="${failed.length ? "bad" : ""}">${list(
    failed.map(
      (r) =>
        `${esc(r.command)} FAILED at ${esc(secs(r.ms))}: ${esc(r.reason ?? "unknown")}${
          r.reply !== undefined ? `, reply &quot;${esc(r.reply)}&quot;` : ""
        } (${esc(r.latencyMs)} ms)`,
    ),
  )}</dd>
<dt>Link lost</dt><dd>${list(
    lostPeriods.map(
      (p) => `lost at ${esc(secs(p.start))} for ${esc((p.len / 1000).toFixed(2))} s${p.open ? " (until the end of the log)" : ""}`,
    ),
  )}</dd>
<dt>Wi-Fi changes</dt><dd>${list(wifis.map((w) => `${esc(secs(w.ms))}: ${esc(details(w))}`))}</dd>
<dt>Alerts</dt><dd>${list(alerts.map((a) => `${esc(secs(a.ms))}: ${esc(a.text)}`))}</dd>
</dl>`;

  const charts = [
    chart(
      "Height",
      "cm",
      [
        { name: "h", color: "#5ad1a0", pts: pts(key("h")) },
        { name: "tof", color: "#b48cff", pts: pts(key("tof")) },
      ],
      markers,
      maxX,
    ),
    chart("Battery", "%", [{ name: "bat", color: "#f5b84b", pts: pts(key("bat")) }], markers, maxX, [0, 100]),
    chart(
      "Attitude",
      "degrees",
      [
        { name: "pitch", color: "#6aa9ff", pts: pts(key("pitch")) },
        { name: "roll", color: "#ff8fb1", pts: pts(key("roll")) },
        { name: "yaw", color: "#5ad1a0", pts: pts(key("yaw")) },
      ],
      markers,
      maxX,
    ),
    chart("Acceleration magnitude", "sqrt(agx²+agy²+agz²), look for spikes (impacts)", [
      { name: "|a|", color: "#ff7b7b", pts: pts(accel) },
    ], markers, maxX),
    chart("Wi-Fi signal", "%", [{ name: "signal", color: "#6aa9ff", pts: wifiPts }], markers, maxX, [0, 100]),
  ].join("\n");

  const rows = events
    .filter((e) => e.type !== "state" && e.type !== "rc")
    .map((e) => {
      const bad = (e.type === "result" && !e.ok) || e.type === "error" || (e.type === "log" && e.level === "error") || (e.type === "link" && e.status === "lost");
      return `<tr${bad ? ' class="fail"' : ""}><td class="t">${esc(secs(e.ms))}</td><td class="k">${esc(e.type)}</td><td>${esc(details(e))}</td></tr>`;
    })
    .join("\n");

  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>${esc(title)}</title><style>${CSS}</style></head>
<body>
<h1>${esc(title)}</h1>
<p class="muted">Gjallarhorn flight report. Times are seconds since the log started. Dashed lines: blue = pilot action, amber = takeoff/land/emergency sent, red = failure.</p>
<h2>Summary</h2>
${summary}
<h2>Charts</h2>
${charts}
<h2>Timeline</h2>
<table><thead><tr><th>Time</th><th>Type</th><th>Details</th></tr></thead><tbody>
${rows}
</tbody></table>
</body></html>
`;
}
