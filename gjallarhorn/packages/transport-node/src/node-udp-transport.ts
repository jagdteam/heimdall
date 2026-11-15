import dgram from "node:dgram";
import { TELLO_DEFAULTS, type UdpTransport } from "@gjallarhorn/tello-core";

export interface NodeUdpOptions {
  /** Drone IP; default TELLO_DEFAULTS.ip. */
  droneIp?: string;
  /** Drone's command port; default TELLO_DEFAULTS.commandPort. */
  commandPort?: number;
  /** Our command socket's local port; default 0 (any free port). */
  localCommandPort?: number;
  /** LOCAL port we listen on for state; default TELLO_DEFAULTS.statePort. */
  statePort?: number;
  /** LOCAL port we listen on for video; default TELLO_DEFAULTS.videoPort. */
  videoPort?: number;
  /** Default "0.0.0.0". */
  bindAddress?: string;
  /** Default 1048576. */
  videoRecvBufferBytes?: number;
}

type Handler = (data: Uint8Array) => void;

/** UDP transport for Node: one command socket plus listeners for state and video, delivering only datagrams from the drone's IP. */
export class NodeUdpTransport implements UdpTransport {
  private readonly droneIp: string;
  private readonly commandPort: number;
  private readonly statePort: number;
  private readonly videoPort: number;
  private readonly bindAddress: string;
  private readonly videoRecvBufferBytes: number;
  private readonly handlers = new Map<number, Set<Handler>>();
  private readonly errorHandlers = new Set<(err: Error) => void>();
  private readonly extraSockets = new Map<number, dgram.Socket>();
  private closed = false;
  private closePromise: Promise<void> | undefined;

  /** Use createNodeUdpTransport(); the command socket must already be bound. */
  constructor(private readonly cmdSocket: dgram.Socket, opts: NodeUdpOptions = {}) {
    this.droneIp = opts.droneIp ?? TELLO_DEFAULTS.ip;
    this.commandPort = opts.commandPort ?? TELLO_DEFAULTS.commandPort;
    this.statePort = opts.statePort ?? TELLO_DEFAULTS.statePort;
    this.videoPort = opts.videoPort ?? TELLO_DEFAULTS.videoPort;
    this.bindAddress = opts.bindAddress ?? "0.0.0.0";
    this.videoRecvBufferBytes = opts.videoRecvBufferBytes ?? 1048576;
    this.handlers.set(this.commandPort, new Set());
    cmdSocket.on("message", (msg, rinfo) => this.deliver(this.commandPort, msg, rinfo));
    cmdSocket.on("error", (err) => this.reportError(err));
  }

  /** Actual bound local port of the command socket. */
  get localCommandPort(): number {
    return this.cmdSocket.address().port;
  }

  /** Send bytes from the command socket to the drone; rejects when the transport is closed or the send fails. */
  send(port: number, data: Uint8Array): Promise<void> {
    if (this.closed) return Promise.reject(new Error("transport closed"));
    return new Promise((resolve, reject) => {
      this.cmdSocket.send(data, port, this.droneIp, (err) => (err ? reject(err) : resolve()));
    });
  }

  /** Subscribe to datagrams for the command, state or video port (any other port throws); the state and video sockets are opened on first use. */
  onMessage(port: number, handler: Handler): () => void {
    if (port !== this.commandPort && port !== this.statePort && port !== this.videoPort) {
      throw new RangeError(`unsupported port ${port}`);
    }
    if (this.closed) return () => {};
    let set = this.handlers.get(port);
    if (!set) {
      set = new Set();
      this.handlers.set(port, set);
    }
    set.add(handler);
    if (port !== this.commandPort && !this.extraSockets.has(port)) this.openListener(port);
    return () => {
      this.handlers.get(port)?.delete(handler);
    };
  }

  /** Subscribe to socket errors; returns the function that unsubscribes. */
  onError(handler: (err: Error) => void): () => void {
    this.errorHandlers.add(handler);
    return () => {
      this.errorHandlers.delete(handler);
    };
  }

  /** Close every socket once; repeated calls return the same promise. */
  close(): Promise<void> {
    if (this.closePromise) return this.closePromise;
    this.closed = true;
    this.handlers.clear();
    const sockets = [this.cmdSocket, ...this.extraSockets.values()];
    this.extraSockets.clear();
    this.closePromise = Promise.all(
      sockets.map(
        (s) =>
          new Promise<void>((resolve) => {
            try {
              s.close(() => resolve());
            } catch {
              resolve(); // already closed
            }
          }),
      ),
    ).then(() => {
      this.errorHandlers.clear();
    });
    return this.closePromise;
  }

  /** Open and bind a listener socket for a port; on an error it is closed and the error reported. The video socket gets a bigger receive buffer. */
  private openListener(port: number): void {
    const sock = dgram.createSocket("udp4");
    this.extraSockets.set(port, sock);
    sock.on("message", (msg, rinfo) => this.deliver(port, msg, rinfo));
    sock.on("error", (err) => {
      this.extraSockets.delete(port);
      try {
        sock.close();
      } catch {
        // already closed
      }
      this.reportError(err);
    });
    sock.bind(port, this.bindAddress, () => {
      if (port === this.videoPort) {
        try {
          sock.setRecvBufferSize(this.videoRecvBufferBytes);
        } catch (e) {
          this.reportError(e instanceof Error ? e : new Error(String(e)));
        }
      }
    });
  }

  /** Hand a datagram to the handlers of a port, but only if it came from the drone's IP. */
  private deliver(port: number, msg: Buffer, rinfo: dgram.RemoteInfo): void {
    if (rinfo.address !== this.droneIp) return;
    const set = this.handlers.get(port);
    if (!set) return;
    const data = new Uint8Array(msg.buffer, msg.byteOffset, msg.byteLength);
    for (const h of [...set]) h(data);
  }

  /** Tell every error handler about an error. */
  private reportError(err: Error): void {
    for (const h of [...this.errorHandlers]) h(err);
  }
}

/** Bind the command socket first, then build the transport around it. */
export async function createNodeUdpTransport(opts: NodeUdpOptions = {}): Promise<NodeUdpTransport> {
  const sock = dgram.createSocket("udp4");
  await new Promise<void>((resolve, reject) => {
    /** On a bind error, close the socket and reject. */
    const onErr = (err: Error) => {
      try {
        sock.close();
      } catch {
        // ignore
      }
      reject(err);
    };
    sock.once("error", onErr);
    sock.bind(opts.localCommandPort ?? 0, opts.bindAddress ?? "0.0.0.0", () => {
      sock.removeListener("error", onErr);
      resolve();
    });
  });
  return new NodeUdpTransport(sock, opts);
}
