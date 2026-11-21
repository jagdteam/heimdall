import dgram from "node:dgram";

/** Pause for ms milliseconds. */
export const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Open a UDP socket on localhost with any free port and resolve once it is bound. */
export function bind(): Promise<dgram.Socket> {
  return new Promise((resolve) => {
    const s = dgram.createSocket("udp4");
    s.bind(0, "127.0.0.1", () => resolve(s));
  });
}
