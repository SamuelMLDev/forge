"""Splits a brief into work items and finds how they depend on each other."""
from __future__ import annotations
import re
from forge.knowledge.understand import route

HEAD = re.compile(r"^\s*(?:#{1,4}\s+(.{3,80})|(?:\*\*)?((?:Part|Item|Task|Package|Component|Element|Section)\s+\w{1,3})\s*[:.)–-]+\s*(.{0,120})|(\d{1,2})[.)]\s+(.{3,300})|([A-Z])[.)]\s+(.{3,300}))$")
_N = r"(two|three|four|five|six|\d+)\s+"
LINK_A = re.compile(rf"\b(?:{_N}(?:such\s+)?)?(?:reactions?|end loads?|loads?|forces?|output)\b[^.;]{{0,40}}?\b(?:from|of|by)\s+(?:the |each |one |a )?(?:{_N}(?:of the |such |identical )?)?([A-Za-z][\w -]{{2,50}})", re.I)
LINK_B = re.compile(rf"\b(?:supports?|supporting|carr(?:y|ies|ying)|under)\s+(?:the |each |one |one end of the |a |both )?(?:{_N}(?:of the |such |identical )?)?([A-Za-z][\w -]{{2,50}})", re.I)
NUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def split(brief: str) -> tuple[str, list[tuple[str, str]]]:
    shared, blocks, cur = [], [], None
    for ln in brief.splitlines():
        m = HEAD.match(ln)
        if m:
            g = [x for x in m.groups() if x]
            explicit = not re.match(r"^\s*(\d|[A-Z][.)])", ln)
            title = g[-1] if len(g[-1]) < 60 else " ".join(g[-1].split()[:7])
            cur = [title.strip(" :*#."), [g[-1] + ("" if g[-1].rstrip().endswith((".", ":")) else ".")], explicit]
            blocks.append(cur)
        elif cur is None: shared.append(ln)
        else: cur[1].append(ln)
    return "\n".join(shared), [(t, "\n".join(b)) for t, b, _ in blocks]


def packages(docs, models, pack) -> list[dict]:
    """docs: [(name, text, kind)]. A block becomes its own item only if it reads as a design problem by itself."""
    th = pack["router"].get("threshold", 3.0)
    name, brief, _ = docs[0]
    shared, blocks = split(brief)
    good, rest = [], []
    for t, b in blocks:
        r = route(models, [(name, b)], pack)
        verb = re.search(r"\b(design|size|select|check|verify|find|determine|calculate|choose|specify|dimension)\b", b, re.I)
        (good if r and r[0][0] >= th + 1.5 and verb else rest).append((t, b, r))
    if len(good) < 2:
        return [dict(id="P1", title=None, docs=[(n, t) for n, t, _ in docs], links={})]
    common = shared + "\n" + "\n".join(b for _, b, _ in rest)
    out = []
    for i, (t, b, _) in enumerate(good):
        out.append(dict(id=f"P{i+1}", title=t, docs=[(name, b), (f"{name} (shared part)", common)], links={}))
    for n, t, _ in docs[1:]:                                             # attachments go to the items they mention, else to all
        w = set(re.findall(r"[a-z]{4,}", (n + " " + t).lower()))
        hit = [k for k in out if len(w & set(re.findall(r"[a-z]{4,}", k["title"].lower()))) >= 1]
        for k in hit or out: k["docs"].append((n, t))
    stop = {"design", "size", "select", "check", "steel", "the", "for", "part", "item", "a", "and", "main"}
    words = lambda s: {w.rstrip("s") for w in re.findall(r"[a-z]\w*", s.lower())} - stop
    for k in out:
        body = k["docs"][0][1]                                         # both phrasings are tried; the largest stated multiple counts
        found = [(m.group(1) or m.group(2), m.group(3)) for m in LINK_A.finditer(body)] + [(m.group(1), m.group(2)) for m in LINK_B.finditer(body) if not re.match(r"reaction|load|force|weight", m.group(2), re.I)]
        for q, named in found:
            target = words(named)
            best = max((o for o in out if o is not k), key=lambda o: len(words(o["title"]) & target), default=None)
            if best and words(best["title"]) & target:
                n = NUM.get((q or "").lower(), int(q) if q and q.isdigit() else 1)
                k["links"][best["id"]] = max(n, k["links"].get(best["id"], 1))
    return out


def order(pk: list[dict]) -> list[dict]:
    done, todo = [], list(pk)
    while todo:
        k = next((k for k in todo if all(l in [d["id"] for d in done] for l in k["links"])), None)
        if k is None:
            k = todo[0]
            k["cycle"] = [l for l in k["links"] if l not in [d["id"] for d in done]]
            for l in k["cycle"]: k["links"].pop(l)
        done.append(k); todo.remove(k)
    return done
