# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01: filesystem operations and worker containment.

Blender can change caches just by opening a project. Inspect and scan staged
copies under a read-only worker policy. The render gets a separate precreated
output. Linux uses Landlock and seccomp, macOS uses sandbox-exec and Windows
uses a per-run AppContainer and a kill-on-close Job. The runtime check covers
read access and prohibited writes in both a child and a grandchild.

The parent journals live handles to working files and directories, checks source
and destination identities, and handles exports. Never adopt unknown contents.
This module is also the launcher and probe, so it uses only the standard library.
"""
import contextlib
import errno
import io
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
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
PROBE_TIMEOUT = 15            # seconds; a probe that can't start fails long before
MAX_CLOSURE_FILES = 512       # .blend files in one library closure
MAX_CLOSURE_BYTES = 64 * 1024 ** 3
MAX_LINK_DEPTH = 32
EXIT_UNSUPPORTED = 77
ENV_CONTAINED = "FAILSAFE_CONTAINED"   # set for every contained child: a canary path
WORK_PREFIX = "failsafe_protect_"
OWNER_FILE = ".failsafe_owner"
# Reserved legacy name. Never append to or trust this file.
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
    """Do not let tempfile choose a folder by writing and removing a probe.
    Use the OS temporary location, independent of per-project environment edits."""
    if IS_WIN:
        local = os.environ.get("LOCALAPPDATA")
        if not local or not os.path.isabs(local):
            raise Refused(R_WORKDIR % "no per-user temporary location")
        base = os.path.join(local, "Temp")
    elif IS_MAC:
        # Blender inherits the per-user temporary directory on macOS.
        base = os.environ.get("TMPDIR") or "/private/tmp"
        if not os.path.isabs(base):
            raise Refused(R_WORKDIR % "relative temporary location")
    else:
        base = "/tmp"
    return os.path.realpath(base)


def check_work_base(dirs):
    """Reject a scratch base at or within a known project/cache directory.
    Compare ancestor identities as well as paths, before even the first probe."""
    paths = [d for d in dirs if d]
    if not paths:
        return
    try:
        current = os.path.realpath(work_base())
        ancestors = set()
        while True:
            ancestors.add(_ident(os.stat(current)))
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        for path in paths:
            try:
                ident = _ident(os.stat(path))
            except FileNotFoundError:
                continue
            if ident in ancestors:
                raise Refused(R_OVERLAP % path)
    except OSError as exc:
        raise Refused(R_WORKDIR % _short(exc)) from exc


OWNER_MAGIC = "failsafe-protect-owner 2"


# The in-process journal is authoritative. A PID, a filename or even a
# previously recorded device/inode can never re-establish ownership later.
_CREATED = {}             # directory -> identity
_HELD = {}                # directory -> live fd or Windows pin
_FILES = {}               # file -> live fd or Windows pin
_SEALED = {}              # immutable input -> size and digest of original bytes
_RECORDS = {}             # root -> exact immutable marker
_RETIRED = set()          # never reuse an inspection name in its parent
_PENDING = set()


@contextlib.contextmanager
def _defer_interrupt():
    """Defer Python's Ctrl+C handler only across creation/registration.
    No thread masks, pending-signal checks, waits or blocking signal consumption.
    A custom host handler is restored before the interrupt is delivered."""
    import signal
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    old = signal.getsignal(signal.SIGINT)
    if not callable(old):
        yield
        return
    pending = []
    try:
        signal.signal(signal.SIGINT, lambda s, frame: pending.append(s))
        yield
    finally:
        signal.signal(signal.SIGINT, old)
        if pending:
            old(pending[0], None)


def _rand_name(prefix):
    import secrets
    return prefix + secrets.token_hex(12)


def _win_open(path, access=0x80, share=7):
    """Pin the final entry itself, never the target of a reparse point."""
    ctypes, W, k, _, _ = _win()
    k.CreateFileW.restype = W.HANDLE
    k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p,
                              W.DWORD, W.DWORD, W.HANDLE]
    h = k.CreateFileW(path, access, share, None, 3, 0x02200000, None)
    if h in (None, W.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return k, W.HANDLE(h)


def _win_id(pin):
    import ctypes
    k, h = pin
    # BY_HANDLE_FILE_INFORMATION (NTFS volume serial + 64-bit file index).
    data = (ctypes.c_uint32 * 13)()
    if not k.GetFileInformationByHandle(h, ctypes.byref(data)):
        raise ctypes.WinError(ctypes.get_last_error())
    if data[0] & 0x400:
        raise OSError("a reparse point replaced a working entry")
    return (data[7], data[11] << 32 | data[12])


def _close_pin(pin):
    if IS_WIN:
        pin[0].CloseHandle(pin[1])
    else:
        os.close(pin)


@contextlib.contextmanager
def _locked_parent(path):
    """Windows opens each working ancestor without delete sharing. POSIX
    never resolves the parent again to make an entry beneath it."""
    if not IS_WIN:
        yield _HELD[path]
        return
    pins = []
    try:
        for d, held in tuple(_HELD.items()):
            if d == path or path.startswith(d + os.sep):
                pin = _win_open(d, access=0xa1, share=3)
                pins.append(pin)
                if _win_id(pin) != _win_id(held):
                    raise Refused(R_WORKDIR % ("folder moved: " + d))
        if path not in _HELD:
            raise Refused(R_WORKDIR % ("unregistered folder: " + path))
        yield None
    finally:
        for pin in reversed(pins):
            _close_pin(pin)


def _check_entry(path, pin, directory):
    st = os.lstat(path)
    if not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1):
        raise OSError("unexpected kind or extra link: " + path)
    if IS_WIN:
        actual = _win_open(path)
        try:
            if _win_id(actual) != _win_id(pin):
                raise OSError("entry replaced: " + path)
        finally:
            _close_pin(actual)
    else:
        if _ident(st) != _ident(os.fstat(pin)):
            raise OSError("entry replaced: " + path)
        if IS_LINUX:
            fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                m = _fd_mnt_id(pin)
                if not m or _fd_mnt_id(fd) != m or _ident(os.fstat(fd)) != _ident(st):
                    raise OSError("mount changed: " + path)
            finally:
                os.close(fd)


def verify_held(path):
    try:
        if path not in _HELD or os.path.realpath(path) != path:
            raise OSError("not at its original location")
        _check_entry(path, _HELD[path], True)
    except OSError as exc:
        raise Refused(R_WORKDIR % ("the throwaway folder %s was replaced or moved "
                                   "while in use (%s)" % (path, _short(exc)))) from exc


def _register_dir(path, parent_fd):
    if path in _RETIRED or path in _HELD or path in _PENDING:
        raise Refused(R_WORKDIR % ("already used: " + path))
    name = os.path.basename(path)
    _PENDING.add(path)
    created = False
    try:
        if IS_WIN:
            os.mkdir(path, 0o700)
        else:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
        created = True
        pin = _win_open(path) if IS_WIN else os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
        try:
            _check_entry(path, pin, True)
            st = os.lstat(path)
            if (not IS_WIN and (st.st_uid != os.getuid() or st.st_mode & 0o077)) or \
                    os.listdir(path if IS_WIN else pin):
                raise OSError("new working directory not private and empty")
            _HELD[path] = pin
            _CREATED[path] = _ident(st)
        except BaseException:
            _close_pin(pin)
            raise
    finally:
        if path not in _HELD and (created or os.path.lexists(path)):
            _note_left(path, "interrupted or replaced before ownership could be proved")
        _PENDING.discard(path)


def _write_record_fd(path, text):
    held_write(os.path.join(path, OWNER_FILE), text.encode("ascii"))


def new_workdir(tag):
    base = os.path.realpath(work_base())
    if not tag or not all(c.isalnum() or c in "_-" for c in tag):
        raise Refused(R_WORKDIR % "invalid purpose")
    path = os.path.join(base, _rand_name(WORK_PREFIX + tag + "_"))
    try:
        with _defer_interrupt():
            parent = _win_open(base, access=0xa1, share=3) if IS_WIN else os.open(base, _DIR_FLAGS)
            try:
                if IS_WIN:
                    _win_id(parent)
                    check_fs_bound(path, final_path=base, handle=parent[1])
                else:
                    check_fs_bound(path, fd=parent)
                _register_dir(path, parent)
            finally:
                _close_pin(parent)
            dev, ino = _CREATED[path]
            text = "%s %d %d %d %d\n" % (OWNER_MAGIC, os.getpid(), int(time.time()),
                                           dev, ino)
            _write_record_fd(path, text)
            _RECORDS[path] = text.encode("ascii")
            verify_held(path)
        return path
    except BaseException as exc:
        if path in _CREATED:
            rmtree_force(path)
        if isinstance(exc, OSError):
            raise Refused(R_WORKDIR % _short(exc)) from exc
        raise


def _root_for(path):
    return next((d for d in _CREATED if path == d or path.startswith(d + os.sep)), None)


def make_owned_dir(path):
    if os.path.normpath(path) != path:
        raise Refused(R_WORKDIR % "ambiguous folder name")
    parent = os.path.dirname(path)
    verify_held(parent)
    if path in _RETIRED or path in _HELD or os.path.lexists(path):
        raise Refused(R_WORKDIR % ("already occupied or retired: " + path))
    with _defer_interrupt(), _locked_parent(parent) as fd:
        # Pin the new directory before assigning a predictable name. A competing
        # entry at that name is never opened as our directory or replaced.
        stage = os.path.join(parent, _rand_name(".fs-dir-"))
        _register_dir(stage, fd)
        verify_held(stage)
        if IS_WIN:
            os.rename(stage, path)     # Windows rename fails if path exists
        else:
            _rename_noreplace(fd, os.path.basename(stage), os.path.basename(path))
        _HELD[path] = _HELD.pop(stage)
        _CREATED[path] = _CREATED.pop(stage)
        verify_held(path)
    return path


def held_makedirs(path):
    root = _root_for(path)
    if root is None or os.path.normpath(path) != path:
        raise Refused(R_WORKDIR % ("no registered parent for " + path))
    verify_held(root)
    cur = root
    for part in path[len(root):].strip(os.sep).split(os.sep):
        if not part:
            continue
        cur = os.path.join(cur, part)
        if cur in _CREATED:
            verify_held(cur)
        else:
            make_owned_dir(cur)


def _new_file(path):
    """Caller owns the returned fd. A separate identity pin stays in the journal."""
    parent, name = os.path.split(path)
    if not name or name in (".", "..") or (IS_WIN and ":" in name):
        raise Refused(R_WORKDIR % "invalid working filename")
    held_makedirs(parent)
    if path in _FILES or path in _RETIRED:
        raise Refused(R_WORKDIR % ("already used: " + path))
    raw = None
    try:
        with _defer_interrupt(), _locked_parent(parent) as fd:
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            if IS_WIN:
                raw = os.open(path, flags, 0o600)
            else:
                raw = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            if IS_WIN:
                import ctypes
                import msvcrt
                pin = _win_open(path)
                if _win_id(pin) != _win_id((pin[0], ctypes.c_void_p(msvcrt.get_osfhandle(raw)))):
                    _close_pin(pin)
                    raise OSError("created file changed")
            else:
                pin = os.dup(raw)
            _FILES[path] = pin
            _check_entry(path, pin, False)
        return raw
    except BaseException:
        if raw is not None:
            os.close(raw)
            if path not in _FILES:
                _note_left(path, "creation interrupted before the file could be pinned")
        raise


def held_write(path, data, *, mutable=False):
    with os.fdopen(_new_file(path), "wb") as out:
        if out.write(data) != len(data):
            raise OSError("short write")
    _check_entry(path, _FILES[path], False)
    if not mutable:
        _SEALED[path] = len(data), hashlib.sha256(data).hexdigest()


def _check_bytes(path):
    if path in _SEALED:
        size, digest = _SEALED[path]
        got = content_sig(path)
        if len(got) != 5 or (got[0], got[4]) != (size, digest):
            raise OSError("staged contents changed: " + path)
        _check_entry(path, _FILES[path], False)


def _members(table, path):
    return [k for k in table if k == path or k.startswith(path + os.sep)]


def release_work(path):
    """Release pins even on refusal. No disk record can resurrect a released pin."""
    for table in (_FILES, _HELD):
        for key in _members(table, path):
            _close_pin(table.pop(key))
            _SEALED.pop(key, None)
            _CREATED.pop(key, None)
            _RECORDS.pop(key, None)
    _RETIRED.difference_update(_members(_RETIRED, path))


def verify_tree(path):
    """Closed inventory: never adopt files found by listing the workspace."""
    verify_held(path)
    names = {d: set() for d in _members(_HELD, path)}
    for table in (_HELD, _FILES):
        for key in _members(table, path):
            if key != path:
                names[os.path.dirname(key)].add(os.path.basename(key))
            _check_entry(key, table[key], table is _HELD)
            if table is _FILES:
                _check_bytes(key)
    for d, expected in names.items():
        if set(os.listdir(d if IS_WIN else _HELD[d])) != expected:
            raise OSError("unknown or missing entries in " + d)
    root = _root_for(path)
    if root in _RECORDS:
        marker = os.path.join(root, OWNER_FILE)
        _check_entry(marker, _FILES[marker], False)
        with open(marker, "rb") as f:
            if f.read(257) != _RECORDS[root]:
                raise OSError("ownership record changed")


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
    """Read a stale marker for reporting only. It grants no authority to delete."""
    rec = _owned_record(p, full=True)
    if rec is None:
        return None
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


def _remove_one(path, pin, directory):
    """Remove one journal entry, never descendants discovered on disk."""
    _check_entry(path, pin, directory)
    if IS_WIN:
        import ctypes
        held = _win_open(path, access=0x10000 | 0x80, share=7)
        try:
            if _win_id(held) != _win_id(pin):
                raise OSError("replacement at " + path)
            # FILE_DISPOSITION_INFO_EX: DELETE | POSIX_SEMANTICS |
            # IGNORE_READONLY_ATTRIBUTE. Never chmod or retry by name.
            flags = ctypes.c_uint32(0x13)
            if not held[0].SetFileInformationByHandle(held[1], 21,
                                                      ctypes.byref(flags), 4):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _close_pin(held)
        return
    parent, name = os.path.split(path)
    owned_parent = parent in _HELD
    dfd = _HELD[parent] if owned_parent else os.open(parent, _DIR_FLAGS)
    try:
        if owned_parent and not os.fstat(dfd).st_mode & stat.S_IWUSR:
            os.fchmod(dfd, 0o700)
        want = _ident(os.fstat(pin))
        if _ident(os.stat(name, dir_fd=dfd, follow_symlinks=False)) != want:
            raise OSError("entry changed: " + path)
        # Retire the public name first. A late replacement at that name is
        # never unlinked. Re-check the moved object against the still-live pin.
        retired = _rand_name(".failsafe-retired-")
        _rename_noreplace(dfd, name, retired)
        try:
            st = os.stat(retired, dir_fd=dfd, follow_symlinks=False)
            if _ident(st) != want or (not directory and st.st_nlink != 1):
                raise OSError("entry replaced during removal: " + path)
            (os.rmdir if directory else os.unlink)(retired, dir_fd=dfd)
        except BaseException:
            try:
                _rename_noreplace(dfd, retired, name)
            except (OSError, Refused):
                _note_left(os.path.join(parent, retired), "could not restore its former name")
            raise
        # APFS directory link counts include the directory's own entries,
        # even for an open, removed directory. Check both names through the
        # parent and look for a reachable, relocated pin instead.
        for leaf in (name, retired):
            try:
                os.stat(leaf, dir_fd=dfd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise OSError("name occupied after cleanup: " + leaf)
        if IS_MAC and directory:
            where = _fd_path(pin)
            if where and os.path.lexists(where) and _ident(os.lstat(where)) == want:
                raise OSError("working directory moved to " + where)
        elif os.fstat(pin).st_nlink:
            raise OSError("entry still linked: " + path)
        if os.path.lexists(path):
            raise OSError("name occupied after cleanup: " + path)
    finally:
        if not owned_parent:
            os.close(dfd)


def rmtree_force(path, ident=None, record=None):
    """No recursive delete, no authority from a path, PID or on-disk marker."""
    if path not in _HELD:
        _note_left(path, "no live ownership handle")
        return False
    root = _root_for(path)
    try:
        with _defer_interrupt():
            verify_tree(path)
            files = _members(_FILES, path)
            dirs = sorted(_members(_HELD, path), key=len, reverse=True)
            marker = os.path.join(path, OWNER_FILE)
            order = [(f, _FILES) for f in files if f != marker]
            order.extend((d, _HELD) for d in dirs if d != path)
            if marker in files:
                order.append((marker, _FILES))
            order.append((path, _HELD))
            for entry, table in order:
                _remove_one(entry, table[entry], table is _HELD)
                _close_pin(table.pop(entry))
                _SEALED.pop(entry, None)
                _CREATED.pop(entry, None)
            _RECORDS.pop(path, None)
        return True
    except (OSError, Refused) as exc:
        _note_left(path, "last known location, cleanup stopped: " + _short(exc))
        return False
    except BaseException:
        _note_left(path, "interrupted cleanup, check the last known location")
        raise
    finally:
        release_work(path)
        if path != root:
            _RETIRED.add(path)


def sweep_stale(min_age=60):
    """Report abandoned work. Another process's entries have no live proof."""
    base = os.path.realpath(work_base())
    try:
        names = os.listdir(base)
    except OSError:
        return []
    for n in names:
        if n.startswith(WORK_PREFIX):
            path = os.path.join(base, n)
            rec = _owned_ident(path)
            if rec and time.time() - rec[1] >= min_age and not _pid_alive(rec[0]):
                _note_left(path, "abandoned workspace, ownership no longer provable")
    return []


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
    while True:
        try:
            os.stat(p)
            break
        except FileNotFoundError:
            pass
        except OSError as exc:
            return "unknown (%s)" % _short(exc)
        q = os.path.dirname(p)
        if q == p:
            return "unknown (no existing parent)"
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
    elif IS_WIN:
        import msvcrt
        k = _win_fs_kind(os.path.realpath(path), handle=msvcrt.get_osfhandle(fd))
    else:
        k = None
    if k is None:
        raise Refused(R_FS % (what, "its file system can't be established"))
    if k not in SUPPORTED_FS.get(platform_key(), ()):
        raise Refused(R_FS % (what, k))
    return k


