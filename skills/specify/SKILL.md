---
name: specify
model: sonnet
description: Smart Flow stage 1 — turns the user's description into a business spec grounded in the code, split into phases when the scope is too big, then hands over to /challenge-spec.
---

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

In prose below, `wf-report.py` stands for `python3 ~/.claude/smart-flow/bin/wf-report.py`.

## 2. Flow state

- **`spec.md` exists** (a flow is running): ask "A flow is already running in **PROJECT_NAME**. Continue (`/status`) or Reset?". Continue ends here and points to `/status`. Reset, only after the user's OK: `python3 ~/.claude/smart-flow/bin/wf-report.py reset --workflow-dir "$WF_DIR" || true` (it needs `current.json`), then delete `spec.md`, `plan.md`, `tasks.md` and `current.json` and go on.
- **`phases.md` exists without `spec.md`**: take the first `[ ]` phase and say "Continuing with **Phase N: <name>**."
- **Nothing exists**: go on.

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh start specify "$PROJECT_NAME" "$PROJECT_PATH"
```

Keep the output as `STEP_START_TS`.

## 3. Read the starting point

The spec must describe the real project, not an abstraction; planning is `/plan`'s job.

1. The project's `CLAUDE.md` and `DESIGN.md`, when present. If `.map/index.md` exists in the repo or a folder above (never below), read it and the relevant notes before searching; a note marked STALE needs its anchors checked. The map describes `origin/development`: the branch diff sits on top.
2. The folders the feature most likely touches, and the code it changes when it changes something that exists.

## 4. Scope

Split into phases when any of these holds: 3 or more technical domains, more than 10 tasks, independent features that could ship apart, or a clear sequence that cuts the work. Then show the proposed phases and wait for the user's OK (with the autopilot on, go ahead), write `$WF_DIR/phases.md` and spec only Phase 1:

```markdown
# Phases: <feature>

- [ ] Phase 1: <name> — <one line>
- [ ] Phase 2: <name> — <one line>
```

## 5. Spec

Write `$WF_DIR/spec.md`: complete and assertive, concise bullets, up to 7 per section.

```markdown
# Spec: <feature> [Phase N: <name>]

## Current state
- <what exists that matters, the components it touches or reuses, or "Greenfield">

## Context
- <real, relevant context>

## Goal
- <bullet>

## Business rules
- <one bullet per rule>

## Watch out
- <real risks, dependencies, constraints>

## Acceptance criteria
- [ ] <specific, verifiable criterion>

## Out of scope
- <what will not be done>
```

## 6. Close the stage

```bash
python3 ~/.claude/smart-flow/bin/wf_gate.py spec-size --workflow-dir "$WF_DIR" || true
```

A `level` of `warn`: show its `message` to the user with the spec summary. It is a warning: go on, and do not split or cut the spec because of it.

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh end specify "$PROJECT_NAME" "$PROJECT_PATH"
```

`capture-metrics.sh` may already have written a `current.json` holding only `phases` and `status`. Create it, or fill in the fields it lacks without touching `phases`, and when you created it run the `end` above again so the specify phase is recorded:

```json
{"feature": "<2 to 4 words, with 'Phase N' when split>", "project": "<PROJECT_NAME>", "project_path": "<PROJECT_PATH>",
 "start_date": "<STEP_START_TS>", "end_date": null, "status": "specifying", "tokens_used": 0,
 "blockers": [], "tags": [], "phases": {}, "tasks": {"total": 0, "completed": 0, "current_task_id": null, "items": []}, "backtracks": []}
```

Never write `tokens_used` or `_sessions`: `track-tokens.py` owns them.

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start specify --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

A split into phases is a decision: Write it to `$WF_DIR/.decision.md` and run `wf-report.py decision specify --workflow-dir "$WF_DIR" --by orchestrator --text-file "$WF_DIR/.decision.md" || true`.

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` (never interpolate text into shell) and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end specify --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

Show the spec in 3 to 5 lines and run `/challenge-spec` without asking. If the user skips it and runs `/plan`, `/plan` approves the spec.
