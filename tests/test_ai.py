"""Model adapter, grounding rules, tool creation and Evolution. The server is scripted: these tests do not measure any model's skill."""
import json
import pytest
from forge.models.llm import LLM, LLMError, grounded
from forge.models.toolsmith import Library, ToolRejected, accept, run_sandboxed, vet

PARA = "Design a parachute for a 90 kg skydiver so the landing speed is below 5 m/s. Air density is 1.2 kg/m3 and the drag coefficient is 1.5."
SPEC = dict(title="Parachute", parameters=[dict(name="m", unit="kg", value=90), dict(name="rho", unit="kg/m3", value=1.2), dict(name="Cd", unit="", value=1.5), dict(name="g", unit="m/s2", value=9.81)], variables=[dict(name="D", unit="m", lo=1, hi=20, step=.05)],
            equations=[dict(name="area", unit="m2", expr="pi*D**2/4"), dict(name="speed", unit="m/s", expr="sqrt(2*m*g/(rho*Cd*area))")], constraints=[dict(out="speed", op="<=", value=5, unit="m/s")], objective="D")


def test_new_problem_solved_from_a_proposed_model(run, model_server):
    cfg, replies, seen = model_server
    bad = json.loads(json.dumps(SPEC)); bad["equations"][1]["expr"] = "sqrt(2*m*g/(rho*area*D))"
    replies += [{"model": "none"}, bad, SPEC]                             # first proposal has unbalanced units and must be sent back
    s, _ = run(PARA, llm=cfg)
    i = s["items"][0]
    assert "units do not balance" in seen[2]["messages"][1]["content"]
    assert i["design"]["D"] == pytest.approx(7.10, abs=.06) and s["status"] == "PASS WITH GAPS"
    assert any("9.81" in a for a in i["assumptions"])                     # g is not in the text, so it is reported


def test_invented_numbers_are_refused(run, model_server):
    cfg, replies, seen = model_server
    replies += [{"values": [dict(slot="F", number=900, unit="N", quote="a tip load of 900 N")]}] * 3
    s, _ = run("Design a cantilever plate bracket in S275 with a length of 300 mm.", llm=cfg)
    assert s["status"] == "BLOCKED" and "quote is not in the documents" in seen[1]["messages"][1]["content"]


def test_model_fills_a_gap_with_a_quote(run, model_server):
    cfg, replies, _ = model_server
    replies += [{"values": [dict(slot="F", number=900, unit="N", quote="It has to hold up 900 N")]}]
    s, _ = run("Design a cantilever plate bracket in S275 with a length of 300 mm. It has to hold up 900 N, and in tests it once held 1500 N.", llm=cfg)
    assert s["items"][0]["inputs_si"]["F"] == 900


def test_unreachable_model_does_not_stop_the_run(run):
    s, _ = run("Design a cantilever plate bracket in S275 with a length of 300 mm and a tip load of 900 N.", llm=dict(provider="openai", base_url="http://127.0.0.1:9/v1", model="x"))
    assert s["status"] == "PASS"


@pytest.mark.parametrize("it", [dict(number=6, unit="m", quote="span of 6 mm"), dict(number=5, unit="mm", quote="span of 6 mm"), dict(number=6, unit="kN", quote="span of 6 mm")])
def test_grounding(it):
    with pytest.raises(ValueError): grounded(it, "The span of 6 mm is short", "m")


@pytest.mark.parametrize("code", ["import os\ndef f(x):\n    return os.getpid()", "def f(x):\n    return open('/etc/passwd').read()", "def f(x):\n    return ().__class__.__bases__", "def f(x):\n    return eval('1')", "def f(x):\n    return __import__('os')", "x=1\ndef f(x):\n    return x", "def f(x):\n    return math.__dict__", "class A: pass\ndef f(x):\n    return x"])
def test_unsafe_tools_are_refused(code):
    with pytest.raises(ToolRejected): vet(code)


def test_runaway_and_wrong_tools_are_refused():
    with pytest.raises(ToolRejected): run_sandboxed("def f(x):\n    while True:\n        x = x + 1\n    return x", [dict(x=1)], seconds=1)
    with pytest.raises(ToolRejected): run_sandboxed("def f(x):\n    return sum([0.0] * 10 ** 10)", [dict(x=1)])
    with pytest.raises(ToolRejected, match="wrong answer"): accept("def f(x):\n    return x * 2", [(dict(x=2), 4), (dict(x=3), 9)])


