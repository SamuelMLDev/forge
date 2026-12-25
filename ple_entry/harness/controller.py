"""Runs one task: scout, read, work, check, repair, restore the best answer, finish. Always ends with an answer."""
import asyncio, json, posixpath, re, shlex
from pathlib import Path
import taskbridge
from . import config as C
from .llm import Model, OutOfTime, trim
from .reading import requirements
from .tools import Toolbox, image_message

PAYLOAD = Path(__file__).resolve().parents[1] / "payload"
KIT = "/tmp/pe"

SYSTEM = """You are a senior engineer completing a task in a Linux container without internet. Bash starts in {workdir}. Choose your own approach.

What gets full marks here:
- One broken hard rule loses the objective score, so satisfy every hard rule first, slightly inside each limit. Where a rule, unit, datum or rounding can be read two ways, satisfy both; if you cannot, take the best-supported reading and say why.
- Compute with code, never by hand. For design choices, write the variables, rules and objective as code and search; do not guess final numbers.
- Files can be outdated or contradict each other. Decide which governs, and record why.
- Reports are marked by an expert: state inputs with their source file, formulas, code clauses, units, assumptions, results and limitations plainly. Recompute critical numbers a second way.
- Write each deliverable at the exact path, name and format asked for, and leave nothing extra there.
{kit}
When everything is finished, reply without calling a tool: a short summary of each deliverable, where it is and the key results."""

KITNOTE = """
Helpers are in /tmp/pe (never a deliverable): `python3 /tmp/pe/pekit.py help` lists engineering functions and shows how to write a checker.
If the task has rules a program can test, write /tmp/pe/check.py early, from the brief, before trusting any design. It must read the finished deliverables from disk. Then run `python3 /tmp/pe/pekit.py check`. The harness runs it again after you finish."""

REVIEW = """You are checking finished engineering work with fresh eyes. You have only the brief and the files. Do not change any file.
Report a fault only if you can prove it: quote the requirement, and show the command and output, or the recalculation, that contradicts it. No style opinions.
Reply PASS if you can prove no fault, otherwise a numbered list of proven faults."""


