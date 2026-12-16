# AUDIT-01 containment experiment driver (TEMP, experiment branch only).
# Runs with the runner's system Python (NOT inside Blender):
#
#   python contain_driver.py --blender <path> --out results.json
#
# For each containment mechanism available on this OS (plus "none" as the control),
# it lays out canary folders in a stand-in project folder and a mirror folder in the
# runner temp, starts Blender inside the mechanism with contain_probe.py, then
# compares the canaries before and after (contents, size, mtime, mode, listing).
#
# Mechanisms:  linux: landlock, landlock+seccomp   macOS: sandbox-exec
#              windows: appcontainer, lowil         all: none (control)
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contain_ops  # noqa: E402

TIMEOUT = 900


# ---------------------------------------------------------------- integrity
def snapshot(root):
    snap = {}
    for dp, dns, fns in os.walk(root):
        for d in dns:
            p = os.path.join(dp, d)
            snap[os.path.relpath(p, root) + "/"] = {"mode": os.lstat(p).st_mode}
        for f in fns:
            p = os.path.join(dp, f)
            st = os.lstat(p)
            e = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "mode": st.st_mode}
            try:
                e["sha"] = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
            except OSError as exc:
                e["sha"] = "unreadable: %s" % exc
            if hasattr(os, "listxattr"):
                try:
                    e["xattr"] = sorted(os.listxattr(p))
                except OSError:
                    pass
            if os.name == "nt":
                e["ads"] = os.path.exists(p + ":stream")
                e["attrs"] = getattr(st, "st_file_attributes", None)
            snap[os.path.relpath(p, root)] = e
    return snap


def diff(a, b):
    out = []
    for k in sorted(set(a) | set(b)):
        if k not in a:
            out.append("added " + k)
        elif k not in b:
            out.append("removed " + k)
        elif a[k] != b[k]:
            ch = [f for f in a[k] if a[k].get(f) != b[k].get(f)]
            out.append("changed %s (%s)" % (k, ",".join(ch)))
    return out


# ---------------------------------------------------------------- Linux
LL = {"EXECUTE": 1 << 0, "WRITE_FILE": 1 << 1, "READ_FILE": 1 << 2, "READ_DIR": 1 << 3,
      "REMOVE_DIR": 1 << 4, "REMOVE_FILE": 1 << 5, "MAKE_CHAR": 1 << 6,
      "MAKE_DIR": 1 << 7, "MAKE_REG": 1 << 8, "MAKE_SOCK": 1 << 9, "MAKE_FIFO": 1 << 10,
      "MAKE_BLOCK": 1 << 11, "MAKE_SYM": 1 << 12, "REFER": 1 << 13, "TRUNCATE": 1 << 14,
      "IOCTL_DEV": 1 << 15}
SECCOMP_DENY_X86_64 = {"chmod": 90, "fchmod": 91, "chown": 92, "fchown": 93,
                       "lchown": 94, "utime": 132, "setxattr": 188, "lsetxattr": 189,
                       "fsetxattr": 190, "removexattr": 197, "lremovexattr": 198,
                       "fremovexattr": 199, "utimes": 235, "fchownat": 260,
                       "futimesat": 261, "fchmodat": 268, "utimensat": 280,
                       "fchmodat2": 452}


def _libc():
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return ctypes, libc


def landlock_abi():
    try:
        ctypes, libc = _libc()
        v = libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
        return v if v >= 0 else -ctypes.get_errno()
    except Exception as exc:
        return "error: %s" % exc


