import { join } from "node:path";
import { app, BrowserWindow, ipcMain } from "electron";
import { TELLO_DEFAULTS } from "@gjallarhorn/tello-core";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "./controller";

const droneIp = process.env.GJALLARHORN_DRONE_IP ?? TELLO_DEFAULTS.ip;
const commandPort = Number(process.env.GJALLARHORN_COMMAND_PORT ?? 8889);
const statePort = Number(process.env.GJALLARHORN_STATE_PORT ?? 8890);

let win: BrowserWindow | undefined;

const controller = new FlightController(
  {
    droneIp,
    createTransport: () =>
      createNodeUdpTransport({ droneIp, commandPort, statePort, bindAddress: "0.0.0.0" }),
    session: { commandPort, statePort },
  },
  (s: Snapshot) => {
    if (win && !win.isDestroyed()) win.webContents.send("gj:snapshot", s);
  },
);

function createWindow(): void {
  win = new BrowserWindow({
    width: 1000,
    height: 640,
    title: "Gjallarhorn",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: join(__dirname, "../preload/index.cjs"),
    },
  });
  const devUrl = process.env.ELECTRON_RENDERER_URL;
  if (devUrl) void win.loadURL(devUrl);
  else void win.loadFile(join(__dirname, "../renderer/index.html"));
}

ipcMain.handle("gj:connect", () => controller.connect());
ipcMain.handle("gj:takeoff", () => controller.takeoff());
ipcMain.handle("gj:land", () => controller.land());
ipcMain.handle("gj:emergency", () => controller.emergency());
ipcMain.handle("gj:snapshot", () => controller.snapshot());

void app.whenReady().then(createWindow);

app.on("window-all-closed", () => {
  void controller.close().finally(() => app.quit());
});
