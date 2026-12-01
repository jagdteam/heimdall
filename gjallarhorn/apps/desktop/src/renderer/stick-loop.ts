import type { Sticks } from "@gjallarhorn/tello-core";
import type { StickLoopDeps } from "./stick-loop-types";
import { ARROWS, KEY_CODES, LIGHTS, HOLD_BUTTON, HOME_BUTTON, MARK_BUTTON, NEUTRAL } from "./app-constants";
import { gateSticks, inputActive } from "./input-gate";
import { report, ui } from "./ipc";
import { currentPad } from "./pad-storage";
import { StickSender } from "./stick-sender";
import {
  StickArming,
  combineSticks,
  diffButtons,
  gamepadSticks,
  isNeutral,
  keyboardSticks,
  stepSpeed,
  triggerValues,
} from "./sticks";

/** True when two stick readings are identical on all four axes. */
function sameSticks(a: Sticks, b: Sticks): boolean {
  return a.lr === b.lr && a.fb === b.fb && a.ud === b.ud && a.yaw === b.yaw;
}

/**
 * Reads the keyboard and the gamepad every animation frame, sends the sticks to the drone, and reports
 * what it sees to the UI. One instance lives from start() to stop(). Kept apart from React so its
 * "last value" bookkeeping is plain fields.
 */
export class StickLoop {
  private readonly down = new Set<string>();
  private shift = false;
  private readonly sender = new StickSender((s) => report("setSticks", window.gjallarhorn.setSticks(s)));
  private prevButtons: boolean[] = [];
  private currentId: string | null = null;
  private lastListKey = "";
  private lastIndex: number | null = null;
  private lastPreview: Sticks = NEUTRAL;
  private lastLit = "00000000";
  private lastTrig = "0,0";
  private lastShown: Sticks = NEUTRAL;
  private readonly arming = new StickArming();
  private lastArmed = true;
  private lastEpoch: number;
  private lastStepAt = 0;
  private raf = 0;
  private watchdog: ReturnType<typeof setInterval> | undefined;

  /** Remember the deps and the current arm epoch (a change of epoch later forces the sticks to re-arm). */
  constructor(private readonly d: StickLoopDeps) {
    this.lastEpoch = d.snapRef.current.stickArmEpoch;
  }

  /** Add the listeners, look for a pad once, and start the frame loop and its watchdog. */
  start(): void {
    window.addEventListener("keydown", this.onKeyDown);
    window.addEventListener("keyup", this.onKeyUp);
    window.addEventListener("blur", this.goInactive);
    document.addEventListener("visibilitychange", this.onVisibility);
    window.addEventListener("gamepadconnected", this.refreshPad);
    window.addEventListener("gamepaddisconnected", this.refreshPad);
    this.refreshPad();
    this.raf = requestAnimationFrame(this.frame);
    // A hidden or covered window can pause animation frames: keep the loop (and its neutral) alive.
    this.watchdog = setInterval(() => {
      if (performance.now() - this.lastStepAt > 100) this.step();
    }, 100);
  }

  /** Remove everything start() added, end the pad holds, and send one neutral if the last sent sticks were not neutral. */
  stop(): void {
    cancelAnimationFrame(this.raf);
    clearInterval(this.watchdog);
    window.removeEventListener("keydown", this.onKeyDown);
    window.removeEventListener("keyup", this.onKeyUp);
    window.removeEventListener("blur", this.goInactive);
    document.removeEventListener("visibilitychange", this.onVisibility);
    window.removeEventListener("gamepadconnected", this.refreshPad);
    window.removeEventListener("gamepaddisconnected", this.refreshPad);
    this.d.padTakeoff.end();
    this.d.padEmergency.end();
    if (!isNeutral(this.lastShown)) report("setSticks", window.gjallarhorn.setSticks(NEUTRAL));
  }

  /** Run one step and ask for the next frame. */
  private frame = (): void => {
    this.step();
    this.raf = requestAnimationFrame(this.frame);
  };

