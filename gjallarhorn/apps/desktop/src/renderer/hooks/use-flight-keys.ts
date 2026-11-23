import { useEffect, useMemo, type MutableRefObject } from "react";
import type { HoldSource } from "../../main/controller";
import type { UiSource } from "../../main/flight-types";
import { onBlur, onKeyDown, onKeyUp, onVmChange, type InputDeps } from "../flight-input";
import { ui } from "../ipc";
import type { ViewModel } from "../view-model";
import type { HoldButtons, VmRef } from "./use-hold-buttons";

/** End each on-screen hold as soon as the view model stops allowing its action. */
function useEndHoldsWhenBlocked(vm: ViewModel, deps: InputDeps, holds: HoldButtons): void {
  const takeoffBtn = holds.takeoff.btn;
  const hopBtn = holds.hop.btn;
  const resetBtn = holds.reset.btn;
  const groundBtn = holds.ground.btn;
  useEffect(() => {
    onVmChange(vm, deps);
    if (!vm.takeoffEnabled) {
      takeoffBtn.end();
      hopBtn.end();
    }
    if (!vm.canReset) resetBtn.end();
    if (!vm.showConfirmGround) groundBtn.end();
  }, [vm, deps, takeoffBtn, hopBtn, resetBtn, groundBtn]);
}

/** Listen for keys and window focus; Esc starts the emergency hold, losing focus ends every hold. */
function useKeyListeners(
  vmRef: VmRef,
  holdSource: MutableRefObject<UiSource>,
  deps: InputDeps,
  holds: HoldButtons,
  markNow: () => void,
  holdNow: (source: HoldSource) => void,
): void {
  const { hold } = holds;
  const takeoffBtn = holds.takeoff.btn;
  const hopBtn = holds.hop.btn;
  const resetBtn = holds.reset.btn;
  const groundBtn = holds.ground.btn;
  useEffect(() => {
    /** Esc starts the emergency hold (and logs it); every key also goes to the shared key handler. */
    const kd = (e: KeyboardEvent) => {
      if (e.code === "Escape" && !e.repeat && vmRef.current.emergencyEnabled && !hold.holding) {
        holdSource.current = "key";
        ui("emergency-hold-start", "key");
      }
      if (e.code === "KeyH" && !e.repeat && !e.ctrlKey && !e.metaKey && !e.altKey && vmRef.current.holdEnabled) holdNow("key");
      if (e.code === "KeyM" && !e.repeat && !e.ctrlKey && !e.metaKey && !e.altKey && vmRef.current.markEnabled) markNow();
      onKeyDown(e, deps);
    };
    /** Key release goes to the shared key handler. */
    const ku = (e: KeyboardEvent) => onKeyUp(e, deps);
    /** Window lost focus or went hidden: every hold ends. */
    const bl = () => {
      onBlur(deps);
      takeoffBtn.end();
      hopBtn.end();
      resetBtn.end();
      groundBtn.end();
    };
    /** A hidden window ends every hold, like losing focus. */
    const vis = () => {
      if (document.hidden) bl();
    };
    window.addEventListener("keydown", kd);
    window.addEventListener("keyup", ku);
    window.addEventListener("blur", bl);
    document.addEventListener("visibilitychange", vis);
    return () => {
      window.removeEventListener("keydown", kd);
      window.removeEventListener("keyup", ku);
      window.removeEventListener("blur", bl);
      document.removeEventListener("visibilitychange", vis);
    };
  }, [deps, hold, takeoffBtn, hopBtn, resetBtn, groundBtn, markNow, holdNow]);
}

/**
 * Wire the keyboard (Space lands, Esc holds for emergency, M marks, H toggles Hold) and window focus to the flight input logic.
 * Returns the shared input deps, which the Emergency button uses too.
 */
export function useFlightKeys(
  vm: ViewModel,
  vmRef: VmRef,
  holdSource: MutableRefObject<UiSource>,
  holds: HoldButtons,
  landNow: (source: UiSource) => void,
  markNow: () => void,
  holdNow: (source: HoldSource) => void,
): InputDeps {
  const { hold } = holds;
  const deps = useMemo<InputDeps>(
    () => ({
      getVm: () => vmRef.current,
      land: () => {
        landNow("key");
      },
      hold,
    }),
    [hold],
  );
  useEndHoldsWhenBlocked(vm, deps, holds);
  useKeyListeners(vmRef, holdSource, deps, holds, markNow, holdNow);
  return deps;
}
