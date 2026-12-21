# SPDX-License-Identifier: GPL-3.0-or-later
"""Check engine: result model, check registry, and the scan driver.

Design rules (from Phase 0, see repo PHASE0_REPORT.md):
  * Five statuses only: PASS / WARNING / FAIL / UNKNOWN / NOT APPLICABLE.
  * Never report a false PASS. Where Blender cannot prove a thing, report
    UNKNOWN, not PASS.
  * Read-only. No scene edits, no file writes, no network.

Every check is a plain function ``run(ctx) -> list[Result]`` registered with the
``@check(...)`` decorator. The same functions run in the GUI operator and in the
headless test harness, so they must not touch the UI.
"""


class Status:
    PASS = "PASS"
    WARNING = "WARNING"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NA = "NOT APPLICABLE"


# User-facing wording. The INTERNAL status values above are the machine contract
# (JSON, CLI exit logic, tests) and never change. Only the words shown to a
# person are mapped here — "UNKNOWN" reads like the tool shrugged, so people see
# "Couldn't verify" instead (it means "not enough evidence to confirm", NOT
# "something is wrong"). Keep JSON/CLI on the raw Status strings.
DISPLAY_LABEL = {
    Status.PASS: "Pass",
    Status.WARNING: "Warning",
    Status.FAIL: "Fail",
    Status.UNKNOWN: "Couldn't verify",
    Status.NA: "Not applicable",
}


def label(status):
    """The user-facing word for a status (never used in JSON/CLI machine output)."""
    return DISPLAY_LABEL.get(status, status)


# Higher = more important. Used to roll per-object results up to a per-check
# status and to sort the report.
SEVERITY = {
    Status.FAIL: 4,
    Status.WARNING: 3,
    Status.UNKNOWN: 2,
    Status.NA: 1,
    Status.PASS: 0,
}

GROUP_SETUP = "Physics Setup"
GROUP_CACHE = "Simulation Caches"
GROUP_RENDER = "Render Readiness"
GROUPS = (GROUP_SETUP, GROUP_CACHE, GROUP_RENDER)

# A scene's role in the render (see render_roles): it is RENDERED (it needs its own
# camera and output), it is only a background SET of a rendered scene, or it is not
# part of the render at all (a sim or utility scene).
ROLE_RENDER = "render"
ROLE_SET = "set"


class Result:
    """One finding. ``object_name`` is optional (scene-wide findings omit it)."""

    __slots__ = ("check_id", "check_name", "group", "status", "message",
                 "object_name", "hint", "scene", "scenes")

    def __init__(self, check_id, check_name, group, status, message,
                 object_name=None, hint=""):
        # The scene(s) the finding came from (PHYS-04/04d), set by run_all. JSON
        # schema 2 carries them as structured ``scene`` / ``scenes`` fields; the
        # message keeps its human-readable "Scene 'X': " prefix as well.
        self.scene = None
        self.scenes = []
        self.check_id = check_id
        self.check_name = check_name
        self.group = group
        self.status = status
        self.message = message
        self.object_name = object_name
        self.hint = hint

    def as_dict(self):
        return {
            "check_id": self.check_id,
            "check_name": self.check_name,
            "group": self.group,
            "status": self.status,
            "message": self.message,
            "object_name": self.object_name,
            "hint": self.hint,
        }

    def __repr__(self):
        who = " [%s]" % self.object_name if self.object_name else ""
        return "<%s #%d %s%s: %s>" % (self.status, self.check_id,
                                      self.check_name, who, self.message)


# Ordered registry of (meta, func). Populated by the @check decorator at import.
CHECKS = []


class CheckMeta:
    __slots__ = ("id", "name", "group", "func",
                 "name_bad", "name_warn", "name_unknown", "name_na")

    def __init__(self, id, name, group, func, name_bad=None, name_warn=None,
                 name_unknown=None, name_na=None):
        self.id = id
        self.name = name                  # shown on PASS (positive)
        self.name_bad = name_bad          # shown on FAIL (and WARNING, unless…)
        self.name_warn = name_warn        # …a WARNING-specific headline is given
        self.name_unknown = name_unknown  # shown on UNKNOWN ("couldn't verify")
        self.name_na = name_na            # shown on NOT APPLICABLE (neutral)
        self.group = group
        self.func = func


