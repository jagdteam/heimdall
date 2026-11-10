import { useEffect, useMemo, useRef, useState } from "react";
import type { Snapshot } from "../main/controller";
import type { Sticks } from "@gjallarhorn/tello-core";
import { HoldToConfirm, createEmergencyHold } from "./hold-to-confirm";
import { StickSender } from "./stick-sender";
import {
  StickArming,
  choosePad,
  combineSticks,
  diffButtons,
  SPEED_KEY,
  SPEED_V2_KEY,
  gamepadSticks,
  loadSpeed,
  stepSpeed,
  triggerValues,
  isNeutral,
  keyboardSticks,
  listPads,
  type PadInfo,
} from "./sticks";
import {
  onBlur,
  onKeyDown,
  onKeyUp,
  onPointerDown,
  onPointerEnd,
  onVmChange,
  shouldConfirm,
  type InputDeps,
} from "./flight-input";
import type { UiAction, UiSource } from "../main/flight-types";
import type { ScanResult } from "../main/wifi-types";
import { pendingText, viewModel } from "./view-model";
import {
  UNFOCUSED_BANNER,
  gateSticks,
  holdButtonKeyDown,
  inputActive,
  onHoldButtonDown,
  padHoldConfirms,
  showUnfocusedBanner,
} from "./input-gate";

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
  landPending: false,
  landSentAtMs: null,
  stickArmEpoch: 0,
  mayBeAirborne: false,
  motorsDown: false,
};

const NEUTRAL: Sticks = { lr: 0, fb: 0, ud: 0, yaw: 0 };
const KEY_CODES = new Set(["KeyW", "KeyS", "KeyA", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);
const ARROWS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);
function loadMaxPct(): number {
  try {
    return loadSpeed(window.localStorage);
  } catch {
    return 100;
  }
}

const PAD_KEY = "gj.padId";

/** The chosen pad is remembered by its id string: indexes move around between sessions. */
function loadPadId(): string | null {
  try {
    const raw = window.localStorage.getItem(PAD_KEY);
    if (raw !== null && raw !== "") return raw;
  } catch {
    // storage unavailable: pick automatically
  }
  return null;
}

/** The pad that choosePad picked (preferred id first), plus the list of connected pads. */
function currentPad(preferred: string | null): { pad: Gamepad | null; list: PadInfo[] } {
  const pads = navigator.getGamepads?.() ?? [];
  const list = listPads(pads);
  const idx = choosePad(list, preferred);
  const pad = idx === null ? null : (pads[idx] ?? null);
  return { pad, list };
}

/** Buttons shown as lights: A, B, LB, RB, D-pad up/down (standard mapping indexes 0, 1, 4, 5, 12, 13). */
const LIGHTS: Array<[string, number]> = [
  ["A", 0],
  ["B", 1],
  ["LB", 4],
  ["RB", 5],
  ["D-up", 12],
  ["D-down", 13],
];

const MAPPING: Array<[string, string, string]> = [
  ["Forward / back", "W / S", "Left stick up / down"],
  ["Left / right", "A / D", "Left stick left / right"],
  ["Up / down", "Arrow up / down", "RT up / LT down"],
  ["Turn", "Arrow left / right", "Right stick left / right"],
  ["Faster", "Hold Shift", "Push the stick further"],
  ["Speed limit", "Slider", "D-pad up / down (10% steps)"],
  ["Take off", "Hold the button 1 s", "Hold A 1 s"],
  ["Land", "Space", "B"],
  ["Emergency", "Hold Esc 0.5 s", "Hold LB + RB 0.5 s"],
];

function StickCircle({ label, x, y, rx, ry }: { label: string; x: number; y: number; rx: number; ry: number }) {
  return (
    <svg className="stickcircle" viewBox="-110 -110 220 220" width="84" height="84" role="img" aria-label={label}>
      <circle cx="0" cy="0" r="100" className="ring" />
      <line x1="-100" y1="0" x2="100" y2="0" className="cross" />
      <line x1="0" y1="-100" x2="0" y2="100" className="cross" />
      <circle cx={rx} cy={-ry} r="14" className="inputdot" />
      <circle cx={x} cy={-y} r="10" className="knob" />
    </svg>
  );
}

