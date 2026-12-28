import { test } from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { resolveStack, runWorkflow } from "../wf-run.mjs";
import { AGENTS_DIR, agentBody, sdkAgent, shExec, stackPermissions } from "../workflow-runner.mjs";

function agentsDir(...names) {
  const dir = mkdtempSync(join(tmpdir(), "wf-agents-"));
  for (const n of names) writeFileSync(join(dir, `${n}.md`), `---\nname: ${n}\n---\nbody of ${n}\n`);
  return dir;
}

const STACK = { rules_dir: ".claude/rules", adr_dir: "docs/adr", g1_task_reviewer: "flutter-architecture" };

test("runWorkflow: agents go through the SDK, G0 and rollback through exec, cost is the sum of the agents", async () => {
  const models = [];
  let g1 = 0;
  const queryFn = ({ options }) => (async function* () {
    models.push(options.model);
    const dev = options.outputFormat.schema.required.includes("files_changed");
    const out = dev ? { status: "done", summary: "s", files_changed: ["lib/a.dart"] } : ++g1 <= 2 ? { gate: "G1", verdict: "fail", findings: [{ id: "X", severity: "major", file: "lib/a.dart", rule_ref: `r${g1}`, message: "m" }] } : { gate: "G1", verdict: "pass", findings: [] };
    yield { type: "result", subtype: "success", is_error: false, structured_output: out, modelUsage: { m: { outputTokens: 5 } }, total_cost_usd: 0.5, num_turns: 1 };
  })();
  const cmds = [];
  const exec = async (cmd, o) => {
    cmds.push(o.label);
    if (o.label.startsWith("g0")) return { code: 0, stdout: JSON.stringify({ gate: "G0", verdict: "pass", findings: [], snapshot: "t", changed_files: ["lib/a.dart"] }), stderr: "" };
    return { code: 0, stdout: "restored 1 path(s) to cp0", stderr: "" };
  };
  const args = { project_path: "/r", run_dir: "/d", stack_name: "flutter", stack: STACK, checkpoint: "cp0", plan_path: "p", spec_path: "s", tasks: [{ id: "T1", complexity: "S" }] };
  const r = await runWorkflow({ name: "smart-implement", args, queryFn, exec, agentsDir: agentsDir("dev-implementer", "flutter-architecture") });
  assert.equal(r.result.status, "done");
  assert.equal(r.result.tasks[0].tier, "sonnet");
  assert.deepEqual(cmds.filter((c) => !c.startsWith("event:") && !c.startsWith("scope:")), ["g0:T1#1", "g0:T1#2", "rollback:T1", "g0:T1#3"]);
  assert.deepEqual(cmds.filter((c) => c.startsWith("event:")), ["event:dev:T1#1", "event:g1:T1#1", "event:dev:T1#2", "event:g1:T1#2", "event:T1", "event:dev:T1#3", "event:g1:T1#3"]);
  assert.deepEqual(r.calls.map((c) => c.label), ["dev:T1#1@haiku", "g1:T1#1", "dev:T1#2@haiku", "g1:T1#2", "dev:T1#3@sonnet", "g1:T1#3"]);
  assert.equal(r.cost_usd, 3);
  assert.equal(r.out_tokens, 30);
});

test("shExec: returns the exit code and output instead of throwing", async () => {
  const exec = shExec({ cwd: "/" });
  assert.deepEqual(await exec("echo hi; echo err >&2; exit 3"), { code: 3, stdout: "hi\n", stderr: "err\n" });
  assert.equal((await exec("pwd")).stdout, "/\n");
});

test("sdkAgent: agent bodies come from the agents Claude Code sees, not from this repo", () => {
  assert.equal(AGENTS_DIR, join(process.env.CLAUDE_HOME || join(homedir(), ".claude"), "agents"));
});

test("agentBody: a built-in agent has no file and appends nothing", () => {
  const dir = mkdtempSync(join(tmpdir(), "agents-"));
  assert.equal(agentBody("general-purpose", dir), undefined);
  writeFileSync(join(dir, "qa.md"), "---\nname: qa\n---\n\nBody.\n");
  assert.equal(agentBody("qa", dir), "Body.");
});

test("stackPermissions: pre-approves the stack's own commands and the flow scripts, and opens the cycle dirs", () => {
  const stack = {
    autofix: [["dart", "format", "{files}"]],
    codegen: { cmd: ["dart", "run", "build_runner", "build", "--delete-conflicting-outputs"] },
    analyze: { cmd: ["dart", "analyze", "--format=machine", "{files}"] },
    test: { cmd: ["flutter", "test", "{files}"] },
    sdk_prefix: ["fvm"],
  };
  const p = stackPermissions({ project_path: "/r", workflow_dir: "/w", spec_path: "/w/spec.md", plan_path: "/w/plan.md", lessons_path: "/h/p/lessons.md", stack }, []);
  assert.deepEqual(p.allowedTools, [
    "Bash(dart format:*)", "Bash(dart run build_runner:*)", "Bash(dart analyze:*)", "Bash(flutter test:*)",
    "Bash(fvm dart format:*)", "Bash(fvm dart run build_runner:*)", "Bash(fvm dart analyze:*)", "Bash(fvm flutter test:*)",
    "Bash(bash ~/.claude/smart-flow/bin/wf-checkpoint.sh:*)", "Bash(python3 ~/.claude/smart-flow/bin/adr-index.py:*)",
  ]);
  assert.deepEqual(p.additionalDirectories, ["/w", "/h/p"]);
  assert.deepEqual(stackPermissions({ project_path: "/r", stack: { test: { cmd: ["go", "test", "-race", "{pkgs}"] } } }, []).allowedTools.slice(0, 1), ["Bash(go test:*)"]);
});

