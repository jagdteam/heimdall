import { nalType } from "./nal";

export interface AccessUnit {
  nals: Uint8Array[];
  /** Contains an IDR slice (NAL type 5). */
  keyframe: boolean;
  /** Annex-B with 4-byte start codes, ready for a decoder. */
  data: Uint8Array;
}

const START_CODE = [0, 0, 0, 1];

/** Join NAL units into one access unit, each preceded by a 4-byte start code. */
export function makeAccessUnit(nals: Uint8Array[]): AccessUnit {
  let size = 0;
  for (const n of nals) size += 4 + n.length;
  const data = new Uint8Array(size);
  let at = 0;
  for (const n of nals) {
    data.set(START_CODE, at);
    data.set(n, at + 4);
    at += 4 + n.length;
  }
  return { nals, keyframe: nals.some((n) => nalType(n) === 5), data };
}

/** Groups NAL units into access units (one per frame). */
export class AccessUnitAssembler {
  private current: Uint8Array[] = [];
  private hasSlice = false;

  /** Add a NAL unit; when it starts a new picture, return the finished access unit before it. */
  push(nal: Uint8Array): AccessUnit[] {
    const t = nalType(nal);
    const isSlice = t === 1 || t === 5;
    let startsNew = false;
    if (this.current.length > 0) {
      if (t === 9) startsNew = true;
      else if ((t === 6 || t === 7 || t === 8) && this.hasSlice) startsNew = true;
      else if (isSlice && this.hasSlice && ((nal[1] ?? 0) & 0x80) !== 0) startsNew = true;
    }
    const out: AccessUnit[] = [];
    if (startsNew) {
      out.push(makeAccessUnit(this.current));
      this.current = [];
      this.hasSlice = false;
    }
    this.current.push(nal);
    if (isSlice) this.hasSlice = true;
    return out;
  }

  /** Return what is left as a last access unit, or nothing. */
  flush(): AccessUnit[] {
    if (this.current.length === 0) return [];
    const au = makeAccessUnit(this.current);
    this.current = [];
    this.hasSlice = false;
    return [au];
  }
}
