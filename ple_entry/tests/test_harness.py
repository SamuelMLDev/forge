"""The whole harness against a local evaluator that speaks the official protocol and a scripted model. This tests the machinery, not any model's skill."""
import asyncio, base64, json, os, re, shutil, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import pytest, websockets
ROOT = Path(__file__).resolve().parents[1]


class Scripted:
    def __init__(self, reply):
        self.reply, self.seen = reply, []; me = self
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                q = json.loads(self.rfile.read(int(self.headers["content-length"]))); me.seen.append(q); r = me.reply(q, len(me.seen))
                if isinstance(r, int): self.send_response(r); self.send_header("content-length", "0"); self.end_headers(); return
                m = dict(role="assistant", content=r) if isinstance(r, str) else dict(role="assistant", content=None, tool_calls=[dict(id=f"c{len(me.seen)}_{i}", type="function", function=dict(name=n, arguments=json.dumps(a))) for i, (n, a) in enumerate(r)])
                b = json.dumps(dict(id="x", object="chat.completion", created=0, model="s", choices=[dict(index=0, message=m, finish_reason="stop" if isinstance(r, str) else "tool_calls")], usage=dict(prompt_tokens=100, completion_tokens=10, total_tokens=110))).encode()
                self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def log_message(self, *a): pass
        self.http = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"


async def evaluate(port, brief, work, limit):
    for _ in range(100):
        try: ws = await websockets.connect(f"ws://127.0.0.1:{port}", max_size=2**24); break
        except OSError: await asyncio.sleep(.1)
    logs, usage = [], []; end = time.time() + limit
    await ws.send(json.dumps(dict(type="task", protocol=1, session="s", instruction=brief, workdir=str(work), limits=dict(agent_timeout_sec=limit, exec_timeout_sec=600, max_output_bytes=100000, max_write_bytes=10**7), mcp_servers=[])))
    cancelled = False
    while True:
        try: m = json.loads(await asyncio.wait_for(ws.recv(), max(end - time.time(), .1) if not cancelled else 10))
        except asyncio.TimeoutError:
            if cancelled: return None, logs, usage
            cancelled = True; await ws.send(json.dumps(dict(type="cancel", reason="timeout"))); continue
        t = m["type"]
        if t == "log": logs.append(m["text"])
        elif t == "usage": usage.append(m)
        elif t in ("done", "error"): await ws.close(); return m, logs, usage
        else:
            if t == "exec":
                p = await asyncio.create_subprocess_shell(m["command"], cwd=work, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, executable="/bin/bash"); o, _ = await p.communicate(); r = dict(exit_code=p.returncode, output=o.decode(errors="replace"), truncated=False, timed_out=False)
            elif t == "read_file":
                f = Path(work, m["path"]); r = dict(ok=True, content_b64=base64.b64encode(f.read_bytes()).decode(), size=f.stat().st_size, truncated=False) if f.is_file() else dict(ok=False, error="no such file")
            else:
                f = Path(work, m["path"]); f.parent.mkdir(parents=True, exist_ok=True); d = base64.b64decode(m["content_b64"]); f.open("ab" if m.get("append") else "wb").write(d); r = dict(ok=True, size=f.stat().st_size)
            await ws.send(json.dumps(dict(type="result", id=m["id"], **r)))


@pytest.fixture
def go(tmp_path):
    procs = []
    def run(brief, reply, limit=600, off="", **env):
        shutil.rmtree("/tmp/pe", ignore_errors=True); m = Scripted(reply); s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        p = subprocess.Popen([sys.executable, str(ROOT / "serve.py")], env=dict(os.environ, PORT=str(port), MODEL_NAME="scripted", OPENAI_BASE_URL=m.url, OPENAI_API_KEY="k", FORGE_OFF=off, **env), stderr=subprocess.PIPE); procs.append(p)
        r = asyncio.run(evaluate(port, brief, tmp_path, limit)); m.http.shutdown(); return (*r, m)
    yield run
    for p in procs: p.kill()


CHECK = '''from pekit import *
import json
@load
def d(): return json.load(open("{out}"))
@rule("H1", "hard", "x at most 5")
def h(d): return d["x"] <= 5, str(d["x"])
{breaker}
@objective(minimise=False, bound=5, proof="H1 caps x at 5")
def o(d): return d["x"]
'''
BR = '@breaker("H1")\ndef b(d): d["x"] = 6'
is_reading = lambda q: "requirement in this engineering brief" in q["messages"][-1]["content"] if isinstance(q["messages"][-1]["content"], str) else False
is_review = lambda q: "fresh eyes" in q["messages"][0]["content"]


