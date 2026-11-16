import type { SessionEvents } from "./session-types";

/** One set of callbacks per event name. */
type Listeners = { [K in keyof SessionEvents]: Set<(v: SessionEvents[K]) => void> };

/** Small typed event hub for a session; it exists so one throwing subscriber cannot break the session. */
export class SessionEmitter {
  private readonly listeners: Listeners = { phase: new Set(), state: new Set(), link: new Set(), motorsStopped: new Set() };

  /** Subscribe to an event; returns the function that unsubscribes again. */
  on<K extends keyof SessionEvents>(event: K, cb: (v: SessionEvents[K]) => void): () => void {
    const set = this.listeners[event] as Set<(v: SessionEvents[K]) => void>;
    set.add(cb);
    return () => {
      set.delete(cb);
    };
  }

  /** Call every subscriber of the event with the value. */
  emit<K extends keyof SessionEvents>(event: K, value: SessionEvents[K]): void {
    const set = this.listeners[event] as Set<(v: SessionEvents[K]) => void>;
    for (const cb of [...set]) {
      // copy first so a callback that unsubscribes does not disturb this loop
      try {
        cb(value);
      } catch {
        // one throwing subscriber must not block the others or the caller
      }
    }
  }
}
