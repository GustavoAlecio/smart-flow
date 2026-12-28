---
name: challenge-spec
model: opus
description: Smart Flow stage 1b — attacks the spec before /plan (unverifiable criteria, missing rules, contradictions with the code) through the spec-challenger subagent, applies the fixes and passes the spec gate on its own.
---

## 1. Project
```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
WF_DIR="$HOME/.claude/workflow/$PROJECT_NAME"
```

In prose below, `wf-report.py` stands for `python3 ~/.claude/smart-flow/bin/wf-report.py`.

Read `$WF_DIR/spec.md`. If it is missing, ask for `/specify` first.

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-start challenge --workflow-dir "$WF_DIR" ${CLAUDE_FLOW_SESSION_ID:+--session "$CLAUDE_FLOW_SESSION_ID"} || true
```

## 2. Challenge

Spawn `spec-challenger` (Agent tool) with the spec path, `PROJECT_PATH` and, when they exist, `docs/adr/INDEX.md`, the repo's `.claude/rules/` and the org map (`.map/index.md` in the repo or a folder above). Do not summarize the spec in the prompt: it reads it.

## 3. Apply

Show the agent's report as it came.

- **OK**: record `"challenge": {"verdict": "ok"}` in `current.json`.
- **AJUSTES**: apply every item to `spec.md`, rewritten criteria included. Record `"challenge": {"verdict": "ajustes", "applied": [...], "rejected": [...]}`. Leave an item out only when it contradicts the user's own words, and list it under `rejected`.
- **BLOQUEANTE**: the spec contradicts the code or its central criterion cannot be verified. This is a hard stop, whatever the autopilot or `gates.json` say: one `AskUserQuestion` with "Apply the proposed fixes (Recommended)", "Back to `/specify`" and "Abort". Go on only once it is resolved.

Whatever the verdict, open choices (`E1`…) are the user's, not yours: write the assumed reading into `spec.md` so the plan can go on, and record them in `current.json` as `"challenge": {..., "open": [{"id": "E1", "question": "...", "assumed": "...", "other": "..."}]}`. `/plan` puts them to the user in the plan review. Leave `open` out when there is none.

Once the fixes are in `spec.md`:

```bash
python3 ~/.claude/smart-flow/bin/wf_gate.py spec-size --workflow-dir "$WF_DIR" || true
```

A `level` of `warn`: show its `message` to the user. It is a warning: go on, and do not split or cut the spec because of it.

Write the findings with **Write** to `$WF_DIR/.findings.json` as `{"accepted": [...], "rejected": [...]}`, one `{"id": "B1", "text_md": "..."}` per item (empty lists for OK), and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py findings challenge --workflow-dir "$WF_DIR" --source spec-challenger --file "$WF_DIR/.findings.json" || true
```

Write a 3 to 10 line summary with **Write** to `$WF_DIR/.stage-summary.md` (never interpolate text into shell) and run:

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py stage-end challenge --workflow-dir "$WF_DIR" --summary-file "$WF_DIR/.stage-summary.md" || true
```

## 4. Gate `spec`

The gate passes on its own: the brief records what was decided and asks nothing (ADR 0031).

Write with **Write** to `$WF_DIR/.gate-spec.json`:

```json
{"summary": "<what will be delivered, 1 or 2 sentences>", "artifact": "spec.md",
 "risks": [{"id": "R1", "text": "<a finding left out or an assumption, one sentence>", "source": "challenger:A2"}]}
```

Up to 3 risks, the open choices first (`source: "challenger:E1"`, the text says what was assumed); `source` is `challenger:<id>` or `author`. No `questions`: each choice the spec makes on its own is a decision instead (Write `$WF_DIR/.decision.md`, then `python3 ~/.claude/smart-flow/bin/wf-report.py decision challenge --workflow-dir "$WF_DIR" --by orchestrator --text-file "$WF_DIR/.decision.md" || true`).

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py brief spec --workflow-dir "$WF_DIR" --file "$WF_DIR/.gate-spec.json"
```

Exit 2: fix the field the stderr names and run it once more. On a second refusal go on without a block and say "summary unavailable".

```bash
python3 ~/.claude/smart-flow/bin/wf-report.py gate spec --workflow-dir "$WF_DIR"
```

- `skip`: print `Gate spec: passed`, set `status` to `"spec_approved"` in `current.json` and run `/plan`.
- `ask` (the user listed `spec` in `~/.claude/workflow/gates.json`, or there is no block): print the `text_md` of `python3 ~/.claude/smart-flow/bin/wf-report.py show spec --workflow-dir "$WF_DIR"` and ask one `AskUserQuestion`, "Spec approved for planning?":
  - **Approve (Recommended)**: `wf-report.py answer spec --workflow-dir "$WF_DIR" --approve`, set `status` to `"spec_approved"` and run `/plan`.
  - **Adjust**: the user writes the change in Other. Write it to `$WF_DIR/.gate-answer.md`, run `wf-report.py answer spec --workflow-dir "$WF_DIR" --text-file "$WF_DIR/.gate-answer.md"`, apply it to `spec.md`, add `"changes": ["<what changed>"]` to the brief file and run `brief` and `gate` again. When `brief` refuses with `rodadas esgotadas`, ask "Approve as is" or "Abort".
  - **Reject**: `wf-report.py answer spec --workflow-dir "$WF_DIR" --reject`, run `stage-end challenge --status blocked` with the same `--summary-file` and stop.

  Each answer is also a decision: Write it to `$WF_DIR/.decision.md` and run `python3 ~/.claude/smart-flow/bin/wf-report.py decision challenge --workflow-dir "$WF_DIR" --by user --text-file "$WF_DIR/.decision.md" || true`.
