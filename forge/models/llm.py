"""Foundation-model adapters. The model reads and proposes; it is never trusted for a number.

providers: none | openai (any OpenAI-compatible server) | anthropic | llamacpp (starts a local llama-server on a GGUF file)
"""
from __future__ import annotations
import json, os, re, shutil, socket, subprocess, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urlparse
from forge.core.runtime import digest
from forge.core.units import NUM_RE, dim, parse_number, to_si


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, cfg: dict | None, log=None, cache_dir: Path | None = None):
        self.cfg, self.log = cfg or {"provider": "none"}, log or (lambda *a, **k: None)
        self.kind, self.proc, self.cache = self.cfg.get("provider", "none"), None, cache_dir
        self.used = dict(calls=0, cached=0, prompt_tokens=0, completion_tokens=0, seconds=0.0)
        self.base = self.cfg.get("base_url", "").rstrip("/")

    @property
    def on(self): return self.kind != "none"

    @property
    def host(self): return "127.0.0.1" if self.kind == "llamacpp" else urlparse(self.base or "https://api.anthropic.com").hostname

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        exe, gguf = shutil.which(self.cfg.get("binary", "llama-server")), self.cfg.get("model_path", "")
        if not exe or not Path(gguf).exists():
            raise LLMError("llama-server or the model file was not found")
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        self.base = f"http://127.0.0.1:{port}/v1"
        self.proc = subprocess.Popen([exe, "-m", gguf, "--port", str(port), "--host", "127.0.0.1", "-t", str(self.cfg.get("threads", 2)), "-c", str(self.cfg.get("context", 8192))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(240):
            if self.proc.poll() is not None: raise LLMError("the local model server stopped while loading")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2); return
            except (urllib.error.URLError, OSError):
                time.sleep(.5)
        raise LLMError("the local model server did not become ready")

    def release(self):
        """Frees the model's memory before heavy simulation."""
        if self.proc:
            self.proc.terminate()
            try: self.proc.wait(10)
            except subprocess.TimeoutExpired: self.proc.kill()
            self.proc = None

    def chat(self, system: str, user: str, max_tokens=None) -> str:
        if not self.on: raise LLMError("no model is configured")
        key = digest([self.kind, self.cfg.get("model"), self.cfg.get("model_path"), system, user])[:24]
        f = self.cache / f"{key}.txt" if self.cache else None
        if f and f.exists():
            self.used["cached"] += 1
            return f.read_text()
        if self.kind == "llamacpp": self._start()
        mt, t0 = max_tokens or self.cfg.get("max_tokens", 1500), time.time()
        hd = {"content-type": "application/json"}
        tok = os.environ.get(self.cfg.get("api_key_env", ""), "")
        if self.kind == "anthropic":
            url = (self.base or "https://api.anthropic.com") + "/v1/messages"
            hd |= {"x-api-key": tok, "anthropic-version": "2023-06-01"}
            body = dict(model=self.cfg["model"], max_tokens=mt, system=system, messages=[dict(role="user", content=user)])
        else:
            url = self.base + "/chat/completions"
            if tok: hd["authorization"] = f"Bearer {tok}"
            body = dict(model=self.cfg.get("model", "local"), max_tokens=mt, temperature=0, messages=[dict(role="system", content=system), dict(role="user", content=user)], **self.cfg.get("extra", {}))
        d = last = None
        for a in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), hd), timeout=self.cfg.get("timeout", 900)) as r:
                    d = json.loads(r.read())
                break
            except (urllib.error.URLError, OSError, ValueError) as e:
                last = e
                if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429:
                    break                                                # a bad request will not improve by repeating it
                time.sleep(2 ** a)
        if d is None:
            raise LLMError(f"model call failed: {last}")
        u = d.get("usage", {})
        text = "".join(b.get("text", "") for b in d["content"]) if self.kind == "anthropic" else d["choices"][0]["message"]["content"] or ""
        self.used["calls"] += 1
        self.used["prompt_tokens"] += u.get("prompt_tokens", u.get("input_tokens", 0))
        self.used["completion_tokens"] += u.get("completion_tokens", u.get("output_tokens", 0))
        self.used["seconds"] = round(self.used["seconds"] + time.time() - t0, 2)
        if f: f.write_text(text)
        return text

    def ask_json(self, system, user, check, tries=3):
        """Asks for JSON and sends validation errors back until `check` accepts it."""
        note = ""
        for i in range(tries):
            t = self.chat(system + "\nReply with one JSON object and nothing else.", user + note)
            t = re.sub(r"<think>[\s\S]*?</think>", "", t)
            m = re.search(r"\{[\s\S]*\}", t)
            try:
                return check(json.loads(m.group() if m else t))
            except Exception as e:                                       # noqa: BLE001 - every failure goes back to the model
                note = f"\n\nYour last reply was rejected: {type(e).__name__}: {e}\nCorrect it. (attempt {i + 2})"
                self.log("model_reply_rejected", reason=str(e)[:160])
        raise LLMError("the model did not produce a valid answer")


