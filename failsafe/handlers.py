# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in 'check before render' — a read-only, non-cancelling render warning.

When the user turns it on in the add-on preferences, Failsafe runs its scan once
at the start of a render. If it finds problems it prints a clear warning to the
system console (so it also lands in render-farm logs) and leaves a one-line
banner in the panel. It NEVER changes the scene, writes files, touches the
network, or cancels the render — a bug in here must not break a render, so the
whole handler is wrapped in try/except.

"Non-cancelling", not "non-blocking": the scan runs synchronously at render
start, so on a very heavy scene it can add a short delay before rendering begins
— it just never stops or alters the render.

The scan logic lives in ``run_render_check()``, a pure function that reads
nothing from preferences and writes nothing back — so the test harness can drive
it directly. The handler on top is the only part that reads the preference and
updates the UI.
"""
import bpy
from bpy.app.handlers import persistent

from . import engine

# In an installed extension this is "bl_ext.user_default.<id>", which is exactly
# the key Blender files the add-on's preferences under.
ADDON_ID = __package__


def get_prefs():
    """The add-on preferences, or None if they aren't registered (e.g. tests)."""
    try:
        return bpy.context.preferences.addons[ADDON_ID].preferences
    except Exception:
        return None


class _HandlerCtx:
    """Minimal stand-in for a Blender context during a render handler.

    A dependency graph the render itself handed over is used as given (Blender
    built it for the render). Otherwise one is asked for only on first use, and
    only when that is proved not to touch the project's caches: the same rule as
    every other scan (``scene_eval.eval_block``). In a background render an edit
    may still be pending, and refreshing the graph then makes Blender delete
    unbaked disk-cache frames (AUDIT-01 round 9: the automatic pre-render check
    deleted frames 2-9 of a 10-frame cache). When it isn't proved safe the checks
    that need the graph report Couldn't verify, and nothing is evaluated."""

    __slots__ = ("scene", "_dg", "_given")

    def __init__(self, scene, depsgraph):
        self.scene = scene
        self._dg = depsgraph
        self._given = depsgraph is not None

    def evaluated_depsgraph_get(self):
        if self._dg is None:
            from . import scene_eval
            try:
                active = self.scene == bpy.context.scene
            except Exception:
                active = False
            why = scene_eval.eval_block(self.scene, active=active)
            if why:
                raise engine.EvalBlocked(why)
            if not active:
                self._dg = engine._layer_depsgraph(bpy.context, self.scene, None)
            else:
                self._dg = bpy.context.evaluated_depsgraph_get()
        return self._dg


def _fail_lines(results):
    by_id = {m.id: m for m in engine.CHECKS}
    out = []
    for r in results:
        if r.status == engine.Status.FAIL:
            who = (" [%s]" % r.object_name) if r.object_name else ""
            meta = by_id.get(r.check_id)
            title = (engine.display_name(meta, engine.Status.FAIL)
                     if meta else r.check_name)
            out.append("  - %s%s: %s" % (title, who, r.message))
    return out


def render_banner(f, w, u):
    """The panel banner for a render check — a factual summary of the counts.

    Honesty rules (V03 + V08): the banner reflects what was *found*, never the
    user's alert preference. A scene with ANY fail or warning shows the counts
    and is never 'all clear'; a scene with only UNKNOWN results is 'no confirmed
    problems, N unverified' (those are the checks that couldn't be verified — the
    thing a buyer most needs to know). Only a genuinely empty result — no fail,
    no warning, no unknown — is 'all clear'. Crucially this does NOT depend on
    ``include_warnings``: turning off warning *alerts* must never erase warnings
    from the summary."""
    if f > 0 or w > 0:
        return ("Last render check: %d fail, %d warning, %d couldn't verify"
                % (f, w, u))
    if u > 0:
        return "Last render check: no confirmed problems, %d couldn't verify" % u
    return "Last render check: all clear"


