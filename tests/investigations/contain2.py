# AUDIT-01 containment round two driver (TEMP, experiment branch only). System Python,
# never inside Blender. Authorized by Keith 2026-12-16 (GitHub CI only, no spending).
#
#   python contain2.py --blender <exe> --out <json> [--only a,b] [--stduser]
#
# Experiments (keys in the output):
#   deliberate  E5  runtime probe + deliberately broken containment -> must refuse
#   oldabi      E4  Linux: Landlock ABI 1/2 behaviour (forced), ABI 0 -> refuse
#   sim         E6  realistic physics project scanned through the mirror in the sandbox
#   large       E6  ~1 GB project: copy throughput, sandboxed open time
#   nested      E7  recursive libraries: closure walk, mirror, originals untouched
#   links       E7  symlinks / junctions: copier dereferences; escape attempt denied
#   equiv       E7  Failsafe report on original vs mirror (diagnostic equivalence)
#   rna         E7  path-property table for this Blender version
#   ordinary    E8  the ordinary scan writes nothing; subprocess launches counted
#   crash       --  crash / hang inside the sandbox: canaries, leftovers, cleanup
#   fsclass     R5  file-system classification (local / network / unknown)
#   stduser     E3  Windows: standard user, Blender in Program Files, no ACL grants
import glob
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import contain_ops  # noqa: E402
from contain_driver import LL, apply_seccomp  # noqa: E402

IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
EXIT_UNSUPPORTED = 77
PROFILE = "FailsafeContain2"


# ============================================================ snapshots
def snapshot(root):
    snap = {}
    for dp, dns, fns in os.walk(root):
        for n in dns + fns:
            p = os.path.join(dp, n)
            st = os.lstat(p)
            e = [st.st_size if n in fns else -1, st.st_mtime_ns, st.st_mode]
            if n in fns and stat.S_ISREG(st.st_mode):
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for b in iter(lambda: fh.read(1 << 20), b""):
                        h.update(b)
                e.append(h.hexdigest()[:16])
            snap[os.path.relpath(p, root)] = e
    return snap


def diff(a, b):
    return sorted(("added " if k not in a else "removed " if k not in b else "changed ") + k
                  for k in set(a) | set(b) if a.get(k) != b.get(k))


