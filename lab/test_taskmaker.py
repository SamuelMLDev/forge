"""An independent local search that only sees the scorer must never beat the stated optimum, and should reach it."""
import itertools, json, random, re, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent)); from taskmaker import FAMILIES, make


def space(f, k):
    """Choices per variable and a function that builds the design, read from the public files only."""
    rows = lambda name: [l.split(",") for l in k["files"][name].splitlines() if l and l[0] != "#"][1:]
    if f == "civil":
        n = len(rows("flows_final.csv")); D = [int(r[0]) for r in rows("pipes.csv")]; S = [.002, .003, .004, .005, .006, .008, .010]; c = list(itertools.product(D, S))
        return [c] * n, lambda x: dict(reaches={f"R{i+1}": dict(diameter_mm=a, slope=b) for i, (a, b) in enumerate(x)}, total_cost=1)
    if f == "electrical":
        n = len(rows("motor_list_rev2.csv")); c = [(int(r[0]), m) for r in rows("cables.csv") for m in (1, 2, 3)]; g = lambda y: dict(size_mm2=y[0], parallel=y[1])
        return [c] * (n + 1), lambda x: dict(feeder=g(x[0]), branches={f"M{i+1}": g(y) for i, y in enumerate(x[1:])}, total_cost=1)
    n = len(rows("loads_issue_3.csv")); D = [int(r[0]) for r in rows("pipes.csv")]
    return [D] * (2 * n), lambda x: dict(main={f"S{i+1}": y for i, y in enumerate(x[:n])}, branches={f"U{i+1}": y for i, y in enumerate(x[n:])}, life_cycle_cost=1)


@pytest.mark.parametrize("f,seed", [(f, s) for f in FAMILIES if f != "structural" for s in (1, 2, 3)])
def test_search_never_beats_the_optimum(f, seed):
    k = make(f, seed); sp, build = space(f, k); r = random.Random(seed); best = 1e18
    def val(x):
        s = k["score"](build(x)); broken = [n for n, ok in s["rules"].items() if not ok and n != "total"]; return s["objective"] * (1 + 3 * len(broken)), not broken
    for start in range(60):
        x = [r.choice(o) for o in sp] if start % 2 else [sp[-1][start // 2 % len(sp[-1])]] * len(sp); v, ok = val(x)
        for sweep in range(12):
            moved = False
            for idx in [[i] for i in range(len(sp))] + ([list(p) for p in itertools.combinations(range(len(sp)), 2)][:12] if sweep > 1 else []):
                for c in (itertools.product(*[sp[i] for i in idx]) if len(idx) == 1 else (tuple(r.choice(sp[i]) for i in idx) for _ in range(150))):
                    y = list(x)
                    for i, a in zip(idx, c): y[i] = a
                    w, o = val(y)
                    if w < v - 1e-9: x, v, ok, moved = y, w, o, True
            if not moved: break
        if ok: best = min(best, v)
        t = k["score"](build(x))
        if ok: assert t["objective"] >= t["optimum"] - 1e-6
    opt, naive = t["optimum"], t["naive"]
    assert best <= opt * 1.08, (best, opt); assert naive > opt
    d = build(x); print(f, seed, "gap of blind search", round(best / opt - 1, 4), "naive gap", round(naive / opt - 1, 3))


@pytest.mark.parametrize("seed", range(1, 7))
def test_structural_optimum_through_the_scorer(seed):
    """At most three sections makes blind search weak, so rebuild the optimum from the scorer's own verdict on one beam at a time."""
    k = make("structural", seed); rows = lambda n: [l.split(",") for l in k["files"][n].splitlines() if l and l[0] != "#"][1:]
    span = {r[0]: float(r[1]) / 1000 for r in rows("loads_rev_B.csv")}; mass = {r[0]: float(r[2]) for r in rows("sections.csv")}
    passes = lambda x: all(ok for n, ok in k["score"](dict(beams=x, total_mass_kg=1))["rules"].items() if n != "total")
    base = next(s for s in sorted(mass, key=mass.get) if passes({b: s for b in span}))
    fit = {b: [s for s in mass if passes({**{c: base for c in span}, b: s})] for b in span}
    best = min(sum(min((mass[s] for s in t if s in fit[b]), default=1e9) * span[b] for b in span) for t in itertools.combinations(mass, 3))
    assert best == pytest.approx(k["score"](dict(beams={b: base for b in span}, total_mass_kg=1))["optimum"])
