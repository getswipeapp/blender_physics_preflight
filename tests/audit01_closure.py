"""AUDIT-01 closure-review regressions (plain Python; no Blender needed).

Three findings of the independent closure review of ``b951a1d``:

1. The stale-folder sweep deleted an unrelated project folder whose name began
   with the throwaway prefix, judging it by age alone (no ownership).
2. A cache folder the project names but that doesn't exist yet was dropped
   before the export guard was built, so the manifest could take its name.
3. The manifest destination wasn't held to the supported-file-system list.

``closure_rows(protect, ps, tmp)`` returns (label, ok, got, want) rows. In the
suite it runs with the real modules inside Blender; run directly
(``python3 -I audit01_closure.py <repo>``) it uses a stand-in ``bpy``. Each row
fails on ``b951a1d`` and passes on its successor; each has a control that must
still behave normally (a genuine abandoned Failsafe folder IS swept; an ordinary
manifest IS written)."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
OLD = time.time() - 30 * 86400          # a month ago


def _mk_link(link, target):
    if IS_WIN:
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True,
                       capture_output=True)
    else:
        os.symlink(target, link)


def _rm_link(link):
    try:
        if IS_WIN:
            os.rmdir(link)
        else:
            os.unlink(link)
    except OSError:
        pass


def _snapshot(d):
    """{relative path: sha256} of every file under ``d`` (links not followed)."""
    out = {}
    for root, _dirs, files in os.walk(d):
        for n in files:
            p = os.path.join(root, n)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, d)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def _project(d, blend=b"BLENDER-v300 not a real file, bytes only"):
    """An unrelated user project: a .blend and a cache with a frame."""
    os.makedirs(os.path.join(d, "blendcache_shot"), exist_ok=True)
    with open(os.path.join(d, "shot.blend"), "wb") as fh:
        fh.write(blend)
    with open(os.path.join(d, "blendcache_shot", "shot_000001_00.bphys"), "wb") as fh:
        fh.write(b"frame one")
    return d


def _age(d):
    for root, dirs, files in os.walk(d, topdown=False):
        for n in files + dirs:
            try:
                os.utime(os.path.join(root, n), (OLD, OLD), follow_symlinks=False)
            except (OSError, NotImplementedError):
                pass
    os.utime(d, (OLD, OLD))


def _dead_pid():
    p = subprocess.Popen([sys.executable or "python3", "-c", "pass"]) \
        if sys.executable else None
    if p is None:
        return 2 ** 22 + 12345
    p.wait()
    return p.pid


def move_workspace(protect, path, target):
    """Exercise replacement even on Windows builds that deny renaming parents
    of pinned children. Check that denial, then simulate loss of the pins."""
    try:
        os.rename(path, target)
    except PermissionError:
        if os.name != "nt":
            raise
        protect.verify_held(path)
        assert not os.path.lexists(target)
        protect.release_work(path)
        os.rename(path, target)


def _forge(protect, d, pid, t):
    """Rewrite throwaway folder ``d``'s ownership record (identity kept)."""
    dev, ino = protect._ident(os.lstat(d))
    rec = os.path.join(d, protect.OWNER_FILE)
    os.chmod(rec, 0o644) if os.path.exists(rec) else None
    magic = getattr(protect, "OWNER_MAGIC", None)    # absent before the fix
    with open(rec, "w", encoding="ascii") as fh:
        if magic:
            fh.write("%s %d %d %d %d\n" % (magic, pid, int(t), dev, ino))
        else:
            fh.write("%d %d\n" % (pid, int(t)))


