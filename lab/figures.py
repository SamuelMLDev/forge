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


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True); w = sys.argv[1] if len(sys.argv) > 1 else "all"
    if w in ("arch", "all"): arch()
