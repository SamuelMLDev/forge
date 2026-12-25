"""Seeded brief generator. Wording comes from phrase pools and numbers from ranges, so every seed is a new task with known inputs.
It checks consistency at volume. It shares its author with FORGE, so blind_*.py and outside benchmarks are stronger evidence of generality."""
import random

STEEL = [("S235", 235e6), ("S275", 275e6), ("S355", 355e6)]


def _pick(r, *a): return r.choice(a)


def beam(r):
    L, w, g = r.choice([4, 4.5, 5, 6, 7, 8]), r.randint(4, 18), r.randint(2, 8)
    m, fy = r.choice(STEEL); k = r.choice([250, 300, 360])
    t = f"{_pick(r,'Design','Select','Size')} a simply supported steel beam {_pick(r,f'with a span of {L} m',f'spanning {L} m',f'over a {L} m clear span')} in {m}. {_pick(r,f'It carries a dead load of {g} kN/m and an imposed load of {w} kN/m',f'Permanent load {g} kN/m, variable load {w} kN/m')}. The compression flange is {_pick(r,'fully restrained','continuously restrained')}. Deflection {_pick(r,f'shall not exceed L/{k}',f'must be less than span/{k}',f'is limited to L/{k}')}."
    return "beam", t, dict(L=L, dead=g * 1e3, live=w * 1e3, fy=fy, restraint="restrained"), [("deflection", "<=", L / k)]


def column(r):
    N, L = r.randrange(200, 2000, 50), r.choice([3, 3.5, 4, 5, 6]); m, fy = r.choice(STEEL)
    return "column", f"{_pick(r,'Design','Select')} a steel column {_pick(r,f'{L} m high',f'with a height of {L} m')} in {m}, {_pick(r,'pinned at both ends','pin-ended')}. The {_pick(r,'design axial load','factored axial force','axial compression')} is {N} kN.", dict(L=L, N=N * 1e3, fy=fy, ends="pinned-pinned"), []


def bracket(r):
    F, L, sf, d = r.randrange(200, 5000, 100), r.randrange(100, 500, 10), r.choice([1.5, 2, 2.5, 3]), r.choice([1, 2, 3])
    m, fy = r.choice([("6061-T6 aluminium", 276e6), ("S275 steel", 275e6), ("304 stainless steel", 215e6)])
    return "bracket", f"Design a cantilever plate bracket in {m}. It {_pick(r,'projects','extends')} {L} mm from the wall with a {_pick(r,'tip load','vertical load','load')} of {F} N. {_pick(r,f'The safety factor must be at least {sf}',f'Provide a factor of safety of at least {sf}')}. The {_pick(r,'tip deflection','deflection')} must not exceed {d} mm.", dict(F=F, L=L / 1e3, fy=fy), [("sf", ">=", sf), ("deflection", "<=", d / 1e3)]


def shaft(r):
    P, n, M, sf = r.randrange(3, 60), r.randrange(300, 3000, 50), r.randrange(20, 400, 10), r.choice([1.5, 2, 2.5])
    return "shaft", f"Size a rotating shaft {_pick(r,'transmitting','to transmit')} {P} kW at {n} rpm with a bending moment of {M} N·m. Material: AISI {_pick(r,1045,4140)} steel. Fatigue safety factor at least {sf}.", dict(P=P * 1e3, n=n * 3.14159265358979 / 30, M=M), [("sf_fatigue", ">=", sf)]


def pressure_vessel(r):
    p, D, sf = r.randrange(5, 60), r.randrange(300, 2000, 50), r.choice([2, 2.5, 3]); m, fy = r.choice([("A36", 250e6), ("S355", 355e6), ("304 stainless steel", 215e6)])
    return "pressure_vessel", f"Design a cylindrical pressure vessel shell in {m} with an {_pick(r,'internal diameter','inside diameter')} of {D} mm for {_pick(r,'an internal pressure','a design pressure','a working pressure')} of {p} bar. Safety factor of at least {sf}. Joint efficiency 1.0.", dict(p=p * 1e5, D=D / 1e3, fy=fy, Ej=1.0), [("sf_yield", ">=", sf)]


def pipe_flow(r):
    Q, L, dz, v = r.randrange(5, 120, 5), r.randrange(100, 3000, 100), r.randrange(0, 40, 5) + 2, r.choice([1.5, 2, 2.5])
    return "pipe_flow", f"Select a pipe size to {_pick(r,'carry','deliver','convey')} {Q} l/s of water over {L} m. The static {_pick(r,'head','lift')} is {dz} m. Velocity {_pick(r,'must not exceed','should be below')} {v} m/s.", dict(Q=Q / 1e3, L=L, dz=dz), [("velocity", "<=", v)]


