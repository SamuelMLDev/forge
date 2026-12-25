"""Awkward projects: contradictions, conflicts, impossible limits, missing data, several files. Each states the behaviour required of FORGE.
usage: python -m benchmarks.trouble"""
import json, sys, tempfile
from pathlib import Path

CASES = {
 "missing load": ({"brief.md": "Design a simply supported steel beam in S355 with a span of 6 m."}, lambda s, i: s["status"] == "BLOCKED" and "load" in " ".join(i["needs"])),
 "contradictory limits": ({"brief.md": "Design a simply supported steel beam, span 6 m, imposed load 10 kN/m, S355. The depth must be at least 320 mm. The depth must not exceed 200 mm."}, lambda s, i: s["status"] == "FAIL" and len(i["contradictions"][0]) == 2),
 "impossible limit": ({"brief.md": "Design a simply supported steel beam, span 14 m, imposed load 20 kN/m, S235, laterally restrained. The depth must not exceed 120 mm."}, lambda s, i: s["status"] == "FAIL" and "blocking" in i["reason"]),
 "documents disagree": ({"brief.md": "Design a simply supported steel beam, laterally restrained, span 6 m, S355. Imposed load 8 kN/m.", "loads.csv": "Name,Value,Unit\nImposed load,14,kN/m\nDead load,3,kN/m\n"}, lambda s, i: i["conflicts"] and abs(i["inputs_si"]["live"] - 14e3) < 1 and i["status"] == "PASS"),
 "addendum supersedes": ({"brief.md": "Design a simply supported steel beam, laterally restrained, span 6 m, S355. Imposed load 14 kN/m.", "addendum_1.txt": "Addendum 1. The imposed load is 9 kN/m."}, lambda s, i: abs(i["inputs_si"]["live"] - 9e3) < 1 and i["conflicts"]),
 "given size too small": ({"brief.md": "Check an IPE 200 in S235, simply supported over a 7 m span, laterally restrained, with an imposed load of 15 kN/m."}, lambda s, i: s["status"] == "FAIL" and "would pass" in i["reason"] and i["design"]["section"] == "IPE 200"),
 "strength does not match grade": ({"brief.md": "Design a simply supported beam, laterally restrained, span 5 m, steel grade S355 with a yield strength of 235 MPa, imposed load 12 kN/m."}, lambda s, i: i["conflicts"] and abs(i["inputs_si"]["fy"] - 235e6) < 1),
 "requirement outside the model": ({"brief.md": "Design a cantilever plate bracket in 6061-T6, length 200 mm, tip load 500 N. The surface finish shall be anodised to 25 microns."}, lambda s, i: s["status"] == "PASS WITH GAPS" and len(i["unverified"]) == 1),
 "uncertain input": ({"brief.md": "Design a cantilever plate bracket in S275, length 300 mm, tip load 800 N ± 25%. Safety factor at least 2."}, lambda s, i: abs(i["inputs_si"]["F"] - 1000) < 1 and s["status"] == "PASS"),
 "unknown problem": ({"brief.md": "Design a parachute for a 90 kg skydiver so the landing speed is below 5 m/s."}, lambda s, i: s["status"] == "BLOCKED"),
 "nonsense": ({"brief.md": "Please write a poem about bridges."}, lambda s, i: s["status"] == "BLOCKED"),
 "empty": ({"brief.md": ""}, lambda s, i: s["status"] == "BLOCKED"),
 "damaged file": ({"brief.md": "Design a cantilever plate bracket in S275, length 300 mm, tip load 800 N.", "extra.pdf": "not a pdf"}, lambda s, i: s["status"] == "PASS" and any("could not be read" in w for w in s["warnings"])),
 "values only in a table": ({"brief.md": "Design a square pad footing. Values are in the table.", "data.csv": "Item,Value,Unit\nColumn load,900,kN\nAllowable bearing pressure,200,kPa\nColumn width,350,mm\n"}, lambda s, i: s["status"] == "PASS" and abs(i["inputs_si"]["N"] - 9e5) < 1),
 "truss table": ({"nodes.csv": "Node,x (m),y (m),Support,Fy (kN)\nA,0,0,pin,\nB,4,0,roller,\nC,2,2,,-10\n", "members.csv": "Start,End,Area (mm2),E (GPa)\nA,B,500,200\nA,C,500,200\nB,C,500,200\n"}, lambda s, i: s["status"] == "PASS" and abs(i["tables"][2][2][0][1] - 5) < 1e-3),
 "circuit": ({"net.txt": "Bridge circuit\nV1 1 0 12 V\nR1 1 2 100 ohm\nR2 2 0 200 ohm\nR3 1 3 300 ohm\nR4 3 0 100 ohm\nR5 2 3 50 ohm\n"}, lambda s, i: s["status"] == "PASS"),
 "linked items": ({"brief.md": "# Frame\nAll steel is S275.\n## Main beam\nDesign a simply supported steel beam, span 5 m, laterally restrained, imposed load 20 kN/m.\n## Column\nDesign a steel column 3 m high, pinned at both ends, carrying the reactions from two main beams.\n"}, lambda s, i: abs(s["items"][1]["inputs_si"]["N"] - 2 * s["items"][0]["results_si"]["reaction_uls"]) < 1),
 "own equations": ({"model.json": json.dumps(dict(title="Buoy", parameters=[dict(name="load", unit="kg", value=200), dict(name="rho", unit="kg/m3", value=1025)], variables=[dict(name="D", unit="m", lo=.2, hi=3, step=.01)],
      equations=[dict(name="volume", unit="m3", expr="pi*D**3/6"), dict(name="reserve", unit="", expr="rho*volume/load")], constraints=[dict(out="reserve", op=">=", value=2)], objective="D"))}, lambda s, i: abs(i["design"]["D"] - .91) < .0051 and s["status"] == "PASS WITH GAPS"),
 "own equations, bad units": ({"model.json": json.dumps(dict(title="Bad", parameters=[dict(name="F", unit="N", value=5)], variables=[dict(name="d", unit="mm", lo=1, hi=9, step=1)], equations=[dict(name="s", unit="MPa", expr="F/d")], constraints=[], objective="d"))}, lambda s, i: s["status"] == "BLOCKED" and "units do not balance" in i["reason"]),
}


def main():
    from forge.orchestrator import Forge, load_config
    ok = 0
    for n, (files, want) in CASES.items():
        td = Path(tempfile.mkdtemp())
        for f, t in files.items(): (td / f).write_text(t)
        s = Forge(load_config(simulate_3d=False), quiet=True).run(td, td.parent / (td.name + "_out"))
        try: good = bool(want(s, s["items"][0]))
        except Exception as e: good = False; print("   ", type(e).__name__, e)      # noqa: E702,BLE001
        good = good and all(f["ok"] for f in s["inspection"])
        ok += good
        print(f"{'ok ' if good else 'BAD'} {n}: {s['status']}; {s['items'][0]['design_text']}; {(s['items'][0].get('reason') or '')[:230]}")
        if not good: print("     ", [f for f in s["inspection"] if not f["ok"]], s["items"][0].get("needs"), s["items"][0].get("inputs_si"), s["warnings"])
    print(f"{ok}/{len(CASES)} behaved as required")
    return ok == len(CASES)


if __name__ == "__main__":
    sys.exit(not main())
