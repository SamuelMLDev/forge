import json, os, socket
from pathlib import Path
import pytest
from forge.core.runtime import Checkpoints, offline_guard, release_guard
from forge.core.units import dim, to_si, unit_info

BR = "Design a cantilever plate bracket in 6061-T6. It projects 250 mm with a tip load of 1.2 kN. The safety factor must be at least 2.5. The deflection must not exceed 2 mm."


@pytest.mark.parametrize("v,u,si", [(12, "kN/m", 12e3), (3, "N/mm2", 3e6), (25, "l/s", .025), (180, "m3/h", .05), (80, "cm4", 8e-7), (20, "°C", 293.15), (1, "bar", 1e5), (1450, "rpm", 151.8436), (.045, "W/m·K", .045), (9, "W/m²K", 9), (2.5, "%", .025), (1.2, "kip/ft", 17512.68), (6, "kN·m", 6e3), (32, "°", .558505)])
def test_units(v, u, si): assert to_si(v, u) == pytest.approx(si, rel=1e-5)


def test_awkward_projects():
    from benchmarks import trouble
    assert trouble.main()


def test_vocabulary_sets_have_not_regressed():
    from benchmarks import blind, blind_a, blind_b, generate
    pack = json.loads(Path("packs/active.json").read_text())
    for s in (blind_a.B, blind_b.B, generate.make(42, 55)):
        ok, n, rows = blind.score(s, pack, verbose=True)
        assert ok == n


def test_complete_run_with_3d_simulation(run):
    s, out = run(BR, simulate_3d=True)
    i = s["items"][0]
    assert s["status"] == "PASS" and i["twin"]["ok"] and all(f["ok"] for f in s["inspection"]) and s["graph_orphans"] == []
    for f in ("report.docx", "report.pdf", "calculations.xlsx", "P1_drawing.dxf", "P1_solid.step", "P1_certificate.json", "manifest.json"): assert (out / f).stat().st_size > 500


def test_certificate_detects_tampering(run):
    from forge.verify.checks import recheck
    _, out = run(BR)
    f = out / "P1_certificate.json"
    assert recheck(f) == []
    c = json.loads(f.read_text()); c["design_si"]["t"] *= .5; f.write_text(json.dumps(c))
    assert len(recheck(f)) > 1


def test_inspection_catches_a_swapped_file(run, monkeypatch):
    """Corrupts the drawing between writing and inspection."""
    from forge import orchestrator
    real = orchestrator.preview
    def sabotage(dxf, png):
        import ezdxf
        d = ezdxf.readfile(dxf)
        e = d.modelspace().query("DIMENSION")[0]; e.dxf.defpoint3 = (e.dxf.defpoint3.x * 1.1 + 7, e.dxf.defpoint3.y, 0); d.saveas(dxf)
        real(dxf, png)
    monkeypatch.setattr(orchestrator, "preview", sabotage)
    s, _ = run(BR)
    assert any(not f["ok"] and "dimensions" in f["check"] for f in s["inspection"]) and s["warnings"]


def test_same_input_gives_same_result(run):
    a, _ = run(BR); b, out = run(BR)
    assert a["items"][0]["results_si"] == b["items"][0]["results_si"]


def test_resume_and_damaged_checkpoint(run, tmp_path):
    run(BR)
    log = lambda: [json.loads(l)["event"] for l in (tmp_path / "out/work/log.jsonl").read_text().splitlines()]
    run(BR); assert log().count("resumed") == 1
    for f in (tmp_path / "out/work/checkpoints").glob("P1.*.json"): f.write_text(f.read_text().replace("0", "1", 5))
    s, _ = run(BR); assert log().count("resumed") == 1 and s["status"] == "PASS"


def test_failed_simulation_is_retried_then_reported(run, monkeypatch):
    from forge.solvers.registry import MODELS
    m = MODELS["bracket"]; real = m.twin
    monkeypatch.setattr(m, "twin", lambda p, x: dict(real(p, x), max_dofs=10))
    s, out = run(BR, simulate_3d=True)
    t = s["items"][0]["twin"]
    assert not t["ok"] and "could not be completed" in t["text"] and (out / "work/log.jsonl").read_text().count("simulation_retry") == 3


def test_repair_answers_uncertain_inputs(run):
    s, _ = run("Design a cantilever plate bracket in S275, length 300 mm. Tip load 800 N. Safety factor at least 2. Stress concentration factor 1.2 to 1.6.")
    i = s["items"][0]
    assert i["results_si"]["sf"] >= 2 and i["inputs_si"]["Kt"] == 1.6
    s, _ = run("Design a gravity retaining wall with a height of 3 m. Allowable bearing pressure 200 kPa.")
    i = s["items"][0]                                                    # soil data are assumed, so the design must survive their whole range
    assert any("added to the design conditions" in c["action"] for c in i["court"]) and s["status"] == "PASS"


