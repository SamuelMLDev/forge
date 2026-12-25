"""Engineering courtroom. Each challenger attacks a design with something that can be executed. A challenge counts only
if re-running it shows a broken requirement; opinions are not evidence."""
from __future__ import annotations
import itertools, math, random
from forge.core.types import DesignModel
from forge.core.units import fmt
from forge.knowledge.constraints import Test


def _worst(model, tests, p, x, fn):
    r = {**x, **fn(p, x)}
    return min(((t.margin(p, r), t.id) for t in tests if t.out in r), default=(9.0, "-"))


def input_challenger(model, tests, params, ranges, x, seed=0):
    """Tries every corner of uncertain or disputed inputs, then random points in between."""
    names = list(ranges)
    if not names:
        return []
    pts = [dict(zip(names, c)) for c in itertools.product(*[ranges[n] for n in names])] if len(names) <= 7 else []
    rng = random.Random(seed)
    pts += [{n: rng.uniform(*ranges[n]) for n in names} for _ in range(40)]
    bad = []
    for s in pts:
        m, tid = _worst(model, tests, {**params, **s}, x, model.evaluate)
        if m < -1e-9:
            bad.append((m, tid, s))
    bad.sort(key=lambda b: b[0])
    return [dict(by="input challenger", claim=f"'{next(c.label for c in tests if c.id == t)}' fails when " + ", ".join(f"{model.param(k).desc} is {fmt(v, model.param(k).unit)}" for k, v in s.items()), evidence=dict(margin=m, test=t, scenario=s), upheld=True) for m, t, s in bad[:2]]


def method_challenger(model, tests, params, x, scenarios=()):
    """Re-solves with the second method, in the nominal case and in every scenario found so far."""
    out = []
    for s in [{}, *scenarios]:
        p = {**params, **s}
        a, b = {**x, **model.evaluate(p, x)}, {**x, **model.independent(p, x)}
        for t in tests:
            if t.out not in b:
                continue
            tol = model.tol.get(t.out, model.tol.get("*", .01))
            scale = max(abs(a[t.out]), abs(t.limit(p)), 1e-12)
            gap = abs(a[t.out] - b[t.out]) / scale
            if not gap <= tol:
                out.append(dict(by="method challenger", claim=f"the two methods disagree on {t.out} by {gap:.2%}", evidence=dict(kind="disagreement", test=t.id, out=t.out, first=a[t.out], second=b[t.out], tolerance=tol), upheld=True))
            elif t.margin(p, b) < -1e-9 <= t.margin(p, a):
                out.append(dict(by="method challenger", claim=f"'{t.label}' passes with the first method but fails with the second", evidence=dict(kind="bias", test=t.id, out=t.out, bias=gap * 1.05 + 1e-9), upheld=True))
    return out[:4]


def numerics_challenger(model, params, x, seed=0):
    """Stochastic rounding test: jitter every input in its 12th digit and see how many digits of the answer survive."""
    rng = random.Random(seed)
    base = model.evaluate(params, x)
    whole = {q.name for q in model.params if q.count}
    worst, where = 16.0, "-"
    for _ in range(6):
        q = {k: v * (1 + rng.uniform(-1e-12, 1e-12)) if isinstance(v, float) and k not in whole else v for k, v in params.items()}
        r = model.evaluate(q, x)
        for o in base:
            if base[o] and math.isfinite(base[o]):
                e = abs(r[o] - base[o]) / abs(base[o])
                d = 16.0 if e == 0 else min(16.0, 15.95 - max(math.log10(e / 1e-12), 0))
                if d < worst: worst, where = d, o
    digits = round(worst, 1)
    if digits < 6:
        return [dict(by="numerics challenger", claim=f"only about {digits} digits of {where} can be trusted", evidence=dict(kind="precision", digits=digits), upheld=True)], digits
    return [], digits


def economy_challenger(ev, x, fixed, seed=0, tries=150):
    """Claims the design is wasteful, and must produce a cheaper one that passes."""
    from forge.engine.explore import axes
    ax = axes(ev.m, fixed)
    rng, names = random.Random(seed), [v.name for v in ev.m.vars]
    obj = ev(x)[0]
    best = None
    for _ in range(tries):
        y = dict(x)
        for n, a in zip(names, ax):
            i = min(range(len(a)), key=lambda i: abs(a[i] - y[n]))
            if len(a) > 1 and rng.random() < .75:
                y[n] = a[min(max(i + rng.choice([-3, -2, -1, 1, 2, 3]), 0), len(a) - 1)]
        c = ev(y)
        if c[1] >= 0 and c[0] < obj * (1 - 1e-9) and (best is None or c[0] < best[0]):
            best = c
    if best:
        return [dict(by="economy challenger", claim=f"a passing design with {1 - best[0]/obj:.1%} lower {ev.m.objective} exists", evidence=dict(kind="cheaper", x=best[2], objective=best[0]), upheld=True)]
    return []


LOADS = {"dead", "live", "w", "P", "Pn", "N", "M", "MEd", "VEd", "F", "T", "p", "q", "Q", "I"}


def overload_test(model: DesignModel, tests: list[Test], params: dict, x: dict) -> dict:
    """Extreme-condition test: scale all loads together until something breaks. Gives reserve and the failure mode."""
    keys = [p.name for p in model.params if p.name in LOADS and isinstance(params.get(p.name), float) and params[p.name] > 0]
    if model.name == "cable" and "P" in keys: keys = ["P"]
    if not keys:
        return {}
    def margin(k): return _worst(model, tests, {**params, **{n: params[n] * k for n in keys}}, x, model.evaluate)
    if margin(1.0)[0] < 0:
        return dict(factor=None, mode=margin(1.0)[1], loads=keys)
    lo, hi = 1.0, 2.0
    while margin(hi)[0] >= 0 and hi < 64: lo, hi = hi, hi * 2
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if margin(mid)[0] >= 0 else (lo, mid)
    return dict(factor=round(lo, 3), mode=margin(hi)[1], loads=keys)
