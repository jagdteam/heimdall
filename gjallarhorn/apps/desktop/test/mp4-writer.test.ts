/// <reference types="node" />
import { afterEach, describe, expect, it } from "vitest";
import { mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { avcCodecString, AccessUnitAssembler, NalSplitter, nalType, parseSps } from "@gjallarhorn/tello-core";
import { Mp4Writer } from "../src/main/mp4-writer";
import type { Mp4Frame } from "../src/main/video-types";

const clip = new Uint8Array(
  readFileSync(new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url)),
);

const dirs: string[] = [];
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
});

/** The clip's access units. */
function clipAus() {
  const s = new NalSplitter();
  const units = new AccessUnitAssembler();
  const aus = [...s.push(clip), ...s.flush()].flatMap((n) => units.push(n));
  return [...aus, ...units.flush()];
}

/** One frame's bytes followed by an Annex-B filler NAL (type 12) so it weighs about `extra` bytes. */
function padded(data: Uint8Array, extra: number): Uint8Array {
  const out = new Uint8Array(data.length + 5 + extra).fill(0xff);
  out.set(data, 0);
  out.set([0, 0, 0, 1, 0x0c], data.length);
  return out;
}

describe("Mp4Writer on disk", () => {
  it("writes to the file while recording and passes 16 MiB without a cap", async () => {
    const dir = mkdtempSync(join(tmpdir(), "gj-mp4-"));
    dirs.push(dir);
    const path = join(dir, "long.mp4");
    const aus = clipAus();
    const sps = aus[0]!.nals.find((n) => nalType(n) === 7)!;
    const info = parseSps(sps);
    const w = new Mp4Writer(path, { codec: avcCodecString(info), width: info.width, height: info.height });
    const extra = 400_000;
    const total = 50; // about 20 MB of frames
    let sizeBeforeFinish = 0;
    for (let i = 0; i < total; i++) {
      const au = aus[i % aus.length]!;
      const frame: Mp4Frame = {
        data: padded(au.data, extra),
        key: au.keyframe,
        timestampS: i / 30,
        durationS: 1 / 30,
      };
      await w.add(frame);
      if (i === 40) sizeBeforeFinish = statSync(path).size;
    }
    // Before finish(), the frames written so far are already in the file.
    expect(sizeBeforeFinish).toBeGreaterThan(4_000_000);
    const midSize = statSync(path).size;
    await w.finish();
    const finalSize = statSync(path).size;
    expect(finalSize).toBeGreaterThan(16_777_216);
    expect(finalSize).toBeGreaterThanOrEqual(midSize);
  });
});
