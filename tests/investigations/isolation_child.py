# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 isolation investigation helper (CI only; never run Blender locally).

    blender -b --factory-startup -P tests/isolation_child.py -- build <root> <kind>
    blender -b --factory-startup -P tests/isolation_child.py -- exp <root> <kind> <mode> <out.json>

<root> holds everything a project can reference, so one snapshot of <root> sees any
write to the project, its libraries, an absolute cache folder or a symlink target:

    proj/<kind>.blend      the file a batch scan would open
    proj/blendcache_*      relative point caches (rel, symlink)
    lib/lib.blend + lib/blendcache_lib    a linked library with its own cache (linked)
    abscache/              a fluid cache at an ABSOLUTE path (absfluid)
    outside/blendcache_symlink           target of a symlinked cache folder (symlink)

Every cache is UNBAKED, on disk, and filled by playing frames 1-20 (the case
Blender's open-time reset deletes).

Modes, each in a fresh child on a freshly built <root>:
    open_orig       open the original file (scripts off) and evaluate: the control
    open_copy       copy only the .blend to a temp folder outside <root>, open that
    open_copy_tree  copy the proj/ folder (symlinks kept as links) to a temp folder
    preread_append  never open: blank session, bpy.data.libraries.load(link=False)
                    the file's objects (not put in any scene, nothing evaluated)
    preread_link    the same with link=True
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def snapshot(p):
    out = {}
    for root, _dirs, files in os.walk(p):
        for f in files:
            fp = os.path.join(root, f)
            try:
                with open(fp, "rb") as fh:
                    h = hashlib.sha256(fh.read()).hexdigest()
                st = os.stat(fp)
                out[os.path.relpath(fp, p).replace(os.sep, "/")] = (
                    st.st_size, h, st.st_mtime_ns)
            except OSError as exc:
                out[os.path.relpath(fp, p).replace(os.sep, "/")] = (
                    -1, "unreadable: %s" % exc, 0)
    return out


def diff(a, b):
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


def _particles(name, loc=(0.0, 0.0, 0.0)):
    bpy.ops.mesh.primitive_ico_sphere_add(location=loc)
    ob = bpy.context.active_object
    ob.name = name
    ps = ob.modifiers.new("P", "PARTICLE_SYSTEM").particle_system
    ps.settings.count = 50
    ps.settings.frame_end = 5
    return ob, ps


def _play_and_save(sc):
    for f in range(1, 21):
        sc.frame_set(f)
    sc.frame_set(1)
    bpy.ops.wm.save_mainfile()


def _clean_backups(d):
    for f in os.listdir(d):
        if f.endswith(".blend1"):
            os.remove(os.path.join(d, f))


def build(root, kind):
    proj = os.path.join(root, "proj")
    os.makedirs(proj, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 20
    if kind in ("rel", "symlink"):
        _ob, ps = _particles("Live")
        path = os.path.join(proj, kind + ".blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        ps.point_cache.use_disk_cache = True
        _play_and_save(sc)
        if kind == "symlink":
            outside = os.path.join(root, "outside")
            os.makedirs(outside, exist_ok=True)
            real = os.path.join(outside, "blendcache_symlink")
            link = os.path.join(proj, "blendcache_symlink")
            shutil.move(link, real)
            os.symlink(os.path.join("..", "outside", "blendcache_symlink"), link,
                       target_is_directory=True)
    elif kind in ("linked", "linkedsim"):
        lib_dir = os.path.join(root, "lib")
        os.makedirs(lib_dir, exist_ok=True)
        _ob, ps = _particles("LibLive")
        lib_path = os.path.join(lib_dir, "lib.blend")
        bpy.ops.wm.save_as_mainfile(filepath=lib_path)
        ps.point_cache.use_disk_cache = True
        _play_and_save(sc)
        _clean_backups(lib_dir)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = 1, 20
        path = os.path.join(proj, kind + ".blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)       # so the link is relative
        b0 = snapshot(lib_dir)
        with bpy.data.libraries.load(lib_path, link=True, relative=True) as (s, d):
            d.objects = ["LibLive"]
        b1 = snapshot(lib_dir)
        for ob in d.objects:
            sc.collection.objects.link(ob)
        bpy.context.evaluated_depsgraph_get()
        b2 = snapshot(lib_dir)
        if kind == "linkedsim":
            sim = bpy.data.scenes.new("Sim")
            me = bpy.data.meshes.new("AnimMesh")
            me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0)], [], [(0, 1, 2)])
            anim = bpy.data.objects.new("Anim", me)
            sim.collection.objects.link(anim)
            anim.modifiers.new("Col", "COLLISION")
            anim.keyframe_insert("location", frame=1)
            anim.location = (0.0, 0.0, 5.0)
            anim.keyframe_insert("location", frame=20)
        bpy.ops.wm.save_mainfile()
        b3 = snapshot(lib_dir)
        with open(os.path.join(root, "build_log.json"), "w") as fh:
            json.dump({"lib_files_played": len(b0), "link": diff(b0, b1),
                       "eval": diff(b1, b2), "save": diff(b2, b3)}, fh)
    elif kind == "absfluid":
        absdir = os.path.join(root, "abscache")
        os.makedirs(absdir, exist_ok=True)
        bpy.ops.mesh.primitive_cube_add(size=2.0)
        dom = bpy.context.active_object
        dom.name = "Domain"
        dm = dom.modifiers.new("F", "FLUID")
        dm.fluid_type = "DOMAIN"
        ds = dm.domain_settings
        ds.domain_type = "GAS"
        ds.resolution_max = 8
        ds.cache_type = "REPLAY"
        ds.cache_frame_start, ds.cache_frame_end = 1, 20
        ds.cache_directory = absdir                        # ABSOLUTE
        bpy.ops.mesh.primitive_ico_sphere_add(radius=0.3)
        fl = bpy.context.active_object
        fl.name = "Flow"
        fm = fl.modifiers.new("F", "FLUID")
        fm.fluid_type = "FLOW"
        fm.flow_settings.flow_type = "SMOKE"
        path = os.path.join(proj, "absfluid.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, relative_remap=False)
        ds.cache_directory = absdir
        _play_and_save(sc)
    else:
        raise ValueError(kind)
    _clean_backups(proj)


def _describe():
    """What a session can see about where its caches and libraries live."""
    info = {"libraries": [], "caches": []}
    for lib in bpy.data.libraries:
        info["libraries"].append({"filepath": lib.filepath,
                                  "abs": bpy.path.abspath(lib.filepath),
                                  "exists": os.path.exists(bpy.path.abspath(
                                      lib.filepath, library=lib.library))})
    for ob in bpy.data.objects:
        for md in ob.modifiers:
            pcs = []
            if md.type == "PARTICLE_SYSTEM":
                pcs.append(md.particle_system.point_cache)
            elif getattr(md, "point_cache", None) is not None:
                pcs.append(md.point_cache)
            for pc in pcs:
                info["caches"].append({
                    "object": ob.name, "linked": ob.library is not None,
                    "disk": pc.use_disk_cache, "baked": pc.is_baked,
                    "external": pc.use_external, "filepath": pc.filepath,
                    "library_path": getattr(pc, "use_library_path", None)})
            if md.type == "FLUID" and md.fluid_type == "DOMAIN":
                ds = md.domain_settings
                info["caches"].append({
                    "object": ob.name, "linked": ob.library is not None,
                    "fluid_dir": ds.cache_directory,
                    "fluid_abs": os.path.isabs(ds.cache_directory),
                    "cache_type": ds.cache_type})
    return info


def exp(root, kind, mode, out_json):
    rec = {"kind": kind, "mode": mode, "version": list(bpy.app.version[:3]),
           "platform": sys.platform}
    orig = os.path.join(root, "proj", kind + ".blend")
    s0 = snapshot(root)
    rec["files_before"] = len(s0)
    try:
        if mode in ("open_orig", "open_copy", "open_copy_tree"):
            if mode == "open_orig":
                target = orig
            else:
                t = tempfile.mkdtemp(prefix="fs_iso_")
                if mode == "open_copy":
                    target = os.path.join(t, kind + ".blend")
                    shutil.copy2(orig, target)
                else:
                    shutil.copytree(os.path.join(root, "proj"),
                                    os.path.join(t, "proj"), symlinks=True)
                    target = os.path.join(t, "proj", kind + ".blend")
            s_pre = snapshot(root)
            rec["copy_step"] = diff(s0, s_pre)
            bpy.ops.wm.open_mainfile(filepath=target, load_ui=False,
                                     use_scripts=False)
            s1 = snapshot(root)
            rec["open"] = diff(s_pre, s1)
            bpy.context.evaluated_depsgraph_get()
            s2 = snapshot(root)
            rec["eval"] = diff(s1, s2)
            rec["seen"] = _describe()
        elif mode == "snapshot_child":
            # PHYS-04a / test-render shape: the user's session has the original open
            # (Blender's own open-time effects recorded as "open"), Failsafe saves a
            # copy with relative paths remapped to a temp folder, and a CHILD Blender
            # opens and evaluates that copy. "child" is what the child did.
            bpy.ops.wm.open_mainfile(filepath=orig, load_ui=False, use_scripts=False)
            s1 = snapshot(root)
            rec["open"] = diff(s0, s1)
            t = tempfile.mkdtemp(prefix="fs_isosnap_")
            snap = os.path.join(t, "snap.blend")
            bpy.ops.wm.save_as_mainfile(filepath=snap, copy=True, relative_remap=True,
                                        compress=False)
            s2 = snapshot(root)
            rec["eval"] = diff(s1, s2)
            import subprocess
            expr = ("import bpy; bpy.ops.wm.open_mainfile(filepath=%r, load_ui=False, "
                    "use_scripts=False); bpy.context.evaluated_depsgraph_get(); "
                    "[bpy.context.scene.frame_set(f) for f in (1, 5)]" % snap)
            p = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                                "--python-expr", expr], capture_output=True,
                               timeout=600)
            rec["child_rc"] = p.returncode
            rec["child"] = diff(s2, snapshot(root))
            rec["seen"] = _describe()
        elif mode in ("product_run_all", "product_test_render"):
            sys.path.insert(0, ROOT)
            bpy.ops.wm.open_mainfile(filepath=orig, load_ui=False, use_scripts=False)
            s1 = snapshot(root)
            rec["open"] = diff(s0, s1)
            bpy.context.evaluated_depsgraph_get()
            s2 = snapshot(root)
            rec["eval"] = diff(s1, s2)
            if mode == "product_run_all":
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
                rec["phys04a"] = [(r.check_id, str(r.status), r.message[:160])
                                  for r in res if "cache" in r.message.lower() or
                                  "snapshot" in r.message.lower()][:6]
            else:
                from failsafe import test_render
                r = test_render.run_test_render(frame=5)
                rec["test_render"] = [r.get("status"), (r.get("message") or "")[:200]]
            rec["child"] = diff(s2, snapshot(root))
            rec["seen"] = _describe()
        elif mode in ("preread_append", "preread_link"):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            with bpy.data.libraries.load(orig, link=(mode == "preread_link")) as (
                    s, d):
                rec["names"] = {"objects": list(s.objects),
                                "scenes": list(s.scenes)}
                d.objects = list(s.objects)
            s1 = snapshot(root)
            rec["open"] = diff(s0, s1)
            rec["seen"] = _describe()
            s2 = snapshot(root)
            rec["eval"] = diff(s1, s2)
        else:
            raise ValueError(mode)
        rec["ok"] = True
    except Exception as exc:
        rec["ok"] = False
        rec["error"] = "%s: %s" % (type(exc).__name__, exc)
    rec["total"] = diff(s0, snapshot(root))
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


if ARGS[0] == "build":
    build(ARGS[1], ARGS[2])
elif ARGS[0] == "exp":
    exp(ARGS[1], ARGS[2], ARGS[3], ARGS[4])
