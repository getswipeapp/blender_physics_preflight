# AUDIT-01 containment round two (TEMP, experiment branch only). Runs INSIDE Blender:
#
#   blender -b --factory-startup -Y -P contain2_blender.py -- <mode> <args...>
#
# Modes (each writes a JSON result to its last argument):
#   build_sim <dir> <out>        physics project (cloth + particles disk caches, fluid,
#                                rigid body), caches computed for frames 1-10 (unbaked)
#   build_nested <dir> <out>     top.blend -> libs/lib1.blend -> libs/deep/lib2.blend
#                                (lib2 has a cloth disk cache), plus top_abs.blend that
#                                links lib1 by an ABSOLUTE path
#   build_large <dir> <n> <out>  big.blend with n heavy meshes
#   build_equiv <dir> <out>      single-scene file: texture present + texture missing,
#                                linked library, relative output path
#   build_twoscene <dir> <out>   two scenes, the non-open one with a rigid body
#   inspect <blend> <out>        open (a copy!) and list direct libraries + path values
#   rna <out>                    every STRING property with a path subtype, per type
#   work <blend> <f0> <f1> <out> open, step frames f0..f1, render one frame
#   failsafe <blend> <pkgparent> <out>    run the Failsafe CLI scan (--json) on it
#   ordinary <blend> <pkgparent> <root> <out>  E8: snapshot root, run the ordinary
#                                scan, snapshot again; count subprocess launches
#   crash <dir> <out>            write a file in <dir>, then hard-exit (code 134)
#   hang <dir> <out>             write a file in <dir>, then sleep (driver kills it)
import hashlib
import json
import os
import sys
import time
import traceback

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
MODE, OUT = ARGS[0], ARGS[-1]
RES = {"mode": MODE, "version": list(bpy.app.version[:3])}


def save():
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(RES, fh, indent=1, default=str)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def walk(root):
    snap = {}
    for dp, dns, fns in os.walk(root):
        for f in fns:
            p = os.path.join(dp, f)
            st = os.lstat(p)
            snap[os.path.relpath(p, root)] = [st.st_size, st.st_mtime_ns,
                                              hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]]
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
    """Turn disk caching on AFTER the first save (the known-good order, as in
    isolation_child.py): every point cache in the file."""
    for ob in bpy.data.objects:
        for md in ob.modifiers:
            if hasattr(md, "point_cache"):
                md.point_cache.use_disk_cache = True
        for ps in ob.particle_systems:
            ps.point_cache.use_disk_cache = True


def play_and_save(n=20):
    sc = bpy.context.scene
    for f in range(1, n + 1):
        sc.frame_set(f)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()
    d = os.path.dirname(bpy.data.filepath)
    for f in os.listdir(d):
        if f.endswith(".blend1"):
            os.remove(os.path.join(d, f))


def step(f0, f1):
    sc = bpy.context.scene
    for f in range(f0, f1 + 1):
        sc.frame_set(f)


