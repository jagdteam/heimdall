import { decodeReply, type UdpTransport } from "@gjallarhorn/tello-core";
import type { Recorder } from "./flight-types";

const RC_WINDOW_MS = 1000;

function printable(data: Uint8Array): string {
  let s = "";
  for (const b of data) if (b >= 0x20 && b <= 0x7e) s += String.fromCharCode(b);
  return s;
}

function hasOther(data: Uint8Array): boolean {
  for (const b of data) if (b < 0x20 || b > 0x7e) return true;
  return false;
}

function hex(data: Uint8Array): string {
  return Array.from(data, (b) => b.toString(16).padStart(2, "0")).join(" ");
}

/**
 * Decorator: records what crosses the transport and forwards everything unchanged.
 * rc frames are not logged one by one: an "rc" event when the text changes, and one per
 * second with the number of frames sent in that second.
 */
export function wrapTransport(inner: UdpTransport, rec: Recorder, commandPort: number): UdpTransport {
  let lastRc: string | null = null;
  let rcCount = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  let lastRcErrorAt = -Infinity;

  const stopTimer = () => {
    if (timer !== undefined) clearInterval(timer);
    timer = undefined;
  };
  const tick = () => {
    if (rcCount > 0 && lastRc !== null) {
      rec.record({ type: "rc", count: rcCount, last: lastRc });
      rcCount = 0;
    } else {
      stopTimer();
    }
  };
  const noteRc = (text: string) => {
    if (text !== lastRc) {
      lastRc = text;
      rcCount = 0;
      rec.record({ type: "rc", count: 1, last: text });
    } else {
      rcCount++;
    }
    if (timer === undefined) {
      timer = setInterval(tick, RC_WINDOW_MS);
      (timer as unknown as { unref?: () => void }).unref?.();
    }
  };

  const wrapped: UdpTransport & { onError?: (h: (e: Error) => void) => () => void } = {
    send(port, data) {
      const text = decodeReply(data);
      if (text.startsWith("rc ")) noteRc(text);
      else rec.record({ type: "send", port, text });
      const isRc = text.startsWith("rc ");
      return inner.send(port, data).catch((err: unknown) => {
        const now = Date.now();
        if (!isRc || now - lastRcErrorAt >= RC_WINDOW_MS) {
          if (isRc) lastRcErrorAt = now;
          const msg = err instanceof Error ? err.message : String(err);
          rec.record({ type: "error", message: `send failed: ${port} ${text}: ${msg}` });
        }
        throw err;
      });
    },
    onMessage(port, handler) {
      return inner.onMessage(port, (data) => {
        if (port === commandPort) {
          const e: { type: "recv"; port: number; text: string; hex?: string } = {
            type: "recv",
            port,
            text: printable(data),
          };
          if (hasOther(data)) e.hex = hex(data);
          rec.record(e);
        }
        handler(data);
      });
    },
    close() {
      stopTimer();
      return inner.close();
    },
  };
  const innerErr = (inner as { onError?: unknown }).onError;
  if (typeof innerErr === "function") {
    wrapped.onError = (h) => (innerErr as (h: (e: Error) => void) => () => void).call(inner, h);
  }
  return wrapped;
}
