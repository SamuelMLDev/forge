"""Original practice tasks with exact answers, for testing the harness only (never shipped with the entry, never based on official tasks).

make(family, seed) -> dict(brief, files, score). score(design) -> dict(rules={id: bool}, objective, optimum, naive, score), using the
published formula 0.4 p + 0.6 G O'. Every optimum comes from full enumeration, so it is exact.
Each task has a superseded file that contradicts the current one, mixed units and at least one rule that needs reading across files.
Seeds from 1000 up are the locked set: they are only ever scored in total, never looked at one by one while changing the harness."""
import csv, io, itertools, json, math, random

OUT = "/app/output/design.json"
END = f"\n\nWrite your design to {OUT} in exactly the format shown. Also write /app/output/report.md, at most one page: governing inputs with their source file, the method, the governing check of each item and the final objective."
table = lambda head, rows: "\n".join(",".join(map(str, r)) for r in [head, *rows]) + "\n"


def grade(rules, value, optimum, naive):
    p = sum(rules.values()) / len(rules); G = all(rules.values())
    O, On = optimum / value if value else 0, optimum / naive
    o = min(max((O - On) / (1 - On), 0), 1) if On < 1 else float(O >= 1 - 1e-9)
    return dict(rules=rules, hard_ok=G, objective=value, optimum=optimum, naive=naive, gap=value / optimum - 1 if G else None, score=round(.4 * p + .6 * G * o, 4))


def bad(n): return dict(rules={}, hard_ok=False, objective=None, optimum=None, naive=None, gap=None, score=0.0, note=n)


def beams(seed):
    """Structural: pick a section for each floor beam; total mass, at most three different sections."""
    r = random.Random(seed); n = r.randint(7, 10)
    cat = []
    for d, ms in ((254, (22, 28, 33, 39)), (305, (28, 33, 40, 46, 54)), (356, (33, 39, 45, 51, 57)), (406, (39, 46, 54, 60, 74)), (457, (52, 60, 67, 74, 82)), (533, (66, 82, 92, 109))):
        for m in ms: cat.append((f"UB{d}x{m}", d, m, round(m * d * .0415 * 25.4 / 25.4 * 1.02, 0), round(m * d * d * .0198 / 1000, 1)))      # Z cm3, I 1e6 mm4 (synthetic catalogue)
    spans = [r.choice([5.0, 6.0, 7.2, 7.5, 8.4, 9.0]) for _ in range(n)]; trib = [r.choice([2.4, 3.0, 3.6]) for _ in range(n)]
    G, Q = [round(r.uniform(3.2, 4.6), 1) for _ in range(n)], [r.choice([2.5, 3.0, 4.0, 5.0]) for _ in range(n)]
    Qa = [q if i % 3 else max(1.5, q - 1.0) for i, q in enumerate(Q)]; fy, dmax, lim = r.choice([275, 355]), r.choice([410, 460]), r.choice([360, 400])
    def ok(i, c):
        w = 1.2 * G[i] + 1.6 * Q[i]; w = max(w, 1.4 * G[i]) * trib[i] + 1.2 * c[2] * 9.81 / 1000
        M = w * spans[i] ** 2 / 8; D = 5 * Q[i] * trib[i] * (spans[i] * 1000) ** 4 / (384 * 200000 * c[4] * 1e6)
        return M <= .9 * fy * c[3] / 1000, D <= spans[i] * 1000 / lim, c[1] <= dmax
    fits = [[c for c in cat if all(ok(i, c))] for i in range(n)]
    if not all(fits): return beams(seed + 100003)
    best = min((sum(min((c[2] for c in t if c in f), default=1e9) * s for f, s in zip(fits, spans)) for t in itertools.combinations(cat, 3)))
    one = min((c[2] for c in cat if all(c in f for f in fits)), default=None)
    if one is None or best > 1e8: return beams(seed + 100003)
    naive = one * sum(spans)
    files = {"loads_rev_B.csv": "# Beam schedule, revision B, issued 14 March. Replaces revision A.\n" + table(("beam", "span_mm", "tributary_width_m", "dead_kPa", "live_kPa"), [(f"B{i+1}", int(spans[i] * 1000), trib[i], G[i], Q[i]) for i in range(n)]),
             "loads_rev_A.csv": "# Beam schedule, revision A, issued 2 February.\n" + table(("beam", "span_mm", "tributary_width_m", "dead_kPa", "live_kPa"), [(f"B{i+1}", int(spans[i] * 1000), trib[i], G[i], Qa[i]) for i in range(n)]),
             "sections.csv": table(("section", "depth_mm", "mass_kg_per_m", "plastic_modulus_cm3", "second_moment_1e6_mm4"), cat),
             "design_basis.md": f"# Design basis\n- Steel yield strength {fy} MPa, resistance factor 0.9 in bending, E = 200 000 MPa.\n- Factored load: the larger of 1.4 D and 1.2 D + 1.6 L. The beam's own weight is dead load and comes on top of the schedule (use the 1.2 factor for it).\n- Live load deflection alone, unfactored, is limited to span/{lim}.\n- The ceiling zone allows a steel depth of at most {dmax} mm.\n- Beams are simply supported and fully restrained.\n"}
    brief = f"Choose a steel section for each of the {n} simply supported floor beams in /app/files so that the total steel mass (sum of span times mass per metre) is as low as possible. Read design_basis.md, the beam schedule and sections.csv there. Every beam must satisfy bending strength, live load deflection and the depth limit of the design basis. The fabricator accepts at most three different sections in the whole floor.\n\nFormat:\n" + '{"beams": {"B1": "UB305x40", "B2": "..."}, "total_mass_kg": 0}' + END
    def score(d):
        try: ch = [next(c for c in cat if c[0] == d["beams"][f"B{i+1}"]) for i in range(n)]; t = float(d["total_mass_kg"])
        except Exception: return bad("format")
        m = sum(c[2] * s for c, s in zip(ch, spans)); k = [ok(i, c) for i, c in enumerate(ch)]
        return grade(dict(strength=all(x[0] for x in k), deflection=all(x[1] for x in k), depth=all(x[2] for x in k), three_sections=len(set(ch)) <= 3, total=abs(t - m) <= .01 * m), m, best, naive)
    return dict(brief=brief, files=files, score=score)


