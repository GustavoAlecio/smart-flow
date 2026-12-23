#!/usr/bin/env python3
"""
The architecture review page of a cycle as a briefing, read top to bottom: what the change is, what the reviewer
decides (the chosen approach, the dropped ones and the plan's decisions), the plan gate's map drawn in lanes by code
area with each piece's files, links and covering criteria, then the acceptance criteria and the accepted risks. One
self-contained HTML page the /plan skill publishes as an artifact. Every piece, criterion and risk has a stable
anchor (#n-<id>, #c-<n>, #r-<id>) so review comments land on what they are about. With the gate's review record
(`ata`, ADR 0032) the page leads with it (plan_ata.py) and folds criteria and the plan's own text away.

  plan-review-page.py --workflow-dir W --out FILE [--status open|approved|info]
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_ata  # noqa: E402

STATE = {"new": "nova", "changed": "alterada", "existing": "existente"}
STATUS = {"open": "Aguardando sua revisão", "approved": "Plano aprovado", "info": "Informativo"}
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
        if l.startswith("#"):
            continue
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


def stems(node) -> list:
    """Names a criterion or decision would use for a piece: its files' stems, e.g. notification_service."""
    out = []
    for p in node.get("paths") or []:
        name = p.rstrip("/").split("/")[-1]
        stem = name.split(".")[0].replace("*", "")
        if len(stem) >= 4:
            out.append(stem.lower())
    return out


def touches(text: str, node) -> bool:
    flat = lambda s: re.sub(r"[_\-\s]", "", s.lower())
    t = flat(text)
    return any(flat(s) in t for s in stems(node)) or flat(node.get("label", "")) in t


def split_title(text: str):
    """A criterion's bold title, or its first clause when short enough to read as one."""
    m = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", text)
    if m:
        return m.group(1).rstrip("."), m.group(2)
    m = re.match(r"^(.{12,90}?)[:.]\s+(.+)$", text)
    return (m.group(1), m.group(2)) if m else ("", text)


LANES = {"android": "Android nativo", "ios": "iOS nativo", "lib": "App Flutter", "web": "Web", "macos": "macOS",
         "test": "Testes", "docs": "Documentação", ".github": "CI", "deploy": "Infra", "infra": "Infra"}
GROUPS = ("packages", "apps", "services", "modules", "cmd", "internal", "src")


def lane(n) -> str:
    """The area a piece lives in, from its files: the lane it is drawn in."""
    segs = [p.split("/") for p in n.get("paths") or []]
    if not segs:
        return "Já existe" if n.get("state") == "existing" else "Sem arquivo"
    tops = [s[1] if s[0] in GROUPS and len(s) > 2 else s[0] for s in segs]
    top = max(set(tops), key=tops.count)
    return LANES.get(top, top)




