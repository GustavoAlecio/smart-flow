export const meta = {
  name: 'smart-verify',
  description: 'Fluxo Smart: verify em degraus — estático e testes (script), G1 de conformidade, app no ar por alvo (script), critérios (G2); reprovou → reentra no smart-implement com a escada',
  whenToUse: 'Invocado pela skill /verify. Não chamar direto sem args.',
  phases: [
    { title: 'Static', detail: 'degraus 1-2: analyze do diff do ciclo e suítes dos pacotes tocados, sem reescrever a árvore' },
    { title: 'G1', detail: 'degrau 3: conformidade com o contrato do plano + lentes da stack' },
    { title: 'Runtime', detail: 'degrau 4: o app sobe em cada alvo; falha de ambiente refaz só o alvo' },
    { title: 'G2', detail: 'degrau 5: critérios de aceite contra os testes e os apps no ar' },
    { title: 'Reentry', detail: 'findings mapeados para tasks → smart-implement' },
  ],
}

const A = args || {}
const RANK = { haiku: 0, sonnet: 1, opus: 2, fable: 3 }
const BLOCKING = ['critical', 'major']
const MAX_ROUNDS = A.max_rounds ?? 2
const LAUNCH_TIMEOUT_S = A.launch_timeout_s ?? 900
const BIN = '~/.claude/smart-flow/bin'
const CACHE = A.workflow_dir ? `${A.workflow_dir}/verify-cache.json` : null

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
  },
}
const G1_VERDICT = {
  ...VERDICT,
  properties: {
    ...VERDICT.properties,
    deviations: {
      type: 'array',
      items: {
        type: 'object',
        required: ['decision', 'what', 'justified'],
        properties: {
          decision: { type: 'string' },
          what: { type: 'string' },
          justified: { type: 'boolean' },
          justification: { type: 'string' },
        },
      },
    },
  },
}
const QA = {
  type: 'object',
  required: ['gate', 'verdict', 'findings', 'criteria'],
  properties: {
    ...VERDICT.properties,
    criteria: {
      type: 'array',
      items: {
        type: 'object',
        required: ['criterion', 'status', 'evidence'],
        properties: {
          criterion: { type: 'string' },
          status: { type: 'string', enum: ['PASS', 'PARTIAL', 'FAIL', 'UNTESTABLE'] },
          evidence: { type: 'string' },
        },
      },
    },
  },
}
const LAUNCH = {
  type: 'object',
  required: ['cwd', 'flutter', 'run_args'],
  properties: {
    cwd: { type: 'string' },
    flutter: { type: 'string' },
    run_args: { type: 'array', items: { type: 'string' } },
    evidence: { type: 'string' },
  },
}

const CRITERION = ['PASS', 'PARTIAL', 'FAIL', 'UNTESTABLE']
const VERDICTS = ['pass', 'fail', 'inconclusive']
// Reasons a code fix cannot clear; the others reenter the ladder when there are blocking findings to hand over.
const STRUCTURAL = ['STATIC_NOT_RUN', 'G1_NOT_RUN', 'G2_NOT_RUN', 'G2_MALFORMED', 'G1_INCONCLUSIVE', 'G2_INCONCLUSIVE', 'NO_CRITERIA']

