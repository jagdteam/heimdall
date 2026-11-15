import type { ProbeState } from "./probe-types";

/** Bytes as a hex string. */
export const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");
/** A number as "0x" plus at least two hex digits. */
export const h = (n: number) => "0x" + n.toString(16).padStart(2, "0");
/** A number with d decimals, or "-" when there is none. */
const f = (n: number | undefined, d = 3) => (n === undefined ? "-" : n.toFixed(d));

/** The first view line: connection state and how the log ack went. */
function connectionLine(s: ProbeState): string {
  const ack =
    s.logAck.workedType === undefined
      ? s.logAck.sent.length
        ? "sent " + s.logAck.sent.map(h).join(",") + ", waiting"
        : "-"
      : "worked with type " + h(s.logAck.workedType);
  return `connected: ${s.connected ? "yes" : "no"}   log ack: ${ack}`;
}

/** The text lines of the live view: connection, flight status, MVO, IMU, packet counts and unknown ids. */
export function renderView(s: ProbeState): string[] {
  const fl = s.flight;
  const lines: string[] = [];
  lines.push(connectionLine(s));
  lines.push(`height: ${fl ? fl.height_dm + " dm" : "-"}   battery: ${fl ? fl.battery_pct + " %" : "-"}   down_visual: ${fl ? fl.flags.down_visual : "-"}   light: ${s.light ? s.light.value : "-"}   wifi: ${s.wifi ?? "-"}`);
  const m = s.mvo;
  lines.push(m ? `MVO count ${m.count}  vel raw (${m.vx}, ${m.vy}, ${m.vz})` : "MVO: no data yet");
  lines.push(m ? `    pos_a ${f(m.pos_a)}  pos_b ${f(m.pos_b)}  pos_c ${f(m.pos_c)}  uncertainty ${f(m.uncertainty, 4)}` : "");
  const i = s.imu;
  lines.push(i ? `IMU quat w,x,y,z (${i.quat.map((v) => f(v)).join(", ")})  temp ${f(i.temperature, 2)}` : "IMU: no data yet");
  lines.push("packets by id: " + (Object.entries(s.counts).map(([k, v]) => `${k}=${v}`).join(" ") || "-"));
  lines.push("unknown ids: " + (s.unknownIds.map(h).join(" ") || "-")); // empty lines (no MVO) are dropped below
  return lines.filter((l) => l !== "");
}
