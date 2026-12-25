"""Final verdict on each requirement, and proof certificates that can be re-run later."""
from __future__ import annotations
import hashlib, inspect, json, sys
from pathlib import Path
from forge.core.runtime import digest
from forge.core.units import from_si, fmt
from forge.knowledge.constraints import Test


def verdicts(model, tests: list[Test], params, scenarios, x) -> list[dict]:
    out = []
    a, b = {**x, **model.evaluate(params, x)}, {**x, **model.independent(params, x)}
    for t in tests:
        tol = model.tol.get(t.out, model.tol.get("*", .01))
        lim = t.limit(params)
        va, vb = a[t.out], b.get(t.out)
        agree = vb is not None and abs(va - vb) <= tol * max(abs(va), abs(lim), 1e-12)
        ms = [t.margin(params, a)] + [t.margin({**params, **s}, {**x, **model.evaluate({**params, **s}, x)}) for s in scenarios]
        ms += [t.margin(params, b)] if vb is not None else []
        shape = t.out in x                                             # limits on a size we chose need no second method
        status = "FAIL" if min(ms) < -1e-9 else "PASS" if (agree or shape) else "COULD NOT VERIFY"
        out.append(dict(id=t.id, requirement=t.text(params), label=t.label, source=t.source, kind=t.kind, out=t.out, op=t.op, limit=lim, unit=t.unit, value=va, second_value=vb,
                        shown=fmt(va, t.unit), shown_second=None if vb is None else fmt(vb, t.unit), margin=min(ms), agree=bool(agree or shape), status=status))
    return out


def source_hash(model) -> str:
    fn = model.evaluate
    mod = sys.modules.get(getattr(fn, "__module__", ""), None)
    try:
        return hashlib.sha256(inspect.getsource(mod).encode()).hexdigest()
    except (TypeError, OSError):
        return digest(model.formulas)


def certificate(model, params, x, scenarios, verd, extra: dict, spec=None) -> dict:
    c = dict(schema="forge-certificate/1", model=model.name, declared_spec=spec, methods=list(model.methods), formulas=model.formulas, references=model.references, solver_sha256=source_hash(model),
             inputs_si=params, design_si=x, scenarios=scenarios, checks=verd, **extra)
    c = json.loads(json.dumps(c, default=lambda o: float(o) if hasattr(o, "__float__") else str(o)))
    c["sha256"] = digest({k: v for k, v in c.items() if k != "sha256"})
    return c


def recheck(path) -> list[str]:
    """Recomputes a certificate from its inputs. Returns problems; an empty list means it still holds."""
    from forge.solvers.declared import build
    from forge.solvers.registry import MODELS
    c = json.loads(Path(path).read_text())
    bad = []
    if digest({k: v for k, v in c.items() if k != "sha256"}) != c.get("sha256"):
        bad.append("the certificate was changed after it was issued")
    m = build(c["declared_spec"]) if c.get("declared_spec") else MODELS[c["model"]]
    if source_hash(m) != c["solver_sha256"]:
        bad.append("note: the solver code has changed since this certificate was issued")
    r = {**c["design_si"], **m.evaluate(c["inputs_si"], c["design_si"])}
    for k in c["checks"]:
        if abs(r[k["out"]] - k["value"]) > 1e-9 * max(abs(k["value"]), 1e-12):
            bad.append(f"{k['id']}: value is {r[k['out']]:.8g}, certificate says {k['value']:.8g}")
        ok = r[k["out"]] <= k["limit"] * (1 + 1e-12) + 1e-15 if k["op"] == "<=" else r[k["out"]] >= k["limit"] * (1 - 1e-12) - 1e-15
        if not ok and k["status"] == "PASS":
            bad.append(f"{k['id']}: does not pass")
    return bad