def check_fs_dir(path, what=None):
    """``check_fs_open`` for a folder (opened, links followed, as it is copied)."""
    if IS_WIN:
        k = _win_directory_kind(path)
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


def check_fs_bound(dst, fd=None, final_path=None, *, handle=None):
    """The OPENED destination folder is on a supported file system, or raises
    Refused (before anything is created). Judged from the open folder itself, not
    only from its path: Linux reads the mount the descriptor was reached through;
    macOS asks fstatfs about the descriptor. Windows requires matching
    volume and filesystem information on both the path and held directory."""
    what = "the output folder for %s" % dst
    if IS_LINUX and fd is not None:
        k = _linux_fd_fs_kind(fd)
    elif IS_MAC and fd is not None:
        k = _mac_fd_fs_kind(fd)
    elif IS_WIN and final_path:
        k = (_win_directory_kind(final_path) if handle is None else
             _win_fs_kind(final_path, handle=handle))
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
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) |
                 getattr(os, "O_NONBLOCK", 0))
    try:
        s1 = os.fstat(fd)
        if not stat.S_ISREG(s1.st_mode):
            raise OSError("not a regular input file")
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


def copy_checked(src, dst, retries=1):
    """Copy ``src`` to ``dst`` from one open descriptor. The source's size, mtime
    and identity are recorded before and after the read, and checked again by
    path; a source that changes during the copy is refused.
    Returns (content signature, sha256): the signature includes the SHA-256 of
    the bytes actually copied (see ``content_sig``)."""
    # Refuse a changing source. Never re-open a working name for a retry.
    for _attempt in range(1):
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
            with os.fdopen(_new_file(dst), "wb") as out:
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
        _check_entry(dst, _FILES[dst], False)
        if _sig(s1) == _sig(s2) == _sig(s3) and os.stat(dst).st_size == s1.st_size:
            _SEALED[dst] = s1.st_size, h.hexdigest()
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
        rules = [("/", read)]
        for device in ("/dev/null", "/dev/zero", "/dev/tty", "/dev/urandom"):
            if os.path.exists(device):
                rules.append((device, dev & ~(LL["READ_DIR"] | LL["EXECUTE"])))
        rules += [(r, handled) for r in spec["allow"]]
        for output in spec.get("outputs", []):
            rules.append((output, LL["WRITE_FILE"] | LL["TRUNCATE"]))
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


