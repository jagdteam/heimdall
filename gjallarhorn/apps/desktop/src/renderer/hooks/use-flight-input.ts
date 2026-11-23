import { useRef, useState, type MutableRefObject } from "react";
import type { Snapshot } from "../../main/controller";
import type { UiSource } from "../../main/flight-types";
import type { InputDeps } from "../flight-input";
import { landWith } from "../ipc";
import { loadMaxPct, saveMaxPct } from "../pad-storage";
import type { ViewModel } from "../view-model";
import { useHold, type HoldControl } from "./use-hold";
import { useMark, type MarkControl } from "./use-mark";
import { useFlightKeys } from "./use-flight-keys";
import { useGamepadSticks, type PadView } from "./use-gamepad-sticks";
import { useHoldButtons, type ChosenPad, type HoldButtons } from "./use-hold-buttons";

/** Everything the controls panel needs to handle the pilot's input. */
export interface FlightInput {
  holds: HoldButtons;
  deps: InputDeps;
  pad: PadView;
  /** How the current emergency hold was started, for the flight log. */
  holdSource: MutableRefObject<UiSource>;
  landNow: (source: UiSource) => void;
  maxPct: number;
  changeSpeed: (n: number) => void;
  /** The Mark control: its on-screen label and the function every input uses. */
  mark: MarkControl;
  /** The Hold control: the function every input uses. */
  hold: HoldControl;
}

/** The speed limit: its value, a setter that also saves it, and refs the long-lived stick loop reads. */
function useSpeed() {
  const [maxPct, setMaxPct] = useState(loadMaxPct);
  const maxPctRef = useRef(maxPct);
  maxPctRef.current = maxPct;
  /** Set the speed limit and save it. */
  const changeSpeed = (n: number) => {
    setMaxPct(n);
    saveMaxPct(n);
  };
  const changeSpeedRef = useRef<(n: number) => void>(() => {});
  changeSpeedRef.current = changeSpeed;
  return { maxPct, maxPctRef, changeSpeed, changeSpeedRef };
}

/** Wire up every way the pilot can fly: hold buttons, keyboard, gamepad, and the speed limit. */
export function useFlightInput(snap: Snapshot, vm: ViewModel): FlightInput {
  // Keep the latest view model and snapshot for the long-lived key handlers.
  const vmRef = useRef(vm);
  vmRef.current = vm;
  const snapRef = useRef(snap);
  snapRef.current = snap;
  const holdSource = useRef<UiSource>("key");
  const chosenPad: ChosenPad = useRef(null);
  const { maxPct, maxPctRef, changeSpeed, changeSpeedRef } = useSpeed();
  /** Land with the current view model deciding between Land and Land again. */
  const landNow = (source: UiSource) => landWith(vmRef.current.landIsRetry, source);
  const holds = useHoldButtons(vmRef, holdSource, chosenPad);
  const mark = useMark();
  const hold = useHold();
  const deps = useFlightKeys(vm, vmRef, holdSource, holds, landNow, mark.markNow, hold.holdNow);
  const refs = { vmRef, snapRef, maxPctRef, changeSpeedRef, chosenPad };
  const pad = useGamepadSticks(refs, holds.padTakeoff, holds.padEmergency, landNow, mark.markNow, hold.holdNow);
  return { holds, deps, pad, holdSource, landNow, maxPct, changeSpeed, mark, hold };
}
