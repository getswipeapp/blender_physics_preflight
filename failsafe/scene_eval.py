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
import ast
import builtins
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

import bpy
from mathutils import Matrix, Vector

_START = "@@FAILSAFE_EVAL_START@@"
_END = "@@FAILSAFE_EVAL_END@@"
TIMEOUT = 120            # base seconds for the isolated evaluation
# GUARD-02R (reliability of the isolated evaluation; GUARD-02 itself stays the
# fail-closed fallback). The timeout grows with the snapshot, a session past the
# size cap is not evaluated at all, a transient failure is retried once, and the
# finding names the cause.
SECS_PER_MB = 0.25       # extra seconds per MB of snapshot
MAX_TIMEOUT = 900        # the scaled timeout never exceeds this (unless the base does)
MAX_SNAPSHOT_MB = 4096   # larger sessions are left unverified, with a clear reason
RETRIES = 1              # one retry after a crash or a missing result (not a timeout)

# Reasons an object stays unverified (shown to the user).
R_PY_DRIVER = ("its transform depends on a Python-expression driver or constraint "
               "chain, and Failsafe never runs a file's own scripts")
R_FAILED = "the isolated evaluation could not run"
# GUARD-02R: the cause, appended to R_FAILED in the finding.
C_NO_BINARY = "no Blender executable was found to run it"
C_TOO_LARGE = ("the session is too large to evaluate in isolation (%d MB; the limit "
               "is %d MB)")
C_SAVE = "the session could not be copied to a temporary file (%s)"
C_START = "the isolated Blender could not be started (%s)"
C_TIMEOUT = "it did not finish within %d seconds"
C_CRASH = "the isolated Blender stopped without a result (exit code %s)"
C_NO_RESULT = "the isolated Blender returned no valid result"


C_PROTECT = "it couldn't be protected (%s)"
C_SNAP_TOUCHED = ("copying the session changed files in the project's caches (%s); "
                  "this Blender's save isn't safe here, so nothing more was run")

C_CACHES = ("copying the session would make Blender %s rewrite unbaked disk-cache "
            "files in the project (%s); bake them or turn off Disk Cache to verify")

# Measured with real saves (tests/audit_child.py, project_write_audit_tests, every CI
# OS): on these versions saving the session in copy mode leaves the project's unbaked
# disk-cache files untouched. On 5.2.3 it REWRITES the current frame of every unbaked
# disk cache (identical bytes, new modification time), so a "read-only" scan would
# write to the project. A version not listed here is treated like 5.2.3. EXACT
# builds only (major, minor, patch): an unmeasured patch release is not trusted.
SAVE_COPY_SAFE = frozenset({(4, 2, 9), (4, 5, 9), (5, 0, 1)})


def unbaked_fluid_domains():
    """'Object: modifier' for every fluid domain that isn't baked. On no version
    is saving a session copy measured safe for these (AUDIT-01 round 10: on 4.5.9
    and 5.0.1 a copy saved with the play head on the cache's first frame deleted
    the unbaked fluid frames and rewrote the first)."""
    out = []
    for o in bpy.data.objects:
        for md in o.modifiers:
            ds = getattr(md, "domain_settings", None)
            if ds is not None and getattr(md, "fluid_type", "") == "DOMAIN" and \
                    not any(getattr(ds, a, False) for a in ("has_cache_baked_data",
                                                            "has_cache_baked_any")):
                out.append("%s: %s" % (o.name, md.name))
    return out


def unbaked_disk_caches():
    """'Object: modifier' for every cache whose files a save could rewrite: point
    caches with Disk Cache on that aren't baked (particles, cloth, soft body,
    dynamic paint), and fluid domains that aren't baked."""
    out = []
    for o in bpy.data.objects:
        for md in o.modifiers:
            pcs = []
            pc = getattr(md, "point_cache", None)
            if pc is not None:
                pcs.append(pc)
            if md.type == "PARTICLE_SYSTEM":
                pcs.append(md.particle_system.point_cache)
            cs = getattr(md, "canvas_settings", None)
            for surf in (getattr(cs, "canvas_surfaces", None) or []):
                if getattr(surf, "point_cache", None) is not None:
                    pcs.append(surf.point_cache)
            if any(getattr(c, "use_disk_cache", False) and not c.is_baked for c in pcs):
                out.append("%s: %s" % (o.name, md.name))
                continue
            ds = getattr(md, "domain_settings", None)
            if ds is not None and getattr(md, "fluid_type", "") == "DOMAIN" and not any(
                    getattr(ds, a, False) for a in ("has_cache_baked_data",
                                                    "has_cache_baked_any")):
                out.append("%s: %s" % (o.name, md.name))
    return out


