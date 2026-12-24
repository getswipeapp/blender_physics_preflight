"""AUDIT-01 round-9 regressions (plain Python; no Blender needed).

Findings of the outside closure reviews of ``ab28d5b`` that can be exercised
without Blender (the pre-render handler, the test render and the inactive cache
slot are tested inside Blender, in ``audit01_tests.py``):

1. Cleanup still deleted an unrelated folder: the sweep took the identity of
   whatever was at the name right after the ownership record was proved, and the
   inspection folder's cleanup took the identity of whatever was at its name.
3. Cleanup changed the permissions of a bind-mounted folder before noticing the
   mount (Linux).
6. Checks #30/#36 answered about the wrong folder for a saved output path that
   climbs above the project and comes down again through the mirror's padding
   (``//../d/renders/``), or climbs past the whole throwaway folder.
7. A cache name holding a link that leads nowhere, on an unsupported file
   system, was accepted (Linux).
8. The final comparison missed an empty cache folder made again, and a cache
   sub-folder replaced by another of the same name.
9. Cleanup warnings were dropped from refused and failed results; an
   unexpected error escaped the scan.
Second review (LOW): an interruption (KeyboardInterrupt, SystemExit) while the
throwaway folder was being made or the project inspected left the folder behind.

``round9_rows(protect, ps, tmp)`` returns (label, ok, got, want) rows. Run
directly (``python3 -I audit01_round9.py <repo>``) it uses a stand-in ``bpy``.
Every row fails on ``ab28d5b`` and passes on its successor, except rows marked
"control", which must behave normally on both, and rows marked "n/a" on systems
without the feature."""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types

IS_WIN = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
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


def _C():
    return _mod("audit01_closure")


def _R8():
    return _mod("audit01_round8")


def _with_base(protect, base):
    real = protect.work_base
    protect.work_base = lambda: base
    return lambda: setattr(protect, "work_base", real)


