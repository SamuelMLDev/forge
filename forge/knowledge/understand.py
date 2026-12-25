"""Reads requirements out of plain engineering text.

The reader knows only the *vocabulary* of a design model (names, aliases, units). It never knows task answers.
Each value is matched to a slot by unit compatibility and closeness in the sentence, and keeps its source sentence.
"""
from __future__ import annotations
import re
from dataclasses import asdict, dataclass
from forge.core.types import DesignModel
from forge.core.units import NUM_RE, UNIT_RE, dim, parse_number, to_si
from forge.knowledge.materials import CONCRETE, FLUIDS, MATERIALS, find_materials

SUPERSEDE = re.compile(r"\b(supersed\w+|revised to|amended|addendum|replaces the|takes precedence|updated to|corrected to)\b", re.I)
GE_NEG = re.compile(r"\b(?:not|never|no)\b[^.]{0,18}\b(?:less|lower|smaller|below|under|fall|drop)\b", re.I)
LE_NEG = re.compile(r"\b(?:not|never|no|cannot|without)\b[^.]{0,18}\b(?:exceed\w*|more|greater|above|over|larger|higher|deeper|bigger|heavier|wider|longer|thicker)\b", re.I)
LE = re.compile(r"(?:\b(?:at most|beyond|max(?:imum)?|less than|under|below|limited to|limit(?:ed|s)?|up to|within|keep\w*|restrict\w*|cap(?:ped)?|smaller than|lower than|allowable|permissible|permitted|lighter than)\b|≤|<=|<)", re.I)
GE = re.compile(r"(?:\b(?:at least|min(?:imum)?|exceed\w*|above|greater than|more than|higher than|or more|or higher|or better|or greater|required)\b|≥|>=|>)", re.I)
POST_LE = re.compile(r"^\s*(?:or (?:less|lower|under|below|smaller)|max(?:imum)?\b|or thereabouts)", re.I)
POST_GE = re.compile(r"^\s*(?:or (?:more|higher|better|greater|above)|min(?:imum)?\b)", re.I)
REQ = re.compile(r"\b(shall|must|should|required to|requires?|need(?:s|ed)? to|not exceed|no more than|at least|at most|limited to|no \w+er than|maximum|minimum)\b", re.I)


IDENT = re.compile(r"(?:\b(?:EN|ISO|BS|ASTM|AISI|SAE|ASME|DIN|IEC|clause|section|table|figure|drawing|item|part|no\.?|number|rev(?:ision)?|addendum|grade|class|type|phase|page|note|AA|b|B|C|S|DN|IPE|HE[AB])[\s-]*|[A-Za-z]-?|[-/])$", re.I)


@dataclass
class Quantity:
    value: float            # SI, or the denominator for ratios
    dim: str
    raw: str
    start: int
    end: int
    kind: str = "value"     # value | ratio | range
    hi: float | None = None
    unitless: bool = False


@dataclass
class Evidence:
    slot: str
    role: str               # param | var | out
    value: float | str
    raw: str
    doc: str
    sentence: str
    op: str | None = None
    ratio: bool = False
    hi: float | None = None
    supersedes: bool = False
    score: float = 0.0


def sentences(text: str) -> list[str]:
    lines, buf = [], ""
    for ln in text.replace("\r", "").split("\n"):
        s = ln.strip()
        new = not s or re.match(r"^([-*•#|]|\d+[.)]\s|[a-z][.)]\s|[A-Z])", s)
        if buf and (new or re.search(r"[.:;!?]$", buf)):
            lines.append(buf)
            buf = ""
        if s:
            buf = (buf + " " + s).strip()
    if buf:
        lines.append(buf)
    out = []
    for ln in lines:
        ln = re.sub(r"^([-*•#|]+|\d+[.)])\s+", "", ln).replace("**", "").replace("`", "")
        out += [p.strip() for p in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9(\"'])", ln) if p.strip()]
    return out


_QTY = re.compile(rf"(?<![\w./])({NUM_RE})(?:\s*(?:-|–|to|and)\s*({NUM_RE}))?[\s-]*((?:{UNIT_RE}))(?![A-Za-z])|(?<![\w.])({NUM_RE})(?:\s*(?:-|–|to|and)\s*({NUM_RE}))?(?![\w]|\.\d|/\d)")
_RATIO = re.compile(r"\b(?:L|l|span|length|height|h|H)\s?/\s?(\d{2,4})\b|(?:\b1\s?/\s?(\d{2,4})\b(?:\s?(?:of|th of)?\s?(?:the )?span)?)|\b1 in (\d{2,4})\b")
_PM = re.compile(r"^\s*(?:±|\+/-)\s*(\d+(?:\.\d+)?)\s*%")


