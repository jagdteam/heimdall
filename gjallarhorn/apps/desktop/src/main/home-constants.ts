/** Home mode tuning (HMDL-93), all in one place. Times in ms, sticks in rc units of 100, sizes in pixels. */

/** No Home axis goes past this (of 100), the same cap as Hold. */
export const MAX_NUDGE = 20;
/** The search turn's yaw (right), while turning. */
export const SEARCH_YAW = 20;
/** How long each search turn lasts: about 30 degrees at SEARCH_YAW (tune on the drone). */
export const TURN_MS = 1500;
/** How long the drone holds still after each turn to look for the blink (longer than SETTLE_MS, so a settled reading can arrive). */
export const LOOK_MS = 2500;
/** A beacon message must come from a frame at least this long after the turn stopped: the finder judges the last 1 s of video, plus video lag. */
export const SETTLE_MS = 1200;
/** Search turns before giving up: one full circle. */
export const MAX_STEPS = 12;
/** A beacon message older than this counts as no beacon. */
export const STALE_MS = 1000;
/** How many recent beacon readings Home takes the median of (one wild reading cannot swing it). */
export const SMOOTH_N = 7;
/** Yaw rc per pixel the beacon sits off the picture centre. */
export const K_YAW = 0.1;
/** The beacon counts as centred inside this many pixels of the picture centre (at 30 Home sat turning at yaw 4, which the Tello ignores; flight 2026-12-01 13:12). */
export const CENTRE_PX = 60;
/** The smallest yaw rc while centring: the Tello did not turn at 4 to 8 and turned slowly at 10 to 15 (flight 2026-12-01 13:12). */
export const CENTRE_MIN_YAW = 12;
/** How long the beacon must stay centred before the approach starts. */
export const CENTRED_MS = 300;
/** Forward rc during the approach. Not held to MAX_NUDGE: at 15 the Tello did not tilt and drifted backward while Home centred well (flight 2026-12-01 12:49); 50 is Johnny's call. */
export const APPROACH_FB = 50;
/** The board's size in px (the finder's ds) that means "home" when no Set home target was taken. Table check 2026-12-01: about 67 at 1 m, 28 to 31 at 2 m, so 60 lands a little over 1 m out. */
export const DEFAULT_LAND_DS = 60;
/** One approach hop: fly forward this long, then stop and check (the board size is only right while the drone is still). */
export const HOP_MS = 600;
/** A check needs at least this many settled readings before it decides. */
export const MIN_CHECK_READINGS = 3;
/** How long to hover after losing the beacon before looking again. */
export const LOST_HOVER_MS = 1000;
/** An approach longer than this gives up and hands back (so one LED alone cannot drive it into the board). */
export const APPROACH_MAX_MS = 15000;
/** Turn back to the takeoff heading before looking (B). Off until it has flown (Johnny, 2026-12-01: test look-first alone first). */
export const FACE_TAKEOFF_HEADING = false;
/** Facing the takeoff heading: close enough inside this many degrees. */
export const FACE_TOL_DEG = 8;
/** Yaw rc per degree off the takeoff heading while facing it. */
export const K_FACE = 0.5;
/** The smallest yaw rc while facing, so a small error still turns the Tello. */
export const FACE_MIN_YAW = 10;
/** Facing longer than this gives up and looks where it points (a half turn at the cap takes about 9 s). */
export const FACE_MAX_MS = 10000;
