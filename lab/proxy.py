"""Lab-only gateway between a harness and a small or rate-limited model, used the same way for the template and for our entry.

It fits long conversations into the model's window (shortening old tool results), paces calls under a free tier's
tokens-per-minute limit, retries malformed tool calls, and counts tokens. It never logs or stores message text.
Env: UPSTREAM, UPSTREAM_KEY, UPSTREAM_MODEL, WINDOW, MAX_OUT, TPM (0 = none), EFFORT, STATS, GATE_KEY, PORT."""
import hashlib, json, os, sys, threading, time, urllib.error, urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
E = os.environ.get
UP, KEY, MODEL = E("UPSTREAM", "http://127.0.0.1:8000/v1"), E("UPSTREAM_KEY", ""), E("UPSTREAM_MODEL", "local")
WINDOW, MAX_OUT, TPM = int(E("WINDOW", "32768")), int(E("MAX_OUT", "4096")), int(E("TPM", "0"))
lock, used, cut = threading.Lock(), deque(), {}
st = dict(calls=0, input=0, output=0, cached=0, seconds=0.0, shortened=0, malformed=0, limited=0, failed=0, dead="", tools=0, blank=0, cutoff=0, brief_cut=0, trace=[])
size = lambda x: int(len(x if isinstance(x, str) else json.dumps(x)) / 3.5) + 8


def save():
    if E("STATS"): open(E("STATS"), "w").write(json.dumps(st))


def flat(ms):
    """Plain text messages; pictures become a note because these models cannot see."""
    out = []
    for m in ms:
        m = dict(m)
        if isinstance(m.get("content"), list):
            m["content"] = "\n".join(p.get("text") or "[picture: this model cannot see images; extract text or geometry with code instead]" for p in m["content"])
        m.pop("reasoning_content", None); m.pop("reasoning", None); m.pop("annotations", None); m.pop("refusal", None)
        out.append(m)
    return out


