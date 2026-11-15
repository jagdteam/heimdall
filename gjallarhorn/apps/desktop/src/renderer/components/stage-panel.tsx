import type { Snapshot } from "../../main/controller";
import type { FlightReportState, ProbeState, WifiJoinState } from "../hooks/use-panel-state";
import type { ViewModel } from "../view-model";
import { WifiJoin } from "./wifi-join";

/** Battery, height and connection readouts. */
function Readouts({ vm }: { vm: ViewModel }) {
  return (
    <dl className="readouts">
      <div>
        <dt>Battery</dt>
        <dd>{vm.batteryText}</dd>
      </div>
      <div>
        <dt>Height</dt>
        <dd>{vm.heightText}</dd>
      </div>
      <div>
        <dt>Connection</dt>
        <dd>
          <span className={`dot link-${vm.linkText}`} />
          {vm.linkText}
        </dd>
      </div>
    </dl>
  );
}

/** The probe output: one line per command with its reply, or a single message. */
function ProbeOutput({ probeOut }: { probeOut: NonNullable<ProbeState["probeOut"]> }) {
  return (
    <ul className="probe">
      {typeof probeOut === "string" ? (
        <li>{probeOut}</li>
      ) : (
        probeOut.map((r) => (
          <li key={r.command}>
            <span className="time">{r.command}</span> {r.reply}
          </li>
        ))
      )}
    </ul>
  );
}

/** The "Open flight report" link, shown once a log exists, with any failure message. */
function ReportLink({ report }: { report: FlightReportState }) {
  return (
    <div className="report">
      <button className="link" onClick={report.openReport}>
        Open flight report
      </button>
      {report.reportMsg && <span className="muted"> {report.reportMsg}</span>}
    </div>
  );
}

/** What the stage panel needs besides the snapshot and view model. */
export interface StagePanelProps {
  snap: Snapshot;
  vm: ViewModel;
  /** The "waiting for the drone" line, or null. */
  waiting: { text: string; amber: boolean } | null;
  wifi: WifiJoinState;
  probeOut: ProbeState["probeOut"];
  report: FlightReportState;
}

/** The left panel: stage, readouts, Wi-Fi status and join, the log, probe output, report link, waiting line and hint. */
export function StagePanel({ snap, vm, waiting, wifi, probeOut, report }: StagePanelProps) {
  return (
    <section className="panel">
      <div className="label">STAGE</div>
      <div key={snap.phase} className={`stage flash tone-${vm.stageTone}`}>
        {vm.stageLabel}
      </div>
      <Readouts vm={vm} />
      <div className={`wifi tone-${vm.wifiTone}`}>{vm.wifiText}</div>
      {vm.showJoinWifi && <WifiJoin wifi={wifi} />}
      <div className="label">LOG</div>
      <ul className="log">
        {snap.log.map((entry, i) => (
          <li key={`${snap.log.length - i}:${entry.time}:${entry.text}`}>
            <span className="time">{entry.time}</span> {entry.text}
          </li>
        ))}
      </ul>
      {probeOut !== null && <ProbeOutput probeOut={probeOut} />}
      {(snap.logPath || report.hasLogs) && <ReportLink report={report} />}
      {waiting && <div className={waiting.amber ? "amber" : "waiting"}>{waiting.text}</div>}
      {snap.hint && <div className="amber">{snap.hint}</div>}
    </section>
  );
}
