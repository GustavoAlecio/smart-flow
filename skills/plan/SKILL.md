---
name: plan
model: opus
description: Smart Flow stage 2 — writes the technical plan for the approved spec, grounded in the code, and passes the plan gate on its own with an architecture map.
---

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

In prose below, `wf-report.py` stands for `python3 ~/.claude/smart-flow/bin/wf-report.py`.

Read `$WF_DIR/spec.md` (missing: ask for `/specify` first) and `$WF_DIR/current.json`. Set `status` to `"spec_approved"` in `current.json`: reaching `/plan` approves the spec.

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh start plan "$PROJECT_NAME" "$PROJECT_PATH"
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start plan --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

## 2. Read the code first

Never plan in a vacuum.

1. The project's `CLAUDE.md` and `DESIGN.md`, when present. If `.map/index.md` exists in the repo or a folder above (never below), read it and the relevant notes before searching; a note marked STALE needs its anchors checked. The map describes `origin/development`: the branch diff sits on top.
2. The files the spec's "Current state" names, and the key files around them: patterns, abstractions, conventions.
3. What already exists that the feature can reuse. Search before proposing anything new.
4. The contracts the feature touches: APIs, models, interfaces.
5. The repo's `.claude/rules/` that match the likely paths, and `python3 ~/.claude/smart-flow/bin/adr-index.py match "$PROJECT_PATH" <likely files>`. An `accepted` ADR binds the plan; going against one means proposing `/adr supersede`.
6. `~/.claude/projects/$PROJECT_NAME/lessons.md`, when present: `python3 ~/.claude/smart-flow/bin/adr-index.py lessons <lessons.md> <likely files>` prints the ones that apply; they are constraints of the plan.

## 3. Check the spec against the code

If the spec assumes something the code does not have, misses a rule the code makes obvious, or has a criterion the code makes infeasible: fix `spec.md`, say what changed in one line per gap, and record it as a decision (Write `$WF_DIR/.decision.md`, then `wf-report.py decision plan --workflow-dir "$WF_DIR" --by orchestrator --text-file "$WF_DIR/.decision.md" || true`). A gap that changes what will be delivered, not how, is a hard stop: ask the user with one `AskUserQuestion` before going on.

## 4. Tree of Thoughts

Use the `tot-plan` workflow instead of planning alone when any of these holds: the user passed `--tot`; a contract changes (API, gRPC, WebSocket, schema, event) or a module or package is new; more than 8 files are touched; the spec asks for a structural decision worth an ADR (state, cache, real-time sync, navigation).

Announce it in one line ("Plan via ToT: <reason>"). Write the args with **Write** to `$WF_DIR/tot-plan-args.json` and run in the background (`run_in_background: true`):

```json
{ "project_path": "<PROJECT_PATH>", "spec_path": "<WF_DIR>/spec.md", "plan_path": "<WF_DIR>/plan.md",
  "rules_dir": ".claude/rules", "adr_dir": "docs/adr", "lessons_path": "<when present>" }
```

```bash
bash ~/.claude/smart-flow/bin/wf-run.sh tot-plan --args-file "$WF_DIR/tot-plan-args.json" --out "$WF_DIR/tot-plan.json"
```

A non-zero exit: show the end of stderr and plan alone (section 5). Otherwise show in up to 5 lines the winner and its score per angle (and `tie_break`), each judge's pick with claims checked and refuted, `same_winner` and the largest `total_spread`, grafts applied and suggested, the `synthesis_review` problems (say it when `fixed` is `false`: they are still in the plan), and the reason when `degraded`. Check that `plan.md` follows the template below and go to section 6.

## 5. Write the plan

Write `$WF_DIR/plan.md` in this format, at most 5 items per section:

