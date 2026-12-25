# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01. Test the last operation, including the root and interruption."""
import os
from pathlib import Path
import stat
import tempfile
import traceback
from unittest.mock import patch


def owned_tests():
    from failsafe import protect as p
    from audit01_option_b import state
    rows = []

    def check(label, fn):
        try:
            detail = fn()
        except Exception:
            rows.append(("Disposal " + label, False, traceback.format_exc()[-750:], "safe"))
        else:
            rows.append(("Disposal " + label, True, detail or "safe", "safe"))

    def expect(ok, reason):
        if not ok:
            raise AssertionError(reason)

    def native():
        if not p.IS_WIN:
            return "Windows-only"
        from audit01_volume import hosted_volume
        # Leave the image in the ephemeral job directory for host teardown.
        # Never recursively clean a potentially mounted fixture.
        base = Path(tempfile.mkdtemp(dir=os.environ["RUNNER_TEMP"], prefix="fs-vhd-"))
        hosted_volume(p, base.resolve())
        return "native exFAT rejected"
    check("mounted unsupported storage inside NTFS (Windows)", native)

    def held_volume():
        # A supported drive name alone must not override the open file.
        from unittest.mock import Mock
        import ctypes
        import ntpath
        k = Mock()
        def location(path, buf, size):
            buf.value = "C:\\"
            return 1
        def describe(fs, number):
            def details(handle, label, n, serial, length, flags, name, size):
                ctypes.cast(serial, ctypes.POINTER(ctypes.c_uint32))[0] = number
                name.value = fs
                return 1
            return details
        k.GetDriveTypeW.return_value = 3
        k.GetVolumePathNameW.side_effect = location
        k.GetVolumeInformationW.side_effect = describe("NTFS", 42)
        with patch.object(p, "_win", lambda: (ctypes, None, k, None, None)), \
                patch.object(os.path, "splitdrive", ntpath.splitdrive):
            path = "C:\\work\\data"
            k.GetVolumeInformationByHandleW.side_effect = describe("NTFS", 42)
            expect(p._win_fs_kind(path, handle=123) == "fixed:NTFS", "valid volume")
            for fn in (describe("exFAT", 42), describe("NTFS", 43),
                       describe("", 42), lambda *a: 0, OSError("no information")):
                k.GetVolumeInformationByHandleW.side_effect = fn
                expect(p._win_fs_kind(path, handle=123).startswith("unknown"),
                       "unverified open volume accepted")
    check("open file and named volume must agree", held_volume)

    with tempfile.TemporaryDirectory(prefix="fs_lifetime_") as base:
        temp = Path(base).resolve()
        scratch = temp / "scratch"
        scratch.mkdir()
        with patch.object(p, "work_base", lambda: str(scratch)):
            def unsupported():
                import bpy
                from failsafe import protected_scan, scene_eval, test_render
                # Model lack of an identity-safe disposal primitive on Windows
                # too. Do not substitute the workspace or its cleanup.
                with patch.object(p, "IS_WIN", False), \
                        patch.object(p, "_register_dir", wraps=p._register_dir) as create, \
                        patch.object(p, "run", side_effect=AssertionError("worker launched")) as run:
                    before = state(scratch)
                    for tag in ("probe", "scan", "testrender", "eval"):
                        try:
                            p.new_workdir(tag)
                        except p.Refused as exc:
                            expect("safe cleanup" in exc.reason, exc.reason)
                        else:
                            raise AssertionError("allocated unsupported workspace: " + tag)
                    # Exercise the real POSIX feature entry points. Windows
                    # containment itself cannot run under the simulated flag.
                    if os.name == "posix":
                        bpy.ops.wm.read_factory_settings(use_empty=True)
                        bpy.ops.mesh.primitive_cube_add()
                        scene = bpy.context.scene
                        obj = bpy.context.object
                        project = temp / "project"
                        project.mkdir()
                        top = project / "untouched.blend"
                        top.write_bytes(b"not opened")
                        snapshot = state(project)
                        with patch.dict(p._VERIFIED, clear=True):
                            decision = p.verify(bpy.app.binary_path, force=True)["decision"]
                            expect(decision.startswith("refuse:") and
                                   "safe cleanup" in decision, decision)
                            try:
                                protected_scan.build(str(top), bpy.app.binary_path,
                                                     tuple(bpy.app.version[:3]))
                            except p.Refused as exc:
                                expect("safe cleanup" in exc.reason, exc.reason)
                            else:
                                raise AssertionError("unsupported scan started")
                            render = test_render.start_test_render()
                            expect(render["status"] == "not run" and
                                   "safe cleanup" in render["message"], render)
                            result = scene_eval.evaluate({scene.name: [obj]})
                            expect("safe cleanup" in (result.error or "") and
                                   obj.name in result.unknown[scene.name], result.error)
                        expect(state(project) == snapshot, "input changed")
                    expect(not create.called and not run.called and state(scratch) == before,
                           "made scratch files or started a worker before refusal")
            check("unsupported cleanup stops before setup", unsupported)

            def no_name_removal():
                if p.IS_WIN:
                    return "Windows uses disposition by handle"
                base = temp / "retained"
                base.mkdir()
                child = base / "folder"
                child.mkdir()
                item = base / "item"
                item.write_bytes(b"keep")
                before = state(base)
                for target in (item, child):
                    pin = os.open(target, os.O_RDONLY)
                    try:
                        try:
                            p._remove_one(str(target), pin, target == child)
                        except p.Refused as exc:
                            expect("safe cleanup" in exc.reason, exc.reason)
                        else:
                            raise AssertionError("used a name for deletion")
                    finally:
                        os.close(pin)
                expect(state(base) == before, "changed a retained entry")
            check("an open descriptor alone never authorizes removal by name", no_name_removal)

            def ordinary():
                import bpy
                import fixtures
                from failsafe import engine, handlers
                fixtures.build_01_fail()
                before = state(scratch)
                with patch.object(p, "new_workdir", wraps=p.new_workdir) as create:
                    results = engine.run_all(bpy.context)
                    report = handlers.run_render_check(bpy.context.scene, profile="default")
                expect(any(r.check_id == 1 and r.status == engine.Status.WARNING
                           for r in results), "lost the scale warning")
                expect(report["warning"] and report["problem"] and not report["cleanup"],
                       report)
                expect(not create.called and state(scratch) == before, "used scratch storage")
            check("open scene and pre-render checks still flag unapplied scale", ordinary)

            def final_window(kind):
                if p.IS_WIN:
                    return "Windows uses disposition by handle"
                # A real, unrelated entry with known identity, mode, contents
                # and mtime. Interpose at the actual Python removal primitive,
                # after any number of checks/renames, including a retired name.
                project = temp / ("user-" + kind)
                project.mkdir()
                foreign = project / "unrelated.blend"
                if kind == "file":
                    foreign.write_bytes(b"BLENDER not scratch")
                else:
                    foreign.mkdir()
                snapshot = state(foreign)
                work = Path(p.new_workdir("last"))
                dest = work / "inspect_1" / "copy.blend"
                p.held_write(str(dest), b"owned")
                mark = list(p.CLEANUP_LEFT)
                which = {"file": dest, "child": dest.parent, "root": work}[kind]
                old = which.stat()
                name = "unlink" if kind == "file" else "rmdir"
                remove = getattr(os, name)
                injected = []

                def interleave(path, *, dir_fd=None):
                    if os.path.samestat(os.stat(path, dir_fd=dir_fd, follow_symlinks=False), old):
                        os.rename(path, project / "saved", src_dir_fd=dir_fd)
                        os.rename(foreign, path, dst_dir_fd=dir_fd)
                        injected.append(True)
                    return remove(path, dir_fd=dir_fd)

                with patch.object(os, name, interleave):
                    gone = p.rmtree_force(str(work))
                if injected:
                    survivors = [f for f in scratch.rglob("*")
                                 if f.lstat().st_ino == snapshot["."][0]]
                    expect(len(survivors) == 1 and state(survivors[0]) == snapshot,
                           "removed or modified an unrelated " + kind)
                    expect(not gone and p.left_since(mark), "failure not reported")
                else:
                    expect(gone and not work.exists() and state(foreign) == snapshot,
                           "uncontended cleanup or preservation failed")
            for kind in ("file", "child", "root"):
                check("last operation preserves unrelated " + kind,
                      lambda k=kind: final_window(k))

            def positive():
                before = set(scratch.iterdir())
                path = p.new_workdir("owned")
                item = os.path.join(path, "sub", "cache")
                p.held_write(item, b"frame")
                os.chmod(item, stat.S_IREAD)
                with open(item, "rb") as f:
                    expect(f.read() == b"frame", "control did not stage")
                expect(p.rmtree_force(path) and not os.path.lexists(path) and
                       set(scratch.iterdir()) == before, "left ordinary read-only work")
            check("normal read-only cleanup remains functional", positive)

            def probe():
                if p.IS_WIN:
                    return "POSIX-only"
                import bpy
                before = state(scratch)
                outcome = p.verify(bpy.app.binary_path, force=True)
                expect(state(scratch) == before, "probe changed temporary storage")
                expect(outcome["decision"] == "protected", outcome["decision"])
            check("runtime probe needs no named POSIX canaries", probe)
    return rows
