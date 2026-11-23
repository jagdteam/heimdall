import { useEffect, useRef, useState, type MutableRefObject } from "react";
import type { Sticks } from "@gjallarhorn/tello-core";
import type { HoldSource, Snapshot } from "../../main/controller";
import type { UiSource } from "../../main/flight-types";
import { LIGHTS, NEUTRAL } from "../app-constants";
import type { HoldToConfirm } from "../hold-to-confirm";
import { loadPadId, savePadId } from "../pad-storage";
import { StickLoop } from "../stick-loop";
import type { PadInfo } from "../sticks";
import type { ViewModel } from "../view-model";
import type { ChosenPad } from "./use-hold-buttons";

/** What the controls panel shows about the keyboard and gamepad input. */
export interface PadView {
  /** False while the window is unfocused or hidden (input is ignored then). */
  active: boolean;
  armed: boolean;
  padId: string | null;
  /** Sticks as sent to the drone. */
  shown: Sticks;
  /** Raw input before the arming and flying gates. */
  preview: Sticks;
  padList: PadInfo[];
  padIndex: number | null;
  lit: boolean[];
  trig: [number, number];
  choosePadByUser: (index: number) => void;
}

/** The live values the stick loop reads, all kept in refs so the loop never sees stale ones. */
export interface StickRefs {
  vmRef: MutableRefObject<ViewModel>;
  snapRef: MutableRefObject<Snapshot>;
  maxPctRef: MutableRefObject<number>;
  changeSpeedRef: MutableRefObject<(n: number) => void>;
  chosenPad: ChosenPad;
}

/** Run the keyboard and gamepad stick loop while mounted, and expose what it sees for the UI. */
export function useGamepadSticks(
  refs: StickRefs,
  padTakeoff: HoldToConfirm,
  padEmergency: HoldToConfirm,
  landNow: (source: UiSource) => void,
  markNow: () => void,
  holdNow: (source: HoldSource) => void,
): PadView {
  const [armed, setArmed] = useState(true);
  const [padId, setPadId] = useState<string | null>(null);
  const [shown, setShown] = useState<Sticks>(NEUTRAL);
  const [preview, setPreview] = useState<Sticks>(NEUTRAL);
  const [padList, setPadList] = useState<PadInfo[]>([]);
  const [padIndex, setPadIndex] = useState<number | null>(null);
  const [lit, setLit] = useState<boolean[]>(LIGHTS.map(() => false));
  const [trig, setTrig] = useState<[number, number]>([0, 0]);
  const [active, setActive] = useState(true);
  const preferredPad = useRef<string | null>(loadPadId());

  useEffect(() => {
    const loop = new StickLoop({
      ...refs,
      preferredPad,
      padTakeoff,
      padEmergency,
      landNow,
      markNow,
      holdNow,
      setActive,
      setPadId,
      setPadList,
      setPadIndex,
      setArmed,
      setPreview,
      setTrig,
      setLit,
      setShown,
    });
    loop.start();
    return () => loop.stop();
  }, [padTakeoff, padEmergency, markNow, holdNow]);

  /** The pilot picked a controller from the list: use it now and remember it for next time. */
  const choosePadByUser = (index: number) => {
    const id = padList.find((p) => p.index === index)?.id;
    if (id === undefined) return;
    preferredPad.current = id;
    savePadId(id);
  };

  return { active, armed, padId, shown, preview, padList, padIndex, lit, trig, choosePadByUser };
}