```markdown
# Plan: <feature>

## Overview
<1 or 2 sentences on the approach>

## Reused components
- <existing component> — <how it is used>

## Impacted files
| File | Action | Why |
|---------|------|--------|
| path/file.ts | create/edit/remove | why |

## Contract changes
- <APIs, schemas, types — or "None">

## Breaking changes
- <or "None">

## Execution order
1. <step>

## Risks
- <risk>: <mitigation>

## Test strategy (TDD)
| Acceptance criterion | Test | File |
|--------------------|-------|---------|
| <from the spec> | <describe/it> | <path> |

## Decisions
- <decision> — follows [[NNNN-adr]] | new (ADR candidate): <alternatives dropped>
```

Keep the section names: `/tasks` and the agents look them up. The test paths become the tasks' `tests` and G0 runs them literally, so use real paths relative to the repo.

## 6. Close the stage

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh end plan "$PROJECT_NAME" "$PROJECT_PATH"
```

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` (never interpolate text into shell) and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end plan --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

## 7. Gate `plan`

The brief records the design and asks nothing on its own. Whether the user reviews it is `plan_review` in `~/.claude/workflow/gates.json` (ADR 0031): `always` by default, `structural` only for a structural plan, `info` never. The approved map and decisions are the contract G1 checks in `/verify`, and what `/complete` compares the built code against.

Write with **Write** to `$WF_DIR/.gate-plan.json`:

```json
{"summary": "<the design in 1 or 2 sentences>", "artifact": "plan.md", "structural": false,
 "risks": [{"id": "R1", "text": "<risk and mitigation, one sentence>", "source": "author"}],
 "map": {"summary": "<the design in one sentence>",
  "nodes": [{"id": "n1", "label": "<piece>", "state": "new", "note": "<its role>", "paths": ["bin/x.py"]}],
  "edges": [{"from": "n1", "to": "n2", "label": "<what flows>"}],
  "approaches": [{"id": "a1", "label": "<way to do it>", "text": "<how>", "chosen": true}],
  "gains": ["<what the chosen way gains>"], "costs": ["<what it gives up>"],
  "ignore": ["tests/**"]}}
```

- Up to 3 risks. Each choice the spec left open (`challenge.open` in `current.json`) that the code did not settle is one of them, first: `source: "challenger:<id>"`, the text says what was assumed and the other reading. No `questions`: each choice the plan makes on its own is a decision (section 3).
- `structural` is `true` when "Contract changes" or "Breaking changes" has a row, or the plan adds a module, package, service, external dependency, storage or infrastructure piece; otherwise `false`.
- `map` only when "Impacted files" has a row, built from the current `plan.md`. Up to 8 `nodes`, one per piece of the design in product language, not one per file. `state` is `new`, `changed` or `existing`; `new` and `changed` carry 1 to 6 `paths`, globs relative to the repo root that match that piece's files in the table (`*` stops at `/`, `**` crosses it, `x/` is the folder; no `./`, `..` or `\`). Ids are unique and never start with `unplanned:`. Labels up to 32 characters and never a path, class or file name (`brief` refuses a `/`), notes up to 80, edge labels up to 60, globs up to 120.
- `approaches`: the chosen one plus up to two dropped from "Decisions", exactly one `chosen`; `gains` and `costs` up to 3 each. `ignore` lists tests, fixtures and generated files that are no piece.

### Review record (`structural` plans only)

A plan marked `structural` is argued before the user sees it (ADR 0032); any other plan skips this block and every `--ata` below.

1. Start three `plan-opponent` agents in one message, one per lens (`engineering`, `operations`, `product`). Each prompt carries the repo path, the paths of `spec.md` and `plan.md`, the lens, the stack, the `.map/index.md` path when there is one, and whether code of this cycle already exists. Do not add your own reasoning or defense of the plan.
2. Start one `plan-moderator` with the same paths, the three reports verbatim, `challenge.open` from `current.json` verbatim (when present) and the output path `$WF_DIR/.gate-ata.json`.