_ws = lambda s: re.sub(r"\s+", " ", s).strip().lower()


def grounded(item: dict, text: str, unit: str) -> float:
    """A value from the model is accepted only when its quote is in the documents and contains that very number and a matching unit."""
    q = _ws(item["quote"])
    if len(q) < 3 or q not in _ws(text): raise ValueError(f"quote is not in the documents: {item['quote']!r}")
    v = float(item["number"])
    if not any(abs(parse_number(m.group()) - v) <= 1e-9 * max(abs(v), 1) for m in re.finditer(NUM_RE, item["quote"]) if re.search(r"\d", m.group())):
        raise ValueError(f"number {v} is not in the quote")
    u = item.get("unit", "")
    if dim(u) != dim(unit): raise ValueError(f"unit {u!r} cannot measure this quantity (expected something like {unit!r})")
    si = to_si(v, u)
    if dim(unit) != "1":                                                 # read the quote ourselves: "6 mm" must not be accepted as 6 m
        from forge.knowledge.understand import quantities
        if not any(k.dim == dim(unit) and abs(k.value - si) <= 1e-6 * max(abs(si), 1e-12) for k in quantities(item["quote"])): raise ValueError(f"the quote does not say {v} {u}")
    return si


class Spare:
    """Counts how often each value occurs in the documents, so one number cannot be used for two inputs."""

    def __init__(self, text, evidence):
        from forge.knowledge.understand import quantities, sentences
        self.q = [(k.dim, k.value) for s in sentences(text) for k in quantities(s)]
        for e in evidence:
            if isinstance(e["value"], float): self.take(None, e["value"])

    def take(self, d, v) -> bool:
        k = next((k for k in self.q if (d is None or k[0] == d) and abs(k[1] - v) <= 1e-6 * max(abs(v), 1e-12)), None)
        if k: self.q.remove(k)
        return k is not None


def _collect(llm, prompt, user, key, accept):
    """Good items are kept even if the model never gets every item right."""
    best = []
    def check(d):
        nonlocal best
        out, errs = [], []
        accept.reset()
        for it in d[key]:
            try:
                r = accept(it)
                if r: out.append(r)
            except (ValueError, KeyError, TypeError) as e: errs.append(f"{it}: {e}")
        if len(out) >= len(best): best = out
        if errs: raise ValueError("; ".join(errs[:4]))
        return out
    try: return llm.ask_json(prompt, user, check)
    except LLMError:
        if best: return best
        raise