def piece_html(n, edges, labels, crit_ids) -> str:
    st = n.get("state", "existing")
    link = lambda nid: f'<a href="#{anchor("n", nid)}" data-node="{e(nid)}">{e(labels.get(nid, nid))}</a>'
    flows = [f"recebe {e(x.get('label', ''))} de {link(x.get('from'))}" for x in edges if x.get("to") == n.get("id")]
    flows += [f"entrega {e(x.get('label', ''))} para {link(x.get('to'))}" for x in edges if x.get("from") == n.get("id")]
    files = "".join(f"<li><code>{e(p)}</code></li>" for p in n.get("paths") or [])
    crit = ", ".join(f'<a href="#c-{i}">{i}</a>' for i in crit_ids)
    if crit:
        tested = f"<p>Critério{'s' if len(crit_ids) > 1 else ''} {crit}</p>"
    elif st in ("new", "changed"):
        tested = '<p class="warn">Nenhum critério cita os arquivos desta peça. Confira se algum a cobre por outro nome.</p>'
    else:
        tested = '<p class="muted">Não muda neste ciclo.</p>'
    return f"""<details class="piece {e(st)}" id="{anchor('n', n.get('id'))}" data-id="{e(n.get('id'))}">
<summary><span class="st">{e(STATE.get(st, st))}</span><b>{e(n.get('label', ''))}</b><span class="nt">{e(n.get('note', ''))}</span></summary>
<dl>
<dt>Área</dt><dd>{e(lane(n))}</dd>
<dt>Onde</dt><dd>{f'<ul>{files}</ul>' if files else '<span class="muted">Sem arquivo no plano.</span>'}</dd>
<dt>Ligações</dt><dd>{('<ul>' + "".join(f"<li>{f}</li>" for f in flows) + "</ul>") if flows else '<span class="muted">Nenhuma.</span>'}</dd>
<dt>Testada por</dt><dd>{tested}</dd>
</dl>
</details>"""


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
    plan_decisions = section(read(wf / "plan.md"), ["Decisions", "Decis[oõ]es"])
    log = [(d.get("by") or "", d.get("text_md", "").strip()) for d in plan_stage.get("decisions", []) if d.get("text_md")]
    risks_l = gate.get("risks") or []
    feature = current.get("feature") or "Ciclo"
    plural = lambda n, one, many: f"{n} {one if n == 1 else many}"

    crit_of = {n.get("id"): [i for i, c in enumerate(criteria, 1) if touches(c, n)] for n in nodes}
    order = {"new": 0, "changed": 1, "existing": 2}
    pieces = "".join(piece_html(n, edges, labels, crit_of[n.get("id")])
                     for n in sorted(nodes, key=lambda n: order.get(n.get("state"), 3)))
    counts = {k: sum(1 for n in nodes if n.get("state") == k) for k in STATE}
    uncovered = [n for n in nodes if n.get("state") in ("new", "changed") and not crit_of[n.get("id")]]

    def crit_li(i, c):
        title, rest = split_title(c)
        touched = [n.get("id") for n in nodes if i in crit_of[n.get("id")]]
        tags = "".join(f'<a class="tag" href="#{anchor("n", nid)}" data-node="{e(nid)}">{e(labels[nid])}</a>' for nid in touched)
        head = f"<strong>{inline(title)}</strong>" if title else ""
        return (f'<li id="c-{i}" data-nodes="{e(" ".join(touched))}"><span class="num">{i}</span><div>{head}'
                f'<span class="body">{inline(rest)}</span>{f"<p>{tags}</p>" if tags else ""}</div></li>')

    decide = []
    if chosen:
        gains = "".join(f"<li>{e(g)}</li>" for g in m.get("gains") or [])
        costs = "".join(f"<li>{e(c)}</li>" for c in m.get("costs") or [])
        drop = "".join(f'<li id="{anchor("a", a.get("id"))}"><b>{e(a.get("label", ""))}</b>: {e(a.get("text", ""))}</li>' for a in dropped)
        decide.append(f'<li class="lead-item" id="{anchor("a", chosen.get("id"))}"><p class="k">Caminho</p><h3>{e(chosen.get("label", ""))}</h3><p>{e(chosen.get("text", ""))}</p>'
                      f'<div class="gc">{f"<div><h4>Ganha</h4><ul>{gains}</ul></div>" if gains else ""}{f"<div><h4>Abre mão</h4><ul>{costs}</ul></div>" if costs else ""}</div>'
                      f'{f"<h4>Descartados</h4><ul class=drop>{drop}</ul>" if drop else ""}</li>')
    decide += [f'<li id="d-{i}">{inline(d)}</li>' for i, d in enumerate(plan_decisions, 1)]
    crit = "".join(crit_li(i, c) for i, c in enumerate(criteria, 1))
    risks = "".join(f'<li id="{anchor("r", r.get("id"))}"><b>{e(r.get("id", ""))}</b> {e(r.get("text", ""))}</li>' for r in risks_l)
    log_html = "".join(f'<li><span class="who">{e(by)}</span> {inline(t)}</li>' for by, t in log)
    scope = " · ".join(plural(v, f"peça {STATE[k]}", f"peças {STATE[k]}s") for k, v in counts.items() if v)
    data = json.dumps({"nodes": [{"id": n.get("id"), "label": n.get("label"), "state": n.get("state"), "note": n.get("note"),
                                  "lane": lane(n)} for n in nodes],
                       "edges": [{k: x.get(k) for k in ("from", "to", "label")} for x in edges]},
                      ensure_ascii=False).replace("<", "\\u003c")
    gap = ('<p class="gap">Sem critério que cite: ' + ", ".join(
        f'<a href="#{anchor("n", n.get("id"))}" data-node="{e(n.get("id"))}">{e(n.get("label"))}</a>' for n in uncovered) + "</p>") if uncovered else ""
    eyebrow = {"open": "Aguardando sua revisão", "approved": "Plano aprovado", "info": "Informativo"}.get(status, status)
    ask = {"open": "Leia o que você decide, comente onde discordar e aprove o plano no chat.",
           "approved": "Plano aprovado. Este é o contrato que o G1 confere no verify.",
           "info": "Só para leitura: este ciclo não para no plano."}.get(status, "")
    structural = " · ciclo estrutural" if gate.get("structural") else ""

    map_html = f"""<h2 id="mapa">{e(m.get('summary') or 'Onde mexe')}</h2>
{gap}
<div class="mapbox"><svg id="graph" role="img" aria-label="Mapa das peças do plano por área"></svg></div>
<p class="key">Moldura cheia: alterada. Vermelha: nova. Tracejada: usada como está. Clique numa peça para abrir o detalhe dela.</p>
<div class="pieces">{pieces or '<p class="muted">O plano não registrou mapa.</p>'}</div>"""
    crit_html = f'<ol class="crit">{crit}</ol>' if crit else '<p class="muted">A spec não tem critérios de aceite.</p>'
    log_block = f'<ul class="log">{log_html}</ul>' if log_html else ""
    ata = gate.get("ata")
    if ata:
        a = plan_ata.parts(ata)
        intro = f"""{a['head']}
<p class="ask">{e(ask)}</p>
<div class="go">{f'<a href="#decidir">O que você decide ({a["questions"]})</a>' if a['questions'] else ''}<a href="#mapa">Ver o mapa</a></div>"""
        fold = lambda anchor_id, title, body: f'<details class="more" id="{anchor_id}"><summary>{title}</summary>{body}</details>'
        plan_text = "".join(f'<li id="pd-{i}">{inline(d)}</li>' for i, d in enumerate(plan_decisions, 1))
        sections = (a["before"] + map_html + a["after"]
                    + fold("criterios", f"Como vamos saber que funcionou ({len(criteria)} critérios)", crit_html)
                    + (fold("plano", "Decisões do plano, na íntegra", f"<ul>{plan_text}</ul>") if plan_text else "")
                    + (fold("registro", "Registro do ciclo", log_block) if log_block else ""))
    else:
        intro = f"""<p class="lede">{e(gate.get('summary', ''))}</p>
<p class="facts">{e(scope or 'Sem mapa')} · {plural(len(criteria), 'critério', 'critérios')} · {plural(len(risks_l), 'risco', 'riscos')}</p>
<p class="ask">{e(ask)}</p>
<div class="go"><a href="#decidir">O que você decide ({len(decide)})</a><a href="#mapa">Ver o mapa</a></div>"""
        chosen_html = f'<ol class="decide">{"".join(decide)}</ol>' if decide else '<p class="muted">O plano não registrou abordagens nem decisões.</p>'
        risk_list = f'<ul class="risks">{risks}</ul>' if risks else '<p class="muted">Nenhum risco registrado.</p>'
        sections = (f'<h2 id="decidir">O que você decide</h2>{chosen_html}' + map_html
                    + f'<h2 id="criterios">Como vamos saber que funcionou</h2>{crit_html}'
                    + f'<h2 id="riscos">Riscos aceitos</h2>{risk_list}'
                    + (f'<h2>Registro do ciclo</h2>{log_block}' if log_block else ""))

    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arquitetura: {e(feature)}</title>
