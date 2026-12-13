# Foundations: PHYS-04 (whole-file scan) and QA-03 (macOS + Linux CI)

Owner approval 2026-12-13: "proceed with foundations (QA-03 and PHYS-04)". Work is on
branch `foundations-qa03-phys04`, cut from `dd79be8`. The AUTO-05 candidate `0493082`
stays frozen on `failsafe-expanded-hardening` for its independent review. This branch
does not touch `failsafe/batch.py`.

## PHYS-04: every scene and every render view layer

### The defect it closes

Before PHYS-04, every check read `context.scene` only. A `.blend` often keeps its
simulation in a different scene from the one that is open:
- a separate "Sim" scene;
- a background set;
- a scene feeding the compositor through a Render Layers node.

A broken simulation there was invisible, so a broken file could be reported clean.
The render-time check had the same gap.

Recorded reverse run (old engine from `dd79be8`, new tests, Blender 5.2.3, macOS):

| Situation | Old engine | New engine |
|---|---|---|
| Disabled Rigid Body World in a non-open scene (#6) | no result (N/A) | FAIL |
| Negative-scale cloth in a non-open scene (#8) | no result | FAIL |
| `cli --json` on that file | exit 2 (unverified) | exit 1 (blocking) |
| Render check, broken sim in the background set | 0 fails | 2 fails |
| Collider excluded from the open view layer, included in a second render layer | read as base mesh (6 faces) | read from the layer that has it (96 faces) |

### Design

- **Scope.** `engine.scan_targets(context)` lists every scene of the file, open scene first. Each scene's render view layers come with it (every layer with "Use for Rendering" on). A scene whose layers are all off still has its primary layer scanned, so nothing is skipped silently.
- **One context per scene.** `run_all` runs every check once per scene through a `ScanContext`.
  - The open scene keeps the caller's context and depsgraph, exactly as before.
  - Other scenes get a depsgraph built lazily through `temp_override(scene=…, view_layer=…)`. The open scene does not change, and the file is not marked dirty (a regression checks both).
- **Per-object view layer.** `ScanContext.depsgraph_for(obj)` reads an object from a render view layer it is actually evaluated in. Checks #3, #4 and #5 (the ones that read evaluated geometry) use it. Before, an object in a collection excluded from the open layer was read as its un-modified base mesh.
- **Attribution and merging.**
  - A finding carries `Result.scene` and, when the file has more than one scanned scene, a `Scene 'Name': ` prefix on its message.
  - A finding identical in several scenes (an object linked into both, a file-wide cache folder) is reported once and names every scene it came from.
  - A finding present in every scanned scene is file-wide and carries no prefix.
  - A single-scene file's report is byte-for-byte unchanged.
- **Render-time check.** `engine.render_dependency_scenes(scene)` returns:
  - the rendered scene;
  - its background-set chain;
  - every scene a compositor Render Layers node reads (Blender 5.x `compositing_node_group`, or `node_tree` on 4.x).

  `handlers.run_render_check` checks all of them.
- **Cache inventory.** `cache_inspect.enumerate_all_caches` spans every scene. A cache carried into several scenes is counted once, so no bytes are double-counted. The report's `cache_disk_usage` and the independent `cache_usage_evidence` use the same function, so R36-1 anchoring still holds (a regression checks it).
- **Report scope line.** Text and HTML reports state what was scanned, for example `Scanned 2 scene(s): Scene (open) [ViewLayer]; SimScene [ViewLayer]`. They omit it for a single-scene, single-layer file.
- **GUI.** The Scan operator scans the whole file. The Select and Physics buttons on a finding from another scene name that scene. They do not switch the open scene for the user.
- **JSON schema: unchanged.** The certified closed key sets (`_REPORT_KEYS`, `_CHECK_KEYS`, finding = `{status, object, message, hint}`) are kept, and a regression guards them. The scene travels in the message text.

### Regressions: `multi_scene_tests` (25; suite 1097 → 1122)

Behaviour:
- A FAIL and a WARNING found only in a non-open scene.
- Scene attribution.
- CLI exit 1 from a non-open scene.
- The text report's scope line.
- Shared-object merging.
- View-layer depsgraph selection.
- A scene with no render-enabled layers is still scanned.
- The background set and the compositor source are render dependencies.
- A check raising in a non-open scene stays a gate-detectable internal-error UNKNOWN.
- The cache inventory spans scenes, and a shared cache is counted once.
- A whole-file scan leaves a freshly opened file clean.
- Select messages name the object's scene.

Guards:
- The JSON key sets are unchanged.
- An empty extra scene adds no finding.
- A single-scene file gets no prefix.
- Without a dependency, the render check has no #6 fail.
- Report and evidence `cache_disk_usage` are equal.

### Known limits (recorded, not hidden)

1. **Batch child cache inventory.** The isolated batch worker (`failsafe/batch.py`) still builds its per-file `cache_disk_usage` from the open scene only. The worker's *checks* already scan every scene through `run_all`. `batch.py` is under the frozen AUTO-05 review and is deliberately not touched here. Fix it once that review closes.
2. **No structured scene field in JSON.** A machine reader gets the scene from the message prefix only. A structured `scene` field needs a report-schema bump *and* a change to the certification gate's closed key sets. That reopens the gate area, so it is left as a separate, deliberate decision.
3. **Certification of multi-scene CLI scans.** The acceptance recorder stores each check's raw return before the scene prefix is added, and it keeps only the last call per check. For a multi-scene file the recorded evidence therefore differs from the report, and the gate would *reject* such a scan (fail-closed). It cannot certify one falsely. This is by construction and untested; no acceptance fixture is multi-scene. A scene-aware recorder is needed before multi-scene scans can be certified.
4. **Transforms in non-open scenes.** Checks read `matrix_world` and scale from the original object. For a scene that is not open, these are the values saved in the file; Blender only writes evaluated transforms back for the open depsgraph. Animated or driven transforms in another scene can therefore be stale.
5. **New view-layer hazard identified, not yet a check.** A collider excluded from the *render* view layer is not a collider when that layer renders. Cloth then falls through it in the render but not in the viewport. This belongs to RPF-19 / PHYS-05, which can now use `depsgraph_for` and `scan_targets`.

### Certification scope (§2.2.6)

This change touches the scan driver and the code it feeds:
- `failsafe/engine.py`, `report.py`, `cli.py`, `handlers.py`, `operators.py`, `cache_inspect.py` and `checks_setup.py`;
- tests in `tests/run_tests.py`.

That reopens the scan and report path for review.

Unchanged and byte-identical to `d232345`:
- `tests/gate_check.py`, `tests/capture_raw.py` and `tests/locale_cli.py`;
- `certification/ci/win_acceptance.py`;
- `.github/workflows/windows-cert.yml`;
- `failsafe/batch.py` (as on the AUTO-05 candidate).

The acceptance run (138 checks, single-scene fixtures) re-proves on all platforms that report-to-evidence anchoring is intact.

## QA-03: macOS + Linux CI

`.github/workflows/crossplatform-ci.yml` runs the Windows certification steps on two more platforms:
- **Platforms:** macOS 15 (Apple Silicon, official `macos-arm64.dmg`) and Ubuntu 24.04 (official `linux-x64.tar.xz`).
- **Blender builds:** 4.2.9, 4.5.9, 5.0.1 and 5.2.3.
- **Every build:** the full suite.
- **On 5.2.3 only:** extension build and install, functional acceptance, and the real multi-process batch proof.
- **Capture and verdict:** every log goes through the raw-byte `capture_raw.py`, and the verdict comes from `gate_check.py`. The exit code is never trusted.

Linux setup:
- installs Blender's runtime libraries;
- generates an ISO-8859-1 locale, because the locale regressions *require* a non-UTF-8 child and would otherwise fail their precondition.

The workflow runs on push to `foundations-**` and on demand. `windows-cert.yml` stays the unchanged Windows authority. The R54 PowerShell capture regression is Windows-specific and stays there.

The repository is public, so GitHub-hosted runners for it are free; no spend.

## CI evidence

| Run | Platform | Tree | Result |
|---|---|---|---|
| `49073095841` | macOS arm64 + Linux x64 | `cb8e682` | 8/8 jobs: suite **1122/1122, GATE PASS** on 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3 on both; acceptance **138/138** and real batch proof **PASS** on 5.2.3 on both |
| `49072900535` | Windows x64 (`windows-cert.yml`, temp branch `f1-win-ci`, deleted) | `failsafe/`, `tests/`, `certification/` trees identical to `cb8e682`; only the temporary push-trigger line differs | 4/4 jobs: suite **1122/1122, GATE PASS** on all four; acceptance **138/138**; real batch proof PASS; R54 capture regression PASS |

Earlier rounds, recorded for honesty:
- **`49072675894` / `49072682949`, on `e30789e`:** 9 of 12 jobs failed on one new regression only (1121/1122). It required the just-opened file to be clean, but Blender 4.2.9 / 4.5.9 / 5.0.1 flag a just-opened file dirty. The test now requires the scan to change *nothing*: dirty flag, open scene, view layer, frame, and the scene, object and mesh inventories. Every 5.2.3 job had already passed on all three platforms.
- **`49072896817`, on `9151a11`:** 7 of 8 passed. Linux 4.5.9 never ran any tests: `download.blender.org` returned HTTP 403 on the download. The download now retries on any error.

Local, Blender 5.2.3 (macOS): suite 1122/1122, GATE PASS. Reverse run of the new group on the `dd79be8` engine: see the table above.
