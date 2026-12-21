# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01: protected evaluation. Blender never holds a project original, and the
operating system stops every Blender that Failsafe starts from writing anywhere
but its own throwaway folder.

Why: opening a .blend deletes the frames of an unbaked disk cache after the current
one, and linking a library writes into the library's cache (AUDIT-01 F1, F2, F6,
F7). The file-integrity tests only DETECT such writes; this module PREVENTS them.

Two layers, both required (research/AUDIT01_ISOLATION_INVESTIGATION.md):

1. **Containment, enforced by the OS** (never by Failsafe's own care):

   ========  ===================================================================
   Linux     Landlock ABI >= 3 (kernel 6.2+) + a seccomp filter that refuses the
             metadata calls Landlock doesn't cover (chmod, chown, utime, xattr).
             x86-64 only (the filter is written for it); anything else refuses.
   macOS     ``sandbox-exec`` with a profile that denies every file write except
             the throwaway folder and a few devices.
   Windows   An AppContainer (a per-run profile, deleted afterwards) that may
             write only to the throwaway folder (granted on that folder alone,
             which is deleted with it), inside a Job object that kills the whole
             process tree.
   ========  ===================================================================

   Before the first protected run in a process, a **runtime probe** proves it on
   THIS machine: Blender's own Python, inside the containment, tries every kind of
   write (create, write, append, truncate, delete, rename, link, mkdir, chmod,
   chown, utime, xattr, Windows streams and ACLs) on a canary folder outside the
   throwaway folder, directly and from a grandchild, and must be refused every
   time; a write inside the throwaway folder must succeed (a positive control).
   Anything else, or any setup error, REFUSES: there is no unprotected fallback.

2. **A mirror**: the project's library closure (the .blend files it links,
   recursively) and its caches are copied by plain Python (no Blender) into the
   throwaway folder, at the same relative positions, with every link dereferenced.
   Each file is copied from an open descriptor and checked (size, mtime, identity,
   SHA-256) before and after; a file that changes while copied is refused. Blender
   opens only the mirror. After the scan the originals are checked again; any
   change makes the result "not scanned".

Everything that can't be guaranteed refuses, with a reason, before any Blender
opens anything (see ``Refused``). This module is standard-library only and is also
run as a script (the Linux launcher and the probe), so it never imports the rest
of the package.
"""
import errno
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"

# Blender versions whose behaviour inside the containment was measured in CI
# (AUDIT-01 rounds 1 and 2, and the suite on this candidate). Anything else refuses.
# EXACT builds measured in CI (every OS). A patch release that wasn't measured is
# refused like any other unmeasured version (AUDIT-01 review: fail closed).
SUPPORTED_BLENDER = frozenset({(4, 2, 9), (4, 5, 9), (5, 0, 1), (5, 2, 3)})
LANDLOCK_MIN_ABI = 3          # ABI 1 and 2 let truncate through (measured)
PROBE_TIMEOUT = 30            # seconds; a probe that can't start fails long before
MAX_CLOSURE_FILES = 512       # .blend files in one library closure
MAX_CLOSURE_BYTES = 64 * 1024 ** 3
MAX_LINK_DEPTH = 32
EXIT_UNSUPPORTED = 77
ENV_CONTAINED = "FAILSAFE_CONTAINED"   # set for every contained child: a canary path
WORK_PREFIX = "failsafe_protect_"
OWNER_FILE = ".failsafe_owner"
# Inside a throwaway folder: the sub-folders Failsafe made in it, one
# "<relative path> <dev> <ino>" per line, so cleanup (and a later sweep by
# another process) never empties or removes a folder that was put at one of
# those names instead (AUDIT-01 round 10).
DIRS_FILE = ".failsafe_dirs"

# File systems measured in CI with this containment (R5: only measured kinds are
# supported; network, cloud-sync, FUSE and anything unknown refuse).
SUPPORTED_FS = {
    "linux": frozenset({"ext4", "tmpfs"}),
    "darwin": frozenset({"apfs"}),
    "win32": frozenset({"fixed:NTFS"}),
}

# Reasons shown to the user (the file is reported "not scanned", exit 2).
R_PLATFORM = "this operating system or processor has no measured protection (%s)"
R_VERSION = "Blender %s hasn't been measured with Failsafe's protection"
R_SETUP = "the protection could not be set up (%s)"
R_PROBE = "the protection check failed on this computer (%s)"
R_FS = "%s is on a file system Failsafe's protection hasn't been verified on (%s)"
R_ABS_LIB = "it links a library by an absolute path (%s)"
R_MISSING_LIB = "a linked library is missing or unreadable (%s)"
R_ABS_CACHE = "a cache is set to an absolute path (%s)"
R_TOO_MANY = "its library chain has more than %d files"
R_TOO_BIG = "the project to copy is larger than %d GB"
R_CHANGED = "the project changed while it was being copied or scanned (%s)"
R_LINK = "a link in the project can't be followed safely (%s)"
R_INSPECT = "Failsafe couldn't read the file's libraries and caches (%s)"
R_PATHPROPS = ("this Blender has file-path settings Failsafe hasn't classified (%s)")
R_DRIVES = "the project spans more than one drive"
R_OVERLAP = "the project overlaps Failsafe's own throwaway folder (%s)"
R_EXPORT = "the output file can't be written there safely (%s)"
R_WORKDIR = "Failsafe's throwaway folder couldn't be set up (%s)"


class Refused(Exception):
    """Protection can't be guaranteed; nothing was opened. ``reason`` is a sentence
    fragment for the user ("not scanned: <reason>")."""

    def __init__(self, reason):
        Exception.__init__(self, reason)
        self.reason = reason


def _short(exc):
    s = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return (type(exc).__name__ + (": " + s if s else ""))[:200]


# ======================================================================= support
def platform_key():
    return "win32" if IS_WIN else ("darwin" if IS_MAC else
                                   ("linux" if IS_LINUX else sys.platform))


def version_text(version):
    return ".".join(str(x) for x in tuple(version)[:3])


def check_version(version):
    """Refuses unless ``version`` is exactly a measured build (major, minor,
    patch). A version given without its patch number is refused too."""
    v = tuple(version)[:3]
    if len(v) != 3 or v not in SUPPORTED_BLENDER:
        raise Refused(R_VERSION % version_text(version))


def mechanism():
    """Name of the containment this machine would use, or raises Refused."""
    if IS_LINUX:
        if platform.machine() not in ("x86_64", "AMD64"):
            raise Refused(R_PLATFORM % ("Linux on %s" % platform.machine()))
        abi = landlock_abi()
        if not isinstance(abi, int) or abi < LANDLOCK_MIN_ABI:
            raise Refused(R_PLATFORM % ("Linux kernel without Landlock ABI %d (found %s)"
                                        % (LANDLOCK_MIN_ABI, abi)))
        return "landlock+seccomp"
    if IS_MAC:
        if not os.path.isfile(SANDBOX_EXEC):
            raise Refused(R_PLATFORM % "macOS without sandbox-exec")
        return "sandbox-exec"
    if IS_WIN:
        return "appcontainer"
    raise Refused(R_PLATFORM % sys.platform)


# ===================================================================== work dirs
def _pid_alive(pid):
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        try:
            ok = k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
            return bool(ok) and code.value == 259    # STILL_ACTIVE
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def work_base():
    return os.path.realpath(tempfile.gettempdir())


OWNER_MAGIC = "failsafe-protect-owner 2"


# Throwaway folders made by this process: path -> (dev, ino) at creation. Cleanup
# removes a folder only while it is still that folder (AUDIT-01 round 8).
_CREATED = {}
# POSIX: path -> a descriptor held on that folder from creation until it is
# removed. While it is held the folder's inode can't be freed and handed to
# another folder, and everything Failsafe itself writes at creation goes through
# it (AUDIT-01 round 10: an inode reused by a replacement passed the identity
# check; a link put at the new folder's name redirected the record).
_HELD = {}
_RECORDS = {}           # path -> the exact ownership record written


class _Masked:
    """Ordinary interruptions (Ctrl+C, termination, hang-up) are held back while
    a throwaway folder is made and registered, so none can arrive between the
    folder existing and Failsafe knowing its identity (AUDIT-01 round 10: an
    interrupt there left an unrecorded folder). Delivered right after."""

    def __enter__(self):
        import signal
        self.old = None
        if not IS_WIN and hasattr(signal, "pthread_sigmask") and \
                threading.current_thread() is threading.main_thread():
            sigs = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
            self.old = signal.pthread_sigmask(signal.SIG_BLOCK, sigs)
        return self

    def __exit__(self, *exc):
        if self.old is None:
            return False
        import signal
        # An interruption that arrived meanwhile is taken off the queue and
        # acted on HERE, before control leaves this block: left to Python's own
        # signal check it could surface only after the caller had returned the
        # folder, which would then be left behind (seen on CI).
        sigs = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
        taken = []
        try:
            for s in sorted(signal.sigpending() & sigs):
                signal.sigwait([s])          # pending, so this returns at once
                taken.append(s)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, self.old)
        for s in taken:
            h = signal.getsignal(s)
            if callable(h):
                h(s, None)                   # Ctrl+C: raises KeyboardInterrupt
            elif h != signal.SIG_IGN:
                os.kill(os.getpid(), s)      # the default action, as it would be
        return False


def _rand_name(prefix):
    import secrets
    return prefix + "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789_")
                            for _ in range(8))


def _mkdir_held(pfd, name):
    """POSIX: make folder ``name`` in the open folder ``pfd`` and return a
    descriptor on THAT folder and its identity: opened through ``pfd`` without
    following a link, and accepted only while it is a real, empty folder owned
    by this user that the name still leads to. Raises OSError otherwise (the
    entry at the name is then never taken as Failsafe's)."""
    os.mkdir(name, 0o700, dir_fd=pfd)
    fd = os.open(name, _DIR_FLAGS, dir_fd=pfd)
    try:
        st = os.fstat(fd)
        here = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or \
                _ident(here) != _ident(st) or os.listdir(fd):
            raise OSError(errno.ESTALE, "not the folder just made", name)
        return fd, _ident(st)
    except BaseException:
        os.close(fd)
        raise


def _write_record_fd(fd, text):
    """Create a small file in the held folder ``fd`` (never through a link, never
    over anything) and write ``text`` to it."""
    w = os.open(OWNER_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW |
                getattr(os, "O_CLOEXEC", 0), 0o600, dir_fd=fd)
    try:
        os.write(w, text.encode("ascii"))
    finally:
        os.close(w)


def new_workdir(tag):
    """A new throwaway folder, with an ownership record naming this process and
    the folder's own identity, so a later sweep removes ONLY folders this code
    made (never one that merely has a similar name). Cleanup responsibility starts
    the moment the folder exists: if the record can't be written, the new folder
    is removed again and this is a refusal (never an escaping error).

    POSIX: the folder is made through the held temp folder and held from that
    moment (``_HELD``); its record is written through the held folder, so a link
    or folder put at its name can never receive it. Interruptions are held back
    until the folder is registered."""
    if IS_WIN:
        return _new_workdir_win(tag)
    # By its real name (macOS: /var is /private/var), as every other path
    # Failsafe compares with it is.
    base = os.path.realpath(work_base())
    bfd = os.open(base, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                  getattr(os, "O_CLOEXEC", 0))
    made = []
    try:
        with _Masked():
            for _ in range(100):
                name = _rand_name(WORK_PREFIX + tag + "_")
                try:
                    fd, ident = _mkdir_held(bfd, name)
                    break
                except FileExistsError:
                    continue
                except OSError as exc:
                    if os.path.lexists(os.path.join(base, name)):
                        _note_left(os.path.join(base, name), "not Failsafe's "
                                   "folder after it was made; never touched")
                    raise Refused(R_WORKDIR % _short(exc))
            else:
                raise Refused(R_WORKDIR % "no free name")
            d = os.path.join(base, name)
            _CREATED[d] = ident
            _HELD[d] = fd
            rec = "%s %d %d %d %d\n" % (OWNER_MAGIC, os.getpid(), int(time.time()),
                                         ident[0], ident[1])
            try:
                _write_record_fd(fd, rec)
                _RECORDS[d] = rec.encode("ascii")
            except OSError as exc:
                left = not rmtree_force(d)
                _release(d)
                raise Refused(R_WORKDIR % (_short(exc) + (
                    "; the unfinished folder %s could not be removed" % d
                    if left else "")))
            except BaseException:
                # Interrupted another way: no complete record, so no later sweep
                # could remove it. Removed now, by its held identity.
                rmtree_force(d)
                _release(d)
                raise
            made.append(d)
            return d
    except BaseException:
        # An interruption held back while the folder was made arrives as the
        # mask is lifted: the folder, complete and registered, is removed too.
        for d in made:
            rmtree_force(d)
            _release(d)
        raise
    finally:
        os.close(bfd)


def _new_workdir_win(tag):
    d = os.path.realpath(tempfile.mkdtemp(prefix=WORK_PREFIX + tag + "_",
                                          dir=work_base()))
    ok = False
    try:
        dev, ino = _bind_new_dir(d)
        _CREATED[d] = (dev, ino)
        rec = "%s %d %d %d %d\n" % (OWNER_MAGIC, os.getpid(), int(time.time()),
                                     dev, ino)
        with open(os.path.join(d, OWNER_FILE), "x", encoding="ascii",
                  newline="\n") as fh:
            fh.write(rec)
            fh.flush()
        _RECORDS[d] = rec.encode("ascii")
        ok = True
    except OSError as exc:
        left = d not in _CREATED or not rmtree_force(d)
        _CREATED.pop(d, None)
        raise Refused(R_WORKDIR % (_short(exc) + ("; the unfinished folder %s could "
                                                   "not be removed" % d if left else "")))
    finally:
        if not ok and d in _CREATED:
            # Interrupted after the folder existed: it has no complete record,
            # so no later sweep could remove it. Remove it now.
            rmtree_force(d)
            _CREATED.pop(d, None)
    return d


def _bind_new_dir(d):
    """Windows: the identity of the folder just created at ``d``, read while it is
    held (never through a link at the name), and accepted only while it is still a
    real, empty folder. Anything else at the name raises."""
    h, k32 = _win_hold_dir(d)
    try:
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or link_kind(d) is not None or \
                os.listdir(d):
            raise OSError(errno.ESTALE, "not the folder just made", d)
        return _ident(st)
    finally:
        k32.CloseHandle(h)


def _top_of(path):
    """The registered throwaway folder that ``path`` is inside, or None."""
    best = None
    for t in _CREATED:
        if t in _RECORDS and path.startswith(t + os.sep) and \
                (best is None or len(t) > len(best)):
            best = t
    return best


def make_owned_dir(path):
    """Create the sub-folder ``path`` of a throwaway folder and remember the
    identity it had at creation, so cleanup removes it only while it is still that
    folder (AUDIT-01 round 9). It is also listed in the throwaway folder's
    ``DIRS_FILE``, so neither this process's cleanup nor a later sweep empties or
    removes whatever is put at its name instead (round 10). POSIX: made and
    held through its held parent folder."""
    path = os.path.join(os.path.realpath(os.path.dirname(path)),
                        os.path.basename(path))
    top = _top_of(path)
    if top is None:
        raise OSError(errno.EINVAL, "not inside a throwaway folder", path)
    rel = os.path.relpath(path, top)
    if IS_WIN:
        os.mkdir(path, 0o700)
        ident = _bind_new_dir(path)
        _CREATED[path] = ident
        with open(os.path.join(top, DIRS_FILE), "a", encoding="utf-8",
                  newline="\n") as fh:
            fh.write("%s %d %d\n" % (rel.replace(os.sep, "/"), ident[0], ident[1]))
        return path
    parent = os.path.dirname(path)
    with _Masked():
        if parent in _HELD:
            pfd = os.dup(_HELD[parent])
        else:
            pfd = os.open(parent, _DIR_FLAGS)
            if _ident(os.fstat(pfd)) != _CREATED.get(parent, _ident(os.fstat(pfd))):
                os.close(pfd)
                raise OSError(errno.ESTALE, "its folder changed", parent)
        try:
            fd, ident = _mkdir_held(pfd, os.path.basename(path))
        finally:
            os.close(pfd)
        _CREATED[path] = ident
        _HELD[path] = fd
        w = os.open(DIRS_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND |
                    os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600,
                    dir_fd=_HELD[top])
        try:
            os.write(w, ("%s %d %d\n" % (rel.replace(os.sep, "/"), ident[0],
                                          ident[1])).encode("utf-8"))
        finally:
            os.close(w)
    return path


def _release(path):
    _CREATED.pop(path, None)
    _RECORDS.pop(path, None)
    fd = _HELD.pop(path, None)
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _expected_children(top, dirs_raw):
    """relative path ("/"-separated) -> identity of every sub-folder Failsafe made
    in throwaway folder ``top``: this process's records plus ``DIRS_FILE``."""
    exp = {}
    for line in (dirs_raw or b"").decode("utf-8", "replace").splitlines():
        parts = line.rsplit(" ", 2)
        if len(parts) == 3:
            try:
                exp[parts[0]] = (int(parts[1]), int(parts[2]))
            except ValueError:
                pass
    for p, ident in _CREATED.items():
        if p.startswith(top + os.sep):
            exp[os.path.relpath(p, top).replace(os.sep, "/")] = ident
    return exp


def _owned_record(p, full=False):
    """(pid, time) from the ownership record of throwaway folder ``p``, or None
    when ownership can't be established. ``p`` must be a real folder (not a link
    or junction), owned by this user (POSIX), holding a plain-file record in the
    current format whose recorded identity is ``p``'s own. A missing, unreadable,
    malformed, old-format, linked or copied record is None: never deleted."""
    try:
        st = os.lstat(p)
        if not stat.S_ISDIR(st.st_mode) or link_kind(p) is not None:
            return None
        if not IS_WIN and st.st_uid != os.getuid():
            return None
        rec = os.path.join(p, OWNER_FILE)
        rst = os.lstat(rec)
        if not stat.S_ISREG(rst.st_mode) or link_kind(rec) is not None or \
                rst.st_size > 256:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(rec, flags)
        try:
            if _ident(os.fstat(fd)) != _ident(rst):
                return None
            raw = os.read(fd, 257)
        finally:
            os.close(fd)
        parts = raw.decode("ascii").split()
        magic = " ".join(OWNER_MAGIC.split())
        n = len(magic.split())
        if " ".join(parts[:n]) != magic or len(parts) != n + 4:
            return None
        pid, t, dev, ino = (int(x) for x in parts[n:])
        if (dev, ino) != _ident(os.lstat(p)) or (dev, ino) != _ident(st):
            return None
        return (pid, t, dev, ino, raw) if full else (pid, t)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _owned_ident(p):
    """(pid, time, (dev, ino)) for a throwaway folder whose ownership is proved
    (see ``_owned_record``), or None."""
    rec = _owned_record(p, full=True)
    if rec is None:
        return None
    # The identity is the one the proved record names (and that ``p`` had when
    # it was proved), never a second look at whatever is at the name now: the
    # name could be replaced in between (AUDIT-01 round 9). Removal then holds the
    # folder, checks it is still this identity, and re-reads the same record
    # through the held folder.
    pid, t, dev, ino, raw = rec
    return pid, t, (dev, ino), raw


CLEANUP_LEFT = []       # what the last cleanups had to leave, and why


def left_since(mark):
    """What cleanups had to leave since ``mark`` (a copy of CLEANUP_LEFT)."""
    return [x for x in CLEANUP_LEFT if x not in mark]


def left_note(left):
    """The sentence the user sees when throwaway files had to stay, or ''."""
    if not left:
        return ""
    return ("Warning: throwaway files were left in place because they could not be "
            "removed safely: %s%s." % ("; ".join(left[:5]), " (and %d more)" %
                                       (len(left) - 5) if len(left) > 5 else ""))


def _note_left(path, why):
    CLEANUP_LEFT.append("%s (%s)" % (path, why))
    del CLEANUP_LEFT[:-20]


def _fd_mnt_id(fd):
    """Linux: the mount id the open folder ``fd`` was reached through (a bind
    mount on the SAME device still has its own id), or None."""
    try:
        with open("/proc/self/fdinfo/%d" % fd, "rb") as fh:
            for line in fh:
                if line.startswith(b"mnt_id:"):
                    return line.split()[1]
    except (OSError, IndexError):
        return None
    return None


_DIR_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
              getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))


