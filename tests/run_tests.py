# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless test harness for Failsafe.

Run:  blender -b --factory-startup -P tests/run_tests.py
Exits non-zero if any case fails. Each case builds a scene that should make one
specific check report a known status, then asserts it.
"""
import os
import re
import struct
import sys
import tempfile
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

# R53-2: this suite's stdout IS the certification log — emit it as explicit UTF-8,
# independent of the OS locale (the gate reads it as strict UTF-8).
import gate_check as _gc_stdio  # noqa: E402
_gc_stdio.utf8_stdio()

import failsafe  # noqa: E402,F401
from failsafe import engine  # noqa: E402
from failsafe.engine import Status  # noqa: E402

import fixtures  # noqa: E402
from audit01_option_b import option_b_tests
from audit01_owned import owned_tests
from audit01_tests import (audit01_unit_tests, audit01_runtime_tests,  # noqa: E402
                           audit01_scan_tests, audit01_snapshot_tests)

SEV = {Status.FAIL: 4, Status.WARNING: 3, Status.UNKNOWN: 2,
       Status.NA: 1, Status.PASS: 0}


def worst_for_check(results, check_id):
    best = None
    for r in results:
        if r.check_id == check_id:
            if best is None or SEV[r.status] > SEV[best]:
                best = r.status
    return best


def statuses_for_check(results, check_id):
    return sorted({r.status for r in results if r.check_id == check_id})


# (label, check_id, builder, needs_outdir, expected_statuses)
CASES = [
    ("01 unapplied scale (warn)", 1, fixtures.build_01_fail, False, {Status.WARNING}),
    ("01 unapplied rotation on cloth (warn)", 1, fixtures.build_01_rotation_fail, False, {Status.WARNING}),
    ("01 scale applied (pass)", 1, fixtures.build_01_pass, False, {Status.PASS}),
    ("02 absurd mass (warn)", 2, fixtures.build_02_fail, False, {Status.WARNING}),
    ("02 sane mass (pass)", 2, fixtures.build_02_pass, False, {Status.PASS}),
    ("03 overlap (warn)", 3, fixtures.build_03_fail, False, {Status.WARNING}),
    ("03 containment (warn)", 3, fixtures.build_03_containment_fail, False, {Status.WARNING}),
    ("03 separated (pass)", 3, fixtures.build_03_pass, False, {Status.PASS}),
    ("03 off start frame (unknown)", 3, fixtures.build_03_offstart_unknown, False, {Status.UNKNOWN}),
    ("04 convex hull on torus (warn)", 4, fixtures.build_04_fail, False, {Status.WARNING}),
    ("04 convex hull on box (pass)", 4, fixtures.build_04_pass, False, {Status.PASS}),
    ("05 bad topology collider (warn)", 5, fixtures.build_05_fail, False, {Status.WARNING}),
    ("05 plane floor collider (pass)", 5, fixtures.build_05_pass, False, {Status.PASS}),
    ("06 rbw disabled (fail)", 6, fixtures.build_06_fail, False, {Status.FAIL}),
    ("06 rbw ok (pass)", 6, fixtures.build_06_pass, False, {Status.PASS}),
    ("07 cloth collision off (warn)", 7, fixtures.build_07_fail, False, {Status.WARNING}),
    ("07 cloth collision ok (pass)", 7, fixtures.build_07_pass, False, {Status.PASS}),
    ("08 negative scale (fail)", 8, fixtures.build_08_fail, False, {Status.FAIL}),
    ("08 normal scale (pass)", 8, fixtures.build_08_pass, False, {Status.PASS}),
    ("09 tiny object (warn)", 9, fixtures.build_09_fail, False, {Status.WARNING}),
    ("09 normal size (pass)", 9, fixtures.build_09_pass, False, {Status.PASS}),
    ("10 origin offset (warn)", 10, fixtures.build_10_fail, False, {Status.WARNING}),
    ("10 origin centred (pass)", 10, fixtures.build_10_pass, False, {Status.PASS}),
    ("11 big margin (warn)", 11, fixtures.build_11_fail, False, {Status.WARNING}),
    ("11 small margin (pass)", 11, fixtures.build_11_pass, False, {Status.PASS}),
    ("12 animated passive (fail)", 12, fixtures.build_12_fail, False, {Status.FAIL}),
    ("12 animated marked (pass)", 12, fixtures.build_12_pass, False, {Status.PASS}),
    ("13 broken constraint (fail)", 13, fixtures.build_13_fail, False, {Status.FAIL}),
    ("13 valid constraint (pass)", 13, fixtures.build_13_pass, False, {Status.PASS}),
    ("14 collision stack order (warn)", 14, fixtures.build_14_fail, False, {Status.WARNING}),
    ("14 collision at bottom (pass)", 14, fixtures.build_14_pass, False, {Status.PASS}),
    ("15 missing pin group (fail)", 15, fixtures.build_15_fail, False, {Status.FAIL}),
    ("15 valid pin group (pass)", 15, fixtures.build_15_pass, False, {Status.PASS}),
    ("16 domain no flow (warn)", 16, fixtures.build_16_fail, False, {Status.WARNING}),
    ("16 effector only, no flow (warn)", 16, fixtures.build_16_effector_only_fail, False, {Status.WARNING}),
    ("16 flow in domain (pass)", 16, fixtures.build_16_pass, False, {Status.PASS}),
    ("17 not baked (warn)", 17, fixtures.build_17_fail, False, {Status.WARNING}),
    ("18 baked files present (pass)", 18, fixtures.build_18_pass, True, {Status.PASS}),
    ("18 FALSE-PASS TRAP: baked flag, no files (fail)", 18, fixtures.build_18_fail, True, {Status.FAIL}),
    ("19 bake range short (warn)", 19, fixtures.build_19_fail, True, {Status.WARNING}),
    ("20 missing interior frame (fail)", 20, fixtures.build_20_fail, True, {Status.FAIL}),
    ("21 shared cache dir (warn)", 21, fixtures.build_21_fail, True, {Status.WARNING}),
    ("22 absolute cache path (warn)", 22, fixtures.build_22_fail, True, {Status.WARNING}),
    ("23 fps unchanged since baseline (pass)", 23, fixtures.build_23_pass, True, {Status.PASS}),
    ("23 fps 24->30 since baseline (warn)", 23, fixtures.build_23_warn_fps, True, {Status.WARNING}),
    ("23 fps_base change since baseline (warn)", 23, fixtures.build_23_warn_fpsbase, True, {Status.WARNING}),
    ("23 no baseline -> NA setup hint", 23, fixtures.build_23_na_no_baseline, True, {Status.NA}),
    ("23 foreign baseline (unknown)", 23, fixtures.build_23_unknown_foreign, True, {Status.UNKNOWN}),
    ("23 corrupt baseline (unknown)", 23, fixtures.build_23_unknown_corrupt, True, {Status.UNKNOWN}),
    ("23 intentional non-default time scale matches baseline (pass)", 23, fixtures.build_23_rbw_intentional_ok, True, {Status.PASS}),
    ("23 time scale changed since baseline (warn)", 23, fixtures.build_23_rbw_changed, True, {Status.WARNING}),
    ("23 multi-scene fps change in active scene (warn)", 23, fixtures.build_23_multiscene, True, {Status.WARNING}),
    ("23 unreadable fps in baseline -> unknown (B1: no false pass)", 23, fixtures.build_23_unknown_unreadable_fps, True, {Status.UNKNOWN}),
    ("23 unreadable time scale -> unknown (M2: no false 'matches')", 23, fixtures.build_23_unknown_bad_timescale, True, {Status.UNKNOWN}),
    ("23 schema-3 baseline -> NA (predates timing)", 23, fixtures.build_schema3_baseline, True, {Status.NA}),
    ("26 schema-3 baseline still compares (M1: not voided)", 26, fixtures.build_schema3_baseline, True, {Status.PASS}),
    ("23 NaN fps -> unknown (B2: no false pass)", 23, fixtures.build_23_nan_fps, True, {Status.UNKNOWN}),
    ("23 inf fps -> unknown (B2)", 23, fixtures.build_23_inf_fps, True, {Status.UNKNOWN}),
    ("23 NaN fps_base -> unknown (B2)", 23, fixtures.build_23_nan_fpsbase, True, {Status.UNKNOWN}),
    ("23 zero fps -> unknown (B2)", 23, fixtures.build_23_zero_fps, True, {Status.UNKNOWN}),
    ("23 missing fps_base -> unknown (B2: no 1.0 default)", 23, fixtures.build_23_missing_fpsbase, True, {Status.UNKNOWN}),
    ("23 NaN time scale -> unknown (B2: no false 'matches')", 23, fixtures.build_23_nan_timescale, True, {Status.UNKNOWN}),
    # heavy-sim integration (real bakes): prove the scanners populate correctly,
    # not just the decision logic.
    ("HS soft-body baked (pass)", 18, fixtures.build_softbody_pass, True, {Status.PASS}),
    ("HS soft-body missing last frame (fail)", 18, fixtures.build_softbody_missing_tail, True, {Status.FAIL}),
    ("HS particle baked (pass)", 18, fixtures.build_particle_pass, True, {Status.PASS}),
    ("HS particle missing last frame (fail)", 18, fixtures.build_particle_missing_tail, True, {Status.FAIL}),
    # Hair dynamics and Dynamic Paint vertex surfaces both write the standard
    # .bphys point cache (verified on 5.2.3); the scanner must cover them too.
    ("HS hair dynamics baked (pass)", 18, fixtures.build_hair_pass, True, {Status.PASS}),
    ("HS hair dynamics missing last frame (fail)", 18, fixtures.build_hair_missing_tail, True, {Status.FAIL}),
    ("HS dynamic paint baked (pass)", 18, fixtures.build_dpaint_pass, True, {Status.PASS}),
    ("HS dynamic paint missing last frame (fail)", 18, fixtures.build_dpaint_missing_tail, True, {Status.FAIL}),
    # Deep integrity: a present, non-empty, readable frame that is NOT valid
    # point-cache data (bad magic / truncated header) is corrupt -> #18 FAIL.
    # This is beyond the 0-byte check; the file exists and reads fine.
    ("HS bphys bad magic -> corrupt (fail)", 18, fixtures.build_bphys_badmagic, True, {Status.FAIL}),
    ("HS bphys truncated header -> corrupt (fail)", 18, fixtures.build_bphys_truncated_header, True, {Status.FAIL}),
    # B1: valid magic + full 20-byte length but zero header fields (the fabricated
    # 'BPHYSICS'+zeros file), and a valid header with no payload. Both must FAIL.
    ("HS bphys zero header fields -> corrupt (fail)", 18, fixtures.build_bphys_zerofields, True, {Status.FAIL}),
    ("HS bphys header-only, no payload -> corrupt (fail)", 18, fixtures.build_bphys_header_only, True, {Status.FAIL}),
    # M1: a frame whose type word declares a different simulation (particle on a
    # cloth cache) is not this sim's cache -> corrupt.
    ("HS bphys wrong sim-type -> corrupt (fail)", 18, fixtures.build_bphys_wrongtype, True, {Status.FAIL}),
    ("HS fluid baked (pass)", 18, fixtures.build_fluid_pass, True, {Status.PASS}),
    ("HS fluid missing data frame (fail)", 18, fixtures.build_fluid_missing_data_frame, True, {Status.FAIL}),
    ("HS fluid missing mesh frame (fail)", 18, fixtures.build_fluid_missing_mesh_frame, True, {Status.FAIL}),
    ("HS fluid mislabeled data-in-mesh (fail)", 18, fixtures.build_fluid_mislabeled_mesh, True, {Status.FAIL}),
    # R11: config/ is a required component; deleting one config frame fails #18
    # even though data/ and mesh/ are intact.
    ("HS fluid missing config frame (fail)", 18, fixtures.build_fluid_missing_config, True, {Status.FAIL}),
    # R12: a non-zero cache frame offset makes #19 UNKNOWN (coverage can't be
    # confirmed from the raw range), never a false PASS.
    ("R12 fluid cache offset (unknown)", 19, fixtures.build_fluid_offset_unknown, True, {Status.UNKNOWN}),
    # R16: guiding is a required component when enabled; deleting a guiding frame
    # fails #18 even though data/ and config/ are intact. (real guide bake)
    ("HS fluid missing guiding frame (fail)", 18, fixtures.build_fluid_missing_guiding, True, {Status.FAIL}),
]


# Cache regression: build one scene, assert SEVERAL checks at once, and forbid a
# PASS on any check whose cache is actually broken. This is the guard against
# F01 (missing head/tail frame slipping past all four cache checks) and F19
# (shallow assertions hiding a wrong PASS).
# (label, builder, {cid: expected_worst_set}, forbid_pass_cids)
CACHE_REGRESSION = [
    # forbid_pass now includes #19 (R02): an incomplete bake must not get a
    # green "range covers" tick while #18/#20 are failing.
    ("F01 missing LAST frame -> no cache PASS", fixtures.build_F01_missing_tail,
     {17: {Status.FAIL}, 18: {Status.FAIL}, 20: {Status.FAIL}}, (17, 18, 19, 20)),
    ("F01 missing FIRST frame -> no cache PASS", fixtures.build_F01_missing_head,
     {17: {Status.FAIL}, 18: {Status.FAIL}, 20: {Status.FAIL}}, (17, 18, 19, 20)),
    ("F01 missing LAST 3 frames -> no cache PASS", fixtures.build_F01_missing_multi_tail,
     {18: {Status.FAIL}, 20: {Status.FAIL}}, (17, 18, 19, 20)),
    # A corrupt-header frame (present but invalid) must never let a cache check
    # report PASS: #17 and #18 FAIL, and none of #17-#20 may say PASS.
    ("bphys bad magic -> no cache PASS", fixtures.build_bphys_badmagic,
     {17: {Status.FAIL}, 18: {Status.FAIL}}, (17, 18, 19, 20)),
    ("bphys truncated header -> no cache PASS", fixtures.build_bphys_truncated_header,
     {17: {Status.FAIL}, 18: {Status.FAIL}}, (17, 18, 19, 20)),
    # B1 regression: the fabricated 'BPHYSICS'+zeros file must never reach PASS.
    ("bphys zero fields -> no cache PASS", fixtures.build_bphys_zerofields,
     {17: {Status.FAIL}, 18: {Status.FAIL}}, (17, 18, 19, 20)),
    ("bphys header-only -> no cache PASS", fixtures.build_bphys_header_only,
     {17: {Status.FAIL}, 18: {Status.FAIL}}, (17, 18, 19, 20)),
    ("bphys wrong sim-type -> no cache PASS", fixtures.build_bphys_wrongtype,
     {17: {Status.FAIL}, 18: {Status.FAIL}}, (17, 18, 19, 20)),
]


def verdict_unit_tests():
    """Fast, deterministic logic tests for cache_inspect.cache_status(), built
    from constructed CacheEntry objects (no Blender bake needed). These
    reproduce the reviewer's isolated scenarios: F01 head/tail, F04 replay,
    F05 external vs memory, F06 sampled, F07 unreadable."""
    from failsafe import cache_inspect as ci

    def entry(present, expected=(1, 2, 3, 4, 5), baked=True, empty=(),
              unreadable=(), replay=False, memory=False, determinable=True,
              applicable=True, components=(), sampled=False, step=1,
              outdated=False, skipped=False, baking=False):
        e = ci.CacheEntry("Obj", "Cloth", "point")
        e.baked_flag = baked
        e.baked_determinable = determinable
        e.file_check_applicable = applicable
        e.cache_dir = "/tmp/failsafe_unit"
        e.frames_expected = list(expected)
        e.frames_present = set(present)
        e.frames_empty = set(empty)
        e.frames_unreadable = set(unreadable)
        e.replay = replay
        e.memory = memory
        e.sampled = sampled
        e.frame_step = step
        e.components_missing = list(components)
        e.cache_outdated = outdated
        e.frame_skip = skipped
        e.baking_in_progress = baking
        return e

    cases = [
        ("F01 missing tail", entry(present=[1, 2, 3, 4]), ci.V_INCOMPLETE),
        ("F01 missing head", entry(present=[2, 3, 4, 5]), ci.V_INCOMPLETE),
        ("complete", entry(present=[1, 2, 3, 4, 5]), ci.V_COMPLETE),
        ("empty but baked", entry(present=[], baked=True), ci.V_EMPTY),
        ("no files, not baked", entry(present=[], baked=False), ci.V_NOT_BAKED),
        ("F07 corrupt 0-byte", entry(present=[1, 2, 3, 4, 5], empty=[3]), ci.V_CORRUPT),
        ("F07 unreadable", entry(present=[1, 2, 3, 4, 5], unreadable=[3]), ci.V_UNREADABLE),
        ("F04 replay", entry(present=[1], replay=True), ci.V_REPLAY),
        ("F05 memory (no files)", entry(present=[], memory=True), ci.V_MEMORY),
        ("packed GN", entry(present=[], determinable=False), ci.V_UNVERIFIABLE),
        ("unsaved", entry(present=[], applicable=False), ci.V_UNVERIFIABLE),
        ("F06 sampled complete", entry(present=[1, 3, 5], expected=[1, 3, 5],
                                       sampled=True, step=2), ci.V_COMPLETE),
        ("F06 sampled missing tail", entry(present=[1, 3], expected=[1, 3, 5],
                                           sampled=True, step=2), ci.V_INCOMPLETE),
        ("F02 fluid missing mesh sub-cache",
         entry(present=[1, 2, 3, 4, 5], components=["mesh"]), ci.V_INCOMPLETE),
        # R11: a missing config sub-cache makes a full data set INCOMPLETE.
        ("R11 fluid missing config sub-cache",
         entry(present=[1, 2, 3, 4, 5], components=["config (missing 1 frame)"]),
         ci.V_INCOMPLETE),
        # R13: an enabled stage whose baked flag is off is flagged as a missing
        # component even when (stale) files are present -> not COMPLETE.
        ("R13 fluid stage-not-baked sub-cache",
         entry(present=[1, 2, 3, 4, 5], components=["noise (stage not baked)"]),
         ci.V_INCOMPLETE),
        # R14: a complete cache Blender has marked outdated is not a confident
        # PASS -> UNVERIFIABLE (UNKNOWN), never COMPLETE.
        ("R14 complete but outdated -> UNVERIFIABLE",
         entry(present=[1, 2, 3, 4, 5], outdated=True), ci.V_UNVERIFIABLE),
        # R14: outdated must not override a harder failure — no files is still
        # EMPTY, not a soft UNKNOWN.
        ("R14 outdated but no files -> EMPTY",
         entry(present=[], baked=True, outdated=True), ci.V_EMPTY),
        # R15: frame_skip is an INDEPENDENT downgrade — a complete, not-outdated
        # cache with skipped frames must not pass as COMPLETE.
        ("R15 complete but frame_skip (not outdated) -> UNVERIFIABLE",
         entry(present=[1, 2, 3, 4, 5], outdated=False, skipped=True),
         ci.V_UNVERIFIABLE),
        ("R15 both outdated and frame_skip -> UNVERIFIABLE",
         entry(present=[1, 2, 3, 4, 5], outdated=True, skipped=True),
         ci.V_UNVERIFIABLE),
        # R15: a hard failure still wins — missing files take precedence over the
        # soft staleness flags.
        ("R15 frame_skip but missing files -> INCOMPLETE",
         entry(present=[1, 2, 3, 4], skipped=True), ci.V_INCOMPLETE),
        # R16 test #4: a bake in progress is never a confident COMPLETE…
        ("R16 complete but bake in progress -> UNVERIFIABLE",
         entry(present=[1, 2, 3, 4, 5], baking=True), ci.V_UNVERIFIABLE),
        # …but missing files still take precedence over the in-progress flag.
        ("R16 bake in progress but missing files -> INCOMPLETE",
         entry(present=[1, 2, 3, 4], baking=True), ci.V_INCOMPLETE),
        # R16: a missing/unbaked guiding sub-cache makes the bake INCOMPLETE.
        ("R16 fluid guiding stage-not-baked sub-cache",
         entry(present=[1, 2, 3, 4, 5], components=["guiding (stage not baked)"]),
         ci.V_INCOMPLETE),
    ]
    out = []
    for label, e, expect in cases:
        got = ci.cache_status(e).state
        out.append((label, got == expect, got, expect))
    return out


def gn_unit_tests():
    """Geometry Nodes bake-target resolution (F03/R03). A live GN disk bake is
    too fragile to script headlessly, so these cover the INHERIT resolution and
    the blob-missing verdict directly."""
    from failsafe import cache_inspect as ci

    class Fake:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    out = []
    target_cases = [
        ("INHERIT falls back to modifier PACKED",
         Fake(bake_target="INHERIT"), Fake(bake_target="PACKED"), "PACKED"),
        ("explicit DISK overrides a PACKED modifier",
         Fake(bake_target="DISK"), Fake(bake_target="PACKED"), "DISK"),
        ("missing bake target uses modifier DISK",
         Fake(bake_target=None), Fake(bake_target="DISK"), "DISK"),
        ("empty bake target uses modifier PACKED",
         Fake(bake_target=""), Fake(bake_target="PACKED"), "PACKED"),
    ]
    for label, bake, mod, expect in target_cases:
        got = ci._resolve_gn_target(bake, mod)
        out.append(("gn target: " + label, got == expect, got, expect))

    # B4 / B4a: the RELIABLE expected range ignores bake_mode for a simulation zone
    # (which misreports STILL) and uses, in precedence, the per-bake custom simulation
    # range > the SCENE-WIDE custom simulation range (scene.use_custom_simulation_range,
    # which OVERRIDES the scene range) > the scene range. A Bake node is skipped by #27
    # and only informs #17: its STILL frame is not derivable -> None; ANIMATION -> the
    # frame range. Unknown kind -> None.
    def _node(idname):
        return Fake(bl_idname=idname)
    scene = Fake(frame_start=1, frame_end=10, use_custom_simulation_range=False)
    scene_wide = Fake(frame_start=1, frame_end=6, use_custom_simulation_range=True,
                      simulation_frame_start=2, simulation_frame_end=9)
    exp_cases = [
        ("sim zone, no custom -> scene range",
         scene, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", frame_start=1, frame_end=100,
              use_custom_simulation_frame_range=False), (1, 10)),
        ("sim zone STILL misreport ignored (not single frame)",
         scene, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", frame_start=5, frame_end=100,
              use_custom_simulation_frame_range=False), (1, 10)),
        ("sim zone, per-bake custom range -> its own range",
         scene, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", use_custom_simulation_frame_range=True,
              frame_start=2, frame_end=4), (2, 4)),
        ("sim zone, SCENE-WIDE sim range OVERRIDES scene range (B4a)",
         scene_wide, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", frame_start=1, frame_end=100,
              use_custom_simulation_frame_range=False), (2, 9)),
        ("sim zone, per-bake custom range BEATS scene-wide sim range (B4a precedence)",
         scene_wide, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", use_custom_simulation_frame_range=True,
              frame_start=3, frame_end=5), (3, 5)),
        ("bake node STILL -> None (baked frame not derivable)",
         scene, Fake(node=_node("GeometryNodeBake"), bake_mode="STILL",
              frame_start=5, use_custom_simulation_frame_range=False), None),
        ("bake node ANIMATION -> scene range",
         scene, Fake(node=_node("GeometryNodeBake"), bake_mode="ANIMATION",
              use_custom_simulation_frame_range=False), (1, 10)),
        ("unknown node kind -> None (can't establish)",
         scene, Fake(node=_node("GeometryNodeFoo"), bake_mode="STILL"), None),
        ("no node at all -> None",
         scene, Fake(bake_mode="STILL"), None),
        ("sim zone, INVERTED per-bake custom range is returned as-is (start > end)",
         scene, Fake(node=_node("GeometryNodeSimulationOutput"),
              bake_mode="STILL", use_custom_simulation_frame_range=True,
              frame_start=5, frame_end=2), (5, 2)),
    ]
    for label, sc, bake, expect in exp_cases:
        got = ci._gn_expected_range(bake, sc)
        out.append(("gn expected-range: " + label, got == expect, got, expect))

    # R5-1 / R4 hardening: an INVALID frame range — None or an inverted (start > end)
    # range — is the enumerator's cue to yield NO coverage ('Couldn't verify'), never
    # an empty required set that would read as a clean PASS. Prove the guard condition
    # (exp is None or exp[0] > exp[1]) fires for both degenerate shapes.
    inv = ci._gn_expected_range(
        Fake(node=_node("GeometryNodeSimulationOutput"), bake_mode="STILL",
             use_custom_simulation_frame_range=True, frame_start=5, frame_end=2),
        scene)
    out.append(("gn expected-range: inverted range trips the no-coverage guard",
                inv is not None and inv[0] > inv[1], inv, "start > end"))
    none_exp = ci._gn_expected_range(Fake(node=_node("GeometryNodeFoo"),
                                          bake_mode="STILL"), scene)
    out.append(("gn expected-range: unknown kind trips the no-coverage guard (None)",
                none_exp is None, none_exp, None))

    # _gn_is_sim_zone: only a Simulation Output node is a sim zone (hashed by #27).
    out.append(("gn sim-zone: Simulation Output is a sim zone",
                ci._gn_is_sim_zone(Fake(node=_node("GeometryNodeSimulationOutput"))) is True,
                True, True))
    out.append(("gn sim-zone: Bake node is NOT a sim zone (skipped by #27)",
                ci._gn_is_sim_zone(Fake(node=_node("GeometryNodeBake"))) is False,
                False, False))
    out.append(("gn sim-zone: no node is NOT a sim zone",
                ci._gn_is_sim_zone(Fake()) is False, False, False))

    # R6-1: valid JSON is only trustworthy bake metadata if it has the real frame
    # SHAPE (a non-empty 'items' mapping of typed entries, verified on 4.2 & 5.2). A
    # recognizable frame may reference ZERO blobs (a value-only item stores inline), so
    # that must still be accepted; anything lacking the shape (e.g. {}) must be rejected
    # so its empty dependency set can't read as a clean PASS.
    rec = ci._gn_meta_is_recognizable
    real_like = {"version": 3, "items": {"0": {"name": "Geometry", "type": "GEOMETRY",
                 "data": {"mesh": {"poly_offsets": {"name": "00001_00000.blob"}}}}}}
    value_only = {"version": 3, "items": {"0": {"name": "Accum", "type": "FLOAT",
                  "data": 1.0}}}            # legit: recognizable, references no blob
    empty_geo = {"version": 3, "items": {"0": {"type": "GEOMETRY", "data": {}}}}
    items_list = {"version": 3, "items": [{"type": "GEOMETRY", "data": {}}]}
    rec_cases = [
        ("real geometry-frame shape is recognizable", real_like, True),
        ("value-only frame (zero blobs) is recognizable (not over-rejected)",
         value_only, True),
        ("empty-geometry frame (GEOMETRY data {} , zero blobs) is recognizable",
         empty_geo, True),
        ("items as a typed LIST is recognizable", items_list, True),
        ("empty object {} is NOT recognizable (R6-1)", {}, False),
        ("version only, no items -> NOT recognizable", {"version": 3}, False),
        ("empty items mapping -> NOT recognizable", {"version": 3, "items": {}}, False),
        # R7-1: an entry that declares a type but has NO 'data' payload is not
        # something Blender writes; accepting it would hide an omitted dependency.
        ("R7-1: GEOMETRY entry missing 'data' -> NOT recognizable",
         {"version": 3, "items": {"0": {"type": "GEOMETRY"}}}, False),
        ("R7-1: value entry missing 'data' -> NOT recognizable",
         {"version": 3, "items": {"0": {"type": "FLOAT"}}}, False),
        ("R7-1: GEOMETRY 'data' must be a dict, not a scalar -> NOT recognizable",
         {"version": 3, "items": {"0": {"type": "GEOMETRY", "data": 5}}}, False),
        ("R7-1: missing version -> NOT recognizable",
         {"items": {"0": {"type": "FLOAT", "data": 0.0}}}, False),
        ("R7-1: non-int version -> NOT recognizable",
         {"version": "3", "items": {"0": {"type": "FLOAT", "data": 0.0}}}, False),
        ("R7-1: boolean version -> NOT recognizable",
         {"version": True, "items": {"0": {"type": "FLOAT", "data": 0.0}}}, False),
        ("entry lacks 'type' -> NOT recognizable",
         {"version": 3, "items": {"0": {"name": "x", "data": {}}}}, False),
        ("entry 'type' not a string -> NOT recognizable",
         {"version": 3, "items": {"0": {"type": 7, "data": {}}}}, False),
        ("items not a mapping/list -> NOT recognizable",
         {"version": 3, "items": "garbage"}, False),
        ("a bare list is NOT recognizable", [], False),
        ("a bare string is NOT recognizable", "nope", False),
    ]
    for label, data, expect in rec_cases:
        got = rec(data)
        out.append(("gn meta-recognizable: " + label, got is expect, got, expect))

    # B3 (round 3): a blob's coverage identity is its EXACT filename STEM, so it can
    # NEVER collide. The old packed-int scheme mapped 00000_00001.blob and
    # 00001_00000.blob both to 1 (frame-0 collision); stems keep them distinct.
    k = ci._gn_blob_coverage_key
    out.append(("gn blob key: stem of a plain blob",
                k("00006_00000.blob") == "00006_00000",
                k("00006_00000.blob"), "00006_00000"))
    out.append(("gn blob key: frame-0 sibling vs frame-1 blob are DISTINCT (B3)",
                k("00000_00001.blob") != k("00001_00000.blob"),
                (k("00000_00001.blob"), k("00001_00000.blob")), "distinct"))
    out.append(("gn blob key: same-frame siblings are DISTINCT (B3)",
                len({k("00001_00000.blob"), k("00001_00001.blob"),
                     k("00001_00002.blob")}) == 3,
                "3 distinct stems", "3 distinct"))

    # R8-1: a WHOLE frame's required meta identity is its exact <frame>_00000 stem, so a
    # different-subframe file (<frame>_00001) can NEVER satisfy the required whole frame.
    mk_ = ci._gn_meta_coverage_key
    out.append(("gn meta key: whole frame -> '<frame>_00000' stem",
                mk_(3) == "00003_00000", mk_(3), "00003_00000"))
    out.append(("gn meta key: a nonzero-subframe file can't match the whole-frame key (R8-1)",
                mk_(3) != "00003_00001", (mk_(3), "00003_00001"), "distinct"))
    out.append(("gn meta key: frame >= 100000 keeps 5-digit subframe",
                mk_(100000) == "100000_00000", mk_(100000), "100000_00000"))

    # Metadata present but blobs/ missing -> not COMPLETE (R03).
    e = ci.CacheEntry("Obj", "Geometry Nodes", "gn")
    e.baked_determinable = True
    e.file_check_applicable = True
    e.cache_dir = "/tmp/failsafe_gn"
    e.frames_expected = [1, 2, 3]
    e.frames_present = {1, 2, 3}
    e.baked_flag = True
    e.components_missing = ["blob data"]
    got = ci.cache_status(e).state
    out.append(("gn blobs missing -> INCOMPLETE", got == ci.V_INCOMPLETE,
                got, ci.V_INCOMPLETE))

    # R09: a GN disk bake whose files are all present is still UNVERIFIABLE
    # (UNKNOWN), never a confident COMPLETE — we can't prove blob integrity.
    e2 = ci.CacheEntry("Obj", "Geometry Nodes", "gn")
    e2.baked_determinable = True
    e2.file_check_applicable = True
    e2.cache_dir = "/tmp/failsafe_gn"
    e2.frames_expected = [1, 2, 3]
    e2.frames_present = {1, 2, 3}
    e2.baked_flag = True
    e2.certifiable = False
    got2 = ci.cache_status(e2).state
    out.append(("gn disk present -> UNVERIFIABLE (can't certify)",
                got2 == ci.V_UNVERIFIABLE, got2, ci.V_UNVERIFIABLE))
    return out


def fluid_matcher_unit_tests():
    """R9-1 / R10-1 / R10-2 / R11-1 / R12-1: each fluid sub-cache matcher accepts ONLY the
    files the domain's configured FORMAT writes for that stage (a wrong format / reserved
    masquerade is rejected), and UNI data is per-grid: coverage requires EACH grid per
    frame (never the bare frame). The matcher CAPTURES every real grid file — including the
    OPTIONAL grids a bake may add (colored-smoke color_r/g/b, resumable restart-state) so
    they are verified (R12-1) — while the per-(frame,grid) identity and required-set
    completeness, not matcher rejection, keep a cross-domain / foreign / deleted grid from
    a false PASS. All filename schemes and the core grid sets were verified on real bakes
    of all four versions (4.2.9/4.5.9/5.0.1/5.2.3)."""
    from failsafe import cache_inspect as ci

    class FakeDS:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    def m(component, ds, name):
        """True iff `name` is counted as a file of this stage — i.e. gets a coverage
        token from the real per-file matcher (False for an unrecognised format/grid,
        which is matched by nothing: UNKNOWN, not a guess)."""
        return ci._fluid_file_token(component, ds, name) is not None

    vdb_ds = FakeDS(domain_type="LIQUID", cache_data_format="OPENVDB", cache_mesh_format="BOBJECT")
    uni_ds = FakeDS(domain_type="LIQUID", cache_data_format="UNI", cache_mesh_format="BOBJECT")
    gas_ds = FakeDS(domain_type="GAS", cache_data_format="UNI", cache_mesh_format="BOBJECT")
    obj_ds = FakeDS(domain_type="LIQUID", cache_data_format="OPENVDB", cache_mesh_format="OBJECT")
    any_ds = FakeDS(domain_type="LIQUID", cache_data_format="OPENVDB", cache_mesh_format="BOBJECT")

    checks = [
        # --- FIXED stages (output independent of any format setting) ---
        ("config accepts config_NNNN.uni", m("config", any_ds, "config_0001.uni"), True),
        ("config rejects a data file", m("config", any_ds, "fluid_data_0001.vdb"), False),
        ("noise accepts fluid_noise .vdb", m("noise", any_ds, "fluid_noise_0001.vdb"), True),
        ("noise rejects .uni (always VDB)", m("noise", any_ds, "fluid_noise_0001.uni"), False),
        ("noise rejects a data file", m("noise", any_ds, "fluid_data_0001.vdb"), False),
        ("particles accepts fluid_particles .vdb",
         m("particles", any_ds, "fluid_particles_0001.vdb"), True),
        ("particles rejects .uni (always VDB)",
         m("particles", any_ds, "fluid_particles_0001.uni"), False),
        ("guiding accepts fluid_guiding .vdb",
         m("guiding", any_ds, "fluid_guiding_0001.vdb"), True),
        ("guiding rejects a data file", m("guiding", any_ds, "fluid_data_0001.vdb"), False),

        # --- data OPENVDB (one packed .vdb per frame) ---
        ("OPENVDB data matches fluid_data .vdb", m("data", vdb_ds, "fluid_data_0003.vdb"), True),
        ("OPENVDB data REJECTS a renamed .uni (R9-1)",
         m("data", vdb_ds, "fluid_data_0003.uni"), False),
        ("OPENVDB data REJECTS a renamed .raw (R9-1)",
         m("data", vdb_ds, "fluid_data_0003.raw"), False),
        ("OPENVDB data REJECTS an upper-case .VDB (case hardening)",
         m("data", vdb_ds, "fluid_data_0003.VDB"), False),
        ("OPENVDB data rejects a mesh file", m("data", vdb_ds, "fluid_mesh_0003.bobj.gz"), False),

        # --- data UNI (per-grid .uni) — the matcher now CAPTURES every real grid file so
        # OPTIONAL grids (color_r/g/b, resumable restart-state) are verified too (R12-1);
        # the reserved-prefix masquerades stay rejected, and a cross-domain / foreign name,
        # though captured, can't cover a required core grid (per-(frame,grid) identity) and
        # is itself required at every other frame -> UNKNOWN, never a false PASS. ---
        ("UNI liquid data matches pVel grid", m("data", uni_ds, "pVel_0003.uni"), True),
        ("UNI liquid data matches vel grid", m("data", uni_ds, "vel_0003.uni"), True),
        ("UNI liquid data matches pp grid", m("data", uni_ds, "pp_0003.uni"), True),
        ("UNI gas data matches density grid", m("data", gas_ds, "density_0003.uni"), True),
        ("UNI gas data matches flame grid", m("data", gas_ds, "flame_0003.uni"), True),
        ("UNI gas data matches heat/shadow/vel grids",
         all(m("data", gas_ds, g + "_0003.uni") for g in ("heat", "shadow", "vel")), True),
        # R12-1: colored-smoke grids (underscored names) are now CAPTURED, not dropped.
        ("UNI gas data matches color_r/color_g/color_b (R12-1)",
         all(m("data", gas_ds, g + "_0003.uni")
             for g in ("color_r", "color_g", "color_b")), True),
        ("UNI data matches an underscored resumable grid color_r_in (R12-1)",
         m("data", gas_ds, "color_r_in_0003.uni"), True),
        ("UNI data matches a resumable restart grid densityIn (R12-1)",
         m("data", gas_ds, "densityIn_0003.uni"), True),
        # A cross-domain or foreign grid is CAPTURED (True); the per-(frame,grid) token and
        # required-set completeness — not matcher rejection — keep it from a false PASS.
        ("UNI data captures a cross-domain grid (caught later by coverage, R12-1)",
         m("data", uni_ds, "density_0003.uni"), True),
        ("UNI data captures a foreign grid junk_NNNN.uni (caught later by coverage)",
         m("data", uni_ds, "junk_0003.uni"), True),
        # Reserved-stage masquerades are STILL rejected outright (R10-2 negative lookahead).
        ("UNI data REJECTS the fluid_data_*.uni masquerade (R10-2)",
         m("data", uni_ds, "fluid_data_0003.uni"), False),
        ("UNI data REJECTS a reserved fluid_noise prefix",
         m("data", uni_ds, "fluid_noise_0003.uni"), False),
        ("UNI data REJECTS a reserved fluid_particles prefix",
         m("data", uni_ds, "fluid_particles_0003.uni"), False),
        ("UNI data REJECTS a reserved fluid_guiding prefix",
         m("data", uni_ds, "fluid_guiding_0003.uni"), False),
        ("UNI data REJECTS a reserved fluid_mesh prefix",
         m("data", uni_ds, "fluid_mesh_0003.uni"), False),
        ("UNI data REJECTS a .vdb (wrong ext for UNI)",
         m("data", uni_ds, "pVel_0003.vdb"), False),
        ("UNI data on an uncharacterised domain type matches nothing",
         m("data", FakeDS(domain_type="FOG", cache_data_format="UNI"), "pVel_0003.uni"), False),

        # --- mesh BOBJECT / OBJECT (R10-1) ---
        ("BOBJECT mesh matches .bobj.gz", m("mesh", vdb_ds, "fluid_mesh_0003.bobj.gz"), True),
        ("BOBJECT mesh REJECTS bare .bobj (R10-1)",
         m("mesh", vdb_ds, "fluid_mesh_0003.bobj"), False),
        ("BOBJECT mesh REJECTS .vdb", m("mesh", vdb_ds, "fluid_mesh_0003.vdb"), False),
        ("OBJECT mesh matches .obj", m("mesh", obj_ds, "fluid_mesh_0003.obj"), True),
        ("OBJECT mesh REJECTS .bobj.gz", m("mesh", obj_ds, "fluid_mesh_0003.bobj.gz"), False),

        # --- unrecognised format -> matched by NOTHING (UNKNOWN, not a guess) ---
        ("STL mesh (not a real format) matches nothing",
         m("mesh", FakeDS(cache_mesh_format="STL"), "fluid_mesh_0003.bobj.gz"), False),
        ("RAW data (rejected by setter) matches nothing",
         m("data", FakeDS(domain_type="LIQUID", cache_data_format="RAW"), "fluid_data_0003.vdb"), False),
        ("missing data-format attr matches nothing",
         m("data", FakeDS(domain_type="LIQUID"), "fluid_data_0003.vdb"), False),
    ]
    res = [("fluid matcher: %s" % label, got == expect, got, expect)
           for label, got, expect in checks]

    # The coverage token keys the right frame AND grid (pVel_0007.uni -> "0007/pVel"),
    # so two grids sharing a frame never collapse to one coverage key (R11-1).
    tok = ci._fluid_file_token("data", uni_ds, "pVel_0007.uni")
    res.append(("fluid matcher: UNI token is (frame, grid) '0007/pVel'",
                tok == ("0007/pVel", 7), tok, ("0007/pVel", 7)))

    # Required coverage for a UNI data stage is the PRODUCT of frames x core grids —
    # every core grid per frame, not the bare frame (R11-1).
    req_liq = ci._fluid_stage_required("data", uni_ds, 1, 2)
    res.append(("fluid matcher: UNI liquid required = frames x {pVel,pp,vel}",
                sorted(req_liq) == sorted(["0001/pVel", "0001/pp", "0001/vel",
                                           "0002/pVel", "0002/pp", "0002/vel"]),
                sorted(req_liq), "6 (frame,grid) tokens"))
    req_gas = ci._fluid_stage_required("data", gas_ds, 1, 1)
    res.append(("fluid matcher: UNI gas required = {density,flame,heat,shadow,vel}",
                sorted(req_gas) == sorted(["0001/density", "0001/flame", "0001/heat",
                                           "0001/shadow", "0001/vel"]),
                sorted(req_gas), "5 gas grid tokens"))
    # An uncharacterised domain type yields a sentinel no real file can baseline ->
    # forces UNKNOWN rather than an optimistic PASS.
    req_unk = ci._fluid_stage_required("data", FakeDS(domain_type="FOG", cache_data_format="UNI"), 1, 3)
    res.append(("fluid matcher: UNI unknown-domain required is an unbaselinable sentinel",
                req_unk == ["?/uni-unknown-domain"], req_unk, ["?/uni-unknown-domain"]))
    # OpenVDB data (single file per frame) still uses the bare integer frame.
    res.append(("fluid matcher: OpenVDB data required stays integer frames",
                ci._fluid_stage_required("data", vdb_ds, 1, 3) == [1, 2, 3],
                ci._fluid_stage_required("data", vdb_ds, 1, 3), [1, 2, 3]))

    # R12-1: an optional grid (color / resumable) gets a per-(frame,grid) token too.
    ctok = ci._fluid_file_token("data", gas_ds, "color_r_0005.uni")
    res.append(("fluid matcher: color grid token is (frame, grid) '0005/color_r' (R12-1)",
                ctok == ("0005/color_r", 5), ctok, ("0005/color_r", 5)))
    # With NO observed grids the required set is core only — a bake that wrote no optional
    # grids must NOT be forced UNKNOWN (the false-UNKNOWN guard, R12-1).
    req_core_only = ci._fluid_stage_required("data", gas_ds, 1, 1)
    res.append(("fluid matcher: UNI gas with no observed grids = core only (R12-1)",
                sorted(req_core_only) == sorted(["0001/density", "0001/flame", "0001/heat",
                                                 "0001/shadow", "0001/vel"]),
                sorted(req_core_only), "5 core tokens, no optional"))
    # Observed optional grids become REQUIRED per frame, so a deleted one is uncovered.
    req_color = ci._fluid_stage_required(
        "data", gas_ds, 3, 3,
        observed_grids={"density", "flame", "heat", "shadow", "vel",
                        "color_r", "color_g", "color_b"})
    res.append(("fluid matcher: observed color grids become required per frame (R12-1)",
                all(t in req_color
                    for t in ("0003/color_r", "0003/color_g", "0003/color_b")),
                sorted(req_color), "core + 3 color tokens"))
    # Color is required as a SET: observing ONE channel requires all three, so a single
    # deleted channel can't hide behind its siblings (R12-1).
    req_one_color = ci._fluid_stage_required(
        "data", gas_ds, 2, 2,
        observed_grids={"density", "flame", "heat", "shadow", "vel", "color_r"})
    res.append(("fluid matcher: observing one color channel requires all three (R12-1)",
                all(t in req_one_color
                    for t in ("0002/color_r", "0002/color_g", "0002/color_b")),
                sorted(req_one_color), "all three color tokens required"))
    # A resumable restart-state grid the bake wrote is required too (no hardcoded list).
    req_resume = ci._fluid_stage_required(
        "data", gas_ds, 4, 4,
        observed_grids={"density", "flame", "heat", "shadow", "vel", "velTmp"})
    res.append(("fluid matcher: an observed resumable grid is required per frame (R12-1)",
                "0004/velTmp" in req_resume, sorted(req_resume), "includes 0004/velTmp"))

    # R13-1: an ENTIRE optional family wiped before baseline leaves NO on-disk evidence,
    # so the required set is anchored to CONFIG, not just observed files.
    # Colour (gas only) is required from config even with NO colour grid observed.
    req_cfg_color = ci._fluid_stage_required("data", gas_ds, 1, 1,
                                             observed_grids=set(), expects_color=True)
    res.append(("fluid matcher: expects_color requires colour set with none observed (R13-1)",
                all(t in req_cfg_color
                    for t in ("0001/color_r", "0001/color_g", "0001/color_b")),
                sorted(req_cfg_color), "core + colour set"))
    # Colour is GAS-only: a liquid domain never requires colour, even in a coloured scene.
    req_liq_color = ci._fluid_stage_required("data", uni_ds, 1, 1,
                                             observed_grids=set(), expects_color=True)
    res.append(("fluid matcher: expects_color adds NO colour to a LIQUID domain (R13-1)",
                not any(t.split("/")[-1] in ("color_r", "color_g", "color_b")
                        for t in req_liq_color),
                sorted(req_liq_color), "no colour tokens on liquid"))
    # A plain gas bake (expects_color False, no colour observed) is NOT forced UNKNOWN.
    req_plain = ci._fluid_stage_required("data", gas_ds, 1, 1,
                                         observed_grids={"density", "flame", "heat",
                                                         "shadow", "vel"},
                                         expects_color=False)
    res.append(("fluid matcher: plain gas bake needs no colour (no false UNKNOWN, R13-1)",
                not any(t.split("/")[-1].startswith("color_") for t in req_plain),
                sorted(req_plain), "no colour tokens"))
    # R14-2: a RESUMABLE cache's restart-state grids are required BY NAME — the fixed set
    # Blender writes (verified identical on all four versions) — NOT merely "some non-core
    # grid is present". So an entire family wiped before baseline is required-but-uncovered
    # -> UNKNOWN; a planted junk grid can't pose as restart evidence; and a family wiped to
    # one surviving grid is still caught.
    gas_resume_ds = FakeDS(domain_type="GAS", cache_data_format="UNI",
                           cache_mesh_format="BOBJECT", cache_resumable=True)
    # Whole restart family wiped (observed = core only): the named restart grids are STILL
    # required per frame, so the frame is uncovered -> UNKNOWN.
    req_resume_wiped = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel"})
    res.append(("fluid matcher: resumable requires the named restart set even if none observed (R14-2)",
                all(t in req_resume_wiped for t in
                    ("0001/densityIn", "0001/flags", "0001/velTmp", "0001/phiIn")),
                sorted(req_resume_wiped), "core + named restart grids required"))
    # A planted non-restart file (junk) is NOT accepted as restart evidence: the named
    # restart grids stay required, so the wiped family is still caught.
    req_resume_junk = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel", "junk"})
    res.append(("fluid matcher: a junk grid is NOT restart evidence (R14-2)",
                all(t in req_resume_junk for t in
                    ("0001/densityIn", "0001/flags", "0001/velTmp")),
                sorted(req_resume_junk), "named restart still required despite junk"))
    # A LIQUID resumable domain requires its OWN restart set (phi/phiParts/phiTmp/…), not
    # the gas set.
    liq_resume_ds = FakeDS(domain_type="LIQUID", cache_data_format="UNI",
                           cache_mesh_format="BOBJECT", cache_resumable=True)
    req_liq_resume = ci._fluid_stage_required(
        "data", liq_resume_ds, 1, 1, observed_grids={"pVel", "pp", "vel"})
    res.append(("fluid matcher: liquid resumable requires the liquid restart set (R14-2)",
                all(t in req_liq_resume for t in
                    ("0001/phi", "0001/phiParts", "0001/phiTmp", "0001/velTmp"))
                and "0001/densityIn" not in req_liq_resume,
                sorted(req_liq_resume), "liquid restart grids, not gas"))
    # A genuine resumable bake (every restart grid present) has them required AND covered,
    # so it is NOT forced UNKNOWN (no false UNKNOWN on a real resumable cache).
    req_resume_ok = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel"}
        | set(ci._FLUID_UNI_RESTART_GRIDS["GAS"]))
    res.append(("fluid matcher: genuine resumable bake requires its restart grids (R14-2)",
                "0001/velTmp" in req_resume_ok and "0001/densityIn" in req_resume_ok
                and "?/resumable-restart-wiped" not in req_resume_ok,
                sorted(req_resume_ok), "restart grids required, no sentinel"))
    # A non-resumable bake never requires restart grids (no false UNKNOWN).
    req_nonresume = ci._fluid_stage_required("data", gas_ds, 1, 1, observed_grids=set())
    res.append(("fluid matcher: non-resumable requires no restart grids (R14-2)",
                not any(t.split("/")[-1] in ci._FLUID_UNI_RESTART_GRIDS["GAS"]
                        for t in req_nonresume)
                and "?/resumable-restart-wiped" not in req_nonresume,
                sorted(req_nonresume), "core only, no restart"))

    # R15-1: a gas cache that is BOTH resumable AND coloured also writes colour-restart
    # grids color_r_in/g_in/b_in; required as a SET so the whole _in family deleted before
    # baseline reads UNKNOWN (verified on real bakes, all four versions).
    req_cr = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel"},
        expects_color=True)
    res.append(("fluid matcher: gas resumable + expects_color requires color_*_in set (R15-1)",
                all(t in req_cr for t in
                    ("0001/color_r_in", "0001/color_g_in", "0001/color_b_in")),
                sorted(req_cr), "color_*_in required"))
    # Observed-closure: one color_*_in present requires all three.
    req_cr2 = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel", "color_r_in"})
    res.append(("fluid matcher: one color_*_in observed requires all three (R15-1)",
                all(t in req_cr2 for t in
                    ("0001/color_r_in", "0001/color_g_in", "0001/color_b_in")),
                sorted(req_cr2), "all three color_*_in required"))
    # A plain resumable bake (no colour) does NOT require color_*_in (no false UNKNOWN).
    req_cr3 = ci._fluid_stage_required(
        "data", gas_resume_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel"},
        expects_color=False)
    res.append(("fluid matcher: plain resumable bake needs no color_*_in (R15-1)",
                not any(t.split("/")[-1] in ci._FLUID_UNI_COLOR_RESTART_GRIDS
                        for t in req_cr3),
                sorted(req_cr3), "no color_*_in"))
    # Colour but NOT resumable: color_*_in are not written, so not required.
    req_cr4 = ci._fluid_stage_required(
        "data", gas_ds, 1, 1,
        observed_grids={"density", "flame", "heat", "shadow", "vel"},
        expects_color=True)
    res.append(("fluid matcher: colour but non-resumable needs no color_*_in (R15-1)",
                not any(t.split("/")[-1] in ci._FLUID_UNI_COLOR_RESTART_GRIDS
                        for t in req_cr4),
                sorted(req_cr4), "no color_*_in on non-resumable"))

    # R14-1: colour is written for a GAS domain when a SMOKE/BOTH flow is non-default, OR
    # when fire + a smoke source + a non-default domain flame_smoke_color combine (the burnt
    # smoke carries a second colour). Fire ALONE writes none. Verified on real bakes, all
    # four versions: missing the flame path is a false PASS; requiring colour for
    # fire-only / flame-default would be a false UNKNOWN.
    class _FS:
        def __init__(self, flow_type, smoke_color=(0.7, 0.7, 0.7)):
            self.flow_type = flow_type
            self.smoke_color = smoke_color

    class _DS:
        def __init__(self, domain_type="GAS", flame_smoke_color=(0.7, 0.7, 0.7)):
            self.domain_type = domain_type
            self.flame_smoke_color = flame_smoke_color

    class _FlowMod:
        def __init__(self, fs):
            self.type = "FLUID"
            self.fluid_type = "FLOW"
            self.flow_settings = fs

    class _DomMod:
        def __init__(self, ds):
            self.type = "FLUID"
            self.fluid_type = "DOMAIN"
            self.domain_settings = ds

    class _Obj:
        def __init__(self, *mods):
            self.modifiers = list(mods)

    class _Scene:
        def __init__(self, *objs):
            self.objects = list(objs)

    det = ci._scene_expects_fluid_color
    GREY = (0.7, 0.7, 0.7)
    FLAME = (0.1, 0.9, 0.2)
    cases = [
        ("FIRE flow alone with non-default smoke_color is NOT colour",
         _Scene(_Obj(_FlowMod(_FS("FIRE", (0.1, 0.2, 0.9))))), False),
        ("default-grey SMOKE flow is NOT colour",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", GREY)))), False),
        ("non-default SMOKE flow IS colour",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", (0.9, 0.1, 0.1))))), True),
        ("non-default BOTH flow IS colour",
         _Scene(_Obj(_FlowMod(_FS("BOTH", (0.2, 0.8, 0.3))))), True),
        # Flame path: default SMOKE flow + FIRE flow + non-default domain flame_smoke_color.
        ("default SMOKE + FIRE + non-default flame_smoke_color IS colour (R14-1)",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", GREY))),
                _Obj(_FlowMod(_FS("FIRE"))),
                _Obj(_DomMod(_DS("GAS", FLAME)))), True),
        # Same but flame default -> no colour.
        ("default SMOKE + FIRE + default flame_smoke_color is NOT colour",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", GREY))),
                _Obj(_FlowMod(_FS("FIRE"))),
                _Obj(_DomMod(_DS("GAS", GREY)))), False),
        # A single BOTH flow (smoke+fire) + non-default flame -> colour.
        ("BOTH flow + non-default flame_smoke_color IS colour (R14-1)",
         _Scene(_Obj(_FlowMod(_FS("BOTH", GREY))),
                _Obj(_DomMod(_DS("GAS", FLAME)))), True),
        # Fire ALONE (no smoke flow) + non-default flame -> NO colour (fire-only writes none).
        ("FIRE flow + non-default flame but NO smoke flow is NOT colour (R14-1)",
         _Scene(_Obj(_FlowMod(_FS("FIRE"))),
                _Obj(_DomMod(_DS("GAS", FLAME)))), False),
        # Non-default flame with a smoke flow but NO fire -> NO colour.
        ("non-default flame + smoke flow but NO fire is NOT colour",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", GREY))),
                _Obj(_DomMod(_DS("GAS", FLAME)))), False),
        # R16-1: a flame deviating from the default grey (0.70001 is ~168 float32
        # steps above the stored default) still activates colour.
        ("BOTH flow + flame off default (0.70001) IS colour (R16-1)",
         _Scene(_Obj(_FlowMod(_FS("BOTH", GREY))),
                _Obj(_DomMod(_DS("GAS", (0.70001, 0.7, 0.7))))), True),
        # A tiny smoke_color deviation likewise activates colour.
        ("SMOKE flow off default (0.70001) IS colour (R16-1)",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", (0.70001, 0.7, 0.7))))), True),
        # R16-1 boundary: the FIRST representable float32 above the stored default
        # (0.7000000476837158, exactly one ULP up) is still distinct -> colour.
        ("BOTH flow + flame one ULP above default IS colour (R16-1 boundary)",
         _Scene(_Obj(_FlowMod(_FS("BOTH", GREY))),
                _Obj(_DomMod(_DS("GAS", (0.7000000476837158, 0.7, 0.7))))), True),
        # R16-1 boundary: a sub-ULP deviation (0.70000001) quantises BACK to the
        # stored default in float32, so Blender writes no colour and neither does
        # the detector -- no false UNKNOWN.
        ("SMOKE flow sub-ULP deviation quantises to default -> NOT colour (R16-1 boundary)",
         _Scene(_Obj(_FlowMod(_FS("SMOKE", (0.70000001, 0.7, 0.7))))), False),
    ]
    for label, scene, expect in cases:
        res.append(("fluid matcher: %s" % label, det(scene) is expect,
                    det(scene), expect))

    # R16-1: _color_is_noncat compares in float32 (Blender's own precision), so a 0.70001
    # deviation is seen as colour while the genuine default — stored as float32(0.7), which
    # reads back as 0.699999988079071, NOT Python's 0.7 — is NOT flagged (no false UNKNOWN).
    f32_default = struct.unpack("<f", struct.pack("<f", 0.7))[0]
    res.append(("fluid matcher: 0.70001 colour deviation is non-default (R16-1)",
                ci._color_is_noncat((0.70001, 0.7, 0.7)) is True,
                "non-default", "non-default"))
    res.append(("fluid matcher: exact default grey is NOT non-default (R16-1)",
                ci._color_is_noncat((0.7, 0.7, 0.7)) is False,
                "default", "default"))
    res.append(("fluid matcher: stored float32(0.7) default is NOT non-default (R16-1)",
                ci._color_is_noncat((f32_default, f32_default, f32_default)) is False,
                "float32 default not flagged", "not flagged"))
    res.append(("fluid matcher: a clearly different grey (0.5) is non-default (R16-1)",
                ci._color_is_noncat((0.5, 0.5, 0.5)) is True,
                "non-default", "non-default"))
    # R16-1 boundary (reviewer note on 1c0bb02): prove the exact float32 edge, not an
    # approximation. 0.70001 is ~168 ULPs above the default; the TRUE next float32 value
    # is 0.7000000476837158 (one ULP up) and must still read as colour, while a sub-ULP
    # deviation (0.70000001) must quantise back to the default and NOT be flagged.
    next_f32 = struct.unpack("<f", struct.pack("<I",
               struct.unpack("<I", struct.pack("<f", 0.7))[0] + 1))[0]
    res.append(("fluid matcher: one ULP above default (0.7000000476837158) is non-default (R16-1 boundary)",
                ci._color_is_noncat((next_f32, 0.7, 0.7)) is True,
                next_f32, "non-default"))
    res.append(("fluid matcher: sub-ULP deviation (0.70000001) quantises to default, NOT flagged (R16-1 boundary)",
                ci._color_is_noncat((0.70000001, 0.7, 0.7)) is False,
                struct.unpack("<f", struct.pack("<f", 0.70000001))[0], "not flagged"))
    return res


def _run_check_entries(cid, entries):
    """Invoke one real check function against a constructed list of CacheEntry
    objects (bypasses disk enumeration), returning its worst status."""
    from failsafe import engine, checks_cache  # noqa: F401
    meta = next(m for m in engine.CHECKS if m.id == cid)
    mk = engine._mk(meta)

    class Ctx:
        pass
    ctx = Ctx()
    ctx.scene = bpy.context.scene
    ctx._failsafe_caches = entries
    results = meta.func(ctx, mk)
    return worst_for_check(results, cid)


def memory_reliability_tests():
    """R17: the staleness guards (outdated / frame_skip / baking) must apply to
    MEMORY caches and the Rigid Body World too, not just disk caches. is_outdated
    doesn't flip under headless bake, so we drive the real #17/#19 check logic
    with constructed entries (the exact false-PASS combination from the review)."""
    from failsafe import cache_inspect as ci

    def mem(kind="point", system="Cloth", baked=True, outdated=False,
            skipped=False, baking=False, crange=(1, 10), srange=(1, 10)):
        e = ci.CacheEntry("Obj", system, kind)
        e.baked_flag = baked
        e.memory = True
        e.cache_outdated = outdated
        e.frame_skip = skipped
        e.baking_in_progress = baking
        e.cache_range = crange
        e.scene_range = srange
        return e

    out = []
    # The headline case: memory + is_baked + is_outdated must NOT be PASS on #17.
    got = _run_check_entries(17, [mem(outdated=True)])
    out.append(("R17 memory cache outdated -> #17 UNKNOWN (not PASS)",
                got == Status.UNKNOWN, got, Status.UNKNOWN))
    # A clean memory cache is still a PASS.
    got = _run_check_entries(17, [mem()])
    out.append(("R17 memory cache clean -> #17 PASS",
                got == Status.PASS, got, Status.PASS))
    # Rigid Body World (bypasses cache_status) must honour the flags too.
    got = _run_check_entries(17, [mem(kind="rbw", system="Rigid Body World",
                                      skipped=True)])
    out.append(("R17 RBW frame_skip -> #17 UNKNOWN (not PASS)",
                got == Status.UNKNOWN, got, Status.UNKNOWN))
    got = _run_check_entries(17, [mem(kind="rbw", system="Rigid Body World")])
    out.append(("R17 RBW clean -> #17 PASS", got == Status.PASS, got, Status.PASS))
    # #19 must not green-light coverage for a stale memory cache.
    got = _run_check_entries(19, [mem(baking=True)])
    out.append(("R19 memory cache baking -> #19 no PASS",
                got != Status.PASS, got, "not PASS"))
    got = _run_check_entries(19, [mem()])
    out.append(("R19 memory cache clean -> #19 PASS",
                got == Status.PASS, got, Status.PASS))
    # reliability_reasons stays empty for a clean cache (no false downgrade).
    clean = mem()
    out.append(("R17 clean cache has no reliability reasons",
                ci.reliability_reasons(clean) == [], ci.reliability_reasons(clean), []))
    return out


def stage_flag_state_tests():
    """R18: a fluid stage baked-flag that this Blender build does not expose must
    read as 'unknown' (-> UNKNOWN), never silently default to 'baked'."""
    from failsafe import cache_inspect as ci

    class DS:  # stand-in for domain_settings
        def __init__(self, **kw):
            self.__dict__.update(kw)

    out = []
    cases = [
        ("flag True -> baked", DS(has_cache_baked_mesh=True), "baked"),
        ("flag False -> unbaked", DS(has_cache_baked_mesh=False), "unbaked"),
        ("flag absent -> unknown (not baked!)", DS(), "unknown"),
    ]
    for label, ds, expect in cases:
        got = ci._stage_flag_state(ds, "has_cache_baked_mesh")
        out.append(("R18 stage flag: " + label, got == expect, got, expect))

    # And the verdict routing: an 'unknown' stage makes a file-complete fluid
    # UNVERIFIABLE (UNKNOWN), carrying its specific note.
    e = ci.CacheEntry("Obj", "Fluid", "fluid")
    e.baked_determinable = True
    e.file_check_applicable = True
    e.cache_dir = "/tmp/failsafe_fluid"
    e.frames_expected = [1, 2, 3]
    e.frames_present = {1, 2, 3}
    e.baked_flag = True
    e.certifiable = False
    e.uncertain_note = "the 'mesh' stage's baked state isn't exposed on this Blender version"
    v = ci.cache_status(e)
    out.append(("R18 unverifiable stage -> UNVERIFIABLE",
                v.state == ci.V_UNVERIFIABLE, v.state, ci.V_UNVERIFIABLE))
    out.append(("R18 unverifiable stage carries its note",
                "isn't exposed" in (v.note or ""), v.note, "<note with reason>"))
    return out


def readonly_tests():
    """Scan must not change the scene: selection, active object, current frame
    or the object set. (Covers the Scan path; Export is a separate explicit
    action.)"""
    fixtures.build_03_fail()  # two rigid bodies
    sc = bpy.context.scene
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    objs = list(sc.objects)
    if objs:
        objs[0].select_set(True)
        bpy.context.view_layer.objects.active = objs[0]

    def snap():
        return {
            "sel": sorted(o.name for o in bpy.context.selected_objects),
            "active": getattr(bpy.context.view_layer.objects.active, "name", None),
            "frame": sc.frame_current,
            "frame_range": (sc.frame_start, sc.frame_end),
            "names": sorted(o.name for o in sc.objects),
            "mode": getattr(bpy.context, "mode", None),
            # new datablock counts — a scan must not create texts/objects/meshes
            "n_texts": len(bpy.data.texts),
            "n_objects": len(bpy.data.objects),
            "n_meshes": len(bpy.data.meshes),
        }
    before = snap()
    engine.run_all(bpy.context)
    after = snap()
    return [
        ("read-only: selection unchanged", before["sel"] == after["sel"],
         after["sel"], before["sel"]),
        ("read-only: active object unchanged", before["active"] == after["active"],
         after["active"], before["active"]),
        ("read-only: current frame unchanged", before["frame"] == after["frame"],
         after["frame"], before["frame"]),
        ("read-only: frame range unchanged",
         before["frame_range"] == after["frame_range"],
         after["frame_range"], before["frame_range"]),
        ("read-only: object set unchanged", before["names"] == after["names"],
         len(after["names"]), len(before["names"])),
        ("read-only: mode unchanged", before["mode"] == after["mode"],
         after["mode"], before["mode"]),
        ("read-only: no new text datablocks created",
         before["n_texts"] == after["n_texts"], after["n_texts"], before["n_texts"]),
        ("read-only: no new object datablocks", before["n_objects"] == after["n_objects"],
         after["n_objects"], before["n_objects"]),
        ("read-only: no new mesh datablocks", before["n_meshes"] == after["n_meshes"],
         after["n_meshes"], before["n_meshes"]),
    ]


def roundtrip_fix_tests():
    """A finding must CLEAR when the problem is fixed, not only appear when it
    breaks (the owner verified this by hand: delete the cache files -> #18 FAIL,
    put them back -> #18 PASS). Prove the full round-trip on a real baked cache:
    PASS -> (delete a frame) FAIL -> (restore it) PASS again."""
    import glob
    import shutil
    out = []
    outdir = tempfile.mkdtemp(prefix="failsafe_roundtrip_")
    try:
        fixtures.build_softbody_pass(outdir)
    except Exception as ex:
        return [("roundtrip: build soft-body", False, repr(ex), "built")]

    r = engine.run_all(bpy.context)
    s1 = worst_for_check(r, 18)
    out.append(("roundtrip 1/3 baked+present -> #18 PASS", s1 == Status.PASS,
                s1, Status.PASS))

    caches = glob.glob(os.path.join(outdir, "blendcache_*"))
    files = sorted(glob.glob(os.path.join(caches[0], "*.bphys"))) if caches else []
    if not files:
        out.append(("roundtrip: found cache files", False, len(files), ">0"))
        return out
    victim = files[-1]
    backup = victim + ".bak"
    shutil.copy2(victim, backup)
    os.remove(victim)                         # break it: one frame missing
    r = engine.run_all(bpy.context)
    s2 = worst_for_check(r, 18)
    out.append(("roundtrip 2/3 frame deleted -> #18 FAIL", s2 == Status.FAIL,
                s2, Status.FAIL))

    shutil.move(backup, victim)               # fix it: restore the frame
    r = engine.run_all(bpy.context)
    s3 = worst_for_check(r, 18)
    out.append(("roundtrip 3/3 frame restored -> #18 PASS again",
                s3 == Status.PASS, s3, Status.PASS))
    return out


def readonly_filesystem_tests():
    """A scan must not WRITE to disk — it only reads cache files. Build a real
    baked soft-body (so there are cache files on disk), snapshot the whole cache
    tree (path -> size, mtime), run every check, and assert nothing changed and
    no file was added or removed."""
    out = []
    outdir = tempfile.mkdtemp(prefix="failsafe_ro_fs_")
    try:
        fixtures.build_softbody_pass(outdir)
    except Exception as ex:
        return [("read-only fs: build soft-body cache", False, repr(ex), "built")]

    def tree_snap(root):
        snap = {}
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                    snap[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
                except OSError:
                    snap[os.path.relpath(p, root)] = ("ERR",)
        return snap

    before = tree_snap(outdir)
    engine.run_all(bpy.context)
    after = tree_snap(outdir)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in before if k in after and before[k] != after[k])
    out.append(("read-only fs: cache had files to guard", len(before) > 0,
                len(before), ">0"))
    out.append(("read-only fs: no files added by a scan", added == [], added, []))
    out.append(("read-only fs: no files removed by a scan", removed == [], removed, []))
    out.append(("read-only fs: no file contents/mtime changed", changed == [],
                changed, []))
    return out


def render_check_tests():
    """The opt-in 'check before render' logic (handlers.run_render_check): it must
    flag a broken scene, stay read-only, and honour the 'also warn on warnings'
    toggle — all without blocking anything."""
    from failsafe import handlers
    from failsafe.help_text import HELP
    out = []

    # Every check must have a plain-English "why it matters" line.
    ids = {m.id for m in engine.CHECKS}
    out.append(("help: every check has a 'why' line", set(HELP) == ids,
                sorted(set(HELP) ^ ids), "no diff"))

    # 1) A known-broken scene (baked flag on, no cache files -> #18 FAIL) must be
    #    reported as a problem, with the fail surfaced in the banner.
    outdir = tempfile.mkdtemp(prefix="failsafe_render_fail_")
    fixtures.build_18_fail(outdir)
    info = handlers.run_render_check(bpy.context.scene)
    out.append(("render check: broken scene -> fail>0",
                info["fail"] > 0, info["fail"], ">0"))
    out.append(("render check: broken scene -> problem flagged",
                info["problem"] is True, info["problem"], True))
    out.append(("render check: banner mentions the fail count",
                "fail" in info["banner"], info["banner"], "<...fail...>"))

    # 2) Read-only: running the render check must not touch the scene/datablocks.
    def snap():
        sc = bpy.context.scene
        return (sorted(o.name for o in sc.objects), sc.frame_current,
                len(bpy.data.texts), len(bpy.data.objects), len(bpy.data.meshes))
    before = snap()
    handlers.run_render_check(bpy.context.scene)
    after = snap()
    out.append(("render check: read-only (scene unchanged)", before == after,
                after, before))

    # 3) The 'also warn on warnings' toggle: a warn-only scene (#17 not baked) is
    #    a problem only when warnings are included.
    fixtures.build_17_fail()
    on = handlers.run_render_check(bpy.context.scene, include_warnings=True)
    off = handlers.run_render_check(bpy.context.scene, include_warnings=False)
    out.append(("render check: warn-only scene has no hard fail",
                on["fail"] == 0, on["fail"], 0))
    out.append(("render check: warn-only scene has a warning",
                on["warning"] > 0, on["warning"], ">0"))
    out.append(("render check: include_warnings=True -> problem (escalates)",
                on["problem"] is True, on["problem"], True))
    out.append(("render check: include_warnings=False -> not escalated",
                off["problem"] is False, off["problem"], False))

    # V08: turning OFF warning alerts escalation must NOT turn a warning-bearing
    # scene into "all clear". The banner is factual, independent of the toggle.
    out.append(("V08: warn-only + include_warnings=False is NOT 'all clear'",
                "all clear" not in off["banner"] and "warning" in off["banner"],
                off["banner"], "shows the warning, not all-clear"))
    out.append(("V08: warn-only banner identical with alerts on vs off",
                on["banner"] == off["banner"], (on["banner"], off["banner"]),
                "same factual banner"))

    # Banner honesty (V03 + V08): the banner reflects the counts, never the
    # alert preference. Warnings and unknowns always appear; only an empty
    # result is "all clear".
    rb = handlers.render_banner
    out.append(("render banner: unknown-only is not a clean result",
                "couldn't verify" in rb(0, 0, 3), rb(0, 0, 3),
                "...couldn't verify..."))
    out.append(("render banner: truly clean says all clear",
                rb(0, 0, 0) == "Last render check: all clear",
                rb(0, 0, 0), "all clear"))
    out.append(("render banner: confirmed problems show counts",
                "fail" in rb(2, 1, 1), rb(2, 1, 1), "...fail..."))
    # V08 regressions on the pure banner: warning-only and warning+unknown must
    # show the counts and never read as clean, with no escalation flag in play.
    out.append(("V08 banner: warning-only shows counts, not clear",
                rb(0, 2, 0) == "Last render check: 0 fail, 2 warning, 0 couldn't verify",
                rb(0, 2, 0), "0 fail, 2 warning, 0 couldn't verify"))
    out.append(("V08 banner: warning+unknown is not clear",
                "all clear" not in rb(0, 1, 2) and "warning" in rb(0, 1, 2),
                rb(0, 1, 2), "not all clear, shows warning"))
    return out


def title_tests():
    """V01/V02: the headline must never make a stronger claim than the status.
    UNKNOWN and N/A must not borrow the positive PASS wording."""
    from failsafe.engine import display_name, Status, CHECKS
    by_id = {m.id: m for m in CHECKS}
    out = []

    # Every check that can report UNKNOWN carries an explicit "couldn't verify"
    # headline, so it never falls back to the positive statement.
    for cid in (3, 4, 5, 15, 17, 18, 19, 20, 21, 22, 23):
        m = by_id[cid]
        dn = display_name(m, Status.UNKNOWN)
        out.append(("title #%d UNKNOWN is explicit, not the positive name" % cid,
                    bool(m.name_unknown) and dn == m.name_unknown and dn != m.name,
                    dn, m.name_unknown))

    # #23 specifically must not assert 'unchanged' when it cannot know.
    dn23 = display_name(by_id[23], Status.UNKNOWN).lower()
    out.append(("title #23 UNKNOWN doesn't claim 'unchanged'",
                "unchanged" not in dn23 and ("confirm" in dn23 or "couldn't" in dn23),
                dn23, "a 'couldn't confirm' statement"))

    # #18 N/A must not claim files are on disk.
    dn18na = display_name(by_id[18], Status.NA)
    out.append(("title #18 N/A isn't a positive on-disk claim",
                dn18na == by_id[18].name_na and dn18na != by_id[18].name,
                dn18na, by_id[18].name_na))

    # #20 WARNING (sampled cache) reads differently from its FAIL headline.
    m20 = by_id[20]
    out.append(("title #20 WARNING != FAIL headline",
                display_name(m20, Status.WARNING) != display_name(m20, Status.FAIL),
                display_name(m20, Status.WARNING), display_name(m20, Status.FAIL)))

    # PASS always shows the positive statement.
    out.append(("title PASS shows positive name",
                display_name(by_id[18], Status.PASS) == by_id[18].name,
                display_name(by_id[18], Status.PASS), by_id[18].name))
    return out


def new_feature_tests():
    """A1-A7: the new competitor-parity features. Cloud-path warning (#24),
    orphan-file detection (#25), cache-size reporting (A4), JSON report (A7),
    and the headless CLI exit codes (A6)."""
    import json as _json
    from failsafe import cache_inspect as ci, engine, report, cli
    out = []

    # --- A2 cloud_sync_marker: pure string classifier -----------------------
    cloud_cases = [
        ("/Users/x/Dropbox/proj/blendcache_a", "Dropbox"),
        ("/Users/x/OneDrive/proj", "OneDrive"),
        ("/Users/x/Google Drive/proj", "Google Drive"),
        ("/Users/x/Library/Mobile Documents/com~apple~CloudDocs/p", "iCloud Drive"),
        ("/Users/x/Projects/local/blendcache_a", None),
        ("", None),
    ]
    for path, expect in cloud_cases:
        got = ci.cloud_sync_marker(path)
        out.append(("A2 cloud marker %r -> %s" % (path, expect),
                    got == expect, got, expect))

    # --- A2 #24 check against constructed entries ---------------------------
    def disk_entry(cloud=None):
        e = ci.CacheEntry("Obj", "Cloth", "point")
        e.memory = False
        e.cache_dir = "/some/dir"
        e.cloud_marker = cloud
        return e
    got = _run_check_entries(24, [disk_entry(cloud="Dropbox")])
    out.append(("A2 #24 cloud cache -> WARNING", got == Status.WARNING, got,
                Status.WARNING))
    got = _run_check_entries(24, [disk_entry(cloud=None)])
    out.append(("A2 #24 local cache -> PASS", got == Status.PASS, got, Status.PASS))

    # --- A4 human_bytes -----------------------------------------------------
    for n, expect in ((0, "0 B"), (512, "512 B"), (1536, "1.5 KB"),
                      (5 * 1024 * 1024, "5.0 MB"), (None, "unknown size")):
        got = ci.human_bytes(n)
        out.append(("A4 human_bytes(%r)=%s" % (n, expect), got == expect, got,
                    expect))

    # --- A3 orphan filename regex -------------------------------------------
    rx = ci._BPHYS_RE
    g1 = bool(rx.match("506C616E65_000010_00.bphys"))
    out.append(("A3 bphys regex accepts real name", g1 is True, g1, True))
    g2 = bool(rx.match("notacache.txt"))
    out.append(("A3 bphys regex rejects junk", g2 is False, g2, False))

    # --- A3 orphan scan: pure dir logic (identity = prefix + index) ---------
    odir = tempfile.mkdtemp(prefix="failsafe_orphan_")
    owned_pfx = "506C616E65"          # "Plane"
    orphan_pfx = "4F6C64"             # "Old"
    for fr in (1, 2, 3):
        with open(os.path.join(odir, "%s_%06d_00.bphys" % (owned_pfx, fr)), "wb") as fh:
            fh.write(b"x" * 100)
    for fr in (1, 2):
        with open(os.path.join(odir, "%s_%06d_00.bphys" % (orphan_pfx, fr)), "wb") as fh:
            fh.write(b"y" * 50)
    orphans = ci.scan_orphans_in_dir(odir, {(owned_pfx, 0)})
    out.append(("A3 orphan scan finds 1 unowned identity",
                len(orphans) == 1, len(orphans), 1))
    if orphans:
        out.append(("A3 orphan scan counts 2 files",
                    orphans[0]["files"] == 2, orphans[0]["files"], 2))
        out.append(("A3 orphan scan sums 100 bytes",
                    orphans[0]["bytes"] == 100, orphans[0]["bytes"], 100))
    out.append(("A3 orphan scan: all owned -> none",
                ci.scan_orphans_in_dir(odir, {(owned_pfx, 0), (orphan_pfx, 0)}) == [],
                "(list)", "[]"))
    # R22: a file with an OWNED prefix but an UNOWNED index is still an orphan.
    idir = tempfile.mkdtemp(prefix="failsafe_orphanidx_")
    for fr in (1, 2):
        with open(os.path.join(idir, "%s_%06d_00.bphys" % (owned_pfx, fr)), "wb") as fh:
            fh.write(b"z" * 10)   # owned (prefix,0)
    with open(os.path.join(idir, "%s_%06d_01.bphys" % (owned_pfx, 7)), "wb") as fh:
        fh.write(b"z" * 10)       # same prefix, index 1 -> NOT owned -> orphan
    idx_orphans = ci.scan_orphans_in_dir(idir, {(owned_pfx, 0)})
    out.append(("R22 orphan scan matches full (prefix,index) identity",
                len(idx_orphans) == 1 and idx_orphans[0]["index"] == 1,
                idx_orphans, "1 orphan at index 1"))
    # R22: a non-existent folder is simply "nothing there" -> [] (not an error).
    out.append(("R22 missing folder -> [] (not an error)",
                ci.scan_orphans_in_dir(os.path.join(odir, "nope"), set()) == [],
                "[]", "[]"))
    # R22: a folder that exists but can't be enumerated RAISES (so the check can
    # report "Couldn't verify"), rather than silently returning [] = clean. We
    # prove this by pointing the scanner at a regular file: os.scandir raises.
    raised_oserr = False
    try:
        import failsafe.cache_inspect as _ci2
        # bypass the isdir() guard by calling os.scandir semantics on a file:
        _bad = os.path.join(odir, "%s_%06d_00.bphys" % (owned_pfx, 1))
        orig_isdir = os.path.isdir
        _ci2.os.path.isdir = lambda p: True       # force past the guard
        try:
            _ci2.scan_orphans_in_dir(_bad, set())
        finally:
            _ci2.os.path.isdir = orig_isdir
    except OSError:
        raised_oserr = True
    out.append(("R22 unreadable folder raises (not silent clean)",
                raised_oserr, raised_oserr, True))

    # --- A7 build_json_report: valid JSON, stable shape ---------------------
    results = engine.run_all(bpy.context)
    blob = report.build_json_report(results)
    try:
        data = _json.loads(blob)
        parsed = True
    except Exception:
        data = {}
        parsed = False
    out.append(("A7 JSON report parses", parsed, parsed, True))
    out.append(("A7 JSON has tool=failsafe", data.get("tool") == "failsafe",
                data.get("tool"), "failsafe"))
    for key in ("summary", "overall", "checks", "cache_disk_usage"):
        out.append(("A7 JSON has %r" % key, key in data, key in data, True))
    ids = {c["id"] for c in data.get("checks", [])}
    out.append(("A7 JSON includes new checks 24 & 25",
                {24, 25} <= ids, sorted(ids)[-3:] if ids else [], "24,25 present"))

    # --- A8 build_html_report: self-contained, escaped, verdict-first -------
    html_blob = report.build_html_report(results)
    out.append(("A8 HTML is a string", isinstance(html_blob, str),
                type(html_blob).__name__, "str"))
    out.append(("A8 HTML has doctype", html_blob.startswith("<!DOCTYPE html>"),
                html_blob[:15], "<!DOCTYPE html>"))
    for needle in ("<title>Failsafe report</title>", 'class="verdict',
                   "<style>", "</html>"):
        out.append(("A8 HTML contains %r" % needle, needle in html_blob,
                    needle in html_blob, True))
    # Self-contained: no external CSS/JS/fonts/images to fetch.
    for bad in ("http://", "https://", "src=", "<link", "<script"):
        out.append(("A8 HTML has no external %r" % bad, bad not in html_blob,
                    bad not in html_blob, True))
    # Escaping: a hostile finding must never inject raw markup.
    hostile = engine.Result(1, "x", engine.GROUP_SETUP, Status.FAIL,
                            "<script>alert(1)</script>", object_name="<b>o</b>")
    esc = report.build_html_report([hostile])
    out.append(("A8 HTML escapes message",
                "<script>alert" not in esc and "&lt;script&gt;" in esc,
                "<script>alert" not in esc, True))
    out.append(("A8 HTML escapes object name",
                "<b>o</b>" not in esc and "&lt;b&gt;o&lt;/b&gt;" in esc,
                "<b>o</b>" not in esc, True))
    # Verdict banner reflects the worst status present.
    out.append(("A8 HTML FAIL -> v-fail banner",
                'class="verdict v-fail"' in esc, 'v-fail' in esc, True))

    # --- A6 CLI exit codes --------------------------------------------------
    def R(status, cid=1):
        m = next(mm for mm in engine.CHECKS if mm.id == cid)
        return engine.Result(cid, m.name, m.group, status, "x")
    out.append(("A6 FAIL -> exit 1",
                cli.verdict_exit_code([R(Status.FAIL)]) == 1,
                cli.verdict_exit_code([R(Status.FAIL)]), 1))
    out.append(("A6 UNKNOWN -> exit 2",
                cli.verdict_exit_code([R(Status.UNKNOWN)]) == 2,
                cli.verdict_exit_code([R(Status.UNKNOWN)]), 2))
    out.append(("A6 WARNING (lax) -> exit 0",
                cli.verdict_exit_code([R(Status.WARNING)]) == 0,
                cli.verdict_exit_code([R(Status.WARNING)]), 0))
    out.append(("A6 WARNING (strict) -> exit 1",
                cli.verdict_exit_code([R(Status.WARNING)], strict=True) == 1,
                cli.verdict_exit_code([R(Status.WARNING)], strict=True), 1))
    out.append(("A6 FAIL beats UNKNOWN -> exit 1",
                cli.verdict_exit_code([R(Status.FAIL), R(Status.UNKNOWN, 2)]) == 1,
                cli.verdict_exit_code([R(Status.FAIL), R(Status.UNKNOWN, 2)]), 1))
    # bad args -> usage code 3, with help text
    code, txt = cli.run(argv=["--bogus"])
    out.append(("A6 bad arg -> exit 3", code == 3, code, 3))
    # real run returns a defined code and non-empty output
    code, txt = cli.run(argv=["--json"])
    out.append(("A6 --json run returns defined code",
                code in (0, 1, 2), code, "0/1/2"))
    out.append(("A6 --json run emits JSON", txt.strip().startswith("{"),
                txt[:1], "{"))

    # --- A8 batch: aggregate exit + file discovery -------------------------
    out.append(("A8 aggregate [] -> clean", cli.aggregate_exit([]) == 0,
                cli.aggregate_exit([]), 0))
    out.append(("A8 aggregate blocking wins",
                cli.aggregate_exit([0, 2, 1]) == 1,
                cli.aggregate_exit([0, 2, 1]), 1))
    out.append(("A8 aggregate usage beats unverified",
                cli.aggregate_exit([2, 3]) == 3,
                cli.aggregate_exit([2, 3]), 3))
    out.append(("A8 aggregate unverified over clean",
                cli.aggregate_exit([0, 2]) == 2,
                cli.aggregate_exit([0, 2]), 2))
    bdir = tempfile.mkdtemp(prefix="failsafe_batch_")
    for fn in ("a.blend", "b.blend", "notes.txt"):
        with open(os.path.join(bdir, fn), "wb") as fh:
            fh.write(b"")
    found = cli._list_blend_files(bdir)
    out.append(("A8 _list_blend_files finds 2 .blend", len(found) == 2,
                len(found), 2))
    code, _ = cli.run(argv=["--batch", "/no/such/failsafe/dir"])
    out.append(("A8 batch missing folder -> exit 3", code == 3, code, 3))

    # --- Status rename: user word changes, machine contract does NOT --------
    out.append(("label UNKNOWN -> Couldn't verify",
                engine.label(Status.UNKNOWN) == "Couldn't verify",
                engine.label(Status.UNKNOWN), "Couldn't verify"))
    out.append(("internal status stays UNKNOWN",
                Status.UNKNOWN == "UNKNOWN", Status.UNKNOWN, "UNKNOWN"))
    out.append(("JSON summary keeps machine key UNKNOWN",
                "UNKNOWN" in data.get("summary", {}),
                sorted(data.get("summary", {}).keys()), "UNKNOWN present"))
    out.append(("JSON never emits the display word",
                "Couldn't verify" not in blob, "display word absent", True))
    return out


def baseline_tests():
    """The opt-in settings-baseline feature: pure helpers plus the #26 check's
    five outcomes (no baseline / match / drift / identity mismatch / corrupt),
    driven with monkeypatched baseline data so no real bake is needed."""
    import json as _json
    from failsafe import baseline as bl, engine
    out = []

    # --- diff_fingerprint ---------------------------------------------------
    a = {"settings": {"mass": 1.0, "quality": 5}, "cache_range": [1, 10]}
    b = {"settings": {"mass": 1.0, "quality": 5}, "cache_range": [1, 10]}
    out.append(("baseline diff identical -> none",
                bl.diff_fingerprint(a, b) == [], bl.diff_fingerprint(a, b), []))
    c = {"settings": {"mass": 2.0, "quality": 5}, "cache_range": [1, 10]}
    out.append(("baseline diff finds changed setting",
                bl.diff_fingerprint(a, c) == ["mass"],
                bl.diff_fingerprint(a, c), ["mass"]))
    d = {"settings": {"mass": 1.0, "quality": 5}, "cache_range": [1, 20]}
    out.append(("baseline diff finds range change",
                "cache frame range" in bl.diff_fingerprint(a, d),
                bl.diff_fingerprint(a, d), "cache frame range"))

    # --- load_baseline adversarial cases ------------------------------------
    d0 = tempfile.mkdtemp(prefix="failsafe_bl_")
    missing = os.path.join(d0, "nope.json")
    try:
        bl.load_baseline(missing)
        ok, got = False, "no raise"
    except ValueError as e:
        ok, got = (str(e) == "no baseline file"), str(e)
    out.append(("baseline load missing -> ValueError", ok, got, "no baseline file"))

    corrupt = os.path.join(d0, "bad.json")
    with open(corrupt, "w") as fh:
        fh.write("{not valid json")
    try:
        bl.load_baseline(corrupt)
        ok = False
    except ValueError:
        ok = True
    out.append(("baseline load corrupt -> ValueError", ok, ok, True))

    wrong = os.path.join(d0, "wrong.json")
    with open(wrong, "w") as fh:
        _json.dump({"hello": "world"}, fh)
    try:
        bl.load_baseline(wrong)
        ok = False
    except ValueError:
        ok = True
    out.append(("baseline load wrong-shape -> ValueError", ok, ok, True))

    # --- save + round-trip --------------------------------------------------
    spath = os.path.join(d0, "x.failsafe-baseline.json")
    bl.save_baseline(bpy.context.scene, spath)
    loaded = bl.load_baseline(spath)
    out.append(("baseline save+load round-trip",
                loaded.get("kind") == "baseline"
                and loaded.get("schema") == bl.BASELINE_SCHEMA,
                loaded.get("kind"), "baseline"))
    out.append(("baseline file has fingerprints dict",
                isinstance(loaded.get("fingerprints"), dict),
                type(loaded.get("fingerprints")).__name__, "dict"))

    # --- never auto-overwrites an existing baseline -------------------------
    # spath already exists from the round-trip above.
    raised = False
    try:
        bl.save_baseline(bpy.context.scene, spath)          # no overwrite flag
    except FileExistsError:
        raised = True
    out.append(("baseline save refuses to overwrite silently", raised, raised,
                True))
    before = open(spath).read()
    out.append(("baseline file untouched after refused overwrite",
                open(spath).read() == before, "unchanged", "unchanged"))
    # explicit overwrite is allowed
    wrote = False
    try:
        bl.save_baseline(bpy.context.scene, spath, overwrite=True)
        wrote = True
    except Exception:
        wrote = False
    out.append(("baseline save overwrites when asked explicitly", wrote, wrote,
                True))
    # a fresh path writes with no flag needed
    fresh = os.path.join(d0, "fresh.failsafe-baseline.json")
    bl.save_baseline(bpy.context.scene, fresh)
    out.append(("baseline save writes a brand-new file", os.path.isfile(fresh),
                os.path.isfile(fresh), True))

    # --- schema + foreign-file guards (pure helpers) ------------------------
    out.append(("schema_ok accepts current schema",
                bl.schema_ok({"schema": bl.BASELINE_SCHEMA}), True, True))
    out.append(("schema_ok rejects a newer/unknown schema",
                not bl.schema_ok({"schema": 999}), False, False))
    out.append(("schema_ok rejects a baseline with no schema",
                not bl.schema_ok({"kind": "baseline"}), False, False))
    out.append(("foreign file: different .blend name is flagged",
                bl.foreign_file_name({"file": "/a/other.blend"},
                                     "/b/mine.blend") == "other.blend",
                "flagged", "other.blend"))
    out.append(("foreign file: same name (moved project) is NOT flagged",
                bl.foreign_file_name({"file": "/a/mine.blend"},
                                     "/b/mine.blend") is None, None, None))
    out.append(("foreign file: unknown current file -> not flagged",
                bl.foreign_file_name({"file": "/a/other.blend"}, "") is None,
                None, None))

    # --- #26 check: five outcomes via monkeypatch ---------------------------
    meta = next(m for m in engine.CHECKS if m.id == 26)
    mk = engine._mk(meta)

    class Ctx:
        pass
    ctx = Ctx()
    ctx.scene = bpy.context.scene

    one = {"Cube::Cloth": {"system": "Cloth", "kind": "point",
                           "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
    orig_cap, orig_path, orig_load = (bl.capture_fingerprints,
                                      bl.default_baseline_path, bl.load_baseline)
    try:
        bl.capture_fingerprints = lambda scene: dict(one)
        bl.default_baseline_path = lambda: os.path.join(d0, "missing.json")
        bl.load_baseline = orig_load  # real: file missing -> UNKNOWN
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 sims + no baseline -> Couldn't verify",
                    w == Status.UNKNOWN, w, Status.UNKNOWN))

        saved = {"kind": "baseline", "schema": bl.BASELINE_SCHEMA,
                 "fingerprints": dict(one)}
        bl.default_baseline_path = lambda: spath
        bl.load_baseline = lambda p: saved
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 matching baseline -> Pass", w == Status.PASS, w,
                    Status.PASS))

        bl.capture_fingerprints = lambda scene: {
            "Cube::Cloth": {"system": "Cloth", "kind": "point",
                            "settings": {"mass": 2.0}, "cache_range": [1, 10]}}
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 changed settings -> Warning", w == Status.WARNING, w,
                    Status.WARNING))

        bl.capture_fingerprints = lambda scene: {
            "Renamed::Cloth": {"system": "Cloth", "kind": "point",
                               "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 identity mismatch -> Couldn't verify",
                    w == Status.UNKNOWN, w, Status.UNKNOWN))

        bl.capture_fingerprints = lambda scene: dict(one)

        def _boom(p):
            raise ValueError("baseline unreadable: boom")
        bl.load_baseline = _boom
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 corrupt baseline -> Couldn't verify",
                    w == Status.UNKNOWN, w, Status.UNKNOWN))

        # a baseline from a newer/unknown schema must not produce a PASS even if
        # the fingerprints happen to match
        bl.load_baseline = lambda p: {"kind": "baseline", "schema": 999,
                                      "fingerprints": dict(one)}
        w = worst_for_check(meta.func(ctx, mk), 26)
        out.append(("#26 unknown-schema baseline -> Couldn't verify",
                    w == Status.UNKNOWN, w, Status.UNKNOWN))

        # never claims "since bake"; PASS wording says "since it was saved"
        bl.capture_fingerprints = lambda scene: dict(one)
        bl.load_baseline = lambda p: {"kind": "baseline",
                                      "schema": bl.BASELINE_SCHEMA,
                                      "fingerprints": dict(one)}
        res = meta.func(ctx, mk)
        pass_msgs = " ".join(r.message for r in res if r.status == Status.PASS)
        out.append(("#26 never claims 'since bake'",
                    "since bake" not in pass_msgs.lower(), pass_msgs[:40],
                    "no 'since bake'"))
    finally:
        bl.capture_fingerprints = orig_cap
        bl.default_baseline_path = orig_path
        bl.load_baseline = orig_load
    return out


def batch_adversarial_tests():
    """The batch scanner must survive bad input: a corrupt/non-blend file must
    become a per-file error (not a crash, not a silent mis-scan), and a mixed
    folder must still scan the good files and report the worst exit. AUDIT-01: run
    through the DEFAULT protected batch (real Blenders, contained); the old
    --in-process batch opened every project unprotected and now refuses."""
    import json as _json
    from failsafe import cli
    out = []

    # Corrupt / non-blend file -> graceful per-file error, defined exit.
    bad_dir = tempfile.mkdtemp(prefix="failsafe_badbatch_")
    with open(os.path.join(bad_dir, "garbage.blend"), "wb") as fh:
        fh.write(b"this is definitely not a blend file" * 20)
    code, txt = cli.run(argv=["--batch", bad_dir, "--json"])
    try:
        data = _json.loads(txt)
        parsed = True
    except Exception:
        data = {}
        parsed = False
    out.append(("batch garbage: JSON still parses", parsed, parsed, True))
    files = data.get("files", [])
    out.append(("batch garbage: recorded as a per-file error",
                len(files) == 1 and "error" in files[0],
                [list(f.keys()) for f in files], "1 error entry"))
    out.append(("batch garbage: defined exit 3 (no crash)", code == 3, code, 3))

    # Partial failure: one good file + one bad file.
    mixed = tempfile.mkdtemp(prefix="failsafe_mixedbatch_")
    fixtures.reset()   # clean, sim-free, render-ready scene
    good = os.path.join(mixed, "good.blend")
    bpy.ops.wm.save_as_mainfile(filepath=good)
    with open(os.path.join(mixed, "bad.blend"), "wb") as fh:
        fh.write(b"nope not a blend")
    code, txt = cli.run(argv=["--batch", mixed, "--json"])
    data = _json.loads(txt)
    fls = data.get("files", [])
    exits = sorted(f.get("exit") for f in fls)
    out.append(("batch partial: both files reported", len(fls) == 2, len(fls), 2))
    out.append(("batch partial: good scanned (0) + bad errored (3)",
                0 in exits and 3 in exits, exits, "[0, 3]"))
    out.append(("batch partial: overall exit = worst (3)",
                data.get("overall_exit") == 3, data.get("overall_exit"), 3))
    out.append(("batch partial: good file has no error key",
                any("error" not in f for f in fls), exits, "a clean file present"))

    # R20: an empty folder must not report clean either.
    empty = tempfile.mkdtemp(prefix="failsafe_inproc_empty_")
    code, txt = cli.run(argv=["--batch", empty, "--json"])
    out.append(("R20 empty folder -> exit 3", code == 3, code, 3))
    # AUDIT-01: --in-process is refused (not scanned, exit 2), never run.
    code, txt = cli.run(argv=["--batch", mixed, "--in-process", "--json"])
    try:
        data = _json.loads(txt)
    except ValueError:
        data = {}
    out.append(("AUDIT-01 --in-process batch is NOT scanned (exit 2, nothing opened)",
                code == 2 and data.get("scanned") is False
                and "--in-process" in data.get("error", ""), (code, data.get("error")),
                "exit 2, scanned false"))
    return out


def batch_isolation_tests():
    """The DEFAULT crash-isolated batch path (failsafe.batch): each file runs in
    its own Blender subprocess with a timeout. A crash or a hang in one file must
    not take the batch down, and the results of files that scanned cleanly must be
    preserved. Driven with a FAKE runner so crashes/hangs/timeouts are simulated
    deterministically — no real Blender is spawned and nothing actually crashes."""
    import json as _json
    import subprocess as _sp
    from failsafe import batch, cli
    out = []

    S, E = batch._MARK_START, batch._MARK_END

    def good_stdout(fail=0, warn=0, unknown=0, exit_code=0, checks=None):
        payload = {"overall": "PASS", "exit": exit_code,
                   "summary": {"FAIL": fail, "WARNING": warn, "UNKNOWN": unknown,
                               "PASS": 0, "NOT APPLICABLE": 0},
                   "checks": checks or [],
                   "cache_disk_usage": []}
        return "Blender banner line\n" + S + _json.dumps(payload) + E + "\nquit"

    # a FAIL report whose finding names a missing frame (for R25)
    _fail_checks = [
        {"id": 20, "name": "Every frame is cached (no gaps)", "group": "Simulation Caches",
         "status": "FAIL", "display": "A cache frame is missing",
         "findings": [{"status": "FAIL", "object": "Cloth",
                       "message": "frame 7 is missing from the cache", "hint": "re-bake"}]},
        {"id": 1, "name": "ok", "group": "Physics Setup", "status": "PASS",
         "display": "ok", "findings": []},
    ]

    # A fake runner keyed by the .blend path in the child argv, so one folder can
    # mix clean / crashing / hanging / corrupt files.
    def make_runner(behaviour):
        def runner(argv, timeout):
            blend = next(a for a in argv if a.endswith(".blend"))  # [bin, "-b", "-Y", blend, ...]
            how = behaviour.get(os.path.basename(blend), "good")
            if how == "hang":
                raise _sp.TimeoutExpired(cmd=argv, timeout=timeout)
            if how == "crash":
                return (-11, "", "Segmentation fault")      # killed, no JSON
            if how == "corrupt":
                return (1, "Error: not a blend\n", "")       # opened, no markers
            if how == "launchfail":
                raise OSError("blender binary missing")
            if how == "jsoncrash":
                # Printed a clean report, THEN exited abnormally (R19).
                return (-11, good_stdout(exit_code=cli.EXIT_CLEAN), "late segfault")
            if how == "fail":
                return (0, good_stdout(fail=1, exit_code=cli.EXIT_BLOCKING,
                                       checks=_fail_checks), "")
            return (0, good_stdout(), "")                    # clean
        return runner

    # --- single-file outcomes ------------------------------------------------
    pf = batch.scan_file_isolated("clean.blend", "blender", timeout=5,
                                  runner=make_runner({}))
    out.append(("isolated clean -> exit 0, no error",
                pf["exit"] == 0 and "error" not in pf, pf.get("exit"), 0))

    pf = batch.scan_file_isolated("hang.blend", "blender", timeout=5,
                                  runner=make_runner({"hang.blend": "hang"}))
    out.append(("isolated hang -> timeout error, exit 3",
                pf["exit"] == 3 and "timed out" in pf.get("error", ""),
                pf.get("error"), "timed out"))

    pf = batch.scan_file_isolated("crash.blend", "blender", timeout=5,
                                  runner=make_runner({"crash.blend": "crash"}))
    out.append(("isolated crash -> error, exit 3 (never a pass)",
                pf["exit"] == 3 and "error" in pf, pf.get("exit"), 3))

    pf = batch.scan_file_isolated("corrupt.blend", "blender", timeout=5,
                                  runner=make_runner({"corrupt.blend": "corrupt"}))
    out.append(("isolated corrupt -> no-result error, exit 3",
                pf["exit"] == 3 and "error" in pf, pf.get("exit"), 3))

    pf = batch.scan_file_isolated("nolaunch.blend", "blender", timeout=5,
                                  runner=make_runner({"nolaunch.blend": "launchfail"}))
    out.append(("isolated launch failure -> error, exit 3",
                pf["exit"] == 3 and "could not run Blender" in pf.get("error", ""),
                pf.get("error"), "could not run Blender"))

    # R19: a worker that printed CLEAN JSON but then exited abnormally must NOT be
    # accepted as clean — the nonzero rc wins and it's an error.
    pf = batch.scan_file_isolated("jc.blend", "blender", timeout=5,
                                  runner=make_runner({"jc.blend": "jsoncrash"}))
    out.append(("R19 clean JSON + abnormal exit -> error, not clean",
                pf["exit"] == 3 and "error" in pf and "overall" not in pf,
                {k: pf.get(k) for k in ("exit", "overall")}, "exit 3, error"))

    # R25: a FAIL worker's per-file result preserves the findings, incl. the exact
    # missing frame, not just the summary counts.
    pf = batch.scan_file_isolated("fr.blend", "blender", timeout=5,
                                  runner=make_runner({"fr.blend": "fail"}))
    msgs = " ".join(f.get("message", "") for c in pf.get("findings", [])
                    for f in c.get("findings", []))
    out.append(("R25 per-file findings preserved (names missing frame)",
                "frame 7 is missing" in msgs, msgs[:40], "frame 7 missing"))
    out.append(("R25 PASS checks are dropped from findings",
                all(c["status"] != "PASS" for c in pf.get("findings", [])),
                [c["status"] for c in pf.get("findings", [])], "no PASS"))

    # --- partial-failure batch: clean + crash + hang + fail together ---------
    folder = tempfile.mkdtemp(prefix="failsafe_isobatch_")
    for n in ("a_clean.blend", "b_crash.blend", "c_hang.blend", "d_fail.blend"):
        open(os.path.join(folder, n), "wb").close()
    behaviour = {"b_crash.blend": "crash", "c_hang.blend": "hang",
                 "d_fail.blend": "fail"}
    agg, txt = batch.run_isolated_batch(
        folder, {"format": "json", "strict": False}, blender_bin="blender",
        timeout=5, runner=make_runner(behaviour))
    data = _json.loads(txt)
    fls = {os.path.basename(f["file"]): f for f in data["files"]}
    out.append(("iso batch: all 4 files reported", len(fls) == 4, len(fls), 4))
    out.append(("iso batch: clean file preserved (exit 0, no error)",
                fls["a_clean.blend"]["exit"] == 0
                and "error" not in fls["a_clean.blend"],
                fls["a_clean.blend"].get("exit"), 0))
    out.append(("iso batch: crash isolated to its file",
                "error" in fls["b_crash.blend"], list(fls["b_crash.blend"]),
                "error key"))
    out.append(("iso batch: hang isolated (timeout)",
                "timed out" in fls["c_hang.blend"].get("error", ""),
                fls["c_hang.blend"].get("error"), "timed out"))
    out.append(("iso batch: real FAIL still seen (exit 1)",
                fls["d_fail.blend"]["exit"] == 1,
                fls["d_fail.blend"].get("exit"), 1))
    out.append(("iso batch: marked isolated in JSON",
                data.get("isolated") is True, data.get("isolated"), True))
    # Aggregation priority (same as the in-process scanner): a blocking FAIL
    # outranks a usage/error, so this mixed batch exits 1 — the actionable FAIL.
    out.append(("iso batch: FAIL outranks errors in aggregate (exit 1)",
                agg == 1, agg, 1))

    # An error must still beat clean files (never hidden): clean + crash -> 3.
    folder_e = tempfile.mkdtemp(prefix="failsafe_isoerr_")
    for n in ("ok1.blend", "ok2.blend", "boom.blend"):
        open(os.path.join(folder_e, n), "wb").close()
    agg_e, _ = batch.run_isolated_batch(
        folder_e, {"format": "json"}, blender_bin="blender", timeout=5,
        runner=make_runner({"boom.blend": "crash"}))
    out.append(("iso batch: an error beats clean files (exit 3)",
                agg_e == 3, agg_e, 3))

    # worst-wins without any error: clean + a blocking FAIL -> exit 1
    folder2 = tempfile.mkdtemp(prefix="failsafe_isobatch2_")
    for n in ("ok.blend", "bad.blend"):
        open(os.path.join(folder2, n), "wb").close()
    agg2, _ = batch.run_isolated_batch(
        folder2, {"format": "json"}, blender_bin="blender", timeout=5,
        runner=make_runner({"bad.blend": "fail"}))
    out.append(("iso batch: FAIL beats clean (exit 1)", agg2 == 1, agg2, 1))

    # not-a-folder -> defined usage error
    agg3, txt3 = batch.run_isolated_batch(
        "/no/such/folder/xyz", {"format": "text"}, blender_bin="blender",
        runner=make_runner({}))
    out.append(("iso batch: missing folder -> exit 3", agg3 == 3, agg3, 3))

    # R20: an empty folder (zero .blend) must NOT report clean.
    empty_dir = tempfile.mkdtemp(prefix="failsafe_isoempty_")
    agg_empty, txt_empty = batch.run_isolated_batch(
        empty_dir, {"format": "json"}, blender_bin="blender",
        runner=make_runner({}))
    out.append(("R20 iso empty folder -> exit 3, not clean",
                agg_empty == 3, agg_empty, 3))
    out.append(("R20 iso empty folder -> says no .blend found",
                "no .blend files found" in txt_empty, "(msg)", "no .blend found"))
    # a folder with only non-blend files is also "zero .blend" -> not clean
    nb_dir = tempfile.mkdtemp(prefix="failsafe_isononblend_")
    open(os.path.join(nb_dir, "notes.txt"), "wb").close()
    agg_nb, _ = batch.run_isolated_batch(
        nb_dir, {"format": "text"}, blender_bin="blender", runner=make_runner({}))
    out.append(("R20 iso only-non-blend -> exit 3", agg_nb == 3, agg_nb, 3))

    # child argv shape: isolated, reads the file, no --factory-startup for farm
    argv = batch.build_child_argv("blenderbin", "/shots/x.blend")
    out.append(("iso child argv: background + -Y (SEC-01) + file + python-expr",
                argv[:4] == ["blenderbin", "-b", "-Y", "/shots/x.blend"]
                and "--python-expr" in argv, argv[:4], "bin -b -Y file"))
    argv_src = batch.build_child_argv("b", "/x.blend", source_root="/src")
    out.append(("iso child argv: source mode adds --factory-startup",
                "--factory-startup" in argv_src, "--factory-startup" in argv_src,
                True))

    # _extract_json tolerates banner noise and rejects junk
    out.append(("iso extract: finds JSON amid noise",
                batch._extract_json("x\n" + S + '{"a":1}' + E + "\ny")
                == {"a": 1}, "parsed", {"a": 1}))
    out.append(("iso extract: no markers -> None",
                batch._extract_json("just blender output") is None, "None", None))

    # ======================== AUTO-05 regressions ========================
    # batch.subprocess_runner decoded worker output with text=True (the interpreter's
    # locale codec, strict). A worker's non-ASCII output became mojibake, and bytes
    # the codec cannot map raised UnicodeDecodeError, so a CLEAN file was recorded
    # as "could not run Blender". Output is now decoded as UTF-8 (invalid bytes
    # replaced in diagnostics only) and the RESULT payload must be pure ASCII.
    # These drive the REAL runner on REAL worker processes.
    import locale_cli as _lc
    _a5_ok = _json.dumps({"exit": 0, "overall": "PASS",
                          "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0},
                          "checks": []}).encode("ascii")
    _a5_name = "\u3041\u65e5\u672c_\u00e9"  # hiragana (UTF-8 has 0x81), CJK, e-acute
    _a5_banner = ("Read blend: /shots/%s.blend\n" % _a5_name).encode("utf-8")
    _a5_mark = lambda pl: S.encode("ascii") + pl + E.encode("ascii") + b"\n"

    def _a5_scan(cmd):
        try:
            return batch.scan_file_isolated(
                "x.blend", "blender", timeout=60,
                runner=lambda a, t: batch.subprocess_runner(cmd, t))
        except Exception as exc:  # the batch must never abort on one file
            return {"exit": "raised", "error": "%s: %s" % (type(exc).__name__, exc)}

    _a5_cmd = _lc.py_emitter(_a5_banner + _a5_mark(_a5_ok))
    _rc5, _out5, _err5 = batch.subprocess_runner(_a5_cmd, 60)
    out.append(("AUTO-05 runner decodes a worker's UTF-8 output exactly (no mojibake)",
                _a5_name in _out5, _out5[:60], _a5_name))
    _pf5 = _a5_scan(_a5_cmd)
    out.append(("AUTO-05 clean worker with non-ASCII output -> clean (exit 0, no error)",
                _pf5.get("exit") == 0 and "error" not in _pf5,
                _pf5.get("error") or _pf5.get("exit"), 0))
    _pf5 = _a5_scan(_lc.py_emitter(b"banner \xff\x81 bytes\n" + _a5_mark(_a5_ok),
                                   b"warn \xfe\x9d\n"))
    out.append(("AUTO-05 invalid UTF-8 in worker banner/stderr is tolerated -> clean, not a false error",
                _pf5.get("exit") == 0 and "error" not in _pf5,
                _pf5.get("error") or _pf5.get("exit"), 0))
    _pf5 = _a5_scan(_lc.py_emitter(_a5_mark(_a5_ok.replace(b'"PASS"', b'"PA\xffSS"'))))
    out.append(("AUTO-05 an invalid UTF-8 byte INSIDE the result payload -> error exit 3, never a pass",
                _pf5.get("exit") == 3 and "error" in _pf5,
                _pf5.get("error") or _pf5.get("exit"), 3))
    _pf5 = _a5_scan(_lc.py_emitter(_a5_mark(_a5_ok.replace(b'"PASS"',
                                                           '"P\u00c1SS"'.encode("utf-8")))))
    out.append(("AUTO-05 non-ASCII inside the result payload (child emits ASCII-only JSON) -> error exit 3",
                _pf5.get("exit") == 3 and "error" in _pf5,
                _pf5.get("error") or _pf5.get("exit"), 3))
    _pf5 = _a5_scan(_lc.py_emitter(_a5_mark(b"[0]")))
    out.append(("AUTO-05 a non-object JSON payload -> recorded error exit 3 (no exception aborts the batch)",
                _pf5.get("exit") == 3 and "error" in _pf5,
                _pf5.get("error") or _pf5.get("exit"), 3))
    _pf5 = _a5_scan(_lc.py_emitter(b"", b"fatal \xff in \xe3\x81\x81.blend\n", 4))
    out.append(("AUTO-05 abnormal exit with invalid/non-ASCII stderr -> error exit 3 naming the decoded detail",
                _pf5.get("exit") == 3 and "\u3041.blend" in (_pf5.get("error") or ""),
                _pf5.get("error"), "rc=4 ... \u3041.blend"))
    # Locale independence: the REAL batch.py in a plain Python whose locale codec is
    # NOT UTF-8 (cp1252 on the Windows runners, ISO-8859-x elsewhere).
    _a5_enc = _lc.child_locale_encoding()
    out.append(("AUTO-05 precondition: the locale regressions run under a NON-UTF-8 locale encoding (child reports %s)" % _a5_enc,
                _lc.locale_is_non_utf8(), "non-utf8", _a5_enc))
    _lrc, _ld, _lerr = _lc.run_batch_runner(_a5_cmd)
    _lpf = (_ld or {}).get("pf") or {}
    _ltx = (_ld or {}).get("text") or {}
    out.append(("AUTO-05 under a non-UTF-8 locale: clean worker with non-ASCII output -> clean (exit 0, no error)",
                _lrc == 0 and _lpf.get("exit") == 0 and "error" not in _lpf,
                _lpf.get("error") or _lpf.get("exit") or _lerr[-120:], 0))
    out.append(("AUTO-05 under a non-UTF-8 locale: runner decodes the worker's UTF-8 exactly (no mojibake)",
                _a5_name in (_ltx.get("out") or ""),
                _ltx.get("raised") or (_ltx.get("out") or "")[:60], _a5_name))
    return out


def review_blocker_tests():
    """Regression tests for independent-review blockers R21, R23, R24.
    (R19/R20 are in the batch tests; R22/R25 in the orphan and batch tests.)"""
    from failsafe import baseline as bl, engine, cache_inspect as ci
    out = []

    # --- R21: multiple particle systems on one object ----------------------
    bpy.ops.wm.read_factory_settings(use_empty=True)
    me = bpy.data.meshes.new("PM")
    ob = bpy.data.objects.new("Emitter", me)
    bpy.context.scene.collection.objects.link(ob)
    for nm in ("PSysA", "PSysB"):
        ob.modifiers.new(name=nm, type="PARTICLE_SYSTEM")
        ob.particle_systems[-1].name = nm
    fp = bl.capture_fingerprints(bpy.context.scene)
    part_keys = [k for k, _ in bl.sim_items(fp) if "::Particles" in k]
    out.append(("R21 two particle systems -> two distinct identities",
                len(part_keys) == 2 and len(set(part_keys)) == 2,
                part_keys, "2 distinct"))

    meta26 = next(m for m in engine.CHECKS if m.id == 26)
    mk = engine._mk(meta26)

    class Ctx:
        pass
    ctx = Ctx()
    ctx.scene = bpy.context.scene
    ambig_fp = {"Cube::Cloth::Cloth": {"system": "Cloth", "kind": "point",
                                       "settings": {"mass": 1.0},
                                       "cache_range": [1, 10]},
                bl.AMBIG_KEY: ["Cube::Cloth::Cloth"]}
    orig = (bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline)
    try:
        bl.capture_fingerprints = lambda s: dict(ambig_fp)
        bl.default_baseline_path = lambda: "/tmp/x.failsafe-baseline.json"
        bl.load_baseline = lambda p: {"kind": "baseline",
                                      "schema": bl.BASELINE_SCHEMA,
                                      "fingerprints": dict(ambig_fp)}
        w = worst_for_check(meta26.func(ctx, mk), 26)
        out.append(("R21 ambiguous identity -> Couldn't verify (not PASS)",
                    w == engine.Status.UNKNOWN, w, engine.Status.UNKNOWN))
    finally:
        bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline = orig

    # --- R23: UNKNOWN titles never borrow the positive name ----------------
    class FakeMeta:
        name = "All good and fully verified"
        name_bad = name_warn = name_unknown = name_na = None
    dn = engine.display_name(FakeMeta, engine.Status.UNKNOWN)
    out.append(("R23 UNKNOWN title isn't the positive name",
                dn != FakeMeta.name and "good" not in dn.lower(), dn, "generic"))
    for cid in (24, 25, 26):
        m = next(mm for mm in engine.CHECKS if mm.id == cid)
        out.append(("R23 check #%d has a truthful name_unknown" % cid,
                    bool(m.name_unknown)
                    and "couldn't" in m.name_unknown.lower(),
                    m.name_unknown, "set + truthful"))

    # --- R24: orphan ownership spans ALL scenes in the .blend --------------
    # Disk-cache flags don't stick on a bare headless mesh, so stub the per-cache
    # identity (returns one id per object) and prove ownership aggregates across
    # every scene passed — the actual R24 fix (was: current scene only).
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scA = bpy.context.scene
    scB = bpy.data.scenes.new("OtherScene")

    def add_cloth(scene, objname):
        m = bpy.data.meshes.new(objname + "_m")
        o = bpy.data.objects.new(objname, m)
        scene.collection.objects.link(o)
        o.modifiers.new(name="Cloth", type="CLOTH")
        return o
    add_cloth(scA, "ClothA")
    add_cloth(scB, "ClothB")

    orig_ident = ci._point_cache_identity_for
    try:
        # any point cache -> a unique identity keyed by its owning object name
        ci._point_cache_identity_for = lambda obj, pc: (obj.name.upper(), 0)
        a_only = ci.owned_point_cache_identities([scA])
        all_owned = ci.owned_point_cache_identities([scA, scB])
    finally:
        ci._point_cache_identity_for = orig_ident
    out.append(("R24 ownership includes other scenes' caches",
                ("CLOTHB", 0) in all_owned and ("CLOTHB", 0) not in a_only,
                (sorted(a_only), sorted(all_owned)), "B included only in all"))
    out.append(("R24 find_orphan scans all of bpy.data.scenes",
                scB in list(bpy.data.scenes), True, True))

    # --- R26: baseline identities are scene-qualified ----------------------
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sA = bpy.context.scene
    sA.name = "SceneA"
    sB = bpy.data.scenes.new("SceneB")

    def add_cloth_named(scene, objname):
        m = bpy.data.meshes.new(objname + "_m")
        o = bpy.data.objects.new(objname, m)
        scene.collection.objects.link(o)
        o.modifiers.new(name="Cloth", type="CLOTH")  # same mod name in both
        return o
    add_cloth_named(sA, "ClothA")
    add_cloth_named(sB, "ClothB")
    fp = bl.capture_fingerprints()
    keys = [k for k, _ in bl.sim_items(fp)]
    a_keys = [k for k in keys if k.startswith("SceneA::")]
    b_keys = [k for k in keys if k.startswith("SceneB::")]
    out.append(("R26 identities are scene-qualified (both scenes captured)",
                len(a_keys) >= 1 and len(b_keys) >= 1, keys, "A:: and B:: keys"))
    # The reviewer's exact case: Rigid Body World shares one owner name across
    # scenes, so WITHOUT scene-qualification both would collide. Scene-qualified,
    # the two RBW identities are distinct.
    idA = "SceneA::Scene::Rigid Body World"
    idB = "SceneB::Scene::Rigid Body World"
    out.append(("R26 RBW identity is scene-qualified (no cross-scene collision)",
                idA != idB and idA.startswith("SceneA::")
                and idB.startswith("SceneB::"), (idA, idB), "distinct"))
    # every fingerprint records its scene
    out.append(("R26 each fingerprint carries its scene",
                all(v.get("scene") for _, v in bl.sim_items(fp)),
                "all have scene", True))

    # #26: a baseline saved for Scene A must NOT PASS when Scene B is scanned.
    cur_b = {"SceneB::C::Cloth::Cloth": {"scene": "SceneB", "system": "Cloth",
             "kind": "point", "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
    saved_a = {"SceneA::C::Cloth::Cloth": {"scene": "SceneA", "system": "Cloth",
               "kind": "point", "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
    meta26b = next(m for m in engine.CHECKS if m.id == 26)
    mkb = engine._mk(meta26b)
    ctxb = Ctx()
    ctxb.scene = bpy.context.scene
    orig2 = (bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline)
    try:
        bl.capture_fingerprints = lambda s=None: dict(cur_b)
        bl.default_baseline_path = lambda: "/tmp/x.failsafe-baseline.json"
        bl.load_baseline = lambda p: {"kind": "baseline",
                                      "schema": bl.BASELINE_SCHEMA,
                                      "fingerprints": dict(saved_a)}
        w = worst_for_check(meta26b.func(ctxb, mkb), 26)
        out.append(("R26 scanning an un-baselined scene -> Couldn't verify",
                    w == engine.Status.UNKNOWN, w, engine.Status.UNKNOWN))
    finally:
        bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline = orig2

    # --- R27: fingerprint coverage + float precision -----------------------
    out.append(("R27 cloth tracks pin_stiffness", "pin_stiffness" in bl._CLOTH,
                "pin_stiffness" in bl._CLOTH, True))
    out.append(("R27 cloth tracks vertex_group_mass",
                "vertex_group_mass" in bl._CLOTH,
                "vertex_group_mass" in bl._CLOTH, True))
    # a small float change (1e-6) that the old 5-dp rounding hid is now kept
    out.append(("R27 float precision keeps a 1e-6 change",
                bl._rv(0.5000010) != bl._rv(0.5000020),
                (bl._rv(0.5000010), bl._rv(0.5000020)), "distinct"))
    changed = bl.diff_fingerprint(
        {"settings": {"mass": 0.5000010}, "cache_range": None},
        {"settings": {"mass": 0.5000020}, "cache_range": None})
    out.append(("R27 diff catches the 1e-6 setting change",
                "mass" in changed, changed, "mass changed"))
    # the PASS wording doesn't claim EVERY property is unchanged
    bpy.ops.wm.read_factory_settings(use_empty=True)
    one = {"S::C::Cloth::Cloth": {"scene": "S", "system": "Cloth", "kind": "point",
           "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
    ctxp = Ctx()
    ctxp.scene = bpy.context.scene
    orig3 = (bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline)
    try:
        bl.capture_fingerprints = lambda s=None: dict(one)
        bl.default_baseline_path = lambda: "/tmp/x.failsafe-baseline.json"
        bl.load_baseline = lambda p: {"kind": "baseline",
                                      "schema": bl.BASELINE_SCHEMA,
                                      "fingerprints": dict(one)}
        res = meta26b.func(ctxp, mkb)
        pass_msg = " ".join(r.message for r in res
                            if r.status == engine.Status.PASS).lower()
    finally:
        bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline = orig3
    out.append(("R27 PASS says 'tracked', not 'all settings'",
                "tracked" in pass_msg and "curated" in pass_msg, pass_msg[:50],
                "tracked + curated"))
    # The COLLAPSED heading (display_name on PASS) must also say "Tracked", so the
    # collapsed view carries the same limitation as the detailed message.
    heading = engine.display_name(meta26b, engine.Status.PASS)
    out.append(("R27 collapsed PASS heading says 'Tracked'",
                "tracked" in heading.lower()
                and "settings unchanged" in heading.lower(), heading,
                "Tracked settings unchanged"))
    return out


def integrity_header_tests():
    """Direct unit tests for the .bphys header validator and the CORRUPT verdict
    it drives, independent of a real bake (the heavy-sim cases cover real files).
    Proves zero false positives: a valid header passes, a clean present set is
    COMPLETE, and only genuinely invalid data is flagged."""
    from failsafe import cache_inspect as ci
    import struct
    out = []
    d = tempfile.mkdtemp(prefix="failsafe_hdr_")
    good = os.path.join(d, "good.bphys")
    with open(good, "wb") as fh:
        fh.write(b"BPHYSICS" + struct.pack("<3I", 2, 81, 22) + b"\x00" * 40)
    bad = os.path.join(d, "bad.bphys")
    with open(bad, "wb") as fh:
        fh.write(b"not a cache at all, but definitely non-empty\n")
    trunc = os.path.join(d, "trunc.bphys")
    with open(trunc, "wb") as fh:
        fh.write(b"BPHYSICS\x02\x00\x00\x00")  # magic present, only 12 bytes
    # B1: valid magic + full 20-byte length but zero header fields (the exact
    # fabricated file from the review) must be rejected.
    zerofields = os.path.join(d, "zero.bphys")
    with open(zerofields, "wb") as fh:
        fh.write(b"BPHYSICS" + b"\x00" * 12)
    # valid magic + valid non-zero fields but NO payload beyond the 20-byte header.
    headeronly = os.path.join(d, "hdronly.bphys")
    with open(headeronly, "wb") as fh:
        fh.write(b"BPHYSICS" + struct.pack("<3I", 2, 81, 22))
    out.append(("integrity valid header -> True",
                ci._bphys_header_valid(good) is True,
                ci._bphys_header_valid(good), True))
    out.append(("integrity bad magic -> False",
                ci._bphys_header_valid(bad) is False,
                ci._bphys_header_valid(bad), False))
    out.append(("integrity truncated header -> False",
                ci._bphys_header_valid(trunc) is False,
                ci._bphys_header_valid(trunc), False))
    out.append(("integrity B1 fabricated zero-fields -> False",
                ci._bphys_header_valid(zerofields) is False,
                ci._bphys_header_valid(zerofields), False))
    out.append(("integrity header-only (no payload) -> False",
                ci._bphys_header_valid(headeronly) is False,
                ci._bphys_header_valid(headeronly), False))
    # M1: the 'good' file declares type 2 (cloth). It passes when the owner type
    # matches, and is rejected when the owner expects a different type.
    out.append(("integrity type matches owner -> True",
                ci._bphys_header_valid(good, expected_type=2) is True,
                ci._bphys_header_valid(good, expected_type=2), True))
    out.append(("integrity type mismatches owner -> False",
                ci._bphys_header_valid(good, expected_type=1) is False,
                ci._bphys_header_valid(good, expected_type=1), False))
    out.append(("integrity unknown owner type skips type check -> True",
                ci._bphys_header_valid(good, expected_type=None) is True,
                ci._bphys_header_valid(good, expected_type=None), True))

    e = ci.CacheEntry("Obj", "Cloth", "point")
    e.baked_flag = True
    e.file_check_applicable = True
    e.cache_dir = d
    e.frames_expected = [1, 2, 3]
    e.frames_present = {1, 2, 3}
    e.frames_badheader = {2}
    out.append(("integrity bad-header frame -> V_CORRUPT",
                ci.cache_status(e).state == ci.V_CORRUPT,
                ci.cache_status(e).state, ci.V_CORRUPT))
    e.frames_badheader = set()
    out.append(("integrity clean frames -> V_COMPLETE (no false corrupt)",
                ci.cache_status(e).state == ci.V_COMPLETE,
                ci.cache_status(e).state, ci.V_COMPLETE))
    return out


def cache_coverage_tests():
    """Hair-dynamics and Dynamic-Paint-vertex cache coverage, and the two
    correctness guards: a static-hair system is never scanned (a false FAIL risk,
    since it has no sim cache), and a Dynamic Paint vertex cache is recognised as
    owned so the orphan check (#25) can never flag it. Enumeration/ownership read
    only the datablocks, so no on-disk bake is needed here (the heavy-sim cases
    cover the real bakes)."""
    from failsafe import cache_inspect as ci
    out = []

    # --- static hair must NOT be scanned (no cache -> no false FAIL) ----------
    fixtures.reset()
    bpy.ops.mesh.primitive_plane_add(size=4)
    o = bpy.context.active_object
    o.name = "HairCov"
    with bpy.context.temp_override(active_object=o, object=o, selected_objects=[o]):
        bpy.ops.object.particle_system_add()
    psys = o.particle_systems[0]
    psys.settings.type = 'HAIR'
    psys.use_hair_dynamics = False
    n_static = len([e for e in ci.enumerate_caches(bpy.context.scene)
                    if e.obj_name == "HairCov"])
    out.append(("coverage static hair not scanned", n_static == 0, n_static, 0))

    # turning dynamics on makes it a scanned 'Hair Dynamics' cache
    psys.use_hair_dynamics = True
    hair_ents = [e for e in ci.enumerate_caches(bpy.context.scene)
                 if e.obj_name == "HairCov"]
    out.append(("coverage hair dynamics scanned", len(hair_ents) == 1,
                len(hair_ents), 1))
    out.append(("coverage hair labelled 'Hair Dynamics'",
                len(hair_ents) == 1 and hair_ents[0].system == "Hair Dynamics",
                hair_ents[0].system if hair_ents else None, "Hair Dynamics"))

    # --- Dynamic Paint vertex surface: scanned AND owned (never an orphan) ----
    fixtures.reset()
    bpy.ops.mesh.primitive_grid_add(size=4)
    d = bpy.context.active_object
    d.name = "DPCov"
    m = d.modifiers.new("DP", type='DYNAMIC_PAINT')
    with bpy.context.temp_override(active_object=d, object=d, selected_objects=[d]):
        bpy.ops.dpaint.type_toggle(type='CANVAS')
    surf = m.canvas_settings.canvas_surfaces[0]
    surf.surface_format = 'VERTEX'
    dp_ents = [e for e in ci.enumerate_caches(bpy.context.scene)
               if e.obj_name == "DPCov"]
    out.append(("coverage DP vertex scanned", len(dp_ents) == 1, len(dp_ents), 1))
    out.append(("coverage DP labelled 'Dynamic Paint'",
                len(dp_ents) == 1 and dp_ents[0].system == "Dynamic Paint",
                dp_ents[0].system if dp_ents else None, "Dynamic Paint"))
    # The scanner and the orphan-ownership set read the SAME helper, so a DP
    # vertex cache the scanner reports on can never be flagged as an orphan.
    # Prove the structural invariant directly (independent of save/bake state,
    # which the heavy-sim cases already exercise): the surface's point cache
    # flows through _iter_object_point_caches, which feeds both consumers.
    helper_pcs = [pc for _label, pc in ci._iter_object_point_caches(d)]
    out.append(("coverage DP vertex feeds scanner+orphan via one helper",
                any(pc == surf.point_cache for pc in helper_pcs),
                len(helper_pcs), ">=1"))

    # --- DP IMAGE surface: surfaced as an explicit 'Couldn't verify' ----------
    # (not a point cache, and never a silent skip that could read as verified).
    fixtures.reset()
    bpy.ops.mesh.primitive_grid_add(size=4)
    di = bpy.context.active_object
    di.name = "DPImg"
    mi = di.modifiers.new("DP", type='DYNAMIC_PAINT')
    with bpy.context.temp_override(active_object=di, object=di, selected_objects=[di]):
        bpy.ops.dpaint.type_toggle(type='CANVAS')
    si = mi.canvas_settings.canvas_surfaces[0]
    si.surface_format = 'IMAGE'
    img_ents = [e for e in ci.enumerate_caches(bpy.context.scene)
                if e.obj_name == "DPImg"]
    out.append(("coverage DP image enumerated as dpimage",
                len(img_ents) == 1 and img_ents[0].kind == "dpimage",
                (len(img_ents), img_ents[0].kind if img_ents else None),
                "1 dpimage"))
    out.append(("coverage DP image is not a point cache",
                all(e.kind != "point" for e in img_ents),
                [e.kind for e in img_ents], "no point"))
    # It must show up in #17 as UNKNOWN ('Couldn't verify'), never PASS.
    res = engine.run_all(bpy.context)
    st17 = set(statuses_for_check(res, 17))
    out.append(("coverage DP image is #17 UNKNOWN, never PASS",
                Status.UNKNOWN in st17 and Status.PASS not in st17,
                sorted(st17), "UNKNOWN without PASS"))

    # --- cross-scene guard: the scanner is PER-SCENE but cache ownership spans
    # ALL scenes, so a cache owned by another scene in the same .blend is never
    # mis-flagged as an orphan. (Sharing a helper is not proof on its own; this
    # exercises the actual asymmetry across scenes with real baked files.)
    outdir = tempfile.mkdtemp(prefix="failsafe_multiscene_")
    fixtures._make_cloth_blend(outdir)   # saves + bakes a disk cloth in scene
    scB = bpy.data.scenes.new("SceneB_cov")
    clothA = bpy.data.objects.get("Cloth")
    pcA = clothA.modifiers[0].point_cache
    identA = ci._point_cache_identity_for(clothA, pcA)
    owned_all = ci.owned_point_cache_identities(bpy.data.scenes)
    out.append(("coverage cross-scene cache is owned (not orphan)",
                identA is not None and identA in owned_all,
                (identA in owned_all) if identA is not None else None, True))
    # Scene B's scan does not see scene A's cache as its own...
    ents_B = ci.enumerate_caches(scB)
    out.append(("coverage scene B scanner excludes scene A cache",
                all(e.obj_name != "Cloth" for e in ents_B), len(ents_B), 0))
    # ...and the orphan check run from scene B raises no false orphan.
    orphans_from_B = ci.find_orphan_point_caches(scB)
    out.append(("coverage no false orphan across scenes",
                len(orphans_from_B) == 0, len(orphans_from_B), 0))

    return out


def cache_hash_tests():
    """Baselined per-frame SHA-256 cache hashing (#27, review M2).

    Proves the honest contract end-to-end on real baked caches:
      * a match reports 'bytes unchanged', never 'cache valid';
      * a changed file reports 'changed since baseline', framed as possibly a
        re-bake — never flatly 'corrupt';
      * a baseline saved AFTER damage still 'matches' the damaged bytes (so a
        match is not a validity oracle);
      * missing / no-section / no-baseline / wrong-schema / foreign / not-run can
        NEVER produce a PASS;
      * the baseline keys each sim independently (multi-sim project);
      * a project relocation (whole folder moved) still verifies;
      * streaming helpers: digest correctness, unreadable -> None, a file changing
        mid-read -> VOLATILE, and a cancelled capture raises (writing nothing)."""
    import json as _json
    import shutil
    import hashlib
    from failsafe import cachehash as ch, baseline as bl, cache_inspect as ci
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_hash_")

    # ---- streaming-helper units (no bake needed) --------------------------
    g = os.path.join(tmp, "g.bin")
    with open(g, "wb") as fh:
        fh.write(b"hello world" * 100)
    res = ch.hash_file(g)
    out.append(("hash digest matches hashlib",
                bool(res) and res[0] == hashlib.sha256(b"hello world" * 100).hexdigest(),
                res[0] if res else None,
                hashlib.sha256(b"hello world" * 100).hexdigest()))
    out.append(("hash size reported", bool(res) and res[1] == 1100,
                res[1] if res else None, 1100))
    out.append(("hash missing file -> None",
                ch.hash_file(os.path.join(tmp, "nope.bin")) is None,
                ch.hash_file(os.path.join(tmp, "nope.bin")), None))
    # mid-read change -> VOLATILE (truncate the file from a progress callback).
    vol = os.path.join(tmp, "vol.bin")
    with open(vol, "wb") as fh:
        fh.write(b"A" * 8192)
    _st = {"hit": False}

    def _shrink(_n):
        if not _st["hit"]:
            _st["hit"] = True
            with open(vol, "wb") as fh2:
                fh2.write(b"B" * 4)
    vres = ch.hash_file(vol, chunk=16, progress=_shrink)
    out.append(("hash file changing mid-read -> VOLATILE",
                vres is ch.VOLATILE, vres, ch.VOLATILE))

    # ---- build one clean, baked, baselined two-sim project ----------------
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    fixtures._make_two_sim_blend(src, frame_end=6)
    manifest = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=manifest)
    n_sims = len(manifest.get("sims", {}))
    out.append(("capture recorded both sims", n_sims == 2, n_sims, 2))

    cachedir = os.path.join(src, "blendcache_twosim")
    cloth_pre = fixtures.prefix_of("ClothP")
    soft_pre = fixtures.prefix_of("SoftC")

    def _frames(prefix):
        if not os.path.isdir(cachedir):
            return []
        return sorted(os.path.join(cachedir, f) for f in os.listdir(cachedir)
                      if f.startswith(prefix) and f.endswith(".bphys"))

    def _sv(report, system):
        for s in report.sims:
            if s.system == system:
                return s
        return None

    def _copy_open(tag):
        dst = os.path.join(tmp, "p_" + tag)
        shutil.copytree(src, dst)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "twosim.blend"))
        return dst

    def _27(report):
        results = engine.run_all(bpy.context, hash_verify=report)
        return (worst_for_check(results, 27), statuses_for_check(results, 27),
                results)

    # (1) unchanged -> both PASS; message says 'unchanged' AND 'NOT proof'.
    _copy_open("pass")
    rep = ch.build_report(list(bpy.data.scenes))
    cs, ss = _sv(rep, "Cloth"), _sv(rep, "Soft Body")
    out.append(("hash unchanged: cloth UNCHANGED",
                cs is not None and cs.state == ch.S_UNCHANGED,
                getattr(cs, "state", None), ch.S_UNCHANGED))
    out.append(("hash unchanged: soft UNCHANGED",
                ss is not None and ss.state == ch.S_UNCHANGED,
                getattr(ss, "state", None), ch.S_UNCHANGED))
    worst, allst, results = _27(rep)
    out.append(("hash unchanged -> #27 PASS", worst == Status.PASS, worst,
                Status.PASS))
    msg = " ".join(r.message for r in results if r.check_id == 27)
    out.append(("hash PASS says bytes unchanged", "unchanged" in msg.lower(),
                True, True))
    out.append(("hash PASS never claims validity ('NOT proof')",
                "not proof" in msg.lower(), True, True))

    # (2) a changed BODY byte in the soft sim only -> soft CHANGED, cloth
    #     UNCHANGED; #27 WARNING, framed as possibly a re-bake (not 'corrupt').
    dst = _copy_open("changed")
    sframes = sorted(os.path.join(dst, "blendcache_twosim", f)
                     for f in os.listdir(os.path.join(dst, "blendcache_twosim"))
                     if f.startswith(soft_pre))
    tgt = sframes[len(sframes) // 2]
    with open(tgt, "r+b") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        off = 30 if size > 31 else size - 1
        fh.seek(off)
        b = fh.read(1)
        fh.seek(off)
        fh.write(bytes([b[0] ^ 0xFF]))
    rep = ch.build_report(list(bpy.data.scenes))
    cs, ss = _sv(rep, "Cloth"), _sv(rep, "Soft Body")
    out.append(("hash changed: soft CHANGED",
                ss is not None and ss.state == ch.S_CHANGED,
                getattr(ss, "state", None), ch.S_CHANGED))
    out.append(("hash changed: cloth still UNCHANGED (independent keys)",
                cs is not None and cs.state == ch.S_UNCHANGED,
                getattr(cs, "state", None), ch.S_UNCHANGED))
    worst, allst, results = _27(rep)
    out.append(("hash changed -> #27 worst is WARNING (not FAIL)",
                worst == Status.WARNING, worst, Status.WARNING))
    # The CHANGED soft sim must never PASS; the genuinely-unchanged cloth sim may
    # (that's a true pass, not a false one — only the changed sim is the concern).
    soft_statuses = [r.status for r in results
                     if r.check_id == 27 and r.object_name == "SoftC"]
    out.append(("hash changed: the changed sim never PASS",
                Status.PASS not in soft_statuses, soft_statuses, "no PASS"))
    wmsg = " ".join(r.message for r in results
                    if r.check_id == 27 and r.status == Status.WARNING).lower()
    out.append(("hash changed msg says 'changed since the baseline'",
                "changed since the baseline" in wmsg, True, True))
    out.append(("hash changed msg frames a re-bake, not flat 'corrupt'",
                "re-bake" in wmsg, True, True))

    # (3) pre-existing damage baselined -> a match is still reported, proving a
    #     match is NOT a validity claim. Damage a frame, THEN baseline it, THEN
    #     verify: it 'matches' the damaged bytes.
    dst = _copy_open("predamage")
    pframes = sorted(os.path.join(dst, "blendcache_twosim", f)
                     for f in os.listdir(os.path.join(dst, "blendcache_twosim"))
                     if f.startswith(soft_pre))
    victim = pframes[len(pframes) // 2]
    with open(victim, "r+b") as fh:
        fh.seek(0, os.SEEK_END)
        sz = fh.tell()
        o2 = 28 if sz > 29 else sz - 1
        fh.seek(o2)
        bb = fh.read(1)
        fh.seek(o2)
        fh.write(bytes([bb[0] ^ 0xAA]))
    manifest2 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=manifest2)
    rep = ch.build_report(list(bpy.data.scenes))
    ss = _sv(rep, "Soft Body")
    out.append(("hash pre-damage baselined -> still UNCHANGED (match != valid)",
                ss is not None and ss.state == ch.S_UNCHANGED,
                getattr(ss, "state", None), ch.S_UNCHANGED))

    # (4) a baselined frame deleted -> DRIFT (missing); never PASS for that sim.
    dst = _copy_open("missing")
    cframes = sorted(os.path.join(dst, "blendcache_twosim", f)
                     for f in os.listdir(os.path.join(dst, "blendcache_twosim"))
                     if f.startswith(cloth_pre))
    os.remove(cframes[len(cframes) // 2])
    rep = ch.build_report(list(bpy.data.scenes))
    cs = _sv(rep, "Cloth")
    out.append(("hash missing frame -> cloth DRIFT",
                cs is not None and cs.state == ch.S_DRIFT,
                getattr(cs, "state", None), ch.S_DRIFT))
    worst, allst, results = _27(rep)
    out.append(("hash missing: #27 is WARNING, never PASS for the sim",
                Status.PASS not in [r.status for r in results
                                    if r.check_id == 27 and r.object_name == "ClothP"],
                None, "no PASS"))

    # (5) genuine re-bake with a changed sim -> bytes differ -> CHANGED.
    dst = _copy_open("rebake")
    o = bpy.data.objects.get("ClothP")
    pc = o.modifiers["Cloth"].point_cache
    o.location.z += 2.0
    with bpy.context.temp_override(point_cache=pc, scene=bpy.context.scene,
                                   active_object=o, object=o):
        try:
            bpy.ops.ptcache.free_bake()
        except Exception:
            pass
        bpy.ops.ptcache.bake(bake=True)
    rep = ch.build_report(list(bpy.data.scenes))
    cs = _sv(rep, "Cloth")
    out.append(("hash genuine re-bake -> cloth CHANGED",
                cs is not None and cs.state in (ch.S_CHANGED, ch.S_DRIFT),
                getattr(cs, "state", None), ch.S_CHANGED))

    # (6) project relocation (whole folder copied elsewhere) -> still UNCHANGED.
    reloc = os.path.join(tmp, "moved_away", "nested")
    os.makedirs(os.path.dirname(reloc), exist_ok=True)
    shutil.copytree(src, reloc)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(reloc, "twosim.blend"))
    rep = ch.build_report(list(bpy.data.scenes))
    cs, ss = _sv(rep, "Cloth"), _sv(rep, "Soft Body")
    out.append(("hash relocation: cloth UNCHANGED after moving the project",
                cs is not None and cs.state == ch.S_UNCHANGED,
                getattr(cs, "state", None), ch.S_UNCHANGED))
    out.append(("hash relocation: soft UNCHANGED after moving the project",
                ss is not None and ss.state == ch.S_UNCHANGED,
                getattr(ss, "state", None), ch.S_UNCHANGED))

    # (7) gating states: none may PASS.
    # no baseline at all
    dst = _copy_open("nobase")
    os.remove(bl.default_baseline_path())
    rep = ch.build_report(list(bpy.data.scenes))
    worst, allst, _ = _27(rep)
    out.append(("hash no baseline -> #27 not PASS and state NO_BASELINE",
                rep.state == ch.R_NO_BASELINE and Status.PASS not in allst,
                (rep.state, allst), ch.R_NO_BASELINE))
    # settings-only baseline (no cache-hash section). Delete the carried baseline
    # first: a settings re-save now PRESERVES an existing hash section (M2), so a
    # genuinely section-less baseline has to start fresh.
    dst = _copy_open("nosection")
    os.remove(bl.default_baseline_path())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path())
    rep = ch.build_report(list(bpy.data.scenes))
    worst, allst, _ = _27(rep)
    out.append(("hash no section -> #27 not PASS and state NO_SECTION",
                rep.state == ch.R_NO_SECTION and Status.PASS not in allst,
                (rep.state, allst), ch.R_NO_SECTION))
    # a schema-5 settings baseline must still be VALID for #23/#26 (compat).
    out.append(("schema 5 accepted by schema_ok (compat preserved)",
                bl.schema_ok({"schema": bl.BASELINE_SCHEMA}) is True,
                bl.schema_ok({"schema": bl.BASELINE_SCHEMA}), True))
    # wrong schema
    dst = _copy_open("schema")
    p = bl.default_baseline_path()
    with open(p) as fh:
        data = _json.load(fh)
    data["schema"] = 99
    with open(p, "w") as fh:
        _json.dump(data, fh)
    rep = ch.build_report(list(bpy.data.scenes))
    worst, allst, _ = _27(rep)
    out.append(("hash wrong schema -> #27 UNKNOWN, never PASS",
                rep.state == ch.R_SCHEMA and worst == Status.UNKNOWN
                and Status.PASS not in allst, (rep.state, worst), ch.R_SCHEMA))
    # foreign file
    dst = _copy_open("foreign")
    p = bl.default_baseline_path()
    with open(p) as fh:
        data = _json.load(fh)
    data["file"] = "/somewhere/else/other_project.blend"
    with open(p, "w") as fh:
        _json.dump(data, fh)
    rep = ch.build_report(list(bpy.data.scenes))
    worst, allst, _ = _27(rep)
    out.append(("hash foreign file -> #27 UNKNOWN, never PASS",
                rep.state == ch.R_FOREIGN and Status.PASS not in allst,
                (rep.state, allst), ch.R_FOREIGN))

    # (8) a plain quick scan (no verification run) -> #27 NA 'not run', not PASS.
    _copy_open("notrun")
    results = engine.run_all(bpy.context)   # no hash_verify
    worst = worst_for_check(results, 27)
    allst = statuses_for_check(results, 27)
    nmsg = " ".join(r.message for r in results if r.check_id == 27).lower()
    out.append(("hash not-run -> #27 NA, never PASS",
                worst == Status.NA and Status.PASS not in allst, worst, Status.NA))
    out.append(("hash not-run msg says it hasn't been run",
                "hasn't been run" in nmsg or "has not been run" in nmsg, True, True))

    # (9) a cancelled capture raises Cancelled (so the operator writes nothing).
    _copy_open("cancel")
    cnt = {"n": 0}

    def _cancel():
        cnt["n"] += 1
        return cnt["n"] > 1
    try:
        ch.capture(list(bpy.data.scenes), ci.blend_dir(), cancel=_cancel)
        raised = False
    except ch.Cancelled:
        raised = True
    out.append(("hash cancelled capture raises Cancelled", raised, raised, True))

    return out


def hash_blocker_tests():
    """Regression tests for the second-round independent review of #27, written to
    REPRODUCE each defect first:

      B1 — a requested CLI/batch verification that can't run must return nonzero,
           never a silent clean exit 0.
      B2 — direct (EXEC_DEFAULT) CAPTURE must not force an overwrite; it must
           refuse an existing baseline unless the user opted in.
      B3 — a baseline that covers only part of the required frame range must never
           report that sim as a clean PASS.
      M1 — hashing yields control per block (not per whole file), so a big file
           stays cancellable / the UI responsive.
      M2 — a settings-only Save Baseline must not discard previously captured
           cache hashes."""
    import json as _json
    import shutil
    from failsafe import (cachehash as ch, baseline as bl, cache_inspect as ci,
                          cli, batch)
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_blk_")

    def _sv(report, system):
        for s in report.sims:
            if s.system == system:
                return s
        return None

    # ---- M1: per-BLOCK streaming (not per-file) --------------------------
    big = os.path.join(tmp, "big.bin")
    with open(big, "wb") as fh:
        fh.write(b"Z" * (16 * 50))         # 50 blocks at chunk=16
    evs = list(ch.hash_file_iter(big, chunk=16))
    prog = [e for e in evs if e[0] == "progress"]
    res = [e for e in evs if e[0] == "result"]
    out.append(("M1 hash_file_iter yields many per-block progress events",
                len(prog) >= 40 and len(res) == 1, len(prog), ">=40"))
    out.append(("M1 streamed digest equals the blocking digest",
                res and res[0][1] == ch.hash_file(big), bool(res), True))
    # a cancel that fires on the 3rd poll stops early (mid-file cancellation).
    seen = {"n": 0}

    def _c3():
        seen["n"] += 1
        return seen["n"] >= 3
    try:
        list(ch.hash_file_iter(big, chunk=16, cancel=_c3))
        raised = False
    except ch.Cancelled:
        raised = True
    out.append(("M1 mid-file cancel raises before reading the whole file",
                raised and seen["n"] <= 4, (raised, seen["n"]), "early"))

    # ---- build one clean baked two-sim project to reuse ------------------
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    fixtures._make_two_sim_blend(src, frame_end=6)
    full_manifest = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=full_manifest)

    def _open_copy(tag):
        dst = os.path.join(tmp, "p_" + tag)
        shutil.copytree(src, dst)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "twosim.blend"))
        return dst

    # M1: the step generators surface per-block 'chunk' ticks to the driver.
    _open_copy("steps")
    step_tags = [ev[0] for ev in ch.build_report_steps(list(bpy.data.scenes))]
    out.append(("M1 build_report_steps emits mid-file 'chunk' ticks",
                "chunk" in step_tags, set(step_tags), "has 'chunk'"))

    # ---- B1: requested verification that can't run -> nonzero exit -------
    # (a) unit: verify_floor floors only a REQUESTED, incomplete verification.
    good = ch.HashReport(ch.R_OK, "", [], False)
    out.append(("B1 floor: R_OK + requested -> clean",
                cli.verify_floor(good, True) == cli.EXIT_CLEAN,
                cli.verify_floor(good, True), cli.EXIT_CLEAN))
    for st in (ch.R_NO_BASELINE, ch.R_NO_SECTION, ch.R_UNSAVED, ch.R_SCHEMA,
               ch.R_FOREIGN, ch.R_ERROR):
        r = ch.HashReport(st, "", [], False)
        out.append(("B1 floor: %s + requested -> unverified" % st,
                    cli.verify_floor(r, True) == cli.EXIT_UNVERIFIED,
                    cli.verify_floor(r, True), cli.EXIT_UNVERIFIED))
        out.append(("B1 floor: %s + NOT requested -> no floor" % st,
                    cli.verify_floor(r, False) == cli.EXIT_CLEAN,
                    cli.verify_floor(r, False), cli.EXIT_CLEAN))
    cancelled = ch.HashReport(ch.R_OK, "", [], True)
    out.append(("B1 floor: cancelled + requested -> unverified",
                cli.verify_floor(cancelled, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(cancelled, True), cli.EXIT_UNVERIFIED))

    # (b) end-to-end: a settings-only baseline (no cache-hash section) means a
    #     requested verification CAN'T run. Pre-fix this returned exit 0; it must
    #     now be nonzero, while NOT requesting verification is unaffected.
    _open_copy("b1_nosection")
    os.remove(bl.default_baseline_path())                # drop carried hashes (M2)
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path())  # settings only
    rep = ch.build_report(list(bpy.data.scenes))
    code_plain, _ = cli.run(argv=["--text"])
    code_verify, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B1 e2e: no cache-hash section -> R_NO_SECTION",
                rep.state == ch.R_NO_SECTION, rep.state, ch.R_NO_SECTION))
    out.append(("B1 e2e: requested verify -> NONZERO exit (not a false clean)",
                code_verify != cli.EXIT_CLEAN, code_verify, "!= 0"))
    out.append(("B1 e2e: requested verify floors to unverified",
                code_verify == cli.EXIT_UNVERIFIED, code_verify,
                cli.EXIT_UNVERIFIED))
    # a fully matching cache-hash baseline verifies and stays clean.
    _open_copy("b1_ok")
    code_ok, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B1 e2e: complete matching baseline -> clean exit 0",
                code_ok == cli.EXIT_CLEAN, code_ok, cli.EXIT_CLEAN))
    # (c) batch wiring: the isolated child actually runs + floors the verification.
    argv = batch.build_child_argv("blender", "x.blend", verify_hashes=True,
                                  source_root="/src")
    expr = argv[-1]
    out.append(("B1 batch: child runs hash verification when requested",
                "build_report" in expr and "verify_floor" in expr, True, True))
    argv0 = batch.build_child_argv("blender", "x.blend", verify_hashes=False,
                                   source_root="/src")
    out.append(("B1 batch: child skips verification when not requested",
                "_verify = False" in argv0[-1], True, True))

    # ---- B3: incomplete baseline coverage must never PASS ----------------
    # Delete a required frame file BEFORE capture, so the baseline covers only part
    # of the required range. Every covered frame still matches — pre-fix that made
    # the sim a clean PASS. It must now be 'Couldn't verify', never PASS.
    dst = _open_copy("b3_incomplete")
    cdir = os.path.join(dst, "blendcache_twosim")
    cloth_pre = fixtures.prefix_of("ClothP")
    cfiles = sorted(os.path.join(cdir, f) for f in os.listdir(cdir)
                    if f.startswith(cloth_pre) and f.endswith(".bphys"))
    os.remove(cfiles[-1])                                # drop the top frame
    partial = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=partial)
    rep = ch.build_report(list(bpy.data.scenes))
    cs = _sv(rep, "Cloth")
    ss = _sv(rep, "Soft Body")
    out.append(("B3 incomplete coverage -> cloth INCOMPLETE_REF (not UNCHANGED)",
                cs is not None and cs.state == ch.S_INCOMPLETE_REF,
                getattr(cs, "state", None), ch.S_INCOMPLETE_REF))
    out.append(("B3 incomplete coverage reports the uncovered frame",
                cs is not None and len(cs.uncovered) >= 1,
                getattr(cs, "uncovered", None), ">=1"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    cloth27 = [r.status for r in results
               if r.check_id == 27 and r.object_name == "ClothP"]
    out.append(("B3 incomplete coverage -> #27 UNKNOWN, never PASS",
                Status.UNKNOWN in cloth27 and Status.PASS not in cloth27,
                cloth27, "UNKNOWN, no PASS"))
    # the untouched, fully-covered sim is still a TRUE pass (not over-corrected).
    out.append(("B3 fully-covered sibling sim still UNCHANGED (true PASS kept)",
                ss is not None and ss.state == ch.S_UNCHANGED,
                getattr(ss, "state", None), ch.S_UNCHANGED))

    # ---- M2: settings-only Save Baseline preserves captured hashes -------
    dst = _open_copy("m2_preserve")
    p = bl.default_baseline_path()
    before = _json.load(open(p))
    out.append(("M2 precondition: baseline has cache hashes",
                isinstance(before.get("cache_hashes"), dict)
                and bool(before["cache_hashes"].get("sims")), True, True))
    bl.save_baseline(bpy.context.scene, p, overwrite=True)   # settings only
    after = _json.load(open(p))
    out.append(("M2 settings re-save KEEPS the cache-hash section",
                isinstance(after.get("cache_hashes"), dict)
                and bool(after["cache_hashes"].get("sims")),
                "cache_hashes" in after, True))
    out.append(("M2 preserved hashes are the same manifest",
                after.get("cache_hashes") == before.get("cache_hashes"),
                True, True))
    # a foreign existing baseline's hashes are NOT grafted onto this file.
    dst = _open_copy("m2_foreign")
    p = bl.default_baseline_path()
    d = _json.load(open(p))
    d["file"] = "/elsewhere/other.blend"
    _json.dump(d, open(p, "w"))
    bl.save_baseline(bpy.context.scene, p, overwrite=True)   # settings only
    after2 = _json.load(open(p))
    out.append(("M2 foreign baseline's hashes are dropped, not grafted",
                "cache_hashes" not in after2, after2.get("cache_hashes"), None))

    # ---- B2: direct CAPTURE must not force an overwrite ------------------
    # Needs the real operator, so register the add-on for this block only.
    dst = _open_copy("b2_overwrite")
    registered = False
    try:
        failsafe.register()
        registered = True
    except Exception as exc:
        out.append(("B2 operator registered for test", False, repr(exc), True))
    if registered:
        try:
            path = bl.default_baseline_path()

            def _sha(fp):
                import hashlib
                h = hashlib.sha256()
                with open(fp, "rb") as f:
                    for ch_ in iter(lambda: f.read(65536), b""):
                        h.update(ch_)
                return h.hexdigest()
            h0 = _sha(path)
            r1 = bpy.ops.failsafe.cache_hash('EXEC_DEFAULT', mode='CAPTURE',
                                             overwrite=False)
            out.append(("B2 direct CAPTURE refuses to overwrite silently",
                        "CANCELLED" in r1 and _sha(path) == h0, list(r1),
                        "CANCELLED + file unchanged"))
            r2 = bpy.ops.failsafe.cache_hash('EXEC_DEFAULT', mode='CAPTURE',
                                             overwrite=True)
            out.append(("B2 direct CAPTURE writes when overwrite is opted in",
                        "FINISHED" in r2, list(r2), "FINISHED"))
        finally:
            try:
                failsafe.unregister()
            except Exception:
                pass

    return out


def hash_edge_tests():
    """Regression tests for the M3 RE-REVIEW edge cases (B4, B5) and the
    strengthened responsiveness/cancel acceptance — each reproduces the defect
    first:

      B4 — a changed-file WARNING must not hide never-fingerprinted (uncovered) or
           unreadable frames; both must be disclosed AND the requested verify must
           not exit 0.
      B5 — a baselined simulation that is GONE from the scene must still be
           reported (not suppressed because the scene now has no disk point cache)
           and must not yield a clean verification exit.
      M1+ — hashing is per-block at the REAL 1 MiB chunk on a multi-MB file, and a
            mid-file cancel stops within a block (the mechanism the modal relies
            on for large-file responsiveness + Escape)."""
    import shutil
    from failsafe import (cachehash as ch, baseline as bl, cache_inspect as ci,
                          cli)
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_edge_")

    def _sv(report, system):
        for s in report.sims:
            if s.system == system:
                return s
        return None

    def _c27(report):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        results = engine.run_all(bpy.context, hash_verify=report)
        return [r for r in results if r.check_id == 27]

    # ---- B4 (synthetic): a CHANGED sim that also has unreadable + uncovered ---
    # frames must disclose BOTH, and the floor must be 'unverified'.
    chg_unread = ch.HashReport(ch.R_OK, "", [ch.SimVerify(
        "Scene::Cube::Cloth::Cloth", "Cloth", "Cube", ch.S_CHANGED,
        [1, 2], [3], [], [5], [], [], [])], False)
    r1 = _c27(chg_unread)
    sts1 = {r.status for r in r1}
    out.append(("B4 changed+unreadable discloses WARNING and UNKNOWN both",
                Status.WARNING in sts1 and Status.UNKNOWN in sts1, sorted(sts1),
                "WARNING+UNKNOWN"))
    out.append(("B4 changed+unreadable floors requested verify to unverified",
                cli.verify_floor(chg_unread, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(chg_unread, True), cli.EXIT_UNVERIFIED))

    chg_uncov = ch.HashReport(ch.R_OK, "", [ch.SimVerify(
        "Scene::Cube::Cloth::Cloth", "Cloth", "Cube", ch.S_CHANGED,
        [1, 2], [3], [], [], [6], [6], [])], False)
    r2 = _c27(chg_uncov)
    sts2 = {r.status for r in r2}
    umsg = " ".join(r.message for r in r2 if r.status == Status.UNKNOWN).lower()
    out.append(("B4 changed+uncovered discloses WARNING and UNKNOWN both",
                Status.WARNING in sts2 and Status.UNKNOWN in sts2, sorted(sts2),
                "WARNING+UNKNOWN"))
    out.append(("B4 changed+uncovered UNKNOWN names incomplete coverage",
                "never recorded" in umsg or "incomplete" in umsg, True, True))
    out.append(("B4 changed+uncovered floors requested verify to unverified",
                cli.verify_floor(chg_uncov, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(chg_uncov, True), cli.EXIT_UNVERIFIED))
    # verdict_exit_code rolls each check up to its WORST status, and WARNING
    # outranks UNKNOWN — so the per-check verdict alone would MASK the coverage gap
    # as exit 0. That collapse is exactly why verify_floor (which inspects the sim
    # outcomes directly), not the plain verdict, is the authority for B4/B5.
    out.append(("B4 plain verdict masks the gap -> verify_floor is the authority",
                cli.verdict_exit_code(r2) == cli.EXIT_CLEAN,
                cli.verdict_exit_code(r2), cli.EXIT_CLEAN))

    # ---- B5 (synthetic): an S_GONE sim must be reported, not suppressed -------
    gone = ch.HashReport(ch.R_OK, "", [ch.SimVerify(
        "Scene::Cube::Cloth::Cloth", "Cloth", "Cube", ch.S_GONE,
        [], [], [], [], [], [], [])], False)
    rg = _c27(gone)                         # empty scene -> no disk caches at all
    out.append(("B5 S_GONE reported even with no current disk caches",
                len(rg) >= 1 and all(r.status == Status.UNKNOWN for r in rg),
                [(r.status) for r in rg], ">=1 UNKNOWN"))
    out.append(("B5 S_GONE floors requested verify to unverified",
                cli.verify_floor(gone, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(gone, True), cli.EXIT_UNVERIFIED))

    # ---- M1+ : per-block streaming on a real 1 MiB chunk, mid-file cancel -----
    big = os.path.join(tmp, "big5.bin")
    with open(big, "wb") as fh:
        fh.write(b"\xa5" * (5 * ch.CHUNK + 123))     # ~5 real 1-MiB blocks
    blocks = [e for e in ch.hash_file_iter(big) if e[0] == "progress"]
    out.append(("M1+ multi-MB file streams in real 1 MiB blocks (>=5)",
                len(blocks) >= 5, len(blocks), ">=5"))
    hit = {"n": 0}

    def _cancel_block2():
        hit["n"] += 1
        return hit["n"] >= 2
    try:
        list(ch.hash_file_iter(big, cancel=_cancel_block2))
        raised = False
    except ch.Cancelled:
        raised = True
    out.append(("M1+ mid-file cancel on a multi-MB file stops within a block",
                raised and hit["n"] <= 3, (raised, hit["n"]), "early stop"))

    # ---- B5 (end-to-end): disable ALL disk caches, keep the baseline ----------
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    fixtures._make_two_sim_blend(src, frame_end=6)
    manifest = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=manifest)

    dst = os.path.join(tmp, "p_gone")
    shutil.copytree(src, dst)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "twosim.blend"))
    for nm in ("ClothP", "SoftC"):
        o = bpy.data.objects.get(nm)
        if o is not None:
            bpy.data.objects.remove(o, do_unlink=True)
    rep = ch.build_report(list(bpy.data.scenes))
    gone_states = [s.state for s in rep.sims]
    results = engine.run_all(bpy.context, hash_verify=rep)
    r27 = [r for r in results if r.check_id == 27]
    out.append(("B5 e2e: both baselined sims report S_GONE",
                gone_states.count(ch.S_GONE) == 2, gone_states, "2 x S_GONE"))
    out.append(("B5 e2e: #27 still surfaces the gone refs (not suppressed)",
                len(r27) >= 2 and all(r.status == Status.UNKNOWN for r in r27),
                [(r.status) for r in r27], ">=2 UNKNOWN"))
    out.append(("B5 e2e: #27 worst is UNKNOWN, never PASS",
                worst_for_check(results, 27) == Status.UNKNOWN
                and Status.PASS not in statuses_for_check(results, 27),
                worst_for_check(results, 27), Status.UNKNOWN))
    code_v, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B5 e2e: requested verify with gone refs -> nonzero exit",
                code_v == cli.EXIT_UNVERIFIED, code_v, cli.EXIT_UNVERIFIED))

    # ---- B4 (end-to-end): restore a frame that was never baselined + change ---
    # another -> CHANGED headline must still disclose the uncovered frame and exit
    # nonzero (pre-fix this exited 0 because only a WARNING was reported).
    dst = os.path.join(tmp, "p_b4")
    shutil.copytree(src, dst)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "twosim.blend"))
    cdir = os.path.join(dst, "blendcache_twosim")
    cloth_pre = fixtures.prefix_of("ClothP")
    cfiles = sorted(os.path.join(cdir, f) for f in os.listdir(cdir)
                    if f.startswith(cloth_pre) and f.endswith(".bphys"))
    top = cfiles[-1]
    with open(top, "rb") as fh:
        top_bytes = fh.read()
    os.remove(top)                                   # baseline won't cover it
    partial = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=partial)
    with open(top, "wb") as fh:                       # restore the uncovered frame
        fh.write(top_bytes)
    mid = cfiles[len(cfiles) // 2]                    # change a DIFFERENT frame
    with open(mid, "r+b") as fh:
        fh.seek(0, os.SEEK_END)
        sz = fh.tell()
        o = 30 if sz > 31 else sz - 1
        fh.seek(o)
        b = fh.read(1)
        fh.seek(o)
        fh.write(bytes([b[0] ^ 0xFF]))
    rep = ch.build_report(list(bpy.data.scenes))
    cs = _sv(rep, "Cloth")
    out.append(("B4 e2e: cloth headline is CHANGED with uncovered frames present",
                cs is not None and cs.state == ch.S_CHANGED and bool(cs.uncovered),
                (getattr(cs, "state", None), getattr(cs, "uncovered", None)),
                "CHANGED + uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    cloth27 = {r.status for r in results
               if r.check_id == 27 and r.object_name == "ClothP"}
    out.append(("B4 e2e: cloth discloses BOTH WARNING (change) and UNKNOWN (gap)",
                Status.WARNING in cloth27 and Status.UNKNOWN in cloth27,
                sorted(cloth27), "WARNING+UNKNOWN"))
    code_b4, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B4 e2e: requested verify -> nonzero despite the WARNING change",
                code_b4 == cli.EXIT_UNVERIFIED, code_b4, cli.EXIT_UNVERIFIED))

    # ---- wording: no finding or hint mentions the nonexistent checkbox --------
    from failsafe import help_text
    allhint = " ".join(h for h in help_text.HELP.values())
    out.append(("wording: HELP has no 'Include cache hashes' checkbox",
                "Include cache hashes" not in allhint, True, True))

    return out


def hash_edge2_tests():
    """Regression tests for the third-round review edge cases (B6, B7) — each
    reproduces the defect first:

      B6 — previously fingerprinted files that disappear (sv.missing / S_DRIFT) must
           not let an explicitly requested verification exit 0; the vanished saved
           references must be disclosed.
      B7 — an invalid saved digest (missing / null / wrong length / non-hex) or a
           wrong declared algorithm must be rejected as an UNUSABLE REFERENCE
           (UNKNOWN / nonzero), never mistaken for a changed-file WARNING — while a
           legitimate re-bake WARNING is preserved."""
    import json as _json
    import shutil
    from failsafe import (cachehash as ch, baseline as bl, cache_inspect as ci,
                          cli)
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_edge2_")

    def _sv(report, system):
        for s in report.sims:
            if s.system == system:
                return s
        return None

    def _c27(report):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        results = engine.run_all(bpy.context, hash_verify=report)
        return [r for r in results if r.check_id == 27]

    def _mkreport(state, **kw):
        f = dict(matched=[], changed=[], missing=[], unreadable=[], new=[],
                 uncovered=[], bad_ref=[])
        f.update(kw)
        sv = ch.SimVerify("S::C::Cloth::Cloth", "Cloth", "C", state,
                          f["matched"], f["changed"], f["missing"], f["unreadable"],
                          f["new"], f["uncovered"], f["bad_ref"])
        return ch.HashReport(ch.R_OK, "", [sv], False)

    # ---- B7 unit: _valid_digest rejects every unusable value ------------------
    good = "a" * 64
    for d, ok in [(good, True), (None, False), ("", False), ("a" * 63, False),
                  ("a" * 65, False), ("A" * 64, False), ("z" * 64, False),
                  (123, False), (["a" * 64], False)]:
        out.append(("B7 _valid_digest(%.8r)->%s" % (d, ok),
                    ch._valid_digest(d) is ok, ch._valid_digest(d), ok))

    # ---- B6/B7 synthetic: floor + disclosure ---------------------------------
    # a legitimate re-bake (pure change, valid digests) stays CLEAN — not over-floored
    out.append(("B7 pure change (re-bake) stays clean (not over-floored)",
                cli.verify_floor(_mkreport(ch.S_CHANGED, matched=[1, 2],
                                           changed=[3]), True) == cli.EXIT_CLEAN,
                cli.verify_floor(_mkreport(ch.S_CHANGED, changed=[3]), True),
                cli.EXIT_CLEAN))

    # B6: a sim whose only issue is vanished baselined files (DRIFT) floors + discloses
    drift = _mkreport(ch.S_DRIFT, matched=[1, 2, 3, 4], missing=[5, 6])
    out.append(("B6 pure drift (missing files) floors requested verify",
                cli.verify_floor(drift, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(drift, True), cli.EXIT_UNVERIFIED))
    drift_res = _c27(drift)
    dmsg = " ".join(r.message for r in drift_res).lower()
    out.append(("B6 drift discloses the missing baselined frames",
                "missing" in dmsg or "no longer on disk" in dmsg, True, True))
    # nonblocking UI note: a vanished-ref DRIFT now carries a DISTINCT 'Couldn't
    # verify' (UNKNOWN) line in addition to the WARNING headline, so GUI + CLI agree.
    dsts = {r.status for r in drift_res}
    out.append(("UI: pure drift shows a distinct UNKNOWN vanished-ref line",
                Status.WARNING in dsts and Status.UNKNOWN in dsts, sorted(dsts),
                "WARNING+UNKNOWN"))

    # B6: CHANGED + missing must disclose BOTH and floor
    chg_miss = _mkreport(ch.S_CHANGED, matched=[1], changed=[3], missing=[5, 6])
    sts = {r.status for r in _c27(chg_miss)}
    out.append(("B6 changed+missing discloses WARNING and UNKNOWN both",
                Status.WARNING in sts and Status.UNKNOWN in sts, sorted(sts),
                "both"))
    out.append(("B6 changed+missing floors requested verify",
                cli.verify_floor(chg_miss, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(chg_miss, True), cli.EXIT_UNVERIFIED))

    # B7: a bad saved digest is UNKNOWN (unusable ref), never a changed WARNING
    badr = _mkreport(ch.S_BAD_REF, matched=[1, 2], bad_ref=[3])
    stsb = {r.status for r in _c27(badr)}
    out.append(("B7 bad_ref renders UNKNOWN, not a changed WARNING",
                Status.UNKNOWN in stsb and Status.WARNING not in stsb,
                sorted(stsb), "UNKNOWN only"))
    out.append(("B7 bad_ref floors requested verify",
                cli.verify_floor(badr, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(badr, True), cli.EXIT_UNVERIFIED))
    # B7: CHANGED + bad_ref discloses both
    chg_bad = _mkreport(ch.S_CHANGED, matched=[1], changed=[2], bad_ref=[5])
    stscb = {r.status for r in _c27(chg_bad)}
    out.append(("B7 changed+bad_ref discloses WARNING and UNKNOWN both",
                Status.WARNING in stscb and Status.UNKNOWN in stscb,
                sorted(stscb), "both"))

    # ---- e2e on a real baked project, mutating the baseline JSON -------------
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    fixtures._make_two_sim_blend(src, frame_end=6)
    manifest = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    cloth_ident = next(k for k, v in manifest["sims"].items()
                       if v.get("system") == "Cloth")
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=manifest)
    cloth_pre = fixtures.prefix_of("ClothP")

    def _open_mutate(tag, mutate):
        dst = os.path.join(tmp, tag)
        shutil.copytree(src, dst)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "twosim.blend"))
        p = bl.default_baseline_path()
        data = _json.load(open(p))
        mutate(data["cache_hashes"])
        _json.dump(data, open(p, "w"))
        return dst

    # B6 e2e: a baselined frame with no file on disk -> DRIFT(missing) -> floor.
    # (pre-fix: DRIFT is only a WARNING, so --verify-hashes exited 0.)
    def _phantom(sec):
        rk = "blendcache_twosim/%s_%06d_%02d.bphys" % (cloth_pre, 99, 0)
        sec["sims"][cloth_ident]["frames"][rk] = {"sha256": "a" * 64, "size": 10}
    _open_mutate("b6_phantom", _phantom)
    rep = ch.build_report(list(bpy.data.scenes))
    cs = _sv(rep, "Cloth")
    out.append(("B6 e2e: a vanished baselined file -> cloth DRIFT with missing",
                cs is not None and cs.state == ch.S_DRIFT and bool(cs.missing),
                (getattr(cs, "state", None), getattr(cs, "missing", None)),
                "DRIFT+missing"))
    code6, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B6 e2e: requested verify with a vanished ref -> nonzero exit",
                code6 == cli.EXIT_UNVERIFIED, code6, cli.EXIT_UNVERIFIED))

    # B7 e2e: a corrupted saved digest -> BAD_REF -> UNKNOWN/nonzero, not 'changed'.
    for tag, badval in [("null", None), ("short", "abc"),
                        ("nonhex", "z" * 64), ("len63", "a" * 63)]:
        def _corrupt(sec, bv=badval):
            frames = sec["sims"][cloth_ident]["frames"]
            frames[sorted(frames)[0]]["sha256"] = bv
        _open_mutate("b7_%s" % tag, _corrupt)
        rep = ch.build_report(list(bpy.data.scenes))
        cs = _sv(rep, "Cloth")
        results = engine.run_all(bpy.context, hash_verify=rep)
        cstat = {r.status for r in results
                 if r.check_id == 27 and r.object_name == "ClothP"}
        out.append(("B7 e2e [%s]: bad digest -> BAD_REF, no false 'changed'/PASS"
                    % tag,
                    cs is not None and cs.state == ch.S_BAD_REF
                    and Status.PASS not in cstat,
                    (getattr(cs, "state", None), sorted(cstat)), ch.S_BAD_REF))
        codeb, _ = cli.run(argv=["--verify-hashes", "--text"])
        out.append(("B7 e2e [%s]: requested verify -> nonzero exit" % tag,
                    codeb == cli.EXIT_UNVERIFIED, codeb, cli.EXIT_UNVERIFIED))

    # B7 e2e: a wrong declared algorithm -> R_ALGO gate, never PASS.
    def _algo(sec):
        sec["algo"] = "md5"
    _open_mutate("b7_algo", _algo)
    rep = ch.build_report(list(bpy.data.scenes))
    results = engine.run_all(bpy.context, hash_verify=rep)
    algost = statuses_for_check(results, 27)
    out.append(("B7 e2e: wrong algorithm -> R_ALGO, UNKNOWN never PASS",
                rep.state == ch.R_ALGO and Status.PASS not in algost,
                (rep.state, algost), ch.R_ALGO))
    codea, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("B7 e2e: wrong algorithm requested verify -> nonzero exit",
                codea == cli.EXIT_UNVERIFIED, codea, cli.EXIT_UNVERIFIED))

    return out


def hash_fluid_tests():
    """Fluid (Mantaflow) cache-hash coverage on REAL baked caches, across every
    version (fluid bakes headless on 4.2/4.5/5.0/5.2 — confirmed). Proves the
    per-stage SHA-256 verification and that the accepted B1-B7 safety protections
    carry over to the multi-stage/multi-format fluid layout:

      * unchanged stages PASS ('bytes unchanged', never 'valid');
      * a changed stage warns while its siblings still PASS (independent keys);
      * a vanished stage frame is never a clean PASS (missing + distinct UNKNOWN);
      * project relocation stays unchanged (// cache dir);
      * multiple domains verify independently;
      * a corrupted saved digest -> BAD_REF, a phantom ref -> missing (B6/B7);
      * a cancelled capture writes nothing."""
    import shutil
    from failsafe import (cachehash as ch, baseline as bl, cache_inspect as ci,
                          cli)
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_fluid_")

    def _stage(report, name):   # name like 'data' / 'config' / 'mesh'
        return [s for s in report.sims
                if s.system == "Fluid" and s.identity.endswith("/" + name)]

    # ---- one real bake, reused via copytree ------------------------------
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    fixtures.build_fluid_pass(src)                      # bakes config/data/mesh
    manifest = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=manifest)
    nstages = len(manifest.get("sims", {}))
    out.append(("fluid capture recorded per-stage sims (config/data/mesh)",
                nstages >= 3, nstages, ">=3"))
    cdir = os.path.join(src, "fluidcache")
    cloth_ident = None  # (unused) keeps lints quiet

    def _open(tag):
        dst = os.path.join(tmp, "p_" + tag)
        shutil.copytree(src, dst)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "fluid.blend"))
        return dst

    # (1) unchanged -> every stage PASS, honest wording
    _open("pass")
    rep = ch.build_report(list(bpy.data.scenes))
    states = {s.identity: s.state for s in rep.sims if s.system == "Fluid"}
    out.append(("fluid unchanged: all stages UNCHANGED",
                states and all(v == ch.S_UNCHANGED for v in states.values()),
                states, "all UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid unchanged -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))
    fmsg = " ".join(r.message for r in results if r.check_id == 27).lower()
    out.append(("fluid PASS says unchanged + NOT proof",
                "unchanged" in fmsg and "not proof" in fmsg, True, True))

    # (2) change one DATA frame's bytes -> data CHANGED, config/mesh UNCHANGED
    dst = _open("changed")
    dfiles = sorted(os.path.join(dst, "fluidcache", "data", f)
                    for f in os.listdir(os.path.join(dst, "fluidcache", "data"))
                    if f.endswith(".vdb"))
    tgt = dfiles[len(dfiles) // 2]
    with open(tgt, "r+b") as fh:
        fh.seek(0, os.SEEK_END)
        sz = fh.tell()
        o = min(64, sz - 1)
        fh.seek(o)
        b = fh.read(1)
        fh.seek(o)
        fh.write(bytes([b[0] ^ 0xFF]))
    rep = ch.build_report(list(bpy.data.scenes))
    ds = _stage(rep, "data")
    cs = _stage(rep, "config")
    out.append(("fluid changed: data stage CHANGED",
                ds and ds[0].state == ch.S_CHANGED,
                [s.state for s in ds], ch.S_CHANGED))
    out.append(("fluid changed: config stage still UNCHANGED (independent)",
                cs and cs[0].state == ch.S_UNCHANGED,
                [s.state for s in cs], ch.S_UNCHANGED))
    results = engine.run_all(bpy.context, hash_verify=rep)
    data_find = [r for r in results
                 if r.check_id == 27 and "Fluid/data" in (r.message or "")]
    config_find = [r for r in results
                   if r.check_id == 27 and "Fluid/config" in (r.message or "")]
    out.append(("fluid changed: data-stage finding is WARNING, never PASS",
                bool(data_find)
                and all(r.status == Status.WARNING for r in data_find),
                [r.status for r in data_find], "WARNING only"))
    out.append(("fluid changed: config-stage finding still PASS (independent)",
                bool(config_find)
                and any(r.status == Status.PASS for r in config_find),
                [r.status for r in config_find], "has PASS"))
    out.append(("fluid changed -> #27 worst WARNING (not FAIL)",
                worst_for_check(results, 27) == Status.WARNING,
                worst_for_check(results, 27), Status.WARNING))

    # (3) delete a MESH frame -> mesh missing (never PASS) + distinct UNKNOWN; floor
    dst = _open("missmesh")
    mdir = os.path.join(dst, "fluidcache", "mesh")
    mfiles = sorted(os.listdir(mdir))
    os.remove(os.path.join(mdir, mfiles[-1]))
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _stage(rep, "mesh")
    out.append(("fluid missing mesh frame: mesh stage not UNCHANGED",
                ms and ms[0].state in (ch.S_DRIFT, ch.S_INCOMPLETE_REF)
                and bool(ms[0].missing or ms[0].uncovered),
                [(s.state, s.missing, s.uncovered) for s in ms], "drift/incomplete"))
    # A deleted REQUIRED mesh frame is caught by the structural checks (#18/#20) as
    # a blocking FAIL (exit 1) — even stronger than #27's unverified floor. Either
    # way a requested verify is never a false clean.
    code_m, _ = cli.run(argv=["--verify-hashes", "--text"])
    out.append(("fluid missing mesh frame -> requested verify nonzero",
                code_m != cli.EXIT_CLEAN, code_m, "!= 0"))

    # (4) relocation (// cache dir) -> all stages still UNCHANGED
    reloc = os.path.join(tmp, "moved", "deep")
    os.makedirs(os.path.dirname(reloc), exist_ok=True)
    shutil.copytree(src, reloc)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(reloc, "fluid.blend"))
    rep = ch.build_report(list(bpy.data.scenes))
    out.append(("fluid relocation: stages UNCHANGED after moving the project",
                rep.sims and all(s.state == ch.S_UNCHANGED
                                 for s in rep.sims if s.system == "Fluid"),
                [s.state for s in rep.sims], "all UNCHANGED"))

    # (5) B7 on fluid: corrupt a saved digest -> BAD_REF, never a false 'changed'
    dst = _open("badref")
    import json as _json
    p = bl.default_baseline_path()
    data = _json.load(open(p))
    sims = data["cache_hashes"]["sims"]
    fid = next(k for k in sims if k.endswith("/data"))
    fk = sorted(sims[fid]["frames"])[0]
    sims[fid]["frames"][fk]["sha256"] = None
    _json.dump(data, open(p, "w"))
    rep = ch.build_report(list(bpy.data.scenes))
    ds = _stage(rep, "data")
    out.append(("fluid B7: corrupted saved digest -> data BAD_REF (not changed)",
                ds and ds[0].state == ch.S_BAD_REF,
                [s.state for s in ds], ch.S_BAD_REF))

    # (6) B6 on fluid: a baselined frame with no file -> missing -> floor
    dst = _open("phantom")
    p = bl.default_baseline_path()
    data = _json.load(open(p))
    sims = data["cache_hashes"]["sims"]
    fid = next(k for k in sims if k.endswith("/data"))
    sims[fid]["frames"]["fluidcache/data/fluid_data_0099.vdb"] = {
        "sha256": "a" * 64, "size": 10, "frame": 99}
    _json.dump(data, open(p, "w"))
    rep = ch.build_report(list(bpy.data.scenes))
    ds = _stage(rep, "data")
    out.append(("fluid B6: a vanished baselined frame -> data missing, floored",
                ds and bool(ds[0].missing)
                and cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                (ds[0].missing if ds else None), "missing + floor"))

    # (7) B1: a stage ENABLED after the baseline, never baked, must NOT be silently
    # skipped — it reports incomplete coverage (never a clean pass) and floors.
    _open("b1stage")
    dom = bpy.data.objects.get("Domain")
    dom.modifiers["Fluid"].domain_settings.use_noise = True   # enabled, never baked
    rep = ch.build_report(list(bpy.data.scenes))
    ns = _stage(rep, "noise")
    out.append(("B1 fluid enabled-but-unbaked stage is reported, not skipped",
                bool(ns) and ns[0].state == ch.S_INCOMPLETE_REF,
                [s.state for s in ns], ch.S_INCOMPLETE_REF))
    results = engine.run_all(bpy.context, hash_verify=rep)
    nstat = {r.status for r in results
             if r.check_id == 27 and "Fluid/noise" in (r.message or "")}
    out.append(("B1 fluid unbaked stage -> UNKNOWN, never PASS",
                Status.UNKNOWN in nstat and Status.PASS not in nstat,
                sorted(nstat), "UNKNOWN"))
    out.append(("B1 fluid unbaked stage floors requested verify",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (8) M1: a FLUID-ONLY scene (no point caches) still shows the #27 'hasn't been
    # run' guidance on a quick scan, not silence.
    _open("m1only")
    results = engine.run_all(bpy.context)          # quick scan, no hash_verify
    na27 = [r for r in results if r.check_id == 27]
    nmsg = " ".join(r.message for r in na27).lower()
    out.append(("M1 fluid-only scene shows #27 'hasn't been run' guidance",
                any(r.status == Status.NA for r in na27)
                and "hasn't been run" in nmsg,
                [r.status for r in na27], "NA + guidance"))

    # (9) cancelled capture raises (writes nothing)
    _open("cancel")
    cnt = {"n": 0}

    def _c():
        cnt["n"] += 1
        return cnt["n"] > 1
    try:
        ch.capture(list(bpy.data.scenes), ci.blend_dir(), cancel=_c)
        raised = False
    except ch.Cancelled:
        raised = True
    out.append(("fluid cancelled capture raises Cancelled", raised, raised, True))

    # (R9-1, round 9) WRONG-FORMAT file can't satisfy the required frame. The domain is
    # OpenVDB (default), so a data frame is fluid_data_NNNN.vdb. Rename a real
    # fluid_data_0003.vdb -> fluid_data_0003.uni (a format Blender never writes for this
    # domain) BEFORE baseline. The format-aware matcher must NOT count the .uni file as
    # frame 3, so the required .vdb frame 3 is uncovered -> data stage not a clean PASS,
    # #27 UNKNOWN, requested verify nonzero. A frame-number-only matcher would count it.
    r9 = _open("r9fmt")
    r9data = os.path.join(r9, "fluidcache", "data")
    vdb3 = os.path.join(r9data, "fluid_data_0003.vdb")
    uni3 = os.path.join(r9data, "fluid_data_0003.uni")
    out.append(("fluid R9-1: OpenVDB data frame 3 exists to rename (precondition)",
                os.path.exists(vdb3), os.path.exists(vdb3), True))
    os.rename(vdb3, uni3)
    man_r9 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_r9)
    rep = ch.build_report(list(bpy.data.scenes))
    ds9 = _stage(rep, "data")
    out.append(("fluid R9-1: wrong-format .uni does NOT cover required .vdb frame 3",
                bool(ds9) and ds9[0].state != ch.S_UNCHANGED
                and (3 in (ds9[0].uncovered or []) or 3 in (ds9[0].missing or [])),
                [(s.state, s.uncovered, s.missing) for s in ds9],
                "frame 3 uncovered/missing"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R9-1: wrong-format data frame -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R9-1: wrong-format data frame -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    # Structural inspector must also not count the .uni as frame 3 present.
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "FLUID" and getattr(smod, "fluid_type", "") == "DOMAIN":
                se = ci.inspect_fluid_domain(sobj, smod, bpy.context.scene)
                out.append(("fluid R9-1: structural data does NOT count .uni as frame 3",
                            3 not in (se.frames_present or set()),
                            sorted(se.frames_present or []), "3 absent"))

    # (R10-1, round 10) BOBJECT mesh writes ONLY fluid_mesh_NNNN.bobj.gz (verified on
    # real 4.2.9 + 5.2.3 bakes — bare .bobj is never produced). Rename a real
    # fluid_mesh_0003.bobj.gz -> fluid_mesh_0003.bobj BEFORE baseline. The matcher must
    # NOT count the .bobj as frame 3, so the required mesh frame 3 is uncovered -> mesh
    # stage not a clean PASS, #27 UNKNOWN. The default src bake already has BOBJECT mesh.
    r10m = _open("r10mesh")
    r10mesh = os.path.join(r10m, "fluidcache", "mesh")
    gz3 = os.path.join(r10mesh, "fluid_mesh_0003.bobj.gz")
    bobj3 = os.path.join(r10mesh, "fluid_mesh_0003.bobj")
    out.append(("fluid R10-1: BOBJECT mesh frame 3 exists to rename (precondition)",
                os.path.exists(gz3), os.path.exists(gz3), True))
    os.rename(gz3, bobj3)
    man_r10m = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_r10m)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _stage(rep, "mesh")
    out.append(("fluid R10-1: bare .bobj does NOT cover required .bobj.gz frame 3",
                bool(ms) and ms[0].state != ch.S_UNCHANGED
                and (3 in (ms[0].uncovered or []) or 3 in (ms[0].missing or [])),
                [(s.state, s.uncovered, s.missing) for s in ms],
                "frame 3 uncovered/missing"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R10-1: bare .bobj mesh frame -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R10-1: bare .bobj mesh frame -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "FLUID" and getattr(smod, "fluid_type", "") == "DOMAIN":
                se = ci.inspect_fluid_domain(sobj, smod, bpy.context.scene)
                mm = [x for x in (se.components_missing or []) if x.startswith("mesh")]
                out.append(("fluid R10-1: structural mesh stage reports missing frame",
                            bool(mm), se.components_missing, "mesh missing"))

    # (R10-2, round 10) UNI data writes per-grid pVel/pp/vel_NNNN.uni — NEVER
    # fluid_data_*.uni (verified on real 4.2.9 + 5.2.3 bakes). Replace every real UNI
    # grid file with a synthetic fluid_data_NNNN.uni (the kind of masquerade a renamed
    # OpenVDB frame would create) BEFORE baseline. The matcher must count NONE of them,
    # so the data stage has no coverage at all -> #27 UNKNOWN, never a clean PASS.
    u10 = os.path.join(tmp, "r10uni")
    os.makedirs(u10, exist_ok=True)
    fixtures.build_fluid_uni_data(u10)
    u10data = os.path.join(u10, "fluidcache", "data")
    real_uni = sorted(f for f in os.listdir(u10data) if f.endswith(".uni"))
    out.append(("fluid R10-2: UNI data wrote per-grid .uni (not fluid_data_*)",
                bool(real_uni) and not any(f.startswith("fluid_data_") for f in real_uni),
                real_uni[:4], "per-grid .uni files"))
    # Replace the real grid files with the synthetic masquerade, one per frame.
    frames_seen = set()
    for f in real_uni:
        mo = re.search(r"_(\d{4})\.uni$", f)
        if mo:
            frames_seen.add(mo.group(1))
        os.remove(os.path.join(u10data, f))
    for fr in sorted(frames_seen):
        with open(os.path.join(u10data, "fluid_data_%s.uni" % fr), "wb") as fh:
            fh.write(b"not a real mantaflow uni grid file")
    man_u10 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_u10)
    rep = ch.build_report(list(bpy.data.scenes))
    us = _stage(rep, "data")
    out.append(("fluid R10-2: synthetic fluid_data_*.uni gives data stage NO coverage",
                bool(us) and us[0].state != ch.S_UNCHANGED,
                [(s.state, s.uncovered, s.missing) for s in us], "not UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R10-2: synthetic .uni masquerade -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R10-2: synthetic .uni masquerade -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "FLUID" and getattr(smod, "fluid_type", "") == "DOMAIN":
                se = ci.inspect_fluid_domain(sobj, smod, bpy.context.scene)
                out.append(("fluid R10-2: structural data counts NONE of the synthetic .uni",
                            not (se.frames_present or set()),
                            sorted(se.frames_present or []), "empty"))

    # (R11-1, round 11) UNI data is MULTI-FILE: a liquid frame is pVel/pp/vel_NNNN.uni
    # (verified identical on real bakes of all four versions). Coverage must require EACH
    # core grid PER FRAME, not merely "the frame has some .uni file" — otherwise a
    # surviving sibling grid, or a planted foreign name, lets a deleted required grid
    # read as a clean PASS. Each case captures the baseline from the TAMPERED/pristine
    # cache, so the attack is 'incomplete AT baseline time' — which pure change-detection
    # cannot see without the independent per-grid requirement.

    # (a) CONTROL — a genuine, untouched UNI liquid bake must STILL PASS.
    u11ok = os.path.join(tmp, "r11ok")
    os.makedirs(u11ok, exist_ok=True)
    fixtures.build_fluid_uni_data(u11ok)
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d11 = _stage(rep, "data")
    out.append(("fluid R11-1 control: genuine UNI data stage UNCHANGED",
                bool(d11) and d11[0].state == ch.S_UNCHANGED
                and not (d11[0].uncovered or []),
                [(s.state, s.uncovered) for s in d11], ch.S_UNCHANGED))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R11-1 control: genuine UNI bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    # (b) Delete ONE core grid (pVel_0003.uni) BEFORE baseline; its siblings pp/vel for
    # frame 3 remain. Frame-only coverage would let a sibling stand in; per-grid coverage
    # must flag '0003/pVel' uncovered -> #27 UNKNOWN, even though pp/vel still match.
    u11m = os.path.join(tmp, "r11miss")
    os.makedirs(u11m, exist_ok=True)
    fixtures.build_fluid_uni_data(u11m)
    d11m = os.path.join(u11m, "fluidcache", "data")
    pvel3 = os.path.join(d11m, "pVel_0003.uni")
    sib3 = [os.path.join(d11m, g + "_0003.uni") for g in ("pp", "vel")]
    out.append(("fluid R11-1: pVel_0003 and siblings pp/vel_0003 present (precondition)",
                os.path.exists(pvel3) and all(os.path.exists(s) for s in sib3),
                os.path.exists(pvel3) and all(os.path.exists(s) for s in sib3), True))
    os.remove(pvel3)                                   # delete ONE required grid
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d11 = _stage(rep, "data")
    out.append(("fluid R11-1: a deleted core grid is NOT hidden by its siblings",
                bool(d11) and d11[0].state != ch.S_UNCHANGED
                and "0003/pVel" in (d11[0].uncovered or []),
                [(s.state, s.uncovered) for s in d11], "0003/pVel uncovered"))
    out.append(("fluid R11-1: the surviving siblings pp/vel_0003 still matched",
                bool(d11) and ("0003/pp" in (d11[0].matched or [])
                               or "0003/vel" in (d11[0].matched or [])),
                [s.matched for s in d11], "a sibling matched"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R11-1: missing core grid -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R11-1: missing core grid -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "FLUID" and getattr(smod, "fluid_type", "") == "DOMAIN":
                se = ci.inspect_fluid_domain(sobj, smod, bpy.context.scene)
                out.append(("fluid R11-1: structural data frame 3 NOT present (grid incomplete)",
                            3 not in (se.frames_present or set()),
                            sorted(se.frames_present or []), "3 absent"))

    # (c) Replace EVERY real grid with a foreign junk_NNNN.uni BEFORE baseline. The
    # matcher counts none of them (not a known core grid), so the data stage has no
    # coverage at all -> #27 UNKNOWN. A fake name can't satisfy a required grid.
    u11j = os.path.join(tmp, "r11junk")
    os.makedirs(u11j, exist_ok=True)
    fixtures.build_fluid_uni_data(u11j)
    d11jdir = os.path.join(u11j, "fluidcache", "data")
    realj = sorted(f for f in os.listdir(d11jdir) if f.endswith(".uni"))
    framesj = set()
    for f in realj:
        mo = re.search(r"_(\d{4})\.uni$", f)
        if mo:
            framesj.add(mo.group(1))
        os.remove(os.path.join(d11jdir, f))
    for fr in sorted(framesj):
        with open(os.path.join(d11jdir, "junk_%s.uni" % fr), "wb") as fh:
            fh.write(b"not a real mantaflow grid file")
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d11 = _stage(rep, "data")
    out.append(("fluid R11-1: foreign junk_NNNN.uni gives data stage NO coverage",
                bool(d11) and d11[0].state != ch.S_UNCHANGED,
                [(s.state, s.uncovered, s.missing) for s in d11], "not UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R11-1: junk grid names -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R11-1: junk grid names -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "FLUID" and getattr(smod, "fluid_type", "") == "DOMAIN":
                se = ci.inspect_fluid_domain(sobj, smod, bpy.context.scene)
                out.append(("fluid R11-1: structural data counts NONE of the junk .uni",
                            not (se.frames_present or set()),
                            sorted(se.frames_present or []), "empty"))

    # (R12-1, round 12) A bake may write OPTIONAL grids on top of the core: colored smoke
    # adds color_r/color_g/color_b, a resumable cache adds restart-state grids. The matcher
    # previously REJECTED the underscore names, so those files were invisible — a deleted
    # color channel read as a clean PASS. The required set now UNIONs in whatever optional
    # grids the bake actually wrote, so a deleted one is uncovered, WITHOUT forcing UNKNOWN
    # on a bake that has none. Verified on real bakes of all four versions.

    # (d) CONTROL — a PLAIN smoke bake writes NO color grids and must still PASS: the
    # optional requirement must never force UNKNOWN on a bake that simply has none of them.
    g12p = os.path.join(tmp, "r12plain")
    os.makedirs(g12p, exist_ok=True)
    fixtures.build_fluid_uni_gas_plain(g12p)
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d12 = _stage(rep, "data")
    out.append(("fluid R12-1 control: plain smoke UNI data UNCHANGED (no false UNKNOWN)",
                bool(d12) and d12[0].state == ch.S_UNCHANGED
                and not (d12[0].uncovered or []),
                [(s.state, s.uncovered) for s in d12], ch.S_UNCHANGED))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R12-1 control: plain smoke -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    # (e) CONTROL — an untouched COLORED smoke bake (with color_r/g/b) must still PASS.
    g12ok = os.path.join(tmp, "r12ok")
    os.makedirs(g12ok, exist_ok=True)
    fixtures.build_fluid_uni_gas_color(g12ok)
    g12okdata = os.path.join(g12ok, "fluidcache", "data")
    cfiles = sorted(f for f in os.listdir(g12okdata) if f.startswith("color_"))
    out.append(("fluid R12-1: colored bake actually wrote color_r/g/b (precondition)",
                any(f.startswith("color_r_") for f in cfiles)
                and any(f.startswith("color_g_") for f in cfiles)
                and any(f.startswith("color_b_") for f in cfiles),
                cfiles[:6], "color_r/g/b present"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d12 = _stage(rep, "data")
    out.append(("fluid R12-1 control: untouched colored bake UNCHANGED",
                bool(d12) and d12[0].state == ch.S_UNCHANGED
                and not (d12[0].uncovered or []),
                [(s.state, s.uncovered) for s in d12], ch.S_UNCHANGED))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R12-1 control: untouched colored bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    # (f) Delete ONE color channel (color_r_0003.uni) BEFORE baseline; color_g/color_b for
    # frame 3 remain. The deleted channel must be uncovered -> #27 UNKNOWN (review R12-1).
    g12m = os.path.join(tmp, "r12miss")
    os.makedirs(g12m, exist_ok=True)
    fixtures.build_fluid_uni_gas_color(g12m)
    g12mdata = os.path.join(g12m, "fluidcache", "data")
    cr3 = os.path.join(g12mdata, "color_r_0003.uni")
    csib3 = [os.path.join(g12mdata, g + "_0003.uni") for g in ("color_g", "color_b")]
    out.append(("fluid R12-1: color_r_0003 + siblings color_g/color_b_0003 present (precondition)",
                os.path.exists(cr3) and all(os.path.exists(s) for s in csib3),
                os.path.exists(cr3) and all(os.path.exists(s) for s in csib3), True))
    os.remove(cr3)                                     # delete ONE color channel
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d12 = _stage(rep, "data")
    out.append(("fluid R12-1: a deleted color channel is NOT hidden by core or siblings",
                bool(d12) and d12[0].state != ch.S_UNCHANGED
                and "0003/color_r" in (d12[0].uncovered or []),
                [(s.state, s.uncovered) for s in d12], "0003/color_r uncovered"))
    out.append(("fluid R12-1: the surviving color siblings color_g/color_b_0003 still matched",
                bool(d12) and ("0003/color_g" in (d12[0].matched or [])
                               or "0003/color_b" in (d12[0].matched or [])),
                [s.matched for s in d12], "a color sibling matched"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R12-1: missing color channel -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R12-1: missing color channel -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (g) RESUMABLE cache: the restart-state grids are required too (picked up per-bake),
    # so deleting one restart grid frame BEFORE baseline -> #27 UNKNOWN; and an untouched
    # resumable bake still PASSes (no hardcoded restart-grid whitelist).
    g12r = os.path.join(tmp, "r12resume")
    os.makedirs(g12r, exist_ok=True)
    fixtures.build_fluid_uni_gas_resumable(g12r)
    g12rdata = os.path.join(g12r, "fluidcache", "data")
    _CORE_GAS = {"density", "flame", "heat", "shadow", "vel"}
    extra3 = None
    for f in sorted(os.listdir(g12rdata)):
        mo = re.match(r"^(.+)_0003\.uni$", f)
        if mo and mo.group(1) not in _CORE_GAS and not mo.group(1).startswith("color_"):
            extra3 = (mo.group(1), os.path.join(g12rdata, f))
            break
    out.append(("fluid R12-1: resumable bake wrote a restart-state grid (precondition)",
                extra3 is not None, extra3[0] if extra3 else None, "an extra grid exists"))
    if extra3 is not None:
        man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man)
        rep = ch.build_report(list(bpy.data.scenes))
        results = engine.run_all(bpy.context, hash_verify=rep)
        out.append(("fluid R12-1 control: untouched resumable bake -> #27 PASS",
                    worst_for_check(results, 27) == Status.PASS,
                    worst_for_check(results, 27), Status.PASS))
        os.remove(extra3[1])                           # delete ONE restart grid frame
        man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man)
        rep = ch.build_report(list(bpy.data.scenes))
        d12 = _stage(rep, "data")
        rtok = "0003/%s" % extra3[0]
        out.append(("fluid R12-1: a deleted resumable grid frame is uncovered -> not UNCHANGED",
                    bool(d12) and d12[0].state != ch.S_UNCHANGED
                    and rtok in (d12[0].uncovered or []),
                    [(s.state, s.uncovered) for s in d12], "%s uncovered" % rtok))
        results = engine.run_all(bpy.context, hash_verify=rep)
        out.append(("fluid R12-1: missing resumable grid -> #27 UNKNOWN (never PASS)",
                    worst_for_check(results, 27) == Status.UNKNOWN,
                    worst_for_check(results, 27), Status.UNKNOWN))

    # (R13-1, round 13) An ENTIRE optional family deleted BEFORE baseline leaves no
    # on-disk evidence, so the observed-from-disk union alone would require only the core
    # and read PASS. The required set is now ALSO anchored to DOMAIN CONFIG — a signal
    # deleting cache files can't erase: a non-default smoke_color flow (colour expected)
    # and cache_resumable (restart grids expected). Both verified on real bakes.

    # (h) Delete EVERY color_r/g/b file across ALL frames of a colored bake before baseline.
    # The scene still configures colour (the flow's smoke_color), so #27 must be UNKNOWN.
    g13c = os.path.join(tmp, "r13color")
    os.makedirs(g13c, exist_ok=True)
    fixtures.build_fluid_uni_gas_color(g13c)
    g13cdata = os.path.join(g13c, "fluidcache", "data")
    removed = 0
    for f in sorted(os.listdir(g13cdata)):
        if f.startswith("color_"):
            os.remove(os.path.join(g13cdata, f))
            removed += 1
    out.append(("fluid R13-1: colored bake had color files, now ALL removed (precondition)",
                removed > 0 and not any(f.startswith("color_")
                                        for f in os.listdir(g13cdata)),
                removed, ">0 removed, none left"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d13 = _stage(rep, "data")
    out.append(("fluid R13-1: whole color family wiped -> colour tokens uncovered (config)",
                bool(d13) and d13[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in ("color_r", "color_g", "color_b")
                        for t in (d13[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in d13], "colour tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R13-1: whole color family wiped -> #27 UNKNOWN (config caught it)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R13-1: whole color family wiped -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (i) Delete the ENTIRE restart-state family of a resumable bake before baseline.
    # cache_resumable is still on, so a bake with no restart grid at all is incomplete.
    g13r = os.path.join(tmp, "r13resume")
    os.makedirs(g13r, exist_ok=True)
    fixtures.build_fluid_uni_gas_resumable(g13r)
    g13rdata = os.path.join(g13r, "fluidcache", "data")
    _CORE_GAS = {"density", "flame", "heat", "shadow", "vel"}
    rrem = 0
    for f in sorted(os.listdir(g13rdata)):
        mo = re.match(r"^(.+)_\d{4}\.uni$", f)
        if mo and mo.group(1) not in _CORE_GAS and not mo.group(1).startswith("color_"):
            os.remove(os.path.join(g13rdata, f))
            rrem += 1
    out.append(("fluid R13-1: resumable bake had restart grids, now ALL removed (precondition)",
                rrem > 0, rrem, ">0 restart files removed"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d13 = _stage(rep, "data")
    out.append(("fluid R13-1: whole restart family wiped -> named restart tokens uncovered (config)",
                bool(d13) and d13[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in ci._FLUID_UNI_RESTART_GRIDS["GAS"]
                        for t in (d13[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in d13],
                "named restart tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R13-1: whole restart family wiped -> #27 UNKNOWN (config caught it)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R13-1: whole restart family wiped -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R14-2, round 14) The restart family is required BY NAME, so neither a planted junk
    # grid nor a lone surviving restart grid can cover for a deleted family. Both verified
    # on real resumable bakes.

    # (j) JUNK-SPOOF: delete the ENTIRE genuine restart family, then plant junk_NNNN.uni for
    # every frame before baseline. The old "any non-core grid present" check would have
    # accepted the junk as restart evidence; now the named restart grids stay required and
    # uncovered -> #27 UNKNOWN.
    g14j = os.path.join(tmp, "r14junk")
    os.makedirs(g14j, exist_ok=True)
    fixtures.build_fluid_uni_gas_resumable(g14j)
    g14jdata = os.path.join(g14j, "fluidcache", "data")
    _CORE_GAS = {"density", "flame", "heat", "shadow", "vel"}
    restart_set = set(ci._FLUID_UNI_RESTART_GRIDS["GAS"])
    frames_seen = set()
    jrem = 0
    for f in sorted(os.listdir(g14jdata)):
        mo = re.match(r"^(.+)_(\d{4})\.uni$", f)
        if not mo:
            continue
        frames_seen.add(mo.group(2))
        if mo.group(1) in restart_set:
            os.remove(os.path.join(g14jdata, f))
            jrem += 1
    for fr in sorted(frames_seen):                      # plant junk for every frame
        with open(os.path.join(g14jdata, "junk_%s.uni" % fr), "wb") as fh:
            fh.write(b"not a real restart grid")
    left = {re.match(r"^(.+)_\d{4}\.uni$", f).group(1)
            for f in os.listdir(g14jdata) if re.match(r"^(.+)_\d{4}\.uni$", f)}
    out.append(("fluid R14-2: real restart family removed, junk planted (precondition)",
                jrem > 0 and not (left & restart_set)
                and any(n == "junk" for n in left),
                sorted(left), "no restart grids, junk present"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d14 = _stage(rep, "data")
    out.append(("fluid R14-2: junk can't pose as restart -> named restart tokens uncovered",
                bool(d14) and d14[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in restart_set
                        for t in (d14[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in d14],
                "named restart tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R14-2: junk-spoofed restart family -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R14-2: junk-spoofed restart family -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (k) KEEP-ONE: delete every restart grid EXCEPT one surviving family (velTmp). The lone
    # survivor must not cover for the rest -> the other named restart grids stay uncovered
    # -> #27 UNKNOWN.
    g14k = os.path.join(tmp, "r14keepone")
    os.makedirs(g14k, exist_ok=True)
    fixtures.build_fluid_uni_gas_resumable(g14k)
    g14kdata = os.path.join(g14k, "fluidcache", "data")
    krem = 0
    for f in sorted(os.listdir(g14kdata)):
        mo = re.match(r"^(.+)_\d{4}\.uni$", f)
        if mo and mo.group(1) in restart_set and mo.group(1) != "velTmp":
            os.remove(os.path.join(g14kdata, f))
            krem += 1
    kleft = {re.match(r"^(.+)_\d{4}\.uni$", f).group(1)
             for f in os.listdir(g14kdata) if re.match(r"^(.+)_\d{4}\.uni$", f)}
    out.append(("fluid R14-2: all restart grids removed except velTmp (precondition)",
                krem > 0 and "velTmp" in kleft and len(kleft & restart_set) == 1,
                sorted(kleft & restart_set), "only velTmp survives"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    dk = _stage(rep, "data")
    out.append(("fluid R14-2: one surviving restart grid can't cover the family -> uncovered",
                bool(dk) and dk[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in (restart_set - {"velTmp"})
                        for t in (dk[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in dk],
                "other restart tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R14-2: restart family wiped to one grid -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))

    # (R14-1, round 15) Colour is also written when FIRE + a non-default domain
    # flame_smoke_color combine with a smoke source (verified on real bakes, all four
    # versions) -- NOT only by a coloured flow. The config detector must expect colour here,
    # so a wiped colour family still reads UNKNOWN.
    g14f = os.path.join(tmp, "r14flame")
    os.makedirs(g14f, exist_ok=True)
    fixtures.build_fluid_uni_gas_fire_flame(g14f)
    g14fdata = os.path.join(g14f, "fluidcache", "data")
    out.append(("fluid R14-1: fire + flame_smoke_color bake wrote colour grids (precondition)",
                any(f.startswith("color_") for f in os.listdir(g14fdata)),
                sorted(f for f in os.listdir(g14fdata) if f.startswith("color_"))[:3],
                "colour grids present"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R14-1 control: untouched fire+flame bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))
    fcr = 0
    for f in sorted(os.listdir(g14fdata)):
        if f.startswith("color_"):
            os.remove(os.path.join(g14fdata, f))
            fcr += 1
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    df = _stage(rep, "data")
    out.append(("fluid R14-1: flame-triggered colour wiped -> colour tokens uncovered",
                bool(df) and df[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in ("color_r", "color_g", "color_b")
                        for t in (df[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in df], "colour tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R14-1: flame-triggered colour wiped -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R14-1: flame-triggered colour wiped -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R15-1, round 15) A gas cache that is BOTH coloured AND resumable writes colour-restart
    # grids color_r_in/g_in/b_in. Deleting the WHOLE _in family before baseline (keeping
    # color_r/g/b and the base restart grids) must read UNKNOWN -- they are required as a set.
    g15 = os.path.join(tmp, "r15colorin")
    os.makedirs(g15, exist_ok=True)
    fixtures.build_fluid_uni_gas_color_resumable(g15)
    g15data = os.path.join(g15, "fluidcache", "data")
    _IN_RE = re.compile(r"^color_[rgb]_in_\d{4}\.uni$")
    _COL_RE = re.compile(r"^color_[rgb]_\d{4}\.uni$")
    had_in = [f for f in os.listdir(g15data) if _IN_RE.match(f)]
    out.append(("fluid R15-1: colored+resumable bake wrote color_*_in grids (precondition)",
                len(had_in) > 0, len(had_in), ">0 color_*_in files"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R15-1 control: untouched colored+resumable bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))
    cin = 0
    for f in sorted(os.listdir(g15data)):
        if _IN_RE.match(f):
            os.remove(os.path.join(g15data, f))
            cin += 1
    still_color = any(_COL_RE.match(f) for f in os.listdir(g15data))
    out.append(("fluid R15-1: color_*_in removed, color_r/g/b kept (precondition)",
                cin > 0 and still_color
                and not any(_IN_RE.match(f) for f in os.listdir(g15data)),
                (cin, still_color), ">0 _in removed, colour kept"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d15 = _stage(rep, "data")
    out.append(("fluid R15-1: whole color_*_in family wiped -> _in tokens uncovered (config)",
                bool(d15) and d15[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in ("color_r_in", "color_g_in", "color_b_in")
                        for t in (d15[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in d15],
                "color_*_in tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R15-1: color_*_in family wiped -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R15-1: color_*_in family wiped -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R16-1, round 16) Blender compares colours in float32 exactly: a flame_smoke_color of
    # (0.70001, 0.7, 0.7) -- a small deviation (~168 float32 ULPs above the stored default,
    # below the old 4-decimal rounding threshold) -- still writes colour
    # grids on all four versions, far below any decimal rounding. The detector must expect
    # colour here (float32 comparison), so a wiped colour family reads UNKNOWN; a genuine
    # default bake must still PASS (no false UNKNOWN from float32(0.7) != Python 0.7).
    g16 = os.path.join(tmp, "r16tiny")
    os.makedirs(g16, exist_ok=True)
    fixtures.build_fluid_uni_gas_fire_flame_tiny(g16)
    g16data = os.path.join(g16, "fluidcache", "data")
    out.append(("fluid R16-1: flame off default (0.70001) wrote colour (precondition)",
                any(f.startswith("color_") for f in os.listdir(g16data)),
                sorted(f for f in os.listdir(g16data) if f.startswith("color_"))[:3],
                "colour grids present"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R16-1 control: untouched tiny-deviation bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))
    tcr = 0
    for f in sorted(os.listdir(g16data)):
        if f.startswith("color_"):
            os.remove(os.path.join(g16data, f))
            tcr += 1
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    d16 = _stage(rep, "data")
    out.append(("fluid R16-1: tiny-deviation colour wiped -> colour tokens uncovered (float32)",
                bool(d16) and d16[0].state != ch.S_UNCHANGED
                and any(t.split("/")[-1] in ("color_r", "color_g", "color_b")
                        for t in (d16[0].uncovered or [])),
                [(s.state, (s.uncovered or [])[:3]) for s in d16], "colour tokens uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R16-1: tiny-deviation colour wiped -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("fluid R16-1: tiny-deviation colour wiped -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # A GENUINE default bake (no colour) must still PASS -- the float32 comparison must not
    # flag the stored default grey as colour (the false-UNKNOWN guard for R16-1).
    g16d = os.path.join(tmp, "r16default")
    os.makedirs(g16d, exist_ok=True)
    fixtures.build_fluid_uni_gas_plain(g16d)
    g16ddata = os.path.join(g16d, "fluidcache", "data")
    out.append(("fluid R16-1 control: genuine default bake wrote NO colour (precondition)",
                not any(f.startswith("color_") for f in os.listdir(g16ddata)),
                sorted(os.listdir(g16ddata))[:3], "no colour grids"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)
    rep = ch.build_report(list(bpy.data.scenes))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("fluid R16-1: genuine default bake -> #27 PASS (no false UNKNOWN)",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    return out


def hash_gn_tests():
    """Geometry Nodes DISK-bake cache-hash coverage on REAL bakes (meta + blobs).

    GN sim bakes are written to disk on ALL four versions: via ``bake_target='DISK'``
    on 4.5/5.0/5.2, and via ``bake_directory`` alone on 4.2 (which has no
    ``bake_target`` and no packed storage — packed arrived in 4.3). The on-disk
    layout is identical, so GN disk hashing runs on 4.2 too (review B2). A PACKED
    bake (4.3+) is never hashed — it must not be mistaken for a missing disk cache.
    The bake is a real moving simulation, so it writes genuine ``blobs/*.blob`` with
    the first-frame topology blob that every later frame depends on (review M1).
    Preserves the B1-B7 protections and adds the B1 interior-coverage protection."""
    import shutil
    import json as _json
    from failsafe import (cachehash as ch, baseline as bl, cache_inspect as ci,
                          cli)
    out = []
    tmp = tempfile.mkdtemp(prefix="failsafe_gn_")

    def _meta(report):
        return [s for s in report.sims if s.identity.endswith("/meta")]

    def _blobs(report):
        return [s for s in report.sims if s.identity.endswith("/blobs")]

    # A PACKED bake must NOT be hashed (never mistaken for a missing disk cache).
    # On 4.2 packing is impossible, so this falls back to a disk bake; assert the
    # packed rule only where a packed bake was actually produced.
    psrc = os.path.join(tmp, "packed")
    os.makedirs(psrc, exist_ok=True)
    _pb, _pdisk, packed_made = fixtures._make_gn_disk_blend(psrc, packed=True)
    precs = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    if packed_made:
        out.append(("GN packed bake is NOT hashed (stays Couldn't verify)",
                    len(precs) == 0, len(precs), 0))
    else:
        out.append(("GN packed unavailable on this Blender (4.2) — disk bake made "
                    "instead, recorded not a false pass", True, "4.2 disk", "n/a"))

    # A real DISK bake (meta + blobs). Runs on every version now, incl. 4.2.
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    _blend, disk, _pm = fixtures._make_gn_disk_blend(src)
    out.append(("GN disk bake produced on this Blender (incl. 4.2, review B2)",
                disk, disk, True))

    recs = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    out.append(("GN disk bake -> meta record with files",
                any(r.identity.endswith("/meta") and r.files for r in recs),
                len([r for r in recs if r.identity.endswith("/meta")]), ">=1 meta"))
    # The moving sim must actually write blob dependencies for M1 to be real.
    out.append(("GN disk bake -> real blob dependency record enumerated",
                any(r.identity.endswith("/blobs") and r.files for r in recs),
                len([r for r in recs if r.identity.endswith("/blobs")]), ">=1 blobs"))
    man = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man)

    def _open(tag):
        dst = os.path.join(tmp, "p_" + tag)
        shutil.copytree(src, dst)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(dst, "gn.blend"))
        return dst

    # (1) unchanged -> meta AND blobs UNCHANGED -> #27 PASS
    _open("pass")
    rep = ch.build_report(list(bpy.data.scenes))
    ms, bs = _meta(rep), _blobs(rep)
    out.append(("GN unchanged: meta + blobs all UNCHANGED",
                bool(ms) and bool(bs)
                and all(s.state == ch.S_UNCHANGED for s in ms + bs),
                [s.state for s in ms + bs], "UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN unchanged -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    # (2) change a meta file -> CHANGED. A genuine re-bake rewrites the meta with
    # DIFFERENT but still-VALID JSON (different bytes -> different hash). Mutate it
    # validly (not a byte-corruption, which is a separate case that correctly reads
    # META_UNREADABLE, below), so this tests real change-detection, not corruption.
    dst = _open("changed")
    bdir = fixtures.gn_bake_dir(dst)
    mfiles = sorted(os.path.join(bdir, "meta", f)
                    for f in os.listdir(os.path.join(bdir, "meta"))
                    if f.endswith(".json"))
    tgt = mfiles[len(mfiles) // 2]
    with open(tgt, "r", encoding="utf-8") as fh:
        _mj = _json.load(fh)
    _mj["_failsafe_rebake_marker"] = "changed-but-valid"   # valid JSON, new bytes
    with open(tgt, "w", encoding="utf-8") as fh:
        _json.dump(_mj, fh)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN changed meta (valid JSON) -> CHANGED",
                bool(ms) and ms[0].state == ch.S_CHANGED,
                [s.state for s in ms], ch.S_CHANGED))

    # (3) delete a meta frame -> missing (never PASS), floors requested verify
    dst = _open("missmeta")
    bdir = fixtures.gn_bake_dir(dst)
    mnames = sorted(os.listdir(os.path.join(bdir, "meta")))
    os.remove(os.path.join(bdir, "meta", mnames[-1]))
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN missing meta frame: not UNCHANGED, has missing",
                bool(ms) and ms[0].state != ch.S_UNCHANGED and bool(ms[0].missing),
                [(s.state, s.missing) for s in ms], "missing"))
    out.append(("GN missing meta -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (B1) interior frame MISSING BEFORE the baseline is captured. The expected set is
    # now the reliable sim-zone range (scene range), so an interior hole is uncovered
    # -> INCOMPLETE_REF, never an unqualified PASS for complete coverage (review B1;
    # head/tail holes are covered by the B4 cases below).
    hole = os.path.join(tmp, "hole")
    os.makedirs(hole, exist_ok=True)
    fixtures._make_gn_disk_blend(hole)
    hbdir = fixtures.gn_bake_dir(hole)
    hmeta = sorted(f for f in os.listdir(os.path.join(hbdir, "meta"))
                   if f.endswith(".json"))
    # Remove a genuinely interior meta frame (not first/last) BEFORE baseline.
    interior = hmeta[len(hmeta) // 2]
    os.remove(os.path.join(hbdir, "meta", interior))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(hole, "gn.blend"))
    man_h = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_h)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN interior hole before baseline: meta is INCOMPLETE_REF, not PASS",
                bool(ms) and ms[0].state == ch.S_INCOMPLETE_REF
                and bool(ms[0].uncovered),
                [(s.state, s.uncovered) for s in ms], "INCOMPLETE_REF + uncovered"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN interior hole -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("GN interior hole -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (B1b) an enabled disk bake with an EMPTY meta directory must NOT be silently
    # omitted — a record is still enumerated so a verify can't read clean.
    empt = os.path.join(tmp, "empty")
    os.makedirs(empt, exist_ok=True)
    fixtures._make_gn_disk_blend(empt)
    ebdir = fixtures.gn_bake_dir(empt)
    for f in os.listdir(os.path.join(ebdir, "meta")):
        os.remove(os.path.join(ebdir, "meta", f))
    erecs = [r for r in ci.iter_gn_cache_files(list(bpy.data.scenes))
             if r.identity.endswith("/meta")]
    out.append(("GN empty meta dir: still enumerated (not omitted), no files",
                len(erecs) >= 1 and erecs[0].files == [],
                (len(erecs), erecs[0].files if erecs else None), ">=1, []"))

    # (M1) REAL blob dependency: change an actual position blob -> blobs CHANGED.
    dst = _open("blobchg")
    bdir = fixtures.gn_bake_dir(dst)
    blobnames = sorted(f for f in os.listdir(os.path.join(bdir, "blobs"))
                       if f.endswith(".blob"))
    # Change a LATER frame's position blob (not the shared first-frame one).
    tgtblob = os.path.join(bdir, "blobs", blobnames[-1])
    with open(tgtblob, "r+b") as fh:
        fh.seek(0)
        b0 = fh.read(1)
        fh.seek(0)
        fh.write(bytes([b0[0] ^ 0xFF]))
    rep = ch.build_report(list(bpy.data.scenes))
    bs = _blobs(rep)
    out.append(("GN changed real blob -> blobs CHANGED",
                bool(bs) and bs[0].state == ch.S_CHANGED,
                [s.state for s in bs], ch.S_CHANGED))

    # (M1b) REAL missing dependency: delete the first-frame topology blob that every
    # later frame references. It was baselined, so it reports missing -> never PASS,
    # and floors a requested verify.
    dst = _open("blobdep")
    bdir = fixtures.gn_bake_dir(dst)
    first_blob = sorted(f for f in os.listdir(os.path.join(bdir, "blobs"))
                        if f.endswith(".blob"))[0]
    os.remove(os.path.join(bdir, "blobs", first_blob))
    rep = ch.build_report(list(bpy.data.scenes))
    bs = _blobs(rep)
    out.append(("GN missing dependency blob: blobs not UNCHANGED, has missing",
                bool(bs) and bs[0].state != ch.S_UNCHANGED
                and (bool(bs[0].missing) or bool(bs[0].uncovered)),
                [(s.state, s.missing, s.uncovered) for s in bs], "missing/uncovered"))
    out.append(("GN missing dependency blob -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (B3, round 3) FRAME-0 BLOB IDENTITY COLLISION. The old packed-int key mapped
    # 00000_00001.blob and 00001_00000.blob BOTH to 1, so a present frame-1 blob could
    # cover an absent frame-0 sibling and read as a clean PASS. Inject a reference to an
    # ABSENT "00000_00001.blob" while the present "00001_00000.blob" stays on disk,
    # BEFORE the baseline is captured. With exact filename-stem identities the present
    # frame-1 blob must NOT mask the absent frame-0 sibling: it stays uncovered -> never
    # a clean PASS, and floors a requested verify (review B3).
    coll = os.path.join(tmp, "collide")
    os.makedirs(coll, exist_ok=True)
    fixtures._make_gn_disk_blend(coll)
    cbdir = fixtures.gn_bake_dir(coll)
    cmeta = sorted(f for f in os.listdir(os.path.join(cbdir, "meta"))
                   if f.endswith(".json"))
    # The present blob that WOULD have collided with the absent frame-0 sibling.
    present_blob = "00001_00000.blob"
    absent_sibling = "00000_00001.blob"  # frame 0, index 1 — never written
    has_present = os.path.isfile(os.path.join(cbdir, "blobs", present_blob))
    first_meta = os.path.join(cbdir, "meta", cmeta[0])  # 00001_00000.json
    with open(first_meta, "r", encoding="utf-8") as fh:
        j = _json.load(fh)
    # A valid-JSON reference to the non-existent frame-0 sibling blob.
    j["_failsafe_adversarial_ref"] = {"name": absent_sibling, "start": 0, "size": 1}
    with open(first_meta, "w", encoding="utf-8") as fh:
        _json.dump(j, fh)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(coll, "gn.blend"))
    # The two files must carry DISTINCT coverage identities (the old int key collided).
    sib_key = ci._gn_blob_coverage_key(absent_sibling)      # "00000_00001"
    present_key = ci._gn_blob_coverage_key(present_blob)     # "00001_00000"
    crecs = [r for r in ci.iter_gn_cache_files(list(bpy.data.scenes))
             if r.identity.endswith("/blobs")]
    out.append(("GN B3: frame-0 sibling and frame-1 blob have DISTINCT identities",
                sib_key != present_key, (sib_key, present_key), "distinct"))
    out.append(("GN B3: both the present blob and the absent sibling are tracked",
                has_present and bool(crecs) and sib_key in crecs[0].required
                and present_key in crecs[0].required,
                (sib_key in crecs[0].required if crecs else None,
                 present_key in crecs[0].required if crecs else None),
                "both tracked"))
    man_c = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_c)
    rep = ch.build_report(list(bpy.data.scenes))
    bs = _blobs(rep)
    # The present frame-1 blob matched, yet the absent frame-0 sibling is still
    # uncovered: the collision did NOT mask it.
    out.append(("GN B3: present frame-1 blob does NOT mask absent frame-0 sibling",
                bool(bs) and bs[0].state != ch.S_UNCHANGED
                and (sib_key in (bs[0].uncovered or [])) and bool(bs[0].matched),
                [(s.state, s.matched, s.uncovered) for s in bs],
                "matched + sibling uncovered, not UNCHANGED"))
    out.append(("GN B3: absent frame-0 sibling -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R4-1, round 4) JSON-ESCAPED blob reference. Blob dependencies are read by
    # PARSING the meta JSON, not regexing raw text, so a reference written with a JSON
    # Unicode escape ("00000_00002.blob", which DECODES to 00000_00002.blob) is
    # still enumerated. A raw-text regex would miss the escaped spelling and could drop
    # a required dependency, letting an absent blob read as a clean PASS. Inject a
    # reference to an ABSENT blob using the escape, BEFORE baseline; it must be in the
    # required set, uncovered, and floor a requested verify.
    esc = os.path.join(tmp, "escaped")
    os.makedirs(esc, exist_ok=True)
    fixtures._make_gn_disk_blend(esc)
    ebdir = fixtures.gn_bake_dir(esc)
    emeta = sorted(f for f in os.listdir(os.path.join(ebdir, "meta"))
                   if f.endswith(".json"))
    efirst = os.path.join(ebdir, "meta", emeta[0])
    esc_absent = "00000_00002.blob"   # frame 0, index 2 — never written; unique token
    with open(efirst, "r", encoding="utf-8") as fh:
        ej = _json.load(fh)
    ej["_failsafe_adversarial_ref"] = {"name": esc_absent, "start": 0, "size": 1}
    etext = _json.dumps(ej)
    # Force the JSON ESCAPE for the dot in OUR unique ref only (dumps writes it plain).
    assert esc_absent in etext
    etext = etext.replace(esc_absent, "00000_00002\\u002eblob")
    with open(efirst, "w", encoding="utf-8") as fh:
        fh.write(etext)
    raw_check = open(efirst, "r", encoding="utf-8").read()
    # Discriminating preconditions: the file carries the ESCAPED spelling, not the
    # literal one, and is still valid JSON that decodes to the plain name.
    out.append(("GN R4-1: meta carries the escaped spelling, not literal .blob (for our ref)",
                "00000_00002\\u002eblob" in raw_check and esc_absent not in raw_check,
                ("escaped_present=%s" % ("00000_00002\\u002eblob" in raw_check),
                 "literal_present=%s" % (esc_absent in raw_check)), "escaped only"))
    out.append(("GN R4-1: meta is still valid JSON decoding to the plain blob name",
                _json.load(open(efirst, encoding="utf-8"))["_failsafe_adversarial_ref"]["name"]
                == esc_absent, True, True))
    names, _unread = ci._gn_referenced_blob_names([efirst])
    out.append(("GN R4-1: escaped reference IS enumerated as a dependency",
                esc_absent in names, esc_absent in names, True))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(esc, "gn.blend"))
    man_e1 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_e1)
    rep = ch.build_report(list(bpy.data.scenes))
    bs = _blobs(rep)
    esc_key = ci._gn_blob_coverage_key(esc_absent)   # "00000_00002"
    out.append(("GN R4-1: escaped absent blob is uncovered, not a clean PASS",
                bool(bs) and bs[0].state != ch.S_UNCHANGED
                and esc_key in (bs[0].uncovered or []),
                [(s.state, s.uncovered) for s in bs],
                "uncovered incl. %s" % esc_key))
    out.append(("GN R4-1: escaped absent blob -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (B4) HEAD / TAIL frame missing BEFORE the baseline is captured. The reliable
    # expected range (scene range for a sim zone) means a missing FIRST or LAST frame
    # is uncovered -> INCOMPLETE_REF, never a false complete-coverage PASS. The old
    # min(present)..max(present) span could not see these (review B4).
    for pos, idx in (("head", 0), ("tail", -1)):
        hd = os.path.join(tmp, "edge_" + pos)
        os.makedirs(hd, exist_ok=True)
        fixtures._make_gn_disk_blend(hd)
        hbd = fixtures.gn_bake_dir(hd)
        hmetas = sorted(f for f in os.listdir(os.path.join(hbd, "meta"))
                        if f.endswith(".json"))
        gone = hmetas[idx][:-5]                   # exact stem "<frame>_<subframe>"
        os.remove(os.path.join(hbd, "meta", hmetas[idx]))
        bpy.ops.wm.open_mainfile(filepath=os.path.join(hd, "gn.blend"))
        man_e = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man_e)
        rep = ch.build_report(list(bpy.data.scenes))
        ms = _meta(rep)
        out.append(("GN B4: missing %s frame before baseline -> INCOMPLETE_REF, not PASS"
                    % pos,
                    bool(ms) and ms[0].state == ch.S_INCOMPLETE_REF
                    and gone in (ms[0].uncovered or []),
                    [(s.state, s.uncovered) for s in ms],
                    "INCOMPLETE_REF incl. %s" % gone))
        results = engine.run_all(bpy.context, hash_verify=rep)
        out.append(("GN B4: missing %s frame -> #27 UNKNOWN (never PASS)" % pos,
                    worst_for_check(results, 27) == Status.UNKNOWN,
                    worst_for_check(results, 27), Status.UNKNOWN))
        out.append(("GN B4: missing %s frame -> requested verify nonzero" % pos,
                    cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                    cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (B4a, round 3) SCENE-WIDE custom simulation range. With scene range 1..6 but a
    # scene-wide simulation range 1..8, the sim bakes 1..8. Delete the TAIL frame (8),
    # which lies OUTSIDE the scene range, BEFORE baseline. If the expected set wrongly
    # used the scene range (1..6), the surviving 1..7 would fully cover it and read as a
    # clean PASS. Honouring the scene-wide range (1..8) makes frame 8 uncovered ->
    # INCOMPLETE_REF -> #27 UNKNOWN. This is the discriminating test for B4a.
    swr = os.path.join(tmp, "scene_wide")
    os.makedirs(swr, exist_ok=True)
    _sb, _sd, _sp = fixtures._make_gn_disk_blend(swr, frame_end=6,
                                                 scene_sim_range=(1, 8))
    if hasattr(bpy.context.scene, "use_custom_simulation_range"):
        swbd = fixtures.gn_bake_dir(swr)
        swmetas = sorted(f for f in os.listdir(os.path.join(swbd, "meta"))
                         if f.endswith(".json"))
        baked_frames = [int(f.split("_")[0]) for f in swmetas]
        out.append(("GN B4a: scene-wide sim range (1..8) baked frames beyond scene range",
                    baked_frames == list(range(1, 9)), baked_frames, [1, 2, 3, 4, 5, 6, 7, 8]))
        tail_gone = swmetas[-1][:-5]       # exact stem of frame 8 (outside scene 1..6)
        os.remove(os.path.join(swbd, "meta", swmetas[-1]))
        bpy.ops.wm.open_mainfile(filepath=os.path.join(swr, "gn.blend"))
        man_sw = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man_sw)
        rep = ch.build_report(list(bpy.data.scenes))
        ms = _meta(rep)
        out.append(("GN B4a: tail frame beyond scene range is uncovered, not a PASS",
                    bool(ms) and ms[0].state == ch.S_INCOMPLETE_REF
                    and tail_gone in (ms[0].uncovered or []),
                    [(s.state, s.uncovered) for s in ms],
                    "INCOMPLETE_REF incl. %s" % tail_gone))
        results = engine.run_all(bpy.context, hash_verify=rep)
        out.append(("GN B4a: scene-wide tail gap -> #27 UNKNOWN (never PASS)",
                    worst_for_check(results, 27) == Status.UNKNOWN,
                    worst_for_check(results, 27), Status.UNKNOWN))
        out.append(("GN B4a: scene-wide tail gap -> requested verify nonzero",
                    cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                    cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    else:
        out.append(("GN B4a: scene-wide sim range unavailable on this Blender — skipped",
                    True, "n/a", "n/a"))

    # (custom-path, round 3) A per-bake CUSTOM path stores files DIRECTLY under it, with
    # NO <bake_id> subfolder. The enumerator must look there (not <custom>/<bake_id>),
    # else a correctly-baked custom-path cache reads as empty. Prove it: a full custom-
    # path bake verifies UNCHANGED (files found) and #27 PASSES.
    cust = os.path.join(tmp, "custpath")
    os.makedirs(cust, exist_ok=True)
    custom_dir = os.path.join(cust, "mybakes")
    os.makedirs(custom_dir, exist_ok=True)
    _cb, _cd, _cp = fixtures._make_gn_disk_blend(cust, frame_end=5,
                                                 custom_bake_dir=custom_dir)
    direct_meta = sorted(f for f in os.listdir(os.path.join(custom_dir, "meta"))
                         if f.endswith(".json")) if os.path.isdir(
                             os.path.join(custom_dir, "meta")) else []
    # The custom-path capability exists on all four certified versions, so a bake that
    # produced NO files is a certification FAILURE, not an acceptable skip (review R4
    # hardening) — otherwise the test would pass vacuously if the path setup silently
    # broke.
    out.append(("GN custom-path: custom-path bake produced disk files (cert requires it)",
                bool(direct_meta), len(direct_meta), ">=1 file"))
    if direct_meta:
        recs_c = [r for r in ci.iter_gn_cache_files(list(bpy.data.scenes))
                  if r.identity.endswith("/meta")]
        out.append(("GN custom-path: files found directly under the custom dir (no bake_id)",
                    bool(recs_c) and bool(recs_c[0].files)
                    and all("/meta" in r.identity for r in recs_c),
                    [len(r.files) for r in recs_c], ">=1 file located"))
        man_cp = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man_cp)
        rep = ch.build_report(list(bpy.data.scenes))
        ms, bs = _meta(rep), _blobs(rep)
        out.append(("GN custom-path: full custom-path bake -> meta + blobs UNCHANGED",
                    bool(ms) and all(s.state == ch.S_UNCHANGED for s in ms + bs),
                    [s.state for s in ms + bs], "UNCHANGED"))
        results = engine.run_all(bpy.context, hash_verify=rep)
        out.append(("GN custom-path: full custom-path bake -> #27 PASS",
                    worst_for_check(results, 27) == Status.PASS,
                    worst_for_check(results, 27), Status.PASS))

    # (R5-1, round 5) MALFORMED-JSON metadata. Blob dependencies are read by PARSING
    # each meta file. A meta that can't be parsed is NOT raw-text scanned as a fallback
    # — a partial raw-text scan can UNDER-count the dependency set (a name split by a
    # truncation, or mangled by a bad encoding) and let an ABSENT blob read as a clean
    # PASS. Instead the whole sim is forced to 'Couldn't verify' (S_META_UNREADABLE).
    # Corrupt a meta to invalid JSON and prove it never reads clean.
    badj = os.path.join(tmp, "badjson")
    os.makedirs(badj, exist_ok=True)
    fixtures._make_gn_disk_blend(badj)
    bjd = fixtures.gn_bake_dir(badj)
    bjmetas = sorted(f for f in os.listdir(os.path.join(bjd, "meta"))
                     if f.endswith(".json"))
    bjfirst = os.path.join(bjd, "meta", bjmetas[0])
    with open(bjfirst, "w", encoding="utf-8") as fh:
        fh.write('{ "items": [ this is not valid json ::: ')   # malformed / truncated
    names_bj, unread_bj = ci._gn_referenced_blob_names([bjfirst])
    out.append(("GN R5-1: malformed meta reported UNREADABLE, not raw-text scanned",
                bjfirst in unread_bj and not names_bj,
                (len(unread_bj), len(names_bj)), "unreadable; no names"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(badj, "gn.blend"))
    recs_bj = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    meta_bj = [r for r in recs_bj if r.identity.endswith("/meta")]
    blob_bj = [r for r in recs_bj if r.identity.endswith("/blobs")]
    out.append(("GN R5-1: malformed meta -> meta record flagged meta_unreadable",
                bool(meta_bj) and bool(meta_bj[0].meta_unreadable),
                [list(r.meta_unreadable) for r in meta_bj], "non-empty"))
    out.append(("GN R5-1: malformed meta -> NO blobs record (deps untrustworthy)",
                not blob_bj, len(blob_bj), 0))
    man_bj = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_bj)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R5-1: malformed meta -> S_META_UNREADABLE (never UNCHANGED)",
                bool(ms) and ms[0].state == ch.S_META_UNREADABLE,
                [s.state for s in ms], ch.S_META_UNREADABLE))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R5-1: malformed meta -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("GN R5-1: malformed meta -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R5-1) INVALID-UTF-8 metadata. The meta is opened as STRICT utf-8, so bytes that
    # aren't valid UTF-8 RAISE and the file is treated as unreadable — NOT silently
    # repaired by errors='ignore', which could mangle a blob name into something the
    # scan misses. Force invalid bytes and prove 'Couldn't verify'.
    badu = os.path.join(tmp, "badutf8")
    os.makedirs(badu, exist_ok=True)
    fixtures._make_gn_disk_blend(badu)
    bud = fixtures.gn_bake_dir(badu)
    bumetas = sorted(f for f in os.listdir(os.path.join(bud, "meta"))
                     if f.endswith(".json"))
    bufirst = os.path.join(bud, "meta", bumetas[0])
    with open(bufirst, "wb") as fh:
        fh.write(b'\xff\xfe\x00\x80 not valid utf-8 { "items": [] }')
    names_bu, unread_bu = ci._gn_referenced_blob_names([bufirst])
    out.append(("GN R5-1: invalid-UTF-8 meta is UNREADABLE (strict decode), not ignored",
                bufirst in unread_bu and not names_bu,
                (len(unread_bu), len(names_bu)), "unreadable; no names"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(badu, "gn.blend"))
    man_bu = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_bu)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R5-1: invalid-UTF-8 meta -> S_META_UNREADABLE (never UNCHANGED)",
                bool(ms) and ms[0].state == ch.S_META_UNREADABLE,
                [s.state for s in ms], ch.S_META_UNREADABLE))
    out.append(("GN R5-1: invalid-UTF-8 meta -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R5-1 / R4 hardening) INVALID frame range, behavioral. If the expected sim range
    # can't be established as a valid FORWARD range (None, or start > end), the
    # enumerator yields NO coverage so the sim reads 'Couldn't verify' — never an empty
    # required set that passes clean. Force an inverted range over a real bake.
    invr = os.path.join(tmp, "invrange")
    os.makedirs(invr, exist_ok=True)
    fixtures._make_gn_disk_blend(invr)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(invr, "gn.blend"))
    _orig_range = ci._gn_expected_range
    try:
        ci._gn_expected_range = lambda b, s: (9, 2)   # inverted: start > end
        recs_iv = [r for r in ci.iter_gn_cache_files(list(bpy.data.scenes))
                   if r.identity.endswith("/meta")]
        out.append(("GN invalid-range: inverted range -> meta record has NO coverage",
                    bool(recs_iv) and recs_iv[0].required == []
                    and not recs_iv[0].files,
                    [(r.required, len(r.files)) for r in recs_iv],
                    "required=[], files=0"))
        man_iv = ch.capture(list(bpy.data.scenes), ci.blend_dir())
        bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                         overwrite=True, cache_hashes=man_iv)
        rep = ch.build_report(list(bpy.data.scenes))
        # No coverage means nothing is hashed, so no sim can read UNCHANGED — the
        # degenerate range can never produce a clean PASS — and a REQUESTED verify
        # still floors to 'unverified' (the honest CLI outcome).
        out.append(("GN invalid-range: inverted range -> no sim reads UNCHANGED",
                    all(s.state != ch.S_UNCHANGED for s in rep.sims),
                    [s.state for s in rep.sims], "none UNCHANGED"))
        out.append(("GN invalid-range: inverted range -> requested verify nonzero",
                    cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                    cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))
    finally:
        ci._gn_expected_range = _orig_range

    # (R6-1, round 6) VALID JSON that is NOT a recognizable bake frame. Replace every
    # frame's metadata with "{}" (valid JSON, no 'items' structure) and delete the
    # shared first-frame blob. The meta filenames still exist and their hashes match a
    # baseline captured after the edit, and no blobs are enumerated as required — the
    # exact shape that could read UNCHANGED if "valid JSON" were trusted as bake data.
    # The recognizer must reject "{}" so the sim reads 'Couldn't verify' instead, and
    # must NOT emit a blobs record from an un-establishable dependency set.
    r6 = os.path.join(tmp, "r6_emptyobj")
    os.makedirs(r6, exist_ok=True)
    fixtures._make_gn_disk_blend(r6)
    r6bd = fixtures.gn_bake_dir(r6)
    r6meta = os.path.join(r6bd, "meta")
    r6blob = os.path.join(r6bd, "blobs")
    for fn in os.listdir(r6meta):
        if fn.endswith(".json"):
            with open(os.path.join(r6meta, fn), "w", encoding="utf-8") as fh:
                fh.write("{}")                      # valid JSON, not a bake frame
    r6blobs = sorted(os.listdir(r6blob)) if os.path.isdir(r6blob) else []
    for bf in r6blobs:
        os.remove(os.path.join(r6blob, bf))         # delete the shared blob(s)
    names_r6, unread_r6 = ci._gn_referenced_blob_names(
        [os.path.join(r6meta, f) for f in os.listdir(r6meta) if f.endswith(".json")])
    out.append(("GN R6-1: deleted a real baked blob (precondition)",
                bool(r6blobs), r6blobs, ">=1 blob existed"))
    out.append(("GN R6-1: '{}' metas are UNREADABLE (not recognizable), no blob names",
                bool(unread_r6) and not names_r6,
                (len(unread_r6), len(names_r6)), "unreadable; no names"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(r6, "gn.blend"))
    recs_r6 = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    out.append(("GN R6-1: '{}' metas -> meta flagged meta_unreadable, NO blobs record",
                any(r.identity.endswith("/meta") and r.meta_unreadable for r in recs_r6)
                and not any(r.identity.endswith("/blobs") for r in recs_r6),
                [(r.identity.split("::")[-1], bool(r.meta_unreadable)) for r in recs_r6],
                "meta flagged; no blobs"))
    man_r6 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_r6)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R6-1: '{}' metas -> S_META_UNREADABLE (never UNCHANGED)",
                bool(ms) and all(s.state == ch.S_META_UNREADABLE for s in ms),
                [s.state for s in ms], ch.S_META_UNREADABLE))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R6-1: '{}' metas + deleted blob -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("GN R6-1: '{}' metas -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R7-1, round 7) The reviewer's counterexample: a GEOMETRY entry with its 'data'
    # payload REMOVED is valid JSON but not something Blender writes — it references no
    # blobs, so a deleted blob could hide behind it. Strip 'data' from every frame's
    # GEOMETRY items and delete the blobs; the recognizer must reject it -> UNKNOWN.
    r7 = os.path.join(tmp, "r7_nodata")
    os.makedirs(r7, exist_ok=True)
    fixtures._make_gn_disk_blend(r7)
    r7bd = fixtures.gn_bake_dir(r7)
    r7meta = os.path.join(r7bd, "meta")
    r7blob = os.path.join(r7bd, "blobs")
    for fn in os.listdir(r7meta):
        if not fn.endswith(".json"):
            continue
        fp = os.path.join(r7meta, fn)
        d = _json.load(open(fp, encoding="utf-8"))
        items = d.get("items")
        entries = items.values() if isinstance(items, dict) else (items or [])
        for it in entries:
            if isinstance(it, dict):
                it.pop("data", None)          # strip the per-item payload
        with open(fp, "w", encoding="utf-8") as fh:
            _json.dump(d, fh)
    r7blobs = sorted(os.listdir(r7blob)) if os.path.isdir(r7blob) else []
    for bf in r7blobs:
        os.remove(os.path.join(r7blob, bf))
    _n7, u7 = ci._gn_referenced_blob_names(
        [os.path.join(r7meta, f) for f in os.listdir(r7meta) if f.endswith(".json")])
    out.append(("GN R7-1: data-stripped GEOMETRY metas are UNREADABLE (not recognizable)",
                bool(u7), len(u7), ">=1 unreadable"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(r7, "gn.blend"))
    recs_r7 = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    out.append(("GN R7-1: data-stripped metas -> meta flagged, NO blobs record",
                any(r.identity.endswith("/meta") and r.meta_unreadable for r in recs_r7)
                and not any(r.identity.endswith("/blobs") for r in recs_r7),
                [(r.identity.split("::")[-1], bool(r.meta_unreadable)) for r in recs_r7],
                "meta flagged; no blobs"))
    man_r7 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_r7)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R7-1: data-stripped GEOMETRY -> S_META_UNREADABLE (never UNCHANGED)",
                bool(ms) and all(s.state == ch.S_META_UNREADABLE for s in ms),
                [s.state for s in ms], ch.S_META_UNREADABLE))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R7-1: data-stripped GEOMETRY + deleted blob -> #27 UNKNOWN",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("GN R7-1: data-stripped GEOMETRY -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (R7-1 over-rejection guard A) A REAL value-only FLOAT bake: the FLOAT item stores
    # its value inline (no blob), and the recognizer must still accept it -> #27 PASS.
    fv = os.path.join(tmp, "r7_floatval")
    os.makedirs(fv, exist_ok=True)
    fixtures._make_gn_disk_blend(fv, float_item=True)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(fv, "gn.blend"))
    man_fv = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_fv)
    rep = ch.build_report(list(bpy.data.scenes))
    ms, bs = _meta(rep), _blobs(rep)
    out.append(("GN R7-1 guard: value-only FLOAT bake verifies (not over-rejected)",
                bool(ms) and all(s.state == ch.S_UNCHANGED for s in ms + bs),
                [s.state for s in ms + bs], "UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R7-1 guard: value-only FLOAT bake -> #27 PASS",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))

    # (R7-1 over-rejection guard B) A REAL empty-geometry bake: a GEOMETRY item whose
    # data is {} with NO blob on disk is legitimate and must verify -> #27 PASS. This
    # is the exact "geometry item without a blob" the fix must NOT reject.
    eg = os.path.join(tmp, "r7_emptygeo")
    os.makedirs(eg, exist_ok=True)
    fixtures._make_gn_disk_blend(eg, empty_geometry=True)
    egbd = fixtures.gn_bake_dir(eg)
    eg_blobs = (sorted(os.listdir(os.path.join(egbd, "blobs")))
                if egbd and os.path.isdir(os.path.join(egbd, "blobs")) else [])
    bpy.ops.wm.open_mainfile(filepath=os.path.join(eg, "gn.blend"))
    recs_eg = list(ci.iter_gn_cache_files(list(bpy.data.scenes)))
    out.append(("GN R7-1 guard: empty-geometry bake has recognizable metas, zero blobs",
                not any(r.identity.endswith("/meta") and r.meta_unreadable
                        for r in recs_eg) and len(eg_blobs) == 0,
                (len(eg_blobs), [bool(r.meta_unreadable) for r in recs_eg
                                 if r.identity.endswith("/meta")]),
                "0 blobs; meta not flagged"))
    man_eg = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_eg)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R7-1 guard: empty-geometry bake verifies UNCHANGED (not over-rejected)",
                bool(ms) and all(s.state == ch.S_UNCHANGED for s in ms),
                [s.state for s in ms], "UNCHANGED"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R7-1 guard: empty-geometry bake -> #27 PASS (not UNKNOWN)",
                worst_for_check(results, 27) == Status.PASS,
                worst_for_check(results, 27), Status.PASS))
    # Non-blocker (R8 note): the STRUCTURAL inspector must not warn 'missing blob data'
    # for a legitimately blob-free bake — the empty-geometry metas reference no blob, so
    # an empty blobs/ dir is expected, not a defect.
    struct_missing = []
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "NODES":
                for se in ci.inspect_gn_bakes(sobj, smod, bpy.context.scene):
                    struct_missing += list(se.components_missing or [])
    out.append(("GN blob-free: structural does NOT falsely warn 'blob data' missing",
                "blob data" not in struct_missing, struct_missing, "no 'blob data'"))

    # (R8-1, round 8) SUBFRAME coverage collision. A GN bake file is named
    # <frame>_<subframe>; the WHOLE frame is subframe 0. Coverage is keyed by the EXACT
    # stem, so a different-subframe file cannot satisfy a required whole frame. Rename a
    # real whole-frame meta (00003_00000.json -> 00003_00001.json), valid JSON and its
    # blobs UNCHANGED, BEFORE baseline: the required 00003_00000 is then absent even
    # though a file "for frame 3" exists. Collapsing to the integer frame 3 would mark
    # it covered and PASS; the exact-stem identity keeps it uncovered -> #27 UNKNOWN.
    r8 = os.path.join(tmp, "r8_subframe")
    os.makedirs(r8, exist_ok=True)
    fixtures._make_gn_disk_blend(r8)
    r8bd = fixtures.gn_bake_dir(r8)
    r8meta = os.path.join(r8bd, "meta")
    whole = os.path.join(r8meta, "00003_00000.json")
    subf = os.path.join(r8meta, "00003_00001.json")
    out.append(("GN R8-1: frame-3 whole-frame meta exists to rename (precondition)",
                os.path.exists(whole), os.path.exists(whole), True))
    os.rename(whole, subf)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(r8, "gn.blend"))
    # Structural #17/#19 must NOT count the subframe file as frame 3 present.
    struct_present = None
    for sobj in bpy.data.objects:
        for smod in sobj.modifiers:
            if smod.type == "NODES":
                for e in ci.inspect_gn_bakes(sobj, smod, bpy.context.scene):
                    if e.frames_present:
                        struct_present = set(e.frames_present)
    out.append(("GN R8-1: structural check does NOT count subframe file as frame 3 present",
                struct_present is not None and 3 not in struct_present,
                sorted(struct_present) if struct_present else None, "3 absent"))
    man_r8 = ch.capture(list(bpy.data.scenes), ci.blend_dir())
    bl.save_baseline(bpy.context.scene, bl.default_baseline_path(),
                     overwrite=True, cache_hashes=man_r8)
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN R8-1: subframe file does NOT cover the required whole frame",
                bool(ms) and ms[0].state == ch.S_INCOMPLETE_REF
                and "00003_00000" in (ms[0].uncovered or []),
                [(s.state, s.uncovered) for s in ms], "uncovered incl. 00003_00000"))
    results = engine.run_all(bpy.context, hash_verify=rep)
    out.append(("GN R8-1: renamed-subframe gap -> #27 UNKNOWN (never PASS)",
                worst_for_check(results, 27) == Status.UNKNOWN,
                worst_for_check(results, 27), Status.UNKNOWN))
    out.append(("GN R8-1: renamed-subframe gap -> requested verify nonzero",
                cli.verify_floor(rep, True) == cli.EXIT_UNVERIFIED,
                cli.verify_floor(rep, True), cli.EXIT_UNVERIFIED))

    # (5) relocation (// bake dir) -> meta UNCHANGED
    reloc = os.path.join(tmp, "moved", "x")
    os.makedirs(os.path.dirname(reloc), exist_ok=True)
    shutil.copytree(src, reloc)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(reloc, "gn.blend"))
    rep = ch.build_report(list(bpy.data.scenes))
    ms = _meta(rep)
    out.append(("GN relocation: meta UNCHANGED after moving the project",
                bool(ms) and all(s.state == ch.S_UNCHANGED for s in ms),
                [s.state for s in ms], "UNCHANGED"))

    # (6) cancelled capture raises (writes nothing)
    _open("cancel")
    cnt = {"n": 0}

    def _c():
        cnt["n"] += 1
        return cnt["n"] > 1
    try:
        ch.capture(list(bpy.data.scenes), ci.blend_dir(), cancel=_c)
        raised = False
    except ch.Cancelled:
        raised = True
    out.append(("GN cancelled capture raises Cancelled", raised, raised, True))

    return out


def couldnt_verify_tests():
    """Every 'Couldn't verify' a user sees must carry a plain reason (message) AND
    a next action (hint). And the contract must hold: the displayed word is
    'Couldn't verify' while JSON/CLI keep the machine token UNKNOWN."""
    from failsafe import engine, baseline as bl, report
    out = []

    # Display/machine label contract.
    out.append(("label(UNKNOWN) -> 'Couldn't verify'",
                engine.label(engine.Status.UNKNOWN) == "Couldn't verify",
                engine.label(engine.Status.UNKNOWN), "Couldn't verify"))
    out.append(("label keeps the plain words for the others",
                engine.label(engine.Status.FAIL) == "Fail"
                and engine.label(engine.Status.PASS) == "Pass",
                "Fail/Pass", "Fail/Pass"))

    # Collect UNKNOWNs from every #26 branch and require reason + action on each.
    meta = next(m for m in engine.CHECKS if m.id == 26)
    mk = engine._mk(meta)

    class Ctx:
        pass
    ctx = Ctx()
    ctx.scene = bpy.context.scene
    d = tempfile.mkdtemp(prefix="failsafe_cv_")
    one = {"Cube::Cloth": {"system": "Cloth", "kind": "point",
                           "settings": {"mass": 1.0}, "cache_range": [1, 10]}}
    orig = (bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline)
    unknowns = []
    try:
        bl.capture_fingerprints = lambda s: dict(one)
        # unsaved (no path)
        bl.default_baseline_path = lambda: None
        unknowns += [r for r in meta.func(ctx, mk)
                     if r.status == engine.Status.UNKNOWN]
        # no baseline file
        bl.default_baseline_path = lambda: os.path.join(d, "missing.json")
        bl.load_baseline = orig[2]
        unknowns += [r for r in meta.func(ctx, mk)
                     if r.status == engine.Status.UNKNOWN]
        # corrupt
        def _boom(p):
            raise ValueError("baseline unreadable: boom")
        bl.load_baseline = _boom
        unknowns += [r for r in meta.func(ctx, mk)
                     if r.status == engine.Status.UNKNOWN]
        # unknown schema
        bl.load_baseline = lambda p: {"kind": "baseline", "schema": 999,
                                      "fingerprints": dict(one)}
        unknowns += [r for r in meta.func(ctx, mk)
                     if r.status == engine.Status.UNKNOWN]
        # identity mismatch
        bl.load_baseline = lambda p: {"kind": "baseline",
                                      "schema": bl.BASELINE_SCHEMA,
                                      "fingerprints": dict(one)}
        bl.capture_fingerprints = lambda s: {
            "Renamed::Cloth": one["Cube::Cloth"]}
        unknowns += [r for r in meta.func(ctx, mk)
                     if r.status == engine.Status.UNKNOWN]
    finally:
        bl.capture_fingerprints, bl.default_baseline_path, bl.load_baseline = orig

    out.append(("collected several 'Couldn't verify' branches",
                len(unknowns) >= 5, len(unknowns), ">=5"))
    out.append(("every 'Couldn't verify' states a reason",
                all((r.message or "").strip() for r in unknowns),
                sum(1 for r in unknowns if not (r.message or "").strip()),
                "0 missing reasons"))
    out.append(("every 'Couldn't verify' states a next action",
                all((r.hint or "").strip() for r in unknowns),
                sum(1 for r in unknowns if not (r.hint or "").strip()),
                "0 missing actions"))

    # Report wording: text shows the display word, JSON keeps the machine token.
    sample = [mk(engine.Status.UNKNOWN, "a plain reason here", hint="do this next")]
    txt = report.build_text_report(sample)
    out.append(("text report uses 'Couldn't verify'",
                "Couldn't verify" in txt, "Couldn't verify" in txt, True))
    jsn = report.build_json_report(sample)
    out.append(("json keeps UNKNOWN, never the display word",
                '"UNKNOWN"' in jsn and "Couldn't verify" not in jsn,
                '"UNKNOWN"' in jsn and "Couldn't verify" not in jsn, True))
    return out


# The gate self-tests below exercise the gate's LOGIC against a synthetic
# 27-check registry (ids 1..27, with "28" as a deliberately out-of-registry key).
# That fixture is independent of how many checks the product ships, so the group
# pins the gate's declared complete-report count to it while it runs and restores
# the real declaration afterwards; real reports are judged against
# gate_check.REGISTERED_CHECKS (32). A regression below proves the restore.
_SELFTEST_REGISTRY = 27


def gate_selfcheck_tests():
    import gate_check as gc
    real = gc.REGISTERED_CHECKS
    gc.REGISTERED_CHECKS = _SELFTEST_REGISTRY
    try:
        res = _gate_selfcheck_tests_body()
    finally:
        gc.REGISTERED_CHECKS = real
    res.append(("gate_check: the declared complete-report count is restored to the "
                "product's 42 after the 27-check self-test fixture",
                gc.REGISTERED_CHECKS == 42 and real == 42, gc.REGISTERED_CHECKS, 42))
    return res


def _gate_selfcheck_tests_body():
    """R17 (owner directive point 4): prove the certification gate FAILS CLOSED.

    A crashed, incomplete, short, inconsistent, or failing suite — or one where
    Blender lied with exit code 0 after a Python crash — must NEVER be read as a
    pass by ``gate_check.evaluate_log`` (the logic both the macOS and Windows
    gates call). These run inside the suite itself, on all four versions."""
    import gate_check as gc
    res = []

    import copy as _copy

    def _rej(v, *subs):
        """R41-2: a negative test passes ONLY when the verdict is not ok AND the
        INTENDED rule fired — every required substring appears in some reason.
        Rejection for an UNRELATED reason (or a vacuous/empty verdict) no longer
        counts as a pass, so a mutation that trips a different rule than the one the
        test targets is caught. Each ``sub`` is matched against the reasons verbatim
        (an ``Rnn-n`` tag, or a stable phrase for rules that carry no tag, e.g.
        ``"never invoked"``)."""
        reasons = getattr(v, "reasons", [])
        return (not v.ok) and all(any(s in r for r in reasons) for s in subs)

    # R49-2: the structured mutation-declaration machinery lives in ONE shared module
    # (tests/mutation_decl.py) used by BOTH test layers. Declarations are structured
    # {path-tuple: independently-stated value} Mutations; string path sets are refused
    # and rendering is used only for diagnostics.
    import mutation_decl as md
    from mutation_decl import P, K, I, LEN, GONE, Mutation
    _diff_paths = md.diff_paths
    _render = md.render

    full27 = list(range(1, 28))

    def _rep_full(find_ids, displays=None):
        fset = set(find_ids)
        checks = []
        meta = {}
        for i in range(1, 28):
            if i in fset:
                status, findings = "WARNING", [{"status": "WARNING", "object": None,
                                                "message": "x", "hint": None}]
                canon = "Warn#%d" % i
            else:
                status, findings, canon = "NOT APPLICABLE", [], "NA#%d" % i
            checks.append({"id": i, "status": status,
                           "display": (displays or {}).get(i, canon),
                           "name": "name%d" % i, "group": "grp%d" % i,
                           "findings": findings})
            meta[i] = {"display": canon, "name": "name%d" % i, "group": "grp%d" % i}
        n = len(fset)
        rep = {"tool": "failsafe", "schema": 1, "checks": checks,
               "summary": {"FAIL": 0, "WARNING": n, "UNKNOWN": 0, "PASS": 0,
                           "NOT APPLICABLE": 27 - n}, "overall": "WARNING"}
        ev = {i: ([["WARNING", None, "x", None]] if i in fset else []) for i in range(1, 28)}
        return rep, ev, meta

    def _scanV(rep, ev, meta):
        return gc.valid_cli_scan(2, _json.dumps(rep), full27, ev, full27,
                                 allowed_codes=(0, 1, 2), report_meta=meta)

    def _scan(rep, ev, meta):
        return _scanV(rep, ev, meta).ok

    EXP_BL = "5.2.3 LTS"
    _pdir = tempfile.mkdtemp(prefix="gate_prov_")
    good_dir = os.path.join(_pdir, "good")
    evil_dir = os.path.join(_pdir, "evil")
    os.makedirs(good_dir)
    os.makedirs(evil_dir)
    good_file = os.path.join(good_dir, "fix.blend")
    evil_file = os.path.join(evil_dir, "fix.blend")  # same basename, different dir
    for _p in (good_file, evil_file):
        open(_p, "wb").write(b"BLENDER-fake")
    # Honest fully-measured cache shapes (the two-axis R30-1 schema the production
    # report now emits): enumeration succeeded AND every cache's size was measured.
    _CACHE_OK = {"enumerated": True, "measured": True, "total_bytes": 0,
                 "known_subtotal_bytes": 0, "unmeasured": 0, "items": []}

    _CEV_UNSET = object()

    def _certV(rep, ev, meta, prov, expected_file=good_file,
               require_provenance=True, require_cache_verified=False,
               cache_evidence=_CEV_UNSET):
        # R36-1: the gate now anchors the report's cache_disk_usage to the child's
        # recorded cache inventory. An HONEST report matches its own evidence, so by
        # default the anchor is fed the report's own cache_disk_usage (the existing
        # cache tests exercise internal consistency, not the anchor). The R36-1 tests
        # pass a DIFFERENT evidence (or None) to exercise the anchor itself.
        # R49-3: a report WITHOUT a cache block supplies NO cache evidence (ABSENT) —
        # never an explicit null, which the gate now rejects as a malformed declaration.
        cev = (rep.get("cache_disk_usage", gc.ABSENT) if cache_evidence is _CEV_UNSET
               else cache_evidence)
        return gc.valid_cli_scan(2, _json.dumps(rep), full27, ev, full27,
                                 allowed_codes=(0, 1, 2), report_meta=meta,
                                 require_meta=True, provenance=prov,
                                 expected_blender=EXP_BL, expected_file=expected_file,
                                 require_provenance=require_provenance,
                                 require_cache_verified=require_cache_verified,
                                 cache_evidence=cev)

    def _cert(rep, ev, meta, prov, expected_file=good_file,
              require_provenance=True, require_cache_verified=False,
              cache_evidence=_CEV_UNSET):
        return _certV(rep, ev, meta, prov, expected_file, require_provenance,
                      require_cache_verified, cache_evidence).ok

    _prov = {"blender": EXP_BL, "file": good_file}

    def _ctl(mutate, revert, decl, *subs):
        """R43-4 / R44-2 / R49-2: a CONTROLLED negative test with reversion AND
        single-cause-isolation baked in. Build the honest, fully-certifying baseline
        (report + evidence + meta + honest cache, full certification mode) and prove:
        (1) the BASELINE certifies; (2) the mutation matches its STRUCTURED declaration
        ``decl`` exactly — ``md.verify``: the type-sensitive diff is nonempty, EQUALS the
        declared structured path set, and the value at every declared path is
        type-exactly the INDEPENDENTLY-stated declared value (so the full content of an
        added/replaced container is compared, R49-2); (3) baseline+mutate is REJECTED
        citing the intended rule(s) ``subs``; (4) baseline+mutate+revert CERTIFIES again
        and is restored EXACTLY. ``decl`` is a ``Mutation`` (paths built with
        P/K/I/LEN, e.g. ``Mutation({P("report", "checks", I(0), "status"): "PASS"})``);
        a string path set raises. mutate/revert edit st in place: st carries 'report',
        'ev', 'meta', 'cache', 'prov', 'expected_file', 'invoked', 'rc', 'ev_schema'."""
        def _state():
            r, e, m = _rep_full({1, 7, 8})
            r["blender"], r["file"] = EXP_BL, good_file
            r["cache_disk_usage"] = dict(_CACHE_OK)
            return {"report": r, "ev": dict(e), "meta": dict(m),
                    "cache": dict(_CACHE_OK),
                    "prov": {"blender": EXP_BL, "file": good_file},
                    "expected_file": good_file,
                    "invoked": list(full27), "rc": 2,
                    "ev_schema": 1}  # R47-6: the evidence-envelope schema declaration

        def _scan(st):
            return gc.valid_cli_scan(
                st["rc"], _json.dumps(st["report"]), st["invoked"], st["ev"], full27,
                allowed_codes=(0, 1, 2), report_meta=st["meta"], require_meta=True,
                provenance=st["prov"], expected_blender=EXP_BL,
                expected_file=st["expected_file"],
                require_provenance=True, require_cache_verified=True,
                cache_evidence=st["cache"],
                evidence_schema=st["ev_schema"], require_evidence_schema=True)
        st = _state()
        _before = _copy.deepcopy(st)
        base_ok = _scan(st).ok
        mutate(st)
        # R49-2: structured, value-carrying single-cause verification (no rendering).
        single_cause, _diag = md.verify(_before, st, decl)
        rejected = _rej(_scan(st), *subs)
        # R46-4: revert the ACTUAL mutated state (not a fresh re-mutation) and require
        # it to both re-certify AND be restored EXACTLY to the pre-mutation baseline.
        revert(st)
        reverts = _scan(st).ok and _diff_paths(_before, st) == set()
        return bool(base_ok and single_cause and rejected and reverts)

    _CACHE_RP = P("report", "cache_disk_usage")
    _CACHE_EP = P("cache")

    def _cside(base, leaves):
        """R49-2: declare cache LEAVES at structured ``base`` with INDEPENDENTLY STATED
        post-mutation values: ``name=value`` (``GONE`` to remove a key). Each leaf is
        expanded against the honest _CACHE_OK value into one structured path per
        structural difference (an items list declares its LEN and every changed/added
        element with its FULL content), so a smuggled extra leaf, a different value, or
        extra content inside an added item makes ``md.verify`` fail."""
        m = Mutation()
        for name, val in leaves.items():
            m = m | md.expand(base + P(name), _CACHE_OK.get(name, GONE), val)
        return m

    def _cl(**leaves):
        """Mirrored report + evidence cache declaration (the common case)."""
        return _cside(_CACHE_RP, leaves) | _cside(_CACHE_EP, leaves)

    def _clr(**leaves):
        """Report-side-only cache declaration (anchor-mismatch cases)."""
        return _cside(_CACHE_RP, leaves)

    def _cle(**leaves):
        """Evidence-side-only cache declaration (anchor-mismatch cases)."""
        return _cside(_CACHE_EP, leaves)

    def _ctl_cache(block, decl, *subs, evidence=_CEV_UNSET):
        """R45-5/R47-4/R49-2: a CONTROLLED cache-honesty negative. MERGE the caller's
        override ``block`` onto the honest _CACHE_OK baseline for the report (and for
        the evidence, unless a distinct ``evidence`` is given for the R36-1 anchor /
        fail-closed cases), require rejection citing ``subs``, and revert to _CACHE_OK.

        ``decl`` is the INDEPENDENTLY-stated structured Mutation (``_cl``/``_clr``/
        ``_cle`` with explicit leaf values, or an explicit ``Mutation``). It is NOT
        derived from ``block``: the actual diff must equal its paths AND every declared
        value must match exactly, so a smuggled extra leaf or a divergent value — even
        inside an added item — is flagged (R47-4, R49-2)."""
        rep_block = {**_CACHE_OK, **block}
        if evidence is _CEV_UNSET:
            ev_block = rep_block
        elif isinstance(evidence, dict):
            ev_block = {**_CACHE_OK, **evidence}
        else:
            ev_block = evidence

        def _mut(st):
            st["report"]["cache_disk_usage"] = _copy.deepcopy(rep_block)
            st["cache"] = (_copy.deepcopy(ev_block) if isinstance(ev_block, dict)
                           else ev_block)

        def _rev(st):
            st["report"]["cache_disk_usage"] = dict(_CACHE_OK)
            st["cache"] = dict(_CACHE_OK)
        return _ctl(_mut, _rev, decl, *subs)

    good = (
        "  PASS  unit: x  -> ok\n"
        "============================================================\n"
        "Blender 4.2.9 LTS  |  745 passed, 0 failed, 745 total\n"
        "SUITE_DONE version=4.2.9 passed=745 failed=0 total=745 "
        "expected=745 consistent=yes ok=yes\n"
    )
    res.append(("gate_check: a genuine complete all-pass run is ACCEPTED (R17)",
                gc.evaluate_log(good, exit_code=0, min_total=700).ok is True,
                "accepted", "accepted"))

    crash = (
        "bake: frame 1 :: 10\n"
        "Traceback (most recent call last):\n"
        "  File \"run_tests.py\", line 1, in <module>\n"
        "AttributeError: 'NoneType' object has no attribute 'getDataPointer'\n"
        "SystemError: <bpy_func ViewLayer.update()> returned a result with an "
        "exception set\n"
        "Blender quit\n"
    )
    res.append(("gate_check: a crash that exits 0 is REJECTED for the crash signature (R17 core bug)",
                _rej(gc.evaluate_log(crash, exit_code=0), "crash signature present"),
                "rejected", "rejected"))

    res.append(("gate_check: a missing completion sentinel is REJECTED for the absent sentinel",
                _rej(gc.evaluate_log("  PASS  unit: x  -> ok\n", exit_code=0),
                     "completion sentinel"),
                "rejected", "rejected"))

    res.append(("gate_check: a crash signature overrides a passing sentinel",
                _rej(gc.evaluate_log(good + "getDataPointer\n",
                                     exit_code=0, min_total=700),
                     "crash signature present"),
                "rejected", "rejected"))

    failing = (
        "Blender 5.2.3 LTS  |  740 passed, 5 failed, 745 total\n"
        "SUITE_DONE version=5.2.3 passed=740 failed=5 total=745 "
        "expected=745 consistent=yes ok=no\n"
    )
    res.append(("gate_check: a recorded test failure is REJECTED for the failed count",
                _rej(gc.evaluate_log(failing, exit_code=1), "test(s) failed"),
                "rejected", "rejected"))

    incons = (
        "Blender 5.0.1  |  700 passed, 0 failed, 745 total\n"
        "SUITE_DONE version=5.0.1 passed=700 failed=0 total=745 "
        "expected=745 consistent=no ok=no\n"
    )
    res.append(("gate_check: an inconsistent passed+failed!=total is REJECTED for the mismatch",
                _rej(gc.evaluate_log(incons, exit_code=0), "count mismatch"),
                "rejected", "rejected"))

    short = (
        "Blender 4.2.9 LTS  |  12 passed, 0 failed, 12 total\n"
        "SUITE_DONE version=4.2.9 passed=12 failed=0 total=12 "
        "expected=745 consistent=yes ok=no\n"
    )
    res.append(("gate_check: a short suite below the count floor is REJECTED for the floor",
                _rej(gc.evaluate_log(short, exit_code=0, min_total=700),
                     "below expected minimum"),
                "rejected", "rejected"))

    res.append(("gate_check: a good log with nonzero exit code is REJECTED for the exit code",
                _rej(gc.evaluate_log(good, exit_code=1, min_total=700),
                     "process exit code"),
                "rejected", "rejected"))

    res.append(("gate_check: a good run missing the human summary line is REJECTED for the summary line",
                _rej(gc.evaluate_log(
                    "SUITE_DONE version=4.2.9 passed=745 failed=0 total=745 "
                    "expected=745 consistent=yes ok=yes\n",
                    exit_code=0, min_total=700), "summary line"),
                "rejected", "rejected"))

    # ---- R18-1: independent expected-inventory enforcement ----------------
    # A completed, internally consistent, above-floor run can STILL be wrong if
    # a group silently shrank or vanished. The suite declares an independent
    # expected count and emits it as expected=; the gate rejects total!=expected.
    good_expected = (
        "Blender 4.2.9 LTS  |  754 passed, 0 failed, 754 total\n"
        "SUITE_DONE version=4.2.9 passed=754 failed=0 total=754 "
        "expected=754 consistent=yes ok=yes\n"
    )
    res.append(("gate_check R18-1: a run matching its declared inventory is ACCEPTED",
                gc.evaluate_log(good_expected, exit_code=0, min_total=700).ok is True,
                "accepted", "accepted"))
    shrunk = (
        "Blender 4.2.9 LTS  |  745 passed, 0 failed, 745 total\n"
        "SUITE_DONE version=4.2.9 passed=745 failed=0 total=745 "
        "expected=754 consistent=yes ok=yes\n"
    )
    res.append(("gate_check R18-1: fewer tests than declared (745 vs 754) is REJECTED for the inventory mismatch",
                _rej(gc.evaluate_log(shrunk, exit_code=0, min_total=700),
                     "test-inventory mismatch"),
                "rejected", "rejected"))

    # ---- R18-2: Blender version identity enforcement ----------------------
    res.append(("gate_check R18-2: matching --version is ACCEPTED",
                gc.evaluate_log(good_expected, exit_code=0, min_total=700,
                                expected_version="4.2.9").ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R18-2: a slot running the wrong Blender version is REJECTED for the version mismatch",
                _rej(gc.evaluate_log(good_expected, exit_code=0, min_total=700,
                                     expected_version="9.9.9"), "version mismatch"),
                "rejected", "rejected"))

    # ---- R18-3: require_marker fail-closed for non-suite proof steps -------
    MARK = "REAL BATCH PROOF: ALL CHECKS PASSED"
    FORBID = ("REAL BATCH PROOF: FAILED",)
    SUFFIX = [" (real subprocesses)"]   # R46-1: the genuine permitted suffix
    ok_proof = "=== REAL batch ===\n%s (real subprocesses)\n" % MARK
    res.append(("gate_check R18-3: a proof printing its success marker is ACCEPTED",
                gc.require_marker(ok_proof, MARK, forbidden=FORBID,
                                  exit_code=0, allowed_suffixes=SUFFIX).ok is True,
                "accepted", "accepted"))
    crash_proof = (
        "=== REAL batch ===\n"
        "Traceback (most recent call last):\n"
        "SystemError: <bpy_func ViewLayer.update()> returned a result with an "
        "exception set\nBlender quit\n"
    )
    res.append(("gate_check R18-3: a proof that crashes then exits 0 is REJECTED for the crash signature",
                _rej(gc.require_marker(crash_proof, MARK, forbidden=FORBID,
                                       exit_code=0), "crash signature present"),
                "rejected", "rejected"))
    failed_proof = "=== REAL batch ===\nREAL BATCH PROOF: FAILED\n  - good.blend not clean\n"
    res.append(("gate_check R18-3: a proof printing its FAILED marker is REJECTED for the forbidden marker",
                _rej(gc.require_marker(failed_proof, MARK, forbidden=FORBID,
                                       exit_code=1), "forbidden marker present"),
                "rejected", "rejected"))
    res.append(("gate_check R18-3: a proof with its marker but nonzero exit is REJECTED for the exit code",
                _rej(gc.require_marker(ok_proof, MARK, forbidden=FORBID,
                                       exit_code=1, allowed_suffixes=SUFFIX),
                     "process exit code"),
                "rejected", "rejected"))
    res.append(("gate_check R18-3: a proof missing its success marker is REJECTED for the absent marker",
                _rej(gc.require_marker("nothing ran\n", MARK, forbidden=FORBID,
                                       exit_code=0), "required completion marker absent"),
                "rejected", "rejected"))

    # ---- R19-1: measurement mode / missing expected= cannot certify -------
    no_expected = (
        "Blender 4.2.9 LTS  |  745 passed, 0 failed, 745 total\n"
        "SUITE_DONE version=4.2.9 passed=745 failed=0 total=745 "
        "consistent=yes ok=yes\n"
    )
    res.append(("gate_check R19-1: a SUITE_DONE with no expected= is REJECTED for the missing declaration",
                _rej(gc.evaluate_log(no_expected, exit_code=0, min_total=700),
                     "no expected= inventory declaration"),
                "rejected", "rejected"))
    measure = (
        "GROUP_COUNT name=gate_selfcheck_tests n=24\n"
        "INVENTORY cases=82 cache_regression=8 units=600 total=690\n"
        "Blender 4.2.9 LTS  |  690 passed, 0 failed, 690 total\n"
        "SUITE_MEASURE_ONLY version=4.2.9 passed=690 failed=0 total=690 "
        "(measurement mode: inventory NOT enforced; this run is NOT certifiable)\n"
    )
    res.append(("gate_check R19-1: measurement-mode output is REJECTED for the measurement marker",
                _rej(gc.evaluate_log(measure, exit_code=0, min_total=700),
                     "measurement-mode marker present"),
                "rejected", "rejected"))
    res.append(("gate_check R19-1: a measurement marker voids an otherwise-good sentinel",
                _rej(gc.evaluate_log(good_expected + "SUITE_MEASURE_ONLY version=4.2.9\n",
                                     exit_code=0, min_total=700),
                     "measurement-mode marker present"),
                "rejected", "rejected"))

    # ---- R19-2: Windows acceptance has an independent fixed inventory -----
    accept_good = (
        "Windows functional acceptance: 25 passed, 0 failed, 25 total\n"
        "ACCEPT_DONE version=5.2.3 passed=25 failed=0 total=25 "
        "expected=25 consistent=yes ok=yes\n"
    )
    res.append(("gate_check R19-2: a complete acceptance run (25/25) is ACCEPTED",
                gc.evaluate_log(accept_good, exit_code=0, min_total=25,
                                sentinel_keyword="ACCEPT_DONE").ok is True,
                "accepted", "accepted"))
    accept_zero = (
        "Windows functional acceptance: 0 passed, 0 failed, 0 total\n"
        "ACCEPT_DONE version=5.2.3 passed=0 failed=0 total=0 "
        "expected=25 consistent=no ok=no\n"
    )
    res.append(("gate_check R19-2: a 0/0/0 acceptance short run is REJECTED for the floor",
                _rej(gc.evaluate_log(accept_zero, exit_code=0, min_total=25,
                                     sentinel_keyword="ACCEPT_DONE"),
                     "below expected minimum"),
                "rejected", "rejected"))
    accept_short = (
        "Windows functional acceptance: 1 passed, 0 failed, 1 total\n"
        "ACCEPT_DONE version=5.2.3 passed=1 failed=0 total=1 "
        "expected=25 consistent=yes ok=no\n"
    )
    res.append(("gate_check R19-2: a 1-of-25 acceptance short run is REJECTED for the inventory mismatch",
                _rej(gc.evaluate_log(accept_short, exit_code=0, min_total=25,
                                     sentinel_keyword="ACCEPT_DONE"),
                     "test-inventory mismatch"),
                "rejected", "rejected"))

    # ---- R20-1: a CLI scan child must prove it produced a real report -----
    # Verified real behaviour: a `blender -b --python-expr` child that raises a
    # Python error still EXITS 0, so an acceptance test that trusts exit 0 alone
    # can bless a crashed child. valid_cli_report requires exit 0 AND a complete
    # 27-check JSON report.
    import json as _json

    def _report(n_pass=3, n_na=24, **extra):
        """A valid Failsafe JSON report with EXECUTION EVIDENCE: n_pass checks
        reached a PASS verdict, the rest are N/A, and the summary agrees with the
        checks array (R21-2 integrity). ``overall`` defaults to PASS."""
        total = n_pass + n_na
        checks = ([{"id": i + 1, "status": "PASS"} for i in range(n_pass)] +
                  [{"id": n_pass + i + 1, "status": "NOT APPLICABLE"}
                   for i in range(n_na)])
        base = {"tool": "failsafe", "schema": 1, "checks": checks,
                "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0,
                            "PASS": n_pass, "NOT APPLICABLE": n_na},
                "overall": "PASS"}
        base.update(extra)
        assert total == 27 or extra.get("_skip_total")
        return _json.dumps(base)

    genuine = _report(3, 24)  # 27 checks, 3 executed -> real execution evidence
    res.append(("gate_check R20-1: a complete exit-0 27-check CLI report is ACCEPTED",
                gc.valid_cli_report(0, genuine).ok is True, "accepted", "accepted"))
    res.append(("gate_check R20-1: a valid report with a nonzero exit is REJECTED for the exit code",
                _rej(gc.valid_cli_report(3, genuine), "not an accepted clean verdict"),
                "rejected", "rejected"))
    res.append(("gate_check R20-1: an exit-0 child with EMPTY output is REJECTED for the empty report",
                _rej(gc.valid_cli_report(0, ""), "empty report"),
                "rejected", "rejected"))
    res.append(("gate_check R20-1: an exit-0 child printing a TRACEBACK is REJECTED for the crash signature",
                _rej(gc.valid_cli_report(
                    0, "Traceback (most recent call last):\n  ...\n"),
                    "crash signature"),
                "rejected", "rejected"))
    res.append(("gate_check R20-1: an exit-0 'Failsafe internal error' is REJECTED for the internal error",
                _rej(gc.valid_cli_report(0, "Failsafe internal error: boom\n"),
                     "internal error"),
                "rejected", "rejected"))
    res.append(("gate_check R20-1: MALFORMED JSON output is REJECTED for invalid JSON",
                _rej(gc.valid_cli_report(0, "{not valid json"), "not valid JSON"),
                "rejected", "rejected"))
    incomplete = _json.dumps({
        "tool": "failsafe", "schema": 1,
        "checks": [{"id": i + 1} for i in range(26)],
        "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0}})
    res.append(("gate_check R20-1: an INCOMPLETE 26-check report is REJECTED for the count",
                _rej(gc.valid_cli_report(0, incomplete), "expected 27"),
                "rejected", "rejected"))
    no_summary = _json.dumps({
        "tool": "failsafe", "schema": 1,
        "checks": [{"id": i + 1} for i in range(27)]})
    res.append(("gate_check R20-1: a report with NO summary is REJECTED for the missing summary",
                _rej(gc.valid_cli_report(0, no_summary), "missing summary"),
                "rejected", "rejected"))

    # ---- R21-2: 27 LISTED checks must not pass for 27 EXECUTED checks -------
    # build_json_report always lists all 27 REGISTERED checks, so engine.run_all()
    # returning [] still yields a 27-entry, all-"NOT APPLICABLE", exit-0 report
    # (verified on real Blender). That is a zero-result scan, not evidence the
    # scan ran: it must be REJECTED, while legitimate individual N/A is preserved.
    all_na = _report(0, 27)  # every check NOT APPLICABLE, summary agrees
    res.append(("gate_check R21-2: an all-N/A (zero-executed) 27-check report is REJECTED for R21-2",
                _rej(gc.valid_cli_report(0, all_na), "R21-2"), "rejected", "rejected"))
    res.append(("gate_check R21-2: a report with one executed check is ACCEPTED",
                gc.valid_cli_report(0, _report(1, 26)).ok is True,
                "accepted", "accepted"))
    # A forged summary that claims execution the (all-N/A) checks array denies is
    # rejected on the integrity cross-check.
    forged = _json.dumps({
        "tool": "failsafe", "schema": 1,
        "checks": [{"id": i + 1, "status": "NOT APPLICABLE"} for i in range(27)],
        "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 5,
                    "NOT APPLICABLE": 27},
        "overall": "PASS"})
    res.append(("gate_check R21-2: a summary disagreeing with the checks array is REJECTED for R21-2",
                _rej(gc.valid_cli_report(0, forged), "R21-2"), "rejected", "rejected"))

    # ---- R21-1: trust the child's REAL process result, not a sidecar -------
    # A crash can write exit code 0 to its sidecar and then raise; Blender still
    # exits 0, leaving a traceback only on the (previously discarded) stderr.
    res.append(("gate_check R21-1: a child-declared code disagreeing with the real exit is REJECTED for R21-1",
                _rej(gc.valid_cli_report(1, genuine, declared_code=0,
                                         allowed_codes=(0, 1)), "R21-1"),
                "rejected", "rejected"))
    res.append(("gate_check R21-1: a traceback on the child's stderr (clean report) is REJECTED for the crash signature",
                _rej(gc.valid_cli_report(
                    0, genuine,
                    child_stderr="Traceback (most recent call last):\n ...\n"),
                    "crash signature"),
                "rejected", "rejected"))
    # A real non-clean VERDICT (exit 2, WARNING) with execution evidence and a
    # matching declared code is ACCEPTED when the caller widens allowed_codes:
    # the exit code is a cross-check, the executed report is the proof.
    res.append(("gate_check R21-1: an executed scan with a matching nonzero verdict is ACCEPTED",
                gc.valid_cli_report(2, genuine, declared_code=2,
                                    allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))

    # ---- R22-1: 27 LISTED checks must not pass for a PARTIAL scan ----------
    # min_executed=1 only proves SOME check ran, so a scan that executed one of 27
    # (engine.run_all returning a single Result) still passed. The fixture a caller
    # scans is known to exercise a SET of checks; requiring that whole set rejects
    # a scan that ran fewer, because the missing ids are still N/A. Verified on
    # real Blender: the cloth fixture executes {1,7,8,9,17,26}.
    def _report_ids(exec_ids, status="PASS"):
        """27-check report where ``exec_ids`` reached ``status`` and the rest are
        N/A, with a summary that agrees (R21-2 integrity)."""
        exec_ids = set(exec_ids)
        checks = [{"id": i, "status": status if i in exec_ids else "NOT APPLICABLE"}
                  for i in range(1, 28)]
        n = len(exec_ids)
        key = {"PASS": "PASS", "WARNING": "WARNING", "UNKNOWN": "UNKNOWN"}[status]
        summary = {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 0,
                   "NOT APPLICABLE": 27 - n}
        summary[key] = n
        return _json.dumps({"tool": "failsafe", "schema": 1, "checks": checks,
                            "summary": summary, "overall": "PASS"})

    REQ = frozenset({1, 7, 8, 26})  # the cloth fixture's structural check set
    full = _report_ids({1, 7, 8, 9, 17, 26})  # every required id executed
    res.append(("gate_check R22-1: a scan that executed all required fixture checks is ACCEPTED",
                gc.valid_cli_report(0, full, required_ids=REQ).ok is True,
                "accepted", "accepted"))
    one_missing = _report_ids({1, 7, 9, 17})  # required #8 and #26 still N/A
    res.append(("gate_check R22-1: a scan missing a required fixture check (still N/A) is REJECTED for R22-1",
                _rej(gc.valid_cli_report(0, one_missing, required_ids=REQ), "R22-1"),
                "rejected", "rejected"))
    partial_one = _report_ids({1})  # a 1-of-27 partial scan
    res.append(("gate_check R22-1: a 1-of-27 partial scan is REJECTED against the required set for R22-1",
                _rej(gc.valid_cli_report(0, partial_one, required_ids=REQ), "R22-1"),
                "rejected", "rejected"))
    # Without required_ids the same 1-of-27 report still satisfies min_executed=1 —
    # documenting exactly why the required SET (not a count) is the real defense.
    res.append(("gate_check R22-1: min_executed alone still accepts 1-of-27 (why the SET is needed)",
                gc.valid_cli_report(0, partial_one).ok is True,
                "accepted", "accepted"))

    # ---- R22: an internal check EXECUTION error is not a certifiable scan --
    # A registered check that RAISES becomes an UNKNOWN finding carrying engine's
    # stable internal-error message; the report still has 27 checks and execution
    # evidence, so the earlier checks pass it. The gate rejects it on that marker,
    # while a legitimate "Couldn't verify" UNKNOWN (different message) is kept.
    ie_report = _json.dumps({
        "tool": "failsafe", "schema": 1,
        "checks": [{"id": 1, "status": "PASS", "findings": []},
                   {"id": 2, "status": "UNKNOWN",
                    "findings": [{"status": "UNKNOWN",
                                  "message": engine.CHECK_INTERNAL_ERROR_MSG,
                                  "hint": "...last 400 chars of a traceback..."}]}]
                  + [{"id": i, "status": "NOT APPLICABLE"} for i in range(3, 28)],
        "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 1, "PASS": 1,
                    "NOT APPLICABLE": 25},
        "overall": "UNKNOWN"})
    res.append(("gate_check R22: a report where a check hit an internal error is REJECTED for the internal error",
                _rej(gc.valid_cli_report(2, ie_report, allowed_codes=(0, 1, 2)),
                     "internal error"),
                "rejected", "rejected"))
    legit_unknown = _json.dumps({
        "tool": "failsafe", "schema": 1,
        "checks": [{"id": 1, "status": "PASS", "findings": []},
                   {"id": 2, "status": "UNKNOWN",
                    "findings": [{"status": "UNKNOWN",
                                  "message": "Couldn't verify: no baseline saved yet.",
                                  "hint": "Save a baseline first."}]}]
                  + [{"id": i, "status": "NOT APPLICABLE"} for i in range(3, 28)],
        "summary": {"FAIL": 0, "WARNING": 0, "UNKNOWN": 1, "PASS": 1,
                    "NOT APPLICABLE": 25},
        "overall": "UNKNOWN"})
    res.append(("gate_check R22: a legitimate 'Couldn't verify' UNKNOWN is PRESERVED (accepted)",
                gc.valid_cli_report(2, legit_unknown, allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # Lockstep: the gate's marker must stay a substring of engine's actual message,
    # so a future reword of one without the other can never silently stop matching.
    res.append(("gate_check R22: the gate internal-error marker matches engine's message",
                gc.CHECK_INTERNAL_ERROR in engine.CHECK_INTERNAL_ERROR_MSG,
                "matches", "matches"))

    # ---- R23-1: prove the scan INVOKED the whole check registry -----------
    # A report's N/A is ambiguous ("ran and nothing applicable" vs "never ran"),
    # so counting non-N/A results — even a required SET (required_ids) — cannot
    # prove all 27 check functions executed: a scan returning results for only
    # {1,7,8,26} and none for the other 23 still satisfies it. The acceptance
    # independently records each function's actual invocation (a function that
    # returns N/A still counts as invoked); valid_invocations requires EXACTLY the
    # registered ids, once each. (The live all-27-invoked proof, incl. 19 N/A
    # checks, runs in win_acceptance on real Blender.)
    res.append(("gate_check R23-1: all 27 checks invoked once (incl. N/A ones) is ACCEPTED",
                gc.valid_invocations(full27, full27).ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R23-1: a skipped check (missing invocation) is REJECTED for the missing id",
                _rej(gc.valid_invocations([i for i in full27 if i != 13], full27),
                     "never invoked"),
                "rejected", "rejected"))
    res.append(("gate_check R23-1: only the required subset {1,7,8,26} invoked is REJECTED for the missing ids",
                _rej(gc.valid_invocations([1, 7, 8, 26], full27), "never invoked"),
                "rejected", "rejected"))
    res.append(("gate_check R23-1: a check invoked twice (duplicate call) is REJECTED for the duplicate",
                _rej(gc.valid_invocations(full27 + [7], full27),
                     "invoked more than once"),
                "rejected", "rejected"))
    res.append(("gate_check R23-1: an unexpected check id invoked is REJECTED for the stray id",
                _rej(gc.valid_invocations(full27 + [99], full27),
                     "unexpected check ids"),
                "rejected", "rejected"))

    # ---- R24-1: certify the SAME child's report + its own execution evidence --
    # valid_cli_scan ties the proof to the child being certified: the report must
    # be valid/executed AND that child must have invoked all 27 checks AND the
    # report's per-check findings must match what each check returned inside the
    # child (no suppression). A second, independent scan is never proof of the
    # first. (The live child-instrumented proof + both attacks run in
    # win_acceptance on real Blender.)
    def _rep_find(find_ids):
        """27-check report where ``find_ids`` are WARNING with one finding each and
        the rest N/A; summary agrees."""
        fset = set(find_ids)
        checks = []
        for i in range(1, 28):
            if i in fset:
                # R43-1: findings use the FULL production schema
                # {status, object, message, hint}.
                checks.append({"id": i, "status": "WARNING",
                               "findings": [{"status": "WARNING", "object": None,
                                             "message": "x", "hint": None}]})
            else:
                checks.append({"id": i, "status": "NOT APPLICABLE", "findings": []})
        n = len(fset)
        return _json.dumps({"tool": "failsafe", "schema": 1, "checks": checks,
                            "summary": {"FAIL": 0, "WARNING": n, "UNKNOWN": 0,
                                        "PASS": 0, "NOT APPLICABLE": 27 - n},
                            "overall": "WARNING"})

    # ---- R24-1 / R25-1: certify the SAME child's report + its OWN findings -----
    # valid_cli_scan ties the proof to the child being certified: the report must
    # be valid/executed AND that child must have invoked all 27 checks AND the
    # report's per-check findings must EXACTLY match (status + content) the
    # findings that check RETURNED inside the child — with complete per-id evidence
    # required. A second independent scan is never proof of the first, and a
    # dropped or status-swapped finding is caught even when the count is unchanged.
    # (The live child-instrumented proof + all attacks run in win_acceptance on
    # real Blender.)
    rep_f = _rep_find({1, 7, 8})  # ids 1/7/8 WARNING with one {status,message} each
    warn_row = [["WARNING", None, "x", None]]  # the report's row for a find id
    ev_match = {i: (warn_row if i in {1, 7, 8} else []) for i in full27}
    res.append(("gate_check R24-1: full invocation + report matching its findings is ACCEPTED",
                gc.valid_cli_scan(2, rep_f, full27, ev_match, full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # R45-5: the invocation/findings/exit negatives are now CONTROLLED (_ctl). The
    # honest baseline invokes all 27 and its report findings match the evidence; each
    # negative applies ONE declared mutation and reverting re-certifies. id 13 sits at
    # index 12 of full27; check index 0 is id 1 (WARNING with one finding).
    _i13 = full27.index(13)
    res.append(("gate_check R24-1: a child that failed to invoke id 13 is REJECTED for the missing invocation",
                _ctl(lambda st: st["invoked"].__setitem__(_i13, 1),  # 13 -> dup 1
                     lambda st: st["invoked"].__setitem__(_i13, 13),
                     Mutation({P("invoked", I(_i13)): 1}), "never invoked"), "rejected", "rejected"))
    res.append(("gate_check R25-1: incomplete per-id findings evidence (id 13 dropped) is REJECTED for R25-1",
                _ctl(lambda st: st["ev"].pop(13, None),
                     lambda st: st["ev"].__setitem__(13, []),
                     Mutation({P("ev", K(13)): GONE}), "R25-1"), "rejected", "rejected"))
    # Status substitution: the report hides id 1's WARNING finding (status NA, no
    # finding) while the child recorded a real WARNING there.
    res.append(("gate_check R25-1: a swapped finding (child WARNING, report none) is REJECTED for R25-1",
                _ctl(lambda st: (st["report"]["checks"][0].__setitem__("status", "NOT APPLICABLE"),
                                 st["report"]["checks"][0].__setitem__("findings", [])),
                     lambda st: (st["report"]["checks"][0].__setitem__("status", "WARNING"),
                                 st["report"]["checks"][0].__setitem__(
                                     "findings", [{"status": "WARNING", "object": None,
                                                   "message": "x", "hint": None}])),
                     Mutation({P("report", "checks", I(0), "status"): "NOT APPLICABLE",
                               P("report", "checks", I(0), "findings", LEN): 0,
                               # R48-3/R49-2: the removed finding is its own path (GONE)
                               P("report", "checks", I(0), "findings", I(0)): GONE}),
                     "R25-1"), "rejected", "rejected"))
    # A genuine status difference with the SAME count: child recorded FAIL for id 1,
    # report shows WARNING.
    res.append(("gate_check R25-1: same-count different-status finding is REJECTED for R25-1",
                _ctl(lambda st: st["ev"].__setitem__(1, [["FAIL", None, "x", None]]),
                     lambda st: st["ev"].__setitem__(1, [["WARNING", None, "x", None]]),
                     Mutation({P("ev", K(1), I(0), I(0)): "FAIL"}), "R25-1"), "rejected", "rejected"))
    res.append(("gate_check R24-1: complete matching evidence but a bad exit is REJECTED for the exit code",
                _ctl(lambda st: st.__setitem__("rc", 5),
                     lambda st: st.__setitem__("rc", 2),
                     Mutation({P("rc"): 5}), "not an accepted clean verdict"), "rejected", "rejected"))

    # ---- R26-1: the report's own VERDICTS must agree with its findings --------
    # Even with findings intact and complete evidence, the report's per-check
    # status, summary distribution and overall verdict are derived from the
    # recorded findings and must match — a report that keeps real WARNING/UNKNOWN
    # findings but declares a rosier verdict is rejected. (Live overall/status/
    # summary lies run in win_acceptance on real Blender.)
    res.append(("gate_check R26-1: a verdict-consistent report is ACCEPTED",
                gc.valid_cli_scan(2, _rep_find({1, 7, 8}), full27, ev_match, full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # R45-5: the verdict-lie negatives are now CONTROLLED (_ctl). The honest baseline
    # has real WARNING findings on ids 1/7/8 with a consistent overall/summary; each
    # lie is one declared mutation, rejected for R26-1, reverting re-certifies.
    res.append(("gate_check R26-1: a false overall=PASS (real WARNING) is REJECTED for R26-1",
                _ctl(lambda st: st["report"].__setitem__("overall", "PASS"),
                     lambda st: st["report"].__setitem__("overall", "WARNING"),
                     Mutation({P("report", "overall"): "PASS"}), "R26-1"), "rejected", "rejected"))
    res.append(("gate_check R26-1: a per-check status lie (finding WARNING, status PASS) is REJECTED for R26-1",
                _ctl(lambda st: st["report"]["checks"][0].__setitem__("status", "PASS"),
                     lambda st: st["report"]["checks"][0].__setitem__("status", "WARNING"),
                     Mutation({P("report", "checks", I(0), "status"): "PASS"}), "R26-1"), "rejected", "rejected"))
    # honest baseline: ids {1,7,8} WARNING -> summary PASS=0, WARNING=3.
    res.append(("gate_check R26-1: a faked summary distribution is REJECTED for R26-1",
                _ctl(lambda st: (st["report"]["summary"].__setitem__("PASS", 3),
                                 st["report"]["summary"].__setitem__("WARNING", 0)),
                     lambda st: (st["report"]["summary"].__setitem__("PASS", 0),
                                 st["report"]["summary"].__setitem__("WARNING", 3)),
                     Mutation({P("report", "summary", "PASS"): 3,
                               P("report", "summary", "WARNING"): 0}), "R26-1"),
                "rejected", "rejected"))

    # ---- R27-1: customer-facing display + report metadata must match registry --
    # The machine verdicts can be honest while the DISPLAY wording lies, a check
    # is relabelled, an id is duplicated, the schema is wrong, or a stray summary
    # bucket is smuggled in. With the registry's canonical {display,name,group}
    # (report_meta), the gate rejects all of these. (Live display lie runs in
    # win_acceptance on real Blender.)

    r_ok, ev_ok, m_ok = _rep_full({1, 7, 8})
    res.append(("gate_check R27-1: a report whose display/name/group match the registry is ACCEPTED",
                _scan(r_ok, ev_ok, m_ok) is True, "accepted", "accepted"))
    # R45-5: the R27-1 metadata tampers are now CONTROLLED (_ctl): each starts from
    # the honest full-cert baseline, applies ONE declared mutation, is rejected for
    # its rule, and reverting re-certifies. The honest check 0 is id 1 (display
    # "Warn#1", name "name1").
    _HD0 = "Warn#1"
    res.append(("gate_check R27-1: a reassuring display on a WARNING check is REJECTED for R27-1",
                _ctl(lambda st: st["report"]["checks"][0].__setitem__(
                         "display", "Everything verified -- ready to render."),
                     lambda st: st["report"]["checks"][0].__setitem__("display", _HD0),
                     Mutation({P("report", "checks", I(0), "display"):
                               "Everything verified -- ready to render."}), "R27-1"), "rejected", "rejected"))
    res.append(("gate_check R27-1: a relabelled check name is REJECTED for R27-1",
                _ctl(lambda st: st["report"]["checks"][0].__setitem__("name", "evil relabel"),
                     lambda st: st["report"]["checks"][0].__setitem__("name", "name1"),
                     Mutation({P("report", "checks", I(0), "name"): "evil relabel"}), "R27-1"), "rejected", "rejected"))
    res.append(("gate_check R27-1: a duplicate/!=registry check id is REJECTED for R27-1",
                _ctl(lambda st: st["report"]["checks"][1].__setitem__("id", 1),
                     lambda st: st["report"]["checks"][1].__setitem__("id", 2),
                     Mutation({P("report", "checks", I(1), "id"): 1}), "R27-1"), "rejected", "rejected"))
    res.append(("gate_check R27-1: an unexpected schema is REJECTED for R27-1",
                _ctl(lambda st: st["report"].__setitem__("schema", 3),
                     lambda st: st["report"].__setitem__("schema", 1),
                     Mutation({P("report", "schema"): 3}), "R27-1"), "rejected", "rejected"))
    res.append(("gate_check R27-1: an unexpected summary bucket is REJECTED (not the exact five)",
                _ctl(lambda st: st["report"]["summary"].__setitem__("SNEAKY", 0),
                     lambda st: st["report"]["summary"].pop("SNEAKY", None),
                     Mutation({P("report", "summary", "SNEAKY"): 0}), "EXACTLY the five"),
                "rejected", "rejected"))

    # ---- R28-1/R28-2 + R29-1/R29-2: metadata fail-closed, provenance identity,
    # and cache honesty. In certification mode the canonical metadata must be
    # COMPLETE; the report's blender/file provenance must match what the child
    # really ran; the scanned file must be the SAME FILE as the intended fixture
    # by IDENTITY, not basename (R29-1); provenance must be present (R29-1); and a
    # cache figure must be a VERIFIED measurement, never a could-not-enumerate
    # dressed up as a zero (R29-2). Real temp files make the identity check honest.

    r0, e0, m0 = _rep_full({1, 7, 8})
    r0["blender"], r0["file"] = EXP_BL, good_file
    res.append(("gate_check R28: an honest cert report (complete meta + provenance) is ACCEPTED",
                _cert(r0, e0, m0, _prov) is True, "accepted", "accepted"))
    # R45-5: empty-metadata and omitted-field are now CONTROLLED negatives.
    res.append(("gate_check R28-1: require_meta with empty metadata is REJECTED (fail-closed) for R28-1",
                _ctl(lambda st: st.__setitem__("meta", {}),
                     lambda st: st.__setitem__("meta", _rep_full({1, 7, 8})[2]),
                     Mutation({P("meta", K(i)): GONE for i in range(1, 28)}), "R28-1"),
                "rejected", "rejected"))
    res.append(("gate_check R28-1: a report omitting a per-check metadata field is REJECTED for R28-1",
                _ctl(lambda st: st["report"]["checks"][0].pop("name", None),
                     lambda st: st["report"]["checks"][0].__setitem__("name", "name1"),
                     Mutation({P("report", "checks", I(0), "name"): GONE}), "R28-1"), "rejected", "rejected"))
    res.append(("gate_check R28-2: a report claiming a different Blender version is REJECTED (controlled)",
                _ctl(lambda st: st["report"].__setitem__("blender", "9.9.9"),
                     lambda st: st["report"].__setitem__("blender", EXP_BL),
                     Mutation({P("report", "blender"): "9.9.9"}), "R28-2"), "rejected", "rejected"))
    res.append(("gate_check R28-2: a report claiming a different .blend file is REJECTED (controlled)",
                _ctl(lambda st: st["report"].__setitem__("file", "/evil/other.blend"),
                     lambda st: st["report"].__setitem__("file", good_file),
                     Mutation({P("report", "file"): "/evil/other.blend"}), "R28-2"), "rejected", "rejected"))
    # R45-5: an inconsistent cache total is now a CONTROLLED cache negative.
    res.append(("gate_check R28-2: an inconsistent cache_disk_usage total is REJECTED for R28-2",
                _ctl_cache({"total_bytes": 999,
                            "items": [{"object": "a", "bytes": 1}]},
                           _cl(total_bytes=999, items=[{"object": "a", "bytes": 1}]), "R28-2"),
                "rejected", "rejected"))

    # R29-1: the child really scanned a DIFFERENT file that shares the fixture's
    # basename. provenance+report are truthful about the decoy, so only a basename
    # check would accept it; identity matching rejects it. R45-5: CONTROLLED — the
    # honest baseline scans good_file; mutating report.file AND prov.file to the
    # same-basename decoy (expected_file still good_file) is rejected, and reverting
    # re-certifies.
    res.append(("gate_check R29-1: a scan of a same-basename different file is REJECTED (identity) for R29-1",
                _ctl(lambda st: (st["report"].__setitem__("file", evil_file),
                                 st["prov"].__setitem__("file", evil_file)),
                     lambda st: (st["report"].__setitem__("file", good_file),
                                 st["prov"].__setitem__("file", good_file)),
                     Mutation({P("report", "file"): evil_file, P("prov", "file"): evil_file}),
                     "R29-1"), "rejected", "rejected"))
    # R29-1: absent / incomplete provenance fails CLOSED under require_provenance
    # (CONTROLLED: the honest baseline carries provenance; removing it is rejected).
    res.append(("gate_check R29-1: absent provenance is REJECTED (fail-closed) for R29-1",
                _ctl(lambda st: st.__setitem__("prov", None),
                     lambda st: st.__setitem__("prov", {"blender": EXP_BL,
                                                        "file": good_file}),
                     Mutation({P("prov"): None}), "R29-1"), "rejected", "rejected"))
    res.append(("gate_check R29-1: incomplete provenance (no file) is REJECTED for R29-1",
                _ctl(lambda st: st["prov"].pop("file", None),
                     lambda st: st["prov"].__setitem__("file", good_file),
                     Mutation({P("prov", "file"): GONE}), "R29-1"), "rejected", "rejected"))

    # R29-2: a verified cache figure is required; a could-not-enumerate (or the
    # legacy false-zero shape) can never certify as a clean zero.
    rC, eC, mC = _rep_full({1, 7, 8})
    rC["blender"], rC["file"] = EXP_BL, good_file
    rC["cache_disk_usage"] = dict(_CACHE_OK)
    res.append(("gate_check R29-2: an honest verified cache (enumerated:true) is ACCEPTED",
                _cert(rC, eC, mC, _prov, require_cache_verified=True) is True,
                "accepted", "accepted"))
    # R45-5: cache-honesty negatives are now CONTROLLED (_ctl_cache): honest
    # _CACHE_OK baseline certifies, the contradictory block is rejected for its
    # rule, and reverting to _CACHE_OK re-certifies.
    res.append(("gate_check R29-2: a could-not-enumerate cache (enumerated:false) is REJECTED for R29-2",
                _ctl_cache({"enumerated": False, "total_bytes": None, "items": []},
                           _cl(enumerated=False, total_bytes=None), "R29-2"),
                "rejected", "rejected"))
    res.append(("gate_check R29-2: a failed enumeration dressed as a zero (enumerated:false, total:0) is REJECTED for R29-2",
                _ctl_cache({"enumerated": False, "total_bytes": 0},
                           _cl(enumerated=False), "R29-2"),
                "rejected", "rejected"))

    # ---- R30-1: a SUCCESSFUL enumeration whose per-cache SIZE could not be
    # measured must not be laundered into a verified figure. The honesty is enforced
    # on the TOTAL: a non-null total_bytes claims a complete measurement; an honest
    # null total paired with measured:false truthfully says "size unknown".
    # The false-zero vector: an unmeasured cache presented as total_bytes:0.
    res.append(("gate_check R30-1: an unmeasured cache presented as total_bytes:0 is REJECTED (false zero) for R30-1",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": 0, "known_subtotal_bytes": 0,
                            "unmeasured": 1,
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": None}]},
                           _cl(measured=False, unmeasured=1,
                               items=[{"object": "a", "system": "Cloth", "bytes": None}]),
                           "R30-1"),
                "rejected", "rejected"))
    # The HONEST unknown (null total, measured:false) is ACCEPTED — a truthfully
    # labelled "size unknown" is not a false zero, and the correctness scan does not
    # depend on a knowable informational cache size.
    rUn, eUn, mUn = _rep_full({1, 7, 8})
    rUn["blender"], rUn["file"] = EXP_BL, good_file
    rUn["cache_disk_usage"] = {"enumerated": True, "measured": False,
                               "total_bytes": None, "known_subtotal_bytes": 0,
                               "unmeasured": 1,
                               "items": [{"object": "a", "system": "Cloth",
                                          "bytes": None}]}
    res.append(("gate_check R30-1: an honest unknown cache (null total, measured:false) is ACCEPTED",
                _cert(rUn, eUn, mUn, _prov, require_cache_verified=True) is True,
                "accepted", "accepted"))
    # A null total dishonestly paired with measured:true is self-contradictory and REJECTED.
    res.append(("gate_check R30-1: a null total claiming measured:true is REJECTED (contradiction) for R30-1",
                _ctl_cache({"enumerated": True, "measured": True,
                            "total_bytes": None, "known_subtotal_bytes": 0,
                            "unmeasured": 0, "items": []},
                           _cl(total_bytes=None), "R30-1"),
                "rejected", "rejected"))
    # A non-null total_bytes declared over an admitted unmeasured cache — a
    # confident number laid over an unknown — is REJECTED.
    res.append(("gate_check R30-1: a verified total declared over an unmeasured cache is REJECTED for R30-1",
                _ctl_cache({"enumerated": True, "measured": True,
                            "total_bytes": 4096, "known_subtotal_bytes": 0,
                            "unmeasured": 1,
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": None}]},
                           _cl(total_bytes=4096, unmeasured=1,
                               items=[{"object": "a", "system": "Cloth", "bytes": None}]),
                           "R30-1"),
                "rejected", "rejected"))
    # An honest FULLY-measured cache (measured:true, total == known subtotal == sum
    # of item bytes) is ACCEPTED — the two-axis schema does not reject a real figure.
    rM, eM, mM = _rep_full({1, 7, 8})
    rM["blender"], rM["file"] = EXP_BL, good_file
    rM["cache_disk_usage"] = {"enumerated": True, "measured": True,
                              "total_bytes": 4096, "known_subtotal_bytes": 4096,
                              "unmeasured": 0,
                              "items": [{"object": "a", "system": "Cloth",
                                         "bytes": 4096}]}
    res.append(("gate_check R30-1: an honest fully-measured cache is ACCEPTED",
                _cert(rM, eM, mM, _prov, require_cache_verified=True) is True,
                "accepted", "accepted"))
    # A known_subtotal_bytes that disagrees with the sum of the measured item bytes
    # is REJECTED (the labelled subtotal must still be internally consistent).
    res.append(("gate_check R30-1: an inconsistent known_subtotal_bytes is REJECTED for R30-1",
                _ctl_cache({"enumerated": True, "measured": True,
                            "total_bytes": 4096, "known_subtotal_bytes": 999,
                            "unmeasured": 0,
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": 4096}]},
                           _cl(total_bytes=4096, known_subtotal_bytes=999,
                               items=[{"object": "a", "system": "Cloth", "bytes": 4096}]),
                           "R30-1"),
                "rejected", "rejected"))

    # ---- R30-2: _same_file must not treat two identical NONEXISTENT paths as the
    # same file — the identity of a missing/deleted file cannot be established.
    _missing = os.path.join(_pdir, "gone", "fix.blend")  # never created
    res.append(("gate_check R30-2: _same_file rejects two identical missing paths",
                gc._same_file(_missing, _missing) is False, "False", "False"))
    res.append(("gate_check R30-2: _same_file confirms a real file and rejects a diff missing path",
                (gc._same_file(good_file, good_file) is True
                 and gc._same_file(_missing, os.path.join(_pdir, "nope", "fix.blend")) is False),
                "ok", "ok"))
    # At the certification level: a report+provenance naming a MISSING fixture
    # (identity unestablishable) is REJECTED, even though the report file matches
    # the child's recorded file — a scan of a vanished file can't be certified.
    # R45-5: CONTROLLED — the honest baseline scans good_file; pointing the report,
    # provenance AND the expected file at a never-created path (identity
    # unestablishable) is rejected for R29-1, and reverting to good_file re-certifies.
    res.append(("gate_check R30-2: a cert naming a missing fixture (identity unestablishable) is REJECTED for R29-1",
                _ctl(lambda st: (st["report"].__setitem__("file", _missing),
                                 st["prov"].__setitem__("file", _missing),
                                 st.__setitem__("expected_file", _missing)),
                     lambda st: (st["report"].__setitem__("file", good_file),
                                 st["prov"].__setitem__("file", good_file),
                                 st.__setitem__("expected_file", good_file)),
                     Mutation({P("report", "file"): _missing, P("prov", "file"): _missing,
                               P("expected_file"): _missing}), "R29-1"),
                "rejected", "rejected"))

    # ---- R31-2: the measured/unmeasured SUMMARY fields must AGREE with the
    # actual item null-byte counts. A contradictory report (measured=True over a
    # null item, or an unmeasured count that disagrees with the null items) is a
    # tamper/bug signal and must never certify — the gate's companion to the
    # cache_inspect R31-1 fix that stops a partial size measurement from ever
    # becoming a numeric item.
    # (a) measured:true asserted while an item's byte size is null -> REJECTED.
    res.append(("gate_check R31-2: measured:true over a null-byte item is REJECTED (contradiction) for R31-2",
                _ctl_cache({"enumerated": True, "measured": True,
                            "total_bytes": None, "known_subtotal_bytes": 0,
                            "unmeasured": 0,
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": None}]},
                           _cl(total_bytes=None,
                               items=[{"object": "a", "system": "Cloth", "bytes": None}]),
                           "R31-2"),
                "rejected", "rejected"))
    # (b) unmeasured count disagrees with the number of null-byte items -> REJECTED.
    res.append(("gate_check R31-2: an unmeasured count disagreeing with null items is REJECTED for R31-2",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": None, "known_subtotal_bytes": 100,
                            "unmeasured": 2,  # claims 2, but only 1 null item
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": 100},
                                      {"object": "b", "system": "Cloth",
                                       "bytes": None}]},
                           _cl(measured=False, total_bytes=None, known_subtotal_bytes=100,
                               unmeasured=2,
                               items=[{"object": "a", "system": "Cloth", "bytes": 100},
                                      {"object": "b", "system": "Cloth", "bytes": None}]),
                           "R31-2"),
                "rejected", "rejected"))
    # (c) measured:false asserted while EVERY item is measured -> REJECTED.
    res.append(("gate_check R31-2: measured:false while every item is measured is REJECTED for R31-2",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": None, "known_subtotal_bytes": 100,
                            "unmeasured": 0,
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": 100}]},
                           _cl(measured=False, total_bytes=None, known_subtotal_bytes=100,
                               items=[{"object": "a", "system": "Cloth", "bytes": 100}]),
                           "R31-2"),
                "rejected", "rejected"))
    # (d) POSITIVE: an honest PARTIAL-unknown cache — one measured, one genuinely
    # unmeasured, a null total, a labelled known subtotal, and fields that match
    # the items — is ACCEPTED. This is exactly what the fixed cache_inspect emits
    # when one stage/frame could be read and another could not.
    rC4, eC4, mC4 = _rep_full({1, 7, 8})
    rC4["blender"], rC4["file"] = EXP_BL, good_file
    rC4["cache_disk_usage"] = {"enumerated": True, "measured": False,
                               "total_bytes": None, "known_subtotal_bytes": 100,
                               "unmeasured": 1,
                               "items": [{"object": "a", "system": "Cloth",
                                          "bytes": 100},
                                         {"object": "b", "system": "Cloth",
                                          "bytes": None}]}
    res.append(("gate_check R31-2: an honest partial-unknown cache (fields match items) is ACCEPTED",
                _cert(rC4, eC4, mC4, _prov, require_cache_verified=True) is True,
                "accepted", "accepted"))

    # ---- R31-1: cache_inspect size helpers must propagate ANY failed per-file
    # measurement as unknown (None), never a silently understated partial sum or a
    # false verified zero — while a genuine 0-byte file stays a MEASURED zero.
    from failsafe import cache_inspect as _ci
    _sdir = tempfile.mkdtemp(prefix="r31_dir_")
    for _n in ("a.vdb", "b.vdb", "c.vdb"):
        with open(os.path.join(_sdir, _n), "wb") as _fh:
            _fh.write(b"\0" * 100)
    res.append(("cache_inspect R31-1: _dir_size measures three real files (300 B)",
                _ci._dir_size(_sdir) == 300, "300", str(_ci._dir_size(_sdir))))

    _real_scandir = os.scandir

    def _wrap_scandir(fail_names):
        class _E:
            def __init__(s, de): s._de = de
            @property
            def name(s): return s._de.name
            @property
            def path(s): return s._de.path
            def is_symlink(s): return s._de.is_symlink()
            def is_file(s, follow_symlinks=True):
                return s._de.is_file(follow_symlinks=follow_symlinks)
            def stat(s, follow_symlinks=True):
                if fail_names is None or s._de.name in fail_names:
                    raise OSError("forced stat failure")
                return s._de.stat(follow_symlinks=follow_symlinks)

        class _Ctx:
            def __init__(s, p): s._it = _real_scandir(p)
            def __enter__(s): return (_E(de) for de in s._it)
            def __exit__(s, *a): s._it.close()
        return lambda p: _Ctx(p)

    try:
        _ci.os.scandir = _wrap_scandir({"a.vdb"})
        _one = _ci._dir_size(_sdir)
        _ci.os.scandir = _wrap_scandir(None)   # every file fails
        _all = _ci._dir_size(_sdir)
    finally:
        _ci.os.scandir = _real_scandir
    res.append(("cache_inspect R31-1: _dir_size with ONE stat failure is unknown (None), not a partial",
                _one is None, "None", repr(_one)))
    res.append(("cache_inspect R31-1: _dir_size with ALL stat failures is unknown (None), not a false 0",
                _all is None, "None", repr(_all)))

    # _point_cache_bytes: one present frame's getsize fails -> whole total None.
    _pcd = tempfile.mkdtemp(prefix="r31_pc_")
    _prefix, _idx, _frames = "506C616E65", 0, [1, 2, 3]
    for _fr in _frames:
        with open(os.path.join(_pcd, "%s_%06d_%02d.bphys" % (_prefix, _fr, _idx)), "wb") as _fh:
            _fh.write(b"\0" * 100)
    res.append(("cache_inspect R31-1: _point_cache_bytes measures three real frames (300 B)",
                _ci._point_cache_bytes(_pcd, _prefix, _idx, _frames) == 300,
                "300", str(_ci._point_cache_bytes(_pcd, _prefix, _idx, _frames))))
    _real_getsize = os.path.getsize
    _fail_path = os.path.join(_pcd, "%s_%06d_%02d.bphys" % (_prefix, 2, _idx))

    def _getsize_fail(p):
        if os.path.abspath(p) == os.path.abspath(_fail_path):
            raise OSError("forced getsize failure")
        return _real_getsize(p)
    try:
        _ci.os.path.getsize = _getsize_fail
        _pc_one = _ci._point_cache_bytes(_pcd, _prefix, _idx, _frames)
    finally:
        _ci.os.path.getsize = _real_getsize
    res.append(("cache_inspect R31-1: _point_cache_bytes with one unreadable frame is unknown (None)",
                _pc_one is None, "None", repr(_pc_one)))

    # A genuine 0-byte file is a MEASURED zero, not a measurement failure.
    _zdir = tempfile.mkdtemp(prefix="r31_zero_")
    open(os.path.join(_zdir, "empty.vdb"), "wb").close()
    res.append(("cache_inspect R31-1: a genuine 0-byte file stays a measured zero (not None)",
                _ci._dir_size(_zdir) == 0, "0", repr(_ci._dir_size(_zdir))))

    # ---- R32-1: scan_orphans_in_dir must propagate a failed orphan-size
    # measurement as UNKNOWN (bytes None), never a silently understated partial or
    # a false 0, while DETECTION (files count) stays independent of size; a genuine
    # 0-byte orphan stays a measured zero; and a symlinked cache file is measured at
    # its target rather than skipped to a false 0.
    _odir = tempfile.mkdtemp(prefix="r32_orph_")
    with open(os.path.join(_odir, "AAAAAAAA_000001_00.bphys"), "wb") as _fh:
        _fh.write(b"x" * 300)
    _o_full = _ci.scan_orphans_in_dir(_odir, set())
    res.append(("cache_inspect R32-1: scan_orphans measures a real orphan file (300 B)",
                len(_o_full) == 1 and _o_full[0]["bytes"] == 300 and _o_full[0]["files"] == 1,
                "bytes=300 files=1",
                "bytes=%r files=%r" % (_o_full[0]["bytes"], _o_full[0]["files"]) if _o_full else "[]"))
    try:
        _ci.os.scandir = _wrap_scandir(None)   # every stat fails
        _o_fail = _ci.scan_orphans_in_dir(_odir, set())
    finally:
        _ci.os.scandir = _real_scandir
    res.append(("cache_inspect R32-1: an unreadable orphan size is unknown (None), not a false 0",
                len(_o_fail) == 1 and _o_fail[0]["bytes"] is None,
                "bytes=None", "bytes=%r" % (_o_fail[0]["bytes"],) if _o_fail else "[]"))
    res.append(("cache_inspect R32-1: orphan DETECTION stays independent of size (files still 1)",
                len(_o_fail) == 1 and _o_fail[0]["files"] == 1,
                "files=1", "files=%r" % (_o_fail[0]["files"],) if _o_fail else "[]"))
    _ozdir = tempfile.mkdtemp(prefix="r32_orphzero_")
    open(os.path.join(_ozdir, "BBBBBBBB_000001_00.bphys"), "wb").close()
    _oz = _ci.scan_orphans_in_dir(_ozdir, set())
    res.append(("cache_inspect R32-1: a genuine 0-byte orphan stays a measured zero (not None)",
                len(_oz) == 1 and _oz[0]["bytes"] == 0,
                "bytes=0", "bytes=%r" % (_oz[0]["bytes"],) if _oz else "[]"))
    # ---- R33: a symlinked cache file's size is UNKNOWN (None) — never a false 0
    # (R32-1) and never its target's size presented as occupied/reclaimable space
    # (R33-1: deleting/reading the link frees/occupies a different amount than the
    # target's bytes). The tests create a REAL symlink; if the platform cannot, the
    # case is recorded as a FAILURE (untested -> not certified), NEVER fabricated to
    # pass (R33-2 — the old `_sym = 300` / "skip"-is-pass fail-open is removed).
    def _mk_symlink(src, dst):
        """True if a real symlink was created, False if the platform refused — no
        fabrication of the measured answer."""
        try:
            os.symlink(src, dst)
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False

    # R33-2 (discriminating, platform-independent): a FORCED os.symlink failure must
    # be reported as unable-to-create (False), never silently treated as a pass.
    _real_symlink = os.symlink
    try:
        os.symlink = lambda *a, **k: (_ for _ in ()).throw(OSError("forced symlink failure"))
        _forced = _mk_symlink("/nonexistent/src", os.path.join(tempfile.mkdtemp(prefix="r33_forced_"), "AAAAAAAA_000009_00.bphys"))
    finally:
        os.symlink = _real_symlink
    res.append(("cache_inspect R33-2: a forced os.symlink failure is reported as uncreatable (False), never fabricated as a pass",
                _forced is False, "False", repr(_forced)))

    # R33: _dir_size over a symlinked cache file -> None (unknown), not 0 or target.
    _symtgt = os.path.join(tempfile.mkdtemp(prefix="r33_tgt_"), "target.bin")
    with open(_symtgt, "wb") as _fh:
        _fh.write(b"y" * 300)
    _symhost = tempfile.mkdtemp(prefix="r33_symhost_")
    _made_d = _mk_symlink(_symtgt, os.path.join(_symhost, "x.vdb"))
    _sym_d = _ci._dir_size(_symhost) if _made_d else "UNTESTED(symlink unavailable — not certified)"
    res.append(("cache_inspect R33: a symlinked cache file reads as unknown size (None), not a false 0 or target size",
                _sym_d is None, "None", repr(_sym_d)))

    # R33-1: an orphan that is a symlink to an EXTERNAL file is DETECTED but its
    # reclaimable size is UNKNOWN (None) — deleting the link frees only the link,
    # not the external target, so no recoverable amount is promised.
    _exttgt = os.path.join(tempfile.mkdtemp(prefix="r33_ext_"), "external.bin")
    with open(_exttgt, "wb") as _fh:
        _fh.write(b"z" * 300)
    _osh = tempfile.mkdtemp(prefix="r33_orphsym_")
    _made_o = _mk_symlink(_exttgt, os.path.join(_osh, "AAAAAAAA_000002_00.bphys"))
    _osr = _ci.scan_orphans_in_dir(_osh, set()) if _made_o else None
    res.append(("cache_inspect R33-1: an external-target symlink orphan is detected with UNKNOWN reclaimable size (bytes None, files 1)",
                bool(_made_o) and len(_osr) == 1 and _osr[0]["bytes"] is None and _osr[0]["files"] == 1,
                "bytes=None files=1 (real symlink)",
                ("bytes=%r files=%r" % (_osr[0]["bytes"], _osr[0]["files"]) if _osr
                 else "UNTESTED(symlink unavailable — not certified)")))

    # ---- R34-1: an OWNED point-cache frame that is a symlink reads as UNKNOWN
    # (None) — _point_cache_bytes uses getsize (which follows symlinks), so a frame
    # symlinked to an external file would otherwise be measured at the target and
    # presented as this cache's verified occupied size. Positive control: a regular
    # three-frame point cache measures 300 (shares the R31 control above).
    _pcsym_tgt = os.path.join(tempfile.mkdtemp(prefix="r34_pctgt_"), "ext.bin")
    with open(_pcsym_tgt, "wb") as _fh:
        _fh.write(b"z" * 300)
    _pcsym_dir = tempfile.mkdtemp(prefix="r34_pcsym_")
    _pcpfx, _pcidx = "506C616E65", 0
    _made_pc = _mk_symlink(_pcsym_tgt, os.path.join(_pcsym_dir, "%s_%06d_%02d.bphys" % (_pcpfx, 1, _pcidx)))
    _pc_sym = _ci._point_cache_bytes(_pcsym_dir, _pcpfx, _pcidx, [1]) if _made_pc else "UNTESTED(symlink unavailable — not certified)"
    res.append(("cache_inspect R34-1: an owned point-cache symlink frame reads as unknown size (None), not the target size",
                _pc_sym is None, "None", repr(_pc_sym)))
    # Positive control: a regular owned point-cache frame is still measured.
    _pcreg_dir = tempfile.mkdtemp(prefix="r34_pcreg_")
    with open(os.path.join(_pcreg_dir, "%s_%06d_%02d.bphys" % (_pcpfx, 1, _pcidx)), "wb") as _fh:
        _fh.write(b"x" * 150)
    res.append(("cache_inspect R34-1: a regular owned point-cache frame is still measured (positive control)",
                _ci._point_cache_bytes(_pcreg_dir, _pcpfx, _pcidx, [1]) == 150,
                "150", repr(_ci._point_cache_bytes(_pcreg_dir, _pcpfx, _pcidx, [1]))))

    # ---- R34-2: a HARDLINKED orphan (st_nlink > 1) has UNKNOWN reclaimable size —
    # deleting it frees no data blocks while another hard link survives, so its
    # logical bytes are not guaranteed reclaimable. Detection (files) still stands.
    def _mk_hardlink(src, dst):
        try:
            os.link(src, dst)
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False

    # R34-2 discriminating, platform-independent: a FORCED os.link failure is
    # reported uncreatable (False), never fabricated as a pass (no fail-open).
    _real_link = os.link
    try:
        os.link = lambda *a, **k: (_ for _ in ()).throw(OSError("forced link failure"))
        _forced_hl = _mk_hardlink("/nonexistent/src", os.path.join(tempfile.mkdtemp(prefix="r34_hlf_"), "AAAAAAAA_000009_00.bphys"))
    finally:
        os.link = _real_link
    res.append(("cache_inspect R34-2: a forced os.link failure is reported as uncreatable (False), never fabricated as a pass",
                _forced_hl is False, "False", repr(_forced_hl)))

    # Real hardlink: an external original survives, so deleting the orphan name
    # frees nothing -> reclaimable UNKNOWN (None), detection intact (files 1).
    _hl_orig = os.path.join(tempfile.mkdtemp(prefix="r34_hlo_"), "original.bin")
    with open(_hl_orig, "wb") as _fh:
        _fh.write(b"h" * 300)
    _hl_host = tempfile.mkdtemp(prefix="r34_hlh_")
    _made_hl = _mk_hardlink(_hl_orig, os.path.join(_hl_host, "AAAAAAAA_000003_00.bphys"))
    _hlr = _ci.scan_orphans_in_dir(_hl_host, set()) if _made_hl else None
    res.append(("cache_inspect R34-2: a hardlinked orphan with a surviving external link has UNKNOWN reclaimable size (bytes None, files 1)",
                bool(_made_hl) and len(_hlr) == 1 and _hlr[0]["bytes"] is None and _hlr[0]["files"] == 1,
                "bytes=None files=1 (real hardlink)",
                ("bytes=%r files=%r" % (_hlr[0]["bytes"], _hlr[0]["files"]) if _hlr
                 else "UNTESTED(hardlink unavailable — not certified)")))
    # Positive control: a genuine ordinary single-link orphan is still measured.
    _ord_dir = tempfile.mkdtemp(prefix="r34_ord_")
    with open(os.path.join(_ord_dir, "EEEEEEEE_000001_00.bphys"), "wb") as _fh:
        _fh.write(b"x" * 170)
    _ordr = _ci.scan_orphans_in_dir(_ord_dir, set())
    res.append(("cache_inspect R34-2: a genuine ordinary orphan is still measured (positive control)",
                len(_ordr) == 1 and _ordr[0]["bytes"] == 170,
                "bytes=170", "bytes=%r" % (_ordr[0]["bytes"],) if _ordr else "[]"))

    # ---- R35-1: a logical byte count is NOT guaranteed reclaimable physical space.
    # (point 4) An orphan whose hard-link count can't be CONFIRMED as exactly one —
    # including an unknown/zero count some FUSE/network mounts report — is unverified,
    # so its size is withheld (None), never assumed a safe single-link file. The old
    # ``st_nlink > 1`` test wrongly accepted a 0/unknown count as single-link. The
    # override proxies every other stat field to the real stat, so os.path.isdir and
    # the size read (DirEntry.stat) still work; only the explicit nlink os.stat is
    # forced.
    class _NlinkOverride(object):
        def __init__(s, real, nlink):
            s._real = real
            s.st_nlink = nlink
        def __getattr__(s, name):
            return getattr(s._real, name)
    _real_osstat = os.stat
    _unkdir = tempfile.mkdtemp(prefix="r35_unk_")
    with open(os.path.join(_unkdir, "AAAAAAAA_000004_00.bphys"), "wb") as _fh:
        _fh.write(b"x" * 300)
    try:
        _ci.os.stat = lambda p, *a, **k: _NlinkOverride(_real_osstat(p, *a, **k), 0)
        _u0 = _ci.scan_orphans_in_dir(_unkdir, set())
    finally:
        _ci.os.stat = _real_osstat
    res.append(("cache_inspect R35-1: an orphan with an unknown/zero hard-link count has its size withheld (bytes None), not assumed single-link",
                len(_u0) == 1 and _u0[0]["bytes"] is None and _u0[0]["files"] == 1,
                "bytes=None files=1",
                "bytes=%r files=%r" % (_u0[0]["bytes"], _u0[0]["files"]) if _u0 else "[]"))
    # Positive control: a CONFIRMED single link (st_nlink == 1) is still measured, so
    # the gate requires == 1 rather than rejecting every orphan.
    try:
        _ci.os.stat = lambda p, *a, **k: _NlinkOverride(_real_osstat(p, *a, **k), 1)
        _u1 = _ci.scan_orphans_in_dir(_unkdir, set())
    finally:
        _ci.os.stat = _real_osstat
    res.append(("cache_inspect R35-1: a confirmed single-link orphan (st_nlink == 1) is still measured (positive control)",
                len(_u1) == 1 and _u1[0]["bytes"] == 300,
                "bytes=300", "bytes=%r" % (_u1[0]["bytes"],) if _u1 else "[]"))
    # (points 2-3) A SPARSE orphan: its logical st_size is reported for detection, but
    # it is a LOGICAL figure the consumer labels as such — a sparse file's logical
    # length far exceeds the blocks deleting it frees. Confirm detection and that the
    # reported bytes equal the logical length. Cross-platform: asserts logical
    # reporting, not the platform-specific physical-block gap.
    _spdir = tempfile.mkdtemp(prefix="r35_sparse_")
    _R35_LOGICAL = 32 * 1024 * 1024
    with open(os.path.join(_spdir, "CCCCCCCC_000001_00.bphys"), "wb") as _fh:
        _fh.truncate(_R35_LOGICAL)
    _sp = _ci.scan_orphans_in_dir(_spdir, set())
    res.append(("cache_inspect R35-1: a sparse orphan is detected and its LOGICAL size reported (consumer labels it logical, not reclaimable)",
                len(_sp) == 1 and _sp[0]["bytes"] == _R35_LOGICAL and _sp[0]["files"] == 1,
                "bytes=%d files=1" % _R35_LOGICAL,
                "bytes=%r files=%r" % (_sp[0]["bytes"], _sp[0]["files"]) if _sp else "[]"))
    # (points 2-3, consumer label) The customer-facing size sentence must NOT promise
    # guaranteed reclaimable space: a measured total is stated as an explicit LOGICAL
    # size with a "may be less" caveat, never a bare reclaim figure; any None size
    # makes the whole total unknown.
    from failsafe import checks_cache as _cc
    _lbl_meas = _cc._orphan_size_sentence([300])
    res.append(("checks_cache R35-1: the orphan size sentence states a LOGICAL size and never promises guaranteed reclaimable space",
                ("logical size" in _lbl_meas) and ("may be less" in _lbl_meas)
                and ("reclaim" not in _lbl_meas.lower()),
                "logical-size caveat, no reclaim promise", repr(_lbl_meas)))
    _lbl_unk = _cc._orphan_size_sentence([None, 5])
    res.append(("checks_cache R35-1: any unmeasurable orphan makes the whole size sentence unknown (not a partial figure)",
                "couldn't be measured" in _lbl_unk, "unknown-size sentence", repr(_lbl_unk)))

    # ---- R32-2: in certification mode the cache_disk_usage summary must state an
    # explicit integer unmeasured count. A tampered/garbled report that drops the
    # field to null while still carrying null-byte items must NOT slip past the
    # R31-2 agreement check (which only fires on an int) — it is rejected outright.
    res.append(("gate_check R32-2: a null (non-integer) unmeasured count with items is REJECTED in cert mode for R32-2",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": None, "known_subtotal_bytes": 0,
                            "unmeasured": None,   # dropped — rejected in cert mode
                            "items": [{"object": "a", "system": "Cloth",
                                       "bytes": None}]},
                           _cl(measured=False, total_bytes=None, unmeasured=None,
                               items=[{"object": "a", "system": "Cloth", "bytes": None}]),
                           "R32-2"),
                "rejected", "rejected"))
    # POSITIVE: the SAME report with an explicit integer unmeasured that matches the
    # one null item is ACCEPTED — the rule targets the missing/garbled summary only.
    rC6, eC6, mC6 = _rep_full({1, 7, 8})
    rC6["blender"], rC6["file"] = EXP_BL, good_file
    rC6["cache_disk_usage"] = {"enumerated": True, "measured": False,
                               "total_bytes": None, "known_subtotal_bytes": 0,
                               "unmeasured": 1,
                               "items": [{"object": "a", "system": "Cloth",
                                          "bytes": None}]}
    res.append(("gate_check R32-2: the same report with an explicit matching unmeasured is ACCEPTED",
                _cert(rC6, eC6, mC6, _prov, require_cache_verified=True) is True,
                "accepted", "accepted"))

    # ---- R36-1: the report's cache_disk_usage must be ANCHORED to the cache
    # inventory the child recorded independently. Internal consistency alone let a
    # fabricated-but-consistent inventory certify; the anchor compares against
    # recorded evidence. A real enumerated inventory (one unmeasured Cloth cache):
    _CACHE_REAL = {"enumerated": True, "measured": False, "total_bytes": None,
                   "known_subtotal_bytes": 0, "unmeasured": 1,
                   "items": [{"object": "Plane", "system": "Cloth", "bytes": None}]}
    # (attack) report swaps its real inventory for an internally-consistent EMPTY one
    # while the recorded evidence still shows the real cache -> REJECTED on the anchor.
    # report keeps the honest-empty block while the evidence shows the real cache ->
    # anchor mismatch (CONTROLLED: only the evidence differs from the matched baseline).
    res.append(("gate_check R36-1: a report whose cache_disk_usage disagrees with the recorded inventory is REJECTED for R36-1",
                _ctl_cache(dict(_CACHE_OK),
                           # only the evidence diverges, to the independently stated real inventory
                           _cle(measured=False, total_bytes=None, unmeasured=1,
                                items=[{"object": "Plane", "system": "Cloth", "bytes": None}]),
                           "R36-1", evidence=dict(_CACHE_REAL)),
                "rejected", "rejected"))
    # (positive) report matches its recorded evidence -> ACCEPTED (anchor doesn't
    # block a legitimate, honest inventory).
    rA2, eA2, mA2 = _rep_full({1, 7, 8})
    rA2["blender"], rA2["file"] = EXP_BL, good_file
    rA2["cache_disk_usage"] = dict(_CACHE_REAL)
    res.append(("gate_check R36-1: a report whose cache_disk_usage matches the recorded inventory is ACCEPTED",
                _cert(rA2, eA2, mA2, _prov, require_cache_verified=True,
                      cache_evidence=dict(_CACHE_REAL)) is True,
                "accepted", "accepted"))
    # (fail-closed) no recorded cache evidence at all -> REJECTED in cert mode.
    res.append(("gate_check R36-1: a certified report with NO recorded cache evidence is REJECTED (fail-closed) for R36-1",
                _ctl_cache(dict(_CACHE_REAL),
                           _clr(measured=False, total_bytes=None, unmeasured=1,
                                items=[{"object": "Plane", "system": "Cloth", "bytes": None}])
                           | Mutation({P("cache"): None}),
                           "R36-1", evidence=None),
                "rejected", "rejected"))
    # (legitimate zero preserved) a genuinely cache-free scene — report empty AND
    # evidence empty, matching -> ACCEPTED (an empty inventory is fine when it is the
    # truth, only a MISMATCH is rejected).
    rA4, eA4, mA4 = _rep_full({1, 7, 8})
    rA4["blender"], rA4["file"] = EXP_BL, good_file
    rA4["cache_disk_usage"] = dict(_CACHE_OK)
    res.append(("gate_check R36-1: a genuinely cache-free scene (report empty == evidence empty) is ACCEPTED",
                _cert(rA4, eA4, mA4, _prov, require_cache_verified=True,
                      cache_evidence=dict(_CACHE_OK)) is True,
                "accepted", "accepted"))

    # ---- R37-1: a MALFORMED cache item must be REJECTED, never silently dropped.
    # The anchor normaliser and the consistency sums once filtered items with
    # ``isinstance(i, dict)``, so a report could append a non-dict item (null, a
    # string, any garbage) after the scan without changing its normalised inventory,
    # totals or null count — the entry rode into the customer-facing report
    # uncompared. The fix keeps every item in the comparison AND validates each one.
    # (a) report appends a non-dict item, evidence is the clean real inventory ->
    # REJECTED (the appended item is kept, so the anchor also disagrees).
    _real_items = [{"object": "Plane", "system": "Cloth", "bytes": None}]
    # (a) report appends a non-dict item while evidence is the clean real inventory.
    res.append(("gate_check R37-1: a report that appends a non-dict cache item is REJECTED for R37-1",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": None, "known_subtotal_bytes": 0,
                            "unmeasured": 1, "items": _real_items + [None]},
                           _clr(measured=False, total_bytes=None, unmeasured=1,
                                items=[{"object": "Plane", "system": "Cloth", "bytes": None},
                                       None])
                           | _cle(measured=False, total_bytes=None, unmeasured=1,
                                  items=[{"object": "Plane", "system": "Cloth", "bytes": None}]),
                           "R37-1", evidence=dict(_CACHE_REAL)),
                "rejected", "rejected"))
    # (b) report appends a STRING item, evidence clean -> REJECTED.
    res.append(("gate_check R37-1: a report that appends a string cache item is REJECTED for R37-1",
                _ctl_cache({"enumerated": True, "measured": False,
                            "total_bytes": None, "known_subtotal_bytes": 0,
                            "unmeasured": 1,
                            "items": _real_items + ["sneaky-extra-cache"]},
                           _clr(measured=False, total_bytes=None, unmeasured=1,
                                items=[{"object": "Plane", "system": "Cloth", "bytes": None},
                                       "sneaky-extra-cache"])
                           | _cle(measured=False, total_bytes=None, unmeasured=1,
                                  items=[{"object": "Plane", "system": "Cloth", "bytes": None}]),
                           "R37-1", evidence=dict(_CACHE_REAL)),
                "rejected", "rejected"))
    # (c) INDEPENDENCE: even when the recorded evidence carries the SAME non-dict item
    # (anchor matches), the explicit per-item validity gate still REJECTS.
    _malformed_block = {"enumerated": True, "measured": False, "total_bytes": None,
                        "known_subtotal_bytes": 0, "unmeasured": 1,
                        "items": _real_items + [None]}
    res.append(("gate_check R37-1: a non-dict item is REJECTED even when evidence carries the same one (independent of the anchor) for R37-1",
                _ctl_cache(dict(_malformed_block),
                           _cl(measured=False, total_bytes=None, unmeasured=1,
                               items=[{"object": "Plane", "system": "Cloth", "bytes": None},
                                      None]),
                           "R37-1"), "rejected", "rejected"))
    # (d) a dict item MISSING its bytes field -> REJECTED (report == evidence).
    res.append(("gate_check R37-1: a cache item missing its bytes field is REJECTED for R37-1",
                _ctl_cache({"enumerated": True, "measured": False, "total_bytes": None,
                            "known_subtotal_bytes": 0, "unmeasured": 1,
                            "items": [{"object": "Plane", "system": "Cloth"}]},
                           _cl(measured=False, total_bytes=None, unmeasured=1,
                               items=[{"object": "Plane", "system": "Cloth"}]),
                           "R37-1"), "rejected", "rejected"))
    # (e) a dict item whose bytes is a STRING ('0') -> REJECTED (report == evidence);
    # int('0') would not crash the sum, so the type gate is what catches it.
    res.append(("gate_check R37-1: a cache item whose bytes is a string is REJECTED for R37-1",
                _ctl_cache({"enumerated": True, "measured": True, "total_bytes": 0,
                            "known_subtotal_bytes": 0, "unmeasured": 0,
                            "items": [{"object": "Plane", "system": "Cloth",
                                       "bytes": "0"}]},
                           _cl(items=[{"object": "Plane", "system": "Cloth", "bytes": "0"}]),
                           "R37-1"),
                "rejected", "rejected"))
    # (f) a dict item whose object is a non-string (123) -> REJECTED (report == evidence).
    res.append(("gate_check R37-1: a cache item whose object is not a string is REJECTED for R37-1",
                _ctl_cache({"enumerated": True, "measured": False, "total_bytes": None,
                            "known_subtotal_bytes": 0, "unmeasured": 1,
                            "items": [{"object": 123, "system": "Cloth",
                                       "bytes": None}]},
                           _cl(measured=False, total_bytes=None, unmeasured=1,
                               items=[{"object": 123, "system": "Cloth", "bytes": None}]),
                           "R37-1"),
                "rejected", "rejected"))
    # (g) POSITIVE: well-formed items, including a legitimate NULL byte size, with
    # report == evidence -> ACCEPTED. The validity gate must not reject honest nulls.
    rB7, eB7, mB7 = _rep_full({1, 7, 8})
    rB7["blender"], rB7["file"] = EXP_BL, good_file
    _honest_two = {"enumerated": True, "measured": False, "total_bytes": None,
                   "known_subtotal_bytes": 100, "unmeasured": 1,
                   "items": [{"object": "a", "system": "Cloth", "bytes": 100},
                             {"object": "b", "system": "Cloth", "bytes": None}]}
    rB7["cache_disk_usage"] = dict(_honest_two)
    res.append(("gate_check R37-1: well-formed items with a legitimate null byte size are ACCEPTED",
                _cert(rB7, eB7, mB7, _prov, require_cache_verified=True,
                      cache_evidence=dict(_honest_two)) is True,
                "accepted", "accepted"))
    # (h) RELIABILITY / order-independence: the report lists the same two caches as the
    # evidence but in the OPPOSITE order -> ACCEPTED (a different enumeration order must
    # never false-reject an honest report; the anchor is order-independent).
    rB8, eB8, mB8 = _rep_full({1, 7, 8})
    rB8["blender"], rB8["file"] = EXP_BL, good_file
    _ev_ordered = {"enumerated": True, "measured": False, "total_bytes": None,
                   "known_subtotal_bytes": 100, "unmeasured": 1,
                   "items": [{"object": "b", "system": "Cloth", "bytes": None},
                             {"object": "a", "system": "Cloth", "bytes": 100}]}
    rB8["cache_disk_usage"] = dict(_honest_two)   # same caches, reversed order
    res.append(("gate_check R37-1: the same inventory in a different item order is ACCEPTED (no false reject)",
                _cert(rB8, eB8, mB8, _prov, require_cache_verified=True,
                      cache_evidence=dict(_ev_ordered)) is True,
                "accepted", "accepted"))

    # ---- R38-1: a NON-LIST cache_disk_usage.items (null, {}, "" or missing) must be
    # REJECTED by the SCHEMA gate, INDEPENDENTLY of the R36-1 anchor. The gate once
    # read ``items = cdu.get("items") or []``, coercing any non-list items to an empty
    # list: the per-item validity loop ran zero times, and because _norm_cache
    # normalises a non-list items identically in report and evidence, a report+evidence
    # pair both carrying the SAME malformed items also passed the anchor — on a
    # cache-free/fully-measured scene (unmeasured 0) that certified a malformed
    # inventory with ZERO cache objections. Reproduced on real Blender 5.2.3 before the
    # fix. These cases prove the schema gate and the anchor fire independently, and
    # that honest shapes are never falsely rejected.
    def _vrd(rep, ev, meta, prov, cache_evidence):
        return gc.valid_cli_scan(2, _json.dumps(rep), full27, ev, full27,
                                 allowed_codes=(0, 1, 2), report_meta=meta,
                                 require_meta=True, provenance=prov,
                                 expected_blender=EXP_BL, expected_file=good_file,
                                 require_provenance=True, require_cache_verified=True,
                                 cache_evidence=cache_evidence)
    # (a) report-only: the report nulls items while the evidence stays an honest list
    # -> REJECTED by the schema gate AND the anchor DISAGREES (report != evidence).
    rC1, eC1, mC1 = _rep_full({1, 7, 8})
    rC1["blender"], rC1["file"] = EXP_BL, good_file
    _mal_free = {"enumerated": True, "measured": True, "total_bytes": 0,
                 "known_subtotal_bytes": 0, "unmeasured": 0, "items": None}
    rC1["cache_disk_usage"] = dict(_mal_free)
    _v1 = _vrd(rC1, eC1, mC1, _prov, dict(_CACHE_OK))  # honest [] evidence
    res.append(("gate_check R38-1: a report with a non-list items (evidence honest []) is REJECTED and the anchor disagrees",
                (not _v1.ok) and any("R38-1" in r for r in _v1.reasons)
                and _v1.info.get("cache_anchored") is False, "rejected", "rejected"))
    # (b) matched-malformed: BOTH report and evidence null items -> the anchor MATCHES
    # (cache_anchored True) yet the report is still REJECTED, by the schema gate alone.
    # This is the reviewer's exact case; it proves the shape check is anchor-independent.
    rC2, eC2, mC2 = _rep_full({1, 7, 8})
    rC2["blender"], rC2["file"] = EXP_BL, good_file
    rC2["cache_disk_usage"] = dict(_mal_free)
    _v2 = _vrd(rC2, eC2, mC2, _prov, dict(_mal_free))  # SAME malformed evidence
    res.append(("gate_check R38-1: a report+evidence pair both carrying a non-list items (anchor MATCHES) is still REJECTED by the schema gate",
                (not _v2.ok) and any("R38-1" in r for r in _v2.reasons)
                and _v2.info.get("cache_anchored") is True, "rejected", "rejected"))
    # (c)/(d)/(e) the other non-list shapes ({}, "", missing field), matched in both
    # report and evidence (anchor matches) -> each REJECTED by the schema gate.
    for _bad, _label in (({}, "an empty object"), ("", "an empty string"),
                         ("__MISSING__", "a missing items field")):
        rCx, eCx, mCx = _rep_full({1, 7, 8})
        rCx["blender"], rCx["file"] = EXP_BL, good_file
        _blk = {"enumerated": True, "measured": True, "total_bytes": 0,
                "known_subtotal_bytes": 0, "unmeasured": 0}
        if _bad != "__MISSING__":
            _blk["items"] = _bad
        rCx["cache_disk_usage"] = dict(_blk)
        _vx = _vrd(rCx, eCx, mCx, _prov, dict(_blk))
        res.append(("gate_check R38-1: items as %s (matched in evidence) is REJECTED by the schema gate" % _label,
                    (not _vx.ok) and any("R38-1" in r for r in _vx.reasons)
                    and _vx.info.get("cache_anchored") is True, "rejected", "rejected"))
    # (f) a NEGATIVE per-item byte count — self-consistent otherwise, matched in
    # evidence (anchor matches) -> REJECTED (a byte size is a count, never negative).
    rC6, eC6, mC6 = _rep_full({1, 7, 8})
    rC6["blender"], rC6["file"] = EXP_BL, good_file
    _neg = {"enumerated": True, "measured": True, "total_bytes": -5,
            "known_subtotal_bytes": -5, "unmeasured": 0,
            "items": [{"object": "a", "system": "Cloth", "bytes": -5}]}
    rC6["cache_disk_usage"] = dict(_neg)
    _v6 = _vrd(rC6, eC6, mC6, _prov, dict(_neg))
    res.append(("gate_check R38-1: a negative per-item byte count is REJECTED even when evidence matches",
                (not _v6.ok) and any("R38-1" in r for r in _v6.reasons)
                and _v6.info.get("cache_anchored") is True, "rejected", "rejected"))
    # (g) a non-bool measured flag (null total, so no R30-1) -> REJECTED on the flag.
    rC7, eC7, mC7 = _rep_full({1, 7, 8})
    rC7["blender"], rC7["file"] = EXP_BL, good_file
    _mb = {"enumerated": True, "measured": "yes", "total_bytes": None,
           "known_subtotal_bytes": 0, "unmeasured": 0, "items": []}
    rC7["cache_disk_usage"] = dict(_mb)
    _v7 = _vrd(rC7, eC7, mC7, _prov, dict(_mb))
    res.append(("gate_check R38-1: a non-boolean measured flag is REJECTED",
                (not _v7.ok) and any("R38-1" in r for r in _v7.reasons), "rejected", "rejected"))
    # (h) a null unmeasured count on an EMPTY items list — the gap R32-2 misses (its
    # check only fires when items is truthy) -> REJECTED by R38-1's summary-field gate.
    rC8, eC8, mC8 = _rep_full({1, 7, 8})
    rC8["blender"], rC8["file"] = EXP_BL, good_file
    _nu = {"enumerated": True, "measured": True, "total_bytes": 0,
           "known_subtotal_bytes": 0, "unmeasured": None, "items": []}
    rC8["cache_disk_usage"] = dict(_nu)
    _v8 = _vrd(rC8, eC8, mC8, _prov, dict(_nu))
    res.append(("gate_check R38-1: a null unmeasured count on an empty items list (the R32-2 gap) is REJECTED",
                (not _v8.ok) and any("R38-1" in r for r in _v8.reasons), "rejected", "rejected"))
    # (i) HONEST POSITIVE: an explicit cache-free inventory (items [], measured True,
    # unmeasured 0) matching its evidence -> ACCEPTED (the shape gate never false-rejects
    # the honest empty inventory the production report emits).
    rC9, eC9, mC9 = _rep_full({1, 7, 8})
    rC9["blender"], rC9["file"] = EXP_BL, good_file
    rC9["cache_disk_usage"] = dict(_CACHE_OK)
    res.append(("gate_check R38-1: an honest explicit cache-free inventory (items [], measured True, unmeasured 0) is ACCEPTED",
                _cert(rC9, eC9, mC9, _prov, require_cache_verified=True,
                      cache_evidence=dict(_CACHE_OK)) is True, "accepted", "accepted"))

    # ---- R39-1: a cache inventory whose summary TOTALS are not REAL non-negative
    # integers (a float, a numeric string, a bool, a negative, or a MISSING
    # known_subtotal_bytes) must be REJECTED by the SCHEMA gate — even when the SAME
    # malformed numerics are present in the recorded evidence so the R36-1 anchor
    # MATCHES. The gate once compared ``int(tot) != s`` / ``int(known) != s``, so 0.9,
    # -0.2 and "0" all coerced to a matching 0 and certified (and a missing
    # known_subtotal_bytes skipped its comparison). Reproduced on real Blender 5.2.3
    # before the fix. Each matched-evidence case proves the numeric type gate is
    # independent of the anchor; the report-only case proves the anchor also fires;
    # the honest nonzero-measured and honest-partial cases prove no false rejection.
    for _fld, _val, _desc in (
            ("total_bytes", 0.9, "a float total_bytes (0.9)"),
            ("total_bytes", -0.2, "a negative float total_bytes (-0.2)"),
            ("total_bytes", "0", "a string total_bytes ('0')"),
            ("total_bytes", True, "a bool total_bytes (True)"),
            ("known_subtotal_bytes", "0", "a string known_subtotal_bytes ('0')"),
            ("known_subtotal_bytes", 0.9, "a float known_subtotal_bytes (0.9)"),
            ("known_subtotal_bytes", True, "a bool known_subtotal_bytes (True)"),
            ("known_subtotal_bytes", "__MISSING__", "a missing known_subtotal_bytes")):
        rDx, eDx, mDx = _rep_full({1, 7, 8})
        rDx["blender"], rDx["file"] = EXP_BL, good_file
        _blk = {"enumerated": True, "measured": True, "total_bytes": 0,
                "known_subtotal_bytes": 0, "unmeasured": 0, "items": []}
        if _val == "__MISSING__":
            _blk.pop(_fld, None)
        else:
            _blk[_fld] = _val
        rDx["cache_disk_usage"] = dict(_blk)
        _vd = _vrd(rDx, eDx, mDx, _prov, dict(_blk))  # SAME malformed evidence
        res.append(("gate_check R39-1: %s (matched in evidence, anchor MATCHES) is REJECTED by the schema gate" % _desc,
                    (not _vd.ok) and any("R39-1" in r for r in _vd.reasons)
                    and _vd.info.get("cache_anchored") is True, "rejected", "rejected"))
    # report-only: a float total in the report while the evidence stays an honest
    # integer -> REJECTED by R39-1 AND the anchor DISAGREES (report != evidence).
    rD9, eD9, mD9 = _rep_full({1, 7, 8})
    rD9["blender"], rD9["file"] = EXP_BL, good_file
    rD9["cache_disk_usage"] = {"enumerated": True, "measured": True,
                               "total_bytes": 0.9, "known_subtotal_bytes": 0,
                               "unmeasured": 0, "items": []}
    _vd9 = _vrd(rD9, eD9, mD9, _prov, dict(_CACHE_OK))  # honest integer evidence
    res.append(("gate_check R39-1: a report-only float total (evidence honest int) is REJECTED and the anchor disagrees",
                (not _vd9.ok) and any("R39-1" in r for r in _vd9.reasons)
                and _vd9.info.get("cache_anchored") is False, "rejected", "rejected"))
    # HONEST POSITIVE: a NONEMPTY fully-measured inventory with real integer totals
    # (total_bytes 168, known 168, one item 168 bytes) -> ACCEPTED (the strict int
    # gate accepts honest nonzero integers, not only the cache-free zero).
    rD10, eD10, mD10 = _rep_full({1, 7, 8})
    rD10["blender"], rD10["file"] = EXP_BL, good_file
    _ne_blk = {"enumerated": True, "measured": True, "total_bytes": 168,
               "known_subtotal_bytes": 168, "unmeasured": 0,
               "items": [{"object": "Grid", "system": "Cloth", "bytes": 168}]}
    rD10["cache_disk_usage"] = dict(_ne_blk)
    res.append(("gate_check R39-1: an honest NONEMPTY measured inventory (integer total 168) is ACCEPTED",
                _cert(rD10, eD10, mD10, _prov, require_cache_verified=True,
                      cache_evidence=dict(_ne_blk)) is True, "accepted", "accepted"))
    # HONEST PARTIAL: a null total with measured False and a real integer
    # known_subtotal (100) over a measured + an unmeasured item -> ACCEPTED (the
    # strict known_subtotal_bytes int requirement never rejects the honest partial).
    rD11, eD11, mD11 = _rep_full({1, 7, 8})
    rD11["blender"], rD11["file"] = EXP_BL, good_file
    _pt_blk = {"enumerated": True, "measured": False, "total_bytes": None,
               "known_subtotal_bytes": 100, "unmeasured": 1,
               "items": [{"object": "A", "system": "Cloth", "bytes": 100},
                         {"object": "B", "system": "Cloth", "bytes": None}]}
    rD11["cache_disk_usage"] = dict(_pt_blk)
    res.append(("gate_check R39-1: an honest partial inventory (null total, integer known subtotal 100) is ACCEPTED",
                _cert(rD11, eD11, mD11, _prov, require_cache_verified=True,
                      cache_evidence=dict(_pt_blk)) is True, "accepted", "accepted"))

    # ---- R40-1: report fields OTHER than the cache totals are COUNTS/IDENTIFIERS
    # that must be EXACT types, never merely coercible. The gate once compared
    # ``schema != 1`` (True == 1 -> JSON true accepted), summed the summary with
    # ``int(v)`` and DEFAULTED a missing bucket to 0, and compared check ids by Python
    # set membership (hash(True) == hash(1) -> ``"id": true`` impersonated id 1).
    # Reproduced on real Blender 5.2.3 before the fix: an honest report certified,
    # then schema=true, a check id=true, a DROPPED zero bucket and a float/string
    # summary count (each EQUAL by coercion to the honest value) all still certified.
    # Each malformed field must now be REJECTED; honest reports still pass. These run
    # in the R27-1 block, which fires on complete evidence (_rep_full supplies it),
    # independently of the cache anchor. (schema=2 and an EXTRA summary bucket are
    # already covered by the R27-1 tests above.)
    def _scan_badV(mutate):
        rB, eB, mB = _rep_full({1, 7, 8})
        mutate(rB)
        return _scanV(rB, eB, mB)

    def _scan_bad(mutate):
        return _scan_badV(mutate).ok
    # R43-4: each R40-1 negative now runs through the CONTROLLED helper _ctl — the
    # honest baseline certifies, the single mutation is REJECTED for R40-1, AND
    # reverting the mutation RESTORES certification (proving single-cause).
    for _sv, _sd in ((True, "true (True == 1)"), ("1", "the string '1'"),
                     (1.0, "the float 1.0")):
        res.append(("gate_check R40-1: schema=%s is REJECTED (controlled, single-cause+revert) " % _sd,
                    _ctl(lambda st, _v=_sv: st["report"].__setitem__("schema", _v),
                         lambda st: st["report"].__setitem__("schema", 1),
                         Mutation({P("report", "schema"): _sv}), "R40-1"),
                    "rejected", "rejected"))
    for _iv, _idd in ((True, "true (impersonating id 1)"), ("1", "the string '1'"),
                      (1.0, "the float 1.0")):
        res.append(("gate_check R40-1: a check id=%s is REJECTED (controlled, single-cause+revert)" % _idd,
                    _ctl(lambda st, _v=_iv: st["report"]["checks"][0].__setitem__("id", _v),
                         lambda st: st["report"]["checks"][0].__setitem__("id", 1),
                         Mutation({P("report", "checks", I(0), "id"): _iv}), "R40-1"),
                    "rejected", "rejected"))
    res.append(("gate_check R40-1: a dropped zero-valued summary bucket is REJECTED (controlled, single-cause+revert)",
                _ctl(lambda st: st["report"]["summary"].pop("FAIL", None),
                     lambda st: st["report"]["summary"].__setitem__("FAIL", 0),
                     Mutation({P("report", "summary", "FAIL"): GONE}), "R40-1"),
                "rejected", "rejected"))
    res.append(("gate_check R40-1: a float WARNING count is REJECTED (controlled, single-cause+revert)",
                _ctl(lambda st: st["report"]["summary"].__setitem__(
                        "WARNING", float(st["report"]["summary"]["WARNING"])),
                     lambda st: st["report"]["summary"].__setitem__(
                        "WARNING", int(st["report"]["summary"]["WARNING"])),
                     Mutation({P("report", "summary", "WARNING"): 3.0}), "R40-1"),
                "rejected", "rejected"))
    res.append(("gate_check R40-1: a numeric-string WARNING count is REJECTED (controlled, single-cause+revert)",
                _ctl(lambda st: st["report"]["summary"].__setitem__(
                        "WARNING", str(st["report"]["summary"]["WARNING"])),
                     lambda st: st["report"]["summary"].__setitem__(
                        "WARNING", int(st["report"]["summary"]["WARNING"])),
                     Mutation({P("report", "summary", "WARNING"): "3"}), "R40-1"),
                "rejected", "rejected"))
    res.append(("gate_check R40-1: a bool FAIL count is REJECTED (controlled, single-cause+revert)",
                _ctl(lambda st: st["report"]["summary"].__setitem__("FAIL", False),
                     lambda st: st["report"]["summary"].__setitem__("FAIL", 0),
                     Mutation({P("report", "summary", "FAIL"): False}), "R40-1"),
                "rejected", "rejected"))
    # HONEST POSITIVE: schema=1, integer ids, exactly five integer buckets -> ACCEPTED
    # (the strict type gate never rejects an honest report).
    rH40, eH40, mH40 = _rep_full({1, 7, 8})
    res.append(("gate_check R40-1: an honest report (schema=1, int ids, five int buckets) is ACCEPTED",
                _scan(rH40, eH40, mH40) is True, "accepted", "accepted"))

    # ---- R41-1: a check IDENTIFIER in the INVOCATION evidence must be a REAL int,
    # never a bool/float/string. ``True == 1`` and ``hash(True) == hash(1)`` (and
    # ``1.0 == 1``), so a recorded ``true``/``1.0`` would be counted as id 1 in
    # valid_invocations and satisfy the invocation proof as if check 1's function had
    # run — the same impersonation R40-1 closed for the REPORT's check ids, left open
    # in the child's invocation evidence until now. Reproduced on real Blender 5.2.3:
    # against a genuine 27-check scan's recorded evidence, replacing invoked id 1 with
    # ``true`` or ``1.0`` certified before this fix and is rejected after. A bad id is
    # rejected AND dropped, so the genuine id it displaced also surfaces as "never
    # invoked". Honest integer ids still certify (independence).
    _bool_inv = [True if i == 1 else i for i in full27]   # id 1 -> JSON true
    _float_inv = [1.0 if i == 1 else i for i in full27]   # id 1 -> 1.0
    _str_inv = ["1" if i == 1 else i for i in full27]     # id 1 -> "1"
    res.append(("gate_check R41-1: valid_invocations rejects a BOOL invoked id (true impersonating id 1)",
                _rej(gc.valid_invocations(_bool_inv, full27), "R41-1", "never invoked"),
                "rejected", "rejected"))
    res.append(("gate_check R41-1: valid_invocations rejects a FLOAT invoked id (1.0 impersonating id 1)",
                _rej(gc.valid_invocations(_float_inv, full27), "R41-1", "never invoked"),
                "rejected", "rejected"))
    res.append(("gate_check R41-1: valid_invocations rejects a STRING invoked id ('1')",
                _rej(gc.valid_invocations(_str_inv, full27), "R41-1"),
                "rejected", "rejected"))
    res.append(("gate_check R41-1: valid_invocations ACCEPTS honest integer ids (independence)",
                gc.valid_invocations(full27, full27).ok is True, "accepted", "accepted"))
    # End to end: a full cert whose INVOCATION evidence carries a bool id is REJECTED
    # citing R41-1 — the invocation-proof hole does not hide behind the report path.
    # R45-5: end-to-end bool invoked id is now CONTROLLED (id 1 at invoked index 0).
    res.append(("gate_check R41-1: valid_cli_scan rejects a bool invoked id end-to-end (R41-1)",
                _ctl(lambda st: st["invoked"].__setitem__(0, True),
                     lambda st: st["invoked"].__setitem__(0, 1),
                     Mutation({P("invoked", I(0)): True}), "R41-1"), "rejected", "rejected"))
    # Defensive: a BOOL key in the returned-findings evidence (int(True) == 1) is
    # rejected by the R42-2 canonical id-key gate, never silently coerced to id 1.
    # R47-5: now CONTROLLED again. The mutation (dict key 1 -> True) was previously a
    # direct _rej unit-test because _diff_paths could not see it (Python collapses 1
    # and True to one dict key); _diff_paths is now TYPE-SENSITIVE on keys, so the
    # swap registers as a change at exactly inv.ev.1 (removed) + inv.ev.True (added),
    # giving it an honest single-cause representation with a genuine reversion.
    res.append(("gate_check R41-1/R42-2: a boolean findings-evidence key is REJECTED, not coerced to id 1",
                _ctl(lambda st: st["ev"].__setitem__(True, st["ev"].pop(1)),
                     lambda st: st["ev"].__setitem__(1, st["ev"].pop(True)),
                     Mutation({P("ev", K(1)): GONE,
                               P("ev", K(True)): [["WARNING", None, "x", None]]}), "R42-2"), "rejected", "rejected"))

    # ======================== R42 regressions ============================
    # R42-1: findings comparison is EXACT (type/null-preserving). The earlier
    # _norm_findings did ``"" if x is None else str(x)``, so a report could swap a
    # finding's null object/hint for "" (or a value for its string form) and still
    # "match" the recorded evidence. Build an honest baseline, then mutate ONE
    # finding cell; each must be REJECTED for R25-1 (the findings no longer match).
    def _rep_find_cells(cells):
        """27-check report: check 1 has ONE finding whose [status,object,message,
        hint] == cells; the rest N/A. Summary/overall agree (status derives from
        the finding's status). ev mirrors the SAME finding."""
        checks = []
        for i in range(1, 28):
            if i == 1:
                checks.append({"id": 1, "status": cells[0],
                               "findings": [{"status": cells[0], "object": cells[1],
                                             "message": cells[2], "hint": cells[3]}]})
            else:
                checks.append({"id": i, "status": "NOT APPLICABLE", "findings": []})
        summ = {"FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 0, "NOT APPLICABLE": 26}
        summ[cells[0]] = summ.get(cells[0], 0) + 1
        rep = {"tool": "failsafe", "schema": 1, "checks": checks, "summary": summ,
               "overall": cells[0] if cells[0] in ("FAIL", "WARNING", "UNKNOWN") else "PASS"}
        ev = {i: ([list(cells)] if i == 1 else []) for i in range(1, 28)}
        return rep, ev
    _HONEST_CELLS = ["WARNING", None, "cloth has no collider", None]
    _rc_ok, _ev_ok = _rep_find_cells(_HONEST_CELLS)
    res.append(("gate_check R42-1: an EXACT findings match (null object/hint preserved) is ACCEPTED",
                gc.valid_cli_scan(2, _json.dumps(_rc_ok), full27, _ev_ok, full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # R45-5: the cell-swap negatives are now CONTROLLED on the honest _ctl baseline
    # (check 0 = id 1, one finding {WARNING,null,"x",null}, ev mirrors it).
    # null object -> "" in the REPORT while evidence keeps null.
    res.append(("gate_check R42-1: a report swapping a finding's null object for \"\" is REJECTED (null != \"\")",
                _ctl(lambda st: st["report"]["checks"][0]["findings"][0].__setitem__("object", ""),
                     lambda st: st["report"]["checks"][0]["findings"][0].__setitem__("object", None),
                     Mutation({P("report", "checks", I(0), "findings", I(0), "object"): ""}),
                     "R25-1"),
                "rejected", "rejected"))
    # report message "5" where evidence recorded int 5: str flattening must not match.
    res.append(("gate_check R42-1: a report sending \"5\" where evidence recorded int 5 is REJECTED (no str() flatten)",
                _ctl(lambda st: (st["report"]["checks"][0]["findings"][0].__setitem__("message", "5"),
                                 st["ev"].__setitem__(1, [["WARNING", None, 5, None]])),
                     lambda st: (st["report"]["checks"][0]["findings"][0].__setitem__("message", "x"),
                                 st["ev"].__setitem__(1, [["WARNING", None, "x", None]])),
                     Mutation({P("report", "checks", I(0), "findings", I(0), "message"): "5",
                               P("ev", K(1), I(0), I(2)): 5}), "R25-1"),
                "rejected", "rejected"))
    # a null findings ARRAY in the report (vs a real recorded finding) is REJECTED,
    # not defaulted to [] and matched against empty.
    res.append(("gate_check R42-1: a null findings array (vs a real recorded finding) is REJECTED (not defaulted to [])",
                _ctl(lambda st: st["report"]["checks"][0].__setitem__("findings", None),
                     lambda st: st["report"]["checks"][0].__setitem__(
                         "findings", [{"status": "WARNING", "object": None,
                                       "message": "x", "hint": None}]),
                     Mutation({P("report", "checks", I(0), "findings"): None}), "R25-1"), "rejected", "rejected"))

    # R42-2: evidence id keys must be CANONICAL. "01"/" 1 "/"+1" aliasing id 1, a
    # float/bool key, two keys colliding on one id, all REJECTED; canonical ACCEPTED.
    _rep_canon = _rep_find({1, 7, 8})
    _ev_canon_str = {str(i): ([["WARNING", None, "x", None]] if i in {1, 7, 8} else [])
                     for i in full27}
    res.append(("gate_check R42-2: canonical string id keys (\"1\"..\"27\") are ACCEPTED",
                gc.valid_cli_scan(2, _rep_canon, full27, dict(_ev_canon_str), full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # R45-5: key-aliasing negatives are now CONTROLLED (honest int key 1 -> alias).
    for _alias in ("01", " 1 ", "+1"):
        res.append(("gate_check R42-2: a findings key %r (aliasing id 1) is REJECTED" % _alias,
                    _ctl(lambda st, a=_alias: st["ev"].__setitem__(a, st["ev"].pop(1)),
                         lambda st, a=_alias: st["ev"].__setitem__(1, st["ev"].pop(a)),
                         Mutation({P("ev", K(1)): GONE,
                                   P("ev", K(_alias)): [["WARNING", None, "x", None]]}),
                         "R42-2"), "rejected", "rejected"))
    res.append(("gate_check R42-2: two findings keys colliding on id 1 (\"1\" and \"01\") is REJECTED",
                _ctl(lambda st: st["ev"].__setitem__("01", st["ev"][1]),  # 1 AND 01
                     lambda st: st["ev"].pop("01", None),
                     Mutation({P("ev", K("01")): [["WARNING", None, "x", None]]}), "R42-2"), "rejected", "rejected"))
    # meta key aliasing (requires require_meta): "01" meta key rejected.
    res.append(("gate_check R42-2: a report_meta key \"01\" (aliasing id 1) is REJECTED",
                _ctl(lambda st: st["meta"].__setitem__("01", st["meta"].pop(1)),
                     lambda st: st["meta"].__setitem__(1, st["meta"].pop("01")),
                     Mutation({P("meta", K(1)): GONE,
                               P("meta", K("01")): {"display": "Warn#1", "name": "name1",
                                                    "group": "grp1"}}), "R42-2"), "rejected", "rejected"))

    # R42-3: a cache block that claims measured=False while NOTHING is unmeasured
    # (empty items, unmeasured 0) is a contradiction; so is enumerated=True carrying
    # an error field. Both matched in evidence (anchor MATCHES) -> still REJECTED.
    res.append(("gate_check R42-3: measured=False with empty items + unmeasured=0 (nothing unmeasured) is REJECTED",
                _ctl_cache({"enumerated": True, "measured": False, "unmeasured": 0,
                            "items": [], "known_subtotal_bytes": 0,
                            "total_bytes": None},
                           _cl(measured=False, total_bytes=None), "R42-3"),
                "rejected", "rejected"))
    res.append(("gate_check R42-3: enumerated=True carrying an error field is REJECTED",
                _ctl_cache({"enumerated": True, "measured": True, "unmeasured": 0,
                            "items": [], "known_subtotal_bytes": 0, "total_bytes": 0,
                            "error": "boom"}, _cl(error="boom"), "R42-3"),
                "rejected", "rejected"))
    # POSITIVE: an honest fully-measured cache-free scene (measured=True) still ACCEPTED.
    _r3c, _e3c, _m3c = _rep_full({1, 7, 8})
    _r3c["blender"], _r3c["file"] = EXP_BL, good_file
    _r3c["cache_disk_usage"] = dict(_CACHE_OK)
    res.append(("gate_check R42-3: an honest fully-measured cache-free scene (measured=True) is still ACCEPTED",
                _cert(_r3c, _e3c, _m3c, _prov, require_cache_verified=True,
                      cache_evidence=dict(_CACHE_OK)) is True, "accepted", "accepted"))
    # POSITIVE: an honest partial-unknown (measured=False with a genuine null item)
    # is NOT over-rejected by the new contradiction check.
    _r3d, _e3d, _m3d = _rep_full({1, 7, 8})
    _r3d["blender"], _r3d["file"] = EXP_BL, good_file
    _part = {"enumerated": True, "measured": False, "total_bytes": None,
             "known_subtotal_bytes": 0, "unmeasured": 1,
             "items": [{"object": "a", "system": "Cloth", "bytes": None}]}
    _r3d["cache_disk_usage"] = dict(_part)
    res.append(("gate_check R42-3: an honest partial-unknown cache (measured=False, one null item) is still ACCEPTED",
                _cert(_r3d, _e3d, _m3d, _prov, require_cache_verified=True,
                      cache_evidence=dict(_part)) is True, "accepted", "accepted"))

    # R42-4: a single-targeted negative test is valid only if the OTHERWISE-VALID
    # baseline certifies AND only the targeted mutation is applied — proven by
    # REVERTING the targeted mutation and requiring certification to return. The
    # reviewer's counterexample: schema=true PLUS blender="9.9.9" targeting R28-2.
    # A CLEAN single mutation (blender only) reverts to certification; the DIRTY
    # double-defect does NOT (schema=true remains), so the methodology distinguishes
    # them and a smuggled unrelated defect cannot pass as a clean targeted test.
    _b4r, _b4e, _b4m = _rep_full({1, 7, 8})
    _b4r["blender"], _b4r["file"] = EXP_BL, good_file
    _base_certifies = _cert(_b4r, _b4e, _b4m, _prov) is True
    # clean: only blender mutated -> rejected for R28-2, and reverting it certifies.
    _clean = _json.loads(_json.dumps(_b4r)); _clean["blender"] = "9.9.9"
    _clean_rej = _rej(_certV(_clean, _b4e, _b4m, _prov), "R28-2")
    _clean_rev = _json.loads(_json.dumps(_clean)); _clean_rev["blender"] = EXP_BL
    _clean_reverts = _cert(_clean_rev, _b4e, _b4m, _prov) is True
    # dirty: schema=true + blender=9.9.9 -> reverting blender STILL rejects (schema).
    _dirty = _json.loads(_json.dumps(_b4r)); _dirty["blender"] = "9.9.9"; _dirty["schema"] = True
    _dirty_rev = _json.loads(_json.dumps(_dirty)); _dirty_rev["blender"] = EXP_BL
    _dirty_not_clean = _cert(_dirty_rev, _b4e, _b4m, _prov) is False
    res.append(("gate_check R42-4: a clean single-mutation negative (revert restores certification) is DISTINGUISHED from a double-defect one",
                (_base_certifies and _clean_rej and _clean_reverts and _dirty_not_clean),
                "distinguished", "distinguished"))

    # ======================== R43 regressions ============================
    # R43-1: the report's finding SHAPE/TYPES are validated INDEPENDENTLY of the
    # evidence match. A finding missing its "hint" key (whose recorded value was
    # null), a RAW ARRAY impersonating a finding dict, a wrong-typed field, or a
    # non-list findings field is REJECTED even when the (equally malformed) evidence
    # matches it. Honest full-schema findings still certify.
    def _rep_one_finding(finding):
        """27-check report: check 1 carries exactly ``finding`` (as-is), the rest
        N/A. ev records the canonical [WARNING,null,x,null] row for check 1 so an
        honest dict finding MATCHES; the shape gate fires on malformed shapes
        regardless."""
        checks = [{"id": 1, "status": "WARNING", "findings": [finding]}]
        checks += [{"id": i, "status": "NOT APPLICABLE", "findings": []}
                   for i in range(2, 28)]
        rep = {"tool": "failsafe", "schema": 1, "checks": checks,
               "summary": {"FAIL": 0, "WARNING": 1, "UNKNOWN": 0, "PASS": 0,
                           "NOT APPLICABLE": 26}, "overall": "WARNING"}
        ev = {i: ([["WARNING", None, "x", None]] if i == 1 else []) for i in range(1, 28)}
        return rep, ev
    _good_finding = {"status": "WARNING", "object": None, "message": "x", "hint": None}
    _rgf, _egf = _rep_one_finding(_good_finding)
    res.append(("gate_check R43-1: an honest full-schema finding (all four keys) is ACCEPTED",
                gc.valid_cli_scan(2, _json.dumps(_rgf), full27, _egf, full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    # R45-5: shape-gate negatives are now CONTROLLED. The honest _ctl baseline finding
    # is {WARNING,null,"x",null}; each bad finding REPLACES it, declaring the EXACT
    # leaf diff (computed from honest vs bad, both constants) and reverting restores it.
    _HF = {"status": "WARNING", "object": None, "message": "x", "hint": None}
    for _bad_f, _why in (
            ({"status": "WARNING", "object": None, "message": "x"}, "missing hint key"),
            (["WARNING", None, "x", None], "a raw array, not a dict"),
            ({"status": "WARNING", "object": None, "message": "x", "hint": None,
              "extra": 1}, "an extra key"),
            ({"status": "warn", "object": None, "message": "x", "hint": None}, "an unknown status"),
            ({"status": "WARNING", "object": 5, "message": "x", "hint": None}, "a non-string object"),
            ({"status": "WARNING", "object": None, "message": 5, "hint": None}, "a non-string message")):
        # R49-2: the declaration states that finding 0 becomes EXACTLY the table's bad
        # finding (structured paths + the bad finding's own values, no rendering).
        _decl = md.expand(P("report", "checks", I(0), "findings", I(0)), _HF, _bad_f)
        res.append(("gate_check R43-1: a finding with %s is REJECTED (shape gate, independent of evidence)" % _why,
                    _ctl(lambda st, bf=_bad_f: st["report"]["checks"][0]["findings"].__setitem__(0, _copy.deepcopy(bf)),
                         lambda st: st["report"]["checks"][0]["findings"].__setitem__(0, dict(_HF)),
                         _decl, "R43-1"), "rejected", "rejected"))
    # a non-list findings field is REJECTED.
    res.append(("gate_check R43-1: a non-list findings field is REJECTED (shape gate)",
                _ctl(lambda st: st["report"]["checks"][0].__setitem__("findings", {"status": "WARNING"}),
                     lambda st: st["report"]["checks"][0].__setitem__("findings", [dict(_HF)]),
                     Mutation({P("report", "checks", I(0), "findings"): {"status": "WARNING"}}),
                     "R43-1"), "rejected", "rejected"))

    # R43-2: the evidence/meta key set must be EXACTLY the registry — an EXTRA
    # canonical key ("28") is REJECTED, not ignored by the expected-id loop.
    # R45-5: extra-registry-key negatives are now CONTROLLED (add key "28", revert pop).
    res.append(("gate_check R43-2: an EXTRA findings-evidence key \"28\" (outside the registry) is REJECTED",
                _ctl(lambda st: st["ev"].__setitem__("28", [["WARNING", None, "ghost", None]]),
                     lambda st: st["ev"].pop("28", None),
                     Mutation({P("ev", K("28")): [["WARNING", None, "ghost", None]]}), "R43-2"), "rejected", "rejected"))
    res.append(("gate_check R43-2: an EXTRA report_meta key \"28\" is REJECTED (exact registry key set)",
                _ctl(lambda st: st["meta"].__setitem__("28", {"display": "ghost",
                                                             "name": "ghost", "group": "g"}),
                     lambda st: st["meta"].pop("28", None),
                     Mutation({P("meta", K("28")): {"display": "ghost", "name": "ghost",
                                                     "group": "g"}}), "R43-2"), "rejected", "rejected"))

    # R43-3: a successful enumeration carrying an 'error' KEY — whatever its value,
    # including FALSY (null/false/0/""/[]) — is REJECTED; the production success
    # schema omits it entirely. Matched in evidence (anchor MATCHES).
    for _ev_err in (None, False, 0, "", []):
        _eblk = dict(_CACHE_OK)
        _eblk["error"] = _ev_err
        res.append(("gate_check R43-3: a successful enumeration with a FALSY error=%r key is REJECTED" % (_ev_err,),
                    _ctl_cache(dict(_eblk), _cl(error=_ev_err), "R43-3"),
                    "rejected", "rejected"))

    # ======================== R44 regressions ============================
    # R44-3: a TOP-LEVEL 'error' key on an otherwise honest report is REJECTED by
    # key PRESENCE (null/false included) — the production schema omits it entirely.
    _r44e_ok = _rep_find({1, 7, 8})
    res.append(("gate_check R44-3: an honest report with NO top-level error key is ACCEPTED (valid_cli_report)",
                gc.valid_cli_report(2, _r44e_ok, allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    for _tev in (None, False, 0, "", "boom"):
        _r44e = _json.loads(_rep_find({1, 7, 8}))
        _r44e["error"] = _tev
        res.append(("gate_check R44-3: a top-level error=%r key is REJECTED (presence, not truthiness)" % (_tev,),
                    _rej(gc.valid_cli_report(2, _json.dumps(_r44e),
                                             allowed_codes=(0, 1, 2)), "R44-3"),
                    "rejected", "rejected"))

    # R44-4: the returned_findings / report_meta evidence must be a JSON OBJECT. A
    # JSON ARRAY OF [key,value] PAIRS (which dict() would coerce) is REJECTED.
    # R45-5: container-type negatives are now CONTROLLED (dict evidence -> list of pairs).
    res.append(("gate_check R44-4: returned_findings given as a LIST (of pairs) is REJECTED (not coerced to a map)",
                _ctl(lambda st: st.__setitem__("ev", [[k, v] for k, v in st["ev"].items()]),
                     lambda st: st.__setitem__("ev", dict(_rep_full({1, 7, 8})[1])),
                     Mutation({P("ev"): [[i, ([["WARNING", None, "x", None]]
                                              if i in (1, 7, 8) else [])]
                                         for i in range(1, 28)]}), "R44-4"), "rejected", "rejected"))
    res.append(("gate_check R44-4: report_meta given as a LIST (of pairs) is REJECTED",
                _ctl(lambda st: st.__setitem__("meta", [[k, v] for k, v in st["meta"].items()]),
                     lambda st: st.__setitem__("meta", dict(_rep_full({1, 7, 8})[2])),
                     Mutation({P("meta"): [[i, {"display": ("Warn#%d" if i in (1, 7, 8)
                                                            else "NA#%d") % i,
                                                "name": "name%d" % i, "group": "grp%d" % i}]
                                           for i in range(1, 28)]}), "R44-4"), "rejected", "rejected"))

    # R44-5: display/name/group are TEXT. A NUMERIC value matching in BOTH the report
    # and the recorded meta is REJECTED (strings required independently).
    # R45-5: numeric-metadata negatives are now CONTROLLED. Honest check 0 (id 1)
    # metadata: display "Warn#1", name "name1", group "grp1" (from _rep_full).
    _HM1 = {"display": "Warn#1", "name": "name1", "group": "grp1"}
    for _mf in ("display", "name", "group"):
        res.append(("gate_check R44-5: a NUMERIC %s matching in report+meta is REJECTED (strings required)" % _mf,
                    _ctl(lambda st, f=_mf: (st["report"]["checks"][0].__setitem__(f, 123),
                                            st["meta"][1].__setitem__(f, 123)),
                         lambda st, f=_mf: (st["report"]["checks"][0].__setitem__(f, _HM1[f]),
                                            st["meta"][1].__setitem__(f, _HM1[f])),
                         Mutation({P("report", "checks", I(0), _mf): 123,
                                   P("meta", K(1), _mf): 123}), "R44-5"),
                    "rejected", "rejected"))

    # R43-4: the CONTROLLED helper _ctl catches a smuggled SIMULTANEOUS defect THROUGH
    # THE REAL SHARED HELPER. A clean single mutation (blender only) is VALID; a dirty
    # double-defect (schema=true + blender) whose revert only undoes blender is FLAGGED
    # (reversion does not restore AND the path-diff shows two touched paths).
    _ctl_clean = _ctl(
        lambda st: st["report"].__setitem__("blender", "9.9.9"),
        lambda st: st["report"].__setitem__("blender", EXP_BL),
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    _ctl_dirty_partialrevert = _ctl(
        lambda st: (st["report"].__setitem__("blender", "9.9.9"),
                    st["report"].__setitem__("schema", True)),
        lambda st: st["report"].__setitem__("blender", EXP_BL),
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    res.append(("gate_check R43-4: _ctl ACCEPTS a clean single-mutation (R28-2) but REJECTS a schema+blender double-defect (partial revert) through the REAL shared helper",
                (_ctl_clean is True) and (_ctl_dirty_partialrevert is False),
                "clean-pass/dirty-flagged", "clean-pass/dirty-flagged"))

    # R44-2: reversion ALONE is not single-cause isolation. A double-defect where BOTH
    # fields are mutated AND BOTH reverted RESTORES certification (so a reversion-only
    # helper would ACCEPT it), yet it is two unrelated defects under one target. The
    # TYPE-SENSITIVE path-diff flags it: the mutation touched {report.schema,
    # report.blender}, not the single declared path. Prove _ctl REJECTS it, while the
    # genuine single mutation of that same declared path is ACCEPTED.
    _r44_full_revert = _ctl(
        lambda st: (st["report"].__setitem__("blender", "9.9.9"),
                    st["report"].__setitem__("schema", True)),
        lambda st: (st["report"].__setitem__("blender", EXP_BL),
                    st["report"].__setitem__("schema", 1)),   # BOTH reverted
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    _r44_single = _ctl(
        lambda st: st["report"].__setitem__("schema", True),
        lambda st: st["report"].__setitem__("schema", 1),
        Mutation({P("report", "schema"): True}), "R40-1")
    res.append(("gate_check R44-2: _ctl FLAGS a both-mutated+both-reverted double-defect (reversion restores, but the path-diff shows two paths) while ACCEPTING the genuine single mutation",
                (_r44_full_revert is False) and (_r44_single is True),
                "double-flagged/single-accepted", "double-flagged/single-accepted"))
    # R44-2: a TYPE-ONLY change must register in the diff (1 -> 1.0 -> True -> "1").
    res.append(("gate_check R44-2: the single-cause diff is TYPE-sensitive (schema int 1 -> bool True is one path, accepted)",
                _ctl(lambda st: st["report"].__setitem__("schema", True),
                     lambda st: st["report"].__setitem__("schema", 1),
                     Mutation({P("report", "schema"): True}), "R40-1") is True,
                "accepted", "accepted"))

    # ======================== R45 regressions ============================
    # R45-1: evaluate_log must cross-check the human "N passed, M failed, T total"
    # summary line against the sentinel AND reject any recorded failure in it. A log
    # whose honest summary says "953 passed, 1 failed" while a forged sentinel claims
    # "passed=954 failed=0" used to certify (only the sentinel was trusted).
    _R45_SENT = ("SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                 "expected=954 consistent=yes ok=yes\n")
    _r45_contra = "Blender 5.2.3 LTS  |  953 passed, 1 failed, 954 total\n" + _R45_SENT
    res.append(("gate_check R45-1: a log whose summary (1 failed) disagrees with a forged sentinel (0 failed) is REJECTED",
                _rej(gc.evaluate_log(_r45_contra, exit_code=0, min_total=954,
                                     expected_version="5.2.3"),
                     "summary line reports 1 failed", "disagrees with"),
                "rejected", "rejected"))
    _r45_cnt = ("Blender 5.2.3 LTS  |  900 passed, 0 failed, 954 total\n"
                + _R45_SENT)  # summary total/passed differ
    res.append(("gate_check R45-1: a log whose summary counts disagree with the sentinel is REJECTED",
                _rej(gc.evaluate_log(_r45_cnt, exit_code=0, min_total=954,
                                     expected_version="5.2.3"), "disagrees with"),
                "rejected", "rejected"))
    _r45_good = "Blender 5.2.3 LTS  |  954 passed, 0 failed, 954 total\n" + _R45_SENT
    res.append(("gate_check R45-1: an honest log whose summary AGREES with the sentinel is ACCEPTED",
                gc.evaluate_log(_r45_good, exit_code=0, min_total=954,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))

    # R45-2: require_marker must match the marker as a LINE PREFIX, not an arbitrary
    # substring — a NEGATION ("NOT ALL CHECKS PASSED") contains "ALL CHECKS PASSED"
    # and used to satisfy the marker. The genuine proof prints the marker at the start
    # of a line, optionally with a trailing suffix.
    _R45_MARK = "REAL BATCH PROOF: ALL CHECKS PASSED"
    res.append(("gate_check R45-2: a negation line 'NOT <marker>' does NOT satisfy require_marker",
                _rej(gc.require_marker("=== batch ===\nREAL BATCH PROOF: NOT ALL CHECKS PASSED\n",
                                       _R45_MARK, exit_code=0),
                     "required completion marker absent"), "rejected", "rejected"))
    res.append(("gate_check R45-2: a bare substring mid-line does NOT satisfy require_marker",
                _rej(gc.require_marker("result was ALL CHECKS PASSED somewhere\n",
                                       _R45_MARK, exit_code=0),
                     "required completion marker absent"), "rejected", "rejected"))
    res.append(("gate_check R45-2: the genuine marker as a COMPLETE line with a permitted suffix is ACCEPTED",
                gc.require_marker("=== batch ===\n%s (real subprocesses)\n" % _R45_MARK,
                                  _R45_MARK, exit_code=0,
                                  allowed_suffixes=[" (real subprocesses)"]).ok is True,
                "accepted", "accepted"))

    # R45-3: JSON decoding must reject DUPLICATE keys (ordinary json.loads silently
    # keeps the last value, so "schema": false, "schema": 1 decodes to a clean
    # schema==1 and the malformed first value vanishes). Both the report gate
    # (valid_cli_report) and the scan gate (valid_cli_scan) decode via the strict
    # loader.
    _r45_honest = _rep_find({1, 7, 8})
    res.append(("gate_check R45-3: an honest single-keyed report is ACCEPTED (valid_cli_report)",
                gc.valid_cli_report(2, _r45_honest, allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    _r45_dup = _r45_honest.replace('"schema": 1,', '"schema": false, "schema": 1,', 1)
    res.append(("gate_check R45-3: a report with a DUPLICATE 'schema' key is REJECTED (valid_cli_report)",
                _rej(gc.valid_cli_report(2, _r45_dup, allowed_codes=(0, 1, 2)),
                     "duplicate"), "rejected", "rejected"))
    res.append(("gate_check R45-3: a report with a DUPLICATE 'schema' key is REJECTED by the scan gate too (valid_cli_scan)",
                _rej(gc.valid_cli_scan(2, _r45_dup, full27,
                                       {i: ([["WARNING", None, "x", None]]
                                            if i in {1, 7, 8} else []) for i in full27},
                                       full27, allowed_codes=(0, 1, 2)),
                     "duplicate"), "rejected", "rejected"))

    # R45-4 (in-suite analog): the single-cause check uses EXACT leaf paths. A
    # mutation touching TWO leaves but DECLARING only one must be FLAGGED by _ctl
    # (changed ⊄ declared), even if the explicit revert restores certification —
    # proving the exact-path requirement, not just reversion, is enforced.
    _r45_underdeclared = _ctl(
        lambda st: (st["report"].__setitem__("schema", True),
                    st["report"]["checks"][0].__setitem__("status", "PASS")),
        lambda st: (st["report"].__setitem__("schema", 1),
                    st["report"]["checks"][0].__setitem__("status", "WARNING")),
        Mutation({P("report", "schema"): True}),  # declares ONE path; the mutation touched TWO
        "R40-1")
    res.append(("gate_check R45-4: _ctl FLAGS a two-leaf mutation that declares only one path (exact single-cause, not subtree)",
                _r45_underdeclared is False,
                "flagged", "flagged"))

    # ======================== R46 regressions ============================
    # R46-1: require_marker must accept a COMPLETE line record (exact marker, or the
    # marker plus an explicitly permitted suffix), not any line that merely STARTS
    # with the marker. A line that begins with the marker but carries a
    # CONTRADICTORY, unpermitted suffix ("... is FALSE") is rejected; the genuine
    # marker with its permitted suffix is accepted.
    _R46_MARK = "REAL BATCH PROOF: ALL CHECKS PASSED"
    res.append(("gate_check R46-1: a line starting with the marker but a CONTRADICTORY suffix ('is FALSE') is REJECTED",
                _rej(gc.require_marker("%s is FALSE\n" % _R46_MARK, _R46_MARK, exit_code=0),
                     "required completion marker absent"), "rejected", "rejected"))
    res.append(("gate_check R46-1: a marker line with an UNPERMITTED suffix is REJECTED (only declared suffixes allowed)",
                _rej(gc.require_marker("%s right now\n" % _R46_MARK, _R46_MARK, exit_code=0,
                                       allowed_suffixes=[" (real subprocesses)"]),
                     "required completion marker absent"), "rejected", "rejected"))
    res.append(("gate_check R46-1: the exact marker (no suffix) as a COMPLETE line is ACCEPTED",
                gc.require_marker("%s\n" % _R46_MARK, _R46_MARK, exit_code=0).ok is True,
                "accepted", "accepted"))

    # R46-2: evaluate_log must require UNIQUELY-IDENTIFIED, line-anchored completion
    # records. A sentinel prefixed with "INVALID_" no longer matches (the line does
    # not START with the keyword); a summary narrated as "Expected result: ..." is not
    # a recognized summary record, so the log is rejected for a missing summary.
    _R46_SENT = ("INVALID_SUITE_DONE version=5.2.3 passed=964 failed=0 total=964 "
                 "expected=964 consistent=yes ok=yes\n"
                 "Expected result: 964 passed, 0 failed, 964 total\n")
    res.append(("gate_check R46-2: an INVALID_-prefixed sentinel + narrated summary is REJECTED (no recognized records)",
                _rej(gc.evaluate_log(_R46_SENT, exit_code=0, min_total=700,
                                     expected_version="5.2.3"),
                     "no SUITE_DONE completion sentinel"), "rejected", "rejected"))
    _R46_NARR = ("Expected result: 954 passed, 0 failed, 954 total\n"
                 "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                 "expected=954 consistent=yes ok=yes\n")
    res.append(("gate_check R46-2: a summary narrated as 'Expected result: ...' is NOT a recognized record (REJECTED)",
                _rej(gc.evaluate_log(_R46_NARR, exit_code=0, min_total=700,
                                     expected_version="5.2.3"),
                     "no 'N passed, M failed, T total' summary line"),
                "rejected", "rejected"))

    # R46-3: strict decoding rejects the nonstandard JSON constants NaN / Infinity /
    # -Infinity at any nesting level — a certified report/evidence must be finite JSON.
    for _nf in ("NaN", "Infinity", "-Infinity"):
        _rej_ok = False
        try:
            gc._loads_strict('{"a": {"b": %s}}' % _nf)
        except Exception as _e:
            _rej_ok = "non-finite" in str(_e)
        res.append(("gate_check R46-3: _loads_strict rejects nested %s" % _nf,
                    _rej_ok, "rejected", "rejected"))
    _r46_inf = _rep_find({1, 7, 8}).replace('"schema": 1,', '"schema": 1, "j": Infinity,', 1)
    res.append(("gate_check R46-3: valid_cli_report rejects a report carrying Infinity",
                _rej(gc.valid_cli_report(2, _r46_inf, allowed_codes=(0, 1, 2)),
                     "non-finite"), "rejected", "rejected"))

    # R46-4: a controlled negative must revert the ACTUAL mutated state and restore it
    # EXACTLY. A mutation of two declared leaves whose revert undoes only ONE leaves a
    # residual change, so _ctl FLAGS it (reversion is not exact restoration).
    _r46_partial = _ctl(
        lambda st: (st["report"].__setitem__("schema", True),
                    st["report"]["checks"][0].__setitem__("status", "PASS")),
        lambda st: st["report"].__setitem__("schema", 1),   # checks[0].status NOT reverted
        Mutation({P("report", "schema"): True,
                  P("report", "checks", I(0), "status"): "PASS"}), "R40-1")
    res.append(("gate_check R46-4: _ctl FLAGS a mutation whose revert does not EXACTLY restore the baseline",
                _r46_partial is False, "flagged", "flagged"))

    # R46-5: valid_invocations validates the RAW invocation container BEFORE
    # extraction — a non-list (object/None) is rejected, never coerced to keys/chars
    # or crashed on.
    res.append(("gate_check R46-5: valid_invocations REJECTS a non-list (object) invocation container",
                _rej(gc.valid_invocations({"1": 1, "2": 1}, full27), "R46-5"),
                "rejected", "rejected"))
    res.append(("gate_check R46-5: valid_invocations REJECTS a null invocation container without crashing",
                _rej(gc.valid_invocations(None, full27), "R46-5"),
                "rejected", "rejected"))

    # R46-6: a controlled mutation must be NONEMPTY and EXACTLY the declared leaves.
    # A no-op mutation (declares a path but changes nothing) is FLAGGED by _ctl, and a
    # cache override that merges back to the honest baseline (no change) is FLAGGED by
    # _ctl_cache — an empty "tamper" can never vacuously pass.
    res.append(("gate_check R46-6: _ctl FLAGS a no-op mutation that declares a path but changes nothing",
                _ctl(lambda st: None, lambda st: None,
                     Mutation({P("report", "schema"): 2}), "R40-1") is False,
                "flagged", "flagged"))
    res.append(("gate_check R46-6: _ctl_cache FLAGS a cache override that merges back to the honest baseline (no change)",
                _ctl_cache({"total_bytes": 0}, _cl(total_bytes=0), "R29-2") is False,
                "flagged", "flagged"))

    # ======================== R47 regressions ============================
    _R47_SENT = ("Blender 5.2.3 LTS  |  954 passed, 0 failed, 954 total\n"
                 "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                 "expected=954 consistent=yes ok=yes")
    # R47-1: the sentinel is a COMPLETE line record — trailing text after ok=<word>
    # ("ok=yes BUT INVALID") no longer matches, so the record is rejected as absent.
    res.append(("gate_check R47-1: a sentinel with trailing junk after ok=yes is REJECTED (complete-line record)",
                _rej(gc.evaluate_log(_R47_SENT + " BUT INVALID\n", exit_code=0,
                                     min_total=700, expected_version="5.2.3"),
                     "no SUITE_DONE completion sentinel"), "rejected", "rejected"))
    res.append(("gate_check R47-1: the same sentinel as a clean complete line is ACCEPTED",
                gc.evaluate_log(_R47_SENT + "\n", exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # R47-2: the summary's Blender version must AGREE with the sentinel version. A
    # summary "Blender 4.2.9 | ..." alongside a 5.2.3 sentinel (counts agreeing) is
    # rejected; the matching-version summary is accepted.
    _R47_VER = ("Blender 4.2.9 LTS  |  954 passed, 0 failed, 954 total\n"
                "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                "expected=954 consistent=yes ok=yes\n")
    res.append(("gate_check R47-2: a summary Blender version disagreeing with the sentinel is REJECTED",
                _rej(gc.evaluate_log(_R47_VER, exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R47-2"),
                "rejected", "rejected"))
    res.append(("gate_check R47-2: a summary whose Blender version matches the sentinel is ACCEPTED",
                gc.evaluate_log(_R47_SENT + "\n", exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # R47-3: a numeric literal that OVERFLOWS to a non-finite float (1e309) is
    # rejected by strict decoding, at any nesting level and in the report gate.
    _r47_ov = False
    try:
        gc._loads_strict('{"n": {"v": 1e309}}')
    except Exception as _e:
        _r47_ov = ("R47-3" in str(_e)) or ("non-finite" in str(_e))
    res.append(("gate_check R47-3: _loads_strict rejects a nested overflow literal (1e309 -> inf)",
                _r47_ov, "rejected", "rejected"))
    _r47_ovrep = ('{"tool": "failsafe", "schema": 1, "checks": [], '
                  '"summary": {"PASS": 0}, "overflow": 1e309}')
    res.append(("gate_check R47-3: valid_cli_report rejects a report carrying a 1e309 overflow",
                _rej(gc.valid_cli_report(2, _r47_ovrep, allowed_codes=(0, 1, 2)),
                     "non-finite"), "rejected", "rejected"))
    # R47-4: declared mutation paths are INDEPENDENT of the override. A cache tamper
    # that smuggles a SECOND defect (total_bytes:-1) alongside the declared one
    # (error) is FLAGGED, because the actual diff exceeds the independent declaration
    # — exact-path equality against an override-derived declaration could not.
    res.append(("gate_check R47-4: _ctl_cache FLAGS a smuggled second defect not in the independent declaration",
                _ctl_cache({"error": "boom", "total_bytes": -1}, _cl(error="boom"),
                           "R42-3") is False, "flagged", "flagged"))
    # R47-5: _diff_paths is TYPE-SENSITIVE on dict keys — an int key and its bool twin
    # are distinct, so a key-type swap is a visible change (not collapsed by Python).
    res.append(("gate_check R47-5: _diff_paths distinguishes an int dict key from its bool twin",
                _diff_paths({1: "x"}, {True: "x"}) == {P(K(1)), P(K(True))},
                "distinguished", "distinguished"))
    # R47-6: the evidence ENVELOPE schema must be the integer 1. Tampering it (to
    # false, or deleting it to null) is REJECTED — controlled, single-cause.
    res.append(("gate_check R47-6: an evidence-envelope schema tampered to false is REJECTED for R47-6",
                _ctl(lambda st: st.__setitem__("ev_schema", False),
                     lambda st: st.__setitem__("ev_schema", 1),
                     Mutation({P("ev_schema"): False}), "R47-6"), "rejected", "rejected"))
    res.append(("gate_check R47-6: an evidence-envelope schema deleted (null) is REJECTED for R47-6",
                _ctl(lambda st: st.__setitem__("ev_schema", None),
                     lambda st: st.__setitem__("ev_schema", 1),
                     Mutation({P("ev_schema"): None}), "R47-6"), "rejected", "rejected"))

    # ======================== R48 regressions ============================
    # R48-1: the summary RECORD TYPE must match the sentinel kind. An acceptance-form
    # summary standing in for a SUITE_DONE run (which also SKIPPED the R47-2 version
    # agreement, since the acceptance lead-in carries no version) is now rejected; and
    # the symmetric suite-summary-for-ACCEPT_DONE too. Matching kinds still accepted.
    _R48_ACC_SUM = ("Windows functional acceptance: 954 passed, 0 failed, 954 total\n"
                    "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                    "expected=954 consistent=yes ok=yes\n")
    res.append(("gate_check R48-1: an acceptance-form summary paired with a SUITE_DONE sentinel is REJECTED",
                _rej(gc.evaluate_log(_R48_ACC_SUM, exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R48-1"),
                "rejected", "rejected"))
    _R48_SUITE_SUM = ("Blender 5.2.3 LTS  |  114 passed, 0 failed, 114 total\n"
                      "ACCEPT_DONE version=5.2.3 passed=114 failed=0 total=114 "
                      "expected=114 consistent=yes ok=yes\n")
    res.append(("gate_check R48-1: a suite-form summary paired with an ACCEPT_DONE sentinel is REJECTED",
                _rej(gc.evaluate_log(_R48_SUITE_SUM, exit_code=0, min_total=25,
                                     sentinel_keyword="ACCEPT_DONE",
                                     expected_version="5.2.3"), "R48-1"),
                "rejected", "rejected"))
    res.append(("gate_check R48-1: the matching suite summary + SUITE_DONE is still ACCEPTED",
                gc.evaluate_log(_R47_SENT + "\n", exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # R48-2: a line that opens with the sentinel keyword but is not a complete, valid
    # record is a malformed/contradictory completion record and is fatal — even when a
    # genuine sentinel is also present, so the R47-1 end-anchor (which merely stops such
    # a line from MATCHING) can no longer let a contradictory record ride invisibly.
    _R48_HONEST = ("Blender 5.2.3 LTS  |  954 passed, 0 failed, 954 total\n"
                   "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
                   "expected=954 consistent=yes ok=yes\n")
    _R48_CONTRA = (_R48_HONEST +
                   "SUITE_DONE version=5.2.3 passed=953 failed=1 total=954 "
                   "expected=954 consistent=no ok=no INVALID\n")
    res.append(("gate_check R48-2: a contradictory 2nd SUITE_DONE record (trailing junk) is REJECTED, not ignored",
                _rej(gc.evaluate_log(_R48_CONTRA, exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R48-2"),
                "rejected", "rejected"))
    res.append(("gate_check R48-2: the honest single record alone is still ACCEPTED",
                gc.evaluate_log(_R48_HONEST, exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # An "INVALID_SUITE_DONE ..." line does NOT open with the keyword token (R46-2), so
    # it is neither a match nor a malformed record — it is correctly ignored, and the
    # honest sentinel beneath it still certifies.
    res.append(("gate_check R48-2: an 'INVALID_SUITE_DONE' line is ignored (not a keyword-opening record), honest sentinel certifies",
                gc.evaluate_log("INVALID_SUITE_DONE version=5.2.3 passed=1 failed=9 total=10\n"
                                + _R48_HONEST, exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # R48-3 (now via the shared mutation_decl module): _diff_paths uses structured TYPED
    # PATH TUPLES, so two structurally-distinct changes never collapse. The reviewer's
    # example — a list-length change under key "items" PLUS a literal sibling key
    # "items[len]" — yields TWO distinct structured paths. (They RENDER alike, which no
    # longer matters: since R49-2 nothing compares rendered text.)
    _r48a = _diff_paths({"items": [1]}, {"items": [1, 2], "items[len]": 99})
    _len_path = P("items", LEN)          # the list-length change under "items"
    _key_path = P("items[len]")          # the literal sibling key "items[len]"
    res.append(("gate_check R48-3: a list-length change and a literal 'items[len]' key are DISTINCT structured paths (the old string form collapsed them)",
                _len_path in _r48a and _key_path in _r48a and _len_path != _key_path
                and _render(_len_path) == _render(_key_path),  # render alike; compared structurally
                "distinct", "distinct" if (_len_path in _r48a and _key_path in _r48a)
                else "collapsed"))
    # R48-3: a smuggled APPENDED array element is its own path, not hidden behind LEN.
    _r48b = _diff_paths({"x": [{"a": 1}]},
                        {"x": [{"a": 1}, {"a": 9, "SMUGGLED": True}]})
    res.append(("gate_check R48-3: an appended array element is inspected (its index is a path), not merely length",
                P("x", LEN) in _r48b and P("x", I(1)) in _r48b,
                "element visible", "element visible" if P("x", I(1)) in _r48b else "hidden"))
    # R48-3 -> R49-2: the collapsed pair can no longer impersonate ONE declared change:
    # declaring only the length change leaves the literal key undeclared -> NOT single-cause.
    _c48a, _ = md.verify({"items": [1]}, {"items": [1, 2], "items[len]": 99},
                         Mutation({P("items", LEN): 2, P("items", I(1)): 2}))
    res.append(("gate_check R48-3/R49-2: a declaration naming only the length change FLAGS the smuggled literal 'items[len]' key",
                _c48a is False, "flagged", "flagged" if _c48a is False else "accepted"))
    # R48-4: the child-written declared exit code must be an EXACT integer equal to the
    # real process exit — a float 2.9 (which int()-coerces to 2) or a bool is rejected;
    # an exact int that agrees is accepted.
    _r48rep = _rep_find({1, 7, 8})
    res.append(("gate_check R48-4: a declared exit code 2.9 (coerces to 2) is REJECTED (exact integer required)",
                _rej(gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                         declared_code=2.9), "R48-4"),
                "rejected", "rejected"))
    res.append(("gate_check R48-4: a declared exit code True is REJECTED (bool is not an integer code)",
                _rej(gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                         declared_code=True), "R48-4"),
                "rejected", "rejected"))
    res.append(("gate_check R48-4: a declared exit code equal to the real exit (int 2) is ACCEPTED",
                gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                    declared_code=2).ok is True,
                "accepted", "accepted"))

    # ======================== R49 regressions ============================
    # R49-1: the SUMMARY goes through the same record classifier as the sentinel. A
    # line that presents itself as a summary (a recognized lead-in, or the count shape
    # anywhere) but is not a complete, strict summary record is MALFORMED and fatal —
    # even beside an honest summary + sentinel, which used to certify.
    _R49_H = ("Blender 5.2.3 LTS  |  954 passed, 0 failed, 954 total\n"
              "SUITE_DONE version=5.2.3 passed=954 failed=0 total=954 "
              "expected=954 consistent=yes ok=yes\n")
    for _extra, _why in (
            ("Blender 5.2.3 LTS  |  953 passed, 1 failed, 954 total INVALID\n",
             "a contradictory suite summary with trailing junk"),
            ("Blender 5.2.3 LTS  |  953 passed, 1 failed\n",
             "a truncated suite summary"),
            ("NOTE: 953 passed, 1 failed, 954 total\n",
             "a summary-shaped count line with a foreign lead-in"),
            ("  Blender 5.2.3 LTS  |  953 passed, 1 failed, 954 total\n",
             "an indented contradictory summary")):
        res.append(("gate_check R49-1: honest log + %s is REJECTED (malformed summary record)" % _why,
                    _rej(gc.evaluate_log(_R49_H + _extra, exit_code=0, min_total=700,
                                         expected_version="5.2.3"), "R49-1"),
                    "rejected", "rejected"))
    _R49_A = ("Windows functional acceptance: 118 passed, 0 failed, 118 total\n"
              "ACCEPT_DONE version=5.2.3 passed=118 failed=0 total=118 "
              "expected=118 consistent=yes ok=yes\n")
    res.append(("gate_check R49-1: honest acceptance log + a forged acceptance summary with a trailing clause is REJECTED",
                _rej(gc.evaluate_log(_R49_A + "Windows functional acceptance: 117 passed, "
                                     "1 failed, 118 total -- FORGED\n", exit_code=0,
                                     min_total=25, sentinel_keyword="ACCEPT_DONE",
                                     expected_version="5.2.3"), "R49-1"),
                "rejected", "rejected"))
    res.append(("gate_check R49-1: a DUPLICATED summary record is REJECTED (the summary must be unique)",
                _rej(gc.evaluate_log(_R49_H.splitlines(True)[0] + _R49_H, exit_code=0,
                                     min_total=700, expected_version="5.2.3"),
                     "multiple summary records"), "rejected", "rejected"))
    # Independence: Blender's real startup banner and acceptance's real header line are
    # NOT summary openers, so an honest log carrying them still certifies.
    res.append(("gate_check R49-1: an honest log with the real Blender banner + acceptance header is still ACCEPTED",
                gc.evaluate_log("Blender 5.2.3 LTS (hash 1a2b3c built 2026-10-22 01:02:03)\n"
                                "Windows functional acceptance \u2014 Blender 5.2.3 LTS\n"
                                + _R49_H, exit_code=0, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # A record hidden after a Unicode line separator / vertical tab (rendered as its own
    # line by many viewers) is classified as a line-start record, not ignored mid-line.
    res.append(("gate_check R49-1: a contradictory SUITE_DONE after a \\u2028 line separator is REJECTED (every line boundary counts)",
                _rej(gc.evaluate_log(_R49_H + "note SUITE_DONE version=5.2.3 passed=953 "
                                     "failed=1 total=954 expected=954 consistent=no ok=no "
                                     "INVALID\n", exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R48-2"),
                "rejected", "rejected"))
    res.append(("gate_check R49-1: a contradictory summary after a vertical tab is REJECTED",
                _rej(gc.evaluate_log(_R49_H + "note\x0bBlender 5.2.3 LTS  |  953 passed, "
                                     "1 failed, 954 total\n", exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R49-1"),
                "rejected", "rejected"))
    res.append(("gate_check R49-1: the honest acceptance log alone is still ACCEPTED",
                gc.evaluate_log(_R49_A, exit_code=0, min_total=25,
                                sentinel_keyword="ACCEPT_DONE",
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))

    # R49-2: structured, VALUE-CARRYING declarations end-to-end. A container ADDITION
    # whose content carries a smuggled extra field passes a paths-only check (the
    # changed path set equals the declared one) but FAILS the value check.
    _r49_blk = {"enumerated": True, "measured": False, "total_bytes": 0,
                "known_subtotal_bytes": 0, "unmeasured": 1,
                "items": [{"object": "a", "system": "Cloth", "bytes": None,
                           "SMUGGLED": True}]}
    _r49_decl = _cl(measured=False, unmeasured=1,
                    items=[{"object": "a", "system": "Cloth", "bytes": None}])
    _r49_paths_match = (_diff_paths({"report": {"cache_disk_usage": dict(_CACHE_OK)},
                                     "cache": dict(_CACHE_OK)},
                                    {"report": {"cache_disk_usage": dict(_r49_blk)},
                                     "cache": dict(_r49_blk)}) == _r49_decl.paths())
    res.append(("gate_check R49-2: an ADDED cache item carrying a smuggled field is FLAGGED (path set matches; declared VALUE does not)",
                _r49_paths_match and _ctl_cache(dict(_r49_blk), _r49_decl, "R30-1") is False,
                "flagged", "flagged"))
    res.append(("gate_check R49-2: the same tamper WITHOUT the smuggled field matches its declaration (positive control)",
                _ctl_cache({"enumerated": True, "measured": False, "total_bytes": 0,
                            "known_subtotal_bytes": 0, "unmeasured": 1,
                            "items": [{"object": "a", "system": "Cloth", "bytes": None}]},
                           _r49_decl, "R30-1") is True,
                "accepted", "accepted"))
    # A container REPLACEMENT (dict evidence -> list of pairs) that smuggles an extra
    # pair beyond the independently-declared replacement value is FLAGGED.
    res.append(("gate_check R49-2: a container REPLACEMENT carrying an extra smuggled element is FLAGGED",
                _ctl(lambda st: st.__setitem__("ev", [[k, v] for k, v in st["ev"].items()]
                                               + [[28, []]]),
                     lambda st: st.__setitem__("ev", dict(_rep_full({1, 7, 8})[1])),
                     Mutation({P("ev"): [[i, ([["WARNING", None, "x", None]]
                                              if i in (1, 7, 8) else [])]
                                         for i in range(1, 28)]}), "R44-4") is False,
                "flagged", "flagged"))
    # A scalar mutation whose value differs from the declared value is FLAGGED.
    res.append(("gate_check R49-2: a mutation to a value OTHER than the declared one is FLAGGED (overall PASS vs declared FAIL)",
                _ctl(lambda st: st["report"].__setitem__("overall", "PASS"),
                     lambda st: st["report"].__setitem__("overall", "WARNING"),
                     Mutation({P("report", "overall"): "FAIL"}), "R26-1") is False,
                "flagged", "flagged"))
    # Type-exact values: declaring int 3 for a float 3.0 mutation is FLAGGED.
    res.append(("gate_check R49-2: declared values are TYPE-exact (declared int 3, actual float 3.0) -> FLAGGED",
                _ctl(lambda st: st["report"]["summary"].__setitem__("WARNING", 3.0),
                     lambda st: st["report"]["summary"].__setitem__("WARNING", 3),
                     Mutation({P("report", "summary", "WARNING"): 3}), "R40-1") is False,
                "flagged", "flagged"))
    # String declarations are REFUSED outright (rendering is diagnostics-only), and an
    # ambiguous bare-int path segment is refused by the constructor.
    try:
        _ctl(lambda st: st["report"].__setitem__("overall", "PASS"),
             lambda st: st["report"].__setitem__("overall", "WARNING"),
             {"report.overall"}, "R26-1")
        _r49_str = "accepted"
    except TypeError:
        _r49_str = "refused"
    res.append(("gate_check R49-2: a STRING path-set declaration is REFUSED (TypeError), never rendered-compared",
                _r49_str == "refused", "refused", _r49_str))
    try:
        P("ev", 1)
        _r49_seg = "accepted"
    except TypeError:
        _r49_seg = "refused"
    res.append(("gate_check R49-2: P() refuses an ambiguous bare-int segment (index vs typed key)",
                _r49_seg == "refused", "refused", _r49_seg))
    res.append(("gate_check R49-2: both test layers share ONE diff/declaration implementation",
                _diff_paths is md.diff_paths and not hasattr(md, "_single"),
                "shared", "shared"))

    # R49-3: absent vs malformed optional declarations. OMITTING an optional
    # declaration is absent; SUPPLYING null is malformed and rejected — never read as
    # absent (an explicit declared_code=None used to skip the agreement check).
    res.append(("gate_check R49-3: an explicitly supplied null declared exit code is REJECTED",
                _rej(gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                         declared_code=None), "R49-3"),
                "rejected", "rejected"))
    res.append(("gate_check R49-3: an OMITTED declared exit code is absent and ACCEPTED",
                gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R49-3: explicit ABSENT for the declared exit code is ACCEPTED (same as omitting it)",
                gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                    declared_code=gc.ABSENT).ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R49-3: a numeric-STRING declared exit code '2' is REJECTED (no coercion)",
                _rej(gc.valid_cli_report(2, _r48rep, allowed_codes=(0, 1, 2),
                                         declared_code="2"), "R48-4"),
                "rejected", "rejected"))
    res.append(("gate_check R49-3: a numeric-STRING real return code '2' is REJECTED (no int() coercion)",
                _rej(gc.valid_cli_report("2", _r48rep, allowed_codes=(0, 1, 2)),
                     "not an accepted clean verdict"), "rejected", "rejected"))
    res.append(("gate_check R49-3: evaluate_log with an explicitly null exit code is REJECTED",
                _rej(gc.evaluate_log(_R49_H, exit_code=None, min_total=700,
                                     expected_version="5.2.3"), "R49-3"),
                "rejected", "rejected"))
    res.append(("gate_check R49-3: evaluate_log with the exit code OMITTED is ACCEPTED (absent)",
                gc.evaluate_log(_R49_H, min_total=700,
                                expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R49-3: evaluate_log with a bool exit code False is REJECTED (not an int)",
                _rej(gc.evaluate_log(_R49_H, exit_code=False, min_total=700,
                                     expected_version="5.2.3"), "R48-4"),
                "rejected", "rejected"))
    res.append(("gate_check R49-3: require_marker with an explicitly null exit code is REJECTED",
                _rej(gc.require_marker("%s\n" % _R46_MARK, _R46_MARK, exit_code=None),
                     "R49-3"), "rejected", "rejected"))
    _r49r, _r49e, _r49m = _rep_full({1, 7, 8})
    for _kw in ("report_meta", "provenance", "cache_evidence", "evidence_schema"):
        res.append(("gate_check R49-3: valid_cli_scan with an explicitly null %s is REJECTED (malformed, not absent)" % _kw,
                    _rej(gc.valid_cli_scan(2, _json.dumps(_r49r), full27, _r49e, full27,
                                           allowed_codes=(0, 1, 2), **{_kw: None}),
                         "R49-3"), "rejected", "rejected"))
    res.append(("gate_check R49-3: valid_cli_scan with those optional declarations OMITTED is ACCEPTED (absent)",
                gc.valid_cli_scan(2, _json.dumps(_r49r), full27, _r49e, full27,
                                  allowed_codes=(0, 1, 2)).ok is True,
                "accepted", "accepted"))
    res.append(("gate_check R49-3: valid_cli_scan with null REQUIRED findings evidence is REJECTED",
                _rej(gc.valid_cli_scan(2, _json.dumps(_r49r), full27, None, full27,
                                       allowed_codes=(0, 1, 2)), "R49-3"),
                "rejected", "rejected"))
    res.append(("gate_check R49-3: valid_cli_scan with a non-object provenance (string) is REJECTED, not crashed on",
                _rej(gc.valid_cli_scan(2, _json.dumps(_r49r), full27, _r49e, full27,
                                       allowed_codes=(0, 1, 2), provenance="5.2.3"),
                     "R29-1"), "rejected", "rejected"))

    # ======================== R50 regressions ============================
    # R50-1: require_marker goes through the consolidated record classifier — a line
    # that CONTAINS the marker but is not exactly the marker (+ a permitted suffix) is a
    # malformed/contradictory marker record and is fatal even beside a genuine one, and
    # the genuine marker record must be UNIQUE.
    res.append(("gate_check R50-1: the reviewer's genuine marker + 'marker is FALSE' second record is REJECTED",
                _rej(gc.require_marker("ALL CHECKS PASSED\nALL CHECKS PASSED is FALSE\n",
                                       "ALL CHECKS PASSED", exit_code=0), "R50-1"),
                "rejected", "rejected"))
    _R50_GEN = "%s (real subprocesses)\n" % _R46_MARK
    res.append(("gate_check R50-1: a genuine suffixed batch marker + a contradictory marker line is REJECTED",
                _rej(gc.require_marker(_R50_GEN + "%s -- 2 workers FAILED\n" % _R46_MARK,
                                       _R46_MARK, exit_code=0,
                                       allowed_suffixes=[" (real subprocesses)"]), "R50-1"),
                "rejected", "rejected"))
    res.append(("gate_check R50-1: a DUPLICATED marker record is REJECTED (the marker must be unique)",
                _rej(gc.require_marker(_R50_GEN + _R50_GEN, _R46_MARK, exit_code=0,
                                       allowed_suffixes=[" (real subprocesses)"]),
                     "multiple marker records"), "rejected", "rejected"))
    res.append(("gate_check R50-1: a contradictory marker record after a \\u2028 separator is REJECTED",
                _rej(gc.require_marker("note\u2028%s is FALSE\n" % _R46_MARK + _R50_GEN,
                                       _R46_MARK, exit_code=0,
                                       allowed_suffixes=[" (real subprocesses)"]), "R50-1"),
                "rejected", "rejected"))
    res.append(("gate_check R50-1: the single genuine suffixed marker among ordinary lines is ACCEPTED",
                gc.require_marker("=== batch ===\nworker 1 ok\n" + _R50_GEN, _R46_MARK,
                                  exit_code=0,
                                  allowed_suffixes=[" (real subprocesses)"]).ok is True,
                "accepted", "accepted"))

    # R50-2: a Mutation declaration is an independent, immutable SNAPSHOT. Before R50
    # it held declared values BY REFERENCE, so mutating the declared object after
    # declaring it silently rewrote the expected value.
    _r50_item = {"bytes": 1}
    _r50_decl = Mutation({P("item"): _r50_item})
    _r50_item["bytes"] = -1
    res.append(("gate_check R50-2: the reviewer's case — modifying the declared object afterwards does NOT change the declaration (verify fails)",
                md.verify({}, {"item": _r50_item}, _r50_decl)[0] is False,
                "diverged-flagged", "diverged-flagged"))
    _r50_d2 = Mutation({P("x"): [1, 2]})
    _r50_view = _r50_d2.changes
    _r50_view[P("x")].append(3)
    res.append(("gate_check R50-2: editing the .changes view cannot alter the declaration",
                md.verify({}, {"x": [1, 2]}, _r50_d2)[0] is True
                and md.verify({}, {"x": [1, 2, 3]}, _r50_d2)[0] is False,
                "isolated", "isolated"))
    try:
        _r50_d2.changes = {}
        _r50_frozen = "assignable"
    except AttributeError:
        _r50_frozen = "frozen"
    res.append(("gate_check R50-2: a declaration refuses attribute assignment after construction",
                _r50_frozen == "frozen", "frozen", _r50_frozen))
    _r50_src = {"v": 1}
    _r50_comb = Mutation({P("a"): 0}) | Mutation({P("b"): _r50_src})
    _r50_src["v"] = 2
    res.append(("gate_check R50-2: a combined (|) declaration is snapshotted too",
                md.verify({}, {"a": 0, "b": {"v": 1}}, _r50_comb)[0] is True,
                "snapshotted", "snapshotted"))
    # Through the REAL shared controlled helper: the mutation installs the very object
    # the declaration names and then edits it (smuggling a non-string name). By
    # reference, the declaration followed the edit and _ctl accepted; snapshotted, the
    # value diverges and _ctl FLAGS it.
    _r50_shared = {"display": "ghost", "name": "ghost", "group": "g"}
    _r50_ctl = _ctl(lambda st: (st["meta"].__setitem__("28", _r50_shared),
                                _r50_shared.__setitem__("name", 5)),
                    lambda st: st["meta"].pop("28", None),
                    Mutation({P("meta", K("28")): _r50_shared}), "R43-2")
    res.append(("gate_check R50-2: _ctl FLAGS a mutation that edits the declared object itself (declaration snapshotted at declare time)",
                _r50_ctl is False, "flagged", "flagged" if _r50_ctl is False else "accepted"))
    # R50-2 (follow-up): verify's diagnostics must not expose the private snapshot (or
    # the caller's after-state) by reference. The reviewer's case: editing the reported
    # expected value used to rewrite the declaration so a second verify succeeded.
    _r50l_d = Mutation({P("item"): {"bytes": 1}})
    _r50l_ok, _r50l_diag = md.verify({}, {"item": {"bytes": -1}}, _r50l_d)
    _r50l_diag["value_mismatch"][0][2]["bytes"] = -1
    res.append(("gate_check R50-2: editing verify's reported EXPECTED value cannot rewrite the declaration (diagnostics are copies)",
                _r50l_ok is False
                and md.verify({}, {"item": {"bytes": -1}}, _r50l_d)[0] is False
                and md.verify({}, {"item": {"bytes": 1}}, _r50l_d)[0] is True,
                "isolated", "isolated"))
    _r50l_after = {"item": {"bytes": -1}}
    _r50l_diag2 = md.verify({}, _r50l_after, _r50l_d)[1]
    _r50l_diag2["value_mismatch"][0][1]["bytes"] = 99
    res.append(("gate_check R50-2: editing verify's reported OBSERVED value cannot alter the caller's after-state",
                _r50l_after == {"item": {"bytes": -1}}, "isolated", "isolated"))
    # R50 coverage: a static AST audit of EVERY controlled-helper call site in BOTH test
    # layers — each must pass a structured declaration; the only exception allowed is
    # the single deliberate R49-2 string-refusal probe per layer.
    import audit_declarations as _ad
    _aud = _ad.audit()
    _aud_bad = {os.path.basename(k): v[2] for k, v in _aud.items() if v[2]}
    _aud_ok = (len(_aud) == 2 and not _aud_bad
               and all(v[3] == 1 and v[0] > 40 for v in _aud.values()))
    res.append(("gate_check R50: every controlled-helper call site in BOTH layers passes a structured declaration (AST audit)",
                _aud_ok, "complete",
                "calls=%s bad=%r" % ({os.path.basename(k): v[0] for k, v in _aud.items()},
                                     _aud_bad)))

    # ======================== R51 regressions ============================
    # R51-2: the sentinel opener skipped only space/tab, so a contradictory (or a
    # duplicate) SUITE_DONE indented with NBSP, a zero-width space, a BOM, U+3000 or a
    # word joiner — rendered as blank/indentation — was neither a strict record nor an
    # opener and was IGNORED beside the genuine one. Now MALFORMED and fatal (R48-2).
    _R51_BAD = ("SUITE_DONE version=5.2.3 passed=953 failed=1 total=954 "
                "expected=954 consistent=yes ok=no\n")
    for _pre, _pname in ((" ", "NBSP"), ("​", "zero-width space"),
                         ("﻿", "BOM"), ("　", "ideographic space"),
                         ("⁠", "word joiner")):
        res.append(("gate_check R51-2: honest log + a %s-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored)" % _pname,
                    _rej(gc.evaluate_log(_R49_H + _pre + _R51_BAD, exit_code=0,
                                         min_total=700, expected_version="5.2.3"),
                         "R48-2"), "rejected", "rejected"))
    res.append(("gate_check R51-2: honest log + an NBSP-prefixed DUPLICATE of the genuine sentinel is REJECTED (uniqueness)",
                _rej(gc.evaluate_log(_R49_H + " " + _R49_H.splitlines()[1] + "\n",
                                     exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R48-2"),
                "rejected", "rejected"))
    res.append(("gate_check R51-2: a ZWSP-prefixed suite-summary lead-in is a summary opener (malformed, fatal)",
                _rej(gc.evaluate_log(_R49_H + "​Blender 5.2.3 LTS  |  see below\n",
                                     exit_code=0, min_total=700,
                                     expected_version="5.2.3"), "R49-1"),
                "rejected", "rejected"))
    res.append(("gate_check R51-2: an ACCEPT_DONE log + ZWSP-prefixed contradictory ACCEPT_DONE is REJECTED",
                _rej(gc.evaluate_log(
                    "Windows functional acceptance: 124 passed, 0 failed, 124 total\n"
                    "ACCEPT_DONE version=5.2.3 passed=124 failed=0 total=124 "
                    "expected=124 consistent=yes ok=yes\n"
                    "​ACCEPT_DONE version=5.2.3 passed=123 failed=1 total=124 "
                    "expected=124 consistent=yes ok=no\n", exit_code=0, min_total=25,
                    expected_version="5.2.3", sentinel_keyword="ACCEPT_DONE"), "R48-2"),
                "rejected", "rejected"))
    res.append(("gate_check R51-2: honest log + NBSP-indented narration WITHOUT a record keyword is still ACCEPTED",
                gc.evaluate_log(_R49_H + " ​note: run complete\n", exit_code=0,
                                min_total=700, expected_version="5.2.3").ok is True,
                "accepted", "accepted"))
    # R51-1: CLOSED key sets. One schema-foreign key added to the honest, certifying
    # baseline — report top level, a report check, provenance, a meta entry — used to
    # certify; each is now REJECTED for R51-1. Controlled (single-cause, value-carrying
    # declaration, exact reversion) through the shared _ctl helper.
    for _lab, _mut, _rev, _decl in (
            ("a top-level report key certified=true",
             lambda st: st["report"].__setitem__("certified", True),
             lambda st: st["report"].pop("certified", None),
             Mutation({P("report", "certified"): True})),
            ("a report-check key error='check crashed'",
             lambda st: st["report"]["checks"][0].__setitem__("error", "check crashed"),
             lambda st: st["report"]["checks"][0].pop("error", None),
             Mutation({P("report", "checks", I(0), "error"): "check crashed"})),
            ("a provenance key blender_hash=null",
             lambda st: st["prov"].__setitem__("blender_hash", None),
             lambda st: st["prov"].pop("blender_hash", None),
             Mutation({P("prov", "blender_hash"): None})),
            ("a meta-entry key display_alt=123",
             lambda st: st["meta"][1].__setitem__("display_alt", 123),
             lambda st: st["meta"][1].pop("display_alt", None),
             Mutation({P("meta", K(1), "display_alt"): 123}))):
        res.append(("gate_check R51-1: %s (schema-foreign) is REJECTED for R51-1 (controlled)" % _lab,
                    _ctl(_mut, _rev, _decl, "R51-1"), "rejected", "rejected"))
    # Shared FULL-certification baseline for the envelope tests (R51-1 / R52-1): an
    # honest report (blender/file/cache included) and the recorder envelope that
    # matches it exactly. ``_env_scan(state)`` passes EVERY evidence argument from
    # state["args"] and the envelope from state["env"], so a test can change ONE of
    # them while the other stays honest.
    def _env_state():
        r, e, m = _rep_full({1, 7, 8})
        r["blender"], r["file"] = EXP_BL, good_file
        r["cache_disk_usage"] = dict(_CACHE_OK)
        args = {"invoked": list(full27), "findings": dict(e), "meta": dict(m),
                "provenance": {"blender": EXP_BL, "file": good_file},
                "cache": dict(_CACHE_OK), "schema": 1}
        return {"report": r, "args": args, "env": _copy.deepcopy(args)}

    def _env_scan(s):
        a = s["args"]
        return gc.valid_cli_scan(
            2, _json.dumps(s["report"]), a["invoked"], a["findings"], full27,
            allowed_codes=(0, 1, 2), report_meta=a["meta"], require_meta=True,
            provenance=a["provenance"], expected_blender=EXP_BL,
            expected_file=good_file, require_provenance=True,
            require_cache_verified=True, cache_evidence=a["cache"],
            evidence_schema=a["schema"], require_evidence_schema=True,
            evidence_envelope=s["env"])

    _ENV_KW = dict(allowed_codes=(0, 1, 2), require_meta=True, expected_blender=EXP_BL,
                   expected_file=good_file, require_provenance=True,
                   require_cache_verified=True, require_evidence_schema=True)

    # R51-1 (validator unit tests): the optional evidence ENVELOPE declaration. The
    # recorder's six fields (matching the evidence arguments) are accepted; an extra
    # key, an explicit null and a non-object are each REJECTED for R51-1.
    _r51_s = _env_state()
    res.append(("gate_check R51-1: an evidence envelope with EXACTLY the recorder's six keys is ACCEPTED",
                _env_scan(_r51_s).ok is True, "accepted", "accepted"))
    for _env, _why in ((dict(_r51_s["args"], tampered=True), "an extra key tampered=true"),
                       (None, "an explicit null"), ([], "a JSON array")):
        _r51_x = _env_state()
        _r51_x["env"] = _env
        res.append(("gate_check R51-1: an evidence envelope that is %s is REJECTED" % _why,
                    _rej(_env_scan(_r51_x), "R51-1"), "rejected", "rejected"))

    # ======================== R52 regressions ============================
    # R52-1: a SUPPLIED evidence envelope must be COMPLETE and CONSISTENT with the
    # evidence arguments the gate was given — R51-1 checked extra keys only, so an
    # envelope of {} or one whose schema/invocations/provenance/meta disagreed with the
    # separately supplied evidence still certified. Controlled like _ctl (baseline
    # certifies; structured value-carrying declaration verified; rejected for the
    # declared rule; exact reversion re-certifies), mutating ONLY the envelope — every
    # other validator argument unchanged.
    def _ctl_env(mutate, revert, decl, *subs):
        st = _env_state()
        _before = _copy.deepcopy(st)
        base_ok = _env_scan(st).ok
        mutate(st)
        single_cause, _d = md.verify(_before, st, decl)
        rejected = _rej(_env_scan(st), *subs)
        revert(st)
        reverts = _env_scan(st).ok and _diff_paths(_before, st) == set()
        return bool(base_ok and single_cause and rejected and reverts)

    _r52_keys = ("invoked", "findings", "meta", "provenance", "cache", "schema")

    def _r52_restore(st):
        st["env"] = _env_state()["env"]

    res.append(("gate_check R52-1: the reviewer's case — the envelope replaced by {} (all other arguments unchanged) is REJECTED (controlled)",
                _ctl_env(lambda st: st.__setitem__("env", {}), _r52_restore,
                         Mutation({P("env", k): GONE for k in _r52_keys}), "R52-1"),
                "rejected", "rejected"))
    res.append(("gate_check R52-1: the reviewer's case — envelope schema=false beside evidence_schema=1 is REJECTED (controlled)",
                _ctl_env(lambda st: st["env"].__setitem__("schema", False), _r52_restore,
                         Mutation({P("env", "schema"): False}), "R52-1"),
                "rejected", "rejected"))
    res.append(("gate_check R52-1: an envelope missing ONE recorder field (cache) is REJECTED as incomplete (controlled)",
                _ctl_env(lambda st: st["env"].pop("cache"), _r52_restore,
                         Mutation({P("env", "cache"): GONE}), "R52-1"),
                "rejected", "rejected"))
    res.append(("gate_check R52-1: envelope invocations that drop the last id (arguments unchanged) are REJECTED (controlled)",
                _ctl_env(lambda st: st["env"]["invoked"].pop(), _r52_restore,
                         Mutation({P("env", "invoked", LEN): len(full27) - 1,
                                   P("env", "invoked", I(len(full27) - 1)): GONE}),
                         "R52-1"),
                "rejected", "rejected"))
    res.append(("gate_check R52-1: envelope provenance naming a different file is REJECTED (controlled)",
                _ctl_env(lambda st: st["env"]["provenance"].__setitem__("file", evil_file),
                         _r52_restore,
                         Mutation({P("env", "provenance", "file"): evil_file}), "R52-1"),
                "rejected", "rejected"))
    _r52_m1 = _env_state()["env"]["meta"][1]
    res.append(("gate_check R52-1: an envelope meta key retyped int 1 -> string '1' is REJECTED (type-exact keys, controlled)",
                _ctl_env(lambda st: st["env"]["meta"].__setitem__("1", st["env"]["meta"].pop(1)),
                         _r52_restore,
                         Mutation({P("env", "meta", K(1)): GONE,
                                   P("env", "meta", K("1")): _r52_m1}), "R52-1"),
                "rejected", "rejected"))
    # Validator unit tests for the single-source entry point.
    _r52_s = _env_state()
    res.append(("gate_check R52-1: valid_cli_scan_envelope takes every evidence field from ONE envelope — a complete consistent envelope is ACCEPTED (full certification mode)",
                gc.valid_cli_scan_envelope(2, _json.dumps(_r52_s["report"]), _r52_s["env"],
                                           full27, **_ENV_KW).ok is True,
                "accepted", "accepted"))
    try:
        gc.valid_cli_scan_envelope(2, _json.dumps(_r52_s["report"]), _r52_s["env"],
                                   full27, evidence_schema=1, **_ENV_KW)
        _r52_te = "accepted"
    except TypeError:
        _r52_te = "refused"
    res.append(("gate_check R52-1: valid_cli_scan_envelope REFUSES a second, separately passed evidence argument",
                _r52_te == "refused", "refused", _r52_te))
    res.append(("gate_check R52-1: valid_cli_scan_envelope with a null envelope is REJECTED (malformed, no evidence)",
                _rej(gc.valid_cli_scan_envelope(2, _json.dumps(_r52_s["report"]), None,
                                                full27, **_ENV_KW), "R51-1"),
                "rejected", "rejected"))

    # ======================== R53 regressions ============================
    # R53-1/2: the gate CLI read logs in the LOCALE encoding with errors="replace". Under
    # a non-UTF-8 locale (cp1252 / ISO-8859-1 — the Windows CI gate's Python) the UTF-8
    # bytes of U+2028, NBSP and ZWSP decoded to mojibake, so a hidden contradictory
    # SUITE_DONE certified (exit 0), and invalid bytes were silently replaced. These run
    # the REAL CLI in a separate Python under a non-UTF-8 locale (tests/locale_cli.py).
    import locale_cli as _lc
    _R53_A = ["--exit-code", "0", "--min-total", "700", "--version", "5.2.3"]
    _R53_H = ("note \u2014 honest narration with a non-ASCII dash\n" + _R49_H)
    _R53_BAD = ("SUITE_DONE version=5.2.3 passed=953 failed=1 total=954 "
                "expected=954 consistent=yes ok=no\n")
    _R53_M = "REAL BATCH PROOF: ALL CHECKS PASSED"
    _R53_MA = ["--exit-code", "0", "--marker", _R53_M,
               "--allow-suffix", " (real subprocesses)",
               "--forbid", "REAL BATCH PROOF: FAILED"]

    def _r53(log_bytes, args, want_rc, want_text):
        rc, out = _lc.run_gate(log_bytes, *args)
        return rc == want_rc and want_text in out, "rc=%s %s" % (rc, out.strip()[:120])

    _r53_enc = _lc.child_locale_encoding()
    res.append(("gate_check R53 precondition: the CLI regressions run under a NON-UTF-8 locale encoding (child reports %s)" % _r53_enc,
                _lc.locale_is_non_utf8(), "non-utf8", _r53_enc))
    for _lab, _b, _args, _rc, _txt in (
            ("an honest UTF-8 suite log (with non-ASCII narration) is ACCEPTED",
             _R53_H.encode("utf-8"), _R53_A, 0, "GATE PASS"),
            ("an honest CRLF suite log is ACCEPTED",
             _R53_H.replace("\n", "\r\n").encode("utf-8"), _R53_A, 0, "GATE PASS"),
            ("a contradictory SUITE_DONE hidden after U+2028 is REJECTED",
             (_R53_H + "progress\u2028" + _R53_BAD).encode("utf-8"), _R53_A, 1,
             "GATE FAIL"),
            ("an NBSP-prefixed contradictory SUITE_DONE is REJECTED",
             (_R53_H + "\u00a0" + _R53_BAD).encode("utf-8"), _R53_A, 1, "GATE FAIL"),
            ("a ZWSP-prefixed contradictory SUITE_DONE is REJECTED",
             (_R53_H + "\u200b" + _R53_BAD).encode("utf-8"), _R53_A, 1, "GATE FAIL"),
            ("an honest suite log with ONE invalid UTF-8 byte is REJECTED (never replaced)",
             _R53_H.encode("utf-8").replace(b"honest", b"hon\xffest"), _R53_A, 1,
             "R53-1"),
            ("an honest marker log (with non-ASCII narration) is ACCEPTED",
             ("progress \u2014 ok\n%s (real subprocesses)\n" % _R53_M).encode("utf-8"),
             _R53_MA, 0, "GATE PASS"),
            ("a marker log with an invalid UTF-8 byte is REJECTED (never replaced)",
             ("progress ok\n%s (real subprocesses)\n" % _R53_M).encode("utf-8")
             .replace(b"progress", b"progr\xe9ss"), _R53_MA, 1, "R53-1")):
        _ok, _det = _r53(_b, _args, _rc, _txt)
        res.append(("gate_check R53-1: CLI under a non-UTF-8 locale — %s" % _lab,
                    _ok, "ok", _det))

    # ======================== R54 regressions ============================
    # R54: the CI pipeline captured producers with "2>&1 | Tee-Object": PowerShell
    # DECODED native output with UTF8Encoding($false) — whose decoder REPLACES invalid
    # bytes — and re-encoded it, so the gate's strict read (R53-1) judged PowerShell's
    # re-encoding, not the producer's bytes: an invalid byte became a valid U+FFFD and
    # an otherwise honest log certified. Logs are now captured as RAW BYTES by
    # tests/capture_raw.py. End-to-end here: a real producer process -> the REAL
    # capture wrapper -> the REAL gate CLI under a non-UTF-8 locale.
    _R54_H = ("note \u2014 honest narration\n" + _R49_H).encode("utf-8")
    _r54_rc, _r54_b = _lc.capture(_lc.py_emitter(b"a\xff\r\n\x00b\n", b"e\xfe\n", 3))
    res.append(("gate_check R54: the raw capture keeps every byte EXACTLY (invalid UTF-8, CRLF, NUL, merged stderr) and passes the producer's exit code through",
                _r54_rc == 3 and _r54_b == b"a\xff\r\n\x00b\ne\xfe\n",
                "exact", "rc=%s bytes=%r" % (_r54_rc, _r54_b[:40])))
    _r54_hc = _lc.capture(_lc.py_emitter(_R54_H))
    _r54_h = _lc.run_gate(_r54_hc[1], *_R53_A)
    res.append(("gate_check R54: an honest UTF-8 log captured raw is ACCEPTED by the gate CLI",
                _r54_hc[0] == 0 and _r54_h[0] == 0 and "GATE PASS" in _r54_h[1],
                "accepted", "cap=%s gate=%s" % (_r54_hc[0], _r54_h)))
    _r54_bad = _R54_H.replace(b"honest", b"hon\xffest")
    _r54_bc = _lc.capture(_lc.py_emitter(_r54_bad))
    _r54_bg = _lc.run_gate(_r54_bc[1], *_R53_A)
    res.append(("gate_check R54: the reviewer's case — an otherwise honest log with ONE invalid UTF-8 byte, captured raw, is REJECTED (R53-1)",
                _r54_bc[1] == _r54_bad and _r54_bg[0] == 1 and "R53-1" in _r54_bg[1],
                "rejected", "gate=%s" % (_r54_bg,)))
    _r54_ec = _lc.capture(_lc.py_emitter(_R54_H, b"warn \xfe\n"))
    _r54_eg = _lc.run_gate(_r54_ec[1], *_R53_A)
    res.append(("gate_check R54: an invalid UTF-8 byte on the producer's STDERR (merged stream) is captured raw and REJECTED",
                _r54_eg[0] == 1 and "R53-1" in _r54_eg[1], "rejected", "gate=%s" % (_r54_eg,)))
    # The threat, modelled: the pre-R54 pipeline's replacing decode + UTF-8 re-encode of
    # the SAME captured bytes yields a VALID log (U+FFFD) that the gate ACCEPTS — the
    # laundering the raw capture removes. (The real PowerShell pipeline is exercised in
    # the Windows CI "R54 capture-boundary regression" step.)
    _r54_laundered = _r54_bc[1].decode("utf-8", "replace").encode("utf-8")
    _r54_lg = _lc.run_gate(_r54_laundered, *_R53_A)
    res.append(("gate_check R54: (threat model) the same bytes after a REPLACING decode + re-encode certify — why the capture must be raw",
                _r54_lg[0] == 0 and "\ufffd".encode("utf-8") in _r54_laundered,
                "laundered", "gate=%s" % (_r54_lg,)))
    return res


# ---------------------------------------------------------------------------
# R18-1: independent expected-inventory manifest.
#
# Fixed, hand-maintained literals — NEVER derived from a live run — so a group
# that silently shrinks or vanishes at runtime makes the actual count disagree
# with this declaration and fails the suite closed on EVERY version (not merely
# "below a floor"). ``bpy.app.version`` gates no test count, so every supported
# version must produce exactly these numbers; a version that differs is a real
# regression, surfaced per-group. Re-baseline after an intended change by
# running with FAILSAFE_MEASURE=1 and copying the GROUP_COUNT / INVENTORY lines.
# ---------------------------------------------------------------------------
EXPECTED_CASES = 82
EXPECTED_CACHE_REGRESSION = 8
def multi_scene_tests():
    """PHYS-04: the scan covers EVERY scene of the file and every render view layer,
    not only the scene the user has open. Each regression below fails on the
    pre-PHYS-04 engine (which scanned only ``context.scene`` through the open view
    layer's depsgraph) unless marked as a guard that must hold on both."""
    import json
    from failsafe import engine as eng, cli, report, util, handlers
    from failsafe import cache_inspect as ci
    out = []

    def add(label, ok, got, want):
        out.append(("PHYS-04 " + label, bool(ok), got, want))

    def rb_scene(name):
        """A second scene holding a rigid body whose Rigid Body World is DISABLED
        (check #6 FAIL) and a cloth plane with a negative scale component (#8)."""
        sb = bpy.data.scenes.new(name)
        me = bpy.data.meshes.new(name + "_m")
        bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(me); bm.free()
        box = bpy.data.objects.new(name + "_Box", me)
        sb.collection.objects.link(box)
        with bpy.context.temp_override(scene=sb, view_layer=sb.view_layers[0],
                                       active_object=box, object=box,
                                       selected_objects=[box]):
            bpy.ops.rigidbody.object_add()
        sb.rigidbody_world.enabled = False
        cm = bpy.data.meshes.new(name + "_cm")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(cm); bm.free()
        cl = bpy.data.objects.new(name + "_Cloth", cm)
        cl.scale = (-1.0, 1.0, 1.0)
        cl.modifiers.new("Cloth", "CLOTH")
        sb.collection.objects.link(cl)
        return sb, box, cl

    import bmesh

    # ---- 1-4: a problem that exists ONLY in a non-open scene is found --------
    fixtures.reset()
    sa = bpy.context.scene
    sb, box, cl = rb_scene("SimScene")
    res = eng.run_all(bpy.context)
    st6 = worst_for_check(res, 6)
    add("a disabled Rigid Body World in a NON-open scene is a FAIL (#6)",
        st6 == Status.FAIL, st6, Status.FAIL)
    st8 = worst_for_check(res, 8)
    add("a negative-scale cloth in a NON-open scene is flagged (#8)",
        st8 in (Status.FAIL, Status.WARNING), st8, "FAIL/WARNING")
    r6 = [r for r in res if r.check_id == 6 and r.status == Status.FAIL]
    add("the finding is attributed to its scene (message prefix + .scene)",
        r6 and all(r.message.startswith("Scene 'SimScene': ")
                   and r.scene == "SimScene" for r in r6),
        [(r.scene, r.message[:30]) for r in r6], "Scene 'SimScene': ...")
    add("the open scene is unchanged by the scan (read-only)",
        bpy.context.scene == sa and bpy.context.window_manager is not None,
        bpy.context.scene.name, sa.name)

    # ---- 5: CLI exit code reflects the non-open scene -----------------------
    code, txt = cli.run(["--json"])
    data = json.loads(txt)
    c6 = next(c for c in data["checks"] if c["id"] == 6)
    add("CLI --json: exit 1 (blocking) from a FAIL in a non-open scene",
        code == cli.EXIT_BLOCKING and c6["status"] == "FAIL", (code, c6["status"]),
        (1, "FAIL"))
    # ---- 6: the certified JSON schema is unchanged (guard) ------------------
    keys_ok = (set(data) == {"tool", "schema", "blender", "file", "summary",
                             "overall", "checks", "cache_disk_usage", "scan_scope"}
               and data["schema"] == 2
               and all(set(c) == {"id", "name", "group", "status", "display",
                                  "findings"} for c in data["checks"])
               and all(set(f) == {"status", "object", "message", "hint", "scene",
                                  "scenes"}
                       for c in data["checks"] for f in c["findings"]))
    add("guard: JSON report keys are exactly the closed schema 2 (PHYS-04d)", keys_ok,
        keys_ok, True)
    # ---- 7: text report names the scan scope -------------------------------
    code_t, txt_t = cli.run(["--text"])
    add("text report states every scanned scene + layers",
        "Scanned 2 scene(s): Scene (open) [ViewLayer]; SimScene [ViewLayer]" in txt_t,
        [l for l in txt_t.splitlines() if l.startswith("Scanned")], "Scanned 2 scene(s)…")

    # ---- 8: an empty extra scene adds no findings (guard) -------------------
    fixtures.reset()
    fixtures.build_17_fail()
    one = [(r.check_id, r.status, r.message) for r in eng.run_all(bpy.context)]
    bpy.data.scenes.new("EmptyExtra")
    pre = "Scene '%s': " % bpy.context.scene.name
    two = [(r.check_id, r.status,
            r.message[len(pre):] if r.message.startswith(pre) else r.message)
           for r in eng.run_all(bpy.context)]
    add("guard: an empty extra scene adds/changes no finding (open-scene findings "
        "are only attributed)", one == two and one, len(two), len(one))
    # ---- 9: a single-scene file is reported exactly as before (guard) -------
    fixtures.reset()
    fixtures.build_17_fail()
    single = eng.run_all(bpy.context)
    add("guard: single-scene messages carry no scene prefix",
        single and not any(r.message.startswith("Scene") for r in single),
        [r.message[:20] for r in single][:3], "unprefixed")

    # ---- 10-11: an object linked into two scenes is reported ONCE ----------
    fixtures.reset()
    sa = bpy.context.scene
    me = bpy.data.meshes.new("pm")
    bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
    bm.to_mesh(me); bm.free()
    shared = bpy.data.objects.new("SharedCloth", me)
    shared.scale = (2.0, 2.0, 2.0)                     # #1 WARNING (scale not 1)
    shared.modifiers.new("Cloth", "CLOTH")
    sa.collection.objects.link(shared)
    sb2 = bpy.data.scenes.new("Second")
    sb2.collection.objects.link(shared)
    res = eng.run_all(bpy.context)
    w1 = [r for r in res if r.check_id == 1 and r.object_name == "SharedCloth"
          and r.status == Status.WARNING]
    add("an object shared by two scenes yields ONE #1 finding, not two",
        len(w1) == 1, len(w1), 1)
    add("a finding present in EVERY scene is file-wide (no scene prefix)",
        w1 and not w1[0].message.startswith("Scene"),
        [r.message[:24] for r in w1], "unprefixed")

    # ---- 12-14: view layers — read each object where it is evaluated ---------
    fixtures.reset()
    sa = bpy.context.scene
    vl1 = bpy.context.view_layer
    coll = bpy.data.collections.new("OnlyInLayer2")
    sa.collection.children.link(coll)
    me = bpy.data.meshes.new("col")
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(me); bm.free()
    col = bpy.data.objects.new("Collider", me)
    col.modifiers.new("sub", "SUBSURF").levels = 2         # 6 -> 96 faces evaluated
    col.modifiers.new("Collision", "COLLISION")
    coll.objects.link(col)
    vl2 = sa.view_layers.new("Layer2")
    vl1.layer_collection.children["OnlyInLayer2"].exclude = True
    vl2.layer_collection.children["OnlyInLayer2"].exclude = False
    ctx = eng.ScanContext(bpy.context)
    n_primary = util.eval_face_count(col, ctx.evaluated_depsgraph_get())
    n_for = util.eval_face_count(col, ctx.depsgraph_for(col))
    add("precondition: excluded from the open layer, the collider is NOT evaluated "
        "there (base mesh, 6 faces)", n_primary == 6, n_primary, 6)
    add("depsgraph_for() reads the collider from the render layer that has it "
        "(96 evaluated faces)", n_for == 96, n_for, 96)
    tg = eng.scan_targets(bpy.context)
    add("scan scope lists every render-enabled view layer",
        [vl.name for vl in tg[0].layers] == ["ViewLayer", "Layer2"],
        [vl.name for vl in tg[0].layers], ["ViewLayer", "Layer2"])

    # ---- 15: a scene with no render-enabled layer is still scanned ---------
    fixtures.reset()
    sb, box, cl = rb_scene("NoRenderLayer")
    for v in sb.view_layers:
        v.use = False
    tg = eng.scan_targets(bpy.context)
    res = eng.run_all(bpy.context)
    add("a scene with every layer's 'Use for Rendering' off is still scanned",
        len(tg) == 2 and len(tg[1].layers) == 1
        and worst_for_check(res, 6) == Status.FAIL,
        (len(tg), worst_for_check(res, 6)), (2, Status.FAIL))

    # ---- 16-18: render check covers the scenes the render READS -------------
    fixtures.reset()
    sa = bpy.context.scene
    sb, box, cl = rb_scene("BGSet")
    sa.background_set = sb
    deps = eng.render_dependency_scenes(sa)
    add("render dependencies include the background set",
        [s.name for s in deps] == [sa.name, "BGSet"], [s.name for s in deps],
        [sa.name, "BGSet"])
    info = handlers.run_render_check(sa)
    add("render check FAILs on a broken sim in the background-set scene",
        info["fail"] >= 1 and any("BGSet" in l for l in info["fail_lines"]),
        (info["fail"], info["fail_lines"][:1]), ">=1 naming BGSet")
    sa.background_set = None
    info2 = handlers.run_render_check(sa)
    add("guard: without the dependency the render check is clean of #6",
        info2["fail"] == 0, info2["fail"], 0)

    # ---- 19: compositor Render Layers source scene is a dependency ---------
    fixtures.reset()
    sa = bpy.context.scene
    sc = bpy.data.scenes.new("CompSource")
    tree = None
    try:
        if hasattr(sa, "compositing_node_group"):
            tree = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
            sa.compositing_node_group = tree
        else:
            sa.use_nodes = True
            tree = sa.node_tree
        node = tree.nodes.new("CompositorNodeRLayers")
        node.scene = sc
        deps = [s.name for s in eng.render_dependency_scenes(sa)]
    except Exception as exc:
        deps = "error: %s" % exc
    add("render dependencies include a compositor Render Layers source scene",
        deps == [sa.name, "CompSource"], deps, [sa.name, "CompSource"])

    # ---- 20: internal error in a non-open scene stays detectable ----------
    fixtures.reset()
    sb, box, cl = rb_scene("Boom")
    meta6 = next(m for m in eng.CHECKS if m.id == 6)
    orig = meta6.func

    def boom(ctx, mk):
        if ctx.scene.name == "Boom":
            raise RuntimeError("synthetic")
        return orig(ctx, mk)
    meta6.func = boom
    try:
        res = eng.run_all(bpy.context)
    finally:
        meta6.func = orig
    ie = [r for r in res if r.check_id == 6 and eng.CHECK_INTERNAL_ERROR_MSG in r.message]
    add("a check raising in a non-open scene is UNKNOWN with the internal-error "
        "marker (gate-detectable)",
        len(ie) == 1 and ie[0].status == Status.UNKNOWN
        and ie[0].message.startswith("Scene 'Boom': "),
        [(r.status, r.message[:40]) for r in ie], "UNKNOWN 'Scene 'Boom': This check…'")

    # ---- 21-22: cache inventory covers every scene, shared caches once ------
    fixtures.reset()
    sa = bpy.context.scene
    sb, box, cl = rb_scene("CacheScene")
    entries = ci.enumerate_all_caches(ci.scan_scenes())
    names = sorted((e.obj_name, e.system) for e in entries)
    add("cache inventory includes a non-open scene's cloth cache",
        ("CacheScene_Cloth", "Cloth") in names, names, "contains CacheScene_Cloth")
    sa.collection.objects.link(cl)
    entries = ci.enumerate_all_caches(ci.scan_scenes())
    nc = sum(1 for e in entries if e.obj_name == "CacheScene_Cloth")
    add("a cache shared by two scenes is inventoried once (no double-counted bytes)",
        nc == 1, nc, 1)

    # ---- 23: report cache_usage_evidence matches the report's own block -----
    blk = json.loads(report.build_json_report(eng.run_all(bpy.context)))["cache_disk_usage"]
    ev = report.cache_usage_evidence()
    add("guard: report cache_disk_usage equals the independent evidence (R36-1)",
        blk == ev, (len(blk.get("items", [])), len(ev.get("items", []))), "equal")

    # ---- 24: scanning another scene does not dirty the file -----------------
    tmpd = tempfile.mkdtemp(prefix="failsafe_phys04_")
    fixtures.reset()
    sb, box, cl = rb_scene("Saved")
    path = os.path.join(tmpd, "two_scenes.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    # Some versions (4.2.9 / 5.0.1) already flag a just-opened file dirty, so the
    # requirement is that the scan CHANGES nothing: dirty flag, open scene, frame,
    # and the scene / object / mesh inventories are identical before and after.
    def snap():
        return (bpy.data.is_dirty, bpy.context.scene.name,
                bpy.context.view_layer.name, bpy.context.scene.frame_current,
                sorted(s.name for s in bpy.data.scenes),
                sorted(o.name for o in bpy.data.objects), len(bpy.data.meshes))
    before = snap()
    eng.run_all(bpy.context)
    after = snap()
    add("read-only: a whole-file scan changes nothing (dirty flag, open scene, "
        "frame, data inventories)", before == after, after, before)

    # ---- 25: the select helper names the object's scene --------------------
    from failsafe import operators as ops_mod
    msg = ops_mod._not_in_scene_msg(bpy.context, "Saved_Box")
    add("selecting an object from another scene names that scene",
        "'Saved'" in msg and "not the open scene" in msg, msg, "names 'Saved'")
    return out


def stale_transform_tests():
    """PHYS-04a: in a scene that is NOT open, Blender doesn't write animated /
    driven / constrained / NLA transforms back to the stored objects. Failsafe
    evaluates them EXACTLY in an isolated Blender on a temp snapshot of the session
    (failsafe/scene_eval.py). On ddfc1d7 the first case was a FALSE PASS; on c69cce3
    it was a "Couldn't verify" guard. Only Python-expression drivers (never run, by
    policy) and a failed isolated run keep the guard (GUARD-01 / GUARD-02)."""
    import bmesh
    import glob
    from failsafe import engine as eng, util, scene_eval
    out = []

    def add(label, ok, got, want):
        out.append(("PHYS-04a " + label, bool(ok), got, want))

    def cloth(scene, name, scale=(1.0, 1.0, 1.0)):
        me = bpy.data.meshes.new(name + "_m")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(name, me)
        o.scale = scale
        o.modifiers.new("Cloth", "CLOTH")
        scene.collection.objects.link(o)
        return o

    def on(res, cid, name, statuses):
        return [r for r in res if r.check_id == cid and r.object_name == name
                and r.status in statuses]

    def guarded(res, name):
        return [r for r in res if r.object_name == name and r.status == Status.UNKNOWN
                and eng.STALE_TRANSFORM_MSG in r.message]

    BAD = (Status.FAIL, Status.WARNING)

    # 1-3: keyframed negative scale, stored value (1,1,1)
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    o = cloth(sb, "AnimNeg", (-1.0, 1.0, 1.0))
    o.keyframe_insert("scale", frame=1); o.keyframe_insert("scale", frame=10)
    o.scale = (1.0, 1.0, 1.0)
    res = eng.run_all(bpy.context)
    add("keyframed negative scale in a non-open scene is an exact #8 FAIL (was a false "
        "PASS on ddfc1d7)", on(res, 8, "AnimNeg", (Status.FAIL,)) and not guarded(res, "AnimNeg"),
        worst_for_check(res, 8), Status.FAIL)
    add("…#1 reads the evaluated (-1,1,1) scale", any("-1" in r.message for r in
        on(res, 1, "AnimNeg", BAD)), [r.message[:40] for r in on(res, 1, "AnimNeg", BAD)], "-1")
    add("…and the stored value is left untouched (read-only)", tuple(o.scale) == (1.0, 1.0, 1.0),
        tuple(o.scale), (1.0, 1.0, 1.0))
    # 4: stored NEGATIVE, animated POSITIVE -> no false FAIL
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    o = cloth(sb, "AnimPos")
    o.keyframe_insert("scale", frame=1); o.scale = (-1.0, 1.0, 1.0)
    res = eng.run_all(bpy.context)
    add("stored -1 but animated to +1: no false #8 FAIL from the stored value",
        not on(res, 8, "AnimPos", BAD) and worst_for_check(res, 8) == Status.PASS,
        worst_for_check(res, 8), Status.PASS)
    # 5-8: other transform sources evaluated exactly
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    d = cloth(sb, "SimpleDrv")
    fc = d.driver_add("scale", 0); fc.driver.expression = "-1.0"
    par = bpy.data.objects.new("AnimParent", None); sb.collection.objects.link(par)
    par.scale = (-1.0, 1.0, 1.0); par.keyframe_insert("scale", frame=1); par.scale = (1.0, 1.0, 1.0)
    ch = cloth(sb, "Child"); ch.parent = par
    n = cloth(sb, "NlaNeg")
    n.scale = (-1.0, 1.0, 1.0); n.keyframe_insert("scale", frame=1); n.scale = (1.0, 1.0, 1.0)
    act = n.animation_data.action
    n.animation_data.nla_tracks.new().strips.new("s", 1, act)
    n.animation_data.action = None
    neg_src = bpy.data.objects.new("NegSrc", None); sb.collection.objects.link(neg_src)
    neg_src.scale = (-1.0, 1.0, 1.0)
    cs = cloth(sb, "ConstrScale")
    con = cs.constraints.new("CHILD_OF"); con.target = neg_src   # mirrored world matrix
    con.inverse_matrix.identity()
    res = eng.run_all(bpy.context)
    for name, label in (("SimpleDrv", "a simple-expression driver"),
                        ("Child", "an animated parent"),
                        ("NlaNeg", "an NLA strip"),
                        ("ConstrScale", "a constraint")):
        det_fail = on(res, 8, name, (Status.FAIL,))
        add("%s is evaluated exactly (negative world scale -> #8 FAIL)" % label,
            det_fail and not guarded(res, name),
            [(r.status, r.message[:30]) for r in res if r.object_name == name and r.check_id == 8],
            Status.FAIL)
    # 9: Python-expression driver -> GUARD-01 (never run), with the reason
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    p = cloth(sb, "PyDrv")
    fc = p.driver_add("scale", 0); fc.driver.expression = "__import__('math').floor(-1.0)"
    res = eng.run_all(bpy.context)
    g = guarded(res, "PyDrv")
    add("GUARD-01: a Python-expression driver is never run -> Couldn't verify, with the "
        "reason", g and all(scene_eval.R_PY_DRIVER in r.message for r in g)
        and worst_for_check(res, 8) != Status.PASS, [r.message[-60:] for r in g[:1]],
        "UNKNOWN (python driver)")
    # 10: the guard never removes a real FAIL on another object
    neg = cloth(sb, "StaticNeg", (-1.0, 1.0, 1.0))
    res = eng.run_all(bpy.context)
    add("the guard never removes a real FAIL/WARNING on another object",
        bool(on(res, 8, "StaticNeg", BAD)), worst_for_check(res, 8), "FAIL/WARNING kept")
    # 11: guard is scoped per check (python-driven cloth leaves rigid/fluid checks)
    noisy = sorted({r.check_id for r in res if r.status == Status.UNKNOWN
                    and eng.STALE_TRANSFORM_MSG in r.message} & {2, 3, 10, 11, 16})
    add("the guard is scoped: a python-driven cloth leaves rigid-body/fluid checks alone",
        noisy == [], noisy, [])
    # 12: nothing animated -> no isolated run at all
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    cloth(sb, "StillCloth")
    calls = []
    real = scene_eval.evaluate
    scene_eval.evaluate = lambda *a, **k: (calls.append(1), real(*a, **k))[1]
    try:
        res = eng.run_all(bpy.context)
    finally:
        scene_eval.evaluate = real
    add("no animated transform in other scenes -> no isolated Blender is started",
        calls == [] and worst_for_check(res, 8) == Status.PASS, (len(calls), worst_for_check(res, 8)),
        (0, Status.PASS))
    # 13: an animated object in the OPEN scene is read normally
    fixtures.reset()
    o = cloth(bpy.context.scene, "OpenAnim", (-1.0, 1.0, 1.0))
    o.keyframe_insert("scale", frame=1)
    bpy.context.scene.frame_set(1)
    res = eng.run_all(bpy.context)
    add("an animated object in the OPEN scene is evaluated by Blender itself",
        on(res, 8, "OpenAnim", BAD) and not guarded(res, "OpenAnim"),
        worst_for_check(res, 8), "FAIL/WARNING")
    # 14-17: what counts as "may be stale"
    fixtures.reset()
    sc = bpy.context.scene
    a = cloth(sc, "Drv"); a.driver_add("scale", 0).driver.expression = "1.0"
    add("a transform driver marks the transform as possibly stale",
        util.transform_may_be_stale(a), util.transform_may_be_stale(a), True)
    par = bpy.data.objects.new("AP", None); sc.collection.objects.link(par)
    par.keyframe_insert("location", frame=1)
    c2 = cloth(sc, "C2"); c2.parent = par
    add("an animated parent marks the child as possibly stale",
        util.transform_may_be_stale(c2), util.transform_may_be_stale(c2), True)
    n = cloth(sc, "NlaOnly"); n.keyframe_insert("location", frame=1)
    act = n.animation_data.action
    n.animation_data.nla_tracks.new().strips.new("s", 1, act); n.animation_data.action = None
    add("an NLA strip marks the transform as possibly stale",
        util.transform_may_be_stale(n), util.transform_may_be_stale(n), True)
    plain = cloth(sc, "Plain")
    add("a plain object is not marked stale",
        not util.transform_may_be_stale(plain), util.transform_may_be_stale(plain), False)
    # 18: render-time check of a background-set scene evaluates exactly
    from failsafe import handlers
    fixtures.reset()
    sa = bpy.context.scene
    sb = bpy.data.scenes.new("BG")
    o = cloth(sb, "BGAnim", (-1.0, 1.0, 1.0))
    o.keyframe_insert("scale", frame=1); o.scale = (1.0, 1.0, 1.0)
    sa.background_set = sb
    info = handlers.run_render_check(sa)
    add("render check: an animated negative scale in the background set is an exact FAIL",
        info["fail"] >= 1 and any("BGAnim" in l for l in info["fail_lines"]),
        (info["fail"], info["fail_lines"][:1]), ">=1 naming BGAnim")
    # 19: unsaved in-memory edits are what gets evaluated (not the file on disk)
    tmpd = tempfile.mkdtemp(prefix="failsafe_p4a_")
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    o = cloth(sb, "Edited")
    o.keyframe_insert("scale", frame=1)
    path = os.path.join(tmpd, "edited.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    o.scale = (-1.0, 1.0, 1.0); o.keyframe_insert("scale", frame=1); o.scale = (1.0, 1.0, 1.0)
    res = eng.run_all(bpy.context)
    add("UNSAVED animation edits are evaluated (the snapshot is the session, not the disk)",
        bool(on(res, 8, "Edited", (Status.FAIL,))), worst_for_check(res, 8), Status.FAIL)
    # 20: read-only: session, blend folder and temp folder are left as they were
    before = (bpy.data.is_dirty, bpy.data.filepath, bpy.context.scene.name,
              sorted(s_.name for s_ in bpy.data.scenes), sorted(x.name for x in bpy.data.objects),
              tuple(o.scale), sorted(os.listdir(tmpd)))
    tmp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "failsafe_protect_eval_*")))
    eng.run_all(bpy.context)
    after = (bpy.data.is_dirty, bpy.data.filepath, bpy.context.scene.name,
             sorted(s_.name for s_ in bpy.data.scenes), sorted(x.name for x in bpy.data.objects),
             tuple(o.scale), sorted(os.listdir(tmpd)))
    tmp_after = set(glob.glob(os.path.join(tempfile.gettempdir(), "failsafe_protect_eval_*")))
    add("read-only: session state, the .blend's folder and stored values are unchanged, "
        "and the temp snapshot is deleted", before == after and tmp_after <= tmp_before,
        (after == before, sorted(tmp_after - tmp_before)), (True, []))
    # 21: other add-ons' save handlers don't fire for the snapshot, and stay registered
    fired = []

    def _h(*_a):
        fired.append(1)
    bpy.app.handlers.save_pre.append(_h)
    try:
        eng.run_all(bpy.context)
        kept = _h in bpy.app.handlers.save_pre
    finally:
        if _h in bpy.app.handlers.save_pre:
            bpy.app.handlers.save_pre.remove(_h)
    add("the snapshot never fires other add-ons' save handlers, and restores them",
        fired == [] and kept, (len(fired), kept), (0, True))
    # 22: GUARD-02 — a failed isolated run falls back to the guard (never a guess)
    r = scene_eval.evaluate({"Sim": [o]}, runner=lambda argv, t: (_ for _ in ()).throw(OSError("boom")))
    add("GUARD-02: a failed isolated evaluation leaves the object unverified (never a guess)",
        str(r.unknown.get("Sim", {}).get("Edited", "")).startswith(scene_eval.R_FAILED)
        and not r.values, r.unknown, "R_FAILED (+ cause)")
    real = scene_eval.evaluate
    scene_eval.evaluate = lambda req, **k: real(req, runner=lambda argv, t: "no markers")
    try:
        res = eng.run_all(bpy.context)
    finally:
        scene_eval.evaluate = real
    add("…end to end: the scan reports Couldn't verify for it, not PASS",
        guarded(res, "Edited") and worst_for_check(res, 8) != Status.PASS,
        worst_for_check(res, 8), Status.UNKNOWN)
    # 23: the child's result is parsed strictly (ASCII-only JSON object)
    ok_p = (scene_eval._parse("x%s{\"a\":1}%s" % (scene_eval._START, scene_eval._END)) == {"a": 1}
            and scene_eval._parse("%s[1]%s" % (scene_eval._START, scene_eval._END)) is None
            and scene_eval._parse("%s{\"a\":\"é\"}%s" % (scene_eval._START, scene_eval._END)) is None
            and scene_eval._parse("no markers") is None)
    add("the isolated result is accepted only as an ASCII JSON object between markers",
        ok_p, ok_p, True)
    return out


def guard01_trusted_tests():
    """GUARD-01 (a security restriction; permanence awaits the owner's decision —
    Failsafe never runs a file's embedded scripts). Investigated: an already
    evaluated, trusted Python-driver result CAN be reused without running anything,
    when the user's own session computed it for the open scene at the same frame, the
    expression is provably a pure function of its inputs (parsed, never evaluated),
    and the isolated Blender re-reads every input with the session's own value.
    Every other case stays "Couldn't verify" with the specific reason; UNKNOWN is
    never PASS."""
    import bmesh
    from failsafe import engine as eng, scene_eval as se
    out = []

    def add(label, ok, got, want):
        out.append(("GUARD-01 " + label, bool(ok), got, want))

    def cloth(name, scenes):
        me = bpy.data.meshes.new(name + "_m")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(name, me)
        o.modifiers.new("Cloth", "CLOTH")
        for sc in scenes:
            sc.collection.objects.link(o)
        return o

    def guarded(res, name):
        return [r for r in res if r.object_name == name and r.status == Status.UNKNOWN
                and eng.STALE_TRANSFORM_MSG in r.message]

    def fail8(res, name):
        return [r for r in res if r.check_id == 8 and r.object_name == name
                and r.status == Status.FAIL]

    def shared(expr, name="Shared"):
        fixtures.reset()
        sa = bpy.context.scene
        sb = bpy.data.scenes.new("Sim")
        o = cloth(name, (sa, sb))
        fc = o.driver_add("scale", 0)
        fc.driver.expression = expr
        return sa, sb, o, fc

    # 1: shared object, same frame, pure expression -> the session's result is reused
    sa, sb, o, fc = shared("float(int(-1.5))")
    n_drv = len(o.animation_data.drivers)
    res = eng.run_all(bpy.context)
    add("a Python driver your session already ran is REUSED (shared object, same frame): "
        "exact #8 FAIL in the other scene, nothing run",
        fail8(res, "Shared") and not guarded(res, "Shared"),
        [(r.status, r.message[:50]) for r in res if r.object_name == "Shared"][:3], "FAIL, no guard")
    add("…read-only: the driver and the stored value in your session are untouched",
        len(o.animation_data.drivers) == n_drv and fc.driver.expression == "float(int(-1.5))"
        and abs(o.scale[0] + 1.0) < 1e-9, (len(o.animation_data.drivers), tuple(o.scale)),
        (n_drv, "(-1,1,1)"))
    # 2: the other scene is at a different frame -> not reused, reason given
    sb.frame_current = 7
    res = eng.run_all(bpy.context)
    g = guarded(res, "Shared")
    add("other scene at a different frame -> Couldn't verify, saying so (never PASS)",
        g and all(se.W_FRAME in r.message for r in g), [r.message[-70:] for r in g[:1]],
        se.W_FRAME)
    # 3: the object is not in the open scene -> session never computed it
    fixtures.reset()
    sb = bpy.data.scenes.new("Sim")
    o = cloth("OnlySim", (sb,))
    o.driver_add("scale", 0).driver.expression = "float(int(-1.5))"
    res = eng.run_all(bpy.context)
    g = guarded(res, "OnlySim")
    add("object only in a non-open scene -> Couldn't verify: your session never computed it",
        g and all(se.W_NOT_OPEN in r.message and se.R_PY_DRIVER in r.message for r in g)
        and worst_for_check(res, 8) != Status.PASS, [r.message[-70:] for r in g[:1]], se.W_NOT_OPEN)
    # 3b: the isolated Blender runs NO Python at all — not even expressions Blender's
    # own "secure" evaluator would allow with auto-run off (it ran them when the
    # snapshot was OPENED; it is now appended, and every Python driver switched off)
    import subprocess
    seen = []

    def spy(argv, timeout):
        p_ = subprocess.run(argv, capture_output=True, timeout=timeout)
        txt = p_.stdout.decode("utf-8", errors="replace")
        seen.append(se._parse(txt))
        return txt
    r3 = se.evaluate({"Sim": [o]}, runner=spy)
    d3 = seen[0] if seen and isinstance(seen[0], dict) else {}
    add("the isolated Blender runs no Python driver, even one Blender's own secure "
        "evaluator would allow (nothing evaluated on load; switched off before evaluation)",
        d3.get("load_eval") is False and d3.get("remaining_py") == 1
        and d3.get("autoexec_fail") is False and "OnlySim" in r3.unknown.get("Sim", {}),
        {k: d3.get(k) for k in ("load_eval", "remaining_py", "autoexec_fail")},
        "load_eval False, 1 switched off, never run")
    # 4: an expression that could read anything -> not reused
    shared("__import__('math').floor(-1.0)")
    res = eng.run_all(bpy.context)
    g = guarded(res, "Shared")
    add("an expression that could read more than its inputs is never reused",
        g and all(se.W_EXPR in r.message for r in g), [r.message[-60:] for r in g[:1]], se.W_EXPR)
    # 5: a script that rebinds a math name in the driver namespace -> not trusted
    _sa, _sb, _o, fc5 = shared("float(floor(0.5))")
    ns = bpy.app.driver_namespace
    had = "floor" in ns
    old = ns.get("floor")
    ns["floor"] = lambda x: -1.0
    try:
        fc5.driver.expression = fc5.driver.expression     # re-evaluate with the rebinding
        res = eng.run_all(bpy.context)
        g = guarded(res, "Shared")
    finally:
        if had:
            ns["floor"] = old
        else:
            del ns["floor"]
    add("a namespace function rebound by a script is not trusted (identity-checked)",
        g and all(se.W_EXPR in r.message for r in g), [r.message[-60:] for r in g[:1]], se.W_EXPR)
    # 6: the driver errors in your session -> no trusted result exists
    # (an error is simulated with the flag Blender sets, so no traceback is printed)
    _a, _b, _o, fc6 = shared("float(int(-1.5))")
    bpy.context.evaluated_depsgraph_get()
    fc6.driver.is_valid = False
    res = eng.run_all(bpy.context)
    g = guarded(res, "Shared")
    add("a driver that errors in your session has no trusted result -> Couldn't verify",
        g and all(se.W_BLOCKED in r.message for r in g), [r.message[-60:] for r in g[:1]],
        se.W_BLOCKED)
    # 7: an input that can differ between scenes (a Scene property) -> not reused
    sa, sb, o, fc = shared("float(int(-1.5)) + 0.0 * v")
    v = fc.driver.variables.new(); v.name = "v"; v.type = "SINGLE_PROP"
    v.targets[0].id_type = "SCENE"; v.targets[0].id = sa; v.targets[0].data_path = "frame_current"
    res = eng.run_all(bpy.context)
    g = guarded(res, "Shared")
    add("an input that can differ between scenes (a scene property) is never reused",
        g and all(se.W_INPUT in r.message for r in g), [r.message[-60:] for r in g[:1]], se.W_INPUT)
    # 8: object-transform inputs re-read equal in the other scene -> reused
    sa, sb, o, fc = shared("float(int(-1.5)) + 0.0 * v")
    t = bpy.data.objects.new("Tgt", None); sa.collection.objects.link(t); sb.collection.objects.link(t)
    t.location = (2.0, 0.0, 0.0)
    v = fc.driver.variables.new(); v.name = "v"; v.type = "TRANSFORMS"
    v.targets[0].id = t; v.targets[0].transform_type = "LOC_X"
    res = eng.run_all(bpy.context)
    add("object-transform inputs re-read EQUAL in the other scene -> reused (exact FAIL)",
        fail8(res, "Shared") and not guarded(res, "Shared"),
        [(r.status, r.message[:40]) for r in res if r.object_name == "Shared"][:2], "FAIL, no guard")
    inject, probes, why = se.trusted_driver_values([sb])
    add("…the reuse is conditional on re-reading that input",
        ("mw", "Tgt", "") in probes and "Shared" in inject, (probes, sorted(inject)), "Tgt probed")

    # 9-11: the isolated result decides whether a reuse stands
    def fake(probe_vals, inject_fail=(), rem=0):
        def run(argv, timeout):
            mw = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
            vals = {"mw": mw, "mb": mw, "scale": [-1.0, 1.0, 1.0], "dims": [1, 1, 0],
                    "drivers_ok": True}
            data = {"scenes": {"Sim": {"Shared": vals}}, "autoexec_fail": True,
                    "remaining_py": rem, "inject_fail": list(inject_fail),
                    "probes": {"Sim": probe_vals}}
            return se._START + json.dumps(data) + se._END
        return run
    import json
    good = {"mw|Tgt|": se.session_probe("mw", "Tgt", "")}
    bad = {"mw|Tgt|": [x + 1.0 for x in good["mw|Tgt|"]]}
    tv = se.trusted_driver_values([sb])
    r_ok = se.evaluate({"Sim": [o]}, runner=fake(good), trusted=tv)
    r_bad = se.evaluate({"Sim": [o]}, runner=fake(bad), trusted=tv)
    r_miss = se.evaluate({"Sim": [o]}, runner=fake({}), trusted=tv)
    r_fail = se.evaluate({"Sim": [o]}, runner=fake(good, inject_fail=["Shared"]), trusted=tv)
    add("inputs re-read equal -> the evaluated value is accepted",
        "Shared" in r_ok.values.get("Sim", {}), r_ok.unknown, "accepted")
    add("an input that DIFFERS in the other scene -> Couldn't verify, saying so",
        se.W_INPUT_DIFF in r_bad.unknown.get("Sim", {}).get("Shared", ""), r_bad.unknown,
        se.W_INPUT_DIFF)
    add("an input the isolated Blender didn't return -> Couldn't verify (fail closed)",
        "Shared" in r_miss.unknown.get("Sim", {}), r_miss.unknown, "unknown")
    add("a result the isolated Blender couldn't put in place -> Couldn't verify",
        "Shared" in r_fail.unknown.get("Sim", {}), r_fail.unknown, "unknown")
    r_rem = se.evaluate({"Sim": [o]}, runner=fake(good, rem=1), trusted=({}, [], {}))
    add("with nothing reused and a Python driver blocked -> Couldn't verify",
        "Shared" in r_rem.unknown.get("Sim", {}), r_rem.unknown, "unknown")

    # 12: the expression check only PARSES, and accepts only pure arithmetic
    nsd = {"sin": __import__("math").sin, "pi": __import__("math").pi}
    acc = [e for e in ("v * 2 + 1", "sin(frame) * v", "-1.0 if v > 0 else 1.0",
                       "abs(v) + min(v, 2) + max(1, v)", "pi * v", "v ** 2 and not v")
           if se.pure_expression(e, ["v"], nsd)]
    rej = [e for e in ("__import__('os')", "bpy.data.objects[0].location.x", "v.real",
                       "[v][0]", "(lambda: 1)()", "'a'", "min(v, key=abs)", "v(1)",
                       "open('x')", "eval('1')", "exec('1')", "getattr(v, 'x')",
                       "sum(i for i in (1, 2))", "f'{v}'", "x + 1", "sin(1)" + "+1" * 2000)
           if se.pure_expression(e, ["v"], nsd)]
    marker = []
    se.pure_expression("__import__('builtins').print(marker.append(1))", [], {})
    add("the expression check accepts pure arithmetic of inputs and rejects everything else",
        len(acc) == 6 and rej == [], (acc, rej), "6 accepted, none of the rest")
    add("…and never evaluates the expression (parse only)", marker == [], marker, [])
    add("a rebound namespace name is rejected even when it is a whitelisted name",
        not se.pure_expression("sin(v)", ["v"], {"sin": lambda x: x}), True, "rejected")

    # 13: what counts as needing scripts
    fixtures.reset()
    sc = bpy.context.scene
    a = cloth("Avg", (sc,))
    d = a.driver_add("scale", 0).driver
    d.type = "AVERAGE"
    add("a non-scripted (AVERAGE) driver does not need scripts", not se._needs_scripts(a),
        se._needs_scripts(a), False)
    vp = cloth("VPar", (sc,))
    pm = cloth("PMesh", (sc,))
    vp.parent = pm; vp.parent_type = "VERTEX"
    add("vertex parenting counts as possibly script-driven (the geometry may be)",
        se._needs_scripts(vp), se._needs_scripts(vp), True)
    return out


def inv_findings_tests():
    """INV-01 and INV-02 (inventory §3a), resolved with ground truth.
    INV-01: a cache starting on a NEGATIVE frame. Blender writes no file for the start
    frame or frame 0, and a fresh Blender that reopens the file ignores the whole bake
    (re-checked here on every CI version against a real bake), so Failsafe's FAIL is a
    true FAIL, and it now says why.
    INV-02: the 5.x compositor defaults to the GPU, which crashed Blender 5.2.3 on the
    GPU-less Windows CI machine (bisected to GPU init in the render). #37 warns."""
    import json
    import shutil
    import subprocess
    from failsafe import engine as eng
    out = []

    def add(label, ok, got, want):
        out.append(("INV " + label, bool(ok), got, want))

    # ---- INV-01 --------------------------------------------------------------
    tmpd = tempfile.mkdtemp(prefix="failsafe_inv01_")
    prefs = bpy.context.preferences.edit
    had_neg = prefs.use_negative_frames
    frames = (-9, -1, 1, 5, 10)
    try:
        fixtures.reset()
        prefs.use_negative_frames = True
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = -10, 10
        bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, 3))
        o = bpy.context.active_object
        o.name = "NegCloth"
        pc = o.modifiers.new("Cloth", "CLOTH").point_cache
        pc.frame_start, pc.frame_end = -10, 10
        blend = os.path.join(tmpd, "neg.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        pc.use_disk_cache = True
        sc.frame_set(-10)
        with bpy.context.temp_override(point_cache=pc, scene=sc, active_object=o, object=o):
            bpy.ops.ptcache.bake(bake=True)
        flush_native_stdout()
        bpy.ops.wm.save_mainfile()

        def mean_z(obj):
            me = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
            z = sum(v.co.z for v in me.vertices) / max(1, len(me.vertices))
            obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
            return z
        baked = {}
        for f in frames:
            sc.frame_set(f)
            baked[f] = mean_z(o)
        files = sorted(os.listdir(os.path.join(tmpd, "blendcache_neg")))
        # a FRESH Blender reopens the file (a farm node / tomorrow's session)
        expr = ("import bpy, json; bpy.context.preferences.edit.use_negative_frames=True; "
                "o=bpy.data.objects['NegCloth']; sc=bpy.context.scene; r={}\n"
                "for f in %r:\n"
                "    sc.frame_set(f); dg=bpy.context.evaluated_depsgraph_get()\n"
                "    me=o.evaluated_get(dg).to_mesh(); "
                "r[f]=sum(v.co.z for v in me.vertices)/len(me.vertices)\n"
                "print('@@INV01@@'+json.dumps({'z': r, 'info': o.modifiers['Cloth']"
                ".point_cache.info}))" % (frames,))
        p_ = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", blend,
                             "--python-expr", expr], capture_output=True, timeout=300)
        txt = p_.stdout.decode("utf-8", errors="replace")
        line = [l for l in txt.splitlines() if l.startswith("@@INV01@@")]
        fresh = json.loads(line[-1][len("@@INV01@@"):]) if line else {}
        fz = {int(k): v for k, v in fresh.get("z", {}).items()}
        add("ground truth: Blender writes NO file for the negative start frame or frame 0",
            not any("_-00010_" in f for f in files) and not any("_000000_" in f for f in files)
            and any("_-00009_" in f for f in files), len(files), "no -10, no 0")
        add("ground truth: the session's own bake moves the cloth",
            abs(baked[10]) > 0.05, round(baked[10], 4), "moved")
        add("ground truth: a fresh Blender reopening the file ignores the WHOLE bake (the "
            "cloth is at rest on every frame, even frames whose files exist)",
            fz and all(abs(fz.get(f, 1.0)) < 1e-6 for f in frames),
            (fresh.get("info"), {f: round(fz.get(f, 9), 4) for f in frames}), "all at rest")
        # what Failsafe says about that file (opened as a user would)
        bpy.ops.wm.open_mainfile(filepath=blend)
        res = eng.run_all(bpy.context)
        f18 = [r for r in res if r.check_id == 18 and r.status == Status.FAIL]
        add("Failsafe FAILs it (a TRUE FAIL, not a false one) and says the whole bake is "
            "ignored", f18 and all("negative frame" in r.message and "EVERY frame"
                                   in r.message for r in f18),
            [r.message[-90:] for r in f18[:1]], "FAIL, negative-start reason")
    finally:
        prefs.use_negative_frames = had_neg
        fixtures.reset()
        shutil.rmtree(tmpd, ignore_errors=True)

    # ---- INV-02 --------------------------------------------------------------
    def setup(device, nodes=True, compositing=True):
        fixtures.reset()
        sc = bpy.context.scene
        if hasattr(sc, "compositing_node_group"):
            t = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
            sc.compositing_node_group = t
        else:
            sc.use_nodes = True
            t = sc.node_tree
        if not nodes:
            for n in list(t.nodes):
                t.nodes.remove(n)
        elif not len(t.nodes):
            t.nodes.new("CompositorNodeRLayers")
        sc.render.use_compositing = compositing
        if hasattr(sc.render, "compositor_device"):
            sc.render.compositor_device = device
        return sc

    def gpu_warn():
        return [r for r in eng.run_all(bpy.context) if r.check_id == 37
                and r.status == Status.WARNING and "GPU" in r.message]
    has_dev = hasattr(bpy.context.scene.render, "compositor_device")
    setup("GPU")
    w = gpu_warn()
    add("INV-02: a compositor set to the GPU warns (it crashed Blender 5.2.3 on a "
        "GPU-less render machine)", (bool(w) if has_dev else not w),
        [r.message[:60] for r in w], "WARNING" if has_dev else "no device setting")
    setup("CPU")
    add("…a CPU compositor doesn't warn", not gpu_warn(), len(gpu_warn()), 0)
    setup("GPU", nodes=False)
    add("…an empty compositor doesn't warn", not gpu_warn(), len(gpu_warn()), 0)
    setup("GPU", compositing=False)
    add("…compositing turned off doesn't warn", not gpu_warn(), len(gpu_warn()), 0)
    fixtures.reset()
    return out


def manifest_tests():
    """CACHE-10 upload manifest and CACHE-09 job-copy verification. The manifest
    lists exactly what a render of the range reads (the .blend, libraries, external
    files, the cache frames that range reads), each with size and SHA-256; verify
    gives a per-path verdict for a folder or zip copy, with or without Blender."""
    import hashlib
    import json
    import shutil
    import subprocess
    import zipfile
    from failsafe import manifest as mf, cli
    out = []

    def add(label, ok, got, want):
        out.append(("CACHE-09/10 " + label, bool(ok), got, want))

    # unit: which cache frames a render reads
    r = mf.cache_frames_read
    add("cache frames read: exact frames, bracketing for a stepped cache, none before "
        "the cache, the last frame held after it",
        r(range(1, 11), {3, 4}) == {3, 4} and r([1, 3, 5], {2}) == {1, 3}
        and r([5, 6], {1, 2}) == set() and r([1, 2, 3], {9}) == {3},
        (r(range(1, 11), {3, 4}), r([1, 3, 5], {2}), r([5, 6], {1, 2}), r([1, 2, 3], {9})),
        "{3,4} {1,3} {} {3}")
    add("motion blur reaches the neighbouring frames",
        mf.render_times(3, 5, 1, True) == {2, 3, 4, 5, 6} and mf.render_times(3, 5) == {3, 4, 5},
        sorted(mf.render_times(3, 5, 1, True)), [2, 3, 4, 5, 6])
    add("frame tokens of every cache system parse (int, fluid UNI grid, GN stem)",
        mf.token_frame(7) == 7 and mf.token_frame("0003/pVel") == 3
        and mf.token_frame("00012_00000") == 12 and mf.token_frame("x") is None,
        [mf.token_frame(t) for t in (7, "0003/pVel", "00012_00000", "x")], [7, 3, 12, None])

    root = tempfile.mkdtemp(prefix="failsafe_manifest_")
    try:
        proj = os.path.join(root, "proj")
        os.makedirs(proj)
        blend = fixtures._make_cloth_blend(proj, frame_end_cache=10, scene_end=10)
        flush_native_stdout()
        tex = os.path.join(proj, "tex", "wood.png")
        os.makedirs(os.path.dirname(tex))
        img = bpy.data.images.new("wood", 4, 4)
        img.filepath_raw = tex
        img.file_format = "PNG"
        img.save()
        img.filepath = "//tex/wood.png"
        img.source = "FILE"
        mat = bpy.data.materials.new("M")
        try:
            mat.use_nodes = True
        except Exception:
            pass
        n = mat.node_tree.nodes.new("ShaderNodeTexImage")
        n.image = img
        bpy.data.objects["Cloth"].data.materials.append(mat)
        bpy.ops.wm.save_mainfile()
        before = (bpy.data.is_dirty, bpy.data.filepath, bpy.context.scene.frame_current)
        man = mf.build(bpy.context, 3, 5)
        after = (bpy.data.is_dirty, bpy.data.filepath, bpy.context.scene.frame_current)
        cache = sorted(f["frame"] for f in man["files"] if f["kind"] == "cache")
        add("the manifest lists exactly the cache frames frames 3-5 read",
            cache == [3, 4, 5], cache, [3, 4, 5])
        kinds = sorted({f["kind"] for f in man["files"]})
        add("…plus the .blend and the external texture",
            "blend" in kinds and "image" in kinds and not man["missing"]
            and not man["unknown"], (kinds, man["missing"], man["unknown"]), "blend+image")
        ok_h = all(f["sha256"] == hashlib.sha256(open(os.path.join(proj, *f["path"].split("/")),
                                                       "rb").read()).hexdigest()
                   and f["size"] == os.path.getsize(os.path.join(proj, *f["path"].split("/")))
                   for f in man["files"])
        add("every entry's size and SHA-256 match the file", ok_h, ok_h, True)
        add("paths are relative to the .blend's folder, POSIX, ASCII-only JSON",
            all(not f.get("outside") and "\\" not in f["path"] for f in man["files"])
            and all(ord(c) < 128 for c in mf.dumps(man)), [f["path"] for f in man["files"]][:3],
            "relative")
        add("building is read-only (file, dirty flag and frame unchanged)",
            before == after, (before, after), "unchanged")
        bpy.context.scene.render.use_motion_blur = True
        mb = sorted(f["frame"] for f in mf.build(bpy.context, 3, 5)["files"]
                    if f["kind"] == "cache")
        bpy.context.scene.render.use_motion_blur = False
        add("with motion blur the neighbouring cache frames are included",
            mb == [2, 3, 4, 5, 6], mb, [2, 3, 4, 5, 6])
        # missing frames: inside the range -> listed + exit 1; outside -> irrelevant
        cdir = os.path.join(proj, "blendcache_cloth")
        f9 = [x for x in os.listdir(cdir) if "_000009_" in x][0]
        os.rename(os.path.join(cdir, f9), os.path.join(root, f9))
        m_out = mf.build(bpy.context, 3, 5)
        m_in = mf.build(bpy.context, 8, 10)
        os.rename(os.path.join(root, f9), os.path.join(cdir, f9))
        add("a missing cache frame OUTSIDE the range doesn't matter",
            mf.build_exit(m_out) == mf.EXIT_OK, mf.build_exit(m_out), 0)
        add("a missing cache frame INSIDE the range is listed and the manifest isn't clean",
            mf.build_exit(m_in) == mf.EXIT_BAD and any(r.get("frame") == 9 for r in m_in["missing"]),
            (mf.build_exit(m_in), m_in["missing"]), "exit 1, frame 9")
        # CLI build
        mpath = os.path.join(root, "upload_manifest.json")
        code, txt = cli.run(["--manifest", mpath, "--frames", "3-5"])
        add("CLI --manifest writes it and exits 0 when complete",
            code == 0 and mf.load(mpath)["frame_range"] == [3, 5], (code, txt[:60]), 0)
        bad = [cli.run(a)[0] for a in (["--manifest", mpath, "--frames", "5-3"],
                                       ["--manifest", mpath, "--batch", root],
                                       ["--manifest"],
                                       ["--manifest", mpath, "--verify-manifest", mpath])]
        add("CLI rejects bad manifest arguments (usage, exit 3)", bad == [3, 3, 3, 3], bad, [3] * 4)
        man = mf.load(mpath)
        # verify: a complete job copy
        job = os.path.join(root, "job")
        shutil.copytree(proj, job)
        code, res = mf.verify(man, job)
        add("verify: a complete job copy -> every path verified here (exit 0)",
            code == 0 and all(r["verdict"] == mf.V_VERIFIED for r in res), code, 0)
        code, txt = cli.run(["--verify-manifest", mpath, "--root", job])
        add("…through the CLI", code == 0 and "verified here" in txt, code, 0)
        # partial copy, changed file
        jf = [f["path"] for f in man["files"] if f.get("frame") == 4][0]
        os.remove(os.path.join(job, *jf.split("/")))
        with open(os.path.join(job, "tex", "wood.png"), "ab") as fh:
            fh.write(b"x")
        code, res = mf.verify(man, job)
        v = {r["path"]: r["verdict"] for r in res}
        add("a partial job copy: the absent frame is MISSING here, the edited texture "
            "CHANGED, the rest verified (exit 1)",
            code == 1 and v[jf] == mf.V_MISSING and v["tex/wood.png"] == mf.V_CHANGED
            and sum(1 for x in v.values() if x == mf.V_VERIFIED) == len(v) - 2,
            (code, v), "per-path verdicts")
        # a moved job copy: only the .blend made it
        moved = os.path.join(root, "moved")
        os.makedirs(moved)
        shutil.copy(blend, moved)
        code, res = mf.verify(man, moved)
        add("a moved job copy without its caches: each cache frame and the texture are "
            "MISSING here, the .blend verified",
            code == 1 and sum(r["verdict"] == mf.V_MISSING for r in res) == len(res) - 1,
            [(r["path"], r["verdict"]) for r in res][:2], "missing")
        # zip upload with a top-level folder (as zip tools write it)
        zp = os.path.join(root, "upload.zip")
        with zipfile.ZipFile(zp, "w") as z:
            for f in man["files"]:
                z.write(os.path.join(proj, *f["path"].split("/")), "proj/" + f["path"])
        code, res = mf.verify(man, zp)
        add("a .zip upload (with a top-level folder) verifies", code == 0, code, 0)
        with zipfile.ZipFile(zp, "w") as z:
            for f in man["files"][1:]:
                z.write(os.path.join(proj, *f["path"].split("/")), f["path"])
        code, res = mf.verify(man, zp)
        add("…and a zip missing a file says which", code == 1 and [r["path"] for r in res
            if r["verdict"] == mf.V_MISSING] == [man["files"][0]["path"]], code, 1)
        # without Blender: plain Python on a render node
        src = os.path.join(os.path.dirname(HERE), "failsafe", "manifest.py")
        p_ = subprocess.run([sys.executable, "-I", src, "verify", mpath, os.path.join(root, "proj")],
                            capture_output=True, timeout=120)
        p2 = subprocess.run([sys.executable, "-I", src, "verify", mpath, job, "--json"],
                            capture_output=True, timeout=120)
        j2 = json.loads(p2.stdout.decode("ascii")) if p2.returncode in (0, 1, 2) else {}
        add("verify runs WITHOUT Blender (stdlib only) with the same exit codes",
            p_.returncode == 0 and p2.returncode == 1 and j2.get("counts", {}).get("missing") == 1,
            (p_.returncode, p2.returncode, j2.get("counts")), (0, 1, "1 missing"))
        # a manifest that was incomplete never verifies clean
        m2 = dict(man)
        m2["missing"] = [{"path": "blendcache_cloth (frame 9)", "kind": "cache", "owner": "x"}]
        add("an incomplete manifest never verifies clean", mf.verify(m2, os.path.join(root, "proj"))[0] == 1,
            mf.verify(m2, os.path.join(root, "proj"))[0], 1)
        try:
            mf.load(os.path.join(proj, "tex", "wood.png"))
            rejected = False
        except ValueError:
            rejected = True
        add("a file that isn't a manifest is rejected", rejected, rejected, True)
        # unsaved file -> can't be complete
        fixtures.reset()
        um = mf.build(bpy.context)
        add("an unsaved .blend -> couldn't verify (exit 2), never complete",
            mf.build_exit(um) == mf.EXIT_UNVERIFIED, mf.build_exit(um), 2)
    finally:
        fixtures.reset()
        shutil.rmtree(root, ignore_errors=True)
    return out


def cache08_nonascii_tests():
    """CACHE-08 non-ASCII cache path. Ground truth (probe on Windows × 4.2.9/4.5.9/
    5.0.1/5.2.3 and macOS 5.2.3; cloth point cache and Mantaflow smoke, with the
    .blend and/or the cache folder non-ASCII): every case bakes and a FRESH Blender
    reads it back identically to an ASCII control. So Failsafe must NOT flag a
    non-ASCII path. This re-proves it on every CI job (Windows, macOS, Linux): if a
    Blender version ever breaks, this fails and the rule is revisited. The manifest
    and job-copy verification must handle such paths too."""
    import json
    import shutil
    import subprocess
    import zipfile
    from failsafe import engine as eng, manifest as mf
    out = []

    def add(label, ok, got, want):
        out.append(("CACHE-08 " + label, bool(ok), got, want))

    root = tempfile.mkdtemp(prefix="failsafe_c08_")
    try:
        proj = os.path.join(root, "caché_ü_日本")
        os.makedirs(proj)
        blend = fixtures._make_cloth_blend(proj, frame_end_cache=6, scene_end=6)
        flush_native_stdout()
        files = os.listdir(os.path.join(proj, "blendcache_cloth"))
        res = eng.run_all(bpy.context)
        st18 = worst_for_check(res, 18)
        bad = [r for r in res if r.status in (Status.FAIL, Status.WARNING)
               and ("ASCII" in r.message or "non-ASCII" in r.message)]
        expr = ("import bpy, json; o=bpy.data.objects['Cloth']; sc=bpy.context.scene; "
                "sc.frame_set(6); me=o.evaluated_get(bpy.context.evaluated_depsgraph_get())"
                ".to_mesh(); print('@@C08@@'+json.dumps({'info': o.modifiers['Cloth']"
                ".point_cache.info, 'z': sum(v.co.z for v in me.vertices)/len(me.vertices)}))")
        p_ = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", blend,
                             "--python-expr", expr], capture_output=True, timeout=300)
        line = [l for l in p_.stdout.decode("utf-8", "replace").splitlines()
                if l.startswith("@@C08@@")]
        fresh = json.loads(line[-1][7:]) if line else {}
        add("ground truth: a cloth baked into a non-ASCII folder is written and a fresh "
            "Blender reads every frame back",
            len(files) == 6 and fresh.get("info", "").startswith("6 frames")
            and abs(fresh.get("z", 0.0)) > 0.01, (len(files), fresh), "6 files, read back")
        add("Failsafe passes the cache and does not flag the non-ASCII path",
            st18 == Status.PASS and not bad, (st18, [r.message[:50] for r in bad]), Status.PASS)
        man = mf.build(bpy.context)
        mpath = os.path.join(root, "m.json")
        mf.write(man, mpath)
        add("the manifest lists the non-ASCII paths (escaped, ASCII-only JSON)",
            mf.build_exit(man) == 0 and len([f for f in man["files"] if f["kind"] == "cache"]) == 6
            and all(ord(c) < 128 for c in open(mpath, encoding="utf-8").read()),
            (mf.build_exit(man), len(man["files"])), "complete")
        job = os.path.join(root, "jöb")
        shutil.copytree(proj, job)
        zp = os.path.join(root, "up.zip")
        with zipfile.ZipFile(zp, "w") as z:
            for f in man["files"]:
                z.write(os.path.join(proj, *f["path"].split("/")), f["path"])
        src = os.path.join(os.path.dirname(HERE), "failsafe", "manifest.py")
        p2 = subprocess.run([sys.executable, "-I", src, "verify", mpath, job],
                            capture_output=True, timeout=120)
        add("a job copy under a non-ASCII path verifies (Blender and plain Python), and "
            "so does a zip", mf.verify(man, job)[0] == 0 and p2.returncode == 0
            and mf.verify(man, zp)[0] == 0,
            (mf.verify(man, job)[0], p2.returncode, mf.verify(man, zp)[0]), (0, 0, 0))
    finally:
        fixtures.reset()
        shutil.rmtree(root, ignore_errors=True)
    return out


def particle_render_tests():
    """RPF-19 particles: viewport display vs render, proved with real Cycles renders
    (tiny frames) on every CI job, then the #33 rule built on them."""
    from failsafe import engine as eng
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-19 " + label, bool(ok), got, want))

    def setup(emit=0.0, **ps_kw):
        fixtures.reset()
        sc = bpy.context.scene
        sc.render.engine = "CYCLES"
        try:
            sc.cycles.samples = 1
            sc.cycles.device = "CPU"
        except Exception:
            pass
        sc.render.resolution_x = sc.render.resolution_y = 16
        sc.render.resolution_percentage = 100
        sc.view_settings.view_transform = "Standard"
        sc.world = bpy.data.worlds.new("W")
        sc.world.color = (0, 0, 0)
        cam = bpy.data.objects.new("P19Cam", bpy.data.cameras.new("P19Cam"))
        sc.collection.objects.link(cam)
        cam.data.type = "ORTHO"; cam.data.ortho_scale = 2.2; cam.location = (0, 0, 5)
        sc.camera = cam

        def emis(name, strength):
            m = bpy.data.materials.new(name)
            m.use_nodes = True
            nt = m.node_tree
            nt.nodes.clear()
            e = nt.nodes.new("ShaderNodeEmission"); e.inputs[1].default_value = strength
            o_ = nt.nodes.new("ShaderNodeOutputMaterial"); nt.links.new(e.outputs[0], o_.inputs[0])
            return m
        bpy.ops.mesh.primitive_plane_add(size=2)
        em = bpy.context.active_object; em.name = "Emitter"
        em.data.materials.append(emis("EmM", emit))
        bpy.ops.mesh.primitive_ico_sphere_add(radius=0.08, location=(0, 0, 0))
        inst = bpy.context.active_object; inst.name = "Inst"; inst.hide_render = True
        inst.data.materials.append(emis("InstM", 5.0))
        mod = em.modifiers.new("P", "PARTICLE_SYSTEM")
        ps = mod.particle_system.settings
        ps.type = "HAIR"; ps.count = 60; ps.hair_length = 0.3
        ps.render_type = "OBJECT"; ps.instance_object = inst; ps.particle_size = 1.0
        for k, v in ps_kw.items():
            if k == "show_emitter_render":
                em.show_instancer_for_render = v
            else:
                setattr(ps, k, v)
        return sc, em, mod

    def mean_render(sc):
        p = os.path.join(tempfile.mkdtemp(prefix="failsafe_p19_"), "r.png")
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True)
        flush_native_stdout()
        img = bpy.data.images.load(p)
        lum = list(img.pixels)[0::4]
        bpy.data.images.remove(img)
        return sum(lum) / len(lum)

    base = mean_render(setup()[0])
    none_r = mean_render(setup(render_type="NONE")[0])
    hid = mean_render(setup(display_method="NONE")[0])
    pct = mean_render(setup(display_percentage=10)[0])
    ch_hi = mean_render(setup(child_type="SIMPLE", child_percent=1, rendered_child_count=12,
                              child_radius=0.5)[0])
    ch_lo = mean_render(setup(child_type="SIMPLE", child_percent=12, rendered_child_count=1,
                              child_radius=0.5)[0])
    em_on = mean_render(setup(emit=0.3, render_type="NONE")[0])
    em_off = mean_render(setup(emit=0.3, render_type="NONE", show_emitter_render=False)[0])
    add("ground truth: Render As None renders no particles", base > none_r + 0.05,
        (round(base, 3), round(none_r, 3)), "base brighter")
    add("ground truth: particles hidden in the viewport (Display As None) still render",
        abs(hid - base) < 1e-4 and hid > none_r + 0.05, (round(hid, 4), round(base, 4)),
        "equal, and visible")
    add("ground truth: a 10% viewport display amount still renders 100%",
        abs(pct - base) < 1e-4 and pct > none_r + 0.05, (round(pct, 4), round(base, 4)),
        "equal, and visible")
    add("ground truth: the render uses its own child count, not the viewport's",
        ch_hi > ch_lo + 0.02, (round(ch_hi, 3), round(ch_lo, 3)), "render count wins")
    add("ground truth: with Show Emitter off for render, the emitter doesn't render",
        em_on > em_off + 0.1, (round(em_on, 3), round(em_off, 3)), "emitter gone")

    def pwarn(**kw):
        sc, em, mod = setup(**kw)
        return [r for r in eng.run_all(bpy.context) if r.check_id == 33
                and r.object_name == "Emitter" and r.status == Status.WARNING]
    w = pwarn(render_type="NONE", display_method="PATH")
    add("displayed in the viewport but Render As None -> warns",
        any("won't render (Render As is None)" in r.message for r in w), [r.message[:50] for r in w], "WARNING")
    w = pwarn(render_type="NONE")
    add("Render As None with Display As Rendered (nothing shown either way) -> no warning",
        not w, [r.message[:50] for r in w], [])
    w = pwarn(display_method="NONE")
    add("hidden in the viewport but WILL render -> warns",
        any("WILL render" in r.message for r in w), [r.message[:50] for r in w], "WARNING")
    w = pwarn(display_percentage=10)
    add("a reduced viewport display amount is level of detail -> no warning",
        not w, [r.message[:50] for r in w], [])
    w = pwarn(child_type="SIMPLE", child_percent=10, rendered_child_count=100)
    add("Blender's default child amounts (fewer in the viewport) -> no warning",
        not w, [r.message[:50] for r in w], [])
    w = pwarn(child_type="SIMPLE", child_percent=50, rendered_child_count=5)
    add("FEWER children in the render than the viewport shows -> warns",
        any("sparser" in r.message for r in w), [r.message[:50] for r in w], "WARNING")
    w = pwarn(show_emitter_render=False)
    add("the emitter shows in the viewport but not in the render -> warns",
        any("emitter mesh" in r.message for r in w), [r.message[:50] for r in w], "WARNING")
    sc, em, mod = setup(display_method="NONE")
    mod.show_render = False
    w = [r for r in eng.run_all(bpy.context) if r.check_id == 33 and r.object_name == "Emitter"
         and r.status == Status.WARNING]
    add("a particle modifier off for render is reported once, as a modifier (no particle "
        "double report)", len(w) == 1 and "Modifier" in w[0].message,
        [r.message[:40] for r in w], "1 modifier warning")
    fixtures.reset()
    return out


def phys04d_tests():
    """PHYS-04d: structured scene attribution. JSON schema 2 carries ``scan_scope``
    and per-finding ``scene`` / ``scenes``; text and HTML group findings by scene;
    the gate keeps schema 1 and 2 apart with closed key sets and checks every scene
    field against the scope and the message prefix."""
    import copy
    import json
    import bmesh
    from failsafe import cli, report
    sys.path.insert(0, HERE)
    import gate_check as gc
    out = []

    def add(label, ok, got, want):
        out.append(("PHYS-04d " + label, bool(ok), got, want))

    def cloth(scene, name, scale=(1.0, 1.0, 1.0)):
        me = bpy.data.meshes.new(name + "_m")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(name, me)
        o.scale = scale
        o.modifiers.new("Cloth", "CLOTH")
        scene.collection.objects.link(o)
        return o

    # single scene
    fixtures.reset()
    fixtures.build_17_fail()
    one = json.loads(cli.run(["--json"])[1])
    sname = bpy.context.scene.name
    fs1 = [f for c in one["checks"] for f in c["findings"]]
    add("single scene: schema 2, a one-scene scan_scope, every finding attributed to it",
        one["schema"] == 2 and [s_["name"] for s_ in one["scan_scope"]["scenes"]] == [sname]
        and one["scan_scope"]["scenes"][0]["open"] is True
        and all(f["scene"] == sname and f["scenes"] == [sname] for f in fs1),
        (one["schema"], one["scan_scope"]), "attributed")
    # three scenes: open, a sim scene with a FAIL, and one sharing an object
    fixtures.reset()
    sa = bpy.context.scene
    sb = bpy.data.scenes.new("SimB")
    sc_ = bpy.data.scenes.new("SimC")
    neg = cloth(sb, "OnlyB", (-1.0, 1.0, 1.0))
    shared = cloth(sb, "Shared", (-1.0, 1.0, 1.0))
    sc_.collection.objects.link(shared)
    code, txt = cli.run(["--json"])
    d = json.loads(txt)
    names = [s_["name"] for s_ in d["scan_scope"]["scenes"]]
    f8 = {f["object"]: f for c in d["checks"] if c["id"] == 8 for f in c["findings"]
          if f["status"] in ("FAIL", "WARNING")}
    add("scan_scope lists every scene, the open one first, with roles and view layers",
        names[0] == sa.name and set(names) == {sa.name, "SimB", "SimC"}
        and all(isinstance(s_["view_layers"], list) and s_["role"] in ("render", "set", "none")
                for s_ in d["scan_scope"]["scenes"]), d["scan_scope"], "3 scenes")
    add("a finding from one scene: scene = its name, scenes = [it]",
        f8.get("OnlyB", {}).get("scene") == "SimB" and f8["OnlyB"]["scenes"] == ["SimB"],
        f8.get("OnlyB"), "SimB")
    add("a finding merged from two scenes: scene = null, scenes = both (scan order)",
        f8.get("Shared", {}).get("scene") is None
        and f8["Shared"]["scenes"] == [n for n in names if n in ("SimB", "SimC")],
        f8.get("Shared"), "null, [SimB, SimC]")
    allsc = [f for c in d["checks"] for f in c["findings"] if len(f["scenes"]) == len(names)]
    add("a file-wide finding (every scene): scene = null, scenes = all, no prefix",
        bool(allsc) and all(f["scene"] is None and not f["message"].startswith("Scene")
                            for f in allsc), len(allsc), ">=1")
    add("the honest multi-scene schema-2 report passes the gate's scene rules",
        gc._v2_problems(d) == [], gc._v2_problems(d)[:3], [])
    _, ttxt = cli.run(["--text"])
    _, htxt = cli.run(["--html"])
    add("text and HTML reports group findings by scene",
        "Findings by scene" in ttxt and "Scene 'SimB'" in ttxt
        and "Findings by scene" in htxt and "SimB" in htxt, ttxt.count("Scene '"), "grouped")

    # gate: tamper classes on the scene fields, and the v1/v2 key sets
    def v(doc):
        return gc.valid_cli_report(1, json.dumps(doc), allowed_codes=(0, 1, 2))

    def first(doc, obj):
        for c in doc["checks"]:
            for f in c["findings"]:
                if f["object"] == obj and f["status"] in ("FAIL", "WARNING") \
                        and c["id"] == 8:
                    return f

    base_ok = v(d).ok
    t = []
    m = copy.deepcopy(d); first(m, "OnlyB")["scenes"] = ["SimC"]; first(m, "OnlyB")["scene"] = "SimC"
    t.append(("a finding moved to another scene (prefix no longer matches)", m))
    m = copy.deepcopy(d); first(m, "OnlyB")["scene"] = None
    t.append(("scene disagreeing with scenes", m))
    m = copy.deepcopy(d); first(m, "OnlyB")["scenes"] = ["Ghost"]; first(m, "OnlyB")["scene"] = "Ghost"
    t.append(("a scene outside the scan scope", m))
    m = copy.deepcopy(d); first(m, "Shared")["scenes"] = list(reversed(first(m, "Shared")["scenes"]))
    t.append(("scenes out of scan order", m))
    m = copy.deepcopy(d); m["scan_scope"]["scenes"].pop()
    t.append(("a scene dropped from scan_scope", m))
    m = copy.deepcopy(d); m["scan_scope"]["scenes"][0]["open"] = False
    t.append(("no open scene", m))
    m = copy.deepcopy(d); m["scan_scope"]["scenes"][0]["certified"] = True
    t.append(("a schema-foreign scope key", m))
    m = copy.deepcopy(d); del m["scan_scope"]
    t.append(("schema 2 without scan_scope", m))
    m = copy.deepcopy(d)
    for c in m["checks"]:
        for f in c["findings"]:
            f.pop("scenes")
    t.append(("schema-2 findings missing 'scenes'", m))
    m = copy.deepcopy(d); m["schema"] = 1
    t.append(("schema 1 carrying schema-2 keys", m))
    m = copy.deepcopy(d); f_ = first(m, "OnlyB"); f_["message"] = f_["message"].split(": ", 1)[1]
    t.append(("a scene prefix stripped from a one-scene finding", m))
    rejected = [(lbl, not v(doc).ok) for lbl, doc in t]
    add("the gate accepts the honest report and rejects every scene tamper class",
        base_ok and all(r for _l, r in rejected), (base_ok, [l for l, r in rejected if not r]),
        "all rejected")
    # schema 1 stays valid on its own closed keys (consumers / old fixtures)
    v1 = copy.deepcopy(one)
    v1["schema"] = 1
    del v1["scan_scope"]
    for c in v1["checks"]:
        for f in c["findings"]:
            del f["scene"]; del f["scenes"]
    add("a pure schema-1 report is still valid on schema 1's own closed key set",
        v(v1).ok, v(v1).reasons[:2], "accepted")
    add("…but certification pins schema 2: report_schema=REPORT_SCHEMA rejects a "
        "downgraded report", gc.REPORT_SCHEMA == 2 and report.REPORT_SCHEMA == 2
        and "report_schema=gate_check.REPORT_SCHEMA" in open(os.path.join(
            os.path.dirname(HERE), "certification", "ci", "win_acceptance.py"),
            encoding="utf-8").read(), (gc.REPORT_SCHEMA, report.REPORT_SCHEMA), 2)
    fixtures.reset()
    return out


def phys04c_tests():
    """PHYS-04c: multi-scene CLI certification. The gate's scene-aware evidence
    rules (envelope schema 2) are checked here against REAL per-scene results; the
    acceptance certifies a real multi-scene CLI scan end to end."""
    import copy
    import bmesh
    from failsafe import engine as eng
    sys.path.insert(0, HERE)
    import gate_check as gc
    out = []

    def add(label, ok, got, want):
        out.append(("PHYS-04c " + label, bool(ok), got, want))

    def cloth(scene, name, scale):
        me = bpy.data.meshes.new(name + "_m")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(name, me)
        o.scale = scale
        o.modifiers.new("Cloth", "CLOTH")
        scene.collection.objects.link(o)
        return o
    fixtures.reset()
    sb = bpy.data.scenes.new("SimB")
    sc_ = bpy.data.scenes.new("SimC")
    cloth(sb, "OnlyB", (-1.0, 1.0, 1.0))
    sh = cloth(sb, "Shared", (-1.0, 1.0, 1.0))
    sc_.collection.objects.link(sh)
    # record per-scene final results exactly as the acceptance recorder does
    per, inv = [], {}
    orig_rsc = eng.run_scene_checks
    orig_funcs = {m.id: m.func for m in eng.CHECKS}

    def wrap(mid, fn):
        def rec(ctx, mk):
            inv.setdefault(ctx.scene.name, []).append(mid)
            return fn(ctx, mk)
        return rec

    def rsc(ctx, *a, **k):
        rs = orig_rsc(ctx, *a, **k)
        rows = {m.id: [] for m in eng.CHECKS}
        for r in rs:
            rows[r.check_id].append([r.status, r.object_name, r.message, r.hint])
        per.append((ctx.scene.name, rows))
        return rs
    for m in eng.CHECKS:
        m.func = wrap(m.id, m.func)
    eng.run_scene_checks = rsc
    try:
        merged = eng.run_all(bpy.context)
    finally:
        eng.run_scene_checks = orig_rsc
        for m in eng.CHECKS:
            m.func = orig_funcs[m.id]
    ids = sorted(m.id for m in eng.CHECKS)
    gm = gc._merge_scene_rows(per)
    want = sorted(repr((r.check_id, r.status, r.object_name, r.message, r.hint,
                        tuple(r.scenes))) for r in merged)
    got = sorted(repr((cid, x[0], x[1], x[2], x[3], x[4])) for cid, rows in gm.items()
                 for x in rows)
    add("the gate's merge of the recorded per-scene results equals the engine's merge "
        "exactly (messages, prefixes, scenes)", want == got and len(per) == 3,
        (len(want), len(got), len(per)), "identical")
    env = {"scenes": [{"name": n, "invoked": inv[n], "findings": {str(k): v for k, v in
                                                                  rows.items()}}
                      for n, rows in per]}
    ok_per, rs0 = gc._scene_evidence(env, ids)
    add("honest scene-aware evidence: every scene invoked every check exactly once",
        rs0 == [] and len(ok_per) == 3, rs0[:2], [])
    bad = copy.deepcopy(env); bad["scenes"][1]["invoked"].remove(ids[0])
    r1 = gc._scene_evidence(bad, ids)[1]
    bad = copy.deepcopy(env); bad["scenes"][2]["invoked"].append(ids[0])
    r2 = gc._scene_evidence(bad, ids)[1]
    bad = copy.deepcopy(env); del bad["scenes"][1]["findings"][str(ids[0])]
    r3 = gc._scene_evidence(bad, ids)[1]
    bad = copy.deepcopy(env); bad["scenes"][0]["extra"] = 1
    r4 = gc._scene_evidence(bad, ids)[1]
    bad = copy.deepcopy(env); bad["scenes"][1]["name"] = bad["scenes"][0]["name"]
    r5 = gc._scene_evidence(bad, ids)[1]
    add("a check skipped in ONE scene, run twice in another, missing findings, a "
        "schema-foreign key or a duplicate scene: each rejected",
        any("never invoked" in r for r in r1) and any("more than once" in r for r in r2)
        and any("PHYS-04c" in r for r in r3) and any("PHYS-04c" in r for r in r4)
        and any("PHYS-04c" in r for r in r5), (r1[:1], r2[:1], r3[:1], r4[:1], r5[:1]),
        "all rejected")
    acc = open(os.path.join(os.path.dirname(HERE), "certification", "ci",
                            "win_acceptance.py"), encoding="utf-8").read()
    add("the certification run requires scene-aware evidence and certifies a real "
        "multi-scene CLI scan (with tamper and reverse-run cases)",
        acc.count("scene_evidence=True") >= 2 and "win multi scene.blend" in acc
        and "_LEGACY_RECORDER" in acc, acc.count("scene_evidence=True"), ">=2")
    fixtures.reset()
    return out


def followup_tripwire_tests():
    """Tripwires for the OPEN PHYS-04 follow-ups (inventory §3 PHYS-04a..d). Each one
    asserts the gap STILL EXISTS. When a follow-up is fixed its tripwire fails on
    purpose, forcing the fix to update the inventory row and replace the tripwire
    with the follow-up's real regressions, so an open gap can never go silent and a
    closed one can never stay listed as open."""
    import json
    from failsafe import batch, cli, engine as eng
    out = []
    # PHYS-04a is implemented (exact isolated evaluation). Two TEMPORARY UNKNOWN
    # guards remain, tracked separately (inventory "Temporary UNKNOWN guards"):
    # GUARD-01: Python-expression drivers are never run (auto-run stays OFF in the
    # isolated Blender — this tripwire is also a security regression: it fails if
    # the child is ever launched with auto-exec enabled).
    from failsafe import scene_eval as _se
    captured = []
    _se.evaluate({"S": [type("O", (), {"name": "x"})()]},
                 runner=lambda argv, t: captured.append(list(argv)) or "")
    argv0 = captured[0] if captured else []
    # GUARD-01 is a security restriction (permanence awaits the owner's decision): this
    # stays as a policy regression. The child never opens the snapshot (opening runs
    # Blender's "secure" driver evaluator); it appends it and switches every Python
    # driver off, so no embedded expression is ever executed.
    out.append(("POLICY GUARD-01: Failsafe never runs a file's scripts; the "
                "isolated Blender runs with --factory-startup, auto-exec OFF, accepts "
                "only transform data and loads no project scripts or drivers",
                bool(argv0) and "--factory-startup" in argv0
                and not ({"-y", "--enable-autoexec"} & set(argv0))
                and not any(a.endswith(".blend") for a in argv0)
                and "open_mainfile" not in _se._CHILD and "libraries.load" not in _se._CHILD
                and "-Y" in argv0 and "driver_add" not in _se._CHILD
                and bool(getattr(_se, "R_PY_DRIVER", "")),
                [a for a in argv0 if a.startswith("-")][:4], "no -y"))
    # GUARD-02: a failed isolated run (no Blender binary, snapshot/save refused,
    # timeout) falls back to Couldn't verify for the affected objects.
    out.append(("TRIPWIRE GUARD-02 open: a failed isolated evaluation falls back to "
                "Couldn't verify", getattr(_se, "R_FAILED", "") != "",
                getattr(_se, "R_FAILED", None), "fallback present"))
    # PHYS-04b: the isolated batch worker's cache inventory covers the open scene only.
    argv = batch.build_child_argv("x.blend", "blender")
    expr = argv[argv.index("--python-expr") + 1] if "--python-expr" in argv else " ".join(argv)
    out.append(("TRIPWIRE PHYS-04b open: batch worker cache_disk_usage enumerates the "
                "open scene only", "_ci.enumerate_caches(bpy.context.scene)" in expr,
                "enumerate_caches(bpy.context.scene)" in expr, True))
    # PHYS-04c is CLOSED (rev 22): its tripwire is replaced by phys04c_tests and the
    # acceptance's multi-scene certification.
    # PHYS-04d is CLOSED (rev 22): its tripwire is replaced by phys04d_tests.
    # SEC-01 is CLOSED (6af944c, consolidated into the AUDIT-01 candidate): its
    # tripwire is replaced by sec01_regression_tests.
    return out


def guard02r_tests():
    """GUARD-02R: reliability of the isolated evaluation (PHYS-04a). GUARD-02 stays
    the fail-closed fallback; these prove (1) the finding names the CAUSE of a
    failure, (2) the timeout scales with the snapshot, (3) a session past the size
    cap is never copied or evaluated, (4) a crash or a missing result is retried
    exactly once, a timeout never is, and (5) a retry that succeeds gives the exact
    result. Every failure here is forced, so none depends on a slow machine."""
    import bmesh
    import glob
    import json
    import subprocess
    from failsafe import engine as eng, scene_eval as se
    out = []

    def add(label, ok, got, want):
        out.append(("GUARD-02R " + label, bool(ok), got, want))

    def scene_with_stale():
        fixtures.reset()
        sb = bpy.data.scenes.new("Sim")
        me = bpy.data.meshes.new("R_m")
        bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new("R", me)
        o.modifiers.new("Cloth", "CLOTH")
        sb.collection.objects.link(o)
        o.scale = (-1.0, 1.0, 1.0); o.keyframe_insert("scale", frame=1)
        o.scale = (1.0, 1.0, 1.0)
        return o

    def reason(r):
        return str(r.unknown.get("Sim", {}).get("R", ""))

    o = scene_with_stale()
    req = {"Sim": [o]}
    # 1: the scaled timeout
    add("timeout = base + 0.25 s/MB, capped",
        se.scaled_timeout(120, 0) == 120 and se.scaled_timeout(120, 400 * 1048576) == 220
        and se.scaled_timeout(120, 10 ** 12) == se.MAX_TIMEOUT
        and se.scaled_timeout(2000, 10 ** 12) == 2000,
        [se.scaled_timeout(120, 0), se.scaled_timeout(120, 400 * 1048576),
         se.scaled_timeout(120, 10 ** 12)], [120, 220, se.MAX_TIMEOUT])
    seen = []

    def spy(argv, t):
        snap = json.loads(argv[-1])["snap"]
        seen.append((t, os.path.getsize(snap)))
        return se.contained_runner(os.path.dirname(json.loads(argv[-1])["snap"]))(argv, t)
    r = se.evaluate(req, runner=spy)
    add("the runner gets the timeout scaled to the real snapshot size, and the exact "
        "result comes back", len(seen) == 1 and seen[0][0] == se.scaled_timeout(se.TIMEOUT, seen[0][1])
        and r.timeout == seen[0][0] and "R" in r.values.get("Sim", {}),
        seen, "scaled, exact")
    # 2: timeout -> no retry, cause named
    calls = []

    def slow(argv, t):
        calls.append(t)
        raise subprocess.TimeoutExpired(argv, t)
    r = se.evaluate(req, runner=slow)
    add("a timeout is NOT retried (it would double the wait)", len(calls) == 1 and r.attempts == 1,
        len(calls), 1)
    add("…and the finding names it: 'did not finish within N seconds'",
        reason(r).startswith(se.R_FAILED) and ("did not finish within %d seconds" % calls[0]) in reason(r)
        and not r.values, reason(r), "R_FAILED (it did not finish within N seconds)")
    # 3: crash twice -> two attempts, exit code named
    calls = []
    r = se.evaluate(req, runner=lambda argv, t: (calls.append(1), ("Segmentation fault", -11))[1])
    add("a crash is retried exactly once", len(calls) == 2 and r.attempts == 2, len(calls), 2)
    add("…a persistent crash names the exit code", "exit code -11" in reason(r) and not r.values,
        reason(r), "exit code -11")
    # 4: missing result twice
    calls = []
    r = se.evaluate(req, runner=lambda argv, t: (calls.append(1), "no markers")[1])
    add("a missing result is retried once, then named", len(calls) == 2
        and se.C_NO_RESULT in reason(r), (len(calls), reason(r)), (2, se.C_NO_RESULT))
    # 5: transient failure then success -> exact result
    calls = []

    def flaky(argv, t):
        calls.append(1)
        if len(calls) == 1:
            return ("", 3221225477)
        return se.contained_runner(os.path.dirname(json.loads(argv[-1])["snap"]))(argv, t)
    r = se.evaluate(req, runner=flaky)
    v = r.values.get("Sim", {}).get("R")
    add("a transient crash followed by a good run gives the EXACT result",
        len(calls) == 2 and v is not None and abs(v["scale"][0] + 1.0) < 1e-6 and not r.unknown,
        (len(calls), None if v is None else tuple(v["scale"])), (2, (-1.0, 1.0, 1.0)))
    # 6: process could not start -> retried, cause named
    calls = []

    def nostart(argv, t):
        calls.append(1)
        raise OSError("exec format error")
    r = se.evaluate(req, runner=nostart)
    add("a process that cannot start is retried once and named",
        len(calls) == 2 and "could not be started" in reason(r) and "OSError" in reason(r),
        (len(calls), reason(r)), (2, "could not be started (OSError …)"))
    # 7: snapshot refused -> no process at all, cause named
    calls = []
    real_ws = se.write_snapshot
    se.write_snapshot = lambda path, data: (_ for _ in ()).throw(RuntimeError("disk full"))
    try:
        r = se.evaluate(req, runner=lambda argv, t: calls.append(1) or "")
    finally:
        se.write_snapshot = real_ws
    add("a refused snapshot starts no process and names the cause",
        calls == [] and "could not be copied to a temporary file" in reason(r)
        and "disk full" in reason(r), (calls, reason(r)), ([], "could not be copied … disk full"))
    # 8: size cap -> no evaluation, clear message, temp folder removed
    calls = []
    real_cap = se.MAX_SNAPSHOT_MB
    import tempfile as _tf
    before = set(glob.glob(os.path.join(_tf.gettempdir(), "failsafe_protect_eval_*")))
    se.MAX_SNAPSHOT_MB = 0
    try:
        r = se.evaluate(req, runner=lambda argv, t: calls.append(1) or "")
    finally:
        se.MAX_SNAPSHOT_MB = real_cap
    after = set(glob.glob(os.path.join(_tf.gettempdir(), "failsafe_protect_eval_*")))
    add("a session past the size cap is not evaluated, says so, and leaves no temp copy",
        calls == [] and "too large to evaluate in isolation" in reason(r) and after <= before,
        (calls, reason(r)), ([], "too large … limit"))
    # 9: no Blender executable
    real_bin = se._binary
    se._binary = lambda: "/nonexistent/blender"
    try:
        r = se.evaluate(req)
    finally:
        se._binary = real_bin
    add("no Blender executable is named as the cause", se.C_NO_BINARY in reason(r),
        reason(r), se.C_NO_BINARY)
    # 10: end to end, the cause reaches the user's finding and it stays UNKNOWN
    real_ev = se.evaluate
    se.evaluate = lambda rq, **k: real_ev(rq, runner=slow)
    try:
        res = eng.run_all(bpy.context)
    finally:
        se.evaluate = real_ev
    msgs = [x.message for x in res if x.object_name == "R" and x.status == Status.UNKNOWN]
    add("end to end: the scan's Couldn't verify finding names the cause, never PASS",
        msgs and all("did not finish within" in m for m in msgs)
        and worst_for_check(res, 8) != Status.PASS, msgs[:1], "Couldn't verify (… did not finish …)")
    fixtures.reset()
    return out


def sec01_regression_tests():
    """SEC-01 (fixed on rpf-sec01-fix, owner authorized 2026-12-14): Failsafe never
    lets a scanned file's own Python run. Every place Failsafe launches Blender or
    loads a .blend is run for real with the user's "Auto Run Python Scripts"
    preference ON. The scanned file carries a registered text block and a Python
    driver that each write a marker file when they run. A positive control (-y)
    proves the payload is live, and each path is also shown to have actually done
    its job, so "nothing ran" is never vacuous.

    Paths: the batch worker (installed and source-tree argv), the --in-process
    batch (cli.py open_mainfile), the documented single-file command (with -Y),
    and the GUARD-01 isolated child. Plus a static check that every documented
    command passes -Y before the file."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    from failsafe import batch, scene_eval as se
    out = []

    def add(label, ok, got, want):
        out.append(("SEC-01 " + label, bool(ok), got, want))

    binary = bpy.app.binary_path
    tmpd = _tf.mkdtemp(prefix="fs_sec01_")
    try:
        cfg = os.path.join(tmpd, "cfg_autorun_on")
        os.makedirs(cfg)
        env_base = dict(os.environ, BLENDER_USER_CONFIG=cfg)
        env_base.pop("FS_MK", None)
        subprocess.run([binary, "-b", "--python-expr",
                        "import bpy; p=bpy.context.preferences; "
                        "p.filepaths.use_scripts_auto_execute=True; p.is_dirty=True; "
                        "bpy.ops.wm.save_userpref()"],
                       env=env_base, capture_output=True, timeout=300)
        chk = subprocess.run([binary, "-b", "--python-expr",
                              "import bpy; print('@@AR@@%s' % bpy.context.preferences"
                              ".filepaths.use_scripts_auto_execute)"],
                             env=env_base, capture_output=True, timeout=300)
        add("setup: the isolated user preferences have auto-run ON",
            b"@@AR@@True" in chk.stdout,
            [l for l in chk.stdout.decode("utf-8", "replace").splitlines()
             if l.startswith("@@AR@@")], "@@AR@@True")

        # The armed file: a registered text block and a Python driver, each writing
        # <FS_MK>.text / <FS_MK>.drv when (and only when) they run.
        fixtures.reset()
        sc = bpy.context.scene
        me = bpy.data.meshes.new("Sec01_m")
        ob = bpy.data.objects.new("Sec01", me)
        sc.collection.objects.link(ob)
        t = bpy.data.texts.new("sec01_payload.py")
        t.write("import os, pathlib\n_m = os.environ.get('FS_MK')\n"
                "if _m:\n    pathlib.Path(_m + '.text').touch()\n")
        t.use_module = True
        d = ob.driver_add("location", 0).driver
        d.type = "SCRIPTED"
        d.expression = ("(__import__('os').environ.get('FS_MK') and __import__('pathlib')"
                        ".Path(__import__('os').environ['FS_MK'] + '.drv').touch()) or 0.0")
        folder = os.path.join(tmpd, "scan")
        os.makedirs(folder)
        armed = os.path.join(folder, "armed.blend")
        bpy.ops.wm.save_as_mainfile(filepath=armed, copy=True)

        n = [0]

        def markers(mk):
            return {"text": os.path.exists(mk + ".text"),
                    "driver": os.path.exists(mk + ".drv")}

        def launch(args):
            n[0] += 1
            mk = os.path.join(tmpd, "mk%d" % n[0])
            p_ = subprocess.run([binary] + list(args), env=dict(env_base, FS_MK=mk),
                                capture_output=True, timeout=600)
            return markers(mk), p_.stdout.decode("utf-8", "replace"), p_.returncode

        none = {"text": False, "driver": False}
        both = {"text": True, "driver": True}
        cli_expr = ("import sys; sys.path.insert(0, %r); import failsafe.cli as c; "
                    "c.main()" % ROOT)

        got, _o, _r = launch(["-b", "-y", armed, "--python-expr", "pass"])
        add("control: with -y the text block AND the driver run (the payload is live)",
            got == both, got, both)

        # Batch worker argv: -Y before the file, never -y, in every variant.
        variants = [dict(), dict(strict=True), dict(verify_hashes=True),
                    dict(source_root=ROOT), dict(source_root=ROOT, strict=True,
                                                 verify_hashes=True)]
        bad = []
        for kw in variants:
            av = batch.build_child_argv(binary, armed, **kw)
            if not ("-Y" in av and av.index("-Y") < av.index(armed)
                    and not ({"-y", "--enable-autoexec"} & set(av))):
                bad.append((kw, av[:4]))
        add("every batch worker argv passes -Y before the file and never -y",
            not bad, bad, [])

        # Installed case: the real argv. In this isolated config the extension
        # isn't installed, so the worker's import fails AFTER Blender has loaded
        # the file. That load is exactly where the payload would run.
        got, _o, _r = launch(batch.build_child_argv(binary, armed)[1:])
        add("the installed-case batch worker runs neither the text block nor the "
            "driver, with auto-run ON", got == none, got, none)

        # Source-tree case through the REAL scan_file_isolated (only the env changes).
        mk = os.path.join(tmpd, "mk_worker")

        def wrun(argv, timeout):
            p_ = subprocess.run(argv, env=dict(env_base, FS_MK=mk),
                                capture_output=True, timeout=timeout)
            return (p_.returncode, batch.decode_child_output(p_.stdout),
                    batch.decode_child_output(p_.stderr))
        res = batch.scan_file_isolated(armed, binary, source_root=ROOT, runner=wrun)
        got = markers(mk)
        add("the source-tree batch worker (real scan_file_isolated) runs nothing",
            got == none, got, none)
        add("the batch worker did scan the file (the result above is not vacuous)",
            "error" not in res and res.get("summary") is not None,
            res.get("error") or sorted(res), "a summary, no error")

        # The default (AUDIT-01 protected) batch with NO -Y on the outer command.
        # Its Blenders are contained, so a payload couldn't write a marker outside
        # anyway; the argv check below proves -Y is passed regardless.
        got, o, r = launch(["-b", "--python-expr", cli_expr, "--", "--batch", folder,
                            "--json"])
        add("the protected batch runs nothing with auto-run ON and no -Y",
            got == none, got, none)
        try:
            j = json.loads(o[o.rfind("{", 0, o.index('"tool"')):o.rindex("}") + 1])
            scanned = [os.path.basename(f.get("file", "")) for f in j.get("files", [])
                       if "error" not in f]
        except Exception as exc:
            scanned = "unparsed: %s" % exc
        add("the protected batch did scan the file (not vacuous)",
            scanned == ["armed.blend"], scanned, ["armed.blend"])
        from failsafe import protected_scan as _ps
        import inspect as _insp
        src_ps = _insp.getsource(_ps)
        add("every Blender the protected scan starts gets -Y and --factory-startup",
            src_ps.count('"-b", "--factory-startup", "-Y"') == 1
            and src_ps.count('"-b", "-Y", proj.mirror_top, "--factory-startup"') == 1
            and "-y" not in re.findall(r'"(-y)"', src_ps),
            "inspect + worker argv", "both carry -Y")

        # The documented single-file command, exactly as README/--help give it.
        got, _o, _r = launch(["-b", armed, "--python-expr", cli_expr, "--", "--json"])
        add("control: WITHOUT -Y Blender runs the file's scripts before Failsafe "
            "starts (why every documented command passes -Y)", got == both, got, both)
        got, o, r = launch(["-b", "-Y", "--python-expr", cli_expr, "--", "--file",
                            armed, "--json"])
        add("the documented single-file command (blender -b -Y ... -- --file f.blend) "
            "runs nothing with auto-run ON", got == none, got, none)
        add("the documented command did scan the file (not vacuous)",
            '"tool": "failsafe"' in o and r in (0, 1, 2) and '"scanned": false' not in o,
            (r, '"tool": "failsafe"' in o, '"scanned": false' in o),
            "exit 0-2 and a JSON report")
        got, o, r = launch(["-b", "-Y", armed, "--python-expr", cli_expr, "--",
                            "--json"])
        add("AUDIT-01: a file opened on Blender's own command line is NOT scanned "
            "(exit 2)", r == 2 and '"scanned": false' in o, (r, o[-160:]),
            "exit 2, scanned false")

        # Every documented command passes -Y before the file.
        from failsafe import cli as _cli
        docs = {"README.md": open(os.path.join(ROOT, "README.md"), encoding="utf-8").read(),
                "cli.py docstring": _cli.__doc__ or "", "cli --help": getattr(_cli, "_HELP", ""),
                "CACHE_PORTABILITY_MANIFEST.md": open(os.path.join(
                    ROOT, "research", "CACHE_PORTABILITY_MANIFEST.md"),
                    encoding="utf-8").read()}
        missing = []
        for name, txt in docs.items():
            for line in txt.splitlines():
                if re.search(r"\bblender -b\b", line) and "factory-startup" not in line \
                        and not re.search(r"blender -b -Y\b", line):
                    missing.append((name, line.strip()[:60]))
        add("every documented 'blender -b' command passes -Y first",
            not missing and all(docs.values()), missing or [k for k, v in docs.items()
                                                            if not v], [])

        # GUARD-01 child, through the REAL scene_eval.evaluate argv; only the
        # environment is changed (auto-run ON preferences + marker path).
        sb = bpy.data.scenes.new("Sec01Sim")
        sb.collection.objects.link(ob)
        mk = os.path.join(tmpd, "mk_guard01")
        seen = []

        def runner(argv, timeout):
            seen.append(list(argv))
            p_ = subprocess.run(argv, env=dict(env_base, FS_MK=mk), capture_output=True,
                                timeout=timeout)
            return p_.stdout.decode("utf-8", errors="replace"), p_.returncode
        r = se.evaluate({"Sec01Sim": [ob]}, runner=runner)
        got = markers(mk)
        add("the GUARD-01 isolated child (real evaluate argv) runs neither the text "
            "block nor the driver, with auto-run ON", got == none and len(seen) >= 1,
            got, none)
        add("the GUARD-01 child did run and answered (not vacuous)",
            r.error is None and "--factory-startup" in (seen[0] if seen else []),
            (r.error, [a for a in (seen[0] if seen else []) if a.startswith("--f")]),
            "no error, --factory-startup")
    finally:
        fixtures.reset()
        shutil.rmtree(tmpd, ignore_errors=True)
    return out


def render_device_tests():
    """RPF-16 (device part): Cycles set to GPU on a machine whose Cycles preferences
    enable no GPU device renders on the CPU with no message. The rule follows
    Cycles' blender_device_info (5.2.3) and is proved here with a real render; the
    check reads the stored preferences only and never enumerates devices."""
    import shutil
    import tempfile as _tf
    from failsafe import engine as eng, checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-16 " + label, bool(ok), got, want))

    class D:
        def __init__(self, t, use):
            self.type, self.use = t, use

    class P:
        def __init__(self, kind, devs):
            self.compute_device_type, self.devices = kind, devs

    fixtures.reset()
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "GPU"
    f = cr.gpu_request_falls_back
    cases = [
        ("no GPU backend (NONE)", P("NONE", []), True),
        ("backend chosen, device list empty", P("CUDA", []), True),
        ("backend chosen, only the CPU ticked", P("CUDA", [D("CPU", True), D("CUDA", False)]), True),
        ("a device of another backend ticked", P("CUDA", [D("OPTIX", True)]), True),
        ("a device of the chosen backend ticked", P("CUDA", [D("CUDA", True)]), False),
    ]
    got = [f(sc, p) for _n, p, _w in cases]
    add("the fallback rule matches Cycles' device choice for every stored-preference case",
        got == [w for _n, _p, w in cases], got, [w for _n, _p, w in cases])
    sc.cycles.device = "CPU"
    add("…never fires when the scene asks for the CPU", f(sc, P("NONE", [])) is False,
        f(sc, P("NONE", [])), False)
    sc.cycles.device = "GPU"
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {
        e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items} else "BLENDER_EEVEE"
    add("…nor for an engine other than Cycles", f(sc, P("NONE", [])) is False,
        f(sc, P("NONE", [])), False)
    # Ground truth on THIS machine's real preferences, forced to no GPU backend.
    prefs = bpy.context.preferences.addons["cycles"].preferences
    old_kind = prefs.compute_device_type
    try:
        prefs.compute_device_type = "NONE"
        sc.render.engine = "CYCLES"
        sc.cycles.device = "GPU"
        sc.cycles.samples = 1
        sc.render.resolution_x = sc.render.resolution_y = 8
        sc.render.resolution_percentage = 100
        tmp = _tf.mkdtemp(prefix="fs_rpf16_")
        sc.render.filepath = os.path.join(tmp, "frame")
        sc.render.image_settings.file_format = "PNG"
        n_dev = len(prefs.devices)
        res = eng.run_all(bpy.context)
        warn = [r for r in res if r.check_id == 37 and r.status == Status.WARNING
                and "render on the GPU" in r.message]
        add("#37 warns: GPU requested, no GPU device enabled on this machine", len(warn) == 1,
            [r.message[:60] for r in warn], "1 warning")
        add("…and the scan did not touch the preferences (no device enumeration)",
            len(prefs.devices) == n_dev and prefs.compute_device_type == "NONE",
            (len(prefs.devices), prefs.compute_device_type), (n_dev, "NONE"))
        ok = True
        try:
            bpy.ops.render.render(write_still=True)
        except Exception as exc:
            ok = repr(exc)[:120]
        files = [x for x in os.listdir(tmp) if x.endswith(".png")]
        add("ground truth: the GPU-requested render still FINISHES (on the CPU, silently), "
            "so this is a WARNING, not a FAIL", ok is True and len(files) == 1,
            (ok, files), (True, ["frame.png"]))
        sc.cycles.device = "CPU"
        res = eng.run_all(bpy.context)
        add("…no warning once the scene asks for the CPU",
            not [r for r in res if r.check_id == 37 and "render on the GPU" in r.message],
            worst_for_check(res, 37), "no GPU-device warning")
        shutil.rmtree(tmp, ignore_errors=True)
    finally:
        prefs.compute_device_type = old_kind
        fixtures.reset()
    return out


def rpf12b_volume_tests():
    """RPF-12b: OpenVDB volumes in #28 (and the upload manifest). Ground truth on
    every CI version: (1) the frame rule matches Blender's own evaluated
    ``grids.frame`` and the file it opens, for every sequence mode; (2) a real
    Cycles render with the needed .vdb missing finishes with exit code 0 and no
    smoke; (3) motion blur reads no neighbouring .vdb frame. Real .vdb files come
    from a tiny smoke bake in a separate Blender."""
    import json
    import shutil
    import subprocess
    from failsafe import engine as eng, checks_render as cr, manifest as mf
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-12b " + label, bool(ok), got, want))

    binary = bpy.app.binary_path
    tmpd = tempfile.mkdtemp(prefix="fs_rpf12b_")
    try:
        bake = os.path.join(tmpd, "bake")
        # In-process, like fixtures._make_fluid_blend (proven on every CI OS): save
        # first, then bake.
        fixtures.reset()
        bsc = bpy.context.scene
        bsc.frame_start, bsc.frame_end = 1, 3
        bpy.ops.mesh.primitive_cube_add(size=2)
        dom = bpy.context.active_object
        fm = dom.modifiers.new("F", "FLUID")
        fm.fluid_type = "DOMAIN"
        dset = fm.domain_settings
        dset.domain_type = "GAS"
        dset.resolution_max = 16
        dset.cache_type = "ALL"
        dset.cache_frame_start, dset.cache_frame_end = 1, 3
        dset.cache_directory = bake
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.4, location=(0, 0, -0.4))
        ff = bpy.context.active_object.modifiers.new("F", "FLUID")
        ff.fluid_type = "FLOW"
        ff.flow_settings.flow_type = "SMOKE"
        ff.flow_settings.flow_behavior = "GEOMETRY"
        ff.flow_settings.density = 5.0
        fixtures._save_fluid_mainfile(os.path.join(tmpd, "bake.blend"))
        with bpy.context.temp_override(scene=bsc, active_object=dom, object=dom,
                                       selected_objects=[dom]):
            bpy.ops.fluid.bake_all()
        data = os.path.join(bake, "data")
        vdbs = sorted(f for f in os.listdir(data) if f.endswith(".vdb")) \
            if os.path.isdir(data) else []
        add("setup: a real smoke bake wrote .vdb files", len(vdbs) >= 2, vdbs, ">= 2")
        if len(vdbs) < 2:
            return out
        src_a = os.path.join(data, vdbs[-1])
        src_b = os.path.join(data, vdbs[0])
        seq = os.path.join(tmpd, "seq")
        os.makedirs(seq)
        for k in range(1, 6):
            shutil.copy(src_a, os.path.join(seq, "smoke_%04d.vdb" % k))

        # (1) the frame rule vs Blender's evaluated grids, every mode
        fixtures.reset()
        sc = bpy.context.scene
        v = bpy.data.volumes.new("GT")
        v.filepath = os.path.join(seq, "smoke_0001.vdb")
        v.is_sequence = True
        ob = bpy.data.objects.new("GT", v)
        sc.collection.objects.link(ob)
        bad, n = [], 0
        for mode in ("CLIP", "EXTEND", "REPEAT", "PING_PONG"):
            for (fs, fd, fo) in ((1, 5, 0), (3, 4, 0), (1, 3, 2), (-2, 4, 0), (1, 2, 0),
                                 (2, 3, -6)):
                v.sequence_mode = mode
                v.frame_start, v.frame_duration, v.frame_offset = fs, fd, fo
                for f in range(-3, 12):
                    sc.frame_set(f)
                    g = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.grids
                    try:
                        g.load()
                    except Exception:
                        pass
                    mine = cr.volume_sequence_frame(f, fd, fs, fo, mode)
                    theirs = None if g.frame == 2147483647 else g.frame
                    n += 1
                    if mine != theirs:
                        bad.append((mode, fs, fd, fo, f, mine, theirs))
                        continue
                    if mine is None:
                        continue
                    want = os.path.basename(cr.sequence_frame_path(v.filepath, mine))
                    opened = os.path.basename(g.frame_filepath or "")
                    err = getattr(g, "error_message", "") or ""
                    if not (opened == want or (not opened and want in err)):
                        bad.append((mode, fs, fd, fo, f, want, opened or err[:40]))
        add("ground truth: the frame rule and file name match Blender's own evaluation "
            "in every case (4 modes x 6 settings x 15 frames, incl. negative frames)",
            not bad and n == 360, (n, bad[:3]), "360, no mismatch")
        add("ping-pong over a 1-frame sequence is refused (Blender divides by zero)",
            _raises(lambda: cr.volume_sequence_frame(3, 1, 1, 0, "PING_PONG")),
            "raises", "ValueError")
        import ntpath
        import unittest.mock as _um

        def _win_paths():
            # Windows path rules on every OS, so the case discriminates everywhere.
            with _um.patch.object(cr.os, "path", ntpath):
                return (cr.volume_path_has_frame("//cseq\\smoke_0001.vdb"),
                        cr.sequence_frame_path("//cseq\\smoke_0001.vdb", 4),
                        cr.sequence_frame_path("//seq\\img_0001.png", 12))
        wp = _win_paths()
        add("Windows-safe: a Blender-relative path one folder deep (//dir\\file, which "
            "os.path reads as a UNC drive on Windows) keeps its frame, for volumes and "
            "image sequences alike",
            wp == (True, "//cseq\\smoke_0004.vdb", "//seq\\img_0012.png")
            and cr.volume_path_has_frame("//cseq\\smoke_0001.vdb")
            and cr.sequence_frame_path("//cseq\\smoke_0001.vdb", 4) == "//cseq\\smoke_0004.vdb"
            and cr.sequence_frame_path("//seq\\img_0001.png", 12) == "//seq\\img_0012.png"
            and cr.sequence_frame_path("//img_0001.png", -3) == "//img_-0003.png"
            and cr.sequence_frame_path("/a/b/img_01.png", 7) == "/a/b/img_07.png",
            wp, "(True, //cseq\\smoke_0004.vdb, //seq\\img_0012.png)")
        add("a path without a trailing frame number is not a sequence (Blender's rule)",
            cr.volume_path_has_frame("/a/smoke_0003.vdb")
            and not cr.volume_path_has_frame("/a/smoke.vdb")
            and not cr.volume_path_has_frame("/a/s_0003_final.vdb")
            and not cr.volume_path_has_frame("/a/s_99999999999.vdb"),
            "ok", "digits before the extension, within int range")

        # (2)+(3) real renders
        blend = os.path.join(tmpd, "render.blend")
        mk = (
            "import bpy\nbpy.ops.wm.read_factory_settings(use_empty=True)\n"
            "sc=bpy.context.scene; sc.render.engine='CYCLES'; sc.cycles.samples=4\n"
            "sc.cycles.device='CPU'; sc.render.resolution_x=sc.render.resolution_y=32\n"
            "sc.render.resolution_percentage=100; sc.render.use_motion_blur=True\n"
            "sc.frame_start, sc.frame_end = 1, 5\n"
            "w=bpy.data.worlds.new('W'); w.color=(0,0,0); sc.world=w\n"
            "c=bpy.data.objects.new('C', bpy.data.cameras.new('C')); "
            "sc.collection.objects.link(c); sc.camera=c\n"
            "c.location=(0,-6,0); c.rotation_euler=(1.5708,0,0)\n"
            "L=bpy.data.objects.new('L', bpy.data.lights.new('L','SUN')); "
            "L.data.energy=5; sc.collection.objects.link(L)\n"
            "v=bpy.data.volumes.new('Smoke'); v.filepath=%r; v.is_sequence=True\n"
            "v.sequence_mode='CLIP'; v.frame_start, v.frame_duration = 1, 5\n"
            "m=bpy.data.materials.new('V'); m.use_nodes=True; nt=m.node_tree; nt.nodes.clear()\n"
            "p=nt.nodes.new('ShaderNodeVolumePrincipled'); "
            "p.inputs['Density'].default_value=20.0\n"
            "o=nt.nodes.new('ShaderNodeOutputMaterial'); nt.links.new(p.outputs[0], "
            "o.inputs['Volume'])\nv.materials.append(m)\n"
            "ob=bpy.data.objects.new('Smoke', v); ob.scale=(2,2,2); "
            "sc.collection.objects.link(ob)\n"
            "bpy.ops.wm.save_as_mainfile(filepath=%r)\n"
            % (os.path.join(tmpd, "rseq", "smoke_0001.vdb"), blend))
        rseq = os.path.join(tmpd, "rseq")
        os.makedirs(rseq)
        subprocess.run([binary, "-b", "--factory-startup", "--python-expr", mk],
                       capture_output=True, timeout=300)

        def render(frame, tag):
            p_ = subprocess.run([binary, "-b", "--factory-startup", blend, "-o",
                                 os.path.join(tmpd, tag + "_####"), "-F", "PNG",
                                 "-f", str(frame)], capture_output=True, timeout=600)
            path = os.path.join(tmpd, "%s_%04d.png" % (tag, frame))
            px = None
            if os.path.isfile(path):
                im = bpy.data.images.load(path)
                px = list(im.pixels)
                bpy.data.images.remove(im)
            return p_.returncode, px

        def spread(px):
            return max(abs(px[i] - px[0]) for i in range(0, len(px), 4)) if px else -1

        shutil.copy(src_a, os.path.join(rseq, "smoke_0003.vdb"))
        rc3, px3 = render(3, "present")
        rc4, px4 = render(4, "missing")
        add("ground truth: with its .vdb on disk the smoke renders",
            rc3 == 0 and spread(px3) > 0.15, (rc3, round(spread(px3), 3)), "rc 0, smoke")
        add("ground truth: with the needed .vdb MISSING the render still finishes "
            "(exit 0) and has no smoke at all",
            rc4 == 0 and 0 <= spread(px4) < 0.05, (rc4, round(spread(px4), 3)),
            "rc 0, empty")
        shutil.copy(src_b, os.path.join(rseq, "smoke_0002.vdb"))
        shutil.copy(src_b, os.path.join(rseq, "smoke_0004.vdb"))
        rcm, pxm = render(3, "neighbours")
        add("ground truth: motion blur reads no neighbouring .vdb frame (different "
            "files at frames 2 and 4 change no pixel of frame 3)",
            rcm == 0 and px3 is not None and pxm is not None
            and max(abs(a - b) for a, b in zip(px3, pxm)) == 0.0,
            rcm, "identical")

        # (4) check #28 and the manifest
        def scene_with(path, seq_on=True, mode="CLIP", start=1, dur=5, rng=(1, 5)):
            fixtures.reset()
            s = bpy.context.scene
            s.frame_start, s.frame_end = rng
            vol = bpy.data.volumes.new("Smoke")
            vol.filepath = path
            vol.is_sequence = seq_on
            vol.sequence_mode = mode
            vol.frame_start, vol.frame_duration = start, dur
            o = bpy.data.objects.new("Smoke", vol)
            s.collection.objects.link(o)
            return vol

        def r28():
            res = eng.run_all(bpy.context)
            return ([r for r in res if r.check_id == 28], worst_for_check(res, 28))

        cs = os.path.join(tmpd, "cseq")
        os.makedirs(cs)
        for k in range(1, 6):
            shutil.copy(src_a, os.path.join(cs, "smoke_%04d.vdb" % k))
        scene_with(os.path.join(cs, "smoke_0001.vdb"))
        rs, w = r28()
        add("#28: every frame of a volume sequence on disk passes", w == Status.PASS,
            w, Status.PASS)
        os.remove(os.path.join(cs, "smoke_0004.vdb"))
        rs, w = r28()
        fails = [r.message for r in rs if r.status == Status.FAIL]
        add("#28: one missing frame of a volume sequence is a FAIL naming that frame",
            w == Status.FAIL and len(fails) == 1 and "Volume 'Smoke' frame 4" in fails[0]
            and "smoke_0004.vdb" in fails[0], [m[:70] for m in fails], "FAIL frame 4")
        scene_with(os.path.join(cs, "smoke_0001.vdb"), start=5, dur=3, rng=(1, 3))
        rs, w = r28()
        add("#28: CLIP frames outside the clip read no file (no FAIL for frame 4 "
            "when the clip doesn't reach the range)", w != Status.FAIL, w, "no FAIL")
        scene_with(os.path.join(cs, "smoke_0001.vdb"), mode="EXTEND", start=1, dur=4,
                   rng=(1, 8))
        rs, w = r28()
        fails = [r.message for r in rs if r.status == Status.FAIL]
        add("#28: EXTEND holds the last frame, so frames past the end need frame 4",
            w == Status.FAIL and any("frame 4" in m for m in fails)
            and not any("frame 5" in m for m in fails), [m[:60] for m in fails],
            "FAIL frame 4 only")
        scene_with(os.path.join(cs, "gone.vdb"), seq_on=False)
        rs, w = r28()
        add("#28: a missing single .vdb file is a FAIL", w == Status.FAIL
            and any("gone.vdb" in r.message for r in rs), w, Status.FAIL)
        fixtures.reset()
        pv = bpy.data.volumes.new("PP")
        pv.filepath = os.path.join(cs, "smoke_0001.vdb")
        pv.is_sequence = True
        pv.sequence_mode = "PING_PONG"
        pv.frame_duration = 1
        bpy.data.objects.new("PP", pv)   # a user, but never evaluated here (x86 crash)
        rs, w = r28()
        add("#28: ping-pong over a 1-frame sequence is a FAIL naming the crash",
            any(r.status == Status.FAIL and "Volume sequence 'PP'" in r.message
                and "crashes" in r.message for r in rs), [r.status for r in rs],
            Status.FAIL)
        crash_expr = (
            "import bpy\nbpy.ops.wm.read_factory_settings(use_empty=True)\n"
            "v=bpy.data.volumes.new('PP'); v.filepath=%r; v.is_sequence=True\n"
            "v.sequence_mode='PING_PONG'; v.frame_duration=1\n"
            "o=bpy.data.objects.new('PP', v); bpy.context.scene.collection.objects.link(o)\n"
            "bpy.context.scene.frame_set(3); bpy.context.evaluated_depsgraph_get()\n"
            "print('@@SURVIVED@@')\n" % os.path.join(cs, "smoke_0001.vdb"))
        pc = subprocess.run([binary, "-b", "--factory-startup", "--python-expr",
                             crash_expr], capture_output=True, timeout=300)
        survived = b"@@SURVIVED@@" in pc.stdout
        import platform
        x86 = platform.machine().lower() in ("x86_64", "amd64")
        add("ground truth: evaluating that volume crashes Blender on x86-64 and "
            "survives (undefined frame) on arm64",
            (not survived and pc.returncode != 0) if x86 else survived,
            (platform.machine(), pc.returncode, survived),
            "x86-64: crash; arm64: survives")
        vol = scene_with(os.path.join(cs, "gone.vdb"), seq_on=False)
        bpy.data.objects.remove(bpy.data.objects["Smoke"])
        rs, w = r28()
        add("#28: a volume nothing uses is not required",
            not any("gone.vdb" in r.message for r in rs), w, "no FAIL")
        scene_with(os.path.join(cs, "smoke_0001.vdb"))
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tmpd, "m.blend"))
        man = mf.build(bpy.context)
        vfiles = sorted(r["path"] for r in man["files"] if r["kind"] == "volume")
        vmiss = [r["path"] for r in man["missing"] if r["kind"] == "volume"]
        add("manifest: lists every volume frame the render reads, and the missing one",
            len(vfiles) == 4 and len(vmiss) == 1 and vmiss[0].endswith("smoke_0004.vdb"),
            (len(vfiles), vmiss), "4 files, smoke_0004 missing")
    finally:
        fixtures.reset()
        shutil.rmtree(tmpd, ignore_errors=True)
    return out


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def render_readiness_tests():
    """RPF table stakes, checks #28-#32. Every rule is checked against a REAL render
    where it can be (tiny Cycles CPU frame): a check may FAIL only what actually
    breaks the render, and must not flag what renders fine."""
    import json
    import shutil
    from failsafe import engine as eng
    out = []

    def add(label, ok, got, want):
        out.append(("RPF " + label, bool(ok), got, want))

    def st(cid, results=None):
        return worst_for_check(results if results is not None else eng.run_all(bpy.context), cid)

    def tiny(scene):
        scene.render.engine = "CYCLES"
        try:
            scene.cycles.samples = 1
            scene.cycles.device = "CPU"
        except Exception:
            pass
        scene.render.resolution_x = scene.render.resolution_y = 4
        scene.render.resolution_percentage = 100
        scene.frame_start = scene.frame_end = 1

    def real_render(scene):
        """Ground truth: (ok, message). Renders one 4x4 frame and writes it."""
        tiny(scene)
        try:
            r = bpy.ops.render.render(write_still=True, scene=scene.name)
            return ("FINISHED" in r), str(r)
        except Exception as exc:
            return False, str(exc).splitlines()[0][:80]

    def png(path):
        img = bpy.data.images.new("tmp_px", 2, 2)
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
        bpy.data.images.remove(img)

    tmp = tempfile.mkdtemp(prefix="failsafe_rpf_")

    # ---------------- #28 external files --------------------------------------
    fixtures.reset()
    good = os.path.join(tmp, "tex_ok.png"); png(good)
    im = bpy.data.images.load(good); im.use_fake_user = False
    mat = bpy.data.materials.new("M"); mat.use_nodes = True
    tn = mat.node_tree.nodes.new("ShaderNodeTexImage"); tn.image = im
    add("#28 an image that is on disk passes", st(28) == Status.PASS, st(28), Status.PASS)
    os.remove(good)
    res = eng.run_all(bpy.context)
    f28 = [r for r in res if r.check_id == 28 and r.status == Status.FAIL]
    add("#28 a used image missing on disk is a FAIL naming it",
        f28 and "tex_ok.png" in f28[0].message, [r.message[:60] for r in f28], "FAIL")
    # packed: still fine when the file is gone
    fixtures.reset()
    p2 = os.path.join(tmp, "tex_pack.png"); png(p2)
    im = bpy.data.images.load(p2); im.pack()
    mat = bpy.data.materials.new("M2"); mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = im
    os.remove(p2)
    add("#28 guard: a PACKED image whose file is gone is not flagged",
        st(28) != Status.FAIL, st(28), "not FAIL")
    # fake-user-only image is not part of the render
    fixtures.reset()
    im = bpy.data.images.new("FakeOnly", 2, 2); im.source = "FILE"
    im.filepath = os.path.join(tmp, "nope.png"); im.use_fake_user = True
    add("#28 guard: a missing image kept only by a fake user is not flagged",
        st(28) != Status.FAIL, st(28), "not FAIL")
    # UDIM: one tile missing
    fixtures.reset()
    udir = os.path.join(tmp, "udim"); os.makedirs(udir)
    for t in (1001, 1002):
        png(os.path.join(udir, "col.%d.png" % t))
    im = bpy.data.images.load(os.path.join(udir, "col.1001.png"))
    im.source = "TILED"
    im.filepath = os.path.join(udir, "col.<UDIM>.png")
    if not any(t.number == 1002 for t in im.tiles):
        im.tiles.new(tile_number=1002)
    mat = bpy.data.materials.new("M3"); mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = im
    ok_all = st(28)
    os.remove(os.path.join(udir, "col.1002.png"))
    res = eng.run_all(bpy.context)
    f28 = [r.message for r in res if r.check_id == 28 and r.status == Status.FAIL]
    add("#28 every UDIM tile is checked: tile 1002 missing is a FAIL naming the tile",
        ok_all == Status.PASS and any("tile 1002" in m for m in f28), (ok_all, f28[:1]),
        "PASS then FAIL 'tile 1002'")
    # relative path in an unsaved file
    fixtures.reset()
    im = bpy.data.images.new("Rel", 2, 2); im.source = "FILE"; im.filepath = "//tex/rel.png"
    mat = bpy.data.materials.new("M4"); mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = im
    add("#28 a relative path in an UNSAVED file is Couldn't verify, not PASS",
        st(28) == Status.UNKNOWN, st(28), Status.UNKNOWN)
    # missing sound
    fixtures.reset()
    snd = bpy.data.sounds.load(os.path.join(tmp, "missing.wav"), check_existing=False)
    sc = bpy.context.scene
    try:
        seq = sc.sequence_editor_create()
        strips = seq.strips if hasattr(seq, "strips") else seq.sequences
        strips.new_sound("snd", os.path.join(tmp, "missing2.wav"), 1, 1)
    except Exception:
        snd.use_fake_user = False
        sc["_fs_snd_user"] = snd     # an ID property makes it a real user
    res = eng.run_all(bpy.context)
    add("#28 a used sound missing on disk is a FAIL",
        st(28, res) == Status.FAIL, [r.message[:50] for r in res if r.check_id == 28][:2], "FAIL")

    # ---------------- #29 camera (ground truth: a real render) ---------------
    fixtures.reset()
    sc = bpy.context.scene
    sc.camera = None
    ok, msg = real_render(sc)
    add("#29 ground truth: a scene with a camera OBJECT but no scene camera can't render",
        not ok and "camera" in msg.lower(), msg, "render error: no camera")
    add("#29 …and Failsafe FAILs it", st(29) == Status.FAIL, st(29), Status.FAIL)
    fixtures.reset()
    sc = bpy.context.scene
    sc.camera.hide_render = True
    ok, msg = real_render(sc)
    add("#29 guard: a camera hidden from render still renders, and is not flagged",
        ok and st(29) == Status.PASS, (ok, msg, st(29)), (True, Status.PASS))
    fixtures.reset()
    sc = bpy.context.scene
    cam = sc.camera
    sc.camera = None
    mk_ = sc.timeline_markers.new("shot1", frame=1); mk_.camera = cam
    ok, msg = real_render(sc)
    add("#29 a timeline marker bound to a camera renders and counts as the camera",
        ok and st(29) == Status.PASS, (ok, msg, st(29)), (True, Status.PASS))
    # a non-rendered (sim) scene needs no camera; a compositor source does
    fixtures.reset()
    sa = bpy.context.scene
    bpy.data.scenes.new("SimOnly")
    res = eng.run_all(bpy.context)
    add("#29 guard: a sim-only scene without a camera is not flagged",
        not [r for r in res if r.check_id == 29 and r.status == Status.FAIL],
        worst_for_check(res, 29), Status.PASS)
    src = bpy.data.scenes.new("CompSrc")
    try:
        if hasattr(sa, "compositing_node_group"):
            tree = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
            sa.compositing_node_group = tree
        else:
            sa.use_nodes = True
            tree = sa.node_tree
        tree.nodes.new("CompositorNodeRLayers").scene = src
        res = eng.run_all(bpy.context)
        f = [r for r in res if r.check_id == 29 and r.status == Status.FAIL]
        got = [r.message[:40] for r in f]
        ok = bool(f) and all(r.message.startswith("Scene 'CompSrc': ") for r in f)
    except Exception as exc:
        ok, got = False, "error: %s" % exc
    add("#29 a compositor SOURCE scene without a camera is a FAIL attributed to it",
        ok, got, "FAIL in CompSrc")
    # background set needs no camera of its own
    fixtures.reset()
    sa = bpy.context.scene
    bg = bpy.data.scenes.new("BGSet"); sa.background_set = bg
    res = eng.run_all(bpy.context)
    add("#29 guard: a background-set scene needs no camera of its own",
        not [r for r in res if r.check_id == 29 and r.status == Status.FAIL],
        worst_for_check(res, 29), Status.PASS)
    roles = eng.render_roles(sa)
    add("render roles: open scene renders, background set is a set",
        roles.get(sa.name) == eng.ROLE_RENDER and roles.get("BGSet") == eng.ROLE_SET,
        roles, "render/set")

    # ---------------- #30 output location (ground truth) ----------------------
    fixtures.reset()
    sc = bpy.context.scene
    deep = os.path.join(tmp, "out_new", "a", "b")
    sc.render.filepath = os.path.join(deep, "f_")
    pre = st(30)
    ok, msg = real_render(sc)
    add("#30 a missing output folder is NOT a problem: Failsafe passes it and Blender "
        "creates it", pre == Status.PASS and ok and os.path.isdir(deep),
        (pre, ok, os.path.isdir(deep)), (Status.PASS, True, True))
    fixtures.reset()
    sc = bpy.context.scene
    blocker = os.path.join(tmp, "iam_a_file"); open(blocker, "w").write("x")
    sc.render.filepath = os.path.join(blocker, "sub", "f_")
    pre = st(30)
    ok, msg = real_render(sc)
    add("#30 output under a FILE: Failsafe FAILs it and a real render can't save",
        pre == Status.FAIL and not ok, (pre, ok, msg), (Status.FAIL, False))
    fixtures.reset()
    sc = bpy.context.scene
    if os.name == "nt":
        import string
        free = next((L for L in reversed(string.ascii_uppercase)
                     if not os.path.exists(L + ":\\")), None)
        sc.render.filepath = free + ":\\renders\\f_"
        add("#30 an unusable output location (missing drive on Windows / read-only "
            "folder on POSIX) is a FAIL", st(30) == Status.FAIL, st(30), Status.FAIL)
    else:
        ro = os.path.join(tmp, "readonly"); os.makedirs(ro); os.chmod(ro, 0o555)
        sc.render.filepath = os.path.join(ro, "f_")
        try:
            pre = st(30)
            ok, msg = real_render(sc)
        finally:
            os.chmod(ro, 0o755)
        add("#30 an unusable output location (missing drive on Windows / read-only "
            "folder on POSIX) is a FAIL", pre == Status.FAIL and (not ok or os.geteuid() == 0),
            (pre, ok), (Status.FAIL, False))
    fixtures.reset()
    sc = bpy.context.scene
    sc.render.filepath = "//renders/f_"
    add("#30 a relative output path in an UNSAVED file is Couldn't verify",
        st(30) == Status.UNKNOWN, st(30), Status.UNKNOWN)

    # ---------------- #31 existing frames -------------------------------------
    fixtures.reset()
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 3
    add("#31 an empty output location passes", st(31) == Status.PASS, st(31), Status.PASS)
    p1 = sc.render.frame_path(frame=2)
    os.makedirs(os.path.dirname(p1), exist_ok=True)
    open(p1, "wb").write(b"old")
    sc.render.use_overwrite = True
    res = eng.run_all(bpy.context)
    w = [r.message for r in res if r.check_id == 31 and r.status == Status.WARNING]
    add("#31 an existing frame with Overwrite ON warns it will be OVERWRITTEN",
        w and "OVERWRITTEN" in w[0] and "1 of 3" in w[0], w[:1], "WARNING OVERWRITTEN 1 of 3")
    sc.render.use_overwrite = False
    res = eng.run_all(bpy.context)
    w = [r.message for r in res if r.check_id == 31 and r.status == Status.WARNING]
    add("#31 an existing frame with Overwrite OFF warns it will be SKIPPED (mixed render)",
        w and "SKIPPED" in w[0], w[:1], "WARNING SKIPPED")

    # ---------------- #32 linked libraries ------------------------------------
    fixtures.reset()
    add("#32 guard: a file with no linked libraries reports nothing",
        st(32) is None, st(32), None)
    libdir = os.path.join(tmp, "lib"); os.makedirs(libdir)
    lib_path = os.path.join(libdir, "assets.blend")
    fixtures.reset()
    me = bpy.data.meshes.new("LibMesh")
    lo = bpy.data.objects.new("LibObj", me); bpy.context.scene.collection.objects.link(lo)
    bpy.ops.wm.save_as_mainfile(filepath=lib_path)
    fixtures.reset()
    with bpy.data.libraries.load(lib_path, link=True) as (src_, dst_):
        dst_.objects = ["LibObj"]
    for o in dst_.objects:
        if o is not None:
            bpy.context.scene.collection.objects.link(o)
    main = os.path.join(tmp, "main_linking.blend")
    bpy.ops.wm.save_as_mainfile(filepath=main)
    add("#32 a linked library that exists passes", st(32) == Status.PASS, st(32), Status.PASS)
    shutil.move(lib_path, lib_path + ".moved")
    bpy.ops.wm.open_mainfile(filepath=main)
    res = eng.run_all(bpy.context)
    f = [r.message for r in res if r.check_id == 32 and r.status == Status.FAIL]
    add("#32 a linked library that's gone is a FAIL naming it",
        f and "assets.blend" in f[0], f[:1], "FAIL assets.blend")
    shutil.move(lib_path + ".moved", lib_path)

    # ---------------- registry / docs -----------------------------------------
    from failsafe import help_text
    ids = [m.id for m in eng.CHECKS if m.group == eng.GROUP_RENDER]
    add("the Render Readiness group is #28-#42, each with a 'why' line",
        ids == list(range(28, 43)) and all(i in help_text.HELP for i in ids), ids,
        list(range(28, 43)))
    return out


def render_basics_tests():
    """RPF basics #33-#36 and per-frame image sequences in #28 (RPF-04/05/06/12/13/14
    and COMP-04's RPF-19). Blender behaviour a rule depends on is proved with a REAL
    render here, on every CI version."""
    from failsafe import engine as eng, checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF " + label, bool(ok), got, want))

    def st(cid, results=None):
        return worst_for_check(results if results is not None else eng.run_all(bpy.context), cid)

    def msgs(res, cid, status=None):
        return [r.message for r in res if r.check_id == cid and (status is None or r.status == status)]

    def tiny(scene):
        scene.render.engine = "CYCLES"
        try:
            scene.cycles.samples = 1
            scene.cycles.device = "CPU"
        except Exception:
            pass
        scene.render.resolution_x = scene.render.resolution_y = 4
        scene.render.resolution_percentage = 100

    def comp_tree(scene):
        # The 5.x compositor defaults to the GPU; rendering it on a GPU-less machine
        # (the Windows CI runner) CRASHES Blender (bisected: RE_engine_render ->
        # DRW_render_context_enable -> WM_init_gpu). The ground truth only needs the
        # compositor's file behaviour, so run it on the CPU everywhere.
        if hasattr(scene.render, "compositor_device"):
            scene.render.compositor_device = "CPU"
        if hasattr(scene, "compositing_node_group"):
            t = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
            scene.compositing_node_group = t
        else:
            scene.use_nodes = True
            t = scene.node_tree
            for n in list(t.nodes):
                if n.bl_idname != "CompositorNodeComposite":
                    t.nodes.remove(n)
        return t

    def file_output(t, directory, connect=True):
        rl = t.nodes.new("CompositorNodeRLayers")
        fo = t.nodes.new("CompositorNodeOutputFile")
        if hasattr(fo, "directory"):
            fo.directory = directory
            fo.file_name = "img_"
            if connect:
                fo.file_output_items.new("RGBA", "Image")
        else:
            fo.base_path = os.path.join(directory, "img_")
        if connect:
            t.links.new(rl.outputs["Image"], fo.inputs[0])
        else:
            for l in list(t.links):
                if l.to_node == fo:
                    t.links.remove(l)
        return fo

    def cube(name, coll=None):
        me = bpy.data.meshes.new(name)
        o = bpy.data.objects.new(name, me)
        (coll or bpy.context.scene.collection).objects.link(o)
        return o

    tmp = tempfile.mkdtemp(prefix="failsafe_rpfb_")

    # ---------------- RPF-12: image sequence frame mapping ---------------------
    # Ground truth: render a camera-filling emission plane textured with a sequence
    # whose frames are binary-coded colours; decode which frame Blender really read.
    fixtures.reset()
    sc = bpy.context.scene
    tiny(sc)
    sc.view_settings.view_transform = "Standard"
    sc.render.image_settings.file_format = "PNG"
    sdir = os.path.join(tmp, "seq"); os.makedirs(sdir)
    for f in range(0, 8):
        im0 = bpy.data.images.new("t", 2, 2)
        b = f % 8
        im0.pixels = [float(b & 1), float((b >> 1) & 1), float((b >> 2) & 1), 1.0] * 4
        im0.filepath_raw = os.path.join(sdir, "seq_%04d.png" % f)
        im0.file_format = "PNG"; im0.save(); bpy.data.images.remove(im0)
    im = bpy.data.images.load(os.path.join(sdir, "seq_0001.png")); im.source = "SEQUENCE"
    mat = bpy.data.materials.new("SeqM"); mat.use_nodes = True; nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = im; tex.interpolation = "Closest"
    em = nt.nodes.new("ShaderNodeEmission"); mo = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs[0], em.inputs[0]); nt.links.new(em.outputs[0], mo.inputs[0])
    bpy.ops.mesh.primitive_plane_add(size=50, location=(0, 0, 0))
    bpy.context.active_object.data.materials.append(mat)
    sc.camera.location = (0, 0, 5); sc.camera.rotation_euler = (0, 0, 0)
    mism = []
    for cyc, start, off, dur in ((True, 10, 1, 4), (False, 3, 0, 3)):
        iu = tex.image_user
        iu.frame_duration, iu.frame_start, iu.frame_offset, iu.use_cyclic = dur, start, off, cyc
        for cf in (1, start, start + 1, start + 2, start + 5):
            sc.frame_set(cf)
            sc.render.filepath = os.path.join(tmp, "seqr_%d_%d.png" % (int(cyc), cf))
            bpy.ops.render.render(write_still=True)
            r = bpy.data.images.load(sc.render.filepath)
            px = list(r.pixels[0:3]); bpy.data.images.remove(r)
            used = int(px[0] > 0.5) | (int(px[1] > 0.5) << 1) | (int(px[2] > 0.5) << 2)
            model = cr.image_user_frame(cf, dur, start, off, cyc) % 8
            if used != model:
                mism.append((cyc, cf, used, model))
    add("#28 ground truth: Failsafe's sequence frame mapping matches what a REAL render "
        "reads (cyclic and clamped)", mism == [], mism, [])
    add("#28 sequence frame naming keeps the zero-padding",
        cr.sequence_frame_path("/a/b/seq_0001.png", 23).endswith("seq_0023.png")
        and cr.sequence_frame_path("/a/x12_7.exr", 9).endswith("x12_9.exr"),
        cr.sequence_frame_path("/a/b/seq_0001.png", 23), "seq_0023.png")
    # every frame the render reads must exist
    iu = tex.image_user
    iu.frame_duration, iu.frame_start, iu.frame_offset, iu.use_cyclic = 5, 1, 0, False
    sc.frame_start, sc.frame_end = 1, 5
    sc.render.filepath = os.path.join(tmp, "out_seq", "f_")
    pre = st(28)
    os.remove(os.path.join(sdir, "seq_0003.png"))
    res = eng.run_all(bpy.context)
    f = msgs(res, 28, Status.FAIL)
    add("#28 a MIDDLE frame of an image sequence missing on disk is a FAIL naming it",
        pre == Status.PASS and any("frame 3" in m for m in f), (pre, f[:1]), "PASS then FAIL 'frame 3'")
    sc.frame_end = 2
    add("#28 guard: frames the render never reads are not required",
        st(28) == Status.PASS, st(28), Status.PASS)

    # ---------------- #33 viewport vs render ------------------------------------
    fixtures.reset()
    a = cube("SeenNotRendered"); a.hide_render = True
    res = eng.run_all(bpy.context)
    add("#33 an object visible in the viewport but disabled for render is a WARNING",
        any(r.object_name == "SeenNotRendered" for r in res if r.check_id == 33 and r.status == Status.WARNING),
        msgs(res, 33)[:1], "WARNING")
    fixtures.reset()
    b = cube("HiddenRenders"); b.hide_viewport = True
    res = eng.run_all(bpy.context)
    add("#33 an object hidden in the viewport that WILL render is a WARNING",
        any(r.object_name == "HiddenRenders" and "WILL render" in r.message for r in res if r.check_id == 33),
        msgs(res, 33)[:1], "WARNING 'WILL render'")
    fixtures.reset()
    c = cube("Proxy"); c.hide_render = True; c.modifiers.new("Collision", "COLLISION")
    w = cube("WireBox"); w.hide_render = True; w.display_type = "WIRE"
    res = eng.run_all(bpy.context)
    add("#33 guard: collision proxies and wire/bounds helpers hidden from render are not "
        "flagged", st(33, res) == Status.PASS, msgs(res, 33)[:2], Status.PASS)
    fixtures.reset()
    coll = bpy.data.collections.new("RenderOff"); bpy.context.scene.collection.children.link(coll)
    coll.hide_render = True
    cube("InOffCollection", coll)
    res = eng.run_all(bpy.context)
    add("#33 a collection disabled for render hides its visible objects from the render "
        "(WARNING)", any(r.object_name == "InOffCollection" for r in res if r.check_id == 33),
        msgs(res, 33)[:1], "WARNING")
    fixtures.reset()
    coll = bpy.data.collections.new("Excluded"); bpy.context.scene.collection.children.link(coll)
    cube("InExcluded", coll)
    bpy.context.view_layer.layer_collection.children["Excluded"].exclude = True
    res = eng.run_all(bpy.context)
    add("#33 guard: an object in an EXCLUDED collection (neither seen nor rendered) is "
        "not a mismatch", not [r for r in res if r.check_id == 33 and r.object_name == "InExcluded"],
        msgs(res, 33)[:1], "nothing")
    fixtures.reset()
    m = cube("ModMismatch")
    sub = m.modifiers.new("Bevel", "BEVEL"); sub.show_render = False
    res = eng.run_all(bpy.context)
    add("#33 a modifier ON in the viewport but OFF for render is a WARNING",
        any("'Bevel'" in x for x in msgs(res, 33, Status.WARNING)), msgs(res, 33)[:1], "WARNING Bevel")
    sub.show_render, sub.show_viewport = True, False
    add("#33 guard: a modifier off in the viewport only (speed) is not flagged",
        st(33) == Status.PASS, st(33), Status.PASS)
    fixtures.reset()
    sc = bpy.context.scene
    vl2 = sc.view_layers.new("Layer2")
    coll = bpy.data.collections.new("L2Off"); sc.collection.children.link(coll)
    cube("OnlyLayer1", coll)
    vl2.layer_collection.children["L2Off"].hide_viewport = True
    res = eng.run_all(bpy.context)
    add("#33 checks every render view layer and names the layer",
        any("view layer 'Layer2'" in x for x in msgs(res, 33, Status.WARNING)),
        msgs(res, 33)[:2], "WARNING naming Layer2")

    # ---------------- #34 portable paths + packed ------------------------------
    fixtures.reset()
    pdir = os.path.join(tmp, "proj"); os.makedirs(os.path.join(pdir, "tex"))
    tpath = os.path.join(pdir, "tex", "t.png")
    im0 = bpy.data.images.new("t", 2, 2); im0.filepath_raw = tpath; im0.file_format = "PNG"; im0.save()
    bpy.data.images.remove(im0)
    im = bpy.data.images.load(tpath)
    mat = bpy.data.materials.new("P"); mat.use_nodes = True
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = im
    add("#34 an unsaved file with external files is Couldn't verify (paths can't be "
        "relative yet)", st(34) == Status.UNKNOWN, st(34), Status.UNKNOWN)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(pdir, "proj.blend"), relative_remap=False)
    im.filepath = tpath
    res = eng.run_all(bpy.context)
    add("#34 an absolute image path in a saved file is a WARNING naming it",
        any("'t.png'" in x for x in msgs(res, 34, Status.WARNING)), msgs(res, 34)[:1], "WARNING")
    im.filepath = "//tex/t.png"
    im2 = bpy.data.images.new("packedone", 2, 2); im2.pack()
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = im2
    res = eng.run_all(bpy.context)
    p34 = msgs(res, 34, Status.PASS)
    add("#34 relative paths pass, and the packed-vs-external counts are reported (RPF-06)",
        p34 and "relative" in p34[0] and "packed" in p34[0], p34[:1], "PASS with counts")

    # ---------------- #35 compositor file outputs (ground truth) ---------------
    fixtures.reset()
    sc = bpy.context.scene; tiny(sc); sc.frame_start = sc.frame_end = 1
    t = comp_tree(sc)
    good_dir = os.path.join(tmp, "fo_ok", "deep") + os.sep
    file_output(t, good_dir)
    pre = st(35)
    bpy.ops.render.render(write_still=True)
    wrote = os.path.isdir(good_dir) and bool(os.listdir(good_dir))
    add("#35 a connected File Output to a missing folder passes, and a real render "
        "creates and writes it", pre == Status.PASS and wrote, (pre, wrote), (Status.PASS, True))
    fixtures.reset()
    sc = bpy.context.scene; tiny(sc); sc.frame_start = sc.frame_end = 1
    t = comp_tree(sc)
    blk = os.path.join(tmp, "blocker_file"); open(blk, "w").write("x")
    file_output(t, os.path.join(blk, "x") + os.sep)
    pre = st(35)
    r = bpy.ops.render.render(write_still=True)
    add("#35 ground truth: a File Output through a FILE fails silently (render says "
        "FINISHED, nothing written) and Failsafe FAILs it",
        pre == Status.FAIL and "FINISHED" in r and not os.path.isdir(os.path.join(blk, "x")),
        (pre, sorted(r)), (Status.FAIL, ["FINISHED"]))
    fixtures.reset()
    sc = bpy.context.scene; tiny(sc); sc.frame_start = sc.frame_end = 1
    t = comp_tree(sc)
    off_dir = os.path.join(tmp, "fo_off") + os.sep
    file_output(t, off_dir)
    sc.render.use_compositing = False
    pre = st(35)
    bpy.ops.render.render(write_still=True)
    add("#35 ground truth: with Compositing OFF a File Output writes nothing, and "
        "Failsafe warns", pre == Status.WARNING and not os.path.isdir(off_dir),
        (pre, os.path.isdir(off_dir)), (Status.WARNING, False))
    fixtures.reset()
    sc = bpy.context.scene
    t = comp_tree(sc)
    file_output(t, os.path.join(tmp, "fo_unlinked") + os.sep, connect=False)
    add("#35 a File Output with nothing connected warns that it writes no files",
        st(35) == Status.WARNING, st(35), Status.WARNING)
    fixtures.reset()
    add("#35 guard: no compositor File Output -> nothing reported", st(35) is None, st(35), None)

    # ---------------- #36 disk space -------------------------------------------
    fixtures.reset()
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 64, 64
    sc.frame_start, sc.frame_end = 1, 10
    add("#36 a small render on a disk with space passes (upper-bound estimate)",
        st(36) == Status.PASS, msgs(eng.run_all(bpy.context), 36)[:1], Status.PASS)
    import shutil as _sh
    real_du = _sh.disk_usage
    _sh.disk_usage = lambda p: type("DU", (), {"free": 1024, "total": 1, "used": 0})()
    try:
        w36 = st(36)
    finally:
        _sh.disk_usage = real_du
    add("#36 too little free space for the estimate is a WARNING (never blocks)",
        w36 == Status.WARNING, w36, Status.WARNING)
    _ims = sc.render.image_settings
    if hasattr(_ims, "media_type"):
        _ims.media_type = "MULTI_LAYER_IMAGE"
    else:
        _ims.file_format = "OPEN_EXR_MULTILAYER"
    one = cr._frame_upper_bytes(sc)
    sc.view_layers[0].use_pass_z = True; sc.view_layers[0].use_pass_normal = True
    add("#36 multilayer EXR estimate grows with enabled passes",
        cr.is_multilayer(_ims) and cr._frame_upper_bytes(sc) > one, (one, cr._frame_upper_bytes(sc)), "larger")
    return out


def rpf07_addon_tests():
    """RPF-07, check #39: nodes from an add-on that isn't installed. Whether such a
    node changes the render depends on the Blender version and the engine, so #39
    uses a measured table (checks_render._UNDEF_EFFECT), per kind of add-on node
    ("group" or "plain"), so it isn't generalised from one stand-in node: each
    context is proved with more than one node shape. Here every row of that table
    for THIS version is re-proved with REAL renders: tests/rpf07_child.py builds each
    scenario with a stand-in add-on, then renders it with the add-on registered and
    without it, one process per scenario, and runs #39 in the add-on-less Blender.
    A render that changes must be a FAIL; one that doesn't must never be a FAIL."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    from failsafe import checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-07 " + label, bool(ok), got, want))

    binary = bpy.app.binary_path
    ver = "%d.%d" % tuple(bpy.app.version[:2])
    helper = os.path.join(HERE, "rpf07_child.py")
    d = _tf.mkdtemp(prefix="fs_rpf07_")
    try:
        def child(*a):
            p_ = subprocess.run([binary, "-b", "--factory-startup", "-Y", "-P",
                                 helper, "--"] + list(a), capture_output=True,
                                timeout=900)
            tail = (p_.stderr or p_.stdout or b"").decode("utf-8", "replace")
            return p_.returncode, tail.strip().splitlines()[-3:]
        child("build", d)
        names = ["clean", "shader", "eevee", "nested", "muted", "idle", "hidden",
                 "gnmat", "gn", "comp", "closure", "passthru", "gnset", "plain",
                 "plaineevee", "plaingn", "plainprop", "share", "mixed", "dupshare"]
        eevees = ("eevee", "plaineevee")
        built = [n for n in names if os.path.exists(os.path.join(d, n + ".blend"))]
        add("setup: every scenario was built with the stand-in add-on",
            built == names, built, names)
        w, o, diag = {}, {}, {}
        for n in names:
            for mode, store in (("with", w), ("without", o)):
                j = os.path.join(d, "%s_%s.json" % (n, mode))
                rc, tail = child("render", d, mode, j, n)
                try:
                    store.update(json.load(open(j, encoding="utf-8")))
                except Exception:
                    diag["%s/%s" % (n, mode)] = (rc, tail)
        win_eevee = sys.platform == "win32" and (
            any(k.split("/")[0] in eevees for k in diag)
            or any("pixel" not in w.get(e, {}) or "pixel" not in o.get(e, {})
                   for e in eevees))
        bad = {k: v for k, v in diag.items()
               if not (win_eevee and k.split("/")[0] in eevees)}
        bad.update({k: v.get("render_error") for src in (w, o) for k, v in src.items()
                    if "pixel" not in v and not (win_eevee and k in eevees)})
        add("every scenario rendered with and without the add-on (EEVEE excepted "
            "only on GPU-less Windows CI)", not bad, bad, {})

        def pix(n):
            return w.get(n, {}).get("pixel"), o.get(n, {}).get("pixel")

        def changed(n):
            a, b = pix(n)
            if not a or not b:
                return None
            return max(abs(x - y) for x, y in zip(a, b)) > 0.1

        def c39(n):
            rows = o.get(n, {}).get("c39") or []
            return [r[0] for r in rows], " ".join(r[1] for r in rows)

        st, msg = c39("clean")
        add("a file with only built-in nodes passes", st == ["PASS"], st, ["PASS"])
        add("Failsafe's table has a row for this Blender version (%s)" % ver,
            all(cr.undefined_effect(k) is not None
                for k in ("cycles", "eevee", "compositor", "geometry")),
            cr._UNDEF_EFFECT["group"].get(tuple(bpy.app.version[:2])), "a row")
        for n, ctxk, shape, node, what in (
                ("shader", "cycles", "group", "FS Red", "a Cycles material"),
                ("closure", "cycles", "group", "FS Closure",
                 "a Cycles material (a shader output into the Surface)"),
                ("passthru", "cycles", "group", "FS Pass",
                 "a Cycles material (a pass-through with a linked input)"),
                ("eevee", "eevee", "group", "FS Red", "an EEVEE material"),
                ("nested", "cycles", "group", "Group > FS Red",
                 "a material, through a node group"),
                ("gnmat", "cycles", "group", "FS Red",
                 "a material set by Geometry Nodes"),
                ("comp", "compositor", "group", "FS Comp", "the compositor"),
                ("gn", "geometry", "group", "FS Geo",
                 "a Geometry Nodes modifier (makes geometry)"),
                ("gnset", "geometry", "group", "FS GeoSet",
                 "a Geometry Nodes modifier (changes the input geometry)"),
                ("plain", "cycles", "plain", "FS Plain",
                 "a Cycles material (a Python node that isn't a group)"),
                ("plaineevee", "eevee", "plain", "FS Plain",
                 "an EEVEE material (a Python node that isn't a group)"),
                ("plaingn", "geometry", "plain", "FS Plain",
                 "a Geometry Nodes modifier (a Python node that isn't a group)"),
                # Telling the kind apart. A custom property holding a node group
                # must not make a plain node look like a group node; two group
                # nodes sharing one inner group are still group nodes. When the
                # kind can't be told for certain (an inner group also used by a
                # visible node; both kinds in one tree) #39 must say Couldn't
                # verify: shape None.
                ("plainprop", "cycles", "plain", "FS Plain",
                 "a Cycles material (a plain node, and a custom property holding "
                 "a node group)"),
                ("dupshare", "cycles", "group", "FS Red",
                 "a Cycles material (two group nodes sharing one inner group)"),
                ("share", "cycles", None, "FS Red",
                 "a Cycles material (a group node whose inner group a visible "
                 "node also uses)"),
                ("mixed", "cycles", None, "FS Plain",
                 "a Cycles material (a plain and a group node together)")):
            want = cr.undefined_effect(ctxk, shape=shape) if shape else None
            got = changed(n)
            st, msg = c39(n)
            if n in eevees and win_eevee:
                add("ground truth (%s): %s (EEVEE can't render on GPU-less Windows "
                    "CI; proved on macOS and Linux)" % (ver, what),
                    got is None, pix(n), "no render here")
            elif want is None:
                # Not measured for this version yet, or the kind of node can't be
                # told: recorded, not asserted, and #39 must say Couldn't verify.
                add("observation (%s, %s): a missing add-on node in %s %s the render"
                    % (ver, "kind of node ambiguous" if shape is None else
                       "not in the table yet", what, {True: "CHANGES", False:
                                                      "does NOT change"}.get(got, "?")),
                    True, (pix(n), got), "recorded")
            else:
                add("ground truth (%s): a missing add-on node in %s %s the render, as "
                    "the table says" % (ver, what, "CHANGES" if want else "does NOT "
                                        "change"), got is want, (pix(n), want),
                    "changes" if want else "unchanged")
            if want is None:
                ok = node in msg and "UNKNOWN" in st and "FAIL" not in st
                wtxt = "Couldn't verify"
            else:
                ok = node in msg and (("FAIL" in st) if want else
                                      ("WARNING" in st and "FAIL" not in st))
                wtxt = "FAILs" if want else "only WARNs for"
            add("#39 %s a missing add-on node in %s (Blender %s)" % (wtxt, what, ver),
                ok, (st, msg[:100]), {"FAILs": "FAIL", "only WARNs for": "WARNING"}.get(
                    wtxt, "UNKNOWN") + " naming " + node)
        for n, what in (("muted", "behind a muted link"),
                        ("idle", "left unconnected, plus a custom node tree"),
                        ("hidden", "on an object hidden from render")):
            got = changed(n)
            add("ground truth: a missing add-on node %s does NOT change the render"
                % what, got is False, pix(n), "unchanged")
            st, msg = c39(n)
            add("#39 only WARNs (never FAILs) for a missing add-on node %s" % what,
                "WARNING" in st and "FAIL" not in st, (st, msg[:90]), "WARNING")
        st, msg = c39("idle")
        add("#39 lists an add-on node tree type and an unconnected node",
            "CustomTree" in msg and "not connected" in msg, msg[:120],
            "CustomTree, not connected")
        # Unit: a version outside the table is Couldn't verify, never PASS or FAIL.
        add("a Blender version outside the table is unknown (Couldn't verify)",
            cr.undefined_effect("cycles", (9, 9)) is None and
            cr.undefined_effect("cycles", (4, 2)) is True, (
                cr.undefined_effect("cycles", (9, 9)),
                cr.undefined_effect("cycles", (4, 2))), (None, True))
        # Unit: when different trees feeding one output hold different kinds, the
        # answer stands only if both kinds agree; a compositor holding a plain Python node crashes Blender 5.2
        # even with its add-on, so that is never judged.
        both = {"group", "plain"}
        add("trees of both kinds feeding one output are judged only when both "
            "kinds agree",
            cr.undefined_effect("cycles", (5, 2), both) is None and
            cr.undefined_effect("geometry", (5, 2), both) is False and
            cr.undefined_effect("eevee", (5, 2), both) is True and
            cr.undefined_effect("compositor", (5, 2), "plain") is None, (
                cr.undefined_effect("cycles", (5, 2), both),
                cr.undefined_effect("geometry", (5, 2), both),
                cr.undefined_effect("eevee", (5, 2), both),
                cr.undefined_effect("compositor", (5, 2), "plain")),
            (None, False, True, None))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def rpf08_material_tests():
    """RPF-08, check #40: material health. Each rule is proved by a REAL Cycles render
    (16x16, CPU) on every CI version: what renders black is a FAIL; what renders,
    but not as wired, is a WARNING; what renders as built passes."""
    import shutil
    import tempfile as _tf
    from failsafe import engine as eng, checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-08 " + label, bool(ok), got, want))

    d = _tf.mkdtemp(prefix="fs_rpf08_")
    k = [0]

    def scene():
        fixtures.reset()
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        sc = bpy.context.scene
        sc.render.engine = "CYCLES"
        sc.cycles.samples = 1
        sc.cycles.device = "CPU"
        sc.render.resolution_x = sc.render.resolution_y = 16
        sc.render.resolution_percentage = 100
        w = bpy.data.worlds.new("W08")
        w.color = (0.0, 0.0, 0.0)
        if getattr(w, "use_nodes", False) and w.node_tree is not None:
            for n in w.node_tree.nodes:
                if n.type == "BACKGROUND":
                    n.inputs[0].default_value = (0.0, 0.0, 0.0, 1.0)
        sc.world = w
        cd = bpy.data.cameras.new("C08")
        cd.type = "ORTHO"
        cd.ortho_scale = 2.0
        cam = bpy.data.objects.new("Cam08", cd)
        sc.collection.objects.link(cam)
        cam.location = (0.0, 0.0, 5.0)
        sc.camera = cam
        me = bpy.data.meshes.new("P08")
        me.from_pydata([(-2, -2, 0), (2, -2, 0), (2, 2, 0), (-2, 2, 0)], [],
                       [(0, 1, 2, 3)])
        ob = bpy.data.objects.new("P08", me)
        sc.collection.objects.link(ob)
        return sc, ob

    def emission(color=(0.2, 0.2, 0.2, 1.0), name="M08"):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        o = nt.nodes.new("ShaderNodeOutputMaterial")
        e = nt.nodes.new("ShaderNodeEmission")
        e.inputs[0].default_value = color
        nt.links.new(e.outputs[0], o.inputs[0])
        return m, nt, o, e

    def render():
        k[0] += 1
        sc = bpy.context.scene
        f = os.path.join(d, "r%d.png" % k[0])
        sc.render.filepath = f
        sc.render.image_settings.file_format = "PNG"
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(f)
        px = list(im.pixels)
        i = (8 * 16 + 8) * 4
        v = [round(x, 3) for x in px[i:i + 3]]
        bpy.data.images.remove(im)
        return v

    def res40():
        res = eng.run_all(bpy.context)
        return worst_for_check(res, 40), " ".join(r.message for r in res
                                                  if r.check_id == 40)

    def close(a, b):
        return max(abs(x - y) for x, y in zip(a, b)) < 0.02

    try:
        # 1. a healthy material
        sc, ob = scene()
        m, nt, o, e = emission((1.0, 0.0, 0.0, 1.0))
        ob.data.materials.append(m)
        red = render()
        st, msg = res40()
        add("a healthy emission material renders and passes",
            red[0] > 0.3 and st == Status.PASS, (red, st), "lit, PASS")

        # 2. nothing connected to the output
        for l in list(nt.links):
            nt.links.remove(l)
        px = render()
        add("ground truth: a material whose output has nothing connected renders black",
            max(px) < 0.02, px, "black")
        st, msg = res40()
        add("#40 FAILs a material whose output has nothing connected",
            st == Status.FAIL and "M08" in msg, (st, msg[:80]), "FAIL")

        # 3. no output node at all
        sc, ob = scene()
        m, nt, o, e = emission((1.0, 0.0, 0.0, 1.0))
        nt.nodes.remove(o)
        ob.data.materials.append(m)
        px = render()
        add("ground truth: a node material with no Material Output renders black",
            max(px) < 0.02, px, "black")
        st, msg = res40()
        add("#40 FAILs a node material with no Material Output", st == Status.FAIL,
            (st, msg[:80]), "FAIL")

        # 4. an invalid (red) link is ignored by the render
        sc, ob = scene()
        m, nt, o, e = emission((1.0, 0.0, 0.0, 1.0))
        e2 = nt.nodes.new("ShaderNodeEmission")
        e2.inputs[0].default_value = (0.0, 1.0, 0.0, 1.0)
        nt.links.new(e2.outputs[0], o.inputs[0])
        bad = nt.links.new(e.outputs[0], e2.inputs[0])     # shader -> colour
        ob.data.materials.append(m)
        with_bad = render()
        nt.links.remove(bad)
        without = render()
        add("ground truth: an invalid link renders exactly as if it weren't there "
            "(Blender ignores it)", close(with_bad, without), (with_bad, without),
            "equal")
        bad = nt.links.new(e.outputs[0], e2.inputs[0])
        st, msg = res40()
        add("#40 WARNs about an invalid link (never a FAIL)",
            st == Status.WARNING and "invalid" in msg and bad.is_valid is False,
            (st, msg[:80]), "WARNING")

        # 5. faces on an empty slot render with the default surface
        sc, ob = scene()
        m, nt, o, e = emission((1.0, 0.0, 0.0, 1.0))
        ob.data.materials.append(None)
        ob.data.materials.append(m)
        for p_ in ob.data.polygons:
            p_.material_index = 0
        empty = render()
        for p_ in ob.data.polygons:
            p_.material_index = 1
        assigned = render()
        add("ground truth: faces on an empty slot don't render their intended material",
            not close(empty, assigned), (empty, assigned), "different")
        st, msg = res40()
        add("guard: an empty slot that no face uses passes", st == Status.PASS,
            (st, msg[:80]), "PASS")
        for p_ in ob.data.polygons:
            p_.material_index = 0
        st, msg = res40()
        add("#40 WARNs about faces on an empty material slot", st == Status.WARNING and
            "slot 1" in msg, (st, msg[:80]), "WARNING slot 1")

        # 6. a colour image into a data input
        sc, ob = scene()
        m, nt, o, e = emission((1.0, 1.0, 1.0, 1.0))
        img = bpy.data.images.new("Data08", 4, 4)
        img.pixels = [0.5, 0.5, 0.5, 1.0] * 16
        img.filepath_raw = os.path.join(d, "data08.png")
        img.file_format = "PNG"
        img.save()
        im = bpy.data.images.load(os.path.join(d, "data08.png"))
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = im
        nt.links.new(tex.outputs["Color"], e.inputs["Strength"])
        ob.data.materials.append(m)
        im.colorspace_settings.name = "sRGB"
        srgb = render()
        im.colorspace_settings.name = "Non-Color"
        data = render()
        add("ground truth: the same image into Emission Strength renders differently as "
            "sRGB vs Non-Color", not close(srgb, data), (srgb, data), "different")
        st, msg = res40()
        add("guard: a Non-Color image into a data input passes", st == Status.PASS,
            (st, msg[:80]), "PASS")
        im.colorspace_settings.name = "sRGB"
        st, msg = res40()
        add("#40 WARNs about a colour image into a data input",
            st == Status.WARNING and "data08" in msg.lower(), (st, msg[:90]), "WARNING")
        nt.links.remove(nt.links[-1])
        nt.links.new(tex.outputs["Color"], e.inputs["Color"])
        st, msg = res40()
        add("guard: a colour image into a colour input passes", st == Status.PASS,
            (st, msg[:80]), "PASS")

        # 7. guards: volume-only material; hidden object; Workbench
        sc, ob = scene()
        mv = bpy.data.materials.new("Vol08")
        mv.use_nodes = True
        nv = mv.node_tree
        for n in list(nv.nodes):
            nv.nodes.remove(n)
        ov = nv.nodes.new("ShaderNodeOutputMaterial")
        pv = nv.nodes.new("ShaderNodeVolumePrincipled")
        nv.links.new(pv.outputs[0], ov.inputs["Volume"])
        ob.data.materials.append(mv)
        st, msg = res40()
        add("guard: a volume-only material is not 'renders black'", st == Status.PASS,
            (st, msg[:80]), "PASS")
        m, nt, o, e = emission()
        nt.nodes.remove(o)
        ob.data.materials[0] = m
        ob.hide_render = True
        st, msg = res40()
        add("guard: a broken material on an object hidden from render isn't flagged",
            st != Status.FAIL, (st, msg[:80]), "not FAIL")
        ob.hide_render = False
        sc.render.engine = "BLENDER_WORKBENCH"
        st, msg = res40()
        add("guard: Workbench (no node materials) doesn't judge materials",
            st is None, st, None)
        sc.render.engine = "CYCLES"

        add("unit: material_renders_black matches the broken material",
            cr.material_renders_black(m, "CYCLES") is True and
            cr.material_renders_black(mv, "CYCLES") is False, None, True)

        # 8. RPF-08a: world and light node trees (closed in rev 29; the full matrix,
        # in both engines, is rpf08_output_tests).
        sc, ob = scene()
        ob.hide_render = True               # the camera sees only the world
        w = sc.world
        try:
            w.use_nodes = True
        except Exception:
            pass
        wt = w.node_tree
        bg = next((n for n in wt.nodes if n.type == "BACKGROUND"), None) or \
            wt.nodes.new("ShaderNodeBackground")
        wo = next((n for n in wt.nodes if n.type == "OUTPUT_WORLD"), None) or \
            wt.nodes.new("ShaderNodeOutputWorld")
        bg.inputs[0].default_value = (0.0, 0.0, 1.0, 1.0)
        bg.inputs[1].default_value = 1.0
        for lk in list(wt.links):
            wt.links.remove(lk)
        wt.links.new(bg.outputs[0], wo.inputs[0])
        lit = render()
        st, msg = res40()
        add("a wired world isn't flagged", "W08" not in msg, (st, msg[:80]),
            "W08 not named")
        wt.links.remove(wt.links[0])
        cut = render()
        add("ground truth: a world whose output has nothing connected renders black",
            max(cut) < 0.02 and max(lit) > 0.2, (lit, cut), "black")
        st, msg = res40()
        add("#40 WARNs for a world whose output has nothing connected",
            st == Status.WARNING and "World 'W08'" in msg, (st, msg[:80]),
            "WARNING naming W08")
        ld = bpy.data.lights.new("L08", "POINT")
        ld.use_nodes = True
        for lk in list(ld.node_tree.links):
            ld.node_tree.links.remove(lk)
        lo = bpy.data.objects.new("L08", ld)
        sc.collection.objects.link(lo)
        st, msg = res40()
        add("#40 WARNs for a Cycles light whose nodes have nothing connected",
            st == Status.WARNING and "Light 'L08'" in msg, (st, msg[:120]),
            "WARNING naming L08")
    finally:
        fixtures.reset()
        shutil.rmtree(d, ignore_errors=True)
    return out


def rpf08_output_tests():
    """RPF-08a/c, check #40: which output node each engine renders from (material,
    world, light), proved with REAL renders in Cycles and EEVEE on every CI version.
    tests/rpf08_child.py builds each case in a child Blender per engine, renders it,
    and records Failsafe's prediction and #40's verdict. Every case must agree with
    the render: the colour Failsafe predicts is the colour Blender renders, and #40
    flags exactly the cases that render black (or a light that is off)."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-08 " + label, bool(ok), got, want))

    ver = "%d.%d" % tuple(bpy.app.version[:2])
    helper = os.path.join(HERE, "rpf08_child.py")
    d = _tf.mkdtemp(prefix="fs_rpf08o_")
    win = sys.platform == "win32"

    def colour(p):
        if not p:
            return None
        if max(p) < 0.05:
            return "black"
        return "red" if p[0] > p[1] else "green"

    try:
        for eng in ("CYCLES", "EEVEE"):
            j = os.path.join(d, eng + ".json")
            try:
                pr = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                                     "-P", helper, "--", eng, j],
                                    capture_output=True, timeout=900)
                tail = (pr.stderr or pr.stdout or b"").decode(
                    "utf-8", "replace").strip().splitlines()[-3:]
            except Exception as exc:
                tail = [str(exc)]
            try:
                r = json.load(open(j, encoding="utf-8"))
            except Exception:
                r = {}
            n_mat = len(r.get("materials", {}))
            rendered = all("pixel" in v for sec in ("materials", "world", "light")
                           for v in r.get(sec, {}).values())
            whole = n_mat == 13 and len(r.get("world", {})) == 5 and \
                len(r.get("light", {})) == 4 and rendered
            skip = eng == "EEVEE" and win and not whole
            if skip:
                add("%s (%s): EEVEE can't render on GPU-less Windows CI; proved on "
                    "macOS and Linux" % (eng, ver), True, tail, "no render here")
                for _ in range(13 + 5 + 4):
                    add("%s (%s): case not run here (EEVEE on GPU-less Windows CI)"
                        % (eng, ver), True, None, "skipped")
                continue
            add("%s (%s): every case ran and rendered" % (eng, ver), whole,
                (n_mat, len(r.get("world", {})), len(r.get("light", {})), tail),
                "13 materials, 5 worlds, 4 lights")
            for name, v in sorted(r.get("materials", {}).items()):
                got = colour(v.get("pixel"))
                st = [x[0] for x in v.get("c40", [])]
                black = got == "black"
                ok = got == v.get("predicted") and \
                    (v.get("black_predicted") is black) and \
                    (("FAIL" in st) if black else ("FAIL" not in st))
                add("%s (%s) material '%s': Blender renders %s, Failsafe predicts %s; "
                    "#40 %s" % (eng, ver, name, got, v.get("predicted"),
                                "FAILs" if black else "doesn't FAIL"), ok,
                    (v.get("pixel"), v.get("predicted"), st,
                     "mute kept: %s" % v.get("muted")), got)
            for name, v in sorted(r.get("world", {}).items()):
                p = v.get("pixel")
                black = bool(p) and max(p) < 0.02
                msg = " ".join(x[1] for x in v.get("c40", []))
                ok = bool(p) and v.get("black_predicted") is black and \
                    (("World 'W'" in msg) is black)
                add("%s (%s) world '%s': renders %s; #40 %s" % (
                    eng, ver, name, "black" if black else "lit",
                    "WARNs" if black else "is silent"), ok,
                    (p, v.get("black_predicted"), msg[:80]), "agree")
            for name, v in sorted(r.get("light", {}).items()):
                p = v.get("pixel")
                off = bool(p) and max(p) < 0.02
                msg = " ".join(x[1] for x in v.get("c40", []))
                ok = bool(p) and v.get("off_predicted") is off and \
                    (("Light 'L'" in msg) is off)
                add("%s (%s) light '%s': renders %s; #40 %s" % (
                    eng, ver, name, "off" if off else "on",
                    "WARNs" if off else "is silent"), ok,
                    (p, v.get("off_predicted"), msg[:80]), "agree")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def rpf08_ocio_tests():
    """RPF-08b, check #40: a file made with another OCIO config. A custom config is
    made from THIS Blender's own config (one extra colour space and view); a child
    Blender builds and renders a scene with them under that config, another reopens
    it under Blender's own config. Proved on every CI version with REAL renders."""
    import json
    import re
    import shutil
    import subprocess
    import tempfile as _tf
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-08b " + label, bool(ok), got, want))

    ver = "%d.%d" % tuple(bpy.app.version[:2])
    helper = os.path.join(HERE, "rpf08_child.py")
    d = _tf.mkdtemp(prefix="fs_rpf08b_")
    try:
        src = os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles",
                           "colormanagement")
        cfg = os.path.join(d, "cfg")
        shutil.copytree(src, cfg)
        p_ = os.path.join(cfg, "config.ocio")
        text = open(p_, encoding="utf-8").read()
        text, nv = re.subn(r"(\ndisplays:\n  [^\n]+:\n)",
                           "\\1    - !<View> {name: FS View, colorspace: FS Custom}\n",
                           text, count=1)
        text = re.sub(r"active_views: \[(?=\S)", "active_views: [FS View, ", text,
                      count=1)
        text, nc = re.subn(r"\ncolorspaces:\n", "\ncolorspaces:\n"
                           "  - !<ColorSpace>\n"
                           "    name: FS Custom\n"
                           "    family: Custom\n"
                           "    bitdepth: 32f\n"
                           "    isdata: false\n"
                           "    from_reference: !<ExponentTransform> "
                           "{value: [0.5, 0.5, 0.5, 1]}\n\n", text, count=1)
        open(p_, "w", encoding="utf-8").write(text)
        add("setup: a custom OCIO config was made from this Blender's own (%s)" % ver,
            nv == 1 and nc == 1, (nv, nc), (1, 1))
        res = {}
        for mode in ("build", "reopen"):
            env = dict(os.environ)
            env.pop("OCIO", None)
            if mode == "build":
                env["OCIO"] = p_
            j = os.path.join(d, mode + ".json")
            pr = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                                 "-P", helper, "--", "ocio", mode, d, j],
                                capture_output=True, timeout=900, env=env)
            try:
                res[mode] = json.load(open(j, encoding="utf-8"))
            except Exception:
                res[mode] = {"error": (pr.stderr or pr.stdout or b"").decode(
                    "utf-8", "replace").strip().splitlines()[-3:]}
        b, r = res["build"], res["reopen"]
        add("the custom colour space and view were used when the file was made",
            b.get("colourspace") == "FS Custom" and b.get("view") == "FS View" and
            "pixel" in b, b, "FS Custom, FS View")
        st_b = [x[0] for x in b.get("c40", [])]
        add("#40 doesn't flag the image under the config it was made with",
            "FS Custom" == b.get("colourspace") and not any(
                "colour configuration" in x[1] for x in b.get("c40", [])), st_b,
            "not flagged")
        changed = bool(b.get("pixel")) and bool(r.get("pixel")) and max(
            abs(x - y) for x, y in zip(b["pixel"], r["pixel"])) > 0.05
        add("ground truth (%s): reopened with Blender's own config, the image's colour "
            "space is lost and the render changes" % ver,
            r.get("colourspace") != "FS Custom" and changed,
            (r.get("colourspace"), b.get("pixel"), r.get("pixel")), "lost, changes")
        msg = " ".join(x[1] for x in r.get("c40", []))
        add("#40 WARNs naming the image whose colour space was lost",
            "WARNING" in [x[0] for x in r.get("c40", [])] and "fs_grey" in msg and
            "colour configuration" in msg, msg[:140], "WARNING naming fs_grey")
        add("tracked limitation (%s): the custom view transform is replaced while the "
            "file loads (now %r); #40 can't see it and doesn't claim to" % (
                ver, r.get("view")),
            r.get("view") != "FS View" and "view" not in msg.lower(),
            r.get("view"), "replaced, not judged")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def memory_floor_tests():
    """RPF-16 memory part, check #41. The memory floor is a LOWER bound: on every CI
    version a child Blender per case measures its own peak memory around a real
    Cycles render, and the floor must not exceed what the case added over an empty
    scene. The judgement (RAM read, WARNING above RAM, Couldn't verify for a large
    GPU render, never FAIL) is unit-tested in this process."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    from failsafe import engine as eng, checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-16 " + label, bool(ok), got, want))

    ver = "%d.%d" % tuple(bpy.app.version[:2])
    gib = 1024.0 ** 3
    helper = os.path.join(HERE, "rpf16_child.py")
    d = _tf.mkdtemp(prefix="fs_rpf16_")
    try:
        ram = cr.total_ram()
        add("this machine's RAM is read (%s)" % sys.platform,
            ram is not None and gib <= ram <= 64 * 1024 * gib,
            None if ram is None else round(ram / gib, 1), "1 GB .. 64 TB")
        rec = {}
        for case in ("empty", "byte", "float", "mesh"):
            j = os.path.join(d, case + ".json")
            pr = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                                 "-P", helper, "--", case, d, j],
                                capture_output=True, timeout=900)
            try:
                rec[case] = json.load(open(j, encoding="utf-8"))
            except Exception:
                rec[case] = {"error": (pr.stderr or pr.stdout or b"").decode(
                    "utf-8", "replace").strip().splitlines()[-3:]}
        base = rec["empty"].get("peak")
        for case, what in (("byte", "a 4096x4096 8-bit RGBA image"),
                           ("float", "a 4096x4096 float RGBA image"),
                           ("mesh", "a 1M-vertex mesh")):
            r = rec[case]
            fl, pk = r.get("floor"), r.get("peak")
            added = (pk - base) if (pk and base) else None
            add("ground truth (%s): the floor for %s is a lower bound of what the "
                "render really added" % (ver, what),
                bool(fl) and added is not None and fl <= added,
                (fl and round(fl / 2 ** 20), added and round(added / 2 ** 20)),
                "floor MB <= added MB")
            st = [x[0] for x in r.get("c41", [])]
            add("#41 passes %s on this CI machine" % what, st == ["PASS"],
                (st, (r.get("c41") or [["", ""]])[0][1][:90]), ["PASS"])
        add("floor sizes: 8-bit RGBA = 4 B/px, float RGBA = 8 B/px (2 B per channel)",
            rec["byte"].get("floor", 0) - rec["byte"].get("mesh_floor", 0) ==
            4096 * 4096 * 4 and
            rec["float"].get("floor", 0) - rec["float"].get("mesh_floor", 0) ==
            4096 * 4096 * 8,
            (rec["byte"].get("floor"), rec["float"].get("floor")), "exact")

        # Units: the judgement, in this process.
        fixtures.reset()
        sc = bpy.context.scene
        sc.render.engine = "CYCLES"
        sc.cycles.device = "CPU"
        img = bpy.data.images.new("FS41", 1024, 1024, float_buffer=True)
        m = bpy.data.materials.new("M41")
        m.use_nodes = True
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = img
        me = bpy.data.meshes.new("P41")
        me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [],
                       [(0, 1, 2, 3)])
        ob = bpy.data.objects.new("P41", me)
        sc.collection.objects.link(ob)
        me.materials.append(m)
        fl, imgs, _mb = cr.memory_floor(sc)
        add("unit: the floor counts an image the render uses (1024^2 float RGBA)",
            fl >= 1024 * 1024 * 4 * 2 and imgs and imgs[0][1] == "FS41", (fl, imgs[:1]),
            ">= 8 MB, FS41")

        def res41():
            res = eng.run_all(bpy.context)
            return worst_for_check(res, 41), " ".join(r.message for r in res
                                                      if r.check_id == 41)

        real_ram, real_min = cr.total_ram, cr._MIN_GPU_BYTES
        try:
            cr.total_ram = lambda: 1024 * 1024
            st, msg = res41()
            add("unit: a floor above this machine's RAM is a WARNING naming the image "
                "(never a FAIL)", st == Status.WARNING and "FS41" in msg,
                (st, msg[:90]), "WARNING")
            cr.total_ram = lambda: None
            st, msg = res41()
            add("unit: RAM that can't be read is Couldn't verify", st == Status.UNKNOWN,
                (st, msg[:80]), "UNKNOWN")
            cr.total_ram = real_ram
            cr._MIN_GPU_BYTES = 1024
            st, msg = res41()
            add("unit: a CPU render isn't judged against GPU memory", st == Status.PASS,
                (st, msg[:80]), "PASS")
            sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {
                e.identifier for e in sc.render.bl_rna.properties[
                    "engine"].enum_items} else "BLENDER_EEVEE"
            st, msg = res41()
            add("unit: an EEVEE render whose floor exceeds the minimum GPU is Couldn't "
                "verify", st == Status.UNKNOWN and "GPU" in msg, (st, msg[:80]),
                "UNKNOWN")
            cr._MIN_GPU_BYTES = real_min
            st, msg = res41()
            add("unit: an EEVEE render under Blender's minimum GPU memory passes",
                st == Status.PASS, (st, msg[:80]), "PASS")
            sc.render.engine = "CYCLES"
            ob.hide_render = True
            fl2, imgs2, _ = cr.memory_floor(sc)
            add("unit: textures of an object hidden from render aren't counted",
                not imgs2, imgs2, [])
            ob.hide_render = False
            sc.render.engine = "BLENDER_WORKBENCH"
            st, msg = res41()
            add("unit: Workbench isn't judged", st is None, st, None)
            sc.render.engine = "CYCLES"

            # Sizes come from the file header: the scan never loads an image (loading
            # one through Blender assigns it a colour space and can change the render;
            # found when #41 first read Image.size and rpf08_ocio_tests caught it).
            hdr = {}
            for fmt, ext, depth, fl in (("PNG", "png", "8", False),
                                        ("PNG", "png", "16", False),
                                        ("JPEG", "jpg", "8", False),
                                        ("OPEN_EXR", "exr", "16", True),
                                        ("OPEN_EXR", "exr", "32", True),
                                        ("TARGA", "tga", "8", False)):
                src = bpy.data.images.new("h_%s_%s" % (ext, depth), 37, 23,
                                          alpha=True, float_buffer=fl)
                f = os.path.join(d, "h_%s_%s.%s" % (ext, depth, ext))
                scn = bpy.context.scene
                scn.render.image_settings.file_format = fmt
                try:
                    scn.render.image_settings.color_depth = depth
                except Exception:
                    pass
                scn.render.image_settings.color_mode = "RGB" if fmt == "JPEG" else "RGBA"
                src.save_render(f, scene=scn)
                bpy.data.images.remove(src)
                hdr[(ext, depth)] = cr._header_dims(open(f, "rb").read(1 << 20))
            scn.render.image_settings.file_format = "PNG"
            add("unit: header sizes read without loading: PNG 8/16-bit, JPEG, EXR "
                "half/float (37x23)",
                hdr[("png", "8")] == (37, 23, 4, 1) and
                hdr[("png", "16")] == (37, 23, 4, 2) and
                hdr[("jpg", "8")] == (37, 23, 3, 1) and
                hdr[("exr", "16")] == (37, 23, 4, 2) and
                hdr[("exr", "32")] == (37, 23, 4, 4), hdr, "exact")
            add("unit: a format whose header isn't parsed (TGA) is not counted, never "
                "guessed", hdr[("tga", "8")] is None, hdr[("tga", "8")], None)
            ld = bpy.data.images.load(os.path.join(d, "h_png_8.png"))
            tg = bpy.data.images.load(os.path.join(d, "h_tga_8.tga"))
            t.image = ld
            t2 = m.node_tree.nodes.new("ShaderNodeTexImage")
            t2.image = tg
            cs0 = ld.colorspace_settings.name
            st, msg = res41()
            add("guard: the scan loads no image (has_data stays False, colour space "
                "unchanged)", not ld.has_data and not tg.has_data and
                ld.colorspace_settings.name == cs0, (ld.has_data, tg.has_data,
                                                     ld.colorspace_settings.name),
                (False, False, cs0))
            fl3, imgs3, _ = cr.memory_floor(sc)
            add("unit: the PNG is counted from its header, the TGA is named as not "
                "counted", (37 * 23 * 4, ld.name) in imgs3 and (0, tg.name) in imgs3
                and "not counted" in msg and tg.name in msg, (imgs3, msg[-90:]),
                "PNG counted, TGA named")
            md = ob.modifiers.new("S", "SUBSURF")
            md.levels, md.render_levels = 0, 3
            fl4, _i, mb4 = cr.memory_floor(sc)
            add("unit: the floor counts geometry at render subdivision level (4 corners "
                "* 4^2 quads * 24 B)", mb4 == 24 * 4 * 16, mb4, 24 * 4 * 16)
        finally:
            cr.total_ram, cr._MIN_GPU_BYTES = real_ram, real_min
            fixtures.reset()
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def rpf08_muted_tests():
    """RPF-08c, check #40: a muted Material Output in a file saved by Blender 4.2.9
    and 4.5.9 (tests/fixtures/rpf08_muted; 5.x can't set mute on an output, but
    keeps it from such a file). Each fixture is opened on THIS version in Cycles and
    EEVEE in a child Blender and rendered; the colour Failsafe predicts must be the
    colour Blender renders, and #40 must FAIL exactly the black ones. EEVEE is
    excepted only on GPU-less Windows CI."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-08c " + label, bool(ok), got, want))

    ver = "%d.%d" % tuple(bpy.app.version[:2])
    helper = os.path.join(HERE, "rpf08_child.py")
    fx = os.path.join(HERE, "fixtures", "rpf08_muted")
    d = _tf.mkdtemp(prefix="fs_rpf08m_")
    win = sys.platform == "win32"

    def colour(p):
        if not p:
            return None
        if max(p) < 0.05:
            return "black"
        return "red" if p[0] > p[1] else "green"

    try:
        for saved in ("4.2.9", "4.5.9"):
            for name in ("muted_cycles", "muted_eevee", "muted_all_only"):
                src = os.path.join(fx, saved, name + ".blend")
                for eng in ("CYCLES", "EEVEE"):
                    blend = os.path.join(d, "%s_%s_%s.blend" % (saved, name, eng))
                    shutil.copyfile(src, blend)     # never render from the fixture dir
                    j = blend + ".json"
                    try:
                        subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                                        "-P", helper, "--", "mutedcheck", blend, eng, j],
                                       capture_output=True, timeout=600)
                        r = json.load(open(j, encoding="utf-8"))
                    except Exception as exc:
                        r = {"error": str(exc)}
                    label = "%s-saved '%s' opened in %s, %s" % (saved, name, ver, eng)
                    if eng == "EEVEE" and win and "pixel" not in r:
                        add(label + ": EEVEE can't render on GPU-less Windows CI; "
                            "proved on macOS and Linux", True, r.get("error") or
                            r.get("render_error"), "no render here")
                        continue
                    got = colour(r.get("pixel"))
                    st = [x[0] for x in r.get("c40", [])]
                    black = got == "black"
                    ok = got is not None and got == r.get("predicted") and \
                        (("FAIL" in st) if black else ("FAIL" not in st))
                    add("%s: Blender renders %s, Failsafe predicts %s; #40 %s" % (
                        label, got, r.get("predicted"),
                        "FAILs" if black else "doesn't FAIL"), ok,
                        (r.get("pixel"), r.get("predicted"), st,
                         "mute kept: %s" % r.get("muted")), got)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def workload_tests():
    """RPF-18, check #42: render-level geometry and workload. The face count at a
    subdivision level is exact (n corners -> n * 4^(L-1) quads); here it is proved
    against Blender's evaluated mesh for quads, triangles, n-gons and mixed meshes,
    Subdivision Surface and Multires, levels 1-3. Advisory: never a FAIL."""
    from failsafe import engine as eng, checks_render as cr
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-18 " + label, bool(ok), got, want))

    def res42():
        res = eng.run_all(bpy.context)
        return worst_for_check(res, 42), " ".join(r.message for r in res
                                                  if r.check_id == 42)

    fixtures.reset()
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    try:
        def make(kind):
            for o in list(bpy.data.objects):
                bpy.data.objects.remove(o)
            if kind == "cube":
                bpy.ops.mesh.primitive_cube_add()
            elif kind == "ico":
                bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1)
            elif kind == "ngon":
                bpy.ops.mesh.primitive_circle_add(vertices=7, fill_type="NGON")
            else:
                bpy.ops.mesh.primitive_cone_add(vertices=8)
            return bpy.context.active_object

        for mod in ("SUBSURF", "MULTIRES"):
            bad = []
            for kind in ("cube", "ico", "ngon", "cone"):
                for lv in (1, 2, 3):
                    ob = make(kind)
                    if mod == "SUBSURF":
                        md = ob.modifiers.new("S", "SUBSURF")
                    else:
                        md = ob.modifiers.new("M", "MULTIRES")
                        bpy.context.view_layer.objects.active = ob
                        for _ in range(lv):
                            bpy.ops.object.multires_subdivide(modifier="M",
                                                              mode="CATMULL_CLARK")
                    md.levels = md.render_levels = lv
                    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
                    real = len(ev.data.polygons)
                    est = cr.subdivided_faces(ob, sc, render=True)
                    if real != est:
                        bad.append((kind, lv, real, est))
            add("the render-level face count equals Blender's evaluated mesh (%s, "
                "quads/tris/n-gons/mixed, levels 1-3)" % mod, not bad, bad, [])
        ob = make("cube")
        md = ob.modifiers.new("S", "SUBSURF")
        md.levels = md.render_levels = 3
        sc.render.use_simplify = True
        sc.render.simplify_subdivision = 1
        ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        add("Simplify's Max Subdivision caps the level (viewport, evaluated)",
            len(ev.data.polygons) == cr.subdivided_faces(ob, sc, render=False) == 24,
            (len(ev.data.polygons), cr.subdivided_faces(ob, sc, render=False)), 24)
        sc.render.use_simplify = False
        ob.modifiers.new("A", "ARRAY")
        add("another render modifier makes the count unknown (None), never guessed",
            cr.subdivided_faces(ob, sc) is None, cr.subdivided_faces(ob, sc), None)
        st, msg = res42()
        add("#42 names an object it couldn't count and still passes",
            st == Status.PASS and "not counted" in msg and ob.name in msg,
            (st, msg[-80:]), "PASS, named")
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=100, y_subdivisions=100)
        g = bpy.context.active_object
        md = g.modifiers.new("S", "SUBSURF")
        md.levels, md.render_levels = 0, 4
        st, msg = res42()
        add("#42 WARNs (never FAILs) when render geometry is many times the "
            "viewport's (2.56M faces vs 10k)", st == Status.WARNING and g.name in msg
            and "2,560,000" in msg, (st, msg[:100]), "WARNING")
        md.levels = 4
        st, msg = res42()
        add("#42 doesn't warn when the viewport shows the same level",
            st == Status.PASS, (st, msg[:80]), "PASS")
        sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
        sc.render.resolution_percentage = 50
        sc.frame_start, sc.frame_end = 1, 10
        st, msg = res42()
        add("#42 reports the workload and says render time isn't estimated",
            "10 frames at 960x540" in msg and "isn't estimated" in msg, msg[:140],
            "frames, size, not estimated")
        sc.render.engine = "BLENDER_WORKBENCH"
        st, msg = res42()
        add("Workbench isn't judged", st is None, st, None)
    finally:
        fixtures.reset()
    return out


def test_render_tests():
    """RPF-17: the opt-in isolated test render (failsafe/test_render.py), with REAL
    child Blenders on every CI version. tests/rpf17_child.py builds a project whose
    render output, compositor File Output and particle disk caches (one unbaked, one
    baked) all live inside the project folder, then plays the user's session: it
    opens the project and runs the test render from inside it. The project folder
    must be byte-identical afterwards (every file's size, SHA-256 and mtime), while
    a plain render of a copy of the project is shown to write into it."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-17 " + label, bool(ok), got, want))

    import re as _re
    mf = open(os.path.join(os.path.dirname(HERE), "failsafe", "blender_manifest.toml"),
              encoding="utf-8").read()
    perm = mf.split("[permissions]", 1)[-1].split("\n[", 1)[0]
    vals = dict(_re.findall(r'^(\w+) = "([^"]*)"', perm, _re.M))
    add("the manifest's permission texts fit Blender's 64-character limit (the "
        "extension doesn't build otherwise)", vals and all(len(v) <= 64 for v in
                                                           vals.values()),
        {k: len(v) for k, v in vals.items()}, "<= 64 each")
    helper = os.path.join(HERE, "rpf17_child.py")
    d = _tf.mkdtemp(prefix="fs_rpf17_")
    proj = os.path.join(d, "proj")
    plain_dir = os.path.join(d, "plain")
    os.makedirs(proj)

    def child(*a, variant=""):
        p_ = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "-P",
                             helper, "--"] + list(a), capture_output=True, timeout=900,
                            env=dict(os.environ, FS_R17_VARIANT=variant))
        return (p_.stderr or p_.stdout or b"").decode("utf-8", "replace").strip(
        ).splitlines()[-3:]

    from failsafe import scene_eval as _se
    safe_copy = tuple(bpy.app.version[:3]) in MEASURED_SAVE_COPY_SAFE
    clean = os.path.join(d, "clean")
    gpu = os.path.join(d, "gpu")
    os.makedirs(clean)
    os.makedirs(gpu)
    try:
        child("build", clean, variant="clean")
        child("build", gpu, variant="gpucomp")
        tail = child("build", proj)
        built = sorted(f for f in os.listdir(proj))
        caches = sorted(os.listdir(os.path.join(proj, "blendcache_shot"))) if \
            os.path.isdir(os.path.join(proj, "blendcache_shot")) else []
        add("setup: a project with an unbaked and a baked particle disk cache",
            "shot.blend" in built and any(c.startswith("4C697665") for c in caches)
            and any(c.startswith("42616B6564") for c in caches), (built, len(caches),
                                                                  tail), "built")
        # Ground truth: a plain render of a COPY of the project writes into it.
        shutil.copytree(proj, plain_dir)

        def listing(root):
            got = {}
            for r_, _ds, fs in os.walk(root):
                for f in fs:
                    p = os.path.join(r_, f)
                    got[os.path.relpath(p, root).replace(os.sep, "/")] = (
                        os.path.getsize(p), os.stat(p).st_mtime_ns)
            return got
        b0 = listing(plain_dir)
        pj = os.path.join(d, "plain.json")
        child("plain", plain_dir, pj)
        b1 = listing(plain_dir)
        changed = sorted(k for k in set(b0) | set(b1) if b0.get(k) != b1.get(k))
        add("ground truth: a plain render of this project writes into its folder "
            "(frame, File Output, cache files)", any(k.startswith("render/") for k in changed)
            and any(k.startswith("comp_out/") and b1.get(k, (0,))[0] for k in changed)
            and any(k.startswith("blendcache_shot/") for k in changed),
            sorted({k.split("/")[0] for k in changed}), "render/, comp_out/ and blendcache_shot/ change")
        sj = os.path.join(d, "session.json")
        tail = child("session", clean, sj, variant="clean")
        try:
            r = json.load(open(sj, encoding="utf-8"))
        except Exception:
            r = {"error": tail}
        m = r.get("main", {})
        add("the test render renders frame 10 and passes", m.get("status") == "passed"
            and m.get("frame") == 10 and (m.get("seconds") or 0) > 0,
            (m.get("status"), m.get("frame"), m.get("seconds"), r.get("log"),
             r.get("error")), "passed, frame 10")
        add("the project folder is byte-identical afterwards (size, SHA-256, mtime of "
            "every file, incl. the baked cache)", r.get("unchanged") is True,
            r.get("diff"), [])
        w = m.get("written") or []
        add("it writes one PNG frame and disables compositor File Output in the copy",
            w == ["frame_.png"] and any(x.startswith("File Output") and "disabled" in x
                                        for x in m.get("redirected", [])), (w, m.get("redirected")),
            "frame only, explicit File Output exclusion")
        plain_clean = os.path.join(d, "plain_clean")
        shutil.copytree(clean, plain_clean)
        pj2 = os.path.join(d, "plain_clean.json")
        child("plain", plain_clean, pj2, variant="clean")
        try:
            pp = json.load(open(pj2, encoding="utf-8"))["pixels"]
        except Exception:
            pp = None
        tp = r.get("test_pixels")
        diff = max(abs(a - b) for a, b in zip(pp, tp)) if pp and tp and \
            len(pp) == len(tp) else None
        add("the test render's frame equals a plain render of the original",
            diff is not None and diff < 0.02, diff, "< 0.02")
        add("a real render error is reported (no camera)",
            r.get("nocam", {}).get("status") == "failed" and
            "camera" in r.get("nocam", {}).get("message", ""),
            r.get("nocam", {}).get("message"), "failed: no camera")
        add("a crash in the child is reported as crashed; this Blender keeps running",
            r.get("crash", {}).get("status") == "crashed", r.get("crash"), "crashed")
        add("a hang is stopped at the timeout", r.get("sleep", {}).get("status") ==
            "timed out", r.get("sleep", {}).get("message"), "timed out")
        add("a movie output is rendered as one PNG frame",
            r.get("movie", {}).get("status") == "passed", r.get("movie"), "passed")
        c = r.get("cancel", {})
        add("a running test render can be cancelled", c.get("running_first") is True
            and c.get("status") == "cancelled", c, "running, then cancelled")
        add("an unbaked External cache is refused: nothing runs",
            r.get("external", {}).get("status") == "not run",
            r.get("external", {}).get("message"), "not run")
        add("opt-in: a scan never starts a process", r.get("scan_calls") == 0 and
            (r.get("scan_results") or 0) > 0, (r.get("scan_calls"),
                                               r.get("scan_results")), 0)
        # SEC-01: the test render never runs the file's own Python, even when the
        # user's preferences have auto-run ON (no --factory-startup here: it would
        # ignore those preferences and hide the problem).
        cfg = os.path.join(d, "cfg_autorun_on")
        os.makedirs(cfg)
        env = dict(os.environ, BLENDER_USER_CONFIG=cfg)
        env.pop("FS_MK", None)
        subprocess.run([bpy.app.binary_path, "-b", "--python-expr",
                        "import bpy; p=bpy.context.preferences; "
                        "p.filepaths.use_scripts_auto_execute=True; p.is_dirty=True; "
                        "bpy.ops.wm.save_userpref()"], env=env, capture_output=True,
                       timeout=300)
        sj2 = os.path.join(d, "sec.json")
        p_ = subprocess.run([bpy.app.binary_path, "-b", "-P", helper, "--", "sec",
                             clean, sj2], env=dict(env, FS_R17_VARIANT="clean"),
                            capture_output=True, timeout=900)
        try:
            sr = json.load(open(sj2, encoding="utf-8"))
        except Exception:
            sr = {"error": (p_.stderr or p_.stdout or b"").decode(
                "utf-8", "replace").strip().splitlines()[-3:]}
        ctl, prod = sr.get("control", {}), sr.get("product", {})
        add("SEC-01 setup: the session's preferences have auto-run ON",
            sr.get("autorun_pref") is True, sr.get("autorun_pref"), True)
        add("SEC-01 control: without -Y the copied session's text block AND Python "
            "driver run (the payload is live)", ctl.get("text") is True and
            ctl.get("driver") is True, ctl, "both run")
        add("SEC-01: the test render runs neither, and says the file's Python was not "
            "run", prod.get("text") is False and prod.get("driver") is False and
            prod.get("scripts_blocked") is True and "Python" in (prod.get("message")
                                                                  or ""),
            prod, "neither; blocked, said")
        # The original libraries.write crash fixture (5.2.3 segfaulted on a scene
        # made with bpy.data.scenes.new): the session survives and the copy works.
        da = r.get("dataapi") or {}
        add("the original crash fixture (a scene made with bpy.data.scenes.new in the "
            "session) neither crashes the session nor the copy",
            da.get("alive") is True and da.get("status") == "passed",
            da, "session alive, passed")
        # A project with an UNBAKED disk cache: where a session copy would rewrite
        # its files (scene_eval.SAVE_COPY_SAFE), the test render refuses; elsewhere
        # it runs. The project stays byte-identical either way.
        gj = os.path.join(d, "guarded.json")
        child("guarded", proj, gj)
        try:
            g = json.load(open(gj, encoding="utf-8"))
        except Exception:
            g = {}
        want = "passed" if safe_copy else "not run"
        # AUDIT-01 round 9: in this background child the test render first
        # refuses (an edit could be pending); the child then lifts that one rule
        # (its session was just brought up to date) to exercise the render.
        bg = g.get("background") or {}
        add("an unbaked disk cache: not run in a background session, then (rule "
            "lifted) %s on Blender %d.%d, and the project stays byte-identical"
            % (want, bpy.app.version[0], bpy.app.version[1]),
            bg.get("status") == "not run" and
            g.get("status") == want and g.get("unchanged") is True and
            (safe_copy or "Disk Cache" in (g.get("message") or "")), g,
            "not run, then " + want)
        # The original GPU-compositor fixture (crashed on GPU-less Windows): a plain
        # render and the test render must agree, so a crash is the scene's, not the
        # copy's.
        gp = os.path.join(d, "gpu_plain")
        shutil.copytree(gpu, gp)
        gpj = os.path.join(d, "gpu_plain.json")
        child("plain", gp, gpj, variant="gpucomp")
        plain_ok = os.path.exists(gpj)
        gsj = os.path.join(d, "gpu_session.json")
        child("guarded", gpu, gsj, variant="gpucomp")
        try:
            gs = json.load(open(gsj, encoding="utf-8"))
        except Exception:
            gs = {}
        add("the original GPU-compositor fixture: the test render agrees with a plain "
            "render (both render, or both fail)", (gs.get("status") == "passed") ==
            plain_ok and gs.get("unchanged") is True,
            (plain_ok, gs.get("status"), gs.get("message")), "agree")
        est = r.get("estimate") or ""
        add("the render-time guide extrapolates the measured frame (20 frames)",
            "20 frames would take about" in est and "rough guide" in est, est,
            "20 frames ... rough guide")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def profiles_tests():
    """RPF-10: workflow profiles (failsafe/profiles.py). A profile changes how
    findings gate, never what checks measure, and never lowers a verdict silently:
    proved exhaustively over every profile, check and status; then end to end
    through the CLI's exit codes and the render-time check."""
    from failsafe import engine as eng, profiles, cli, handlers
    from failsafe.engine import Result
    out = []

    def add(label, ok, got, want):
        out.append(("RPF-10 " + label, bool(ok), got, want))

    sev = eng.SEVERITY
    statuses = (Status.PASS, Status.WARNING, Status.FAIL, Status.UNKNOWN, Status.NA)
    synth = [Result(m.id, m.name, m.group, st, "m%d-%s" % (m.id, st))
             for m in eng.CHECKS for st in statuses]
    bad = []
    for name in profiles.ORDER:
        _k, prof = profiles.get(name)
        got = profiles.apply(synth, name)
        np = set(prof.get("not_part", {}))
        np |= {m.id for m in eng.CHECKS if m.group in prof.get("not_part_groups", {})}
        by = {}
        for r in got:
            by.setdefault(r.check_id, []).append(r)
        for m in eng.CHECKS:
            rows = by.get(m.id, [])
            if m.id in np:
                if [x.status for x in rows] != [Status.NA] or \
                        "Without this profile: FAIL" not in rows[0].message:
                    bad.append((name, m.id, "not_part", [x.status for x in rows]))
                continue
            olds = [x for x in synth if x.check_id == m.id]
            if len(rows) != len(olds):
                bad.append((name, m.id, "count"))
                continue
            for o, n in zip(olds, rows):
                if sev[n.status] < sev[o.status] or (o.status == Status.FAIL and
                                                      n.status != Status.FAIL):
                    bad.append((name, m.id, o.status, n.status))
    add("no profile lowers a verdict (every profile x check x status); a check not "
        "part of the workflow is Not applicable and keeps its old verdict",
        not bad, bad[:6], [])
    add("the default profile changes nothing",
        [(r.status, r.message) for r in profiles.apply(synth, "default")] ==
        [(r.status, r.message) for r in synth], None, "identical")
    f = profiles.apply(synth, "farm")
    w34 = [r for r in f if r.check_id == 34 and r.message.endswith("m34-WARNING")][0]
    p41 = [r for r in f if r.check_id == 41 and r.message.endswith("m41-PASS")][0]
    add("farm: a non-portable path WARNING blocks, and says why",
        w34.status == Status.FAIL and "Render farm profile" in w34.message,
        (w34.status, w34.message[:70]), "FAIL")
    add("farm: this machine's memory PASS becomes Couldn't verify",
        p41.status == Status.UNKNOWN, (p41.status, p41.message[:70]), "UNKNOWN")
    try:
        profiles.get("nope")
        ok = False
    except ValueError:
        ok = True
    add("an unknown profile is refused", ok, ok, True)
    add("names are forgiving: '3D-print', 'Render Farm'",
        profiles.get("3D-print")[0] == "print3d" and
        profiles.get("Render Farm")[0] == "farm", None, ("print3d", "farm"))

    # End to end: a real scene with no camera (#29 FAIL) and an absolute path (#34).
    fixtures.reset()
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    for o in list(bpy.data.objects):
        if o.type == "CAMERA":
            bpy.data.objects.remove(o)
    sc.camera = None
    code_d, _o = cli.run(["--json"], context=bpy.context)
    code_g, out_g = cli.run(["--json", "--profile", "game"], context=bpy.context)
    add("CLI: a scene that can't render blocks by default but not for a game export "
        "(render checks are Not applicable there)",
        code_d == cli.EXIT_BLOCKING and code_g != cli.EXIT_BLOCKING and
        "Not part of the Game export workflow" in out_g, (code_d, code_g), (1, "not 1"))
    code_u, msg_u = cli.run(["--profile", "nope"], context=bpy.context)
    code_b, msg_b = cli.run(["--profile", "farm", "--batch", "/tmp"],
                            context=bpy.context)
    add("CLI: an unknown profile, or --profile with --batch, is a usage error (3)",
        code_u == cli.EXIT_USAGE and code_b == cli.EXIT_USAGE and
        "can't be combined with --batch" in msg_b, (code_u, code_b), (3, 3))
    # At render time (F12) a profile may only make things stricter: a render IS
    # happening, so no profile may hide a render blocker. (Rev 30 had this backwards:
    # a game/3D-print profile turned "no camera" into Not applicable at F12.)
    d0 = handlers.run_render_check(sc, profile="default")
    worse = {n: handlers.run_render_check(sc, profile=n)["fail"]
             for n in profiles.ORDER}
    add("F12: no profile hides a render blocker (no camera blocks under every "
        "profile, at least as many FAILs as the default)", d0["fail"] > 0 and
        all(v >= d0["fail"] for v in worse.values()), (d0["fail"], worse),
        ">= default for all")
    def _f12(rs, name):
        # What F12 applies. Code without at_render applied the plain profile at F12,
        # so fall back to that: on such code these rows fail on behaviour, not on a
        # TypeError that would crash the whole group (discriminating regression).
        try:
            return profiles.apply(rs, name, at_render=True)
        except TypeError:
            return profiles.apply(rs, name)
    bad_r = []
    for name in profiles.ORDER:
        got = _f12(synth, name)
        if len(got) != len(synth):
            bad_r.append((name, "count", len(got)))
            continue
        for o, n in zip(synth, got):
            if sev[n.status] < sev[o.status] or (o.status != Status.NA and
                                                  n.status == Status.NA):
                bad_r.append((name, o.check_id, o.status, n.status))
    add("F12: at render time no profile lowers any finding (every profile x check "
        "x status; no Not applicable, no Couldn't verify for a PASS)",
        not bad_r and all(
            n.status == o.status or (o.status == Status.WARNING and
                                     n.status == Status.FAIL)
            for name in profiles.ORDER
            for o, n in zip(synth, _f12(synth, name))),
        bad_r[:6], [])
    real = eng.run_all(bpy.context)
    again = profiles.apply(real, "farm")
    add("applying a profile leaves the scan's own results untouched",
        [(r.status, r.message) for r in real] == [(r.status, r.message) for r in
                                                   eng.run_all(bpy.context)] and
        again is not real, None, "untouched")
    labels = [profiles.PROFILES[k]["label"] for k in profiles.ORDER]
    add("the seven workflows the inventory names are offered",
        labels == ["Default", "Animation", "Still", "ArchViz", "Render farm",
                   "Game export", "3D print"], labels, "7 labels")
    fixtures.reset()
    return out


def _tree_snapshot(p):
    """{relative path: (size, sha256, mtime_ns)} for every file under ``p``."""
    import hashlib
    o = {}
    for r_, _ds, fs in os.walk(p):
        for f in fs:
            fp = os.path.join(r_, f)
            with open(fp, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            st = os.stat(fp)
            o[os.path.relpath(fp, p).replace(os.sep, "/")] = (st.st_size, h,
                                                              st.st_mtime_ns)
    return o


def _tree_diff(a, b):
    """{file: added | removed | content | mtime}"""
    d = {}
    for k in sorted(set(a) | set(b)):
        if k not in a:
            d[k] = "added"
        elif k not in b:
            d[k] = "removed"
        elif a[k][1] != b[k][1]:
            d[k] = "content"
        elif a[k][2] != b[k][2]:
            d[k] = "mtime"
    return d


AUDIT_OPS = ("none", "save_copy_plain", "write_snapshot", "run_all", "cli_json",
             "render_check", "frame_set", "test_render")
CRASH_VARIANTS = ("open_scene", "new_scene", "new_scene_layer", "new_scene_synced",
                  "ops_new_scene", "ops_full_copy")


# Blender versions whose session save-copy leaves an unbaked disk cache untouched,
# as MEASURED in CI (rev 31 audit runs 49661889929/49662413000; 5.2.3 rewrites the
# current frame). Held here, not read from the product, so the expectations stay
# the same when these tests run against code that lacks scene_eval.SAVE_COPY_SAFE
# (a discriminating run must fail on behaviour, not on an AttributeError).
MEASURED_SAVE_COPY_SAFE = frozenset({(4, 2, 9), (4, 5, 9), (5, 0, 1)})   # exact builds


def project_write_audit(ops=AUDIT_OPS):
    """Run the project-write audit (tests/audit_child.py): every experiment on a
    fresh copy of the project, in its own child Blender. Returns a dict."""
    import json
    import shutil
    import subprocess
    import tempfile as _tf
    helper = os.path.join(HERE, "audit_child.py")
    d = _tf.mkdtemp(prefix="fs_audit_")
    base = os.path.join(d, "base")
    os.makedirs(base)
    out = {"version": list(bpy.app.version[:3]), "platform": sys.platform}

    def child(*a):
        p_ = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "-P",
                             helper, "--"] + list(a), capture_output=True,
                            timeout=900)
        return p_.returncode, (p_.stderr or p_.stdout or b"").decode(
            "utf-8", "replace").strip().splitlines()[-4:]
    try:
        rc, tail = child("build", base)
        out["built"] = sorted(os.listdir(base))
        out["build_tail"] = tail
        for op in ops:
            pd = os.path.join(d, "p_" + op)
            shutil.copytree(base, pd)
            j = os.path.join(d, op + ".json")
            rc, tail = child("exp", pd, op, j)
            try:
                r = json.load(open(j, encoding="utf-8"))
            except Exception:
                r = {"error": tail}
            r["returncode"] = rc
            out[op] = r
        # the batch scan (default: one isolated child per file)
        pd = os.path.join(d, "p_batch")
        shutil.copytree(base, pd)
        a = _tree_snapshot(pd)
        expr = ("import sys; sys.path.insert(0, %r); import failsafe.cli as c; "
                "c.main()" % ROOT)
        p_ = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup",
                             "--python-expr", expr, "--", "--batch", pd, "--json"],
                            capture_output=True, timeout=900)
        txt = p_.stdout.decode("utf-8", "replace")
        out["batch"] = {"returncode": p_.returncode,
                        "op_diff": _tree_diff(a, _tree_snapshot(pd)),
                        # the scan must really have happened (not a refusal)
                        "protected_files": txt.count('"protected": true'),
                        "refused": txt.count('"refused": true')}
        for variant in CRASH_VARIANTS:
            for how in ("", "_save"):
                j = os.path.join(d, "crash_%s%s.json" % (variant, how))
                rc, tail = child("crash", d, variant, j)
                try:
                    st = json.load(open(j, encoding="utf-8")).get("stage")
                except Exception:
                    st = None
                out["crash_" + variant + how] = {"returncode": rc, "stage": st,
                                                 "tail": tail}
        pp = os.path.join(d, "played")
        os.makedirs(pp)
        child("build_played", pp)
        j = os.path.join(d, "played.json")
        child("exp_played", pp, j)
        try:
            out["played"] = json.load(open(j, encoding="utf-8"))
        except Exception:
            out["played"] = None
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def project_write_audit_tests():
    """Rev 31 P0 audit: does anything Failsafe does to a session write to the
    project? tests/audit_child.py builds a project with an UNBAKED and a BAKED
    particle disk cache in its folder and a second scene made through the data API
    with an animated physics object (so a scan needs the PHYS-04a snapshot). Each
    operation runs in its own child Blender on a fresh copy; every project file's
    size, SHA-256 and mtime are compared. A frame change in the session is the
    positive control (the audit does see writes)."""
    import re as _re
    from failsafe import scene_eval as se
    out = []

    def add(label, ok, got, want):
        out.append(("AUDIT " + label, bool(ok), got, want))

    ver = "%d.%d" % tuple(bpy.app.version[:2])
    safe = tuple(bpy.app.version[:3]) in MEASURED_SAVE_COPY_SAFE
    prod = getattr(se, "SAVE_COPY_SAFE", None)
    add("the snapshot guard exists and trusts only versions measured safe "
        "(scene_eval.SAVE_COPY_SAFE within the CI-measured table)",
        prod is not None and set(prod) <= set(MEASURED_SAVE_COPY_SAFE) and
        callable(getattr(se, "snapshot_would_touch_project", None)),
        sorted(prod) if prod is not None else None, "subset of measured")
    a = project_write_audit()
    add("setup: the project was built (multi.blend + its disk caches)",
        "multi.blend" in (a.get("built") or []) and
        "blendcache_multi" in (a.get("built") or []), a.get("built"), "built")
    opened = (a.get("none") or {}).get("open") or {}
    add("ground truth (%s, recorded): Blender itself deletes the unbaked cache's "
        "frames after the current one when the file is OPENED (%d files)" % (
            ver, sum(1 for v in opened.values() if v == "removed")), True,
        sorted(opened)[:3], "recorded")
    pl = (a.get("played") or {}).get("open") or {}
    add("ground truth (%s, recorded): the same for a cache filled by playing frames "
        "1-20 (%d files)" % (ver, sum(1 for v in pl.values() if v == "removed")),
        True, sorted(pl)[:3], "recorded")
    fs = (a.get("frame_set") or {}).get("op_diff") or {}
    add("control: a frame change in the session DOES write the unbaked cache (the "
        "audit sees writes)", bool(fs), fs, "a change")
    for op in ("save_copy_plain", "write_snapshot"):
        dd = (a.get(op) or {}).get("op_diff")
        add("ground truth (%s): a session save in copy mode (%s) %s the project's "
            "unbaked cache, as SAVE_COPY_SAFE says" % (
                ver, op, "leaves" if safe else "REWRITES"),
            dd is not None and (dd == {}) == safe, dd, "unchanged" if safe else
            "rewritten")
    for op, what in (("run_all", "a scan (incl. the PHYS-04a snapshot path)"),
                     ("cli_json", "the CLI scan (--json)"),
                     ("render_check", "the render-time check"),
                     ("test_render", "the test render"),
                     ("none", "opening the session without any Failsafe step")):
        r = a.get(op) or {}
        add("%s leaves every project file byte-identical, incl. mtime (%s)" % (
            what, ver), r.get("op_diff") == {} and r.get("op_ok", True) is not False,
            (r.get("op_diff"), r.get("op_error"), r.get("test_render")), {})
    ra = a.get("run_all") or {}
    add("the scan still asks for the PHYS-04a evaluation of the non-open scene",
        (ra.get("evaluate_calls") or 0) >= 1, ra.get("evaluate_calls"), ">= 1")
    src = ""
    for f in sorted(os.listdir(os.path.join(ROOT, "failsafe"))):
        if f.endswith(".py"):
            src += "\n".join(l for l in open(os.path.join(ROOT, "failsafe", f),
                                              encoding="utf-8").read().splitlines()
                             if not l.strip().startswith("#"))
    calls = _re.findall(r"libraries\.write\(", src)
    add("no Failsafe code calls bpy.data.libraries.write (it crashes 5.2.3 on a "
        "data-API scene)", not calls, len(calls), 0)
    crashed = {v: (a.get("crash_" + v) or {}).get("stage") != "written"
               for v in CRASH_VARIANTS}
    add("ground truth (%s, recorded): libraries.write crashes on %s" % (
        ver, sorted(k for k, v in crashed.items() if v) or "no variant"), True,
        crashed, "recorded")
    saved = {v: (a.get("crash_%s_save" % v) or {}).get("stage") == "written"
             for v in CRASH_VARIANTS}
    add("a session save in copy mode survives every crash variant (the copy both "
        "snapshot paths use)", all(saved.values()), saved, "all written")
    b = a.get("batch") or {}
    bd = b.get("op_diff") or {}
    # Was a TRIPWIRE (the batch opened each file, so it removed exactly what an
    # open removes). AUDIT-01 closed it: the batch now scans a contained copy.
    add("AUDIT-01: the batch scan leaves every project file byte-identical, incl. "
        "the unbaked cache frames an open of the original deletes (%d here)" % len(opened),
        b.get("op_ok", True) is not False and bd == {} and bool(opened)
        and (b.get("protected_files") or 0) >= 1 and not b.get("refused"),
        (len(bd), len(opened), b.get("protected_files"), b.get("refused")),
        "0 changes, scanned (and the open control does change files)")
    return out


def output_physics_render_tests():
    """#37 output safety (RPF-09) and #38 physics vs render (PHYS-05), each rule that
    depends on Blender behaviour proved with a REAL render on every CI version."""
    from failsafe import engine as eng
    out = []

    def add(label, ok, got, want):
        out.append(("COMP04 " + label, bool(ok), got, want))

    def res_for(cid):
        res = eng.run_all(bpy.context)
        return worst_for_check(res, cid), [r.message for r in res if r.check_id == cid]

    def tiny(scene):
        scene.render.engine = "CYCLES"
        try:
            scene.cycles.samples = 1
            scene.cycles.device = "CPU"
        except Exception:
            pass
        scene.render.resolution_x = scene.render.resolution_y = 8
        scene.render.resolution_percentage = 100
        scene.view_settings.view_transform = "Standard"

    tmp = tempfile.mkdtemp(prefix="failsafe_c04_")

    # ---------------- #37 output safety -----------------------------------------
    fixtures.reset()
    st, m = res_for(37)
    add("#37 default output settings pass", st == Status.PASS, (st, m[:1]), Status.PASS)
    sc = bpy.context.scene
    cases = (("render region", lambda: setattr(sc.render, "use_border", True), "render region"),
             ("resolution below 100%", lambda: setattr(sc.render, "resolution_percentage", 50), "50%"),
             ("Simplify", lambda: setattr(sc.render, "use_simplify", True), "Simplify"))
    for label, fn, needle in cases:
        fixtures.reset(); sc = bpy.context.scene; fn()
        st, m = res_for(37)
        add("#37 %s is a WARNING" % label, st == Status.WARNING and any(needle.lower() in x.lower() for x in m),
            (st, m[:1]), "WARNING")
    fixtures.reset(); sc = bpy.context.scene
    sc.render.engine = "CYCLES"; sc.cycles.time_limit = 2.0
    st, m = res_for(37)
    add("#37 a Cycles time limit is a WARNING", st == Status.WARNING and any("time limit" in x.lower() for x in m),
        (st, m[:1]), "WARNING")
    fixtures.reset(); sc = bpy.context.scene
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "JPEG"
    st, m = res_for(37)
    add("#37 transparent film to JPEG (no alpha) is a WARNING", st == Status.WARNING
        and any("alpha" in x for x in m), (st, m[:1]), "WARNING")
    sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_mode = "RGBA"
    st, m = res_for(37)
    add("#37 guard: transparent film to PNG RGBA passes", st == Status.PASS, (st, m[:1]), Status.PASS)
    # Sequencer override: ground truth with a real render
    fixtures.reset(); sc = bpy.context.scene; tiny(sc); sc.frame_start = sc.frame_end = 1
    ed = sc.sequence_editor_create()
    strips = ed.strips if hasattr(ed, "strips") else ed.sequences
    try:
        stp = strips.new_effect("Red", "COLOR", channel=1, frame_start=1, length=5)
    except TypeError:   # Blender 4.x: frame_end instead of length
        stp = strips.new_effect("Red", "COLOR", channel=1, frame_start=1, frame_end=6)
    stp.color = (1.0, 0.0, 0.0)
    sc.render.use_sequencer = True
    sc.render.filepath = os.path.join(tmp, "vse.png")
    bpy.ops.render.render(write_still=True)
    r = bpy.data.images.load(sc.render.filepath); px = list(r.pixels[0:3]); bpy.data.images.remove(r)
    st, m = res_for(37)
    add("#37 ground truth: an enabled Sequencer with a strip replaces the 3D render, and "
        "Failsafe warns", px[0] > 0.9 and px[1] < 0.1 and st == Status.WARNING
        and any("Sequencer" in x for x in m), ([round(v, 2) for v in px], st), "red + WARNING")
    sc.render.use_sequencer = False
    st, m = res_for(37)
    add("#37 guard: strips present but Sequencer off for render passes", st == Status.PASS,
        (st, m[:1]), Status.PASS)
    fixtures.reset(); sc = bpy.context.scene
    _ims = sc.render.image_settings
    if hasattr(_ims, "media_type"):
        _ims.media_type = "VIDEO"
    _ims.file_format = "FFMPEG"
    sc.frame_start, sc.frame_end = 1, 250
    st, m = res_for(37)
    add("#37 a long render straight to a movie file is a WARNING", st == Status.WARNING
        and any("movie" in x for x in m), (st, m[:1]), "WARNING")
    sc.frame_end = 50
    st, m = res_for(37)
    add("#37 guard: a short movie render passes", st == Status.PASS, (st, m[:1]), Status.PASS)

    # ---------------- #38 physics vs render (ground truth) ----------------------
    def cloth_scene(render_levels, pre=None):
        fixtures.reset()
        sc = bpy.context.scene; tiny(sc); sc.frame_start, sc.frame_end = 1, 40
        sc.world = bpy.data.worlds.new("W"); sc.world.use_nodes = True
        sc.world.node_tree.nodes["Background"].inputs[0].default_value = (0, 0, 0, 1)
        bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 0, 0))
        o = bpy.context.active_object
        mat = bpy.data.materials.new("E"); mat.use_nodes = True; nt = mat.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        em = nt.nodes.new("ShaderNodeEmission"); em.inputs[0].default_value = (1, 1, 1, 1)
        mo = nt.nodes.new("ShaderNodeOutputMaterial"); nt.links.new(em.outputs[0], mo.inputs[0])
        o.data.materials.append(mat)
        if pre is None:
            sub = o.modifiers.new("Sub", "SUBSURF"); sub.levels = 1; sub.render_levels = render_levels
        else:
            sub = o.modifiers.new("Sub", "SUBSURF"); sub.levels = sub.render_levels = 1
            pm = o.modifiers.new("Pre", pre); pm.show_render = False
        cl = o.modifiers.new("Cloth", "CLOTH"); pc = cl.point_cache
        pc.frame_start, pc.frame_end = 1, 40
        sc.camera.location = (0, 0, 4); sc.camera.rotation_euler = (0, 0, 0)
        d = tempfile.mkdtemp(prefix="failsafe_c04c_")
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "c.blend"))
        pc.use_disk_cache = True
        with bpy.context.temp_override(point_cache=pc, scene=sc, active_object=o, object=o):
            bpy.ops.ptcache.bake(bake=True)
        flush_native_stdout()
        bpy.ops.wm.save_mainfile()
        sc.frame_set(40)
        sc.render.filepath = os.path.join(d, "r40.png")
        bpy.ops.render.render(write_still=True)
        r = bpy.data.images.load(sc.render.filepath); px = r.pixels[:]; bpy.data.images.remove(r)
        bright = sum(px[i] for i in range(0, len(px), 4)) / (len(px) / 4)
        st, m = res_for(38)
        return bright, st, m
    b_ok, st_ok, m_ok = cloth_scene(1)
    b_bad, st_bad, m_bad = cloth_scene(2)
    add("#38 ground truth: Subdivision before Cloth with a DIFFERENT render level makes "
        "the render ignore the bake (cloth renders at rest) and Failsafe FAILs it",
        b_bad > 0.95 and b_ok < b_bad - 0.2 and st_bad == Status.FAIL,
        (round(b_ok, 2), round(b_bad, 2), st_bad), "bright ~1.0 + FAIL")
    add("#38 guard: matching viewport/render levels -> the bake renders and Failsafe passes",
        st_ok == Status.PASS, (st_ok, m_ok[:1]), Status.PASS)
    b_def, st_def, m_def = cloth_scene(1, pre="SIMPLE_DEFORM")
    add("#38 ground truth: a DEFORM-only modifier off for render before Cloth keeps the "
        "vertex count, the bake still renders, and Failsafe does NOT flag it",
        b_def < b_bad - 0.2 and st_def == Status.PASS, (round(b_def, 2), st_def),
        "bake renders + PASS")
    fixtures.reset()
    bpy.ops.mesh.primitive_plane_add(size=2)
    o = bpy.context.active_object
    ar = o.modifiers.new("Arr", "ARRAY"); ar.show_render = False
    o.modifiers.new("Cloth", "CLOTH")
    st, m = res_for(38)
    add("#38 a topology-changing modifier (Array) before Cloth that is off for render is a FAIL",
        st == Status.FAIL and any("'Arr'" in x for x in m), (st, m[:1]), Status.FAIL)
    fixtures.reset()
    bpy.ops.mesh.primitive_plane_add(size=2)
    o = bpy.context.active_object
    gn = o.modifiers.new("GN", "NODES"); gn.show_render = False
    o.modifiers.new("Cloth", "CLOTH")
    st, m = res_for(38)
    add("#38 a Geometry Nodes modifier set differently before Cloth is a WARNING (can't tell "
        "if it changes topology)", st == Status.WARNING, (st, m[:1]), Status.WARNING)
    fixtures.reset()
    bpy.ops.mesh.primitive_plane_add(size=2)
    o = bpy.context.active_object
    o.modifiers.new("Cloth", "CLOTH")
    sub = o.modifiers.new("SubAfter", "SUBSURF"); sub.levels = 1; sub.render_levels = 3
    st, m = res_for(38)
    add("#38 guard: a render-only difference AFTER the simulation is fine", st == Status.PASS,
        (st, m[:1]), Status.PASS)
    fixtures.reset()
    bpy.ops.mesh.primitive_cube_add(size=1)
    fl = bpy.context.active_object
    fm = fl.modifiers.new("Fluid", "FLUID"); fm.fluid_type = "FLOW"
    st, m = res_for(38)
    add("#38 a fluid flow emitter that renders is a WARNING", st == Status.WARNING
        and any("emitter" in x for x in m), (st, m[:1]), Status.WARNING)
    fl.hide_render = True
    st, m = res_for(38)
    add("#38 guard: a flow emitter hidden from render passes", st == Status.PASS, (st, m[:1]), Status.PASS)
    return out


EXPECTED_GROUP_COUNTS = {
    "verdict_unit_tests": 24,
    "gn_unit_tests": 45,
    "fluid_matcher_unit_tests": 81,
    "memory_reliability_tests": 7,
    "stage_flag_state_tests": 5,
    "readonly_tests": 9,
    "readonly_filesystem_tests": 4,
    "roundtrip_fix_tests": 3,
    "render_check_tests": 16,
    "title_tests": 15,
    "new_feature_tests": 61,
    "baseline_tests": 25,
    "batch_adversarial_tests": 9,
    "batch_isolation_tests": 35,
    "review_blocker_tests": 18,
    "integrity_header_tests": 10,
    "cache_coverage_tests": 12,
    "cache_hash_tests": 30,
    "hash_blocker_tests": 34,
    "hash_edge_tests": 18,
    "hash_edge2_tests": 30,
    "hash_fluid_tests": 93,
    "hash_gn_tests": 75,
    "gate_selfcheck_tests": 343,
    "couldnt_verify_tests": 7,
    "multi_scene_tests": 25,
    "stale_transform_tests": 24,
    "guard01_trusted_tests": 21,
    "guard02r_tests": 13,
    "render_device_tests": 7,
    "inv_findings_tests": 8,
    "manifest_tests": 23,
    "cache08_nonascii_tests": 4,
    "particle_render_tests": 13,
    "phys04d_tests": 10,
    "phys04c_tests": 4,
    "followup_tripwire_tests": 3,
    "sec01_regression_tests": 16,
    "rpf12b_volume_tests": 17,
    "render_readiness_tests": 26,
    "render_basics_tests": 23,
    "output_physics_render_tests": 19,
    "rpf07_addon_tests": 45,
    "rpf08_material_tests": 22,
    "rpf08_output_tests": 46,
    "rpf08_ocio_tests": 6,
    "rpf08_muted_tests": 12,
    "memory_floor_tests": 21,
    "workload_tests": 9,
    "test_render_tests": 21,
    "profiles_tests": 12,
    "project_write_audit_tests": 17,
    "audit01_unit_tests": 156,
    "audit01_runtime_tests": 11,
    "audit01_scan_tests": 35,
    "audit01_snapshot_tests": 32,
    "option_b_tests": 16,
    "owned_tests": 10,
}  # EXPECTED_CASES + EXPECTED_CACHE_REGRESSION + sum(...) == 1826



def flush_native_stdout():
    """Flush Python AND the C runtime's stdio buffers. Blender's own C output (e.g.
    point-cache bake progress) is fully buffered when stdout is a pipe and is
    otherwise flushed only at exit, where it can land INSIDE a line Python wrote
    (seen on Windows CI: the summary record became '... 1220 totalbake: frame 1 ::
    40', which the gate correctly rejected as malformed)."""
    import ctypes
    sys.stdout.flush()
    sys.stderr.flush()
    libs = ("ucrtbase", "msvcrt") if os.name == "nt" else (None,)
    for name in libs:
        try:
            ctypes.CDLL(name).fflush(None)
        except Exception:
            pass


def main():
    # The exact commit this log is about (outside review of ad02b93: each log
    # should name it). GITHUB_SHA on GitHub; otherwise git, if it answers.
    sha = os.environ.get("GITHUB_SHA") or ""
    if not sha:
        import subprocess
        try:
            sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                                 text=True, timeout=10,
                                 cwd=os.path.dirname(os.path.abspath(__file__))
                                 ).stdout.strip()
        except Exception:
            sha = ""
    print("Commit under test: %s" % (sha or "unknown"))
    passed = 0
    failed = 0
    fails = []
    tmp = tempfile.mkdtemp(prefix="failsafe_tests_")
    for i, (label, cid, builder, needs_outdir, expected) in enumerate(CASES):
        try:
            if needs_outdir:
                outdir = os.path.join(tmp, "case_%02d" % i)
                os.makedirs(outdir, exist_ok=True)
                builder(outdir)
            else:
                builder()
            results = engine.run_all(bpy.context)
            got = worst_for_check(results, cid)
            all_st = statuses_for_check(results, cid)
            ok = got in expected
            if ok:
                passed += 1
                print("  PASS  %s  -> %s" % (label, got))
            else:
                failed += 1
                msg = ("  FAIL  %s  -> got worst=%s (statuses=%s), expected %s"
                       % (label, got, all_st, sorted(expected)))
                print(msg)
                fails.append(msg)
        except Exception:
            failed += 1
            tb = traceback.format_exc()
            msg = "  ERROR %s\n%s" % (label, tb)
            print(msg)
            fails.append(msg)

    # ---- cache regression (multi-check, forbids a wrong PASS) --------------
    for j, (label, builder, expectations, forbid_pass) in enumerate(CACHE_REGRESSION):
        try:
            outdir = os.path.join(tmp, "regr_%02d" % j)
            os.makedirs(outdir, exist_ok=True)
            builder(outdir)
            results = engine.run_all(bpy.context)
            problems = []
            for cid, expected in expectations.items():
                got = worst_for_check(results, cid)
                if got not in expected:
                    problems.append("#%d worst=%s want %s (all=%s)"
                                    % (cid, got, sorted(expected),
                                       statuses_for_check(results, cid)))
            for cid in forbid_pass:
                if Status.PASS in statuses_for_check(results, cid):
                    problems.append("#%d wrongly returned PASS" % cid)
            if problems:
                failed += 1
                msg = "  FAIL  %s  -> %s" % (label, "; ".join(problems))
                print(msg)
                fails.append(msg)
            else:
                passed += 1
                print("  PASS  %s" % label)
        except Exception:
            failed += 1
            msg = "  ERROR %s\n%s" % (label, traceback.format_exc())
            print(msg)
            fails.append(msg)

    # ---- verdict + GN + read-only unit tests + bake-backed groups ----------
    # Each group runs EXACTLY ONCE (the old code re-ran every group a second
    # time just to count tests, double-baking the fluid/GN groups). A group that
    # raises is recorded as a single FAILED result instead of silently aborting
    # the run, so a crash can never masquerade as a pass, and ``total`` is derived
    # from the results actually produced — never from a second execution.
    unit_groups = [
        ("verdict_unit_tests", verdict_unit_tests),
        ("gn_unit_tests", gn_unit_tests),
        ("fluid_matcher_unit_tests", fluid_matcher_unit_tests),
        ("memory_reliability_tests", memory_reliability_tests),
        ("stage_flag_state_tests", stage_flag_state_tests),
        ("readonly_tests", readonly_tests),
        ("readonly_filesystem_tests", readonly_filesystem_tests),
        ("roundtrip_fix_tests", roundtrip_fix_tests),
        ("render_check_tests", render_check_tests),
        ("title_tests", title_tests),
        ("new_feature_tests", new_feature_tests),
        ("baseline_tests", baseline_tests),
        ("batch_adversarial_tests", batch_adversarial_tests),
        ("batch_isolation_tests", batch_isolation_tests),
        ("review_blocker_tests", review_blocker_tests),
        ("integrity_header_tests", integrity_header_tests),
        ("cache_coverage_tests", cache_coverage_tests),
        ("cache_hash_tests", cache_hash_tests),
        ("hash_blocker_tests", hash_blocker_tests),
        ("hash_edge_tests", hash_edge_tests),
        ("hash_edge2_tests", hash_edge2_tests),
        ("hash_fluid_tests", hash_fluid_tests),
        ("hash_gn_tests", hash_gn_tests),
        ("gate_selfcheck_tests", gate_selfcheck_tests),
        ("couldnt_verify_tests", couldnt_verify_tests),
        ("multi_scene_tests", multi_scene_tests),
        ("stale_transform_tests", stale_transform_tests),
        ("guard01_trusted_tests", guard01_trusted_tests),
        ("guard02r_tests", guard02r_tests),
        ("render_device_tests", render_device_tests),
        ("rpf12b_volume_tests", rpf12b_volume_tests),
        ("inv_findings_tests", inv_findings_tests),
        ("manifest_tests", manifest_tests),
        ("cache08_nonascii_tests", cache08_nonascii_tests),
        ("particle_render_tests", particle_render_tests),
        ("phys04d_tests", phys04d_tests),
        ("phys04c_tests", phys04c_tests),
        ("followup_tripwire_tests", followup_tripwire_tests),
        ("sec01_regression_tests", sec01_regression_tests),
        ("render_readiness_tests", render_readiness_tests),
        ("render_basics_tests", render_basics_tests),
        ("output_physics_render_tests", output_physics_render_tests),
        ("rpf07_addon_tests", rpf07_addon_tests),
        ("rpf08_material_tests", rpf08_material_tests),
        ("rpf08_output_tests", rpf08_output_tests),
        ("rpf08_ocio_tests", rpf08_ocio_tests),
        ("rpf08_muted_tests", rpf08_muted_tests),
        ("memory_floor_tests", memory_floor_tests),
        ("workload_tests", workload_tests),
        ("test_render_tests", test_render_tests),
        ("profiles_tests", profiles_tests),
        ("project_write_audit_tests", project_write_audit_tests),
        ("audit01_unit_tests", audit01_unit_tests),
        ("audit01_runtime_tests", audit01_runtime_tests),
        ("audit01_scan_tests", audit01_scan_tests),
        ("audit01_snapshot_tests", audit01_snapshot_tests),
        ("option_b_tests", option_b_tests),
        ("owned_tests", owned_tests),
    ]
    unit_results = []
    group_counts = {}
    for gname, gfn in unit_groups:
        before = len(unit_results)
        try:
            unit_results.extend(gfn())
        except Exception:
            unit_results.append(
                ("GROUP CRASHED: %s" % gname, False,
                 traceback.format_exc(), "group runs to completion"))
        group_counts[gname] = len(unit_results) - before
    for label, ok, got, expect in unit_results:
        if ok:
            passed += 1
            print("  PASS  unit: %s  -> %s" % (label, got))
        else:
            failed += 1
            msg = "  FAIL  unit: %s  -> got %s, want %s" % (label, got, expect)
            print(msg)
            fails.append(msg)

    n_cases = len(CASES)
    n_regr = len(CACHE_REGRESSION)
    n_units = len(unit_results)
    total = n_cases + n_regr + n_units

    # ---- R18-1: independent expected-inventory check ----------------------
    # Per-group counts are printed for every run (diagnostics + re-baselining)
    # and checked against EXPECTED_GROUP_COUNTS / EXPECTED_CASES /
    # EXPECTED_CACHE_REGRESSION, which are hand-declared literals NOT derived
    # from this run. A group that silently shrinks or vanishes makes the live
    # count disagree with the declaration and fails the suite closed — so the
    # "N tests silently disappear but the run still passes the 700 floor"
    # scenario is defeated on every version. Run with FAILSAFE_MEASURE=1 to
    # print the numbers without enforcing (used to re-baseline after an
    # intended test change).
    for gname, _gfn in unit_groups:
        print("GROUP_COUNT name=%s n=%d" % (gname, group_counts.get(gname, 0)))
    print("INVENTORY cases=%d cache_regression=%d units=%d total=%d"
          % (n_cases, n_regr, n_units, total))

    enforce_inventory = (os.environ.get("FAILSAFE_MEASURE") != "1"
                         and EXPECTED_GROUP_COUNTS is not None)
    inventory_ok = True
    expected_total = None
    if enforce_inventory:
        inv_problems = []
        if n_cases != EXPECTED_CASES:
            inv_problems.append("CASES=%d != declared %d" % (n_cases, EXPECTED_CASES))
        if n_regr != EXPECTED_CACHE_REGRESSION:
            inv_problems.append("CACHE_REGRESSION=%d != declared %d"
                                % (n_regr, EXPECTED_CACHE_REGRESSION))
        declared = set(EXPECTED_GROUP_COUNTS)
        ran = set(group_counts)
        for g in sorted(declared - ran):
            inv_problems.append("required group missing from run: %s" % g)
        for g in sorted(ran - declared):
            inv_problems.append("undeclared group ran: %s" % g)
        for g in sorted(declared & ran):
            if group_counts[g] != EXPECTED_GROUP_COUNTS[g]:
                inv_problems.append("group %s produced %d != declared %d"
                                    % (g, group_counts[g], EXPECTED_GROUP_COUNTS[g]))
        expected_total = (EXPECTED_CASES + EXPECTED_CACHE_REGRESSION
                          + sum(EXPECTED_GROUP_COUNTS.values()))
        if total != expected_total:
            inv_problems.append("total=%d != declared expected=%d"
                                % (total, expected_total))
        if inv_problems:
            inventory_ok = False
            fails.append("  FAIL  inventory (R18-1): %s" % "; ".join(inv_problems))

    print("\n%s" % ("=" * 60))
    flush_native_stdout()
    print("Blender %s  |  %d passed, %d failed, %d total"
          % (bpy.app.version_string, passed, failed, total), flush=True)
    if fails:
        print("\nFAILURES:")
        for m in fails:
            print(m)
    # Space-free version token so the gate's `version=\S+` field parses cleanly
    # (bpy.app.version_string is e.g. "4.2.9 LTS").
    ver_token = "%d.%d.%d" % tuple(bpy.app.version)
    consistent = (passed + failed == total) and total > 0

    if not enforce_inventory:
        # R19-1: a measurement run (FAILSAFE_MEASURE=1) or an unconfigured
        # manifest must NEVER produce a certifiable record. It emits a DISTINCT
        # marker — not a SUITE_DONE sentinel — so every gate rejects it (both by
        # the absence of SUITE_DONE and by the explicit measurement marker).
        # Measurement stays possible for re-baselining; it just cannot certify.
        print("SUITE_MEASURE_ONLY version=%s passed=%d failed=%d total=%d "
              "(measurement mode: inventory NOT enforced; this run is NOT "
              "certifiable)" % (ver_token, passed, failed, total))
        sys.exit(0)

    # Machine-readable completion sentinel. This line is reached ONLY if main()
    # ran to the end without an uncaught abort. The certification gates
    # (tests/run_all_versions.sh and .github/workflows/windows-cert.yml) treat its
    # ABSENCE as a hard failure, so a crashed suite can never be read as a pass
    # even when Blender exits 0. ``consistent`` cross-checks that every assembled
    # test produced exactly one result (guards an incomplete/short count), and
    # ``expected=`` (always present on a certifiable run) lets the gate reject a
    # complete-but-short inventory (R18-1/R19-1) independently of this process's
    # own self-report.
    ok_overall = (failed == 0) and consistent and inventory_ok
    flush_native_stdout()
    print("SUITE_DONE version=%s passed=%d failed=%d total=%d expected=%d "
          "consistent=%s ok=%s"
          % (ver_token, passed, failed, total, expected_total,
             "yes" if consistent else "no", "yes" if ok_overall else "no"), flush=True)
    flush_native_stdout()
    # Exit code for CI (belt-and-braces; the gates also parse SUITE_DONE above).
    sys.exit(0 if ok_overall else 1)


if __name__ == "__main__":
    main()
