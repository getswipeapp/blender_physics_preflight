# SPDX-License-Identifier: GPL-3.0-or-later
"""Project-write audit helper (rev 31), run in child Blenders by
run_tests.project_write_audit_tests.

    blender -b --factory-startup -P tests/audit_child.py -- build <project dir>
    blender -b --factory-startup -P tests/audit_child.py -- exp <project dir> <op> <out.json>
    blender -b --factory-startup -P tests/audit_child.py -- crash <dir> <variant> <out.json>

``build`` saves <project dir>/multi.blend: an open scene 'Shot' with an UNBAKED and
a BAKED particle disk cache (inside the project folder), a compositor File Output,
and a second scene 'Sim' built through the DATA API holding an animated collision
object, so a scan has to evaluate a scene that is not open (PHYS-04a).

``exp`` plays a session: it snapshots the project folder (size, SHA-256, mtime of
every file) before opening the file, after opening it (scripts off), after building
its depsgraph, and after ``op``; it records what changed at each step.

``crash`` builds a data-API scene in memory and calls bpy.data.libraries.write on
it; the parent reads the exit code (a crash only takes this child down).
"""
import hashlib
import json
import os
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def snapshot(p):
    out = {}
    for root, _dirs, files in os.walk(p):
        for f in files:
            fp = os.path.join(root, f)
            with open(fp, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            st = os.stat(fp)
            out[os.path.relpath(fp, p).replace(os.sep, "/")] = (st.st_size, h,
                                                                st.st_mtime_ns)
    return out


def diff(a, b):
    """{file: added | removed | content | mtime}"""
    d = {}
    for k in sorted(set(a) | set(b)):
        if k not in a:
            d[k] = "added"
        elif k not in b:
            d[k] = "removed"
        elif a[k][1] != b[k][1]:
            d[k] = "content"
        elif a[k][2] != b[k][2]:
            d[k] = "mtime"
    return d


def build(p):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.name = "Shot"
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.device = "CPU"
    sc.render.resolution_x = sc.render.resolution_y = 32
    sc.render.resolution_percentage = 100
    sc.render.filepath = "//render/shot_"
    sc.frame_start, sc.frame_end = 1, 20
    try:
        sc.render.compositor_device = "CPU"
    except Exception:
        pass
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = (0.0, -6.0, 2.0)
    cam.rotation_euler = (1.3, 0.0, 0.0)
    sc.camera = cam
    bpy.ops.mesh.primitive_plane_add(size=4)
    caches = []
    for name, z in (("Live", 2.0), ("Baked", 3.0)):
        bpy.ops.mesh.primitive_ico_sphere_add(location=(0.0, 0.0, z))
        ob = bpy.context.active_object
        ob.name = name
        ps = ob.modifiers.new("P", "PARTICLE_SYSTEM").particle_system
        ps.settings.count = 50
        ps.settings.frame_end = 5
        caches.append(ps)
    # a second scene built through the DATA API, with an animated physics object
    sim = bpy.data.scenes.new("Sim")
    me = bpy.data.meshes.new("AnimMesh")
    me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [],
                   [(0, 1, 2, 3)])
    anim = bpy.data.objects.new("Anim", me)
    sim.collection.objects.link(anim)
    anim.modifiers.new("Col", "COLLISION")
    anim.location = (0.0, 0.0, 0.0)
    anim.keyframe_insert("location", frame=1)
    anim.location = (0.0, 0.0, 5.0)
    anim.keyframe_insert("location", frame=20)
    path = os.path.join(p, "multi.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)        # disk caches need a saved file
    caches[0].point_cache.use_disk_cache = True
    caches[1].point_cache.use_disk_cache = True
    with bpy.context.temp_override(point_cache=caches[1].point_cache):
        bpy.ops.ptcache.bake(bake=True)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()
    bak = path + "1"
    if os.path.exists(bak):
        os.remove(bak)


def build_played(p):
    """An unbaked disk cache filled the way a user fills it: Disk Cache on, then
    play frames 1-20, back to frame 1, save."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 20
    bpy.ops.mesh.primitive_ico_sphere_add()
    ob = bpy.context.active_object
    ob.name = "Live"
    ps = ob.modifiers.new("P", "PARTICLE_SYSTEM").particle_system
    ps.settings.count = 50
    ps.settings.frame_end = 5
    path = os.path.join(p, "played.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    ps.point_cache.use_disk_cache = True
    for f in range(1, 21):
        sc.frame_set(f)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()
    bak = path + "1"
    if os.path.exists(bak):
        os.remove(bak)


def exp_played(p, out_json):
    s0 = snapshot(p)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(p, "played.blend"), load_ui=False,
                             use_scripts=False)
    rec = {"files_before": len(s0), "open": diff(s0, snapshot(p))}
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


def exp(p, op, out_json):
    rec = {"op": op, "version": list(bpy.app.version[:3])}
    s0 = snapshot(p)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(p, "multi.blend"), load_ui=False,
                             use_scripts=False)
    s1 = snapshot(p)
    rec["open"] = diff(s0, s1)
    bpy.context.evaluated_depsgraph_get()
    s2 = snapshot(p)
    rec["eval"] = diff(s1, s2)
    try:
        if op == "none":
            pass
        elif op == "write_snapshot":
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(out_json),
                                                   "snap.blend"), copy=True,
                                relative_remap=True, compress=False, check_existing=False)
        elif op == "libraries_write":
            bpy.data.libraries.write(os.path.join(os.path.dirname(out_json),
                                                  "lib.blend"),
                                     set(bpy.data.scenes), path_remap="ABSOLUTE")
        elif op == "run_all":
            from failsafe import engine, scene_eval
            calls = []
            real = scene_eval.evaluate

            def wrapped(*a, **k):
                calls.append(1)
                return real(*a, **k)
            scene_eval.evaluate = wrapped
            try:
                res = engine.run_all(bpy.context)
            finally:
                scene_eval.evaluate = real
            rec["evaluate_calls"] = len(calls)
            rec["results"] = len(res)
        elif op == "cli_json":
            from failsafe import cli
            rec["exit"] = cli.run(["--json"], context=bpy.context)[0]
        elif op == "render_check":
            from failsafe import handlers
            rec["check"] = handlers.run_render_check(bpy.context.scene)["fail"]
        elif op == "test_render":
            from failsafe import test_render
            r = test_render.run_test_render(frame=10)
            rec["test_render"] = r.get("status")
        elif op == "write_snapshot_nopreview":
            fp = bpy.context.preferences.filepaths
            old_pv = fp.file_preview_type
            fp.file_preview_type = "NONE"
            try:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(out_json),
                                                       "snap.blend"), copy=True,
                                relative_remap=True, compress=False, check_existing=False)
            finally:
                fp.file_preview_type = old_pv
        elif op == "save_copy_plain":
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(
                os.path.dirname(out_json), "plain.blend"), copy=True)
        elif op == "frame_set":
            bpy.context.scene.frame_set(10)
        else:
            raise ValueError(op)
        rec["op_ok"] = True
    except Exception as exc:
        rec["op_ok"] = False
        rec["op_error"] = "%s: %s" % (type(exc).__name__, exc)
    s3 = snapshot(p)
    rec["op_diff"] = diff(s2, s3)
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


def crash(d, variant, out_json):
    """A scene built through the data API, then bpy.data.libraries.write."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if variant in ("new_scene", "new_scene_layer", "new_scene_synced"):
        sc = bpy.data.scenes.new("DataAPI")
        me = bpy.data.meshes.new("m")
        ob = bpy.data.objects.new("o", me)
        sc.collection.objects.link(ob)
        if variant in ("new_scene_layer", "new_scene_synced"):
            sc.view_layers.new("Extra")
        if variant == "new_scene_synced":
            for vl in sc.view_layers:
                vl.update()
    elif variant == "ops_new_scene":
        bpy.ops.scene.new(type="NEW")
        sc = bpy.context.scene
        me = bpy.data.meshes.new("m")
        ob = bpy.data.objects.new("o", me)
        sc.collection.objects.link(ob)
    elif variant == "ops_full_copy":
        me = bpy.data.meshes.new("m")
        ob = bpy.data.objects.new("o", me)
        bpy.context.scene.collection.objects.link(ob)
        bpy.ops.scene.new(type="FULL_COPY")
    elif variant == "open_scene":
        sc = bpy.context.scene
        me = bpy.data.meshes.new("m")
        ob = bpy.data.objects.new("o", me)
        sc.collection.objects.link(ob)
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump({"stage": "writing", "variant": variant}, fh)
    if ARGS[-1].endswith("_save.json"):
        # the PHYS-04a way: Blender's own save in copy mode
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "save_%s.blend" % variant),
                                    copy=True)
        with open(out_json, "w", encoding="utf-8") as fh:
            json.dump({"stage": "written", "variant": variant}, fh)
        return
    bpy.data.libraries.write(os.path.join(d, "lib_%s.blend" % variant),
                             set(bpy.data.scenes), path_remap="ABSOLUTE")
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump({"stage": "written", "variant": variant}, fh)


if ARGS[0] == "build":
    build(ARGS[1])
elif ARGS[0] == "build_played":
    build_played(ARGS[1])
elif ARGS[0] == "exp_played":
    exp_played(ARGS[1], ARGS[2])
elif ARGS[0] == "exp":
    exp(ARGS[1], ARGS[2], ARGS[3])
elif ARGS[0] == "crash":
    crash(ARGS[1], ARGS[2], ARGS[3])
