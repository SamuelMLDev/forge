"""EngDesign-Open (67 tasks, https://github.com/AGI4Engineering/EngDesign, MIT licence): an outside benchmark, graded by its own scripts.

prep   reads only each task's question and answer format, never graders, references or logs
solve  answers every task twice: the language model alone, and FORGE using the same model
grade  runs the official graders on the saved answers (inside the official container)
report puts the parts together"""
import argparse, importlib.util, json, os, re, subprocess, sys, time, traceback
from pathlib import Path


def load(p, name="output_structure"):
    s = importlib.util.spec_from_file_location(name, p); m = importlib.util.module_from_spec(s); sys.modules[name] = m; s.loader.exec_module(m)
    return m


def prep(root, out):
    tasks = []
    for d in sorted(Path(root).iterdir()):
        if not (d / "LLM_prompt.txt").exists(): continue
        tasks.append(dict(id=d.name, prompt=(d / "LLM_prompt.txt").read_text(encoding="utf-8", errors="replace").strip(), schema=load(d / "output_structure.py", f"s_{d.name}").Response_structure.model_json_schema(), images=(d / "images").is_dir()))
    Path(out).write_text(json.dumps(tasks)); print(len(tasks), "tasks prepared")


def solve(tasks, shard, out, config):
    from forge.engine.structured import Structured
    from forge.models.llm import LLM
    from forge.orchestrator import load_config
    i, n = map(int, shard.split("/")); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    llm = LLM(load_config(config)["llm"]); e = Structured(llm)
    for t in json.loads(Path(tasks).read_text())[i::n]:
        r = dict(id=t["id"], images_not_shown=t["images"])
        for mode in ("plain", "forge"):
            t0, u0 = time.time(), dict(llm.used)
            try:
                a, info = (e.plain(t["prompt"], t["schema"]), {}) if mode == "plain" else e.solve(t["prompt"], t["schema"])
            except Exception as x: a, info = None, dict(error=f"{type(x).__name__}: {x}"[:300])      # noqa: BLE001 - one task must not stop the rest
            r[mode] = dict(answer=a, info=info, seconds=round(time.time() - t0), tokens=llm.used["completion_tokens"] - u0["completion_tokens"])
            print(t["id"], mode, "answer" if a is not None else "NO ANSWER", r[mode]["seconds"], "s", json.dumps(info)[:260], flush=True)
        (out / f"{t['id']}.json").write_text(json.dumps(r, indent=1))
    llm.release()


ONE = """
import json,sys,os
sys.path.insert(0,os.getcwd())
sys.path.insert(0,sys.argv[3])
from engdesign import load, from_log
m=load("output_structure.py")
d=json.load(open(sys.argv[1]))
r=m.Response_structure.model_validate(d["answer"]) if "answer" in d else from_log(m, d["log"])
ev=load("evaluate.py","evaluator")
p,det,score,_=ev.evaluate_llm_response(r)
json.dump(dict(passed=bool(p),score=float(score) if score is not None else None),open(sys.argv[2],"w"))
"""


def from_log(m, text):
    """Rebuilds an answer object from the text the benchmark's authors logged. Used only to confirm that the graders work here."""
    f = list(m.Response_structure.model_fields)
    cut = [text.index(f[0] + "=")] + [text.rindex(f" {k}=") + 1 for k in f[1:]]
    ns = {k: v for k, v in vars(m).items() if isinstance(v, type)}
    return m.Response_structure(**{k: eval(text[a:b].split("=", 1)[1].strip(), ns) for k, a, b in zip(f, cut, cut[1:] + [None])})


def one(task_dir, payload, tmp, limit=900):
    a, b = Path(tmp) / "in.json", Path(tmp) / "out.json"
    a.write_text(json.dumps(payload)); b.unlink(missing_ok=True)
    try: r = subprocess.run([sys.executable, "-c", ONE, str(a), str(b), str(Path(__file__).resolve().parent)], cwd=task_dir, capture_output=True, text=True, errors="replace", timeout=limit)
    except subprocess.TimeoutExpired: return dict(passed=False, score=0.0, error="grader ran out of time")
    if b.exists(): return json.loads(b.read_text())
    return dict(passed=False, score=0.0, error=(r.stderr.strip().splitlines() or ["no output"])[-1][:300])


def grade(root, answers, out):
    root, res, tmp = Path(root).resolve(), {}, "/tmp"
    for d in sorted(p for p in root.iterdir() if (p / "evaluate.py").exists()):
        r = res[d.name] = dict(topic=" ".join((d / "domain_topic.txt").read_text(errors="replace").split())[:80] if (d / "domain_topic.txt").exists() else "")
        logs, best = {}, None
        for f in sorted((d / "logs").glob("*.jsonl")):
            try: j = json.loads(f.read_text().splitlines()[0])
            except (ValueError, IndexError): continue
            m = re.sub(rf"^{d.name}_log_|_\\d+$", "", f.stem); logs.setdefault(m, []).append(bool(j.get("passed")))
            if isinstance(j.get("score"), (int, float)) and "reasoning=" in str(j.get("response")) and (best is None or j["score"] > best["score"]): best = j
        r["published"] = {k: sum(v) / len(v) for k, v in logs.items()}
        if best: r["control"] = dict(logged=best["score"], here=one(d, dict(log=best["response"]), tmp))
        f = Path(answers) / f"{d.name}.json"
        a = json.loads(f.read_text()) if f.exists() else {}
        for mode in ("plain", "forge"):
            x = a.get(mode, {}).get("answer")
            r[mode] = one(d, dict(answer=x), tmp) if x is not None else dict(passed=False, score=0.0, error="no answer")
        print(d.name, "control", r.get("control", {}).get("logged"), (r.get("control", {}).get("here") or {}).get("score"), "| plain", r["plain"], "| forge", r["forge"], flush=True)
        Path(out).write_text(json.dumps(res, indent=1))


def report(path):
    r = json.loads(Path(path).read_text()); n = len(r)
    ctl = {k: v for k, v in r.items() if "control" in v}
    good = [k for k, v in ctl.items() if abs((v["control"]["here"]["score"] or 0) - v["control"]["logged"]) <= 1]
    print(f"{n} tasks. Graders reproduce the published score on {len(good)} of {len(ctl)} tasks tried.")
    for s, keys in (("all tasks", list(r)), ("tasks whose grader was confirmed", good)):
        for m in ("plain", "forge"): print(f"  {s} ({len(keys)}): {m:5s} passed {sum(r[k][m]['passed'] for k in keys)}, average score {sum(r[k][m]['score'] or 0 for k in keys)/max(len(keys),1):.1f}")
    ms = {m for v in r.values() for m in v["published"]}
    for m in sorted(ms, key=lambda m: -sum(v["published"].get(m, 0) for v in r.values())): print(f"  published {m}: passed {sum(v['published'].get(m, 0) for v in r.values())/n:.1%} (data for {sum(m in v['published'] for v in r.values())} tasks)")


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("step"); a.add_argument("args", nargs="*"); a.add_argument("--config"); n = a.parse_args()
    dict(prep=prep, grade=grade, report=report, solve=lambda *x: solve(*x, n.config))[n.step](*n.args)
