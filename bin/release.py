#!/usr/bin/env python3
"""
Versioning from conventional commits, for the release workflow.

  release.py next    [--repo R]                -> {"version","last_tag","bump","notes_md"} or {} when nothing ships
  release.py prepare [--repo R] [--date D]     -> writes VERSION and the new CHANGELOG.md section; prints the version
  release.py notes   [--repo R] --version X.Y.Z -> that version's CHANGELOG.md section, for the GitHub Release

Only tags vX.Y.Z count (the historical `v0` does not). fix/perf bump the patch, feat the minor, `!` or a
BREAKING CHANGE footer the major; below 1.0.0 a breaking change bumps the minor, so 1.0.0 is a deliberate choice.
docs, chore, test, refactor, ci, build and style ship nothing on their own. Merge commits are skipped.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
SUBJECT_RE = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<desc>.+)$")
SECTIONS = [("breaking", "Breaking changes"), ("feat", "Features"), ("fix", "Fixes"), ("perf", "Performance")]
FIRST = (0, 1, 0)


def git(repo: Path, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def last_tag(repo: Path):
    tags = [t for t in git(repo, "tag", "--merged", "HEAD").split() if TAG_RE.match(t)]
    return max(tags, key=lambda t: tuple(map(int, TAG_RE.match(t).groups())), default=None)


def commits(repo: Path, since):
    rng = f"{since}..HEAD" if since else "HEAD"
    out = git(repo, "log", rng, "--no-merges", "--format=%h%x1f%s%x1f%b%x1e")
    for rec in out.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) != 3:
            continue
        sha, subject, body = parts
        m = SUBJECT_RE.match(subject.strip())
        if not m:
            continue
        breaking = bool(m["bang"]) or bool(re.search(r"^BREAKING[ -]CHANGE: ", body, re.M))
        yield {"sha": sha, "type": m["type"], "scope": m["scope"], "desc": m["desc"].strip(), "breaking": breaking}


def plan(repo: Path) -> dict:
    tag = last_tag(repo)
    found = [c for c in commits(repo, tag) if c["breaking"] or c["type"] in ("feat", "fix", "perf")]
    if not found:
        return {}
    if tag is None:
        version, bump = FIRST, "initial"
    else:
        major, minor, patch = map(int, TAG_RE.match(tag).groups())
        if any(c["breaking"] for c in found):
            bump = "major" if major >= 1 else "minor"
        elif any(c["type"] == "feat" for c in found):
            bump = "minor"
        else:
            bump = "patch"
        version = {"major": (major + 1, 0, 0), "minor": (major, minor + 1, 0), "patch": (major, minor, patch + 1)}[bump]
    return {"version": "%d.%d.%d" % version, "last_tag": tag, "bump": bump, "notes_md": notes_md(found)}


def notes_md(found) -> str:
    out = []
    for key, title in SECTIONS:
        items = [c for c in found if (c["breaking"] if key == "breaking" else c["type"] == key and not c["breaking"])]
        if items:
            out.append(f"### {title}\n")
            out += [f"- {c['scope'] + ': ' if c['scope'] else ''}{c['desc']} ({c['sha']})" for c in items]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def cmd_prepare(repo: Path, date: str) -> str:
    p = plan(repo)
    if not p:
        return ""
    head = f"## v{p['version']} ({date})\n\n{p['notes_md']}"
    log = repo / "CHANGELOG.md"
    old = log.read_text(encoding="utf-8") if log.exists() else "# Changelog\n"
    title, _, rest = old.partition("\n")
    log.write_text(f"{title}\n\n{head}\n{rest.lstrip(chr(10))}".rstrip() + "\n", encoding="utf-8")
    (repo / "VERSION").write_text(p["version"] + "\n", encoding="utf-8")
    return p["version"]


def cmd_notes(repo: Path, version: str) -> str:
    text = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## v{re.escape(version)} .*?\n(.*?)(?=^## v|\Z)", text, re.S | re.M)
    if not m:
        raise SystemExit(f"release.py: v{version} não está no CHANGELOG.md")
    return m.group(1).strip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["next", "prepare", "notes"])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--version")
    a = ap.parse_args()
    repo = Path(a.repo).resolve()
    if a.cmd == "next":
        print(json.dumps(plan(repo), ensure_ascii=False))
    elif a.cmd == "prepare":
        print(cmd_prepare(repo, a.date))
    else:
        if not a.version:
            ap.error("notes precisa de --version")
        sys.stdout.write(cmd_notes(repo, a.version))


if __name__ == "__main__":
    main()
