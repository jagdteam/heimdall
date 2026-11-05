import { closeSync, existsSync, mkdirSync, openSync, writeSync } from "node:fs";
import { join } from "node:path";
import type { FlightEventInput, Recorder, SessionInfo } from "./flight-types";

export type { FlightEvent, FlightEventInput, UiAction, UiSource } from "./flight-types";

function stamp(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

/** Appends one JSON line per event, synchronously, so a crash loses nothing. */
export class FlightRecorder implements Recorder {
  private fd: number | null = null;
  private file: string | null = null;
  private startedAt = 0;
  private readonly now: () => number;
  private readonly dir: string;

  constructor(opts: { dir: string; now?: () => number }) {
    this.dir = opts.dir;
    this.now = opts.now ?? Date.now;
  }

  get path(): string | null {
    return this.file;
  }

  start(session: SessionInfo): string {
    this.stop();
    mkdirSync(this.dir, { recursive: true });
    this.startedAt = this.now();
    const base = `flight-${stamp(new Date(this.startedAt))}`;
    let n = 1;
    let file = join(this.dir, `${base}.jsonl`);
    while (existsSync(file)) file = join(this.dir, `${base}-${++n}.jsonl`);
    this.fd = openSync(file, "wx");
    this.file = file;
    this.record({ type: "session", ...session });
    return file;
  }

  record(e: FlightEventInput): void {
    if (this.fd === null) return;
    const at = this.now();
    const line = JSON.stringify({ t: new Date(at).toISOString(), ms: at - this.startedAt, ...e });
    try {
      writeSync(this.fd, `${line}\n`);
    } catch {
      // Recording must never break flying.
    }
  }

  stop(): void {
    if (this.fd === null) return;
    try {
      closeSync(this.fd);
    } catch {
      // already closed
    }
    this.fd = null;
  }
}
