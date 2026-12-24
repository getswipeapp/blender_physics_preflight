# SPDX-License-Identifier: GPL-3.0-or-later
"""RPF-17 helper, run in a child Blender by run_tests.test_render_tests.

    blender -b --factory-startup -P tests/rpf17_child.py -- build <project dir>
    blender -b --factory-startup -P tests/rpf17_child.py -- session <project dir> <out.json>

Saves <project dir>/shot.blend: a small Cycles scene whose render output, a
compositor File Output node, an UNBAKED particle disk cache and a BAKED particle
disk cache all live inside the project folder, so a plain render writes into it.
Also saves nocam.blend (no camera: a real render error) and movie.blend (FFmpeg
output). Writes only inside <project dir>.
"""
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
P = ARGS[1]
# "" (an unbaked AND a baked disk cache), "clean" (baked only) or "gpucomp" (baked
# only, compositor left on Blender's default device: the GPU on 5.x)
VARIANT = os.environ.get("FS_R17_VARIANT", "")


def base(camera=True):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.device = "CPU"
    sc.render.resolution_x = sc.render.resolution_y = 32
    sc.render.resolution_percentage = 100
    sc.render.filepath = "//render/shot_"
    sc.frame_start, sc.frame_end = 1, 20
    if VARIANT != "gpucomp":
        try:
            # 5.x composites on the GPU by default; CI's Windows runners have none
            sc.render.compositor_device = "CPU"
        except Exception:
            pass
    if camera:
        cd = bpy.data.cameras.new("C")
        cam = bpy.data.objects.new("Cam", cd)
        sc.collection.objects.link(cam)
        cam.location = (0.0, -6.0, 2.0)
        cam.rotation_euler = (1.3, 0.0, 0.0)
        sc.camera = cam
    bpy.ops.mesh.primitive_plane_add(size=4)
    return sc


def emitter(name, z):
    bpy.ops.mesh.primitive_ico_sphere_add(location=(0.0, 0.0, z))
    ob = bpy.context.active_object
    ob.name = name
    ps = ob.modifiers.new("P", "PARTICLE_SYSTEM").particle_system
    ps.settings.count = 50
    ps.settings.frame_end = 5
    return ob, ps


def build():
    sc = base()
    live_ps = None if VARIANT else emitter("Live", 2.0)[1]
    baked, baked_ps = emitter("Baked", 3.0)
    if hasattr(sc, "compositing_node_group"):
        t = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
        sc.compositing_node_group = t
        t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        go = t.nodes.new("NodeGroupOutput")
        rl = t.nodes.new("CompositorNodeRLayers")
        fo = t.nodes.new("CompositorNodeOutputFile")
        fo.file_output_items.new("RGBA", "Image")
        fo.directory = "//comp_out/"
        t.links.new(rl.outputs[0], go.inputs[0])
        t.links.new(rl.outputs[0], fo.inputs["Image"])
    else:
        sc.use_nodes = True
        t = sc.node_tree
        go = next(n for n in t.nodes if n.type == "COMPOSITE")
        rl = next((n for n in t.nodes if n.type == "R_LAYERS"), None) or \
            t.nodes.new("CompositorNodeRLayers")
        fo = t.nodes.new("CompositorNodeOutputFile")
        fo.base_path = "//comp_out/"
        t.links.new(rl.outputs[0], go.inputs[0])
        t.links.new(rl.outputs[0], fo.inputs[0])
    path = os.path.join(P, "shot.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)     # disk caches need a saved file
    if live_ps is not None:
        live_ps.point_cache.use_disk_cache = True
    baked_ps.point_cache.use_disk_cache = True
    with bpy.context.temp_override(point_cache=baked_ps.point_cache):
        bpy.ops.ptcache.bake(bake=True)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()

    base(camera=False)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(P, "nocam.blend"))
    sc = base()
    ims = sc.render.image_settings
    if hasattr(ims, "media_type"):
        ims.media_type = "VIDEO"
    ims.file_format = "FFMPEG"
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(P, "movie.blend"))


