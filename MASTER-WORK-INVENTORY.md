# Failsafe — Master Work Inventory

> **DRAFT for independent review. Nothing here authorizes a merge, publication, or
> spend.** This is a planning/reconciliation document, not a release.
>
> **Created:** 2026-12-05, after certification round R44 (commit `98fb2e1`).
> **Branch:** `failsafe-expanded-hardening` (UNMERGED).
> **Purpose:** reconcile the ENTIRE Failsafe product against the owner's **expanded,
> category-leading** directive — not the older, narrow "physics/sim-cache only"
> roadmap — so that *passing certification is not mistaken for finishing the
> product.* Supersedes the scattered status in `README.md`, `PHASE1_STATUS.md`,
> `strategy/*` and the per-round notes in `research/FLUID_GN_CACHE_NOTES.md` as the
> single canonical inventory.

---

## 0. How to read this document

- **Status vocabulary:** `DONE` (implemented + tested) · `PARTIAL` (some of it
  exists) · `OUTSTANDING` (not started) · `EXCLUDED` (deliberately out of the current
  build) · `UNVERIFIED` (claimed/assumed but not independently confirmed).
- **Task IDs are stable.** Format `AREA-nn`. Never renumber; retire with a note.
- **Priority:** `P0` ship-blocking for category leadership · `P1` strong value ·
  `P2` nice-to-have · `P3` speculative.
- **Effort** is a rough engineering estimate in **ideal days** (one focused
  developer-day), explicitly a planning figure, not a quote. Ranges show uncertainty.
- **Evidence** points at the file/test/source that substantiates a `DONE`/`PARTIAL`.
- **Completion %** at the bottom is computed from the **weighted inventory**, NOT
  from the test count. The 954-test suite proves the *implemented* core is sound; it
  says nothing about the *unbuilt* scope.

**Verification discipline (carried forward, do not weaken):** competitor **prices**
were confirmed on first-party Superhive listings (independent review 2026-11-13/14;
re-confirmed the competitor *set* is unchanged on 2026-12-05). Per-competitor
**feature** cells are **not** individually verified — a listing establishes a price,
not every capability. "Unknown ≠ absent": unestablished capabilities are marked
`? n/v` (not verified), never "no." No feature-count padding; no silent scope cuts.

---

## 1. Scope reconciliation (the core finding)

There are **two different product definitions** in play, and they must be stated
plainly:

| | **Shipped/roadmapped scope** (repo today) | **Owner's expanded directive** |
|---|---|---|
| Identity | A **read-only physics & simulation-cache pre-render checker** | A **category-leading render-preflight suite** |
| Render-readiness (textures, camera, output paths) | **Explicitly excluded** (`README.md` "Known limits"; `FEATURE_MATRIX.md` "Not claimed") | **Included** |
| Repairs / auto-fix | **Explicitly excluded** (read-only promise) | **Included** (optional, preview + backup + rollback) |
| Reporting | text + JSON | + HTML/CSV, profiles |
| Pipeline/automation | CLI + batch + opt-in render banner | + render-manager integration, profiles, automation |

The repo's own strategy docs (`strategy/COMPETITOR_GAP_LIST.md` Tier B note) say the
author would "build B1–B6 and stop there unless you say *go all the way*." **The
expanded directive is the "go all the way" instruction.** This inventory is scoped to
that larger target. Measured against the **narrow** product, Failsafe is ~90% done;
measured against the **category-leading** product, it is roughly **half** done
(§8) — which is why the earlier 90% estimate was correctly withdrawn.

---

## 2. Area A — Certification hardening

