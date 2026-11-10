import { writeReportFor } from "../src/main/flight-report-files";

const file = process.argv[2];
if (!file) {
  console.error("usage: npm run flight-report -w @gjallarhorn/desktop -- <file.jsonl>");
  process.exit(2);
}
try {
  console.log(writeReportFor(file));
} catch (err) {
  console.error(err instanceof Error ? err.message : String(err));
  process.exit(1);
}