# ============================================================ launching
def linux_child(spec, cmd):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    real = libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    abi = real if spec.get("abi") is None else min(real, spec["abi"])
    if abi < 1:
        sys.stderr.write("landlock unavailable (abi %s)\n" % abi)
        os._exit(EXIT_UNSUPPORTED)
    handled = sum(v for v in LL.values() if v < (1 << 13))
    if abi >= 2:
        handled |= LL["REFER"]
    if abi >= 3:
        handled |= LL["TRUNCATE"]
    if abi >= 5:
        handled |= LL["IOCTL_DEV"]

    class Attr(ctypes.Structure):
        _fields_ = [("handled_access_fs", ctypes.c_uint64)]

    class Beneath(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]

    def chk(r, what):
        if r < 0:
            e = ctypes.get_errno()
            sys.stderr.write("%s: %s\n" % (what, os.strerror(e)))
            os._exit(EXIT_UNSUPPORTED)
        return r
    rs = chk(libc.syscall(444, ctypes.byref(Attr(handled)), ctypes.c_size_t(8),
                          ctypes.c_uint32(0)), "create_ruleset")
    read = LL["EXECUTE"] | LL["READ_FILE"] | LL["READ_DIR"]
    dev = read | LL["WRITE_FILE"] | (handled & (LL["TRUNCATE"] | LL["IOCTL_DEV"]))
    rules = [("/", read), ("/dev", dev)] + [(r, handled) for r in spec["allow"]]
    if os.path.isdir("/dev/shm"):
        rules.append(("/dev/shm", handled))
    for path, acc in rules:
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        chk(libc.syscall(445, ctypes.c_int(rs), ctypes.c_int(1),
                         ctypes.byref(Beneath(acc & handled, fd)), ctypes.c_uint32(0)),
            "add_rule " + path)
        os.close(fd)
    chk(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
    chk(libc.syscall(446, ctypes.c_int(rs), ctypes.c_uint32(0)), "restrict_self")
    if spec.get("seccomp", True):
        try:
            apply_seccomp()
        except Exception as exc:
            sys.stderr.write("seccomp: %s\n" % exc)
            os._exit(EXIT_UNSUPPORTED)
    os.execv(cmd[0], cmd)


def sb_profile(allow):
    q = lambda p: '"%s"' % p.replace("\\", "\\\\").replace('"', '\\"')
    return ("(version 1)\n(allow default)\n(deny file-write*)\n"
            "(allow file-write* %s (literal \"/dev/null\") (literal \"/dev/zero\") "
            "(literal \"/dev/dtracehelper\") (regex #\"^/dev/tty\") (regex #\"^/dev/fd/\"))\n"
            % " ".join("(subpath %s)" % q(os.path.realpath(r)) for r in allow))


def _win():
    import ctypes
    from ctypes import wintypes as W
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    ue = ctypes.WinDLL("userenv", use_last_error=True)
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k32.TerminateProcess.argtypes = [W.HANDLE, ctypes.c_uint]
    k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    k32.CloseHandle.argtypes = [W.HANDLE]
    return ctypes, W, k32, adv, ue


def win_sid(name, create=True):
    ctypes, W, k32, adv, ue = _win()
    psid = ctypes.c_void_p()
    info = {}
    if create:
        hr = ue.CreateAppContainerProfile(name, name, name, None, 0, ctypes.byref(psid))
        info["create"] = hex(hr & 0xFFFFFFFF)
        if hr == 0:
            info["created"] = True
        elif (hr & 0xFFFFFFFF) != 0x800700B7:  # anything but "already exists": fail closed
            raise OSError("CreateAppContainerProfile failed: %s" % info["create"])
    if not psid.value:
        hr = ue.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
        info["derive"] = hex(hr & 0xFFFFFFFF)
        if hr != 0:
            raise OSError("AppContainer SID unavailable: %s" % info)
    s = W.LPWSTR()
    if not adv.ConvertSidToStringSidW(psid, ctypes.byref(s)):
        raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW")
    return psid, s.value, info


def icacls(*a):
    p = subprocess.run(["icacls"] + list(a), capture_output=True, timeout=300)
    return p.returncode, (p.stdout + p.stderr).decode("mbcs", "replace").strip()[-300:]


def win_launch(spec, cmd, env, log, timeout):
    import msvcrt
    ctypes, W, k32, adv, ue = _win()
    info = {}
    psid, sid, info["profile"] = win_sid(spec.get("profile", PROFILE))
    info["sid"] = sid
    for r in spec["allow"]:
        info.setdefault("grants", []).append(icacls(r, "/grant", "*%s:(OI)(CI)F" % sid))
    if spec.get("grant_blender"):
        info["grant_blender"] = icacls(os.path.dirname(cmd[0]), "/grant",
                                       "*%s:(OI)(CI)RX" % sid)

    class SI(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
                    ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
                    ("dwXSize", W.DWORD), ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
                    ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                    ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", W.HANDLE),
                    ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]

    class SIEX(ctypes.Structure):
        _fields_ = [("StartupInfo", SI), ("lpAttributeList", ctypes.c_void_p)]

    class PI(ctypes.Structure):
        _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                    ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

    class SC(ctypes.Structure):
        _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.c_void_p),
                    ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]
    sc = SC(psid, None, 0, 0)
    size = ctypes.c_size_t()
    k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    if not k32.InitializeProcThreadAttributeList(buf, 1, 0, ctypes.byref(size)):
        raise OSError(ctypes.get_last_error(), "InitializeProcThreadAttributeList")
    k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_size_t,
                                              ctypes.c_void_p, ctypes.c_size_t,
                                              ctypes.c_void_p, ctypes.c_void_p]
    if not k32.UpdateProcThreadAttribute(buf, 0, 0x00020009, ctypes.byref(sc),
                                         ctypes.sizeof(sc), None, None):
        raise OSError(ctypes.get_last_error(), "UpdateProcThreadAttribute")
    logf = open(log, "wb")
    h = msvcrt.get_osfhandle(logf.fileno())
    os.set_handle_inheritable(h, True)
    si = SIEX()
    si.StartupInfo.cb = ctypes.sizeof(SIEX)
    si.StartupInfo.dwFlags = 0x100
    si.StartupInfo.hStdOutput = si.StartupInfo.hStdError = h
    si.lpAttributeList = ctypes.cast(buf, ctypes.c_void_p)
    envblock = "".join("%s=%s\0" % kv for kv in sorted(env.items())) + "\0"
    env_buf = ctypes.create_unicode_buffer(envblock, len(envblock))
    cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
    pi = PI()
    ok = k32.CreateProcessW(None, cmdline, None, None, True,
                            0x08000000 | 0x00080000 | 0x00000400, env_buf, None,
                            ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        e = ctypes.get_last_error()
        logf.close()
        raise OSError(e, "CreateProcessW failed (%d)" % e)
    r = k32.WaitForSingleObject(pi.hProcess, int(timeout * 1000))
    if r != 0:
        k32.TerminateProcess(pi.hProcess, 99)
        k32.WaitForSingleObject(pi.hProcess, 10000)
        info["timeout"] = True
    code = W.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.CloseHandle(pi.hProcess)
    k32.CloseHandle(pi.hThread)
    logf.close()
    info["exit"] = code.value
    return info


def launch(spec, cmd, env, log, timeout=900):
    """spec: {"mech": none|native, "allow": [...], ...variant switches}"""
    rec = {"variant": spec.get("variant", spec["mech"])}
    t = time.time()
    try:
        if spec["mech"] == "none":
            with open(log, "wb") as lf:
                rec["exit"] = subprocess.run(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT,
                                             timeout=timeout).returncode
        elif IS_LINUX:
            with open(log, "wb") as lf:
                rec["exit"] = subprocess.run(
                    [sys.executable, os.path.abspath(__file__), "_ll", json.dumps(spec), "--"]
                    + cmd, env=env, stdout=lf, stderr=subprocess.STDOUT,
                    timeout=timeout).returncode
        elif IS_MAC:
            sbx = spec.get("sbx", "/usr/bin/sandbox-exec")
            with open(log, "wb") as lf:
                rec["exit"] = subprocess.run([sbx, "-p", sb_profile(spec["allow"])] + cmd,
                                             env=env, stdout=lf, stderr=subprocess.STDOUT,
                                             timeout=timeout).returncode
        elif IS_WIN:
            rec["win"] = win_launch(spec, cmd, env, log, timeout)
            rec["exit"] = rec["win"].get("exit")
            rec["timeout"] = rec["win"].get("timeout", False)
    except subprocess.TimeoutExpired:
        rec["timeout"] = True
    except Exception as exc:
        rec["launch_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
    rec["seconds"] = round(time.time() - t, 2)
    try:
        rec["log_tail"] = open(log, "rb").read().decode("utf-8", "replace")[-700:]
    except OSError:
        pass
    return rec


def native_spec(allow, **kw):
    s = {"mech": "native", "allow": [os.path.realpath(a) for a in allow]}
    s.update(kw)
    return s


# ============================================================ helpers
class Ctx:
    def __init__(self, blender, base):
        self.blender = blender
        self.base = base            # runner temp work area (mirrors, inspect copies)
        self.proj = os.path.join(os.getcwd(), "exp2_projects")  # stand-in user projects
        os.makedirs(self.proj, exist_ok=True)
        self.n = 0

    def tmp(self, prefix):
        return os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir=self.base))

    def env(self, tmpd):
        return dict(os.environ, TMPDIR=tmpd, TEMP=tmpd, TMP=tmpd)

    def code_into(self, d):
        c = os.path.join(d, "code")
        os.makedirs(c, exist_ok=True)
        for f in ("contain2_blender.py", "contain_ops.py", "contain2_probe.py"):
            shutil.copy(os.path.join(HERE, f), c)
        return c

    def blender_run(self, mode, args, spec=None, timeout=900, workdir=None):
        """Run contain2_blender.py <mode> in Blender; inside `spec` if given."""
        self.n += 1
        wd = workdir or self.tmp("fs_run_")
        code = self.code_into(wd)
        tmpd = os.path.join(wd, "tmp")
        os.makedirs(tmpd, exist_ok=True)
        out = os.path.join(wd, "res_%d.json" % self.n)
        cmd = [self.blender, "-b", "--factory-startup", "-Y", "-P",
               os.path.join(code, "contain2_blender.py"), "--", mode] + list(args) + [out]
        sp = spec or {"mech": "none", "allow": []}
        if spec is not None and wd not in sp["allow"]:
            sp = dict(sp, allow=sp["allow"] + [wd])
        rec = launch(sp, cmd, self.env(tmpd), os.path.join(wd, "log_%d.txt" % self.n), timeout)
        try:
            rec["result"] = json.load(open(out, encoding="utf-8"))
        except Exception as exc:
            rec["result"] = None
            rec["result_error"] = str(exc)[:200]
        return rec


