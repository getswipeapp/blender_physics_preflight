# Fluid (Mantaflow) & Geometry Nodes disk-cache layouts

Research for the next #27 sub-increment: extend baselined per-frame SHA-256 hash
verification from point caches (`.bphys`) to Fluid and Geometry Nodes disk caches.

**Method:** real headless bakes on Blender 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3 (probe
`scratchpad/probe_fluid_gn.py`), inspecting the actual files on disk. Read-only
study; nothing here ships yet.

## Fluid (Mantaflow)

A fluid **domain** writes to `domain_settings.cache_directory` (its OWN absolute or
`//`-relative path — NOT the `blendcache_<file>` point-cache folder). The cache is
split into **per-stage subdirectories**, each holding **one file per frame**:

| Subdir       | Filename pattern            | When present                      | Format (default)          |
|--------------|-----------------------------|-----------------------------------|---------------------------|
| `config/`    | `config_%04d.uni`           | always (on any bake)              | `.uni`, gzip (magic 1f8b) |
| `data/`      | `fluid_data_%04d.vdb`       | always (data bake)                | OpenVDB (magic `20 42 44 56`) |
| `noise/`     | `fluid_noise_%04d.vdb`      | `use_noise` + noise bake          | OpenVDB                   |
| `mesh/`      | `fluid_mesh_%04d.bobj.gz` / `.obj` | `use_mesh` + mesh bake     | BOBJECT / OBJECT          |
| `particles/` | `fluid_particles_%04d.vdb`  | any `use_*_particles` + particle bake | OpenVDB (or UNI)      |
| `guiding/`   | `fluid_guiding_%04d.vdb`    | `use_guide`                       | OpenVDB                   |

Confirmed identical naming on 4.5.9 / 5.0.1 / 5.2.3. (4.2.9 shares the Mantaflow
scheme; my probe's headless `fluid.bake_data()` tripped a `ViewLayer.update()`
SystemError — a headless-context quirk of the probe, not the on-disk format.)

Key facts that shape verification:
- **Frame numbers are 4-digit zero-padded** (`_0001`) — DIFFERENT from `.bphys`'s
  6-digit `_000001_00`. A fluid enumerator needs its own filename builder.
- **The required frame range is the domain's own** `cache_frame_start ..
  cache_frame_end` (default **1..250**), INDEPENDENT of the scene frame range. Do
  not use the scene range (a trap: we'd miss or over-count frames).
- **Which stages exist on disk depends on which bake steps ran AND the stage
  flags.** `config` and `data` are the baseline; `noise`/`mesh`/`particles`/
  `guiding` appear only when their flag is on and that stage was baked. A stage
  flag that is ON but whose files are absent = an incomplete/!baked stage →
  "Couldn't verify" that stage, never a false PASS.
- **Formats are now matched to the domain's configured setting (R9-1, 2026-11-21).**
  Established by real bakes (5.2.3): the `cache_data_format` setter accepts only
  `UNI`/`OPENVDB` (RAW is rejected — the `enum_items` introspection misleadingly lists
  `['UNI','OPENVDB','RAW']` for every `cache_*_format` prop, but the real accepted values
  differ per prop). OPENVDB data → `fluid_data_NNNN.vdb`; a UNI *liquid* data cache writes
  `pVel_NNNN.uni` and particle siblings — NOT `fluid_data_*.uni`. Mesh: `BOBJECT` →
  `.bobj.gz`, `OBJECT` → `.obj`. `cache_data_format`/`cache_mesh_format` exist on all four
  versions (default OPENVDB/BOBJECT). So `_fluid_component_re(stage, ds)` now builds the
  pattern from the configured format (`_FLUID_VOL_FMT_EXT`/`_FLUID_MESH_FMT_EXT`), falling
  back to the format-agnostic union when a format value is missing/unrecognised (never
  over-reject). A wrong-format file (a renamed `.vdb`→`.uni` on an OpenVDB domain) can no
  longer be counted as the required frame.
- **Formats vary** (`.vdb`, `.uni`, `.bobj.gz`). Hashing is format-agnostic (we
  SHA-256 the bytes), so this doesn't block change-detection — but the enumerator
  must read `cache_*_format` to build the right extension per stage, or just glob
  the stage subdir by frame number.
- **"Replay" cache type** (`cache_type == 'REPLAY'`) is a playback cache, not a
  bake — treat like the existing Fluid "Replay" rule: WARNING/NA, never PASS.

Proposed identity scheme (relocation-stable, mirrors the point-cache one):
`Scene::Owner::Fluid::<modifier_name>/<stage>` — one sim-verify entry per stage so
a changed noise stage is distinct from a changed data stage.

## Geometry Nodes simulation zones

- The GN modifier's bake **defaults to `bake_target == 'PACKED'`** (4.5/5.0/5.2) —
  packed INTO the `.blend`, leaving NO on-disk trace. This is exactly the case
  Failsafe already reports as **"Couldn't verify"** for GN packed bakes (#17/#19),
  and it is the common default. Nothing on disk to hash → stays "Couldn't verify".
- A **DISK** bake (`bake_target='DISK'`, `bake_directory=<dir>`) writes, per bake:
  `<bake_directory>/<bake_id>/meta/%05d_%05d.json` (+ a `blobs/` dir for large
  attribute data; a trivial passthrough sim stored everything inline in the JSON,
  so no `blobs/` appeared). **Frame numbers are 5-digit** (`00001_00000.json` =
  `<frame:05d>_<subframe:05d>`), and `<bake_id>` is a per-bake integer folder.
  JSON magic `7b 22 76 65 72 73 69...` = `{"versio…`.
- 4.2.9's modifier API has **no `bake_target`** attribute — because **packed
  storage for simulation zones did not exist until Blender 4.3**. On 4.2 a GN sim
  bake is therefore **always written to disk**, driven by `mod.bake_directory`
  alone (the attribute exists on 4.2). Verified by real 4.2.9 bakes (probe
  `scratchpad/probe_gn_v3.py`): setting `mod.bake_directory = "//pbake"` and baking
  writes `//pbake/<bake_id>/meta/NNNNN_IIIII.json` + `blobs/NNNNN_IIIII.blob` —
  **byte-for-byte the same layout as 4.5/5.0/5.2**. So GN disk hashing applies on
  all four versions; it is NOT 4.2-excluded (review B2, 2026-11-20).

Implication: GN disk-cache hashing is lower priority than fluid (packed is the
default and already handled). When we do it, enumerate `<bake_dir>/<id>/meta/*.json`
(and `blobs/*`) as the per-frame files; a packed target stays "Couldn't verify".

## Blender 4.2 bake: the "gap" was a probe artifact (RESOLVED)

The first standalone probe's headless `fluid.bake_data()` failed on 4.2.9 with a
`Scene.frame_set()` SystemError. Investigating: that failure came from the probe's
own setup (a GAS domain with an explicit `scene.frame_set(1)` before baking), NOT
from Mantaflow baking per se. The project's real fixture (`fixtures._make_fluid_blend`
— a LIQUID domain, `bpy.ops.fluid.bake_all()` with a `selected_objects` override)
**bakes successfully headless on 4.2.9** (verified: config/data/mesh = 4/4/4 files,
identical to 5.2.3). The certified four-version matrix exercises real fluid bakes on
4.2 via the "HS fluid" tests. So fluid verification is tested on genuine 4.2 bakes,
not extrapolated from newer versions.

## SHIPPED (2026-11-18): fluid cache hash coverage

`cache_inspect.iter_fluid_cache_files` yields one record per domain STAGE (config,
data, and each enabled optional stage), discovering the actual files by the
verified per-stage filename patterns (`_FLUID_COMPONENT_RE`) rather than assuming
extensions. `iter_hashable_cache_files` chains point caches + fluid so capture and
verify share one source. Each manifest frame now also stores its frame NUMBER
(fluid filenames lack the point-cache `_NNNNNN_II` token). All B1–B7 protections
apply unchanged (per-stage independence, S_BAD_REF, missing/uncovered floors,
honest "unchanged ≠ valid"). Tested on real bakes across all four versions
(`hash_fluid_tests`): unchanged→PASS, changed-data→CHANGED (siblings PASS), deleted
mesh frame→blocking, relocation→unchanged, corrupted digest→BAD_REF, phantom
ref→missing+floor, cancellation→writes nothing.

### Fluid review round 2 (2026-11-19) — B1/B2/M1, certified 4 versions

- **B1 — a configured stage with no files AND no baseline was silently skipped.**
  The verify loop's `saved is None and not cur` short-circuit `continue`'d, so an
  enabled-but-unbaked, never-baselined stage vanished from the report and the
  remaining stages could read as a complete verification. Now it reports
  `S_INCOMPLETE_REF` (every required frame uncovered → "Couldn't verify", never a
  PASS, and `verify_floor` floors the exit).
- **B2 — a fluid regression assertion contained `or True`** (always passed). Replaced
  with discriminating per-stage checks: the changed `data` stage finding is WARNING
  (never PASS) AND the `config` stage finding is still PASS (independence proven).
- **M1 — a FLUID-ONLY scene didn't show the #27 guidance.** `_has_disk_point_caches`
  only counted point caches, so on a scene with only a fluid bake the quick scan
  stayed silent instead of saying "hasn't been run / click Verify Cache Hashes".
  Renamed to `_has_hashable_disk_caches` (point OR non-replay fluid disk cache).

## SHIPPED (2026-11-19): Geometry Nodes disk-bake hash coverage

`cache_inspect.iter_gn_cache_files` yields, per GN **disk** bake, a `meta` record
(the `<frame>_<idx>.json` files, frame-indexed) and — only when the bake wrote blob
data — a `blobs` record (content files, `required=[]`). Added to
`iter_hashable_cache_files` and `_has_hashable_disk_caches`. Reuses the verified
`inspect_gn_bakes` logic (`_resolve_gn_target`, `bake_id`, the `<id>/meta/` +
`<id>/blobs/` layout).

Version handling (real bakes on all four):
- **PACKED (4.3+ default)** is NEVER hashed (no disk files) — it stays the existing
  honest "Couldn't verify"; a test asserts `iter_gn_cache_files` yields nothing for
  a packed bake, so packed is never mistaken for a missing disk cache.
- **4.5 / 5.0 / 5.2** expose `modifier.bake_target`; a DISK bake is detected
  (`_resolve_gn_target` follows INHERIT) and its meta/blobs are hashed.
- **4.2** has NO `modifier.bake_target` and no packed storage, so a sim bake is
  always disk and is hashed here like any other version (not excluded).

Gotcha found and handled: a simulation-zone bake item reports `bake_mode='STILL'`
with `frame_end=100` — those fields describe *Bake nodes*, not sim zones (the zone
bakes the scene range). So `_gn_bake_range` can't give the expected set for a sim
zone. #27 therefore uses the **contiguous span** of the frames present on disk as
the meta record's `required` (a sim bake runs contiguously from its start, so a
hole inside that span is a genuine missing frame); coverage beyond the observed
span stays #19/#20's job.

### GN review round 2 (2026-11-20) — B1/B2/M1, certified 4 versions

- **B1 — incomplete coverage could read as a clean PASS.** `required` was set to
  the frames *present on disk*, so a frame missing before baseline capture was
  simply never expected → an unqualified PASS. Fixed two ways: (1) `required` is now
  the **contiguous span** `min(present)..max(present)`, so an interior hole
  (frames 1,2,4 with 3 gone) is uncovered → `S_INCOMPLETE_REF` → "Couldn't verify"
  and floors a requested verify; (2) a disk bake with an **empty/missing meta
  directory** (or an unresolved directory) is no longer silently dropped — it is
  yielded with no coverage so a verify can't read clean.
- **B2 — Blender 4.2 disk bakes were wrongly excluded.** The code required
  `_resolve_gn_target == "DISK"`, which is never true on 4.2 (no `bake_target`), so
  all 4.2 GN hashing was disabled. Packed storage is a 4.3+ feature, so on 4.2 a sim
  bake is always disk. New `_gn_disk_status()` returns `'disk'` when no
  `bake_target` exists, so 4.2 disk bakes are detected and hashed (identical layout,
  verified by real 4.2 bakes).
- **M1 — real blob dependencies.** The old blob test injected a fabricated file.
  The fixture now bakes a **moving** sim (Set Position offset in the zone) so Blender
  writes genuine `blobs/NNNNN_IIIII.blob`. Real bakes reveal a dependency: the
  **first frame's blob holds the static topology/UVs** and every later frame's meta
  references it. #27 now derives the blob record from the **blob names the present
  meta actually reference** (`_gn_referenced_blob_names`), so deleting the shared
  first-frame blob surfaces as a missing dependency (floor), not a silent pass.

