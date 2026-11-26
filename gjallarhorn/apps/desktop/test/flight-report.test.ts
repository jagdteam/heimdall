import { describe, expect, it } from "vitest";
import { parseFlightLog, renderFlightReport } from "../src/main/flight-report";
import type { FlightEvent } from "../src/main/flight-types";

const at = (ms: number) => ({ t: new Date(Date.UTC(2026, 10, 5, 12, 0, 0) + ms).toISOString(), ms });

function sample(): FlightEvent[] {
  return [
    { ...at(0), type: "session", mode: "real", droneIp: "192.168.10.1", commandPort: 8889, statePort: 8890, appVersion: "1" },
    { ...at(100), type: "ui", action: "takeoff", source: "button" },
    { ...at(120), type: "send", port: 8889, text: "takeoff" },
    { ...at(200), type: "state", raw: "x", h: 0, tof: 10, bat: 90, pitch: 0, roll: 0, yaw: 0, agx: 0, agy: 0, agz: -1000 },
    { ...at(1200), type: "state", raw: "x", h: 120, tof: 118, bat: 63, pitch: 2, roll: -1, yaw: 5, agx: 30, agy: 40, agz: 0 },
    { ...at(1500), type: "wifi", connected: true, ssid: "TELLO-ABC", signalPct: 80 },
    { ...at(2000), type: "wifi", connected: true, ssid: "TELLO-ABC", signalPct: 55 },
    { ...at(3000), type: "link", status: "lost" },
    { ...at(5000), type: "link", status: "ok" },
    { ...at(8000), type: "send", port: 8889, text: "land" },
    { ...at(8050), type: "recv", port: 8889, text: "error" },
    { ...at(8100), type: "result", command: "land", ok: false, reason: "error", reply: "error", latencyMs: 50 },
    { ...at(8200), type: "alert", text: "LAND FAILED: error" },
    { ...at(8300), type: "result", command: "takeoff", ok: false, reason: "error", reply: "<script>alert(1)</script>", latencyMs: 9 },
  ];
}

describe("renderFlightReport", () => {
  const html = renderFlightReport(sample(), "Test flight");

  it("is one self-contained page with svg charts", () => {
    expect(html).toContain("<!doctype html>");
    expect(html).toContain("<svg");
    expect(html).not.toMatch(/(src|href)="https?:/);
  });

  it("shows the summary numbers", () => {
    expect(html).toContain("Test flight");
    expect(html).toContain("120 cm");
    expect(html).toContain("63 %");
    expect(html).toContain("192.168.10.1");
    expect(html).toContain("LAND FAILED: error");
    expect(html).toContain("TELLO-ABC");
  });

  it("lists the failed land with its reply and the link-lost period", () => {
    expect(html).toMatch(/land[^<]*FAILED[^<]*error/i);
    expect(html).toMatch(/lost[^<]*\+3\.00 s[^<]*2\.00 s/i);
  });

  it("marks land on the charts", () => {
    expect(html).toContain('data-marker="send land"');
    expect(html).toContain('data-marker="ui takeoff"');
    expect(html).toContain('data-marker-kind="fail"');
  });

  it("escapes HTML in replies", () => {
    expect(html).not.toContain("<script>alert(1)</script>");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
  });

  it("copes with an empty log", () => {
    expect(renderFlightReport([], "Empty")).toContain("Empty");
  });
});

describe("parseFlightLog", () => {
  it("skips corrupt lines and blanks", () => {
    const good = JSON.stringify({ t: "2026-11-05T12:00:00.000Z", ms: 0, type: "error", message: "a" });
    const out = parseFlightLog(`${good}\n{not json\n\n[1,2]\n{"type":"x"}\n${good}\n`);
    expect(out).toHaveLength(2);
    expect(out[0]).toMatchObject({ type: "error", message: "a" });
  });
});

describe("renderFlightReport marks", () => {
  it("lists every mark with its number and time", () => {
    const events: FlightEvent[] = [
      ...sample(),
      { ...at(2500), type: "mark", n: 1 },
      { ...at(4000), type: "mark", n: 2 },
    ];
    const html = renderFlightReport(events, "Marks");
    expect(html).toContain("<dt>Marks</dt>");
    expect(html).toContain("Mark 1 at +2.50 s");
    expect(html).toContain("Mark 2 at +4.00 s");
  });

  it("says none when the flight has no marks", () => {
    expect(renderFlightReport(sample(), "No marks")).toMatch(/<dt>Marks<\/dt><dd>none<\/dd>/);
  });
});