The adversarial review loop (R17→R44) has hardened the certification gate against a
*false PASS*. It is near complete but has run without a **finite stopping rule** —
addressed in §2.2.

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| CERT-01 | Fail-closed gate verdict (no PASS on a crashed/short/inconsistent run; never trusts exit code) | DONE | P0 | — | Gate rejects every crafted bad log; all four versions | `tests/gate_check.py`, `gate_selfcheck_tests` (n=209) | — |
| CERT-02 | CLI-child certification (report + same-child invocation/findings/provenance/cache evidence) | DONE | P0 | CERT-01 | Honest scan certifies; every tamper rejected for its rule | `win_acceptance.py` (105/105) | — |
| CERT-03 | Type/coercion, evidence-impersonation, cache-honesty, finding-schema, container-type closures (R39–R44) | DONE | P0 | CERT-02 | Each closed with a discriminating regression on real Blender | `FLUID_GN_CACHE_NOTES.md` R39–R44 | — |
| CERT-04 | Controlled negative-test methodology (single-cause path-diff + revert) in the shared helpers | PARTIAL | P1 | CERT-02 | **win_acceptance 100% controlled**; `run_tests` in-suite `_rej` report/cache negatives NOT all migrated | R44 §R44-1 boundary note | 1–2 |
| CERT-05 | Four-version Windows CI, log-content verified (not job status) | DONE | P0 | CERT-01 | 4× SUITE_DONE ok=yes + ACCEPT_DONE verified in artifacts | CI run 47380554558 | — |
| CERT-06 | **Finite cert-hardening completion criterion** (see §2.2) | OUTSTANDING | P0 | CERT-04 | Criterion written, agreed, and met | — | 0.5 |
| CERT-07 | Documented threat model: each closed class → ≥1 regression; mutation-style guarantee | PARTIAL | P1 | CERT-03 | A single-field mutation of an honest report never certifies (proved per class, not yet as one matrix) | per-round notes | 1 |

### 2.2 Finite certification-hardening completion criterion (proposed)

Certification hardening is **DONE** when ALL hold — a bounded, checkable target that
ends the open-ended loop without weakening correctness:

1. **No new blocker class for two consecutive independent adversarial reviews.** Each
   review targets the published threat model; two back-to-back `PASS` verdicts (no
   new class of false-PASS/false-NEGATIVE) closes it. A new *instance* of an
   already-closed class is a regression bug, not a reopening.
2. **Controlled-negative migration 100% complete across BOTH test layers**
   (`win_acceptance` done; `tests/run_tests.py` report/cache `_rej` negatives migrated
   to the controlled helper — CERT-04).
3. **Threat-model coverage matrix** (CERT-07): every enumerated false-PASS class has a
   named, discriminating regression that fails on the unfixed code and passes on the
   fixed code, on real Blender.
4. **Mutation guarantee:** no single-field, type-sensitive mutation of a genuinely
   certifying report/evidence pair certifies (enforced by the single-cause helpers).
5. **Four-version Windows CI + local installed acceptance green, log-content verified**,
   with the honest coverage limitations documented (e.g. live default-location cache
   bind not drivable headless).

Until §2.2 is agreed and met, treat certification as "hardened, not yet closed."

---

## 3. Area B — Competitive research & feature-by-feature gap analysis

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| COMP-01 | Superhive census of the preflight/cache niche | DONE (~80–85%) | P1 | — | Niche swept; disk-cache tier (3 tools) confirmed complete | `strategy/COMPETITOR_CENSUS.md` | — |
| COMP-02 | First-party **price** verification of the overlapping set | DONE | P1 | COMP-01 | Prices read on first-party listings, dated | `strategy/FEATURE_MATRIX.md` | — |
| COMP-03 | Competitor-set currency re-check | DONE (2026-12-05) | P1 | COMP-01 | Set unchanged; no new disk-cache entrant found | web refresh (this round) | — |
| COMP-04 | **Per-feature** verification, each competitor, each capability | OUTSTANDING | P1 | COMP-01 | Every matrix cell either first-party-confirmed or marked `? n/v` with the source checked | partial in FEATURE_MATRIX | 3–5 |
| COMP-05 | Living feature matrix kept current (prices change; new entrants) | PARTIAL | P2 | COMP-04 | A dated matrix re-confirmed before any public claim | FEATURE_MATRIX disclaimer | ongoing |

**Consolidated competitor matrix (verification-labelled).** Disk-cache tier is the
true head-to-head; the rest are general validators that read only Blender's *bake
flag*. Prices are first-party advertised list prices on the dates shown and **must be
re-confirmed live before any public use** (they move and go on promo).

