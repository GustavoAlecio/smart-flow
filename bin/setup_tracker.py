"""
The org tracker in claude-setup's .dashboard.json, written in the shape the app reads (OrgTracker, validateOrgs).
claude-setup's own tracker.py decides which org a repo belongs to.
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import stacks

FIELDS = {"ado": ("org", "project"), "jira": ("site", "project", "email"), "linear": ("team", "workspace")}
REQUIRED = {"ado": ("org", "project"), "jira": ("site", "project", "email"), "linear": ("team",)}
OWNED = {"kind", "org", "project", "site", "email", "team", "workspace", "base"}
KEY_PREFIX = re.compile(r"^[A-Z][A-Z0-9]*$")
NO_ORG = "Sem org"
GH_TIMEOUT = 15


class SetupError(Exception):
    pass


def digest(content: bytes, current: bytes) -> str:
    return hashlib.sha256(content + b"\0" + current).hexdigest()


def write_atomic(path: Path, data: bytes):
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def claude_setup_missing():
    home = stacks.claude_dir()
    absent = [str(p) for p in (home / "bin" / "tracker.py", home / "skills" / "pr-open") if not p.exists()]
    return f"claude-setup não instalado: falta {', '.join(absent)}" if absent else None


def tracker_module():
    path = stacks.claude_dir() / "bin" / "tracker.py"
    spec = importlib.util.spec_from_file_location("claude_setup_tracker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_config(path: Path):
    """(document, bytes); a file the app could not read either is never rewritten."""
    if not path.exists():
        return {}, b""
    data = path.read_bytes()
    try:
        doc = json.loads(data.decode("utf-8"))
    except ValueError as e:
        raise SetupError(f"{path} não é JSON válido: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("orgs", []), list):
        raise SetupError(f"{path} não tem o formato esperado")
    return doc, data


def incomplete(tracker):
    """The app's OrgTracker.missing: a Linear org without team is complete there."""
    if not isinstance(tracker, dict) or tracker.get("kind") not in FIELDS:
        return "org sem tracker"
    kind = tracker["kind"]
    required = () if kind == "linear" else REQUIRED[kind]
    absent = [f for f in required if not str(tracker.get(f) or "").strip()]
    if absent:
        return f"tracker {kind} sem {', '.join(absent)}"
    key = tracker.get({"jira": "project", "linear": "team"}.get(kind, ""))
    if key and not KEY_PREFIX.match(key.strip()):
        return f"chave inválida no tracker {kind}: {key}"
    return None


def normalize(raw) -> dict:
    if not isinstance(raw, dict) or raw.get("kind") not in FIELDS:
        raise SetupError(f"tracker.kind precisa ser um de {', '.join(FIELDS)}")
    kind = raw["kind"]
    unknown = sorted(set(raw) - {"kind", "base", *FIELDS[kind]})
    if unknown:
        raise SetupError(f"campo não aceito no tracker {kind}: {', '.join(unknown)} (token não vai neste arquivo)")
    values = {k: str(raw[k]).strip() for k in FIELDS[kind] if raw.get(k) is not None and str(raw[k]).strip()}
    if "site" in values:
        values["site"] = re.sub(r"/+$", "", re.sub(r"^https?://", "", values["site"]))
    for key in ("team",) if kind == "linear" else ("project",) if kind == "jira" else ():
        if key in values:
            values[key] = values[key].upper()
            if not KEY_PREFIX.match(values[key]):
                raise SetupError(f"{key} inválido: {values[key]} (ex.: LC)")
    absent = [f for f in REQUIRED[kind] if not values.get(f)]
    if absent:
        raise SetupError(f"tracker {kind}: falta {', '.join(absent)}")
    if raw.get("base") not in (None, "", "release"):
        raise SetupError('base só aceita "release"')
    return {"kind": kind, **values, **({"base": "release"} if raw.get("base") else {})}


