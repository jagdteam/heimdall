import { sign, type KeyObject } from "node:crypto";
import type { TelloState } from "@gjallarhorn/tello-core";
import type { DroneMode } from "./controller-types";

/** The fixed JWS header, base64url of {"alg":"ES256"} (docs/data-schema.md, Signing). */
export const JWS_HEADER = "eyJhbGciOiJFUzI1NiJ9";
/** The one topic the broker lets the login tello-01 write to (infra/mosquitto/acl). */
export const DRONE_STATE_TOPIC = "heimdall/v1/drone/tello-01/state";
const DRONE_ID = "tello-01";

/** The part of an MQTT client the publisher needs; tests pass a fake so no broker is needed. */
export interface DroneStateClient {
  publish(
    topic: string,
    payload: string,
    opts: { qos: 0; retain: false },
    callback?: (err?: Error | null) => void,
  ): unknown;
  readonly connected: boolean;
  end(): unknown;
}

/**
 * Build the drone state body exactly as docs/data-schema.md lays it out: fixed key order, no
 * spaces. Returns null when any of baro, h, tof, bat or time is missing or not finite, or when
 * h, tof, bat or time is not a whole number: the server needs whole JSON integers for those
 * (no ".0"), and a half-valid message would fail its checks.
 */
export function buildBody(state: Partial<TelloState>, nowMs: number): string | null {
  const { baro, h, tof, bat, time } = state;
  if (typeof baro !== "number" || !Number.isFinite(baro)) return null;
  if (![h, tof, bat, time].every((n) => Number.isInteger(n))) return null;
  return (
    `{"v":1,"drone":"${DRONE_ID}","ts":${Math.trunc(nowMs)},"baro_m":${JSON.stringify(baro)}` +
    `,"h_cm":${h},"tof_cm":${tof},"bat_pct":${bat},"motor_s":${time}}`
  );
}

/** Sign a body as a compact ES256 JWS: header.body.signature, base64url without padding. */
export function signJws(body: string, privateKey: KeyObject): string {
  const input = `${JWS_HEADER}.${Buffer.from(body, "utf8").toString("base64url")}`;
  // ieee-p1363 gives the raw 64 bytes r||s that JWS wants, not the DER form.
  const signature = sign("sha256", Buffer.from(input), { key: privateKey, dsaEncoding: "ieee-p1363" });
  return `${input}.${signature.toString("base64url")}`;
}

export interface DroneStatePublisherOptions {
  client: DroneStateClient;
  privateKey: KeyObject;
  /** Publish while the app is in pretend mode (fake-tello testing). Default false. */
  publishPretend?: boolean;
  /** The clock, for tests. Default Date.now. */
  now?: () => number;
}

/**
 * Republishes each Tello state packet as a signed message. It is a side job: nothing it does
 * may reach the controller, so every problem is counted and logged, never thrown.
 */
export class DroneStatePublisher {
  /** Packets dropped because the broker was not connected (never queued). */
  dropped = 0;
  /** Packets left out because a needed field was missing. */
  skipped = 0;
  /** Packets that failed while building, signing or publishing. */
  failed = 0;
  /** The last ts used; the server drops a ts that is not newer than this one as a replay. */
  private lastTs = 0;
  private readonly opts: DroneStatePublisherOptions;

  constructor(opts: DroneStatePublisherOptions) {
    this.opts = opts;
  }

  /** Take one parsed state packet and publish it if the mode and the connection allow. */
  handleState(state: Partial<TelloState>, mode: DroneMode): void {
    if (mode === "pretend" && !this.opts.publishPretend) return;
    try {
      // Strictly increasing, even for two packets in the same millisecond.
      const ts = Math.max(Math.trunc((this.opts.now ?? Date.now)()), this.lastTs + 1);
      const body = buildBody(state, ts);
      if (body === null) {
        this.skipped++;
        return;
      }
      this.lastTs = ts;
      if (!this.opts.client.connected) {
        this.dropped++; // live data only: a late reading is worse than none
        return;
      }
      const jws = signJws(body, this.opts.privateKey);
      this.opts.client.publish(DRONE_STATE_TOPIC, jws, { qos: 0, retain: false }, (err) => {
        if (err) this.noteFailure(err);
      });
    } catch (err) {
      this.noteFailure(err);
    }
  }

  /** Close the broker connection (app quit). */
  close(): void {
    try {
      this.opts.client.end();
    } catch (err) {
      this.noteFailure(err);
    }
  }

  /** Count and log a failure; flying goes on. */
  private noteFailure(err: unknown): void {
    this.failed++;
    console.error("Drone state publish failed", err instanceof Error ? err.message : String(err));
  }
}