def quantities(s: str) -> list[Quantity]:
    out, used = [], []
    for m in _RATIO.finditer(s):
        out.append(Quantity(float(next(g for g in m.groups() if g)), "ratio", m.group(), m.start(), m.end(), "ratio"))
        used.append(m.span())
    for m in _QTY.finditer(s):
        if any(a < m.end() and m.start() < b for a, b in used):
            continue
        if m.group(4):
            lo, hi = parse_number(m.group(4)), parse_number(m.group(5)) if m.group(5) else None
            if hi is not None and (hi <= lo or (re.search(r"\band\b", m.group()) and not re.search(r"\bbetween\s*$", s[:m.start()], re.I))):
                out.append(Quantity(lo, "1", m.group(4), m.start(), m.end(4), unitless=True))
                out.append(Quantity(hi, "1", m.group(5), m.start(5), m.end(), unitless=True))
                continue
            out.append(Quantity(lo, "1", m.group(), m.start(), m.end(), "value" if hi is None else "range", hi, unitless=True))
            continue
        unit = m.group(3)
        tail = s[m.end():]
        if unit == "in" and re.match(r"\s+(the|a|an|each|total|all|both|any|service|order|accordance|section|line|bending|this|its|one|two)\b", tail):
            out.append(Quantity(parse_number(m.group(1)), "1", m.group(1), m.start(), m.end(1), unitless=True))
            continue
        try:
            v = to_si(parse_number(m.group(1)), unit)
            hi = to_si(parse_number(m.group(2)), unit) if m.group(2) else None
            d = dim(unit)
        except Exception:                                              # noqa: BLE001 - not a real unit
            continue
        if hi is not None and re.search(r"\band\b", m.group()) and not re.search(r"\bbetween\b", s[:m.start()], re.I):
            v, hi = hi, None                                           # "2 and 3 kN": the unit belongs to the second number
        q = Quantity(v, d, m.group(), m.start(), m.end(), "value" if hi is None else "range", hi)
        pm = _PM.match(tail)
        if pm and hi is None:
            t = float(pm.group(1)) / 100
            q.kind, q.value, q.hi, q.end = "range", v * (1 - t), v * (1 + t), m.end() + pm.end()
        out.append(q)
    return sorted(out, key=lambda q: q.start)


def _alias_re(a: str):
    if a.startswith("="):
        return re.compile(rf"(?<![\w/]){re.escape(a[1:])}(?=\s*(?:=|:|≤|≥|<|>))")
    body = r"[\s-]+".join(re.escape(w) for w in a.split())
    return re.compile(rf"\b{body}(?:e?s|e?r)?\b", re.I)            # plurals and comparatives: deep, deeper


_CACHE: dict[str, re.Pattern] = {}


def alias_hits(s: str, aliases):
    for a in aliases:
        r = _CACHE.get(a) or _CACHE.setdefault(a, _alias_re(a))
        for m in r.finditer(s):
            yield m.start(), m.end(), a


def comparator(s: str, q: Quantity, prev_end: int) -> str | None:
    before, after = s[max(prev_end, q.start - 60):q.start], s[q.end:q.end + 22]
    if POST_LE.match(after): return "<="
    if POST_GE.match(after): return ">="
    if LE_NEG.search(before): return "<="
    if GE_NEG.search(before): return ">="
    le, ge = [m.start() for m in LE.finditer(before)], [m.start() for m in GE.finditer(before)]
    if le and (not ge or le[-1] > ge[-1]): return "<="
    if ge: return ">="
    return None


def slots(model: DesignModel, pack: dict):
    learned = pack.get("aliases", {})
    for role, items in (("param", model.params), ("var", model.vars), ("out", model.outs)):
        for it in items:
            if role == "param" and it.enum:
                continue
            yield role, it, list(it.aliases) + learned.get(f"{model.name}.{it.name}", [])


