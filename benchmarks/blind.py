"""Scores the reader and router on briefs whose expected inputs were written by hand. usage: python -m benchmarks.blind blind_a [pack.json]"""
import importlib, json, sys
from pathlib import Path


def score(cases, pack, verbose=True):
    from forge.knowledge.constraints import compile_tests
    from forge.knowledge.understand import NEEDS_ANY, read, resolve, route
    from forge.orchestrator import Forge, load_config
    from forge.solvers import formulas
    from forge.solvers.registry import MODELS
    F = Forge(load_config(), quiet=True); F.pack = pack
    F.log = lambda *a, **k: None; F._graph_chain = lambda k: None
    ok, rows = 0, []
    for i, (text, want, exp, lim) in enumerate(cases):
        docs, bad = [("brief.md", text)], []
        if want.startswith("chain:"):
            w = formulas.targets(docs)
            k = F._chain(dict(id="P1", title=None, docs=docs, links={}), w) if w else {"kind": "none"}
            v = next((r["value"] for r in k.get("results", []) if r["target"] == want[6:]), None)
            if v is None or abs(v - exp) > 2e-3 * abs(exp): bad.append(f"{want[6:]}: got {v}, expected {exp}; asked {w and w[0][0]}; needs {k.get('needs')}")
        else:
            r = route(MODELS, docs, pack)
            if not r or r[0][1] != want: bad.append(f"model: got {r[:2]}, expected {want}")
            m = MODELS[want]
            u = resolve(m, docs, read(m, docs, pack))
            for n, v in exp.items():
                g = u["params"].get(n)
                if g is None or (g != v if isinstance(v, str) else abs(g - v) > 2e-3 * max(abs(v), 1e-9)): bad.append(f"{n}: got {g}, expected {v}")
            T = [t for t in compile_tests(m, dict(u, params={**u['params']})) if t.kind == "user"] if not u["missing"] else []
            for o, op, v in lim:
                if not any(t.out == o and t.op == op and abs(t.limit(u["params"]) - v) < 2e-3 * abs(v) for t in T): bad.append(f"limit {o} {op} {v} not found")
            extra = [t.text(u["params"]) for t in T if not any(t.out == o and t.op == op and abs(t.limit(u["params"]) - v) < 2e-3 * abs(v) for o, op, v in lim)]
            if extra: bad.append(f"invented limits: {extra}")
            opt = {p.name for p in m.params if p.optional}
            stray = [n for n in u["sources"] if n in opt and n not in exp]
            if stray: bad.append(f"stray inputs: {[(n, u['params'][n]) for n in stray]}")
        silent = bool(bad) and not (not want.startswith('chain:') and (u['unused'] or u['unbound'] or any(a.get('inferred') for a in u['assumptions']))) and not want.startswith("chain:") and bool(r) and not u["missing"] and not (NEEDS_ANY.get(want) and not any(q in u["sources"] for q in NEEDS_ANY[want]))
        ok += not bad; rows.append(dict(case=i, want=want, ok=not bad, silent=silent, problems=bad))
        if verbose and bad: print(f"#{i} {want}: " + " | ".join(bad))
    return ok, len(cases), rows


if __name__ == "__main__":
    mod = importlib.import_module(f"benchmarks.{sys.argv[1]}")
    pk = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else "packs/active.json").read_text())
    ok, n, rows = score(mod.B, pk)
    print(f"{sys.argv[1]}: {ok}/{n} briefs read fully correctly; {sum(r['silent'] for r in rows)} wrong with no warning from FORGE")
