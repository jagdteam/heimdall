import { useCallback } from "react";
import type { HoldSource } from "../../main/controller";
import { report } from "../ipc";

/** What the Hold control gives the UI: the one function every input (button, pad X, key H) uses. */
export interface HoldControl {
  /** Ask the main process to switch Hold on or off; it refuses when Hold is unavailable. */
  holdNow: (source: HoldSource) => void;
}

/** The Hold control: one stable function for the button, the X button and the H key. */
export function useHold(): HoldControl {
  const holdNow = useCallback((source: HoldSource) => {
    report("hold", window.gjallarhorn.hold(source));
  }, []);
  return { holdNow };
}
