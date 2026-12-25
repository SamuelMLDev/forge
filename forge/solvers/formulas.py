"""Equation engine for 'find X' problems that no design model covers.

It starts from the requested result, works back to every quantity that result needs, and solves chains of
library equations in any direction. Answers are recomputed with 50-digit arithmetic, and any other equation that
links the solved quantities is used as a cross-check.
"""
from __future__ import annotations
import json, random, re
from functools import lru_cache
from pathlib import Path
import mpmath as mp
import sympy as sp
from forge.core.types import DesignModel, Param
from forge.core.units import dim, fmt, to_si, ureg, unit_info

# concept: (unit, aliases)
C = {
 "force": ("N", ["force", "load", "applied force", "tensile load", "tensile force", "axial load", "pull", "thrust", "=F", "=P"]),
 "area": ("m2", ["cross-sectional area", "cross section area", "area", "=A"]), "stress": ("MPa", ["stress", "tensile stress", "axial stress", "normal stress", "=σ"]),
 "strain": ("", ["strain"]), "E": ("GPa", ["elastic modulus", "young's modulus", "modulus of elasticity", "=E"]), "length": ("m", ["length", "long", "=L"]),
 "elongation": ("mm", ["elongation", "extension", "stretch", "elongates", "change in length"]), "diameter": ("mm", ["diameter", "bore", "=d", "=D"]), "yield_strength": ("MPa", ["yield strength", "yield stress", "=fy"]),
 "safety_factor": ("", ["safety factor", "factor of safety"]), "alpha": ("1/K", ["coefficient of thermal expansion", "thermal expansion coefficient", "expansion coefficient"]), "delta_T": ("K", ["temperature rise", "temperature change", "temperature difference", "heated by", "cooled by", "rise in temperature"]),
 "thermal_stress": ("MPa", ["thermal stress"]),
 "torque": ("N*m", ["torque", "twisting moment", "=T"]), "polar_J": ("m4", ["polar moment"]), "shear_stress": ("MPa", ["shear stress", "torsional stress", "maximum shear stress"]), "omega": ("rad/s", ["angular velocity", "angular speed"]), "speed": ("rpm", ["rotational speed", "speed", "rotates", "running", "=n", "at"]), "power": ("kW", ["power", "transmits", "delivers", "output power", "=P"]),
 "spring_k": ("N/m", ["spring constant", "spring rate", "stiffness", "spring stiffness", "=k"]), "wire_d": ("mm", ["wire diameter"]), "coil_D": ("mm", ["coil diameter", "mean coil diameter"]), "coils": ("", ["active coils", "coils", "turns"]), "G": ("GPa", ["shear modulus", "modulus of rigidity", "=G"]), "spring_defl": ("mm", ["spring deflection", "compression", "deflection", "compressed by"]), "energy_spring": ("J", ["stored energy", "energy stored", "strain energy"]),
 "mass": ("kg", ["mass", "weighing", "weighs", "=m"]), "natural_freq": ("Hz", ["natural frequency", "frequency of vibration", "resonant frequency"]), "acceleration": ("m/s2", ["acceleration", "accelerates"]), "velocity": ("m/s", ["velocity", "flow velocity", "fluid velocity", "=v", "speed", "moving"]), "kinetic_energy": ("J", ["kinetic energy"]), "time": ("s", ["time", "duration", "for", "after", "in"]), "height": ("m", ["height", "raised", "raises", "lifts", "lifted", "elevation", "through"]), "potential_energy": ("J", ["potential energy", "work done"]), "lift_power": ("kW", ["lifting power", "hoist power", "power required to lift"]),
 "flow_rate": ("m3/s", ["flow rate", "volumetric flow", "discharge", "=Q", "flow", "delivers"]), "density": ("kg/m3", ["density", "fluid density", "=ρ"]), "viscosity": ("Pa*s", ["viscosity", "dynamic viscosity", "=μ"]), "reynolds": ("", ["reynolds number", "reynolds"]), "dyn_pressure": ("kPa", ["dynamic pressure"]), "depth": ("m", ["depth", "submerged", "below the surface", "deep"]), "hydro_pressure": ("kPa", ["hydrostatic pressure", "water pressure", "pressure at the bottom", "gauge pressure"]), "drag_cd": ("", ["drag coefficient"]), "drag": ("N", ["drag force", "drag"]), "frontal_area": ("m2", ["frontal area", "projected area"]),
 "pressure": ("MPa", ["internal pressure", "pressure", "=p"]), "thickness": ("mm", ["wall thickness", "thickness", "thick"]), "hoop_stress": ("MPa", ["hoop stress", "circumferential stress"]),
 "voltage": ("V", ["voltage", "potential difference", "supply", "source", "=V", "battery"]), "current": ("A", ["current", "=I", "draws", "carries"]), "resistance": ("ohm", ["resistance", "resistor", "=R"]), "elec_power": ("W", ["power dissipated", "electrical power", "power dissipation", "dissipated power", "heat dissipated", "power"]), "capacitance": ("F", ["capacitance", "capacitor", "=C"]), "inductance": ("H", ["inductance", "inductor", "=L"]), "cutoff": ("Hz", ["cutoff frequency", "cut-off frequency", "corner frequency"]), "resonance": ("Hz", ["resonant frequency", "resonance frequency"]), "time_constant": ("s", ["time constant"]), "charge": ("C", ["charge"]), "cap_energy": ("J", ["energy stored in the capacitor", "capacitor energy", "energy stored", "stored energy"]), "energy": ("J", ["energy consumed", "energy", "heat energy", "heat required", "heat"]), "resistivity": ("ohm*m", ["resistivity"]),
 "heat_rate": ("W", ["heat loss", "heat transfer rate", "heat flow", "rate of heat transfer", "heat flux through"]), "k": ("W/m/K", ["thermal conductivity", "conductivity"]), "wall_area": ("m2", ["wall area", "surface area", "area"]), "h": ("W/m2/K", ["heat transfer coefficient", "convection coefficient", "surface coefficient"]), "conv_rate": ("W", ["convective heat transfer", "heat loss", "heat transfer rate"]), "cp": ("J/kg/K", ["specific heat", "specific heat capacity"]),
 "width": ("mm", ["width", "wide", "breadth", "=b"]), "sec_height": ("mm", ["section height", "section depth", "depth", "deep", "high", "=h"]), "I": ("m4", ["second moment of area", "moment of inertia", "=I"]), "span": ("m", ["span", "beam length", "length", "long", "=L"]), "point_load": ("N", ["point load", "tip load", "end load", "central load", "concentrated load", "load", "force"]), "udl": ("N/m", ["uniformly distributed load", "distributed load", "uniform load", "udl", "load"]), "max_moment": ("N*m", ["bending moment", "maximum moment", "maximum bending moment"]), "bending_stress": ("MPa", ["bending stress", "maximum bending stress"]), "beam_defl": ("mm", ["deflection", "tip deflection", "maximum deflection"]), "euler_load": ("kN", ["buckling load", "critical load", "euler load", "critical buckling load"]),
 "gear_ratio": ("", ["gear ratio", "reduction ratio", "ratio"]), "speed_out": ("rpm", ["output speed"]), "torque_out": ("N*m", ["output torque"]), "efficiency": ("", ["efficiency"]), "input_power": ("kW", ["input power", "electrical input", "power input"]), "head": ("m", ["head", "pump head", "total head", "lift"]), "pump_power": ("kW", ["pump power", "hydraulic power", "power required", "shaft power", "power"]),
}
g = "981/100"
# (name, equation, context the text must contain)
F = [
 ("axial stress", "stress = force/area", r"rod|bar|cable|wire|tie|tens|axial|column|specimen|stress"), ("Hooke's law", "strain = stress/E", None), ("elongation", "elongation = strain*length", None), ("round area", "area = pi*diameter**2/4", r"round|circular|diameter|rod|wire|bore|pipe|shaft"),
 ("safety factor on yield", "safety_factor = yield_strength/stress", r"yield"), ("free thermal expansion", "elongation = alpha*length*delta_T", r"expan|heated|cooled|temperature"), ("restrained thermal stress", "thermal_stress = E*alpha*delta_T", r"restrain|fixed|constrain|prevented|rigid"),
 ("polar moment, solid round", "polar_J = pi*diameter**4/32", r"shaft|torsion|torque|twist"), ("torsion", "shear_stress = torque*diameter/(2*polar_J)", r"shaft|torsion|torque|twist"), ("shaft power", "power = torque*omega", r"shaft|motor|gear|torque|engine"), ("speed conversion", "omega = speed", None),
 ("spring force", "force = spring_k*spring_defl", r"spring"), ("helical spring rate", "spring_k = G*wire_d**4/(8*coil_D**3*coils)", r"spring|coil"), ("spring energy", "energy_spring = spring_k*spring_defl**2/2", r"spring"), ("natural frequency", "natural_freq = sqrt(spring_k/mass)/(2*pi)", r"vibrat|frequency|natural|reson"),
 ("Newton's second law", "force = mass*acceleration", r"accelerat"), ("constant acceleration", "velocity = acceleration*time", r"from rest|accelerat"), ("kinetic energy", "kinetic_energy = mass*velocity**2/2", r"kinetic|moving|speed|velocity"), ("potential energy", f"potential_energy = mass*{g}*height", r"lift|rais|height|hoist|potential"), ("lifting power", "lift_power = potential_energy/time", r"lift|rais|hoist"),
 ("continuity", "flow_rate = area*velocity", r"flow|pipe|duct|nozzle"), ("Reynolds number", "reynolds = density*velocity*diameter/viscosity", r"reynolds|flow"), ("dynamic pressure", "dyn_pressure = density*velocity**2/2", r"dynamic pressure|drag|wind"), ("drag", "drag = drag_cd*frontal_area*dyn_pressure", r"drag|wind"), ("hydrostatic pressure", f"hydro_pressure = density*{g}*depth", r"hydrostatic|submerged|depth|water|tank|bottom"),
 ("thin cylinder", "hoop_stress = pressure*diameter/(2*thickness)", r"cylinder|vessel|pipe|hoop|pressur"),
 ("Ohm's law", "voltage = current*resistance", r"resist|circuit|ohm|heater"), ("electrical power", "elec_power = voltage*current", r"resist|circuit|volt|ohm|heater|electric"), ("energy use", "energy = elec_power*time", r"energy|heat"), ("wire resistance", "resistance = resistivity*length/area", r"resistivity"), ("RC cutoff", "cutoff = 1/(2*pi*resistance*capacitance)", r"filter|cut-?off|corner"), ("RC time constant", "time_constant = resistance*capacitance", r"time constant|RC|charg"), ("LC resonance", "resonance = 1/(2*pi*sqrt(inductance*capacitance))", r"reson|LC|tank circuit"), ("capacitor charge", "charge = capacitance*voltage", r"charge"), ("capacitor energy", "cap_energy = capacitance*voltage**2/2", r"capacitor"),
 ("plane wall conduction", "heat_rate = k*wall_area*delta_T/thickness", r"wall|slab|conduct|insulat|plate|window"), ("convection", "conv_rate = h*wall_area*delta_T", r"convect|heat transfer coefficient|surface coefficient"), ("sensible heat", "energy = mass*cp*delta_T", r"specific heat"),
 ("rectangular second moment", "I = width*sec_height**3/12", r"rectang|wide|width"), ("cantilever tip moment", "max_moment = point_load*span", r"cantilever"), ("midspan point load moment", "max_moment = point_load*span/4", r"simply[- ]supported(?=[\s\S]*(?:central|point|mid))|(?:central|point|mid)(?=[\s\S]*simply[- ]supported)"), ("uniform load moment", "max_moment = udl*span**2/8", r"simply[- ]supported"),
 ("bending stress", "bending_stress = max_moment*sec_height/(2*I)", r"bend|beam|cantilever"), ("cantilever tip deflection", "beam_defl = point_load*span**3/(3*E*I)", r"cantilever"), ("midspan point load deflection", "beam_defl = point_load*span**3/(48*E*I)", r"simply[- ]supported(?=[\s\S]*(?:central|point|mid))|(?:central|point|mid)(?=[\s\S]*simply[- ]supported)"), ("uniform load deflection", "beam_defl = 5*udl*span**4/(384*E*I)", r"simply[- ]supported"), ("Euler buckling, pinned ends", "euler_load = pi**2*E*I/length**2", r"buckl|euler|critical load"),
 ("gear speed", "speed_out = speed/gear_ratio", r"gear|reduc"), ("gear torque", "torque_out = torque*gear_ratio*efficiency", r"gear|reduc"), ("efficiency", "power = input_power*efficiency", r"efficien"), ("pump power", f"pump_power = density*{g}*flow_rate*head/efficiency", r"pump"),
]
G_UNITS = {g: "m/s2"}


