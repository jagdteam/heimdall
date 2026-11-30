import { createPrivateKey, type KeyObject } from "node:crypto";
import { readFileSync } from "node:fs";
import mqtt from "mqtt";
import type { DroneStateConfig } from "./config";
import { DroneStatePublisher } from "./drone-state-publisher";

/**
 * Connect to the broker over TLS as tello-01 and wrap the client in a publisher. The broker
 * certificate is always checked against the CA file. Returns null (after logging why) when
 * the key or CA file cannot be read, so a bad setup never stops the app.
 */
export function startDroneStatePublisher(
  config: Extract<DroneStateConfig, { enabled: true }>,
): DroneStatePublisher | null {
  let privateKey: KeyObject;
  let ca: Buffer;
  try {
    privateKey = createPrivateKey(readFileSync(config.keyPath));
    ca = readFileSync(config.caFile);
  } catch (err) {
    console.error("Drone state publishing is off: could not read the key or CA file", err instanceof Error ? err.message : String(err));
    return null;
  }
  const client = mqtt.connect(`mqtts://${config.host}:${config.port}`, {
    username: "tello-01",
    password: config.password,
    ca,
    rejectUnauthorized: true,
    queueQoSZero: false, // never keep old readings for later: drop them
    clientId: "gjallarhorn-tello-01",
  });
  client.on("error", (err) => console.error("Drone state MQTT error", err.message));
  client.on("connect", () => console.log("Drone state MQTT connected"));
  return new DroneStatePublisher({ client, privateKey, publishPretend: config.publishPretend });
}