# ====================================================================== cleanup
def _cleanup_rows(protect, ps, tmp, add):
    C = _C()
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    undo = _with_base(protect, base)
    try:
        # (1) The sweep proves a genuine abandoned folder's record; the folder is
        # replaced by an unrelated project in the very next step (before its
        # identity is used). The project must survive.
        stale = protect.new_workdir("r9_stale")
        C._forge(protect, stale, C._dead_pid(), 1)
        protect.release_work(stale)
        real_rec = protect._owned_record
        box = {}

        def rec_then_swap(p, *a, **k):
            res = real_rec(p, *a, **k)
            if res is not None and os.path.basename(p) == os.path.basename(stale) \
                    and not box:
                C.move_workspace(protect, stale, os.path.join(base, "parked_1"))
                C._project(stale)
                box["before"] = C._snapshot(stale)
            return res
        protect._owned_record = rec_then_swap
        try:
            protect.sweep_stale(min_age=0)
        finally:
            protect._owned_record = real_rec
        after = C._snapshot(stale) if os.path.isdir(stale) else None
        add("sweep: an abandoned throwaway folder replaced right after its "
            "ownership record was proved; the project at its name is untouched",
            bool(box) and after == box.get("before"),
            {"swapped": bool(box), "project same": after == box.get("before")},
            "swapped, project same")

        # (2) The inspection folder is replaced after the inspecting Blender ran;
        # its cleanup must not remove the replacement.
        work = protect.new_workdir("r9_insp")
        src = C._project(os.path.join(tmp, "src2"))
        real_run = protect.run
        box2 = {}

        def run_then_swap(argv, allow, timeout, env=None, oracle=None, **kw):
            d = allow[0]
            payload = json.load(open(argv[-1], encoding="utf-8"))
            # Results now travel over the process pipe.
            C.move_workspace(protect, d, os.path.join(tmp, "parked_2"))
            C._project(d)
            box2["d"], box2["before"] = d, C._snapshot(d)
            return C._Run(b'<<FAILSAFE_INSPECT>>{"ok":true}<<END_INSPECT>>')
        protect.run = run_then_swap
        try:
            try:
                ps._run_inspect("blender", os.path.join(src, "shot.blend"), work, 1,
                                30)
                err = None
            except Exception as exc:
                err = "%s: %s" % (type(exc).__name__, exc)
        finally:
            protect.run = real_run
        d = box2.get("d")
        after = C._snapshot(d) if d and os.path.isdir(d) else None
        add("inspection: the inspection folder replaced after Blender ran; the "
            "project put at its name is untouched",
            bool(d) and after == box2.get("before"),
            {"swapped": bool(d), "project same": after == box2.get("before"),
             "error": err}, "swapped, project same")
        protect.rmtree_force(work)

        # (3) A folder Failsafe has no record of making is never removed.
        other = C._project(os.path.join(base, protect.WORK_PREFIX + "unrecorded"))
        before = C._snapshot(other)
        gone = protect.rmtree_force(other)
        after = C._snapshot(other) if os.path.isdir(other) else None
        add("cleanup: a folder Failsafe has no record of making is not removed "
            "(and not reported as removed)", after == before and not gone,
            {"project same": after == before, "reported gone": gone},
            "project same, not reported gone")

        # (4) control: a genuine abandoned folder is still swept.
        ctl = protect.new_workdir("r9_ctl")
        C._project(os.path.join(ctl, "sub"))
        C._forge(protect, ctl, C._dead_pid(), 1)
        swept = protect.sweep_stale(min_age=0)
        add("cleanup control: a stale folder with unrecorded project data stays and is reported",
            os.path.basename(ctl) not in swept and os.path.isfile(os.path.join(ctl, "sub", "shot.blend")) and any(ctl in x for x in protect.CLEANUP_LEFT),
            {"swept": os.path.basename(ctl) in swept}, "reported")
        protect.release_work(ctl)

        # (5) control: an inspection folder is removed after a normal inspection.
        work = protect.new_workdir("r9_insp_ctl")

        def run_ok(argv, allow, timeout, env=None, oracle=None, **kw):
            payload = json.load(open(argv[-1], encoding="utf-8"))
            # Results now travel over the process pipe.
            return C._Run(b'<<FAILSAFE_INSPECT>>{"ok":true}<<END_INSPECT>>')
        protect.run = run_ok
        try:
            res = ps._run_inspect("blender", os.path.join(src, "shot.blend"), work, 1,
                                  30)
        finally:
            protect.run = real_run
        left = os.listdir(work)
        add("inspection control: the inspection folder is removed after a normal "
            "inspection", res.get("ok") and not any(n.startswith("inspect_")
                                                    for n in left),
            {"ok": res.get("ok"), "left": left}, "ok, nothing left")
        protect.rmtree_force(work)

        # (6) Linux: a bind-mounted folder with mode 0111 inside a throwaway folder
        # keeps its permissions and contents.
        if IS_LINUX:
            r = _linux_ns(protect, tmp, "perm")
            ok = isinstance(r, dict) and r.get("ok")
            add("cleanup: a bind-mounted folder (mode 0111) inside a throwaway folder "
                "keeps its permissions and contents", ok, r, "ok")
        else:
            add("cleanup: a bind-mounted folder (mode 0111) inside a throwaway folder "
                "keeps its permissions and contents", True, "n/a (Linux mounts)",
                "n/a")

        # (7) LOW: interrupted while the project is inspected.
        before_names = set(os.listdir(base))
        state, restore = C._scan_env(protect, ps)

        def interrupt(*a, **k):
            raise KeyboardInterrupt("simulated")
        ps._run_inspect = interrupt
        d = os.path.join(tmp, "p7")
        os.makedirs(d)
        blend = os.path.join(d, "shot.blend")
        with open(blend, "wb") as fh:
            fh.write(b"BLENDER-v300 r9 7")
        try:
            try:
                ps.build(blend, "blender", (5, 2, 3))
                got = "returned"
            except KeyboardInterrupt:
                got = "interrupted"
        finally:
            restore()
        new = sorted(n for n in set(os.listdir(base)) - before_names
                     if n.startswith(protect.WORK_PREFIX))
        add("interrupted while inspecting: the interruption goes on and no throwaway "
            "folder is left", got == "interrupted" and not new,
            {"result": got, "left": new}, "interrupted, nothing left")

        # (8) LOW: interrupted while the ownership record is written.
        before_names = set(os.listdir(base))
        real_open = protect.__dict__.get("open")

        def int_open(f, mode="r", *a, **k):
            if "x" in mode and str(f).endswith(protect.OWNER_FILE):
                raise KeyboardInterrupt("simulated")
            return open(f, mode, *a, **k)
        # POSIX (round 10) writes the record through the held folder.
        real_wr = getattr(protect, "_write_record_fd", None)

        def int_write(*a, **k):
            raise KeyboardInterrupt("simulated")
        protect.open = int_open
        if real_wr is not None and not IS_WIN:
            protect._write_record_fd = int_write
        try:
            try:
                protect.new_workdir("r9_int")
                got = "returned"
            except KeyboardInterrupt:
                got = "interrupted"
        finally:
            if real_open is None:
                del protect.open
            else:
                protect.open = real_open
            if real_wr is not None:
                protect._write_record_fd = real_wr
        new = sorted(n for n in set(os.listdir(base)) - before_names
                     if n.startswith(protect.WORK_PREFIX))
        add("interrupted while the ownership record is written: no unrecorded "
            "throwaway folder is left", got == "interrupted" and not new,
            {"result": got, "left": new}, "interrupted, nothing left")
    finally:
        undo()


