# SPDX-License-Identifier: GPL-3.0-or-later
"""PHYS-04a: exact, read-only transforms for scenes that are not open.

Blender writes animated / driven / constrained / NLA transforms back to the stored
objects only for the OPEN scene. A depsgraph built for another scene does not
evaluate its animation, and a frame change in this session would overwrite the
user's stored values (discarding un-keyed edits). So the evaluation happens in an
ISOLATED Blender:

1. a COPY of the session is written to a fresh OS temp folder with Blender's own
   save path in copy mode (``write_snapshot``) — this includes unsaved in-memory
   edits, and does not touch the user's .blend, its folder, the session's file
   path or dirty flag;
2. a background ``--factory-startup`` Blender opens the snapshot, builds each
   requested scene's depsgraph, evaluates it at that scene's current frame, and
   prints the requested objects' world transforms as ASCII JSON between markers;
3. the snapshot folder is deleted.

Python-expression drivers are NOT run (auto-run is off: running a file's own scripts
is never safe). The child reports when Blender blocked one; an object whose
transform could depend on a blocked driver stays "Couldn't verify" (a tracked
temporary guard, GUARD-01 in the inventory), never a value guessed from stored data.
"""
import json
import os
import shutil
import subprocess
import tempfile

import bpy
from mathutils import Matrix, Vector

_START = "@@FAILSAFE_EVAL_START@@"
_END = "@@FAILSAFE_EVAL_END@@"
TIMEOUT = 120

# Reasons an object stays unverified (shown to the user).
R_PY_DRIVER = ("its transform depends on a Python-expression driver or constraint "
               "chain, and Failsafe never runs a file's own scripts")
R_FAILED = "the isolated evaluation could not run"
R_MISSING = "the isolated evaluation did not return it"

_CHILD = r'''
import bpy, json, sys
req = json.loads(sys.argv[sys.argv.index("--") + 1])
out = {"scenes": {}, "autoexec_fail": False}
def vals(ob):
    mw = ob.matrix_world
    mb = ob.matrix_basis
    return {"mw": [list(r) for r in mw], "mb": [list(r) for r in mb],
            "scale": list(ob.scale), "dims": list(ob.dimensions),
            "drivers_ok": all(fc.driver.is_valid for fc in
                              ((ob.animation_data.drivers if ob.animation_data else [])))}
for sname, names in req.items():
    s = bpy.data.scenes.get(sname)
    if s is None:
        continue
    vl = next((v for v in s.view_layers if v.use), s.view_layers[0])
    with bpy.context.temp_override(scene=s, view_layer=vl):
        bpy.context.evaluated_depsgraph_get()
        s.frame_set(s.frame_current)
        got = {}
        for n in names:
            ob = bpy.data.objects.get(n)
            if ob is not None:
                got[n] = vals(ob)
    out["scenes"][sname] = got
out["autoexec_fail"] = bool(bpy.app.autoexec_fail)
print("%s" + json.dumps(out, ensure_ascii=True) + "%s")
''' % (_START, _END)


class EvalResult:
    """``values[scene][obj] -> dict`` for exactly evaluated objects;
    ``unknown[scene][obj] -> reason`` for objects that stay unverified."""

    def __init__(self):
        self.values = {}
        self.unknown = {}
        self.error = None


def _chain(obj):
    o, seen = obj, 0
    while o is not None and seen < 32:
        yield o
        o, seen = o.parent, seen + 1


def _needs_scripts(obj):
    """Could this object's transform depend on a Python-expression driver? Its own
    or an ancestor's non-simple driver, or a constraint (whose target may be
    driven)."""
    for o in _chain(obj):
        ad = o.animation_data
        for fc in (getattr(ad, "drivers", []) if ad else []):
            if not getattr(fc.driver, "is_simple_expression", False):
                return True
        if any((not c.mute) and c.influence > 0.0 for c in o.constraints):
            return True
    return False


def _parse(stdout):
    i = stdout.rfind(_START)
    j = stdout.rfind(_END)
    if i < 0 or j < i:
        return None
    payload = stdout[i + len(_START):j]
    if any(ord(ch) > 0x7F for ch in payload):
        return None
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def write_snapshot(path):
    """Write a COPY of the whole session to ``path`` (a fresh OS temp folder).

    Uses Blender's own save path in copy mode: the session's file path, dirty flag
    and data are unchanged, unsaved edits are included, and relative paths are
    remapped so they still resolve from the temp folder.
    ``bpy.data.libraries.write`` was rejected: on Blender 5.2.3 it CRASHES Blender
    while copying a view layer of a scene built through the data API, which would
    take the user's unsaved work down with it (recorded in
    research/PHYS04A_EXACT_TRANSFORMS.md). Other add-ons' save handlers are held
    back for the duration of the copy (and always restored), so a snapshot never
    triggers someone else's on-save behaviour."""
    h = bpy.app.handlers
    held = {}
    for name in ("save_pre", "save_post", "save_post_fail"):
        lst = getattr(h, name, None)
        if lst is not None:
            held[name] = list(lst)
            lst.clear()
    try:
        r = bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=True,
                                        compress=False, check_existing=False)
        if "FINISHED" not in r:
            raise RuntimeError("save copy returned %s" % sorted(r))
    finally:
        for name, items in held.items():
            lst = getattr(h, name)
            lst.clear()
            lst.extend(items)
    if not os.path.isfile(path):
        raise RuntimeError("snapshot was not written")