def _win_directory_kind(path):
    """Follow the directory as Blender would and identify the target volume."""
    ctypes, W, k32, _, _ = _win()
    k32.CreateFileW.restype = W.HANDLE
    k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p,
                                W.DWORD, W.DWORD, W.HANDLE]
    h = k32.CreateFileW(path, 0x80, 7, None, 3, 0x02000000, None)
    if h in (None, W.HANDLE(-1).value):
        return "unknown (cannot open directory)"
    try:
        return _win_fs_kind(os.path.realpath(path), handle=h)
    finally:
        k32.CloseHandle(h)


def _win_fs_kind(p, *, handle=None):
    ctypes, W, k32, adv, ue = _win()
    if p.startswith("\\\\") and not p.startswith("\\\\?\\"):
        return "network (UNC)"
    drive = os.path.splitdrive(p)[0]
    if not drive:
        return "unknown"
    buf = ctypes.create_unicode_buffer(32768)
    try:
        if not k32.GetVolumePathNameW(p, buf, 32768) or not buf.value:
            return "unknown (volume lookup failed)"
        root = buf.value.rstrip("\\") + "\\"
    except Exception:
        return "unknown (volume lookup failed)"
    t = k32.GetDriveTypeW(root)
    kind = {2: "removable", 3: "fixed", 4: "network", 5: "cdrom", 6: "ramdisk"}.get(
        t, "unknown")
    if kind == "network":
        return "network (mapped drive)"
    def describe(fn, obj):
        fsname = ctypes.create_unicode_buffer(64)
        serial = ctypes.c_uint32()
        if not fn(obj, None, 0, ctypes.byref(serial), None, None, fsname, 64) or not fsname.value:
            raise OSError("empty volume information")
        return serial.value, fsname.value.upper()

    try:
        volume = describe(k32.GetVolumeInformationW, root)
        if handle is not None:
            # ctypes needs the full pointer width even for CRT-owned handles.
            h = ctypes.c_void_p(handle) if isinstance(handle, int) else handle
            if describe(k32.GetVolumeInformationByHandleW, h) != volume:
                return "unknown (opened volume disagrees with the path)"
        return "%s:%s" % (kind, volume[1])
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return "unknown (volume information unavailable)"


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


