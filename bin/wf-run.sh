#!/usr/bin/env bash
# ~/.claude/smart-flow is a link to the repo: the runner sits next to bin/ there.
set -euo pipefail
ROOT="$(cd "$(dirname "$(realpath "$0")")/.." && pwd)"
exec node "$ROOT/runner/wf-run.mjs" "$@"
