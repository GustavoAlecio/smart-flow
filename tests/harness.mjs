import { loadWorkflow as load } from '../runner/workflow-runner.mjs'

// Tests stub G0 and rollback by label like any agent; this turns those stubs into what exec() returns.
// Verify's own scripts default to a clean tree with no cache and a passing static step; `stubs` overrides one by label prefix.
export const staticPass = { gate: 'G0', verdict: 'pass', findings: [], evidence: ['suite pass: .'] }
const SCRIPTS = {
  tree: () => 'tree1',
  'cache:read': () => null,
  'cache:write': () => '',
  contract: () => '{}',
  spec: () => '## Acceptance criteria\n- [ ] **C1.** primeiro\n- [ ] **C2.** segundo\n',
  static: () => staticPass,
  'launch-stop': () => '',
  lessons: () => '12\n',
  launch: () => ({ status: 'up', dtd_uri: 'ws://127.0.0.1:1/x', pid_file: '/d/g2.pid', log: '/d/g2.log' }),
}

export function execVia(agent, cmds = {}, stubs = {}) {
  return async (cmd, o) => {
    cmds[o.label] = cmd
    if (o.label.startsWith('event')) return { code: 0, stdout: '', stderr: '' }
    if (o.label.startsWith('scope')) return { code: 0, stdout: 'lib/a.dart\n--adr--\ndocs/adr/0001-a.md\n--rules--\n.claude/rules/bloc.md\n', stderr: '' }
    const key = Object.keys({ ...SCRIPTS, ...stubs }).sort((a, b) => b.length - a.length).find(k => o.label.startsWith(k))
    if (key) {
      const out = (stubs[key] || SCRIPTS[key])(o.label, cmd)
      if (out == null) return { code: 1, stdout: '', stderr: 'stub' }
      return { code: out.status === 'env_failed' ? 1 : 0, stdout: typeof out === 'string' ? out : JSON.stringify(out), stderr: '' }
    }
    const out = await agent(cmd, o)
    if (out == null) return { code: 1, stdout: '', stderr: 'stub' }
    if ('ok' in out) return { code: out.ok ? 0 : 1, stdout: out.output, stderr: '' }
    return { code: 0, stdout: JSON.stringify(out), stderr: '' }
  }
}

export function loadWorkflow(name) {
  const run = load(name)
  return ({ exec, ...rest }) => run({ ...rest, exec: exec || execVia(rest.agent) })
}

export const STACK = {
  rules_dir: '.claude/rules', adr_dir: 'docs/adr', g1_task_reviewer: 'flutter-architecture',
  g1_reviewers: ['flutter-architecture', 'dart-correctness'], g2_agent: 'qa-flutter', g2_device: 'macos',
}
export const pass = gate => ({ gate, verdict: 'pass', findings: [], snapshot: 'cpN' })
export function meteredBudget() {
  let spent = 0
  return { spend: n => { spent += n }, spent: () => spent, total: null, remaining: () => Infinity }
}
export const fail = (gate, file, rule) => ({ gate, verdict: 'fail', findings: [{ id: 'X', severity: 'major', file, rule_ref: rule, message: 'm' }] })