def _linux_ns(protect, tmp, mode):
    base = tempfile.mkdtemp(prefix="r9_ns_", dir=tmp)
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


def _ns_child(repo, base, mode):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                           ctypes.c_ulong, ctypes.c_void_p]
    MS_BIND, MS_REC, MS_PRIVATE = 4096, 16384, 1 << 18
    libc.mount(b"none", b"/", None, MS_REC | MS_PRIVATE, None)

    def mount(src, dst, fstype=None, flags=0):
        if libc.mount(os.fsencode(src), os.fsencode(dst),
                      fstype.encode() if fstype else None, flags, None) != 0:
            e = ctypes.get_errno()
            raise OSError(e, "mount %s on %s: %s" % (src, dst, os.strerror(e)))
    protect, ps = _R8()._load(repo)
    C = _C()
    wb = os.path.join(base, "wb")
    os.makedirs(wb)
    protect.work_base = lambda: wb
    if mode == "perm":
        act = protect.new_workdir("ns_perm")
        os.makedirs(os.path.join(act, "m"))
        proj = C._project(os.path.join(base, "proj"))
        os.chmod(proj, 0o111)
        mount(proj, os.path.join(act, "m"), flags=MS_BIND)
        os.chmod(proj, 0o755)
        before = C._snapshot(proj)
        os.chmod(proj, 0o111)
        # Without the power to ignore folder permissions (as an ordinary user
        # has): only then does a 0111 folder refuse to be listed, which is when
        # cleanup used to change its permissions.
        # The folders above the project (made by the test runner, 0700) must
        # stay passable once that power is gone: test folders under the temp
        # folder only.
        tmproot = os.path.realpath(tempfile.gettempdir())
        q = os.path.dirname(proj)
        while q.startswith(tmproot + os.sep):
            os.chmod(q, stat.S_IMODE(os.stat(q).st_mode) | 0o711)
            q = os.path.dirname(q)
        dropped = _drop_dac(libc)
        protect.rmtree_force(act)
        mode_after = stat.S_IMODE(os.stat(proj).st_mode)
        os.chmod(proj, 0o755)
        after = C._snapshot(proj)
        print(json.dumps({"ok": mode_after == 0o111 and after == before and dropped,
                          "mode after": oct(mode_after), "dac dropped": dropped,
                          "project same": after == before}))
        return
    if mode == "dangling":
        by_name, restore = _R8()._env(protect, ps)
        ram = os.path.join(base, "ram")
        os.makedirs(ram)
        mount("ramfs", ram, "ramfs")
        out = {}
        fluid = [{"kind": "fluid", "where": "Fluid", "dir": "//cache_fluid"}]
        for key, target, want in (("ramfs", os.path.join(ram, "nowhere"), "refused"),
                                  ("control", os.path.join(base, "nowhere_ok"),
                                   "scanned")):
            d = os.path.join(base, "p_" + key)
            blend = _R8()._blend(os.path.join(d, "shot.blend"), "dg " + key)
            os.symlink(target, os.path.join(d, "cache_fluid"))
            by_name.clear()
            by_name["shot.blend"] = {"caches": fluid}
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                got = (o.status, o.reason)
            except Exception as exc:
                got = ("ESCAPED", "%s: %s" % (type(exc).__name__, exc))
            out[key] = {"ok": got[0] == want, "outcome": got[0],
                        "reason": (got[1] or "")[-140:]}
        restore()
        print(json.dumps(out))
        return
    print(json.dumps({"error": "unknown mode %s" % mode}))


