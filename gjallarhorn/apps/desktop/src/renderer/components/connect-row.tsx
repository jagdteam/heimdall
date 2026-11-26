import type { Snapshot } from "../../main/controller";
import type { ProbeState } from "../hooks/use-panel-state";
import type { HoldButton } from "../hooks/use-hold-buttons";
import { report, ui } from "../ipc";
import type { ViewModel } from "../view-model";
import { SmallHoldButton } from "./hold-buttons";

/** The Connect button and, when allowed, the Disconnect link. */
function ConnectButtons({ vm }: { vm: ViewModel }) {
  return (
    <>
      <button
        className={`btn${vm.connectedTone ? " connected" : ""}`}
        disabled={!vm.connectEnabled}
        onClick={() => {
          ui("connect", "button");
          report("connect", window.gjallarhorn.connect());
        }}
      >
        {vm.connectLabel}
      </button>
      {vm.disconnectEnabled && (
        <button
          className="link"
          onClick={() => {
            ui("disconnect", "button");
            report("disconnect", window.gjallarhorn.disconnect());
          }}
        >
          Disconnect
        </button>
      )}
    </>
  );
}

/** Video on or off: relays the video to the vision code's port and records it next to the flight log. */
function VideoButton({ snap }: { snap: Snapshot }) {
  const connected = snap.basePhase !== "idle" && snap.basePhase !== "connecting";
  return (
    <button
      className={`small${snap.videoOn ? " connected" : ""}`}
      disabled={!connected && !snap.videoOn}
      title={`Relay the drone's video to 127.0.0.1:${snap.relayPort} and record it next to the flight log.`}
      onClick={() => {
        const on = !snap.videoOn;
        ui(on ? "video-on" : "video-off", "button");
        report("video", window.gjallarhorn.video(on));
      }}
    >
      {snap.videoOn ? `Video on (port ${snap.relayPort})` : "Video off"}
    </button>
  );
}

/** Connect, Disconnect, Reset, "Drone is on the ground" and Probe: the buttons about the link rather than flying. */
export function ConnectRow(props: {
  snap: Snapshot;
  vm: ViewModel;
  reset: HoldButton;
  ground: HoldButton;
  probe: ProbeState;
}) {
  const { snap, vm, probe } = props;
  const probeEnabled = snap.basePhase === "sdk" && snap.heightCm === 0;
  return (
    <div className="connect-wrap">
      <ConnectButtons vm={vm} />
      <SmallHoldButton
        hold={props.reset}
        enabled={vm.canReset}
        disabled={!vm.canReset}
        title="Tear down the connection and reconnect. Hold 1 s."
      >
        Reset (hold 1 s)
      </SmallHoldButton>
      {vm.showConfirmGround && (
        <SmallHoldButton
          hold={props.ground}
          enabled={vm.showConfirmGround}
          title="The drone cannot report its height. Hold 1 s only if you can see it is on the ground."
        >
          Drone is on the ground (hold 1 s)
        </SmallHoldButton>
      )}
      <button className="small" disabled={!probeEnabled || probe.probing} onClick={probe.runProbe}>
        Probe drone
      </button>
      <VideoButton snap={snap} />
    </div>
  );
}
