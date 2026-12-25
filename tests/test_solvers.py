"""Solvers against published values, closed-form results and outside libraries."""
from math import pi, sqrt
import numpy as np
import pytest
from forge.core.units import dim, to_si
from forge.solvers import formulas
from forge.solvers.electrical import CSA, R20, newton_power_flow, solve_circuit
from forge.solvers.linear import beam_fe, beam_shooting, frame
from forge.solvers.registry import MODELS
from forge.solvers.sections import I_SECTIONS

SEC = {s.name: s.props() for s in I_SECTIONS}


@pytest.mark.parametrize("name,A,Iy,Iz,Wpl,It", [("IPE 200", 28.48, 1943, 142.4, 220.6, 6.98), ("IPE 300", 53.81, 8356, 603.8, 628.4, 20.12), ("IPE 500", 115.5, 48200, 2142, 2194, 89.29), ("HEA 200", 53.83, 3692, 1336, 429.5, 20.98), ("HEB 300", 149.1, 25170, 8563, 1869, 185.0)])
def test_sections_match_published_tables(name, A, Iy, Iz, Wpl, It):
    p = SEC[name]
    for got, want in ((p["A"] * 1e4, A), (p["Iy"] * 1e8, Iy), (p["Iz"] * 1e8, Iz), (p["Wply"] * 1e6, Wpl), (p["It"] * 1e8, It)):
        assert got == pytest.approx(want, rel=.004)


@pytest.mark.parametrize("sup,M,d", [("simply supported", 1 / 8, 5 / 384), ("cantilever", 1 / 2, 1 / 8), ("fixed-fixed", 1 / 12, 1 / 384), ("propped cantilever", 1 / 8, 1 / 184.6)])
def test_beam_textbook_cases(sup, M, d):
    for f in (beam_fe, beam_shooting):
        r = f(4.0, sup, 3.0, 0.0, 2.0)
        assert r[0] == pytest.approx(M * 3 * 16, rel=1e-3)
        assert r[2] == pytest.approx(d * 3 * 256, rel=2e-3)


def test_beam_against_pynite():
    F = pytest.importorskip("Pynite")
    m = F.FEModel3D()
    m.add_node("a", 0, 0, 0); m.add_node("b", 7, 0, 0)
    m.add_material("s", 210e9, 81e9, .3, 7850); m.add_section("x", .01, 1e-5, 1e-4, 1e-6)
    m.add_member("m", "a", "b", "s", "x")
    m.def_support("a", True, True, True, True, True, True); m.def_support("b", False, True, True, False, False, False)
    m.add_member_dist_load("m", "Fy", -9000, -9000); m.add_member_pt_load("m", "Fy", -20000, 3)
    m.analyze()
    got = max(abs(m.members["m"].max_moment("Mz")), abs(m.members["m"].min_moment("Mz")))
    assert beam_fe(7.0, "propped cantilever", 9000.0, 20000.0, 3.0)[0] == pytest.approx(got, rel=2e-3)


def test_cable_against_pandapower():
    pp = pytest.importorskip("pandapower")
    n = pp.create_empty_network(sn_mva=.1)
    a, b = pp.create_bus(n, .4), pp.create_bus(n, .4)
    pp.create_ext_grid(n, a)
    r = R20[6] * (1 + .00393 * 50)
    pp.create_line_from_parameters(n, a, b, .12, r, .08, 0, 1)
    pp.create_load(n, b, .045, .045 * sqrt(1 - .85**2) / .85)
    pp.runpp(n, tolerance_mva=1e-10, numba=False)
    m = MODELS["cable"]
    p = dict(P=45e3, I=0., V=400., L=120., pf=.85, Tc=343.15, x=.08e-3, derate=1., runs=1., system="three-phase")
    assert m.evaluate(p, dict(size=6))["voltage_drop"] == pytest.approx(1 - n.res_bus.vm_pu[b], rel=1e-5)


def test_frame_finds_mechanism():
    with pytest.raises(ValueError, match="mechanism"):
        frame([(0, 0), (1, 0), (1, 1), (0, 1)], [(0, 1, 2e11, 1e-3, 0, True), (1, 2, 2e11, 1e-3, 0, True), (2, 3, 2e11, 1e-3, 0, True), (3, 0, 2e11, 1e-3, 0, True)], {0: (1, 1, 0), 1: (0, 1, 0)}, {2: (1000, 0, 0)})


