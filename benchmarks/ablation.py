"""What do the courtroom and repair loop add? Same tasks, same search, with and without challenges, judged by dense sampling with the second method.
usage: python -m benchmarks.ablation"""
import json, random
from pathlib import Path

TASKS = ["Design a gravity retaining wall with a height of {h} m. Allowable bearing pressure 200 kPa.", "Design a trapezoidal channel to carry {q} m3/s on a bed slope of 0.001. Velocity must not exceed 1.8 m/s. Froude number at most 0.55.",
         "Choose the insulation thickness for a pipe with an outside diameter of {d} mm. Pipe temperature 180 °C. Heat loss must not exceed 60 W/m.", "Design a cantilever plate bracket in S275, length {l} mm, tip load 800 N ± 20%. Safety factor at least 2. Stress concentration factor 1.1 to 1.5.",
         "Size a rotating shaft transmitting {p} kW at 900 rpm with a bending moment of 120 N·m. Material: AISI 1045 steel. Fatigue safety factor at least 1.5."]


def main():
    from forge.engine.court import input_challenger
    from forge.engine.explore import Evaluator, search
    from forge.knowledge.constraints import compile_tests
    from forge.knowledge.understand import read, resolve, route
    from forge.solvers.registry import MODELS
    pack, rng, rows = json.loads(Path("packs/active.json").read_text()), random.Random(11), []
    for i in range(40):
        t = TASKS[i % 5].format(h=rng.choice([2, 2.5, 3, 3.5, 4]), q=rng.randint(2, 12), d=rng.choice([60, 89, 114, 168]), l=rng.randrange(150, 400, 10), p=rng.randint(5, 40))
        d = [("b", t)]
        m = MODELS[route(MODELS, d, pack)[0][1]]
        u = resolve(m, d, read(m, d, pack)); T = compile_tests(m, u)
        out = {}
        for mode in ("without", "with"):
            sc = []
            for _ in range(8):
                r = search(Evaluator(m, T, u["params"], sc), u["fixed"], pack["search"])["candidates"]
                if not r: break
                ch = input_challenger(m, T, u["params"], u["ranges"], r[0]["x"]) if mode == "with" else []
                if not ch: break
                sc += [c["evidence"]["scenario"] for c in ch]
            if not r: out[mode] = None; continue
            x, bad = r[0]["x"], 0
            for _ in range(300):
                p = {**u["params"], **{k: rng.uniform(*v) for k, v in u["ranges"].items()}}
                res = {**x, **m.independent(p, x)}
                bad += any(c.margin(p, res) < -5e-3 for c in T if c.out in res)
            out[mode] = dict(broken=bad / 300, cost=r[0]["objective"])
        rows.append(dict(model=m.name, **out))
    ok = [r for r in rows if r["with"] and r["without"]]
    s = dict(tasks=len(rows), compared=len(ok), no_design_survives=sum(r["with"] is None for r in rows), broken_without=round(sum(r["without"]["broken"] for r in ok) / len(ok), 3), broken_with=round(sum(r["with"]["broken"] for r in ok) / len(ok), 4), extra_cost=round(sum(r["with"]["cost"] / r["without"]["cost"] for r in ok) / len(ok) - 1, 3))
    Path("benchmarks/ablation.json").write_text(json.dumps(dict(s, rows=rows), indent=1)); print(s)


if __name__ == "__main__": main()
