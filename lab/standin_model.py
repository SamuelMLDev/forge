"""A scripted stand-in for a language model, used only to exercise the official kit's plumbing without a key. It has no engineering ability."""
import json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reply(ms):
    text = lambda m: m["content"] if isinstance(m.get("content"), str) else " ".join(p.get("text", "") for p in m.get("content") or [])
    users = [text(m) for m in ms if m["role"] == "user"]; tools = [text(m) for m in ms if m["role"] == "tool"]; first = users[0] if users else ""
    if "requirement in this engineering brief" in first: return json.dumps(dict(items=[]))
    if ms[0]["role"] == "system" and "fresh eyes" in text(ms[0]): return "PASS"
    if "MCP server `apps`" in first:
        if not tools: return [("app_tools", dict(query="secret word"))]
        w = re.search(r"MCP-[0-9A-F]{8}", " ".join(tools))
        if not w: return [("app_call", dict(name="apps.secret_word", arguments={}))]
        if len(tools) < 3: return [("bash", dict(command=f"printf %s '{w.group()}' > /app/mcp.txt"))]
        return "Wrote /app/mcp.txt with the word from the tool."
    if "hello.txt" in first:
        if not tools: return [("bash", dict(command="printf 'HELLO\\n' > /app/hello.txt"))]
        return "Created /app/hello.txt."
    if "design memo" in first: return [("bash", dict(command="sleep 5; echo working >> /app/memo.md"))]      # keeps going until the kit cancels
    return "ok"


class H(BaseHTTPRequestHandler):
    def send(self, d):
        b = json.dumps(d).encode(); self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.send(dict(object="list", data=[dict(id=os.environ.get("STANDIN_NAME", "gemini-4-hydrogen"), object="model")]))
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["content-length"]))); r = reply(q["messages"])
        m = dict(role="assistant", content=r) if isinstance(r, str) else dict(role="assistant", content=None, tool_calls=[dict(id=f"c{len(q['messages'])}", type="function", function=dict(name=n, arguments=json.dumps(a))) for n, a in r])
        self.send(dict(id="x", object="chat.completion", created=0, model=q["model"], choices=[dict(index=0, message=m, finish_reason="stop" if isinstance(r, str) else "tool_calls")], usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15)))


if __name__ == "__main__": ThreadingHTTPServer(("0.0.0.0", 4000), H).serve_forever()