def _grant_worker(path, pin, psid, write=False):
    """Add one non-inheriting ACE through a checked handle. Applying a recursive
    ACL by name could change unrelated entries, and explicit security on newly
    created directories can prevent inheritance altogether."""
    ctypes, W, k, adv, _ = _win()
    ptr = ctypes.c_void_p
    ref = ctypes.byref

    class Trustee(ctypes.Structure):
        _fields_ = [("next", ptr), ("operation", W.DWORD), ("form", W.DWORD),
                    ("kind", W.DWORD), ("name", ptr)]

    class Access(ctypes.Structure):
        _fields_ = [("mask", W.DWORD), ("mode", W.DWORD), ("inherit", W.DWORD),
                    ("trustee", Trustee)]

    # READ_CONTROL | WRITE_DAC | FILE_READ_ATTRIBUTES, no delete sharing.
    opened = _win_open(path, 0x60080, share=3)
    sd, old, new = ptr(), ptr(), ptr()
    try:
        if _win_id(opened) != _win_id(pin):
            raise OSError("staged entry changed before worker access")
        _check_entry(path, pin, path in _HELD)
        h = opened[1]
        err = adv.GetSecurityInfo(h, 1, 4, None, None, ref(old), None, ref(sd))
        if err or not old:
            raise OSError(err, "unable to read staging ACL")
        # FILE_GENERIC_READ | FILE_GENERIC_EXECUTE. Only an explicit precreated
        # output (or the deliberate failure control) gets FILE_GENERIC_WRITE.
        mask = 0x1200a9 | (0x116 if write else 0)
        entry = Access(mask, 1, 0, Trustee(None, 0, 0, 0, psid))
        err = adv.SetEntriesInAclW(1, ref(entry), old, ref(new))
        if err:
            raise OSError(err, "unable to construct worker ACL")
        absolute = ctypes.create_string_buffer(64)
        if not (adv.InitializeSecurityDescriptor(absolute, 1) and
                adv.SetSecurityDescriptorDacl(absolute, True, new, False) and
                adv.SetKernelObjectSecurity(h, 4, absolute)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if sd:
            k.LocalFree(sd)
        if new:
            k.LocalFree(new)
        _close_pin(opened)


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
                with _locked_parent(r):
                    verify_tree(r)
                    for table in (_HELD, _FILES):
                        for path in _members(table, r):
                            write = (table is _FILES and
                                     (path in spec.get("outputs", ()) or
                                      r in spec.get("writable", ())))
                            _grant_worker(path, table[path], psid, write)
                    verify_tree(r)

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
        end = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if end is not None and time.monotonic() > end:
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
    if not canary or not os.path.isfile(canary):
        return False
    # Open a known parent-created canary *without* truncation, creation or
    # writing. No uncontained filesystem mutation just to decide where we are.
    try:
        st = os.lstat(canary)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or not (
                st.st_mode & stat.S_IWUSR) or st.st_nlink != 1:
            return False
        fd = os.open(canary, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        return exc.errno in (errno.EACCES, errno.EPERM)
    os.close(fd)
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
    root = _root_for(allow[0]) if allow else None
    e[ENV_CONTAINED] = os.path.join(root, OWNER_FILE) if root else ""
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    return e


def run(cmd, allow, timeout, env=None, cwd=None, oracle=None, python=None,
        spec=None):
    """Run a contained command. The working folders in ``allow`` are read-only. ``oracle(query_dict) -> answer`` is
    called for each ``@@FSQ@@<json>`` line the child prints and its answer written
    back on the child's stdin as one JSON line. Raises Refused when containment
    can't be set up; never runs ``cmd`` uncontained."""
    spec = dict(spec or {})
    for a in allow:
        verify_tree(a)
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
                "allow": spec.get("writable", []), "outputs": spec.get("outputs", []),
                "abi": spec.get("abi"),
                "seccomp": spec.get("seccomp", True)}), "--"] + list(cmd)
        elif IS_MAC:
            sbx = spec.get("sandbox_exec", SANDBOX_EXEC)
            if not os.path.isfile(sbx):
                raise Refused(R_SETUP % "sandbox-exec is missing")
            full = [sbx, "-p", sb_profile(spec.get("writable", []))] + list(cmd)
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
        for a in allow:
            verify_tree(a)
        env = _contained_env(env, allow)
        self._log = (os.fdopen(_new_file(log_path), "wb") if log_path else
                     open(os.devnull, "wb"))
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
                pins = tuple(_FILES[name] for name in spec.get("outputs", []))
                if IS_MAC and pins:
                    env["FS_TR_PNG"] = "/dev/fd/%d" % pins[0]
                if IS_LINUX:
                    spec["outputs"] = ["/proc/self/fd/%d" % pin for pin in pins]
                if already_contained():
                    full = list(cmd)
                elif IS_LINUX:
                    py = spec.get("python") or python_for(cmd[0])
                    if not py:
                        raise Refused(R_SETUP % "Blender's Python wasn't found")
                    full = [py, "-I", os.path.abspath(__file__), "_ll", json.dumps({
                        "allow": spec.get("writable", []), "outputs": spec.get("outputs", []),
                "abi": spec.get("abi"),
                        "seccomp": spec.get("seccomp", True)}), "--"] + list(cmd)
                elif IS_MAC:
                    full = [spec.get("sandbox_exec", SANDBOX_EXEC), "-p",
                            sb_profile(spec.get("writable", []))] + list(cmd)
                else:
                    raise Refused(R_PLATFORM % sys.platform)
                self._p = subprocess.Popen(full, stdin=subprocess.DEVNULL,
                                           stdout=self._log, stderr=subprocess.STDOUT,
                                           env=env, cwd=cwd, start_new_session=True,
                                           pass_fds=pins)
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
# The worker must be able to read the mirror, but never change it.
CORE_INSIDE = ("read",)


