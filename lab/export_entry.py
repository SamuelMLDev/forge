"""Puts the entry at the root of its own branch (ple-entry), which is what Kaggle needs. Never pushes to Kaggle.
usage: export_entry.py [ARTIFACTS_DIR]   then: git push origin ple-entry"""
import shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; g = lambda *a, cwd=ROOT: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
head = g("rev-parse", "HEAD"); assert not g("status", "--porcelain", "ple_entry"), "commit ple_entry first"
have = g("branch", "-a", "--list", "*ple-entry"); w = Path(tempfile.mkdtemp()) / "e"
if have: g("worktree", "add", "-B", "ple-entry", str(w), "origin/ple-entry" if "remotes/origin/ple-entry" in have else "ple-entry")
else: g("worktree", "add", "--orphan", "-b", "ple-entry", str(w))
for p in w.iterdir():
    if p.name != ".git": shutil.rmtree(p) if p.is_dir() else p.unlink()
for f in g("ls-files", "ple_entry").splitlines():
    t = w / Path(f).relative_to("ple_entry"); t.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT / f, t)
if len(sys.argv) > 1: shutil.copytree(sys.argv[1], w / "artifacts", dirs_exist_ok=True)
assert not list(w.rglob("trajectory.json")), "trajectories repeat the brief; leave them out"
g("add", "-A", cwd=w); g("-c", "user.name=SamuelMLDev", "-c", "user.email=SamuelMLDev@users.noreply.github.com", "commit", "-qm", f"Entry exported from main {head[:9]}", "--allow-empty", cwd=w)
print(g("rev-parse", "HEAD", cwd=w)); g("worktree", "remove", "--force", str(w))
