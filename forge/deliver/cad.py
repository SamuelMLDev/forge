"""STEP solids. CAD work runs in a child process to keep the main process small.
usage: python -m forge.deliver.cad make spec.json out.step | inspect in.step"""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path


def _run(args, timeout=240):
    r = subprocess.run([sys.executable, "-m", "forge.deliver.cad", *map(str, args)], capture_output=True, text=True, timeout=timeout, cwd=Path(__file__).resolve().parents[2])
    if r.returncode:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"CAD process ended with code {r.returncode}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def make_step(spec: dict, out: Path) -> dict:
    f = Path(out).with_suffix(".cadjob.json")
    f.write_text(json.dumps(spec))
    try:
        return _run(["make", f.resolve(), Path(out).resolve()])
    finally:
        f.unlink(missing_ok=True)


def inspect_step(p: Path) -> dict:
    return _run(["inspect", Path(p).resolve()])


def _facts(shape):
    b = shape.BoundingBox()
    return dict(volume_mm3=shape.Volume(), bbox_mm=[b.xlen, b.ylen, b.zlen], valid=bool(shape.isValid()), solids=len(shape.Solids()))


def _main(a):
    import cadquery as cq
    if a[0] == "make":
        s = json.loads(Path(a[1]).read_text())
        w = cq.Workplane("XY")
        w = w.circle(s["ring"][0]).circle(s["ring"][1]) if "ring" in s else w.polyline(s["polygon"]).close()
        cq.exporters.export(w.extrude(s["extrude"]), a[2])
        p = a[2]
    else:
        p = a[1]
    shapes = cq.importers.importStep(p).vals()                           # facts always come from the saved file, read back
    f = _facts(shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes))
    print(json.dumps(f))


if __name__ == "__main__":
    _main(sys.argv[1:])
