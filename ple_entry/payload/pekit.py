"""Engineering helpers that need only Python's standard library.

python3 pekit.py help            what is here
python3 pekit.py check [--json]  runs /tmp/pe/check.py

A checker reads the finished deliverables from disk and tests them:

    from pekit import *
    @load
    def design(): return {"span": 6.0, "cost": 120.0}             # parsed from the deliverable, not from memory
    @rule("H1", "hard", "span at most 8 m (brief, item 3)")
    def h1(d): return d["span"] <= 8.0, f"{d['span']} of 8.0"
    @breaker("H1")
    def b1(d): d["span"] = 8.5                                     # a design that breaks H1: the rule must reject it
    @rule("C1", "soft", "report states the governing load case")
    def c1(d): return True, "seen"
    @objective(minimise=True, bound=100.0, proof="sum of the cheapest option per item", naive=180.0)
    def cost(d): return d["cost"]
    single_source("concrete strength")                             # a key value you could confirm in only one place
Kinds: hard (safety, feasibility), soft (other constraints), likely (a point an expert marker would look for),
alt (a hard rule under its other reasonable reading: reported, not enforced).
In a rule, `return within(value, hi=8.0)` (or lo=) also reports how close the design is to the limit.
"""
import copy, heapq, itertools, json, math, os, random, sys, traceback

_R, _B, _O, _L, _S, _T = {}, {}, [], [], [], {}


def load(f): _L[:] = [f]; return f
def single_source(name): _S.append(name)


def rule(id, kind, text):
    assert kind in ("hard", "soft", "likely", "alt"), "kind is hard, soft, likely or alt"
    def d(f): _R[id] = (kind, text, f); return f
    return d


def within(value, lo=None, hi=None):
    """Limit test for a rule. Returns (passes, note) and records the relative margin."""
    m = min(1e9 if lo is None else (value - lo) / (abs(lo) or 1), 1e9 if hi is None else (hi - value) / (abs(hi) or 1)); _T.setdefault("now", []).append(m)
    return m >= 0, f"{value:.6g} against {'' if lo is None else f'min {lo:.6g} '}{'' if hi is None else f'max {hi:.6g}'}".strip()


def breaker(id):
    def d(f): _B[id] = f; return f
    return d


def objective(minimise=True, bound=None, proof="", naive=None):
    def d(f): _O[:] = [(f, minimise, bound, proof, naive)]; return f
    return d


def run_check():
    """Tests the design and the checker. A rule whose broken design is accepted, or that has none, is reported as blind."""
    d = _L[0](); out, blind = [], []
    def test(f, x):
        r = f(x); return (bool(r[0]), str(r[1])) if isinstance(r, tuple) else (bool(r), "")
    tight = []
    for id, (kind, text, f) in _R.items():
        _T.clear()
        try: ok, note = test(f, copy.deepcopy(d))
        except Exception as e: ok, note = False, f"{type(e).__name__}: {e}"                    # noqa: BLE001
        out.append(dict(id=id, kind=kind, text=text, ok=ok, note=f"{text}: {note}"[:400]))
        if kind == "hard":
            if ok and _T.get("now") and min(_T["now"]) < 1e-4: tight.append(id)
            if id not in _B: blind.append(f"{id} (no broken design was given)"); continue
            x = copy.deepcopy(d)
            try: y = _B[id](x); x = y if y is not None else x; bad = test(f, x)[0]
            except Exception: bad = False                                                      # noqa: BLE001 - a rule that raises on a broken design has rejected it
            if bad: blind.append(id)
    cons = [r for r in out if r["kind"] not in ("likely", "alt")]; G = all(r["ok"] for r in out if r["kind"] == "hard")
    p = sum(r["ok"] for r in cons) / len(cons) if cons else 1.0
    value = quality = gap = None
    if _O:
        f, mn, bound, proof, naive = _O[0]; value = float(f(copy.deepcopy(d)))
        if bound and value and proof:                                                          # an unproven bound is not used
            quality = bound / value if mn else value / bound; gap = max(0.0, 1 - quality)
            if quality > 1 + 1e-9: blind.append("objective (the design beats its own 'bound', so the bound is wrong)")
    o = quality
    if quality is not None and _O[0][4]: n = bound / _O[0][4] if _O[0][1] else _O[0][4] / bound; o = min(max((quality - n) / (1 - n), 0), 1) if n < 1 else quality
    like = [r["ok"] for r in out if r["kind"] == "likely"]
    pred = .4 * p + .6 * G * o if o is not None else (sum(like) / len(like) if like and not cons else None)
    better = None if value is None else (-value if _O[0][1] else value)
    return dict(rules=out, blind=blind, hard_ok=G, constraints=round(p, 4), value=value, gap=gap, objective=better, predicted=None if pred is None else round(pred, 4), single_source=_S, tight=tight, bounded=quality is not None)


