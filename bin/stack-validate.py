#!/usr/bin/env python3
"""
Approves a user stack profile by proving, with the production G0, that good code passes and broken code fails.

  stack-validate.py NAME --project DIR

Run it yourself, in a terminal: it shows every command before running any and asks for confirmation. Everything runs
in a throwaway copy of the project. The copy is not a sandbox: the commands keep your network and file access.
"""
import argparse
import contextlib
import fnmatch
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN))
import gate_g0  # noqa: E402
import stacks  # noqa: E402

TIMEOUT = 900


class Rejected(Exception):
    pass


def git(cwd, *args, stdin=None):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, input=stdin)
    if p.returncode != 0:
        raise Rejected(f"git {args[0]}: {p.stderr.strip()}")
    return p.stdout


def project_files(project: Path) -> list:
    out = git(project, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [f for f in out.split("\0") if f]


def copy_project(project: Path, files: list, dest: Path):
    for rel in files:
        src, dst = project / rel, dest / rel
        if not src.is_symlink() and not src.is_file():
            continue
        # A link pointing back into the project would let a command write to it through the copy.
        if src.is_symlink() and (os.path.isabs(os.readlink(src)) or not src.resolve().is_relative_to(project)):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
    git(dest, "init", "-q")
    git(dest, "add", "-A")
    git(dest, "-c", "user.name=stack", "-c", "user.email=stack@local", "commit", "-qm", "copy", "--allow-empty")


def ignore_setup_output(repo: Path):
    created = git(repo, "ls-files", "--others", "--exclude-standard", "--directory")
    with open(repo / ".git" / "info" / "exclude", "a") as f:
        f.write("".join(f"/{line}\n" for line in created.splitlines()))


def show(prof: dict, path: Path, env: bytes):
    print(f"Profile: {path}\nEstes comandos vão rodar numa cópia do projeto (sem sandbox):")
    for label, cmds in (("setup", prof["setup"]), ("autofix", prof.get("autofix") or []),
                        ("analyze", [prof["analyze"]["cmd"]]), ("test", [prof["test"]["cmd"]])):
        for cmd in cmds:
            print(f"  {label:<8} {json.dumps(cmd, ensure_ascii=False)}")
    if env:
        print(f"  variáveis de {stacks.env_path(prof['name'])}: {', '.join(stacks.parse_env(env)) or 'nenhuma'}")
    for kind in ("lint", "test"):
        probe = prof["probes"][kind]
        print(f"  probe {kind}: {probe['path']}\n" + "".join(f"    | {l}\n" for l in probe["content"].splitlines()), end="")


def confirm() -> bool:
    if not sys.stdin.isatty():
        raise Rejected("sem terminal interativo: rode você mesmo, num terminal")
    return input("Executar? [s/N] ").strip().lower() in ("s", "sim", "y", "yes")


def run_gate(repo: Path, prof: dict, tests: list, suite: bool) -> dict:
    empty = git(repo, "mktree", stdin="").strip()
    argv = ["--repo", str(repo), "--stack", prof["name"], "--checkpoint", empty, "--tests", ",".join(tests)]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        gate_g0.main(argv + (["--suite"] if suite else []), profile=prof)
    return json.loads(out.getvalue().strip().splitlines()[-1])


def tail(result: dict) -> str:
    return "\n".join(f"{f['id']} {f['file']}: {f['message'][-800:]}" for f in result["findings"][:3])


def prove(repo: Path, prof: dict, files: list):
    probes = prof["probes"]
    for kind in ("lint", "test"):
        rel = Path(probes[kind]["path"])
        if rel.is_absolute() or ".." in rel.parts or (repo / rel).exists():
            raise Rejected(f"probe {kind}: o caminho precisa ser relativo e não existir no projeto")
        if not any(str(rel).endswith(e) for e in prof["source_ext"]) or any(str(rel).endswith(s) for s in prof["generated_suffixes"]):
            raise Rejected(f"probe {kind}: {rel} não é um arquivo fonte deste profile")
    glob = probes["test_glob"]
    tests = [f for f in files if (repo / f).is_file() and (fnmatch.fnmatch(f, glob) or fnmatch.fnmatch(Path(f).name, glob))]
    if not tests:
        raise Rejected(f"nenhum teste casa com test_glob {glob}")

    intact = run_gate(repo, prof, tests, suite=True)
    if intact["verdict"] != "pass":
        raise Rejected(f"o código intacto não passa:\n{tail(intact)}")
    print("ok  código intacto passa")

    for kind, prefix, label in (("lint", "G0-ANALYZE-", "lint"), ("test", "G0-TEST-FAIL", "teste")):
        probe = repo / probes[kind]["path"]
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(probes[kind]["content"])
        result = run_gate(repo, prof, tests + ([probes["test"]["path"]] if kind == "test" else []), suite=False)
        probe.unlink()
        if result["verdict"] != "fail" or not any(f["id"].startswith(prefix) for f in result["findings"]):
            raise Rejected(f"probe de {label} não reprovado")
        print(f"ok  probe de {label} reprovado")


def validate(name: str, project: Path):
    path, origin = stacks.find(name)
    if origin == "native":
        raise Rejected(f"{name} é um profile nativo, não precisa de validação")
    data = path.read_bytes()
    prof = json.loads(data)
    errors = stacks.schema_errors(prof, name)
    if errors:
        raise Rejected("; ".join(errors))
    env = stacks.env_bytes(name)
    show(prof, path, env)
    if not confirm():
        raise Rejected("não confirmado; nada foi executado")
    record = stacks.record_path(name)
    record.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="sf-stack-") as tmp:
        repo = Path(tmp).resolve() / "repo"
        repo.mkdir()
        files = project_files(project)
        copy_project(project, files, repo)
        for cmd in prof["setup"]:
            rc, out, err = gate_g0.sh(cmd, repo, timeout=TIMEOUT, env=gate_g0.stack_env(name))
            if rc != 0:
                raise Rejected(f"setup {json.dumps(cmd)} saiu com {rc}: {(out + err)[-1500:]}")
        ignore_setup_output(repo)
        prove(repo, prof, files)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"sha256": stacks.digest(data), "env_sha256": stacks.digest(env), "project": str(project), "result": "pass",
                                  "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, indent=2) + "\n")
    print(f"Validado: {record}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    try:
        validate(a.name, Path(a.project).expanduser().resolve())
    except (Rejected, stacks.StackError, OSError, ValueError) as e:
        print(f"stack-validate: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
