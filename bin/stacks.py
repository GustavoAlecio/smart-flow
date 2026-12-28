#!/usr/bin/env python3
"""
The only door to a stack profile. Native profiles live in the checkout's stacks/; the user's own live in
~/.claude/smart-flow.local/stacks/ and run nothing until stack-validate.py approves their current content.

  stacks.py resolve --repo R [--affects PATH...]   prints the profile name for the repo
  stacks.py show NAME [--profile RUN_STACK_JSON]   prints {"origin", "profile"}; exit 3 when refused
"""
import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

NATIVE_DIR = Path(__file__).resolve().parent.parent / "stacks"

REQUIRED = ("name", "detect", "source_ext", "generated_suffixes", "setup", "analyze", "test", "probes",
            "g1_task_reviewer", "g1_reviewers", "g2_agent", "g2_device", "g2_runtime", "rules_dir", "adr_dir")
OPTIONAL = ("detect_regex", "detect_name", "autofix")
BUILTIN_AGENTS = {"general-purpose"}
SHELLS = {"sh", "bash", "zsh", "fish", "env"}
INLINE_FLAGS = {"-c", "-e", "--eval"}
# Alone, or with only a subcommand or flags, these would pre-approve arbitrary code.
RUNNERS = {"node", "nodejs", "python", "ruby", "perl", "deno", "bun", "npx", "npm", "pnpm", "yarn", "uv", "poetry"}
SUBCOMMANDS = {"run", "exec", "x", "dlx", "tool"}


class StackError(Exception):
    pass


class NoProfile(StackError):
    pass


class Ambiguous(StackError):
    pass


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_HOME") or Path.home() / ".claude")


def local_dir() -> Path:
    return claude_dir() / "smart-flow.local"


def record_path(name: str) -> Path:
    return local_dir() / "validations" / f"{name}.json"


