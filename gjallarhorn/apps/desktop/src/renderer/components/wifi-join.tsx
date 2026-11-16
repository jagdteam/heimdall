import type { ScanResult } from "../../main/wifi-types";
import type { WifiJoinState } from "../hooks/use-panel-state";

/** What a finished scan found: no networks, a button per network, or the reason it failed. */
function ScanOutcome({ scan, joinWifi }: { scan: ScanResult; joinWifi: (ssid: string) => void }) {
  if (!scan.ok) {
    return (
      <span className="muted">
        {scan.reason === "location-off"
          ? "Turn on Windows Location services so the app can see Wi-Fi networks"
          : (scan.message ?? "Could not look for Wi-Fi networks")}
      </span>
    );
  }
  if (scan.networks.length === 0) {
    return <span className="muted">No Tello Wi-Fi found. Is the drone switched on?</span>;
  }
  return (
    <>
      {scan.networks.map((n) => (
        <button key={n} className="small" onClick={() => joinWifi(n)}>
          Join {n}
        </button>
      ))}
    </>
  );
}

/** The "Find Tello Wi-Fi" button with its scan results and the join message. */
export function WifiJoin({ wifi }: { wifi: WifiJoinState }) {
  const { scan, joinMsg, findWifi, joinWifi } = wifi;
  return (
    <div className="join">
      <button className="small" disabled={scan === "scanning"} onClick={findWifi}>
        Find Tello Wi-Fi
      </button>
      {scan === "scanning" && <span className="muted">Looking…</span>}
      {scan !== null && scan !== "scanning" && <ScanOutcome scan={scan} joinWifi={joinWifi} />}
      {joinMsg && <span className="muted">{joinMsg}</span>}
    </div>
  );
}