def check(id, name, group, name_bad=None, name_warn=None, name_unknown=None,
          name_na=None):
    """Register a check function. Keeps CHECKS sorted by id.

    The display layer must never make a stronger claim than the verification. So
    each check can carry a headline per status, and ``display_name`` picks it:

      * PASS      -> ``name``        (the green positive statement)
      * FAIL      -> ``name_bad``    (a definite problem)
      * WARNING   -> ``name_warn`` if given, else ``name_bad``
      * UNKNOWN   -> ``name_unknown``  ("… couldn't be verified") — NOT the
                     positive ``name``; an unverified thing is never stated as a
                     fact, even with a blue "?" icon.
      * N/A       -> ``name_na`` if given, else ``name``

    ``name`` is always truthful for PASS; the others default sensibly so a check
    only needs to spell out the variants that would otherwise over-claim.
    """
    def deco(func):
        CHECKS.append(CheckMeta(id, name, group, func, name_bad, name_warn,
                                name_unknown, name_na))
        CHECKS.sort(key=lambda m: m.id)
        return func
    return deco


# Last-resort UNKNOWN headline. A check that lands on UNKNOWN without its own
# name_unknown (e.g. it threw an exception) must NEVER borrow the positive title —
# that reads as reassurance for an unverified result (the V01 bug). Fall back to a
# neutral truthful phrase instead of ``name``. (R23)
_GENERIC_UNKNOWN = "Couldn't verify this check"


def display_name(meta, status):
    """The headline to show for a check given its (worst) status — never a
    stronger assertion than the status justifies."""
    if status == Status.FAIL:
        return meta.name_bad or meta.name
    if status == Status.WARNING:
        return meta.name_warn or meta.name_bad or meta.name
    if status == Status.UNKNOWN:
        return meta.name_unknown or _GENERIC_UNKNOWN
    if status == Status.NA:
        return meta.name_na or meta.name
    return meta.name


def _mk(meta):
    """Return a Result factory bound to a check's id/name/group."""
    def make(status, message, object_name=None, hint=""):
        return Result(meta.id, meta.name, meta.group, status, message,
                      object_name, hint)
    return make


class ScanContext:
    """Lightweight, stable wrapper over ONE scene for one scan (PHYS-04).

    bpy.context does not accept arbitrary attributes, so the per-scan cache
    stash lives here. Checks read ``scene`` and ask for evaluated data through
    ``evaluated_depsgraph_get()`` (the scene's primary view layer) or
    ``depsgraph_for(obj)`` (a render view layer in which ``obj`` is actually
    evaluated). Depsgraphs are built LAZILY and only for what a check asks for,
    so a scene no check needs evaluated costs nothing.

    Constructed with a Blender context (the original signature), it targets that
    context's scene and view layer and reuses the context's evaluated depsgraph —
    byte-for-byte the pre-PHYS-04 behaviour. ``scene=`` / ``view_layer=`` target
    another scene without changing what the user has open.
    """

    __slots__ = ("scene", "view_layer", "_context", "_dg", "_layer_dgs",
                 "_failsafe_caches", "hash_verify", "role", "_active", "_block")

    def __init__(self, context, hash_verify=None, scene=None, view_layer=None):
        from . import scene_eval
        self._context = context
        self._active = scene is None
        if scene is None:
            self.scene = context.scene
            self.view_layer = getattr(context, "view_layer", None)
        else:
            self.scene = scene
            self.view_layer = view_layer
        # Nothing is evaluated here: the graph is asked for on first use, and only
        # when that can't touch the project's caches (AUDIT-01 round 8).
        self._dg = None
        self._block = scene_eval.eval_block(self.scene, active=self._active)
        self._layer_dgs = {}
        self._failsafe_caches = None
        # Render role (ROLE_RENDER / ROLE_SET / None); run_all sets it. A context
        # built directly (tests, the open scene) defaults to "rendered".
        self.role = ROLE_RENDER
        # Precomputed cache-hash verification (cachehash.HashReport) for #27, or
        # None when the caller didn't run the (expensive, on-demand) hashing. #27
        # reports "not run" rather than implying anything was verified.
        self.hash_verify = hash_verify

    def evaluated_depsgraph_get(self):
        if self._dg is None:
            if self._block:
                raise EvalBlocked(self._block)
            if self._active:
                self._dg = self._context.evaluated_depsgraph_get()
            else:
                self._dg = _layer_depsgraph(self._context, self.scene, self.view_layer)
        return self._dg

    def depsgraph_for(self, obj):
        """The evaluated depsgraph to read ``obj``'s evaluated data from: the primary
        view layer's if ``obj`` is evaluated there, else the first render-enabled
        view layer of this scene that contains it (an object in a collection
        excluded from the primary layer is NOT evaluated there, so reading it from
        that depsgraph would silently see un-modified geometry). Falls back to the
        primary depsgraph."""
        layers = scene_render_layers(self.scene, self.view_layer)
        for vl in layers:
            try:
                present = obj.name in vl.objects
            except Exception:
                present = False
            if not present:
                continue
            if vl is self.view_layer or (self.view_layer is not None
                                         and vl.name == self.view_layer.name):
                return self.evaluated_depsgraph_get()
            dg = self._layer_dgs.get(vl.name)
            if dg is None:
                # Another view layer's graph is a NEW graph: judged as one.
                from . import scene_eval
                why = scene_eval.eval_block(self.scene, active=False)
                if why:
                    raise EvalBlocked(why)
                dg = _layer_depsgraph(self._context, self.scene, vl)
                self._layer_dgs[vl.name] = dg
            return dg
        return self.evaluated_depsgraph_get()


