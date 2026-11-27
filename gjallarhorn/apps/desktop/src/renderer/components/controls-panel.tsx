import type { Snapshot } from "../../main/controller";
import type { FlightInput } from "../hooks/use-flight-input";
import type { ProbeState } from "../hooks/use-panel-state";
import { ui } from "../ipc";
import type { ViewModel } from "../view-model";
import { ConnectRow } from "./connect-row";
import { BigHoldButton, EmergencyButton, LandButton } from "./hold-buttons";
import { InputPanel } from "./input-panel";

/** The right panel: connection buttons, Take off, Hop test, Land, Emergency stop and the input help panel. */
export function ControlsPanel(props: { snap: Snapshot; vm: ViewModel; input: FlightInput; probe: ProbeState }) {
  const { snap, vm, input, probe } = props;
  const { holds } = input;
  return (
    <section className="controls">
      <ConnectRow snap={snap} vm={vm} mark={input.mark} hold={input.hold} reset={holds.reset} ground={holds.ground} probe={probe} />
      <BigHoldButton hold={holds.takeoff} vm={vm} startAction="takeoff-hold-start" label="Take off" />
      <BigHoldButton hold={holds.hop} vm={vm} startAction="hop-hold-start" label="Hop test" />
      <LandButton vm={vm} landNow={input.landNow} />
      <EmergencyButton
        vm={vm}
        deps={input.deps}
        progress={holds.progress}
        hold={holds.hold}
        onStart={() => {
          input.holdSource.current = "pointer";
          ui("emergency-hold-start", "pointer");
        }}
      />
      <InputPanel pad={input.pad} maxPct={input.maxPct} changeSpeed={input.changeSpeed} />
    </section>
  );
}
