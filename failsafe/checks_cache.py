# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulation-cache checks (17-27).

The headline differentiator: we never trust Blender's "baked" flags. We look at
the files on disk and report UNKNOWN wherever the truth cannot be established
(unsaved file, packed Geometry Nodes bake, memory cache).

Checks #17–#20 all read ONE authoritative verdict (``cache_inspect.cache_status``)
that compares the files on disk against the entire required frame range, so they
can never contradict each other — a missing first, middle or last frame fails
every one of them, not none.
"""
import math
import os

import bpy

from . import location

from .engine import check, Status, GROUP_CACHE
from . import cache_inspect as ci
from . import baseline as bl
from . import cachehash as ch


def _caches(ctx):
    # enumerate once per scan and stash on ctx to avoid rescanning the disk.
    cached = getattr(ctx, "_failsafe_caches", None)
    if cached is None:
        cached = ci.enumerate_caches(ctx.scene)
        try:
            ctx._failsafe_caches = cached
        except Exception:
            pass
    return cached


def _missing_summary(missing):
    if not missing:
        return ""
    preview = ", ".join(str(g) for g in missing[:8])
    more = "" if len(missing) <= 8 else " …(+%d more)" % (len(missing) - 8)
    return preview + more


# -------------------------------------------------------------------- 17 ----
@check(17, "Simulation is baked", GROUP_CACHE,
       name_bad="Simulation isn't properly baked",
       name_unknown="Simulation bake couldn't be verified")
def c17_baked(ctx, mk):
    entries = _caches(ctx)
    if not entries:
        return []
    out = []
    for e in entries:
        name = e.obj_name
        # Dynamic Paint IMAGE output is an image sequence Failsafe doesn't read
        # yet. Say so plainly (UNKNOWN) rather than letting it pass silently —
        # the cardinal rule: never imply we verified something we didn't.
        if e.kind == "dpimage":
            out.append(mk(Status.UNKNOWN,
                          "%s bakes an image sequence, which Failsafe doesn't "
                          "read yet — so whether every frame is baked can't be "
                          "verified." % e.system, object_name=name,
                          hint="Check the surface's output images by hand, or use "
                               "a vertex-format surface (Failsafe verifies those "
                               "frame-by-frame)."))
            continue
        # Rigid Body World keeps its cache in the .blend; answer from the flag —
        # but still honour the staleness flags so a baked-but-outdated RBW can't
        # get a clean PASS (R17).
        if e.kind == "rbw":
            reasons = ci.reliability_reasons(e)
            if not e.baked_flag:
                out.append(mk(Status.WARNING,
                              "Rigid Body World is not baked. The render farm "
                              "will re-simulate and may differ from the viewport.",
                              object_name=name,
                              hint="Bake it in Scene > Rigid Body World > Cache."))
            elif reasons:
                out.append(mk(Status.UNKNOWN,
                              "Rigid Body World is baked, but %s — it may not "
                              "match the current simulation."
                              % "; ".join(reasons), object_name=name,
                              hint="Re-bake the Rigid Body World cache to be "
                                   "sure it's current."))
            else:
                out.append(mk(Status.PASS,
                              "Rigid Body World cache is baked (stored in the "
                              ".blend).", object_name=name))
            continue
        v = ci.cache_status(e)
        s = v.state
        if s == ci.V_REPLAY:
            out.append(mk(Status.WARNING,
                          "Fluid cache type is Replay — frames are generated on "
                          "playback, not baked. A render farm will re-simulate.",
                          object_name=name,
                          hint="Set the cache type to 'All' and bake for a fixed "
                               "result."))
        elif s == ci.V_MEMORY:
            reasons = ci.reliability_reasons(e)
            if not e.baked_flag:
                out.append(mk(Status.WARNING,
                              "%s is not baked; the render may differ from the "
                              "viewport." % e.system, object_name=name,
                              hint="Bake the simulation before rendering."))
            elif reasons:
                # A memory cache has no files to verify, but Blender's own flags
                # can still say it's stale — don't green-light it (R17).
                out.append(mk(Status.UNKNOWN,
                              "%s is baked into the .blend, but %s — it may not "
                              "match the current simulation."
                              % (e.system, "; ".join(reasons)), object_name=name,
                              hint="Re-bake the simulation to be sure the cache "
                                   "is current."))
            else:
                out.append(mk(Status.PASS,
                              "%s is baked into the .blend (memory cache)."
                              % e.system, object_name=name))
        elif s == ci.V_UNVERIFIABLE:
            if not e.baked_determinable:
                out.append(mk(Status.UNKNOWN,
                              "Packed Geometry Nodes bake — Blender does not "
                              "expose whether it is baked.",
                              object_name=name,
                              hint="Open the bake panel to confirm, or bake to "
                                   "disk."))
            elif not e.file_check_applicable:
                if e.baked_flag:
                    out.append(mk(Status.UNKNOWN,
                                  "%s reports baked, but files can't be verified "
                                  "(save the file, then re-scan)." % e.system,
                                  object_name=name))
                else:
                    out.append(mk(Status.WARNING,
                                  "%s is not baked." % e.system, object_name=name,
                                  hint="Bake the simulation before rendering."))
            else:
                # files are visible but integrity can't be proven (GN disk bake)
                out.append(mk(Status.UNKNOWN,
                              "%s: %s." % (e.system,
                                           v.note or "the bake can't be fully "
                                           "verified from Python"),
                              object_name=name,
                              hint="Open the bake panel to confirm it's current."))
        elif s == ci.V_COMPLETE:
            if e.baked_flag:
                out.append(mk(Status.PASS,
                              "%s is baked and all its cache files are on disk."
                              % e.system, object_name=name))
            else:
                # Files for the full range exist, but Blender's baked flag is
                # off — they could be a stale cache from an earlier bake. Don't
                # assert "baked" on file presence alone.
                out.append(mk(Status.WARNING,
                              "%s has a full set of cache files on disk, but "
                              "Blender's 'baked' flag is off — the cache may be "
                              "stale or from older settings." % e.system,
                              object_name=name,
                              hint="Re-bake to be sure the cache matches the "
                                   "current simulation."))
        elif s == ci.V_EMPTY:
            out.append(mk(Status.FAIL,
                          "%s is marked baked, but no cache files exist on disk."
                          % e.system, object_name=name,
                          hint="Re-bake the simulation."))
        elif s in (ci.V_INCOMPLETE, ci.V_CORRUPT):
            out.append(mk(Status.FAIL,
                          "%s is marked baked, but its cache on disk is "
                          "incomplete or corrupt." % e.system,
                          object_name=name, hint="Delete the cache and re-bake."))
        elif s == ci.V_UNREADABLE:
            out.append(mk(Status.UNKNOWN,
                          "%s has cache files that can't be read; bake integrity "
                          "is uncertain." % e.system, object_name=name))
        else:  # V_NOT_BAKED
            out.append(mk(Status.WARNING,
                          "%s is not baked." % e.system, object_name=name,
                          hint="Bake the simulation before rendering."))
    return out


# -------------------------------------------------------------------- 18 ----
@check(18, "Cache files are really on disk", GROUP_CACHE,
       name_bad="Cache files are missing from disk",
       name_unknown="Cache files couldn't be verified",
       name_na="No disk cache to verify")
def c18_files_present(ctx, mk):
    entries = _caches(ctx)
    file_entries = [e for e in entries if e.kind in ("point", "fluid", "gn")]
    if not file_entries:
        if any(e.kind == "rbw" for e in entries):
            return [mk(Status.NA,
                       "The only simulation is the Rigid Body World, whose cache "
                       "lives in the .blend (no files to verify).")]
        return []
    if not ci.blend_is_saved():
        return [mk(Status.UNKNOWN,
                   "File is not saved, so disk caches can't be verified. Save "
                   "the .blend and re-scan.")]
    out = []
    for e in file_entries:
        name = e.obj_name
        v = ci.cache_status(e)
        s = v.state
        if s == ci.V_MEMORY:
            out.append(mk(Status.NA,
                          "%s uses a memory cache (stored in the .blend); there "
                          "are no cache files to verify." % e.system,
                          object_name=name,
                          hint="Enable Disk Cache if you render on a farm."))
        elif s == ci.V_REPLAY:
            out.append(mk(Status.WARNING,
                          "%s is in Replay mode — not a real bake. Frames on "
                          "disk don't guarantee a render-safe cache." % e.system,
                          object_name=name,
                          hint="Switch to 'All' and bake for a fixed result."))
        elif s == ci.V_UNVERIFIABLE:
            if not e.baked_determinable:
                out.append(mk(Status.UNKNOWN,
                              "Packed Geometry Nodes bake: Blender keeps it "
                              "inside the .blend where its files can't be seen "
                              "from outside, so it can't be verified. This is a "
                              "Blender limitation, not a problem with your scene.",
                              object_name=name,
                              hint="Check it in the Geometry Nodes bake panel. "
                                   "Baking to a Disk cache instead would let "
                                   "Failsafe verify the files."))
            elif not e.file_check_applicable or e.cache_dir is None:
                out.append(mk(Status.UNKNOWN,
                              "%s cache location could not be resolved." % e.system,
                              object_name=name))
            else:
                out.append(mk(Status.UNKNOWN,
                              "%s on-disk bake is present, but %s." %
                              (e.system, v.note or "its data can't be fully "
                               "verified from Python"),
                              object_name=name,
                              hint="Open the bake panel to confirm it's current."))
        elif s == ci.V_COMPLETE:
            out.append(mk(Status.PASS,
                          "All %d expected %s cache files are present and pass "
                          "the cache-file structure check (valid header and "
                          "payload). This confirms the files are there and "
                          "well-formed, not that every byte of the baked data is "
                          "numerically correct."
                          % (len(v.required), e.system), object_name=name))
        elif s == ci.V_EMPTY:
            out.append(mk(Status.FAIL,
                          "Blender reports '%s' as baked, but NO cache files "
                          "exist on disk. The render farm will re-simulate or "
                          "freeze." % e.system, object_name=name,
                          hint="Re-bake the simulation."))
        elif s == ci.V_NOT_BAKED:
            out.append(mk(Status.WARNING,
                          "%s has no cache files on disk and is not baked."
                          % e.system, object_name=name,
                          hint="Bake the simulation before rendering."))
        elif s == ci.V_CORRUPT:
            n_empty = len(e.frames_empty or ())
            n_bad = len(getattr(e, "frames_badheader", None) or ())
            if n_bad and not n_empty:
                detail = ("%d cache file(s) aren't valid simulation data (a bad "
                          "or truncated cache header)" % n_bad)
            elif n_empty and not n_bad:
                detail = "%d empty (0-byte) cache file(s)" % n_empty
            else:
                detail = ("%d corrupt cache file(s) (empty or an invalid header)"
                          % (n_empty + n_bad))
            out.append(mk(Status.FAIL,
                          "%s has %s; those frames are corrupt and the render "
                          "will freeze or re-simulate there."
                          % (e.system, detail),
                          object_name=name,
                          hint="Delete the cache and re-bake."))
        elif s == ci.V_INCOMPLETE:
            if v.missing:
                msg = ("%s is missing %d of %d required cache frame(s) on disk: "
                       "%s." % (e.system, len(v.missing), len(v.required),
                                _missing_summary(v.missing)))
                if v.note:
                    msg += " Also %s." % v.note
            else:
                # data frames are all present; a sub-cache (mesh/noise/particles)
                # or GN blob data is what's incomplete.
                msg = ("%s cache is incomplete: %s."
                       % (e.system, v.note or "a required sub-cache is missing "
                          "frames"))
            try:
                start = min(v.required) if v.required else 0
            except Exception:
                start = 0
            if start < 0 and v.missing and (start in v.missing or 0 in v.missing):
                # INV-01, verified with a real bake: a cache starting on a negative
                # frame is written without that frame and frame 0, and once the
                # file is reopened Blender ignores the WHOLE bake ("0 frames on
                # disk"), so the sim is at rest on every frame, not just those two.
                out.append(mk(Status.FAIL,
                              msg + " The cache starts on a negative frame (%d): "
                              "Blender doesn't write that frame or frame 0, and once "
                              "the file is reopened it ignores the whole bake, so "
                              "the simulation stays at rest on EVERY frame (verified "
                              "with Blender 5.2.3)." % start,
                              object_name=name,
                              hint="Start the cache at frame 0 or later (shift the "
                                   "animation if needed), then re-bake."))
                continue
            out.append(mk(Status.FAIL,
                          msg + " The render will freeze or re-simulate there.",
                          object_name=name,
                          hint="Delete the cache and re-bake the full range."))
        elif s == ci.V_UNREADABLE:
            out.append(mk(Status.UNKNOWN,
                          "%s has %d cache file(s) that can't be read; can't "
                          "confirm the bake." % (e.system, len(v.unreadable)),
                          object_name=name,
                          hint="Check file permissions, or re-bake."))
    return out


# -------------------------------------------------------------------- 19 ----
@check(19, "Baked frames cover the render", GROUP_CACHE,
       name_bad="Bake doesn't cover the render",
       name_unknown="Bake coverage couldn't be confirmed")
def c19_range_covers(ctx, mk):
    entries = _caches(ctx)
    out = []
    for e in entries:
        if e.cache_range is None or e.scene_range is None:
            continue
        if not e.baked_determinable:   # packed GN
            continue
        if e.replay:                   # not a real bake
            continue
        cs, ce = e.cache_range
        ss, se = e.scene_range
        name = e.obj_name
        off = int(getattr(e, "cache_frame_offset", 0) or 0)
        if off:
            # A cache frame offset shifts which cached frame plays at each scene
            # frame, so the baked range no longer lines up with the render range
            # directly. We won't assert coverage from the raw numbers. (R12)
            out.append(mk(Status.UNKNOWN,
                          "%s has a cache frame offset of %d, so the baked range "
                          "(%d–%d) doesn't map straight onto the render range "
                          "(%d–%d). Coverage can't be confirmed automatically."
                          % (e.system, off, cs, ce, ss, se),
                          object_name=name,
                          hint="Set the offset to 0, or check by hand that the "
                               "shifted range still covers the scene."))
            continue
        if cs > ss or ce < se:
            out.append(mk(Status.WARNING,
                          "Bake covers frames %d–%d but the scene renders %d–%d. "
                          "The simulation freezes outside the baked range."
                          % (cs, ce, ss, se),
                          object_name=name,
                          hint="Set the cache start/end to match the scene, then "
                               "re-bake."))
            continue
        # The configured range covers the render range. Only call it PASS when
        # the cache is actually there in full — otherwise the missing files are
        # the real story (reported by #18/#20) and #19 must not reassure.
        v = ci.cache_status(e)
        if v.state == ci.V_MEMORY:
            # Only call range coverage a PASS when the memory cache is both baked
            # and not flagged stale/outdated/baking — #17 carries the staleness
            # warning otherwise (R17).
            if e.baked_flag and not ci.reliability_reasons(e):
                out.append(mk(Status.PASS,
                              "Bake range %d–%d covers the render range %d–%d."
                              % (cs, ce, ss, se), object_name=name))
        elif v.state == ci.V_COMPLETE and e.baked_flag:
            out.append(mk(Status.PASS,
                          "Bake range %d–%d covers the render range %d–%d and "
                          "every frame is on disk." % (cs, ce, ss, se),
                          object_name=name))
        # INCOMPLETE / EMPTY / stale / UNKNOWN: stay silent here; #18 and #20
        # carry the failure so #19 never shows a green tick over missing files.
    return out


# -------------------------------------------------------------------- 20 ----
@check(20, "Every frame is cached (no gaps)", GROUP_CACHE,
       name_bad="Some frames are missing from the cache",
       name_warn="Cache is sampled, not every frame",
       name_unknown="Frame coverage couldn't be checked")
def c20_frame_gaps(ctx, mk):
    entries = _caches(ctx)
    file_entries = [e for e in entries if e.kind in ("point", "fluid", "gn")]
    if not ci.blend_is_saved():
        if file_entries:
            return [mk(Status.UNKNOWN,
                       "File is not saved; frame-by-frame coverage can't be "
                       "checked.")]
        return []
    out = []
    for e in file_entries:
        name = e.obj_name
        v = ci.cache_status(e)
        s = v.state
        if s == ci.V_INCOMPLETE and v.missing:
            lo, hi = min(v.required), max(v.required)
            out.append(mk(Status.FAIL,
                          "%s is missing %d cached frame(s) across its %d–%d "
                          "range: %s. Each gap is a freeze/pop in the render."
                          % (e.system, len(v.missing), lo, hi,
                             _missing_summary(v.missing)),
                          object_name=name,
                          hint="Delete the cache and re-bake the full range."))
        # INCOMPLETE with no missing data frames = a sub-cache gap, reported by
        # #18; #20 stays silent to avoid a "missing 0 frames" line.
        elif s == ci.V_COMPLETE:
            lo, hi = min(v.required), max(v.required)
            if e.sampled:
                out.append(mk(Status.WARNING,
                              "%s is cached every %d frames (sampled), not every "
                              "frame. In-between frames are interpolated and the "
                              "sim may pop." % (e.system, e.frame_step),
                              object_name=name,
                              hint="Set Cache Step to 1 and re-bake for an exact "
                                   "sim."))
            else:
                out.append(mk(Status.PASS,
                              "%s has every frame cached from %d to %d."
                              % (e.system, lo, hi), object_name=name))
        # EMPTY / CORRUPT / UNREADABLE / MEMORY / REPLAY / UNVERIFIABLE are
        # reported by #17/#18; #20 stays silent to avoid contradicting them.
    return out


# -------------------------------------------------------------------- 21 ----
@check(21, "Each sim has its own cache folder", GROUP_CACHE,
       name_bad="Two sims share a cache folder",
       name_unknown="Cache locations couldn't be fully checked")
def c21_shared_cache(ctx, mk):
    entries = _caches(ctx)
    buckets = {}
    resolved_any = False
    unresolved = False
    for e in entries:
        if e.kind not in ("point", "fluid", "gn") or e.memory:
            continue  # only disk-backed caches can clash on a location
        if e.identity is None or any(p is None for p in e.identity[1:2]):
            unresolved = True
            continue
        resolved_any = True
        buckets.setdefault(e.identity, []).append(e)
    out = []
    for ident, group in buckets.items():
        if len(group) > 1:
            names = ", ".join("'%s'" % g.obj_name for g in group)
            out.append(mk(Status.WARNING,
                          "%s write to the same cache location. One will "
                          "silently overwrite the other." % names,
                          hint="Give each simulation its own cache name or "
                               "folder."))
    if out:
        return out
    if unresolved:
        return [mk(Status.UNKNOWN,
                   "Some cache locations couldn't be resolved, so a shared-"
                   "location clash can't be ruled out (save the file / check "
                   "external paths).")]
    if resolved_any:
        return [mk(Status.PASS, "Each simulation uses its own cache location.")]
    return []


# -------------------------------------------------------------------- 22 ----
@check(22, "Cache is saved inside the project", GROUP_CACHE,
       name_bad="Cache path may not be portable",
       name_unknown="Cache portability couldn't be confirmed")
def c22_portable(ctx, mk):
    entries = _caches(ctx)
    out = []
    checked = False
    unresolved = False
    for e in entries:
        if e.kind == "rbw" or e.memory:
            continue
        if e.portable is None:
            unresolved = True
            continue
        checked = True
        name = e.obj_name
        if not e.portable:
            note = (" (%s)" % e.path_note) if e.path_note else ""
            out.append(mk(Status.WARNING,
                          "%s cache path is absolute or outside the project%s. "
                          "It won't be found on another machine or render farm."
                          % (e.system, note),
                          object_name=name,
                          hint="Point the cache folder inside the project using "
                               "a relative (//) path."))
    if out:
        return out
    if unresolved:
        return [mk(Status.UNKNOWN,
                   "Some cache paths couldn't be resolved (unsaved file or an "
                   "external path), so portability can't be confirmed.")]
    if checked:
        return [mk(Status.PASS, "All cache paths are relative and inside the "
                                "project folder.")]
    return []


def _fmt_fps(v):
    """Human-friendly frame rate: whole numbers without a decimal tail (24),
    fractional rates kept readable (29.97)."""
    if v is None:
        return "?"
    if abs(v - round(v)) < 1e-3:
        return "%d" % round(v)
    return ("%.3f" % v).rstrip("0").rstrip(".")


# -------------------------------------------------------------------- 23 ----
@check(23, "Frame rate unchanged since the timing baseline", GROUP_CACHE,
       name_warn="Frame rate changed since the timing baseline",
       name_unknown="Timing baseline couldn't be read",
       name_na="Frame-rate timing tracking")
def c23_fps_timescale(ctx, mk):
    """Flag a frame-rate change *since a saved baseline* for any baked simulation.

    Blender keeps no record of the frame rate a cache was baked at, so this can't
    be reconstructed from the cache. Instead we compare the current scene frame
    rate (and Rigid Body World time scale) against the values the user captured
    with Save Baseline. A match is reported only as 'unchanged since the baseline'
    — never as proof the cache was baked at that rate. A change is a WARNING, not
    a FAIL: a different frame rate alters playback length/speed but does not prove
    the cache is wrong or that a re-bake is mandatory. The Rigid Body World time
    scale is compared against the *saved* value, not against 1.0 — a non-default
    time scale can be deliberate. Read-only: reads the external baseline sidecar
    and nothing else."""
    entries = _caches(ctx)
    baked_any = any((e.baked_flag or e.frames_present) for e in entries)
    if not baked_any:
        return []  # no baked simulation: nothing to track

    scene = ctx.scene
    cur_eff = bl.effective_fps(getattr(scene, "render", None))
    rbw = getattr(scene, "rigidbody_world", None)
    cur_ts = None
    if rbw is not None and hasattr(rbw, "time_scale"):
        try:
            cur_ts = float(rbw.time_scale)
        except Exception:
            cur_ts = None

    path = bl.default_baseline_path()
    if not path:
        return [mk(Status.NA,
                   "Frame-rate timing tracking isn't set up (the file isn't "
                   "saved, so there's nowhere to keep a reference).",
                   hint="Save your .blend, bake, then click Save Baseline to "
                        "record the frame rate for future scans.")]
    try:
        data = bl.load_baseline(path)
    except ValueError as exc:
        reason = str(exc)
        if reason == "no baseline file":
            # Truly nothing saved yet: a quiet setup prompt, not a problem.
            return [mk(Status.NA,
                       "Frame-rate timing tracking isn't set up yet. Current "
                       "scene frame rate is %s FPS." % _fmt_fps(cur_eff),
                       hint="Right after a good bake, click Save Baseline. Later "
                            "scans will then flag a frame-rate change.")]
        # A baseline file exists but is unreadable/invalid: honest UNKNOWN.
        return [mk(Status.UNKNOWN,
                   "The saved baseline file couldn't be read (%s), so the frame "
                   "rate can't be compared." % reason,
                   hint="Re-save it with Save Baseline, or delete the file.")]

    # A baseline exists — but can we trust it for a timing comparison? A
    # newer/older schema or a baseline copied in from another file is an honest
    # 'Couldn't verify', never a guess.
    if not bl.schema_ok(data):
        return [mk(Status.UNKNOWN,
                   "The saved baseline was written by a different version of "
                   "Failsafe (schema %s), so its frame rate can't be compared "
                   "safely." % data.get("schema"),
                   hint="Click Save Baseline again to write a fresh one.")]
    foreign = bl.foreign_file_name(data, location.blend_filepath())
    if foreign:
        return [mk(Status.UNKNOWN,
                   "The saved baseline was taken for a different file ('%s'), so "
                   "its frame rate doesn't describe this scene." % foreign,
                   hint="Click Save Baseline to record a reference for this "
                        "file.")]

    saved = bl.scene_timing_for(data, scene.name)
    if saved is None:
        return [mk(Status.NA,
                   "This baseline has no frame-rate reference for scene '%s' (it "
                   "predates timing tracking)." % scene.name,
                   hint="Click Save Baseline again to start tracking frame "
                        "rate.")]

    out = []
    saved_eff = bl.effective_fps(saved)
    # The frame-rate comparison must actually be possible. A hand-edited or
    # half-written sidecar can carry a null/garbage fps; if either side can't be
    # read we report UNKNOWN — never fall through to a green "unchanged" that was
    # never actually compared (the cardinal 'no false PASS' rule).
    if saved_eff is None or cur_eff is None:
        return [mk(Status.UNKNOWN,
                   "The baseline's frame rate for scene '%s' couldn't be read, so "
                   "it can't be compared." % scene.name,
                   hint="Click Save Baseline again to write a fresh reference.")]
    # Tolerance above the display precision so two values that render identically
    # never read as "changed … 24 -> 24".
    if abs(saved_eff - cur_eff) > 1e-3:
        out.append(mk(Status.WARNING,
            "Frame rate changed since the baseline: saved %s FPS, scene is now "
            "%s FPS. A baked sim covers a different length of time at a new frame "
            "rate, so its motion can play too fast or too slow — review the "
            "timing." % (_fmt_fps(saved_eff), _fmt_fps(cur_eff)),
            hint="If the motion looks wrong at the new frame rate, delete the "
                 "cache and re-bake; otherwise set the frame rate back."))

    # Rigid Body World time scale: compare to the SAVED value (never to 1.0 — a
    # non-default scale can be deliberate). A present-but-unreadable saved value
    # is an honest UNKNOWN, not a silent skip that could later read as a match.
    saved_ts = saved.get("rbw_time_scale")
    ts_matches = False
    if cur_ts is not None and saved_ts is not None:
        try:
            sts = float(saved_ts)
            cts = float(cur_ts)
        except (TypeError, ValueError):
            sts = cts = None
        # A non-finite (NaN/inf) saved time scale must NOT pass through the
        # comparison: NaN comparisons are all False, which would otherwise read
        # as "matches" — a false reassurance. Reject it as UNKNOWN instead.
        if sts is None or cts is None or not math.isfinite(sts) \
                or not math.isfinite(cts):
            out.append(mk(Status.UNKNOWN,
                "The baseline's Rigid Body World time scale couldn't be read, so "
                "it can't be compared.",
                hint="Click Save Baseline again to write a fresh reference."))
        elif abs(sts - cts) > 1e-4:
            out.append(mk(Status.WARNING,
                "Rigid Body World time scale changed since the baseline: saved "
                "%.4g, now %.4g. If this changed after baking, the sim plays at a "
                "different speed than it was baked." % (sts, cts),
                hint="Re-bake after changing time scale, or restore the "
                     "baselined value."))
        else:
            ts_matches = True

    if not out:
        extra = " Rigid Body World time scale also matches." if ts_matches else ""
        out.append(mk(Status.PASS,
            "Frame rate unchanged since the baseline was saved (%s FPS).%s This "
            "only confirms the setting hasn't moved — it is not proof the cache "
            "was baked at that rate." % (_fmt_fps(cur_eff), extra)))
    return out


# -------------------------------------------------------------------- 24 ----
@check(24, "Caches aren't in a cloud-synced folder", GROUP_CACHE,
       name_warn="A cache sits in a cloud-synced folder",
       name_bad="A cache sits in a cloud-synced folder",
       name_unknown="Couldn't check the cache folder location")
def c24_cloud_path(ctx, mk):
    """Warn when a disk cache lives inside Dropbox/Google Drive/OneDrive/iCloud/
    etc. These clients can lock, partially upload, or swap in an offline
    placeholder for a frame file mid-render. Read-only: we only inspect paths."""
    entries = _caches(ctx)
    out = []
    checked = False
    for e in entries:
        if e.kind == "rbw" or e.memory:
            continue
        if e.cache_dir:
            checked = True
        if e.cloud_marker:
            out.append(mk(Status.WARNING,
                          "%s cache is inside a %s folder. Cloud clients can "
                          "lock or only partially sync a frame while the farm "
                          "reads it, which can corrupt a render."
                          % (e.system, e.cloud_marker),
                          object_name=e.obj_name,
                          hint="Move the cache to a local project folder before "
                               "baking for a render or farm submission."))
    if out:
        return out
    if checked:
        return [mk(Status.PASS,
                   "No simulation cache is inside a known cloud-synced folder.")]
    return []


# -------------------------------------------------------------------- 25 ----
@check(25, "No orphaned cache files on disk", GROUP_CACHE,
       name_warn="Orphaned cache files are taking up space",
       name_bad="Orphaned cache files are taking up space",
       name_unknown="Couldn't check for orphaned cache files")
def c25_orphan_files(ctx, mk):
    """Report .bphys files in the project's blendcache folder that no current
    simulation owns — usually left behind after renaming or deleting an object.
    Read-only: we report and size them; we never delete anything (that stays the
    user's call)."""
    entries = _caches(ctx)
    cache_dir = ci.default_blendcache_dir()
    if not cache_dir or not os.path.isdir(cache_dir):
        # No saved file / no default cache folder: nothing to assert.
        return []
    try:
        orphans = ci.find_orphan_point_caches(ctx.scene, entries)
    except OSError as exc:
        # Couldn't read the folder — say so, never report a clean folder we
        # didn't actually inspect. (R22)
        return [mk(Status.UNKNOWN,
                   "The blendcache folder couldn't be read (%s), so orphaned "
                   "files can't be checked." % exc,
                   hint="Check the folder's permissions, then scan again.")]
    if not orphans:
        return [mk(Status.PASS,
                   "Every cache file in the project's blendcache folder belongs "
                   "to a simulation in this .blend.")]
    files = sum(o["files"] for o in orphans)
    sizes = [o["bytes"] for o in orphans]
    return [mk(Status.WARNING,
               "%d cache file%s in the blendcache folder aren't owned by any "
               "simulation in this scene — likely left over from a renamed or "
               "deleted object. %s"
               % (files, "" if files == 1 else "s", _orphan_size_sentence(sizes)),
               hint="Safe to delete once you're sure no other .blend shares this "
                    "folder; the space actually freed may be less than the logical "
                    "size shown. Failsafe never deletes them for you.")]


def _orphan_size_sentence(sizes):
    """A plain-English size sentence for a set of orphan groups. ``sizes`` is each
    group's ``bytes`` — an int LOGICAL size (``st_size``), or None when unknown.

    Never promises guaranteed reclaimable physical space (review R35-1): a measured
    total is stated as an explicit LOGICAL size whose real freed space may differ
    (sparse, shared or compressed files report more logical bytes than deleting
    frees). Any None makes the whole total unknown — the orphans are still DETECTED
    and warned about, but no size is asserted when one couldn't be honestly measured
    (reviews R32-1 / R33-1 / R34-2). A genuine 0-byte orphan stays a measured zero."""
    if any(b is None for b in sizes):
        return ("Their combined size couldn't be measured (some are links, shared, "
                "or unreadable).")
    return ("Their combined logical size is %s, though the space actually freed by "
            "deleting may be less (sparse, shared or compressed files)."
            % ci.human_bytes(sum(sizes)))


# -------------------------------------------------------------------- 26 ----
@check(26, "Tracked settings unchanged since baseline", GROUP_CACHE,
       name_warn="Settings changed since the baseline",
       name_bad="Settings changed since the baseline",
       name_unknown="Couldn't compare against a settings baseline")
def c26_settings_baseline(ctx, mk):
    """Compare current simulation settings to a user-saved baseline (the external
    ``.failsafe-baseline.json`` written by the Save Baseline button). Read-only:
    it only reads that file, and never claims 'unchanged since bake' — only
    'unchanged since the baseline was saved'. No/unreadable/mismatched baseline
    is 'Couldn't verify', never Pass."""
    scene = ctx.scene
    current = bl.capture_fingerprints(scene)
    if not current:
        return []  # no simulations: nothing to baseline
    path = bl.default_baseline_path()
    if not path:
        return [mk(Status.UNKNOWN,
                   "The file isn't saved, so there's no baseline to compare "
                   "against yet.",
                   hint="Save your .blend, bake, then click Save Baseline to "
                        "record the settings. Future scans will flag changes.")]
    try:
        data = bl.load_baseline(path)
    except ValueError as exc:
        reason = str(exc)
        if reason == "no baseline file":
            return [mk(Status.UNKNOWN,
                       "No settings baseline has been saved yet, so changes to "
                       "the simulation settings can't be detected.",
                       hint="Right after you bake, click Save Baseline. It writes "
                            "a small .failsafe-baseline.json next to your .blend "
                            "(it never changes the .blend itself).")]
        return [mk(Status.UNKNOWN,
                   "The settings baseline file couldn't be read (%s)." % reason,
                   hint="Re-save it with Save Baseline, or delete the file.")]

    # Guard against comparing to a baseline that isn't this scene's: a newer/
    # unknown schema, or a baseline file copied in from a different .blend. Either
    # way we can't trust an identity match, so it's "Couldn't verify", not Pass.
    if not bl.schema_ok(data):
        return [mk(Status.UNKNOWN,
                   "The baseline was written by a different version of Failsafe "
                   "(schema %s), so it can't be compared safely."
                   % data.get("schema"),
                   hint="Click Save Baseline again to write a fresh one.")]
    foreign = bl.foreign_file_name(data, location.blend_filepath())
    if foreign:
        return [mk(Status.UNKNOWN,
                   "This baseline was saved for a different file ('%s'), so its "
                   "settings don't necessarily describe this scene." % foreign,
                   hint="Click Save Baseline to record a baseline for this file.")]

    saved = data.get("fingerprints", {})
    out = []
    matched = 0

    # If two simulations collided onto one identity (e.g. an ambiguous name),
    # a complete comparison isn't possible — report "Couldn't verify", never a
    # PASS that could hide a changed sim. (R21)
    ambig = set(bl.ambiguities(current)) | set(bl.ambiguities(saved))
    for ident in sorted(ambig):
        out.append(mk(Status.UNKNOWN,
                      "%s matches more than one simulation, so its settings "
                      "can't be compared reliably." % ident.replace("::", " — "),
                      hint="Give the simulations distinct names, then click Save "
                           "Baseline again."))

    saved_sims = dict(bl.sim_items(saved))
    for ident, cur in bl.sim_items(current):
        nice = ident.replace("::", " — ")
        # identity is Scene::Owner::System[::Sub]; the object is field [1].
        parts = ident.split("::")
        obj_name = None if cur.get("kind") == "rbw" else (
            parts[1] if len(parts) > 1 else None)
        if ident not in saved_sims:
            out.append(mk(Status.UNKNOWN,
                          "%s isn't in the baseline (added or renamed after it "
                          "was saved), so its settings can't be compared." % nice,
                          object_name=obj_name,
                          hint="Click Save Baseline again after baking to "
                               "include it."))
            continue
        changed = bl.diff_fingerprint(saved_sims[ident], cur)
        if changed:
            preview = ", ".join(changed[:6])
            if len(changed) > 6:
                preview += ", …"
            out.append(mk(Status.WARNING,
                          "%s: settings changed since the baseline (%s). If you "
                          "changed these after baking, the cache may no longer "
                          "match — re-bake." % (nice, preview),
                          object_name=obj_name,
                          hint="Re-bake, then click Save Baseline to update the "
                               "reference."))
        else:
            matched += 1
    current_sims = dict(bl.sim_items(current))
    for ident in saved_sims:
        if ident not in current_sims:
            out.append(mk(Status.UNKNOWN,
                          "%s is in the baseline but not in the scene now."
                          % ident.replace("::", " — "),
                          hint="Update the baseline if you meant to remove it."))
    if not out and matched:
        return [mk(Status.PASS,
                   "The tracked settings of all %d simulation%s are unchanged "
                   "since the baseline was saved. (Failsafe compares a curated set "
                   "of key settings, not every property, and this is not proof the "
                   "bake itself is good.)"
                   % (matched, "" if matched == 1 else "s"))]
    return out


# -------------------------------------------------------------------- 27 ----
def _has_hashable_disk_caches(entries):
    """True if the scene has ANY on-disk cache the SHA-256 verifier can fingerprint
    — a disk point cache OR a Mantaflow fluid bake (not a REPLAY playback cache). So
    the 'hasn't been run' guidance shows on a FLUID-ONLY scene too (review M1), not
    only when a point cache is present."""
    for e in entries:
        if e.kind == "point" and not e.memory and e.file_check_applicable:
            return True
        if e.kind == "fluid" and e.file_check_applicable \
                and not getattr(e, "replay", False):
            return True
        # A Geometry Nodes bake is file-checkable only when it is a DISK bake
        # (inspect_gn_bakes sets file_check_applicable False for packed bakes).
        if e.kind == "gn" and e.file_check_applicable:
            return True
    return False


# The real capture workflow: a dedicated button (CAPTURE mode of the cache-hash
# operator), NOT a checkbox on Save Baseline. Keep every hint pointing at it.
_CAP_HINT = ("Click 'Save Cache Hash Baseline' (the cache-file button next to "
             "'Verify Cache Hashes') after a full bake.")


@check(27, "Cache files unchanged since the baseline", GROUP_CACHE,
       name_warn="Cache files changed since the baseline",
       name_bad="Cache files changed since the baseline",
       name_unknown="Cache files couldn't be verified against the baseline",
       name_na="Cache-file hash verification")
def c27_cache_hashes(ctx, mk):
    """Compare each baked point-cache frame file, byte for byte, against a saved
    baseline of SHA-256 hashes (review M2). This is **change detection**, not a
    validity oracle:

      * A match means the file's BYTES are unchanged since the baseline was saved
        — never that the cache is valid or will render (a baseline taken after the
        cache was already damaged records, and keeps matching, the damage).
      * A mismatch means the file CHANGED since the baseline — not automatically
        'corrupt'. A deliberate re-bake legitimately rewrites it; Failsafe detects
        the change but can't say whether it was intended.
      * A missing / unreadable / absent reference can never PASS.

    Hashing gigabytes is expensive, so it does NOT run on every quick scan: the
    reporting here reads a precomputed result (``ctx.hash_verify``) produced on
    demand by the 'Verify Cache Hashes' button or the CLI's ``--verify-hashes``.
    When no verification has been run, the check explains how to run it rather
    than implying anything was checked. Read-only throughout."""
    entries = _caches(ctx)
    report = getattr(ctx, "hash_verify", None)
    has_disk = _has_hashable_disk_caches(entries)

    if report is None:
        # No verification run. If there's nothing on disk to hash either, stay
        # silent; otherwise say plainly that it hasn't run — never a silent PASS.
        if not has_disk:
            return []
        return [mk(Status.NA,
                   "Cache-file hash verification hasn't been run. It reads every "
                   "baked frame (which can be gigabytes), so it runs only when you "
                   "ask.",
                   hint="Click 'Verify Cache Hashes' to check every frame against "
                        "the baseline, or run the CLI with --verify-hashes.")]

    st = report.state
    if report.cancelled:
        return [mk(Status.UNKNOWN,
                   "Cache-file hash verification was cancelled before it finished, "
                   "so the result is incomplete.",
                   hint="Run 'Verify Cache Hashes' again and let it complete.")]
    if st == ch.R_UNSAVED:
        return [mk(Status.NA,
                   "The file isn't saved, so there's no baseline to hash-verify "
                   "against.",
                   hint="Save the .blend and bake, then " + _CAP_HINT)]
    if st == ch.R_NO_BASELINE:
        return [mk(Status.NA,
                   "No baseline has been saved, so cache files can't be hash-"
                   "verified.",
                   hint=_CAP_HINT)]
    if st == ch.R_NO_SECTION:
        return [mk(Status.NA,
                   "The saved baseline has no cache-hash reference (it was saved "
                   "with a plain Settings Baseline), so files can't be hash-"
                   "verified.",
                   hint=_CAP_HINT)]
    if st == ch.R_UNREADABLE:
        return [mk(Status.UNKNOWN,
                   "The baseline file couldn't be read (%s), so cache files can't "
                   "be hash-verified." % report.detail,
                   hint="Re-save it with Save Baseline, or delete the file.")]
    if st == ch.R_SCHEMA:
        return [mk(Status.UNKNOWN,
                   "The baseline was written by a different version of Failsafe "
                   "(schema %s), so its cache hashes can't be compared safely."
                   % report.detail,
                   hint="Click Save Baseline again to write a fresh one.")]
    if st == ch.R_FOREIGN:
        return [mk(Status.UNKNOWN,
                   "The baseline was saved for a different file ('%s'), so its "
                   "cache hashes don't describe this scene." % report.detail,
                   hint="Click Save Baseline to record a baseline for this file.")]
    if st == ch.R_ALGO:
        return [mk(Status.UNKNOWN,
                   "The baseline's cache hashes use a different algorithm (%s) "
                   "than this build verifies with, so they can't be compared."
                   % report.detail,
                   hint="Re-save the cache-hash baseline with this version of "
                        "Failsafe.")]
    if st == ch.R_ERROR:
        # The verification was requested but couldn't actually run (e.g. an
        # internal error building the comparison). Never silently 'not run' / PASS.
        return [mk(Status.UNKNOWN,
                   "Cache-file hash verification couldn't be completed (%s)."
                   % (report.detail or "internal error"),
                   hint="Try 'Verify Cache Hashes' again; if it keeps failing, "
                        "re-save the baseline.")]

    # st == R_OK: render the per-sim comparison.
    #
    # A sim can have more than one problem at once (e.g. a changed frame AND some
    # required frames that were never fingerprinted). The headline state names the
    # most actionable one, but we must ALSO disclose any masked unreadable /
    # never-covered frames (review B4) — each as its own 'Couldn't verify' line, so
    # a requested verification is never reported clean while coverage is partial.
    def _sample(nums):
        s = ", ".join(str(f) for f in nums[:8])
        return s + ("" if len(nums) <= 8 else " …(+%d more)" % (len(nums) - 8))

    def _supplements(sv, nice, obj):
        extra = []
        if sv.uncovered and sv.state != ch.S_INCOMPLETE_REF:
            extra.append(mk(Status.UNKNOWN,
                "%s: %d required cache frame(s) were never recorded in the "
                "baseline — frame(s) %s — so their integrity can't be verified, "
                "even though other frames were checked. Coverage is incomplete."
                % (nice, len(sv.uncovered), _sample(sv.uncovered)),
                object_name=obj, hint=_CAP_HINT))
        if sv.unreadable and sv.state != ch.S_UNREADABLE:
            extra.append(mk(Status.UNKNOWN,
                "%s: %d cache file(s) couldn't be read, so those frames can't be "
                "verified against the baseline." % (nice, len(sv.unreadable)),
                object_name=obj,
                hint="Check file permissions or re-bake, then verify again."))
        if sv.bad_ref and sv.state != ch.S_BAD_REF:
            extra.append(mk(Status.UNKNOWN,
                "%s: %d baselined frame(s) have an unusable recorded hash, so they "
                "can't be verified (the baseline may be corrupted) — frame(s) %s."
                % (nice, len(sv.bad_ref), _sample(sv.bad_ref)),
                object_name=obj,
                hint="Re-save the cache-hash baseline to record valid hashes."))
        # Vanished baselined files are always surfaced as their OWN 'Couldn't
        # verify' line — even for a DRIFT sim, whose headline is only a WARNING —
        # so the GUI shows an explicit unresolved-reference finding, matching the
        # CLI's non-clean exit (reviewer's nonblocking UI note).
        if sv.missing:
            extra.append(mk(Status.UNKNOWN,
                "%s: %d baselined cache frame(s) are no longer on disk — frame(s) "
                "%s — so those saved references can't be verified (the range was "
                "shortened, or files were deleted)."
                % (nice, len(sv.missing), _sample(sv.missing)),
                object_name=obj,
                hint="If this is intentional, re-save the cache-hash baseline."))
        return extra

    out = []
    unchanged = 0
    for sv in report.sims:
        nice = ch._nice(sv.identity)
        obj = sv.obj_name or None
        if sv.state == ch.S_UNCHANGED:
            unchanged += 1
            out.append(mk(Status.PASS,
                "%s: all %d baselined cache frame(s) are byte-for-byte unchanged "
                "since the baseline was saved. This only confirms the files "
                "haven't changed on disk — it is NOT proof the baked data is "
                "correct or that the cache will render."
                % (nice, len(sv.matched)), object_name=obj))
        elif sv.state == ch.S_CHANGED:
            sample = ", ".join(str(f) for f in sv.changed[:8])
            more = "" if len(sv.changed) <= 8 else " …(+%d more)" % (len(sv.changed) - 8)
            # unreadable / uncovered / bad-ref / missing are each disclosed as their
            # own 'Couldn't verify' line below (review B4/B6), never buried here.
            out.append(mk(Status.WARNING,
                "%s: %d cache file(s) changed since the baseline — frame(s) %s%s. "
                "This is what you'd expect after a deliberate re-bake; Failsafe "
                "detects the change but can't tell a re-bake from damage."
                % (nice, len(sv.changed), sample, more),
                object_name=obj,
                hint="If you didn't re-bake since you saved the baseline, treat "
                     "the cache as suspect and re-bake. If you did, re-save the "
                     "cache-hash baseline to update the reference."))
            out.extend(_supplements(sv, nice, obj))
        elif sv.state == ch.S_DRIFT:
            out.append(mk(Status.WARNING,
                "%s: the cache's frame set no longer matches the baseline (%d "
                "baselined frame(s) gone), though the frames still present are "
                "byte-for-byte unchanged. Usually a re-bake over a shorter range."
                % (nice, len(sv.missing)),
                object_name=obj,
                hint="If this range is intentional, re-save the cache-hash "
                     "baseline to update the reference."))
            out.extend(_supplements(sv, nice, obj))   # explicit vanished-ref line
        elif sv.state == ch.S_UNREADABLE:
            out.append(mk(Status.UNKNOWN,
                "%s: %d cache file(s) couldn't be read, so this sim can't be "
                "verified against the baseline." % (nice, len(sv.unreadable)),
                object_name=obj,
                hint="Check file permissions or re-bake, then verify again."))
            out.extend(_supplements(sv, nice, obj))   # disclose any masked gaps
        elif sv.state == ch.S_BAD_REF:
            out.append(mk(Status.UNKNOWN,
                "%s: %d baselined frame(s) have an unusable recorded hash in the "
                "baseline (missing, malformed, or the wrong length), so they can't "
                "be verified. This is NOT a changed-file result — the saved "
                "reference itself is broken, likely a corrupted or hand-edited "
                "baseline." % (nice, len(sv.bad_ref)),
                object_name=obj,
                hint="Re-save the cache-hash baseline to record valid hashes."))
            out.extend(_supplements(sv, nice, obj))
        elif sv.state == ch.S_INCOMPLETE_REF:
            sample = ", ".join(str(f) for f in sv.uncovered[:8])
            more = ("" if len(sv.uncovered) <= 8
                    else " …(+%d more)" % (len(sv.uncovered) - 8))
            matched_note = (" The %d baselined frame(s) that WERE recorded still "
                            "match." % len(sv.matched)) if sv.matched else ""
            out.append(mk(Status.UNKNOWN,
                "%s: %d required cache frame(s) have no hash in the baseline — "
                "frame(s) %s%s — so their integrity can't be verified. The "
                "baseline was saved before a full bake, or didn't cover the whole "
                "range.%s This is NOT a clean result: some required frames were "
                "never fingerprinted." % (nice, len(sv.uncovered), sample, more,
                                          matched_note),
                object_name=obj,
                hint="Bake the full frame range, then " + _CAP_HINT))
        elif sv.state == ch.S_NO_REF:
            out.append(mk(Status.UNKNOWN,
                "%s has baked files but no cache-hash reference in the baseline "
                "(added or renamed after it was saved), so they can't be verified."
                % nice, object_name=obj, hint=_CAP_HINT))
        elif sv.state == ch.S_EMPTY_REF:
            out.append(mk(Status.UNKNOWN,
                "%s is in the baseline but no usable frame hashes were recorded "
                "for it, so it can't be verified." % nice, object_name=obj,
                hint="After a full bake, " + _CAP_HINT))
        elif sv.state == ch.S_GONE:
            out.append(mk(Status.UNKNOWN,
                "%s is in the baseline but its simulation is gone from the scene "
                "now (removed, renamed, or its cache disabled), so this saved "
                "reference is left unresolved — not a clean verification." % nice,
                hint="If you meant to remove it, re-save the cache-hash baseline "
                     "to drop the stale reference."))
        elif sv.state == ch.S_META_UNREADABLE:
            out.append(mk(Status.UNKNOWN,
                "%s: %d cache metadata file(s) couldn't be read as Geometry Nodes "
                "bake data — malformed JSON, invalid encoding, or valid JSON that "
                "isn't a recognizable bake frame: %s. Which data blobs each frame "
                "depends on can't be established, so this cache can't be verified. "
                "This is NOT a clean result: unreadable metadata is never treated "
                "as 'unchanged'." % (nice, len(sv.unreadable), _sample(sv.unreadable)),
                object_name=obj,
                hint="Re-bake the simulation to regenerate its cache metadata, then "
                     + _CAP_HINT))

    if not out:
        return []
    # If nothing drew a non-PASS line and at least one sim verified unchanged,
    # the PASS lines above already carry the honest wording; otherwise the mixed
    # results stand on their own.
    return out
