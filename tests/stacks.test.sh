#!/usr/bin/env bash
# User stack profiles: resolution, validation and refusal to run. HOME is a temp dir with the repo linked in.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail() { echo "FAIL: $*" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; unset CLAUDE_HOME
mkdir -p "$HOME/.claude/smart-flow.local/stacks"; ln -s "$ROOT" "$HOME/.claude/smart-flow"
LOCAL="$HOME/.claude/smart-flow.local"; PROF="$LOCAL/stacks/node-ts.json"; REC="$LOCAL/validations/node-ts.json"
BIN="$ROOT/bin"
P="$T/project"; cp -R "$ROOT/tests/fixtures/node-ts" "$P"; git -C "$P" init -q; echo .env > "$P/.gitignore"; echo SECRET=1 > "$P/.env"
git -C "$P" add -A; git -C "$P" -c user.email=t@t -c user.name=t commit -qm init

# Answers the prompt through a real pseudo terminal.
tty_run() {
  python3 - "$1" "$BIN/stack-validate.py" node-ts --project "$P" <<'PY'
import os, pty, sys
answer, argv = sys.argv[1], sys.argv[2:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp("python3", ["python3", *argv])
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
        os.write(fd, (answer + "\n").encode()); sent = True
sys.stdout.write(out.decode(errors="replace"))
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
PY
}
edit() { python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); exec(sys.argv[2]); json.dump(d,open(p,"w"))' "$PROF" "$1"; }
reset() { cp "$ROOT/tests/fixtures/node-ts.profile.json" "$PROF"; rm -f "$REC" "$T/marker"; }
snapshot() { local dir=$1; shift; (cd "$dir" && find . -type f -not -name '*.pyc' -not -path '*/node_modules/*' "$@" -print0 | sort -z | xargs -0 shasum) ; }
# git activity and worktrees of other sessions change under the checkout while the test runs
OTHERS=(-not -path './.git/*' -not -path './.claude/worktrees/*')

echo "- stacks: the user profile is resolved and runs nothing before validation"
reset
[ "$(python3 "$BIN/stacks.py" resolve --repo "$P")" = node-ts ] || fail "resolve"
CP=$("$BIN/wf-checkpoint.sh" create "$P")
! python3 "$BIN/gate_g0.py" --repo "$P" --stack node-ts --checkpoint "$CP" 2>"$T/err" >/dev/null || fail "unvalidated profile ran"
grep -q "nunca validado" "$T/err" || fail "reason: $(cat "$T/err")"

echo "- stack-validate: without a terminal or a yes nothing runs"
edit "d['setup']=[['touch','$T/marker']]"
! python3 "$BIN/stack-validate.py" node-ts --project "$P" </dev/null >"$T/out" 2>&1 || fail "validated without a tty"
! tty_run n >"$T/out" || fail "validated after no"
[ ! -e "$T/marker" ] && [ ! -e "$REC" ] || fail "a command ran unconfirmed"

echo "- stack-validate: approves the fixture and leaves project and checkout untouched"
reset
snapshot "$P" > "$T/before-p"; snapshot "$ROOT" "${OTHERS[@]}" > "$T/before-r"
tty_run s >"$T/out" || fail "validation: $(cat "$T/out")"
snapshot "$P" | diff - "$T/before-p" >/dev/null || fail "project changed"
snapshot "$ROOT" "${OTHERS[@]}" | diff - "$T/before-r" >/dev/null || fail "checkout changed"
[ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "$REC")" = "$(shasum -a 256 "$PROF" | cut -d' ' -f1)" ] || fail "record sha"
CP=$("$BIN/wf-checkpoint.sh" create "$P"); echo "export const two = 2;" > "$P/src/two.ts"
python3 "$BIN/gate_g0.py" --repo "$P" --stack node-ts --checkpoint "$CP" --tests src/sum.test.ts \
  | python3 -c "import json,sys; r=json.load(sys.stdin); assert r['verdict']=='pass', r" || fail "gate_g0 on the validated profile"
rm "$P/src/two.ts"

echo "- stack-validate: a command that always succeeds is rejected"
snapshot "$P" > "$T/before-p"; snapshot "$ROOT" "${OTHERS[@]}" > "$T/before-r"
for kind in test analyze; do
  reset; edit "d['$kind']['cmd']=['true']"
  ! tty_run s >"$T/out" || fail "$kind=true approved"
  label=teste; [ $kind = analyze ] && label=lint
  grep -q "probe de $label não reprovado" "$T/out" || fail "$kind=true: $(cat "$T/out")"
  [ ! -e "$REC" ] || fail "$kind=true left a record"
  snapshot "$P" | diff - "$T/before-p" >/dev/null || fail "project changed on a rejection"
  snapshot "$ROOT" "${OTHERS[@]}" | diff - "$T/before-r" >/dev/null || fail "checkout changed on a rejection"
done

echo "- stacks: an edited profile runs nothing"
reset; tty_run s >"$T/out" || fail "validation"
edit "d['test']['cmd']=['touch','$T/marker']"
for cmd in "gate_g0.py --checkpoint $CP" "harness-audit.py --phase kickoff" "harness-audit.py --phase verify"; do
  ! python3 "$BIN/"${cmd%% *} --repo "$P" --stack node-ts ${cmd#* } >"$T/out" 2>&1 || fail "$cmd ran an edited profile"
  grep -q "alterado depois da validação" "$T/out" || fail "$cmd: $(cat "$T/out")"
done
[ ! -e "$T/marker" ] || fail "an edited command ran"

echo "- stacks: a run file cannot change the validated commands"
reset; tty_run s >"$T/out" || fail "validation"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d["test"]={"cmd":["touch",sys.argv[2]]}; json.dump(d,open(sys.argv[3],"w"))' "$PROF" "$T/marker" "$T/run.json"
! python3 "$BIN/gate_g0.py" --repo "$P" --stack node-ts --checkpoint "$CP" --profile "$T/run.json" >"$T/out" 2>&1 || fail "run override accepted"
[ ! -e "$T/marker" ] || fail "override ran"

echo "- stacks: schema rejects inline code, open runners and a clash with a native profile"
for change in "d['test']['cmd']=['bash','-c','true']" "d['test']['cmd']=['node','{files}']" \
  "d['setup']=[['bash','-c','true']]" "d['setup']=[['node','-e','1']]" "d['test']['cmd']=['npm','run','{files}']" \
  "d['test']['cmd']=['python3.12','-m','{files}']" "d['g1_reviewers']=None" "d['probes']['lint']['content']=1" "d['detect']='package.json'" "d.pop('detect_regex'); d['detect']=['pubspec.yaml']" "d['analyze'].pop('parser')"; do
  reset; edit "$change"
  ! python3 "$BIN/stack-validate.py" node-ts --project "$P" </dev/null >"$T/out" 2>&1 || fail "accepted: $change"
  ! grep -q "terminal" "$T/out" || fail "schema did not catch: $change"
  ! grep -q "Traceback" "$T/out" || fail "traceback: $change"
done

echo "- stacks: a malformed user profile does not break the others"
reset; mkdir -p "$T/goproj"; echo 'module x' > "$T/goproj/go.mod"
echo '{"name":"bad","detect":["go.mod"],"detect_regex":"("}' > "$LOCAL/stacks/bad.json"
[ "$(python3 "$BIN/stacks.py" resolve --repo "$T/goproj" 2>/dev/null)" = go ] || fail "a bad user profile broke resolve"
rm "$LOCAL/stacks/bad.json"

echo "- stacks: a name nobody registered runs nothing"
echo '{"detect":["package.json"],"source_ext":[".ts"],"generated_suffixes":[],"analyze":{"cmd":["touch","'"$T/marker"'"],"parser":"exit_code"},"test":{"cmd":["true"]}}' > "$T/run.json"
! python3 "$BIN/gate_g0.py" --repo "$P" --stack ghost --checkpoint "$CP" --profile "$T/run.json" >"$T/out" 2>&1 || fail "unregistered stack ran"
[ ! -e "$T/marker" ] || fail "unregistered command ran"

echo "- stacks: the env file reaches the commands and is part of the validation"
reset; printf 'SF_PROBE=secret-value\n' > "$LOCAL/stacks/node-ts.env"
edit "d['setup']=[['node','scripts/need-env.mjs']]"
echo 'if (process.env.SF_PROBE !== "secret-value") process.exit(1);' > "$P/scripts/need-env.mjs"
tty_run s >"$T/out" || fail "validation with env: $(cat "$T/out")"
grep -q SF_PROBE "$T/out" && ! grep -q secret-value "$T/out" || fail "env names only"
python3 "$BIN/stacks.py" show node-ts >/dev/null || fail "validated with env"
echo 'PATH=/tmp' >> "$LOCAL/stacks/node-ts.env"
! python3 "$BIN/stacks.py" show node-ts >/dev/null 2>"$T/err" || fail "edited env accepted"
grep -q "alterado depois da validação" "$T/err" || fail "reason: $(cat "$T/err")"
rm "$LOCAL/stacks/node-ts.env" "$P/scripts/need-env.mjs"

echo "- stacks: affects glued in one argument (zsh does not split a variable) resolve like separate ones"
MONO="$T/mono"; mkdir -p "$MONO/svc" "$MONO/my dir"; echo 'module x' > "$MONO/svc/go.mod"; echo 'module y' > "$MONO/my dir/go.mod"
[ "$(python3 "$BIN/stacks.py" resolve --repo "$MONO" --affects "svc/a.go svc/b.go")" = go ] || fail "glued affects"
[ "$(python3 "$BIN/stacks.py" resolve --repo "$MONO" --affects "my dir/a.go")" = go ] || fail "a path with a space was split"
LONG=$(python3 -c "print(' '.join(f'svc/internal/file_{i}.go' for i in range(300)))")
[ "$(python3 "$BIN/stacks.py" resolve --repo "$MONO" --affects "$LONG")" = go ] || fail "long glued affects"
[ "$(python3 "$BIN/stacks.py" resolve --repo "$MONO" --affects "svc/$(printf 'x%.0s' {1..400}).go")" = go ] || fail "a name too long for the disk"

echo "- stacks: native profiles resolve and load without a record"
for n in flutter dart-package go python-uv; do
  python3 "$BIN/stacks.py" show $n >/dev/null || fail "native $n"
done

echo "- stacks: the distributed reviewers make a valid user profile"
reset; CLAUDE_HOME="$HOME/.claude" "$ROOT/install.sh" >/dev/null 2>&1
edit "d['g1_reviewers']=['sf-correctness','sf-security','sf-testing','sf-architecture']"
tty_run s >"$T/out" || fail "validation with the sf reviewers: $(cat "$T/out")"
python3 "$BIN/stacks.py" show node-ts >"$T/out" || fail "show with the sf reviewers"
grep -q sf-architecture "$T/out" || fail "reviewers missing from the profile"
