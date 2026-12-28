import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadWorkflow, execVia, STACK, pass, fail, meteredBudget } from './harness.mjs'

const implement = loadWorkflow('smart-implement')
const verify = loadWorkflow('smart-verify')
const baseArgs = tasks => ({ project_path: '/r', run_dir: '/d', stack_name: 'flutter', stack: STACK, checkpoint: 'cp0', plan_path: 'p', spec_path: 's', tasks })

function mockAgent(g1) {
  const calls = []
  const agent = async (_prompt, o) => {
    calls.push(o.label)
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    if (o.label.startsWith('g0')) return pass('G0')
    if (o.label.startsWith('g1')) return g1(o.label)
    if (o.label.startsWith('rollback')) return { ok: true, output: 'restored 1 path(s)' }
    if (o.label.startsWith('diagnose')) return { lens: 'x', hypothesis: 'h', confidence: 0.5, evidence: [], recommended_action: 'replan' }
    throw new Error(`unexpected agent ${o.label}`)
  }
  return { agent, calls }
}

test('tier0 follows complexity and a clean task passes on the first attempt', async () => {
  const { agent, calls } = mockAgent(() => pass('G1'))
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }, { id: 'T2', complexity: 'L' }]), agent })
  assert.equal(r.status, 'done')
  assert.deepEqual(r.tasks.map(t => t.tier), ['haiku', 'opus'])
  assert.equal(calls.filter(c => c.startsWith('dev')).length, 2)
})

test('two failures on a tier escalate with rollback and restart on the next tier', async () => {
  let n = 0
  const { agent, calls } = mockAgent(() => (++n <= 2 ? fail('G1', 'lib/a.dart', `rule${n}`) : pass('G1')))
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent })
  assert.equal(r.status, 'done')
  assert.equal(r.tasks[0].tier, 'sonnet')
  assert.equal(r.tasks[0].attempts, 3)
  assert.ok(calls.includes('rollback:T1'))
})

test('the same failure on two different tiers trips the circuit breaker and runs ToT diagnosis', async () => {
  const { agent, calls } = mockAgent(() => fail('G1', 'lib/a.dart', 'adr/0001'))
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'M' }, { id: 'T2', complexity: 'S' }]), agent })
  assert.equal(r.status, 'blocked')
  assert.equal(r.reason, 'same_failure_across_tiers')
  assert.equal(calls.filter(c => c.startsWith('diagnose')).length, 3)
  assert.equal(r.tasks[1].status, 'pending')
})

test('ladder exhausts at fable', async () => {
  let n = 0
  const { agent } = mockAgent(() => fail('G1', 'lib/a.dart', `r${n++}`))
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'L' }]), agent })
  assert.equal(r.reason, 'ladder_exhausted')
  assert.equal(r.tasks[0].tier, 'fable')
})

test('dev-declared blocker becomes a backtrack without escalation', async () => {
  const agent = async (_p, o) => (o.label.startsWith('dev') ? { status: 'blocked', summary: '', files_changed: [], blocked_reason: 'no endpoint' } : null)
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'M' }]), agent })
  assert.equal(r.status, 'backtrack')
  assert.equal(r.reason, 'no endpoint')
})

test('verify maps findings to the owning task, creates a task for orphans and re-verifies', async () => {
  let qa = 0
  const agent = async (_p, o) => {
    if (o.label.startsWith('g1')) return pass('G1')
    qa++
    return qa === 1
      ? { gate: 'G2', verdict: 'fail', criteria: [{ criterion: 'c1', status: 'FAIL', evidence: 'e' }], findings: [{ id: 'Q1', severity: 'major', file: 'lib/b.dart', message: 'm' }, { id: 'Q2', severity: 'major', file: 'lib/z.dart', message: 'm' }] }
      : { gate: 'G2', verdict: 'pass', criteria: [{ criterion: 'c1', status: 'PASS', evidence: 'test/a_test.dart' }], findings: [] }
  }
  let reentry
  const workflow = async (_name, a) => {
    reentry = a.tasks.map(t => t.id)
    return { status: 'done', checkpoint: 'cp2', tasks: a.tasks.map(t => ({ id: t.id, status: 'done' })), trace: [] }
  }
  const tasks = [{ id: 'T1', tier: 'haiku', files_changed: ['lib/a.dart'] }, { id: 'T2', tier: 'sonnet', files_changed: ['lib/b.dart'] }]
  const r = await verify({ args: { ...baseArgs(tasks), base_checkpoint: 'cp0', revision_start: '@/d/rev.tree' }, agent, workflow })
  assert.equal(r.status, 'verified')
  assert.deepEqual(reentry, ['T2', 'V1'])
  assert.equal(r.checkpoint, 'cp2')
  assert.equal(r.decision.revision_start, 'cp2')
})

