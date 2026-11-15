import type { CommandResult, TelloSession } from "@gjallarhorn/tello-core";
import type { ControllerBase } from "./controller-base";
import {
  COMMAND_NAMES,
  CONFIRMED_BY_STATE,
  LAND_WHILE_TAKEOFF_HINT,
  NO_REPLY_HINT,
  QUIET_LAND_REFUSALS,
  TIMEOUT_HINT,
} from "./controller-text";

/** The flight log line that records how one command went. */
type ResultRecord = { type: "result"; command: string; ok: boolean; reason?: string; reply?: string; latencyMs: number };

/** Build the flight log record for a command result; reason and reply are only set when there is something to say. */
export function buildResultRecord(command: string, r: CommandResult, startedAt: number): ResultRecord {
  const rec: ResultRecord = { type: "result", command, ok: r.ok, latencyMs: Date.now() - startedAt };
  if (!r.ok) rec.reason = r.reason;
  if (r.reply !== undefined) rec.reply = r.reply;
  return rec;
}

/** Writes land or emergency straight to the kept transport. Sent, not acknowledged. */
export async function rawSend(c: ControllerBase, text: "land" | "emergency"): Promise<CommandResult> {
  const t = c.transport;
  if (!t) return { ok: false, reason: "send-failed", reply: "not connected" };
  c.addLog(`${COMMAND_NAMES[text]} (sent directly, no session)`);
  try {
    await t.send(c.opts.endpoints[c.mode].commandPort, new TextEncoder().encode(text));
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    c.alert =
      text === "emergency"
        ? `EMERGENCY NOT SENT: ${message}. Press Emergency again.`
        : `LAND NOT SENT: ${message}. Press Land again.`;
    c.addLog(`Could not send: ${message}`, "error");
    return { ok: false, reason: "send-failed", reply: message };
  }
  return { ok: true, reply: "sent, not acknowledged" };
}

/** Run one pilot action on the session: show it as pending, log it, record the result, and set the alert, hint and log lines. */
export async function runAction(
  c: ControllerBase,
  text: string,
  run: (s: TelloSession) => Promise<CommandResult>,
  label?: string,
): Promise<CommandResult> {
  const s = c.session;
  if (!s) return { ok: false, reason: "error", reply: "not connected" };
  const startedAt = Date.now();
  const entry = { command: text, sinceMs: startedAt };
  c.pending.push(entry);
  c.addLog(label ?? COMMAND_NAMES[text] ?? text);
  let r: CommandResult;
  try {
    r = await run(s);
  } finally {
    c.pending = c.pending.filter((p) => p !== entry);
  }
  c.opts.recorder?.record(buildResultRecord(text, r, startedAt));
  if (text === "land" || text === "emergency") updateAlert(c, text, r);
  if (text === "land" && c.hint === LAND_WHILE_TAKEOFF_HINT) c.hint = null;
  logOutcome(c, s, text, r);
  return r;
}

/** Set or clear the loud land/emergency alert from the result; cancelled and quiet refusals leave it alone. */
function updateAlert(c: ControllerBase, text: string, r: CommandResult): void {
  if (r.ok) {
    c.alert = null;
  } else if (r.reason !== "cancelled" && !(r.reason === "error" && QUIET_LAND_REFUSALS.has(r.reply ?? ""))) {
    const why = r.reply ?? r.reason;
    c.alert =
      text === "emergency"
        ? `EMERGENCY STOP FAILED: ${why}. Use Land, or wait for auto-land.`
        : `LAND FAILED: ${why}. Press Land again.`;
  }
}

/** Put the outcome of a command in the on-screen log, and set the connect hints when the drone does not answer. */
function logOutcome(c: ControllerBase, s: TelloSession, text: string, r: CommandResult): void {
  if (r.ok) {
    // The takeoff's own ok must not wipe the "landing after takeoff" warning; the land result does.
    if (c.hint !== LAND_WHILE_TAKEOFF_HINT) c.hint = null;
    if (r.reply !== CONFIRMED_BY_STATE) c.addLog("Drone said ok");
    else if (text === "emergency") c.addLog("Emergency confirmed: motors stopped");
    // a land confirmed by state is logged once, as "Landed: motors stopped", by the motorsStopped handler
  } else if (r.reason === "timeout") {
    if (text === "command" && c.mode === "real") {
      c.hint = s.link !== "lost" ? NO_REPLY_HINT : TIMEOUT_HINT;
    }
    c.addLog("No answer from the drone", "error");
  } else if (r.reason === "error") {
    c.addLog(`Drone said: ${r.reply ?? "error"}`, "error");
  } else if (r.reason === "send-failed") {
    c.addLog(`Could not send: ${r.reply ?? "unknown error"}`, "error");
  } else {
    c.addLog("Cancelled");
  }
}