// Deterministic and fail-closed: anything missing, malformed or unknown is never evidence of PASS.
// A step left out because an earlier one rejected the tree is PENDING, not NOT_RUN: nothing broke, it waits for a fix.
function decide({ stat, g1, g2, skipG2, g1Pending = false, g2Pending = false, runtime = [] }) {
  const reasons = []
  const statOk = !!stat && VERDICTS.includes(stat.verdict) && Array.isArray(stat.findings)
  if (!statOk) reasons.push('STATIC_NOT_RUN')
  else if (stat.verdict !== 'pass' || blocking(stat).length) reasons.push('STATIC_FAIL')

  const g1Ok = Array.isArray(g1) && g1.length > 0 && g1.every(v => v && VERDICTS.includes(v.verdict) && Array.isArray(v.findings))
  if (g1Pending) reasons.push('G1_PENDING')
  else if (!g1Ok) reasons.push('G1_NOT_RUN')
  else {
    if (g1.some(v => v.verdict === 'inconclusive')) reasons.push('G1_INCONCLUSIVE')
    if (g1.some(v => v.verdict === 'fail')) reasons.push('G1_FAIL')
  }

  if (runtime.length) reasons.push('RUNTIME_BUILD_FAIL')

  const counts = { total: 0, passed: 0, failed: 0, partial: 0, untestable: 0 }
  const criteriaFailed = []
  const criteriaUntestable = []
  let g2Verdict = null
  if (skipG2) reasons.push('QA_SKIPPED')
  else if (g2Pending) reasons.push('G2_PENDING')
  else if (!g2) reasons.push('G2_NOT_RUN')
  else if (!VERDICTS.includes(g2.verdict) || !Array.isArray(g2.findings) || !Array.isArray(g2.criteria)) reasons.push('G2_MALFORMED')
  else {
    g2Verdict = g2.verdict
    if (g2.verdict === 'inconclusive') reasons.push('G2_INCONCLUSIVE')
    if (g2.verdict === 'fail') reasons.push('G2_FAIL')
    counts.total = g2.criteria.length
    for (const c of g2.criteria) {
      const st = c && CRITERION.includes(c.status) ? c.status : null
      if (!st) { reasons.push('G2_MALFORMED'); continue }
      if (st === 'PASS') {
        if (typeof c.evidence === 'string' && c.evidence.trim()) counts.passed++
        else { counts.untestable++; criteriaUntestable.push(c.criterion) }
      } else if (st === 'UNTESTABLE') { counts.untestable++; criteriaUntestable.push(c.criterion) }
      else { counts[st === 'FAIL' ? 'failed' : 'partial']++; criteriaFailed.push({ criterion: c.criterion, status: st }) }
    }
    if (counts.total === 0) reasons.push('NO_CRITERIA')
    if (criteriaFailed.length) reasons.push('CRITERIA_FAILED')
    if (counts.untestable) reasons.push('CRITERIA_UNTESTED')
    if (counts.total > 0 && counts.passed === 0) reasons.push('NO_POSITIVE_EVIDENCE')
  }

  const blockingFindings = [...runtime, ...(statOk ? blocking(stat) : []), ...(g1Ok ? g1 : []).filter(Boolean).flatMap(blocking), ...(g2Verdict ? blocking(g2) : [])]
  if (blockingFindings.length) reasons.push('BLOCKING_FINDINGS')

  const uniq = [...new Set(reasons)]
  const notRun = uniq.some(r => r === 'STATIC_NOT_RUN' || r === 'G1_NOT_RUN' || r === 'G2_NOT_RUN')
  return {
    status: uniq.length === 0 ? 'verified' : notRun ? 'blocked' : 'unverified',
    reason_code: uniq[0] || 'VERIFIED',
    reasons: uniq,
    static: statOk ? { verdict: stat.verdict } : { verdict: 'not_run' },
    g1: (Array.isArray(g1) ? g1 : []).map(v => (v ? { gate: v.gate, verdict: v.verdict, ...(v.cached ? { cached: true } : {}) } : { gate: null, verdict: 'not_run' })),
    g2: skipG2 ? { verdict: 'skipped' } : { verdict: g2Verdict || (g2 ? 'malformed' : g2Pending ? 'pending' : 'not_run') },
    criteria: counts,
    criteria_failed: criteriaFailed,
    criteria_untestable: criteriaUntestable,
    blocking_findings: blockingFindings.map(f => ({ gate: f.gate, ...slim(f) })),
    deviations: (g1Ok ? g1 : []).flatMap(v => (Array.isArray(v.deviations) ? v.deviations.filter(d => d && d.justified) : [])),
    evidence_refs: [...(statOk && Array.isArray(stat.evidence) ? stat.evidence : []), ...(g2Verdict && Array.isArray(g2.evidence) ? g2.evidence : [])],
    gates_run: [...(statOk ? ['G0'] : []), ...(g1Ok ? g1.map(v => v.gate) : []), ...(g2Verdict ? ['G2'] : [])],
    human_override: false,
  }
}

