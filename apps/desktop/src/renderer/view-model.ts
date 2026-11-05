import type { Phase } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../main/controller";

export type StageTone = "neutral" | "busy" | "good" | "bad";

export interface ViewModel {
  stageLabel: string;
  stageTone: StageTone;
  connectEnabled: boolean;
  takeoffEnabled: boolean;
  landEnabled: boolean;
  emergencyEnabled: boolean;
  showLostBanner: boolean;
  batteryText: string;
  heightText: string;
  linkText: string;
}

const LABELS: Record<Phase, string> = {
  idle: "Not connected",
  connecting: "Connecting…",
  sdk: "Ready",
  takingoff: "Taking off…",
  flying: "Flying",
  landing: "Landing…",
  lost: "Connection lost",
};

const TONES: Record<Phase, StageTone> = {
  idle: "neutral",
  connecting: "busy",
  sdk: "good",
  takingoff: "busy",
  flying: "good",
  landing: "busy",
  lost: "bad",
};

function linkText(s: Snapshot): string {
  if (s.basePhase === "idle" || s.basePhase === "connecting") return "none";
  if (s.link === "ok") return "good";
  if (s.link === "degraded") return "weak";
  return "lost";
}

export function viewModel(s: Snapshot): ViewModel {
  const base = s.basePhase;
  return {
    stageLabel: LABELS[s.phase],
    stageTone: TONES[s.phase],
    connectEnabled: base === "idle",
    takeoffEnabled: base === "sdk" && s.link !== "lost",
    landEnabled: base === "takingoff" || base === "flying",
    emergencyEnabled: base === "takingoff" || base === "flying" || base === "landing",
    showLostBanner: s.phase === "lost",
    batteryText: s.battery === null ? "–" : `${s.battery}%`,
    heightText: s.heightCm === null ? "–" : `${s.heightCm} cm`,
    linkText: linkText(s),
  };
}
