import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadWorkflow, execVia, STACK, pass, staticPass } from './harness.mjs'

const verify = loadWorkflow('smart-verify')
const tasks = [{ id: 'T1', title: 't1', tier: 'sonnet', files_changed: ['lib/a.dart'], tests: ['test/a_test.dart'] }]
const args = extra => ({ project_path: '/r', run_dir: '/d', workflow_dir: '/w', stack_name: 'flutter', stack: STACK, checkpoint: 'cp0', base_checkpoint: 'cp0', revision_start: '@/d/rev.tree', plan_path: 'p', spec_path: 's', tasks, ...extra })
const ok = (criterion = 'c1') => ({ criterion, status: 'PASS', evidence: 'test/a_test.dart passou' })
const g2 = (verdict, criteria, findings = []) => ({ gate: 'G2', verdict, criteria, findings, evidence: ['observado no app'] })
const major = file => ({ id: 'F', severity: 'major', file, rule_ref: 'r', message: 'm' })

async function run({ g1 = () => pass('G1'), qa = () => g2('pass', [ok()]), extra = {}, stubs = {}, workflow }) {
  const calls = []
  const prompts = {}
  const cmds = {}
  const agent = async (p, o) => {
    calls.push(o.label)
    prompts[o.label] = p
    if (o.label.startsWith('g1')) return g1(o.label)
    if (o.label.startsWith('g2-resolve')) return { cwd: '/r/app', flutter: 'fvm flutter', run_args: ['-d', 'dev1', '--flavor', 'dev'] }
    return qa(o.label)
  }
  const r = await verify({ args: args(extra), agent, workflow, exec: execVia(agent, cmds, stubs) })
  return { r, calls, prompts, cmds }
}

test('step 1-2: the static step runs without rewriting the tree, on the whole cycle, with the suite and every mapped test', async () => {
  const { cmds } = await run({})
  assert.match(cmds['static:r1'], /gate_g0\.py --repo \/r --stack flutter --checkpoint cp0 --tests "test\/a_test\.dart" .*--no-fix --suite$/)
})

test('step 1-2: a static failure reenters before any agent gate runs, and the next round starts again at step 1', async () => {
  let n = 0
  const workflow = async (name, a) => ({ status: 'done', checkpoint: 'cp1', tasks: a.tasks.map(t => ({ id: t.id, status: 'done' })), trace: [] })
  const { r, calls, cmds } = await run({
    stubs: { static: l => (l === 'static:r1' ? { gate: 'G0', verdict: 'fail', findings: [major('lib/a.dart')], evidence: [] } : staticPass), tree: () => `tree${++n}` },
    workflow,
  })
  assert.equal(r.status, 'verified')
  assert.ok(!calls.some(c => c.endsWith(':r1')), JSON.stringify(calls))
  assert.ok('static:r2' in cmds)
  assert.ok(calls.includes('g1:flutter-architecture:r2'))
})

test('step 3: a G1 failure skips the runtime of that round, and G2 reads as pending, not as not run', async () => {
  const { r, calls } = await run({ g1: () => ({ gate: 'G1', verdict: 'fail', findings: [major('lib/a.dart')] }), extra: { max_rounds: 0 } })
  assert.ok(!calls.some(c => c.startsWith('g2')))
  assert.equal(r.status, 'blocked')
  assert.equal(r.reason, 'VERIFY_ROUNDS_EXHAUSTED')
  assert.ok(r.decision.reasons.includes('G2_PENDING'))
  assert.ok(!r.decision.reasons.includes('G2_NOT_RUN'))
})

