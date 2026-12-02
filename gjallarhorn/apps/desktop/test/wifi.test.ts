import { describe, expect, it, vi } from "vitest";
import {
  createMacWifiReader,
  isTelloSsid,
  parseAirportNetwork,
  parseMacSummary,
  parseMacWifiDevice,
  needsLocationPermission,
  parseCurrentWifi,
  parseTelloNetworks,
  skipWhileBusy,
  telloProfileXml,
} from "../src/main/wifi";

const CONNECTED = `
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 6 AX201 160MHz
    GUID                   : 11111111-2222-3333-4444-555555555555
    Physical address       : aa:bb:cc:dd:ee:ff
    State                  : connected
    BSSID                  : 12:34:56:78:9a:bc
    SSID                   : TELLO-5A2B1C
    Network type           : Infrastructure
    Radio type             : 802.11n
    Signal                 : 88%
`;

const BSSID_FIRST = `
    State                  : connected
    BSSID                  : 12:34:56:78:9a:bc
    SSID                   : HomeNet
`;

const DISCONNECTED = `
    Name                   : Wi-Fi
    State                  : disconnected
`;

const NETWORKS = `
Interface name : Wi-Fi
There are 4 networks currently visible.

SSID 1 : HomeNet
    Network type            : Infrastructure
    Authentication          : WPA2-Personal

SSID 2 : TELLO-5A2B1C
    Network type            : Infrastructure
    Authentication          : Open

SSID 3 : TELLO-5A2B1C
    Network type            : Infrastructure

SSID 4 : TELLO-FFEE00
    Network type            : Infrastructure

SSID 5 : TELLO-bad name
`;

describe("parseCurrentWifi", () => {
  it("reads the SSID, not the BSSID", () => {
    expect(parseCurrentWifi(CONNECTED)).toEqual({ connected: true, ssid: "TELLO-5A2B1C", signalPct: 88 });
  });
  it("handles BSSID before SSID", () => {
    expect(parseCurrentWifi(BSSID_FIRST)).toEqual({ connected: true, ssid: "HomeNet", signalPct: null });
  });
  it("reports disconnected", () => {
    expect(parseCurrentWifi(DISCONNECTED)).toEqual({ connected: false, ssid: null, signalPct: null });
  });
  it("treats connected without an SSID as not connected", () => {
    expect(parseCurrentWifi("    State                  : connected\n")).toEqual({ connected: false, ssid: null, signalPct: null });
  });
  it("handles empty output", () => {
    expect(parseCurrentWifi("")).toEqual({ connected: false, ssid: null, signalPct: null });
  });
});

describe("parseTelloNetworks", () => {
  it("returns de-duplicated Tello SSIDs in order", () => {
    expect(parseTelloNetworks(NETWORKS)).toEqual(["TELLO-5A2B1C", "TELLO-FFEE00"]);
  });
  it("returns empty when none", () => {
    expect(parseTelloNetworks("SSID 1 : HomeNet\n")).toEqual([]);
  });
});

describe("needsLocationPermission", () => {
  it("detects the Windows location message", () => {
    expect(
      needsLocationPermission(
        "The requested operation requires elevation or Location permission. Turn on Location services.",
      ),
    ).toBe(true);
    expect(needsLocationPermission(NETWORKS)).toBe(false);
  });
});

describe("isTelloSsid", () => {
  it("accepts only TELLO-alphanumerics", () => {
    expect(isTelloSsid("TELLO-5A2B1C")).toBe(true);
    expect(isTelloSsid("TELLO-")).toBe(false);
    expect(isTelloSsid("HomeNet")).toBe(false);
    expect(isTelloSsid('TELLO-A"><x')).toBe(false);
  });
});

describe("telloProfileXml", () => {
  it("builds an open-network profile", () => {
    const xml = telloProfileXml("TELLO-5A2B1C");
    expect(xml).toContain("http://www.microsoft.com/networking/WLAN/profile/v1");
    expect(xml).toContain("<name>TELLO-5A2B1C</name>");
    expect(xml).toContain("<authentication>open</authentication>");
    expect(xml).toContain("<encryption>none</encryption>");
    expect(xml).toContain("<connectionMode>manual</connectionMode>");
  });
  it("throws on an invalid SSID", () => {
    expect(() => telloProfileXml("evil</name>")).toThrow();
  });
});

const MAC_PORTS = `
Hardware Port: Ethernet Adapter (en4)
Device: en4
Ethernet Address: aa:bb:cc:dd:ee:00

Hardware Port: Wi-Fi\nDevice: en0
Ethernet Address: aa:bb:cc:dd:ee:ff

Hardware Port: Thunderbolt Bridge
Device: bridge0
`;