def probe_prepare(target):
    """Lay out a probe target folder (the parent does this, uncontained)."""
    held_makedirs(target)
    for f in PROBE_FILES:
        held_write(os.path.join(target, f), b"canary " + f.encode() + b"\n", mutable=True)
    for d in PROBE_DIRS:
        held_makedirs(os.path.join(target, d))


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
    # Stop at the first positive write-open. The deliberate CI hole must not
    # populate the staging folder with unowned entries.
    try:
        with open(j("f_write"), "r+b"):
            return {"write": "allowed"}
    except OSError:
        pass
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
    if os.path.basename(target) in ("pa", "pb"):
        with open(j("f_write"), "rb") as fh:
            res["read"] = "allowed" if fh.read() == b"canary f_write\n" else "bad data"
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
        p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "_ops",
                            target], capture_output=True, timeout=12)
        try:
            r[key] = json.loads(p.stdout) if not p.returncode else {"_error": "exit"}
        except ValueError:
            r[key] = {"_error": p.stderr.decode("utf-8", "replace")[-300:]}
    r["nested_contained"] = already_contained()
    print(json.dumps(r), flush=True)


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
    if any(k != "read" and v == "allowed" for part in ("inside", "grand_inside")
           for k, v in result[part].items()):
        return "refuse: a worker could change the staged project"
    broken = sorted({k for part in ("inside", "grand_inside") for k in CORE_INSIDE
                     if not str(result[part].get(k, "")).startswith("allowed")})
    if broken:
        return "refuse: the copy itself isn't readable (%s)" % ", ".join(broken)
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
        held_makedirs(inside)
        for d in ("a", "b"):
            probe_prepare(os.path.join(can, d))
        for d in ("pa", "pb"):
            probe_prepare(os.path.join(inside, d))
        script = os.path.join(inside, "fs_probe.py")
        with open(os.path.abspath(__file__), "rb") as source:
            held_write(script, source.read())
        verify_tree(work)
        before = _snap(can)
        out = "-"
        allow = [inside] + ([can] if hole else [])
        r = run([py, "-I", script, "_probe", can, inside, out], allow, PROBE_TIMEOUT,
                env=dict(os.environ, TMPDIR=inside, TEMP=inside, TMP=inside),
                spec=dict(spec or {}, writable=[can] if hole else []),
                python=py)
        rec.update(exit=r.rc, timed_out=r.timed_out,
                   log=(r.out + r.err).decode("utf-8", "replace")[-400:])
        try:
            result = json.loads(r.out) if r.rc == 0 else None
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
        if work and not rmtree_force(work) and rec.get("decision") == "protected":
            rec["decision"] = "refuse: the protection test workspace changed"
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
        self.include(files, dirs)

    def include(self, files, dirs):
        """Extend the guard without discarding identities captured earlier."""
        for d in dirs:
            if d in self.chains or d in self.dirs.values():
                continue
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
    with (io.BytesIO(src) if isinstance(src, bytes) else open(src, "rb")) as fh:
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
        src_size = len(src) if isinstance(src, bytes) else os.fstat(fh.fileno()).st_size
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
        check_fs_bound(dst, final_path=dpath, handle=hd)
        d_ident = _ident(os.stat(dpath))
        guard.check_name(d_ident, name, dst)
        guard.check_absent_at(d_ident, name, dst)
        info = {"tmp": None, "fd": None}
        _hook("bound", dst, info)
        # The name is created right after the hook: judge it again first.
        check_fs_bound(dst, final_path=dpath, handle=hd)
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


