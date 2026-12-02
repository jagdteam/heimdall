// Types only, so the renderer config (no Node types) can import them.
export interface WifiStatus {
  supported: boolean;
  connected: boolean;
  ssid: string | null;
  onTello: boolean;
  /** Signal strength 0-100, null when unknown. */
  signalPct: number | null;
  /** False when joining a Tello network from here is not supported (macOS); absent means true. */
  canJoin?: boolean;
}

export type ScanResult =
  | { ok: true; networks: string[] }
  | { ok: false; reason: "unsupported" | "location-off" | "error"; message?: string };

export interface JoinResult {
  ok: boolean;
  message: string;
}
