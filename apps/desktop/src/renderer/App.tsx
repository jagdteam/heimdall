import { useEffect, useMemo, useRef, useState } from "react";
import type { Snapshot } from "../main/controller";
import { HoldToFire } from "./hold-to-fire";
import {
  onBlur,
  onKeyDown,
  onKeyUp,
  onPointerDown,
  onPointerEnd,
  onVmChange,
  shouldFire,
  type InputDeps,
} from "./flight-input";
import type { UiAction, UiSource } from "../main/flight-types";
import type { ScanResult } from "../main/wifi-types";
import { pendingText, viewModel } from "./view-model";

const INITIAL: Snapshot = {
  phase: "idle",
  basePhase: "idle",
  link: "lost",
  battery: null,
  heightCm: null,
  log: [],
  droneIp: "",
  mode: "real",
  wifi: { supported: false, connected: false, ssid: null, onTello: false, signalPct: null },
  hint: null,
  stale: false,
  nonStandardIp: false,
  alert: null,
  logPath: null,
  pending: null,
};

/** Run an IPC call; log a failure instead of dropping it silently. */
function report(what: string, p: Promise<unknown>): void {
  p.catch((err: unknown) => console.error(`${what} failed`, err));
}

/** Tell the flight log what the pilot just did (before the action itself, so the order reads right). */
function ui(action: UiAction, source: UiSource): void {
  report("uiEvent", window.gjallarhorn.uiEvent(action, source));
}

