import type { Snapshot, DroneMode } from "../../main/controller";
import { report, ui } from "../ipc";
import type { ViewModel } from "../view-model";

/** One side of the Pretend / Real switch: highlighted when it is the current mode, sends the mode change when clicked. */
function ModeButton({ mode, label, snap, vm }: { mode: DroneMode; label: string; snap: Snapshot; vm: ViewModel }) {
  return (
    <button
      className={snap.mode === mode ? "on" : ""}
      disabled={!vm.modeEnabled}
      onClick={() => {
        ui("set-mode", "button");
        report(`setMode ${mode}`, window.gjallarhorn.setMode(mode));
      }}
    >
      {label}
    </button>
  );
}

/** The header strip: app name, the mode chips and switch, and the drone IP. */
export function TopBar({ snap, vm }: { snap: Snapshot; vm: ViewModel }) {
  return (
    <header className="topbar">
      <span className="brand">Gjallarhorn</span>
      <span className={`chip mode-${snap.mode}`}>{vm.modeLabel}</span>
      {vm.showCustomIp && <span className="chip custom-ip">CUSTOM IP</span>}
      <span className="seg" role="group" aria-label="Drone mode">
        <ModeButton mode="pretend" label="Pretend" snap={snap} vm={vm} />
        <ModeButton mode="real" label="Real" snap={snap} vm={vm} />
      </span>
      <span className="spacer" />
      <span className="ip">{snap.droneIp}</span>
    </header>
  );
}