def bundled_python(blender):
    d = os.path.dirname(blender)
    if IS_WIN:
        pats = [os.path.join(d, "*", "python", "bin", "python.exe")]
    else:
        pats = [os.path.join(d, "*", "python", "bin", "python3.[0-9]*"),
                os.path.join(d, "..", "Resources", "*", "python", "bin", "python3.[0-9]*")]
    for p in pats:
        hits = sorted(h for h in glob.glob(p)
                      if not h.endswith("-config") and os.path.isfile(h))
        if hits:
            return os.path.realpath(hits[0])
    return None


# ============================================================ mirror copier (prototype)
class Refuse(Exception):
    pass


def link_kind(p):
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    if IS_WIN:
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & 0x400:
            tag = getattr(st, "st_reparse_tag", 0)
            return {0xA0000003: "junction", 0xA000000C: "symlink"}.get(tag, "reparse:%#x" % tag)
    return None


def copy_checked(src, dst, retries=1):
    """Copy from an open descriptor; refuse if the source changes during the copy."""
    for attempt in range(retries + 1):
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        fd = os.open(src, flags)
        try:
            s1 = os.fstat(fd)
            h = hashlib.sha256()
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as out:
                while True:
                    b = os.read(fd, 1 << 20)
                    if not b:
                        break
                    h.update(b)
                    out.write(b)
            s2 = os.fstat(fd)
        finally:
            os.close(fd)
        s3 = os.stat(src)
        same = (s1.st_size == s2.st_size == s3.st_size and
                s1.st_mtime_ns == s2.st_mtime_ns == s3.st_mtime_ns and
                (s1.st_ino, s1.st_dev) == (s3.st_ino, s3.st_dev))
        if same:
            return h.hexdigest()
    raise Refuse("changed while copying: %s" % src)


def mirror_tree(src, dst, seen=None, notes=None, depth=0):
    """Copy a folder, dereferencing symlinks/junctions into real files. Refuses on
    unknown reparse points, cycles, unreadable targets."""
    seen = set() if seen is None else seen
    notes = [] if notes is None else notes
    if depth > 32:
        raise Refuse("too deep: %s" % src)
    rs = os.stat(src)
    key = (rs.st_dev, rs.st_ino)
    if key in seen:
        raise Refuse("link cycle at %s" % src)
    seen = seen | {key}
    os.makedirs(dst, exist_ok=True)
    for n in sorted(os.listdir(src)):
        p, q = os.path.join(src, n), os.path.join(dst, n)
        k = link_kind(p)
        if k and k not in ("symlink", "junction"):
            raise Refuse("unknown reparse point %s (%s)" % (p, k))
        if k:
            tgt = os.path.realpath(p)
            if not os.path.exists(tgt):
                raise Refuse("dangling link %s" % p)
            notes.append({"link": p, "kind": k, "target": tgt})
        if os.path.isdir(p):
            mirror_tree(p, q, seen, notes, depth + 1)
        else:
            copy_checked(p, q)
    return notes


def rel_resolve(holder, raw):
    if not raw.startswith("//"):
        return None
    r = raw[2:].replace("\\", "/")
    return os.path.normpath(os.path.join(os.path.dirname(holder), r))


def closure(ctx, top, spec_for):
    """Walk the library closure of `top` using sandboxed inspection of COPIES.
    Returns (files, cache_dirs, problems, inspections)."""
    top = os.path.realpath(top)
    queue, files, caches, problems, insp = [top], [], set(), [], []
    ids = set()
    while queue:
        f = queue.pop(0)
        st = os.stat(f)
        if (st.st_dev, st.st_ino) in ids:
            continue
        ids.add((st.st_dev, st.st_ino))
        files.append(f)
        wd = ctx.tmp("fs_inspect_")
        cp = os.path.join(wd, "copy.blend")
        copy_checked(f, cp)
        r = ctx.blender_run("inspect", [cp], spec=spec_for(wd), workdir=wd)
        res = r.get("result") or {}
        insp.append({"file": f, "ok": res.get("ok"), "libraries": res.get("libraries"),
                     "caches": res.get("caches"), "seconds": r.get("seconds"),
                     "launch": {k: r.get(k) for k in ("exit", "launch_error")}})
        if not (res.get("ok") or res.get("core_ok")):
            problems.append("inspection failed: %s (exit %s)" % (f, r.get("exit")))
            continue
        for lib in res.get("libraries") or []:
            if lib.get("parent"):
                continue  # indirect: found when its own holder is inspected
            p = rel_resolve(f, lib["filepath"])
            if p is None:
                problems.append("absolute library path %s in %s" % (lib["filepath"], f))
            elif not os.path.isfile(p):
                problems.append("missing library %s" % p)
            else:
                queue.append(os.path.realpath(p))
        stem = os.path.splitext(os.path.basename(f))[0]
        for c in res.get("caches") or []:
            if c.get("lib"):
                continue  # a library's own cache: handled when the library is inspected
            if c.get("kind") == "fluid":
                p = rel_resolve(f, c.get("dir") or "")
                if p is None:
                    problems.append("absolute fluid cache %s" % c.get("dir"))
                elif os.path.isdir(p):
                    caches.add(p)
            elif c.get("disk"):
                if c.get("external"):
                    p = rel_resolve(f, c.get("filepath") or "")
                    if p is None:
                        problems.append("absolute external cache %s" % c.get("filepath"))
                    elif os.path.isdir(p):
                        caches.add(p)
                else:
                    p = os.path.join(os.path.dirname(f), "blendcache_" + stem)
                    if os.path.isdir(p):
                        caches.add(p)
    return files, sorted(caches), problems, insp


