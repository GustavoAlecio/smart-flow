---
name: setup
model: sonnet
description: Gets a repo ready for Smart Flow — local stack profile, org tracker and a PR diagnosis. Writes nothing to the project and nothing before the user confirms.
---

Answer in the user's language. `setup.py` below is `python3 ~/.claude/smart-flow/bin/setup.py`.

Hard rules: never run `stack-validate.py` or any command of the project; never ask for, read or write a token or password; never edit a profile or `.dashboard.json` by hand. Every write is `setup.py <item> apply`, only after the user saw what `plan` printed and said yes.

## 1. Status

```bash
REPO=$(git rev-parse --show-toplevel)
python3 ~/.claude/smart-flow/bin/setup.py status --repo "$REPO"
```

Each Bash call is a new shell: below, `"$REPO"` stands for that path, written out.

In a monorepo, when the user works in one package, add `--package <dir>` here and on every `profile` call. Without git, say the profile cannot be created and stop.

Show one line per item with its state and reason. "Ready" means `stack` and `reviewers` are `ok`; `tracker` and `pr` are optional and listed as pending. With everything `ok`, say so and stop.

## 2. Stack profile

Only when `stack` is `missing`, or `blocked` on a user profile the user wants corrected. `blocked` as "nunca validado" or "alterado" needs no new profile: print the `action` command and go on. A native profile that resolves the repo is never replaced.

1. Read the manifest, its scripts, `Makefile`, CI config and `CLAUDE.md`. For `analyze` (lint or typecheck), `test` and `setup` (dependency install), take only commands the project declares, and say where each came from. Ask for any it does not declare; never make one up. Commands are argv lists with no shell or inline code, `analyze` and `test` take `{files}`, and a runner needs a concrete target before it (`npx --no-install eslint`, not `npm run`).
2. Write the draft to a temp file outside the repo:

```json
{"source_ext": [".ts"], "generated_suffixes": [".d.ts"], "setup": [["npm", "ci"]],
 "analyze": {"cmd": ["npx", "--no-install", "eslint", "{files}"]},
 "test": {"cmd": ["npx", "--no-install", "vitest", "run", "{files}"]},
 "probes": {"test_glob": "*.test.ts",
   "lint": {"path": "src/sf_probe.ts", "content": "debugger;\n"},
   "test": {"path": "src/sf_probe.test.ts", "content": "<a test that fails>"}}}
```

The probes are new files the validation creates in its throwaway copy: the lint one must be rejected by `analyze`, the test one must fail under `test`. Add `marker` when the repo has more than one manifest.

3. `setup.py profile plan --repo "$REPO" --input <draft>`. An error names what to fix. Show `content` (with probes) and, with `replaces`, the current one, warning that its validation is lost.
4. On yes: `setup.py profile apply --repo "$REPO" --input <draft> --confirm <digest>` (`--overwrite` when `replaces`).
5. Tell the user to run `next` in their own terminal. Warn first that validation needs existing tests and a lint-clean tree, and copies only that directory, so a workspace with its lockfile at the root does not validate.

## 3. Tracker

Only when `tracker` is `missing` and the user wants one. Ask the kind and its fields: `ado` org, project; `jira` site, project key, email; `linear` team key, workspace (optional). `"base": "release"` only if branches start from the latest `release/*`. A repo in no org also needs `org.name`, and `org.root` when the user wants a folder above the repo.

```json
{"org": {"name": "acme"}, "tracker": {"kind": "linear", "team": "LC"}}
```

`setup.py tracker plan --repo "$REPO" --input <draft>`: show the org, `current` and `new`, and say the change applies to every repo of that org. On yes, `apply` with `--confirm <digest>` (`--overwrite` when `replaces`).

Then say where the credential goes, without asking for it: ADO `AZURE_DEVOPS_EXT_PAT` or `~/.claude/.ado_pat`; Jira `JIRA_API_TOKEN` or `~/.claude/.jira_token`; Linear through `/mcp`.

## 4. Close

Delete the draft files. Run `status` again and report what is still pending, each with its `action`.
