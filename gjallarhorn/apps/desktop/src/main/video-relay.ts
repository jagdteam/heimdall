import dgram from "node:dgram";

/** The relay only ever sends on this machine; the vision code listens here (drone/, HMDL-46). */
export const RELAY_HOST = "127.0.0.1";

/** The local port the raw video goes to (Johnny, 2026-11-15). Read with --relay-port 11112. */
export const DEFAULT_RELAY_PORT = 11112;

/**
 * Sends every video datagram, unchanged and at once, to one local UDP port for the vision code.
 * Nothing listening there is normal (UDP just drops it), so send errors are counted, never thrown.
 */
export class VideoRelay {
  /** Datagrams the socket accepted. */
  sent = 0;
  /** Datagrams the socket refused. */
  errors = 0;
  private readonly sock: dgram.Socket;
  private closed = false;

  /** Open the sending socket; it binds an ephemeral port on first send. */
  constructor(readonly port: number) {
    this.sock = dgram.createSocket("udp4");
    this.sock.on("error", () => {
      this.errors++;
    });
  }

  /** Forward one datagram; returns at once. */
  send(data: Uint8Array): void {
    if (this.closed) return;
    this.sock.send(data, this.port, RELAY_HOST, (err) => {
      if (err) this.errors++;
      else this.sent++;
    });
  }

  /** Close the socket; safe to call more than once. */
  close(): Promise<void> {
    if (this.closed) return Promise.resolve();
    this.closed = true;
    return new Promise((resolve) => {
      try {
        this.sock.close(() => resolve());
      } catch {
        resolve(); // already closed by an error
      }
    });
  }
}
