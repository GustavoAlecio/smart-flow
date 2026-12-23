"""The review record (`ata`) of the plan gate drawn as HTML: questions as grids, risks as sequence diagrams,
containers as a C4 level 2 diagram and one gain/loss card per decision. Text and anchors are escaped here;
the shape was checked by `wf-report.py brief plan --ata`."""
import html
import re

VERDICT = {"approve": ("ok", "Aprovar"), "conditions": ("mid", "Aprovar com condições"), "reject": ("no", "Não aprovar")}
DECISION = {"accept": ("ok", "aceitar"), "conditions": ("mid", "com condição"), "reject": ("no", "rejeitar")}
SEVERITY = {"high": ("no", "grave"), "medium": ("mid", "médio"), "proof": ("mid", "prova")}
EVIDENCE = {"read": "lido no código", "suspected": "suspeita", "reproduced": "reproduzido"}

CSS = """
:root{--ok:light-dark(#1d7a4a,#54c78a);--okbg:light-dark(#e3f3e9,#173325);--mid:light-dark(#8a5200,#f0b354);--midbg:light-dark(#fbefd8,#3a2d14);--no:light-dark(#b3261e,#ff8077);--nobg:light-dark(#fbe7e5,#3d1d1b)}
.pill{display:inline-block;border-radius:99px;padding:2px 11px;font-size:13px;font-weight:700}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.mid{background:var(--midbg);color:var(--mid)}.pill.no{background:var(--nobg);color:var(--no)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-top:22px}
.stats div{background:var(--soft);border-radius:6px;padding:12px 14px;font-size:14px}.stats b{display:block;font-size:28px;line-height:1.1}
.ac{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:18px;margin-bottom:14px}
.ac:target{outline:2.5px solid var(--acc)}.ac p{margin:10px 0 0}
.hd{display:flex;justify-content:space-between;align-items:start;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.grid{display:grid;gap:4px;font-size:13px;text-align:center;margin-top:12px;overflow-x:auto}
.grid span{border-radius:5px;padding:7px 3px}.grid .h{color:var(--mute)}.grid .l{text-align:left;font-weight:700}
.grid .ok{background:var(--okbg);color:var(--ok);font-weight:700}.grid .bad{background:var(--nobg);color:var(--no);font-weight:700}.grid .flat{background:var(--soft)}
.rec{border-left:4px solid var(--ok);padding-left:10px}
.dia{overflow-x:auto}.dia svg{display:block;width:100%;height:auto;min-width:600px;font-family:Inter,system-ui,sans-serif}
.dia .box{fill:var(--card);stroke:var(--ink);stroke-width:1.2}.dia .box.chg{stroke:var(--acc);stroke-width:3}.dia .box.external{fill:var(--soft);stroke:var(--edge);stroke-dasharray:5 4}
.dia .head{fill:var(--soft)}.dia .life{stroke:var(--line);stroke-dasharray:4 4}
.dia .ln{fill:none;stroke:var(--edge);stroke-width:1.5}.dia .ln.dep{stroke-dasharray:5 4}.dia .ln.bad{stroke:var(--no);stroke-width:2.5}
.dia .tip{fill:var(--edge)}.dia .tip.bad{fill:var(--no)}
.dia text{fill:var(--ink);font-size:13px}.dia text.b{font-weight:700;font-size:14px}.dia text.m{fill:var(--mute);font-size:12px}.dia text.bad{fill:var(--no);font-weight:700}
.gl{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px}.gl div{border-radius:6px;padding:10px 12px}.gl ul{margin:4px 0 0;padding-left:18px}
.gl .g{background:var(--okbg)}.gl .p{background:var(--nobg)}
details.more{margin-top:14px}details.more>summary{cursor:pointer;color:var(--mute);min-height:44px;display:flex;align-items:center}
"""


def e(v) -> str:
    return html.escape(str(v), quote=True)


def anchor(prefix: str, v) -> str:
    return f"{prefix}-{re.sub(r'[^A-Za-z0-9-]+', '-', str(v)).strip('-') or 'x'}"


def pill(kind: str, text: str) -> str:
    return f'<span class="pill {kind}">{e(text)}</span>'


def marker(mid: str) -> str:
    return "".join(f'<marker id="{mid}{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto"><path class="tip {k}" d="M0 0L10 5L0 10z"/></marker>' for k in ("", "bad"))


def text(x, y, value, cls="", anchor_="middle") -> str:
    return f'<text x="{x:.0f}" y="{y:.0f}" text-anchor="{anchor_}"{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}>{e(value)}</text>'