const blocking = v => (v && v.findings ? v.findings.filter(f => BLOCKING.includes(f.severity)).map(f => ({ ...f, gate: v.gate })) : [])
const slim = f => ({ id: f.id, severity: f.severity, file: f.file, line: f.line, rule_ref: f.rule_ref, message: (f.message || '').slice(0, 300) })
const event = (label, f) => exec(`python3 ${BIN}/wf-event.py log --run-dir ${A.run_dir} --stage verify ${Object.entries(f).filter(([, v]) => v != null).map(([k, v]) => `--${k} ${q(v)}`).join(' ')}`, { label: `event:${label}`, phase: 'Ops' })
const topTier = tasks => tasks.reduce((t, x) => (RANK[x.tier] > RANK[t] ? x.tier : t), 'opus')
const parse = s => { try { return JSON.parse(s) } catch { return null } }
const q = s => `'${String(s).replace(/'/g, `'\\''`)}'`
const trace = []

// What already passed on a given tree, so a second /verify on the same code reruns only what failed, and the launch
// command of each target, which does not depend on the tree.
async function readCache() {
  if (!CACHE) return {}
  const r = await exec(`cat ${q(CACHE)} 2>/dev/null`, { label: 'cache:read', phase: 'Ops' })
  return (r.code === 0 && parse(r.stdout)) || {}
}
async function writeCache(c) {
  if (!CACHE) return
  await exec(`cat > ${q(CACHE)} <<'__SF_VERIFY_CACHE__'\n${JSON.stringify(c)}\n__SF_VERIFY_CACHE__`, { label: 'cache:write', phase: 'Ops' })
}
async function treeNow(label) {
  const r = await exec(`bash ${BIN}/wf-checkpoint.sh create ${A.project_path}`, { label: `tree:${label}`, phase: 'Ops' })
  return r.code === 0 && r.stdout.trim() ? r.stdout.trim() : null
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
// Cached criteria are keyed by the QA agent's wording; only one still found in the spec is carried, so an edited or
// removed criterion is judged again instead of passing on an old run. An unreadable spec carries none.
const norm = s => String(s).toLowerCase().replace(/[*_`]/g, '').replace(/\s+/g, ' ').trim()
async function specText() {
  if (!A.spec_path) return null
  const r = await exec(`cat ${q(A.spec_path)}`, { label: 'spec', phase: 'G2' })
  return r.code === 0 ? norm(r.stdout) : null
}
async function planContract() {
  if (!A.workflow_dir) return null
  const r = await exec(`python3 ${BIN}/plan-contract.py --workflow-dir ${q(A.workflow_dir)}`, { label: 'contract', phase: 'G1' })
  const c = r.code === 0 ? parse(r.stdout) : null
  return c && (c.map || c.decisions) ? c : null
}
const list = (xs, none) => (xs.length ? xs.join(', ') : none)
const rulesLine = scope => scope
  ? `Rules que se aplicam ao diff (já calculado, leia estas): ${list(scope.rules, 'nenhuma')}.`
  : `Rules do projeto: ${A.project_path}/${A.stack.rules_dir} (leia as que casam com os arquivos tocados; ausente = sem rules)`
const adrLine = scope => scope
  ? `ADRs aceitos que casam com o diff (já calculado, não rode o adr-index): ${list(scope.adrs, 'nenhum')}. Arquivos do diff: ${list(scope.files, 'nenhum')}.`
  : `ADRs relevantes: rode \`python3 ${BIN}/adr-index.py match ${A.project_path} --dir ${A.stack.adr_dir} <arquivos>\` e leia os que voltarem.`

async function lessonsFor(scope, round) {
  if (!A.lessons_path || !scope) return A.lessons_path
  const out = `${A.run_dir}/lessons/verify-r${round}.md`
  const r = await exec(`mkdir -p ${A.run_dir}/lessons && printf '%s\\n' ${scope.files.map(f => `'${f.replace(/'/g, `'\\''`)}'`).join(' ')} | python3 ${BIN}/adr-index.py lessons ${A.lessons_path} > ${out} && wc -c < ${out}`,
    { label: `lessons:r${round}`, phase: 'G1' })
  if (r.code !== 0) return A.lessons_path
  return Number(r.stdout.trim()) > 0 ? out : null
}

