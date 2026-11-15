import type { Sticks } from "@gjallarhorn/tello-core";

const NEUTRAL: Sticks = { lr: 0, fb: 0, ud: 0, yaw: 0 };

export const UNFOCUSED_BANNER =
  "GJ is not focused: sticks are paused. Click the GJ window to fly; Emergency: hold LB+RB or click GJ and hold Esc.";

/** Input counts only while the window has focus and the page is visible. */
export function inputActive(hasFocus: boolean, hidden: boolean): boolean {
  return hasFocus && !hidden;
}

/** Sticks that may be sent: neutral whenever input is not active. */
export function gateSticks(s: Sticks, active: boolean): Sticks {
  return active ? s : { ...NEUTRAL };
}

/** The unfocused-window banner shows only while the drone may be airborne and the window is not active. */
export function showUnfocusedBanner(mayBeAirborne: boolean, active: boolean): boolean {
  return mayBeAirborne && !active;
}

/** The parts of a Gamepad the confirm-time check reads (a real Gamepad fits). */
export interface PadSnapshot {
  index: number;
  id: string;
  connected: boolean;
  buttons: ReadonlyArray<{ pressed: boolean }>;
}

/**
 * A pad hold (takeoff, emergency) may confirm only if, right now, the chosen pad is still connected
 * and every button of the combination is physically held, and the view model still allows it.
 */
export function padHoldConfirms(a: {
  pads: ReadonlyArray<PadSnapshot | null>;
  chosen: { index: number; id: string } | null;
  buttons: readonly number[];
  allowed: boolean;
}): boolean {
  if (!a.allowed || a.chosen === null) return false;
  const pad = a.pads[a.chosen.index];
  if (!pad || !pad.connected || pad.id !== a.chosen.id) return false;
  return a.buttons.every((b) => pad.buttons[b]?.pressed === true);
}

/** Press-and-hold button: only the primary pointer button starts the hold, and only when enabled. */
export function onHoldButtonDown(
  e: { button: number },
  enabled: boolean,
  hold: { begin(): void; holding: boolean },
): void {
  if (e.button !== 0 || !enabled || hold.holding) return;
  hold.begin();
}

/** Enter and Space must never activate a press-and-hold button. */
export function holdButtonKeyDown(e: { code: string; preventDefault(): void }): void {
  if (e.code === "Enter" || e.code === "NumpadEnter" || e.code === "Space") e.preventDefault();
}
