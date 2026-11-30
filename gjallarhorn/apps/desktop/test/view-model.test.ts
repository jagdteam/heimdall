import { describe, expect, it } from "vitest";
import type { Phase } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../src/main/controller";
import { mmss, pendingText, videoIndicator, viewModel } from "../src/renderer/view-model";

const snap = (o: Partial<Snapshot> = {}): Snapshot => ({
  phase: "idle",
  basePhase: "idle",
  link: "lost",
  battery: null,
  heightCm: null,
  log: [],
  droneIp: "192.168.10.1",
  mode: "real",
  wifi: { supported: false, connected: false, ssid: null, onTello: false, signalPct: null },
  hint: null,
  stale: false,
  nonStandardIp: false,
  alert: null,
  logPath: null,
  pending: null,
  landPending: false,
  landSentAtMs: null,
  stickArmEpoch: 0,
  mayBeAirborne: false,
  motorsDown: false,
  videoOn: false,
  videoRecording: false,
  videoSinceMs: null,
  relayPort: 11112,
  recording: false,
  hold: { state: "off", reason: null },
  home: { state: "off", reason: null, targetDs: null },
  ...o,
});

describe("viewModel (part 1)", () => {
  it("maps phase to label and tone", () => {
    const table: Array<[Phase, string, string]> = [
      ["idle", "Not connected", "neutral"],
      ["connecting", "Connecting…", "busy"],
      ["sdk", "Ready", "good"],
      ["takingoff", "Taking off…", "busy"],
      ["flying", "Flying", "good"],
      ["landing", "Landing…", "busy"],
      ["lost", "Connection lost", "bad"],
    ];
    for (const [phase, label, tone] of table) {
      const vm = viewModel(snap({ phase, basePhase: phase === "lost" ? "flying" : phase }));
      expect(vm.stageLabel).toBe(label);
      expect(vm.stageTone).toBe(tone);
    }
  });

  it("enables connect only when idle", () => {
    expect(viewModel(snap()).connectEnabled).toBe(true);
    expect(viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok" })).connectEnabled).toBe(false);
  });

  it("enables takeoff only in sdk with a live link", () => {
    expect(viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok" })).takeoffEnabled).toBe(true);
    expect(viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "degraded" })).takeoffEnabled).toBe(true);
    expect(viewModel(snap({ phase: "lost", basePhase: "sdk", link: "lost" })).takeoffEnabled).toBe(false);
    expect(viewModel(snap({ phase: "flying", basePhase: "flying", link: "ok" })).takeoffEnabled).toBe(false);
  });

  it("land retry and deferred land rules", () => {
    const land = (o: Partial<Snapshot>) => viewModel(snap({ phase: "landing", basePhase: "landing", link: "ok", ...o }));
    const now = 1_000_000;
    const vmAt = (o: Partial<Snapshot>, at: number) =>
      viewModel(snap({ phase: "landing", basePhase: "landing", link: "ok", ...o }), at);
    expect(vmAt({ landSentAtMs: now - 3999 }, now)).toMatchObject({ landEnabled: false, landLabel: "Land", landIsRetry: false });
    expect(vmAt({ landSentAtMs: now - 4000 }, now)).toMatchObject({ landEnabled: true, landLabel: "Land again", landIsRetry: true });
    // no new snapshot, only the renderer clock moved on: Land again enables at 4 s
    expect(vmAt({ landSentAtMs: now - 3000 }, now + 1000).landIsRetry).toBe(true);
    expect(land({ landSentAtMs: null }).landEnabled).toBe(false);
    const pend = viewModel(snap({ phase: "takingoff", basePhase: "takingoff", link: "ok", landPending: true }));
    expect(pend).toMatchObject({ landEnabled: false, landLabel: "Landing after takeoff…", emergencyEnabled: true });
    expect(viewModel(snap({ phase: "flying", basePhase: "flying", link: "ok" })).landLabel).toBe("Land");
  });
});

