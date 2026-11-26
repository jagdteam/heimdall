import { generateKeyPairSync, verify } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import {
  DroneStatePublisher,
  JWS_HEADER,
  buildBody,
  signJws,
  type DroneStateClient,
} from "../src/main/drone-state-publisher";

const { privateKey, publicKey } = generateKeyPairSync("ec", { namedCurve: "prime256v1" });
const FULL = { baro: -23.41, h: 72, tof: 81, bat: 87, time: 42, pitch: 1 };
const SCHEMA_EXAMPLE =
  '{"v":1,"drone":"tello-01","ts":1794212345702,"baro_m":-23.41,"h_cm":72,"tof_cm":81,"bat_pct":87,"motor_s":42}';

/** A fake broker client that records every publish. */
function fakeClient(connected = true) {
  const publish = vi.fn();
  const end = vi.fn();
  const client: DroneStateClient = { publish, connected, end };
  return { client, publish, end };
}

/** Check a compact JWS signature the way the server does: over header.body, ES256 in ieee-p1363 form. */
function checks(jws: string): boolean {
  const [h, b, s] = jws.split(".");
  return verify("sha256", Buffer.from(`${h}.${b}`), { key: publicKey, dsaEncoding: "ieee-p1363" }, Buffer.from(s!, "base64url"));
}

describe("buildBody", () => {
  it("matches the schema example byte for byte", () => {
    expect(buildBody(FULL, 1794212345702)).toBe(SCHEMA_EXAMPLE);
  });

  it.each(["baro", "h", "tof", "bat", "time"] as const)("is null when %s is missing", (key) => {
    expect(buildBody({ ...FULL, [key]: undefined }, 1)).toBeNull();
  });

  it.each(["h", "tof", "bat", "time"] as const)("is null when %s is not a whole number", (key) => {
    expect(buildBody({ ...FULL, [key]: 72.5 }, 1)).toBeNull();
  });

  it("writes baro_m as a plain number and the rest as whole integers", () => {
    const body = buildBody({ ...FULL, baro: -23 }, 1)!;
    expect(body).toContain('"baro_m":-23,');
    expect(body).not.toContain(".0");
  });

  it("is null when a field is not finite", () => {
    expect(buildBody({ ...FULL, baro: Number.NaN }, 1)).toBeNull();
    expect(buildBody({ ...FULL, h: Infinity }, 1)).toBeNull();
  });
});

describe("signJws", () => {
  const jws = signJws(SCHEMA_EXAMPLE, privateKey);
  const parts = jws.split(".");

  it("has three parts, the fixed header and the body as base64url", () => {
    expect(parts).toHaveLength(3);
    expect(parts[0]).toBe("eyJhbGciOiJFUzI1NiJ9");
    expect(JWS_HEADER).toBe("eyJhbGciOiJFUzI1NiJ9");
    expect(Buffer.from(parts[1]!, "base64url").toString("utf8")).toBe(SCHEMA_EXAMPLE);
    expect(jws).not.toContain("=");
  });

  it("carries a 64 byte signature that verifies", () => {
    expect(Buffer.from(parts[2]!, "base64url")).toHaveLength(64);
    expect(checks(jws)).toBe(true);
  });

  it("fails to verify when any one character of the body part changes", () => {
    const body = parts[1]!;
    for (let i = 0; i < body.length; i++) {
      const other = body[i] === "A" ? "B" : "A";
      const changed = `${parts[0]}.${body.slice(0, i)}${other}${body.slice(i + 1)}.${parts[2]}`;
      expect(checks(changed)).toBe(false);
    }
  });
});

describe("DroneStatePublisher", () => {
  const make = (client: DroneStateClient, publishPretend = false) =>
    new DroneStatePublisher({ client, privateKey, publishPretend, now: () => 1794212345702 });

  it("publishes a signed message to the drone's topic with QoS 0 and no retain", () => {
    const { client, publish } = fakeClient();
    make(client).handleState(FULL, "real");
    expect(publish).toHaveBeenCalledTimes(1);
    const [topic, payload, opts] = publish.mock.calls[0]!;
    expect(topic).toBe("heimdall/v1/drone/tello-01/state");
    expect(opts).toMatchObject({ qos: 0, retain: false });
    expect(checks(payload as string)).toBe(true);
    expect(Buffer.from((payload as string).split(".")[1]!, "base64url").toString()).toBe(SCHEMA_EXAMPLE);
  });

  it("drops and counts packets while disconnected, without throwing", () => {
    const { client, publish } = fakeClient(false);
    const p = make(client);
    expect(() => {
      p.handleState(FULL, "real");
      p.handleState(FULL, "real");
    }).not.toThrow();
    expect(publish).not.toHaveBeenCalled();
    expect(p.dropped).toBe(2);
  });

  it("does not count a packet with missing fields as a drop and does not publish it", () => {
    const { client, publish } = fakeClient();
    const p = make(client);
    p.handleState({ ...FULL, baro: undefined }, "real");
    expect(publish).not.toHaveBeenCalled();
    expect(p.skipped).toBe(1);
  });

  it("does not publish in pretend mode unless asked to", () => {
    const off = fakeClient();
    make(off.client).handleState(FULL, "pretend");
    expect(off.publish).not.toHaveBeenCalled();
    const on = fakeClient();
    make(on.client, true).handleState(FULL, "pretend");
    expect(on.publish).toHaveBeenCalledTimes(1);
  });

  it("never throws into the controller when the client fails", () => {
    const { client, publish } = fakeClient();
    publish.mockImplementation(() => {
      throw new Error("socket gone");
    });
    const p = make(client);
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => p.handleState(FULL, "real")).not.toThrow();
    expect(p.failed).toBe(1);
    expect(log).toHaveBeenCalled();
    log.mockRestore();
  });

  it("gives two packets in the same millisecond increasing ts values", () => {
    const { client, publish } = fakeClient();
    const p = make(client); // the clock is fixed, so both packets see the same millisecond
    p.handleState(FULL, "real");
    p.handleState(FULL, "real");
    p.handleState(FULL, "real");
    const ts = publish.mock.calls.map(
      (c) => JSON.parse(Buffer.from((c[1] as string).split(".")[1]!, "base64url").toString()).ts as number,
    );
    expect(ts).toEqual([1794212345702, 1794212345703, 1794212345704]);
  });

  it("does not use up a ts on a packet that is skipped", () => {
    const { client, publish } = fakeClient();
    const p = make(client);
    p.handleState({ ...FULL, h: 1.5 }, "real");
    p.handleState(FULL, "real");
    const body = Buffer.from((publish.mock.calls[0]![1] as string).split(".")[1]!, "base64url").toString();
    expect(body).toBe(SCHEMA_EXAMPLE);
  });

  it("ends the client on close", () => {
    const { client, end } = fakeClient();
    make(client).close();
    expect(end).toHaveBeenCalled();
  });
});
