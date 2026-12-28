import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

export function loadWorkflow(name, file = join(ROOT, "workflows", `${name}.js`)) {
  const src = readFileSync(file, "utf8").replace("export const meta", "const meta");
  const fn = new AsyncFunction("args", "budget", "agent", "parallel", "pipeline", "log", "phase", "workflow", "exec", src);
  return ({ args, agent, exec, workflow = async () => null, log = () => {}, budget = { spent: () => 0, total: null, remaining: () => Infinity } }) => {
    const parallel = (thunks) => Promise.all(thunks.map((t) => t().catch(() => null)));
    return fn(args, budget, agent, parallel, null, log, () => {}, workflow, exec);
  };
}

// exec() for the deterministic steps (G0, rollback): no model relays a script's output. Never throws: the workflow
// reads the exit code.
export function shExec({ cwd, signal, log = () => {} }) {
  return (cmd, o = {}) =>
    new Promise((resolve) => {
      const started = Date.now();
      execFile("/bin/bash", ["-c", cmd], { cwd: typeof cwd === "function" ? cwd() : cwd, maxBuffer: 64 << 20, signal }, (err, stdout, stderr) => {
        const code = err ? (typeof err.code === "number" ? err.code : 1) : 0;
        log(`${o.label || "exec"}: exit ${code} (${Date.now() - started}ms)`);
        resolve({ code, stdout: String(stdout), stderr: String(stderr || err?.message || "") });
      });
    });
}

// Pre-approves what the stack profile already runs deterministically (format, codegen, analyze, test) and the flow's
// own scripts, and lets agents read the cycle's spec, plan and lessons: without it an agent in acceptEdits mode, or
// one whose allowlist lacks them, cannot run the suite and its gate comes back inconclusive.
// A user profile is pre-approved by its whole fixed argv, which is what its validation proved; a native one by the
// command up to its first flag.
// SMART_FLOW_CMD_WRAPPERS names the wrappers a PreToolUse hook prepends (e.g. "rtk"): the permission check sees the
// rewritten command, so each rule is also granted behind every wrapper.
const FLOW_SCRIPTS = ["bash ~/.claude/smart-flow/bin/wf-checkpoint.sh", "python3 ~/.claude/smart-flow/bin/adr-index.py"];

export function stackPermissions(args, wrappers = (process.env.SMART_FLOW_CMD_WRAPPERS || "").split(/\s+/).filter(Boolean)) {
  const s = args.stack || {};
  const cmds = [...(s.autofix || []), s.codegen?.cmd, s.analyze?.cmd, s.test?.cmd].filter(Array.isArray);
  const heads = cmds.map((c) => {
    const user = args.stack_origin === "user";
    const i = c.findIndex((t) => t.startsWith("{") || (!user && t.startsWith("-")));
    return c.slice(0, Math.min(i < 0 ? c.length : i, user ? c.length : 3)).join(" ");
  });
  const prefix = (s.sdk_prefix || []).join(" ");
  const plain = [...heads, ...(prefix ? heads.filter((h) => /^(dart|flutter)\b/.test(h)).map((h) => `${prefix} ${h}`) : []), ...FLOW_SCRIPTS];
  const allowed = [...plain, ...wrappers.flatMap((w) => plain.map((c) => `${w} ${c}`))];
  const dirs = [args.workflow_dir, ...[args.spec_path, args.plan_path, args.lessons_path].filter(Boolean).map(dirname)];
  return {
    allowedTools: [...new Set(allowed.filter(Boolean))].map((c) => `Bash(${c}:*)`),
    additionalDirectories: [...new Set(dirs.filter((d) => d && d !== args.project_path))],
  };
}

// Built-in Claude Code agents have no file: their prompt is the claude_code preset itself.
const BUILTIN_AGENTS = new Set(["general-purpose"]);

export function agentBody(type, dir) {
  if (BUILTIN_AGENTS.has(type)) return undefined;
  return readFileSync(join(dir, `${type}.md`), "utf8").replace(/^---\n[\s\S]*?\n---\n/, "").trim();
}

// agent() for workflows outside the Workflow tool. Same contract the scripts rely on: null without throwing only
// for a stop or an API error; any other failure throws, so the workflow judges it as a missing result.
// The agents Claude Code sees: G1 reviewers come from other checkouts (e.g. claude-setup), not from this repo.
export const AGENTS_DIR = join(process.env.CLAUDE_HOME || join(homedir(), ".claude"), "agents");