def render_check_results(scene, ctx):
    """Results for a render of ``scene`` (PHYS-04). The rendered scene is checked
    through ``ctx`` (the render's own depsgraph), and so is every OTHER scene the
    render reads — its background-set chain and any scene a compositor Render
    Layers node pulls from — because a broken sim there breaks this render too.
    A render that reads only its own scene is checked exactly as before."""
    deps = engine.render_dependency_scenes(scene)
    roles = engine.render_roles(scene)
    primary = engine.run_scene_checks(ctx)
    if len(deps) <= 1:
        return primary
    for r in primary:
        r.scene = scene.name
    per_scene = [(scene.name, primary)]
    evald = engine.evaluate_non_open(deps[1:])
    for other in deps[1:]:
        vl = next((v for v in other.view_layers if getattr(v, "use", True)),
                  other.view_layers[0] if len(other.view_layers) else None)
        octx = engine.ScanContext(bpy.context, scene=other, view_layer=vl)
        octx.role = roles.get(other.name)
        rs = engine.run_scene_checks(octx, is_open=False,
                                     evaluated=evald.get(other.name, ({}, {})))
        for r in rs:
            r.scene = other.name
        per_scene.append((other.name, rs))
    return engine.merge_scene_results(per_scene, len(per_scene))


def run_render_check(scene, depsgraph=None, include_warnings=True, profile=None):
    """Run every check against ``scene`` and summarise it for a pre-render warning.

    Read-only and side-effect-free: it reads no preferences and writes no
    properties (it does read the scene and build the same evaluated data a scan
    does, and the workflow profile chosen in the panel). Returns a dict the handler
    (or a test) can act on.
    """
    # No graph is asked for here: _HandlerCtx asks for it on first use, and only
    # when that is safe (AUDIT-01 round 9).
    ctx = _HandlerCtx(scene, depsgraph)
    from . import protect
    mark = list(protect.CLEANUP_LEFT)
    results = render_check_results(scene, ctx)
    # Never silent (AUDIT-01 round 10): throwaway files that had to stay.
    cleanup = protect.left_note(protect.left_since(mark))
    if profile is None:
        try:
            profile = bpy.context.window_manager.failsafe_profile
        except Exception:
            profile = "default"
    from . import profiles
    try:
        results = profiles.apply(results, profile, at_render=True)
    except ValueError:
        pass                      # an unknown name: judge as the default profile
    counts = engine.summary_counts(results)
    f = counts[engine.Status.FAIL]
    w = counts[engine.Status.WARNING]
    u = counts[engine.Status.UNKNOWN]
    # `problem` is the ESCALATION flag (should we raise the loud, prominent
    # alert?). It honours include_warnings. It is NOT the same as "is the scene
    # clean?" — the banner answers that factually and independently (V08), so a
    # warning-only scene with include_warnings=False is still reported honestly.
    problem = (f > 0) or (include_warnings and w > 0)
    banner = render_banner(f, w, u)
    if cleanup:
        banner = banner + " " + cleanup
        problem = True
    return {
        "fail": f, "warning": w, "unknown": u,
        "problem": problem, "banner": banner,
        "fail_lines": _fail_lines(results) + ([cleanup] if cleanup else []),
        "cleanup": cleanup,
    }


