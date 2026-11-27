import { createHmac, timingSafeEqual } from "node:crypto";
import dgram from "node:dgram";
import type { TrackerMessage, TrackerSource } from "./tracker-types";

export type { TrackerMessage, TrackerSource } from "./tracker-types";

/** The environment variable holding the shared key: unpadded base64url of at least MIN_KEY_BYTES bytes. */
export const KEY_ENV = "HEIMDALL_TRACKER_KEY";
export const MIN_KEY_BYTES = 32;
/** The local address and port the live tracker sends to. */
export const TRACKER_HOST = "127.0.0.1";
export const TRACKER_PORT = 11113;
/** A message older than this, counted from the frame's arrival, is refused. */
export const MAX_AGE_MS = 500;
/** A message stamped further ahead of the clock than this is refused. */
export const MAX_FUTURE_MS = 100;
/** No accepted message for this long counts as a tracker restart: the sequence check starts over. */
export const RESTART_GAP_MS = 1000;
/** Refusals are logged at most once per this many ms. */
export const REFUSAL_LOG_MS = 5000;

export type RefusalReason = "malformed" | "bad_mac" | "too_old" | "too_new" | "not_newer";

export type KeyResult = { ok: true; key: Buffer } | { ok: false; reason: string };

/** The key from an environment value. Failures name the variable only and never hold the key. */
export function parseKey(text: string | undefined): KeyResult {
  if (!text) return { ok: false, reason: `${KEY_ENV} is not set; it must be unpadded base64url of ${MIN_KEY_BYTES}+ bytes` };
  if (!/^[A-Za-z0-9_-]+$/.test(text) || text.length % 4 === 1) {
    return { ok: false, reason: `${KEY_ENV} is not unpadded base64url` };
  }
  const key = Buffer.from(text, "base64url");
  if (key.length < MIN_KEY_BYTES) {
    return { ok: false, reason: `${KEY_ENV} holds ${key.length} bytes; it needs at least ${MIN_KEY_BYTES}` };
  }
  return { ok: true, key };
}

const FIELDS = ["v", "seq", "ts", "sent", "dx", "dy", "ok"] as const;

/** The unpadded base64url HMAC-SHA256 of body. */
function mac(key: Buffer, body: Buffer): Buffer {
  return Buffer.from(createHmac("sha256", key).update(body).digest("base64url"), "ascii");
}

/** The body's fields, or null when they are not exactly the agreed fields in the agreed types. */
function parseBody(body: Buffer): TrackerMessage | null {
  let f: unknown;
  try {
    f = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(body));
  } catch {
    return null;
  }
  if (typeof f !== "object" || f === null || Array.isArray(f)) return null;
  const o = f as Record<string, unknown>;
  const keys = Object.keys(o);
  const want: string[] = [...FIELDS];
  if (keys.length === FIELDS.length + 1) want.push("ds");
  if (keys.length !== want.length || keys.some((k, i) => k !== want[i])) return null;
  const isInt = (x: unknown): x is number => typeof x === "number" && Number.isInteger(x);
  const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
  if (!isInt(o.v) || o.v !== 1 || !isInt(o.seq) || !isInt(o.ts) || !isInt(o.sent)) return null;
  if (!isNum(o.dx) || !isNum(o.dy) || typeof o.ok !== "boolean") return null;
  let ds = 1;
  if ("ds" in o) {
    if (!isNum(o.ds) || o.ds <= 0) return null;
    ds = o.ds;
  }
  return { seq: o.seq, ts: o.ts, dx: o.dx, dy: o.dy, ds, ok: o.ok };
}

/**
 * Check one datagram (body, a dot, 43 characters of signature) like verify_datagram in the Python reference.
 * Refusal order: malformed, bad_mac, too_old, too_new, not_newer.
 */
export function verifyDatagram(
  datagram: Buffer,
  key: Buffer,
  nowMs: number,
  lastSeq: number | null,
): { ok: true; msg: TrackerMessage } | { ok: false; reason: RefusalReason } {
  const dot = datagram.lastIndexOf(0x2e);
  if (dot <= 0) return { ok: false, reason: "malformed" };
  const body = datagram.subarray(0, dot);
  const sig = datagram.subarray(dot + 1);
  if (sig.length !== 43) return { ok: false, reason: "malformed" };
  if (!timingSafeEqual(sig, mac(key, body))) return { ok: false, reason: "bad_mac" };
  const msg = parseBody(body);
  if (msg === null) return { ok: false, reason: "malformed" };
  if (nowMs - msg.ts > MAX_AGE_MS) return { ok: false, reason: "too_old" };
  if (msg.ts - nowMs > MAX_FUTURE_MS) return { ok: false, reason: "too_new" };
  if (lastSeq !== null && msg.seq <= lastSeq) return { ok: false, reason: "not_newer" };
  return { ok: true, msg };
}

