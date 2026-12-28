#!/usr/bin/env python3
"""
Aggregates escalation outcomes across runs and suggests tier0 overrides.

  routing-stats.py [--project NAME] [--write]
  routing-stats.py --project NAME --draw ARGS.json     sends about 2 in 10 tasks of the run to the tier below
  routing-stats.py --project NAME --accept BAND=TIER   makes a trial's result the starting tier (the user's call)

Reads result.json from active runs (~/.claude/workflow/*/runs/*) and archived ones
(~/.claude/projects/*/history/*/runs/*). With --write, stores suggestions in
~/.claude/projects/<project>/routing.json, which /tasks consults.

A band that almost never fails on its starting tier is printed as a candidate for a cheaper one, with the eval variant
that measures it. It is never written as an override: production only shows the model that ran, not what the cheaper one would do.

The draw closes that gap with real work: `trial` on a task makes smart-implement start it one tier below tier0, under the
same gates. A trial delivers when it is done on that tier and /verify never sent the task back. It is kept out of the
bands' own numbers, and a band stops being drawn once its trials settle the question. `trial_rate` in routing.json
overrides the rate; 0 turns the draw off.
"""
import argparse
import json
import random
import re
from collections import defaultdict
from pathlib import Path

HOME = Path.home() / ".claude"
LADDER = ["haiku", "sonnet", "opus", "fable"]
MIN_SAMPLES = 5
CHEAPER_SAMPLES = 20
CHEAPER_RATE = 0.95
TRIAL_RATE = 0.2
TRIAL_SAMPLES = 20
TRIAL_GOOD = 0.9
TRIAL_GIVE_UP_SAMPLES = 10
TRIAL_BAD = 0.6
NO_VERDICT = {"stopped", "agent_failed", "g0_failed_to_run", "g1_failed_to_run", "rollback_failed"}


def results(project):
    globs = [f"workflow/{project or '*'}/runs/*/result.json", f"projects/{project or '*'}/history/*/runs/*/result.json"]
    for g in globs:
        for p in HOME.glob(g):
            # A verify result echoes the cycle's tasks: counting it would double every task as a tier0 pass.
            if p.parent.name.startswith("verify-"):
                continue
            r = read_json(p)
            if r:
                yield p.parent, r


def read_json(path):
    try:
        d = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    return d if isinstance(d, dict) else {}


def routing_path(project):
    return HOME / "projects" / project / "routing.json"


