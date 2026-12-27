#!/usr/bin/env bash
# /setup's script: status, profile and tracker writes. HOME is a temp dir with the repo installed into it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail() { echo "FAIL: $*" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
CLAUDE_SETUP_DIR="${CLAUDE_SETUP_DIR:-$ROOT/../claude-setup}"
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; unset CLAUDE_HOME
mkdir -p "$HOME/.claude"
"$ROOT/install.sh" >/dev/null 2>&1
SETUP="$ROOT/bin/setup.py"; LOCAL="$HOME/.claude/smart-flow.local"; DRAFT="$ROOT/tests/fixtures/node-ts.draft.json"

commit_all() { git -C "$1" init -q; git -C "$1" add -A; git -C "$1" -c user.email=t@t -c user.name=t commit -qm init; }
ts_project() {
  cp -R "$ROOT/tests/fixtures/node-ts" "$1"
  printf '{"name": "%s", "devDependencies": {"typescript": "5"}}\n' "$2" > "$1/package.json"
  commit_all "$1"
}
snapshot() { (cd "$1" && find . -not -path './.git/*' -not -path './.claude/worktrees/*' -not -path '*/node_modules/*' \( -type f -o -type l \) -print0 | sort -z | xargs -0 shasum 2>/dev/null) || true; }
field() { python3 -c 'import json,sys; d=json.load(sys.stdin)
for k in sys.argv[1].split("."): d=d[k]
print(d)' "$1"; }
refused() { local why=$1; shift; ! "$@" >/dev/null 2>"$T/err" || fail "accepted: $why"; grep -q "$why" "$T/err" || fail "expected '$why', got: $(cat "$T/err")"; }

P="$T/shop"; ts_project "$P" "@acme/shop"
GO="$T/goapp"; mkdir -p "$GO"; printf 'module example.com/goapp\n' > "$GO/go.mod"; commit_all "$GO"

echo "- setup: a native stack is ok and status writes nothing"
snapshot "$HOME" > "$T/h0"; snapshot "$GO" > "$T/g0"; snapshot "$ROOT" > "$T/r0"
python3 "$SETUP" status --repo "$GO" > "$T/out"
[ "$(field stack.state < "$T/out")" = ok ] || fail "native: $(cat "$T/out")"
diff <(snapshot "$HOME") "$T/h0" && diff <(snapshot "$GO") "$T/g0" || fail "status wrote something"

echo "- setup: nothing is written without a matching confirmation"
snapshot "$P" > "$T/p0"
[ "$(python3 "$SETUP" status --repo "$P" | field stack.state)" = missing ] || fail "expected missing"
python3 "$SETUP" profile plan --repo "$P" --input "$DRAFT" > "$T/plan"
DIGEST=$(field digest < "$T/plan"); PROF="$LOCAL/stacks/acme-shop.json"
refused "confirmação" python3 "$SETUP" profile apply --repo "$P" --input "$DRAFT"
refused "confirmação" python3 "$SETUP" profile apply --repo "$P" --input "$DRAFT" --confirm stale
[ ! -e "$LOCAL" ] || fail "something was written unconfirmed"

echo "- setup: the applied profile is accepted by the schema, validates, and is this package's alone"
python3 "$SETUP" profile apply --repo "$P" --input "$DRAFT" --confirm "$DIGEST" >/dev/null
[ -f "$PROF" ] || fail "profile not written"
refused "nunca validado" python3 "$ROOT/bin/stacks.py" show acme-shop
[ "$(python3 "$SETUP" status --repo "$P" | field stack.state)" = blocked ] || fail "expected blocked"
python3 - "$ROOT/bin/stack-validate.py" acme-shop --project "$P" >"$T/out" <<'PY' || fail "validation: $(cat "$T/out")"
import os, pty, sys
pid, fd = pty.fork()
if pid == 0:
    os.execvp("python3", ["python3", *sys.argv[1:]])
out, sent = b"", False
while True:
    try:
        chunk = os.read(fd, 4096)
    except OSError:
        break
    if not chunk:
        break
    out += chunk
    if not sent and b"[s/N]" in out:
        os.write(fd, b"s\n"); sent = True
sys.stdout.write(out.decode(errors="replace"))
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
PY
[ "$(python3 "$SETUP" status --repo "$P" | field stack.state)" = ok ] || fail "expected ok after validation"
O="$T/other"; ts_project "$O" "other"
refused "nenhum profile" python3 "$ROOT/bin/stacks.py" resolve --repo "$O"

echo "- setup: repeating an apply changes no byte nor mtime, and a replacement needs --overwrite"
stamp() { python3 -c 'import os,sys; print(os.stat(sys.argv[1]).st_mtime_ns)' "$1"; }
BEFORE=$(stamp "$PROF")
[ "$(python3 "$SETUP" profile apply --repo "$P" --input "$DRAFT" --confirm "$DIGEST" | field result)" = "sem alteração" ] || fail "repeat"
[ "$(stamp "$PROF")" = "$BEFORE" ] || fail "mtime changed"
sed 's/debugger;/debugger; \/\/ x/' "$DRAFT" > "$T/draft2.json"
D2=$(python3 "$SETUP" profile plan --repo "$P" --input "$T/draft2.json" | field digest)
refused "overwrite" python3 "$SETUP" profile apply --repo "$P" --input "$T/draft2.json" --confirm "$D2"
diff <(snapshot "$P") "$T/p0" || fail "project touched"
diff <(snapshot "$ROOT") "$T/r0" || fail "checkout touched"
[ -z "$(find "$HOME/.claude" -name '.*.json.*')" ] || fail "temporary left behind"

echo "- setup: bad drafts are refused"
N="$T/noname"; mkdir -p "$N"; echo '{}' > "$N/package.json"; commit_all "$N"
refused "não declara um nome" python3 "$SETUP" profile plan --repo "$N" --input "$DRAFT"
sed 's#src/sf_probe.ts"#../escape.ts"#' "$DRAFT" > "$T/bad.json"
refused "probe lint" python3 "$SETUP" profile plan --repo "$O" --input "$T/bad.json"
refused "já resolve" python3 "$SETUP" profile plan --repo "$GO" --input "$DRAFT"

echo "- setup: a profile name already serving another project is not taken over"
S="$T/slug"; ts_project "$S" "acme-shop"
refused "deixaria de reconhecê-lo" python3 "$SETUP" profile plan --repo "$S" --input "$DRAFT"

echo "- setup: a nested name is not the package name"
A="$T/nested"; ts_project "$A" "someone-else"
printf '{"name": "someone-else", "author": {"name": "@acme/shop"}}\n' > "$A/package.json"
refused "nenhum profile" python3 "$ROOT/bin/stacks.py" resolve --repo "$A"
[ "$(python3 "$ROOT/bin/stacks.py" resolve --repo "$P")" = acme-shop ] || fail "top-level name"

echo "- setup: a comment on the go.mod module line does not hide it"
python3 - "$ROOT/bin" <<'EOF' || fail "go.mod identity"
import re, sys
sys.path.insert(0, sys.argv[1])
import setup
text = "module example.com/x // old\n"
assert re.search(setup.identity("go.mod", text)[1]["detect_regex"], text, re.M)
EOF

echo "- setup: without claude-setup the tracker and PR are blocked and nothing else"
python3 "$SETUP" status --repo "$P" > "$T/out"
[ "$(field tracker.state < "$T/out")" = blocked ] && [ "$(field pr.state < "$T/out")" = blocked ] || fail "$(cat "$T/out")"
grep -q claude-setup "$T/out" || fail "reason does not name claude-setup"
echo '{"tracker": {"kind": "linear", "team": "lc"}}' > "$T/t.json"
refused "claude-setup" python3 "$SETUP" tracker plan --repo "$P" --input "$T/t.json"

if [ ! -f "$CLAUDE_SETUP_DIR/bin/tracker.py" ]; then
  echo "SKIP setup tracker: claude-setup not found (set CLAUDE_SETUP_DIR)"
  exit 0
fi
mkdir -p "$HOME/.claude/bin" "$HOME/.claude/skills/pr-open" "$HOME/.claude/workflow"
ln -s "$CLAUDE_SETUP_DIR/bin/tracker.py" "$HOME/.claude/bin/tracker.py"
CFG="$HOME/.claude/workflow/.dashboard.json"
seed() {
  python3 - "$CFG" "$T" <<'PY'
import json, sys
cfg, t = sys.argv[1:]
json.dump({"zeta": 1, "orgs": [{"name": "Ação", "extra": True, "roots": [t + "/shop"], "tracker": {"kind": "ado", "org": "o", "project": "p", "custom": 2}},
                               {"name": "other", "roots": [t + "/elsewhere/deep"]}], "lastOrg": "other"}, open(cfg, "w"), ensure_ascii=False)
PY
}
apply_tracker() {
  local repo=$1; shift
  local d; d=$(python3 "$SETUP" tracker plan --repo "$repo" --input "$T/t.json" | field digest)
  python3 "$SETUP" tracker apply --repo "$repo" --input "$T/t.json" --confirm "$d" "$@"
}

echo "- setup: PR is ok only when gh sees a GitHub repo, and says why otherwise"
git -C "$P" remote add origin https://dev.azure.com/o/p/_git/r
mkdir -p "$T/bin"
printf '#!/bin/sh\n[ "$1 $2" = "repo view" ] || exit 2\necho "no known GitHub host" >&2; exit 1\n' > "$T/bin/gh"; chmod +x "$T/bin/gh"
PATH="$T/bin:$PATH" python3 "$SETUP" status --repo "$P" > "$T/out"
[ "$(field pr.state < "$T/out")" = missing ] && grep -q "no known GitHub host" "$T/out" || fail "non-GitHub origin: $(cat "$T/out")"
printf '#!/bin/sh\nexit 0\n' > "$T/bin/gh"
[ "$(PATH="$T/bin:$PATH" python3 "$SETUP" status --repo "$P" | field pr.state)" = ok ] || fail "GitHub origin"
git -C "$P" remote remove origin

echo "- setup tracker: each kind is written as tracker.py reads it, keeping everything else"
for spec in \
  '{"kind":"ado","org":"Org X","project":"Proj","base":"release"}' \
  '{"kind":"jira","site":"https://x.atlassian.net/","project":"lc","email":"a@b.c"}' \
  '{"kind":"linear","team":"lc"}'; do
  seed; cp "$CFG" "$T/seed.json"; echo "{\"tracker\": $spec}" > "$T/t.json"
  apply_tracker "$P" --overwrite >/dev/null
  python3 - "$T/seed.json" "$CFG" "$spec" "$(python3 "$HOME/.claude/bin/tracker.py" resolve "$P")" <<'PY' || fail "tracker: $spec"
import json, sys
before, after = (json.load(open(p)) for p in sys.argv[1:3])
spec, got = json.loads(sys.argv[3]), json.loads(sys.argv[4])["tracker"]
assert got == after["orgs"][0]["tracker"] and got["kind"] == spec["kind"] and got["custom"] == 2, got
assert got.get("site", "x.atlassian.net") == "x.atlassian.net" and got.get("team", "LC") == "LC", got
assert spec["kind"] == "ado" or "org" not in got, got
for doc in (before, after):
    del doc["orgs"][0]["tracker"]
assert json.dumps(before) == json.dumps(after), after
PY
  [ "$(apply_tracker "$P" | field result)" = "sem alteração" ] || fail "tracker repeat"
done
[ "$(python3 "$SETUP" status --repo "$P" | field tracker.state)" = ok ] || fail "tracker status"

echo "- setup tracker: a new org, and every refusal leaves the file as it was"
seed; cp "$CFG" "$T/seed.json"
refused "overwrite" apply_tracker "$P"
ln -s "$T/elsewhere" "$T/link"; mkdir -p "$T/elsewhere/deep"
refused_draft() { echo "$2" > "$T/t.json"; refused "$1" python3 "$SETUP" tracker plan --repo "$3" --input "$T/t.json"; cmp -s "$CFG" "$T/seed.json" || fail "file changed: $1"; }
L='"tracker":{"kind":"linear","team":"LC"}'
refused_draft "informe org.name" "{$L}" "$O"
for name in "" "a/b" "Sem org"; do refused_draft "nome de org inválido" "{\"org\":{\"name\":\"$name\"},$L}" "$O"; done
refused_draft "já existe" "{\"org\":{\"name\":\"other\"},$L}" "$O"
refused_draft "sobrepõe" "{\"org\":{\"name\":\"new\",\"root\":\"$T\"},$L}" "$O"
W="$T/elsewhere/deep/repo"; mkdir -p "$W"; echo x > "$W/f"; commit_all "$W"
seed; python3 - "$CFG" "$T" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["orgs"][1]["roots"] = [sys.argv[2] + "/link/deep/repo/sub"]; json.dump(d, open(sys.argv[1], "w"))
PY
cp "$CFG" "$T/seed.json"
refused_draft "sobrepõe" "{\"org\":{\"name\":\"new\"},$L}" "$W"
refused_draft "precisa ser um objeto" "{\"org\":\"x\",$L}" "$P"
refused_draft "falta org" '{"tracker":{"kind":"ado","project":"p"}}' "$P"
refused_draft "falta email" '{"tracker":{"kind":"jira","site":"s","project":"LC"}}' "$P"
refused_draft "falta team" '{"tracker":{"kind":"linear"}}' "$P"
refused_draft "inválido" '{"tracker":{"kind":"jira","site":"s","project":"L-C","email":"e"}}' "$P"
refused_draft "campo não aceito" '{"tracker":{"kind":"linear","team":"LC","token":"x"}}' "$P"
echo '{broken' > "$CFG"; cp "$CFG" "$T/seed.json"
refused_draft "não é JSON" "{$L}" "$P"
[ "$(python3 "$SETUP" status --repo "$P" | field tracker.state)" = blocked ] || fail "corrupt config"
rm "$CFG"; echo "{\"org\":{\"name\":\"fresh\"},$L}" > "$T/t.json"
apply_tracker "$O" >/dev/null
[ "$(python3 "$HOME/.claude/bin/tracker.py" resolve "$O" | field org)" = fresh ] || fail "new org"
