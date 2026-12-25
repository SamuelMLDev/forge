"""Full runs of a blind set (default F) with and without a language model. usage: python -m benchmarks.model_eval --config my.json --out DIR"""
import argparse, json, shutil, tempfile, time
from pathlib import Path


def judge(case, s, out):
    """Same rule as benchmarks/blind.py, applied to what the finished run delivered."""
    from forge.solvers.registry import MODELS
    text, want, exp, lim = case
    it = s["items"][0]
    if want.startswith("chain:"):
        got = [a["value_si"] for k, a in it.get("answers", {}).items() if k == want[6:]] or [v for v in it.get("results_si", {}).values()] + [v for v in it.get("design", {}).values() if isinstance(v, float)]
        return [] if any(abs(v - exp) <= 5e-3 * abs(exp) for v in got) else [f"{want[6:]}: {it['design_text']}, expected {exp}"]
    if it.get("model") != want: return [f"used {it.get('model')}: {it['status']} {it.get('needs') or it.get('reason') or ''}"]
    bad, p = [], it["inputs_si"]
    for n, v in exp.items():
        if (p[n] != v) if isinstance(v, str) else abs(p[n] - v) > 2e-3 * max(abs(v), 1e-9): bad.append(f"{n}: got {p[n]}, expected {v}")
    T = [c for c in json.loads((out / it["files"]["certificate"]).read_text())["checks"] if c["kind"] == "user"]
    hit = lambda c: any(c["out"] == o and c["op"] == op and abs(c["limit"] - v) < 2e-3 * abs(v) for o, op, v in lim)
    for o, op, v in lim:
        if not any(c["out"] == o and c["op"] == op and abs(c["limit"] - v) < 2e-3 * abs(v) for c in T): bad.append(f"limit {o} {op} {v} not found")
    if x := [c["requirement"] for c in T if not hit(c)]: bad.append(f"invented limits: {x}")
    opt = {q.name for q in MODELS[want].params if q.optional and not q.enum}
    if x := [n for n in opt if n not in exp and p[n] not in (0.0, -1.0) and p[n] != 1.0]: bad.append(f"stray inputs: {[(n, p[n]) for n in x]}")
    return bad


def main():
    from forge.orchestrator import Forge, load_config
    a = argparse.ArgumentParser(); a.add_argument("--config"); a.add_argument("--out", default="model_eval"); a.add_argument("--only"); a.add_argument("--limit", type=int); a.add_argument("--set", default="blind_f"); n = a.parse_args()
    import importlib
    S = importlib.import_module(f"benchmarks.{n.set}"); B, NOVEL = S.B, S.NOVEL
    root = Path(n.out); root.mkdir(parents=True, exist_ok=True)
    tasks = [("brief", c) for c in B[:n.limit]] + [("novel", c) for c in NOVEL[:n.limit]]
    res = {}
    for mode in [n.only] if n.only else ["without", "with"]:
        rows = []
        for i, (kind, c) in enumerate(tasks):
            td = Path(tempfile.mkdtemp()); (td / "brief.md").write_text(c[0]); t = time.time()
            s = Forge(load_config(n.config if mode == "with" else None, simulate_3d=False), quiet=True).run(td, td / "out")
            it = s["items"][0]
            if kind == "brief": bad = judge(c, s, td / "out")
            else:
                vals = [v for v in [*it.get("results_si", {}).values(), *it.get("design", {}).values(), *[a["value_si"] for a in it.get("answers", {}).values()]] if isinstance(v, (int, float))]
                bad = [] if s["status"].startswith("PASS") and any(abs(v - c[2]) <= c[3] * c[2] for v in vals) else [f"expected {c[1]} {c[2]}, got {it['design_text']} {it.get('reason', '')[:200]}"]
            warned = s["status"] in ("BLOCKED", "PASS WITH GAPS", "FAIL")
            m = s["resources"]["language_model"]
            log = [json.loads(l) for l in (td / "out/work/log.jsonl").read_text().splitlines()]
            rows.append(dict(id=i, kind=kind, ok=not bad, status=s["status"], silent=bool(bad) and not warned, problems=bad, seconds=round(time.time() - t, 1), peak_mb=s["resources"]["peak_memory_mb"], model=m, rejected=[l["reason"] for l in log if l["event"] == "model_reply_rejected"], failed=[l["error"] for l in log if l["event"] == "model_failed"]))
            print(f"{mode:7s} {i:2d} {'ok ' if not bad else 'BAD'} {s['status']:14s} {rows[-1]['seconds']:6.1f}s calls={m['calls']} {'; '.join(bad)[:230]}", flush=True)
            if (td / "out/work/llm").exists(): shutil.copytree(td / "out/work/llm", root / "replies" / str(i), dirs_exist_ok=True)
            shutil.rmtree(td, ignore_errors=True)
            res[mode] = rows
            (root / "results.json").write_text(json.dumps(res, indent=1))
        for k in ("brief", "novel"):
            r = [x for x in rows if x["kind"] == k]
            print(f"{mode} {k}: {sum(x['ok'] for x in r)}/{len(r)} right, {sum(x['silent'] for x in r)} wrong without a warning, {sum(x['seconds'] for x in r)/len(r):.0f} s each, peak {max(x['peak_mb'] for x in r)} MB", flush=True)


if __name__ == "__main__": main()
