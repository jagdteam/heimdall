import { SPEED_KEY, SPEED_V2_KEY, choosePad, listPads, loadSpeed, type PadInfo } from "./sticks";

/** localStorage key for the id of the controller the pilot picked. */
const PAD_KEY = "gj.padId";

/** The saved speed limit in percent; 100 when storage is unavailable. */
export function loadMaxPct(): number {
  try {
    return loadSpeed(window.localStorage);
  } catch {
    return 100;
  }
}

/** Save the speed limit; the version flag tells loadSpeed the value uses the newer scale. */
export function saveMaxPct(n: number): void {
  try {
    window.localStorage.setItem(SPEED_KEY, String(n));
    window.localStorage.setItem(SPEED_V2_KEY, "1");
  } catch {
    // storage unavailable: the setting just won't persist
  }
}

/** The chosen pad is remembered by its id string: indexes move around between sessions. */
export function loadPadId(): string | null {
  try {
    const raw = window.localStorage.getItem(PAD_KEY);
    if (raw !== null && raw !== "") return raw;
  } catch {
    // storage unavailable: pick automatically
  }
  return null;
}

/** Remember the pilot's controller choice for next time. */
export function savePadId(id: string): void {
  try {
    window.localStorage.setItem(PAD_KEY, id);
  } catch {
    // storage unavailable: the choice just won't persist
  }
}

/** The pad that choosePad picked (preferred id first), plus the list of connected pads. */
export function currentPad(preferred: string | null): { pad: Gamepad | null; list: PadInfo[] } {
  const pads = navigator.getGamepads?.() ?? [];
  const list = listPads(pads);
  const idx = choosePad(list, preferred);
  const pad = idx === null ? null : (pads[idx] ?? null);
  return { pad, list };
}
