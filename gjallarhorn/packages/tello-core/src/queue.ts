import { decodeReply, encodeCommand, type TelloCommand } from "./commands";
import { TELLO_DEFAULTS } from "./defaults";
import type { UdpTransport } from "./transport";

export type CommandResult =
  | { ok: true; reply: string }
  | { ok: false; reason: "error" | "timeout" | "cancelled" | "send-failed"; reply?: string };

export interface CommandQueueOptions {
  port?: number;
  minGapMs?: number;
}

interface Item {
  cmd: TelloCommand;
  resolve: (r: CommandResult) => void;
}

const CANCELLED: CommandResult = { ok: false, reason: "cancelled" };

/**
 * Sends SDK commands one at a time and matches each reply to the command in flight.
 * Never retries anything.
 */
export class CommandQueue {
  private readonly port: number;
  private readonly minGapMs: number;
  private readonly unsubscribe: () => void;
  /** Waiting items: highest rank first, FIFO within a rank. */
  private readonly pending: Item[] = [];
  private current: Item | null = null;
  private timeoutTimer: ReturnType<typeof setTimeout> | undefined;
  private gapTimer: ReturnType<typeof setTimeout> | undefined;
  private gapUntil = 0;
  private disposed = false;
  /** Set while a reply (ok or error) is expected to be late: the next one is consumed, not matched. */
  private swallow: (() => void) | null = null;

  /** Listen for replies on the command port and use the given port and minimum gap (or the defaults). */
  constructor(
    private readonly transport: UdpTransport,
    opts: CommandQueueOptions = {},
  ) {
    this.port = opts.port ?? TELLO_DEFAULTS.commandPort;
    this.minGapMs = opts.minGapMs ?? TELLO_DEFAULTS.minCommandGapMs;
    this.unsubscribe = transport.onMessage(this.port, (data) => this.onDatagram(data));
  }

  /** Queued, not yet sent. */
  get waiting(): number {
    return this.pending.length;
  }

  /** The command sent and waiting for its reply, or null. */
  get inFlight(): TelloCommand | null {
    return this.current ? this.current.cmd : null;
  }

  /**
   * Queue a command. The returned promise never rejects.
   * Throws TypeError synchronously for commands that expect no reply (rc).
   */
  enqueue(cmd: TelloCommand): Promise<CommandResult> {
    if (!cmd.expectsReply) {
      throw new TypeError("rc is sent directly by the rc loop, not queued");
    }
    return new Promise<CommandResult>((resolve) => {
      if (this.disposed) {
        resolve(CANCELLED);
        return;
      }
      const item: Item = { cmd, resolve };
      const rank = cmd.priority;
      if (rank > 0) {
        if (this.current && this.current.cmd.priority < rank) {
          const old = this.current;
          this.current = null;
          this.clearTimeoutTimer();
          old.resolve(CANCELLED);
        }
        for (let i = this.pending.length - 1; i >= 0; i--) {
          if (this.pending[i]!.cmd.priority < rank) this.pending.splice(i, 1)[0]!.resolve(CANCELLED);
        }
      }
      // insert after the last item with rank >= this one (FIFO within a rank)
      let at = this.pending.length;
      while (at > 0 && this.pending[at - 1]!.cmd.priority < rank) at--;
      this.pending.splice(at, 0, item);
      this.pump();
    });
  }

  /** Resolve the command in flight as cancelled and move on. False if nothing is in flight. */
  cancelInFlight(): boolean {
    const old = this.current;
    if (!old) return false;
    this.current = null;
    this.clearTimeoutTimer();
    old.resolve(CANCELLED);
    this.pump();
    return true;
  }

  /** Resolve the command in flight with the given result and move on. False if nothing is in flight. */
  resolveInFlight(result: CommandResult): boolean {
    const item = this.current;
    if (!item) return false;
    this.finish(item, result);
    return true;
  }

  /**
   * Consume the next ok or error reply instead of matching it to a command, then call onConsumed.
   * Used when a command (takeoff) was finished by other means and its own reply may still arrive.
   */
  swallowNextReply(onConsumed: () => void): void {
    this.swallow = onConsumed;
  }

  /** Stop waiting for a late reply to swallow. */
  clearSwallow(): void {
    this.swallow = null;
  }

  /** Unsubscribe, clear timers and resolve everything unsent or in flight as cancelled. */
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.swallow = null;
    this.unsubscribe();
    this.clearTimeoutTimer();
    if (this.gapTimer !== undefined) {
      clearTimeout(this.gapTimer);
      this.gapTimer = undefined;
    }
    const all: Item[] = [];
    if (this.current) all.push(this.current);
    this.current = null;
    all.push(...this.pending.splice(0));
    for (const i of all) i.resolve(CANCELLED);
  }

  /** Send the next waiting command if none is in flight; ordinary commands also wait out the minimum gap. */
  private pump(): void {
    if (this.disposed || this.current) return;
    const item = this.pending[0];
    if (!item) return;
    if (item.cmd.priority === 0) {
      const wait = this.gapUntil - Date.now();
      if (wait > 0) {
        if (this.gapTimer === undefined) {
          this.gapTimer = setTimeout(() => {
            this.gapTimer = undefined;
            this.pump();
          }, wait);
        }
        return;
      }
    }
    this.pending.shift();
    this.dispatch(item);
  }

  /** Mark the item as in flight, start its timeout, and send it; a failed send finishes it as send-failed. */
  private dispatch(item: Item): void {
    this.current = item;
    this.timeoutTimer = setTimeout(() => {
      this.timeoutTimer = undefined;
      this.finish(item, { ok: false, reason: "timeout" });
    }, item.cmd.timeoutMs);
    this.transport.send(this.port, encodeCommand(item.cmd)).then(
      () => undefined,
      (err: unknown) => {
        const message = err instanceof Error ? err.message : String(err);
        this.finish(item, { ok: false, reason: "send-failed", reply: message });
      },
    );
  }

  /** Finish the in-flight item with a result, start the gap timer, and send the next command. */
  private finish(item: Item, result: CommandResult): void {
    if (this.current !== item) return;
    this.current = null;
    this.clearTimeoutTimer();
    this.gapUntil = Date.now() + this.minGapMs;
    item.resolve(result);
    this.pump();
  }

  /** Match a reply to the in-flight command: ok succeeds, error text fails; any other text is the answer to a read query and an error for other commands. Empty text and replies with nothing in flight are dropped. */
  private onDatagram(data: Uint8Array): void {
    const text = decodeReply(data);
    if (text === "") return;
    const swallow = this.swallow;
    if (swallow) {
      const l = text.toLowerCase();
      if (l === "ok" || l.startsWith("error")) {
        this.swallow = null;
        swallow();
        return;
      }
    }
    const item = this.current;
    if (!item) return; // nothing in flight: drop
    // Accepted limit: a late reply to a timed-out command, or to a command cancelled
    // by a pre-empt, that arrives while the next command is in flight is attributed
    // to that next command.
    const lower = text.toLowerCase();
    if (lower === "ok") this.finish(item, { ok: true, reply: text });
    else if (lower.startsWith("error")) this.finish(item, { ok: false, reason: "error", reply: text });
    else if (item.cmd.kind === "read") this.finish(item, { ok: true, reply: text });
    else this.finish(item, { ok: false, reason: "error", reply: text });
  }

  /** Stop the timeout timer if it is running. */
  private clearTimeoutTimer(): void {
    if (this.timeoutTimer !== undefined) {
      clearTimeout(this.timeoutTimer);
      this.timeoutTimer = undefined;
    }
  }
}
