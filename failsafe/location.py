# SPDX-License-Identifier: GPL-3.0-or-later
"""AUDIT-01 (R3): where a path really is, when the scan runs on a mirror.

A protected scan opens a MIRROR of the project (failsafe/protect.py): the .blend
files of the library closure and their caches, copied into a throwaway folder at
the same relative positions. Blender resolves every ``//`` path against the
mirror, so a check that reads the disk needs to know which copy is the truth:

* things that were mirrored (the closure's .blend files and the cache folders) are
  read IN THE MIRROR. Opening the original would have done to them what opening
  the mirror did (Blender deletes unbaked cache frames past the current one), so
  the mirror shows exactly what a render machine opening the original will see;
* everything else (textures, image and volume sequences, Alembic, output folders,
  ...) is read at the ORIGINAL location, read-only (reading is allowed inside the
  containment; writing isn't);
* whether a folder is WRITABLE and how much space it has can't be measured from
  inside the containment (it refuses writes, and on Windows hides free space), so
  the checks that need them (#30, #35, #36) ask the parent Failsafe, which is not
  contained, about the original folder ("oracle"); when it can't answer, the check
  is UNKNOWN, never PASS;
* every other look at an ORIGINAL (does a texture exist, list an output folder,
  read an image header or the baseline sidecar, hash a file for the manifest) goes
  through the same oracle (``exists`` ... ``sha256`` below): the parent reads, the
  contained Blender never needs to. This is required on Windows, whose
  AppContainer can't read the user's folders at all, and is used on every OS so
  the same code is tested everywhere;
* every path in a finding is shown as the original path.

Outside a protected scan (the user's own session, the in-session checks) nothing
is mapped and every function here is the plain Blender/OS call.

The parent also passes facts about the user's own Blender that the contained
Blender (always ``--factory-startup``) can't see: the Cycles device preferences
(#37) and the node types its add-ons register (#39).
"""
import json
import os
import shutil
import sys

import bpy

_MAP = None
_FACTS = None
ORACLE_MARK = "@@FSQ@@"


def _norm(p):
    p = os.path.normpath(p)
    return os.path.normcase(p) if os.name == "nt" or sys.platform == "darwin" else p


def set_map(mirror_root, original_root, mirror_file, original_file, mirrored=(),
            facts=None, mirror_base=None):
    """Turn mapping on (the protected worker only). ``mirrored``: paths relative to
    the root that were copied (files, and cache folders with everything below).
    ``mirror_base``: the folder the mirror root sits in, padded so a ``//..``
    path that climbs above the project still lands inside it (and is mapped)."""
    global _MAP, _FACTS
    base = mirror_base or mirror_root
    work = os.path.dirname(os.path.normpath(base))
    _MAP = {"mirror": mirror_root,
            "local": sorted({_norm(work), _norm(os.path.realpath(work))}),
            "pairs": [(_norm(b), _norm(r)) for b, r in
                      {(base, mirror_root),
                       (os.path.realpath(base), os.path.realpath(mirror_root))}],
            "original": original_root, "mfile": mirror_file, "ofile": original_file,
            "mirrored": [_norm(m) for m in mirrored]}
    _FACTS = facts if isinstance(facts, dict) else None


def clear():
    global _MAP, _FACTS
    _MAP = None
    _FACTS = None


def mapped():
    return _MAP is not None


def facts():
    return _FACTS


def _rel(p):
    """The part of ``p`` below the mirror root, or None."""
    if _MAP is None or not p:
        return None
    n = _norm(p)
    for b, r in _MAP["pairs"]:
        if n == b or n.startswith(b.rstrip(os.sep) + os.sep):
            rel = os.path.relpath(n, r)
            return "" if rel == os.curdir else rel
    return None


def _escaped(p):
    """True for a path inside the throwaway folder but OUTSIDE the padded mirror:
    a ``//..`` path that climbed further than the padding. It has no original
    location Failsafe can name, so every question about it is unanswerable
    (UNKNOWN), never answered about the throwaway folder (AUDIT-01 round 8)."""
    if _MAP is None or not p:
        return False
    n = _norm(p)
    inside_work = any(n == w or n.startswith(w.rstrip(os.sep) + os.sep)
                      for w in _MAP["local"])
    return inside_work and _rel(p) is None