def _drop_dac(libc):
    """Drop CAP_DAC_OVERRIDE and CAP_DAC_READ_SEARCH from this process (Linux
    capset). True when they are gone."""
    import ctypes

    class Hdr(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32),
                    ("inheritable", ctypes.c_uint32)]
    h = Hdr(0x20080522, 0)
    d = (Data * 2)()
    if libc.capget(ctypes.byref(h), d) != 0:
        return False
    mask = ~((1 << 1) | (1 << 2)) & 0xFFFFFFFF
    d[0].effective &= mask
    d[0].permitted &= mask
    d[0].inheritable &= mask
    if libc.capset(ctypes.byref(h), d) != 0:
        return False
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith("CapEff:"):
                return not (int(line.split()[1], 16) & 0b110)
    return False


# ==================================================================== reporting
class _Left:
    """Make every throwaway-folder removal leave the folder and say so."""

    def __init__(self, protect):
        self.p = protect
        self.real = protect.rmtree_force

    def __enter__(self):
        p = self.p

        def leave(path, *a, **k):
            p._note_left(path, "simulated: a mount was there")
            return False
        p.rmtree_force = leave
        return self

    def __exit__(self, *exc):
        self.p.rmtree_force = self.real
        return False


def _report_rows(protect, ps, tmp, add):
    C = _C()
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    undo = _with_base(protect, base)
    state, restore = C._scan_env(protect, ps)
    made = []
    real_new = protect.new_workdir

    def tracked(tag):
        w = real_new(tag)
        made.append(w)
        return w
    protect.new_workdir = tracked
    try:
        d = os.path.join(tmp, "p9")
        os.makedirs(d)
        blend = os.path.join(d, "shot.blend")
        with open(blend, "wb") as fh:
            fh.write(b"BLENDER-v300 r9 report")

        # (a) The inspection refuses; its cleanup has to leave something.
        def refuse(*a, **k):
            raise protect.Refused("simulated refusal")
        ps._run_inspect = refuse
        with _Left(protect):
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                got = (o.status, (o.extra or {}).get("cleanup_left"))
            except Exception as exc:
                got = ("ESCAPED %s" % exc, None)
        add("a refused scan whose cleanup had to leave something says so",
            got[0] == "refused" and bool(got[1]),
            {"status": got[0], "cleanup_left": got[1]}, "refused, left reported")
        restore()
        state, restore = C._scan_env(protect, ps)

        # (b) An unexpected error inside the scan: a defined outcome, cleaned up.
        real_sp = ps._scan_project

        def boom(*a, **k):
            raise RuntimeError("simulated failure")
        ps._scan_project = boom
        n0 = len(made)
        try:
            try:
                o = ps.scan(blend, ["--json"], blender="blender", version=(5, 2, 3),
                            facts={})
                got = o.status
            except Exception as exc:
                got = "ESCAPED %s: %s" % (type(exc).__name__, exc)
        finally:
            ps._scan_project = real_sp
        leftover = [w for w in made[n0:] if os.path.lexists(w)]
        add("an unexpected error inside a scan is an error outcome (not an escaping "
            "exception) and the throwaway folder is removed",
            got == "error" and not leftover, {"status": got, "left": leftover},
            "error, nothing left")

        # (c) The batch result and its text report carry a refused scan's
        # leftover warning.
        try:
            from failsafe import batch
        except Exception:
            sys.modules.pop("failsafe.batch", None)
            stub = types.ModuleType("failsafe.cli")
            stub.EXIT_CLEAN, stub.EXIT_BLOCKING, stub.EXIT_UNVERIFIED, \
                stub.EXIT_USAGE = 0, 1, 2, 3
            had = sys.modules.get("failsafe.cli")
            sys.modules["failsafe.cli"] = stub
            sys.modules["failsafe"].cli = stub
            try:
                from failsafe import batch
            finally:
                if had is not None:
                    sys.modules["failsafe.cli"] = had
        fake = ps.Outcome("refused", reason="simulated", extra={
            "cleanup_left": ["/tmp/x (simulated: a mount was there)"]})
        pf = batch.scan_file_protected(blend, {}, scan=lambda *a, **k: fake)
        text = batch.format_batch_report(d, 1, [pf], 2, False)
        add("batch: a refused file's leftover warning is in its result and in the "
            "text report", bool(pf.get("cleanup_left")) and "/tmp/x" in text,
            {"result has it": bool(pf.get("cleanup_left")),
             "report has it": "/tmp/x" in text}, "both")
    finally:
        protect.new_workdir = real_new
        restore()
        undo()


