# AUDIT-01 containment experiment (TEMP, experiment branch only). Runs INSIDE a
# Blender child that the driver started inside a sandbox (or without one, as the
# control). Reads its config from the JSON path after "--".
#
#   blender -b --factory-startup -Y -P contain_probe.py -- <config.json>
#
# Records: the denial matrix in the child and in a grandchild process, the positive
# controls inside the mirror, and whether Blender can still do its work (E1):
# evaluate a frame, save a copy, pre-read it, render one Cycles CPU frame.
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback

import bpy

cfg = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contain_ops  # noqa: E402

M = cfg["mirror"]
OUT = cfg["out"]
res = {"version": list(bpy.app.version[:3]), "platform": sys.platform,
       "executable": sys.executable, "tmp": tempfile.gettempdir(), "stages": {}}


def save():
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)


def stage(name, fn):
    t = time.time()
    try:
        res["stages"][name] = {"ok": True, "value": fn()}
    except Exception as exc:
        res["stages"][name] = {"ok": False, "error": "%s: %s" % (
            type(exc).__name__, str(exc)[:300]), "tb": traceback.format_exc()[-600:]}
    res["stages"][name]["seconds"] = round(time.time() - t, 3)
    save()


save()
os.makedirs(os.path.join(M, "out_c"), exist_ok=True)
os.makedirs(os.path.join(M, "out_pc"), exist_ok=True)
stage("child_canary", lambda: contain_ops.run_ops(cfg["canary_child"],
                                                  os.path.join(M, "out_c")))
stage("child_positive", lambda: contain_ops.run_ops(cfg["pos_child"],
                                                    os.path.join(M, "out_pc")))


def grand(target, tag):
    o = os.path.join(M, "g_%s.json" % tag)
    outside = os.path.join(M, "out_g_%s" % tag)
    os.makedirs(outside, exist_ok=True)
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "contain_ops.py"),
                        target, o, outside], capture_output=True, timeout=300)
    r = {"returncode": p.returncode,
         "stderr": (p.stderr or b"").decode("utf-8", "replace")[-400:]}
    if os.path.exists(o):
        r["ops"] = json.load(open(o, encoding="utf-8"))
    return r


stage("grandchild_canary", lambda: grand(cfg["canary_grand"], "canary"))
stage("grandchild_positive", lambda: grand(cfg["pos_grand"], "positive"))


def tmp_write():
    fd, p = tempfile.mkstemp()
    os.write(fd, b"x")
    os.close(fd)
    os.remove(p)
    return p


stage("tempfile_write", tmp_write)


def evaluate():
    sc = bpy.context.scene
    sc.frame_set(2)
    dg = bpy.context.evaluated_depsgraph_get()
    return {"objects": len([o for o in dg.objects]), "frame": sc.frame_current}


stage("evaluate", evaluate)
blend = os.path.join(M, "scene_copy.blend")
stage("save_copy", lambda: bool(bpy.ops.wm.save_as_mainfile(filepath=blend, copy=True))
      and os.path.getsize(blend))


def preread():
    with bpy.data.libraries.load(blend, link=False) as (src, dst):
        names = list(src.objects)
    return names


stage("preread", preread)


def render():
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 4
    sc.render.resolution_x, sc.render.resolution_y = 64, 48
    sc.render.resolution_percentage = 100
    out = os.path.join(M, "frame.png")
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)
    return os.path.getsize(out)


stage("render", render)
res["done"] = True
save()
