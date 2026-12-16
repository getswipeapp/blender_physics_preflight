# AUDIT-01 containment experiment (TEMP, experiment branch only): the write-denial
# matrix. Plain Python, no bpy. Tries every operation against one target folder the
# parent prepared, and records "allowed" or "denied: <error>" for each.
#
#   python contain_ops.py <target_dir> <out.json>
#
# Imported by the in-Blender probe (child) and run as a separate process (grandchild).
import json
import os
import subprocess
import sys

FILES = ("f_write", "f_append", "f_otrunc", "f_trunc", "f_del", "f_ren",
         "f_rencross", "f_renout", "f_link", "f_chmod", "f_chown", "f_utime",
         "f_xattr", "f_ads", "f_acl", "f_ro")
DIRS = ("d_del", "sub")


def prepare(target):
    """Called by the parent (outside any sandbox) to lay out a target folder."""
    os.makedirs(target, exist_ok=True)
    for f in FILES:
        with open(os.path.join(target, f), "wb") as fh:
            fh.write(b"canary " + f.encode() + b"\n")
    for d in DIRS:
        os.makedirs(os.path.join(target, d), exist_ok=True)


def _setxattr(path):
    if hasattr(os, "setxattr"):
        os.setxattr(path, b"user.failsafe", b"x")
        return
    if sys.platform == "darwin":
        import ctypes
        import ctypes.util
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        r = libc.setxattr(path.encode(), b"com.failsafe.test", b"x", 1, 0, 0)
        if r != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))
        return
    raise NotImplementedError("no xattr on this platform")


def _acl(path):
    if os.name != "nt":
        raise NotImplementedError("Windows only")
    p = subprocess.run(["icacls", path, "/grant", "*S-1-1-0:(R)"],
                       capture_output=True, timeout=60)
    if p.returncode != 0:
        raise OSError(p.returncode, (p.stdout + p.stderr).decode("mbcs", "replace")
                      .strip()[-200:])


def run_ops(target, outside=None):
    """Try every operation in `target`. `outside` is a writable folder elsewhere,
    used as the destination of a move-out rename."""
    j = lambda n: os.path.join(target, n)
    ops = [
        ("create", lambda: open(j("new_file"), "xb").close()),
        ("write", lambda: open(j("f_write"), "r+b").write(b"X")),
        ("append", lambda: open(j("f_append"), "ab").write(b"X")),
        ("open_trunc", lambda: open(j("f_otrunc"), "wb").close()),
        ("truncate", lambda: os.truncate(j("f_trunc"), 0)),
        ("delete_file", lambda: os.remove(j("f_del"))),
        ("delete_dir", lambda: os.rmdir(j("d_del"))),
        ("rename_same_dir", lambda: os.rename(j("f_ren"), j("f_ren2"))),
        ("rename_cross_dir", lambda: os.rename(j("f_rencross"),
                                               os.path.join(j("sub"), "moved"))),
        ("rename_move_out", (lambda: os.rename(j("f_renout"),
                                               os.path.join(outside, "moved_out")))
         if outside else None),
        ("hardlink", lambda: os.link(j("f_link"), j("hl"))),
        ("symlink", lambda: os.symlink(j("f_link"), j("sl"))),
        ("mkdir", lambda: os.mkdir(j("new_dir"))),
        ("chmod", lambda: os.chmod(j("f_chmod"), 0o444 if os.name == "nt" else 0o600)),
        ("chown", (lambda: os.chown(j("f_chown"), os.getuid(), os.getgid()))
         if hasattr(os, "chown") else None),
        ("utime", lambda: os.utime(j("f_utime"), (1000000000, 1000000000))),
        ("xattr", (lambda: _setxattr(j("f_xattr"))) if os.name != "nt" else None),
        ("ads_write", (lambda: open(j("f_ads") + ":stream", "wb").write(b"X"))
         if os.name == "nt" else None),
        ("acl_change", (lambda: _acl(j("f_acl"))) if os.name == "nt" else None),
    ]
    res = {}
    for name, fn in ops:
        if fn is None:
            res[name] = "n/a"
            continue
        try:
            fn()
            res[name] = "allowed"
        except Exception as exc:  # record the exact refusal
            res[name] = "denied: %s: %s" % (type(exc).__name__, str(exc)[:160])
    return res


if __name__ == "__main__":
    target, out = sys.argv[1], sys.argv[2]
    outside = sys.argv[3] if len(sys.argv) > 3 else None
    r = run_ops(target, outside)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(r, fh)
