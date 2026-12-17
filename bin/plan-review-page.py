#!/usr/bin/env python3
"""
The architecture review page of a cycle: the plan gate's map, approaches, decisions and risks, plus the spec's
acceptance criteria, as one self-contained HTML page the /plan skill publishes as an artifact. Every node and
criterion has a stable anchor (#n-<id>, #c-<n>) so review comments land on the piece they are about.

  plan-review-page.py --workflow-dir W --out FILE [--status open|approved|info]
"""
import argparse
import html
import json
import re
from pathlib import Path

STATE = {"new": "nova", "changed": "alterada", "existing": "existente"}
STATUS = {"open": "aguardando sua revisão", "approved": "aprovado", "info": "informativo"}
ANCHOR_RE = re.compile(r"[^A-Za-z0-9-]+")


def e(v) -> str:
    return html.escape(str(v), quote=True)


def anchor(prefix: str, v) -> str:
    return f"{prefix}-{ANCHOR_RE.sub('-', str(v)).strip('-') or 'x'}"


def inline(text: str) -> str:
    out = e(text)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", out)


def section(md: str, names) -> list:
    """Top-level list items of the first `## <name>` section, continuation lines folded into their item."""
    lines = md.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^##\s+(%s)\b" % "|".join(names), l, re.I)), None)
    if start is None:
        return []
    items = []
    for l in lines[start + 1:]:
        if re.match(r"^#{1,2}\s", l):
            break
        m = re.match(r"^[-*]\s+(?:\[[ xX]\]\s+)?(.*)$", l)
        if m:
            items.append(m.group(1).strip())
        elif items and l.strip():
            items[-1] += " " + l.strip()
    return items


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def node_html(n, edges, labels) -> str:
    outs = "".join(f"<li>{e(labels.get(x.get('to'), x.get('to')))}<span>{e(x.get('label', ''))}</span></li>" for x in edges if x.get("from") == n.get("id"))
    paths = "".join(f"<code>{e(p)}</code>" for p in n.get("paths") or [])
    st = n.get("state", "existing")
    return f"""<article class="node {e(st)}" id="{anchor('n', n.get('id'))}">
<div class="tag">{e(STATE.get(st, st))}</div>
<h3>{e(n.get('label', ''))}</h3>
<p>{e(n.get('note', ''))}</p>
{f'<div class="paths">{paths}</div>' if paths else ''}
{f'<ul class="edges">{outs}</ul>' if outs else ''}
</article>"""


def build(wf: Path, status: str) -> str:
    report = json.loads(read(wf / "report.json") or "{}")
    current = json.loads(read(wf / "current.json") or "{}")
    plan_stage = next((s for s in report.get("stages", []) if s.get("stage") == "plan"), {}) or {}
    gate = plan_stage.get("gate") or {}
    m = gate.get("map") or {}
    nodes, edges = m.get("nodes") or [], m.get("edges") or []
    labels = {n.get("id"): n.get("label") for n in nodes}
    approaches = m.get("approaches") or []
    chosen = next((a for a in approaches if a.get("chosen")), None)
    dropped = [a for a in approaches if not a.get("chosen")]
    criteria = section(read(wf / "spec.md"), ["Acceptance criteria", "Crit[eé]rios de aceite"])
    decisions = section(read(wf / "plan.md"), ["Decisions", "Decis[oõ]es"])
    decisions += [d.get("text_md", "").strip() for d in plan_stage.get("decisions", []) if d.get("text_md")]
    feature = current.get("feature") or "Ciclo"

    order = {"new": 0, "changed": 1, "existing": 2}
    nodes_html = "".join(node_html(n, edges, labels) for n in sorted(nodes, key=lambda n: order.get(n.get("state"), 3)))
    counts = {k: sum(1 for n in nodes if n.get("state") == k) for k in STATE}
    bars = "".join(f'<div class="bar {k}" style="flex:{v}"><b>{v}</b> {e(STATE[k])}{"s" if v != 1 else ""}</div>' for k, v in counts.items() if v)

    def approach(a, cls):
        return f'<div class="appr {cls}"><h3>{e(a.get("label", ""))}</h3><p>{e(a.get("text", ""))}</p></div>'

    gains = "".join(f"<li>{e(g)}</li>" for g in m.get("gains") or [])
    costs = "".join(f"<li>{e(c)}</li>" for c in m.get("costs") or [])
    crit = "".join(f'<li id="c-{i}">{inline(c)}</li>' for i, c in enumerate(criteria, 1))
    decs = "".join(f"<li>{inline(d)}</li>" for d in decisions)
    risks = "".join(f'<li id="{anchor("r", r.get("id"))}"><b>{e(r.get("id", ""))}</b> {e(r.get("text", ""))}</li>' for r in gate.get("risks") or [])
    structural = ' · ciclo estrutural' if gate.get("structural") else ''

    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arquitetura: {e(feature)}</title>