class Run:
    def __init__(self, session):
        self.s, self.m, self.t = session, Model(session), None
        self.t = Toolbox(session, self.m)
        self.paths, self.best, self.facts, self.recent, self.guess = [], None, {}, [], set()

    async def sh(self, cmd, t=120):
        try: r = await self.s.exec(cmd, t); return r["exit_code"], r["output"]
        except taskbridge.TaskError as e: return 1, str(e)

    def late(self, reserve):
        left = self.s.time_left()
        return (left is not None and left < reserve) or self.m.spent > C.TOKEN_BUDGET

    # ---- conversation loop
    async def talk(self, ms, tools, reserve, final=False, turns=None):
        nudges = idle = 0
        for turn in range(turns or C.MAX_TURNS):
            stop = self.late(reserve) or turn == (turns or C.MAX_TURNS) - 1
            if stop: ms.append(dict(role="user", content="Time or budget for this step is used up. Reply now with your answer; no more tools."))
            try: c = await self.m.call(ms, tools, reserve=min(60, reserve) if stop else reserve, must_answer=stop)
            except OutOfTime:
                if stop: return self.s.final_message if final else ""
                continue
            msg = c.message; keep = msg.model_dump(exclude_none=True)
            if final and msg.content: self.s.final_message = msg.content
            if stop or not msg.tool_calls:
                keep.pop("tool_calls", None)
                if msg.content: ms.append(keep)
                if not stop and final and msg.content and idle < 4 and C.on("guard") and await self.nothing_written():
                    idle += 1; ms.append(dict(role="user", content="No file has been created or changed yet, so the task is not done. Do not describe the next step: do it now with a tool call.")); continue
                if stop or (msg.content and c.finish_reason != "length") or nudges >= 3: return msg.content or ""
                nudges += 1; ms.append(dict(role="user", content="Continue, and finish with your answer.")); continue
            nudges = 0; ms.append(keep); pics = []
            for k in keep["tool_calls"]:
                f = k["function"]
                try: f["arguments"] = json.dumps(json.loads(f.get("arguments") or "{}"))
                except ValueError: f["arguments"] = "{}"
                await self.s.log(f"{f['name']} {f['arguments'][:200]}")
                text, png = await self.t.run(f["name"], f["arguments"])
                ms.append(dict(role="tool", tool_call_id=k["id"], content=text + self.loop_note(f, text)))
                if png: pics.append(image_message(png))
            ms += pics
        return ""

    def loop_note(self, f, text):
        if not C.on("loops"): return ""
        key = (f["name"], f["arguments"], hash(text)); self.recent = (self.recent + [key])[-12:]
        n = self.recent.count(key)
        return "\n[You have done exactly this several times with the same result. Change approach.]" if n >= 3 else ""

    async def nothing_written(self):
        """True only when the working folder is untouched since the start (helper files in /tmp do not count)."""
        code, out = await self.sh(f"find {shlex.quote(self.s.workdir)} /app /filesystem -type f -newer {KIT}/start -print -quit 2>/dev/null; echo end")
        return code == 0 and out.strip() == "end" and (await self.sh(f"test -f {KIT}/start"))[0] == 0

    # ---- code-only steps
    async def setup(self):
        note = []; await self.sh(f"mkdir -p {KIT} && touch {KIT}/start")
        if C.on("library") or C.on("twin") or C.on("scout"):
            for f in PAYLOAD.glob("*.py"): await self.s.write_file(f"{KIT}/{f.name}", f.read_bytes())
        if C.on("scout"):
            code, out = await self.sh(f"python3 {KIT}/scout.py {shlex.quote(self.s.workdir)} /filesystem /app{" --conflicts" if C.on("conflicts") else ""} 2>/dev/null")
            if code == 0 and out.strip(): note.append("## Files found (by code)\n" + out[:9000])
        return note

    async def verdict(self):
        """Runs the model's checker and the deliverable guard. Returns (problems, checker result or None)."""
        bad, res = [], None
        if C.on("twin") and (await self.sh(f"test -f {KIT}/check.py"))[0] == 0:
            code, out = await self.sh(f"cd {KIT} && python3 pekit.py check --json", 600)
            line = next((l for l in reversed(out.splitlines()) if l.startswith("{")), None)
            res = json.loads(line) if line else None
            if res is None: bad.append("the checker crashed:\n" + out[-1500:])
            else:
                bad += [f"rule {r['id']} fails: {r['note']}" for r in res["rules"] if not r["ok"] and r["kind"] == "hard"]
                bad += [f"the checker accepts a design that breaks {x}, so it cannot be trusted there" for x in res["blind"]]
        if C.on("guard"):
            for p in list(self.paths):
                code, out = await self.sh(f"python3 {KIT}/scout.py --guard {shlex.quote(p)}")
                if not code: continue
                if p in self.guess and "is missing" in out:                      # the location was inferred: mention it once, then let it go
                    self.paths.remove(p); bad.append(f"{p} does not exist. If the brief asks for this file there, write it"); continue
                bad.append(out.strip()[-400:] or f"{p} is missing")
        return bad, res

    async def save_best(self, res):
        """Best-so-far vault: only a passing set of files gets in, and only a better one replaces it."""
        if not C.on("vault") or not self.paths: return
        score = (res or {}).get("objective")
        if self.best is not None and (score is None or (self.best["score"] is not None and score <= self.best["score"])): return
        q = " ".join(map(shlex.quote, self.paths))
        code, _ = await self.sh(f"rm -rf {KIT}/vault.new && mkdir -p {KIT}/vault.new && cp -a --parents {q} {KIT}/vault.new/ && rm -rf {KIT}/vault && mv {KIT}/vault.new {KIT}/vault")
        if code == 0: self.best = dict(score=score, message=self.s.final_message)

    async def restore(self):
        code, _ = await self.sh(" && ".join(f"cp -f {KIT}/vault{shlex.quote(p)} {shlex.quote(p)}" for p in self.paths))   # file by file: an ordinary user cannot touch "/" itself
        if code == 0: self.s.final_message = self.best["message"] or self.s.final_message
        await self.s.log(f"restored the best passing files: {code == 0}")

    def tips(self, res):
        """Said once, only about things code can see: tight limits, the other reading of a rule, and room left in the objective."""
        t = []
        if C.on("margins"):
            if res.get("tight"): t.append(f"{', '.join(res['tight'])}: passes with almost no margin. A marker's rounding could fail it; leave a small margin if it costs little.")
            t += [f"rule {r['id']} fails under its other reading ({r['note']}). Satisfy both readings if that is affordable, otherwise state why yours governs." for r in res["rules"] if r["kind"] == "alt" and not r["ok"]]
        if C.on("improve") and res.get("objective") is not None:
            if res.get("gap") is not None and res["gap"] > .02: t.append(f"the proven bound leaves a gap of {res['gap']:.1%}. Search further (other starting points, exact enumeration), or prove a tighter bound.")
            elif not res.get("bounded"): t.append("the objective has no proven bound. Enumerate exactly if the choices are finite, otherwise search again from several different starts, and keep the better design.")
        return t

    def unchecked(self):
        """Finishing without any executable check is the commonest way to be confidently wrong, so it is questioned once."""
        if not C.on("twin"): return []
        return ["you finished without /tmp/pe/check.py. If any requirement can be tested by a program (values, limits, geometry, formats, totals), write that checker now, one rule per requirement with a broken design for each, run `python3 /tmp/pe/pekit.py check`, and fix what it finds. Otherwise reopen every deliverable, compare it with the brief line by line, and correct what is missing or thin."]

    def in_doubt(self, bad, res):
        """Worth a second pair of eyes: checks failed earlier, nothing executable backs the result, or a key value has a single source."""
        return self.facts.get("failed_before", False) or res is None or bool(res.get("single_source"))

    # ---- the task
    async def solve(self):
        brief = self.s.instruction; notes = await self.setup()
        self.paths = deliverable_paths(brief)
        if C.on("double"):
            try: t, self.facts = await requirements(self.m, brief); notes.append("## Requirements\n" + t); self.guess = {posixpath.join(self.s.workdir, p) for p in self.facts["files"]} - set(self.paths); self.paths += sorted(self.guess)
            except OutOfTime: raise
            except Exception as e: await self.s.log(f"requirement reading failed: {e}")            # noqa: BLE001
        ms = [dict(role="system", content=SYSTEM.format(workdir=self.s.workdir, kit=KITNOTE if C.on("twin") or C.on("library") else "")), dict(role="user", content="\n\n".join([brief, *notes]))]
        total = self.s.time_left() or 21600
        await self.talk(ms, self.t.specs, max(C.RESERVE, total * .2), final=True)
        reviewed = nudged = False
        for i in range(C.FIX_ROUNDS + 1):
            bad, res = await self.verdict()
            await self.s.log("LAB" + json.dumps(dict(round=i, problems=len(bad), predicted=res and res["predicted"], objective=res and res["objective"], blind=res and len(res["blind"]))))
            self.facts["failed_before"] = self.facts.get("failed_before", False) or bool(bad)
            if not bad and not nudged and not self.late(total * .15):
                nudged = True; tips = self.tips(res) if res else self.unchecked()
                if tips:
                    await self.save_best(res); bad = tips
            elif not bad: nudged = True
            if not bad:
                await self.save_best(res)
                if not (C.on("reviewer") and not reviewed and self.in_doubt(bad, res) and not self.late(total * .1)): break
                reviewed = True
                v = await self.talk([dict(role="system", content=REVIEW), dict(role="user", content=brief)], self.t.specs[:2] + [t for t in self.t.specs if t["function"]["name"] == "view"], max(C.RESERVE, total * .08), turns=40)
                if not v.strip() or v.strip().strip("*. ").upper().startswith("PASS"): break
                bad = ["An independent reviewer reports these proven faults. Verify each, then fix the real ones:\n" + v]
            if i == C.FIX_ROUNDS or self.late(C.RESERVE + 60): break
            ms.append(dict(role="user", content="Checks after you finished found these points:\n- " + "\n- ".join(bad[:12]) + "\nFix the deliverables, or the checker if the checker is what is wrong. Then reply with the updated summary."))
            await self.talk(ms, self.t.specs, C.RESERVE, final=True)
        if self.best is not None and (await self.verdict())[0]: await self.restore()


