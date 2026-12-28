---
name: complete
model: sonnet
description: Smart Flow final stage — after verify passes, proposes ADRs, turns repeated failures into lessons, updates the ladder's routing stats, records QA and real-data notes, opens the PR behind the one human gate and archives the cycle.
---

## 1. Project and closing guard
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
python3 ~/.claude/smart-flow/bin/wf_gate.py complete-check --workflow-dir "$WF_DIR" --repo "$PROJECT_PATH"
```

In prose below, `wf-report.py` stands for `python3 ~/.claude/smart-flow/bin/wf-report.py`.

Exit 0: go on (`human_override: true` means the cycle closes on a human exception, not verified; say so in the summary and the PR). Exit 1: show `reason_code` and stop before anything else. Archiving (step 9) runs the same guard; there is no other way around it.

- `REVISION_CHANGED`: the code changed after verify; run `/verify` again.
- `NO_VERIFY`, `VERIFY_RESULT_UNREADABLE`, `VERIFY_INCONSISTENT` or any verify reason (`G2_FAIL`, `QA_SKIPPED`, `CRITERIA_UNTESTED`…): a hard stop even with the autopilot on, one `AskUserQuestion`:
  - **Run /verify again (Recommended)**.
  - **Close without verification**: only with the reason and risks the user writes in Other. Run `python3 ~/.claude/smart-flow/bin/wf_gate.py accept-unverified --workflow-dir "$WF_DIR" --repo "$PROJECT_PATH" --reason "<reason>" --risk "<risk>" [--risk ...]`; it opens a macOS dialog only the user can confirm. Cancelled or timed out is a refusal; try nothing else. Confirmed: run `complete-check` again and go on.
  - **Keep it blocked**: end the turn; nothing is lost.

Never write `exec.override` or `exec.verify` by hand, and never take your own or a subagent's answer as human authorization.

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start complete --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
python3 ~/.claude/smart-flow/bin/wf-report.py show pr --workflow-dir "$WF_DIR" || true
```

`"status":"revising"` is a **re-entry**: the cycle came back through `/implement` and `/verify` to apply the `change` points of the last round. Skip steps 3 to 5, which already ran, and at step 7 the gate records the next round. Any other output is the first pass.

## 2. Cycle summary

From `current.json` and `$WF_DIR/runs/*/result.json`: tasks (S/M/L), total attempts and escalations, final tier per task, verify rounds with verdict, `reason_code`, criteria counts, revision and `human_override`, output tokens per role (dev, g0, g1, g2).

## 3. ADRs

Gather candidates: `adr_candidates` from `$WF_DIR/tot-plan.json` (when the plan used ToT) and each task's `decisions` in the `result.json` files. Run `/adr propose` with them; none, skip. When `docs/adr` is a submodule, `propose` writes `$WF_DIR/adr-candidates.md` and `/pr-open` attaches it to the PR.

Record the proposed ADRs and the lessons as a decision: Write `$WF_DIR/.decision.md`, then run `wf-report.py decision complete --workflow-dir "$WF_DIR" --by orchestrator --text-file "$WF_DIR/.decision.md" || true`.

## 4. Lessons

Read the cycle's `trace.jsonl` files. A finding becomes a lesson when the same `rule_ref` failed in 2 or more attempts, in one task or several: that is what cost an escalation. Propose one line per lesson for `~/.claude/projects/$PROJECT_NAME/lessons.md`, `- [<category>] <rule, imperative> — origin: <rule_ref>, <cycle> — affects: `<glob>``. `affects` lists the globs (backticks, comma-separated) of the code the rule is about, from the files where it failed: agents get only the lessons that overlap their files. Leave it out only when the rule holds for the whole project. A lesson that already is a rule or ADR is not duplicated: suggest strengthening the rule. Ask before writing (with the autopilot on, write).

## 5. Routing

```bash
python3 ~/.claude/smart-flow/bin/routing-stats.py --project "$PROJECT_NAME" --write
```

Show the table and the `tier0` suggestions that changed. `Candidatos a tier menor` is information: show it, never apply it as an override. Show the trial table too when there is one. A `baixar` verdict comes with the `--accept` command: show it for the user to decide, never run it on your own.

## 6. QA script and real data