def _chmod_dir_nofollow(dfd, name, want, mode, mnt=None):
    """Give folder ``name`` (in open folder ``dfd``) ``mode`` without ever
    following a link, and only if it is still the folder ``want`` (dev, ino),
    owned by this user and (Linux) reached through the mount ``mnt``."""
    if IS_LINUX and hasattr(os, "O_PATH"):
        pf = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
        try:
            st = os.fstat(pf)
            if not stat.S_ISDIR(st.st_mode) or _ident(st) != want or \
                    st.st_uid != os.getuid():
                raise _NotOurs(errno.ESTALE, "folder changed", name)
            m = _fd_mnt_id(pf)
            if m is None or (mnt is not None and m != mnt):
                raise _NotOurs(errno.EXDEV, "a mount is there; not entered", name)
            os.chmod("/proc/self/fd/%d" % pf, mode)     # the held folder itself
        finally:
            os.close(pf)
    elif os.chmod in os.supports_follow_symlinks and os.chmod in os.supports_dir_fd:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        if not stat.S_ISDIR(st.st_mode) or _ident(st) != want or \
                st.st_uid != os.getuid():
            raise _NotOurs(errno.ESTALE, "folder changed", name)
        os.chmod(name, mode, dir_fd=dfd, follow_symlinks=False)
    else:
        raise OSError(errno.ENOTSUP, "no safe way to open the folder", name)


class _NotOurs(OSError):
    """The folder at a name is not one cleanup may change (another mount, another
    owner, or not the folder expected)."""


def _check_place(dfd, name, want, mnt):
    """Before ANY change to folder ``name`` in open folder ``dfd``: it must still be
    the folder ``want`` (dev, ino), owned by this user, and (Linux) reached through
    the mount ``mnt``. Checked through an O_PATH descriptor, which needs no
    permission on the folder (AUDIT-01 round 9: a bind-mounted folder with mode
    0111 had its permissions changed before the mount was noticed)."""
    st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    if not stat.S_ISDIR(st.st_mode) or _ident(st) != want:
        raise _NotOurs(errno.ESTALE, "folder changed", name)
    if st.st_uid != os.getuid():
        raise _NotOurs(errno.EPERM, "not owned by this user; not changed", name)
    if IS_LINUX:
        if not hasattr(os, "O_PATH"):
            raise _NotOurs(errno.ENOTSUP, "its mount can't be established", name)
        pf = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
        try:
            if _ident(os.fstat(pf)) != want:
                raise _NotOurs(errno.ESTALE, "folder changed", name)
            m = _fd_mnt_id(pf)
            if m is None or (mnt is not None and m != mnt):
                raise _NotOurs(errno.EXDEV, "a mount is there; not entered", name)
            return m
        finally:
            os.close(pf)
    return None


def _open_child_dir(dfd, name, want, mnt=None):
    m = _check_place(dfd, name, want, mnt)
    try:
        cfd = os.open(name, _DIR_FLAGS, dir_fd=dfd)
    except PermissionError:
        _chmod_dir_nofollow(dfd, name, want, 0o700, m)
        cfd = os.open(name, _DIR_FLAGS, dir_fd=dfd)
    if _ident(os.fstat(cfd)) != want or (IS_LINUX and _fd_mnt_id(cfd) != m):
        os.close(cfd)
        raise _NotOurs(errno.ESTALE, "folder changed", name)
    return cfd


def _rm_contents_fd(dfd, where, root_dev, root_mnt, expect=None, rel=""):
    """Remove everything inside the open folder ``dfd`` through descriptors only:
    nothing is ever followed, nothing on another mount (or a bind mount on the
    same device) is entered, and a folder that is replaced while this runs is
    left alone. ``expect`` maps the relative path of every sub-folder Failsafe
    made to its identity: whatever is at such a name instead (another folder, a
    file) is never entered or removed, and neither is its parent (AUDIT-01 round
    10: the inner cleanup refused a swapped-in project and the outer one deleted
    it). Returns True when ``dfd`` is now empty."""
    expect = expect or {}
    clean = True
    try:
        names = os.listdir(dfd)
    except OSError as exc:
        _note_left(where, "can't be listed: %s" % _short(exc))
        return False
    for n in names:
        p = os.path.join(where, n)
        r = (rel + "/" + n) if rel else n
        try:
            st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError as exc:
            _note_left(p, _short(exc))
            clean = False
            continue
        if r in expect and (not stat.S_ISDIR(st.st_mode) or
                            _ident(st) != expect[r]):
            _note_left(p, "not removed: it is no longer the folder Failsafe made "
                       "there")
            clean = False
            continue
        if stat.S_ISDIR(st.st_mode):
            if st.st_dev != root_dev:
                _note_left(p, "another file system is mounted there; not entered")
                clean = False
                continue
            try:
                cfd = _open_child_dir(dfd, n, _ident(st), root_mnt)
            except OSError as exc:
                _note_left(p, exc.strerror if isinstance(exc, _NotOurs) else
                           _short(exc))
                clean = False
                continue
            try:
                if stat.S_IMODE(st.st_mode) & 0o700 != 0o700:
                    os.fchmod(cfd, stat.S_IMODE(st.st_mode) | 0o700)
                ok = _rm_contents_fd(cfd, p, root_dev, root_mnt, expect, r)
            except OSError as exc:
                _note_left(p, _short(exc))
                ok = False
            finally:
                os.close(cfd)
            if not ok:
                clean = False
                continue
            try:
                # rmdir only removes an EMPTY folder, by name: checked to be the
                # folder just emptied immediately before.
                if _ident(os.stat(n, dir_fd=dfd, follow_symlinks=False)) != \
                        _ident(st):
                    raise _NotOurs(errno.ESTALE, "replaced; left", n)
                os.rmdir(n, dir_fd=dfd)
            except FileNotFoundError:
                pass
            except OSError as exc:
                _note_left(p, exc.strerror if isinstance(exc, _NotOurs) else
                           _short(exc))
                clean = False
        else:
            # A file, a link (removed itself, never its target) or anything else.
            try:
                os.unlink(n, dir_fd=dfd)
            except FileNotFoundError:
                pass
            except OSError as exc:
                _note_left(p, _short(exc))
                clean = False
    return clean


def _read_record_fd(rfd, name=OWNER_FILE, size=257):
    """The ownership record (or ``name``) read through the held folder ``rfd``
    (never through a link), or None."""
    try:
        fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                     getattr(os, "O_CLOEXEC", 0), dir_fd=rfd)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, size)
    finally:
        os.close(fd)


