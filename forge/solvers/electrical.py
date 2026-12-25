from __future__ import annotations
import cmath
from math import acos, pi, sin, sqrt
import numpy as np
from forge.core.types import DesignModel, Out, Param, Var

CSA = [1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240, 300]
R20 = [12.1, 7.41, 4.61, 3.08, 1.83, 1.15, .727, .524, .387, .268, .193, .153, .124, .0991, .0754, .0601]      # ohm/km, IEC 60228 class 2
AMP3 = [17.5, 24, 32, 41, 57, 76, 96, 119, 144, 184, 223, 259, 299, 341, 403, 464]                                  # A, PVC, method C, 3 loaded conductors
AMP2 = [19.5, 27, 36, 46, 63, 85, 112, 138, 168, 213, 258, 299, 344, 392, 461, 530]                                # A, PVC, method C, 2 loaded conductors


def newton_power_flow(Y, S, V0, tol=1e-12):
    """General power flow (all load buses, bus 0 is the source). Y in siemens, S injected in VA, voltages phase to neutral."""
    n = len(S)
    V = np.full(n, V0, complex)
    for it in range(60):
        I = Y @ V
        mis = V * np.conj(I) - S
        if abs(mis[1:]).max() < tol * max(abs(S).max(), 1):
            return V, it
        dVa = np.diag(V) @ np.conj(np.diag(I) - Y @ np.diag(V)) * 1j
        dVm = np.diag(V) @ np.conj(Y @ np.diag(V / abs(V))) + np.conj(np.diag(I)) @ np.diag(V / abs(V))
        J = np.block([[dVa[1:, 1:].real, dVm[1:, 1:].real], [dVa[1:, 1:].imag, dVm[1:, 1:].imag]])
        dx = np.linalg.solve(J, -np.r_[mis[1:].real, mis[1:].imag])
        V[1:] = (abs(V[1:]) + dx[n-1:]) * np.exp(1j * (np.angle(V[1:]) + dx[:n-1]))
    raise ArithmeticError("power flow did not converge")


def _cable(p, x, second):
    i, sys = int(x["size"]), p["system"]
    par = max(round(p["runs"]), 1)
    R = R20[i] / 1e3 * (1 + .00393 * (p["Tc"] - 293.15)) * p["L"] / par
    X = (0 if sys == "dc" else p["x"]) * p["L"] / par
    ph = 3 if sys == "three-phase" else 1
    V1 = p["V"] / sqrt(3) if ph == 3 else p["V"]
    if ph == 1: R, X = 2 * R, 2 * X                                      # go and return
    pf = 1.0 if sys == "dc" else p["pf"]
    P = p["P"] if p["P"] > 0 else p["I"] * V1 * pf * ph
    S = complex(P / ph, P / ph * sin(acos(pf)) / pf)
    Z = complex(R, X)
    bad = dict(current=1e9, voltage_drop=9.0, util_ampacity=99.0, loss=1e12, csa=CSA[i] * 1e-6, drop_volts=p["V"], loss_fraction=9.0)
    if second:
        try:
            y = 1 / Z
            V, _ = newton_power_flow(np.array([[y, -y], [-y, y]]), np.array([0, -S]), V1)
        except (ArithmeticError, np.linalg.LinAlgError):
            return bad
        V2 = V[1]
        I = abs((V[0] - V2) * y)
    else:                                                               # exact two-bus solution: quadratic in |V2|^2
        a = S.real * Z.real + S.imag * Z.imag
        disc = (V1 * V1 / 2 - a)**2 - abs(S)**2 * abs(Z)**2
        if disc < 0:
            return bad
        m2 = V1 * V1 / 2 - a + sqrt(disc)
        V2 = sqrt(m2)
        I = abs(S) / V2
    amp = (AMP3 if ph == 3 else AMP2)[i] * p["derate"] * par
    loss = ph * I * I * R
    return dict(current=I, voltage_drop=1 - abs(V2) / V1, util_ampacity=I / amp, loss=loss, csa=CSA[i] * 1e-6, drop_volts=(V1 - abs(V2)) * (sqrt(3) if ph == 3 else 1), loss_fraction=loss / P)