Tests (`hash_gn_tests`, real bakes, all four versions incl. 4.2): packed→not hashed
(where packable), disk bake produced, meta+blob records enumerated, unchanged→PASS,
changed meta→CHANGED, deleted meta frame→missing+floor, interior hole before
baseline→INCOMPLETE_REF (#27 UNKNOWN)+floor, empty meta dir→still enumerated,
changed real blob→CHANGED, missing first-frame dependency blob→missing+floor,
relocation→unchanged, cancellation→writes nothing.

### GN review round 3 (2026-11-20) — B3/B4, certified 4 versions

Two remaining coverage blockers after round 2, both about COMPLETENESS of
verification (not the SHA-256 maths):

- **B4 — a reliable expected frame range (head/tail completeness).** Round 2 used
  the **contiguous present span** `min(present)..max(present)`, which cannot see a
  first or last frame that was already absent when the baseline was captured (only
  3..6 present → span 3..6 → clean). **Research result (real bakes, all four
  versions):** the sim-zone range IS reliably recoverable — it is the **custom
  simulation frame range** when `use_custom_simulation_frame_range` is set, else the
  **scene frame range** (scene (3,8) baked frames 3..8; custom (2,4) baked 2..4). The
  misleading field is only `bake_mode`/`frame_end` (reports `STILL`/100 for a sim
  zone). The bake item's **`node.bl_idname`** reliably says which kind it is
  (`GeometryNodeSimulationOutput` vs `GeometryNodeBake`), so `_gn_expected_range()`
  honours `bake_mode` only for a real Bake node and uses custom-or-scene range for a
  sim zone. #27's `required` is now that range, so a missing HEAD or TAIL frame is
  uncovered → `S_INCOMPLETE_REF` → UNKNOWN + floor. `inspect_gn_bakes` (#19/#20) uses
  the same helper, so the structural checks no longer rely on the unreliable fields.
  When the range genuinely can't be established (an unknown future bake-node kind),
  it falls back to the present span and does not imply head/tail coverage.
- **B3 — blob identity collision.** Round 2 reduced required blob coverage to the
  bare **frame number** (`req_blobs.add(frame)`), so two blobs sharing a frame
  (`00001_00000.blob` + `00001_00001.blob`) collapsed to one; a sibling absent before
  baseline could hide behind a present same-frame blob and read as PASS. **Real bakes
  (all four versions) write exactly one blob per frame (index 0)** — every attribute
  is packed into it at byte offsets — but the filename scheme `(<frame>_<index>)`
  ALLOWS siblings, so coverage must be per exact file. `_gn_blob_coverage_key(frame,
  index)` now encodes the pair into one int (index 0 → the plain frame for natural
  display; index > 0 → a distinct key above the Blender frame ceiling), and `required`
  holds those keys. An adversarial fixture (a real bake whose first meta is edited to
  reference an absent `_00001` sibling) proves it: the present `_00000` blob matches,
  yet the absent sibling stays uncovered → `INCOMPLETE_REF` → floor.

### GN review round 3 CORRECTION (2026-11-20, re-review) — B4a/B3/paths, certified 4 versions

The re-review of the above found the round-3 fix incomplete. Verified every claim
with REAL bakes on all four versions before changing code:

- **B4a — scene-wide custom simulation range was ignored.** Blender ALSO has a
  **scene-level** `scene.use_custom_simulation_range` (+ `simulation_frame_start` /
  `simulation_frame_end`) that OVERRIDES the scene frame range for sim zones.
  **Verified real bake:** scene range 1–6 + scene sim range 1–8 → disk frames **1–8**
  (on 4.2/4.5/5.0/5.2). The old helper used only the scene range, so a tail frame
  beyond it (frame 8) could be deleted before baseline and still read PASS. Fixed
  precedence (`_scene_sim_range` + `_gn_expected_range`): **per-bake custom sim range >
  scene-wide custom sim range > scene range** (precedence also verified: per-bake 3–5
  wins over scene-sim 2–9 → frames 3–5). Discriminating test deletes frame 8.
- **B3 — the packed-int key still collided at frame 0.** `frame*10⁷+idx` mapped
  `00000_00001.blob` (0·10⁷+1 = 1) and `00001_00000.blob` (1) to the SAME key, so a
  present frame-1 blob could cover an absent frame-0 sibling. Replaced the int key with
  the blob's **exact filename STEM** (`"00000_00001"`) — a real per-file identity that
  can never collide, is JSON-safe, sorts stably, and displays meaningfully.
  `_frame_num` passes a str identity through for set-membership coverage. Discriminating
  test: inject an absent `00000_00001.blob` reference while `00001_00000.blob` is
  present → the sibling stays uncovered (`['00000_00001']`), present blob matched.
- **Bake nodes vs sim zones.** A STILL Bake node stores the **current frame at bake
  time**, NOT `frame_start` (verified: current 7, `frame_start` stayed 1), and it isn't
  in any readable property. So #27 now hashes **simulation zones only**; Bake nodes are
  skipped (never a false PASS) and surfaced by structural #17/#19. `_gn_expected_range`
  returns None for a STILL bake node and for unknown kinds.
- **Custom bake path layout.** A per-bake `use_custom_path` + `directory` writes files
  **directly** under it (`<dir>/meta`, NO `<bake_id>` subfolder — verified real bake);
  only the shared modifier `bake_directory` uses `<bake_dir>/<bake_id>/`. Both the
  hashing path and `inspect_gn_bakes` now resolve via `_gn_bake_cache_dir`, so a
  custom-path cache is read in the right place (was read as empty → false UNKNOWN).
  Discriminating test: a full custom-path bake verifies UNCHANGED → #27 PASS.

All four versions: 537 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

### GN review round 4 (2026-11-20, re-review of b6d9731) — R4-1 + hardening, certified 4 versions

Re-review confirmed B3/B4a/custom-path/bake-node closed and found one more coverage
path plus two hardening items:

- **R4-1 — JSON-escaped blob reference could be missed.** `_gn_referenced_blob_names`
  regexed the RAW meta text for `(\d{5,}_\d+)\.blob`. A reference written with a JSON
  Unicode escape (`"00004_00000.blob"`, which **decodes** to `00004_00000.blob`)
  would not match the literal `.blob`, so an absent escaped dependency could be dropped
  from the required set → false PASS. Real Blender writes literal `.blob` (verified), so
  this is adversarial/hand-edited metadata, but the fix is strictly safer: **parse the
  meta as JSON and read blob names from the DECODED string values** (blob refs live in
  `...data.name` fields — confirmed by a real meta dump), with a raw-text fallback only
  when the JSON won't parse (and the meta is separately flagged unreadable). Discriminating
  test injects an absent blob ref via `.` → enumerated → uncovered → UNKNOWN + floor.
- **Hardening — no optimistic present-span fallback.** When a sim zone's expected range
  can't be established (None, or an inverted custom range start>end), the enumerator no
  longer falls back to `min(present)..max(present)` (which could hide a head/tail gap);
  it yields NO coverage → "Couldn't verify", never a clean pass.
- **Hardening — custom-path test fails, not skips.** The custom-path capability exists on
  all four certified versions, so a bake producing no files is now a cert FAILURE, not a
  vacuous skip.

All four versions: 543 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## History

1. `cache_inspect.iter_fluid_cache_files(scenes)` → one record per domain stage,
   with the stage's present files `(frame, abspath)` and `required` = domain
   cache range. Honest flags: stage-on-but-absent → uncovered/incomplete.
2. Fold fluid records into `cachehash.capture` / `verify` alongside point caches
   (shared SimVerify contract; same honest states, incl. S_INCOMPLETE_REF for a
   stage flag that's on but unbaked).
3. Explicit "unsupported"/"packed"/"replay" → UNKNOWN, never PASS.
4. Fixtures: a baked fluid domain (data+noise), corruption, a missing stage frame,
   multi-scene, relocation, cancellation. Then the four-version matrix + Windows CI.
5. GN disk bakes as a following step (packed stays "Couldn't verify").

## Round-10 fluid filename facts (verified on REAL bakes, 4.2.9 + 5.2.3)

Established by headless bakes (scratch probes probe_r10*.py) BEFORE coding, to fix
reviews R10-1 (mesh ext) and R10-2 (UNI data scheme) and the format hardening:

- **data OPENVDB** → one packed `fluid_data_NNNN.vdb` per frame.
- **data UNI** → SEVERAL per-grid files, NEVER `fluid_data_*.uni`:
  - LIQUID: `pVel_NNNN.uni`, `pp_NNNN.uni`, `vel_NNNN.uni`
  - GAS:    `density_NNNN.uni`, `flame_NNNN.uni`, `heat_NNNN.uni`, `shadow_NNNN.uni`, `vel_NNNN.uni`
  (the `cache_data_format` setter accepts only UNI / OPENVDB — RAW is rejected.)
- **mesh BOBJECT** → `fluid_mesh_NNNN.bobj.gz` ONLY (bare `.bobj` is never written).
- **mesh OBJECT**  → `fluid_mesh_NNNN.obj`. The mesh-format enum is only
  ('BOBJECT','OBJECT') — **STL is not a valid fluid mesh format** (setter rejects it).
- **noise** → ALWAYS `fluid_noise_NNNN.vdb`. `cache_noise_format` can be SET to UNI
  but DOES NOT change the files on disk (still VDB). So noise is format-independent.
- **particles** → ALWAYS `fluid_particles_NNNN.vdb`. `cache_particle_format`'s enum
  is only ('UNI',), it DEFAULTS TO '' (matches no enum), and it likewise does not
  change the files. So particles is format-independent too.
- **guiding** → packed `fluid_guiding_NNNN.vdb`. **config** → `config_NNNN.uni`.
- All extensions are written LOWER-CASE, deterministically.

Design consequences (cache_inspect._fluid_component_re):
- Only **data** and **mesh** consult a format property; config/noise/particles/guiding
  use FIXED patterns. (Consulting cache_particle_format was wrong — it defaults to ''
  and drove a permissive union fallback: the R10 hardening gap.)
- UNI data matches a bare Mantaflow grid name and EXCLUDES the reserved
  `fluid_<stage>_` prefixes, so a planted `fluid_data_NNNN.uni` (a renamed OpenVDB
  frame) can never count as UNI data coverage (R10-2).
- Patterns are now CASE-SENSITIVE (dropped re.IGNORECASE): an upper-case `.VDB` on a
  case-sensitive filesystem is not a real bake output and must not be counted.
- An UNRECOGNISED format value → NO matcher (matches nothing) → required frames read
  as uncovered → UNKNOWN, never a permissive guess (UNKNOWN-over-false-PASS).

All four versions after the fix: 636 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round-11 UNI data per-grid coverage (verified on REAL bakes, all four versions)

UNI data is MULTI-FILE: each frame is SEVERAL per-grid `.uni` files, and WHICH grids a
genuine bake writes is fixed by the domain type. Enumerated on real headless bakes of
4.2.9 / 4.5.9 / 5.0.1 / 5.2.3, IDENTICAL across minimal / secondary-particles / mesh /
smoke / fire configs:

- **LIQUID** data grids = `pVel_NNNN.uni`, `pp_NNNN.uni`, `vel_NNNN.uni` (exactly these
  three in every tested config; secondary particles add a separate `particles/` stage,
  not data grids; `mesh` is its own stage).
- **GAS** data grids = `density_NNNN.uni`, `flame_NNNN.uni`, `heat_NNNN.uni`,
  `shadow_NNNN.uni`, `vel_NNNN.uni` (identical for smoke-only AND fire — the domain
  allocates flame/heat regardless of the flow type).

Design consequence (review R11-1):
- Coverage keyed on the bare integer frame let a surviving sibling grid (pp/vel) — or a
  planted `junk_NNNN.uni` — stand in for a DELETED required grid (pVel) and read as a
  clean PASS. The fix mirrors the GN-blob B3 pattern: a per-`(frame, grid)` string
  coverage token (`"0003/pVel"`) that never collapses.
- `required` for a UNI data stage is the PRODUCT `frames × core-grids` (every core grid
  per frame), so a missing core grid is `uncovered` → `S_INCOMPLETE_REF` → #27 UNKNOWN,
  even though its siblings still match.
- The matcher counts ONLY a KNOWN core grid for the domain type; a foreign name
  (`junk_0003.uni`) is not matched at all, so it can neither cover a required grid nor be
  captured. An uncharacterised domain type → a lone unbaselinable sentinel in `required`
  → UNKNOWN, never an optimistic PASS.
- A genuine untouched UNI bake has every core grid per frame → PASS (control test).

All four versions after the fix: 658 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round-12 UNI data OPTIONAL grids: colored smoke + resumable (verified on REAL bakes, all four versions)

Review R12-1: the R11 per-grid coverage required only the FIXED core grids, and the
matcher's grid-name class `[A-Za-z0-9]*` REJECTED any underscore name. So two kinds of
real grid were invisible to capture AND verification — a deleted one read as a clean PASS:

- **Colored smoke** (a SMOKE flow with a non-default `smoke_color`) writes THREE extra
  data grids every frame: `color_r_NNNN.uni`, `color_g_NNNN.uni`, `color_b_NNNN.uni`.
  Plain smoke and fire-only write NONE of them. Identical on 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3.
- **Resumable cache** (`ds.cache_resumable = True`) writes a larger restart-state family
  every frame: `densityIn, emission, flags, fuel, fuelIn, heatIn, phiIn, phiObs, phiOut,
  react, reactIn, velTmp` (GAS) / `flags, phi, phiIn, phiObs, phiOut, phiParts, phiTmp,
  velTmp` (LIQUID), plus `color_*_in` when also colored. Absent when resumable is off.

Design consequence (config/version-robust, no hardcoded optional-grid whitelist):
- The grid-name regex now allows underscores (`[A-Za-z][A-Za-z0-9_]*`), so color_r /
  color_r_in / densityIn files are captured and hashed. Reserved-prefix masquerades
  (`fluid_<stage>_`) stay rejected by the negative lookahead (R10-2).
- The required set = MANDATORY core (per domain type) UNION the OPTIONAL grids the bake
  ACTUALLY wrote (observed in the data dir, union across frames), each required at EVERY
  frame. Deriving the optional requirement from the bake itself catches a deleted optional
  grid WITHOUT forcing UNKNOWN on a bake that simply has none of them (plain smoke PASSES).
- Color is required as a SET: present any of color_r/g/b and all three are required, so a
  single deleted channel can't hide behind its two siblings.
- The coverage token is still per-(frame, grid) (`0003/color_r`), so a sibling/foreign/
  cross-domain file can only ever cover its OWN identity, never a required grid (R11-1).
- Residual (documented, not a false PASS): deleting an ENTIRE optional family (all of
  color_r/g/b, or all restart grids) across ALL frames BEFORE baseline is indistinguishable
  from a bake that never had it — the mandatory core still verifies. The single-file
  deletion attack (the review's scenario) is caught.

Tests added (real bakes, all four versions): plain-smoke control (#27 PASS, no false
UNKNOWN); untouched colored control (#27 PASS); delete color_r_0003 before baseline →
`0003/color_r` uncovered, siblings matched, #27 UNKNOWN, requested-verify floor 2;
untouched resumable control (#27 PASS); delete one restart grid frame → uncovered → UNKNOWN.

All four versions after the fix: 681 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round-13 UNI data: ENTIRE optional family deleted before baseline (config anchor, all four versions)

Review R13-1: the R12 observed-from-disk union catches a SINGLE deleted optional file
(siblings survive to mark the family present), but deleting an ENTIRE optional family
across ALL frames BEFORE baseline leaves no on-disk evidence, so the union required only
the core grids -> #27 PASS. Fixed by anchoring the required set to DOMAIN CONFIG (which
deleting cache files can't erase), established from real bakes on all four versions:

- **Colour has NO domain-level flag.** The only signal is the FLOW: a SMOKE or BOTH flow
  writes color_r/g/b IFF its `smoke_color` != the default grey `(0.7, 0.7, 0.7)` (ANY
  deviation turns colour on; exactly the default does not — identical on 4.2.9 / 4.5.9 /
  5.0.1 / 5.2.3). `_scene_has_colored_smoke_flow(scene)` reports this SCENE-WIDE: flows
  aren't linked in RNA to a domain, so it can only OVER-report colour (a safe false
  UNKNOWN on a mixed multi-domain scene), NEVER under-report (which would reintroduce the
  false PASS). Colour is required (gas only) as the full {r,g,b} SET whenever the scene
  configures colour — so even all-colour-deleted reads UNKNOWN. Fire-only flows don't
  emit colour, so only SMOKE/BOTH count.
- **Resumable** is a clean per-domain boolean (`ds.cache_resumable`). A genuine resumable
  bake always writes restart-state grids; we DON'T enumerate them (version-fragile).
  Instead, if resumable is on but NO restart grid (observed − core − colour) is on disk,
  the family was wiped -> a lone unbaselinable sentinel `?/resumable-restart-wiped` forces
  UNKNOWN.

False-UNKNOWN guard: a plain bake (no coloured flow, not resumable) expects neither
family, so it still PASSES. Colour is gas-only (never required on a liquid domain). A
genuine colored/resumable bake has the families present -> PASS.

Tests added (real bakes, all four versions): delete ALL color_r/g/b before baseline ->
colour tokens uncovered, #27 UNKNOWN, floor 2; delete the ENTIRE restart family before
baseline -> restart sentinel uncovered, #27 UNKNOWN, floor 2; untouched plain / colored /
resumable bakes still PASS; plus matcher-unit assertions for expects_color (gas-only) and
the resumable sentinel.

All four versions after the fix: 695 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round 14 — restart family required by name; colour trigger re-verified (R14-1 / R14-2)

Independent review of `c0e864b` raised two source-level claims. Both were taken back to
REAL bakes on all four versions (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3) before any code change.

### R14-1 — "domain `flame_smoke_color` / fire activates colour grids" — NOT REPRODUCED
Probed every plausible colour-activation path on all four versions. Only a SMOKE or BOTH
FLOW with a non-default `smoke_color` writes `color_r/g/b`:

| config                                                        | color grids? |
| ------------------------------------------------------------- | ------------ |
| SMOKE flow, default grey (0.7,0.7,0.7)                        | no           |
| SMOKE flow, non-default smoke_color                          | **yes**      |
| BOTH flow, non-default smoke_color                          | **yes**      |
| FIRE flow only                                               | no           |
| FIRE flow + domain `flame_smoke_color` changed              | **no**       |
| FIRE flow with its OWN non-default `smoke_color`            | **no**       |

`flame_smoke_color` exists on the domain on all four versions but is a flame-shading
colour, NOT a transported colour field — it writes no `color_*` grids. So the existing
`_scene_has_colored_smoke_flow` (keys on SMOKE/BOTH `smoke_color`) is already complete for
the real trigger; requiring colour for fire/flame would be a false UNKNOWN. R14-1 is a
false finding. Pinned by matcher-unit tests (fire / flame / default grey -> not colour;
SMOKE / BOTH non-default -> colour).

### R14-2 — a planted file could pose as restart evidence — CONFIRMED, FIXED
The round-13 check treated "any observed grid outside core+colour" as proof the restart
family exists, so a planted `junk_NNNN.uni` (or a single surviving restart grid) hid a
wiped family and read PASS.

Fix: require the restart family BY NAME. The restart-state grids a resumable bake writes
are IDENTICAL on all four versions, so they can be required as a fixed set per domain:
- GAS: densityIn, emission, flags, fuel, fuelIn, heatIn, phiIn, phiObs, phiOut, react,
  reactIn, velTmp
- LIQUID: flags, phi, phiIn, phiObs, phiOut, phiParts, phiTmp, velTmp

When `cache_resumable` is on, `_fluid_stage_required` adds the whole named set to the
required per-(frame,grid) tokens (`_FLUID_UNI_RESTART_GRIDS` / `_uni_restart_grids`). An
entire family wiped -> all uncovered -> UNKNOWN; a planted junk grid is not in the set, so
it's ignored as evidence; a family wiped down to one surviving grid still leaves the rest
uncovered -> UNKNOWN. A genuine resumable bake has every restart grid on disk -> covered ->
PASS (no false UNKNOWN). The gas+colour restart grids color_*_in are driven by the colour
config, so a wiped colour family is still caught by the colour requirement. The old
`?/resumable-restart-wiped` sentinel remains only as a fallback for an uncharacterised
domain (never reached by GAS/LIQUID).

Tests added (real bakes): junk-spoof (delete the whole restart family, plant junk for every
frame) -> named restart tokens uncovered, #27 UNKNOWN, floor 2; keep-one (delete all restart
grids except velTmp) -> the rest uncovered, #27 UNKNOWN; the round-13 whole-family-wipe test
now asserts named restart tokens (not the retired sentinel); untouched resumable still PASS.

All four versions after the fix: 708 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round 15 — flame-triggered colour (R14-1, now real) + colour-restart grids (R15-1)

Re-review of b804b28 pressed on two points. Both taken back to REAL bakes on all four
versions (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3) before coding.

### R14-1 — fire + non-default domain flame_smoke_color DOES write colour — CONFIRMED, FIXED
Round 14 dismissed R14-1 after probing fire-ONLY configs (no smoke flow), which write no
colour. The reviewer asked for the precise combination the earlier probes missed: a smoke
flow PRESENT + fire + a non-default domain `flame_smoke_color`. That combination DOES write
color_r/g/b on all four versions:

| config                                                              | color grids? |
| ------------------------------------------------------------------- | ------------ |
| default-grey SMOKE flow + FIRE flow, domain flame default           | no           |
| default-grey SMOKE flow + FIRE flow, domain flame NON-default       | **yes**      |
| single BOTH flow (default smoke_color), domain flame NON-default     | **yes** (all 4, incl. 4.2.9) |
| FIRE flow ALONE (no smoke flow), domain flame NON-default           | no           |

Mechanism: the burnt smoke carries the flame colour; when a smoke source is also present and
the flame colour differs, the domain holds two distinct smoke colours and Mantaflow writes
the colour grids. Fire alone (one uniform colour) writes none.

Fix: `_scene_has_colored_smoke_flow` -> `_scene_expects_fluid_color`. Colour is expected when
EITHER a SMOKE/BOTH flow has a non-default smoke_color, OR (a smoke source exists AND fire
exists AND a GAS domain's flame_smoke_color is non-default). Still scene-wide and
over-report-only (never under-report). Verified by a real BOTH-flow + flame bake (bakes
reliably headless on 4.2.9, unlike two separate smoke+fire flows) and by matcher-unit tests
covering every row above plus the no-fire and flame-default negatives.

### R15-1 — colour-restart grids color_*_in — CONFIRMED, FIXED
A cache that is BOTH coloured AND resumable writes color_r_in/color_g_in/color_b_in
(verified all four versions). Round 14 left them out of the mandatory sets, so deleting the
whole _in family before baseline (keeping color_r/g/b and the base restart grids) read PASS.

Fix: `_FLUID_UNI_COLOR_RESTART_GRIDS = (color_r_in, color_g_in, color_b_in)`. In
`_fluid_stage_required`, when a gas domain is resumable AND colour is expected (or any colour
/ colour-restart grid is observed), require the whole _in SET. A wiped _in family -> uncovered
-> UNKNOWN; a genuine coloured+resumable bake has them -> PASS; a plain resumable or a
non-resumable coloured bake never requires them (no false UNKNOWN).

Tests added (real bakes): fire+flame colour bake -> wipe colour -> #27 UNKNOWN, floor 2,
untouched control PASS; coloured+resumable bake -> wipe ALL color_*_in -> #27 UNKNOWN, floor
2, untouched control PASS; matcher-unit colour-restart and flame-path assertions.

All four versions after the fix: 728 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

## Round 16 — float32 colour comparison (R16-1)

Re-review of e0404df accepted R14-1 and R15-1 and raised a precision gap.

### R16-1 — small colour changes evaded detection — CONFIRMED, FIXED
`_color_is_noncat` rounded each RGB component to 4 decimals before comparing to the default
grey, but Blender compares colours in float32 exactly. Verified on REAL bakes, all four
versions (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3):

| colour source                                   | writes colour? | old detector |
| ----------------------------------------------- | -------------- | ------------ |
| flame_smoke_color = (0.70001, 0.7, 0.7) + fire  | **yes**        | saw default (false PASS) |
| smoke_color       = (0.70001, 0.7, 0.7)         | **yes**        | saw default (false PASS) |
| flame/smoke = exact default (0.7, 0.7, 0.7)     | no             | default      |

Precision facts (identical on all four versions): the stored default reads back as
float32(0.7) = 0.699999988079071 (NOT Python's 0.7); 0.70001 stores as 0.7000100016593933,
a distinct float32. A float64 `!= 0.7` comparison would therefore flag EVERY genuine default
bake as colour -> false UNKNOWN (the trap the reviewer flagged).

Fix: `_f32(x)` rounds to the 32-bit representation (via struct pack/unpack), and
`_color_is_noncat` returns True iff any component's float32 differs from
`_FLUID_SMOKE_COLOR_DEFAULT_F32 = float32(0.7)`. Because RNA already returns the stored
float32 (promoted to float64), `_f32` round-trips it idempotently, so the detector now makes
EXACTLY the comparison Blender makes: 0.70001 -> colour required; the genuine default ->
not. No rounding, no false UNKNOWN.

Tests added (real bakes): a flame bake one float32 step off default (0.70001) -> colour
written, wipe colour -> #27 UNKNOWN, floor 2, untouched control PASS; a genuine default bake
-> #27 PASS (float32 default not flagged). Matcher-unit: 0.70001 non-default; exact default
and stored-float32(0.7) NOT flagged; 0.5 non-default; tiny-deviation scene detector cases.

All four versions after the fix: 741 passed, 0 failed (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3).

================================================================================
ROUND 17 — CERTIFICATION GATE INTEGRITY (false-green on Blender 4.2.9)
================================================================================

DISCOVERY (while verifying the R16-1 boundary-test note). The "all four versions
pass" claim was FALSE for Blender 4.2.9 — on BOTH macOS-local and Windows CI. The
headless suite aborted inside hash_fluid_tests() at the first fluid fixture
(build_fluid_uni_gas_plain -> _make_gas_uni_blend -> wm.save_as_mainfile), with:

    AttributeError: 'NoneType' object has no attribute 'getDataPointer'
    SystemError: <bpy_func ViewLayer.update()> returned a result with an exception set

Blender then EXITED CODE 0 despite the traceback. Both gates trusted that exit
code (run_all_versions.sh printed ">> OK on Blender 4.2"; windows-cert.yml logged
"Suite exit code: 0"), so a crashed, half-run suite was scored as a pass. No
"Blender 4.2.9 LTS | N passed" summary line was ever printed on 4.2.9. Confirmed
on clean committed HEAD (1c0bb02/5834203), i.e. pre-existing — NOT caused by the
R16-1 boundary tests. Consequence: the fluid hardening R12-1..R16-1 had never
actually executed on 4.2.9 anywhere; 4.5.9/5.0.1/5.2.3 genuinely reached their
summaries. Owner decision: fix the certification system properly (Option 1).

ROOT CAUSE of the 4.2.9 crash. Saving a .blend whose FLUID domain has not been
depsgraph-evaluated triggers a null-pointer deref in the save-time
ViewLayer.update() on Blender 4.2.x headless. FIX: force one depsgraph
evaluation before the save. New fixtures._save_fluid_mainfile(blend) calls
bpy.context.evaluated_depsgraph_get() then wm.save_as_mainfile; applied to every
fluid-domain save site (_make_fluid_blend, _make_gas_uni_blend,
_make_gas_uni_flame_blend, _make_fluid_guide_blend, build_22_fail, build_21_fail).

EVIDENCE — strategy probe on 4.2.9, each run as the sole/first bake in a fresh
process (the crash is first-bake sensitive):
    strategy     outcome
    none         0/3  OK   (3/3 crash)            <- current behaviour
    view_layer.update() before save   1/3 OK      (flaky)
    evaluated_depsgraph_get() before save  3/3 OK  <- chosen
    both (vlupdate+depsgraph)         1/3 OK       (flaky)
    retry-6x around whole build       2/3 OK       (flaky; can exhaust)
Confirmation at higher N with the depsgraph fix: 10/10 OK (SMOKE, 20 files) and
6/6 OK (BOTH flow + non-default flame, 32 files incl. colour grids) = 19/19 clean,
0 crashes. Harmless on 4.5/5.0/5.2.

SECOND BUG (source-confirmed by the reviewer). run_tests.py main() called every
test-group function a SECOND time just to compute `total` (len(...)), re-running —
and re-baking — hash_fluid_tests()/hash_gn_tests() etc. FIX: assemble each group's
results exactly ONCE into `unit_results`; total = len(CASES)+len(CACHE_REGRESSION)
+len(unit_results). Each group is now wrapped so an exception becomes a single
recorded FAILURE (never a silent abort, never a double run).

GATE HARDENING (fail-closed, both platforms). run_tests.py now prints a
machine-readable completion sentinel ONLY if main() runs to the end:
    SUITE_DONE version=<x.y.z> passed=N failed=M total=T consistent=yes|no ok=yes|no
(version token is the numeric tuple, space-free, so it parses). New shared
checker tests/gate_check.py (evaluate_log + CLI) returns PASS only if: the
sentinel is present, failed==0, passed+failed==total, total>=floor, no crash
signature ("Traceback (most recent call last)", "getDataPointer",
"ViewLayer.update()> returned a result with an exception" — all verified ABSENT
from clean passing runs), the human "N passed, M failed, T total" summary line is
present, and the process exit code (when supplied) is 0. Both gates now call it
instead of trusting the exit code; run_all_versions.sh additionally requires all
four versions to report the SAME total (catches a silently short/incomplete run).

FAIL-CLOSED REGRESSION (gate_selfcheck_tests, runs on all four versions): proves
gate_check REJECTS a crash-that-exited-0, a missing sentinel, a crash signature
over a passing sentinel, a recorded failure, an inconsistent count, a short count
below the floor, a nonzero exit code, and a missing summary line — and ACCEPTS a
genuine complete all-pass log. Also verified live: the hardened gate rejects the
real pre-fix 4.2.9 crash log (rc=1).

RESULT. First genuine completion on 4.2.9 of the fluid tests. All four versions
now reach their summary AND sentinel: 754 passed, 0 failed, 754 total
(4.2.9 / 4.5.9 / 5.0.1 / 5.2.3); counts equal; gate verified completion, not exit
codes. (754 = 745 after the R16-1 boundary tests + 9 gate_selfcheck assertions.)
Prior rounds' "4.2.9 verified" claims are retroactively INVALID and must not be
relied on; 4.2.9 fluid coverage is validated for the first time here.

ROUND 18 — CERTIFICATION GATE INTEGRITY, PART 2 (independent review of 53c8b3d)
==============================================================================
The independent re-review of the R17 commit (53c8b3d) returned PARTIAL PASS: the
historical crash-with-exit-0 loophole and the duplicate-execution bug were
accepted as fixed, but three certification safeguards were still missing. All
three are source-confirmed and are fixed here.

R18-1 — Incomplete tests could still pass.
  Before: the gate accepted any completed, internally consistent run whose total
  was merely >= a 700 floor. If a group silently shrank or vanished (the review's
  example: the nine gate_selfcheck assertions disappearing -> 745/745), the run
  still passed, and all four versions sharing the same reduced count did not
  reveal it.
  Fix: run_tests.py now declares an INDEPENDENT inventory as fixed literals —
  EXPECTED_CASES (82), EXPECTED_CACHE_REGRESSION (8), and a per-group
  EXPECTED_GROUP_COUNTS manifest (25 groups) — never derived from the live run.
  main() prints GROUP_COUNT per group and an INVENTORY line, and fails closed if
  any group's count, the CASES/CACHE_REGRESSION lengths, or the grand total
  disagree with the declaration. The declared total is emitted in the sentinel as
  `expected=`, and gate_check.evaluate_log independently rejects total!=expected
  and passed!=expected — so a complete-but-short run is caught both by the suite
  and, defensively, by the gate reading the log. bpy.app.version gates no test
  count, so every version must produce exactly these numbers; a version that
  differs fails closed and names the offending group. Re-baseline after an
  intended change with FAILSAFE_MEASURE=1 (prints the numbers without enforcing).

R18-2 — Blender version identity was not enforced.
  gate_check supported --version but neither gate passed it, so a matrix slot
  could run the wrong Blender build and still pass.
  Fix: tests/run_all_versions.sh carries the exact expected full version per slot
  (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3) and passes --version; windows-cert.yml passes
  --version "${{ matrix.version }}" on the headless step. The sentinel version
  token must match or the slot fails.

R18-3 — The Windows proof steps still trusted the process exit code.
  The REAL multi-process batch proof (and the functional acceptance step) gated
  only on Blender's exit code, which is 0 even after a Python crash — so a script
  that crashed before printing its verdict could pass.
  Fix: gate_check gained require_marker(text, marker, forbidden, exit_code): PASS
  only if the exact success marker is present, no crash signature or forbidden
  marker appears, and the exit code is 0. windows-cert.yml routes the real-batch
  step through it (--marker "REAL BATCH PROOF: ALL CHECKS PASSED"
  --forbid "REAL BATCH PROOF: FAILED") and the acceptance step through it
  (--marker ", 0 failed," --forbid "FAIL -").

Deliberate fail-closed regressions (owner directive, carried from R17): the
in-suite gate_selfcheck_tests group grew from 9 to 18 assertions, adding live
proofs that gate_check REJECTS a short inventory (745 vs declared 754/763-style),
ACCEPTS/REJECTS on version match/mismatch, and — via require_marker — ACCEPTS a
genuine proof marker while REJECTING a crash-before-marker (exit 0), a FAILED
marker, a good marker with nonzero exit, and a missing marker. These 18 run on
all four versions as part of the suite.

RESULT: hardened suite + gates. Mac matrix: 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3 each
763 passed, 0 failed, total=763, expected=763, consistent=yes, ok=yes; versions
enforced; counts equal; GATE PASS per version; release gate PASS. (763 = 754 +
9 new gate_selfcheck assertions.) Clean per-version gate proofs on the real
4.2.9 log: correct version -> GATE PASS; a fabricated short inventory
(750 vs expected 763) -> GATE FAIL; version 9.9.9 -> GATE FAIL. Windows CI:
pending re-run on this commit. Independent review of the corrected commit is
still required before certification is claimed restored. No merge, publication,
or spending.

ROUND 19 — CERTIFICATION GATE INTEGRITY, PART 3 (independent review of d5bec36)
==============================================================================
The independent re-review of d5bec36 returned PARTIAL PASS: R18-1/2/3 accepted in
normal mode, but two residual ways to certify a shortened run were found. Both
are source-confirmed and fixed here.

R19-1 — Measurement mode could disable certification.
  Before: FAILSAFE_MEASURE=1 printed a SUITE_DONE WITHOUT expected=, and
  gate_check accepted a sentinel with no expected= (backward-compat). So a short
  measurement run above the 700 floor could be read as a pass.
  Fix: (a) measurement mode no longer emits SUITE_DONE at all — it prints
  SUITE_MEASURE_ONLY with an explicit "NOT certifiable" note; (b) gate_check now
  REQUIRES expected= on any certifiable sentinel (a missing declaration is fatal)
  AND rejects outright on any MEASURE_MARKERS ("SUITE_MEASURE_ONLY"/
  "ACCEPT_MEASURE_ONLY"). Measurement stays possible for re-baselining; it simply
  cannot certify. Proven on a REAL 5.2.3 measurement run: emits
  SUITE_MEASURE_ONLY -> GATE FAIL; and on a real 4.2.9 log with expected= stripped
  -> GATE FAIL ("no expected= inventory declaration").

R19-2 — Windows acceptance could pass with missing tests.
  Before: the acceptance step gated only on the ", 0 failed," marker, so a
  "0 passed, 0 failed, 0 total" run (e.g. an early-return) with exit 0 satisfied
  it. Acceptance had no independent expected count.
  Fix: certification/ci/win_acceptance.py declares EXPECTED_ACCEPT_CHECKS=25 (its
  success-path check count) and emits an ACCEPT_DONE sentinel with expected=;
  _finish() sets ok=no unless failed==0, the count is consistent, and
  total==25. windows-cert.yml gates the acceptance step with
  gate_check.py --sentinel ACCEPT_DONE --min-total 25 --version 5.2.3 (same
  fixed-inventory verdict as the main suite). A 0/0/0 or short acceptance run is
  rejected.

Regressions: gate_selfcheck_tests grew 18 -> 24, adding live proofs that
gate_check REJECTS a missing expected=, REJECTS measurement-mode output, lets a
measurement marker void an otherwise-good sentinel, ACCEPTS a genuine 25/25
acceptance run (ACCEPT_DONE), and REJECTS a 0/0/0 and a 1-of-25 acceptance run.
These 24 run on all four versions. Also updated the crafted REJECT strings to
carry expected= so each is rejected for its specific defect, not merely for the
new missing-expected rule.

RESULT: Mac matrix 4.2.9/4.5.9/5.0.1/5.2.3 each 769 passed, 0 failed, total=769,
expected=769, consistent=yes, ok=yes; versions enforced; counts equal; GATE PASS
per version; release gate PASS. (769 = 763 + 6 new gate_selfcheck assertions.)
Real-log proofs: control 4.2.9 -> GATE PASS; measurement-mode 5.2.3 ->
GATE FAIL; expected= stripped -> GATE FAIL; acceptance 0/0/0 -> GATE FAIL.
Windows CI: pending re-run on this commit (also exercises the live ACCEPT_DONE
count on Windows). Independent review of the corrected commit still required
before certification is claimed restored. No merge, publication, or spending.

ROUND 20 — CERTIFICATION GATE INTEGRITY, PART 4 (independent review of e5c7ca6)
==============================================================================
The independent re-review of e5c7ca6 returned PARTIAL PASS: R19-1/R19-2 accepted,
but one more exit-code-trusting gap remained — inside a Windows acceptance test.

R20-1 — A failed CLI scan child could count as a successful test.
  Source: certification/ci/win_acceptance.py. The clean-scan acceptance check was
  `cli_exit(["--text"]) == 0` — it trusted ONLY the child Blender's exit code,
  never whether the child produced a real report. REPRODUCED on real Blender
  (5.2.3, macOS): `blender -b --factory-startup --python-expr "raise
  RuntimeError('boom')"` EXITS 0, and a child that merely `sys.exit(0)` without
  scanning also exits 0. So a crashed/short CLI child would have scored the check
  PASS, all 26 acceptance checks could pass, and ACCEPT_DONE ok=yes would be
  emitted — the same exit-0-after-crash class this whole effort began with.
  Fix:
  * tests/gate_check.py gains valid_cli_report(returncode, text,
    expected_checks=27): PASS only if exit==0 AND the output is a complete, valid
    Failsafe JSON report — rejects empty output, any crash signature, a "Failsafe
    internal error" report, malformed JSON, a wrong check count (incomplete), a
    missing summary, or an error-carrying report.
  * win_acceptance.py now runs the scanner in a real child with `--json`, captures
    the report (and the CLI's own exit code) to a file, and gates it with
    valid_cli_report instead of the bare exit code. It also adds a REAL
    child-failure repro: a child that exits 0 with no report, asserted REJECTED by
    the same gate. EXPECTED_ACCEPT_CHECKS 25 -> 26.
  * 8 validator regressions added to gate_selfcheck_tests (run on all four
    versions): a genuine 27-check exit-0 report ACCEPTED; exit!=0, empty,
    traceback, "internal error", malformed JSON, 26-check incomplete, and
    no-summary each REJECTED.

The CLI's own run() is already defensive (its except returns EXIT_USAGE + an
error report, not exit 0), so the real exposure was a child crashing OUTSIDE
run() (Blender-level) while exiting 0; content validation defeats that regardless
of the exit code.

RESULT: Mac matrix 4.2.9/4.5.9/5.0.1/5.2.3 each 777 passed, 0 failed, total=777,
expected=777, ok=yes; versions enforced; equal; GATE PASS; release gate PASS.
(777 = 769 + 8 new gate_selfcheck assertions.) Real repro: a raising / no-report
--python-expr child exits 0, and valid_cli_report rejects it while accepting a
genuine 27-check scan. Windows CI: pending re-run on this commit (exercises the
live 26-check acceptance incl. the real CLI child-failure repro). Independent
review of the corrected commit still required before certification is claimed
restored. No merge, publication, or spending.

================================================================================
ROUND 21 — independent review of commit 1f746a8 (branch failsafe-expanded-hardening)
================================================================================
Verdict returned: PARTIAL PASS. R20-1 (empty/missing report) accepted; the
777-test and 26-check inventories intact; Windows CI 45292144064 SUCCESS. Two new
source-traced blockers, both confirmed against the real source and reproduced on
real Blender before fixing.

R21-1 — cli_json_child() discarded the child's REAL process result.
  In win_acceptance.py the clean-scan helper read back only the child-WRITTEN
  report + ".code" sidecar and ignored subprocess.run()'s returncode, stdout and
  stderr. A child that writes a valid report + code=0 and then raises leaves a
  traceback ONLY on stderr; Blender still exits 0. REPRODUCED on real Blender
  5.2.3: such a child has real returncode 0 AND stderr contains
  "Traceback (most recent call last)". The sidecar-only check accepted it.
  Fix:
  * cli_json_child now captures subprocess.run()'s real returncode and combined
    stdout+stderr and returns them; the clean-scan gate is fed the REAL exit code
    (not the sidecar), the sidecar is cross-checked for AGREEMENT with it, and
    gate_check scans the child's stderr for crash signatures too.
  * gate_check.valid_cli_report gains child_stderr= and declared_code=: a crash
    signature in stderr, or a child-declared code that disagrees with the real
    process exit, is a hard rejection.
  * New acceptance repro: a child that writes a valid report + code=0 then raises
    is asserted REJECTED (caught on the stderr traceback), proving the sidecar can
    no longer stand in for the real outcome.

R21-2 — "27 listed checks" never proved "27 checks executed".
  report.build_json_report() iterates the 27 REGISTERED check metas and emits one
  entry each regardless of results; a check with no result is "NOT APPLICABLE".
  So engine.run_all() returning [] yields a 27-entry, all-"NOT APPLICABLE",
  exit-0 report. REPRODUCED on real Blender: monkeypatching run_all->[] produces
  exactly that (overall PASS, exit 0). Critically, the OLD acceptance "clean scan"
  scanned the empty default startup scene, which is ALSO all-N/A — so it carried
  ZERO execution evidence and was indistinguishable from the attack.
  Fix:
  * valid_cli_report now requires >= min_executed (default 1) checks with a real
    (non-"NOT APPLICABLE") verdict, and cross-checks that the summary's non-N/A
    tally matches the checks array (a forged summary cannot fake execution).
    Legitimate individual N/A results are preserved; only the all-N/A case fails.
  * The acceptance clean-scan now OPENS the real saved cloth fixture before
    scanning, so checks genuinely execute (observed: 6 executed / 7 findings,
    verdict WARNING=exit 2). A defined scan verdict (0/1/2) with execution
    evidence + a complete report + no crash signature is the proof; the exit code
    is only a cross-check. EXPECTED_ACCEPT_CHECKS 26 -> 28.
  * New acceptance repro: a child with run_all->[] (all-N/A, exit 0) is asserted
    REJECTED for lack of execution evidence.

A _safe() scrubber in win_acceptance redacts crash-signature substrings from the
printed diagnostics, so a PASSING crash-regression (which must report that it
found a traceback) can no longer plant that substring in the acceptance log where
the gate's own log-level crash scan would then falsely reject the run.

In-suite: 6 new gate_selfcheck_tests regressions (run on all four versions) cover
all-N/A rejection, single-executed acceptance, the forged-summary integrity
cross-check, declared-vs-real exit disagreement, a stderr-only traceback, and an
executed nonzero verdict accepted. gate_selfcheck_tests 32 -> 38; suite total
777 -> 783 (= 769 + 14 CLI-report regressions across R20+R21).

RESULT (R21): Mac matrix 4.2.9/4.5.9/5.0.1/5.2.3 each 783 passed, 0 failed,
total=783, expected=783, ok=yes; versions enforced; equal; GATE PASS; release
gate PASS. win_acceptance.py run end-to-end on real Blender 5.2.3 (installed
extension): 28/28, ACCEPT_DONE expected=28 ok=yes, gate PASS, with the real
fixture scan ACCEPTED (executed=6, findings=7, verdict exit 2) and all three
adversarial children (no-report, crash-after-write, run_all->[]) REJECTED.
Windows CI: pending re-run on this commit. Independent review of the corrected
commit still required before certification is claimed restored. No merge,
publication, or spending.

======================================================================
ROUND 22 — PARTIAL-SCAN + INTERNAL-CHECK-ERROR HARDENING (commit pending)
======================================================================
The 5th independent review of 1f746a8/5d54b73 returned PARTIAL PASS: R21-1
(real subprocess result/stderr) and R21-2 (zero-result all-N/A) ACCEPTED; two
new source-traced blockers:

R22-1  A PARTIALLY executed scan still certifies.
  valid_cli_report required only min_executed=1. A scan that ran ONE of 27
  checks (engine.run_all returning a single Result) yields a 27-entry report
  with 1 non-N/A + 26 N/A, a matching summary and a defined exit code — and was
  ACCEPTED. "27 listed" never proved "27 ran".

R22 (internal error)  A registered check that RAISES still certifies.
  engine.run_all converts a check exception into one UNKNOWN finding
  "This check could not run (internal error). Please report it." with
  hint=traceback.format_exc()[-400:]. Overall is non-clean (exit 2, allowed),
  the report still has 27 checks with execution evidence, and the gate's
  internal-error string was "Failsafe internal error" (the WHOLE-CLI wrapper
  message, cli.py), NOT this per-check message — so it was not rejected. The
  400-char tail also drops the "Traceback (most recent call last)" header on a
  long traceback, so a traceback-only detector could miss it too.

REPRODUCED ON REAL BLENDER 5.2.3 (installed extension), before coding:
  * run_all()[:1] -> report non-N/A ids [1]; CURRENT valid_cli_report(
    min_executed=1) ACCEPTS it (ok=True). 
  * one check raising -> report carries "This check could not run (internal
    error)" = True, "Traceback (most recent call last)" = False (header
    truncated), overall non-clean, exit 2; CURRENT gate ACCEPTS at exit 2.
  * Authoritative CLI-child scan of the saved cloth fixture executes check ids
    {1, 7, 8, 9, 17, 26} (rc=2, executed=6, findings=7) — matches R21.

CHECK NAMES (relevant): 1 Scale/rotation applied; 7 Cloth/soft body has a
collider; 8 No negative/inherited scale; 9 Object sizes realistic; 17
Simulation is baked; 26 Tracked settings vs baseline.

FIX
  tests/gate_check.py
    * New constant CHECK_INTERNAL_ERROR = "This check could not run (internal
      error)". valid_cli_report now REJECTS any report/stderr carrying it — a
      real per-check execution failure, distinct from a legitimate "Couldn't
      verify" UNKNOWN (which is preserved). Anchored on the stable MESSAGE, not
      the truncatable traceback, so a long traceback can't hide it.
    * valid_cli_report(..., required_ids=None): when given, EVERY one of those
      registered check ids must have EXECUTED (non-N/A). A count floor only
      proves SOME check ran; requiring the fixture's structural SET rejects a
      scan that ran fewer (the missing ids are still N/A).
  failsafe/engine.py
    * Promoted the per-check message to module constant CHECK_INTERNAL_ERROR_MSG
      so the gate marker stays a substring of it (an in-suite regression asserts
      the lockstep). Behaviour unchanged.
  certification/ci/win_acceptance.py
    * CLOTH_REQUIRED_IDS = {1, 7, 8, 26} — the structurally-forced subset of the
      cloth fixture's executed set (grounded in the real 5.2.3 child scan;
      #1/#8 run for every object, #7 because of the CLOTH modifier, #26 always).
    * The real-fixture clean scan now passes required_ids=CLOTH_REQUIRED_IDS.
    * Two new adversarial child regressions: a PARTIAL scan (run_all[:1]) is
      REJECTED (missing required ids); a scan where a check RAISES (internal
      error) is REJECTED (marker). EXPECTED_ACCEPT_CHECKS 28 -> 30.
  tests/run_tests.py
    * 7 new gate_selfcheck regressions (R22-1 required-set accept/reject, the
      1-of-27 partial reject, the min_executed-alone-accepts documentation case,
      the internal-error reject, the legitimate-UNKNOWN-preserved accept, and
      the engine/gate marker lockstep). gate_selfcheck 38 -> 45; grand total
      783 -> 790.

RESULT
  Plain-Python valid_cli_report cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 790 passed / 0 failed, SUITE_DONE expected=790 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 30/30, ACCEPT_DONE expected=30 ok=yes, gate PASS,
  0 raw crash signatures; the real-fixture scan ACCEPTED (executed=6, missing=[],
  rc=2) and all four adversarial children (no-report, crash-after-write,
  run_all->[], run_all[:1] partial) + the internal-error child REJECTED.
  Windows CI run 45412455563 (headSha f95be99 = c5144de + push-trigger toggle;
  branch tip 0312605 identical) genuinely PASS, verified in logs: 4x SUITE_DONE
  expected=790 ok=yes + GATE PASS version-enforced; ACCEPT_DONE 30/30 expected=30
  ok=yes + GATE PASS; the live fixture scan ACCEPTED (rc=2 executed=6 missing=[])
  and all five adversarial children (no-report, crash-after-write, run_all->[],
  run_all[:1] partial missing [7,8,26], internal-error marker=True) REJECTED;
  real-batch marker GATE PASS; 0 raw crash signatures (1 redacted token).
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 23 — PROVE THE WHOLE CHECK REGISTRY WAS INVOKED (commit pending)
======================================================================
The 6th independent review of c5144de returned PARTIAL PASS: R22-1 (partial
scan) and R22 (internal-error) CLOSED, no regression. One remaining gap:

R23-1  The required_ids SET proves only that {1,7,8,26} returned non-N/A — NOT
  that all 27 registered check FUNCTIONS ran. A report's N/A is ambiguous: it
  means "the check ran and nothing was applicable" OR "the check never ran".
  So a scan returning results for only {1,7,8,26} and NONE for the other 23
  still satisfies required_ids + the summary integrity + the 27 listed entries.

REPRODUCED ON REAL BLENDER 5.2.3 (installed extension), before coding:
  * A report built from run_all() results filtered to {1,7,8,26} (23 results
    dropped -> they appear as N/A) is ACCEPTED by valid_cli_report(required_ids=
    {1,7,8,26}) (ok=True) — confirms the gap.
  * Independent instrumentation: wrap every registered check fn with a recorder,
    run a real scan -> invoked = all 27, unique 27, once each; 19-20 of those
    invoked checks returned N/A (no results) — PROVING a function that returns
    N/A still counts as invoked, so invocation distinguishes "ran and N/A" from
    "skipped".
  * A crippled run_all that iterates only CHECKS[:4] invokes [1,2,3,4] -> the
    invocation proof rejects it (missing 5..27).

FIX (close the CLASS, not another subset — the reviewer's recommendation)
  tests/gate_check.py
    * New valid_invocations(invoked_ids, expected_ids): requires EXACTLY the
      expected ids, once each — missing (skipped), duplicate, or unexpected ids
      are hard failures. Independent of the report; counts invocation not
      results, so N/A-returning checks count. Once every function is proven to
      have run, a report N/A is unambiguously "ran and nothing applicable".
  certification/ci/win_acceptance.py
    * Independent invocation proof: wrap every registered check function with a
      recorder, run a real in-process scan, require valid_invocations to confirm
      all 27 invoked once each AND that >0 of them returned N/A (so the proof
      demonstrably counts N/A-returning checks as invoked). Originals restored in
      a finally.
    * Omitted-invocation repro: temporarily shrink the registry so run_all
      iterates only the first 4 checks; assert valid_invocations REJECTS the
      result (the skipped functions never fired their recorder). Registry
      restored after. EXPECTED_ACCEPT_CHECKS 30 -> 32.
  tests/run_tests.py
    * 5 new gate_selfcheck regressions for valid_invocations (all-27 incl. N/A
      accepted; a skipped check rejected; the required subset {1,7,8,26} alone
      rejected; a duplicate call rejected; an unexpected id rejected).
      gate_selfcheck 45 -> 50; grand total 790 -> 795.
  (failsafe/engine.py unchanged this round.)

BOUNDARY (stated honestly): the invocation proof closes the missing-EXECUTION
class — a check that is skipped / never invoked. The reviewer's exact "wrap
run_all and drop 23 results" scenario genuinely CALLS the real run_all, so all
27 functions ARE invoked (the proof confirms 27) and that specific report is
still accepted — it is result-SUPPRESSION by an already-compromised run_all, a
different class that no report inspection can defeat (in production run_all is
not monkeypatched). The invocation proof catches the real risk: a run_all BUG
or reimplementation that skips checks.

RESULT
  Plain-Python valid_invocations cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 795 passed / 0 failed, SUITE_DONE expected=795 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 32/32, ACCEPT_DONE expected=32 ok=yes, gate PASS,
  0 raw crash signatures; the invocation proof logged invoked=27 unique=27
  na_but_invoked=20, and the skip repro was REJECTED (missing 5..27).
  Windows CI run 45420448793 (headSha 7ec0bc1 = aa224d3 + toggle; branch tip
  18cf03d identical) genuinely PASS, verified in logs: 4x SUITE_DONE expected=795
  ok=yes + GATE PASS version-enforced; ACCEPT_DONE 32/32 expected=32 ok=yes +
  GATE PASS; invocation proof invoked=27 unique=27 na_but_invoked=20 (PASS) and
  the skip repro REJECTED; real-batch marker GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 24 — TIE THE INVOCATION PROOF TO THE CERTIFIED CHILD (commit pending)
======================================================================
The 7th independent review of aa224d3 returned PARTIAL PASS: R23's invocation
recorder works, but it ran in the PARENT acceptance process while the certified
JSON report comes from a separate CLI CHILD.

R24-1  The proof watched a different scan. win_acceptance certified the CLI
  child via valid_cli_report(required_ids=...) but separately ran eng.run_all()
  with all 27 wrapped INSIDE THE PARENT. Proving the parent ran all 27 does not
  prove the child did.

REPRODUCED ON REAL BLENDER 5.2.3 (the child self-records, before coding):
  * normal   child -> invoked=27, report findings match returns, ACCEPTED.
  * reduced  child (its run_all invokes only {1,7,8,26}) -> the child's OWN
    record shows invoked=4 -> REJECTED (R24-1). Its 27-entry report + required
    ids would otherwise look fine.
  * suppress child (invokes all 27 via the real run_all, then drops 23 results)
    -> invoked=27 but the per-check returned-findings cross-check flags ids
    [9,17,18] whose findings the report dropped -> REJECTED (also closes the
    result-SUPPRESSION boundary left open in R23).

FIX (instrument the ACTUAL child; validate its own evidence with its report)
  certification/ci/win_acceptance.py
    * instrumented_expr(attack=""): the CLI child, before running the scan, wraps
      every registered check function with a recorder that notes (a) the check
      was invoked and (b) how many findings it returned; after the scan it writes
      {invoked:[...], returns:{id:n}} to a <report>.inv sidecar. cli_json_child
      now clears+reads that sidecar and returns it (5-tuple).
    * The clean scan is certified by gate_check.valid_cli_scan on the SAME
      child's report + its .inv evidence (+ real exit, declared code, required
      ids). Two attack regressions: a child whose run_all invokes only {1,7,8,26}
      (REJECTED on invocation) and one that invokes all 27 then drops 23 results
      (REJECTED on the suppression cross-check). EXPECTED_ACCEPT_CHECKS 32 -> 34.
    * The R23 parent-process invocation proof + omitted-invocation repro are kept
      as additional in-process regressions, but they are no longer the
      certification evidence for the child.
  tests/gate_check.py
    * New valid_cli_scan(returncode, text, invoked_ids, returned_counts,
      expected_ids, ...): combines valid_cli_report (report validity/execution/
      exit) + valid_invocations (THAT child invoked every registered check once)
      + a result-faithfulness cross-check (report findings count per id == what
      the check returned inside the child). The invocation ids and returned
      counts MUST come from inside the same child that wrote the report.
  tests/run_tests.py
    * 4 new gate_selfcheck regressions for valid_cli_scan (full invocation +
      matching report accepted; invoked-only-subset rejected; a dropped result /
      suppression rejected; complete evidence but a bad exit rejected).
      gate_selfcheck 50 -> 54; grand total 795 -> 799.
  (failsafe/engine.py unchanged this round.)

RESULT
  Plain-Python valid_cli_scan cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 799 passed / 0 failed, SUITE_DONE expected=799 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 34/34, ACCEPT_DONE expected=34 ok=yes, gate PASS,
  0 raw crash signatures; the certified child logged invoked=27 executed=6
  findings=7 missing=[] suppressed=[], the reduced child REJECTED (invoked=4) and
  the suppress child REJECTED (suppressed=[9,17,18]).
  Windows CI run 45443330080 (headSha 07ea159 = 09212b8 + toggle; branch tip
  55aaf87 identical) genuinely PASS, verified in logs: 4x SUITE_DONE expected=799
  ok=yes + GATE PASS version-enforced; ACCEPT_DONE 34/34 expected=34 ok=yes +
  GATE PASS; certified child invoked=27 suppressed=[] (PASS), reduced child
  REJECTED (invoked=4), suppress child REJECTED (suppressed=[9,17,18]);
  real-batch marker GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 25 — EXACT FINDING FAITHFULNESS, NOT JUST COUNTS (commit pending)
======================================================================
The 8th independent review of 09212b8 returned PARTIAL PASS: R24-1 CLOSED. One
remaining blocker:

R25-1  valid_cli_scan compared the NUMBER of findings per check, not their
  statuses/contents. Two holes: (A) it iterated the recorded counts, so a
  MISSING per-id entry was never required — incomplete evidence slipped by; and
  (B) a genuine UNKNOWN/FAIL finding could be swapped to PASS with the same count
  and the same check_id, and the count still matched.

REPRODUCED ON REAL BLENDER 5.2.3 (child records exact findings), before coding:
  * normal  -> per-id findings match the report exactly -> ACCEPT.
  * subst   -> run_all flips every WARNING result to PASS AFTER the function
    returned; the recorder captured the real WARNINGs so the report disagrees on
    ids [7,17] -> REJECT (B).
  * missing -> child drops its recorded evidence for 23 ids (still invoked all
    27) -> incomplete per-id evidence [2,3,..] -> REJECT (A).

FIX (prove the report tells the truth about findings, not just how many)
  certification/ci/win_acceptance.py
    * instrumented_expr now records, per check, the EXACT findings it returned
      ([status, object, message, hint] rows), not a count, into the <report>.inv
      sidecar ({invoked, findings:{id: rows}}). Added a ``post`` hook so a
      regression can tamper with the recorded evidence after the scan.
    * Replaced the count-based suppress regression with two exact-findings ones:
      a child that SWAPS a WARNING finding to PASS (same count) is REJECTED on the
      content mismatch; a child that records findings for only {1,7,8,26} is
      REJECTED for incomplete per-id evidence. EXPECTED_ACCEPT_CHECKS 34 -> 35.
  tests/gate_check.py
    * valid_cli_scan now takes ``returned_findings`` {id: [[status,object,message,
      hint],...]} and (a) requires a recorded entry for EVERY expected id (missing
      evidence is a hard failure, not silently skipped) and (b) compares the
      report's per-id findings to the recorded rows EXACTLY, order-independent
      (_norm_findings). A dropped or status-swapped finding is caught even when the
      count is unchanged. Legitimate N/A (empty rows) and UNKNOWN are preserved.
  tests/run_tests.py
    * Reworked the gate_selfcheck valid_cli_scan regressions to exact rows and
      added R25 cases (incomplete evidence rejected; swapped finding rejected;
      same-count different-status rejected). gate_selfcheck 54 -> 56; grand total
      799 -> 801.
  (failsafe/engine.py unchanged this round.)

RESULT
  Plain-Python valid_cli_scan cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 801 passed / 0 failed, SUITE_DONE expected=801 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 35/35, ACCEPT_DONE expected=35 ok=yes, gate PASS,
  0 raw crash signatures; certified child invoked=27 missing_ev=[] mismatch=[],
  the reduced child REJECTED (invoked=4), the status-swap child REJECTED
  (mismatch=[7,17]), the incomplete-evidence child REJECTED (missing 23 ids).
  Windows CI run 45473530097 (headSha c6b1a61 = d90bc0e + toggle; branch tip
  51b2c60 identical) genuinely PASS, verified in logs: 4x SUITE_DONE expected=801
  ok=yes + GATE PASS version-enforced; ACCEPT_DONE 35/35 expected=35 ok=yes +
  GATE PASS; certified child invoked=27 missing_ev=[] mismatch=[] (PASS), reduced
  REJECTED (invoked=4), swap REJECTED (mismatch=[7,17]), incomplete-evidence
  REJECTED (missing 23); real-batch marker GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 26 — THE REPORT'S OWN VERDICTS MUST AGREE WITH ITS FINDINGS (commit pending)
======================================================================
The 9th independent review of d90bc0e returned PARTIAL PASS: R25-1 CLOSED. One
remaining blocker:

R26-1  valid_cli_scan compared the findings exactly, but never checked that the
  report's TOP-LEVEL verdicts agreed with them: a check's per-check `status`, the
  `summary` distribution, and `overall` could all lie while the findings stayed
  intact, so the R25 comparison still passed. (valid_cli_report only checked the
  TOTAL non-N/A count, not the per-status distribution.)

REPRODUCED ON REAL BLENDER 5.2.3 (findings + evidence intact, verdicts tampered),
before coding — the committed valid_cli_scan ACCEPTED all three:
  * overall_lie: report `overall` rewritten WARNING -> PASS -> accepted.
  * status_lie: every WARNING check `status` flipped to PASS (findings intact) ->
    accepted.
  * summary_lie: summary WARNING count moved into PASS (total non-N/A unchanged,
    so it even slipped past valid_cli_report's non-N/A-total integrity: 6==6) ->
    accepted.

FIX (derive the verdicts from the findings and require the report to match)
  tests/gate_check.py
    * _FINDING_SEVERITY (mirrors engine.SEVERITY) + _derived_status(rows) (worst
      finding by severity, NOT APPLICABLE when none — mirrors engine.check_status)
      + _derived_overall(statuses) (worst that occurred; NA/PASS -> PASS — mirrors
      build_json_report).
    * valid_cli_scan now, with complete evidence, DERIVES from the child's recorded
      findings: each check's expected status, the exact summary distribution, and
      overall; it requires the report's per-check `status`, `summary` buckets and
      `overall` to match. A report that keeps real WARNING/UNKNOWN/FAIL findings
      but declares a rosier status/summary/overall is rejected. Legitimate N/A and
      UNKNOWN are preserved (they must match on both sides).
  certification/ci/win_acceptance.py
    * Three new verdict-lie regressions via the child `post` hook (rewrite only the
      report's overall / a check's status / the summary distribution, findings +
      evidence intact): each REJECTED. EXPECTED_ACCEPT_CHECKS 35 -> 38.
  tests/run_tests.py
    * 4 new gate_selfcheck regressions (a verdict-consistent report accepted; a
      false overall, a per-check status lie, and a faked summary distribution each
      rejected). gate_selfcheck 56 -> 60; grand total 801 -> 805.
  (failsafe/engine.py unchanged this round.)

RESULT
  Plain-Python valid_cli_scan cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 805 passed / 0 failed, SUITE_DONE expected=805 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 38/38, ACCEPT_DONE expected=38 ok=yes, gate PASS,
  0 raw crash signatures; certified child invoked=27 missing_ev=[] mismatch=[],
  and the overall / per-check-status / summary verdict lies each REJECTED.
  Windows CI run 45476157670 (headSha 1ddb1cf = 5a4165c + toggle; branch tip
  8a6ece0 identical) genuinely PASS, verified in logs: 4x SUITE_DONE expected=805
  ok=yes + GATE PASS version-enforced; ACCEPT_DONE 38/38 expected=38 ok=yes +
  GATE PASS; certified child invoked=27 missing_ev=[] mismatch=[] (PASS), the
  overall / per-check-status / summary verdict lies each REJECTED; real-batch
  marker GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 27 — THE CUSTOMER-FACING DISPLAY MUST MATCH THE REGISTRY (commit pending)
======================================================================
The 10th independent review of 5a4165c returned PARTIAL PASS: R26-1 CLOSED. One
remaining blocker:

R27-1  valid_cli_scan verified the machine status/summary/overall but never the
  customer-facing `display` field. A check with a genuine UNKNOWN/WARNING/FAIL
  result could show "Everything verified -- ready to render." while findings,
  status, summary and overall stayed consistent, so the gate accepted it.

REPRODUCED ON REAL BLENDER 5.2.3 (findings/status/summary/overall + evidence
intact; only `display` rewritten), before coding: check #26 (UNKNOWN) display
rewritten to "Everything verified -- ready to render." vs the registry canonical
display_name(meta, UNKNOWN) = "Couldn't compare against a settings baseline";
the committed valid_cli_scan ACCEPTED it.

FIX (tie the display + metadata to the registry's canonical wording)
  certification/ci/win_acceptance.py
    * The instrumented child now also records, per check, the registry's CANONICAL
      metadata: display_name(meta, derived_status) plus the check's name and
      group, straight from the engine, into the .inv sidecar ({..., meta:{id:
      {display,name,group}}, schema:1}). _evidence returns it; every valid_cli_scan
      call passes report_meta.
    * New display-lie regression (rewrite a non-PASS check's `display` to a
      reassuring message, findings/verdicts intact) -> REJECTED.
      EXPECTED_ACCEPT_CHECKS 38 -> 39.
  tests/gate_check.py
    * valid_cli_scan gains report_meta: when given, each check's report `display`
      must equal the registry's display_name(meta, status) and its name/group must
      match; also check ids must be unique and exactly the registry set, `schema`
      must be the known value (1), and `summary` must carry no unexpected buckets.
      A relabelled check, a reassuring display on a non-PASS check, a duplicate id,
      a wrong schema or a stray summary key is rejected.
  tests/run_tests.py
    * 6 new gate_selfcheck regressions (registry-matching report accepted; a
      reassuring display, a relabelled name, a duplicate id, a wrong schema, and a
      stray summary bucket each rejected). gate_selfcheck 60 -> 66; grand total
      805 -> 811.
  (failsafe/engine.py and report.py unchanged this round.)

RESULT
  Plain-Python valid_cli_scan cases: all pass. Mac matrix 4.2.9/4.5.9/5.0.1/
  5.2.3 each 811 passed / 0 failed, SUITE_DONE expected=811 ok=yes, GATE PASS
  version-enforced, equal totals, release gate PASS. win_acceptance on the real
  5.2.3 INSTALLED extension: 39/39, ACCEPT_DONE expected=39 ok=yes, gate PASS,
  0 raw crash signatures; certified child invoked=27 missing_ev=[] mismatch=[],
  and the display-lie child REJECTED (meta_mismatch=[(7,'display')]).
  Windows CI run 45485042370 (headSha 5610c82 = 2383e79 + toggle; branch tip
  08047e1 identical) genuinely PASS, verified in logs: 4x SUITE_DONE expected=811
  ok=yes + GATE PASS version-enforced; ACCEPT_DONE 39/39 expected=39 ok=yes +
  GATE PASS; certified child invoked=27 missing_ev=[] mismatch=[] (PASS), the
  display-lie child REJECTED (meta_mismatch=[(7,'display')]); real-batch marker
  GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

======================================================================
ROUND 28 — METADATA FAIL-CLOSED + REPORT PROVENANCE (commit pending)
======================================================================
The 11th independent review of 2383e79 returned PARTIAL PASS: R27-1 CLOSED. Two
remaining blockers:

R28-1  The metadata check FAILED OPEN: valid_cli_scan used `if report_meta:`, so
  an absent/empty metadata dict skipped the display/name/group check entirely;
  it also tolerated missing name/group fields.
R28-2  Report PROVENANCE was never verified: the report's `blender` and `file`
  fields were not checked against the child, so a report could claim it scanned a
  different Blender version or .blend file.

REPRODUCED ON REAL BLENDER 5.2.3 (against the committed R27 validator), before
coding: with report_meta={} a display lie was ACCEPTED (fail-open); a report with
blender='9.9.9' was ACCEPTED; a report with file='/evil/other.blend' was ACCEPTED.

FIX
  certification/ci/win_acceptance.py
    * The instrumented child now also records its ACTUAL provenance
      (bpy.app.version_string + bpy.data.filepath) in the .inv sidecar. A
      _certify() helper runs every CLI-child check in FULL certification mode:
      require_meta=True, provenance=<child's>, expected_blender=bpy.app.version_
      string, expected_file=<the fixture>. New repros: dropped canonical metadata
      (REJECTED, not skipped), a report omitting a per-check field (REJECTED), a
      blender-version lie (REJECTED), a .blend-file lie (REJECTED).
      EXPECTED_ACCEPT_CHECKS 39 -> 43.
  tests/gate_check.py
    * valid_cli_scan gains require_meta, provenance, expected_blender,
      expected_file. With require_meta the canonical metadata must be COMPLETE for
      all 27 ids and present on every report check (fail-closed). Provenance:
      report blender/file must equal the child's actual values, the version must
      equal expected, and the fixture basename must match. cache_disk_usage totals
      must add up.
  tests/run_tests.py
    * 6 new gate_selfcheck regressions (honest cert report accepted; empty
      metadata, omitted field, version lie, file lie, cache mismatch each
      rejected). gate_selfcheck 66 -> 72; grand total 811 -> 817.
  (failsafe/engine.py and report.py unchanged this round.)

RESULT
  Plain-Python valid_cli_scan cases: all pass. Blender 5.2.3 local suite: 817
  passed / 0 failed, SUITE_DONE expected=817 ok=yes, GATE PASS. win_acceptance on
  the real 5.2.3 INSTALLED extension: 43/43, ACCEPT_DONE expected=43 ok=yes, gate
  PASS, 0 raw crash signatures; certified child invoked=27 missing_ev=[]
  mismatch=[], and the dropped-metadata / omitted-field / blender-lie / file-lie
  children each REJECTED.
  NOTE: the local four-version Mac matrix could NOT run this round — the
  4.2.9 / 4.5.9 / 5.0.1 builds under ~/Downloads/blender_runtime_certification/
  are no longer on the machine (the whole folder is gone); only the system 5.2.3
  remains. Four-version coverage is provided by Windows CI below, which downloads
  all four official Blender builds. (If the local builds return, re-run
  tests/run_all_versions.sh to confirm the Mac matrix.)
  Windows CI run 45842589093 (headSha 26ef202 = e9acd2a + toggle; branch tip
  157648f identical) genuinely PASS, verified in logs — the SOLE four-version
  signal this round: 4x SUITE_DONE expected=817 ok=yes + GATE PASS version-
  enforced (4.2.9/4.5.9/5.0.1/5.2.3); ACCEPT_DONE 43/43 expected=43 ok=yes +
  GATE PASS; certified child invoked=27 missing_ev=[] mismatch=[], the meta-drop
  ("no canonical meta"), omitted-field ("name"), blender-lie (vs child's
  '5.2.3 LTS') and file-lie (vs the child's real Windows path) children each
  REJECTED; real-batch marker GATE PASS; 0 raw crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.

================================================================================
ROUND 29 — provenance bypass (same-basename / absent provenance) + false-zero cache
================================================================================
REVIEW (independent, on e9acd2a): PARTIAL PASS. R28-1 CLOSED (metadata fail-
closed). R28-2 PARTIAL. Two blockers:
  R29-1 PROVENANCE BYPASS. valid_cli_scan skipped the child's actual-file check
    when provenance=None, and expected_file compared only os.path.basename() —
    so the R28 self-test accepted actual /tmp/fix.blend against expected
    /x/fix.blend. A child opening a DIFFERENT file with the SAME basename passes.
  R29-2 CACHE FALSE ZERO. report._enumerate_caches_safe() caught every
    enumeration error and returned [] — a failed enumeration looked identical to
    a genuine zero ({total_bytes:0, items:[]}), and the gate tolerated a missing
    cache block. A could-not-enumerate certified as a verified zero.

REPRODUCED FIRST on real Blender 5.2.3 (before any fix), with a genuine 27-check
report from an installed scan:
  * expected_file = a different dir, same basename "win fixture.blend" -> ok=True
    (ACCEPTED, bug). provenance=None + wrong expected -> ok=True (ACCEPTED, bug).
  * monkeypatched cache_inspect.enumerate_caches to raise -> build_json_report
    emitted cache_disk_usage {total_bytes:0, items:[]}, byte-identical to an
    empty scene (confirmed Indistinguishable == True).

FIX
  tests/gate_check.py
    * new _same_file(a, b): file identity by inode (os.path.samefile, robust to
      Windows 8.3 short names / symlinks / separators) with a canonical-realpath
      fallback — never basename alone (R29-1).
    * valid_cli_scan gains require_provenance and require_cache_verified.
      - require_provenance: provenance must be PRESENT and COMPLETE (blender+file),
        and expected_blender+expected_file must be supplied; absent/incomplete
        provenance is a hard failure, not a skipped check.
      - the scanned file is matched to the intended fixture by _same_file identity,
        not basename, so /evil/win fixture.blend != /good/win fixture.blend.
      - require_cache_verified: cache_disk_usage must be present and
        enumerated==True; enumerated:false (or the legacy no-'enumerated' zero)
        can never certify as a verified zero (R29-2).
  failsafe/report.py
    * _enumerate_caches() returns (entries, ok); ok=False only when enumeration
      RAISED. _cache_usage_block() emits {"enumerated":true,...} for a real
      measurement and {"enumerated":false,"total_bytes":null,...} for a failure —
      never a fabricated 0. build_json_report gains cache_ok.
  failsafe/cli.py, failsafe/batch.py
    * both scan paths that already caught enumeration errors now thread cache_ok
      (True on success, False on failure) into build_json_report, so a failure is
      reported honestly rather than as entries=[] -> false zero.
  certification/ci/win_acceptance.py
    * _certify() now passes require_provenance=True, require_cache_verified=True.
    * 4 new regressions: (R29-1) a child that really opens a decoy file sharing
      the fixture's basename -> REJECTED by identity; a child that drops its
      provenance -> REJECTED (fail-closed). (R29-2) a real cache-enumeration
      failure -> report marks enumerated:false/null (honesty assertion); a report
      presenting the legacy unverified-zero shape -> REJECTED. ACCEPT 43 -> 47.
  tests/run_tests.py
    * provenance self-tests rewritten to use REAL temp files (good/ and evil/ each
      holding "fix.blend") so identity is genuinely exercised — the old
      /tmp/fix.blend vs /x/fix.blend basename acceptance is gone. +6 gate_selfcheck
      regressions (same-basename reject, absent/incomplete provenance reject,
      verified-cache accept, enumerated:false reject, legacy-zero reject).
      gate_selfcheck 72 -> 78; grand total 817 -> 823.
  (failsafe/engine.py unchanged this round.)

RESULT
  Both blockers reproduced on real 5.2.3 before coding (above). After the fix:
  _same_file correct (same=True, different=False, different-spelling-same=True).
  Blender 5.2.3 local suite: 823 passed / 0 failed, SUITE_DONE expected=823
  ok=yes, GATE PASS version-enforced. win_acceptance on the real 5.2.3 INSTALLED
  extension (rebuilt failsafe-1.0.0.zip, reinstalled): 47/47, ACCEPT_DONE
  expected=47 ok=yes, GATE PASS; certified child invoked=27 missing_ev=[]
  mismatch=[]; the same-basename-different-file child REJECTED by identity, the
  provenance-dropped child REJECTED, the failed-enumeration report marked
  enumerated:false/null, the unverified-zero cache REJECTED. 0 real crash
  signatures (the one "Traceback<redacted>" line is the R21-1 regression's own
  redacted description, and the ACCEPT gate passed).
  NOTE: the local four-version Mac matrix again could NOT run — the
  4.2.9/4.5.9/5.0.1 builds under ~/Downloads/blender_runtime_certification/ are
  still absent (folder gone); only system 5.2.3 remains. Four-version coverage
  this round comes from Windows CI (downloads all four official builds).
  Windows CI run 46015004987 (headSha 73bb2e2 = 7207a05 + toggle; branch tip
  d5e499b identical) genuinely PASS, verified in logs — the SOLE four-version
  signal this round: 4x SUITE_DONE expected=823 ok=yes + GATE PASS version-
  enforced (4.2.9/4.5.9/5.0.1/5.2.3), with the 6 new R29 gate_selfcheck
  regressions PASS on all four; ACCEPT_DONE 47/47 expected=47 ok=yes + GATE PASS;
  certified child invoked=27 missing_ev=[] mismatch=[]; the same-basename decoy
  child REJECTED by identity (the log shows the real Windows decoy path
  C:\Users\RUNNER~1\AppData\Local\Temp\failsafe_decoy_...\win fixture.blend, so
  the identity check ran against a genuinely different Windows file); the
  provenance-dropped child REJECTED; the failed-enumeration report marked
  enumerated:false/null; the unverified-zero cache REJECTED; real-batch marker
  GATE PASS; 0 genuine crash signatures.
  Independent review of the corrected commit still required before certification
  is claimed restored. No merge, publication, or spending.


================================================================================
ROUND 30 — cache SIZE-measurement false zero + _same_file missing-path identity
================================================================================
Independent review of 7207a05: PARTIAL PASS. R29-1 and R29-2 (enumeration
exceptions) CLOSED. Two further gaps:

R30-1  SIZE FAILURE CAN STILL LOOK LIKE VERIFIED ZERO
  cache_inspect._dir_size() / _point_cache_bytes() return None when a per-cache
  SIZE measurement fails, while enumerate_caches() still finishes successfully.
  report._cache_usage_block() EXCLUDED entries whose disk_bytes is None, set
  enumerated=True and summed only the survivors — so an unmeasured cache silently
  disappeared and a populated scene could report total_bytes:0 as a VERIFIED zero
  (or a silent undercount). valid_cli_scan accepted it (enumerated:true, 0==sum).
  REPRODUCED on real 5.2.3 (repro via real CacheEntry through the real
  build_json_report): one measured (4096) + one unmeasured -> the unmeasured cache
  DROPPED, total understated; unmeasured-only -> enumerated:true, total_bytes:0,
  items:[] (false verified zero); the current gate did NOT reject it.

R30-2  _same_file realpath fallback matched two identical NONEXISTENT paths
  _same_file() fell back to os.path.realpath equality when os.path.samefile
  raised; two identical MISSING paths resolve to the same string -> returned True,
  so a deleted/missing fixture could "match". REPRODUCED on real 5.2.3:
  _same_file(missing, missing) == True while the path does not exist; a DIFFERENT
  missing path -> False (R29-1 preserved).

FIX
  failsafe/report.py
    * _cache_usage_block now reports TWO independent facts: `enumerated` (did the
      inventory enumeration succeed, R29-2) and `measured` (was EVERY enumerated
      cache's on-disk size measured). total_bytes is a verified COMPLETE figure
      ONLY when measured; the moment any cache goes unmeasured it is null (unknown),
      never a fabricated 0/undercount. The measured caches' sum is reported,
      labelled, as `known_subtotal_bytes`; every enumerated cache appears in
      `items` (an unmeasured one with bytes:null) so an unknown size is preserved,
      not dropped. Text/HTML reports label a "Subtotal (measured)" and name the
      "N cache(s) of unknown size" when any size is unmeasured.
  tests/gate_check.py
    * _same_file fallback now requires the resolved real-path to EXIST — identity
      of a missing/deleted file can't be established, so identical missing paths
      return False (R30-2); real-file identity and the R29-1 basename rejection are
      unchanged.
    * cache honesty: a NON-NULL total_bytes claims a verified complete figure, so
      it must equal the sum of item bytes, carry measured:true, and have no
      unmeasured caches behind it — a false zero (total:0 over an unmeasured cache)
      is REJECTED (R30-1). A NULL total paired with measured:false is an HONEST
      "size unknown" and is ACCEPTED (the correctness scan doesn't hinge on a
      knowable informational size); a null total dishonestly claiming measured:true
      is REJECTED.
  certification/ci/win_acceptance.py
    * +5 regressions: false-zero (total:0 over unmeasured) REJECTED; verified total
      over unmeasured REJECTED; honest-unknown (null total) ACCEPTED; real report
      carries the honest two-axis schema and never a non-null total it didn't
      measure; _same_file identical-missing rejected / real confirmed / decoy
      rejected. ACCEPT 47 -> 52.
  tests/run_tests.py
    * +9 gate_selfcheck regressions (false-zero reject, honest-unknown accept,
      null-claiming-measured reject, verified-total-over-unmeasured reject, honest
      fully-measured accept, inconsistent known_subtotal reject; _same_file
      identical-missing reject, real-identity confirm, cert-naming-missing-fixture
      reject). _CACHE_OK updated to the measured:true shape. gate_selfcheck
      78 -> 87; grand total 823 -> 832.
  (failsafe/cli.py, batch.py unchanged — they already thread cache_ok; the new
   measured/known_subtotal/unmeasured fields are computed inside _cache_usage_block.)

RESULT
  Both blockers reproduced on real 5.2.3 BEFORE coding (above). After the fix, on
  real 5.2.3: mixed measured+unmeasured -> unmeasured preserved (bytes:null),
  measured:false, total_bytes:null, known_subtotal_bytes labelled; unmeasured-only
  -> NOT a verified zero; fully-measured -> total verified; a genuinely cache-free
  scene -> measured:true, total_bytes:0 (a legitimate verified zero still works);
  _same_file identical-missing=False, real-identity=True, diff-missing=False.
  Local 5.2.3 suite: 832 passed / 0 failed, SUITE_DONE expected=832 ok=yes, GATE
  PASS version-enforced (gate_selfcheck n=87). win_acceptance on the real 5.2.3
  INSTALLED extension (rebuilt failsafe-1.0.0.zip, reinstalled): 52/52, ACCEPT_DONE
  expected=52 ok=yes, GATE PASS; the honest certify path passes (the real fixture's
  own unmeasured cache -> null total -> accepted), the false-zero REJECTED, the
  honest-unknown ACCEPTED, _same_file traps behave. 0 real crash signatures.
  NOTE: the local four-version Mac matrix again could NOT run — the
  4.2.9/4.5.9/5.0.1 builds under ~/Downloads/blender_runtime_certification/ are
  still absent; only system 5.2.3 remains. Four-version coverage this round comes
  from Windows CI (downloads all four official builds).
  Windows CI run 46026889573 (headSha 3dab770 = R30 commit 4003ea5 + push toggle;
  branch tip 1aabfef is the clean revert, functionally identical) genuinely PASS,
  verified in the downloaded log artifacts — the SOLE four-version signal this
  round: 4x SUITE_DONE expected=832 ok=yes with gate_selfcheck n=87 on all four
  (4.2.9/4.5.9/5.0.1/5.2.3); ACCEPT_DONE 52/52 expected=52 ok=yes; honest certify
  PASS (invoked=27 missing_ev=[] mismatch=[]); every R30 trap behaved — false-zero
  (total:0 over unmeasured) REJECTED, verified-total-over-unmeasured REJECTED,
  honest-unknown (null total) ACCEPTED, the real report carries the two-axis
  schema, _same_file identical-missing=False/real=True/decoy=False; real-batch
  "ALL CHECKS PASSED"; 0 genuine crash signatures; all four jobs succeeded (so
  every gate step exited 0 = GATE PASS version-enforced).
  Independent review of the corrected commit (4003ea5) still required before
  certification is claimed restored. No merge, publication, or spending.


================================================================================
ROUND 31 — cache partial-measurement false number (per-file stat failure)
================================================================================
Independent review of 4003ea5: PARTIAL PASS. R30-2 CLOSED (_same_file rejects
missing files). R30-1 PARTIAL: unknown sizes are now represented honestly at the
report/gate layer, but the SOURCE size helpers could still produce a false
numeric measurement when an INDIVIDUAL file's stat failed.

R31-1  SIZE FAILURE CAN STILL PRODUCE A FALSE NUMBER
  cache_inspect._point_cache_bytes() did `except OSError: continue` per frame, and
  _dir_size() did the same per DirEntry.stat(). A single per-file failure dropped
  that file and returned a NUMERIC partial subtotal; report.py sees a numeric
  disk_bytes and treats the cache as fully measured (measured:true). So a true
  300 B stage with one unreadable file reported 200 B, and a wholly unreadable
  stage reported a false VERIFIED 0 B — the R30-1 vector, moved one level down
  from "whole measurement failed" to "one file's measurement failed".
  REPRODUCED on real Blender 5.2.3 (forced per-file stat/getsize failure over real
  files, exercising the REAL helpers): _dir_size 300 -> 200 (one fail) / 0 (all
  fail); _point_cache_bytes 300 -> 200 (one fail); genuine 0-byte file -> 0
  (correctly a measured zero, must be preserved).

FIX
  failsafe/cache_inspect.py
    * _dir_size(): a per-file stat/is_file OSError now RETURNS None (whole-dir
      total unknown) instead of `continue`. A genuine 0-byte file (st_size 0, no
      error) is a MEASURED zero and is summed normally — only a real measurement
      failure forces None.
    * _point_cache_bytes(): a per-frame getsize OSError now RETURNS None instead
      of `continue`. Same 0-byte-is-measured rule.
    * fluid aggregation (inspect_fluid_domain): a sub-cache directory that EXISTS
      but can't be fully measured now voids the whole fluid total (None), distinct
      from a stage that is legitimately ABSENT (feature off — skipped). The total
      is a verified figure only when >=1 stage measured AND no present stage went
      unmeasured. Covers the fluid-subdirectory partial-measurement case.
  tests/gate_check.py (R31-2 — companion at the gate)
    * valid_cli_scan now cross-checks the measured/unmeasured SUMMARY fields
      against the ACTUAL items: measured=True with any null-byte item, or an
      `unmeasured` count that disagrees with the number of null-byte items (either
      direction), or measured=False while every item is measured, is a
      contradictory report and is REJECTED. So even if a partial number ever
      surfaced as an item, a measured:true over it is caught at the gate too.

REGRESSIONS
  tests/run_tests.py gate_selfcheck_tests 87 -> 97 (grand total 832 -> 842):
    +4 R31-2 field-consistency (measured:true over null REJECTED; unmeasured-count
    mismatch REJECTED; measured:false over all-measured REJECTED; honest
    partial-unknown ACCEPTED) and +6 R31-1 size-helper (dir 300 B; dir one-fail
    None; dir all-fail None; pc 300 B; pc one-fail None; 0-byte measured zero).
  certification/ci/win_acceptance.py EXPECTED_ACCEPT_CHECKS 52 -> 56:
    +2 R31-2 contradiction rejections, +1 honest partial-unknown acceptance, +1
    direct repro on the REAL INSTALLED build's cache_inspect (full=200, one-fail
    None, all-fail None, 0-byte 0).
  R17-R30 protections preserved.

LOCAL (real Blender 5.2.3 only; the 4.2.9/4.5.9/5.0.1 runtime builds are absent
from the dev machine this round, so the four-version Mac matrix could NOT run):
  suite 842/0, SUITE_DONE expected=842 ok=yes, GATE PASS, gate_selfcheck n=97;
  acceptance 56/56, ACCEPT_DONE expected=56 ok=yes, GATE PASS; honest certify path
  intact (invoked=27 missing_ev=[] mismatch=[]); installed cache_inspect repro
  full=200 one_fail=None all_fail=None zero=0.
  Committed as 1258ffa.

RESULT — Windows CI run 46052074360 (headSha 53fa33b = 1258ffa + push-trigger
toggle; branch tip is the clean revert 4bcdafb + these notes, functionally
identical). GENUINELY PASS, verified in the downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=842 failed=0 total=842
    expected=842 consistent=yes ok=yes, each with GROUP_COUNT
    gate_selfcheck_tests n=97 (all 10 R31 regressions present and passing on every
    version);
  * ACCEPT_DONE version=5.2.3 passed=56 failed=0 total=56 expected=56 ok=yes;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]);
  * R31-2 traps: measured:true-over-null-item REJECTED, unmeasured-count-lie
    REJECTED, honest partial-unknown ACCEPTED; R31-1 installed cache_inspect repro
    full=200 one_fail=None all_fail=None zero=0;
  * real-batch "REAL BATCH PROOF: ALL CHECKS PASSED"; 0 genuine crash signatures;
    acceptance/install/real-batch ran only on 5.2.3 (matrix guard), all four jobs
    succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of the corrected commit (1258ffa) still required before
certification is claimed restored. No merge, publication, or spending.

================================================================================
ROUND 32 — ORPHANED-CACHE SIZE UNDERCOUNT + SYMLINK FALSE-ZERO (commit d9f0e5a)
================================================================================

BLOCKER R32-1 (independent review of 1258ffa, PARTIAL PASS). R31 closed the
per-file leak in _dir_size / _point_cache_bytes, but cache_inspect.scan_orphans_in_dir
still had `except OSError: pass` on an individual DirEntry.stat — it retained a
numeric (possibly 0) orphan size, which c25_orphan_files shows to customers as the
reclaimable figure. A true 300-byte orphan with one unreadable file reported 0.
ADDITIONAL: _dir_size used is_file(follow_symlinks=False), so a symlink to a
300-byte cache file measured 0 (Blender follows such symlinks on read).
HARDENING: the gate's R31-2 unmeasured-agreement check only fired on an int, so a
report could drop `unmeasured` to null and dodge it.

REPRODUCED on real Blender 5.2.3 BEFORE coding (monkeypatch real helpers over real
files): orphan one-stat-fail 300 -> 0; symlink _dir_size 0 (target 300); genuine
0-byte orphan -> 0 (must stay measured).

FIX, two layers:
(1) SOURCE (failsafe/cache_inspect.py). New _entry_file_bytes(de) shared by
_dir_size and scan_orphans: regular file -> st_size; symlink resolving to a regular
file -> target size via follow_symlinks=True (single-file stat, NO directory
traversal; dir/dangling symlinks return the _NOT_A_FILE sentinel and are skipped);
OSError -> None. scan_orphans_in_dir now voids an orphan group's `bytes` to None
the moment any file in it can't be measured, while ALWAYS counting `files`
(detection independent of size); a genuine 0-byte orphan stays a measured zero.
checks_cache c25 renders an unknown size as "unknown size — some files couldn't be
measured" instead of a false number (guards against sum(None)).
(2) GATE (tests/gate_check.py, R32-2). In certification mode cache_disk_usage must
state an explicit integer `unmeasured` whenever items are enumerated; a non-integer
(null/garbled) count is now rejected outright, closing the dodge around R31-2.

REGRESSIONS: +7 gate_selfcheck (orphan full/one-fail-None/detection-independent/
0-byte-measured/symlink-at-target; gate null-unmeasured REJECTED; honest explicit
unmeasured ACCEPTED) -> n=104, suite total -> 849. +2 win_acceptance (direct
installed-build orphan+symlink repro; gate null-unmeasured tamper) ->
EXPECTED_ACCEPT_CHECKS 58. R17..R31 protections preserved.

LOCAL 5.2.3: suite 849/0 GATE PASS (gate_selfcheck n=104); acceptance 58/58 GATE
PASS, honest certify invoked=27 missing_ev=[] mismatch=[]; installed cache_inspect
R32 repro full=300 fail=None zero=0 symlink=300 (after rebuild+reinstall — the
installed module is what acceptance imports). Mac four-version matrix NOT run
(4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46078748648 (headSha bcdfa18 = d9f0e5a + push-trigger
toggle; branch tip is the clean revert 3842b88 + these notes). GENUINELY PASS,
verified in the downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=849 failed=0 total=849
    expected=849 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=104 (all 7
    R32 regressions present and passing on every version);
  * ACCEPT_DONE version=5.2.3 passed=58 failed=0 total=58 expected=58 ok=yes;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]);
  * R32-1 installed cache_inspect repro full=300 fail=(None,1) zero=0 symlink=300;
    R32-2 null-unmeasured tamper REJECTED;
  * real-batch "REAL BATCH PROOF: ALL CHECKS PASSED"; 0 genuine crash signatures;
    all four jobs succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of the corrected commit (d9f0e5a) still required before
certification is claimed restored. No merge, publication, or spending.

================================================================================
ROUND 33 — SYMLINK RECLAIMABLE PROMISE + TEST FAIL-OPEN (commit 23466c3)
================================================================================

BLOCKER R33-1 (independent review of d9f0e5a, PARTIAL PASS). R32-1 closed for
unreadable orphans / 0-byte / detection-independence, R32-2 PASS. But the R32
symlink fix measured a symlinked cache file at its TARGET, and c25_orphan_files
presents orphan size as RECLAIMABLE space. Deleting an orphan symlink frees only
the link inode, not its (possibly shared/external) target — so the target's size
is a misleading reclaimable promise. REPRODUCED on real Blender 5.2.3 before
coding: an orphan symlink to a 300-byte EXTERNAL file reported 300 B reclaimable,
while os.lstat(link).st_size = 73 B is all that deleting the link would free.

BLOCKER R33-2. The symlink regressions FAILED OPEN: win_acceptance.py did
`except OSError: _sym = 300` (fabricated the expected answer) and run_tests.py
accepted `"skip"` as a pass, so a green Windows CI did not prove symlink handling
was exercised at all.

FIX:
(1) SOURCE (cache_inspect.py). _entry_file_bytes now returns None (UNKNOWN) for
ANY symlink — never the target size presented as occupied/reclaimable, never a
false 0. Both _dir_size (owned occupancy) and scan_orphans_in_dir (reclaimable)
read a symlinked cache file as unknown; the orphan is still DETECTED (files
counted), only its size is unknown. A genuine 0-byte regular file stays a measured
zero. checks_cache c25 renders this as "unknown reclaimable size — some files are
links or couldn't be measured, so the space they'd free can't be promised".
(2) TESTS (R33-2 — no fail-open). Removed `_sym = 300` and the "skip"-is-pass.
The symlink cases require a REAL symlink (assert symlink size None / external
symlink orphan reclaimable None) or the case FAILS as UNTESTED (not certified),
never fabricated. Added a platform-independent discriminating regression: a FORCED
os.symlink failure is reported uncreatable (False), never silently passed; plus an
external-target symlink orphan regression.

REGRESSIONS: gate_selfcheck 104 -> 106 (replaced the R32 symlink-at-target case
with symlink-size-unknown-None, external-symlink-orphan-reclaimable-None, and
forced-os.symlink-failure-reported-uncreatable); suite total -> 851. win_acceptance
58 -> 59 (forced-failure no-fail-open check; existing symlink/orphan check now
requires a real symlink -> None). R17..R32 preserved.

LOCAL 5.2.3: suite 851/0 GATE PASS (gate_selfcheck n=106); acceptance 59/59 GATE
PASS, honest certify invoked=27 missing_ev=[] mismatch=[]; installed repro
symlink_dir=None orphan_sym=(None,1) forced=False. Mac four-version matrix NOT run
(4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46097939150 (headSha 29e30be = 23466c3 + push-trigger
toggle; branch tip is the clean revert 105ba04 + these notes). GENUINELY PASS,
verified in the downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=851 failed=0 total=851
    expected=851 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=106;
  * ACCEPT_DONE version=5.2.3 passed=59 failed=0 total=59 expected=59 ok=yes;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]);
  * R33-2 forced-os.symlink-failure reported uncreatable (False=False) — no
    fail-open; R32-1/R33-1 installed repro full=300 fail=(None,1) zero=0
    symlink_dir=None orphan_sym=(None,1) — the symlink test GENUINELY RAN on the
    Windows runner (a real symlink was created and measured None, not skipped);
  * real-batch "REAL BATCH PROOF: ALL CHECKS PASSED"; 0 genuine crash signatures;
    all four jobs succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of the corrected commit (23466c3) still required before
certification is claimed restored. No merge, publication, or spending.

================================================================================
ROUND 34 — POINT-CACHE SYMLINK + HARDLINKED ORPHAN (commits 7409940, 4a4014d)
================================================================================

BLOCKERS (independent review of 23466c3, PARTIAL PASS; R33-1/R33-2 CLOSED).
R34-1: _point_cache_bytes used os.path.getsize, which FOLLOWS a symlink and
measures its target. An owned point-cache frame symlinked to an external file was
measured at the target and assigned to disk_bytes -> report.py could claim a
verified occupied total. The symlink conflation closed for _dir_size in R33-1 was
still open on this point-cache path. REPRODUCED on real 5.2.3 before coding: a
point-cache symlink to a 300 B external file reported 300.
R34-2: a HARDLINK is not a symlink, so scan_orphans measured a hardlinked orphan at
its full logical size and c25 presented it as reclaimable — but deleting that name
frees no blocks while another hard link survives. REPRODUCED: a 300 B hardlinked
orphan (st_nlink=2) reported 300 reclaimable; deleting it leaves the original.

FIX (source, cache_inspect.py):
- _point_cache_bytes: a symlinked frame (os.path.islink) returns None (unknown),
  never the followed target's bytes; regular/0-byte/stat-error behavior unchanged.
- new _orphan_reclaimable_bytes: voids an orphan group's reclaimable size to None
  when any file is a symlink OR has st_nlink > 1 (shared blocks) OR can't be
  stat'd; a single-link regular file is measured (0-byte -> measured zero);
  detection (files) stays independent. Owned-cache occupancy (_dir_size /
  _entry_file_bytes) still counts hardlinked blocks as occupied — reclaimable vs
  occupied distinction.

WINDOWS MATRIX CAUGHT A REAL BUG (first attempt, commit 7409940, run 46169552272):
the hardlinked-orphan regression FAILED on all four versions (bytes=300 not None),
and the gate correctly REJECTED it (SUITE_DONE failed=1 ok=no). Cause:
os.DirEntry.stat() does NOT populate st_nlink on Windows (returns 0 from the
directory-enumeration record), so the hardlink went undetected there — the R34-2
defect was unfixed on Windows. FIX (commit 4a4014d): _orphan_reclaimable_bytes
reads the link count from a FULL os.stat(de.path) (real count on NTFS and POSIX),
while the size still comes from DirEntry.stat() so the R32-1 forced-stat-failure
regression (which patches DirEntry.stat) is unchanged.

REGRESSIONS: gate_selfcheck 106 -> 111 (owned pc symlink -> None + regular pc
control; hardlinked orphan -> None + ordinary orphan control; forced os.link
failure reported uncreatable, no fail-open); suite total -> 856. win_acceptance
59 -> 60 (installed pc-symlink/hardlinked-orphan repro, real link required or
untested, forced os.link failure not fabricated). R17..R33 preserved.

LOCAL 5.2.3: suite 856/0 GATE PASS (gate_selfcheck n=111); acceptance 60/60 GATE
PASS, honest certify invoked=27 missing_ev=[] mismatch=[]; installed repro
pc_sym=None pc_reg=150 hardlink_orphan=(None,1) forced_link=False. Mac four-version
matrix NOT run (4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via
Windows CI.

RESULT — Windows CI run 46169990527 (headSha 4d4e00c = 4a4014d + push-trigger
toggle; branch tip is the clean revert a5d257f + these notes). GENUINELY PASS,
verified in the downloaded log artifacts (the FIRST R34 attempt's run 46169552272
is retained as evidence the matrix catches a real Windows-only gap):
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=856 failed=0 total=856
    expected=856 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=111;
  * all five R34 cases PASS on all four versions (pc symlink None, pc regular 150,
    hardlinked orphan None, ordinary orphan 170, forced os.link failure False);
  * ACCEPT_DONE version=5.2.3 passed=60 failed=0 total=60 expected=60 ok=yes;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]); installed repro
    pc_sym=None pc_reg=150 hardlink_orphan=(None,1) forced_link=False;
  * real-batch "ALL CHECKS PASSED"; 0 genuine crash signatures; all four jobs
    succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of the corrected commit (4a4014d) still required before
certification is claimed restored. No merge, publication, or spending.


================================================================================
ROUND 35 — LOGICAL SIZE ≠ GUARANTEED RECLAIMABLE PHYSICAL SPACE (R35-1)
================================================================================
BLOCKER (independent review of 4a4014d): _orphan_reclaimable_bytes() returned
st_size (logical file length) as "reclaimable" space for a single-link regular
file. st_size is NOT the physical space deleting the file frees: a sparse,
compressed, cloned, deduplicated or snapshotted file allocates far fewer blocks
than its logical length. c25_orphan_files presented that logical number to the
customer as reclaimable.

REPRO ON REAL BLENDER 5.2.3 (before coding), through the add-on's own
scan_orphans_in_dir over a real sparse orphan .bphys:
  logical st_size = 33,554,432 (32 MiB); st_blocks = 0 -> ~0 physical bytes;
  scan_orphans reports bytes=33,554,432 -> add-on shows "32.0 MB" reclaimable
  while deleting frees ≈0. Total overstatement.

FIX (commit 6128205):
- cache_inspect: _orphan_reclaimable_bytes -> renamed _orphan_logical_bytes. It
  still returns st_size for a CONFIRMED single-link regular file, but the value
  is documented and consumed as a LOGICAL size, never a reclaim promise.
- Point 4: require a CONFIRMED single link (st_nlink == 1). An unknown/zero count
  (some FUSE/network mounts report 0; a missing attribute now defaults to 0) is
  unverified -> size withheld (None), not assumed single-link. Was `nlink > 1`
  only, which accepted a 0/unknown count as a safe single file.
- checks_cache.c25: new _orphan_size_sentence states "Their combined logical size
  is X, though the space actually freed by deleting may be less (sparse, shared
  or compressed files)."; any None size -> "couldn't be measured". The hint no
  longer promises "reclaim space". Orphans are still DETECTED and warned about.
- st_blocks was considered and rejected as the fix: it is POSIX-only (os.stat
  omits it on Windows) and, even where present, ignores snapshots/clones/dedup,
  so it cannot GUARANTEE recovery. The honest-label approach the reviewer
  preferred is used instead. Symlink/hardlink -> None (R33-1/R34-2) preserved.
  Owned-cache OCCUPANCY (disk_bytes) is a separate "occupied" claim, left as is.

REGRESSIONS: gate_selfcheck 111 -> 116 (unknown/zero nlink -> None; confirmed
single link measured [control]; sparse orphan logical size reported; size
sentence states LOGICAL/never "reclaim"; any None -> unknown); suite total
856 -> 861. win_acceptance 60 -> 61 (installed-build repro of all of the above).
R17..R34 preserved.

LOCAL 5.2.3: suite 861/0 GATE PASS (gate_selfcheck n=116); acceptance 61/61 GATE
PASS, honest certify invoked=27 missing_ev=[] mismatch=[]; installed repro
unk=(None,1) one=300 sparse=33554432. Mac four-version matrix NOT run
(4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46195691970 (headSha a831276 = R35 fix 6128205 + the
push-trigger toggle; branch tip is the clean revert + these notes). GENUINELY
PASS, verified in the downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=861 failed=0 total=861
    expected=861 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=116;
  * all five R35 cases PASS on all four versions (unknown/zero nlink -> None;
    confirmed single link measured; sparse orphan logical size reported; size
    sentence logical-with-caveat; any None -> unknown);
  * ACCEPT_DONE version=5.2.3 passed=61 failed=0 total=61 expected=61 ok=yes;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]); installed repro
    unk=(None,1) one=300 sparse=33554432, logical-size customer sentence;
  * real-batch "ALL CHECKS PASSED"; 0 genuine crash signatures; all four jobs
    succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of commit 6128205 still required before certification is
