import { Banners } from "./components/banners";
import { ControlsPanel } from "./components/controls-panel";
import { HeightBar } from "./components/height-bar";
import { StagePanel } from "./components/stage-panel";
import { TopBar } from "./components/top-bar";
import { useFlightInput } from "./hooks/use-flight-input";
import { useFlightReport, useProbe, useWifiJoin } from "./hooks/use-panel-state";
import { useNow, useSnapshot } from "./hooks/use-snapshot";
import { pendingText, viewModel } from "./view-model";

/** The whole window: banners, the top bar, and the stage, height and controls panels, all driven by one snapshot. */
export function App() {
  const snap = useSnapshot();
  // Tick every 100 ms, only while an action waits for the drone or a land awaits its reply.
  const nowMs = useNow(snap.pending !== null || snap.landSentAtMs !== null);
  const vm = viewModel(snap, nowMs);
  const input = useFlightInput(snap, vm);
  const wifi = useWifiJoin();
  const probe = useProbe();
  const report = useFlightReport(snap.logPath);
  const waiting = pendingText(snap.pending, nowMs);
  return (
    <div className="app">
      <Banners snap={snap} vm={vm} active={input.pad.active} />
      <TopBar snap={snap} vm={vm} />
      <main className="body">
        <StagePanel snap={snap} vm={vm} waiting={waiting} wifi={wifi} probeOut={probe.probeOut} report={report} />
        <HeightBar vm={vm} />
        <ControlsPanel snap={snap} vm={vm} input={input} probe={probe} />
      </main>
    </div>
  );
}
