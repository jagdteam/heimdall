import { decodeReply } from "./commands";

export interface TelloState {
  pitch?: number;
  roll?: number;
  yaw?: number;
  vgx?: number;
  vgy?: number;
  vgz?: number;
  templ?: number;
  temph?: number;
  tof?: number;
  h?: number;
  bat?: number;
  baro?: number;
  time?: number;
  agx?: number;
  agy?: number;
  agz?: number;
  /** Unknown keys, raw trimmed value. */
  extra: Record<string, string>;
}

type NumericKey = Exclude<keyof TelloState, "extra">;

const KNOWN: ReadonlySet<string> = new Set<NumericKey>([
  "pitch", "roll", "yaw", "vgx", "vgy", "vgz", "templ", "temph",
  "tof", "h", "bat", "baro", "time", "agx", "agy", "agz",
]);

/** Tolerant parser for the drone's key:val; state packet. Never throws. */
export function parseState(data: Uint8Array | string): TelloState {
  const text = typeof data === "string" ? filterAscii(data) : decodeReply(data);
  const state: TelloState = { extra: {} };
  for (const piece of text.split(";")) {
    const i = piece.indexOf(":");
    if (i < 0) continue;
    const key = piece.slice(0, i).trim();
    const value = piece.slice(i + 1).trim();
    if (key === "" ) continue;
    if (KNOWN.has(key)) {
      const n = Number(value);
      if (value !== "" && Number.isFinite(n)) state[key as NumericKey] = n;
    } else {
      state.extra[key] = value;
    }
  }
  return state;
}

/** Keep only printable ASCII from a string by turning it into bytes (chars above 0xFF become 0) and decoding. */
function filterAscii(s: string): string {
  const bytes = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) bytes[i] = s.charCodeAt(i) > 0xff ? 0 : s.charCodeAt(i);
  return decodeReply(bytes);
}
