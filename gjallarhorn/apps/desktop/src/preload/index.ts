import { contextBridge, ipcRenderer } from "electron";
import type { Snapshot } from "../main/controller";

contextBridge.exposeInMainWorld("gjallarhorn", {
  connect: () => ipcRenderer.invoke("gj:connect"),
  takeoff: () => ipcRenderer.invoke("gj:takeoff"),
  hop: () => ipcRenderer.invoke("gj:hop"),
  land: () => ipcRenderer.invoke("gj:land"),
  retryLand: () => ipcRenderer.invoke("gj:retryLand"),
  emergency: () => ipcRenderer.invoke("gj:emergency"),
  setMode: (mode: "pretend" | "real") => ipcRenderer.invoke("gj:setMode", mode),
  probe: () => ipcRenderer.invoke("gj:probe"),
  video: (on: boolean) => ipcRenderer.invoke("gj:video", on),
  mark: () => ipcRenderer.invoke("gj:mark"),
  hold: (source: "button" | "pad" | "key") => ipcRenderer.invoke("gj:hold", source),
  holdOff: (why: "blur" | "hidden") => ipcRenderer.invoke("gj:hold-off", why),
  home: (source: "button" | "pad" | "key") => ipcRenderer.invoke("gj:home", source),
  setHome: () => ipcRenderer.invoke("gj:set-home"),
  disconnect: () => ipcRenderer.invoke("gj:disconnect"),
  reset: () => ipcRenderer.invoke("gj:reset"),
  confirmOnGround: () => ipcRenderer.invoke("gj:confirmOnGround"),
  dismissAlert: () => ipcRenderer.invoke("gj:dismissAlert"),
  uiEvent: (action: string, source: string) => ipcRenderer.invoke("gj:uiEvent", action, source),
  setSticks: (s: { lr: number; fb: number; ud: number; yaw: number }) => ipcRenderer.invoke("gj:sticks", s),
  hasLogs: () => ipcRenderer.invoke("gj:hasLogs"),
  openLastReport: () => ipcRenderer.invoke("gj:openLastReport"),
  scanWifi: () => ipcRenderer.invoke("gj:scanWifi"),
  joinWifi: (ssid: string) => ipcRenderer.invoke("gj:joinWifi", ssid),
  getSnapshot: () => ipcRenderer.invoke("gj:snapshot"),
  onSnapshot: (cb: (s: Snapshot) => void) => {
    /** Strip the IPC event object so the page only sees the snapshot. */
    const handler = (_event: unknown, s: Snapshot) => cb(s);
    ipcRenderer.on("gj:snapshot", handler);
    return () => {
      ipcRenderer.removeListener("gj:snapshot", handler);
    };
  },
});