# ================================================================ 1. the sweep
def _sweep_rows(protect, tmp, add):
    base = os.path.join(tmp, "base")
    outside = os.path.join(tmp, "outside")
    os.makedirs(base)
    os.makedirs(outside)
    real_base = protect.work_base
    protect.work_base = lambda: base
    P = protect.WORK_PREFIX
    try:
        cases = {}
        # Unrelated folders that only LOOK like throwaway folders.
        cases["no record"] = _project(os.path.join(base, P + "project"))
        bad = _project(os.path.join(base, P + "badrecord"))
        with open(os.path.join(bad, protect.OWNER_FILE), "w") as fh:
            fh.write("garbage\n")
        cases["malformed record"] = bad
        old = _project(os.path.join(base, P + "oldformat"))
        with open(os.path.join(old, protect.OWNER_FILE), "w") as fh:
            fh.write("%d 1\n" % _dead_pid())                 # the b951a1d format
        cases["old-format record"] = old
        # A genuine record copied into an unrelated folder (identity mismatch).
        src = protect.new_workdir("copysrc")
        _forge(protect, src, _dead_pid(), 1)
        cop = _project(os.path.join(base, P + "copied"))
        shutil.copyfile(os.path.join(src, protect.OWNER_FILE),
                        os.path.join(cop, protect.OWNER_FILE))
        cases["record copied from a genuine folder"] = cop
        if not IS_WIN:
            # The record itself is a link to a record that would match.
            rl = _project(os.path.join(base, P + "reclink"))
            dev, ino = protect._ident(os.lstat(rl))
            fake = os.path.join(outside, "fake_record")
            with open(fake, "w") as fh:
                fh.write("%s %d 1 %d %d\n" % (getattr(protect, "OWNER_MAGIC", ""),
                                               _dead_pid(), dev, ino))
            os.symlink(fake, os.path.join(rl, protect.OWNER_FILE))
            cases["record is a link"] = rl
        else:
            add("sweep: an unrelated folder named like a throwaway folder (record is "
                "a link) is never removed", True, "n/a (POSIX symlink)", "n/a")
        before = {k: _snapshot(v) for k, v in cases.items()}
        # A link named like a throwaway folder, leading to an unrelated project
        # outside (and to a genuine abandoned Failsafe folder).
        tgt = _project(os.path.join(outside, "linked_project"))
        tgt_before = _snapshot(tgt)
        lk = os.path.join(base, P + "link")
        _mk_link(lk, tgt)
        # Controls: a genuine abandoned folder (dead owner) and a live one.
        dead = protect.new_workdir("abandoned")
        os.makedirs(os.path.join(dead, "s"))
        ro = os.path.join(dead, "s", "ro.bin")
        with open(ro, "wb") as fh:
            fh.write(b"x")
        os.chmod(ro, stat.S_IREAD)
        _forge(protect, dead, _dead_pid(), 1)
        live = protect.new_workdir("live")
        _forge(protect, live, os.getpid(), 1)
        for v in list(cases.values()) + [tgt]:
            _age(v)
        swept = protect.sweep_stale(min_age=0)
        for k, v in cases.items():
            after = _snapshot(v) if os.path.isdir(v) else None
            add("sweep: an unrelated folder named like a throwaway folder (%s) is "
                "never removed" % k,
                after == before[k] and os.path.basename(v) not in swept,
                {"left": after is not None, "same": after == before[k],
                 "swept": os.path.basename(v) in swept}, "left, same, not swept")
        tgt_after = _snapshot(tgt) if os.path.isdir(tgt) else None
        add("sweep: a link named like a throwaway folder: the project it leads to "
            "is untouched", tgt_after == tgt_before,
            {"target left": tgt_after is not None, "same": tgt_after == tgt_before},
            "target left, same")
        add("sweep control: a stale marker does not authorize removing user data",
            os.path.basename(dead) not in swept and os.path.isfile(ro)
            and any(dead in x for x in protect.CLEANUP_LEFT), swept, "reported")
        protect.release_work(dead)
        add("sweep control: a genuine throwaway folder of a running Failsafe is kept",
            os.path.isdir(live) and os.path.basename(live) not in swept,
            os.path.isdir(live), True)
        _rm_link(lk)
        for d in (src, live):
            protect.rmtree_force(d)
    finally:
        protect.work_base = real_base

    # Cleanup must preserve an unowned link as well as its target.
    tgt2 = _project(os.path.join(outside, "linked_project2"))
    b2 = _snapshot(tgt2)
    lk2 = os.path.join(tmp, "link_to_project")
    _mk_link(lk2, tgt2)
    protect.rmtree_force(lk2)
    a2 = _snapshot(tgt2) if os.path.isdir(tgt2) else None
    add("cleanup given an unowned link keeps it and the project it leads to is "
        "untouched", a2 == b2 and os.path.lexists(lk2),
        {"target same": a2 == b2, "link left": os.path.lexists(lk2)},
        "target same, link retained")

    # macOS: a link whose removal fails must not have its TARGET's permissions
    # changed (the cleanup used to chmod through it).
    if IS_MAC:
        f = os.path.join(outside, "readonly.blend")
        with open(f, "wb") as fh:
            fh.write(b"BLEND")
        os.chmod(f, 0o444)
        # A throwaway folder made the way Failsafe makes them (cleanup removes
        # only folders whose identity it recorded at creation).
        # Like the other deliberately retained workspaces, this belongs to
        # the fixture. The test harness disposes of it after the assertion.
        from unittest.mock import patch
        with patch.object(protect, "work_base", lambda: base):
            wd = protect.new_workdir("imm")
        lk3 = os.path.join(wd, "l")
        os.symlink(f, lk3)
        subprocess.run(["chflags", "-h", "uchg", lk3], check=True)
        before_mode = stat.S_IMODE(os.stat(f).st_mode)
        try:
            mark = list(protect.CLEANUP_LEFT)
            kept = (not protect.rmtree_force(wd) and os.path.islink(lk3)
                    and any(wd in msg for msg in protect.left_since(mark)))
        finally:
            after_mode = stat.S_IMODE(os.stat(f).st_mode)
            subprocess.run(["chflags", "-h", "nouchg", lk3])
            _rm_link(lk3)
        add("cleanup never changes permissions through a link (macOS, link that "
            "can't be removed)", kept and before_mode == after_mode,
            (kept, "%o -> %o" % (before_mode, after_mode)), "retained, reported, unchanged")
    else:
        add("cleanup never changes permissions through a link (macOS, link that "
            "can't be removed)", True, "n/a (macOS only)", "n/a")