  /** Window lost focus or went hidden: pad holds end and the drone gets neutral sticks at once. */
  private goInactive = (): void => {
    this.down.clear();
    this.shift = false;
    this.d.padTakeoff.end();
    this.d.padEmergency.end();
    this.sender.update(NEUTRAL);
  };

  /** A hidden window counts as inactive. */
  private onVisibility = (): void => {
    if (document.hidden) this.goInactive();
  };

  /** Track held steering keys and Shift; block arrow-key page scrolling. */
  private onKeyDown = (e: KeyboardEvent): void => {
    this.shift = e.shiftKey;
    if (ARROWS.has(e.code)) e.preventDefault();
    if (KEY_CODES.has(e.code) && !e.repeat) this.down.add(e.code);
  };

  /** Forget a released steering key and update Shift. */
  private onKeyUp = (e: KeyboardEvent): void => {
    this.shift = e.shiftKey;
    this.down.delete(e.code);
  };

  /** Find the pad to use, tell the UI about changes in the pad, the pad list and the chosen index, and return the pad. */
  private refreshPad = (): Gamepad | null => {
    const { pad, list } = currentPad(this.d.preferredPad.current);
    const id = pad?.id ?? null;
    if (id !== this.currentId) {
      this.currentId = id;
      this.d.setPadId(id);
    }
    const key = list.map((p) => `${p.index}:${p.id}:${p.mapping}`).join("|");
    if (key !== this.lastListKey) {
      this.lastListKey = key;
      this.d.setPadList(list);
    }
    this.d.chosenPad.current = pad ? { index: pad.index, id: pad.id } : null;
    const index = pad ? pad.index : null;
    if (index !== this.lastIndex) {
      this.lastIndex = index;
      this.d.setPadIndex(index);
    }
    return pad;
  };

  /** One pass: read the pad and keys, handle buttons, work out and send the sticks, update the UI. */
  private step(): void {
    this.lastStepAt = performance.now();
    const isActive = this.updateActive();
    const pad = this.refreshPad();
    const buttons = pad ? pad.buttons.map((b) => b.pressed) : [];
    const { pressed, released } = diffButtons(this.prevButtons, buttons);
    this.prevButtons = buttons;
    this.handleButtons(pressed, released, buttons);
    const flying = this.d.snapRef.current.basePhase === "flying";
    const sticks = this.sendSticks(pad, flying, isActive);
    this.showInput(pad, buttons, sticks);
  }

  /** Work out whether the window may fly the drone; end the pad holds if it is hidden. Tells the UI. */
  private updateActive(): boolean {
    const isActive = inputActive(document.hasFocus(), document.hidden);
    if (!isActive && (this.d.padTakeoff.holding || this.d.padEmergency.holding) && document.hidden) {
      this.d.padTakeoff.end();
      this.d.padEmergency.end();
    }
    this.d.setActive((a) => (a === isActive ? a : isActive));
    return isActive;
  }

  /** Act on gamepad button presses: take-off hold (A), speed limit (D-pad), land (B), emergency hold (LB + RB), mark (Y, once per press), Hold (X), Home (Menu). */
  private handleButtons(pressed: number[], released: number[], buttons: boolean[]): void {
    const { padTakeoff, vmRef } = this.d;
    const vmNow = vmRef.current;
    if (pressed.includes(0) && vmNow.takeoffEnabled && !padTakeoff.holding && !document.hidden) {
      ui("takeoff-hold-start", "gamepad");
      padTakeoff.begin();
    }
    if (released.includes(0)) padTakeoff.end();
    this.handleSpeedButtons(pressed);
    if (pressed.includes(1) && vmNow.landEnabled) {
      this.d.landNow("gamepad");
    }
    this.handleEmergencyButtons(pressed, buttons);
    if (pressed.includes(MARK_BUTTON) && this.d.snapRef.current.recording) this.d.markNow();
    if (pressed.includes(HOLD_BUTTON) && vmNow.holdEnabled) this.d.holdNow("pad");
    if (pressed.includes(HOME_BUTTON) && vmNow.homeEnabled) report("home", window.gjallarhorn.home("pad"));
    if (!vmNow.takeoffEnabled && padTakeoff.holding) padTakeoff.end();
  }

