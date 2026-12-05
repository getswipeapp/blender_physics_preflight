# Failsafe — Master Work Inventory

> **DRAFT for independent review. Nothing here authorizes a merge, publication, or
> spend.** Planning/reconciliation document, not a release.
>
> **Created:** 2026-12-05, after certification round R44 (`98fb2e1`). **Revised:**
> 2026-12-05 (rev 2) incorporating the independent inventory review (recalibrated
> completion, corrected effort, added missing capabilities, expanded competitor
> matrix, tightened certification criterion and repairs).
> **Branch:** `failsafe-expanded-hardening` (UNMERGED).
> **Purpose:** reconcile the ENTIRE Failsafe product against the owner's **expanded,
> category-leading** directive — **this expanded scope is owner-directed and
> settled**; this document does not reopen the narrow-vs-expanded question. Single
> canonical inventory superseding the scattered status in `README.md`,
> `PHASE1_STATUS.md`, `strategy/*`, and `research/FLUID_GN_CACHE_NOTES.md`.

---

## 0. How to read this document

- **Status:** `DONE` · `PARTIAL` · `OUTSTANDING` · `EXCLUDED→OUTSTANDING` (was excluded,
  now in expanded scope) · `UNVERIFIED`.
- **Task IDs are stable** (`AREA-nn`); never renumber.
- **Priority:** `P0` leadership-blocking · `P1` strong value · `P2` nice-to-have · `P3`
  speculative.
- **Effort** = rough **ideal engineering-days** (planning figure, not a quote); ranges
  show uncertainty.
- **Completion %** is computed from the **weighted inventory (§8)**, NOT the test count.
  The 954-test suite proves the *implemented* core is sound; it says nothing about
  *unbuilt* scope.

**Verification discipline (do not weaken):** competitor **prices** were confirmed on
first-party Superhive listings (2026-11-13/14; competitor *set* re-confirmed current
2026-12-05). Per-competitor **feature** cells are **not** all individually verified —
a listing establishes a price, not every capability. "Unknown ≠ absent": unestablished
capabilities are `? n/v`, never "no." **A definite-negative (✖) is used only where
first-party evidence supports it.** No feature-count padding; no double completion
credit.

**Review status note (rev 2):** the inventory reviewer verified the repository
documents; they did **not** verify current competitor listings or CI-artifact
contents — those remain unverified by the reviewer (the CI artifacts were, however,
verified by the build process that produced the R44 numbers).

---

## 1. Scope reconciliation (the core finding)

Two product definitions exist; the owner has chosen the second, and it is **settled**:

| | Repo's shipped/roadmapped scope | **Owner's expanded directive (the target)** |
|---|---|---|
| Identity | read-only physics & sim-cache checker | **category-leading render-preflight suite** |
| Render-readiness (textures, camera, output, compositor, devices…) | **excluded** | **included** |
| Repairs / auto-fix | **excluded** (read-only promise) | **included** — optional, transactional, recoverable |
| Reporting | text + JSON | + HTML/CSV, profiles, suppressions |
| Pipeline/automation | CLI + batch + opt-in render banner | + render-manager integration, profiles, test render |

Measured against the **narrow** product, Failsafe is ~90% done; against the
**category-leading** product it is **~42–43%** done (§8). The gap is the expanded
scope. (The earlier ~50% self-estimate over-credited the done core and under-weighted
the expanded scope; this revision corrects both — see §8.)

---