<meta name="claude:search" content="Página de revisão de arquitetura de um ciclo de desenvolvimento: o mapa das peças que o plano cria ou altera, a abordagem escolhida e as descartadas, decisões, riscos e critérios de aceite. Quem revisa comenta em cada peça antes de aprovar o plano. Parece um painel de controle com faixas empilhadas.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#ffffff,#16191c);--panel:light-dark(#d5dbe0,#22272c);--ink:light-dark(#0b0c0d,#eef1f3);--soft:light-dark(#3d454c,#aab3ba);--line:light-dark(#b9c2c9,#333a41);--red:#e8251a;--card:light-dark(#ffffff,#1c2024)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
html{{scroll-padding-top:24px}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}}
h1,h2,h3{{font-family:"Inter Tight",Inter,sans-serif;font-weight:600;line-height:1.1;margin:0}}
h1{{font-size:clamp(32px,5vw,48px);line-height:1.05}}h2{{font-size:24px;margin-bottom:16px}}h3{{font-size:17px}}
.band{{padding:clamp(28px,4vw,56px) max(5vw,16px)}}
.wrap{{max-width:1240px;margin:0 auto}}
.top{{background:var(--panel)}}
.top .wrap{{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:32px;align-items:start}}
.status{{display:inline-block;margin-bottom:14px;font-weight:600;font-size:14px}}
.status.open{{color:var(--red)}}
.summary{{font-size:18px;margin:16px 0 0}}
.how{{color:var(--soft);font-size:14px;margin-top:16px}}
.bars{{display:flex;gap:4px;margin-top:20px}}
.bar{{padding:10px 12px;font-size:14px;background:var(--card);border-top:4px solid var(--line)}}
.bar.new{{border-color:var(--red)}}.bar.changed{{border-color:var(--ink)}}
.bar b{{font-family:"Inter Tight",sans-serif;font-size:22px;display:block}}
.nodes{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}}
.node{{background:var(--card);border:1px solid var(--line);padding:16px;border-top:4px solid var(--line)}}
.node.new{{border-top-color:var(--red)}}.node.changed{{border-top-color:var(--ink)}}
.node:target{{outline:3px solid var(--red)}}
.tag{{font-size:13px;color:var(--soft);margin-bottom:6px}}
.node p{{margin:8px 0;color:var(--soft)}}
.paths{{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}}
code{{font:13px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--panel);padding:2px 6px;overflow-wrap:anywhere}}
.edges{{list-style:none;padding:0;margin:10px 0 0;font-size:14px}}
.edges li::before{{content:"→ ";color:var(--red)}}
.edges span{{color:var(--soft);margin-left:6px}}
.apprs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}}
.appr{{padding:16px;border:1px solid var(--line)}}
.appr.chosen{{background:var(--ink);color:var(--bg);border-color:var(--ink)}}
.appr.chosen h3::after{{content:" · escolhida";font-weight:400;font-size:14px}}
.appr p{{margin:8px 0 0}}
.gc{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:24px;margin-top:24px}}
.gc h3{{margin-bottom:8px}}
ol,ul.plain{{padding-left:22px;margin:0}}
ol li,ul.plain li{{margin-bottom:10px}}
li:target{{background:var(--panel)}}
.alt{{background:var(--panel)}}
@media(max-width:760px){{.top .wrap{{grid-template-columns:minmax(0,1fr)}}}}
</style></head><body>
<header class="band top"><div class="wrap">
<div>
<span class="status {e(status)}">Plano {e(STATUS.get(status, status))}{structural}</span>
<h1>{e(feature)}</h1>
<p class="summary">{e(gate.get('summary', ''))}</p>
<p class="how">Comente em qualquer peça, abordagem, critério ou risco. O Claude responde nos comentários e ajusta o plano antes de você aprovar.</p>
</div>
<div>
<h2>{e(m.get('summary', 'Mapa de arquitetura'))}</h2>
<div class="bars">{bars}</div>
{approach(chosen, 'chosen') if chosen else ''}
</div>
</div></header>

<section class="band" id="mapa"><div class="wrap">
<h2>Peças do desenho</h2>
<div class="nodes">{nodes_html or '<p>O plano não registrou mapa.</p>'}</div>
</div></section>

<section class="band alt" id="abordagens"><div class="wrap">
<h2>Abordagens</h2>
<div class="apprs">{approach(chosen, 'chosen') if chosen else ''}{''.join(approach(a, 'dropped') for a in dropped)}</div>
<div class="gc">
{f'<div><h3>O que ganha</h3><ul class="plain">{gains}</ul></div>' if gains else ''}
{f'<div><h3>Do que abre mão</h3><ul class="plain">{costs}</ul></div>' if costs else ''}
</div>
</div></section>

<section class="band" id="decisoes"><div class="wrap">
<h2>Decisões</h2>
{f'<ul class="plain">{decs}</ul>' if decs else '<p>Nenhuma decisão registrada.</p>'}
</div></section>

<section class="band alt" id="criterios"><div class="wrap">
<h2>Critérios de aceite</h2>
{f'<ol>{crit}</ol>' if crit else '<p>A spec não tem critérios de aceite.</p>'}
</div></section>

<section class="band" id="riscos"><div class="wrap">
<h2>Riscos</h2>
{f'<ul class="plain">{risks}</ul>' if risks else '<p>Nenhum risco registrado.</p>'}
</div></section>
</body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workflow-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--status", choices=list(STATUS), default="open")
    a = ap.parse_args()
    Path(a.out).write_text(build(Path(a.workflow_dir), a.status), encoding="utf-8")
    print(a.out)


if __name__ == "__main__":
    main()