def script(steps, items=(), files=()):
    """Reading calls get `items`; the reviewer passes; every other call takes the next step, repeating the last."""
    st = iter(steps); last = [None]
    def reply(q, n):
        if is_reading(q): return json.dumps(dict(items=list(items), files=list(files)))
        if is_review(q): return "PASS"
        last[0] = next(st, last[0]); return last[0]
    return reply


def test_failed_rule_is_sent_back_and_repaired(go, tmp_path):
    out = f"{tmp_path}/output/a.json"; brief = f"Choose x, at most 5, as large as possible. Write it to {out}"
    w = lambda x: [("write_file", dict(path=out, content=json.dumps(dict(x=x))))]
    d, logs, usage, m = go(brief, script([w(9) + [("write_file", dict(path="/tmp/pe/check.py", content=CHECK.format(out=out, breaker=BR)))], "x is 9", w(4.9), "x is 4.9"]))
    assert d["type"] == "done" and d["final_message"] == "x is 4.9" and json.load(open(out))["x"] == 4.9
    assert any("rule H1 fails" in str(q["messages"][-1]["content"]) for q in m.seen) and len(usage) == len(m.seen)


def test_blind_checker_is_rejected(go, tmp_path):
    out = f"{tmp_path}/output/a.json"
    lax = CHECK.replace('d["x"] <= 5, str', 'True, str')
    d, logs, _, m = go(f"Write x to {out}", script([[("write_file", dict(path=out, content='{"x": 4}')), ("write_file", dict(path="/tmp/pe/check.py", content=lax.format(out=out, breaker=BR)))], "done", [("write_file", dict(path="/tmp/pe/check.py", content=CHECK.format(out=out, breaker=BR)))], "fixed"]))
    assert any("cannot be trusted" in str(q["messages"][-1]["content"]) for q in m.seen) and d["final_message"] == "fixed"


def test_vault_restores_the_passing_answer(go, tmp_path):
    out = f"{tmp_path}/output/a.json"; w = lambda x: ("write_file", dict(path=out, content=json.dumps(dict(x=x))))
    def reply(q, n, st=iter([[w(4), ("write_file", dict(path="/tmp/pe/check.py", content=CHECK.format(out=out, breaker=BR) + '\nsingle_source("x")'))], "good answer", [w(99)], "worse answer"]), last=[None]):
        if is_reading(q): return '{"items":[]}'
        if is_review(q): return "1. fault"
        last[0] = next(st, last[0]); return last[0]
    d, logs, _, _ = go(f"Write x to {out}", reply)
    assert json.load(open(out))["x"] == 4 and d["final_message"] == "good answer" and any("restored" in l for l in logs)


def test_guard_reports_a_missing_or_broken_file(go, tmp_path):
    out = f"{tmp_path}/output/a.json"
    d, _, _, m = go(f"Write the result to {out}", script(["all done", [("write_file", dict(path=out, content="{bad"))], "again", [("write_file", dict(path=out, content="{}"))], "ok now"]))
    said = " ".join(str(q["messages"][-1]["content"]) for q in m.seen); assert "is missing" in said and "does not open" in said and d["final_message"] == "ok now"


def test_time_limit_still_gives_an_answer(go, tmp_path):
    d, _, _, _ = go("Do something long.", lambda q, n: '{"items":[]}' if is_reading(q) else ("partial summary" if q.get("tool_choice") == "none" else [("bash", dict(command="sleep 1; date +%N"))]), limit=325)
    assert d and d["type"] == "done" and d["final_message"]


def test_server_errors_are_retried(go, tmp_path):
    d, logs, _, _ = go("Say hello.", lambda q, n: 503 if n <= 5 else ('{"items":[]}' if is_reading(q) else "hello"), off="double,reviewer")
    assert d["final_message"] == "hello"


def test_repeated_actions_get_a_warning(go):
    d, _, _, m = go("Loop.", script([[("bash", dict(command="echo a"))]] * 4 + ["end"]), off="reviewer")
    assert any("Change approach" in str(x.get("content")) for x in m.seen[-1]["messages"])


def test_every_feature_can_be_switched_off(go):
    from harness.config import FEATURES
    d, logs, _, m = go("Say hi.", lambda q, n: "hi", off=",".join(FEATURES)); assert d["final_message"] == "hi" and len(m.seen) == 1


