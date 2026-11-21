/** Settings for the fake drone; every field is optional and falls back to the default noted. */
export interface FakeTelloOptions {
  /** Default "127.0.0.1". */
  host?: string;
  /** Default 8889; 0 = any free port. */
  commandPort?: number;
  /** Client port state is sent to; default 8890. */
  stateSendPort?: number;
  /** Default 100. */
  stateIntervalMs?: number;
  /** Default 1500. */
  takeoffDelayMs?: number;
  /** Default 1500. */
  landDelayMs?: number;
  /** Default 500. */
  moveDelayMs?: number;
  /**
   * Default true: behave like the real Tello during a takeoff. Every command except emergency
   * (and rc) gets no reply and a land is dropped; if any command arrived during the takeoff, its
   * "ok" is never sent either. false: a busy drone answers "error" instead.
   */
  realBusy?: boolean;
  /**
   * Default false, like the latest real observation: "emergency" stops the motors and the drone
   * sends NO reply. true: reply "ok" (seen on 2026-11-05).
   */
  emergencyReply?: boolean;
  /** Default true. false: land completes (motors stop) but the drone sends no "ok", as seen on the real drone. */
  landReply?: boolean;
  /** Raw H.264 Annex-B file replayed (looped) after "streamon". No video if unset. */
  videoFile?: string;
  /** Client port video datagrams go to; default 11111. */
  videoSendPort?: number;
  /** Access units sent per second; default 30. */
  videoFps?: number;
}

/** The running fake drone, as the tests and the command line tool see it. */
export interface FakeTello {
  /** Actual bound command port. */
  readonly port: number;
  /** Every non-rc command text, in order. */
  readonly received: string[];
  readonly rcCount: number;
  readonly flying: boolean;
  /** false = stop sending state (simulates link loss). */
  setStateEnabled(on: boolean): void;
  /** Test hook: the drone hits something. Motors stop, tof reads 10, h goes nonsense, nothing pending is answered. */
  crash(): void;
  /** Motor-on seconds, as in the state `time` field. */
  readonly motorSeconds: number;
  close(): Promise<void>;
}
