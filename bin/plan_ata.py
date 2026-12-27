"""The plan gate page when there is a review record (`ata`): a three-line verdict, the architecture as diagrams
(`graph`, `sequence`, `paths`), the user's choices and what gets fixed first; the rest is folded. Text and anchors
are escaped here; the shape was checked by `wf-report.py brief plan --ata`, which also uses `crossed`."""
import html
import re

VERDICT = {"approve": "Aprovar", "conditions": "Aprovar com condições", "reject": "Não aprovar"}
DECISION = {"accept": "aceitar", "conditions": "com condição", "reject": "rejeitar"}
SEVERITY = {"high": "grave", "medium": "médio", "proof": "falta prova"}
EVIDENCE = {"read": "lido no código", "suspected": "suspeita", "reproduced": "reproduzido"}
NODE_STATES = ("new", "changed", "existing", "planned", "risk", "off")

WIDTH, NODE_W, NODE_H, GAP_X, GAP_Y = 680, 166, 56, 81, 54

CSS = """
:root{--bg:#fbfcfc;--ink:#1f2a2e;--soft:#647378;--line:#d5dee0;--accent:#0f766e;--tint:#eef6f5;--bad:#b4432f;
--font:"Figtree",ui-sans-serif,system-ui,sans-serif;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121718;--ink:#dfe7e8;--soft:#8fa0a4;--line:#313d40;--accent:#5eead4;--tint:#16211f;--bad:#f2917c;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#121718;--ink:#dfe7e8;--soft:#8fa0a4;--line:#313d40;--accent:#5eead4;--tint:#16211f;--bad:#f2917c;color-scheme:dark}
*{box-sizing:border-box;margin:0;padding:0;min-width:0}
body{background:var(--bg);color:var(--ink);font:300 16px/1.6 var(--font);padding:56px 20px 88px}
main{max-width:680px;margin:0 auto}
h1{font-weight:300;font-size:2rem;line-height:1.2;text-wrap:balance}
h2{font-weight:400;font-size:1.25rem;margin-bottom:6px;text-wrap:balance}
h3{font-weight:400;font-size:1.05rem;margin-bottom:10px}
b,strong{font-weight:500}a{color:inherit}
code{font:.85em ui-monospace,Menlo,monospace;overflow-wrap:anywhere}
.eyebrow{font-size:.85rem;color:var(--accent);margin-bottom:8px}
.soft,.lede,section>p{color:var(--soft)}.lede{margin-top:10px}
section{margin-top:72px}
figure{margin-top:24px;overflow-x:auto}
svg{display:block;width:100%;min-width:540px;height:auto;font-family:var(--font)}
.checks{margin-top:28px;border-top:1px solid var(--line)}
.checks div{display:grid;grid-template-columns:120px 1fr;gap:16px;padding:12px 0;border-bottom:1px solid var(--line)}
.checks dt{color:var(--soft)}.checks dd.bad{color:var(--bad);font-weight:400}.checks dd.ok{color:var(--accent);font-weight:400}
.ask{margin-top:24px}
.opts{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.opts div{border:1px solid var(--line);border-radius:8px;padding:12px 16px}
.opts div.rec{background:var(--tint);border-color:transparent}
.opts b{display:block}.opts span{color:var(--soft);font-size:.92rem}
.list{list-style:none}.list>li{padding:12px 0;border-bottom:1px solid var(--line)}.list>li:first-child{border-top:1px solid var(--line)}
.list small{display:block;color:var(--soft);font-size:.85rem}
.folds{margin-top:72px}
details{border-bottom:1px solid var(--line)}.folds>details:first-child{border-top:1px solid var(--line)}
summary{cursor:pointer;padding:13px 0;color:var(--soft)}
summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
details>:not(summary){margin-bottom:16px}
details ul,details ol{padding-left:20px;font-size:.92rem}details li{margin-top:6px}
.piece summary{color:var(--ink)}.piece .st,.piece .nt{color:var(--soft)}.piece .st{margin-right:8px}.piece .nt{margin-left:8px}
dt{color:var(--soft);font-size:.85rem}dd{margin-bottom:6px}
.crit{padding-left:0}.crit li{list-style:none;display:grid;grid-template-columns:24px minmax(0,1fr);gap:8px}
.crit .num{color:var(--accent)}.crit strong{display:block}.crit p{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:4px}
.muted,.key{color:var(--soft)}.warn{color:var(--bad)}
:target{background:var(--tint)}
.t{fill:var(--ink);font-size:14px;font-weight:400}
.s{fill:var(--soft);font-size:12px;font-weight:400;paint-order:stroke;stroke:var(--bg);stroke-width:5px;stroke-linejoin:round}
.s.bad{fill:var(--bad)}
.b{fill:none;stroke:var(--line);stroke-width:1.2}
.b.new{stroke:var(--accent);fill:var(--tint)}
.b.changed{stroke:var(--accent);stroke-width:2}
.b.planned{stroke:var(--accent);stroke-dasharray:5 4}
.b.risk{stroke:var(--bad);stroke-width:1.5}
.b.off{stroke-dasharray:3 4}
.l{fill:none;stroke:var(--soft);stroke-width:1.1}
.l.bad{stroke:var(--bad);stroke-width:1.5}
.tip{fill:var(--soft)}.tip.bad{fill:var(--bad)}
.life{stroke:var(--line);stroke-width:1;stroke-dasharray:2 5}
.loop{fill:var(--tint);stroke:none}
@media (max-width:520px){.opts{grid-template-columns:1fr}.checks div{grid-template-columns:1fr;gap:2px}section,.folds{margin-top:52px}body{padding-top:36px}}
"""