def match_sentence(s: str, model: DesignModel, pack: dict, shared=False):
    """Returns [(quantity, role, slot, score, alias)], one slot per quantity, one use per alias occurrence.
    shared=True lets one phrase fill several slots that use the same words ("long" is both a length and a span)."""
    qs = quantities(s)
    if not qs:
        return [], qs
    hits = [(a, b, al, role, it) for role, it, als in slots(model, pack) for a, b, al in alias_hits(s, als)]
    # a longer phrase owns its words: "yield strength" beats "strength"
    hits = [h for h in hits if not any(g is not h and g[0] <= h[0] and h[1] <= g[1] and (g[1] - g[0]) > (h[1] - h[0]) for g in hits)]
    pairs = []
    for h in hits:
        a, b, al, role, it = h
        for i, q in enumerate(qs):
            if q.kind == "ratio":
                slope = role == "param" and it.unit == "" and re.search(r"slope|gradient|fall", al)
                if not slope and not (role == "out" and it.unit and dim(it.unit) == dim("m") and model.span):
                    continue
            elif q.dim != dim(it.unit) and not (q.unitless and dim(it.unit) == dim("deg") and it.unit != ""):
                continue
            if a < q.end and q.start < b:
                continue
            if b <= q.start:
                gap, before = s[b:q.start], True
            else:
                gap, before = s[q.end:a], False
            d = len(gap) + (0 if before else 4)
            d += 45 * sum(1 for r in qs if r is not q and min(b, q.end) <= r.start < max(a, q.start))
            d += 14 * len(re.findall(r"[,;(]", gap)) + (12 if re.search(r"\band\b", gap) else 0)
            if before and re.fullmatch(r"\s*(?:\([^)]*\))?\s*(?:is|of|=|:|are|to|at|shall be|will be)?\s*", gap): d -= 8
            if not before and re.fullmatch(r"[\s-]*(?:(?:long|total|of|for)\s)?", gap): d -= 8
            if it.unit == "" and (len(gap) > 45 or "." in gap): continue
            d -= 0.4 * min(len(al), 25)
            if role == "out" and before:                                 # "the X of a long description must not exceed Y": the verb ties Y to its subject
                m = re.search(r"\b(?:must|shall|should|may|cannot|can|is to|needs to|has to)\b[^.;]{0,30}$", s[:q.start])
                if m and b <= m.start(): d = min(d, 12 + (m.start() - b) / 20)
            if d <= 75:
                pairs.append((d, i, (a, b), role, it, al))
    pairs.sort(key=lambda p: p[0])
    out, uq, uh, bound = [], set(), set(), {}
    for d, i, span, role, it, al in pairs:
        if (i in uq or span in uh) and not (shared and bound.get(i) == span):
            continue
        uq.add(i), uh.add(span)
        bound[i] = span
        out.append((qs[i], role, it, d, al))
    return out, qs


