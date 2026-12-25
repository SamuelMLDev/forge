"""Runs in the task container with the standard library only. Lists input files and flags likely duplicates and outdated revisions.
scout.py DIR...            inventory
scout.py --guard PATH      checks that a deliverable exists, is not empty and opens"""
import collections, csv, hashlib, json, os, re, sys, zipfile
import xml.etree.ElementTree as ET

SKIP = {".git", "node_modules", "__pycache__", ".cache", ".apps_data", "site-packages"}


def guard(p):
    if not os.path.isfile(p): return f"{p} is missing"
    if os.path.islink(p): return f"{p} is a symbolic link; a real file is needed"
    if os.path.getsize(p) == 0: return f"{p} is empty"
    e = p.rsplit(".", 1)[-1].lower()
    try:
        if e in ("zip", "docx", "xlsx", "pptx"):
            z = zipfile.ZipFile(p); b = z.testzip()
            if b: return f"{p}: damaged member {b}"
            if not z.namelist(): return f"{p} is an empty archive"
            need = dict(docx="word/document.xml", xlsx="xl/workbook.xml", pptx="ppt/presentation.xml").get(e)
            if need and need not in z.namelist(): return f"{p} is not a real .{e} file"
            for n in z.namelist():
                if n.endswith(".json"): json.loads(z.read(n).decode("utf-8-sig"))
        elif e == "json": json.load(open(p, encoding="utf-8-sig"))
        elif e == "pdf" and open(p, "rb").read(5) != b"%PDF-": return f"{p} is not a PDF"
        elif e == "py": compile(open(p, encoding="utf-8").read(), p, "exec")
        elif e in ("md", "txt", "csv", "yaml", "yml", "ifc"):
            t = open(p, encoding="utf-8", errors="strict").read()
            if e == "ifc" and not t.lstrip().startswith("ISO-10303-21"): return f"{p} is not an IFC file"
    except Exception as x: return f"{p} does not open: {type(x).__name__}: {str(x)[:200]}"
    return None


REV = re.compile(r"(?:[ _.-]*(?:rev(?:ision)?|v|ver|issue|draft|final|old|superseded|copy|archive|asbuilt|addendum|add|r)[ _.-]*[a-z0-9]{0,3}|[ _.-]*\(\d\)|[ _.-]*\d{4}[-_]?\d{2}[-_]?\d{2})+$", re.I)


def inventory(dirs, cap=250):
    seen, rows, stems, hashes = set(), [], collections.defaultdict(list), collections.defaultdict(list)
    for d in dirs:
        for r, ds, fs in os.walk(d):
            ds[:] = sorted(x for x in ds if x not in SKIP and not x.startswith("."))
            for f in sorted(fs):
                p = os.path.join(r, f); q = os.path.realpath(p)
                if q in seen or p.startswith("/tmp/pe") or not os.path.isfile(p): continue
                seen.add(q); n = os.path.getsize(p); rows.append((p, n))
                b, x = os.path.splitext(f); stems[REV.sub("", b).lower()].append(p)
                if 0 < n < 50_000_000: hashes[hashlib.md5(open(p, "rb").read()).hexdigest()].append(p)
    kb = lambda n: f"{n / 1e6:.1f}M" if n >= 1e6 else f"{max(n // 1000, 1)}k"; by = collections.defaultdict(list)
    for p, n in rows[:cap]: by[os.path.dirname(p)].append(f"{os.path.basename(p)} {kb(n)}")
    out = [f"{len(rows)} files"] + [f"{d}/: " + ", ".join(v) for d, v in by.items()] + ([f"... and {len(rows)-cap} more"] if len(rows) > cap else [])
    same = [v for v in hashes.values() if len(v) > 1]; near = [v for k, v in stems.items() if len(v) > 1 and k and len({os.path.splitext(x)[0] for x in v}) > 1]
    if near: out += ["Possible revisions of the same document (check which one governs):"] + ["  " + " | ".join(v[:6]) for v in near[:15]]
    if same: out += ["Identical copies:"] + ["  " + " | ".join(v[:4]) for v in same[:10]]
    marks = [p for p, _ in rows if re.search(r"supersed|void|obsolete|old|draft|archive|addend|rfi|revis|errat", p, re.I)]
    if marks: out += ["Names that suggest a change or an outdated file:"] + ["  " + p for p in marks[:20]]
    return "\n".join(out)


def table(p):
    """Rows of a CSV or of the first sheet of a workbook, as text."""
    if p.lower().endswith((".csv", ".tsv")):
        t = open(p, encoding="utf-8-sig", errors="replace").read(2_000_000).splitlines(); t = [l for l in t if l.strip() and not l.startswith("#")]
        return [[c.strip() for c in r] for r in csv.reader(t, delimiter="\t" if p.lower().endswith("tsv") else ",")]
    z = zipfile.ZipFile(p); tag = lambda e: e.tag.rsplit("}", 1)[-1]; text = lambda e: "".join(x.text or "" for x in e.iter() if tag(x) == "t")
    ss = [text(e) for e in ET.fromstring(z.read("xl/sharedStrings.xml"))] if "xl/sharedStrings.xml" in z.namelist() else []; rows = []
    for r in (e for e in ET.fromstring(z.read(min(n for n in z.namelist() if n.startswith("xl/worksheets/sheet")))).iter() if tag(e) == "row"):
        o = []
        for c in r:
            v = next((x.text for x in c if tag(x) == "v"), None); o.append(ss[int(v)] if c.get("t") == "s" and v else text(c) if c.get("t") == "inlineStr" else v or "")
        rows.append(o)
    return rows


def conflicts(dirs):
    """Tables with the same header and row names but different values: one of them is outdated or wrong."""
    heads, out = collections.defaultdict(list), []
    for d in dirs:
        for r, ds, fs in os.walk(d):
            ds[:] = [x for x in ds if x not in SKIP and not x.startswith(".")]
            for f in fs:
                p = os.path.join(r, f)
                if f.lower().endswith((".csv", ".tsv", ".xlsx")) and 0 < os.path.getsize(p) < 5_000_000:
                    try: t = table(p); h = next((i for i, x in enumerate(t[:15]) if len(x) > 1 and len(set(x)) == len(x) and all(x)), None)
                    except Exception: continue
                    if h is not None: heads[tuple(c.lower() for c in t[h])].append((p, {x[0]: x for x in t[h+1:] if x and x[0]}))
    for h, v in heads.items():
        for i, (p, a) in enumerate(v[:8]):
            for q, b in v[i+1:8]:
                if os.path.realpath(p) == os.path.realpath(q): continue
                both = [k for k in a if k in b]; diff = [f"{k}/{h[j]}: {x} or {y}" for k in both for j, (x, y) in enumerate(zip(a[k], b[k])) if j < len(h) and x != y]
                if diff and len(both) * 2 >= min(len(a), len(b)): out.append(f"  {p} | {q}: {len(diff)} values differ, e.g. " + "; ".join(diff[:4]))
    return "\nThe same table with different values (decide which file governs):\n" + "\n".join(out[:12]) if out else ""


if __name__ == "__main__":
    if sys.argv[1:2] == ["--guard"]:
        m = guard(sys.argv[2]); print(m or "ok"); sys.exit(bool(m))
    ds, extra = [], "--conflicts" in sys.argv
    for d in sys.argv[1:]:
        if os.path.isdir(d) and os.path.realpath(d) != "/" and not any(os.path.realpath(d).startswith(os.path.realpath(x) + "/") or os.path.realpath(d) == os.path.realpath(x) for x in ds): ds.append(d)
    print(inventory(ds) + (conflicts(ds) if extra else ""))
