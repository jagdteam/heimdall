import type { ViewModel } from "../view-model";

/** The vertical height gauge: a 0 to 200 cm rail with a "hover" tick at 80 cm and a drone glyph at the current height. */
export function HeightBar({ vm }: { vm: ViewModel }) {
  return (
    <section className="heightbar" aria-label="Height">
      <div className="label">HEIGHT</div>
      <div className="scale">200 cm</div>
      <div className="rail">
        <span className="tick" style={{ bottom: `${(80 / 200) * 100}%` }}>
          <span className="tick-label">hover</span>
        </span>
        <svg
          className="glyph"
          style={{ bottom: `${vm.heightPct * 100}%` }}
          viewBox="0 0 32 16"
          width="32"
          height="16"
          aria-hidden="true"
        >
          <circle cx="5" cy="5" r="4" />
          <circle cx="27" cy="5" r="4" />
          <rect x="9" y="6" width="14" height="6" rx="2" />
        </svg>
      </div>
      <div className="scale">0</div>
    </section>
  );
}
