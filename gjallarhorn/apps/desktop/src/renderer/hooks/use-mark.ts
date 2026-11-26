import { useCallback, useEffect, useRef, useState } from "react";
import type { UiSource } from "../../main/flight-types";
import { report } from "../ipc";

/** How long "Mark n" stays on screen, in milliseconds. */
export const MARK_TOAST_MS = 1000;

/** What the Mark control gives the UI: the text to show for a moment, and the function that writes a mark. */
export interface MarkControl {
  /** "Mark n" for 1 s after a mark was written; null otherwise. */
  toast: string | null;
  /** Write a mark to the flight log (never sends anything to the drone) and show it. The source is not logged. */
  markNow: (source?: UiSource) => void;
}

/** The Mark control: one stable function for the button, the Y button and the M key, and the 1 s on-screen label. */
export function useMark(): MarkControl {
  const [toast, setToast] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  /** Ask the main process for the next mark; show "Mark n" when it was written. */
  const markNow = useCallback(() => {
    const p = window.gjallarhorn.mark().then((r) => {
      if (!r.ok) return;
      setToast(`Mark ${r.n}`);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setToast(null), MARK_TOAST_MS);
    });
    report("mark", p);
  }, []);
  return { toast, markNow };
}