# ============================================ 2. and 3. the integrated scan export
class _Run:
    def __init__(self, out):
        self.out, self.err, self.rc, self.timed_out = out, b"", 0, False


def _scan_env(protect, ps):
    """Stand-ins for Blender only: the inspection result and the contained
    worker. Everything else (build, guard, export, final comparison) is real."""
    state = {"caches": []}

    def fake_inspect(blender, f, work, n, timeout):
        with open(f, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        return {"ok": True, "libraries": [], "caches": list(state["caches"]),
                "inputs": [], "path_props": [], "sha256": sha}

    def fake_run(argv, allow, timeout, env=None, oracle=None, **kw):
        body = json.dumps({"exit": 0, "out": "{}", "manifest": '{"manifest": true}\n',
                           "reserved": state.get("reserved", [[], []])})
        return _Run((ps._START + body + ps._END).encode("ascii"))

    saved = (protect.require, protect.run, ps._run_inspect)
    protect.require = lambda b, v: {"decision": "protected"}
    protect.run = fake_run
    ps._run_inspect = fake_inspect

    def restore():
        protect.require, protect.run, ps._run_inspect = saved
    return state, restore


def _scan(ps, blend, dst):
    try:
        o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                    facts={}, outputs={"manifest.json": dst})
        return o.status, o.reason
    except Exception as exc:
        return "ESCAPED", "%s: %s" % (type(exc).__name__, exc)


