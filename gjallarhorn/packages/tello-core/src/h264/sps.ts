import { nalType } from "./nal";

/** What an MP4 writer needs from a sequence parameter set: the codec string's parts and the picture size. */
export interface SpsInfo {
  profileIdc: number;
  /** The byte of constraint_set flags right after profile_idc. */
  constraintFlags: number;
  levelIdc: number;
  width: number;
  height: number;
}

/** Profiles whose SPS carries chroma format, bit depths and scaling lists (H.264 7.3.2.1.1). */
const HIGH_PROFILES = new Set([100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135]);

/** Reads bits MSB first from an RBSP, with the exp-Golomb codes the SPS uses. */
class BitReader {
  private bit = 0;

  /** Keep the bytes; reading starts at their first bit. */
  constructor(private readonly bytes: Uint8Array) {}

  /** Read n bits (n up to 32) as an unsigned number. Throws past the end, so a cut SPS is not misread. */
  u(n: number): number {
    let v = 0;
    for (let i = 0; i < n; i++) {
      const byte = this.bytes[this.bit >> 3];
      if (byte === undefined) throw new Error("SPS ended early");
      v = v * 2 + ((byte >> (7 - (this.bit & 7))) & 1);
      this.bit++;
    }
    return v;
  }

  /** Unsigned exp-Golomb: count leading zeros, then read that many bits more. */
  ue(): number {
    let zeros = 0;
    while (this.u(1) === 0) {
      if (++zeros > 31) throw new Error("SPS has a bad exp-Golomb code");
    }
    return 2 ** zeros - 1 + this.u(zeros);
  }

  /** Signed exp-Golomb, mapped from the unsigned code as 1, -1, 2, -2, ... */
  se(): number {
    const k = this.ue();
    return k % 2 === 1 ? (k + 1) / 2 : -(k / 2);
  }
}

/** Drop the emulation prevention bytes (the 03 in 00 00 03) to get the raw SPS bits. */
function toRbsp(nal: Uint8Array): Uint8Array {
  const out: number[] = [];
  let zeros = 0;
  for (let i = 1; i < nal.length; i++) {
    const b = nal[i]!;
    if (zeros >= 2 && b === 3) {
      zeros = 0;
      continue;
    }
    zeros = b === 0 ? zeros + 1 : 0;
    out.push(b);
  }
  return new Uint8Array(out);
}

/** Skip one scaling list; only its length matters here (H.264 7.3.2.1.1.1). */
function skipScalingList(r: BitReader, size: number): void {
  let last = 8;
  let next = 8;
  for (let j = 0; j < size; j++) {
    if (next !== 0) next = (last + r.se() + 256) % 256;
    last = next === 0 ? last : next;
  }
}

/** Read the high-profile fields; returns chroma_format_idc and whether the colour planes are separate. */
function readChroma(r: BitReader, profileIdc: number): { chroma: number; separate: boolean } {
  if (!HIGH_PROFILES.has(profileIdc)) return { chroma: 1, separate: false };
  const chroma = r.ue();
  const separate = chroma === 3 ? r.u(1) === 1 : false;
  r.ue(); // bit_depth_luma_minus8
  r.ue(); // bit_depth_chroma_minus8
  r.u(1); // qpprime_y_zero_transform_bypass_flag
  if (r.u(1) === 1) {
    const lists = chroma === 3 ? 12 : 8;
    for (let i = 0; i < lists; i++) if (r.u(1) === 1) skipScalingList(r, i < 6 ? 16 : 64);
  }
  return { chroma, separate };
}

/** Skip the frame number and picture order count fields, which only matter to a decoder. */
function skipPictureOrder(r: BitReader): void {
  r.ue(); // log2_max_frame_num_minus4
  const pocType = r.ue();
  if (pocType === 0) {
    r.ue(); // log2_max_pic_order_cnt_lsb_minus4
  } else if (pocType === 1) {
    r.u(1); // delta_pic_order_always_zero_flag
    r.se(); // offset_for_non_ref_pic
    r.se(); // offset_for_top_to_bottom_field
    const n = r.ue();
    for (let i = 0; i < n; i++) r.se();
  }
  r.ue(); // max_num_ref_frames
  r.u(1); // gaps_in_frame_num_value_allowed_flag
}

/** Parse an SPS NAL unit (without start code) for its profile, level and cropped picture size. */
export function parseSps(nal: Uint8Array): SpsInfo {
  if (nalType(nal) !== 7) throw new Error(`NAL type ${nalType(nal)} is not an SPS`);
  const r = new BitReader(toRbsp(nal));
  const profileIdc = r.u(8);
  const constraintFlags = r.u(8);
  const levelIdc = r.u(8);
  r.ue(); // seq_parameter_set_id
  const { chroma, separate } = readChroma(r, profileIdc);
  skipPictureOrder(r);
  const widthMbs = r.ue() + 1;
  const heightUnits = r.ue() + 1;
  const frameMbsOnly = r.u(1);
  if (frameMbsOnly === 0) r.u(1); // mb_adaptive_frame_field_flag
  r.u(1); // direct_8x8_inference_flag
  let crop = [0, 0, 0, 0];
  if (r.u(1) === 1) crop = [r.ue(), r.ue(), r.ue(), r.ue()];
  // Crop units from H.264 table 6-1: 4:2:0 halves both ways, 4:2:2 halves only the width.
  const plain = chroma === 0 || separate;
  const cropX = plain || chroma === 3 ? 1 : 2;
  const cropY = (plain || chroma !== 1 ? 1 : 2) * (2 - frameMbsOnly);
  return {
    profileIdc,
    constraintFlags,
    levelIdc,
    width: widthMbs * 16 - cropX * (crop[0]! + crop[1]!),
    height: (2 - frameMbsOnly) * heightUnits * 16 - cropY * (crop[2]! + crop[3]!),
  };
}

/** The codec string an MP4 track needs, e.g. "avc1.4d401f" for Main profile, level 3.1. */
export function avcCodecString(info: SpsInfo): string {
  /** One byte as two lowercase hex digits. */
  const hex = (n: number) => n.toString(16).padStart(2, "0");
  return `avc1.${hex(info.profileIdc)}${hex(info.constraintFlags)}${hex(info.levelIdc)}`;
}