function contractBlock(contract) {
  if (!contract) return `Contrato de arquitetura: o plano não registrou mapa nem decisões; julgue contra a seção "Decisions" de ${A.plan_path}, se houver, e não declare desvios sem decisão escrita.`
  return `Contrato de arquitetura (aprovado no gate do plano; é contra ele que você julga conformidade):
${JSON.stringify(contract).slice(0, 8000)}
Para cada decisão ou peça do mapa que o diff toca: o código segue? Desvio é o código fazer diferente do que a decisão ou o mapa dizem (camada, fronteira, contrato, peça nova fora do mapa).
- Desvio com justificativa registrada (decisions do dev, comentário do porquê, ou ganho concreto que o plano não previa): deviations[] com justified=true e a justificativa. Não reprova; vira candidato a ADR.
- Desvio sem justificativa: deviations[] com justified=false E um finding major com rule_ref "plan:<id da peça ou decisão>".`
}

function g1Prompt(reviewer, round, scope, contract, delta, lessons) {
  const escopo = delta
    ? `Escopo: SÓ o que mudou desde a última revisão do G1 (reentrada da rodada ${round - 1}), \`bash ${BIN}/wf-checkpoint.sh diff ${A.project_path} ${delta}\`. O diff completo do ciclo (\`... diff ${A.project_path} ${A.base_checkpoint}\`) é contexto, não escopo.`
    : `Escopo: o diff do ciclo, \`bash ${BIN}/wf-checkpoint.sh diff ${A.project_path} ${A.base_checkpoint}\`.`
  return `Repo: ${A.project_path}
Você é o gate G1 (arquitetural) do ciclo, lente ${reviewer}. Ignore o formato em array JSON da sua definição: devolva pela StructuredOutput com gate="G1:${reviewer}".
${escopo}
Referências: spec ${A.spec_path}, plano ${A.plan_path}${lessons ? `, lessons ${lessons}` : ''}.
${rulesLine(scope)}
${adrLine(scope)}
${contractBlock(contract)}
Mapa da org: se existir .map/index.md em ${A.project_path} ou numa pasta acima (nunca abaixo), leia o índice e as notas/gerados relevantes antes de buscar no código; nota STALE não é confiável; o mapa descreve origin/development.
Além do contrato, olhe o que só aparece no conjunto: fronteiras entre camadas/pacotes, contratos entre tasks, duplicação entre arquivos, DI/rotas registradas, estado inconsistente.
Não revise o que o degrau estático já cobriu (format, lints do analyzer, testes): ele passou nesta árvore.
critical/major exigem linha, cenário concreto e rule_ref (rule, ADR, decisão do plano ou convenção do CLAUDE.md). Resto é minor/nit.
Rodada ${round}.`
}

function launchPrompt(t) {
  return `Repo: ${A.project_path}
Descubra como subir o app "${t.app}" (plataforma ${t.platform}) no device "${t.device}" em modo debug. NÃO suba o app: só devolva o comando.
Olhe .vscode/launch.json, .run/, README, CLAUDE.md, scripts do repo e os flavors (android/app/build.gradle*, ios/*.xcodeproj schemes) e os entrypoints em lib/main*.dart.
Devolva pela StructuredOutput: cwd (diretório absoluto do app), flutter ("fvm flutter" se o repo tem .fvmrc, senão "flutter"), run_args (o que vai depois de \`run\`: "-d", "${t.device}", e --flavor/-t/--dart-define que o app de dev exige; sem --pid-file nem --print-dtd), evidence (de onde tirou).
Nunca copie valores de --dart-define para run_args: se eles vêm de uma configuração do .vscode/launch.json, devolva "--launch-config=<name exato da configuração>" no lugar deles (o script expande na hora os args e o program dessa configuração). Aí run_args leva só "-d", "${t.device}" e --launch-config: não repita --flavor nem -t. A configuração precisa ser deste app e desta plataforma.`
}

function g2RuntimeStep() {
  const targets = Array.isArray(A.stack.g2_targets) ? A.stack.g2_targets.filter(t => t && t.device) : []
  const tools = 'com as ferramentas do dart MCP (flutter_driver_command, widget_inspector get_widget_tree, get_runtime_errors). Ao terminar, mate o processo que subiu.'
  if (!targets.length) return `Para critérios de comportamento visível, valide em runtime no device "${A.stack.g2_device}" ${tools}`
  return `Para critérios de comportamento visível, valide em runtime em cada alvo: ${targets.map(t => `app "${t.app}" (${t.platform}) no device "${t.device}"`).join('; ')}, ${tools}`
}

