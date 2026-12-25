from __future__ import annotations
from math import exp, log, log10, pi, sqrt
import numpy as np
from scipy.linalg import solve_banded
from scipy.optimize import brentq
from forge.core.types import DesignModel, Out, Param, Var
from forge.solvers.linear import beam_shooting

FY = Param("fy", "MPa", ["yield strength", "yield stress", "=fy", "=Sy"], material="fy", worse="low", desc="yield strength (or name a material)")
E_ = Param("E", "GPa", ["elastic modulus", "young's modulus", "modulus of elasticity", "=E"], 205, material="E", worse="low", desc="elastic modulus")
RHO = Param("density", "kg/m3", ["density", "material density"], 7850, material="density", desc="density")
SF = ["safety factor", "factor of safety", "fos", "design factor", "safety factor on yield", "factor of safety against yielding", "safety factor against yielding"]


def _bracket(p, x, second):
    b, t, L, F, E = x["b"], x["t"], p["L"], p["F"], p["E"]
    A, I = b * t, b * t**3 / 12
    w = A * p["density"] * 9.81
    if second:
        M, V, v = beam_shooting(L, "cantilever", w, F, L)
    else:
        M, V, v = F * L + w * L * L / 2, F + w * L, F * L**3 / 3 + w * L**4 / 8
    s, tau = M * t / 2 / I, 1.5 * V / A
    vm = max(s, sqrt(3) * tau) * p["Kt"]
    return dict(stress=vm, sf=p["fy"] / vm, deflection=v / (E * I) + 1.2 * V * L / (E / 2.6 * A), mass=A * L * p["density"], width_ratio=b / t)


def _bracket_solid(p, x):
    b, t, L = x["b"] * 1e3, x["t"] * 1e3, p["L"] * 1e3
    return dict(polygon=[(0, 0), (L, 0), (L, t), (0, t)], extrude=b, density=p["density"], mass_output="mass")


def _bracket_twin(p, x):
    return dict(kind="cantilever", L=p["L"], b=x["b"], t=x["t"], F=p["F"], E=p["E"], nu=.3, density=p["density"], compare={"deflection": .05, "nominal_stress": .05},
                nominal_stress=6 * p["F"] * p["L"] / (x["b"] * x["t"]**2))


bracket = DesignModel(
    "bracket", "Cantilever plate bracket", "mechanical", {"bracket": 4, "cantilever": 1.5, "plate": 1.5, "flat bar": 3, "lug": 1, "mounting": 1, "shelf": 1, "arm": 1.5, "lever": 1.5, "tip load": 1},
    [Param("F", "N", ["tip load", "end load", "tip force", "applied load", "vertical load", "load", "force", "=F", "=P"], worse="high", desc="tip load"),
     Param("L", "mm", ["length", "reach", "projection", "overhang", "cantilever length", "arm length", "long", "projects", "projecting", "extends", "from the wall", "=L"], worse="high", desc="length"), FY, E_, RHO,
     Param("Kt", "", ["stress concentration factor", "stress concentration", "=Kt"], 1.0, optional=True, worse="high", desc="stress concentration factor")],
    [Var("b", "mm", ["width", "breadth", "wide"], .010, .300, .005, desc="width"), Var("t", "mm", ["thickness", "plate thickness", "thick", "depth"], .003, .100, .001, desc="thickness in the load direction")],
    [Out("stress", "MPa", ["stress", "von mises stress", "bending stress", "peak stress", "allowable stress"]), Out("sf", "", SF, ">="), Out("deflection", "mm", ["deflection", "tip deflection", "displacement", "deflect", "sag"]),
     Out("mass", "kg", ["mass", "weight", "total mass"]), Out("width_ratio", "", ["width to thickness ratio"])],
    [dict(out="sf", op=">=", value=1.5, source="default safety factor on yield (not stated by the client)", replaceable=True), dict(out="deflection", op="<=", ref="L", factor=1 / 100, source="default stiffness limit L/100 (not stated by the client)", replaceable=True),
     dict(out="width_ratio", op="<=", value=15.0, source="keeps the plate in the range where beam theory holds"), dict(out="width_ratio", op=">=", value=1.0, source="avoids sideways instability")],
    "mass", lambda p, x: _bracket(p, x, False), lambda p, x: _bracket(p, x, True), ("beam formulas with shear", "integration of the beam equation"), tol={"*": .01}, span="L",
    drawing=lambda p, x, r: dict(title="Bracket plate, side view", polygon=[(0, 0), (p["L"]*1e3, 0), (p["L"]*1e3, x["t"]*1e3), (0, x["t"]*1e3)], dims=[((0, 0), (p["L"]*1e3, 0), "L"), ((0, 0), (0, x["t"]*1e3), "t")], notes=[f"Width {x['b']*1e3:.0f} mm", "Fixed at the left end"], length=x["b"]*1e3),
    solid=_bracket_solid, twin=_bracket_twin, references=["Euler-Bernoulli and Timoshenko beam theory"], formulas=["σ = 6FL/(bt²)", "δ = FL³/(3EI) + 1.2FL/(GA)"],
    limitations=["Static load. The wall fixing (bolts or weld) and fatigue are not designed."])