cable = DesignModel(
    "cable", "Power cable", "electrical", {"cable": 4, "voltage drop": 4, "three[- ]phase": 2, "single[- ]phase": 2, "feeder": 2, "conductor": 2, "circuit": .5, "power factor": 1.5, "kW": .5, "400 ?V": 1, "230 ?V": 1, "wiring": 2, r"\bDC\b": .7, "ampacity": 2},
    [Param("P", "kW", ["power", "load", "motor load", "demand", "rated power", "supplies", "supply", "feeds", "feed", "motor", "heater", "charger", "=P"], 0.0, optional=True, worse="high", desc="load power"), Param("I", "A", ["current", "load current", "full load current", "design current", "draws", "draw", "=I", "load"], 0.0, optional=True, worse="high", desc="load current"),
     Param("V", "V", ["voltage", "supply voltage", "line voltage", "supply", "system", "three-phase", "single-phase", "=V", "phase", "at", "DC", "nominal voltage"], worse="low", desc="supply voltage (between phases for three-phase)"), Param("L", "m", ["length", "cable length", "cable run", "route length", "run", "long", "away", "distance", "over", "=L", "route", "from the panel", "from the switchboard"], worse="high", desc="route length"),
     Param("pf", "", ["power factor", "pf", "cos phi"], .85, spread=.05, worse="low", desc="power factor"), Param("Tc", "°C", ["conductor temperature"], 70, desc="conductor temperature (PVC limit)", positive=False), Param("x", "ohm/km", ["cable reactance", "reactance"], .08, desc="cable reactance"),
     Param("derate", "", ["derating factor", "grouping factor", "correction factor", "derating"], 1.0, optional=True, worse="low", desc="ampacity correction factor"), Param("runs", "", ["parallel runs", "cables in parallel", "parallel cables"], 1.0, optional=True, count=True, desc="cables in parallel"),
     Param("system", "", [], "three-phase", enum={"three-phase": r"three[- ]phase|3[- ]phase|3ph", "single-phase": r"single[- ]phase|1[- ]phase", "dc": r"\bDC\b|direct current|photovoltaic|battery"}, desc="supply type")],
    [Var("size", "", [], choices=[f"{c:g} mm2" for c in CSA], desc="copper conductor size", label_re=r"\b\d+(?:\.\d)?\s?mm(?:2|²)")],
    [Out("voltage_drop", "", ["voltage drop", "volt drop", "drop", "voltage loss"]), Out("drop_volts", "V", ["voltage drop", "volt drop"]), Out("util_ampacity", "", ["current utilisation", "ampacity utilisation"]), Out("loss", "W", ["cable losses", "power loss", "losses"]), Out("loss_fraction", "", ["power loss", "losses", "cable losses"]), Out("csa", "mm2", ["conductor area"])],
    [dict(out="util_ampacity", op="<=", value=1.0, source="IEC 60364-5-52 current rating, copper, PVC, method C, 30 °C air"), dict(out="voltage_drop", op="<=", value=.05, source="IEC 60364-5-52 annex G guidance, 5 % for power circuits (not stated by the client)", replaceable=True)],
    "csa", lambda p, x: _cable(p, x, False), lambda p, x: _cable(p, x, True), ("closed-form two-bus solution", "Newton-Raphson power flow"), tol={"*": .002},
    drawing=lambda p, x, r: dict(title="Conductor (one core)", circles=[((0, 0), sqrt(CSA[int(x["size"])] / pi))], dims=[((-sqrt(CSA[int(x["size"])]/pi), 0), (sqrt(CSA[int(x["size"])]/pi), 0), "equivalent diameter")], notes=[f"{CSA[int(x['size'])]:g} mm2 copper, route {p['L']:.0f} m"], length=1000.0, no_solid=True),
    references=["IEC 60228", "IEC 60364-5-52"], formulas=["|V2|² = V1²/2 - (PR + QX) + √((V1²/2 - PR - QX)² - |S|²|Z|²)"], limitations=["Short-circuit withstand, earth-fault loop, motor starting and protection settings are not checked. Confirm current ratings against the edition of the standard in force."])


def solve_circuit(elements):
    """Netlist analysis. elements: (name, n1, n2, value) with R, L, C, V, I first letters; node '0' is ground.
    DC, or AC when a value 'freq' is supplied. Two formulations: modified nodal analysis and sparse tableau."""
    freq = next((e[3] for e in elements if e[0].lower() == "freq"), 0.0)
    el = [e for e in elements if e[0].lower() != "freq"]
    nodes = sorted({str(n) for e in el for n in e[1:3]} - {"0"})
    ix = {n: i for i, n in enumerate(nodes)}
    w, n = 2 * pi * freq, len(nodes)
    adm = {}
    for name, a, b, v in el:
        k = name[0].upper()
        if k == "R": adm[name] = 1 / v
        elif k == "C": adm[name] = 1j * w * v
        elif k == "L": adm[name] = 1 / (1j * w * v) if w else 1e9
    vs = [e for e in el if e[0][0].upper() == "V"]
    A = np.zeros((n + len(vs), n + len(vs)), complex)
    z = np.zeros(n + len(vs), complex)
    for name, a, b, v in el:
        i, j = ix.get(str(a)), ix.get(str(b))
        if name in adm:
            for r, s in ((i, 1), (j, -1)):
                for c, t in ((i, 1), (j, -1)):
                    if r is not None and c is not None: A[r, c] += s * t * adm[name]
        elif name[0].upper() == "I":
            if i is not None: z[i] -= v
            if j is not None: z[j] += v
    for q, (_, a, b, v) in enumerate(vs):
        for nd, s in ((a, 1), (b, -1)):
            if str(nd) in ix: A[ix[str(nd)], n+q] += s; A[n+q, ix[str(nd)]] += s
        z[n+q] = v
    x = np.linalg.solve(A, z)
    # tableau: unknown node voltages, branch voltages and branch currents
    m = len(el)
    T, rhs = np.zeros((n + 2 * m, n + 2 * m), complex), np.zeros(n + 2 * m, complex)
    for q, (name, a, b, v) in enumerate(el):
        for nd, s in ((a, 1), (b, -1)):
            if str(nd) in ix:
                T[ix[str(nd)], n + m + q] = s                            # KCL
                T[n + q, ix[str(nd)]] = -s                               # KVL
        T[n + q, n + q] = 1
        r = n + m + q
        k = name[0].upper()
        if k == "V": T[r, n + q], rhs[r] = 1, v
        elif k == "I": T[r, n + m + q], rhs[r] = 1, v
        else: T[r, n + q], T[r, n + m + q] = adm[name], -1
    y = np.linalg.solve(T, rhs)
    volts = {nd: complex(x[i]) for nd, i in ix.items()}
    cur = {e[0]: complex(y[n + m + q]) for q, e in enumerate(el)}
    err = max(abs(x[:n] - y[:n]), default=0.0) / max(abs(x[:n]).max(), 1e-30)
    power = sum((complex(y[n + q]) * complex(y[n + m + q]).conjugate()) for q in range(m))
    return dict(voltages=volts, currents=cur, disagreement=float(err), power_balance=float(abs(power)), freq=freq)