def deliverable_paths(brief):
    """Absolute file paths the brief says to write. Used only for the vault and guard, so a missed path costs nothing."""
    out = []
    for m in re.finditer(r"(?<![\w/])(/[\w.@+-]+(?:/[\w.@+-]+)+\.[A-Za-z0-9]{2,5})\b", brief):
        near = brief[max(0, m.start() - 160):m.end() + 60]
        if re.search(r"\b(write|save|create|submit|deliver\w*|output|produce|place|final|package)\b", near, re.I) and m.group(1) not in out: out.append(m.group(1))
    return [p for p in out if re.search(r"/(output|outputs|submission|submissions|deliverables?|results?)/|/submission\.", p)] or []


async def solve(session):
    run = Run(session)
    try: await run.solve()
    except OutOfTime: pass
    except taskbridge.Cancelled: pass
    except Exception as e:                                                       # noqa: BLE001 - a crash must still deliver what exists
        await session.log(f"harness error: {type(e).__name__}: {str(e)[:500]}")
        if not run.m.used["calls"]: raise                                        # nothing was produced: let the evaluator see the failure
    try:
        if run.best is not None and not session.cancelled.is_set() and (await run.verdict())[0]: await run.restore()
        await session.log("LAB" + json.dumps(dict(totals=run.m.used)))
    except Exception: pass                                                       # noqa: BLE001,E701
    return session.final_message or "The files written so far are at the paths the task asked for."
