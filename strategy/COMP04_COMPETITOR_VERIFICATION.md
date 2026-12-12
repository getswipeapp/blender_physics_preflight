# COMP-04 — Per-feature, per-competitor verification

> **Internal strategy document. Not public copy.** Nothing here authorizes publication, a
> merge or spending. Competitor names stay out of any store listing.
>
> **Dates:** evidence was collected 2026-12-11/12 from first-party pages only: vendor
> listings and their docs, FAQ, versions and ratings tabs; vendor sites, GitHub and
> manuals; official Blender docs. For user needs, public bug trackers, farm knowledge
> bases and forums were used.
>
> **Re-confirm every price and claim on the live page before any public use.**

## 0. Method, verification levels and limits

- **How the evidence was gathered.**
  - Four research passes ran in parallel:
    - the disk-cache tier;
    - general render-preflight tools;
    - adjacent tools, new entrants, farm-side checkers and Blender built-ins;
    - customer needs.
  - Each pass read first-party pages and recorded the URL for every claim.
  - The builder then re-read the three positioning-critical claims directly on the vendor pages (2026-12-12), and all three were confirmed:
    - Cache Guardian's docs say its disk check samples frames;
    - Cache Commander's docs give its CLI command and exit codes 0/1/2/3;
    - MotionLab is $9 and Windows x64 only.
  - Every other cell is a capture by a research pass. It was not individually re-read by the builder.

- **Cell labels:**

  | Label | Meaning |
  |---|---|
  | **YES** | The vendor's own page claims it. |
  | **NO** | The vendor's own page disclaims it, or limits itself so that it is excluded. |
  | **n/s** | Not stated on any first-party page. |

  n/s never means absent. Competitor capabilities are the vendors' own marketing claims. No product was bought, installed or run.

- **Gaps in the evidence:**
  - **Reviews:** almost none exist. Only FinalCheck (3) and Render Guard (1) show ratings, so user-voice evidence comes mostly from bug trackers and farm documentation.
  - **Reddit and StackExchange:** absent from search results.
  - **Blocked sites:** some Blender sites blocked direct fetches. Bug-report content for those comes from search excerpts, and several reports predate 2022.
  - **Coverage of the stores:**
    - Superhive's on-site search returned nothing, so the sweep relied on web search plus vendor catalogues.
    - Only page 1 of extensions.blender.org results was swept.
    - The sim-cache-on-disk tier is believed complete. The long tail of general checkers is not.

## 1. Headline findings

1. **Only Failsafe claims every-frame, on-disk cache verification.**
   - **Cache Guardian samples frames.** Its own docs say its disk-cache checks sample a handful of frames rather than every frame.
   - **Zap Doctor** flags a simulation whose cache does not cover the frame range (SCN05). Whether it reads cache files on disk is n/s.
   - **Blend Project Packer** and **BoltRenders LaunchControl** report missing or unbaked caches when collecting files. Per-frame checks and coverage of the render range are n/s.
   - **iRender's** published check script reads only flags and paths.
   - No other tool found claims more than a bake-flag check.
2. **The pipeline harness is no longer a Failsafe differentiator.**
   - Skava, the vendor of Cache Commander, Preflight and the "Proof" family, ships a headless pipeline command in several products:
     - exit codes 0 clean, 1 blocking, 2 could not be checked, 3 usage error;
     - each `.blend` in its own background Blender, with a per-file time limit;
     - a self-contained HTML report and a saved baseline that diffs findings;
     - the stated principle that a check which did not run has not passed.
   - It is sold in Cache Commander ($9.99), PathProof, HandoffProof and SampleProof ($9.99 each), and Proof Suite ($12.99, 12 checkers).
   - **Claims that no longer survive:**
     - "headless exit codes";
     - "crash-isolated batch";
     - "honest couldn't-verify";
     - "baseline diff".
   - None of these may be presented as unique.
3. **Failsafe's defensible wedge** is narrower but real. Every item below is n/s or NO for every competitor found:
   - every required frame of every cache verified on disk, including Mantaflow sub-caches and Geometry Nodes disk bakes;
   - 16 physics-setup diagnostics;
   - a strictly read-only scan;
   - per-frame SHA-256 change detection against a baseline;
   - "Couldn't verify" emitted **per check** inside a scan. Skava's equivalent is per file, at harness level.
