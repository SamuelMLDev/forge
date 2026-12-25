"""Runs a harness on generated tasks with a lab model, each in its own offline container, and scores them exactly.

usage: gen_job.py FAMILY SEEDS(comma) VARIANT MODEL MINUTES [FORGE_OFF]"""
import asyncio, base64, json, os, re, secrets, socket, subprocess, sys, time, urllib.request
from pathlib import Path
import websockets
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "lab")); from taskmaker import make


async def container(name, *a, stdin=None, t=600):
    p = await asyncio.create_subprocess_exec("docker", "exec", *(["-i"] if stdin is not None else []), name, *a, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try: o, _ = await asyncio.wait_for(p.communicate(stdin), t)
    except asyncio.TimeoutError: p.kill(); return 124, b"timed out"
    return p.returncode, o


async def evaluate(port, brief, name, limit):
    """The evaluator's side of the official serve protocol, for a plain container."""
    for _ in range(300):
        try: ws = await websockets.connect(f"ws://127.0.0.1:{port}", max_size=2**25); break
        except OSError: await asyncio.sleep(.1)
    logs, usage, end, cancelled = [], [], time.time() + limit, False
    await ws.send(json.dumps(dict(type="task", protocol=1, session="s", instruction=brief, workdir="/app", limits=dict(agent_timeout_sec=limit, exec_timeout_sec=600, max_output_bytes=100000, max_write_bytes=10**7), mcp_servers=[])))
    async def do(m):
        t = m["type"]
        if t == "exec":
            c, o = await container(name, "timeout", str(int(m.get("timeout_sec") or 600)), "bash", "-c", m["command"], t=620); r = dict(exit_code=c, output=o.decode(errors="replace")[:100000], truncated=len(o) > 100000, timed_out=c == 124)
        elif t == "read_file":
            c, o = await container(name, "bash", "-c", 'cd /app; test -f "$1" && base64 -w0 "$1"', "_", m["path"]); r = dict(ok=c == 0, **(dict(content_b64=o.decode(), size=len(base64.b64decode(o)), truncated=False) if c == 0 else dict(error="no such file")))
        else:
            d = base64.b64decode(m["content_b64"]); c, o = await container(name, "bash", "-c", f'cd /app; mkdir -p "$(dirname "$1")" && cat {">>" if m.get("append") else ">"} "$1"', "_", m["path"], stdin=d); r = dict(ok=c == 0, size=len(d), **({} if c == 0 else dict(error=o.decode(errors="replace")[:300])))
        await ws.send(json.dumps(dict(type="result", id=m["id"], **r)))
    while True:
        try: m = json.loads(await asyncio.wait_for(ws.recv(), max(end - time.time(), .1) if not cancelled else 20))
        except asyncio.TimeoutError:
            if cancelled: return "cancelled", logs, usage
            cancelled = True; await ws.send(json.dumps(dict(type="cancel", reason="timeout"))); continue
        except websockets.ConnectionClosed: return "closed", logs, usage
        if m["type"] == "log": logs.append(m["text"])
        elif m["type"] == "usage": usage.append(m)
        elif m["type"] in ("done", "error"): await ws.close(); return m["type"], logs, usage
        else: asyncio.create_task(do(m))


def run_one(family, seed, variant, minutes, off, env, py, src):
    k = make(family, seed); name = f"gen-{family}-{seed}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True); subprocess.run(["docker", "run", "-d", "--name", name, "--network", "none", "-w", "/app", "forge-gen", "sleep", "infinity"], check=True, capture_output=True)
    for f, text in {**{f"/app/files/{f}": t for f, t in k["files"].items()}}.items(): subprocess.run(["docker", "exec", "-i", name, "bash", "-c", 'mkdir -p "$(dirname "$1")"; cat > "$1"', "_", f], input=text.encode(), check=True)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); t = time.time()
    env = dict(env); p = subprocess.Popen([py, str(src / "serve.py")], env=env | dict(PORT=str(port), FORGE_OFF=off), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try: end, logs, usage = asyncio.run(evaluate(port, k["brief"], name, minutes * 60))
    finally: p.kill()
    o = subprocess.run(["docker", "exec", name, "cat", "/app/output/design.json"], capture_output=True, text=True).stdout
    try: d = json.loads(o)
    except ValueError: d = {}
    r = k["score"](d); subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    lab = [json.loads(x[3:]) for x in logs if x.startswith("LAB{")]; pred = [x["predicted"] for x in lab if x.get("predicted") is not None]
    return dict(family=family, seed=seed, variant=variant, off=off, score=r["score"], hard_ok=r["hard_ok"], gap=r.get("gap"), broken=[a for a, b in r["rules"].items() if not b], note=r.get("note"), predicted=pred[-1] if pred else None, wrote=bool(o), end=end, seconds=round(time.time() - t), calls=len(usage), tokens_in=sum(u.get("input_tokens", 0) for u in usage), tokens_out=sum(u.get("output_tokens", 0) for u in usage), lab=lab[-3:], started=time.strftime("%H:%M", time.gmtime(t)))


if __name__ == "__main__":
    fam, seeds, variant, model, minutes = sys.argv[1:6]; off = sys.argv[6] if len(sys.argv) > 6 else ""
    from serve_model import start
    key, mid, stats = start(model)
    src = ROOT / "ple_entry" if variant == "ours" else Path("/tmp/ple/sample_submissions") / {"template": "minimal"}.get(variant, variant)
    venv = f"/tmp/venv-{variant}"; subprocess.run(["uv", "venv", "-q", "--python", "3.12", venv], check=True); subprocess.run(["uv", "pip", "install", "-q", "--python", venv + "/bin/python", "-r", str(src / "requirements.txt")], check=True)
    subprocess.run(["docker", "build", "-q", "-t", "forge-gen", "-"], input=b"FROM python:3.12-slim\nRUN pip install -q numpy scipy\nWORKDIR /app\n", check=True, stdout=subprocess.DEVNULL)
    env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "GROQ_API_KEY")} | dict(OPENAI_BASE_URL="http://127.0.0.1:4000/v1", OPENAI_API_KEY=key, MODEL_NAME=mid, MODEL_BASE_URL="http://127.0.0.1:4000/v1", MODEL_API_KEY=key)
    out = []
    for s in map(int, seeds.split(",")):
        r = run_one(fam, s, variant, float(minutes), off, env, venv + "/bin/python", src) | dict(model=model, gateway=json.loads(Path(stats).read_text()), commit=os.environ.get("GITHUB_SHA", "")[:9]); out.append(r)
        print("::notice::GEN " + json.dumps(r), flush=True); Path("/tmp/result.json").write_text(json.dumps(out))