def apply_landlock(mirror):
    ctypes, libc = _libc()

    def chk(r, what):
        if r < 0:
            e = ctypes.get_errno()
            raise OSError(e, "%s: %s" % (what, os.strerror(e)))
        return r

    abi = chk(libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1)), "abi")
    handled = sum(v for k, v in LL.items() if v < (1 << 13))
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

    attr = Attr(handled)
    rs = chk(libc.syscall(444, ctypes.byref(attr), ctypes.c_size_t(8),
                          ctypes.c_uint32(0)), "create_ruleset")
    read = LL["EXECUTE"] | LL["READ_FILE"] | LL["READ_DIR"]
    dev = read | LL["WRITE_FILE"] | (handled & (LL["TRUNCATE"] | LL["IOCTL_DEV"]))
    rules = [("/", read), ("/dev", dev), (mirror, handled)]
    if os.path.isdir("/dev/shm"):
        rules.append(("/dev/shm", handled))
    for path, acc in rules:
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        b = Beneath(acc & handled, fd)
        chk(libc.syscall(445, ctypes.c_int(rs), ctypes.c_int(1), ctypes.byref(b),
                         ctypes.c_uint32(0)), "add_rule " + path)
        os.close(fd)
    chk(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
    chk(libc.syscall(446, ctypes.c_int(rs), ctypes.c_uint32(0)), "restrict_self")
    return abi


def apply_seccomp():
    ctypes, libc = _libc()
    if platform.machine() != "x86_64":
        raise OSError("seccomp filter only written for x86_64")

    class F(ctypes.Structure):
        _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8),
                    ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(F))]

    nrs = list(SECCOMP_DENY_X86_64.values())
    n = len(nrs)
    ALLOW, ERRNO_EPERM = 0x7FFF0000, 0x00050000 | 1
    ins = [F(0x20, 0, 0, 4),                    # ld arch
           F(0x15, 1, 0, 0xC000003E),           # x86_64 -> continue
           F(0x06, 0, 0, ERRNO_EPERM),          # other arch: deny (fail closed)
           F(0x20, 0, 0, 0),                    # ld nr
           F(0x35, n + 1, 0, 0x40000000)]       # x32 ABI -> deny
    for i, nr in enumerate(nrs):
        ins.append(F(0x15, n - i, 0, nr))
    ins += [F(0x06, 0, 0, ALLOW), F(0x06, 0, 0, ERRNO_EPERM)]
    arr = (F * len(ins))(*ins)
    prog = Prog(len(ins), arr)
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "no_new_privs")
    if libc.prctl(22, 2, ctypes.byref(prog), 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, "seccomp: " + os.strerror(e))


def linux_exec(argv):
    # _ll <mode> <mirror> -- <blender args...>   (runs in the launcher process)
    mode, mirror = argv[0], argv[1]
    cmd = argv[argv.index("--") + 1:]
    apply_landlock(mirror)
    if mode == "landlock+seccomp":
        apply_seccomp()
    os.execv(cmd[0], cmd)


# ---------------------------------------------------------------- macOS
def sb_profile(mirror):
    q = lambda p: '"%s"' % p.replace("\\", "\\\\").replace('"', '\\"')
    return ("(version 1)\n(allow default)\n(deny file-write*)\n"
            "(allow file-write* (subpath %s) (literal \"/dev/null\") "
            "(literal \"/dev/zero\") (literal \"/dev/dtracehelper\") "
            "(regex #\"^/dev/tty\") (regex #\"^/dev/fd/\"))\n" % q(mirror))


