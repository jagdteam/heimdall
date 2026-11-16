import type { Snapshot } from "../../main/controller";
import { UNFOCUSED_BANNER, showUnfocusedBanner } from "../input-gate";
import { report, ui } from "../ipc";
import type { ViewModel } from "../view-model";

/** The warning banners at the top: a failed land or emergency, an unfocused window, and a lost connection. */
export function Banners({ snap, vm, active }: { snap: Snapshot; vm: ViewModel; active: boolean }) {
  return (
    <>
      {snap.alert && (
        <div className="banner alert" role="alert">
          <span>{snap.alert}</span>
          <button
            className="small"
            onClick={() => {
              ui("dismiss-alert", "button");
              report("dismissAlert", window.gjallarhorn.dismissAlert());
            }}
          >
            Dismiss
          </button>
        </div>
      )}
      {showUnfocusedBanner(vm.emergencyEnabled, active) && (
        <div className="banner" role="alert">
          {UNFOCUSED_BANNER}
        </div>
      )}
      {vm.showLostBanner && (
        <div className="banner">
          Connection lost. Sticks are neutral, the drone hovers. It lands itself after 15 s without contact.
        </div>
      )}
    </>
  );
}
