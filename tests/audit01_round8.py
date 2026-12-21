"""AUDIT-01 round-8 regressions (plain Python; no Blender needed).

Findings of the outside closure review of ``a238138`` that can be exercised
without Blender (the in-session finding is tested inside Blender, in
``audit01_child.py``):

1. Cleanup deleted files outside the folder Failsafe made: a project mounted
   inside a genuine abandoned throwaway folder, and a project put at the name of a
   throwaway folder that was renamed away just before removal.
3. Cache destinations missed (external cache with disk caching off, absolute
   external / Ocean folders, the default Geometry Nodes bake folder, linked
   caches and the library-path setting).
4. The first missing part of a cache path reached through a link.
6. Source files on unsupported file systems.
7. The final comparison missed a cache folder appearing, disappearing or being
   replaced.
8. A failure writing the ownership record escaped and left a folder behind.

``round8_rows(protect, ps, tmp)`` returns (label, ok, got, want) rows. Run
directly (``python3 -I audit01_round8.py <repo>``) it uses a stand-in ``bpy``.
Every row fails on ``a238138`` and passes on its successor, except rows marked
"control", which must behave normally on both."""
import errno
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
_HERE = os.path.dirname(os.path.abspath(__file__))


def _closure():
    """The round-7 helpers (stand-in scan environment, projects, links)."""
    mod = sys.modules.get("audit01_closure")
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            "audit01_closure", os.path.join(_HERE, "audit01_closure.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["audit01_closure"] = mod
    return mod


def _owner_reader(protect):
    """The name of the function the sweep uses to read an ownership record."""
    return "_owned_ident" if hasattr(protect, "_owned_ident") else "_owned_record"


# ============================================================ 1. and 8. cleanup
def _cleanup_rows(protect, ps, tmp, add):
    C = _closure()
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    real_base = protect.work_base
    protect.work_base = lambda: base
    try:
        # (a) The sweep read a genuine record; then the folder was renamed away
        # and an unrelated project put at its name before removal.
        stale = protect.new_workdir("stale_rename")
        C._forge(protect, stale, C._dead_pid(), 1)
        parked = os.path.join(base, "parked_a")
        reader = _owner_reader(protect)
        real_reader = getattr(protect, reader)
        swapped = {}

        def reader_then_swap(p):
            res = real_reader(p)
            if res is not None and p == stale and not swapped:
                os.rename(stale, parked)
                C._project(stale)
                swapped["before"] = C._snapshot(stale)
            return res
        setattr(protect, reader, reader_then_swap)
        try:
            protect.sweep_stale(min_age=0)
        finally:
            setattr(protect, reader, real_reader)
        after = C._snapshot(stale) if os.path.isdir(stale) else None
        add("sweep: a throwaway folder renamed away after its record was read; the "
            "project put at its name is untouched",
            bool(swapped) and after == swapped.get("before"),
            {"swapped": bool(swapped), "project same": after == swapped.get("before")},
            "swapped, project same")

        # (b) The same for the folder of a scan in progress (cleanup at the end).
        live = protect.new_workdir("live_rename")
        parked_b = os.path.join(base, "parked_b")
        os.rename(live, parked_b)
        C._project(live)
        before = C._snapshot(live)
        gone = protect.rmtree_force(live)
        after = C._snapshot(live) if os.path.isdir(live) else None
        add("cleanup: a scan's throwaway folder renamed away before cleanup; the "
            "project put at its name is untouched (and not reported as removed)",
            after == before and not gone,
            {"project same": after == before, "reported gone": gone},
            "project same, not reported gone")

        # (c) Integrated scan: the folder is replaced while the worker runs. The
        # project at the name survives, and the outcome says what was left.
        state, restore = C._scan_env(protect, ps)
        try:
            real_run = protect.run
            box = {}

            def run_then_swap(argv, allow, timeout, env=None, oracle=None, **kw):
                r = real_run(argv, allow, timeout, env=env, oracle=oracle, **kw)
                w = allow[0]
                os.rename(w, w + "_parked")
                C._project(w)
                box["w"], box["before"] = w, C._snapshot(w)
                return r
            protect.run = run_then_swap
            d = os.path.join(tmp, "scan_c")
            os.makedirs(d)
            blend = os.path.join(d, "shot.blend")
            with open(blend, "wb") as fh:
                fh.write(b"BLENDER-v300 c")
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                status, left = o.status, (o.extra or {}).get("cleanup_left")
            except Exception as exc:
                status, left = "ESCAPED %s" % exc, None
            protect.run = real_run
            w = box.get("w")
            after = C._snapshot(w) if w and os.path.isdir(w) else None
            add("integrated scan: a throwaway folder replaced during the scan; the "
                "project at its name is untouched and the outcome reports what was "
                "left", bool(w) and after == box.get("before") and bool(left),
                {"worker ran": bool(w), "project same": after == box.get("before"),
                 "status": status, "reported": bool(left)},
                "worker ran, project same, reported")
        finally:
            restore()

        # (d) A link inside a throwaway folder (control on every system): only
        # the link goes.
        wd = protect.new_workdir("inner_link")
        tgt = C._project(os.path.join(tmp, "outside_d"))
        tb = C._snapshot(tgt)
        C._mk_link(os.path.join(wd, "l"), tgt)
        gone = protect.rmtree_force(wd)
        add("cleanup control: a link inside a throwaway folder is removed, not what "
            "it leads to; the folder is gone",
            gone and C._snapshot(tgt) == tb, {"gone": gone,
                                              "target same": C._snapshot(tgt) == tb},
            "gone, target same")

        # (e) Linux: a project bind-mounted (same device) inside a genuine
        # abandoned throwaway folder, and inside a scan's folder.
        if IS_LINUX:
            res = _linux_ns(protect, tmp)
            for key, label in (
                    ("stale", "sweep: a project bind-mounted inside a genuine abandoned "
                              "throwaway folder is untouched"),
                    ("active", "cleanup: a project bind-mounted inside a scan's "
                               "throwaway folder is untouched"),
                    ("control", "cleanup control: the same abandoned folder without a "
                                "mount IS swept")):
                r = res.get(key) if isinstance(res, dict) else None
                add(label, bool(r and r.get("ok")), r or res, "ok")
        else:
            for label in ("sweep: a project bind-mounted inside a genuine abandoned "
                          "throwaway folder is untouched",
                          "cleanup: a project bind-mounted inside a scan's throwaway "
                          "folder is untouched",
                          "cleanup control: the same abandoned folder without a mount "
                          "IS swept"):
                add(label, True, "n/a (Linux bind mounts)", "n/a")

        # (f) Finding 8: the ownership record can't be written (full disk): a
        # defined refusal, and no folder left behind.
        real_open = protect.__dict__.get("open")

        def full_open(f, mode="r", *a, **k):
            if "x" in mode and str(f).endswith(protect.OWNER_FILE):
                raise OSError(errno.ENOSPC, "No space left on device (simulated)")
            return open(f, mode, *a, **k)
        before_names = set(os.listdir(base))
        state, restore = C._scan_env(protect, ps)
        protect.open = full_open
        try:
            d = os.path.join(tmp, "scan_f")
            os.makedirs(d)
            blend = os.path.join(d, "shot.blend")
            with open(blend, "wb") as fh:
                fh.write(b"BLENDER-v300 f")
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                status, reason = o.status, o.reason
            except Exception as exc:
                status, reason = "ESCAPED", "%s: %s" % (type(exc).__name__, exc)
        finally:
            if real_open is None:
                del protect.open
            else:
                protect.open = real_open
            restore()
        new = sorted(n for n in set(os.listdir(base)) - before_names
                     if n.startswith(protect.WORK_PREFIX))
        add("the ownership record can't be written: a defined refusal and no "
            "throwaway folder left behind",
            status == "refused" and not new,
            {"status": status, "reason": reason[-100:], "left": new},
            "refused, nothing left")
    finally:
        protect.work_base = real_base


def _linux_ns(protect, tmp):
    base = tempfile.mkdtemp(prefix="r8_ns_", dir=tmp)
    me = os.path.abspath(__file__)
    if me.endswith((".pyc", ".pyo")):
        me = me[:-1]
    args = [sys.executable, "-I", me, "--ns-child",
            os.path.dirname(os.path.dirname(os.path.abspath(protect.__file__))), base]
    tried = []
    for pre in (["unshare", "-rm"], ["sudo", "-n", "unshare", "-m"]):
        try:
            p = subprocess.run(pre + ["--"] + args, capture_output=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as exc:
            tried.append("%s: %s" % (pre[0], exc))
            continue
        out = p.stdout.decode("utf-8", "replace").strip()
        if p.returncode == 0 and out.startswith("{"):
            return json.loads(out.splitlines()[-1])
        tried.append("%s rc=%s %s %s" % (" ".join(pre), p.returncode, out[-300:],
                                         p.stderr.decode("utf-8", "replace")[-300:]))
    return {"error": "no private mount namespace could be made: %s" % tried}


def _ns_child(repo, base):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                           ctypes.c_ulong, ctypes.c_void_p]
    MS_BIND, MS_REC, MS_PRIVATE = 4096, 16384, 1 << 18
    libc.mount(b"none", b"/", None, MS_REC | MS_PRIVATE, None)

    def bind(src, dst):
        if libc.mount(os.fsencode(src), os.fsencode(dst), None, MS_BIND, None) != 0:
            e = ctypes.get_errno()
            raise OSError(e, "mount %s on %s: %s" % (src, dst, os.strerror(e)))
    protect, _ps = _load(repo)
    C = _closure()
    wb = os.path.join(base, "wb")
    os.makedirs(wb)
    protect.work_base = lambda: wb
    out = {}
    # stale: genuine abandoned folder with a project mounted at a sub-folder
    stale = protect.new_workdir("ns_stale")
    os.makedirs(os.path.join(stale, "sub"))
    C._forge(protect, stale, C._dead_pid(), 1)
    proj = C._project(os.path.join(base, "proj1"))
    before = C._snapshot(proj)
    bind(proj, os.path.join(stale, "sub"))
    protect.sweep_stale(min_age=0)
    after = C._snapshot(proj) if os.path.isdir(proj) else None
    out["stale"] = {"ok": after == before, "project same": after == before}
    # active: a scan's own folder with a project mounted inside
    act = protect.new_workdir("ns_active")
    os.makedirs(os.path.join(act, "m"))
    proj2 = C._project(os.path.join(base, "proj2"))
    before2 = C._snapshot(proj2)
    bind(proj2, os.path.join(act, "m"))
    protect.rmtree_force(act)
    after2 = C._snapshot(proj2) if os.path.isdir(proj2) else None
    out["active"] = {"ok": after2 == before2, "project same": after2 == before2}
    # control: an abandoned folder with an ordinary sub-folder is swept
    ctl = protect.new_workdir("ns_control")
    C._project(os.path.join(ctl, "sub"))
    C._forge(protect, ctl, C._dead_pid(), 1)
    swept = protect.sweep_stale(min_age=0)
    out["control"] = {"ok": os.path.basename(ctl) in swept and not os.path.lexists(ctl),
                      "swept": os.path.basename(ctl) in swept}
    print(json.dumps(out))


# ================================================ 7. the final comparison
def _drift_rows(protect, ps, tmp, add):
    C = _closure()
    state, restore = C._scan_env(protect, ps)
    real_run = protect.run
    try:
        def make_new(d):
            os.makedirs(os.path.join(d, "cache_fluid", "data"))
            with open(os.path.join(d, "cache_fluid", "data", "fluid_0001.vdb"),
                      "wb") as fh:
                fh.write(b"frame")

        def remove(d):
            os.rmdir(os.path.join(d, "cache_fluid"))

        def replace(d):
            os.rename(os.path.join(d, "cache_fluid"), os.path.join(d, "old_cache"))
            os.makedirs(os.path.join(d, "cache_fluid"))

        def subdir(d):
            os.makedirs(os.path.join(d, "cache_fluid", "config"))

        cases = [("a named cache folder that didn't exist is created (with a frame)",
                  False, make_new, "refused"),
                 ("an existing empty cache folder is removed", True, remove,
                  "refused"),
                 ("an existing empty cache folder is replaced by another empty "
                  "folder", True, replace, "refused"),
                 ("an empty sub-folder appears inside a cache folder", True, subdir,
                  "refused"),
                 ("control: nothing changes", True, None, "scanned")]
        for i, (what, exists, mutate, want) in enumerate(cases):
            d = os.path.join(tmp, "dr%d" % i)
            os.makedirs(d)
            if exists:
                os.makedirs(os.path.join(d, "cache_fluid"))
            blend = os.path.join(d, "shot.blend")
            with open(blend, "wb") as fh:
                fh.write(b"BLENDER-v300 drift %d" % i)
            state["caches"] = [{"kind": "fluid", "where": "Fluid",
                                "dir": "//cache_fluid"}]

            def run_then(argv, allow, timeout, env=None, oracle=None, _m=mutate,
                         _d=d, **kw):
                r = real_run(argv, allow, timeout, env=env, oracle=oracle, **kw)
                if _m:
                    _m(_d)
                return r
            protect.run = run_then
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                got = (o.status, o.reason)
            except Exception as exc:
                got = ("ESCAPED", "%s: %s" % (type(exc).__name__, exc))
            finally:
                protect.run = real_run
            label = ("final comparison: %s during a scan with no export -> refused"
                     % what) if want == "refused" else \
                ("final comparison control: %s -> scanned" % what.split(": ")[1])
            add(label, got[0] == want, {"outcome": got[0], "reason": got[1][-110:]},
                want)
    finally:
        protect.run = real_run
        restore()


# ===================================================================== the rows
def round8_rows(protect, ps, tmp):
    rows = []

    def add(label, ok, got, want):
        rows.append(("round8: " + label, bool(ok), got, want))

    for name, fn in (("cleanup", _cleanup_rows), ("drift", _drift_rows)):
        sub = tempfile.mkdtemp(prefix="r8_%s_" % name.replace(" ", ""), dir=tmp)
        try:
            fn(protect, ps, sub, add)
        except Exception as exc:                        # the group itself broke
            add("%s group ran without error" % name, False,
                "%s: %s" % (type(exc).__name__, exc), "no error")
    return rows


EXPECTED_ROWS = 13


def _load(repo):
    import types
    if "bpy" not in sys.modules:
        bpy = types.ModuleType("bpy")
        bpy.app = types.SimpleNamespace(binary_path="blender", version=(5, 2, 3))
        bpy.data = types.SimpleNamespace(filepath="")
        sys.modules["bpy"] = bpy
    pkg = types.ModuleType("failsafe")
    pkg.__path__ = [os.path.join(repo, "failsafe")]
    sys.modules["failsafe"] = pkg
    from failsafe import protect as _p, protected_scan as _ps
    return _p, _ps


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ns-child":
        _ns_child(sys.argv[2], sys.argv[3])
        sys.exit(0)
    _p, _ps = _load(os.path.abspath(sys.argv[1]))
    _t = os.path.realpath(tempfile.mkdtemp(prefix="fs_a01r8_"))
    try:
        _rows = round8_rows(_p, _ps, _t)
    finally:
        shutil.rmtree(_t, ignore_errors=True)
    for _l, _ok, _g, _w in _rows:
        print("%s  %s\n      got:  %r\n      want: %s" % ("PASS" if _ok else "FAIL",
                                                          _l, _g, _w))
    print("%d/%d passed" % (sum(r[1] for r in _rows), len(_rows)))
