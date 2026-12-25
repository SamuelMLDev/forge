"""Starts a lab model (a local open model through llama.cpp, or Groq) behind the lab gateway on port 4000."""
import json, os, secrets, subprocess, sys, time, urllib.request
from pathlib import Path
LAB = Path(__file__).resolve().parent; quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start(model, say=lambda *a, **k: print(*a)):
    m = json.load(open(LAB / "models.json"))[model]; key = secrets.token_hex(16); stats = Path("/tmp/gateway-stats.json"); hf = os.environ.get("HF_TOKEN", "")
    env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "GROQ_API_KEY")}
    penv = env | dict(STATS=str(stats), GATE_KEY=key, UPSTREAM_MODEL=m["id"], WINDOW=str(m["window"]), MAX_OUT=str(m["max_out"]), TPM=str(m.get("tpm", 0)), EFFORT=m.get("effort", ""))
    if m["kind"] == "groq": penv |= dict(UPSTREAM="https://api.groq.com/openai/v1", UPSTREAM_KEY=os.environ["GROQ_API_KEY"])
    else:
        subprocess.run(["curl", "-sfL", "--retry", "4", "-o", "/tmp/m.gguf", *(["-H", "authorization: Bearer " + hf] if hf else []), f"https://huggingface.co/{m['repo']}/resolve/main/{m['file']}"], check=True)
        srv = subprocess.Popen([os.environ["LLAMA"], "-m", "/tmp/m.gguf", "-c", str(m["window"]), "-np", "1", "-t", "4", "--port", "8000", "--jinja", "--log-disable", *m.get("args", [])], env=env, **quiet)
        for _ in range(600):
            try: urllib.request.urlopen("http://127.0.0.1:8000/health"); break
            except Exception: time.sleep(1)
            if srv.poll() is not None: say("model server stopped", srv.returncode); sys.exit(1)
    subprocess.Popen([sys.executable, str(LAB / "proxy.py")], env=penv, **quiet); time.sleep(1)
    return key, m["id"], stats