def test_tool_is_made_and_only_kept_with_permission(run, tmp_path):
    q = "Find the elongation of a 2 m long steel bar of cross-sectional area 200 mm2 under a tensile force of 30 kN. Elastic modulus 200 GPa."
    lib = tmp_path / "lib.json"
    s, out = run(q, library=str(lib))
    assert list((out / "tools").glob("*.py")) and not lib.exists()
    run(q + " ", library=str(lib), learn=True)
    d = json.loads(lib.read_text())
    assert len(d["tools"]) == 1 and "30" not in lib.read_text().replace(d["tools"][next(iter(d["tools"]))]["sha"], "").split('"code"')[0]
    s, _ = run(q + "  ", library=str(lib))
    assert s["items"][0]["answers"]["elongation"]["value_si"] == pytest.approx(.0015)


def test_evolution_refuses_during_evaluation(monkeypatch):
    from evolution import evolve
    monkeypatch.setenv("FORGE_EVAL", "1")
    with pytest.raises(SystemExit): evolve.main([])


def test_evolution_learns_a_word_it_was_missing():
    from benchmarks import blind
    from evolution.evolve import add, candidates
    from forge.solvers.registry import MODELS
    pack = dict(json.load(open("packs/base.json")))
    case = ("A bracket in S275 juts 240 mm with a tip load of 500 N at a bolt 12 mm across.", "bracket", dict(L=.24, F=500), [])
    assert not blind.score([case], pack, False)[0]
    got = [c for c in candidates(case, MODELS["bracket"], pack) if c[0] == "bracket.L"]
    assert any(blind.score([case], add(pack, s, a), False)[2][0]["problems"] == [] or "juts" in a for s, a, _ in got)


def test_local_server_is_started_and_stopped(tmp_path, monkeypatch):
    """Life cycle of the llama-server process, using a stand-in program with the same command line and endpoints."""
    import sys
    exe = tmp_path / "llama-server"
    exe.write_text(f"#!{sys.executable}\n" + '''import sys, json
from http.server import *
class H(BaseHTTPRequestHandler):
    def out(self, d):
        b = json.dumps(d).encode(); self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out({"status": "ok"})
    def do_POST(self): self.rfile.read(int(self.headers["content-length"])); self.out({"choices": [{"message": {"content": "{\\\\"a\\\\": 1}"}}]})
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
'''.replace('\\\\"', '\\"'))
    exe.chmod(0o755); (tmp_path / "m.gguf").write_text("x")
    m = LLM(dict(provider="llamacpp", binary=str(exe), model_path=str(tmp_path / "m.gguf")))
    assert m.ask_json("s", "u", lambda d: d["a"]) == 1
    p = m.proc; m.release()
    assert p.poll() is not None and m.proc is None


def test_model_reads_choices_and_odd_limits_and_cannot_reuse_a_number(run, model_server):
    cfg, replies, seen = model_server
    replies += [{"values": [dict(slot="ends", choice="fixed-free", quote="top end free"), dict(slot="M", number=300, unit="kN", quote="holds up 300 kN")]}] * 3 + [{"limits": []}] * 3
    s, _ = run("Steel column, bottom end welded to a rigid base and top end free. Height 4 m, load: it holds up 300 kN. S355.", llm=cfg)
    i = s["items"][0]
    assert i["inputs_si"]["ends"] == "fixed-free" and i["inputs_si"]["M"] == 0 and i["inputs_si"]["N"] == 3e5


def test_calculation_without_anything_to_choose(run, model_server):
    cfg, replies, _ = model_server
    replies += [{"model": "none"}, dict(title="Pendulum", parameters=[dict(name="L", unit="m", value=2), dict(name="g", unit="m/s2", value=9.81)], variables=[], equations=[dict(name="period", unit="s", expr="2*pi*sqrt(L/g)")], constraints=[], objective="period")]
    s, _ = run("A pendulum hangs on a 2 m string and swings freely under 9.81 m/s2. How often does it come back?", llm=cfg)
    assert s["items"][0]["results_si"]["period"] == pytest.approx(2.837, abs=.001)
