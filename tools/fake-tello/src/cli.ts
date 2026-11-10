import { startFakeTello } from "./fake-tello";

function flag(name: string): number | undefined {
  const i = process.argv.indexOf(name);
  if (i < 0) return undefined;
  const n = Number(process.argv[i + 1]);
  if (!Number.isInteger(n) || n < 0 || n > 65535) {
    console.error(`bad value for ${name}`);
    process.exit(1);
  }
  return n;
}

function strFlag(name: string): string | undefined {
  const i = process.argv.indexOf(name);
  if (i < 0) return undefined;
  const v = process.argv[i + 1];
  if (!v || v.startsWith("--")) {
    console.error(`missing value for ${name}`);
    process.exit(1);
  }
  return v;
}

const stateTargetPort = flag("--state-port") ?? 8890;
const videoFile = strFlag("--video");
const videoTargetPort = flag("--video-port") ?? 11111;
const fake = await startFakeTello({
  commandPort: flag("--port"),
  stateTargetPort,
  videoFile,
  videoTargetPort,
});
console.log(`fake-tello listening on 127.0.0.1:${fake.port}, state to port ${stateTargetPort}`);
if (videoFile) console.log(`video ${videoFile} to port ${videoTargetPort} after streamon`);

let seen = 0;
const log = setInterval(() => {
  while (seen < fake.received.length) {
    console.log(`${new Date().toISOString()} ${fake.received[seen]}`);
    seen++;
  }
}, 20);

process.on("SIGINT", () => {
  clearInterval(log);
  void fake.close().then(() => process.exit(0));
});
