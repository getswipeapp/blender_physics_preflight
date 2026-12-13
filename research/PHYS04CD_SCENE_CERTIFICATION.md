# PHYS-04c/d (structured scene attribution, multi-scene CLI certification) and RPF-19 particles

Rev 22, 2026-12-13, branch `rpf-table-stakes`. These are certification-layer changes:
the next frozen candidate needs independent review of them (§2.2.6).

## RPF-19: particles, viewport vs render (#33)

Each rule was proved with real Cycles renders. `particle_render_tests` (13) re-proves
them on every CI job.

| Setting | Real render | Failsafe |
|---|---|---|
| Render As **None**, viewport Display As Path | No particles render | WARNING: displayed but won't render |
| Render As None, Display As Rendered | Nothing in either | Not flagged |
| Viewport Display As **None** | Every particle still renders (same as baseline) | WARNING: hidden but WILL render |
| Viewport display amount **10%** | The render still has **100%** (same as baseline) | Not flagged (ordinary level of detail) |
| Children: viewport 1, render 12 vs the reverse | The render uses its **own** count | Flagged only when the render has FEWER than the viewport shows |
| **Show Emitter** off for render | The emitter mesh doesn't render | WARNING: emitter shows but won't render |

A particle modifier that is off for render is reported once, as a modifier.

## PHYS-04d: JSON report schema 2

The JSON report schema moves from 1 to 2:

- **`scan_scope`**: `{"scenes": [{"name", "open", "role", "view_layers"}]}`, in scan order, with the open scene first.
- **Per finding**:
  - `scenes`: every scanned scene the finding was found in, in scan order;
  - `scene`: that scene's name when there is exactly one, otherwise null (shared by several scenes, or file-wide).
- The human-readable `Scene 'X': ` message prefix is kept.
- Everything schema 1 had is unchanged; consumers must check `schema`.
- The text and HTML reports gain a **Findings by scene** section for multi-scene files.

### The gate (`tests/gate_check.py`)

**Closed key sets.** Schema 1 and 2 each have their own closed key sets. A v1 report
may not carry a v2 key, and a v2 report must carry every v2 key.

**Schema-2 rules (`_v2_problems`):**
- `scan_scope` is closed;
- names are unique;
- exactly one open scene, listed first;
- roles are known;
- each finding's scenes are a non-empty, duplicate-free subset of the scope, in scan order;
- `scene` agrees with `scenes`;
- a one-scene scope attributes every finding to that scene;
- a finding from only some scenes carries the matching prefix.

**Pinning.** Certification passes `report_schema=REPORT_SCHEMA` (2), so a report
downgraded to v1 to shed its scene fields is rejected.

## PHYS-04c: scene-aware certification evidence

### Recorder (`certification/ci/win_acceptance.py`, envelope schema 2)

- Each check invocation is recorded under its scene.
- Each scene's **final** results come from `run_scene_checks`: after the PHYS-04a guard, before any prefix.
- The flat `findings` evidence is the engine's merge of them.
- The flat `invoked` evidence is the per-scene invocations in scan order.

### Gate

- Envelope schema 2 has its own closed key set, with a closed `scenes` record.
- **Every scene invoked every check exactly once.** A one-scene scan also keeps the original flat proof, so every existing R23/R41/R46 tamper test still targets the same rule.
- The flat invocations must equal the per-scene ones.
- The flat findings must equal the gate's **independent recomputation** of the merge (`_merge_scene_rows`, proven identical to the engine's merge on real results).
- The report's `scan_scope` must name exactly the recorded scenes, in order.
- Each report finding's (status, object, message, hint, scenes) must match.
- Certification passes `scene_evidence=True`.

### Evidence

**Acceptance (144):** an honest multi-scene CLI scan is **certified**. Each of these is
**rejected** for the intended rule:

- a scene dropped from the scope;
- a finding moved from SimB to the open scene, with its fields and prefix kept consistent;
- a stripped prefix;
- a finding forged as all-scene.

**Reverse run:** the old flat recorder rejects an honest multi-scene scan ("invoked more
than once"), so multi-scene scans failed closed before this change.

**Suite:**
- `phys04d_tests` (10): single-scene, one-scene, merged and file-wide attribution; text/HTML grouping; 11 gate tamper classes; v1 still valid on its own keys; the schema pin.
- `phys04c_tests` (4): gate merge = engine merge on real per-scene results; per-scene invocation, completeness and closed-key rejections; the certification run's pins.

**CI on `ebb820a`:** 1301/1301 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance **144/144**, with the multi-scene certification, on all three OS; real batch proof PASS on all three. Runs `49142181140` (macOS/Linux) and `49142183192` (Windows, temp branch `r9-win-ci`, deleted). The interim commit `49fdd9d` (RPF-19 and PHYS-04d) was also green on all 12 (runs `49141520136` / `49141522504`).
