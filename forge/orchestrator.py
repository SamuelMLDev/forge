"""Master orchestrator: read, split, understand, design, challenge, repair, verify, document, inspect."""
from __future__ import annotations
import hashlib, json, os, platform, re, resource, shutil, subprocess, sys, time
from pathlib import Path
from forge import __version__
from forge.core.runtime import Budget, BudgetExceeded, Checkpoints, Log, Monitor, digest, offline_guard, release_guard
from forge.core.units import dim, fmt
from forge.deliver import report
from forge.deliver.drawing import preview, write
from forge.deliver.inspect import inspect
from forge.engine import court, decompose
from forge.engine.explore import Evaluator, search
from forge.engine.uncertainty import study
from forge.ingest.readers import read_task
from forge.knowledge.constraints import Test, compile_tests, contradictions
from forge.knowledge.graph import Graph
from forge.knowledge.understand import NEEDS_ANY, TWO_WAY, read, resolve, route
from forge.models import llm as L
from forge.models.toolsmith import Library, ToolRejected, from_equation
from forge.solvers import formulas, tables
from forge.solvers.declared import SpecError, build
from forge.solvers.registry import MODELS
from forge.verify.checks import certificate, source_hash, verdicts

L_ws = lambda s: re.sub(r"\s+", " ", s).strip().lower()
ROOT = Path(__file__).resolve().parents[1]


def load_config(path=None, **over) -> dict:
    c = json.loads((ROOT / "config.json").read_text())
    if path: c.update(json.loads(Path(path).read_text()))
    c.update({k: v for k, v in over.items() if v is not None})
    return c


