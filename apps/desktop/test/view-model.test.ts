import { describe, expect, it } from "vitest";
import type { Phase } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../src/main/controller";
import { viewModel } from "../src/renderer/view-model";

const snap = (o: Partial<Snapshot> = {}): Snapshot => ({
  phase: "idle",
  basePhase: "idle",
  link: "lost",
  battery: null,
  heightCm: null,
  log: [],
  droneIp: "192.168.10.1",
  mode: "real",
  wifi: { supported: false, connected: false, ssid: null, onTello: false },
  hint: null,
  ...o,
});

describe("viewModel", () => {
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
});