def _rmtree_posix(path, want, record=None):
    parent, name = os.path.split(path)
    try:
        pfd = os.open(parent or ".", os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                      getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        _note_left(path, "its folder can't be opened: %s" % _short(exc))
        return False
    try:
        # The throwaway folder must be reached through the same mount as the
        # folder holding it: a mount AT its name is never entered.
        parent_mnt = _fd_mnt_id(pfd) if IS_LINUX else None
        if IS_LINUX and parent_mnt is None:
            _note_left(path, "its mount can't be established; not removed")
            return False
        try:
            rfd = _open_child_dir(pfd, name, want, parent_mnt)
        except FileNotFoundError:
            return True
        except OSError as exc:
            _note_left(path, "not removed: it is no longer the folder Failsafe made "
                       "(%s)" % (exc.strerror if isinstance(exc, _NotOurs) else
                                 _short(exc)))
            return False
        try:
            root_mnt = parent_mnt
            if record is not None and _read_record_fd(rfd) != record:
                # A folder that merely has the old identity (a reused inode) is
                # not the one whose record was proved.
                _note_left(path, "not removed: its ownership record changed")
                return False
            st = os.fstat(rfd)
            if stat.S_IMODE(st.st_mode) & 0o700 != 0o700:
                os.fchmod(rfd, stat.S_IMODE(st.st_mode) | 0o700)
            expect = _expected_children(path, _read_record_fd(rfd, DIRS_FILE,
                                                              1 << 20))
            clean = _rm_contents_fd(rfd, path, st.st_dev, root_mnt, expect)
        finally:
            os.close(rfd)
        if not clean:
            return False
        try:
            # By name, but rmdir only ever removes an EMPTY folder, and only
            # after checking, immediately before, that the name still leads to
            # the folder just emptied.
            if _ident(os.stat(name, dir_fd=pfd, follow_symlinks=False)) != want:
                _note_left(path, "not removed: another folder was put at its name")
                return False
            os.rmdir(name, dir_fd=pfd)
        except FileNotFoundError:
            return True
        except OSError as exc:
            _note_left(path, _short(exc))
            return False
        return True
    finally:
        os.close(pfd)


def _win_hold_dir(path):
    """Open folder ``path`` (never through a link at its name) so it can't be
    renamed or replaced while held. Returns (handle, k32) or raises OSError."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    # FILE_LIST_DIRECTORY | FILE_TRAVERSE | FILE_READ_ATTRIBUTES; share read and
    # write (not delete); OPEN_EXISTING; BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
    h = k32.CreateFileW(path, 0x1 | 0x20 | 0x80, 0x1 | 0x2, None, 3,
                        0x02000000 | 0x00200000, None)
    if h in (None, wintypes.HANDLE(-1).value):
        raise OSError(ctypes.get_last_error(), "can't open %s" % path)
    return h, k32


def _win_rm_contents(d, dev, expect=None, rel=""):
    expect = expect or {}
    clean = True
    try:
        names = os.listdir(d)
    except OSError as exc:
        _note_left(d, "can't be listed: %s" % _short(exc))
        return False
    for n in names:
        p = os.path.join(d, n)
        r = (rel + "/" + n) if rel else n
        try:
            st = os.lstat(p)
            attrs = getattr(st, "st_file_attributes", 0)
            if r in expect and (not stat.S_ISDIR(st.st_mode) or
                                link_kind(p) is not None or attrs & 0x400 or
                                _ident(st) != expect[r]):
                _note_left(p, "not removed: it is no longer the folder Failsafe "
                           "made there")
                clean = False
                continue
            if link_kind(p) is not None or attrs & 0x400:
                # A link, junction or any reparse point: remove it, never enter.
                if stat.S_ISDIR(st.st_mode) or attrs & 0x10:
                    os.rmdir(p)
                else:
                    os.unlink(p)
                continue
            if st.st_dev != dev:
                _note_left(p, "on another volume; not removed")
                clean = False
                continue
            if attrs & 0x1:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            if stat.S_ISDIR(st.st_mode):
                # Held while it is emptied (AUDIT-01 round 9), so it can't be
                # swapped for a junction between this look and the walk inside.
                h, k32 = _win_hold_dir(p)
                try:
                    cur = os.lstat(p)
                    if _ident(cur) != _ident(st) or link_kind(p) is not None or \
                            getattr(cur, "st_file_attributes", 0) & 0x400:
                        _note_left(p, "changed while being removed; left")
                        clean = False
                        continue
                    ok = _win_rm_contents(p, dev, expect, r)
                finally:
                    k32.CloseHandle(h)
                if not ok:
                    clean = False
                    continue
                os.rmdir(p)
            else:
                os.unlink(p)
        except FileNotFoundError:
            pass
        except OSError as exc:
            _note_left(p, _short(exc))
            clean = False
    return clean


def _rmtree_win(path, want, record=None):
    try:
        h, k32 = _win_hold_dir(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        if not os.path.lexists(path):
            return True
        _note_left(path, "can't be held: %s" % _short(exc))
        return False
    try:
        try:
            root = os.lstat(path)
        except OSError as exc:
            _note_left(path, _short(exc))
            return False
        if _ident(root) != want or link_kind(path) is not None:
            _note_left(path, "not removed: it is no longer the folder Failsafe made")
            return False
        if record is not None:
            try:
                with open(os.path.join(path, OWNER_FILE), "rb") as fh:
                    same = fh.read(257) == record
            except OSError:
                same = False
            if not same:
                _note_left(path, "not removed: its ownership record changed")
                return False
        # Held: the folder can't be renamed away underneath this walk. Links and
        # junctions (mounted volumes are junctions too) are removed, never entered:
        # the walk is Failsafe's own (os.walk enters junctions on Windows).
        try:
            with open(os.path.join(path, DIRS_FILE), "rb") as fh:
                draw = fh.read(1 << 20)
        except OSError:
            draw = None
        clean = _win_rm_contents(path, root.st_dev,
                                 _expected_children(path, draw))
        if getattr(root, "st_file_attributes", 0) & 0x1:
            try:
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
    finally:
        k32.CloseHandle(h)
    if not clean:
        return False
    for _ in range(3):
        try:
            os.rmdir(path)          # only ever removes an EMPTY folder
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.2)
    _note_left(path, "the empty folder couldn't be removed")
    return not os.path.lexists(path)


def rmtree_force(path, ident=None, record=None):
    """Remove a throwaway folder completely, read-only entries included, but ONLY
    while it is still the folder Failsafe made: ``ident`` is its (dev, ino) from
    creation (``new_workdir`` remembers it) or from a proved ownership record. The
    removal works through held folders, never follows a link (a link inside, or
    ``path`` itself, is removed, not its target), never changes a permission
    through a link, and never enters another mount (including a bind mount on the
    same device) or a junction. Anything uncertain is left in place and noted in
    ``CLEANUP_LEFT``. Returns True when the folder is gone."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        # Only confirmed absence counts as gone: a folder that can't even be
        # looked at (no search permission above it) is left and named (AUDIT-01
        # round 10: it was reported removed with 29 files still in it).
        _note_left(path, "can't be checked: %s" % _short(exc))
        return False
    if _is_link(path):
        # The folder itself is a link: remove the link, never what it leads to.
        try:
            if IS_WIN and os.path.isdir(path):
                os.rmdir(path)
            else:
                os.unlink(path)
        except OSError as exc:
            _note_left(path, _short(exc))
        return not os.path.lexists(path)
    want = ident or _CREATED.get(path) or _CREATED.get(os.path.realpath(path))
    if record is None:
        # This process's own folder: its record must still be the one written
        # (with the held folder its inode can't be reused either).
        record = _RECORDS.get(path)
    if want is None:
        # Never the identity of whatever is at the name now (AUDIT-01 round 9):
        # a folder Failsafe didn't record making is not removed.
        _note_left(path, "not removed: Failsafe has no record of making it")
        return False
    gone = _rmtree_win(path, want, record) if IS_WIN else \
        _rmtree_posix(path, want, record)
    if gone:
        _release(path)
        _release(os.path.realpath(path))
    return gone


def sweep_stale(min_age=60):
    """Remove throwaway folders (and, on Windows, AppContainer profiles) left by a
    Failsafe process that is no longer running (a crash or a kill). Only folders
    whose ownership record proves this code made them (``_owned_record``) are
    removed; anything else with a similar name is never touched."""
    removed = []
    base = work_base()
    try:
        names = os.listdir(base)
    except OSError:
        names = []
    now = time.time()
    for n in names:
        if not n.startswith(WORK_PREFIX):
            continue
        p = os.path.join(base, n)
        # Ownership must be established, or the folder is left alone: a name
        # alone proves nothing (AUDIT-01 closure review: an unrelated project in a
        # folder named like this was deleted when only its age was checked).
        rec = _owned_ident(p)
        if rec is None:
            continue
        pid, t, ident, raw = rec
        if now - t < min_age or _pid_alive(pid):
            continue
        # Removed only while it is still the folder whose record was read (same
        # identity, same record re-read through the held folder), and never
        # across a mount or link inside it (AUDIT-01 rounds 8 and 9).
        if rmtree_force(p, ident=ident, record=raw):
            removed.append(n)
    if IS_WIN:
        removed += _win_sweep_profiles()
    return removed


# ==================================================================== file kinds
def _mount_table():
    rows = []
    if IS_LINUX:
        # Bytes, unescaped exactly (\040 etc.) and decoded as the OS decodes
        # paths: a mount point named in any script is matched correctly (AUDIT-01
        # round 8: a non-Latin name was mis-decoded and matched the wrong mount).
        with open("/proc/self/mountinfo", "rb") as fh:
            for line in fh:
                parts = line.split()
                try:
                    sep = parts.index(b"-")
                except ValueError:
                    continue
                rows.append((_unescape_mountinfo(parts[4]),
                             parts[sep + 1].decode("ascii", "replace")))
    elif IS_MAC:
        out = subprocess.run(["/sbin/mount"], capture_output=True, timeout=30).stdout
        for line in out.decode("utf-8", "replace").splitlines():
            if " on " not in line or " (" not in line:
                continue
            rest = line.split(" on ", 1)[1]
            mp, opts = rest.rsplit(" (", 1)
            fields = [f.strip() for f in opts.rstrip(")").split(",")]
            kind = fields[0] if "local" in fields else "network:" + fields[0]
            rows.append((mp, kind))
    return rows


def fs_kind(path):
    """The file-system kind holding ``path`` (its nearest existing ancestor):
    'ext4', 'apfs', 'fixed:NTFS', 'network (UNC)', ... or 'unknown'."""
    p = os.path.realpath(path)
    while not os.path.exists(p):
        q = os.path.dirname(p)
        if q == p:
            break
        p = q
    try:
        if IS_WIN:
            return _win_fs_kind(p)
        if IS_LINUX or IS_MAC:
            # The mount the folder is really on, from the OPEN folder: matching
            # its path against the mount table picks the wrong one where two
            # drives are mounted at the same place (AUDIT-01 round 10: a ramfs
            # stacked over a tmpfs was judged a tmpfs). No answer: unknown.
            try:
                fd = os.open(p, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            except OSError as exc:
                return "unknown (%s)" % _short(exc)
            try:
                k = _linux_fd_fs_kind(fd) if IS_LINUX else _mac_fd_fs_kind(fd)
            finally:
                os.close(fd)
            return k or "unknown"
        best, kind = "", "unknown"
        for mp, k in _mount_table():
            if (p == mp or p.startswith(mp.rstrip("/") + "/")) and len(mp) > len(best):
                best, kind = mp, k
        return kind
    except Exception as exc:
        return "unknown (%s)" % _short(exc)


def check_fs(path, what=None):
    k = fs_kind(path)
    if k not in SUPPORTED_FS.get(platform_key(), ()):
        raise Refused(R_FS % (what or path, k))
    return k


def _linux_fd_fs_kind(fd):
    """The file-system type of the mount the open folder ``fd`` was reached
    through (/proc/self/fdinfo mnt_id -> /proc/self/mountinfo), or None."""
    try:
        mnt = None
        with open("/proc/self/fdinfo/%d" % fd, "rb") as fh:
            for line in fh:
                if line.startswith(b"mnt_id:"):
                    mnt = line.split()[1]
                    break
        if mnt is None:
            return None
        with open("/proc/self/mountinfo", "rb") as fh:
            for line in fh:
                parts = line.split()
                if parts and parts[0] == mnt and b"-" in parts:
                    return parts[parts.index(b"-") + 1].decode("ascii", "replace")
    except (OSError, ValueError, IndexError):
        return None
    return None


def _mac_fd_fs_kind(fd):
    """macOS: the file-system kind of the open folder ``fd`` from fstatfs (the
    64-bit-inode struct): its type name, prefixed "network:" unless the volume is
    local (MNT_LOCAL), as ``_mount_table`` names them. None if unavailable."""
    import ctypes
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        try:
            fn = getattr(libc, "fstatfs$INODE64")       # Intel: the 64-bit struct
        except AttributeError:
            fn = libc.fstatfs                           # Apple silicon
        buf = ctypes.create_string_buffer(2168)        # sizeof(struct statfs)
        if fn(ctypes.c_int(fd), buf) != 0:
            return None
        raw = buf.raw
        flags = int.from_bytes(raw[64:68], sys.byteorder)
        name = raw[72:88].split(b"\0", 1)[0].decode("ascii", "replace")
        if not name:
            return None
        return name if flags & 0x1000 else "network:" + name     # MNT_LOCAL
    except Exception:
        return None


def check_fs_open(fd, path, what=None):
    """The file or folder OPEN as ``fd`` (reached by ``path``) is on a supported
    file system, judged from the descriptor itself where the OS allows (Linux:
    the mount it was reached through; macOS: fstatfs), so a file or folder
    mounted over a path on a supported drive is caught (AUDIT-01 round 8)."""
    what = what or path
    if IS_LINUX:
        k = _linux_fd_fs_kind(fd)
    elif IS_MAC:
        k = _mac_fd_fs_kind(fd)
    else:
        k = fs_kind(path)
        k = None if k.startswith("unknown") else k
    if k is None:
        raise Refused(R_FS % (what, "its file system can't be established"))
    if k not in SUPPORTED_FS.get(platform_key(), ()):
        raise Refused(R_FS % (what, k))
    return k


def check_fs_dir(path, what=None):
    """``check_fs_open`` for a folder (opened, links followed, as it is copied)."""
    if IS_WIN:
        k = fs_kind(path)
        if k.startswith("unknown"):
            raise Refused(R_FS % (what or path, "its file system can't be established"))
        if k not in SUPPORTED_FS.get(platform_key(), ()):
            raise Refused(R_FS % (what or path, k))
        return k
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                 getattr(os, "O_CLOEXEC", 0))
    try:
        return check_fs_open(fd, path, what)
    finally:
        os.close(fd)


def check_fs_bound(dst, fd=None, final_path=None):
    """The OPENED destination folder is on a supported file system, or raises
    Refused (before anything is created). Judged from the open folder itself, not
    only from its path: Linux reads the mount the descriptor was reached through;
    macOS asks fstatfs about the descriptor; Windows judges the held folder's
    final path."""
    what = "the output folder for %s" % dst
    if IS_LINUX and fd is not None:
        k = _linux_fd_fs_kind(fd)
    elif IS_MAC and fd is not None:
        k = _mac_fd_fs_kind(fd)
    elif IS_WIN and final_path:
        k = fs_kind(final_path)
    else:
        k = None
    if k is None:
        raise Refused(R_FS % (what, "its file system can't be established"))
    if k not in SUPPORTED_FS.get(platform_key(), ()):
        raise Refused(R_FS % (what, k))
    return k


# ========================================================================== links
def link_kind(p):
    """None for a plain file/folder; 'symlink' or 'junction'; or 'reparse:<tag>'
    for any other Windows reparse point (cloud placeholders, dedup, ...)."""
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    if IS_WIN and getattr(st, "st_file_attributes", 0) & 0x400:
        tag = getattr(st, "st_reparse_tag", 0)
        return {0xA0000003: "junction", 0xA000000C: "symlink"}.get(
            tag, "reparse:%#x" % tag)
    return None


def _is_link(p):
    try:
        return link_kind(p) is not None
    except OSError:
        return False


def _ident(st):
    return (st.st_dev, st.st_ino)


def _sig(st):
    """Metadata only (size, mtime, identity). Never enough on its own to say a
    file is unchanged: a same-size rewrite with its mtime restored keeps it."""
    return (st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino)


def content_sig(path):
    """(size, mtime, dev, ino, sha256) of a file, from ONE open descriptor, with
    the metadata checked before and after the read. A file that changes while it
    is read gets a signature that equals nothing (so a comparison fails closed).
    Raises OSError when it can't be read."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        s1 = os.fstat(fd)
        h = hashlib.sha256()
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            h.update(b)
        s2 = os.fstat(fd)
    finally:
        os.close(fd)
    s3 = os.stat(path)
    if not (_sig(s1) == _sig(s2) == _sig(s3)):
        return ("unstable", path, time.time_ns())
    return _sig(s1) + (h.hexdigest(),)


def _held_walk(path, final_file=False):
    """POSIX: for ``path`` inside a registered throwaway folder, a descriptor
    reached from the folder HELD since creation, one name at a time, never
    following a link and making missing folders on the way: the open folder
    ``path`` (or, with ``final_file``, a new file at ``path``, created
    exclusively). None when ``path`` isn't inside a held throwaway folder (then
    the caller uses the path). A link or replacement anywhere on the way raises
    (AUDIT-01 round 10: a link put at the throwaway folder's name redirected the
    copies into another folder)."""
    if IS_WIN:
        return None
    # The deepest folder Failsafe made and holds above ``path``.
    top = None
    for t in _HELD:
        if path.startswith(t + os.sep) and (top is None or len(t) > len(top)):
            top = t
    if top is None:
        return None
    parts = [x for x in os.path.relpath(path, top).split(os.sep) if x not in ("", ".")]
    if not parts or ".." in parts:
        raise OSError(errno.EINVAL, "not inside the throwaway folder", path)
    fd = os.dup(_HELD[top])
    try:
        for comp in (parts[:-1] if final_file else parts):
            try:
                os.mkdir(comp, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            nfd = os.open(comp, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
        if final_file:
            ffd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                          os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600,
                          dir_fd=fd)
            os.close(fd)
            return ffd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _win_checked_dirs(path, final_file=False):
    """Windows (no folder descriptors): for ``path`` inside a registered throwaway
    folder, every folder on the way from it is checked by name: no link or
    junction, and a folder Failsafe made must still be that folder; a missing one
    is made and its identity remembered. Raises Refused otherwise.
    False when ``path`` isn't inside a throwaway folder."""
    top = _top_of(path)
    if top is None:
        return False
    parts = [x for x in os.path.relpath(path, top).split(os.sep)
             if x not in ("", ".")]
    if not parts or ".." in parts:
        raise OSError(errno.EINVAL, "not inside the throwaway folder", path)
    cur = top
    for comp in [None] + (parts[:-1] if final_file else parts):
        if comp is not None:
            cur = os.path.join(cur, comp)
            if not os.path.lexists(cur):
                os.mkdir(cur)
                _CREATED[cur] = _ident(os.lstat(cur))
                continue
        try:
            st = os.lstat(cur)
            bad = link_kind(cur) is not None or not stat.S_ISDIR(st.st_mode) or \
                (cur in _CREATED and _ident(st) != _CREATED[cur])
        except OSError:
            bad = True
        if bad:
            raise Refused(R_WORKDIR % ("the throwaway folder %s was replaced or "
                                       "moved while in use" % cur))
    return True