test('step 3: after a reentry the reviewers see only the delta since the tree they judged', async () => {
  let n = 0
  let g1Round = 0
  const workflow = async (name, a) => ({ status: 'done', checkpoint: 'cp1', tasks: a.tasks.map(t => ({ id: t.id, status: 'done' })), trace: [] })
  const { prompts, cmds } = await run({
    g1: l => (l.endsWith(':r1') && ++g1Round === 1 ? { gate: 'G1', verdict: 'fail', findings: [major('lib/a.dart')] } : pass('G1')),
    stubs: { tree: () => `tree${++n}` },
    workflow,
  })
  assert.match(cmds['scope:r1'], /changed \/r cp0\)/)
  assert.match(cmds['scope:r2'], /changed \/r tree1\)/)
  assert.match(prompts['g1:flutter-architecture:r2'], /SÓ o que mudou desde a última revisão do G1 .*diff \/r tree1`/)
})

test('step 3: G1 judges against the plan contract and justified deviations reach the decision', async () => {
  const contract = { map: { summary: 'loja com push', nodes: [{ id: 'n1', label: 'Ponte com o navegador' }] }, decisions: ['usar o plugin oficial'] }
  const dev = { decision: 'n1', what: 'interop direto', justified: true, justification: 'plugin quebra sob a CSP' }
  const { r, prompts } = await run({
    g1: l => ({ ...pass('G1'), deviations: l.includes('architecture') ? [dev, { decision: 'n2', what: 'x', justified: false }] : [] }),
    stubs: { contract: () => contract },
  })
  assert.match(prompts['g1:flutter-architecture:r1'], /Contrato de arquitetura \(aprovado no gate do plano.*"Ponte com o navegador"/s)
  assert.deepEqual(r.decision.deviations, [dev])
})

test('cache: a second verify on the same tree reruns only what did not pass', async () => {
  const cache = {
    tree: 'tree1',
    g1: { 'flutter-architecture': { verdict: 'pass', deviations: [] } },
    criteria: { c1: { status: 'PASS', evidence: 'test/a_test.dart passou' } },
  }
  let written = null
  const { r, calls, prompts } = await run({
    qa: () => g2('pass', [ok('c2')]),
    stubs: { 'cache:read': () => cache, 'cache:write': (_l, cmd) => { written = JSON.parse(cmd.split('\n')[1]); return '' } },
  })
  assert.deepEqual(calls.filter(c => c.startsWith('g1')), ['g1:dart-correctness:r1'])
  assert.match(prompts['g2:r1'], /Já aprovados nesta mesma árvore .*"c1"/)
  assert.equal(r.status, 'verified')
  assert.deepEqual(r.decision.criteria, { total: 2, passed: 2, failed: 0, partial: 0, untestable: 0 })
  assert.deepEqual(Object.keys(written.criteria).sort(), ['c1', 'c2'])
  assert.deepEqual(Object.keys(written.g1).sort(), ['dart-correctness', 'flutter-architecture'])
})

test('cache: a different tree discards cached verdicts', async () => {
  const cache = { tree: 'old', g1: { 'flutter-architecture': { verdict: 'pass' } }, criteria: { c1: { status: 'PASS', evidence: 'e' } } }
  const { calls, prompts } = await run({ stubs: { 'cache:read': () => cache } })
  assert.equal(calls.filter(c => c.startsWith('g1')).length, 2)
  assert.doesNotMatch(prompts['g2:r1'], /Já aprovados/)
})

const targets = [{ app: 'app', platform: 'ios', device: 'dev1' }, { app: 'app', platform: 'android', device: 'dev2' }]
const launchStack = { ...STACK, g2_launch: true, g2_targets: targets }

test('step 4: the launch command is resolved once per target, the script starts the app, and G2 only connects', async () => {
  let written = null
  const { calls, cmds, prompts } = await run({
    extra: { stack: launchStack },
    stubs: { 'cache:write': (_l, cmd) => { written = JSON.parse(cmd.split('\n')[1]); return '' } },
  })
  assert.deepEqual(calls.filter(c => c.startsWith('g2-resolve')), ['g2-resolve:app|ios|dev1:r1', 'g2-resolve:app|android|dev2:r1'])
  assert.match(cmds['launch:app|ios|dev1:r1#1'], /g2-launch\.sh start '\/r\/app' '\/d\/g2-app_ios_dev1\.pid' '\/d\/g2-app_ios_dev1\.log' 900 'fvm flutter' '-d' 'dev1' '--flavor' 'dev'$/)
  assert.match(prompts['g2:r1'], /NÃO rode `flutter run`.*DTD ws:\/\/127\.0\.0\.1:1\/x/s)
  assert.ok('launch-stop:app|ios|dev1:r1' in cmds)
  assert.deepEqual(written.launch['app|ios|dev1'], { cwd: '/r/app', flutter: 'fvm flutter', run_args: ['-d', 'dev1', '--flavor', 'dev'] })
})

test('step 4: an environment failure retries only that target, and its criteria become UNTESTABLE instead of a code failure', async () => {
  const cmd = { cwd: '/r/app', flutter: 'flutter', run_args: ['-d', 'dev1'] }
  const cache = { tree: 'tree1', g1: {}, criteria: {}, launch: { 'app|ios|dev1': cmd, 'app|android|dev2': cmd } }
  const { r, calls, cmds, prompts } = await run({
    extra: { stack: launchStack },
    stubs: {
      'cache:read': () => cache,
      launch: l => (l.startsWith('launch:app|ios') ? { status: 'env_failed', log: '/d/ios.log', log_tail: 'signing' } : { status: 'up', dtd_uri: 'ws://a', pid_file: '/d/a.pid' }),
    },
  })
  assert.deepEqual(Object.keys(cmds).filter(k => k.startsWith('launch:')), ['launch:app|ios|dev1:r1#1', 'launch:app|ios|dev1:r1#2', 'launch:app|android|dev2:r1#1'])
  assert.deepEqual(calls.filter(c => c.startsWith('g2-resolve')), ['g2-resolve:app|ios|dev1:r1'])
  assert.match(prompts['g2:r1'], /app \(ios, device dev1\): NÃO subiu \(ambiente\)\. Log: \/d\/ios\.log\. .*UNTESTABLE/)
  assert.deepEqual(r.report.targets.map(t => t.status), ['env_failed', 'up'])
  assert.ok(!('launch-stop:app|ios|dev1:r1' in cmds))
})

test('cache: a cached PASS whose criterion left the spec is judged again, and a restated one is not counted twice', async () => {
  const cache = {
    tree: 'tree1', g1: {},
    criteria: { '**C1.** primeiro': { status: 'PASS', evidence: 'e1' }, 'C9 removido': { status: 'PASS', evidence: 'e9' } },
  }
  const { r, prompts } = await run({
    qa: () => g2('pass', [ok('C1. primeiro'), ok('C2.')]),
    stubs: { 'cache:read': () => cache },
  })
  assert.match(prompts['g2:r1'], /Já aprovados nesta mesma árvore .*"\*\*C1\.\*\* primeiro"/)
  assert.doesNotMatch(prompts['g2:r1'], /C9 removido/)
  assert.deepEqual(r.decision.criteria, { total: 2, passed: 2, failed: 0, partial: 0, untestable: 0 })
})

test('cache: an unreadable spec carries no cached criterion', async () => {
  const cache = { tree: 'tree1', g1: {}, criteria: { c1: { status: 'PASS', evidence: 'e' } } }
  const { prompts } = await run({ stubs: { 'cache:read': () => cache, spec: () => null } })
  assert.doesNotMatch(prompts['g2:r1'], /Já aprovados/)
})

test('step 4: a target that does not compile reenters the ladder with the file, without a retry and without G2', async () => {
  const cmd = { cwd: '/r', flutter: 'flutter', run_args: ['-d', 'dev1'] }
  const cache = { tree: 'tree1', g1: {}, criteria: {}, launch: { 'app|ios|dev1': cmd, 'app|android|dev2': cmd } }
  let reentry = null
  const workflow = async (name, a) => { reentry = a.tasks; return { status: 'done', checkpoint: 'cp1', tasks: a.tasks.map(t => ({ id: t.id, status: 'done' })), trace: [] } }
  let launches = 0
  const { r, calls, cmds } = await run({
    extra: { stack: launchStack, max_rounds: 1 },
    workflow,
    stubs: {
      'cache:read': () => cache,
      tree: l => (l === 'tree:r1' ? 'tree1' : 'tree2'),
      launch: l => (l.startsWith('launch:app|ios') && ++launches === 1
        ? { status: 'build_failed', file: '/r/lib/a.dart', line: 7, log: '/d/ios.log', log_tail: "lib/a.dart:7:3: Error: Undefined name 'x'." }
        : { status: 'up', dtd_uri: 'ws://a', pid_file: '/d/a.pid' }),
    },
  })
  assert.ok(!('launch:app|ios|dev1:r1#2' in cmds))
  assert.ok(!calls.includes('g2:r1'))
  assert.deepEqual(reentry.map(t => t.id), ['T1'])
  assert.deepEqual(reentry[0].feedback.findings.map(f => [f.id, f.file, f.line]), [['G2-BUILD-FAIL', 'lib/a.dart', 7]])
  assert.ok(calls.includes('g2:r2'))
  assert.equal(r.status, 'verified')
})

test('decide: a build failure at launch is a blocking reason and leaves G2 pending', async () => {
  const { r } = await run({
    extra: { stack: launchStack, max_rounds: 0 },
    stubs: { launch: () => ({ status: 'build_failed', file: '/r/lib/a.dart', line: 1, log_tail: 'x' }) },
  })
  assert.equal(r.status, 'blocked')
  assert.equal(r.reason, 'VERIFY_ROUNDS_EXHAUSTED')
  assert.deepEqual(r.decision.reasons.slice(0, 2), ['RUNTIME_BUILD_FAIL', 'G2_PENDING'])
})

const oneTarget = { extra: { stack: { ...launchStack, g2_targets: [targets[0]] } } }
const launchWith = async (run_args, stubs = {}) => {
  let written = null
  const cmds = {}
  const prompts = {}
  const agent = async (p, o) => {
    prompts[o.label] = p
    if (o.label.startsWith('g1')) return pass('G1')
    if (o.label.startsWith('g2-resolve')) return { cwd: '/r/app', flutter: 'flutter', run_args }
    return g2('pass', [ok()])
  }
  const all = { 'cache:write': (_l, cmd) => { written = JSON.parse(cmd.split('\n')[1]); return '' }, ...stubs }
  const r = await verify({ args: args(oneTarget.extra), agent, exec: execVia(agent, cmds, all) })
  return { r, cmds, prompts, written }
}

test('launch cache: a command that names a launch config is cached, one with inline defines is used but not cached', async () => {
  const named = ['-d', 'dev1', '--launch-config=[QA] Main']
  assert.deepEqual((await launchWith(named)).written.launch['app|ios|dev1'].run_args, named)
  for (const inline of [['--dart-define=KEY=s3cret'], ['--dart-define', 'KEY=s3cret']]) {
    const { cmds, written } = await launchWith(['-d', 'dev1', ...inline])
    assert.match(cmds['launch:app|ios|dev1:r1#1'], /s3cret/)
    assert.doesNotMatch(JSON.stringify(written), /s3cret/)
  }
  const file = ['-d', 'dev1', '--dart-define-from-file=env.json']
  assert.deepEqual((await launchWith(file)).written.launch['app|ios|dev1'].run_args, file)
})

test('launch cache: a command cached with inline defines is dropped and resolved again', async () => {
  const old = v => ({ cwd: '/r/app', flutter: 'flutter', run_args: ['-d', 'dev1', ...v] })
  const cache = { tree: 'tree1', g1: {}, criteria: {}, launch: { 'app|ios|dev1': old(['--dart-define=KEY=s3cret']), 'gone|ios|dev9': old(['--dart-define', 'KEY=s3cret']) } }
  const { cmds, prompts, written } = await launchWith(['-d', 'dev1', '--launch-config=QA'], { 'cache:read': () => cache })
  assert.ok('g2-resolve:app|ios|dev1:r1' in prompts)
  assert.match(cmds['launch:app|ios|dev1:r1#1'], /--launch-config=QA/)
  assert.doesNotMatch(JSON.stringify(written), /s3cret/)
  assert.deepEqual(Object.keys(written.launch), ['app|ios|dev1'])
})
