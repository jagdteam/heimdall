import { useEffect, useMemo, useRef, useState } from "react";
import type { Snapshot } from "../main/controller";
import { HoldToFire } from "./hold-to-fire";
import { viewModel } from "./view-model";

const INITIAL: Snapshot = {
  phase: "idle",
  basePhase: "idle",
  link: "lost",
  battery: null,
  heightCm: null,
  log: [],
  droneIp: "",
  mode: "real",
  wifi: { supported: false, connected: false, ssid: null, onTello: false },
  hint: null,
};

export function App() {
  const [snap, setSnap] = useState<Snapshot>(INITIAL);
  const [progress, setProgress] = useState(0);
  const vm = viewModel(snap);

  // Keep the latest view model for the long-lived key handlers.
  const vmRef = useRef(vm);
  vmRef.current = vm;

  useEffect(() => {
    let alive = true;
    void window.gjallarhorn.getSnapshot().then((s) => {
      if (alive) setSnap(s);
    });
    const off = window.gjallarhorn.onSnapshot(setSnap);
    return () => {
      alive = false;
      off();
    };
  }, []);

  const hold = useMemo(
    () =>
      new HoldToFire({
        onFire: () => {
          void window.gjallarhorn.emergency();
        },
        onProgress: setProgress,
      }),
    [],
  );

  const beginHold = () => {
    if (vmRef.current.emergencyEnabled) hold.begin();
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code === "Space") {
        e.preventDefault();
        if (vmRef.current.landEnabled) void window.gjallarhorn.land();
      } else if (e.key === "Escape") {
        if (e.repeat) return;
        if (vmRef.current.emergencyEnabled) hold.begin();
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.key === "Escape") hold.end();
    };
    const onBlur = () => hold.end();
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      window.removeEventListener("blur", onBlur);
    };
  }, [hold]);

  return (
    <div className="app">
      {vm.showLostBanner && (
        <div className="banner">
          Connection lost. Sticks are neutral, the drone hovers. It lands itself after 15 s without contact.
        </div>
      )}
      <header className="topbar">
        <span className="brand">Gjallarhorn</span>
        <span className="ip">{snap.droneIp}</span>
      </header>
      <main className="body">
        <section className="panel">
          <div className="label">STAGE</div>
          <div className={`stage tone-${vm.stageTone}`}>{vm.stageLabel}</div>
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
          <div className="label">LOG</div>
          <ul className="log">
            {snap.log.map((entry, i) => (
              <li key={`${snap.log.length - i}:${entry.text}`}>{entry.text}</li>
            ))}
          </ul>
        </section>
        <section className="controls">
          <button className="btn" disabled={!vm.connectEnabled} onClick={() => void window.gjallarhorn.connect()}>
            Connect
          </button>
          <button className="btn" disabled={!vm.takeoffEnabled} onClick={() => void window.gjallarhorn.takeoff()}>
            Take off
          </button>
          <button className="btn accent" disabled={!vm.landEnabled} onClick={() => void window.gjallarhorn.land()}>
            Land
            <span className="hint">Space</span>
          </button>
          <button
            className="btn danger"
            disabled={!vm.emergencyEnabled}
            onPointerDown={beginHold}
            onPointerUp={() => hold.end()}
            onPointerLeave={() => hold.end()}
            onPointerCancel={() => hold.end()}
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
