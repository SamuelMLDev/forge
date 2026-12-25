"""3-D finite element check of a CAD solid. Runs as its own process so a crash or memory limit cannot take the engine down.
usage: python -m forge.solvers.fea job.json out.json"""
from __future__ import annotations
import json, sys, tempfile, time
from pathlib import Path


def solve(step: str, job: dict, size: float) -> dict:
    import gmsh, numpy as np
    from scipy.sparse import diags
    from scipy.sparse.linalg import cg
    from skfem import Basis, BilinearForm, ElementTetP2, ElementVector, LinearForm, MeshTet
    from skfem.helpers import ddot, eye, sym_grad, trace
    gmsh.initialize([], False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 2)
    gmsh.model.occ.importShapes(step)
    gmsh.model.occ.synchronize()
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    gmsh.option.setNumber("Mesh.MeshSizeMin", size * .5)
    gmsh.model.mesh.generate(3)
    tag, xyz, _ = gmsh.model.mesh.getNodes()
    _, tets = gmsh.model.mesh.getElementsByType(4)
    gmsh.finalize()
    idx = np.zeros(int(tag.max()) + 1, int)
    idx[tag.astype(int)] = np.arange(len(tag))
    T = idx[tets.astype(int)].reshape(-1, 4)
    used, inv = np.unique(T, return_inverse=True)
    mesh = MeshTet(xyz.reshape(-1, 3)[used].T / 1e3, inv.reshape(-1, 4).T)
    L, b, t, E, nu = job["L"], job["b"], job["t"], job["E"], job["nu"]
    lam, mu = E * nu / (1 + nu) / (1 - 2 * nu), E / 2 / (1 + nu)
    B = Basis(mesh, ElementVector(ElementTetP2()), intorder=2)
    n = B.N
    if n > job.get("max_dofs", 90000):
        raise MemoryError(f"{n} unknowns is over the limit")

    @BilinearForm
    def a(u, v, w):
        e = sym_grad(u)
        return ddot(lam * eye(trace(e), 3) + 2 * mu * e, sym_grad(v))
    K = a.assemble(B)
    tip = B.boundary(mesh.facets_satisfying(lambda x: abs(x[0] - L) < 1e-9))
    f = LinearForm(lambda v, w: -job["F"] / (b * t) * v[1]).assemble(tip)
    f = f + LinearForm(lambda v, w: -job["density"] * 9.81 * v[1]).assemble(B)
    X = B.doflocs
    fixed = np.where(X[0] < 1e-9)[0]
    free = np.setdiff1d(np.arange(n), fixed)
    A = K[free][:, free].tocsr()
    it = [0]
    u = np.zeros(n)
    u[free], info = cg(A, f[free], rtol=1e-9, maxiter=30000, M=diags(1 / A.diagonal()), callback=lambda _: it.__setitem__(0, it[0] + 1))
    if info:
        raise ArithmeticError("the equation solver did not converge")
    # displacement averaged over the tip, stress sampled at mid length (away from the clamp) and scaled to the root
    ty = np.where((abs(X[0] - L) < 1e-9))[0]
    comp = B.split_indices() if False else None
    vy = np.intersect1d(ty, np.concatenate([B.nodal_dofs[1], B.edge_dofs[1]]))
    g = B.interpolate(u).grad
    e = .5 * (g + np.swapaxes(g, 0, 1))
    sxx = lam * np.trace(e, axis1=0, axis2=1) + 2 * mu * e[0, 0] if False else lam * (e[0, 0] + e[1, 1] + e[2, 2]) + 2 * mu * e[0, 0]
    q = np.asarray(B.global_coordinates())
    m = (abs(q[0] - L / 2) < .12 * L)
    y, xx, s = q[1][m] - t / 2, q[0][m], sxx[m]
    w = np.asarray(B.dx)[m]
    M_ratio = float((s * y * w).sum() / (y * y * (L - xx) * w).sum())   # least squares slope of stress with y and lever arm
    R = float(-(K @ u - f)[np.intersect1d(fixed, np.concatenate([B.nodal_dofs[1], B.edge_dofs[1]]))].sum())
    W = job["F"] + job["density"] * 9.81 * L * b * t
    return dict(dofs=int(n), elements=int(mesh.t.shape[1]), iterations=it[0], deflection=float(-u[vy].mean()), nominal_stress=abs(M_ratio) * L * t / 2,
                force_balance=abs(abs(R) - W) / W, energy=float(.5 * u @ K @ u))


def main(jf, of):
    job = json.loads(Path(jf).read_text())
    t0, runs = time.time(), []
    for k in (job["size"], job["size"] * .62):
        runs.append(solve(job["step"], job, k))
    d = [r["deflection"] for r in runs]
    Path(of).write_text(json.dumps(dict(runs=runs, mesh_change=abs(d[1] - d[0]) / abs(d[1]), seconds=round(time.time() - t0, 1))))


if __name__ == "__main__":
    main(*sys.argv[1:3])
