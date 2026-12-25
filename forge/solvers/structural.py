from __future__ import annotations
from math import ceil, pi, sqrt
import numpy as np
from scipy.optimize import brentq
from forge.core.types import DesignModel, Out, Param, Var
from forge.solvers.linear import beam_fe, beam_shooting, frame, truss_joints
from forge.solvers.sections import CHS_NAMES, I_NAMES, I_SECTIONS, chs

SUPPORT = {"cantilever": r"(?<!propped )cantilever(?!ed retaining)", "propped cantilever": r"propped", "fixed-fixed": r"fixed[- ]fixed|(?:both ends|each end)[^.]{0,20}(?:fixed|built[- ]in|encastr)|(?:fixed|built[- ]in|encastr\w+) (?:at |on )?(?:both|each)|encastr",
           "simply supported": r"simpl[ye][- ]supported|simple supports|pinned (?:at|supports)|pin[- ](?:and|ended)[^.]{0,8}roller|simple span"}
ULS = dict(out="util_bending", op="<=", value=1.0, source="EN 1993-1-1 6.2.5 bending resistance")


def _loads(p):
    """Design (ULS) and service line loads from the load types that were given."""
    wu = p["gamma_G"] * p["dead"] + p["gamma_Q"] * (p["live"] + p["w"])
    return wu, p["dead"] + p["live"] + p["w"], p["gamma_Q"] * p["P"], p["P"]


def _beam_loads(extra=0.0):
    return [
        Param("dead", "kN/m", ["dead load", "permanent load", "permanent action", "superimposed dead load", "self-weight of floor", "finishes load", "dead", "permanent"], 0.0, optional=True, worse="high", desc="permanent line load"),
        Param("live", "kN/m", ["live load", "imposed load", "variable load", "variable action", "snow load", "occupancy load", "live", "imposed"], 0.0, optional=True, worse="high", desc="imposed line load"),
        Param("w", "kN/m", ["uniformly distributed load", "uniform load", "distributed load", "udl", "line load", "uniform loading", "load", "=w", "loading"], 0.0, optional=True, worse="high", desc="uniform line load"),
        Param("P", "kN", ["point load", "concentrated load", "central load", "tip load", "end load", "midspan load", "hoist load", "single load", "=P", "load"], 0.0, optional=True, worse="high", desc="point load"),
        Param("a", "m", ["point load position", "load position", "from the left support", "from the left end", "from the left", "from the support", "from the fixed end", "from one end"], -1.0, optional=True, positive=False, desc="point load position (midspan, or tip of a cantilever, when not given)"),
        Param("gamma_G", "", ["permanent load factor", "dead load factor"], 1.35, desc="load factor on permanent load (EN 1990)", worse="high"),
        Param("gamma_Q", "", ["imposed load factor", "live load factor", "load factor", "partial load factor"], 1.5, desc="load factor on imposed and unspecified loads (EN 1990)", worse="high"),
    ]


def _pos(p):
    return p["a"] if p["a"] >= 0 else (p["L"] if p["support"] == "cantilever" else p["L"] / 2)


SPAN = Param("L", "m", ["span", "clear span", "effective span", "beam length", "spanning", "length", "spans", "projecting", "projects", "projection", "=L", "long", "reach"], desc="span")


def _beam_eval(p, x, solver):
    s = I_SECTIONS[int(x["section"])]
    q, g = s.props(), 9.81
    self_w = q["A"] * p["density"] * g
    wu, ws, Pu, Ps = _loads(p)
    wu, ws, a = wu + p["gamma_G"] * self_w, ws + self_w, _pos(p)
    if solver == "fe":
        M, V, _, R1, R2 = beam_fe(p["L"], p["support"], wu, Pu, a)
        _, _, d1, S1, S2 = beam_fe(p["L"], p["support"], ws, Ps, a)
    else:
        M, V, _ = beam_shooting(p["L"], p["support"], wu, Pu, a)
        _, _, d1 = beam_shooting(p["L"], p["support"], ws, Ps, a)
        R1 = R2 = S1 = S2 = float("nan")
    fy, E = p["fy"], p["E"]
    k = s.klass(fy)
    W = q["Wply"] if k <= 2 else q["Wely"] if k == 3 else 0.6 * q["Wely"]
    G, Lb = E / 2.6, (p["Lb"] if p["Lb"] > 0 else p["L"])
    if p["restraint"] == "restrained":
        chi = 1.0
    else:
        nz = pi**2 * E * q["Iz"] / Lb**2
        Mcr = nz * sqrt(q["Iw"] / q["Iz"] + G * q["It"] / nz)          # C1 = 1.0, the safe value
        lam = sqrt(W * fy / Mcr)
        al = .21 if s.h / s.b <= 2 else .34
        phi = .5 * (1 + al * (lam - .2) + lam * lam)
        chi = min(1.0, 1 / (phi + sqrt(max(phi * phi - lam * lam, 0))))
    MR = W * fy
    return dict(util_bending=M / MR, util_ltb=M / (chi * MR), util_shear=V / (q["Av"] * fy / sqrt(3)), deflection=d1 / (E * q["Iy"]),
                mass=q["A"] * p["density"] * p["L"], depth=s.h, sf_yield=fy * q["Wely"] / max(beam_like(M, p, wu, ws, Pu, Ps), 1e-9),
                moment=M, shear=V, reaction_uls=max(R1, R2), reaction_sls=max(S1, S2), section_class=float(k))