@lru_cache(maxsize=None)
def _dims(unit):
    f, o, _ = unit_info(unit)
    from forge.core import units as U
    d = dim(unit)
    if d == "1":
        return {}
    import ast
    return {k: float(v) for k, v in ast.literal_eval(d).items()} if d.startswith("{") else {d: 1.0}


def dimension_error(eq: str, units: dict[str, str], tries=2) -> str | None:
    """Physical consistency without a symbolic unit parser: change the size of the base units at random; a sound equation still balances."""
    lhs, rhs = [sp.sympify(s, locals={k: sp.Symbol(k, positive=True) for k in units}) for s in eq.split("=")]
    syms = sorted((lhs - rhs).free_symbols, key=str)
    rng = random.Random(7)
    grav = sp.Rational(981, 100)
    for _ in range(tries):
        base = {b: rng.uniform(1.5, 4) for b in ("[length]", "[mass]", "[time]", "[current]", "[temperature]", "[substance]", "[luminosity]")}
        val = {s: rng.uniform(.5, 2) for s in syms}
        tgt = str(lhs)
        if tgt not in units:
            return "left side must be a single named quantity"
        rf = lambda v, e: float(e.subs(v))
        r1 = rf(val, rhs)
        sc = lambda u: __import__("math").prod(base[k]**p for k, p in _dims(u).items())
        gs = sc("m/s2")
        r2 = rf({s: v * sc(units[str(s)]) for s, v in val.items()}, rhs.subs(grav, grav * sp.Float(gs)) if rhs.has(grav) else (rhs * sp.Float(gs) if _has_g(rhs) else rhs))
        want = r1 * sc(units[tgt])
        if abs(r2 - want) > 1e-6 * abs(want):
            return f"units do not balance in: {eq}"
    return None