def _shaft_loads(p):
    T = p["T"] if p["T"] > 0 else (p["P"] / p["n"] if p["n"] > 0 else 0.0)
    return T, max(p["M"], p["F"] * p["Ls"] / 4)


def _shaft(p, x, second):
    d = x["d"]
    T, M = _shaft_loads(p)
    Sut, Sy = p["fu"], p["fy"]
    ka = min(4.51 * (Sut / 1e6)**-.265, 1.0)
    kb = 1.24 * (d * 1e3)**-.107 if d <= .051 else 1.51 * (d * 1e3)**-.157
    Se = ka * kb * min(.5 * Sut, 700e6) * .868                          # 99 % reliability is .814; 95 % is .868
    if second:
        th = np.linspace(0, 2 * pi, 721)[:-1]                           # rotate the shaft and build the stress history
        r = d / 2
        ys = np.linspace(-r, r, 4001)
        ch = 2 * np.sqrt(np.clip(r * r - ys**2, 0, None))
        I = float(np.trapezoid(ys**2 * ch, ys))
        sig, tau = p["Kf"] * M * r * np.cos(th) / I, p["Kfs"] * T * r / (2 * I)
        sa, sm = (sig.max() - sig.min()) / 2, sqrt(3) * tau
        nf = 1 / (sa / Se + sm / Sut)
        vm = 0.0
        for s in sig[::20]:
            e = np.linalg.eigvalsh([[s, tau, 0], [tau, 0, 0], [0, 0, 0]])
            vm = max(vm, sqrt(((e[0]-e[1])**2 + (e[1]-e[2])**2 + (e[2]-e[0])**2) / 2))
        J = 2 * I
    else:
        sa, sm = 32 * p["Kf"] * M / (pi * d**3), sqrt(3) * 16 * p["Kfs"] * T / (pi * d**3)
        nf = 1 / (sa / Se + sm / Sut)
        vm = sqrt(sa**2 + sm**2)
        J = pi * d**4 / 32
    return dict(sf_fatigue=nf, sf_yield=Sy / vm, twist=T / (p["E"] / 2.58 * J), stress=vm, mass=pi / 4 * d * d * (p["Ls"] or 1.0) * p["density"], torque=T, moment=M, diameter=d)