<meta name="claude:search" content="Briefing de arquitetura de um ciclo de desenvolvimento, para ler de cima para baixo antes de aprovar o plano: o resumo da mudança, o que o revisor decide (caminho escolhido, descartados e decisões do plano), um mapa das peças por área do código com o detalhe de cada uma, os critérios de aceite que provam a mudança e os riscos aceitos.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fbfaf7,#17161a);--card:light-dark(#ffffff,#201f24);--soft:light-dark(#f4f1ea,#26252b);--ink:light-dark(#1c1a17,#f1eee8);--mute:light-dark(#5f5a52,#b3ada3);--line:light-dark(#e4dfd4,#38363d);--edge:light-dark(#8a8378,#8f897f);--acc:light-dark(#b8430c,#ff8a4c);--accsoft:light-dark(#fdeee4,#3a261c)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
html{{scroll-padding-top:24px}}
body{{margin:0;background:var(--bg);color:var(--ink);font:17px/1.6 Inter,system-ui,sans-serif;overflow-x:clip}}
h1,h2,h3{{font-family:"Space Grotesk",Inter,sans-serif;margin:0;line-height:1.1}}
h1{{font-size:clamp(34px,5vw,48px);font-weight:700;line-height:1.05;margin-top:14px}}
h2{{font-size:26px;font-weight:600;margin:72px 0 18px}}
h3{{font-size:20px;font-weight:600}}
h4{{font-size:13px;font-weight:600;color:var(--mute);margin:16px 0 6px}}
a{{color:inherit}}
code{{font:.85em/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--soft);padding:1px 5px;border-radius:3px;overflow-wrap:anywhere}}
main{{max-width:780px;margin:0 auto;padding:64px max(5vw,18px) 96px}}
.eyebrow{{margin:0;font-size:13px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--acc)}}
.lede{{font-size:21px;line-height:1.5;margin:20px 0 0}}
.facts{{margin:14px 0 0;color:var(--mute);font-size:15px}}
.ask{{margin:22px 0 0;font-weight:600}}
.go{{display:flex;flex-wrap:wrap;gap:10px;margin-top:22px}}
.go a{{padding:11px 18px;border:1.5px solid var(--ink);border-radius:4px;font-weight:600;text-decoration:none;min-height:44px;display:inline-flex;align-items:center}}
.go a:first-child{{background:var(--ink);color:var(--bg)}}
.decide{{list-style:none;margin:0;padding:0;display:grid;gap:12px}}
.decide>li{{background:var(--card);border:1px solid var(--line);border-radius:4px;padding:18px 20px}}
.decide>li:target{{outline:2.5px solid var(--acc)}}
.lead-item{{border-color:var(--ink)!important;border-width:1.5px!important}}
.lead-item .k{{margin:0 0 4px;font-size:13px;font-weight:600;color:var(--acc)}}
.lead-item p{{margin:6px 0 0}}
.gc{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:4px 24px}}
.gc ul,.drop{{margin:0;padding-left:18px}}.gc li,.drop li{{margin:2px 0}}
.drop{{color:var(--mute)}}
.mapbox{{background:var(--card);border:1px solid var(--line);border-radius:4px;overflow-x:auto}}
.mapbox svg{{display:block;width:100%;height:auto}}
.lane-bg{{fill:var(--card)}}.lane-bg.odd{{fill:var(--soft)}}
.lane-t{{fill:var(--mute);font:600 12px Inter,sans-serif;letter-spacing:.04em}}
.n{{cursor:pointer}}
.n .box{{fill:var(--card);stroke:var(--ink);stroke-width:1.5}}
.n.new .box{{stroke:var(--acc);stroke-width:2.5}}
.n.existing .box{{fill:var(--soft);stroke:var(--edge);stroke-dasharray:5 4}}
.n .pb{{display:none}}
.n .k{{fill:var(--mute);font:700 10.5px Inter,sans-serif;letter-spacing:.06em}}.n.new .k,.n.changed .k{{fill:var(--acc)}}
.n .t{{fill:var(--ink);font:600 15px Inter,sans-serif}}
.n .d{{fill:var(--mute);font:400 12.5px Inter,sans-serif}}
.n.sel .box{{fill:var(--accsoft);stroke:var(--acc);stroke-width:2.5}}
.n.dim{{opacity:.4}}
.n:focus-visible{{outline:none}}.n:focus-visible .box{{stroke:var(--acc);stroke-width:4}}
.e path{{fill:none;stroke:var(--edge);stroke-width:1.6}}
.e .lb{{fill:var(--bg);stroke:var(--line)}}
.e text{{fill:var(--ink);font:500 12px Inter,sans-serif}}
.e.on path{{stroke:var(--acc);stroke-width:2.4}}.e.on .lb{{stroke:var(--acc)}}
.e.dim{{opacity:.25}}
.key{{margin:12px 0 0;font-size:14px;color:var(--mute)}}
.gap{{margin:0 0 14px;padding:10px 14px;background:var(--accsoft);border-radius:4px;font-size:15px}}
.pieces{{margin-top:18px;border-top:1px solid var(--line)}}
.piece{{border-bottom:1px solid var(--line)}}
.piece summary{{display:grid;grid-template-columns:92px minmax(0,1fr);gap:2px 12px;padding:14px 4px;cursor:pointer;list-style:none}}
.piece summary::-webkit-details-marker{{display:none}}
.piece summary .st{{grid-row:span 2;font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--mute);padding-top:3px}}
.piece.new .st,.piece.changed .st{{color:var(--acc)}}
.piece summary .nt{{color:var(--mute);font-size:15px}}
.piece[open] summary,.piece.on summary{{background:var(--accsoft)}}
.piece:target summary{{outline:2.5px solid var(--acc)}}
.piece dl{{display:grid;grid-template-columns:92px minmax(0,1fr);gap:8px 12px;margin:0;padding:6px 4px 18px;font-size:15px}}
.piece dt{{color:var(--mute);font-size:13px;font-weight:600;padding-top:2px}}
.piece dd{{margin:0}}.piece dd ul{{margin:0;padding:0;list-style:none}}.piece dd p{{margin:0}}
.warn{{color:var(--acc);font-weight:600}}
.muted{{color:var(--mute)}}
.crit{{list-style:none;margin:0;padding:0}}
.crit li{{display:grid;grid-template-columns:28px minmax(0,1fr);gap:12px;padding:14px 0;border-top:1px solid var(--line)}}
.crit li:target{{background:var(--accsoft)}}
.crit .num{{font:600 16px "Space Grotesk",sans-serif;color:var(--acc)}}
.crit strong{{display:block}}
.crit .body{{color:var(--mute)}}
.crit p{{margin:8px 0 0;display:flex;flex-wrap:wrap;gap:6px}}
.tag{{font-size:13px;font-weight:600;padding:2px 10px;border:1px solid var(--line);border-radius:999px;text-decoration:none;background:var(--card)}}
.tag:hover{{border-color:var(--ink)}}
.risks{{list-style:none;margin:0;padding:0;display:grid;gap:10px}}
.risks li:target{{background:var(--accsoft)}}
.risks b{{color:var(--acc);margin-right:4px}}
{plan_ata.CSS if ata else ''}
.log{{list-style:none;margin:0;padding:0;font-size:15px;color:var(--mute)}}.log li{{margin-bottom:8px}}
.who{{font-size:12px;font-weight:600;padding:1px 8px;border-radius:999px;background:var(--soft);color:var(--ink);margin-right:4px}}
</style></head><body>
<main>
<p class="eyebrow">{e(eyebrow)}{e(structural)}</p>
<h1>{e(feature)}</h1>
{intro}
{sections}
</main>