def snapshot():
    import hashlib
    out = {}
    for root, dirs, files in os.walk(P):
        for f in files:
            p = os.path.join(root, f)
            with open(p, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            st = os.stat(p)
            out[os.path.relpath(p, P).replace(os.sep, "/")] = [st.st_size, h,
                                                               st.st_mtime_ns]
    return out


def pixels(path):
    img = bpy.data.images.load(path)
    px = [round(v, 4) for v in img.pixels[:]]
    bpy.data.images.remove(img)
    return px


def session(out_json):
    """Play the user's session: open the project, then run the test render from
    inside it, and record everything the parent asserts."""
    import json
    import subprocess
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from failsafe import test_render as tr, engine as fs_engine
    rec = {}
    fx = ["--factory-startup"]
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "shot.blend"))
    bpy.context.evaluated_depsgraph_get()
    before = snapshot()
    r = tr.run_test_render(frame=10, extra_args=fx, keep=True)
    after = snapshot()
    rec["main"] = {k: v for k, v in r.items() if k != "log"}
    rec["log"] = r.get("log")
    rec["unchanged"] = before == after
    rec["diff"] = sorted(k for k in set(before) | set(after)
                         if before.get(k) != after.get(k))[:10]
    folder = r.get("folder")
    if folder:
        f = os.path.join(folder, "out", "frame_.png")
        rec["test_pixels"] = pixels(f) if os.path.exists(f) else None
        import shutil
        shutil.rmtree(folder, ignore_errors=True)
    rec["estimate"] = tr.estimate_line(r, bpy.context.scene)
    # The original libraries.write crash fixture: a scene made with
    # bpy.data.scenes.new in THIS session (5.2.3 segfaulted copying it). The test
    # render must neither crash the session nor fail to copy it.
    dsc = bpy.data.scenes.new("DataAPI")
    dob = bpy.data.objects.new("DataAPIObj", bpy.data.meshes.new("DataAPIMesh"))
    dsc.collection.objects.link(dob)
    x = tr.run_test_render(frame=10)
    rec["dataapi"] = {"status": x.get("status"), "message": x.get("message"),
                      "alive": True}
    bpy.data.scenes.remove(dsc)
    for name, hook, fname in (("movie", "", "movie.blend"),
                              ("nocam", "", "nocam.blend"),
                              ("crash", "crash", "shot.blend"),
                              ("sleep", "sleep", "shot.blend")):
        bpy.ops.wm.open_mainfile(filepath=os.path.join(P, fname))
        x = tr.run_test_render(extra_args=fx, timeout=30, _test_hook=hook)
        rec[name] = {k: v for k, v in x.items() if k != "log"}
    # cancel: a running test render is stopped on request
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "shot.blend"))
    job = tr.start_test_render(extra_args=fx, timeout=120, _test_hook="sleep")
    import time
    time.sleep(2)
    if isinstance(job, dict):
        raise AssertionError("cancel control failed to start: %r; main: %r" % (job, rec))
    first = job.poll()
    rec["cancel"] = {"running_first": first is None,
                     "status": job.cancel()["status"]}
    # an unbaked cache with an External path: refused, nothing runs
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "nocam.blend"))
    bpy.ops.mesh.primitive_cube_add()
    ob = bpy.context.active_object
    pc = ob.modifiers.new("Ext", "PARTICLE_SYSTEM").particle_system.point_cache
    pc.use_external = True
    rec["external"] = tr.run_test_render(extra_args=fx)
    # opt-in: a scan never starts a process
    calls = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def trap(*a, **k):
        calls.append(a[:1])
        raise RuntimeError("a scan started a process")
    subprocess.run, subprocess.Popen = trap, trap
    try:
        res = fs_engine.run_all(bpy.context)
        rec["scan_calls"] = len(calls)
        rec["scan_results"] = len(res)
    finally:
        subprocess.run, subprocess.Popen = real_run, real_popen
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


def guarded(out_json):
    """The test render in a session whose project has an UNBAKED disk cache."""
    import json
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from failsafe import test_render as tr, scene_eval as se
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "shot.blend"))
    bpy.context.evaluated_depsgraph_get()
    # AUDIT-01 round 9: in a background session with unbaked disk caches the test
    # render refuses before any copy (an edit could be pending). First that
    # refusal; then, since this session was just brought up to date above, the
    # render itself is exercised with that one rule lifted, as before.
    b0 = snapshot()
    r_bg = tr.run_test_render(frame=10)
    b1 = snapshot()
    real = se.eval_block
    se.eval_block = lambda *a, **k: None
    try:
        r = tr.run_test_render(frame=10)
    finally:
        se.eval_block = real
    after = snapshot()
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump({"status": r.get("status"), "message": r.get("message"),
                   "unchanged": b0 == b1 == after,
                   "background": {"status": r_bg.get("status"),
                                  "message": (r_bg.get("message") or "")[:200]},
                   "diff": sorted(k for k in set(b0) | set(after)
                                  if b0.get(k) != after.get(k))[:6]}, fh)