def e(v) -> str:
    return html.escape(str(v), quote=True)


def anchor(prefix: str, v) -> str:
    return f"{prefix}-{re.sub(r'[^A-Za-z0-9-]+', '-', str(v)).strip('-') or 'x'}"


def text(x, y, value, cls="t", anchor_="middle") -> str:
    return f'<text x="{x:.0f}" y="{y:.0f}" class="{cls}" text-anchor="{anchor_}">{e(value)}</text>'


def box(x, y, w, h, title, note="", state="existing") -> str:
    cy = y + h / 2 + (-4 if note else 5)
    out = f'<rect class="b {state}" x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h}" rx="8"/>'
    return out + text(x + w / 2, cy, title) + (text(x + w / 2, cy + 17, note, "s") if note else "")


def arrow(points, mid, bad=False) -> str:
    d = "M" + " L".join(f"{x:.0f} {y:.0f}" for x, y in points)
    kind = "bad" if bad else ""
    return f'<path class="l {kind}" d="{d}" marker-end="url(#{mid}{kind})"/>'


def figure(height, label, mid, body) -> str:
    markers = "".join(f'<marker id="{mid}{k}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" '
                      f'orient="auto"><path class="tip {k}" d="M0 0L8 4L0 8z"/></marker>' for k in ("", "bad"))
    return (f'<figure><svg viewBox="0 0 {WIDTH} {height:.0f}" role="img" aria-label="{e(label)}">'
            f"<defs>{markers}</defs>{body}</svg></figure>")


def cells(nodes) -> dict:
    """Top-left corner of each node; the grid is centred on the columns it uses."""
    cols = max(n["col"] for n in nodes) + 1
    left = (WIDTH - cols * NODE_W - (cols - 1) * GAP_X) / 2
    return {n["id"]: (left + n["col"] * (NODE_W + GAP_X), 8 + n["row"] * (NODE_H + GAP_Y)) for n in nodes}


def ends(pos, edge):
    (ax, ay), (bx, by) = pos[edge["from"]], pos[edge["to"]]
    if ay == by:
        right = bx > ax
        return (ax + (NODE_W if right else 0), ay + NODE_H / 2), (bx + (-2 if right else NODE_W + 2), by + NODE_H / 2)
    down = by > ay
    return (ax + NODE_W / 2, ay + (NODE_H if down else 0)), (bx + NODE_W / 2, by + (-2 if down else NODE_H + 2))


def crossed(nodes, edge):
    """Id of a node the straight arrow of `edge` would be drawn over, or None."""
    pos = cells(nodes)
    (x1, y1), (x2, y2) = ends(pos, edge)
    for n in nodes:
        if n["id"] in (edge["from"], edge["to"]):
            continue
        x, y = pos[n["id"]]
        for i in range(1, 100):
            px, py = x1 + (x2 - x1) * i / 100, y1 + (y2 - y1) * i / 100
            if x < px < x + NODE_W and y < py < y + NODE_H:
                return n["id"]
    return None


