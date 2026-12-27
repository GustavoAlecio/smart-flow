---
id: 0033
title: The plan review record is read through diagrams
status: accepted
date: 2026-12-27
affects: ["bin/wf-report.py", "bin/plan-review-page.py", "bin/plan_ata.py", "agents/plan-moderator.md", "skills/plan/SKILL.md", "tests/bin.test.sh"]
supersedes: []
superseded_by: []
tags: [workflow, gates, architecture]
---

# 0033 — The plan review record is read through diagrams

## Context
The first trial of the record of 0032 on a real cycle was still confusing: questions as grids, risks, containers, a code map and decision cards, all with the same weight and in a heavy layout. It asked the user to choose what had a single right answer. What the user wants from the gate is to validate the architecture of the task, by looking.

## Decision
Amends 0032 without superseding it; who attacks the plan and when stays as it is.
- The record holds `checks` (verdict lines, with confidence), `diagrams`, `questions` with two options each, `fixes`, decisions and what nobody proved. `risks` and `containers` are gone.
- Diagrams are data of three kinds, `graph` (nodes placed on a grid), `sequence` and `paths`, drawn by `plan_ata.py`. At least one graph and one sequence.
- With a record, the page is that and nothing else in view: decisions, the code map's pieces, criteria, the plan's text and the log are folded. The map drawing stays only on the page of non-structural plans.
- `wf-report.py` refuses a graph whose straight arrow would cross a box.

## Alternatives considered
- **Mermaid** — free layout and more diagram kinds, but a script loaded from outside and a look the page cannot control.
- **Keep the grids and lighten only the style** — the trial showed the order and the volume were the problem, not only the weight.
- **Let the moderator write SVG** — any shape, nothing checkable, and unescaped model output on the page.

## Consequences
- An architecture that does not fit the three kinds (fan-out over queues, say) is drawn poorly until a new kind exists.
- The moderator places nodes by hand; a refused layout costs a retry.
- A record written in the 0032 shape is refused; none was released.

## Related
- [[0032-plan-review-record]]
- [[0031-plan-gate-is-an-interactive-architecture-review]]