def beam_like(M, p, wu, ws, Pu, Ps):
    """Service moment: scale exactly by re-solving with service loads."""
    return beam_fe(p["L"], p["support"], ws, Ps, _pos(p))[0]


def _i_drawing(p, x, r):
    s = I_SECTIONS[int(x["section"])]
    h, b, tw, tf = (v * 1e3 for v in (s.h, s.b, s.tw, s.tf))
    pts = [(0, 0), (b, 0), (b, tf), ((b+tw)/2, tf), ((b+tw)/2, h-tf), (b, h-tf), (b, h), (0, h), (0, h-tf), ((b-tw)/2, h-tf), ((b-tw)/2, tf), (0, tf)]
    return dict(title=s.name, polygon=pts, dims=[((0, 0), (b, 0), "b"), ((0, 0), (0, h), "h"), ((b, h-tf), (b, h), "tf"), (((b-tw)/2, h/2), ((b+tw)/2, h/2), "tw")],
                notes=[f"Length {p['L']*1e3:.0f} mm", "Root radii omitted from the outline"], length=p["L"] * 1e3)


beam = DesignModel(
    "beam", "Steel beam", "structural", {"beam": 2, "steel": 1, "lintel": 2, "joist": 1.5, "girder": 2, "IPE": 2, "HE[AB]": 1.5, "simply supported": 1, "cantilever": .8, "floor": .3, "span": .5, "crane": .5, "monorail": 1},
    [SPAN, *_beam_loads(),
     Param("support", "", [], "simply supported", enum=SUPPORT, desc="support condition"),
     Param("restraint", "", [], "unrestrained", enum={"unrestrained": r"(?:un|not |no )(?:laterally )?restrain\w*|without lateral|no lateral", "restrained": r"(?:fully|laterally|continuously|continuous lateral)[ -]+(?:laterally )?restrain\w*|(?:top|compression) flange (?:is )?(?:fully |continuously )?restrained|lateral restraint (?:is )?provided"}, desc="lateral restraint of the compression flange"),
     Param("Lb", "m", ["unbraced length", "restraint spacing", "lateral restraint spacing", "restrained every", "braced every", "laterally restrained every"], 0.0, optional=True, worse="high", desc="distance between lateral restraints (full span when not given)"),
     Param("fy", "MPa", ["yield strength", "yield stress", "design strength", "=fy"], 235, material="fy", worse="low", desc="yield strength"),
     Param("E", "GPa", ["elastic modulus", "young's modulus", "modulus of elasticity", "=E"], 210, material="E", worse="low", desc="elastic modulus"),
     Param("density", "kg/m3", ["density"], 7850, material="density", desc="density")],
    [Var("section", "", [], choices=I_NAMES, desc="rolled section", label_re=r"\b(?:IPE|HE\s?[AB])\s?\d{3}\b|\bIPE\s?80\b")],
    [Out("util_bending", "", ["bending utilisation", "bending utilization", "utilisation", "utilization", "unity check"]),
     Out("util_ltb", "", ["lateral torsional utilisation", "ltb utilisation"]), Out("util_shear", "", ["shear utilisation"]),
     Out("deflection", "mm", ["deflection", "deflections", "sag", "vertical movement", "deflect"]), Out("mass", "kg", ["mass", "total mass", "beam weight", "weight"]),
     Out("depth", "mm", ["depth", "beam depth", "overall depth", "structural depth", "height", "deep", "headroom depth"]),
     Out("sf_yield", "", ["safety factor", "factor of safety", "safety factor against yield", "factor of safety against yielding", "yield margin", "fos"], ">=")],
    [ULS, dict(out="util_ltb", op="<=", value=1.0, source="EN 1993-1-1 6.3.2.2 lateral torsional buckling, C1 = 1.0"),
     dict(out="util_shear", op="<=", value=0.5, source="EN 1993-1-1 6.2.6, kept below 0.5 so shear does not reduce bending resistance"),
     dict(out="deflection", op="<=", ref="L", factor=1 / 250, source="common service limit span/250 (not stated by the client)", replaceable=True)],
    "mass", lambda p, x: _beam_eval(p, x, "fe"), lambda p, x: {k: v for k, v in _beam_eval(p, x, "shoot").items() if v == v},
    ("direct stiffness finite elements + EN 1993-1-1", "integration of the beam equation + EN 1993-1-1"),
    tol={"*": 0.005}, span="L", drawing=_i_drawing, exports={"force_uls": "reaction_uls", "force_sls": "reaction_sls"},
    references=["EN 1993-1-1:2005", "EN 1990"], formulas=["M_c,Rd = W·fy/γM0 (γM0 = 1.0)", "M_cr = (π²EIz/L²)·√(Iw/Iz + L²GIt/(π²EIz))", "V_pl,Rd = Av·fy/√3"],
    limitations=["Single span. Web bearing, vibration, connections and fire are not checked."])


