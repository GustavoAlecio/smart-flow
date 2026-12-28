import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadWorkflow } from './harness.mjs'

const tot = loadWorkflow('tot-plan')
const sc = (candidate, total, risk) => ({ candidate, fit: 1, risk, simplicity: 1, testability: 1, total, rationale: 'r' })
const judge = (scores, winner) => ({ scores, winner, verified_claims: [{ candidate: 1, claim: 'c', evidence: 'a.ts:1', holds: false }], graft: [{ from_candidate: 3, idea: 'i' }] })

const ANGLES = ['reuse-first', 'risk-first', 'testability-first']
const numbers = prompt => [...prompt.matchAll(/### Candidato (\d+)\nplano (\S+)/g)].map(m => ({ n: +m[1], angle: m[2] }))

// The tests write candidates in angle order; the stub answers with the number that angle got in the judge's prompt.
function run(judges, { problems = [], applied = true, prompts = {}, fix = true } = {}) {
  const agent = async (p, o) => {
    prompts[o.label] = p
    if (o.label.startsWith('plan:')) return { angle: 'whatever the model says', plan_md: `plano ${o.label.slice(5)}`, key_decisions: [], risks: [], files_impacted: 3 }
    if (o.label.startsWith('judge:')) {
      const j = judges[+o.label.slice(6) - 1]
      const to = c => numbers(p).find(x => x.angle === ANGLES[c - 1])?.n ?? c
      return j && { ...j, scores: j.scores.map(s => ({ ...s, candidate: to(s.candidate) })), winner: to(j.winner), graft: j.graft.map(g => ({ ...g, from_candidate: to(g.from_candidate) })) }
    }
    if (o.label === 'synthesize') return { written: true, adr_candidates: [], grafts_applied: [{ idea: 'i', applied, reason: 'r' }] }
    if (o.label === 'review-synthesis' && problems === 'crash') throw new Error('no structured output')
    if (o.label === 'review-synthesis') return problems && { problems }
    if (o.label === 'fix-synthesis') return fix ? { written: true, adr_candidates: [], grafts_applied: [{ idea: 'i', applied: false, reason: 'contradiz' }] } : null
    throw new Error(`unexpected agent ${o.label}`)
  }
  return tot({ args: { project_path: '/r', plan_path: 'p' }, agent })
}

test('totals sum both judges by candidate index and expose the audit trail', async () => {
  const r = await run([judge([sc(1, 10, 2), sc(2, 15, 3), sc(3, 12, 3)], 2), judge([sc(1, 11, 2), sc(2, 14, 3), sc(3, 12, 3)], 2)])
  assert.equal(r.status, 'written')
  assert.equal(r.winner, 'risk-first')
  assert.deepEqual(r.totals, { 'reuse-first': 21, 'risk-first': 29, 'testability-first': 24 })
  assert.equal(r.tie_break, null)
  assert.equal(r.degraded, false)
  assert.equal(r.agreement.same_winner, true)
  assert.deepEqual(r.agreement.claims_refuted, [1, 1])
  assert.deepEqual(r.judges[0].scores.map(s => s.angle), ANGLES)
  assert.deepEqual(r.judges.map(j => j.winner_angle), ['risk-first', 'risk-first'])
  assert.equal(r.judges[0].graft.length, 1)
  assert.equal(r.candidates.length, 3)
  assert.equal(r.grafts_applied.length, 1)
})

test('a tie is broken by the risk score, then by angle order', async () => {
  const byRisk = await run([judge([sc(1, 12, 2), sc(2, 12, 4), sc(3, 5, 1)], 1), judge([sc(1, 12, 2), sc(2, 12, 4), sc(3, 5, 1)], 2)])
  assert.equal(byRisk.winner, 'risk-first')
  assert.equal(byRisk.tie_break, 'risk')
  const byOrder = await run([judge([sc(1, 12, 3), sc(2, 12, 3), sc(3, 5, 1)], 1), judge([sc(1, 12, 3), sc(2, 12, 3), sc(3, 5, 1)], 2)])
  assert.equal(byOrder.winner, 'reuse-first')
  assert.equal(byOrder.tie_break, 'angle_order')
})

test('out-of-range or duplicate indices are dropped and flag the run as degraded', async () => {
  const r = await run([judge([sc(1, 10, 2), sc(9, 20, 5), sc(3, 12, 3), sc(3, 15, 3)], 3), null])
  assert.equal(r.winner, 'testability-first')
  assert.equal(r.totals['risk-first'], 0)
  assert.equal(r.judges[0].invalid_scores, 2)
  assert.equal(r.judges[0].scored_all, false)
  assert.equal(r.degraded, true)
  assert.equal(r.agreement.same_winner, null)
})

test('without any judge the workflow fails instead of picking the first candidate', async () => {
  const r = await run([null, null])
  assert.equal(r.status, 'failed')
  assert.equal(r.reason, 'no_judges')
})

test('judges read the same numbers in opposite orders and never see the angle', async () => {
  const prompts = {}
  await run([judge([sc(1, 10, 2), sc(2, 15, 3), sc(3, 12, 3)], 2), judge([sc(1, 10, 2), sc(2, 15, 3), sc(3, 12, 3)], 2)], { prompts })
  const [a, b] = [numbers(prompts['judge:1']), numbers(prompts['judge:2'])]
  assert.deepEqual(a.map(x => x.n), [1, 2, 3])
  assert.deepEqual(b, [...a].reverse())
  assert.notDeepEqual(a.map(x => x.angle), ANGLES, 'the numbering must not follow the angle order')
  assert.ok(!/### Candidato \d+ —/.test(prompts['judge:1']))
})

test('applied grafts are checked against the winner and a problem gets one fix', async () => {
  const js = [judge([sc(1, 10, 2), sc(2, 15, 3), sc(3, 12, 3)], 2), judge([sc(1, 10, 2), sc(2, 15, 3), sc(3, 12, 3)], 2)]
  const problems = [{ problem: 'x', evidence: 'e', fix: 'f' }]
  const prompts = {}
  const clean = await run(js, { prompts })
  assert.deepEqual(clean.synthesis_review, { problems: [], fixed: null })
  assert.match(prompts['review-synthesis'], /plano risk-first/)
  const fixed = await run(js, { problems })
  assert.deepEqual(fixed.synthesis_review, { problems, fixed: true })
  assert.equal(fixed.grafts_applied[0].applied, false)
  const open = await run(js, { problems, fix: false })
  assert.equal(open.synthesis_review.fixed, false)
  assert.equal(open.status, 'written')
  const none = {}
  assert.equal((await run(js, { applied: false, prompts: none })).synthesis_review, null)
  assert.ok(!('review-synthesis' in none), 'nothing was merged, nothing to check')
  assert.equal((await run(js, { problems: null })).synthesis_review, null)
  const crash = await run(js, { problems: 'crash' })
  assert.deepEqual([crash.status, crash.synthesis_review], ['written', null])
})