test("stackPermissions: a user profile is pre-approved by its whole fixed argv", () => {
  const stack = { analyze: { cmd: ["npx", "--no-install", "eslint", "{files}"] }, test: { cmd: ["npm", "run", "test", "--silent"] } };
  const p = stackPermissions({ project_path: "/r", stack_origin: "user", stack }, []);
  assert.deepEqual(p.allowedTools.slice(0, 2), ["Bash(npx --no-install eslint:*)", "Bash(npm run test --silent:*)"]);
});

test("resolveStack: a user profile nobody validated stops the run, a native one passes through", () => {
  const home = mkdtempSync(join(tmpdir(), "wf-home-"));
  mkdirSync(join(home, "smart-flow.local", "stacks"), { recursive: true });
  const profile = fileURLToPath(new URL("../../tests/fixtures/node-ts.profile.json", import.meta.url));
  copyFileSync(profile, join(home, "smart-flow.local", "stacks", "node-ts.json"));
  const env = { ...process.env, CLAUDE_HOME: home, PYTHONDONTWRITEBYTECODE: "1" };
  assert.throws(() => resolveStack({ stack_name: "node-ts", stack: {} }, env), /nunca validado/);
  const args = resolveStack({ stack_name: "go", stack: { test: { cmd: ["go", "test"] } } }, env);
  assert.equal(args.stack_origin, "native");
  assert.deepEqual(args.stack.test.cmd, ["go", "test"]);
  assert.throws(() => resolveStack({ stack: {} }, env), /stack_name/);
});

test("runWorkflow: every agent session gets the stack permissions", async () => {
  const seen = [];
  const queryFn = ({ options }) => (async function* () {
    seen.push(options);
    yield { type: "result", subtype: "success", is_error: false, structured_output: { gate: "G1", verdict: "pass", findings: [], status: "done", summary: "s", files_changed: ["a.go"] }, modelUsage: {}, total_cost_usd: 0, num_turns: 1 };
  })();
  const exec = async (_cmd, o) => (o.label.startsWith("g0") ? { code: 0, stdout: JSON.stringify({ gate: "G0", verdict: "pass", findings: [] }), stderr: "" } : { code: 0, stdout: "", stderr: "" });
  const args = { project_path: "/r", workflow_dir: "/w", run_dir: "/w/runs/x", stack_name: "go", stack: { ...STACK, test: { cmd: ["go", "test", "{pkgs}"] } }, checkpoint: "cp0", plan_path: "/w/plan.md", spec_path: "/w/spec.md", tasks: [{ id: "T1", complexity: "S" }] };
  await runWorkflow({ name: "smart-implement", args, queryFn, exec, agentsDir: agentsDir("dev-implementer", "flutter-architecture") });
  assert.equal(seen.length, 2);
  for (const o of seen) {
    assert.ok(o.allowedTools.includes("Bash(go test:*)"), JSON.stringify(o.allowedTools));
    assert.deepEqual(o.additionalDirectories, ["/w"]);
  }
});

test("stackPermissions: wrappers from SMART_FLOW_CMD_WRAPPERS repeat every rule behind the wrapper", () => {
  const args = { project_path: "/r", stack: { test: { cmd: ["go", "test", "{pkgs}"] } } };
  const p = stackPermissions(args, ["rtk"]);
  assert.deepEqual(p.allowedTools.filter((t) => t.startsWith("Bash(rtk ")), [
    "Bash(rtk go test:*)", "Bash(rtk bash ~/.claude/smart-flow/bin/wf-checkpoint.sh:*)", "Bash(rtk python3 ~/.claude/smart-flow/bin/adr-index.py:*)",
  ]);
  const prev = process.env.SMART_FLOW_CMD_WRAPPERS;
  process.env.SMART_FLOW_CMD_WRAPPERS = " rtk  other ";
  try {
    assert.ok(stackPermissions(args).allowedTools.includes("Bash(other go test:*)"));
  } finally {
    if (prev === undefined) delete process.env.SMART_FLOW_CMD_WRAPPERS; else process.env.SMART_FLOW_CMD_WRAPPERS = prev;
  }
  assert.ok(!stackPermissions(args, []).allowedTools.some((t) => t.startsWith("Bash(rtk ")));
});