def _timber_eval(p, x, solver):
    b, h = x["b"], x["h"]
    A, I, W = b * h, b * h**3 / 12, b * h * h / 6
    wu, ws, Pu, Ps = _loads(p)
    sw, a = A * p["density"] * 9.81, _pos(p)
    if solver == "fe":
        M, V, _, R1, R2 = beam_fe(p["L"], p["support"], wu + 1.35 * sw, Pu, a)
        d = beam_fe(p["L"], p["support"], ws + sw, Ps, a)[2]
    else:
        M, V, _ = beam_shooting(p["L"], p["support"], wu + 1.35 * sw, Pu, a)
        d, R1, R2 = beam_shooting(p["L"], p["support"], ws + sw, Ps, a)[2], float("nan"), float("nan")
    kmod, gM = p["kmod"], 1.3
    fm, fv = kmod * p["fy"] / gM, kmod * 4.0e6 / gM * .67
    shear_flex = 1 + 0.96 * (h / p["L"])**2 * 16                       # shear deflection with E/G = 16
    return dict(util_bending=M / W / fm, util_shear=1.5 * V / A / fv, deflection=d / (p["E"] * I) * shear_flex * (1 + p["kdef"]), mass=A * p["density"] * p["L"],
                depth=h, slenderness=h / b, moment=M, shear=V, reaction_uls=max(R1, R2))


def _rect_drawing(b, h, L, title, notes=()):
    b, h = b * 1e3, h * 1e3
    return dict(title=title, polygon=[(0, 0), (b, 0), (b, h), (0, h)], dims=[((0, 0), (b, 0), "b"), ((0, 0), (0, h), "h")], notes=[f"Length {L*1e3:.0f} mm", *notes], length=L * 1e3)


timber_beam = DesignModel(
    "timber_beam", "Timber beam", "structural", {"timber": 3, "wood": 3, "glulam": 3, "C24": 2, "C16": 2, "GL24": 2, "joist": 2, "beam": 1, "rafter": 2, "span": .3},
    [SPAN, *_beam_loads(), Param("support", "", [], "simply supported", enum=SUPPORT, desc="support condition"),
     Param("fy", "MPa", ["bending strength", "=fm,k"], 24, material="fy", worse="low", desc="characteristic bending strength"),
     Param("E", "GPa", ["elastic modulus", "young's modulus", "modulus of elasticity"], 11, material="E", worse="low", desc="mean elastic modulus"),
     Param("density", "kg/m3", ["density"], 420, material="density", desc="density"),
     Param("kmod", "", ["kmod", "modification factor"], 0.8, worse="low", desc="load duration factor, medium term, service class 1 or 2"),
     Param("kdef", "", ["kdef", "creep factor"], 0.6, worse="high", desc="creep factor, service class 1")],
    [Var("b", "mm", ["width", "breadth", "wide"], 38e-3, 200e-3, 1e-3 * 6, desc="width"), Var("h", "mm", ["depth", "beam depth", "deep"], 95e-3, 800e-3, 5e-3, desc="depth")],
    [Out("util_bending", "", ["utilisation", "utilization", "bending utilisation"]), Out("util_shear", "", ["shear utilisation"]),
     Out("deflection", "mm", ["deflection", "sag", "deflect", "final deflection"]), Out("mass", "kg", ["mass", "weight"]), Out("slenderness", "", ["depth to width ratio"])],
    [dict(out="util_bending", op="<=", value=1.0, source="EN 1995-1-1 6.1.6"), dict(out="util_shear", op="<=", value=1.0, source="EN 1995-1-1 6.1.7, kcr = 0.67"),
     dict(out="deflection", op="<=", ref="L", factor=1 / 250, source="common service limit span/250 (not stated by the client)", replaceable=True),
     dict(out="slenderness", op="<=", value=4.0, source="proportion that avoids lateral buckling with ends held in position")],
    "mass", lambda p, x: _timber_eval(p, x, "fe"), lambda p, x: {k: v for k, v in _timber_eval(p, x, "shoot").items() if v == v},
    ("direct stiffness finite elements + EN 1995-1-1", "integration of the beam equation + EN 1995-1-1"), tol={"*": .005}, span="L",
    drawing=lambda p, x, r: _rect_drawing(x["b"], x["h"], p["L"], "Timber beam"), exports={"force_uls": "reaction_uls"},
    references=["EN 1995-1-1", "EN 338"], formulas=["σm,d = M/W ≤ kmod·fm,k/γM", "τd = 1.5V/(kcr·b·h)"], limitations=["Bearing at supports, notches and vibration are not checked."])

