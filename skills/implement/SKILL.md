---
name: implement
model: opus
description: Smart Flow stage 4 — runs the tasks through the smart-implement workflow, with the model ladder (haiku→sonnet→opus→fable) and the G0/G1 gates on every task.
---

This skill writes no code: it prepares the args, starts `smart-implement` and handles the result. The `dev-implementer` agents write the code, at the tier the ladder picks.

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

Read `$WF_DIR/plan.md`, `tasks.md` and `current.json`; name the stage to run when one is missing. Then check the tasks (ladder fields, Red-only, tests no task creates):

```bash
python3 ~/.claude/smart-flow/bin/wf_gate.py tasks-check --workflow-dir "$WF_DIR" --repo "$PROJECT_PATH"
```

Exit 1: show the errors, point to `/tasks` and stop; G0 would fail them by construction.

## 2. Stack and harness

```bash
python3 ~/.claude/smart-flow/bin/stacks.py resolve --repo "$PROJECT_PATH" --affects <every affects of the tasks>
python3 ~/.claude/smart-flow/bin/stacks.py show <stack>
```

`resolve` picks the profile by its `detect` file (and `detect_regex`) at the package most `affects` fall in, over native and user profiles; `show` prints `{"origin", "profile"}`: the profile to run is `profile`. Exit 3 from either: show stderr and stop, nothing runs without G0. For a user profile not validated or changed, tell the user to run `python3 ~/.claude/smart-flow/bin/stack-validate.py <stack> --project "$PROJECT_PATH"` in their own terminal: never run it, answer its prompt or write its record yourself.

```bash
python3 ~/.claude/smart-flow/bin/harness-audit.py --repo "$PROJECT_PATH" --stack <stack> --phase kickoff --text
```

It runs the G0 commands on a control file and checks the SDK, dependencies, codegen, submodules and the profile against the repo.
- **FAIL (critical)**: stop, show the findings and offer `--fix`; run it only with the user's OK, then audit again.
- **major**: one line each, go on. A submodule holding `adr_dir` away from its recorded commit deserves a highlight: the ADRs read are not this branch's.
- An environment failure that slips past the audit and shows up in G0 becomes a new check in `harness-audit.py`, not a lesson.

## 3. Prepare the run

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh start implement "$PROJECT_NAME" "$PROJECT_PATH"
RUN_ID="impl-$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="$WF_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR"
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start implement --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

Base checkpoint: reuse `current.json.exec.checkpoint` when present (a resumed run); otherwise run `bash ~/.claude/smart-flow/bin/wf-checkpoint.sh create "$PROJECT_PATH"` and store it in both `exec.checkpoint` and `exec.base_checkpoint` (verify diffs the whole cycle from the base).

Write the stack profile, with this run's overrides (for example `autofix: []` in a repo that is not formatted), to `$RUN_DIR/stack.json`: G0 reads it through `--profile`. Set `status` to `"implementing"`.

## 4. Start the workflow

Write the args with **Write** to `$RUN_DIR/args.json` and run in the background (`run_in_background: true`):

```json
{"project_path": "<PROJECT_PATH>", "workflow_dir": "<WF_DIR>", "run_dir": "<RUN_DIR>",
 "stack_name": "flutter", "stack": {"...": "the profile"}, "checkpoint": "<exec.checkpoint>",
 "plan_path": "<WF_DIR>/plan.md", "spec_path": "<WF_DIR>/spec.md", "lessons_path": "<when present>",
 "tasks": ["every item not done, in tasks.md order, with id/title/description/complexity/risk/tier0/tier/attempts/tests/affects and red_exempt when present"],
 "max_attempts": 5, "per_tier": 2}
```

```bash
python3 ~/.claude/smart-flow/bin/routing-stats.py --project "$PROJECT_NAME" --draw "$RUN_DIR/args.json"
```

The draw marks about 2 in 10 tasks with `trial`: they start one tier below `tier0`, and a failure there goes back to `tier0` with its full ladder. Never pick, add or remove a `trial` yourself: a chosen sample measures nothing. An error here never stops the run.

```bash
bash ~/.claude/smart-flow/bin/wf-run.sh smart-implement --args-file "$RUN_DIR/args.json"
```

The runner runs the workflow outside the Workflow tool: agents are Agent SDK sessions in `auto` mode (`acceptEdits` on an account without it), G0 and the rollback are plain commands. Say in one line "Running `smart-implement` (N tasks, run `<RUN_ID>`); follow it in the app or `$RUN_DIR/events.jsonl`.", naming the drawn tasks, and end the turn.

## 5. The result

A non-zero exit is the runner failing, not the ladder: show the end of stderr and stop without persisting. On exit 0:

```bash
python3 ~/.claude/smart-flow/bin/wf-event.py persist --run-dir "$RUN_DIR" --workflow-dir "$WF_DIR" --result-file "$RUN_DIR/workflow-result.json"
python3 ~/.claude/smart-flow/bin/wf-report.py import-run implement --workflow-dir "$WF_DIR" --run-dir "$RUN_DIR" || true
bash ~/.claude/smart-flow/bin/capture-metrics.sh end implement "$PROJECT_NAME" "$PROJECT_PATH"
```

Tick `[x]` in `tasks.md` for the `done` tasks and show one row per task: complexity, `tier0 → final`, attempts, status, and `trial` with its tier when drawn; then escalations and output tokens.

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` and run (add `--status blocked` on `backtrack` or `blocked`):

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end implement --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

Backtracks and blockers come in through `import-run`; use `decision` only for your own choices.

- **done**: `status: "implemented"`, then `/verify` (with the autopilot off, offer it first).
- **backtrack**: the implementer found the plan infeasible at `blocked_task`. Show the `reason`, propose the change to `plan.md` (and `spec.md` if needed) and ask, a hard stop even with the autopilot on: "Apply the change (Recommended)", "Adjust", "Reject". Approved: record it in `backtracks` and run `/implement` again; it resumes from the pending tasks.
- **blocked** with `reason` `stopped`: someone stopped the run; there is no diagnosis. Say which tasks were done; `/implement` resumes from the pending ones.
- **blocked**: the ladder ran out, the same failure repeated across tiers, or a gate broke. Show the `reason` and the `diagnosis` hypotheses by confidence (lens, hypothesis, evidence, action). Hard stop: ask between fixing the spec (`/challenge-spec`), replanning (`/plan`), fixing the environment and resuming (`/implement`), or taking the task by hand.

Never implement a task in the main context to speed things up: it bypasses the ladder and the telemetry. Never commit; the checkpoint is a tree object, not a commit.
