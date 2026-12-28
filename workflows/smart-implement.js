export const meta = {
  name: 'smart-implement',
  description: 'Fluxo Smart: executa tasks com escada de modelos (haiku→sonnet→opus→fable), gates G0/G1 e diagnóstico ToT quando bloqueia',
  whenToUse: 'Invocado pela skill /implement (e pelo smart-verify na reentrada). Não chamar direto sem args.',
  phases: [
    { title: 'Implement', detail: 'dev-implementer no tier corrente' },
    { title: 'G0', detail: 'format, codegen, analyze, testes da task e prova de Red (determinístico)' },
    { title: 'G1', detail: 'review arquitetural do diff da task' },
    { title: 'Ops', detail: 'rollback de checkpoint na escalada' },
    { title: 'Diagnose', detail: 'ToT: 3 hipóteses independentes quando a escada esgota' },
  ],
}

const A = args || {}
const LADDER = ['haiku', 'sonnet', 'opus', 'fable']
const TIER0 = { S: 'haiku', M: 'sonnet', L: 'opus' }
const RANK = { haiku: 0, sonnet: 1, opus: 2, fable: 3 }
const BLOCKING = ['critical', 'major']
const MAX_ATTEMPTS = A.max_attempts || 5
const PER_TIER = A.per_tier || 2
const BIN = '~/.claude/smart-flow/bin'

// The workflow writes the live event stream itself: it already holds every field, an agent would spend a turn on it and could forget.
const event = (label, f) => exec(`python3 ${BIN}/wf-event.py log --run-dir ${A.run_dir} ${Object.entries(f).filter(([, v]) => v != null).map(([k, v]) => `--${k} '${v}'`).join(' ')}`, { label: `event:${label}`, phase: 'Ops' })
const q = s => `'${String(s).replace(/'/g, `'\\''`)}'`
const atLeast = (floor, tier) => (RANK[tier] >= RANK[floor] ? tier : floor)
const nextTier = t => LADDER[RANK[t] + 1] || 'human'
const fkey = f => `${f.gate || ''}:${f.file || ''}:${f.rule_ref || f.id || ''}`
const blocking = v => (v && v.findings ? v.findings.filter(f => BLOCKING.includes(f.severity)).map(f => ({ ...f, gate: v.gate })) : [])
const slim = f => ({ id: f.id, severity: f.severity, file: f.file, line: f.line, rule_ref: f.rule_ref, message: (f.message || '').slice(0, 300) })

const FINDING = {
  type: 'object',
  required: ['id', 'severity', 'file', 'message'],
  properties: {
    id: { type: 'string' },
    severity: { type: 'string', enum: ['critical', 'major', 'minor', 'nit'] },
    file: { type: 'string' },
    line: { type: 'integer' },
    rule_ref: { type: 'string' },
    message: { type: 'string' },
    fix_hint: { type: 'string' },
  },
}
const VERDICT = {
  type: 'object',
  required: ['gate', 'verdict', 'findings'],
  properties: {
    gate: { type: 'string' },
    verdict: { type: 'string', enum: ['pass', 'fail', 'inconclusive'] },
    findings: { type: 'array', items: FINDING },
    evidence: { type: 'array', items: { type: 'string' } },
    snapshot: { type: 'string' },
    changed_files: { type: 'array', items: { type: 'string' } },
  },
}
const DEV_RESULT = {
  type: 'object',
  required: ['status', 'summary', 'files_changed'],
  properties: {
    status: { type: 'string', enum: ['done', 'blocked'] },
    summary: { type: 'string' },
    files_changed: { type: 'array', items: { type: 'string' } },
    blocked_reason: { type: 'string' },
    decisions: { type: 'array', items: { type: 'string' } },
  },
}
const HYPOTHESIS = {
  type: 'object',
  required: ['lens', 'hypothesis', 'confidence', 'evidence', 'recommended_action'],
  properties: {
    lens: { type: 'string' },
    hypothesis: { type: 'string' },
    confidence: { type: 'number' },
    evidence: { type: 'array', items: { type: 'string' } },
    recommended_action: { type: 'string', enum: ['fix_spec', 'replan', 'fix_environment', 'split_task', 'human_takeover'] },
  },
}

const trace = []
const spent = () => budget.spent()
let agentDown = false

async function step(role, task, attempt, tier, fn) {
  const before = spent()
  let out = null
  let threw = false
  try {
    out = await fn()
  } catch (e) {
    threw = true
    log(`${role} ${task.id}#${attempt} sem resultado: ${String(e && e.message || e).slice(0, 160)}`)
  }
  // agent() resolves null without throwing only when stopped or on an unrecoverable API error (e.g. a usage limit in
  // an SDK session, which never pauses): that says nothing about the task, so it must not feed gates, ladder or diagnose.
  if (out === null && !threw) {
    agentDown = true
    log(`${role} ${task.id}#${attempt} agente caiu (parado ou erro de API)`)
  }
  const open = out && out.findings ? blocking(out) : []
  trace.push({
    role,
    task: task.id,
    attempt,
    tier,
    verdict: out ? out.verdict || out.status || (out.ok === undefined ? null : out.ok ? 'ok' : 'error') : 'agent_failed',
    blocking: open.map(fkey),
    findings: open.map(slim),
    tokens_out: spent() - before,
  })
  return out
}

