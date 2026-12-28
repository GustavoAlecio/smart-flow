# Smart Flow

**Spec-driven delivery for [Claude Code](https://claude.com/claude-code). You approve the design and review what matters; the pipeline does the rest and has to prove it.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/tag/GustavoAlecio/smart-flow?label=release)](CHANGELOG.md)

Describe a change. Smart Flow writes the spec, challenges it, plans against your code, implements with the cheapest model that passes the gates, and opens the PR once the result is proven, or once you explicitly accept that it isn't.

![Architecture review page: chosen approach, dropped alternative, decisions and a map of the pieces](docs/assets/plan-review.png)

<sub>The plan review page, with sample data. Its interface is currently in Portuguese.</sub>

## How it works

```mermaid
flowchart TD
    A([Describe the change]) --> B["/specify<br/>business spec"]
    B --> C["/challenge-spec<br/>adversarial review"]
    C --> D["/plan<br/>technical plan and map"]
    D --> E{{"You review<br/>the design"}}
    E -- adjust --> D
    E -- approve --> F["/tasks<br/>atomic tasks"]
    F --> G["/implement<br/>model ladder and gates"]
    G --> H["/verify<br/>architecture review and QA"]
    H -- fails --> G
    H -- verified --> I{{"You review<br/>the points of the diff"}}
    I -- change it --> G
    I -- fine --> J([Pull request])

    classDef human fill:#b8430c,stroke:#b8430c,color:#fff
    class E,I human
```

The orange steps are your reviews. With `/auto` on, it otherwise stops only when something goes wrong or needs a risky action.

## Quick start

```bash
git clone https://github.com/GustavoAlecio/smart-flow.git
```

```bash
cd smart-flow && (cd runner && npm ci) && ./install.sh
```

The gates call reviewer agents by name. For your own stack profile this repo ships `sf-correctness`, `sf-security`, `sf-testing` and `sf-architecture`; the built-in Flutter, Go and Python profiles take theirs (all but Flutter's `sf-testing`) from [claude-setup](https://github.com/GustavoAlecio/claude-setup). That repo also provides `/pr-open`, which `/complete` uses to open the pull request:

```bash
git clone https://github.com/GustavoAlecio/claude-setup.git
```

```bash
cd claude-setup && ./install.sh agents-flutter ado-flow
```

Use `agents-backend` instead of `agents-flutter` for Go or Python.

Then open your project in Claude Code. `/setup` checks that the repo is ready: it creates a local stack profile when no built-in one fits, sets the org's tracker and says what is missing to open a PR.

After that, describe what you want:

```
/specify let users get a reminder 15 minutes before a favourite match
```

| Command | Use it for |
|---|---|
| `/setup` | Getting a repo ready: stack, tracker, PR |
| `/status` | Where the cycle is and what comes next |
| `/fix` | A simple bug, without the pipeline |
| `/auto` | Fewer confirmations between stages |
| `/adr` | Architecture Decision Records |

## Why you can trust the result

- **Gates without opinions.** Format, analyze and tests run with no model involved.
- **Escalation, not repetition.** A failed task rolls back and moves up: `haiku → sonnet → opus → fable`.
- **Verified means proven.** [Code decides](workflows/smart-verify.js), not the agent: every reviewer passes and nothing is left failed or untested.

## Supported stacks

**Flutter** (the most exercised, with QA on the running app), **Dart packages**, **Go** and **Python (uv)**. Another stack? Write a [local profile](docs/smart-flow.md#your-own-stack): nothing goes to the repo, and it runs only after a validator proves that broken code fails.

## Requirements

Claude Code, Python 3.9+, Node 18+, git and macOS. Flutter QA also needs the Dart MCP server and a device.

> [!NOTE]
> A cycle runs many agent sessions, in `auto` mode by default, and uses far more tokens than a single prompt. The review page is still in Portuguese.

## Learn more

[Full reference](docs/smart-flow.md) (configuration, gates, evals) · [Decisions](docs/adr/INDEX.md) · [Changelog](CHANGELOG.md)

Pre-1.0, with more than 150 recorded cycles. MIT licensed.
