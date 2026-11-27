/** Hold mode tuning, all in one place. */

/** Left/right rc per pixel of drift. */
export const KP_LR = 0.1;
/** No left/right nudge while the drift is inside this many pixels. */
export const DEAD_PX = 8;
/** Forward/back rc per unit of ln(scale). */
export const KF_FB = 200;
/** No forward/back nudge while |ln(scale)| is under this (2 percent). */
export const DEAD_LN = Math.log(1.02);
/** No nudge axis goes past this (of 100). */
export const MAX_NUDGE = 20;
/** The picture slides this many pixels per degree of yaw increase (a right turn slides the scene left). */
export const PX_PER_YAW_DEG = -14.6;
/** A tracker message older than this counts as no camera, in ms. */
export const STALE_MS = 500;
/** No fresh tracker message for this long turns Hold off, in ms. */
export const OFF_AFTER_MS = 2000;
/** One message moves the hold point by at most this many pixels: the drift that already gives a full nudge (MAX_NUDGE / KP_LR). */
export const MAX_STEP_PX = MAX_NUDGE / KP_LR;
/** One message moves ln(scale) by at most this: the drift that already gives a full nudge (MAX_NUDGE / KF_FB). */
export const MAX_STEP_LN = MAX_NUDGE / KF_FB;
