import type { CommandResult, Sticks } from "@gjallarhorn/tello-core";
import type { ActionResult, DroneMode, HoldSource, MarkResult, ProbeResult, Snapshot } from "../main/controller";
import type { UiAction, UiSource } from "../main/flight-types";
import type { JoinResult, ScanResult } from "../main/wifi-types";

export interface GjallarhornApi {
  connect(): Promise<CommandResult>;
  takeoff(): Promise<CommandResult>;
  hop(): Promise<CommandResult>;
  land(): Promise<CommandResult>;
  retryLand(): Promise<CommandResult>;
  emergency(): Promise<CommandResult>;
  setMode(mode: DroneMode): Promise<ActionResult>;
  probe(): Promise<ProbeResult>;
  video(on: boolean): Promise<ActionResult>;
  mark(): Promise<MarkResult>;
  hold(source: HoldSource): Promise<ActionResult>;
  holdOff(why: "blur" | "hidden"): Promise<ActionResult>;
  home(source: HoldSource): Promise<ActionResult>;
  setHome(): Promise<ActionResult>;
  disconnect(): Promise<ActionResult>;
  reset(): Promise<ActionResult>;
  confirmOnGround(): Promise<ActionResult>;
  dismissAlert(): Promise<void>;
  uiEvent(action: UiAction, source: UiSource): Promise<void>;
  setSticks(s: Sticks): Promise<void>;
  hasLogs(): Promise<boolean>;
  openLastReport(): Promise<{ ok: true; path: string } | { ok: false; message: string }>;
  scanWifi(): Promise<ScanResult>;
  joinWifi(ssid: string): Promise<JoinResult>;
  getSnapshot(): Promise<Snapshot>;
  onSnapshot(cb: (s: Snapshot) => void): () => void;
}

declare global {
  interface Window {
    gjallarhorn: GjallarhornApi;
  }
}