describe("viewModel (part 2)", () => {
  it("enables land and emergency by base phase", () => {
    const at = (basePhase: Phase) => viewModel(snap({ phase: basePhase, basePhase, link: "ok" }));
    expect(at("takingoff").landEnabled).toBe(true);
    expect(at("flying").landEnabled).toBe(true);
    expect(at("landing").landEnabled).toBe(false);
    expect(at("sdk").landEnabled).toBe(false);
    expect(at("takingoff").emergencyEnabled).toBe(true);
    expect(at("flying").emergencyEnabled).toBe(true);
    expect(at("landing").emergencyEnabled).toBe(true);
    expect(at("sdk").emergencyEnabled).toBe(false);
    expect(at("idle").emergencyEnabled).toBe(false);
  });

  it("keeps land and emergency enabled while lost in flight, and shows the banner", () => {
    const vm = viewModel(snap({ phase: "lost", basePhase: "flying", link: "lost" }));
    expect(vm.showLostBanner).toBe(true);
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect(viewModel(snap({ phase: "flying", basePhase: "flying", link: "ok" })).showLostBanner).toBe(false);
  });

  it("keeps land and emergency on after a reconnect while the drone is hovering", () => {
    const vm = viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok", heightCm: 80 }));
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.takeoffEnabled).toBe(false);
    const grounded = viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok", heightCm: 0 }));
    expect(grounded.landEnabled).toBe(false);
    expect(grounded.emergencyEnabled).toBe(false);
    expect(grounded.takeoffEnabled).toBe(true);
    const unknown = viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok", heightCm: null }));
    expect(unknown.landEnabled).toBe(false);
    expect(unknown.takeoffEnabled).toBe(true);
  });

  it("uses the last known height for land even when the link is lost and the data is old", () => {
    const vm = viewModel(snap({ phase: "lost", basePhase: "sdk", link: "lost", heightCm: 80, stale: true }));
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.takeoffEnabled).toBe(false);
  });
});

describe("viewModel (part 3)", () => {
  it("marks old readouts", () => {
    const vm = viewModel(snap({ battery: 87, heightCm: 80, stale: true }));
    expect(vm.batteryText).toBe("87% (old)");
    expect(vm.heightText).toBe("80 cm (old)");
    const none = viewModel(snap({ stale: true }));
    expect(none.batteryText).toBe("–");
    expect(none.heightText).toBe("–");
  });

  it("formats readouts", () => {
    expect(viewModel(snap()).batteryText).toBe("–");
    expect(viewModel(snap()).heightText).toBe("–");
    const vm = viewModel(snap({ battery: 87, heightCm: 80 }));
    expect(vm.batteryText).toBe("87%");
    expect(vm.heightText).toBe("80 cm");
  });

  it("formats link text", () => {
    expect(viewModel(snap({ basePhase: "idle", link: "ok" })).linkText).toBe("none");
    expect(viewModel(snap({ phase: "connecting", basePhase: "connecting", link: "ok" })).linkText).toBe("none");
    const sdk = (link: Snapshot["link"]) => viewModel(snap({ phase: "sdk", basePhase: "sdk", link })).linkText;
    expect(sdk("ok")).toBe("good");
    expect(sdk("degraded")).toBe("weak");
    expect(sdk("lost")).toBe("lost");
  });

  it("labels the connect button", () => {
    expect(viewModel(snap()).connectLabel).toBe("Connect");
    expect(viewModel(snap({ phase: "connecting", basePhase: "connecting" })).connectLabel).toBe("Connecting…");
    expect(viewModel(snap({ phase: "sdk", basePhase: "sdk" })).connectLabel).toBe("✓ Connected");
    expect(viewModel(snap({ phase: "flying", basePhase: "flying" })).connectLabel).toBe("✓ Connected");
  });
});

