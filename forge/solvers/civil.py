from __future__ import annotations
from math import atan, cos, pi, radians, sin, sqrt, tan
import numpy as np
from scipy.optimize import brentq
from forge.core.types import DesignModel, Out, Param, Var


def _wall(p, x, second):
    H, B, a = p["H"], x["B"], min(x["a"], x["B"])
    g, ph, q, gc = p["gamma"], p["phi"], p["q"], p["gamma_c"]
    if second:                                                           # trial wedges + polygon properties
        th = np.linspace(ph + 1e-3, pi / 2 - 1e-3, 20001)
        run = H / np.tan(th)
        P = float(((g * H / 2 + q) * run * np.tan(th - ph)).max())
        Ph0 = float((g * H / 2 * run * np.tan(th - ph)).max())
        arm = (Ph0 * H / 3 + (P - Ph0) * H / 2) / P
        poly = np.array([(0, 0), (B, 0), (B, H), (B - a, H)])            # front toe at x = 0, vertical back
        X, Y = poly[:, 0], poly[:, 1]
        cr = X * np.roll(Y, -1) - np.roll(X, -1) * Y
        A = cr.sum() / 2
        W, xc = A * gc, ((X + np.roll(X, -1)) * cr).sum() / (6 * A)
        Mr, Mo = W * xc, P * arm
    else:
        Ka = (1 - sin(ph)) / (1 + sin(ph))
        P1, P2 = Ka * g * H * H / 2, Ka * q * H
        P, Mo = P1 + P2, P1 * H / 3 + P2 * H / 2
        w1, w2 = a * H * gc, (B - a) * H / 2 * gc
        W, Mr = w1 + w2, w1 * (B - a / 2) + w2 * (B - a) * 2 / 3
    xr = (Mr - Mo) / W
    e = B / 2 - xr
    if xr <= 0: qmax = 1e9
    elif abs(e) <= B / 6: qmax = W / B * (1 + 6 * abs(e) / B)
    else: qmax = 2 * W / (3 * min(xr, B - xr))
    return dict(sf_sliding=W * p["mu"] / P, sf_overturning=Mr / Mo, bearing=qmax, eccentricity=abs(e) / B, area=W / gc, thrust=P, weight=W, base=B)


retaining_wall = DesignModel(
    "retaining_wall", "Gravity retaining wall", "civil", {"retaining wall": 6, "gravity wall": 5, "retain": 2, "backfill": 3, "overturning": 2, "sliding": 2, "earth pressure": 3, "soil": 1, "surcharge": 1},
    [Param("H", "m", ["height", "wall height", "retained height", "high", "retains", "retaining", "tall", "=H", "of soil", "of fill"], worse="high", desc="retained height"), Param("gamma", "kN/m3", ["soil unit weight", "unit weight", "backfill unit weight", "soil weight", "backfill", "unit weight of soil", "bulk unit weight"], 19, spread=.05, worse="high", desc="soil unit weight"),
     Param("phi", "deg", ["friction angle", "angle of friction", "internal friction", "angle of internal friction", "angle of shearing resistance", "=phi", "φ"], 30, spread=.07, worse="low", desc="soil friction angle"), Param("q", "kPa", ["surcharge", "surcharge load", "traffic load", "=q"], 0.0, optional=True, worse="high", desc="surcharge"),
     Param("mu", "", ["base friction coefficient", "friction coefficient", "coefficient of friction", "base friction"], .5, spread=.1, worse="low", desc="base friction coefficient"), Param("gamma_c", "kN/m3", ["concrete unit weight", "unit weight of concrete"], 24, worse="low", desc="concrete unit weight"),
     Param("q_allow", "kPa", ["allowable bearing pressure", "allowable bearing capacity", "safe bearing capacity", "bearing capacity", "allowable soil pressure", "bearing pressure", "safe bearing pressure"], 150, spread=.1, worse="low", desc="allowable bearing pressure")],
    [Var("B", "m", ["base width", "width of base", "base"], .3, 8.0, .05, desc="base width"), Var("a", "m", ["top width", "crest width"], .3, 2.0, .05, desc="top width")],
    [Out("sf_sliding", "", ["factor of safety against sliding", "safety factor against sliding", "sliding safety factor", "sliding", "against sliding"], ">="), Out("sf_overturning", "", ["factor of safety against overturning", "safety factor against overturning", "overturning safety factor", "overturning", "against overturning"], ">="),
     Out("bearing", "kPa", ["toe pressure"]), Out("eccentricity", "", ["eccentricity ratio"]), Out("area", "m2", ["wall area", "concrete area"])],
    [dict(out="sf_sliding", op=">=", value=1.5, source="usual global safety factor against sliding (not stated by the client)", replaceable=True), dict(out="sf_overturning", op=">=", value=2.0, source="usual global safety factor against overturning (not stated by the client)", replaceable=True),
     dict(out="bearing", op="<=", ref="q_allow", factor=1.0, source="allowable bearing pressure"), dict(out="eccentricity", op="<=", value=1 / 6, source="resultant in the middle third, no uplift")],
    "area", lambda p, x: _wall(p, x, False), lambda p, x: _wall(p, x, True), ("Rankine earth pressure", "search over trial soil wedges, polygon integration"), tol={"*": .01},
    drawing=lambda p, x, r: dict(title="Retaining wall section", polygon=[(0, 0), (x["B"]*1e3, 0), (x["B"]*1e3, p["H"]*1e3), ((x["B"]-min(x["a"], x["B"]))*1e3, p["H"]*1e3)], dims=[((0, 0), (x["B"]*1e3, 0), "base"), ((0, 0), (0, p["H"]*1e3), "height"), (((x["B"]-min(x["a"], x["B"]))*1e3, p["H"]*1e3), (x["B"]*1e3, p["H"]*1e3), "top")], notes=["Soil on the right-hand (vertical) face", "Drainage behind the wall is required"], length=1000.0),
    solid=lambda p, x: dict(polygon=[(0, 0), (x["B"]*1e3, 0), (x["B"]*1e3, p["H"]*1e3), ((x["B"]-min(x["a"], x["B"]))*1e3, p["H"]*1e3)], extrude=1000.0, density=None, area_output="area"),
    references=["Rankine (1857)", "Coulomb (1776)"], formulas=["Ka = (1 - sin φ)/(1 + sin φ)", "P = Ka(γH²/2 + qH)"], limitations=["Drained soil with no water pressure: drainage must be provided. Deep-seated slope failure, settlement and earthquake are not checked."])


