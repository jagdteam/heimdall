import type { ReactNode } from "react";
import type { UiAction, UiSource } from "../../main/flight-types";
import type { InputDeps } from "../flight-input";
import { onPointerDown, onPointerEnd } from "../flight-input";
import type { HoldButton } from "../hooks/use-hold-buttons";
import { holdButtonKeyDown, onHoldButtonDown } from "../input-gate";
import { ui } from "../ipc";
import type { ViewModel } from "../view-model";

/** Background that fills the small button from the left as its hold progresses; none while idle. */
function fillStyle(progress: number): { backgroundImage: string } | undefined {
  if (progress <= 0) return undefined;
  return { backgroundImage: `linear-gradient(to right, var(--accent) ${Math.round(progress * 100)}%, transparent 0)` };
}

/** A small text button that must be held (1 s) to act: used for Reset and "Drone is on the ground". */
export function SmallHoldButton(props: {
  hold: HoldButton;
  /** True when the view model currently allows the action. */
  enabled: boolean;
  disabled?: boolean;
  title: string;
  children: ReactNode;
}) {
  const { btn, ref, progress } = props.hold;
  return (
    <button
      ref={ref}
      className="small"
      disabled={props.disabled}
      title={props.title}
      style={fillStyle(progress)}
      onPointerDown={(e) => onHoldButtonDown(e, props.enabled, btn)}
      onPointerUp={(e) => {
        btn.end();
        e.currentTarget.blur();
      }}
      onPointerLeave={() => btn.end()}
      onPointerCancel={() => btn.end()}
      onKeyDown={holdButtonKeyDown}
    >
      {props.children}
    </button>
  );
}

/** A big button that must be held (1 s) to act, with a fill bar: used for Take off and Hop test. */
export function BigHoldButton(props: {
  hold: HoldButton;
  vm: ViewModel;
  /** Flight log action written when the pilot starts the hold. */
  startAction: UiAction;
  label: string;
}) {
  const { btn, ref, progress } = props.hold;
  const enabled = props.vm.takeoffEnabled;
  return (
    <button
      ref={ref}
      className="btn holdbtn"
      disabled={!enabled}
      onPointerDown={(e) => {
        if (e.button === 0 && enabled && !btn.holding) ui(props.startAction, "pointer");
        onHoldButtonDown(e, enabled, btn);
      }}
      onPointerUp={(e) => {
        btn.end();
        e.currentTarget.blur();
      }}
      onPointerLeave={() => btn.end()}
      onPointerCancel={() => btn.end()}
      onKeyDown={holdButtonKeyDown}
    >
      <span className="fill" style={{ width: `${Math.round(progress * 100)}%` }} />
      <span className="text">
        {props.label}
        <span className="hint">hold 1 s</span>
      </span>
    </button>
  );
}

/** The Land button (or "Land again"); one tap, always visible. */
export function LandButton({ vm, landNow }: { vm: ViewModel; landNow: (source: UiSource) => void }) {
  return (
    <button
      className="btn accent"
      disabled={!vm.landEnabled}
      onClick={() => {
        landNow("button");
      }}
    >
      {vm.landLabel}
      <span className="hint">Space</span>
    </button>
  );
}

/** The Emergency stop button: hold 0.5 s (the same hold as Esc); records how the hold started. */
export function EmergencyButton(props: {
  vm: ViewModel;
  deps: InputDeps;
  progress: number;
  /** The Esc/button hold itself, read live on pointer down so an Esc hold that began this tick is seen. */
  hold: { readonly holding: boolean };
  onStart: () => void;
}) {
  const { vm, deps } = props;
  return (
    <button
      className="btn danger"
      disabled={!vm.emergencyEnabled}
      onPointerDown={(e) => {
        if (e.button === 0 && vm.emergencyEnabled && !props.hold.holding) props.onStart();
        onPointerDown(e, deps);
      }}
      onPointerUp={() => onPointerEnd(deps)}
      onPointerLeave={() => onPointerEnd(deps)}
      onPointerCancel={() => onPointerEnd(deps)}
    >
      <span className="fill" style={{ width: `${Math.round(props.progress * 100)}%` }} />
      <span className="text">
        Emergency stop
        <span className="hint">hold 0.5 s · Esc</span>
      </span>
    </button>
  );
}