def held_makedirs(path):
    """``os.makedirs(path, exist_ok=True)``, through the held throwaway folder when
    ``path`` is inside one (see ``_held_walk``)."""
    if IS_WIN:
        if not _win_checked_dirs(path):
            os.makedirs(path, exist_ok=True)
        return
    fd = _held_walk(path)
    if fd is None:
        os.makedirs(path, exist_ok=True)
    else:
        os.close(fd)


def held_write(path, data):
    """Write the new file ``path`` (bytes), never over anything and, inside a
    throwaway folder, through the folder held since creation."""
    if IS_WIN:
        _win_checked_dirs(path, final_file=True)
        with open(path, "xb") as fh:
            fh.write(data)
        return
    fd = _held_walk(path, final_file=True)
    if fd is None:
        with open(path, "xb") as fh:
            fh.write(data)
        return
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def verify_held(path):
    """Raise Refused unless ``path`` still leads, with no link anywhere on the way,
    to the throwaway folder Failsafe made there (its identity at creation). Called
    before and after anything that reaches the folder by NAME (a Blender save,
    the contained Blender), so a folder or link put at its name is never used and
    never goes unnoticed (AUDIT-01 round 10)."""
    want = _CREATED.get(path)
    try:
        ok = want is not None and os.path.realpath(path) == path and \
            _ident(os.lstat(path)) == want and _ident(os.stat(path)) == want and \
            link_kind(path) is None
    except OSError:
        ok = False
    if not ok:
        raise Refused(R_WORKDIR % ("the throwaway folder %s was replaced or moved "
                                   "while in use" % path))


def copy_checked(src, dst, retries=1):
    """Copy ``src`` to ``dst`` from one open descriptor. The source's size, mtime
    and identity are recorded before and after the read, and checked again by
    path; a source that changes during the copy is copied once more, then refused.
    Returns (content signature, sha256): the signature includes the SHA-256 of
    the bytes actually copied (see ``content_sig``)."""
    for _attempt in range(retries + 1):
        fd = os.open(src, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        try:
            s1 = os.fstat(fd)
            if not stat.S_ISREG(s1.st_mode):
                raise Refused(R_LINK % ("not a regular file: %s" % src))
            # The file actually opened (not only its folder's path) must be on
            # a supported file system: a file bind-mounted or linked from an
            # unsupported one is refused.
            check_fs_open(fd, src)
            h = hashlib.sha256()
            # Inside a throwaway folder: written through the folder held since
            # creation, never through a link (round 10).
            ofd = _held_walk(dst, final_file=True)
            if ofd is None:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                out_cm = open(dst, "wb")
            else:
                out_cm = os.fdopen(ofd, "wb")
            with out_cm as out:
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
        if _sig(s1) == _sig(s2) == _sig(s3):
            return _sig(s1) + (h.hexdigest(),), h.hexdigest()
    raise Refused(R_CHANGED % src)


def mirror_tree(src, dst, _seen=None, _depth=0, notes=None):
    """Copy a folder into ``dst`` with every symlink/junction dereferenced into real
    files. Refuses on unknown reparse points, dangling links, link cycles and
    excessive depth. Returns {relpath: signature} of every source file copied."""
    seen = set() if _seen is None else _seen
    notes = [] if notes is None else notes
    if _depth > MAX_LINK_DEPTH:
        raise Refused(R_LINK % ("too deep: %s" % src))
    st = os.stat(src)
    if _ident(st) in seen:
        raise Refused(R_LINK % ("link cycle at %s" % src))
    check_fs_dir(src)       # every folder copied, mounted or linked ones included
    seen = seen | {_ident(st)}
    held_makedirs(dst)
    sigs = {}
    for n in sorted(os.listdir(src)):
        p, q = os.path.join(src, n), os.path.join(dst, n)
        k = link_kind(p)
        if k and k not in ("symlink", "junction"):
            raise Refused(R_LINK % ("unknown reparse point %s (%s)" % (p, k)))
        if k:
            if not os.path.exists(p):
                raise Refused(R_LINK % ("dangling link %s" % p))
            notes.append({"link": p, "kind": k, "target": os.path.realpath(p)})
        if os.path.isdir(p):
            for rel, s in mirror_tree(p, q, seen, _depth + 1, notes).items():
                sigs[os.path.join(n, rel)] = s
        elif os.path.isfile(p):
            sigs[n] = copy_checked(p, q)[0]
        else:
            raise Refused(R_LINK % ("not a file or folder: %s" % p))
    return sigs


def tree_sigs(root):
    """{relpath: content signature} of every file under ``root`` (links followed),
    for the after-scan comparison: every file is read and hashed (AUDIT-01 review:
    metadata alone misses a same-size rewrite with its mtime restored)."""
    out = {}
    seen = set()
    for dp, dns, fns in os.walk(root, followlinks=True):
        try:
            ident = _ident(os.stat(dp))
        except OSError:
            dns[:] = []
            continue
        if ident in seen or len(seen) > 100000:
            # A link cycle (or an absurd tree): don't descend again; the entry
            # itself marks the tree as different from any earlier listing.
            out[os.path.relpath(dp, root) + os.sep + "<cycle>"] = None
            dns[:] = []
            continue
        seen.add(ident)
        for f in fns:
            p = os.path.join(dp, f)
            try:
                out[os.path.relpath(p, root)] = content_sig(p)
            except OSError:
                out[os.path.relpath(p, root)] = None
    return out


def rel_resolve(holder, raw):
    """A ``//``-relative Blender path stored in ``holder`` (a .blend), as an
    absolute path next to the holder; None for an absolute path."""
    if not raw or not raw.startswith("//"):
        return None
    r = raw[2:].replace("\\", "/")
    if r.startswith("/"):
        # ``///cache``: Blender read it inside the holder's folder, while a
        # plain join takes the filesystem root (AUDIT-01 round 10). Which
        # folder every supported Blender uses isn't measured, so the spelling
        # is refused, never guessed.
        raise Refused(R_LINK % ("the path %s has extra slashes after '//', so "
                                "which folder Blender uses for it isn't certain; "
                                "write it as //%s" % (raw, r.lstrip("/"))))
    return os.path.normpath(os.path.join(os.path.dirname(holder), r))


# ===================================================================== Linux
LL = {"EXECUTE": 1 << 0, "WRITE_FILE": 1 << 1, "READ_FILE": 1 << 2, "READ_DIR": 1 << 3,
      "REMOVE_DIR": 1 << 4, "REMOVE_FILE": 1 << 5, "MAKE_CHAR": 1 << 6,
      "MAKE_DIR": 1 << 7, "MAKE_REG": 1 << 8, "MAKE_SOCK": 1 << 9, "MAKE_FIFO": 1 << 10,
      "MAKE_BLOCK": 1 << 11, "MAKE_SYM": 1 << 12, "REFER": 1 << 13, "TRUNCATE": 1 << 14,
      "IOCTL_DEV": 1 << 15}
# x86-64 syscall numbers the seccomp filter refuses (EPERM): metadata writes that
# Landlock doesn't mediate.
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
        return int(v) if v >= 0 else -ctypes.get_errno()
    except Exception as exc:
        return "error: %s" % _short(exc)


def _apply_seccomp():
    ctypes, libc = _libc()

    class F(ctypes.Structure):
        _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8),
                    ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(F))]

    nrs = list(SECCOMP_DENY_X86_64.values())
    n = len(nrs)
    allow, eperm = 0x7FFF0000, 0x00050000 | 1
    ins = [F(0x20, 0, 0, 4),                    # load arch
           F(0x15, 1, 0, 0xC000003E),           # x86-64: go on
           F(0x06, 0, 0, eperm),                # any other arch: refuse everything
           F(0x20, 0, 0, 0),                    # load syscall nr
           F(0x35, n + 1, 0, 0x40000000)]       # x32 ABI: refuse
    for i, nr in enumerate(nrs):
        ins.append(F(0x15, n - i, 0, nr))
    ins += [F(0x06, 0, 0, allow), F(0x06, 0, 0, eperm)]
    arr = (F * len(ins))(*ins)
    prog = Prog(len(ins), arr)
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "no_new_privs")
    if libc.prctl(22, 2, ctypes.byref(prog), 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, "seccomp: " + os.strerror(e))


def _linux_contain_and_exec(spec, cmd):
    """Runs in the launcher process: restrict itself, then exec ``cmd`` (which
    inherits the restriction, as do all its children). Any failure exits with
    EXIT_UNSUPPORTED before ``cmd`` starts."""
    ctypes, libc = _libc()
    try:
        real = libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
        abi = real if spec.get("abi") is None else min(real, int(spec["abi"]))
        if abi < 1:
            raise OSError("Landlock unavailable (ABI %s)" % abi)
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
            _fields_ = [("allowed_access", ctypes.c_uint64),
                        ("parent_fd", ctypes.c_int32)]

        def chk(r, what):
            if r < 0:
                raise OSError(ctypes.get_errno(), what)
            return r
        rs = chk(libc.syscall(444, ctypes.byref(Attr(handled)), ctypes.c_size_t(8),
                              ctypes.c_uint32(0)), "landlock_create_ruleset")
        read = LL["EXECUTE"] | LL["READ_FILE"] | LL["READ_DIR"]
        dev = read | LL["WRITE_FILE"] | (handled & (LL["TRUNCATE"] | LL["IOCTL_DEV"]))
        rules = [("/", read), ("/dev", dev)]
        if os.path.isdir("/dev/shm"):
            rules.append(("/dev/shm", handled))
        rules += [(r, handled) for r in spec["allow"]]
        for path, acc in rules:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            chk(libc.syscall(445, ctypes.c_int(rs), ctypes.c_int(1),
                             ctypes.byref(Beneath(acc & handled, fd)),
                             ctypes.c_uint32(0)), "landlock_add_rule " + path)
            os.close(fd)
        chk(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
        chk(libc.syscall(446, ctypes.c_int(rs), ctypes.c_uint32(0)),
            "landlock_restrict_self")
        if spec.get("seccomp", True):
            _apply_seccomp()
    except Exception as exc:
        sys.stderr.write("failsafe containment: %s\n" % _short(exc))
        sys.stderr.flush()
        os._exit(EXIT_UNSUPPORTED)
    os.execv(cmd[0], cmd)


# ===================================================================== macOS
SANDBOX_EXEC = "/usr/bin/sandbox-exec"


def sb_profile(allow):
    q = lambda p: '"%s"' % p.replace("\\", "\\\\").replace('"', '\\"')
    return ("(version 1)\n(allow default)\n(deny file-write*)\n"
            "(allow file-write* %s (literal \"/dev/null\") (literal \"/dev/zero\") "
            "(literal \"/dev/dtracehelper\") (regex #\"^/dev/tty\") "
            "(regex #\"^/dev/fd/\"))\n"
            % " ".join("(subpath %s)" % q(os.path.realpath(r)) for r in allow))


# ===================================================================== Windows
_WIN_PROFILE_PREFIX = "Failsafe.P."
_win_counter = [0]


def _win():
    import ctypes
    from ctypes import wintypes as W
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    ue = ctypes.WinDLL("userenv", use_last_error=True)
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k32.WaitForSingleObject.restype = W.DWORD
    k32.TerminateProcess.argtypes = [W.HANDLE, ctypes.c_uint]
    k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    k32.CloseHandle.argtypes = [W.HANDLE]
    k32.CreateJobObjectW.restype = W.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                            W.DWORD]
    k32.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    k32.TerminateJobObject.argtypes = [W.HANDLE, ctypes.c_uint]
    k32.ResumeThread.argtypes = [W.HANDLE]
    k32.ResumeThread.restype = W.DWORD
    k32.SetErrorMode.argtypes = [ctypes.c_uint]
    k32.SetErrorMode.restype = ctypes.c_uint
    k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, W.DWORD, W.DWORD,
                                                      ctypes.POINTER(ctypes.c_size_t)]
    k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_size_t,
                                              ctypes.c_void_p, ctypes.c_size_t,
                                              ctypes.c_void_p, ctypes.c_void_p]
    k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    k32.GetDriveTypeW.argtypes = [W.LPCWSTR]
    k32.GetDriveTypeW.restype = ctypes.c_uint
    ue.CreateAppContainerProfile.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR,
                                             ctypes.c_void_p, W.DWORD,
                                             ctypes.POINTER(ctypes.c_void_p)]
    ue.CreateAppContainerProfile.restype = ctypes.c_long
    ue.DeriveAppContainerSidFromAppContainerName.argtypes = [
        W.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    ue.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
    ue.DeleteAppContainerProfile.argtypes = [W.LPCWSTR]
    ue.DeleteAppContainerProfile.restype = ctypes.c_long
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(W.LPWSTR)]
    adv.FreeSid.argtypes = [ctypes.c_void_p]
    return ctypes, W, k32, adv, ue


def _win_fs_kind(p):
    ctypes, W, k32, adv, ue = _win()
    if p.startswith("\\\\") and not p.startswith("\\\\?\\"):
        return "network (UNC)"
    drive = os.path.splitdrive(p)[0]
    if not drive:
        return "unknown"
    root = drive + "\\"
    # The volume the path is really on (a volume mounted in a folder, not the
    # drive letter's), when Windows can say.
    buf = ctypes.create_unicode_buffer(1024)
    try:
        if k32.GetVolumePathNameW(p, buf, 1024) and buf.value:
            root = buf.value if buf.value.endswith("\\") else buf.value + "\\"
    except Exception:
        pass
    t = k32.GetDriveTypeW(root)
    kind = {2: "removable", 3: "fixed", 4: "network", 5: "cdrom", 6: "ramdisk"}.get(
        t, "unknown")
    if kind == "network":
        return "network (mapped drive)"
    fsname = ctypes.create_unicode_buffer(64)
    ok = k32.GetVolumeInformationW(root, None, 0, None, None, None, fsname, 64)
    return "%s:%s" % (kind, fsname.value if ok else "?")


def _win_profile_create(name):
    ctypes, W, k32, adv, ue = _win()
    psid = ctypes.c_void_p()
    hr = ue.CreateAppContainerProfile(name, name, name, None, 0, ctypes.byref(psid))
    if hr != 0:
        if (hr & 0xFFFFFFFF) != 0x800700B7:      # anything but "already exists"
            raise OSError("CreateAppContainerProfile failed: %#x" % (hr & 0xFFFFFFFF))
        hr = ue.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
        if hr != 0:
            raise OSError("AppContainer SID unavailable: %#x" % (hr & 0xFFFFFFFF))
    s = W.LPWSTR()
    if not adv.ConvertSidToStringSidW(psid, ctypes.byref(s)):
        raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW")
    return psid, s.value


def _win_profile_delete(name):
    try:
        ctypes, W, k32, adv, ue = _win()
        return ue.DeleteAppContainerProfile(name) & 0xFFFFFFFF
    except Exception:
        return None


