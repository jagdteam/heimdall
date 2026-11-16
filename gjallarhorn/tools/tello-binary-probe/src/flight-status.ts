// Flight status (id 0x56), payload >= 24 bytes. Offsets from the spec.
// Byte 17 flag order: the spec lists "flying, on-ground, em_open, hover, outage recording,
// battery low, battery critical, factory mode" without bit numbers; we read them as bit0..bit7 in
// that order. Raw bytes are always returned so this can be re-checked.

export interface FlightStatus {
  height_dm: number;
  north_speed: number;
  east_speed: number;
  vertical_speed: number;
  fly_time: number;
  flags: {
    imu: boolean;
    pressure: boolean;
    down_visual: boolean;
    power: boolean;
    battery: boolean;
    gravity: boolean;
    wind: boolean;
  };
  imu_calibration_state: number;
  battery_pct: number;
  fly_time_left: number;
  /** offset 15, int16: spec says "left or mV, unconfirmed" */
  battery_raw: number;
  state_flags: {
    flying: boolean;
    on_ground: boolean;
    em_open: boolean;
    hover: boolean;
    outage_recording: boolean;
    battery_low: boolean;
    battery_critical: boolean;
    factory_mode: boolean;
  };
  fly_mode: number;
  throw_timer: number;
  camera_state: number;
  electrical_machinery_state: number;
  /** offset 22, "front in/out/lsc": bit meanings not in spec, raw only */
  front_raw: number;
  error_bit: number;
  raw_hex: string;
}

/** True when bit n of byte b is set. */
const bit = (b: number, n: number) => ((b >> n) & 1) === 1;

/** Decode a flight status payload (at least 24 bytes) into named fields; undefined when it is too short. */
export function decodeFlightStatus(p: Uint8Array): FlightStatus | undefined {
  if (p.length < 24) return undefined;
  const dv = new DataView(p.buffer, p.byteOffset, p.byteLength);
  const f = p[10]!;
  const s = p[17]!;
  return {
    height_dm: dv.getInt16(0, true),
    north_speed: dv.getInt16(2, true),
    east_speed: dv.getInt16(4, true),
    vertical_speed: dv.getInt16(6, true),
    fly_time: dv.getInt16(8, true),
    flags: {
      imu: bit(f, 0),
      pressure: bit(f, 1),
      down_visual: bit(f, 2),
      power: bit(f, 3),
      battery: bit(f, 4),
      gravity: bit(f, 5),
      wind: bit(f, 7),
    },
    imu_calibration_state: p[11]!,
    battery_pct: p[12]!,
    fly_time_left: dv.getInt16(13, true),
    battery_raw: dv.getInt16(15, true),
    state_flags: {
      flying: bit(s, 0),
      on_ground: bit(s, 1),
      em_open: bit(s, 2),
      hover: bit(s, 3),
      outage_recording: bit(s, 4),
      battery_low: bit(s, 5),
      battery_critical: bit(s, 6),
      factory_mode: bit(s, 7),
    },
    fly_mode: p[18]!,
    throw_timer: p[19]!,
    camera_state: p[20]!,
    electrical_machinery_state: p[21]!,
    front_raw: p[22]!,
    error_bit: p[23]!,
    raw_hex: Buffer.from(p).toString("hex"),
  };
}