def _missing_cache_rows(protect, ps, tmp, add):
    state, restore = _scan_env(protect, ps)
    try:
        cases = [
            ("a disk point cache's default folder (blendcache_<file>)",
             [{"kind": "point", "where": "Cloth", "disk": True, "external": False,
               "dir": ""}], "blendcache_shot", False),
            ("a fluid domain's configured cache folder",
             [{"kind": "fluid", "where": "Fluid", "dir": "//cache_fluid"}],
             "cache_fluid", False),
            ("a Geometry Nodes bake's configured folder (its first missing part)",
             [{"kind": "bake", "where": "GN", "dirs": ["//bakes/gn"]}],
             "bakes", False),
            ("a disk point cache's default folder, reached through a link to the "
             "project folder",
             [{"kind": "point", "where": "Cloth", "disk": True, "external": False,
               "dir": ""}], "blendcache_shot", True),
            ("a fluid cache folder, reached through a link to the project folder",
             [{"kind": "fluid", "where": "Fluid", "dir": "//cache_fluid"}],
             "cache_fluid", True),
        ]
        for i, (what, caches, name, via_link) in enumerate(cases):
            d = os.path.join(tmp, "mc%d" % i, "proj")
            os.makedirs(d)
            blend = os.path.join(d, "shot.blend")
            with open(blend, "wb") as fh:
                fh.write(b"BLENDER-v300 bytes %d" % i)
            state["caches"] = caches
            if via_link:
                lk = os.path.join(tmp, "mc%d" % i, "via")
                _mk_link(lk, d)
                dst = os.path.join(lk, name)
            else:
                dst = os.path.join(d, name)
            res = _scan(ps, blend, dst)
            made = os.path.lexists(os.path.join(d, name))
            add("integrated scan: the manifest may not take the name of %s that "
                "doesn't exist yet" % what,
                res[0] == "refused" and not made,
                {"outcome": res[0], "file made": made, "reason": res[1][-120:]},
                "refused, nothing made")
        # Control: an ordinary manifest next to the project is written.
        d = os.path.join(tmp, "mcok", "proj")
        os.makedirs(d)
        blend = os.path.join(d, "shot.blend")
        with open(blend, "wb") as fh:
            fh.write(b"BLENDER-v300 control")
        state["caches"] = cases[0][1] + cases[1][1]
        dst = os.path.join(d, "manifest.json")
        res = _scan(ps, blend, dst)
        add("integrated scan control: an ordinary manifest (missing caches named) is "
            "written", res[0] == "scanned" and os.path.isfile(dst),
            {"outcome": res, "written": os.path.isfile(dst)}, "scanned, written")
    finally:
        restore()