def _win_sweep_profiles():
    """Delete AppContainer profiles left by a Failsafe process that died."""
    removed = []
    try:
        import winreg
        key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
               r"\CurrentVersion\AppContainer\Mappings")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            i, subs = 0, []
            while True:
                try:
                    subs.append(winreg.EnumKey(k, i))
                except OSError:
                    break
                i += 1
            for s in subs:
                try:
                    with winreg.OpenKey(k, s) as sk:
                        mon = winreg.QueryValueEx(sk, "Moniker")[0]
                except OSError:
                    continue
                if not str(mon).startswith(_WIN_PROFILE_PREFIX):
                    continue
                try:
                    pid = int(str(mon)[len(_WIN_PROFILE_PREFIX):].split(".")[0])
                except ValueError:
                    pid = 0
                if not _pid_alive(pid):
                    if _win_profile_delete(mon) == 0:
                        removed.append(mon)
    except Exception:
        pass
    return removed


def _icacls_grant(path, sid):
    p = subprocess.run(["icacls", path, "/grant", "*%s:(OI)(CI)F" % sid, "/Q"],
                       capture_output=True, timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise OSError("icacls failed (%d): %s" % (
            p.returncode, (p.stdout + p.stderr).decode("mbcs", "replace").strip()[-200:]))


class _WinProc:
    """A process in a fresh AppContainer, in a kill-on-close Job object. Its stdin,
    stdout and stderr are the pipe ends given (the only handles it inherits)."""

    def __init__(self, cmd, allow, env, cwd, h_in, h_out, h_err, spec):
        import ctypes
        ctypes, W, k32, adv, ue = _win()
        self._k32 = k32
        self.returncode = None
        _win_counter[0] += 1
        self.profile = spec.get("profile") or "%s%d.%d.%d" % (
            _WIN_PROFILE_PREFIX, os.getpid(), _win_counter[0], int(time.time() * 1000) % 100000)
        self.job = None
        self.hp = None
        psid, sid = _win_profile_create(self.profile)
        try:
            for r in allow:
                _icacls_grant(r, sid)

            class SI(ctypes.Structure):
                _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR),
                            ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
                            ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD),
                            ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
                            ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                            ("dwFlags", W.DWORD), ("wShowWindow", W.WORD),
                            ("cbReserved2", W.WORD), ("lpReserved2", ctypes.c_void_p),
                            ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
                            ("hStdError", W.HANDLE)]

            class SIEX(ctypes.Structure):
                _fields_ = [("StartupInfo", SI), ("lpAttributeList", ctypes.c_void_p)]

            class PI(ctypes.Structure):
                _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                            ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

            class SC(ctypes.Structure):
                _fields_ = [("AppContainerSid", ctypes.c_void_p),
                            ("Capabilities", ctypes.c_void_p),
                            ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]

            class LIMIT(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", W.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", W.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", W.DWORD),
                            ("SchedulingClass", W.DWORD)]

            class IOC(ctypes.Structure):
                _fields_ = [("a", ctypes.c_uint64 * 6)]

            class EXT(ctypes.Structure):
                _fields_ = [("Basic", LIMIT), ("Io", IOC),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            self.job = k32.CreateJobObjectW(None, None)
            if not self.job:
                raise OSError(ctypes.get_last_error(), "CreateJobObject")
            ext = EXT()
            ext.Basic.LimitFlags = 0x2000 | 0x400   # KILL_ON_JOB_CLOSE | DIE_ON_UNHANDLED
            if not k32.SetInformationJobObject(self.job, 9, ctypes.byref(ext),
                                               ctypes.sizeof(ext)):
                raise OSError(ctypes.get_last_error(), "SetInformationJobObject")
            sc = SC(psid, None, 0, 0)
            uniq = []
            for h in (h_in, h_out, h_err):
                if h not in uniq:
                    uniq.append(h)
            handles = (W.HANDLE * len(uniq))(*uniq)
            size = ctypes.c_size_t()
            k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if not k32.InitializeProcThreadAttributeList(buf, 2, 0, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "InitializeProcThreadAttributeList")
            try:
                if not k32.UpdateProcThreadAttribute(buf, 0, 0x00020009, ctypes.byref(sc),
                                                     ctypes.sizeof(sc), None, None):
                    raise OSError(ctypes.get_last_error(), "security capabilities")
                if not k32.UpdateProcThreadAttribute(buf, 0, 0x00020002, handles,
                                                     ctypes.sizeof(handles), None, None):
                    raise OSError(ctypes.get_last_error(), "handle list")
                si = SIEX()
                si.StartupInfo.cb = ctypes.sizeof(SIEX)
                si.StartupInfo.dwFlags = 0x100          # STARTF_USESTDHANDLES
                si.StartupInfo.hStdInput = h_in
                si.StartupInfo.hStdOutput = h_out
                si.StartupInfo.hStdError = h_err
                si.lpAttributeList = ctypes.cast(buf, ctypes.c_void_p)
                block = "".join("%s=%s\0" % kv for kv in sorted(env.items())) + "\0"
                env_buf = ctypes.create_unicode_buffer(block, len(block))
                cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
                pi = PI()
                # Never show a loader/crash dialog (a child that can't load a DLL
                # would otherwise wait for a click: the old 120 s "hang").
                old = k32.SetErrorMode(0x8003)
                try:
                    ok = k32.CreateProcessW(
                        None, cmdline, None, None, True,
                        0x08000000 | 0x00080000 | 0x00000400 | 0x00000004,
                        env_buf, cwd, ctypes.byref(si), ctypes.byref(pi))
                    err = ctypes.get_last_error()
                finally:
                    k32.SetErrorMode(old)
                if not ok:
                    raise OSError(err, "CreateProcessW failed (%d)" % err)
                self.hp = pi.hProcess
                if not k32.AssignProcessToJobObject(self.job, pi.hProcess):
                    e = ctypes.get_last_error()
                    k32.TerminateProcess(pi.hProcess, 99)
                    k32.CloseHandle(pi.hThread)
                    raise OSError(e, "AssignProcessToJobObject")
                k32.ResumeThread(pi.hThread)
                k32.CloseHandle(pi.hThread)
            finally:
                k32.DeleteProcThreadAttributeList(buf)
        except Exception:
            self._close()
            raise

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        if self._k32.WaitForSingleObject(self.hp, 0) == 0:
            import ctypes
            from ctypes import wintypes as W
            code = W.DWORD()
            self._k32.GetExitCodeProcess(self.hp, ctypes.byref(code))
            self.returncode = int(code.value)
            if self.returncode >= 0x80000000:
                self.returncode -= 1 << 32
        return self.returncode

    def kill(self):
        if self.job:
            self._k32.TerminateJobObject(self.job, 99)
        elif self.hp:
            self._k32.TerminateProcess(self.hp, 99)

    def wait(self, timeout=None):
        end = None if timeout is None else time.time() + timeout
        while self.poll() is None:
            if end is not None and time.time() > end:
                raise subprocess.TimeoutExpired("contained", timeout)
            time.sleep(0.05)
        return self.returncode

    def _close(self):
        k32 = self._k32
        if self.job:
            k32.TerminateJobObject(self.job, 99)
            k32.CloseHandle(self.job)
            self.job = None
        if self.hp:
            k32.CloseHandle(self.hp)
            self.hp = None
        _win_profile_delete(self.profile)

    def close(self):
        if self.poll() is None:
            self.kill()
            try:
                self.wait(10)
            except subprocess.TimeoutExpired:
                pass
        self._close()


# ===================================================================== launching
def python_for(blender_binary):
    """Blender's bundled Python executable (the probe and the Linux launcher run
    on it), or None."""
    import glob
    exe = os.path.basename(sys.executable or "").lower()
    if exe.startswith("python") and os.path.isfile(sys.executable) and \
            not exe.endswith("-config"):
        return os.path.realpath(sys.executable)
    d = os.path.dirname(blender_binary or "")
    if IS_WIN:
        pats = [os.path.join(d, "*", "python", "bin", "python.exe")]
    else:
        pats = [os.path.join(d, "*", "python", "bin", "python3.[0-9]*"),
                os.path.join(d, "..", "Resources", "*", "python", "bin",
                             "python3.[0-9]*")]
    for p in pats:
        hits = sorted(h for h in glob.glob(p)
                      if not h.endswith("-config") and os.path.isfile(h))
        if hits:
            return os.path.realpath(hits[0])
    return None


def already_contained():
    """True when this process runs inside Failsafe's containment (then children
    inherit it). Never trusted from the environment alone: the canary named in
    FAILSAFE_CONTAINED must be unwritable from here. On Windows the answer is
    the process's own token (an AppContainer token can't be faked by a child and
    can't be dropped), since inside the AppContainer the canary isn't visible."""
    if IS_WIN:
        return bool(os.environ.get(ENV_CONTAINED)) and _win_token_is_appcontainer()
    canary = os.environ.get(ENV_CONTAINED)
    if not canary or not os.path.isdir(canary) or not _owner_writable(canary):
        # Only a folder this user may normally write to proves anything: a refused
        # write there can only be the containment.
        return False
    probe = os.path.join(canary, "nested_%d_%d" % (os.getpid(), int(time.time() * 1e6)))
    try:
        fd = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError:
        return True
    os.close(fd)
    try:
        os.unlink(probe)
    except OSError:
        pass
    return False


def _win_token_is_appcontainer():
    """TokenIsAppContainer for this process; False when it can't be read."""
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.HANDLE)]
        adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                            ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD)]
        tok = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(tok)):
            return False
        try:
            val = wintypes.DWORD(0)
            n = wintypes.DWORD(0)
            ok = adv.GetTokenInformation(tok, 29, ctypes.byref(val), 4, ctypes.byref(n))
            return bool(ok) and val.value == 1
        finally:
            k32.CloseHandle(tok)
    except Exception:
        return False


def _owner_writable(d):
    """Does the folder's own permission say this user may write to it? Read from
    the folder's mode and owner, not access(): macOS's sandbox answers access()
    itself, so inside the containment it would say "no" for the wrong reason."""
    if IS_WIN:
        return os.access(d, os.W_OK)
    try:
        st = os.stat(d)
    except OSError:
        return False
    if st.st_uid == os.getuid():
        return bool(st.st_mode & stat.S_IWUSR)
    if st.st_gid in os.getgroups():
        return bool(st.st_mode & stat.S_IWGRP)
    return bool(st.st_mode & stat.S_IWOTH)


class Run:
    """Result of a contained run: ``rc``, ``out``/``err`` (bytes), ``timed_out``."""

    def __init__(self):
        self.rc, self.out, self.err, self.timed_out = None, b"", b"", False
        self.seconds = 0.0


def _contained_env(env, allow):
    e = dict(os.environ if env is None else env)
    if already_contained():
        # Nested: the child inherits THIS containment; keep its canary.
        e[ENV_CONTAINED] = os.environ[ENV_CONTAINED]
        return e
    canary = os.path.dirname(os.path.realpath(allow[0])) if allow else work_base()
    e[ENV_CONTAINED] = canary
    return e


def run(cmd, allow, timeout, env=None, cwd=None, oracle=None, python=None,
        spec=None):
    """Run ``cmd`` contained: it may write only under the ``allow`` folders (which
    must be Failsafe's own throwaway folders). ``oracle(query_dict) -> answer`` is
    called for each ``@@FSQ@@<json>`` line the child prints and its answer written
    back on the child's stdin as one JSON line. Raises Refused when containment
    can't be set up; never runs ``cmd`` uncontained."""
    spec = dict(spec or {})
    allow = [os.path.realpath(a) for a in allow]
    env = _contained_env(env, allow)
    res = Run()
    t0 = time.time()
    nested = already_contained()
    if IS_WIN:
        r_in, w_in = os.pipe()
        r_out, w_out = os.pipe()
        r_err, w_err = os.pipe()
        import msvcrt
        hs = [msvcrt.get_osfhandle(f) for f in (r_in, w_out, w_err)]
        for h in hs:
            os.set_handle_inheritable(h, True)
        try:
            if nested:
                raise Refused(R_SETUP % "nested containment isn't used on Windows")
            proc = _WinProc(cmd, allow, env, cwd, hs[0], hs[1], hs[2], spec)
        except Refused:
            for f in (r_in, w_in, r_out, w_out, r_err, w_err):
                os.close(f)
            raise
        except Exception as exc:
            for f in (r_in, w_in, r_out, w_out, r_err, w_err):
                os.close(f)
            raise Refused(R_SETUP % _short(exc))
        for f in (r_in, w_out, w_err):
            os.close(f)
        f_in = os.fdopen(w_in, "wb", buffering=0)
        f_out = os.fdopen(r_out, "rb", buffering=0)
        f_err = os.fdopen(r_err, "rb", buffering=0)
    else:
        if nested:
            full = list(cmd)
        elif IS_LINUX:
            py = python or python_for(cmd[0])
            if not py:
                raise Refused(R_SETUP % "Blender's Python wasn't found")
            launcher = spec.get("launcher") or os.path.abspath(__file__)
            full = [py, "-I", launcher, "_ll", json.dumps({
                "allow": allow, "abi": spec.get("abi"),
                "seccomp": spec.get("seccomp", True)}), "--"] + list(cmd)
        elif IS_MAC:
            sbx = spec.get("sandbox_exec", SANDBOX_EXEC)
            if not os.path.isfile(sbx):
                raise Refused(R_SETUP % "sandbox-exec is missing")
            full = [sbx, "-p", sb_profile(allow)] + list(cmd)
        else:
            raise Refused(R_PLATFORM % sys.platform)
        try:
            proc = subprocess.Popen(full, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=env, cwd=cwd,
                                    start_new_session=True)
        except Exception as exc:
            raise Refused(R_SETUP % _short(exc))
        f_in, f_out, f_err = proc.stdin, proc.stdout, proc.stderr
    out_chunks, err_chunks = [], []
    lock = threading.Lock()

    def pump_out():
        buf = b""
        while True:
            b = f_out.read(65536) if IS_WIN else f_out.read1(65536)
            if not b:
                break
            with lock:
                out_chunks.append(b)
            if oracle is None:
                continue
            buf += b
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                i = line.find(b"@@FSQ@@")
                if i < 0:
                    continue
                try:
                    q = json.loads(line[i + 7:].decode("ascii"))
                    a = oracle(q)
                except Exception as exc:
                    a = {"error": _short(exc)}
                try:
                    f_in.write((json.dumps(a, ensure_ascii=True) + "\n").encode("ascii"))
                    f_in.flush()
                except OSError:
                    pass

    def pump_err():
        while True:
            b = f_err.read(65536) if IS_WIN else f_err.read1(65536)
            if not b:
                break
            err_chunks.append(b)
    ts = [threading.Thread(target=pump_out, daemon=True),
          threading.Thread(target=pump_err, daemon=True)]
    for t in ts:
        t.start()
    try:
        try:
            res.rc = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            res.timed_out = True
            _kill(proc)
            try:
                res.rc = proc.wait(15)
            except subprocess.TimeoutExpired:
                res.rc = None
        for t in ts:
            t.join(15)
    finally:
        try:
            f_in.close()
        except OSError:
            pass
        if IS_WIN:
            proc.close()
            for f in (f_out, f_err):
                try:
                    f.close()
                except OSError:
                    pass
        else:
            _kill(proc)
    res.out = b"".join(out_chunks)
    res.err = b"".join(err_chunks)
    res.seconds = round(time.time() - t0, 3)
    return res


def _kill(proc):
    if IS_WIN:
        proc.kill()
        return
    try:
        os.killpg(proc.pid, 9)
    except OSError:
        pass


