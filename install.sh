#!/usr/bin/env bash
# smart-flow installer — links this checkout into ~/.claude:
#   ~/.claude/smart-flow                  -> the repo (bin/, stacks/, runner/)
#   ~/.claude/{skills,agents,workflows}/* -> one link per item, where Claude Code looks for them
# Usage:
#   ./install.sh               # install
#   ./install.sh --dry-run     # show what would change
#   ./install.sh --take-over   # also replace links that point into another checkout
#   ./install.sh --uninstall   # remove only the links that point into this repo

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${CLAUDE_HOME:-$HOME/.claude}"
DRY_RUN=0
UNINSTALL=0
TAKE_OVER=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --uninstall) UNINSTALL=1 ;;
    --take-over) TAKE_OVER=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \?//'; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

ours() { case "$(readlink "$1")" in "$REPO_DIR" | "$REPO_DIR"/*) return 0 ;; esac; return 1; }

if [ "$UNINSTALL" -eq 1 ]; then
  for link in "$CLAUDE_DIR/smart-flow" "$CLAUDE_DIR"/skills/* "$CLAUDE_DIR"/agents/* "$CLAUDE_DIR"/workflows/*; do
    [ -L "$link" ] && ours "$link" || continue
    if [ "$DRY_RUN" -eq 1 ]; then echo "  [dry-run] remove $link"; else rm "$link"; echo "  removed $link"; fi
  done
  exit 0
fi

link_one() {
  local src="$1" dest="$2"
  if [ -e "$dest" ] && [ ! -L "$dest" ]; then
    echo "  skipped $dest (real file or dir; move it away to install)" >&2
    return
  fi
  # Another checkout (e.g. claude-setup) may own this name: replacing its link silently would break it.
  if [ -L "$dest" ] && ! ours "$dest" && [ "$TAKE_OVER" -eq 0 ]; then
    echo "  skipped $dest (links to $(readlink "$dest"); rerun with --take-over to replace)" >&2
    return
  fi
  if [ "$DRY_RUN" -eq 1 ]; then echo "  [dry-run] $dest -> $src"; return; fi
  ln -sfn "$src" "$dest"
  echo "  linked $dest"
}

[ "$DRY_RUN" -eq 1 ] || mkdir -p "$CLAUDE_DIR/skills" "$CLAUDE_DIR/agents" "$CLAUDE_DIR/workflows"
link_one "$REPO_DIR" "$CLAUDE_DIR/smart-flow"
for d in "$REPO_DIR"/skills/*/; do link_one "${d%/}" "$CLAUDE_DIR/skills/$(basename "$d")"; done
for f in "$REPO_DIR"/agents/*.md; do link_one "$f" "$CLAUDE_DIR/agents/$(basename "$f")"; done
for f in "$REPO_DIR"/workflows/*.js; do link_one "$f" "$CLAUDE_DIR/workflows/$(basename "$f")"; done

# G1 and G2 run agents by the names the stack profiles give; a missing one blocks the gate, so say it now.
missing=$(python3 - "$REPO_DIR/stacks" "$CLAUDE_DIR/agents" <<'PY'
import json, pathlib, sys
stacks, agents = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
for prof in sorted(stacks.glob("*.json")):
    p = json.loads(prof.read_text())
    names = [*p.get("g1_reviewers", []), p.get("g1_task_reviewer"), p.get("g2_agent")]
    for n in sorted({n for n in names if n and n != "general-purpose"}):
        if not (agents / f"{n}.md").exists():
            print(f"  {prof.stem}: {n}")
PY
)
if [ -n "$missing" ]; then
  echo
  echo "Agents the stack profiles name but ~/.claude/agents lacks (the gates of that stack stop without them):"
  echo "$missing"
fi
[ -d "$REPO_DIR/runner/node_modules" ] || echo "Run once: (cd \"$REPO_DIR/runner\" && npm ci)"