describe("viewModel (part 4)", () => {
  it("flags connected tone, disconnect and mode switch availability", () => {
    const at = (basePhase: Phase) => viewModel(snap({ phase: basePhase, basePhase }));
    expect(at("idle").connectedTone).toBe(false);
    expect(at("connecting").connectedTone).toBe(false);
    expect(at("sdk").connectedTone).toBe(true);
    expect(at("flying").connectedTone).toBe(true);
    expect(at("sdk").disconnectEnabled).toBe(true);
    expect(at("flying").disconnectEnabled).toBe(false);
    expect(at("idle").disconnectEnabled).toBe(false);
    expect(at("idle").modeEnabled).toBe(true);
    expect(at("connecting").modeEnabled).toBe(false);
    expect(at("sdk").modeEnabled).toBe(false);
  });

  it("labels the mode", () => {
    expect(viewModel(snap({ mode: "pretend" })).modeLabel).toBe("PRETEND DRONE");
    expect(viewModel(snap({ mode: "real" })).modeLabel).toBe("REAL DRONE");
  });

  it("shows the custom IP chip only for a non-standard real IP", () => {
    expect(viewModel(snap()).showCustomIp).toBe(false);
    expect(viewModel(snap({ nonStandardIp: true })).showCustomIp).toBe(true);
  });

  it("describes the Wi-Fi", () => {
    const wifi = (mode: Snapshot["mode"], w: Partial<Snapshot["wifi"]>) =>
      viewModel(snap({ mode, wifi: { supported: true, connected: false, ssid: null, onTello: false, signalPct: null, ...w } }));
    const pretend = wifi("pretend", {});
    expect(pretend.wifiText).toBe("Wi-Fi: not needed (pretend drone)");
    expect(pretend.wifiTone).toBe("neutral");
    const unsupported = wifi("real", { supported: false });
    expect(unsupported.wifiText).toBe("Wi-Fi: unknown on this system");
    expect(unsupported.wifiTone).toBe("neutral");
    const tello = wifi("real", { connected: true, ssid: "TELLO-5A2B1C", onTello: true, signalPct: null });
    expect(tello.wifiText).toBe("Wi-Fi: TELLO-5A2B1C ✓");
    expect(tello.wifiTone).toBe("good");
    const other = wifi("real", { connected: true, ssid: "HomeNet" });
    expect(other.wifiText).toBe("Wi-Fi: HomeNet (not the drone)");
    expect(other.wifiTone).toBe("bad");
    const none = wifi("real", {});
    expect(none.wifiText).toBe("Wi-Fi: not connected");
    expect(none.wifiTone).toBe("bad");
  });
});

describe("viewModel (part 5)", () => {
  it("shows the join button only for real, supported, off-Tello, idle", () => {
    const w = { supported: true, connected: false, ssid: null, onTello: false, signalPct: null };
    expect(viewModel(snap({ mode: "real", wifi: w })).showJoinWifi).toBe(true);
    expect(viewModel(snap({ mode: "pretend", wifi: w })).showJoinWifi).toBe(false);
    expect(viewModel(snap({ mode: "real", wifi: { ...w, supported: false } })).showJoinWifi).toBe(false);
    expect(viewModel(snap({ mode: "real", wifi: { ...w, onTello: true, signalPct: null } })).showJoinWifi).toBe(false);
    expect(viewModel(snap({ mode: "real", wifi: w, phase: "sdk", basePhase: "sdk" })).showJoinWifi).toBe(false);
  });

  it("computes the height fraction, clamped to 0..200 cm", () => {
    expect(viewModel(snap()).heightPct).toBe(0);
    expect(viewModel(snap({ heightCm: 80 })).heightPct).toBe(0.4);
    expect(viewModel(snap({ heightCm: 500 })).heightPct).toBe(1);
    expect(viewModel(snap({ heightCm: -5 })).heightPct).toBe(0);
  });
});

