"""Blind route check: copy each file to a random extension-less name, route by content only, reveal and score afterwards.

usage: python scripts/blind_route_check.py GROUND_TRUTH.json
GROUND_TRUTH.json maps a path relative to $HOME to [source, shape, gate_outcome] and must be written BEFORE the run.
Keep it outside the repo when the files are customer bills."""
import json, os, secrets, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.registry import SIGNATURES, ROUTES
from core.route.gate import route
from core.paths import safe_path
truth = json.load(open(safe_path(sys.argv[1]))); truth.pop("_note", None)
blind = Path(tempfile.mkdtemp())
mapping = {}
for rel in truth:
    src = Path.home() / rel
    if not src.exists(): print("missing", rel); continue
    name = secrets.token_hex(6)
    shutil.copyfile(src, blind / name); mapping[name] = rel
results = {}
for name in sorted(mapping):                  # the router sees only the random, extension-less path
    r = route(blind / name, SIGNATURES, ROUTES)
    results[name] = (r.sniff.source_cloud, r.sniff.shape, r.gate.outcome.value, r.sniff.confidence.value,
                     r.sniff.input_format.value, r.sniff.evidence)
print(f"{'blind id':14s} {'format':8s} {'source':8s} {'shape':18s} {'gate':18s} {'conf':7s}")
for n, (s, sh, g, c, f, ev) in results.items():
    print(f"{n:14s} {f:8s} {s:8s} {str(sh):18s} {g:18s} {c:7s}")
print("\n=== REVEAL AND SCORE ===")
ok = 0
for n, rel in sorted(mapping.items(), key=lambda kv: kv[1]):
    s, sh, g, c, f, ev = results[n]
    exp = tuple(truth[rel]); got = (s, sh, g)
    good = got == exp; ok += good
    print(("PASS " if good else "FAIL ") + f"{Path(rel).name[:52]:52s} got={got}" + ("" if good else f" expected={exp}"))
print(f"\n{ok}/{len(mapping)} identified exactly")
shutil.rmtree(blind)