class EvalBlocked(BaseException):
    """Raised instead of evaluating a dependency graph that could change the
    project's caches. A BaseException on purpose: a check's own ``except
    Exception`` fallback must not turn it into a verdict; ``run_scene_checks``
    reports the check as UNKNOWN with the reason."""

    def __init__(self, reason):
        BaseException.__init__(self, reason)
        self.reason = reason


EVAL_BLOCKED_HINT = ("Nothing was evaluated, so nothing in the project changed. "
                     "Bake the simulation caches, or run the batch scan, which checks "
                     "a protected copy.")


def _layer_depsgraph(context, scene, view_layer):
    """An evaluated depsgraph for (scene, view_layer) WITHOUT changing the scene or
    view layer the user has open: a temporary context override asks Blender to
    build and evaluate that pair's depsgraph (runtime data only — the .blend is not
    modified and is not marked dirty)."""
    import bpy
    if view_layer is None:
        view_layer = scene.view_layers[0]
    base = context if hasattr(context, "temp_override") else bpy.context
    with base.temp_override(scene=scene, view_layer=view_layer):
        return bpy.context.evaluated_depsgraph_get()


def scene_render_layers(scene, primary=None):
    """The view layers of ``scene`` to treat as rendered, primary first: every
    layer with "Use for Rendering" on. A scene with none enabled still has its
    primary (or first) layer scanned — nothing is ever skipped silently."""
    layers = []
    if primary is not None:
        layers.append(primary)
    for vl in scene.view_layers:
        if getattr(vl, "use", True) and all(vl.name != x.name for x in layers):
            layers.append(vl)
    if not layers and len(scene.view_layers):
        layers.append(scene.view_layers[0])
    return layers


class ScanTarget:
    """One scene of a scan and the view layers covered in it (PHYS-04)."""

    __slots__ = ("scene", "view_layer", "layers", "active")

    def __init__(self, scene, view_layer, layers, active):
        self.scene = scene
        self.view_layer = view_layer        # primary layer (depsgraph default)
        self.layers = layers                # every view layer covered, primary first
        self.active = active                # the scene the user has open


def scan_targets(context, scenes=None):
    """The scan scope: EVERY scene of the file (or ``scenes``), the open scene first,
    each with its render view layers. A file's other scenes — a separate sim scene,
    a background set, a compositor source — hold physics and caches a render
    depends on, so a scan that looked only at the open scene could call a broken
    file clean."""
    import bpy
    active = context.scene
    active_vl = getattr(context, "view_layer", None)
    if scenes is None:
        try:
            scenes = list(bpy.data.scenes)
        except Exception:
            scenes = [active]
    ordered = [active] + [s for s in scenes if s != active]
    out = []
    for sc in ordered:
        if sc == active:
            vl = active_vl if active_vl is not None else (
                sc.view_layers[0] if len(sc.view_layers) else None)
        else:
            vl = next((v for v in sc.view_layers if getattr(v, "use", True)),
                      sc.view_layers[0] if len(sc.view_layers) else None)
        out.append(ScanTarget(sc, vl, scene_render_layers(sc, vl), sc == active))
    return out