def sewer(seed):
    """Civil: diameters and slopes of a gravity sewer; pipe plus excavation cost."""
    r = random.Random(seed); n = r.randint(5, 7); dia = {200: 62, 250: 78, 300: 97, 375: 131, 450: 172, 525: 220, 600: 275}
    L = [r.randrange(60, 121, 10) for _ in range(n)]; g = [50.0]
    for l in L: g.append(round(g[-1] - l * r.choice([.001, .002, .004, .006]), 2))
    q = [round(x, 1) for x in itertools.accumulate(r.uniform(9, 32) for _ in range(n))]; qa = [round(x * .85, 1) for x in q]
    slopes = [.002, .003, .004, .005, .006, .008, .010]; cover, outfall, rate = r.choice([1.0, 1.2]), None, r.choice([38, 45, 55]); mann = .013
    def full(D, s): A = math.pi * (D / 1000) ** 2 / 4; v = (D / 4000) ** (2 / 3) * s ** .5 / mann; return v, A * v * 1000
    def hyd(i, D, s):
        v, Q = full(D, s); return q[i] <= .8 * Q, .6 <= v <= 3.0
    # states: (invert elevation in mm at the upstream end, last diameter) -> cost; exact dynamic programme over all choices
    def run(choices=None, floor=-1e9):
        st = {None: (0.0, ())}
        for i in range(n):
            new = {}
            for k, (c, ch) in st.items():
                for D, s in ([choices[i]] if choices else itertools.product(dia, slopes)):
                    if not choices and (not all(hyd(i, D, s)) or (k and D < k[1])): continue
                    # crown to crown at manholes; start as shallow as cover allows
                    up = round((g[i] - cover) * 1000) if k is None else min(k[0], round((g[i] - cover) * 1000)); dn = up - round(L[i] * s * 1000)
                    lim = round((g[i + 1] - cover) * 1000)
                    if dn > lim: drop = dn - lim; up -= drop; dn = lim
                    a, b = g[i] - up / 1000 + D / 1000, g[i + 1] - dn / 1000 + D / 1000
                    cost = c + L[i] * (dia[D] + rate * (a + b) / 2 * 1.2); key = (dn, D)
                    if key not in new or cost < new[key][0]: new[key] = (cost, ch + ((D, s),))
            st = new
        return st
    st = {k: v for k, v in run().items()}
    if not st: return sewer(seed + 100003)
    lows = sorted(k[0] for k in st); outfall = round((lows[len(lows) // 2]) / 1000 - .6, 1)
    good = [v for k, v in st.items() if k[0] / 1000 - k[1] / 1000 >= outfall]
    if not good: return sewer(seed + 100003)
    best = min(v[0] for v in good)
    unif = [run([(D, s)] * n) for D in dia for s in slopes if all(all(hyd(i, D, s)) for i in range(n))]; unif = [v[0] for x in unif for k, v in x.items() if (k[0] - k[1]) / 1000 >= outfall]
    naive = min(unif) if unif else best * 1.6
    if naive <= best * 1.02: return sewer(seed + 100003)
    files = {"flows_final.csv": "# Design flows, final issue (May). Supersedes the preliminary table.\n" + table(("reach", "length_m", "peak_flow_L_per_s"), [(f"R{i+1}", L[i], q[i]) for i in range(n)]),
             "flows_preliminary.csv": "# Design flows, preliminary issue (January)\n" + table(("reach", "length_m", "peak_flow_L_per_s"), [(f"R{i+1}", L[i], qa[i]) for i in range(n)]),
             "ground.csv": table(("manhole", "ground_level_m"), [(f"MH{i+1}", x) for i, x in enumerate(g)]),
             "pipes.csv": table(("diameter_mm", "supply_and_lay_cost_per_m"), dia.items()),
             "criteria.md": f"# Sewer criteria\n- Manning n = 0.013 for all pipes. Peak flow may use at most 80 % of the full-bore capacity.\n- Full-bore velocity between 0.6 and 3.0 m/s.\n- Available slopes: {', '.join(f'{s*100:.1f} %' for s in slopes)}.\n- Diameter never decreases downstream. Reach R1 runs from MH1 to MH2, R2 from MH2 to MH3, and so on.\n- Cover, measured from ground to pipe crown, at least {cover} m at both ends of every reach.\n- Pipes join crown to crown at manholes: a reach starts at the crown level where the previous one ended, or lower if its own cover needs it (a drop).\n- Lay every reach as shallow as these rules allow.\n- The invert at the last manhole must not be below {outfall} m.\n- Excavation costs {rate} per cubic metre, trench 1.2 m wide, depth from ground to invert, average of the two ends of the reach. Neglect wall thickness.\n"}
    brief = f"Design the {n}-reach gravity sewer described in /app/files: choose a diameter (mm) and a slope (m/m) for every reach so that pipe cost plus excavation cost is as low as possible while every rule in criteria.md is met.\n\nFormat:\n" + '{"reaches": {"R1": {"diameter_mm": 300, "slope": 0.004}, "R2": {"...": 0}}, "total_cost": 0}' + END
    def score(d):
        try: ch = [(int(d["reaches"][f"R{i+1}"]["diameter_mm"]), float(d["reaches"][f"R{i+1}"]["slope"])) for i in range(n)]; t = float(d["total_cost"]); ch = [(D, next(s for s in slopes if abs(s - x) < 1e-6)) for D, x in ch]; [dia[D] for D, _ in ch]
        except Exception: return bad("format")
        (dn, D), (c, _) = next(iter(run(ch).items()))
        return grade(dict(capacity=all(hyd(i, *x)[0] for i, x in enumerate(ch)), velocity=all(hyd(i, *x)[1] for i, x in enumerate(ch)), no_decrease=all(a[0] <= b[0] for a, b in zip(ch, ch[1:])), outfall=(dn - D) / 1000 >= outfall - 1e-9, total=abs(t - c) <= .01 * c), c, best, naive)
    return dict(brief=brief, files=files, score=score)


def cables(seed):
    """Electrical: one shared feeder and several branch cables; ampacity with derating, and voltage drop shared between them."""
    r = random.Random(seed); n = r.randint(4, 6)
    cat = {16: (76, 1.41, .080, 9.5), 25: (101, .889, .079, 13.8), 35: (125, .641, .077, 18.2), 50: (151, .473, .076, 24.0), 70: (192, .328, .075, 33.5), 95: (232, .236, .073, 45.0), 120: (269, .188, .073, 56.5), 150: (300, .153, .073, 69.5), 185: (341, .123, .073, 86.0), 240: (400, .0943, .072, 112.0), 300: (458, .0761, .072, 139.0)}
    kw = [r.choice([18.5, 22, 30, 37, 45, 55]) for _ in range(n)]; pf = [r.choice([.82, .85, .88]) for _ in range(n)]; ln = [r.randrange(30, 141, 10) for _ in range(n)]; lf = r.randrange(70, 161, 10)
    eff, V, amb, grp, vd = .93, 400, r.choice([(35, .94), (40, .87), (45, .79)]), r.choice([(4, .77), (6, .73), (9, .70)]), r.choice([3.0, 3.5, 4.0]); div = r.choice([.8, .85, .9])
    I = [k * 1000 / (3 ** .5 * V * p * eff) for k, p in zip(kw, pf)]; If = div * sum(I); pff = sum(a * p for a, p in zip(I, pf)) / sum(I)
    drop = lambda i, l, p, S, m: 3 ** .5 * i * l / 1000 * (cat[S][1] * p + cat[S][2] * math.sin(math.acos(p))) / m / V * 100
    amp = lambda S, m, i, f: cat[S][0] * amb[1] * f * m >= 1.25 * i
    opt = lambda i, l, p, f, lim: min((cat[S][3] * l * m for S in cat for m in (1, 2, 3) if amp(S, m, i, f) and drop(i, l, p, S, m) <= lim), default=None)
    best = naive = None
    for S in cat:
        for m in (1, 2, 3):
            if not amp(S, m, If, 1.0): continue
            a = drop(If, lf, pff, S, m); xs = [opt(I[i], ln[i], pf[i], grp[1], vd - a) for i in range(n)]
            if None in xs: continue
            c = cat[S][3] * lf * m + sum(xs); best = c if best is None else min(best, c)
    half = opt(If, lf, pff, 1.0, vd / 2); xs = [opt(I[i], ln[i], pf[i], grp[1], vd / 2) for i in range(n)]
    if best is None or half is None or None in xs or half + sum(xs) <= best * 1.01: return cables(seed + 100003)
    naive = half + sum(xs)
    files = {"motor_list_rev2.csv": "# Motor list, revision 2 (approved for construction)\n" + table(("motor", "shaft_kW", "power_factor", "cable_length_m"), [(f"M{i+1}", kw[i], pf[i], ln[i]) for i in range(n)]),
             "motor_list_rev1.csv": "# Motor list, revision 1 (issued for comment)\n" + table(("motor", "shaft_kW", "power_factor", "cable_length_m"), [(f"M{i+1}", kw[i], pf[i], ln[i] if i % 2 else max(20, ln[i] - 30)) for i in range(n)]),
             "cables.csv": table(("size_mm2", "ampacity_A", "r_ohm_per_km", "x_ohm_per_km", "cost_per_m"), [(k, *v) for k, v in cat.items()]),
             "criteria.md": f"# Low voltage criteria\n- 400 V, three phase. All motors have an efficiency of {eff}; the list gives shaft power.\n- One feeder of {lf} m supplies the motor control centre; each motor has its own branch cable from there.\n- Feeder current = {div} (diversity) times the arithmetic sum of the motor currents, at the current-weighted average power factor.\n- Every cable must carry at least 125 % of its design current after derating. Up to three identical cables may run in parallel; they share the current equally.\n- Ambient temperature is {amb[0]} °C: factor {amb[1]} on every cable. Branch cables also run in a group of {grp[0]} circuits: factor {grp[1]}. The feeder has a separate route and no grouping factor.\n- Voltage drop from the feeder's supply end to each motor terminal at most {vd} % of 400 V (feeder drop plus branch drop, using the diversified feeder current). Use the approximate formula sqrt(3)·I·L·(R cos φ + X sin φ).\n"}
    brief = f"Size the feeder and the {n} motor branch cables for the installation in /app/files. Choose a size and a number of parallel cables for each run so that the total cable cost (cost per metre times length times number of parallel cables) is as low as possible and every criterion is met.\n\nFormat:\n" + '{"feeder": {"size_mm2": 150, "parallel": 1}, "branches": {"M1": {"size_mm2": 35, "parallel": 1}, "M2": {"...": 0}}, "total_cost": 0}' + END
    def score(d):
        try:
            get = lambda x: (int(x["size_mm2"]), int(x["parallel"])); F = get(d["feeder"]); B = [get(d["branches"][f"M{i+1}"]) for i in range(n)]; t = float(d["total_cost"]); [cat[S] for S, _ in [F, *B]]; assert all(m >= 1 for _, m in [F, *B])
        except Exception: return bad("format")
        a = drop(If, lf, pff, *F); c = cat[F[0]][3] * lf * F[1] + sum(cat[S][3] * l * m for (S, m), l in zip(B, ln))
        return grade(dict(feeder_ampacity=amp(*F, If, 1.0), branch_ampacity=all(amp(*b, i, grp[1]) for b, i in zip(B, I)), voltage=all(a + drop(i, l, p, *b) <= vd + 1e-9 for b, i, l, p in zip(B, I, ln, pf)), parallel=all(m <= 3 for _, m in [F, *B]), total=abs(t - c) <= .01 * c), c, best, naive)
    return dict(brief=brief, files=files, score=score)


def chilled(seed):
    """Mechanical: chilled-water main and branches with one pump; pipes plus lifetime pumping cost."""
    r = random.Random(seed); n = r.randint(4, 6); dia = {50: 38, 65: 47, 80: 58, 100: 79, 125: 104, 150: 131, 200: 188, 250: 255, 300: 330}
    kw = [r.randrange(60, 321, 20) for _ in range(n)]; ls = [r.randrange(20, 61, 5) for _ in range(n)]; lb = [r.randrange(15, 61, 5) for _ in range(n)]; coil = [r.choice([25, 30, 35, 40]) for _ in range(n)]
    dT, vm, life, hrs, price, etap = r.choice([5, 6, 7]), 2.4, 20, r.choice([4000, 6000, 8000]), r.choice([.11, .14, .18]), .68; f, rate = .02, .06
    q = [k / (4.19 * dT * 998) for k in kw]; Q = [sum(q[i:]) for i in range(n)]; pw = (1 - (1 + rate) ** -life) / rate
    v = lambda q, D: q / (math.pi * (D / 1000) ** 2 / 4); dp = lambda q, D, L: f * 2 * L * 1.3 / (D / 1000) * 998 * v(q, D) ** 2 / 2000
    unit = Q[0] / etap * hrs * price * pw                                                     # money per kPa of pump head (kPa * m3/s = kW)
    fit = lambda q: [D for D in dia if v(q, D) <= vm]
    # exact: enumerate the main (non-increasing sizes); for a given head each branch independently takes its cheapest pipe
    best = None
    for m in itertools.product(*[fit(x) for x in Q]):
        if any(a < b for a, b in zip(m, m[1:])): continue
        head = list(itertools.accumulate(dp(Q[i], m[i], ls[i]) for i in range(n))); base = sum(dia[D] * 2 * l for D, l in zip(m, ls))
        if best is not None and base >= best: continue
        opts = [[(head[i] + dp(q[i], D, lb[i]) + coil[i], dia[D] * 2 * lb[i]) for D in fit(q[i])] for i in range(n)]
        for H in {h for o in opts for h, _ in o}:
            xs = [min((c for h, c in o if h <= H + 1e-9), default=None) for o in opts]
            if None in xs: continue
            c = base + sum(xs) + unit * H; best = c if best is None else min(best, c)
    def total(m, b):
        head = list(itertools.accumulate(dp(Q[i], m[i], ls[i]) for i in range(n))); H = max(head[i] + dp(q[i], b[i], lb[i]) + coil[i] for i in range(n))
        return sum(dia[D] * 2 * l for D, l in zip([*m, *b], [*ls, *lb])) + unit * H, H
    naive = total([min(fit(x)) for x in Q], [min(fit(x)) for x in q])[0]
    if naive <= best * 1.03: return chilled(seed + 100003)
    files = {"loads_issue_3.csv": "# Cooling loads, issue 3 (current)\n" + table(("unit", "load_kW", "coil_drop_kPa", "main_segment_length_m", "branch_length_m"), [(f"U{i+1}", kw[i], coil[i], ls[i], lb[i]) for i in range(n)]),
             "loads_issue_2.csv": "# Cooling loads, issue 2 (withdrawn)\n" + table(("unit", "load_kW", "coil_drop_kPa", "main_segment_length_m", "branch_length_m"), [(f"U{i+1}", kw[i] - 20 * (i % 2), coil[i], ls[i], lb[i]) for i in range(n)]),
             "pipes.csv": table(("diameter_mm", "installed_cost_per_m"), dia.items()),
             "criteria.md": f"# Chilled water criteria\n- Units hang on one main in the order U1, U2, ... Main segment S1 runs from the plant to the tee of U1, S2 from there to the tee of U2, and so on; each carries the flow of all units further on. The lengths in the table are one way; supply and return pipes have the same size and both must be paid for.\n- Flow from Q = load / (4.19 kJ/kgK · {dT} K · 998 kg/m3). Friction: Darcy-Weisbach with f = 0.02, on supply plus return length increased by 30 % for fittings.\n- Velocity at most {vm} m/s. Main segments never get larger further from the plant.\n- Pump head = the largest total over all units of main friction, branch friction and coil drop. Pump efficiency {etap}, {hrs} hours a year at full flow, electricity {price} per kWh, {life} years at a discount rate of {rate*100:.0f} % (present worth, end-of-year payments).\n"}
    brief = f"Choose the pipe diameters of the chilled-water main segments and branches for the {n} air handling units in /app/files. Minimise the life-cycle cost: installed pipe cost plus the present worth of pumping energy. Every rule in criteria.md must be met.\n\nFormat:\n" + '{"main": {"S1": 200, "S2": 150}, "branches": {"U1": 80, "U2": 65}, "life_cycle_cost": 0}' + END
    def score(d):
        try: m = [int(d["main"][f"S{i+1}"]) for i in range(n)]; b = [int(d["branches"][f"U{i+1}"]) for i in range(n)]; t = float(d["life_cycle_cost"]); [dia[x] for x in m + b]
        except Exception: return bad("format")
        c, _ = total(m, b)
        return grade(dict(main_velocity=all(v(x, D) <= vm for x, D in zip(Q, m)), branch_velocity=all(v(x, D) <= vm for x, D in zip(q, b)), order=all(a >= c2 for a, c2 in zip(m, m[1:])), total=abs(t - c) <= .01 * c), c, best, naive)
    return dict(brief=brief, files=files, score=score)


FAMILIES = dict(structural=beams, civil=sewer, electrical=cables, mechanical=chilled)
def make(family, seed): return FAMILIES[family](seed)
