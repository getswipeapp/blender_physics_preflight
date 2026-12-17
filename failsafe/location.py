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
    _MAP = {"mirror": mirror_root,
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


def abspath(path, library=None):
    """``bpy.path.abspath`` followed by ``resolve``."""
    p = bpy.path.abspath(path, library=library) if library is not None \
        else bpy.path.abspath(path)
    if p.startswith("//"):
        return p
    return resolve(os.path.normpath(p)) if _MAP is not None else p


def frame_path(scene, frame):
    """``scene.render.frame_path`` at the original location."""
    p = scene.render.frame_path(frame=frame)
    return resolve(os.path.normpath(p)) if _MAP is not None else p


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
    a = _ask({"q": "w_ok", "path": to_original(path)})
    if not isinstance(a.get("w_ok"), bool):
        raise OSError("no answer about %s" % to_original(path))
    return a["w_ok"]


def disk_free(path):
    """``shutil.disk_usage(path).free`` for the original location."""
    if _MAP is None:
        return shutil.disk_usage(path).free
    a = _ask({"q": "free", "path": to_original(path)})
    if not isinstance(a.get("free"), int):
        raise OSError("no answer about %s" % to_original(path))
    return a["free"]


def answer(q):
    """The parent's side of the oracle (never runs inside the containment)."""
    p = q.get("path") if isinstance(q, dict) else None
    if not isinstance(p, str) or not p:
        return {"error": "bad question"}
    if q.get("q") == "w_ok":
        return {"w_ok": bool(os.access(p, os.W_OK))}
    if q.get("q") == "free":
        try:
            return {"free": int(shutil.disk_usage(p).free)}
        except OSError as exc:
            return {"error": "%s: %s" % (type(exc).__name__, exc)}
    return {"error": "unknown question"}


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
