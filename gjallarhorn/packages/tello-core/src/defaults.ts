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
  /**
   * Early takeoff release: no sooner than this many ms after takeoff was sent. Flight 2026-11-23 15:08: the
   * height peaked at 2.6 to 3.0 s and settled about 5 s after the send; the Tello's own ok came at 8.77 s.
   */
  takeoffEarlyMinMs: 4000,
  /** Early takeoff release: the latest tof must be at least this many cm (that flight settled at 72 to 76 cm, peak 102 cm). */
  takeoffEarlyMinTofCm: 50,
  /** Early takeoff release: the tof readings of this many last ms must stay within takeoffEarlySpanCm (that flight: settled from about 5 s). */
  takeoffEarlyWindowMs: 800,
  /** Early takeoff release: largest allowed spread of the tof readings in the window, in cm (that flight: 73 to 78 cm over 4.5 to 5.2 s, then 72 to 76 cm). */
  takeoffEarlySpanCm: 6,
  /** After a takeoff was released by state, how long to wait for the Tello's own reply, in ms from the send (that flight: ok at 8.77 s). */
  takeoffReplyWaitMs: 12000,
} as const;
