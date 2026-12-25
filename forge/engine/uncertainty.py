"""Which inputs matter, and how often would the design still pass if reality differs from the stated numbers?"""
from __future__ import annotations
import math, random
from forge.engine.court import LOADS


def study(model, tests, params, ranges, x, n=400, seed=1) -> dict:
    whole = {q.name for q in model.params if q.count}
    nums = {k: v for k, v in params.items() if isinstance(v, float) and v and k not in whole}
    def worst(p):
        try:
            r = {**x, **model.evaluate(p, x)}
        except (ValueError, ZeroDivisionError, OverflowError):
            return -9.0
        return min((t.margin(p, r) for t in tests), default=9.0)
    base = worst(params)
    sens = {}
    for k, v in nums.items():
        d = (worst({**params, k: v * 1.01}) - worst({**params, k: v * .99})) / .02
        if abs(d) > 1e-6: sens[k] = round(d, 4)
    rng, ok = random.Random(seed), 0
    n = n if model.name != "truss" else 100
    for _ in range(n):                                                   # illustrative scatter: loads 10 %, other data 3 %, one standard deviation
        q = dict(params)
        for k, v in nums.items():
            q[k] = rng.uniform(*ranges[k]) if k in ranges else v * max(1 + rng.gauss(0, .10 if k in LOADS else .03), .05)
        ok += worst(q) >= 0
    ph = ok / n
    half = 1.96 * math.sqrt(max(ph * (1 - ph), 1 / n) / n)
    return dict(worst_margin=round(base, 5), sensitivity=dict(sorted(sens.items(), key=lambda kv: -abs(kv[1]))), pass_rate=round(ph, 3), pass_rate_95=[round(max(ph - half, 0), 3), round(min(ph + half, 1), 3)], samples=n,
                note="Scatter is illustrative (loads 10 %, other inputs 3 % standard deviation; assumed inputs over their stated range), not measured data.")
