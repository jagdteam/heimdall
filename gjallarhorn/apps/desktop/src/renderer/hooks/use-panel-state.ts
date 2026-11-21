import { useEffect, useState } from "react";
import type { ScanResult } from "../../main/wifi-types";
import { report, ui } from "../ipc";

/** What the Wi-Fi "find and join" buttons show: the scan state, the join message, and the two actions. */
export interface WifiJoinState {
  scan: ScanResult | "scanning" | null;
  joinMsg: string | null;
  findWifi: () => void;
  joinWifi: (ssid: string) => void;
}

/** State and actions for scanning for a Tello Wi-Fi network and joining it. */
export function useWifiJoin(): WifiJoinState {
  const [scan, setScan] = useState<ScanResult | "scanning" | null>(null);
  const [joinMsg, setJoinMsg] = useState<string | null>(null);

  /** Start a scan for Tello Wi-Fi networks and show the result. */
  const findWifi = () => {
    ui("find-wifi", "button");
    setScan("scanning");
    setJoinMsg(null);
    window.gjallarhorn
      .scanWifi()
      .then(setScan)
      .catch((err: unknown) => {
        console.error("scanWifi failed", err);
        setScan(null);
      });
  };

  /** Join the chosen Tello network and show the result message. */
  const joinWifi = (ssid: string) => {
    ui("join-wifi", "button");
    setJoinMsg(`Joining ${ssid}…`);
    window.gjallarhorn
      .joinWifi(ssid)
      .then((r) => setJoinMsg(r.message))
      .catch((err: unknown) => {
        console.error("joinWifi failed", err);
        setJoinMsg("Could not join the network");
      });
  };

  return { scan, joinMsg, findWifi, joinWifi };
}

/** What the probe button and its output list show. */
export interface ProbeState {
  probing: boolean;
  probeOut: Array<{ command: string; reply: string }> | string | null;
  runProbe: () => void;
}

/** State and action for the ground-only probe of the drone. */
export function useProbe(): ProbeState {
  const [probing, setProbing] = useState(false);
  const [probeOut, setProbeOut] = useState<ProbeState["probeOut"]>(null);
  /** Run the ground-only probe and show its output. */
  const runProbe = () => {
    ui("probe", "button");
    setProbing(true);
    window.gjallarhorn
      .probe()
      .then((r) => setProbeOut(r.ok ? r.results : r.message))
      .catch((err: unknown) => {
        console.error("probe failed", err);
        setProbeOut("Probe failed");
      })
      .finally(() => setProbing(false));
  };
  return { probing, probeOut, runProbe };
}

/** What the "Open flight report" link shows: whether any log exists, a failure message, and the action. */
export interface FlightReportState {
  hasLogs: boolean;
  reportMsg: string | null;
  openReport: () => void;
}

/** State and action for the flight report link; hasLogs is re-checked whenever the log file changes. */
export function useFlightReport(logPath: string | null): FlightReportState {
  const [hasLogs, setHasLogs] = useState(false);
  const [reportMsg, setReportMsg] = useState<string | null>(null);

  useEffect(() => {
    window.gjallarhorn
      .hasLogs()
      .then(setHasLogs)
      .catch((err: unknown) => console.error("hasLogs failed", err));
  }, [logPath]);

  /** Open the newest flight report and show a message if that fails. */
  const openReport = () => {
    setReportMsg(null);
    window.gjallarhorn
      .openLastReport()
      .then((r) => setReportMsg(r.ok ? null : r.message))
      .catch((err: unknown) => {
        console.error("openLastReport failed", err);
        setReportMsg("Could not open the report");
      });
  };

  return { hasLogs, reportMsg, openReport };
}
