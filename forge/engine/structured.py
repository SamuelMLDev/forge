"""Open-ended tasks that ask for an answer in a given JSON format.

Two routes. If the answer is numbers, the language model writes a program that works them out and tests them; FORGE runs it in a
sandbox and sends back any error. If the answer is itself code, the model writes it and FORGE checks that it compiles.
Nothing here knows about any particular task. A result is a checked draft: FORGE verifies format, execution and syntax, not the physics."""
from __future__ import annotations
import ast, json, re, resource, shutil, subprocess, sys, tempfile
from pathlib import Path
from forge.models.llm import LLM, LLMError
from forge.models.toolsmith import _no_net

CODE = re.compile(r"\b(code|verilog|implementation|function|program|source|script)\b", re.I)
BANNED = {"os", "subprocess", "socket", "shutil", "ctypes", "multiprocessing", "urllib", "requests", "http", "importlib", "pathlib", "signal", "threading", "pickle"}


def resolve_ref(schema: dict, root: dict) -> dict:
    while "$ref" in schema: schema = root["$defs"][schema["$ref"].split("/")[-1]]
    return schema


def problems(v, schema: dict, root: dict, at="answer") -> list[str]:
    """Small JSON-schema check: types, required fields, choices and array items."""
    s = resolve_ref(schema, root)
    if "anyOf" in s:
        tries = [problems(v, o, root, at) for o in s["anyOf"]]
        return min(tries, key=len)
    if "enum" in s and v not in s["enum"]: return [f"{at} must be one of {s['enum']}"]
    if "const" in s and v != s["const"]: return [f"{at} must be {s['const']}"]
    t = s.get("type")
    ok = {"object": dict, "array": list, "string": str, "number": (int, float), "integer": int, "boolean": bool, "null": type(None)}
    if t in ok and (not isinstance(v, ok[t]) or t in ("number", "integer") and isinstance(v, bool)):
        if t == "integer" and isinstance(v, float) and v.is_integer(): return []
        return [f"{at} must be {t}, got {type(v).__name__}"]
    out = []
    if t == "number" and v != v or v in (float("inf"), float("-inf")): return [f"{at} is not a finite number"]
    if t == "object":
        for k in s.get("required", []):
            if k not in v: out.append(f"{at}.{k} is missing")
        for k, d in s.get("properties", {}).items():
            if k in v: out += problems(v[k], d, root, f"{at}.{k}")
        if isinstance(s.get("additionalProperties"), dict):
            for k in v:
                if k not in s.get("properties", {}): out += problems(v[k], s["additionalProperties"], root, f"{at}.{k}")
    if t == "array":
        if s.get("minItems") and len(v) < s["minItems"]: out.append(f"{at} needs at least {s['minItems']} items")
        if s.get("maxItems") and len(v) > s["maxItems"]: out.append(f"{at} may have at most {s['maxItems']} items")
        if "items" in s:
            for i, x in enumerate(v):
                out += problems(x, s["items"], root, f"{at}[{i}]")
                if len(out) > 8: break
    return out


def outline(schema, root, pad="") -> str:
    s = resolve_ref(schema, root)
    if "anyOf" in s: s = resolve_ref(next((o for o in s["anyOf"] if o.get("type") != "null"), s["anyOf"][0]), root)
    if s.get("type") == "object" and s.get("properties"):
        return "{\n" + "".join(f"{pad}  \"{k}\": {outline(d, root, pad + '  ')}{'  # ' + d['description'] if d.get('description') else ''}\n" for k, d in s["properties"].items()) + pad + "}"
    if s.get("type") == "array": return "[" + outline(s.get("items", {}), root, pad) + ", ...]"
    return str(s.get("type", "any"))


def code_fields(schema, root, path=()):
    s = resolve_ref(schema, root)
    for k, d in s.get("properties", {}).items():
        r = resolve_ref(d, root)
        if r.get("properties"): yield from code_fields(d, root, path + (k,))
        elif r.get("type") == "string" and not re.search(r"reason|explan|strateg|descri", k, re.I) and (CODE.search(k.replace("_", " ")) or CODE.search(d.get("description", ""))): yield path + (k,)