def find(name: str):
    """(path, origin). A native profile always wins over a user one with the same name."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name or ""):
        raise StackError(f"nome de stack inválido: {name!r}")
    native, user = NATIVE_DIR / f"{name}.json", local_dir() / "stacks" / f"{name}.json"
    if native.exists():
        if user.exists():
            print(f"stacks: {name} já é um profile nativo; o de {user} foi ignorado", file=sys.stderr)
        return native, "native"
    if user.exists():
        return user, "user"
    raise StackError(f"stack desconhecida: {name}")


def natives() -> list:
    return [json.loads(p.read_text()) for p in sorted(NATIVE_DIR.glob("*.json"))]


def is_strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def program(cmd: list) -> str:
    """argv0 without path or version: `/usr/bin/python3.12` is `python`."""
    return re.sub(r"[\d.]+$", "", Path(cmd[0]).name)


def command_errors(label: str, cmd) -> list:
    if not (is_strings(cmd) and cmd):
        return [f"{label}: precisa ser uma lista de argumentos"]
    if program(cmd) in SHELLS:
        return [f"{label}: shell não é permitido"]
    return []


def argv_errors(label: str, cmd) -> list:
    """A command agents get pre-approval for; `setup` only answers to command_errors and the inline-code rule."""
    errors = command_errors(label, cmd)
    if errors:
        return errors
    if INLINE_FLAGS & set(cmd):
        errors.append(f"{label}: código inline não é permitido")
    if "{pkgs}" in cmd:
        errors.append(f"{label}: {{pkgs}} não é suportado")
    fixed = fixed_prefix(cmd)
    targets = [t for t in fixed[1:] if t not in SUBCOMMANDS and (not t.startswith("-") or t == "--test")]
    if not fixed or (program(fixed) in RUNNERS and not targets):
        errors.append(f"{label}: a parte fixa antes de {{files}} pré-aprovaria qualquer código")
    return errors


def setup_errors(setup) -> list:
    if not isinstance(setup, list):
        return ["setup precisa ser uma lista de comandos (pode ser vazia)"]
    errors = []
    for i, cmd in enumerate(setup):
        found = command_errors(f"setup[{i}]", cmd)
        # `pip install -e .` is fine; `node -e` is not.
        if not found and program(cmd) in RUNNERS and INLINE_FLAGS & set(cmd[:2]):
            found = [f"setup[{i}]: código inline não é permitido"]
        errors += found
    return errors


def fixed_prefix(cmd: list) -> list:
    end = next((i for i, t in enumerate(cmd) if t.startswith("{")), len(cmd))
    return cmd[:end]


def detect_errors(prof) -> list:
    """What resolve() needs from a profile; a user file failing it is left out instead of breaking every repo."""
    if not isinstance(prof, dict):
        return ["o profile precisa ser um objeto JSON"]
    if not (is_strings(prof.get("detect")) and prof["detect"]):
        return ["detect precisa ser uma lista de nomes de arquivo"]
    if "detect_regex" in prof:
        try:
            re.compile(prof["detect_regex"])
        except (re.error, TypeError):
            return ["detect_regex não é uma expressão regular válida"]
    if "detect_name" in prof and not (isinstance(prof["detect_name"], str) and prof["detect_name"]):
        return ["detect_name precisa ser um texto"]
    return []


def type_errors(prof: dict) -> list:
    errors = detect_errors(prof)
    for key in ("source_ext", "generated_suffixes", "g1_reviewers"):
        if not is_strings(prof[key]):
            errors.append(f"{key} precisa ser uma lista de textos")
    for key in ("name", "g1_task_reviewer", "g2_agent", "g2_device", "g2_runtime", "rules_dir", "adr_dir"):
        if not isinstance(prof[key], str):
            errors.append(f"{key} precisa ser texto")
    if not isinstance(prof.get("autofix", []), list):
        errors.append("autofix precisa ser uma lista de comandos")
    probes = prof["probes"]
    if not (isinstance(probes, dict) and isinstance(probes.get("test_glob"), str)
            and all(isinstance(probes.get(k), dict) and isinstance(probes[k].get("path"), str) and probes[k]["path"]
                    and isinstance(probes[k].get("content"), str) for k in ("lint", "test"))):
        errors.append("probes precisa de test_glob, lint {path, content} e test {path, content}, em texto")
    return errors


def schema_errors(prof, name: str) -> list:
    if not isinstance(prof, dict):
        return ["o profile precisa ser um objeto JSON"]
    errors = [f"campo obrigatório ausente: {k}" for k in REQUIRED if k not in prof]
    errors += [f"campo não suportado: {k}" for k in prof if k not in REQUIRED + OPTIONAL]
    errors = errors or type_errors(prof)
    if errors:
        return errors
    if prof["name"] != name:
        errors.append(f"name precisa ser igual ao nome do arquivo ({name})")
    analyze, test = prof["analyze"], prof["test"]
    if not isinstance(analyze, dict) or set(analyze) != {"cmd", "parser"} or analyze.get("parser") != "exit_code":
        errors.append('analyze precisa ser {"cmd": [...], "parser": "exit_code"}')
    else:
        errors += argv_errors("analyze.cmd", analyze["cmd"])
    if not isinstance(test, dict) or set(test) - {"cmd", "flaky_retries"} or "cmd" not in test \
            or not isinstance(test.get("flaky_retries", 0), int):
        errors.append('test precisa ser {"cmd": [...]}')
    else:
        errors += argv_errors("test.cmd", test["cmd"])
    for i, cmd in enumerate(prof.get("autofix", [])):
        errors += argv_errors(f"autofix[{i}]", cmd)
    errors += setup_errors(prof["setup"])
    for agent in [prof["g1_task_reviewer"], *prof["g1_reviewers"], prof["g2_agent"]]:
        if agent not in BUILTIN_AGENTS and not (claude_dir() / "agents" / f"{agent}.md").exists():
            errors.append(f"agente sem arquivo: {agent}")
    if not narrowed(prof) and any(set(prof["detect"]) & set(n["detect"]) for n in natives()):
        errors.append("detect colide com um profile nativo: declare detect_regex ou detect_name")
    return errors


def env_path(name: str) -> Path:
    return local_dir() / "stacks" / f"{name}.env"


def parse_env(data: bytes) -> dict:
    lines = [line.strip() for line in data.decode(errors="replace").splitlines()]
    pairs = [line.partition("=") for line in lines if line and not line.startswith("#") and "=" in line]
    return {k.strip(): v.strip() for k, _, v in pairs}


def env_bytes(name: str) -> bytes:
    return env_path(name).read_bytes() if env_path(name).exists() else b""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(name: str):
    """(profile, origin), refusing a user profile that is not validated for its current bytes and env file."""
    path, origin = find(name)
    data = path.read_bytes()
    try:
        prof = json.loads(data)
    except ValueError as e:
        raise StackError(f"profile {name} não é JSON: {e}")
    if origin == "native":
        return prof, origin
    errors = schema_errors(prof, name)
    if errors:
        raise StackError(f"profile {name} inválido: " + "; ".join(errors))
    try:
        record = json.loads(record_path(name).read_text())
    except (OSError, ValueError):
        raise StackError(f"profile {name} nunca validado: rode stack-validate.py {name} --project <repo>")
    if record.get("sha256") != digest(data) or record.get("env_sha256") != digest(env_bytes(name)):
        raise StackError(f"profile {name} alterado depois da validação: rode stack-validate.py de novo")
    return prof, origin


def effective(name: str, override=None):
    """The profile a run executes. A run may rewrite a native one; a user one only ever loses its autofix."""
    prof, origin = load(name)
    path = Path(override) if override else None
    if not (path and path.exists()):
        return prof, origin
    run = json.loads(path.read_text())
    if origin == "native":
        return run, origin
    for key in ("autofix", "codegen", "analyze", "test", "setup", "sdk_prefix"):
        if key in run and run[key] != prof.get(key) and not (key in ("autofix", "codegen") and not run[key]):
            raise StackError(f"--profile muda `{key}` do profile {name}, que só vale como foi validado")
    if "autofix" in run and not run["autofix"]:
        prof = dict(prof, autofix=[])
    return prof, origin


def all_profiles(candidate=None) -> list:
    """`candidate` is a user profile not written yet; it stands in for the file of the same name."""
    found = [(p.stem, "native", json.loads(p.read_text())) for p in sorted(NATIVE_DIR.glob("*.json"))]
    taken = {name for name, _, _ in found}
    for p in sorted((local_dir() / "stacks").glob("*.json")):
        if candidate and p.stem == candidate["name"]:
            continue
        if p.stem in taken:
            print(f"stacks: {p.stem} já é um profile nativo; o de {p} foi ignorado", file=sys.stderr)
            continue
        try:
            prof = json.loads(p.read_text())
            errors = detect_errors(prof)
        except (OSError, ValueError):
            errors = ["não é JSON"]
        if errors:
            print(f"stacks: {p} ignorado: {errors[0]}", file=sys.stderr)
            continue
        found.append((p.stem, "user", prof))
    if candidate:
        found.append((candidate["name"], "user", candidate))
    return found


def project_files(project: Path) -> list:
    p = subprocess.run(["git", "-C", str(project), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise StackError(f"git ls-files: {p.stderr.strip()}")
    return [f for f in p.stdout.split("\0") if f]


def probe_tests(prof: dict, repo: Path, files: list) -> list:
    """The existing tests the validation runs; raises when the probes cannot prove anything in this repo."""
    probes = prof["probes"]
    for kind in ("lint", "test"):
        rel = Path(probes[kind]["path"])
        if rel.is_absolute() or ".." in rel.parts or (repo / rel).exists():
            raise StackError(f"probe {kind}: o caminho precisa ser relativo e não existir no projeto")
        if not any(str(rel).endswith(e) for e in prof["source_ext"]) or any(str(rel).endswith(s) for s in prof["generated_suffixes"]):
            raise StackError(f"probe {kind}: {rel} não é um arquivo fonte deste profile")
    glob = probes["test_glob"]
    tests = [f for f in files if (repo / f).is_file() and (fnmatch.fnmatch(f, glob) or fnmatch.fnmatch(Path(f).name, glob))]
    if not tests:
        raise StackError(f"nenhum teste casa com test_glob {glob}")
    return tests


def package_dir(repo: Path, affects: list, markers: set) -> Path:
    """The package most of the touched files fall in; the repo root without any."""
    hits = Counter()
    # zsh does not split an unquoted variable, so a whole list can arrive glued in one argument.
    for a in [p for a in affects for p in ([a] if os.path.exists((repo / a).parent) else a.split())]:
        parts = []
        for part in Path(a).parts:
            if any(ch in part for ch in "*?["):
                break
            parts.append(part)
        d = repo.joinpath(*parts)
        while d != repo and not any(os.path.isfile(d / m) for m in markers):
            d = d.parent
        hits[d] += 1
    return hits.most_common(1)[0][0] if hits else repo


def narrowed(prof: dict) -> bool:
    return bool(prof.get("detect_regex") or prof.get("detect_name"))


def json_name(path: Path):
    """The top-level `name` of a JSON manifest: a regex cannot tell it from `author.name`."""
    try:
        doc = json.loads(path.read_text(errors="ignore"))
    except ValueError:
        return None
    return doc.get("name") if isinstance(doc, dict) else None


def matches(prof: dict, d: Path) -> bool:
    present = [d / m for m in prof.get("detect") or [] if (d / m).is_file()]
    if not present:
        return False
    name = prof.get("detect_name")
    if name and not any(json_name(p) == name for p in present):
        return False
    rx = prof.get("detect_regex")
    return not rx or any(re.search(rx, p.read_text(errors="ignore"), re.M) for p in present)


def resolve(repo: Path, affects=(), candidate=None) -> str:
    profiles = all_profiles(candidate)
    markers = {m for _, _, p in profiles for m in p.get("detect") or []}
    d = package_dir(repo, list(affects), markers)
    hits = [(narrowed(p), origin == "native", name) for name, origin, p in profiles if matches(p, d)]
    if not hits and d != repo:
        d = repo
        hits = [(narrowed(p), origin == "native", name) for name, origin, p in profiles if matches(p, d)]
    if not hits:
        raise NoProfile(f"nenhum profile reconhece {d}")
    best = max((h[0], h[1]) for h in hits)
    names = [h[2] for h in hits if (h[0], h[1]) == best]
    if len(names) > 1 and not best[1]:
        raise Ambiguous(f"mais de um profile reconhece {d}: {', '.join(names)}")
    return names[0]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("resolve")
    r.add_argument("--repo", required=True)
    r.add_argument("--affects", nargs="*", default=[])
    s = sub.add_parser("show")
    s.add_argument("name")
    s.add_argument("--profile")
    a = ap.parse_args()
    try:
        if a.cmd == "resolve":
            print(resolve(Path(a.repo).resolve(), a.affects))
        else:
            prof, origin = effective(a.name, a.profile)
            print(json.dumps({"origin": origin, "profile": prof}, ensure_ascii=False))
    except StackError as e:
        print(f"stacks: {e}", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