test('trace entries carry blocking findings ≤300', async () => {
  const budget = meteredBudget()
  const cost = { dev: 100, g0: 10, g1: 1000 }
  const long = 'x'.repeat(500)
  let n = 0
  const agent = async (_p, o) => {
    const kind = o.label.split(':')[0]
    budget.spend(cost[kind] || 0)
    if (kind === 'dev') return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    if (kind === 'g0') return pass('G0')
    return ++n === 1
      ? { gate: 'G1', verdict: 'fail', findings: [
        { id: 'F1', severity: 'major', file: 'lib/a.dart', line: 7, rule_ref: 'adr/0001', message: long, fix_hint: 'h' },
        { id: 'F2', severity: 'minor', file: 'lib/a.dart', message: 'nit' },
      ] }
      : pass('G1')
  }
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'M' }]), agent, budget })
  assert.equal(r.status, 'done')
  const g1 = r.trace.filter(e => e.role === 'g1')
  assert.deepEqual(g1[0].findings, [{ id: 'F1', severity: 'major', file: 'lib/a.dart', line: 7, rule_ref: 'adr/0001', message: 'x'.repeat(300) }])
  assert.deepEqual(g1[0].blocking, ['G1:lib/a.dart:adr/0001'])
  assert.deepEqual(g1[1].findings, [])
  assert.ok(r.trace.every(e => Array.isArray(e.findings)))
  assert.deepEqual([...new Set(r.trace.map(e => e.tokens_out))].sort((a, b) => a - b), [10, 100, 1000])

  const vbudget = meteredBudget()
  const vagent = async (_p, o) => {
    vbudget.spend(o.label.startsWith('g2') ? 7 : 3)
    return o.label.startsWith('g1')
      ? pass('G1')
      : { gate: 'G2', verdict: 'fail', criteria: [{ criterion: 'c1', status: 'FAIL', evidence: 'e' }], findings: [{ id: 'Q1', severity: 'critical', file: 'lib/a.dart', message: long }] }
  }
  const v = await verify({ args: { ...baseArgs([{ id: 'T1', tier: 'haiku', files_changed: ['lib/a.dart'] }]), base_checkpoint: 'cp0' }, agent: vagent, budget: vbudget })
  assert.equal(v.reason, 'REENTRY_FAILED_TO_RUN')
  const g2 = v.trace.find(e => e.role === 'g2')
  assert.equal(g2.findings.length, 1)
  assert.equal(g2.findings[0].message.length, 300)
  assert.equal(g2.tokens_out, 7)
  assert.deepEqual(v.trace.filter(e => e.role.startsWith('g1')).map(e => e.findings), [[], []])
})

test('g1/escalate events carry --attempt and the g1 verdict', async () => {
  const prompts = {}
  const cmds = {}
  let n = 0
  const { agent: base } = mockAgent(() => (++n <= 2 ? fail('G1', 'lib/a.dart', `rule${n}`) : pass('G1')))
  const agent = (p, o) => { prompts[o.label] = p; return base(p, o) }
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: execVia(agent, cmds) })
  assert.equal(r.status, 'done')
  assert.match(cmds['event:g1:T1#1'], /--role 'g1' --task 'T1' --attempt '1' --tier 'haiku' --verdict 'fail' --count '1'$/)
  assert.match(cmds['event:g1:T1#2'], /--role 'g1' --task 'T1' --attempt '2' --tier 'haiku' --verdict 'fail' --count '1'$/)
  assert.match(cmds['event:g1:T1#3'], /--role 'g1' --task 'T1' --attempt '3' --tier 'sonnet' --verdict 'pass' --count '0'$/)
  assert.ok(!Object.values(prompts).some(p => p.includes('wf-event.py')), 'agents no longer log events')
  assert.match(cmds['rollback:T1'], /wf-checkpoint\.sh restore \/r cp0$/)
  assert.match(cmds['event:T1'], /--role escalate --task T1 --attempt 2 --tier sonnet /)
})

test('the dev start event registers the task checkpoint', async () => {
  const cmds = {}
  const agent = async (p, o) => {
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    if (o.label.startsWith('g0')) return pass('G0')
    return pass('G1')
  }
  await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: execVia(agent, cmds) })
  assert.match(cmds['event:dev:T1#1'], /--role 'dev' --task 'T1' --attempt '1' --tier 'haiku' --verdict 'start' --checkpoint 'cp0'$/)
})

