"""Turn input files into text plus structured facts. Tables become 'name = value unit' lines so one extractor serves all formats."""
from __future__ import annotations
import csv, json, math, re, shutil, subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Document:
    name: str
    kind: str
    text: str
    facts: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _row_lines(rows) -> list[str]:
    """Understands name|value|unit rows and header rows with units in brackets."""
    rows = [["" if c is None else str(c).strip() for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    out, hdr = [], None
    num = re.compile(r"^[-+]?[\d.,]+(?:[eE][-+]?\d+)?$")
    for r in rows:
        cells = [c for c in r if c]
        nums = [c for c in cells if num.match(c)]
        if not nums:
            if len(cells) >= 2 and not any(re.search(r"\d", c) for c in cells):
                hdr = r
            else:
                out.append(" ".join(cells) + ".")
            continue
        if num.match(cells[0]) and hdr and len(nums) >= 2:
            for h, c in zip(hdr, r):
                m = re.match(r"(.*?)\s*[\[(](.*?)[\])]\s*$", h)
                if c and num.match(c):
                    out.append(f"{m.group(1) if m else h} = {c} {m.group(2) if m else ''}.")
            continue
        i = next(k for k, c in enumerate(cells) if num.match(c))
        name, val, rest = " ".join(cells[:i]), cells[i], cells[i + 1:]
        m = re.match(r"(.*?)\s*[\[(](.*?)[\])]\s*$", name)
        unit = rest[0] if rest and len(rest[0]) < 12 else ""
        if m and not unit:
            name, unit = m.group(1), m.group(2)
        note = " ".join(rest[1:] if unit and rest and unit == rest[0] else rest)
        out.append(f"{name} = {val} {unit}" + (f" ({note})" if note else "") + ".")
    return out


def _flatten(d, prefix=""):
    if isinstance(d, dict):
        if set(d) >= {"value"}:
            yield f"{prefix} = {d['value']} {d.get('unit', '')}."
        else:
            for k, v in d.items():
                yield from _flatten(v, str(k).replace("_", " "))
    elif isinstance(d, list):
        for v in d:
            yield from _flatten(v, prefix)
    else:
        yield f"{prefix} = {d}."


def read_dxf(p: Path) -> Document:
    import ezdxf
    doc = ezdxf.readfile(p)
    lines, warns, dims = [], [], []
    for e in doc.modelspace():
        t = e.dxftype()
        if t in ("TEXT", "MTEXT"):
            s = e.dxf.text if t == "TEXT" else e.plain_text()
            if s.strip():
                lines.append(s.strip().rstrip(".") + ".")
        elif t == "DIMENSION":
            meas = e.get_measurement()
            meas = float(meas) if isinstance(meas, (int, float)) else float(abs(meas))
            txt = (e.dxf.text or "").strip()
            dims.append({"measured": meas, "text": txt, "layer": e.dxf.layer})
            m = re.search(r"\d+(?:\.\d+)?", txt.replace("<>", ""))
            if m and abs(float(m.group()) - meas) > 0.01 * max(meas, 1e-9):
                warns.append(f"dimension text '{txt}' does not match the drawn length {meas:.4g} (layer {e.dxf.layer})")
            label = re.sub(r"[-+]?\d+(?:\.\d+)?|<>|mm", " ", txt).strip(" =:")
            if not label and e.dxf.layer not in ("0", "DIM", "DIMS", "DIMENSIONS", "Defpoints"):
                label = e.dxf.layer.replace("_", " ").lower()
            if label:
                lines.append(f"{label} = {float(m.group()) if m else meas:g} mm.")
    return Document(p.name, "dxf", "\n".join(lines), {"dimensions": dims}, warns)


def read_step(p: Path) -> Document:
    from forge.deliver.cad import inspect_step
    f = inspect_step(p)
    x, y, z = f["bbox_mm"]
    return Document(p.name, "step", f"CAD solid overall size = {x:.4g} x {y:.4g} x {z:.4g}, volume {f['volume_mm3']:.6g} cubic mm.", f)


def read_pdf(p: Path) -> Document:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(p))
    pages, warns = [], []
    for i in range(len(pdf)):
        t = pdf[i].get_textpage().get_text_range()
        if len(t.strip()) < 20 and shutil.which("tesseract"):
            img = p.parent / f".{p.stem}_{i}.png"
            try:
                import tempfile
                with tempfile.TemporaryDirectory() as td:
                    img = Path(td) / "p.png"
                    pdf[i].render(scale=3).to_pil().save(img)
                    t = ocr(img)
                warns.append(f"page {i+1} is a scan; text came from OCR and should be treated as less certain")
            except Exception as e:                                     # noqa: BLE001 - recorded for the user
                warns.append(f"page {i+1} could not be read: {e}")
        pages.append(t.replace("\r\n", "\n"))
    return Document(p.name, "pdf", "\n".join(pages), {"pages": len(pdf)}, warns)


def ocr(p: Path) -> str:
    return subprocess.run(["tesseract", str(p), "stdout", "--psm", "6"], capture_output=True, text=True, timeout=120).stdout


def read_file(p: Path) -> Document:
    p, ext = Path(p), Path(p).suffix.lower()
    if ext in (".txt", ".md", ".rst"):
        return Document(p.name, "text", p.read_text(errors="replace"))
    if ext in (".csv", ".tsv"):
        rows = list(csv.reader(p.open(newline="", errors="replace"), delimiter="\t" if ext == ".tsv" else ","))
        return Document(p.name, "table", "\n".join(_row_lines(rows)), {"rows": rows})
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(p, data_only=True)
        lines, rows_all, warns = [], {}, []
        for ws in wb:
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            rows_all[ws.title] = [["" if c is None else c for c in r] for r in rows]
            lines += _row_lines(rows)
            for r in rows:
                for c in r:
                    if isinstance(c, str) and c.startswith("#"):
                        warns.append(f"sheet {ws.title} contains the error value {c}")
        return Document(p.name, "table", "\n".join(lines), {"sheets": rows_all}, warns)
    if ext == ".json":
        d = json.loads(p.read_text())
        return Document(p.name, "json", "\n".join(_flatten(d)), {"json": d})
    if ext == ".docx":
        import docx
        d = docx.Document(str(p))
        lines = [q.text for q in d.paragraphs]
        for t in d.tables:
            lines += _row_lines([[c.text for c in r.cells] for r in t.rows])
        return Document(p.name, "docx", "\n".join(lines))
    if ext == ".pdf":
        return read_pdf(p)
    if ext == ".dxf":
        return read_dxf(p)
    if ext in (".step", ".stp"):
        return read_step(p)
    if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        if not shutil.which("tesseract"):
            return Document(p.name, "image", "", warnings=["image could not be read: OCR is not installed"])
        return Document(p.name, "image", ocr(p), warnings=["text came from OCR and should be treated as less certain"])
    return Document(p.name, "unknown", "", warnings=[f"file type {ext or '(none)'} is not supported and was not used"])


def read_task(path: Path) -> list[Document]:
    path = Path(path)
    files = [path] if path.is_file() else sorted(f for f in path.rglob("*") if f.is_file() and not f.name.startswith("."))
    docs = []
    for f in files:
        try:
            docs.append(read_file(f))
        except Exception as e:                                         # noqa: BLE001 - a bad file must not stop the run
            docs.append(Document(f.name, "unreadable", "", warnings=[f"could not be read: {type(e).__name__}: {e}"]))
    pri = lambda d: (0 if re.match(r"(brief|task|readme|project)", d.name.lower()) else 1, d.name)
    return sorted(docs, key=pri)
