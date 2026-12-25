"""Beam and frame analysis written twice, by different methods, so the two can check each other."""
from __future__ import annotations
from functools import lru_cache
import numpy as np

SUPPORTS = {"simply supported": ((1, 0), (1, 0)), "cantilever": ((1, 1), (0, 0)), "fixed-fixed": ((1, 1), (1, 1)), "propped cantilever": ((1, 1), (1, 0))}


@lru_cache(maxsize=20000)
def beam_fe(L, support, w, P, a, n=24):
    """Direct stiffness method, EI = 1. Returns peak |M|, |V|, |v| and end reactions."""
    xs = np.unique(np.round(np.append(np.linspace(0, L, n + 1), min(max(a, 0), L)), 12))
    m = len(xs)
    K, F = np.zeros((2 * m, 2 * m)), np.zeros(2 * m)
    for i in range(m - 1):
        h = xs[i + 1] - xs[i]
        k = np.array([[12, 6*h, -12, 6*h], [6*h, 4*h*h, -6*h, 2*h*h], [-12, -6*h, 12, -6*h], [6*h, 2*h*h, -6*h, 4*h*h]]) / h**3
        s = slice(2 * i, 2 * i + 4)
        K[s, s] += k
        F[s] -= np.array([w*h/2, w*h*h/12, w*h/2, -w*h*h/12])
    F[2 * int(np.argmin(abs(xs - a)))] -= P
    (v0, t0), (v1, t1) = SUPPORTS[support]
    fixed = [d for d, f in ((0, v0), (1, t0), (2*m-2, v1), (2*m-1, t1)) if f]
    free = np.setdiff1d(np.arange(2 * m), fixed)
    u = np.zeros(2 * m)
    u[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
    R = K @ u - F
    # end forces per element, then the exact interior moment peak
    M = V = 0.0
    for i in range(m - 1):
        h = xs[i + 1] - xs[i]
        k = np.array([[12, 6*h, -12, 6*h], [6*h, 4*h*h, -6*h, 2*h*h], [-12, -6*h, 12, -6*h], [6*h, 2*h*h, -6*h, 4*h*h]]) / h**3
        f = k @ u[2*i:2*i+4] + np.array([w*h/2, w*h*h/12, w*h/2, -w*h*h/12])
        V = max(V, abs(f[0]), abs(f[2]))
        M = max(M, abs(f[1]), abs(f[3]))
        if w and 0 < f[0] / w < h:
            M = max(M, abs(-f[1] + f[0]**2 / (2 * w)))
    return float(M), float(V), float(abs(u[::2]).max()), float(R[0]) if v0 else 0.0, float(R[2*m-2]) if v1 else 0.0


@lru_cache(maxsize=5000)
def beam_shooting(L, support, w, P, a, n=4000):
    """Second method: integrate the beam equation from the left and solve for the unknown starting values."""
    x = np.linspace(0, L, n + 1)
    ap = min(max(a, 0), L)

    def march(v0, t0, M0, V0, load):
        """closed-form integration of EI v'''' = -w with a point load at a"""
        mac = np.clip(x - ap, 0, None)
        q, p = (w, P) if load else (0.0, 0.0)
        V = V0 - q * x - p * (x >= ap)
        M = M0 + V0 * x - q * x**2 / 2 - p * mac
        t = t0 + M0 * x + V0 * x**2 / 2 - q * x**3 / 6 - p * mac**2 / 2
        v = v0 + t0 * x + M0 * x**2 / 2 + V0 * x**3 / 6 - q * x**4 / 24 - p * mac**3 / 6
        return v, t, M, V
    (vl, tl), (vr, tr) = SUPPORTS[support]
    unknown = [0 if not vl else 3, 1 if not tl else 2]                 # of v,theta,M,V at the left
    ends = [0 if vr else 3, 1 if tr else 2]                             # quantity that must vanish at the right
    base = march(0, 0, 0, 0, True)
    A, b = np.zeros((2, 2)), np.zeros(2)
    tip = lambda s, k: (s[k][-1] if k != 3 or ap < L or not P else s[3][-1])
    for j, uu in enumerate(unknown):
        s = march(*[float(k == uu) for k in range(4)], False)
        for i, e in enumerate(ends):
            A[i, j] = tip(s, e)
    for i, e in enumerate(ends):
        b[i] = -tip(base, e)
    c = np.linalg.solve(A, b)
    st = [0.0] * 4
    for u, val in zip(unknown, c):
        st[u] = val
    v, t, M, V = march(*st, True)
    Vj = [abs(st[3]), abs(V).max(), abs(st[3] - w * ap)]
    return float(abs(M).max()), float(max(Vj)), float(abs(v).max())


def frame(nodes, members, supports, loads, udls=None):
    """2-D frame by direct stiffness. nodes[(x,y)], members[(i,j,E,A,I,pinned)], supports{n:(ux,uy,rz)}, loads{n:(Fx,Fy,M)}."""
    n = len(nodes)
    K, F = np.zeros((3 * n, 3 * n)), np.zeros(3 * n)
    T_all = []
    for q, (i, j, E, A, I, pin) in enumerate(members):
        d = np.subtract(nodes[j], nodes[i])
        L = float(np.hypot(*d))
        c, s = d / L
        T = np.zeros((6, 6))
        T[:3, :3] = T[3:, 3:] = [[c, s, 0], [-s, c, 0], [0, 0, 1]]
        k = np.zeros((6, 6))
        k[np.ix_([0, 3], [0, 3])] = E * A / L * np.array([[1, -1], [-1, 1]])
        f0 = np.zeros(6)
        if not pin:
            k[np.ix_([1, 2, 4, 5], [1, 2, 4, 5])] = E * I / L**3 * np.array([[12, 6*L, -12, 6*L], [6*L, 4*L*L, -6*L, 2*L*L], [-12, -6*L, 12, -6*L], [6*L, 2*L*L, -6*L, 4*L*L]])
            w = (udls or {}).get(q, 0.0)                                # load per length, global -y
            wl, wa = w * c, w * s
            f0 = np.array([wa*L/2, wl*L/2, wl*L*L/12, wa*L/2, wl*L/2, -wl*L*L/12])
        dof = [3*i, 3*i+1, 3*i+2, 3*j, 3*j+1, 3*j+2]
        K[np.ix_(dof, dof)] += T.T @ k @ T
        F[dof] -= T.T @ f0
        T_all.append((dof, T, k, f0, L))
    for m, f in loads.items():
        F[3*m:3*m+3] += f
    fixed = {3*m+d for m, r in supports.items() for d in range(3) if r[d]}
    fixed |= {d for d in range(3 * n) if K[d, d] == 0}                  # rotations at nodes where only pinned bars meet
    free = [d for d in range(3 * n) if d not in fixed]
    Kf = K[np.ix_(free, free)]
    if np.linalg.cond(Kf) > 1e14:
        raise ValueError("the structure is a mechanism (it can move without resistance)")
    u = np.zeros(3 * n)
    u[free] = np.linalg.solve(Kf, F[free])
    forces = [k @ T @ u[dof] + f0 for dof, T, k, f0, _ in T_all]
    return dict(u=u.reshape(-1, 3), member=np.array(forces), reactions=(K @ u - F).reshape(-1, 3), cond=float(np.linalg.cond(Kf)))


def truss_joints(nodes, bars, supports, loads):
    """Second method for trusses: joint equilibrium only, no stiffness. Works when the truss is statically determinate."""
    n, react = len(nodes), [(m, d) for m, r in supports.items() for d in range(2) if r[d]]
    if len(bars) + len(react) != 2 * n:
        raise ValueError("not statically determinate")
    A, b = np.zeros((2 * n, 2 * n)), np.zeros(2 * n)
    for q, (i, j) in enumerate(bars):
        d = np.subtract(nodes[j], nodes[i])
        d = d / np.hypot(*d)
        A[2*i:2*i+2, q], A[2*j:2*j+2, q] = d, -d
    for q, (m, d) in enumerate(react):
        A[2*m+d, len(bars)+q] = 1
    for m, f in loads.items():
        b[2*m:2*m+2] -= f[:2]
    return np.linalg.solve(A, b)[:len(bars)]