ENDS = {"fixed-free": r"fixed[- ](?:and )?free|free[- ]standing|cantilever|flagpole|free at (?:the )?top", "fixed-fixed": r"fixed[- ]fixed|(?:both ends|each end)[^.]{0,12}fixed|fixed (?:at )?(?:both|each)", "fixed-pinned": r"fixed[- ]pinned|pinned[- ]fixed|one end fixed", "pinned-pinned": r"pin(?:ned)?[- ]pin(?:ned)?|pin[- ]ended|(?:both ends|each end)[^.]{0,12}pinned|pinned (?:at )?(?:both|each|ends)|pinned"}
KF = {"fixed-free": 2.0, "fixed-fixed": .5, "fixed-pinned": .7, "pinned-pinned": 1.0}


def _buckling_fe(EI, L, ends, n=24):
    """Euler load from an eigenvalue problem, no effective length factor."""
    from scipy.linalg import eigh
    h, m = L / n, n + 1
    K, G = np.zeros((2*m, 2*m)), np.zeros((2*m, 2*m))
    k = EI / h**3 * np.array([[12, 6*h, -12, 6*h], [6*h, 4*h*h, -6*h, 2*h*h], [-12, -6*h, 12, -6*h], [6*h, 2*h*h, -6*h, 4*h*h]])
    g = 1 / (30*h) * np.array([[36, 3*h, -36, 3*h], [3*h, 4*h*h, -3*h, -h*h], [-36, -3*h, 36, -3*h], [3*h, -h*h, -3*h, 4*h*h]])
    for i in range(n):
        s = slice(2*i, 2*i+4)
        K[s, s] += k; G[s, s] += g
    fix = {"fixed-free": [0, 1], "fixed-fixed": [0, 1, 2*m-2, 2*m-1], "fixed-pinned": [0, 1, 2*m-2], "pinned-pinned": [0, 2*m-2]}[ends]
    f = np.setdiff1d(np.arange(2*m), fix)
    # smallest load = largest eigenvalue of G x = mu K x
    return 1 / eigh(G[np.ix_(f, f)], K[np.ix_(f, f)], eigvals_only=True)[-1]


_EIG = {}


def _col_eval(p, x, second):
    s = I_SECTIONS[int(x["section"])]
    q, fy, E, L, N = s.props(), p["fy"], p["E"], p["L"], p["N"]
    M = p["M"] + N * p["e"]
    r = {}
    if s.klass(fy, True) == 4:
        q = dict(q, A=.7 * q["A"])                                      # slender sections are penalised, not designed
    for ax, I, cur in (("major", q["Iy"], (.21 if s.h/s.b > 1.2 else .34)), ("minor", q["Iz"], (.34 if s.h/s.b > 1.2 else .49))):
        if second:
            key = (p["ends"],)
            _EIG.setdefault(key, _buckling_fe(1.0, 1.0, p["ends"]))
            Ncr = _EIG[key] * E * I / L**2
            lam = sqrt(q["A"] * fy / Ncr)
            eta, scr = cur * max(lam - .2, 0), Ncr / q["A"]            # first yield of an imperfect column
            sig = fy if lam <= .2 else brentq(lambda t: t + eta * t / (1 - t / scr) - fy, 0, min(fy, scr) * (1 - 1e-12))
            chi = min(sig / fy, 1)
        else:
            Ncr = pi**2 * E * I / (KF[p["ends"]] * L)**2
            lam = sqrt(q["A"] * fy / Ncr)
            phi = .5 * (1 + cur * (lam - .2) + lam * lam)
            chi = min(1, 1 / (phi + sqrt(phi*phi - lam*lam)))
        r[ax] = (N / (chi * q["A"] * fy), Ncr, lam)
    amp = 1 / max(1 - N / r["major"][1], 1e-3)
    um = amp * M / (q["Wely"] * fy)
    return dict(util_major=r["major"][0] + um, util_minor=r["minor"][0] + um, util_squash=N / (q["A"] * fy) + um, slenderness=r["minor"][2] * pi * sqrt(E / fy),
                mass=q["A"] * p["density"] * L, axial_uls=N + 1.35 * q["A"] * p["density"] * L * 9.81, section_class=float(s.klass(fy, True)),
                sf_buckling=min(r["major"][1], r["minor"][1]) / N, depth=s.h)