def _mappable(p):
    if _escaped(p):
        raise OSError("%s can't be mapped to a location outside the protected scan"
                      % p)


def _is_mirrored(rel):
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        return False
    for m in _MAP["mirrored"]:
        if rel == m or rel.startswith(m.rstrip(os.sep) + os.sep):
            return True
    return False


def to_original(p):
    """The original location of a mirror path (unchanged if not in the mirror)."""
    rel = _rel(p)
    if rel is None:
        return p
    o = _MAP["original"]
    return os.path.normpath(os.path.join(o, rel)) if rel else os.path.normpath(o)


def resolve(p):
    """The path to READ for ``p``: mirrored things stay in the mirror, everything
    else under the mirror root is read at its original location."""
    rel = _rel(p)
    if rel is None or _is_mirrored(rel):
        return p
    return to_original(p)


def blend_filepath():
    """The .blend the scan is about: the original's path in a protected scan."""
    return _MAP["ofile"] if _MAP is not None else bpy.data.filepath


def _holder_dir(library=None):
    """The folder (in the mirror) of the .blend a ``//`` path belongs to."""
    if library is None:
        return os.path.dirname(os.path.normpath(_MAP["mfile"]))
    # Exactly as bpy.path.abspath(path, library=...) finds the holder's folder.
    lp = bpy.path.abspath(library.filepath)
    if lp.startswith("//"):
        raise OSError("the library %s can't be located" % library.filepath)
    return os.path.dirname(os.path.normpath(lp))


def _original_of_raw(raw, library=None):
    """Where the saved ``//`` path ``raw`` leads from the ORIGINAL .blend that
    holds it. Resolved against the original's own folder BEFORE any
    normalisation, never by mapping the mirror's answer back: a path that climbs
    above the project (``//../d/renders``) can come down again through the
    mirror's padding folders, and mapping that back names the wrong folder
    (AUDIT-01 round 9). Raises OSError when it can't be established."""
    hd = _holder_dir(library)
    if _rel(hd) is None:
        raise OSError("%s can't be mapped to the original project" % raw)
    ohd = to_original(hd)
    tail = raw[2:].replace("\\", "/")
    return os.path.normpath(os.path.join(ohd, *[c for c in tail.split("/") if c]))


def _present(orig):
    """The path to READ for the original location ``orig``: its copy in the
    mirror when it is something that was mirrored, else the original itself."""
    o = _norm(_MAP["original"])
    n = _norm(orig)
    if n == o or n.startswith(o.rstrip(os.sep) + os.sep):
        rel = os.path.relpath(n, o)
        rel = "" if rel == os.curdir else rel
        if _is_mirrored(rel):
            return os.path.normpath(os.path.join(_MAP["mirror"], rel)) if rel \
                else os.path.normpath(_MAP["mirror"])
    return os.path.normpath(orig)


def abspath(path, library=None):
    """``bpy.path.abspath`` followed by ``resolve``. In a protected scan a saved
    ``//`` path is resolved from the ORIGINAL .blend (``_original_of_raw``)."""
    p = bpy.path.abspath(path, library=library) if library is not None \
        else bpy.path.abspath(path)
    if p.startswith("//"):
        return p
    if _MAP is None:
        return p
    if path.startswith("//"):
        return _present(_original_of_raw(path, library))
    return resolve(os.path.normpath(p))


def frame_path(scene, frame):
    """``scene.render.frame_path`` at the original location. A ``//`` output path
    is resolved from the ORIGINAL .blend; only the file name (where Blender puts
    the frame number and extension) is taken from Blender's own answer, and when
    Blender's folder isn't exactly the one the saved path names, the location is
    uncertain and this raises (the check is then UNKNOWN, never PASS)."""
    p = scene.render.frame_path(frame=frame)
    if _MAP is None:
        return p
    raw = scene.render.filepath or ""
    if not raw.startswith("//"):
        return resolve(os.path.normpath(p))
    ends_dir = raw.endswith(("/", "\\"))
    tail = raw[2:].replace("\\", "/")
    m_raw = os.path.normpath(os.path.join(_holder_dir(None),
                                          *[c for c in tail.split("/") if c]))
    m_dir = m_raw if ends_dir else os.path.dirname(m_raw)
    if _norm(os.path.dirname(os.path.normpath(p))) != _norm(m_dir):
        raise OSError("the output path %s can't be mapped to the original project "
                      "with certainty" % raw)
    o_raw = _original_of_raw(raw)
    o_dir = o_raw if ends_dir else os.path.dirname(o_raw)
    return _present(os.path.join(o_dir, os.path.basename(os.path.normpath(p))))