def evaluate(requests, timeout=TIMEOUT, runner=None):
    """``requests``: ``{scene_name: [object, ...]}`` (original objects of scenes that
    are not open). Returns an EvalResult. Never raises; any failure leaves every
    requested object in ``unknown`` with a reason."""
    res = EvalResult()
    req = {s: sorted({o.name for o in objs}) for s, objs in requests.items() if objs}
    if not req:
        return res
    objs_by_name = {o.name: o for objs in requests.values() for o in objs}

    def fail_all(reason):
        for s, names in req.items():
            res.unknown.setdefault(s, {}).update({n: reason for n in names})

    binary = getattr(bpy.app, "binary_path", "") or ""
    if runner is None and not os.path.isfile(binary):
        res.error = "no Blender executable to run the evaluation"
        fail_all(R_FAILED)
        return res
    tmp = tempfile.mkdtemp(prefix="failsafe_eval_")
    try:
        snap = os.path.join(tmp, "snapshot.blend")
        try:
            write_snapshot(snap)
        except Exception as exc:
            res.error = "snapshot failed: %s" % exc
            fail_all(R_FAILED)
            return res
        argv = [binary, "-b", "--factory-startup", snap, "--python-expr", _CHILD,
                "--", json.dumps(req, ensure_ascii=True)]
        try:
            if runner is not None:
                stdout = runner(argv, timeout)
            else:
                p = subprocess.run(argv, capture_output=True, timeout=timeout)
                stdout = p.stdout.decode("utf-8", errors="replace")
        except Exception as exc:
            res.error = "evaluation process failed: %s" % exc
            fail_all(R_FAILED)
            return res
        data = _parse(stdout)
        if data is None:
            res.error = "evaluation returned no valid result"
            fail_all(R_FAILED)
            return res
        blocked = bool(data.get("autoexec_fail"))
        scenes = data.get("scenes") if isinstance(data.get("scenes"), dict) else {}
        for s, names in req.items():
            got = scenes.get(s) if isinstance(scenes.get(s), dict) else {}
            for n in names:
                v = got.get(n)
                ob = objs_by_name.get(n)
                if not isinstance(v, dict):
                    res.unknown.setdefault(s, {})[n] = R_MISSING
                elif (blocked and ob is not None and _needs_scripts(ob)) \
                        or not v.get("drivers_ok", True):
                    res.unknown.setdefault(s, {})[n] = R_PY_DRIVER
                else:
                    try:
                        res.values.setdefault(s, {})[n] = {
                            "mw": Matrix(v["mw"]), "mb": Matrix(v["mb"]),
                            "scale": Vector(v["scale"]), "dims": Vector(v["dims"])}
                    except Exception:
                        res.unknown.setdefault(s, {})[n] = R_MISSING
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class EvaluatedObject:
    """An original object whose transform reads come from the isolated evaluation
    (everything else — modifiers, rigid body, name, evaluated_get … — is the
    original's)."""

    __slots__ = ("_o", "_v", "_parent")

    def __init__(self, obj, values, parent=None):
        object.__setattr__(self, "_o", obj)
        object.__setattr__(self, "_v", values)
        object.__setattr__(self, "_parent", parent)

    def __getattr__(self, name):
        return getattr(self._o, name)

    def __setattr__(self, name, value):
        raise AttributeError("read-only evaluated view of %r" % self._o.name)

    @property
    def original(self):
        return self._o

    @property
    def matrix_world(self):
        return self._v["mw"].copy()

    @property
    def matrix_basis(self):
        return self._v["mb"].copy()

    @property
    def scale(self):
        return self._v["scale"].copy()

    @property
    def dimensions(self):
        return self._v["dims"].copy()

    @property
    def location(self):
        return self._v["mb"].to_translation()

    @property
    def parent(self):
        return self._parent if self._parent is not None else self._o.parent


class _Objects:
    def __init__(self, items):
        self._items = items
        self._by = {o.name: o for o in items}

    def __iter__(self):
        return iter(self._items)

    def __len__(self):
        return len(self._items)

    def __contains__(self, x):
        return getattr(x, "name", x) in self._by

    def get(self, name, default=None):
        return self._by.get(name, default)

    def keys(self):
        return list(self._by)

    def __getitem__(self, k):
        return self._by[k] if isinstance(k, str) else self._items[k]


class EvaluatedScene:
    """A scene whose ``objects`` yields EvaluatedObject views for exactly evaluated
    objects (originals otherwise). Everything else is the original scene's."""

    def __init__(self, scene, values):
        self._scene = scene
        cache = {}

        def wrap(o):
            if o is None or o.name not in values:
                return o
            if o.name not in cache:
                cache[o.name] = EvaluatedObject(o, values[o.name])
                p = o.parent
                if p is not None and p.name in values:
                    object.__setattr__(cache[o.name], "_parent", wrap(p))
            return cache[o.name]

        self.objects = _Objects([wrap(o) for o in scene.objects])

    def __getattr__(self, name):
        return getattr(self._scene, name)

    def __eq__(self, other):
        return self._scene == getattr(other, "_scene", other)

    def __hash__(self):
        return hash(self._scene)