def read(model: DesignModel, docs: list[tuple[str, str]], pack: dict) -> dict:
    """docs: [(document name, text)]. Returns evidence and requirements, all with sources."""
    ev: list[Evidence] = []
    reqs, enums, loose, bare = [], {}, [], []
    for name, text in docs:
        doc_sup = bool(SUPERSEDE.search(name) or re.search(r"addend|revision|amend", name, re.I))
        for s in sentences(text):
            found, qs = match_sentence(s, model, pack)
            taken = {q.start for q, *_ in found}
            taken |= {q.start for q in qs for r in qs if r is not q and r.start < q.start < r.end}                      # the 25 % in "800 N ± 25 %"
            taken |= {q.start for q in qs if re.match(r"[\s-]*(?:phase|ph\b|Al\b)", s[q.start + len(q.raw.strip()):]) or re.search(r"(?:Al-|Ti-)$", s[:q.start])}
            loose += [dict(value=q.value, dim=q.dim, raw=q.raw.strip(), doc=name, sentence=s) for q in qs if q.start not in taken and not q.unitless and q.dim != "1"]
            bare += [dict(value=q.value, dim='1', raw=q.raw.strip(), doc=name, sentence=s) for q in qs if q.start not in taken and q.dim == '1' and q.kind == 'value' and not IDENT.search(s[max(0, q.start - 14):q.start])]
            sup = doc_sup or bool(SUPERSEDE.search(s))
            bound = False
            for q, role, it, d, al in found:
                prev = max([p.end for p in qs if p.end <= q.start], default=0)
                op = comparator(s, q, prev)
                if role == "param":
                    op = None
                    if q.kind == "ratio": q = Quantity(1 / q.value, "1", q.raw, q.start, q.end)   # "1 in 2000"
                    if it.positive and q.value <= 0 and it.unit != "°C":
                        continue
                if role == "out" and op is None:
                    if q.kind != "ratio" and not re.search(r"\b(fos|factor|limit|criteri|target|allow|permiss|require|shall|must|ratio|efficien)\w*", s, re.I):
                        # perhaps only a remark, but it is never dropped without saying so
                        (bare if q.dim == "1" else loose).append(dict(value=q.value, dim=q.dim, raw=q.raw.strip(), doc=name, sentence=s))
                        continue
                    op = it.sense
                if role == "out" and op != it.sense and it.name not in TWO_WAY: op = it.sense
                ev.append(Evidence(it.name, role, q.value, q.raw.strip(), name, s, op, q.kind == "ratio", q.hi, sup, round(d, 1)))
                bound = True
            for p in model.params:
                if p.enum:
                    for val, rx in p.enum.items():
                        m = re.search(rx, s, re.I)
                        if m and not re.search(r"\b(?:not|no|isn't)\s+$", s[:m.start()], re.I):
                            enums.setdefault(p.name, []).append((val, name, s, sup))
                            bound = True
                            break
            for v in model.vars:
                fam = {str(c).split()[0] for c in v.choices or [] if re.match(r"[A-Z]{2,}\s", str(c))}
                if len(fam) > 1:                                         # "use an IPE": limits the catalogue to that family
                    for f in fam:
                        if re.search(rf"\b{re.escape(f)}\b(?!\s?\d)", s): enums.setdefault(f"family:{v.name}", []).append((f, name, s, sup)); bound = True
                if v.choices and v.label_re:
                    for m in re.finditer(v.label_re, s, re.I):
                        lab = re.sub(r"\s+", " ", m.group().upper().replace(" ", "")) if v.choices and " " not in str(v.choices[0]) else m.group()
                        norm = {str(c).upper().replace(" ", ""): i for i, c in enumerate(v.choices)}
                        if lab.upper().replace(" ", "") in norm:
                            ev.append(Evidence(v.name, "var", float(norm[lab.upper().replace(" ", "")]), m.group(), name, s, None, supersedes=sup))
                            bound = True
            mats = find_materials(s)
            if mats or CONCRETE.search(s):
                bound = True
            if REQ.search(s):
                reqs.append({"text": s, "doc": name, "bound": bound})
    return {"evidence": [asdict(e) for e in ev], "enums": enums, "requirements": reqs, "loose": loose, "bare": bare}


TWO_WAY = {"velocity", "flow_velocity", "depth", "flow_depth", "froude", "diameter", "wall", "bore", "slenderness", "steel_ratio_min", "bar_gap", "head", "top_width", "volume", "csa", "drop_volts"} - {"drop_volts"}
MATERIAL_WORDS = r"^\S+[\s-]*(?:steel|stainless|alumini?um|alloy|T6|plate|bars? of steel)|^(?:304|316|1045|4140|6061|6082|7075)\b"

NEEDS_ANY = {"beam": ("dead", "live", "w", "P"), "timber_beam": ("dead", "live", "w", "P"), "truss": ("dead", "live", "w", "Pn"), "shaft": ("P", "T", "M", "F"), "cable": ("P", "I"), "rc_beam": ("MEd", "L")}


def infer(model: DesignModel, raw: dict) -> list[dict]:
    """An input with no recognised name can still be identified when one unclaimed value in the documents has its unit
    and no other open input shares that unit. Every value found this way is reported as an assumption."""
    have = {e["slot"] for e in raw["evidence"] if e["role"] == "param"}
    open_ = [p for p in model.params if not p.enum and p.name not in have]
    need = [p for p in open_ if p.default is None and not p.material]
    group = NEEDS_ANY.get(model.name, ())
    if group and not have & set(group): need += [model.param(n) for n in group]
    need += [p for p in open_ if p not in need and sum(dim(q.unit) == dim(p.unit) for q in open_) == 1]
    out, used = [], set()
    for p in need:
        d = dim(p.unit)
        if d in used or d == "1": continue
        c = [q for q in raw.get("loose", []) if q["dim"] == d]
        if len({round(q["value"], 12) for q in c}) == 1 and c[0]["value"] > 0:
            used.add(d); out.append(dict(slot=p.name, **c[0]))
    return out