class Forge:
    def __init__(self, cfg: dict, quiet=False):
        self.cfg, self.quiet, self.llm = cfg, quiet, L.LLM(None)
        pk = Path(cfg["pack"])
        self.pack = json.loads((pk if pk.is_absolute() else ROOT / pk).read_text())
        lp = Path(cfg["library"])
        self.lib = Library(lp if lp.is_absolute() else ROOT / lp)

    # ---------------------------------------------------------------- run
    def run(self, task, out) -> dict:
        t0 = time.time()
        out = Path(out).resolve(); out.mkdir(parents=True, exist_ok=True)
        self.out, self.work = out, out / "work"
        self.log = Log(self.work / "log.jsonl", self.quiet)
        self.mon = Monitor(self.log, self.cfg["memory_limit_mb"]); self.mon.start()
        self.budget = Budget(self.cfg["time_limit_s"])
        self.cp = Checkpoints(self.work / "checkpoints")
        self.llm = L.LLM(self.cfg["llm"], self.log, self.work / "llm")
        if self.llm.on: (self.work / "llm").mkdir(exist_ok=True)
        gp = self.work / "knowledge.sqlite"; gp.unlink(missing_ok=True)
        self.kg = Graph(gp)
        offline_guard({self.llm.host} if self.llm.on else set())
        try:
            return self._run(Path(task), t0)
        finally:
            release_guard(); self.llm.release(); self.mon.stop(); self.kg.save()

    def _run(self, task, t0):
        self.log("start", task=str(task), version=__version__, pack=self.pack["version"], model=self.llm.kind)
        docs = read_task(task)
        warnings = [f"{d.name}: {w}" for d in docs for w in d.warnings]
        for d in docs:
            self.kg.add(f"doc:{d.name}", "document", d.name, kind=d.kind, sha=digest(d.text))
            self.log("read", file=d.name, kind=d.kind, characters=len(d.text), warnings=len(d.warnings))
        text = "\n".join(d.text for d in docs)
        code = hashlib.sha256(b"".join(f.read_bytes() for f in sorted((ROOT / "forge").rglob("*.py")))).hexdigest()
        self.base = digest([text, code, self.pack, {k: v for k, v in self.cfg.items() if k not in ("time_limit_s", "memory_limit_mb")}])
        pk = []
        if not text.strip():
            pk = [self._blocked("P1", "Task", "No readable text was found in the task files.")]
        else:
            items = self._items(docs)
            self.log("plan", items=[f"{i['id']}:{i.get('title')}" for i in items], links={i["id"]: i["links"] for i in items if i["links"]})
            solved = {}
            for n, it in enumerate(items):
                key = digest([self.base, it, {l: solved[l].get("exports") for l in it["links"] if l in solved}])
                st = self.cp.get(it["id"], key)
                if st:
                    self.log("resumed", item=it["id"])
                else:
                    try:
                        share = max(self.budget.left / (len(items) - n) * .85, 1)
                        st = self._solve(it, docs, solved, time.time() + share)
                    except BudgetExceeded:
                        st = self._blocked(it["id"], it["title"] or "Item", "The time budget ran out before this item was finished.")
                    except SpecError as e:
                        st = self._blocked(it["id"], it["title"] or "Item", f"The declared design model was rejected: {e}.")
                    except Exception as e:                               # noqa: BLE001 - one failed item must not lose the others
                        self.log("item_error", item=it["id"], error=f"{type(e).__name__}: {e}")
                        import traceback
                        (self.work / f"{it['id']}_error.txt").write_text(traceback.format_exc())
                        st = self._blocked(it["id"], it["title"] or "Item", f"This item stopped on an internal error ({type(e).__name__}: {e}). Details are in work/{it['id']}_error.txt.")
                    st = self.cp.put(it["id"], key, st)
                solved[it["id"]] = st; pk.append(st)
        self.llm.release()
        pk.sort(key=lambda k: int(k["id"][1:]))
        return self._finish(docs, pk, warnings, t0)

    # ---------------------------------------------------------------- planning
    def _items(self, docs):
        sp = next((d for d in docs if d.kind == "json" and isinstance(d.facts.get("json"), dict) and "equations" in d.facts["json"]), None)
        if sp: return [dict(id="P1", title=sp.facts["json"].get("title", "Declared model"), kind="spec", docs=[(d.name, d.text) for d in docs if d is not sp], links={}, spec=sp.facts["json"])]
        if tables.find_frame(docs): return [dict(id="P1", title="Frame analysis", kind="frame", docs=[], links={})]
        if tables.find_circuit(docs): return [dict(id="P1", title="Circuit analysis", kind="circuit", docs=[], links={})]
        return decompose.order(decompose.packages([(d.name, d.text, d.kind) for d in docs if d.text.strip()], MODELS, self.pack))

    def _solve(self, it, docs, solved, until):
        kind = it.get("kind")
        if kind == "frame": return self._frame(it, docs)
        if kind == "circuit": return self._circuit(it, docs)
        if kind == "spec": return self._design(it, build(it["spec"]), solved, until, spec=it["spec"])
        r = route(MODELS, it["docs"], self.pack)
        th = self.pack["router"].get("threshold", 3.0)
        text = "\n".join(t for _, t in it["docs"])
        self.log("route", item=it["id"], scores=r[:3])
        want = formulas.targets(it["docs"])
        asks_design = re.search(r"\b(design|size|select|choose|specify|optimi[sz]e|minimi[sz]e|lightest|smallest|cheapest|dimension|suitable|adequate|check|verify|proportion)\b", text, re.I)
        if want and not asks_design:                                     # "find X" goes to the equation engine first
            c = self._chain(it, want)
            if c["kind"] == "chain": return c
        if r and r[0][0] >= th:
            return self._design(it, MODELS[r[0][1]], solved, until)
        if want:
            c = self._chain(it, want)
            if c["kind"] == "chain": return c
        if self.llm.on:
            try:
                m = None if want and not asks_design else L.choose_model(self.llm, MODELS, text, self.pack["prompts"]["route"])
                if m:
                    k = self._design(it, MODELS[m], solved, until, notes=[f"the language model decided that this is a {MODELS[m].title.lower()} problem"])
                    if k["kind"] == "design" or re.search(MODELS[m].title.split()[-1], text, re.I): return k
                    self.log("wrong_problem_type", item=it["id"], tried=m)       # its inputs do not fit the text: write a new model instead
                spec, notes = L.propose_spec(self.llm, text, self.pack["prompts"]["spec"])
                self.log("new_model_accepted", title=spec.get("title"))
                # the proposal already contains the values; reading them again would only create duplicates
                return self._design(dict(it, docs=[]), build(spec), solved, until, spec=spec, notes=[*notes, "the equations were proposed by a language model; FORGE checked their units, not their physics"])
            except (L.LLMError, SpecError) as e:
                self.log("model_failed", error=str(e)[:200])
        near = f" The closest was '{MODELS[r[0][1]].title}'." if r else ""
        return self._blocked(it["id"], it["title"] or "Task", "This problem does not match any design model, table format or equation chain that FORGE has." + near,
                             ["Connect a language model so FORGE can write a new design model, or supply the governing equations as a JSON model (see docs/USAGE.md)."])

    # ---------------------------------------------------------------- design problems
    def _understand(self, it, model):
        raw = read(model, it["docs"], self.pack)
        u = resolve(model, it["docs"], raw)
        text, extra = "\n".join(t for _, t in it["docs"]), []
        if self.llm.on and it["docs"]:
            try: u = self._ask_model(it, model, raw, u, text)
            except L.LLMError as e: self.log("model_failed", error=str(e)[:200])
        return u

    def _ask_model(self, it, model, raw, u, text):
        """Every number the rules could not place is put to the language model as a multiple-choice question."""
        ask, note = self.pack["prompts"]["read"], []
        text = text[:6000]
        for q in [q for q in model.params if q.enum and q.name not in u["sources"]]:
            i = L.pick(self.llm, ask, f"Document:\n{text}", f"Which {q.desc} does the document describe?", [*q.enum, "it does not say"])
            if i is not None:
                v = list(q.enum)[i]
                raw["enums"][q.name] = [(v, "read by the language model", f"{q.desc}: {v}", False)]; note.append(f"{q.desc} = {v}")
        have = {e["slot"] for e in raw["evidence"]}
        extra = []
        for n in list(u["unused"]) + [dict(value=a["value"], raw=a["text"].split("'")[1], sentence=u["sources"][a["slot"]].split(": ", 1)[-1], doc="brief", dim=dim(model.param(a["slot"]).unit), was=a["slot"]) for a in u["assumptions"] if a.get("inferred")]:
            free = [q for q in model.params if not q.enum and dim(q.unit) == n["dim"] and (q.name not in have or q.name == n.get("was"))]
            opts = [("param", q.name, None, "the " + q.desc) for q in free]
            for o in model.outs + [v for v in model.vars if not v.choices]:
                if dim(o.unit) != n["dim"] or not o.aliases or o.name.startswith("util") and n["value"] > 1.5: continue
                name = o.desc or o.aliases[0]
                size = not hasattr(o, "sense")
                if size: opts.append(("fixed", o.name, None, f"the exact {name} to use"))
                if size or o.sense == "<=" or o.name in TWO_WAY: opts.append(("limit", o.name, "<=", f"the largest {name} allowed"))
                if size or o.sense == ">=" or o.name in TWO_WAY: opts.append(("limit", o.name, ">=", f"the smallest {name} allowed"))
            c = L.classify(self.llm, ask, text, n, opts)
            if n.get("was"):                                             # second opinion on a value placed only by its unit
                if c and c[:2] != ("param", n["was"]): raw["loose"] = [q for q in raw["loose"] if q["raw"] != n["raw"]]
                else: continue
            if not c: continue
            kind, name, op, label = c
            self.log("model_read", value=n["raw"], meaning=label)
            note.append(f"{n['raw']} is {label}")
            for k in ("loose", "bare"): raw[k] = [q for q in raw[k] if not (q["raw"] == n["raw"] and q["sentence"] == n["sentence"])]
            if kind == "param": have.add(name)
            raw["evidence"].append(dict(slot=name, role="param" if kind == "param" else "var" if any(v.name == name for v in model.vars) else "out", value=n["value"], raw=n["raw"], doc=n["doc"], sentence=n["sentence"], op=op, ratio=False, hi=None, supersedes=False, score=0))
        u = resolve(model, it["docs"], raw)
        used = {L_ws(e["sentence"]) for e in raw["evidence"]}
        u["unbound"] = [r for r in u["unbound"] if L_ws(r["text"]) not in used]
        u["assumptions"] += [dict(slot="-", value=0, inferred=True, text=f"the language model read this from the text: {x}") for x in note]
        return u

    def _design(self, it, model, solved, until, spec=None, notes=()):
        deadline = lambda: min(until - time.time(), self.budget.left)
        id_, title = it["id"], it["title"] or model.title
        u = self._understand(it, model)
        linked = {}
        for up, mult in it["links"].items():                             # values handed over from finished items
            ex = (solved.get(up) or {}).get("exports") or {}
            for pn, kind in model.imports.items():
                if kind in ex:
                    v = ex[kind] * mult + (u["params"][pn] if pn in u["sources"] else 0.0)
                    u["params"][pn] = v; linked[pn] = up
                    u["sources"][pn] = f"{mult} x {kind.replace('force_uls', 'factored reaction').replace('force_sls', 'service reaction')} from {up} {solved[up]['title']}"
                    u["missing"] = [m for m in u["missing"] if m["slot"] != pn]; u["ranges"].pop(pn, None)
                    if solved[up]["status"] not in ("PASS",): u["assumptions"].append(dict(slot=pn, value=v, text=f"the load comes from {up}, whose own result is {solved[up]['status']}"))
        for up in it["links"]:
            if not linked: u["assumptions"].append(dict(slot="-", value=0, text=f"the text refers to {up}, but no load could be carried over from it"))
        for c in it.get("cycle", []): u["assumptions"].append(dict(slot="-", value=0, text=f"this item and {c} depend on each other; the dependency on {c} was not followed"))
        u["assumptions"] += [dict(slot="-", value=0, inferred=True, text=n) for n in notes]
        need = NEEDS_ANY.get(model.name)
        if need and not any(n in u["sources"] for n in need):
            u["missing"].append(dict(slot="|".join(need), text="at least one load (" + ", ".join(model.param(n).desc for n in need) + ")", unit=""))
        if model.name == "shaft" and "P" in u["sources"] and "n" not in u["sources"] and "T" not in u["sources"]:
            u["missing"].append(dict(slot="n", text="rotational speed", unit="rpm"))
        self.log("understood", item=id_, model=model.name, inputs=len(u["sources"]), assumed=len(u["assumptions"]), conflicts=len(u["conflicts"]), missing=[m["slot"] for m in u["missing"]], limits=len(u["constraints"]))
        if u["missing"]:
            return self._blocked(id_, title, f"This looks like a {model.title.lower()} problem, but the documents do not give everything needed.", [f"Missing: {m['text']}" + (f" (for example in {m['unit']})" if m["unit"] else "") for m in u["missing"]])
        p, fixed = u["params"], u["fixed"]
        if model.name == "beam" and p["restraint"] == "restrained": u["assumptions"] = [a for a in u["assumptions"] if a["slot"] != "Lb"]
        tests = compile_tests(model, u)
        clash = contradictions(model, tests, p, fixed)
        for c in clash: self.log("contradiction", item=id_, core=[x[:80] for x in c])
        cfg, seed = self.pack["search"], self.cfg["seed"]
        # counterexample-guided design: every upheld challenge becomes a scenario or a stricter margin, then the search runs again
        scenarios, bias, log, best, sr, history = [], {}, [], None, None, []
        digits, gone = 16.0, []
        for rnd in range(1, self.cfg["court_rounds"] + 1):
            ev = Evaluator(model, tests, p, scenarios, bias)
            sr = search(ev, fixed, cfg, seed, deadline)
            self.log("search", item=id_, round=rnd, evaluated=sr["evaluated"], passing=len(sr["candidates"]))
            if not sr["candidates"]: break
            x = sr["candidates"][0]["x"]
            ch = court.input_challenger(model, tests, p, u["ranges"], x, seed)
            ch += court.method_challenger(model, tests, p, x, scenarios)
            nc, digits = court.numerics_challenger(model, p, x, seed); ch += nc
            ch += court.economy_challenger(ev, x, fixed, seed)
            self.cp.put(f"{id_}.round{rnd}", digest([self.base, id_, rnd]), dict(x=x, scenarios=scenarios, bias=bias, challenges=ch))
            history.append(x)
            again = False
            for c in ch:
                e, act = c["evidence"], ""
                if "scenario" in e: scenarios.append(e["scenario"]); act, again = "Repair: this case was added to the design conditions.", True
                elif e.get("kind") == "bias": bias[e["out"]] = max(bias.get(e["out"], 0), e["bias"]); act, again = "Repair: the margin was tightened by the difference.", True
                elif e.get("kind") == "cheaper":
                    best = dict(x=e["x"], objective=e["objective"]); act = "Repair: the cheaper design replaced this one."; x = e["x"]
                elif e.get("kind") == "disagreement": act = "Not repairable by resizing: the affected check is reported as not verified."
                else: act = "Reported."
                log.append(dict(round=rnd, by=c["by"], claim=c["claim"], action=act))
            if not again:
                best = dict(x=x, objective=ev(x)[0]); break
            gone.append((x, ch[0]["claim"]))
            if deadline() <= 0: break
        feasible = best is not None
        reason = None
        if not feasible:
            if history and sr and not sr["candidates"] and scenarios:    # nothing survives every scenario: go back to the last design that met the stated values
                x = history[-1]
                reason = "No design meets every requirement for the whole range of uncertain or conflicting inputs. The design shown is the last one that met the stated values."
                log.append(dict(round=rnd, by="orchestrator", claim="the repair left no passing design", action="Reversed to the previous design."))
            elif history and sr and sr["candidates"]:
                x = history[-1]; reason = "The time or round limit was reached before every challenge was answered."
            else:
                x = sr["best_infeasible"]["x"]
                reason = self._diagnose(model, tests, p, fixed, cfg, seed, clash) if clash or sum("value" in f for f in fixed.values()) < len(model.vars) else None
        else: x = best["x"]
        ver = verdicts(model, tests, p, scenarios, x)
        res = {**model.evaluate(p, x)}
        alts = self._alternatives(model, tests, p, scenarios, x, sr, gone, feasible)
        k = dict(id=id_, title=title, kind="design", model=model.name, design=x, design_text=self._design_text(model, x), params=p, sources=u["sources"], linked=linked, assumptions=u["assumptions"], conflicts=u["conflicts"], ranges=u["ranges"],
                 checks=ver, unverified=[f"{r['text']} ({r['doc']})" for r in u["unbound"]] + [f"The value '{q['raw']}' was not used: {q['sentence']} ({q['doc']})" for q in u["unused"] if not any(q["sentence"] == r["text"] for r in u["unbound"])], methods=list(model.methods), formulas=model.formulas, limitations=model.limitations, references=model.references, court=log, alternatives=alts,
                 search=dict(evaluated=sr["evaluated"], space=sr["space"], methods=sr["methods"]), overload=court.overload_test(model, tests, p, x) if feasible else {}, uncertainty=study(model, tests, p, u["ranges"], x) if feasible else {},
                 digits=digits, results_all={a: b for a, b in res.items()}, scenarios=scenarios, spec=spec, reason=reason, exports={kd: res[o] for kd, o in model.exports.items()} if feasible else {}, contradictions=clash)
        if self.cfg["simulate_3d"] and model.twin and feasible: self._twin(model, k, p, x, deadline)
        st = {c["status"] for c in k["checks"]}
        if any("value" in f for f in fixed.values()) and "FAIL" in st:
            alt = search(Evaluator(model, tests, p, scenarios), {n: f for n, f in fixed.items() if "values" in f}, cfg, seed, deadline)["candidates"]
            if alt: k["reason"] = ((reason or "") + f" The size given in the documents does not pass. {self._design_text(model, alt[0]['x'])} would pass every check.").strip()
        if k["overload"].get("mode"): k["overload"]["mode"] = next((c["label"] for c in k["checks"] if c["id"] == k["overload"]["mode"]), k["overload"]["mode"])
        # an unused number with the unit of a load could make the design unsafe, so it is put at the top, not in a list
        kinds = {dim(q.unit) for q in model.params if q.name in court.LOADS and q.unit}
        lost = list(dict.fromkeys(q["raw"] for q in u["unused"] if q["dim"] in kinds))
        if lost: k["reason"] = ((k["reason"] or "") + f" CHECK FIRST: {', '.join(lost)} could be a load, but was not used. If it is one, this design is not safe.").strip()
        k["status"] = "FAIL" if "FAIL" in st or not feasible else "PASS WITH GAPS" if "COULD NOT VERIFY" in st or k["unverified"] or spec or any(a.get("inferred") for a in k["assumptions"]) else "PASS"
        self._graph(k, model)
        self.log("solved", item=id_, status=k["status"], design=k["design_text"], rounds=len(history))
        if self.cfg["learn"]:
            for c in log: self.lib.lesson(model.name, c["by"])
        return k

    def _design_text(self, model, x):
        parts = [str(v.choices[int(x[v.name])]) if v.choices else f"{v.desc} {fmt(x[v.name], v.unit)}" for v in model.vars]
        lab = [f"{v.desc}: {t}" if v.choices and len(model.vars) > 1 else t for v, t in zip(model.vars, parts)]
        return ", ".join(lab)

    def _alternatives(self, model, tests, p, sc, x, sr, gone, feasible):
        o = model.out(model.objective) if any(q.name == model.objective for q in model.outs) else model.var(model.objective)
        ev = Evaluator(model, tests, p, sc)
        row = lambda tag, y, oc: dict(tag=tag, text=self._design_text(model, y), objective=ev(y)[0], objective_text=fmt(ev(y)[0], o.unit), margin=ev(y)[1], outcome=oc)
        out = [row("Chosen", x, "Chosen: lowest " + model.objective.replace("_", " ") + " that survived every challenge" if feasible else "Closest found")]
        for c in sr["candidates"][1:] if sr else []: out.append(row(c["tag"].capitalize(), c["x"], "Passes, with more reserve"))
        for y, why in gone[:3]: out.append(row("Rejected", y, why))
        return out

    def _diagnose(self, model, tests, p, fixed, cfg, seed, clash):
        if clash: return "Some requirements can never be met together: " + "; ".join(clash[0]) + "."
        for t in tests:                                                  # drop one requirement at a time to find the one that blocks
            r = search(Evaluator(model, [q for q in tests if q is not t], p, []), fixed, dict(cfg, maxiter=20, restarts=1), seed)
            if r["candidates"]:
                y = r["candidates"][0]
                got = {**y["x"], **model.evaluate(p, y["x"])}[t.out]
                return f"No available size meets every requirement. The blocking one is {t.id} ({t.text(p)}): without it, {self._design_text(model, y['x'])} would pass everything else and reach {fmt(got, t.unit)}."
        return "No available size meets every requirement, and more than one requirement blocks. The design shown comes closest."

    def _twin(self, model, k, p, x, deadline):
        """CAD solid -> mesh -> 3-D finite elements, in a child process with its own limits. A failed run is retried with less detail."""
        job = json.loads(json.dumps(model.twin(p, x), default=float))
        s = model.solid(p, x)
        step = self.work / f"{k['id']}_twin.step"
        from forge.deliver.cad import make_step
        facts = make_step({a: b for a, b in s.items() if a in ("polygon", "ring", "extrude")}, step)
        V, tmin = facts["volume_mm3"], min(facts["bbox_mm"])
        size = max(min(9 * (V / 3e5)**(1 / 3), 1.4 * tmin), 9 * (V / 3e5 * 14052 / 21000)**(1 / 3))
        last = ""
        for attempt in range(3):
            if deadline() < 30: last = "no time left"; break
            if self.mon.pressure() > .6: size *= 1.3
            jf, of = self.work / f"{k['id']}_twin.json", self.work / f"{k['id']}_twin_out.json"
            of.unlink(missing_ok=True)
            jf.write_text(json.dumps(dict(job, step=str(step), size=size)))
            mb = int(self.cfg["memory_limit_mb"] * .75)
            try:
                r = subprocess.run([sys.executable, "-m", "forge.solvers.fea", str(jf), str(of)], capture_output=True, text=True, cwd=ROOT, timeout=min(deadline(), 1200), env=dict(os.environ, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2"),
                                   preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_DATA, (mb << 20, mb << 20)))
                if r.returncode == 0 and of.exists(): break
                last = (r.stderr.strip().splitlines() or [f"exit code {r.returncode}"])[-1]
            except subprocess.TimeoutExpired: last = "timed out"
            self.log("simulation_retry", item=k["id"], attempt=attempt + 1, error=last[:160]); size *= 1.5
        else: of = None
        if not of or not of.exists():
            k["twin"] = dict(ok=False, text=f"The 3-D simulation could not be completed ({last}). The checks above rest on the two calculation methods only.")
            return
        d = json.loads(of.read_text()); f = d["runs"][-1]
        ref = {"deflection": k["results_all"]["deflection"], "nominal_stress": job["nominal_stress"]}
        gaps = {n: abs(f[n] - ref[n]) / ref[n] for n in job["compare"]}
        ok = all(gaps[n] <= t for n, t in job["compare"].items()) and d["mesh_change"] < .03 and f["force_balance"] < 1e-3
        k["twin"] = dict(ok=ok, data=d, gaps=gaps, text=f"The CAD solid was meshed and solved with {f['dofs']} unknowns. Deflection {f['deflection']*1e3:.3g} mm ({gaps['deflection']:.1%} from the hand formula), bending stress from the tip load {f['nominal_stress']/1e6:.4g} MPa ({gaps['nominal_stress']:.1%} from the hand formula). Refining the mesh changed deflection by {d['mesh_change']:.2%}. Support reactions balance the loads to {f['force_balance']:.1e}. " + ("The simulation confirms the calculation." if ok else "The simulation does NOT confirm the calculation."))
        self.log("simulation", item=k["id"], ok=ok, unknowns=f["dofs"], gaps={a: round(b, 4) for a, b in gaps.items()})
        if not ok:
            for c in k["checks"]:
                if c["out"] in ("deflection", "stress", "sf") and c["status"] == "PASS": c["status"] = "COULD NOT VERIFY"

    # ---------------------------------------------------------------- calculations
    def _chain(self, it, want):
        from forge.knowledge.understand import match_sentence, sentences
        cm, known, src, clash = formulas.concept_model(), {}, {}, []
        text = "\n".join(t for _, t in it["docs"])
        for n, t in it["docs"]:
            for s in sentences(t):
                for q, role, slot, d, al in match_sentence(s, cm, {"aliases": self.pack.get("aliases", {})}, shared=True)[0]:
                    if slot.name in known and abs(known[slot.name] - q.value) > 1e-6 * abs(known[slot.name]): clash.append(slot.name)
                    known.setdefault(slot.name, q.value); src.setdefault(slot.name, (q.raw.strip(), f"{n}: {s}"))
        for q in read(cm, it["docs"], self.pack)["loose"]:               # a unit that only one kind of quantity uses identifies it (kg means mass)
            fit = [k for k, (un, _) in formulas.C.items() if dim(un) == q["dim"]]
            if len(fit) == 1 and fit[0] not in known: known[fit[0]] = q["value"]; src[fit[0]] = (q["raw"], f"{q['doc']}: {q['sentence']} (identified by its unit)")
        for m in formulas_materials(text, known): known[m[0]] = m[1]; src[m[0]] = (fmt(m[1], formulas.C[m[0]][0]), m[2])
        named = []
        if self.llm.on and not any(k in known for ks, _ in want for k in ks) and not any(formulas.solve_chain(known, text, ks, self.lib.equations())[0] for ks, _ in want):
            ask = {k for ks, _ in want for k in ks}
            from forge.knowledge.understand import quantities
            near = {w for _, e, ctx in formulas.F if ctx is None or re.search(ctx, text, re.I) for w in re.findall(r"[A-Za-z]\w*", e)}   # only quantities the relevant equations use
            every = [dict(value=q.value, raw=q.raw.strip(), dim=q.dim, sentence=x, doc=n) for n, t in it["docs"] for x in sentences(t) for q in quantities(x) if q.dim != "1" and q.kind == "value"]
            for q in every:                                              # the rules led nowhere, so their guesses are reopened too
                for k in [k for k, v in known.items() if v == q["value"] and src[k][0] == q["raw"]]: known.pop(k); src.pop(k)
                opts = [("c", k, None, al[0]) for k, (un, al) in formulas.C.items() if k in near and dim(un) == q["dim"] and k not in known and k not in ask]
                try: c = L.classify(self.llm, self.pack["prompts"]["read"], text, q, opts)
                except L.LLMError as e: self.log("model_failed", error=str(e)[:200]); break
                if c: known[c[1]] = q["value"]; src[c[1]] = (q["raw"], f"{q['doc']}: {q['sentence']} (named by the language model)"); named.append(c[1])
        results, needs, tools = [], [], []
        for ks, sent in want:
            if any(k in known for k in ks): continue
            r, miss = formulas.solve_chain(known, text, ks, self.lib.equations())
            if r is None: needs += [f"To find {ks[0].replace('_', ' ')} with '{n}', FORGE would also need: {', '.join(m).replace('_', ' ') or 'nothing else'}" for n, m in miss[:3]]; continue
            if any(q["target"] == r["target"] for q in results): continue
            bad = [c for c in r["checks"] if not c["agree"]]
            for s in r["steps"]: s["shown"] = fmt(s["value"], formulas.C[s["quantity"]][0])
            r.update(label=r["target"].replace("_", " "), shown=fmt(r["value"], r["unit"]), checks=[c for c in r["checks"] if c["agree"]], disputed=[c["name"] for c in bad])
            if len(r["steps"]) > 1:
                try:
                    t = from_equation(formulas.compound(r), r); tools.append(t); self.log("tool_made", name=t["name"], tests=t["tests"])
                    if self.cfg["learn"]: self.lib.add_tool(t)
                except (ToolRejected, ValueError) as e: self.log("tool_rejected", error=str(e)[:160])
            results.append(r)
        if not results: return self._blocked(it["id"], it["title"] or "Calculation", "The question was understood, but the given values do not lead to an answer with the equations FORGE has.", needs)
        used = {i for r in results for s in r["steps"] for i in s["inputs"]} & set(known)
        dis = [r["label"] for r in results if r["disputed"]]
        st = "PASS WITH GAPS" if dis or needs or set(clash) & used or any(not r["checks"] for r in results) or named else "PASS"
        k = dict(id=it["id"], title=it["title"] or "Calculation", kind="chain", status=st, results=results, given=[[n.replace("_", " "), src[n][0], src[n][1]] for n in sorted(used)], given_si=[[n, formulas.C[n][0], known[n]] for n in sorted(used)],
                 design_text="; ".join(f"{r['label']} = {r['shown']}" for r in results), tools=tools, needs=needs, conflicts=sorted(set(clash) & used), exports={})
        if dis: k["title"] += " (another equation gives a different answer: check the inputs)"
        self._graph_chain(k)
        self.log("solved", item=it["id"], status=st, design=k["design_text"])
        return k

    def _frame(self, it, docs):
        m = tables.find_frame(docs)
        try: r, chk, second = tables.analyse_frame(m)
        except ValueError as e: return self._blocked(it["id"], it["title"], f"The frame could not be analysed: {e}.")
        ids = m["ids"]
        tb = [("Node movements", ["Node", "x (mm)", "y (mm)", "Rotation (rad)"], [[ids[i], *(float(f"{v:.5g}") for v in (u[0]*1e3, u[1]*1e3, u[2]))] for i, u in enumerate(r["u"])]),
              ("Reactions", ["Node", "Horizontal (kN)", "Vertical (kN)", "Moment (kNm)"], [[ids[i], *(float(f"{v/1e3:.5g}") for v in r["reactions"][i])] for i in m["supports"]]),
              ("Member forces", ["Member", "Axial, tension + (kN)", "Largest shear (kN)", "Largest end moment (kNm)"], [[f"{ids[b[0]]}-{ids[b[1]]}", float(f"{-f[0]/1e3:.5g}"), float(f"{max(abs(f[1]), abs(f[4]))/1e3:.5g}"), float(f"{max(abs(f[2]), abs(f[5]))/1e3:.5g}")] for b, f in zip(m["members"], r["member"])])]
        return self._table_item(it, tb, chk, f"Largest movement {abs(r['u'][:, :2]).max()*1e3:.4g} mm. Second method: {second}")

    def _circuit(self, it, docs):
        r = tables.analyse_circuit(tables.find_circuit(docs))
        ac = r["freq"] > 0
        import cmath
        g = lambda v: [float(f"{abs(v):.6g}"), float(f"{cmath.phase(v)*57.29577951:.4g}")] if ac else [float(f"{v.real:.6g}")]
        tb = [("Node voltages", ["Node", "Voltage (V)"] + (["Phase (deg)"] if ac else []), [[n, *g(v)] for n, v in r["voltages"].items()]), ("Element currents", ["Element", "Current (A)"] + (["Phase (deg)"] if ac else []), [[n, *g(v)] for n, v in r["currents"].items()])]
        return self._table_item(it, tb, [("two formulations agree", r["disagreement"] < 1e-8), ("power supplied equals power absorbed", r["power_balance"] < 1e-8 * max(1, max(abs(v) for v in r["voltages"].values())**2))], f"{len(r['voltages'])} node voltages found")

    def _table_item(self, it, tb, chk, text):
        ok = all(c[1] for c in chk)
        self.log("solved", item=it["id"], status="PASS" if ok else "COULD NOT VERIFY")
        self.kg.add(it["id"], "item", it["title"])
        return dict(id=it["id"], title=it["title"], kind="table", status="PASS" if ok else "PASS WITH GAPS", tables=tb, checks_done=chk, design_text=text, exports={})

    def _blocked(self, id_, title, why, needs=()):
        self.log("blocked", item=id_, reason=why[:160])
        return dict(id=id_, title=title, kind="blocked", status="BLOCKED", reason=why, needs=list(needs), design_text="No design", exports={})

    # ---------------------------------------------------------------- knowledge graph
    def _graph(self, k, model):
        g, i = self.kg, k["id"]
        g.add(i, "item", k["title"], status=k["status"])
        for n, v in k["params"].items():
            g.add(f"{i}.{n}", "input", n, value=v, source=k["sources"].get(n, "default"))
            for d in {s for s in [k["sources"].get(n, "").split(":")[0]] if s}: g.link(f"doc:{d}", f"{i}.{n}", "states")
            if n in k["linked"]: g.link(f"{k['linked'][n]}.result", f"{i}.{n}", "feeds")
        for j, f in enumerate(model.formulas): g.add(f"{i}.eq{j}", "equation", f); g.link(f"{i}.eq{j}", f"{i}.result", "used by")
        g.add(f"{i}.result", "result", k["design_text"])
        for n in k["params"]: g.link(f"{i}.{n}", f"{i}.result", "determines")
        for c in k["checks"]:
            g.add(f"{i}.{c['id']}", "requirement", c["requirement"], status=c["status"], source=c["source"]); g.link(f"{i}.result", f"{i}.{c['id']}", "checked by"); g.link(f"{i}.{c['id']}", i, "part of")

    def _graph_chain(self, k):
        g, i = self.kg, k["id"]
        g.add(i, "item", k["title"], status=k["status"])
        for n, u, v in k["given_si"]: g.add(f"{i}.{n}", "input", n, value=v)
        for r in k["results"]:
            for s in r["steps"]:
                g.add(f"{i}.{s['quantity']}", "result", s["quantity"], value=s["value"], equation=s["equation"])
                for a in s["inputs"]: g.link(f"{i}.{a}", f"{i}.{s['quantity']}", s["name"])

    # ---------------------------------------------------------------- deliverables
    def _finish(self, docs, pk, warnings, t0):
        out = self.out
        rank = ["BLOCKED", "FAIL", "PASS WITH GAPS", "PASS"]
        status = min((k["status"] for k in pk), key=rank.index)
        title = next((re.sub(r"[#*]", "", l).strip() for d in docs for l in d.text.splitlines() if re.match(r"^#\s+\S", l)), None) or "Engineering calculation"
        pr = dict(title=title[:90], status=status, packages=pk, warnings=warnings)
        for k in pk:
            if k["kind"] != "design":
                for t in k.get("tools", []): (out / "tools").mkdir(exist_ok=True); (out / "tools" / f"{t['name'][:60]}.py").write_text(f"# {t['equation']}\n# SI units. Accepted after {t['tests']} tests.\n{t['code']}")
                continue
            m = k["_model"] = build(k["spec"]) if k.get("spec") else MODELS[k["model"]]
            p, x, r = k["params"], k["design"], k["results_all"]
            k["files"] = f = {}
            cert = certificate(m, p, x, k["scenarios"], k["checks"], dict(item=k["id"], sources=k["sources"], assumptions=k["assumptions"], digits=k["digits"], court=k["court"]), k.get("spec"))
            f["certificate"] = f"{k['id']}_certificate.json"; (out / f["certificate"]).write_text(json.dumps(cert, indent=1))
            try:
                if m.drawing:
                    d = m.drawing(p, x, r)
                    f["dxf"], f["png"] = f"{k['id']}_drawing.dxf", f"{k['id']}_drawing.png"
                    k["dims"] = write(d, out / f["dxf"], dict(project=pr["title"], item=k["title"], status=k["status"]))
                    preview(out / f["dxf"], out / f["png"]); k["image"] = out / f["png"]
                    if self.cfg["simulate_3d"]:
                        s = m.solid(p, x) if m.solid else None if d.get("no_solid") else dict(polygon=d["polygon"], extrude=d["length"], density=p["density"], mass_output="mass") if d.get("polygon") and "density" in p and model_plain(m) else None
                        if s:
                            from forge.deliver.cad import make_step
                            f["step"] = f"{k['id']}_solid.step"; k["solid"] = s
                            make_step({a: b for a, b in s.items() if a in ("polygon", "ring", "extrude")}, out / f["step"])
            except Exception as e:                                       # noqa: BLE001
                self.log("drawing_error", item=k["id"], error=str(e)[:200]); pr["warnings"].append(f"{k['id']}: a drawing or solid could not be produced ({e})")
                for n in ("dxf", "png", "step"):
                    if n in f and not (out / f[n]).exists(): f.pop(n)
                if "png" not in f: k.pop("image", None)
        findings = []
        for attempt in range(2):                                         # a document that fails inspection is rebuilt once
            blocks = report.content(pr)
            report.to_docx(blocks, out / "report.docx"); report.to_pdf(blocks, out / "report.pdf"); report.to_xlsx(pr, out / "calculations.xlsx")
            findings = inspect(out, pr)
            bad = [f for f in findings if not f["ok"]]
            self.log("inspection", checks=len(findings), failed=len(bad))
            if not bad: break
            pr["warnings"] = [w for w in pr["warnings"] if not w.startswith("Final inspection")] + [f"Final inspection: {f['file']}: {f['check']} failed" for f in bad]
        self.mon.sample()
        summary = dict(schema="forge-summary/1", forge=__version__, pack=self.pack["version"], title=pr["title"], status=status, warnings=pr["warnings"], items=[self._public(k) for k in pk],
                       inspection=findings, resources=dict(seconds=round(time.time() - t0, 1), peak_memory_mb=round(self.mon.peak), cpu_seconds=round(sum(os.times()[:4]), 1), language_model=self.llm.used), graph=self.kg.counts(), graph_orphans=self.kg.orphans(),
                       reproduce=dict(input_sha256=self.base, python=platform.python_version(), seed=self.cfg["seed"]))
        (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
        names = sorted(q for q in out.rglob("*") if q.is_file() and "work" not in q.relative_to(out).parts and q.name != "manifest.json")
        (out / "manifest.json").write_text(json.dumps({str(q.relative_to(out)): hashlib.sha256(q.read_bytes()).hexdigest() for q in names}, indent=1))
        if self.cfg["learn"]: self.lib.save()
        self.log("done", status=status, seconds=summary["resources"]["seconds"], peak_mb=summary["resources"]["peak_memory_mb"])
        return summary

    def _public(self, k):
        o = {a: k.get(a) for a in ("id", "title", "kind", "status", "reason", "needs", "design_text", "files", "conflicts", "unverified", "contradictions") if k.get(a)}
        if k["kind"] == "design":
            m = k["_model"]
            o.update(model=k["model"], design={v.name: (v.choices[int(k["design"][v.name])] if v.choices else k["design"][v.name]) for v in m.vars}, results_si=k["results_all"], inputs_si=k["params"], checks=[{a: c[a] for a in ("id", "requirement", "shown", "shown_second", "status", "source")} for c in k["checks"]],
                     assumptions=[a["text"] for a in k["assumptions"]], court=k["court"], overload=k["overload"], pass_rate=k["uncertainty"].get("pass_rate"), alternatives=[{a: c[a] for a in ("tag", "text", "outcome")} for c in k["alternatives"]], twin=k.get("twin"), linked=k["linked"])
        if k["kind"] == "chain": o["answers"] = {r["target"]: dict(value_si=r["value"], shown=r["shown"], steps=[s["name"] for s in r["steps"]]) for r in k["results"]}
        if k["kind"] == "table": o.update(tables=k["tables"], checks=k["checks_done"])
        return o


def model_plain(m): return m.name in ("timber_beam", "bracket")


def formulas_materials(text, known):
    from forge.knowledge.materials import MATERIALS, find_materials
    ms = find_materials(text)
    if len(set(ms)) != 1: return []
    d = MATERIALS[ms[0]]
    return [(c, d[k], f"{ms[0]}: {d['source']}") for c, k in (("E", "E"), ("yield_strength", "fy"), ("density", "density")) if c not in known]
