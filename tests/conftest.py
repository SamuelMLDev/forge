import json, os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("OMP_NUM_THREADS", "2")


@pytest.fixture
def run(tmp_path):
    from forge.orchestrator import Forge, load_config
    def go(files, **cfg):
        t = tmp_path / "task"; t.mkdir(exist_ok=True)
        for n, c in ({"brief.md": files} if isinstance(files, str) else files).items(): (t / n).write_text(c)
        cfg.setdefault("simulate_3d", False)
        return Forge(load_config(**cfg), quiet=True).run(t, tmp_path / "out"), tmp_path / "out"
    return go


@pytest.fixture
def model_server():
    """A scripted server that speaks the chat-completions protocol. It tests FORGE's side of the conversation, not a model's ability."""
    replies, seen = [], []
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            q = json.loads(self.rfile.read(int(self.headers["content-length"]))); seen.append(q)
            r = replies[0](q["messages"][1]["content"]) if replies and callable(replies[0]) else replies.pop(0) if replies else "{}"
            b = json.dumps(dict(choices=[dict(message=dict(content=r if isinstance(r, str) else json.dumps(r)))], usage=dict(prompt_tokens=10, completion_tokens=5))).encode()
            self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def log_message(self, *a): pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield dict(provider="openai", base_url=f"http://127.0.0.1:{s.server_port}/v1", model="scripted"), replies, seen
    s.shutdown()