def _has_g(e):
    c = sp.Poly(e).LC() if False else e.as_coeff_Mul()[0]
    return c.is_Rational and (c / sp.Rational(981, 100)).q == 1 and c.p % 981 == 0


def concept_model() -> DesignModel:
    ps = [Param(k, u, a, positive=False) for k, (u, a) in C.items()]
    return DesignModel("formulas", "Equation chain", "general", {}, ps, [], [], [], "", None, None, ("", ""))


ASK = re.compile(r"\b(find|determine|calculate|compute|what\b(?! if)|estimate|how (?:much|long|fast|many|far|large)|evaluate|work out|derive|obtain)\b", re.I)


def targets(docs) -> list[tuple[str, str]]:
    from forge.knowledge.understand import alias_hits, quantities, sentences
    out = []
    for _, t in docs:
        for s in sentences(t):
            m = ASK.search(s)
            if not m:
                continue
            tail_at = m.end()
            stop = re.search(r"\b(?:if|when|given|for|of a|of an|in a|in an|using|with)\b", s[tail_at:])
            end = tail_at + stop.start() if stop else len(s)
            hits = [(a, b, k) for k, (u, al) in C.items() for a, b, _ in alias_hits(s, al) if tail_at <= a < end]
            hits = [h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits)]
            qs = quantities(s)
            hits = [h for h in hits if not any(q.start - h[1] in range(0, 6) and q.dim == dim(C[h[2]][0]) for q in qs)]
            groups = {}
            for a, b, k in hits:
                groups.setdefault((a, b), []).append(k)
            out += [(tuple(ks), s) for _, ks in sorted(groups.items())]
    return out


