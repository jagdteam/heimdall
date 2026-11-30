import { join } from "node:path";
import { app, BrowserWindow, ipcMain, screen, shell, type IpcMainInvokeEvent } from "electron";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "./controller";
import { buildEndpoints, droneStateConfig, isTrustedUrl } from "./config";
import { startDroneStatePublisher } from "./drone-state-mqtt";
import { FlightRecorder } from "./flight-recorder";
import { newestLog, writeReportFor } from "./flight-report-files";
import { isSticks, isUiAction, isUiSource } from "./flight-types";
import { TrackerListener } from "./tracker-listener";
import { VideoPipeline } from "./video-pipeline";
import { getCurrentWifi, isTelloSsid, joinTello, scanTelloNetworks } from "./wifi";

const env = process.env;
const endpoints = buildEndpoints(env);

// Keep the renderer's timers and input loop running at full speed when the window is hidden,
// covered or in the background: the stick loop must keep sending neutral.
app.commandLine.appendSwitch("disable-renderer-backgrounding");
app.commandLine.appendSwitch("disable-background-timer-throttling");
{
  const existing = app.commandLine.getSwitchValue("disable-features");
  const features = existing ? existing.split(",") : [];
  if (!features.includes("CalculateNativeWinOcclusion")) features.push("CalculateNativeWinOcclusion");
  app.commandLine.appendSwitch("disable-features", features.join(","));
}

let win: BrowserWindow | undefined;
/** Set once the drone is on the ground (or we gave up waiting), so close/quit can go through. */
let landedForClose = false;
let landingForClose = false;

const logDir = env.GJALLARHORN_LOG_DIR ?? join(app.getPath("userData"), "flight-logs");
const recorder = new FlightRecorder({ dir: logDir });

/** The live tracker's signed messages on 127.0.0.1:11113; the key comes from the environment and is never logged. */
const tracker = new TrackerListener({ keyText: env.HEIMDALL_TRACKER_KEY });
void tracker.start();
/** The beacon finder's signed messages on 127.0.0.1:11114 (HMDL-93), same key and envelope as the tracker. */
const beacon = new TrackerListener({ keyText: env.HEIMDALL_TRACKER_KEY, port: 11114 });
void beacon.start();
// Drone state goes to the server only when the MQTT settings and the signing key are all set.
// The built main file is apps/desktop/out/main/index.js, so the repo root is five folders up.
const droneState = droneStateConfig(env, join(__dirname, "../../../../.."));
if (!droneState.enabled) console.log(droneState.message);
const statePublisher = droneState.enabled ? startDroneStatePublisher(droneState) : null;

const controller = new FlightController(
  {
    endpoints,
    recorder,
    appVersion: app.getVersion(),
    onSessionEnd: (path) => {
      try {
        writeReportFor(path);
      } catch (err) {
        console.error("Could not write the flight report", err);
      }
    },
    initialMode: env.GJALLARHORN_MODE === "pretend" ? "pretend" : "real",
    createTransport: (t) =>
      createNodeUdpTransport({
        droneIp: t.droneIp,
        commandPort: t.commandPort,
        localCommandPort: t.localCommandPort,
        statePort: t.statePort,
        bindAddress: "0.0.0.0",
      }),
    startVideo: (o) => new VideoPipeline(o),
    tracker,
    beacon,
    onState: statePublisher ? (st, mode) => statePublisher.handleState(st, mode) : undefined,
  },
  (s: Snapshot) => {
    if (win && !win.isDestroyed()) win.webContents.send("gj:snapshot", s);
  },
);

/** ipcMain.handle that refuses calls from any page that is not our own renderer. */
function handle(channel: string, fn: (event: IpcMainInvokeEvent, ...args: unknown[]) => unknown): void {
  ipcMain.handle(channel, (event, ...args) => {
    if (!isTrustedUrl(event.senderFrame?.url, process.env.ELECTRON_RENDERER_URL)) {
      throw new Error(`Blocked IPC call to ${channel} from an untrusted page`);
    }
    return fn(event, ...args);
  });
}

/** Create the app window with a sandboxed renderer, block popups and outside navigation, ask to land before closing while airborne, and load the UI. */
function createWindow(): void {
  win = new BrowserWindow({
    width: 1000,
    useContentSize: true,
    height: Math.min(1000, screen.getPrimaryDisplay().workAreaSize.height - 80),
    title: "Gjallarhorn",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
      preload: join(__dirname, "../preload/index.cjs"),
    },
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event, url) => {
    if (!isTrustedUrl(url, process.env.ELECTRON_RENDERER_URL)) event.preventDefault();
  });
  win.on("close", (event) => {
    if (landedForClose) return;
    controller.uiEvent("close-window", "window");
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

handle("gj:connect", () => controller.connect());
handle("gj:takeoff", () => controller.takeoff());
handle("gj:hop", () => controller.hop());
handle("gj:land", () => controller.land());
handle("gj:retryLand", () => controller.retryLand());
handle("gj:emergency", () => controller.emergency());
handle("gj:snapshot", () => controller.snapshot());
handle("gj:setMode", (_e, mode) =>
  mode === "pretend" || mode === "real"
    ? controller.setMode(mode)
    : { ok: false, message: "Unknown mode" },
);
handle("gj:probe", () => controller.probe());
handle("gj:video", (_e, on) => (on === true ? controller.startVideo() : controller.stopVideo()));
handle("gj:mark", () => controller.mark());
handle("gj:hold", (_e, source) => controller.hold(source));
handle("gj:hold-off", (_e, why) => controller.releaseHold(why));
handle("gj:home", (_e, source) => controller.home(source));
handle("gj:set-home", () => controller.setHome());
handle("gj:disconnect", () => controller.disconnect());
handle("gj:reset", () => controller.reset());
handle("gj:confirmOnGround", () => controller.confirmOnGround());
handle("gj:dismissAlert", () => controller.dismissAlert());
handle("gj:uiEvent", (_e, action, source) => {
  if (isUiAction(action) && isUiSource(source)) controller.uiEvent(action, source);
});
handle("gj:sticks", (_e, s) => {
  if (isSticks(s)) controller.setSticks(s);
});
handle("gj:hasLogs", () => newestLog(logDir) !== null);
handle("gj:openLastReport", async () => {
  try {
    const log = newestLog(logDir);
    if (!log) return { ok: false, message: "No flight logs yet" };
    const html = writeReportFor(log);
    const err = await shell.openPath(html);
    return err ? { ok: false, message: err } : { ok: true, path: html };
  } catch (err) {
    return { ok: false, message: err instanceof Error ? err.message : String(err) };
  }
});
handle("gj:scanWifi", () => scanTelloNetworks());
handle("gj:joinWifi", (_e, ssid) =>
  typeof ssid === "string" && isTelloSsid(ssid)
    ? joinTello(ssid)
    : { ok: false, message: "Not a Tello network" },
);

/** Read the current Wi-Fi status once and hand it to the controller. */
const pollWifi = (): void => {
  void getCurrentWifi().then((w) => controller.setWifi(w));
};
/** Every 1 s while a session exists (the flight log wants the signal), every 3 s otherwise. */
const schedulePoll = (): void => {
  setTimeout(() => {
    pollWifi();
    schedulePoll();
  }, controller.hasSession() ? 1000 : 3000);
};
schedulePoll();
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

  app.on("will-quit", () => statePublisher?.close());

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
    void controller.close().finally(() => {
      void tracker.close();
      void beacon.close();
      app.quit();
    });
  });
}
