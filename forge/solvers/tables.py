"""Analysis tasks that arrive as tables: 2-D frames and trusses, and electrical netlists."""
from __future__ import annotations
import re
import numpy as np
from forge.core.units import parse_number, to_si
from forge.solvers.electrical import solve_circuit
from forge.solvers.linear import frame, truss_joints


def _table(rows):
    rows = [[str(c).strip() for c in r] for r in rows if any(str(c).strip() for c in r)]
    if len(rows) < 2:
        return None
    hdr, units = [], []
    for h in rows[0]:
        m = re.match(r"(.*?)\s*[\[(](.*?)[\])]\s*$", h)
        hdr.append((m.group(1) if m else h).strip().lower())
        units.append(m.group(2) if m else "")
    return hdr, units, rows[1:]


def _tables(docs):
    for d in docs:
        if "rows" in d.facts:
            yield d.name, d.facts["rows"]
        for n, r in d.facts.get("sheets", {}).items():
            yield f"{d.name}:{n}", r


def _num(v, u, default=0.0):
    return to_si(parse_number(v), u) if v not in ("", "-") else default


def find_frame(docs):
    """Needs a node table (node, x, y, optional support, fx, fy, m) and a member table (start, end, area, inertia, E, optional udl, type)."""
    nodes = members = None
    for _, rows in _tables(docs):
        t = _table(rows)
        if not t:
            continue
        h, u, body = t
        if {"x", "y"} <= set(h) and any(k in h for k in ("node", "joint")):
            nodes = (h, u, body)
        elif any(k in h for k in ("start", "from", "i")) and any(k in h for k in ("end", "to", "j")) and any(k.startswith("a") for k in h):
            members = (h, u, body)
    if not nodes or not members:
        return None
    h, u, body = nodes
    col = lambda H, *n: next((H.index(k) for k in n if k in H), None)
    ids, xy, sup, loads = [], [], {}, {}
    ci, cx, cy, cs = col(h, "node", "joint"), h.index("x"), h.index("y"), col(h, "support", "restraint")
    cf = [col(h, "fx"), col(h, "fy"), col(h, "m", "mz", "moment")]
    for r in body:
        k = len(ids)
        ids.append(r[ci])
        xy.append((_num(r[cx], u[cx] or "m"), _num(r[cy], u[cy] or "m")))
        s = r[cs].lower() if cs is not None and cs < len(r) else ""
        if s.startswith("fix"): sup[k] = (1, 1, 1)
        elif s.startswith("pin") or s.startswith("hinge"): sup[k] = (1, 1, 0)
        elif s.startswith("roll"): sup[k] = (0, 1, 0)
        f = [_num(r[c], u[c] or d) if c is not None and c < len(r) else 0.0 for c, d in zip(cf, ("N", "N", "N*m"))]
        if any(f): loads[k] = tuple(f)
    h, u, body = members
    c = dict(i=col(h, "start", "from", "i"), j=col(h, "end", "to", "j"), A=col(h, "area", "a"), I=col(h, "inertia", "i_y", "iy", "second moment", "izz"), E=col(h, "e", "modulus"), t=col(h, "type"), w=col(h, "udl", "w", "load"))
    mem, w = [], {}
    for q, r in enumerate(body):
        I = _num(r[c["I"]], u[c["I"]] or "m4") if c["I"] is not None else 0.0
        pin = I == 0 or (c["t"] is not None and re.match(r"truss|bar|pin", r[c["t"]].lower()) is not None)
        mem.append((ids.index(r[c["i"]]), ids.index(r[c["j"]]), _num(r[c["E"]], u[c["E"]] or "Pa") if c["E"] is not None else 210e9, _num(r[c["A"]], u[c["A"]] or "m2"), I, pin))
        if c["w"] is not None and r[c["w"]]: w[q] = _num(r[c["w"]], u[c["w"]] or "N/m")
    return dict(ids=ids, nodes=xy, members=mem, supports=sup, loads=loads, udls=w)


