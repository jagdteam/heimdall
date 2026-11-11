/// <reference types="node" />
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import {
  NalSplitter, nalType, AccessUnitAssembler, KeyframeGate, LatestQueue,
  type AccessUnit,
} from "../src/index";

// Numbers from fixtures/synthetic/README.md
const FRAMES = 90;
const IDRS = 3;

const clip = new Uint8Array(
  readFileSync(new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url)),
);

function mulberry32(seed: number) {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function splitAll(chunks: Uint8Array[]): Uint8Array[] {
  const s = new NalSplitter();
  const out: Uint8Array[] = [];
  for (const c of chunks) out.push(...s.push(c));
  out.push(...s.flush());
  return out;
}

function randomChunks(data: Uint8Array, seed: number, max = 1460): Uint8Array[] {
  const rnd = mulberry32(seed);
  const chunks: Uint8Array[] = [];
  for (let i = 0; i < data.length; ) {
    const n = 1 + Math.floor(rnd() * max);
    chunks.push(data.subarray(i, i + n));
    i += n;
  }
  return chunks;
}

const hex = (a: Uint8Array) => Array.from(a, (b) => b.toString(16).padStart(2, "0")).join("");
const bytes = (...n: number[]) => new Uint8Array(n);

describe("NalSplitter", () => {
  it("splits 3- and 4-byte start codes and strips them", () => {
    const nals = splitAll([bytes(0, 0, 0, 1, 0x67, 1, 2, 0, 0, 1, 0x68, 3, 0, 0, 0, 1, 0x65, 4)]);
    expect(nals.map(hex)).toEqual(["670102", "6803", "6504"]);
    expect(nals.map(nalType)).toEqual([7, 8, 5]);
  });

  it("handles a start code split across chunks at every position", () => {
    const whole = bytes(0, 0, 0, 1, 0x67, 1, 2, 0, 0, 0, 1, 0x68, 3);
    for (let cut = 1; cut < whole.length; cut++) {
      const nals = splitAll([whole.subarray(0, cut), whole.subarray(cut)]);
      expect(nals.map(hex)).toEqual(["670102", "6803"]);
    }
  });

  it("handles one byte per chunk", () => {
    const whole = bytes(0, 0, 1, 0x41, 9, 9, 0, 0, 1, 0x41, 8);
    const nals = splitAll(Array.from(whole, (b) => bytes(b)));
    expect(nals.map(hex)).toEqual(["410909", "4108"]);
  });

  it("holds the last NAL until the next start code or flush", () => {
    const s = new NalSplitter();
    expect(s.push(bytes(0, 0, 1, 0x65, 1, 2))).toEqual([]);
    expect(s.push(bytes(3, 4))).toEqual([]);
    expect(s.flush().map(hex)).toEqual(["6501020304"]);
    expect(s.flush()).toEqual([]);
  });

  it("ignores junk before the first start code", () => {
    expect(splitAll([bytes(7, 7, 0, 0, 1, 0x41, 1)]).map(hex)).toEqual(["4101"]);
  });

  it("gives identical NALs for one big chunk and random chunk sizes", () => {
    const reference = splitAll([clip]).map(hex);
    expect(reference.length).toBeGreaterThan(90);
    for (const seed of [1, 2, 3, 42]) {
      expect(splitAll(randomChunks(clip, seed)).map(hex)).toEqual(reference);
    }
  });
});

function assemble(nals: Uint8Array[]): AccessUnit[] {
  const a = new AccessUnitAssembler();
  const out: AccessUnit[] = [];
  for (const n of nals) out.push(...a.push(n));
  out.push(...a.flush());
  return out;
}

describe("AccessUnitAssembler", () => {
  it("starts a new unit at an AUD, and at SPS after a slice", () => {
    const aud = bytes(0x09, 0xf0);
    const sps = bytes(0x67, 1);
    const pps = bytes(0x68, 2);
    const idr = bytes(0x65, 0x88, 1);
    const p = bytes(0x41, 0x9a, 1);
    const aus = assemble([aud, sps, pps, idr, aud, p, sps, pps, idr]);
    expect(aus.map((a) => a.nals.length)).toEqual([4, 2, 3]);
    expect(aus.map((a) => a.keyframe)).toEqual([true, false, true]);
  });

  it("starts a new unit at a slice with first_mb_in_slice == 0 only", () => {
    const first = bytes(0x41, 0x80, 1);
    const later = bytes(0x41, 0x40, 1);
    const aus = assemble([first, later, first, later, later]);
    expect(aus.map((a) => a.nals.length)).toEqual([2, 3]);
  });

  it("builds data with 4-byte start codes", () => {
    const [au] = assemble([bytes(0x67, 1), bytes(0x65, 0x88)]);
    expect(hex(au!.data)).toBe("000000016701" + "00000001" + "6588");
  });
});

describe("clip golden", () => {
  const aus = assemble(splitAll(randomChunks(clip, 7)));

  it("has one access unit per frame", () => {
    expect(aus.length).toBe(FRAMES);
  });

  it("has one keyframe unit per IDR", () => {
    expect(aus.filter((a) => a.keyframe).length).toBe(IDRS);
  });

  it("is identical with whole-file and random chunking", () => {
    const whole = assemble(splitAll([clip]));
    expect(whole.map((a) => hex(a.data))).toEqual(aus.map((a) => hex(a.data)));
  });

  it("starts every access unit with a 4-byte start code", () => {
    for (const au of aus) expect(Array.from(au.data.subarray(0, 4))).toEqual([0, 0, 0, 1]);
  });

  it("gate: first output is a keyframe containing SPS and PPS", () => {
    const gate = new KeyframeGate();
    expect(gate.open).toBe(false);
    const out: AccessUnit[] = [];
    for (const au of aus) {
      const r = gate.push(au);
      if (r) out.push(r);
    }
    expect(gate.open).toBe(true);
    expect(out.length).toBe(FRAMES);
    expect(out[0]!.keyframe).toBe(true);
    const types = out[0]!.nals.map(nalType);
    expect(types).toContain(7);
    expect(types).toContain(8);
  });
});

describe("KeyframeGate", () => {
  function one(nal: Uint8Array): AccessUnit {
    const a = new AccessUnitAssembler();
    a.push(nal);
    return a.flush()[0]!;
  }
  const spsAu = one(bytes(0x67, 1));
  const ppsAu = one(bytes(0x68, 2));
  const idrAu = one(bytes(0x65, 0x88, 1));
  const pAu = one(bytes(0x41, 0x9a, 1));

  it("drops everything before SPS+PPS+keyframe", () => {
    const g = new KeyframeGate();
    expect(g.push(pAu)).toBeNull();
    expect(g.push(idrAu)).toBeNull();
    expect(g.open).toBe(false);
  });

  it("prepends earlier SPS/PPS to the first keyframe", () => {
    const g = new KeyframeGate();
    expect(g.push(spsAu)).toBeNull();
    expect(g.push(ppsAu)).toBeNull();
    expect(g.push(pAu)).toBeNull();
    const r = g.push(idrAu)!;
    expect(r.nals.map(nalType)).toEqual([7, 8, 5]);
    expect(r.keyframe).toBe(true);
    expect(hex(r.data)).toBe("000000016701" + "000000016802" + "00000001658801");
    expect(g.push(pAu)).toBe(pAu);
  });

  it("reset closes the gate again", () => {
    const g = new KeyframeGate();
    g.push(spsAu);
    g.push(ppsAu);
    g.push(idrAu);
    expect(g.open).toBe(true);
    g.reset();
    expect(g.open).toBe(false);
    expect(g.push(pAu)).toBeNull();
    expect(g.push(idrAu)).not.toBeNull();
  });
});

describe("LatestQueue", () => {
  it("keeps everything under the limit", () => {
    const q = new LatestQueue<number>(3);
    expect(q.push(1)).toBe(0);
    expect(q.push(2)).toBe(0);
    expect(q.push(3)).toBe(0);
    expect(q.size).toBe(3);
  });

  it("drops the oldest when full and reports the count", () => {
    const q = new LatestQueue<number>(2);
    q.push(1);
    q.push(2);
    expect(q.push(3)).toBe(1);
    expect(q.push(4)).toBe(1);
    expect(q.size).toBe(2);
    expect(q.shift()).toBe(3);
    expect(q.shift()).toBe(4);
    expect(q.shift()).toBeUndefined();
    expect(q.size).toBe(0);
  });
});