column = DesignModel(
    "column", "Steel column", "structural", {"column": 3, "strut": 3, "stanchion": 3, "steel": .5, "buckling": 1.5, "axial": 1, "compression member": 2, "post": 1, "HE[AB]": 1},
    [Param("N", "kN", ["axial load", "axial force", "axial compression", "compressive load", "compressive force", "design load", "factored load", "vertical load", "compression", "load", "=N", "=P"], worse="high", desc="design axial load"),
     Param("L", "m", ["height", "length", "column height", "storey height", "unsupported length", "tall", "long", "high", "=L"], worse="high", desc="column length"),
     Param("M", "kN*m", ["bending moment", "end moment", "moment"], 0.0, optional=True, worse="high", desc="design moment about the strong axis"),
     Param("e", "mm", ["eccentricity", "eccentric by", "off-centre by"], 0.0, optional=True, worse="high", desc="load eccentricity"),
     Param("ends", "", [], "pinned-pinned", enum=ENDS, desc="end conditions"),
     Param("fy", "MPa", ["yield strength", "yield stress", "=fy"], 235, material="fy", worse="low", desc="yield strength"),
     Param("E", "GPa", ["elastic modulus", "young's modulus", "=E"], 210, material="E", worse="low", desc="elastic modulus"), Param("density", "kg/m3", ["density"], 7850, material="density", desc="density")],
    [Var("section", "", [], choices=I_NAMES, desc="rolled section", label_re=r"\b(?:IPE|HE\s?[AB])\s?\d{3}\b")],
    [Out("util_minor", "", ["utilisation", "utilization", "buckling utilisation"]), Out("util_major", "", ["major axis utilisation"]), Out("util_squash", "", ["squash utilisation"]),
     Out("slenderness", "", ["slenderness", "slenderness ratio"]), Out("mass", "kg", ["mass", "weight"]), Out("section_class", "", ["section class"]),
     Out("sf_buckling", "", ["factor of safety", "safety factor", "safety factor against buckling", "factor of safety against buckling"], ">="), Out("depth", "mm", ["depth", "section depth"])],
    [dict(out="util_minor", op="<=", value=1.0, source="EN 1993-1-1 6.3.1 buckling, weak axis"), dict(out="util_major", op="<=", value=1.0, source="EN 1993-1-1 6.3.1 buckling, strong axis"),
     dict(out="util_squash", op="<=", value=1.0, source="EN 1993-1-1 6.2.4"), dict(out="section_class", op="<=", value=3.0, source="EN 1993-1-1 Table 5.2, no local buckling before yield"),
     dict(out="slenderness", op="<=", value=200, source="usual practical limit for main compression members", replaceable=True)],
    "mass", lambda p, x: _col_eval(p, x, False), lambda p, x: _col_eval(p, x, True), ("EN 1993-1-1 buckling curves with effective lengths", "finite element eigenvalue + first yield of an imperfect column"),
    tol={"*": .02}, drawing=_i_drawing, exports={"force_uls": "axial_uls", "force_sls": "axial_uls"}, imports={"N": "force_uls"}, references=["EN 1993-1-1:2005 6.3"],
    formulas=["χ = 1/(Φ + √(Φ² - λ²))", "N_b,Rd = χ·A·fy"], limitations=["Moment and axial load are combined with a safe linear sum. Base plate and connections are not designed."])

BARS = [10, 12, 16, 20, 25, 32]


def _rc_forces(p, h):
    sw = p["b"] * h * 25e3
    if p["L"] > 0:
        wu = 1.35 * (p["dead"] + sw) + 1.5 * (p["live"] + p["w"])
        return max(p["MEd"], wu * p["L"]**2 / 8 + 1.5 * p["P"] * p["L"] / 4), max(p["VEd"], wu * p["L"] / 2 + .75 * p["P"])
    return p["MEd"], p["VEd"]