def plain(out_json):
    """A plain render of frame 10 of shot.blend, as a user would run it."""
    import json
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "shot.blend"))
    sc = bpy.context.scene
    sc.frame_set(10)
    sc.render.filepath = os.path.join(P, "render", "shot_")
    bpy.ops.render.render(write_still=True)
    f = os.path.join(P, "render", "shot_.png")
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump({"pixels": pixels(f)}, fh)


def sec(out_json):
    """SEC-01 for the test render. Run WITHOUT --factory-startup, with
    BLENDER_USER_CONFIG pointing at preferences that have auto-run ON. The session
    opens the project with scripts off, then arms it in memory: a registered text
    block and a Python driver, each touching <FS_MK>.text / .drv when it runs."""
    import json
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from failsafe import test_render as tr
    rec = {"autorun_pref": bpy.context.preferences.filepaths.use_scripts_auto_execute}
    bpy.ops.wm.open_mainfile(filepath=os.path.join(P, "shot.blend"),
                             use_scripts=False)
    t = bpy.data.texts.new("fs_sec_payload.py")
    # Each payload also PRINTS a marker: under AUDIT-01 the test render is
    # contained, so its touch() outside the throwaway folder is refused; the print
    # lands in the render's own log, which is read below before cleanup.
    t.write("import os, pathlib\nprint('FS_SEC_' + 'TEXT_RAN', flush=True)\n"
            "_m = os.environ.get('FS_MK')\n"
            "if _m:\n    try:\n        pathlib.Path(_m + '.text').touch()\n"
            "    except OSError:\n        pass\n")
    t.use_module = True
    ob = bpy.data.objects["Cam"]
    d = ob.driver_add("location", 0).driver
    d.type = "SCRIPTED"
    # The marker is built at run time: Blender echoes a BLOCKED driver's expression
    # text in its log, so a literal marker would show up even when nothing ran.
    d.expression = ("print('FS_SEC_' + 'DRV_RAN', flush=True) or 0.0")
    # The product consumes only saved bytes. Put the live fixture in a separate
    # saved project, then load it with scripts off. The positive control is
    # confined to this fixture harness, with no product auto-run switch.
    armed = os.path.join(os.path.dirname(out_json), "armed.blend")
    bpy.ops.wm.save_as_mainfile(filepath=armed, copy=True)
    bpy.ops.wm.open_mainfile(filepath=armed, use_scripts=False)
    logs = []
    from failsafe import protect as _pr
    real_rm = _pr.rmtree_force

    def keep_log(path, *a, **k):
        try:
            with open(os.path.join(path, "child.log"), "rb") as fh:
                logs.append(fh.read().decode("utf-8", "replace"))
        except OSError:
            pass
        return real_rm(path, *a, **k)
    _pr.rmtree_force = keep_log
    for name, allow in (("control", True), ("product", False)):
        del logs[:]
        mk = os.path.join(os.path.dirname(out_json), "mk_" + name)
        os.environ["FS_MK"] = mk
        try:
            if allow:
                import subprocess
                ctrl = subprocess.run([bpy.app.binary_path, "-b", "-y", armed],
                                      capture_output=True, timeout=120)
                logs.append(ctrl.stdout.decode("utf-8", "replace"))
                r = {"status": "fixture control"}
            else:
                r = tr.run_test_render(frame=1)
        except Exception as exc:
            r = {"status": "error", "message": "%s: %s" % (type(exc).__name__, exc)}
        log = "\n".join(logs)
        rec[name] = {"status": r.get("status"),
                     "text": os.path.exists(mk + ".text") or "FS_SEC_TEXT_RAN" in log,
                     "driver": os.path.exists(mk + ".drv") or "FS_SEC_DRV_RAN" in log,
                     "log_seen": bool(logs),
                     "scripts_blocked": r.get("scripts_blocked"),
                     "message": r.get("message")}
    _pr.rmtree_force = real_rm
    os.environ.pop("FS_MK", None)
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


if ARGS[0] == "build":
    build()
elif ARGS[0] == "session":
    session(ARGS[2])
elif ARGS[0] == "plain":
    plain(ARGS[2])
elif ARGS[0] == "sec":
    sec(ARGS[2])
elif ARGS[0] == "guarded":
    guarded(ARGS[2])
