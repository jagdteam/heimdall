import type { UiAction, UiSource } from "../main/flight-types";

/** Run an IPC call; log a failure instead of dropping it silently. */
export function report(what: string, p: Promise<unknown>): void {
  p.catch((err: unknown) => console.error(`${what} failed`, err));
}

/** Tell the flight log what the pilot just did (before the action itself, so the order reads right). */
export function ui(action: UiAction, source: UiSource): void {
  report("uiEvent", window.gjallarhorn.uiEvent(action, source));
}

/** Land, or retry a land that got no answer; the caller says which one (it reads the current view model). */
export function landWith(retry: boolean, source: UiSource): void {
  if (retry) {
    ui("retry-land", source);
    report("land", window.gjallarhorn.retryLand());
  } else {
    ui("land", source);
    report("land", window.gjallarhorn.land());
  }
}
