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
    live, live_ps = emitter("Live", 2.0)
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


if ARGS[0] == "build":
    build()
elif ARGS[0] == "session":
    session(ARGS[2])
elif ARGS[0] == "plain":
    plain(ARGS[2])