def sequence_svg(flow: dict, mid: str) -> str:
    actors, steps = flow["actors"], flow["steps"]
    width, row = 760, 46
    gap = width / len(actors)
    height = 58 + len(steps) * row
    at = lambda i: gap * i + gap / 2
    out = [f"<defs>{marker(mid)}</defs>"]
    for i, name in enumerate(actors):
        w = min(150, gap - 8)
        out.append(f'<line class="life" x1="{at(i):.0f}" y1="34" x2="{at(i):.0f}" y2="{height}"/>')
        out.append(f'<rect class="head" x="{at(i) - w / 2:.0f}" y="4" width="{w:.0f}" height="30" rx="6"/>')
        out.append(text(at(i), 24, name, "b"))
    for n, s in enumerate(steps, 1):
        y = 34 + n * row
        a, b, bad = s["from"], s["to"], "bad" if s.get("bad") else ""
        label = f"{n}. {s['text']}"
        half = len(label) * (3.9 if bad else 3.5)
        cx = min(max((at(a) + at(b)) / 2, half + 4), width - half - 4)
        if a == b:
            x = at(a)
            side = -1 if a == len(actors) - 1 else 1
            path = f"M{x:.0f},{y - 6} h{34 * side} v14 h{-31 * side}"
        else:
            path = f"M{at(a):.0f},{y} L{at(b) - (3 if b > a else -3):.0f},{y}"
        out.append(f'<path class="ln {bad}" d="{path}" marker-end="url(#{mid}{bad})"/>')
        out.append(text(cx, y - 9, label, bad))
    spoken = ". ".join(f"{actors[s['from']]} para {actors[s['to']]}: {s['text']}" for s in steps)
    return (f'<div class="dia"><svg viewBox="0 0 {width} {height}" role="img" aria-label="{e(spoken)}">'
            f'{"".join(out)}</svg></div>')


