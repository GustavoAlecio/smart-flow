---
id: 0032
title: A structural plan is argued by opponents and reviewed as a visual record
status: accepted
date: 2026-12-23
affects: ["bin/wf-report.py", "bin/plan-review-page.py", "bin/plan_ata.py", "agents/plan-opponent.md", "agents/plan-moderator.md", "skills/plan/SKILL.md", "tests/bin.test.sh"]
supersedes: []
superseded_by: []
tags: [workflow, gates, architecture]
---

# 0032 — A structural plan is argued by opponents and reviewed as a visual record

## Context
The page of 0031 showed the plan written by its own author: risks arrived already mitigated, gains and costs covered only the chosen way, and nothing asked the user to decide. A reader without expertise in the stack could not tell whether the design was safe, and long text went unread. A trial on a real cycle, with three independent opponents, found product gaps, a rollback hazard and a missing lock that the plan did not mention.

## Decision
Amends 0031 without superseding it; when the gate asks and what G1 checks stay as they are.
- A plan marked `structural` is attacked by three `plan-opponent` agents (engineering, operations, product) that get the plan and the code, not the author's defense.
- `plan-moderator` turns their reports into the review record (`ata`), stored by `brief plan --ata` in the plan gate block and validated by `wf-report.py`.
- The page leads with the record, drawn by `plan_ata.py` from data: questions as grids, risks as sequence diagrams, containers as C4 level 2, one gain/loss card per decision, what nobody proved. Criteria and the plan's own text are folded.
- Approving accepts the listed conditions, which are written into `plan.md` so G1 checks them.
- A revision reruns only the moderator.

This brings an independent critic back to the plan gate, which 0031 had left to the `pr` gate alone; `gate-critic` still serves only `pr`.

## Alternatives considered
- **Better layout of the author's text** — reads better and verifies nothing.
- **The author writing the record** — persuasive, not evidence.
- **Structurizr, Mermaid or LikeC4** — a new dependency and, on the artifact page, a script loaded from outside, to draw three fixed shapes.
- **Opponents on every plan** — the trial's three opponents cost about 320k tokens.

## Consequences
- A structural cycle spends four more agents before the gate.
- Opponents are models with blind spots close to the author's: the record says what was read, suspected or reproduced, and asks for a human expert where damage is hard to undo and unproven.
- `install.sh` must run for the two new agents to exist.

## Related
- [[0029-gate-como-resumo-de-decisao]]
- [[0031-plan-gate-is-an-interactive-architecture-review]]
