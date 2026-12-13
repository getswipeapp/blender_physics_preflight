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

## GUARD-01: the security restriction and the trusted-result investigation (rev 20)

> **Record correction (rev 23).** The direction quoted below was a ChatGPT reviewer
> recommendation relayed into the builder session. It is **not** an explicit owner
> decision by Keith, although revs 20–22 recorded it as one. GUARD-01 is implemented
> and fails closed; whether it is permanent policy awaits Keith's decision, and
> PHYS-04a counts PARTIAL until then. The same applies to the GUARD-02 wording below.

Relayed reviewer recommendation (2026-12-13): "GUARD-01 is an intentional security restriction.
Failsafe must never independently execute embedded, untrusted Python scripts.
Investigate whether already-evaluated trusted driver results can be consumed safely
without executing additional scripts. Otherwise report UNKNOWN with a clear
explanation. Do not treat UNKNOWN as PASS."

### Security finding: the isolated Blender was running some embedded Python

With auto-run off, Blender still evaluates Python driver expressions that its own
"secure" bytecode check whitelists (simple maths such as `float(int(-1.5))`).
Verified on 5.2.3: **opening** a .blend in `-b --factory-startup` evaluates the scene at
once, before any script of ours runs. A whitelisted expression came back computed
(-1.0), while a non-whitelisted one was blocked and set `autoexec_fail`. The rev-19
child opened the snapshot, so it ran such expressions.

**Fix.** The child no longer opens the snapshot. It starts an empty session
(`read_homefile(use_empty=True)`) and **appends** the snapshot's scenes
(`bpy.data.libraries.load`). Appending evaluates nothing: a blocked expression did not
set `autoexec_fail`. Before anything is evaluated, every scripted, non-simple driver
in every data-block is switched off (`fc.mute = True`) and counted. No embedded
expression runs. The objects such a driver could affect are reported as unverified.
A policy regression (`POLICY GUARD-01`) asserts the flags, that no .blend is passed on
the command line, and that the append and switch-off are in the child. A live test
asserts `load_eval == False` and the switched-off count.

### What can be reused safely

Blender writes driver results back to the stored objects for the **open** scene. The
user's own session has therefore already computed every Python driver on an object
evaluated there. Failsafe reuses that stored value, and runs nothing, only when **all**
of the following hold:

1. The driver's object is in the open view layer, so the session evaluated it.
2. Every scene being evaluated is at the open scene's time: frame, subframe and time
   remapping.
3. The driver is valid in the session: no error, and not blocked.
4. The expression is **provably a pure function of its variables and `frame`**. It is
   parsed with `ast` and **never evaluated**. Allowed are arithmetic, comparisons,
   conditionals, numeric literals, and calls to the genuine math and builtin
   functions, checked by **identity** in the driver namespace, so a script that rebinds
   `floor` is not trusted. Not allowed: attributes, subscripts, strings, keywords,
   lambdas, comprehensions, `self`.
5. Every input is an object property (transform, delta transform or custom property)
   or an object or bone transform. The isolated Blender **re-reads each input in the
   other scene**, and the reuse stands only if every value matches the session's own
   (1e-5). A missing input or a value it couldn't put in place fails closed.

In the isolated Blender the driver is then replaced by that value, and the other
scene is evaluated exactly.

### When it can't be reused

The object stays "Couldn't verify", never PASS, and the finding says why:

- not evaluated in the open scene;
- the scene is at a different frame;
- the driver errors or is blocked in the session;
- the expression could read more than its inputs;
- an input could differ between scenes;
- an input does differ in this scene.

### Evidence

`guard01_trusted_tests` (21):
- a reused value gives the exact FAIL, with the session left untouched;
- each refusal reason;
- a rebound namespace function;
- equal, differing, missing and failed-to-place inputs;
- parse-only checks against `__import__`, `eval`, `open`, attributes, lambdas,
  comprehensions and f-strings;
- non-scripted drivers;
- vertex parenting.

## What remains, tracked separately

- **GUARD-01: implemented as a security restriction; owner approval pending** (rev 23 correction: revs 20–22 called it an owner decision in error). See above.
- **GUARD-02: kept as a fail-closed safeguard** (relayed reviewer recommendation; owner confirmation pending).
- **GUARD-02R: done (rev 23).** See below.

## Evidence (rev 19)

- `stale_transform_tests` (24): exact FAIL for every source; no false FAIL from a stale stored value; unsaved edits; read-only state and folder; save handlers not fired; failure fallback, both unit and end to end; strict parsing.
- **CI on `2528e17`:** `stale_transform_tests` passed in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3). Runs `49081124015` and `49081128225`.

**CI on `5c6c43a` (rev 20):** 1249/1249 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance 138/138 and real batch proof PASS on all three. Runs `49137845239` (macOS/Linux) and `49137857934` (Windows, temp branch `r6-win-ci`, deleted).

## GUARD-02R: reliability of the isolated evaluation (rev 23)

GUARD-02 stays the fail-closed fallback. GUARD-02R makes it fail less often and say why:

| Failure | Before | Now |
|---|---|---|
| Any failure | "the isolated evaluation could not run" | The same text plus the cause: no Blender executable; session too large (size and limit); copy refused (with the error); could not start; did not finish within N seconds; stopped with exit code X; no valid result |
| Slow evaluation of a large session | Fixed 120 s timeout | 120 s + 0.25 s per MB of snapshot, capped at 900 s |
| Very large session | Copied and evaluated regardless | Past 4096 MB (judged from the saved file before copying, then from the copy) it is never copied or evaluated |
| Crash, failure to start, or no result | One attempt | Retried once. A timeout is never retried, because that would only double the wait |

A retry can only succeed through a complete result that passes the same strict ASCII-JSON parse, so it cannot produce a PASS that one attempt could not. Each failure is forced in `guard02r_tests` (13); a mutation run with no retry fails 4 of them and one with no scaling fails the timeout test.

