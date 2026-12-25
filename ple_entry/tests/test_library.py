"""Library checked against published values, closed forms or a second method."""
import itertools, math, random, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "payload"))
from pekit import *
A = pytest.approx


def test_units():
    assert convert(1, "kip/ft", "kN/m") == A(14.5939, rel=1e-5) and convert(1, "ksf", "kPa") == A(47.8803, rel=1e-5) and convert(100, "gpm", "L/s") == A(6.30902, rel=1e-5) and convert(1, "in^4", "mm^4") == A(416231.4, rel=1e-6)
    with pytest.raises(ValueError): interp(11, [0, 10], [0, 1])


def test_frame_against_textbook():
    E, I, L, w = 200e9, 1e-4, 6.0, 1e4                                    # fixed-fixed beam, split at midspan
    r = frame2d([(0, 0), (3, 0), (6, 0)], [(0, 1, E, .01, I), (1, 2, E, .01, I)], {0: (1, 1, 1), 2: (1, 1, 1)}, {}, {0: w, 1: w})
    assert -r["u"][1][1] == A(w * L**4 / (384 * E * I)) and r["members"][0][2] == A(w * L * L / 12) and r["reactions"][0][1] == A(w * L / 2)
    r = frame2d([(0, 0), (0, 4)], [(0, 1, E, .01, I)], {0: (1, 1, 1)}, {1: (1000, 0, 0)})
    assert r["u"][1][0] == A(1000 * 64 / (3 * E * I)) and abs(r["reactions"][0][2]) == A(4000)
    with pytest.raises(ValueError): frame2d([(0, 0), (1, 0)], [(0, 1, E, .01, I)], {0: (1, 1, 0)}, {1: (0, 1, 0)})


def test_diaphragms():
    r = flexible_diaphragm([(0, 100, 200, 200)], [0, 40, 100])
    assert r["lines"] == {0: A(4000), 40: A(10000), 100: A(6000)} and r["bays"][1]["left"] == A(6000)
    r = flexible_diaphragm([(0, 30, 0, 90)], [0, 30]); assert r["lines"][30] == A(900) and r["lines"][0] == A(450)     # triangular load: 2/3 and 1/3
    walls = [("a", 0, 0, 0, 1.0), ("b", 10, 0, 0, 3.0), ("c", 5, 0, 1.0, 0), ("d", 5, 8, 1.0, 0)]
    r = rigid_diaphragm(100, (5, 4), walls); F = r["forces"]
    assert sum(f[1] for f in F.values()) == A(100) and sum(f[0] for f in F.values()) == A(0, abs=1e-9)
    assert sum(F[w[0]][1] * (w[1] - 5) - F[w[0]][0] * (w[2] - 4) for w in walls) == A(0, abs=1e-9)                         # moments about the load point balance
    assert sum(seismic_vertical(100, [1, 2, 1], [3, 6, 9], 1.0)) == A(100)


def test_boussinesq_against_direct_integration():
    q, B, L, z, n = 100.0, 2.0, 3.0, 1.5, 400
    s = sum(3 * q * z**3 / (2 * math.pi * ((B*(i+.5)/n)**2 + (L*(j+.5)/n)**2 + z*z)**2.5) for i in range(n) for j in range(n)) * B * L / n / n
    assert stress_under_corner(q, B, L, z) == A(s, rel=1e-4) and stress_under_corner(1, 1, 1, 1) == A(.1752, abs=1e-4)      # published influence factor for m = n = 1
    assert stress_under_corner(1, 9, 9, 1) == A(.25, abs=.001) and stress_2to1(100, 2, 3, 0) == 100


def test_consolidation():
    assert consolidation(3, 100, 50, .3, .9) == A(3 / 1.9 * .3 * math.log10(1.5))
    assert consolidation(3, 100, 100, .3, .9, .05, 150) == A(3 / 1.9 * (.05 * math.log10(1.5) + .3 * math.log10(200 / 150))) and rankine(30) == A(1 / 3)