test('dev without structured result: gates judge the diff and the task can still pass', async () => {
  const agent = async (_p, o) => {
    if (o.label.startsWith('dev')) throw new Error('subagent completed without calling StructuredOutput')
    if (o.label.startsWith('g0')) return { ...pass('G0'), changed_files: ['lib/a.dart'] }
    if (o.label.startsWith('g1')) return pass('G1')
    throw new Error(`unexpected ${o.label}`)
  }
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent })
  assert.equal(r.status, 'done')
  assert.deepEqual(r.tasks[0].files_changed, ['lib/a.dart'])
})

test('dev without structured result and no changes counts as a failed attempt and escalates', async () => {
  const calls = []
  const agent = async (_p, o) => {
    calls.push(o.label)
    if (o.label.startsWith('dev') && o.label.includes('@haiku')) throw new Error('no structured output')
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    if (o.label.startsWith('g0')) return { ...pass('G0'), changed_files: calls.some(c => c.includes('@sonnet')) ? ['lib/a.dart'] : [] }
    if (o.label.startsWith('g1')) return pass('G1')
    if (o.label.startsWith('rollback')) return { ok: true, output: 'restored 0 path(s)' }
    throw new Error(`unexpected ${o.label}`)
  }
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent })
  assert.equal(r.status, 'done')
  assert.equal(r.tasks[0].tier, 'sonnet')
})

test('G0 and rollback run as commands, never as agents; a gate that crashes blocks the task', async () => {
  const labels = []
  let n = 0
  const agent = async (_p, o) => {
    labels.push(o.label)
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    return ++n <= 2 ? fail('G1', 'lib/a.dart', `rule${n}`) : pass('G1')
  }
  const exec = async (cmd, o) => (o.label.startsWith('g0') ? { code: 0, stdout: `noise\n${JSON.stringify(pass('G0'))}\n`, stderr: '' } : { code: 0, stdout: 'restored 1 path(s) to cp0\n', stderr: '' })
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec })
  assert.equal(r.status, 'done')
  assert.ok(!labels.some(l => /^(g0|rollback)/.test(l)))
  assert.deepEqual(r.trace.filter(e => e.role === 'ops').map(e => e.verdict), ['ok'])

  const crash = async (cmd, o) => (o.label.startsWith('g0') ? { code: 2, stdout: '', stderr: 'Traceback' } : { code: 0, stdout: '', stderr: '' })
  const b = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: crash })
  assert.equal(b.reason, 'g0_failed_to_run')

  const norestore = async (cmd, o) => (o.label.startsWith('g0') ? { code: 0, stdout: JSON.stringify(pass('G0')), stderr: '' } : { code: 1, stdout: '', stderr: 'fatal: bad tree' })
  n = -10
  const c = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: norestore })
  assert.equal(c.reason, 'rollback_failed')
})

test('verify with skip_g2 never spawns the QA agent', async () => {
  const labels = []
  const agent = async (_p, o) => { labels.push(o.label); return { gate: 'G1', verdict: 'pass', findings: [] } }
  const r = await verify({ args: { ...baseArgs([{ id: 'T1', tier: 'sonnet', files_changed: ['lib/a.dart'] }]), base_checkpoint: 'cp0', skip_g2: true }, agent })
  assert.equal(r.status, 'unverified')
  assert.equal(r.reason, 'QA_SKIPPED')
  assert.ok(!labels.some(l => l.startsWith('g2')))
})

test('the next task checkpoint is the file gate_g0 wrote, not the snapshot it printed', async () => {
  const cmds = {}
  const agent = async (p, o) => {
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    if (o.label.startsWith('g0')) return { ...pass('G0'), snapshot: 'printed-sha' }
    return pass('G1')
  }
  const r = await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }, { id: 'T2', complexity: 'S' }]), agent, exec: execVia(agent, cmds) })
  assert.match(cmds['event:dev:T2#1'], /--checkpoint '@\/d\/checkpoints\/T1\.tree'$/)
  assert.equal(r.checkpoint, '@/d/checkpoints/T2.tree')
  assert.ok(!Object.values(cmds).join('\n').includes('printed-sha'))
})