def containers_svg(c: dict) -> str:
    nodes, edges = c["nodes"], c.get("edges", [])
    depth = {n["id"]: 0 for n in nodes}
    # Longest path, bounded by the node count so a cycle cannot push columns without end.
    for _ in range(len(nodes) - 1):
        for x in edges:
            if x["from"] != x["to"]:
                depth[x["to"]] = min(len(nodes) - 1, max(depth[x["to"]], depth[x["from"]] + 1))
    cols = {d: i for i, d in enumerate(sorted(set(depth.values())))}
    w, h, gx, gy = 176, 68, 80, 30
    pos, used = {}, {}
    for n in nodes:
        col = cols[depth[n["id"]]]
        row = used.get(col, 0)
        used[col] = row + 1
        pos[n["id"]] = (10 + col * (w + gx), 10 + row * (h + gy))
    width = 20 + len(cols) * w + (len(cols) - 1) * gx
    height = 20 + max(used.values()) * (h + gy) - gy
    out, labels = [f"<defs>{marker('c')}</defs>"], []
    under = 0
    for x in edges:
        (ax, ay), (bx, by) = pos[x["from"]], pos[x["to"]]
        if abs(bx - ax) > w + gx:
            # An edge that skips a column would cross the boxes in between: it runs under all of them.
            under += 1
            x1, x2, low = ax + w / 2, bx + w / 2, height - 10 + under * 22
            path = f"M{x1},{ay + h} V{low} H{x2} V{by + h + 3}"
            y1 = y2 = low
        elif bx > ax:
            x1, y1, x2, y2 = ax + w, ay + h / 2, bx - 3, by + h / 2
            mx = (x1 + x2) / 2
            path = f"M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}"
        elif bx == ax:
            x1, y1, x2, y2 = ax + w / 2, ay + (h if by > ay else 0), bx + w / 2, by + (-3 if by > ay else h + 3)
            path = f"M{x1},{y1} L{x2},{y2}"
        else:
            x1, y1, x2, y2 = ax, ay + h / 2, bx + w + 3, by + h / 2
            mx = (x1 + x2) / 2
            path = f"M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}"
        dep = "dep" if x.get("deploy") else ""
        out.append(f'<path class="ln {dep}" d="{path}" marker-end="url(#c)"/>')
        if x.get("label"):
            labels.append(text((x1 + x2) / 2, (y1 + y2) / 2 - 6, x["label"], "m"))
    for n in nodes:
        x, y = pos[n["id"]]
        cls = " ".join(k for k, on in (("box", True), ("chg", n.get("changed")), (n["kind"], True)) if on)
        out.append(f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{34 if n["kind"] == "person" else 8}"/>')
        out.append(text(x + w / 2, y + (31 if n.get("note") else 40), n["label"], "b"))
        if n.get("note"):
            out.append(text(x + w / 2, y + 50, n["note"], "m"))
    height += under * 22
    spoken = ". ".join(n["label"] for n in nodes)
    return (f'<div class="dia"><svg viewBox="0 0 {width} {height}" style="max-width:{max(width, 600)}px;margin:auto" '
            f'role="img" aria-label="Contêineres: {e(spoken)}">{"".join(out + labels)}</svg></div>')


def question_html(i: int, q: dict) -> str:
    grid = ""
    if q.get("cols"):
        cells = ['<span></span>'] + [f'<span class="h">{e(c)}</span>' for c in q["cols"]]
        for row in q["rows"]:
            cells.append(f'<span class="l">{e(row["label"])}</span>')
            cells += [f'<span class="{e(c["tone"])}">{e(c["text"])}</span>' for c in row["cells"]]
        grid = (f'<div class="grid" style="grid-template-columns:minmax(90px,max-content) '
                f'repeat({len(q["cols"])},minmax(54px,1fr))">{"".join(cells)}</div>')
    return (f'<div class="ac" id="q-{i}"><h3>{e(q["title"])}</h3>{grid}'
            f'<p class="rec"><b>Recomendação:</b> {e(q["recommendation"])}</p></div>')


def risk_html(n: int, r: dict) -> str:
    kind, label = SEVERITY[r["severity"]]
    flow = sequence_svg(r["flow"], f"s{n}") if r.get("flow") else ""
    tag = pill(kind, f"{label} · {EVIDENCE[r['evidence']]}")
    return (f'<div class="ac" id="{anchor("r", r["id"])}"><div class="hd"><h3>{e(r["title"])}</h3>'
            f'{tag}</div><p>{e(r["consequence"])}</p>{flow}'
            f'<p class="rec"><b>Condição:</b> {e(r["condition"])}</p></div>')


def decision_html(d: dict) -> str:
    kind, label = DECISION[d["verdict"]]
    side = lambda cls, title, items: (f'<div class="{cls}"><b>{title}</b><ul>'
                                      + "".join(f"<li>{e(t)}</li>" for t in items) + "</ul></div>")
    condition = f' <b>Condição:</b> {e(d["condition"])}' if d.get("condition") else ""
    dropped = (f'<details class="more"><summary>Alternativa descartada</summary>{e(d["dropped"])}</details>'
               if d.get("dropped") else "")
    return (f'<div class="ac" id="{anchor("d", d["id"])}"><div class="hd"><h3>{e(d["title"])}</h3>{pill(kind, label)}</div>'
            f'<div class="gl">{side("g", "Ganha", d["gains"])}{side("p", "Perde", d["losses"])}</div>'
            f'<p class="rec"><b>Por quê:</b> {e(d["why"])}{condition}</p>{dropped}</div>')


def parts(ata: dict) -> dict:
    """The page's sections; counts come from the lists, so the header cannot disagree with the body."""
    questions, risks = ata.get("questions", []), ata.get("risks", [])
    kind, label = VERDICT[ata["verdict"]]
    reproduced = sum(1 for r in risks if r["evidence"] == "reproduced")
    stats = ((len(questions), "perguntas para você"), (len(risks), "riscos a corrigir ou aceitar"),
             (len(ata["decisions"]), "decisões técnicas"), (reproduced, "riscos reproduzidos em teste"))
    head = (f'<p style="margin:14px 0 0">{pill(kind, label)}</p><p class="lede">{e(ata["headline"])}</p>'
            f'<div class="stats">{"".join(f"<div><b>{n}</b>{t}</div>" for n, t in stats)}</div>')
    before = ""
    if questions:
        before += '<h2 id="decidir">Você decide</h2>' + "".join(question_html(i, q) for i, q in enumerate(questions, 1))
    if risks:
        before += '<h2 id="riscos">O que pode dar errado</h2>' + "".join(risk_html(i, r) for i, r in enumerate(risks, 1))
    if ata.get("containers"):
        before += ('<h2 id="conteineres">Como as peças conversam</h2><div class="ac">' + containers_svg(ata["containers"])
                   + '<p class="muted">Contorno em destaque: muda neste ciclo. Tracejado: acontece no deploy ou é externo.</p></div>')
    after = '<h2 id="decisoes">As decisões técnicas</h2>' + "".join(decision_html(d) for d in ata["decisions"])
    if ata.get("unproven"):
        after += ('<h2 id="sem-prova">O que ninguém provou</h2><div class="ac"><ul>'
                  + "".join(f"<li>{e(u)}</li>" for u in ata["unproven"]) + "</ul></div>")
    return {"head": head, "before": before, "after": after, "questions": len(questions)}
