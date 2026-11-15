import { useEffect, useState } from "react";
import type { Snapshot } from "../../main/controller";
import { INITIAL } from "../app-constants";

/** The newest snapshot from the main process: fetched once at start, then pushed on every change. */
export function useSnapshot(): Snapshot {
  const [snap, setSnap] = useState<Snapshot>(INITIAL);
  useEffect(() => {
    let alive = true; // stops a late getSnapshot answer from touching an unmounted component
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
  return snap;
}

/** The current time in ms, refreshed every 100 ms only while needsTick is true (an action or land waits for the drone). */
export function useNow(needsTick: boolean): number {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (!needsTick) return;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 100);
    return () => clearInterval(id);
  }, [needsTick]);
  return nowMs;
}
