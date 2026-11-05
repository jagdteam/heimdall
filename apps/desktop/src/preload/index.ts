import { contextBridge, ipcRenderer } from "electron";
import type { Snapshot } from "../main/controller";

contextBridge.exposeInMainWorld("gjallarhorn", {
  connect: () => ipcRenderer.invoke("gj:connect"),
  takeoff: () => ipcRenderer.invoke("gj:takeoff"),
  land: () => ipcRenderer.invoke("gj:land"),
  emergency: () => ipcRenderer.invoke("gj:emergency"),
  getSnapshot: () => ipcRenderer.invoke("gj:snapshot"),
  onSnapshot: (cb: (s: Snapshot) => void) => {
    const handler = (_event: unknown, s: Snapshot) => cb(s);
    ipcRenderer.on("gj:snapshot", handler);
    return () => {
      ipcRenderer.removeListener("gj:snapshot", handler);
    };
  },
});