@persistent
def failsafe_render_init(scene, depsgraph=None):
    """Fires once at the start of a render (opt-in). Never cancels the render."""
    wm = None
    try:
        prefs = get_prefs()
        if prefs is None or not getattr(prefs, "check_before_render", False):
            return
        # Mark the banner "running" BEFORE the scan, so if the scan raises the
        # panel can't keep showing an earlier success (V06: no stale banner).
        try:
            wm = bpy.context.window_manager
            wm.failsafe_render_banner = "Render check running…"
            wm.failsafe_render_had_problem = False
        except Exception:
            wm = None

        include_warn = bool(getattr(prefs, "include_warnings", True))
        info = run_render_check(scene, depsgraph, include_warnings=include_warn)

        # Leave the result banner in the panel (a UI property — not scene data).
        try:
            if wm is not None:
                wm.failsafe_render_banner = info["banner"]
                wm.failsafe_render_had_problem = bool(info["problem"])
        except Exception:
            pass

        # Always print a one-line summary so the UNKNOWN (and WARNING) counts are
        # visible in the terminal and farm logs, even when nothing escalates.
        f, w, u = info["fail"], info["warning"], info["unknown"]
        head = ("FAILSAFE render check: %d FAIL, %d WARNING, %d COULDN'T VERIFY"
                % (f, w, u))
        if not info["problem"]:
            # Not escalated — but the tail must still be truthful (V08): never
            # print "all clear" when warnings or unverified checks were found.
            if f == 0 and w == 0 and u == 0:
                tail = " — all clear"
            elif f == 0 and w == 0:
                tail = " — no confirmed problems (%d couldn't verify)" % u
            else:
                tail = (" — warnings present; 'Also warn on warnings' is off, "
                        "so this was not alerted")
            print(head + tail)
            return

        # Confirmed problems: the prominent, detailed warning.
        sep = "=" * 64
        lines = [sep, head, "(problems found right before render)"]
        if info["fail_lines"]:
            lines.append("FAIL:")
            lines.extend(info["fail_lines"])
        lines.append("(Read-only check; the render was NOT stopped.)")
        lines.append(sep)
        print("\n".join(lines))
    except Exception as e:  # never let a check bug break a render
        # Replace any "running…"/stale banner so a crash can't look like success.
        try:
            if wm is not None:
                wm.failsafe_render_banner = ("Render check didn't finish — "
                                             "see console")
                wm.failsafe_render_had_problem = True
        except Exception:
            pass
        try:
            print("Failsafe render check skipped (internal error): %r" % e)
        except Exception:
            pass


class FAILSAFE_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    check_before_render: bpy.props.BoolProperty(
        name="Check before render",
        description=("Run a read-only Failsafe scan at the start of each render "
                     "and warn in the console if there are problems. Never "
                     "changes the scene or stops the render"),
        default=False,
    )
    include_warnings: bpy.props.BoolProperty(
        name="Also warn on warnings",
        description="Warn before render for warnings too, not only hard fails",
        default=True,
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "check_before_render")
        row = layout.row()
        row.enabled = self.check_before_render
        row.prop(self, "include_warnings")


def _ensure_handler(add):
    handlers = bpy.app.handlers.render_init
    present = [h for h in handlers
               if getattr(h, "__name__", "") == "failsafe_render_init"]
    if add and not present:
        handlers.append(failsafe_render_init)
    elif not add:
        for h in present:
            handlers.remove(h)


@persistent
def failsafe_stop_test_renders(*_a):
    """Another file is being opened: running test renders are stopped and their
    throwaway folders removed (AUDIT-01 round 10)."""
    try:
        from . import test_render
        test_render._at_exit()
    except Exception as exc:
        import sys
        print("Failsafe could not stop a test render:", exc, file=sys.stderr)


def register():
    if failsafe_stop_test_renders not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(failsafe_stop_test_renders)
    bpy.utils.register_class(FAILSAFE_AddonPreferences)
    bpy.types.WindowManager.failsafe_render_banner = bpy.props.StringProperty(
        default="")
    bpy.types.WindowManager.failsafe_render_had_problem = bpy.props.BoolProperty(
        default=False)
    _ensure_handler(True)


def unregister():
    failsafe_stop_test_renders()
    try:
        bpy.app.handlers.load_pre.remove(failsafe_stop_test_renders)
    except ValueError:
        pass
    _ensure_handler(False)
    try:
        del bpy.types.WindowManager.failsafe_render_had_problem
        del bpy.types.WindowManager.failsafe_render_banner
    except Exception:
        pass
    bpy.utils.unregister_class(FAILSAFE_AddonPreferences)