shaft = DesignModel(
    "shaft", "Rotating shaft", "mechanical", {"shaft": 5, "rpm": 2, "torque": 1.5, "rev": 1, "gearbox": 1, "rotating": 1, "motor": .5, "fatigue": 1, "bearings": 1, "axle": 3},
    [Param("P", "kW", ["power", "transmits", "transmit", "transmitting", "delivers", "motor", "=P"], 0.0, optional=True, worse="high", desc="power"), Param("n", "rpm", ["speed", "rotational speed", "running", "rotates", "turning", "at", "=n"], 0.0, optional=True, worse="low", desc="speed"),
     Param("T", "N*m", ["torque", "transmitted torque", "torsional moment", "=T"], 0.0, optional=True, worse="high", desc="torque"), Param("M", "N*m", ["bending moment", "moment", "bending", "=M"], 0.0, optional=True, worse="high", desc="bending moment"),
     Param("F", "N", ["radial load", "transverse load", "gear load", "belt pull", "pulley load", "side load", "load", "force"], 0.0, optional=True, worse="high", desc="radial load midway between bearings"),
     Param("Ls", "mm", ["bearing span", "between bearings", "bearing spacing", "span", "shaft length", "bearings", "length", "apart"], 0.0, optional=True, worse="high", desc="distance between bearings"),
     FY, Param("fu", "MPa", ["ultimate strength", "tensile strength", "ultimate tensile strength", "=Sut", "=fu"], material="fu", worse="low", desc="tensile strength (or name a material)"), E_, RHO,
     Param("Kf", "", ["fatigue stress concentration", "stress concentration factor", "=Kf"], 1.7, spread=.1, worse="high", desc="fatigue stress concentration in bending (shoulder or keyway)"),
     Param("Kfs", "", ["torsional stress concentration", "=Kfs"], 1.5, spread=.1, worse="high", desc="stress concentration in torsion")],
    [Var("d", "mm", ["diameter", "shaft diameter", "=d"], .008, .300, .001, desc="diameter")],
    [Out("sf_fatigue", "", ["fatigue safety factor", "safety factor against fatigue", "fatigue factor of safety", *SF], ">="), Out("sf_yield", "", ["yield safety factor", "safety factor against yield", "factor of safety against yield"], ">="),
     Out("twist", "deg/m", ["twist", "angle of twist", "twist per metre"]), Out("stress", "MPa", ["stress", "von mises stress", "allowable stress"]), Out("mass", "kg", ["mass", "weight"]), Out("diameter", "mm", ["maximum diameter"])],
    [dict(out="sf_fatigue", op=">=", value=1.5, source="default fatigue safety factor (not stated by the client)", replaceable=True), dict(out="sf_yield", op=">=", value=1.5, source="default yield safety factor (not stated by the client)", replaceable=True)],
    "mass", lambda p, x: _shaft(p, x, False), lambda p, x: _shaft(p, x, True), ("DE-Goodman formula", "stress history over one turn, principal stresses, numerical section integration"), tol={"*": .005}, span=None,
    drawing=lambda p, x, r: dict(title="Shaft section", circles=[((0, 0), x["d"] * 500)], dims=[((-x["d"]*500, 0), (x["d"]*500, 0), "diameter")], notes=["Steady torque, rotating bending"], length=(p["Ls"] or 1.0) * 1e3),
    references=["Shigley, Mechanical Engineering Design, ch. 6-7"], formulas=["1/n = σ'a/Se + σ'm/Sut", "T = P/ω"], limitations=["Critical speed, bearings and keys are not designed."])


def _vessel(p, x, second):
    pr, ri = p["p"], p["D"] / 2
    t = x["t"] - p["ca"]                                                 # corroded wall carries the load
    if t <= 1e-6:
        return {k: float("nan") for k in ("sf_yield", "util_code", "hoop", "mass", "sf_burst", "wall")}
    ro = ri + t
    if second:
        n = 1200                                                         # finite differences on u'' + u'/r - u/r^2 = 0
        r = np.linspace(ri, ro, n + 1)
        h, nu, E = r[1] - r[0], .3, p["E"]
        C = E / (1 - nu * nu)
        lo, di, up = 1/h**2 - 1/(2*h*r), -2/h**2 - 1/r**2, 1/h**2 + 1/(2*h*r)
        rhs = np.zeros(n + 1)
        # ghost points carry the pressure boundary conditions sr(ri) = -p and sr(ro) = 0
        up0, di0 = lo[0] + up[0], di[0] + lo[0] * 2 * h * nu / r[0]
        rhs[0] = -lo[0] * 2 * h * pr / C * 1.0
        loN, diN = lo[-1] + up[-1], di[-1] - up[-1] * 2 * h * nu / r[-1]
        ab = np.zeros((3, n + 1))
        ab[0, 1:], ab[1], ab[2, :-1] = up[:-1], di, lo[1:]
        ab[0, 1], ab[1, 0], ab[1, -1], ab[2, -2] = up0, di0, diN, loN
        u = solve_banded((1, 1), ab, rhs)
        sr = -pr
        hoop = E * u[0] / r[0] + nu * sr
    else:
        hoop = pr * (ro**2 + ri**2) / (ro**2 - ri**2)
    ax = pr * ri**2 / (ro**2 - ri**2)
    vm = sqrt(((hoop - ax)**2 + (ax + pr)**2 + (hoop + pr)**2) / 2)
    S = min(p["fy"] / 1.5, p["fu"] / 3.5)
    code = pr * (ri / t + .6) / (S * p["Ej"])                            # t = pR/(SE - 0.6p)
    return dict(sf_yield=p["fy"] / vm, util_code=code, hoop=hoop, mass=pi * ((ri + x["t"])**2 - ri**2) * p["L"] * p["density"], sf_burst=2 / sqrt(3) * p["fy"] * (2 - p["fy"] / p["fu"]) * log(ro / ri) / pr, wall=x["t"])