def _channel(p, x, second):
    Q, S, n, z, b = p["Q"], p["S"], p["n"], p["z"], x["b"]
    if second:                                                           # integrate the section numerically, march with secant steps
        def flow(y):
            h = np.linspace(0, y, 401)
            w = b + 2 * z * h
            A = float(np.trapezoid(w, h))
            P = b + 2 * float(np.hypot(np.diff(z * h), np.diff(h)).sum())
            return A * (A / P)**(2 / 3) * sqrt(S) / n - Q, A, float(w[-1])
        y0, y1 = .5, 1.0
        f0, f1 = flow(y0)[0], flow(y1)[0]
        for _ in range(100):
            y2 = max(y1 - f1 * (y1 - y0) / (f1 - f0), 1e-4) if f1 != f0 else y1
            y0, f0, y1, f1 = y1, f1, y2, flow(y2)[0]
            if abs(y1 - y0) < 1e-12: break
        y = y1
        _, A, T = flow(y)
    else:
        f = lambda y: (b + z * y) * y * (((b + z * y) * y) / (b + 2 * y * sqrt(1 + z * z)))**(2 / 3) * sqrt(S) / n - Q
        y = brentq(f, 1e-6, 100)
        A, T = (b + z * y) * y, b + 2 * z * y
    v, d = Q / A, y + p["fb"]
    return dict(flow_depth=y, velocity=v, froude=v / sqrt(9.81 * A / T), top_width=b + 2 * z * d, excavation=(b + z * d) * d, total_depth=d, wetted_area=A)