def display(text):
    """``text`` with every mirror path replaced by the original path."""
    if _MAP is None or not text:
        return text
    out = text
    o = _MAP["original"].rstrip("\\/")
    for r in [_MAP["mirror"], os.path.realpath(_MAP["mirror"])]:
        r = r.rstrip("\\/")
        for form, to in ((r, o), (r.replace("\\", "/"), o.replace("\\", "/")),
                         (r.replace("/", "\\"), o.replace("/", "\\")),
                         # the same path inside JSON text (backslashes escaped)
                         (r.replace("\\", "\\\\"), o.replace("\\", "\\\\"))):
            if form:
                out = out.replace(form, to)
    return out


def scrub(results):
    """Show original paths in every finding of a protected scan."""
    if _MAP is None:
        return results
    for r in results:
        r.message = display(r.message)
        r.hint = display(r.hint)
    return results


# ------------------------------------------------------------------ the oracle
def _ask(q):
    """Ask the parent Failsafe (not contained) one question about the ORIGINAL
    location. Raises OSError when there's no answer."""
    line = ORACLE_MARK + json.dumps(q, ensure_ascii=True)
    try:
        sys.stdout.write("\n" + line + "\n")
        sys.stdout.flush()
        ans = sys.stdin.readline()
    except Exception as exc:
        raise OSError("no answer from Failsafe outside the protected scan (%s)" % exc)
    try:
        a = json.loads(ans)
    except ValueError:
        raise OSError("no answer from Failsafe outside the protected scan")
    if not isinstance(a, dict) or "error" in a:
        raise OSError((a or {}).get("error") if isinstance(a, dict) else "bad answer")
    return a


def writable(path):
    """``os.access(path, W_OK)`` for the original location."""
    if _MAP is None:
        return os.access(path, os.W_OK)
    _mappable(path)
    a = _ask({"q": "w_ok", "path": to_original(path)})
    if not isinstance(a.get("w_ok"), bool):
        raise OSError("no answer about %s" % to_original(path))
    return a["w_ok"]


def disk_free(path):
    """``shutil.disk_usage(path).free`` for the original location."""
    if _MAP is None:
        return shutil.disk_usage(path).free
    _mappable(path)
    a = _ask({"q": "free", "path": to_original(path)})
    if not isinstance(a.get("free"), int):
        raise OSError("no answer about %s" % to_original(path))
    return a["free"]


def _destination(folder):
    """Expand one link at a time. In particular a relative link target starts
    at its real parent and '..' is applied only AFTER prior links are followed."""
    import stat
    from collections import deque
    if not os.path.isabs(folder):
        raise OSError("the output path is not absolute")
    if os.name == "nt":
        folder = folder.replace("/", "\\")
    drive, tail = os.path.splitdrive(folder)
    cur, parts = drive + os.sep, deque(tail.split(os.sep))
    links = 0
    while parts:
        name = parts.popleft()
        if name in ("", "."):
            continue
        if name == "..":
            cur = os.path.dirname(cur)
            continue
        p = os.path.join(cur, name)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            missing = [name] + [x for x in parts if x not in ("", ".")]
            if ".." in missing:
                raise OSError("parent traversal through a missing folder")
            return "dir", cur, missing
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            links += 1
            if links > 40:
                raise OSError("too many links")
            target = os.readlink(p)
            if os.name == "nt" and target.startswith("\\\\?\\"):
                if target.startswith("\\\\?\\UNC\\"):
                    raise OSError("network output link")
                target = target[4:]
            vol, rest = os.path.splitdrive(target)
            if os.path.isabs(target):
                cur = (vol or os.path.splitdrive(cur)[0]) + os.sep
            elif vol:
                raise OSError("drive-relative link")
            parts.extendleft(reversed(rest.split(os.sep)))
        elif not stat.S_ISDIR(st.st_mode):
            return "file", p, list(parts)
        else:
            cur = p
    return "dir", cur, []


