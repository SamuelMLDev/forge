"""FORGE Evolution: development-time self-improvement. Never runs during a task and never sees evaluation data.

1. Runs the current pack on training briefs and collects failures.
2. Learns wording: for each value the reader missed, the words next to it become candidate names for that input.
3. Tunes the search: looks for settings that need fewer evaluations without losing design quality.
4. Keeps a change only if training improves and nothing on the validation set gets worse. Every pack is versioned and can be restored.
usage: python -m evolution.evolve [--rounds 3]"""
import argparse, json, os, random, re, sys, time
from pathlib import Path
from benchmarks import blind, blind_a, blind_b, blind_c, blind_d, generate
from forge.core.units import dim
from forge.knowledge.understand import alias_hits, quantities, slots

ROOT = Path(__file__).resolve().parents[1]
STOP = set("a an the of is are be to in at for with and or on by it its this that must shall should not from than as will has have which all each out up under over no more less".split())


def trim(words):
    """Drops filler words from both ends: 'and holds a' becomes 'holds'."""
    w = [x.lower() for x in words]
    while w and w[0] in STOP: w.pop(0)
    while w and w[-1] in STOP: w.pop()
    return " ".join(w)


def taken(word, model, pack):
    """A word that already names something in this vocabulary may not be given a second meaning. Without this rule Evolution
    once taught itself that 'resistance' means length, because that fixed one training brief."""
    return any(b - a >= len(word) - 1 for _, _, al in slots(model, pack) for a, b, _ in alias_hits(word, al))


def candidates(case, model, pack):
    """Words touching a missed value, offered as new names for the slot that should have received it."""
    from forge.knowledge.understand import read, resolve
    text, want, exp, lim = case
    docs = [("t", text)]
    u = resolve(model, docs, read(model, docs, pack))
    items = {i.name: i for _, i, _ in slots(model, pack)}
    known = {a.lower() for _, _, al in slots(model, pack) for a in al}
    for n, v in exp.items():
        if isinstance(v, str) or n not in items: continue
        g = u["params"].get(n)
        if g is not None and n in u["sources"] and abs(g - v) <= 2e-3 * abs(v): continue
        for s in re.split(r"(?<=[.;])\s+", text):
            for q in quantities(s):
                if q.dim == dim(items[n].unit) and abs(q.value - v) <= 2e-3 * abs(v):
                    left, right = re.findall(r"[A-Za-z']+", re.split(r"[,.;]", s[:q.start])[-1])[-3:], re.findall(r"[A-Za-z']+", re.split(r"[,.;]", s[q.end:])[0])[:3]
                    for side, grams in enumerate(([left[i:] for i in range(len(left))], [right[:i] for i in range(1, len(right) + 1)])):
                        for w in grams:
                            c = trim(w)
                            if len(c) > 3 and c not in known and not taken(c, model, pack): yield f"{want}.{n}", c, side


def concept_candidates(case, pack):
    from forge.solvers import formulas
    from forge.knowledge.understand import match_sentence
    text = case[0]
    cm = formulas.concept_model()
    for s in re.split(r"(?<=[.;?])\s+", text):
        found = {q.start for q, *_ in match_sentence(s, cm, pack, shared=True)[0]}
        for q in quantities(s):
            if q.start in found or q.unitless: continue
            left = re.findall(r"[A-Za-z']+", re.split(r"[,.;]", s[:q.start])[-1])[-2:]
            for w in [left[i:] for i in range(len(left))]:
                c = trim(w)
                if len(c) > 3 and not taken(c, cm, pack):
                    for k, (unit, al) in formulas.C.items():
                        if dim(unit) == q.dim: yield f"formulas.{k}", c, 0


def add(pack, slot, alias):
    p = json.loads(json.dumps(pack)); p["aliases"].setdefault(slot, []).append(alias); return p


def search_quality(cfg, seed=0):
    """Returns (worst relative excess over the true optimum, evaluations) on design spaces too large for enumeration."""
    from forge.engine.explore import Evaluator, search
    from forge.knowledge.constraints import compile_tests
    from forge.knowledge.understand import read, resolve
    from forge.solvers.registry import MODELS
    worst, calls = 0.0, 0
    for text, w, _, _ in [c for c in generate.make(56, 900 + seed) if c[1] in ("bracket", "footing", "timber_beam", "rc_beam", "retaining_wall")]:
        m, d = MODELS[w], [("t", text)]
        u = resolve(m, d, read(m, d, {"aliases": {}}))
        T = compile_tests(m, u)
        key = text
        if key not in _BEST: _BEST[key] = search(Evaluator(m, T, u["params"], []), {}, dict(enumerate_limit=10**6))["candidates"]
        if not _BEST[key]: continue
        ev = Evaluator(m, T, u["params"], [])
        r = search(ev, {}, dict(cfg, enumerate_limit=0), seed)["candidates"]
        worst = max(worst, (r[0]["objective"] / _BEST[key][0]["objective"] - 1) if r else 1.0); calls += len(ev.cache)
    return worst, calls


