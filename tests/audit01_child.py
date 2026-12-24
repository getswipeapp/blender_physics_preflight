# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 fixture builder, run in child Blenders by tests/audit01_tests.py.

    blender -b --factory-startup -P tests/audit01_child.py -- <mode> <dir> <out.json>

Modes (each writes a project into <dir> and a JSON summary to <out.json>):

``sim``      sim.blend: UNBAKED disk caches with frames past the current one
             (cloth, particles, rigid body, a fluid with a relative cache folder),
             plus, where this Blender can make them: a Geometry Nodes bake, an
             ocean cache, a dynamic paint vertex surface on disk, and an Alembic
             CacheFile + Mesh Sequence Cache read by a relative path.
``nested``   top.blend -> libs/lib1.blend -> libs/deep/lib2.blend (relative), the
             deepest with an unbaked cloth/particle disk cache; top_abs.blend links
             the same library by an ABSOLUTE path.
``abscache`` abs_point.blend (an External point cache at an absolute path) and
             abs_fluid.blend (a fluid cache_directory at an absolute path).
``equiv``    eq.blend: no caches; a present and a missing texture, a render output
             in a read-only folder (POSIX), a File Output node.
``snap``     the session-copy audit (AUDIT-01 R3): builds every cache kind in one
             session, saves, then writes the session copy exactly as Failsafe
             does and records, per cache folder, what the copy changed.
