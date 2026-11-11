import { readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { parseFlightLog, renderFlightReport } from "./flight-report";

/** Writes `<same name>.html` next to the .jsonl and returns its path. */
export function writeReportFor(jsonlPath: string): string {
  const events = parseFlightLog(readFileSync(jsonlPath, "utf8"));
  const html = renderFlightReport(events, `Flight report ${basename(jsonlPath, ".jsonl")}`);
  const out = jsonlPath.replace(/\.jsonl$/i, "") + ".html";
  writeFileSync(out, html, "utf8");
  return out;
}

/** The newest .jsonl in a directory (by modified time, then name), or null. */
export function newestLog(dir: string): string | null {
  let names: string[];
  try {
    names = readdirSync(dir).filter((n) => n.endsWith(".jsonl"));
  } catch {
    return null;
  }
  let best: { path: string; mtime: number } | null = null;
  for (const n of names) {
    const path = join(dir, n);
    const mtime = statSync(path).mtimeMs;
    if (!best || mtime > best.mtime || (mtime === best.mtime && path > best.path)) best = { path, mtime };
  }
  return best?.path ?? null;
}
