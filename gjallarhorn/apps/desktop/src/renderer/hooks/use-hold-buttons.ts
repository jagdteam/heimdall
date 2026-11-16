import { useMemo, useRef, useState, type MutableRefObject, type RefObject } from "react";
import type { UiAction, UiSource } from "../../main/flight-types";
import { shouldConfirm } from "../flight-input";
import { HoldToConfirm, createEmergencyHold } from "../hold-to-confirm";
import { padHoldConfirms } from "../input-gate";
import { report, ui } from "../ipc";
import type { ViewModel } from "../view-model";

/** The latest view model, kept in a ref so long-lived handlers never read a stale one. */
export type VmRef = MutableRefObject<ViewModel>;
/** The gamepad the stick loop is using right now (index and id), or null. */
export type ChosenPad = MutableRefObject<{ index: number; id: string } | null>;

/** One on-screen hold-to-confirm button: the timer object, the button element ref, and the fill progress (0 to 1). */
export interface HoldButton {
  btn: HoldToConfirm;
  ref: RefObject<HTMLButtonElement | null>;
  progress: number;
}

/** Everything the controls need from the hold-to-confirm logic. */
export interface HoldButtons {
  hold: HoldToConfirm;
  padEmergency: HoldToConfirm;
  padTakeoff: HoldToConfirm;
  /** Fill progress shared by the Emergency button, Esc and the pad bumpers. */
  progress: number;
  takeoff: HoldButton;
  hop: HoldButton;
  reset: HoldButton;
  ground: HoldButton;
}

/** The emergency holds (button or Esc, and the pad bumpers); both feed one progress value. */
function useEmergencyHolds(vmRef: VmRef, holdSource: MutableRefObject<UiSource>, chosenPad: ChosenPad) {
  const [progress, setProgress] = useState(0);
  const hold = useMemo(
    () =>
      createEmergencyHold({
        onConfirm: () => {
          if (shouldConfirm(vmRef.current)) {
            ui("emergency", holdSource.current);
            report("emergency", window.gjallarhorn.emergency());
          }
        },
        onCancel: () => ui("emergency-hold-cancel", holdSource.current),
        onProgress: setProgress,
      }),
    [],
  );
  const padEmergency = useMemo(
    () =>
      createEmergencyHold({
        onConfirm: () => {
          // re-read the pad: the hold must still be physically true, not just remembered
          const held = padHoldConfirms({
            pads: navigator.getGamepads?.() ?? [],
            chosen: chosenPad.current,
            buttons: [4, 5],
            allowed: shouldConfirm(vmRef.current),
          });
          if (held) {
            ui("emergency", "gamepad");
            report("emergency", window.gjallarhorn.emergency());
          }
        },
        onCancel: () => ui("emergency-hold-cancel", "gamepad"),
        onProgress: setProgress,
      }),
    [],
  );
  return { hold, padEmergency, progress };
}

/** The 1 s hold on the A button that takes off; it re-reads the pad so the hold must still be physically true. */
function usePadTakeoff(vmRef: VmRef, chosenPad: ChosenPad): HoldToConfirm {
  return useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          const held = padHoldConfirms({
            pads: navigator.getGamepads?.() ?? [],
            chosen: chosenPad.current,
            buttons: [0],
            allowed: vmRef.current.takeoffEnabled,
          });
          if (held) {
            ui("takeoff", "gamepad");
            report("takeoff", window.gjallarhorn.takeoff());
          }
        },
        onCancel: () => ui("takeoff-hold-cancel", "gamepad"),
      }),
    [],
  );
}

/** What makes one on-screen hold button different from another. */
interface HoldSpec {
  /** Flight log action name; also the label used if the call fails. */
  action: UiAction;
  /** Flight log action when the pilot lets go early; none for buttons that do not log it. */
  cancelAction?: UiAction;
  /** True when the view model currently allows this action. */
  allowed: (vm: ViewModel) => boolean;
  /** The call to the main process, made when the hold completes. */
  call: () => Promise<unknown>;
}

/** One on-screen hold button: after the full hold it blurs the button and, if still allowed, logs and runs the action. */
function useHoldButton(vmRef: VmRef, spec: HoldSpec): HoldButton {
  const [progress, setProgress] = useState(0);
  const ref = useRef<HTMLButtonElement>(null);
  const cancelAction = spec.cancelAction;
  const btn = useMemo(
    () =>
      new HoldToConfirm({
        onConfirm: () => {
          ref.current?.blur();
          if (spec.allowed(vmRef.current)) {
            ui(spec.action, "pointer");
            report(spec.action, spec.call());
          }
        },
        onCancel: cancelAction ? () => ui(cancelAction, "pointer") : undefined,
        onProgress: setProgress,
      }),
    [],
  );
  return { btn, ref, progress };
}

/** Build every hold-to-confirm object the controls use. */
export function useHoldButtons(vmRef: VmRef, holdSource: MutableRefObject<UiSource>, chosenPad: ChosenPad): HoldButtons {
  const { hold, padEmergency, progress } = useEmergencyHolds(vmRef, holdSource, chosenPad);
  const padTakeoff = usePadTakeoff(vmRef, chosenPad);
  const takeoff = useHoldButton(vmRef, {
    action: "takeoff",
    cancelAction: "takeoff-hold-cancel",
    allowed: (vm) => vm.takeoffEnabled,
    call: () => window.gjallarhorn.takeoff(),
  });
  const ground = useHoldButton(vmRef, {
    action: "confirm-ground",
    allowed: (vm) => vm.showConfirmGround,
    call: () => window.gjallarhorn.confirmOnGround(),
  });
  const reset = useHoldButton(vmRef, {
    action: "reset",
    allowed: (vm) => vm.canReset,
    call: () => window.gjallarhorn.reset(),
  });
  const hop = useHoldButton(vmRef, {
    action: "hop",
    cancelAction: "hop-hold-cancel",
    allowed: (vm) => vm.takeoffEnabled,
    call: () => window.gjallarhorn.hop(),
  });
  return { hold, padEmergency, padTakeoff, progress, takeoff, hop, reset, ground };
}