# ============================================================ final comparison
def _drift_rows(protect, ps, tmp, add):
    C = _C()
    state, restore = C._scan_env(protect, ps)
    real_run = protect.run
    try:
        info = {}

        def remake(d):
            c = os.path.join(d, "cache_fluid")
            ino = os.lstat(c).st_ino
            os.rmdir(c)
            # Made again until the file system hands back the same inode number
            # (as the outside review saw), or 50 tries.
            for _ in range(50):
                os.mkdir(c)
                if os.lstat(c).st_ino == ino:
                    break
                os.rmdir(c)
            else:
                os.mkdir(c)
            info["inode reused"] = os.lstat(c).st_ino == ino

        def replace_sub(d):
            sub = os.path.join(d, "cache_fluid", "config")
            os.rename(sub, os.path.join(d, "elsewhere"))
            os.mkdir(sub)

        cases = [("an empty cache folder deleted and made again", remake,
                  "refused"),
                 ("a cache sub-folder replaced by another of the same name",
                  replace_sub, "refused"),
                 ("control: nothing changes", None, "scanned")]
        for i, (what, mutate, want) in enumerate(cases):
            d = os.path.join(tmp, "dr%d" % i)
            os.makedirs(os.path.join(d, "cache_fluid", "config"))
            if i == 0:
                os.rmdir(os.path.join(d, "cache_fluid", "config"))
            blend = os.path.join(d, "shot.blend")
            with open(blend, "wb") as fh:
                fh.write(b"BLENDER-v300 r9 drift %d" % i)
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
            label = ("final comparison: %s during a scan -> refused" % what) \
                if want == "refused" else \
                "final comparison control: nothing changes -> scanned"
            g = {"outcome": got[0], "reason": (got[1] or "")[-110:]}
            if i == 0:
                g.update(info)
            add(label, got[0] == want, g, want)
    finally:
        protect.run = real_run
        restore()