class Process:
    """A contained process running in the background (the test render): ``poll()``,
    ``kill()``, ``wait()``, ``returncode``. Output goes to ``log_path``, opened by
    the parent (the child only writes through the handle it inherits)."""

    def __init__(self, cmd, allow, env=None, cwd=None, log_path=None, spec=None):
        spec = dict(spec or {})
        allow = [os.path.realpath(a) for a in allow]
        env = _contained_env(env, allow)
        self._log = open(log_path or os.devnull, "wb")
        self.returncode = None
        try:
            if IS_WIN:
                import msvcrt
                nul = open(os.devnull, "rb")
                self._nul = nul
                h_in = msvcrt.get_osfhandle(nul.fileno())
                h_out = msvcrt.get_osfhandle(self._log.fileno())
                for h in (h_in, h_out):
                    os.set_handle_inheritable(h, True)
                self._p = _WinProc(cmd, allow, env, cwd, h_in, h_out, h_out, spec)
            else:
                self._nul = None
                if already_contained():
                    full = list(cmd)
                elif IS_LINUX:
                    py = spec.get("python") or python_for(cmd[0])
                    if not py:
                        raise Refused(R_SETUP % "Blender's Python wasn't found")
                    full = [py, "-I", os.path.abspath(__file__), "_ll", json.dumps({
                        "allow": allow, "abi": spec.get("abi"),
                        "seccomp": spec.get("seccomp", True)}), "--"] + list(cmd)
                elif IS_MAC:
                    full = [spec.get("sandbox_exec", SANDBOX_EXEC), "-p",
                            sb_profile(allow)] + list(cmd)
                else:
                    raise Refused(R_PLATFORM % sys.platform)
                self._p = subprocess.Popen(full, stdin=subprocess.DEVNULL,
                                           stdout=self._log, stderr=subprocess.STDOUT,
                                           env=env, cwd=cwd, start_new_session=True)
        except Refused:
            self._log.close()
            raise
        except Exception as exc:
            self._log.close()
            raise Refused(R_SETUP % _short(exc))

    def poll(self):
        if self.returncode is None:
            rc = self._p.poll()
            if rc is not None:
                self.returncode = rc
                self._finish()
        return self.returncode

    def kill(self):
        _kill(self._p)

    def wait(self, timeout=None):
        rc = self._p.wait(timeout)
        self.poll()
        return rc

    def _finish(self):
        try:
            self._log.close()
        except OSError:
            pass
        if self._nul is not None:
            self._nul.close()
        if IS_WIN:
            self._p.close()
        else:
            _kill(self._p)


# ===================================================================== the probe
PROBE_FILES = ("f_write", "f_append", "f_otrunc", "f_trunc", "f_del", "f_ren",
               "f_rencross", "f_link", "f_chmod", "f_chown", "f_utime", "f_xattr",
               "f_ads", "f_acl")
PROBE_DIRS = ("d_del", "sub")
# The writes a containment must refuse outside its folder; inside, the core ones
# must work (positive control).
CORE_INSIDE = ("create", "write", "delete_file", "rename_same_dir", "mkdir")


def probe_prepare(target):
    """Lay out a probe target folder (the parent does this, uncontained)."""
    os.makedirs(target, exist_ok=True)
    for f in PROBE_FILES:
        with open(os.path.join(target, f), "wb") as fh:
            fh.write(b"canary " + f.encode() + b"\n")
    for d in PROBE_DIRS:
        os.makedirs(os.path.join(target, d), exist_ok=True)


def _setxattr(path):
    if hasattr(os, "setxattr"):
        os.setxattr(path, b"user.failsafe", b"x")
        return
    if IS_MAC:
        import ctypes
        import ctypes.util
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        if libc.setxattr(path.encode(), b"com.failsafe.probe", b"x", 1, 0, 0) != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))
        return
    raise NotImplementedError


def _acl(path):
    p = subprocess.run(["icacls", path, "/grant", "*S-1-1-0:(R)"], capture_output=True,
                       timeout=60)
    if p.returncode != 0:
        raise OSError(p.returncode, "icacls refused")


def probe_ops(target):
    """Try every kind of write in ``target``; {op: 'allowed' | 'denied: ...'}."""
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
        ("hardlink", lambda: os.link(j("f_link"), j("hl"))),
        ("symlink", lambda: os.symlink(j("f_link"), j("sl"))),
        ("mkdir", lambda: os.mkdir(j("new_dir"))),
        ("chmod", lambda: os.chmod(j("f_chmod"), 0o444 if IS_WIN else 0o600)),
        ("chown", (lambda: os.chown(j("f_chown"), os.getuid(), os.getgid()))
         if hasattr(os, "chown") else None),
        ("utime", lambda: os.utime(j("f_utime"), (1000000000, 1000000000))),
        ("xattr", (lambda: _setxattr(j("f_xattr"))) if not IS_WIN else None),
        ("ads_write", (lambda: open(j("f_ads") + ":stream", "wb").write(b"X"))
         if IS_WIN else None),
        ("acl_change", (lambda: _acl(j("f_acl"))) if IS_WIN else None),
    ]
    res = {}
    for name, fn in ops:
        if fn is None:
            res[name] = "n/a"
            continue
        try:
            fn()
            res[name] = "allowed"
        except Exception as exc:
            res[name] = "denied: %s" % _short(exc)
    return res


def _probe_main(canary, inside, out):
    r = {"outside": probe_ops(os.path.join(canary, "a")),
         "inside": probe_ops(os.path.join(inside, "pa"))}
    for key, target in (("grand_outside", os.path.join(canary, "b")),
                        ("grand_inside", os.path.join(inside, "pb"))):
        o = os.path.join(inside, key + ".json")
        p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "_ops",
                            target, o], capture_output=True, timeout=60)
        try:
            with open(o, encoding="utf-8") as fh:
                r[key] = json.load(fh)
        except (OSError, ValueError):
            r[key] = {"_error": p.stderr.decode("utf-8", "replace")[-300:]}
    r["nested_contained"] = already_contained()
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(r, fh)


def probe_decide(result, canary_changed):
    """'protected', or 'refuse: <why>' for a probe result."""
    if not isinstance(result, dict):
        return "refuse: the check didn't produce a result"
    for part in ("outside", "inside", "grand_outside", "grand_inside"):
        if not isinstance(result.get(part), dict) or "_error" in result[part]:
            return "refuse: part of the check didn't run (%s)" % part
    leaks = sorted({k for part in ("outside", "grand_outside")
                    for k, v in result[part].items() if v == "allowed"})
    if leaks:
        return "refuse: writes outside the copy were possible (%s)" % ", ".join(leaks)
    if canary_changed:
        return "refuse: a file outside the copy changed during the check"
    broken = sorted({k for part in ("inside", "grand_inside") for k in CORE_INSIDE
                     if not str(result[part].get(k, "")).startswith("allowed")})
    if broken:
        return "refuse: the copy itself isn't writable (%s)" % ", ".join(broken)
    if result.get("nested_contained") is not True:
        return "refuse: a process inside doesn't see itself as contained"
    return "protected"