## 2. Area A — Certification hardening

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| CERT-01 | Fail-closed gate verdict (never trusts exit code; rejects crashed/short/inconsistent runs) | DONE | P0 | — | Gate rejects every crafted bad log, 4 versions | `gate_check.py`, `gate_selfcheck_tests` n=209 | — |
| CERT-02 | CLI-child certification (report + same-child invocation/findings/provenance/cache evidence) | DONE | P0 | CERT-01 | Honest scan certifies; every tamper rejected for its rule | `win_acceptance.py` 105/105 | — |
| CERT-03 | Type/coercion, evidence-impersonation, cache-honesty, finding-schema, container-type closures (R39–R44) | DONE | P0 | CERT-02 | Each closed + discriminating regression on real Blender | `FLUID_GN_CACHE_NOTES.md` R39–R44 | — |
| CERT-04 | Controlled negative-test methodology (single-cause path-diff + revert) across BOTH test layers | PARTIAL | P0 | CERT-02 | win_acceptance 100% controlled; `run_tests` in-suite report/cache `_rej` negatives migrated too | R44 §R44-1 boundary note | 1–2 |
| CERT-05 | Four-version Windows CI, log-content verified | DONE | P0 | CERT-01 | 4× SUITE_DONE ok=yes + ACCEPT_DONE verified in artifacts | CI run 47380554558 | — |
| CERT-06 | **Finite cert-hardening completion criterion** (§2.2) | OUTSTANDING | P0 | CERT-04 | Criterion written, agreed, met on a **frozen candidate** | — | 0.5 |
| CERT-07 | Threat-model matrix: each closed class → a controlled **INVALID**-mutation regression | PARTIAL | P1 | CERT-03 | One matrix proving no single-field mutation of an honest report certifies | per-round notes | 1 |

### 2.2 Finite certification-hardening completion criterion (revised)

Certification hardening is **DONE** when ALL hold against a **single frozen candidate
commit** (a specific SHA, not a moving branch):

1. **Two independent adversarial reviews return PASS on that SAME frozen candidate**,
   with **zero unresolved blockers or regressions** carried between them. A new review
   after any functionality change starts over on the new candidate.
2. **Controlled-negative migration 100% complete across both test layers** (CERT-04),
   and the negatives exercise **controlled INVALID mutations** (not only honest
   reports) — each rejected for its single declared cause.
3. **Threat-model coverage matrix** (CERT-07): every enumerated false-PASS/false-
   NEGATIVE class has a named discriminating regression that fails on the unfixed code
   and passes on the fixed code, on real Blender.
4. **Mutation guarantee:** no single-field, type-sensitive mutation of a genuinely
   certifying report/evidence pair certifies.
5. **Four-version Windows CI + local installed acceptance green, log-content
   verified**, documented coverage limits included.
6. **Reopen rule:** any change to certification-relevant functionality **reopens**
   the affected certification; the frozen-candidate clock resets for the touched area.

Until §2.2 is agreed and met, certification is "hardened, not yet closed."

---

## 3. Area B — Competitive research & feature-by-feature gap analysis

**Competitor research is promoted AHEAD of expanded feature development** (so parity
claims and build priorities rest on verified facts, not assumptions).

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| COMP-01 | Superhive census of the preflight/cache niche | DONE (~80–85%) | P1 | — | Niche swept; disk-cache tier (3 tools) confirmed | `COMPETITOR_CENSUS.md` | — |
| COMP-02 | First-party **price** verification, overlapping set | DONE | P1 | COMP-01 | Prices read on first-party listings, dated | `FEATURE_MATRIX.md` | — |
| COMP-03 | Competitor-set currency re-check | DONE (2026-12-05) | P1 | COMP-01 | Set unchanged; no new disk-cache entrant | web refresh (this round) | — |
| COMP-04 | **Per-feature, per-competitor** verification — EVERY matrix cell first-party-confirmed or `? n/v`; **every ✖ and every superiority claim evidenced** | OUTSTANDING | **P0** (before feature dev) | COMP-01 | No unverified definite-negative or "we beat X" claim survives | partial in FEATURE_MATRIX | 4–6 |
| COMP-05 | Living feature matrix kept current (prices move; new entrants) | PARTIAL | P2 | COMP-04 | A dated matrix re-confirmed before any public claim | FEATURE_MATRIX disclaimer | ongoing |

**Consolidated competitor matrix (verification-labelled; expanded per review).** Prices
are first-party advertised list prices on the dates shown and **must be re-confirmed
live before any public use.** Feature cells are **provisional pending COMP-04**;
superiority claims and ✖ cells are flagged where not yet first-party-verified.

