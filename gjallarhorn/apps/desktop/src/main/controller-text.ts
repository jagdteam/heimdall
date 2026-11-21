/** Limits, fixed messages and names the flight controller shares between its files. */

/** How many log lines the UI keeps. */
export const MAX_LOG = 8;
/** Longest wait for a landing to be confirmed when the link is lost (no state can tell us the height). */
export const LOST_LINK_WAIT_MS = 5000;
/** How many fresh h == 0 states in a row prove the drone is on the ground. */
export const GROUND_SAMPLES = 3;
/** Network error events closer together than this are recorded once. */
export const ERROR_EVENT_GAP_MS = 1000;
export const RESET_BUSY = "Reset in progress";
export const LAND_FIRST = "Land first: the drone may still be in the air";
/** The IP every stock Tello uses; anything else is flagged in the UI. */
export const STANDARD_IP = "192.168.10.1";
/** Default longest wait for a landing before closing the app. */
export const LAND_WAIT_MS = 25_000;
export const NO_STATE_HINT_REAL =
  "Connected, but no status messages from the drone. Check Windows Firewall allows Gjallarhorn on Public networks.";
export const NO_STATE_HINT_PRETEND = "Connected, but the pretend drone sends no status. Is fake-tello on the right ports?";
export const TIMEOUT_HINT =
  "No answer from the drone. Check: laptop on the TELLO Wi-Fi? Windows Firewall allowing Gjallarhorn on Public networks?";

export const LAND_WHILE_TAKEOFF_HINT =
  "Land requested: the drone will land as soon as its takeoff finishes. Hold Emergency to stop the motors now.";
/** Reply the session gives an emergency or land that the drone never answered but whose motors were seen to stop. */
export const CONFIRMED_BY_STATE = "confirmed by state";
export const TAKEOFF_LONG_HINT = "Takeoff is taking longer than usual. Hold Emergency if the drone is in trouble.";
/** Refusals that never reached the drone and say nothing about the landing itself. */
export const QUIET_LAND_REFUSALS = new Set(["land retry not yet allowed", "invalid phase: landing", "no land in flight"]);
export const NO_REPLY_HINT =
  "The drone is sending status but not answering commands. Turn the drone off and on, rejoin its Wi-Fi, then Connect.";

/** Pilot-facing names for the commands that appear in the log. */
export const COMMAND_NAMES: Record<string, string> = {
  command: "Connect",
  takeoff: "Take off",
  land: "Land",
  emergency: "Emergency stop",
};