// Changed files plus the accepted ADRs and the rules they hit, computed once instead of by every reviewer; null leaves the lookup to the agent.
async function diffScope(cp, label) {
  const idx = `python3 ${BIN}/adr-index.py`
  const r = await exec(`f=$(bash ${BIN}/wf-checkpoint.sh changed ${A.project_path} ${cp}) || exit 1; printf '%s\\n' "$f"; echo '--adr--'; printf '%s\\n' "$f" | ${idx} match ${A.project_path} --dir ${A.stack.adr_dir}; echo '--rules--'; printf '%s\\n' "$f" | ${idx} rules ${A.project_path} --dir ${A.stack.rules_dir}`,
    { label: `scope:${label}`, phase: 'G1' })
  const m = r.code === 0 ? r.stdout.match(/^([\s\S]*)--adr--\n([\s\S]*)--rules--\n([\s\S]*)$/) : null
  if (!m) return null
  const lines = s => s.split('\n').map(l => l.trim()).filter(Boolean)
  return { files: lines(m[1]), adrs: lines(m[2]), rules: lines(m[3]) }
}
const list = (xs, none) => (xs.length ? xs.join(', ') : none)
const rulesLine = scope => scope
  ? `Rules que se aplicam ao diff (já calculado, leia estas): ${list(scope.rules, 'nenhuma')}.`
  : `Rules do projeto: ${A.project_path}/${A.stack.rules_dir} (leia as que casam com os arquivos tocados; ausente = sem rules)`
const adrLine = scope => scope
  ? `ADRs aceitos que casam com o diff (já calculado, não rode o adr-index): ${list(scope.adrs, 'nenhum')}. Arquivos do diff: ${list(scope.files, 'nenhum')}.`
  : `ADRs relevantes: rode \`python3 ${BIN}/adr-index.py match ${A.project_path} --dir ${A.stack.adr_dir} <arquivos>\` e leia os que voltarem.`

// Lessons that name other files are left out; if the filter fails the agent gets the whole file. null: nothing applies.
async function lessonsFor(task) {
  if (!A.lessons_path) return null
  const out = `${A.run_dir}/lessons/${task.id}.md`
  const files = [...(task.affects || []), ...(task.tests || []), ...(task.files_changed || [])]
  const r = await exec(`mkdir -p ${A.run_dir}/lessons && printf '%s\\n' ${files.map(q).join(' ')} | python3 ${BIN}/adr-index.py lessons ${A.lessons_path} > ${out} && wc -c < ${out}`,
    { label: `lessons:${task.id}`, phase: 'Ops' })
  if (r.code !== 0) return A.lessons_path
  return Number(r.stdout.trim()) > 0 ? out : null
}
const lessons = {}