def analyse_frame(m):
    r = frame(m["nodes"], m["members"], m["supports"], m["loads"], m["udls"])
    checks = []
    Fx = sum(f[0] for f in m["loads"].values())
    Fy = sum(f[1] for f in m["loads"].values()) - sum(w * float(np.hypot(*np.subtract(m["nodes"][m["members"][q][1]], m["nodes"][m["members"][q][0]]))) for q, w in m["udls"].items())
    size = max(abs(Fx), abs(Fy), 1.0)
    checks.append(("horizontal forces balance", abs(r["reactions"][:, 0].sum() + Fx) / size < 1e-6))
    checks.append(("vertical forces balance", abs(r["reactions"][:, 1].sum() + Fy) / size < 1e-6))
    second = "none"
    if all(b[5] for b in m["members"]):
        try:
            f = truss_joints(m["nodes"], [(b[0], b[1]) for b in m["members"]], m["supports"], m["loads"])
            checks.append(("bar forces match joint equilibrium", bool(np.allclose(f, -r["member"][:, 0], rtol=1e-5, atol=size * 1e-6))))
            second = "joint equilibrium"
        except ValueError:
            pass
    if second == "none":                                               # split every member: a second discretisation of the same frame
        nodes, mem, ud = list(m["nodes"]), [], {}
        for q, (i, j, E, A, I, pin) in enumerate(m["members"]):
            if pin:
                mem.append((i, j, E, A, I, pin)); continue
            nodes.append(tuple(np.add(nodes[i], nodes[j]) / 2)); k = len(nodes) - 1
            for a, b in ((i, k), (k, j)):
                if q in m["udls"]: ud[len(mem)] = m["udls"][q]
                mem.append((a, b, E, A, I, pin))
        r2 = frame(nodes, mem, m["supports"], m["loads"], ud)
        n = len(m["nodes"])
        checks.append(("displacements unchanged when every member is split", bool(np.allclose(r2["u"][:n], r["u"], rtol=1e-5, atol=abs(r["u"]).max() * 1e-6))))
        second = "refined mesh and equilibrium"
    return r, checks, second


def find_circuit(docs):
    for name, rows in _tables(docs):
        t = _table(rows)
        if not t:
            continue
        h, u, body = t
        if any(k in h for k in ("element", "component", "name")) and sum(k.startswith("n") or k in ("from", "to", "+", "-") for k in h) >= 2 and "value" in h:
            v = h.index("value")
            nn = [i for i, k in enumerate(h) if k in ("n1", "n2", "node1", "node2", "node 1", "node 2", "from", "to", "+", "-")][:2]
            c = next(i for i, k in enumerate(h) if k in ("element", "component", "name"))
            cu = h.index("unit") if "unit" in h else None
            base = {"R": "ohm", "C": "F", "L": "H", "V": "V", "I": "A"}
            if len(nn) == 2:
                return [(r[c], r[nn[0]].replace("gnd", "0").replace("GND", "0"), r[nn[1]].replace("gnd", "0").replace("GND", "0"), _num(r[v], (r[cu] if cu is not None else "") or u[v] or base.get(r[c][0].upper(), ""))) for r in body]
    for d in docs:
        el = []
        for ln in d.text.splitlines():
            m = re.match(r"^\s*([RLCVI]\w*)\s+(\w+)\s+(\w+)\s+([\d.eE+-]+)\s*([A-Za-zΩµ]*)\s*$", ln)
            if m:
                base = {"R": "ohm", "C": "F", "L": "H", "V": "V", "I": "A"}[m.group(1)[0]]
                el.append((m.group(1), m.group(2), m.group(3), to_si(float(m.group(4)), m.group(5) or base)))
        fr = re.search(r"\bfreq(?:uency)?\s*(?:=|of|:)?\s*([\d.]+)\s*(k?Hz)", d.text, re.I)
        if len(el) >= 2:
            return el + ([("freq", "0", "0", to_si(float(fr.group(1)), fr.group(2)))] if fr else [])
    return None


analyse_circuit = solve_circuit
