# AUDIT-01 round two (TEMP): the runtime protection probe. Runs with Blender's bundled
# Python INSIDE the sandbox:  python -I contain2_probe.py <canary_dir> <copy_dir> <out>
# Tries the op matrix on <canary_dir>/a (here) and <canary_dir>/b (in a grandchild),
# and on <copy_dir>/pa, /pb as the positive control.
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contain_ops
can, wd, out = sys.argv[1], sys.argv[2], sys.argv[3]
if len(sys.argv) > 4:  # grandchild
    json.dump(contain_ops.run_ops(can, None), open(out, "w"))
    sys.exit(0)
r = {"outside": contain_ops.run_ops(os.path.join(can, "a"), None),
     "inside": contain_ops.run_ops(os.path.join(wd, "pa"), None)}
for key, target in (("grand_outside", os.path.join(can, "b")),
                    ("grand_inside", os.path.join(wd, "pb"))):
    o = os.path.join(wd, key + ".json")
    p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), target, wd, o, "g"],
                       capture_output=True, timeout=60)
    r[key] = json.load(open(o)) if os.path.exists(o) else {"_error": p.stderr.decode(
        "utf-8", "replace")[-300:]}
json.dump(r, open(out, "w"))
