import type { UdpTransport } from "../src/transport";

export interface SentDatagram {
  port: number;
  text: string;
}

export class FakeTransport implements UdpTransport {
  readonly sent: SentDatagram[] = [];
  private readonly handlers = new Map<number, Set<(data: Uint8Array) => void>>();
  private failNext: Error | null = null;
  closed = false;

  send(port: number, data: Uint8Array): Promise<void> {
    if (this.failNext) {
      const err = this.failNext;
      this.failNext = null;
      return Promise.reject(err);
    }
    let text = "";
    for (let i = 0; i < data.length; i++) text += String.fromCharCode(data[i]!);
    this.sent.push({ port, text });
    return Promise.resolve();
  }

  onMessage(port: number, handler: (data: Uint8Array) => void): () => void {
    let set = this.handlers.get(port);
    if (!set) {
      set = new Set();
      this.handlers.set(port, set);
    }
    const mine = set;
    mine.add(handler);
    return () => {
      mine.delete(handler);
    };
  }

  close(): Promise<void> {
    this.closed = true;
    this.handlers.clear();
    return Promise.resolve();
  }

  /** Deliver a datagram (ASCII text) to subscribers of a port. */
  emit(port: number, text: string): void {
    const bytes = new Uint8Array(text.length);
    for (let i = 0; i < text.length; i++) bytes[i] = text.charCodeAt(i) & 0xff;
    this.emitBytes(port, bytes);
  }

  emitBytes(port: number, bytes: Uint8Array): void {
    for (const h of [...(this.handlers.get(port) ?? [])]) h(bytes);
  }

  /** Make the next send reject. */
  failNextSend(message = "send failed"): void {
    this.failNext = new Error(message);
  }

  subscriberCount(port: number): number {
    return this.handlers.get(port)?.size ?? 0;
  }
}