4. **General render preflight is crowded, and Failsafe has none of it yet.**
   - At least nine checkers ship camera, output, missing-file and visibility-mismatch checks for $1–$20.
   - Parity there is table stakes and does not set Failsafe apart.
   - The openings are farm and headless use, every-frame depth, and trustworthy repairs.
5. **Corrections to earlier documents:**
   - MotionLab is **$9**, not $39. It is an adjacent motion-analysis tool; its "Physics Preflight" is limited to Rigid Body cache-range checks.
   - Render Ready **exists**: $19 / $49 / $99 tiers, sold on Gumroad, with online activation and no refunds.
   - Cache Commander's vendor is Skava, the same as Preflight.
   - Cache Guardian's listing says Blender 3.2–5.2 but its docs say 4.2 LTS–5.x; the listing contradicts itself.

## 2. Verified matrix: disk-cache tier

| Capability | **Failsafe** (own code) | Cache Guardian $14 | Cache Commander $9.99 (v1.2.3, 2026-10-07) | MotionLab $9 |
|---|---|---|---|---|
| Reads cache files on disk | YES | YES | YES (sizes, ownership) | n/s |
| Every required frame verified | **YES** | **NO: samples frames** (docs; builder re-read) | n/s (no coverage or missing-frame check described) | Rigid Body cache range only; method n/s |
| Sim types | RB, cloth, soft body, particles, Mantaflow incl. sub-caches, GN disk bakes | RB, cloth, soft body, particles, Mantaflow incl. sub-caches (by flags), GN sim zones (heuristic) | cloth, soft body, RB, particles, smoke, GN sim bakes (listed, not moved), Alembic (sized) | Rigid Body only |
| Dynamic paint, hair, VDB | NO (PHYS-02/03 planned) | n/s | n/s | NO |
| Physics-setup diagnostics | YES (16) | n/s | n/s | n/s |
| Staleness | Settings/FPS baseline sidecar plus per-frame SHA-256 change detection | Settings fingerprint at bake time (vendor calls it a heuristic) | Settings-based "Stale" state; method n/s | n/s |
| Honest unknown state | YES, per check | n/s | YES, per file (exit 2) | n/s |
| Read-only | YES (writes only on explicit Export / Save Baseline) | Scan yes; Re-bake is an explicit action | **NO:** deletes, moves and repoints caches; writes a sign-off into the `.blend` | Preflight yes |
| Headless CLI and exit codes | YES 0/1/2/3 | "Checks run in background mode"; CLI and exit codes n/s | **YES 0/1/2/3** (builder re-read) | n/s |
| Crash/hang-isolated batch | YES | NO (planned "Pro") | **YES** (one background Blender per file; 30-minute limit per the changelog) | n/s |
| Reports | text, JSON | text | **self-contained HTML** | CSV/JSON (motion data) |
| Baseline diff | cache-hash and settings baselines | first scan is the baseline | **YES:** new and fixed findings, with a "worse" direction per metric | n/s |
| Pre-render hook | opt-in, non-blocking | opt-in popup, never blocks | n/s | n/s |
| Orphan caches, disk usage | YES, YES | n/s, n/s | YES ("Unclaimed"), YES | n/s |
| Path checks: absolute, shared directory, cloud-sync folder | absolute paths only (#22) | **YES (all three)** | refuses paths outside cache folders | n/s |
| Repairs | none | per-item Re-bake | Delete/Move with byte verification, temp-then-rename, confirmation | none |
| OS | all | n/s | Windows, macOS, Linux | **Windows only** |
| Reviews | — | none | none | none |

## 3. Verified matrix: general render preflight

The columns cover the checks most often claimed in this slice.

| Product (price) | Sim cache | Missing files | Camera | Output path/format | Frame range | Viewport vs render | Engine/samples | VRAM | Auto on render | Repairs | Read-only | Headless | Report |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Preflight** (Skava, $9.99) | unbaked flag | YES | YES | YES (incl. alpha, overwrite count) | YES | YES | YES | n/s | n/s | NO (suggests only) | YES, plus a temporary probe with a restore fingerprint | n/s | text block |
| **SceneCheck** ($3) | bake flag, incl. dynamic paint | YES | YES | path | n/s | collections only | n/s | n/s | on save, never blocks | pack, relativise, unhide | Fix only on press | NO (batch on roadmap) | txt, JSON |
| **Triage** ($9.99, 98 checks) | bake flag | YES | YES | path | YES | modifiers | YES | heuristic | NO | NO | YES | n/s | n/s |
| **Render Guard** (Pro $19.99) | n/s | YES, plus relink | n/s | n/s | n/s | n/s | bounces | live usage | YES | **destructive** optimisers (backup, no undo) | NO | "CLI Autopilot" (changelog only) | crash log |
| **RenderForge** ($20) | n/s | n/s | YES | n/s | n/s | n/s | YES, intent-based | n/s | **blocks render** (mechanism n/s) | none per listing; AI tools per docs | conflicting | n/s | n/s |
| **FinalCheck** ($1, MIT) | n/s | YES | n/s | n/s | n/s | **YES, deepest** | samples | n/s | YES | fix-all | Fix only on press | n/s | n/s |
| **RabbidRender Inspector** ($2.99) | "bake/cache risks" | YES | YES | YES | YES | YES | YES | **NO** | YES, never blocks | **NO** | YES | n/s | text, versioned JSON |
| **Zap Doctor** ($9, 30 checks) | **unbaked or range not covered** (SCN05) | YES, zero-byte | YES | YES, plus disk space | YES | YES | YES | n/s | NO | **reversible: Revert / Revert All log** | Fix only on press | n/s | n/s |
| **Render Ready** (Gumroad $19/$49/$99) | in "Render Farm" preset only | YES | YES | YES | YES | n/s | n/s | **estimate (Studio)** | n/s | "38 undo-safe fixes" | n/s | n/s | export (format n/s) |
| **Render Pro** (AS Formworks, $12) | n/s | YES | framing | YES (JPEG alpha) | n/s | YES | n/s | n/s | n/s | fix buttons | Fix only on press | n/s | text block |
| **Failsafe today** | **every frame on disk** | **NO (RPF-01)** | **NO (RPF-02)** | **NO (RPF-03/09)** | partial (cache vs range) | **NO** | NO | NO | opt-in banner | NO | YES | **YES** | text, JSON |

**Adjacent tools** (each first-party listing checked; none claims to read sim caches on disk):
- Scene Doctor: four different listings under this name.
- SceneHelm $24.90; RenderSense $4.99; Render Visibility Check $5.90; K-Tools Visibility Check (free).
- Scene Ready $3.90; Store Ready $9; Blend Inspector $5.
- Skava products: PBR Validator $9.99; SampleProof $9.99 (headless); PathProof $9.99 (headless); HandoffProof $9.99 (headless); Proof Suite $12.99 (headless; bundles Cache Commander).
- Oh My Bake $5.50 (GN bake status and sizes); Geo Bake Batch (free).
- Manage File Paths (free); Blend Project Packer (free; a farm packer with a JSON manifest).
- Texture Audit $9.90; AddonAudit $9; dy Pack Master (free).
- ProjectCheck $15 (stale); RenderIQ $35.

**Farm-side checks:**

| Farm or tool | What it checks | What it does not claim |
|---|---|---|
| GarageFarm plugin "Project Check" | missing assets | sim caches not mentioned |
| BoltRenders LaunchControl | unbaked simulations, broken paths | per-frame caches |
| Fox Renderfarm | blocks submission on analysis errors | no Blender cache check found |
| iRender `check_caches.py` | flags and paths only | per-frame files |
| RenderStreet | collects caches | no validation described |
| SheepIt | — | manual cache zipping only |
| Flamenco, Deadline | — | no preflight found |

**Blender built-ins:**
- File > External Data: Report and Find Missing Files, Pack, Make Relative.
- Geometry Nodes bakes are packed by default from 4.3. Linked libraries can be packed from 5.0.
- **No built-in check for missing cache frames or coverage of the render range.**
- 5.2 adds experimental Geometry Nodes cloth and hair physics. This is a new cache surface Failsafe will need to cover.

## 4. Claim ledger

### Claims that survive (evidence-backed)

| Claim | Status | Basis |
|---|---|---|
| **Every required frame on disk, not sampled** | SURVIVES | Cache Guardian's own docs (re-read). No other tool claims per-frame verification. Allowed wording: "checks every frame" plus "some tools sample frames". **No vendor name in public copy.** |
| **Cache verification plus physics-setup diagnostics in one read-only tool** | SURVIVES | No competitor claims physics-setup diagnostics. The disk-cache rivals either modify files (Cache Commander) or re-bake (Cache Guardian). |
| **Mantaflow sub-caches and GN disk bakes verified per frame** | SURVIVES | Cache Guardian reads sub-cache flags but samples frames. |
| **Per-frame byte-change detection against a baseline** | SURVIVES as "byte-level change detection" | Rivals describe settings-based staleness. Never word it as detecting corruption. |
| **"Couldn't verify" per check, never a false pass** | SURVIVES only as per-check granularity | At file and harness level, Cache Commander and the Proof family match it. |

### Claims that are withdrawn or must never be made

| Claim | Status | Basis |
|---|---|---|
| A unique headless CLI or exit codes | **WITHDRAWN** | Cache Commander and the Proof family document the same codes. |
| Unique crash-isolated batch | **WITHDRAWN** | Already withdrawn previously; reconfirmed. |
| A unique baseline or before/after comparison | **WITHDRAWN** | Cache Commander has one. |
| Cheaper than X, or does more than X for less | **NOT MADE** | Pricing is undecided, and competitor prices move. |
| Any claim about Dynamic Paint, hair, VDB, Alembic, USD or general render preflight | **NOT MADE** | Not built yet. |

## 5. Competing capabilities worth matching or beating

Each row maps to an inventory ID. **New** IDs were created in rev 16.

| Capability (who ships it) | Inventory ID | Note |
|---|---|---|
| Missing textures, camera, output path (nearly everyone) | RPF-01/02/03 | P0 table stakes; unchanged. |
| **Viewport vs render visibility and modifier mismatches** (FinalCheck, Zap Doctor, Preflight, RabbidRender, Triage) | **RPF-19 (new)** | The most repeated pain in the reviews that exist. Promoted to P1. |
| Output safety: alpha in a format that can't hold it, video-container risk, render region, resolution below 100%, Simplify, time limit, Sequencer override (Zap Doctor, Preflight) | RPF-09 (scope expanded) | Promoted P2 → P1. |
| Overwrite count, disk space (Preflight, Zap Doctor) | RPF-15, RPF-14 | Unchanged. |
| Render-black materials, colour-space mismatch (Preflight, Triage, PBR Validator) | RPF-08 | Unchanged. |
| Add-on dependency detection (SceneCheck, AddonAudit) | RPF-07 | Unchanged. |
| Self-contained HTML report (Cache Commander) | OUT-02 | Unchanged, P1. |
| Persistent suppressions (Triage, Zap Doctor) | OUT-05 | Unchanged. |
| Presets and intents (Render Ready, RenderForge) | RPF-10 / AUTO-04 | Unchanged. |
| **Cloud-sync folder, shared cache directory, Replay/viewport cache type, non-ASCII cache path** (Cache Guardian; Blender bug tracker) | **CACHE-08 (new)** | Cheap, read-only portability checks. |
| **Settings-changed-since-bake fingerprint** (Cache Guardian, Cache Commander) | CACHE-03 (note) | Failsafe's baseline already covers settings change after a baseline is saved. Gap: no baseline exists unless the user saves one. |
| **Baseline findings diff: new vs fixed** (Cache Commander) | **OUT-06 (new)** | Extends the existing baselines. |
| Sign-off record (Cache Commander writes it into the `.blend`) | **OUT-07 (new)** | Must be written externally (sidecar or report), never into the `.blend`, to keep read-only. |
| **Reversible repairs with a revert log** (Zap Doctor); safe move/delete with byte verification (Cache Commander) | REP-00 / REP-04 | Zap Doctor and Cache Commander are the bars to beat. |
| Render-time estimate from a real test frame (Preflight) | RPF-17/18 | Keep it in an isolated subprocess (RPF-17) so the scene is never touched. |
| VRAM estimate (Render Ready Studio, Render Guard) | RPF-16/18 | Unchanged; honest uncertainty required. |
| Run on save or on render start (SceneCheck, RabbidRender, FinalCheck) | AUTO-02 (exists, non-blocking) | See AUTO-06. |

## 6. Unmet customer needs (ranked)

Evidence comes from public bug trackers, Flamenco issues, BlenderArtists and farm knowledge bases. Theme 6 is inferred from how vendors position themselves, not from user complaints. Full source links are in the research appendix (§9).

1. **A baked cache isn't present on the farm or in a headless render, and nothing warns you.**
   - Flamenco issues 102699 (2022), 104339, 104310 and 104010 (about 2023–24).
   - Blender issues 120741 and 121140 (about 2024).
   - Farm documentation from SheepIt, Renderjuice and GarageFarm.
   - Nobody checks the job copy on the render node.
2. **Partial, mid-range or stale caches.** The sources are Blender bug reports, several from before 2022, so some may be fixed in 4.x/5.x:
   - Replay caches hold only the frames that were played;
   - the cache isn't invalidated when non-domain objects change;
   - the UI says "baked" but the cache isn't read;
   - VDB and Alembic sequences have gaps;
   - non-ASCII paths make Mantaflow silently write no cache.
3. **Render-setting failures found hours later.**
   - SuperRenders treats missing assets as a warning only and doesn't catch black frames.
   - Timeline and output frame ranges don't match.
   - Viewport, render and F12 output differ.
   - Subdivision levels before a Cloth modifier make the cache misalign.
4. **Farm validation is shallow and there is no identical local-and-farm check.** Warnings don't block, and Flamenco assumes absolute paths are valid on every worker.
5. **Studio pipelines write their own validators.** AYON/Pyblish Blender validators cover output paths and compositing but not caches, and Pyblish has no soft-fail state.
6. **Trust: "fix it for me" versus "never touch my scene".** Every vendor leads with read-only or revert language. Render Guard's own FAQ calls it beta and tells users to keep their own backups.
7. **GPU and VRAM failures across frames.** Persistent Data can run out of memory after a few frames. These are hard to preflight; lower confidence.

## 7. Opportunities to exceed competitors (new roadmap items, rev 16)

**CACHE-09 — Farm and job-copy verification (P1).**
- Run the same check on the render node against the job copy. Report per path "verified here", "missing here" or "couldn't verify".
- Addresses: need 1 (Flamenco and farm issues).
- Status: no competitor or farm offers it.
- Depends on AUTO-01 and AUTO-03.

**CACHE-10 — Dependency and upload manifest (P1).**
- List every cache directory and frame file that the chosen frame range needs, with sizes and SHA-256.
- Optionally verify a packed folder or zip against the manifest.
- Addresses: need 1 (SheepIt manual zipping, Renderjuice zip mistakes, GN bakes Flamenco left out).
- Status: Blend Project Packer writes a manifest of what it collects. A **range-exact, per-frame** manifest is unclaimed.

**PHYS-05 — Physics against render-settings cross-checks (P1).**
- Cache range versus render range for each cache and sub-cache (extends existing checks).
- Replay or viewport cache type.
- Disk Cache off.
- Subdivision or modifier render levels set before a physics modifier.
- Flow sources hidden from render.
- Negative start frames.
- Addresses: needs 2 and 3.
- Status: only Zap Doctor claims range coverage, and at flag level.

**CACHE-08 — Cache portability checks (P1).**
- Cloud-sync folder, cache directory shared between sims, non-ASCII cache path.
- Addresses: need 2; Cache Guardian already ships the first two.
- Status: parity plus one new check (non-ASCII path).

**AUTO-06 — Opt-in "confirm, then continue" render gate (P2).**
- On F12 or animation render: scan, show findings, and the user chooses to continue or stop.
- Off by default. Never blocks headless or farm renders.
- Addresses: FinalCheck reviewer request; RenderForge blocks, RabbidRender never blocks.
- Status: the middle ground is unclaimed. Depends on AUTO-02.

**AUTO-07 — Pyblish/AYON validator adapter (P2).**
- Wrap the CLI's JSON output in a Pyblish/AYON validator. "Couldn't verify" maps to a soft-fail.
- Addresses: need 5.
- Status: not found anywhere.
- Depends on AUTO-01 and AUTO-03.

**OUT-06 — Baseline findings diff, new versus fixed (P2).**
- Addresses: Cache Commander parity.
- Status: parity.

**OUT-07 — External sign-off record (P2).**
- A dated verdict in a sidecar or report, invalidated when the file or caches change. Never written into the `.blend`.
- Addresses: Cache Commander parity, done read-only.
- Status: better than parity.

**QA-07 — Post-render frame audit (P2).**
- After a render: every output frame exists, is non-zero in size, and is not uniformly black. Read-only.
- Addresses: need 3 (black frames not caught by farms).
- Status: no competitor claims it.

**RPF-19 — Viewport versus render visibility and modifier mismatch (P1).**
- Addresses: need 3; recurring pain in the few reviews that exist.
- Status: parity, but covering all scenes and view layers (PHYS-04).

**Not adopted:** destructive optimisers that use backups instead of undo (Render Guard), and AI auto-tuning (RenderIQ, RenderForge AI). Both conflict with the repair rules below.

**Repairs** (owner rule, 2026-12-12) must remain **disabled by default, explicitly authorized, previewable and reliably reversible**. REP-00's acceptance criterion already requires all four. The bars to beat are Zap Doctor's revert log and Cache Commander's byte-verified move.

## 8. Remaining verification gaps (stay `n/s`)

- Cache Commander: frame coverage, Mantaflow liquid, dynamic paint and VDB, and how staleness is detected.
- Cache Guardian: CLI syntax, exit codes and OS support.
- Render Ready: Blender versions, report format and how deep its cache check goes.
- Every general checker's headless support.
- The Proof Suite cache depth beyond weight, staleness and orphans.
- Farm-side checks at RebusFarm, Ranch, Concierge and Deadline. GarageFarm's details came from search excerpts, because the release-notes page returned 404.
- How many reviews really exist: ratings tabs mostly showed none, which is reported as "none visible", not confirmed zero.

## 9. Research appendix (first-party URLs, accessed 2026-12-11/12)

**Disk-cache tier**
- Cache Guardian:
  - https://superhivemarket.com/products/cache-guardian-simulation-cache-checker--pre-render-validator (also `/docs`, `/faq`, `/ratings`)
- Cache Commander:
  - https://superhivemarket.com/products/cache-commander--see-what-your-simulations-weigh-and-move-them (also `/docs`, `/faq`, `/versions`, `/ratings`)
- MotionLab:
  - https://superhivemarket.com/products/motionlab (also `/docs`, `/faq`)

**General render preflight**
- Preflight: https://superhivemarket.com/products/preflight--find-out-what-will-go-wrong-before-the-render-starts
- SceneCheck: https://superhivemarket.com/products/scenecheck-one-click-scene-validator-for-error-free-renders-and-deliveries
- Triage: https://superhivemarket.com/products/triage
- Render Guard: https://superhivemarket.com/products/render-guard
- RenderForge: https://superhivemarket.com/products/renderforge
- FinalCheck: https://superhivemarket.com/products/finalcheck · https://github.com/omine-me/FinalCheck
- RabbidRender Inspector: https://superhivemarket.com/products/rabbidrender-inspector
- Zap Doctor: https://superhivemarket.com/products/zap-doctor · https://farax-creative.github.io/docs/zap-doctor.html
- Render Ready: https://renderready-site.pages.dev/ (also `/pricing.html`, `/features.html`)

**Adjacent tools and new entrants**
- Proof Suite: https://superhivemarket.com/products/proof-suite--twelve-checks-one-verdict-on-the-whole-delivery
- PathProof: https://superhivemarket.com/products/pathproof--fixes-pink-textures-and-proves-there-are-none-left
- HandoffProof: https://superhivemarket.com/products/handoffproof--open-your-file-as-your-client-will
- SampleProof: https://superhivemarket.com/products/sampleproof--how-many-samples-this-shot-actually-needs
- Blend Project Packer: https://extensions.blender.org/add-ons/blend-project-packer/
- Oh My Bake: https://superhivemarket.com/products/oh-my-bake
- Manage File Paths: https://extensions.blender.org/add-ons/manage-file-paths/
- Render Pro: https://superhivemarket.com/products/as-formworks-render-pro
- BoltRenders LaunchControl: https://boltrenders.com/launchcontrol/blender
- Blender manual:
  - https://docs.blender.org/manual/en/latest/physics/baking.html
  - https://docs.blender.org/manual/en/latest/interface/window_system/topbar.html

**Customer-need sources**
- Flamenco: https://projects.blender.org/studio/flamenco/issues/102699 (also 104339, 104310, 104010)
- Blender: https://projects.blender.org/blender/blender/issues/120741 (also 121140, 113812)
- SheepIt: https://www.sheepit-renderfarm.com/faq
- Renderjuice: https://www.renderjuice.com/docs/renderjuice-101/works-locally-not-on-renderjuice.md
- SuperRenders: https://superrendersfarm.com/help/en/article/common-errors-and-how-to-fix-them-467hhu
- AYON: https://docs.ayon.dev/ayon-blender/latest/autoapi/client/ayon_blender/plugins/publish/validate_render_output_paths.html

Per-product claim lists are condensed into §§2–3. The full research-pass reports exist only in the builder's session transcript and are not archived. Re-collect from the URLs above before any public use.
