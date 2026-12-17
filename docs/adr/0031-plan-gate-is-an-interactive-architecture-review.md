---
id: 0031
title: The plan gate is an interactive architecture review; spec and tasks still pass on their own
status: accepted
date: 2026-12-17
affects: ["bin/wf-report.py", "bin/plan-review-page.py", "bin/plan-contract.py", "skills/plan/SKILL.md", "workflows/smart-verify.js", "tests/bin.test.sh"]
supersedes: ["0001"]
superseded_by: []
tags: [workflow, gates, architecture]
---

# 0031 — The plan gate is an interactive architecture review; spec and tasks still pass on their own

## Context
0001 let every gate but `pr` pass on its own. The plan's map and decisions were recorded, but nobody looked at them before the code was written, and G1 reviewed the finished diff against general architecture rules, not against what the plan had decided. The person running the flow wants to be present where code generation cannot stand in for them: intent and acceptance criteria, architecture, risk acceptance and the merge. Of those, the plan is the one point where the design can still change cheaply.

## Decision
- The plan gate asks according to `plan_review` in `~/.claude/workflow/gates.json`: `always` (the default) on every cycle, `structural` only when the plan's brief says `"structural": true`, `info` never. Listing `plan` in `required` still makes it ask.
- When it asks, `/plan` publishes `plan-review-page.py`'s page (map, approaches, decisions, risks and the spec's acceptance criteria) as an artifact. The user comments on any piece, there or in chat; Claude explains and answers, changes `plan.md`, rebuilds the brief and republishes, until the user approves, adjusts or rejects. Each outcome is a decision recorded `--by user`. When it does not ask, the same page is published as informative.
- The approved map and decisions are the contract G1 checks in verify (`plan-contract.py`): each decision is conforming, a justified deviation (passes and becomes an ADR candidate) or an unjustified one (a major finding).
- The rest of 0001 holds: `spec` and `tasks` pass on their own, `gate-critic` serves only the `pr` gate, and the hard stops are unchanged.

## Consequences
- One stop per cycle comes back, at the point where a change costs least. `structural` and `info` exist to remove it once the review has earned trust.
- G1 gains a concrete reference, so a deviation is a finding with a name instead of a matter of taste.
- Risk of gate fatigue: if approval becomes a reflex the stop is cost with no value. Moving to `structural` is the planned next step, not a fallback.
