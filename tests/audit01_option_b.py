# SPDX-License-Identifier: GPL-3.0-or-later
"""Option B. Run in the official Blender matrix, with disposable fixtures only."""
import ast
import contextlib
import hashlib
import io
import os
from pathlib import Path
import signal
import stat
import tempfile
import threading
import time
from unittest.mock import patch


def state(base):
    def record(p):
        st = p.lstat()
        h = os.readlink(p) if p.is_symlink() else (
            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
        return (st.st_ino, stat.S_IMODE(st.st_mode), st.st_mtime_ns, h)
    return {str(p.relative_to(base)): record(p) for p in [base, *base.rglob("*")]}


def option_b_tests():
    import bpy
    from failsafe import handlers, location, manifest, protect as p
    from failsafe import protected_scan as ps, test_render as tr
    import audit01_round8 as r8
    rows = []

    def check(label, fn):
        try:
            fn()
        except Exception:
            import traceback
            rows.append(("Option B " + label, False, traceback.format_exc()[-650:], "ok"))
        else:
            rows.append(("Option B " + label, True, "ok", "ok"))

    def expect(ok, why):
        if not ok:
            raise AssertionError(why)

    def refused(call):
        try:
            call()
        except (OSError, p.Refused):
            return
        raise AssertionError("accepted unsafe operation")

    with tempfile.TemporaryDirectory(prefix="fs_option_b_") as base:
        root = Path(base).resolve() / "fixtures"
        root.mkdir()
        temp = root.parent / "scratch"
        temp.mkdir()
        victim = root / "project"
        victim.mkdir()
        shot = victim / "original.blend"
        shot.write_bytes(b"BLENDER original")
        with patch.object(p, "work_base", lambda: str(temp)):
            def moved():
                for link in [False, True]:
                    w = Path(p.new_workdir("moved"))
                    p.held_write(str(w / "copy.blend"), b"copy")
                    away = w.with_suffix(".aside")
                    from audit01_closure import move_workspace
                    move_workspace(p, str(w), str(away))
                    if link:
                        try:
                            w.symlink_to(victim, target_is_directory=True)
                        except OSError:
                            if os.name != "nt":
                                raise
                            w.mkdir()
                    before = state(victim)
                    mark = list(p.CLEANUP_LEFT)
                    expect(not p.rmtree_force(str(w)), "silent removal")
                    expect(state(victim) == before and (away / "copy.blend").exists()
                           and p.left_since(mark) and str(w) not in p._CREATED and
                           (not link or os.path.lexists(w)), "move not reported or data lost")
            check("moved roots, replacements and retained copies", moved)

            def replaced():
                for name in ("inspect_1", "m", "code", "out", "tmp"):
                    w = Path(p.new_workdir("replace"))
                    d = w / name
                    p.held_makedirs(str(d))
                    if name == "inspect_1":
                        expect(p.rmtree_force(str(d)), "control cleanup")
                    else:
                        d.rename(w / "aside")
                    d.mkdir()
                    (d / "other.blend").write_bytes(b"project")
                    before = state(d)
                    expect(not p.rmtree_force(str(w)), "removed replacement")
                    p.sweep_stale(min_age=0)
                    expect(state(d) == before, name)
            check("retired inspection names and every working directory survive substitution", replaced)

            def collide():
                w = Path(p.new_workdir("racedir"))
                target = w / "inspect_1"
                before = {}
                real = p._register_dir
                def interrupt(path, fd):
                    real(path, fd)
                    target.mkdir()
                    (target / "existing.blend").write_bytes(b"existing")
                    before.update(state(target))
                with patch.object(p, "_register_dir", interrupt):
                    refused(lambda: p.make_owned_dir(str(target)))
                expect(before and state(target) == before and not p.rmtree_force(str(w))
                       and state(target) == before, "published over an existing directory")
            check("directory registration never adopts a competing project", collide)

            def hostile_file():
                for name in (p.DIRS_FILE, "child.log", "f_write", "frame.bphys",
                             "manifest.json", "snapshot.blend"):
                    w = Path(p.new_workdir("collision"))
                    dst = w / name
                    os.link(shot, dst)
                    before = state(victim)
                    if name == p.DIRS_FILE:
                        with contextlib.suppress(OSError, p.Refused):
                            p.make_owned_dir(str(w / "inspect_1"))
                    else:
                        refused(lambda: p.copy_checked(str(shot), str(dst)))
                        refused(lambda: p.held_write(str(dst), b"new bytes"))
                    expect(not p.rmtree_force(str(w)), "unknown entry removed")
                    expect(dst.samefile(shot) and state(victim) == before, name)
            check("bookkeeping, copy, log, probe and staging collisions", hostile_file)

            def swapped_file():
                w = Path(p.new_workdir("swapfile"))
                dst = w / "payload.json"
                p.held_write(str(dst), b"payload")
                dst.unlink()
                dst.write_bytes(b"user data")
                before = state(w)
                expect(not p.rmtree_force(str(w)), "replacement removed")
                expect(state(w) == before, "replacement or marker changed")
            check("foreign file at a recorded name is preserved", swapped_file)

            def rewritten():
                w = Path(p.new_workdir("rewrite"))
                copy = w / "copy.blend"
                p.held_write(str(copy), b"test")
                meta = copy.stat()
                copy.write_bytes(b"user")
                os.utime(copy, ns=(meta.st_atime_ns, meta.st_mtime_ns))
                before = state(w)
                refused(lambda: p.verify_tree(str(w)))
                expect(not p.rmtree_force(str(w)) and state(w) == before,
                       "changed bytes deleted despite stable identity, size and mtime")
            check("an in-place rewrite invalidates staged inputs and cleanup", rewritten)

            def bad_marker():
                w = Path(p.new_workdir("marker"))
                p.held_write(str(w / "copy.blend"), b"mine")
                (w / p.OWNER_FILE).write_bytes(b"wrong")
                before = state(w)
                expect(not p.rmtree_force(str(w)) and state(w) == before, "damaged record")
            check("unreadable ownership refuses before deletion", bad_marker)

            def interruption():
                if os.name == "nt":
                    return
                done = threading.Event()
                threads = [threading.Thread(target=done.wait) for _ in range(8)]
                before = set(temp.iterdir())
                start = time.monotonic()
                real = p._write_record_fd
                old = signal.signal(signal.SIGINT, signal.default_int_handler)
                try:
                    for t in threads:
                        t.start()

                    def during(*args):
                        os.kill(os.getpid(), signal.SIGINT)
                        return real(*args)
                    with patch.object(p, "_write_record_fd", during):
                        for i in range(32):
                            try:
                                p.new_workdir("threaded")
                            except KeyboardInterrupt:
                                continue
                            raise AssertionError("lost interrupt %d" % i)
                finally:
                    try:
                        # Blender can supply a native handler (Python returns
                        # None). Use the same fallback as the round 10 fixture.
                        signal.signal(signal.SIGINT, signal.SIG_DFL if old is None else old)
                    finally:
                        done.set()
                        for t in threads:
                            if t.ident is not None:
                                t.join(2)
                        expect(not any(t.is_alive() for t in threads), "threads still waiting")
                expect(time.monotonic() - start < 15 and set(temp.iterdir()) == before,
                       "unbounded or incomplete cancellation")
            check("SIGINT with eight live threads, 32 repetitions (POSIX)", interruption)

            def dependency_order():
                libs, restore = r8._env(p, ps)
                try:
                    top = r8._blend(str(root / "top.blend"), "top")
                    r8._blend(str(root / "mid" / "mid.blend"), "mid")
                    r8._blend(str(root / "leaf" / "leaf.blend"), "leaf")
                    abs_in = str(root / "abs.mdd")
                    missing = str(root / "abs" / "mesh.mdd")
                    libs["leaf.blend"] = {"caches": [{"kind": "point", "disk": True}],
                                          "inputs": [abs_in, missing]}
                    libs["mid.blend"] = {"libraries": [{"filepath": "//../leaf/leaf.blend"}]}
                    both = [{"filepath": "//leaf/leaf.blend"}, {"filepath": "//mid/mid.blend"}]
                    folder = root / "mid" / "blendcache_mid"
                    folder.mkdir()
                    (folder / "frame.bphys").write_bytes(b"frame")
                    for order in (both, both[::-1]):
                        libs["top.blend"] = {"libraries": order}
                        proj = ps.build(top, "blender", (5, 2, 3))
                        try:
                            expect(str(folder) in proj.tree_sigs, "intermediate omitted")
                            expect(str(folder.with_name("blendcache_leaf")) in proj.cache_dests,
                                   "alternate linked name omitted")
                            expect(proj.changed() is None, "unexpected drift")
                        finally:
                            proj.cleanup()
                        for dst in (folder / "manifest.json", Path(abs_in), Path(missing).parent):
                            result = r8._scan_to(ps, top, str(dst))
                            expect(result[0] == "refused" and not dst.exists(), result)
                finally:
                    restore()
            check("shared dependency both orders, absolute inputs and missing parents", dependency_order)

            def expanded_inputs():
                from audit01_closure import _scan_env
                cfg, restore = _scan_env(p, ps)
                try:
                    top = r8._blend(str(root / "expanded.blend"), "expanded")
                    missing = root / "frames" / "image_0050.png"
                    other = root / "image_0020.png"
                    cfg["reserved"] = [[str(missing), str(other)], []]
                    for dst in (missing.parent, other):
                        result = r8._scan_to(ps, top, str(dst))
                        expect(result[0] == "refused" and not dst.exists(), result)
                    cfg["reserved"] = None
                    dst = root / "unconfirmed.json"
                    expect(r8._scan_to(ps, top, str(dst))[0] == "refused" and
                           not dst.exists(), "missing result inventory accepted")
                finally:
                    restore()
            check("worker-expanded frame names and missing parents are reserved", expanded_inputs)

            def links():
                if os.name == "nt":
                    return
                proj = root / "drive" / "deep" / "proj"
                proj.mkdir(parents=True)
                alias = root / "alias"
                alias.symlink_to(proj)
                (proj / "renders").symlink_to("../scratch/renders")
                scratch = proj.parent / "scratch"
                scratch.write_bytes(b"blocker")
                expect(location.place_of(str(alias / "renders"))["kind"] == "file",
                       "wrong relative parent")
                (root / "jump").symlink_to(proj)
                (root / "out").symlink_to("jump/../renders")
                actual = proj.parent / "renders"
                actual.mkdir()
                actual.chmod(0o555)
                try:
                    place = location.place_of(str(root / "out"))
                    expect(place == location.place_of(str(actual)) and place["anc"] == str(actual),
                           place)
                    import shutil
                    from types import SimpleNamespace
                    from failsafe import checks_render as cr
                    bpy.ops.wm.read_factory_settings(use_empty=True)
                    ctx = SimpleNamespace(scene=bpy.context.scene, role=cr.ROLE_RENDER)
                    ctx.scene.render.filepath = str(root / "out" / "frame")
                    def measure(fd):
                        same = os.path.samestat(os.fstat(fd), actual.stat())
                        return SimpleNamespace(free=0 if same else 10**15)
                    def result(status, *a, **kw):
                        return status
                    with patch.object(shutil, "disk_usage", measure):
                        expect(cr.c30_output_location(ctx, result) == [cr.Status.FAIL],
                               "false writable verdict")
                        expect(cr.c36_disk_space(ctx, result) == [cr.Status.WARNING],
                               "free space came from another folder")
                finally:
                    actual.chmod(0o755)
            check("relative links expand before parent traversal (POSIX)", links)

            def volume():
                import ctypes
                import ntpath
                from unittest.mock import Mock
                k = Mock()
                k.GetDriveTypeW.return_value = 3
                def fs(_r, _a, _b, _c, _d, _e, buf, size):
                    buf.value = "NTFS"
                    return 1
                k.GetVolumeInformationW.side_effect = fs
                with patch.object(p, "_win", lambda: (ctypes, None, k, None, None)), \
                        patch.object(os.path, "splitdrive", ntpath.splitdrive):
                    for mode in (False, True, OSError("lookup failed")):
                        k.GetVolumePathNameW.side_effect = [mode]
                        expect(p._win_fs_kind("C:\\mnt\\out").startswith("unknown"), mode)
                expect(not k.GetDriveTypeW.called, "used drive root")
            check("failed, empty and exceptional volume lookup", volume)

            def warnings():
                with patch.object(tr, "stop_all", lambda: [{"cleanup_left": ["retained-copy"]}]):
                    msg = io.StringIO()
                    with contextlib.redirect_stderr(msg):
                        handlers.failsafe_stop_test_renders(None)
                    expect("retained-copy" in msg.getvalue(), msg.getvalue())
                def earlier(*args):
                    p._note_left("probe-left", "test")
                from failsafe import scene_eval as se
                with patch.object(p, "require", earlier), \
                        patch.object(se, "snapshot_would_touch_project", lambda: ["fluid"]):
                    msg = tr.user_message(tr.start_test_render())
                    expect("probe-left" in msg, msg)
            check("load/unregister and early cache refusal retain cleanup notices", warnings)

            def inventory_race():
                from failsafe import engine, scene_eval as se
                from audit01_closure import move_workspace
                bpy.ops.wm.read_factory_settings(use_empty=True)
                scene = bpy.context.scene
                scene.frame_start, scene.frame_end = 1, 5
                bpy.ops.mesh.primitive_ico_sphere_add()
                em = bpy.context.object
                em.modifiers.new("P", "PARTICLE_SYSTEM")
                em.particle_systems[0].settings.frame_end = 5
                pc = em.particle_systems[0].point_cache
                pc.frame_end = 5
                project = root / "baked"
                project.mkdir()
                bpy.ops.wm.save_as_mainfile(filepath=str(project / "baked.blend"))
                pc = em.particle_systems[0].point_cache
                pc.use_disk_cache = True
                with bpy.context.temp_override(scene=scene, point_cache=pc, object=em,
                                               active_object=em):
                    bpy.ops.ptcache.bake(bake=True)
                bpy.ops.wm.save_mainfile()
                expect(pc.is_baked and list(project.rglob("*.bphys")), "missing bake")
                cache = project / "blendcache_baked"
                before = state(project)
                with patch.object(p, "work_base", lambda: str(cache)), \
                        patch.object(p, "new_workdir", wraps=p.new_workdir) as create, \
                        patch.object(p, "require", wraps=p.require) as probe:
                    test = tr.start_test_render()
                    if not isinstance(test, dict):
                        test.cancel()
                        raise AssertionError("a test render started with TEMP in the cache")
                    ev = se.evaluate({scene.name: [em]})
                    expect(test["status"] == "not run" and ev.error and
                           not create.called and not probe.called and state(project) == before,
                           "used the simulation cache as scratch space")
                bg = bpy.data.scenes.new("Background")
                ob = bpy.data.objects.new("Animated", bpy.data.meshes.new("Cloth"))
                bg.collection.objects.link(ob)
                ob.modifiers.new("Cloth", "CLOTH")
                ob.keyframe_insert("scale", frame=1)
                scene.background_set = bg
                real_new, real_state = p.new_workdir, se.cache_state
                for run in (lambda: engine.run_all(bpy.context),
                            lambda: handlers.run_render_check(scene)):
                    opened, original = [], {}
                    def record(tag):
                        work = real_new(tag)
                        if tag == "eval":
                            opened.append(work)
                        return work
                    def swap(dirs):
                        got = real_state(dirs)
                        if not original and opened:
                            w = opened[-1]
                            move_workspace(p, w, w + "_aside")
                            if p.IS_WIN:
                                os.mkdir(w)
                            else:
                                os.symlink(victim, w)
                            for name in ("snapshot.blend", "snapshot.blend1", "transforms.json"):
                                (Path(w) / name).write_bytes(b"existing project data")
                            original.update(state(Path(w).resolve()))
                        return got
                    before = state(project)
                    mark = list(p.CLEANUP_LEFT)
                    with patch.object(p, "new_workdir", record), patch.object(se, "cache_state", swap):
                        result = run()
                    expect(result and original and len(opened) == 1 and p.left_since(mark)
                           and state(Path(opened[-1]).resolve()) == original and
                           state(project) == before, ("inventory swap", len(opened), bool(original)))
                bpy.ops.wm.read_factory_settings(use_empty=True)
            check("Scan Scene and pre-render during baked-cache inventory preserve every file",
                  inventory_race)

            def standalone():
                bpy.ops.wm.read_factory_settings(use_empty=True)
                bpy.ops.mesh.primitive_cube_add()
                obj = bpy.context.object
                obj.modifiers.new("Waves", "OCEAN").filepath = "//ocean"
                obj.modifiers.new("Mesh", "MESH_CACHE").filepath = str(root / "mesh.mdd")
                source = root / "notes.txt"
                source.write_text("ordinary project notes", encoding="utf-8")
                note = bpy.data.texts.load(str(source))
                note.filepath = "//notes.txt"
                bpy.ops.wm.save_as_mainfile(filepath=str(root / "scene.blend"), relative_remap=False)
                saved = ps.build(str(root / "scene.blend"), bpy.app.binary_path, tuple(bpy.app.version))
                try:
                    copy = Path(saved.mirror_top).with_name("notes.txt")
                    expect(copy.read_bytes() == source.read_bytes() and not copy.samefile(source),
                           "relative asset was not staged independently")
                finally:
                    saved.cleanup()
                (root / "ocean").mkdir(exist_ok=True)
                before = state(root / "ocean")
                m = manifest.build()
                for dst in (root / "ocean" / "manifest.json", root / "mesh.mdd"):
                    refused(lambda: manifest.write(m, str(dst)))
                    expect(not dst.exists(), dst)
                dst = root / "accepted.json"
                manifest.write(m, str(dst))
                expect(state(root / "ocean") == before and dst.is_file(), "control")
                bpy.ops.wm.read_factory_settings(use_empty=True)
            check("real Blender standalone Ocean and Mesh Cache export, positive control", standalone)

            def policy():
                bad = []
                for f in Path(p.__file__).parent.glob("*.py"):
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                    for node in ast.walk(tree):
                        if not isinstance(node, ast.Call):
                            continue
                        name = ast.unparse(node.func)
                        if name.endswith(("save_as_mainfile", "save_mainfile", "libraries.write")):
                            bad.append((f.name, node.lineno, name))
                        if f.name == "protect.py":
                            continue
                        if name in {"os.mkdir", "os.makedirs", "os.unlink", "os.remove",
                                    "os.rmdir", "os.rename", "os.replace", "shutil.copy2",
                                    "shutil.copyfile", "shutil.rmtree", "tempfile.mkdtemp"} or (
                                name == "open" and len(node.args) > 1 and
                                any(c in str(getattr(node.args[1], "value", "")) for c in "xwa+")):
                            bad.append((f.name, node.lineno, name))
                expect(not bad, bad)
            check("central file access and no Blender session saves", policy)
    return rows
