import { closeSync, existsSync, mkdirSync, openSync, writeSync } from "node:fs";
import { join } from "node:path";
import type { FlightEventInput, Recorder, SessionInfo } from "./flight-types";

export type { FlightEvent, FlightEventInput, UiAction, UiSource } from "./flight-types";

/** Local date and time as YYYYMMDD-HHMMSS, used in the log file name. */
function stamp(d: Date): string {
  /** Two-digit zero padding for the date parts. */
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

  /** Remember the folder to write into and the clock (replaceable so tests can control time). */
  constructor(opts: { dir: string; now?: () => number }) {
    this.dir = opts.dir;
    this.now = opts.now ?? Date.now;
  }

  /** The open log file's path, or null when no log is open. */
  get path(): string | null {
    return this.file;
  }

  /** Open a new log file (never overwriting an older one), write the session line, and return the file path. */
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

  /** Append one event line with its wall-clock time and the ms since start; a write failure is swallowed so recording never breaks flying. */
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

  /** Close the log file; safe to call when nothing is open. */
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