def place_of(folder):
    """One answer about the real output folder, or its real existing parent."""
    try:
        kind, cur, missing = _destination(folder)
        if kind != "dir":
            return {"kind": kind, "anc": cur, "missing": missing}
        try:
            st = os.stat(cur)
        except FileNotFoundError:
            if os.name == "nt" and os.path.dirname(cur) == cur:
                return {"kind": "none"}
            raise
        if os.name == "nt":
            from . import protect
            # FILE_ADD_FILE or FILE_ADD_SUBDIRECTORY plus traversal. os.access
            # on Windows only checks the read-only attribute, not the ACL.
            try:
                pin = protect._win_open(cur, access=0x20 | (4 if missing else 2), share=3)
            except PermissionError:
                w_ok = False
                free = shutil.disk_usage(cur).free
            else:
                try:
                    w_ok = True
                    free = shutil.disk_usage(cur).free
                finally:
                    protect._close_pin(pin)
        else:
            flags = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW
            try:
                fd = os.open(cur, flags)
            except PermissionError:
                # A searchable write-only directory need not allow listing.
                w_ok = os.access(cur, os.W_OK | os.X_OK)
                free = shutil.disk_usage(cur).free
            else:
                try:
                    if not os.path.samestat(st, os.fstat(fd)):
                        raise OSError("destination changed")
                    w_ok = os.access(".", os.W_OK | os.X_OK, dir_fd=fd)
                    free = shutil.disk_usage(fd).free
                finally:
                    os.close(fd)
        if (kind, cur, missing) != _destination(folder) or not os.path.samestat(st, os.stat(cur)):
            raise OSError("destination changed during the check")
        return {"kind": "dir", "anc": cur, "missing": missing, "w_ok": w_ok, "free": free}
    except (OSError, ValueError, NotImplementedError) as exc:
        return {"kind": "unknown", "why": str(exc)}


def output_place(folder):
    """``place_of`` for the ORIGINAL location of ``folder``: in a protected scan
    asked of Failsafe outside the containment (never read in the mirror). Raises
    OSError when there's no answer."""
    if _MAP is None:
        return place_of(folder)
    _mappable(folder)
    a = _ask({"q": "place", "path": to_original(folder)})
    if a.get("kind") not in ("dir", "file", "none", "unknown"):
        raise OSError("no answer about %s" % to_original(folder))
    return a


def answer(q):
    """The parent's side of the oracle (never runs inside the containment)."""
    p = q.get("path") if isinstance(q, dict) else None
    if not isinstance(p, str) or not p:
        return {"error": "bad question"}
    k = q.get("q")
    try:
        if k == "w_ok":
            return {"w_ok": bool(os.access(p, os.W_OK))}
        if k == "free":
            return {"free": int(shutil.disk_usage(p).free)}
        if k == "place":
            return place_of(p)
        if k == "exists":
            return {"v": os.path.exists(p)}
        if k == "isfile":
            return {"v": os.path.isfile(p)}
        if k == "isdir":
            return {"v": os.path.isdir(p)}
        if k == "islink":
            return {"v": os.path.islink(p)}
        if k == "nlink":
            return {"v": int(getattr(os.stat(p, follow_symlinks=False), "st_nlink", 0))}
        if k == "listdir":
            return {"v": os.listdir(p)}
        if k == "read":
            import base64
            lim = q.get("limit")
            lim = int(lim) if isinstance(lim, int) and 0 < lim <= (16 << 20) else 1 << 20
            with open(p, "rb") as fh:
                return {"v": base64.b64encode(fh.read(lim)).decode("ascii")}
        if k == "sha256":
            from .manifest import sha256_file
            got = sha256_file(p)
            return {"v": list(got)} if got else {"error": "unreadable"}
    except OSError as exc:
        return {"error": "%s: %s" % (type(exc).__name__, exc)}
    return {"error": "unknown question"}


# ------------------------------------------------------- reads of the originals
def _local(p):
    """True when ``p`` is inside the throwaway folder (read it directly)."""
    n = _norm(p)
    return any(n == w or n.startswith(w.rstrip(os.sep) + os.sep) for w in _MAP["local"])