claimed restored. No merge, publication, or spending.


================================================================================
ROUND 36 — CACHE INVENTORY NOT ANCHORED TO CHILD EVIDENCE (R36-1)
================================================================================
BLOCKER (independent review of 6128205): the gate (valid_cli_scan) verified that
cache_disk_usage was INTERNALLY consistent (R29-2/R30-1/R31-2/R32-2) but never
that it reflected the caches the scan actually enumerated. Unlike findings,
metadata and provenance — each matched against child-recorded evidence — the
cache inventory had NO recorded evidence to anchor to. So a report could replace
its real inventory with an internally-consistent but fabricated empty one
(enumerated=true, measured=true, total_bytes=0, known_subtotal_bytes=0,
unmeasured=0, items=[]) after the scan, leaving findings/evidence intact, and
certify.

REPRO ON REAL BLENDER 5.2.3 (before coding): built a saved scene with a Cloth
disk cache (real inventory = one enumerated Cloth item). Ran all 27 checks with a
recorder, built the real report, then swapped ONLY cache_disk_usage for the empty
block. Current valid_cli_scan(require_cache_verified=True) produced NO cache
rejection (tampered_cache_reasons=[]) — the fabricated empty inventory passed
every existing cache check. Gap confirmed.

FIX (commit 8b291e1):
- report.py: new cache_usage_evidence() returns the canonical cache_disk_usage
  block from an INDEPENDENT safe enumeration (same _enumerate_caches ->
  _cache_usage_block path the report uses), to be recorded inside the scan.
