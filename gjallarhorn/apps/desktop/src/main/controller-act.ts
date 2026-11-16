import type { CommandResult, TelloSession } from "@gjallarhorn/tello-core";
import { ControllerBase } from "./controller-base";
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

/** The flight controller's pilot actions: run a command on the session, or send land or emergency straight to the socket. */
export class ControllerActions extends ControllerBase {
  /** Writes land or emergency straight to the kept transport. Sent, not acknowledged. */
  protected async rawSend(text: "land" | "emergency"): Promise<CommandResult> {
    const t = this.transport;
    if (!t) return { ok: false, reason: "send-failed", reply: "not connected" };
    this.addLog(`${COMMAND_NAMES[text]} (sent directly, no session)`);
    try {
      await t.send(this.opts.endpoints[this.mode].commandPort, new TextEncoder().encode(text));
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      this.alert =
        text === "emergency"
          ? `EMERGENCY NOT SENT: ${message}. Press Emergency again.`
          : `LAND NOT SENT: ${message}. Press Land again.`;
      this.addLog(`Could not send: ${message}`, "error");
      return { ok: false, reason: "send-failed", reply: message };
    }
    return { ok: true, reply: "sent, not acknowledged" };
  }

  /** Run one pilot action on the session: show it as pending, log it, record the result, and set the alert, hint and log lines. */
  protected async runAction(
    text: string,
    run: (s: TelloSession) => Promise<CommandResult>,
    label?: string,
  ): Promise<CommandResult> {
    const s = this.session;
    if (!s) return { ok: false, reason: "error", reply: "not connected" };
    const startedAt = Date.now();
    const entry = { command: text, sinceMs: startedAt };
    this.pending.push(entry);
    this.addLog(label ?? COMMAND_NAMES[text] ?? text);
    let r: CommandResult;
    try {
      r = await run(s);
    } finally {
      this.pending = this.pending.filter((p) => p !== entry);
    }
    this.opts.recorder?.record(buildResultRecord(text, r, startedAt));
    if (text === "land" || text === "emergency") this.updateAlert(text, r);
    if (text === "land" && this.hint === LAND_WHILE_TAKEOFF_HINT) this.hint = null;
    this.logOutcome(s, text, r);
    return r;
  }

  /** Set or clear the loud land/emergency alert from the result; cancelled and quiet refusals leave it alone. */
  private updateAlert(text: string, r: CommandResult): void {
    if (r.ok) {
      this.alert = null;
    } else if (r.reason !== "cancelled" && !(r.reason === "error" && QUIET_LAND_REFUSALS.has(r.reply ?? ""))) {
      const why = r.reply ?? r.reason;
      this.alert =
        text === "emergency"
          ? `EMERGENCY STOP FAILED: ${why}. Use Land, or wait for auto-land.`
          : `LAND FAILED: ${why}. Press Land again.`;
    }
  }

  /** Put the outcome of a command in the on-screen log, and set the connect hints when the drone does not answer. */
  private logOutcome(s: TelloSession, text: string, r: CommandResult): void {
    if (r.ok) {
      // The takeoff's own ok must not wipe the "landing after takeoff" warning; the land result does.
      if (this.hint !== LAND_WHILE_TAKEOFF_HINT) this.hint = null;
      if (r.reply !== CONFIRMED_BY_STATE) this.addLog("Drone said ok");
      else if (text === "takeoff") this.addLog("Flying: no reply from the drone yet, but its height shows it took off");
      else if (text === "emergency") this.addLog("Emergency confirmed: motors stopped");
      // a land confirmed by state is logged once, as "Landed: motors stopped", by the motorsStopped handler
    } else if (r.reason === "timeout") {
      if (text === "command" && this.mode === "real") {
        this.hint = s.link !== "lost" ? NO_REPLY_HINT : TIMEOUT_HINT;
      }
      this.addLog("No answer from the drone", "error");
    } else if (r.reason === "error") {
      this.addLog(`Drone said: ${r.reply ?? "error"}`, "error");
    } else if (r.reason === "send-failed") {
      this.addLog(`Could not send: ${r.reply ?? "unknown error"}`, "error");
    } else {
      this.addLog("Cancelled");
    }
  }
}
