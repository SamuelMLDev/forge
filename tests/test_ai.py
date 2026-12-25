"""Model adapter, grounding rules, tool creation and Evolution. The server is scripted: these tests do not measure any model's skill."""
import json, re
import pytest
from forge.models.llm import LLM, LLMError, pick
from forge.models.toolsmith import Library, ToolRejected, accept, run_sandboxed, vet

PARA = "Design a parachute for a 90 kg skydiver so the landing speed is below 5 m/s. Air density is 1.2 kg/m3 and the drag coefficient is 1.5."
SPEC = dict(title="Parachute", parameters=[dict(name="m", unit="kg", value=90), dict(name="rho", unit="kg/m3", value=1.2), dict(name="Cd", unit="", value=1.5), dict(name="g", unit="m/s2", value=9.81)], variables=[dict(name="D", unit="m", lo=1, hi=20, step=.05)],
            equations=[dict(name="area", unit="m2", expr="pi*D**2/4"), dict(name="speed", unit="m/s", expr="sqrt(2*m*g/(rho*Cd*area))")], constraints=[dict(out="speed", op="<=", value=5, unit="m/s")], objective="D")


def chooser(rules, spec=None):
    """Answers multiple-choice questions by rule: (words in the question, words in the right option). Otherwise picks the last meaning 'none'."""
    specs = list(spec or [])
    def reply(prompt):
        if '{"answer"' not in prompt: return specs.pop(0) if len(specs) > 1 else specs[0] if specs else "{}"
        q = prompt.split("\n\n", 1)[1] if "The document says" not in prompt else prompt[prompt.index("The document says"):]
        opts = re.findall(r"^([A-Z])\) (.*)$", prompt, re.M)
        for a, b in rules:
            if a in q:
                for l, o in opts:
                    if b in o: return {"answer": l}
        return {"answer": next(l for l, o in opts if o in ("none of these", "something else", "it does not say"))}
    return reply


def test_new_problem_solved_from_a_proposed_model(run, model_server):
    cfg, replies, seen = model_server
    bad = json.loads(json.dumps(SPEC)); bad["equations"][1]["expr"] = "sqrt(2*m*g/(rho*area*D))"
    replies.append(chooser([], [bad, SPEC]))                              # first proposal has unbalanced units and must be sent back
    s, _ = run(PARA, llm=cfg)
    i = s["items"][0]
    assert any("units do not balance" in q["messages"][1]["content"] for q in seen)
    assert i["design"]["D"] == pytest.approx(7.10, abs=.06) and s["status"] == "PASS WITH GAPS"
    assert any("9.81" in a for a in i["assumptions"])                     # g is not in the text, so it is reported


def test_sloppy_formatting_is_repaired_but_physics_is_not():
    from forge.solvers.declared import SpecError, build, tidy
    s = json.loads(json.dumps(SPEC))
    s["parameters"] = s["parameters"][:2]; s["parameters"].append(dict(name="Cd", unit="dimensionless", value=1.5))
    s["equations"] = [dict(name="speed", unit="m/s", expr="speed = math.sqrt(2*m*g/(rho*Cd*area))"), dict(name="g", unit="m/s2", expr="9.81"), dict(name="area", unit="m2", expr="Math.PI*D^2/4")]
    m = build(tidy(s))
    assert m.evaluate(dict(m=90., rho=1.2, Cd=1.5, g=9.81), dict(D=7.1))["speed"] == pytest.approx(4.978, abs=.01)
    s["equations"][0]["expr"] = "sqrt(2*m*g/(rho*area*D))"
    with pytest.raises(SpecError): build(tidy(s))


def test_model_names_numbers_choices_and_limits(run, model_server):
    cfg, replies, _ = model_server
    replies.append(chooser([("Which end conditions", "fixed-free"), ("value 25 mm", "largest"), ("value 500 kN", "design axial load")]))
    s, _ = run("Steel column. Height 4 m. The bottom is set in rock while the top sways; it holds up 500 kN. S355. No part may stick out past 500 mm.", llm=cfg)
    i = s["items"][0]
    assert i["inputs_si"]["ends"] == "fixed-free" and i["inputs_si"]["N"] == 5e5
    assert s["status"] == "PASS WITH GAPS" and any("language model read" in a for a in i["assumptions"])


