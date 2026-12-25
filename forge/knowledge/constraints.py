"""Constraint compiler: requirement records become executable tests; Z3 looks for sets that can never be met together."""
from __future__ import annotations
from dataclasses import dataclass
from forge.core.types import DesignModel
from forge.core.units import dim, fmt, to_si


@dataclass
class Test:
    id: str
    out: str
    op: str
    value: float | None
    ref: str | None
    factor: float | None
    unit: str
    source: str
    kind: str
    label: str = ""

    def limit(self, p: dict) -> float:
        return p[self.ref] * self.factor if self.ref else self.value

    def margin(self, p: dict, r: dict) -> float:
        """Positive passes. Scaled by the limit so different units can be compared."""
        lim, v = self.limit(p), r[self.out]
        if v != v:
            return -9.0
        g = (lim - v) if self.op == "<=" else (v - lim)
        return max(min(g / max(abs(lim), 1e-12), 9.0), -9.0)

    def text(self, p: dict) -> str:
        return f"{self.label or self.out} {'≤' if self.op == '<=' else '≥'} {fmt(self.limit(p), self.unit)}"


SHORT = {"util_ltb": "Lateral buckling utilisation", "util_minor": "Buckling utilisation, weak axis", "util_major": "Buckling utilisation, strong axis", "util_code": "Code thickness utilisation", "util_strut": "Concrete strut utilisation",
         "util_ampacity": "Current rating utilisation", "util_span_depth": "Span/depth utilisation", "sf": "Safety factor on yield", "sf_yield": "Safety factor on yield", "sf_fatigue": "Fatigue safety factor", "sf_sliding": "Safety factor, sliding",
         "sf_overturning": "Safety factor, overturning", "sf_buckling": "Safety factor on buckling", "sf_burst": "Burst safety factor", "bearing": "Bearing pressure", "steel_ratio_min": "Steel area / minimum", "ductility": "Neutral axis depth ratio",
         "eccentricity": "Eccentricity / base width", "uplift": "Eccentricity / width", "web_fits": "Web / chord diameter"}


def label(model: DesignModel, name: str) -> str:
    v = next((v for v in model.vars if v.name == name), None)
    if v: return (v.desc or name).capitalize()
    if name in SHORT: return SHORT[name]
    if name.startswith("util_"): return name[5:].replace("_", " ").capitalize() + " utilisation"
    return name.replace("_", " ").capitalize()


def compile_tests(model: DesignModel, understood: dict) -> list[Test]:
    tests, user = [], set()
    units = {o.name: o.unit for o in model.outs} | {v.name: v.unit for v in model.vars}
    for i, c in enumerate(understood["constraints"]):
        if c["ref"] is None and c["value"] is None:
            continue
        tests.append(Test(f"U{i+1}", c["out"], c["op"], c["value"], c["ref"], c["factor"], units[c["out"]], c["source"], "user"))
        user.add((c["out"], c["op"]))
    for i, c in enumerate(model.limits):
        if c.get("replaceable") and (c["out"], c["op"]) in user:
            continue                                                   # the client's own limit takes the place of a default one
        val = to_si(c["value"], units[c["out"]]) if c.get("value") is not None else None
        tests.append(Test(f"C{i+1}", c["out"], c["op"], val, c.get("ref"), c.get("factor"), units[c["out"]], c["source"], "code"))
    for t in tests:
        t.label = label(model, t.out)
        assert t.ref is None or dim(units[t.out]) == dim(model.param(t.ref).unit), f"unit mismatch in {t.id}"
    return tests


def contradictions(model: DesignModel, tests: list[Test], params: dict, fixed: dict) -> list[list[str]]:
    """Unsat core over the stated limits, variable bounds and fixed sizes. Empty list means no contradiction was found."""
    import z3
    s = z3.Solver()
    s.set("timeout", 5000)
    x = {n: z3.Real(n) for n in [v.name for v in model.vars] + [o.name for o in model.outs]}
    names = {}

    def add(expr, label):
        k = f"k{len(names)}"
        names[k] = label
        s.assert_and_track(expr, k)
    for v in model.vars:
        if v.choices:
            continue
        s.add(x[v.name] >= 0)
        if v.name in fixed and "value" in fixed[v.name]:
            add(x[v.name] == z3.RealVal(repr(fixed[v.name]["value"])), f"fixed: {v.name} = {fixed[v.name]['raw']}")
    for t in tests:
        lim = z3.RealVal(repr(float(t.limit(params))))
        add(x[t.out] <= lim if t.op == "<=" else x[t.out] >= lim, f"{t.id}: {t.text(params)} [{t.source}]")
    if s.check() == z3.unsat:
        return [[names[str(k)] for k in s.unsat_core()]]
    return []