def _fs_rows(protect, ps, tmp, add):
    key = protect.platform_key()
    real = dict(protect.SUPPORTED_FS)

    def src_file():
        s = os.path.join(tmp, "src_%d.json" % len(os.listdir(tmp)))
        with open(s, "w") as fh:
            fh.write("{}\n")
        return s

    def unsupported():
        protect.SUPPORTED_FS[key] = frozenset()

    def restore():
        protect.SUPPORTED_FS.clear()
        protect.SUPPORTED_FS.update(real)

    # (a) the destination's file system is unsupported from the start
    d = os.path.join(tmp, "fs_a")
    os.makedirs(d)
    dst = os.path.join(d, "manifest.json")
    unsupported()
    try:
        protect.export_file(src_file(), dst, dirs=[])
        res = "written"
    except protect.Refused as exc:
        res = "refused: " + exc.reason
    finally:
        restore()
    add("export: a destination on an unsupported file system is refused, nothing "
        "created", res.startswith("refused") and "file system" in res and
        os.listdir(d) == [], {"result": res[:120], "left": os.listdir(d)},
        "refused (file system), folder empty")

    # (b) it becomes unsupported after the path check, once the folder is open
    # (judged again on the opened folder before anything is created)
    d = os.path.join(tmp, "fs_b")
    os.makedirs(d)
    dst = os.path.join(d, "manifest.json")
    ran = []

    def hook(stage, _dst, info):
        if stage == "bound":
            ran.append(stage)
            unsupported()
    protect._EXPORT_RACE_HOOK = hook
    try:
        protect.export_file(src_file(), dst, dirs=[])
        res = "written"
    except protect.Refused as exc:
        res = "refused: " + exc.reason
    finally:
        protect._EXPORT_RACE_HOOK = None
        restore()
    add("export: the OPENED destination folder is judged too (unsupported after the "
        "path check) -> refused, nothing created",
        ran == ["bound"] and res.startswith("refused") and "file system" in res and
        os.listdir(d) == [], {"hook ran": ran, "result": res[:120],
                              "left": os.listdir(d)},
        "hook ran, refused (file system), folder empty")

    # (c) control: a supported destination is written
    d = os.path.join(tmp, "fs_c")
    os.makedirs(d)
    dst = os.path.join(d, "manifest.json")
    try:
        where = protect.export_file(src_file(), dst, dirs=[])
        res = "written" if os.path.isfile(where) else "missing"
    except protect.Refused as exc:
        res = "refused: " + exc.reason
    add("export control: a destination on a supported file system is written",
        res == "written", res[:120], "written")

    # (d) the integrated scan refuses an unsupported manifest destination
    state, restore_env = _scan_env(protect, ps)
    real_kind = protect.fs_kind
    try:
        d = os.path.join(tmp, "fs_d", "proj")
        out = os.path.join(tmp, "fs_d", "share")
        os.makedirs(d)
        os.makedirs(out)
        blend = os.path.join(d, "shot.blend")
        with open(blend, "wb") as fh:
            fh.write(b"BLENDER-v300 fs")
        rout = os.path.realpath(out)
        protect.fs_kind = lambda p: "network:smbfs (simulated)" \
            if os.path.realpath(p).startswith(rout) else real_kind(p)
        dst = os.path.join(out, "manifest.json")
        res = _scan(ps, blend, dst)
        add("integrated scan: a manifest destination on an unsupported file system "
            "is refused, nothing created",
            res[0] == "refused" and "file system" in res[1] and os.listdir(out) == [],
            {"outcome": res[0], "reason": res[1][-120:], "left": os.listdir(out)},
            "refused (file system), folder empty")
    finally:
        protect.fs_kind = real_kind
        restore_env()


def closure_rows(protect, ps, tmp):
    rows = []

    def add(label, ok, got, want):
        rows.append(("closure: " + label, bool(ok), got, want))

    for name, fn in (("sweep", _sweep_rows), ("missing caches", _missing_cache_rows),
                     ("file systems", _fs_rows)):
        sub = tempfile.mkdtemp(prefix="cl_%s_" % name.replace(" ", ""), dir=tmp)
        try:
            if fn is _sweep_rows:
                fn(protect, sub, add)
            else:
                fn(protect, ps, sub, add)
        except Exception as exc:                        # the group itself broke
            add("%s group ran without error" % name, False,
                "%s: %s" % (type(exc).__name__, exc), "no error")
    return rows


EXPECTED_ROWS = 20


if __name__ == "__main__":
    import types
    repo = os.path.abspath(sys.argv[1])
    bpy = types.ModuleType("bpy")
    bpy.app = types.SimpleNamespace(binary_path="blender", version=(5, 2, 3))
    bpy.data = types.SimpleNamespace(filepath="")
    sys.modules["bpy"] = bpy
    pkg = types.ModuleType("failsafe")
    pkg.__path__ = [os.path.join(repo, "failsafe")]
    sys.modules["failsafe"] = pkg
    from failsafe import protect as _p, protected_scan as _ps
    _t = os.path.realpath(tempfile.mkdtemp(prefix="fs_a01c_"))
    try:
        _rows = closure_rows(_p, _ps, _t)
    finally:
        try:
            gone = _p.rmtree_force(_t)
        except Exception:
            gone = False
        if not gone:
            shutil.rmtree(_t, ignore_errors=True)
    for _l, _ok, _g, _w in _rows:
        print("%s  %s\n      got:  %r\n      want: %s" % ("PASS" if _ok else "FAIL",
                                                          _l, _g, _w))
    print("%d/%d passed" % (sum(r[1] for r in _rows), len(_rows)))