def save_routing(project, data):
    out = routing_path(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    print(f"gravado em {out}")


def write_routing(project, bands, overrides):
    existing = read_json(routing_path(project))
    output = {k: v for k, v in existing.items() if k not in ("overrides", "bands")}
    # A suggestion comes from failures on the accepted tier, so it wins over the acceptance.
    output["overrides"] = {**existing.get("accepted", {}), **overrides}
    output["bands"] = bands
    save_routing(project, output)


def band_of(t):
    return f"{t.get('complexity', '?')}:{'high' if t.get('risk') == 'high' else 'low'}"


def reworked(cycle_runs):
    """Ids of the tasks /verify sent back to the ladder, from the re-entry steps in the verify traces of the cycle."""
    ids = set()
    for p in cycle_runs.glob("verify-*/result.json"):
        for e in read_json(p).get("trace") or []:
            if e.get("stage") == "verify-reentry" and e.get("role") == "dev":
                ids.add(e.get("task"))
    return ids


def task_costs(run):
    costs = defaultdict(float)
    for c in read_json(run / "workflow-result.calls.json").get("calls") or []:
        m = re.match(r"(?:dev|g1):([^:#]+)#", c.get("label") or "")
        if m:
            costs[m[1]] += c.get("cost_usd") or 0
    return costs


def judged(t):
    """Whether the task's end says something about the tiers: a stop or a broken gate does not, unless it had already escalated."""
    if t.get("status") == "blocked":
        return bool(t.get("escalations")) or t.get("reason") not in NO_VERDICT
    return t.get("status") == "done"


def trials(project):
    """{(band, tier0): {"control"|<trial tier>: {n, ok, costs}}} for the tasks that finished."""
    out = defaultdict(lambda: defaultdict(lambda: {"n": 0, "ok": 0, "costs": []}))
    back = {}
    for run, r in results(project):
        if run.parent not in back:
            back[run.parent] = reworked(run.parent)
        costs = task_costs(run)
        for t in r.get("tasks", []):
            esc = t.get("escalations") or []
            # A trial that stopped before leaving its tier (an agent that crashed, say) says nothing about the tier.
            if not judged(t) or (t["status"] == "blocked" and t.get("trial") and not esc):
                continue
            s = out[(band_of(t), t.get("tier0"))][t.get("trial") or "control"]
            s["n"] += 1
            s["ok"] += t["status"] == "done" and not esc and t.get("id") not in back[run.parent]
            if costs.get(t.get("id")):
                s["costs"].append(costs[t["id"]])
    return out


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def trial_verdict(trial, control):
    rate = trial["ok"] / trial["n"] if trial["n"] else 0
    if trial["n"] >= TRIAL_GIVE_UP_SAMPLES and rate < TRIAL_BAD:
        return "manter"
    if trial["n"] < TRIAL_SAMPLES:
        return "medindo"
    if rate < TRIAL_GOOD:
        return "manter"
    a, b = mean(trial["costs"]), mean(control["costs"])
    if a is None or b is None:
        return "custo não medido"
    return "baixar" if a < b else "manter"


def draw(project, args_file, rng=random.random):
    path = Path(args_file)
    args = json.loads(path.read_text())
    routing = read_json(routing_path(project))
    rate = routing.get("trial_rate", TRIAL_RATE)
    accepted = routing.get("accepted", {})
    # An override that is not an accepted trial raised the band because the tier below failed: that is already the answer.
    raised = {b for b, o in routing.get("overrides", {}).items() if o != accepted.get(b)}
    seen = trials(project)
    drawn = []
    for t in args.get("tasks", []):
        t.pop("trial", None)
        tier0 = t.get("tier0")
        if tier0 not in LADDER[1:] or t.get("tier", tier0) != tier0 or t.get("attempts") or t.get("feedback") or band_of(t) in raised:
            continue
        lower = LADDER[LADDER.index(tier0) - 1]
        s = seen[(band_of(t), tier0)]
        if trial_verdict(s[lower], s["control"]) in ("medindo", "custo não medido") and rng() < rate:
            t["trial"] = lower
            drawn.append(f"{t['id']} {tier0}→{lower}")
    path.write_text(json.dumps(args, indent=2, ensure_ascii=False))
    print("sorteadas: " + (", ".join(drawn) or "nenhuma"))


def accept(project, spec):
    band, _, tier = spec.partition("=")
    if not re.fullmatch(r"[SML]:(low|high)", band) or tier not in LADDER:
        raise SystemExit("--accept espera BAND=TIER, por exemplo M:high=sonnet")
    data = read_json(routing_path(project))
    entry = {"tier0": tier, "reason": "aceito pelo usuário a partir do sorteio"}
    data.setdefault("accepted", {})[band] = entry
    data.setdefault("overrides", {})[band] = entry
    save_routing(project, data)


def print_trials(project):
    rows = []
    routing = read_json(routing_path(project)) if project else {}
    for (band, tier0), groups in sorted(trials(project).items(), key=str):
        control = groups["control"]
        for tier, s in groups.items():
            if tier == "control":
                continue
            cost = " vs ".join("n/d" if c is None else f"US$ {c:.2f}" for c in (mean(s["costs"]), mean(control["costs"])))
            base = f"{control['ok'] / control['n']:.0%} de {control['n']}" if control["n"] else "n/d"
            verdict = trial_verdict(s, control)
            taken = routing.get("accepted", {}).get(band)
            if taken and LADDER.index(taken["tier0"]) <= LADDER.index(tier):
                verdict = "adotado" if routing.get("overrides", {}).get(band) == taken else "adotado, depois revertido"
            rows.append(f"| {band} | {tier0}→{tier} | {s['n']} | {s['ok'] / s['n']:.0%} | {base} | {cost} | {verdict} |")
            if verdict == "baixar" and project:
                rows.append(f"\nPara adotar: python3 ~/.claude/smart-flow/bin/routing-stats.py --project {project} --accept {band}={tier}\n")
    if rows:
        print("\nSorteio de tier menor (entregou = passou no tier sorteado e o verify não devolveu)")
        print("| faixa | troca | n | entregou | no tier normal | custo por task | veredito |\n|---|---|---|---|---|---|---|")
        print("\n".join(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--draw", metavar="ARGS.json")
    ap.add_argument("--accept", metavar="BAND=TIER")
    a = ap.parse_args()

    if (a.write or a.draw or a.accept) and not a.project:
        ap.error("--write, --draw e --accept exigem --project")
    if a.draw:
        return draw(a.project, a.draw)
    if a.accept:
        return accept(a.project, a.accept)
    accepted = read_json(routing_path(a.project)).get("accepted", {}) if a.project else {}

    stats = defaultdict(lambda: {"n": 0, "first_tier_pass": 0, "attempts": 0, "escalated": 0, "blocked": 0, "final": defaultdict(int), "start": defaultdict(int)})
    for _, r in results(a.project):
        for t in r.get("tasks", []):
            if not judged(t) or t.get("trial"):
                continue
            # Once a cheaper tier is accepted, only what ran on it can say whether it holds.
            if band_of(t) in accepted and t.get("tier0") != accepted[band_of(t)]["tier0"]:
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
        print_trials(a.project)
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
        print("\nCandidatos a tier menor (quase nunca falham no tier de partida). O sorteio do /implement mede com tasks reais; para medir já, rode runner/eval.mjs com a variante:")
        for band, tier in cheaper.items():
            print(json.dumps({"name": f"{band.replace(':', '-')}-{tier}", "tier0_map": {band: tier}}))
    print_trials(a.project)
    if a.write:
        write_routing(a.project, bands, suggestions)


if __name__ == "__main__":
    main()