  /** D-pad up and down step the speed limit by 10 percent. */
  private handleSpeedButtons(pressed: number[]): void {
    for (const [idx, dir] of [[12, 1], [13, -1]] as const) {
      if (!pressed.includes(idx)) continue;
      const cur = this.d.maxPctRef.current;
      const next = stepSpeed(cur, dir);
      if (next === cur) continue;
      this.d.maxPctRef.current = next; // update the ref now so two presses in one frame both count
      this.d.changeSpeedRef.current(next);
      ui(dir === 1 ? "speed-up" : "speed-down", "gamepad");
    }
  }

  /** Both bumpers (LB + RB) start the emergency hold; letting go of either, or a view model that forbids it, ends it. */
  private handleEmergencyButtons(pressed: number[], buttons: boolean[]): void {
    const { padEmergency, vmRef } = this.d;
    const vmNow = vmRef.current;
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
  }

  /** Combine keyboard and pad into the sticks to send: neutral unless flying, armed and the window is active. */
  private sendSticks(pad: Gamepad | null, flying: boolean, isActive: boolean): Sticks {
    const snap = this.d.snapRef.current;
    if (snap.stickArmEpoch !== this.lastEpoch) {
      this.lastEpoch = snap.stickArmEpoch;
      this.arming.rearm();
    }
    const arm = this.arming.update(
      flying,
      this.down,
      pad ? pad.axes : null,
      undefined,
      pad ? `${pad.index}:${pad.id}` : null,
      pad ? triggerValues(pad.buttons) : undefined,
    );
    if (arm.armed !== this.lastArmed) {
      this.lastArmed = arm.armed;
      this.d.setArmed(arm.armed);
    }
    const max = this.d.maxPctRef.current;
    let sticks = combineSticks(
      keyboardSticks(arm.keys, this.shift, max),
      pad && arm.padOk ? gamepadSticks(pad.axes, pad.buttons, max) : NEUTRAL,
    );
    if (!flying) sticks = NEUTRAL;
    sticks = gateSticks(sticks, isActive);
    this.sender.update(sticks);
    return sticks;
  }

  /** Update the on-screen views (raw preview, triggers, button lights, sent sticks) when their values changed. */
  private showInput(pad: Gamepad | null, buttons: boolean[], sticks: Sticks): void {
    // Live preview: raw input after deadzone/expo/speed limit, before the arming and flying gates.
    const max = this.d.maxPctRef.current;
    const rawPreview = combineSticks(
      keyboardSticks(this.down, this.shift, max),
      pad ? gamepadSticks(pad.axes, pad.buttons, max) : NEUTRAL,
    );
    if (!sameSticks(rawPreview, this.lastPreview)) {
      this.lastPreview = rawPreview;
      this.d.setPreview(rawPreview);
    }
    const tv: [number, number] = pad ? triggerValues(pad.buttons) : [0, 0];
    const trigNow: [number, number] = [Math.round(tv[0] * 100) / 100, Math.round(tv[1] * 100) / 100];
    if (`${trigNow[0]},${trigNow[1]}` !== this.lastTrig) {
      this.lastTrig = `${trigNow[0]},${trigNow[1]}`;
      this.d.setTrig(trigNow);
    }
    const litNow = LIGHTS.map(([, i]) => !!buttons[i]);
    const litKey = litNow.map((b) => (b ? "1" : "0")).join("");
    if (litKey !== this.lastLit) {
      this.lastLit = litKey;
      this.d.setLit(litNow);
    }
    if (!sameSticks(sticks, this.lastShown)) {
      this.lastShown = sticks;
      this.d.setShown(sticks);
    }
  }
}