def m_build_sim(d):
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
    ps.settings.count = 200
    ps.settings.frame_end = 10
    bpy.ops.mesh.primitive_cube_add(size=0.5, location=(-3, 0, 4))
    rb = bpy.context.active_object
    rb.name = "RigidCube"
    bpy.ops.rigidbody.object_add()
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 0))
    bpy.ops.rigidbody.object_add()
    bpy.context.active_object.rigid_body.type = "PASSIVE"
    fluid = {}
    try:
        bpy.ops.mesh.primitive_cube_add(size=2, location=(6, 0, 1.5))
        dom = bpy.context.active_object
        dom.name = "FluidDomain"
        md = dom.modifiers.new("Fluid", "FLUID")
        md.fluid_type = "DOMAIN"
        ds = md.domain_settings
        ds.domain_type = "GAS"
        ds.resolution_max = 12
        ds.cache_type = "REPLAY"
        ds.cache_directory = "//cache_fluid"
        ds.cache_frame_end = 10
        bpy.ops.mesh.primitive_ico_sphere_add(radius=0.3, location=(6, 0, 1))
        fl = bpy.context.active_object
        mf = fl.modifiers.new("Fluid", "FLUID")
        mf.fluid_type = "FLOW"
        mf.flow_settings.flow_type = "SMOKE"
        fluid = {"ok": True}
    except Exception as exc:
        fluid = {"ok": False, "error": str(exc)}
    blend = os.path.join(d, "sim.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    disk_on()
    t = time.time()
    play_and_save(10)
    RES["step_seconds"] = round(time.time() - t, 2)
    RES.update({"blend": blend, "fluid": fluid, "files": sorted(walk(d))})


def m_build_nested(d):
    libs = os.path.join(d, "libs")
    deep = os.path.join(libs, "deep")
    os.makedirs(deep, exist_ok=True)
    reset()
    o = cloth_plane("L2Cloth", z=1)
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
    play_and_save(20)  # leaves unbaked cache frames next to lib2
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
    RES.update({"files": sorted(walk(d)),
                "libpaths": [l.filepath for l in bpy.data.libraries]})


def m_build_large(d, n):
    reset()
    os.makedirs(d, exist_ok=True)
    cam_light()
    for i in range(int(n)):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=96,
                                             location=(i % 20, i // 20, 0))
    blend = os.path.join(d, "big.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend, compress=False)
    RES.update({"blend": blend, "bytes": os.path.getsize(blend)})


def m_build_equiv(d):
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
    bpy.context.scene.render.filepath = "//render/frame_"
    blend = os.path.join(d, "eq.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend, relative_remap=True)
    RES.update({"blend": blend, "files": sorted(walk(d))})


def m_build_twoscene(d):
    reset()
    os.makedirs(d, exist_ok=True)
    cam_light()
    other = bpy.data.scenes.new("Other")
    bpy.context.window.scene = other if bpy.context.window else other
    me = bpy.data.meshes.new("c")
    ob = bpy.data.objects.new("RB", me)
    other.collection.objects.link(ob)
    blend = os.path.join(d, "two.blend")
    try:
        if other.rigidbody_world is None:
            ctx = {"scene": other}
            with bpy.context.temp_override(**ctx):
                bpy.ops.rigidbody.world_add()
        with bpy.context.temp_override(scene=other, object=ob, active_object=ob,
                                       selected_objects=[ob]):
            bpy.ops.rigidbody.object_add()
        RES["rigid"] = True
    except Exception as exc:
        RES["rigid"] = "failed: %s" % exc
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    RES["blend"] = blend


def _path_values():
    vals = []
    seen = set()

    def scan(owner, label, depth):
        if depth > 3 or owner is None:
            return
        try:
            props = owner.bl_rna.properties
        except Exception:
            return
        for p in props:
            if p.identifier == "rna_type":
                continue
            try:
                if p.type == "STRING" and p.subtype in ("FILE_PATH", "DIR_PATH"):
                    v = getattr(owner, p.identifier)
                    if v:
                        vals.append([label + "." + p.identifier, p.subtype, v])
                elif p.type == "POINTER" and not isinstance(getattr(owner, p.identifier, None), bpy.types.ID):
                    sub = getattr(owner, p.identifier)
                    if sub is not None and id(sub) not in seen:
                        seen.add(id(sub))
                        scan(sub, label + "." + p.identifier, depth + 1)
                elif p.type == "COLLECTION":
                    coll = getattr(owner, p.identifier)
                    for i, it in enumerate(list(coll)[:50]):
                        if not isinstance(it, bpy.types.ID):
                            scan(it, "%s.%s[%d]" % (label, p.identifier, i), depth + 1)
            except Exception:
                pass
    for attr in ("scenes", "objects", "images", "libraries", "node_groups", "materials",
                 "movieclips", "sounds", "cache_files", "volumes", "fonts", "texts"):
        coll = getattr(bpy.data, attr, None)
        if isinstance(coll, bpy.types.bpy_prop_collection):
            for idb in list(coll)[:500]:
                if isinstance(idb, bpy.types.ID):
                    scan(idb, "%s[%s]" % (attr, idb.name), 0)
    return vals


def _caches():
    out = []
    for ob in bpy.data.objects:
        for md in ob.modifiers:
            pcs = []
            if hasattr(md, "point_cache"):
                pcs.append(md.point_cache)
            if md.type == "FLUID" and md.fluid_type == "DOMAIN":
                ds = md.domain_settings
                out.append({"object": ob.name, "lib": ob.library.filepath if ob.library else None,
                            "kind": "fluid", "dir": ds.cache_directory, "type": ds.cache_type})
            for pc in pcs:
                out.append({"object": ob.name, "lib": ob.library.filepath if ob.library else None,
                            "kind": md.type, "disk": pc.use_disk_cache,
                            "external": pc.use_external, "filepath": pc.filepath,
                            "baked": pc.is_baked})
        for ps in ob.particle_systems:
            pc = ps.point_cache
            out.append({"object": ob.name, "lib": ob.library.filepath if ob.library else None,
                        "kind": "PARTICLES", "disk": pc.use_disk_cache,
                        "external": pc.use_external, "filepath": pc.filepath,
                        "baked": pc.is_baked})
    return out


def m_inspect(blend):
    t = time.time()
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    RES["open_seconds"] = round(time.time() - t, 2)
    RES["libraries"] = [{"name": l.name, "filepath": l.filepath,
                         "parent": l.parent.name if getattr(l, "parent", None) else None}
                        for l in bpy.data.libraries]
    RES["caches"] = _caches()
    RES["core_ok"] = True
    save()  # the path walk below is extra; the closure needs only the above
    RES["paths"] = _path_values()


def m_rna():
    rows = []
    for name in dir(bpy.types):
        t = getattr(bpy.types, name, None)
        rna = getattr(t, "bl_rna", None)
        if rna is None:
            continue
        try:
            for p in rna.properties:
                if p.type == "STRING" and p.subtype in ("FILE_PATH", "DIR_PATH",
                                                        "FILE_NAME", "BYTE_STRING"):
                    if p.is_readonly:
                        continue
                    rows.append("%s.%s:%s" % (name, p.identifier, p.subtype))
        except Exception:
            pass
    RES["rows"] = sorted(set(rows))
    RES["count"] = len(RES["rows"])


def m_work(blend, f0, f1):
    t = time.time()
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    RES["open_seconds"] = round(time.time() - t, 2)
    t = time.time()
    step(int(f0), int(f1))
    RES["step_seconds"] = round(time.time() - t, 2)
    RES["missing_libs"] = [l.filepath for l in bpy.data.libraries
                           if not os.path.exists(bpy.path.abspath(l.filepath, library=l.parent)
                                                 if getattr(l, "parent", None) else
                                                 bpy.path.abspath(l.filepath))]
    sc = bpy.context.scene
    if sc.camera is not None:
        sc.render.engine = "CYCLES"
        sc.cycles.device = "CPU"
        sc.cycles.samples = 2
        sc.render.resolution_percentage = 100
        sc.render.filepath = os.path.join(os.path.dirname(blend), "work_frame.png")
        t = time.time()
        bpy.ops.render.render(write_still=True)
        RES["render_seconds"] = round(time.time() - t, 2)
        RES["frame_bytes"] = os.path.getsize(sc.render.filepath)
    RES["dir_after"] = sorted(walk(os.path.dirname(blend)))


def _failsafe(pkgparent):
    sys.path.insert(0, pkgparent)
    from failsafe import cli
    code, out = cli.run(["--json"])
    return code, json.loads(out)


def m_failsafe(blend, pkgparent):
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    code, rep = _failsafe(pkgparent)
    RES["exit"] = code
    RES["checks"] = [{"id": c.get("id"), "scene": c.get("scene"), "status": c.get("status"),
                      "detail": " | ".join(str(x.get("message", ""))[:160] for x in (c.get("findings") or []))[:400]}
                     for c in rep.get("checks", [])]
    RES["overall"] = rep.get("overall")


def m_ordinary(blend, pkgparent, root):
    import subprocess
    calls = []
    orig = subprocess.Popen.__init__

    def spy(self, *a, **k):
        calls.append(str(a[0] if a else k.get("args"))[:200])
        return orig(self, *a, **k)
    subprocess.Popen.__init__ = spy
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    before = walk(root)
    code, rep = _failsafe(pkgparent)
    after = walk(root)
    RES["exit"] = code
    RES["subprocess_calls"] = calls
    RES["changed_by_scan"] = sorted(k for k in set(before) | set(after)
                                    if before.get(k) != after.get(k))


def main():
    try:
        a = ARGS[1:-1]
        if MODE == "build_sim":
            m_build_sim(a[0])
        elif MODE == "build_nested":
            m_build_nested(a[0])
        elif MODE == "build_large":
            m_build_large(a[0], a[1])
        elif MODE == "build_equiv":
            m_build_equiv(a[0])
        elif MODE == "build_twoscene":
            m_build_twoscene(a[0])
        elif MODE == "inspect":
            m_inspect(a[0])
        elif MODE == "rna":
            m_rna()
        elif MODE == "work":
            m_work(a[0], a[1], a[2])
        elif MODE == "failsafe":
            m_failsafe(a[0], a[1])
        elif MODE == "ordinary":
            m_ordinary(a[0], a[1], a[2])
        elif MODE in ("crash", "hang"):
            with open(os.path.join(a[0], "partial_%s.bin" % MODE), "wb") as fh:
                fh.write(b"x" * 1024)
            RES["wrote"] = True
            save()
            if MODE == "crash":
                os._exit(134)
            time.sleep(3600)
        RES["ok"] = True
    except Exception as exc:
        RES["ok"] = False
        RES["error"] = "%s: %s" % (type(exc).__name__, exc)
        RES["tb"] = traceback.format_exc()[-1500:]
    save()


main()
