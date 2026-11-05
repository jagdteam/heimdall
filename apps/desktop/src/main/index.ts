import { join } from "node:path";
import { app, BrowserWindow, ipcMain } from "electron";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneMode, type DroneTarget, type Snapshot } from "./controller";
import { parsePort } from "./config";
import { getCurrentWifi, isTelloSsid, joinTello, scanTelloNetworks } from "./wifi";

const env = process.env;
const targets: Record<DroneMode, DroneTarget> = {
  real: {
    mode: "real",
    droneIp: env.GJALLARHORN_DRONE_IP ?? "192.168.10.1",
    commandPort: parsePort("GJALLARHORN_COMMAND_PORT", env.GJALLARHORN_COMMAND_PORT, 8889),
    statePort: parsePort("GJALLARHORN_STATE_PORT", env.GJALLARHORN_STATE_PORT, 8890),
  },
  pretend: {
    mode: "pretend",
    droneIp: "127.0.0.1",
    commandPort: parsePort("GJALLARHORN_FAKE_COMMAND_PORT", env.GJALLARHORN_FAKE_COMMAND_PORT, 8889),
    statePort: parsePort("GJALLARHORN_FAKE_STATE_PORT", env.GJALLARHORN_FAKE_STATE_PORT, 8890),
  },
};

let win: BrowserWindow | undefined;
/** Set once the drone is on the ground (or we gave up waiting), so close/quit can go through. */
let landedForClose = false;
let landingForClose = false;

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
  win.on("close", (event) => {
    if (landedForClose) return;
    if (!controller.isAirborne()) {
      void controller.close();
      return;
    }
    event.preventDefault();
    beginLandThenExit(() => win?.close());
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

/** Land (up to 25 s), then run `then`. Only one landing runs at a time. */
function beginLandThenExit(then: () => void): void {
  if (landingForClose) return;
  landingForClose = true;
  console.log("Landing before closing");
  void controller.closeSafely().finally(() => {
    landedForClose = true;
    then();
  });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!win || win.isDestroyed()) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });

  void app.whenReady().then(createWindow);

  app.on("before-quit", (event) => {
    if (landedForClose) return;
    if (!controller.isAirborne()) {
      void controller.close();
      return;
    }
    event.preventDefault();
    beginLandThenExit(() => app.quit());
  });

  app.on("window-all-closed", () => {
    void controller.close().finally(() => app.quit());
  });
}