def _rc_eval(p, x, fibre):
    n, dia, h, b = x["n"], BARS[int(x["bar"])] / 1e3, x["h"], p["b"]
    As, d = n * pi * dia**2 / 4, h - p["cover"] - .010 - dia / 2       # 10 mm links
    M, V = _rc_forces(p, h)
    fcd, fyd, Es, ecu = .85 * p["fck"] / 1.5, p["fyk"] / 1.15, 200e9, .0035
    if not fibre:
        # rectangular stress block; steel stress from strain compatibility
        f = lambda c: .8 * c * b * fcd - As * min(Es * ecu * (d - c) / c, fyd)
        c = brentq(f, 1e-4, 2 * h)
        MR = .8 * c * b * fcd * (d - .4 * c)
    else:
        t = (np.arange(400) + .5) / 400                                # parabola-rectangle integrated through the depth
        sig = fcd * np.where(ecu * t < .002, 1 - (1 - np.minimum(ecu * t, .002) / .002)**2, 1.0)
        f = lambda c: sig.mean() * c * b - As * min(Es * ecu * (d - c) / c, fyd)
        c = brentq(f, 1e-4, 2 * h)
        MR = (sig * (d - c + c * t)).mean() * c * b
    fctm = .3 * (p["fck"] / 1e6)**(2 / 3) * 1e6
    z, nu = .9 * d, .6 * (1 - p["fck"] / 250e6)
    gap = (b - 2 * (p["cover"] + .010) - n * dia) / max(n - 1, 1)
    rho = As / (b * d)
    r0 = sqrt(p["fck"] / 1e6) / 1e3
    ld = 11 + 1.5 * sqrt(p["fck"] / 1e6) * r0 / max(rho, 1e-6) + (3.2 * sqrt(p["fck"] / 1e6) * (r0 / rho - 1)**1.5 if rho < r0 else 0)
    asw = V / (z * p["fyk"] / 1.15 * 2.5)
    return dict(util_bending=M / MR, ductility=c / d, util_strut=V / (b * z * nu * p["fck"] / 1.5 / (2.5 + .4)), steel_ratio_min=As / max(.26 * fctm / p["fyk"] * b * d, .0013 * b * d),
                bar_gap=gap, util_span_depth=(p["L"] / d) / ld if p["L"] > 0 else 0.0, cost=b * h * 1.0 + As * 7850 * .0125, moment=M, shear=V, moment_capacity=MR, link_area_per_m=asw, steel_area=As, depth=h)


def _rc_drawing(p, x, r):
    d = _rect_drawing(p["b"], x["h"], p["L"] or 1.0, "Reinforced concrete beam")
    n, dia = int(x["n"]), BARS[int(x["bar"])]
    c = p["cover"] * 1e3 + 10 + dia / 2
    d["circles"] = [((c + i * (p["b"] * 1e3 - 2 * c) / max(n - 1, 1), c), dia / 2) for i in range(n)]
    s = min(.75 * (x["h"] - .05), .3)
    d["notes"] += [f"{n} no. {dia} mm bars, cover {p['cover']*1e3:.0f} mm", f"Links: at least {max(r['link_area_per_m'], .08*sqrt(p['fck']/1e6)/(p['fyk']/1e6)*p['b'])*1e6:.0f} mm2 per m, spacing up to {s*1e3:.0f} mm"]
    d["no_solid"] = True
    return d


