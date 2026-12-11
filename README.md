# Smart Flow

A spec-driven delivery pipeline for [Claude Code](https://claude.com/claude-code). You describe a change; the flow writes a spec, attacks it, plans it against the real code, splits it into tasks, implements each task with the cheapest model that passes the gates, verifies the result against the acceptance criteria, and stops once: before the pull request.

It is a set of Claude Code skills, agents and workflows, plus the Python and Node scripts that make the decisions an LLM should not make.

## The pipeline

```
/specify → /challenge-spec → /plan → /tasks → /implement → /verify → /complete
```

| Stage | What happens |
|---|---|
| `/specify` | Turns the description into a business spec grounded in the code: current state, rules, acceptance criteria, out of scope. Splits big scopes into phases. |
| `/challenge-spec` | A `spec-challenger` agent hunts for unverifiable criteria, missing states, contradictions with the code and hidden scope. Fixes are applied. |
| `/plan` | A technical plan grounded in the code, the repo's rules and its ADRs, with an architecture map of the pieces it will build. Large or structural changes go through a Tree of Thoughts workflow with independent judges. |
| `/tasks` | Ordered, atomic tasks, each with its files, its tests, a risk level and a starting model. A deterministic check rejects plans G0 cannot pass by construction. |
| `/implement` | Runs every task through the model ladder and the per-task gates. |
| `/verify` | Architecture review of the whole cycle (G1) and QA of each acceptance criterion with tests and the running app (G2). A failure re-enters the ladder. |
| `/complete` | Proposes ADRs, turns repeated failures into lessons, updates routing stats, asks the PR gate, opens the PR and archives the cycle. |

`/fix` is the light path for bugs, `/status` shows where a cycle stands, `/auto` toggles the autopilot and `/adr` manages decision records.

## One human gate

Every stage writes a short decision brief into the cycle report. Only the `pr` gate asks: it shows the points of the diff worth a look, anchored to file and line, plus the pieces built outside the plan and the planned pieces that were never built. Each point is "fine" or "change it"; a change becomes a task and the cycle goes back to `/implement`.

The spec, plan and tasks gates pass on their own. Across 106 recorded questions at those gates, nobody picked an option other than the one the author assumed ([ADR 0001](docs/adr/0001-only-the-pr-gate-asks.md)). List them in `~/.claude/workflow/gates.json` to stop there anyway.

Some stops are not gates and always ask: a blocking spec challenge, a plan that turns out infeasible, an exhausted ladder, an unverified cycle, and every risky git action.

## The model ladder

Each task starts at a tier chosen from its size and risk (`haiku` for small, `sonnet` for medium, `opus` for large, one step up for high risk) and climbs `haiku → sonnet → opus → fable` only when it fails. After every attempt:

- **G0** runs format, codegen, analyze and the task's own tests. No model involved: a red test fails the attempt.
- **G1** is an architecture review by the stack's reviewer agents.

A failed attempt rolls the tree back to the last checkpoint, a git tree object rather than a commit, and the next attempt gets the findings. The same failure repeating across tiers stops the ladder with a diagnosis instead of burning the next model. `routing-stats.py` learns from archived cycles and overrides the starting tier when a size and risk combination keeps escalating.

## Verification is code

The verify verdict is computed by `decide` in `workflows/smart-verify.js`, fail-closed: `verified` needs every reviewer passing, QA passing, at least one criterion proven with evidence, nothing failed, partial or untestable, and the tree on disk unchanged since the run started. `wf_gate.py complete-check` refuses to close a cycle on anything else; the only way past it is a reason and risks the user confirms in a macOS dialog an agent cannot click.

## Install

Requirements: Claude Code, Python 3.9+, Node 18+, git. Flutter projects need the Dart MCP server for G2.

```bash
git clone https://github.com/GustavoAlecio/smart-flow.git
cd smart-flow
(cd runner && npm install)
./install.sh
```

`install.sh` links the repo to `~/.claude/smart-flow` and each skill, agent and workflow into `~/.claude`. It never replaces a link that belongs to another checkout unless you pass `--take-over`, `--dry-run` shows what would change and `--uninstall` removes only its own links.

The G1 reviewer agents are named by the stack profiles in `stacks/` (for Flutter: `flutter-architecture`, `flutter-correctness`, `dart-correctness`) and are not part of this repo; the installer lists the ones it cannot find. They ship with [claude-setup](https://github.com/GustavoAlecio/claude-setup), or you can point the profile at your own.

To track tokens per cycle, add a `Stop` hook running `python3 ~/.claude/smart-flow/bin/track-tokens.py`.

## Where things live

Cycle state lives outside your repo, in `~/.claude/workflow/<project>/`: `current.json` (the cycle's spine), `report.json` (stages, decisions, gates), the spec, plan and tasks, and `runs/` with each workflow's events and results. Finished cycles are archived under `~/.claude/projects/<project>/history/`, which routing and the dashboard read. Lessons stay in `~/.claude/projects/<project>/lessons.md` across cycles.

```
skills/      the pipeline stages, one SKILL.md each
agents/      spec-challenger, dev-implementer, qa-flutter, gate-critic
workflows/   smart-implement, smart-verify, tot-plan
runner/      runs the workflows on the Claude Agent SDK, outside the Workflow tool
bin/         report, gates, checkpoints, harness audit, metrics
stacks/      per-stack profiles: detection, G0 commands, reviewers, G2 device
docs/        the full reference (docs/smart-flow.md) and the ADRs
tests/       ./tests/run.sh
```

## Status

Tag `v0` is the flow as it ran in daily use before it left its original repository. `main` is moving towards `v1`: one human gate, shorter English skills. The flow has shipped more than 150 recorded cycles, mostly in Flutter; the Go, Python and Dart package profiles are younger.

MIT licensed.