describe("pendingText", () => {
  it("is null when nothing is pending", () => {
    expect(pendingText(null, 5000)).toBeNull();
  });

  it("names the action and shows seconds with one decimal", () => {
    expect(pendingText({ command: "takeoff", sinceMs: 1000 }, 3400)).toEqual({
      text: "Waiting for the drone: Take off… 2.4 s",
      amber: false,
    });
    expect(pendingText({ command: "command", sinceMs: 0 }, 0)?.text).toBe("Waiting for the drone: Connect… 0.0 s");
    expect(pendingText({ command: "land", sinceMs: 0 }, 100)?.text).toBe("Waiting for the drone: Land… 0.1 s");
    expect(pendingText({ command: "emergency", sinceMs: 0 }, 1250)?.text).toBe("Waiting for the drone: Emergency stop… 1.3 s");
  });

  it("turns amber only after 3 s", () => {
    expect(pendingText({ command: "land", sinceMs: 0 }, 3000)?.amber).toBe(false);
    expect(pendingText({ command: "land", sinceMs: 0 }, 3001)?.amber).toBe(true);
  });

  it("never shows negative time", () => {
    expect(pendingText({ command: "land", sinceMs: 500 }, 400)?.text).toBe("Waiting for the drone: Land… 0.0 s");
  });

  it("takeoff is not enabled while the drone may be airborne, even in sdk with the link ok and h 0", () => {
    const vm = viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok", heightCm: 0, mayBeAirborne: true }));
    expect(vm.takeoffEnabled).toBe(false);
    expect(viewModel(snap({ phase: "sdk", basePhase: "sdk", link: "ok", heightCm: 0 })).takeoffEnabled).toBe(true);
  });

  it("shows ground confirm with the link up only after the motors stopped (crash or emergency)", () => {
    const base = { phase: "sdk", basePhase: "sdk", link: "ok", mayBeAirborne: true } as const;
    expect(viewModel(snap({ ...base })).showConfirmGround).toBe(false);
    expect(viewModel(snap({ ...base, motorsDown: true })).showConfirmGround).toBe(true);
    expect(viewModel(snap({ ...base, motorsDown: true, mayBeAirborne: false })).showConfirmGround).toBe(false);
    expect(viewModel(snap({ ...base, link: "lost", phase: "lost" })).showConfirmGround).toBe(true);
  });
});

describe("viewModel Mark", () => {
  it("enables Mark only while a flight is being recorded", () => {
    expect(viewModel(snap()).markEnabled).toBe(false);
    expect(viewModel(snap({ recording: true })).markEnabled).toBe(true);
  });
});

describe("viewModel Hold", () => {
  it("labels the button by state and disables it, with the reason, when unavailable", () => {
    const off = viewModel(snap({ hold: { state: "off", reason: null } }));
    expect([off.holdLabel, off.holdEnabled]).toEqual(["Hold: Off", true]);
    expect(viewModel(snap({ hold: { state: "holding", reason: null } })).holdLabel).toBe("Holding");
    expect(viewModel(snap({ hold: { state: "no-camera", reason: null } })).holdLabel).toBe("Hold: No camera");
    const un = viewModel(snap({ hold: { state: "unavailable", reason: "Hold works only while flying" } }));
    expect(un.holdEnabled).toBe(false);
    expect(un.holdTitle).toContain("Hold works only while flying");
  });
});

describe("videoIndicator", () => {
  it("off: grey light, Not recording, no timer", () => {
    expect(videoIndicator(snap())).toEqual({ light: "grey", blink: false, label: "Not recording", timer: null });
  });
  it("on without an MP4: red light, Live, no timer", () => {
    const s = snap({ videoOn: true, videoRecording: false, videoSinceMs: 1000 });
    expect(videoIndicator(s, 99000)).toEqual({ light: "red", blink: false, label: "Live", timer: null });
  });
  it("recording: blinking red light, Recording, mm:ss since the start", () => {
    const s = snap({ videoOn: true, videoRecording: true, videoSinceMs: 1000 });
    expect(videoIndicator(s, 1000 + 65_900)).toEqual({ light: "red", blink: true, label: "Recording", timer: "01:05" });
  });
  it("formats mm:ss", () => {
    expect(mmss(0)).toBe("00:00");
    expect(mmss(-5)).toBe("00:00");
    expect(mmss(3_600_000)).toBe("60:00");
  });
});