def test_time_limit_still_delivers(run):
    s, out = run(BR, time_limit_s=.001)
    assert (out / "report.pdf").exists() and s["status"] in ("BLOCKED", "PASS", "PASS WITH GAPS", "FAIL")


def test_network_is_blocked():
    offline_guard(set())
    try:
        with pytest.raises(PermissionError): socket.create_connection(("192.0.2.1", 80), 1)
    finally: release_guard()


def test_impact_query(run):
    from forge.knowledge.graph import Graph
    _, out = run(BR)
    g = Graph(out / "work/knowledge.sqlite")
    hit = {r[0] for r in g.impact("P1.F")}
    assert "P1.result" in hit and any(h.startswith("P1.U") for h in hit) and "P1.F" in {r[0] for r in g.basis("P1.result")}


def test_input_formats(tmp_path):
    import docx, ezdxf, openpyxl
    from forge.ingest.readers import read_task
    d = docx.Document(); d.add_paragraph("Tip load 5 kN."); t = d.add_table(1, 3); [setattr(c, "text", v) for c, v in zip(t.rows[0].cells, ("Length", "250", "mm"))]; d.save(tmp_path / "a.docx")
    w = openpyxl.Workbook(); w.active.append(["Safety factor", 2, ""]); w.save(tmp_path / "b.xlsx")
    x = ezdxf.new(setup=True); x.modelspace().add_linear_dim(base=(0, 5), p1=(0, 0), p2=(100, 0), text="120").render(); x.saveas(tmp_path / "c.dxf")
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "e.pdf")); c.drawString(50, 700, "The deflection must not exceed 2 mm."); c.save()
    ds = {q.name: q for q in read_task(tmp_path)}
    assert "Tip load 5 kN" in ds["a.docx"].text and "Length = 250 mm" in ds["a.docx"].text and "Safety factor = 2" in ds["b.xlsx"].text and "2 mm" in ds["e.pdf"].text
    assert "does not match the drawn length" in ds["c.dxf"].warnings[0]


def test_scanned_page_is_read_with_ocr(tmp_path):
    import shutil
    if not shutil.which("tesseract"): pytest.skip("OCR not installed")
    from PIL import Image, ImageDraw, ImageFont
    import matplotlib
    f = ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf"), 34)
    im = Image.new("L", (1100, 200), 255); ImageDraw.Draw(im).text((30, 70), "Tip load 1200 N, length 250 mm", font=f, fill=0); im.save(tmp_path / "scan.pdf")
    from forge.ingest.readers import read_file
    d = read_file(tmp_path / "scan.pdf")
    assert "1200 N" in d.text and "OCR" in d.warnings[0]


def test_spreadsheet_formulas_recalculate(run, tmp_path):
    import shutil, subprocess
    if not shutil.which("soffice"): pytest.skip("LibreOffice not installed")
    import openpyxl
    _, out = run(BR)
    w = openpyxl.load_workbook(out / "calculations.xlsx"); w["P1"]["F2"] = 1e-9; w["P1"]["F3"] = 1e-9; w.save(tmp_path / "x.xlsx")
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(tmp_path / "c"), str(tmp_path / "x.xlsx")], capture_output=True, timeout=120)
    v = openpyxl.load_workbook(tmp_path / "c/x.xlsx", data_only=True)["P1"]
    assert v["E2"].value == ">=" and {v["I2"].value, v["I3"].value} == {"Pass", "Fail"}


def test_a_load_is_not_mistaken_for_a_catalogue_size(run):
    """35 kW once restricted the cable list to 35 mm2."""
    s, _ = run("Size a three-phase 400 V cable for a 35 kW load at a power factor of 0.9. The route length is 190 m. Voltage drop is limited to 2%.")
    assert s["status"] == "PASS" and s["items"][0]["design"]["size"] == "70 mm2"


def test_requested_section_family_is_respected(run):
    s, _ = run("Design a simply supported steel beam, laterally restrained, span 6 m, imposed load 14 kN/m, S355. The depth must not exceed 260 mm. Use an HEB section.")
    assert s["items"][0]["design"]["section"].startswith("HEB")


def test_dropped_limit_is_reported(run):
    s, _ = run("A rotating shaft carries 220 N·m of torque and 140 N·m of bending. 1045 steel. In use it shows a twist of 0.8 deg/m.")
    assert s["status"] == "PASS WITH GAPS" and any("0.8 deg/m" in w for w in s["items"][0]["unverified"])


def test_unused_load_is_put_first(run):
    s, _ = run("Design a simply supported steel beam, laterally restrained, span 5 m, imposed load 6 kN/m, S275. Then there is 9 kN/m from the brickwork.")
    assert s["status"] == "PASS WITH GAPS" and "CHECK FIRST: 9 kN/m" in s["items"][0]["reason"]