function runtimeBlock(up, down) {
  if (!up.length && !down.length) return `3. ${A.stack.g2_runtime || g2RuntimeStep()}`
  const lines = ['3. Runtime. Os apps já foram subidos pelo workflow; NÃO rode `flutter run` nem pare os apps:']
  for (const t of up) lines.push(`   - ${t.app} (${t.platform}, device ${t.device}): no ar, DTD ${t.dtd_uri}. Conecte o dart MCP com \`dtd\` connect nesse endereço e use flutter_driver_command, widget_inspector get_widget_tree e get_runtime_errors.`)
  for (const t of down) lines.push(`   - ${t.app} (${t.platform}, device ${t.device}): NÃO subiu (ambiente). Log: ${t.log}. Critério que só se prova neste alvo é UNTESTABLE com a evidência "ambiente: ${t.platform} não subiu"; não reprove o código por isso.`)
  return lines.join('\n')
}

function qaPrompt(round, stat, done, up, down) {
  return `Repo: ${A.project_path}
Você é o gate G2 (QA) do ciclo. Devolva pela StructuredOutput com gate="G2".
Mapa da org: se existir .map/index.md em ${A.project_path} ou numa pasta acima (nunca abaixo), leia o índice e as notas/gerados relevantes antes de buscar no código; nota STALE não é confiável; o mapa descreve origin/development.
1. Leia os critérios de aceite em ${A.spec_path} e a seção "Test strategy" (ou "Estratégia de testes", em planos antigos) em ${A.plan_path}.
${done.length ? `   Já aprovados nesta mesma árvore em um verify anterior (não reavalie, não liste): ${done.map(c => `"${c}"`).join('; ')}.\n` : ''}2. Os testes já rodaram no degrau estático, nesta árvore, e passaram: ${list((stat && stat.evidence) || [], 'sem evidência')}. Não rode a suíte de novo; cite essa evidência no critério que ela prova. Rode só um teste específico que o critério peça e a suíte não cubra.
${runtimeBlock(up, down)}
4. Para cada critério: PASS / PARTIAL / FAIL / UNTESTABLE, com evidência (arquivo:linha, teste, ou o que observou no app). Em criterion, copie o texto do critério como está na spec (só o título em negrito, quando houver). PASS só com evidência executada (teste que rodou, observação no app); leitura de código sem execução é UNTESTABLE. Não alegue execução de app, device ou golden sem artefato correspondente em evidence.
5. Cada PARTIAL ou FAIL vira um finding major com o arquivo mais provável de conter a correção. Erro de runtime (exception, overflow, assert) é critical.
6. verdict: fail se houver finding bloqueante; inconclusive só se nenhum critério pôde ser julgado — explique em evidence.
Rodada ${round}.`
}

async function timed(role, round, fn) {
  const before = budget.spent()
  const out = await fn()
  const open = blocking(out)
  trace.push({ role, stage: 'verify', round, verdict: out ? out.verdict : 'agent_failed', blocking: open.map(f => `${f.gate}:${f.file}:${f.rule_ref || f.id}`), findings: open.map(slim), tokens_out: budget.spent() - before })
  return out
}

const repoPath = f => (f && f.startsWith(`${A.project_path}/`) ? f.slice(A.project_path.length + 1) : f || '.')
const targetKey = t => `${t.app}|${t.platform}|${t.device}`
const launchable = () => (A.stack.g2_launch && Array.isArray(A.stack.g2_targets) ? A.stack.g2_targets.filter(t => t && t.device) : [])

// A command with inline dart-define values may carry secrets: it is used but never cached.
const inlineDefines = cmd => (cmd.run_args || []).some(a => /^--dart-define(=|$)/.test(a))