``insession`` AUDIT-01 round 8: the ordinary in-session scan must not evaluate a
             dependency graph that deletes unbaked disk-cache frames. Builds the
             two cases of the outside review (a pending emitter edit; a
             simulation in a scene that isn't open) plus a baked control, runs the
             real Failsafe code in this (background) session, and records every
             cache file before the first evaluation and after. Round 9 adds the
             automatic pre-render check and the test render with the same
             pending edit.
``slots``    AUDIT-01 round 9: slots.blend, a particle cache with two slots whose
             INACTIVE one is an external cache at a missing //ext_missing.
"""
import hashlib
import json
import os
import shutil
import stat
import sys
import time

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RES = {}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def walk(root):
    snap = {}
    for dp, _dns, fns in os.walk(root):
        for f in fns:
            p = os.path.join(dp, f)
            st = os.lstat(p)
            with open(p, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()[:16]
            snap[os.path.relpath(p, root).replace(os.sep, "/")] = [
                st.st_size, st.st_mtime_ns, h]
    return snap


def cam_light():
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("Cam")
    co = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(co)
    co.location = (0, -12, 5)
    co.rotation_euler = (1.2, 0, 0)
    sc.camera = co
    ld = bpy.data.lights.new("Sun", "SUN")
    sc.collection.objects.link(bpy.data.objects.new("Sun", ld))
    sc.render.resolution_x, sc.render.resolution_y = 64, 48
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1


def cloth_plane(name, z=3.0):
    bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, z))
    o = bpy.context.active_object
    o.name = name
    bpy.ops.object.modifier_add(type="SUBSURF")
    o.modifiers[-1].levels = 2
    bpy.ops.object.modifier_apply(modifier=o.modifiers[-1].name)
    m = o.modifiers.new("Cloth", "CLOTH")
    m.point_cache.frame_end = 30
    return o


def disk_on():
    for ob in bpy.data.objects:
        if ob.library is not None:
            continue
        for md in ob.modifiers:
            if hasattr(md, "point_cache"):
                md.point_cache.use_disk_cache = True
            cs = getattr(md, "canvas_settings", None)
            for s in (getattr(cs, "canvas_surfaces", None) or []):
                if getattr(s, "point_cache", None) is not None:
                    s.point_cache.use_disk_cache = True
        for ps in ob.particle_systems:
            ps.point_cache.use_disk_cache = True


def play_and_save(n=10):
    sc = bpy.context.scene
    for f in range(1, n + 1):
        sc.frame_set(f)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()
    d = os.path.dirname(bpy.data.filepath)
    for f in os.listdir(d):
        if f.endswith(".blend1"):
            os.remove(os.path.join(d, f))


def _try(name, fn):
    try:
        RES[name] = fn() or True
    except Exception as exc:
        RES[name] = "failed: %s: %s" % (type(exc).__name__, exc)


def _fluid(rel_dir="//cache_fluid"):
    bpy.ops.mesh.primitive_cube_add(size=2, location=(6, 0, 1.5))
    dom = bpy.context.active_object
    dom.name = "FluidDomain"
    md = dom.modifiers.new("Fluid", "FLUID")
    md.fluid_type = "DOMAIN"
    ds = md.domain_settings
    ds.domain_type = "GAS"
    ds.resolution_max = 12
    ds.cache_type = "REPLAY"
    ds.cache_directory = rel_dir
    ds.cache_frame_end = 10
    bpy.ops.mesh.primitive_ico_sphere_add(radius=0.3, location=(6, 0, 1))
    fl = bpy.context.active_object
    mf = fl.modifiers.new("Fluid", "FLUID")
    mf.fluid_type = "FLOW"
    mf.flow_settings.flow_type = "SMOKE"


def _gn_bake():
    """A Geometry Nodes Bake node, baked to //gn_bake (best effort per version)."""
    bpy.ops.mesh.primitive_cube_add(size=0.5, location=(0, 4, 1))
    o = bpy.context.active_object
    o.name = "GNBaked"
    ng = bpy.data.node_groups.new("GNB", "GeometryNodeTree")
    if hasattr(ng, "interface"):
        ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi = ng.nodes.new("NodeGroupInput")
    go = ng.nodes.new("NodeGroupOutput")
    bk = ng.nodes.new("GeometryNodeBake")
    ng.links.new(gi.outputs[0], bk.inputs[0])
    ng.links.new(bk.outputs[0], go.inputs[0])
    md = o.modifiers.new("GN", "NODES")
    md.node_group = ng
    if hasattr(md, "bake_target"):
        md.bake_target = "DISK"          # 4.3+ (5.x defaults to packing into the .blend)
    md.bake_directory = "//gn_bake"
    bid = md.bakes[0].bake_id
    with bpy.context.temp_override(object=o, active_object=o):
        r = bpy.ops.object.geometry_node_bake_single(
            session_uid=o.session_uid, modifier_name=md.name, bake_id=bid)
    d = os.path.join(os.path.dirname(bpy.data.filepath), "gn_bake")
    if not os.path.isdir(d) or not any(os.scandir(d)):
        raise RuntimeError("no bake written (%s)" % sorted(r))
    return "baked"


def _ocean():
    bpy.ops.mesh.primitive_plane_add(size=2, location=(-6, 0, 0))
    o = bpy.context.active_object
    o.name = "Ocean"
    md = o.modifiers.new("Ocean", "OCEAN")
    md.resolution = 4
    md.filepath = "//ocean_cache"
    md.frame_start, md.frame_end = 1, 3
    with bpy.context.temp_override(object=o, active_object=o):
        bpy.ops.object.ocean_bake(modifier=md.name)
    d = os.path.join(os.path.dirname(bpy.data.filepath), "ocean_cache")
    # The bake is a background job; give it time to land.
    t0 = time.time()
    while time.time() - t0 < 60 and not (os.path.isdir(d) and any(os.scandir(d))):
        time.sleep(0.5)
    if os.path.isdir(d) and any(os.scandir(d)):
        return "baked"
    # Background Blender may never run the job: write the files the bake writes
    # (disp_/normal_ EXRs per frame) so the folder is a real on-disk cache the
    # scan must leave untouched.
    os.makedirs(d, exist_ok=True)
    img = bpy.data.images.new("ocean_stub", 4, 4, float_buffer=True)
    img.file_format = "OPEN_EXR"
    for f in range(1, 4):
        for kind in ("disp", "normal"):
            img.filepath_raw = os.path.join(d, "%s_%04d.exr" % (kind, f))
            img.save()
    bpy.data.images.remove(img)
    if not any(os.scandir(d)):
        raise RuntimeError("no ocean cache written")
    return "cache files written (the bake job doesn't run in background)"


def _dynpaint():
    bpy.ops.mesh.primitive_plane_add(size=2, location=(0, -4, 0))
    o = bpy.context.active_object
    o.name = "Canvas"
    md = o.modifiers.new("DP", "DYNAMIC_PAINT")
    md.ui_type = "CANVAS"
    with bpy.context.temp_override(object=o, active_object=o):
        bpy.ops.dpaint.type_toggle(type="CANVAS")
    s = md.canvas_settings.canvas_surfaces[0]
    s.surface_format = "VERTEX"
    s.frame_end = 10
    return "vertex surface"


def _alembic():
    d = os.path.dirname(bpy.data.filepath)
    os.makedirs(os.path.join(d, "abc"), exist_ok=True)
    abc = os.path.join(d, "abc", "anim.abc")
    bpy.ops.mesh.primitive_cube_add(size=0.3, location=(2, 4, 0))
    src = bpy.context.active_object
    src.name = "AbcSrc"
    src.location.x = 2.0
    src.keyframe_insert("location", frame=1)
    src.location.x = 3.0
    src.keyframe_insert("location", frame=3)
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    src.select_set(True)
    bpy.ops.wm.alembic_export(filepath=abc, start=1, end=3, selected=True)
    bpy.data.objects.remove(src)
    bpy.ops.wm.alembic_import(filepath=abc, relative_path=True)
    cf = list(bpy.data.cache_files)
    if not cf:
        raise RuntimeError("no CacheFile")
    cf[0].filepath = "//abc/anim.abc"
    return cf[0].filepath


def m_sim(d):
    reset()
    os.makedirs(d, exist_ok=True)
    cam_light()
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 30
    cloth_plane("ClothSheet")
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.6, location=(0, 0, 1))
    bpy.ops.object.modifier_add(type="COLLISION")
    bpy.ops.mesh.primitive_cube_add(size=0.5, location=(3, 0, 1))
    em = bpy.context.active_object
    em.name = "Emitter"
    em.modifiers.new("Parts", "PARTICLE_SYSTEM")
    ps = em.particle_systems[0]
    ps.settings.count = 100
    ps.settings.frame_end = 10
    bpy.ops.mesh.primitive_cube_add(size=0.5, location=(-3, 0, 4))
    bpy.ops.rigidbody.object_add()
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 0))
    bpy.ops.rigidbody.object_add()
    bpy.context.active_object.rigid_body.type = "PASSIVE"
    _try("fluid", _fluid)
    _try("dynpaint", _dynpaint)
    blend = os.path.join(d, "sim.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    _try("gn_bake", _gn_bake)
    _try("ocean", _ocean)
    _try("alembic", _alembic)
    disk_on()
    play_and_save(10)
    RES.update({"blend": blend, "files": walk(d)})


def m_nested(d):
    libs = os.path.join(d, "libs")
    deep = os.path.join(libs, "deep")
    os.makedirs(deep, exist_ok=True)
    reset()
    cloth_plane("L2Cloth", z=1)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.4, location=(0, 0, 0))
    bpy.ops.object.modifier_add(type="COLLISION")
    bpy.ops.mesh.primitive_ico_sphere_add(location=(2, 0, 0))
    em = bpy.context.active_object
    em.name = "L2Emitter"
    pset = em.modifiers.new("P", "PARTICLE_SYSTEM").particle_system.settings
    pset.count, pset.frame_end = 50, 5
    col = bpy.data.collections.new("L2Col")
    bpy.context.scene.collection.children.link(col)
    for ob in list(bpy.context.scene.collection.objects):
        col.objects.link(ob)
        bpy.context.scene.collection.objects.unlink(ob)
    lib2 = os.path.join(deep, "lib2.blend")
    bpy.ops.wm.save_as_mainfile(filepath=lib2)
    disk_on()
    play_and_save(20)
    reset()
    with bpy.data.libraries.load(lib2, link=True, relative=True) as (src, dst):
        dst.collections = ["L2Col"]
    c1 = bpy.data.collections.new("L1Col")
    bpy.context.scene.collection.children.link(c1)
    for c in dst.collections:
        c1.children.link(c)
    lib1 = os.path.join(libs, "lib1.blend")
    bpy.ops.wm.save_as_mainfile(filepath=lib1, relative_remap=True)
    for name, rel in (("top.blend", True), ("top_abs.blend", False)):
        reset()
        cam_light()
        with bpy.data.libraries.load(lib1, link=True, relative=rel) as (src, dst):
            dst.collections = ["L1Col"]
        for c in dst.collections:
            bpy.context.scene.collection.children.link(c)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, name),
                                    relative_remap=rel)
    RES.update({"files": walk(d)})


