"""Model calls: retries, context trimming, token accounting and prompt caching."""
import asyncio, json, os, re
import openai
from . import config as C

FULL = re.compile(r"context.?(length|window)|prompt is too long|maximum prompt length|exceed[^.]{0,40}(token|context)", re.I)
WAITS = (5, 15, 30, 60, 120, 240)
CLAUDE = "claude" in C.MODEL.lower()


class OutOfTime(Exception):
    pass


class Model:
    def __init__(self, session):
        self.s, self.used = session, dict(calls=0, input=0, output=0, cached=0)
        self.client = openai.AsyncOpenAI(max_retries=3, timeout=1800)

    @property
    def spent(self): return self.used["input"] - self.used["cached"] + self.used["output"]

    def _marked(self, ms):
        """Claude caches a prefix only where it is marked; other models do it by themselves."""
        if not CLAUDE: return ms
        out = list(ms)
        for i in {0, len(ms) - 1}:
            if isinstance(ms[i].get("content"), str) and ms[i]["content"]:
                out[i] = {**ms[i], "content": [dict(type="text", text=ms[i]["content"], cache_control=dict(type="ephemeral"))]}
        return out

    async def call(self, messages, tools=None, effort=None, reserve=0, must_answer=False):
        """One reply. Raises OutOfTime when fewer than `reserve` seconds remain."""
        waits, extra = iter(WAITS), dict(reasoning_effort=effort or C.EFFORT)
        while True:
            left = self.s.time_left()
            if left is not None and left <= reserve: raise OutOfTime
            args = dict(model=C.MODEL, messages=self._marked(messages), max_completion_tokens=C.MAX_OUTPUT, **extra)
            if tools: args |= dict(tools=tools, tool_choice="none" if must_answer else "auto")
            try:
                r = await asyncio.wait_for(self.client.chat.completions.create(**args), None if left is None else left - reserve)
            except asyncio.TimeoutError: raise OutOfTime from None
            except openai.APIError as e:
                code = getattr(e, "status_code", None)
                if code == 400 and FULL.search(str(e)) and trim(messages): continue
                if code == 400 and "reasoning_effort" in str(e) and extra: extra = {}; continue
                w = next(waits, None)
                if w is None or not (code is None or code in (408, 409, 429) or code >= 500): raise
                if left is not None: w = min(w, max(left - reserve, 0))
                await self.s.log(f"model call failed ({str(e)[:160]}); again in {w:.0f} s"); await asyncio.sleep(w); continue
            u = r.usage
            if u:
                cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
                for k, v in (("calls", 1), ("input", u.prompt_tokens), ("output", u.completion_tokens), ("cached", cached)): self.used[k] += v
                await self.s.usage(C.MODEL, u.prompt_tokens, u.completion_tokens, cached)
            if not r.choices: messages.append(dict(role="user", content="Continue.")); continue
            return r.choices[0]


def trim(ms, keep=800) -> bool:
    """Shortens the older half of the long tool results. Returns whether anything was cut."""
    long = [m for m in ms if m["role"] == "tool" and isinstance(m["content"], str) and len(m["content"]) > 2 * keep]
    for m in long[: max(1, len(long) // 2)]: m["content"] = m["content"][:keep] + "\n[older output shortened; run it again if you need it]"
    pics = [m for m in ms if m["role"] == "user" and isinstance(m["content"], list)]
    for m in pics[:-2]: m["content"] = "[an image you have already viewed was here]"
    return bool(long or pics[:-2])


def first_json(text):
    dec = json.JSONDecoder()
    for m in re.finditer(r"[\[{]", text or ""):
        try: return dec.raw_decode(text, m.start())[0]
        except ValueError: pass
    return None
