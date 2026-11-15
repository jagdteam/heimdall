import type { ViewModel } from "./view-model";

export type ViewModelLike = Pick<ViewModel, "landEnabled" | "emergencyEnabled">;

export interface InputDeps {
  getVm: () => ViewModelLike;
  land: () => void;
  hold: { begin(): void; end(): void; holding: boolean };
}

/** Space lands; Escape starts the emergency hold. Auto-repeat never re-triggers either. */
export function onKeyDown(
  e: { code: string; repeat: boolean; preventDefault(): void },
  d: InputDeps,
): void {
  if (e.code === "Space") {
    e.preventDefault();
    if (e.repeat) return;
    if (d.getVm().landEnabled) d.land();
  } else if (e.code === "Escape") {
    if (e.repeat) return;
    if (d.getVm().emergencyEnabled) d.hold.begin();
  }
}

/** Releasing Esc ends the emergency hold. */
export function onKeyUp(e: { code: string }, d: InputDeps): void {
  if (e.code === "Escape") d.hold.end();
}

/** Losing window focus ends the emergency hold. */
export function onBlur(d: InputDeps): void {
  d.hold.end();
}

/** Only the primary button starts the emergency hold. */
export function onPointerDown(e: { button: number }, d: InputDeps): void {
  if (e.button !== 0) return;
  if (d.getVm().emergencyEnabled) d.hold.begin();
}

/** Pointer up, leave and cancel. */
export function onPointerEnd(d: InputDeps): void {
  d.hold.end();
}

/** If emergency becomes unavailable while a hold is running, drop the hold. */
export function onVmChange(vm: ViewModelLike, d: InputDeps): void {
  if (!vm.emergencyEnabled && d.hold.holding) d.hold.end();
}

/** HoldToConfirm's onConfirm re-checks this so a stale hold never confirms. */
export function shouldConfirm(vm: ViewModelLike): boolean {
  return vm.emergencyEnabled;
}
