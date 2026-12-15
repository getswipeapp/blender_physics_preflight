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

## 7. Round 2 (2026-12-13): RPF basics and the COMP-04 P1 render items, #33–#38

Each rule is backed by a real render where Blender behaviour decides it. The suite re-runs every one of these ground truths on all 12 CI jobs.

| Check | Covers | Ground truth recorded |
|---|---|---|
| #28 (extended) | RPF-12: every image-sequence frame the render reads | A port of Blender's frame mapping (start, offset, duration, cyclic) **matches the frame a real render reads**. Proved with binary-coded colour frames, cyclic and clamped. A missing middle frame is a FAIL naming it; frames never read aren't required. A sequence used only by users Failsafe can't model (for example Geometry Nodes) is "Couldn't verify" for its frame coverage |
| #33 | RPF-04 + RPF-19: viewport vs render | Per render view layer: seen but won't render; hidden but WILL render; modifiers on in the viewport but off for render. Helpers (collision proxies, wire/bounds display, force fields, fluid flows and effectors) are not flagged, and neither are modifiers that are only off in the viewport |
| #34 | RPF-05 + RPF-06 | Absolute external paths are a WARNING, with the hint that it's fine if the farm mounts the same path. The PASS states the external vs packed counts |
| #35 | RPF-13: compositor File Output | **A real render reports FINISHED while a File Output through a file writes nothing** (a silent failure, so FAIL). With Compositing off nothing is written (WARNING). A node with nothing connected writes nothing (WARNING). A missing folder is created (PASS) |
| #36 | RPF-14: disk space | Upper-bound (uncompressed) estimate, scaled by the number of passes for multilayer EXR, which is a media type on 5.x and a format on 4.x. Low space is a WARNING; it never blocks |
| #37 | RPF-09: output safety | **An enabled Sequencer with a strip outputs the strip, not the 3D scene (real render).** Also flagged: render region, resolution below 100%, Simplify, Cycles time limit, transparent film to a format without alpha, and more than 100 frames straight to a movie |
| #38 | PHYS-05 (part) | **A Subdivision before Cloth with a different render level makes the render ignore the bake: the cloth renders at rest (real render, brightness 1.00 vs 0.53).** A *deform-only* modifier that is off for render keeps the vertex count and the bake still renders (real render, 0.56), so it is **not** flagged. That corrected my first, over-broad rule. Geometry Nodes before a sim is a WARNING (it can't be told whether topology changes). Render-visible fluid flow emitters are a WARNING |

### Findings recorded, not yet acted on

1. **Compositor on the GPU crashes GPU-less machines.**
   - **What happens:** Blender 5.2.3's compositor device defaults to **GPU**. Rendering a scene with a compositor tree on a machine without a GPU (the Windows CI runner) **crashes Blender** (`EXCEPTION_ACCESS_VIOLATION` in `GPU_fence_signal` via `RE_engine_render → DRW_render_context_enable → WM_init_gpu`, bisected with a throwaway workflow). It renders fine with `compositor_device = 'CPU'`.
   - **Why it matters:** a real farm risk (GPU-less render nodes).
   - **Tracked as:** an RPF-16 candidate. The suite's compositor ground truth runs on the CPU.
2. **Negative cache start frame.**
   - **What happens:** Blender 5.2.3 bakes negative cache frames (files are named like `_-00001_`), but wrote **no file for the cache start frame (-10) or for frame 0**. The scene start frame was also clamped to 0. Failsafe currently FAILs this as missing frames.
   - **Open question:** whether a render at those frames is actually wrong. That is unverified, so this is a **possible false FAIL** under investigation (PHYS-05).
