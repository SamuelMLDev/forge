"""Design models written as data (JSON) instead of code: parameters, variables, equations, limits, objective.
Used for problems outside the built-in models, either supplied by the user or proposed by a language model."""
from __future__ import annotations
import re
import sympy as sp
from forge.core.types import DesignModel, Out, Param, Var
from forge.core.units import dim, to_si
from forge.solvers.formulas import dimension_error

ALLOWED = {n: getattr(sp, n) for n in ("sqrt", "exp", "log", "sin", "cos", "tan", "asin", "acos", "atan", "Max", "Min", "Abs", "pi")}
SAFE = re.compile(r"^[\w\s+\-*/().,<>=]*$")


class SpecError(ValueError):
    pass


NO_UNIT = {"dimensionless", "none", "-", "unitless", "no unit", "ratio", "turns", "turn", "count", "1", "null"}


def tidy(spec: dict) -> dict:
    """Repairs harmless formatting slips in a proposed model: unit words, 'math.' prefixes, equation order, constants listed as equations.
    Meaning is never changed; the unit check still decides."""
    s = {**spec, "parameters": list(spec.get("parameters") or []), "variables": list(spec.get("variables") or []), "constraints": list(spec.get("constraints") or []), "equations": []}
    seen = {}
    for q in spec.get("equations") or []:
        e = re.sub(r"\b(?:[Mm]ath|np|numpy|sp)\.", "", str(q["expr"])).replace("^", "**").replace("·", "*").replace("π", "pi")
        e = re.sub(rf"^\s*{re.escape(q['name'])}\s*=\s*", "", e)
        e = re.sub(r"\bPI\b", "pi", e)
        if q["name"] in seen: continue
        seen[q["name"]] = e
        if re.fullmatch(r"\s*[\d.eE+-]+\s*", e):
            if all(p["name"] != q["name"] for p in s["parameters"]): s["parameters"].append(dict(name=q["name"], unit=q.get("unit", ""), value=float(e)))
        else: s["equations"].append(dict(q, expr=e))
    s["parameters"] = [p for p in s["parameters"] if p["name"] not in {q["name"] for q in s["equations"]} | {v["name"] for v in s["variables"]}]
    for g in ("parameters", "variables", "equations", "constraints"):
        s[g] = [dict(i, unit="" if str(i.get("unit") or "").strip().lower() in NO_UNIT | {""} else i["unit"]) if "unit" in i else i for i in s[g]]
    have, todo, out = {i["name"] for i in s["parameters"] + s["variables"]}, list(s["equations"]), []
    while todo:                                                          # put each equation after the ones it uses
        k = next((q for q in todo if all(w in ALLOWED or w in have for w in re.findall(r"[A-Za-z_]\w*", q["expr"]))), todo[0])
        todo.remove(k); out.append(k); have.add(k["name"])
    s["equations"] = out
    return s


def build(spec: dict) -> DesignModel:
    units, syms = {}, {}
    try:
        for it in spec["parameters"] + spec["variables"] + spec["equations"]:
            if not re.fullmatch(r"[A-Za-z]\w{0,30}", it["name"]) or it["name"] in units or it["name"] in ALLOWED:
                raise SpecError(f"bad or repeated name: {it['name']}")
            dim(it.get("unit", ""))
            units[it["name"]] = it.get("unit", "")
    except SpecError:
        raise
    except Exception as e:                                             # noqa: BLE001
        raise SpecError(f"specification is incomplete or uses an unknown unit: {e}") from e
    syms = {n: sp.Symbol(n, positive=True) for n in units}
    exprs, seen = [], {i["name"] for i in spec["parameters"] + spec["variables"]}
    for q in spec["equations"]:
        if not SAFE.match(q["expr"]) or "__" in q["expr"]:
            raise SpecError(f"expression contains characters that are not allowed: {q['expr']}")
        for w in re.findall(r"[A-Za-z_]\w*", q["expr"]):
            if w not in ALLOWED and w not in seen:
                raise SpecError(f"{q['name']} uses '{w}' before it is defined")
        e = sp.sympify(q["expr"], locals={**ALLOWED, **syms})
        err = dimension_error(f"{q['name']} = {q['expr']}", units) if not e.has(sp.Max, sp.Min, sp.Abs) else None
        if err:
            raise SpecError(err)
        seen.add(q["name"])
        exprs.append((q["name"], e))
    fns = [(n, sorted(e.free_symbols, key=str), e) for n, e in exprs]
    lam = [(n, [str(s) for s in ss], sp.lambdify(ss, e, "math")) for n, ss, e in fns]
    hp = [(n, [str(s) for s in ss], sp.lambdify(ss, e, "mpmath")) for n, ss, e in fns]

    def run(table, p, x, conv):
        v = {k: conv(a) for k, a in {**p, **x}.items() if not isinstance(a, str)}
        for n, args, f in table:
            try:
                v[n] = f(*[v[a] for a in args])
            except (ValueError, ZeroDivisionError, OverflowError):
                v[n] = float("nan")
        return {n: float(v[n]) if not isinstance(v[n], complex) else float("nan") for n, _, _ in table}

    def second(p, x):
        import mpmath as mp
        with mp.workdps(40):
            return run(hp, p, x, lambda a: mp.mpf(repr(float(a))))
    limits = []
    for c in spec.get("constraints", []):
        if c["out"] not in units or c["op"] not in ("<=", ">="):
            raise SpecError(f"constraint on unknown quantity: {c}")
        if dim(c.get("unit", units[c["out"]])) != dim(units[c["out"]]):
            raise SpecError(f"constraint unit does not match {c['out']}")
        v = to_si(c["value"], c.get("unit", units[c["out"]]))
        from forge.core.units import from_si
        limits.append(dict(out=c["out"], op=c["op"], value=from_si(v, units[c["out"]]), source=c.get("source", "stated in the declared model")))
    if spec["objective"] not in units:
        raise SpecError("objective is not a defined quantity")
    nice = lambda n: [n.replace("_", " ")]
    return DesignModel(
        spec.get("name", "declared"), spec.get("title", "Declared model"), "declared", {},
        [Param(i["name"], i.get("unit", ""), i.get("aliases", nice(i["name"])), i.get("value"), worse=i.get("worse"), desc=i.get("desc", i["name"]), optional="value" in i, positive=False) for i in spec["parameters"]],
        [Var(i["name"], i.get("unit", ""), i.get("aliases", nice(i["name"])), to_si(i["lo"], i.get("unit", "")), to_si(i["hi"], i.get("unit", "")), to_si(i["step"], i.get("unit", "")), desc=i.get("desc", i["name"])) for i in spec["variables"]],
        [Out(i["name"], i.get("unit", ""), i.get("aliases", nice(i["name"]))) for i in spec["equations"]], limits, spec["objective"],
        lambda p, x: run(lam, p, x, float), second, ("declared equations, double precision", "the same equations, 40-digit arithmetic"),
        tol={"*": 1e-6}, formulas=[f"{q['name']} = {q['expr']}" for q in spec["equations"]],
        limitations=["The equations were supplied with the task or proposed by a language model. FORGE checked their units and arithmetic, not whether they are the right physics."])