def test_circuit_wheatstone():
    r = solve_circuit([("V1", "1", "0", 10.), ("R1", "1", "2", 100.), ("R2", "2", "0", 200.), ("R3", "1", "3", 50.), ("R4", "3", "0", 100.), ("R5", "2", "3", 77.)])
    assert abs(r["currents"]["R5"]) < 1e-12 and r["disagreement"] < 1e-12


@pytest.mark.parametrize("name", list(MODELS))
def test_two_methods_agree_everywhere(name):
    """Random inputs and random designs: the second method must agree within its stated tolerance."""
    import random
    m, rng = MODELS[name], random.Random(name)
    base = {"beam": dict(L=6., w=2e4), "timber_beam": dict(L=4., w=3e3), "column": dict(N=8e5, L=4.), "rc_beam": dict(L=6., live=1.5e4, dead=1e4), "truss": dict(L=18., H=2., w=8e3), "bracket": dict(F=1500., L=.25, fy=2.76e8), "shaft": dict(P=1.5e4, n=150., M=200., fy=5.3e8, fu=6.25e8),
            "pressure_vessel": dict(p=2e6, D=1., fy=2.5e8, fu=4e8), "insulation": dict(D=.114, Ti=453.), "pipe_flow": dict(Q=.02, L=500.), "cable": dict(P=4.5e4, V=400., L=120.), "retaining_wall": dict(H=3.), "channel": dict(Q=5., S=.001), "footing": dict(N=9e5, M=4e4, q_allow=2e5)}[name]
    p0 = {q.name: q.default if isinstance(q.default, str) or q.default is None else to_si(q.default, q.unit) for q in m.params} | base
    for _ in range(40):
        p = {k: v * rng.uniform(.7, 1.4) if isinstance(v, float) and k in base else v for k, v in p0.items()}
        x = {v.name: float(rng.randrange(v.size)) if v.choices else v.lo + rng.randrange(v.size) * v.step for v in m.vars}
        a, b = m.evaluate(p, x), m.independent(p, x)
        for k in b:
            if a[k] != a[k] or abs(a[k]) > 1e8 and k in ("bearing", "loss", "current"): continue
            t = m.tol.get(k, m.tol["*"])
            assert abs(a[k] - b[k]) <= t * max(abs(a[k]), 1.0 if k.startswith(("util", "ecc", "upl")) else 0) + 1e-12, (k, p, x, a[k], b[k])


def test_library_equations_balance_and_checker_catches_errors():
    U = {k: v[0] for k, v in formulas.C.items()}
    for n, e, _ in formulas.F: assert formulas.dimension_error(e, U) is None, n
    for bad in ("stress = force*area", "beam_defl = point_load*span**2/(3*E*I)", "velocity = acceleration*time**2", "hydro_pressure = density*depth"):
        assert formulas.dimension_error(bad, U)


def test_every_model_is_complete():
    for m in MODELS.values():
        outs = {o.name for o in m.outs} | {v.name for v in m.vars}
        assert m.objective in outs and all(l["out"] in outs for l in m.limits) and m.references and m.formulas and m.limitations and m.drawing
        for l in m.limits: assert l["source"]
        assert len({a for a in m.methods}) == 2


def test_wrong_physics_is_caught():
    """Plants an error in a first method and expects the courtroom to object."""
    from dataclasses import replace
    from forge.engine.court import method_challenger
    from forge.knowledge.constraints import Test
    m = MODELS["bracket"]
    p = dict(F=1000., L=.3, fy=2.5e8, E=2e11, density=7850., Kt=1.)
    bad = replace(m, evaluate=lambda p, x: {**m.evaluate(p, x), "deflection": m.evaluate(p, x)["deflection"] * .9})
    t = [Test("U1", "deflection", "<=", .002, None, None, "mm", "", "user")]
    assert not method_challenger(m, t, p, dict(b=.05, t=.02))
    assert method_challenger(bad, t, p, dict(b=.05, t=.02))