// An SDK that maps `haiku` to Haiku 4.5 has no auto mode for it: the session silently opens in `default`, where every write
// waits for an approval nobody can give. The variable also covers the haiku subagents a session starts.
const MODEL_DEFAULTS = { ANTHROPIC_DEFAULT_HAIKU_MODEL: "claude-haiku-5-5" };

// When auto mode gives no verdict on a call, the call does not run and the SDK flags the finished turn with is_error and
// throws after it, even though the agent delivered its answer.
function deliveredUnchecked(result) {
  if (result?.subtype !== "success" || !result.is_error || result.api_error_status) return 0;
  return (result.permission_denials || []).filter((d) => d.auto_mode_unchecked).length;
}

export function sdkAgent({ cwd, agentsDir = AGENTS_DIR, modelMap = {}, roleModels = {}, permissionMode = "bypassPermissions", allowedTools = [], additionalDirectories = [], env = {}, abortController, queryFn, log = () => {} }) {
  let outTokens = 0;
  let cost = 0;
  const calls = [];

  async function agent(prompt, o = {}) {
    const append = o.agentType ? agentBody(o.agentType, agentsDir) : undefined;
    const options = {
      cwd: typeof cwd === "function" ? cwd() : cwd,
      model: roleModels[o.label?.split(":")[0]] || modelMap[o.model] || o.model,
      permissionMode,
      allowDangerouslySkipPermissions: permissionMode === "bypassPermissions",
      settingSources: ["user", "project"],
      systemPrompt: { type: "preset", preset: "claude_code", ...(append ? { append } : {}) },
      env: { ...MODEL_DEFAULTS, ...process.env, ...env },
      ...(allowedTools.length ? { allowedTools } : {}),
      ...(additionalDirectories.length ? { additionalDirectories } : {}),
      ...(o.schema ? { outputFormat: { type: "json_schema", schema: o.schema } } : {}),
      ...(o.effort ? { effort: o.effort } : {}),
      ...(abortController ? { abortController } : {}),
    };
    const started = Date.now();
    const run = queryFn || (await import("@anthropic-ai/claude-agent-sdk")).query;
    let result = null;
    try {
      for await (const m of run({ prompt, options })) {
        if (m.type === "system" && m.subtype === "init" && m.permissionMode && m.permissionMode !== permissionMode) {
          log(`${o.label || "agent"} @${m.model}: a sessao abriu em ${m.permissionMode}, nao em ${permissionMode}; parada para nao contar a falta de permissao como falha do modelo (veja --permission-mode)`);
          break;
        }
        if (m.type === "result") result = m;
      }
    } catch (e) {
      if (abortController?.signal.aborted) return null;
      if (!deliveredUnchecked(result)) throw e;
    }
    const unchecked = deliveredUnchecked(result);
    if (unchecked) log(`${o.label || "agent"} @${options.model}: ${unchecked} chamada(s) nao rodaram, sem veredito do modo auto`);
    const usage = Object.values(result?.modelUsage || {});
    const out = usage.reduce((n, u) => n + (u.outputTokens || 0), 0);
    outTokens += out;
    cost += result?.total_cost_usd || 0;
    calls.push({ label: o.label, model: options.model, models: Object.keys(result?.modelUsage || {}), session: result?.session_id, subtype: result?.subtype ?? null, out_tokens: out, cost_usd: result?.total_cost_usd || 0, turns: result?.num_turns ?? 0, ms: Date.now() - started });
    log(`${o.label || "agent"} @${options.model}: ${result?.subtype ?? "sem resultado"} (${out} tokens de saida)`);

    if (!result || result.terminal_reason === "api_error" || result.terminal_reason === "model_error" || String(result.terminal_reason || "").startsWith("aborted")) return null;
    if (result.subtype !== "success" || (result.is_error && !unchecked)) throw new Error(`${o.label || "agent"}: ${result.subtype} ${result.terminal_reason || ""}`.trim());
    if (!o.schema) return result.result;
    if (result.structured_output == null) throw new Error(`${o.label || "agent"}: sem structured_output`);
    return result.structured_output;
  }

  return {
    agent,
    calls,
    budget: { spent: () => outTokens, total: null, remaining: () => Infinity },
    cost: () => cost,
  };
}