function context(task, scope) {
  return [
    `Repo: ${A.project_path}`,
    `Plano: ${A.plan_path}`,
    lessons[task.id] ? `Lessons do projeto para esta task (constraints): ${lessons[task.id]}` : null,
    rulesLine(scope),
    adrLine(scope),
    `Mapa da org: se existir .map/index.md em ${A.project_path} ou numa pasta acima (nunca abaixo), leia o índice e as notas/gerados relevantes antes de buscar no código; nota STALE não é confiável; o mapa descreve origin/development.`,
    `Task ${task.id} [${task.complexity}${task.risk === 'high' ? ', risco alto' : ''}] — ${task.title}`,
    task.description ? `Descrição: ${task.description}` : null,
    task.affects && task.affects.length ? `Escopo esperado: ${task.affects.join(', ')}` : null,
    task.tests && task.tests.length ? `Testes da task (devem existir e passar): ${task.tests.join(', ')}` : null,
  ].filter(Boolean).join('\n')
}

function devPrompt(task, tier, attempt, feedback) {
  const fb = !feedback ? '' : feedback.mode === 'fix_in_place'
    ? `\n\n## Tentativa anterior reprovou — corrija no lugar\nO diff atual é da sua tentativa anterior. Corrija exatamente os findings abaixo sem reescrever o que já está certo.\n${JSON.stringify(feedback.findings, null, 2)}`
    : `\n\n## Recomeço do zero (escalado de ${feedback.previous_tier} para ${tier})\nO working tree foi restaurado para o checkpoint da task. Um modelo anterior tentou e falhou nestes pontos — não repita a abordagem que levou a eles.\nResumo da tentativa anterior: ${feedback.previous_summary || 'n/d'}\nFindings que ficaram abertos:\n${JSON.stringify(feedback.findings, null, 2)}`
  return `${context(task)}

Tentativa ${attempt}, tier ${tier}.

Implemente SOMENTE esta task, seguindo o plano. Crie os testes listados se ainda não existirem.
- Ao menos um teste novo ou alterado precisa falhar no código anterior à task: o G0 reverte a produção e confere. Teste que protege comportamento preservado pode passar lá. ${task.red_exempt ? `Esta task está isenta: ${task.red_exempt}` : 'Se a task preserva comportamento (refactor) e isso é impossível, devolva "blocked" pedindo red_exempt.'}
- Não commite, não faça stash, não mude de branch.
- Não rode format/analyze como gate final: o G0 roda depois de você, de forma determinística.
- Se o plano for inviável para esta task (contrato inexistente, premissa falsa, conflito com uma rule ou um ADR accepted), pare e devolva status "blocked" com blocked_reason concreto — não force.
- "decisions": decisões não-óbvias que tomou e que podem merecer ADR.${fb}`
}

function g1Prompt(task, checkpoint, scope) {
  return `${context(task, scope)}

Você é o gate G1 (arquitetural) desta task. Ignore o formato de saída em array JSON da sua definição: devolva pela ferramenta StructuredOutput no schema dado, com gate="G1".
Escopo: SOMENTE o diff desta task: \`bash ${BIN}/wf-checkpoint.sh diff ${A.project_path} ${checkpoint}\`.
Julgue contra rules do projeto, ADRs aceitos que casam com os arquivos, CLAUDE.md do projeto e o plano.
- critical/major só com prova (linha, cenário, regra violada em rule_ref: caminho da rule ou ADR). Esses reprovam.
- Estilo, preferência, melhoria opcional → minor/nit (não reprovam).
- Não revise o que o G0 já cobre (format, lints do analyzer, testes).`
}

async function diagnose(task, history) {
  const lenses = [
    ['spec', 'A spec ou os critérios de aceite são ambíguos, contraditórios ou incompletos para esta task?'],
    ['plan', 'O plano técnico é inviável para esta task (contrato, arquitetura, ordem de tasks, escopo grande demais)?'],
    ['environment', 'A falha vem do ambiente: teste flaky, codegen, dependência, tooling, rule/ADR conflitante ou gate errado?'],
  ]
  const hyps = await parallel(lenses.map(([lens, q]) => () =>
    agent(`${context(task)}

A task esgotou a escada de modelos. Histórico de tentativas (tier, findings bloqueantes):
${JSON.stringify(history, null, 2)}

Investigue de forma independente pela lente "${lens}": ${q}
Leia spec (${A.spec_path}), plano e código. Não implemente nada. Seja específico; confidence entre 0 e 1.`,
      { label: `diagnose:${task.id}:${lens}`, phase: 'Diagnose', model: 'opus', effort: 'high', schema: HYPOTHESIS })))
  return hyps.filter(Boolean).sort((a, b) => b.confidence - a.confidence)
}