def m_abscache(d):
    os.makedirs(d, exist_ok=True)
    ext = os.path.join(d, "ext_point")
    os.makedirs(ext, exist_ok=True)
    reset()
    cam_light()
    o = cloth_plane("AbsCloth")
    pc = o.modifiers["Cloth"].point_cache
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "abs_point.blend"))
    pc.use_disk_cache = True
    pc.use_external = True
    pc.filepath = ext            # absolute on purpose
    pc.name = "abs"
    bpy.ops.wm.save_mainfile()
    reset()
    cam_light()
    _try("fluid", lambda: _fluid(os.path.join(d, "abs_fluid_cache")))
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "abs_fluid.blend"),
                                relative_remap=False)
    RES["fluid_dir"] = [o.modifiers["Fluid"].domain_settings.cache_directory
                        for o in bpy.data.objects if "Fluid" in o.modifiers
                        and o.modifiers["Fluid"].fluid_type == "DOMAIN"]
    for f in os.listdir(d):
        if f.endswith(".blend1"):
            os.remove(os.path.join(d, f))
    RES.update({"files": walk(d)})


def m_equiv(d):
    reset()
    os.makedirs(os.path.join(d, "tex"), exist_ok=True)
    cam_light()
    img = bpy.data.images.new("present", 8, 8)
    p = os.path.join(d, "tex", "present.png")
    img.filepath_raw = p
    img.file_format = "PNG"
    img.save()
    bpy.ops.mesh.primitive_cube_add()
    ob = bpy.context.active_object
    mat = bpy.data.materials.new("M")
    mat.use_nodes = True
    nt = mat.node_tree
    for nm, path in (("present", "//tex/present.png"), ("missing", "//tex/missing.png")):
        n = nt.nodes.new("ShaderNodeTexImage")
        im = bpy.data.images.load(p, check_existing=False)
        im.name = nm
        im.filepath = path
        n.image = im
        nt.links.new(n.outputs[0], nt.nodes["Principled BSDF"].inputs[0])
    ob.data.materials.append(mat)
    sc = bpy.context.scene
    ro = os.path.join(d, "ro_out")
    os.makedirs(ro, exist_ok=True)
    sc.render.filepath = "//ro_out/frame_"
    blend = os.path.join(d, "eq.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend, relative_remap=True)
    if os.name != "nt":
        os.chmod(ro, stat.S_IRUSR | stat.S_IXUSR)
    RES.update({"blend": blend, "files": walk(d)})


def m_snap(d):
    """Build every cache kind, save, then exercise Blender's old save-copy as a control and record what changed in each cache folder."""
    from failsafe import scene_eval as se
    m_sim(d)
    blend = os.path.join(d, "sim.blend")
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    # Re-create the in-session state a user has: play forward a little so the
    # unbaked caches are live in memory, as in the GUI.
    sc = bpy.context.scene
    for f in range(1, 4):
        sc.frame_set(f)
    dirs = se.session_cache_dirs()
    before = walk(d)
    tmpd = os.path.join(os.path.dirname(d), "snapcopy")
    os.makedirs(tmpd, exist_ok=True)
    t = time.time()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tmpd, "snapshot.blend"), copy=True,
                                relative_remap=True, compress=False, check_existing=False)
    after = walk(d)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    RES.update({"dirs": [os.path.relpath(x, d).replace(os.sep, "/") for x in dirs],
                "changed": changed, "seconds": round(time.time() - t, 2),
                "unbaked": se.unbaked_disk_caches(),
                "would_touch": se.snapshot_would_touch_project(),
                # review finding 1: an unmeasured patch of a "safe" family is not
                # trusted (the guard must still list the unbaked caches)
                "would_touch_unmeasured": {
                    "%d.%d.999" % v[:2]: se.snapshot_would_touch_project(
                        (v[0], v[1], 999)) for v in sorted(se.SAVE_COPY_SAFE)},
                "would_touch_no_patch": se.snapshot_would_touch_project(
                    tuple(bpy.app.version[:2])),
                "unbaked_fluid": se.unbaked_fluid_domains()})
    # AUDIT-01 round 10: the play head back on the caches' FIRST frame. On 4.5.9
    # and 5.0.1 a copy saved there deleted the unbaked fluid frames. What the
    # guard says there, and what a copy written anyway changes, are recorded.
    sc.frame_set(1)
    RES["would_touch_start"] = se.snapshot_would_touch_project()
    b2 = walk(d)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tmpd, "snapshot_start.blend"), copy=True,
                                relative_remap=True, compress=False, check_existing=False)
    a2 = walk(d)
    RES["changed_start"] = sorted(k for k in set(b2) | set(a2)
                                  if b2.get(k) != a2.get(k))
    shutil.rmtree(tmpd, ignore_errors=True)