def new_org(module, doc: dict, draft, repo: Path) -> dict:
    if not isinstance(draft, dict):
        raise SetupError("o repo não está em nenhuma org: informe org.name")
    name = str(draft.get("name") or "").strip()
    orgs = [o for o in doc.get("orgs", []) if isinstance(o, dict)]
    if not name or "/" in name or name == NO_ORG:
        raise SetupError(f'nome de org inválido: {name!r} (não pode ser vazio, ter "/" nem ser "{NO_ORG}")')
    if name in {o.get("name") for o in orgs}:
        raise SetupError(f"já existe uma org chamada {name} e o repo não está nas raízes dela")
    root = module.canonical(str(draft.get("root") or repo))
    if not module.contains(root, module.canonical(str(repo))):
        raise SetupError(f"a raiz {root} não contém o repo {repo}")
    for org in orgs:
        for other in org.get("roots") or []:
            if isinstance(other, str) and other:
                there = module.canonical(other)
                if module.contains(root, there) or module.contains(there, root):
                    raise SetupError(f"a raiz {root} sobrepõe {other} da org {org.get('name')}")
    return {"name": name, "roots": [root]}


def plan(repo: Path, draft: dict) -> dict:
    reason = claude_setup_missing()
    if reason:
        raise SetupError(reason)
    if not isinstance(draft, dict) or set(draft) - {"org", "tracker"}:
        raise SetupError('o rascunho aceita apenas "org" e "tracker"')
    tracker = normalize(draft.get("tracker"))
    module = tracker_module()
    path = Path(module.config_path())
    doc, current = read_config(path)
    before = json.dumps(doc)
    name = module.org_of(str(repo), doc)
    created = name is None
    if created:
        entry = new_org(module, doc, draft.get("org"), repo)
        doc.setdefault("orgs", []).append(entry)
    else:
        if not isinstance(draft.get("org") or {}, dict):
            raise SetupError('"org" precisa ser um objeto')
        wanted = (draft.get("org") or {}).get("name")
        if wanted and wanted != name:
            raise SetupError(f"o repo já pertence à org {name}")
        entry = next(o for o in doc["orgs"] if isinstance(o, dict) and o.get("name") == name)
    previous = entry.get("tracker") if isinstance(entry.get("tracker"), dict) else None
    merged = dict(previous or {})
    for key in OWNED - set(tracker):
        merged.pop(key, None)
    merged.update(tracker)
    entry["tracker"] = merged
    changed = json.dumps(doc) != before
    content = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode()
    return {"path": path, "content": content, "raw": current, "changed": changed,
            "report": {"file": str(path), "org": entry["name"], "roots": entry.get("roots") or [], "created_org": created,
                       "current": previous, "new": merged, "changed": changed, "replaces": bool(previous) and changed,
                       "digest": digest(content, current)}}


def status(repo: Path) -> dict:
    absent = claude_setup_missing()
    if absent:
        return {"state": "blocked", "reason": absent, "action": "instale o claude-setup"}
    module = tracker_module()
    try:
        doc, _ = read_config(Path(module.config_path()))
    except SetupError as e:
        return {"state": "blocked", "reason": str(e), "action": "corrija o arquivo"}
    name = module.org_of(str(repo), doc)
    if not name:
        return {"state": "missing", "reason": "o repo não está em nenhuma org", "action": "/setup configura o tracker"}
    entry = next(o for o in doc["orgs"] if isinstance(o, dict) and o.get("name") == name)
    reason = incomplete(entry.get("tracker"))
    if reason:
        return {"state": "missing", "reason": f"org {name}: {reason}", "action": "/setup configura o tracker"}
    return {"state": "ok", "reason": f"org {name}: {entry['tracker']['kind']}", "action": None}


def pr_status(repo: Path) -> dict:
    absent = claude_setup_missing()
    if absent:
        return {"state": "blocked", "reason": absent, "action": "instale o claude-setup"}
    origin = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True, text=True)
    if origin.returncode != 0:
        return {"state": "missing", "reason": "sem remote origin", "action": "git remote add origin <url>"}
    # gh resolves the host from the remotes, SSH aliases and Enterprise included; `gh auth status` would not.
    try:
        seen = subprocess.run(["gh", "repo", "view", "--json", "url"], cwd=repo, capture_output=True, text=True,
                              timeout=GH_TIMEOUT)
    except FileNotFoundError:
        return {"state": "missing", "reason": "gh não instalado", "action": "instale o gh e rode gh auth login"}
    except subprocess.TimeoutExpired:
        return {"state": "blocked", "reason": "gh repo view não respondeu", "action": "rode gh repo view"}
    if seen.returncode != 0:
        why = (seen.stderr.strip().splitlines() or ["sem detalhe"])[0]
        return {"state": "missing", "reason": f"gh não vê um repositório GitHub aqui: {why}",
                "action": "gh auth login, ou confira o remote"}
    return {"state": "ok", "reason": "origin, gh e /pr-open prontos", "action": None}
