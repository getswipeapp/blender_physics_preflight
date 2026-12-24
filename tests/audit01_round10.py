"""AUDIT-01 round-10 regressions (plain Python; no Blender needed).

Findings of the two outside reviews of ``ad02b93`` that can be exercised without
Blender (the in-session copy, the test render's Esc and quit handling and the
fluid start frame are tested inside Blender, in ``audit01_tests.py``):

F1  Cleanup of a throwaway folder deleted a folder put at the name of one of its
    sub-folders after that sub-folder's own cleanup had refused.
F2  The standalone manifest followed a link at ``<manifest>.tmp`` and could
    overwrite a .blend.
F3  Swapping the throwaway folder for a link redirected writes made by name.
F4  Checks #30/#36: a file in the way, a dangling output link and a folder
    without search permission were judged wrongly.
F5  A manifest could be written into a cache sub-folder reached through a link.
F6  A cache folder named after an intermediate library, and declared inputs
    that don't exist yet, were not protected.
F7  ``///cache`` was resolved differently by the protection and by Blender.
F8  The drive kind came from matching the path against the mount table, so a
    drive mounted over another at the same place was misjudged.
F10 A folder that couldn't be looked at was reported removed.
F11 An interruption while a throwaway folder was being made left it behind.

``round10_rows(protect, ps, tmp)`` returns (label, ok, got, want) rows. Run
directly (``python3 -I audit01_round10.py <repo>``) it uses a stand-in ``bpy``.
Every row fails on ``ad02b93`` and passes on its successor, except rows marked
"control", which must behave normally on both, and rows marked "n/a" on systems
without the feature."""
import importlib.util
import os
import shutil
import signal
import stat
import sys
import tempfile

IS_WIN = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
_HERE = os.path.dirname(os.path.abspath(__file__))