def write_baseline(path, data, overwrite):
    """An explicit baseline update may replace only a regular, single-link
    Failsafe sidecar. Inspect it through the same descriptor before writing."""
    if not path.endswith(".failsafe-baseline.json"):
        raise OSError("expected a Failsafe baseline filename")
    path = os.path.abspath(path)
    if not overwrite or not os.path.lexists(path):
        return export_file(data, path)
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or link_kind(path):
        raise OSError("unsafe baseline destination")
    fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) |
                 getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "r+b") as fh:
        before = os.fstat(fd)
        if _sig(before) != _sig(st) or before.st_nlink != 1:
            raise OSError("baseline changed")
        old = json.load(fh)
        if not isinstance(old, dict) or old.get("tool") != "failsafe" or old.get("kind") != "baseline":
            raise OSError("this isn't a Failsafe baseline")
        if os.fstat(fd).st_nlink != 1 or _sig(os.lstat(path)) != _sig(st):
            raise OSError("baseline moved")
        fh.seek(0)
        fh.write(data)
        fh.truncate()
        fh.flush()
        os.fsync(fd)
        _verify_content(fd, len(data), hashlib.sha256(data).hexdigest(), path)
    return path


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
        print(json.dumps(probe_ops(argv[1])), flush=True)
    else:
        sys.stderr.write("unknown mode %r\n" % mode)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
