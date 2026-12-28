# Smart Flow

A staged workflow for non-trivial tasks. Planning stages are judgment work; the user reviews the design at the `plan` gate and the diff at the `pr` gate. Execution stages run the scripts in `workflows/` through `bin/wf-run.sh`, a runner (`runner/`) that starts each agent as an Agent SDK session and runs the deterministic steps as plain commands: each task starts on the cheapest model its complexity allows and escalates step by step when deterministic and LLM gates reject it.

Every agent session gets the stack profile's own commands (format, codegen, analyze, test) and the flow's scripts pre-approved, and can read the cycle's workflow dir, so the gates can run the suite in `acceptEdits` mode too. If a `PreToolUse` hook rewrites commands behind a wrapper (for example `rtk go test`), list the wrappers in `SMART_FLOW_CMD_WRAPPERS` (space-separated, e.g. `SMART_FLOW_CMD_WRAPPERS=rtk`). Compound commands (`a && b`, `a | tail`) still need approval for each part in `acceptEdits`. The agents run in `auto` mode unless `SMART_FLOW_PERMISSION_MODE` names another (`acceptEdits`, `bypassPermissions`, ...); an explicit `--permission-mode` wins.

```
kickoff ─► specify ─► challenge-spec ─► plan ─► tasks ─► implement ─► verify ─► complete
 (triage)   (spec)     (adversarial)    (review, (tier0    (ladder,     (G1+G2,    (PR gate, ADRs,
                                         ToT)    per task)  G0+G1)       re-entry)   lessons, archive)
                                          ▲                    │
                                          └── circuit breaker ─┘
```

