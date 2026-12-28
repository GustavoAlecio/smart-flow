---
name: fix
model: opus
description: Light flow for bugs — investigates, finds the root cause, fixes it test first and verifies, without the full pipeline.
---

```bash
PROJECT_PATH=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
source ~/.claude/smart-flow/bin/get-project.sh
PROJECT_NAME=$(get-project-name)
```

## 1. Investigate

Read `~/.claude/projects/$PROJECT_NAME/lessons.md` when present: the same bug may have a rule already. Then investigate before asking anything the code or the logs can answer:

1. Understand the scenario the user described.
2. Find the files, functions and flows involved. If `.map/index.md` exists in the repo or a folder above (never below), read it first; a note marked STALE needs its anchors checked.
3. Read the logs or stack traces the user gave, or the project's own.
4. Run the tests to see what fails.

## 2. Diagnose

Show the diagnosis before fixing:

```
**Diagnosis:** <what is wrong and why>
**Root cause:** <file:line>
**Impact:** <N files>
```

More than 3 files, or an architectural change: stop and say "This bug is a symptom of something bigger. I suggest the Smart Flow (`/specify`)." Wait for the user.

## 3. Fix

Smallest change that fixes the root cause, not the symptom: no refactoring nearby, no feature on the side.

1. No test covers the scenario: write one that reproduces the bug and watch it fail.
2. Fix.
3. Watch the test pass, then run the existing tests around it.

```
**Fix:** <files>
**Test:** <name> — PASS
**Regression:** N tests — PASS (or the failures)
```

## 4. Lesson

When the bug shows a pattern that can come back, append to `~/.claude/projects/$PROJECT_NAME/lessons.md` (create it if needed):

```markdown
### <date> — <category>
**Error:** <the pattern>
**Fix:** <what was done>
**Rule:** <how to prevent it>
**Affects:** `<glob>`, `<glob>` (the code the rule is about; leave the line out when it holds for the whole project)
```

A fix creates no flow artifacts and archives no cycle.