channel = DesignModel(
    "channel", "Open channel", "civil", {"channel": 4, "canal": 5, "drain": 2, "ditch": 3, "culvert": 1, "manning": 5, "trapezoid": 2, "open[- ]channel": 3, "side slope": 2, "freeboard": 2, "storm": 1, "irrigation": 2},
    [Param("Q", "m3/s", ["flow", "discharge", "flow rate", "design flow", "carry", "carries", "convey", "conveys", "=Q", "peak flow", "runoff"], worse="high", desc="design flow"), Param("S", "", ["bed slope", "slope", "longitudinal slope", "gradient", "=S", "fall"], worse="low", desc="bed slope"),
     Param("n", "", ["manning's n", "manning n", "manning roughness", "manning coefficient", "manning's roughness", "roughness coefficient", "roughness", "=n"], .015, spread=.15, worse="high", desc="Manning roughness (finished concrete)"), Param("z", "", ["side slope", "side slopes", "=z"], 1.5, desc="side slope, horizontal per vertical", positive=False), Param("fb", "m", ["freeboard"], .3, worse="high", desc="freeboard")],
    [Var("b", "m", ["bottom width", "base width", "bed width"], .2, 20.0, .05, desc="bottom width")],
    [Out("velocity", "m/s", ["velocity", "flow velocity", "mean velocity"]), Out("froude", "", ["froude number", "froude"]), Out("flow_depth", "m", ["flow depth", "water depth", "depth of flow", "normal depth", "depth"]), Out("top_width", "m", ["top width"]), Out("excavation", "m2", ["excavation", "excavated area"]), Out("total_depth", "m", ["total depth", "channel depth"])],
    [dict(out="froude", op="<=", value=.8, source="keeps the flow calm and away from critical (not stated by the client)", replaceable=True), dict(out="velocity", op="<=", value=3.0, source="usual limit for lined channels (not stated by the client)", replaceable=True)],
    "excavation", lambda p, x: _channel(p, x, False), lambda p, x: _channel(p, x, True), ("Manning with Brent root finding", "numerical section integration with secant iteration"), tol={"*": .003},
    drawing=lambda p, x, r: dict(title="Channel section", polygon=[(0, 0), (x["b"]*1e3, 0), ((x["b"] + p["z"]*r["total_depth"])*1e3, r["total_depth"]*1e3), (-p["z"]*r["total_depth"]*1e3, r["total_depth"]*1e3)], dims=[((0, 0), (x["b"]*1e3, 0), "bottom width"), ((-p["z"]*r["total_depth"]*1e3, 0), (-p["z"]*r["total_depth"]*1e3, r["total_depth"]*1e3), "total depth")], notes=[f"Water depth {r['flow_depth']*1e3:.0f} mm", f"Side slope 1 vertical to {p['z']:g} horizontal"], length=1000.0, no_solid=True),
    references=["Manning equation"], formulas=["Q = A·R^(2/3)·S^(1/2)/n", "Fr = v/√(gA/T)"], limitations=["Uniform flow. Bends, structures, scour and lining strength are not checked."])


def _footing(p, x, second):
    B, t, c, N, M = x["B"], x["t"], p["c"], p["N"], p["M"]
    W = B * B * t * 25e3
    V, e = N + W, M / (N + W)
    if second:                                                           # strips that cannot pull: iterate the contact area
        xs = (np.arange(4000) + .5) / 4000 * B - B / 2
        dA = B * B / 4000
        a, k = V / B**2, 0.0
        act = np.ones_like(xs, bool)
        ok = False
        for _ in range(200):
            s0, s1, s2 = act.sum() * dA, (xs[act]).sum() * dA, (xs[act]**2).sum() * dA
            det = s0 * s2 - s1 * s1
            if det <= 0: break
            a, k = (V * s2 - M * s1) / det, (M * s0 - V * s1) / det
            new = a + k * xs > 0
            if (new == act).all(): ok = True; break
            act = new
        qmax = a + k * B / 2 if ok else 1e9
    else:
        qmax = V / B**2 * (1 + 6 * e / B) if e <= B / 6 else (2 * V / (3 * B * (B / 2 - e)) if e < B / 2 else 1e9)
    d = t - .06 - .01
    Nu, qn = 1.4 * N, 1.4 * N / B**2                                     # mean design factor on column load
    fck = p["fck"] / 1e6
    vc = .035 * min(1 + sqrt(200 / (d * 1e3)), 2)**1.5 * sqrt(fck) * 1e6  # vmin
    # punching on every perimeter out to 2d; closer perimeters are stronger by 2d/a (EN 1992-1-1 6.4.4(2))
    punch = Nu * 1.15 / (4 * c * d) / (.4 * .6 * (1 - fck / 250) * p["fck"] / 1.5)   # crushing at the column face
    if second:
        g = (np.arange(600) + .5) / 600 * B - B / 2
        X, Y = np.meshgrid(g, g)
        dist = np.hypot(np.clip(abs(X) - c / 2, 0, None), np.clip(abs(Y) - c / 2, 0, None))
    for a in d * np.linspace(.25, 2, 8):
        if c / 2 + a > B / 2: break
        if second:
            inside = float((dist < a).mean()) * B * B
            h = np.linspace(0, pi / 2, 200)                              # perimeter traced as a chain of short straight pieces
            u = 4 * (c + float(np.hypot(np.diff(a * np.cos(h)), np.diff(a * np.sin(h))).sum()))
        else:
            inside, u = c * c + 4 * c * a + pi * a * a, 4 * c + 2 * pi * a
        punch = max(punch, max(Nu - qn * inside, 0) * 1.15 / (u * d) / (vc * 2 * d / a))
    x0 = c / 2 + d
    Vb = qn * float((g > x0).mean()) * B * B if second else qn * B * max(B / 2 - x0, 0)
    mu = qn * B * (B / 2 - c / 2)**2 / 2
    As = mu / (.9 * d * 500e6 / 1.15)
    return dict(bearing=qmax, uplift=e / B, util_punching=punch, util_shear=Vb / (B * d) / vc, volume=B * B * t, moment=mu, steel_area=max(As, .0015 * B * d), overhang_ratio=(B / 2 - c / 2) / t)