- win_acceptance instrumented child records that block to the .inv sidecar under
  'cache'; _evidence() returns it; _certify() passes it as cache_evidence.
- gate_check.valid_cli_scan: new cache_evidence param + _norm_cache (items
  compared order-independently, summary fields by stable repr). In certification
  mode the report's cache_disk_usage must EQUAL the recorded inventory, and ABSENT
  cache evidence is a hard failure (fail-closed). The internal-consistency checks
  stay as defence in depth.
- report.py text + HTML: "Cache disk usage" -> "Cache disk usage (logical file
  size)" with a note that logical bytes (st_size) are not physical blocks occupied
  or freed (reviewer's secondary note; no portable physical estimator built).
- The two honest-positive POSTs (unknown / partial) now set BOTH the report's
  cache_disk_usage AND the recorded evidence to the same block — a consistent
  honest scan — so they still certify; the R36-1 attack sets only the report.

REGRESSIONS: gate_selfcheck 116 -> 120 (anchor mismatch rejected; match accepted;
no-evidence fail-closed; cache-free empty==empty accepted); suite total 861 ->
865. win_acceptance 61 -> 64 (installed anchored-positive, fabricated-empty
reject, missing-evidence fail-closed). R17..R35 preserved.

LOCAL 5.2.3: suite 865/0 GATE PASS (gate_selfcheck n=120); acceptance 64/64 GATE
PASS, honest certify invoked=27 missing_ev=[] mismatch=[]; R36-1 installed checks
all pass; honest unknown/partial still accepted. Mac four-version matrix NOT run
(4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46199832754 (headSha 7b4348b = fix 8b291e1 + push-trigger
toggle). GENUINELY PASS, verified in the downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=865 failed=0 total=865
    expected=865 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=120;
  * all four R36-1 gate cases PASS on all four versions (mismatch rejected, match
    accepted, no-evidence fail-closed, cache-free empty==empty accepted);
  * ACCEPT_DONE version=5.2.3 passed=64 failed=0 total=64 expected=64 ok=yes;
  * three R36-1 installed-build checks PASS (real report cache_anchored True;
    fabricated empty swap rejected on the anchor; no-evidence rejected fail-closed);
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]); honest unknown +
    honest partial inventories still ACCEPTED;
  * real-batch "ALL CHECKS PASSED"; 0 genuine crash signatures; all four jobs
    succeeded (every gate step exited 0 = GATE PASS version-enforced).
Independent review of commit 8b291e1 still required before certification is
claimed restored. No merge, publication, or spending.


================================================================================
ROUND 37 — MALFORMED CACHE ITEMS SILENTLY DROPPED (commit 7bf5fad)
================================================================================

BLOCKER R37-1 (reviewer, on commit 8b291e1). The cache-inventory anchor added in
R36 compared the report's cache_disk_usage against the child-recorded evidence via
gate_check._norm_cache, which filtered items with `isinstance(i, dict)`. The cache
consistency sums (measured subtotal, null count) filtered the same way. So a report
could append a non-dict item (null, a string, any garbage) to
cache_disk_usage.items AFTER the child recorded genuine evidence: the normalised
inventory, the totals and the null count were all unchanged, the anchor still
matched, and the malformed entry rode into the customer-facing report uncompared.

REPRO on real Blender 5.2.3 (bpy.app.version_string "5.2.3 LTS"), BEFORE coding:
built a report whose cache_disk_usage equalled a real recorded inventory (one
unmeasured Cloth cache), then appended None and "sneaky-extra-cache" to the
report's items. _norm_cache(report) == _norm_cache(evidence) was True and
valid_cli_scan(require_cache_verified=True) raised ZERO cache objections -> the
malformed items slipped the gate. VULNERABLE confirmed.

