# PHYS-04a: exact, read-only transforms in scenes that are not open

Owner direction (2026-12-13): "Prioritize PHYS-04a. Investigate isolated background
Blender processes and temporary scene copies for accurate, read-only animation
evaluation before accepting any permanent limitation."

## The defect

Blender writes animated, driven, constrained and NLA transforms back to the stored
objects **only for the open scene**. On the frozen foundations candidate `ddfc1d7`, a
physics object in another scene with a keyframed negative scale (stored scale 1,1,1)
got **PASS** on checks #1 and #8. That was a false PASS. On `c69cce3` an interim guard
turned it into "Couldn't verify".

## What was investigated

All tests below ran on Blender 5.2.3 (macOS) unless noted.

| Approach | Result | Verdict |
|---|---|---|
| Depsgraph for the other scene via `temp_override` + `evaluated_depsgraph_get()`, even after `update()` | Animation **not** evaluated; evaluated scale stays at the stored value | Insufficient |
| `scene.frame_set()` under `temp_override`, **in the user's session** | Evaluates correctly but **writes the values into the original objects**. Those objects can be shared with the open scene, and un-keyed manual edits would be overwritten | **Rejected** (breaks read-only) |
| **Temporary scene copy** in the session (`scene.copy()`) | A LINK copy shares the very same objects, so nothing new can be evaluated. A FULL copy creates and renames objects in the user's data and can leave traces | **Rejected** (breaks read-only) |
| `bpy.data.libraries.write()` snapshot of the scenes | **Crashes Blender** (`BKE_view_layer_copy_data` in `PartialWriteContext`) for a scene built through the data API, even after syncing every view layer. A crash in a scan would lose the user's unsaved work | **Rejected** |
| `bpy.ops.wm.save_as_mainfile(copy=True, relative_remap=True)` to an OS temp folder | Works. The session's file path, dirty flag and data are unchanged. Unsaved in-memory edits are included (verified: a snapshot showed an unsaved `location.x = 5` that the file on disk did not). Relative paths still resolve from the temp folder. Other add-ons' save handlers are held back and restored, and a test proves they don't fire. Background saves did not touch the user's recent-files list | **Used** for the snapshot |
| Isolated `blender -b --factory-startup <snapshot>`: build the scene's depsgraph first, then `frame_set(frame_current)` | Exact values for keyframes, simple-expression drivers, NLA strips, animated parents and constraints | **Used** for evaluation |
| …the same, during a **real render** (render-time check, `render_init`) | Works; exact FAIL for a background-set object | Used (verified in background renders only; a GUI render was not tested) |
| Python-expression drivers in the isolated Blender | **Not run**, because auto-run is off. Blender reports `autoexec_fail=True` and `driver.is_valid=False` | See GUARD-01 |
| `bpy.data.is_dirty` as a "the disk copy is current" signal | **Unreliable**: data-API edits don't set it (verified) | Not used; always snapshot |

## The implementation (`failsafe/scene_eval.py`)

1. Possibly-stale physics objects in non-open scenes, and their parents, are collected. If there are none, **no** isolated Blender is started; a regression proves it.
2. One snapshot is written for all of them, and one isolated Blender evaluates every requested scene at its own current frame.
3. Results come back as ASCII-only JSON between markers, parsed strictly (the same rule as AUTO-05).
4. The transform-dependent checks (1, 2, 3, 8, 9, 10, 11, 16) read the evaluated transforms through a read-only `EvaluatedObject` view. Everything else (modifiers, rigid body, evaluated geometry) is the original's.
5. The temp folder is deleted in all cases; a regression proves it.

## What remains, tracked separately (not counted as completion)

- **GUARD-01: Python-expression drivers in non-open scenes.** Evaluating them means running the file's own Python, which Failsafe must never do. The isolated Blender keeps auto-run off, and a tripwire test fails if that ever changes. Affected objects stay "Couldn't verify", with the reason given. **Proposed as a permanent, policy-based limitation, pending the owner's decision.**
- **GUARD-02: the isolated evaluation can't run.** Causes: no Blender executable, the save is refused, a timeout, or no valid result. The affected objects fall back to "Couldn't verify", never to a value guessed from stored data. A safety net, covered by regressions.

## Evidence

- `stale_transform_tests` (24): exact FAIL for every source; no false FAIL from a stale stored value; unsaved edits; read-only state and folder; save handlers not fired; failure fallback, both unit and end to end; strict parsing.
- Tripwires: `TRIPWIRE GUARD-01` (also a security regression: auto-exec off) and `TRIPWIRE GUARD-02`.
- **CI on `2528e17`:** `stale_transform_tests` passed in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3). The isolated evaluation ran on every platform. Runs `49081124015` and `49081128225`.
