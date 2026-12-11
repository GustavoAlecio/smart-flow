---
name: adr
description: Manages the repo's Architecture Decision Records in docs/adr/ — new, accept, supersede, deprecate, list, show, reindex, propose (from a cycle's decisions). ADRs are immutable; a changed decision is a supersede.
---

Usage: `/adr <subcommand> [args]`; no subcommand is `list`.

```bash
REPO=$(git rev-parse --show-toplevel)
ADR_DIR="$REPO/docs/adr"
source ~/.claude/smart-flow/bin/get-project.sh
WF_DIR="$HOME/.claude/workflow/$(get-project-name)"
SUBMODULE=$(git -C "$ADR_DIR" rev-parse --show-superproject-working-tree 2>/dev/null)
```

A non-empty `SUBMODULE` means `docs/adr` lives in another repo: `new`, `supersede` and `reindex` refuse with one line, and `propose` writes the candidates to `$WF_DIR/adr-candidates.md` (`/pr-open --from-complete` attaches it to the PR) instead of ADRs.

## Format

`docs/adr/NNNN-<slug>.md`, written in the repo's language:

```markdown
---
id: NNNN
title: <the decision in one sentence>
status: proposed | accepted | deprecated | superseded
date: YYYY-MM-DD
affects: ["lib/features/**/bloc/**"]
supersedes: []
superseded_by: []
tags: []
---

# NNNN — <title>

## Context
## Decision
## Alternatives considered
## Consequences
## Related
```

`affects` ties the ADR to the flow: `/plan`, G1 and the implementer read only `accepted` ADRs whose globs match the files touched. Always fill it.

## Subcommands

- **new `<title>`**: id from `python3 ~/.claude/smart-flow/bin/adr-index.py next-id "$REPO"`; ask for context, decision, alternatives and `affects` (propose globs from the code); status `proposed`; reindex.
- **accept `<id>`**: `proposed` to `accepted`; reindex.
- **supersede `<id>` `<new title>`**: new ADR with `supersedes: [<id>]`; in the old one change only `status: superseded` and `superseded_by`; reindex.
- **deprecate `<id>`**: `status: deprecated` and one line in Consequences with the reason; reindex.
- **list**: show `INDEX.md`, reindexing first when stale.
- **show `<id>`**: the content and the ADRs linked by wikilink or supersedes.
- **reindex**: `python3 ~/.claude/smart-flow/bin/adr-index.py reindex "$REPO"`.
- **propose**: called by `/complete` with candidate decisions (from `tot-plan` and the implementer's `decisions`). Drop the trivial ones and those an ADR already covers, show the rest and create them as `proposed` after the user's OK.

Never edit the Context or Decision of an `accepted` ADR: supersede it. In a repo without `docs/adr/`, create the folder and an empty `INDEX.md` through reindex; never invent past ADRs the user did not point to.
