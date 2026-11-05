import type { CommandResult } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../main/controller";

export interface GjallarhornApi {
  connect(): Promise<CommandResult>;
  takeoff(): Promise<CommandResult>;
  land(): Promise<CommandResult>;
  emergency(): Promise<CommandResult>;
  getSnapshot(): Promise<Snapshot>;
  onSnapshot(cb: (s: Snapshot) => void): () => void;
}

declare global {
  interface Window {
    gjallarhorn: GjallarhornApi;
  }
}