rc_beam = DesignModel(
    "rc_beam", "Reinforced concrete beam", "structural", {"reinforced concrete": 4, "concrete beam": 4, "RC beam": 4, "rebar": 2, "reinforcement": 2, "concrete": 1, "beam": 1, "tension bars": 1, r"C\d\d/\d\d": 3},
    [Param("L", "m", ["span", "effective span", "spanning", "spans", "=L", "long", "length"], 0.0, optional=True, worse="high", desc="simply supported span"),
     Param("b", "mm", ["width", "beam width", "wide", "breadth", "=b"], 300, worse="low", desc="beam width"),
     *[q for q in _beam_loads() if q.name in ("dead", "live", "w", "P")],
     Param("MEd", "kN*m", ["design moment", "bending moment", "ultimate moment", "factored moment", "moment"], 0.0, optional=True, worse="high", desc="design moment"),
     Param("VEd", "kN", ["design shear", "shear force", "ultimate shear", "factored shear", "shear"], 0.0, optional=True, worse="high", desc="design shear"),
     Param("fck", "MPa", ["concrete strength", "characteristic strength", "cylinder strength", "=fck"], 30, material="fck", worse="low", desc="concrete cylinder strength"),
     Param("fyk", "MPa", ["reinforcement yield strength", "steel yield strength", "rebar strength", "yield strength", "=fyk"], 500, worse="low", desc="reinforcement strength"),
     Param("cover", "mm", ["cover", "nominal cover", "concrete cover"], 35, spread=.15, worse="high", desc="nominal cover to links")],
    [Var("h", "mm", ["overall depth", "depth", "beam depth", "deep"], .2, 1.2, .025, desc="overall depth"), Var("n", "", ["bars", "number of bars"], 2, 8, 1, desc="number of tension bars"),
     Var("bar", "", [], choices=[f"{d} mm" for d in BARS], desc="bar diameter")],
    [Out("util_bending", "", ["utilisation", "utilization", "bending utilisation"]), Out("ductility", "", ["neutral axis ratio"]), Out("util_strut", "", ["strut utilisation"]), Out("steel_ratio_min", "", ["minimum steel ratio"], ">="),
     Out("bar_gap", "mm", ["bar spacing", "clear spacing"], ">="), Out("util_span_depth", "", ["span to depth check"]), Out("cost", "", ["relative cost"])],
    [dict(out="util_bending", op="<=", value=1.0, source="EN 1992-1-1 6.1"), dict(out="ductility", op="<=", value=.45, source="EN 1992-1-1 5.6.3 neutral axis limit"),
     dict(out="util_strut", op="<=", value=1.0, source="EN 1992-1-1 6.2.3, cot θ = 2.5"), dict(out="steel_ratio_min", op=">=", value=1.0, source="EN 1992-1-1 9.2.1.1"),
     dict(out="bar_gap", op=">=", value=25, source="EN 1992-1-1 8.2 (20 mm aggregate)"), dict(out="util_span_depth", op="<=", value=1.0, source="EN 1992-1-1 7.4.2 span/depth check for deflection")],
    "cost", lambda p, x: _rc_eval(p, x, False), lambda p, x: _rc_eval(p, x, True), ("rectangular stress block", "parabola-rectangle fibre integration"), tol={"util_bending": .03, "moment_capacity": .03, "ductility": .06, "*": .005},
    span=None, drawing=_rc_drawing, exports={}, references=["EN 1992-1-1:2004"], formulas=["M_Rd = 0.8·x·b·fcd·(d - 0.4x)", "Asw/s = V/(z·fywd·cot θ)"],
    limitations=["Simply supported, singly reinforced. Crack width, anchorage and curtailment are not checked. 'cost' is a relative figure, not a price."])


def _truss_geometry(p):
    n = max(2, 2 * int(ceil(p["panels"] / 2 - 1e-9)))
    dx, H = p["L"] / n, p["H"]
    nodes = [(i * dx, 0.0) for i in range(n + 1)] + [(i * dx, H) for i in range(1, n)]
    top = lambda i: n + i
    bars = [(i, i + 1, "chord") for i in range(n)] + [(top(i), top(i + 1), "chord") for i in range(1, n - 1)]
    bars += [(0, top(1), "chord"), (n, top(n - 1), "chord")] + [(i, top(i), "web") for i in range(1, n)]
    for i in range(1, n):                                               # Pratt pattern: diagonals fall toward midspan
        if i < n // 2: bars.append((top(i), i + 1, "web"))
        elif i > n // 2: bars.append((top(i), i - 1, "web"))
    return n, nodes, bars


