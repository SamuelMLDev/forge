"""Makes new calculation tools, tests them in a sandbox and keeps the ones that pass."""
from __future__ import annotations
import ast, json, os, random, resource, shutil, subprocess, sys, tempfile
from functools import lru_cache
from pathlib import Path
from forge.core.runtime import digest

SAFE_CALLS = {"abs", "min", "max", "sum", "range", "len", "float", "int", "round", "enumerate", "zip", "sorted"}
BANNED = (ast.Global, ast.Nonlocal, ast.With, ast.AsyncFunctionDef, ast.ClassDef, ast.Try, ast.Raise, ast.Lambda, ast.Delete)


class ToolRejected(ValueError):
    pass


def vet(code: str) -> str:
    """Allows plain arithmetic functions only. Returns the function name."""
    t = ast.parse(code)
    fns = [n for n in t.body if isinstance(n, ast.FunctionDef)]
    if len(fns) != 1: raise ToolRejected("a tool must be exactly one function")
    for n in t.body:
        if n is not fns[0] and not (isinstance(n, (ast.Import, ast.ImportFrom)) and ast.unparse(n) in ("import math", "from math import *", "from math import pi, sqrt")):
            raise ToolRejected(f"not allowed at top level: {ast.unparse(n)[:60]}")
    local = {a.arg for a in fns[0].args.args} | {n.id for n in ast.walk(t) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    for n in ast.walk(fns[0]):
        if isinstance(n, BANNED) or (isinstance(n, (ast.Import, ast.ImportFrom))): raise ToolRejected(f"not allowed: {type(n).__name__}")
        if isinstance(n, ast.Attribute) and not (isinstance(n.value, ast.Name) and n.value.id == "math" and not n.attr.startswith("_")): raise ToolRejected(f"not allowed: attribute {n.attr}")
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local | SAFE_CALLS | {"math", "pi", "sqrt"}: raise ToolRejected(f"unknown name {n.id}")
    return fns[0].name


@lru_cache(maxsize=1)
def _no_net() -> list[str]:
    if shutil.which("unshare"):
        try:
            if subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5).returncode == 0: return ["unshare", "-rn"]
        except (OSError, subprocess.TimeoutExpired): pass
    return []


def run_sandboxed(code: str, calls: list[dict], seconds=10, mb=256) -> list[float]:
    """Separate process, empty environment, empty folder, no network namespace where the system allows it, CPU, memory and file-size limits."""
    name = vet(code)
    main = f"\nimport json,sys,math\n_c=json.loads(sys.stdin.read())\nprint(json.dumps([{name}(**k) for k in _c]))\n"
    def lim():
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
        resource.setrlimit(resource.RLIMIT_AS, (mb << 20, mb << 20))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    with tempfile.TemporaryDirectory() as td:
        try:
            r = subprocess.run([*_no_net(), sys.executable, "-I", "-S", "-c", code + main], input=json.dumps(calls), capture_output=True, text=True, timeout=seconds + 5, cwd=td, env={"PATH": "/usr/bin:/bin"}, preexec_fn=lim)
        except subprocess.TimeoutExpired as e:
            raise ToolRejected("the tool ran too long") from e
    if r.returncode: raise ToolRejected("the tool failed: " + (r.stderr.strip().splitlines() or [f"exit code {r.returncode}"])[-1])
    return json.loads(r.stdout)


def accept(code: str, cases: list[tuple[dict, float]], rel=1e-9) -> dict:
    """A tool is accepted only when it reproduces every test case."""
    got = run_sandboxed(code, [c for c, _ in cases])
    for (c, want), g in zip(cases, got):
        if not isinstance(g, (int, float)) or abs(g - want) > rel * max(abs(want), 1e-300): raise ToolRejected(f"wrong answer for {c}: got {g}, expected {want}")
    return dict(name=vet(code), code=code, tests=len(cases), sha=digest(code))


def from_equation(eq: str, solved: dict) -> dict:
    """Writes a function for a compound equation and tests it at random points against a step-by-step solution of the chain."""
    import sympy as sp
    from sympy.printing.pycode import pycode
    from forge.solvers.formulas import C
    lhs, rhs = eq.split(" = ")
    loc = {k: sp.Symbol(k, positive=True) for k in C}
    e = sp.sympify(rhs, locals=loc)
    args = sorted(str(s) for s in e.free_symbols)
    code = f"import math\ndef {lhs}_from_{'_'.join(args)}({', '.join(args)}):\n    return {pycode(e)}\n"
    rng, cases = random.Random(3), []
    for _ in range(25):
        v = {a: rng.uniform(.1, 10) for a in args}
        env = dict(v)
        for s in solved["steps"]:                                        # the original steps are the reference, not the simplified equation
            env[s["quantity"]] = float(sp.sympify(s["expr"], locals=loc).subs({loc[i]: env[i] for i in s["inputs"]}))
        cases.append((v, env[lhs]))
    return dict(accept(code, cases), equation=eq, inputs=args, output=lhs)


class Library:
    """Validated methods and lessons from permitted work. Holds equations and counts only, never task text or values."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.d = json.loads(self.path.read_text()) if self.path.exists() else {"tools": {}, "lessons": {}}

    def equations(self): return [(t["name"], t["equation"]) for t in self.d["tools"].values() if t.get("equation")]

    def add_tool(self, t): self.d["tools"].setdefault(t["sha"][:16], t)

    def lesson(self, model, kind):
        k = f"{model}:{kind}"
        self.d["lessons"][k] = self.d["lessons"].get(k, 0) + 1

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, indent=1))
        os.replace(tmp, self.path)
