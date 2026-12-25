"""Final inspection. Reopens every delivered file with a reader and compares it with the calculated values. Trusts nothing it is told."""
from __future__ import annotations
import re
from pathlib import Path
from forge.verify.checks import recheck

JUNK = re.compile(r"\b(nan|None|TODO|TBD|lorem|Traceback|undefined)\b")


def inspect(out: Path, project: dict) -> list[dict]:
    res = []
    def rec(f, what, ok, note=""): res.append(dict(file=f, check=what, ok=bool(ok), note=str(note)[:200]))
    want = [project["status"]] + [c["shown"] for k in project["packages"] if k["kind"] == "design" for c in k["checks"]] + [r["shown"] for k in project["packages"] if k["kind"] == "chain" for r in k["results"]]
    sq = lambda s: re.sub(r"\s+", "", s)
    for name in ("report.docx", "report.pdf"):
        p = out / name
        try:
            if name.endswith("docx"):
                import docx
                d = docx.Document(str(p))
                t = "\n".join(q.text for q in d.paragraphs) + "\n" + "\n".join(c.text for tb in d.tables for r in tb.rows for c in r.cells)
            else:
                import pypdfium2 as pdfium
                pdf = pdfium.PdfDocument(str(p))
                t = "\n".join(pg.get_textpage().get_text_range() for pg in pdf)
                blank = [i + 1 for i, pg in enumerate(pdf) if len(pg.get_textpage().get_text_range().strip()) < 15 and pg.count_objects() < 3 if hasattr(pg, "count_objects")]
                rec(name, "no blank pages", not blank, blank)
            miss = [w for w in want if sq(w) not in sq(t)]
            rec(name, f"all {len(want)} calculated values appear", not miss, miss[:4])
            j = JUNK.search(t)
            rec(name, "no leftover or empty values", not j, j.group() if j else "")
        except Exception as e:                                           # noqa: BLE001 - an unreadable file is a finding
            rec(name, "opens", False, e)
    try:
        import openpyxl
        wb, wf = openpyxl.load_workbook(out / "calculations.xlsx", data_only=True), openpyxl.load_workbook(out / "calculations.xlsx")
        bad = []
        for k in project["packages"]:
            if k["kind"] != "design": continue
            ws = wb[k["id"]]
            for i, c in enumerate(k["checks"]):
                r = i + 2
                v, op, lim, got = ws.cell(r, 3).value, ws.cell(r, 5).value, ws.cell(r, 6).value, ws.cell(r, 9).value
                ok = v <= lim + 1e-9 * abs(lim) if op == "<=" else v >= lim - 1e-9 * abs(lim)
                if (got == "Pass") != ok or not str(wf[k["id"]].cell(r, 9).value).startswith("="): bad.append(c["id"])
        rec("calculations.xlsx", "check results recomputed from the cells", not bad, bad)
        errs = [c.coordinate for ws in wb for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("#")]
        rec("calculations.xlsx", "no error cells", not errs, errs[:4])
    except Exception as e:                                               # noqa: BLE001
        rec("calculations.xlsx", "opens", False, e)
    for k in project["packages"]:
        if k["kind"] != "design": continue
        if k.get("files", {}).get("dxf"):
            f = k["files"]["dxf"]
            try:
                import ezdxf
                doc = ezdxf.readfile(out / f)
                a = doc.audit()
                rec(f, "drawing file is valid", not a.has_errors, a.errors[:2])
                got = [abs(float(getattr(e.get_measurement(), "x", e.get_measurement()))) for e in doc.modelspace().query("DIMENSION")]
                off = [d for d, g in zip(k["dims"], got) if abs(d["mm"] - g) > 1e-3 * max(d["mm"], 1)]
                rec(f, "dimensions match the design", len(got) == len(k["dims"]) and not off, off)
                from PIL import Image
                import numpy as np
                im = np.asarray(Image.open(out / k["files"]["png"]).convert("L"))
                ink = (im < 200).mean()
                edge = np.concatenate([im[0], im[-1], im[:, 0], im[:, -1]])
                rec(k["files"]["png"], "drawing is visible and inside the sheet", .002 < ink < .5 and (edge < 200).mean() < .02, f"ink {ink:.3f}")
            except Exception as e:                                       # noqa: BLE001
                rec(f, "opens", False, e)
        if k.get("files", {}).get("step"):
            f = k["files"]["step"]
            try:
                from forge.deliver.cad import inspect_step
                s, spec = inspect_step(out / f), k["solid"]
                vol = s["volume_mm3"] / 1e9
                if spec.get("mass_output"): a, b, what = vol * spec["density"], k["results_all"][spec["mass_output"]], "mass"
                elif spec.get("volume_output"): a, b, what = vol, k["results_all"][spec["volume_output"]], "volume"
                else: a, b, what = vol / (spec["extrude"] / 1e3), k["results_all"][spec["area_output"]], "area"
                rec(f, f"solid is valid and its {what} matches the calculation", s["valid"] and s["solids"] == 1 and abs(a - b) <= 2e-3 * b, f"{a:.6g} against {b:.6g}")
            except Exception as e:                                       # noqa: BLE001
                rec(f, "opens", False, e)
        if k.get("files", {}).get("certificate"):
            try:
                p = recheck(out / k["files"]["certificate"])
                rec(k["files"]["certificate"], "certificate recomputes", not p, p)
            except Exception as e:                                       # noqa: BLE001
                rec(k["files"]["certificate"], "certificate recomputes", False, e)
    return res
