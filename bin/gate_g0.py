#!/usr/bin/env python3
"""
G0 — deterministic gate (format, codegen, analyze, task tests). No LLM judgment.

  gate_g0.py --repo R --stack flutter --checkpoint TREE [--tests a,b] [--run-dir D --task T --attempt N --tier X]
             [--no-fix] [--suite] [--red [--red-exempt REASON]]

Prints a verdict JSON (same shape the LLM gates return) plus `snapshot`: the tree after autofix,
which becomes the next task's checkpoint when this attempt passes.

--red also requires at least one of the task's new or changed tests to fail on the code before the task (see red_proof).
"""
import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stacks  # noqa: E402
from wf_gate import is_test, resolve_ref  # noqa: E402

BIN = Path.home() / ".claude" / "smart-flow" / "bin"
STACKS = Path.home() / ".claude" / "smart-flow" / "stacks"
BLOCKING = {"critical", "major"}
TAIL = 4000
RED_TIMEOUT = 300
NO_ANSWER = (124, 127)  # sh() codes for a timeout and a missing command


def sh(cmd, cwd, timeout=900, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s: {' '.join(cmd)}"
    except FileNotFoundError as e:
        return 127, "", str(e)


def checkpoint(*args):
    return subprocess.run([str(BIN / "wf-checkpoint.sh"), *args], capture_output=True, text=True, check=True).stdout


def pkg_root(path: Path, repo: Path, markers):
    d = path.parent
    while True:
        if any((d / m).exists() for m in markers):
            return d
        if d == repo or d == d.parent:
            return repo
        d = d.parent


def pkgs(files):
    # Go tooling works per package, not per file: `a/b/x_test.go` -> `./a/b`.
    dirs = sorted({str(Path(f).parent) for f in files})
    return ["./" + d if d != "." else "." for d in dirs]


def expand(cmd, files, prefix):
    out = []
    for c in cmd:
        if c == "{files}":
            out.extend(files)
        elif c == "{pkgs}":
            out.extend(pkgs(files))
        else:
            out.append(c)
    return prefix + out if prefix and out[0] in ("dart", "flutter") else out


def stack_env(stack):
    env = dict(os.environ)
    # A user profile reads only its own env file, which its validation record covers.
    user = not (stacks.NATIVE_DIR / f"{stack}.json").exists() and (stacks.local_dir() / "stacks" / f"{stack}.json").exists()
    f = stacks.env_path(stack) if user else STACKS / f"{stack}.env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    return env


def group(paths, repo, markers):
    g = {}
    for p in paths:
        root = pkg_root(repo / p, repo, markers)
        g.setdefault(root, []).append(str((repo / p).relative_to(root)))
    return g


def parse_dart_machine(stdout, root, repo, sev_map):
    found = []
    for line in stdout.splitlines():
        parts = line.split("|")
        if len(parts) < 8:
            continue
        sev, _type, code, file, ln = parts[0], parts[1], parts[2], parts[3], parts[4]
        msg = "|".join(parts[7:])
        try:
            rel = str(Path(file).resolve().relative_to(repo))
        except ValueError:
            rel = file
        found.append({
            "id": f"G0-ANALYZE-{code}",
            "severity": sev_map.get(sev, "minor"),
            "file": rel,
            "line": int(ln) if ln.isdigit() else 0,
            "rule_ref": code.lower(),
            "message": msg.strip(),
        })
    return found


def parse_golangci_json(stdout, root, repo, sev_map):
    found = []
    line = next((l for l in stdout.splitlines() if l.startswith("{")), "")
    try:
        issues = json.loads(line).get("Issues") or []
    except ValueError:
        return found
    for i in issues:
        pos = i.get("Pos") or {}
        try:
            rel = str((root / pos.get("Filename", "")).resolve().relative_to(repo))
        except ValueError:
            rel = pos.get("Filename", "")
        found.append({
            "id": f"G0-ANALYZE-{i.get('FromLinter', 'lint')}",
            "severity": sev_map.get(i.get("Severity", ""), sev_map.get("default", "major")),
            "file": rel,
            "line": int(pos.get("Line") or 0),
            "rule_ref": i.get("FromLinter", "lint"),
            "message": i.get("Text", "").strip(),
        })
    return found


def parse_ruff_json(stdout, root, repo, sev_map):
    found = []
    start, end = stdout.find("["), stdout.rfind("]")
    if start < 0 or end < start:
        return found
    try:
        issues = json.loads(stdout[start:end + 1])
    except ValueError:
        return found
    for i in issues:
        try:
            rel = str((root / i.get("filename", "")).resolve().relative_to(repo))
        except ValueError:
            rel = i.get("filename", "")
        code = i.get("code") or "syntax"
        found.append({
            "id": f"G0-ANALYZE-{code}",
            "severity": sev_map.get(code, sev_map.get("default", "major")),
            "file": rel,
            "line": int((i.get("location") or {}).get("row") or 0),
            "rule_ref": code.lower(),
            "message": i.get("message", "").strip(),
        })
    return found


def parse_exit_code(stdout, root, repo, sev_map):
    return []


PARSERS = {"exit_code": parse_exit_code, "dart_machine": parse_dart_machine, "golangci_json": parse_golangci_json, "ruff_json": parse_ruff_json}


def red_marker(repo):
    p = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-path", "smart-flow-red.json"], capture_output=True, text=True, check=True)
    return repo / p.stdout.strip()


def red_proof(repo, base, changed, runs, prefix, env, markers, prof, exempt):
    """Runs the tests this task added or changed against the production code of the checkpoint: at least one
    must fail there. The others may pass, since a test can also guard behaviour the task has to preserve.

    In place, because a separate worktree has no dependencies or generated code. Manifests and assets stay as they are,
    or the package manager would rewrite its lock files. A test that no longer compiles counts as failing.
    """
    mapped = {t for files, _ in runs for t in files}
    support = lambda p: p in mapped or is_test(p) or Path(p).name == "conftest.py"
    prod = [p for p in changed if any(p.endswith(e) for e in prof["source_ext"]) and not support(p)]
    units = []
    for files, cmd in runs:
        for root, rel in group([f for f in files if f in changed], repo, markers).items():
            by = {}
            for f in rel:
                by.setdefault(str(Path(f).parent) if "{pkgs}" in cmd else f, []).append(f)
            units += [(root, fs, cmd) for fs in by.values()]
    if not units:
        return [], ["red proof: no test added or changed"] if mapped else []
    if not prod:
        return [], ["red proof: not applicable, no production code changed"]

    in_base = lambda p: subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{base}:{p}"], capture_output=True).returncode == 0
    path = lambda root, f: str((root / f).relative_to(repo))
    current = checkpoint("create", str(repo)).strip()
    marker = red_marker(repo)
    undo = shlex.join([str(BIN / "wf-checkpoint.sh"), "restore", str(repo), current, *prod])
    marker.write_text(json.dumps({"tree": current, "paths": prod, "restore": f"{undo} && rm {shlex.quote(str(marker))}"}))

    def stop(signum, _frame):
        sys.exit(128 + signum)

    # The runner stops a step with SIGTERM, and a closed terminal sends SIGHUP; their default action skips `finally` and would leave the old code in place.
    previous = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    codes = []
    try:
        checkpoint("restore", str(repo), base, *prod)
        # Same size and same second would let Python reuse bytecode of the other version of a file.
        red_env = {**env, "PYTHONDONTWRITEBYTECODE": "1"}
        for root, files, cmd in units:
            codes.append(sh(expand(cmd, files, prefix), root, timeout=RED_TIMEOUT, env=red_env)[0])
    finally:
        for s in previous:
            signal.signal(s, signal.SIG_IGN)
        checkpoint("restore", str(repo), current, *prod)
        # A failing run writes next to the tests (golden diffs, snapshots); the next checkpoint would take that for the task's work.
        litter = [p for p in checkpoint("changed", str(repo), current).splitlines() if support(p)]
        if litter:
            checkpoint("restore", str(repo), current, *litter)
        left = set(checkpoint("changed", str(repo), current).splitlines()) & set(prod)
        if left:
            raise RuntimeError(f"red proof could not restore {', '.join(sorted(left))}; tree {current}")
        marker.unlink()
        for s, h in previous.items():
            signal.signal(s, h)

    findings, evidence = [], []
    any_red = any(c not in (0, *NO_ANSWER) for c in codes)
    # A test that hangs without the change may well be the proof: not enough to accept it, nor to fail the task.
    unknown = any(c in NO_ANSWER for c in codes)
    only_new_code = not any(in_base(p) for p in prod)
    for (root, files, _), code in zip(units, codes):
        names = [path(root, f) for f in files]
        if code in NO_ANSWER:
            evidence.append(f"RED INCONCLUSIVE: {', '.join(names)} did not finish on the previous code (exit {code})")
        elif code:
            evidence.append(f"red proof: {', '.join(names)} fails on the previous code"
                            + (" (weak: the task only adds files, so any test of them fails there)" if only_new_code else ""))
        else:
            findings.append({
                "id": "G0-RED-MISSING", "severity": "minor" if exempt or any_red or unknown else "major", "file": names[0], "line": 0,
                "rule_ref": "red_proof",
                "message": f"{', '.join(names)} also passes on the code before this task, so it does not prove the change. "
                           + (f"Exempt: {exempt}" if exempt else "Another test of the task does." if any_red else
                              "Another test of the task gave no answer there." if unknown else
                              "Assert the behaviour the task adds or fixes; do not change production code to force a failure. "
                              "If the task preserves behaviour (a refactor), stop as blocked: it needs `red_exempt` in the task."),
            })
    return findings, evidence


def main(argv=None, profile=None):
    """`profile` is for stack-validate.py alone, in process: no flag or env lets a run skip the validation."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--stack", required=True)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--tests", default="")
    ap.add_argument("--run-dir")
    ap.add_argument("--task")
    ap.add_argument("--attempt")
    ap.add_argument("--tier")
    ap.add_argument("--profile")
    # verify judges a fixed revision: it must not rewrite the tree, and it runs whole packages, not only mapped tests.
    ap.add_argument("--no-fix", action="store_true", help="skip autofix and codegen")
    ap.add_argument("--suite", action="store_true", help="also run the test suite of every package with changed source")
    ap.add_argument("--red", action="store_true", help="at least one new or changed test of the task must fail on the checkpoint's code")
    ap.add_argument("--red-exempt", default="", help="why the new tests may pass there: reported, does not block")
    a = ap.parse_args(argv)

    repo = Path(a.repo).resolve()
    if red_marker(repo).exists():
        print(f"gate_g0: a killed red proof may have left the previous code in the tree. Run the `restore` command in {red_marker(repo)}",
              file=sys.stderr)
        sys.exit(3)
    if profile is None:
        try:
            prof = stacks.effective(a.stack, a.profile)[0]
        except stacks.StackError as e:
            print(f"gate_g0: {e}", file=sys.stderr)
            sys.exit(3)
    else:
        prof = profile
    markers = prof["detect"]
    sp = prof.get("sdk_prefix") or []
    prefix = sp if sp and shutil.which(sp[0]) and any((repo / m).exists() for m in prof.get("sdk_prefix_when", [])) else []
    env = stack_env(a.stack)
    # A user profile was validated with its env on every command; native ones keep it on tests only.
    tool_env = None if (stacks.NATIVE_DIR / f"{a.stack}.json").exists() else env

    findings, evidence = [], []
    changed = [p for p in checkpoint("changed", str(repo), a.checkpoint).splitlines() if p]
    src = [p for p in changed
           if any(p.endswith(e) for e in prof["source_ext"])
           and not any(p.endswith(s) for s in prof["generated_suffixes"])
           and (repo / p).exists()]
    evidence.append(f"changed: {len(changed)} path(s), {len(src)} source file(s)")

    if src:
        for cmd in [] if a.no_fix else prof.get("autofix", []):
            for root, files in group(src, repo, markers).items():
                sh(expand(cmd, files, prefix), root, env=tool_env)

        cg = None if a.no_fix else prof.get("codegen")
        if cg:
            rx = re.compile(cg["when_regex"], re.M)
            needs = [p for p in src if rx.search((repo / p).read_text(errors="ignore"))]
            for root in group(needs, repo, markers):
                rc, out, err = sh(expand(cg["cmd"], [], prefix), root, env=tool_env)
                if rc != 0:
                    findings.append({"id": "G0-CODEGEN", "severity": "critical", "file": str(root.relative_to(repo)) or ".",
                                     "line": 0, "rule_ref": "codegen", "message": (out + err)[-TAIL:]})
                else:
                    evidence.append(f"codegen ok in {root.relative_to(repo) or '.'}")

        an = prof["analyze"]
        for root, files in group(src, repo, markers).items():
            rc, out, err = sh(expand(an["cmd"], files, prefix), root, env=tool_env)
            parsed = PARSERS[an.get("parser", "dart_machine")](out + "\n" + err, root, repo, an.get("severity_map", {}))
            if an.get("only_changed"):
                # Package-level linters report on untouched files too; pre-existing debt is not this task's.
                parsed = [f for f in parsed if f["file"] in src]
            if rc != 0 and not parsed:
                findings.append({"id": "G0-ANALYZE-FAILED", "severity": "critical", "file": str(root.relative_to(repo)) or ".",
                                 "line": 0, "rule_ref": "analyze", "message": (out + err)[-TAIL:]})
            findings.extend(parsed)
        evidence.append("analyze ran on changed files")

    tests = [t.strip() for t in a.tests.split(",") if t.strip()]
    missing = [t for t in tests if not (repo / t).exists()]
    for t in missing:
        findings.append({"id": "G0-TEST-MISSING", "severity": "major", "file": t, "line": 0,
                         "rule_ref": "missing_test", "message": "test mapped in plan/tasks does not exist"})
    present = [t for t in tests if t not in missing]
    if not tests:
        evidence.append("no task tests mapped")
    tc = prof["test"]
    tagged = tc.get("tagged")
    runs = []
    if tagged:
        rx = re.compile(tagged["regex"], re.M)
        is_tagged = lambda t: bool(rx.search((repo / t).read_text(errors="ignore")))
        plain = [t for t in present if not is_tagged(t)]
        tag_files = [t for t in present if is_tagged(t)]
        runs.append((plain, tc["cmd"]))
        if tag_files:
            lack = [k for k in tagged.get("env_required", []) if not env.get(k)]
            if lack:
                for t in tag_files:
                    findings.append({"id": "G0-TEST-ENV", "severity": "major", "file": t, "line": 0, "rule_ref": "test_env",
                                     "message": f"tagged test needs {', '.join(lack)} (env or ~/.claude/smart-flow/stacks/{a.stack}.env)"})
            else:
                i = tc["cmd"].index("{pkgs}") if "{pkgs}" in tc["cmd"] else len(tc["cmd"])
                runs.append((tag_files, tc["cmd"][:i] + tagged["args"] + tc["cmd"][i:]))
    else:
        runs.append((present, tc["cmd"]))
    retries = tc.get("flaky_retries", 0)
    if a.red and retries:
        # Apart from the older tests, so a pass on retry says whose test is unstable.
        runs = [([t for t in files if (t in changed) == own], cmd) for files, cmd in runs for own in (True, False)]
    suite_roots = sorted(group(src, repo, markers)) if a.suite else []
    for run_files, run_cmd in runs:
        for root, files in group(run_files, repo, markers).items():
            # The suite runs without the tag args, so only untagged mapped tests are already covered by it.
            if root in suite_roots and run_cmd is tc["cmd"]:
                continue
            rc, out, err = sh(expand(run_cmd, files, prefix), root, env=env)
            tries = 0
            first = (out + err)[-TAIL:]
            while rc != 0 and tries < retries:
                tries += 1
                rc, out, err = sh(expand(run_cmd, files, prefix), root, env=env)
                if rc == 0:
                    evidence.append(f"FLAKY: tests in {root.relative_to(repo) or '.'} passed on retry {tries}")
                    names = [str((root / f).relative_to(repo)) for f in files]
                    if a.red and names[0] in changed:
                        findings.append({"id": "G0-TEST-FLAKY", "severity": "major", "file": names[0], "line": 0, "rule_ref": "flaky_test",
                                         "message": f"{', '.join(names)}: failed, then passed on the same code. A test this task adds or changes "
                                                    "must be stable: remove the dependence on time, order, shared state or the network. "
                                                    f"First run:\n{first}"})
            if rc != 0:
                for f in files:
                    findings.append({"id": "G0-TEST-FAIL", "severity": "major", "file": str((root / f).relative_to(repo)),
                                     "line": 0, "rule_ref": "test_failure", "message": (out + err)[-TAIL:]})
            else:
                evidence.append(f"tests pass: {', '.join(files)}")
    suite_cmd = ["./..." if c == "{pkgs}" else c for c in tc["cmd"]]
    for root in suite_roots:
        rel = str(root.relative_to(repo)) or "."
        rc, out, err = sh(expand(suite_cmd, [], prefix), root, env=env)
        tries = 0
        while rc != 0 and tries < retries:
            tries += 1
            rc, out, err = sh(expand(suite_cmd, [], prefix), root, env=env)
            if rc == 0:
                evidence.append(f"FLAKY: suite of {rel} passed on retry {tries}")
        if rc != 0:
            findings.append({"id": "G0-SUITE-FAIL", "severity": "major", "file": rel, "line": 0,
                             "rule_ref": "test_failure", "message": (out + err)[-TAIL:]})
        else:
            evidence.append(f"suite pass: {rel}")

    # Only green tests have a red to prove, and a failing attempt should not pay for a second run.
    if a.red and not any(f["severity"] in BLOCKING for f in findings):
        red_findings, red_evidence = red_proof(repo, resolve_ref(a.checkpoint), changed, runs, prefix, env, markers, prof, a.red_exempt.strip())
        findings += red_findings
        evidence += red_evidence

    verdict = "fail" if any(f["severity"] in BLOCKING for f in findings) else "pass"
    snapshot = checkpoint("create", str(repo)).strip()
    if a.run_dir and a.task:
        ref = Path(a.run_dir) / "checkpoints" / f"{a.task}.tree"
        ref.parent.mkdir(parents=True, exist_ok=True)
        ref.write_text(snapshot + "\n")
    result = {"gate": "G0", "verdict": verdict, "findings": findings, "evidence": evidence,
              "snapshot": snapshot, "changed_files": changed}

    if a.run_dir:
        blocking = sum(1 for f in findings if f["severity"] in BLOCKING)
        cmd = [str(BIN / "wf-event.py"), "log", "--run-dir", a.run_dir, "--role", "g0", "--verdict", verdict, "--count", str(blocking)]
        for k in ("task", "attempt", "tier"):
            if getattr(a, k):
                cmd += [f"--{k}", getattr(a, k)]
        subprocess.run(cmd, check=False)

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