Write with **Write** to `$WF_DIR/.qa.json` a JSON array of strings: the `UNTESTABLE` criteria of the last verify and the spec's manual QA items (`[]` when none).

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py qa --workflow-dir "$WF_DIR" --file "$WF_DIR/.qa.json" || true
```

With G2 runtime evidence, write a markdown summary of it to `$WF_DIR/.real-data.md` and run `wf-report.py real-data --workflow-dir "$WF_DIR" --file "$WF_DIR/.real-data.md" || true`; without it, `wf-report.py real-data --workflow-dir "$WF_DIR" --not-run || true`.

## 7. Gate `pr`

The gate a person decides on code (ADR 0031). It asks only the points of the diff the user may want changed, never the whole PR, and never reads `gates.json` or `report.json`: the script decides.

Show in 3 to 5 lines what the PR will hold (feature, tasks, proposed ADRs). With `human_override`, the PR body says the cycle was **not** verified, with the reason and the accepted risks. A repo without `remote.origin` has nowhere to open a PR: skip this gate and say so.

### 7a. Diff and candidates

```bash
bash ~/.claude/smart-flow/bin/wf-checkpoint.sh create "$PROJECT_PATH" > "$WF_DIR/pr.tree"
BASE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["exec"]["base_checkpoint"])' "$WF_DIR/current.json")
git -C "$PROJECT_PATH" diff --no-renames "$BASE" "$(cat "$WF_DIR/pr.tree")" > "$WF_DIR/pr.diff"
python3 ~/.claude/smart-flow/bin/wf-report.py built-map --workflow-dir "$WF_DIR" --tree "@$WF_DIR/pr.tree" --repo "$PROJECT_PATH"
```

`built-map` prints the built map (`nodes[]` with `id`, `label`, `built`, `files` and, for planned pieces, `paths`). `{}`, a non-zero exit or `mapa construído indisponível` on stderr means no map points.

Write with **Write** to `$WF_DIR/.gate-pr.candidates.json` the points from the report's `decisions` and the last verify's minor findings (`[]` when none), each anchored in `pr.diff`:

```json
[{"id": "C1", "text": "<the point, one sentence>", "why": "<why the user should look>",
  "anchor": {"path": "<file>", "start": 10, "end": 20},
  "options": [{"id": "ok", "label": "Fine", "consequence": "Goes into the PR"},
              {"id": "change", "label": "Change it", "consequence": "Becomes a task and the cycle goes back to /implement"}],
  "assumed": "ok", "prefers": {"author": "ok"}}]
```

After them, one map point per `built-map` piece whose `built` is `unplanned` or `untouched`, in map order, with ids `M-1`, `M-2`… and the same `options`, `assumed` and `prefers`:
- `unplanned` (files outside the plan): `text` says `<label>` changed without being planned; `anchor.path` is the first of `files`, `start` and `end` the first hunk of that file in `pr.diff`, in new file line numbers (the `+` side of the first `@@` header), the same numbering as the decision points (a removed file: 1 and 1).
- `untouched` (a planned piece the diff never touched): `text` says `<label>` was not built; `anchor.path` is the first of `paths` as it is, `start` and `end` 1.

### 7b. Critic and brief

Spawn `gate-critic` (Agent tool) with the diff `$WF_DIR/pr.diff`, the candidates `$WF_DIR/.gate-pr.candidates.json` and the output `$WF_DIR/.gate-pr.json`. On a re-entry, also say what changed since the last round (the `P*` tasks implemented); it becomes `changes`. Do not summarize the diff in the prompt.

`--tree` goes by file reference and the script reads `base` from `current.json`; it computes the built map itself, so the critic's file never carries one. `mapa construído indisponível` on stderr with exit 0 is only a warning.

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py brief pr --workflow-dir "$WF_DIR" --file "$WF_DIR/.gate-pr.json" --candidates "$WF_DIR/.gate-pr.candidates.json" --tree "@$WF_DIR/pr.tree" --repo "$PROJECT_PATH"
```

Exit 2 with `rodadas esgotadas`: go to 7d. Any other exit 2: send the stderr back to the critic once and run `brief` again; a second refusal goes on without a block, saying "summary unavailable".

