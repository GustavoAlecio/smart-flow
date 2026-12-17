---
id: 0001
title: Only the pr gate asks; spec, plan and tasks pass on their own and the critic runs once
status: superseded
date: 2026-12-11
affects: ["bin/wf-report.py", "agents/gate-critic.md", "skills/challenge-spec/SKILL.md", "skills/plan/SKILL.md", "skills/tasks/SKILL.md", "tests/bin.test.sh"]
supersedes: []
superseded_by: ["0031"]
tags: [workflow, gates]
---

# 0001 — Only the pr gate asks; spec, plan and tasks pass on their own and the critic runs once

## Context
Since 0029 every gate is a decision brief: the authoring skill lists candidate questions, `gate-critic` cuts them, `wf-report.py brief` validates the block and `gate` decides whether to stop. `spec` and `pr` always asked; `plan` and `tasks` asked when a question was left open. That is four critic runs and up to four stops per cycle.

The recorded cycles say the early stops do not change outcomes. Of 141 recorded gates, the spec, plan and tasks gates carried 106 questions, and in none of them did the user pick an option other than the one the author assumed. At the pr gate, 2 of 47 points were answered `change`. Free-text adjustments (a second round) happened at 12 pr gates, 6 plan gates and 5 tasks gates.

## Decision
- `DEFAULT_REQUIRED` is `["pr"]`. `spec`, `plan` and `tasks` stop only when the user lists them in `~/.claude/workflow/gates.json`.
- `/challenge-spec`, `/plan` and `/tasks` write their brief themselves, with a summary, up to 3 risks and, for `plan`, the architecture map, and no questions. What the author assumes is recorded as an orchestrator decision in the report instead. With nothing pending, `gate` writes the block `passed` and the skill moves on.
- `gate-critic` serves only the pr gate, the one place where a person decides on code.
- Hard stops stay outside the stop table and unchanged: a BLOQUEANTE challenger verdict, a plan gap that changes what will be delivered, `backtrack` and `blocked` from implement and verify, and every risky git action.

## Consequences
- A cycle runs from the spec to the PR without a question unless something is wrong, and spends three fewer critic runs.
- The report and the app still show each stage's brief, risks and map, so the reasoning stays reviewable after the fact.
- Cost: the 11 free-text adjustments seen at plan and tasks gates now surface later, at the PR or by the user stopping the cycle. Anyone who wants them back lists `plan` or `tasks` in `gates.json`; the ask branch in each skill still handles approve, adjust and reject.
- 0029's stop rule (`spec` always asks) no longer holds; the rest of 0029 does.