def run_program(code: str, seconds=90, mb=900):
    """Runs a model-written program: own process, empty folder, no network namespace where possible, CPU, memory and file limits, no system modules."""
    for n in ast.walk(ast.parse(code)):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
        if bad := [x for x in names if x.split(".")[0] in BANNED]: raise ValueError(f"module {bad[0]} is not available; use only the standard maths modules, numpy and scipy")
        if isinstance(n, ast.Name) and n.id in ("__import__", "eval", "exec", "input"): raise ValueError(f"{n.id} is not allowed")
    def lim():
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds)); resource.setrlimit(resource.RLIMIT_DATA, (mb << 20, mb << 20)); resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "program.py").write_text(code)
        try: r = subprocess.run([*_no_net(), sys.executable, "-I", "program.py"], cwd=td, capture_output=True, text=True, timeout=seconds * 2, preexec_fn=lim, env={"PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
        except subprocess.TimeoutExpired: raise ValueError(f"the program ran longer than {seconds} s") from None
    if r.returncode: raise ValueError("the program stopped with: " + "\n".join(r.stderr.strip().splitlines()[-4:])[-600:])
    return r.stdout


def last_json(t: str):
    dec, best = json.JSONDecoder(), None
    i = t.find("{")
    while i >= 0:
        try: v, n = dec.raw_decode(t, i)
        except ValueError: i = t.find("{", i + 1); continue
        best = v; i = t.find("{", n)
    if best is None: raise ValueError("no JSON object was printed")
    return best


def unfence(s: str) -> str:
    m = re.search(r"```[\w+]*\n([\s\S]*?)```", s)
    return (m.group(1) if m else s).strip("\n") + "\n"


def syntax_error(code: str) -> str | None:
    if re.search(r"\bmodule\s+\w+", code) and shutil.which("iverilog"):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.sv"; f.write_text(code)
            r = subprocess.run(["iverilog", "-g2012", "-t", "null", str(f)], capture_output=True, text=True, timeout=60)
            return r.stderr.replace(str(f), "code")[:600] if r.returncode else None
    if re.search(r"^\s*(def|import|from)\s", code, re.M) and not re.search(r"#include|;\s*$", code, re.M):
        try: ast.parse(code)
        except SyntaxError as e: return f"line {e.lineno}: {e.msg}: {(e.text or '').strip()}"
    return None


def fit(prompt: str, limit: int) -> tuple[str, bool]:
    if len(prompt) <= limit: return prompt, False
    return prompt[: int(limit * .6)] + "\n\n[... part of the task text was left out because it is too long ...]\n\n" + prompt[-int(limit * .4):], True


class Structured:
    def __init__(self, llm: LLM, log=lambda *a, **k: None, limit=30000):
        self.llm, self.log, self.limit = llm, log, limit

    def _json(self, prompt, schema, tokens):
        """Asks with the format enforced by the server; if the server rejects the format, asks for plain JSON."""
        sysm = "You are an expert engineer. Reply with one JSON object in the required format and nothing else."
        try: return last_json(self.llm.chat(sysm, prompt, tokens, schema))
        except LLMError as e:
            if "400" not in str(e) and "500" not in str(e): raise
            return last_json(self.llm.chat(sysm, prompt, tokens))

    def _split(self, schema):
        """The free-text 'reasoning' field is written separately, so it cannot use up the space the answer needs."""
        s = json.loads(json.dumps(schema)); has = "reasoning" in s.get("properties", {})
        if has: s["properties"].pop("reasoning"); s["required"] = [r for r in s.get("required", []) if r != "reasoning"]
        return s, has

    def think(self, prompt):
        return re.sub(r"</?think>", "", self.llm.chat("You are an expert engineer.", prompt + "\n\nFirst work out how to solve this. Be brief: state the method and the key equations or steps. Do not write the final answer yet.", 700)).strip()

    def plain(self, prompt, schema) -> dict:
        """The model on its own: think, then answer. Used for comparison and as the last resort."""
        prompt, _ = fit(prompt, self.limit)
        s, has = self._split(schema)
        idea = self.think(prompt)
        a = self._json(f"{prompt}\n\nYour notes:\n{idea}\n\nNow give the final answer in this format:\n{outline(s, schema)}", s, 2600)
        return {"reasoning": idea, **a} if has else a

    def solve(self, prompt, schema, tries=3) -> tuple[dict | None, dict]:
        full = prompt
        prompt, cut = fit(prompt, self.limit)
        s, has = self._split(schema)
        info = dict(route="", attempts=[], shortened=cut)
        code = list(code_fields(s, schema))
        idea = self.think(prompt)
        info["route"] = "write code, check syntax" if code else "write a program, run it"
        ans = (self._code if code else self._program)(prompt, idea, s, schema, code, tries, info)
        if ans is None:
            info["route"] += "; fell back to a direct answer"
            try: ans = self._json(f"{prompt}\n\nYour notes:\n{idea}\n\nNow give the final answer in this format:\n{outline(s, schema)}", s, 2600)
            except (LLMError, ValueError) as e: info["attempts"].append(str(e)[:300]); return None, info
        bad = problems(ans, s, schema)
        info["format_problems"] = bad[:6]
        return ({"reasoning": idea, **ans} if has else ans), info

    def _program(self, prompt, idea, s, root, _, tries, info):
        ask = (f"{prompt}\n\nYour notes:\n{idea}\n\nWrite one complete Python 3 program that works out the answer by calculation or search. numpy and scipy are installed. No files, no input, no plots. "
               f"Put every requirement from the task into the program as a test; keep searching until all tests pass. At the end print exactly one JSON object with json.dumps, in this format:\n{outline(s, root)}\nReply with the program only, inside ```python fences.")
        note = ""
        for i in range(tries):
            t = self.llm.chat("You are an expert engineer who writes correct, short Python programs.", ask + note, 2000)
            code = unfence(re.sub(r"<think>[\s\S]*?</think>", "", t))
            try:
                a = last_json(run_program(code))
                bad = problems(a, s, root)
                if bad: raise ValueError("the printed JSON has the wrong format: " + "; ".join(bad[:4]))
                info["attempts"].append("ran and matched the format"); return a
            except (ValueError, SyntaxError, RecursionError) as e:
                info["attempts"].append(str(e)[:300]); self.log("program_failed", attempt=i + 1, error=str(e)[:160])
                note = f"\n\nYour last program:\n```python\n{code[:5000]}\n```\nIt failed: {str(e)[:600]}\nReply with a corrected complete program."
        return None

    def _code(self, prompt, idea, s, root, paths, tries, info):
        note, best = "", None
        for i in range(tries):
            try: a = self._json(f"{prompt}\n\nYour notes:\n{idea}{note}\n\nGive the final answer in this format:\n{outline(s, root)}", s, 2800)
            except (LLMError, ValueError) as e:
                info["attempts"].append(str(e)[:300]); note = "\n\nYour last reply was cut off or was not valid JSON. Keep the code shorter."; continue
            errs = []
            for p in paths:
                d = a
                try:
                    for k in p[:-1]: d = d[k]
                    d[p[-1]] = unfence(d[p[-1]])
                    if e := syntax_error(d[p[-1]]): errs.append(f"{'.'.join(p)}: {e}")
                except (KeyError, TypeError): errs.append(f"{'.'.join(p)} is missing")
            best = a
            info["attempts"].append("; ".join(errs)[:300] or "compiles or was accepted")
            if not errs: return a
            last = json.dumps(a)[:5000]
            note = f"\n\nYour last answer was:\n{last}\nThe compiler reported:\n{chr(10).join(errs)[:900]}\nCorrect this."
        return best