pressure_vessel = DesignModel(
    "pressure_vessel", "Cylindrical pressure shell", "mechanical", {"pressure vessel": 5, "vessel": 3, "internal pressure": 3, "cylinder": 1.5, "accumulator": 2, "tank": 1, "boiler": 2, "bar": .7, "shell": 1, "burst": 1.5, "receiver": 2, "pressur": 1},
    [Param("p", "MPa", ["internal pressure", "design pressure", "working pressure", "operating pressure", "pressure", "gauge pressure", "pressurised to", "holds", "=p"], worse="high", desc="internal pressure"),
     Param("D", "mm", ["internal diameter", "inside diameter", "inner diameter", "bore", "diameter", "=D", "=Di", "ID"], worse="high", desc="internal diameter"), Param("L", "m", ["length", "shell length", "cylinder length", "long", "=L"], 1.0, optional=True, desc="length"),
     FY, Param("fu", "MPa", ["ultimate strength", "tensile strength", "=Sut", "=fu"], material="fu", worse="low", desc="tensile strength (or name a material)"), E_, RHO,
     Param("ca", "mm", ["corrosion allowance"], 0.0, optional=True, worse="high", desc="corrosion allowance"), Param("Ej", "", ["joint efficiency", "weld efficiency"], .85, worse="low", desc="weld joint efficiency (spot radiography)")],
    [Var("t", "mm", ["wall thickness", "thickness", "shell thickness", "wall", "thick"], .001, .150, .0005, desc="wall thickness")],
    [Out("sf_yield", "", SF, ">="), Out("util_code", "", ["utilisation", "code utilisation"]), Out("hoop", "MPa", ["hoop stress", "stress", "allowable stress", "circumferential stress"]), Out("mass", "kg", ["mass", "weight", "shell mass"]), Out("sf_burst", "", ["burst factor", "burst safety factor", "factor against burst"], ">="), Out("wall", "mm", ["maximum wall"])],
    [dict(out="util_code", op="<=", value=1.0, source="ASME VIII-1 UG-27 style check, S = min(Sy/1.5, Su/3.5)"), dict(out="sf_yield", op=">=", value=1.5, source="default safety factor on yield (not stated by the client)", replaceable=True)],
    "mass", lambda p, x: _vessel(p, x, False), lambda p, x: _vessel(p, x, True), ("Lamé thick-wall equations", "finite difference solution of radial equilibrium"), tol={"*": .005}, span=None,
    drawing=lambda p, x, r: dict(title="Shell cross-section", circles=[((0, 0), p["D"]*500 + x["t"]*1e3), ((0, 0), p["D"]*500)], dims=[((-p["D"]*500, 0), (p["D"]*500, 0), "bore"), ((p["D"]*500, 0), (p["D"]*500 + x["t"]*1e3, 0), "wall")], notes=[f"Length {p['L']*1e3:.0f} mm"], length=p["L"]*1e3),
    solid=lambda p, x: dict(ring=(p["D"]*1e3/2 + x["t"]*1e3, p["D"]*1e3/2), extrude=p["L"]*1e3, density=p["density"], mass_output="mass"),
    references=["ASME BPVC VIII-1 UG-27", "Lamé"], formulas=["t = pR/(SE - 0.6p)", "σh = p(ro² + ri²)/(ro² - ri²)"], limitations=["Shell only: heads, nozzles, supports, fatigue and external pressure are not designed. The allowable stress is an estimate, not the code table value."])