test('verify G2 prompt uses stack.g2_runtime when present and the dart MCP text otherwise', async () => {
  const run = async stack => {
    let prompt = ''
    const agent = async (p, o) => {
      if (o.label.startsWith('g2')) { prompt = p; return { gate: 'G2', verdict: 'pass', criteria: [], findings: [] } }
      return pass('G1')
    }
    await verify({ args: { ...baseArgs([{ id: 'T1', tier: 'sonnet', files_changed: ['a.go'] }]), base_checkpoint: 'cp0', stack }, agent })
    return prompt
  }
  const withRuntime = await run({ ...STACK, g2_runtime: 'RUNTIME-GENERICO-GO' })
  assert.ok(withRuntime.includes('RUNTIME-GENERICO-GO'))
  assert.ok(!withRuntime.includes('dart MCP'))
  const without = await run(STACK)
  assert.ok(without.includes('dart MCP'))
})

test('G1 gets the diff files and matched ADRs precomputed; a failed lookup leaves it to the agent', async () => {
  const prompts = {}
  const agent = async (p, o) => {
    prompts[o.label] = p
    if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    return pass(o.label.startsWith('g0') ? 'G0' : 'G1')
  }
  const cmds = {}
  await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: execVia(agent, cmds) })
  assert.match(cmds['scope:T1#1'], /wf-checkpoint\.sh changed \/r cp0\) \|\| exit 1;.*adr-index\.py match \/r --dir docs\/adr; echo '--rules--'; .*adr-index\.py rules \/r --dir \.claude\/rules$/)
  assert.match(prompts['g1:T1#1'], /ADRs aceitos que casam com o diff \(já calculado, não rode o adr-index\): docs\/adr\/0001-a\.md\. Arquivos do diff: lib\/a\.dart\./)
  assert.match(prompts['g1:T1#1'], /Rules que se aplicam ao diff \(já calculado, leia estas\): \.claude\/rules\/bloc\.md\./)
  assert.ok(!prompts['g1:T1#1'].includes('adr-index.py match'))
  assert.match(prompts['dev:T1#1@haiku'], /Rules do projeto: \/r\/\.claude\/rules \(leia as que casam/)
  assert.match(prompts['dev:T1#1@haiku'], /ADRs relevantes: rode `python3 .*adr-index\.py match/)

  const broken = async (cmd, o) => (o.label.startsWith('scope') ? { code: 1, stdout: '', stderr: 'git' } : execVia(agent)(cmd, o))
  await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }]), agent, exec: broken })
  assert.match(prompts['g1:T1#1'], /ADRs relevantes: rode `python3 .*adr-index\.py match/)
})

test('G0 asks for the red proof, with the exemption reason quoted when the task has one', async () => {
  const { agent } = mockAgent(() => pass('G1'))
  const cmds = {}
  await implement({ args: baseArgs([{ id: 'T1', complexity: 'S' }, { id: 'T2', complexity: 'S', red_exempt: "move d'arquivo" }]), agent, exec: execVia(agent, cmds) })
  assert.match(cmds['g0:T1#1'], / --red$/)
  assert.ok(cmds['g0:T2#1'].endsWith(` --red --red-exempt 'move d'\\''arquivo'`), cmds['g0:T2#1'])
})

test('agents get only the lessons that apply, and the whole file when the filter fails', async () => {
  const run = async (stubs, tasks = [{ id: 'T1', complexity: 'S', affects: ['lib/**'], tests: ['test/a_test.dart'] }]) => {
    const prompts = {}
    const cmds = {}
    const agent = async (p, o) => {
      prompts[o.label] = p
      if (o.label.startsWith('dev')) return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
      return pass(o.label.startsWith('g0') ? 'G0' : 'G1')
    }
    await implement({ args: { ...baseArgs(tasks), lessons_path: '/l.md' }, agent, exec: execVia(agent, cmds, stubs) })
    return { dev: prompts['dev:T1#1@haiku'], cmd: cmds['lessons:T1'] }
  }
  const some = await run({})
  assert.ok(some.cmd.includes(`printf '%s\\n' 'lib/**' 'test/a_test.dart' | python3 ~/.claude/smart-flow/bin/adr-index.py lessons /l.md > /d/lessons/T1.md`), some.cmd)
  assert.match(some.dev, /\(constraints\): \/d\/lessons\/T1\.md/)
  assert.ok(!(await run({ lessons: () => '0\n' })).dev.includes('Lessons'))
  assert.match((await run({ lessons: () => null })).dev, /\(constraints\): \/l\.md/)

  const prompts = {}
  const cmds = {}
  const agent = async (p, o) => { prompts[o.label] = p; return o.label.startsWith('g2') ? { gate: 'G2', verdict: 'pass', criteria: [], findings: [] } : pass('G1') }
  await verify({ args: { ...baseArgs([{ id: 'T1', tier: 'sonnet', files_changed: ['lib/a.dart'] }]), base_checkpoint: 'cp0', lessons_path: '/l.md' }, agent, exec: execVia(agent, cmds) })
  assert.match(cmds['lessons:r1'], /'lib\/a\.dart' \| python3 .* lessons \/l\.md > \/d\/lessons\/verify-r1\.md/)
  assert.ok(Object.entries(prompts).filter(([l]) => l.startsWith('g1')).every(([, p]) => p.includes('lessons /d/lessons/verify-r1.md')))
})