Then record the brief with the review record:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py brief plan --workflow-dir "$WF_DIR" --file "$WF_DIR/.gate-plan.json" --ata "$WF_DIR/.gate-ata.json"
```

A refusal whose stderr starts with `wf-report: ata` goes back to `plan-moderator` once, with the stderr; on a second one, drop `--ata` and say "review record unavailable".

Exit 2: fix the field the stderr names and run it once more. On a second refusal whose stderr starts with `wf-report: map`, run it a third time without the map and say "map unavailable":

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py brief plan --workflow-dir "$WF_DIR" --file "$WF_DIR/.gate-plan.json" --drop-map
```

Any other second refusal: go on without a block and say "summary unavailable".

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py gate plan --workflow-dir "$WF_DIR"
```

The review page is the same in both branches; only its status changes. Build it and publish it as an artifact: the first time with the `publish_files` tool of the artifacts server (title `Arquitetura: <feature>`, icon `map`), afterwards as a republish of the slug saved in `$WF_DIR/.plan-review.json` (`{"slug": ..., "version": ...}`, rewritten after every publish). Without the artifacts server, skip publishing and say "review page unavailable"; the `ask` branch then runs in chat on the `show plan` text.

```bash
python3 ~/.claude/smart-flow/bin/plan-review-page.py --workflow-dir "$WF_DIR" --out "$WF_DIR/plan-review.html" --status <open|info>
```

- `skip`: build the page with `--status info`, publish it, print the summary in 3 to 5 lines, the link and `Gate plan: passed`, set `status` to `"plan_approved"` in `current.json` and run `/tasks`.
- `ask`: build the page with `--status open`, publish it and give the link with one line: comment on any diagram, question, piece, criterion or risk on the page, or ask here. Then review it with the user, as many turns as they want:
  - Read the page's comments with the artifacts server's comment tools and the user's messages. Answer each one where it was made: explain the piece, the trade-off and the code it touches (read the code, never answer from memory), and say plainly when you disagree.
  - With a review record, ask whether the diagrams match what the user expects of the architecture, then its `questions`: each one answered differently from the plan is a change.
  - Without a review record, ask about each choice in `challenge.open` that is still open, with the assumed reading first. The answer is a decision; one that differs from what was assumed is a change to `spec.md` and `plan.md`.
  - When comments change the design or a criterion, gather what was agreed in one round: Write it to `$WF_DIR/.gate-answer.md` and run `wf-report.py answer plan --workflow-dir "$WF_DIR" --text-file "$WF_DIR/.gate-answer.md"` (the block goes to `revising`), apply it to `plan.md` (to `spec.md` for a criterion, then note it in the plan's "Decisions"), rebuild the brief file with `"changes": ["<what changed>"]`, run `plan-moderator` again with the previous `.gate-ata.json` and the changes (no new opponents), run `brief` with `--ata` and republish the page. When `brief` refuses with `rodadas esgotadas`, stop changing and go to the question below.
  - When the user signals they are done, or has nothing left open, ask one `AskUserQuestion`, "Plan approved for tasks?". With a review record, list the conditions of its `fixes` and decisions in the question: approving accepts them, so before `--approve` write each into `plan.md` ("Decisions" or "Risks") and record it as a decision, which is what G1 checks:
    - **Approve (Recommended)**: `wf-report.py answer plan --workflow-dir "$WF_DIR" --approve`, rebuild the page with `--status approved` and republish it, set `status` to `"plan_approved"` and run `/tasks`.
    - **Keep reviewing**: back to the comments.
    - **Reject**: `wf-report.py answer plan --workflow-dir "$WF_DIR" --reject`, run `stage-end plan --status blocked` with the same `--summary-file` and stop.

  Each change agreed in the review and the final answer are decisions: Write each to `$WF_DIR/.decision.md` and run `python3 ~/.claude/smart-flow/bin/wf-report.py decision plan --workflow-dir "$WF_DIR" --by user --text-file "$WF_DIR/.decision.md" || true`. Resolve each comment once it is answered or applied.