def _emitter(sc, name="Emitter", loc=(0, 0, 2)):
    me = bpy.data.meshes.new(name)
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.5)
    bm.to_mesh(me)
    bm.free()
    em = bpy.data.objects.new(name, me)
    sc.collection.objects.link(em)
    em.location = loc
    em.modifiers.new("P", "PARTICLE_SYSTEM")
    ps = em.particle_systems[0]
    ps.settings.count = 50
    ps.settings.frame_start, ps.settings.frame_end = 1, 10
    ps.point_cache.frame_start, ps.point_cache.frame_end = 1, 10
    return em


def _disk(em):
    """Disk caching only takes once the file has a path (call after saving)."""
    em.particle_systems[0].point_cache.use_disk_cache = True


def _cube(sc, name, loc, size):
    me = bpy.data.meshes.new(name)
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    sc.collection.objects.link(o)
    o.location = loc
    return o


def _cache_files(d):
    out = {}
    for dp, _dns, fns in os.walk(d):
        for f in fns:
            if f.endswith(".bphys"):
                p = os.path.join(dp, f)
                with open(p, "rb") as fh:
                    # Content AND modification time (round 9: a rewrite with
                    # identical bytes is a change too).
                    out[os.path.relpath(p, d).replace(os.sep, "/")] = \
                        hashlib.sha256(fh.read()).hexdigest()[:16] + \
                        ":%d" % os.stat(p).st_mtime_ns
    return out


