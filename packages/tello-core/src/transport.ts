/**
 * Platform-neutral UDP access used by all of tello-core.
 * Mobile implements it with a native module (sockets bound to the Tello Wi-Fi network);
 * desktop implements it with Node's dgram. The core never imports platform code.
 */
export interface UdpTransport {
  /** Send bytes to the drone on the given port. */
  send(port: number, data: Uint8Array): Promise<void>;
  /** Listen for datagrams on a port. Returns a function that unsubscribes. */
  onMessage(port: number, handler: (data: Uint8Array) => void): () => void;
  /** Close all sockets and drop all handlers. */
  close(): Promise<void>;
}