// Step 4. The launch command is resolved by an agent once per target and cached; the launch itself is a script.
// An environment failure retries only that target, once, with a freshly resolved command when the cached one failed.
async function launchTarget(t, round, cache) {
  const key = targetKey(t)
  const slug = key.replace(/[^A-Za-z0-9]+/g, '_')
  const start = async (cmd, n) => {
    const r = await exec(`bash ${BIN}/g2-launch.sh start ${q(cmd.cwd)} ${q(`${A.run_dir}/g2-${slug}.pid`)} ${q(`${A.run_dir}/g2-${slug}.log`)} ${LAUNCH_TIMEOUT_S} ${q(cmd.flutter)} ${cmd.run_args.map(q).join(' ')}`,
      { label: `launch:${key}:r${round}#${n}`, phase: 'Runtime' })
    return parse(r.stdout) || { status: 'env_failed', log: `${A.run_dir}/g2-${slug}.log` }
  }
  const resolve = async () => {
    const out = await timed(`g2-resolve:${key}`, round, () => agent(launchPrompt(t),
      { label: `g2-resolve:${key}:r${round}`, phase: 'Runtime', model: 'sonnet', agentType: 'general-purpose', schema: LAUNCH }))
    return out && out.cwd && out.flutter && Array.isArray(out.run_args) ? { cwd: out.cwd, flutter: out.flutter, run_args: out.run_args } : null
  }
  let cmd = (cache.launch || {})[key] || null
  const fromCache = !!cmd
  if (!cmd) cmd = await resolve()
  if (!cmd) return { ...t, status: 'env_failed', log: 'comando de launch não resolvido' }
  let res = await start(cmd, 1)
  if (res.status !== 'up' && res.status !== 'build_failed') {
    if (fromCache) cmd = (await resolve()) || cmd
    res = await start(cmd, 2)
  }
  await event(`launch:${key}:r${round}`, { role: 'g2-launch', verdict: res.status, note: key })
  if (res.status === 'up' && !inlineDefines(cmd)) cache.launch = { ...(cache.launch || {}), [key]: cmd }
  return { ...t, ...res }
}

let tasks = (A.tasks || []).map(t => ({ ...t }))
let checkpoint = A.checkpoint
let report = null
let revisionStart = A.revision_start || null
let lastDecision = null
const finish = (decision, extra = {}) => ({
  status: extra.status || decision.status,
  reason: extra.reason || decision.reason_code,
  decision: { ...decision, ...(extra.status ? { status: extra.status, reason_code: extra.reason } : {}), repo: A.project_path, revision_start: revisionStart },
  report, tasks, checkpoint, trace,
})

async function reenter(failing, round) {
  const byTask = new Map()
  const unmapped = []
  for (const f of failing) {
    const owner = [...tasks].reverse().find(t => (t.files_changed || []).includes(f.file))
    if (owner) byTask.set(owner.id, [...(byTask.get(owner.id) || []), f])
    else unmapped.push(f)
  }
  const reentry = tasks.filter(t => byTask.has(t.id)).map(t => ({
    ...t,
    // Only a trial ends below tier0; what verify rejected goes back to the tier the task was given.
    trial: undefined,
    tier: RANK[t.tier] < RANK[t.tier0] ? t.tier0 : t.tier,
    title: `${t.title} (correção verify r${round})`,
    // A finding may ask for a refactor or a clearer test, which legitimately passes on the code before the fix.
    red_exempt: t.red_exempt || `correção do verify r${round}`,
    feedback: { mode: 'fix_in_place', findings: byTask.get(t.id) },
  }))
  if (unmapped.length) {
    reentry.push({
      id: `V${round}`,
      title: `Correções transversais do verify r${round}`,
      description: 'Findings do verify sem task dona (arquivos fora do que as tasks tocaram).',
      complexity: unmapped.length > 3 ? 'L' : 'M',
      risk: 'high',
      affects: [...new Set(unmapped.map(f => f.file))],
      tests: [],
      red_exempt: `correção do verify r${round}`,
      feedback: { mode: 'fix_in_place', findings: unmapped },
    })
  }
  log(`rodada ${round}: ${failing.length} finding(s) bloqueante(s) → reentrada em ${reentry.map(t => t.id).join(', ')}`)
  phase('Reentry')
  const child = await workflow('smart-implement', { ...A, tasks: reentry, checkpoint })
  trace.push(...((child && child.trace) || []).map(e => ({ ...e, stage: 'verify-reentry', round })))
  if (!child) return { stop: { status: 'blocked', reason: 'REENTRY_FAILED_TO_RUN' } }
  checkpoint = child.checkpoint || checkpoint
  // The next round judges the tree the reentry left behind; its last G0 snapshot is that tree.
  revisionStart = child.checkpoint || null
  for (const r of child.tasks || []) {
    const i = tasks.findIndex(t => t.id === r.id)
    if (i >= 0) tasks[i] = { ...tasks[i], ...r, status: r.status === 'done' ? 'done' : r.status }
    else if (r.status) tasks.push(r)
  }
  if (child.status !== 'done') return { stop: { status: child.status, reason: child.reason || 'REENTRY_NOT_DONE' }, child }
  return {}
}

