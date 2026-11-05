// Types only, so the renderer config (no Node types) can import them.
export interface WifiStatus {
  supported: boolean;
  connected: boolean;
  ssid: string | null;
  onTello: boolean;
}

export type ScanResult =
  | { ok: true; networks: string[] }
  | { ok: false; reason: "unsupported" | "location-off" | "error"; message?: string };

export interface JoinResult {
  ok: boolean;
  message: string;
}