def test_water():
    y = normal_depth(10, .015, .001, 3, 1.5); a, p = 3*y + 1.5*y*y, 3 + 2*y*math.sqrt(3.25)
    assert a * (a / p)**(2/3) * math.sqrt(.001) / .015 == A(10)
    H, C, L, z, n = .4, 1.7, 5.0, 3.0, 200000                               # weir formula against strips of the trapezoid
    strips = C * L * H**1.5 + 2 * sum(C * (H * (i + .5) / n)**1.5 * z * H / n for i in range(n))
    assert weir_head(strips, C, L, z) == A(H, rel=1e-5)
    r = pipe_loss(1e-5, .02, 10, 0, 1e-6); assert r["f"] == A(64 / r["reynolds"], rel=1e-6)                                 # laminar
    r = pipe_loss(.05, .2, 100, .0002, 1e-6); g = r["f"]; assert 1 / math.sqrt(g) == A(-2 * math.log10(.001 / 3.7 + 2.51 / r["reynolds"] / math.sqrt(g)), rel=.02)
    assert cut_fill([[0, 0], [0, 0]], [[1, 1], [1, 1]], 100) == dict(cut=0, fill=100)


def test_electrical():
    I, R, X, pf, V = 100, .05, .03, .85, 480                                # exact form against phasors
    vr = V / math.sqrt(3); d = voltage_drop(I, R, X, pf, V)["volts"] / math.sqrt(3); s = math.sqrt(1 - pf * pf)
    assert abs((vr - d) + I * complex(pf, -s) * complex(R, X)) == A(vr) and voltage_drop(I, R, X, pf, V, exact=False)["volts"] == A(d * math.sqrt(3), rel=.01)
    assert voltage_drop(20, .1, 0, 1, 120, phases=1)["volts"] == A(4) and transformer_fault(1000, 480, 5.75) == A(20919, rel=1e-3)
    assert ampacity_factor(90, 40, 30) == A(.913, abs=.001) and resistance_at(1, 20, 75) == A(1.2161, abs=1e-3)


def test_economics_and_fire():
    assert annual_worth_factor(.03, 20) == A(14.877, abs=.001) and annual_worth_factor(.03, 20, .02) == A(sum(1.02**t / 1.03**t for t in range(1, 21))) and annual_worth_factor(.02, 5, .02) == A(5)
    assert fire_diameter(1000) == A(.96, abs=.01) and lmtd(20, 10) == A(14.427, abs=.001)


def test_best_choice_is_really_optimal():
    r = random.Random(4)
    for _ in range(40):
        G = [[dict(cost=r.randint(1, 30), use=(r.randint(0, 9), r.randint(0, 9))) for _ in range(4)] for _ in range(5)]; lim = (r.randint(12, 30), r.randint(12, 30))
        brute = min((sum(o["cost"] for o in c) for c in itertools.product(*G) if all(sum(o["use"][k] for o in c) <= lim[k] for k in (0, 1))), default=None)
        a = best_choice(G, lim); assert a["proven"] and a["cost"] == brute
    assert not best_choice([[dict(cost=i, use=(0,)) for i in range(9)] for _ in range(9)], (1,), node_cap=5)["proven"]


def test_search_and_route():
    r = search([(0, 10, .1), (0, 10, .1)], lambda x: x[0] + x[1] - 7, lambda x: x[0]**2 + 2 * x[1]); assert r["feasible"] and r["cost"] == A(13, abs=.05)
    box = (4, -5, -5, 6, 3, 5); p = route((0, 0, 0), (10, 0, 0), [box], .5, .5, (0, -4, -4), (10, 5, 4)); assert p["length"] == A(17)
    dense = [tuple(a + (b - a) * t / 50 for a, b in zip(u, v)) for u, v in zip(p["points"], p["points"][1:]) for t in range(51)]
    assert all(any(q[i] <= box[i] - .5 + 1e-6 or q[i] >= box[i+3] + .5 - 1e-6 for i in range(3)) for q in dense)
    assert route((0, 0, 0), (2, 0, 0), [(.9, -9, -9, 1.1, 9, 9)], 0, 1, (0, -1, -1), (2, 1, 1)) is None                       # a thin wall between grid points still blocks


def test_conflicting_tables_are_listed(tmp_path):
    import subprocess, sys
    from pathlib import Path
    (tmp_path / "a.csv").write_text("# issue 1\nbeam,load\nB1,3\nB2,4\n"); (tmp_path / "b.csv").write_text("beam,load\nB1,3\nB2,5\n"); (tmp_path / "c.csv").write_text("pipe,size\nP1,3\n")
    o = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "payload/scout.py"), str(tmp_path), "--conflicts"], capture_output=True, text=True).stdout
    assert "1 values differ" in o and "B2/load: 4 or 5" in o and "c.csv |" not in o


def test_within_reports_a_tight_margin():
    import pekit
    pekit._T.clear(); assert pekit.within(8.0, hi=8.0)[0] and not pekit.within(8.1, hi=8.0)[0] and pekit.within(5, lo=4)[0]
    assert pekit._T["now"][0] == 0 and pekit._T["now"][2] == .25