const cache = await readCache()
if (cache.launch) cache.launch = Object.fromEntries(Object.entries(cache.launch).filter(([, cmd]) => !inlineDefines(cmd)))
const contract = await planContract()
const mappedTests = [...new Set(tasks.flatMap(t => t.tests || []))]
// The tree the reviewers last judged; after a reentry they review only what changed since it.
let g1Base = null

for (let round = 1; round <= MAX_ROUNDS + 1; round++) {
  const tree = await treeNow(`r${round}`)
  const sameTree = !!tree && cache.tree === tree
  if (!sameTree) Object.assign(cache, { tree, g1: {}, criteria: {} })

  // Steps 1-2: deterministic and free, so they always run; a failure here never reaches an agent gate.
  phase('Static')
  const st = await exec(`python3 ${BIN}/gate_g0.py --repo ${A.project_path} --stack ${A.stack_name} --checkpoint ${A.base_checkpoint} --tests "${mappedTests.join(',')}" --run-dir ${A.run_dir} --profile ${A.run_dir}/stack.json --no-fix --suite`,
    { label: `static:r${round}`, phase: 'Static' })
  const stat = st.code === 0 ? parse(st.stdout) : null
  trace.push({ role: 'static', stage: 'verify', round, verdict: stat ? stat.verdict : 'not_run', blocking: blocking(stat).map(f => `G0:${f.file}:${f.rule_ref || f.id}`), findings: blocking(stat).map(slim), tokens_out: 0 })
  report = { round, static: stat ? { verdict: stat.verdict, findings: stat.findings, evidence: stat.evidence } : null, g1: [], g2: null, targets: [] }
  if (!stat) return finish(decide({ stat: null, g1: [], g2: null }))

  let g1 = []
  if (stat.verdict === 'pass' && !blocking(stat).length) {
    // Step 3. A reviewer that already approved this exact tree is not asked again; after a reentry the reviewers see only the delta.
    phase('G1')
    const delta = g1Base
    const scope = await diffScope(delta || A.base_checkpoint, `r${round}`)
    const lessons = await lessonsFor(scope, round)
    const reviewers = A.stack.g1_reviewers
    g1 = await parallel(reviewers.map(r => async () => {
      const hit = cache.g1[r]
      if (hit && hit.verdict === 'pass') return { gate: `G1:${r}`, verdict: 'pass', findings: [], deviations: hit.deviations || [], cached: true }
      return timed(`g1:${r}`, round, () => agent(g1Prompt(r, round, scope, contract, delta, lessons),
        { label: `g1:${r}:r${round}`, phase: 'G1', model: topTier(tasks), effort: 'high', agentType: r, schema: G1_VERDICT }))
    }))
    await Promise.all(reviewers.map((r, i) => g1[i] && !g1[i].cached && event(`g1:${r}:r${round}`, { role: 'g1', verdict: g1[i].verdict, count: blocking(g1[i]).length, note: r })))
    reviewers.forEach((r, i) => { if (g1[i] && g1[i].verdict === 'pass' && !blocking(g1[i]).length) cache.g1[r] = { verdict: 'pass', deviations: g1[i].deviations || [] } })
    report.g1 = g1.filter(Boolean).map(v => ({ gate: v.gate, verdict: v.verdict, findings: v.findings, deviations: v.deviations || [], ...(v.cached ? { cached: true } : {}) }))
  }
  const g1Clean = stat.verdict === 'pass' && g1.length > 0 && g1.every(v => v && v.verdict === 'pass' && !blocking(v).length)

  // Steps 4-5 only on code the earlier steps accepted: a runtime pass on code about to change is wasted.
  let g2 = null
  let runtime = []
  if (g1Clean && !A.skip_g2) {
    const spec = await specText()
    const doneCriteria = Object.entries(cache.criteria).filter(([k, c]) => c.status === 'PASS' && spec && spec.includes(norm(k))).map(([k]) => k)
    phase('Runtime')
    const launched = []
    for (const t of launchable()) launched.push(await launchTarget(t, round, cache))
    report.targets = launched.map(t => ({ app: t.app, platform: t.platform, device: t.device, status: t.status, log: t.log }))
    const up = launched.filter(t => t.status === 'up')
    const down = launched.filter(t => t.status !== 'up' && t.status !== 'build_failed')
    // A target that does not compile is a code failure: it reenters the ladder and G2 waits for the fixed tree.
    runtime = launched.filter(t => t.status === 'build_failed').map(t => ({
      id: 'G2-BUILD-FAIL', severity: 'critical', gate: 'Runtime', file: repoPath(t.file), line: t.line || 0,
      rule_ref: 'build', message: `${t.app} (${t.platform}) não compila: ${(t.log_tail || '').slice(-1500)}`,
    }))

    if (!runtime.length) {
      phase('G2')
      g2 = await timed('g2', round, () => agent(qaPrompt(round, stat, doneCriteria, up, down),
        { label: `g2:r${round}`, phase: 'G2', model: 'sonnet', agentType: A.stack.g2_agent, schema: QA }))
      if (g2) await event(`g2:r${round}`, { role: 'g2', verdict: g2.verdict, count: blocking(g2).length })
    }

    for (const t of up) await exec(`bash ${BIN}/g2-launch.sh stop ${q(t.pid_file)}`, { label: `launch-stop:${targetKey(t)}:r${round}`, phase: 'Ops' })
    // Running the app rewrites platform build files (Podfile, pbxproj); left there they read as REVISION_CHANGED.
    if (revisionStart && A.stack.g2_build_paths?.length)
      await exec(`bash ${BIN}/wf-checkpoint.sh restore ${A.project_path} ${revisionStart} ${A.stack.g2_build_paths.join(' ')}`,
        { label: `restore-build:r${round}`, phase: 'Ops' })

    if (g2 && Array.isArray(g2.criteria)) {
      const fresh = new Set(g2.criteria.map(c => c && norm(c.criterion)))
      for (const c of g2.criteria) if (c && c.status === 'PASS' && typeof c.evidence === 'string' && c.evidence.trim()) cache.criteria[c.criterion] = { status: 'PASS', evidence: c.evidence }
      const carried = doneCriteria.filter(k => !fresh.has(norm(k))).map(k => ({ criterion: k, status: 'PASS', evidence: `${cache.criteria[k].evidence} (verify anterior, mesma árvore)` }))
      g2 = { ...g2, criteria: [...carried, ...g2.criteria] }
    }
    report.g2 = g2 ? { verdict: g2.verdict, criteria: g2.criteria, findings: g2.findings, evidence: g2.evidence } : null
  } else if (A.skip_g2) {
    report.g2 = { verdict: 'skipped', criteria: [], findings: [], evidence: ['skip_g2: QA de UI manual guiado fora do workflow'] }
  }
  await writeCache(cache)

  const g1Ran = stat.verdict === 'pass' && !blocking(stat).length
  const decision = decide({ stat, g1, g2, skipG2: !!A.skip_g2, g1Pending: !g1Ran, g2Pending: !g1Clean || runtime.length > 0, runtime })
  lastDecision = decision
  const failing = [...runtime, ...blocking(stat), ...g1.filter(Boolean).flatMap(blocking), ...(g2 ? blocking(g2) : [])]
  if (!failing.length) return finish(decision)
  if (decision.reasons.some(r => STRUCTURAL.includes(r))) return finish(decision)
  if (round > MAX_ROUNDS) return finish(decision, { status: 'blocked', reason: 'VERIFY_ROUNDS_EXHAUSTED' })

  if (g1Ran) g1Base = tree
  const re = await reenter(failing, round)
  if (re.stop) {
    const out = finish(decision, re.stop)
    return re.child ? { ...out, blocked_task: re.child.blocked_task, diagnosis: re.child.diagnosis, history: re.child.history } : out
  }
}
return finish(lastDecision || decide({ stat: null, g1: [], g2: null }), { status: 'blocked', reason: 'UNREACHABLE' })