def graph_svg(d, mid) -> str:
    pos = cells(d["nodes"])
    out, labels, spoken = [], [], []
    name = {n["id"]: n["label"] for n in d["nodes"]}
    for edge in d["edges"]:
        (x1, y1), (x2, y2) = ends(pos, edge)
        out.append(arrow([(x1, y1), (x2, y2)], mid))
        label = edge.get("label", "")
        if label:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            labels.append(text(mx, my - 8, label, "s") if y1 == y2 else text(mx + 8, my + 4, label, "s", "start"))
        spoken.append(f"{name[edge['from']]} para {name[edge['to']]} {label}".strip())
    for n in d["nodes"]:
        x, y = pos[n["id"]]
        out.append(box(x, y, NODE_W, NODE_H, n["label"], n.get("note", ""), n["state"]))
    height = max(y for _, y in pos.values()) + NODE_H + 8
    return figure(height, f"{d['title']}. {'. '.join(spoken)}", mid, "".join(out + labels))


def sequence_svg(d, mid) -> str:
    actors, steps, row = d["actors"], d["steps"], 40
    xs = [90 + i * (500 / (len(actors) - 1)) for i in range(len(actors))]
    w = min(124, 500 / (len(actors) - 1) - 8)
    height = 62 + row * len(steps)
    out = []
    if d.get("loop"):
        first, last = d["loop"]["first"], d["loop"]["last"]
        spanned = [xs[s[k]] for s in steps[first:last + 1] for k in ("from", "to")]
        left, right = min(spanned) - 4, max(spanned) + 4
        out.append(f'<rect class="loop" x="{left:.0f}" y="{68 + row * first - 22}" width="{right - left:.0f}" '
                   f'height="{row * (last - first + 1)}" rx="8"/>')
        out.append(text(min(right + 8, WIDTH - 46), 68 + row * first + (row * (last - first)) / 2 - 4, "repete", "s", "start"))
    for x, actor in zip(xs, actors):
        out.append(f'<line class="life" x1="{x:.0f}" y1="34" x2="{x:.0f}" y2="{height - 4}"/>')
        out.append(box(x - w / 2, 4, w, 30, actor))
    for i, s in enumerate(steps):
        y, a, b, bad = 68 + row * i, s["from"], s["to"], bool(s.get("bad"))
        cls = "s bad" if bad else "s"
        if a == b:
            x = xs[a]
            # To the right unless the text would leave the drawing.
            side = 1 if a < len(actors) - 1 and x + 34 + len(s["text"]) * 6 <= WIDTH else -1
            out.append(arrow([(x, y - 14), (x + 26 * side, y - 14), (x + 26 * side, y + 2), (x + 3 * side, y + 2)], mid, bad))
            out.append(text(x + 34 * side, y - 2, s["text"], cls, "start" if side > 0 else "end"))
        else:
            half = len(s["text"]) * 3.2
            cx = min(max((xs[a] + xs[b]) / 2, half + 4), WIDTH - half - 4)
            out.append(arrow([(xs[a], y), (xs[b] - (2 if b > a else -2), y)], mid, bad))
            out.append(text(cx, y - 6, s["text"], cls))
    spoken = ". ".join(f"{actors[s['from']]} para {actors[s['to']]}: {s['text']}" for s in steps)
    return figure(height, f"{d['title']}. {spoken}", mid, "".join(out))


def paths_svg(d, mid) -> str:
    checks, row, cx = d["checks"], 92, 190
    out, spoken = [], []
    for i, c in enumerate(checks):
        y = 40 + row * i
        o = c["outcome"]
        bad = bool(o.get("bad"))
        out.append(f'<polygon class="b" points="{cx},{y - 30} {cx + 98},{y} {cx},{y + 30} {cx - 98},{y}"/>')
        out.append(text(cx, y + 5, c["question"]))
        out.append(arrow([(cx + 98, y), (418, y)], mid, bad))
        out.append(text(354, y - 8, c["fail"], "s bad" if bad else "s"))
        out.append(box(420, y - 26, 236, 52, o["label"], o.get("note", ""), "risk" if bad else "existing"))
        below = y + row - (30 if i < len(checks) - 1 else 26)
        out.append(arrow([(cx, y + 30), (cx, below - 2)], mid))
        out.append(text(cx + 8, y + 49, c["pass"], "s", "start"))
        spoken.append(f"{c['question']} {c['fail']}: {o['label']}")
    end_y = 40 + row * len(checks) - 26
    out.append(box(cx - 90, end_y, 180, 52, d["end"]["label"], d["end"].get("note", ""), "new"))
    return figure(end_y + 60, f"{d['title']}. {'. '.join(spoken)}. Fim: {d['end']['label']}", mid, "".join(out))