def solve_chain(known: dict[str, float], text: str, want: tuple[str, ...], extra=()):
    """Forward closure over the equation library, then keep only the steps the target rests on."""
    eqs = [(n, e, 0) for n, e, ctx in F if ctx is None or re.search(ctx, text, re.I)] + [(n, e, 1) for n, e in extra]
    parsed = []
    for n, e, lib in eqs:
        l, r = e.split("=")
        loc = {k: sp.Symbol(k, positive=True) for k in C}
        parsed.append((n, e, sp.sympify(l, locals=loc) - sp.sympify(r, locals=loc)))
    val = {k: sp.Rational(repr(v)) for k, v in known.items()}
    steps, made = [], {}
    for _ in range(12):
        new = False
        for n, e, ex in parsed:
            un = [s for s in ex.free_symbols if str(s) not in val]
            if len(un) != 1:
                continue
            sol = [s for s in sp.solve(ex, un[0]) if s.is_real is not False]
            if len(sol) != 1:
                continue
            sub = {s: val[str(s)] for s in sol[0].free_symbols}
            v = sp.N(sol[0].subs(sub), 50)
            if not v.is_real:
                continue
            k = str(un[0])
            val[k], made[k] = v, len(steps)
            steps.append(dict(quantity=k, equation=e, name=n, expr=str(sol[0]), inputs=sorted(str(s) for s in sol[0].free_symbols), value=float(v)))
            new = True
        if not new:
            break
    tgt = next((k for k in want if k in made), None)
    if tgt is None:
        need = []
        for n, e, ex in parsed:                                        # what would have to be known for the target to follow
            names = {str(s) for s in ex.free_symbols}
            if names & set(want):
                need.append((n, sorted(names - set(val) - set(want))))
        return None, need
    keep, todo = [], [tgt]
    while todo:
        k = todo.pop()
        if k in made and steps[made[k]] not in keep:
            keep.append(steps[made[k]])
            todo += steps[made[k]]["inputs"]
    keep.sort(key=lambda s: made[s["quantity"]])
    # independent route: another equation that also contains the target and only known quantities
    checks = []
    used = {s["equation"] for s in keep}
    for n, e, ex in parsed:
        names = {str(s) for s in ex.free_symbols}
        if e in used or tgt not in names or not names <= set(val):
            continue
        l, r = e.split("=")
        loc = {k: sp.Symbol(k, positive=True) for k in C}
        a, b = [float(sp.N(sp.sympify(q, locals=loc).subs({sp.Symbol(k, positive=True): v for k, v in val.items()}), 30)) for q in (l, r)]
        checks.append(dict(name=n, equation=e, left=a, right=b, agree=abs(a - b) <= 1e-6 * max(abs(a), abs(b), 1e-300)))
    return dict(target=tgt, unit=C[tgt][0], value=float(val[tgt]), steps=keep, checks=checks), None


def compound(result) -> str:
    """Collapses a chain to one closed-form equation in the given quantities, for reuse as a library method."""
    loc = {k: sp.Symbol(k, positive=True) for k in C}
    e = {}
    for s in result["steps"]:
        e[s["quantity"]] = sp.sympify(s["expr"], locals=loc).subs({loc[k]: v for k, v in e.items()})
    return f"{result['target']} = {sp.simplify(e[result['target']])}"