### 7c. Ask

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py gate pr --workflow-dir "$WF_DIR"
```

Anything but `skip` is `ask`. Either way read the block with `wf-report.py show pr --workflow-dir "$WF_DIR"`; the full diff stays in `$WF_DIR/pr.diff` for whoever wants it.

- `skip`: print the `text_md` and `Gate pr: passed`, then open the PR (below). If `/pr-open` stops, go on without a PR and say why; `/pr-open` can run later.
- `ask` **with questions**: print the `text_md` and ask one `AskUserQuestion` with the `questions` exactly as `show` gives them (`header`, `question`, `options`, `multiSelect: false`); do not reword, reorder or mark a recommendation. For each answer find the option id by its label and record it:
  ```bash
  python3 ~/.claude/smart-flow/bin/wf-report.py answer pr --workflow-dir "$WF_DIR" --question <question id> --option ok
  ```
  For `change`, first ask the user what to change at that point and wait; the answer becomes the task's `O que fazer`. Write it to `$WF_DIR/.gate-answer.md` and record option and text together: `wf-report.py answer pr --workflow-dir "$WF_DIR" --question <id> --option change --text-file "$WF_DIR/.gate-answer.md"`. Other (free text) replaces `--option` with `--text-file`. Then `show` again: `approved` opens the PR; `revising` goes to "A `change` point" below.
- `ask` **without questions** (empty, or `{"status":"absent"}`): print the `text_md` (or "summary unavailable") and ask "Open this cycle's PR?":
  - **Approve (Recommended)**: `wf-report.py answer pr --workflow-dir "$WF_DIR" --approve`, then open the PR.
  - **Adjust**: the user writes it in Other; Write it to `$WF_DIR/.gate-answer.md`, run `wf-report.py answer pr --workflow-dir "$WF_DIR" --text-file "$WF_DIR/.gate-answer.md"` and go to "A `change` point".
  - **Reject**: `wf-report.py answer pr --workflow-dir "$WF_DIR" --reject` and go on without a PR.
  - With no block there is nothing to record: Approve and Reject go on the same way, Adjust applies the text and repeats from 7a.

Each answer is also a decision: Write it to `$WF_DIR/.decision.md` and run `python3 ~/.claude/smart-flow/bin/wf-report.py decision complete --workflow-dir "$WF_DIR" --by user --text-file "$WF_DIR/.decision.md" || true`.

**Open the PR:** run `/pr-open --from-complete` (it reads the card from `current.json`'s `tracker`). Its last line is the PR URL:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py pr --workflow-dir "$WF_DIR" --url "<URL>" || true
```

If `/pr-open` stops after the user answered (uncommitted changes, say), tell them and repeat this gate once they fix it.

### 7d. Rounds exhausted

`brief` refused a fourth round. Ask: **Approve as is** (open the PR without the gate), **Back to the previous stage** (stage-end as in step 8 with `--status blocked`, then point to `/verify`) or **Abort** (the same stage-end, no PR, no archive). The choice is a `--by user` decision as above.

## 8. Close the report

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` (never interpolate text into shell) and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end complete --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

## 9. Archive

The archive copies `report.json` and `runs/` into the history that the dashboard and routing read, so it comes after `stage-end`. It runs `complete-check` again; if the repo changed since step 1 (a `/pr-open` autofix commit, say), it refuses: run `/verify` again.

```bash
bash ~/.claude/smart-flow/bin/archive-cycle.sh completed "$PROJECT_NAME"
```

"Cycle complete." With a PR, follow it with `/pr-status`; without one, `/pr-open` opens it later. Never commit here.

## A `change` point

Reached only from step 7 with the `pr` block `revising`; steps 8 and 9 do not run. The PR does not open and the cycle goes back to implementation.

1. Turn each answer other than `ok` into a `P<round>.<n>` task (deterministic and idempotent; writes `current.json` and `tasks.md`):
   ```bash
   python3 ~/.claude/smart-flow/bin/wf-report.py reopen pr --workflow-dir "$WF_DIR"
   ```
   Exit 2 because the only adjustment is the free text of the no-questions branch (no anchor to become a task): show it and point to `/fix` with it before `/verify` and `/complete`. Exit 2 with `resposta change sem texto do ajuste em <ids>`: ask what to change for each id, record it with `--option change --text-file` as in 7c and run `reopen pr` again.
2. Write which points went back to `$WF_DIR/.stage-summary.md` and run `stage-end complete --status blocked` with it.
3. End the turn pointing to `/implement` → `/verify` → `/complete`. Back here, `/complete` sees the re-entry (`show pr` is `revising`) and the gate records the next round.
