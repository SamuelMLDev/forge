"""Speed, memory and tool use of one open model on a GitHub machine. Uses neutral prompts, no competition data."""
import json, os, re, subprocess, sys, time, urllib.request
sys.excepthook = lambda t, v, b: print(f"::error::{t.__name__}: {v} at line {b.tb_lineno if b else 0} (last frame {[f.lineno for f in __import__(chr(116)+"raceback").extract_tb(b)]}) LLAMA={os.environ.get(chr(76)+"LAMA")!r} log: " + (open("/tmp/s.log").read()[-700:].replace(chr(10), "%0A") if os.path.exists("/tmp/s.log") else "none"))
repo, want = sys.argv[1:3]; H = {"authorization": "Bearer " + os.environ["HF_TOKEN"]} if os.environ.get("HF_TOKEN") else {}
get = lambda u: json.load(urllib.request.urlopen(urllib.request.Request(u, headers=H)))
fs = [(f["path"], f["size"] / 1e9) for f in get(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=1") if f["path"].endswith(".gguf")]
say = lambda *a: print("::notice::" + " ".join(map(str, a)).replace("\n", " ")[:3500], flush=True)
say(repo, "files under 14 GB:", [(p, round(s, 1)) for p, s in fs if .5 < s < 14][-14:])
f = next(((p, s) for p, s in fs if re.search(want, p)), None)
if not f: sys.exit(say("no file matches", want))
t = time.time(); subprocess.run(["curl", "-sfL", "-o", "/tmp/m.gguf", *(["-H", "authorization: " + H["authorization"]] if H else []), f"https://huggingface.co/{repo}/resolve/main/{f[0]}"], check=True); dl = time.time() - t
p = subprocess.Popen([os.environ["LLAMA"], "-m", "/tmp/m.gguf", "-c", "32768", "-np", "1", "-t", "4", "--port", "8000", "--jinja", "--reasoning-budget", "600"], stdout=open("/tmp/s.log", "w"), stderr=subprocess.STDOUT)
for _ in range(300):
    try: urllib.request.urlopen("http://127.0.0.1:8000/health"); break
    except Exception: time.sleep(1)
    if p.poll() is not None: sys.exit(say(f[0], "server died:", open("/tmp/s.log").read()[-600:]))
def ask(ms, n=400, **k):
    r = urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions", json.dumps(dict(messages=ms, max_tokens=n, temperature=.2, **k)).encode(), {"content-type": "application/json"}); return json.load(urllib.request.urlopen(r, timeout=2400))
long = "\n".join(f"Beam B{i}: span {4+i%7} m, dead load {3+i%5} kN/m, live load {2+i%9} kN/m, section W{i%30+10}." for i in range(170))
a = ask([dict(role="user", content=long + "\nWhich beam has the longest span? One line.")], 200); T = a["timings"]
tools = [dict(type="function", function=dict(name="bash", description="Run a command", parameters=dict(type="object", properties=dict(command=dict(type="string")), required=["command"])))]
ms = [dict(role="user", content="Using bash with python3, find the cheapest integer x,y (0..60) minimising 7x+5y with 3x+2y>=61 and x+4y>=47, write 'x y cost' to /tmp/ans.txt, then say done.")]; calls = 0; t = time.time()
for _ in range(8):
    m = ask(ms, 1500, tools=tools)["choices"][0]["message"]; ms.append({k: v for k, v in m.items() if v})
    if not m.get("tool_calls"): break
    for c in m["tool_calls"]:
        calls += 1
        try: r = subprocess.run(["bash", "-c", json.loads(c["function"]["arguments"])["command"]], capture_output=True, text=True, timeout=60); o = r.stdout + r.stderr
        except Exception as e: o = f"error {e}"
        ms.append(dict(role="tool", tool_call_id=c["id"], content=o[-2000:] or "(no output)"))
best = min((7*x+5*y, x, y) for x in range(61) for y in range(61) if 3*x+2*y >= 61 and x+4*y >= 47)
try: got = open("/tmp/ans.txt").read().strip()
except OSError: got = "no file"
rss = int(re.search(r"VmHWM:\s+(\d+)", open(f"/proc/{p.pid}/status").read()).group(1)) / 1e6
say(f"RESULT {f[0]} {f[1]:.1f} GB, download {dl:.0f}s, read {T['prompt_n']} tokens at {T['prompt_per_second']:.0f}/s, write {T['predicted_per_second']:.1f}/s, memory {rss:.1f} GB, tool calls {calls} in {time.time()-t:.0f}s, answer '{got}' expected '{best[1]} {best[2]} {best[0]}'"); p.kill()
