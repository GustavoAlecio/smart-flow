# Changelog

## v0.4.1 (2026-12-28)

### Fixes

- verify: keep dart-define secrets out of the launch cache (b106e0e)

## v0.4.0 (2026-12-28)

### Features

- workflows: stop the dev on a plan that breaks a rule or ADR, judge plans at medium effort (f5b95d7)
- runner: move to agent SDK 0.3.358 and the 5.6 models (b68fffb)
- ladder: try one tier below on a random 2 in 10 tasks (d1ada29)
- workflows: blind the ToT judges, review grafts and scope lessons (cd5d4e1)
- gates: require a test of the task to fail on the previous code (b9b99af)

### Fixes

- runner: report a stopped run as stopped and keep it out of the ladder stats (fb214a4)
- stacks: split affects glued in one argument and survive long paths (643a32e)
- eval: replay each case in its own repo with production permissions (eca7402)
- runner: keep an answer delivered with unchecked auto mode calls (cb4352e)
- runner: run haiku on a model that supports auto mode (1d01eae)
- ladder: return rejected trials to their tier and settle bands properly (9acab59)
- gates: keep the red proof from leaking into the tree or hiding a killed run (816c2cc)
- checkpoint: do not miss a same-size edit made as the index is written (8cee07e)

## v0.3.0 (2026-12-27)

### Features

- setup: /setup for repo readiness and stack-agnostic reviewers (c84c9e7)
- gates: warn when a spec phase is too big to review (37c7b0e)
- plan: read the plan review record through diagrams (ccb8920)
- plan: argue structural plans and show the review record on the gate page (3bca374)

### Fixes

- setup: match JSON manifests by their top-level name (eef8e05)
- setup: keep other projects' profiles and check the PR remote with gh (854248d)
- plan: keep the review page readable in folds and long self messages (3357e2f)

## v0.2.0 (2026-12-23)

### Features

- stacks: local stack profiles approved by a validator (cee46d5)
- plan: review page as a briefing with a lane map of the pieces (2d5c9c5)

### Fixes

- eval: load stack profiles from the installed smart-flow directory (8e91f44)

## v0.1.0 (2026-12-17)

### Breaking changes

- only the pr gate asks; skills and agents rewritten in English (b0d9cfd)

### Features

- release: version and changelog from conventional commits, without third-party actions (8a63b22)
- workflows: verify in steps and an interactive architecture review at the plan gate (cd6d74b)
- workflows: pre-approve stack commands, scope reviewers and log events from the workflow (d066657)
- install as a standalone repo under ~/.claude/smart-flow (3f96929)
- engine: run Smart Flow workflows outside the Workflow tool (535a470)
- engine: replay eval suite for smart-implement (9faf064)
- app: architecture map drawn on the plan and pr gates (7bc0977)
- gates: architecture map on the plan gate and built map on the pr gate (d45118d)
- gates: ask the open decisions instead of approving the document (a6b5b94)
- plan: audit ToT judges and fix candidate scoring (2942a32)
- verify: detect the G2 runtime targets per Flutter app instead of a fixed device (0324d24)
- smart-flow: verified and completed only with evidence for the delivered tree (0f28b66)
- tracker: per-org tracker for Azure DevOps, Jira and Linear (651d559)
- terminal sessions in the app, /app handoff and side questions (ce686d9)
- skills: close the cycle with QA, real data and a PR gate in /complete (1742bf2)
- skills: gates as AskUserQuestion with Aprovar, Ajustar, Rejeitar (2d404c0)
- smart-flow: deterministic gates and session id in the env (6d6a1ab)
- smart-flow: cycle report written by wf-report.py (80faf68)
- bin: routing-stats --write persists per-band stats (e5034b4)
- skills: manual kickoff without a tracker and structured task descriptions (9791d13)
- skills: single project-name rule from get-project.sh across skills (10ae4f6)
- engine: headless session engine extracted from the web server (17b1eff)
- smart-flow: findings in trace, attempt-tagged events, atomic persist (5899d8e)
- smart-flow: model-escalation ladder with deterministic and LLM gates (98ef4b5)
- sync with current setup — react agents, ADO flow, orcamento, updated skills (750f3d4)

### Fixes

- verify: anchor cached criteria to the spec and reenter on compile errors at launch (321b966)
- verify: review findings on the verify steps and the plan review (2e40616)
- stacks: match sdk: flutter with a trailing comment or in flow form (452612f)
- stacks: tell flutter from dart-package by the pubspec content (372ef46)
- tot-plan: point the planners at the plan template, not the gate (a8148c5)
- stacks: describe the python-uv G2 runtime generically (4d04f0e)
- runner: run built-in agents without an agent file (6fe0faa)
- runner: read agent bodies from ~/.claude/agents (44065cb)
- app: close behavior gaps left by the screen refactor (4dd932a)
- routing: ignore verify runs when aggregating tier0 stats (3ae819c)
- implement: tell the rollback agent the checkpoint diff is the failed attempt (2b15cd7)
- complete: finish the cycle without a PR when there is no origin or /pr-open stops in auto mode (a4995a3)
- smart-flow: session id from the environment, progressive cycle identity and Go support (2db6ff6)
- bin: archive keeps phases.md and to-slug transliterates accents (4460ae9)
- smart-flow: pass checkpoints by file reference, never relayed shas (bbcf6da)
- smart-flow: skip_g2 leaves UI QA to a human (40ac0e1)
- smart-flow: stale checkpoints and silent dev agents (a68b467)
