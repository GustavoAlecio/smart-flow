import { readFileSync } from "node:fs";

const bad = process.argv.slice(2).filter((f) => /^\s*debugger\b/m.test(readFileSync(f, "utf8")));
for (const f of bad) console.error(`${f}: debugger statement`);
process.exit(bad.length ? 1 : 0);
