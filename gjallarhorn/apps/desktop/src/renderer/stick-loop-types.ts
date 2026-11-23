import type { MutableRefObject } from "react";
import type { Sticks } from "@gjallarhorn/tello-core";
import type { HoldSource, Snapshot } from "../main/controller";
import type { UiSource } from "../main/flight-types";
import type { HoldToConfirm } from "./hold-to-confirm";
import type { PadInfo } from "./sticks";
import type { ViewModel } from "./view-model";

/** The React state setters the loop uses to show what it sees; each one is only called when its value changed. */
export interface StickLoopSetters {
  setActive: (f: (a: boolean) => boolean) => void;
  setPadId: (id: string | null) => void;
  setPadList: (list: PadInfo[]) => void;
  setPadIndex: (index: number | null) => void;
  setArmed: (armed: boolean) => void;
  setPreview: (s: Sticks) => void;
  setTrig: (t: [number, number]) => void;
  setLit: (lit: boolean[]) => void;
  setShown: (s: Sticks) => void;
}

/** Everything the loop borrows from the React component that starts it. */
export interface StickLoopDeps extends StickLoopSetters {
  vmRef: MutableRefObject<ViewModel>;
  snapRef: MutableRefObject<Snapshot>;
  maxPctRef: MutableRefObject<number>;
  changeSpeedRef: MutableRefObject<(n: number) => void>;
  preferredPad: MutableRefObject<string | null>;
  chosenPad: MutableRefObject<{ index: number; id: string } | null>;
  padTakeoff: HoldToConfirm;
  padEmergency: HoldToConfirm;
  landNow: (source: UiSource) => void;
  /** Write a mark to the flight log (the Y button). */
  markNow: () => void;
  /** Switch Hold on or off (the X button). */
  holdNow: (source: HoldSource) => void;
}
