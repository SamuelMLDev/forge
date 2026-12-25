"""How often does the harness find the output paths by code? Compares with the deliverables in the kit's public dev_set.yaml. Prints counts only."""
import os, re, shutil, sys, yaml
from huggingface_hub import snapshot_download
sys.path.insert(0, "ple_entry"); from harness.controller import deliverable_paths
d = yaml.safe_load(open("/tmp/ple/eval/dev_set.yaml")); p = snapshot_download(d["tasks_repo"], repo_type="dataset", revision=d["tasks_revision"], allow_patterns=["tasks/*/instruction.md"], local_dir="/tmp/b", token=os.environ["HF_TOKEN"]); out = []
for t in d["tasks"]:
    b = open(f"/tmp/b/tasks/{t['id']}/instruction.md").read(); f = deliverable_paths(b); want = t["deliverables"]
    hit = sum(any(x == w or (w.endswith("/") and x.startswith(w)) for x in f) for w in want); literal = sum(w in b or (w.rsplit("/", 1)[-1] in b and w.rsplit("/", 1)[0] in b) for w in want)
    out.append(f"{t['id']}: found {len(f)}, matching {hit} of {len(want)}, written out in the brief {literal}, extra {sum(not any(x == w or (w.endswith('/') and x.startswith(w)) for w in want) for x in f)}")
shutil.rmtree("/tmp/b")
for i in range(0, 29, 10): print("::notice::" + "%0A".join(out[i:i+10]))