DRAW = {"graph": graph_svg, "sequence": sequence_svg, "paths": paths_svg}


def question_html(i, q) -> str:
    options = "".join(
        f'<div{" class=" + chr(34) + "rec" + chr(34) if n == q["recommended"] else ""}><b>{e(o["label"])}'
        f'{" (recomendado)" if n == q["recommended"] else ""}</b><span>{e(o["text"])}</span></div>'
        for n, o in enumerate(q["options"]))
    return f'<div class="ask" id="q-{i}"><h3>{e(q["title"])}</h3><div class="opts">{options}</div></div>'


def decision_html(d) -> str:
    def side(title, items):
        return f"<p><b>{title}</b></p><ul>" + "".join(f"<li>{e(t)}</li>" for t in items) + "</ul>"

    extra = "".join(f"<p><b>{title}:</b> {e(d[key])}</p>"
                    for key, title in (("condition", "Condição"), ("dropped", "Alternativa descartada")) if d.get(key))
    return (f'<li id="{anchor("d", d["id"])}"><b>{e(d["title"])}</b> <small>{DECISION[d["verdict"]]}</small>'
            f'{side("Ganha", d["gains"])}{side("Perde", d["losses"])}<p><b>Por quê:</b> {e(d["why"])}</p>{extra}</li>')


def fold(anchor_id, title, body) -> str:
    return f'<details id="{anchor_id}"><summary>{title}</summary><div>{body}</div></details>' if body else ""


def page(ata: dict, feature: str, eyebrow: str, ask: str, folds) -> str:
    """`folds` is [(anchor, title, html)] of the cycle's own sections, shown closed after the record."""
    checks = "".join(f'<div><dt>{e(c["label"])}</dt><dd class="{c["tone"]}">{e(c["text"])}</dd></div>' for c in ata["checks"])
    body = (f'<p class="eyebrow">{e(eyebrow)}</p><h1>{e(feature)}</h1><p class="lede">{e(ata["headline"])}</p>'
            f'<dl class="checks"><div><dt>Veredito</dt><dd>{VERDICT[ata["verdict"]]}</dd></div>{checks}</dl>')
    for i, d in enumerate(ata["diagrams"], 1):
        body += (f'<section id="{anchor("g", d["id"])}"><h2>{e(d["title"])}</h2><p>{e(d["check"])}</p>'
                 f'{DRAW[d["type"]](d, f"m{i}-")}</section>')
    if ata.get("questions"):
        body += ('<section id="decidir"><h2>Você decide</h2>'
                 + "".join(question_html(i, q) for i, q in enumerate(ata["questions"], 1)) + "</section>")
    if ata.get("fixes"):
        rows = "".join(
            f'<li id="{anchor("r", x["id"])}"><b>{e(x["title"])}</b><br>{e(x["condition"])}'
            f'<small>{SEVERITY[x["severity"]]} · {EVIDENCE[x["evidence"]]}</small></li>' for x in ata["fixes"])
        body += f'<section id="consertos"><h2>Será feito antes, se você aprovar</h2><ul class="list">{rows}</ul></section>'
    decisions = f'<ul class="list">{"".join(decision_html(d) for d in ata["decisions"])}</ul>'
    unproven = "".join(f"<li>{e(u)}</li>" for u in ata.get("unproven", []))
    body += '<div class="folds">' + fold("decisoes", "Decisões técnicas", decisions)
    body += fold("sem-prova", "O que ninguém verificou", f"<ul>{unproven}</ul>" if unproven else "")
    body += "".join(fold(*f) for f in folds) + "</div>"
    body += f'<p class="soft" style="margin-top:40px">{e(ask)}</p>'
    return (f'<!DOCTYPE html>\n<html lang="pt-BR"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>Arquitetura: {e(feature)}</title>'
            f'<link href="https://fonts.googleapis.com/css2?family=Figtree:wght@300;400;500&display=swap" rel="stylesheet">'
            f"<style>{CSS}</style></head><body><main>{body}</main></body></html>\n")
