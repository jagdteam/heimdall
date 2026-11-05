import { join } from "node:path";
import { app, BrowserWindow, ipcMain } from "electron";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneMode, type DroneTarget, type Snapshot } from "./controller";
import { getCurrentWifi, isTelloSsid, joinTello, scanTelloNetworks } from "./wifi";

const env = process.env;
const targets: Record<DroneMode, DroneTarget> = {
  real: {
    mode: "real",
    droneIp: env.GJALLARHORN_DRONE_IP ?? "192.168.10.1",
    commandPort: Number(env.GJALLARHORN_COMMAND_PORT ?? 8889),
    statePort: Number(env.GJALLARHORN_STATE_PORT ?? 8890),
  },
  pretend: {
    mode: "pretend",
    droneIp: "127.0.0.1",
    commandPort: Number(env.GJALLARHORN_FAKE_COMMAND_PORT ?? 8889),
    statePort: Number(env.GJALLARHORN_FAKE_STATE_PORT ?? 8890),
  },
};

let win: BrowserWindow | undefined;

const controller = new FlightController(
  {
    targets,
    initialMode: env.GJALLARHORN_MODE === "pretend" ? "pretend" : "real",
    createTransport: (t) =>
      createNodeUdpTransport({
        droneIp: t.droneIp,
        commandPort: t.commandPort,
        statePort: t.statePort,
        bindAddress: "0.0.0.0",
      }),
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
ipcMain.handle("gj:setMode", (_e, mode: unknown) =>
  mode === "pretend" || mode === "real"
    ? controller.setMode(mode)
    : { ok: false, message: "Unknown mode" },
);
ipcMain.handle("gj:disconnect", () => controller.disconnect());
ipcMain.handle("gj:scanWifi", () => scanTelloNetworks());
ipcMain.handle("gj:joinWifi", (_e, ssid: unknown) =>
  typeof ssid === "string" && isTelloSsid(ssid)
    ? joinTello(ssid)
    : { ok: false, message: "Not a Tello network" },
);

const pollWifi = (): void => {
  void getCurrentWifi().then((w) => controller.setWifi(w));
};
setInterval(pollWifi, 3000);
pollWifi();

void app.whenReady().then(createWindow);

app.on("window-all-closed", () => {
  void controller.close().finally(() => app.quit());
});