R_EVAL_BLOCKED = ("evaluating this scene in your Blender session could delete unbaked "
                  "cache frames (%s), so Failsafe didn't; bake the caches, or check a "
                  "protected copy with the batch scan")


def eval_block(scene=None, active=False):
    """Why evaluating ``scene``'s dependency graph in the user's session is not
    proved safe, or None (AUDIT-01 round 8). Building a NEW graph (a scene that
    isn't open, another view layer) evaluates every simulation at the current
    frame, and Blender then deletes unbaked disk-cache frames past it; refreshing
    the open scene's graph does the same when an edit is still pending. So:

    * inside a protected scan the session IS the throwaway copy: always safe;
    * the open scene's own graph (``active``) in the interactive app: Blender
      brings it up to date after every event, before Failsafe runs, so asking for
      it changes nothing; in a background session nothing does that, and an edit
      may be pending;
    * otherwise safe only when no cache in the file has unbaked frames on disk
      (judged from the saved settings; nothing is evaluated to decide)."""
    try:
        from . import protect
        if protect.already_contained():
            return None
    except Exception:
        pass
    if active and not getattr(bpy.app, "background", True):
        return None
    try:
        risky = unbaked_disk_caches()
    except Exception as exc:
        return R_EVAL_BLOCKED % ("its caches couldn't be listed: %s" % _short(exc))
    if not risky:
        return None
    more = len(risky) - 5
    return R_EVAL_BLOCKED % (", ".join(risky[:5]) + (" and %d more" % more if more > 0
                                                     else ""))


def snapshot_would_touch_project(version=None):
    """The caches a session copy would rewrite on this Blender, or []. Inside a
    protected scan the session IS the throwaway copy, so nothing of the project
    can be touched."""
    v = tuple((version or bpy.app.version)[:3])
    try:
        from . import protect
        if protect.already_contained():
            return []
    except Exception:
        pass
    try:
        if len(v) == 3 and v in SAVE_COPY_SAFE:
            # Measured safe for point caches only; an unbaked fluid domain is
            # never (AUDIT-01 round 10).
            return unbaked_fluid_domains()
        return unbaked_disk_caches()
    except Exception:
        return ["(caches couldn't be listed)"]


def failed_reason(cause):
    """The finding text for a failed isolated evaluation: R_FAILED plus the cause."""
    return "%s (%s)" % (R_FAILED, cause) if cause else R_FAILED


def scaled_timeout(base, nbytes):
    """Seconds allowed for a snapshot of ``nbytes``: ``base`` plus SECS_PER_MB per
    MB, capped at MAX_TIMEOUT (a base above the cap is kept as given)."""
    mb = max(0, nbytes) / 1048576.0
    return int(min(max(base, MAX_TIMEOUT), base + SECS_PER_MB * mb))


def _short(exc):
    msg = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    msg = msg.encode("ascii", "replace").decode("ascii")
    return (type(exc).__name__ + (": " + msg if msg else ""))[:160]


def _binary():
    return getattr(bpy.app, "binary_path", "") or ""