footing = DesignModel(
    "footing", "Square pad footing", "civil", {"footing": 6, "pad foundation": 6, "foundation": 3, "bearing": 1.5, "pad": 2, "soil": 1, "column load": 1, "spread footing": 2},
    [Param("N", "kN", ["column load", "axial load", "vertical load", "service load", "compression", "load", "axial force", "=N"], worse="high", desc="service column load"), Param("M", "kN*m", ["moment", "bending moment", "overturning moment"], 0.0, optional=True, worse="high", desc="service moment at the base"),
     Param("q_allow", "kPa", ["allowable bearing pressure", "allowable bearing capacity", "safe bearing capacity", "bearing capacity", "allowable soil pressure", "bearing pressure", "safe bearing pressure", "soil capacity", "soil"], worse="low", desc="allowable bearing pressure"), Param("c", "mm", ["column size", "column width", "square column", "column", "base plate"], 300, worse="low", desc="column width"),
     Param("fck", "MPa", ["concrete strength", "characteristic strength", "cylinder strength"], 30, material="fck", worse="low", desc="concrete strength")],
    [Var("B", "m", ["footing width", "width", "side length", "plan size"], .5, 8.0, .05, desc="side length"), Var("t", "mm", ["thickness", "footing thickness", "depth", "thick", "deep"], .25, 1.5, .025, desc="thickness")],
    [Out("bearing", "kPa", ["maximum pressure"]), Out("uplift", "", ["eccentricity ratio"]), Out("util_punching", "", ["punching utilisation"]), Out("util_shear", "", ["shear utilisation"]), Out("volume", "m3", ["concrete volume", "volume"]), Out("overhang_ratio", "", ["overhang ratio"])],
    [dict(out="bearing", op="<=", ref="q_allow", factor=1.0, source="allowable bearing pressure, footing weight included"), dict(out="uplift", op="<=", value=1 / 6, source="no uplift under the footing"), dict(out="util_punching", op="<=", value=1.0, source="EN 1992-1-1 6.4.4, no shear reinforcement, every perimeter out to 2d"),
     dict(out="util_shear", op="<=", value=1.0, source="EN 1992-1-1 6.2.2, vmin"), dict(out="overhang_ratio", op="<=", value=3.0, source="keeps the footing stiff enough for a linear pressure distribution")],
    "volume", lambda p, x: _footing(p, x, False), lambda p, x: _footing(p, x, True), ("closed-form pressure under a rigid pad", "strip-by-strip contact with no tension, area integration for punching"), tol={"*": .01, "util_punching": .02},
    drawing=lambda p, x, r: dict(title="Footing section", polygon=[(0, 0), (x["B"]*1e3, 0), (x["B"]*1e3, x["t"]*1e3), (0, x["t"]*1e3)], dims=[((0, 0), (x["B"]*1e3, 0), "B"), ((0, 0), (0, x["t"]*1e3), "t")], notes=[f"Square in plan, column {p['c']*1e3:.0f} mm", f"Bottom steel each way at least {r['steel_area']*1e6:.0f} mm2 in total"], length=x["B"]*1e3),
    solid=lambda p, x: dict(polygon=[(0, 0), (x["B"]*1e3, 0), (x["B"]*1e3, x["t"]*1e3), (0, x["t"]*1e3)], extrude=x["B"]*1e3, density=None, volume_output="volume"),
    imports={"N": "force_sls"}, references=["EN 1992-1-1:2004 6.2 and 6.4", "EN 1997-1"], formulas=["q = V/B²·(1 + 6e/B)", "vmin = 0.035·k^1.5·√fck"], limitations=["Settlement is not calculated. The allowable pressure must come from a site investigation. A mean load factor of 1.4 is used for concrete design."])