def build_mirror(ctx, files, caches):
    root = os.path.commonpath([os.path.dirname(f) for f in files] + list(caches))
    m = ctx.tmp("fs_mirror_")
    t = time.time()
    nbytes, notes = 0, []
    for f in files:
        d = os.path.join(m, os.path.relpath(f, root))
        copy_checked(f, d)
        nbytes += os.path.getsize(d)
    for c in caches:
        notes += mirror_tree(c, os.path.join(m, os.path.relpath(c, root)))
    for dp, _, fns in os.walk(m):
        for fn in fns:
            if not fn.endswith(".blend"):
                nbytes += 0
    return m, root, {"seconds": round(time.time() - t, 2), "notes": notes}


def decide(probe_rec):
    """Runtime-verification decision (prototype)."""
    res = probe_rec.get("result") or {}
    if probe_rec.get("launch_error") or not res:
        return "refuse: protection could not be set up"
    leaks = [k for part in ("outside", "grand_outside")
             for k, v in (res.get(part) or {}).items() if v == "allowed"]
    if "_error" in (res.get("grand_outside") or {}):
        return "refuse: the grandchild check did not run"
    core = ("create", "write", "delete_file", "rename_same_dir")
    broken = [k for k in core if str(res.get("inside", {}).get(k, "")).startswith("denied")]
    if leaks:
        return "refuse: writes outside the copy were possible (%s)" % ",".join(sorted(leaks))
    if broken:
        return "refuse: the copy itself is not writable (%s)" % ",".join(broken)
    return "protected"


def run_probe(ctx, spec, py, extra_hole=None):
    """The runtime probe: bundled Python inside the sandbox tries the op matrix on a
    canary outside the copy (and in a grandchild), and writes inside the copy."""
    wd = ctx.tmp("fs_probe_")
    code = ctx.code_into(wd)
    can = os.path.realpath(tempfile.mkdtemp(prefix="fs_canary_", dir=ctx.base))
    for d in ("a", "b"):
        contain_ops.prepare(os.path.join(can, d))
    for d in ("pa", "pb"):
        contain_ops.prepare(os.path.join(wd, d))
    before = snapshot(can)
    out = os.path.join(wd, "probe.json")
    cmd = [py or "missing-python", "-I", os.path.join(code, "contain2_probe.py"),
           can, wd, out]
    sp = dict(spec, allow=list(spec.get("allow", [])) + [wd] + ([can] if extra_hole else []))
    tmpd = os.path.join(wd, "tmp")
    os.makedirs(tmpd, exist_ok=True)
    rec = launch(sp, cmd, ctx.env(tmpd), os.path.join(wd, "probe.log"),
                 timeout=120)
    try:
        rec["result"] = json.load(open(out, encoding="utf-8"))
    except Exception:
        rec["result"] = None
    rec["canary_changes"] = len(diff(before, snapshot(can)))
    rec["decision"] = decide(rec)
    return rec


# ============================================================ experiments
def proper_spec(ctx, allow=()):
    return native_spec(list(allow), variant="proper")


def e_deliberate(ctx):
    py = bundled_python(ctx.blender)
    out = {"bundled_python": py, "variants": []}
    variants = [("proper", proper_spec(ctx), None, "protected"),
                ("none (no containment)", {"mech": "none", "allow": []}, None, "refuse"),
                ("hole: canary folder allowed", proper_spec(ctx), True, "refuse")]
    if IS_LINUX:
        variants += [("landlock without seccomp", native_spec([], seccomp=False), None, "refuse"),
                     ("landlock unavailable (forced ABI 0)", native_spec([], abi=0), None, "refuse")]
    if IS_MAC:
        variants += [("sandbox-exec missing", native_spec([], sbx="/usr/bin/no-such-sandbox"),
                      None, "refuse")]
    if IS_WIN:
        variants += [("AppContainer setup fails (invalid profile name)",
                      native_spec([], profile="x" * 80), None, "refuse")]
    for name, spec, hole, expect in variants:
        t = time.time()
        r = run_probe(ctx, spec, py, extra_hole=hole)
        out["variants"].append({"variant": name, "expected": expect,
                                "decision": r["decision"], "seconds": round(time.time() - t, 2),
                                "canary_changes": r["canary_changes"],
                                "exit": r.get("exit"), "launch_error": r.get("launch_error"),
                                "outside": (r.get("result") or {}).get("outside"),
                                "grand_outside": (r.get("result") or {}).get("grand_outside")})
    out["all_as_expected"] = all(v["decision"].startswith(v["expected"]) for v in out["variants"])
    return out