FIX (commit 7bf5fad):
- gate_check._norm_cache: represent EVERY item and discard NONE. A dict item is
  normalised by its COMPLETE key/value content (order-independent), not just
  object/system/bytes; a non-dict item is kept as a distinct raw token. So an
  appended/dropped/altered item changes the normalised form instead of vanishing.
- gate_check.valid_cli_scan: in certification mode validate every enumerated item
  outright — a non-dict entry, or a dict with a non-string object/system or a
  missing/non-integer bytes, is REJECTED (R37-1), independent of the anchor (fires
  even when the evidence carries the same malformed item). Legitimate null byte
  sizes are preserved. Non-cert callers keep the defensive isinstance guards so a
  malformed item cannot crash the sum.
- RELIABILITY (reviewer's note, addressed): report.cache_usage_evidence()
  re-enumerated after the report built its own block — two enumerations that could
  in principle diverge and false-reject an honest report. The win_acceptance child
  now pins ONE authoritative enumeration: it enumerates once up front and makes
  cache_inspect.enumerate_caches return that snapshot, so cli._scan_current (the
  report) and report.cache_usage_evidence (the evidence) build from identical raw
  entries and can differ only through tampering. If enumeration genuinely FAILS
  (CACHE_FAIL_ATTACK), the raising function is left in place so the report still
  records the honest enumerated:false. A gate order-independence regression proves a
  different item order never false-rejects.

REGRESSIONS: gate_selfcheck 120 -> 128 (non-dict item rejected; string item
rejected; non-dict rejected even when evidence carries the same one [anchor-
independent]; missing-bytes rejected; string-bytes rejected; non-string-object
rejected; well-formed null bytes accepted; same inventory in reversed order
accepted); suite total 865 -> 873. win_acceptance 64 -> 66 (installed child that
appends a non-dict item, and one that appends a string item, to
cache_disk_usage.items after the scan — evidence intact — both REJECTED).
R17..R36 preserved.

LOCAL 5.2.3: suite 873/0 GATE PASS (gate_selfcheck n=128); acceptance 66/66 GATE
PASS (isolated install), both R37-1 installed checks pass, honest certify
invoked=27 missing_ev=[] mismatch=[], real report cache_anchored True, honest
unknown accepted. Mac four-version matrix NOT run (4.2.9/4.5.9/5.0.1 builds absent)
— four-version coverage via Windows CI.

RESULT — Windows CI run 46224751539 (headSha 9c94302 = fix 7bf5fad + push-trigger
toggle; branch tip is the clean revert + this doc). GENUINELY PASS, verified in the
downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=873 failed=0 total=873
    expected=873 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=128;
  * all 8 R37-1 gate cases PASS on every version (non-dict rejected; string
    rejected; non-dict rejected even when evidence carries the same one; missing-
    bytes rejected; string-bytes rejected; non-string-object rejected; well-formed
    null bytes accepted; reversed item order accepted), no R37-1 failure anywhere;
  * ACCEPT_DONE version=5.2.3 passed=66 failed=0 total=66 expected=66 ok=yes;
  * both R37-1 installed-build checks PASS (a child that appends a non-dict item,
    and one that appends a string item, after the scan are REJECTED);
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]); real report
    cache_anchored True; honest unknown inventory still ACCEPTED;
  * real-batch "ALL CHECKS PASSED (real subprocesses)"; 0 crash signatures; all
    four jobs succeeded (every gate step exited 0 = GATE PASS, version-enforced).
Independent review of commit 7bf5fad still required before certification is claimed
restored. No merge, publication, or spending.


================================================================================
AUTO-05 — BATCH WORKER OUTPUT DECODED AS UTF-8, NOT THE INTERPRETER CODEC. 2026-12-12.
================================================================================
Product fix, after certification closure on d232345. Owner-authorized ("fix the
encoding defect, add regression coverage, rerun the required CI tests and submit
the affected functionality for independent review"). Under §2.2.6 this reopens
certification ONLY for the touched area: the isolated batch path (failsafe/batch.py)
and its real multi-process proof. Every other certified area keeps its d232345
evidence; the gate (tests/gate_check.py), the capture wrapper and the workflow are
unchanged.

DEFECT. failsafe/batch.py subprocess_runner captured each worker with
subprocess.run(..., text=True): the parent decoded worker stdout/stderr with the
interpreter's preferred codec, errors="strict".
  * Inside Blender the parent runs in Python UTF-8 mode (Blender forces it; verified
    locally: sys.flags.utf8_mode=1 and preferred encoding utf-8 under LC_ALL=C and
    ISO8859-1 on 5.2.3 macOS; the Windows CI proof prints the parent's utf8_mode).
    There the codec is strict UTF-8, so ANY invalid UTF-8 byte in a worker's output
    (e.g. a non-UTF-8 file name byte echoed by Blender on Linux, or add-on noise)
    raised UnicodeDecodeError, caught as "could not run Blender on this file":
    a CLEAN file recorded as an error (exit 3). Fail-closed, but a false error.
  * In an interpreter NOT in UTF-8 mode the codec is the locale's (cp1252 on Windows,
    ISO-8859-x / ASCII elsewhere): non-ASCII worker output became mojibake, or raised
    for bytes the codec cannot map (cp1252 0x81/0x8D/0x8F/0x90/0x9D — e.g. inside the
    UTF-8 of U+3041), with the same false error.
  * Found while fixing: a payload that is valid JSON but not an object (e.g. [0])
    raised AttributeError out of scan_file_isolated and aborted the WHOLE batch
    instead of recording one file's error.
No path made a bad result certify: the result JSON is ASCII-only (json.dumps with
ensure_ascii), so the defect was false errors and mis-decoded diagnostics, not a
false pass.

FIX (failsafe/batch.py only):
  * subprocess_runner captures BYTES and decodes them with decode_child_output():
    UTF-8, invalid bytes replaced (U+FFFD). Replacement is confined to banner and
    diagnostic text, which never decides a verdict.
  * _extract_json validates the RESULT payload strictly: any non-ASCII character
    between the markers (including a U+FFFD left by an invalid byte) rejects it, and
    a payload that is not a JSON object is rejected. Rejected -> "scan produced no
    result" -> per-file error, exit 3. Never a pass, never a batch abort.
  * The child command is unchanged.

ACCEPTANCE CRITERION — DEVIATION, RECORDED FOR THE REVIEWER. Rev 15 wrote: "decoded
as strict UTF-8 … undecodable output becomes a per-file Couldn't verify". As
implemented, strictness applies to the RESULT payload (invalid or non-ASCII ->
per-file error), while undecodable bytes OUTSIDE the payload are tolerated. Reason:
strict decoding of Blender's own banner is exactly what produced the false error;
the banner carries no verdict. The inventory criterion is revised to match; the
reviewer is asked to challenge this choice.

REGRESSIONS (tests/run_tests.py batch_isolation_tests, +10 -> group 35, suite
1087 -> 1097). Each drives the REAL subprocess_runner on a REAL worker process
(tests/locale_cli.py py_emitter):
  1 UTF-8 worker output (hiragana, CJK, e-acute in a path) decoded exactly;
  2 clean worker with that output -> exit 0, no error;
  3 invalid UTF-8 in worker banner AND stderr -> still clean (not a false error);
  4 invalid UTF-8 byte INSIDE the payload -> error exit 3;
  5 non-ASCII inside the payload -> error exit 3;
  6 non-object JSON payload -> recorded error exit 3, no exception;
  7 abnormal exit with invalid/non-ASCII stderr -> error exit 3 naming the decoded
    detail;
  8 precondition: the locale child reports a NON-UTF-8 encoding;
  9 the REAL batch.py loaded in a plain Python under that non-UTF-8 locale (cli's
    exit constants stubbed with identical values; locale_cli.run_batch_runner):
    clean worker with non-ASCII output -> clean;
 10 same, the runner's decoded text is exact (no mojibake).
Real multi-process proof (certification/render_proof/real_batch_proof.py) Part 3:
a REAL child Blender scans a .blend named with hiragana/CJK/e-acute and first writes
raw invalid bytes (0xFF 0x81 0x9D) to stdout; the file must come back clean (exit 0)
with its exact name. The proof's marker and gate step are unchanged.

REVERSE-RUN (D1), local Blender 5.2.3 macOS, fix reverted to d232345's batch.py with
the new tests in place:
  * suite: 1092 passed / 5 FAILED (tests 3, 5, 6, 7, 10). Test 6 failed with the
    AttributeError batch abort; tests 3/7 with "could not run Blender … can't decode".
  * real proof: exit 1, "REAL BATCH PROOF: FAILED", the non-ASCII + invalid-byte file
    recorded as exit 3.
  Not discriminating on this host: test 9 (ISO-8859-1 maps every byte, so the
  unfixed code mis-decodes without raising — test 10 catches that); on the Windows
  runners the cp1252 child would raise on 0x81. Tests 1, 2, 4 pass on both (they
  pin behaviour that must not regress).
With the fix: suite 1097/1097 (SUITE_DONE … expected=1097, GATE PASS) and real proof
"ALL CHECKS PASSED (real subprocesses)", GATE PASS (marker), captured raw by
tests/capture_raw.py.

CI: four-version Windows run 48918247219 on the temporary branch a05-ci (head
37a6818; its code tree is byte-identical to this commit, only the workflow trigger
differed; branch deleted after). Every job succeeded; log content verified by
re-running the gate on the downloaded artifacts:
  * 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3: SUITE_DONE passed=1097 failed=0 expected=1097
    ok=yes, GATE PASS; all 10 AUTO-05 lines PASS on each version, and the locale
    child reports cp1252 (so tests 9/10 discriminate there: the unfixed code raises on
    0x81).
  * real_batch_win_5.2.3: "Parent Python utf8_mode = 1" (Blender forces UTF-8 mode on
    Windows too), "real-encoding: OK", ALL CHECKS PASSED (real subprocesses), GATE PASS.
  * acceptance 5.2.3: ACCEPT_DONE passed=138 expected=138 ok=yes (unchanged).
  Artifact SHA-256 are listed in the review handoff.

Not changed: gate_check.py, capture_raw.py, win_acceptance.py, the workflow. No merge,
publication, or spending.


================================================================================
CERTIFICATION CLOSURE (documentation only, after R54). 2026-12-11.
================================================================================
The certified code SHA is d23234548e336ddc06bbaaab7f4ab4bf2caeb44a (d232345, R54).

REVIEWS on d232345, both returning PASS with zero blockers:
  #1  Independent source review. Not verified by this reviewer: Windows/Blender
      execution, the CI artifact contents, or the CI-to-candidate tree.
  #2  A separate reviewer session, given a non-anchoring handoff. It verified by
      execution:
        - the tree diff 75a0ef7..d232345: only the temporary trigger differs, over
          87 files;
        - all 4 artifact SHA-256 digests;
        - gate re-runs of the extracted CI logs: 4x 1087/1087, acceptance 138/138,
          and the batch marker;
        - audit_declarations;
        - 984 single-field mutation probes: 981 invalid ones rejected, 3 no-ops
          accepted;
        - 11 targeted tests.
      It did not start a Blender run itself.

INDEPENDENCE LIMIT: both reviews came from the same reviewing system.

DECISION: the owner approved §2.2 and recorded closure.

CERT-07: the bounded matrix is now standalone, in
  certification/CERT07_THREAT_MODEL_MATRIX.md. It maps the 16 §2.3 classes to their
  mechanisms and named regressions, taken from the CI 48808318737 PASS labels; the
  gate self-check labels are identical on all four versions. It lists the evidence
  level per class:
    D1  a recorded reverse-run: R49-1/3, R51, R52, R53-1, and R54 (also confirmed
        at runtime in CI);
    D2  a builder-recorded pre-fix reproduction only: most earlier rounds.
  It also gives the explicit out-of-scope list and the known limits.

THIS COMMIT changes only documentation: the inventory, these notes and the matrix.
No executable code changed, and the certified code SHA stays d232345. The reopen rule
(§2.2.6) applies to any later certification-relevant code change.

PRODUCT FOLLOW-UP still outstanding: AUTO-05. failsafe/batch.py:106 decodes worker
stdout in the locale encoding (text=True). This is outside the certification gate
and unchanged.

================================================================================
ROUND 54 — CERTIFICATION LOGS CAPTURED AS RAW BYTES AT THE FIRST BOUNDARY
================================================================================

Independent source review of frozen candidate 0ed6521 (R53) = FAIL. R53-1 (locale-
independent strict gate read + CLI regressions) PASS by source inspection; R53-2 left a
workflow boundary weakness. Closure stays 0/2 and restarts on the R54 candidate. No
product-scope expansion, no gate redesign. No merge, publication, or spending.

R54-1 — windows-cert.yml captured every producer with
  `& blender … 2>&1 | Tee-Object -FilePath LOG -Encoding utf8NoBOM` after setting
  [Console]::OutputEncoding = UTF8Encoding($false). PowerShell DECODES native output
  and that encoding's decoder uses REPLACEMENT fallback (invalid bytes -> U+FFFD, no
  exception); Tee-Object RE-ENCODES. So the gate's strict UTF-8 read (R53-1) validated
  PowerShell's re-encoding, not the producer's bytes: an otherwise honest log containing
  an invalid UTF-8 byte would be laundered into valid UTF-8 and certify. (Established
  from source by the reviewer; runtime behaviour confirmed — see VERIFICATION.)
  FIX: new tests/capture_raw.py captures the producer with stdout+stderr merged into ONE
  pipe and writes every byte UNCHANGED to the log (echoing the same bytes to the
  console), exiting with the producer's own exit code (POSIX -N -> 128+N; start/write
  failure -> nonzero, so --exit-code fails closed). All four workflow capture sites
  (suite, install, acceptance, real-batch proof) use it; PowerShell never decodes a
  certification log. The R53 [Console]/$OutputEncoding settings on those steps are
  removed (nothing decodes there any more); producers still emit explicit UTF-8 (R53-2)
  and the gate still decodes strictly (R53-1). Gate unchanged.

REGRESSIONS (end-to-end, discriminating):
  * In-suite +5 (gate_selfcheck 337 -> 342): a real producer process -> the REAL
    capture wrapper -> the REAL gate CLI under a non-UTF-8 locale (tests/locale_cli.py
    capture()/py_emitter()): bytes kept exactly (0xFF, CRLF, NUL, merged stderr) with the
    exit code passed through; honest log ACCEPTED; the reviewer's case (honest log + one
    invalid byte) REJECTED for R53-1; an invalid byte on STDERR REJECTED; and a threat-
    model check that the SAME bytes after a replacing decode + re-encode certify.
  * win_acceptance +2 (136 -> 138): a REAL Blender producer through the wrapper —
    honest acceptance log ACCEPTED / one invalid byte REJECTED; bytes kept exactly and
    the Blender exit code passed through.
  * Windows CI step "R54 capture-boundary regression" on EVERY matrix version, through
    the ACTUAL PowerShell + real Blender: the pre-R54 pipeline (UTF8Encoding($false) +
    2>&1 | Tee-Object) is run and gated and its result RECORDED; the raw capture of the
    same output MUST be rejected (R53-1, raw 0xFF present) and the honest raw capture
    MUST be accepted (asserted; job fails otherwise). Summary line CAPTURE_REGRESSION in
    the uploaded capture_regression_<ver>.log.
  DISCRIMINATION (local): with capture_raw neutralized to the pre-R54 replacing
  decode/re-encode, exactly the 3 new in-suite negatives and both new acceptance checks
  FAIL (suite 1084/3, acceptance 136/2); the honest-log and threat-model checks pass.

COUNTS: gate_selfcheck 337 -> 342; suite 1082 -> 1087; win_acceptance 136 -> 138.

VERIFICATION: local Blender 5.2.3, every producer captured through tests/capture_raw.py
— suite 1087/0 gate PASS; isolated build+install+acceptance 138/138 gate PASS;
real-batch marker gate PASS; audit_declarations rc 0. Four-version Windows CI: run
48808318737, headSha 75a0ef7 on the TEMPORARY branch r54-ci (tree byte-identical to
this candidate — including the R54 workflow — except its own push trigger and these
CI-evidence doc lines; deleted after the run). All four jobs success; downloaded
artifacts CONTENT-verified, not job status:
  * R54 capture-boundary regression, real PowerShell + real Blender, EVERY version:
    "CAPTURE_REGRESSION old_pipeline_gate=0 old_log_has_U+FFFD=True
    new_capture_has_raw_0xFF=True new_capture_invalid_gate=1 new_capture_honest_gate=0"
    — the reviewer's source finding CONFIRMED AT RUNTIME (the pre-R54 PowerShell
    pipeline laundered the invalid byte into U+FFFD and the gate CERTIFIED it), and the
    R54 raw capture of the same output REJECTED for R53-1 while the honest raw capture
    was accepted;
  * every log strict-UTF-8 valid, no BOM; 4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|
    5.2.3> passed=1087 failed=0 total=1087 expected=1087 consistent=yes ok=yes with the
    matching summary; per version 5/5 R54, 9/9 R53 (child locale cp1252), 9/9 R52, 17/17
    R51 PASS, 0 FAIL lines, 0 tracebacks; ACCEPT_DONE version=5.2.3 passed=138 failed=0
    total=138 expected=138 ok=yes, 2/2 R54, 3/3 R53, 3/3 R52, 6/6 R51 PASS, 0 FAIL, 0
    tracebacks; real-batch marker exactly once; install FINISHED; every log re-gated
    locally with this candidate's gate_check.py = GATE PASS.
Artifact digests (GitHub): 4.2.9
sha256:5ac913d0ccbcb6a7e090eab94a52b0a57c65530a2989bcec9d1a899d29a26db5; 4.5.9
sha256:ada0d64db3a817b4709b256175ee9026b6d1db3e5330a18bbce19d56850c5def; 5.0.1
sha256:a4156c42eaf0acc5704566b827b36dee976386ae4a034a502606e36e9c1baf87; 5.2.3
sha256:6729ea8604d9c6b4ffdb47309eefa4a9ae284df547b2cfa8af6269e24fd26188. Independent
review required (closure 0/2 on this candidate). No merge, publication, or spending.


================================================================================
ROUND 53 — CERTIFICATION LOGS ARE STRICT UTF-8, INDEPENDENT OF THE MACHINE LOCALE
================================================================================

R52 candidate faa49cc received an independent source-review PASS (1 of 2). Before
review #2 the builder re-checked an item first reported against f68387b and not
addressed in R51/R52, reproduced it at faa49cc, and on the owner's instruction fixes it
here. faa49cc is SUPERSEDED; closure RESETS to 0/2 on the R53 candidate. No merge,
publication, or spending.

R53-1 — the gate CLI (tests/gate_check.py _main) read the log with
  open(path, "r", errors="replace"): the LOCALE encoding, undecodable bytes silently
  replaced. Under a non-UTF-8 locale (ISO-8859-1 / cp1252 — the Windows CI gate's
  Python runs with the runner's ANSI code page) the UTF-8 bytes of U+2028, NBSP and
  ZWSP decode to mojibake ("â€¨", "Â\xa0", "â€‹"): the R49-1 every-line-boundary rule
  and the R51-2 invisible-prefix opener never saw them. REPRO (faa49cc gate_check.py, an
  honest log + one contradictory SUITE_DONE … failed=1 … ok=no hidden after U+2028, or
  NBSP/ZWSP-prefixed): exit 1 under en_US.UTF-8 and C, exit 0 (CERTIFIED) under
  en_US.ISO8859-1. BUG-REPRODUCED. Invalid UTF-8 bytes were replaced, not rejected.
  FIX: read_log_strict(path) reads BYTES and decodes UTF-8 with errors="strict"; no
  newline translation (the classifier splits every line boundary, CRLF included); a
  non-UTF-8 or unreadable log is GATE FAIL (exit 1) in BOTH sentinel and marker modes,
  before any record is classified. The gate's own verdict output is explicit UTF-8
  (utf8_stdio), so quoting non-ASCII record text can never crash it on a narrow codec.

R53-2 — certification log PRODUCERS emit explicit UTF-8, and the remaining
  certification read boundaries were audited:
  * tests/run_tests.py, certification/ci/win_acceptance.py,
    certification/render_proof/real_batch_proof.py call gate_check.utf8_stdio() first
    (stdout/stderr reconfigured to UTF-8, backslashreplace for unencodable surrogates);
  * windows-cert.yml: PowerShell decodes native output as UTF-8 ([Console]::
    OutputEncoding/InputEncoding, $OutputEncoding), every Tee-Object writes
    -Encoding utf8NoBOM, and the job sets PYTHONUTF8=1 (the gate decodes strictly
    itself regardless);
  * win_acceptance CLI children: every --python-expr child is prefixed with a UTF-8
    stdio reconfigure, and the parent decodes captured stdout/stderr with
    encoding="utf-8", errors="strict" (was text=True = locale codec); the baseline-
    sidecar JSON is opened as UTF-8 (was locale); every ".code" sidecar is written as
    UTF-8 (reader was already UTF-8). The report and .inv evidence were already read
    as strict UTF-8; audit_declarations already read source as UTF-8.
  * AUDITED, NOT CHANGED (product code, outside the certification gate's read path):
    failsafe/batch.py subprocess_runner decodes a batch worker's stdout with text=True
    (locale codec). It feeds the product's batch JSON, not any log the gate reads; a
    product-side follow-up, recorded here so it is not lost.
  The existing CI logs (R52 run 48352347587) were already valid UTF-8 without a BOM, so
  making the producers explicit changes no honest log; it removes the locale dependence.

REGRESSIONS — in-suite +9 (gate_selfcheck 328 -> 337), all CLI-level: the REAL gate CLI
  run in a separate Python (sys.executable -I, so PYTHON* variables cannot enable UTF-8
  mode) under a NON-UTF-8 locale via the new shared tests/locale_cli.py (POSIX: first
  available ISO-8859-1 locale; Windows: the process ANSI code page). A precondition test
  REQUIRES the child to report a non-UTF-8 encoding; then: honest UTF-8 log with
  non-ASCII narration ACCEPTED; honest CRLF log ACCEPTED; U+2028-hidden, NBSP- and
  ZWSP-prefixed contradictory SUITE_DONE each REJECTED; one invalid UTF-8 byte REJECTED
  (R53-1); marker mode: honest log ACCEPTED, invalid UTF-8 REJECTED. win_acceptance +3
  (133 -> 136): the same CLI under the runner's non-UTF-8 locale on an acceptance-form
  log (honest ACCEPTED; U+2028/NBSP/ZWSP-hidden contradictory ACCEPT_DONE REJECTED), an
  invalid-UTF-8 acceptance log REJECTED, and a REAL Blender CLI child whose non-ASCII
  output round-trips through the strict UTF-8 decode.
  DISCRIMINATION: with read_log_strict reverted to the pre-R53 locale/replace read (and
  no utf8_stdio), exactly the 5 new in-suite negatives and both acceptance R53-1 checks
  FAIL (suite 1077/5, acceptance 134/2); the honest-log controls and the precondition
  still pass. (The R53-2 child round-trip is a positive end-to-end check; on a UTF-8
  macOS host it cannot discriminate.)

COUNTS: gate_selfcheck 328 -> 337; suite 1073 -> 1082; win_acceptance 133 -> 136.

VERIFICATION: local Blender 5.2.3 — headless suite 1082/0 (SUITE_DONE ok=yes), gate
PASS; isolated build+install+acceptance 136/136, gate PASS; real-batch proof marker gate
PASS; audit_declarations rc 0. Four-version Windows CI: run 48801156233, headSha 9b6834a
on the TEMPORARY branch r53-ci (tree byte-identical to this candidate — INCLUDING the
R53 workflow UTF-8 changes, which are part of the candidate — except its own push
trigger and these CI-evidence doc lines; deleted after the run). All four jobs success;
downloaded artifacts CONTENT-verified, not job status: every log strict-UTF-8 valid, no
BOM, no mojibake; 4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=1082 failed=0
total=1082 expected=1082 consistent=yes ok=yes with the matching "Blender <ver> | 1082
passed, 0 failed, 1082 total" summary; per version 9/9 R53 (the precondition reporting
the CLI child's locale encoding as cp1252 — i.e. the regressions ran under the exact
encoding that exhibited the defect), 9/9 R52 and 17/17 R51 checks PASS, 0 FAIL lines, 0
tracebacks; ACCEPT_DONE version=5.2.3 passed=136 failed=0 total=136 expected=136 ok=yes,
3/3 R53 (enc=cp1252), 3/3 R52 and 6/6 R51 checks PASS, 0 FAIL, 0 tracebacks; real-batch
marker exactly once; install FINISHED; every log re-gated locally with this candidate's
gate_check.py = GATE PASS. Artifact digests (GitHub): 4.2.9
sha256:f19a6cd801ce9826ca70f74fc75ddbf9a18441a5f235f67eaac8201b5316121d; 4.5.9
sha256:f27d88d913d8a5f6027c78745fce4f027ae087f3624d12991ddad5070c60d8c5; 5.0.1
sha256:38f9a62e0c81e971f6ce86143a0adcacaf2e890d7fa127fb890074c982ff1cb3; 5.2.3
sha256:67ce6c485539ce752e104ea9185d0a30aa6cd9b9ae475fa482bfd52ace56f21c. Independent
review required (closure 0/2 on this candidate). No merge, publication, or spending.


================================================================================
ROUND 52 — THE EVIDENCE ENVELOPE IS COMPLETE, CONSISTENT AND THE ONE AUTHORITATIVE SOURCE
================================================================================

Independent source review of frozen candidate dd707e5 (R51) = FAIL, one correction
required; the R51 foreign-key and Unicode-prefix corrections were judged implemented as
claimed. Closure stays 0/2 and restarts on the R52 candidate. Reviewer, not approver.
No merge, publication, or spending.

R52-1 — valid_cli_scan validated a supplied ``evidence_envelope`` for EXTRA keys only.
  It neither required the six recorder fields nor compared them with the evidence
  arguments the gate actually used, so the shared validator did not establish envelope
  integrity. REPRO (dd707e5, genuine 5.2.3 pair, every other argument honest and
  unchanged): evidence_envelope={} -> certified; envelope schema=false beside
  evidence_schema=1 -> certified; envelope invocations short by one -> certified.
  BUG-REPRODUCED. (The acceptance adapter extracted its arguments from that same
  envelope, which masked it there, but the validator itself did not enforce it.)
  FIX (tests/gate_check.py):
  * a SUPPLIED envelope must be COMPLETE — all of invoked/findings/meta/provenance/
    cache/schema present (missing -> R52-1) — and CONSISTENT: each separately supplied
    evidence argument must be TYPE-EXACTLY the envelope's own field (_typed_equal: no
    1/True/1.0/"1" collapse, (type,key)-matched dict keys, float sign compared, ABSENT
    equals only ABSENT); an omitted argument beside a present field, or any differing
    value, is rejected (R52-1). Closed key set (R51-1) unchanged.
  * ONE authoritative source: new ``valid_cli_scan_envelope(rc, text, envelope,
    expected_ids, **kw)`` takes EVERY evidence field from the raw envelope (absent field
    -> ABSENT; non-object -> no fields) and supplies the envelope itself; it refuses
    (TypeError) any evidence argument passed alongside. win_acceptance._certify now
    calls it with the RAW envelope the child wrote — the adapter no longer extracts
    fields separately.
  Not changed: an OMITTED envelope remains a valid optional declaration for direct
  validator callers (in-suite unit tests); the certification path (acceptance) always
  supplies it through the single-source entry point.

REGRESSIONS — in-suite +9 (gate_selfcheck 319 -> 328): six CONTROLLED negatives
  through the new _ctl_env helper (registered with the AST call-site audit) that change
  ONLY the envelope on a full-certification baseline — the reviewer's {} and
  schema=false cases, a missing cache field, invocations short by one, a different
  provenance file, a meta key retyped int 1 -> "1"; validator unit tests: the
  single-source entry point accepts a complete consistent envelope in full mode, refuses
  a second evidence argument, rejects a null envelope. The R51-1 envelope unit tests
  were moved onto the same full-mode, argument-consistent baseline (their old positive
  control used a placeholder envelope that R52-1 now correctly rejects).
  win_acceptance +3 (130 -> 133) on the REAL installed build: through the single-source
  adapter, an envelope missing its cache field and an emptied envelope are each REJECTED
  (controlled); at the shared validator, the honest envelope certifies while {} /
  schema=false / invocations-short envelopes beside unchanged arguments are rejected.
  DISCRIMINATION: with the completeness + consistency checks neutralized, exactly the
  6 new controlled in-suite negatives and all 3 new acceptance checks FAIL (suite
  1067/6, acceptance 130/3); with the fix all pass.

COUNTS: gate_selfcheck 319 -> 328; suite 1064 -> 1073; win_acceptance 130 -> 133.

VERIFICATION: local Blender 5.2.3 — headless suite 1073/0 (SUITE_DONE ok=yes), gate
PASS; isolated build+install+acceptance 133/133, gate PASS; audit_declarations rc 0
(NON-STRUCTURED=[] in both layers). Four-version Windows CI: run 48352347587, headSha
32360de on the TEMPORARY branch r52-ci (code tree byte-identical to this candidate;
differs only by its own push trigger and these CI-evidence doc lines; deleted after the
run). All four jobs success; downloaded artifacts CONTENT-verified, not job status:
4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=1073 failed=0 total=1073
expected=1073 consistent=yes ok=yes with the matching "Blender <ver> | 1073 passed, 0
failed, 1073 total" summary; per version 9/9 R52 and 17/17 R51 checks PASS, 0 FAIL
lines, 0 tracebacks; ACCEPT_DONE version=5.2.3 passed=133 failed=0 total=133
expected=133 ok=yes, 3/3 R52 and 6/6 R51 checks PASS (the shared-validator check:
honest envelope accepted, {} / schema=false / invocations-short each rejected), 0 FAIL,
0 tracebacks; real-batch marker exactly once; install FINISHED; every log re-gated
locally with this candidate's gate_check.py = GATE PASS. Artifact digests (GitHub):
4.2.9 sha256:5dfe91dc5de5c26661e5ed07326fcb6d1fe698d8dbeec638166e413617abfec1; 4.5.9
sha256:42cf1b5522092b0d92236422f7cb28f18b1ef3c56f3510362f6718fb5ef2b733; 5.0.1
sha256:c01eabd5f0f4387da80f79570e9532eb52adf3c553cce68a0f484d9dd1e97111; 5.2.3
sha256:318a7d1b8672dc28c2f23c74d510fb02782e478b4c52b190fd39e702fe61c881. Independent
review required (closure 0/2 on this candidate). No merge, publication, or spending.