_BEST = {}


def main(argv=None):
    a = argparse.ArgumentParser(); a.add_argument("--rounds", type=int, default=3); n = a.parse_args(argv)
    if os.environ.get("FORGE_EVAL"): sys.exit("Evolution is disabled during evaluation.")
    from forge.solvers.registry import MODELS
    t0 = time.time()
    active = ROOT / "packs/active.json"
    pack = json.loads(active.read_text())
    train, val = blind_a.B + blind_b.B + blind_c.B + blind_d.B + generate.make(28, 101), generate.make(70, 202)
    S = lambda p, d: blind.score(d, p, verbose=False)
    rows0 = S(pack, train); v0 = S(pack, val)
    hist = dict(start=dict(train=f"{rows0[0]}/{rows0[1]}", validation=f"{v0[0]}/{v0[1]}"), kept=[], rejected=0)
    print("start:", hist["start"])
    best_t, best_v = rows0, v0
    nprob = lambda r: sum(len(x["problems"]) for x in r[2])
    for rnd in range(n.rounds):
        changed = False
        for row in [x for x in best_t[2] if not x["ok"]]:
            case = train[row["case"]]
            base = blind.score([case], pack, False)[2][0]
            gen = concept_candidates(case, pack) if case[1].startswith("chain:") else candidates(case, MODELS[case[1]], pack)
            trials = []
            for slot, al, side in dict.fromkeys(gen):
                q = add(pack, slot, al)
                one = blind.score([case], q, False)[2][0]
                if one["ok"] or len(one["problems"]) < len(base["problems"]): trials.append((not one["ok"], len(one["problems"]), side, len(al.split()), slot, al, q))
                else: hist["rejected"] += 1
            for *_, slot, al, q in sorted(trials, key=lambda t: t[:6])[:6]:
                t, v = S(q, train), S(q, val)
                if (t[0], -nprob(t)) > (best_t[0], -nprob(best_t)) and v[0] >= best_v[0] and nprob(v) <= nprob(best_v):
                    pack, best_t, best_v, changed = q, t, v, True
                    hist["kept"].append(dict(change=f"'{al}' now means {slot}", train=f"{t[0]}/{t[1]}", validation=f"{v[0]}/{v[1]}")); print("kept:", hist["kept"][-1])
                    break
                hist["rejected"] += 1
        if not changed: break
    cur = pack["search"]; q0 = search_quality(cur); hist["search_start"] = dict(worst_excess=round(q0[0], 5), evaluations=q0[1]); print("search start:", hist["search_start"])
    rng = random.Random(5)
    for _ in range(14):
        c = dict(cur, popsize=rng.choice([4, 6, 8, 10, 12, 15, 20]), maxiter=rng.choice([10, 20, 30, 40, 60, 100]), restarts=rng.choice([1, 2, 3, 4, 6, 8]))
        r = search_quality(c)
        if (r[0] < q0[0] - 1e-6) or (r[0] <= q0[0] + 1e-9 and r[1] < q0[1] * .95):
            r2, o2 = search_quality(c, 1), search_quality(cur, 1)          # confirm on other tasks before keeping
            if r2[0] <= o2[0] + 1e-9: cur, q0 = c, r; hist["kept"].append(dict(change=f"search settings {c}", worst_excess=round(r[0], 5), evaluations=r[1])); print("kept:", hist["kept"][-1])
            else: hist["rejected"] += 1
        else: hist["rejected"] += 1
    pack["search"] = cur
    hist["end"] = dict(train=f"{best_t[0]}/{best_t[1]}", validation=f"{best_v[0]}/{best_v[1]}", worst_excess=round(q0[0], 5), evaluations=q0[1], seconds=round(time.time() - t0))
    if hist["kept"]:
        vs = [int(p.stem[1:]) for p in (ROOT / "packs").glob("v*.json") if p.stem[1:].isdigit()]
        pack["version"] = f"v{max(vs, default=0) + 1}"
        (ROOT / f"packs/{pack['version']}.json").write_text(json.dumps(pack, indent=1))
        active.write_text(json.dumps(pack, indent=1))
    (ROOT / "packs/history.jsonl").open("a").write(json.dumps(dict(pack=pack["version"], **hist)) + "\n")
    print(json.dumps(hist["end"], indent=1), "active pack:", pack["version"], "rejected changes:", hist["rejected"])


if __name__ == "__main__":
    main()