3. **Already covered by existing checks, not duplicated:** Replay caches (#17/#18), memory caches (#18), cache range vs render range (#19), shared cache folders (#21), cloud-sync folders (#24).

### CI for round 2

On `2528e17`, all 12 jobs passed (1220/1220 each); acceptance passed 138/138 and the real batch proof passed on all three OS. Runs `49081124015` (macOS/Linux) and `49081128225` (Windows, temp branch `r5-win-ci`, now deleted).

Problems found along the way, all fixed:
- **Windows GPU-compositor crash (INV-02).** Bisected with a throwaway workflow on Windows to `RE_engine_render → DRW_render_context_enable → WM_init_gpu → GPU_fence_signal`. Fixed in the tests by running the compositor ground truth on the CPU.
- **Blender 4.x API.** `new_effect` takes `frame_end`, not `length`.
- **Windows output interleave.** Blender's C-buffered bake progress was flushed into the middle of the suite's summary line, and the gate correctly rejected the result. The suite now flushes C stdio around bakes and around the summary.

The CI downloads were also hardened: archives are cached, official mirrors are used as fallbacks, and every archive must match a SHA-256 pinned from Blender's published checksums.

## 8. Round 3 (2026-12-13): INV-01 and INV-02 resolved

**INV-01 is a true FAIL.** Real bake on Blender 5.2.3: cloth cached from frame −10 to 10
on disk.

| Observation | Result |
|---|---|
| Files written | −9…−1 and 1…10; **no file for −10 or 0** |
| The baking session | The cloth moves (in-memory cache) |
| A **fresh** Blender reopens the file | `point_cache.info` = "0 frames on disk"; the cloth is at rest on **every** frame, including 1…10 whose files exist |
| The same, with negative frames enabled before loading | Same |
| Control: cache 1…10 | 10 frames on disk; positions reproduce exactly |

Failsafe already FAILed it (#17/#18/#20), so it was never a false FAIL. But "missing
frames −10, 0" understated it. #18 now says the whole bake is ignored and to start the
cache at frame 0 or later. `inv_findings_tests` re-runs the bake and the fresh-Blender
reopen on **every CI version**. If some version ever reads such a cache, the suite
fails and the rule is revisited.

**INV-02 is now a check.** #37 warns when compositing is on, the compositor has nodes
and its device is the GPU, the Blender 5.x default. The evidence is the crash on the
GPU-less Windows runner, bisected in round 2. There is no warning for the CPU, an
empty tree, or compositing off. Recorded under RPF-16 (PARTIAL).

**CI on `5c6c43a` (rev 20):** 1249/1249 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance 138/138 and real batch proof PASS on all three. Runs `49137845239` (macOS/Linux) and `49137857934` (Windows, temp branch `r6-win-ci`, deleted).

## RPF-16 device part (rev 23)

**Rule.** Cycles' `blender_device_info` (intern/cycles/blender/device.cpp, Blender 5.2.3) uses the GPU only when a device in the Cycles add-on preferences has **Use** ticked and matches an available device of the chosen `compute_device_type`. Otherwise it keeps the CPU device, without any message. `--cycles-device` on the command line bypasses the preferences.

**Check.** #37 warns when the scene's Cycles device is GPU and the stored preferences guarantee the CPU: no backend chosen, or no ticked device of the chosen backend. A ticked device that is not actually present is not judged, because knowing that needs device enumeration, and `has_active_device()`/`refresh_devices()` rewrite the user's device list (observed on 5.2.3). So the rule can under-warn, never over-warn.

**Ground truth.** With no GPU backend, a GPU-requested render finishes and writes the frame (so this is a WARNING, not a FAIL). `render_device_tests` (7) re-proves it on every CI job, and checks that the scan leaves the preferences unchanged.

**Not done.** Memory headroom (VRAM / system RAM) stays open, with RPF-18's estimates.

**Side observation (not a rule).** On the builder's Mac, one probe with Metal enabled failed with a Metal "Insufficient Memory" error while other Blender sessions were open. That is machine state; it is recorded here only as a reminder that GPU memory failures are real, and belong to the memory-headroom work.


## RPF-12b: OpenVDB volumes (rev 25, 2026-12-14)

**Gap closed.** #28 enumerated images, clips, sounds and fonts, but never `bpy.data.volumes`. A missing `.vdb` passed.

**The rule, ported from Blender** (`volume_sequence_frame`, `source/blender/blenkernel/intern/volume.cc`; identical in v4.2.9 and v5.2.3):

- **When the path counts as a sequence:** only if `is_sequence` is on and the file name ends in digits right before the extension (`BLI_path_frame_get`; the number must fit an int). Otherwise the raw path is read.
- **Frame mapping:** `f = scene_frame - frame_start + 1`, then by mode:
  - **CLIP:** outside 1..duration reads **no file**;
  - **EXTEND:** clamp;
  - **REPEAT:** wrap;
  - **PING_PONG:** reflect over `2*duration - 2`;
  - then add `frame_offset`.
  A duration of 0 reads no file.
- **File name:** the trailing digits are replaced with `%.*d` at the same width, so negative frames come out as `smoke_-0004.vdb`.
- **Crash case:** PING_PONG with duration 1 makes Blender divide by zero. On x86-64 Blender **crashes** (first seen as `EXCEPTION_INT_DIVIDE_BY_ZERO` when CI on Windows evaluated it in-process). On arm64 it survives and reads frame -1. #28 reports a **FAIL**. The test never evaluates it in-process, and a child process records the outcome per CPU.

**Ground truth (every CI version, `rpf12b_volume_tests`):**

- **Frame rule:** 360 cases (4 modes × 6 settings × frames -3..11) match Blender's evaluated `grids.frame` and the file it opens (`frame_filepath`, or the path in `error_message` when the file is absent).
- **Missing frame:** a real Cycles render of a smoke `.vdb` (from a real gas bake) shows the smoke. With the needed frame missing, the render **still finishes with exit code 0 and renders no smoke**, and prints no message. So this is a FAIL.
- **Motion blur:** with motion blur on, putting different `.vdb` files at frames f-1 and f+1 changes no pixel of frame f. Only the integer render frames are read.

**Mutation checks:**
- Making CLIP behave like EXTEND, or dropping ping-pong's reflection, fails the ground-truth case.
- Swapping C's `%` for Python's `%` is equivalent after Blender's own `< 0` fix-up, so it changes nothing.

**Windows path bug found here (RPF-12-W):** `os.path.split` reads a Blender-relative `//dir\\file` as a UNC drive on Windows. That affected image sequences in `ebb820a` too: they had a false PASS for a missing frame stored one folder below the .blend. Paths are now split at the last `/` or `\\` on every OS, matching `BLI_path_basename`. The regression runs `ntpath` rules on every OS.

## RPF-07: add-on dependencies, check #39 (rev 26, 2026-12-14; corrected after CI)

**How a missing add-on shows up in a file.** A stand-in add-on registered a custom shader group node, a compositor group node, a Geometry Nodes group node and a custom node tree type. The file was saved, then reopened in a Blender without that add-on:

- each of its nodes reloads as `bl_idname == "NodeUndefined"` (`type == 'CUSTOM'`, `is_registered_node_type()` False);
- its node tree reloads as `NodeTreeUndefined` (`type == 'UNDEFINED'`);
- the node's name (e.g. "FS Red") survives;
- add-on RNA properties don't survive as ID properties, so they can't be detected.

**The effect depends on the Blender version.** The first version of #39 assumed the 5.2.3 behaviour everywhere. CI showed that's wrong.

Results are real renders with the add-on registered vs missing (Linux CI run `49390591115`; 5.2.3 also on macOS locally). A node from the missing add-on feeds:

| Version | Cycles material | EEVEE material | Compositor | Geometry Nodes group |
|---|---|---|---|---|
| 4.2.9 | changes | unchanged | unchanged | **object disappears** |
| 4.5.9 | changes | unchanged | changes | unchanged |
| 5.0.1 | **unchanged** | unchanged | changes | unchanged |
| 5.2.3 | changes | changes | changes (black) | unchanged |

"Changes" means a red emission renders grey (or black, through a node group), or the inverted composite renders black. "Unchanged" means Blender still evaluates the add-on's group node from the data stored in the file.

**Rule.** A node from a missing add-on that feeds what this render uses is judged with the table for the running Blender version (`checks_render._UNDEF_EFFECT`). That means feeding, through unmuted links and inside node groups, any of these:
- the active output of a material on a rendering object (material slots, or materials set by an enabled Geometry Nodes modifier);
- the world;
- a rendering light;
- the compositor output;
- a Geometry Nodes modifier's output.

The outcome:
- proven change → **FAIL**;
- proven unchanged → **WARNING**: the file depends on a missing add-on, and other versions don't render it as made;
- version not in the table → **Couldn't verify**. Never a PASS.

Workbench doesn't render node materials, so a material there is a WARNING.

Everything that doesn't feed this render is a **WARNING**: muted links, unconnected nodes, hidden objects, unused data, add-on tree types. These were unchanged on every version.

**Evidence:**
- `rpf07_addon_tests` (24) re-proves the table row for the running version with real renders on every CI version, one Blender process per scenario. If a version disagrees with its row, the test fails.
- EEVEE can't render on GPU-less Windows CI. There the EEVEE row is proved by macOS and Linux only, and the test says so.

**Limits:**
- Nodes from a newer Blender version (also `NodeUndefined`) get the same treatment. That case is not ground-truthed.
- The table is per minor version (4.2, 4.5, 5.0, 5.2). Any other version is Couldn't verify.

### Rev 28: the table is per kind of node, not one stand-in per context

The rev 26 table was measured with **one** stand-in node per context (a colour-output shader group, an invert compositor group, a geometry-making GN group). Rev 28 asked whether it generalises. Real renders, 5.2.3 locally, with and without the add-on:

| Node shape | Context | 5.2.3 | Agrees with the group row? |
|---|---|---|---|
| shader group, shader (closure) output into Surface | Cycles / EEVEE | changes (black) | yes |
| shader group, pass-through with a linked input | Cycles / EEVEE | changes | yes |
| compositor group with no input (constant) | compositor | changes | yes |
| GN group that changes input geometry (Set Material) | geometry | unchanged | yes |
| GN group that moves input geometry | geometry | unchanged (the inner group is still evaluated) | yes |
| **plain Python node** (`bpy.types.Node`, not a group) | Cycles | **unchanged**: Cycles ignores it even with the add-on | **no** (group row: changes) |
| **plain Python node** | EEVEE | changes: EEVEE renders its output value with the add-on | yes |
| **plain Python node** | Geometry Nodes | unchanged: no geometry either way | yes |
| **plain Python node** | compositor | **Blender crashes rendering it even with the add-on** | not judgeable |

So the rev 26 table was right for add-on **group** nodes, but it would have given a false FAIL for a plain Python node in a Cycles material.

**How the kind is told apart after reload.** `NodeUndefined` exposes no `node_tree`, but a group node's inner group survives in the file. `bpy.data.user_map` shows it held by the tree's owner: the material, world, light, the scene for an embedded compositor, or the node group itself. A held group that none of the tree's own nodes reference is the add-on node's group. The result:
- no such group → "plain";
- at least as many as undefined nodes → "group";
- otherwise → either, and the table's answer stands only if both kinds agree; else Couldn't verify.

**Table now:** `_UNDEF_EFFECT["group"]` is the rev 26 table. `_UNDEF_EFFECT["plain"]` was first measured on 5.2.3 locally. CI run `49446048829` (`0d29635`, Linux 4.2.9 / 4.5.9 / 5.0.1, macOS 4.2.9 / 5.0.1) recorded the other versions as observations, and they are now asserted rows:

| Version | Cycles | EEVEE | Compositor | Geometry Nodes |
|---|---|---|---|---|
| 4.2, 4.5, 5.0 | unchanged | unchanged (the red value stays without the add-on) | not judged | unchanged (nothing either way) |
| 5.2 | unchanged | **changes** | not judged (crashes even with the add-on) | unchanged |

**Evidence:** `rpf07_addon_tests` 24 → 37 (closure, pass-through, GN set-material, plain Cycles, plain EEVEE, plain GN, plus an ambiguity unit). **Mutation:** with plain detection off, the plain Cycles case fails.

**Still not covered:** an add-on that shares one inner group across many nodes reads as "either" (Couldn't verify unless both kinds agree); nodes from a newer Blender; versions outside the table.

## RPF-08: material health, check #40 (rev 27, 2026-12-14)

**Real Cycles renders** (5.2.3 locally; `rpf08_material_tests` re-proves each on every CI version). Setup: 16×16 frames, CPU, an emission plane with the world black.

| Case | Render | #40 |
|---|---|---|
| Healthy emission material | lit (red) | PASS |
| Material Output with nothing connected | **black** | FAIL |
| Node material with no Material Output | **black** | FAIL |
| Invalid (red) link, shader → colour | identical to the same material without that link (Blender ignores it) | WARNING |
| Faces on an empty material slot | Blender's default surface, not the intended material | WARNING |
| Empty slot that no face uses | — | PASS |
| sRGB image → Emission Strength | 0.502, vs 0.667 with the image set to Non-Color (values decoded as colour) | WARNING |
| Non-Color image → data input; colour image → colour input | — | PASS |
| Volume-only material (Surface empty, Volume connected) | not "renders black" | PASS |
| Broken material on an object hidden from render | — | not judged |
| Workbench engine (no node materials) | — | not judged |

**The colour-as-data rule:** an Image Texture's **Color** output, with a non-data colour space, feeding:
- a value or vector socket, or
- a Normal Map, Bump or Displacement node.

**Rev 28 gaps (RPF-08a/b/c): closed in rev 29, see below.**

**Mutation check:** with `material_renders_black` always False, 3 cases fail.

## Rev 29 (2026-12-15): RPF-08a/b/c closed; #39 ambiguity is UNKNOWN

The reviewer ruled RPF-08 back to **PARTIAL** until OCIO compatibility, engine-specific material outputs and the world/light gaps are resolved. All three were measured with real renders and are now judged by #40. Whether that is enough to close RPF-08 is the reviewer's call; the inventory keeps it PARTIAL until then.

### RPF-08c: which Material Output each engine uses

Real renders, 5.2.3 locally, Cycles **and** EEVEE. `rpf08_output_tests` re-proves every case on every CI version; EEVEE is excepted only on GPU-less Windows CI.

| Outputs in the material (active one first) | Cycles renders | EEVEE renders |
|---|---|---|
| EEVEE only (red) | **black** | red |
| Cycles only (red) | red | **black** |
| All (green, active) + Cycles (red) | **red** | green |
| All (green, active) + EEVEE (red) | green | **red** |
| EEVEE (red, active) + Cycles (green) | green | red |
| Cycles (empty, active) + All (green) | **black** | green |
| EEVEE (empty, active) + All (green) | green | **black** |
| All (empty, active) + Cycles (green) | green | **black** |
| All (empty, active) + EEVEE (green) | **black** | green |
| All (red) + All (green, active) | green | green |
| All (red) + All (green), none active | red (the first) | red |

**Blender's rule** (`render_output`):
- an output set to this engine beats an "All" output, **even an active one**;
- among outputs with the same target, the active one wins, otherwise the first;
- an output set only to the other engine is never used, so if nothing fits, the material renders black.

Rev 27's `_active_output` got two of these wrong:
- An EEVEE-only output in a Cycles scene: it renders black, but #40 **passed** it (a false PASS).
- An empty active "All" output next to a wired Cycles output: it renders, but #40 **failed** it.

Mutation: with the old rule back, 8 of 46 cases fail.

**Muted outputs differ by version and engine (rev 30).** Blender 5.x can't set `mute` on an output from Python. A muted output can still reach 5.x in a file saved by 4.x, so the suite now carries files saved by real 4.2.9 and 4.5.9 (`tests/fixtures/rpf08_muted`, provenance in its `PROVENANCE.md`). `rpf08_muted_tests` opens each on every CI version in both engines.

| Engine | Blender 4.2 / 4.5 | Blender 5.x opening a 4.x file (mute flag kept) |
|---|---|---|
| Cycles | picks the muted output and renders **black** | same: picks it and renders **black** |
| EEVEE | **skips** it and uses the next output that fits | **ignores** the mute flag and renders through the output |

How this was found:
- The first rev 29 rule skipped muted outputs in both engines. CI on `d021d3f` caught the 4.x Cycles false PASS.
- The 4.x-saved fixtures then showed that EEVEE in 5.2 ignores the flag. The rev 29 rule would have given a false FAIL there.
- `_muted_output_mode` encodes the table. Its 5.0 row is proved by CI on that version.

### RPF-08a: world and light node trees

| Case | Cycles | EEVEE | #40 |
|---|---|---|---|
| World wired (blue) | blue | blue | silent |
| World Output with nothing connected | black | black | WARNING |
| World with no World Output | black | black | WARNING |
| A second, empty World Output made active | black | black | WARNING |
| World Output set to the other engine only | black | black | WARNING |
| Light without nodes / with default nodes | lit | lit | silent |
| Light nodes, Light Output with nothing connected | **off** | lit (EEVEE ignores light nodes) | WARNING in Cycles only |
| Light nodes with no Light Output | **off** | lit | WARNING in Cycles only |

A world gets a WARNING, not a FAIL. A black world that lights nothing is often deliberate, for example a product shot on black or a render composited over transparency. A material with nothing connected is still a FAIL.

### RPF-08b: a file made with another OCIO config

The test builds a custom config from the running Blender's own config, adding one colour space (`FS Custom`, a square root) and one view (`FS View`). A child Blender running under that config builds the scene, renders it and saves it. Another child reopens the file under Blender's own config.

Result on 5.2.3, re-proved on every CI version by `rpf08_ocio_tests`:
- **Image colour space:** Blender prints a console warning ("not found, will use default instead") and decodes the image with the default space. The render changes, 0.502 → 0.737. The image's colour-space name is left **empty**, so #40 detects it, WARNs and names the image. Under the original config, #40 does not flag it.
- **View transform: not verified (documented limitation, accepted by the reviewer 2026-12-15).** Blender replaces an unknown view with "Standard" **while the file loads** and only logs it. Nothing in the loaded file shows the original view, so Python can't detect it. The test pins that #40 makes no claim about the view. Detecting it would mean reading the `.blend` file's raw scene data before Blender rewrites it.

**Scope of the OCIO coverage. This is not complete OCIO verification.** #40 detects exactly one OCIO case: an image texture whose colour space the active config lacks. Not verified:
- the scene's view transform, look and display device;
- the sequencer colour space;
- colour spaces that exist under the same name but are defined differently in another config;
- OCIO configs that fail to load;
- images used outside material and world node trees, such as compositor and sequencer images.

### #39: when the kind of node can't be told, UNKNOWN

The reviewer asked that ambiguous node ownership or shape detection give UNKNOWN, not an unsupported conclusion. Probing found two real misjudgements in rev 28's detection:

| Case | Rev 28 | Real render (5.2, Cycles) | Rev 29 |
|---|---|---|---|
| A plain node, plus a material custom property holding a node group | taken for a group node → **false FAIL** | unchanged | plain → WARNING |
| A group node whose inner group a visible group node also uses | taken for plain → WARNING "**still renders as made**" | **changes** | **UNKNOWN** |
| A plain and a group node in one material | both kinds; judged when the table agreed | changes | **UNKNOWN** |
| Two group nodes sharing one inner group (a duplicated node) | taken as both kinds → UNKNOWN in Cycles 5.2 | changes | group → FAIL |

**How it works now** (`group_references`, `undefined_shape`):
- Every user of every node group is accounted for by the references Python can see: group nodes, ID properties (nested too), Geometry Nodes modifiers, the scene's compositor and fake users. Driver targets are visible but add no user.
- A group the tree's owner holds with no visible reference counts as a hidden user, which is what an undefined group node leaves behind.
- The answer is "plain" only if there are no hidden users, and "group" only if the hidden users exactly match the number of undefined nodes.
- In every other case #39 says UNKNOWN: the counts don't match, a group the owner visibly uses has users nothing explains, a held group is explained by nothing, or `user_map` fails.

`rpf07_addon_tests` grew 37 → 45. Mutation: with the ambiguity rules off, 2 cases fail.

## RPF-16 memory part: check #41 (rev 30, 2026-12-15)

**Rule.** #41 computes a **lower bound** on the memory a render needs:
- each image texture the render uses, at width × height × channels, with 2 bytes per channel for float images and 1 otherwise;
- mesh geometry, at 12 bytes per vertex and 12 per triangle, counted at render subdivision level when that count is exact (#42).

**The scan never loads an image.** The first version read `Image.size`, which makes Blender load the image and give it a colour space. That **changed the render**: a file with a lost OCIO colour space rendered 0.502 instead of 0.737. `rpf08_ocio_tests` caught it. Now:
- Sizes come from the file header (PNG, JPEG, OpenEXR; packed files too), or from an image Blender already has in memory.
- Anything else (TGA and other formats, UDIM tiles, sequences, movies) is **named as not counted**, never guessed.
- A guard row checks that a scan leaves `has_data` False and the colour space unchanged.

Modifiers, Cycles' own structures and Blender's working copies are left out, so the real need is always higher.

**Ground truth.** A child Blender per case measures its own peak memory around a real Cycles render: peak RSS on macOS and Linux, peak working set on Windows. On macOS 5.2.3 locally:

| Case | Floor | Measured increase over an empty scene |
|---|---|---|
| 4096² 8-bit RGBA image | 64 MB | 512 MB |
| 4096² float RGBA image | 128 MB | 1120 MB |
| 1M-vertex grid | 34 MB | 1042 MB |

`memory_floor_tests` asserts on every CI version that the floor never exceeds the measured increase.

**Judgement.**
- If the floor exceeds this machine's physical RAM, the scene is proven not to fit → **WARNING**. It is never a FAIL, because RPF-16 and RPF-18 never block on an estimate.
- If RAM can't be read → Couldn't verify.
- **GPU memory is not read**: that would mean starting the GPU, which Failsafe avoids, as with #37's device rule. A GPU render (EEVEE, or Cycles really on the GPU) whose floor exceeds Blender's minimum supported GPU memory (2 GB) is **Couldn't verify**.
- Otherwise it passes, and the message says the figure is a lower bound.

**Not verified:**
- the actual VRAM of the user's GPU;
- memory added by modifiers such as subdivision, displacement, particles or instances, and by volumes and hair;
- whether the free RAM at render time (not the total) is enough.

Render-time and scene-bloat estimates are RPF-18.

## RPF-18: check #42, render geometry and workload (rev 30, 2026-12-15)

**What is counted exactly.** A Subdivision Surface or Multires modifier at level L turns a face with n corners into n × 4^(L−1) quads. `workload_tests` proves this against Blender's evaluated mesh for quads, triangles, n-gons and mixed meshes, at levels 1–3, for both modifiers. Simplify's Max Subdivision caps the level, proved on the viewport evaluation.

The count is exact only when subdivision modifiers are the **only** render modifiers. An object with any other render modifier (array, mirror, geometry nodes …) is **named as not counted**, never guessed.

**Judgement (advisory, never blocks a render).**
- **WARNING** when an object's render-level geometry is at least 4× its viewport geometry and at least 1M faces. That is a render level set far above what the user sees. Both thresholds are advisory and documented here.
- Otherwise **PASS**, with the workload: frames, output size, samples (Cycles: samples, adaptive threshold, time limit; EEVEE: render samples) and the render-level face count.

**Render time is not estimated from settings.** It depends on the hardware and scene content, and no settings-based formula can be proved. The message says so and points to the opt-in test render (RPF-17), which times a real frame.

**Not verified:**
- that the render engine uses the render level: this is Blender's documented modifier behaviour; the count was proved at equal viewport level;
- Cycles adaptive subdivision;
- geometry added by other modifiers, instancing, particles and hair.

## RPF-17: the opt-in isolated test render (rev 30, 2026-12-15)

`failsafe/test_render.py`, the **Test Render One Frame** button. It renders one frame in a separate Blender, to catch what a read-only scan can't (crashes, engine errors, add-ons that break during a render) and to time a real frame. Nothing starts it but the user; the test pins that a scan starts no process.

**Isolation, and how it was found.** Each step below was measured on a test project whose render output, compositor File Output and two particle disk caches (one baked, one unbaked) all live inside the project folder. Without Failsafe, a plain render of that project writes its frame and File Output into the folder and rewrites the unbaked cache.

1. **First design:** open the user's `.blend` in the child, switch disk caches to memory, redirect outputs.
   - **Result: 20 cache files deleted.** Switching a cache from disk to memory deletes its files.
2. **Second design:** the child saves itself into a throwaway folder before doing anything else.
   - **Result: 19 files still deleted.** Merely **opening** a `.blend` with an unbaked disk cache resets it and deletes later frames, before any script runs.
3. **Third design:** the parent saves a copy of the session (`save_as_mainfile(copy=True)`) and the child opens only the copy.
   - **Result: 1 file rewritten.** **Any save of the session, even a copy, rewrites the current frame** of an unbaked disk cache.
4. **Final design:** the parent writes the session's scenes and text blocks with `bpy.data.libraries.write(..., path_remap="ABSOLUTE")`. That is not a save.
   - The copy lives in a throwaway folder, so disk caches resolve there.
   - Baked cache files are copied next to it, to be read.
   - The child redirects the render output, File Output nodes, the temp directory and unbaked fluid caches.
   - An unbaked cache with an External path can't be redirected safely, so the test render **refuses to run**.
   - **Result: the project folder is byte-identical afterwards** (every file's size, SHA-256 and mtime).

**`test_render_tests` (13), re-proved on every CI version with real child Blenders:**
- the plain-render ground truth above;
- a pass at frame 10, and its frame equals a plain render of the original (pixel difference 0.0 locally);
- the project byte-identical afterwards, with the outputs in the throwaway folder;
- a real render error (no camera) reported as failed;
- a crash in the child reported as crashed, with the parent still running;
- a hang stopped at the timeout;
- a movie output rendered as one PNG frame;
- an unbaked External cache refused;
- a scan never starts a process;
- the render-time extrapolation.

**Render time (closes the RPF-18 time question honestly).** A passed test render reports the frame's real time. The panel extrapolates frames × that time, labelled "a rough guide": frames differ.

**Not isolated (stated in the module):**
- Python the file itself runs (registered scripts, drivers, handlers) and add-ons that write files of their own. They run only if Blender's auto-run setting allows them, as in any render.
- Window-manager data isn't copied, because only the scenes and what they use are written.

## RPF-10: workflow profiles (rev 30, 2026-12-15)

`failsafe/profiles.py`. A profile changes how findings **gate** for a kind of work, never what the checks measure:

| Profile | Escalated (WARNING → FAIL) | This machine only (PASS → Couldn't verify) | Not part of the workflow (→ Not applicable, message keeps the old verdict) |
|---|---|---|---|
| default | — | — | — |
| animation | #19 frames cached, #20 no gaps, #31 skip/overwrite | — | — |
| still | — | — | #23 frame-rate baseline |
| archviz | #33 viewport vs render, #40 materials | — | #23 |
| farm | #22 cache in project, #24 cloud-synced cache, #28 external files, #34 portable paths | #36 disk space, #41 memory | — |
| game | — | — | every render check |
| print3d | #1 applied scale, #8 negative scale, #9 realistic size | — | every render check |

**Rule: a profile never lowers a verdict silently.**
- No profile turns a FAIL or WARNING into a PASS.
- A FAIL changes only in a workflow the check is not part of, and there the message keeps what it would have been.
- `--profile` works with the CLI's single-file scan. It is refused with `--batch`, because the isolated batch child (`batch.py`) is under the AUTO-05 review and is not changed.
- The JSON schema is unchanged: the profile shows in the messages it changes, not in a new key, because the gate's key sets are closed.

## Rev 31 (2026-12-15): P0 investigation of RPF-17, RPF-10 and the PHYS-04a snapshot

A relayed review flagged four possible P0 regressions. All four were real. Evidence comes from CI only: Windows and Linux, Blender 4.2.9, 4.5.9, 5.0.1 and 5.2.3. The macOS jobs got no runner. Builder-reported.

**Audit method** (`tests/audit_child.py`, `project_write_audit_tests`):
- A project folder holds an unbaked and a baked particle disk cache, and a second scene made through the data API with an animated collision object, so a scan needs the PHYS-04a snapshot.
- Each operation runs in its own child Blender on a fresh copy of the project.
- Every file's size, SHA-256 and mtime are compared after opening, after evaluating, and after the operation.
- Positive control: a frame change in the session does write the cache.

| Operation | 4.2 / 4.5 / 5.0 | 5.2.3 |
|---|---|---|
| Opening the file (Blender, before any Failsafe code) | deletes the unbaked cache's frames 2–20 | same |
| …a cache filled by playing frames 1–20, saved at frame 1 | same (19 files deleted) | same |
| Session save in copy mode (`write_snapshot`, also with thumbnails off, also a plain copy save) | nothing | **rewrites the current frame** (same bytes, new mtime) |
| Scan, before rev 31 (uses that snapshot for a non-open animated physics scene) | nothing | **rewrites the current frame** |
| CLI scan before rev 31 | nothing | **rewrites the current frame** |
| Render-time check | nothing | nothing |
| Batch scan of the folder (opens every file) | deletes frames 2–20 | same |
| `libraries.write` of a scene made with `bpy.data.scenes.new` (± an extra view layer) | works | **crashes Blender** (Linux SIGSEGV, Windows 0xC0000005) |
| …after `view_layer.update()`, or a scene made by the UI operators | works | works |
| Save in copy mode of every one of those scenes | works | works |

**Fixes:**
1. **PHYS-04a (`scene_eval.evaluate`).** On a Blender not in `SAVE_COPY_SAFE` (measured safe: 4.2, 4.5, 5.0), a session with an unbaked disk cache gets **no snapshot**, so nothing in the project is written. Its non-open objects stay Couldn't verify, with the reason (bake the caches or turn off Disk Cache). Unbaked disk caches covered: particles, cloth, soft body, dynamic paint, and unbaked fluid domains (fluid is included without being measured).
2. **RPF-17.**
   - It uses the same save-copy as PHYS-04a, with the same guard. `libraries.write` is gone from the code; a test row scans the source for it.
   - The original crash fixture (a scene made with `bpy.data.scenes.new` in the live session) now renders, and the session survives.
   - The rev 30 Windows 5.2.3 crash is re-tested with its **original** GPU-compositor fixture. The test render must agree with a plain render of the same file, so a crash is shown to be the scene's, not the copy's.
3. **SEC-01.**
   - The test-render child starts with `-Y` right before the file. The file's text blocks and Python drivers don't run, even with auto-run on in the preferences.
   - The result says when Blender blocked scripts, because such a frame may differ from a real render.
   - The regression runs **without** `--factory-startup` (which ignores preferences and had hidden the problem), with auto-run ON and a no-`-Y` positive control.
4. **F12 and profiles.** `profiles.apply(..., at_render=True)` applies only escalations. A render is happening, so neither "not part of this workflow" nor "this machine only" holds. An exhaustive test over every profile × check × status shows nothing is lowered at render time. The rev 30 test that asserted the opposite was replaced.

**Open: AUDIT-01.** A batch scan triggers Blender's open-time reset in every file it scans. `batch.py` is frozen under AUTO-05, so this is recorded as a tripwire, not fixed. It needs an owner decision.
