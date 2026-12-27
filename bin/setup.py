#!/usr/bin/env python3
"""
What /setup reads and writes. Nothing goes into the project: only ~/.claude/smart-flow.local/ and .dashboard.json.
No project command ever runs here.

  setup.py status --repo R [--package D]
  setup.py profile plan|apply --repo R [--package D] --input DRAFT.json [--confirm DIGEST] [--overwrite]
  setup.py tracker plan|apply --repo R --input DRAFT.json [--confirm DIGEST] [--overwrite]
"""
import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN))
import setup_tracker  # noqa: E402
import stacks  # noqa: E402
from setup_tracker import SetupError  # noqa: E402

REVIEWERS = ["sf-correctness", "sf-security", "sf-testing", "sf-architecture"]
MARKERS = ("package.json", "go.mod", "pyproject.toml", "Cargo.toml", "pubspec.yaml", "composer.json")
DRAFT_KEYS = {"marker", "source_ext", "generated_suffixes", "setup", "analyze", "test", "probes", "autofix"}
G2_RUNTIME = "Sem runtime: prove cada critério com a suíte de testes."


def is_git(path: Path) -> bool:
    p = subprocess.run(["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    return p.returncode == 0


def affects_of(repo: Path, target: Path) -> list:
    return [] if target == repo else [str(target.relative_to(repo))]


def identity(marker: str, text: str):
    """(identity, the profile field matching it) so the profile applies to this package alone."""
    if marker.endswith(".json"):
        try:
            name = json.loads(text).get("name")
        except (ValueError, AttributeError):
            name = None
        return (name, {"detect_name": name}) if isinstance(name, str) and name else None
    if marker == "go.mod":
        m = re.search(r"^module\s+(\S+)", text, re.M)
        return (m[1], {"detect_regex": rf"^module\s+{re.escape(m[1])}(\s+//.*)?\s*$"}) if m else None
    if marker == "pubspec.yaml":
        m = re.search(r"^name:\s*([A-Za-z0-9_]+)", text, re.M)
        return (m[1], {"detect_regex": rf"^name:\s*{re.escape(m[1])}\s*(#.*)?$"}) if m else None
    for section in re.split(r"^(?=\[)", text, flags=re.M):
        if section.startswith(("[project]", "[package]", "[tool.poetry]")):
            m = re.search(r"""^name\s*=\s*["']([^"']+)["']""", section, re.M)
            if m:
                return m[1], {"detect_regex": rf"""^name\s*=\s*["']{re.escape(m[1])}["']"""}
    return None


def profile_name(ident: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", ident).strip("-._").lower()
    return f"{name}-local" if (stacks.NATIVE_DIR / f"{name}.json").exists() else name


def build_profile(target: Path, draft) -> dict:
    if not isinstance(draft, dict):
        raise SetupError("o rascunho precisa ser um objeto JSON")
    unknown = sorted(set(draft) - DRAFT_KEYS)
    if unknown:
        raise SetupError(f"campo não aceito no rascunho: {', '.join(unknown)}")
    markers = [draft["marker"]] if draft.get("marker") else list(MARKERS)
    marker = next((m for m in markers if m in MARKERS and (target / m).is_file()), None)
    if not marker:
        raise SetupError(f"nenhum marcador suportado em {target}: {', '.join(MARKERS)}")
    found = identity(marker, (target / marker).read_text(errors="ignore"))
    if not found or not profile_name(found[0]):
        raise SetupError(f"{marker} não declara um nome que distinga este projeto: o profile valeria para outros repos")
    ident, detect = found
    analyze = draft.get("analyze")
    if isinstance(analyze, dict):
        analyze = dict(analyze, parser="exit_code")
    prof = {
        "name": profile_name(ident), "detect": [marker], **detect,
        "source_ext": draft.get("source_ext"), "generated_suffixes": draft.get("generated_suffixes"),
        "setup": draft.get("setup"), "analyze": analyze, "test": draft.get("test"), "probes": draft.get("probes"),
        "g1_task_reviewer": "general-purpose", "g1_reviewers": REVIEWERS, "g2_agent": "general-purpose",
        "g2_device": "", "g2_runtime": G2_RUNTIME, "rules_dir": ".claude/rules", "adr_dir": "docs/adr",
    }
    if draft.get("autofix"):
        prof["autofix"] = draft["autofix"]
    return {k: v for k, v in prof.items() if v is not None}


def check_resolution(repo: Path, target: Path, prof: dict):
    name, affects = prof["name"], affects_of(repo, target)
    try:
        current = stacks.resolve(repo, affects)
    except stacks.NoProfile:
        current = None
    if current and current != name:
        raise SetupError(f"o profile {current} já resolve este repo")
    resolved = stacks.resolve(repo, affects, prof)
    if resolved != name:
        raise SetupError(f"o profile {resolved} venceria o novo neste repo")
    for record in sorted((stacks.local_dir() / "validations").glob("*.json")):
        try:
            other = Path(json.loads(record.read_text())["project"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not other.is_dir() or other == target:
            continue
        try:
            before = stacks.resolve(other)
        except (stacks.NoProfile, stacks.Ambiguous):
            before = None
        try:
            after = stacks.resolve(other, (), prof)
        except stacks.Ambiguous as e:
            raise SetupError(f"o profile novo deixaria {other} ambíguo: {e}")
        except stacks.NoProfile:
            after = None
        if before == name and after != name:
            raise SetupError(f"o profile {name} atende {other} e o novo deixaria de reconhecê-lo")


def plan_profile(repo: Path, target: Path, draft) -> dict:
    if not is_git(target):
        raise SetupError(f"{target} não é um repositório git: a validação precisa dele")
    prof = build_profile(target, draft)
    errors = stacks.schema_errors(prof, prof["name"])
    if errors:
        raise SetupError("; ".join(errors))
    check_resolution(repo, target, prof)
    stacks.probe_tests(prof, target, stacks.project_files(target))
    path = stacks.local_dir() / "stacks" / f"{prof['name']}.json"
    current = path.read_bytes() if path.exists() else b""
    content = (json.dumps(prof, indent=2, ensure_ascii=False) + "\n").encode()
    validate = ["python3", str(stacks.claude_dir() / "smart-flow" / "bin" / "stack-validate.py"), prof["name"],
                "--project", str(target)]
    return {"path": path, "content": content, "raw": current, "changed": content != current,
            "report": {"file": str(path), "content": content.decode(), "current": current.decode(errors="replace") or None,
                       "changed": content != current, "replaces": bool(current) and content != current,
                       "digest": setup_tracker.digest(content, current), "next": shlex.join(validate)}}


def apply(planned: dict, confirm, overwrite: bool) -> dict:
    report = planned["report"]
    if not planned["changed"]:
        return {"result": "sem alteração", "file": report["file"], "next": report.get("next")}
    if confirm != report["digest"]:
        raise SetupError("confirmação ausente ou desatualizada: rode plan de novo e passe o digest em --confirm")
    if report["replaces"] and not overwrite:
        raise SetupError("isto substitui o que já existe: passe --overwrite depois de ver o atual e o novo")
    path = planned["path"]
    if (path.read_bytes() if path.exists() else b"") != planned["raw"]:
        raise SetupError(f"{path} mudou durante a gravação: rode plan de novo")
    setup_tracker.write_atomic(path, planned["content"])
    return {"result": "gravado", "file": report["file"], "next": report.get("next")}


def agents_of(profile) -> list:
    if not isinstance(profile, dict):
        return REVIEWERS
    reviewers = profile.get("g1_reviewers")
    named = [profile.get("g1_task_reviewer"), *(reviewers if isinstance(reviewers, list) else []),
             profile.get("g2_agent")]
    return sorted({a for a in named if isinstance(a, str) and a not in stacks.BUILTIN_AGENTS})


def stack_status(repo: Path, target: Path):
    """(status, profile dict or None)."""
    def item(state, reason, action=None):
        return {"state": state, "reason": reason, "action": action}

    if not is_git(target):
        return item("blocked", f"{target} não é um repositório git", "git init"), None
    try:
        name = stacks.resolve(repo, affects_of(repo, target))
    except stacks.NoProfile as e:
        return item("missing", str(e), "/setup cria o profile"), None
    except stacks.Ambiguous as e:
        return item("blocked", str(e), f"deixe um só profile em {stacks.local_dir() / 'stacks'}"), None
    path, origin = stacks.find(name)
    try:
        profile = json.loads(path.read_text())
    except (OSError, ValueError):
        profile = None
    validate = shlex.join(["python3", str(stacks.claude_dir() / "smart-flow" / "bin" / "stack-validate.py"), name,
                           "--project", str(target)])
    try:
        stacks.load(name)
    except stacks.StackError as e:
        return item("blocked", str(e), validate), profile
    reason = f"{name} ({origin})"
    if origin == "user":
        validated = json.loads(stacks.record_path(name).read_text()).get("project")
        if validated != str(target):
            reason += f", validado em outro projeto: {validated}"
    return item("ok", reason), profile


def status(repo: Path, target: Path) -> dict:
    stack, profile = stack_status(repo, target)
    missing = [a for a in agents_of(profile) if not (stacks.claude_dir() / "agents" / f"{a}.md").exists()]
    install = "./install.sh do smart-flow (sf-*) ou do claude-setup (demais)"
    reviewers = ({"state": "missing", "reason": f"faltam: {', '.join(missing)}", "action": install} if missing
                 else {"state": "ok", "reason": "todos instalados", "action": None})
    return {"stack": stack, "reviewers": reviewers, "tracker": setup_tracker.status(repo),
            "pr": setup_tracker.pr_status(repo)}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="item", required=True)
    s = sub.add_parser("status")
    s.add_argument("--repo", required=True)
    s.add_argument("--package")
    for item in ("profile", "tracker"):
        p = sub.add_parser(item)
        p.add_argument("action", choices=("plan", "apply"))
        p.add_argument("--repo", required=True)
        p.add_argument("--input", required=True)
        p.add_argument("--confirm")
        p.add_argument("--overwrite", action="store_true")
        if item == "profile":
            p.add_argument("--package")
    a = ap.parse_args()
    try:
        repo = Path(a.repo).expanduser().resolve()
        package = getattr(a, "package", None)
        target = Path(package).expanduser().resolve() if package else repo
        if not repo.is_dir() or not target.is_dir() or not (target == repo or repo in target.parents):
            raise SetupError("--repo precisa existir e --package precisa estar dentro dele")
        if a.item == "status":
            out = status(repo, target)
        else:
            draft = json.loads(Path(a.input).read_text())
            planned = plan_profile(repo, target, draft) if a.item == "profile" else setup_tracker.plan(repo, draft)
            out = planned["report"] if a.action == "plan" else apply(planned, a.confirm, a.overwrite)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (SetupError, stacks.StackError, OSError, ValueError) as e:
        print(f"setup: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