def render_roles(scene):
    """``{scene_name: role}`` for a render of ``scene``: it and every compositor
    Render Layers source scene are RENDERED (each renders through its own camera);
    background-set scenes are SETs (drawn through the main scene's camera). Built
    from the same walk as ``render_dependency_scenes``."""
    roles = {}
    s = getattr(scene, "background_set", None)
    seen = 0
    while s is not None and seen < 64:
        roles.setdefault(s.name, ROLE_SET)
        s = getattr(s, "background_set", None)
        seen += 1
    for dep in render_dependency_scenes(scene):
        if dep.name not in roles or dep == scene:
            roles[dep.name] = ROLE_RENDER
    roles[scene.name] = ROLE_RENDER
    # A scene that is BOTH a set and a compositor source renders: ROLE_RENDER wins.
    for dep in _compositor_sources(scene):
        roles[dep.name] = ROLE_RENDER
    return roles


def _compositor_sources(scene):
    tree = None
    try:
        tree = getattr(scene, "compositing_node_group", None)
    except Exception:
        tree = None
    if tree is None:
        try:
            tree = scene.node_tree if getattr(scene, "use_nodes", False) else None
        except Exception:
            tree = None
    out = []
    if tree is not None:
        try:
            for node in tree.nodes:
                if node.bl_idname == "CompositorNodeRLayers":
                    sc = getattr(node, "scene", None)
                    if sc is not None and all(sc != x for x in out):
                        out.append(sc)
        except Exception:
            pass
    return out


def render_dependency_scenes(scene):
    """The scenes a render of ``scene`` actually reads: ``scene`` itself, its
    background-set chain, and every scene a compositor Render Layers node pulls
    from. Used by the render-time check, which must cover what is rendered, not
    only the scene the render was started from."""
    seen = []

    def add(s):
        if s is not None and all(s != x for x in seen):
            seen.append(s)
            return True
        return False

    add(scene)
    s = getattr(scene, "background_set", None)
    while s is not None and add(s):
        s = getattr(s, "background_set", None)
    tree = None
    try:
        tree = getattr(scene, "compositing_node_group", None)   # Blender 5.x
    except Exception:
        tree = None
    if tree is None:
        try:
            tree = scene.node_tree if getattr(scene, "use_nodes", False) else None
        except Exception:
            tree = None
    if tree is not None:
        try:
            for node in tree.nodes:
                if node.bl_idname == "CompositorNodeRLayers":
                    add(getattr(node, "scene", None))
        except Exception:
            pass
    return seen


# Stable message emitted for a check that RAISES (see run_all). The certification
# gate (tests/gate_check.CHECK_INTERNAL_ERROR) matches a substring of this to
# reject a scan where a check failed internally, distinct from a legitimate
# "Couldn't verify" UNKNOWN (R22). Detection anchors on THIS message, not the
# traceback below (truncated to its tail, so a long traceback loses its header):
# an in-suite regression asserts the gate marker stays a substring of it.
CHECK_INTERNAL_ERROR_MSG = ("This check could not run (internal error). "
                            "Please report it.")


# Checks whose verdict depends on an object's world transform (scale, rotation,
# size, position). In a scene that is NOT open, Blender does not write animated /
# driven / constrained transforms back to the stored objects, and evaluating that
# scene's animation read-only is not possible through the Python API (a frame
# change writes into the shared original objects). PHYS-04a interim guard: for an
# object whose transform may be stale there, these checks report "Couldn't verify"
# instead of a PASS computed from stored values. Exact values are PHYS-04a.
TRANSFORM_DEPENDENT_CHECKS = frozenset({1, 2, 3, 8, 9, 10, 11, 16})

