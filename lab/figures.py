"""Draws the three required figures and the cover from recorded results only. usage: figures.py [arch|plots|all]"""
import json, sys
from collections import defaultdict
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
ROOT = Path(__file__).resolve().parents[1]; OUT = ROOT / "ple_entry/docs"; RES = ROOT / "lab/results"
INK, SOFT, GRID, BLUE, ORANGE = "#191919", "#666666", "#e6e6e6", "#257de0", "#f47230"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False})
rows = lambda n: [json.loads(l) for l in (RES / f"{n}.jsonl").read_text().splitlines()] if (RES / f"{n}.jsonl").exists() else []


def box(ax, x, y, w, h, title, text, face="#ffffff", edge="#c9c9c9"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=.09", fc=face, ec=edge, lw=1.2))
    ax.text(x + .16, y + h - .16, title, weight="bold", va="top", size=11); ax.text(x + .16, y + h - .5, text, va="top", size=9.2, color=SOFT, linespacing=1.4)


def arch():
    fig, ax = plt.subplots(figsize=(13, 7.4)); ax.set_xlim(0, 13); ax.set_ylim(0, 7.4); ax.axis("off")
    ax.text(.2, 7.15, "One capable agent, wrapped in checks that run as code", size=16, weight="bold", va="top")
    ax.text(.2, 6.74, "Blue boxes call the model. White boxes are plain code and cost no tokens.", size=10.5, color=SOFT, va="top")
    M = dict(face="#e6f1fe", edge=BLUE); W, H, y1, y2 = 2.85, 1.72, 4.55, 1.75
    box(ax, .2, y1, W, H, "1  Scout", "file inventory, revisions,\ntables that contradict each\nother across files")
    box(ax, 3.45, y1, W, H, "2  Read twice", "two independent readings;\na requirement must quote\nthe brief to be kept", **M)
    box(ax, 6.7, y1, W, H, "3  Engineer", "shell, files, drawing views,\nproject apps, engineering\nlibrary with exact solvers", **M)
    box(ax, 9.95, y1, W, H, "4  Grader twin", "rules and objective as code;\nit must reject a broken\ndesign for every hard rule")
    box(ax, 9.95, y2, W, H, "5  Guard and vault", "reopen each deliverable;\nkeep the best set that\npasses, never a worse one")
    box(ax, 6.7, y2, W, H, "6  Repair", "failed rules, blind checks,\nthin margins and gap to a\nproven bound go back once", **M)
    box(ax, 3.45, y2, W, H, "7  Fresh-eyes review", "only when in doubt; sees\nthe brief and files, must\nprove each fault", **M)
    box(ax, .2, y2, W, H, "8  Deliver", "restore the best passing\nfiles; always end with\nan answer")
    a = dict(arrowstyle="-|>", color=SOFT, lw=1.4, shrinkA=0, shrinkB=0)
    for x in (.2, 3.45, 6.7): ax.annotate("", (x + W + .38, y1 + H / 2), (x + W + .04, y1 + H / 2), arrowprops=a)
    ax.annotate("", (9.95 + W / 2, y2 + H + .04), (9.95 + W / 2, y1 - .04), arrowprops=a)
    for x in (9.95, 6.7, 3.45): ax.annotate("", (x - .38, y2 + H / 2), (x - .04, y2 + H / 2), arrowprops=a)
    ax.annotate("", (6.7 + W / 2, y1 - .04), (6.7 + W / 2, y2 + H + .04), arrowprops=a); ax.text(6.7 + W / 2 + .1, (y1 + y2 + H) / 2, "up to 3 rounds", size=9, color=SOFT, va="center")
    ax.text(.2, 1.2, "Every feature has a name and an off switch (FORGE_OFF), so its effect can be measured. The harness never reads graders or reference answers.", size=10, color=SOFT)
    ax.text(.2, .85, "It runs in the competition's own container, 2 CPUs and 4 GB, and reaches only the declared model.", size=10, color=SOFT)
    fig.savefig(OUT / "architecture.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)


PRICE = dict(input=3.00, output=15.00, cached=.15)     # US$ per million tokens: Google's list price for Gemini 4 Neon, December 2026
def cost(r):
    g = r.get("gateway") or {}; c = min(g.get("cached", 0), g.get("input", 0)); return ((g.get("input", 0) - c) * PRICE["input"] + c * PRICE["cached"] + g.get("output", 0) * PRICE["output"]) / 1e6


def paired(rs, key):
    """Only (task, model) pairs that both variants attempted, so the comparison is on the same work."""
    by = defaultdict(lambda: defaultdict(list))
    for r in rs: by[key(r)][r["variant"]].append(r)
    return {k: v for k, v in by.items() if {"ours", "template"} <= set(v)}


def outcome(r):
    if r.get("score", 0) >= .999: return "full marks"
    if (r.get("score") or 0) > 0: return "partial score"
    if (r.get("gateway") or {}).get("dead"): return "free quota ran out"
    if r.get("timed_out"): return "time limit"
    if not r.get("files_left"): return "stopped with no file written"
    return "files written, no credit"


def plots():
    rs = [r for r in rows("official") if r.get("measured") and "files_left" in r]
    pr = paired(rs, lambda r: (r["task"], r["model"])); mean = lambda x: sum(x) / len(x)
    fig, ax = plt.subplots(figsize=(8.6, 5.2)); models = sorted({k[1] for k in pr})
    marks = dict(zip(models, "osD^v"))
    for v, col, name in (("ours", BLUE, "FORGE entry"), ("template", ORANGE, "official template")):
        for m in models:
            q = [r for k, x in pr.items() if k[1] == m for r in x[v]]; X, Y = mean([cost(r) for r in q]), mean([r["score"] for r in q])
            ax.scatter([X], [Y], s=90, color=col, marker=marks[m], edgecolor="white", linewidth=1.5, zorder=3); ax.annotate(f"{name}, {m} (n={len(q)})", (X, Y), xytext=(8, 7 if v == "ours" else -14), textcoords="offset points", size=9.5, color=INK)
    ax.set_xlabel("Mean cost per task if the same tokens were billed at Gemini 4 Neon list prices (US$)"); ax.set_ylabel("Mean official score, 0 to 1"); ax.grid(color=GRID, lw=.8); ax.set_axisbelow(True); ax.set_ylim(bottom=-.02); ax.set_xlim(left=0); ax.margins(x=.3, y=.25)
    ax.set_title("Score against cost, same practice tasks and model for both", loc="left", weight="bold", size=13); fig.savefig(OUT / "score_vs_cost.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)
    order = ["full marks", "partial score", "files written, no credit", "time limit", "free quota ran out", "stopped with no file written"]
    tasks = {r["task"] for r in rs}; fig, axs = plt.subplots(1, 2, figsize=(11, 4), sharey=True, sharex=True)
    for ax, v, col, name in zip(axs, ("ours", "template"), (BLUE, ORANGE), ("FORGE entry", "official template")):
        q = [r for x in pr.values() for r in x[v]]; n = [sum(outcome(r) == o for r in q) for o in order]
        ax.barh(order[::-1], n[::-1], color=col, height=.62); ax.set_title(f"{name}, {len(q)} runs", loc="left", weight="bold", size=12); ax.spines["left"].set_visible(False); ax.tick_params(length=0); ax.set_xticks([])
        for i, c in enumerate(n[::-1]): ax.text(c + .08, i, str(c), va="center", color=INK)
    fig.text(.01, -.04, f"{29 - len(tasks)} of the 29 practice tasks were not attempted: free compute could not hold them. They count as 0 in a full score.", color=SOFT, size=10)
    fig.tight_layout(); fig.savefig(OUT / "failure_breakdown.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True); w = sys.argv[1] if len(sys.argv) > 1 else "all"
    if w in ("arch", "all"): arch()
    if w in ("plots", "all"): plots()
