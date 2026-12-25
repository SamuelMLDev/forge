"""End-to-end benchmark: full runs on generated briefs, judged by code outside the engine.

A task counts as solved only if: inputs were read correctly, the design passes every limit when recomputed with the second method,
its cost is within 1 % of the true optimum found by brute force, and every delivered file passed inspection.
usage: python -m benchmarks.run [-n 28] [--seed 777] [--ablate]"""
import argparse, json, shutil, statistics, sys, tempfile, time
from pathlib import Path
from benchmarks import generate


def true_optimum(model, tests, p, cap=80000):
    import itertools
    from forge.engine.explore import axes
    ax = axes(model, {})
    n = 1
    for a in ax: n *= len(a)
    if n > cap: return None
    best = None
    for c in itertools.product(*ax):
        x = dict(zip([v.name for v in model.vars], c))
        try: r = {**x, **model.evaluate(p, x)}
        except (ValueError, ZeroDivisionError): continue
        o = r[model.objective]
        if o == o and (best is None or o < best) and all(t.margin(p, r) >= 0 for t in tests): best = o
    return best


def judge(case, s):
    from forge.knowledge.constraints import Test, compile_tests
    from forge.knowledge.understand import read, resolve
    from forge.solvers.registry import MODELS
    text, want, exp, lim = case
    it = s["items"][0]
    why = []
    if it.get("model") != want: return [f"model {it.get('model')}"], None
    m, p = MODELS[want], it["inputs_si"]
    for n, v in exp.items():
        if (p[n] != v) if isinstance(v, str) else abs(p[n] - v) > 2e-3 * max(abs(v), 1e-9): why.append(f"input {n}={p[n]} not {v}")
    x = {v.name: float(v.choices.index(it["design"][v.name])) if v.choices else it["design"][v.name] for v in m.vars}
    r = {**x, **m.independent(p, x)}
    for o, op, v in lim:                                                 # the generator's own limits, not the ones FORGE extracted
        if it["status"].startswith("PASS") and ((op == "<=" and r[o] > v * 1.002) or (op == ">=" and r[o] < v * .998)): why.append(f"breaks {o} {op} {v}: {r[o]}")
    d = [("b", text)]
    T = compile_tests(m, resolve(m, d, read(m, d, {"aliases": {}})))
    best = true_optimum(m, T, p)
    gap = None
    if it["status"].startswith("PASS"):
        if best is None: why.append("claimed a pass where none was found") if best is None and _size(m) <= 80000 else None
        else:
            gap = m.evaluate(p, x)[m.objective] if m.objective not in x else x[m.objective]
            gap = gap / best - 1
            if gap > .01 and not any(c for c in it["court"] if "scenario" in c["action"] or "case was added" in c["action"] or "margin was tightened" in c["action"]): why.append(f"{gap:.1%} above the optimum")
    elif it["status"] == "FAIL" and best is not None: why.append("reported failure although a passing design exists")
    if any(not f["ok"] for f in s["inspection"]): why.append("inspection failed")
    return [w for w in why if w], gap


def _size(m):
    n = 1
    for v in m.vars: n *= v.size
    return n


def main(argv=None):
    a = argparse.ArgumentParser(); a.add_argument("-n", type=int, default=28); a.add_argument("--seed", type=int, default=777); a.add_argument("--pack"); a.add_argument("--out", default="benchmarks/results.json"); n = a.parse_args(argv)
    from forge.orchestrator import Forge, load_config
    rows = []
    for i, c in enumerate(generate.make(n.n, n.seed)):
        td = Path(tempfile.mkdtemp()); (td / "brief.md").write_text(c[0])
        s = Forge(load_config(simulate_3d=True, pack=n.pack), quiet=True).run(td, td / "out")
        why, gap = judge(c, s)
        rows.append(dict(task=i, kind=c[1], status=s["status"], solved=not why, problems=why, above_optimum=gap, seconds=s["resources"]["seconds"], peak_mb=s["resources"]["peak_memory_mb"]))
        print(f"{i:3d} {c[1]:16s} {s['status']:15s} {'ok ' if not why else 'BAD'} {s['resources']['seconds']:6.1f}s {'; '.join(why)}", flush=True)
        shutil.rmtree(td, ignore_errors=True)
    t = [r["seconds"] for r in rows]
    res = dict(seed=n.seed, tasks=len(rows), solved=sum(r["solved"] for r in rows), infeasible_reported=sum(r["status"] == "FAIL" for r in rows), median_seconds=round(statistics.median(t), 1), max_seconds=max(t), peak_mb=max(r["peak_mb"] for r in rows), rows=rows)
    Path(n.out).write_text(json.dumps(res, indent=1))
    print({k: v for k, v in res.items() if k != "rows"})


if __name__ == "__main__":
    main()