STALE_TRANSFORM_MSG = ("This object's transform couldn't be evaluated in a scene "
                       "that isn't open")
STALE_TRANSFORM_HINT = ("Open this scene and scan again to check this object's "
                        "transform.")


def stale_message(reason=None):
    """The guard's finding text; ``reason`` says why the isolated evaluation
    (PHYS-04a) could not supply the value."""
    return STALE_TRANSFORM_MSG + (": %s." % reason if reason else ".")


def evaluate_non_open(scenes):
    """PHYS-04a: exact transforms for the possibly-stale physics objects (and their
    parents) of ``scenes`` (scenes that are NOT open), via one isolated Blender
    run. Returns ``{scene_name: (values, unknown)}``; empty when nothing needs it."""
    from . import scene_eval
    req = {}
    for sc in scenes:
        objs = []
        for o in _stale_transform_objects(sc):
            p, n = o, 0
            while p is not None and n < 32:
                objs.append(p)
                p, n = p.parent, n + 1
        if objs:
            req[sc.name] = objs
    if not req:
        return {}
    res = scene_eval.evaluate(req)
    return {name: (res.values.get(name, {}), res.unknown.get(name, {}))
            for name in req}


def _is_rigid(o):
    return getattr(o, "rigid_body", None) is not None


def _is_fluid(o):
    return any(m.type == "FLUID" for m in getattr(o, "modifiers", []))


# Which objects each transform-dependent check actually examines — the guard only
# questions a check about objects it looks at (no "Couldn't verify" noise on, say,
# the rigid-body overlap check because a cloth is animated).
_GUARD_SCOPE = {
    1: None, 8: None, 9: None,          # every physics object
    2: _is_rigid, 3: _is_rigid, 10: _is_rigid, 11: _is_rigid,
    16: _is_fluid,
}


def _stale_transform_objects(scene):
    """Physics objects of ``scene`` whose stored transform may be stale."""
    from . import util
    out = []
    for o in scene.objects:
        try:
            if util.is_physics_object(o) and util.transform_may_be_stale(o):
                out.append(o)
        except Exception:
            out.append(o)
    return out


def _safe(pred, o):
    try:
        return bool(pred(o))
    except Exception:
        return True


def run_scene_checks(ctx, is_open=True, evaluated=None):
    """Run every registered check on ONE ScanContext (one scene). ``is_open`` False
    marks a scene that is not the one open in Blender (see
    TRANSFORM_DEPENDENT_CHECKS). ``evaluated`` is ``(values, unknown)`` from
    ``evaluate_non_open`` for this scene: transform-dependent checks then read the
    exactly evaluated transforms, and only objects left in ``unknown`` keep the
    "Couldn't verify" guard. Without it (evaluation not attempted) every
    possibly-stale object keeps the guard."""
    import traceback
    results = []
    stale = None
    reasons = {}
    original_scene = ctx.scene
    eval_scene = None
    if not is_open and evaluated is not None and evaluated[0]:
        from . import scene_eval
        eval_scene = scene_eval.EvaluatedScene(original_scene, evaluated[0])
    for meta in CHECKS:
        mk = _mk(meta)
        swap = (eval_scene is not None and meta.id in TRANSFORM_DEPENDENT_CHECKS)
        try:
            if swap:
                ctx.scene = eval_scene
            out = meta.func(ctx, mk)
        except EvalBlocked as exc:
            out = [mk(Status.UNKNOWN, "Couldn't verify: %s." % exc.reason,
                      hint=EVAL_BLOCKED_HINT)]
        except Exception:
            tb = traceback.format_exc()[-400:]
            out = [mk(Status.UNKNOWN, CHECK_INTERNAL_ERROR_MSG, hint=tb)]
        finally:
            ctx.scene = original_scene
        if not is_open and meta.id in TRANSFORM_DEPENDENT_CHECKS:
            if stale is None:
                stale = _stale_transform_objects(original_scene)
                if evaluated is not None:
                    unknown = evaluated[1]
                    stale = [o for o in stale if o.name in unknown]
                    reasons = dict(unknown)
                else:
                    reasons = {}
            pred = _GUARD_SCOPE.get(meta.id)
            hit = [o.name for o in stale if pred is None or _safe(pred, o)]
            if hit:
                out = list(out or [])
                # A PASS can no longer stand for the whole check: drop scene-wide
                # PASS lines (they assert something about these objects too) and
                # add an explicit "Couldn't verify" per affected object.
                out = [r for r in out
                       if not (r.status == Status.PASS and r.object_name is None)]
                for name in hit:
                    out.append(mk(Status.UNKNOWN, stale_message(reasons.get(name)),
                                  object_name=name, hint=STALE_TRANSFORM_HINT))
        if out:
            results.extend(out)
    return results


