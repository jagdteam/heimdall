import { TELLO_DEFAULTS, type CommandResult, type TelloCommand } from "@gjallarhorn/tello-core";
import { buildResultRecord } from "./controller-act";
import { ControllerConnect } from "./controller-connect";
import type { ProbeResult } from "./controller-types";

/** A control command for the probe; built here so tello-core stays unchanged. */
function probeCommand(text: string): TelloCommand {
  return { text, kind: "control", priority: 0, timeoutMs: TELLO_DEFAULTS.commandTimeoutMs, expectsReply: true };
}

/** The flight controller's ground probe. */
export class ControllerProbe extends ControllerConnect {
  /**
   * Ground-only questions to the drone: sdk?, wifi?, downvision 1 (then downvision 0 if it said ok,
   * to put the front camera back). Refused unless on the ground.
   */
  protected async probeGround(): Promise<ProbeResult> {
    const s = this.session;
    if (!s || s.basePhase !== "sdk" || this.latest?.h !== 0) return { ok: false, message: "Only on the ground" };
    const results: Array<{ command: string; reply: string }> = [];
    /** Send one probe command, keep its reply, and record and log it. */
    const ask = async (text: string): Promise<CommandResult> => {
      const startedAt = Date.now();
      const r = await s.run(probeCommand(text));
      const reply = r.ok ? r.reply : (r.reply ?? r.reason);
      results.push({ command: text, reply });
      this.opts.recorder?.record(buildResultRecord(text, r, startedAt));
      this.addLog(`Probe ${text}: ${reply}`);
      return r;
    };
    await ask("sdk?");
    await ask("wifi?");
    const dv = await ask("downvision 1");
    if (dv.ok && dv.reply === "ok") await ask("downvision 0");
    return { ok: true, results };
  }
}
