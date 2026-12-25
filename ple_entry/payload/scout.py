"""Runs in the task container with the standard library only. Lists input files and flags likely duplicates and outdated revisions.
scout.py DIR...            inventory
scout.py --guard PATH      checks that a deliverable exists, is not empty and opens"""
import collections, hashlib, json, os, re, sys, zipfile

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
    out = [f"{len(rows)} files"] + [f"{n:>10}  {p}" for p, n in rows[:cap]] + ([f"... and {len(rows)-cap} more"] if len(rows) > cap else [])
    same = [v for v in hashes.values() if len(v) > 1]; near = [v for k, v in stems.items() if len(v) > 1 and k and len({os.path.splitext(x)[0] for x in v}) > 1]
    if near: out += ["Possible revisions of the same document (check which one governs):"] + ["  " + " | ".join(v[:6]) for v in near[:15]]
    if same: out += ["Identical copies:"] + ["  " + " | ".join(v[:4]) for v in same[:10]]
    marks = [p for p, _ in rows if re.search(r"supersed|void|obsolete|old|draft|archive|addend|rfi|revis|errat", p, re.I)]
    if marks: out += ["Names that suggest a change or an outdated file:"] + ["  " + p for p in marks[:20]]
    return "\n".join(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--guard"]:
        m = guard(sys.argv[2]); print(m or "ok"); sys.exit(bool(m))
    ds = []
    for d in sys.argv[1:]:
        if os.path.isdir(d) and os.path.realpath(d) != "/" and not any(os.path.realpath(d).startswith(os.path.realpath(x) + "/") or os.path.realpath(d) == os.path.realpath(x) for x in ds): ds.append(d)
    print(inventory(ds))
