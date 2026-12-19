# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 review round 3: the manifest export under concurrent changes.

Plain Python, no Blender: ``export_rows(protect, tmp)`` returns rows
``(label, ok, got, want)``. Every row records that its hook RAN and what the
mutation DID ("hook" / "mutation" in ``got``), and the attacks that a weaker
exporter would lose to have a NEGATIVE CONTROL: the same mutation run against a
deliberately naive exporter (or with nothing held) must succeed in reaching the
protected folder, proving the row can tell protection from luck. A row that
doesn't apply on this OS passes with "n/a" so the count is the same everywhere.

Run directly (``python audit01_export.py <repo>``) it prints the rows, which is
how the bundle shows the same rows failing on the previous candidate.
"""
import os
import shutil
import subprocess
import sys
import tempfile

IS_WIN = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
SRC = b'{"manifest": "failsafe"}\n' * 64          # 1600 bytes
KEEP = b"cache data that must not change"


def _mk_link(link, target):
    if IS_WIN:
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True,
                       capture_output=True)
    else:
        os.symlink(target, link)


def _rm_link(link):
    if IS_WIN:
        os.rmdir(link)                      # removes the junction, not its target
    else:
        os.unlink(link)


def _setup(tmp, tag):
    rd = tempfile.mkdtemp(prefix="fs_x_%s_" % tag, dir=tmp)
    good, cache = os.path.join(rd, "good"), os.path.join(rd, "cache")
    os.makedirs(good)
    os.makedirs(cache)
    with open(os.path.join(cache, "keep.bin"), "wb") as fh:
        fh.write(KEEP)
    src = os.path.join(rd, "src.json")
    with open(src, "wb") as fh:
        fh.write(SRC)
    return rd, good, cache, src


def _content(cache):
    """Files under ``cache`` with content, other than the untouched keep.bin;
    plus whether keep.bin is intact. Empty files (withdrawn residue) excluded."""
    found = []
    for dp, _dns, fns in os.walk(cache):
        for f in fns:
            p = os.path.join(dp, f)
            if os.path.relpath(p, cache) == "keep.bin":
                continue
            if os.path.getsize(p) > 0:
                found.append(os.path.relpath(p, cache).replace(os.sep, "/"))
    try:
        with open(os.path.join(cache, "keep.bin"), "rb") as fh:
            keep = fh.read() == KEEP
    except OSError:
        keep = False
    return sorted(found), keep


def _residue(cache):
    return sorted(os.path.relpath(os.path.join(dp, f), cache).replace(os.sep, "/")
                  for dp, _d, fns in os.walk(cache) for f in fns
                  if os.path.relpath(os.path.join(dp, f), cache) != "keep.bin")


def _read(p):
    try:
        with open(p, "rb") as fh:
            return fh.read()
    except OSError:
        return None


LAST = {}          # the path the last successful export returned


def _run(protect, src, dst, files=(), dirs=(), hook=None, guard=None):
    protect._EXPORT_RACE_HOOK = hook
    LAST.clear()
    try:
        if guard is not None:
            LAST["path"] = protect.export_file(src, dst, guard=guard)
        else:
            LAST["path"] = protect.export_file(src, dst, list(files), list(dirs))
        return "written", ""
    except protect.Refused as exc:
        return "refused", exc.reason
    except OSError as exc:
        return "oserror", str(exc)
    finally:
        protect._EXPORT_RACE_HOOK = None


def _hook(stage_wanted, fn, rec):
    """A hook that runs ``fn`` at ``stage_wanted``. Also accepts the previous
    candidate's one-argument hook (called once, where "bound" is now)."""
    def h(*a):
        stage = a[0] if len(a) == 3 else "bound"
        info = a[2] if len(a) == 3 else {}
        rec.setdefault("stages", []).append(stage)
        if stage == stage_wanted and "hook" not in rec:
            rec["hook"] = stage
            fn(a[1] if len(a) == 3 else a[0], info)
    return h


def _try(rec, key, fn):
    try:
        fn()
        rec[key] = True
    except OSError as exc:
        rec[key] = "blocked: %s" % type(exc).__name__
        rec[key + "_errno"] = exc.errno
        rec[key + "_winerror"] = getattr(exc, "winerror", None)


