"""Search for competing designs. Every design is a point on a lattice of buildable sizes."""
from __future__ import annotations
import itertools, random
import numpy as np
from scipy.optimize import differential_evolution
from forge.core.types import DesignModel
from forge.knowledge.constraints import Test


class Evaluator:
    """Caches results and answers one question: how much margin does design x have in the worst scenario?"""

    def __init__(self, model: DesignModel, tests: list[Test], params: dict, scenarios: list[dict], bias: dict | None = None):
        self.m, self.tests, self.p, self.sc, self.bias = model, tests, params, scenarios, bias or {}
        self.cache, self.calls = {}, 0

    def key(self, x): return tuple(round(x[v.name], 9) for v in self.m.vars)

    def run(self, p, x):
        self.calls += 1
        try:
            r = self.m.evaluate(p, x)
        except (ValueError, ZeroDivisionError, OverflowError, np.linalg.LinAlgError):
            r = {o.name: float("nan") for o in self.m.outs}
        return {**x, **r}

    def __call__(self, x):
        k = self.key(x)
        if k not in self.cache:
            nominal = self.run(self.p, x)
            worst = min((t.margin(self.p, nominal) - self.bias.get(t.out, 0) for t in self.tests), default=0.0)
            for s in self.sc:
                if worst < -.5:
                    break
                q = {**self.p, **s}
                r = self.run(q, x)
                worst = min([worst] + [t.margin(q, r) - self.bias.get(t.out, 0) for t in self.tests])
            obj = nominal[self.m.objective]
            self.cache[k] = (float(obj) if obj == obj else float("inf"), float(worst), dict(x))
        return self.cache[k]


def axes(model: DesignModel, fixed: dict) -> list[list[float]]:
    out = []
    for v in model.vars:
        if v.name in fixed:
            out.append(fixed[v.name].get("values") or [fixed[v.name]["value"]])
        elif v.choices:
            out.append([float(i) for i in range(len(v.choices))])
        else:
            out.append([v.lo + i * v.step for i in range(v.size)])
    return out


def search(ev: Evaluator, fixed: dict, cfg: dict, seed=0, deadline=None) -> dict:
    """Runs a portfolio: full enumeration when the space is small, otherwise evolution plus pattern search."""
    model, ax = ev.m, axes(ev.m, fixed)
    names = [v.name for v in model.vars]
    size = int(np.prod([len(a) for a in ax]))
    mk = lambda idx: {n: a[int(i)] for n, a, i in zip(names, ax, idx)}
    score = lambda x: (lambda o, m, _: o if m >= 0 else 1e12 * (1 - m))(*ev(x))
    used = []
    if size <= cfg.get("enumerate_limit", 4000):
        for idx in itertools.product(*[range(len(a)) for a in ax]):
            ev(mk(idx))
            if deadline and ev.calls % 256 == 0 and deadline() <= 0:
                break
        used.append("full enumeration")
    else:
        def f(z): return score(mk(np.clip(np.floor(z), 0, [len(a) - 1 for a in ax])))
        differential_evolution(f, [(0, len(a) - 1e-9) for a in ax], popsize=cfg.get("popsize", 10), maxiter=cfg.get("maxiter", 40), seed=seed, tol=1e-9, polish=False,
                               callback=lambda *a, **k: bool(deadline and deadline() <= 0))
        used.append("differential evolution")
        rng = random.Random(seed)
        starts = [min(ev.cache.values(), key=lambda c: (c[1] < 0, c[0] if c[1] >= 0 else -c[1]))[2]]
        starts += [mk([rng.randrange(len(a)) for a in ax]) for _ in range(cfg.get("restarts", 2))]
        for x in starts:                                                 # pattern search on the lattice, step sizes halving to 1
            idx = [min(range(len(a)), key=lambda i: abs(a[i] - x[n])) for n, a in zip(names, ax)]
            step = max(max(len(a) for a in ax) // 8, 1)
            best = score(mk(idx))
            while True:
                moved = False
                moves = [[(k, s)] for k in range(len(ax)) for s in (step, -step)] + [[(k, s), (j, r)] for k in range(len(ax)) for j in range(k) for s in (step, -step) for r in (step, -step)]
                for mv in moves:
                    j = list(idx)
                    for k, s in mv:
                        j[k] = min(max(j[k] + s, 0), len(ax[k]) - 1)
                    sc = score(mk(j))
                    if sc < best - 1e-12 * abs(best):
                        idx, best, moved = j, sc, True
                if not moved:
                    if step == 1: break
                    step = max(step // 2, 1)
                if deadline and deadline() <= 0: break
        used.append("pattern search")
    pts = list(ev.cache.values())
    ok = sorted((c for c in pts if c[1] >= 0), key=lambda c: (c[0], -c[1]))
    cands = []
    for tag, need in (("lightest", 0.0), ("balanced", .10), ("robust", .25)):
        c = next((c for c in ok if c[1] >= need), None)
        if c and all(ev.key(c[2]) != ev.key(d["x"]) for d in cands):
            cands.append(dict(tag=tag, x=c[2], objective=c[0], margin=c[1]))
    near = max(pts, key=lambda c: c[1])
    return dict(candidates=cands, best_infeasible=dict(x=near[2], margin=near[1], objective=near[0]) if not ok else None, evaluated=len(pts), space=size, methods=used)
