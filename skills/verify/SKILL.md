---
name: verify
model: opus
description: Smart Flow stage 5 — G1 architecture review of the whole cycle plus G2 QA (acceptance criteria, tests, the running app) through the smart-verify workflow; a failure re-enters the ladder on its own.
---

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

Read `current.json`, `spec.md`, `plan.md` and `tasks.md`. Pending tasks: "Run `/implement` first." No `exec.base_checkpoint`: the cycle did not go through `/implement`; stop and say so. Use the same stack profile as `/implement` (`stacks.py resolve` then `show`, as its step 2 says).

## 2. Prepare the run

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh start verify "$PROJECT_NAME" "$PROJECT_PATH"
RUN_ID="verify-$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="$WF_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR"
bash ~/.claude/smart-flow/bin/wf-checkpoint.sh create "$PROJECT_PATH" > "$RUN_DIR/revision-start.tree"
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start verify --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

`revision-start.tree` is the tree being judged. `persist` compares it with the tree at the end: if the repo changed meanwhile the result drops to `unverified` (`REVISION_CHANGED`). Do not edit the repo between starting the run and `persist`.

```bash
python3 ~/.claude/smart-flow/bin/harness-audit.py --repo "$PROJECT_PATH" --stack <stack> --phase verify --quick --text
```

- **FAIL**: do not start; G2 would come back `inconclusive` and burn a round. Show the findings. A disconnected device: ask the user to connect it and wait. `G2-PLATFORM`: the profile's fixed `g2_device` does not fit this repo (use `auto`), the user's call. `--fix` only with their OK.
- **major**: show it and go on.

With `g2_device: "auto"`, list the runtime targets (one per app and platform folder with a connected device) and pass them as `stack.g2_targets`; G2 checks all of them. An empty list with the audit passing means a repo without a runnable app: G2 stays with the tests. `G2-TARGET-SKIP` (minor): show it and go on.

```bash
python3 ~/.claude/smart-flow/bin/harness-audit.py --repo "$PROJECT_PATH" --stack <stack> --g2-targets
```

## 3. Start the workflow

The workflow runs in steps, each only after the one before it accepts the tree:

| Step | What | Run by | Rerun |
|---|---|---|---|
| 1-2 Static | analyze of the cycle diff and the suite of every touched package (`gate_g0.py --no-fix --suite`) | script | always (free) |
| 3 G1 | conformance with the approved plan map and decisions, plus the stack lenses | agents | only reviewers that have not approved this tree; after a reentry, only the delta |
| 4 Runtime | each target's app goes up (`g2-launch.sh`); the launch command is resolved once and cached | script | only targets that failed, once |
| 5 G2 | acceptance criteria against the static evidence and the running apps | agent | only criteria not yet PASS on this tree |

A failure at 1, 2, 3, a target that does not compile at 4 (`G2-BUILD-FAIL`) or a FAIL at 5 reenters the ladder and the next round starts again at 1. An environment failure at 4 never reenters: that target's criteria come back UNTESTABLE. What passed is kept in `$WF_DIR/verify-cache.json` by tree, so running `/verify` again on the same code repeats only what did not pass.

Write the stack profile, with this run's overrides, to `$RUN_DIR/stack.json` (the static step reads it through `--profile`). Write the args with **Write** to `$RUN_DIR/args.json` and run in the background (`run_in_background: true`):

```json
{"project_path": "<PROJECT_PATH>", "workflow_dir": "<WF_DIR>", "run_dir": "<RUN_DIR>",
 "stack_name": "flutter", "stack": {"...": "the profile"},
 "base_checkpoint": "<exec.base_checkpoint>", "checkpoint": "<exec.checkpoint>",
 "revision_start": "@<RUN_DIR>/revision-start.tree",
 "plan_path": "<WF_DIR>/plan.md", "spec_path": "<WF_DIR>/spec.md", "lessons_path": "<when present>",
 "tasks": ["every tasks.items entry, with tier/tier0/trial/attempts/files_changed/tests/affects"],
 "max_rounds": 2, "max_attempts": 5, "per_tier": 2}
```

```bash
bash ~/.claude/smart-flow/bin/wf-run.sh smart-verify --args-file "$RUN_DIR/args.json"
```

A re-entry runs `smart-implement` in the same process. Say it in one line and end the turn.

## 4. The result

A non-zero exit is the runner failing: show the end of stderr and stop without persisting. On exit 0, never edit `status`, `reason` or `decision` in the result. `persist` binds the result to the revision and writes `exec.verify`; the status that counts is the persisted one:

```bash
python3 ~/.claude/smart-flow/bin/wf-event.py persist --run-dir "$RUN_DIR" --workflow-dir "$WF_DIR" --result-file "$RUN_DIR/workflow-result.json"
python3 ~/.claude/smart-flow/bin/wf-report.py import-run verify --workflow-dir "$WF_DIR" --run-dir "$RUN_DIR" || true
bash ~/.claude/smart-flow/bin/capture-metrics.sh end verify "$PROJECT_NAME" "$PROJECT_PATH"
```

The decision is code (`decide` in `smart-verify.js`, fail-closed); you only report it. `verified` needs the static step `pass`, every G1 reviewer `pass`, G2 `pass`, at least one criterion PASS with evidence, no FAIL, PARTIAL or UNTESTABLE, and no critical or major finding.

```markdown
## Verify — <status> · <decision.reason_code> (rounds: N)
Criteria: X PASS · Y FAIL · Z PARTIAL · W UNTESTABLE · revision <decision.revision_id[:12]>
### Static   (verdict, blocking findings)
### G1 — conformance and architecture   (reviewer, verdict, cached, blocking findings)
### Deviations from the plan   (decision, what changed, justification; each is an ADR candidate for /complete)
### Runtime targets   (app, platform, device, up or env_failed + log)
### G2 — acceptance criteria   (criterion, status, evidence)
### Re-entries   (r1: T2, V1 → done, T2 sonnet→opus)
```

- **verified**: tick the PASS criteria `[x]` in `spec.md`, then `/complete` (with the autopilot off, offer it first).
- **unverified**: show `decision.reasons` and what each needs. `QA_SKIPPED`, `CRITERIA_UNTESTED`, `NO_POSITIVE_EVIDENCE`: human QA of the listed criteria; a criterion UNTESTABLE because its target did not go up is an environment problem (show the target's log), and running `/verify` again after fixing it repeats only that target and those criteria. Never offer a rerun for a criterion no automation can reach (a native sheet, a real account): ask for the human's evidence or acceptance instead. `G2_INCONCLUSIVE`, `G1_INCONCLUSIVE`: fix the environment (device, backend, credential) and run again. `STATIC_FAIL`, `G1_PENDING`, `RUNTIME_BUILD_FAIL`, `G2_PENDING` with rounds exhausted: the earlier step still rejects the tree; the later ones never ran on it. `G2_MALFORMED`, `NO_CRITERIA`: QA returned no valid criteria, run again. `G2_FAIL`, `G1_FAIL`, `CRITERIA_FAILED` without findings: the gate failed without saying where, run again or investigate. `REVISION_CHANGED`, `REVISION_UNBOUND`: the repo changed during verify, run again. Tick nothing. Hard stop even with the autopilot on: ask between running `/verify` again and going to `/complete`, which then closes only with a human exception.
- **blocked** or **backtrack**: as in `/implement`, always as a hard stop.

List minor and nit findings at the end as non-blocking, with no task.

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` and run (add `--status blocked` for anything but `verified`):

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end verify --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```