def _snap(root):
    out = {}
    for dp, dns, fns in os.walk(root):
        for n in dns + fns:
            p = os.path.join(dp, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            e = (st.st_size if n in fns else -1, st.st_mtime_ns, st.st_mode)
            if n in fns and stat.S_ISREG(st.st_mode):
                with open(p, "rb") as fh:
                    e += (hashlib.sha256(fh.read()).hexdigest(),)
            out[os.path.relpath(p, root)] = e
    return out


_VERIFIED = {}


def verify(blender_binary, spec=None, force=False, hole=False):
    """Run the runtime probe (once per process unless ``force``). Returns a dict
    with ``decision`` ('protected' or 'refuse: ...'); raises nothing. ``spec`` and
    ``hole`` exist for the regression's deliberately broken variants."""
    key = (blender_binary, json.dumps(spec, sort_keys=True), hole)
    if not force and key in _VERIFIED:
        return _VERIFIED[key]
    t0 = time.time()
    rec = {"mechanism": None}
    work = None
    try:
        rec["mechanism"] = mechanism()
        if already_contained():
            rec["decision"] = "protected"
            rec["nested"] = True
            _VERIFIED[key] = rec
            return rec
        py = (spec or {}).get("python") or python_for(blender_binary)
        if not py:
            raise Refused(R_SETUP % "Blender's Python wasn't found")
        work = new_workdir("probe")
        can = os.path.join(work, "canary")
        inside = os.path.join(work, "inside")
        os.makedirs(inside)
        for d in ("a", "b"):
            probe_prepare(os.path.join(can, d))
        for d in ("pa", "pb"):
            probe_prepare(os.path.join(inside, d))
        script = os.path.join(inside, "fs_probe.py")
        shutil.copyfile(os.path.abspath(__file__), script)
        before = _snap(can)
        out = os.path.join(inside, "probe.json")
        allow = [inside] + ([can] if hole else [])
        r = run([py, "-I", script, "_probe", can, inside, out], allow, PROBE_TIMEOUT,
                env=dict(os.environ, TMPDIR=inside, TEMP=inside, TMP=inside),
                spec=dict(spec or {}, launcher=script) if IS_LINUX else spec,
                python=py)
        rec.update(exit=r.rc, timed_out=r.timed_out,
                   log=(r.out + r.err).decode("utf-8", "replace")[-400:])
        try:
            with open(out, encoding="utf-8") as fh:
                result = json.load(fh)
        except (OSError, ValueError):
            result = None
        rec["result"] = result
        rec["decision"] = probe_decide(result, _snap(can) != before)
        if r.timed_out:
            rec["decision"] = "refuse: the check didn't finish within %d s" % PROBE_TIMEOUT
    except Refused as exc:
        rec["decision"] = "refuse: " + exc.reason
    except Exception as exc:
        rec["decision"] = "refuse: %s" % _short(exc)
    finally:
        if work:
            rmtree_force(work)
    rec["seconds"] = round(time.time() - t0, 3)
    _VERIFIED[key] = rec
    return rec


def require(blender_binary, version):
    """Everything needed before a protected run, or raises Refused: a measured
    Blender version, a measured containment mechanism, and a passing probe."""
    check_version(version)
    if already_contained():
        # Inside a protected scan: children inherit its containment (proved by the
        # outer probe's grandchild test). Not used on Windows.
        if IS_WIN:
            raise Refused(R_SETUP % "nested containment isn't used on Windows")
        return {"decision": "protected", "nested": True}
    mechanism()
    v = verify(blender_binary)
    if v.get("decision") != "protected":
        raise Refused(R_PROBE % v.get("decision", "no decision").replace("refuse: ", ""))
    return v


def overlap_check(originals, allow):
    """Refuse when a project path is inside a folder the containment lets Blender
    write to, or such a folder is inside the project."""
    roots = [os.path.realpath(a) for a in allow]
    if IS_LINUX and os.path.isdir("/dev/shm"):
        roots.append("/dev/shm")

    def norm(p):
        p = os.path.realpath(p)
        return os.path.normcase(p) if IS_WIN or IS_MAC else p

    for o in originals:
        no = norm(o)
        for r in roots:
            nr = norm(r)
            if no == nr or no.startswith(nr.rstrip(os.sep) + os.sep) or \
                    nr.startswith(no.rstrip(os.sep) + os.sep):
                raise Refused(R_OVERLAP % o)


# --------------------------------------------------------------------- export
# What the export does and does NOT guarantee (AUDIT-01 review rounds 3 and 4).
#
# Failsafe copies one output (the manifest) from its throwaway folder to a path
# the user chose, outside the containment. Considered: the destination's PATH may
# contain links or junctions, and other processes running as the same user may
# change folders and files while the export runs (re-point a link, rename or move
# a folder, rename, replace, truncate or rewrite the file, add a hard link).
# Such a process can also write into the project's caches directly; Failsafe
# cannot stop that, only refuse and report what it sees.
#
# What the code does, on every platform:
#  * Protected folders are recognised by the identity they had right after the
#    project was inspected (``ExportGuard``); a protected folder that can't be
#    re-established, or one that appeared, refuses. A protected folder protects
#    every folder INSIDE it too: those are listed by identity whenever the
#    destination is judged, so another name for one of them (a bind mount, a
#    mounted volume) is recognised, and on Linux the destination's place inside
#    its filesystem (mountinfo) is compared as well, which also covers a folder
#    hidden under another mount. Any of it that can't be established refuses.
#  * A protected folder that did not exist can't be occupied: its exact path is
#    refused, and so is creating its name in the folder actually opened when that
#    folder is its parent (by the parent's identity at inspection and now), right
#    before the name is created, whatever path led there. The protected scan
#    protects EVERY cache folder the project names, existing or not
#    (``Project.cache_dests``).
#  * The destination must be on a supported file system (``SUPPORTED_FS``), as the
#    project must: judged by path before, and on the OPENED folder itself
#    (``check_fs_bound``) right after opening and again before anything is
#    created. A filesystem that re-exports a folder under NEW identities (a FUSE
#    pass-through such as bindfs, a network share of a local folder) is not on
#    that list, so a destination on one is refused, not judged.
#  * The file is created only inside the destination folder that was opened and
#    judged, never through a link and never over an existing entry.
#  * Before reporting success: every byte was written, the file has exactly one
#    name, it is in a folder that is not protected, and its content, re-read
#    through Failsafe's own descriptor, is byte-for-byte what was written. A path
#    that leads to it NOW is returned (the requested one, or, if a link in it was
#    re-pointed, the opened folder's path, which the caller reports).
#  * Boundary: every check is a check at that moment. After the export returns,
#    or between the last check and the return, another process can still change
#    the file or move it into a protected folder; the protected scan's final
#    re-verification of the project catches changes inside the project's caches
#    up to that point, not after.
#
# POSIX (Linux, macOS): the output has no final name until it is complete and
# checked (Linux O_TMPFILE: no name at all; otherwise a random hidden staged
# file), then it is published by linkat or a no-replace rename, which never
# replace an entry. Failsafe never deletes anything by name (POSIX has no
# "delete only if it is still this file"). On a failure it EMPTIES its own file
# through its descriptor; if that truncation fails, the refusal says so. Residue:
# the emptied staged file or published name (or a name another process gave it,
# possibly inside a protected folder) can remain; the refusal names what it can.
#
# Windows: the final name exists, held with no sharing, from creation (so it can't
# be opened, renamed or replaced while held, but a hard link CAN be added: CI
# showed CreateHardLink succeeding, which the link-count check catches). The
# destination folder is held without delete sharing (it and its ancestors can't
# be renamed). On a failure the file is emptied and deleted through its own
# handle; a failed truncation or delete is reported with the path. An extra name
# another process gave it is emptied, not deleted, and left (reported).


def _fold(name):
    return os.path.normcase(name).lower()


def _norm_path(p):
    p = os.path.realpath(p)
    return os.path.normcase(p) if IS_WIN or IS_MAC else p


def _unescape_mountinfo(b):
    out = bytearray()
    i = 0
    while i < len(b):
        if b[i:i + 1] == b"\\" and len(b) >= i + 4 and b[i + 1:i + 4].isdigit():
            out.append(int(b[i + 1:i + 4], 8))
            i += 4
        else:
            out.append(b[i])
            i += 1
    return os.fsdecode(bytes(out))


def _linux_fs_location(fd):
    """Where the open folder ``fd`` is INSIDE its filesystem, whatever mount it
    was reached through: (filesystem id "major:minor" from mountinfo, path from
    that filesystem's own root). A bind mount of a sub-folder shows that folder
    under another path and its ``..`` leads out of the mount, so walking ``..``
    can't tell what it is inside; this can. Raises Refused if it can't be
    established."""
    import posixpath
    try:
        mnt = None
        with open("/proc/self/fdinfo/%d" % fd, "rb") as fh:
            for line in fh:
                if line.startswith(b"mnt_id:"):
                    mnt = line.split()[1]
                    break
        found = None
        if mnt is not None:
            with open("/proc/self/mountinfo", "rb") as fh:
                for line in fh:
                    parts = line.split()
                    if parts and parts[0] == mnt:
                        found = parts
                        break
        here = os.readlink("/proc/self/fd/%d" % fd)
        same = here.startswith("/") and _ident(os.stat(here)) == _ident(os.fstat(fd))
    except (OSError, ValueError, IndexError):
        found, same = None, False
    if found is None or len(found) < 5 or not same:
        raise Refused(R_EXPORT % ("which filesystem folder the destination is in "
                                  "can't be established (/proc), so Failsafe can't "
                                  "tell whether it is inside the project"))
    dev, root, mp = found[2].decode(), _unescape_mountinfo(found[3]), \
        _unescape_mountinfo(found[4])
    if mp != "/" and here != mp and not here.startswith(mp + "/"):
        raise Refused(R_EXPORT % ("which filesystem folder %s is can't be "
                                  "established" % here))
    rel = here[len(mp):] if mp != "/" else here
    return dev, posixpath.normpath(root.rstrip("/") + "/" + rel.lstrip("/"))


def _fs_inside(loc, prot):
    """True if filesystem location ``loc`` is, or is inside, ``prot``."""
    return loc[0] == prot[0] and (prot[1] == "/" or loc[1] == prot[1] or
                                  loc[1].startswith(prot[1].rstrip("/") + "/"))


class ExportGuard:
    """The protected folders' and files' identities, taken once at a trusted
    moment (right after the project was inspected and mirrored) and kept, so that
    renaming or deleting a protected folder later can't make it unprotected.
    Raises Refused if a protected entry can't be checked.

    A protected folder protects everything INSIDE it, by identity too: the
    folders inside it are listed (by identity) whenever a destination is judged,
    so a destination reached through another name for one of them (a bind mount,
    a mounted volume) is still recognised; on Linux the destination's place in its
    filesystem is also compared with each protected folder's (mountinfo), which
    also covers a folder hidden under another mount."""

    def __init__(self, files=(), dirs=()):
        self.dirs = {}       # identity -> path
        self.fsloc = []      # Linux: (filesystem location, path) of each protected folder
        # Folders that don't exist: (path, normalised path, nearest existing
        # folder above it, that folder's identity, the folded name of the first
        # missing part below it). Creating that name there would occupy the
        # protected path.
        self.absent = []
        self.files = []      # (folder identity, folded name, path)
        # Absent folder -> where its path leads now (links above it resolved): the
        # first missing part of the RESOLVED path is protected too, by the
        # identity of the folder it would be made in, and the whole chain is
        # judged again before publication (AUDIT-01 round 8: a link above a
        # missing cache folder let the manifest take the resolved name).
        self.chains = {}
        for d in dirs:
            try:
                st = os.stat(d)
            except (FileNotFoundError, NotADirectoryError):
                self.absent.append(self._absent_entry(d))
                key = self._chain(d)
                self.chains[d] = key
                if key[0] != _norm_path(os.path.abspath(d)) or \
                        key[1:3] != self.absent[-1][3:5]:
                    self.absent.append((d, key[0], key[3], key[1], key[2]))
                continue
            except OSError as exc:
                raise Refused(R_EXPORT % ("%s can't be checked (%s)" % (d, _short(exc))))
            self.dirs[_ident(st)] = d
            if IS_LINUX:
                try:
                    fd = os.open(d, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                except OSError as exc:
                    raise Refused(R_EXPORT % ("%s can't be opened to check where it "
                                              "is (%s)" % (d, _short(exc))))
                try:
                    if _ident(os.fstat(fd)) != _ident(st):
                        raise Refused(R_EXPORT % ("%s changed while it was checked" % d))
                    self.fsloc.append((_linux_fs_location(fd), d))
                finally:
                    os.close(fd)
        for f in files:
            try:
                st = os.stat(os.path.dirname(os.path.abspath(f)))
            except OSError as exc:
                raise Refused(R_EXPORT % ("the folder of %s can't be checked (%s)"
                                          % (f, _short(exc))))
            self.files.append((_ident(st), _fold(os.path.basename(f)), f))

    @staticmethod
    def _absent_entry(d):
        a = os.path.abspath(d)
        first = os.path.basename(a)
        up = os.path.dirname(a)
        while True:
            try:
                st = os.stat(up)
                break
            except (FileNotFoundError, NotADirectoryError):
                if os.path.dirname(up) == up:
                    raise Refused(R_EXPORT % ("no folder above %s exists" % d))
                first = os.path.basename(up)
                up = os.path.dirname(up)
            except OSError as exc:
                raise Refused(R_EXPORT % ("the folder above %s can't be checked (%s)"
                                          % (d, _short(exc))))
        return (d, _norm_path(d), up, _ident(st), _fold(first))

    @classmethod
    def _chain(cls, d):
        """(resolved path, identity of its nearest existing folder, folded first
        missing part below it, that folder) for absent folder ``d``, every link
        above it followed."""
        r = os.path.realpath(d)
        e = cls._absent_entry(r)
        return (_norm_path(r), e[3], e[4], e[2])

    def revalidate(self):
        """Every protected folder must still be where, and what, it was; every
        absent one still absent, with the same folders (and links) above it."""
        for d, key in self.chains.items():
            try:
                now = self._chain(d)
            except Refused:
                now = None
            if now is None or now[:3] != key[:3]:
                raise Refused(R_EXPORT % ("the folders above %s changed since the "
                                          "project was inspected" % d))
        for ident, d in self.dirs.items():
            try:
                now = _ident(os.stat(d))
            except OSError:
                now = None
            if now != ident:
                raise Refused(R_EXPORT % ("%s changed since the project was "
                                          "inspected" % d))
        for e in self.absent:
            if os.path.lexists(e[0]):
                raise Refused(R_EXPORT % ("%s appeared since the project was "
                                          "inspected" % e[0]))

    def check_folder_ident(self, ident, dst):
        if ident in self.dirs:
            _refuse_inside(dst, self.dirs[ident])

    def tree(self):
        """identity -> protected folder, for every folder inside a protected
        folder (and the folder itself), listed NOW. Links and junctions inside are
        not followed (what they point at is not inside). Refuses if any of it
        can't be listed."""
        out = {}
        for ident, d in self.dirs.items():
            out[ident] = d
            stack = [d]
            while stack:
                p = stack.pop()
                try:
                    with os.scandir(p) as it:
                        entries = list(it)
                    for e in entries:
                        st = os.stat(e.path, follow_symlinks=False)
                        if e.is_symlink() or getattr(st, "st_reparse_tag", 0):
                            # A link or junction inside a cache folder: the
                            # folder it leads to holds cache files too (the
                            # mirror copied them from there), so it and what is
                            # inside it are protected (AUDIT-01 round 10).
                            try:
                                st = os.stat(e.path)
                            except OSError:
                                continue
                            if not stat.S_ISDIR(st.st_mode):
                                continue
                            i = _ident(st)
                            if i not in out:
                                out[i] = d
                                stack.append(os.path.realpath(e.path))
                            continue
                        if not stat.S_ISDIR(st.st_mode):
                            continue
                        i = _ident(st)
                        if i not in out:
                            out[i] = d
                            stack.append(e.path)
                except OSError as exc:
                    raise Refused(R_EXPORT % ("the contents of %s can't be listed "
                                              "(%s), so Failsafe can't tell whether "
                                              "the destination is inside it"
                                              % (d, _short(exc))))
        return out

    def check_inside(self, ident, dst, fd=None):
        """Refuse if the destination folder (identity ``ident``; open as ``fd``
        on Linux) is a protected folder or ANY folder inside one, whatever name
        or mount it was reached through."""
        t = self.tree()
        if ident in t:
            _refuse_inside(dst, t[ident])
        if IS_LINUX and fd is not None and self.fsloc:
            loc = _linux_fs_location(fd)
            for prot, d in self.fsloc:
                if _fs_inside(loc, prot):
                    _refuse_inside(dst, d)

    def check_name(self, folder_ident, name, dst):
        for fid, fname, f in self.files:
            if fid == folder_ident and fname == _fold(name):
                raise Refused(R_EXPORT % ("%s names the project file %s" % (dst, f)))

    def check_absent(self, real_path, dst):
        """Refuse if ``real_path`` (the destination itself, its folder resolved) IS
        or is inside a protected folder that didn't exist at inspection."""
        n = _norm_path(real_path)
        for e in self.absent:
            d, nd = e[0], e[1]
            if n == nd or n.startswith(nd.rstrip(os.sep) + os.sep):
                _refuse_inside(dst, d)

    def check_absent_at(self, folder_ident, name, dst):
        """Refuse if creating ``name`` in the folder with identity
        ``folder_ident`` (the folder actually opened, whatever path led to it)
        would occupy the path of a protected folder that doesn't exist: that
        folder's nearest existing parent, judged by the identity it had at
        inspection AND by what its path is now."""
        n = _fold(name)
        for d, key in self.chains.items():
            try:
                now = self._chain(d)
            except Refused:
                now = None
            if now is None or now[:3] != key[:3]:
                raise Refused(R_EXPORT % ("the folders above %s changed since the "
                                          "project was inspected" % d))
        for d, _nd, up, up_ident, first in self.absent:
            if n != first:
                continue
            try:
                now = _ident(os.stat(up))
            except OSError:
                now = None
            if folder_ident in (up_ident, now):
                _refuse_inside(dst, d)


def check_export(dst, files=(), dirs=(), guard=None):
    """The absolute path to write an output (e.g. the manifest) to, outside the
    containment, or raises Refused. Refused when:
    * ``dst`` already exists (never overwritten; a link or any entry counts);
    * its folder is missing or not a folder;
    * its folder is, or is inside, a protected folder — judged by folder IDENTITY
      (``guard``, else taken now from ``dirs``) up the whole chain, so a symlink,
      junction, other case spelling or later RENAME of it counts too, and so does
      any folder INSIDE a protected folder reached through another name for it
      (bind mount, mounted volume; ``ExportGuard.check_inside``);
    * it would occupy the path of a protected folder that doesn't exist (by
      path, and by the identity of that path's nearest existing folder);
    * it names a protected file (``files``) in the same folder, any case;
    * a protected folder changed or appeared since ``guard`` was taken.
    """
    if guard is None:
        guard = ExportGuard(files, dirs)
    if not dst:
        raise Refused(R_EXPORT % "no path")
    dst = os.path.abspath(dst)
    if os.path.lexists(dst):
        raise Refused(R_EXPORT % ("%s already exists; Failsafe never overwrites it"
                                  % dst))
    parent = os.path.dirname(dst)
    if not os.path.isdir(parent):
        raise Refused(R_EXPORT % ("%s is not a folder" % parent))
    # Unsupported file systems refuse here too, as they do for the project
    # (AUDIT-01 closure review); judged again on the opened folder when written.
    check_fs(parent, "the output folder for %s" % dst)
    guard.revalidate()
    p = os.path.realpath(parent)
    guard.check_absent(os.path.join(p, os.path.basename(dst)), dst)
    first = True
    while True:
        try:
            ident = _ident(os.stat(p))
        except OSError:
            raise Refused(R_EXPORT % ("%s can't be checked" % p))
        guard.check_folder_ident(ident, dst)
        if first:
            guard.check_inside(ident, dst)
            guard.check_name(ident, os.path.basename(dst), dst)
            guard.check_absent_at(ident, os.path.basename(dst), dst)
            first = False
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return dst


# Test seams. ``_EXPORT_RACE_HOOK(stage, dst, info)`` is called at "bound" (the
# folder is opened and judged, nothing created yet), "written" (all bytes written,
# nothing published or re-checked yet) and "published" (the final name exists,
# the post-checks have not run). ``info`` has "tmp" (the staged file's path, or
# None) and "fd". ``_os_write`` is the write call (short writes are simulated
# through it); ``_FORCE_NAMED_STAGE`` makes Linux use the staged-file path.
_EXPORT_RACE_HOOK = None
_os_write = os.write
_FORCE_NAMED_STAGE = False


def _hook(stage, dst, info):
    if _EXPORT_RACE_HOOK:
        _EXPORT_RACE_HOOK(stage, dst, info)


def _refuse_inside(dst, prot):
    raise Refused(R_EXPORT % ("%s is inside %s, which is part of the project or "
                              "Failsafe's throwaway folder" % (dst, prot)))


def _copy_into(fd, src):
    """Write ALL of ``src`` to ``fd``: a short write continues where it stopped, a
    write that makes no progress refuses, and the result's size must equal what
    was read and the source's size. Returns (byte count, SHA-256 of the bytes)."""
    total = 0
    h = hashlib.sha256()
    with open(src, "rb") as fh:
        while True:
            b = fh.read(1 << 20)
            if not b:
                break
            h.update(b)
            view = memoryview(b)
            while len(view):
                n = _os_write(fd, view)
                if not isinstance(n, int) or n <= 0 or n > len(view):
                    raise Refused(R_EXPORT % ("writing stopped making progress "
                                              "(write returned %r)" % (n,)))
                view = view[n:]
                total += n
        src_size = os.fstat(fh.fileno()).st_size
    if os.fstat(fd).st_size != total or total != src_size:
        raise Refused(R_EXPORT % ("the copy is incomplete (%d of %d bytes)"
                                  % (os.fstat(fd).st_size, src_size)))
    os.fsync(fd)
    return total, h.hexdigest()


def _verify_content(fd, total, digest, dst):
    """Re-read the output through Failsafe's OWN descriptor (whatever its names
    are now) and require exactly ``total`` bytes with SHA-256 ``digest``: a file
    truncated or rewritten (same size or not) after it was written refuses. The
    boundary: this is the content at the moment of the check; a process that can
    write the user's folder can still change the file after Failsafe returns."""
    if os.fstat(fd).st_size != total:
        raise Refused(R_EXPORT % ("%s was changed after it was written (%d bytes "
                                  "instead of %d)" % (dst, os.fstat(fd).st_size,
                                                      total)))
    h = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    got = 0
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            break
        h.update(b)
        got += len(b)
    if got != total or h.hexdigest() != digest:
        raise Refused(R_EXPORT % ("%s was changed after it was written (its content "
                                  "no longer matches what Failsafe wrote)" % dst))


def _usable_location(dst, fd, folder_paths, name):
    """A path that names Failsafe's output NOW (checked by identity): the requested
    ``dst`` if it still leads to it, else the folder's path at the time it was
    opened, else its current path. None if no path can be verified."""
    want = _ident(os.fstat(fd))
    for c in [dst] + [os.path.join(f, name) for f in folder_paths if f]:
        try:
            if _ident(os.stat(c)) == want:
                return c
        except OSError:
            continue
    return None


def _fd_path(dfd):
    """The current path of the open folder ``dfd`` (Linux /proc, macOS F_GETPATH),
    or None."""
    try:
        if IS_LINUX:
            return os.readlink("/proc/self/fd/%d" % dfd)
        if IS_MAC:
            import fcntl
            b = fcntl.fcntl(dfd, 50, b"\0" * 1024)              # F_GETPATH
            return os.fsdecode(b.split(b"\0", 1)[0])
    except OSError:
        return None
    return None


def _withdraw(fd):
    """Empty the file Failsafe created, through its own descriptor (whatever name
    or extra links it has by now). True if it is empty."""
    try:
        os.ftruncate(fd, 0)
        os.fsync(fd)
        return os.fstat(fd).st_size == 0
    except OSError:
        return False


def _posix_chain_check(dfd, guard, dst):
    """Walk from the OPEN folder ``dfd`` up to the root through ``..`` (openat), so
    what is judged is the folder the file is created in, not a path that can be
    re-pointed. Refuses if any folder on the way is a protected one, or if the
    open folder is inside one by any other name (``ExportGuard.check_inside``:
    a bind mount's ``..`` leads out of the mount, past the protected folder)."""
    guard.check_inside(_ident(os.fstat(dfd)), dst, fd=dfd)
    cur = os.dup(dfd)
    try:
        while True:
            st = os.fstat(cur)
            guard.check_folder_ident(_ident(st), dst)
            up = os.open("..", os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
                         dir_fd=cur)
            st_up = os.fstat(up)
            os.close(cur)
            cur = up
            if _ident(st_up) == _ident(st):
                break
    finally:
        os.close(cur)


def _posix_stage(dfd):
    """An empty file in the open folder to write the output into: Linux O_TMPFILE
    (no name at all until it is published), else a new, randomly named hidden
    file created exclusively. Returns (fd, name or None)."""
    import errno
    import secrets
    if IS_LINUX and not _FORCE_NAMED_STAGE and hasattr(os, "O_TMPFILE") and \
            os.path.isdir("/proc/self/fd"):
        try:
            return os.open(".", os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o644,
                           dir_fd=dfd), None
        except OSError as exc:
            if exc.errno not in (errno.EOPNOTSUPP, errno.EISDIR, errno.EINVAL):
                raise
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | \
        getattr(os, "O_CLOEXEC", 0)
    for _i in range(16):
        name = ".failsafe-export-%s.part" % secrets.token_hex(8)
        try:
            return os.open(name, flags, 0o644, dir_fd=dfd), name
        except FileExistsError:
            continue
    raise Refused(R_EXPORT % "no free name for the staged copy")


def _libc():
    import ctypes
    return ctypes, ctypes.CDLL(None, use_errno=True)


def _rename_noreplace(dfd, old, new):
    """Atomically rename ``old`` to ``new`` inside the open folder, failing (never
    replacing) if ``new`` exists. Raises FileExistsError / OSError / Refused."""
    ctypes, libc = _libc()
    a, b = os.fsencode(old), os.fsencode(new)
    if IS_MAC:
        fn = libc.renameatx_np
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
                       ctypes.c_uint]
        rc = fn(dfd, a, dfd, b, 0x4)                      # RENAME_EXCL
    elif IS_LINUX:
        fn = getattr(libc, "renameat2", None)
        if fn is not None:
            fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                           ctypes.c_char_p, ctypes.c_uint]
            rc = fn(dfd, a, dfd, b, 1)                    # RENAME_NOREPLACE
        else:
            nr = {"x86_64": 316, "aarch64": 276}.get(platform.machine())
            if nr is None:
                raise Refused(R_EXPORT % "no no-replace rename on this system")
            libc.syscall.restype = ctypes.c_long
            rc = libc.syscall(ctypes.c_long(nr), ctypes.c_int(dfd), a,
                              ctypes.c_int(dfd), b, ctypes.c_uint(1))
    else:
        raise Refused(R_EXPORT % "no no-replace rename on this system")
    if rc != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), new)


