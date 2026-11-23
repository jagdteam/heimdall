export const TELLO_DEFAULTS = {
  /** Drone IP address on its own Wi-Fi network. */
  ip: "192.168.10.1",
  /** UDP port for text SDK commands and their replies. */
  commandPort: 8889,
  /** UDP port the drone sends state (key:val;) to, about 10 Hz. */
  statePort: 8890,
  /** UDP port the drone sends raw H.264 video to. */
  videoPort: 11111,
  /** Default wait for a command reply, in ms. */
  commandTimeoutMs: 7000,
  /** Wait for a reply to takeoff and land, in ms. */
  takeoffLandTimeoutMs: 20000,
  /** Minimum gap between two commands, in ms. */
  minCommandGapMs: 100,
  /** How often the rc (stick) command is sent, in ms. */
  rcIntervalMs: 50,
  /** Silence after which the drone lands by itself, in ms. */
  autoLandSilenceMs: 15000,
  /** Silence after which the link counts as degraded, in ms. */
  linkDegradedMs: 500,
  /** Silence after which the link counts as lost, in ms. */
  linkLostMs: 2000,
  /** Stick input older than this is treated as stale, in ms. */
  rcStaleInputMs: 250,
  /** Assist (Hold) sticks older than this are treated as stale, in ms. */
  rcAssistStaleMs: 500,
  /** How often a keepalive is sent when idle, in ms. */
  keepaliveMs: 5000,
  /** Motor-on time (state `time`) frozen this long during flight means the motors have stopped, in ms. */
  motorStopMs: 2500,
} as const;