def _ins(p, x, second):
    r1, t = p["D"] / 2, x["t"]
    r2, k, h, Ti, Ta = r1 + t, p["k"], p["h"], p["Ti"], p["Ta"]
    if second:
        n = 800                                                          # conservative finite volumes in radius
        re = np.linspace(r1, r2, n + 1)
        rc = (re[1:] + re[:-1]) / 2
        g = np.empty(n + 1)
        g[1:-1] = k * 2 * pi * re[1:-1] / (rc[1:] - rc[:-1])
        g[0] = k * 2 * pi / log(rc[0] / r1)
        g[-1] = 1 / (log(r2 / rc[-1]) / (2 * pi * k) + 1 / (h * 2 * pi * r2))
        ab = np.zeros((3, n))
        ab[1], ab[0, 1:], ab[2, :-1] = g[:-1] + g[1:], -g[1:-1], -g[1:-1]
        b = np.zeros(n)
        b[0], b[-1] = g[0] * Ti, g[-1] * Ta
        T = solve_banded((1, 1), ab, b)
        q = g[0] * (Ti - T[0])
    else:
        q = (Ti - Ta) / (log(r2 / r1) / (2 * pi * k) + 1 / (h * 2 * pi * r2))
    return dict(heat_loss=abs(q), surface_temp=Ta + q / (h * 2 * pi * r2), volume=pi * (r2**2 - r1**2), thickness=t, saving=1 - abs(q) / (h * 2 * pi * r1 * abs(Ti - Ta)))


insulation = DesignModel(
    "insulation", "Pipe insulation", "mechanical", {"insulat": 5, "heat loss": 3, "lagging": 4, "thermal conductivity": 2, "surface temperature": 2, "steam": 1, "hot water": 1, "pipe": .5},
    [Param("D", "mm", ["outside diameter", "outer diameter", "pipe diameter", "diameter", "OD", "=D", "pipe"], worse="high", desc="pipe outside diameter"), Param("Ti", "°C", ["pipe temperature", "steam temperature", "fluid temperature", "hot side", "steam", "surface at", "pipe surface", "carries steam at", "water at", "fluid at", "carrying", "process temperature"], worse="high", desc="pipe temperature", positive=False),
     Param("Ta", "°C", ["ambient temperature", "air temperature", "ambient", "surrounding air", "surroundings", "room temperature", "room", "still air", "air"], 20, worse="low", desc="air temperature", positive=False),
     Param("k", "W/m/K", ["thermal conductivity", "conductivity", "=k", "mineral wool", "insulation"], .040, spread=.15, worse="high", desc="insulation conductivity (mineral wool)"), Param("h", "W/m2/K", ["heat transfer coefficient", "surface coefficient", "convection coefficient", "film coefficient", "=h"], 10, spread=.3, desc="outside surface coefficient")],
    [Var("t", "mm", ["insulation thickness", "thickness", "thick"], .005, .400, .005, desc="insulation thickness")],
    [Out("heat_loss", "W/m", ["heat loss", "heat loss per metre", "losses", "heat gain", "loss"]), Out("surface_temp", "°C", ["surface temperature", "outer surface temperature", "touch temperature", "outside surface", "cladding temperature", "surface"]), Out("volume", "m2", ["insulation volume"]), Out("saving", "", ["saving"], ">=")],
    [dict(out="surface_temp", op="<=", value=60, source="touch-safe surface, 60 °C (not stated by the client)", replaceable=True)],
    "volume", lambda p, x: _ins(p, x, False), lambda p, x: _ins(p, x, True), ("thermal resistances in series", "finite volume heat conduction"), tol={"*": .005},
    drawing=lambda p, x, r: dict(title="Insulated pipe section", circles=[((0, 0), p["D"]*500 + x["t"]*1e3), ((0, 0), p["D"]*500)], dims=[((-p["D"]*500, 0), (p["D"]*500, 0), "pipe OD"), ((p["D"]*500, 0), (p["D"]*500 + x["t"]*1e3, 0), "insulation")], notes=[], length=1000.0, no_solid=True),
    references=["Fourier conduction in cylinders"], formulas=["q = (Ti - Ta)/(ln(r2/r1)/(2πk) + 1/(h·2πr2))"], limitations=["Steady state, constant conductivity. Pipe wall and inside film resistances are ignored, which slightly overstates the loss."])

DN = [15, 20, 25, 32, 40, 50, 65, 80, 100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000, 1200]
DN_ID = [16.1, 21.7, 27.3, 36, 41.9, 53.1, 68.9, 80.9, 105.3, 130, 155.4, 206.5, 260.4, 309.7, 339.6, 390.4, 441.2, 492, 593.6, 695.2, 796.8, 898.4, 1000, 1200]


def _friction(Re, rr, second):
    if Re < 2300:
        return 64 / Re
    if second:                                                           # Churchill, explicit
        A = (2.457 * log(1 / ((7 / Re)**.9 + .27 * rr)))**16
        return 8 * ((8 / Re)**12 + 1 / (A + (37530 / Re)**16)**1.5)**(1 / 12)
    return 1 / brentq(lambda s: s + 2 * log10(rr / 3.7 + 2.51 * s / Re), 1, 50)**2


