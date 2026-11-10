import { existsSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { newestLog, writeReportFor } from "../src/main/flight-report-files";

let dir: string;
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "gj-rep-"));
});
afterEach(() => rmSync(dir, { recursive: true, force: true }));

describe("flight report files", () => {
  it("writes the html next to the jsonl", () => {
    const f = join(dir, "flight-1.jsonl");
    writeFileSync(
      f,
      '{"t":"2026-11-05T12:00:00.000Z","ms":0,"type":"error","message":"x"}\n' +
        '{"t":"2026-11-05T12:00:01.000Z","ms":1000,"type":"state","raw":"h:5;","h":5}\n',
    );
    const out = writeReportFor(f);
    expect(out).toBe(join(dir, "flight-1.html"));
    expect(existsSync(out)).toBe(true);
    expect(readFileSync(out, "utf8")).toContain("<svg");
  });

  it("finds the newest jsonl, or null", () => {
    expect(newestLog(dir)).toBeNull();
    expect(newestLog(join(dir, "missing"))).toBeNull();
    const a = join(dir, "a.jsonl");
    const b = join(dir, "b.jsonl");
    writeFileSync(a, "");
    writeFileSync(b, "");
    utimesSync(a, 2000, 2000);
    utimesSync(b, 1000, 1000);
    expect(newestLog(dir)).toBe(a);
  });
});