def cable(r):
    P, L, pf, d = r.randrange(5, 100), r.randrange(20, 250, 5), r.choice([.8, .85, .9, .95]), r.choice([2, 2.5, 3, 4])
    return "cable", f"{_pick(r,'Size','Select')} a three-phase 400 V cable for a {P} kW load at a power factor of {pf}. The {_pick(r,'cable length','route length','cable run')} is {L} m. Voltage drop {_pick(r,'must not exceed','is limited to')} {d}%.", dict(P=P * 1e3, L=L, V=400, pf=pf, system="three-phase"), [("voltage_drop", "<=", d / 100)]


def retaining_wall(r):
    H, g, ph, q, qa = r.choice([2, 2.5, 3, 3.5, 4]), r.choice([18, 19, 20]), r.randrange(28, 37), r.choice([5, 10, 12]), r.choice([150, 200, 250])
    return "retaining_wall", f"Design a gravity retaining wall with a {_pick(r,'height','retained height')} of {H} m. Soil unit weight {g} kN/m3, friction angle {ph} degrees, surcharge {q} kPa. Allowable bearing pressure {qa} kPa. Factor of safety against sliding of at least 1.5.", dict(H=H, gamma=g * 1e3, phi=ph * 3.14159265358979 / 180, q=q * 1e3, q_allow=qa * 1e3), [("sf_sliding", ">=", 1.5)]


def channel(r):
    Q, S, z = r.randrange(1, 20), r.choice([.0005, .001, .0015]), r.choice([1, 1.5, 2])
    return "channel", f"Design a trapezoidal channel to {_pick(r,'carry','convey')} {Q} m3/s on a bed slope of {S}. Manning's n = 0.015. Side slope {z}. {_pick(r,'Velocity','Mean velocity')} must not exceed 2 m/s.", dict(Q=Q, S=S, z=z, n=.015), [("velocity", "<=", 2)]


def footing(r):
    N, q, c = r.randrange(300, 2500, 50), r.choice([100, 150, 200, 300]), r.choice([300, 400, 500])
    return "footing", f"Design a square pad footing for a {_pick(r,'column load','service load')} of {N} kN. {_pick(r,'Allowable bearing pressure','Safe bearing capacity')} is {q} kPa. Column width {c} mm. Concrete C30/37.", dict(N=N * 1e3, q_allow=q * 1e3, c=c / 1e3, fck=30e6), []


def insulation(r):
    D, T, q = r.choice([60, 89, 114, 168, 219]), r.randrange(80, 260, 10), r.randrange(40, 120, 5)
    return "insulation", f"Choose the insulation thickness for a pipe with an outside diameter of {D} mm. Pipe temperature {T} °C, ambient temperature 20 °C, thermal conductivity 0.04 W/m/K. Heat loss {_pick(r,'must not exceed','shall be less than')} {q} W/m.", dict(D=D / 1e3, Ti=T + 273.15, Ta=293.15, k=.04), [("heat_loss", "<=", q)]


def truss(r):
    L, w, g = r.choice([12, 15, 18, 24]), r.randrange(3, 12), r.randrange(1, 5); H = L / 10
    return "truss", f"Design a steel truss with a span of {L} m and a height of {H} m, 8 panels, in S355. Dead load {g} kN/m, imposed load {w} kN/m. Deflection must not exceed span/300.", dict(L=L, H=H, dead=g * 1e3, live=w * 1e3, panels=8, fy=355e6), [("deflection", "<=", L / 300)]


def rc_beam(r):
    L, g, q, b = r.choice([5, 6, 7]), r.randrange(8, 20), r.randrange(5, 20), r.choice([250, 300, 350])
    return "rc_beam", f"Design a reinforced concrete beam with a span of {L} m and a width of {b} mm. Dead load {g} kN/m, live load {q} kN/m. Concrete C30/37, cover 35 mm.", dict(L=L, b=b / 1e3, dead=g * 1e3, live=q * 1e3, fck=30e6, cover=.035), []


def timber_beam(r):
    L, q, g = r.choice([3, 3.6, 4, 4.5, 5]), r.choice([.9, 1.2, 1.5, 2]), r.choice([.3, .4, .5])
    return "timber_beam", f"Design a C24 timber joist spanning {L} m with a dead load of {g} kN/m and an imposed load of {q} kN/m. Deflection must not exceed L/300.", dict(L=L, live=q * 1e3, dead=g * 1e3), [("deflection", "<=", L / 300)]


KINDS = [beam, timber_beam, column, rc_beam, truss, bracket, shaft, pressure_vessel, insulation, pipe_flow, cable, retaining_wall, channel, footing]


def make(n, seed):
    r = random.Random(seed)
    out = []
    for i in range(n):
        w, t, e, l = KINDS[i % len(KINDS)](r)
        out.append((t, w, e, l))
    return out
