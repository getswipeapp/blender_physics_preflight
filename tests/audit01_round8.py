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
        protect.release_work(stale)
        parked = os.path.join(base, "parked_a")
        reader = _owner_reader(protect)
        real_reader = getattr(protect, reader)
        swapped = {}

        def reader_then_swap(p):
            res = real_reader(p)
            if res is not None and os.path.basename(p) == os.path.basename(stale) \
                    and not swapped:
                C.move_workspace(protect, stale, parked)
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
        C.move_workspace(protect, live, parked_b)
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
                C.move_workspace(protect, w, w + "_parked")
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
        add("cleanup preserves an unowned link AND its target and reports the leftover",
            not gone and os.path.lexists(os.path.join(wd, "l")) and C._snapshot(tgt) == tb
            and any(wd in x for x in protect.CLEANUP_LEFT), gone, "kept")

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
                                "mount is preserved and reported")):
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
        # Round 10 (POSIX): the record is written through the held folder.
        real_wr = getattr(protect, "_write_record_fd", None)

        def full_write(*a, **k):
            raise OSError(errno.ENOSPC, "No space left on device (simulated)")
        before_names = set(os.listdir(base))
        state, restore = C._scan_env(protect, ps)
        protect.open = full_open
        if real_wr is not None:
            protect._write_record_fd = full_write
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
            if real_wr is not None:
                protect._write_record_fd = real_wr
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


def _linux_ns(protect, tmp, mode="cleanup"):
    base = tempfile.mkdtemp(prefix="r8_ns_", dir=tmp)
    me = os.path.abspath(__file__)
    if me.endswith((".pyc", ".pyo")):
        me = me[:-1]
    args = [sys.executable, "-I", me, "--ns-child",
            os.path.dirname(os.path.dirname(os.path.abspath(protect.__file__))), base,
            mode]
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


def _ns_child(repo, base, mode="cleanup"):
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
    if mode == "fs":
        print(json.dumps(_ns_fs_child(protect, _ps, base)))
        return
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
    out["control"] = {"ok": os.path.basename(ctl) not in swept and os.path.isfile(os.path.join(ctl, "sub", "shot.blend")) and any(ctl in x for x in protect.CLEANUP_LEFT),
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



# ==================================== 3. 4. 5. cache destinations and names
def _env(protect, ps):
    """The round-7 scan stand-ins, with the inspection answering per file name:
    ``by_name[basename] = {"caches": [...], "libraries": [...]}``."""
    C = _closure()
    state, restore = C._scan_env(protect, ps)
    by_name = {}

    def inspect(blender, f, work, n, timeout):
        with open(f, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        e = by_name.get(os.path.basename(f), {})
        return {"ok": True, "libraries": list(e.get("libraries", [])),
                "caches": list(e.get("caches", [])),
                "inputs": list(e.get("inputs", [])),
                "path_props": [], "sha256": sha}
    ps._run_inspect = inspect
    return by_name, restore


def _blend(path, tag):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"BLENDER-v300 " + tag.encode())
    return path


def _scan_to(ps, blend, dst):
    try:
        o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                    facts={}, outputs={"manifest.json": dst})
        return o.status, o.reason
    except Exception as exc:
        return "ESCAPED", "%s: %s" % (type(exc).__name__, exc)