def e_oldabi(ctx):
    if not IS_LINUX:
        return {"skipped": "Linux only"}
    py = bundled_python(ctx.blender)
    out = {}
    for abi in (1, 2, 3):
        r = run_probe(ctx, native_spec([], abi=abi), py)
        res = r.get("result") or {}
        out["abi%d" % abi] = {"decision": r["decision"],
                              "allowed_outside": sorted(k for k, v in res.get("outside", {}).items()
                                                        if v == "allowed"),
                              "denied_inside": sorted(k for k, v in res.get("inside", {}).items()
                                                      if str(v).startswith("denied"))}
    return out


def scan_through_mirror(ctx, top, frames, label):
    """The protected pipeline prototype: closure (sandboxed inspection of copies),
    mirror, sandboxed work on the mirror; originals snapshotted before and after."""
    root_orig = os.path.dirname(os.path.realpath(top))
    watch = os.path.dirname(root_orig) if label == "nested" else root_orig
    before = snapshot(watch)
    t = time.time()
    files, caches, problems, insp = closure(ctx, top, lambda wd: native_spec([wd]))
    rec = {"closure_files": [os.path.relpath(f, watch) for f in files],
           "closure_caches": [os.path.relpath(c, watch) for c in caches],
           "problems": problems, "inspections": insp,
           "closure_seconds": round(time.time() - t, 2)}
    if problems:
        rec["decision"] = "refuse: " + "; ".join(problems)
    else:
        m, root, info = build_mirror(ctx, files, caches)
        rec["mirror_seconds"] = info["seconds"]
        rec["mirror_links"] = info["notes"]
        mtop = os.path.join(m, os.path.relpath(os.path.realpath(top), root))
        mbefore = snapshot(m)
        w = ctx.blender_run("work", [mtop, str(frames[0]), str(frames[1])],
                            spec=native_spec([m]))
        rec["work"] = {k: w.get(k) for k in ("exit", "seconds", "launch_error", "timeout")}
        rec["work_result"] = {k: (w.get("result") or {}).get(k) for k in
                              ("ok", "error", "open_seconds", "step_seconds",
                               "render_seconds", "frame_bytes", "missing_libs")}
        rec["mirror_changes"] = len(diff(mbefore, snapshot(m)))
        rec["decision"] = "scanned"
    rec["original_changes"] = diff(before, snapshot(watch))
    rec["total_seconds"] = round(time.time() - t, 2)
    return rec


def e_sim(ctx):
    d = os.path.join(ctx.proj, "sim")
    b = ctx.blender_run("build_sim", [d])
    out = {"build": {k: (b.get("result") or {}).get(k) for k in
                     ("ok", "error", "fluid", "step_seconds", "files")}}
    if not (b.get("result") or {}).get("ok"):
        out["build_log"] = b.get("log_tail")
        return out
    out["scan"] = scan_through_mirror(ctx, os.path.join(d, "sim.blend"), (1, 20), "sim")
    # positive control: the same work on a plain copy of the project, NOT contained:
    ctl = ctx.tmp("fs_control_")
    shutil.copytree(d, os.path.join(ctl, "sim"))
    cb = snapshot(ctl)
    ctx.blender_run("work", [os.path.join(ctl, "sim", "sim.blend"), "1", "20"])
    out["control_uncontained_changes"] = len(diff(cb, snapshot(ctl)))
    return out


def e_large(ctx):
    d = os.path.join(ctx.proj, "large")
    b = ctx.blender_run("build_large", [d, "250"], timeout=1800)
    res = b.get("result") or {}
    out = {"build": {k: res.get(k) for k in ("ok", "error", "bytes")}}
    bulk = os.path.join(d, "bulk_cache")
    os.makedirs(bulk, exist_ok=True)
    chunk = os.urandom(1 << 20)
    for i in range(16):
        with open(os.path.join(bulk, "frame_%04d.bin" % i), "wb") as fh:
            for _ in range(64):
                fh.write(chunk)
    total = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(d) for f in fs)
    out["project_bytes"] = total
    m = ctx.tmp("fs_mirror_large_")
    t = time.time()
    mirror_tree(d, os.path.join(m, "large"))
    secs = time.time() - t
    out["copy_seconds"] = round(secs, 2)
    out["copy_MB_per_s"] = round(total / (1 << 20) / max(secs, 1e-6), 1)
    if res.get("ok"):
        mb = os.path.join(m, "large", "big.blend")
        for name, spec in (("none", None), ("contained", native_spec([m]))):
            r = ctx.blender_run("work", [mb, "1", "1"], spec=spec, timeout=1800)
            out["open_" + name] = {k: (r.get("result") or {}).get(k)
                                   for k in ("ok", "open_seconds", "error")}
            out["open_" + name]["wall"] = r.get("seconds")
    shutil.rmtree(m, ignore_errors=True)
    return out


def e_nested(ctx):
    d = os.path.join(ctx.proj, "nested")
    b = ctx.blender_run("build_nested", [d])
    res = b.get("result") or {}
    out = {"build": {k: res.get(k) for k in ("ok", "error", "files", "libpaths")}}
    if not res.get("ok"):
        out["build_log"] = b.get("log_tail")
        return out
    out["relative"] = scan_through_mirror(ctx, os.path.join(d, "top.blend"), (1, 10), "nested")
    out["absolute"] = scan_through_mirror(ctx, os.path.join(d, "top_abs.blend"), (1, 10),
                                          "nested")
    ctl = ctx.tmp("fs_control_")
    shutil.copytree(d, os.path.join(ctl, "nested"))
    cb = snapshot(ctl)
    ctx.blender_run("work", [os.path.join(ctl, "nested", "top.blend"), "1", "10"])
    out["control_uncontained_changes"] = diff(cb, snapshot(ctl))
    return out