| Product | List price (first-party, dated) | Reads cache **files on disk** | Every frame vs sampled | Physics **setup** checks | Honest "Couldn't verify" | Read-only | Headless/pipeline | Repairs |
|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Failsafe** (this) | undecided | ✅ | **every frame** | ✅ 16 | ✅ | ✅ (opt-in writes only) | ✅ CLI/batch/exit codes | ✖ by design (expanding) |
| Cache Guardian | $14 (11-13) | ✅ | **sampled** (start/end/interior) | ? n/v | ? n/v | default yes; 1-click re-bake | ? n/v | re-bake |
| Cache Commander | $9.99 (11-14) | ✅ | ? n/v | ? n/v (cache size/mover) | ? n/v | scan yes; delete/move files | background folder batch + pipeline cmd | delete/move |
| MotionLab | $39 (11-13) | **Rigid Body only**, Windows-only | ? n/v | ? n/v | ? n/v | preflight part yes | ? n/v | ? n/v |
| SceneCheck | $3 (11-13) | ✖ (bake flag only) | n/a | ✖ | ✖ | checker + fixes | ? n/v | fixes |
| RabbidRender Inspector | $2.99 | ✖ (flag) | n/a | ? n/v | ? n/v | read-only | pre-job | ✖ |
| Triage / CG General | $7.49–9.99 | ✖ (~98 general checks) | n/a | ✖ | ? n/v | read-only | ? n/v | ? n/v |
| Render Guard | $19.99 Pro | ✖ (crash prevention) | n/a | ✖ | ? n/v | optimizers destructive | ? n/v | optimizers |

Legend: ✅ established · ✖ definite-no with evidence · `? n/v` not verified (no public
evidence either way). Sources: `strategy/FEATURE_MATRIX.md`, `COMPETITOR_CENSUS.md`,
first-party Superhive listings linked therein.

**Defensible wedge (lead with these):** per-frame, required-range, on-disk cache
verification **+** 16 physics-setup diagnostics **+** honest "Couldn't verify" in one
read-only tool, with a headless pipeline path. **Do not** claim batch isolation is
unique (Cache Commander overlaps).

---

