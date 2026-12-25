"""Tools the model can use. Each acts inside the task container."""
import asyncio, base64, io, json, re
import taskbridge
from . import config as C
from .llm import first_json

CLIP = 20000


def _tool(name, desc, req, /, **props):
    return dict(type="function", function=dict(name=name, description=desc, parameters=dict(type="object", properties=props, required=req)))


S, I = dict(type="string"), dict(type="integer")
BASE = [_tool("bash", "Run a bash command in the task container.", ["command"], command=S, timeout_sec=dict(I, description="default 120, at most 600")),
        _tool("read_file", "Read a text file.", ["path"], path=S), _tool("write_file", "Create or overwrite a text file.", ["path", "content"], path=S, content=S)]
VIEW = _tool("view", "Look at an image or PDF page. Give x0,y0,x1,y1 as percentages to zoom into part of a drawing.", ["path"], path=S, page=dict(I, description="PDF page, from 1"), x0=I, y0=I, x1=I, y1=I)
READ = _tool("read_drawing", "Two independent readings of values from part of a drawing (percent box as in view). Says where they disagree.", ["path", "question"], path=S, question=S, page=I, x0=I, y0=I, x1=I, y1=I)
MCP = [_tool("app_tools", "Search the project applications' tools (email, documents, CAD and so on) by keyword.", ["query"], query=S), _tool("app_call", "Call one application tool.", ["name", "arguments"], name=S, arguments=dict(type="object"))]


def clip(t, n=CLIP):
    return t if len(t) <= n else f"{t[:n//2]}\n[... {len(t)-n} characters cut ...]\n{t[-n//2:]}"


def render(data: bytes, a: dict, side=1600) -> bytes:
    from PIL import Image
    if data[:4] == b"%PDF":
        import pypdfium2 as pdfium
        d = pdfium.PdfDocument(data); n = int(a.get("page") or 1)
        if not 1 <= n <= len(d): raise ValueError(f"the PDF has {len(d)} pages")
        p = d[n - 1]; w = max(abs((a.get("x1") or 100) - (a.get("x0") or 0)), 5) / 100
        im = p.render(scale=min(side / max(p.get_size()) / w, 12)).to_pil()
    else: im = Image.open(io.BytesIO(data))
    im = im.convert("RGB"); W, H = im.size
    b = [(a.get("x0") or 0) * W / 100, (a.get("y0") or 0) * H / 100, (a.get("x1") or 100) * W / 100, (a.get("y1") or 100) * H / 100]
    if not (b[2] > b[0] and b[3] > b[1]): raise ValueError("x1,y1 must be larger than x0,y0")
    im = im.crop([int(v) for v in b]); im.thumbnail((side, side)); o = io.BytesIO(); im.save(o, "PNG"); return o.getvalue()


class Toolbox:
    def __init__(self, session, model=None):
        self.s, self.m, self.catalog = session, model, None
        self.specs = BASE + ([VIEW] if C.on("vision") else []) + ([READ] if C.on("reread") else []) + (MCP if session.mcp_servers else [])

    async def _catalog(self):
        if self.catalog is None:
            self.catalog = {}
            for v in self.s.mcp_servers:
                c = taskbridge.MCPClient(self.s, v["url"]); await c.initialize()
                for t in await c.list_tools(): self.catalog[f"{v['name']}.{t['name']}"] = (c, t)
        return self.catalog

    async def _twice(self, data, a):
        """The second reading uses a different scale and a slightly wider crop, so both cannot repeat one blur."""
        wide = {**a, **{k: max(0, (a.get(k) or 0) - 4) for k in ("x0", "y0")}, **{k: min(100, (a.get(k) or 100) + 4) for k in ("x1", "y1")}}
        async def one(q, side):
            png = await asyncio.to_thread(render, data, q, side); m = image_message(png); m["content"][0]["text"] = a["question"] + '\nAnswer only as JSON {"item": "value with unit"}. Use null for anything you cannot read clearly.'
            r = await self.m.call([m], effort=C.READ_EFFORT, reserve=C.RESERVE); d = first_json(r.message.content); return d if isinstance(d, dict) else {}
        x, y = await asyncio.gather(one(a, 1600), one(wide, 2200)); norm = lambda v: re.sub(r"\s+", "", str(v)).lower()
        same = {k: v for k, v in x.items() if v is not None and k in y and norm(v) == norm(y[k])}
        return json.dumps(dict(agreed=same, disagree={k: [x.get(k), y.get(k)] for k in {**x, **y} if k not in same}))

    async def run(self, name, raw):
        """Returns (text, image bytes or None). Every failure becomes text the model can react to."""
        try:
            a = json.loads(raw or "{}")
            if not isinstance(a, dict): return "error: arguments must be a JSON object", None
            if name == "bash":
                r = await self.s.exec(a["command"], min(int(a.get("timeout_sec") or 120), 600))
                return clip(f"exit code {r['exit_code']}{' (timed out)' if r.get('timed_out') else ''}\n{r['output']}"), None
            if name == "read_file": return clip((await self.s.read_file(a["path"])).decode("utf-8", "replace")), None
            if name == "write_file": return f"wrote {await self.s.write_file(a['path'], a['content'])} bytes", None
            if name == "view":
                png = await asyncio.to_thread(render, await self.s.read_file(a["path"]), a)
                return "The image follows.", png
            if name == "read_drawing":
                data = await self.s.read_file(a["path"]); return await self._twice(data, a), None
            if name == "app_tools":
                q = a["query"].lower().split(); c = await self._catalog()
                hit = sorted(c, key=lambda k: -sum(w in (k + " " + (c[k][1].get("description") or "")).lower() for w in q))[:12]
                return clip(json.dumps([dict(name=k, description=(c[k][1].get("description") or "")[:400], arguments=c[k][1].get("inputSchema")) for k in hit])), None
            if name == "app_call":
                c = await self._catalog()
                if a["name"] not in c: return "error: unknown tool; search with app_tools first", None
                cl, t = c[a["name"]]; r = await cl.call_tool(t["name"], a.get("arguments") or {})
                return clip(r if isinstance(r, str) else json.dumps(r, default=str)), None
            return f"error: there is no tool named {name}", None
        except taskbridge.Cancelled: raise
        except Exception as e: return f"error: {type(e).__name__}: {str(e)[:500]}", None      # noqa: BLE001


def image_message(png):
    return dict(role="user", content=[dict(type="text", text="Image from the view tool:"), dict(type="image_url", image_url=dict(url="data:image/png;base64," + base64.b64encode(png).decode()))])
