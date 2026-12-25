"""Run-time services: logging, resource monitor, budgets, checkpoints, offline guard."""
from __future__ import annotations
import hashlib, json, os, socket, threading, time
from pathlib import Path
import psutil


class BudgetExceeded(RuntimeError):
    pass


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class Log:
    def __init__(self, path: Path, quiet=False):
        self.path, self.quiet, self.t0 = Path(path), quiet, time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def __call__(self, event: str, **kw):
        rec = {"t": round(time.time() - self.t0, 3), "event": event, **kw}
        with self._lock, open(self.path, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        if not self.quiet and event != "resources":
            print(f"[{rec['t']:8.1f}s] {event} " + " ".join(f"{k}={v}" for k, v in kw.items())[:200], flush=True)


class Monitor(threading.Thread):
    """Samples this process and its children; the engine reads `pressure()` to shrink work before the cap is hit."""

    def __init__(self, log: Log, mem_limit_mb: int, period=0.5):
        super().__init__(daemon=True)
        self.log, self.limit, self.period = log, mem_limit_mb, period
        self.peak = self.now = 0.0
        self._halt = threading.Event()

    def sample(self):
        p = psutil.Process()
        tot = 0
        for q in [p] + p.children(recursive=True):
            try:
                tot += q.memory_info().rss
            except psutil.Error:
                pass
        self.now = tot / 1e6
        self.peak = max(self.peak, self.now)

    def run(self):
        k = 0
        while not self._halt.wait(self.period):
            self.sample()
            k += 1
            if k % 20 == 0:
                self.log("resources", rss_mb=round(self.now), peak_mb=round(self.peak), cpu_s=round(sum(psutil.Process().cpu_times()[:4]), 1))

    def pressure(self) -> float:
        self.sample()
        return self.now / self.limit

    def stop(self):
        self._halt.set()
        self.sample()


class Budget:
    def __init__(self, seconds: float):
        self.t0, self.seconds = time.time(), seconds

    @property
    def left(self): return self.seconds - (time.time() - self.t0)

    def check(self):
        if self.left <= 0:
            raise BudgetExceeded("time budget used up")


class Checkpoints:
    """One JSON file per finished step, keyed by a hash of its inputs. Old versions are kept so a step can be reversed."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def get(self, step: str, key: str):
        f = self.root / f"{step}.{key[:16]}.json"
        if not f.exists():
            return None
        try:
            d = json.loads(f.read_text())
            return d["state"] if d["sha"] == digest(d["state"]) else None   # a damaged checkpoint is ignored, not trusted
        except (ValueError, KeyError):
            return None

    def put(self, step: str, key: str, state):
        state = json.loads(json.dumps(state, default=str))
        f = self.root / f"{step}.{key[:16]}.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sha": digest(state), "state": state}))
        os.replace(tmp, f)
        return state


_real_connect = socket.socket.connect


def offline_guard(allow: set[str]):
    """Refuse every outbound connection except the configured model endpoint. Containers should also use --network none."""
    def connect(self, addr):
        host = addr[0] if isinstance(addr, tuple) else "unix"
        if host != "unix" and host not in allow:
            raise PermissionError(f"network access blocked by FORGE: {host}")
        return _real_connect(self, addr)
    socket.socket.connect = connect


def release_guard():
    socket.socket.connect = _real_connect