================================================================================
ROUND 51 — CLOSED SCHEMA KEY SETS (REPORT + EVIDENCE); INVISIBLE/UNICODE-SPACE RECORD OPENERS
================================================================================

Review #2 of frozen candidate f68387b = FAIL, 2 blockers (both reproduced on the genuine
5.2.3 pair / log). Closure stays 0/2 and restarts on the R51 candidate. Reviewer, not
approver. No merge, publication, or spending.

R51-1 — schema-foreign keys certified (§2.2.4 single-field invalid mutation). ONE key
  the production schema never emits, added to a genuine certifying report/evidence pair,
  certified in full certification mode: report top level ("certified": true, "errors":
  [..]), a report check ("error": "check crashed", "status_override": "PASS"), the
  evidence envelope ("tampered": true), provenance ("blender_hash": null), a meta entry
  ("display_alt": 123). The gate already treated schema-foreign keys as tamper signals
  elsewhere (top-level "error" R44-3, finding key set R43-1, summary buckets R40-1,
  anchored cache block R36-1/R43-3) but read only the fields it needed everywhere else.
  FIX (tests/gate_check.py): CLOSED key sets from the production schemas —
  _REPORT_KEYS / _CHECK_KEYS (report.py build_json_report) checked in
  valid_cli_report; _PROVENANCE_KEYS and _META_KEYS checked in valid_cli_scan; a new
  OPTIONAL ``evidence_envelope`` declaration (ABSENT/SUPPLIED via the one
  _container_decl classifier; null / non-object malformed) checked against
  _ENVELOPE_KEYS. win_acceptance._certify passes the RAW envelope the child wrote. Any
  key outside its set is rejected (R51-1); top-level "error" keeps its R44-3 message.
  Missing keys remain covered by the existing per-field rules.

R51-2 — the sentinel opener skipped only space/tab. A contradictory (or a DUPLICATE)
  SUITE_DONE/ACCEPT_DONE indented with NBSP, a zero-width space, a BOM, U+3000 or a word
  joiner — rendered as blank indentation — was neither a strict record nor an opener and
  was IGNORED beside the genuine one (R48-2 / R49-1 broken for the sentinel only: the
  summary's count-shape opener and the marker's "contains" opener were not affected).
  FIX: ONE prefix class _OPENER_PREFIX = every Unicode whitespace character
  (str.isspace) + every format character (category Cf), shared by the sentinel opener
  and the summary lead-in openers. Strict record patterns keep [ \t]*, so such a line is
  MALFORMED and fatal, never accepted. "INVALID_SUITE_DONE" stays ignored (R46-2).

REGRESSIONS — in-suite +17 (gate_selfcheck 302 -> 319): R51-2 five prefixed
  contradictory SUITE_DONE records (NBSP/ZWSP/BOM/U+3000/U+2060), an NBSP duplicate
  sentinel, a ZWSP summary lead-in, a ZWSP contradictory ACCEPT_DONE, and the positive
  control (invisible-prefixed narration without a keyword still accepted); R51-1 four
  CONTROLLED _ctl negatives (top-level / check / provenance / meta extra key) and four
  envelope validator unit tests (exact six keys accepted; extra key, null, array
  rejected). win_acceptance +6 (124 -> 130) on the REAL installed build's genuine pair:
  five CONTROLLED _ctl_report negatives (top-level / check / envelope / provenance / meta
  extra key) and the ACCEPT_DONE ZWSP/NBSP contradictory-record check.
  DISCRIMINATION: with the two fixes neutralized (_OPENER_PREFIX = [ \t]*, key sets
  accept-all; same API), exactly the 13 new in-suite negatives and all 6 new acceptance
  checks FAIL (suite 1051/13, acceptance 124/6); with the fixes all pass.

