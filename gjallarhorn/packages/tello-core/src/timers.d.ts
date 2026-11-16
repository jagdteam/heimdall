// Minimal timer globals: lib is ES2022 only (no DOM, no Node types), but every
// host runtime (Hermes, Node, Electron) provides these.
declare function setTimeout(handler: () => void, ms?: number): number;
/** Clear a timeout, accepting undefined. */
declare function clearTimeout(id: ReturnType<typeof setTimeout> | undefined): void;
/** Start a repeating timer; returns a number id. */
declare function setInterval(handler: () => void, ms?: number): number;
/** Clear a repeating timer, accepting undefined. */
declare function clearInterval(id: ReturnType<typeof setInterval> | undefined): void;