def fill_missing(llm: LLM, model, text: str, slots: list[dict], prompt: str, evidence=()) -> list[dict]:
    want = {s["slot"]: s["unit"] for s in slots if not s.get("options")}
    enums = {s["slot"]: s["options"] for s in slots if s.get("options")}
    class A:
        def reset(self): self.spare = Spare(text, evidence)
        def __call__(self, it):
            n = it["slot"]
            if n in enums:
                if it.get("choice") not in enums[n]: raise ValueError(f"choice must be one of {enums[n]}")
                if len(_ws(it["quote"])) < 3 or _ws(it["quote"]) not in _ws(text): raise ValueError("quote is not in the documents")
                return dict(slot=n, choice=it["choice"], quote=it["quote"])
            if n not in want: return None
            v = grounded(it, text, want[n])
            if dim(want[n]) != "1" and not self.spare.take(dim(want[n]), v): raise ValueError("that number is already used for another input")
            return dict(slot=n, value=v, quote=it["quote"])
    lines = "\n".join(f"- {s['slot']}: {s['text']}" + (f" (choose one of: {', '.join(s['options'])})" if s.get("options") else f" [{s['unit']}]") for s in slots)
    ex = '{"values":[{"slot":"","number":0,"unit":"","quote":"exact words from the documents"}' + (',{"slot":"","choice":"","quote":"exact words"}' if enums else "") + "]}"
    return _collect(llm, prompt, f"Problem type: {model.title}\nInputs to find:\n{lines}\n\nDocuments:\n{text}\n\nJSON: {ex}. Copy each quote word for word. Use each number once. Leave out anything the documents do not state.", "values", A())


def map_requirements(llm: LLM, model, text: str, reqs: list[dict], prompt: str) -> list[dict]:
    outs = {o.name: (o.unit, (o.aliases or [o.name])[0]) for o in model.outs} | {v.name: (v.unit, v.desc) for v in model.vars if not v.choices}
    class A:
        def reset(self): pass
        def __call__(self, it):
            if it["out"] not in outs or it["op"] not in ("<=", ">="): raise ValueError("unknown quantity or operator")
            return dict(out=it["out"], op=it["op"], value=grounded(it, text, outs[it["out"]][0]), ref=None, factor=None, source=f"read by the language model: \"{it['quote']}\"", kind="user", raw=it["quote"], quote=it["quote"])
    return _collect(llm, prompt, "Quantities that can be limited:\n" + "\n".join(f"- {k}: {d} [{u or 'no unit'}]" for k, (u, d) in outs.items()) + "\n\nStatements:\n" + "\n".join("- " + r["text"] for r in reqs) + "\n\nWhich statements set a limit on one of these quantities? <= means the value may not be larger, >= means it may not be smaller. JSON: {\"limits\":[{\"out\":\"\",\"op\":\"<=\",\"number\":0,\"unit\":\"\",\"quote\":\"exact words\"}]}. Statements about loads, sizes that are given, or materials are not limits: leave them out.", "limits", A())


def choose_model(llm: LLM, models: dict, text: str, prompt: str) -> str | None:
    def check(d):
        if d["model"] not in models and d["model"] != "none": raise ValueError("unknown model name")
        return None if d["model"] == "none" else d["model"]
    return llm.ask_json(prompt, "Design models:\n" + "\n".join(f"- {m.name}: {m.title}" for m in models.values()) + f"\n- none\n\nDocuments:\n{text}\n\nJSON: {{\"model\":\"\"}}", check)


def propose_spec(llm: LLM, text: str, prompt: str) -> tuple[dict, list[str]]:
    """Asks the model to write a new design model as data. It must build, balance its units and take its numbers from the documents."""
    from forge.solvers.declared import build
    nums = [abs(parse_number(m.group())) for m in re.finditer(NUM_RE, text) if re.search(r"\d", m.group())]
    def check(s):
        build(s)
        notes = [f"{p['name']} = {p['value']} {p.get('unit','')} is an assumption by the language model, not a value from the documents" for p in s["parameters"] if p.get("value") is not None and not any(abs(abs(float(p["value"])) - n) <= 1e-9 * max(n, 1) for n in nums)]
        for c in s.get("constraints", []):
            if not any(abs(abs(float(c["value"])) - n) <= 1e-9 * max(n, 1) for n in nums): notes.append(f"limit {c['out']} {c['op']} {c['value']} was chosen by the language model")
        return s, notes
    ex = '{"title":"","parameters":[{"name":"F","unit":"N","value":100}],"variables":[{"name":"d","unit":"mm","lo":1,"hi":50,"step":0.5}],"equations":[{"name":"stress","unit":"MPa","expr":"4*F/(pi*d**2)"}],"constraints":[{"out":"stress","op":"<=","value":100,"unit":"MPa"}],"objective":"d"}'
    return llm.ask_json(prompt, f"Documents:\n{text}\n\nExample of the format:\n{ex}", check)