def _dest_rows(protect, ps, tmp, add):
    C = _closure()
    by_name, restore = _env(protect, ps)
    try:
        cases = [
            ("an external cloth cache with disk caching off (//ext)",
             {"shot.blend": {"caches": [{"kind": "point", "where": "Cube: Cloth",
                                         "disk": False, "external": True,
                                         "dir": "//ext"}]}}, "ext"),
            ("a Geometry Nodes bake with no folder set (Blender's default "
             "blendcache_<file>)",
             {"shot.blend": {"caches": [{"kind": "bake", "where": "Cube: GN",
                                         "dirs": []}]}}, "blendcache_shot"),
            ("a linked object's disk cache, named after the file that links it "
             "(library path off)",
             {"top.blend": {"libraries": [{"filepath": "//lib/shot.blend",
                                           "parent": False}]},
              "shot.blend": {"caches": [{"kind": "point", "where": "Cube: Cloth",
                                         "disk": True, "external": False,
                                         "dir": ""}]}}, "blendcache_top"),
        ]
        for i, (what, spec, name) in enumerate(cases):
            d = os.path.join(tmp, "ds%d" % i)
            by_name.clear()
            by_name.update(spec)
            top = "top.blend" if "top.blend" in spec else "shot.blend"
            blend = _blend(os.path.join(d, top), "ds%d" % i)
            if top == "top.blend":
                _blend(os.path.join(d, "lib", "shot.blend"), "lib%d" % i)
            res = _scan_to(ps, blend, os.path.join(d, name))
            made = os.path.lexists(os.path.join(d, name))
            add("cache destinations: the manifest may not take the place of %s" % what,
                res[0] == "refused" and not made,
                {"outcome": res[0], "made": made, "reason": res[1][-110:]},
                "refused, nothing made")
        # Absolute folders that were skipped: refused like any absolute cache.
        for i, (what, cache) in enumerate([
                ("an absolute external cloth cache with disk caching off",
                 {"kind": "point", "where": "Cube: Cloth", "disk": False,
                  "external": True, "dir": os.path.join(tmp, "abs_target0")}),
                ("an uncached Ocean modifier with an absolute folder",
                 {"kind": "ocean", "where": "Cube: Ocean", "cached": False,
                  "dir": os.path.join(tmp, "abs_target1")})]):
            absd = cache["dir"]
            d = os.path.join(tmp, "da%d" % i)
            by_name.clear()
            by_name["shot.blend"] = {"caches": [cache]}
            blend = _blend(os.path.join(d, "shot.blend"), "da%d" % i)
            res = _scan_to(ps, blend, absd)
            add("cache destinations: %s is refused (absolute cache folder), the "
                "folder isn't occupied" % what,
                res[0] == "refused" and not os.path.lexists(absd),
                {"outcome": res[0], "reason": res[1][-110:]}, "refused")
        # A library linked under another name (a link to it): its cache name
        # follows that name (library path on).
        if not IS_WIN:
            d = os.path.join(tmp, "dl")
            by_name.clear()
            by_name["top.blend"] = {"libraries": [{"filepath": "//other.blend",
                                                   "parent": False}]}
            by_name["other.blend"] = {"caches": [{"kind": "point",
                                                  "where": "Cube: Cloth",
                                                  "disk": True, "external": False,
                                                  "dir": ""}]}
            blend = _blend(os.path.join(d, "top.blend"), "dl")
            _blend(os.path.join(d, "real", "shot.blend"), "dl-lib")
            os.symlink(os.path.join(d, "real", "shot.blend"),
                       os.path.join(d, "other.blend"))
            res = _scan_to(ps, blend, os.path.join(d, "blendcache_other"))
            made = os.path.lexists(os.path.join(d, "blendcache_other"))
            add("cache destinations: a library linked through another name: the "
                "cache name Blender uses for that name is protected",
                res[0] == "refused" and not made,
                {"outcome": res[0], "made": made, "reason": res[1][-110:]},
                "refused, nothing made")
        else:
            add("cache destinations: a library linked through another name: the "
                "cache name Blender uses for that name is protected", True,
                "n/a (file symlinks)", "n/a")
        # Control: the same projects with the manifest next to them are written.
        d = os.path.join(tmp, "dctl")
        by_name.clear()
        by_name["shot.blend"] = {"caches": [
            {"kind": "point", "where": "Cube: Cloth", "disk": False,
             "external": True, "dir": "//ext"},
            {"kind": "bake", "where": "Cube: GN", "dirs": []}]}
        blend = _blend(os.path.join(d, "shot.blend"), "dctl")
        dst = os.path.join(d, "manifest.json")
        res = _scan_to(ps, blend, dst)
        add("cache destinations control: an ordinary manifest next to such a "
            "project is written", res[0] == "scanned" and os.path.isfile(dst),
            {"outcome": res}, "scanned, written")

        # ---- 4. the first missing part of a cache path reached through a link
        d = os.path.join(tmp, "anc")
        os.makedirs(os.path.join(d, "out"))
        by_name.clear()
        by_name["shot.blend"] = {"caches": [{"kind": "bake", "where": "Cube: GN",
                                             "dirs": ["//a/c"]}]}
        blend = _blend(os.path.join(d, "shot.blend"), "anc")
        try:
            C._mk_link(os.path.join(d, "a"), os.path.join(d, "out", "b"))
            linked = True
        except Exception:
            linked = False
        if linked:
            res = _scan_to(ps, blend, os.path.join(d, "out", "b"))
            made = os.path.lexists(os.path.join(d, "out", "b"))
            add("missing cache folder through a link: the manifest may not take the "
                "first missing part of the RESOLVED path (a -> out/b, cache //a/c)",
                res[0] == "refused" and not made,
                {"outcome": res[0], "made": made, "reason": res[1][-110:]},
                "refused, nothing made")
        else:
            add("missing cache folder through a link: the manifest may not take the "
                "first missing part of the RESOLVED path (a -> out/b, cache //a/c)",
                False, "the link couldn't be made", "refused, nothing made")
        for stage in ("bound", "written"):
            d = os.path.join(tmp, "anc_" + stage)
            os.makedirs(os.path.join(d, "out"))
            by_name.clear()
            by_name["shot.blend"] = {"caches": [{"kind": "bake", "where": "Cube: GN",
                                                 "dirs": ["//a/b/c"]}]}
            blend = _blend(os.path.join(d, "shot.blend"), "anc" + stage)

            def hook(st, dst, info, _s=stage, _d=d):
                if st == _s and not os.path.lexists(os.path.join(_d, "a")):
                    C._mk_link(os.path.join(_d, "a"), os.path.join(_d, "out"))
            protect._EXPORT_RACE_HOOK = hook
            try:
                res = _scan_to(ps, blend, os.path.join(d, "out", "b"))
            finally:
                protect._EXPORT_RACE_HOOK = None
            made = os.path.lexists(os.path.join(d, "out", "b"))
            ran = os.path.lexists(os.path.join(d, "a"))
            add("missing cache folder: a link made above it at the '%s' moment of "
                "the export -> refused, nothing published at the resolved name"
                % stage, ran and res[0] != "scanned" and not made,
                {"link made": ran, "outcome": res[0], "published": made,
                 "reason": res[1][-110:]}, "link made, not scanned, nothing published")
            C._rm_link(os.path.join(d, "a"))

        # ---- 5. a .blend opened through a link keeps its name
        if not IS_WIN:
            d = os.path.join(tmp, "alias")
            _blend(os.path.join(d, "real", "raw.blend"), "alias")
            os.symlink(os.path.join(d, "real"), os.path.join(d, "link"))
            os.symlink(os.path.join(d, "real", "raw.blend"),
                       os.path.join(d, "real", "alias.blend"))
            by_name.clear()
            by_name["alias.blend"] = {"caches": [{"kind": "point",
                                                  "where": "Cube: Cloth",
                                                  "disk": True, "external": False,
                                                  "dir": ""}]}
            opened = os.path.join(d, "link", "alias.blend")
            res = _scan_to(ps, opened, os.path.join(d, "link", "blendcache_alias"))
            made = os.path.lexists(os.path.join(d, "real", "blendcache_alias"))
            add("a .blend opened through a link: the cache name Blender uses for "
                "that name (blendcache_alias) is protected",
                res[0] == "refused" and not made,
                {"outcome": res[0], "made": made, "reason": res[1][-110:]},
                "refused, nothing made")
            seen = {}
            real_run = protect.run

            def run_capture(argv, allow, timeout, env=None, oracle=None, **kw):
                with open(argv[argv.index("--") + 1], encoding="utf-8") as fh:
                    seen.update(json.load(fh))
                return real_run(argv, allow, timeout, env=env, oracle=oracle, **kw)
            protect.run = run_capture
            try:
                o = ps.scan(opened, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
            finally:
                protect.run = real_run
            add("a .blend opened through a link is scanned under the name it was "
                "opened by (output folders resolve where Blender resolves them)",
                seen.get("original_top") == opened,
                {"status": o.status, "original_top": seen.get("original_top")},
                opened)
        else:
            for label in ("a .blend opened through a link: the cache name Blender "
                          "uses for that name (blendcache_alias) is protected",
                          "a .blend opened through a link is scanned under the name "
                          "it was opened by (output folders resolve where Blender "
                          "resolves them)"):
                add(label, True, "n/a (file symlinks)", "n/a")
    finally:
        protect._EXPORT_RACE_HOOK = None
        restore()


def _climb_rows(protect, ps, tmp, add):
    """5. A saved output path that climbs past the top of the drive: Blender
    stops at the top; the mirror must too, and a path that can't be mapped is
    never asked about Failsafe's own throwaway folder."""
    from failsafe import location
    by_name, restore = _env(protect, ps)
    try:
        by_name.clear()
        d = os.path.join(tmp, "climb", "p")
        blend = _blend(os.path.join(d, "shot.blend"), "climb")
        proj = ps.build(blend, "blender", (5, 2, 3))
        try:
            depth = len([c for c in os.path.splitdrive(proj.root)[1]
                         .replace("\\", "/").split("/") if c])
            location.set_map(proj.mirror, proj.root, proj.mirror_top, proj.top,
                             proj.mirrored_rel(), None, proj.base)
            asked = []

            def ask(q):
                asked.append(q.get("path"))
                return {"w_ok": True, "free": 1}
            real_ask = location._ask
            location._ask = ask
            try:
                top_of_drive = os.path.splitdrive(proj.root)[0] + os.sep
                rel = os.sep.join([os.pardir] * (depth + 1) + ["out"])
                p1 = os.path.normpath(os.path.join(proj.mirror, rel))
                try:
                    location.writable(p1)
                    r1 = asked[-1] if asked else None
                except OSError as exc:
                    r1 = "UNKNOWN (%s)" % exc
                want1 = os.path.join(top_of_drive, "out")
                add("an output path climbing one level past the top of the drive is "
                    "asked about the drive's top (where Blender stops)",
                    r1 == want1, r1, want1)
                # Exactly as far as the throwaway folder itself: the one place a
                # climbing path can land outside the mirror but inside Failsafe's
                # own folder.
                rel = os.sep.join([os.pardir] * (depth + getattr(ps, "MIRROR_PAD", 0)
                                                 + 1) + ["out"])
                p2 = os.path.normpath(os.path.join(proj.mirror, rel))
                work = os.path.normcase(os.path.realpath(proj.work))
                before = len(asked)
                try:
                    location.writable(p2)
                    location.disk_free(p2)
                    r2 = asked[before:]
                except OSError as exc:
                    r2 = "UNKNOWN"
                into_work = isinstance(r2, list) and any(
                    os.path.normcase(os.path.realpath(a)).startswith(work)
                    for a in r2)
                add("an output path that climbs further than can be mapped is "
                    "UNKNOWN, never asked about Failsafe's throwaway folder",
                    not into_work, r2, "UNKNOWN or not the throwaway folder")
            finally:
                location._ask = real_ask
                location.clear()
        finally:
            proj.cleanup()
    finally:
        restore()


# ====================================================== 6. source file systems
def _fs_rows(protect, ps, tmp, add):
    labels = ["source file systems: %s -> refused" % w for w in (
        "a cache frame that is a link to a file on an unsupported file system",
        "a folder of an unsupported file system mounted inside a cache",
        "the .blend itself bind-mounted from an unsupported file system",
        "a missing cache folder whose nearest folder is on an unsupported file "
        "system")] + [
        "source file systems: a mount point named in a non-Latin script is "
        "classified by its real file system",
        "source file systems control: the same project on a supported file system "
        "is scanned"]
    if not IS_LINUX:
        for label in labels:
            add(label, True, "n/a (Linux mounts)", "n/a")
        return
    res = _linux_ns(protect, tmp, mode="fs")
    for i, label in enumerate(labels):
        r = res.get(str(i)) if isinstance(res, dict) else None
        add(label, bool(r and r.get("ok")), r or res, "ok")


def _ns_fs_child(protect, ps, base):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                           ctypes.c_ulong, ctypes.c_void_p]

    def mount(src, dst, fstype=None, flags=0):
        if libc.mount(os.fsencode(src), os.fsencode(dst),
                      fstype.encode() if fstype else None, flags, None) != 0:
            e = ctypes.get_errno()
            raise OSError(e, "mount %s on %s: %s" % (src, dst, os.strerror(e)))
    MS_BIND = 4096
    by_name, restore = _env(protect, ps)
    wb = os.path.join(base, "wb")
    os.makedirs(wb)
    protect.work_base = lambda: wb
    ram = os.path.join(base, "ram")
    os.makedirs(ram)
    mount("ramfs", ram, "ramfs")
    with open(os.path.join(ram, "frame.bphys"), "wb") as fh:
        fh.write(b"ram frame")
    _blend(os.path.join(ram, "ram.blend"), "ram")
    point = [{"kind": "point", "where": "Cube: Cloth", "disk": True,
              "external": False, "dir": ""}]
    out = {}

    def run(i, setup, caches, want="refused"):
        d = os.path.join(base, "p%d" % i)
        blend = _blend(os.path.join(d, "shot.blend"), "fs%d" % i)
        os.makedirs(os.path.join(d, "blendcache_shot"))
        with open(os.path.join(d, "blendcache_shot", "f_000001_00.bphys"),
                  "wb") as fh:
            fh.write(b"frame")
        by_name.clear()
        by_name["shot.blend"] = {"caches": caches}
        setup(d, blend)
        try:
            o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                        facts={})
            got = (o.status, o.reason)
        except Exception as exc:
            got = ("ESCAPED", "%s: %s" % (type(exc).__name__, exc))
        out[str(i)] = {"ok": got[0] == want, "outcome": got[0],
                       "reason": (got[1] or "")[-120:]}

    run(0, lambda d, b: os.symlink(os.path.join(ram, "frame.bphys"),
                                   os.path.join(d, "blendcache_shot",
                                                "f_000002_00.bphys")), point)

    def nested(d, b):
        sub = os.path.join(d, "blendcache_shot", "sub")
        os.makedirs(sub)
        mount("ramfs", sub, "ramfs")
        with open(os.path.join(sub, "x.bphys"), "wb") as fh:
            fh.write(b"x")
    run(1, nested, point)
    run(2, lambda d, b: mount(os.path.join(ram, "ram.blend"), b, flags=MS_BIND),
        point)

    def absent(d, b):
        r = os.path.join(d, "r")
        os.makedirs(r)
        mount("ramfs", r, "ramfs")
    run(3, absent, point + [{"kind": "fluid", "where": "Fluid",
                             "dir": "//r/cache_fluid"}])
    nl = os.path.join(base, "試験")
    os.makedirs(nl)
    mount("ramfs", nl, "ramfs")
    k = protect.fs_kind(nl)
    out["4"] = {"ok": k == "ramfs", "classified": k}
    run(5, lambda d, b: None, point, want="scanned")
    restore()
    return out


# ===================================================================== the rows
def round8_rows(protect, ps, tmp):
    rows = []

    def add(label, ok, got, want):
        rows.append(("round8: " + label, bool(ok), got, want))

    for name, fn in (("cleanup", _cleanup_rows), ("drift", _drift_rows),
                     ("destinations", _dest_rows), ("climb", _climb_rows),
                     ("file systems", _fs_rows)):
        sub = tempfile.mkdtemp(prefix="r8_%s_" % name.replace(" ", ""), dir=tmp)
        try:
            fn(protect, ps, sub, add)
        except Exception as exc:                        # the group itself broke
            add("%s group ran without error" % name, False,
                "%s: %s" % (type(exc).__name__, exc), "no error")
    return rows


EXPECTED_ROWS = 33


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
        _ns_child(sys.argv[2], sys.argv[3], *(sys.argv[4:5]))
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