def _play(sc, n=10, back=True):
    with bpy.context.temp_override(scene=sc):
        for f in range(1, n + 1):
            sc.frame_set(f)
        if back:
            sc.frame_set(1)


def _diff(a, b):
    return {"removed": sorted(set(a) - set(b)), "created": sorted(set(b) - set(a)),
            "modified": sorted(k for k in set(a) & set(b) if a[k] != b[k])}


def m_insession(d):
    from failsafe import engine, scene_eval as se
    res = {"background": bool(bpy.app.background)}

    # ---- A: an unbaked emitter with disk frames 1-10, then an edit that is
    # still pending when Failsafe runs (nothing has refreshed the graph).
    def build_a(sub):
        reset()
        p = os.path.join(d, sub)
        os.makedirs(p)
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = 1, 10
        _emitter(sc)
        blend = os.path.join(p, "demo.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        _disk(bpy.data.objects["Emitter"])
        # Frames 1-10 on disk, then saved (as the inactive-scene cases, which CI
        # showed keep all ten after reopening; saving before playing left one).
        # Left at the LAST frame: opening the file in a background session
        # builds the open scene's graph, which (CI) drops unbaked frames past
        # the current one; at frame 10 all ten survive the open.
        _play(sc, back=False)
        bpy.ops.wm.save_mainfile()
        return p, blend

    from failsafe import handlers, test_render

    def render_check():
        # The automatic "Check before render" handler itself, called as Blender
        # calls it at the start of a render (no graph handed over), with the
        # preference on (AUDIT-01 round 9). What it computed is kept.
        import types
        got = {}
        real_prefs, real_run = handlers.get_prefs, handlers.run_render_check

        def keep(*a, **k):
            got.update(real_run(*a, **k))
            return got
        handlers.get_prefs = lambda: types.SimpleNamespace(check_before_render=True,
                                                           include_warnings=True)
        handlers.run_render_check = keep
        try:
            handlers.failsafe_render_init(bpy.context.scene, None)
        finally:
            handlers.get_prefs, handlers.run_render_check = real_prefs, real_run
        return got

    def test_render_start():
        # No session copy may even be attempted when it refuses.
        calls = []
        real_ws = se.write_snapshot

        def counting(path, data):
            calls.append(path)
            return real_ws(path, data)
        se.write_snapshot = counting
        try:
            r = test_render.run_test_render(frame=10, timeout=300)
        finally:
            se.write_snapshot = real_ws
        if isinstance(r, dict):
            r = dict(r, copies_attempted=len(calls))
        return r

    for case, run in (
            ("pending_noop", lambda: None),
            ("pending_evaluate", lambda: se.evaluate(
                {"Other": [bpy.data.objects["Emitter"]]})),
            ("pending_scan", lambda: engine.run_all(bpy.context)),
            ("pending_render_check", render_check),
            ("pending_test_render", test_render_start)):
        p, blend = build_a(case)
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
        if case in ("pending_noop", "pending_evaluate"):
            other = bpy.data.scenes.new("Other")
            other.collection.objects.link(bpy.data.objects["Emitter"])
        before = _cache_files(p)          # before Failsafe's first evaluation
        bpy.data.objects["Emitter"].location.x += 1.0      # pending, not flushed
        err = None
        try:
            r = run()
        except BaseException as exc:
            r, err = None, "%s: %s" % (type(exc).__name__, exc)
        after = _cache_files(p)
        res[case] = {"frames_before": len(before), "frames_after": len(after),
                     "diff": _diff(before, after), "error": err}
        if isinstance(r, dict):
            res[case]["result"] = {k: r.get(k) for k in (
                "unknown", "fail", "warning", "banner", "status", "message",
                "copies_attempted") if k in r}

    # ---- B: a simulation (emitter + two overlapping rigid bodies) in a scene
    # that isn't open; the open scene is empty. C: the same, cache baked.
    def build_b(sub, bake):
        reset()
        p = os.path.join(d, sub)
        os.makedirs(p)
        sim = bpy.context.scene
        sim.name = "Sim"
        sim.frame_start, sim.frame_end = 1, 10
        em = _emitter(sim)
        a = _cube(sim, "Cube", (4, 0, 1), 1.0)
        b = _cube(sim, "Cube.001", (4, 0, 1), 3.0)          # a fully inside b
        with bpy.context.temp_override(scene=sim):
            bpy.ops.rigidbody.world_add()
        for o in (a, b):
            with bpy.context.temp_override(scene=sim, object=o, active_object=o,
                                           selected_objects=[o]):
                bpy.ops.rigidbody.object_add()
        blend = os.path.join(p, "shot.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        _disk(em)
        if bake:
            pc = em.particle_systems[0].point_cache
            with bpy.context.temp_override(scene=sim, point_cache=pc, object=em,
                                           active_object=em):
                bpy.ops.ptcache.bake(bake=True)
        else:
            _play(sim)
        empty = bpy.data.scenes.new("Empty")
        for w in bpy.context.window_manager.windows:
            w.scene = empty
        # Saved with the empty scene as the file's open scene (background has no
        # window; the saved current scene is the context's).
        with bpy.context.temp_override(scene=empty):
            bpy.ops.wm.save_mainfile()
        return p, blend

    for case, bake in (("inactive_unbaked", False), ("inactive_baked", True)):
        try:
            p, blend = build_b(case, bake)
        except Exception as exc:
            res[case] = {"setup_error": "%s: %s" % (type(exc).__name__, exc)}
            continue
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
        open_scene = bpy.context.scene.name
        before = _cache_files(p)
        err = None
        try:
            rs = engine.run_all(bpy.context)
        except BaseException as exc:
            rs, err = [], "%s: %s" % (type(exc).__name__, exc)
        after = _cache_files(p)
        c3 = [(r.status, r.message) for r in rs if r.check_id == 3 and
              (getattr(r, "scene", None) == "Sim" or "Sim" in (r.message or ""))]
        res[case] = {"open_scene": open_scene, "frames_before": len(before),
                     "frames_after": len(after), "diff": _diff(before, after),
                     "check3": [(str(st), m[:160]) for st, m in c3], "error": err,
                     "baked": bool(bake)}
    RES.update(res)


def m_slots(d):
    """AUDIT-01 round 9: a particle cache with TWO slots; the inactive one is an
    external cache whose folder (//ext_missing) doesn't exist."""
    reset()
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 10
    em = _emitter(sc)
    blend = os.path.join(d, "slots.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    psys = em.particle_systems[0]
    pc = psys.point_cache
    with bpy.context.temp_override(scene=sc, object=em, active_object=em,
                                   point_cache=pc):
        bpy.ops.ptcache.add()
    pcs = psys.point_cache.point_caches
    act = pcs[pcs.active_index]
    act.name = "second"
    act.use_external = True
    act.filepath = "//ext_missing"
    pcs.active_index = 0
    bpy.ops.wm.save_mainfile()
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    pcs = bpy.data.objects["Emitter"].particle_systems[0].point_cache.point_caches
    RES.update({"blend": blend, "slots": len(pcs), "active": pcs.active_index,
                "inactive": [{"name": c.name, "external": c.use_external,
                              "dir": c.filepath} for i, c in enumerate(pcs)
                             if i != pcs.active_index]})


def main():
    mode, d, out = ARGS[0], ARGS[1], ARGS[2]
    try:
        {"sim": m_sim, "nested": m_nested, "abscache": m_abscache,
         "equiv": m_equiv, "snap": m_snap, "insession": m_insession,
         "slots": m_slots}[mode](d)
        RES["ok"] = True
    except Exception as exc:
        import traceback
        RES["ok"] = False
        RES["error"] = "%s: %s" % (type(exc).__name__, exc)
        RES["trace"] = traceback.format_exc()[-1500:]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(RES, fh, indent=1, default=str)


main()
