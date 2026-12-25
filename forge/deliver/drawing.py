"""Dimensioned DXF drawings with a preview image."""
from __future__ import annotations
from pathlib import Path


def write(d: dict, path: Path, meta: dict) -> list[dict]:
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in (("OUTLINE", 7), ("DIMENSIONS", 3), ("TEXT", 2), ("FRAME", 8)):
        doc.layers.add(n, color=c)
    ms = doc.modelspace()
    pts = list(d.get("polygon", [])) + [p for l in d.get("lines", []) for p in l]
    for (cx, cy), r in d.get("circles", []): pts += [(cx - r, cy - r), (cx + r, cy + r)]
    x0, x1, y0, y1 = min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts)
    S = max(x1 - x0, y1 - y0)
    h = S / 38
    if d.get("polygon"): ms.add_lwpolyline(d["polygon"], close=True, dxfattribs={"layer": "OUTLINE", "lineweight": 50})
    for a, b in d.get("lines", []): ms.add_line(a, b, dxfattribs={"layer": "OUTLINE", "lineweight": 50})
    for c, r in d.get("circles", []): ms.add_circle(c, r, dxfattribs={"layer": "OUTLINE", "lineweight": 50})
    ov = {"dimtxt": h, "dimasz": h * .8, "dimexe": h * .4, "dimexo": h * .4, "dimgap": h * .3, "dimdec": 1, "dimtad": 1, "dimclrd": 3, "dimclrt": 3, "dimscale": 1, "dimlfac": 1}
    made, nh, nv, nr = [], 0, 0, 0
    for a, b, name in d.get("dims", []):
        if abs(b[0] - a[0]) >= abs(b[1] - a[1]):
            base, ang = (a[0], y0 - h * (3 + 3 * nh)), 0; nh += 1
        elif min(a[0], b[0]) > (x0 + x1) / 2:
            base, ang = (x1 + h * (3 + 4 * nr), a[1]), 90; nr += 1
        else:
            base, ang = (x0 - h * (3 + 4 * nv), a[1]), 90; nv += 1
        gap = abs(b[0] - a[0]) if ang == 0 else abs(b[1] - a[1])
        loc = None                                                       # text beside the arrows when it does not fit between them
        if gap < 3.5 * h: loc = (max(a[0], b[0]) + 3 * h, base[1]) if ang == 0 else (base[0], max(a[1], b[1]) + 3 * h)
        ms.add_linear_dim(base=base, p1=a, p2=b, angle=ang, location=loc, dimstyle="EZDXF", override=ov, dxfattribs={"layer": "DIMENSIONS"}).render()
        made.append(dict(name=name, mm=((b[0]-a[0])**2 + (b[1]-a[1])**2)**.5))
    ty = y0 - h * (3 + 3 * nh) - 3 * h
    rows = [d["title"], *d.get("notes", []), f"Project: {meta['project']}   Item: {meta['item']}", f"Status: {meta['status']}   All sizes in mm   Not for construction until checked by a qualified engineer"]
    for i, t in enumerate(rows): ms.add_text(t, height=h * (1.25 if i == 0 else .85), dxfattribs={"layer": "TEXT"}).set_placement((x0 - 8 * h, ty - i * 2 * h))
    w = max(len(r) for r in rows) * h * .85
    fx0, fx1 = x0 - h * (9 + 4 * max(nv - 1, 0)), max(x1 + h * (6 + 4 * nr), x0 - 8 * h + w)
    ms.add_lwpolyline([(fx0, ty - 2 * h * len(rows)), (fx1, ty - 2 * h * len(rows)), (fx1, y1 + 4 * h), (fx0, y1 + 4 * h)], close=True, dxfattribs={"layer": "FRAME"})
    doc.saveas(path)
    return made


def preview(dxf: Path, png: Path):
    import ezdxf
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    doc = ezdxf.readfile(dxf)
    fig = plt.figure(figsize=(8, 6))
    ax = fig.add_axes([0, 0, 1, 1])
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)).draw_layout(doc.modelspace())
    fig.savefig(png, dpi=130)
    plt.close(fig)