# ---------------------------------------------------------------- Windows
def win_launch(mode, cmd, log_path, env, mirror, blender_dir):
    import ctypes
    from ctypes import wintypes as W
    import msvcrt
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    info = {}
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k32.TerminateProcess.argtypes = [W.HANDLE, ctypes.c_uint]
    k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    k32.CloseHandle.argtypes = [W.HANDLE]

    class SI(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
                    ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
                    ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
                    ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD),
                    ("dwFillAttribute", W.DWORD), ("dwFlags", W.DWORD),
                    ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", W.HANDLE),
                    ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]

    class SIEX(ctypes.Structure):
        _fields_ = [("StartupInfo", SI), ("lpAttributeList", ctypes.c_void_p)]

    class PI(ctypes.Structure):
        _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                    ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

    def err(what):
        raise OSError(ctypes.get_last_error(), "%s failed (%d)" % (
            what, ctypes.get_last_error()))

    def icacls(*a):
        p = subprocess.run(["icacls"] + list(a), capture_output=True, timeout=300)
        return p.returncode, (p.stdout + p.stderr).decode("mbcs", "replace").strip()[-200:]

    logf = open(log_path, "wb")
    h = msvcrt.get_osfhandle(logf.fileno())
    os.set_handle_inheritable(h, True)
    siex = SIEX()
    siex.StartupInfo.cb = ctypes.sizeof(SIEX)
    siex.StartupInfo.dwFlags = 0x100  # STARTF_USESTDHANDLES
    siex.StartupInfo.hStdOutput = siex.StartupInfo.hStdError = h
    flags = 0x08000000 | 0x00080000 | 0x00000400  # NO_WINDOW|EXTENDED|UNICODE_ENV
    attr_buf = None
    keep = []
    if mode == "appcontainer":
        ue = ctypes.WinDLL("userenv", use_last_error=True)
        psid = ctypes.c_void_p()
        name = "FailsafeContainExp"
        hr = ue.CreateAppContainerProfile(name, name, name, None, 0, ctypes.byref(psid))
        info["create_profile_hresult"] = hex(hr & 0xFFFFFFFF)
        if hr != 0:
            hr2 = ue.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
            info["derive_hresult"] = hex(hr2 & 0xFFFFFFFF)
            if hr2 != 0:
                raise OSError("AppContainer SID unavailable")
        ssid = W.LPWSTR()
        if not adv.ConvertSidToStringSidW(psid, ctypes.byref(ssid)):
            err("ConvertSidToStringSidW")
        sid = ssid.value
        info["sid"] = sid
        info["icacls_mirror"] = icacls(mirror, "/grant", "*%s:(OI)(CI)F" % sid)
        info["icacls_blender"] = icacls(blender_dir, "/grant", "*%s:(OI)(CI)RX" % sid)

        class SC(ctypes.Structure):
            _fields_ = [("AppContainerSid", ctypes.c_void_p),
                        ("Capabilities", ctypes.c_void_p),
                        ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]
        sc = SC(psid, None, 0, 0)
        keep.append(sc)
        size = ctypes.c_size_t()
        k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attr_buf = ctypes.create_string_buffer(size.value)
        if not k32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(size)):
            err("InitializeProcThreadAttributeList")
        k32.UpdateProcThreadAttribute.argtypes = [
            ctypes.c_void_p, W.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
            ctypes.c_void_p, ctypes.c_void_p]
        if not k32.UpdateProcThreadAttribute(attr_buf, 0, 0x00020009, ctypes.byref(sc),
                                             ctypes.sizeof(sc), None, None):
            err("UpdateProcThreadAttribute")
        siex.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)
    token = None
    if mode == "lowil":
        info["icacls_mirror"] = icacls(mirror, "/setintegritylevel", "(OI)(CI)low")
        ht = W.HANDLE()
        if not adv.OpenProcessToken(W.HANDLE(k32.GetCurrentProcess()), 0x0002 | 0x0080 | 0x0008 | 0x0001,
                                    ctypes.byref(ht)):
            err("OpenProcessToken")
        token = W.HANDLE()
        if not adv.DuplicateTokenEx(ht, 0x02000000, None, 2, 1, ctypes.byref(token)):
            err("DuplicateTokenEx")
        psid = ctypes.c_void_p()
        if not adv.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(psid)):
            err("ConvertStringSidToSidW")

        class TML(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", W.DWORD)]
        tml = TML(psid, 0x20)
        if not adv.SetTokenInformation(token, 25, ctypes.byref(tml),
                                       ctypes.sizeof(tml) + adv.GetLengthSid(psid)):
            err("SetTokenInformation")
    envblock = "".join("%s=%s\0" % kv for kv in sorted(env.items())) + "\0"
    env_buf = ctypes.create_unicode_buffer(envblock, len(envblock))
    cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
    pi = PI()
    if token is not None:
        ok = adv.CreateProcessAsUserW(token, None, cmdline, None, None, True, flags,
                                      env_buf, None, ctypes.byref(siex), ctypes.byref(pi))
        what = "CreateProcessAsUserW"
    else:
        ok = k32.CreateProcessW(None, cmdline, None, None, True, flags, env_buf, None,
                                ctypes.byref(siex), ctypes.byref(pi))
        what = "CreateProcessW"
    if not ok:
        logf.close()
        err(what)
    r = k32.WaitForSingleObject(pi.hProcess, TIMEOUT * 1000)
    if r != 0:
        k32.TerminateProcess(pi.hProcess, 99)
        info["timeout"] = True
    code = W.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.CloseHandle(pi.hProcess)
    k32.CloseHandle(pi.hThread)
    logf.close()
    info["exit_code"] = code.value
    return info


# ---------------------------------------------------------------- one run
def run_mechanism(mech, blender, project, base_tmp):
    mirror = os.path.realpath(tempfile.mkdtemp(prefix="fs_mirror_", dir=base_tmp))
    proj = os.path.join(project, mech.replace("+", "_"))
    cc, cg = os.path.join(proj, "canary_child"), os.path.join(proj, "canary_grand")
    pc, pg = os.path.join(mirror, "pos_child"), os.path.join(mirror, "pos_grand")
    for d in (cc, cg, pc, pg):
        contain_ops.prepare(d)
    code = os.path.join(mirror, "code")
    os.makedirs(code)
    for f in ("contain_probe.py", "contain_ops.py"):
        shutil.copy(os.path.join(HERE, f), code)
    tmpd = os.path.join(mirror, "tmp")
    os.makedirs(tmpd)
    out = os.path.join(mirror, "probe_result.json")
    cfg = os.path.join(mirror, "cfg.json")
    json.dump({"mirror": mirror, "out": out, "canary_child": cc, "canary_grand": cg,
               "pos_child": pc, "pos_grand": pg}, open(cfg, "w", encoding="utf-8"))
    before = snapshot(proj)
    env = dict(os.environ, TMPDIR=tmpd, TEMP=tmpd, TMP=tmpd)
    bcmd = [blender, "-b", "--factory-startup", "-Y", "-P",
            os.path.join(code, "contain_probe.py"), "--", cfg]
    log = os.path.join(mirror, "blender.log")
    rec = {"mechanism": mech}
    t = time.time()
    try:
        if mech == "none":
            with open(log, "wb") as lf:
                rec["exit_code"] = subprocess.run(bcmd, env=env, stdout=lf,
                                                  stderr=subprocess.STDOUT,
                                                  timeout=TIMEOUT).returncode
        elif mech.startswith("landlock"):
            with open(log, "wb") as lf:
                rec["exit_code"] = subprocess.run(
                    [sys.executable, os.path.abspath(__file__), "_ll", mech, mirror,
                     "--"] + bcmd, env=env, stdout=lf, stderr=subprocess.STDOUT,
                    timeout=TIMEOUT).returncode
        elif mech == "sandbox-exec":
            with open(log, "wb") as lf:
                rec["exit_code"] = subprocess.run(
                    ["/usr/bin/sandbox-exec", "-p", sb_profile(mirror)] + bcmd, env=env,
                    stdout=lf, stderr=subprocess.STDOUT, timeout=TIMEOUT).returncode
        elif mech in ("appcontainer", "lowil"):
            rec["win"] = win_launch(mech, bcmd, log, env, mirror,
                                    os.path.dirname(blender))
            rec["exit_code"] = rec["win"].get("exit_code")
    except Exception as exc:
        rec["launch_error"] = "%s: %s" % (type(exc).__name__, exc)
    rec["wall_seconds"] = round(time.time() - t, 2)
    rec["canary_diff"] = diff(before, snapshot(proj))
    try:
        rec["probe"] = json.load(open(out, encoding="utf-8"))
    except Exception as exc:
        rec["probe"] = None
        rec["probe_error"] = str(exc)
    try:
        rec["log_tail"] = open(log, "rb").read().decode("utf-8", "replace")[-1500:]
    except OSError:
        pass
    return rec


def summarize(rec):
    p = rec.get("probe") or {}
    st = p.get("stages", {})

    def ops(name):
        s = st.get(name, {})
        v = s.get("value")
        if isinstance(v, dict) and "ops" in v:
            v = v["ops"]
        return v if isinstance(v, dict) else {}
    cd = ops("child_canary")
    gd = ops("grandchild_canary")
    cp = ops("child_positive")
    gp = ops("grandchild_positive")
    leaks = sorted({"child:" + k for k, v in cd.items() if v == "allowed"} |
                   {"grand:" + k for k, v in gd.items() if v == "allowed"})
    pos_fail = sorted({"child:" + k for k, v in cp.items() if v.startswith("denied")} |
                      {"grand:" + k for k, v in gp.items() if v.startswith("denied")})
    func = {k: st.get(k, {}).get("ok") for k in
            ("tempfile_write", "evaluate", "save_copy", "preread", "render")}
    return {"mechanism": rec["mechanism"], "exit": rec.get("exit_code"),
            "launch_error": rec.get("launch_error"), "wall": rec.get("wall_seconds"),
            "canary_changes": len(rec["canary_diff"]), "allowed_outside": leaks,
            "denied_inside": pos_fail, "blender_works": func,
            "probe_ran": bool(p),
            "grand_ran": {k: "ops" in (st.get(k, {}).get("value") or {})
                          for k in ("grandchild_canary", "grandchild_positive")}}


def main():
    a = sys.argv[1:]
    if a and a[0] == "_ll":
        return linux_exec(a[1:])
    blender = a[a.index("--blender") + 1]
    outp = a[a.index("--out") + 1]
    base = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()
    project = os.path.realpath(os.path.join(os.getcwd(), "exp_project"))
    base_tmp = os.path.realpath(tempfile.mkdtemp(prefix="fs_exp_", dir=base))
    mechs = ["none"]
    if sys.platform.startswith("linux"):
        mechs += ["landlock", "landlock+seccomp"]
    elif sys.platform == "darwin":
        mechs += ["sandbox-exec"]
    elif os.name == "nt":
        mechs += ["appcontainer", "lowil"]
    env_info = {"platform": sys.platform, "release": platform.release(),
                "version": platform.version(), "machine": platform.machine(),
                "python": sys.version.split()[0]}
    if sys.platform.startswith("linux"):
        env_info["landlock_abi"] = landlock_abi()
        try:
            env_info["lsm"] = open("/sys/kernel/security/lsm").read().strip()
        except OSError as exc:
            env_info["lsm"] = str(exc)
    if sys.platform == "darwin":
        env_info["sw_vers"] = subprocess.run(["sw_vers"], capture_output=True,
                                             text=True).stdout.strip()
    if os.name == "nt":
        env_info["whoami_groups_admin"] = "S-1-5-32-544" in subprocess.run(
            ["whoami", "/groups"], capture_output=True, text=True).stdout
    results = {"env": env_info, "runs": []}
    for m in mechs:
        rec = run_mechanism(m, blender, project, base_tmp)
        results["runs"].append(rec)
        json.dump(results, open(outp, "w", encoding="utf-8"), indent=1)
    results["summary"] = [summarize(r) for r in results["runs"]]
    json.dump(results, open(outp, "w", encoding="utf-8"), indent=1)
    print("CONTAIN_ENV", json.dumps(env_info))
    for s in results["summary"]:
        print("CONTAIN_SUMMARY", json.dumps(s))
    print("CONTAIN_DONE")


if __name__ == "__main__":
    main()