## 4. Area C — Simulation coverage & deeper cache integrity

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| PHYS-01 | 16 physics-setup checks (#1–16) | DONE | P0 | — | Pass+fail fixture per check, 4 versions | `checks_setup.py`; suite | — |
| CACHE-01 | 11 cache checks (#17–27): presence/range/gaps/portable/clash/orphan/cloud/baseline/SHA | DONE | P0 | — | Fixture per check; real bakes | `checks_cache.py`, `cache_inspect.py` | — |
| CACHE-02 | Per-frame SHA-256 cache-hash change detection (#27) incl. Fluid stages + GN disk bakes | DONE | P0 | CACHE-01 | Byte-change detected; packed GN → "Couldn't verify" | `cachehash.py` | — |
| CACHE-03 | Settings/FPS baseline staleness (#23/#26) via external sidecar | DONE | P1 | — | Change-since-baseline flagged; no `.blend` write | `baseline.py` | — |
| PHYS-02 | **Dynamic Paint** coverage | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache checks + fixtures, 4 versions | README "out of scope v1" | 3–5 |
| PHYS-03 | **Hair dynamics** coverage (mixed particle/cloth cache) | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache + the mixed-type-code caveat handled | README; `cache_inspect.py` note | 3–5 |
| CACHE-04 | **Alembic (.abc)** cache verification (A5) | OUTSTANDING | P2 | — | MeshSequence/Transform cache presence/range verified | GAP_LIST A5 | 4–6 |
| CACHE-05 | **USD** cache/payload coverage | OUTSTANDING | P3 | — | Scope defined; presence/path checks | — | 4–6 |
| CACHE-06 | Live default-location cache-bind coverage (headless limitation) | PARTIAL | P2 | — | A shipped pre-baked fixture or GUI-session test | R43/R44 notes | 2–3 |
| CACHE-07 | Deeper integrity (corrupt-but-well-formed payload detection) | OUTSTANDING | P3 | CACHE-02 | Beyond structural header: payload sanity where feasible | `cache_inspect.py` module note | 5–8 |

---

## 5. Area D — General render preflight (the biggest scope gap)

Currently **excluded**. This is the bulk of what makes a *category-leading* render
preflight suite and is where competitors look "broad."

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| RPF-01 | Missing textures / image files not on disk (B1) | OUTSTANDING | P0 | — | Every `Image` with a filepath verified on disk; UDIM-aware | — | 1–2 |
| RPF-02 | No active camera / camera hidden from render (B2) | OUTSTANDING | P0 | — | Scene camera present + render-visible | — | 0.5 |
| RPF-03 | Invalid/unwritable output path (B3) | OUTSTANDING | P0 | — | Output dir exists + writable; frame pattern sane | — | 0.5–1 |
| RPF-04 | Meshes in a render-excluded collection (B4) | OUTSTANDING | P1 | — | Renderable objects in excluded/hidden collections flagged | — | 0.5–1 |
| RPF-05 | Absolute paths on images/libs/sounds/clips (B5; extend #22) | PARTIAL | P1 | — | Portability check beyond caches | `#22` (cache paths only) | 1 |
| RPF-06 | Unpacked external data warning (B6) | OUTSTANDING | P1 | — | Linked libs / packed-vs-unpacked status surfaced | — | 1 |
| RPF-07 | Add-on dependency detection (nodes from non-built-in add-ons) (B7) | OUTSTANDING | P2 | — | Scene depends on a non-shipped add-on → flagged | — | 2–3 |
| RPF-08 | Material health (broken links, empty slots, colorspace) (B8) | OUTSTANDING | P2 | — | Broken/empty material + colorspace mismatches | — | 3–5 |
| RPF-09 | Output/format/resolution safety (B9) | OUTSTANDING | P2 | — | Risky format/resolution/compositor-output combos | — | 2–3 |
| RPF-10 | Workflow profiles (Animation/Still/Game/ArchViz/3D-Print/Farm) (B10) | OUTSTANDING | P2 | RPF-01..09 | Named check-set presets gate differently | — | 3–4 |
| RPF-11 | VRAM / render-time / scene-bloat estimates (B11) | OUTSTANDING | P3 | — | Heuristic estimates with honest uncertainty | — | 5–8 |

---

## 6. Area E — Optional repairs (preview · backup · rollback)

**New capability class.** It conflicts with the current read-only promise, so it must
be a clearly-separated, off-by-default, opt-in module — the read-only scanner stays
the default identity.

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| REP-00 | Repair framework: dry-run preview → explicit confirm → timestamped backup → reliable rollback | OUTSTANDING | P0 | — | No repair without a verified restore point; rollback proven; read-only default preserved | — | 4–6 |
| REP-01 | Make paths relative / repath missing textures (fix for RPF-01/05) | OUTSTANDING | P1 | REP-00, RPF-01 | Fixes verified; original recoverable | — | 2–3 |
| REP-02 | Pack/unpack external data (fix for RPF-06) | OUTSTANDING | P1 | REP-00 | Round-trips; backup first | — | 1–2 |
| REP-03 | Set/create missing output path (fix for RPF-03) | OUTSTANDING | P2 | REP-00 | Creates only with confirm | — | 1 |
| REP-04 | Orphan-cache move/delete with byte-verify + undo log (opt-in; C1/C2) | OUTSTANDING | P2 | REP-00, #25 | Byte-verified relocate; nothing deleted without confirm + log | GAP_LIST C1/C2 | 3–5 |
| REP-05 | User-triggered re-bake button (calls Blender's own op; C3) | OUTSTANDING | P3 | REP-00 | User-initiated only; no silent writes | GAP_LIST C3 | 1–2 |

---

## 7. Areas F–I — reporting, automation, UI, QA, docs, commercial

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| OUT-01 | Text + JSON report (stable machine contract) | DONE | P0 | — | Schema stable; UNKNOWN token preserved | `report.py`, `cli.py` | — |
| OUT-02 | HTML report (A9) | OUTSTANDING | P1 | OUT-01 | Self-contained, shareable HTML | GAP_LIST A9 | 2–3 |
| OUT-03 | CSV / machine export for dashboards | OUTSTANDING | P2 | OUT-01 | Per-finding CSV | — | 1 |
| OUT-04 | Per-sim + total cache disk-usage reporting | DONE | P1 | — | Shown per sim + total | `report.py` | — |
| AUTO-01 | Headless CLI, exit codes, `--json`, `--strict`, `--batch`, `--timeout` | DONE | P0 | — | 0/1/2/3 contract; isolated batch | `cli.py`, `batch.py` | — |
| AUTO-02 | Opt-in "check before render" banner (non-blocking) | DONE | P1 | — | Synchronous, non-cancelling console warning | `handlers.py` | — |
| AUTO-03 | Render-manager integration (Deadline/Flamenco/CLI hooks + docs) | OUTSTANDING | P2 | AUTO-01 | Documented integration + sample for ≥1 manager | — | 2–4 |
| AUTO-04 | Config file / saved profiles / per-project settings | OUTSTANDING | P2 | RPF-10 | Persisted, versioned config | — | 2–3 |
| UI-01 | Viewport panel: scan, select, explain, export, save baseline | DONE | P1 | — | All operators registered + tested | `ui.py`, `operators.py` | — |
| UI-02 | Usability testing with real/beginner users; polish pass | PARTIAL | P1 | UI-01 | Findings from ≥3 users folded in | — | 2–4 |
| UI-03 | In-panel results grouping/filtering/severity sort, progress for long scans | PARTIAL | P2 | UI-01 | Large-scene UX validated | `ui.py` | 1–2 |
| QA-01 | Headless assertion suite (954 cases) + 4-version matrix | DONE | P0 | — | 954/0 on 4 versions via CI | `tests/run_tests.py`, CI | — |
| QA-02 | GUI/operator automated coverage | PARTIAL | P1 | — | Operators exercised headlessly; a real GUI pass | `win_acceptance.py` | 2–3 |
| QA-03 | Cross-platform regression (Windows CI done; macOS/Linux matrix) | PARTIAL | P1 | — | macOS + Linux CI added | Windows CI only | 2–3 |
| QA-04 | Local four-version Mac matrix (4.2.9/4.5.9/5.0.1 builds absent) | OUTSTANDING | P2 | — | Builds installed; `run_all_versions.sh` green locally | README | 0.5 |
| DOC-01 | README + install + checks + honest limits | DONE | P1 | — | Accurate (README says "27 checks"); stale "26 checks" strings in `strategy/FEATURE_MATRIX.md` to fix | `README.md` | 0.25 |
| DOC-02 | User guide / per-check "why + fix" docs | PARTIAL | P1 | — | Every check documented for beginners | `help_text.py` | 1–2 |
| DOC-03 | Store listing copy, screenshots, demo video (the full-frame-vs-sampled demo) | OUTSTANDING | P1 | — | Listing assets ready (not published) | GAMEPLAN §2 | 2–3 |
| DOC-04 | Pricing decision | OUTSTANDING (owner) | P1 | COMP-04 | Owner sets a price (context: $9–14 tier) | FEATURE_MATRIX §Pricing | owner |
| DOC-05 | Packaging/versioning/changelog/release checklist | PARTIAL | P1 | all P0 | Reproducible build + release gate | `blender_manifest.toml`, CI | 1 |
| COMMERCE-01 | Owner acceptance + go/no-go after independent review | OUTSTANDING (owner) | P0 | all P0 | Owner signs off | — | owner |

---

## 8. Overall completion (weighted, honest)

Completion is a **weighted roll-up** toward the *category-leading* target. Weights are
the author's judgement of each area's share of that target and are the main lever the
owner should adjust; the table makes the math transparent.

| Workstream | Weight | Completion | Contribution |
|---|--:|--:|--:|
| Core engine + 27 physics/cache checks | 22% | 92% | 20.2 |
| Cache integrity depth (SHA/baseline/cloud/orphan) | 8% | 90% | 7.2 |
| Certification hardening | 8% | 85% | 6.8 |
| Headless CLI / batch / pipeline core | 6% | 85% | 5.1 |
| General render preflight (RPF-01..11) | 14% | 5% | 0.7 |
| Optional repairs (REP-00..05) | 12% | 0% | 0.0 |
| Deeper sim coverage (Dyn Paint/hair/Alembic/USD/payload) | 8% | 15% | 1.2 |
| Reporting (HTML/CSV/profiles) | 5% | 35% | 1.8 |
| Automation / render-manager / profiles | 5% | 20% | 1.0 |
| UI polish + usability testing | 5% | 55% | 2.8 |
| Competitive research (feature-level) | 2% | 70% | 1.4 |
| Docs / packaging / pricing / commercial | 5% | 40% | 2.0 |
| **Total** | **100%** | — | **≈50%** |

**Overall completion against the expanded, category-leading directive: ~48–55%
(point estimate ~50%).** Against the *narrow* physics/sim-cache product it is ~90%,
which is the figure that was previously (and, for the narrow scope, reasonably)
quoted. The gap between the two numbers **is** the expanded scope: general render
preflight (RPF), repairs (REP), deeper sim coverage, HTML/CSV + profiles, render-
manager integration, and commercial readiness.

**Remaining effort (very rough):** summing the P0–P2 `OUTSTANDING`/`PARTIAL` estimates
above gives on the order of **55–85 ideal engineering-days**, plus owner decisions
(pricing, acceptance) and usability testing. This excludes P3 speculative items and
assumes the certification loop is closed via the §2.2 finite criterion rather than run
indefinitely.

---

## 9. Innovations beyond competitor parity (genuinely valuable, not padding)

| ID | Innovation | Why it leads | Prio |
|---|---|---|---|
| INNO-01 | **Honest "Couldn't verify" everywhere** as a first-class trust contract (stable `UNKNOWN` token) | No competitor leads with "never a false PASS"; it is the whole trust story for a render-safety gate | P0 (keep) |
| INNO-02 | **Per-frame, required-range** cache verification (vs sampled) with a 15-sec demo of a missing middle frame | The single most provable wedge vs Cache Guardian | P0 (keep) |
| INNO-03 | **Single-cause, type-sensitive certification harness** (the R17–R44 methodology) | A reusable, publishable "prove the gate can't false-PASS" framework — rare in add-ons; a credibility asset | P1 |
| INNO-04 | **Baselined per-frame SHA-256 integrity** across point/fluid-stage/GN bakes | Detects silent cache corruption competitors don't attempt | P1 (keep) |
| INNO-05 | **Repair with provable rollback** (REP-00) — a safety-gated fix model (preview→backup→verify→undo) | Turns "detect" into "safely fix" without betraying the read-only trust | P1 |
| INNO-06 | **Pipeline-native verdict profiles** (per-project severity gates) + render-manager recipes | Moves Failsafe from artist tool to studio gate | P2 |
| INNO-07 | **Scene cache overview** (Blender has an open feature request for this; none ship a cross-scene owner-aware view) | Fills a real Blender gap competitors don't | P2 |

---

## 10. Recommended execution sequence

Mapped to the directive's phases A–I, ordered by value-per-day and dependency:

1. **Close certification (Phase A).** Agree + meet §2.2 (CERT-06), finish CERT-04
   migration, publish the CERT-07 threat-model matrix. *Then stop the loop.*
2. **Grab render-preflight table stakes (Phase D core).** RPF-01/02/03/04/05/06 — all
   cheap, read-only, high-visibility parity. Lifts the biggest weighted gap fastest.
3. **Reporting + currency (Phases F, B).** OUT-02 HTML, OUT-03 CSV; COMP-04 per-feature
   competitor verification (so marketing claims are defensible).
4. **Repairs framework (Phase E).** REP-00 first (preview/backup/rollback), then
   REP-01/02/03 fixes for the Phase-2 preflight checks — strictly opt-in.
5. **Deeper sim + deep preflight (Phases C, D).** CACHE-04 Alembic, PHYS-02/03
   Dyn-Paint/hair; RPF-07..10 (incl. profiles).
6. **Automation + integration (Phase F).** AUTO-03 render-manager recipes, AUTO-04
   profiles/config.
7. **UI polish + usability (Phase G).** UI-02/03, QA-02.
8. **Cross-platform regression + owner acceptance (Phase H).** QA-03 macOS/Linux CI,
   QA-04 local matrix, COMMERCE-01.
9. **Docs, packaging, pricing, marketing (Phase I).** DOC-02/03/05, DOC-04 pricing.

---

## 11. Open owner decisions (not Claude's to make)

- **Scope confirmation:** is the expanded (category-leading) scope the real target, or
  stay narrow + deep? (This inventory assumes expanded.)
- **Read-only identity vs repairs:** confirm repairs ship as an off-by-default,
  clearly-separated module (REP-00) so the read-only trust story is preserved.
- **Pricing** (DOC-04) — context $9–14 tier; undecided.
- **Which render managers** to support first (AUTO-03).
- **Dynamic Paint / hair / Alembic / USD** priority (P2/P3 as listed; owner may raise).

---

*Companion sources: `strategy/FEATURE_MATRIX.md`, `strategy/COMPETITOR_CENSUS.md`,
`strategy/COMPETITOR_GAP_LIST.md`, `strategy/GAMEPLAN.md`, `README.md`,
`research/FLUID_GN_CACHE_NOTES.md` (R17–R44). No merge, publication, or spending is
authorized by this document.*
