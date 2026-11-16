import type { FlightStatus } from "./flight-status";
import type { Imu, Mvo } from "./log";

/** Settings for a probe run; every field is optional. */
export interface ProbeOptions {
  droneIp?: string;
  dronePort?: number;
  localPort?: number;
  videoPort?: number;
  sticks?: boolean;
  logFile?: string;
  /** type byte for the log header ack; spec: 0x50 (TelloPy) or 0x70 (TelloLib), unconfirmed */
  logAckType?: number;
  /** wait for log data after acking before retrying once with the other type byte */
  ackRetryMs?: number;
  connectRetryMs?: number;
  stickIntervalMs?: number;
  viewIntervalMs?: number;
  onView?: (lines: string[]) => void;
  print?: (line: string) => void;
}

/** The smallest and largest value seen so far. */
export type Range = { min: number; max: number };
/** A range that any first value will replace. */
export const emptyRange = (): Range => ({ min: Infinity, max: -Infinity });

/** Everything the probe has learned from the drone so far. */
export interface ProbeState {
  connected: boolean;
  flight?: FlightStatus;
  light?: { value: number; raw_hex: string };
  wifi?: number;
  mvo?: Mvo;
  imu?: Imu;
  counts: Record<string, number>;
  recordCounts: Record<string, number>;
  unknownIds: number[];
  badPackets: number;
  mvoRange: { pos_a: Range; pos_b: Range; pos_c: Range };
  logAck: { sent: number[]; workedType?: number };
}

/** What stop() returns: the totals of a finished run. */
export interface ProbeSummary {
  counts: Record<string, number>;
  recordCounts: Record<string, number>;
  unknownIds: string[];
  badPackets: number;
  mvoRange: ProbeState["mvoRange"];
  logFile: string;
}

/** A running probe: its live state, the local port it bound, the log file, and a way to stop it. */
export interface Probe {
  state: ProbeState;
  localPort: number;
  logFile: string;
  stop(): Promise<ProbeSummary>;
}
