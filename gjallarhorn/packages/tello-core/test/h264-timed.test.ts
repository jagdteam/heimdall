/// <reference types="node" />
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import {
  AccessUnitAssembler, NalSplitter, nalType, parseSps, avcCodecString, TimedFrameAssembler,
} from "../src/index";

// Numbers from fixtures/synthetic/README.md
const FRAMES = 90;

const clip = new Uint8Array(
  readFileSync(new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url)),
);

function firstSps(): Uint8Array {
  const s = new NalSplitter();
  const nals = [...s.push(clip), ...s.flush()];
  const sps = nals.find((n) => nalType(n) === 7);
  if (!sps) throw new Error("the clip has no SPS");
  return sps;
}

/** Cuts the clip the way the Tello sends it: every frame starts a new datagram, at most 1460 bytes each. */
function telloDatagrams(): Uint8Array[][] {
  const s = new NalSplitter();
  const units = new AccessUnitAssembler();
  const aus = [...s.push(clip), ...s.flush()].flatMap((n) => units.push(n));
  aus.push(...units.flush());
  return aus.map((au) => {
    const datagrams: Uint8Array[] = [];
    for (let i = 0; i < au.data.length; i += 1460) datagrams.push(au.data.subarray(i, i + 1460));
    return datagrams;
  });
}

describe("parseSps", () => {
  it("reads the clip's size and profile", () => {
    const info = parseSps(firstSps());
    expect(info.width).toBe(960);
    expect(info.height).toBe(720);
    expect(info.profileIdc).toBeGreaterThan(0);
  });

  it("builds the avc1 codec string from profile, constraint flags and level", () => {
    expect(avcCodecString({ profileIdc: 77, constraintFlags: 0x40, levelIdc: 31, width: 960, height: 720 })).toBe(
      "avc1.4d401f",
    );
  });

  it("reads a Main profile SPS with cropping (1920x1080, made by ffmpeg's libx264)", () => {
    const sps = new Uint8Array([
      0x67, 0x4d, 0x40, 0x28, 0xec, 0xa0, 0x3c, 0x01, 0x13, 0xf2, 0xe0, 0x22, 0x00, 0x00, 0x03, 0x00, 0x02, 0x00,
      0x00, 0x03, 0x00, 0x78, 0x1e, 0x30, 0x63, 0x2c,
    ]);
    const info = parseSps(sps);
    expect([info.profileIdc, info.width, info.height]).toEqual([77, 1920, 1080]);
  });

  it("reads a High 4:4:4 SPS (640x360, made by ffmpeg's libx264)", () => {
    const sps = new Uint8Array([
      0x67, 0xf4, 0x00, 0x1e, 0x91, 0x9b, 0x28, 0x14, 0x05, 0xff, 0x13, 0x80, 0x88, 0x00, 0x00, 0x03, 0x00, 0x08,
      0x00, 0x00, 0x03, 0x01, 0xe0, 0x78, 0xb1, 0x6c, 0xb0,
    ]);
    const info = parseSps(sps);
    expect([info.profileIdc, info.width, info.height]).toEqual([244, 640, 360]);
  });

  it("refuses a NAL unit that is not an SPS", () => {
    expect(() => parseSps(new Uint8Array([0x68, 0xce, 0x3c, 0x80]))).toThrow(/not an SPS/);
  });
});

describe("TimedFrameAssembler", () => {
  it("gives every frame of the clip, starting at the first keyframe", () => {
    const a = new TimedFrameAssembler();
    let n = 0;
    let t = 0;
    for (const frame of telloDatagrams()) for (const d of frame) n += a.push(d, t++).length;
    n += a.flush().length;
    expect(n).toBe(FRAMES);
    expect(a.skipped).toBe(0);
  });

  it("times each frame by the datagram that carried its last byte", () => {
    const a = new TimedFrameAssembler();
    const frames = telloDatagrams();
    const got: number[] = [];
    const lastDatagramTime: number[] = [];
    let t = 1000;
    for (const frame of frames) {
      for (const d of frame) {
        for (const f of a.push(d, t)) got.push(f.atMs);
        t += 1;
      }
      lastDatagramTime.push(t - 1);
      t += 30; // the gap between frames
    }
    for (const f of a.flush()) got.push(f.atMs);
    expect(got).toEqual(lastDatagramTime);
  });

  it("times a frame by this datagram when the next frame starts in the middle of it", () => {
    const a = new TimedFrameAssembler();
    const frames = telloDatagrams();
    // frames 0 and 1 glued into one datagram at 5 ms, then frames 2 and 3 at 9 ms and later
    const glued = new Uint8Array([...frames[0]!.flatMap((d) => [...d]), ...frames[1]!.flatMap((d) => [...d])]);
    const got: number[] = [];
    for (const f of a.push(glued, 5)) got.push(f.atMs);
    let t = 9;
    for (const d of [...frames[2]!, ...frames[3]!]) for (const f of a.push(d, t++)) got.push(f.atMs);
    // frame 0 ended inside the glued datagram; frame 1 ended at its end, before frame 2's start code
    expect(got.slice(0, 2)).toEqual([5, 5]);
  });

});

describe("TimedFrameAssembler (part 2)", () => {
  it("skips and counts frames before the first keyframe", () => {
    const a = new TimedFrameAssembler();
    const frames = telloDatagrams();
    let n = 0;
    for (const frame of frames.slice(1)) for (const d of frame) n += a.push(d, 0).length;
    n += a.flush().length;
    expect(a.skipped).toBeGreaterThan(0);
    expect(n + a.skipped).toBe(FRAMES - 1);
  });

  it("starts the first frame passed with SPS and PPS", () => {
    const a = new TimedFrameAssembler();
    const out = a.push(clip, 0);
    const first = out[0]!;
    expect(first.au.keyframe).toBe(true);
    expect(first.au.nals.map(nalType).slice(0, 2)).toEqual([7, 8]);
  });
});
