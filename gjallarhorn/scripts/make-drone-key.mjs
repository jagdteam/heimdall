// Makes the drone laptop's signing key pair for drone state messages (docs/data-schema.md, Keys).
// Writes keys/tello-01.pem (private, PKCS8, owner-only) and keys/tello-01.pub (public, SPKI) in the
// repo root, and refuses to overwrite either one. Run it once, on the drone laptop, from gjallarhorn/:
//   npm run make-drone-key
// Commit only the .pub file. The .pem is gitignored and never leaves this machine.
import { generateKeyPairSync } from "node:crypto";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const keysDir = join(repoRoot, "keys");
const privatePath = join(keysDir, "tello-01.pem");
const publicPath = join(keysDir, "tello-01.pub");

for (const path of [privatePath, publicPath]) {
  if (existsSync(path)) {
    console.error(`Refusing to overwrite ${path}. Move or delete it yourself if you really want a new key.`);
    process.exit(1);
  }
}

const { privateKey, publicKey } = generateKeyPairSync("ec", { namedCurve: "prime256v1" });
mkdirSync(keysDir, { recursive: true });
// flag "wx" fails if the file appeared since the check above; mode 0600 is ignored on Windows.
writeFileSync(privatePath, privateKey.export({ type: "pkcs8", format: "pem" }), { mode: 0o600, flag: "wx" });
writeFileSync(publicPath, publicKey.export({ type: "spki", format: "pem" }), { flag: "wx" });
console.log(`Wrote ${privatePath} (private, keep it here) and ${publicPath} (public, commit it).`);