def _truss_eval(p, x, second):
    n, nodes, bars = _truss_geometry(p)
    S = {"chord": chs(x["chord"]), "web": chs(x["web"])}
    E, fy = p["E"], p["fy"]
    lens = [float(np.hypot(*np.subtract(nodes[j], nodes[i]))) for i, j, _ in bars]
    mass = sum(S[g]["A"] * l for (_, _, g), l in zip(bars, lens)) * p["density"]
    serv = (p["dead"] + p["live"] + p["w"]) * p["L"] / n
    ult = (1.35 * p["dead"] + 1.5 * (p["live"] + p["w"])) * p["L"] / n
    sw = mass * 9.81 / n
    where = [i for i in range(1, n)] if p["loaded"] == "bottom" else [n + i for i in range(1, n)]
    pts = {m: (0, -(ult + 1.5 * p["Pn"] + 1.35 * sw), 0) for m in where}
    spts = {m: (0, -(serv + p["Pn"] + sw), 0) for m in where}
    sup = {0: (1, 1, 0), n: (0, 1, 0)}
    if second:
        ij = [(i, j) for i, j, _ in bars]
        f = truss_joints(nodes, ij, sup, pts)
        fs = truss_joints(nodes, ij, sup, spts)
        mid = truss_joints(nodes, ij, sup, {n // 2: (0, -1.0, 0)})     # unit load method
        defl = abs(sum(a * b * l / (E * S[g]["A"]) for a, b, l, (_, _, g) in zip(fs, mid, lens, bars)))
    else:
        mem = [(i, j, E, S[g]["A"], 0, True) for i, j, g in bars]
        f = -frame(nodes, mem, sup, pts)["member"][:, 0]
        defl = abs(frame(nodes, mem, sup, spts)["u"][n // 2, 1])
    ut = uc = 0.0
    lam_max = 0.0
    for (i, j, g), F, l in zip(bars, f, lens):
        A, I = S[g]["A"], S[g]["I"]
        if F >= 0:
            ut = max(ut, F / (A * fy))
        else:
            lam = sqrt(A * fy / (pi**2 * E * I / l**2))
            phi = .5 * (1 + .21 * (lam - .2) + lam * lam)
            chi = min(1, 1 / (phi + sqrt(phi * phi - lam * lam)))
            uc = max(uc, -F / (chi * A * fy))
            lam_max = max(lam_max, l / sqrt(I / A))
    return dict(util_tension=ut, util_compression=uc, deflection=float(defl), slenderness=lam_max, mass=mass, web_fits=S["web"]["D"] / S["chord"]["D"],
                max_force=float(max(abs(f))), reaction_uls=(n - 1) * (ult + 1.5 * p["Pn"] + 1.35 * sw) / 2)


def _truss_drawing(p, x, r):
    n, nodes, bars = _truss_geometry(p)
    L, H = p["L"] * 1e3, p["H"] * 1e3
    return dict(title="Truss elevation", lines=[((nodes[i][0]*1e3, nodes[i][1]*1e3), (nodes[j][0]*1e3, nodes[j][1]*1e3)) for i, j, _ in bars],
                dims=[((0, 0), (L, 0), "span"), ((L / n * 1, 0), (L / n * 1, H), "height"), ((0, 0), (L / n, 0), "panel")], notes=[f"Chords {CHS_NAMES[int(x['chord'])]}", f"Webs {CHS_NAMES[int(x['web'])]}"], length=0, no_solid=True)


truss = DesignModel(
    "truss", "Steel truss", "structural", {"truss": 5, "chord": 2, "panel": 1, "pratt": 2, "footbridge": 1, "steel": .3, "roof": .5},
    [Param("L", "m", ["span", "spanning", "spans", "clear span", "long", "length", "=L"], worse="high", desc="span"), Param("H", "m", ["height", "truss height", "truss depth", "depth", "deep", "high", "=H"], worse="low", desc="truss height"),
     Param("panels", "", ["panels", "bays", "panel"], 8, count=True, desc="number of panels"), *[q for q in _beam_loads() if q.name in ("dead", "live", "w")],
     Param("Pn", "kN", ["load per node", "node load", "panel load", "panel point load", "nodal load", "load at each node", "at each panel point", "point load", "load"], 0.0, optional=True, worse="high", desc="load at each loaded node"),
     Param("loaded", "", [], "top", enum={"bottom": r"bottom chord (?:is |nodes )?(?:is |are )?loaded|(?:on|to|along) the bottom chord", "top": r"(?:on|to|along|at) the top chord|top chord"}, optional=True, desc="loaded chord"),
     Param("fy", "MPa", ["yield strength", "yield stress", "=fy"], 235, material="fy", worse="low", desc="yield strength"), Param("E", "GPa", ["elastic modulus", "=E"], 210, material="E", worse="low", desc="elastic modulus"),
     Param("density", "kg/m3", ["density"], 7850, material="density", desc="density")],
    [Var("chord", "", [], choices=CHS_NAMES, desc="chord tube"), Var("web", "", [], choices=CHS_NAMES, desc="web tube")],
    [Out("util_tension", "", ["tension utilisation"]), Out("util_compression", "", ["utilisation", "utilization", "compression utilisation"]), Out("deflection", "mm", ["deflection", "sag", "deflect"]),
     Out("slenderness", "", ["slenderness", "slenderness ratio"]), Out("mass", "kg", ["mass", "weight", "total mass", "steel weight"]), Out("web_fits", "", ["web to chord ratio"])],
    [dict(out="util_tension", op="<=", value=1.0, source="EN 1993-1-1 6.2.3"), dict(out="util_compression", op="<=", value=1.0, source="EN 1993-1-1 6.3.1, curve a, effective length = member length"),
     dict(out="deflection", op="<=", ref="L", factor=1 / 250, source="common service limit span/250 (not stated by the client)", replaceable=True), dict(out="slenderness", op="<=", value=180, source="usual limit for compression members", replaceable=True),
     dict(out="web_fits", op="<=", value=1.0, source="web tube must not be wider than the chord")],
    "mass", lambda p, x: _truss_eval(p, x, False), lambda p, x: _truss_eval(p, x, True), ("stiffness matrix", "joint equilibrium and unit load method"), tol={"*": .005}, span="L", drawing=_truss_drawing,
    exports={"force_uls": "reaction_uls"}, references=["EN 1993-1-1:2005"], formulas=["N_t,Rd = A·fy", "δ = Σ N·n·l/(E·A)"], limitations=["Joint strength (EN 1993-1-8 section 7) and out-of-plane bracing are not checked."])