# ------------------------------------------------------------------ units and tables
_U = {"m": 1, "mm": 1e-3, "cm": 1e-2, "km": 1e3, "in": .0254, "ft": .3048, "yd": .9144, "mi": 1609.344, "N": 1, "kN": 1e3, "MN": 1e6, "lbf": 4.4482216152605, "lb": 4.4482216152605, "kip": 4448.2216152605, "Pa": 1, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9, "psi": 6894.757293168, "ksi": 6894757.293168,
      "psf": 47.88025898, "ksf": 47880.25898, "bar": 1e5, "s": 1, "min": 60, "h": 3600, "day": 86400, "L": 1e-3, "gal": 3.785411784e-3, "gpm": 6.30901964e-5, "cfs": .028316846592, "acre": 4046.8564224, "ha": 1e4, "W": 1, "kW": 1e3, "hp": 745.6998715822702, "ton": 3516.8528420667, "Btu": 1055.05585262, "MBH": 293.07107017, "kg": 1, "lbm": .45359237, "pcf": 157.087463}


def convert(value, a, b):
    """convert(12, 'kip/ft', 'kN/m'). Handles products and quotients with powers: 'in^4', 'lbf*ft'. Not temperatures."""
    def f(u):
        v, sign = 1.0, 1
        for tok in __import__("re").split(r"([*/])", u.replace(" ", "")):
            if tok == "/": sign = -1; continue
            if tok == "*": sign = 1; continue
            n, _, p = tok.partition("^"); v *= _U[n] ** (sign * float(p or 1))
        return v
    return value * f(a) / f(b)


def interp(x, xs, ys):
    """Straight-line interpolation. Raises outside the table instead of extrapolating."""
    if not min(xs) <= x <= max(xs): raise ValueError(f"{x} is outside the table {min(xs)} to {max(xs)}")
    t = sorted(zip(xs, ys))
    for (a, p), (b, q) in zip(t, t[1:]):
        if a <= x <= b: return p + (q - p) * (x - a) / (b - a) if b > a else p


def solve_root(f, lo, hi, tol=1e-10):
    """Bisection. f must change sign between lo and hi."""
    a, b = f(lo), f(hi)
    if a * b > 0: raise ValueError("no sign change in the interval")
    for _ in range(300):
        m = (lo + hi) / 2; v = f(m)
        if a * v <= 0: hi = m
        else: lo, a = m, v
        if hi - lo < tol * max(1, abs(m)): break
    return (lo + hi) / 2


def linsolve(A, b):
    A = [list(map(float, r)) + [float(v)] for r, v in zip(A, b)]; n = len(A)
    for i in range(n):
        k = max(range(i, n), key=lambda r: abs(A[r][i])); A[i], A[k] = A[k], A[i]
        if abs(A[i][i]) < 1e-14 * max(1, max(map(abs, A[i][:n]))): raise ValueError("singular: the structure is a mechanism or the equations are dependent")
        for r in range(i + 1, n):
            m = A[r][i] / A[i][i]
            if m: A[r] = [x - m * y for x, y in zip(A[r], A[i])]
    x = [0.0] * n
    for i in reversed(range(n)): x[i] = (A[i][n] - sum(A[i][j] * x[j] for j in range(i + 1, n))) / A[i][i]
    return x


