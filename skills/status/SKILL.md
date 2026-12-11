---
name: status
description: Shows where the Smart Flow stands in this project — the stage reached, task progress, the model ladder, and the next step.
---

```bash
source ~/.claude/smart-flow/bin/get-project.sh
get-project-name
test -f ~/.claude/workflow/auto_mode.flag && echo "AUTO: on" || echo "AUTO: off"
ls ~/.claude/workflow/ 2>/dev/null
```

Read `~/.claude/workflow/<PROJECT_NAME>/`:

- empty or missing: no flow here; suggest `/kickoff` or `/specify`, and list the other projects with a workflow folder;
- `spec.md` only: spec written, plan pending;
- `plan.md` without `tasks.md`: plan written, tasks pending;
- `tasks.md`: progress from `tasks.items` in `current.json`;
- status `implemented`: waiting for `/verify`; `verified`: waiting for `/complete`; `unverified`: show `exec.verify.reason_code` and point to `/verify`, or `/complete` with a human exception.

Show:

```
**Smart Flow — <PROJECT_NAME>**
**Feature:** <feature> · **Started:** <start_date> · **Autopilot:** on/off

- [x] Specify · [x] Challenge (ok / fixes applied) · [x] Plan
- [x] Tasks — N (X done) · S/M/L counts
- [ ] Implement · [ ] Verify (G1 + G2, rounds) · [ ] Complete

T1 — <title> [S] haiku done
T2 — <title> [M] sonnet→opus (3 attempts) in_progress ← current

**Next:** <command and why>
```

Also, when present: `tokens_used` (owned by `track-tokens.py`), duration per phase from `phases`, `backtracks` (task, reason, resolution), the lesson count from `~/.claude/projects/<PROJECT_NAME>/lessons.md`. With `exec.last_status` `blocked`, show the last `blockers[]` and point to `runs/<run>/result.json`. A run with `events.jsonl` and no `workflow-result.json` is in progress: name it and its last event.