def session_cache_dirs():
    """Every folder a cache of the session may live in (point caches, external
    point caches, fluid, Geometry Nodes bakes, ocean), for the before/after check
    around the session copy (AUDIT-01 R3)."""
    out = set()

    def holder_dir(o):
        lib = getattr(o, "library", None)
        f = bpy.path.abspath(lib.filepath) if lib is not None else bpy.data.filepath
        return os.path.dirname(f) if f else None

    def add(raw, o):
        if not raw:
            return
        try:
            lib = getattr(o, "library", None)
            p = bpy.path.abspath(raw, library=lib) if lib is not None \
                else bpy.path.abspath(raw)
        except Exception:
            return
        if not p.startswith("//") and os.path.isdir(p):
            out.add(os.path.normpath(p))
    for o in bpy.data.objects:
        hd = holder_dir(o)
        for md in o.modifiers:
            pcs = []
            pc = getattr(md, "point_cache", None)
            if pc is not None:
                pcs.append(pc)
            if md.type == "PARTICLE_SYSTEM":
                pcs.append(md.particle_system.point_cache)
            cs = getattr(md, "canvas_settings", None)
            for surf in (getattr(cs, "canvas_surfaces", None) or []):
                if getattr(surf, "point_cache", None) is not None:
                    pcs.append(surf.point_cache)
            for c in pcs:
                if getattr(c, "use_external", False):
                    add(c.filepath, o)
                elif getattr(c, "use_disk_cache", False) and hd:
                    lib = getattr(o, "library", None)
                    f = bpy.path.abspath(lib.filepath) if lib is not None \
                        else bpy.data.filepath
                    d = os.path.join(hd, "blendcache_" +
                                     os.path.splitext(os.path.basename(f))[0])
                    if os.path.isdir(d):
                        out.add(os.path.normpath(d))
            ds = getattr(md, "domain_settings", None)
            if ds is not None and getattr(md, "fluid_type", "") == "DOMAIN":
                add(ds.cache_directory, o)
            if md.type == "NODES":
                add(getattr(md, "bake_directory", ""), o)
                for b in getattr(md, "bakes", []) or []:
                    add(getattr(b, "directory", ""), o)
            if md.type == "OCEAN":
                add(getattr(md, "filepath", ""), o)
    return sorted(out)


def cache_state(dirs):
    """{folder: {file: signature}} for the folders (links followed)."""
    from . import protect
    return {d: protect.tree_sigs(d) for d in dirs}


def state_changes(before, after):
    """The cache files that differ between two cache_state() results."""
    diff = []
    for d in sorted(set(before) | set(after)):
        a, b = before.get(d, {}), after.get(d, {})
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k):
                diff.append(os.path.join(d, k))
    return diff


def contained_runner(workdir):
    """The runner for the isolated Blender: it runs contained (AUDIT-01), allowed
    to write only in ``workdir``. Raises protect.Refused when it can't be."""
    from . import protect

    def run(argv, timeout):
        protect.require(argv[0], tuple(bpy.app.version[:3]))
        r = protect.run(argv, [workdir], timeout, env=_tmp_env(workdir))
        if r.timed_out:
            raise subprocess.TimeoutExpired(argv, timeout)
        return r.out.decode("utf-8", errors="replace"), r.rc
    return run


def _tmp_env(workdir):
    t = os.path.join(workdir, "tmp")
    os.makedirs(t, exist_ok=True)
    return dict(os.environ, TMPDIR=t, TEMP=t, TMP=t)
# GUARD-01 (a security restriction; permanence awaits the owner's decision). Failsafe
# never runs a file's scripts, but it may REUSE a Python driver's result that the
# user's own session already computed, when that result provably applies to the
# other scene. Each reason below says why it could not be reused.
W_NOT_OPEN = "the object isn't evaluated in the open scene, so your session never computed it"
W_FRAME = "this scene is at a different frame from the open scene"
W_BLOCKED = "your session hasn't run it (scripts are blocked there, or the driver has an error)"
W_EXPR = "its expression could read more than its own inputs"
W_INPUT = "one of its inputs could differ between scenes"
W_INPUT_DIFF = "one of its inputs differs in this scene"
W_NONE = "no result from your own session could be reused for it"
R_MISSING = "the isolated evaluation did not return it"

