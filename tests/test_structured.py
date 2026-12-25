import json
import pytest
from forge.engine.structured import Structured, problems, run_program, syntax_error
from forge.models.llm import LLM

S = {"$defs": {"C": {"type": "object", "properties": {"x": {"type": "number", "description": "root"}, "v": {"type": "array", "items": {"type": "integer"}}}, "required": ["x", "v"]}},
     "type": "object", "properties": {"reasoning": {"type": "string"}, "config": {"$ref": "#/$defs/C"}}, "required": ["reasoning", "config"]}
K = {"type": "object", "properties": {"reasoning": {"type": "string"}, "code": {"type": "string", "description": "Python code"}}, "required": ["reasoning", "code"]}


def test_schema_check():
    assert problems({"reasoning": "", "config": {"x": 1, "v": [1, 2]}}, S, S) == []
    assert "v is missing" in problems({"reasoning": "", "config": {"x": 1}}, S, S)[0]
    assert problems({"reasoning": "", "config": {"x": "1", "v": [1.5]}}, S, S) and problems({"reasoning": "", "config": {"x": float("nan"), "v": []}}, S, S)


def test_program_is_repaired_from_its_error(model_server):
    cfg, replies, seen = model_server
    replies += ["use a root finder", "```python\nprint(1/0)\n```", "```python\nimport json\nprint(json.dumps({'config': {'x': 2**0.5}}))\n```", "```python\nimport json, numpy as np\nprint(json.dumps({'config': {'x': float(np.sqrt(2)), 'v': [1, 2]}}))\n```"]
    a, info = Structured(LLM(cfg)).solve("Find the root of x^2 = 2.", S)
    assert a["config"]["x"] == pytest.approx(2**.5) and a["reasoning"] == "use a root finder"
    assert "ZeroDivisionError" in seen[2]["messages"][1]["content"] and "v is missing" in seen[3]["messages"][1]["content"]


def test_code_answers_are_syntax_checked(model_server):
    cfg, replies, seen = model_server
    replies += ["notes", {"code": "```python\ndef f(x)\n    return x\n```"}, {"code": "```python\ndef f(x):\n    return x\n```"}]
    a, info = Structured(LLM(cfg)).solve("Write f.", K)
    assert a["code"].startswith("def f(x):") and "expected ':'" in seen[2]["messages"][1]["content"]


@pytest.mark.parametrize("code", ["import os\nprint(os.listdir('/'))", "import subprocess", "eval('1')", "from pathlib import Path"])
def test_program_cannot_use_system_modules(code):
    with pytest.raises(ValueError): run_program(code)


def test_runaway_program_is_stopped():
    with pytest.raises(ValueError): run_program("while True: pass", seconds=1)


def test_syntax_error_ignores_other_languages():
    assert syntax_error("int f(int x) {\n return x;\n}") is None