def _mod(name):
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(_HERE, name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[name] = mod
    return mod


def _R8():
    return _mod("audit01_round8")


def _with_base(protect, base):
    real = protect.work_base
    protect.work_base = lambda: base
    return lambda: setattr(protect, "work_base", real)


def _write(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(data)
    return p


def _tree(d):
    out = []
    for dp, dns, fns in os.walk(d):
        for n in dns + fns:
            out.append(os.path.relpath(os.path.join(dp, n), d))
    return sorted(out)


# ===================================================================== cleanup
def _cleanup_rows(protect, ps, tmp, add):
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    undo = _with_base(protect, base)
    try:
        # F1: a recorded sub-folder is moved away and an unrelated folder is put
        # at its name. Neither the inner nor the outer cleanup may touch it.
        top = protect.new_workdir("r10_child")
        sub = protect.make_owned_dir(os.path.join(top, "inspect_1"))
        _write(os.path.join(sub, "copy.blend"))
        away = os.path.join(tmp, "moved_away")
        os.rename(sub, away)
        os.mkdir(sub)
        victim = _write(os.path.join(sub, "victim.txt"), b"keep me")
        mark = list(protect.CLEANUP_LEFT)
        gone = protect.rmtree_force(top)
        kept = os.path.isfile(victim)
        noted = [x for x in protect.CLEANUP_LEFT if x not in mark]
        add("F1: a folder put at a recorded sub-folder's name survives the "
            "throwaway folder's cleanup, which reports it",
            kept and not gone and bool(noted),
            {"victim kept": kept, "cleanup said gone": gone, "noted": noted[:2]},
            "victim kept, not 'gone', noted")
        shutil.rmtree(top, ignore_errors=True)
        shutil.rmtree(away, ignore_errors=True)

        # F1 control: the same, unreplaced, is removed completely.
        top2 = protect.new_workdir("r10_ctl")
        sub2 = protect.make_owned_dir(os.path.join(top2, "inspect_1"))
        protect.held_write(os.path.join(sub2, "copy.blend"), b"x")
        gone2 = protect.rmtree_force(top2)
        add("F1 control: an unreplaced recorded sub-folder is removed with its "
            "throwaway folder", gone2 and not os.path.lexists(top2),
            {"gone": gone2, "exists": os.path.lexists(top2)}, "removed")

        # F10: a throwaway folder that can't be looked at (no search permission
        # on the folder above it) is never reported removed.
        if IS_WIN or IS_ROOT:
            add("F10: a throwaway folder that can't be looked at is reported left, "
                "never removed", True, "n/a (needs POSIX permissions, not root)",
                "n/a")
        else:
            outer = os.path.join(tmp, "locked")
            os.makedirs(outer)
            hidden = os.path.join(outer, "fs_work")
            os.makedirs(hidden)
            _write(os.path.join(hidden, "f.bin"))
            os.chmod(outer, 0)
            try:
                mark = list(protect.CLEANUP_LEFT)
                gone3 = protect.rmtree_force(hidden)
                noted3 = [x for x in protect.CLEANUP_LEFT if x not in mark]
            finally:
                os.chmod(outer, 0o700)
            add("F10: a throwaway folder that can't be looked at is reported left, "
                "never removed",
                not gone3 and bool(noted3) and os.path.isfile(
                    os.path.join(hidden, "f.bin")),
                {"said gone": gone3, "noted": noted3[:1]}, "left and noted")

        # F11: an interruption that arrives while the folder is being made.
        if IS_WIN:
            add("F11: an interruption while a throwaway folder is made leaves "
                "nothing behind", True, "n/a (POSIX signals)", "n/a")
        else:
            before = set(os.listdir(base))
            real = protect._write_record_fd

            def interrupted(fd, text):
                os.kill(os.getpid(), signal.SIGINT)
                return real(fd, text)
            protect._write_record_fd = interrupted
            # Python's own Ctrl+C handling (Blender may install another).
            old_h = signal.signal(signal.SIGINT, signal.default_int_handler)
            raised = None
            try:
                protect.new_workdir("r10_int")
            except KeyboardInterrupt:
                raised = "KeyboardInterrupt"
            except BaseException as exc:                       # noqa: BLE001
                raised = type(exc).__name__
            finally:
                protect._write_record_fd = real
                signal.signal(signal.SIGINT, old_h if old_h is not None
                              else signal.SIG_DFL)
            new = sorted(set(os.listdir(base)) - before)
            add("F11: an interruption while a throwaway folder is made leaves "
                "nothing behind", raised == "KeyboardInterrupt" and not new,
                {"raised": raised, "left": new}, "interrupted, nothing left")
    finally:
        undo()


# ================================================================ held folders
def _held_rows(protect, ps, tmp, add):
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    undo = _with_base(protect, base)
    try:
        # F3: the throwaway folder's name is swapped for a link to a project
        # folder. Name-based work must be refused, nothing written there.
        work = protect.new_workdir("r10_swap")
        project = os.path.join(tmp, "project")
        os.makedirs(project)
        _write(os.path.join(project, "shot.blend"), b"BLENDER")
        aside = work + "_aside"
        from audit01_closure import move_workspace
        move_workspace(protect, work, aside)
        refused = None
        try:
            os.symlink(project, work)
            try:
                protect.verify_held(work)
            except protect.Refused as exc:
                refused = exc.reason
        except (OSError, NotImplementedError) as exc:
            refused = "n/a (%s)" % exc
        add("F3: the throwaway folder swapped for a link to the project is "
            "noticed before Blender writes by name",
            bool(refused), refused, "refused")
        if os.path.islink(work):
            os.unlink(work)
        os.rename(aside, work)
        if work not in protect._HELD:
            work = protect.new_workdir("r10_control")

        # F3: a sub-folder replaced by a link: the write goes through the held
        # folders, never into the project.
        protect.held_makedirs(os.path.join(work, "out"))
        linked = True
        try:
            os.rename(os.path.join(work, "out"), os.path.join(work, "out_aside"))
            os.symlink(project, os.path.join(work, "out"))
        except (OSError, NotImplementedError):
            linked = False          # Windows may keep it from being moved
        err = None
        try:
            protect.held_write(os.path.join(work, "out", "payload.json"), b"{}")
        except (OSError, protect.Refused) as exc:
            err = type(exc).__name__
        add("F3: a write into a throwaway sub-folder replaced by a link never "
            "lands in the project",
            not linked or not os.path.exists(os.path.join(project, "payload.json")),
            {"project now": _tree(project), "error": err}, "project unchanged")

        # F3 control: ordinary held writes work.
        p = os.path.join(work, "a", "b", "c.txt")
        protect.held_write(p, b"ok")
        with open(p, "rb") as fh:
            ok = fh.read() == b"ok"
        try:
            protect.verify_held(work)
            vh = True
        except protect.Refused:
            vh = False
        add("F3 control: writing through the held throwaway folder works and it "
            "is still the folder made", ok and vh, {"written": ok, "verified": vh},
            "both")
        if os.path.islink(os.path.join(work, "out")):
            os.unlink(os.path.join(work, "out"))
        protect.rmtree_force(work)
    finally:
        undo()


# ================================================================ export guard
def _guard_rows(protect, ps, tmp, add):
    # F5: a cache folder holds a link to another folder (the mirror copied its
    # cache files from there): nothing may be published inside that folder.
    cache = os.path.join(tmp, "blendcache_shot")
    os.makedirs(cache)
    real_sub = os.path.join(tmp, "shared_cache")
    os.makedirs(real_sub)
    _write(os.path.join(real_sub, "frame_0001.bphys"))
    try:
        os.symlink(real_sub, os.path.join(cache, "sub"))
        linked = True
    except (OSError, NotImplementedError):
        linked = False
    if not linked:
        add("F5: a manifest can't be published in a cache sub-folder reached "
            "through a link", True, "n/a (no links)", "n/a")
    else:
        g = protect.ExportGuard([], [cache])
        why = None
        try:
            protect.check_export(os.path.join(real_sub, "manifest.json"), guard=g)
        except protect.Refused as exc:
            why = exc.reason
        add("F5: a manifest can't be published in a cache sub-folder reached "
            "through a link", bool(why), why, "refused")
    out = os.path.join(tmp, "elsewhere")
    os.makedirs(out)
    g2 = protect.ExportGuard([], [cache])
    try:
        protect.check_export(os.path.join(out, "manifest.json"), guard=g2)
        ok = True
    except protect.Refused as exc:
        ok = exc.reason
    add("F5 control: an unrelated destination is still allowed", ok is True, ok,
        True)

    # F2: the standalone manifest, with a link at <manifest>.tmp and at the
    # manifest's own name, both leading to a .blend.
    from failsafe import manifest
    d = os.path.join(tmp, "renders")
    os.makedirs(d)
    blend = _write(os.path.join(tmp, "proj", "shot.blend"), b"BLENDER-precious")
    dst = os.path.join(d, "main.json")
    try:
        os.symlink(blend, dst + ".tmp")
        linked = True
    except (OSError, NotImplementedError):
        linked = False
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    undo = _with_base(protect, base)
    try:
        err = None
        try:
            where = manifest.write({"format": "x", "_guard": ([blend], [])}, dst)
        except OSError as exc:
            where, err = None, str(exc)
        with open(blend, "rb") as fh:
            intact = fh.read() == b"BLENDER-precious"
        add("F2: a link at the manifest's .tmp name is never followed; the .blend "
            "is untouched and the manifest is written",
            intact and (not linked or (where and os.path.isfile(dst)
                                       and not os.path.islink(dst))),
            {"blend intact": intact, "written to": where, "error": err},
            "intact, written")
        dst2 = os.path.join(d, "main2.json")
        try:
            os.symlink(blend, dst2)
            err2 = None
            try:
                manifest.write({"format": "x", "_guard": ([blend], [])}, dst2)
            except OSError as exc:
                err2 = str(exc)
            with open(blend, "rb") as fh:
                intact2 = fh.read() == b"BLENDER-precious"
            add("F2: a link AT the manifest's name is refused; the .blend is "
                "untouched", intact2 and bool(err2),
                {"blend intact": intact2, "error": err2}, "refused, intact")
        except (OSError, NotImplementedError):
            add("F2: a link AT the manifest's name is refused; the .blend is "
                "untouched", True, "n/a (no links)", "n/a")
        left = os.listdir(base)
        add("F2: the standalone manifest leaves no throwaway folder behind",
            not left, left, [])
    finally:
        undo()


# ======================================================== project inventory
def _inventory_rows(protect, ps, tmp, add):
    # F7: ``///cache`` is refused, never guessed.
    holder = os.path.join(tmp, "p", "shot.blend")
    why = None
    try:
        r = protect.rel_resolve(holder, "///cache_rel_test")
    except protect.Refused as exc:
        why = exc.reason
    add("F7: a '///' path, which the protection and Blender read differently, "
        "is refused", bool(why), why or r, "refused")
    ctl = protect.rel_resolve(holder, "//cache_rel_test")
    add("F7 control: '//cache' is the folder next to the .blend",
        ctl == os.path.join(os.path.dirname(holder), "cache_rel_test"), ctl,
        os.path.join(os.path.dirname(holder), "cache_rel_test"))

    R8 = _R8()
    by_name, restore = R8._env(protect, ps)
    try:
        # F6: top -> mid -> child; child's disk cache may be named after mid.
        d = os.path.join(tmp, "lib")
        top = R8._blend(os.path.join(d, "top.blend"), "top")
        R8._blend(os.path.join(d, "mid", "mid.blend"), "mid")
        R8._blend(os.path.join(d, "mid", "child", "child.blend"), "child")
        by_name.clear()
        by_name["top.blend"] = {"libraries": [{"filepath": "//mid/mid.blend"}]}
        by_name["mid.blend"] = {"libraries": [{"filepath": "//child/child.blend"}]}
        by_name["child.blend"] = {"caches": [{"kind": "point", "where": "C: Cloth",
                                              "disk": True}]}
        proj = ps.build(top, "blender", (5, 2, 3))
        try:
            want = os.path.normpath(os.path.join(d, "mid", "blendcache_mid"))
            dests = [os.path.normpath(x) for x in proj.cache_dests]
            add("F6: a disk cache named after an intermediate library "
                "(mid/blendcache_mid) is protected", want in dests,
                dests, want)
        finally:
            proj.cleanup()

        # F6: declared inputs that don't exist (a file, and a file in a missing
        # folder) are reserved: the manifest may not take either name.
        d2 = os.path.join(tmp, "inp")
        shot = R8._blend(os.path.join(d2, "shot.blend"), "inp")
        os.makedirs(os.path.join(d2, "inputs"))
        by_name.clear()
        by_name["shot.blend"] = {"inputs": ["//inputs/missing.mdd",
                                            "//missing_folder/shapes.mdd"]}
        for rel in ("inputs/missing.mdd", "missing_folder/shapes.mdd"):
            target = os.path.join(d2, *rel.split("/"))
            st, reason = R8._scan_to(ps, shot, target)
            add("F6: a declared input that doesn't exist yet (%s) can't be taken "
                "by the manifest" % rel,
                st == "refused" and not os.path.lexists(target),
                {"outcome": st, "reason": (reason or "")[:160],
                 "created": os.path.lexists(target)}, "refused, nothing created")
        st, reason = R8._scan_to(ps, shot, os.path.join(d2, "inputs",
                                                        "manifest.json"))
        add("F6 control: a manifest beside (not at) a declared input is written",
            st == "scanned", {"outcome": st, "reason": reason}, "scanned")
    finally:
        restore()


# ================================================================ file systems
def _fs_rows(protect, ps, tmp, add):
    # F8: the kind of drive comes from the opened folder, not from matching
    # its path against the mount table.
    if IS_WIN:
        add("F8: the drive kind comes from the folder itself, not the mount "
            "table", True, "n/a (Windows asks the volume)", "n/a")
        return
    real = protect.fs_kind(tmp)
    saved = protect._mount_table
    protect._mount_table = lambda: [("/", "ramfs"), (tmp, "ramfs")]
    try:
        faked = protect.fs_kind(tmp)
    finally:
        protect._mount_table = saved
    add("F8: the drive kind comes from the folder itself, not the mount table "
        "(a table naming another drive at the same place is not believed)",
        faked == real and faked != "ramfs" and not faked.startswith("unknown"),
        {"from the folder": real, "with a misleading table": faked},
        "the same, real kind")


def _place_rows(protect, ps, tmp, add):
    # F4: checks #30/#36 judge the original output folder in one go.
    from failsafe import location
    f = _write(os.path.join(tmp, "a_file"))
    pl = location.place_of(os.path.join(f, "renders"))
    add("F4: a file in the output folder's way is reported as a file",
        pl.get("kind") == "file", pl, "file")

    tgt = os.path.join(tmp, "ro_target")
    os.makedirs(tgt)
    link = os.path.join(tmp, "out_link")
    try:
        os.symlink(os.path.join(tgt, "frames"), link)
        linked = True
    except (OSError, NotImplementedError):
        linked = False
    if not linked:
        add("F4: a dangling output link is judged where it leads", True,
            "n/a (no links)", "n/a")
    else:
        if not IS_WIN:
            os.chmod(tgt, 0o555)
        try:
            pl2 = location.place_of(link)
        finally:
            os.chmod(tgt, 0o755)
        want_w = IS_WIN or IS_ROOT
        add("F4: a dangling output link is judged where it leads (its folder, "
            "its permission, its drive)",
            pl2.get("kind") == "dir" and os.path.normcase(pl2.get("anc", "")) ==
            os.path.normcase(os.path.realpath(tgt)) and
            pl2.get("missing") == ["frames"] and
            (pl2.get("w_ok") is False or want_w),
            pl2, "dir %s, missing frames, not writable" % tgt)

    if IS_WIN or IS_ROOT:
        add("F4: an output folder without search permission is not writable",
            True, "n/a (needs POSIX permissions, not root)", "n/a")
    else:
        nx = os.path.join(tmp, "no_search")
        os.makedirs(nx)
        os.chmod(nx, 0o600)
        try:
            pl3 = location.place_of(nx)
        finally:
            os.chmod(nx, 0o700)
        add("F4: an output folder without search permission is not writable",
            pl3.get("kind") == "dir" and pl3.get("w_ok") is False, pl3,
            "dir, not writable")

    ok_dir = os.path.join(tmp, "fine")
    os.makedirs(ok_dir)
    pl4 = location.place_of(os.path.join(ok_dir, "renders"))
    add("F4 control: an ordinary output folder is writable, with its free space",
        pl4.get("kind") == "dir" and pl4.get("w_ok") is True and
        isinstance(pl4.get("free"), int) and pl4.get("missing") == ["renders"],
        pl4, "dir, writable")


# ===================================================================== the rows
def round10_rows(protect, ps, tmp):
    rows = []

    def add(label, ok, got, want):
        rows.append(("round10: " + label, bool(ok), got, want))

    for name, fn in (("cleanup", _cleanup_rows), ("held folders", _held_rows),
                     ("export guard", _guard_rows),
                     ("inventory", _inventory_rows), ("file systems", _fs_rows),
                     ("output place", _place_rows)):
        sub = os.path.realpath(tempfile.mkdtemp(
            prefix="r10_%s_" % name.replace(" ", ""), dir=tmp))
        try:
            fn(protect, ps, sub, add)
        except Exception as exc:                        # the group itself broke
            import traceback
            add("%s group ran without error" % name, False,
                "%s: %s %s" % (type(exc).__name__, exc,
                               traceback.format_exc()[-600:]), "no error")
    return rows


EXPECTED_ROWS = 23


if __name__ == "__main__":
    _p, _ps = _R8()._load(os.path.abspath(sys.argv[1]))
    _t = os.path.realpath(tempfile.mkdtemp(prefix="fs_a01r10_"))
    try:
        _rows = round10_rows(_p, _ps, _t)
    finally:
        for _dp, _dns, _fns in os.walk(_t):
            for _n in _dns:
                try:
                    os.chmod(os.path.join(_dp, _n), 0o700)
                except OSError:
                    pass
        shutil.rmtree(_t, ignore_errors=True)
    for _l, _ok, _g, _w in _rows:
        print("%s  %s\n      got:  %r\n      want: %s" % ("PASS" if _ok else "FAIL",
                                                          _l, _g, _w))
    print("%d/%d passed (expected %d)" % (sum(r[1] for r in _rows), len(_rows),
                                          EXPECTED_ROWS))