export function App() {
  const [snap, setSnap] = useState<Snapshot>(INITIAL);
  const [progress, setProgress] = useState(0);
  const vm = viewModel(snap);
  const [scan, setScan] = useState<ScanResult | "scanning" | null>(null);
  const [joinMsg, setJoinMsg] = useState<string | null>(null);
  const [hasLogs, setHasLogs] = useState(false);
  const [reportMsg, setReportMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const waiting = pendingText(snap.pending, nowMs);
  const hasPending = snap.pending !== null;

  // Tick every 100 ms, only while an action waits for the drone.
  useEffect(() => {
    if (!hasPending) return;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 100);
    return () => clearInterval(id);
  }, [hasPending]);

  // Keep the latest view model for the long-lived key handlers.
  const vmRef = useRef(vm);
  vmRef.current = vm;
  /** How the current emergency hold was started, for the flight log. */
  const holdSource = useRef<UiSource>("key");

  useEffect(() => {
    let alive = true;
    window.gjallarhorn
      .getSnapshot()
      .then((s) => {
        if (alive) setSnap(s);
      })
      .catch((err: unknown) => console.error("getSnapshot failed", err));
    const off = window.gjallarhorn.onSnapshot(setSnap);
    return () => {
      alive = false;
      off();
    };
  }, []);

  useEffect(() => {
    window.gjallarhorn
      .hasLogs()
      .then(setHasLogs)
      .catch((err: unknown) => console.error("hasLogs failed", err));
  }, [snap.logPath]);

  const openReport = () => {
    setReportMsg(null);
    window.gjallarhorn
      .openLastReport()
      .then((r) => setReportMsg(r.ok ? null : r.message))
      .catch((err: unknown) => {
        console.error("openLastReport failed", err);
        setReportMsg("Could not open the report");
      });
  };

  const hold = useMemo(
    () =>
      new HoldToFire({
        onFire: () => {
          if (shouldFire(vmRef.current)) {
            ui("emergency", holdSource.current);
            report("emergency", window.gjallarhorn.emergency());
          }
        },
        onCancel: () => ui("emergency-hold-cancel", holdSource.current),
        onProgress: setProgress,
      }),
    [],
  );

  const findWifi = () => {
    ui("find-wifi", "button");
    setScan("scanning");
    setJoinMsg(null);
    window.gjallarhorn
      .scanWifi()
      .then(setScan)
      .catch((err: unknown) => {
        console.error("scanWifi failed", err);
        setScan(null);
      });
  };

  const joinWifi = (ssid: string) => {
    ui("join-wifi", "button");
    setJoinMsg(`Joining ${ssid}…`);
    window.gjallarhorn
      .joinWifi(ssid)
      .then((r) => setJoinMsg(r.message))
      .catch((err: unknown) => {
        console.error("joinWifi failed", err);
        setJoinMsg("Could not join the network");
      });
  };

  const deps = useMemo<InputDeps>(
    () => ({
      getVm: () => vmRef.current,
      land: () => {
        ui("land", "key");
        report("land", window.gjallarhorn.land());
      },
      hold,
    }),
    [hold],
  );

  useEffect(() => {
    onVmChange(vm, deps);
  }, [vm, deps]);

  useEffect(() => {
    const kd = (e: KeyboardEvent) => {
      if (e.code === "Escape" && !e.repeat && vmRef.current.emergencyEnabled && !hold.holding) {
        holdSource.current = "key";
        ui("emergency-hold-start", "key");
      }
      onKeyDown(e, deps);
    };
    const ku = (e: KeyboardEvent) => onKeyUp(e, deps);
    const bl = () => onBlur(deps);
    window.addEventListener("keydown", kd);
    window.addEventListener("keyup", ku);
    window.addEventListener("blur", bl);
    return () => {
      window.removeEventListener("keydown", kd);
      window.removeEventListener("keyup", ku);
      window.removeEventListener("blur", bl);
    };
  }, [deps, hold]);

  return (
    <div className="app">
      {snap.alert && (
        <div className="banner alert" role="alert">
          <span>{snap.alert}</span>
          <button className="small" onClick={() => {
              ui("dismiss-alert", "button");
              report("dismissAlert", window.gjallarhorn.dismissAlert());
            }}>
            Dismiss
          </button>
        </div>
      )}
      {vm.showLostBanner && (
        <div className="banner">
          Connection lost. Sticks are neutral, the drone hovers. It lands itself after 15 s without contact.
        </div>
      )}
      <header className="topbar">
        <span className="brand">Gjallarhorn</span>
        <span className={`chip mode-${snap.mode}`}>{vm.modeLabel}</span>
        {vm.showCustomIp && <span className="chip custom-ip">CUSTOM IP</span>}
        <span className="seg" role="group" aria-label="Drone mode">
          <button
            className={snap.mode === "pretend" ? "on" : ""}
            disabled={!vm.modeEnabled}
            onClick={() => {
              ui("set-mode", "button");
              report("setMode pretend", window.gjallarhorn.setMode("pretend"));
            }}
          >
            Pretend
          </button>
          <button
            className={snap.mode === "real" ? "on" : ""}
            disabled={!vm.modeEnabled}
            onClick={() => {
              ui("set-mode", "button");
              report("setMode real", window.gjallarhorn.setMode("real"));
            }}
          >
            Real
          </button>
        </span>
        <span className="spacer" />
        <span className="ip">{snap.droneIp}</span>
      </header>
      <main className="body">
        <section className="panel">
          <div className="label">STAGE</div>
          <div key={snap.phase} className={`stage flash tone-${vm.stageTone}`}>
            {vm.stageLabel}
          </div>
          <dl className="readouts">
            <div>
              <dt>Battery</dt>
              <dd>{vm.batteryText}</dd>
            </div>
            <div>
              <dt>Height</dt>
              <dd>{vm.heightText}</dd>
            </div>
            <div>
              <dt>Connection</dt>
              <dd>
                <span className={`dot link-${vm.linkText}`} />
                {vm.linkText}
              </dd>
            </div>
          </dl>
          <div className={`wifi tone-${vm.wifiTone}`}>{vm.wifiText}</div>
          {vm.showJoinWifi && (
            <div className="join">
              <button className="small" disabled={scan === "scanning"} onClick={findWifi}>
                Find Tello Wi-Fi
              </button>
              {scan === "scanning" && <span className="muted">Looking…</span>}
              {scan !== null && scan !== "scanning" && scan.ok && scan.networks.length === 0 && (
                <span className="muted">No Tello Wi-Fi found. Is the drone switched on?</span>
              )}
              {scan !== null &&
                scan !== "scanning" &&
                scan.ok &&
                scan.networks.map((n) => (
                  <button key={n} className="small" onClick={() => joinWifi(n)}>
                    Join {n}
                  </button>
                ))}
              {scan !== null && scan !== "scanning" && !scan.ok && (
                <span className="muted">
                  {scan.reason === "location-off"
                    ? "Turn on Windows Location services so the app can see Wi-Fi networks"
                    : (scan.message ?? "Could not look for Wi-Fi networks")}
                </span>
              )}
              {joinMsg && <span className="muted">{joinMsg}</span>}
            </div>
          )}
          <div className="label">LOG</div>
          <ul className="log">
            {snap.log.map((entry, i) => (
              <li key={`${snap.log.length - i}:${entry.time}:${entry.text}`}>
                <span className="time">{entry.time}</span> {entry.text}
              </li>
            ))}
          </ul>
          {(snap.logPath || hasLogs) && (
            <div className="report">
              <button className="link" onClick={openReport}>
                Open flight report
              </button>
              {reportMsg && <span className="muted"> {reportMsg}</span>}
            </div>
          )}
          {waiting && <div className={waiting.amber ? "amber" : "waiting"}>{waiting.text}</div>}
          {snap.hint && <div className="amber">{snap.hint}</div>}
        </section>
        <section className="heightbar" aria-label="Height">
          <div className="label">HEIGHT</div>
          <div className="scale">200 cm</div>
          <div className="track">
            <span className="tick" style={{ bottom: `${(80 / 200) * 100}%` }}>
              <span className="tick-label">hover</span>
            </span>
            <svg
              className="glyph"
              style={{ bottom: `${vm.heightPct * 100}%` }}
              viewBox="0 0 32 16"
              width="32"
              height="16"
              aria-hidden="true"
            >
              <circle cx="5" cy="5" r="4" />
              <circle cx="27" cy="5" r="4" />
              <rect x="9" y="6" width="14" height="6" rx="2" />
            </svg>
          </div>
          <div className="scale">0</div>
        </section>
        <section className="controls">
          <div className="connect-wrap">
            <button
              className={`btn${vm.connectedTone ? " connected" : ""}`}
              disabled={!vm.connectEnabled}
              onClick={() => {
                ui("connect", "button");
                report("connect", window.gjallarhorn.connect());
              }}
            >
              {vm.connectLabel}
            </button>
            {vm.disconnectEnabled && (
              <button
                className="link"
                onClick={() => {
                  ui("disconnect", "button");
                  report("disconnect", window.gjallarhorn.disconnect());
                }}
              >
                Disconnect
              </button>
            )}
          </div>
          <button className="btn" disabled={!vm.takeoffEnabled} onClick={() => {
              ui("takeoff", "button");
              report("takeoff", window.gjallarhorn.takeoff());
            }}>
            Take off
          </button>
          <button className="btn" disabled={!vm.takeoffEnabled} onClick={() => {
              ui("hop", "button");
              report("hop", window.gjallarhorn.hop());
            }}>
            Hop test
          </button>
          <button className="btn accent" disabled={!vm.landEnabled} onClick={() => {
              ui("land", "button");
              report("land", window.gjallarhorn.land());
            }}>
            Land
            <span className="hint">Space</span>
          </button>
          <button
            className="btn danger"
            disabled={!vm.emergencyEnabled}
            onPointerDown={(e) => {
              if (e.button === 0 && vm.emergencyEnabled && !hold.holding) {
                holdSource.current = "pointer";
                ui("emergency-hold-start", "pointer");
              }
              onPointerDown(e, deps);
            }}
            onPointerUp={() => onPointerEnd(deps)}
            onPointerLeave={() => onPointerEnd(deps)}
            onPointerCancel={() => onPointerEnd(deps)}
          >
            <span className="fill" style={{ width: `${Math.round(progress * 100)}%` }} />
            <span className="text">
              Emergency stop
              <span className="hint">hold 1 s · Esc</span>
            </span>
          </button>
        </section>
      </main>
    </div>
  );
}