def test_model_cannot_change_a_number_and_must_be_consistent(model_server):
    cfg, replies, seen = model_server
    m = LLM(cfg)
    replies += [{"answer": "A"}, {"answer": "A"}]                         # same letter, but the order was reversed: a different meaning each time
    assert pick(m, "s", "doc", "q", ["span", "height", "none of these"]) is None
    replies += [{"answer": "A"}, {"answer": "C"}]
    assert pick(m, "s", "doc", "q", ["span", "height", "none of these"]) == 0
    replies += ["the span is 900 m"]
    assert pick(m, "s", "doc", "q", ["span", "height", "none of these"]) is None


def test_model_names_a_quantity_in_a_calculation(run, model_server):
    cfg, replies, _ = model_server
    replies.append(chooser([("value 40 mm", "spring deflection"), ("value 100 N", "force")]))
    s, _ = run("A spring goes 40 mm longer under 100 N. What is its stiffness?", llm=cfg)
    assert s["items"][0]["answers"]["spring_k"]["value_si"] == pytest.approx(2500) and s["status"] == "PASS WITH GAPS"


def test_unreachable_model_does_not_stop_the_run(run):
    s, _ = run("Design a cantilever plate bracket in S275 with a length of 300 mm and a tip load of 900 N.", llm=dict(provider="openai", base_url="http://127.0.0.1:9/v1", model="x"))
    assert s["status"] == "PASS"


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


def test_calculation_without_anything_to_choose(run, model_server):
    cfg, replies, _ = model_server
    replies.append(chooser([], [dict(title="Pendulum", parameters=[dict(name="L", unit="m", value=2), dict(name="g", unit="m/s2", value=9.81)], variables=[], equations=[dict(name="period", unit="s", expr="2*pi*sqrt(L/g)")], constraints=[], objective="period")]))
    s, _ = run("A pendulum hangs on a 2 m string and swings freely under 9.81 m/s2. How often does it come back?", llm=cfg)
    assert s["items"][0]["results_si"]["period"] == pytest.approx(2.837, abs=.001)


def test_run_off_between_two_answers(model_server):
    cfg, replies, _ = model_server
    m = LLM(cfg); q = ("s", "doc", "q", ["span", "height", "width", "none of these"])
    replies += [{"answer": "A"}, {"answer": "C"}, {"answer": "B"}, {"answer": "B"}]   # span, then height; the run-off agrees on height
    assert pick(m, *q) == 1
    replies += [{"answer": "A"}, {"answer": "C"}, {"answer": "A"}, {"answer": "B"}]   # the run-off disagrees too: no answer
    assert pick(m, *q) is None


def test_correct_proposal_is_not_contradicted_by_rereading(run, model_server):
    cfg, replies, _ = model_server
    spec = dict(title="Nozzle", parameters=[dict(name="F", unit="N", value=250), dict(name="v", unit="m/s", value=20), dict(name="rho", unit="kg/m^3", value=1000)], variables=[dict(name="d", unit="m", lo=.001, hi=.1, step=.0005)],
                equations=[dict(name="force", unit="N", expr="rho*pi*d**2/4*v**2")], constraints=[dict(out="force", op=">=", value=250, unit="N")], objective="d")
    replies.append(chooser([("What has to be designed", "Cylindrical pressure shell"), ("value 250 N", "largest")], [spec]))
    s, _ = run("A jet of liquid must push with at least 250 N. It moves at 20 m/s and weighs 1000 kg/m3. Force is density times area times speed squared. Find the smallest hole diameter.", llm=cfg)
    assert s["status"] == "PASS WITH GAPS" and s["items"][0]["design"]["d"] == pytest.approx(.0285)
