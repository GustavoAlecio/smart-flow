---
name: tasks
model: sonnet
description: Smart Flow stage 3 — splits the approved plan into ordered, atomic tasks that the model ladder and G0 can run, and passes the tasks gate on its own.
---

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

In prose below, `wf-report.py` stands for `python3 ~/.claude/smart-flow/bin/wf-report.py`.

Read `$WF_DIR/plan.md` (missing: ask for `/plan` first) and `$WF_DIR/current.json`; not `spec.md`, the plan carries what is needed. Over 200 lines, read only "Overview", "Impacted files", "Execution order" and "Test strategy (TDD)". Set `status` to `"plan_approved"`: reaching `/tasks` approves the plan.

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh start tasks "$PROJECT_NAME" "$PROJECT_PATH"
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start tasks --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

## 2. Split

One responsibility per task, ordered by dependency (infra, feature, tests); `depends_on` lists the earlier ids a task needs. Each task ends with its tests green: G0 runs them and fails a red one. TDD happens inside the task. Never a Red-only task followed by one that makes it pass: merge them. A test-only task is valid when its test passes at its end (regression of a fixed bug, coverage of existing code).

Each task in `current.json` carries every field below; `/implement` refuses a task without them.

- `complexity`: `S` (1 file, local change), `M` (2 or 3 files, some integration), `L` (4 or more files, several dependencies), from "Impacted files".
- `risk`: `high` when it touches a contract (API, gRPC, WebSocket, schema), shared or real-time state, auth or billing, a migration, or code an ADR cites; else `low`.
- `tier0`: `S→haiku`, `M→sonnet`, `L→opus`, one step up for `risk: high` (at most `opus`). `overrides["<S|M|L>:<low|high>"].tier0` in `~/.claude/projects/$PROJECT_NAME/routing.json` wins: say when it applies. `tier` starts equal to `tier0`; only the ladder changes it.
- `affects`: the paths or globs the task may touch, from "Impacted files". G1 and the ADR match read it.
- `tests`: the task's test files from "Test strategy (TDD)", relative to the repo; G0 runs exactly these. A new test must be in the `affects` of this task or an earlier one. No applicable test: `[]`.
- `red_exempt`: only when the task preserves behaviour (refactor, move, rename) and adds or changes tests; the reason, one sentence. G0 reverts the task's production code and fails the task when every new or changed test still passes there; this field turns that into a `minor`. Leave it out otherwise: a feature or a bug fix is never exempt, and a test-only task needs no exemption.
- `description`: self-contained (the implementer reads the plan, not this conversation), exactly these 4 blocks in this order, separated by a blank line. The labels are a contract with `wf_gate.py` and the app; write them as they are:
  - `**Contexto:**` 1 or 2 lines pointing at the plan or spec section.
  - `**O que fazer:**` and bullets: what changes, where.
  - `**Testes:**` and bullets: the test files, or the command when there is no new test.
  - `**Concluído quando:**` and bullets anyone can check.

  The app renders only paragraphs, `- ` bullets at column 0, `**bold**` and single-backtick `code`: no nesting, numbered lists, fences, headings, tables or links.

```json
"tasks": {"total": 1, "completed": 0, "current_task_id": null, "items": [
  {"id": "T1", "title": "<title>",
   "description": "**Contexto:** Passo 2 do plano.\n\n**O que fazer:**\n- Criar `lib/x.dart`\n\n**Testes:**\n- `test/x_test.dart`\n\n**Concluído quando:**\n- `flutter analyze` limpo",
   "complexity": "S", "risk": "low", "tier0": "haiku", "tier": "haiku", "attempts": 0,
   "affects": ["lib/x.dart"], "tests": ["test/x_test.dart"], "depends_on": [], "status": "pending"}]}
```

Write `$WF_DIR/tasks.md` as a checklist:

```markdown
# Tasks: <feature>

- [ ] `S` `haiku` #T1 — <title>
```

## 3. Check

```bash
python3 ~/.claude/smart-flow/bin/wf_gate.py tasks-check --workflow-dir "$WF_DIR" --repo "$PROJECT_PATH"
```

Exit 1 lists errors per task (`RED_ONLY`, `TEST_NOT_PRODUCED`, `BAD_DEPENDENCY`, `DESCRIPTION_BLOCKS`, `MISSING_FIELD`, `RED_EXEMPT_REASON`). Fix them in `current.json` and `tasks.md` and run it again until it exits 0.

```bash
bash ~/.claude/smart-flow/bin/capture-metrics.sh end tasks "$PROJECT_NAME" "$PROJECT_PATH"
```

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` (never interpolate text into shell) and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end tasks --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

## 4. Gate `tasks`

The gate passes on its own: the brief records the split and asks nothing (ADR 0031).

Write with **Write** to `$WF_DIR/.gate-tasks.json`:

```json
{"summary": "<N tasks (S/M/L counts), tier0 counts, K high risk>", "artifact": "tasks.md",
 "risks": [{"id": "R1", "text": "<a high-risk task, a `red_exempt` task or a tier0 override, one sentence>", "source": "author"}]}
```

Up to 3 risks. No `questions`: a split or order with a real alternative is a decision instead (Write `$WF_DIR/.decision.md`, then `wf-report.py decision tasks --workflow-dir "$WF_DIR" --by orchestrator --text-file "$WF_DIR/.decision.md" || true`).

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py brief tasks --workflow-dir "$WF_DIR" --file "$WF_DIR/.gate-tasks.json"
```

Exit 2: fix the field the stderr names and run it once more. On a second refusal go on without a block and say "summary unavailable".

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py gate tasks --workflow-dir "$WF_DIR"
```

- `skip`: print the summary line and `Gate tasks: passed`, then run `/implement`.
- `ask` (the user listed `tasks` in `~/.claude/workflow/gates.json`, or there is no block): print the `text_md` of `python3 ~/.claude/smart-flow/bin/wf-report.py show tasks --workflow-dir "$WF_DIR"` and ask one `AskUserQuestion`, "Tasks approved for implementation?":
  - **Approve (Recommended)**: `wf-report.py answer tasks --workflow-dir "$WF_DIR" --approve` and run `/implement`.
  - **Adjust**: the user writes the change in Other. Write it to `$WF_DIR/.gate-answer.md`, run `wf-report.py answer tasks --workflow-dir "$WF_DIR" --text-file "$WF_DIR/.gate-answer.md"`, apply it to the tasks (`tasks-check` exits 0 again), add `"changes": ["<what changed>"]` to the brief file and run `brief` and `gate` again. When `brief` refuses with `rodadas esgotadas`, ask "Approve as is" or "Abort".
  - **Reject**: `wf-report.py answer tasks --workflow-dir "$WF_DIR" --reject`, run `stage-end tasks --status blocked` with the same `--summary-file` and stop.

  Each answer is also a decision: Write it to `$WF_DIR/.decision.md` and run `python3 ~/.claude/smart-flow/bin/wf-report.py decision tasks --workflow-dir "$WF_DIR" --by user --text-file "$WF_DIR/.decision.md" || true`.