def fit(ms, room):
    """Shortens the oldest tool results and long commands until the conversation fits. A cut stays cut, so the model's cached prefix survives."""
    key = lambda i, m: hashlib.sha1(f"{i}{m['role']}{m.get('content')}{m.get('tool_calls')}".encode()).hexdigest()
    keys = [key(i, m) for i, m in enumerate(ms)]
    def short(s, n): return s if len(s) <= n else s[: n * 2 // 3] + "\n[... shortened ...]\n" + s[-n // 3:]
    def apply(i, n):
        m = ms[i]
        if isinstance(m.get("content"), str) and i > 1: m["content"] = short(m["content"], n)
        if m.get("tool_calls"):
            m["tool_calls"] = json.loads(json.dumps(m["tool_calls"]))
            for t in m["tool_calls"]:
                try: a = json.loads(t["function"]["arguments"])
                except ValueError: a = {}
                t["function"]["arguments"] = json.dumps({k: short(v, n) if isinstance(v, str) else v for k, v in a.items()} if isinstance(a, dict) else {})
    for i, k in enumerate(keys):
        if k in cut: apply(i, cut[k])
    if sum(map(size, ms)) <= room: return ms
    for n, spare in ((600, 6), (200, 4), (80, 2)):
        for i in range(2, len(ms) - spare):
            if sum(map(size, ms)) <= room * .6: return ms
            cut[keys[i]] = n; apply(i, n); st["shortened"] += 1
    turns = [i for i, m in enumerate(ms) if m["role"] == "assistant" and i > 1]                # then whole old turns go, never the brief
    if len(turns) > 4:
        n = next((t for t in turns[:-3] if sum(map(size, ms[:2] + ms[t:])) <= room * .7), turns[-4]); st["dropped"] = st.get("dropped", 0) + 1; ms = ms[:2] + ms[n:]
    for i in range(len(ms) - 1, 0, -1):                       # still too long: the brief and the newest results give way last
        if sum(map(size, ms)) <= room: break
        st["brief_cut"] += i == 1; n = max(400, int((room - sum(map(size, ms)) + size(ms[i])) * 3)); ms[i]["content"] = short(ms[i].get("content") or "", n)
    return ms


def pace(n):
    if not TPM: return
    while True:
        with lock:
            now = time.time()
            while used and used[0][0] < now - 62: used.popleft()
            if sum(x[1] for x in used) + n <= TPM or not used: used.append([now, n]); return
            wait = used[0][0] + 62 - now
        time.sleep(max(.5, wait))


def ask(body):
    ms = flat(body["messages"]); tools = body.get("tools") or []
    out = min(int(body.get("max_completion_tokens") or body.get("max_tokens") or MAX_OUT), MAX_OUT)
    ms = fit(ms, WINDOW - out - size(tools) - 300)
    req = dict(model=MODEL, messages=ms, max_tokens=out, temperature=body.get("temperature", .3))
    for k in ("tools", "tool_choice", "response_format"):
        if body.get(k): req[k] = body[k]
    if E("EFFORT"): req["reasoning_effort"] = "low" if body.get("reasoning_effort") == "low" else E("EFFORT")
    n = sum(map(size, ms)) + size(tools) + out
    for go in range(8):
        pace(n); t = time.time()
        try:
            r = urllib.request.Request(UP + "/chat/completions", json.dumps(req).encode(), {"content-type": "application/json", "user-agent": "forge-lab/1", "authorization": "Bearer " + KEY})
            with urllib.request.urlopen(r, timeout=5400) as f: d = json.load(f)
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace"); low = text.lower()
            if e.code == 429:
                st["limited"] += 1; w = float(e.headers.get("retry-after") or 20); save()
                if "per day" in low or w > 900: st["dead"] = "daily quota used up"; save(); return 429, dict(error=dict(message="daily quota used up", type="rate_limit"))
                time.sleep(w + 1); continue
            if "parse" in low or "tool_use_failed" in low or "tool call" in low:
                st["malformed"] += 1; req["temperature"] = .5 + .1 * go
                if go >= 3: req["max_tokens"] = out
                if go < 5: continue
                return 200, dict(id="x", object="chat.completion", created=0, model=MODEL, choices=[dict(index=0, finish_reason="stop", message=dict(role="assistant", content=""))], usage=dict(prompt_tokens=0, completion_tokens=0, total_tokens=0))
            if "context" in low or "too large" in low or e.code == 413:
                ms = fit(ms, int(sum(map(size, ms)) * .7)); req["messages"] = ms; n = sum(map(size, ms)) + size(tools) + out; continue
            st["failed"] += 1; st["last_code"] = e.code; save()
            if e.code >= 500: time.sleep(5); continue
            return e.code, dict(error=dict(message=f"upstream error {e.code}"))
        except OSError as e:
            st["failed"] += 1; st["last_code"] = type(e).__name__; save(); time.sleep(10); continue
        u = d.get("usage") or {}; c = (d.get("choices") or [{}])[0].get("message") or {}
        st["calls"] += 1; st["input"] += u.get("prompt_tokens", 0); st["output"] += u.get("completion_tokens", 0)
        st["cached"] += (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0; st["seconds"] += time.time() - t
        f = (d.get("choices") or [{}])[0].get("finish_reason"); st["cutoff"] += f == "length"
        if len(st["trace"]) < 40: st["trace"].append([u.get("prompt_tokens", 0), u.get("completion_tokens", 0), len(c.get("tool_calls") or []), len(c.get("content") or "")])
        st["tools"] += len(c.get("tool_calls") or []); st["blank"] += not (c.get("content") or c.get("tool_calls")); save()
        return 200, d
    return 503, dict(error=dict(message="upstream kept failing"))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def put(self, code, d, kind="application/json"):
        b = d if isinstance(d, bytes) else json.dumps(d).encode()
        self.send_response(code); self.send_header("content-type", kind); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.put(200, dict(object="list", data=[dict(id=MODEL, object="model")]))
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if E("GATE_KEY") and self.headers.get("authorization") != "Bearer " + E("GATE_KEY"): return self.put(401, dict(error=dict(message="wrong key")))
        try: code, d = ask(body)
        except Exception as e: st["failed"] += 1; st["last_code"] = "gateway " + type(e).__name__; save(); code, d = 500, dict(error=dict(message=type(e).__name__))
        if code == 200 and body.get("stream"):
            c = d["choices"][0]; m = dict(c["message"])
            if m.get("tool_calls"): m["tool_calls"] = [dict(index=i, **{k: v for k, v in t.items() if k != "index"}) for i, t in enumerate(m["tool_calls"])]
            base = dict(id="x", object="chat.completion.chunk", created=0, model=MODEL)
            ev = [dict(base, choices=[dict(index=0, delta=m, finish_reason=None)]), dict(base, choices=[dict(index=0, delta={}, finish_reason=c["finish_reason"])], usage=d.get("usage"))]
            return self.put(200, "".join("data: " + json.dumps(x) + "\n\n" for x in ev).encode() + b"data: [DONE]\n\n", "text/event-stream")
        self.put(code, d)


if __name__ == "__main__": save(); ThreadingHTTPServer(("0.0.0.0", int(E("PORT", "4000"))), H).serve_forever()