test('trial: starts one tier below, and a failure there leaves the designated tier its full ladder', async () => {
  const devs = []
  let g1 = 0
  const agent = async (_p, o) => {
    if (o.label.startsWith('dev')) { devs.push(o.model); return { status: 'done', summary: 's', files_changed: ['lib/a.dart'] } }
    if (o.label.startsWith('g0')) return pass('G0')
    if (o.label.startsWith('rollback')) return { ok: true, output: 'restored 1 path(s)' }
    return ++g1 <= 5 ? fail('G1', 'lib/a.dart', g1 <= 4 ? 'same' : 'other') : pass('G1')
  }
  const task = { id: 'T1', complexity: 'M', risk: 'high', tier0: 'opus', tier: 'opus', trial: 'sonnet' }
  const r = await implement({ args: baseArgs([task]), agent })
  assert.equal(r.status, 'done')
  assert.deepEqual(devs, ['sonnet', 'sonnet', 'opus', 'opus', 'fable', 'fable'])
  assert.equal(r.tasks[0].trial, 'sonnet')
  assert.equal(r.tasks[0].tier0, 'opus')
})

test('trial: a blocked answer escalates instead of stopping the run; a crash hands back the designated tier', async () => {
  const devs = []
  const agent = async (_p, o) => {
    if (o.label.startsWith('dev')) {
      devs.push(o.model)
      return o.model === 'sonnet' ? { status: 'blocked', summary: 's', files_changed: [], blocked_reason: 'too hard' } : { status: 'done', summary: 's', files_changed: ['lib/a.dart'] }
    }
    if (o.label.startsWith('g0')) return pass('G0')
    if (o.label.startsWith('rollback')) return { ok: true, output: 'restored 0 path(s)' }
    return pass('G1')
  }
  const task = { id: 'T1', complexity: 'M', risk: 'high', tier0: 'opus', tier: 'opus', trial: 'sonnet' }
  const r = await implement({ args: baseArgs([task]), agent })
  assert.equal(r.status, 'done')
  assert.deepEqual(devs, ['sonnet', 'opus'])
  assert.equal(r.tasks[0].escalations.length, 1)

  const c = await implement({ args: baseArgs([task]), agent: async (p, o) => (o.label.startsWith('dev') ? null : agent(p, o)) })
  assert.equal(c.reason, 'agent_failed')
  assert.equal(c.tasks[0].tier, 'opus')
})

test('trial: work verify rejects goes back to the designated tier and stays marked', async () => {
  let qa = 0
  const agent = async (_p, o) => {
    if (o.label.startsWith('g1')) return pass('G1')
    const failed = ++qa === 1
    return { gate: 'G2', verdict: failed ? 'fail' : 'pass', criteria: [{ criterion: 'c1', status: failed ? 'FAIL' : 'PASS', evidence: 'e' }], findings: failed ? [{ id: 'Q1', severity: 'major', file: 'lib/a.dart', message: 'm' }] : [] }
  }
  let sent
  const workflow = async (_n, a) => {
    sent = a.tasks[0]
    return { status: 'done', checkpoint: 'cp2', tasks: a.tasks.map(t => ({ id: t.id, status: 'done', tier: t.tier })), trace: [] }
  }
  const task = { id: 'T1', tier0: 'opus', tier: 'sonnet', trial: 'sonnet', files_changed: ['lib/a.dart'] }
  const tasks = [task]
  const r = await verify({ args: { ...baseArgs(tasks), base_checkpoint: 'cp0', revision_start: '@/d/rev.tree' }, agent, workflow })
  assert.equal(r.status, 'verified')
  assert.equal(sent.trial, undefined)
  assert.equal(sent.tier, 'opus')
  assert.equal(r.tasks[0].trial, 'sonnet')

  // The skill copies the tasks into the args and may drop the field.
  qa = 0
  const { trial, ...unmarked } = task
  await verify({ args: { ...baseArgs([unmarked]), base_checkpoint: 'cp0', revision_start: '@/d/rev.tree' }, agent, workflow })
  assert.equal(sent.tier, 'opus')
})
