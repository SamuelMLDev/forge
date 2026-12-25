"""Collects the numbers-only results of finished lab runs from the public job annotations into lab/results/*.jsonl.
usage: collect.py RUN_ID..."""
import json, sys, urllib.request
from pathlib import Path
API = "https://api.github.com/repos/SamuelMLDev/forge"; OUT = Path(__file__).parent / "results"; OUT.mkdir(exist_ok=True)
get = lambda u: json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"accept": "application/vnd.github+json"})))
for run in sys.argv[1:]:
    for j in get(f"{API}/actions/runs/{run}/jobs?per_page=100")["jobs"]:
        if j["status"] != "completed" or j["name"] == "plan": continue
        for a in get(f"{API}/check-runs/{j['id']}/annotations"):
            for tag, name in (("LAB ", "official"), ("GEN ", "generated")):
                if not a["message"].startswith(tag): continue
                r = dict(json.loads(a["message"][4:]), run=run); f = OUT / f"{name}.jsonl"; old = f.read_text().splitlines() if f.exists() else []
                line = json.dumps(r, sort_keys=True)
                if line not in old: f.write_text("\n".join([*old, line]) + "\n")
for f in sorted(OUT.glob("*.jsonl")): print(f.name, len(f.read_text().splitlines()))
