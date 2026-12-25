"""Checks keys, quotas, model speed and task sizes. Prints numbers and names only: no key, no task text."""
import json, os, re, time, urllib.request, urllib.error
def call(url, body=None, h=None, t=300):
    r = urllib.request.Request(url, json.dumps(body).encode() if body else None, {"content-type": "application/json", "user-agent": "forge-lab/1", **(h or {})}); t0 = time.time()
    try:
        with urllib.request.urlopen(r, timeout=t) as f: return f.status, json.loads(f.read()), dict(f.headers), time.time() - t0
    except urllib.error.HTTPError as e: return e.code, e.read().decode(errors="replace")[:300], dict(e.headers), time.time() - t0
    except Exception as e: return 0, str(e)[:200], {}, time.time() - t0
out = []; say = lambda *a: (print(*a), out.append(" ".join(map(str, a))))
k = os.environ.get("GROQ_API_KEY", ""); h = {"authorization": "Bearer " + k}; say("groq key present", bool(k))
if k:
    s, d, _, _ = call("https://api.groq.com/openai/v1/models", None, h); say("groq models", s, sorted(m["id"] for m in d["data"]) if s == 200 else d)
    for m in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b"):
        s, d, hd, dt = call("https://api.groq.com/openai/v1/chat/completions", dict(model=m, messages=[dict(role="user", content="What is 17*23?")], max_completion_tokens=300), h)
        say(m, s, f"{dt:.1f}s", {a: b for a, b in hd.items() if "ratelimit" in a.lower()}, d.get("usage") if s == 200 else d)
t = os.environ.get("HF_TOKEN", ""); say("hf token present", bool(t))
if t:
    a = {"authorization": "Bearer " + t}
    for q in ("unsloth",):
        s, d, _, _ = call(f"https://huggingface.co/api/models?author={q}&search=GGUF&sort=lastModified&limit=300", None, a)
        if s == 200: say("small or sparse GGUF models", [m["id"].split("/")[1] for m in d if re.search(r"A\d+(\.\d)?B|E\dB|-(2|4|8|9|12)B|20b", m["id"], re.I)][:70])
    from huggingface_hub import HfApi, snapshot_download
    r = "google/physical-engineerings-last-exam"
    fs = [(f.path, f.size) for f in HfApi(token=t).list_repo_tree(r, repo_type="dataset", recursive=True) if hasattr(f, "size")]
    p = snapshot_download(r, repo_type="dataset", allow_patterns=["tasks/*/instruction.md", "tasks/*/task.toml"], local_dir="/tmp/sizes", token=t)
    import tomllib
    for d in sorted(os.listdir("/tmp/sizes/tasks")):
        n = sum(s for f, s in fs if f.startswith(f"tasks/{d}/") and "/tests/" not in f and "/solution/" not in f); c = tomllib.load(open(f"/tmp/sizes/tasks/{d}/task.toml", "rb")); e = c.get("environment", {})
        say(d, "| brief chars", os.path.getsize(f"/tmp/sizes/tasks/{d}/instruction.md"), "| input MB", round(n / 1e6, 1), "| cpus", e.get("cpus"), "mem", e.get("memory_mb") or e.get("memory"), "| apps", bool(e.get("mcp_servers") or c.get("mcp_servers")), "| timeout", c.get("agent", {}).get("timeout_sec"))
    __import__("shutil").rmtree("/tmp/sizes")
for i in range(0, len(out), 6): print("::notice::" + "%0A".join(out[i:i+6]).replace("\n", " ")[:4000])