_CHILD = r'''
import bpy, json, re, sys
P = json.loads(sys.argv[sys.argv.index("--") + 1])
req = P.get("req", {})
out = {"scenes": {}, "autoexec_fail": False, "probes": {}, "inject_fail": []}
# The snapshot is APPENDED into an empty session, not opened: opening a .blend
# evaluates it at once, and Blender's "secure" driver evaluator would run Python
# expressions it whitelists even with auto-run off. Appending evaluates nothing, so
# every Python driver can be switched off below before anything is computed.
bpy.ops.wm.read_homefile(use_empty=True)
with bpy.data.libraries.load(P["snap"], link=False) as (src, dst):
    _names = list(src.scenes)
    dst.scenes = list(src.scenes)
SC = {n: s for n, s in zip(_names, dst.scenes) if s is not None}
out["load_eval"] = bool(bpy.app.autoexec_fail)
# GUARD-01 trusted results: the user's OWN session already ran these Python drivers;
# their stored results are put in place of the driver (no script is ever run here).
_CP = re.compile(r'^(.*?)\["((?:[^"\\]|\\.)*)"\]$')
for on, items in P.get("inject", {}).items():
    ob = bpy.data.objects.get(on)
    ad = ob.animation_data if ob is not None else None
    for dp, ix, v in items:
        try:
            fc = ad.drivers.find(dp, index=ix)
            ad.drivers.remove(fc)
            m = _CP.match(dp)
            if m:
                owner = ob.path_resolve(m.group(1)) if m.group(1) else ob
                owner[m.group(2)] = float(v)
            else:
                ob.path_resolve(dp)[ix] = float(v)
        except Exception:
            out["inject_fail"].append(on)
rem = 0
for attr in ("objects", "meshes", "shape_keys", "armatures", "scenes", "materials",
             "node_groups", "worlds", "cameras", "lights", "curves", "lattices",
             "particles", "textures", "collections", "grease_pencils", "volumes",
             "pointclouds", "hair_curves", "speakers", "lightprobes", "metaballs",
             "movieclips", "masks", "linestyles", "cache_files"):
    for idb in (getattr(bpy.data, attr, None) or []):
        for owner in (idb, getattr(idb, "node_tree", None)):
            ad = getattr(owner, "animation_data", None) if owner is not None else None
            for fc in (ad.drivers if ad else []):
                d = fc.driver
                if (not fc.mute) and d.type == "SCRIPTED" and not d.is_simple_expression:
                    fc.mute = True          # never run (GUARD-01); objects it could
                    rem += 1                # affect are reported as unverified
out["remaining_py"] = rem
import os as _os
def _unread(l):
    try:
        if getattr(l, "is_missing", False):
            return True
        par = getattr(l, "parent", None)
        p = bpy.path.abspath(l.filepath, library=par) if par else bpy.path.abspath(l.filepath)
        return not _os.path.isfile(p)
    except Exception:
        return True
out["libs_unread"] = sorted(l.filepath for l in bpy.data.libraries if _unread(l))[:5]
def vals(ob):
    mw = ob.matrix_world
    mb = ob.matrix_basis
    return {"mw": [list(r) for r in mw], "mb": [list(r) for r in mb],
            "scale": list(ob.scale), "dims": list(ob.dimensions),
            "drivers_ok": all(fc.driver.is_valid for fc in
                              ((ob.animation_data.drivers if ob.animation_data else [])))}
def probe(kind, on, path):
    ob = bpy.data.objects.get(on)
    if kind == "mw":
        if path:
            pb = ob.pose.bones[path]
            return [x for r in (ob.matrix_world @ pb.matrix) for x in r] + \
                   [x for r in pb.matrix_basis for x in r]
        return [x for r in ob.matrix_world for x in r] + [x for r in ob.matrix_basis for x in r]
    v = ob.path_resolve(path)
    return [float(x) for x in v] if hasattr(v, "__len__") else [float(v)]
for sname, names in req.items():
    s = SC.get(sname)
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
        pr = {}
        for kind, on, path in P.get("probes", []):
            try:
                pr["%%s|%%s|%%s" %% (kind, on, path)] = probe(kind, on, path)
            except Exception:
                pass
    out["scenes"][sname] = got
    out["probes"][sname] = pr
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
        self.attempts = 0
        self.timeout = None


def _chain(obj):
    o, seen = obj, 0
    while o is not None and seen < 32:
        yield o
        o, seen = o.parent, seen + 1


def _needs_scripts(obj, skip=()):
    """Could this object's transform depend on a Python-expression driver? Its own
    or an ancestor's scripted non-simple driver (except those in ``skip``, replaced
    by a trusted session result), a constraint (whose target may be driven), or
    vertex parenting (the parent's geometry may be driven)."""
    for o in _chain(obj):
        ad = o.animation_data
        for fc in (getattr(ad, "drivers", []) if ad else []):
            d = fc.driver
            if fc.mute or getattr(d, "type", "SCRIPTED") != "SCRIPTED" \
                    or getattr(d, "is_simple_expression", False):
                continue
            if (o.name, fc.data_path, fc.array_index) not in skip:
                return True
        if any((not c.mute) and c.influence > 0.0 for c in o.constraints):
            return True
        if str(getattr(o, "parent_type", "")).startswith("VERTEX"):
            return True
    return False


def _why(obj, why):
    for o in _chain(obj):
        if o.name in why:
            return why[o.name]
    return W_NONE


# --- GUARD-01: reuse of the session's own Python-driver results ------------------
_MATH_FUNCS = frozenset((
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
    "exp", "log", "log10", "log2", "sqrt", "pow", "floor", "ceil", "fabs", "fmod",
    "copysign", "hypot", "degrees", "radians", "trunc"))
_BUILTIN_FUNCS = frozenset(("abs", "min", "max", "round", "float", "int", "bool", "pow"))
_BL_FUNCS = frozenset(("clamp", "lerp", "smoothstep"))
_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
_OK_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
             ast.Call, ast.Name, ast.Constant, ast.Load, ast.operator, ast.unaryop,
             ast.boolop, ast.cmpop)
_PROP_PATH = re.compile(
    r'^(?:pose\.bones\["[^"\\]*"\]\.)?(?:(?:delta_)?(?:location|rotation_euler|'
    r'rotation_quaternion|scale)|rotation_axis_angle|\["[^"\\]*"\])$')


def _known_funcs(name):
    """The genuine function objects a trusted name may be bound to."""
    out = []
    if name in _MATH_FUNCS:
        out.append(getattr(math, name))
    if name in _BUILTIN_FUNCS:
        out.append(getattr(builtins, name))
    if name in _BL_FUNCS:
        try:
            import bl_math
            out.append(getattr(bl_math, name))
        except Exception:
            pass
    return out


def _trusted_name(name, ns, bdict, call):
    if call:
        want = _known_funcs(name)
        if not want:
            return False
        if name in ns:
            return any(ns[name] is w for w in want)
        return name in _BUILTIN_FUNCS and any(bdict.get(name) is w for w in want)
    if name in _CONSTS:
        v = ns.get(name, None)
        return type(v) is float and v == _CONSTS[name]
    return False


def pure_expression(expr, var_names, ns=None):
    """True only if a scripted driver's ``expr`` is PROVABLY a pure function of its
    own variables and ``frame``: arithmetic, comparisons, conditionals, numeric
    literals, and calls to the genuine math/builtin functions (verified by identity
    in the driver namespace, so a script that rebinds ``sin`` is not trusted). The
    expression is only parsed, NEVER evaluated."""
    if ns is None:
        try:
            import bpy as _b
            ns = _b.app.driver_namespace
        except Exception:
            ns = {}
    if not isinstance(expr, str) or len(expr) > 2000:
        return False
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except Exception:
        return False
    bi = ns.get("__builtins__", builtins) if hasattr(ns, "get") else builtins
    bdict = bi if isinstance(bi, dict) else getattr(bi, "__dict__", {})
    var_names = set(var_names)
    calls = set()
    for node in ast.walk(tree):
        if not isinstance(node, _OK_NODES):
            return False
        if isinstance(node, ast.Constant) and type(node.value) not in (int, float, bool):
            return False
        if isinstance(node, ast.Call):
            if (not isinstance(node.func, ast.Name) or node.keywords
                    or node.func.id in var_names or node.func.id == "frame"):
                return False
            if not _trusted_name(node.func.id, ns, bdict, True):
                return False
            calls.add(id(node.func))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) not in calls:
            if node.id in var_names or node.id == "frame":
                continue
            if not _trusted_name(node.id, ns, bdict, False):
                return False
    return True


def _var_probes(var):
    """Inputs a driver variable reads, as probes the isolated Blender can re-read in
    the other scene; None if an input is not provably comparable."""
    t = getattr(var, "type", "")
    if t == "SINGLE_PROP":
        tg = var.targets[0]
        if getattr(tg, "id_type", "") != "OBJECT" or tg.id is None:
            return None
        if not _PROP_PATH.match(tg.data_path or ""):
            return None
        return [("prop", tg.id.name, tg.data_path)]
    n = {"TRANSFORMS": 1, "LOC_DIFF": 2, "ROTATION_DIFF": 2}.get(t)
    if n is None:
        return None
    out = []
    for tg in list(var.targets)[:n]:
        ob = tg.id
        if ob is None or getattr(ob, "type", None) is None:
            return None
        bone = tg.bone_target or ""
        if bone and (ob.pose is None or bone not in ob.pose.bones):
            return None
        out.append(("mw", ob.name, bone))
    return out


def session_probe(kind, obj_name, path):
    """The session's own value of a probe (originals hold the open scene's result)."""
    ob = bpy.data.objects[obj_name]
    if kind == "mw":
        if path:
            pb = ob.pose.bones[path]
            return [x for r in (ob.matrix_world @ pb.matrix) for x in r] + \
                   [x for r in pb.matrix_basis for x in r]
        return [x for r in ob.matrix_world for x in r] + [x for r in ob.matrix_basis for x in r]
    v = ob.path_resolve(path)
    return [float(x) for x in v] if hasattr(v, "__len__") else [float(v)]


def _same_time(a, b):
    try:
        return (a.frame_current == b.frame_current
                and abs(a.frame_subframe - b.frame_subframe) < 1e-9
                and a.render.frame_map_old == b.render.frame_map_old
                and a.render.frame_map_new == b.render.frame_map_new)
    except Exception:
        return False


def trusted_driver_values(scenes, open_scene=None, view_layer=None):
    """GUARD-01: Python-driver results the user's OWN session already computed that
    provably apply to every scene in ``scenes``. Returns ``(inject, probes, why)``:
    ``inject[obj] = [[data_path, index, value], ...]``; ``probes`` are the inputs the
    isolated Blender must re-read (their values must match the session's for the
    reuse to stand); ``why[obj]`` says why a Python driver on ``obj`` was not reused.
    Nothing is executed: expressions are parsed only."""
    inject, probes, why = {}, set(), {}
    if open_scene is None:
        open_scene = getattr(bpy.context, "scene", None)
    if view_layer is None:
        view_layer = getattr(bpy.context, "view_layer", None)
    if eval_block(open_scene, active=True):
        # The open scene's results can't be brought up to date without risking
        # its caches (AUDIT-01 round 8), so none of them is trusted for reuse.
        return inject, probes, why
    try:
        if view_layer is not None and open_scene is not None:
            bpy.context.evaluated_depsgraph_get()   # results are current
    except Exception:
        pass
    same = open_scene is not None and all(_same_time(sc, open_scene) for sc in scenes)
    for ob in bpy.data.objects:
        ad = ob.animation_data
        for fc in (ad.drivers if ad else []):
            d = fc.driver
            if fc.mute or d.type != "SCRIPTED" or d.is_simple_expression:
                continue
            reason = None
            if view_layer is None or view_layer.objects.get(ob.name) != ob:
                reason = W_NOT_OPEN
            elif not same:
                reason = W_FRAME
            elif getattr(d, "use_self", False) or not pure_expression(
                    d.expression, [v.name for v in d.variables]):
                reason = W_EXPR
            elif not d.is_valid:
                reason = W_BLOCKED
            elif not _PROP_PATH.match(fc.data_path or ""):
                reason = W_INPUT
            pr = []
            if reason is None:
                for var in d.variables:
                    got = _var_probes(var)
                    if got is None:
                        reason = W_INPUT
                        break
                    pr.extend(got)
            value = None
            if reason is None:
                try:
                    v = ob.path_resolve(fc.data_path)
                    v = v[fc.array_index] if hasattr(v, "__len__") else v
                    if type(v) not in (int, float) or not math.isfinite(v):
                        raise ValueError
                    value = float(v)
                except Exception:
                    reason = W_INPUT
            if reason is not None:
                why.setdefault(ob.name, reason)
                continue
            inject.setdefault(ob.name, []).append([fc.data_path, fc.array_index, value])
            probes.update(pr)
    return inject, sorted(probes), why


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


def _inject_holds(data, req, inject, probes):
    """A reused session result stands only if the isolated Blender put every one in
    place AND re-read every input with the session's own value in every scene."""
    if not inject:
        return True
    if data.get("inject_fail"):
        return False
    allp = data.get("probes") if isinstance(data.get("probes"), dict) else {}
    for s in req:
        got = allp.get(s) if isinstance(allp.get(s), dict) else {}
        for kind, on, path in probes:
            v = got.get("%s|%s|%s" % (kind, on, path))
            try:
                mine = session_probe(kind, on, path)
                if not isinstance(v, list) or len(v) != len(mine) or any(
                        not isinstance(a, (int, float)) or abs(float(a) - b) > 1e-5
                        for a, b in zip(v, mine)):
                    return False
            except Exception:
                return False
    return True


def evaluate(requests, timeout=TIMEOUT, runner=None, trusted=None):
    """``requests``: ``{scene_name: [object, ...]}`` (original objects of scenes that
    are not open). Returns an EvalResult. Never raises; any failure leaves every
    requested object in ``unknown`` with a reason."""
    res = EvalResult()
    req = {s: sorted({o.name for o in objs}) for s, objs in requests.items() if objs}
    if not req:
        return res
    objs_by_name = {o.name: o for objs in requests.values() for o in objs}

    def fail_all(cause):
        res.error = cause
        reason = failed_reason(cause)
        for s, names in req.items():
            res.unknown.setdefault(s, {}).update({n: reason for n in names})

    if trusted is None:
        try:
            scs = [bpy.data.scenes[s] for s in req]
            trusted = trusted_driver_values(scs)
        except Exception:
            trusted = ({}, [], {})
    inject, probes, why = trusted
    skip = {(o, dp, ix) for o, items in inject.items() for dp, ix, _v in items}
    binary = _binary()
    if runner is None and not os.path.isfile(binary):
        fail_all(C_NO_BINARY)
        return res
    cap = int(MAX_SNAPSHOT_MB) * 1048576
    try:
        on_disk = os.path.getsize(bpy.data.filepath) if bpy.data.filepath else 0
    except OSError:
        on_disk = 0
    if on_disk > cap:
        # The saved file alone is past the cap (a snapshot is uncompressed, so at
        # least as large): don't write a copy of it at all.
        fail_all(C_TOO_LARGE % (on_disk // 1048576, MAX_SNAPSHOT_MB))
        return res
    risky = snapshot_would_touch_project()
    if risky:
        # Fail closed: no snapshot, so nothing in the project is written; the
        # objects stay Couldn't verify, with the reason.
        fail_all(C_CACHES % ("%d.%d" % tuple(bpy.app.version[:2]),
                             ", ".join(risky[:5])))
        return res
    if runner is None:
        # AUDIT-01 round 8 (CI-measured on 4.2.9, 4.5.9 and 5.0.1): with an edit
        # still pending in a background session, writing the session copy makes
        # Blender rewrite the current frame's unbaked disk-cache file in the
        # project. Only the interactive app is known to have no pending edit when
        # Failsafe runs, so elsewhere unbaked disk caches mean no copy is written.
        blk = eval_block(getattr(bpy.context, "scene", None), active=True)
        if blk:
            fail_all(blk)
            return res
    from . import protect
    try:
        tmp = protect.new_workdir("eval")
    except Exception as exc:
        fail_all(C_SAVE % _short(exc))
        return res
    try:
        snap = os.path.join(tmp, "snapshot.blend")
        try:
            dirs = session_cache_dirs()
        except Exception as exc:
            fail_all(C_SAVE % ("its caches couldn't be listed: %s" % _short(exc)))
            return res
        try:
            # The session's cache folders too (AUDIT-01 round 10): the copy may
            # not be written in, or over, any of them.
            protect.overlap_check(([bpy.data.filepath] if bpy.data.filepath
                                   else []) + list(dirs), [tmp])
            # Blender saves by NAME: the throwaway folder must still be the
            # folder made (no link or other folder put at its name).
            protect.verify_held(tmp)
        except protect.Refused as exc:
            fail_all(C_PROTECT % exc.reason)
            return res
        try:
            before = cache_state(dirs)
        except Exception as exc:
            fail_all(C_SAVE % ("its caches couldn't be listed: %s" % _short(exc)))
            return res
        try:
            write_snapshot(snap)
            protect.verify_held(tmp)
            size = os.path.getsize(snap)
        except protect.Refused as exc:
            fail_all(C_PROTECT % exc.reason)
            return res
        except Exception as exc:
            fail_all(C_SAVE % _short(exc))
            return res
        changed = state_changes(before, cache_state(dirs))
        if changed:
            fail_all(C_SNAP_TOUCHED % ", ".join(changed[:3]))
            return res
        if size > cap:
            fail_all(C_TOO_LARGE % (size // 1048576, MAX_SNAPSHOT_MB))
            return res
        t = scaled_timeout(timeout, size)
        res.timeout = t
        payload = {"req": req, "inject": inject, "probes": [list(p) for p in probes],
                   "snap": snap}
        argv = [binary, "-b", "--factory-startup", "--python-expr", _CHILD,
                "--", json.dumps(payload, ensure_ascii=True)]
        run = runner if runner is not None else contained_runner(tmp)
        data, cause = None, C_NO_RESULT
        for _attempt in range(1 + max(0, int(RETRIES))):
            res.attempts += 1
            rc = None
            try:
                out = run(argv, t)
            except subprocess.TimeoutExpired:
                # Not transient: a retry would only double the wait.
                cause = C_TIMEOUT % t
                break
            except protect.Refused as exc:
                # Not transient either: no unprotected fallback.
                cause = C_PROTECT % exc.reason
                break
            except Exception as exc:
                cause = C_START % _short(exc)
                continue
            if isinstance(out, tuple):
                out, rc = out[0], (out[1] if len(out) > 1 else None)
            data = _parse(out if isinstance(out, str) else "")
            if data is not None:
                break
            cause = C_CRASH % rc if rc not in (None, 0) else C_NO_RESULT
        if data is None:
            fail_all(cause)
            return res
        rem = data.get("remaining_py")
        # Python drivers left in the isolated Blender were switched off (never run);
        # anything they could affect is unverified. A missing count fails closed.
        blocked = not (type(rem) is int and rem == 0) or bool(data.get("autoexec_fail"))
        scenes = data.get("scenes") if isinstance(data.get("scenes"), dict) else {}
        inject_ok = _inject_holds(data, req, inject, probes)
        if not inject_ok:
            skip = set()
        for s, names in req.items():
            got = scenes.get(s) if isinstance(scenes.get(s), dict) else {}
            for n in names:
                v = got.get(n)
                ob = objs_by_name.get(n)
                if not isinstance(v, dict):
                    lu = data.get("libs_unread")
                    res.unknown.setdefault(s, {})[n] = R_MISSING + (
                        " (a linked library couldn't be read there: %s)"
                        % ", ".join(str(x) for x in lu[:3])
                        if isinstance(lu, list) and lu else "")
                elif ob is not None and inject and not inject_ok and _needs_scripts(ob):
                    res.unknown.setdefault(s, {})[n] = "%s; %s" % (R_PY_DRIVER, W_INPUT_DIFF)
                elif (blocked and ob is not None and _needs_scripts(ob, skip)) \
                        or not v.get("drivers_ok", True):
                    res.unknown.setdefault(s, {})[n] = "%s; %s" % (
                        R_PY_DRIVER, _why(ob, why) if ob is not None else W_NONE)
                else:
                    try:
                        res.values.setdefault(s, {})[n] = {
                            "mw": Matrix(v["mw"]), "mb": Matrix(v["mb"]),
                            "scale": Vector(v["scale"]), "dims": Vector(v["dims"])}
                    except Exception:
                        res.unknown.setdefault(s, {})[n] = R_MISSING
        return res
    finally:
        try:
            protect.verify_held(tmp)
            moved = False
        except protect.Refused:
            moved = True
        if moved:
            # Something else is at its name now: never touched, never silent.
            protect._note_left(tmp, "a copy of your session; the folder was "
                               "replaced or moved while in use, so nothing at its "
                               "name was touched")
        elif not protect.rmtree_force(tmp) and \
                not any(x.startswith(tmp) for x in protect.CLEANUP_LEFT):
            # Never silent (AUDIT-01 round 10): it holds a copy of the session.
            protect._note_left(tmp, "a copy of your session; couldn't be removed")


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
