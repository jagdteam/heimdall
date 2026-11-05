// Minimal timer globals: lib is ES2022 only (no DOM, no Node types), but every
// target runtime (Hermes, Node, Electron) provides these.
declare function setTimeout(handler: () => void, ms?: number): number;
declare function clearTimeout(id: ReturnType<typeof setTimeout> | undefined): void;
declare function setInterval(handler: () => void, ms?: number): number;
declare function clearInterval(id: ReturnType<typeof setInterval> | undefined): void;