def scene_label(names):
    """The prefix that attributes a finding to the scene(s) it came from."""
    if len(names) == 1:
        return "Scene '%s': " % names[0]
    return "Scenes %s: " % ", ".join("'%s'" % n for n in names)


def merge_scene_results(per_scene, n_scenes):
    """Combine per-scene results into one list (PHYS-04).

    ``per_scene`` is ``[(scene_name, [Result, ...]), ...]`` in scan order. A finding
    that is identical in several scenes (an object linked into two scenes, a
    file-wide cache folder) is reported ONCE, attributed to every scene it came
    from; a finding present in every scanned scene is file-wide and carries no
    scene prefix. With one scene, results pass through untouched, so a
    single-scene file reports exactly what it did before PHYS-04."""
    if n_scenes <= 1:
        out = [r for _n, rs in per_scene for r in rs]
        for r in out:
            r.scenes = [r.scene] if r.scene else []
        return out
    order = []
    where = {}
    for name, rs in per_scene:
        for r in rs:
            key = (r.check_id, r.status, r.object_name, r.message, r.hint)
            if key not in where:
                where[key] = []
                order.append((key, r))
            if name not in where[key]:
                where[key].append(name)
    merged = []
    for key, r in order:
        names = where[key]
        if len(names) < n_scenes:
            r.message = scene_label(names) + r.message
        r.scene = names[0]
        r.scenes = list(names)
        merged.append(r)
    return merged


def run_all(context, hash_verify=None, scenes=None):
    """Run every registered check on EVERY scene of the file. Returns a flat
    list[Result].

    A check that raises is reported as a single UNKNOWN result rather than
    aborting the whole scan — one broken check must never hide the others.

    ``hash_verify`` is an optional precomputed ``cachehash.HashReport`` for the
    on-demand cache-hash check (#27); the normal quick scan passes None, so #27
    reports that hashing hasn't been run rather than freezing on gigabytes.

    ``scenes`` restricts the scan to those scenes (the render-time check passes the
    scenes a render depends on); by default every scene in the file is scanned,
    the open one first (PHYS-04). ``context`` may also be a minimal stand-in
    exposing ``scene`` + ``evaluated_depsgraph_get()``: it is then scanned alone."""
    if not hasattr(context, "view_layer") and scenes is None:
        return run_scene_checks(ScanContext(context, hash_verify=hash_verify))
    targets = scan_targets(context, scenes)
    roles = render_roles(context.scene)
    evald = evaluate_non_open([t.scene for t in targets if not t.active])
    per_scene = []
    for t in targets:
        if t.active:
            ctx = ScanContext(context, hash_verify=hash_verify)
        else:
            ctx = ScanContext(context, hash_verify=hash_verify, scene=t.scene,
                              view_layer=t.view_layer)
        ctx.role = roles.get(t.scene.name)
        rs = run_scene_checks(ctx, is_open=t.active,
                              evaluated=None if t.active else evald.get(t.scene.name, ({}, {})))
        for r in rs:
            r.scene = t.scene.name
        per_scene.append((t.scene.name, rs))
    return merge_scene_results(per_scene, len(targets))


def check_status(results, meta):
    """Worst status among a check's results, or NA if it produced none."""
    rs = [r for r in results if r.check_id == meta.id]
    if not rs:
        return Status.NA
    return max((r.status for r in rs), key=lambda s: SEVERITY[s])


def summary_counts(results):
    counts = {Status.FAIL: 0, Status.WARNING: 0, Status.UNKNOWN: 0,
              Status.PASS: 0, Status.NA: 0}
    for m in CHECKS:
        counts[check_status(results, m)] += 1
    return counts
