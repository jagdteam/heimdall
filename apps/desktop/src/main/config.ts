/** Reads a UDP port from an env value: an integer 1..65535, else the default plus a warning. */
export function parsePort(
  name: string,
  raw: string | undefined,
  fallback: number,
  warn: (msg: string) => void = console.warn,
): number {
  if (raw === undefined) return fallback;
  const n = /^\d+$/.test(raw) ? Number(raw) : Number.NaN;
  if (Number.isInteger(n) && n >= 1 && n <= 65535) return n;
  warn(`${name}="${raw}" is not a port between 1 and 65535; using ${fallback}`);
  return fallback;
}
