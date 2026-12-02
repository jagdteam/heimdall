import { resolve } from "node:path";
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

/** Drone state publishing settings: either on, with everything needed, or off with the missing names. */
export type DroneStateConfig =
  | {
      enabled: true;
      host: string;
      port: number;
      password: string;
      caFile: string;
      keyPath: string;
      publishPretend: boolean;
    }
  | { enabled: false; missing: string[]; message: string };

const DRONE_STATE_REQUIRED = ["MQTT_HOST", "MQTT_TELLO_01_PASSWORD", "MQTT_CA_FILE", "DRONE_PRIVATE_KEY_PATH"] as const;

/**
 * Reads the drone state publishing settings. Publishing is on only when all four required
 * variables are set; otherwise the result names the missing ones (names only, never values).
 * A relative path is taken from `repoRoot`.
 */
export function droneStateConfig(env: Record<string, string | undefined>, repoRoot: string): DroneStateConfig {
  const missing = DRONE_STATE_REQUIRED.filter((name) => !env[name]);
  if (missing.length > 0) {
    return {
      enabled: false,
      missing: [...missing],
      message: `Drone state publishing is off; set ${missing.join(", ")} to turn it on`,
    };
  }
  return {
    enabled: true,
    host: env.MQTT_HOST as string,
    port: parseTcpPort(env.MQTT_PORT),
    password: env.MQTT_TELLO_01_PASSWORD as string,
    caFile: resolve(repoRoot, env.MQTT_CA_FILE as string),
    keyPath: resolve(repoRoot, env.DRONE_PRIVATE_KEY_PATH as string),
    publishPretend: env.GJALLARHORN_PUBLISH_PRETEND === "1",
  };
}

/** MQTT_PORT as a number; 8883 (MQTT over TLS) when unset or not a valid port. */
function parseTcpPort(raw: string | undefined): number {
  const n = raw !== undefined && /^\d+$/.test(raw) ? Number(raw) : Number.NaN;
  return Number.isInteger(n) && n >= 1 && n <= 65535 ? n : 8883;
}
