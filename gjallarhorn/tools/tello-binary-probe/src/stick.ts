// Stick payload (id 0x50, type 0x60): five 11-bit fields LSB-first in a 48-bit LE value:
// roll, pitch, throttle, yaw, fast flag (bit 44). Bytes 6-10: hour, minute, second, ms lo, ms hi.
export const STICK_CENTER = 1024;

/** A neutral stick packet payload: four axes at center, fast flag off, then the current time of day. */
export function neutralStickPayload(now: Date): Uint8Array {
  let v = 0n;
  const axes = [STICK_CENTER, STICK_CENTER, STICK_CENTER, STICK_CENTER];
  axes.forEach((a, i) => {
    v |= BigInt(a) << BigInt(11 * i);
  });
  // fast flag (bit 44) stays 0
  const out = new Uint8Array(11);
  for (let i = 0; i < 6; i++) out[i] = Number((v >> BigInt(8 * i)) & 0xffn);
  const ms = now.getMilliseconds();
  out[6] = now.getHours();
  out[7] = now.getMinutes();
  out[8] = now.getSeconds();
  out[9] = ms & 0xff;
  out[10] = (ms >> 8) & 0xff;
  return out;
}