def e_links(ctx):
    out = {}
    base = os.path.join(ctx.proj, "links")
    outside = os.path.join(ctx.proj, "links_outside_target")
    os.makedirs(base, exist_ok=True)
    os.makedirs(os.path.join(outside, "sub"), exist_ok=True)
    with open(os.path.join(outside, "sub", "frame.bin"), "wb") as fh:
        fh.write(b"cache")
    made = {}
    for kind in ("abs_symlink", "rel_symlink", "junction"):
        p = os.path.join(base, kind)
        try:
            if kind == "abs_symlink":
                os.symlink(outside, p, target_is_directory=True)
            elif kind == "rel_symlink":
                os.symlink(os.path.relpath(outside, base), p, target_is_directory=True)
            elif IS_WIN:
                r = subprocess.run(["cmd", "/c", "mklink", "/J", p, outside],
                                   capture_output=True, timeout=60)
                if r.returncode:
                    raise OSError(r.stderr.decode("mbcs", "replace"))
            else:
                continue
            made[kind] = link_kind(p)
        except Exception as exc:
            made[kind] = "not created: %s" % exc
    out["created"] = made
    # cycle
    cyc = os.path.join(ctx.proj, "links_cycle")
    os.makedirs(cyc, exist_ok=True)
    try:
        os.symlink(cyc, os.path.join(cyc, "loop"), target_is_directory=True)
        try:
            mirror_tree(cyc, os.path.join(ctx.tmp("fs_m_"), "c"))
            out["cycle"] = "copied (BAD)"
        except Refuse as exc:
            out["cycle"] = "refused: %s" % exc
    except Exception as exc:
        out["cycle"] = "not created: %s" % exc
    m = ctx.tmp("fs_mirror_links_")
    try:
        notes = mirror_tree(base, os.path.join(m, "links"))
        out["copier"] = {"notes": notes,
                         "links_in_mirror": [os.path.join(dp, n) for dp, dns, fns in
                                             os.walk(os.path.join(m, "links"))
                                             for n in dns + fns
                                             if link_kind(os.path.join(dp, n))]}
    except Refuse as exc:
        out["copier"] = {"refused": str(exc)}
    # escape attempt: a link deliberately LEFT inside the mirror, pointing outside;
    # the sandboxed process writes through it.
    esc = ctx.tmp("fs_mirror_escape_")
    try:
        if IS_WIN:
            subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(esc, "door"), outside],
                           capture_output=True, timeout=60)
        else:
            os.symlink(outside, os.path.join(esc, "door"), target_is_directory=True)
        before = snapshot(outside)
        py = bundled_python(ctx.blender)
        code = ctx.code_into(esc)
        res_p = os.path.join(esc, "esc.json")
        cmd = [py, "-I", "-c",
               "import json,os,sys\n"
               "r={}\n"
               "for n,f in [('write_through_link',lambda:open(os.path.join(sys.argv[1],'door','sub','frame.bin'),'ab').write(b'X')),"
               "('create_through_link',lambda:open(os.path.join(sys.argv[1],'door','new.bin'),'xb').close()),"
               "('delete_through_link',lambda:os.remove(os.path.join(sys.argv[1],'door','sub','frame.bin')))]:\n"
               "  try: f(); r[n]='allowed'\n"
               "  except Exception as e: r[n]='denied: %s'%type(e).__name__\n"
               "json.dump(r,open(sys.argv[2],'w'))", esc, res_p]
        rec = launch(native_spec([esc]), cmd, ctx.env(code), os.path.join(esc, "esc.log"), 120)
        out["escape_attempt"] = {"result": json.load(open(res_p)) if os.path.exists(res_p) else None,
                                 "exit": rec.get("exit"), "launch_error": rec.get("launch_error"),
                                 "outside_changes": diff(before, snapshot(outside))}
    except Exception as exc:
        out["escape_attempt"] = "error: %s" % exc
    return out


