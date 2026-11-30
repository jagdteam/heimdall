import { TelloSession, decodeReply, parseState } from "@gjallarhorn/tello-core";
import type { CommandResult, TelloState, UdpTransport } from "@gjallarhorn/tello-core";
import { ControllerHome } from "./controller-home";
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

/** The flight controller's connect step: the kept transport, the flight log, the session and its listeners. */
export class ControllerConnect extends ControllerHome {
  /** Connect to the drone: build the transport and session if needed, then send "command" and watch for state. */
  protected async doConnect(): Promise<CommandResult> {
    let session = this.session;
    if (!session) {
      const made = await this.createSession();
      if (!(made instanceof TelloSession)) return made; // creating the transport failed or we were closed
      session = made;
    }
    const ready = session; // a const, so the closure below keeps the narrowed type
    const r = await this.runAction("command", () => ready.connect());
    if (r.ok) this.watchForState(ready);
    return r;
  }

  /** Build the transport (once), start the flight log, and create the session with its listeners. */
  private async createSession(): Promise<TelloSession | CommandResult> {
    const endpoint = this.opts.endpoints[this.mode];
    const transport = await this.ensureTransport(endpoint);
    if (!("send" in transport)) return transport;
    this.startRecording(transport, endpoint);
    if ("onError" in transport && typeof transport.onError === "function") {
      const onError = transport.onError as (h: (e: Error) => void) => () => void;
      this.unsubs.push(onError.call(transport, (err) => this.transportError(err)));
    }
    this.zeroStates = 0;
    const session = new TelloSession(keepOpen(transport), {
      ...this.opts.session,
      commandPort: endpoint.commandPort,
      statePort: endpoint.statePort,
    });
    this.session = session;
    this.unsubs.push(...this.sessionListeners(session));
    return session;
  }

  /** Return the kept transport, creating it first if needed; a failure comes back as a result instead. */
  private async ensureTransport(endpoint: DroneEndpoint): Promise<UdpTransport | CommandResult> {
    if (this.transport) return this.transport;
    let created: UdpTransport;
    try {
      created = await this.opts.createTransport(endpoint);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if ((err as { code?: string } | null)?.code === "EADDRINUSE") {
        this.hint = `Local port ${endpoint.localCommandPort} is busy (another Gjallarhorn, fake-tello or Tello app?). Close it and try again.`;
      }
      this.addLog(`Connection failed: ${message}`, "error");
      return { ok: false, reason: "send-failed", reply: message };
    }
    if (this.closed) {
      // the app closed while the socket was opening: do not keep it
      await created.close().catch(() => {});
      return { ok: false, reason: "cancelled" };
    }
    this.transport = this.opts.recorder ? wrapTransport(created, this.opts.recorder, endpoint.commandPort) : created;
    return this.transport;
  }

  /** Start the flight log for this session and copy every state packet into it. */
  private startRecording(transport: UdpTransport, endpoint: DroneEndpoint): void {
    const rec = this.opts.recorder;
    if (!rec) return;
    rec.start({
      mode: this.mode,
      droneIp: endpoint.droneIp,
      commandPort: endpoint.commandPort,
      statePort: endpoint.statePort,
      appVersion: this.opts.appVersion ?? "dev",
    });
    this.recording = true;
    this.markCount = 0;
    this.lastHint = this.netHint ?? this.hint;
    this.lastAlert = this.alert;
    if (this.wifi.supported) this.recordWifi();
    this.unsubs.push(
      transport.onMessage(endpoint.statePort, (data) => {
        const { extra: _extra, ...fields } = parseState(data);
        rec.record({ type: "state", raw: decodeReply(data), ...fields });
      }),
    );
  }

  /** Subscribe to the session's events; returns the unsubscribe functions in the order they were made. */
  private sessionListeners(session: TelloSession): Array<() => void> {
    return [
      session.on("phase", () => {
        if (session.basePhase === "takingoff") this.motorsDown = false;
        if (session.basePhase !== "flying") this.holdOff("phase");
        this.noteTakeoff();
        this.noteAirborne();
        if (this.mayBeAirborne) this.zeroStates = 0;
        this.opts.recorder?.record({ type: "phase", phase: session.phase, basePhase: session.basePhase });
        this.emit();
      }),
      session.on("motorsStopped", ({ reason }) => {
        this.opts.recorder?.record({ type: "motors-stopped", reason });
        this.motorsDown = reason === "crash" || reason === "emergency";
        if (reason === "landed") {
          this.addLog("Landed: motors stopped");
        } else if (reason === "crash") {
          this.addLog("Drone is down: motors stopped during flight", "error");
          this.alert = "DRONE DOWN: motors stopped. Check the drone.";
        }
        // mayBeAirborne is left alone: h can be nonsense after a crash. It clears through the
        // normal fresh h == 0 rule or the pilot's ground confirmation.
        this.emit();
      }),
      session.on("link", (status) => {
        if (status === "lost") this.holdOff("link");
        this.opts.recorder?.record({ type: "link", status });
        this.emit();
      }),
      session.on("state", (st) => {
        this.latest = st;
        this.holdOnState(st.yaw);
        this.forwardState(st);
        const b = session.basePhase;
        if (b === "takingoff" || b === "flying" || b === "landing" || (st.h ?? 0) > 0) {
          this.mayBeAirborne = true;
          this.zeroStates = 0;
        } else if (st.h === 0 && ++this.zeroStates >= GROUND_SAMPLES) {
          this.mayBeAirborne = false;
        }
        if (this.hint === NO_STATE_HINT_REAL || this.hint === NO_STATE_HINT_PRETEND) this.hint = null;
        this.emit();
      }),
    ];
  }

  /** Hand a state packet to the optional onState listener; its failure is logged and never stops flying. */
  private forwardState(st: TelloState): void {
    try {
      this.opts.onState?.(st, this.mode);
    } catch (err) {
      console.error("onState listener failed", err instanceof Error ? err.message : String(err));
    }
  }

  /** After connecting, show a hint if no state packet arrives in time (usually a firewall or wrong port). */
  private watchForState(session: TelloSession): void {
    this.clearStateTimer();
    this.stateTimer = setTimeout(() => {
      this.stateTimer = undefined;
      if (this.session !== session || this.latest !== null || this.netHint !== null) return;
      this.hint = this.mode === "real" ? NO_STATE_HINT_REAL : NO_STATE_HINT_PRETEND;
      this.emit();
    }, this.opts.noStateHintMs ?? 3000);
  }
}