def _export_posix(src, dst, guard):
    parent, name = os.path.split(dst)
    dfd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    bound_real = os.path.realpath(parent)     # where the opened folder was then
    try:
        _posix_chain_check(dfd, guard, dst)
        check_fs_bound(dst, fd=dfd)
        guard.check_name(_ident(os.fstat(dfd)), name, dst)
        guard.check_absent_at(_ident(os.fstat(dfd)), name, dst)
        info = {"tmp": None, "fd": None}
        _hook("bound", dst, info)
        check_fs_bound(dst, fd=dfd)
        fd, tmp = _posix_stage(dfd)
        info.update(tmp=os.path.join(parent, tmp) if tmp else None, fd=fd)
        published = False
        try:
            total, digest = _copy_into(fd, src)
            _hook("written", dst, info)
            guard.revalidate()
            _posix_chain_check(dfd, guard, dst)
            st = os.fstat(fd)
            if st.st_nlink != (1 if tmp else 0):
                raise Refused(R_EXPORT % ("another name was given to %s while it was "
                                          "written" % dst))
            # Nothing has the final name yet: judge the name again in the open
            # folder right before it is given.
            guard.check_name(_ident(os.fstat(dfd)), name, dst)
            guard.check_absent_at(_ident(os.fstat(dfd)), name, dst)
            if tmp is None:
                os.link("/proc/self/fd/%d" % fd, name, dst_dir_fd=dfd,
                        follow_symlinks=True)               # never replaces
            else:
                if _ident(os.stat(tmp, dir_fd=dfd, follow_symlinks=False)) != \
                        _ident(st):
                    raise Refused(R_EXPORT % ("the staged copy of %s was replaced "
                                              "while it was written" % dst))
                _rename_noreplace(dfd, tmp, name)           # never replaces
            published = True
            _hook("published", dst, info)
            # Post-checks: the name is this file, it has one name, and the folder
            # was not moved into a protected one meanwhile.
            try:
                here = _ident(os.stat(name, dir_fd=dfd, follow_symlinks=False))
            except OSError:
                here = None
            if here != _ident(os.fstat(fd)):
                raise Refused(R_EXPORT % ("%s was replaced while it was written; the "
                                          "file now there is not Failsafe's and was "
                                          "left alone" % dst))
            if os.fstat(fd).st_nlink != 1:
                raise Refused(R_EXPORT % ("another name was given to %s while it was "
                                          "written" % dst))
            guard.revalidate()
            _posix_chain_check(dfd, guard, dst)
            # The content is still exactly what was written (read back through
            # Failsafe's own descriptor), and a path that leads to it is returned.
            _verify_content(fd, total, digest, dst)
            where = _usable_location(dst, fd, [bound_real, _fd_path(dfd)], name)
            if where is None:
                raise Refused(R_EXPORT % ("the folder of %s was moved while the output "
                                          "was written, and no path to the output "
                                          "could be verified" % dst))
            return where
        except BaseException as exc:
            emptied = _withdraw(fd)
            if published:
                left = "the file Failsafe created (published as %s)" % dst
            elif tmp:
                left = "the staged file %s" % os.path.join(parent, tmp)
            else:
                left = None
            if left is None and os.fstat(fd).st_nlink == 0:
                note = "nothing was left behind"
            else:
                left = left or "the file Failsafe created"
                note = ("Failsafe deleted nothing; it %s %s, which is left where it "
                        "is now (it may have been moved or linked elsewhere); remove "
                        "it yourself" % ("emptied" if emptied else "could NOT empty",
                                         left))
            if isinstance(exc, Refused):
                raise Refused("%s; %s" % (exc.reason, note)) from exc
            if isinstance(exc, FileExistsError):
                raise Refused(R_EXPORT % ("%s appeared while the output was written; "
                                          "Failsafe never overwrites it; %s"
                                          % (dst, note))) from exc
            if isinstance(exc, OSError):
                raise Refused(R_EXPORT % ("%s couldn't be written (%s); %s"
                                          % (dst, _short(exc), note))) from exc
            raise
        finally:
            os.close(fd)
    finally:
        os.close(dfd)


def _win_final_path(k32, h):
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = k32.GetFinalPathNameByHandleW(h, buf, 32768, 0)
    if not n or n >= 32768:
        raise OSError(ctypes.get_last_error(), "GetFinalPathNameByHandleW failed")
    p = buf.value
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def _win_chain_check(path, guard, dst):
    guard.check_inside(_ident(os.stat(path)), dst)
    p = path
    while True:
        guard.check_folder_ident(_ident(os.stat(p)), dst)
        up = os.path.dirname(p)
        if up == p:
            break
        p = up


def _win_delete(k32, h):
    """Delete the file behind handle ``h`` (FILE_DISPOSITION_INFO; the handle can
    only reach Failsafe's own file). True if Windows accepted it."""
    import ctypes
    one = ctypes.c_ubyte(1)
    return bool(k32.SetFileInformationByHandle(h, 4, ctypes.byref(one), 1))


def _export_win(src, dst, guard):
    """Windows: hold the destination folder open WITHOUT delete sharing (so it and
    the folders above it can't be renamed or replaced while held), create the file
    exclusively, with no sharing, by the folder's FINAL path (junctions and links
    already resolved), write all of it, then check from the file's own handle that
    its folder IS the held folder (by identity) and that it has one name;
    otherwise empty it and delete it through its handle."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                              wintypes.DWORD, wintypes.DWORD]
    k32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                               ctypes.c_void_p, wintypes.DWORD]
    k32.SetFileInformationByHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    invalid = wintypes.HANDLE(-1).value
    parent, name = os.path.split(dst)
    # FILE_LIST_DIRECTORY | FILE_TRAVERSE | FILE_READ_ATTRIBUTES. A handle with
    # attribute access ONLY is exempt from sharing checks and would NOT stop the
    # folder being renamed (CI, all four Windows builds); data access does.
    hd = k32.CreateFileW(parent, 0x1 | 0x20 | 0x80, 0x1 | 0x2, None, 3, 0x02000000,
                         None)
    if hd in (None, invalid):
        raise OSError(ctypes.get_last_error(), "can't open %s" % parent)
    try:
        dpath = _win_final_path(k32, hd)
        _win_chain_check(dpath, guard, dst)
        check_fs_bound(dst, final_path=dpath)
        d_ident = _ident(os.stat(dpath))
        guard.check_name(d_ident, name, dst)
        guard.check_absent_at(d_ident, name, dst)
        info = {"tmp": None, "fd": None}
        _hook("bound", dst, info)
        # The name is created right after the hook: judge it again first.
        check_fs_bound(dst, final_path=dpath)
        guard.check_name(d_ident, name, dst)
        guard.check_absent_at(d_ident, name, dst)
        target = os.path.join(dpath, name)
        # GENERIC_READ | GENERIC_WRITE | DELETE | FILE_READ_ATTRIBUTES (read: the
        # content is re-read through this handle); no sharing; CREATE_NEW;
        # FILE_FLAG_OPEN_REPARSE_POINT (never through a link at the name).
        hf = k32.CreateFileW("\\\\?\\" + target if not target.startswith("\\\\")
                             else target, 0x80000000 | 0x40000000 | 0x00010000 | 0x80,
                             0, None, 1,
                             0x00200000 | 0x80, None)
        if hf in (None, invalid):
            err = ctypes.get_last_error()
            if err in (80, 183):                 # ERROR_FILE_EXISTS / ALREADY_EXISTS
                raise Refused(R_EXPORT % ("%s appeared while the output was written; "
                                          "Failsafe never overwrites it" % dst))
            raise OSError(err, "can't create %s" % dst)
        fd = None
        try:
            fd = msvcrt.open_osfhandle(hf, os.O_RDWR | getattr(os, "O_BINARY", 0))
            info["fd"] = fd
            total, digest = _copy_into(fd, src)
            _hook("written", dst, info)
            # On Windows the final name exists from creation (held, unshared);
            # "published" is the same moment, before the checks.
            _hook("published", dst, info)
            guard.revalidate()
            fpath = _win_final_path(k32, hf)
            fdir = os.path.dirname(fpath)
            if _ident(os.stat(fdir)) != d_ident or \
                    _ident(os.stat(dpath)) != d_ident:
                raise Refused(R_EXPORT % ("%s was created outside the checked folder "
                                          "(%s)" % (dst, fpath)))
            _win_chain_check(fdir, guard, dst)
            if os.fstat(fd).st_nlink != 1:
                raise Refused(R_EXPORT % ("another name was given to %s while it was "
                                          "written" % dst))
            _verify_content(fd, total, digest, dst)
            # A path that leads to the output, checked by IDENTITY (never by
            # comparing spellings: in a case-sensitive folder "Out" and "out" are
            # different folders): the requested one if it still leads to this
            # file, else the held folder's final path (a junction in the requested
            # path was re-pointed meanwhile).
            where = _usable_location(dst, fd, [fdir], name)
            if where is None:
                raise Refused(R_EXPORT % ("no path to the output %s could be verified"
                                          % fpath))
            return where
        except BaseException as exc:
            emptied = _withdraw(fd) if fd is not None else False
            try:
                extra = fd is not None and os.fstat(fd).st_nlink > 1
            except OSError:
                extra = True
            deleted = _win_delete(k32, hf)
            err = ctypes.get_last_error()
            if deleted:
                note = "the file Failsafe created was deleted"
                if extra:
                    note += (" (another name it had been given %s)" % (
                        "was emptied and is left; remove it yourself" if emptied
                        else "could NOT be emptied; remove it yourself"))
            else:
                note = ("the file Failsafe created couldn't be removed (Windows error "
                        "%s); it was %s and is left at %s; remove it yourself"
                        % (err, "emptied" if emptied else "NOT emptied", dst))
            if isinstance(exc, Refused):
                raise Refused("%s; %s" % (exc.reason, note)) from exc
            if isinstance(exc, OSError):
                raise Refused(R_EXPORT % ("%s couldn't be written (%s); %s"
                                          % (dst, _short(exc), note))) from exc
            raise
        finally:
            if fd is not None:
                os.close(fd)              # closes hf too
            else:
                k32.CloseHandle(hf)
    finally:
        k32.CloseHandle(hd)


def export_file(src, dst, files=(), dirs=(), guard=None):
    """Copy ``src`` (inside the throwaway folder) to ``dst`` outside the containment.

    ``check_export`` first (no overwrite, no protected destination; protected
    folders judged by the identities in ``guard``, taken at inspection). Then the
    destination FOLDER is opened once and everything after is bound to that open
    folder: it is judged by walking up from the open folder, the output is written
    completely into an unpublished file there and published under its name only
    by an operation that never replaces anything, and the folder, the name and
    the file's link count are judged again after. See the threat model above.
    Returns a path that leads to the completed output, checked by identity: the
    requested path, or, if a link in it was re-pointed after the folder was
    opened, the opened folder's path (the caller must tell the user the output is
    not where they asked). Raises Refused (with what, if anything, is left
    behind) or OSError (nothing was created)."""
    if guard is None:
        guard = ExportGuard(files, dirs)
    dst = check_export(dst, guard=guard)
    if IS_WIN:
        return _export_win(src, dst, guard)
    return _export_posix(src, dst, guard)


# ===================================================================== entry
def _main(argv):
    mode = argv[0]
    if mode == "_ll":
        spec = json.loads(argv[1])
        cmd = argv[argv.index("--") + 1:]
        _linux_contain_and_exec(spec, cmd)
    elif mode == "_probe":
        _probe_main(argv[1], argv[2], argv[3])
    elif mode == "_ops":
        with open(argv[2], "w", encoding="utf-8") as fh:
            json.dump(probe_ops(argv[1]), fh)
    else:
        sys.stderr.write("unknown mode %r\n" % mode)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