WORDING (review #2 non-blocker): "every negative test is controlled" overstated CERT-04.
  The precise statement is CERT-04's: every report/evidence/cache TAMPER negative is
  controlled; genuine validator unit tests (e.g. R45-3 text-level duplicate keys, R49-3
  and R51-1 optional-declaration forms) and methodology self-tests remain direct _rej.

NOT CHANGED (review #2 non-blockers, recorded): mutation_decl treats 0.0 -> -0.0 as no
  change (no floats in the certified schemas); ``Mutation._frozen`` is private by
  convention only (no caller touches it); the gate CLI cannot express an ABSENT exit
  code (omitting --exit-code fails closed); the real exit code is not cross-checked
  against the report's ``overall`` when the .code sidecar is absent (two-field).

COUNTS: gate_selfcheck 302 -> 319; suite 1047 -> 1064; win_acceptance 124 -> 130.

VERIFICATION: local Blender 5.2.3 — headless suite 1064/0 (SUITE_DONE ok=yes), gate
PASS; isolated build+install+acceptance 130/130, gate PASS; audit_declarations rc 0
(NON-STRUCTURED=[] in both layers). Four-version Windows CI: run 48349817747, headSha
0e0cf6a on the TEMPORARY branch r51-ci (code tree byte-identical to this candidate;
differs only by its own push trigger and these CI-evidence doc lines; deleted after the
run). All four jobs success; downloaded artifacts CONTENT-verified, not job status:
4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=1064 failed=0 total=1064
expected=1064 consistent=yes ok=yes with the matching "Blender <ver> | 1064 passed, 0
failed, 1064 total" summary; per version 17/17 R51 checks PASS, 0 FAIL lines, 0
tracebacks; ACCEPT_DONE version=5.2.3 passed=130 failed=0 total=130 expected=130 ok=yes,
6/6 R51 checks PASS (the five controlled negatives each base=True single_cause=True
undeclared=[] unchanged=[] badval=[] rejected=True), 0 FAIL, 0 tracebacks; real-batch
marker exactly once; install FINISHED; every log re-gated locally with this candidate's
gate_check.py = GATE PASS. Artifact digests (GitHub): 4.2.9
sha256:95aceb2ed47eca2edf0191c1ad6c40641dfb88346303e02b4fa2779e322de572; 4.5.9
sha256:564dd526d9ae1f72b06528df47cca60c5adc0dd115286eaa44750edf6548ab57; 5.0.1
sha256:219f17b2ba1deb73e7b6692783f60a78466ae4412c9ffc2abc1fe5eaf56563e5; 5.2.3
sha256:234a858b319ff8d284dbb37eb6d0ba4c1ad62b5dec0126f5acca14c3261f7605. Independent
review required (closure 0/2 on this candidate). No merge, publication, or spending.


================================================================================
ROUND 50 FOLLOW-UP — VERIFY DIAGNOSTICS NO LONGER EXPOSE THE DECLARATION SNAPSHOT
================================================================================

FROZEN CANDIDATE b717dba (R50) = PARTIAL PASS on independent review: R50-1 PASS by
source inspection; inventory and threat-model updates verified at the frozen SHA. ONE
remaining R50-2 encapsulation defect. No redesign, no scope or threat-model expansion.
Closure remains 0/2. Reviewer, not approver. No merge, publication, or spending.

R50-2 (follow-up) — verify()'s value_mismatch diagnostics returned the declaration's
  private snapshot value BY REFERENCE (and the observed value by reference into the
  caller's after-state). REPRO (b717dba): d=Mutation({P("item"):{"bytes":1}});
  ok,diag=verify({}, {"item":{"bytes":-1}}, d); diag["value_mismatch"][0][2]["bytes"]=-1;
  verify({}, {"item":{"bytes":-1}}, d)[0] -> True. BUG-REPRODUCED.
  FIX (tests/mutation_decl.py): each value_mismatch entry now carries DEEP COPIES of
  the observed and the expected value. Nothing in the module hands out a reference to
  the snapshot any more (``changes`` copies; ``paths()`` returns immutable tuples;
  ``__repr__`` is text).
  REGRESSIONS (+2 in-suite): the reviewer's case — editing the reported expected value
  leaves the declaration intact (second verify still fails; the original value still
  verifies); editing the reported observed value leaves the caller's after-state
  intact. All earlier regressions preserved.

AST AUDIT LIMITATION (clarified per review, in tests/audit_declarations.py): it is a
SYNTACTIC coverage check — a plain-name argument is accepted without resolving its
binding and no declaration content is checked. It shows every helper call site was
migrated to the structured form, not that any declaration is correct; the stronger
guarantee is the RUNTIME verify() inside every helper (TypeError on a non-Mutation;
every declared path and value checked against the actual mutation).

COUNTS: gate_selfcheck 300 -> 302; suite 1045 -> 1047; win_acceptance unchanged at 124.

VERIFICATION: local Blender 5.2.3 — headless suite 1047/0 (SUITE_DONE ok=yes), gate
PASS; isolated build+install+acceptance 124/124, gate PASS; real-batch marker gate PASS.
Four-version Windows CI: run 48064678759, headSha 0d5cfc0 on the TEMPORARY branch r50b-ci
(code tree byte-identical to this candidate; differs only by its own push trigger and
these doc lines; deleted after the run). All four jobs success; downloaded artifacts
content-verified: 4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=1047 failed=0
total=1047 expected=1047 consistent=yes ok=yes, per version 13/13 R50 (incl. both new
diagnostic-copy regressions) and 34/34 R49 checks PASS, 0 FAIL/ERROR, 0 tracebacks;
ACCEPT_DONE version=5.2.3 124/124 ok=yes, 0 FAIL; real-batch marker exactly once, gate
PASS; install FINISHED; every log re-gated locally = PASS. Artifact digests in the review
handoff. Independent review required. No merge, publication, or spending.


================================================================================
ROUND 50 — MARKER RECORDS THROUGH THE CONSOLIDATED CLASSIFIER; IMMUTABLE SNAPSHOT DECLARATIONS; CALL-SITE COVERAGE AUDIT
================================================================================

FROZEN CANDIDATE e2d0ec2 (R49) = FAIL on independent review (closure 0/2). R49's three
fixes were judged sound from source; TWO remaining defects, both reproduced against
e2d0ec2 before fixing. The architecture is preserved and the threat model is NOT
expanded (both fixes sit inside existing classes 4 and 14). The two-review closure
clock RESETS to 0/2 on the R50 candidate. Reviewer, not approver. No merge,
publication, or spending.

R50-1 — require_marker STAYED OUTSIDE THE CONSOLIDATED RECORD CLASSIFIER.
  BLOCKER: require_marker asked only whether ANY line was an exact marker record, so a
    contradictory second marker record beside a genuine one was ignored.
  REPRO (e2d0ec2): require_marker("ALL CHECKS PASSED\nALL CHECKS PASSED is FALSE\n",
    "ALL CHECKS PASSED", exit_code=0) -> ok=True. BUG-REPRODUCED.
  FIX: the marker goes through ``_classify_records`` like the sentinel and summary:
    STRICT = the whole line (surrounding whitespace aside) is exactly the marker or the
    marker + one explicitly permitted suffix; OPENER = any line CONTAINING the marker
    text; a non-strict opener line is a malformed/contradictory marker record (fatal,
    R50-1); the strict record must be UNIQUE; every Python line boundary delimits a
    line. The honest real-batch log carries the marker exactly once (verified locally
    and in CI), so it still certifies.
  REGRESSIONS (+5 in-suite): the reviewer's case REJECTED; genuine suffixed batch
    marker + contradictory marker line REJECTED; duplicated marker REJECTED;
    contradictory marker after \u2028 REJECTED; single genuine marker ACCEPTED.

R50-2 — Mutation STORED DECLARED VALUES BY REFERENCE.
  BLOCKER: Mutation._add kept the caller's object, so modifying it after declaring it
    (including a mutation that installs and then edits the very object it declared)
    silently rewrote the expected value and verify() followed it.
  REPRO (e2d0ec2): item={"bytes":1}; decl=Mutation({P("item"): item});
    item["bytes"]=-1; verify({}, {"item": item}, decl) -> success. BUG-REPRODUCED.
  FIX (tests/mutation_decl.py): every declared value is DEEP-COPIED at declaration
    time into a private snapshot (also through ``|``); ``changes`` returns a fresh deep
    copy on each access; the instance (``__slots__``) refuses attribute assignment and
    deletion after construction; ``verify`` compares against the private snapshot.
  REGRESSIONS (+5 in-suite): the reviewer's case FLAGGED; editing the ``changes`` view
    does not alter the declaration; attribute assignment refused; a ``|``-combined
    declaration is snapshotted; through the REAL ``_ctl`` helper, a mutation that edits
    the declared object itself is FLAGGED.

CALL-SITE COVERAGE (reviewer: "complete call-site coverage ... unverified"). New
tests/audit_declarations.py (plain Python, no Blender) parses both layers and
classifies the declaration argument of EVERY call to a controlled-negative helper.
Result: run_tests.py 84 calls (Mutation 55, _cl 20, _cle 1, unions 3, names 4),
win_acceptance.py 54 calls (Mutation 35, _rcl 7, _ccl 3, names 8); NON-STRUCTURED = []
in both; exactly one deliberate R49-2 string-refusal probe per layer. "names" are
wrapper parameters or variables bound to Mutation/_cl/_rcl/expand, and the runtime
verify() refuses anything else with a TypeError. This runs as a fail-closed in-suite
check (+1), so coverage is re-proven on every version.

COUNTS: gate_selfcheck 289 -> 300 (R50-1 +5, R50-2 +5, audit +1); suite 1034 -> 1045;
win_acceptance unchanged at 124.

VERIFICATION (R50): local Blender 5.2.3 — headless suite 1045/0 (SUITE_DONE ok=yes),
gate PASS; isolated BLENDER_USER_RESOURCES build+install+acceptance 124/124
(ACCEPT_DONE ok=yes), gate PASS; real-batch proof through the new marker classifier,
gate PASS.
Four-version Windows CI: run 47961559418, headSha 2c4ed82 on the TEMPORARY branch r50-ci
(code tree byte-identical to this candidate; differs only by its own push trigger and
these doc lines; deleted after the run). All four jobs success; downloaded artifacts
content-verified: 4x SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=1045 failed=0
total=1045 expected=1045 consistent=yes ok=yes, per version 11/11 R50 and 34/34 R49
checks PASS (AST audit "complete"), 0 FAIL/ERROR lines, 0 tracebacks; ACCEPT_DONE
version=5.2.3 124/124 ok=yes, 0 FAIL; real-batch marker present exactly once and gated
through the new classifier = PASS; install FINISHED; every log re-gated locally = PASS.
Artifact digests (GitHub): 4.2.9 sha256:248a26a9...af17f, 4.5.9 sha256:9b8c95ed...86f24,
5.0.1 sha256:7b5fabfe...792a3f, 5.2.3 sha256:63adb081...9fe58 (full values in the
review handoff). Independent review of this candidate required. No merge, publication,
or spending.


================================================================================
ROUND 49 — CONSOLIDATED VALIDATION: ONE RECORD CLASSIFIER (MALFORMED SUMMARIES FATAL); STRUCTURED VALUE-CARRYING MUTATION DECLARATIONS END-TO-END; ABSENT vs MALFORMED OPTIONAL DECLARATIONS
================================================================================

FROZEN CANDIDATE 42e46ba (R48) = FAIL on independent review (certification closure
0/2). THREE required fixes, all reproduced against the real R48 gate module before
fixing. The reviewer also required the validation architecture to be CONSOLIDATED
rather than patched again; R49 does that. The two-review closure clock RESETS to zero
on the R49 candidate. Reviewer, not approver. No merge, publication, or spending.

ARCHITECTURE (the consolidation). Rules that had grown one patch per round now sit
behind three single mechanisms, each used by every caller:
  (A) tests/gate_check.py ``_classify_records`` — ONE line classifier for EVERY
      completion-record kind (SUITE_DONE/ACCEPT_DONE sentinel AND the "N passed, M
      failed, T total" summary): a line is a STRICT record, or — if it matches that
      kind's "opener" patterns, i.e. it presents itself as that record — a MALFORMED
      record, which is fatal; all other lines are ignored. R48-2 had built this for the
      sentinel only.
  (B) tests/gate_check.py ``ABSENT`` + ``_exit_decl`` / ``_container_decl`` — ONE
      optional-declaration classifier. Every optional input (process exit code for
      evaluate_log/require_marker, child-written declared exit code, and
      valid_cli_scan's report_meta / provenance / cache_evidence / evidence_schema, plus
      the required returned_findings container) is either ABSENT (not supplied — the
      default sentinel) or SUPPLIED, and a supplied value — an explicit None included —
      must be well-formed. No code path reads None as "absent" any more.
  (C) tests/mutation_decl.py — ONE structured mutation-declaration module shared by
      BOTH test layers (tests/run_tests.py and certification/ci/win_acceptance.py). It
      replaces the two duplicated _diff_paths/_render/_single implementations.

R49-1 — MALFORMED / CONTRADICTORY SUMMARY RECORDS BESIDE HONEST ONES WERE INVISIBLE.
  BLOCKER: SUMMARY_RE is strict and end-anchored, but evaluate_log only iterated its
    MATCHES — a line like "Blender 5.2.3 LTS | 953 passed, 1 failed, 954 total INVALID"
    (or a truncated / indented / foreign-lead-in copy, or a forged acceptance summary
    with a trailing clause) simply did not match, so it sat beside the honest summary
    and sentinel unseen. The R48-2 malformed-record rule covered the sentinel only.
  REPRO (real R48 gate, 42e46ba): honest suite log + each of the above -> ok=True;
    honest acceptance log + "Windows functional acceptance: 117 passed, 1 failed, 118
    total -- FORGED" -> ok=True; a duplicated summary line -> ok=True. BUG-REPRODUCED.
  FIX: the summary goes through ``_classify_records`` with ``_SUMMARY_OPENERS``: a line
    presents itself as a summary if it opens with either recognized lead-in (the
    suite's "Blender <ver> ... |", acceptance's "Windows functional acceptance:") OR
    carries the count shape "N passed, M failed, T total" anywhere (case-insensitive).
    Any such line that is not a strict record is a malformed summary and rejects the
    log (R49-1); the summary must also be UNIQUE. Blender's real banner ("Blender 5.2.3
    LTS (hash ...)", no "|") and acceptance's header ("Windows functional acceptance —
    Blender ...", no ":") are not openers, so honest logs still certify — verified on
    the real suite and acceptance logs, locally and on all four CI versions.
    HARDENING (found in builder self-review, same class): the classifier splits on
    EVERY Python line boundary (``str.splitlines`` — \n, CRLF, lone \r, \v, \f,
    \x1c-\x1e, \x85, \u2028, \u2029), not only \n. Under the R48 MULTILINE regexes a
    record placed after a vertical tab or a Unicode line separator ("note\u2028SUITE_DONE
    ... ok=no INVALID") was mid-line, so it was neither a record nor malformed — while
    many viewers render it as its own line. REPRO: R48 gate -> ok=True; R49 -> rejected.
    CRLF is one boundary, so Windows logs classify exactly as before.
  REGRESSIONS (+10 in-suite): four malformed-summary variants beside an honest log
    REJECTED; forged acceptance summary REJECTED; duplicate summary REJECTED; a
    contradictory sentinel after \u2028 REJECTED; a contradictory summary after \v
    REJECTED; honest log with real banner+header ACCEPTED; honest acceptance log
    ACCEPTED.

R49-2 — DECLARATIONS WERE RENDERED STRINGS AND NAMED PATHS ONLY, NEVER VALUES.
  BLOCKER: R48-3 made the DIFF structured but kept the DECLARATION as dotted strings
    compared after rendering (with a collision guard), and a declaration named only
    PATHS. For a container ADDITION or REPLACEMENT the diff reports the container's own
    path, so whatever the mutation put INSIDE it was compared against nothing: an
    appended cache item {"object":..,"system":..,"bytes":null,"SMUGGLED":true} declared
    as items[len]+items[1] passed single-cause, the smuggled field riding under the
    declared path.
  REPRO: the in-suite and installed checks below compute the changed-path set of that
    tamper and show it EQUALS the declared path set (``paths_equal=True`` in the
    acceptance log) — i.e. a paths-only check accepts it. BUG-REPRODUCED.
  FIX (tests/mutation_decl.py, used by both layers): paths are STRUCTURED TUPLES built
    only by constructors (P/K/I/LEN); a string, a bare int or a bool segment is REFUSED
    (TypeError) — there is no string parser, so rendered text can never be compared. A
    ``Mutation`` maps each structured path to an INDEPENDENTLY STATED post-mutation
    value (GONE = removed). ``verify(before, after, decl)`` requires the type-sensitive
    diff to be nonempty, to EQUAL the declared path set, AND the value at every declared
    path to be TYPE-EXACTLY the declared value — so the full content of an added or
    replaced container is compared. ``render`` is diagnostics-only. Every controlled
    negative in both layers (77 in-suite sites, 44 installed sites) was migrated to
    value-carrying declarations; the cache helpers became ``_cl/_clr/_cle`` (in-suite)
    and ``_rcl/_ccl`` (installed) taking ``name=value`` leaves expanded against the
    honest block (``md.expand``), so an items list declares its LEN and every
    changed/added/removed element with its full content.
  REGRESSIONS (+8 in-suite, +3 installed): smuggled field in an ADDED item FLAGGED (path
    set matched, value did not) with its clean twin as positive control (both layers);
    a container REPLACEMENT carrying an extra element FLAGGED; a scalar mutated to a
    value other than declared FLAGGED; declared values are TYPE-exact (int 3 vs 3.0
    FLAGGED); a string path-set declaration REFUSED (both layers); P() refuses an
    ambiguous bare-int segment; both layers share one implementation. The R48-3
    collision-guard tests became structural: declaring only the LEN change for the
    reviewer's {"items":[1]} -> {"items":[1,2],"items[len]":99} example FLAGS the
    literal "items[len]" key (both layers).

R49-3 — AN EXPLICITLY SUPPLIED NULL DECLARATION WAS READ AS "ABSENT".
  BLOCKER: valid_cli_report skipped the declared-exit-code check whenever
    ``declared_code is None`` — so an explicit null declaration (and, in the installed
    acceptance, any exit-code sidecar the parent failed to parse, which it converted to
    None) bypassed the R21-1/R48-4 agreement check. The same None-means-absent
    convention ran through evaluate_log/require_marker ``exit_code`` (with int()
    coercion), and valid_cli_scan's optional evidence parameters.
  REPRO (real R48 gate): valid_cli_report(0, report, declared_code=None) -> ok=True;
    evaluate_log(honest, exit_code=None) -> ok=True; valid_cli_report("0", report)
    (string real exit) -> ok=True. BUG-REPRODUCED.
  FIX: the ``ABSENT`` sentinel is the only "not supplied" value. ``_exit_decl``
    validates a supplied exit code (explicit None -> R49-3; non-int bool/float/string
    -> R48-4) with no int() coercion anywhere; the real return code must be a real int.
    ``_container_decl`` validates each supplied evidence container (null -> R49-3 with
    the rule's own tag; wrong type -> rejected, never crashed on — a string provenance
    used to raise AttributeError). win_acceptance passes ABSENT for an envelope field
    the child did not write and the RAW value otherwise; its new ``_read_declared_code``
    returns ABSENT for no sidecar, the int only for the exact canonical decimal the
    honest child writes, and the RAW text for anything else (" 2", "+2", "02", "2.0",
    "", unreadable) so the gate rejects it.
  REGRESSIONS (+16 in-suite, +3 installed): null declared code REJECTED, omitted and
    explicit-ABSENT ACCEPTED; numeric-string declared code and numeric-string real exit
    REJECTED; evaluate_log exit_code=None and =False REJECTED, omitted ACCEPTED;
    require_marker exit_code=None REJECTED; valid_cli_scan with explicit null
    report_meta / provenance / cache_evidence / evidence_schema each REJECTED, all
    omitted ACCEPTED; null required findings REJECTED; string provenance REJECTED (not
    crashed). Installed: sidecar reader classification + every garbled form rejected;
    null vs ABSENT declared code on the genuine report; explicit-null provenance
    envelope rejected (controlled, single-cause).

DISCRIMINATION: every R49-1/R49-3 probe (incl. the \u2028 sentinel) certifies on the R48 gate module (git show
42e46ba:tests/gate_check.py) and is rejected by the R49 gate; the honest log and an
omitted declaration certify on both. R49-2's discriminator is internal to the test:
the changed-path set equals the declared path set (the R48 criterion) while
``verify`` fails on the value.

PRESERVED: every earlier safeguard and regression is kept (R17..R48); nothing was
removed except the rendered-string comparison and its collision guard, which R49-2
makes unnecessary (structured comparison cannot collapse). The two R48-3 collision-guard
tests were converted into structural equivalents rather than dropped.

COUNTS: gate_selfcheck 255 -> 289 (R49-1 +10, R49-2 +8, R49-3 +16); suite 1000 ->
1034; win_acceptance 118 -> 124 (R49-2 +3, R49-3 +3).

VERIFICATION (R49): local Blender 5.2.3 — headless suite 1034/0 (SUITE_DONE ok=yes),
gate PASS; isolated BLENDER_USER_RESOURCES build+install+acceptance 124/124
(ACCEPT_DONE ok=yes), gate PASS; real-batch proof marker gate PASS.
Four-version Windows CI: run 47872982169, headSha 825d756 on the TEMPORARY branch r49-ci
(code tree byte-identical to this candidate; that branch differs only by a push trigger
scoped to itself and these doc lines, and is deleted after the run). All four jobs
success; downloaded artifacts content-verified: 4x SUITE_DONE version=<4.2.9|4.5.9|
5.0.1|5.2.3> passed=1034 failed=0 total=1034 expected=1034 consistent=yes ok=yes, 34/34
R49 self-checks PASS per version, 0 FAIL/ERROR lines, 0 tracebacks; ACCEPT_DONE
version=5.2.3 passed=124 failed=0 total=124 expected=124 ok=yes with all 6 R49 installed
checks PASS (paths_equal=True flagged=True on the smuggled-item check); real-batch
marker gate PASS; install FINISHED; every log re-gated locally (CRLF) = GATE PASS.
Independent review of this candidate required. No merge, publication, or spending.


================================================================================
ROUND 48 — SUMMARY↔SENTINEL RECORD-TYPE; MALFORMED/CONTRADICTORY COMPLETION RECORDS; STRUCTURED TYPED PATH-TUPLE DIFF (+ADDED-ELEMENT); EXACT DECLARED EXIT CODE; CANDIDATE-SELF-DESCRIBING DOCS
================================================================================

FROZEN CANDIDATE b3f2d54 (R47) = FAIL on independent review. FIVE blockers, all
reproduced on real Blender 5.2.3 before fixing (except R48-5, a commit-hygiene
defect verified by `git show`); honest reports still certify (full suite 1000/0
×4, acceptance 118/118). The two-review closure clock RESETS to zero (new frozen
candidate required). Reviewer, not approver. No merge, publication, or spending.

R48-1 — SUMMARY RECORD TYPE MUST MATCH THE SENTINEL KIND.
  BLOCKER: evaluate_log accepted an acceptance-form summary ("Windows functional
    acceptance: 988 passed, 0 failed, 988 total") paired with a SUITE_DONE sentinel.
    The counts cross-check passed, and because the acceptance lead-in carries NO
    version token, the R47-2 summary↔sentinel version agreement was SKIPPED entirely
    (sv is None) — so presenting the WRONG summary type was a clean bypass of the
    version guard.
  REPRO ($TMPDIR/repro_r48.py, real gate_check): the two-line log above with
    exit_code=0, min_total=988, expected_version="5.2.3" -> ok=True. BUG-REPRODUCED.
  FIX (gate_check.py): SUMMARY_RE now captures its lead-in in named groups
    (``suite`` / ``accept``); ``_SENTINEL_SUMMARY_KIND`` maps SUITE_DONE->suite,
    ACCEPT_DONE->accept; evaluate_log requires every summary line's kind to equal the
    sentinel's required kind. A suite sentinel therefore demands the versioned suite
    summary, restoring the R47-2 check, and the symmetric acceptance case is covered.
  REGRESSIONS: accept-summary+SUITE_DONE REJECTED; suite-summary+ACCEPT_DONE REJECTED;
    matching kinds still ACCEPTED (gate_selfcheck + an acceptance self-test implied by
    the honest 118/118 run).

R48-2 — MALFORMED / CONTRADICTORY COMPLETION RECORDS ARE FATAL, NOT INVISIBLE.
  BLOCKER: the R47-1 end-anchor made the strict sentinel regex REJECT a tampered
    record ("...ok=yes BUT INVALID", or a second "passed=987 failed=1 ... ok=no
    INVALID" line), but ``finditer`` simply did not MATCH it — so appending a
    contradictory SUITE_DONE record next to a genuine one left the honest sentinel
    matching and the contradictory record completely invisible.
  REPRO: honest SUITE_DONE + a second "failed=1 ... ok=no INVALID" record ->
    ok=True. BUG-REPRODUCED.
  FIX (gate_check.py): scan every line that OPENS with the sentinel keyword as its own
    token (``^[ \t]*KEYWORD(?![\w])``); any such line that is not one of the strict
    matches is a malformed/contradictory completion record and rejects the log. An
    "INVALID_SUITE_DONE ..." line does NOT open with the keyword token (the "INVALID_"
    prefix precedes it), so it is correctly ignored per R46-2.
  REGRESSIONS: a contradictory 2nd record REJECTED (R48-2) even beside an honest one;
    the honest single record still ACCEPTED; "INVALID_SUITE_DONE" ignored and the
    honest sentinel beneath it certifies.

R48-3 — STRUCTURED, TYPED PATH-TUPLE DIFF (NO STRING COLLAPSE; ADDED ELEMENTS COMPARED).
  BLOCKER: both ``_diff_paths`` implementations built dotted/bracket STRING paths, so
    two STRUCTURALLY-DISTINCT changes could collapse onto one string — a list-length
    change under a key "items" and a literal sibling key "items[len]" both rendered
    "...items[len]". ``_diff_paths({"items":[1]}, {"items":[1,2],"items[len]":99})``
    returned {"items[len]"}: two independent changes impersonated ONE declared change,
    so a smuggled second defect could ride under a single declared leaf. Worse, added
    array elements were never inspected (min-length loop) — an appended element only
    moved the length, its content invisible.
  REPRO: the reviewer's example collapsed to one string; an appended element
    {"x":[{a:1}]} -> {"x":[{a:1},{a:9,SMUGGLED:true}]} yielded only {"x[len]"}.
    BUG-REPRODUCED.
  FIX (tests/run_tests.py + certification/ci/win_acceptance.py): ``_diff_paths`` now
    returns a set of STRUCTURED TYPED PATH TUPLES — ``("k", <type-name>, key)`` /
    ``("i", index)`` / ``("len",)`` — so two structurally-distinct differences can
    never share a path; dict keys stay type-tagged (R47-5 preserved); and list
    elements are inspected over the FULL range (max length), so an element present on
    only one side is its OWN path (an added/removed element is no longer hidden by a
    bare length change). Declared sets stay the readable dotted strings: a new
    ``_render`` maps each tuple to that form and ``_single`` compares the RENDERED set
    to the declared strings WITH A COLLISION GUARD — if two distinct structured paths
    render to the same string (exactly the old collapse), the test is NOT accepted as
    single-cause. The cache/finding declared sets that touch a list length gained the
    per-element index paths (``_cl``/``_citem``/``_rcl``/``_ccl`` and the explicit
    anchor-mismatch sets).
  REGRESSIONS: the reviewer's example yields DISTINCT structured paths that
    render-collide (caught by the guard); an appended element is its own path; the
    REAL win_acceptance controlled helper FLAGS an items removal that declares only
    [len] (element granularity enforced); _single's collision guard flags a synthesised
    collapse. All existing controlled negatives still pass with the render-compare.

R48-4 — THE CHILD-WRITTEN DECLARED EXIT CODE MUST BE AN EXACT INTEGER.
  BLOCKER: valid_cli_report compared ``int(declared_code) != int(returncode)``, so a
    float like 2.9 (int()->2) or a numeric string "2" "agreed" with a real exit of 2 —
    a child could declare a non-integer/garbled code that merely ROUNDS to the real
    exit.
  REPRO: declared_code=2.9 with returncode=2 -> no disagreement reason. BUG-REPRODUCED.
  FIX (gate_check.py): require ``declared_code`` to be a REAL int (never bool/float/
    str) AND equal the real process exit exactly — no int() coercion.
  REGRESSIONS: declared 2.9 REJECTED; declared True REJECTED; declared int 2 (equal to
    the real exit) ACCEPTED.

R48-5 — THE FROZEN CANDIDATE COMMIT MUST BE SELF-DESCRIBING (DOCS IN THE SAME SHA).
  BLOCKER: at the reviewed SHA b3f2d54, MASTER-WORK-INVENTORY §2.3 still documented
    coverage only through R46 (rev 5); the R47 inventory/threat-model update landed in
    a LATER docs commit (8a32300), so a source inspector reviewing the frozen candidate
    saw stale docs. Verified: ``git show b3f2d54:MASTER-WORK-INVENTORY.md`` shows R46.
  FIX (process): this round folds the code fixes, the regressions, AND the doc update
    (this notes section + inventory rev 7 + §2.3 R48 tags) into ONE commit — the frozen
    candidate — so the reviewed SHA is self-describing. The temporary CI push-trigger
    and its revert are separate commits AFTER the candidate and net-zero to the
    reviewed source.

VERIFICATION (R48): all four code blockers reproduced on real Blender 5.2.3, fixed at
source, honest reports still certify. Local: headless suite 1000/0 (SUITE_DONE ok=yes),
gate PASS; isolated build+install+acceptance 118/118 (ACCEPT_DONE ok=yes), gate PASS;
every R48 regression + self-test green. gate_selfcheck 243->255; suite 988->1000;
win_acceptance 114->118. Four-version Windows CI: see inventory CERT-05.


================================================================================
ROUND 47 — COMPLETE-LINE SENTINEL; SUMMARY VERSION AGREEMENT; NUMERIC-OVERFLOW FINITENESS; INDEPENDENT DECLARED PATHS; TYPE-AWARE KEY DIFF; EVIDENCE-ENVELOPE SCHEMA
================================================================================

FROZEN CANDIDATE 020793d (R46) = FAIL on independent review. SIX source-level
blockers, all reproduced on real Blender 5.2.3 before fixing; honest reports still
certify (full suite 988/0 ×4, acceptance 114/114). The two-review closure clock
RESETS to zero (new frozen candidate required).

R47-1 — _sentinel_re anchored only the START, not the END.
  BLOCKER: an otherwise-honest sentinel with trailing junk — "... ok=yes BUT
    INVALID" — still matched up to ok=yes and certified. REPRO: that log -> ok=True.
  FIX: the sentinel regex now also END-anchors (``[ \t\r]*$``, MULTILINE); ``\w+``
    stops at the space before "BUT", so the trailing text fails the anchor and the
    record is rejected. A complete, nothing-after-ok=<word> line is required.

R47-2 — SUMMARY_RE did not capture or validate the Blender version.
  BLOCKER: a summary "Blender 4.2.9 | 964 passed, 0 failed, 964 total" alongside a
    5.2.3 sentinel (counts agreeing) certified. REPRO: that log -> ok=True.
  FIX: the suite lead-in captures the version token (``sv``); evaluate_log requires
    it to AGREE with the sentinel version. (Acceptance carries no version in its
    summary, so ``sv`` is None and the cross-check is skipped there.)

R47-3 — _loads_strict rejected literal Infinity but accepted numeric OVERFLOW.
  BLOCKER: ``{"nested":{"value":1e309}}`` is ordinary JSON number syntax that
    float() rounds to +inf; parse_constant (R46-3) only fires for the literal
    tokens NaN/Infinity/-Infinity. REPRO: _loads_strict decoded it to inf.
  FIX: a parse_float hook parses every float literal and rejects a non-finite
    result (math.isfinite), at every nesting level, in report AND evidence/sidecar.
    (Integer literals never reach parse_float and cannot be infinite.)

R47-4 — the controlled cache helpers DERIVED their declared paths from the overrides.
  BLOCKER: _cache_contra_tamper (and _report_cache_block_tamper / in-suite
    _ctl_cache) computed declared = diff(honest, merged), i.e. FROM the override —
    so adding error="boom" AND total_bytes=-1 made BOTH defects auto-declared, both
    reverted, and the intended error rule still fired. Exact-path equality against an
    override-derived declaration can never catch a smuggled second defect.
  FIX: every cache tamper now passes an INDEPENDENT ``declared`` leaf set (helpers
    _rcl / _ccl in win_acceptance, _cl in run_tests) stated by the caller, NOT
    derived from the override; _ctl / _ctl_diff_outcome require the actual
    type-sensitive diff to EQUAL it, so an override leaf beyond the declaration
    exceeds it and FLAGS the test. Self-tests prove a smuggled total_bytes defect
    beyond a declared single leaf is flagged.

R47-5 — _diff_paths conflated integer and boolean dict keys.
  BLOCKER: Python collapses 1 / True / 1.0 to one dict key, so ``set(a) | set(b)``
    could not tell an int id key from its bool twin — the R46 bool-findings-KEY
    negative had to live as a direct _rej unit-test (its mutation was invisible to
    the diff). The reviewer required exact-restoration to EXCLUDE this limitation or
    implement type-aware key comparison.
  FIX: _diff_paths (both test layers) now tags each dict key by (type, value), so an
    int→bool key swap is a real change at inv.ev.1 (removed) + inv.ev.True (added).
    The bool-findings-KEY negative is MIGRATED BACK to a controlled _ctl test with a
    genuine reversion; the limitation is removed, not merely disclosed.

R47-6 — _evidence ignored the sidecar's schema field.
  BLOCKER: changing the evidence-envelope ``schema`` from 1 to false, or deleting
    it, left the extracted certification evidence unchanged and still certified.
  FIX: _evidence extracts the envelope schema; valid_cli_scan gains
    evidence_schema / require_evidence_schema and, in certification mode, requires it
    to be the integer 1 (bool/float/string/absent rejected) — the same discipline
    the report's own schema gets. Controlled negatives (schema=false, schema deleted)
    added in both layers.

REGRESSIONS: +10 in-suite gate_selfcheck (233->243; suite 978->988) and +2
win_acceptance self-tests (112->114). The bool-findings-KEY negative returned from
a direct _rej unit-test to a controlled _ctl negative (R47-5), so the documented
_rej inventory now holds only the genuine validator unit-tests and methodology
self-tests.

VERIFICATION: all six blockers reproduced against the real gate module BEFORE the
fix and closed after; honest logs/reports still certify (CRLF-safe). Local Blender
5.2.3: full suite 988/0 (SUITE_DONE ok=yes), isolated acceptance 114/114 (ACCEPT_DONE
ok=yes, all R47 self-tests PASS). Four-version Windows CI content verified separately.
No merge, publication, or spending.


================================================================================
ROUND 46 — EXACT MARKER RECORD; ANCHORED UNIQUE SENTINEL/SUMMARY; NON-FINITE JSON; EXACT-RESTORATION REVERSION; RAW-CONTAINER VALIDATION; MINIMAL-MERGE CACHE TAMPERS
================================================================================

FROZEN CANDIDATE 3c36a13 (R45) = FAIL on independent review. SIX source-level
blockers, all reproduced on real Blender 5.2.3 before fixing; honest reports still
certify (full suite 978/0 ×4, acceptance 112/112). The two-review closure clock
RESETS to zero (new frozen candidate required).

R46-1 — require_marker accepted contradictory suffixes.
  BLOCKER: R45-2's line-PREFIX rule let a line that STARTS with the marker but
    negates it pass. REPRO: require_marker("ALL CHECKS PASSED is FALSE", marker=
    "ALL CHECKS PASSED", exit_code=0) -> ok=True.
  FIX: a matching line, stripped, must EQUAL the marker exactly OR equal the marker
    plus one EXPLICITLY-PERMITTED suffix (new allowed_suffixes= param; the real batch
    proof permits " (real subprocesses)", wired through the gate CLI as
    --allow-suffix). Arbitrary trailing text is no longer a match.

R46-2 — evaluate_log used unanchored sentinel/summary searches.
  BLOCKER: prefixing the sentinel with "INVALID_" and the summary with "Expected
    result: " still matched the embedded substrings and certified a log a human
    reads as explicitly invalid. REPRO: "INVALID_SUITE_DONE version=5.2.3 passed=964
    ... \nExpected result: 964 passed, 0 failed, 964 total" -> ok=True.
  FIX: the sentinel regex is LINE-ANCHORED (^[ \t]*KEYWORD, MULTILINE) so a leading
    token like INVALID_ means the line no longer starts with the keyword. The summary
    is now a UNIQUELY-IDENTIFIED, line- AND end-anchored record requiring one of the
    two genuine lead-ins ("Blender <ver>  |  " or "Windows functional acceptance: ")
    immediately before the count, with nothing trailing; a narrated prefix no longer
    carries a count through. (Trailing class includes \r for Windows CRLF logs.)

R46-3 — _loads_strict accepted NaN / Infinity / -Infinity.
  BLOCKER: duplicate keys were rejected (R45-3) but Python json STILL accepts the
    nonstandard constants, so "total_bytes": NaN decoded to a non-finite float.
    REPRO: _loads_strict('{"a": {"b": NaN}}') -> {'a': {'b': nan}}.
  FIX: parse_constant hook rejects NaN/Infinity/-Infinity at EVERY nesting level, in
    both report and evidence/sidecar decoding (win_acceptance .inv read now uses
    _loads_strict too).

R46-4 — controlled helpers re-ran mutate on a FRESH baseline before reverting.
  BLOCKER: win_acceptance _ctl_report_outcome / _ctl_diff_outcome mutated a second
    fresh copy then reverted THAT, rather than reverting the actual rejected state —
    a stateful mutation could behave differently on the second call, and a reversion
    that merely RE-CERTIFIES (without exactly restoring) passed.
  FIX: mutate ONCE, certify the rejection on that state, revert THAT SAME state, and
    require EXACT restoration (type-sensitive diff back to the pre-mutation baseline
    is empty) in addition to re-certification. Self-test proves a revert that
    re-certifies but leaves a residual (gate-ignored) key is FLAGGED. (The in-suite
    _ctl already reverted the actual state; it gained the exact-restoration check.)

R46-5 — win_acceptance._evidence coerced invoked through list().
  BLOCKER: list((inv).get("invoked", [])) silently turned a tampered dict into its
    keys, a string into its characters, and raised on null — the raw container was
    never validated.
  FIX: _evidence passes the raw invoked/findings/meta/provenance/cache through; the
    gate's valid_invocations now REJECTS a non-list invocation container (R46-5) and
    fails closed (every expected id "never invoked") instead of coercing or crashing.

R46-6 — _ctl_report_outcome permitted an empty changed set; cache-block replacements
        were treated as inherently single-cause.
  BLOCKER: changed <= allowed is True for an empty (no-op) mutation; and the cache
    tampers REPLACED the whole block, so every incidental diff from honest was swept
    into the auto-derived "declared" — any replacement passed as single-cause even if
    broken several ways at once.
  FIX: every controlled helper (_ctl, _ctl_cache, _ctl_report_outcome,
    _ctl_diff_outcome) now requires the touched leaf set to be NONEMPTY and EXACTLY
    the independently-declared leaves. All cache tampers (in-suite _ctl_cache, and
    win_acceptance _report_cache_block_tamper / _cache_contra_tamper) apply a MINIMAL
    MERGE of the override onto the honest block, so ONLY the named leaf(s) change and
    the mutation is genuinely single-cause (verified: each report-only cache tamper
    now changes exactly one leaf, e.g. report.cache_disk_usage.enumerated).

REGRESSIONS: +14 in-suite gate_selfcheck (219->233; suite 964->978) and +4
win_acceptance acceptance self-tests (108->112), each discriminating the exact
blocker. One in-suite bool-findings-KEY negative reverted from _ctl to a DIRECT
validator unit-test (documented _rej category): its mutation (dict key 1 -> True) is
invisible to the structural single-cause diff because Python cannot distinguish 1
from True as dict keys, so it has no honest controlled representation.

VERIFICATION: all six blockers reproduced against the real gate module BEFORE the
fix and closed after; honest logs/reports still certify. Local Blender 5.2.3: full
suite 978/0 (SUITE_DONE ok=yes), isolated acceptance 112/112 (ACCEPT_DONE ok=yes, all
R46 self-tests PASS). Four-version Windows CI content verified separately. No merge,
publication, or spending.


================================================================================
ROUND 45 — SUMMARY↔SENTINEL AGREEMENT; EXACT MARKER; DUPLICATE-KEY REJECTION; EXACT-PATH + GENUINE-REVERSION HELPERS; COMPLETE run_tests MIGRATION
================================================================================

FROZEN CANDIDATE 98fb2e1 (R44) = FAIL on independent review. FIVE source-level
blockers, all reproduced on real Blender 5.2.3 before fixing; honest reports still
certify. The two-review closure clock RESETS to zero (new frozen candidate required).

R45-1 — evaluate_log ignored the human summary line's counts.
  REPRO (scratchpad/repro_r45_gate.py): a log whose honest summary said
  "953 passed, 1 failed, 954 total" while a FORGED sentinel claimed
  "passed=954 failed=0 ..." CERTIFIED — only the sentinel was parsed; SUMMARY_RE was
  checked for PRESENCE only.
  FIX (gate_check.evaluate_log): SUMMARY_RE now captures (passed,failed,total); every
  summary line must AGREE with the sentinel AND independently report 0 failures. The
  honest agreeing log still certifies.

R45-2 — require_marker used substring matching.
  REPRO: marker "ALL CHECKS PASSED"; text "NOT ALL CHECKS PASSED" (a negation that
  CONTAINS the marker) satisfied it.
  FIX: the marker must appear as a LINE PREFIX (a left-stripped line .startswith(marker)).
  The genuine proof line "REAL BATCH PROOF: ALL CHECKS PASSED (real subprocesses)"
  still matches (trailing suffix allowed); negations and mid-line substrings do not.

R45-3 — json.loads silently collapsed duplicate keys.
  REPRO: insert `"schema": false, "schema": 1` into an honest report; json.loads keeps
  the last (schema==1) and the malformed first vanishes, so the report certified.
  FIX: new gate_check._loads_strict (object_pairs_hook rejecting any duplicate key)
  used at BOTH report-parse sites (valid_cli_report + valid_cli_scan); win_acceptance's
  child-report/sidecar decoding uses it too. An honest single-keyed report still certifies.

R45-4 — win_acceptance _ctl_diff_outcome accepted broad subtree prefixes and had NO
  reversion (it relied on "the untouched baseline certifies").
  FIX: it now takes an explicit inverse `revert_state` and requires (1) the type-
  sensitive diff ⊆ the EXACT declared leaf paths (no subtree prefix, so two independent
  defects under one block can no longer hide) and (2) a GENUINE reversion — mutate THEN
  the inverse must re-certify, so a smuggled second defect the inverse does not undo
  leaves it rejected. ALL _ctl_diff_outcome callers converted to exact leaf paths +
  explicit inverses; _cache_contra_tamper and the report-only cache tampers declare the
  exact leaf diff of the honest vs intended block. New self-tests on the REAL build:
  a genuine single-leaf mutation is ACCEPTED; a two-leaf mutation declaring one path is
  FLAGGED; a mutation whose inverse leaves a second defect is FLAGGED.

R45-5 — run_tests still had uncontrolled _rej report/cache negatives (incomplete
  migration). FIX: hoisted the controlled-test infrastructure (_rep_full, full27,
  cert setup, _ctl, _ctl_cache) to the TOP of gate_selfcheck_tests; extended _ctl's
  state to carry provenance, expected_file, invoked and rc so identity/invocation/exit
  negatives are controllable; added _ctl_cache (with an optional separate evidence
  block for the R36-1 anchor tests). EVERY in-suite certification tamper negative off a
  certifying baseline (R24/R25/R26 invocation/findings/verdict; R27-R32 metadata+cache;
  R36-1 anchor; R37-1 malformed items; R41-R44 evidence/report/cache) is now _ctl/_ctl_cache
  — baseline certifies, ONE declared mutation, rejected for its rule, reversion re-certifies.
  The only remaining _rej are DIRECT function unit-tests of valid_invocations /
  valid_cli_report on crafted malformed input (no certifying single-cause baseline) and
  the R42-4/R43-4 methodology self-tests — a documented category boundary, not a deferral.

REGRESSIONS: gate_selfcheck 209 -> 219 (+10 R45 discriminating regressions: R45-1 x3,
R45-2 x3, R45-3 x3, R45-4 x1); suite total 954 -> 964. win_acceptance 105 -> 108 (+3
R45-4 self-tests). All R17-R44 safeguards preserved.

VERIFIED locally 5.2.3: full suite 964/0 expected=964 ok=yes (gate_selfcheck n=219);
isolated rebuild+install acceptance 108/108 expected=108 ok=yes (R45-4 self-tests PASS,
double-defect flagged, partial-revert flagged). Mac four-version matrix STILL cannot
run (4.2.9/4.5.9/5.0.1 absent) — four-version coverage from Windows CI (run id recorded
on the commit). STILL TODO: independent review of the NEW frozen candidate before
claiming cert restored. No merge/publication/spending.


================================================================================
ROUND 44 — COMPLETE CONTROLLED MIGRATION; SINGLE-CAUSE PATH-DIFF; TOP-LEVEL ERROR KEY; EVIDENCE CONTAINER + METADATA TYPES (commit 98fb2e1)
================================================================================

Independent review of b824745 = PARTIAL PASS. Five fixes; R44-2/3/4/5 REPRODUCED on
real Blender 5.2.3 against a genuine 27-check scan's evidence before fixing
(scratchpad/repro_r44_gate.py); honest reports still certify.

R44-1 — COMPLETE THE CONTROLLED MIGRATION. R43 left win_acceptance using uncontrolled
_tamper for STATUS_LIE / SUMMARY_LIE / DISPLAY_LIE and others, and the helper tampers
(_report_cache_or_find_tamper, _evidence_key_tamper, _cache_contra_tamper,
_extra_evidence_key_tamper, _invoked_tamper) bypassed reversion. FIX: every
report/evidence/cache tamper in win_acceptance now routes through a controlled helper —
_ctl_report (reversion-restores on the honest baseline) or _ctl_diff_outcome
(single-cause path-prefix confinement for dynamic-location mutations). No uncontrolled
_tamper remains except the R39-2/R40-2 crash/completeness self-tests (which test a
different axis — a crashed or incomplete child — and have no certifying baseline).
run_tests migrates R28-2 and keeps R40-1 controlled. (Boundary: _rej is retained for
INPUT-VALIDATION tests — malformed logs/containers/invocation lists — that have no
certifying baseline to mutate+revert, and for the in-suite report/cache-mutation
negatives defined before the _ctl setup, each a single-field mutation of a certifying
_rep_full baseline paired with the honest positive; the authoritative controlled
real-build negatives are in win_acceptance.)

R44-2 — REVERSION ALONE IS NOT SINGLE-CAUSE. A double-defect where BOTH fields are
mutated AND BOTH reverted RESTORES certification, so a reversion-only helper accepts it.
REPRO: _ctl (reversion only) accepted a schema+blender double-defect with both reverted.
FIX: a TYPE-SENSITIVE path diff (_diff_paths — 1 vs True vs 1.0 vs "1" all differ, since
``type(1) is not type(True)`` etc.) added to _ctl / _ctl_report; each controlled negative
independently DECLARES its permitted mutation path(s) and the diff of the whole state
before/after mutate must be confined to them. Reproduced schema+blender both-reverted
through the REAL helpers: FLAGGED (clean=True, dirty=False) on real Blender.

R44-3 — TOP-LEVEL ERROR KEY. valid_cli_report used ``jd.get("error")`` (truthy), so a
top-level ``error: null`` / ``error: false`` on an otherwise honest report certified.
REPRO: both certified. FIX: reject the top-level 'error' KEY's PRESENCE, whatever its
value — the production report schema (report.py build_json_report) omits it entirely
(the only ``error`` lives inside cache_disk_usage on the enumeration-failure path).

R44-4 — EVIDENCE CONTAINER TYPE. win_acceptance._evidence wrapped the findings/meta
evidence in ``dict(...)``, so a JSON ARRAY OF [key,value] PAIRS passed through dict()
and impersonated the evidence map. REPRO: a list-of-pairs coerced to the map and
certified. FIX: _evidence passes the RAW container; valid_cli_scan rejects a non-dict
returned_findings / report_meta outright (R44-4) before any iteration.

R44-5 — METADATA TYPES. The display/name/group comparison matched values without
requiring strings, so a NUMERIC value matching in BOTH the report and the recorded
meta (e.g. display=123 == 123) certified. REPRO: numeric display/name/group matched
and certified. FIX: require STRING display/name/group independently (on both sides);
the registry only ever emits strings (R44-5).

REGRESSIONS. +13 gate_selfcheck (196 -> 209; grand total 925 -> 954): R44-3 honest
accepted + 5 top-level error values rejected; R44-4 findings-list + meta-list rejected;
R44-5 numeric display/name/group rejected; R44-2 the both-reverted double-defect flagged
through the REAL _ctl + a type-sensitive-diff positive. The R40-1 family and R28-2 run
through the controlled _ctl. +4 win_acceptance (101 -> 105): R44-3 top-level error key,
R44-4 findings-list + meta-list, R44-5 numeric display. The ENTIRE win_acceptance tamper
surface converted to controlled helpers (single-cause). All prior protections preserved.

LOCAL. 5.2.3 suite 954 passed / 0 failed (gate_selfcheck n=209, INVENTORY total=954,
SUITE_DONE expected=954 ok=yes). win_acceptance on the rebuilt+installed extension
105/105 (ACCEPT_DONE expected=105 ok=yes), including the controlled double-defect
(clean=True, dirty=False). The local four-version Mac matrix still cannot run; four-
version coverage comes from Windows CI.

RESULT. Four-version Windows CI run 47380554558 (headSha 06cc009 = 98fb2e1 + the
push-trigger toggle) — GENUINELY PASS, verified in the downloaded log artifacts, not
merely job "success": 4× SUITE_DONE expected=954 ok=yes with gate_selfcheck n=209
(4.2.9 / 4.5.9 / 5.0.1 / 5.2.3); ACCEPT_DONE 105/105 expected=105 ok=yes; the
controlled double-defect reproduced correctly on the real build (clean=True,
dirty=False); real-batch "ALL CHECKS PASSED"; zero FAIL lines anywhere. All R17-R43
safeguards preserved. No merge, publication, or spending.


================================================================================
ROUND 43 — FINDING SCHEMA; EXTRA EVIDENCE KEYS; FALSY ERROR KEY; UNCONTROLLED SHARED HELPERS; FIXTURE DERIVATION (commit b824745)
================================================================================

Independent review of 041c7eb = PARTIAL PASS. Five required fixes, all source-
inspection; R43-1/2/3 REPRODUCED on real Blender 5.2.3 against a genuine 27-check
scan's evidence before fixing (scratchpad/repro_r43_gate.py); honest reports still
certify.

R43-1 — FINDING SCHEMA NOT VALIDATED. valid_cli_scan extracted finding fields with
``f.get(...)``, which returns None whether a field is null OR absent — so deleting a
finding's "hint" key (recorded value null) still matched — and a RAW ARRAY
["WARNING",null,"x",null] carried through ``rep_find`` unchanged and impersonated a
proper finding dict. REPRO: a raw-array finding certified. FIX: validate the report's
finding SHAPE/TYPES INDEPENDENTLY of the evidence match — each finding a dict with
EXACTLY {status, object, message, hint}, status a known string, object/hint a
string-or-null, message a string; a non-list findings field or non-dict finding is
rejected (R43-1). Matching malformed report/evidence no longer certifies. (_rep_find
updated to emit the full production finding schema.)

R43-2 — EXTRA EVIDENCE KEYS IGNORED. The canonical-key fix validated each key, but the
``for cid in expected`` matching loop IGNORED an EXTRA canonical key ("28" alongside
1..27). REPRO: an extra evidence key "28" certified. FIX: require the returned_findings
AND report_meta key sets to be EXACTLY the registry — an id outside 1..27 is rejected
(R43-2).

R43-3 — FALSY ERROR KEY ON SUCCESS. ``cdu.get("error")`` only rejected a TRUTHY error,
so a falsy one (null/false/0/""/[]) on a successful enumeration slipped through — even
matched in the evidence. REPRO: error=None/False/0/""/[] all certified on
enumerated=True. FIX: reject the ``error`` KEY's PRESENCE on enumerated=True, whatever
its value; the production success schema omits it entirely (R43-3).

R43-4 — REVERSION ONLY IN A SELF-TEST. R42-4's revert-restores-certification idea lived
only in one self-test; the shared helpers (run_tests._rej, win_acceptance._tamper)
still permitted a smuggled simultaneous defect. FIX: bake reversion into shared
controlled helpers — _ctl (run_tests) and _ctl_report (win_acceptance): a targeted
negative is valid only if (1) the honest baseline certifies, (2) baseline+mutation is
rejected citing the intended rule, (3) baseline+mutation+revert CERTIFIES AGAIN. Step
(3) is the discriminator: a smuggled defect survives an incomplete reversion and fails
it. Applied to the R40-1 family and the report-field tampers (overall/blender/file/
schema/id). REPRODUCED the reviewer's exact case THROUGH THE REAL HELPER: schema=true
PLUS blender="9.9.9" with a revert that only undoes blender leaves schema=true, so
reversion does not restore and the helper FLAGS it (ok False); the clean single mutation
(blender only) passes. Verified on real Blender (acceptance): clean=True, dirty=False.

R43-5 — FIXTURE DERIVATION COULD MASK A BUG. The R42-5 live-binding fixture named its
planted frames via the PRODUCTION _point_cache_dir_and_prefix, so a derivation bug
would be masked (plant and scan share it). FIX: compute the expected prefix/dir/index
INDEPENDENTLY (HEX(name), abspath(filepath), index) and cross-check the production
derivation against it before planting; the scan only finds the independently-named
files if the production derivation agrees (deriv_ok=True, indep_prefix == prod_prefix ==
436C6F746853696D4C42, live_disk_bytes=200). Added a DEFAULT-location derivation check
(_point_cache_dir_and_prefix returns the independently-expected blendcache_<base> dir
and HEX(name) prefix) — the default-location binding verified independently, since a
live measured default-location bind cannot be driven headless (use_disk_cache is a
bake-only flag that does not persist on an unbaked cache).

REGRESSIONS. +16 gate_selfcheck (180 -> 196; grand total 925 -> 941): R43-1 honest
full-schema accepted + 6 malformed findings + non-list findings rejected; R43-2 extra
findings key + extra meta key rejected; R43-3 five falsy error values rejected; R43-4
the double-defect flagged through the REAL _ctl helper. The R40-1 family converted to
the controlled _ctl helper. +11 win_acceptance (90 -> 101): R43-1 drop-hint + raw-array;
R43-2 extra findings/meta key; R43-3 five falsy error values; R43-4 the double-defect
through the REAL _ctl_report helper; R43-5 the default-location derivation. Five
report-field tampers converted to the controlled _ctl_report helper; the live-binding
fixture re-planted under an independent prefix. All prior protections preserved.

LOCAL. 5.2.3 suite 941 passed / 0 failed (gate_selfcheck n=196, INVENTORY total=941,
SUITE_DONE expected=941 ok=yes). win_acceptance on the rebuilt+installed extension
101/101 (ACCEPT_DONE expected=101 ok=yes). The local four-version Mac matrix still
cannot run (only system 5.2.3 is installed); four-version coverage comes from Windows
CI.

RESULT. Four-version Windows CI run 47011808581 (headSha ed5f0ad = b824745 + the
push-trigger toggle) — GENUINELY PASS, verified in the downloaded log artifacts, not
merely job "success": 4× SUITE_DONE expected=941 ok=yes with gate_selfcheck n=196
(4.2.9 / 4.5.9 / 5.0.1 / 5.2.3); ACCEPT_DONE 101/101 expected=101 ok=yes; the R43-4
controlled helper reproduced the double-defect correctly (clean=True, dirty=False); the
live-binding fixture's independent derivation matched (deriv_ok=True, indep_prefix ==
prod_prefix == 436C6F746853696D4C42) and the default-location derivation matched
(exp_prefix == got_prefix == 4465664C6F6353696D); 12 R43 acceptance checks PASS;
real-batch "ALL CHECKS PASSED"; zero FAIL lines anywhere. All R17-R42 safeguards
preserved. No merge, publication, or spending.


================================================================================
ROUND 42 — FINDINGS COERCION; ALIASED EVIDENCE KEYS; CACHE CONTRADICTION; UNCONTROLLED NEGATIVES; LIVE-BINDING FIXTURE (commit 041c7eb)
================================================================================

Independent review of 879e4a8 = PARTIAL PASS: R41 invocation-list typing accepted;
dropping malformed ids while recording the rejection judged sound. Five blockers,
all established by source inspection; each REPRODUCED here on real Blender 5.2.3
against a genuine 27-check scan's evidence before fixing (scratchpad/repro_r42_gate.py),
and every honest report still certifies (no false negative introduced).

R42-1 — FINDINGS COMPARISON COERCES TYPES AND NULLS. `_norm_findings` did
``"" if x is None else str(x)`` per cell, so (a) a null object/hint and the empty
string collapsed to one token — a report could swap a finding's null for "" (or vice
versa) and still "match" the recorded evidence — and (b) str() flattened every value,
so a numeric cell and its string form compared equal. A missing/null findings ARRAY
also defaulted to []. REPRO: swapping check #1's finding object null->"" still
certified. FIX (gate_check.py): type- and null-preserving cells (null, bool, str,
num, other all DISTINCT); non-list rows/arrays kept as distinct bad tokens; the
report's raw findings preserved (no null->[] coercion). AFTER: the null->"" and the
int-5-vs-"5" swaps and a null findings array are REJECTED for R25-1; an exact match
(nulls preserved) still certifies.

R42-2 — ALIASED / COLLIDING EVIDENCE ID KEYS. valid_cli_scan did ``int(k)`` on the
returned_findings and report_meta keys, so "01", " 1 ", "+1" (and "1_0") resolved to a
real id, a float key truncated, and two keys could collide on one id (the second
silently overwriting the first). REPRO: findings/meta keys "01"/" 1 "/"+1" all aliased
id 1 and certified. FIX: a new `_canonical_int_id` accepts only a real int (bool
excluded) or the EXACT canonical decimal string (``k == str(int(k))`` — "0" ok, "01"/
" 1 "/"+1"/"1.0" rejected); aliases and collisions are rejected for R42-2. win_acceptance
`_evidence` now passes the RAW string-keyed evidence so the gate validates it rather
than pre-coercing it.

R42-3 — CACHE CONTRADICTION (measured=False about nothing; error on success). A block
``{enumerated:true, measured:false, unmeasured:0, items:[], total:null}`` certified as
an "honest unknown" — the measured=False contradiction check required a NONEMPTY items
list, so an empty inventory slipped through. REPRO: that block (matched in evidence,
anchor MATCHES) certified; so did ``enumerated:true`` carrying an ``error`` field. FIX:
reject measured=False whenever NOTHING is actually unmeasured (null_count 0 AND
unmeasured 0), empty items included; and reject a successful enumeration
(enumerated=True) that also carries a truthy ``error``. Honest fully-measured and
honest partial-unknown inventories still certify.

R42-4 — NEGATIVE TESTS NOT PROVEN SINGLE-CAUSE. Requiring an intended-reason substring
did not exclude an unrelated SIMULTANEOUS defect (the R40 counterexample: schema=true
PLUS blender="9.9.9" targeting R28-2). FIX / METHODOLOGY: a single-targeted negative is
valid only if the OTHERWISE-VALID baseline certifies AND only the targeted mutation is
applied — proven by REVERTING the targeted mutation and requiring certification to
return. Added the reviewer's exact counterexample as a discriminating self-test: a clean
single mutation (blender only) reverts to certification, while the dirty double-defect
(schema=true remains) does NOT, so the two are distinguished and a smuggled unrelated
defect cannot pass as a clean targeted test.

R42-5 — LIVE DATABLOCK -> DISK BINDING IS EXERCISABLE HEADLESS AFTER ALL. The prior
"needs a GUI bake" characterization was wrong. A default-location disk cache needs
``use_disk_cache`` (a bake-only flag that does NOT persist on an unbaked cache headless
— verified: the live cache reads use_disk=False after save). But an EXTERNAL cache
(``use_external=True`` + ``filepath``) is disk-backed regardless and PERSISTS across
save (scratchpad/probe_r42_binding2.py + bind5). So a live point-cache datablock CAN be
bound to planted .bphys frames headless. New installed-acceptance fixture builds a Cloth
sim with an external cache over VALID planted frames and drives the REAL enumerate_caches
+ cache_usage_evidence over the LIVE scene: the live datablock is bound to its on-disk
files and MEASURED at the exact total (200 B, frames [1,2], measured block) — exercising
the datablock-identity -> dir/prefix/index derivation -> file-sizing path the
planted-.bphys component smoke could not reach. The documented limitation is now CLOSED.

REGRESSIONS. +15 gate_selfcheck (165 -> 180; grand total 910 -> 925): R42-1 exact
match accepted + null->"" / int-vs-string / null-array rejected; R42-2 canonical
accepted + "01"/" 1 "/"+1" aliases + a "1"/"01" collision + a meta "01" rejected; R42-3
measured-false-empty + error-field rejected + honest cache-free + honest partial
accepted; R42-4 the controlled-mutation discriminating self-test. +6 win_acceptance
(84 -> 90): R42-1 null->"" installed tamper; R42-2 "01" and " 1 " evidence-key aliases;
R42-3 measured-false and error-field (anchor MATCHES); R42-5 the live-binding fixture.
Every prior protection preserved.

LOCAL. 5.2.3 suite 925 passed / 0 failed (gate_selfcheck n=180, INVENTORY total=925,
SUITE_DONE expected=925 ok=yes). win_acceptance on the rebuilt+installed extension
90/90 (ACCEPT_DONE expected=90 ok=yes), including all six R42 checks (the live-binding
fixture measured live_disk_bytes=200, block_total=200). The local four-version Mac
matrix still cannot run (only system 5.2.3 is installed); four-version coverage comes
from Windows CI.

RESULT. Four-version Windows CI run 46799625202 (headSha cc1d900 = 041c7eb + the
push-trigger toggle) — GENUINELY PASS, verified in the downloaded log artifacts, not
merely job "success": 4× SUITE_DONE expected=925 ok=yes with gate_selfcheck n=180
(4.2.9 / 4.5.9 / 5.0.1 / 5.2.3); ACCEPT_DONE 90/90 expected=90 ok=yes; all six R42
checks PASS, including the live-binding fixture (expect=200 live_disk_bytes=200
frames=[1,2] block_total=200 on the real Windows build); real-batch "ALL CHECKS
PASSED"; zero FAIL lines anywhere. All R17-R41 safeguards preserved. No merge,
publication, or spending.


================================================================================
ROUND 41 — BOOLEAN/FLOAT INVOCATION IDS COERCE; NEGATIVE TESTS NOT TIED TO THEIR RULE (commit 879e4a8)
================================================================================

BLOCKER R41-1 (reviewer, on commit 90fb3bf). R40 closed the type coercion in the
REPORT (schema, check ids, summary buckets). The SAME class survived in the child's
INVOCATION EVIDENCE. valid_invocations counted each invoked id by VALUE: `counts[i]`
then `counts.get(expected_id)`. Because `True == 1` and `hash(True) == hash(1)` (and
`1.0 == 1`), a recorded `true` or `1.0` where id 1 belongs was counted as id 1 and
satisfied the whole-registry invocation proof AS IF check 1's function had run —
exactly the impersonation R40-1 closed for the report's check ids, left open in the
evidence that the invocation proof exists to trust. (The findings/meta evidence maps
read JSON STRING keys through int(), so a bool there was a Python-side risk only; a
defensive guard was added anyway.) "Contradictory cache metadata" and "missing-field
defaults" in the evidence path were reviewed: the cache block is already fully
cross-checked (R28-2/R29-2/R30-1/R31-2/R37-1/R38-1/R39-1) and anchored to evidence
(R36-1), and the evidence `.get(...)` defaults all fail CLOSED (absent invoked/
findings/provenance/cache -> rejected), so the invoked-id coercion was the live hole.

REPRO (real Blender 5.2.3, before the fix; scratchpad/repro_r41_child.py +
repro_r41_gate.py). A genuine instrumented CLI-child scan of a cloth fixture produced
an honest 27-check report + recorded evidence that certified in full certification
mode. Then, with everything else intact, invoked id 1 was replaced with `true` and
(separately) with `1.0`: BOTH still certified, with NO invocation objection — the
bool/float impersonated id 1. Unambiguous fail-open.

FIX (tests/gate_check.py). valid_invocations now rejects any invoked id that is not a
real int (bool excluded) BEFORE counting, and DROPS the bad id so the genuine id it
displaced also surfaces as "never invoked" (double signal). Defensive bool-key guards
were added to the returned-findings and report_meta evidence maps. Honest integer ids
still certify (independence proven on the same genuine evidence).

AFTER THE FIX (same genuine evidence): the honest report still certifies; invoked id
1 -> `true` and -> `1.0` are BOTH rejected, each citing R41-1 and "checks never
invoked (missing from the scan): [1]".

BLOCKER R41-2 (reviewer, on commit 90fb3bf). R40-2 hardened the live _tamper helper
to prove a targeted negative test is caused by its intended rule (not a crash, an
unrelated defect, or an incomplete report). Many OLDER negative tests still asserted
only `not v.ok` / `.ok is False` — a rejection for ANY reason passed them.

FIX. Every negative test now proves the INTENDED rule fired:
  * win_acceptance direct negatives (v_rd invoked-subset, v_su status-swap, v_mi
    missing-evidence, v_dc decoy-identity, v_bad no-report, v_cr crash-after-write,
    v_em zero-result, v_pt partial, v_ie internal-error, v_skip skipped-invocation)
    now additionally require their intended rule/phrase in the rejection reasons.
  * the in-suite gate_selfcheck negatives (R17..R40: evaluate_log, require_marker,
    valid_cli_report, valid_invocations, valid_cli_scan, _scan/_cert/_scan_bad) go
    through a `_rej(verdict, *subs)` helper that passes ONLY when the verdict is not
    ok AND every required substring (an Rnn-n tag, or a stable phrase such as "never
    invoked" / "crash signature present" / "below expected minimum") appears in a
    reason. A mutation that trips a DIFFERENT rule than the one under test now fails
    the test. (The _same_file pure-predicate asserts stay as direct booleans.)

REGRESSIONS. +6 gate_selfcheck (159 -> 165; grand total 904 -> 910): valid_invocations
rejects a bool / float / string invoked id for R41-1; ACCEPTS honest integer ids
(independence); valid_cli_scan rejects a bool invoked id end-to-end; a boolean
findings-evidence key is rejected (not coerced to id 1). +2 R41-1 installed-build
checks in win_acceptance (the genuine scan's invoked id 1 -> true / -> 1.0 rejected
for R41-1, honest baseline certifies). Every pre-existing negative assertion in both
layers was additionally hardened to cite its intended rule (strengthens existing
tests, adds no count).

BAKED-CACHE FIXTURE INVESTIGATION (reviewer, "investigate genuine baked-cache fixture
coverage"; scratchpad/probe_bake.py). Re-verified on real 5.2.3 with EXPLICIT disk
cache: a grid + Cloth modifier, point_cache.use_disk_cache=True, a SAVED .blend, and
ptcache.bake(bake=True) reporting success — still wrote ZERO .bphys files to disk (0
files, 0 bytes), and enumerate_caches reported the live Cloth cache with
disk_bytes=null (an HONEST unknown, the correct behaviour). CONCLUSION: a genuine
baked disk cache cannot be driven headless on 5.2.3; a shipped pre-baked .blend +
blendcache dir would add little over the existing planted-.bphys production-sizer
smoke (which already drives the real sizer + builder + anchor over real 168-byte
.bphys files) because it still would not exercise a LIVE bake->enumerate path. The
documented limitation stands: the live-datablock-with-nonzero-disk-bytes binding is
not exercised headless; the honest-unknown live enumeration (disk_bytes=null) is.

LOCAL. 5.2.3 suite 910 passed / 0 failed (gate_selfcheck n=165, INVENTORY total=910,
SUITE_DONE expected=910 ok=yes). win_acceptance on the rebuilt+installed extension
84/84 (ACCEPT_DONE expected=84 ok=yes), including the two R41-1 invoked-id checks and
every hardened negative. The local four-version Mac matrix still cannot run (only
system 5.2.3 is installed); four-version coverage comes from Windows CI.

RESULT. Four-version Windows CI run 46566450604 (headSha e29d461 = 879e4a8 + the
push-trigger toggle) — GENUINELY PASS, verified in the downloaded log artifacts, not
merely job "success": 4× SUITE_DONE expected=910 ok=yes with gate_selfcheck n=165 and
INVENTORY total=910 (4.2.9 / 4.5.9 / 5.0.1 / 5.2.3); ACCEPT_DONE 84/84 expected=84
ok=yes; both R41-1 invoked-id checks REJECTED for R41-1 with the honest baseline
certifying; the R40-2 self-test still FAILS its targeted test (checks=[] + blender=
9.9.9, complete=False, gate still cites R28-2); honest certify invoked=27 missing_ev=[]
mismatch=[]; real-batch "ALL CHECKS PASSED"; zero FAIL lines anywhere. All R17-R40
safeguards preserved. No merge, publication, or spending.


================================================================================
ROUND 40 — OTHER REPORT FIELDS STILL COERCE TYPES; NEGATIVE TEST NOT PROVEN COMPLETE (commit 90fb3bf)
================================================================================

BLOCKER R40-1 (reviewer, on commit 349cc0f). R39 closed the cache-TOTAL coercion,
but the SAME class survived in other report fields. gate_check compared schema
with `schema != 1` (True == 1, so JSON `true` passed), summed the summary with
`int(v)` and defaulted a MISSING bucket to 0 (`rep_summary.get(k, 0)`), and
compared check ids by Python set membership (hash(True) == hash(1), so `"id":
true` stood in for integer id 1 in both the set comparison AND the per-id
status/findings lookups).

REPRO (real Blender 5.2.3, before the fix; scratchpad/repro_r40.py). A genuine
instrumented CLI-child scan of a cloth fixture produced an honest 27-check report
+ recorded evidence that certified in full certification mode (invocation, exact
findings, verdicts, metadata, provenance, cache anchor). Then, one field at a time
with evidence preserved: schema=true, a check id=true, a DROPPED zero-valued FAIL
bucket, a float WARNING count (2.0) and a string WARNING count ("2") — EACH still
certified, anchored=True. Unambiguous fail-open, exactly as described.

FIX (tests/gate_check.py; certification path, INDEPENDENT of the cache anchor):
  * schema must be the ACTUAL integer 1 — `isinstance(int) and not bool and == 1`
    — so `true`/"1"/1.0 are rejected.
  * every check id must be a real int (bool excluded) — a non-int/bool id is
    rejected outright, so `true` can no longer impersonate id 1.
  * the summary must carry EXACTLY the five buckets (FAIL/WARNING/UNKNOWN/PASS/NOT
    APPLICABLE), each a real non-negative int (bool/float/string excluded),
    compared to the findings-derived counts WITHOUT coercion; a dropped bucket is
    no longer defaulted to 0. valid_cli_report's non-N/A integrity sum is likewise
    de-coerced.
  Honest zero/nonzero reports still certify (the production report always emits
  schema 1, integer ids and five integer buckets).

AFTER THE FIX (same repro): the honest report still certifies; schema=true, id=true,
dropped bucket, float count and string count are ALL rejected for R40-1, each with
anchored=True (independent of the anchor).

REGRESSIONS. +11 gate_selfcheck (148 -> 159; grand total 893 -> 904): schema
true/"1"/1.0 rejected; check id true/"1"/1.0 rejected; a dropped zero bucket
rejected; a float, numeric-string and bool (False == 0) summary count EQUAL by
coercion to the honest value rejected; an honest schema=1/int-ids/five-int-buckets
report ACCEPTED. +4 R40-1 installed-build tampers in win_acceptance (schema=true,
id=true, float summary count, dropped zero bucket).

BLOCKER R40-2 (reviewer, on commit 349cc0f). The R39 _tamper_outcome required only
(parseable report + intended rule in reasons). A report broken in an UNRELATED way
could therefore satisfy a targeted test vacuously: a child whose report has
checks=[] AND blender="9.9.9", targeting R28-2, is rejected and the gate DOES cite
R28-2 — but R28-2 is not what single-handedly disqualified the (0-check) report.

FIX (certification/ci/win_acceptance.py). The hardened helper now requires every
targeted negative test to prove: (1) the child completed and wrote a parseable
report; (2) a valid process outcome with no crash signature; (3) a COMPLETE,
otherwise-valid report — tool marker, a checks array of EXACTLY 27 dicts spanning
the registry, a summary dict; (4) all 27 invocation/findings evidence present
(none of the _tamper POSTs targets that evidence — the invoked-subset,
status-swap and dropped-findings classes are proven by their own direct checks);
(5) the intended rule among the rejection reasons. Because the honest baseline of
the same scan certifies, a complete + evidence-complete report rejected citing the
intended rule proves the mutation occurred and that rule is responsible. +1 R40-2
discriminating self-test (checks=[] + blender=9.9.9 targeting R28-2 must FAIL, even
though the gate cites R28-2). Acceptance 77 -> 82.

NOTE (reviewer). The nonempty-cache smoke (168-byte planted .bphys files, two
independent production-sizer reads, float-tamper anchor break) is a useful
COMPONENT test but does NOT replace a live, nonempty Blender cache-enumeration
test. COVERAGE LIMITATION (documented, unchanged from R39): a live point-cache
bake does not persist to disk in `blender -b` on 5.2.3 (the bake op reports
success but writes no .bphys; a live point-cache datablock unbinds from on-disk
files across save/reopen), so a live nonempty double-read cannot be driven
headless. What the component test does NOT cover: the enumerate_caches binding of a
LIVE datablock to its on-disk files. A stronger end-to-end test would need a
.blend fixture shipped with a real baked disk cache.

LOCAL. 5.2.3 suite 904 passed / 0 failed (gate_selfcheck n=159, INVENTORY
total=904, SUITE_DONE expected=904 ok=yes). win_acceptance on the rebuilt+installed
extension 82/82 (ACCEPT_DONE expected=82 ok=yes). The local four-version Mac matrix
could NOT run this round (4.2.9/4.5.9/5.0.1 builds absent; only 5.2.3). Four-version
coverage comes from Windows CI.

RESULT: verified on Windows CI run 46461931463 (headSha 0d11edd = commit
90fb3bf plus a reverted push-trigger toggle; branch tip 892344c is the clean
revert, functionally identical), confirmed by DOWNLOADING the log artifacts, not
job status. All four jobs — 4.2.9 / 4.5.9 / 5.0.1 / 5.2.3 — SUITE_DONE 904 passed /
0 failed, expected=904 ok=yes, gate_selfcheck n=159, INVENTORY total=904. On 5.2.3:
ACCEPT_DONE 82/82 expected=82 ok=yes; the four R40-1 installed tampers REJECTED; the
R40-2 discriminating self-test (checks=[] + blender=9.9.9 targeting R28-2) FAILS the
targeted test while the gate still cites R28-2; the three R39-2 self-tests pass;
honest certify invoked=27 missing_ev=[]; the NONEMPTY and UNPINNED cache smokes pass;
real-batch ALL CHECKS PASSED (real subprocesses); zero genuine crash/FAIL signatures.

Independent review of commit 90fb3bf still required before certification is claimed
restored. No merge, publication, or spending.

================================================================================
ROUND 39 — INVALID CACHE TOTALS CERTIFY; NEGATIVE TESTS PASS VACUOUSLY (commit 349cc0f)
================================================================================

BLOCKER R39-1 (reviewer, on commit 06de7b1). The gate validated the cache summary
totals with int(): `known is not None and int(known) != s` and `int(tot) != s`.
int() coerced a float (0.9 -> 0), a numeric string ("0" -> 0) and a negative
(-0.2 -> 0) to a value that matched the measured item sum, and a MISSING
known_subtotal_bytes skipped its comparison entirely. A report+evidence pair both
carrying the same malformed numeric certified, because _norm_cache compares the
summary fields by repr(), so identical malformed values anchor (R36-1 matches).

REPRO (real Blender 5.2.3, before the fix; scratchpad/repro_r39.py). Built a real
production report + recorded evidence (honest cache-free block: total_bytes 0,
known_subtotal_bytes 0, measured True, unmeasured 0, items []). With one genuinely
executed check and provenance neutralised (both unrelated to R39-1), the honest
report certified; then total_bytes=0.9, total_bytes=-0.2, total_bytes="0",
known_subtotal_bytes="0", known_subtotal_bytes=0.9 and a missing
known_subtotal_bytes — each matched in BOTH report and evidence — all certified
with ZERO cache objections and anchored=True. Unambiguous fail-open.

FIX (tests/gate_check.py; new _nonneg_int helper = a real non-negative int, bool
excluded; certification mode, INDEPENDENT of the anchor):
  * known_subtotal_bytes MUST be a non-negative int (the production report always
    emits the measured subtotal as an int, 0 for a cache-free scene), compared to
    the item sum WITHOUT coercion; a missing/null/float/string/bool/negative value
    is rejected (R39-1);
  * total_bytes MUST be a non-negative int OR null (honest unknown); a
    float/string/bool/negative/missing value is rejected, and a non-null total is
    then compared to the sum without coercion (R39-1 / R28-2);
  * a non-cert caller keeps the lenient int() comparison (outer try/except-guarded).
Honest zero / nonzero-measured / unknown / partial inventories are unaffected.
Post-fix the repro is caught on every case (anchored=True yet an R39-1 reason
fires) and the honest report still certifies.

BLOCKER R39-2 (reviewer). win_acceptance._tamper() accepted ANY rejection
(`check(label, not v_.ok, ...)`), so a crashed child (empty/unparseable report), a
missing report, or an UNRELATED gate rule all satisfied a targeted negative test —
the exact failure class that let the broken R32-2 test pass after its child
crashed. Hardened the helper to require (1) the child COMPLETED and wrote a
parseable JSON report (parse `raw`, the report text — `out` is stderr) and (2) the
INTENDED gate rule (the Rnn-n id the label already ends in) appears in the
rejection reasons. A no-op tamper certifies and fails; an unrelated rejection
carries a different id and fails. Added three self-tests on the installed build: a
crashed child and an unrelated rejection each FAIL a targeted test, a
correctly-targeted tamper PASSES. Every prior _tamper now also proves its rule.

NOTE (reviewer): the unpinned smoke ran on a cache-FREE scene — two EMPTY
inventories agree trivially. Strengthened with a KNOWN NONEMPTY disk-backed cache.
A live point-cache bake does not persist to disk in `blender -b` (the op reports
success but writes no .bphys files; a live point-cache datablock unbinds from disk
files across save/reopen — verified on 5.2.3), so the nonempty check drives the
PRODUCTION sizer/builder over REAL planted .bphys frames: two INDEPENDENT sizer
reads must agree on the nonzero byte total (168 B), the builder must emit a
nonempty MEASURED block, and a float tamper must BREAK the anchor — proving the
agreement is discriminating, not trivially-equal-because-empty.

REGRESSIONS. gate_selfcheck +11 (137 -> 148; suite total 882 -> 893): eight
matched-evidence malformed-total cases (float/neg/string/bool total_bytes,
string/float/bool/missing known_subtotal_bytes) each REJECTED by the schema gate
with anchored=True; report-only float total REJECTED with the anchor DISAGREEING;
an honest NONEMPTY measured inventory (integer total 168) ACCEPTED; an honest
partial (null total, integer known subtotal 100) ACCEPTED. win_acceptance 69 -> 77:
four R39-1 matched-evidence installed tampers; three R39-2 self-tests (crash +
unrelated FAIL a targeted test, correctly-targeted PASSES); one NONEMPTY
disk-backed-cache smoke. R17..R38 preserved.

LOCAL 5.2.3: suite 893/0 GATE PASS (gate_selfcheck n=148); acceptance 77/77 GATE
PASS (isolated rebuild+install), all R39-1 installed tampers REJECTED (anchor
MATCHES), all three R39-2 self-tests pass, the NONEMPTY smoke passes, UNPINNED
empty-scene smoke still shape_ok=True anchor_ok=True. Mac four-version matrix NOT
run (4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46378487936 (headSha c2ff44b = fix 349cc0f + push-trigger
toggle; branch tip is the clean revert + this doc). GENUINELY PASS, verified in the
downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=893 failed=0 total=893
    expected=893 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=148 and
    INVENTORY total=893;
  * all 11 R39-1 gate cases PASS on every version, no FAIL anywhere;
  * ACCEPT_DONE version=5.2.3 passed=77 failed=0 total=77 expected=77 ok=yes;
  * R39-1 installed tampers PASS: a report+evidence pair both carrying a float /
    negative / string / missing total REJECTED by the schema gate, anchor MATCHES
    (cache_anchored True);
  * R39-2 self-tests PASS: a crashed child and an unrelated rejection each FAIL a
    targeted test; a correctly-targeted tamper PASSES;
  * NONEMPTY disk-backed-cache smoke PASS; UNPINNED empty-scene smoke still PASS;
  * honest certify invoked=27 missing_ev=[] mismatch=[]; real-batch "ALL CHECKS
    PASSED (real subprocesses)"; 0 genuine crash signatures.
Independent review of commit 349cc0f still required before certification is claimed
restored. No merge, publication, or spending.


================================================================================
ROUND 38 — MALFORMED (NON-LIST) CACHE INVENTORY ARRAY ACCEPTED (commit 06de7b1)
================================================================================

BLOCKER R38-1 (reviewer, on commit 7bf5fad). R37 rejects malformed individual
items but the gate read `items = cdu.get("items") or []`, coercing a missing /
null / {} / "" items field to an empty list. The per-item validity loop (R37-1)
then ran zero times, the measured/null sums read as a clean zero, and — because
gate_check._norm_cache normalises a non-list items identically in the report and
in the recorded evidence — a report+evidence pair both carrying the SAME malformed
items also passed the R36-1 anchor. The schema hole and the anchor cancelled out.

REPRO (real Blender 5.2.3, before the fix; scratchpad/repro_r38.py). Built a real
report + recorded evidence, set items to a non-list in BOTH:
  * cloth scene (unmeasured=1): no R38 schema objection — caught only incidentally
    by R31-2 (unmeasured 1 != 0 null items);
  * cache-free scene (measured zero, unmeasured=0): anchored=True and ZERO cache
    objections — a malformed inventory certified. Unambiguous fail-open.

FIX (tests/gate_check.py, certification mode, INDEPENDENT of the anchor so a
report+evidence pair sharing the same malformed block is still rejected):
  * items MUST be an explicit list ([] for a genuinely cache-free scene); a null /
    {} / "" / missing items field is rejected (R38-1);
  * the summary must be stated and correctly typed: measured a bool, unmeasured a
    non-negative int — closes the gap where garbling them to null disabled the
    R31-2/R32-2 agreement checks (R32-2 only fired when items was truthy);
  * a per-item bytes count must be non-negative (a byte size is a count); null
    stays a legitimate unread size.
Honest empty / unknown / partial inventories (always an explicit list + typed
summary, as the production report emits) are unaffected. Post-fix the repro is
caught on every case (None/{}/""/missing, cloth + cache-free), anchored=True yet
R38-1 fires — the schema gate is independent of the anchor.

RELIABILITY NOTE (reviewer): the R37 pin (one authoritative enumeration in the
win_acceptance child) is a test-harness device that could MASK a production
enumeration regression. Added an UNPINNED end-to-end production CLI smoke on the
REAL installed build (no pin, no instrumentation): confirms the production cache
block has the certified shape AND self-anchors to an independently-called
cache_usage_evidence() through the natural double enumeration on a stable scene.

ALSO FIXED (found while adding regressions): the R32-2 win_acceptance installed
repro wrote `_rep['cache_disk_usage']=...` where `_rep` is the report MODULE, so
the assignment raised TypeError and the child crashed BEFORE writing any report;
the gate rejected the EMPTY report, so the check passed WITHOUT exercising the
null-unmeasured path (a vacuous test). Switched to the `_d = _j.loads(out)`
convention so it genuinely exercises the gate.

REGRESSIONS. gate_selfcheck +9 (128 -> 137; suite total 873 -> 882): report-only
non-list (evidence honest, anchor DISAGREES) rejected; report+evidence both
non-list (anchor MATCHES) still rejected by the schema gate; {} / "" / missing
matched variants rejected; negative per-item bytes rejected; non-bool measured
rejected; null unmeasured on an EMPTY items list (the R32-2 gap) rejected; honest
explicit cache-free inventory accepted. win_acceptance 66 -> 69 (report nulls its
items with evidence intact -> REJECTED, anchor disagrees; report AND evidence both
null items -> anchor MATCHES yet REJECTED by the schema gate; UNPINNED production
smoke). R17..R37 preserved.

LOCAL 5.2.3: suite 882/0 GATE PASS (gate_selfcheck n=137); acceptance 69/69 GATE
PASS (isolated rebuild+install), all R38-1 installed checks pass, UNPINNED smoke
shape_ok=True anchor_ok=True, honest certify invoked=27 missing_ev=[] mismatch=[],
real report cache_anchored True, honest unknown accepted. Mac four-version matrix
NOT run (4.2.9/4.5.9/5.0.1 builds absent) — four-version coverage via Windows CI.

RESULT — Windows CI run 46231918640 (headSha e7bec45 = fix 06de7b1 + push-trigger
toggle; branch tip is the clean revert + this doc). GENUINELY PASS, verified in the
downloaded log artifacts:
  * 4× SUITE_DONE version=<4.2.9|4.5.9|5.0.1|5.2.3> passed=882 failed=0 total=882
    expected=882 ok=yes, each with GROUP_COUNT gate_selfcheck_tests n=137;
  * all 9 R38-1 gate cases PASS on every version (0 failing), no FAIL anywhere;
  * ACCEPT_DONE version=5.2.3 passed=69 failed=0 total=69 expected=69 ok=yes
    (69 PASS / 0 FAIL);
  * R38-1 installed checks PASS: report-only null items -> REJECTED, anchor
    DISAGREES (anchored False); report+evidence both null items -> anchor MATCHES
    (anchored True) yet REJECTED by the schema gate (shape check independent of the
    anchor); corrected R32-2 repro now REJECTED via the gate; UNPINNED production
    smoke shape_ok=True anchor_ok=True;
  * honest certify PASS (invoked=27 missing_ev=[] mismatch=[]); real report
    cache_anchored True; honest unknown inventory still ACCEPTED; R37-1 checks pass;
  * real-batch "ALL CHECKS PASSED (real subprocesses)"; 0 crash signatures; all
    four jobs succeeded (every gate step exited 0 = GATE PASS, version-enforced).
Independent review of commit 06de7b1 still required before certification is claimed
restored. No merge, publication, or spending.