test("sdkAgent: haiku defaults to a model with auto mode, and the user's own choice wins", async () => {
  const seen = [];
  const queryFn = ({ options }) => (async function* () {
    seen.push(options.env.ANTHROPIC_DEFAULT_HAIKU_MODEL);
    yield { type: "result", subtype: "success", is_error: false, result: "ok" };
  })();
  const prev = process.env.ANTHROPIC_DEFAULT_HAIKU_MODEL;
  try {
    delete process.env.ANTHROPIC_DEFAULT_HAIKU_MODEL;
    await sdkAgent({ cwd: "/", queryFn }).agent("p", { model: "haiku" });
    process.env.ANTHROPIC_DEFAULT_HAIKU_MODEL = "mine";
    await sdkAgent({ cwd: "/", queryFn }).agent("p", { model: "haiku" });
  } finally {
    if (prev === undefined) delete process.env.ANTHROPIC_DEFAULT_HAIKU_MODEL; else process.env.ANTHROPIC_DEFAULT_HAIKU_MODEL = prev;
  }
  assert.deepEqual(seen, ["claude-haiku-5-5", "mine"]);
});

test("sdkAgent: a session that opens in another permission mode is stopped, not judged", async () => {
  let worked = 0;
  const session = (mode) => () => (async function* () {
    yield { type: "system", subtype: "init", model: "m", permissionMode: mode };
    worked++;
    yield { type: "result", subtype: "success", is_error: false, result: "ok" };
  })();
  const lines = [];
  const run = (mode) => sdkAgent({ cwd: "/", permissionMode: "auto", queryFn: session(mode), log: (l) => lines.push(l) }).agent("p", { label: "dev:T1" });
  assert.equal(await run("default"), null);
  assert.equal(worked, 0);
  assert.match(lines[0], /dev:T1 @m: a sessao abriu em default, nao em auto/);
  assert.equal(await run("auto"), "ok");
});

const STOP_ARGS = { project_path: "/r", run_dir: "/d", stack_name: "flutter", stack: STACK, checkpoint: "cp0", plan_path: "p", spec_path: "s", tasks: [{ id: "T1", complexity: "S" }, { id: "T2", complexity: "S" }] };

test("runWorkflow: a stop in the middle of an agent ends as stopped, with no gate and no diagnosis", async () => {
  const abortController = new AbortController();
  const queryFn = () => (async function* () {
    abortController.abort();
    throw new Error("Claude Code process aborted by user");
  })();
  const ran = [];
  const exec = async (_cmd, o) => { ran.push(o.label); return { code: 0, stdout: "", stderr: "" }; };
  const r = await runWorkflow({ name: "smart-implement", args: STOP_ARGS, queryFn, exec, abortController, agentsDir: agentsDir("dev-implementer") });
  assert.equal(r.result.status, "blocked");
  assert.equal(r.result.reason, "stopped");
  assert.deepEqual(r.result.tasks.map((t) => [t.id, t.status, t.reason ?? null]), [["T1", "blocked", "stopped"], ["T2", "pending", null]]);
  assert.ok(!ran.some((l) => l.startsWith("g0")), ran.join());
  assert.deepEqual(r.result.diagnosis, []);
});

test("runWorkflow: a stop in the middle of G0 is a stop, not a broken gate", async () => {
  const abortController = new AbortController();
  const labels = [];
  const queryFn = () => (async function* () {
    labels.push("agent");
    if (abortController.signal.aborted) throw new Error("Claude Code process aborted by user");
    yield { type: "result", subtype: "success", is_error: false, structured_output: { status: "done", summary: "s", files_changed: ["a.dart"] }, modelUsage: {}, total_cost_usd: 0, num_turns: 1 };
  })();
  const exec = async (_cmd, o) => {
    if (!o.label.startsWith("g0")) return { code: 0, stdout: "", stderr: "" };
    abortController.abort();
    return { code: 1, stdout: "", stderr: "The operation was aborted" };
  };
  const r = await runWorkflow({ name: "smart-implement", args: STOP_ARGS, queryFn, exec, abortController, agentsDir: agentsDir("dev-implementer") });
  assert.equal(r.result.reason, "stopped");
  assert.equal(r.result.tasks[0].reason, "stopped");
});

test("runWorkflow: without a stop, a gate that breaks keeps its own reason", async () => {
  const queryFn = () => (async function* () {
    yield { type: "result", subtype: "success", is_error: false, structured_output: { status: "done", summary: "s", files_changed: ["a.dart"] }, modelUsage: {}, total_cost_usd: 0, num_turns: 1 };
  })();
  const exec = async (_cmd, o) => (o.label.startsWith("g0") ? { code: 1, stdout: "", stderr: "boom" } : { code: 0, stdout: "", stderr: "" });
  const r = await runWorkflow({ name: "smart-implement", args: STOP_ARGS, queryFn, exec, agentsDir: agentsDir("dev-implementer") });
  assert.equal(r.result.reason, "g0_failed_to_run");
});
