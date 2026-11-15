import { LIGHTS, MAPPING } from "../app-constants";
import type { PadView } from "../hooks/use-gamepad-sticks";
import { StickCircle } from "./stick-circle";

/** Tells the pilot which controller is in use, or lets them pick one when several are connected. */
function PadPicker({ pad }: { pad: PadView }) {
  const { padList, padId, padIndex, choosePadByUser } = pad;
  if (padList.length === 0) {
    return (
      <div className="inputsource wrap">
        No controller found. Click this window, then press any button on the controller (some systems hide
        controllers until a button is pressed).
      </div>
    );
  }
  if (padList.length === 1) return <div className="inputsource">{`Controller: ${padId ?? padList[0]?.id}`}</div>;
  return (
    <label className="padpick">
      Controller:
      <select value={padIndex ?? ""} onChange={(e) => choosePadByUser(Number(e.target.value))}>
        {padIndex === null && <option value="">(none usable)</option>}
        {padList.map((p) => (
          <option key={p.index} value={p.index}>
            {`#${p.index} ${p.id}`}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Small lights for the pad buttons and bars for the two triggers. */
function PadLights({ pad }: { pad: PadView }) {
  const { lit, trig } = pad;
  return (
    <>
      <div className="lights" aria-label="Controller buttons">
        {LIGHTS.map(([name], i) => (
          <span key={name} className={`light${lit[i] ? " on" : ""}`}>
            {name}
          </span>
        ))}
      </div>
      <div className="triggers" aria-label="Triggers">
        {(
          [
            ["LT (down)", trig[0]],
            ["RT (up)", trig[1]],
          ] as const
        ).map(([name, v]) => (
          <label key={name} className="triggerbar">
            {name}
            <progress max={1} value={v} />
          </label>
        ))}
      </div>
    </>
  );
}

/** Both stick circles with their captions: the ring is the pilot's input, the dot is what is sent. */
function StickCircles({ pad }: { pad: PadView }) {
  const { shown, preview } = pad;
  return (
    <>
      <div className="sticks">
        <div>
          <StickCircle label="Left stick" x={shown.lr} y={shown.fb} rx={preview.lr} ry={preview.fb} />
          <div className="muted">left-right / fwd-back</div>
        </div>
        <div>
          <StickCircle label="Right stick" x={shown.yaw} y={0} rx={preview.yaw} ry={0} />
          <div className="muted">turn (up-down: triggers)</div>
        </div>
      </div>
      <div className="muted">Ring = your input, dot = sent to the drone (only while flying and armed)</div>
    </>
  );
}

/** The table of keyboard and Xbox controls. */
function MappingTable() {
  return (
    <table className="mapping">
      <thead>
        <tr>
          <th />
          <th>Keyboard</th>
          <th>Xbox</th>
        </tr>
      </thead>
      <tbody>
        {MAPPING.map(([a, k, x]) => (
          <tr key={a}>
            <td>{a}</td>
            <td>{k}</td>
            <td>{x}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The controls help panel: pad status, lights, triggers, sticks, speed limit slider and the mapping table. */
export function InputPanel(props: { pad: PadView; maxPct: number; changeSpeed: (n: number) => void }) {
  const { pad, maxPct, changeSpeed } = props;
  return (
    <div className="inputpanel">
      <div className="label">CONTROLS</div>
      <PadPicker pad={pad} />
      <PadLights pad={pad} />
      <div className={pad.armed ? "armed" : "amber"}>{pad.armed ? "Sticks armed" : "Release sticks to arm"}</div>
      <StickCircles pad={pad} />
      <label className="speed">
        Speed limit {maxPct}%
        <input
          type="range"
          min={10}
          max={100}
          step={10}
          value={maxPct}
          onChange={(e) => changeSpeed(Number(e.target.value))}
        />
      </label>
      <MappingTable />
    </div>
  );
}
