import type { Snapshot } from "../../main/controller";
import type { ProbeState } from "../hooks/use-panel-state";
import type { HoldButton } from "../hooks/use-hold-buttons";
import type { HoldControl } from "../hooks/use-hold";
import type { MarkControl } from "../hooks/use-mark";
import { report, ui } from "../ipc";
import { useNow } from "../hooks/use-snapshot";
import { videoIndicator, type ViewModel } from "../view-model";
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
  const nowMs = useNow(snap.videoOn && snap.videoRecording); // the timer ticks only while recording
  const ind = videoIndicator(snap, nowMs);
  return (
    <button
      className={`small video-btn${snap.videoOn ? " connected" : ""}`}
      disabled={!connected && !snap.videoOn}
      title={`Relay the drone's video to 127.0.0.1:${snap.relayPort} and record it next to the flight log.`}
      onClick={() => {
        const on = !snap.videoOn;
        ui(on ? "video-on" : "video-off", "button");
        report("video", window.gjallarhorn.video(on));
      }}
    >
      <span className={`rec-light ${ind.light}${ind.blink ? " blink" : ""}`} aria-hidden="true" />
      <span>{ind.label}</span>
      {ind.timer !== null && <span className="rec-timer">{ind.timer}</span>}
    </button>
  );
}

/** Writes a numbered mark to the flight log (for the drift check) and shows "Mark n" for 1 s. Never sends anything to the drone. */
function MarkButton({ vm, mark }: { vm: ViewModel; mark: MarkControl }) {
  return (
    <>
      <button
        className="small"
        disabled={!vm.markEnabled}
        title="Write a numbered mark to the flight log. Keyboard M, controller Y."
        onClick={() => mark.markNow("button")}
      >
        Mark
      </button>
      {mark.toast && (
        <span className="mark-toast" role="status">
          {mark.toast}
        </span>
      )}
    </>
  );
}

/** Switches Hold (steady the picture with small nudges) on or off; the label shows its state. Disabled, with the reason as the tooltip, when unavailable. */
function HoldButton({ vm, hold }: { vm: ViewModel; hold: HoldControl }) {
  return (
    <button className="small" disabled={!vm.holdEnabled} title={vm.holdTitle} onClick={() => hold.holdNow("button")}>
      {vm.holdLabel}
    </button>
  );
}

/** Home (fly back to the node's LEDs and land) and Set home (keep how big the board looks now as the landing size). */
function HomeButtons({ vm }: { vm: ViewModel }) {
  return (
    <>
      <button className="small" disabled={!vm.homeEnabled} title={vm.homeTitle} onClick={() => report("home", window.gjallarhorn.home("button"))}>
        {vm.homeLabel}
      </button>
      <button
        className="small"
        title="Hover where the drone should land, facing the node, then press: keeps how big the board looks now as the landing size."
        onClick={() => report("setHome", window.gjallarhorn.setHome())}
      >
        {vm.setHomeLabel}
      </button>
    </>
  );
}

/** Connect, Disconnect, Reset, "Drone is on the ground" and Probe: the buttons about the link rather than flying. */
export function ConnectRow(props: {
  snap: Snapshot;
  vm: ViewModel;
  mark: MarkControl;
  hold: HoldControl;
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
      <MarkButton vm={vm} mark={props.mark} />
      <HoldButton vm={vm} hold={props.hold} />
      <HomeButtons vm={vm} />
    </div>
  );
}
