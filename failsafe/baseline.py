# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings baseline — an OPT-IN, read-only drift check.

The design decision (approved): Failsafe scans stay 100% read-only and NEVER
write anything into the customer's .blend. The one thing that can write is the
*user-clicked* "Save Baseline" action, and it writes only a small EXTERNAL JSON
file next to the .blend. A later scan reads that file and reports whether the
simulation settings changed since it was saved.

Honesty rules baked in here:
  * No baseline, unreadable baseline, or a simulation whose identity doesn't
    match the baseline  ->  "Couldn't verify" (UNKNOWN), never PASS.
  * A match means "settings unchanged since the baseline was saved" — it is NOT
    proof the bake is good, and we never claim "unchanged since bake" (we can't
    know the baseline was taken right after a successful bake).
  * Saving a baseline is always explicit; nothing is captured or overwritten
    automatically.

The baseline file is plain JSON so it's auditable and diffable.
"""
import json
import math
import os
import time

import bpy

from . import location


BASELINE_SCHEMA = 5   # 4: per-scene frame-rate/timing reference (#23).
#                       5: adds an OPTIONAL per-frame cache-hash section (#27).

# Reserved key inside a fingerprint dict listing any identities that collided
# while capturing (so #26 can report "Couldn't verify" instead of silently
# dropping a simulation and risking a false PASS). Never a real sim identity.
AMBIG_KEY = "__failsafe_ambiguous__"


def sim_items(fp):
    """Iterate only real (identity, fingerprint) pairs, skipping reserved keys."""
    if not isinstance(fp, dict):
        return
    for k, v in fp.items():
        if k == AMBIG_KEY:
            continue
        yield k, v


def ambiguities(fp):
    """Identities that collided during capture (empty list if none)."""
    if not isinstance(fp, dict):
        return []
    val = fp.get(AMBIG_KEY)
    return list(val) if isinstance(val, (list, tuple)) else []

# Curated, version-tolerant settings per simulation type. Missing attributes on a
# given Blender build are simply skipped (never an error), so the fingerprint
# degrades gracefully across versions.
_CLOTH = ["quality", "mass", "air_damping", "bending_model", "tension_stiffness",
          "compression_stiffness", "shear_stiffness", "bending_stiffness",
          "use_pressure", "uniform_pressure_force", "use_sewing_springs",
          # R27: pinning / per-vertex-group settings were missing — a change to
          # them could leave the fingerprint identical and falsely PASS.
          "pin_stiffness", "vertex_group_mass", "vertex_group_structural_stiffness",
          "vertex_group_shear_stiffness", "vertex_group_bending",
          "sewing_force_max", "shrink_min", "shrink_max"]
_CLOTH_COLL = ["collision_quality", "distance_min", "use_collision",
               "use_self_collision", "self_distance_min"]
_SOFTBODY = ["mass", "speed", "goal_default", "goal_spring", "pull", "push",
             "bend", "plastic", "friction", "use_goal", "use_edges"]
_FLUID = ["resolution_max", "time_scale", "cfl_condition", "use_adaptive_domain",
          "use_noise", "noise_scale", "use_mesh", "viscosity_value",
          "use_diffusion", "domain_type", "use_guide"]
_PARTICLE = ["count", "frame_start", "frame_end", "lifetime", "mass", "timestep",
             "subframes"]
_RBW = ["time_scale", "substeps_per_frame", "solver_iterations"]


# Float comparison precision. These are STORED setting values (not recomputed sim
# data), so reading an unchanged property twice yields the identical double — we
# only round to keep JSON stable across platforms. 5 dp (the old value) could hide
# a real small change (R27); 10 dp closes that window to the negligible. (R27)
_ROUND_DP = 10


def _rv(v):
    """Normalise a value for stable comparison: round floats to _ROUND_DP, pass
    ints/bools/strings, stringify anything exotic."""
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return round(v, _ROUND_DP)
    if isinstance(v, (int, str)):
        return v
    try:
        return round(float(v), _ROUND_DP)
    except (TypeError, ValueError):
        return str(v)


def _sample(owner, attrs):
    out = {}
    if owner is None:
        return out
    for a in attrs:
        if hasattr(owner, a):
            try:
                out[a] = _rv(getattr(owner, a))
            except Exception:
                continue
    return out


def _cache_range_point(pc, scene):
    try:
        return [int(getattr(pc, "frame_start", scene.frame_start)),
                int(getattr(pc, "frame_end", scene.frame_end))]
    except Exception:
        return None


def capture_fingerprints(scene=None):
    """Return {identity: {scene, system, kind, settings, cache_range}} for EVERY
    scene in the .blend. Pure read — touches nothing.

    The baseline sidecar is one file per *project* (`<blend>.failsafe-baseline`),
    not per scene, so we capture every scene and qualify each identity with its
    scene name: ``Scene::Owner::System::SubName`` (and ``Scene::Rigid Body World``).
    That way a baseline saved while one scene is active still covers the others,
    and a simulation in scene B is never compared against scene A's — including the
    Rigid Body World, which otherwise shares one identity across scenes. (R26)

    ``SubName`` (modifier / particle-system name) keeps two sims on one object
    distinct; a residual identity collision is recorded under ``AMBIG_KEY`` so #26
    reports "Couldn't verify" rather than a false PASS. The ``scene`` argument is
    ignored (kept for back-compat) — the whole file is always captured."""
    fp = {}
    ambiguous = []

    def add(scene_name, owner_name, system, kind, settings, crange, sub=None):
        ident = "%s::%s::%s" % (scene_name, owner_name, system)
        if sub:
            ident += "::%s" % sub
        if ident in fp and ident not in ambiguous:
            ambiguous.append(ident)
        fp[ident] = {
            "scene": scene_name, "system": system, "kind": kind,
            "settings": settings, "cache_range": crange,
        }

    for scn in bpy.data.scenes:
        for obj in scn.objects:
            for mod in obj.modifiers:
                if mod.type == "CLOTH":
                    s = _sample(getattr(mod, "settings", None), _CLOTH)
                    s.update({"coll_%s" % k: v for k, v in
                              _sample(getattr(mod, "collision_settings", None),
                                      _CLOTH_COLL).items()})
                    add(scn.name, obj.name, "Cloth", "point", s,
                        _cache_range_point(getattr(mod, "point_cache", None), scn),
                        sub=mod.name)
                elif mod.type == "SOFT_BODY":
                    s = _sample(getattr(mod, "settings", None), _SOFTBODY)
                    add(scn.name, obj.name, "Soft Body", "point", s,
                        _cache_range_point(getattr(mod, "point_cache", None), scn),
                        sub=mod.name)
                elif mod.type == "FLUID":
                    if getattr(mod, "fluid_type", "") == "DOMAIN":
                        ds = getattr(mod, "domain_settings", None)
                        s = _sample(ds, _FLUID)
                        cr = None
                        if ds is not None:
                            try:
                                cr = [int(getattr(ds, "cache_frame_start",
                                                  scn.frame_start)),
                                      int(getattr(ds, "cache_frame_end",
                                                  scn.frame_end))]
                            except Exception:
                                cr = None
                        add(scn.name, obj.name, "Fluid", "fluid", s, cr,
                            sub=mod.name)
            if obj.type == "MESH":
                for psys in obj.particle_systems:
                    st = psys.settings
                    if st is None or st.type != "EMITTER":
                        continue
                    s = _sample(st, _PARTICLE)
                    add(scn.name, obj.name, "Particles", "point", s,
                        _cache_range_point(getattr(psys, "point_cache", None), scn),
                        sub=psys.name)

        rbw = getattr(scn, "rigidbody_world", None)
        if rbw is not None:
            s = _sample(rbw, _RBW)
            add(scn.name, "Scene", "Rigid Body World", "rbw", s, None)

    if ambiguous:
        fp[AMBIG_KEY] = ambiguous
    return fp


def capture_scene_timing():
    """Record each scene's frame-rate reference and timing knobs so a later scan
    can flag a change *since the baseline was saved* (check #23). Pure read.

    Stored per scene name. Effective playback rate is ``fps / fps_base``; we keep
    both raw values. The Rigid Body World ``time_scale`` is recorded too and is
    compared against *this saved value* — never against a hard-coded 1.0, because
    a non-default time scale can be a deliberate choice, not an error.

    We never claim this value is the frame rate the cache was actually baked at —
    only the value in effect when the user saved the baseline. The honest wording
    lives in the check; this function just records the numbers."""
    out = {}
    for scn in bpy.data.scenes:
        rnd = getattr(scn, "render", None)
        if rnd is None:
            continue
        rec = {
            "fps": int(getattr(rnd, "fps", 0) or 0),
            "fps_base": _rv(float(getattr(rnd, "fps_base", 1.0))),
        }
        rbw = getattr(scn, "rigidbody_world", None)
        if rbw is not None and hasattr(rbw, "time_scale"):
            try:
                rec["rbw_time_scale"] = _rv(float(rbw.time_scale))
            except Exception:
                pass
        out[scn.name] = rec
    return out


def scene_timing_for(data, scene_name):
    """The saved timing record for ``scene_name`` (keys: fps, fps_base, and
    optionally rbw_time_scale), or None when this baseline carries no timing
    section (e.g. one written before timing tracking) or no entry for that scene.
    Callers treat None as 'tracking not set up', never as a match."""
    if not isinstance(data, dict):
        return None
    st = data.get("scene_timing")
    if not isinstance(st, dict):
        return None
    rec = st.get(scene_name)
    return rec if isinstance(rec, dict) and "fps" in rec else None


def _finite_positive(x):
    """``float(x)`` if it is a finite, strictly-positive number, else None.
    Rejects None, NaN, +/-inf, zero, negatives and non-numeric junk — the values
    a hand-edited or half-written JSON sidecar could carry (Python's json parses
    NaN/Infinity by default). A rejected value must become 'Couldn't verify',
    never a silently-accepted guess."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0.0:
        return None
    return v


def effective_fps(rec):
    """Effective playback rate (fps / fps_base) from a timing record or a live
    scene.render. Returns a float ONLY when the record is complete and every
    value is finite and positive; otherwise None, so the caller reports UNKNOWN
    rather than comparing against a bogus number. For a dict record, BOTH ``fps``
    and ``fps_base`` must be present (a missing key is an incomplete record, not a
    1.0 default)."""
    try:
        if rec is None:
            return None
        if isinstance(rec, dict):
            if "fps" not in rec or "fps_base" not in rec:
                return None            # incomplete saved record -> can't verify
            fps = _finite_positive(rec.get("fps"))
            base = _finite_positive(rec.get("fps_base"))
        else:  # a live scene.render — always complete and finite
            fps = _finite_positive(getattr(rec, "fps", None))
            base = _finite_positive(getattr(rec, "fps_base", None))
        if fps is None or base is None:
            return None
        return fps / base
    except Exception:
        return None


def default_baseline_path():
    """`<blenddir>/<blendbasename>.failsafe-baseline.json`, or None if unsaved."""
    fp = location.blend_filepath()
    if not fp:
        return None
    d = os.path.dirname(bpy.path.abspath(fp))
    base = os.path.splitext(os.path.basename(fp))[0]
    return os.path.join(d, base + ".failsafe-baseline.json")


def save_baseline(scene, path, overwrite=False, cache_hashes=None):
    """Write the baseline JSON. User-initiated only. Returns the path written.

    This is the ONE action in the whole add-on that writes a file, and it writes
    only this external sidecar — never the .blend.

    It never writes automatically and never silently replaces an existing
    baseline: if ``path`` already exists and ``overwrite`` is False, it raises
    ``FileExistsError`` so the caller (the operator) can ask the user first.

    ``cache_hashes`` is the OPTIONAL per-frame cache-hash manifest from
    ``cachehash.capture`` (#27). When None (the default), only the settings and
    timing references are (re)written — a plain Save Baseline — BUT any cache-hash
    section already in the baseline being overwritten is CARRIED FORWARD rather
    than silently dropped (review M2). So re-saving the settings baseline never
    throws away the per-frame hashes the user captured separately; only an explicit
    cache-hash capture replaces them."""
    if os.path.exists(path) and not overwrite:
        raise FileExistsError(
            "a baseline already exists at %s (pass overwrite=True to replace it)"
            % path)
    data = {
        "tool": "failsafe", "schema": BASELINE_SCHEMA, "kind": "baseline",
        "blender": bpy.app.version_string,
        "file": location.blend_filepath() or None,
        "saved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fingerprints": capture_fingerprints(scene),
        "scene_timing": capture_scene_timing(),
    }
    if cache_hashes is not None:
        data["cache_hashes"] = cache_hashes
    else:
        # Settings-only save over an existing baseline: never silently discard a
        # previously captured cache-hash section (M2). Carry it forward so #27
        # keeps its references. Only kept when the old baseline is readable and was
        # saved for THIS file (basename match), so we never graft another project's
        # hashes onto this one.
        carried = _existing_cache_hashes(path)
        if carried is not None:
            data["cache_hashes"] = carried
    from . import protect
    return protect.write_baseline(path, json.dumps(data, indent=2, sort_keys=True).encode("utf-8"),
                                  overwrite)


def _existing_cache_hashes(path):
    """The usable ``cache_hashes`` manifest already stored at ``path``, or None.

    Returns None when there is no readable baseline there, when it was saved for a
    different file (basename differs from the current .blend), or when it holds no
    usable cache-hash section — so a settings re-save only ever preserves hashes
    that genuinely belong to this project."""
    try:
        data = load_baseline(path)
    except ValueError:
        return None
    if foreign_file_name(data, location.blend_filepath()):
        return None
    section = data.get("cache_hashes")
    if isinstance(section, dict) and section.get("sims"):
        return section
    return None


def load_baseline(path):
    """Return the parsed baseline dict, or raise ValueError if missing/invalid."""
    if not path or not location.isfile(path):
        raise ValueError("no baseline file")
    try:
        data = json.loads(location.read(path, 16 << 20).decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("baseline unreadable: %s" % exc)
    if not isinstance(data, dict) or data.get("kind") != "baseline" \
            or not isinstance(data.get("fingerprints"), dict):
        raise ValueError("not a Failsafe baseline file")
    return data


# Baseline schemas whose `fingerprints` block this build can still compare. Each
# bump only ADDED a section (4: `scene_timing`; 5: `cache_hashes`) and left the
# settings fingerprint format unchanged, so a schema-3 or -4 baseline a customer
# saved before upgrading stays valid for the settings-drift check (#26) and must
# not be voided. A newer/unknown schema is still rejected. The per-section checks
# each need their own section — #23 needs `scene_timing` (schema >= 4), #27 needs
# `cache_hashes` (schema >= 5) — and simply read 'tracking not set up' when it is
# absent from an older baseline, never a false PASS.
FINGERPRINT_COMPAT_SCHEMAS = (3, 4, 5)


def schema_ok(data):
    """True if the baseline's settings fingerprints are a format this build can
    compare. Accepts the whole compatible range (not just the newest schema), so
    adding a new section by bumping the schema never silently invalidates every
    baseline already on disk. A newer/unknown schema -> caller reports 'Couldn't
    verify', never a guess."""
    return isinstance(data, dict) and \
        data.get("schema") in FINGERPRINT_COMPAT_SCHEMAS


def foreign_file_name(data, current_filepath):
    """If this baseline records a DIFFERENT source .blend than ``current_filepath``,
    return the baseline's recorded filename; otherwise None.

    Compared by *filename* so moving a project folder (same .blend name) doesn't
    trip it, while a baseline copied in from another scene (different name) is
    caught and reported as 'Couldn't verify' instead of a confident result."""
    saved_file = data.get("file")
    if not saved_file or not current_filepath:
        return None
    sb = os.path.basename(str(saved_file))
    cb = os.path.basename(str(current_filepath))
    if sb and cb and sb != cb:
        return sb
    return None


def diff_fingerprint(saved_fp, current_fp):
    """Keys whose value changed between two fingerprint dicts (settings +
    cache_range). Returns a sorted list of changed setting names."""
    changed = []
    s_set = saved_fp.get("settings", {}) if isinstance(saved_fp, dict) else {}
    c_set = current_fp.get("settings", {}) if isinstance(current_fp, dict) else {}
    for k in set(s_set) | set(c_set):
        if s_set.get(k) != c_set.get(k):
            changed.append(k)
    if saved_fp.get("cache_range") != current_fp.get("cache_range"):
        changed.append("cache frame range")
    return sorted(changed)
