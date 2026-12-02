import { execFile } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

const TELLO_RE = /^TELLO-[A-Za-z0-9]+$/;

export type { JoinResult, ScanResult, WifiStatus } from "./wifi-types";
import type { JoinResult, ScanResult, WifiStatus } from "./wifi-types";

/** True when the network name looks like a Tello access point (TELLO-xxxxxx). */
export function isTelloSsid(s: string): boolean {
  return TELLO_RE.test(s);
}

/** Split "Key   : value" lines into [key, value] (first colon only). */
function keyValues(output: string): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  for (const line of output.split(/\r?\n/)) {
    const i = line.indexOf(":");
    if (i < 0) continue;
    out.push([line.slice(0, i).trim(), line.slice(i + 1).trim()]);
  }
  return out;
}

/** Read the connection state, network name and signal strength from the output of netsh wlan show interfaces. */
export function parseCurrentWifi(output: string): {
  connected: boolean;
  ssid: string | null;
  signalPct: number | null;
} {
  let state = "";
  let ssid = "";
  let signalPct: number | null = null;
  for (const [key, value] of keyValues(output)) {
    const k = key.toLowerCase();
    if (k === "state" && !state) state = value.toLowerCase();
    else if (k === "ssid" && !ssid) ssid = value;
    else if (k === "signal" && signalPct === null) {
      const m = /^(\d{1,3})\s*%/.exec(value);
      if (m) signalPct = Math.min(100, Number(m[1]));
    }
  }
  if (state !== "connected" || !ssid) return { connected: false, ssid: null, signalPct: null };
  return { connected: true, ssid, signalPct };
}

/** Find the Wi-Fi device name (for example "en0") in the output of networksetup -listallhardwareports, or null. */
export function parseMacWifiDevice(output: string): string | null {
  let isWifi = false;
  for (const [key, value] of keyValues(output)) {
    const k = key.toLowerCase();
    if (k === "hardware port") isWifi = /^(wi-?fi|airport|wlan)$/i.test(value);
    else if (k === "device" && isWifi && value) return value;
  }
  return null;
}

/**
 * Read the link state and network name from the output of ipconfig getsummary <device> on macOS.
 * Connected means the link is active. The name is null when macOS hides it (macOS 14 and later give
 * "<redacted>" or nothing without Location permission), so the caller never guesses.
 */
export function parseMacSummary(output: string): { connected: boolean; ssid: string | null } {
  let active: boolean | null = null;
  let ssid = "";
  for (const [key, value] of keyValues(output)) {
    if (key === "LinkStatusActive" && active === null) active = value.toUpperCase() === "TRUE";
    else if (key === "SSID" && !ssid) ssid = value;
  }
  const hidden = ssid === "" || /^<?redacted>?$/i.test(ssid);
  const connected = active ?? !hidden;
  if (!connected) return { connected: false, ssid: null };
  return { connected: true, ssid: hidden ? null : ssid };
}

/** Read the network name from the output of networksetup -getairportnetwork <device>, or null when none or hidden. */
export function parseAirportNetwork(output: string): string | null {
  const m = /^Current (?:Wi-Fi|AirPort) Network:\s*(.+?)\s*$/im.exec(output);
  const name = m?.[1];
  if (name === undefined || /^<?redacted>?$/i.test(name)) return null;
  return name;
}

/** List the Tello network names found in the output of netsh wlan show networks, without repeats. */
export function parseTelloNetworks(output: string): string[] {
  const found: string[] = [];
  for (const line of output.split(/\r?\n/)) {
    const m = /^\s*SSID\s+\d+\s*:\s*(.*?)\s*$/i.exec(line);
    const name = m?.[1];
    if (name !== undefined && isTelloSsid(name) && !found.includes(name)) found.push(name);
  }
  return found;
}

/** True when netsh output says the scan needs Windows Location services. */
export function needsLocationPermission(output: string): boolean {
  return /location/i.test(output);
}

/** Build the Windows Wi-Fi profile XML for joining an open Tello network; refuses names that are not Tello networks. */
export function telloProfileXml(ssid: string): string {
  if (!isTelloSsid(ssid)) throw new Error(`Not a Tello SSID: ${ssid}`);
  return `<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>${ssid}</name>
  <SSIDConfig>
    <SSID>
      <name>${ssid}</name>
    </SSID>
  </SSIDConfig>
  <connectionType>ESS</connectionType>
  <connectionMode>manual</connectionMode>
  <MSM>
    <security>
      <authEncryption>
        <authentication>open</authentication>
        <encryption>none</encryption>
        <useOneX>false</useOneX>
      </authEncryption>
    </security>
  </MSM>
</WLANProfile>
`;
}

// ---- thin runner (not unit-tested) ----

const isWindows = process.platform === "win32";

interface Run {
  ok: boolean;
  out: string;
}

