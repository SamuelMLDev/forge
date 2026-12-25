"""Foundation-model adapters. The model reads and proposes; it is never trusted for a number.

providers: none | openai (any OpenAI-compatible server) | anthropic | llamacpp (starts a local llama-server on a GGUF file)
"""
from __future__ import annotations
import json, os, re, shutil, socket, subprocess, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urlparse
from forge.core.runtime import digest
from forge.core.units import NUM_RE, parse_number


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

    def chat(self, system: str, user: str, max_tokens=None, schema=None) -> str:
        if not self.on: raise LLMError("no model is configured")
        key = digest([self.kind, self.cfg.get("model"), self.cfg.get("model_path"), system, user, schema])[:24]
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
        if schema and self.kind != "anthropic": body["response_format"] = dict(type="json_schema", json_schema=dict(name="answer", strict=True, schema=schema))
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


def _round(llm, prompt, context, question, options, order) -> int | None:
    letters = [chr(65 + i) for i in range(len(order))]
    t = llm.chat(prompt, f"{context}\n\n{question}\n" + "\n".join(f"{l}) {options[o]}" for l, o in zip(letters, order)) + '\n\nReply as JSON with the letter of the best option: {"answer": "' + "|".join(letters) + '"}', 24,
                 dict(type="object", properties=dict(answer=dict(type="string", enum=letters)), required=["answer"], additionalProperties=False))
    t = re.sub(r"<think>[\s\S]*?</think>", "", t)
    m = re.search(r'"answer"\s*:\s*"?([A-Z])\b', t) or re.fullmatch(r"\W*([A-Z])\W*", t.strip())
    return order[letters.index(m.group(1))] if m and m.group(1) in letters else None


def pick(llm: LLM, prompt: str, context: str, question: str, options: list[str]) -> int | None:
    """Multiple choice, asked twice with the options in opposite order. An answer counts only if both rounds agree.
    Two different real answers get a run-off between just those two, again in both orders.
    The last option must be the 'none of these' one; it comes back as None."""
    none = len(options) - 1
    ask = lambda o: _round(llm, prompt, context, question, options, o)
    every = list(range(len(options)))
    a, b = ask(every), ask(every[::-1])
    if a is None or b is None: return None
    if a != b and none not in (a, b) and len(options) > 3:
        a, b = ask([a, b, none]), ask([none, b, a])
    return a if a == b and a != none else None


def classify(llm: LLM, prompt: str, text: str, number: dict, choices: list[tuple]) -> tuple | None:
    """What is this number? FORGE found it and knows its unit, so the model can only name it, never alter it."""
    if not choices: return None
    i = pick(llm, prompt, f"Document:\n{text}", f"The document says: \"{number['sentence']}\"\nWhat does the value {number['raw']} describe in that sentence?", [c[-1] for c in choices[:20]] + ["none of these"])
    return None if i is None else choices[i]


def choose_model(llm: LLM, models: dict, text: str, prompt: str) -> str | None:
    ms = list(models.values())
    i = pick(llm, prompt, f"Document:\n{text}", "What has to be designed?", [f"{m.title} ({m.discipline})" for m in ms] + ["something else"])
    return None if i is None else ms[i].name


def propose_spec(llm: LLM, text: str, prompt: str) -> tuple[dict, list[str]]:
    """Asks the model to write a new design model as data. It must build, balance its units and take its numbers from the documents."""
    from forge.solvers.declared import build, tidy
    nums = [abs(parse_number(m.group())) for m in re.finditer(NUM_RE, text) if re.search(r"\d", m.group())]
    def check(s):
        s = tidy(s)
        build(s)
        notes = [f"{p['name']} = {p['value']} {p.get('unit','')} is an assumption by the language model, not a value from the documents" for p in s["parameters"] if p.get("value") is not None and not any(abs(abs(float(p["value"])) - n) <= 1e-9 * max(n, 1) for n in nums)]
        for c in s.get("constraints", []):
            if not any(abs(abs(float(c["value"])) - n) <= 1e-9 * max(n, 1) for n in nums): notes.append(f"limit {c['out']} {c['op']} {c['value']} was chosen by the language model")
        return s, notes
    ex = '{"title":"","parameters":[{"name":"F","unit":"N","value":100}],"variables":[{"name":"d","unit":"mm","lo":1,"hi":50,"step":0.5}],"equations":[{"name":"stress","unit":"MPa","expr":"4*F/(pi*d**2)"}],"constraints":[{"out":"stress","op":"<=","value":100,"unit":"MPa"}],"objective":"d"}'
    return llm.ask_json(prompt, f"Documents:\n{text}\n\nExample of the format:\n{ex}", check)