def _remote(q, key, kind):
    a = _ask(q)
    v = a.get(key)
    if not isinstance(v, kind):
        raise OSError("no answer about %s" % q.get("path"))
    return v


def exists(p):
    if _MAP is None or _local(p):
        return os.path.exists(p)
    return _remote({"q": "exists", "path": p}, "v", bool)


def isfile(p):
    if _MAP is None or _local(p):
        return os.path.isfile(p)
    return _remote({"q": "isfile", "path": p}, "v", bool)


def isdir(p):
    if _MAP is None or _local(p):
        return os.path.isdir(p)
    return _remote({"q": "isdir", "path": p}, "v", bool)


def islink(p):
    """Is the ORIGINAL of ``p`` a link? (the mirror has none)."""
    if _MAP is None:
        return os.path.islink(p)
    return _remote({"q": "islink", "path": to_original(p)}, "v", bool)


def nlink(p):
    """The ORIGINAL's link count (0 when unknown)."""
    if _MAP is None:
        return getattr(os.stat(p, follow_symlinks=False), "st_nlink", 0)
    return _remote({"q": "nlink", "path": to_original(p)}, "v", int)


def listdir(p):
    """os.listdir; raises OSError like it."""
    if _MAP is None or _local(p):
        return os.listdir(p)
    return _remote({"q": "listdir", "path": p}, "v", list)


def read(p, limit=1 << 20):
    """Up to ``limit`` bytes of a file; raises OSError like open()."""
    if _MAP is None or _local(p):
        with open(p, "rb") as fh:
            return fh.read(limit)
    import base64
    return base64.b64decode(_remote({"q": "read", "path": p,
                                     "limit": int(min(limit, 16 << 20))}, "v", str))


def sha256(p):
    """(hex, size) of a file read whole, or None when it can't be read."""
    try:
        local = _MAP is None or _local(p)
    except OSError:
        return None
    if local:
        from .manifest import sha256_file
        return sha256_file(p)
    try:
        v = _remote({"q": "sha256", "path": p}, "v", list)
    except OSError:
        return None
    return (v[0], v[1]) if len(v) == 2 else None


# ------------------------------------------------------------------ session facts
def registered_node_types():
    """Every node, node tree and socket type registered in this Blender."""
    out = set()
    for base in ("Node", "NodeTree", "NodeSocket"):
        b = getattr(bpy.types, base, None)
        if b is None:
            continue
        for n in dir(bpy.types):
            t = getattr(bpy.types, n, None)
            try:
                if isinstance(t, type) and issubclass(t, b):
                    out.add(n)
            except Exception:
                pass
    return out


def collect_facts():
    """The facts about THIS (the user's, uncontained) Blender that the contained
    Blender needs: Cycles device preferences and registered node types."""
    f = {"node_types": sorted(registered_node_types()), "cycles": None}
    try:
        ad = bpy.context.preferences.addons.get("cycles")
        pr = ad.preferences if ad is not None else None
        if pr is not None:
            f["cycles"] = {"compute_device_type": getattr(pr, "compute_device_type",
                                                          "NONE") or "NONE",
                           "devices": [{"type": getattr(d, "type", ""),
                                        "use": bool(getattr(d, "use", False))}
                                       for d in getattr(pr, "devices", ())]}
    except Exception:
        f["cycles"] = None
    return f


class _Prefs:
    def __init__(self, d):
        self.compute_device_type = d.get("compute_device_type", "NONE")
        self.devices = [type("D", (), dd)() for dd in d.get("devices", [])]


def cycles_prefs():
    """The user's Cycles preferences in a protected scan (None when the user's
    Blender has none). Only meaningful when ``mapped()``."""
    c = (_FACTS or {}).get("cycles")
    return _Prefs(c) if isinstance(c, dict) else None


def node_type_difference():
    """(types this Blender has that the user's doesn't, types the user's has that
    this one doesn't), or None outside a protected scan."""
    if _FACTS is None or not isinstance(_FACTS.get("node_types"), list):
        return None
    mine = registered_node_types()
    theirs = set(_FACTS["node_types"])
    return mine - theirs, theirs - mine