# Windows "the protection blocked it": only these classifications count, so an
# unrelated failure (missing path, bad setup) can't pass as protection.
# 32 = ERROR_SHARING_VIOLATION, 5 = ERROR_ACCESS_DENIED (Windows refuses to
# rename a folder with an open handle below it), 80 = ERROR_FILE_EXISTS.
WIN_BLOCK = {"PermissionError": (5, 32), "FileExistsError": (80,)}


def win_native_open(path, create_new=False):
    """Windows: open ``path`` for writing through CreateFileW (not the C runtime,
    whose errors carry no Windows code), so a refusal raises OSError WITH its
    winerror (32 sharing violation, 80 file exists, ...). Returns a handle that
    the caller closes with win_close."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    h = k32.CreateFileW(path, 0x40000000, 0x7, None, 1 if create_new else 3, 0x80,
                        None)
    if h in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return h


def win_close(h):
    import ctypes
    ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))


def win_blocked(rec, key="mutation", cls="PermissionError"):
    return IS_WIN and rec.get(key) == "blocked: %s" % cls and \
        rec.get(key + "_winerror") in WIN_BLOCK[cls]


def hardlink(srcp, dst, follow):
    """Add a hard link ``dst`` to ``srcp``. With ``follow`` (Linux
    /proc/self/fd/N of an O_TMPFILE) this must be linkat(AT_SYMLINK_FOLLOW):
    os.link without a dir_fd calls link(2), which links the /proc entry itself
    and fails with EXDEV, so a dir_fd is always passed."""
    d = os.open(os.path.dirname(dst) or ".", os.O_RDONLY)
    try:
        os.link(srcp, os.path.basename(dst), dst_dir_fd=d, follow_symlinks=follow)
    finally:
        os.close(d)


def _naive_export(src, dst, hook):
    """NEGATIVE CONTROL: write by path after the hook (what 98aee9e did)."""
    hook("bound", dst, {})
    with open(src, "rb") as a, open(dst, "xb") as b:
        b.write(a.read())


def _dirfd_export(src, dst, hook):
    """NEGATIVE CONTROL (POSIX): create through an open folder, no re-check."""
    parent, name = os.path.split(dst)
    dfd = os.open(parent, os.O_RDONLY)
    try:
        hook("bound", dst, {})
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=dfd)
        with open(src, "rb") as a:
            os.write(fd, a.read())
        os.close(fd)
    finally:
        os.close(dfd)


def export_rows(protect, tmp):
    rows = []

    def add(label, fn):
        try:
            ok, got, want = fn()
        except Exception as exc:                       # the row itself broke
            ok, got, want = False, "row error: %s: %s" % (type(exc).__name__, exc), \
                "no error"
        rows.append(("export: " + label, bool(ok), got, want))

    # 1. Link re-pointed right after the path check (round-2 finding).
    def r_after_check():
        rd, good, cache, src = _setup(tmp, "a")
        link = os.path.join(rd, "out")
        _mk_link(link, good)
        rec = {}
        orig = protect.check_export

        def wrapped(*a, **k):
            r = orig(*a, **k)
            rec["hook"] = "after_check"
            _rm_link(link)
            _mk_link(link, cache)
            rec["mutation"] = os.path.realpath(link) == os.path.realpath(cache)
            return r
        protect.check_export = wrapped
        try:
            res = _run(protect, src, os.path.join(link, "manifest.json"), [], [cache])
        finally:
            protect.check_export = orig
        content, keep = _content(cache)
        # control: the same swap, then a write by path, lands in the cache
        rd2, good2, cache2, src2 = _setup(tmp, "a_ctl")
        link2 = os.path.join(rd2, "out")
        _mk_link(link2, good2)
        _naive_export(src2, os.path.join(link2, "manifest.json"),
                      lambda *a: (_rm_link(link2), _mk_link(link2, cache2)))
        ctl = _content(cache2)[0]
        got = (res[0], content, keep, rec, "control:", ctl)
        return (res[0] == "refused" and not content and keep and rec.get("mutation")
                and ctl == ["manifest.json"]), got, \
            "refused; cache unchanged; mutation done; control wrote into the cache"
    add("a link in the path re-pointed into a cache right after the path check -> "
        "refused (control: a path write lands in the cache)", r_after_check)

    # 2. Link re-pointed after the folder was opened and judged.
    def r_after_bind():
        rd, good, cache, src = _setup(tmp, "b")
        link = os.path.join(rd, "out")
        _mk_link(link, good)
        rec = {}

        def swap(_d, _i):
            _rm_link(link)
            _mk_link(link, cache)
            rec["mutation"] = os.path.realpath(link) == os.path.realpath(cache)
        res = _run(protect, src, os.path.join(link, "manifest.json"), [], [cache],
                   hook=_hook("bound", swap, rec))
        content, keep = _content(cache)
        in_good = _read(os.path.join(good, "manifest.json")) == SRC
        rd2, good2, cache2, src2 = _setup(tmp, "b_ctl")
        link2 = os.path.join(rd2, "out")
        _mk_link(link2, good2)
        _naive_export(src2, os.path.join(link2, "manifest.json"),
                      lambda *a: (_rm_link(link2), _mk_link(link2, cache2)))
        ctl = _content(cache2)[0]
        got = (res, content, keep, in_good, rec, "control:", ctl)
        return (rec.get("hook") == "bound" and rec.get("mutation") and
                res[0] == "written" and in_good and not content and keep and
                ctl == ["manifest.json"]), got, \
            "hook ran at 'bound', link re-pointed; written complete to the verified " \
            "folder; cache unchanged; control wrote into the cache"
    add("the link re-pointed after the folder was opened and judged -> the file is "
        "created complete in the VERIFIED folder (control: lands in the cache)",
        r_after_bind)

    # 3/4. The verified folder (3) or an ancestor of it (4) moved into the cache.
    def r_move(ancestor):
        def run():
            rd, _good, cache, src = _setup(tmp, "c%d" % ancestor)
            top = os.path.join(rd, "anc") if ancestor else os.path.join(rd, "g2")
            folder = os.path.join(top, "good") if ancestor else top
            os.makedirs(folder)
            rec = {}

            def move(_d, _i):
                _try(rec, "mutation",
                     lambda: os.rename(top, os.path.join(cache, "moved")))
            res = _run(protect, src, os.path.join(folder, "manifest.json"), [],
                       [cache], hook=_hook("bound", move, rec))
            content, keep = _content(cache)
            # control: the same move with nothing held succeeds, and (POSIX) an
            # exporter that doesn't re-check then writes into the cache
            rd2, _g2, cache2, src2 = _setup(tmp, "c%d_ctl" % ancestor)
            top2 = os.path.join(rd2, "anc") if ancestor else os.path.join(rd2, "g2")
            folder2 = os.path.join(top2, "good") if ancestor else top2
            os.makedirs(folder2)
            ctl = {}
            if IS_WIN:
                _try(ctl, "moved_unheld",
                     lambda: os.rename(top2, os.path.join(cache2, "moved")))
                ctl_ok = ctl["moved_unheld"] is True
            else:
                _dirfd_export(src2, os.path.join(folder2, "manifest.json"),
                              lambda *a: os.rename(top2, os.path.join(cache2,
                                                                      "moved")))
                ctl["content"] = _content(cache2)[0]
                ctl_ok = len(ctl["content"]) == 1
            got = (res, content, keep, rec, "residue:", _residue(cache), "control:",
                   ctl)
            if IS_WIN:
                ok = (win_blocked(rec) and res[0] == "written" and
                      _read(os.path.join(folder, "manifest.json")) == SRC)
                want = ("move BLOCKED by the held folder (PermissionError, winerror "
                        "5/32); written")
            else:
                ok = (rec.get("mutation") is True and res[0] == "refused" and
                      ("nothing was left behind" in res[1] or
                       "emptied" in res[1]))
                want = "move done; refused; Failsafe's file emptied or never named"
            return ok and not content and keep and ctl_ok, got, \
                want + "; no content in the cache; control reached the cache"
        return run
    add("the verified folder moved into the cache before the file is created -> "
        "%s (control: reaches the cache)" % ("blocked" if IS_WIN else "refused"),
        r_move(0))
    add("an ANCESTOR of the verified folder moved into the cache -> %s (control: "
        "reaches the cache)" % ("blocked" if IS_WIN else "refused"), r_move(1))

    # 5. Review r3 finding 1: the file being written renamed, another file put at
    # its name; cleanup must never delete that other file.
    def r_rename_swap():
        rd, good, cache, src = _setup(tmp, "r1")
        dst = os.path.join(good, "manifest.json")
        rec = {}
        stolen = os.path.join(rd, "stolen.part")
        victim = b"someone else's file"

        def swap(d, info):
            name = info.get("tmp") or d
            rec["name"] = os.path.basename(name)

            def go():
                os.rename(name, stolen)
                with open(name, "wb") as fh:
                    fh.write(victim)
            _try(rec, "mutation", go)
        if hasattr(protect, "_FORCE_NAMED_STAGE"):
            protect._FORCE_NAMED_STAGE = True
        try:
            res = _run(protect, src, dst, [], [cache], hook=_hook("written", swap, rec))
        finally:
            if hasattr(protect, "_FORCE_NAMED_STAGE"):
                protect._FORCE_NAMED_STAGE = False
        victim_left = _read(os.path.join(good, rec.get("name", "?"))) == victim or \
            _read(dst) == victim
        got = (res, rec, "victim intact:", victim_left, "stolen size:",
               len(_read(stolen) or b"") if os.path.exists(stolen) else None,
               "dst:", _read(dst) is not None and len(_read(dst)))
        if IS_WIN:
            # control: the same rename of a file nobody holds succeeds
            ctl = {}
            free = os.path.join(good, "free.txt")
            with open(free, "wb") as fh:
                fh.write(b"x")
            _try(ctl, "renamed", lambda: os.rename(free, stolen))
            got = got + ("control:", ctl)
            ok = (win_blocked(rec) and res[0] == "written" and _read(dst) == SRC
                  and ctl["renamed"] is True)
            want = ("rename of the open file BLOCKED (winerror 5/32); written "
                    "complete; control: an unheld file renames")
        else:
            ok = (rec.get("hook") == "written" and rec.get("mutation") is True and
                  res[0] == "refused" and victim_left and
                  _read(stolen) == b"" and "deleted nothing" in res[1] and
                  _read(dst) != SRC)
            want = ("hook ran at 'written', swap done; refused; the other file "
                    "INTACT; Failsafe's file emptied; nothing deleted")
        return ok, got, want
    add("the file being written renamed and another file put at its name -> "
        "refused and the other file is NOT deleted (Failsafe deletes nothing it "
        "can't prove is its own)", r_rename_swap)

    # 6-8. Review r3 finding 2: short writes, no progress, error after progress.
    def r_write(kind):
        def run():
            rd, good, cache, src = _setup(tmp, "w_" + kind)
            dst = os.path.join(good, "manifest.json")
            calls = []
            real = os.write

            def fake(fd, data):
                calls.append(len(data))
                if kind == "short":
                    return real(fd, bytes(data[:1]))
                if kind == "zero":
                    return 0 if len(calls) > 1 else real(fd, bytes(data[:7]))
                if len(calls) > 1:
                    raise OSError(5, "simulated I/O error")
                return real(fd, bytes(data[:7]))
            had = hasattr(protect, "_os_write")
            if had:
                protect._os_write = fake
            else:
                protect.os.write = fake
            try:
                res = _run(protect, src, dst, [], [cache])
            finally:
                if had:
                    protect._os_write = real
                else:
                    protect.os.write = real
            leftover = [f for f in os.listdir(good) if _read(os.path.join(good, f))]
            got = (res, "write calls:", len(calls), "dst bytes:",
                   None if _read(dst) is None else len(_read(dst)),
                   "files with content in the folder:", leftover)
            if kind == "short":
                ok = res[0] == "written" and _read(dst) == SRC and \
                    len(calls) == len(SRC)
                want = "every byte written (one per call); content identical"
            else:
                ok = len(calls) >= 2 and res[0] == "refused" and \
                    _read(dst) is None and not leftover
                want = "refused; no destination; no partial content left"
            return ok, got, want
        return run
    add("writes that accept one byte at a time -> continued until complete, "
        "content identical", r_write("short"))
    add("a write that stops making progress (returns 0) -> refused, no partial "
        "destination", r_write("zero"))
    add("a write error after partial progress -> refused, no partial destination",
        r_write("error"))

    # 9. Review r3 finding 3: the protected folder renamed after the check and the
    # link pointed at its new name; the identity taken at inspection still holds.
    def r_renamed_dir():
        rd, good, cache, src = _setup(tmp, "r3")
        link = os.path.join(rd, "out")
        _mk_link(link, good)
        guard = protect.ExportGuard([], [cache])
        ren = os.path.join(rd, "cache_renamed")
        rec = {}
        orig = protect.check_export

        def wrapped(*a, **k):
            r = orig(*a, **k)
            rec["hook"] = "after_check"
            os.rename(cache, ren)
            _rm_link(link)
            _mk_link(link, ren)
            rec["mutation"] = os.path.realpath(link) == os.path.realpath(ren)
            return r
        protect.check_export = wrapped
        try:
            res = _run(protect, src, os.path.join(link, "manifest.json"), guard=guard)
        finally:
            protect.check_export = orig
        content, keep = _content(ren)
        # control: identities re-taken from the PATHS now no longer cover it
        fresh = protect.ExportGuard([], [cache])
        ren_ident = (os.stat(ren).st_dev, os.stat(ren).st_ino)
        ctl = ren_ident not in fresh.dirs
        got = (res, content, keep, rec, "control (fresh identities miss it):", ctl)
        return (rec.get("mutation") and res[0] == "refused" and not content and keep
                and ctl), got, "refused; renamed cache unchanged; control misses it"
    add("the protected folder RENAMED after the check and the link pointed at its "
        "new name -> refused by the identity kept from inspection", r_renamed_dir)

    # 10. A protected folder whose identity can't be re-established -> refused.
    def r_gone_dir():
        rd, good, cache, src = _setup(tmp, "r3b")
        guard = protect.ExportGuard([], [cache])
        shutil.move(cache, os.path.join(rd, "elsewhere"))
        res = _run(protect, src, os.path.join(good, "manifest.json"), guard=guard)
        return res[0] == "refused" and "changed since" in res[1] and \
            _read(os.path.join(good, "manifest.json")) is None, res, \
            "refused: the cache changed since inspection"
    add("a protected folder that can no longer be found where it was inspected -> "
        "refused (not silently dropped)", r_gone_dir)

    # 11. Review r3 finding 4: a hard link to the output added inside the cache
    # while it is written.
    def r_hardlink():
        rd, good, cache, src = _setup(tmp, "r4")
        dst = os.path.join(good, "manifest.json")
        rec = {}
        hl = os.path.join(cache, "hl.json")

        def link(d, info):
            if info.get("tmp"):
                srcp, follow = info["tmp"], False
            elif IS_LINUX and info.get("fd") is not None:
                srcp, follow = "/proc/self/fd/%d" % info["fd"], True
            else:
                srcp, follow = d, False
            if IS_WIN:
                _try(rec, "mutation", lambda: os.link(srcp, hl))
            else:
                _try(rec, "mutation", lambda: hardlink(srcp, hl, follow))
        res = _run(protect, src, dst, [], [cache], hook=_hook("written", link, rec))
        content, keep = _content(cache)
        got = (res, rec, "cache content:", content, keep, "hl size:",
               os.path.getsize(hl) if os.path.exists(hl) else None,
               "dst:", None if _read(dst) is None else len(_read(dst)))
        if rec.get("mutation") is True:
            ok = res[0] == "refused" and not content and keep and \
                _read(dst) in (None, b"")
            want = "link made -> refused; the linked file emptied; no content in cache"
        else:
            # Only Windows may block it; on POSIX the link must really be made.
            ok = win_blocked(rec) and rec.get("hook") == "written" and \
                res[0] == "written" and _read(dst) == SRC and not content and keep
            want = "Windows: link BLOCKED -> written (POSIX: the link must be made)"
        return ok, got, want
    add("a hard link to the output added inside a cache while it is written -> "
        "refused and the content withdrawn (or the link blocked)", r_hardlink)

    # 12. The staged-file path (macOS always; Linux when O_TMPFILE is missing).
    def r_named():
        if IS_WIN:
            return True, "n/a (Windows creates the file in the held folder)", "n/a"
        rd, good, cache, src = _setup(tmp, "named")
        dst = os.path.join(good, "manifest.json")
        protect._FORCE_NAMED_STAGE = True
        try:
            res = _run(protect, src, dst, [], [cache])
        finally:
            protect._FORCE_NAMED_STAGE = False
        left = sorted(os.listdir(good))
        return res[0] == "written" and _read(dst) == SRC and left == \
            ["manifest.json"], (res, left), \
            "written complete by a no-replace rename; no staged file left"
    add("the staged-file publish (no-replace rename) writes the complete file and "
        "leaves nothing else", r_named)

    # 13. The destination name taken by someone else while the output is written.
    def r_name_taken():
        rd, good, cache, src = _setup(tmp, "taken")
        dst = os.path.join(good, "manifest.json")
        rec = {}
        theirs = b"their manifest"

        def take(d, _i):
            def go():
                if IS_WIN:
                    win_close(win_native_open(d, create_new=True))
                    return
                with open(d, "xb") as fh:
                    fh.write(theirs)
            _try(rec, "mutation", go)
        res = _run(protect, src, dst, [], [cache], hook=_hook("written", take, rec))
        got = (res, rec, "dst:", _read(dst))
        if IS_WIN:
            ctl = {}

            def free_create():
                win_close(win_native_open(os.path.join(good, "free.json"),
                                          create_new=True))
            _try(ctl, "created", free_create)
            got = got + ("control:", ctl)
            ok = win_blocked(rec, cls="FileExistsError") and \
                res[0] == "written" and _read(dst) == SRC and ctl["created"] is True
            want = ("their create BLOCKED (FileExistsError, winerror 80); written; "
                    "control: the same create at a free name works")
        else:
            ok = rec.get("mutation") is True and res[0] == "refused" and \
                _read(dst) == theirs and "never overwrites" in res[1]
            want = "refused; their file untouched (never replaced)"
        return ok, got, want
    add("the destination name created by someone else while the output is written "
        "-> never replaced", r_name_taken)

    # 14. Windows: handle conversion fails after the file was created.
    def r_osfhandle():
        if not IS_WIN:
            return True, "n/a (Windows only)", "n/a"
        import msvcrt
        rd, good, cache, src = _setup(tmp, "osfh")
        dst = os.path.join(good, "manifest.json")
        real = msvcrt.open_osfhandle
        calls = []

        def boom(*a):
            calls.append(1)
            raise OSError(24, "simulated: too many open files")
        msvcrt.open_osfhandle = boom
        try:
            res = _run(protect, src, dst, [], [cache])
        finally:
            msvcrt.open_osfhandle = real
        gone = not os.path.lexists(dst)
        return calls and res[0] == "refused" and gone and "deleted" in res[1], \
            (res, len(calls), "dst gone:", gone), \
            "refused; the created file deleted through its handle"
    add("Windows: converting the new file's handle fails -> the file is deleted "
        "and the handle closed", r_osfhandle)

    # 15. Windows: the delete-through-handle itself fails -> reported.
    def r_delete_fails():
        if not IS_WIN:
            return True, "n/a (Windows only)", "n/a"
        rd, good, cache, src = _setup(tmp, "delf")
        dst = os.path.join(good, "manifest.json")
        real_d, real_w = protect._win_delete, protect._os_write
        protect._win_delete = lambda k32, h: False
        protect._os_write = lambda fd, data: 0
        try:
            res = _run(protect, src, dst, [], [cache])
        finally:
            protect._win_delete, protect._os_write = real_d, real_w
        left = _read(dst)
        try:
            os.unlink(dst)
        except OSError:
            pass
        return res[0] == "refused" and "couldn't be removed" in res[1] and \
            left == b"" and dst in res[1], (res, "left:", left), \
            "refused; says it couldn't be removed, where, and that it was emptied"
    add("Windows: the cleanup delete fails -> the refusal says so and where the "
        "(emptied) file is", r_delete_fails)

    # 16. Case-sensitive folders: protected "Cache" next to an unprotected "cache".
    def r_case():
        rd = tempfile.mkdtemp(prefix="fs_x_case_", dir=tmp)
        src = os.path.join(rd, "src.json")
        with open(src, "wb") as fh:
            fh.write(SRC)
        base = os.path.join(rd, "cs")
        os.makedirs(base)
        how = "native"
        if IS_WIN:
            p = subprocess.run(["fsutil.exe", "file", "setCaseSensitiveInfo", base,
                                "enable"], capture_output=True)
            if p.returncode != 0:
                return True, "n/a: case-sensitive folders unavailable on this " \
                    "runner (%s)" % (p.stdout or p.stderr).decode(
                        "utf-8", "replace").strip()[:120], "n/a"
            how = "fsutil setCaseSensitiveInfo"
        upper = os.path.join(base, "Cache")
        os.makedirs(upper)
        lower = os.path.join(base, "cache")
        try:
            os.makedirs(lower)
            distinct = True
        except FileExistsError:
            distinct = False                     # case-insensitive volume
        res_u = _run(protect, src, os.path.join(upper, "m.json"), [], [upper])
        res_l = _run(protect, src, os.path.join(lower, "m.json"), [], [upper])
        want_l = "written" if distinct else "refused"
        return res_u[0] == "refused" and res_l[0] == want_l, \
            (how, "distinct:", distinct, res_u[0], res_l[0]), \
            "Cache refused; cache %s" % want_l
    add("case: the protected 'Cache' refused; a DIFFERENT 'cache' (case-sensitive "
        "folder) allowed, the same one (case-insensitive) refused", r_case)

    # 17. The folder moved into the cache AFTER the file was published.
    def r_after_publish():
        rd, _good, cache, src = _setup(tmp, "pub")
        folder = os.path.join(rd, "g3")
        os.makedirs(folder)
        rec = {}

        def move(_d, _i):
            _try(rec, "mutation", lambda: os.rename(folder, os.path.join(cache, "mv")))
        res = _run(protect, src, os.path.join(folder, "manifest.json"), [], [cache],
                   hook=_hook("published", move, rec))
        content, keep = _content(cache)
        got = (res, rec, "content:", content, keep, "residue:", _residue(cache))
        if IS_WIN:
            ctl = {}
            f2 = os.path.join(rd, "g3_ctl")
            os.makedirs(f2)
            _try(ctl, "moved_unheld", lambda: os.rename(f2, os.path.join(cache, "c")))
            got = got + ("control:", ctl)
            ok = win_blocked(rec) and res[0] == "written" and not content and \
                ctl["moved_unheld"] is True
            want = "move BLOCKED (winerror 5/32); written; control: unheld folder moves"
        else:
            ok = rec.get("hook") == "published" and rec.get("mutation") is True and \
                res[0] == "refused" and not content and keep and "emptied" in res[1]
            want = "hook ran at 'published', move done; refused; the published " \
                "file emptied; no content in the cache"
        return ok, got, want
    add("the folder moved into the cache right AFTER the file was published -> "
        "refused and the file emptied (Windows: blocked)", r_after_publish)
    # 18/19. Review r4 finding 1: the published output truncated, or rewritten at
    # the same size, before the post-checks. Negative control: the same mutation
    # with the content re-check switched off is reported as a success.
    def r_corrupt(kind):
        def run():
            rd, good, cache, src = _setup(tmp, "cor_" + kind)
            dst = os.path.join(good, "manifest.json")

            def mutate_path(d):
                if IS_WIN:              # the attempt by path, with its native code
                    win_close(win_native_open(d))
                    return
                with open(d, "r+b") as fh:
                    if kind == "truncate":
                        fh.truncate(0)
                    else:
                        fh.seek(len(SRC) // 2)
                        fh.write(b"X")

            def mutate_fd(fd):
                if kind == "truncate":
                    os.ftruncate(fd, 0)
                else:
                    os.lseek(fd, len(SRC) // 2, os.SEEK_SET)
                    os.write(fd, b"X")

            def attack(rec):
                def h(d, info):
                    _try(rec, "mutation", lambda: mutate_path(d))
                    if IS_WIN:            # the path is blocked: corrupt via the fd
                        mutate_fd(info["fd"])
                        rec["simulated_via_fd"] = True
                    rec["size_after"] = os.fstat(info["fd"]).st_size
                return h
            rec = {}
            res = _run(protect, src, dst, [], [cache],
                       hook=_hook("published", attack(rec), rec))
            out = _read(dst)
            # negative control: content re-check off -> "success" with bad content
            ctl = {}
            rd2, good2, cache2, src2 = _setup(tmp, "cor_%s_ctl" % kind)
            dst2 = os.path.join(good2, "manifest.json")
            real = getattr(protect, "_verify_content", None)
            if real is not None:
                protect._verify_content = lambda *a, **k: None
            try:
                ctl_res = _run(protect, src2, dst2, [], [cache2],
                               hook=_hook("published", attack(ctl), ctl))
            finally:
                if real is not None:
                    protect._verify_content = real
            ctl_bad = ctl_res[0] == "written" and _read(dst2) != SRC
            got = (res, rec, "dst bytes:", None if out is None else len(out),
                   "control:", ctl_res[0], "control content wrong:", ctl_bad)
            mutated = (win_blocked(rec) and rec.get("simulated_via_fd")) if IS_WIN \
                else rec.get("mutation") is True
            ok = rec.get("hook") == "published" and mutated and \
                res[0] == "refused" and "changed after it was written" in res[1] \
                and out != SRC and ctl_bad
            return ok, got, ("mutation done%s; refused (content re-checked through "
                             "the descriptor); control without the re-check reports "
                             "success with wrong content" % (
                                 " (path BLOCKED, done via the descriptor)" if IS_WIN
                                 else ""))
        return run
    add("the published output TRUNCATED before the post-checks -> refused, never "
        "reported as exported (control: without the re-check it is)",
        r_corrupt("truncate"))
    add("the published output REWRITTEN AT THE SAME SIZE before the post-checks -> "
        "refused (control: without the re-check it is reported as exported)",
        r_corrupt("samesize"))

    # 20. Review r4 finding 2: the returned path must lead to the output.
    def r_location():
        rd, good, cache, src = _setup(tmp, "loc")
        link = os.path.join(rd, "out")
        _mk_link(link, good)
        other = os.path.join(rd, "other")
        os.makedirs(other)
        rec = {}

        def swap(_d, _i):
            _rm_link(link)
            _mk_link(link, other)
            rec["mutation"] = os.path.realpath(link) == os.path.realpath(other)
        req = os.path.join(link, "manifest.json")
        res = _run(protect, src, req, [], [cache], hook=_hook("bound", swap, rec))
        where = LAST.get("path")
        real = os.path.join(good, "manifest.json")
        try:
            same = where is not None and os.path.samefile(where, real)
        except OSError:
            same = False
        req_missing = not os.path.lexists(req)
        # the plain case returns exactly the requested path
        rd2, good2, cache2, src2 = _setup(tmp, "loc_plain")
        plain = os.path.join(good2, "manifest.json")
        res2 = _run(protect, src2, plain, [], [cache2])
        plain_ok = res2[0] == "written" and LAST.get("path") == plain
        got = (res, rec, "returned:", where, "leads to the output:", same,
               "requested path missing:", req_missing, "plain returns request:",
               plain_ok)
        return (rec.get("mutation") and res[0] == "written" and same and
                _read(where) == SRC and where != os.path.abspath(req) and
                req_missing and plain_ok), got, \
            "written in the verified folder; the RETURNED path leads to it (not the " \
            "re-pointed request); plain export returns the request"
    add("a link in the path re-pointed after binding -> the returned location is "
        "the real, verified output (not the request that now leads elsewhere)",
        r_location)

    # 21. Review r4 finding 3: the exact path of a protected folder that didn't
    # exist at inspection.
    def r_absent_exact():
        rd, good, cache, src = _setup(tmp, "abs")
        missing = os.path.join(rd, "blendcache_new")
        guard = protect.ExportGuard([], [cache, missing])
        res = _run(protect, src, missing, guard=guard)
        inside = _run(protect, src, os.path.join(missing, "m.json"), guard=guard)
        created = os.path.lexists(missing)
        return res[0] == "refused" and not created and inside[0] != "written", \
            (res, "inside:", inside[0], "created:", created), \
            "refused before anything is created; nothing at the protected name"
    add("the exact path of a protected folder that did not exist -> refused before "
        "anything is created there", r_absent_exact)
    return rows


if __name__ == "__main__":
    # Load protect.py on its own (the add-on package needs Blender).
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "protect", os.path.join(os.path.abspath(sys.argv[1]), "failsafe", "protect.py"))
    _p = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_p)
    _t = tempfile.mkdtemp(prefix="fs_a01x_")
    try:
        _rows = export_rows(_p, _t)
    finally:
        shutil.rmtree(_t, ignore_errors=True)
    for _l, _ok, _g, _w in _rows:
        print("%s  %s\n      got:  %r\n      want: %s" % ("PASS" if _ok else "FAIL",
                                                          _l, _g, _w))
    print("%d/%d passed" % (sum(r[1] for r in _rows), len(_rows)))
