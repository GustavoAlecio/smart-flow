// The fixture's .ts files are plain JS, so any Node runs them without a TypeScript toolchain.
import { readdirSync, readFileSync } from "node:fs";

const files = process.argv.slice(2);
const all = files.length ? files : readdirSync("src").filter((f) => f.endsWith(".test.ts")).map((f) => `src/${f}`);
for (const f of all) await import(`data:text/javascript,${encodeURIComponent(readFileSync(f, "utf8"))}`);
