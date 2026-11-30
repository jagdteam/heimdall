import { describe, expect, it } from "vitest";
import { droneStateConfig } from "../src/main/config";

const ALL = {
  MQTT_HOST: "broker.example",
  MQTT_PORT: "8883",
  MQTT_TELLO_01_PASSWORD: "change-me", // the placeholder CONTRIBUTING.md allows
  MQTT_CA_FILE: "infra/certs/ca.crt",
  DRONE_PRIVATE_KEY_PATH: "keys/tello-01.pem",
};

describe("droneStateConfig", () => {
  it("is on when all four variables are set", () => {
    const c = droneStateConfig(ALL, "/repo");
    expect(c.enabled).toBe(true);
    if (c.enabled) {
      expect(c).toMatchObject({ host: "broker.example", port: 8883, publishPretend: false });
    }
  });

  it("defaults the port to 8883", () => {
    const { MQTT_PORT: _p, ...rest } = ALL;
    const c = droneStateConfig(rest, "/repo");
    expect(c.enabled && c.port).toBe(8883);
  });

  it("is off and names every missing variable, never a value", () => {
    const c = droneStateConfig({ MQTT_HOST: "broker.example", MQTT_TELLO_01_PASSWORD: "" }, "/repo");
    expect(c.enabled).toBe(false);
    if (!c.enabled) {
      expect(c.missing).toEqual(["MQTT_TELLO_01_PASSWORD", "MQTT_CA_FILE", "DRONE_PRIVATE_KEY_PATH"]);
      expect(c.message).toContain("MQTT_CA_FILE");
      expect(c.message).not.toContain("broker.example");
    }
  });

  it("takes relative paths from the repo root and keeps absolute ones", () => {
    const rel = droneStateConfig(ALL, "/repo");
    const abs = droneStateConfig({ ...ALL, MQTT_CA_FILE: "/etc/ca.crt" }, "/repo");
    expect(rel.enabled && rel.caFile.replaceAll("\\", "/")).toMatch(/\/repo\/infra\/certs\/ca\.crt$/);
    expect(abs.enabled && abs.caFile.replaceAll("\\", "/")).toMatch(/\/etc\/ca\.crt$/);
  });

  it("publishes in pretend mode only with GJALLARHORN_PUBLISH_PRETEND=1", () => {
    const on = droneStateConfig({ ...ALL, GJALLARHORN_PUBLISH_PRETEND: "1" }, "/repo");
    const other = droneStateConfig({ ...ALL, GJALLARHORN_PUBLISH_PRETEND: "true" }, "/repo");
    expect(on.enabled && on.publishPretend).toBe(true);
    expect(other.enabled && other.publishPretend).toBe(false);
  });
});
