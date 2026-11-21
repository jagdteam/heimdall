import { esc, num, secs, type Ev, type Marker } from "./flight-report-chart";
import type { FlightEvent } from "./flight-types";

/** One plain-text line that says what an event was, for the timeline and the summary lists. */
export function details(e: FlightEvent): string {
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
    case "mark":
      return `Mark ${e.n}`;
    case "video-start":
      return `relay to port ${e.relayPort}${e.file ? `, recording ${e.file}` : ", not recording"}`;
    case "video-first-frame":
      return `${e.codec} ${e.width}x${e.height}, MP4 time 0 = ${new Date(e.epochMs).toISOString()}`;
    case "video-stop":
      return `${e.frames} frames recorded, ${e.skipped} skipped, ${e.relayed} datagrams relayed (${e.relayErrors} failed)${
        e.recordError ? `, recording stopped: ${e.recordError}` : ""
      }`;
    default:
      return "";
  }
}

/** The chart markers: pilot actions, takeoff/land/emergency sends, failed results, link loss and errors. */
export function buildMarkers(events: FlightEvent[]): Marker[] {
  const markers: Marker[] = [];
  for (const e of events) {
    const x = e.ms / 1000;
    if (e.type === "ui") markers.push({ x, label: `ui ${e.action}`, kind: "ui" });
    else if (e.type === "mark") markers.push({ x, label: `Mark ${e.n}`, kind: "ui" });
    else if (e.type === "send" && (e.text === "takeoff" || e.text === "land" || e.text === "emergency"))
      markers.push({ x, label: `send ${e.text}`, kind: "cmd" });
    else if (e.type === "result" && !e.ok) markers.push({ x, label: `failed ${e.command}`, kind: "fail" });
    else if (e.type === "link" && e.status === "lost") markers.push({ x, label: "link lost", kind: "fail" });
    else if (e.type === "error") markers.push({ x, label: "error", kind: "fail" });
  }
  return markers;
}

/** A stretch of time when the link was lost; open means it was still lost at the end of the log. */
interface LostPeriod {
  start: number;
  len: number;
  open: boolean;
}

/** Pair each "link lost" event with the event that ended it; an unfinished loss runs to endMs. */
function lostPeriodsOf(events: FlightEvent[], endMs: number): LostPeriod[] {
  const lostPeriods: LostPeriod[] = [];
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
  return lostPeriods;
}

/** An HTML bullet list, or the word "none" when there is nothing to list. */
const list = (items: string[]) => (items.length ? `<ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul>` : "none");

/** One line per failed command result. */
function failedLines(failed: Ev<"result">[]): string[] {
  return failed.map(
    (r) =>
      `${esc(r.command)} FAILED at ${esc(secs(r.ms))}: ${esc(r.reason ?? "unknown")}${
        r.reply !== undefined ? `, reply &quot;${esc(r.reply)}&quot;` : ""
      } (${esc(r.latencyMs)} ms)`,
  );
}

/** The summary block of the report: start, duration, mode, IP, extremes, and lists of failures, link loss, Wi-Fi changes and alerts. */
export function buildSummary(events: FlightEvent[], endMs: number): string {
  const session = events.find((e): e is Ev<"session"> => e.type === "session");
  const states = events.filter((e): e is Ev<"state"> => e.type === "state");
  const heights = states.map((e) => num(e, "h")).filter((v): v is number => v !== null);
  const bats = states.map((e) => num(e, "bat")).filter((v): v is number => v !== null);
  const results = events.filter((e): e is Ev<"result"> => e.type === "result");
  const failed = results.filter((r) => !r.ok);
  const wifis = events.filter((e): e is Ev<"wifi"> => e.type === "wifi");
  const alerts = events.filter((e): e is Extract<FlightEvent, { type: "hint" | "alert" }> => e.type === "alert" && e.text !== null);
  const lostPeriods = lostPeriodsOf(events, endMs);
  const marks = events.filter((e): e is Ev<"mark"> => e.type === "mark");
  return `<dl class="sum">
<dt>Started</dt><dd>${esc(session?.t ?? events[0]?.t ?? "unknown")}</dd>
<dt>Duration</dt><dd>${esc((endMs / 1000).toFixed(1))} s</dd>
<dt>Mode</dt><dd>${esc(session?.mode ?? "unknown")}</dd>
<dt>Drone IP</dt><dd>${esc(session?.droneIp ?? "unknown")}</dd>
<dt>Max height</dt><dd>${heights.length ? `${esc(Math.max(...heights))} cm` : "no data"}</dd>
<dt>Min battery</dt><dd>${bats.length ? `${esc(Math.min(...bats))} %` : "no data"}</dd>
<dt>Commands</dt><dd>${results.length}</dd>
<dt>Failed results</dt><dd class="${failed.length ? "bad" : ""}">${list(failedLines(failed))}</dd>
<dt>Link lost</dt><dd>${list(
    lostPeriods.map(
      (p) => `lost at ${esc(secs(p.start))} for ${esc((p.len / 1000).toFixed(2))} s${p.open ? " (until the end of the log)" : ""}`,
    ),
  )}</dd>
<dt>Wi-Fi changes</dt><dd>${list(wifis.map((w) => `${esc(secs(w.ms))}: ${esc(details(w))}`))}</dd>
<dt>Marks</dt><dd>${list(marks.map((m) => `Mark ${esc(m.n)} at ${esc(secs(m.ms))}`))}</dd>
<dt>Alerts</dt><dd>${list(alerts.map((a) => `${esc(secs(a.ms))}: ${esc(a.text)}`))}</dd>
</dl>`;
}