# ============================================================ output locations
def _map_rows(protect, ps, tmp, add):
    from failsafe import location
    by_name, restore = _R8()._env(protect, ps)
    try:
        by_name.clear()
        d = os.path.join(tmp, "a", "b", "proj")
        blend = _R8()._blend(os.path.join(d, "shot.blend"), "map")
        proj = ps.build(blend, "blender", (5, 2, 3))
        try:
            location.set_map(proj.mirror, proj.root, proj.mirror_top, proj.top,
                             proj.mirrored_rel(), None, proj.base)
            mdir = os.path.dirname(proj.mirror_top)

            def scene(raw):
                tail = raw[2:].replace("\\", "/")
                p = os.path.normpath(os.path.join(
                    mdir, *[c for c in tail.split("/") if c]))
                fp = os.path.join(p, "0001.png") if raw.endswith("/") \
                    else p + "0001.png"
                return types.SimpleNamespace(render=types.SimpleNamespace(
                    filepath=raw, frame_path=lambda frame=1: fp))

            def where(raw):
                try:
                    return os.path.dirname(location.frame_path(scene(raw), 1))
                except OSError as exc:
                    return "UNKNOWN (%s)" % exc

            def same(a, b):
                return isinstance(a, str) and not a.startswith("UNKNOWN") and \
                    os.path.normcase(os.path.normpath(a)) == \
                    os.path.normcase(os.path.normpath(b))
            pad = proj.mirror.replace("\\", "/").rstrip("/").split("/")[-1]
            raw = "//../%s/renders/" % pad
            want = os.path.join(os.path.dirname(d), pad, "renders")
            got = where(raw)
            wrong = os.path.join(d, "renders")
            add("an output path that climbs above the project and comes down through "
                "a folder named like the mirror's padding (%s) is mapped to the "
                "right original folder (or UNKNOWN), never the project's own" % raw,
                (same(got, want) or str(got).startswith("UNKNOWN"))
                and not same(got, wrong), got, want)

            parts = [c for c in os.path.normpath(mdir).replace("\\", "/").split("/")
                     if c]
            wparts = [c for c in os.path.dirname(os.path.normpath(proj.work))
                      .replace("\\", "/").split("/") if c]
            k = len(parts) - len(wparts)
            raw2 = "//" + "../" * k + "out/"
            got2 = where(raw2)
            want2 = os.path.normpath(os.path.join(os.path.dirname(d),
                                                  *([os.pardir] * (k - 1)), "out"))
            temp_side = os.path.join(os.path.dirname(os.path.normpath(proj.work)),
                                     "out")
            add("an output path that climbs past the whole throwaway folder is mapped "
                "from the original (%d levels), never to the temporary folder" % k,
                (same(got2, want2) or str(got2).startswith("UNKNOWN"))
                and not same(got2, temp_side), got2, want2)

            got3 = where("//renders/")
            add("output location control: //renders/ is the project's own renders "
                "folder", same(got3, os.path.join(d, "renders")), got3,
                os.path.join(d, "renders"))
        finally:
            location.clear()
            proj.cleanup()
    finally:
        restore()


def _fs_rows(protect, ps, tmp, add):
    labels = {"ramfs": "a cache name holding a link that leads nowhere, into an "
                       "unsupported file system -> refused",
              "control": "control: the same dangling link into a supported file "
                         "system -> scanned"}
    if not IS_LINUX:
        for k in ("ramfs", "control"):
            add("source file systems: " + labels[k], True, "n/a (Linux mounts)",
                "n/a")
        return
    res = _linux_ns(protect, tmp, "dangling")
    for k in ("ramfs", "control"):
        r = res.get(k) if isinstance(res, dict) else None
        add("source file systems: " + labels[k], bool(r and r.get("ok")), r or res,
            "ok")


# ===================================================================== the rows
def round9_rows(protect, ps, tmp):
    rows = []

    def add(label, ok, got, want):
        rows.append(("round9: " + label, bool(ok), got, want))

    for name, fn in (("cleanup", _cleanup_rows), ("reporting", _report_rows),
                     ("drift", _drift_rows), ("output locations", _map_rows),
                     ("file systems", _fs_rows)):
        sub = tempfile.mkdtemp(prefix="r9_%s_" % name.replace(" ", ""), dir=tmp)
        try:
            fn(protect, ps, sub, add)
        except Exception as exc:                        # the group itself broke
            import traceback
            add("%s group ran without error" % name, False,
                "%s: %s %s" % (type(exc).__name__, exc,
                               traceback.format_exc()[-600:]), "no error")
    return rows


EXPECTED_ROWS = 19


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ns-child":
        _ns_child(sys.argv[2], sys.argv[3], sys.argv[4])
        sys.exit(0)
    _p, _ps = _R8()._load(os.path.abspath(sys.argv[1]))
    _t = os.path.realpath(tempfile.mkdtemp(prefix="fs_a01r9_"))
    try:
        _rows = round9_rows(_p, _ps, _t)
    finally:
        shutil.rmtree(_t, ignore_errors=True)
    for _l, _ok, _g, _w in _rows:
        print("%s  %s\n      got:  %r\n      want: %s" % ("PASS" if _ok else "FAIL",
                                                          _l, _g, _w))
    print("%d/%d passed (expected %d)" % (sum(r[1] for r in _rows), len(_rows),
                                          EXPECTED_ROWS))
