"""Double extraction: two independent readings of the brief, compared by code. Only the brief is read here; files settle differences."""
import asyncio, re
from .llm import first_json
from . import config as C

ASK = ("List every requirement in this engineering brief as JSON: {\"items\":[{\"id\":\"R1\",\"kind\":\"hard|constraint|objective|deliverable|content\",\"text\":\"one requirement\",\"quote\":\"exact words from the brief\"}],\"files\":[\"full path of each file to deliver\"]}. "
       "Include file names and formats, limits, units, codes, assumptions to state, and anything an expert marker would look for. {angle}")
ANGLES = ("Work from the first line to the last.", "Work from the outputs back to what each one must satisfy, and look for requirements hidden in side remarks.")
STOP = set("the a an of to in and or for with be is are must shall should each every all any by on at as from that this it its".split())


def words(t): return {w for w in re.findall(r"[a-z0-9][a-z0-9._/-]*", (t or "").lower()) if w not in STOP}


def clean(items, brief):
    """Drops anything whose quote is not in the brief: an invented requirement is worse than a missing one."""
    flat = re.sub(r"\s+", " ", brief).lower(); out = []
    for i in items if isinstance(items, list) else []:
        if isinstance(i, dict) and i.get("text") and re.sub(r"\s+", " ", str(i.get("quote", ""))).strip().lower()[:200] in flat and len(str(i.get("quote", ""))) > 5: out.append(i)
    return out


def merge(a, b):
    """Pairs items by overlap of their quotes. Returns (agreed, found once)."""
    once, both, left = [], [], list(b)
    for x in a:
        q = words(x["quote"]); best = max(left, key=lambda y: len(q & words(y["quote"])) / max(len(q | words(y["quote"])), 1), default=None)
        r = 0 if best is None else len(q & words(best["quote"])) / max(min(len(q), len(words(best["quote"]))), 1)
        if r >= .6: both.append(x); left.remove(best)
        else: once.append(x)
    return both, once + left


def named(files, brief):
    """Output paths the reading gives, if the file name (and the folder, when there is one) really appears in the brief. May be relative."""
    def ok(p):
        if not isinstance(p, str) or not re.fullmatch(r"/?([^/\s*<>{}]+/)*[^/\s*<>{}]+\.\w{2,5}", p): return False
        d, _, f = p.removeprefix("./").rpartition("/"); return f in brief and d.strip("/") in brief
    return [p.removeprefix("./") for p in files if ok(p)] if isinstance(files, list) else []


async def requirements(model, brief):
    async def one(angle):
        m = [dict(role="system", content="You read engineering briefs precisely."), dict(role="user", content=ASK.replace("{angle}", angle) + "\n\n" + brief)]
        r = await model.call(m, effort=C.READ_EFFORT, reserve=C.RESERVE); d = first_json(r.message.content); d = d if isinstance(d, dict) else dict(items=d)
        return clean(d.get("items"), brief), named(d.get("files"), brief)
    (a, f), (b, g) = await asyncio.gather(*[one(x) for x in ANGLES])
    both, once = merge(a, b)
    line = lambda i: f"- [{i.get('kind', '?')}] {str(i['text'])[:160]}"                 # the brief itself is in the conversation, so these stay short
    return "Agreed by two readings of the brief:\n" + "\n".join(map(line, both)) + ("\nFound by only one reading; settle these from the brief and files:\n" + "\n".join(map(line, once)) if once else ""), dict(agreed=len(both), once=len(once), files=[p for p in f if p in g])
