import { startProbe } from "./probe";

/** Print how to use the tool and exit with code 2. */
function usage(): never {
  console.error("usage: cli [--ip <addr>] [--local-port <n>] [--drone-port <n>] [--no-sticks] [--log-ack-type 0x50|0x70] [--log <file>]");
  process.exit(2);
}

const args = process.argv.slice(2);
const opts: Parameters<typeof startProbe>[0] = {};
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  /** The value after the current flag; shows usage when it is missing. */
  const next = () => args[++i] ?? usage();
  if (a === "--ip") opts.droneIp = next();
  else if (a === "--local-port") opts.localPort = Number(next());
  else if (a === "--drone-port") opts.dronePort = Number(next());
  else if (a === "--no-sticks") opts.sticks = false;
  else if (a === "--log-ack-type") {
    const t = Number(next());
    if (t !== 0x50 && t !== 0x70) usage();
    opts.logAckType = t;
  } else if (a === "--log") opts.logFile = next();
  else usage();
}
if (opts.localPort !== undefined && !Number.isInteger(opts.localPort)) usage();

const tty = process.stdout.isTTY;
let lastPlain = 0;
const probe = await startProbe({
  ...opts,
  onView: (lines) => {
    if (tty) {
      process.stdout.write("\x1b[H\x1b[J" + lines.join("\n") + "\n");
    } else if (Date.now() - lastPlain >= 1000) {
      // not a terminal: print a block about once a second instead of redrawing
      lastPlain = Date.now();
      process.stdout.write("--- view ---\n" + lines.join("\n") + "\n");
    }
  },
});
console.log(`probe listening on local UDP port ${probe.localPort}; logging to ${probe.logFile}`);

let stopping = false;
/** Stop the probe once, print the summary of the run, and exit. */
const shutdown = async () => {
  if (stopping) return;
  stopping = true;
  const s = await probe.stop();
  console.log("\n=== summary ===");
  console.log("packets by id:", JSON.stringify(s.counts));
  console.log("log records:", JSON.stringify(s.recordCounts));
  console.log("unknown ids:", s.unknownIds.join(" ") || "-");
  console.log("bad packets:", s.badPackets);
  for (const [k, r] of Object.entries(s.mvoRange)) {
    console.log(`MVO ${k} range:`, Number.isFinite(r.min) ? `${r.min.toFixed(3)} .. ${r.max.toFixed(3)}` : "no data");
  }
  console.log("log file:", s.logFile);
  process.exit(0);
};
process.on("SIGINT", () => void shutdown());
process.on("SIGTERM", () => void shutdown());