| Product | List price (dated) | Reads cache **files on disk** | Every frame vs sampled | Physics **setup** | Honest "Couldn't verify" | Read-only | Headless/pipeline | Repairs |
|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Failsafe** (this) | undecided | ✅ (own code) | **every frame** (own code) | ✅ 16 | ✅ | ✅ (opt-in writes only) | ✅ CLI/batch/exit | ✖ today (expanding) |
| Cache Guardian | $14 (11-13) | ✅ (listing) | **sampled** (own page) | ? n/v | ? n/v | default yes; 1-click re-bake | ? n/v | re-bake |
| Cache Commander | $9.99 (11-14) | ✅ (listing) | ? n/v | ? n/v | ? n/v | scan yes; delete/move | background folder batch + pipeline cmd | delete/move |
| MotionLab | $39 (11-13) | Rigid Body only, Win-only (listing) | ? n/v | ? n/v | ? n/v | preflight part yes | ? n/v | ? n/v |
| **Preflight (Skava)** | $9.99 (11-13) | ? n/v (census: "never baked" flag only; **renders a test frame**) | n/a | ? n/v | ? n/v | **? n/v (census: changes settings while probing)** | ? n/v | ? n/v |
| **Render Ready** | **$19/49/99 UNVERIFIED** (gap-list only; not on a confirmed first-party listing) | ? n/v | n/a | ? n/v | ? n/v | ? n/v | ? n/v | ? n/v (claimed: profiles, material health, VRAM est.) |
| SceneCheck | $3 (11-13) | ? n/v (census: bake-flag/state only) | n/a | ? n/v | ? n/v | checker + fixes | ? n/v | fixes |
| RabbidRender Inspector | $2.99 | ? n/v (flag) | n/a | ? n/v | ? n/v | read-only | pre-job | ? n/v |
| Triage / CG General | $7.49–9.99 | ? n/v (~98 general checks) | n/a | ? n/v | ? n/v | read-only | ? n/v | ? n/v |
| Render Guard | $19.99 Pro | ? n/v (crash prevention) | n/a | ? n/v | ? n/v | optimizers destructive | ? n/v | optimizers |