`kickoff` is optional and ships with [claude-setup](https://github.com/GustavoAlecio/claude-setup); without a tracker card, start at `/specify`.

| Stage | Runs as | Model | Output |
|---|---|---|---|
| `/specify` | skill | sonnet | `spec.md` |
| `/challenge-spec` | skill + `spec-challenger` agent | opus | spec fixes, rewritten acceptance criteria |
| `/plan` | skill, or `tot-plan` workflow | opus | `plan.md` (+ `tot-plan.json`) |
| `/tasks` | skill | sonnet | `tasks.md`, `current.json.tasks` with `tier0`, `tests`, `affects`, `risk` |
| `/implement` | `smart-implement` workflow | ladder | code, `runs/<id>/` |
| `/verify` | `smart-verify` workflow | opus / sonnet | verify report, re-entry runs |
| `/complete` | skill | sonnet | proposed ADRs, lessons, `routing.json`, archived cycle |

`/specify` and `/challenge-spec` run `wf_gate.py spec-size`, which counts the words of the rules and acceptance criteria and warns above 1600 that the phase may be too big to review. It never blocks.

`/auto` skips the confirmations between stages that depend on it (such as the kickoff classification). It does not decide the `spec`, `plan`, `tasks` and `pr` gates: `wf-report.py gate` does, from the report (see Decision gates). It never auto-decides a `BLOQUEANTE` challenge, a `backtrack` or a `blocked` run.

## The model ladder

```
tier0 = f(complexity, risk)      S → haiku   M → sonnet   L → opus      risk: high → one step up (max opus)

┌─► dev-implementer @ tier ──► G0 deterministic ──► G1 architecture ──► pass → next task
│                               format, codegen,     task diff vs rules,
│                               analyze, task tests  ADRs, plan
│                                     │ fail               │ fail
│                                     └─────────┬──────────┘
│                                   retry on the same tier (fix in place, with findings)
│                                   2 attempts on a tier → escalate:
│                                   restore checkpoint, restart fresh on the next tier
└──────────────────────────── haiku → sonnet → opus → fable → blocked (ToT diagnosis)
```

Rules the workflow enforces in code, not in a prompt:

- **Retry vs. escalate.** A retry on the same tier keeps the diff and fixes the reported findings. An escalation restores the task checkpoint and the next model starts clean, with a summary of what the previous one got wrong.
- **Circuit breaker.** If the same finding (`gate:file:rule_ref`) is still open after two different tiers, the problem is the spec or the plan, not model capability. The run stops instead of paying for the next tier.
- **Trial draw.** About 2 in 10 tasks start one tier below their `tier0` (`trial`, see Telemetry). A failure there restores the checkpoint and gives `tier0` its full ladder: the trial adds its own 2 attempts to the cap, does not feed the circuit breaker, and a `blocked` answer from the trial tier escalates instead of stopping the run.
- **Caps.** 5 attempts per task in each run, 2 per tier (`max_attempts`, `per_tier`). A task that starts on `haiku` and uses both attempts on every tier runs out before `fable`; it gets there by starting higher.
- **G1 is never weaker than the implementer.** It runs on `max(opus, implementer tier)`. G2 runs on sonnet. An `inconclusive` G2 is not re-run on a bigger model: in the Flutter stack the app is started by a script before G2 (step 4), so what used to come back inconclusive is now an environment failure of one target.
- **Only `critical`/`major` block.** `minor`/`nit` are reported and never enter the loop.

An implementer that finds the plan infeasible stops the run as `backtrack`. When a task is blocked, three independent `opus` agents diagnose it through different lenses (spec, plan, environment) and return ranked hypotheses with a recommended action. The human decides what happens next.

## Gates

| Gate | When | What | Who judges |
|---|---|---|---|
| **G0** | every attempt | autofix format, run codegen when `part` files are involved, analyze the changed files (their packages for Go), run the task's tests (one flaky retry on Flutter and Dart, none on Go and Python; a test the task added or changed that needs it is a `major` `G0-TEST-FLAKY`), then the red proof | `bin/gate_g0.py`, run as a command; no model sits between the gate and the ladder |
| **G1** (task) | G0 passed | the task diff against `.claude/rules/`, matching ADRs, the plan and `CLAUDE.md` | the stack's `g1_task_reviewer` agent |
| **Static** (cycle) | `/verify` | `gate_g0.py --no-fix --suite` on the whole cycle: analyze of the diff, the mapped tests and the suite of every touched package, without rewriting the tree | stack `analyze` / `test` |
| **G1** (cycle) | `/verify` | conformance with the plan's approved map and decisions (`plan-contract.py`), plus cross-task problems, one agent per reviewer in the stack profile | `g1_reviewers` |
| **G2** | `/verify` | each acceptance criterion: PASS / PARTIAL / FAIL / UNTESTABLE, using the static step's evidence plus the running apps, which `g2-launch.sh` started (Flutter: dart MCP over the DTD, `flutter_driver_command`, `get_runtime_errors`) | the stack's `g2_agent` |

Verify runs in steps, and each runs only on a tree the steps before it accepted: static (1-2) → G1 (3) → runtime targets (4) → G2 criteria (5). Static, G1 and a G2 FAIL reenter the ladder and the next round starts again at the static step. A target whose app does not go up (signing, a locked device) never reenters: its criteria come back UNTESTABLE and only that target is retried. A target that does not compile is a code failure: a critical `G2-BUILD-FAIL` finding on the file the compiler named reenters the ladder, and G2 waits for the fixed tree. Criteria cached as PASS are carried only while their text is still in `spec.md`. The scripts always run; the agent steps keep what passed in `$WF_DIR/verify-cache.json`, keyed by tree, so a second `/verify` on the same code asks again only the reviewers and criteria that did not pass, and after a reentry the reviewers read only the delta. A G1 deviation from the plan with a recorded justification does not fail; it lands in `decision.deviations` as an ADR candidate. One without a justification is a `major` finding.

The verify outcome is decided by code (`decide` in `smart-verify.js`), never by an agent, and fails closed: `verified` needs the static step at `pass`, every G1 reviewer at `pass`, G2 at `pass`, at least one criterion PASS with evidence, no FAIL/PARTIAL/UNTESTABLE criterion and no open `critical`/`major` finding. Anything else is `unverified` (or `blocked` when a gate did not run) with a `reason_code` (`STATIC_FAIL`, `G1_PENDING`, `RUNTIME_BUILD_FAIL`, `G2_PENDING`, `G2_FAIL`, `CRITERIA_FAILED`, `CRITERIA_UNTESTED`, `NO_CRITERIA`, `QA_SKIPPED`, `G2_INCONCLUSIVE`, `G2_MALFORMED`, …). `skip_g2` is always `unverified`. `wf-event.py persist` pins the result to the tree it judged (`revision_start` vs. the tree at persist); a tree that moved is `REVISION_CHANGED`.

`/complete` and `archive-cycle.sh completed` both run `wf_gate.py complete-check`: the last verify must be `verified` for the tree on disk (re-derived from the raw gate report), or a human must have accepted that exact tree with `wf_gate.py accept-unverified --reason … --risk …`, confirmed in a macOS dialog. The record is kept in `exec.override` and `overrides.jsonl` and archived with `human_override: true`; it never turns into `verified`. An agent with shell access can still write `exec.override` by hand: the dialog stops an agent from approving through the tool, not from forging the file.

**Red proof.** Once a task's tests pass, `gate_g0.py --red` puts the task's production files back to the checkpoint, runs the test files the task added or changed, and restores the tree. At least one must fail there. When none does, each is a `major` `G0-RED-MISSING`; when one does, those that pass are `minor`, since a test may guard behaviour the task preserves. Tasks that touch no production code skip it, and `red_exempt: "<reason>"` (a refactor, or a verify re-entry) makes the finding `minor`. Limits: a test that no longer compiles counts as failing, so a task that only adds files gets a weak proof, marked as such in the evidence; and Go runs whole packages, so another failing test of the package counts as red. A task that adds or changes no test has nothing to prove here; that is left to the testing reviewer. A test with no answer within 5 minutes on the previous code neither proves nor blocks. Generated code that git ignores is not reverted. It is not run in `/verify`.

If the gate is killed outright in the middle of a proof, every later G0 stops until the `restore` command in `.git/smart-flow-red.json` is run.

`/tasks` and `/implement` run `wf_gate.py tasks-check`, which rejects plans G0 cannot approve by construction: a Red-only task (ends with failing tests, or only writes a test a later task makes pass), a test no task creates, dependencies on later tasks, missing task fields.

When `/verify` fails, findings go back to the task that touched the file. Findings with no owner become a new task, `V<round>`. These re-enter `smart-implement` and keep the tier each task already reached. There are at most 2 re-entries (`max_rounds`), so up to 3 verify rounds; findings left after that end as `VERIFY_ROUNDS_EXHAUSTED`.

All gates return the same verdict shape:

```json
{
  "gate": "G1",
  "verdict": "pass | fail | inconclusive",
  "findings": [{ "id": "…", "severity": "critical|major|minor|nit", "file": "lib/…", "line": 42,
                 "rule_ref": ".claude/rules/bloc.md | docs/adr/0007-… | lint_code", "message": "…", "fix_hint": "…" }],
  "evidence": ["…"]
}
```

## Decision gates

The `spec`, `plan`, `tasks` and `pr` gates are decision summaries, not document approvals. `pr` always asks and `plan` asks per `plan_review` in `gates.json` (ADR 0031: `always` by default, `structural`, `info`), as an interactive review of the architecture page `plan-review-page.py` builds and `/plan` publishes as an artifact. `/challenge-spec`, `/plan` and `/tasks` write `$WF_DIR/.gate-<g>.json` themselves with no questions, so `spec` and `tasks` pass on their own; at `pr`, the skill drafts candidates and the `gate-critic` agent writes the file. `wf-report.py brief` validates it and stores it as the optional `stages[owner].gate` block of `report.json` (version 1; a report without a block is unchanged). The block carries `summary`, `risks`, `questions` (options with the author's and the critic's preference, and an optional `header` of up to 12 characters shown above the question in place of its id), `omitted` (what the cut dropped, always whole) and, in `pr`, the `why`/`anchor` of each point plus the `base` and `tree` it was judged against. Limits and the one-sentence rule are checked before any write, and the refusal text goes back to the writer once.

Choices the spec left open (two readings, different results, nothing in the code or the user's words to settle it) go on with an assumed reading in `challenge.open` of `current.json`, and reach the user in the plan review: as questions of the review record, or as risks of the brief.

For a `structural` plan, `/plan` also has the design argued before the user sees it (ADR 0032): three `plan-opponent` agents (engineering, operations, product) attack it and `plan-moderator` writes the review record that `brief plan --ata FILE` stores as `ata`: a verdict in a few lines, the architecture as diagrams (who talks to whom, sequences, every way a request ends), up to 3 choices for the user, what gets fixed first, gain and loss per decision and what nobody proved. The review page is then drawn from that record (ADR 0033), with the cycle's own text folded.

`brief plan` can also record an architecture `map` (nodes with `new`/`changed`/`existing` state and the globs that own them, edges, the approaches considered): the plan author writes it from `plan.md`. `brief pr` never takes a map from the file: it computes the built map from the `git diff` between the base checkpoint and the tree, matching each changed file against the plan's globs, and marks each piece `planned`, `untouched`, `touched`, `existing` or `unplanned`. Pieces that are `unplanned` or `untouched` become `M-<n>` points of the `pr` gate. Without a plan map or without git, the block is written without a map and the gate goes on.

| Command | Does |
|---|---|
| `brief <g> --workflow-dir W --file JSON [--candidates FILE] [--tree @REF] [--drop-map] [--repo DIR] [--ata FILE]` | validates and records the block, prints the rendered summary. `pr` requires `--tree` and computes the built map from the diff in `--repo`; `--drop-map` (plan only) records the block without the map after a `wf-report: map` refusal |
| `built-map --workflow-dir W --tree @REF [--repo DIR]` | read-only: prints the built map (`nodes[]` with `built`, `files`) as JSON, `{}` when there is no plan map or no diff |
| `gate <g> --workflow-dir W` | prints `ask` or `skip` (the stop rule below); writes `passed` only on `skip` for an `open` block outside `required` |
| `show <g> --workflow-dir W` | read-only: `{status, round, text_md, questions}` ready for `AskUserQuestion`; in `pr`, each pending question also carries `why`/`anchor` and `text_md` lists them under `Pontos:`; `{"status":"absent"}` without a block |
| `answer <g> --workflow-dir W (--question ID (--option ID \| --text-file MD) \| --text-file MD \| --approve \| --reject)` | records the answer; `--text-file` alone is the Adjust of the no-questions branch and moves the block to `revising` (up to a round limit, then the skill offers approve as is, go back or abort) |
| `reopen pr --workflow-dir W` | for every answer other than `ok` in a `revising` `pr` block, appends a pending `P<round>.<n>` task (risk high, tier0 opus, `affects` the anchor path) to `current.json` and `tasks.md`; idempotent by id, leaves `report.json` alone |

None of these archives `report.json`: a missing block or a report from another cycle is exit 2 and the file keeps its bytes. `gate` without `--workflow-dir` exits 2.

**Stop rule.** The `auto_mode.flag` is not read. `required` is `pr`, plus whatever `~/.claude/workflow/gates.json` (`{"required": [...]}`) adds; an invalid or empty file means only `pr`. `plan` joins it according to `plan_review` in the same file, `always` when unset.

| Gate state | In `required` (`pr`; `plan` by default; or listed) | Not in `required` (`spec`, `tasks` by default) |
|---|---|---|
| no block, other cycle, no `current.json`/`report.json` | ask | ask |
| block `open` with an unanswered question | ask | ask |
| block `open`, every question answered | ask | skip, writes `passed` |
| `approved` or `passed` | skip | skip |
| any other status (`revising`, `rejected`) | ask | ask |

Unconditional stops (a blocking challenge, `backtrack`, `blocked`, an existing branch, a `release/*` base, reset, push) stay outside this table. `stage-start` on the owner stage drops the block unless it is `revising`, so the `pr` round pending a `reopen pr` survives the re-entry; the next `brief` records `round: 2` and moves the previous one to `history`.

## Checkpoints

`bin/wf-checkpoint.sh` snapshots the working tree as a git **tree object**, using a temporary index: no commit, no ref, no stash, and the real index is never touched. `restore` reverts only the paths that changed since the snapshot, which includes deleting files created after it: do not add work to the tree while a run is on. G0 returns the post-autofix tree, which becomes the checkpoint for the next task. The cycle's first tree (`exec.base_checkpoint`) is what `/verify` diffs against.

## Stack profiles

`stacks/<name>.json` tells the workflow how a stack is gated. `bin/stacks.py resolve` picks the profile whose `detect` file exists at the repo root or at the package root nearest the task's files. Profiles may share a marker: `detect_regex` narrows one to files whose content matches, and the narrower profile wins (`flutter` needs `sdk: flutter` in `pubspec.yaml`; `dart-package` takes the rest).

```json
{
  "detect": ["pubspec.yaml"],
  "detect_regex": "(^\\s+|\\{\\s*)sdk:\\s*['\"]?flutter\\b",
  "autofix": [["dart", "format", "{files}"]],
  "codegen": { "when_regex": "^part '.*\\.(freezed|g)\\.dart';", "cmd": ["dart", "run", "build_runner", "build", "--delete-conflicting-outputs"] },
  "analyze": { "cmd": ["dart", "analyze", "--format=machine", "{files}"], "parser": "dart_machine" },
  "test": { "cmd": ["flutter", "test", "{files}"], "flaky_retries": 1 },
  "g1_task_reviewer": "flutter-architecture",
  "g1_reviewers": ["flutter-architecture", "flutter-correctness", "dart-correctness", "sf-testing"],
  "g2_agent": "qa-flutter",
  "g2_device": "auto"
}
```

Commands run from the nearest package root, so melos/monorepos work. `fvm` is prefixed automatically when the repo has `.fvmrc`. Adding a native stack takes a profile, the analyzer parser in `gate_g0.py` and a QA agent. The workflows don't change.

### Your own stack

`/setup` does this for you: it drafts the profile from the commands your project declares, shows it, and writes it only after you confirm; you then run the validation below. The profile it writes is tied to the package name in your manifest, so it does not apply to other repos. It also sets the org tracker in claude-setup's `.dashboard.json` and reports what is missing to open a PR. Everything it writes goes through `bin/setup.py` (`status`, `plan`, `apply`); it never touches your project, runs its commands or handles tokens. A repo that a built-in profile already matches keeps that profile, even when it does not fit.

To write one by hand:

A profile for any other stack lives in `~/.claude/smart-flow.local/stacks/<name>.json` (variables in `<name>.env`, `KEY=value` per line), outside both the clone and your project. A native profile with the same name wins. [`tests/fixtures/node-ts.profile.json`](../tests/fixtures/node-ts.profile.json) is a complete one.

| Field | Meaning |
|---|---|
| `name`, `detect`, `detect_regex`, `detect_name` | same as the file name; marker files; content filter; top-level `name` of a JSON marker. One of the two filters is required when `detect` collides with a native profile |
| `source_ext`, `generated_suffixes` | what counts as source |
| `setup` | argv lists that prepare the validation copy (install dependencies); used by validation only |
| `analyze` | `{"cmd": [...], "parser": "exit_code"}` |
| `test` | `{"cmd": [...]}`; `{files}` receives the test files |
| `probes` | `test_glob`, plus `lint` and `test`, each a `{path, content}` that must fail |
| `g1_task_reviewer`, `g1_reviewers`, `g2_agent` | `general-purpose` or an agent in `~/.claude/agents/` |
| `g2_device`, `g2_runtime`, `rules_dir`, `adr_dir` | as in the native profiles |
| `autofix` | optional |

For a stack with no reviewers of its own, the repo ships one per lens, independent of language and framework: `sf-correctness`, `sf-security`, `sf-testing` and `sf-architecture`.

```json
"g1_task_reviewer": "general-purpose",
"g1_reviewers": ["sf-correctness", "sf-security", "sf-testing", "sf-architecture"]
```

Put your business and domain rules in `<repo>/.claude/rules/`: the reviewers read them, and no generic prompt can guess them. `sf-architecture` blocks only on a written convention or the plan. If you installed before these reviewers existed, run `./install.sh` again to link them.

It runs nothing until you approve it, in your own terminal:

```bash
python3 ~/.claude/smart-flow/bin/stack-validate.py <name> --project <repo>
```

It shows every command and probe, asks for confirmation, and in a throwaway copy of the project (tracked and non-ignored files) runs `setup`, checks that the intact code passes and that each probe fails. The record keeps the SHA-256 of the profile and of its `.env`, so any edit to either requires a new run; the confirmation lists the variable names, never the values. Commands must be argv lists with no shell or inline code, and agents get pre-approval for exactly their fixed part, so a runner (`node`, `npm`, `python`, `uv`…) needs a concrete target before `{files}`: `npx --no-install eslint` passes, `npm run` alone does not.

Limits: the copy is not a sandbox; the confirmation stops accidents, not an agent set on faking a terminal; a project with existing lint errors does not validate; there is no codegen for user stacks.

## Project memory

| Layer | Where | Lifecycle | Read by |
|---|---|---|---|
| Rules | `<repo>/.claude/rules/*.md` (with `paths:`) | curated | dev-implementer, G1 |
| ADRs | `<repo>/docs/adr/NNNN-*.md` + `INDEX.md` | immutable; changed only by superseding | `/plan`, dev-implementer, G1, spec-challenger, matched on `affects` globs |
| Lessons | `~/.claude/projects/<project>/lessons.md` | appended by `/complete` from findings that failed 2+ attempts; `adr-index.py lessons` keeps those whose `affects:` globs overlap the files at hand, plus those without one | `/plan`, dev-implementer, G1 in `/verify`, `/fix` (which also appends) |
| Routing | `~/.claude/projects/<project>/routing.json` | written by `routing-stats.py` | `/tasks` (tier0 overrides) |

ADRs use frontmatter (`status`, `affects`, `supersedes`, `superseded_by`) and `[[wikilinks]]`, so `docs/` opens as an Obsidian vault with a working graph. `bin/adr-index.py match` is what keeps the graph useful to agents: they only ever read the accepted ADRs whose `affects` globs match the files they touch.

## Tree of Thoughts planning

`/plan` switches to the `tot-plan` workflow when any of these holds: `--tot` is passed, a contract changes (API, gRPC, WebSocket, schema), a new module is added, more than 8 files are impacted, or the spec calls for a structural decision. Three planners work independently (reuse-first, risk-first, testability-first), two judges score the plans against the code, and a synthesizer writes `plan.md` from the winner, grafting in what the judges flagged. The judges see the candidates numbered at random, without the angle, and in opposite orders. When a graft went in, a reviewer checks the merged plan against the winner and the synthesizer gets one chance to fix what the grafts broke. The discarded alternatives become ADR candidates.

## Telemetry

Each run writes to `~/.claude/workflow/<project>/runs/<run-id>/`:

- `events.jsonl`: the live, best-effort stream (G0 and the workflows write it; no agent logs to it).
- `trace.jsonl` + `result.json`: the canonical record the workflow returns, persisted by the skill.

`bin/routing-stats.py` aggregates every implement run, active and archived, into tier0 pass rates per complexity × risk. It suggests overrides once a bucket has at least 5 samples and passes on tier0 less than half the time. A bucket with at least 20 samples and 95% on tier0 is printed as a candidate for the tier below, with the eval variant to measure it; it is never written as an override.

What the tier below would do is measured on real work. `/implement` runs `routing-stats.py --project P --draw args.json`, which marks each fresh task that did not start on haiku with a 20% chance of `trial`. The gates are the same, G1 on opus included. A trial delivers when the task is done on the drawn tier and `/verify` never sends it back; the table compares that and the cost per task (dev plus task G1, from `workflow-result.calls.json`) with the tasks that ran on the normal tier. After 20 trials in a band, 90% delivered at a lower cost reads `baixar`, anything else `manter`; under 60% after 10 reads `manter` early. Either verdict ends the draw for that band; when the cost was not recorded, the draw goes on. A band an override raised because the lower tier failed is never drawn. `--accept M:high=sonnet` adopts a result, and only the user runs it; if the accepted tier then passes less than half the time, the usual override raises it again. Trials stay out of the bands' own rates. Set `"trial_rate"` in the project's `routing.json` to change the rate, `0` to turn it off. Evals and verify re-entries never draw.

## Evals

Routing stats come from production and only show the model that ran. Evals replay finished cycles under a variant to see what a change does before it ships.

```bash
python3 ~/.claude/smart-flow/bin/eval-case.py capture --cycle ~/.claude/projects/<p>/history/<cycle>   # once per cycle
python3 ~/.claude/smart-flow/bin/eval-case.py list
node ~/.claude/smart-flow/runner/eval.mjs --case <name> --check   # the accepted tree must pass its own grade
node ~/.claude/smart-flow/runner/eval.mjs --case <name>[,<name>…] [--variant v.json] [--repeat 3] [--out DIR]
python3 ~/.claude/smart-flow/bin/eval-report.py DIR [--baseline baseline]
```

- **Case.** `capture` freezes what `smart-implement` saw (base tree, tasks without ladder state, plan, spec, stack) and the tree the cycle accepted. Both trees are pinned as `refs/evals/<name>/{base,final}` so `git gc` keeps them. Cases live in `~/.claude/evals/cases/`; a cycle with no test in its diff has no oracle and is refused.
- **Run.** `runner/eval.mjs` checks the base out in a throwaway worktree, runs the case's `setup` (`pub get` for Flutter), and runs the same `workflows/smart-implement.js` through `runner/workflow-runner.mjs`: each `agent()` is an Agent SDK query in the worktree, with user settings and `bypassPermissions`.
- **Grade.** The cycle's accepted tests (and the helpers under test dirs) are copied over the replay's tree and the deterministic G0 runs analyze and those tests on the whole cycle diff. Pass is the grade; tokens, cost, attempts and escalations come from the run.
- **Variant.** JSON with `name` and any of `tier0_map` (`{"M:high": "sonnet"}`), `tier_shift` (`-1` / `1`), `model_map`, `role_models`, `agents_dir`, `workflow`, `stack`, `max_attempts`, `per_tier`. `eval-report.py` calls a variant better only if it raises the grade, or keeps it and costs less, on the cases both ran.

The grade is strict on names: accepted tests import the original API, so a replay that solves the task with other names fails. Compare variants with each other, not with 100%.

## Install

`./install.sh` links the repo to `~/.claude/smart-flow` and each skill, agent and workflow into `~/.claude` (or `$CLAUDE_HOME`). It skips real files and links that belong to another checkout, and lists the profile agents it cannot find.

| Flag | Does |
|---|---|
| `--dry-run` | shows what would change |
| `--take-over` | also replaces links that point into another checkout |
| `--uninstall` | removes only the links that point into this repo |

To track tokens per cycle, add a `Stop` hook running `python3 ~/.claude/smart-flow/bin/track-tokens.py`.

## Requirements

- Claude Code, Python 3.9+, Node 18+ and `git`, on macOS.
- The runner's dependencies: `(cd runner && npm ci)`.
- The reviewer agents named by the stack profile: the native profiles use the ones from [claude-setup](https://github.com/GustavoAlecio/claude-setup); your own profile can use the `sf-*` reviewers in this repo. `/complete` opens the PR with its `/pr-open`; without it, the cycle finishes with no PR.
- Flutter stack: `dart` / `flutter` on PATH (or `fvm`), the `dart-flutter` MCP server for G2 runtime checks, and a connected device for at least one platform of the app. With `g2_device: "auto"` the harness derives the G2 runtime targets from the repo: one per app root (`pubspec.yaml` + `lib/main.dart`, monorepo members included) and platform folder (`web/`, `macos/`, `ios/`, `android/`, `windows/`, `linux/`) that has a connected device; G2 validates on all of them. A fixed device id still works. Running the app rewrites platform build files (`Podfile`, `project.pbxproj`); after G2 the workflow reverts what changed during verify under `g2_build_paths` only, so they do not read as `REVISION_CHANGED`. Any other change still does.

## When to use the full flow vs `/fix`

Use the **full flow** when the change spans several files or modules, involves design decisions, or you want a written record of intent and approach. Use **`/fix`** for a single-cause bug where the fix is obvious once the root cause is found.