# ------------------------------------------------------------------ structures
def frame2d(nodes, members, supports, loads, udl=None):
    """Plane frame by stiffness. nodes [(x,y)], members [(i,j,E,A,I)], supports {n:(ux,uy,rz)}, loads {n:(Fx,Fy,M)}, udl {member: w downward per length}.
    Returns displacements, reactions and member end forces (axial, shear, moment at i, then j) in local axes."""
    n = 3 * len(nodes); K = [[0.0] * n for _ in range(n)]; F = [0.0] * n; keep = []
    for q, (i, j, E, A, I) in enumerate(members):
        dx, dy = nodes[j][0] - nodes[i][0], nodes[j][1] - nodes[i][1]; L = math.hypot(dx, dy); c, s = dx / L, dy / L
        a, b = E * A / L, E * I / L**3
        k = [[a, 0, 0, -a, 0, 0], [0, 12*b, 6*b*L, 0, -12*b, 6*b*L], [0, 6*b*L, 4*b*L*L, 0, -6*b*L, 2*b*L*L], [-a, 0, 0, a, 0, 0], [0, -12*b, -6*b*L, 0, 12*b, -6*b*L], [0, 6*b*L, 2*b*L*L, 0, -6*b*L, 4*b*L*L]]
        T = [[c, s, 0, 0, 0, 0], [-s, c, 0, 0, 0, 0], [0, 0, 1, 0, 0, 0], [0, 0, 0, c, s, 0], [0, 0, 0, -s, c, 0], [0, 0, 0, 0, 0, 1]]
        w = (udl or {}).get(q, 0.0); wy, wx = w * c, w * s
        f0 = [wx*L/2, wy*L/2, wy*L*L/12, wx*L/2, wy*L/2, -wy*L*L/12]
        dof = [3*i, 3*i+1, 3*i+2, 3*j, 3*j+1, 3*j+2]; kT = [[sum(k[r][m] * T[m][t] for m in range(6)) for t in range(6)] for r in range(6)]
        for r in range(6):
            F[dof[r]] -= sum(T[m][r] * f0[m] for m in range(6))
            for t in range(6): K[dof[r]][dof[t]] += sum(T[m][r] * kT[m][t] for m in range(6))
        keep.append((dof, kT, f0))
    F0 = list(F)
    for m, f in loads.items():
        for t in range(3): F[3*m+t] += f[t]
    free = [d for d in range(n) if not supports.get(d // 3, (0, 0, 0))[d % 3] and K[d][d] > 0]
    x = linsolve([[K[r][c] for c in free] for r in free], [F[r] for r in free]); u = [0.0] * n
    for d, v in zip(free, x): u[d] = v
    R = {m: tuple(sum(K[3*m+t][c] * u[c] for c in range(n)) - F[3*m+t] if r[t] else 0.0 for t in range(3)) for m, r in supports.items()}
    return dict(u=[tuple(u[3*i:3*i+3]) for i in range(len(nodes))], reactions=R, members=[[sum(kT[r][t] * u[dof[t]] for t in range(6)) + f0[r] for r in range(6)] for dof, kT, f0 in keep])


def flexible_diaphragm(loads, supports):
    """Diaphragm spanning between lines of resistance. loads [(x1, x2, w1, w2)] force per length, supports sorted positions.
    Each bay is a simple beam (flexible-diaphragm assumption). Returns line loads and the shear just inside each bay end."""
    s = sorted(supports); line = dict.fromkeys(s, 0.0); ends = []
    for a, b in zip(s, s[1:]):
        Ra = Rb = 0.0
        for x1, x2, w1, w2 in loads:
            l, r = max(a, x1), min(b, x2)
            if r <= l: continue
            f = lambda x: w1 + (w2 - w1) * (x - x1) / (x2 - x1)
            P = (f(l) + f(r)) / 2 * (r - l); c = l + (r - l) * (f(l) + 2 * f(r)) / (3 * (f(l) + f(r))) if f(l) + f(r) else l
            Rb += P * (c - a) / (b - a); Ra += P - P * (c - a) / (b - a)
        line[a] += Ra; line[b] += Rb; ends.append(dict(bay=(a, b), left=Ra, right=Rb))
    return dict(lines=line, bays=ends)


def rigid_diaphragm(V, at, walls, direction="y", ecc=0.0):
    """Rigid distribution with torsion. walls [(name, x, y, kx, ky)], load V at point `at`, `ecc` extra (accidental) eccentricity."""
    kx, ky = sum(w[3] for w in walls), sum(w[4] for w in walls)
    xr, yr = (sum(w[1] * w[4] for w in walls) / ky if ky else 0), (sum(w[2] * w[3] for w in walls) / kx if kx else 0)
    J = sum(w[4] * (w[1] - xr)**2 + w[3] * (w[2] - yr)**2 for w in walls)
    e = (at[0] - xr if direction == "y" else -(at[1] - yr)) + ecc; M = V * e
    return dict(centre=(xr, yr), torsion=M, forces={w[0]: (((V * w[3] / kx) if direction == "x" else 0) - M * w[3] * (w[2] - yr) / J, ((V * w[4] / ky) if direction == "y" else 0) + M * w[4] * (w[1] - xr) / J) for w in walls})


def seismic_vertical(V, weights, heights, T):
    """Storey forces, ASCE 7 equation 12.8-11 and 12."""
    k = 1 if T <= .5 else 2 if T >= 2.5 else 1 + (T - .5) / 2; g = [w * h**k for w, h in zip(weights, heights)]
    return [V * x / sum(g) for x in g]


# ------------------------------------------------------------------ ground
def stress_under_corner(q, B, L, z):
    """Vertical stress below the corner of a uniformly loaded rectangle (Newmark's integration of Boussinesq)."""
    m, n = B / z, L / z; a = m*m + n*n + 1; r = math.sqrt(a); t = math.atan2(2*m*n*r, a - m*m*n*n)
    return q / (4 * math.pi) * (2*m*n*r / (a + m*m*n*n) * (a + 1) / a + t)


def stress_under_centre(q, B, L, z): return 4 * stress_under_corner(q, B / 2, L / 2, z)
def stress_2to1(q, B, L, z): return q * B * L / ((B + z) * (L + z))


def consolidation(H, s0, ds, Cc, e0, Cr=None, sp=None):
    """Primary settlement of one layer. s0 initial effective stress, ds increase, sp preconsolidation pressure."""
    sp = max(sp or s0, s0); Cr = Cc if Cr is None else Cr; s1 = s0 + ds
    return H / (1 + e0) * (Cr * math.log10(min(s1, sp) / s0) + (Cc * math.log10(s1 / sp) if s1 > sp else 0))


def rankine(phi, active=True): s = math.sin(math.radians(phi)); return (1 - s) / (1 + s) if active else (1 + s) / (1 - s)


# ------------------------------------------------------------------ water
def normal_depth(Q, n, S, b, z=0.0, k=1.0):
    """Manning, trapezoid. k = 1.0 for metric, 1.486 for ft and cfs."""
    f = lambda y: k / n * (b*y + z*y*y) * ((b*y + z*y*y) / (b + 2*y*math.sqrt(1 + z*z)))**(2/3) * math.sqrt(S) - Q
    return solve_root(f, 1e-9, 1e3)


def weir_head(Q, C, L, z=0.0):
    """Head over a broad or sharp weir: Q = C L H^1.5 + 0.8 C z H^2.5 (z = side slope, total of both sides taken as the usual trapezoid form)."""
    return solve_root(lambda H: C * L * H**1.5 + .8 * C * z * H**2.5 - Q, 0, 1e3)


def pipe_loss(Q, D, L, rough, nu, K=0.0, g=9.80665):
    """Darcy-Weisbach head loss with Churchill's friction factor (any flow regime)."""
    v = Q / (math.pi * D * D / 4); Re = v * D / nu; A = (2.457 * math.log(1 / ((7 / Re)**.9 + .27 * rough / D)))**16
    f = 8 * ((8 / Re)**12 + 1 / (A + (37530 / Re)**16)**1.5)**(1 / 12)
    return dict(head=(f * L / D + K) * v * v / 2 / g, velocity=v, reynolds=Re, f=f)


def cut_fill(existing, proposed, cell_area):
    """Grid method: cut and fill volumes from two equal grids of corner levels."""
    c = f = 0.0
    for r in range(len(existing) - 1):
        for k in range(len(existing[0]) - 1):
            d = sum(proposed[a][b] - existing[a][b] for a in (r, r + 1) for b in (k, k + 1)) / 4 * cell_area
            c, f = c + max(-d, 0), f + max(d, 0)
    return dict(cut=c, fill=f)


# ------------------------------------------------------------------ electrical
def voltage_drop(I, R, X, pf, V, phases=3, exact=True):
    """R and X are the one-way conductor totals in ohms. V is line-to-line for three-phase. Returns volts and the fraction of V."""
    k, s = (math.sqrt(3), math.sqrt(1 - pf * pf)); m = k if phases == 3 else 2; vr = V / (k if phases == 3 else 1); r, x = (R, X) if phases == 3 else (2 * R, 2 * X)
    if exact:                                                            # sending voltage fixed, load current and power factor at the receiving end
        q = I * (x * pf - r * s); d = vr - (math.sqrt(vr * vr - q * q) - I * (r * pf + x * s)); return dict(volts=d * (k if phases == 3 else 1), fraction=d / vr)
    d = m * I * (R * pf + X * s); return dict(volts=d, fraction=d / V)


def resistance_at(R, T0, T, copper=True): a = 234.5 if copper else 228.1; return R * (a + T) / (a + T0)
def ampacity_factor(Tc, Ta, Ta0): return math.sqrt((Tc - Ta) / (Tc - Ta0))
def transformer_fault(kva, V, z_percent): return kva * 1000 / (math.sqrt(3) * V) / (z_percent / 100)


# ------------------------------------------------------------------ mechanical and economics
def fire_diameter(Q_kw, rho=1.204, cp=1.005, T=293.0, g=9.81): """Characteristic fire diameter D*, m."""; return (Q_kw / (rho * cp * T * math.sqrt(g)))**.4
def present_worth(f, i, n): return f / (1 + i)**n
def annual_worth_factor(i, n, e=0.0): """Present worth of 1 per year paid at year end, growing at e from today's price."""; return n * 1.0 if i == e else (1 + e) / (i - e) * (1 - ((1 + e) / (1 + i))**n)
def lmtd(a, b): return a if abs(a - b) < 1e-9 else (a - b) / math.log(a / b)


# ------------------------------------------------------------------ search
def best_choice(groups, limits, node_cap=2_000_000):
    """Exact choice of one option per group at least total cost, within limits on summed quantities (branch and bound).
    groups: [[{'cost': c, 'use': (a, b, ...), ...}]]; limits: (A, B, ...). proven is True only when the whole tree was closed."""
    n, m = len(groups), len(limits); order = sorted(range(n), key=lambda g: min(o["cost"] for o in groups[g]) - max(o["cost"] for o in groups[g]))
    G = [sorted(groups[g], key=lambda o: o["cost"]) for g in order]; rest = [0.0] * (n + 1); need = [[0.0] * m for _ in range(n + 1)]
    for i in reversed(range(n)): rest[i] = rest[i+1] + G[i][0]["cost"]; need[i] = [need[i+1][k] + min(o["use"][k] for o in G[i]) for k in range(m)]
    best, pick, seen = math.inf, None, 0; stack = [(0, 0.0, (0.0,) * m, ())]
    while stack:
        i, c, u, ch = stack.pop(); seen += 1
        if seen > node_cap: break
        if c + rest[i] >= best - 1e-12: continue
        if i == n: best, pick = c, ch; continue
        for o in reversed(G[i]):
            v = tuple(a + b for a, b in zip(u, o["use"]))
            if all(v[k] + need[i+1][k] <= limits[k] + 1e-9 for k in range(m)): stack.append((i + 1, c + o["cost"], v, ch + (o,)))
    out = [None] * n
    for g, o in zip(order, pick or ()): out[g] = o
    return dict(cost=best if pick is not None else None, choice=out if pick is not None else None, proven=not stack and seen <= node_cap, bound=best if not stack and pick is not None else rest[0])


def search(ranges, feasible, cost, starts=20, seed=0, rounds=400):
    """Several-start search on lattices. ranges [(lo, hi, step)], feasible(x) -> margin (>= 0 passes), cost(x) to minimise. No optimality claim."""
    rng, grid = random.Random(seed), [int(round((h - l) / s)) for l, h, s in ranges]; val = lambda k: [l + i * s for i, (l, h, s) in zip(k, ranges)]; memo = {}
    def f(k):
        if k not in memo: x = val(k); m = feasible(x); memo[k] = cost(x) if m >= 0 else 1e18 * (1 + min(-m, 1e6))
        return memo[k]
    best = None
    for _ in range(starts):
        k = tuple(rng.randint(0, g) for g in grid); step = [max(1, g // 4) for g in grid]
        for _ in range(rounds):
            near = [tuple(min(max(k[j] + (d * step[j] if j == i else 0), 0), grid[j]) for j in range(len(k))) for i in range(len(k)) for d in (-1, 1)] + [tuple(min(max(a + rng.randint(-s, s), 0), g) for a, s, g in zip(k, step, grid)) for _ in range(2 * len(k))]
            b = min(near, key=f)
            if f(b) < f(k): k = b
            elif max(step) == 1: break
            else: step = [max(1, s // 2) for s in step]
        if best is None or f(k) < f(best): best = k
    return dict(x=val(best), cost=f(best), feasible=f(best) < 1e17, evaluated=len(memo))


def route(start, end, boxes, clearance, step, lo, hi, turn=0.0):
    """Orthogonal route between two points that keeps `clearance` from every box (x0,y0,z0,x1,y1,z1), on a grid of `step` from `lo` to `hi`. A*, shortest on that grid.
    Give clearance as half the run's width plus the required gap. Returns corner points and length."""
    idx = lambda p: tuple(int(round((a - l) / step)) for a, l in zip(p, lo)); pt = lambda k: tuple(l + i * step for i, l in zip(k, lo)); top = idx(hi)
    B = [tuple(b[i] - clearance + 1e-9 for i in range(3)) + tuple(b[i + 3] + clearance - 1e-9 for i in range(3)) for b in boxes]; memo = {}
    def free(a, b):                                                      # the whole step between grid points must be clear, not only its ends
        k = (a, b) if a < b else (b, a)
        if k not in memo: p, q = pt(k[0]), pt(k[1]); memo[k] = not any(all(min(p[i], q[i]) < c[i+3] and max(p[i], q[i]) > c[i] for i in range(3)) for c in B)
        return memo[k]
    s, e = idx(start), idx(end); h = lambda k: step * sum(abs(a - b) for a, b in zip(k, e)); Q = [(h(s), 0.0, s, None)]; g = {(s, None): 0.0}; prev = {}
    while Q:
        _, c, k, d = heapq.heappop(Q)
        if c > g.get((k, d), 1e99): continue
        if k == e:
            path = [k]; q = (k, d)
            while q in prev: q = prev[q]; path.append(q[0])
            path = [pt(x) for x in reversed(path)]; line = lambda a, b, z: sum(abs(x - y) > 1e-9 for x, y in zip(a, z)) == 1
            return dict(points=[p for i, p in enumerate(path) if i in (0, len(path) - 1) or not line(path[i-1], p, path[i+1])], length=step * (len(path) - 1))
        for ax in range(3):
            for sg in (-1, 1):
                q = tuple(v + (sg if i == ax else 0) for i, v in enumerate(k))
                if any(v < 0 or v > t for v, t in zip(q, top)) or not free(k, q): continue
                n = c + step + (turn if d is not None and d != ax else 0)
                if n < g.get((q, ax), 1e99) - 1e-12: g[(q, ax)] = n; prev[(q, ax)] = (k, d); heapq.heappush(Q, (n + h(q), n, q, ax))
    return None


def zipped(folder, out):
    """Packs a folder into a zip with the files at the top level. Stable order, fixed dates."""
    import zipfile
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for r, _, fs in sorted(os.walk(folder)):
            for f in sorted(fs): p = os.path.join(r, f); i = zipfile.ZipInfo(os.path.relpath(p, folder), (2026, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = 0o644 << 16; z.writestr(i, open(p, "rb").read())


if __name__ == "__main__":
    sys.modules["pekit"] = sys.modules["__main__"]; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if sys.argv[1:2] == ["check"]:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check.py")
        try: exec(compile(open(path).read(), path, "exec"), {"__name__": "check"}); r = run_check()
        except Exception: traceback.print_exc(); sys.exit(2)                                   # noqa: BLE001
        if "--json" in sys.argv: print(json.dumps(r, default=str))
        else:
            for x in r["rules"]: print("ok  " if x["ok"] else "FAIL", x["id"], x["kind"], x["note"])
            print("checker blind to:", r["blind"] or "nothing"); print({k: r[k] for k in ("hard_ok", "constraints", "value", "gap", "predicted")})
        sys.exit(0 if r["hard_ok"] and not r["blind"] else 1)
    import inspect
    print(__doc__)
    for n, f in list(globals().items()):
        if inspect.isfunction(f) and not n.startswith("_") and n not in ("load", "rule", "breaker", "objective", "run_check", "single_source"): print(f"{n}{inspect.signature(f)}\n    {(f.__doc__ or '').strip().splitlines()[0] if f.__doc__ else ''}")
