/** One accepted tracker message. ok is false when the tracker could not read the frame (dx and dy are 0 then). */
export interface TrackerMessage {
  seq: number;
  ts: number;
  dx: number;
  dy: number;
  ds: number;
  ok: boolean;
}

/** What the controller needs from a tracker listener (tests pass a fake). Kept free of Node imports: the renderer's type check sees it. */
export interface TrackerSource {
  /** True when the key is usable and the port is bound. */
  readonly available: boolean;
  /** Why it is not available; null while available. Never holds the key. */
  readonly reason: string | null;
  /** Receive every accepted message; returns the unsubscribe function. */
  onMessage(handler: (m: TrackerMessage) => void): () => void;
}
