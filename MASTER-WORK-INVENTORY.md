# Failsafe — Master Work Inventory

> **DRAFT for independent review. Nothing here authorizes a merge, publication, or
> spend.** Planning/reconciliation document, not a release.
>
> **Rev 36 (2026-12-25) · AUDIT-01 OPEN · POSIX functionality still blocked.**
> C03 passed on Windows. After C04 diagnostics, C05 corrects test teardown
> and separates the test project from scratch. Keep the requirements below.
> Results must be checked on this exact source before any decision.
>
> **Rev 35 (2026-12-25) · AUDIT-01 OPEN · Safety hold, not ready for review.**
> B04 is frozen. Its twelve successful jobs predated the final-removal checks.
> The new Linux baseline reproduced loss of unrelated test entries. On the
> separate cleanup branch, Windows checks the volume of the open item as
> well as the path. Linux and macOS refuse named temporary work before setup.
> This blocks protected file and batch scans, off-scene evaluation and test
> renders on those platforms. Normal open-scene checks must remain functional.
> Keep every positive control. Next, establish a workspace that can support
> those operations and prove safe disposal, full functionality, twelve exact
> configuration passes and both independent verdicts. No closure credit.
>
> **Rev 34 (2026-12-24) · AUDIT-01 OPEN · Option B implementation, verification pending.**
> The pre-transition work remains frozen. Rounds 7–12 ended respectively with no eligible clearance, NEEDS CHANGE, split verdicts, a known defect, two NEEDS CHANGE verdicts and two NEEDS CHANGE verdicts. No previous PASS transfers. The first Linux 5.2.3 attempt on aa7f514 timed out at one hour. The separate macOS 4.5.9 interrupt remains unexplained.
> The current builder is Codex (OpenAI). The approved scope includes concurrent interference by processes under the same user. Regression and acceptance fixtures precede implementation. Next the builder must verify all twelve configurations, functional controls and outstanding findings. Two fresh, eligible, isolated Claude Code reviewers must then independently pass the same commit. No closure credit, release or other ticket. The historical percentages below do not establish current status.
>
> Builder evidence through B03 is recorded in `research/AUDIT01_ISOLATION_INVESTIGATION.md`. B04 adds scratch-location, creation and frame-inventory safeguards. Unresolved items include evidence for the exact commit and the last POSIX removal race. No builder or setup result grants clearance.
>
> **Rev 33 (2026-12-17): AUDIT-01 BUILT on `rpf-audit01` (Keith-authorized 2026-12-16), pending independent review. AUDIT-01 stays OUTSTANDING until then.** **Total unchanged: 63.92%** (nothing is counted before review).
> - **Authorization (relayed):** Keith authorized building AUDIT-01 under the reviewer's seven requirements, through implementation, regression tests, cross-platform CI and documentation; free GitHub CI only; no Blender on his Mac, spending, merging or publication.
> - **What changed:** a single file (`--file`) and every `--batch` file are scanned as a contained copy (Linux Landlock + seccomp, macOS sandbox, Windows AppContainer + Job object), after a runtime probe; the original project is compared before/after and never written. Unsupported setups are "not scanned" (exit 2). A file Blender itself opened is refused; `--in-process` was removed. PHYS-04a and the test render run contained, with a before/after cache check around the in-session snapshot. Reads of original files go through the uncontained parent. Design and limits: `research/AUDIT01_ISOLATION_INVESTIGATION.md` (Implementation).
> - **Consolidated:** AUTO-05 `0493082`, SEC-01 `6af944c` and the rev 31 fixes are merged into the build branch; their tests pass unchanged except where AUDIT-01 replaced a path (documented in the commits).
> - **Builder CI (not independent):** 12/12, 1638/1638 tests each; acceptance 147/147 and the real batch proof on Linux, macOS and Windows (5.2.3). Run ids in the handoff.
> - **Known limit for review:** on Windows + Blender 5.0, PHYS-04a couldn't read a linked library from the contained evaluation; those objects are "couldn't verify" with the library named (4.2/4.5 evaluate them).
>
> **Rev 32 (2026-12-16): rev 31 verified on all three platforms; AUDIT-01 investigated (P0, by relayed recommendation); one new P0 in RPF-17 found. Nothing implemented for AUDIT-01: implementation needs Keith's authorization.** **Total unchanged: 63.92%.**
> - **Rev 31 CI:** `48a02ba` passed 12/12 (Linux and macOS `49705408084`, Windows `49705435981`), including macOS 5.0 and 5.2, which had no runner before. `72f9b28` passed Windows 4/4 (`49707880491`) and 7/8 Linux + macOS (`49707873747`); its Linux 5.0.1 job failed in apt before any test ran and was re-run.
> - **Discriminating runs, against the pre-fix product code (`795af05` `failsafe/`, branch `rpf-tmp-discrim`):**
>   - The first attempt failed only by crashing whole groups (`TypeError` / `AttributeError` on names that only the fix defines). Those failures prove nothing about behaviour.
>   - The tests now hold the CI-measured save-copy table themselves (`MEASURED_SAVE_COPY_SAFE`). The F12 rows fall back to the old F12 behaviour, and the SEC-01 helper uses the public call.
>   - On `72f9b28`, these failed on behaviour on all 12 combinations: both F12 rows, the guard-table row, the static `libraries.write` row and the crash-fixture row. The old copy lost the camera on 4.x and crashed on 5.2.3. On 5.2.3 the full test render and the PHYS-04a/CLI mtime rows also failed.
>   - The SEC-01 rows were still failing through the API; fixed in `fbcdbf1`. On the old code they now fail on behaviour: the test render ran the file's text block and Python driver, while the setup and control rows pass (runs `49711235460`, `49711235442`). Temporary branches deleted.
> - **AUDIT-01 investigation** (throwaway branch `rpf-tmp-iso`, 12/12 combinations; full write-up in `research/AUDIT01_ISOLATION_INVESTIGATION.md`):
>   - Opening the original deletes unbaked cache frames, including through a symlinked cache folder.
>   - **Linking a library object deletes the library's unbaked cache frames.**
>   - Opening a `.blend`-only copy, or a copied project folder, changed nothing.
>   - Reading a file with `libraries.load`, without opening it, changed nothing and reveals the cache and library layout. That makes a pre-open gate possible.
> - **New P0 (RPF-17):** the test render **writes into a linked library's cache folder** on 4.2, 4.5 and 5.0 (all OSes): a frame added, a frame rewritten. On 5.2.3 the rev 31 guard already refuses. The proposed fix (fail closed on linked or outside-reaching caches, any version) is held for authorization.
> - **Process:** temporary CI branches now live in separate git worktrees; the main checkout is never reset.
>
> **Rev 31 (2026-12-15): P0 investigation. All four reported P0s were real and are fixed (pending review and macOS CI); RPF-17 and RPF-10 back to PARTIAL; one batch finding open (AUDIT-01).** **Total 64.72% → 63.92%.**
> - **Relayed review (ledger; not an owner decision)** raised four possible P0 regressions. All four were real. Evidence is CI only (Windows + Linux, all four versions), from a new audit that compares every project file's size, SHA-256 and mtime around each operation:
>   1. **The PHYS-04a snapshot wrote to the project on 5.2.3.** Any session save, even in copy mode and without a thumbnail, rewrites the current frame of every unbaked disk cache (identical bytes, new mtime). Every scan with an animated physics object in a non-open scene therefore wrote to the project. 4.2, 4.5 and 5.0 don't do this.
>      - **Fix (fail closed):** on a Blender not measured safe (`scene_eval.SAVE_COPY_SAFE` = 4.2, 4.5, 5.0), when the session has an unbaked disk cache, no snapshot is written. Those objects stay Couldn't verify, with the reason.
>   2. **RPF-17's `bpy.data.libraries.write` crashed Blender 5.2.3** (segfault / access violation) on a scene made with `bpy.data.scenes.new`. That is the crash PHYS-04a had recorded, now reproduced, and it would have taken the user's session down.
>      - **Fix:** the test render uses PHYS-04a's save-copy, which survived every crash variant, under the same 5.2.3 guard.
>      - The Windows 5.2.3 crash of rev 30 is re-tested with its original GPU-compositor fixture: the test render must agree with a plain render.
>   3. **The test render ran the file's own Python** when the user's preferences allowed auto-run (no `-Y`), against the SEC-01 boundary. The rev 30 tests used `--factory-startup`, which ignores preferences and hid this.
>      - **Fix:** `-Y` before the file. The result says when scripts were blocked. Regression with auto-run ON and a `-y`-style positive control.
>   4. **A game or 3D-print profile hid render blockers at F12.** The render-time check marked "no camera" Not applicable, and the rev 30 test asserted that.
>      - **Fix:** at render time only escalations apply. An exhaustive test over every profile × check × status shows nothing is lowered at F12.
> - **Open finding AUDIT-01 (batch):** opening a `.blend` makes Blender itself delete an unbaked disk cache's frames after the current one. That includes a cache filled by playing frames, on every version. A batch scan opens every file, so it deletes those frames in projects the user never opened.
>   - `batch.py` is frozen under the AUTO-05 review, so it is unchanged. A tripwire row records it.
>   - A fix needs an owner decision. Options: refuse files with unbaked disk caches, or document the behaviour.
> - **Not yet verified on macOS:** the macOS jobs of the audit runs got no runner. New groups: `project_write_audit_tests` (16); `test_render_tests` 15 → 21; `profiles_tests` 11 → 12.
> - **Process note:** a `git reset --hard` on a throwaway CI branch discarded two uncommitted fixes; they were re-applied (`d2bfb22`). Commit before switching branches.
>
> **Rev 30 (2026-12-15): RPF-08 DONE (reviewer conditions met); RPF-16, RPF-18, RPF-17 and RPF-10 DONE: the render-preflight roadmap is complete.** **Total 61.52% → 64.72%.**
> - **Reviewer ruling (relayed, in the ledger):** the OCIO view-transform limitation is acceptable if documented without implying complete OCIO verification. Muted outputs saved in 4.x must be tested in 5.x. RPF-08 closes once that is resolved and the remaining macOS CI passes.
>   - macOS 4.2.9 on `7b09460` passed on its third attempt, so `7b09460` is **12/12**.
>   - The OCIO scope is stated explicitly in research § "RPF-08b": #40 detects only images whose colour space the active config lacks. View, look, display, sequencer colour space, redefined spaces and failed configs are listed as not verified.
> - **Muted outputs, 4.x → 5.x.** Files saved by real 4.2.9 and 4.5.9 (CI run `49644782833`, throwaway branch deleted; checksums in `tests/fixtures/rpf08_muted/PROVENANCE.md`) are opened on every CI version in both engines by `rpf08_muted_tests` (12).
>   - 5.x **keeps** the mute flag from a 4.x file.
>   - Cycles picks the muted output and renders black, in 4.x and 5.x.
>   - EEVEE **skips** it in 4.x but **ignores** the flag in 5.x and renders through it. Rev 29's rule would have given a **false FAIL** on 5.x EEVEE. The rule is now version- and engine-specific (`_muted_output_mode`).
> - **RPF-16 memory part: new check #41 "The scene fits in memory".**
>   - It computes a lower bound: image textures at stored size, plus base mesh geometry.
>   - Above this machine's physical RAM → WARNING, never a FAIL. RAM unreadable → Couldn't verify. A GPU render above Blender's 2 GB minimum GPU memory → Couldn't verify, because GPU memory isn't read.
>   - `memory_floor_tests` (16) measures real peak process memory around Cycles renders, and asserts that the floor never exceeds it.
>   - `REGISTERED_CHECKS` 40 → 41, with acceptance literals 41. This is a certification-layer change for the next frozen candidate (CERT07 row).
> - **#41 never loads an image.** The first version read `Image.size`, which loads the image, assigns it a colour space and **changed the render** (0.737 → 0.502). `rpf08_ocio_tests` caught it. Sizes now come from file headers (PNG, JPEG, EXR) or images already in memory; anything else is named as not counted. A guard row pins this.
> - **RPF-18: new check #42 "Render geometry and workload are as expected".**
>   - It counts render-level subdivision faces exactly (n corners → n·4^(L−1)), proved against Blender's evaluated mesh. Objects with other modifiers are named as not counted.
>   - WARNING (advisory) when render geometry is ≥4× the viewport's and ≥1M faces. Otherwise PASS, with the workload summary.
>   - **Render time is not estimated from settings**; RPF-17's test render will time a real frame.
>   - `workload_tests` (9). `REGISTERED_CHECKS` 41 → 42, acceptance literals 42.
> - **RPF-17: opt-in isolated test render** (`failsafe/test_render.py`, the **Test Render One Frame** panel button; modal, Esc cancels).
>   - It renders one frame of a **copy** of the session in a separate Blender, then reports passed / failed / crashed / timed out, plus the frame's real time and an extrapolation labelled a rough guide.
>   - **Isolation was earned, not assumed.** Three designs damaged the test project's unbaked disk cache before the fourth didn't:
>     - switching a cache to memory deletes its files;
>     - opening the `.blend` resets the cache;
>     - any save, even a copy, rewrites the current cache frame.
>   - The final design writes the scenes with `bpy.data.libraries.write` (not a save) into a throwaway folder and copies baked caches next to it.
>   - `test_render_tests` (14), on every CI version:
>     - the project folder byte-identical afterwards (size, SHA-256, mtime), while a plain render is shown to write into it;
>     - the frame identical to a plain render;
>     - a no-camera error, a crash, a timeout, cancel, movie output and an unbaked External cache (refused);
>     - a scan never starts a process.
> - **RPF-10: workflow profiles** (`failsafe/profiles.py`): default, animation, still, archviz, farm, game, print3d. Panel selector, CLI `--profile`, and the render-time check.
>   - A profile escalates WARNING → FAIL where the workflow can't tolerate it. On a farm, this machine's disk space and memory PASS become Couldn't verify. Checks outside the workflow become Not applicable, keeping the old verdict in the message.
>   - **No profile lowers a verdict**: proved exhaustively over every profile × check × status, and the mutation is caught.
>   - `--profile` is refused with `--batch`, because `batch.py` is under the AUTO-05 review and unchanged. The JSON schema is unchanged.
>   - `profiles_tests` (11).
> - Render preflight 80.0 → 100.0%: RPF-08 back to DONE (+0.40), RPF-16 DONE (+0.40), RPF-18 DONE (+0.80), RPF-17 DONE (+0.80), RPF-10 DONE (+0.80).
> - Suite 1469 → 1537. The full run of this last part is CI-only: local Blender runs were stopped at the owner's request, because the crash test's `os.abort()` opened macOS crash dialogs. It now exits with `os._exit`.
>
> **Rev 29 (2026-12-15): RPF-08 back to PARTIAL (reviewer ruling); RPF-08a/b/c built; #39 ambiguity → UNKNOWN.** **Total 61.92% → 61.52%.**
> - **Reviewer ruling (relayed, recorded in the ledger):** RPF-08 is PARTIAL until OCIO compatibility, engine-specific material outputs and the world/light gaps are resolved. Applied: render preflight 82.5 → 80.0%, −0.40.
> - **RPF-08c built.** Which output each engine renders from was measured in Cycles and EEVEE (13 layouts). Blender's rule: an output set to this engine beats an "All" output, even an active one. #40 now uses it (`render_output`). Rev 27's rule had a **false PASS**: an EEVEE-only output in Cycles renders black. Mutation: with the old rule, 8 of 46 cases fail.
> - **RPF-08a built.** A world with nothing connected to its World Output (or no output, or one set to the other engine) renders black → WARNING. A light whose nodes have no connected Light Output is off in Cycles → WARNING; EEVEE ignores light nodes, so it is silent there.
> - **RPF-08b built.** A file made under a custom OCIO config and reopened with the stock one loses the image's colour space, and the render changes (0.502 → 0.737). #40 WARNs and names the image. **Tracked limitation:** a lost *view transform* is replaced while the file loads, with no trace Python can read; the test pins that #40 makes no claim about it.
> - New groups: `rpf08_output_tests` (46: Cycles and EEVEE, every case asserted against the real render) and `rpf08_ocio_tests` (6). `rpf08_material_tests` 21 → 22: the gap tripwires were rewritten as judged rows.
> - **#39 (reviewer direction):** ambiguous ownership or kind → UNKNOWN. Probing found two real misjudgements in rev 28, both fixed:
>   - A plain node plus a material custom property holding a group gave a **false FAIL**.
>   - A group node whose inner group a visible node also uses gave a **false "still renders as made"**; the real render changes.
>   - Every group's users are now accounted for. Anything unexplained gives UNKNOWN. `rpf07_addon_tests` 37 → 45; mutation: 2 cases fail.
> - **Closing RPF-08 is the reviewer's call.** The builder's view is that the three conditions are met, apart from the view-transform limitation. RPF-08 stays PARTIAL here until the reviewer rules.
> - **CI on `d021d3f` caught a false PASS on 4.2 and 4.5.** Those versions keep `mute` on an output node: Cycles still uses the muted output and renders black, while EEVEE skips it. 5.x doesn't keep the flag. Fixed in the follow-up commit, with an engine-specific rule.
> - Suite 1408 → 1469 (local macOS 5.2.3: 1469/1469, gate PASS; CI below).
>
> **Rev 28 (2026-12-14): #39 made per kind of node; #40 gaps tracked by ID; CI executions tracked apart from passes.** No score change.
> - **#39 table checked for overgeneralisation.** The rev 26 table came from one stand-in node per context, so six more node shapes were rendered with and without their add-on. Every add-on **group** shape agrees with the table: shader closure, pass-through, constant compositor, GN set-material and GN move. A **plain Python node** (not a group) does not: Cycles ignores it even with the add-on, so the old table would have given a **false FAIL**. EEVEE 5.2 renders its value, so there it changes. A compositor holding one crashes Blender 5.2 even with the add-on.
> - #39 now tells the kinds apart after reload. The group node's inner group is still held by the tree's owner (`bpy.data.user_map`), and the table is looked up per kind. The plain-node rows were measured on 5.2.3 locally and on 4.2, 4.5 and 5.0 by CI run `49446048829`. They are now asserted on every CI version. A compositor holding a plain node is never judged.
> - `rpf07_addon_tests` 24 → 37. Mutation: with plain detection off, 1 case fails.
> - **#40 gaps, now each with its own ID (§ RPF rows):**
>   - **RPF-08a**, world and light node trees. A real render shows a world with nothing connected renders black; #40 is silent, and tripwires pin that.
>   - **RPF-08b**, OCIO cases. Rev 27's "can't be built in a test" was too strong: a file can be saved under a custom `OCIO` config.
>   - **RPF-08c**, Material Output target per engine.
>   - `rpf08_material_tests` 18 → 21. RPF-08 stays DONE for materials. **Reviewer note:** if OCIO is judged inside RPF-08's "colorspace" scope, RPF-08 is PARTIAL (−0.40, total 61.52%).
> - Suite 1392 → 1408.
>
> **CI executions vs results (rev 28 rule).** A job that never ran is "not executed", never folded into a pass count:
>
> | Commit | Passed | Failed | Not executed (no runner) | Note |
> |---|---|---|---|---|
> | `9140550` (rev 32 HEAD; code = `fbcdbf1`) | **12/12**: Linux + macOS 8/8 (`49711484515`, Linux 4.5.9 on re-run after an apt exit 100), Windows 4/4 on `fbcdbf1` (`49711239346`; `9140550` adds only docs and unexecuted evidence scripts) | 0 | 0 | builder-reported |
> | `72f9b28` (rev 32: tests hold the measured table) | Windows 4/4 (`49707880491`); Linux + macOS 7/8 (`49707873747`) | Linux 5.0.1: apt exit 100 before the suite (infrastructure); passed on re-run | 0 | builder-reported |
> | `48a02ba` (rev 31 fixes + discriminating F12 rows) | **12/12**: Linux + macOS 8/8 (`49705408084`), Windows 4/4 (`49705435981`) | 0 | 0 | builder-reported |
> | `102a576` (rev 31) | Windows 4/4 (`49663476416`); Linux 4/4 and macOS 4.2.9/4.5.9 (`49663466600`) | 0 | macOS 5.0.1 and 5.2.3: cancelled after 30 min without a runner | builder-reported |
> | `64ceee2` (#39 + #40) | 12/12 after re-runs | 0 | 0 left: macOS 5.2.3 got no runner twice; it passed on the third attempt of run `49401723364` | builder-reported |
> | `39b26bf` (RPF-17, RPF-10) | Windows 4.2.9, 4.5.9, 5.0.1; Linux and macOS 4.2.9/4.5.9/5.0.1 suites | **5.2.3 on all three OS.** Windows: the test-render fixture's compositor ran on the GPU, which CI lacks, so the render really crashed (fixture now forces the CPU compositor). Linux/macOS: the manifest `files` permission text was 146 characters; Blender allows 64, so the extension didn't build (shortened, plus a guard row) | macOS 4.2.9 (no runner) | fixed in the next commit; builder-reported |
> | `caa0fe6` (rev 30: #41, #42, muted fixtures) | Windows 4/4 (`49647087149`), Linux 4/4, macOS 5.2.3 (`49647081586`) | 0 | macOS 4.2.9, 4.5.9 and 5.0.1: no runner | builder-reported; local suite 1511/1511 |
> | `7b09460` (rev 29, muted-output fix) | **12/12** after macOS 4.2.9 passed on its third attempt |
> | `d021d3f` (rev 29) | Linux 5.0.1, 5.2.3; Windows 5.0.1, 5.2.3 | **4.2.9 and 4.5.9 on Linux and Windows**, plus macOS 4.5.9: 1468/1469, the one muted-output case (false PASS, fixed next) | macOS 4.2.9, 5.0.1, 5.2.3 cancelled with no runner (run `49556718086`) | Windows `49556739510`; builder-reported |
> | `cb573da` (plain-node rows asserted) | **12/12**: Windows 4/4 (`49448746288`), Linux 4/4 and macOS 4/4 (`49448743166`), all at 1408/1408 | 0 | 0 | first attempt; builder-reported |
| `0d29635` (#39 per kind) | Windows 4/4 (`49446051880`, 1408 each); Linux 4/4; macOS 4.2.9, 5.0.1, 5.2.3 (`49446048829`) | 0 | 0 left: macOS 4.5.9 got no runner, passed on re-run | plain-node rows recorded as observations |
| `37226c2` (docs only) | 7/8 macOS + Linux | 0 | macOS 5.2.3 (run `49407740677`) | Windows not run for a docs-only commit |
>
> **Consolidated candidate carry list.** The eventual consolidated candidate must contain all of these. None is merged; no merge is authorized.
> - **SEC-01**: frozen `6af944c` on `rpf-sec01-fix`, pending independent review.
> - **RPF-12-W**: `8270474` on this branch. It fixes a Windows false PASS in frozen `ebb820a`, which `6af944c` doesn't contain.
> - **AUTO-05**: frozen `0493082`.
> - **Foundations and expanded**: `ddfc1d7` and `ebb820a`.
> - **Development since `ebb820a`**: this branch.
> - **GUARD-01 permanence**: still Keith's decision.
>
> **Rev 27 (2026-12-14): RPF-08 DONE (#40, material health).** Each rule was checked against real Cycles renders, and `rpf08_material_tests` (18) re-proves them on every CI version:
> - A material whose Material Output has nothing connected, or that has no output at all, renders **black**: **FAIL**.
> - An invalid (red) link is ignored by the render: **WARNING**.
> - Faces on an empty slot render the default surface: **WARNING**.
> - A colour image feeding a data input changes value (0.50 vs 0.67): **WARNING**.
> - Volume-only materials, hidden objects and Workbench aren't flagged.
>
> `REGISTERED_CHECKS` 39 → 40, acceptance literals 40: a certification-layer change for the next frozen candidate. Suite 1374 → 1392. Render preflight 77.5 → 82.5% (+0.80). **Total 61.92%.**
>
> **CI on `64ceee2` (#39 + #40):** 11/12 at rev 27; **12/12 at rev 28** (macOS 5.2.3 passed on re-run, see the rev 28 table). Windows 4/4 at 1392 with acceptance 144; Linux 4/4; macOS 4.2.9, 4.5.9 and 5.0.1 (runs `49401728704`, `49401723364`). macOS 5.2.3 got no GitHub runner in two attempts and is re-run again; the builder's local macOS 5.2.3 run passed 1392/1392.
>
> **RPF-07 CI:** the per-version #39 table is confirmed on 4 versions × 3 OS (`c1d0af5` and `201586f`: Windows 4/4 and Linux 4/4 at 1374, macOS confirmed across both runs). The Windows-only test fixes were scenario-side: the Workbench and EEVEE renders crash without a GPU.
>
> **Rev 26 (2026-12-14): RPF-07 DONE (#39, add-on dependencies); SEC-01 fix built on its own frozen candidate.**
> - **RPF-07, check #39.** A node whose add-on isn't installed reloads as `NodeUndefined`. Whether it changes the render **depends on the Blender version and engine**, per real renders on all 4 CI versions (`research/RPF_TABLE_STAKES.md`):
>   - **Cycles material:** changes, except on 5.0, where it renders unchanged.
>   - **EEVEE material:** changes only on 5.2.
>   - **Compositor:** changes, except on 4.2.
>   - **Geometry Nodes group:** the object disappears on 4.2, and renders unchanged elsewhere.
>
>   #39 uses that measured table: a proven change is a **FAIL**, a proven no-change is a **WARNING**, and an unmeasured version is **Couldn't verify**. A node that doesn't feed the render is a WARNING: muted, unconnected, hidden, unused, or an add-on tree type.
>
>   The first push assumed 5.2.3 behaviour everywhere. CI caught that, and it was corrected before any frozen candidate.
>
>   `rpf07_addon_tests` (24) re-proves the running version's row with real renders. `REGISTERED_CHECKS` is 39 and the acceptance literals are 39: **a certification-layer change for the next frozen candidate.** Suite 1350 → 1374 on this branch. Render preflight 72.5 → 77.5% (+0.80). **Total 61.12%.**
> - **SEC-01.** Keith authorized the fix on 2026-12-14. It is built on `rpf-sec01-fix` as candidate **`6af944c`**, on top of `ebb820a`. Builder CI is 12/12 at 1315; that is builder-reported, **not** independent verification. Status: **frozen, pending independent review and later integration.** This branch keeps its audit tripwires until the fix is integrated. Not scored.
>
> **Rev 25 (2026-12-14): RPF-12b DONE, OpenVDB volumes in #28.** Before this, #28 did not check volumes at all: a missing `.vdb` passed. Now every volume file, and every frame of a volume sequence that the render reads, is verified. The frame rule is a port of Blender's `volume_sequence_frame` (the same in 4.2.9 and 5.2.3). It is proven against Blender's own evaluated `grids.frame` and the file it opens: 360 cases, 4 modes, including negative frames.
>
> Real Cycles renders show that a missing needed `.vdb` renders **no smoke, with exit code 0 and no message**, and that motion blur reads no neighbouring frame. Ping-pong over a 1-frame sequence is a **FAIL**: Blender divides by zero there and **crashes on x86-64** (Windows CI: `EXCEPTION_INT_DIVIDE_BY_ZERO`; a ground-truth child process records it per CPU). The upload manifest lists volume frames too. `rpf12b_volume_tests` +17; suite 1333 → 1350. CI on `8270474`: Windows `49315211352` 4/4; macOS/Linux `49315195134`: Linux 4/4, macOS 4.2.9 and 5.2.3 pass; every job that ran passed 1350/1350. **macOS 4.5.9 and 5.0.1 have not run yet:** GitHub could not assign a macOS runner ("not acquired … capacity") on 3 attempts, so 0 steps ran. The 12/12 is pending a re-run.
>
> **Score:** render preflight 67.5 → 72.5% (+0.80). **Total 60.32%.** SEC-01 is still not implemented: ChatGPT's 2026-12-14 message agrees with building the correction on `ebb820a`, but says the authorization is still pending Keith.
>
> **Builder disclosure (rev 25), RPF-12-W, affects frozen `ebb820a`:** #28's `sequence_frame_path` split paths with `os.path.split`. On **Windows** that reads a Blender-relative path one folder deep (`//textures\img_0001.png`) as a UNC drive, with an empty file name. So for an image sequence stored that way, the frame paths were not expanded: only the referenced frame was checked, and **a missing frame passed (false PASS)**.
>
> Found when Windows CI failed on the volume-manifest case. Fixed on the dev branch: paths are now split at the last `/` or `\` on every OS, as Blender does. A regression runs Windows path rules on every OS, and the old code fails it on macOS. The frozen candidate is unchanged; this is recorded in the ledger as a known limitation of `ebb820a`.
>
> **Rev 24 (2026-12-13): SEC-01 launch audit (read-only; no fix, no frozen candidate changed).** Runtime audit of every Blender launch and `.blend` load, with auto-run ON preferences (`research/SEC01_LAUNCH_AUDIT.md`, `sec01_audit_tests` +11, suite 1322 → 1333). **SEC-01 is wider than first reported:** besides the installed batch worker (`batch.py`), the `--in-process` batch (`cli.py` `open_mainfile`) and the documented single-file command (README / `--help`) also run a scanned file's scripts. The GUARD-01 child, the source-tree worker, the snapshot write and the driver-trust parser are safe. Fix mechanisms (`-Y`; `open_mainfile(use_scripts=False)`) proven. ChatGPT recommends a combined AUTO-05 + security candidate and a permanent GUARD-01; both are **reviewer recommendations pending Keith's approval**, not owner decisions. CI on `6898a7c`: `49204516993` (macOS/Linux) + `49204537417` (Windows, temp `r12-win-ci` @ `281d38f`, trigger line only, deleted): 12/12 green, every job 1333/1333, so the audit's results hold on 4.2.9, 4.5.9, 5.0.1 and 5.2.3 × 3 OS.
>
> **Rev 23 (2026-12-13): record correction (GUARD-01 owner approval); `ebb820a` frozen for review; SEC-01 found; GUARD-02R closed.**
> - **Correction.** The rev-20 direction on GUARD-01 ("OWNER DECISION: GUARD-01 is an intentional security restriction …") was a **ChatGPT reviewer recommendation relayed into the builder session, not an explicit decision by Keith**. Revs 20–22 recorded it as an owner decision; that was wrong. GUARD-01 is now **implemented, owner approval pending**. The code is unchanged: Failsafe still never runs a file's embedded Python, and UNKNOWN is never PASS.
> - **Same message, same correction.** Keeping GUARD-02 as a safeguard, splitting off GUARD-02R, and the single scoring rule came from that relayed message too. They stay as the builder's working method, labelled as reviewer recommendations, until Keith confirms or changes them.
> - **Consequence: PHYS-04a DONE → PARTIAL.** Rev 20 marked it DONE only because GUARD-01 was "settled by the owner". Deeper sim 53.3 → 50% (−0.30). **Total 59.52%.**
> - **Freeze.** `ebb820a` is the next independent review candidate, with `8905ff0` as its documentation reference. Branch `rpf-table-stakes` stays at `8905ff0`; development continues on `rpf-guard02r-rpf16`. The candidate's own docs carry the old "owner decision" wording; its handoff flags that wording as superseded.
> - **SEC-01 (new, P0 security, builder-found):** the batch worker in the installed case doesn't pass `-Y`, so a scanned file's scripts run if the user's preferences enable auto-run (runtime-confirmed on 5.2.3). `batch.py` is frozen under AUTO-05, so it is tracked in §3a with a tripwire; timing is the owner's decision. Suite 1301 → 1302.
> - **GUARD-02R closed** (reliability of the isolated evaluation): the finding names the cause, the timeout scales with the snapshot, oversized sessions are refused up front, and a crash or missing result is retried once (never a timeout). `guard02r_tests` (13). Suite 1302 → 1315. Not scored (a guard's reliability, not a feature); remaining effort −0.5–1 day.
> - **RPF-16 device part:** #37 warns when Cycles is set to GPU but this machine's Cycles preferences enable no GPU device. Cycles then renders on the CPU with no message (its own device-selection code, 5.2.3; proved with a real render). The check reads stored preferences only: enumerating devices would rewrite the user's preferences. RPF-16 stays PARTIAL (memory headroom open). `render_device_tests` (7). Suite 1315 → 1322. Remaining effort ~**65–110 ideal days**.
> - **CI (development branch `rpf-guard02r-rpf16`):** `6b86eff` (GUARD-02R, suite 1315) and `32810c4` (RPF-16 device part, suite 1322) each green in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3) with acceptance and the real batch proof on all three OS. Runs `49157795821`/`49157800028` and `49158258992`/`49158260950` (Windows from temp branches `r10-win-ci`/`r11-win-ci`, deleted).
> - **Rule from now on.** A direction pasted into the builder session is recorded as *relayed direction* with its source. It is recorded as an owner decision only when Keith states it as his own.
>
> **Rev 22 (2026-12-13): RPF-19 complete; PHYS-04c and PHYS-04d closed (multi-scene CLI certification, structured scene attribution).**
> - **RPF-19:** particle viewport vs render on real-render ground truth (#33). Flagged: displayed but won't render, hidden but WILL render, fewer render children than shown, emitter shown but not rendered. Viewport level of detail is not flagged.
> - **PHYS-04d:** JSON report **schema 2** adds `scan_scope` and per-finding `scene`/`scenes`; text and HTML group findings by scene. The gate keeps schema 1 and 2 apart with closed key sets, checks every scene field against the scope and the prefix, and certification pins schema 2.
> - **PHYS-04c:** the acceptance recorder is scene-aware (envelope schema 2: per-scene invocations and final results). The gate proves every scene ran every check once, recomputes the engine merge, and binds the report's scenes to the evidence. An honest multi-scene CLI scan is **certified**; 4 tamper classes are rejected; a reverse run shows the old recorder failed closed (`research/PHYS04CD_SCENE_CERTIFICATION.md`).
> - **Certification-layer change:** `tests/gate_check.py` and `certification/ci/win_acceptance.py` (acceptance 138 → 144). Independent review required on the next frozen candidate.
> - **PHYS-04 stays PARTIAL:** only PHYS-04b remains, blocked on the AUTO-05 review.
> - **Render preflight** 65 → 67.5% (+0.40); **deeper sim** 40 → 53.3% (+1.20). **Total 59.82%.** Suite 1276 → 1301.
> - **CI on `ebb820a`:** 1301/1301 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance **144/144**, with the multi-scene certification, on all three OS; real batch proof PASS on all three. Runs `49142181140` (macOS/Linux) and `49142183192` (Windows, temp branch `r9-win-ci`, deleted). The interim commit `49fdd9d` (RPF-19 and PHYS-04d) was also green on all 12 (runs `49141520136` / `49141522504`).
>
> **Rev 21 (2026-12-13): CACHE-08/09/10 done: range-exact upload manifest, farm job-copy verification, non-ASCII ground truth.**
> - **CACHE-10.** `--manifest`: every file a render of the range reads (the .blend, libraries, external files including every UDIM tile and sequence frame read, and exactly the cache frames the range reads), each with size and SHA-256. Missing and unresolvable paths are listed, never dropped (`research/CACHE_PORTABILITY_MANIFEST.md`).
> - **CACHE-09.** Verify a farm job copy or a .zip upload against the manifest, with one verdict per path (verified / missing / changed / couldn't verify). It runs on the render node through the CLI or with plain Python (no Blender needed).
> - **CACHE-08.** Cloud-sync (#24) and shared cache folders (#21) were already covered. **Non-ASCII cache paths were probed on Windows × 4 versions and macOS: cloth and Mantaflow smoke bake and reload identically to an ASCII control, so they are deliberately not flagged.** The suite re-proves it on all 12 jobs.
> - **Deeper sim** 20% → 40% (+1.80). **Total 58.22%.** Suite 1249 → 1276.
> - **CI on `f9df55d`:** 1276/1276 in all 12 jobs (Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3); acceptance 138/138 and real batch proof PASS on all three. Runs `49139364395` (macOS/Linux; the Linux 4.5.9 job was re-run once after `apt-get update` hit a 403 from the Microsoft package mirror, before any Failsafe step) and `49139366295` (Windows, temp branch `r7-win-ci`, deleted).
>
> **Rev 20 (2026-12-13): GUARD-01 direction (recorded here as an owner decision in error; corrected in rev 23); INV-01/INV-02 resolved; one scoring rule for every workstream.**
> - **GUARD-01 is a permanent security restriction** (*rev 23 correction: a relayed reviewer recommendation, not an owner decision; owner approval pending*): Failsafe never runs a file's embedded scripts. Investigated as asked: a Python-driver result **the user's own session already computed** can be reused **without running anything**, but only when it provably applies: the object is evaluated in the open scene, the other scene is at the same time, the expression is provably a pure function of its inputs (parsed, never evaluated; names checked by identity in the driver namespace), and the isolated Blender re-reads every input with the session's own value. Every other case stays "Couldn't verify" with the specific reason; UNKNOWN is never PASS (`guard01_trusted_tests`, 21).
> - **Security finding fixed:** with auto-run off, *opening* a .blend still runs Python driver expressions that Blender's own "secure" evaluator whitelists. The isolated Blender opened the snapshot, so it ran such expressions. It now **appends** the snapshot into an empty session (nothing is evaluated) and switches every Python driver off before evaluation; a policy regression enforces this.
> - **INV-01 resolved: a TRUE FAIL, not a false one.** Real bake: a cache starting on a negative frame has no file for the start frame or frame 0, and a fresh Blender reopening the file ignores the **whole** bake ("0 frames on disk"; at rest on every frame). #18 now says so; the ground truth is re-checked on every CI version. PHYS-05 → DONE.
> - **INV-02 resolved as a check:** #37 warns when the compositor runs on the GPU (it crashed Blender 5.2.3 on a GPU-less machine). RPF-16 → PARTIAL.
> - **PHYS-04a → DONE** (*reverted to PARTIAL in rev 23*). With GUARD-01 settled as policy, the remaining "Couldn't verify" is the intended outcome, not a gap. GUARD-02 stays as a fail-closed safeguard; its reliability work is tracked separately as GUARD-02R.
> - **Scoring:** the uniform rule (DONE = 100, PARTIAL = 50, OUT = 0) now applies to **every** workstream. Under it rev 19 re-scores 52.47% → 55.42%; this round adds +1.00. **Total 56.42%.**
> - **Suite:** 1220 → 1249. **CI on `5c6c43a`:** 1249/1249 on Windows, macOS and Linux × 4.2.9/4.5.9/5.0.1/5.2.3; acceptance 138/138 and real batch proof on all three (runs `49137845239` and `49137857934` from temp branch `r6-win-ci`, deleted; 18 gate PASS, 0 FAIL). The INV-01 ground truth (the whole bake ignored after a reopen) held on all four versions.
>
> **Rev 19 (2026-12-13): PHYS-04a implemented exactly; RPF basics and the COMP-04 render items landed.**
> - **PHYS-04a.** Transforms in non-open scenes are now **evaluated exactly and read-only**: the session is snapshotted to an OS temp folder and evaluated in an isolated `--factory-startup` Blender. I investigated temporary scene copies, in-session frame changes, `libraries.write` (crashes Blender) and the dirty flag (unreliable), and rejected each with evidence (`research/PHYS04A_EXACT_TRANSFORMS.md`).
> - **Guards.** What remains is tracked as **temporary UNKNOWN guards, separately from features** (§3a). GUARD-01: Python-expression drivers are never run; proposed as a permanent policy limitation, which is the owner's decision. GUARD-02: fallback when the isolated run fails. PHYS-04a is therefore counted PARTIAL, not DONE.
> - **New checks.** **#33–#38** cover RPF-04/05/06/09/12/13/14, RPF-19 (part) and PHYS-05 (part). Every Blender-behaviour rule is proven by a real render on all 12 CI jobs. The ground-truth tests corrected one of my own rules: #38 at first flagged deform-only modifiers, which a real render shows are harmless.
> - **Findings.** A possible false FAIL (INV-01, negative cache start frames) and a farm crash risk (INV-02: the GPU compositor default crashes GPU-less nodes) are recorded in §3a.
> - **CI.** The macOS/Linux CI downloads are now cached, mirror-backed and pinned to Blender's published SHA-256s (download.blender.org returned 403 to runners).
> - **Gate.** `REGISTERED_CHECKS` 32 → 38.
> - **Suite:** 1164 → 1220. **CI on `2528e17`:** 1220/1220 on Windows, macOS and Linux × 4 builds; acceptance 138/138 and real batch proof on all three (runs `49081124015` and `49081128225`, 18 gate PASS, 0 FAIL). The earlier rounds of this work surfaced, and fixed, three CI-only problems, all recorded in the notes: a Windows GPU-compositor crash (INV-02), a Blender 4.x API difference, and C-buffered output interleaving the summary.
> - **Total:** **52.47%** (rev 18: 47.36%).
>
> **Rev 18 (2026-12-13): render-preflight table stakes started; PHYS-04 reopened.**
> - **Freeze.** The foundations candidate `ddfc1d7` is frozen for independent review (`handoffs/FOUNDATIONS_REVIEW_HANDOFF_ddfc1d7.md`). Development continues on `rpf-table-stakes`.
> - **Owner ruling.** PHYS-04 is **not complete** while its limits remain, so it is now **PARTIAL**, with tracked follow-ups **PHYS-04a–d** (rows below, each with priority, acceptance criteria and required regressions). Tripwire tests (`followup_tripwire_tests`) keep each one open and visible until it is really fixed.
> - **PHYS-04a.** It turned out to be a real **false PASS** on `ddfc1d7`: a keyframed negative scale in a non-open scene. It is now **P0** with an interim guard landed ("Couldn't verify" instead of the false PASS).
> - **New checks.** Render Readiness checks **#28–#32** are DONE: RPF-01, -02, -03, -11 and -15, with RPF-12 PARTIAL. Every rule was confirmed against a real render first, and the suite re-proves the camera and output rules with a real one-frame render on every CI platform.
> - **Certification scope.** This reopens the gate's declared check count (27 → 32) and the acceptance and real-proof fixtures for independent review.
> - **Suite:** 1122 → 1164. **CI on `c69cce3`:** 1164/1164 on Windows, macOS and Linux × 4 builds, acceptance 138/138 on all three, real batch proof on all three (runs `49076767265` and `49076769931`).
> - **Total:** **47.36%** (rev 17: 43.36%). Details: `research/RPF_TABLE_STAKES.md`.
>
> **Rev 17 (2026-12-13): foundations built — PHYS-04 and QA-03 DONE** (branch `foundations-qa03-phys04`, cut from `dd79be8`; AUTO-05 `0493082` stays frozen for its review and `failsafe/batch.py` is not touched). **PHYS-04:** every check now runs on every scene of the file and reads each object from a render view layer it is evaluated in; the render-time check covers background sets and compositor source scenes; findings name their scene; the JSON schema is unchanged. Reverse-run: the old engine missed a broken sim in a non-open scene (CLI exit 2 instead of 1; render check 0 fails instead of 2). **QA-03:** `crossplatform-ci.yml` runs the suite on macOS arm64 and Linux x64 for all four Blender builds, plus acceptance and the real batch proof on 5.2.3. Suite 1097 → 1122. Under §2.2.6 this reopens the scan/report path (not the gate, capture, Windows workflow or acceptance). Details and known limits: `research/FOUNDATIONS_PHYS04_QA03.md`. Total **43.36%** (rev 16: 42.64%).
>
> **Rev 16 (2026-12-12): AUTO-05 implemented; product phase started.** The owner approved
> AUTO-05, then COMP-04. AUTO-05 changes `failsafe/batch.py` and adds batch regressions plus a
> third part to the real multi-process proof. Under §2.2.6 this reopens certification **for the
> batch area only**; every other area keeps its `d232345` evidence. The AUTO-05 candidate goes to
> a scoped independent review. **COMP-04 DONE** (`strategy/COMP04_COMPETITOR_VERIFICATION.md`): the every-frame wedge is
> evidenced; headless exit codes, isolated batch and baseline diff are **withdrawn as unique** (Skava ships them);
> 10 new roadmap items were added (§3).
>
> **Certification status (rev 15, 2026-12-11): CERTIFICATION HARDENING CLOSED.** The
> owner approved the §2.2 criterion and recorded closure. The **certified code SHA is
> `d23234548e336ddc06bbaaab7f4ab4bf2caeb44a`** (`d232345`, R54).
> - **Two independent PASS on that same SHA**, zero blockers carried:
>   - **Review #1:** a source review, PASS.
>   - **Review #2:** a separate chat given a non-anchoring handoff, PASS. It verified by execution the CI-to-candidate tree equivalence, the four artifact digests, gate re-runs of the CI logs, the declaration audit, and 984 single-field mutation probes.
>   - **Independence limits, recorded:** both reviews came from the same reviewing system. No reviewer started a Blender run themselves.
> - **CERT-07:** the bounded matrix is published as `certification/CERT07_THREAT_MODEL_MATRIX.md`. It states per class which discrimination evidence is a recorded reverse-run and which is only a builder-recorded pre-fix reproduction.
> - **What this revision changed:** it is a documentation-only commit on top of `d232345` and changes no executable code.
> - **Reopen rule (§2.2.6):** any later certification-relevant code change reopens certification.
> - **Outstanding product follow-up:** AUTO-05 (implemented in rev 16; scoped review pending).
>
> *(rev 14, 2026-12-11):* independent review of the R53
> candidate `0ed6521` returned **FAIL** (R53-1 judged sound): the CI workflow captured
> producer output through PowerShell, whose UTF-8 decoder REPLACES invalid bytes, so the
> strict gate validated a re-encoding, not the producer's bytes. Fixed in round **R54**:
> every certification log is captured as RAW BYTES by `tests/capture_raw.py`; end-to-end
> discriminating regressions in both layers plus a Windows CI step through the actual
> PowerShell pipeline. The frozen candidate is the single R54 commit on this branch (exact
> SHA in the review handoff). Suite 1087/0, acceptance 138/138 (local 5.2.3 AND four-version
> Windows CI run `48808318737`, log content verified; the CI capture regression
> confirmed the old pipeline laundered an invalid byte and the raw capture rejects it). **Certification closure RESET to 0/2 on the R54
> candidate** — "hardened, not yet closed."
>
> *(rev 13, 2026-12-11):* the R52 candidate `faa49cc`
> received one independent source-review PASS; before review #2 the builder reproduced a
> pre-existing locale defect there (the gate CLI read logs in the machine's locale
> encoding, so under cp1252/ISO-8859-1 a U+2028/NBSP/ZWSP-hidden contradictory sentinel
> certified). Fixed in round **R53**: logs are read as STRICT UTF-8 independent of
> locale (invalid UTF-8 rejected), producers and the CI pipeline emit explicit UTF-8,
> other certification read boundaries audited. CLI-level discriminating regressions
> under a non-UTF-8 locale in both layers. `faa49cc` is SUPERSEDED. The frozen candidate
> is the single R53 commit on this branch (exact SHA in the review handoff). Suite
> 1082/0, acceptance 136/136 (local 5.2.3 AND four-version Windows CI run `48801156233`,
> log content verified, regressions ran under cp1252; tree byte-identical to the tree
> CI ran except the temporary trigger).
> **Certification closure RESET to 0/2 on the R53 candidate** — "hardened, not yet
> closed."
>
> *(rev 12, 2026-12-09):* independent review of the R51
> candidate `dd707e5` returned **FAIL** with one correction (its R51 fixes were judged
> implemented as claimed): a supplied evidence envelope was checked for extra keys only.
> Fixed in round **R52**: the envelope must be COMPLETE and CONSISTENT with every
> evidence argument (type-exact), and the certification path takes all evidence from
> that ONE envelope (`valid_cli_scan_envelope`). Controlled, discriminating regressions
> in both layers. The frozen candidate is the single R52 commit on this branch (exact
> SHA in the review handoff). Suite 1073/0, acceptance 133/133 (local 5.2.3 AND four-version
> Windows CI run `48352347587`, log content verified; code tree byte-identical to the
> tree CI ran). **Certification closure RESET to 0/2 on the R52
> candidate** — "hardened, not yet closed."
>
> *(rev 11, 2026-12-09):* review #2 of the R50 follow-up
> candidate `f68387b` returned **FAIL** with two blockers, both fixed in round **R51**
> inside the consolidated architecture: (R51-1) every report and evidence container now
> has a CLOSED key set — a single schema-foreign key no longer certifies; (R51-2) the
> record openers skip any Unicode whitespace / invisible format character, so an
> NBSP/ZWSP-indented contradictory or duplicate sentinel is fatal. Each has controlled,
> discriminating regressions in both layers. The frozen candidate is the single R51
> commit on this branch (exact SHA in the review handoff). Suite 1064/0, acceptance
> 130/130 (local 5.2.3 AND four-version Windows CI run `48349817747`, log content
> verified); its code tree is byte-identical to the tree CI ran.
> **Certification closure RESET to 0/2 on the R51 candidate** — "hardened, not yet closed."
>
> *(rev 10, 2026-12-08):* the R50 candidate `b717dba` received
> a PARTIAL PASS (R50-1 PASS by source inspection; inventory/threat-model verified). The
> one remaining R50-2 encapsulation defect — `verify` diagnostics exposing the
> declaration snapshot by reference — is closed in the R50 follow-up (diagnostics carry
> deep copies; +2 regressions); the AST call-site audit's limitation is stated (syntactic
> coverage only; runtime `verify` is the stronger guarantee). No redesign, no scope or
> threat-model expansion. The frozen candidate is the single follow-up commit on this
> branch (exact SHA in the review handoff); its code tree is byte-identical to the tree
> four-version Windows CI ran. Suite 1047/0, acceptance 124/124 (CERT-05).
> **Certification closure remains 0/2** — "hardened, not yet closed."
>
> *(rev 9, 2026-12-07: the R49 candidate `e2d0ec2` was
> FAILED by independent review (closure 0/2); R49's three fixes were judged sound, two
> remaining defects are fixed in round **R50** inside the consolidated architecture:
> `require_marker` now goes through the same record classifier as the sentinel and
> summary (a contradictory marker record beside a genuine one is fatal; the marker must
> be unique), and a `Mutation` declaration is an immutable deep-copied SNAPSHOT (a later
> edit to the declared object can no longer rewrite the expected value). A static
> call-site audit (`tests/audit_declarations.py`, also an in-suite check) shows every
> controlled-helper call in both layers passes a structured declaration (syntactic
> coverage only — see rev 10). The frozen
> candidate is the single R50 commit on this branch (exact SHA in the review handoff);
> its code tree is byte-identical to the tree four-version Windows CI ran. Suite 1045/0,
> acceptance 124/124 (CERT-05). **Certification closure RESET to 0/2 on the R50
> candidate** — "hardened, not yet closed.")*
>
> *(rev 8, 2026-12-07: R48 candidate `42e46ba` FAILED (3 fixes), fixed in R49
> (`e2d0ec2`): one record classifier incl. summaries, structured value-carrying
> declarations from one shared module, absent-vs-malformed optional declarations.)*
>
> *(rev 7, 2026-12-07: R47 candidate `b3f2d54` FAILED (5 blockers), fixed in R48
> (`42e46ba`): summary↔sentinel record type, malformed sentinel records fatal,
> structured typed path-tuple diff, exact declared exit code, self-describing
> candidate commit.)*
>
> *(rev 6, 2026-12-06: R46 candidate `020793d` FAILED (6 blockers), fixed in R47
> (`b3f2d54`): complete end-anchored sentinel, summary↔sentinel version agreement,
> numeric-overflow finiteness, independent declared cache paths, type-aware key diff,
> evidence-envelope schema.)*
>
> *(rev 5, 2026-12-06: R45 candidate `3c36a13` FAILED (6 blockers), fixed in R46
> (`020793d`): exact marker record, anchored unique sentinel/summary, non-finite
> JSON, exact-restoration reversion, raw invocation-container validation,
> minimal-merge cache tampers. rev 4, 2026-12-05: R44 `98fb2e1` FAILED (5
> blockers), fixed in R45 (`3c36a13`).)*
>
> **Created:** 2026-12-05, after certification round R44 (`98fb2e1`). **Revised:**
> 2026-12-05 (rev 3) incorporating the second independent inventory review
> ("PASS WITH REQUIRED CORRECTIONS"): restored stable RPF IDs (new work appended,
> not renumbered), bounded the certification threat model to **invalid** mutations,
> removed unverified superiority claims, strengthened the repair framework, moved
> multi-scene + cross-platform CI ahead of expanded checks, restored render-time/
> scene-bloat scope, scheduled every remaining P0–P2 task, and added per-workstream
> progress roll-up and explicit acceptance milestones. **rev 4** (R45, `3c36a13`)
> **rev 5** (2026-12-06, R46, `020793d`), **rev 6** (2026-12-06, R47, `b3f2d54`) and
> **rev 7** (R48), **rev 8** (R49), **rev 9** (R50, 2026-12-07) and **rev 10** (R50
> follow-up, 2026-12-08) record the subsequent certification rounds; the bounded threat
> model (§2.3) carries R45..R50 regression tags.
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
- **Task IDs are stable** (`AREA-nn`); **never renumber**. New work gets the next free
  number; existing IDs keep their meaning. *(Rev 3 note: rev 2 wrongly shifted the
  render-preflight IDs; rev 3 restored RPF-07..10 to their rev-1 meanings — add-on
  dependency, material health, output/format, workflow profiles — and re-appended the
  rev-2 additions as RPF-11..18.)*
- **Priority:** `P0` leadership-blocking · `P1` strong value · `P2` nice-to-have · `P3`
  speculative.
- **Effort** = rough **ideal engineering-days** (planning figure, not a quote); ranges
  show uncertainty.
- **Completion %** is computed from the **weighted inventory (§8)**, NOT the test count,
  and each workstream's % is rolled up from its own tasks (§8.1). The 1087-test suite
  proves the *implemented* core is sound; it says nothing about *unbuilt* scope.

**Verification discipline (do not weaken):** competitor **prices** were confirmed on
first-party Superhive listings (2026-11-13/14; competitor *set* re-confirmed current
2026-12-05). Per-competitor **feature** cells are **not** all individually verified —
a listing establishes a price, not every capability. "Unknown ≠ absent": unestablished
capabilities are `? n/v`, never "no." **A definite-negative (✖) is used only where
first-party evidence supports it.** No feature-count padding; no double completion
credit. **No superiority claim ("we beat X", "rivals don't do Y") survives unless
first-party evidence supports it** — pending ones are marked so.

**Review status note (rev 3):** the inventory reviewer verified the repository
documents and independently recomputed the weighted total (**42.46%**) and the P0–P2
effort sum (**78.5–127.5 ideal days**). The reviewer did **not** verify current
competitor listings or CI-artifact contents — those remain unverified by the reviewer
(the CI artifacts were verified by the build process that produced the R44 numbers, but
not re-checked by the reviewer).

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
**category-leading** product it is **~42–43%** done (§8; reviewer-verified 42.46%). The
gap is the expanded scope. (The earlier ~50% self-estimate over-credited the done core
and under-weighted the expanded scope; this revision corrects both — see §8.)

---

## 2. Area A — Certification hardening

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| CERT-01 | Fail-closed gate verdict (never trusts exit code; rejects crashed/short/inconsistent runs) | DONE | P0 | — | Gate rejects every crafted bad log, 4 versions | `gate_check.py`, `gate_selfcheck_tests` n=342 | — |
| CERT-02 | CLI-child certification (report + same-child invocation/findings/provenance/cache evidence) | DONE | P0 | CERT-01 | Honest scan certifies; every tamper rejected for its rule | `win_acceptance.py` 138/138 | — |
| CERT-03 | Type/coercion, evidence-impersonation, cache-honesty, finding-schema, container-type, log-record (sentinel/summary/marker/version + record-type + malformed sentinel AND summary records, one classifier), duplicate-key, non-finite + overflow, structured path-diff, absent-vs-malformed optional declarations, marker records in the same classifier (R39–R50) | DONE | P0 | CERT-02 | Each closed + discriminating regression on real Blender | `FLUID_GN_CACHE_NOTES.md` R39–R50 | — |
| CERT-04 | Controlled negative-test methodology (NONEMPTY EXACT-path single-cause, INDEPENDENTLY declared; genuine exact-restoration reversion; STRUCTURED, VALUE-CARRYING declarations end-to-end from ONE shared module) across BOTH test layers | DONE | P0 | CERT-02 | every report/evidence/cache TAMPER negative in both layers is controlled (`_ctl`/`_ctl_cache` in-suite, `_ctl_report`/`_ctl_diff_outcome`/cache helpers in win_acceptance); direct `_rej` remains only for validator unit tests (e.g. text-level duplicate keys, optional-declaration forms) and methodology self-tests; declared leaves stated independently of the override (R47-4); typed path tuples (R48-3), type-aware keys (R47-5); since R49-2 every declaration is a structured `Mutation` {path-tuple: independently stated value} from `tests/mutation_decl.py` (shared by both layers), string declarations refused, rendering diagnostics-only, and the value at every declared path — incl. the full content of an added/replaced container — is compared type-exactly; declarations are immutable deep-copied snapshots, never exposed by reference — not even through `verify` diagnostics (R50-2 + follow-up); a syntactic AST audit shows every helper call site in both layers was migrated (coverage only — runtime `verify` is the stronger guarantee); only genuine validator unit-tests + methodology self-tests remain `_rej` | R45–R54 notes; suite 1087/0 | — |
| CERT-05 | Four-version Windows CI, log-content verified | DONE | P0 | CERT-01 | 4× SUITE_DONE ok=yes + ACCEPT_DONE verified in artifacts | CI run `48808318737` (R54; headSha `75a0ef7` on temp branch `r54-ci`, tree identical to the candidate except the temp trigger: 4× 1087/1087, acceptance 138/138, raw-captured logs strict UTF-8, PowerShell capture regression asserted; prior 48801156233 R53) | — |
| CERT-06 | **Finite cert-hardening completion criterion** (§2.2) | DONE (2026-12-11) | P0 | CERT-04 | Criterion written, agreed, met on a **frozen candidate** | The owner approved the criterion and the closure. 2/2 independent PASS on `d232345` (R54); see §2.2 status and CERT-07 matrix §5–§6. The review ledger is kept outside the repo. | — |
| CERT-07 | **Bounded** threat-model matrix: each enumerated false-verdict class → a controlled **INVALID**-mutation regression; out-of-scope classes stated | DONE (2026-12-11) | P1 | CERT-03 | A bounded matrix (enumerated in-scope classes + explicit out-of-scope) proving no single-field **invalid** mutation of an honest report certifies | `certification/CERT07_THREAT_MODEL_MATRIX.md`: 16 classes, named regressions taken from the CI `48808318737` logs, the evidence level per class, the out-of-scope list and the known limits. **Limit:** for most classes, "fails on unfixed code" is a builder-recorded pre-fix reproduction (D2), not a recorded reverse-run (D1); the matrix marks which. | — |

### 2.2 Finite certification-hardening completion criterion (revised, rev 3)

Certification hardening is **DONE** when ALL hold against a **single frozen candidate
commit** (a specific SHA, not a moving branch):

1. **Two independent adversarial reviews return PASS on that SAME frozen candidate**,
   with **zero unresolved blockers or regressions** carried between them. A new review
   after any functionality change starts over on the new candidate.
2. **Controlled-negative migration 100% complete across both test layers** (CERT-04),
   and the negatives exercise **controlled INVALID mutations** (not only honest
   reports) — each rejected for its single declared cause.
3. **Bounded threat-model coverage matrix** (CERT-07): a finite, enumerated set of
   false-PASS/false-NEGATIVE classes, each with a named discriminating regression that
   fails on the unfixed code and passes on the fixed code on real Blender, **plus an
   explicit list of what the matrix does NOT cover** (so "bounded" is honest, not a
   claim of exhaustiveness).
4. **Invalid-mutation guarantee:** no single-field, type-sensitive **invalid** mutation
   of a genuinely certifying report/evidence pair certifies. (The gate rejects
   *dishonesty/inconsistency*, not mere difference — a legitimately different but
   internally consistent value still certifies; the guarantee is about rejecting
   invalid states, not freezing valid ones.)
5. **Four-version Windows CI + local installed acceptance green, log-content
   verified**, documented coverage limits included.
6. **Reopen rule:** any change to certification-relevant functionality **reopens**
   the affected certification; the frozen-candidate clock resets for the touched area.

Until §2.2 is agreed and met, certification is "hardened, not yet closed."

**Status (2026-12-11): AGREED and MET on `d232345`. Certification hardening is CLOSED.** The evidence for each condition is in `certification/CERT07_THREAT_MODEL_MATRIX.md` §5. The reopen rule (6) stays in force.

### 2.3 Bounded threat model (enumerated in-scope classes)

Each class below has at least one controlled discriminating regression that fails on
the unfixed code and passes on the fixed code, on real Blender. This list is the
**bound** — classes outside it are explicitly out of scope (below). The standalone
coverage matrix, with mechanisms, named regressions, the evidence level per class and
known limits, is `certification/CERT07_THREAT_MODEL_MATRIX.md` (CERT-07).

**In scope (closed, with regressions):**
1. Exit-code trust (a child/suite that exits 0 after a crash) — R17/R20/R21;
   **the child-written declared exit code must be an EXACT integer equal to the real
   exit — no `int()` coercion of `2.9`/bool/numeric-string — R48-4.** **An optional
   exit-code declaration is either ABSENT (omitted) or SUPPLIED; an explicitly supplied
   null — or a garbled sidecar the parent used to turn into null — is MALFORMED and
   rejected, never read as absent; the real return code is never `int()`-coerced
   either — R49-3.**
2. Completion-sentinel absence / inconsistency / self-reported not-ok — R17–R19;
   the sentinel is a COMPLETE end-anchored line, so trailing junk after `ok=yes`
   ("… ok=yes BUT INVALID") is rejected — R47-1; **a line that OPENS with the sentinel
   keyword but is not a complete, well-formed record is a malformed/contradictory
   completion record and is FATAL — a tampered second record can no longer ride
   invisibly next to a genuine one — R48-2.** **"Opens with" skips ANY Unicode
   whitespace or invisible format character (NBSP, zero-width space, BOM, U+3000, word
   joiner …), one prefix class shared by the sentinel and summary openers, so such an
   indented contradictory or duplicate sentinel is malformed and fatal, never ignored —
   R51-2.** **The log itself is read as STRICT UTF-8 independent of the machine locale
   (a non-UTF-8 locale used to turn U+2028/NBSP/ZWSP into mojibake the classifier never
   saw); invalid UTF-8 is rejected, never replaced; every certification-log producer and
   the CI pipeline emit explicit UTF-8 — R53-1/R53-2.** **The log is captured as RAW
   BYTES at the first boundary (`tests/capture_raw.py`): no shell pipeline decodes or
   re-encodes it, so an invalid byte the producer wrote reaches the strict gate instead of
   being laundered into U+FFFD — R54-1.**
3. Summary-line vs sentinel disagreement, or a recorded failure in the summary — R45-1;
   both must be UNIQUELY-IDENTIFIED, line-anchored records (a narrated prefix such as
   "Expected result:" or an "INVALID_"-prefixed sentinel no longer matches) — R46-2;
   the summary's Blender version must AGREE with the sentinel version — R47-2;
   **each sentinel requires its OWN summary record TYPE, so an acceptance-form summary
   cannot stand in for a SUITE_DONE run and thereby skip the version check — R48-1.**
   **The summary goes through the SAME record classifier as the sentinel: a line that
   presents itself as a summary (a recognized lead-in, or the count shape anywhere) but
   is not a complete strict record is MALFORMED and fatal — a contradictory summary can
   no longer sit unseen beside an honest one — and the summary must be UNIQUE; a "line"
   is every Python line boundary (\v, \f, \u2028, lone \r …), so a record cannot hide
   mid-line behind a separator a viewer renders as a line break — R49-1.**
4. Completion-marker satisfied by a substring/negation — R45-2; **a marker line must be
   a COMPLETE record (exact marker, or marker + an explicitly-permitted suffix), so a
   contradictory suffix like "… is FALSE" is rejected — R46-1.** **The marker goes
   through the same consolidated record classifier as sentinel/summary: any line
   CONTAINING the marker that is not a strict record is fatal even beside a genuine
   one, and the marker record must be unique — R50-1.**
5. Crash/measurement-mode signatures in the log — R17/R19.
6. Report validity: parseable, dict, tool marker, exactly 27 checks, summary present,
   no internal-error marker, no duplicate JSON keys — R45-3; no non-finite JSON
   constants (NaN/Infinity/-Infinity), in report AND evidence/sidecar — R46-3;
   **also a numeric literal that OVERFLOWS to non-finite (e.g. 1e309) — R47-3.**
7. Executed-check proof (all-N/A, forged summary, required-id subset) — R21/R22.
8. Invocation evidence: every registered check invoked; ids are real ints (no
   bool/float/string impersonation) — R40/R41; the raw invocation container must be a
   JSON array, validated not coerced — R46-5. **The evidence ENVELOPE's own schema
   must be the integer 1 (a tampered/absent envelope schema is rejected) — R47-6.**
   **Every optional evidence container (report_meta, provenance, cache evidence,
   envelope schema) is ABSENT or SUPPLIED; a supplied null or wrong-typed container is
   rejected as malformed (never crashed on, never read as absent) — R49-3.**
   **Every report and evidence container has a CLOSED key set taken from the production
   schema — report top level, each report check, the evidence envelope (supplied raw by
   the acceptance), provenance, each meta entry — so a single schema-foreign key
   ("certified": true, a per-check "error", an envelope "tampered") is rejected, never
   ignored — R51-1.** **A supplied evidence envelope is COMPLETE (all six recorder
   fields) and CONSISTENT (every separately supplied evidence argument is type-exactly
   the envelope's own field); the certification path takes all evidence from that ONE
   envelope (`valid_cli_scan_envelope`) — R52-1.**
9. Findings match (exact, type/null-preserving; schema/shape; container type) — R24–R26,
   R42-1, R43-1, R44-4.
10. Evidence/meta id-key canonicality and exact registry key-set — R42-2, R43-2.
11. Metadata/display truthfulness and string types — R27-1, R44-5.
12. Provenance presence + file identity (not basename; missing-file unestablishable) — R28/R29/R30-2.
13. Cache honesty: verified-vs-unmeasured, false-zero, contradictions, error-key
    presence, malformed items, anchor to recorded evidence — R29-2/R30/R31/R32/R36/R37/R42-3/R43-3.
14. Test-methodology soundness: controlled negatives are single-cause (a NONEMPTY,
    EXACT declared leaf set) with a GENUINE reversion that restores the actual mutated
    state EXACTLY; cache tampers are minimal MERGES onto the honest block, never
    whole-block replacements treated as inherently single-cause — R42-4, R43-4, R45-4,
    R46-4, R46-6; the declared leaf set is stated INDEPENDENTLY of the override (a
    smuggled second defect is flagged, not auto-declared), and `_diff_paths` is
    TYPE-AWARE on dict keys so an int/bool key swap is visible — R47-4, R47-5;
    **`_diff_paths` returns STRUCTURED TYPED PATH TUPLES (no two structurally-distinct
    changes collapse onto one path) and inspects ADDED/REMOVED array elements
    individually — R48-3.** **Declarations are STRUCTURED end-to-end and carry VALUES:
    one shared module (`tests/mutation_decl.py`) for both layers; paths only from
    constructors (strings and ambiguous bare-int segments refused); each declared path
    carries an INDEPENDENTLY stated post-mutation value, compared type-exactly — so a
    smuggled field inside an ADDED or REPLACED container is caught even when the changed
    path set matches; rendering is diagnostics-only (the R48-3 collision guard is
    superseded, not needed) — R49-2.** **A declaration is an immutable, deep-copied
    SNAPSHOT taken when it is declared, so editing the declared object afterwards
    (even by the mutation itself) cannot rewrite the expected value, and no API —
    `verify` diagnostics included — hands out a reference to that snapshot — R50-2.**
15. Reviewability of the frozen candidate itself: the candidate commit is
    SELF-DESCRIBING — code fixes, regressions, and the inventory/threat-model/notes
    update land in ONE commit, so the reviewed SHA never shows a stale §2.3 — R48-5.
    Since R49 the feature branch gains exactly ONE candidate commit per round (CI runs
    from a temporary branch whose code tree is byte-identical to the candidate; no
    trigger/revert commits on the reviewed branch).
16. Validation-architecture consolidation (R49): each rule family is enforced by ONE
    mechanism every caller uses — one completion-record classifier, one optional-
    declaration classifier, one structured mutation-declaration module — so a fix to a
    family applies to every record kind / declaration / test layer at once, instead of
    one patched instance at a time.

**Out of scope (stated, not claimed closed):** a compromised build toolchain or
tampered installed add-on bytes; a malicious Blender binary; collusion that rewrites
BOTH the gate and the evidence in the same commit (mitigated only by independent
review, not by the gate); OS/filesystem lies about file identity beyond `_same_file`;
GPU/driver-level nondeterminism in real bakes.

---

## 3. Area B — Competitive research & feature-by-feature gap analysis

**Competitor research is promoted AHEAD of expanded feature development** (so parity
claims and build priorities rest on verified facts, not assumptions).

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| COMP-01 | Superhive census of the preflight/cache niche | DONE (~80–85%) | P1 | — | Niche swept; disk-cache tier (3 tools) confirmed | `COMPETITOR_CENSUS.md` | — |
| COMP-02 | First-party **price** verification, overlapping set | DONE | P1 | COMP-01 | Prices read on first-party listings, dated | `FEATURE_MATRIX.md` | — |
| COMP-03 | Competitor-set currency re-check | DONE (2026-12-05) | P1 | COMP-01 | Set unchanged; no new disk-cache entrant | web refresh (this round) | — |
| COMP-04 | **Per-feature, per-competitor** verification — EVERY matrix cell first-party-confirmed or `? n/v`; **every ✖ and every superiority claim evidenced** | **DONE 2026-12-12** (limits in §0/§8 of the doc) | **P0** (before feature dev) | COMP-01 | No unverified definite-negative or "we beat X" claim survives | `strategy/COMP04_COMPETITOR_VERIFICATION.md`: 30+ products, first-party URLs, claim ledger (§4). Builder re-read the 3 positioning-critical claims. | 4–6 |
| COMP-05 | Living feature matrix kept current (prices move; new entrants) | PARTIAL | P2 | COMP-04 | A dated matrix re-confirmed before any public claim | FEATURE_MATRIX disclaimer | ongoing |

**Consolidated competitor matrix (COMP-04, verified 2026-12-11/12).** The full per-cell matrix, sources and claim ledger are in `strategy/COMP04_COMPETITOR_VERIFICATION.md`. Labels: YES = the vendor claims it on its own page; NO = the vendor disclaims it; n/s = not stated (never "absent"). Prices are first-party list prices on those dates; **re-confirm live before any public use.**

| Product | Price | Cache files on disk | Every frame | Physics setup | Per-check "Couldn't verify" | Read-only | Headless CLI / isolated batch | Repairs |
|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Failsafe** | undecided | YES | **YES** | YES (16) | YES | YES | YES / YES | none (REP-00 planned) |
| Cache Guardian | $14 | YES | **NO: samples** (own docs) | n/s | n/s | scan yes | background run claimed; exit codes n/s / NO (planned) | Re-bake |
| Cache Commander (Skava) | $9.99 | YES (size/owner) | n/s | n/s | per file (exit 2) | **NO** (delete/move) | **YES 0/1/2/3 / YES** | delete/move, byte-verified |
| Proof Suite and PathProof/HandoffProof/SampleProof (Skava) | $12.99 / $9.99 | weight, stale, orphans | n/s | n/s | per file | varies (7 of 12 can repair) | **YES / YES** | some |
| MotionLab | **$9** (was recorded as $39) | n/s | RB range only | n/s | n/s | preflight yes | n/s | none |
| Zap Doctor | $9 | unbaked or range not covered (flag level) | n/s | n/s | n/s | Fix on press | n/s | **reversible (revert log)** |
| Preflight (Skava) | $9.99 | unbaked flag | n/a | n/s | n/s | yes, plus a restored probe | n/s | none |
| SceneCheck | $3 | bake flag | n/a | n/s | n/s | Fix on press | NO (roadmap) | pack, relativise |
| Triage | $9.99 | bake flag | n/a | n/s | n/s | YES | n/s | none |
| RabbidRender Inspector | $2.99 | "cache risks" | n/a | n/s | n/s | YES | n/s | NO |
| Render Guard | $19.99 Pro | n/s | n/a | n/s | n/s | **NO** (destructive optimisers) | changelog mention only | destructive |
| Render Ready (Gumroad) | $19/$49/$99 (**exists**) | farm preset only | n/s | n/s | n/s | n/s | n/s | "undo-safe" fixes |
| FinalCheck · RenderForge · others | $1 · $20 · … | n/s | n/a | n/s | n/s | see doc | n/s | see doc |

**Defensible wedge (COMP-04, evidenced):** every required frame of every cache verified on disk, including Mantaflow sub-caches and GN disk bakes; 16 physics-setup diagnostics; a strictly read-only scan; per-frame byte-change detection; "Couldn't verify" per check. **Withdrawn as unique:** headless exit codes, isolated batch, honest unknown at file level and baseline diff, because Skava ships all of them. Never claim general render preflight, Dynamic Paint, hair, VDB, Alembic or USD until they are built. No vendor names in public copy.

**New roadmap items from COMP-04 (rev 16):**

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| CACHE-08 | Cache portability: cloud-sync folder, cache directory shared between sims, non-ASCII cache path | **DONE (rev 21)**: #24 and #21; non-ASCII proven harmless on Windows × 4 versions and macOS (cloth and Mantaflow), so deliberately not flagged; `cache08_nonascii_tests` re-proves it on all 12 jobs | P1 | — | Each flagged with a fixture on 4 versions; read-only | COMP-04 §5 (Cache Guardian parity; Blender T74155) | 1–2 |
| CACHE-09 | **Farm and job-copy verification:** the same check run on the render node against the job copy; per path "verified here", "missing here" or "couldn't verify" | **DONE (rev 21)**: `--verify-manifest` / `python3 manifest.py verify` (folder or zip; verified / missing / changed / couldn't verify; partial and moved copies regression-covered) | P1 | AUTO-01, AUTO-03 | Documented node-side invocation; a moved or partial job copy produces per-path verdicts | COMP-04 §6 need 1 (Flamenco 102699/104339/104310) | 2–4 |
| CACHE-10 | **Dependency and upload manifest** for the chosen range: every cache directory and frame file, with size and SHA-256; optional verification of a folder or zip | **DONE (rev 21)**: `--manifest [--frames S-E]`; range-exact cache frames (stepped caches, motion blur, held last frame), the .blend, libraries and external files; `manifest_tests` (23) | P1 | CACHE-02 | Manifest exact for the range; verify mode detects a missing or changed file | COMP-04 §6/§7 | 2–3 |
| PHYS-05 | **Physics against render-settings cross-checks:** cache range vs render range per cache and sub-cache; Replay/viewport cache type; Disk Cache off; modifier render levels before a physics modifier; flow sources hidden from render; negative start frame | **DONE** (#38: a topology-changing modifier before Cloth/Soft Body makes the render ignore the bake (real-render ground truth), a deform-only one is proven harmless; render-visible flow emitters. Already covered by #17–#19: cache range, Replay, memory caches. negative start frame: INV-01 resolved rev 20 as a true FAIL with a real-bake ground truth on every CI version. **DONE rev 20**) | P1 | PHYS-04 | A pass and a fail fixture per check, 4 versions | COMP-04 §6 needs 2–3 | 3–5 |
| RPF-19 | Viewport vs render visibility and modifier mismatch (objects, collections, modifiers, particles), across all scenes and view layers | **DONE (rev 22)**: #33 covers objects, collections and modifiers on every render view layer, plus particles on real-render ground truth (`particle_render_tests` 13) | P1 | PHYS-04 | Each mismatch type flagged with a fixture | COMP-04 §5 | 1–2 |
| AUDIT-01 | **Batch scan resets unbaked disk caches** *(rev 31)*: opening a `.blend` makes Blender delete an unbaked disk cache's frames past the current one, and the batch opens every file | **OPEN — Option B, builder verification pending, then two independent reviews. See rev 34 and the investigation.** Historical rev 33 (Keith-authorized 2026-12-16; builder CI 12/12). The batch tripwire is now a regression (the batch leaves every file byte-identical and really scans); new groups `audit01_unit/runtime/scan/snapshot_tests`. Investigated rev 32: `batch.py` is frozen under AUTO-05; a tripwire row in `project_write_audit_tests` records it. Rev 32 measured both batch modes, the single-file CLI, PHYS-04a and the test render against relative, symlinked, linked-library and absolute caches (12/12 combinations). Proposed design: pre-read gate, then an isolated copy or a refusal before opening (`research/AUDIT01_ISOLATION_INVESTIGATION.md`) | P0 | AUTO-05 | A batch scan never changes a project, or says plainly what it changes | `project_write_audit_tests` | 1–2 |
| AUTO-06 | Opt-in **"confirm, then continue" render gate**: scan on F12 or animation render, the user continues or stops; off by default; never blocks headless or farm renders | OUTSTANDING | P2 | AUTO-02 | Off by default; a cancel leaves the scene untouched; headless unaffected | COMP-04 §5 (FinalCheck review request) | 1–2 |
| AUTO-07 | Pyblish/AYON validator adapter over the CLI JSON ("Couldn't verify" maps to a soft-fail) | OUTSTANDING | P2 | AUTO-01, AUTO-03 | A sample plugin, documented and tested against the JSON contract | COMP-04 §6 need 5 | 1–2 |
| OUT-06 | Baseline findings diff: new vs fixed, with a "worse" direction per metric | OUTSTANDING | P2 | OUT-01, CACHE-03 | A diff appears in the reports; no `.blend` write | Cache Commander parity | 1–2 |
| OUT-07 | External sign-off record: a dated verdict in a sidecar or report, invalidated by file or cache change, **never written into the `.blend`** | OUTSTANDING | P2 | OUT-06 | Sign-off goes stale on change; read-only preserved | Cache Commander parity, done read-only | 1 |
| QA-07 | Post-render frame audit: every output frame exists, non-zero size, not uniformly black (read-only) | OUTSTANDING | P2 | RPF-03 | Missing, zero-byte and black frames flagged on a fixture sequence | COMP-04 §6 need 3 | 1–2 |

Re-prioritised by COMP-04: **RPF-09** (output/format safety) P2 → **P1**, its scope extended to alpha-in-format, video-container risk, render region, resolution below 100%, Simplify, time limit and Sequencer override. **Repairs** remain off by default, explicitly authorized, previewable and reliably reversible (REP-00). The bars to beat are Zap Doctor's revert log and Cache Commander's byte-verified move.

---


### 3a. Temporary UNKNOWN guards and open investigations

These are tracked separately from features. **None of them counts as feature completion.** A guard turns a would-be wrong answer into "Couldn't verify"; it is a safety net, not a capability.

| ID | Where | Trigger | What the user sees | Exit criterion | Status |
|---|---|---|---|---|---|
| GUARD-01 | PHYS-04a, `scene_eval` | A non-open scene's transform depends on a **Python-expression driver** whose result can't be reused from the user's own session (or a constraint or vertex parent while one is switched off) | "Couldn't verify", with the specific reason (not open in the session, different frame, impure expression, an input that can or does differ, errored in the session) | **Implemented as a security restriction on a reviewer recommendation relayed 2026-12-13. Not an explicit owner decision: whether it is permanent policy awaits Keith** (corrected rev 23; revs 20–22 recorded it as an owner decision in error). Reuse of trusted session results implemented (rev 20); the isolated Blender runs no Python at all (appends, never opens; every Python driver switched off) | **IMPLEMENTED — owner approval pending** (fails closed either way; `guard01_trusted_tests` 21, policy regression `POLICY GUARD-01`) |
| GUARD-02 | PHYS-04a, `scene_eval` | The isolated evaluation can't run (no executable, save refused, timeout, invalid result) | "Couldn't verify" for the affected objects | Every failure mode enumerated and regression-covered (done). **Reviewer recommendation (relayed 2026-12-13, not an owner decision): keep as a fail-closed safeguard.** | KEPT (safeguard; owner confirmation pending) |
| GUARD-02R | PHYS-04a, `scene_eval` | Reliability of the isolated evaluation (reviewer recommendation relayed 2026-12-13: "investigate reliability improvements separately") | The "Couldn't verify" finding names the cause: no Blender executable, session too large, copy refused, could not start, timed out after N s, stopped with exit code X, no valid result | **Done rev 23:** cause in the finding; timeout = 120 s + 0.25 s/MB of snapshot (cap 900 s); sessions past 4096 MB are never copied or evaluated; one retry after a crash, a failure to start or a missing result, never after a timeout. Every failure is forced in `guard02r_tests` (13), including a transient crash followed by an exact result, and mutation-checked (no retry, no scaling) | **CLOSED** (rev 23; GUARD-02 itself stays the fail-closed fallback) |
| SEC-01 | Batch, `failsafe/batch.py` `build_child_argv`; **also (rev 24 audit) `failsafe/cli.py` `--in-process` `open_mainfile`, and the documented `blender -b f.blend --python-expr …` command** | A batch scan in the installed (render-farm) case of a `.blend` with auto-run scripts, when the user's preferences enable auto-run | **The scanned file's scripts run inside the worker** (runtime-confirmed on 5.2.3 with a registered text block; `-Y` stops it). Present since the batch isolation work (`d232345` has the same argv); found by the builder 2026-12-13 | The worker always passes `-Y`; the in-process open passes `use_scripts=False`; the docs add `-Y`; the 3 runtime tripwires in `sec01_audit_tests` flip to "nothing runs" regressions on every version and OS | **FIX BUILT, PENDING REVIEW — P0 security.** Owner-authorized 2026-12-14. Frozen candidate `6af944c` on `rpf-sec01-fix` (on top of `ebb820a`): worker `-Y`, `use_scripts=False`, `-Y` in every documented command, `sec01_regression_tests` (14). Builder CI 12/12 (not independent). This branch keeps its tripwires until integration |
| INV-01 | PHYS-05, #17/#18/#20 | Point cache with a **negative start frame**: Blender 5.2.3 writes no file for the start frame or for frame 0 | FAIL | **Resolved rev 20: a TRUE FAIL.** A fresh Blender reopening the file reports "0 frames on disk" and ignores the WHOLE bake (at rest on every frame, even frames whose files exist; also with negative frames enabled before loading). #18 now says so. `inv_findings_tests` re-checks the ground truth on every CI version, so a Blender that reads such a cache would fail the suite and reopen this | **CLOSED** |
| INV-02 | RPF-16, #37 | Blender 5.x's compositor defaults to the **GPU**; rendering a scene with a compositor tree on a GPU-less machine **crashes Blender** (bisected on the Windows runner) | WARNING (#37) | **Resolved rev 20 as a check:** #37 warns when compositing is on, the tree has nodes and the device is GPU; not for CPU, an empty tree or compositing off | **CLOSED** (part of RPF-16) |

## 4. Area C — Simulation coverage & deeper cache integrity

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| PHYS-01 | 16 physics-setup checks (#1–16) | DONE | P0 | — | Pass+fail fixture per check, 4 versions | `checks_setup.py`; suite | — |
| CACHE-01 | 11 cache checks (#17–27) | DONE | P0 | — | Fixture per check; real bakes | `checks_cache.py`, `cache_inspect.py` | — |
| CACHE-02 | Per-frame SHA-256 **change** detection (#27), Fluid stages + GN disk bakes | DONE | P0 | CACHE-01 | Byte-**change** since baseline detected (change, not a corruption judgment); packed GN → "Couldn't verify" | `cachehash.py` | — |
| CACHE-03 | Settings/FPS baseline staleness (#23/#26) via external sidecar | DONE | P1 | — | Change-since-baseline flagged; no `.blend` write | `baseline.py` | — |
| PHYS-02 | **Dynamic Paint** coverage | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache checks + fixtures, 4 versions | README | 3–5 |
| PHYS-03 | **Hair dynamics** coverage (mixed particle/cloth cache) | EXCLUDED→OUTSTANDING | P2 | — | Setup + cache; mixed type-code caveat handled | README; `cache_inspect.py` | 3–5 |
| PHYS-04 | **Multi-scene / multi-view-layer scan architecture** (checks run across every scene + render view layer, not just the active one) — a **foundation** for the expanded checks | **PARTIAL** — core built and frozen as `ddfc1d7` for independent review (`multi_scene_tests` 25; 1122/1122 on Windows, macOS and Linux × 4 builds). **Owner ruling 2026-12-13: not complete while PHYS-04a–d are open.** | **P0** | — | Every scene/view-layer scanned; cross-scene ownership (already done for #25) generalized to a traversal all checks use; established **before** RPF checks | `engine.scan_targets` / `ScanContext.depsgraph_for` / `render_dependency_scenes`; `cache_inspect.enumerate_all_caches`. Known limits in `research/FOUNDATIONS_PHYS04_QA03.md` (batch-child cache inventory waits on AUTO-05; no structured JSON scene field; multi-scene CLI scans not yet certifiable — fail-closed) | 2–3 |
| PHYS-04a | **Accurate animated transforms in non-open scenes.** Blender writes animated, driven and constrained transforms back to stored objects only for the open scene. Reading them in another scene's depsgraph gives the stored values, and a frame change would write into shared objects, which breaks read-only. Found 2026-12-13: on `ddfc1d7`, a keyframed negative scale in a non-open scene was a **false PASS** on #1 and #8. | **PARTIAL (rev 23 correction; was DONE in revs 20–22).** Exact read-only evaluation in an isolated Blender (`failsafe/scene_eval.py`, `research/PHYS04A_EXACT_TRANSFORMS.md`); trusted session results are reused where provably valid. GUARD-01 is implemented, but its status as permanent policy was a relayed reviewer recommendation, not an owner decision; until Keith decides, the remaining "Couldn't verify" cases count as a guard, not completion. GUARD-02 kept as a safeguard (GUARD-02R tracks reliability). Independent review pending on the next frozen candidate | **P0** (was a false PASS) | PHYS-04 | (1) Transform-dependent checks use the transform the scene renders at its current frame: keyframes, drivers, NLA, parent chains and constraints. They change no stored object, the dirty flag, the open scene or the frame. (2) Where a value genuinely can't be evaluated (for example a Python driver with an unsafe expression), the result stays "Couldn't verify", never a PASS from stored values. (3) The guard is retired only for cases now evaluated exactly. | **Regressions required:** a false-PASS repro per source (keyframe, driver, NLA, animated parent, constraint), each giving the correct FAIL or WARNING; a before/after state snapshot proving read-only; an object shared with the open scene left unchanged; four versions × three OS. Current: `stale_transform_tests` (11) for the guard; tripwire `TRIPWIRE PHYS-04a`. | 3–5 |
| PHYS-04b | **Complete multi-scene cache totals in isolated batch.** The batch worker's `cache_disk_usage` counts only the open scene's caches. Its checks already cover every scene. The size total is therefore presented as complete for a multi-scene file when it is not. | **OPEN** — blocked on the AUTO-05 review (`failsafe/batch.py` is frozen at `0493082`) | **P0** (an incomplete total shown as complete; R30-1 honesty) | AUTO-05 review closed; PHYS-04 | (1) The batch worker uses `enumerate_all_caches(scan_scenes())`. (2) Each file's batch total equals the in-process CLI total for the same file, with a cache shared by two scenes counted once. (3) The real multi-process batch proof gains a multi-scene file. | **Regressions required:** a two-scene fixture with caches in the non-open scene, asserting batch total = CLI total = sum of unique caches; a shared-cache fixture counted once; the real batch proof's multi-scene part on three OS. Current: tripwire `TRIPWIRE PHYS-04b`. | 0.5–1 |
| PHYS-04c | **[DONE rev 22]** **Multi-scene CLI certification.** The acceptance recorder stores each check's raw return before the scene prefix is added and keeps only the last scene's call, so a multi-scene CLI scan is rejected by the gate. That fails closed, by construction, and is untested. Multi-scene scans cannot be certified today. | **DONE (rev 22)**: scene-aware recorder (envelope schema 2) and gate binding; acceptance certifies an honest multi-scene scan and rejects 4 tamper classes; reverse run recorded; `phys04c_tests` (4). Independent review pending | **P1** | PHYS-04, PHYS-04d (preferred) | (1) The recorder is scene-aware: per-scene invocations and findings, merged exactly as `merge_scene_results` does. (2) An honest multi-scene CLI scan is **accepted**. (3) Tampered multi-scene evidence is **rejected**: a scene dropped, a finding moved between scenes, a prefix stripped. (4) This is a certification change and goes to independent review. | **Regressions required:** an acceptance multi-scene fixture accepted; one gate self-check per tamper class rejected; a recorded reverse run showing today's recorder rejects an honest multi-scene scan; three OS. Current: tripwire `TRIPWIRE PHYS-04c`. | 2–3 |
| PHYS-04d | **Structured scene attribution in reports.** A finding's scene reaches JSON only as a `Scene 'X': ` message prefix, so a pipeline has to parse prose. | **DONE (rev 22)**: JSON schema 2 (`scan_scope`, `scene`, `scenes`); text/HTML grouped by scene; gate schema 1/2 closed key sets plus scene rules, certification pins schema 2; `phys04d_tests` (10). Independent review pending | **P1** | PHYS-04 | (1) The JSON report schema bumps to 2, with a `scene` (and `scenes` for merged findings) field per finding, plus a top-level `scan_scope` listing scenes and view layers. (2) Text and HTML group findings by scene. (3) The gate's closed key sets are extended deliberately, keeping the v1 and v2 schemas apart and unforgeable (this reopens the gate area for review). (4) The schema change is documented for pipeline users. | **Regressions required:** the v2 schema closed-key tests (an extra or missing key rejected); scene-field correctness for single, merged and file-wide findings; v1 consumers unaffected or explicitly versioned; three OS. Current: tripwire `TRIPWIRE PHYS-04d`. | 1.5–2.5 |
| CACHE-04 | **Alembic (.abc)** cache verification | OUTSTANDING | P2 | — | MeshSequence/Transform cache presence/range | GAP_LIST A5 | 4–6 |
| CACHE-05 | **USD** cache/payload coverage | OUTSTANDING | P3 | — | Scope defined; presence/path checks | — | 4–6 |
| CACHE-06 | Live default-location cache-bind coverage (headless limitation) | PARTIAL | P2 | — | A shipped pre-baked fixture or GUI-session test | R43/R44 notes | 2–3 |
| CACHE-07 | Deeper integrity (corrupt-but-well-formed payload detection) | OUTSTANDING | P3 | CACHE-02 | Beyond structural header, where feasible | `cache_inspect.py` note | 5–8 |

---

## 5. Area D — General render preflight (largest scope gap; expanded per review)

**ID discipline:** RPF-01..06 are unchanged. RPF-07..10 keep their rev-1 meanings
(add-on dependency, material health, output/format, workflow profiles). The rev-2
additions are **appended** as RPF-11..18 — no existing ID was reused for new work.

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| RPF-01 | Missing textures / image files not on disk | **DONE 2026-12-13** (#28; packed, fake-user and library aware; unsaved-relative = Couldn't verify) | P0 | PHYS-04 | Every `Image` filepath verified on disk | — | 1–2 |
| RPF-02 | No active camera / camera hidden from render | **DONE 2026-12-13** (#29; role-aware). *Criterion revised on evidence:* a real render shows a camera hidden from render, excluded, or not linked into the scene **renders fine**, so it is not flagged (`research/RPF_TABLE_STAKES.md` §1) | P0 | PHYS-04 | Scene camera present + render-visible (per scene) | — | 0.5 |
| RPF-03 | Invalid/unwritable output path | **DONE 2026-12-13** (#30; a missing folder is fine because Blender creates it; a path through a file, a read-only folder or a missing drive is a FAIL; Windows ACLs are not evaluated, so its PASS message claims only what was checked) | P0 | — | Output dir exists + writable; frame pattern sane | — | 0.5–1 |
| RPF-04 | Meshes in a render-excluded/hidden collection | **DONE 2026-12-13** (#33, with RPF-19) | P1 | PHYS-04 | Renderable objects in excluded collections flagged | — | 0.5–1 |
| RPF-05 | Absolute paths on images/libs/sounds/clips (extend #22) | **DONE 2026-12-13** (#34; sim caches stay with #22) | P1 | — | Portability beyond caches | `#22` | 1 |
| RPF-06 | Unpacked external data warning | **DONE 2026-12-13** (#34 states external vs packed counts) | P1 | — | Packed-vs-unpacked status surfaced | — | 1 |
| RPF-07 | Add-on dependency detection (nodes from non-built-in add-ons) | **DONE 2026-12-14** (#39. A node from a missing add-on that feeds the render is judged with a per-version table measured by real renders: proven change → FAIL, proven unchanged → WARNING, unmeasured version → Couldn't verify. Not feeding the render → WARNING. rev 28: per kind of node (add-on group vs plain Python node), told apart via `user_map`; `rpf07_addon_tests` 37 re-proves the running version's row on every CI version) | P2 | — | Scene depends on a non-shipped add-on → flagged | — | 2–3 |
| RPF-08 | Material health (broken links, empty slots, colorspace) | **DONE 2026-12-15 (rev 30)**, on the reviewer's conditions: RPF-08a/b/c built; muted outputs saved by 4.x tested in 5.x; macOS CI complete. OCIO coverage is limited to image colour spaces; the view transform is a documented limitation, not verified. Rev 29: PARTIAL by reviewer ruling. (#40: no connected output = renders black, FAIL; invalid links, faces on empty slots, colour image into data input = WARNING; real Cycles renders, `rpf08_material_tests` 18. Not covered, tracked separately: RPF-08a world/light trees, RPF-08b OCIO, RPF-08c output target per engine) | P2 | — | Broken/empty material + colorspace mismatches | — | 3–5 |
| RPF-08a | World and light node trees in #40 *(rev 28, split out)* | DONE rev 30 (#40: a world with no connected output renders black → WARNING; a Cycles light whose nodes have no connected Light Output is off → WARNING; `rpf08_output_tests`, Cycles + EEVEE) | P2 | RPF-08 | World/light that renders black or not as wired is flagged | `#40` | 1–2 |
| RPF-08b | OCIO colour-space cases *(rev 28, split out)*: names missing from the active config, custom `OCIO` env, missing display/view | DONE rev 30 (#40: an image whose colour space the active config lacks → WARNING; `rpf08_ocio_tests` builds a custom config per version. Limitation: a lost view transform is replaced at load, with nothing Python can read) | P2 | RPF-08 | A file made under another OCIO config is flagged before it renders wrong | `#40` | 1–2 |
| RPF-08c | Material Output target per engine *(rev 28, split out)* | DONE rev 30 (Blender's output rule measured in Cycles and EEVEE, 13 layouts; `render_output`; fixed a false PASS) | P3 | RPF-08 | The output each engine uses is proved | `#40` | 0.5 |
| RPF-09 | Output/format/resolution safety (scope extended by COMP-04: alpha-in-format, video container, render region, res < 100%, Simplify, time limit, Sequencer override) | **DONE 2026-12-13** (#37: region, resolution %, Simplify, time limit, alpha vs format, the Sequencer replacing the render (real-render ground truth), long renders to a movie) | **P1** (was P2) | — | Risky format/resolution/compositor-output combos | — | 2–3 |
| RPF-10 | Workflow profiles (Animation/Still/Game/ArchViz/3D-Print/Farm) | **PARTIAL (rev 31)**: built in rev 30. A profile hid render blockers at F12, fixed in rev 31 (render time: escalations only, exhaustive test). Back to DONE on reviewer acceptance. (rev 30: DONE 2026-12-15 (rev 30)** (`failsafe/profiles.py`: animation, still, archviz, farm, game, print3d, plus default. Panel, CLI `--profile` (not with `--batch`), render-time check. Escalate / this-machine-only / not-part rules; no verdict is ever lowered (exhaustive test); `profiles_tests` 11)) | P2 | RPF-01..09, RPF-11..18 | Named check-set presets gate differently | — | 3–4 |
| RPF-11 | **Linked library dependencies** (missing/broken linked `.blend` libraries) *(new rev 2)* | **DONE 2026-12-13** (#32) | P1 | — | Every linked library resolvable; broken links flagged | — | 1–2 |
| RPF-12b | **OpenVDB volume sequences** on disk (every frame the render reads) | **DONE 2026-12-14** (#28 + upload manifest: single `.vdb` files and every sequence frame the render reads, via a port of Blender's `volume_sequence_frame` proven against Blender's evaluated grids (360 cases) and real renders; a missing needed frame renders no smoke, silently; ping-pong over 1 frame is a FAIL (Blender crashes on x86-64); `research/RPF_TABLE_STAKES.md`) | P2 | RPF-12 | Each required `.vdb` frame verified; a missing one is a FAIL | Gap left by RPF-12 | 0.5–1 |
| RPF-12 | **Image sequences / UDIM tiles / fonts** on disk (not just single images) *(new rev 2)* | **DONE 2026-12-13** (#28: every sequence frame the render reads, via Blender's frame mapping proven against real renders; every UDIM tile; fonts, sounds and clips. A sequence used only by users Failsafe can't model is "Couldn't verify". OpenVDB volume sequences are not covered: tracked in RPF-12b) | P1 | RPF-01 | Each frame of a sequence, each UDIM tile, each non-default font verified | — | 1–2 |
| RPF-13 | **Compositor outputs** (File Output / Composite nodes, "Use Nodes" on, output sockets) *(new rev 2)* | **DONE 2026-12-13** (#35: a path through a file is a silent failure, proven by a real render, so FAIL; Compositing off or nothing connected writes nothing) | P1 | — | Compositor output paths/sockets valid when compositing is on | — | 1–2 |
| RPF-14 | **Disk space** available for output + bakes *(new rev 2)* | **DONE 2026-12-13** (#36: upper-bound estimate, multilayer passes counted; WARNING, never blocks) | P1 | RPF-03 | Free space vs estimated output/bake size; low-space warning | — | 0.5–1 |
| RPF-15 | **Overwrite risk** (output would overwrite existing frames) *(new rev 2)* | **DONE 2026-12-13** (#31; also flags frames that will be SKIPPED when Overwrite is off, which gives a mixed render) | P1 | RPF-03 | Existing frames in the output pattern flagged before render | — | 0.5–1 |
| RPF-16 | **Device / memory checks** (render device set; GPU present; VRAM/system-RAM headroom, honest uncertainty) *(new rev 2)* | **DONE 2026-12-15 (rev 30)** (device part rev 20/23 in #37. Memory part: check #41, a lower bound from image textures and base geometry. Above physical RAM → WARNING; GPU memory isn't read, so a GPU render above 2 GB → Couldn't verify. `memory_floor_tests` 16 proves the bound against real peak process memory on every CI version) | P2 | — | Missing/invalid device flagged; memory estimate with "Couldn't verify" where unknowable | — | 2–4 |
| RPF-17 | **Isolated test render** (opt-in: render 1 frame in a subprocess to catch runtime failures) *(new rev 2)* | **PARTIAL (rev 31; rev 32: a 4th P0 is open: the test render writes into a linked library's cache on 4.2/4.5/5.0, see AUDIT-01 F7; fix held for authorization)**: built in rev 30, but three P0s were found and fixed in rev 31: `libraries.write` crashed 5.2.3; scripts weren't blocked (`-Y`); the snapshot touched caches on 5.2.3. Back to DONE once the reviewer accepts the fixes and macOS CI runs. (rev 30: DONE 2026-12-15 (rev 30)** (`failsafe/test_render.py` + panel button, opt-in, modal. It renders one frame of a copy of the session, written with `libraries.write`, never a save. The output, File Output nodes, temp dir and caches stay in a throwaway folder. Passed / failed / crashed / timed out / cancelled, and the frame's real time. Proved byte-identical project and plain-render-identical frame; `test_render_tests` 14)) | P2 | AUTO-01 | One-frame test render in a subprocess with **output path AND every cache/temp dir redirected to a throwaway temp location** — it **must not** write the project's configured output or any real cache directory; crash-isolated; reports pass/fail; **opt-in only** | — | 2–4 |
| RPF-18 | **Render-time / scene-bloat / VRAM advisory estimates** (restored from gap-list B11) *(restored rev 3)* | **DONE 2026-12-15 (rev 30)** (#42: render-level subdivision faces counted exactly, proved against the evaluated mesh; an object with other modifiers is named as not counted. Advisory WARNING when render geometry is ≥4× the viewport's and ≥1M faces; never blocks. Render time is not estimated from settings (RPF-17 times a real frame). VRAM: #41, Couldn't verify. `workload_tests` 9) | P2 | RPF-16 | Advisory estimate only, with explicit "Couldn't verify" where unknowable; **never blocks a render on an estimate**; distinct from RPF-16 device presence | GAP_LIST B11 | 2–4 |

---

## 6. Area E — Optional repairs (authorized · transactional · recoverable)

**Off-by-default, clearly-separated module.** The read-only scanner stays the default
identity. **No repair without explicit per-action authorization, a transaction, and a
proven rollback — including any EXTERNAL files touched.**

| ID | Capability | Status | Prio | Deps | Acceptance criteria | Evidence | Effort |
|---|---|---|---|---|---|---|---|
| REP-00 | Repair framework: **dry-run preview → explicit per-action authorization *of the previewed change* → pre-flight checks (backup-target capacity + backup integrity verify; conflict detection: target unchanged since the scan) → begin transaction → timestamped backup (`.blend` **and** every external file touched) → apply → verify → reliable rollback/recovery**, including after a **crash mid-repair** | OUTSTANDING | P0 | — | No repair without a verified restore point; **backup capacity checked and backup read-back-verified before apply**; **conflict detected if a target changed since the scan**; rollback proven incl. external files and interrupted-mid-repair recovery, **demonstrated by crash/fault injection**; read-only default preserved | — | 7–10 |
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
| AUTO-04 | Config file / saved profiles / per-project settings | OUTSTANDING | P2 | RPF-10 | Persisted, versioned config | — | 2–3 |
| AUTO-05 | **Batch worker output decoding** (product follow-up, found during the R53/R54 encoding audit). `failsafe/batch.py` read worker stdout/stderr with `text=True` (the interpreter codec, strict): an invalid UTF-8 byte in a worker's banner — or, outside Python UTF-8 mode, a non-ASCII byte the locale codec cannot map — recorded a CLEAN file as "could not run Blender" (a false error, never a false pass); a non-object JSON payload aborted the whole batch. | **IMPLEMENTED 2026-12-12 — scoped independent review pending (§2.2.6: batch area only)** | P1 | AUTO-01 | *(revised rev 16; the rev 15 wording asked for strict decoding of all output — see the AUTO-05 notes for why)* Worker output is decoded as UTF-8, never the locale codec. The RESULT payload is validated strictly: invalid or non-ASCII bytes, or a non-object, make that file a per-file error (exit 3), never a pass and never a batch abort. Invalid bytes outside the payload (diagnostics only) are tolerated. Regressions run on real worker processes and under a non-UTF-8 locale; the real multi-process proof covers a non-ASCII file name plus invalid worker bytes. | `research/FLUID_GN_CACHE_NOTES.md` § AUTO-05; suite 1097/1097; reverse-run 5 discriminating failures; CI `48918247219` (temp `a05-ci`, code tree identical): 4×1097/1097, acceptance 138/138, real batch proof incl. Part 3 | 0.5–1 |
| ENG-01 | **Stale-scan invalidation** (results marked stale when the scene changes after a scan) | OUTSTANDING | P1 | — | Edit after scan → results flagged stale, not shown as current | — | 1–2 |
| UI-01 | Viewport panel: scan, select, explain, export, save baseline | DONE | P1 | — | Operators registered + tested | `ui.py`, `operators.py` | — |
| UI-02 | Usability testing (beginner users) + polish pass | PARTIAL | P1 | UI-01 | Findings from ≥3 users folded in | — | 2–4 |
| UI-03 | Results grouping/filtering/severity sort | PARTIAL | P2 | UI-01 | Large-scene UX validated | `ui.py` | 1–2 |
| UI-04 | **Cancellation** of long scans (responsive stop) | OUTSTANDING | P1 | UI-01 | A long scan is cancellable without a hang or partial-corrupt state | — | 1–2 |
| QA-01 | Headless assertion suite (1122 since PHYS-04; 1097 since AUTO-05; 1087 at certification) + 4-version matrix | DONE | P0 | — | 1097/0 on 4 versions via CI (`48918247219`); 1087/0 at `d232345` (`48808318737`) | `run_tests.py`, CI | — |
| QA-02 | GUI/operator automated coverage | PARTIAL | P1 | — | Operators exercised headlessly + a real GUI pass | `win_acceptance.py` | 2–3 |
| QA-03 | **Cross-platform CI established EARLY, then run THROUGHOUT** (macOS + Linux CI alongside Windows, a foundation before expanded checks — not a late phase) | **DONE 2026-12-13** (stood up; the run-on-every-feature obligation continues) | **P0** | — | macOS+Linux CI stood up before RPF work; every feature then lands green on Win+mac+Linux as it ships | `.github/workflows/crossplatform-ci.yml` (macOS arm64 + Linux x64, 4 builds; acceptance + real batch proof on 5.2.3) beside the unchanged `windows-cert.yml` | 2–3 + ongoing |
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
with the reviewer's independent **42.46%** recomputation. Weights remain the owner's
main lever; the math is explicit and each workstream's % is rolled up from its tasks
(§8.1).

| Workstream | Weight | Completion | Contribution |
|---|--:|--:|--:|
| Implemented physics+cache core (checks #1–27, cache_inspect/SHA/baseline) — **single, non-overlapping credit** | 20% | 100% | 20.00 |
| Certification hardening | 7% | 100% | 7.00 |
| Headless CLI / batch / pipeline core | 5% | 100% | 5.00 |
| General render preflight (RPF-01..19, incl. new items) | 16% | 95.0% | 15.20 |
| Optional repairs (REP-00..05, transactional) | 13% | 0% | 0.00 |
| Deeper sim coverage (Dyn Paint/hair/multi-scene/Alembic/USD/payload; CACHE-08/09/10, PHYS-05 from COMP-04) | 9% | 50% | 4.50 |
| Reporting (HTML/CSV/profiles/suppressions; OUT-06/07) | 6% | 28.6% | 1.71 |
| Automation / render-manager / profiles / stale-scans (AUTO-06/07) | 6% | 28.6% | 1.71 |
| UI polish + usability + cancellation | 6% | 50% | 3.00 |
| Competitive research (feature-level, COMP-04) | 3% | 90% | 2.70 |
| QA — cross-platform / upgrade-uninstall / benchmarks / post-render audit | 4% | 35.7% | 1.43 |
| Docs / packaging / pricing / commercial | 5% | 33.3% | 1.67 |
| **Total** | **100%** | — | **≈63.9% (rev 31: 63.92%, RPF-10 and RPF-17 back to PARTIAL pending the P0 fixes' review; rev 30: 64.72%, RPF-08, -10, -16, -17, -18 DONE; render preflight complete; rev 29: 61.52%, RPF-08 back to PARTIAL by reviewer ruling; rev 27: 61.92%, RPF-08 DONE; rev 26: 61.12%, RPF-07 DONE; rev 25: 60.32%, RPF-12b DONE; rev 23: 59.52%, PHYS-04a back to PARTIAL; rev 22: 59.82%; rev 21: 58.22%; rev 20: 56.42%, uniform rule everywhere; rev 19: 52.47%, which is 55.42% under the uniform rule; rev 18: 47.36%; rev 17: 43.36%; rev 16: 42.64%; rev 15 was 43.44%; reviewer-verified 42.46% before certification closure)** |

**Overall completion against the expanded, category-leading directive: ~43% (range
40–45%, provisional; 43.44% after certification closure, rev 15). The earlier
reviewer-verified point estimate was 42.46%. The only change is Certification moving
86%→100% (+0.98).** Against the *narrow*
physics/sim-cache product it remains ~90%. The difference is the expanded scope: general
render preflight (RPF), transactional repairs (REP), deeper sim coverage, HTML/CSV +
profiles + suppressions, render-manager integration, cross-platform QA, and commercial
readiness.

**Rev 31 recalibration.** RPF-10 and RPF-17 back to PARTIAL (−0.40 each): render preflight 100 → 95%. **Total 63.92%.**

**Rev 30 recalibration.** RPF-08 back to DONE (reviewer conditions met), +0.40. RPF-16 DONE, +0.40. RPF-18, RPF-17 and RPF-10 DONE, +0.80 each. Render preflight 80.0 → 100.0%. **Total 64.72%.**

**Rev 29 recalibration.** By reviewer ruling, RPF-08 is back to PARTIAL: render preflight 82.5 → 80.0%, −0.40. **Total 61.52%.** RPF-08a/b/c were built in rev 29. They are not scored separately: if the reviewer accepts them, RPF-08 returns to DONE (61.92%).

**Rev 27 recalibration.** RPF-08 DONE: render preflight 77.5 → 82.5%, +0.80. **Total 61.92%.** Remaining P0–P2 effort ~**56–104.5 ideal days** (rev 26's 61–107.5 minus RPF-08, 3–5).

**Rev 26 recalibration.** RPF-07 DONE: render preflight (20 tasks) 72.5 → 77.5%, +0.80. **Total 61.12%.** Remaining P0–P2 effort ~**61–107.5 ideal days** (rev 25's 64–109.5 minus RPF-07, 2–3). The SEC-01 fix (`6af944c`) is not scored.

**Rev 25 recalibration.** RPF-12b DONE: render preflight (20 tasks) 67.5 → 72.5%, +0.80. **Total 60.32%.** Remaining P0–P2 effort ~**64–109.5 ideal days** (rev 23's 65–110 minus RPF-12b, 0.5–1). The SEC-01 audit (rev 24) is not scored.

**Rev 23 recalibration (record correction).** PHYS-04a DONE → PARTIAL, because its DONE status rested on GUARD-01 being an owner decision, which it was not (§3a). Deeper sim (15 tasks) 53.3 → 50%, −0.30. **Total 59.52%.** GUARD-02R is done (not scored); RPF-16's device part is done (RPF-16 stays PARTIAL, so no score change). Remaining P0–P2 effort ~**65–110 ideal days** (rev 22's 67–112 minus GUARD-02R, 0.5–1, and the RPF-16 device part, 0.5–1); closing PHYS-04a now needs an owner decision on GUARD-01, not code.

**Rev 22 recalibration.** RPF-19 DONE: render preflight (20 tasks) 65 → 67.5%, +0.40. PHYS-04c and PHYS-04d DONE: deeper sim (15 tasks) 40 → 53.3%, +1.20. **Total 59.82%.** Remaining P0–P2 effort ~**67–112 ideal days** (rev 21's 71–118 minus RPF-19's rest, PHYS-04c and PHYS-04d, 4–6.5).

**Rev 21 recalibration.** CACHE-08/09/10 DONE: deeper sim (15 tasks) 20% → 40%, +1.80. **Total 58.22%.** Remaining P0–P2 effort ~**71–118 ideal days** (rev 20's 76–127 minus CACHE-08/09/10, 5–9).

**Rev 20 recalibration (reviewer recommendation relayed 2026-12-13, recorded here as an owner direction in error: "maintain consistent progress scoring across all workstreams").**
- **One rule everywhere.** Every workstream is now DONE = 100, PARTIAL = 50, OUT = 0, averaged over its tasks with no hand adjustments. Rev 19 used it only for render preflight and deeper sim; the others carried hand-set figures ("residual polish", "P0/P1 weighted slightly higher").
- **Method change alone** (rev-19 statuses): core 92 → 100 (+1.60), CLI 85 → 100 (+0.75), reporting 22.9 → 28.6 (+0.34), automation 12.9 → 28.6 (+0.94), UI 48 → 50 (+0.12), QA 52.5 → 35.7 (−0.67), docs 36 → 33.3 (−0.13). Net **+2.95**, so rev 19 re-scores to **55.42%**. The core and CLI rise because they have no open task; work found there in future must be added as a task, not as a hand-set discount.
- **This round:** render preflight 62.5 → 65% (RPF-16 PARTIAL; +0.40); deeper sim 13.3 → 20% (PHYS-04a and PHYS-05 DONE; +0.60). **+1.00.**
- **Total: 56.42%.**
- **Remaining P0–P2 effort:** ~**76–127 ideal days**. That is rev 19's 77–129, minus the PHYS-04a, PHYS-05 and RPF-16 parts done (1.5–3), plus GUARD-02R (0.5–1).

**Rev 19 recalibration.**
- **Method change.** The two touched workstreams are now scored with one uniform rule: DONE = 100, PARTIAL = 50, OUT = 0, averaged over tasks. Incremental deltas on earlier, differently-weighted bases had drifted (rev 18's render preflight 34.6% re-scores to 31.6% under this rule).
- **Render preflight** (20 tasks, RPF-12b added): 62.5%, adding +4.46 overall.
- **Deeper sim** (15 tasks): 13.3%, adding +0.65 overall. PHYS-04a is **implemented but counted PARTIAL** (owner rule: a guard is not completion).
- **Total:** **52.47%**.
- **Remaining P0–P2 effort:** ~**77–129 ideal days**. That is rev 18's 87.5–144.5, minus the RPF-04/05/06/09/12/13/14 work (7.5–11.5), the RPF-19 part (0.5–1) and the PHYS-04a and PHYS-05 parts (3–4.5 together), plus RPF-12b (0.5–1).

**Rev 18 recalibration.**
- **Render preflight:** RPF-01/02/03/11/15 DONE and RPF-12 PARTIAL, each DONE worth 1/19 of the workstream. It goes 5.7% → 34.6%, adding +4.63 overall.
- **Deeper sim:** PHYS-04 returns to PARTIAL and gains four OPEN follow-ups, 11 → 15 tasks. Its rev-16 score is re-scaled 8.3% × 11/15 → 6.1%, subtracting 0.64 overall.
- **Total:** **47.36%**.
- **Remaining P0–P2 effort:** ~**87.5–144.5 ideal days**. That is rev 17's 84.5–140.5, plus PHYS-04a–d (7–11.5), minus the RPF work done (4–7.5).

**Rev 17 recalibration.** PHYS-04 and QA-03 move PARTIAL → DONE. Each was scored as a ~46–50% partial; the move adds +4.94 points to Deeper sim (8.3% → 13.2%, +0.44 overall) and +7.14 to QA (45.4% → 52.5%, +0.28 overall). Total **43.36%**. Remaining P0–P2 effort ~**84.5–140.5 ideal days** (rev 16's 88.5–146.5 minus 4–6). Follow-ups recorded, not yet scored: batch-child cache inventory across scenes (after AUTO-05 closes), a structured JSON `scene` field (gate change), a scene-aware acceptance recorder, and the collider-excluded-from-render-layer hazard (folded into RPF-19/PHYS-05).

**Rev 16 recalibration.** COMP-04 DONE adds +0.84. Ten COMP-04 roadmap items were added to the scope. Workstreams that only gained OUTSTANDING tasks were re-scaled (old % × old task count / new task count), which subtracts 1.64. Net: **42.64%**, down from 43.44%. This is scope growth, not lost work. **Remaining P0–P2 effort is now ~88.5–146.5 ideal days**: the earlier 78.5–127.5, minus COMP-04 (4–6), plus the new items (14–25).

**Remaining effort (corrected, reviewer-verified).** The **P0–P2** tasks sum to
**~78.5–127.5 ideal engineering-days** (independently recomputed by the reviewer;
**+17–32** over rev 1's 61.5–95.5, from the rev-2/rev-3 additions: RPF-11..18, PHYS-04
promotion, REP-00 transactional strengthening, OUT-05, ENG-01, UI-04, QA-05/06).
**Planning allowance: ~85–130 ideal engineering-days** (provisionally accepted by the
reviewer), pending detailed per-task estimates, plus owner decisions (scope is settled;
pricing, acceptance remain) and usability testing. Excludes P3 speculative items.

### 8.1 Per-workstream progress roll-up (how each % is derived)

Each workstream % is a task-level roll-up with ONE rule (rev 20; adopted on a relayed reviewer recommendation, owner confirmation pending): DONE = 100%,
PARTIAL = 50%, OUTSTANDING = 0%, a plain average across that workstream's tasks. No
hand adjustments. This is the method behind §8's "Completion" column.

| Workstream | Tasks (DONE / PARTIAL / OUTSTANDING) | Derived % |
|---|---|--:|
| Implemented core | PHYS-01, CACHE-01/02/03 DONE (4/0/0) | 100% |
| Certification | CERT-01..07 all DONE (7/0/0), closed 2026-12-11 on `d232345` | 100% |
| CLI / pipeline core | AUTO-01, OUT-01 DONE (2/0/0) | 100% |
| Render preflight | RPF-01..09/11..16/12b/18/19 DONE, RPF-10 and RPF-17 PARTIAL (18/2/0) | 95.0% |
| Repairs | REP-00..05 all OUT (0/0/6) | 0% |
| Deeper sim | PHYS-05 DONE (rev 20); CACHE-08/09/10 DONE (rev 21); PHYS-04c/d DONE (rev 22); PHYS-04, PHYS-04a (rev 23 correction), CACHE-06 PARTIAL; PHYS-04b, PHYS-02/03, CACHE-04/05/07 OUT (6/3/6) | 50% |
| Reporting | OUT-01/04 DONE, OUT-02/03/05/06/07 OUT (2/0/5) | 28.6% |
| Automation | AUTO-01/02 DONE, AUTO-03/04/06/07, ENG-01 OUT (2/0/5); AUTO-05 (a defect follow-up, implemented rev 16) is not scored | 28.6% |
| UI | UI-01 DONE, UI-02/03 PARTIAL, UI-04 OUT (1/2/1) | 50% |
| Competitive research | COMP-01/02/03/04 DONE, COMP-05 PARTIAL (4/1/0) | 90% |
| QA | QA-01/03 DONE (QA-03 rev 17), QA-02 PARTIAL, QA-04/05/06/07 OUT (2/1/4) | 35.7% |
| Docs / commercial | DOC-01 DONE, DOC-02/05 PARTIAL, DOC-03/04, COMMERCE-01 OUT (1/2/3) | 33.3% |

---

## 9. Innovations beyond competitor parity (each with an acceptance criterion)

Superiority wording is removed where unverified; comparative claims are deferred to
COMP-04 and only kept where a rival states the contrast on its own page.

| ID | Innovation | Why it matters | Acceptance criterion | Prio |
|---|---|---|---|---|
| INNO-01 | Honest "Couldn't verify" as a first-class trust contract | Makes "never a false PASS" the product's own contract (whether rivals match it is a COMP-04 question, not asserted here) | Every check can emit UNKNOWN with reason+next-step; a published "no false PASS" claim backed by the gate | P0 (keep) |
| INNO-02 | Per-frame, required-range cache verification (vs sampled) | **Evidenced by COMP-04:** Cache Guardian's own docs say its disk check samples frames, and no other tool claims per-frame verification. Public copy uses no vendor names | A reproducible demo + test: a missing middle frame FAILs Failsafe and (shown) passes a sampled checker | P0 (keep) |
| INNO-03 | Single-cause, type-sensitive certification harness | A credibility asset rare in add-ons | A written, published bounded threat-model doc + the controlled-negative harness open to inspection (CERT-07) | P1 |
| INNO-04 | Baselined per-frame SHA-256 **change** detection across point/fluid-stage/GN bakes | Detects byte-level **change** since baseline (a change signal, **not** a corruption judgment; whether rivals attempt this is unverified → not claimed) | Byte-change detection test across all three cache families; **DONE for #27 on 5.2.3 locally + verified on the 4-version CI matrix** (coverage qualified by Blender version) | P1 (keep) |
| INNO-05 | Repair with provable rollback (preview→authorize→pre-flight→backup→verify→undo, incl. external files + crash recovery) | Turns detect into safely-fix without betraying read-only trust | REP-00 acceptance met: rollback proven incl. external files + interrupted-repair recovery via fault injection | P1 |
| INNO-06 | Pipeline-native verdict profiles + render-manager recipes | Moves Failsafe from artist tool to studio gate | ≥1 render manager documented + a profile that changes severity gating in CI | P2 |
| INNO-07 | Cross-scene, owner-aware scene cache overview | Fills a real workflow gap (surfacing every cache across scenes) | A single view listing every cache across all scenes with owner + disk size + verdict | P2 |

---

## 10. Recommended execution sequence (revised, rev 3)

Cross-platform CI (QA-03) and the multi-scene scan architecture (PHYS-04) are
**foundations established before expanded checks**, not late phases. Competitor
verification (COMP-04) comes **before** expanded feature development. Every P0–P2 task
is scheduled below.

1. **Close certification (Phase A).** Agree + meet §2.2 on a frozen candidate
   (CERT-06), finish CERT-04, publish the bounded CERT-07 matrix. *Then stop the loop.*
   **DONE 2026-12-11. Certified code SHA: `d232345`. The review loop is stopped; certification reopens only under §2.2.6.**
2. **Verify the competition (Phase B, promoted).** COMP-04 — confirm every feature cell
   and superiority claim first-party, so build priorities and marketing rest on fact.
   **DONE 2026-12-12** (`strategy/COMP04_COMPETITOR_VERIFICATION.md`). New P1 items (CACHE-08/09/10, PHYS-05, RPF-19) join phases 3–4. Run them after PHYS-04, alongside the RPF table stakes.
3. **Foundations (Phase 0).** Stand up **macOS + Linux CI (QA-03)** and the
   **multi-scene/view-layer scan architecture (PHYS-04)** *before* any expanded check,
   so every new check traverses all scenes and lands green cross-platform as it ships.
   QA-03 DONE; PHYS-04 core built (frozen `ddfc1d7`, under review) but **PARTIAL until PHYS-04a–d close** (owner ruling, rev 18). PHYS-04a is P0 and is scheduled ahead of further RPF work; PHYS-04b runs once the AUTO-05 review closes.
4. **Render-preflight table stakes (Phase D core).** *Rev 19: #28–#38 DONE (RPF-01..06/09/11..15; RPF-19 partial). Rev 20: PHYS-04a and PHYS-05 DONE, INV-01/02 closed, RPF-16 partial. Rev 21: CACHE-08/09/10 DONE. Rev 22: RPF-19, PHYS-04c and PHYS-04d DONE. Next: PHYS-04b (waits on the AUTO-05 review), GUARD-02R, RPF-16's device/memory part, then the remaining OUT render items (RPF-07/08/10/12b/17/18).* RPF-01/02/03/04/05/06 +
   RPF-11/12/13/14/15 — cheap, read-only, high-visibility parity; the biggest weighted
   gap, fastest to close.
5. **Reporting + stale/suppress UX (Phase F).** OUT-02 HTML, OUT-03 CSV, OUT-05
   suppressions, ENG-01 stale scans, UI-04 cancellation.
6. **Repairs framework (Phase E).** REP-00 first (preview→authorize→pre-flight→backup→
   verify→rollback incl. external + fault injection), then REP-01/02/03/**04** — strictly
   opt-in, transactional.
7. **Deeper sim + deep preflight (Phases C, D).** PHYS-02/03, CACHE-04, **CACHE-06**;
   RPF-07/08/09/16/18.
8. **Automation + integration (Phase F).** AUTO-03 render-manager, AUTO-04 profiles,
   RPF-10 workflow profiles, RPF-17 isolated test render.
9. **UI polish + usability (Phase G).** UI-02/03, QA-02, QA-05 benchmarks.
10. **Owner acceptance + release (Phases H, I).** QA-04 local matrix, QA-06 upgrade/
    uninstall, DOC-02/03/05, DOC-04 pricing, COMMERCE-01. *(QA-03 cross-platform ran
    throughout from Phase 0.)*

### 10.1 Acceptance milestones (explicit gates)

| Milestone | Definition of done | Covers |
|---|---|---|
| **M1 — Certification closed** — **MET 2026-12-11** (`d232345`) | §2.2 met on a frozen candidate (two independent PASS, zero carried blockers); CERT-04 100%; bounded CERT-07 matrix published | CERT-04/06/07 |
| **M2 — Competition verified** | COMP-04 complete; no unverified ✖ or "we beat X" claim survives in any doc or listing | COMP-04/05 |
| **M3 — Foundations ready** | macOS+Linux CI green; multi-scene/view-layer traversal in place and used by the check core | QA-03, PHYS-04 |
| **M4 — Preflight parity** | RPF-01..06 + RPF-11..15 shipping, green on Win+mac+Linux | RPF table stakes |
| **M5 — Reporting & UX** | HTML + CSV + suppressions + stale-scan + cancellation shipped | OUT-02/03/05, ENG-01, UI-04 |
| **M6 — Repairs GA-safe** | REP-00 rollback proven incl. external files + crash fault injection; REP-01..04 opt-in | REP-00..04 |
| **M7 — Depth** | deeper sim (PHYS-02/03, CACHE-04/06) + deep preflight (RPF-07/08/09/16/18) | Phases C/D |
| **M8 — Release candidate** | automation + UI polish + docs + pricing + owner go/no-go | AUTO-03/04, UI-02/03, QA-02/04/05/06, DOC-*, COMMERCE-01 |

---

## 11. Open owner decisions (scope is settled; these remain)

- **Read-only identity vs repairs:** confirm repairs ship off-by-default and
  transactional (REP-00) so the read-only trust story is preserved.
- **Pricing** (DOC-04) — context $9–14 tier; undecided.
- **Which render managers** first (AUTO-03).
- **Priority** of Dynamic Paint / hair / Alembic / USD (P2/P3; owner may raise).
- **GUARD-01 (rev 23):** should "never run a file's embedded Python; reuse only provably valid session results; otherwise Couldn't verify" be **permanent policy**? Implemented and fail-closed today, but recorded in revs 20–22 as an owner decision in error (it was a relayed reviewer recommendation). PHYS-04a stays PARTIAL until this is decided.
- **SEC-01 timing (rev 23):** *decided by Keith 2026-12-14:* build the fix on top of `ebb820a` (done: `6af944c`, pending independent review). Integration into the development line is still open.
- **Rev-20 working rules (rev 23):** confirm or change keeping GUARD-02 as a safeguard and the single scoring rule (DONE 100 / PARTIAL 50 / OUT 0). Both came from the same relayed recommendation.

*(Scope is expanded and owner-directed — not reopened here.)*

---

*Companion sources: `strategy/FEATURE_MATRIX.md`, `COMPETITOR_CENSUS.md`,
`COMPETITOR_GAP_LIST.md`, `GAMEPLAN.md`, `README.md`,
`research/FLUID_GN_CACHE_NOTES.md` (R17–R54), `certification/CERT07_THREAT_MODEL_MATRIX.md`. No merge, publication, or spending is
authorized by this document.*