/** Run an IPC call; log a failure instead of dropping it silently. */
function report(what: string, p: Promise<unknown>): void {
  p.catch((err: unknown) => console.error(`${what} failed`, err));
}

/** Land, or retry a land that got no answer; reads the current view model. */
function landWith(retry: boolean, source: UiSource): void {
  if (retry) {
    ui("retry-land", source);
    report("land", window.gjallarhorn.retryLand());
  } else {
    ui("land", source);
    report("land", window.gjallarhorn.land());
  }
}

/** Tell the flight log what the pilot just did (before the action itself, so the order reads right). */
function ui(action: UiAction, source: UiSource): void {
  report("uiEvent", window.gjallarhorn.uiEvent(action, source));
}

export function App() {
  const [snap, setSnap] = useState<Snapshot>(INITIAL);
  const [progress, setProgress] = useState(0);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const vm = viewModel(snap, nowMs);
  const [scan, setScan] = useState<ScanResult | "scanning" | null>(null);
  const [joinMsg, setJoinMsg] = useState<string | null>(null);
  const [hasLogs, setHasLogs] = useState(false);
  const [reportMsg, setReportMsg] = useState<string | null>(null);
  const [maxPct, setMaxPct] = useState(loadMaxPct);
  const [probing, setProbing] = useState(false);
  const [probeOut, setProbeOut] = useState<Array<{ command: string; reply: string }> | string | null>(null);
  const [armed, setArmed] = useState(true);
  const [padId, setPadId] = useState<string | null>(null);
  const [shown, setShown] = useState<Sticks>(NEUTRAL);
  const [preview, setPreview] = useState<Sticks>(NEUTRAL);
  const [padList, setPadList] = useState<PadInfo[]>([]);
  const [padIndex, setPadIndex] = useState<number | null>(null);
  const [lit, setLit] = useState<boolean[]>(LIGHTS.map(() => false));
  const [trig, setTrig] = useState<[number, number]>([0, 0]);
  const [active, setActive] = useState(true);
  const [takeoffProgress, setTakeoffProgress] = useState(0);
  const [hopProgress, setHopProgress] = useState(0);
  const takeoffBtnRef = useRef<HTMLButtonElement>(null);
  const hopBtnRef = useRef<HTMLButtonElement>(null);
  const [resetProgress, setResetProgress] = useState(0);
  const resetBtnRef = useRef<HTMLButtonElement>(null);
  const [groundProgress, setGroundProgress] = useState(0);
  const groundBtnRef = useRef<HTMLButtonElement>(null);
  const preferredPad = useRef<string | null>(loadPadId());
  const chosenPad = useRef<{ index: number; id: string } | null>(null);
  const waiting = pendingText(snap.pending, nowMs);
  const needsTick = snap.pending !== null || snap.landSentAtMs !== null;

  // Tick every 100 ms, only while an action waits for the drone or a land awaits its reply.
  useEffect(() => {
    if (!needsTick) return;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 100);
    return () => clearInterval(id);
  }, [needsTick]);

  // Keep the latest view model for the long-lived key handlers.
  const vmRef = useRef(vm);
  vmRef.current = vm;
  const landNow = (source: UiSource) => landWith(vmRef.current.landIsRetry, source);
  const snapRef = useRef(snap);
  snapRef.current = snap;
  const maxPctRef = useRef(maxPct);
  maxPctRef.current = maxPct;
  const changeSpeedRef = useRef<(n: number) => void>(() => {});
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
      createEmergencyHold({
        onConfirm: () => {
          if (shouldConfirm(vmRef.current)) {
            ui("emergency", holdSource.current);
            report("emergency", window.gjallarhorn.emergency());
          }
        },
        onCancel: () => ui("emergency-hold-cancel", holdSource.current),
        onProgress: setProgress,
      }),
    [],
  );

  const takeoffBtn = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          takeoffBtnRef.current?.blur();
          if (vmRef.current.takeoffEnabled) {
            ui("takeoff", "pointer");
            report("takeoff", window.gjallarhorn.takeoff());
          }
        },
        onCancel: () => ui("takeoff-hold-cancel", "pointer"),
        onProgress: setTakeoffProgress,
      }),
    [],
  );

  const groundBtn = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          groundBtnRef.current?.blur();
          if (vmRef.current.showConfirmGround) {
            ui("confirm-ground", "pointer");
            report("confirm-ground", window.gjallarhorn.confirmOnGround());
          }
        },
        onProgress: setGroundProgress,
      }),
    [],
  );

  const resetBtn = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          resetBtnRef.current?.blur();
          if (vmRef.current.canReset) {
            ui("reset", "pointer");
            report("reset", window.gjallarhorn.reset());
          }
        },
        onProgress: setResetProgress,
      }),
    [],
  );

  const hopBtn = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          hopBtnRef.current?.blur();
          if (vmRef.current.takeoffEnabled) {
            ui("hop", "pointer");
            report("hop", window.gjallarhorn.hop());
          }
        },
        onCancel: () => ui("hop-hold-cancel", "pointer"),
        onProgress: setHopProgress,
      }),
    [],
  );

  const padTakeoff = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          // re-read the pad: the hold must still be physically true, not just remembered
          const held = padHoldConfirms({
            pads: navigator.getGamepads?.() ?? [],
            chosen: chosenPad.current,
            buttons: [0],
            allowed: vmRef.current.takeoffEnabled,
          });
          if (held) {
            ui("takeoff", "gamepad");
            report("takeoff", window.gjallarhorn.takeoff());
          }
        },
        onCancel: () => ui("takeoff-hold-cancel", "gamepad"),
      }),
    [],
  );

  const padEmergency = useMemo(
    () =>
      createEmergencyHold({
        onConfirm: () => {
          const held = padHoldConfirms({
            pads: navigator.getGamepads?.() ?? [],
            chosen: chosenPad.current,
            buttons: [4, 5],
            allowed: shouldConfirm(vmRef.current),
          });
          if (held) {
            ui("emergency", "gamepad");
            report("emergency", window.gjallarhorn.emergency());
          }
        },
        onCancel: () => ui("emergency-hold-cancel", "gamepad"),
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
        landNow("key");
      },
      hold,
    }),
    [hold],
  );

  useEffect(() => {
    onVmChange(vm, deps);
    if (!vm.takeoffEnabled) {
      takeoffBtn.end();
      hopBtn.end();
    }
    if (!vm.canReset) resetBtn.end();
    if (!vm.showConfirmGround) groundBtn.end();
  }, [vm, deps, takeoffBtn, hopBtn, resetBtn, groundBtn]);

  useEffect(() => {
    const kd = (e: KeyboardEvent) => {
      if (e.code === "Escape" && !e.repeat && vmRef.current.emergencyEnabled && !hold.holding) {
        holdSource.current = "key";
        ui("emergency-hold-start", "key");
      }
      onKeyDown(e, deps);
    };
    const ku = (e: KeyboardEvent) => onKeyUp(e, deps);
    const bl = () => {
      onBlur(deps);
      takeoffBtn.end();
      hopBtn.end();
      resetBtn.end();
      groundBtn.end();
    };
    const vis = () => {
      if (document.hidden) bl();
    };
    window.addEventListener("keydown", kd);
    window.addEventListener("keyup", ku);
    window.addEventListener("blur", bl);
    document.addEventListener("visibilitychange", vis);
    return () => {
      window.removeEventListener("keydown", kd);
      window.removeEventListener("keyup", ku);
      window.removeEventListener("blur", bl);
      document.removeEventListener("visibilitychange", vis);
    };
  }, [deps, hold, takeoffBtn, hopBtn, resetBtn, groundBtn]);

  // Keyboard + gamepad sticks, polled every animation frame.
  useEffect(() => {
    const down = new Set<string>();
    let shift = false;
    const sender = new StickSender((s) => report("setSticks", window.gjallarhorn.setSticks(s)));
    let prevButtons: boolean[] = [];
    let currentId: string | null = null;
    let lastListKey = "";
    let lastIndex: number | null = null;
    let lastPreview: Sticks = NEUTRAL;
    let lastLit = "000000";
    let lastTrig = "0,0";
    let lastShown: Sticks = NEUTRAL;
    const arming = new StickArming();
    let lastArmed = true;
    let lastEpoch = snapRef.current.stickArmEpoch;

    let lastStepAt = 0;
    const clearKeys = () => {
      down.clear();
      shift = false;
    };
    /** Window lost focus or went hidden: pad holds end and the drone gets neutral sticks at once. */
    const goInactive = () => {
      clearKeys();
      padTakeoff.end();
      padEmergency.end();
      sender.update(NEUTRAL);
    };
    const onVisibility = () => {
      if (document.hidden) goInactive();
    };
    const kd = (e: KeyboardEvent) => {
      shift = e.shiftKey;
      if (ARROWS.has(e.code)) e.preventDefault();
      if (KEY_CODES.has(e.code) && !e.repeat) down.add(e.code);
    };
    const ku = (e: KeyboardEvent) => {
      shift = e.shiftKey;
      down.delete(e.code);
    };
    const refreshPad = () => {
      const { pad, list } = currentPad(preferredPad.current);
      const id = pad?.id ?? null;
      if (id !== currentId) {
        currentId = id;
        setPadId(id);
      }
      const key = list.map((p) => `${p.index}:${p.id}:${p.mapping}`).join("|");
      if (key !== lastListKey) {
        lastListKey = key;
        setPadList(list);
      }
      chosenPad.current = pad ? { index: pad.index, id: pad.id } : null;
      const index = pad ? pad.index : null;
      if (index !== lastIndex) {
        lastIndex = index;
        setPadIndex(index);
      }
      return pad;
    };
    window.addEventListener("keydown", kd);
    window.addEventListener("keyup", ku);
    window.addEventListener("blur", goInactive);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("gamepadconnected", refreshPad);
    window.addEventListener("gamepaddisconnected", refreshPad);
    refreshPad();

    let raf = 0;
    const step = () => {
      lastStepAt = performance.now();
      const isActive = inputActive(document.hasFocus(), document.hidden);
      if (!isActive && (padTakeoff.holding || padEmergency.holding) && document.hidden) {
        padTakeoff.end();
        padEmergency.end();
      }
      setActive((a) => (a === isActive ? a : isActive));
      const pad = refreshPad();
      const buttons = pad ? pad.buttons.map((b) => b.pressed) : [];
      const { pressed, released } = diffButtons(prevButtons, buttons);
      prevButtons = buttons;
      const vmNow = vmRef.current;
      if (pressed.includes(0) && vmNow.takeoffEnabled && !padTakeoff.holding && !document.hidden) {
        ui("takeoff-hold-start", "gamepad");
        padTakeoff.begin();
      }
      if (released.includes(0)) padTakeoff.end();
      for (const [idx, dir] of [[12, 1], [13, -1]] as const) {
        if (!pressed.includes(idx)) continue;
        const cur = maxPctRef.current;
        const next = stepSpeed(cur, dir);
        if (next === cur) continue;
        maxPctRef.current = next;
        changeSpeedRef.current(next);
        ui(dir === 1 ? "speed-up" : "speed-down", "gamepad");
      }
      if (pressed.includes(1) && vmNow.landEnabled) {
        landNow("gamepad");
      }
      const bumpers = !!buttons[4] && !!buttons[5];
      if (
        bumpers &&
        vmNow.emergencyEnabled &&
        !padEmergency.holding &&
        !document.hidden &&
        (pressed.includes(4) || pressed.includes(5))
      ) {
        ui("emergency-hold-start", "gamepad");
        padEmergency.begin();
      }
      if (!bumpers && padEmergency.holding) padEmergency.end();
      if (!vmNow.emergencyEnabled && padEmergency.holding) padEmergency.end();
      if (!vmNow.takeoffEnabled && padTakeoff.holding) padTakeoff.end();

      const flying = snapRef.current.basePhase === "flying";
      if (snapRef.current.stickArmEpoch !== lastEpoch) {
        lastEpoch = snapRef.current.stickArmEpoch;
        arming.rearm();
      }
      const arm = arming.update(flying, down, pad ? pad.axes : null, undefined, pad ? `${pad.index}:${pad.id}` : null, pad ? triggerValues(pad.buttons) : undefined);
      if (arm.armed !== lastArmed) {
        lastArmed = arm.armed;
        setArmed(arm.armed);
      }
      let sticks = combineSticks(
        keyboardSticks(arm.keys, shift, maxPctRef.current),
        pad && arm.padOk ? gamepadSticks(pad.axes, pad.buttons, maxPctRef.current) : NEUTRAL,
      );
      if (!flying) sticks = NEUTRAL;
      sticks = gateSticks(sticks, isActive);
      sender.update(sticks);
      // Live preview: raw input after deadzone/expo/speed limit, before the arming and flying gates.
      const rawPreview = combineSticks(
        keyboardSticks(down, shift, maxPctRef.current),
        pad ? gamepadSticks(pad.axes, pad.buttons, maxPctRef.current) : NEUTRAL,
      );
      if (
        rawPreview.lr !== lastPreview.lr ||
        rawPreview.fb !== lastPreview.fb ||
        rawPreview.ud !== lastPreview.ud ||
        rawPreview.yaw !== lastPreview.yaw
      ) {
        lastPreview = rawPreview;
        setPreview(rawPreview);
      }
      const tv: [number, number] = pad ? triggerValues(pad.buttons) : [0, 0];
      const trigNow: [number, number] = [Math.round(tv[0] * 100) / 100, Math.round(tv[1] * 100) / 100];
      if (`${trigNow[0]},${trigNow[1]}` !== lastTrig) {
        lastTrig = `${trigNow[0]},${trigNow[1]}`;
        setTrig(trigNow);
      }
      const litNow = LIGHTS.map(([, i]) => !!buttons[i]);
      const litKey = litNow.map((b) => (b ? "1" : "0")).join("");
      if (litKey !== lastLit) {
        lastLit = litKey;
        setLit(litNow);
      }
      if (
        sticks.lr !== lastShown.lr ||
        sticks.fb !== lastShown.fb ||
        sticks.ud !== lastShown.ud ||
        sticks.yaw !== lastShown.yaw
      ) {
        lastShown = sticks;
        setShown(sticks);
      }
    };
    const frame = () => {
      step();
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    // A hidden or covered window can pause animation frames: keep the loop (and its neutral) alive.
    const watchdog = setInterval(() => {
      if (performance.now() - lastStepAt > 100) step();
    }, 100);

    return () => {
      cancelAnimationFrame(raf);
      clearInterval(watchdog);
      window.removeEventListener("keydown", kd);
      window.removeEventListener("keyup", ku);
      window.removeEventListener("blur", goInactive);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("gamepadconnected", refreshPad);
      window.removeEventListener("gamepaddisconnected", refreshPad);
      padTakeoff.end();
      padEmergency.end();
      if (!isNeutral(lastShown)) report("setSticks", window.gjallarhorn.setSticks(NEUTRAL));
    };
  }, [padTakeoff, padEmergency]);

  const probeEnabled = snap.basePhase === "sdk" && snap.heightCm === 0;
  const runProbe = () => {
    ui("probe", "button");
    setProbing(true);
    window.gjallarhorn
      .probe()
      .then((r) => setProbeOut(r.ok ? r.results : r.message))
      .catch((err: unknown) => {
        console.error("probe failed", err);
        setProbeOut("Probe failed");
      })
      .finally(() => setProbing(false));
  };

  const choosePadByUser = (index: number) => {
    const id = padList.find((p) => p.index === index)?.id;
    if (id === undefined) return;
    preferredPad.current = id;
    try {
      window.localStorage.setItem(PAD_KEY, id);
    } catch {
      // storage unavailable: the choice just won't persist
    }
  };

  const changeSpeed = (n: number) => {
    setMaxPct(n);
    try {
      window.localStorage.setItem(SPEED_KEY, String(n));
      window.localStorage.setItem(SPEED_V2_KEY, "1");
    } catch {
      // storage unavailable: the setting just won't persist
    }
  };
  changeSpeedRef.current = changeSpeed;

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
      {showUnfocusedBanner(vm.emergencyEnabled, active) && (
        <div className="banner" role="alert">
          {UNFOCUSED_BANNER}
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
          {probeOut !== null && (
            <ul className="probe">
              {typeof probeOut === "string" ? (
                <li>{probeOut}</li>
              ) : (
                probeOut.map((r) => (
                  <li key={r.command}>
                    <span className="time">{r.command}</span> {r.reply}
                  </li>
                ))
              )}
            </ul>
          )}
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
          <div className="rail">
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
            <button
              ref={resetBtnRef}
              className="small"
              disabled={!vm.canReset}
              style={
                resetProgress > 0
                  ? { backgroundImage: `linear-gradient(to right, var(--accent) ${Math.round(resetProgress * 100)}%, transparent 0)` }
                  : undefined
              }
              title="Tear down the connection and reconnect. Hold 1 s."
              onPointerDown={(e) => onHoldButtonDown(e, vm.canReset, resetBtn)}
              onPointerUp={(e) => {
                resetBtn.end();
                e.currentTarget.blur();
              }}
              onPointerLeave={() => resetBtn.end()}
              onPointerCancel={() => resetBtn.end()}
              onKeyDown={holdButtonKeyDown}
            >
              Reset (hold 1 s)
            </button>
            {vm.showConfirmGround && (
              <button
                ref={groundBtnRef}
                className="small"
                title="The drone cannot report its height. Hold 1 s only if you can see it is on the ground."
                style={
                  groundProgress > 0
                    ? { backgroundImage: `linear-gradient(to right, var(--accent) ${Math.round(groundProgress * 100)}%, transparent 0)` }
                    : undefined
                }
                onPointerDown={(e) => onHoldButtonDown(e, vm.showConfirmGround, groundBtn)}
                onPointerUp={(e) => {
                  groundBtn.end();
                  e.currentTarget.blur();
                }}
                onPointerLeave={() => groundBtn.end()}
                onPointerCancel={() => groundBtn.end()}
                onKeyDown={holdButtonKeyDown}
              >
                Drone is on the ground (hold 1 s)
              </button>
            )}
            <button className="small" disabled={!probeEnabled || probing} onClick={runProbe}>
              Probe drone
            </button>
          </div>
          <button
            ref={takeoffBtnRef}
            className="btn holdbtn"
            disabled={!vm.takeoffEnabled}
            onPointerDown={(e) => {
              if (e.button === 0 && vm.takeoffEnabled && !takeoffBtn.holding) ui("takeoff-hold-start", "pointer");
              onHoldButtonDown(e, vm.takeoffEnabled, takeoffBtn);
            }}
            onPointerUp={(e) => {
              takeoffBtn.end();
              e.currentTarget.blur();
            }}
            onPointerLeave={() => takeoffBtn.end()}
            onPointerCancel={() => takeoffBtn.end()}
            onKeyDown={holdButtonKeyDown}
          >
            <span className="fill" style={{ width: `${Math.round(takeoffProgress * 100)}%` }} />
            <span className="text">
              Take off
              <span className="hint">hold 1 s</span>
            </span>
          </button>
          <button
            ref={hopBtnRef}
            className="btn holdbtn"
            disabled={!vm.takeoffEnabled}
            onPointerDown={(e) => {
              if (e.button === 0 && vm.takeoffEnabled && !hopBtn.holding) ui("hop-hold-start", "pointer");
              onHoldButtonDown(e, vm.takeoffEnabled, hopBtn);
            }}
            onPointerUp={(e) => {
              hopBtn.end();
              e.currentTarget.blur();
            }}
            onPointerLeave={() => hopBtn.end()}
            onPointerCancel={() => hopBtn.end()}
            onKeyDown={holdButtonKeyDown}
          >
            <span className="fill" style={{ width: `${Math.round(hopProgress * 100)}%` }} />
            <span className="text">
              Hop test
              <span className="hint">hold 1 s</span>
            </span>
          </button>
          <button className="btn accent" disabled={!vm.landEnabled} onClick={() => {
              landNow("button");
            }}>
            {vm.landLabel}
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
              <span className="hint">hold 0.5 s · Esc</span>
            </span>
          </button>
          <div className="inputpanel">
            <div className="label">CONTROLS</div>
            {padList.length === 0 && (
              <div className="inputsource wrap">
                No controller found. Click this window, then press any button on the controller (some systems hide
                controllers until a button is pressed).
              </div>
            )}
            {padList.length === 1 && <div className="inputsource">{`Controller: ${padId ?? padList[0]?.id}`}</div>}
            {padList.length > 1 && (
              <label className="padpick">
                Controller:
                <select value={padIndex ?? ""} onChange={(e) => choosePadByUser(Number(e.target.value))}>
                  {padIndex === null && <option value="">(none usable)</option>}
                  {padList.map((p) => (
                    <option key={p.index} value={p.index}>
                      {`#${p.index} ${p.id}`}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="lights" aria-label="Controller buttons">
              {LIGHTS.map(([name], i) => (
                <span key={name} className={`light${lit[i] ? " on" : ""}`}>
                  {name}
                </span>
              ))}
            </div>
            <div className="triggers" aria-label="Triggers">
              {(
                [
                  ["LT (down)", trig[0]],
                  ["RT (up)", trig[1]],
                ] as const
              ).map(([name, v]) => (
                <label key={name} className="triggerbar">
                  {name}
                  <progress max={1} value={v} />
                </label>
              ))}
            </div>
            <div className={armed ? "armed" : "amber"}>{armed ? "Sticks armed" : "Release sticks to arm"}</div>
            <div className="sticks">
              <div>
                <StickCircle label="Left stick" x={shown.lr} y={shown.fb} rx={preview.lr} ry={preview.fb} />
                <div className="muted">left-right / fwd-back</div>
              </div>
              <div>
                <StickCircle label="Right stick" x={shown.yaw} y={0} rx={preview.yaw} ry={0} />
                <div className="muted">turn (up-down: triggers)</div>
              </div>
            </div>
            <div className="muted">Ring = your input, dot = sent to the drone (only while flying and armed)</div>
            <label className="speed">
              Speed limit {maxPct}%
              <input
                type="range"
                min={10}
                max={100}
                step={10}
                value={maxPct}
                onChange={(e) => changeSpeed(Number(e.target.value))}
              />
            </label>
            <table className="mapping">
              <thead>
                <tr>
                  <th />
                  <th>Keyboard</th>
                  <th>Xbox</th>
                </tr>
              </thead>
              <tbody>
                {MAPPING.map(([a, k, x]) => (
                  <tr key={a}>
                    <td>{a}</td>
                    <td>{k}</td>
                    <td>{x}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