/** Run a netsh command (hidden window, 15 s limit) and return whether it succeeded plus its combined output. */
function netsh(args: string[]): Promise<Run> {
  return new Promise((resolve) => {
    execFile("netsh", args, { windowsHide: true, timeout: 15000 }, (err, stdout, stderr) => {
      resolve({ ok: !err, out: `${stdout}${stderr}` });
    });
  });
}

/** Run a program and return whether it succeeded plus its combined output. */
function run(cmd: string, args: string[]): Promise<Run> {
  return new Promise((resolve) => {
    execFile(cmd, args, { timeout: 15000 }, (err, stdout, stderr) => {
      resolve({ ok: !err, out: `${stdout}${stderr}` });
    });
  });
}

/** Runs a program and reports whether it succeeded plus its combined output. */
export type RunFn = (cmd: string, args: string[]) => Promise<Run>;

/**
 * Build the macOS Wi-Fi reader. It looks the Wi-Fi device name up once and reuses it on later calls;
 * when a call with the remembered device fails, it forgets the name and looks it up again.
 */
export function createMacWifiReader(runCmd: RunFn): () => Promise<WifiStatus> {
  const none: WifiStatus = { supported: false, connected: false, ssid: null, onTello: false, signalPct: null, canJoin: false };
  let cachedDevice: string | null = null;

  const lookupDevice = async (): Promise<string | null> => {
    const ports = await runCmd("networksetup", ["-listallhardwareports"]);
    cachedDevice = parseMacWifiDevice(ports.out);
    return cachedDevice;
  };

  return async () => {
    let device = cachedDevice;
    let fresh = false;
    if (device === null) {
      device = await lookupDevice();
      fresh = true;
    }
    if (device === null) return none;
    let summary = await runCmd("ipconfig", ["getsummary", device]);
    if (!summary.ok && !fresh) {
      device = await lookupDevice();
      if (device === null) return none;
      summary = await runCmd("ipconfig", ["getsummary", device]);
    }
    if (!summary.ok) {
      cachedDevice = null;
      return none;
    }
    const cur = parseMacSummary(summary.out);
    let ssid = cur.ssid;
    if (cur.connected && ssid === null) {
      ssid = parseAirportNetwork((await runCmd("networksetup", ["-getairportnetwork", device])).out);
    }
    return {
      supported: true,
      connected: cur.connected,
      ssid,
      onTello: ssid !== null && isTelloSsid(ssid),
      signalPct: null,
      canJoin: false,
    };
  };
}

/** The current network on macOS, read without admin rights; scanning and joining stay unsupported there. */
const getCurrentWifiMac = createMacWifiReader(run);

/**
 * Wrap an async job so a call made while the previous one is still running is skipped.
 * The wrapper resolves true when it ran the job and false when it skipped it, so results never land out of order.
 */
export function skipWhileBusy(job: () => Promise<void>): () => Promise<boolean> {
  let busy = false;
  return async () => {
    if (busy) return false;
    busy = true;
    try {
      await job();
    } finally {
      busy = false;
    }
    return true;
  };
}

/** The current Wi-Fi status; supported on Windows and macOS. */
export async function getCurrentWifi(): Promise<WifiStatus> {
  if (process.platform === "darwin") return getCurrentWifiMac();
  if (!isWindows) return { supported: false, connected: false, ssid: null, onTello: false, signalPct: null };
  const r = await netsh(["wlan", "show", "interfaces"]);
  const cur = parseCurrentWifi(r.out);
  return { supported: true, ...cur, onTello: cur.ssid !== null && isTelloSsid(cur.ssid) };
}

/** Scan for Tello networks; only supported on Windows. */
export async function scanTelloNetworks(): Promise<ScanResult> {
  if (!isWindows) return { ok: false, reason: "unsupported" };
  const r = await netsh(["wlan", "show", "networks"]);
  if (needsLocationPermission(r.out)) return { ok: false, reason: "location-off" };
  if (!r.ok) return { ok: false, reason: "error", message: r.out.trim() };
  return { ok: true, networks: parseTelloNetworks(r.out) };
}

/** Add a Wi-Fi profile for the Tello network and connect to it; only supported on Windows. */
export async function joinTello(ssid: string): Promise<JoinResult> {
  if (!isWindows) return { ok: false, message: "unsupported" };
  if (!isTelloSsid(ssid)) return { ok: false, message: "Not a Tello network" };
  const dir = await mkdtemp(join(tmpdir(), "gjallarhorn-"));
  const file = join(dir, "tello.xml");
  try {
    await writeFile(file, telloProfileXml(ssid), "utf8");
    const add = await netsh(["wlan", "add", "profile", `filename=${file}`, "user=current"]);
    if (!add.ok) return { ok: false, message: add.out.trim() || "Could not add the Wi-Fi profile" };
    const conn = await netsh(["wlan", "connect", `name=${ssid}`, `ssid=${ssid}`]);
    return { ok: conn.ok, message: conn.out.trim() || (conn.ok ? "Joining…" : "Could not join") };
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}
