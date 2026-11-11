import type { DroneMode, DroneEndpoint } from "./controller";

/** Builds the real and pretend drone endpoints from environment variables. */
export function buildEndpoints(
  env: Record<string, string | undefined>,
  warn: (msg: string) => void = console.warn,
): Record<DroneMode, DroneEndpoint> {
  return {
    real: {
      mode: "real",
      droneIp: env.GJALLARHORN_DRONE_IP ?? "192.168.10.1",
      commandPort: parsePort("GJALLARHORN_COMMAND_PORT", env.GJALLARHORN_COMMAND_PORT, 8889, warn),
      // Always the same local port: the drone keeps replying to the first client endpoint it saw.
      localCommandPort: parsePort("GJALLARHORN_LOCAL_COMMAND_PORT", env.GJALLARHORN_LOCAL_COMMAND_PORT, 8889, warn),
      statePort: parsePort("GJALLARHORN_STATE_PORT", env.GJALLARHORN_STATE_PORT, 8890, warn),
    },
    pretend: {
      mode: "pretend",
      droneIp: "127.0.0.1",
      commandPort: parsePort("GJALLARHORN_FAKE_COMMAND_PORT", env.GJALLARHORN_FAKE_COMMAND_PORT, 8889, warn),
      localCommandPort: 0,
      statePort: parsePort("GJALLARHORN_FAKE_STATE_PORT", env.GJALLARHORN_FAKE_STATE_PORT, 8890, warn),
    },
  };
}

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

/**
 * True when a page URL belongs to our own renderer: the dev server's origin in development,
 * any file:// page in production.
 */
export function isTrustedUrl(url: string | undefined, devUrl: string | undefined): boolean {
  if (!url) return false;
  try {
    if (devUrl) return new URL(url).origin === new URL(devUrl).origin;
    return new URL(url).protocol === "file:";
  } catch {
    return false;
  }
}