<script type="application/json" id="map-data">{data}</script>
<script>
{{
const D = JSON.parse(document.getElementById('map-data').textContent);
const svg = document.getElementById('graph');
const NS = 'http://www.w3.org/2000/svg';
const W = 236, H = 96, GX = 200, GY = 14, TOP = 34, PADX = 16, PADY = 14;
const STATE = {{ new: 'nova', changed: 'alterada', existing: 'existente' }};
let sel = null;

const ids = D.nodes.map(n => n.id);
const preds = id => D.edges.filter(x => x.to === id && ids.includes(x.from)).map(x => x.from);
const depth = {{}};
const dep = (id, seen = new Set()) => {{
  if (id in depth) return depth[id];
  if (seen.has(id)) return 0;
  seen.add(id);
  const p = preds(id);
  return (depth[id] = p.length ? 1 + Math.max(...p.map(x => dep(x, seen))) : 0);
}};
ids.forEach(id => dep(id));
const lanes = [];
D.nodes.forEach(n => {{ if (!lanes.includes(n.lane)) lanes.push(n.lane); }});
lanes.sort((a, b) => (a === 'Já existe') - (b === 'Já existe'));
const cols = Math.max(1, ...ids.map(id => depth[id] + 1));

const el = (tag, attrs, parent) => {{ const x = document.createElementNS(NS, tag); for (const k in attrs) x.setAttribute(k, attrs[k]); if (parent) parent.appendChild(x); return x; }};
const wrap = (s, max, n) => {{
  const out = [''];
  for (const w of String(s || '').split(/\\s+/)) {{
    const cur = out[out.length - 1];
    if (cur && (cur + ' ' + w).length > max) {{ if (out.length === n) {{ out[n - 1] = cur.replace(/\\s*\\S*$/, '') + '…'; return out; }} out.push(w); }}
    else out[out.length - 1] = (cur + ' ' + w).trim();
  }}
  return out;
}};

function draw() {{
  if (!D.nodes.length) {{ svg.parentElement.hidden = true; return; }}
  const pos = {{}};
  let y = 0;
  const bands = [];
  lanes.forEach((ln, li) => {{
    const stack = {{}};
    D.nodes.filter(n => n.lane === ln).forEach(n => {{ const c = depth[n.id]; stack[c] = (stack[c] || 0) + 1; pos[n.id] = {{ x: PADX + c * (W + GX), y: y + TOP + (stack[c] - 1) * (H + GY) }}; }});
    const h = TOP + Math.max(...Object.values(stack)) * (H + GY) - GY + PADY;
    bands.push({{ ln, y, h, odd: li % 2 }});
    y += h;
  }});
  const vw = PADX * 2 + cols * W + (cols - 1) * GX, vh = y;
  svg.setAttribute('viewBox', `0 0 ${{vw}} ${{vh}}`);
  // Below ~70% of its natural size the text gets unreadable; the map scrolls sideways instead.
  svg.style.minWidth = `${{Math.round(vw * 0.7)}}px`;
  svg.replaceChildren();
  const defs = el('defs', {{}}, svg);
  ['m', 'mo'].forEach(id => {{ const mk = el('marker', {{ id, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto' }}, defs); el('path', {{ d: 'M0,0 L10,5 L0,10 z' }}, mk).style.fill = id === 'm' ? 'var(--edge)' : 'var(--acc)'; }});
  bands.forEach(b => {{
    el('rect', {{ class: `lane-bg${{b.odd ? ' odd' : ''}}`, x: 0, y: b.y, width: vw, height: b.h }}, svg);
    el('text', {{ class: 'lane-t', x: PADX, y: b.y + 22 }}, svg).textContent = b.ln.toUpperCase();
  }});
  const eg = el('g', {{}}, svg);
  D.edges.forEach(x => {{
    const a = pos[x.from], b = pos[x.to];
    if (!a || !b) return;
    const g = el('g', {{ class: 'e', 'data-from': x.from, 'data-to': x.to }}, eg);
    const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x - 3, y2 = b.y + H / 2, cx = (x1 + x2) / 2;
    el('path', {{ d: `M${{x1}},${{y1}} C${{cx}},${{y1}} ${{cx}},${{y2}} ${{x2}},${{y2}}`, 'marker-end': 'url(#m)' }}, g);
    if (x.label) {{
      const txt = x.label.length > 24 ? x.label.slice(0, 23) + '…' : x.label;
      const r = el('rect', {{ class: 'lb', rx: 10 }}, g);
      const tx = el('text', {{ x: cx, y: (y1 + y2) / 2 + 4, 'text-anchor': 'middle' }}, g);
      tx.textContent = txt;
      const bb = tx.getBBox();
      Object.entries({{ x: bb.x - 8, y: bb.y - 3, width: bb.width + 16, height: bb.height + 6 }}).forEach(([k, v]) => r.setAttribute(k, v));
      el('title', {{}}, g).textContent = x.label;
    }}
  }});
  D.nodes.forEach(n => {{
    const p = pos[n.id];
    const g = el('g', {{ class: `n ${{n.state || 'existing'}}`, 'data-id': n.id, tabindex: 0, role: 'button', 'aria-label': n.label, transform: `translate(${{p.x}},${{p.y}})` }}, svg);
    el('rect', {{ class: 'box', width: W, height: H, rx: 4 }}, g);
    el('text', {{ class: 'k', x: 16, y: 22 }}, g).textContent = (STATE[n.state] || n.state || '').toUpperCase();
    const tl = wrap(n.label, 25, 2);
    tl.forEach((l, i) => {{ el('text', {{ class: 't', x: 16, y: 42 + i * 18 }}, g).textContent = l; }});
    wrap(n.note, 34, tl.length > 1 ? 1 : 2).forEach((l, i) => {{ el('text', {{ class: 'd', x: 16, y: 42 + tl.length * 18 + 2 + i * 16 }}, g).textContent = l; }});
    el('title', {{}}, g).textContent = n.note || n.label;
    g.addEventListener('click', () => pick(n.id, true));
    g.addEventListener('keydown', ev => {{ if (ev.key === 'Enter' || ev.key === ' ') {{ ev.preventDefault(); pick(n.id, true); }} }});
  }});
  paint();
}}

function paint() {{
  const near = new Set(sel ? [sel, ...D.edges.filter(x => x.from === sel || x.to === sel).flatMap(x => [x.from, x.to])] : []);
  svg.querySelectorAll('.n').forEach(g => {{ g.classList.toggle('sel', g.dataset.id === sel); g.classList.toggle('dim', !!sel && !near.has(g.dataset.id)); }});
  svg.querySelectorAll('.e').forEach(g => {{
    const on = !!sel && (g.dataset.from === sel || g.dataset.to === sel);
    g.classList.toggle('on', on); g.classList.toggle('dim', !!sel && !on);
    g.querySelector('path').setAttribute('marker-end', on ? 'url(#mo)' : 'url(#m)');
  }});
  document.querySelectorAll('.piece').forEach(p => p.classList.toggle('on', p.dataset.id === sel));
}}

function pick(id, fromMap) {{
  sel = fromMap && sel === id ? null : id;
  paint();
  const p = sel && document.querySelector(`.piece[data-id="${{CSS.escape(sel)}}"]`);
  if (!p) return;
  p.open = true;
  const smooth = !matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (fromMap) p.scrollIntoView({{ block: 'nearest', behavior: smooth ? 'smooth' : 'auto' }});
  else document.getElementById('mapa').scrollIntoView({{ behavior: smooth ? 'smooth' : 'auto' }});
}}

document.addEventListener('click', ev => {{
  const a = ev.target.closest('a[data-node]');
  if (a) {{ ev.preventDefault(); pick(a.dataset.node, false); }}
}});
document.querySelectorAll('.piece').forEach(p => p.addEventListener('toggle', () => {{
  if (p.open) {{ sel = p.dataset.id; paint(); }} else if (sel === p.dataset.id) {{ sel = null; paint(); }}
}}));
if (location.hash.startsWith('#n-')) {{ const t = document.querySelector(location.hash); if (t && t.tagName === 'DETAILS') t.open = true; }}
const graphRO = new ResizeObserver(draw);
graphRO.observe(svg.parentElement);
}}
</script>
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