export interface TrackerListenerOptions {
  /** The key text (the value of HEIMDALL_TRACKER_KEY). */
  keyText: string | undefined;
  host?: string;
  port?: number;
  /** Clock in epoch ms; default Date.now. */
  now?: () => number;
  /** Where refusal log lines go; default console.warn. */
  log?: (line: string) => void;
}

/** Listens for the live tracker's signed UDP messages, verifies them and passes the accepted ones on. */
export class TrackerListener implements TrackerSource {
  /** How many datagrams were refused, by reason. */
  readonly refusals: Record<RefusalReason, number> = { malformed: 0, bad_mac: 0, too_old: 0, too_new: 0, not_newer: 0 };
  private key: Buffer | null = null;
  private sock: dgram.Socket | null = null;
  private lastSeq: number | null = null;
  private lastAcceptedAt = 0;
  private pendingRefusals: Partial<Record<RefusalReason, number>> = {};
  private lastRefusalLogAt = -Infinity;
  private failure: string | null;
  private readonly handlers = new Set<(m: TrackerMessage) => void>();
  private readonly now: () => number;

  constructor(private readonly opts: TrackerListenerOptions) {
    this.now = opts.now ?? Date.now;
    const k = parseKey(opts.keyText);
    if (k.ok) this.key = k.key;
    this.failure = k.ok ? "the tracker port is not open yet" : k.reason;
  }

  get available(): boolean {
    return this.key !== null && this.sock !== null && this.failure === null;
  }

  get reason(): string | null {
    return this.failure;
  }

  /** Bind the socket. With no usable key nothing is bound. A busy port makes the listener unavailable (never throws). */
  start(): Promise<void> {
    const key = this.key;
    if (key === null || this.sock !== null) return Promise.resolve();
    const port = this.opts.port ?? TRACKER_PORT;
    const sock = dgram.createSocket("udp4");
    return new Promise((resolve) => {
      sock.once("error", (err: Error & { code?: string }) => {
        this.failure = err.code === "EADDRINUSE" ? `the tracker port ${port} is busy` : `the tracker port ${port} cannot be opened`;
        sock.close();
        resolve();
      });
      sock.on("message", (data) => this.receive(data, key));
      sock.bind(port, this.opts.host ?? TRACKER_HOST, () => {
        sock.removeAllListeners("error");
        sock.on("error", () => {});
        this.sock = sock;
        this.failure = null;
        resolve();
      });
    });
  }

  /** Verify one datagram and pass it on if accepted. Public so tests can feed bytes without a socket. */
  receive(data: Buffer, key: Buffer | null = this.key): void {
    if (key === null) return;
    const now = this.now();
    // The Python tracker restarts seq at 0 every run: after a quiet gap the old seq no longer counts.
    if (this.lastSeq !== null && now - this.lastAcceptedAt > RESTART_GAP_MS) this.lastSeq = null;
    const r = verifyDatagram(data, key, now, this.lastSeq);
    if (!r.ok) {
      this.refusals[r.reason]++;
      this.logRefusal(r.reason, now);
      return;
    }
    this.lastSeq = r.msg.seq;
    this.lastAcceptedAt = now;
    for (const h of [...this.handlers]) {
      try {
        h(r.msg);
      } catch (err) {
        (this.opts.log ?? console.warn)(`Tracker handler failed: ${err instanceof Error ? err.message : String(err)}`);
      }
    }
  }

  /** Count a refusal and, at most once per REFUSAL_LOG_MS, log the counts per reason since the last line. */
  private logRefusal(reason: RefusalReason, now: number): void {
    this.pendingRefusals[reason] = (this.pendingRefusals[reason] ?? 0) + 1;
    if (now - this.lastRefusalLogAt < REFUSAL_LOG_MS) return;
    this.lastRefusalLogAt = now;
    const parts = Object.entries(this.pendingRefusals);
    const total = parts.reduce((n, [, c]) => n + c, 0);
    this.pendingRefusals = {};
    (this.opts.log ?? console.warn)(`Tracker refused ${total} message${total === 1 ? "" : "s"}: ${parts.map(([r, c]) => `${r} ${c}`).join(", ")}`);
  }

  onMessage(handler: (m: TrackerMessage) => void): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }

  /** Close the socket; safe to call twice. */
  close(): Promise<void> {
    const s = this.sock;
    this.sock = null;
    this.failure ??= "the tracker listener is closed";
    if (!s) return Promise.resolve();
    return new Promise((resolve) => s.close(() => resolve()));
  }
}