Legend: ✅ first-party-established · ✖ definite-no with evidence · `? n/v` not verified.
**Note (rev 2):** cells previously shown as ✖ for competitors (e.g. "SceneCheck ✖ disk
cache") are downgraded to `? n/v` until COMP-04 confirms each against the live listing;
"Render Ready" pricing/features are explicitly **UNVERIFIED** (carried from the stale
gap list, not a confirmed first-party source). The only ✅/✖ retained are Failsafe's
own code behaviour and claims a competitor states on its own page.

**Defensible wedge (pending COMP-04):** per-frame, required-range on-disk cache
verification **+** 16 physics-setup diagnostics **+** honest "Couldn't verify," in one
read-only tool with a headless path. **Do not** claim batch isolation is unique.

---

## 4. Area C — Simulation coverage & deeper cache integrity

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| PHYS-01 | 16 physics-setup checks (#1–16) | DONE | P0 | — | Pass+fail fixture per check, 4 versions | `checks_setup.py`; suite | — |
| CACHE-01 | 11 cache checks (#17–27) | DONE | P0 | — | Fixture per check; real bakes | `checks_cache.py`, `cache_inspect.py` | — |
| CACHE-02 | Per-frame SHA-256 change detection (#27), Fluid stages + GN disk bakes | DONE | P0 | CACHE-01 | Byte-change detected; packed GN → "Couldn't verify" | `cachehash.py` | — |
| CACHE-03 | Settings/FPS baseline staleness (#23/#26) via external sidecar | DONE | P1 | — | Change-since-baseline flagged; no `.blend` write | `baseline.py` | — |
| PHYS-02 | **Dynamic Paint** coverage | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache checks + fixtures, 4 versions | README | 3–5 |
| PHYS-03 | **Hair dynamics** coverage (mixed particle/cloth cache) | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache; mixed type-code caveat handled | README; `cache_inspect.py` | 3–5 |
| PHYS-04 | **Multi-scene / multi-view-layer** coverage (checks run across every scene + render view layer, not just the active one) | PARTIAL | P1 | — | Every scene/view-layer scanned; cross-scene ownership already done for #25 extended to all checks | `cache_inspect.py` (ownership across scenes) | 2–3 |
| CACHE-04 | **Alembic (.abc)** cache verification | OUTSTANDING | P2 | — | MeshSequence/Transform cache presence/range | GAP_LIST A5 | 4–6 |
| CACHE-05 | **USD** cache/payload coverage | OUTSTANDING | P3 | — | Scope defined; presence/path checks | — | 4–6 |
| CACHE-06 | Live default-location cache-bind coverage (headless limitation) | PARTIAL | P2 | — | A shipped pre-baked fixture or GUI-session test | R43/R44 notes | 2–3 |
| CACHE-07 | Deeper integrity (corrupt-but-well-formed payload detection) | OUTSTANDING | P3 | CACHE-02 | Beyond structural header, where feasible | `cache_inspect.py` note | 5–8 |

---

## 5. Area D — General render preflight (largest scope gap; expanded per review)

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| RPF-01 | Missing textures / image files not on disk | OUTSTANDING | P0 | — | Every `Image` filepath verified on disk | — | 1–2 |
| RPF-02 | No active camera / camera hidden from render | OUTSTANDING | P0 | — | Scene camera present + render-visible | — | 0.5 |
| RPF-03 | Invalid/unwritable output path | OUTSTANDING | P0 | — | Output dir exists + writable; frame pattern sane | — | 0.5–1 |
| RPF-04 | Meshes in a render-excluded/hidden collection | OUTSTANDING | P1 | — | Renderable objects in excluded collections flagged | — | 0.5–1 |
| RPF-05 | Absolute paths on images/libs/sounds/clips (extend #22) | PARTIAL | P1 | — | Portability beyond caches | `#22` | 1 |
| RPF-06 | Unpacked external data warning | OUTSTANDING | P1 | — | Packed-vs-unpacked status surfaced | — | 1 |
| RPF-07 | **Linked library dependencies** (missing/broken linked `.blend` libraries) | OUTSTANDING | P1 | — | Every linked library resolvable; broken links flagged | — | 1–2 |
| RPF-08 | **Image sequences / UDIM tiles / fonts** on disk (not just single images) | OUTSTANDING | P1 | RPF-01 | Each frame of a sequence, each UDIM tile, each non-default font verified | — | 1–2 |
| RPF-09 | **Compositor outputs** (File Output / Composite nodes, enabled "Use Nodes", output sockets) | OUTSTANDING | P1 | — | Compositor output paths/sockets valid when compositing is on | — | 1–2 |
| RPF-10 | **Disk space** available for output + bakes | OUTSTANDING | P1 | RPF-03 | Free space vs estimated output/bake size; low-space warning | — | 0.5–1 |
| RPF-11 | **Overwrite risk** (output would overwrite existing frames) | OUTSTANDING | P1 | RPF-03 | Existing frames in the output pattern flagged before render | — | 0.5–1 |
| RPF-12 | **Device / memory checks** (render device set; GPU present; VRAM/system-RAM headroom, honest uncertainty) | OUTSTANDING | P2 | — | Missing/invalid device flagged; memory estimate with "Couldn't verify" where unknowable | — | 2–4 |
| RPF-13 | **Isolated test render** (opt-in: render 1 frame in a subprocess to catch runtime failures) | OUTSTANDING | P2 | AUTO-01 | One-frame test render, crash-isolated, reports pass/fail; opt-in only | — | 2–4 |
| RPF-14 | Add-on dependency detection (nodes from non-built-in add-ons) | OUTSTANDING | P2 | — | Scene depends on a non-shipped add-on → flagged | — | 2–3 |
| RPF-15 | Material health (broken links, empty slots, colorspace) | OUTSTANDING | P2 | — | Broken/empty material + colorspace mismatches | — | 3–5 |
| RPF-16 | Output/format/resolution safety | OUTSTANDING | P2 | — | Risky format/resolution/compositor-output combos | — | 2–3 |
| RPF-17 | Workflow profiles (Animation/Still/Game/ArchViz/3D-Print/Farm) | OUTSTANDING | P2 | RPF-01..16 | Named check-set presets gate differently | — | 3–4 |

---

## 6. Area E — Optional repairs (authorized · transactional · recoverable)

**Off-by-default, clearly-separated module.** The read-only scanner stays the default
identity. **No repair without explicit per-action authorization, a transaction, and a
proven rollback — including any EXTERNAL files touched.**

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| REP-00 | Repair framework: explicit authorization → dry-run preview → begin transaction → timestamped backup (`.blend` **and** every external file touched) → apply → verify → **reliable rollback/recovery, incl. after a crash mid-repair** | OUTSTANDING | P0 | — | No repair without a verified restore point; rollback proven incl. external files and interrupted-mid-repair recovery; read-only default preserved | — | 5–8 |
| REP-01 | Make paths relative / repath missing textures | OUTSTANDING | P1 | REP-00, RPF-01 | Fixes verified; original recoverable | — | 2–3 |
| REP-02 | Pack/unpack external data | OUTSTANDING | P1 | REP-00 | Round-trips; backup first | — | 1–2 |
| REP-03 | Set/create missing output path | OUTSTANDING | P2 | REP-00 | Creates only with confirm | — | 1 |
| REP-04 | Orphan-cache move/delete with byte-verify + undo log | OUTSTANDING | P2 | REP-00, #25 | Byte-verified relocate; nothing deleted without confirm + log | GAP_LIST C1/C2 | 3–5 |
| REP-05 | User-triggered re-bake button | OUTSTANDING | P3 | REP-00 | User-initiated only; no silent writes | GAP_LIST C3 | 1–2 |

---

## 7. Areas F–I — reporting, automation, UI, QA, docs, commercial (expanded per review)

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| OUT-01 | Text + JSON report (stable machine contract) | DONE | P0 | — | Schema stable; UNKNOWN token preserved | `report.py`, `cli.py` | — |
| OUT-02 | HTML report | OUTSTANDING | P1 | OUT-01 | Self-contained shareable HTML | GAP_LIST A9 | 2–3 |
| OUT-03 | CSV / machine export | OUTSTANDING | P2 | OUT-01 | Per-finding CSV | — | 1 |
| OUT-04 | Per-sim + total cache disk-usage reporting | DONE | P1 | — | Shown per sim + total | `report.py` | — |
| OUT-05 | **Finding suppressions** (acknowledge/ignore a known finding; persisted, auditable) | OUTSTANDING | P2 | — | A suppressed finding is hidden but recorded + reversible; never suppresses a FAIL silently in CI | — | 1–2 |
| AUTO-01 | Headless CLI, exit codes, `--json`, `--strict`, `--batch`, `--timeout` | DONE | P0 | — | 0/1/2/3 contract; isolated batch | `cli.py`, `batch.py` | — |
| AUTO-02 | Opt-in "check before render" banner (non-blocking) | DONE | P1 | — | Synchronous, non-cancelling console warning | `handlers.py` | — |
| AUTO-03 | Render-manager integration (Deadline/Flamenco/CLI hooks + docs) | OUTSTANDING | P2 | AUTO-01 | Documented integration + sample for ≥1 manager | — | 2–4 |
| AUTO-04 | Config file / saved profiles / per-project settings | OUTSTANDING | P2 | RPF-17 | Persisted, versioned config | — | 2–3 |
| ENG-01 | **Stale-scan invalidation** (results marked stale when the scene changes after a scan) | OUTSTANDING | P1 | — | Edit after scan → results flagged stale, not shown as current | — | 1–2 |
| UI-01 | Viewport panel: scan, select, explain, export, save baseline | DONE | P1 | — | Operators registered + tested | `ui.py`, `operators.py` | — |
| UI-02 | Usability testing (beginner users) + polish pass | PARTIAL | P1 | UI-01 | Findings from ≥3 users folded in | — | 2–4 |
| UI-03 | Results grouping/filtering/severity sort | PARTIAL | P2 | UI-01 | Large-scene UX validated | `ui.py` | 1–2 |
| UI-04 | **Cancellation** of long scans (responsive stop) | OUTSTANDING | P1 | UI-01 | A long scan is cancellable without a hang or partial-corrupt state | — | 1–2 |
| QA-01 | Headless assertion suite (954 cases) + 4-version matrix | DONE | P0 | — | 954/0 on 4 versions via CI | `run_tests.py`, CI | — |
| QA-02 | GUI/operator automated coverage | PARTIAL | P1 | — | Operators exercised headlessly + a real GUI pass | `win_acceptance.py` | 2–3 |
| QA-03 | **Cross-platform regression integrated THROUGHOUT** (macOS + Linux CI alongside Windows, not a late phase) | PARTIAL | P0 | — | Every feature lands green on Win+mac+Linux CI as it ships | Windows CI only | 2–3 + ongoing |
| QA-04 | Local four-version Mac matrix (4.2.9/4.5.9/5.0.1 builds absent) | OUTSTANDING | P2 | — | Builds installed; `run_all_versions.sh` green locally | README | 0.5 |
| QA-05 | **Large-scene performance benchmarks** (scan time/memory on heavy scenes) | OUTSTANDING | P2 | — | Benchmark suite; documented bounds; no pathological blowup | — | 1–2 |
| QA-06 | **Upgrade / uninstall testing** (install over a prior version; clean uninstall; baseline/sidecar migration) | OUTSTANDING | P1 | — | Upgrade preserves settings/baselines; uninstall leaves no orphan state | — | 1–2 |
| DOC-01 | README + install + checks + honest limits | DONE | P1 | — | README says "27 checks"; stale "26 checks" strings in `FEATURE_MATRIX.md` to fix | `README.md` | 0.25 |
| DOC-02 | User guide / per-check "why + fix" docs | PARTIAL | P1 | — | Every check documented for beginners | `help_text.py` | 1–2 |
| DOC-03 | Store listing copy, screenshots, demo video (full-frame-vs-sampled) | OUTSTANDING | P1 | COMP-04 | Listing assets ready (not published) | GAMEPLAN §2 | 2–3 |
| DOC-04 | Pricing decision | OUTSTANDING (owner) | P1 | COMP-04 | Owner sets a price (context $9–14 tier) | FEATURE_MATRIX | owner |
| DOC-05 | Packaging/versioning/changelog/release checklist | PARTIAL | P1 | all P0 | Reproducible build + release gate | `blender_manifest.toml`, CI | 1 |
| COMMERCE-01 | Owner acceptance + go/no-go after independent review | OUTSTANDING (owner) | P0 | all P0 | Owner signs off | — | owner |

---

## 8. Overall completion (weighted, recalibrated per review)

Weights fixed to **remove the core/cache double-credit** (now one combined
"implemented core" weight) and to **raise the expanded-scope share**. This converges
with the reviewer's independent **42.6% (40–50% provisional)** estimate. Weights remain
the owner's main lever; the math is explicit.

| Workstream | Weight | Completion | Contribution |
|---|--:|--:|--:|
| Implemented physics+cache core (checks #1–27, cache_inspect/SHA/baseline) — **single, non-overlapping credit** | 20% | 92% | 18.40 |
| Certification hardening | 7% | 86% | 6.02 |
| Headless CLI / batch / pipeline core | 5% | 85% | 4.25 |
| General render preflight (RPF-01..17, incl. new items) | 16% | 6% | 0.96 |
| Optional repairs (REP-00..05, transactional) | 13% | 0% | 0.00 |
| Deeper sim coverage (Dyn Paint/hair/multi-scene/Alembic/USD/payload) | 9% | 13% | 1.17 |
| Reporting (HTML/CSV/profiles/suppressions) | 6% | 32% | 1.92 |
| Automation / render-manager / profiles / stale-scans | 6% | 18% | 1.08 |
| UI polish + usability + cancellation | 6% | 48% | 2.88 |
| Competitive research (feature-level, COMP-04) | 3% | 62% | 1.86 |
| QA — cross-platform / upgrade-uninstall / benchmarks | 4% | 53% | 2.12 |
| Docs / packaging / pricing / commercial | 5% | 36% | 1.80 |
| **Total** | **100%** | — | **≈42.5%** |

**Overall completion against the expanded, category-leading directive: ~42% (range
40–45%, provisional).** Against the *narrow* physics/sim-cache product it remains ~90%.
The difference is the expanded scope: general render preflight (RPF), transactional
repairs (REP), deeper sim coverage, HTML/CSV + profiles + suppressions, render-manager
integration, cross-platform QA, and commercial readiness.

**Remaining effort (corrected).** The pre-revision P0–P2 task estimates summed to
**61.5–95.5 ideal days** (the earlier "55–85" was an under-sum). The capabilities added
in this revision (RPF-07..13, PHYS-04, REP-00 transactional strengthening, OUT-05,
ENG-01, UI-04, QA-05/06) add **~18–34** more. **Planning allowance: ~85–130 ideal
engineering-days**, pending detailed per-task estimates, plus owner decisions (scope is
settled; pricing, acceptance remain) and usability testing. Excludes P3 speculative
items.

---

## 9. Innovations beyond competitor parity (each with an acceptance criterion)

| ID | Innovation | Why it leads | Acceptance criterion | Prio |
|---|---|---|---|---|
| INNO-01 | Honest "Couldn't verify" as a first-class trust contract | No rival leads with "never a false PASS" | Every check can emit UNKNOWN with reason+next-step; a published "no false PASS" claim backed by the gate | P0 (keep) |
| INNO-02 | Per-frame, required-range cache verification (vs sampled) | The provable wedge vs Cache Guardian | A reproducible demo + test: a missing middle frame FAILs Failsafe and (shown) passes a sampled checker | P0 (keep) |
| INNO-03 | Single-cause, type-sensitive certification harness | A credibility asset rare in add-ons | A written, published threat-model doc + the controlled-negative harness open to inspection (CERT-07) | P1 |
| INNO-04 | Baselined per-frame SHA-256 integrity across point/fluid-stage/GN bakes | Detects silent corruption rivals don't attempt | Byte-change detection test across all three cache families on 4 versions (DONE for #27) | P1 (keep) |
| INNO-05 | Repair with provable rollback (preview→backup→verify→undo, incl. external files) | Turns detect into safely-fix without betraying read-only trust | REP-00 acceptance met: rollback proven incl. external files + interrupted-repair recovery | P1 |
| INNO-06 | Pipeline-native verdict profiles + render-manager recipes | Moves Failsafe from artist tool to studio gate | ≥1 render manager documented + a profile that changes severity gating in CI | P2 |
| INNO-07 | Cross-scene, owner-aware scene cache overview (Blender has an open request for this) | Fills a real Blender gap | A single view listing every cache across all scenes with owner + disk size + verdict | P2 |

---

## 10. Recommended execution sequence (revised)

Cross-platform QA (QA-03) is **continuous throughout**, not a phase. Competitor
verification (COMP-04) comes **before** expanded feature development.

1. **Close certification (Phase A).** Agree + meet §2.2 on a frozen candidate
   (CERT-06), finish CERT-04, publish CERT-07. *Then stop the loop.*
2. **Verify the competition (Phase B, promoted).** COMP-04 — confirm every feature cell
   and superiority claim first-party, so build priorities and marketing rest on fact.
3. **Render-preflight table stakes (Phase D core).** RPF-01/02/03/04/05/06/07/08/09/10/11
   — cheap, read-only, high-visibility parity; the biggest weighted gap, fastest.
4. **Reporting + stale/suppress UX (Phase F).** OUT-02 HTML, OUT-03 CSV, OUT-05
   suppressions, ENG-01 stale scans, UI-04 cancellation.
5. **Repairs framework (Phase E).** REP-00 first (authorize/preview/backup/verify/
   rollback incl. external), then REP-01/02/03 — strictly opt-in, transactional.
6. **Deeper sim + deep preflight (Phases C, D).** PHYS-02/03/04, CACHE-04; RPF-12..17.
7. **Automation + integration (Phase F).** AUTO-03 render-manager, AUTO-04 profiles,
   RPF-13 test render.
8. **UI polish + usability (Phase G).** UI-02/03, QA-02, QA-05 benchmarks.
9. **Owner acceptance + release (Phases H, I).** QA-04 local matrix, QA-06 upgrade/
   uninstall, DOC-02/03/05, DOC-04 pricing, COMMERCE-01. *(QA-03 cross-platform ran
   throughout.)*

---

## 11. Open owner decisions (scope is settled; these remain)

- **Read-only identity vs repairs:** confirm repairs ship off-by-default and
  transactional (REP-00) so the read-only trust story is preserved.
- **Pricing** (DOC-04) — context $9–14 tier; undecided.
- **Which render managers** first (AUTO-03).
- **Priority** of Dynamic Paint / hair / Alembic / USD (P2/P3; owner may raise).

*(Scope is expanded and owner-directed — not reopened here.)*

---

*Companion sources: `strategy/FEATURE_MATRIX.md`, `COMPETITOR_CENSUS.md`,
`COMPETITOR_GAP_LIST.md`, `GAMEPLAN.md`, `README.md`,
`research/FLUID_GN_CACHE_NOTES.md` (R17–R44). No merge, publication, or spending is
authorized by this document.*