def _pipe(p, x, second):
    d = DN_ID[int(x["dn"])] / 1e3
    A = pi / 4 * d * d
    v = p["Q"] / A
    Re = p["rho"] * v * d / p["mu"]
    f = _friction(Re, p["eps"] / d, second)
    dyn = p["rho"] * v * v / 2
    dp = (f * p["L"] / d + p["K"]) * dyn
    head = dp / (p["rho"] * 9.81) + p["dz"]
    return dict(velocity=v, pressure_drop=dp, head=head, pump_power=p["rho"] * 9.81 * p["Q"] * max(head, 0) / p["eta"], reynolds=Re, friction=f, bore=d, head_loss=dp / (p["rho"] * 9.81))


pipe_flow = DesignModel(
    "pipe_flow", "Pipeline and pump duty", "mechanical", {"pipe": 2, "pipeline": 3, "pump": 2, "flow rate": 2, "flow": 1, "pressure drop": 3, "head loss": 3, "water": .5, "velocity": .7, r"l/s": 1, r"m3/h": 1, "suppl": .3},
    [Param("Q", "m3/s", ["flow rate", "flow", "discharge", "carries", "carry", "delivers", "deliver", "conveys", "convey", "pumped", "=Q", "supply", "of water"], worse="high", desc="flow rate"), Param("L", "m", ["length", "pipe length", "long", "over", "distance", "run", "away", "=L", "pipeline"], worse="high", desc="pipe length"),
     Param("rho", "kg/m3", ["density", "fluid density"], 998, material="rho_f", desc="fluid density (water)"), Param("mu", "Pa*s", ["viscosity", "dynamic viscosity"], 1.002e-3, material="mu_f", worse="high", desc="fluid viscosity (water at 20 °C)"),
     Param("eps", "mm", ["roughness", "pipe roughness", "absolute roughness"], .045, spread=.5, worse="high", desc="wall roughness (commercial steel)"), Param("K", "", ["minor loss coefficient", "minor losses", "fittings loss coefficient", "sum of minor loss"], 0.0, optional=True, worse="high", desc="total minor loss coefficient"),
     Param("dz", "m", ["static head", "elevation", "static lift", "lift", "elevation difference", "uphill", "higher", "above the source", "rise", "rising", "climbs", "vertical lift"], 0.0, optional=True, worse="high", positive=False, desc="static lift"), Param("eta", "", ["pump efficiency", "efficiency"], .70, spread=.05, worse="low", desc="pump efficiency")],
    [Var("dn", "", [], choices=[f"DN {d}" for d in DN], desc="nominal pipe size", label_re=r"\bDN\s?\d{2,4}\b")],
    [Out("velocity", "m/s", ["velocity", "flow velocity", "fluid velocity", "speed"]), Out("pressure_drop", "kPa", ["pressure drop", "pressure loss", "friction loss", "drop"]), Out("head_loss", "m", ["head loss", "friction head", "loss of head"]), Out("head", "m", ["total head", "pump head"]), Out("pump_power", "kW", ["pump power", "power", "shaft power"]), Out("bore", "mm", ["bore"])],
    [dict(out="velocity", op="<=", value=3.0, source="usual limit against erosion and water hammer (not stated by the client)", replaceable=True)],
    "bore", lambda p, x: _pipe(p, x, False), lambda p, x: _pipe(p, x, True), ("Darcy-Weisbach with Colebrook-White", "Darcy-Weisbach with Churchill's explicit friction factor"), tol={"friction": .04, "pressure_drop": .04, "head": .04, "head_loss": .04, "pump_power": .04, "*": .005},
    drawing=lambda p, x, r: dict(title="Pipe bore", circles=[((0, 0), r["bore"]*500)], dims=[((-r["bore"]*500, 0), (r["bore"]*500, 0), "bore")], notes=[f"DN {DN[int(x['dn'])]}, schedule 40 style bore", f"Length {p['L']:.0f} m"], length=1000.0, no_solid=True),
    references=["Colebrook-White", "Churchill (1977)"], formulas=["Δp = (f·L/D + ΣK)·ρv²/2", "P = ρgQH/η"], limitations=["Steady flow. Water hammer, NPSH and pipe wall strength are not checked."])
