/** One round stick display: the ring is the pilot's raw input (rx, ry), the knob is what is sent to the drone (x, y). */
export function StickCircle({ label, x, y, rx, ry }: { label: string; x: number; y: number; rx: number; ry: number }) {
  return (
    <svg className="stickcircle" viewBox="-110 -110 220 220" width="84" height="84" role="img" aria-label={label}>
      <circle cx="0" cy="0" r="100" className="ring" />
      <line x1="-100" y1="0" x2="100" y2="0" className="cross" />
      <line x1="0" y1="-100" x2="0" y2="100" className="cross" />
      <circle cx={rx} cy={-ry} r="14" className="inputdot" />
      <circle cx={x} cy={-y} r="10" className="knob" />
    </svg>
  );
}
