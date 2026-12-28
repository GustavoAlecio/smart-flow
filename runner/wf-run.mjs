// Runs a Smart Flow workflow (workflows/<name>.js) outside the Workflow tool: agents are Agent SDK sessions, G0 and
// rollback are plain commands. The skills start it in the background and read the result file when it exits.
//   node wf-run.mjs <name> --args-file F [--out F] [--permission-mode auto|acceptEdits|bypassPermissions|default]
// Without the flag the mode is SMART_FLOW_PERMISSION_MODE, else auto.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { createLog } from "./log.mjs";
import { loadWorkflow, sdkAgent, shExec, stackPermissions } from "./workflow-runner.mjs";

const MODES = new Set(["default", "acceptEdits", "bypassPermissions", "auto", "dontAsk"]);
const STOP_GRACE_MS = 15000;
const STACKS_PY = fileURLToPath(new URL("../bin/stacks.py", import.meta.url));

// The args carry the profile the skill wrote; a user one is replaced by the validated file, keeping only the run's
// right to turn autofix off.
export function resolveStack(args, env = process.env) {
  if (!args.stack) return args;
  if (!args.stack_name) throw new Error("args.stack sem stack_name");
  const run = args.run_dir ? join(args.run_dir, "stack.json") : "";
  const argv = [STACKS_PY, "show", args.stack_name, ...(run && existsSync(run) ? ["--profile", run] : [])];
  const { origin, profile } = JSON.parse(execFileSync("python3", argv, { env, encoding: "utf8" }));
  if (origin === "native") return { ...args, stack_origin: origin };
  const autofix = args.stack.autofix?.length === 0 ? [] : profile.autofix;
  return { ...args, stack_origin: origin, stack: { ...profile, ...(autofix ? { autofix } : {}) } };
}

// What a stop leaves behind depends on the step it hit: an agent comes back empty, a script comes back broken.
const STOP_REASONS = new Set(["agent_failed", "g0_failed_to_run", "g1_failed_to_run", "rollback_failed"]);

function markStopped(result) {
  if (result?.status !== "blocked" || !STOP_REASONS.has(result.reason)) return result;
  const tasks = result.tasks?.map((t) => (t.id === result.blocked_task ? { ...t, reason: "stopped" } : t));
  return { ...result, reason: "stopped", ...(tasks ? { tasks } : {}) };
}

export async function runWorkflow({ name, args, permissionMode = "auto", log = () => {}, queryFn, exec, agentsDir, abortController = new AbortController() }) {
  const sdk = sdkAgent({ cwd: args.project_path, permissionMode, abortController, queryFn, log, ...stackPermissions(args), ...(agentsDir ? { agentsDir } : {}) });
  const primitives = {
    agent: sdk.agent,
    exec: exec || shExec({ cwd: args.project_path, signal: abortController.signal, log }),
    budget: sdk.budget,
    log,
  };
  const run = (n, a) => loadWorkflow(n)({ ...primitives, args: a, workflow: run });
  const returned = await run(name, args);
  const result = abortController.signal.aborted ? markStopped(returned) : returned;
  return { result, calls: sdk.calls, cost_usd: sdk.cost(), out_tokens: sdk.budget.spent() };
}

async function main() {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { "args-file": { type: "string" }, out: { type: "string" }, "permission-mode": { type: "string", default: process.env.SMART_FLOW_PERMISSION_MODE || "auto" } },
  });
  const log = createLog(process.stderr);
  const [name] = positionals;
  const mode = values["permission-mode"];
  if (!name || !values["args-file"] || !MODES.has(mode)) {
    log("uso: wf-run <workflow> --args-file F [--out F] [--permission-mode auto|acceptEdits|bypassPermissions|default|dontAsk]");
    process.exit(2);
  }
  const args = resolveStack(JSON.parse(readFileSync(values["args-file"], "utf8")));
  const out = values.out || join(args.run_dir, "workflow-result.json");

  // A stop aborts the running agents; the workflow sees them come back empty and returns blocked/stopped.
  const abortController = new AbortController();
  const stop = (sig) => {
    log(`${sig}: parando os agentes`);
    abortController.abort();
    setTimeout(() => process.exit(130), STOP_GRACE_MS).unref();
  };
  process.on("SIGTERM", () => stop("SIGTERM"));
  process.on("SIGINT", () => stop("SIGINT"));

  const { result, calls, cost_usd, out_tokens } = await runWorkflow({ name, args, permissionMode: mode, log, abortController });
  writeFileSync(out, JSON.stringify(result, null, 2));
  writeFileSync(out.replace(/\.json$/, "") + ".calls.json", JSON.stringify({ cost_usd, out_tokens, calls }, null, 2));
  process.stdout.write(`${JSON.stringify({ workflow: name, status: result?.status ?? null, result: out, cost_usd: Number(cost_usd.toFixed(4)), out_tokens })}\n`);
}

if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
  main().catch((err) => {
    createLog(process.stderr)("workflow falhou", err);
    process.exit(1);
  });
}