def test_requirement_readings_are_compared_and_grounded():
    from harness.reading import clean, merge
    brief = "The span shall not exceed 8 m. Provide a stamped drawing in PDF. Paint is excluded."
    a = clean([dict(text="span", quote="span shall not exceed 8 m"), dict(text="invented", quote="must be painted red")], brief); b = clean([dict(text="max span", quote="The span shall not exceed 8 m."), dict(text="pdf", quote="stamped drawing in PDF")], brief)
    both, once = merge(a, b); assert len(a) == 1 and [x["text"] for x in both] == ["span"] and [x["text"] for x in once] == ["pdf"]


def test_view_zooms_into_drawings():
    import io
    from PIL import Image, ImageDraw
    from harness.tools import render
    im = Image.new("RGB", (2000, 1000), "white"); ImageDraw.Draw(im).rectangle((1500, 500, 1999, 999), fill="black"); o = io.BytesIO(); im.save(o, "PDF")
    z = Image.open(io.BytesIO(render(o.getvalue(), dict(page=1, x0=76, y0=52, x1=99, y1=98)))); assert z.convert("L").resize((1, 1)).getpixel((0, 0)) < 10 and max(z.size) > 1000
    with pytest.raises(ValueError): render(o.getvalue(), dict(page=3))


def test_scout_flags_revisions(tmp_path):
    for n, t in (("grading_rev_A.pdf", "a"), ("grading_rev_B.pdf", "b"), ("notes.txt", "x"), ("copy_of_notes.txt", "x")): (tmp_path / n).write_text(t)
    o = subprocess.run([sys.executable, ROOT / "payload/scout.py", tmp_path], capture_output=True, text=True).stdout
    assert re.search(r"revisions.*\n.*rev_A.*rev_B", o) and "Identical copies" in o


def test_no_task_names_in_the_harness():
    """Nothing may be tuned to a named practice task."""
    names = [n.strip() for n in (Path(__file__).parent / "public_task_ids.txt").read_text().split()]
    text = "\n".join(p.read_text() for d in ("harness", "payload") for p in (ROOT / d).glob("*.py")) + (ROOT / "serve.py").read_text()
    assert names and not [n for n in names if n in text]


def test_unproven_objective_gets_one_more_round_only(go, tmp_path):
    out = f"{tmp_path}/output/a.json"; free = CHECK.replace('bound=5, proof="H1 caps x at 5"', 'bound=None')
    d, _, _, m = go(f"Write x to {out}", script([[("write_file", dict(path=out, content='{"x": 4}')), ("write_file", dict(path="/tmp/pe/check.py", content=free.format(out=out, breaker=BR)))], "first", "second"]))
    assert d["final_message"] == "second" and sum("no proven bound" in str(q["messages"][-1]["content"]) for q in m.seen) == 1


def test_read_drawing_keeps_only_values_read_twice(go, tmp_path):
    from PIL import Image
    Image.new("RGB", (400, 300), "white").save(tmp_path / "d.png"); n = [0]
    st = iter([[("read_drawing", dict(path=f"{tmp_path}/d.png", question="Read the widths."))], "ok"])
    def reply(q, k):
        if is_reading(q): return '{"items":[]}'
        if isinstance(q["messages"][-1]["content"], list): n[0] += 1; return json.dumps(dict(a="3 m", b=f"{n[0]} m"))
        return next(st, "ok")
    _, _, _, m = go("Read the drawing.", reply)
    assert any('"agreed": {"a": "3 m"}' in str(x.get("content")) for q in m.seen for x in q["messages"] if x["role"] == "tool")


def test_relative_deliverable_is_found_and_a_wrong_guess_is_dropped(go, tmp_path):
    d, _, _, m = go("Write the result to out/a.json. See notes.txt.", script([[("write_file", dict(path="scratch.txt", content="x"))], "done", [("write_file", dict(path="out/a.json", content="{}"))], "written"], files=["out/a.json", "notes.txt", "invented/b.json"]))
    said = [str(q["messages"][-1]["content"]) for q in m.seen]; assert sum("a.json does not exist" in x for x in said) == 1 and not any("invented" in x for x in said) and d["final_message"] == "written"


def test_announcing_work_is_not_finishing(go, tmp_path):
    d, _, _, m = go(f"Write x to {tmp_path}/output/a.json", script(["I will now write the file.", [("write_file", dict(path="output/a.json", content="{}"))], "written"]))
    assert sum("No file has been created" in str(q["messages"][-1]["content"]) for q in m.seen) == 1 and d["final_message"] == "written"
