import { chart, esc, num, secs, type Ev, type Marker, type Pt } from "./flight-report-chart";
import { buildMarkers, buildSummary, details } from "./flight-report-summary";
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

/** The report's stylesheet, inlined so the HTML file is one self-contained page. */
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

/** Total acceleration from the three axes (agx, agy, agz); null when any axis is missing. */
function accel(e: Ev<"state">): number | null {
  const a = num(e, "agx");
  const b = num(e, "agy");
  const c = num(e, "agz");
  return a === null || b === null || c === null ? null : Math.sqrt(a * a + b * b + c * c);
}

/** The five charts: height, battery, attitude, acceleration and Wi-Fi signal, each with the event markers. */
function buildCharts(events: FlightEvent[], markers: Marker[], maxX: number): string {
  const states = events.filter((e): e is Ev<"state"> => e.type === "state");
  /** Chart points from the state events; a state with no value for the field is skipped. */
  const pts = (get: (e: Ev<"state">) => number | null): Pt[] => {
    const out: Pt[] = [];
    for (const e of states) {
      const y = get(e);
      if (y !== null) out.push({ x: e.ms / 1000, y });
    }
    return out;
  };
  /** Build a getter that reads one numeric field from a state event. */
  const key = (k: string) => (e: Ev<"state">) => num(e, k);
  const wifiPts: Pt[] = [];
  for (const e of events) if (e.type === "wifi" && e.signalPct !== null) wifiPts.push({ x: e.ms / 1000, y: e.signalPct });
  return [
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
}

/** The timeline table rows: every event except state and rc, with failures marked in red. */
function buildRows(events: FlightEvent[]): string {
  return events
    .filter((e) => e.type !== "state" && e.type !== "rc")
    .map((e) => {
      const bad = (e.type === "result" && !e.ok) || e.type === "error" || (e.type === "log" && e.level === "error") || (e.type === "link" && e.status === "lost");
      return `<tr${bad ? ' class="fail"' : ""}><td class="t">${esc(secs(e.ms))}</td><td class="k">${esc(e.type)}</td><td>${esc(details(e))}</td></tr>`;
    })
    .join("\n");
}

/** Build the whole HTML flight report (summary, charts, timeline) from the parsed events of one flight. */
export function renderFlightReport(events: FlightEvent[], title: string): string {
  const endMs = events.reduce((m, e) => Math.max(m, e.ms), 0);
  const summary = buildSummary(events, endMs);
  const charts = buildCharts(events, buildMarkers(events), endMs / 1000);
  const rows = buildRows(events);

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
