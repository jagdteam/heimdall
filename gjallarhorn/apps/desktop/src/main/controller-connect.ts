import { TelloSession, decodeReply, parseState } from "@gjallarhorn/tello-core";
import type { CommandResult, UdpTransport } from "@gjallarhorn/tello-core";
import { runAction } from "./controller-act";
import type { ControllerBase } from "./controller-base";
import { GROUND_SAMPLES, NO_STATE_HINT_PRETEND, NO_STATE_HINT_REAL } from "./controller-text";
import type { DroneEndpoint } from "./controller-types";
import { wrapTransport } from "./recording-transport";

/** The session's view of the kept transport: everything passes through, close() does nothing. */
function keepOpen(t: UdpTransport): UdpTransport {
  return {
    send: (port, data) => t.send(port, data),
    onMessage: (port, handler) => t.onMessage(port, handler),
    close: async () => {},
  };
}

/** Connect to the drone: build the transport and session if needed, then send "command" and watch for state. */
export async function doConnect(c: ControllerBase): Promise<CommandResult> {
  let session = c.session;
  if (!session) {
    const made = await createSession(c);
    if (!(made instanceof TelloSession)) return made; // creating the transport failed or we were closed
    session = made;
  }
  const ready = session; // a const, so the closure below keeps the narrowed type
  const r = await runAction(c, "command", () => ready.connect());
  if (r.ok) watchForState(c, ready);
  return r;
}

/** Build the transport (once), start the flight log, and create the session with its listeners. */
async function createSession(c: ControllerBase): Promise<TelloSession | CommandResult> {
  const endpoint = c.opts.endpoints[c.mode];
  const transport = await ensureTransport(c, endpoint);
  if (!("send" in transport)) return transport;
  startRecording(c, transport, endpoint);
  if ("onError" in transport && typeof transport.onError === "function") {
    const onError = transport.onError as (h: (e: Error) => void) => () => void;
    c.unsubs.push(onError.call(transport, (err) => c.transportError(err)));
  }
  c.zeroStates = 0;
  const session = new TelloSession(keepOpen(transport), {
    ...c.opts.session,
    commandPort: endpoint.commandPort,
    statePort: endpoint.statePort,
  });
  c.session = session;
  c.unsubs.push(...sessionListeners(c, session));
  return session;
}

/** Return the kept transport, creating it first if needed; a failure comes back as a result instead. */
async function ensureTransport(c: ControllerBase, endpoint: DroneEndpoint): Promise<UdpTransport | CommandResult> {
  if (c.transport) return c.transport;
  let created: UdpTransport;
  try {
    created = await c.opts.createTransport(endpoint);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    if ((err as { code?: string } | null)?.code === "EADDRINUSE") {
      c.hint = `Local port ${endpoint.localCommandPort} is busy (another Gjallarhorn, fake-tello or Tello app?). Close it and try again.`;
    }
    c.addLog(`Connection failed: ${message}`, "error");
    return { ok: false, reason: "send-failed", reply: message };
  }
  if (c.closed) {
    // the app closed while the socket was opening: do not keep it
    await created.close().catch(() => {});
    return { ok: false, reason: "cancelled" };
  }
  c.transport = c.opts.recorder ? wrapTransport(created, c.opts.recorder, endpoint.commandPort) : created;
  return c.transport;
}

/** Start the flight log for this session and copy every state packet into it. */
function startRecording(c: ControllerBase, transport: UdpTransport, endpoint: DroneEndpoint): void {
  const rec = c.opts.recorder;
  if (!rec) return;
  rec.start({
    mode: c.mode,
    droneIp: endpoint.droneIp,
    commandPort: endpoint.commandPort,
    statePort: endpoint.statePort,
    appVersion: c.opts.appVersion ?? "dev",
  });
  c.recording = true;
  c.lastHint = c.netHint ?? c.hint;
  c.lastAlert = c.alert;
  if (c.wifi.supported) c.recordWifi();
  c.unsubs.push(
    transport.onMessage(endpoint.statePort, (data) => {
      const { extra: _extra, ...fields } = parseState(data);
      rec.record({ type: "state", raw: decodeReply(data), ...fields });
    }),
  );
}

/** Subscribe to the session's events; returns the unsubscribe functions in the order they were made. */
function sessionListeners(c: ControllerBase, session: TelloSession): Array<() => void> {
  return [
    session.on("phase", () => {
      if (session.basePhase === "takingoff") c.motorsDown = false;
      c.noteTakeoff();
      c.noteAirborne();
      if (c.mayBeAirborne) c.zeroStates = 0;
      c.opts.recorder?.record({ type: "phase", phase: session.phase, basePhase: session.basePhase });
      c.emit();
    }),
    session.on("motorsStopped", ({ reason }) => {
      c.opts.recorder?.record({ type: "motors-stopped", reason });
      c.motorsDown = reason === "crash" || reason === "emergency";
      if (reason === "landed") {
        c.addLog("Landed: motors stopped");
      } else if (reason === "crash") {
        c.addLog("Drone is down: motors stopped during flight", "error");
        c.alert = "DRONE DOWN: motors stopped. Check the drone.";
      }
      // mayBeAirborne is left alone: h can be nonsense after a crash. It clears through the
      // normal fresh h == 0 rule or the pilot's ground confirmation.
      c.emit();
    }),
    session.on("link", (status) => {
      c.opts.recorder?.record({ type: "link", status });
      c.emit();
    }),
    session.on("state", (st) => {
      c.latest = st;
      const b = session.basePhase;
      if (b === "takingoff" || b === "flying" || b === "landing" || (st.h ?? 0) > 0) {
        c.mayBeAirborne = true;
        c.zeroStates = 0;
      } else if (st.h === 0 && ++c.zeroStates >= GROUND_SAMPLES) {
        c.mayBeAirborne = false;
      }
      if (c.hint === NO_STATE_HINT_REAL || c.hint === NO_STATE_HINT_PRETEND) c.hint = null;
      c.emit();
    }),
  ];
}

/** After connecting, show a hint if no state packet arrives in time (usually a firewall or wrong port). */
function watchForState(c: ControllerBase, session: TelloSession): void {
  c.clearStateTimer();
  c.stateTimer = setTimeout(() => {
    c.stateTimer = undefined;
    if (c.session !== session || c.latest !== null || c.netHint !== null) return;
    c.hint = c.mode === "real" ? NO_STATE_HINT_REAL : NO_STATE_HINT_PRETEND;
    c.emit();
  }, c.opts.noStateHintMs ?? 3000);
}