def resolve(model: DesignModel, docs, raw: dict) -> dict:
    """Turns evidence into one value per slot; records conflicts, ranges, assumptions and gaps."""
    text = "\n".join(t for _, t in docs)
    params, src, conflicts, assumptions, missing, ranges = {}, {}, [], [], [], {}
    guessed = infer(model, raw)
    raw = dict(raw, evidence=raw["evidence"] + [asdict(Evidence(g["slot"], "param", g["value"], g["raw"], g["doc"], g["sentence"])) for g in guessed])
    assumptions += [{"slot": g["slot"], "value": g["value"], "inferred": True, "text": f"'{g['raw']}' was taken as the {model.param(g['slot']).desc}, because it is the only unexplained value with that unit"} for g in guessed]
    mats = list(dict.fromkeys(find_materials(text)))
    usable = [m for m in mats if ("timber" in m or m == "GL24h") == (model.name == "timber_beam")] if model.name in ("beam", "timber_beam") else mats
    mat = usable[0] if usable else None
    if len(usable) > 1:
        conflicts.append({"slot": "material", "values": usable, "used": min(usable, key=lambda m: MATERIALS[m]["fy"]),
                          "rule": "several materials named; the weakest one was used"})
        mat = conflicts[-1]["used"]
    for p in model.params:
        if p.enum:
            es = raw["enums"].get(p.name, [])
            sup = [e for e in es if e[3]]
            vals = list(dict.fromkeys(e[0] for e in (sup or es)))
            if vals:
                params[p.name], src[p.name] = vals[0], f"{(sup or es)[0][1]}: {(sup or es)[0][2]}"
                if len(vals) > 1:
                    conflicts.append({"slot": p.name, "values": vals, "used": vals[0], "rule": "first statement used"})
            elif p.default is not None:
                params[p.name] = p.default
                if not p.optional:
                    assumptions.append({"slot": p.name, "value": p.default, "text": f"{p.desc or p.name}: assumed '{p.default}'"})
            continue
        es = [e for e in raw["evidence"] if e["role"] == "param" and e["slot"] == p.name]
        sup = [e for e in es if e["supersedes"]]
        if sup and len(sup) < len(es):
            conflicts.append({"slot": p.name, "values": sorted({e["raw"] for e in es}), "used": sup[-1]["raw"], "rule": "a later statement says it supersedes the earlier one"})
        use = sup[-1:] if sup else es
        if use:
            vals = sorted({float(e["value"]) for e in use} | {float(e["hi"]) for e in use if e["hi"] is not None})
            distinct = vals[-1] - vals[0] > 1e-3 * max(abs(vals[-1]), 1e-12)
            pick = vals[-1] if p.worse == "high" else vals[0] if p.worse == "low" else float(use[0]["value"])
            params[p.name], src[p.name] = pick, f"{use[0]['doc']}: {use[0]['sentence']}"
            if distinct:
                ranges[p.name] = [vals[0], vals[-1]]
                is_range = any(e["hi"] is not None for e in use) and len(use) == 1
                if not is_range:
                    conflicts.append({"slot": p.name, "values": [f"{e['raw']} ({e['doc']})" for e in use], "used": pick,
                                      "rule": "documents disagree; the design must work for every stated value"})
            m = MATERIALS.get(mat) if mat else None
            if m and p.material and p.material in ("fy",) and abs(m[p.material] - pick) > 0.08 * pick:
                conflicts.append({"slot": p.name, "values": [use[0]["raw"], f"{mat}: {m[p.material]/1e6:g} MPa"], "used": min(pick, m[p.material]),
                                  "rule": "stated strength does not match the named material; the lower one was used"})
                params[p.name] = min(pick, m[p.material])
            continue
        if p.material == "fck" and CONCRETE.search(text):
            params[p.name], src[p.name] = float(CONCRETE.search(text).group(1)) * 1e6, "concrete class named in the documents"
        elif p.material in ("rho_f", "mu_f") and (fl := next((f for f in FLUIDS if re.search(rf"\b{f}\b", text, re.I)), None)):
            params[p.name], src[p.name] = FLUIDS[fl][p.material == "mu_f"], f"{fl} near 20 °C"
        elif p.material and mat and MATERIALS[mat].get(p.material) is not None:
            params[p.name], src[p.name] = MATERIALS[mat][p.material], f"{mat}: {MATERIALS[mat]['source']}"
        elif p.default is not None:
            v = to_si(p.default, p.unit) if not isinstance(p.default, str) else p.default
            params[p.name] = v
            if not p.optional:
                assumptions.append({"slot": p.name, "value": v, "text": f"{p.desc or p.name}: assumed {p.default:g} {p.unit}".strip()})
                if p.spread:
                    ranges[p.name] = [v * (1 - p.spread), v * (1 + p.spread)]
        else:
            missing.append({"slot": p.name, "text": p.desc or p.name, "unit": p.unit})
    fixed, cons = {}, []
    for i, e in enumerate(x for x in raw["evidence"] if x["role"] in ("var", "out")):
        source = f"{e['doc']}: {e['sentence']}"
        if e["role"] == "var" and e["op"] is None and e["hi"] is None:
            if e["slot"] in fixed and abs(fixed[e["slot"]]["value"] - e["value"]) > 1e-9:
                conflicts.append({"slot": e["slot"], "values": [fixed[e["slot"]]["raw"], e["raw"]], "used": e["raw"], "rule": "two sizes stated; the last one was used"})
            fixed[e["slot"]] = {"value": e["value"], "raw": e["raw"], "source": source}
        elif e["role"] == "var" and e["hi"] is not None:
            cons.append(dict(out=e["slot"], op=">=", value=e["value"], ref=None, factor=None, source=source, kind="user", raw=e["raw"]))
            cons.append(dict(out=e["slot"], op="<=", value=e["hi"], ref=None, factor=None, source=source, kind="user", raw=e["raw"]))
        else:
            c = dict(out=e["slot"], op=e["op"], value=None if e["ratio"] else e["value"], ref=model.span if e["ratio"] else None,
                     factor=1 / e["value"] if e["ratio"] else None, source=source, kind="user", raw=e["raw"], supersedes=e["supersedes"])
            cons.append(c)
    for v in model.vars:
        fams = {e[0] for e in raw["enums"].get(f"family:{v.name}", [])}
        if fams and v.name not in fixed:
            fixed[v.name] = {"values": [float(i) for i, c in enumerate(v.choices) if str(c).split()[0] in fams], "raw": "/".join(sorted(fams)), "source": raw["enums"][f"family:{v.name}"][0][2]}
    # a superseding limit removes earlier limits on the same output
    for c in [c for c in cons if c.get("supersedes")]:
        cons = [d for d in cons if d is c or d.get("supersedes") or (d["out"], d["op"]) != (c["out"], c["op"])]
    return dict(params=params, sources=src, conflicts=conflicts, assumptions=assumptions, missing=missing, ranges=ranges, fixed=fixed,
                constraints=cons, material=mat, unused=[q for q in raw.get("loose", []) if not any(g["raw"] == q["raw"] and g["sentence"] == q["sentence"] for g in guessed)] + [q for q in raw.get("bare", []) if not re.search(MATERIAL_WORDS, q["raw"] + " " + q["sentence"][q["sentence"].find(q["raw"]):][:30], re.I)],
                unbound=[r for r in raw["requirements"] if not r["bound"]], requirements=raw["requirements"])


def route(models: dict[str, DesignModel], docs, pack: dict) -> list[tuple[float, str]]:
    """Scores every design model against the text: vocabulary hits plus how many of its required inputs were actually found."""
    text = "\n".join(t for _, t in docs)
    w = pack.get("router", {})
    scored = []
    for m in models.values():
        kw = dict(m.keywords)
        kw.update(pack.get("keywords", {}).get(m.name, {}))
        k = sum(v for pat, v in kw.items() if re.search(rf"\b{pat}", text, re.I))
        if k <= 0:
            continue
        raw = read(m, docs, pack)
        got = {e["slot"] for e in raw["evidence"] if e["role"] == "param"}
        need = [p.name for p in m.params if p.default is None and not p.enum and not p.material]
        group = NEEDS_ANY.get(m.name)
        parts = [n in got for n in need] + ([bool(got & set(group))] if group else [])
        cover = sum(parts) / max(len(parts), 1)
        scored.append((round(w.get("keyword", 1.0) * k + w.get("coverage", 3.0) * cover, 3), m.name))
    return sorted(scored, reverse=True)