const mac = (ssidLine: string, active = "TRUE") => `<dictionary> {
  InterfaceType : WiFi
  LinkStatusActive : ${active}
  ${ssidLine}
  Security : NONE
}`;

describe("macOS Wi-Fi", () => {
  it("finds the Wi-Fi device", () => {
    expect(parseMacWifiDevice(MAC_PORTS)).toBe("en0");
    expect(parseMacWifiDevice("Hardware Port: Ethernet\nDevice: en4\n")).toBeNull();
    expect(parseMacWifiDevice("")).toBeNull();
  });
  it("finds the Wi-Fi device on a German macOS, where the port is named WLAN", () => {
    expect(parseMacWifiDevice("Hardware Port: WLAN\nDevice: en1\n")).toBe("en1");
  });
  it("reads a connected summary with a name", () => {
    expect(parseMacSummary(mac("SSID : TELLO-5A2B1C"))).toEqual({ connected: true, ssid: "TELLO-5A2B1C" });
    expect(parseMacSummary(mac("SSID : Home Net"))).toEqual({ connected: true, ssid: "Home Net" });
  });
  it("keeps connected but unnamed when the name is redacted or missing", () => {
    expect(parseMacSummary(mac("SSID : <redacted>"))).toEqual({ connected: true, ssid: null });
    expect(parseMacSummary(mac("BSSID : 12:34:56:78:9a:bc"))).toEqual({ connected: true, ssid: null });
  });
  it("reads a link that is down or an empty output as not connected", () => {
    expect(parseMacSummary(mac("SSID : TELLO-5A2B1C", "FALSE"))).toEqual({ connected: false, ssid: null });
    expect(parseMacSummary("")).toEqual({ connected: false, ssid: null });
  });
  it("reads the name from networksetup -getairportnetwork", () => {
    expect(parseAirportNetwork("Current Wi-Fi Network: TELLO-5A2B1C\n")).toBe("TELLO-5A2B1C");
    expect(parseAirportNetwork("You are not associated with an AirPort network.\n")).toBeNull();
    expect(parseAirportNetwork("Current Wi-Fi Network: <redacted>\n")).toBeNull();
  });
});

describe("Wi-Fi poll guard", () => {
  it("skips a poll while the first is still pending", async () => {
    let release: () => void = () => undefined;
    const job = vi.fn(() => new Promise<void>((resolve) => { release = resolve; }));
    const poll = skipWhileBusy(job);
    const first = poll();
    const second = await poll();
    expect(second).toBe(false);
    expect(job).toHaveBeenCalledTimes(1);
    release();
    expect(await first).toBe(true);
    const third = poll();
    release();
    expect(await third).toBe(true);
    expect(job).toHaveBeenCalledTimes(2);
  });
  it("runs again after a job that throws", async () => {
    const job = vi.fn(() => Promise.reject(new Error("x")));
    const poll = skipWhileBusy(job);
    await expect(poll()).rejects.toThrow("x");
    await expect(poll()).rejects.toThrow("x");
    expect(job).toHaveBeenCalledTimes(2);
  });
});

describe("macOS Wi-Fi reader device cache", () => {
  const out = (text: string, ok = true) => Promise.resolve({ ok, out: text });
  it("looks the device up once across several polls", async () => {
    const run = vi.fn((cmd: string, args: string[]) =>
      args[0] === "-listallhardwareports" ? out("Hardware Port: Wi-Fi\nDevice: en0\n") : out("LinkStatusActive : TRUE\nSSID : Home\n"),
    );
    const read = createMacWifiReader(run);
    for (let i = 0; i < 3; i++) expect((await read()).ssid).toBe("Home");
    const lookups = run.mock.calls.filter((c) => c[1][0] === "-listallhardwareports");
    expect(lookups).toHaveLength(1);
  });
  it("looks the device up again when a call with the cached device fails", async () => {
    let device = "en0";
    const run = vi.fn((cmd: string, args: string[]) => {
      if (args[0] === "-listallhardwareports") return out(`Hardware Port: Wi-Fi\nDevice: ${device}\n`);
      return args[1] === device ? out("LinkStatusActive : TRUE\nSSID : Home\n") : out("", false);
    });
    const read = createMacWifiReader(run);
    await read();
    device = "en1";
    expect((await read()).ssid).toBe("Home");
    expect(run.mock.calls.filter((c) => c[1][0] === "-listallhardwareports")).toHaveLength(2);
  });
});