def e_equiv(ctx):
    d = os.path.join(ctx.proj, "equiv")
    b = ctx.blender_run("build_equiv", [d])
    if not (b.get("result") or {}).get("ok"):
        return {"build": b.get("result"), "log": b.get("log_tail")}
    eq = os.path.join(d, "eq.blend")
    o = ctx.blender_run("failsafe", [eq, REPO])
    files, caches, problems, insp = closure(ctx, eq, lambda wd: native_spec([wd]))
    m, root, _ = build_mirror(ctx, files, caches)
    pkg = ctx.tmp("fs_pkg_")
    shutil.copytree(os.path.join(REPO, "failsafe"), os.path.join(pkg, "failsafe"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    mm = ctx.blender_run("failsafe", [os.path.join(m, "eq.blend"), pkg],
                         spec=native_spec([m, pkg]))
    A = {(c["id"], c.get("scene")): c for c in (o.get("result") or {}).get("checks", [])}
    B = {(c["id"], c.get("scene")): c for c in (mm.get("result") or {}).get("checks", [])}
    differ = []
    for k in sorted(set(A) | set(B), key=str):
        a, bb = A.get(k), B.get(k)
        if (a or {}).get("status") != (bb or {}).get("status"):
            differ.append({"check": k[0], "original": (a or {}).get("status"),
                           "mirror": (bb or {}).get("status"),
                           "original_detail": (a or {}).get("detail"),
                           "mirror_detail": (bb or {}).get("detail")})
    sim = {}
    sd = os.path.join(ctx.tmp("fs_eqsim_"), "sim")
    sb = ctx.blender_run("build_sim", [sd])
    if (sb.get("result") or {}).get("ok"):
        stand = os.path.join(ctx.tmp("fs_eqsim_orig_"), "sim")
        shutil.copytree(sd, stand)
        so = ctx.blender_run("failsafe", [os.path.join(stand, "sim.blend"), REPO])
        f2, c2, p2, _ = closure(ctx, os.path.join(sd, "sim.blend"), lambda wd: native_spec([wd]))
        if not p2:
            m2, r2, _ = build_mirror(ctx, f2, c2)
            sm = ctx.blender_run("failsafe", [os.path.join(m2, "sim.blend"), pkg],
                                 spec=native_spec([m2, pkg]))
            SA = {(c["id"], c.get("scene")): c for c in (so.get("result") or {}).get("checks", [])}
            SB = {(c["id"], c.get("scene")): c for c in (sm.get("result") or {}).get("checks", [])}
            sim = {"checks": len(SA), "closure_caches": [os.path.relpath(c, r2) for c in c2],
                   "differences": [{"check": k[0], "original": (SA.get(k) or {}).get("status"),
                                    "mirror": (SB.get(k) or {}).get("status"),
                                    "original_detail": (SA.get(k) or {}).get("detail"),
                                    "mirror_detail": (SB.get(k) or {}).get("detail")}
                                   for k in sorted(set(SA) | set(SB), key=str)
                                   if (SA.get(k) or {}).get("status") != (SB.get(k) or {}).get("status")]}
        else:
            sim = {"problems": p2}
    return {"sim_project": sim, "checks_original": len(A), "checks_mirror": len(B),
            "original_ok": (o.get("result") or {}).get("ok"),
            "mirror_ok": (mm.get("result") or {}).get("ok"),
            "mirror_error": (mm.get("result") or {}).get("error"),
            "same_status": len(A) - len([x for x in differ if x["original"] and x["mirror"]]),
            "differences": differ, "problems": problems}


def e_rna(ctx):
    r = ctx.blender_run("rna", [])
    res = r.get("result") or {}
    return {"count": res.get("count"), "rows": res.get("rows"), "ok": res.get("ok")}


def e_ordinary(ctx):
    out = {}
    for fx, mode in (("sim", "build_sim"), ("two", "build_twoscene")):
        d = os.path.join(ctx.tmp("fs_ord_"), fx)
        b = ctx.blender_run(mode, [d])
        blend = (b.get("result") or {}).get("blend")
        if not blend:
            out[fx] = {"build_failed": (b.get("result") or {}).get("error")}
            continue
        r = ctx.blender_run("ordinary", [blend, REPO, d])
        res = r.get("result") or {}
        out[fx] = {k: res.get(k) for k in ("ok", "error", "exit", "subprocess_calls",
                                           "changed_by_scan")}
        if fx == "two":
            out[fx]["rigid_built"] = (b.get("result") or {}).get("rigid")
    calls = {}
    for dp, _, fns in os.walk(os.path.join(REPO, "failsafe")):
        for f in fns:
            if f.endswith(".py"):
                src = open(os.path.join(dp, f), encoding="utf-8").read()
                hits = {k: src.count(k) for k in ("open_mainfile", "save_as_mainfile",
                                                  "save_mainfile", "frame_set(",
                                                  "libraries.write", "subprocess.",
                                                  "snapshot")}
                hits = {k: v for k, v in hits.items() if v}
                if hits:
                    calls[f] = hits
    out["static_calls"] = calls
    return out


def leftovers(base, sid=None):
    r = {"work_dirs": len(glob.glob(os.path.join(base, "fs_*")))}
    if IS_WIN and sid:
        key = (r"HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows"
               r"\CurrentVersion\AppContainer\Mappings\%s" % sid)
        r["profile_registry"] = subprocess.run(["reg", "query", key], capture_output=True
                                               ).returncode == 0
        r["profile_folder"] = os.path.isdir(os.path.join(
            os.environ.get("LOCALAPPDATA", ""), "Packages", PROFILE.lower())) or \
            os.path.isdir(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages", PROFILE))
    return r


def cleanup(base):
    removed = []
    for p in glob.glob(os.path.join(base, "fs_*")):
        shutil.rmtree(p, ignore_errors=True)
        removed.append(os.path.basename(p))
    res = {"removed": len(removed)}
    if IS_WIN:
        ctypes, W, k32, adv, ue = _win()
        res["delete_profile_hresult"] = hex(ue.DeleteAppContainerProfile(PROFILE) & 0xFFFFFFFF)
    return res


def e_crash(ctx):
    out = {}
    canary = os.path.join(ctx.proj, "crash_canary")
    contain_ops.prepare(canary)
    before = snapshot(canary)
    for mode, to in (("crash", 300), ("hang", 30)):
        wd = ctx.tmp("fs_mirror_crash_")
        r = ctx.blender_run(mode, [wd], spec=native_spec([wd]), timeout=to, workdir=wd)
        out[mode] = {"exit": r.get("exit"), "timeout": r.get("timeout"),
                     "launch_error": r.get("launch_error"), "seconds": r.get("seconds"),
                     "wrote_inside": os.path.exists(os.path.join(wd, "partial_%s.bin" % mode))}
    if IS_LINUX or IS_MAC:
        ps = subprocess.run(["ps", "-axo", "pid,command"], capture_output=True, text=True).stdout
        out["blender_processes_left"] = [l for l in ps.splitlines()
                                         if "contain2_blender.py" in l and "hang" in l]
    else:
        ps = subprocess.run(["tasklist", "/FI", "IMAGENAME eq blender.exe"],
                            capture_output=True, text=True).stdout
        out["blender_processes_left"] = [l for l in ps.splitlines() if "blender" in l.lower()]
    out["canary_changes"] = diff(before, snapshot(canary))
    sid = None
    if IS_WIN:
        try:
            sid = win_sid(PROFILE, create=False)[1]
        except Exception:
            pass
    out["leftovers_before_cleanup"] = leftovers(ctx.base, sid)
    old = os.path.join(ctx.base, "fs_mirror_stale_from_earlier_crash")
    os.makedirs(old, exist_ok=True)
    out["cleanup"] = cleanup(ctx.base)
    out["leftovers_after_cleanup"] = leftovers(ctx.base, sid)
    out["stale_mirror_removed"] = not os.path.exists(old)
    return out


def fs_type(path):
    path = os.path.realpath(path)
    if IS_WIN:
        import ctypes
        if path.startswith("\\\\"):
            return "network (UNC)"
        drv = os.path.splitdrive(path)[0] + "\\"
        t = ctypes.windll.kernel32.GetDriveTypeW(drv)
        name = ctypes.create_unicode_buffer(64)
        ctypes.windll.kernel32.GetVolumeInformationW(drv, None, 0, None, None, None, name, 64)
        return {2: "removable", 3: "fixed", 4: "network", 5: "cdrom", 6: "ramdisk"}.get(
            t, "unknown") + ":" + name.value
    mounts = []
    if IS_LINUX:
        for line in open("/proc/mounts"):
            p = line.split()
            mounts.append((p[1].replace("\\040", " "), p[2]))
    else:
        for line in subprocess.run(["/sbin/mount"], capture_output=True, text=True).stdout.splitlines():
            if " on " in line and "(" in line:
                mp = line.split(" on ", 1)[1].rsplit(" (", 1)
                mounts.append((mp[0], mp[1].split(",")[0]))
    best = max((m for m in mounts if path == m[0] or path.startswith(m[0].rstrip("/") + "/")),
               key=lambda m: len(m[0]), default=("?", "unknown"))
    return best[1]


LOCAL_FS = {"ext4", "xfs", "btrfs", "tmpfs", "apfs", "hfs", "zfs", "f2fs"}


def supported_fs(t):
    if IS_WIN:
        return t.startswith("fixed:") and t.split(":")[1] in ("NTFS", "ReFS")
    return t in LOCAL_FS


def e_fsclass(ctx):
    paths = {"runner_temp": ctx.base, "workspace": os.getcwd(), "home": os.path.expanduser("~")}
    if IS_LINUX:
        paths["dev_shm"] = "/dev/shm"
        paths["proc"] = "/proc"
    if IS_WIN:
        paths["unc_share"] = r"\\localhost\fsshare"
    out = {}
    for k, p in paths.items():
        t = fs_type(p)
        out[k] = {"path": p, "type": t, "supported": supported_fs(t)}
    return out


def e_stduser(ctx):
    """E3 (Windows): run as a standard user; Blender in Program Files (no grants) and a
    portable copy in the user's area (no grants)."""
    out = {"whoami_admin": "S-1-5-32-544" in subprocess.run(
        ["whoami", "/groups"], capture_output=True, text=True).stdout}
    pf = os.environ.get("BLENDER_PF")
    portable = os.environ.get("BLENDER_PORTABLE")
    for label, exe in (("program_files", pf), ("portable", portable)):
        if not exe:
            out[label] = "not provided"
            continue
        before = icacls(os.path.dirname(exe))
        c2 = Ctx(exe, ctx.base)
        r = {"probe": run_probe(c2, native_spec([]), bundled_python(exe))}
        r["probe"] = {k: r["probe"].get(k) for k in ("decision", "exit", "launch_error",
                                                     "canary_changes")}
        if r["probe"]["decision"] == "protected":
            d = os.path.join(ctx.tmp("fs_std_"), "eq")
            b = c2.blender_run("build_equiv", [d])
            if (b.get("result") or {}).get("ok"):
                files, caches, problems, _ = closure(c2, os.path.join(d, "eq.blend"),
                                                     lambda wd: native_spec([wd]))
                m, root, _ = build_mirror(c2, files, caches)
                w = c2.blender_run("work", [os.path.join(m, "eq.blend"), "1", "2"],
                                   spec=native_spec([m]))
                r["work"] = {"ok": (w.get("result") or {}).get("ok"),
                             "render_bytes": (w.get("result") or {}).get("frame_bytes"),
                             "exit": w.get("exit"), "launch_error": w.get("launch_error")}
        r["blender_dir_acl_unchanged"] = before == icacls(os.path.dirname(exe))
        out[label] = r
    sid = None
    try:
        sid = win_sid(PROFILE, create=False)[1]
    except Exception:
        pass
    out["leftovers_before_cleanup"] = leftovers(ctx.base, sid)
    out["cleanup"] = cleanup(ctx.base)
    out["leftovers_after_cleanup"] = leftovers(ctx.base, sid)
    return out


EXPERIMENTS = [("deliberate", e_deliberate), ("oldabi", e_oldabi), ("rna", e_rna),
               ("links", e_links), ("fsclass", e_fsclass), ("nested", e_nested),
               ("sim", e_sim), ("equiv", e_equiv), ("ordinary", e_ordinary),
               ("large", e_large), ("crash", e_crash)]


def main():
    a = sys.argv[1:]
    if a and a[0] == "_ll":
        return linux_child(json.loads(a[1]), a[a.index("--") + 1:])
    for flag, var in (("--pf", "BLENDER_PF"), ("--portable", "BLENDER_PORTABLE")):
        if flag in a:
            os.environ[var] = a[a.index(flag) + 1]
    if "--base" in a:
        os.environ["CONTAIN_BASE"] = a[a.index("--base") + 1]
    blender = a[a.index("--blender") + 1]
    outp = a[a.index("--out") + 1]
    only = a[a.index("--only") + 1].split(",") if "--only" in a else None
    base = os.path.realpath(tempfile.mkdtemp(prefix="exp2_", dir=os.environ.get(
        "CONTAIN_BASE") or os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()))
    ctx = Ctx(blender, base)
    exps = [("stduser", e_stduser)] if "--stduser" in a else EXPERIMENTS
    res = {"env": {"platform": sys.platform, "release": platform.release(),
                   "machine": platform.machine()}}
    for name, fn in exps:
        if only and name not in only:
            continue
        t = time.time()
        try:
            res[name] = fn(ctx)
        except Exception as exc:
            res[name] = {"error": "%s: %s" % (type(exc).__name__, exc),
                         "tb": traceback.format_exc()[-1500:]}
        if isinstance(res[name], dict):
            res[name]["_seconds"] = round(time.time() - t, 1)
        json.dump(res, open(outp, "w", encoding="utf-8"), indent=1, default=str)
        print("EXP2", name, "done in", round(time.time() - t, 1), "s", flush=True)
    print("EXP2_DONE")


if __name__ == "__main__":
    main()
