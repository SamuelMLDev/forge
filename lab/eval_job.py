"""Runs one practice task with the official evaluator inside a GitHub job. Only numbers leave the job, plus the official artifacts of our entry.

usage: eval_job.py TASK VARIANT MODEL MINUTES [FORGE_OFF]     VARIANT: ours | template | plan-verify
The agent time limit is lowered in the downloaded copy of the task, equally for every variant; the entry itself is not changed."""
import json, os, re, secrets, shutil, subprocess, sys, time, tomllib, urllib.request
from pathlib import Path
task, variant, model, minutes = sys.argv[1:5]; off = sys.argv[5] if len(sys.argv) > 5 else ""
ROOT, W, PLE = Path(__file__).resolve().parents[1], Path("/tmp/run"), Path("/tmp/ple"); W.mkdir(exist_ok=True)
say = lambda *a, k="notice": print(f"::{k}::" + " ".join(map(str, a)).replace("\n", " ")[:3000], flush=True)
sys.excepthook = lambda t, v, b: say(f"{t.__name__} at line {b.tb_lineno}", k="error")          # never the message: it could hold task text
LOCAL = dict(json.load(open(ROOT / "lab/models.json")))
m = LOCAL[model]; quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); hf = os.environ.get("HF_TOKEN", "")
key = secrets.token_hex(16); stats = W / "stats.json"

# --- model
env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "GROQ_API_KEY")}
penv = env | dict(STATS=str(stats), GATE_KEY=key, UPSTREAM_MODEL=m["id"], WINDOW=str(m["window"]), MAX_OUT=str(m["max_out"]), TPM=str(m.get("tpm", 0)), EFFORT=m.get("effort", ""))
if m["kind"] == "groq": penv |= dict(UPSTREAM="https://api.groq.com/openai/v1", UPSTREAM_KEY=os.environ["GROQ_API_KEY"])
else:
    subprocess.run(["curl", "-sfL", "--retry", "4", "-o", "/tmp/m.gguf", "-H", "authorization: Bearer " + hf, f"https://huggingface.co/{m['repo']}/resolve/main/{m['file']}"], check=True)
    srv = subprocess.Popen([os.environ["LLAMA"], "-m", "/tmp/m.gguf", "-c", str(m["window"]), "-np", "1", "-t", "4", "--port", "8000", "--jinja", "--no-webui", "--log-disable", *m.get("args", [])], env=env, **quiet)
    for _ in range(600):
        try: urllib.request.urlopen("http://127.0.0.1:8000/health"); break
        except Exception: time.sleep(1)
        if srv.poll() is not None: say("model server stopped", srv.returncode, k="error"); sys.exit(1)
subprocess.Popen([sys.executable, str(ROOT / "lab/proxy.py")], env=penv, **quiet)

# --- task folder, with the shorter time limit
from huggingface_hub import snapshot_download
sys.path.insert(0, str(PLE)); dev = (PLE / "eval/dev_set.yaml").read_text(); rev = re.search(r"tasks_revision: (\w+)", dev).group(1)
tdir = Path("/tmp/tasks"); snapshot_download("google/physical-engineerings-last-exam", repo_type="dataset", revision=rev, allow_patterns=[f"tasks/{task}/**"], local_dir=str(tdir), token=hf)
from importlib import import_module
f = tdir / "tasks" / task / "task.toml"; s = f.read_text(); full = tomllib.loads(s)["agent"]["timeout_sec"]; limit = min(full, float(minutes) * 60)
new = re.sub(r"(?ms)(^\[agent\]\s*$.*?^\s*timeout_sec\s*=\s*)[\d.]+", rf"\g<1>{limit}", s, count=1); assert tomllib.loads(new)["agent"]["timeout_sec"] == limit; f.write_text(new)

# --- entry copy pointing at the lab model
src = ROOT / "ple_entry" if variant == "ours" else PLE / "sample_submissions" / {"template": "minimal"}.get(variant, variant)
entry = W / "entry"; shutil.copytree(src, entry, ignore=shutil.ignore_patterns("artifacts", ".venv", "tests"))
y = (entry / "submission.yaml").read_text(); y = re.sub(r"(?m)^model_api:.*$", f"model_api: openai-compatible/{m['id']}\nmodel_base_url: https://llm.example.org/v1", y); y = re.sub(r'FORGE_OFF: ".*"', f'FORGE_OFF: "{off}"', y); (entry / "submission.yaml").write_text(y)
g = lambda *a: subprocess.run(["git", "-c", "user.name=lab", "-c", "user.email=lab@lab", *a], cwd=entry, check=True, **quiet)
g("init", "-q"); g("add", "-A"); g("commit", "-qm", "lab copy")
ef = W / "run.env"; ef.write_text(f"MODEL_API_KEY={key}\nHF_TOKEN={hf}\nJUDGE_BASE_URL=http://localhost:4000/v1\nJUDGE_API_KEY={key}\nJUDGE_MODEL={m['id']}\n")

# --- run
t0 = time.time()
with open(W / "log.txt", "w") as log:
    rc = subprocess.run(["uv", "run", "python", "eval/run.py", str(entry), "--tasks", task, "--trials", "1", "--attempts", "1", "--tasks-dir", str(tdir / "tasks"), "--env-file", str(ef), "--model-base-url", "http://localhost:4000/v1", "--out", str(W / "out")], cwd=PLE, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
st = json.loads(stats.read_text()); r = {}
try: r = json.loads((W / "out/results.json").read_text())["tasks"][0]
except (OSError, ValueError, KeyError, IndexError): pass
rec = dict(task=task, variant=variant, model=model, off=off, minutes=float(minutes), commit=os.environ.get("GITHUB_SHA", "")[:9], score=r.get("score"), reward=r.get("reward"), measured=r.get("measured"), kind=r.get("kind"), run_seconds=round(time.time() - t0), agent_seconds=r.get("seconds"), rc=rc, tokens=r.get("tokens"), gateway={k: round(v) if isinstance(v, float) else v for k, v in st.items()})
# harness' own numbers-only progress lines, if any (feature effects, grader-twin prediction)
txt = "\n".join(p.read_text(errors="replace") for p in (W / "out").rglob("*") if p.is_file() and p.suffix in (".log", ".txt", ".jsonl", ".json") and p.stat().st_size < 3e7) if (W / "out").exists() else ""
rec["harness"] = [json.loads(x.replace('\\"', '"')) for x in dict.fromkeys(re.findall(r'LAB(\{(?:[^{}]|\{[^{}]*\})*\})', txt))][:12]
if r.get("status") and not r.get("measured"): rec["status"] = re.sub(r"[^\w .:/-]", "", r["status"])[:160]
if rc and not r: rec["log_kinds"] = sorted(set(re.findall(r"\b\w*(?:Error|Exception)\b", (W / "log.txt").read_text(errors="replace"))))[:8]; rec["tail"] = re.sub(r"[^\w .:/-]", "", (W / "log.txt").read_text(errors="replace")[-400:]) if not (W / "out").exists() else ""
say("LAB " + json.dumps(rec)); Path("/tmp/result.json").write_text(json.dumps(rec, indent=1))
if variant == "ours" and r.get("measured"):
    a = entry / "artifacts"
    for p in a.rglob("trajectory.json"): p.unlink()                       # it repeats the brief
    if a.exists(): shutil.copytree(a, "/tmp/artifacts_out")
for d in (W, tdir): shutil.rmtree(d, ignore_errors=True); subprocess.run(["sudo", "rm", "-rf", str(d)])
