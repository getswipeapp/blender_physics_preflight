# Render preflight table stakes (#28–#32) and the PHYS-04a guard

Owner approval 2026-12-13: "Continue with render-preflight development as planned …
PHYS-04 cannot be considered fully complete while its known functional limitations
remain." Work is on branch `rpf-table-stakes`, cut from the frozen foundations
candidate `ddfc1d7`. That candidate is under independent review and nothing is
committed on top of it.

## 1. Ground truth first: what actually breaks a render

Each rule was confirmed against a real Blender render before the check was written
(Blender 5.2.3 on macOS, 4–8 px frames). The suite re-proves the camera and output
rules with a real one-frame Cycles CPU render on every CI platform and version
(`render_readiness_tests`).

| Situation | Real render | Failsafe |
|---|---|---|
| `scene.camera` unset, a camera **object** exists | Fails: "Cannot render, no camera" (UI render **and** `blender -b -a`, exit 1) | #29 FAIL |
| No camera at all | Fails, same error | #29 FAIL |
| Camera hidden from render (`hide_render`) | Renders | Not flagged |
| Camera in a collection excluded from the view layer | Renders | Not flagged |
| Camera not linked into the scene | Renders | Not flagged |
| Timeline marker bound to a camera, `scene.camera` unset | Renders | #29 PASS |
| Output folder does not exist | Renders; **Blender creates the folders** | #30 PASS ("will be created") |
| Output path runs through an existing **file** | Fails to save ("Not a directory") | #30 FAIL |
| Output folder read-only | Fails to save | #30 FAIL (POSIX) |
| Missing texture | Renders magenta, no error | #28 FAIL (a silent visual defect) |

The inventory's original RPF-02 wording, "camera hidden from render", was a
false-alarm risk: a hidden camera renders fine. It is therefore not flagged, and
the table above is the evidence.

## 2. The checks

The new group is **Render Readiness**. Each scene gets a render role from
`engine.render_roles`:
- the open scene and every compositor Render Layers source scene are *rendered*;
- background-set scenes are *sets*;
- every other scene is not rendered.

The camera, output and existing-frames checks apply only to rendered scenes, so a sim-only scene or a background set without a camera is not flagged.

- **#28 External files are on disk** (RPF-01; part of RPF-12).
  - **Covered:** images (every UDIM `<UDIM>`/`<UVTILE>` tile), movie clips, sounds and fonts, including library-linked ones (resolved relative to their library).
  - **Skipped:** packed data, generated and viewer images, and data kept only by a fake user.
  - **Unsaved file:** a `//`-relative path becomes "Couldn't verify".
  - **Image sequences:** only the referenced frame is checked; checking every frame is still open under RPF-12.
- **#29 Scene has a camera to render from** (RPF-02).
- **#30 Render output location is usable** (RPF-03).
  - **Missing folder:** fine.
  - **FAIL:** a path through a file, a read-only folder, or a missing drive or mount.
  - **Unsaved file:** a relative path becomes "Couldn't verify".
  - **Limit:** on Windows, `os.access` does not evaluate folder ACLs. A PASS there means the folder exists and is not marked read-only, which is what the PASS message says. A real write test would break read-only.
- **#31 Render won't overwrite or skip existing frames** (RPF-15).
  - Reads every frame path in the range via `RenderSettings.frame_path`, plus the movie file for movie formats.
  - With Overwrite on, existing frames are a WARNING ("will be OVERWRITTEN").
  - With Overwrite off, they are a WARNING ("will be SKIPPED", meaning a mixed render).
  - Ranges over 20,000 frames become "Couldn't verify".
- **#32 Linked libraries are found** (RPF-11).
  - A missing library file is a FAIL.
  - Missing linked data-blocks are also counted.

All five checks only read paths and stat files; they never write.

## 3. PHYS-04a: the false PASS and the guard

**Found while building this round.** On the frozen `ddfc1d7` engine, a physics object
in a non-open scene with a **keyframed negative scale** (stored scale 1,1,1) got
**PASS** on #1 and #8. Blender writes animated transforms back to the stored objects only
for the open scene.

**Exact evaluation cannot be done read-only today:**
- A depsgraph built for a non-open scene does not evaluate its animation, even after `update()`.
- `frame_set` under a context override does evaluate it, but it writes the values into the original objects, which can be shared with the open scene.

**Interim guard (landed).** For non-open scenes, the transform-dependent checks
(1, 2, 3, 8, 9, 10, 11, 16) report "Couldn't verify" for each physics object they
examine whose transform may be stale, and drop their scene-wide PASS line.
- **Triggers:** keyframes, drivers, an animated parent, active constraints, or NLA strips.
- **Scoped per check:** an animated cloth does not make rigid-body or fluid checks unverified.
- **Never removed:** a real FAIL or WARNING on another object.
- **Regressions:** `stale_transform_tests` (11).
- **Reverse evidence:** a builder probe on the `ddfc1d7` engine recorded `#8 PASS` / `#1 PASS` for the keyframed case.

**PHYS-04a stays OPEN (P0)** until exact values are computed.

## 4. Follow-ups cannot go silent

PHYS-04a–d are rows in the master inventory, each with a priority, acceptance
criteria and required regressions. `followup_tripwire_tests` asserts that each gap
**still exists**. Fixing one makes its tripwire fail on purpose, so the fix must
update the inventory and replace the tripwire with the real regressions.

## 5. Certification scope (§2.2.6)

Adding checks changes the number of checks a complete report lists. This round
therefore touches the certification layer, and the next candidate needs independent
review of the following.

**Changed:**
- `tests/gate_check.py`: `REGISTERED_CHECKS = 32`, a hand-declared literal. Before, the default was 27.
- `tests/run_tests.py`: the gate self-tests pin their own synthetic 27-check fixture and restore the real declaration; a regression proves the restore.
- `certification/ci/win_acceptance.py`:
  - the registered and reported check counts are now 32;
  - the fixture is render-ready (a camera and an output folder);
  - the out-of-registry tamper key is the first id past the registry (it was the literal "28", which is now a real check).
- `certification/render_proof/real_batch_proof.py`: the "good" fixture is render-ready.

**Unchanged:**
- `tests/capture_raw.py`, `tests/locale_cli.py`;
- `.github/workflows/windows-cert.yml` (except the temporary trigger);
- `failsafe/batch.py`.

## 6. Evidence

Local, Blender 5.2.3 (macOS):
- Suite: 1164/1164, gate PASS.
- Acceptance: 138/138, gate PASS (installed extension, isolated user resources).
- Real batch proof: PASS.

CI on `c69cce3`. All 12 jobs passed; the builder found 18 gate PASS verdicts in the job logs and no FAIL.

| Run | Platform | Results |
|---|---|---|
| `49076767265` | macOS arm64 + Linux x64 | Suite **1164/1164** on 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3 on both OS. On 5.2.3: acceptance **138/138** and real batch proof PASS on both. The real-render ground-truth tests passed on every job. |
| `49076769931` | Windows (temp branch `r1-win-ci` @ `4d23ed2`, deleted) | Suite **1164/1164** on all four builds; acceptance 138/138; real batch proof PASS. |

The temp branch's `failsafe/`, `tests/` and `certification/` trees are identical to `c69cce3`. It also carried the trigger line and, by mistake, an uncommitted draft of this round's inventory edits (docs only). That draft was restored to the working tree, not lost.
