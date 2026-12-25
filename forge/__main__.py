"""Command line. Exit codes: 0 pass, 1 fail, 2 blocked, 3 pass with gaps, 4 usage or internal error."""
import argparse, json, os, sys
os.environ.setdefault("OMP_NUM_THREADS", "2"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "2"); os.environ.setdefault("MPLCONFIGDIR", "/tmp/forge-mpl")
CODES = {"PASS": 0, "FAIL": 1, "BLOCKED": 2, "PASS WITH GAPS": 3}


def main(argv=None):
    a = argparse.ArgumentParser(prog="forge", description="Autonomous, self-checking engineering design")
    s = a.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("run", help="solve a task file or folder")
    r.add_argument("task"); r.add_argument("-o", "--out", default="output"); r.add_argument("--config"); r.add_argument("--time-limit", type=float, dest="time_limit_s"); r.add_argument("--memory-mb", type=int, dest="memory_limit_mb")
    r.add_argument("--learn", action="store_true", default=None, help="keep validated tools from this task (only for work you are allowed to learn from)"); r.add_argument("--no-3d", action="store_false", default=None, dest="simulate_3d"); r.add_argument("--quiet", action="store_true")
    c = s.add_parser("recheck", help="recompute a proof certificate"); c.add_argument("certificate")
    s.add_parser("models", help="list built-in design models")
    n = a.parse_args(argv)
    if n.cmd == "run":
        from forge.orchestrator import Forge, load_config
        if not os.path.exists(n.task): print(f"No such file or folder: {n.task}", file=sys.stderr); return 4
        cfg = load_config(n.config, **{k: getattr(n, k) for k in ("time_limit_s", "memory_limit_mb", "learn", "simulate_3d")})
        r = Forge(cfg, n.quiet).run(n.task, n.out)
        print(f"\n{r['status']}")
        for i in r["items"]: print(f"  {i['id']} {i['title']}: {i['status']} - {i['design_text']}" + (f"\n     {i['reason']}" if i.get("reason") else "") + "".join(f"\n     {q}" for q in i.get("needs", [])))
        print(f"Files are in {n.out}")
        return CODES[r["status"]]
    if n.cmd == "recheck":
        from forge.verify.checks import recheck
        p = recheck(n.certificate)
        print("\n".join(p) or "The certificate holds.")
        return int(any(not q.startswith("note:") for q in p))
    from forge.solvers.registry import MODELS
    for m in MODELS.values(): print(f"{m.name:16s} {m.discipline:11s} {m.title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