let checkpoint = A.checkpoint
const results = []

for (const task of A.tasks || []) {
  const tier0 = task.tier0 || TIER0[task.complexity] || 'sonnet'
  // A trial task (routing-stats.py --draw) starts one tier below tier0. Failing there must cost nothing but the attempts:
  // the designated tier still gets its full ladder, and what the trial tier reported neither trips the breaker nor stops the run.
  let tier = task.trial || task.tier || tier0
  const maxAttempts = MAX_ATTEMPTS + (task.trial ? PER_TIER : 0)
  let attempts = 0
  let tierAttempts = 0
  let feedback = task.feedback || null
  let lastDev = null
  let lastTierKeys = new Set()
  const escalations = []
  const history = []
  const cp = checkpoint
  lessons[task.id] = await lessonsFor(task)
  let outcome = null

  const escalate = async (failing, keys) => {
    const nt = nextTier(tier)
    const ops = await step('ops', task, attempts, tier, async () => {
      const r = await exec(`bash ${BIN}/wf-checkpoint.sh restore ${A.project_path} ${cp}`, { label: `rollback:${task.id}`, phase: 'Ops' })
      const ok = r.code === 0 && r.stdout.includes('restored')
      if (ok) await exec(`python3 ${BIN}/wf-event.py log --run-dir ${A.run_dir} --role escalate --task ${task.id} --attempt ${attempts} --tier ${nt} --note "from ${tier}"`, { label: `event:${task.id}`, phase: 'Ops' })
      return { ok, output: (ok ? r.stdout : r.stderr).trim().slice(-300) }
    })
    if (agentDown) return { status: 'blocked', reason: 'agent_failed' }
    if (!ops || !ops.ok) return { status: 'blocked', reason: 'rollback_failed' }

    escalations.push({ from: tier, to: nt, at_attempt: attempts, open: [...keys] })
    feedback = { mode: 'fresh_start', previous_tier: tier, previous_summary: lastDev.summary, findings: failing }
    if (tier !== task.trial) lastTierKeys = keys
    tier = nt
    tierAttempts = 0
    return null
  }

  while (!outcome) {
    if (attempts >= maxAttempts) { outcome = { status: 'blocked', reason: 'max_attempts' }; break }
    attempts++; tierAttempts++
    log(`${task.id} tentativa ${attempts} @ ${tier}`)

    await event(`dev:${task.id}#${attempts}`, { role: 'dev', task: task.id, attempt: attempts, tier, verdict: 'start', checkpoint: cp })
    const dev = await step('dev', task, attempts, tier, () =>
      agent(devPrompt(task, tier, attempts, feedback),
        { label: `dev:${task.id}#${attempts}@${tier}`, phase: 'Implement', model: tier, agentType: 'dev-implementer', schema: DEV_RESULT }))
    if (agentDown) { outcome = { status: 'blocked', reason: 'agent_failed' }; break }
    // A dev that ends without the structured result may still have done the work: let the gates judge the diff.
    const devReported = !!dev
    lastDev = dev || { status: 'done', summary: 'dev sem resultado estruturado; gates julgaram o diff', files_changed: [], decisions: [] }
    if (lastDev.status === 'blocked' && tier === task.trial) {
      const refusal = { gate: 'DEV', id: 'DEV-BLOCKED', severity: 'major', file: '', rule_ref: 'blocked', message: lastDev.blocked_reason || lastDev.summary }
      history.push({ attempt: attempts, tier, failing: [refusal] })
      outcome = await escalate([refusal], new Set([fkey(refusal)]))
      continue
    }
    if (lastDev.status === 'blocked') { outcome = { status: 'backtrack', reason: lastDev.blocked_reason }; break }

    const g0 = await step('g0', task, attempts, tier, async () => {
      const r = await exec(`python3 ${BIN}/gate_g0.py --repo ${A.project_path} --stack ${A.stack_name} --checkpoint ${cp} --tests "${(task.tests || []).join(',')}" --run-dir ${A.run_dir} --task ${task.id} --attempt ${attempts} --tier ${tier} --profile ${A.run_dir}/stack.json --red${task.red_exempt ? ` --red-exempt ${q(task.red_exempt)}` : ''}`,
        { label: `g0:${task.id}#${attempts}`, phase: 'G0' })
      if (r.code !== 0) throw new Error(`gate_g0 exit ${r.code}: ${r.stderr.slice(-300)}`)
      return JSON.parse(r.stdout.trim().split('\n').pop())
    })
    if (agentDown) { outcome = { status: 'blocked', reason: 'agent_failed' }; break }
    if (!g0) { outcome = { status: 'blocked', reason: 'g0_failed_to_run' }; break }

    let g1 = null
    if (g0.verdict === 'pass') {
      const scope = await diffScope(cp, `${task.id}#${attempts}`)
      g1 = await step('g1', task, attempts, tier, () =>
        agent(g1Prompt(task, cp, scope),
          { label: `g1:${task.id}#${attempts}`, phase: 'G1', model: atLeast('opus', tier), effort: 'high', agentType: A.stack.g1_task_reviewer, schema: VERDICT }))
      if (agentDown) { outcome = { status: 'blocked', reason: 'agent_failed' }; break }
      if (!g1) { outcome = { status: 'blocked', reason: 'g1_failed_to_run' }; break }
      await event(`g1:${task.id}#${attempts}`, { role: 'g1', task: task.id, attempt: attempts, tier, verdict: g1.verdict, count: blocking(g1).length })
    }

    const failing = [...blocking(g0), ...blocking(g1)]
    if (!devReported) {
      const changed = g0.changed_files || []
      if (changed.length) lastDev.files_changed = changed
      else failing.push({ gate: 'DEV', id: 'DEV-NO-RESULT', severity: 'major', file: '', rule_ref: 'structured_output', message: 'dev terminou sem resultado estruturado e sem alterar arquivos' })
    }
    history.push({ attempt: attempts, tier, failing: failing.map(f => ({ gate: f.gate, file: f.file, rule_ref: f.rule_ref, message: (f.message || '').slice(0, 300) })) })

    if (g0.verdict === 'pass' && g1 && g1.verdict !== 'fail' && failing.length === 0) {
      // gate_g0.py writes the tree to this file; wf-checkpoint.sh and wf-event.py read the sha from it.
      checkpoint = `@${A.run_dir}/checkpoints/${task.id}.tree`
      outcome = { status: 'done' }
      break
    }

    const keys = new Set(failing.map(fkey))
    if (tierAttempts < PER_TIER) {
      feedback = { mode: 'fix_in_place', findings: failing }
      continue
    }

    const repeatedAcrossTiers = [...keys].some(k => lastTierKeys.has(k))
    if (nextTier(tier) === 'human' || repeatedAcrossTiers) {
      outcome = { status: 'blocked', reason: repeatedAcrossTiers ? 'same_failure_across_tiers' : 'ladder_exhausted' }
      break
    }

    outcome = await escalate(failing, keys)
  }

  const rec = {
    id: task.id,
    complexity: task.complexity,
    risk: task.risk || 'low',
    tier0,
    // A trial the run could not finish is not the tier the task reached: a resumed run starts at tier0.
    tier: outcome.status !== 'done' && tier === task.trial ? tier0 : tier,
    ...(task.trial ? { trial: task.trial } : {}),
    attempts: (task.attempts || 0) + attempts,
    escalations,
    status: outcome.status,
    reason: outcome.reason || null,
    files_changed: lastDev ? lastDev.files_changed : [],
    decisions: lastDev ? lastDev.decisions || [] : [],
    summary: lastDev ? lastDev.summary : null,
  }
  results.push(rec)

  if (outcome.status !== 'done') {
    const diagnosis = outcome.status === 'blocked' && outcome.reason !== 'agent_failed' ? await diagnose(task, history) : []
    const pending = (A.tasks || []).slice((A.tasks || []).indexOf(task) + 1).map(t => ({ id: t.id, status: 'pending' }))
    return {
      status: outcome.status,
      blocked_task: task.id,
      reason: outcome.reason,
      diagnosis,
      history,
      checkpoint,
      tasks: [...results, ...pending],
      trace,
    }
  }
}

return { status: 'done', checkpoint, tasks: results, trace }
