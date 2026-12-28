#!/usr/bin/env python3
"""
Aggregates escalation outcomes across runs and suggests tier0 overrides.

  routing-stats.py [--project NAME] [--write]

Reads result.json from active runs (~/.claude/workflow/*/runs/*) and archived ones
(~/.claude/projects/*/history/*/runs/*). With --write, stores suggestions in
~/.claude/projects/<project>/routing.json, which /tasks consults.

A band that almost never fails on its starting tier is printed as a candidate for a cheaper one, with the eval variant
that measures it. It is never written as an override: production only shows the model that ran, not what the cheaper one would do.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

HOME = Path.home() / ".claude"
LADDER = ["haiku", "sonnet", "opus", "fable"]
MIN_SAMPLES = 5
CHEAPER_SAMPLES = 20
CHEAPER_RATE = 0.95


def results(project):
    globs = [f"workflow/{project or '*'}/runs/*/result.json", f"projects/{project or '*'}/history/*/runs/*/result.json"]
    for g in globs:
        for p in HOME.glob(g):
            # A verify result echoes the cycle's tasks: counting it would double every task as a tier0 pass.
            if p.parent.name.startswith("verify-"):
                continue
            try:
                yield json.loads(p.read_text())
            except (json.JSONDecodeError, OSError):
                continue


def write_routing(project, bands, overrides):
    out = HOME / "projects" / project / "routing.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if out.exists():
        try:
            existing = json.loads(out.read_text())
        except (json.JSONDecodeError, OSError):
            pass
    output = {k: v for k, v in existing.items() if k not in ("overrides", "bands")}
    output["overrides"] = overrides
    output["bands"] = bands
    out.write_text(json.dumps(output, indent=2, ensure_ascii=False))
    print(f"gravado em {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    if a.write and not a.project:
        ap.error("--write exige --project")

    stats = defaultdict(lambda: {"n": 0, "first_tier_pass": 0, "attempts": 0, "escalated": 0, "blocked": 0, "final": defaultdict(int), "start": defaultdict(int)})
    for r in results(a.project):
        for t in r.get("tasks", []):
            if t.get("status") not in ("done", "blocked"):
                continue
            key = (t.get("complexity", "?"), "high" if t.get("risk") == "high" else "low")
            s = stats[key]
            s["n"] += 1
            s["attempts"] += t.get("attempts", 0)
            esc = len(t.get("escalations", []))
            s["escalated"] += 1 if esc else 0
            s["first_tier_pass"] += 1 if t.get("status") == "done" and not esc else 0
            s["blocked"] += 1 if t.get("status") == "blocked" else 0
            s["final"][t.get("tier", "?")] += 1
            s["start"][t.get("tier0") or "?"] += 1

    if not stats:
        print("sem dados de runs ainda")
        if a.write:
            write_routing(a.project, [], {})
        return

    print("| complexidade | risco | n | passou no tier0 | escalou | bloqueou | tentativas/task | tier final |")
    print("|---|---|---|---|---|---|---|---|")
    suggestions = {}
    cheaper = {}
    bands = []
    for (cx, risk), s in sorted(stats.items()):
        rate = s["first_tier_pass"] / s["n"]
        print(f"| {cx} | {risk} | {s['n']} | {rate:.0%} | {s['escalated']} | {s['blocked']} | "
              f"{s['attempts'] / s['n']:.1f} | {dict(s['final'])} |")
        if s["n"] >= MIN_SAMPLES and rate < 0.5:
            dominant = max(s["final"], key=s["final"].get)
            if dominant in LADDER:
                suggestions[f"{cx}:{risk}"] = {"tier0": dominant, "reason": f"tier0 passou em {rate:.0%} de {s['n']} tasks"}
        start = max(s["start"], key=s["start"].get)
        if s["n"] >= CHEAPER_SAMPLES and rate >= CHEAPER_RATE and start in LADDER[1:]:
            cheaper[f"{cx}:{risk}"] = LADDER[LADDER.index(start) - 1]

        band = {
            "complexity": cx,
            "risk": risk,
            "n": s["n"],
            "pass_tier0": s["first_tier_pass"],
            "escalated": s["escalated"],
            "blocked": s["blocked"],
            "attempts_per_task": round(s["attempts"] / s["n"], 1),
            "final_tiers": dict(s["final"])
        }
        bands.append(band)

    if suggestions:
        print("\nSugestões de tier0:", json.dumps(suggestions, ensure_ascii=False, indent=2))
    if cheaper:
        print("\nCandidatos a tier menor (quase nunca falham no tier de partida). Meça com runner/eval.mjs antes de mudar; variantes:")
        for band, tier in cheaper.items():
            print(json.dumps({"name": f"{band.replace(':', '-')}-{tier}", "tier0_map": {band: tier}}))
    if a.write:
        write_routing(a.project, bands, suggestions)


if __name__ == "__main__":
    main()
