import { decodeReply, type UdpTransport } from "@gjallarhorn/tello-core";
import type { Recorder } from "./flight-types";

const RC_WINDOW_MS = 1000;

/** Keep only the printable ASCII characters of a datagram. */
function printable(data: Uint8Array): string {
  let s = "";
  for (const b of data) if (b >= 0x20 && b <= 0x7e) s += String.fromCharCode(b);
  return s;
}

/** True when the datagram holds any byte outside printable ASCII. */
function hasOther(data: Uint8Array): boolean {
  for (const b of data) if (b < 0x20 || b > 0x7e) return true;
  return false;
}

/** Bytes as lowercase hex pairs separated by spaces. */
function hex(data: Uint8Array): string {
  return Array.from(data, (b) => b.toString(16).padStart(2, "0")).join(" ");
}

/** Logs rc frames in a compact way: an event when the text changes, then one count per second. */
class RcLogger {
  private lastRc: string | null = null;
  private rcCount = 0;
  private timer: ReturnType<typeof setInterval> | undefined;
  private lastRcErrorAt = -Infinity;

  /** Keep the recorder that receives the rc events. */
  constructor(private readonly rec: Recorder) {}

  /** Stop the once-per-second timer if it is running. */
  stop(): void {
    if (this.timer !== undefined) clearInterval(this.timer);
    this.timer = undefined;
  }

  /** Write the count of frames since the last tick, or stop the timer when nothing was sent. */
  private tick = (): void => {
    if (this.rcCount > 0 && this.lastRc !== null) {
      this.rec.record({ type: "rc", count: this.rcCount, last: this.lastRc });
      this.rcCount = 0;
    } else {
      this.stop();
    }
  };

  /** Count one rc frame: a changed text is logged at once, an unchanged one only counted. Starts the timer when needed. */
  note(text: string): void {
    if (text !== this.lastRc) {
      this.lastRc = text;
      this.rcCount = 0;
      this.rec.record({ type: "rc", count: 1, last: text });
    } else {
      this.rcCount++;
    }
    if (this.timer === undefined) {
      this.timer = setInterval(this.tick, RC_WINDOW_MS);
      (this.timer as unknown as { unref?: () => void }).unref?.(); // do not keep the process alive for logging
    }
  }

  /** True when a failed rc send should be logged: at most one per second, because rc is sent every 50 ms. */
  allowRcError(): boolean {
    const now = Date.now();
    if (now - this.lastRcErrorAt < RC_WINDOW_MS) return false;
    this.lastRcErrorAt = now;
    return true;
  }
}

/** Write the flight log line for a datagram that arrived on the command port (text, plus hex when it has odd bytes). */
function recordReceived(rec: Recorder, port: number, data: Uint8Array): void {
  const e: { type: "recv"; port: number; text: string; hex?: string } = {
    type: "recv",
    port,
    text: printable(data),
  };
  if (hasOther(data)) e.hex = hex(data);
  rec.record(e);
}

/**
 * Decorator: records what crosses the transport and forwards everything unchanged.
 * rc frames are not logged one by one: an "rc" event when the text changes, and one per
 * second with the number of frames sent in that second.
 */
export function wrapTransport(inner: UdpTransport, rec: Recorder, commandPort: number): UdpTransport {
  const rc = new RcLogger(rec);
  const wrapped: UdpTransport & { onError?: (h: (e: Error) => void) => () => void } = {
    /** Record the command (rc frames are counted instead), then forward it; a failed send is logged and re-thrown. */
    send(port, data) {
      const text = decodeReply(data);
      if (text.startsWith("rc ")) rc.note(text);
      else rec.record({ type: "send", port, text });
      const isRc = text.startsWith("rc ");
      return inner.send(port, data).catch((err: unknown) => {
        if (!isRc || rc.allowRcError()) {
          const msg = err instanceof Error ? err.message : String(err);
          rec.record({ type: "error", message: `send failed: ${port} ${text}: ${msg}` });
        }
        throw err; // the caller must still see the failure
      });
    },
    /** Record datagrams that arrive on the command port, then pass every datagram on unchanged. */
    onMessage(port, handler) {
      return inner.onMessage(port, (data) => {
        if (port === commandPort) recordReceived(rec, port, data);
        handler(data);
      });
    },
    /** Stop the rc timer and close the wrapped transport. */
    close() {
      rc.stop();
      return inner.close();
    },
  };
  const innerErr = (inner as { onError?: unknown }).onError;
  if (typeof innerErr === "function") {
    wrapped.onError = (h) => (innerErr as (h: (e: Error) => void) => () => void).call(inner, h);
  }
  return wrapped;
}
