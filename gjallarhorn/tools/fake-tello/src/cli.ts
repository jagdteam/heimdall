import { startFakeTello } from "./fake-tello";

/** Read a port number flag; exit with an error if it is not an integer from 0 to 65535. */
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

/** Read a text flag; exit with an error if its value is missing. */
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

const stateSendPort = flag("--state-port") ?? 8890;
const videoFile = strFlag("--video");
const videoSendPort = flag("--video-port") ?? 11111;
const fake = await startFakeTello({
  commandPort: flag("--port"),
  stateSendPort,
  videoFile,
  videoSendPort,
});
console.log(`fake-tello listening on 127.0.0.1:${fake.port}, state to port ${stateSendPort}`);
if (videoFile) console.log(`video ${videoFile} to port ${videoSendPort} after streamon`);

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
