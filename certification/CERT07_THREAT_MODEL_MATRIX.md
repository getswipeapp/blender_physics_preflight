# CERT-07 — Bounded threat-model coverage matrix (certification gate)

> **Certified code SHA:** `d23234548e336ddc06bbaaab7f4ab4bf2caeb44a` (`d232345`, round R54).
> This document was added afterwards in a documentation-only commit; it changes no
> executable code. It satisfies §2.2.3 of `MASTER-WORK-INVENTORY.md` by mapping every
> in-scope class of §2.3 to its mechanism, its named regressions, and the evidence that
> those regressions discriminate. It also lists explicitly what is NOT covered.
> Nothing here authorizes a merge, publication or spend.

## 1. What this matrix claims, and what it does not

**What it claims:** for each enumerated false-verdict class, a named regression exists,
and it passed in the four-version Windows CI run of the certified code. The matrix also
states how strongly it has been shown that each regression **fails on the unfixed
code**.

**What it does not claim:**
- that the product is correct;
- that the list of classes is exhaustive;
- any discrimination evidence beyond what is recorded below.

Where evidence is weaker, it says so.

### Evidence sources
| Source | What it establishes | Who verified it |
|---|---|---|
| **CI run `48808318737`**: commit `75a0ef7`; its tree equals `d232345` except a temporary push trigger | Four Windows versions: 4.2.9, 4.5.9, 5.0.1, 5.2.3. Suite 1087/1087 on each version; the 319 gate self-check labels are identical on all four. Installed acceptance on 5.2.3: 138/138. | **Builder:** read the log content line by line. **Independent review #2:** verified the tree equivalence (87 files), all four artifact SHA-256 digests, and re-ran the frozen gate on the extracted logs (PASS). This independently establishes that each log certifies as a whole; it is not an independent per-test re-execution. |
| **Local Blender 5.2.3**: suite 1087/0 and isolated install + acceptance 138/138 | The same results on macOS | **Builder only** |
| **Round notes**, `research/FLUID_GN_CACHE_NOTES.md` | For each round: the defect, the reproduction before the fix, the fix, and any discrimination run | **Builder-recorded.** Earlier rounds were reviewed at their own candidates; these notes have not been re-audited here. |
| **Independent reviews #1 and #2** of `d232345` (2026-12-11) | Source review against the three handoff claims. Review #2 also probed 984 single-field mutations: 981 were rejected, and the 3 accepted ones changed nothing. It ran 11 targeted tests and the declaration audit. | **Independent** (see §6 for the limits on that independence) |

### Discrimination evidence levels (does the regression fail on the unfixed code?)
- **D1, reverse-run recorded.** The fix was neutralized or reverted, and exactly the new regressions failed; with the fix restored, all of them passed. The builder ran this and recorded it in the round notes. **D1+CI** means the CI run also confirmed the unfixed behaviour at runtime.
- **D2, pre-fix reproduction recorded.** The round notes record the defect reproduced on the pre-fix code (a real Blender run and/or a crafted log or report), and the regression encodes that reproducer. No separate reverse-run is recorded. **"Fails on the unfixed code" is asserted by the builder, not verified by a reverse-run.**
- **P, process or architecture control.** No code regression applies. The control is verified by inspecting the commit and its structure.

## 2. Matrix (in-scope classes, §2.3)

The suite counts are the gate self-check labels tagged with the class's rounds, identical on all four versions. The acceptance counts come from the 5.2.3 installed acceptance run. A regression tagged with several rounds is counted under each class it serves. Every class includes honest-input controls that must **certify**; these guard against false negatives. The full list of named regressions is in the Appendix.

| # | Class: the false verdict prevented | Rounds | Mechanism, at `d232345` | Named regressions: suite / acceptance (example) | Discrimination | Status |
|---|---|---|---|---|---|---|
| 1 | **Exit-code trust.** A crashed child or suite exiting 0. A declared exit code that is inexact (`2.9`, bool, numeric string), or null where it should be absent. | R17, R20, R21, R48-4, R49-3 | `gate_check._exit_decl`, `evaluate_log`, `valid_cli_report`. The acceptance sidecar reader. | 35 / 6. *"R48-4: a declared exit code 2.9 (coerces to 2) is REJECTED"*; *"CLI child that writes a valid report+code=0 then CRASHES is REJECTED (R21-1)"* | R49-3: **D1** (each probe certifies on the R48 gate module and is rejected by R49). R17: **D2** (a real pre-fix 4.2.9 crash log). R20, R21, R48-4: **D2**. | Covered |
| 2 | **Completion sentinel** absent, inconsistent or self-reported not-ok. Also: trailing junk; a malformed or contradictory second record; a record opened by invisible or Unicode whitespace; locale mojibake; invalid UTF-8; the capture pipeline replacing bytes. | R17–R19, R47-1, R48-2, R51-2, R53-1/2, R54-1 | `_classify_records`, `_OPENER_PREFIX`, `_sentinel_re`, `read_log_strict`, `utf8_stdio`, `tests/capture_raw.py`. All workflow capture sites. | 45 / 6. *"R51-2: honest log + a zero-width space-prefixed contradictory SUITE_DONE is REJECTED"*; *"R54: a REAL Blender producer captured raw … ONE invalid UTF-8 byte REJECTED"* | R51-2: **D1**. R53-1: **D1**. R54-1: **D1+CI**, on all four versions: the old PowerShell pipeline certified a laundered byte, and the raw capture rejects it. R53-2 is a positive round-trip check and **cannot discriminate on a UTF-8 host**. R17–R19, R47-1, R48-2: **D2**. | Covered |
| 3 | **Summary line.** A summary that disagrees with the sentinel, records a failure, carries a narrated prefix, has a mismatched version or record type, is a malformed or duplicate summary, or hides a record after a line separator (`\v`, `\f`, U+2028, lone `\r`). | R45-1, R46-2, R47-2, R48-1, R49-1 | The same record classifier as class 2, using `_SUMMARY_OPENERS` and `_SENTINEL_SUMMARY_KIND`. | 20 / 0, in the suite layer; acceptance logs pass through the same classifier. *"R45-1: a log whose summary (1 failed) disagrees with a forged sentinel (0 failed) is REJECTED"* | R49-1: **D1** (R48 module swap). R45-1, R46-2, R47-2, R48-1: **D2**. | Covered |
| 4 | **Completion marker** satisfied by a substring or negation, a contradictory suffix, a malformed marker line beside a genuine one, or a duplicate. | R45-2, R46-1, R50-1 | `require_marker`, through `_classify_records`. | 11 / 0. *"R45-2: a negation line 'NOT \<marker\>' does NOT satisfy require_marker"*. The real batch-proof marker is also checked in CI. | **D2** for all three. | Covered |
| 5 | **Crash or measurement-mode signatures** in an otherwise passing log | R17, R19 | `evaluate_log` signature scan | 8 / 0. *"a crash signature overrides a passing sentinel"*; *"R19-1: a measurement marker voids an otherwise-good sentinel"* | **D2** (R17: a real pre-fix crash log) | Covered |
| 6 | **Report validity.** The report must parse, be a dict, carry the tool marker, have exactly 27 checks, include a summary, and contain no internal error, no duplicate JSON keys, no NaN or Infinity, and no overflow to non-finite. The top-level error key must be absent. | R22, R44-3, R45-3, R46-3, R47-3 | `valid_cli_report`, `_loads_strict`, `_no_dupe_pairs`, `_reject_nonfinite`, `_finite_float` | 22 / 4. *"R47-3"* overflow: `1e309` is rejected. *"CLI scan where a check RAISED (internal error) is REJECTED (R22)"* | **D2** | Covered |
| 7 | **Executed-check proof.** An all-N/A report, a forged summary, or a required check that never executed. | R21, R22 | `valid_cli_report` (`min_executed`, the required-id set) | 13 / 5. *"R22-1: a 1-of-27 partial scan is REJECTED against the required set"* | **D2**. The suite also records *"min_executed alone still accepts 1-of-27 (why the SET is needed)"*, which shows the weaker rule is not enough. | Covered |
| 8 | **Invocation and evidence envelope.** Every registered check must be invoked. IDs must be real ints, with no bool, float or string impersonation. The raw container must be an array. The envelope schema must equal 1. A supplied optional container must not be null or wrong-typed. Key sets are closed (report, check, envelope, provenance, meta). The envelope must be complete and consistent, and serve as the single evidence source. | R23, R24, R40, R41, R46-5, R47-6, R49-3, R51-1, R52-1 | `valid_invocations`, `valid_cli_scan`, `_container_decl`, `_REPORT_KEYS`, `_CHECK_KEYS`, `_ENVELOPE_KEYS`, `_PROVENANCE_KEYS`, `_META_KEYS`, `_typed_equal`, `valid_cli_scan_envelope`. The acceptance `_certify` path. | 46 / 20 (the R49-3 regressions are counted under class 1). *"CLI child that INVOKED only {1,7,8,26} is REJECTED … (R24-1)"*; *"R52-1"* envelope inconsistency is rejected. | R49-3, R51-1, R52-1: **D1**. R40 and R41: **D2**, with real Blender 5.2.3 reproductions before the fix. R23, R24, R46-5, R47-6: **D2**. | Covered |
| 9 | **Findings match.** Findings must be exact, preserving types and nulls, with the correct schema and shape, the correct container type, and verdicts that agree with the findings. | R24–R26, R42-1, R43-1, R44-4 | `valid_cli_scan`, `_norm_findings`, `_finding_cell`, `_derived_status`, `_derived_overall` | 24 / 12 | **D2** | Covered |
| 10 | **Evidence and meta ID keys** must be canonical, and the registry key set must match exactly (no aliasing such as `"01"` for `"1"`, no bool keys) | R42-2, R43-2 | `_canonical_int_id`, `valid_cli_scan` | 9 / 4. *"findings-evidence key '1' aliased to '01' is REJECTED for R42-2"* | **D2** | Covered |
| 11 | **Metadata and display truthfulness.** No reassuring display for a non-PASS check; strings must be strings. | R27-1, R44-5 | `valid_cli_scan` (meta and display checks) | 9 / 2. *"a reassuring display for a non-PASS check is REJECTED (R27-1, controlled)"* | **D2** | Covered |
| 12 | **Provenance** must be present and identify the file itself, not just its basename; a missing file cannot establish identity | R28, R29-1, R30-2 | `_same_file`, `valid_cli_scan` provenance | 13 / 12 | **D2** | Covered |
| 13 | **Cache honesty.** Verified versus unmeasured; false zeros; contradictions; error-key presence; malformed items; inventory anchored to the child's evidence; size and reclaimable-space measurement. | R29-2, R30-1, R31–R39, R42-3, R43-3 | `_norm_cache`, `valid_cli_scan` cache block, the production sizer | 56 / 38 | R39: a vacuous-pass guard was added (a crashed child must not satisfy a negative). R33: a discriminating forced-failure regression is recorded. Otherwise **D2**, with real Blender reproductions before the fix for R38 and R39. | Covered |
| 14 | **Test-methodology soundness.** Each negative is single-cause, with a non-empty exact declared leaf set that is stated independently. The reversion restores the state exactly. Cache tampers are minimal merges. The diff is type-aware and uses typed path tuples. Declarations are structured and carry values. Snapshots are immutable and never exposed. | R42-4, R43-4, R44-2, R45-4, R46-4, R46-6, R47-4, R47-5, R48-3, R49-2, R50-2 | `tests/mutation_decl.py` (`P`, `K`, `I`, `Mutation`, `verify`, `diff_paths`). `_ctl`, `_ctl_report`, `_ctl_env` and the cache helpers. `tests/audit_declarations.py`. | 34 / 15. *"R42-4: a clean single-mutation negative … is DISTINGUISHED from a double-defect one"* | These are methodology self-tests: each runs the safe and unsafe variant side by side in the same run. R49-2's discriminator is internal: the path set matches, but `verify` fails on the value. R50-2: **D2**. The declaration audit is **syntactic coverage only**, as its docstring says. | Covered (limit noted) |
| 15 | **Reviewability.** The candidate commit describes itself: code, regressions and docs are in one commit. | R48-5 | One candidate commit per round. CI runs from a temporary branch whose tree equals the candidate except the trigger. | — | **P.** Review #2 verified this for `d232345` by diffing `75a0ef7` against `d232345`. | Covered |
| 16 | **Consolidated validation architecture.** One record classifier, one optional-declaration classifier, and one mutation-declaration module. | R49 | `_classify_records`, `_exit_decl`/`_container_decl`, `tests/mutation_decl.py` | Exercised through classes 2–4, 8 and 14 | **P** (verified by source review) | Covered |

Seven untagged baseline gate self-checks (R17 era) also support classes 1, 2, 3 and 5: absent sentinel, crash override, recorded failure, count mismatch, floor, nonzero exit, missing summary line. So do 27 untagged acceptance checks, which cover product, installed-extension and cache-binding behaviour. See the Appendix.

### Invalid-mutation guarantee (§2.2.4)
- **In the test layers:** every report, evidence and cache tamper negative in both layers is controlled: single-cause, declared, and exactly reverted (CERT-04).
- **Independent evidence (review #2):** 984 single-field mutations of a certifying 27-check report/evidence pair were probed. 981 invalid mutations were rejected; the 3 accepted cases left the value unchanged, so none was a false PASS.
- **Scope:** the guarantee covers **single-field** mutations only (see §3).

## 3. Explicitly NOT covered (out of scope, stated, not claimed closed)
1. A compromised build toolchain, or tampered installed add-on bytes.
2. A malicious or modified Blender binary.
3. Collusion that rewrites **both** the gate and the evidence in the same commit. Only independent review mitigates this, not the gate.
4. The OS or filesystem lying about file identity beyond what `_same_file` checks.
5. GPU or driver nondeterminism in real bakes.
6. **Multi-field coordinated tampering.** The §2.2.4 guarantee covers single-field invalid mutations; a set of several consistent forged fields is not claimed rejected.
7. **Legitimately different but internally consistent values.** These certify by design; the gate rejects inconsistency, not difference.
8. **Product-side encoding.** At closure, `failsafe/batch.py` decoded worker stdout with the interpreter codec (`text=True`). This was a product follow-up outside the certification gate. *Update (2026-12-12): fixed as AUTO-05; see §7.*
9. **Product correctness of the 27 checks.** This is covered by the product regressions (R10–R16 and others), not by this matrix.

## 4. Known limits of the evidence in this matrix
- **D2 classes.** For classes 3–13, and for parts of classes 1, 2 and 14, "fails on the unfixed code" rests on pre-fix reproductions the builder recorded. No reverse-run is recorded for them. This document does not upgrade those to verified.
- **R53-2.** The UTF-8 round-trip check cannot discriminate on a UTF-8 host. It is a positive end-to-end check only.
- **How regressions were mapped to classes.** The builder mapped them from round tags in the CI log labels. A regression serving several classes appears more than once, so the counts are not a partition.
- **Blender runs.** No reviewer has started a Blender run themselves. All Blender executions were in GitHub Actions or the builder's local runs.
- **The declaration audit** (`tests/audit_declarations.py`) checks call sites syntactically. The runtime `verify` is the stronger guarantee.

## 5. Certification closure record
- **§2.2.1:** two independent PASS verdicts on the same SHA `d232345`, both dated 2026-12-11, with zero blockers carried between them.
- **§2.2.2:** CERT-04 is complete.
- **§2.2.3:** this matrix.
- **§2.2.4:** see "Invalid-mutation guarantee" above.
- **§2.2.5:** CI `48808318737` plus the local installed acceptance run, with log content verified.
- **§2.2.6 (reopen rule):** any later change to certification-relevant code reopens certification.
- **Approvals:** the owner approved the criterion (§2.2) and the closure. The certified code SHA remains `d232345`, and documentation-only commits after it change no executable code.

## 6. Review independence (recorded as is)
- **Review #1:** an independent ChatGPT source review, PASS. It did not verify Windows or Blender execution, the CI artifact contents, or the tree equivalence.
- **Review #2:** a separate ChatGPT chat, given only a handoff that did not disclose review #1. PASS. It verified by execution the tree equivalence, the artifact digests, the gate re-runs, the audit, 984 mutation probes and 11 targeted tests. It ran no Blender itself and did not audit review #1.
- **Shared system:** both reviews came from the same reviewing system. They ran in separate sessions, and the second was not anchored on the first.

---

## 7. Post-closure changes (§2.2.6 reopen scope)

| Date | Change | Files | What it reopens | What it does not touch |
|---|---|---|---|---|
| 2026-12-12 | **AUTO-05:** batch worker output decoded as UTF-8; result payload validated ASCII-only and as a JSON object | `failsafe/batch.py`; tests in `tests/run_tests.py` (batch_isolation_tests +10) and `tests/locale_cli.py`; Part 3 of `certification/render_proof/real_batch_proof.py` | The isolated-batch area: its product code and the real multi-process proof that feeds the class-4 marker gate. A scoped independent review is required. | The gate (`tests/gate_check.py`), the capture wrapper, the workflow and acceptance are byte-identical to `d232345`. Classes 1–16 keep their recorded evidence; the class-4 marker logic is unchanged and only its input proof gained a part. |
| 2026-12-13 | **PHYS-04:** whole-file scan — every scene and render view layer; render-time check covers background-set and compositor source scenes | `failsafe/engine.py`, `report.py`, `cli.py`, `handlers.py`, `operators.py`, `cache_inspect.py`, `checks_setup.py`; tests in `tests/run_tests.py` (`multi_scene_tests` +25); new `.github/workflows/crossplatform-ci.yml` (QA-03) | The scan driver and report path. Single-scene output is unchanged and the JSON key sets are unchanged (a regression guards them). A multi-scene CLI scan is not certifiable yet: the acceptance recorder stores unprefixed, last-scene-only evidence, so the gate would reject it (fail-closed, by construction, untested). | `tests/gate_check.py`, `tests/capture_raw.py`, `tests/locale_cli.py`, `certification/ci/win_acceptance.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. Classes 1–16 keep their recorded evidence; acceptance (single-scene fixtures) re-run on Windows, macOS and Linux. |
| 2026-12-13 | **Render Readiness #28–#32 and the PHYS-04a guard:** five new checks; the declared complete-report check count goes from 27 to 32 | `failsafe/checks_render.py` (new), `engine.py`, `handlers.py`, `util.py`, `report.py`, `ui.py`, `help_text.py`; `tests/gate_check.py` (`REGISTERED_CHECKS = 32`); `tests/run_tests.py` (+52; the gate self-tests pin their 27-check fixture); `certification/ci/win_acceptance.py` (32 literals, render-ready fixture, out-of-registry key = first id past the registry); `certification/render_proof/real_batch_proof.py` (render-ready good fixture) | The gate's complete-report count, and the acceptance and real-proof fixtures. Independent review is required on the next frozen candidate. | `tests/capture_raw.py`, `tests/locale_cli.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. Every gate *rule* is unchanged; only the declared count moved, and the self-test fixture keeps exercising every rule against 27. |
| 2026-12-13 | **PHYS-04a exact evaluation and checks #33–#38:** an isolated `--factory-startup` Blender evaluates non-open scenes from a temp snapshot; output, compositor, disk, viewport/render and physics-vs-render checks; the declared complete-report count goes from 32 to 38 | `failsafe/scene_eval.py` (new), `engine.py`, `handlers.py`, `checks_render.py`, `help_text.py`, `__init__.py`; `tests/gate_check.py` (`REGISTERED_CHECKS = 38`); `tests/run_tests.py` (+56); `certification/ci/win_acceptance.py` (38 literals) | The scan path (a new subprocess boundary whose result is parsed as ASCII-only JSON, the same rule as AUTO-05) and the gate's declared count. Independent review is required on the next frozen candidate. **New attack surface for review:** the child process runs with auto-exec **off** (a tripwire guards this); the snapshot is written to an OS temp folder and deleted. | `tests/capture_raw.py`, `tests/locale_cli.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. Every gate *rule* is unchanged. |
| 2026-12-13 | **GUARD-01 security restriction (recorded as an owner decision in error; corrected rev 23: a relayed reviewer recommendation, owner approval pending) and trusted session results:** the isolated Blender no longer OPENS the snapshot (opening ran Python driver expressions through Blender's "secure" evaluator, even with auto-run off); it appends it into an empty session and switches every Python driver off. A Python-driver result already computed by the user's own session may be reused only when provably valid (expression parsed, never evaluated; inputs re-read and compared). INV-01/INV-02 resolved | `failsafe/scene_eval.py`, `checks_cache.py` (#18 message), `checks_render.py` (#37); `tests/run_tests.py` (+29) | The scan path's subprocess boundary and payload (now carries the snapshot path, reused values and input probes; the result is still parsed as ASCII-only JSON). **For review:** no embedded Python can execute in the child (policy regression `POLICY GUARD-01`); a reused value can't stand unless every input matches; UNKNOWN is never PASS | The gate and its declared count (38) are unchanged; `tests/capture_raw.py`, `tests/locale_cli.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. |
| 2026-12-13 | **CACHE-09/10 upload manifest and job-copy verification:** new CLI modes `--manifest OUT [--frames S-E]` and `--verify-manifest M [--root R]`; a stdlib-only verifier (`python3 manifest.py verify`); #28's path enumeration shared | `failsafe/manifest.py` (new), `cli.py` (argument parsing and a new mode branch), `checks_render.py` (`external_paths`, no rule change); `tests/run_tests.py` (+27) | The CLI argument parser and a new exit-code path (0/1/2/3, same meanings). **For review:** the only file written is the manifest the user names (atomic replace); the verifier reads a zip or folder the user names and never extracts; an incomplete manifest never verifies clean; zip entries are looked up by name, so no path built from zip contents is opened on disk | The gate, its declared count (38) and the scan report schema are unchanged; manifest modes don't produce a scan report and are not gate-certified output. `tests/capture_raw.py`, `tests/locale_cli.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. |
| 2026-12-13 | **PHYS-04d report schema 2 and PHYS-04c scene-aware certification:** the JSON report gains `scan_scope` and per-finding `scene`/`scenes`; the acceptance evidence envelope gains a per-scene record (schema 2); the gate validates both and binds them | `failsafe/report.py`, `engine.py` (`Result.scenes`); `tests/gate_check.py` (schema-1/2 closed key sets, `_v2_problems`, `_scene_evidence`, `_merge_scene_rows`, `report_schema`/`scene_evidence` pins); `certification/ci/win_acceptance.py` (scene-aware recorder, multi-scene certification and tamper cases; 138 → 144); `tests/run_tests.py` | **The gate and the acceptance harness: a certification change requiring independent review.** For review: (1) one-scene scans keep every existing flat proof unchanged; (2) a multi-scene scan is certified only when every scene ran every check exactly once AND the report's findings and scene fields equal the gate's own recomputation of the engine merge; (3) the schema-1 path is reachable only outside certification (the run pins schema 2 for both report and evidence); (4) the declared check count (38) is unchanged | `tests/capture_raw.py`, `tests/locale_cli.py`, `windows-cert.yml` and `failsafe/batch.py` are unchanged. |
| 2026-12-13 | **GUARD-02R, reliability of the isolated evaluation (development branch, not in a frozen candidate):** the finding names the failure cause; the timeout scales with the snapshot (120 s + 0.25 s/MB, cap 900 s); a session past 4096 MB is never copied or evaluated; a crash, a failure to start or a missing result is retried once, a timeout never. **SEC-01 tripwire** for the batch worker's missing `-Y` | `failsafe/scene_eval.py`; `tests/run_tests.py` (`guard02r_tests` +13, `followup_tripwire_tests` +1) | The scan path's subprocess boundary: one retry means at most two isolated runs per scan; the argv, flags and the strict ASCII-JSON parse are unchanged. **For review:** a retry can't turn a failure into a PASS except through a complete, strictly parsed result; UNKNOWN is never PASS | The gate, acceptance, `capture_raw.py`, `locale_cli.py`, both workflows and `failsafe/batch.py` are unchanged. |
| 2026-12-13 | **RPF-16 device part (development branch):** #37 adds a WARNING when Cycles is set to GPU but this machine's Cycles preferences enable no GPU device (Cycles then renders on the CPU silently) | `failsafe/checks_render.py` (`gpu_request_falls_back`); `tests/run_tests.py` (`render_device_tests` +7) | Read-only claim: reads stored add-on preferences only; never calls `has_active_device`/`refresh_devices`, which rewrite the device list (regression compares the preferences before and after). Never a FAIL: a real render proves the frame still renders | Check count (38), gate, acceptance and both workflows unchanged. |
| 2026-12-14 | **RPF-07, check #39 (development branch):** nodes from an add-on that isn't installed. FAIL when one feeds a render output; otherwise WARNING. The declared complete-report count goes from 38 to 39 | `failsafe/checks_render.py` (#39), `help_text.py`, `__init__.py`; `tests/gate_check.py` (`REGISTERED_CHECKS = 39`); `certification/ci/win_acceptance.py` (39 literals); `tests/run_tests.py` (`rpf07_addon_tests` +24); `tests/rpf07_child.py` (new, test-only) | The gate's declared count. Independent review is required on the next frozen candidate. Read-only check: it reads node trees only. The test helper registers a stand-in add-on only in child Blenders it starts itself, writing to a temp folder | Every gate *rule* is unchanged. `tests/capture_raw.py`, `tests/locale_cli.py`, both workflows and `failsafe/batch.py` are unchanged. |
| 2026-12-14 | **RPF-08, check #40 (development branch):** material health. A material with no connected output renders black: FAIL. Invalid links, faces on empty slots, and a colour image into a data input: WARNING. The declared complete-report count goes from 39 to 40 | `failsafe/checks_render.py` (#40), `help_text.py`, `__init__.py`; `tests/gate_check.py` (`REGISTERED_CHECKS = 40`); `certification/ci/win_acceptance.py` (40 literals); `tests/run_tests.py` (`rpf08_material_tests` +18) | The gate's declared count. Independent review is required on the next frozen candidate. Read-only check (reads node trees and polygon material indices) | Every gate *rule* is unchanged. `tests/capture_raw.py`, `tests/locale_cli.py`, both workflows and `failsafe/batch.py` are unchanged. |
| 2026-12-14 | **Rev 28, check #39 per kind of node (development branch):** the per-version table is looked up separately for add-on group nodes and plain Python nodes. The kind is told apart after reload via `bpy.data.user_map`. A plain node is Couldn't verify outside 5.2. #40 gains tripwires for its world/light gap (RPF-08a). No count change | `failsafe/checks_render.py` (#39), `help_text.py`; `tests/rpf07_child.py` (+6 scenarios, test-only); `tests/run_tests.py` (`rpf07_addon_tests` 24 → 37, `rpf08_material_tests` 18 → 21) | Read-only: `user_map` reads ID references only. A false FAIL (plain node in Cycles) becomes a WARNING, and unmeasured kinds become Couldn't verify, never PASS. Independent review is required on the next frozen candidate | `REGISTERED_CHECKS` and acceptance literals unchanged (40). Gate rules, workflows and `failsafe/batch.py` unchanged. |
| 2026-12-15 | **Rev 29, #40 judges worlds, lights, the output each engine uses, and images whose colour space the active OCIO config lacks; #39 ambiguity → Couldn't verify (development branch).** Output choice follows Blender's measured rule (`render_output`). #39 accounts for every node group's users (`group_references`); anything unexplained is Couldn't verify | `failsafe/checks_render.py` (#39, #40), `help_text.py`; `tests/rpf08_child.py` (new, test-only; its OCIO mode sets the `OCIO` env var only in child processes); `tests/rpf07_child.py` (+4 scenarios); `tests/run_tests.py` (`rpf07_addon_tests` 37 → 45, `rpf08_material_tests` 21 → 22, new `rpf08_output_tests` 46 and `rpf08_ocio_tests` 6) | Read-only: reads ID references, ID properties, driver targets and colour-space names. One false PASS (an EEVEE-only output in Cycles) is now a FAIL. Two #39 misjudgements now give a WARNING or Couldn't verify. Independent review is required on the next frozen candidate | `REGISTERED_CHECKS` and acceptance literals unchanged (40). Gate rules, workflows and `failsafe/batch.py` unchanged. |
| 2026-12-15 | **Rev 30, new checks #41 "The scene fits in memory" (RPF-16 memory part) and #42 "Render geometry and workload are as expected" (RPF-18), and #40's muted-output rule by version and engine (development branch).** #42 counts render-level subdivision faces exactly and gives an advisory WARNING for geometry far heavier than the viewport's; it never FAILs. #41 computes a lower bound (image textures at stored size, plus base geometry). Above physical RAM → WARNING, never a FAIL. GPU memory isn't read, so a GPU render above 2 GB is Couldn't verify | `failsafe/checks_render.py` (#40, #41), `help_text.py`, `failsafe/__init__.py`; `tests/gate_check.py` (`REGISTERED_CHECKS` 40 → 42); `certification/ci/win_acceptance.py` (literals 42); `tests/rpf16_child.py` (new, test-only); `tests/fixtures/rpf08_muted/` (six .blend files saved by Blender 4.2.9/4.5.9, test-only, provenance recorded); `tests/run_tests.py` (`memory_floor_tests` 21, `workload_tests` 9, `rpf08_muted_tests` 12) | Read-only. #41 **never loads an image**: it reads file headers (PNG, JPEG, EXR) or images already in memory, because loading one through Blender assigns a colour space and was measured to change the render. A guard row pins this. It reads physical RAM via `sysconf` or `GlobalMemoryStatusEx`. It never enumerates GPU devices. Fixtures are opened only from copies in a temp dir. Independent review is required on the next frozen candidate | **`REGISTERED_CHECKS` 40 → 42 and acceptance literals 42: a certification-layer change.** Gate rules otherwise unchanged; workflows and `failsafe/batch.py` unchanged. |
| 2026-12-15 | **Rev 30, RPF-17 opt-in test render and RPF-10 workflow profiles (development branch).** **The test render is the first feature that starts a child Blender from the add-on.** It is opt-in only (a button; a test proves a scan starts no process). It writes the session's scenes with `bpy.data.libraries.write` into a throwaway temp folder (never a save) and renders one frame there. Profiles re-gate results and never lower a verdict | `failsafe/test_render.py`, `failsafe/profiles.py` (new); `failsafe/operators.py` (test-render operator, workflow property; scan applies the profile); `failsafe/ui.py`; `failsafe/handlers.py` (render-time check applies the profile); `failsafe/cli.py` (`--profile`, refused with `--batch`); `failsafe/blender_manifest.toml` (`files` permission text now names the test render's temp files); `tests/rpf17_child.py` (new, test-only); `tests/run_tests.py` (`test_render_tests` 14, `profiles_tests` 11) | Test render: the user's .blend is never opened or written by the child, and the project folder is proved byte-identical. Not isolated (stated): Python the file runs, and add-ons that write their own files, run as in any render, subject to Blender's auto-run setting. Profiles: exhaustive test that no profile lowers a verdict. Independent review is required on the next frozen candidate | Gate rules, workflows and `failsafe/batch.py` unchanged. JSON schema unchanged (the profile shows only in the messages it changes). CLI exit codes unchanged in meaning; `--profile` is a new option. |
| 2026-12-15 | **Rev 31, P0 fixes (development branch).** The PHYS-04a snapshot wrote to the project on 5.2.3; RPF-17's `libraries.write` crashed 5.2.3; the test render ran the file's Python; a profile hid render blockers at F12. The snapshot paths now fail closed where a save would touch unbaked caches. The test render uses the save-copy and `-Y`. Profiles apply only escalations at render time | `failsafe/scene_eval.py` (`SAVE_COPY_SAFE`, `unbaked_disk_caches`, guard before `write_snapshot`); `failsafe/test_render.py` (save-copy instead of `libraries.write`, `-Y`, `scripts_blocked`); `failsafe/profiles.py` (`at_render`); `failsafe/handlers.py`; `tests/audit_child.py` (new, test-only); `tests/rpf17_child.py`; `tests/run_tests.py` (`project_write_audit_tests` 16, `test_render_tests` 21, `profiles_tests` 12) | **Certification-relevant: `scene_eval.py` is the GUARD-01 isolated-evaluation module.** The change only adds a fail-closed exit before the snapshot. The child's argv (`--factory-startup`, auto-run off) is unchanged. SEC-01: the test render now matches the boundary (`-Y`). Open: AUDIT-01, batch scans trigger Blender's open-time cache reset (`batch.py` frozen) | Gate rules, workflows, `batch.py` and `REGISTERED_CHECKS` unchanged. |

The rows of §2 above are a record of `d232345` and are not edited after closure.

## Appendix — every named regression, by class

These are the PASS labels from the CI `48808318737` logs: suite labels from `run_win_5.2.3.log`, identical on all four versions, and acceptance labels from `win_acceptance_5.2.3.log`. Labels are truncated at 220 characters.

### Class 1

- suite · `unit: gate_check: a genuine complete all-pass run is ACCEPTED (R17) -> accepted`
- suite · `unit: gate_check: a crash that exits 0 is REJECTED for the crash signature (R17 core bug) -> rejected`
- suite · `unit: gate_check R20-1: a complete exit-0 27-check CLI report is ACCEPTED -> accepted`
- suite · `unit: gate_check R20-1: a valid report with a nonzero exit is REJECTED for the exit code -> rejected`
- suite · `unit: gate_check R20-1: an exit-0 child with EMPTY output is REJECTED for the empty report -> rejected`
- suite · `unit: gate_check R20-1: an exit-0 child printing a TRACEBACK is REJECTED for the crash signature -> rejected`
- suite · `unit: gate_check R20-1: an exit-0 'Failsafe internal error' is REJECTED for the internal error -> rejected`
- suite · `unit: gate_check R20-1: MALFORMED JSON output is REJECTED for invalid JSON -> rejected`
- suite · `unit: gate_check R20-1: an INCOMPLETE 26-check report is REJECTED for the count -> rejected`
- suite · `unit: gate_check R20-1: a report with NO summary is REJECTED for the missing summary -> rejected`
- suite · `unit: gate_check R21-2: an all-N/A (zero-executed) 27-check report is REJECTED for R21-2 -> rejected`
- suite · `unit: gate_check R21-2: a report with one executed check is ACCEPTED -> accepted`
- suite · `unit: gate_check R21-2: a summary disagreeing with the checks array is REJECTED for R21-2 -> rejected`
- suite · `unit: gate_check R21-1: a child-declared code disagreeing with the real exit is REJECTED for R21-1 -> rejected`
- suite · `unit: gate_check R21-1: a traceback on the child's stderr (clean report) is REJECTED for the crash signature -> rejected`
- suite · `unit: gate_check R21-1: an executed scan with a matching nonzero verdict is ACCEPTED -> accepted`
- suite · `unit: gate_check R48-4: a declared exit code 2.9 (coerces to 2) is REJECTED (exact integer required) -> rejected`
- suite · `unit: gate_check R48-4: a declared exit code True is REJECTED (bool is not an integer code) -> rejected`
- suite · `unit: gate_check R48-4: a declared exit code equal to the real exit (int 2) is ACCEPTED -> accepted`
- suite · `unit: gate_check R49-3: an explicitly supplied null declared exit code is REJECTED -> rejected`
- suite · `unit: gate_check R49-3: an OMITTED declared exit code is absent and ACCEPTED -> accepted`
- suite · `unit: gate_check R49-3: explicit ABSENT for the declared exit code is ACCEPTED (same as omitting it) -> accepted`
- suite · `unit: gate_check R49-3: a numeric-STRING declared exit code '2' is REJECTED (no coercion) -> rejected`
- suite · `unit: gate_check R49-3: a numeric-STRING real return code '2' is REJECTED (no int() coercion) -> rejected`
- suite · `unit: gate_check R49-3: evaluate_log with an explicitly null exit code is REJECTED -> rejected`
- suite · `unit: gate_check R49-3: evaluate_log with the exit code OMITTED is ACCEPTED (absent) -> accepted`
- suite · `unit: gate_check R49-3: evaluate_log with a bool exit code False is REJECTED (not an int) -> rejected`
- suite · `unit: gate_check R49-3: require_marker with an explicitly null exit code is REJECTED -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with an explicitly null report_meta is REJECTED (malformed, not absent) -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with an explicitly null provenance is REJECTED (malformed, not absent) -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with an explicitly null cache_evidence is REJECTED (malformed, not absent) -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with an explicitly null evidence_schema is REJECTED (malformed, not absent) -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with those optional declarations OMITTED is ACCEPTED (absent) -> accepted`
- suite · `unit: gate_check R49-3: valid_cli_scan with null REQUIRED findings evidence is REJECTED -> rejected`
- suite · `unit: gate_check R49-3: valid_cli_scan with a non-object provenance (string) is REJECTED, not crashed on -> rejected`
- acceptance · `R49-3: the exit-code sidecar reader returns ABSENT for no file, the int for the canonical form, and every garbled form is REJECTED by the gate (never silently treated as absent)`
- acceptance · `R49-3: on the genuine report, an explicitly NULL declared exit code is REJECTED while an ABSENT one is accepted`
- acceptance · `R49-3: an evidence envelope whose provenance is an explicit null is REJECTED as malformed (R49-3), not read as absent`
- acceptance · `CLI child that exits 0 with no report is REJECTED by the gate for the empty report (R20-1)`
- acceptance · `CLI child that writes a valid report+code=0 then CRASHES is REJECTED on the crash signature / real exit (R21-1)`
- acceptance · `CLI zero-result scan (run_all->[]) is an all-N/A report, REJECTED for R21-2`

### Class 2

- suite · `unit: gate_check: a genuine complete all-pass run is ACCEPTED (R17) -> accepted`
- suite · `unit: gate_check: a crash that exits 0 is REJECTED for the crash signature (R17 core bug) -> rejected`
- suite · `unit: gate_check R18-1: a run matching its declared inventory is ACCEPTED -> accepted`
- suite · `unit: gate_check R18-1: fewer tests than declared (745 vs 754) is REJECTED for the inventory mismatch -> rejected`
- suite · `unit: gate_check R18-2: matching --version is ACCEPTED -> accepted`
- suite · `unit: gate_check R18-2: a slot running the wrong Blender version is REJECTED for the version mismatch -> rejected`
- suite · `unit: gate_check R18-3: a proof printing its success marker is ACCEPTED -> accepted`
- suite · `unit: gate_check R18-3: a proof that crashes then exits 0 is REJECTED for the crash signature -> rejected`
- suite · `unit: gate_check R18-3: a proof printing its FAILED marker is REJECTED for the forbidden marker -> rejected`
- suite · `unit: gate_check R18-3: a proof with its marker but nonzero exit is REJECTED for the exit code -> rejected`
- suite · `unit: gate_check R18-3: a proof missing its success marker is REJECTED for the absent marker -> rejected`
- suite · `unit: gate_check R19-1: a SUITE_DONE with no expected= is REJECTED for the missing declaration -> rejected`
- suite · `unit: gate_check R19-1: measurement-mode output is REJECTED for the measurement marker -> rejected`
- suite · `unit: gate_check R19-1: a measurement marker voids an otherwise-good sentinel -> rejected`
- suite · `unit: gate_check R19-2: a complete acceptance run (25/25) is ACCEPTED -> accepted`
- suite · `unit: gate_check R19-2: a 0/0/0 acceptance short run is REJECTED for the floor -> rejected`
- suite · `unit: gate_check R19-2: a 1-of-25 acceptance short run is REJECTED for the inventory mismatch -> rejected`
- suite · `unit: gate_check R47-1: a sentinel with trailing junk after ok=yes is REJECTED (complete-line record) -> rejected`
- suite · `unit: gate_check R47-1: the same sentinel as a clean complete line is ACCEPTED -> accepted`
- suite · `unit: gate_check R48-2: a contradictory 2nd SUITE_DONE record (trailing junk) is REJECTED, not ignored -> rejected`
- suite · `unit: gate_check R48-2: the honest single record alone is still ACCEPTED -> accepted`
- suite · `unit: gate_check R48-2: an 'INVALID_SUITE_DONE' line is ignored (not a keyword-opening record), honest sentinel certifies -> accepted`
- suite · `unit: gate_check R51-2: honest log + a NBSP-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored) -> rejected`
- suite · `unit: gate_check R51-2: honest log + a zero-width space-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored) -> rejected`
- suite · `unit: gate_check R51-2: honest log + a BOM-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored) -> rejected`
- suite · `unit: gate_check R51-2: honest log + a ideographic space-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored) -> rejected`
- suite · `unit: gate_check R51-2: honest log + a word joiner-prefixed contradictory SUITE_DONE is REJECTED (malformed, not ignored) -> rejected`
- suite · `unit: gate_check R51-2: honest log + an NBSP-prefixed DUPLICATE of the genuine sentinel is REJECTED (uniqueness) -> rejected`
- suite · `unit: gate_check R51-2: a ZWSP-prefixed suite-summary lead-in is a summary opener (malformed, fatal) -> rejected`
- suite · `unit: gate_check R51-2: an ACCEPT_DONE log + ZWSP-prefixed contradictory ACCEPT_DONE is REJECTED -> rejected`
- suite · `unit: gate_check R51-2: honest log + NBSP-indented narration WITHOUT a record keyword is still ACCEPTED -> accepted`
- suite · `unit: gate_check R53 precondition: the CLI regressions run under a NON-UTF-8 locale encoding (child reports cp1252) -> non-utf8`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — an honest UTF-8 suite log (with non-ASCII narration) is ACCEPTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — an honest CRLF suite log is ACCEPTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — a contradictory SUITE_DONE hidden after U+2028 is REJECTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — an NBSP-prefixed contradictory SUITE_DONE is REJECTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — a ZWSP-prefixed contradictory SUITE_DONE is REJECTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — an honest suite log with ONE invalid UTF-8 byte is REJECTED (never replaced) -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — an honest marker log (with non-ASCII narration) is ACCEPTED -> ok`
- suite · `unit: gate_check R53-1: CLI under a non-UTF-8 locale — a marker log with an invalid UTF-8 byte is REJECTED (never replaced) -> ok`
- suite · `unit: gate_check R54: the raw capture keeps every byte EXACTLY (invalid UTF-8, CRLF, NUL, merged stderr) and passes the producer's exit code through -> exact`
- suite · `unit: gate_check R54: an honest UTF-8 log captured raw is ACCEPTED by the gate CLI -> accepted`
- suite · `unit: gate_check R54: the reviewer's case — an otherwise honest log with ONE invalid UTF-8 byte, captured raw, is REJECTED (R53-1) -> rejected`
- suite · `unit: gate_check R54: an invalid UTF-8 byte on the producer's STDERR (merged stream) is captured raw and REJECTED -> rejected`
- suite · `unit: gate_check R54: (threat model) the same bytes after a REPLACING decode + re-encode certify — why the capture must be raw -> laundered`
- acceptance · `R51-2: a ZWSP/NBSP-prefixed contradictory ACCEPT_DONE beside the genuine record is REJECTED (malformed), the genuine record alone is ACCEPTED`
- acceptance · `R53-1: gate CLI under a non-UTF-8 locale (cp1252) — honest acceptance log ACCEPTED; U+2028/NBSP/ZWSP-hidden contradictory ACCEPT_DONE each REJECTED`
- acceptance · `R53-1: gate CLI REJECTS an acceptance log with an invalid UTF-8 byte (never replaced)`
- acceptance · `R53-2: a Blender CLI child's stdout is UTF-8 and is decoded strictly (non-ASCII marker round-trips)`
- acceptance · `R54: a REAL Blender producer captured raw — honest acceptance log ACCEPTED; the same log with ONE invalid UTF-8 byte REJECTED (R53-1)`
- acceptance · `R54: the raw capture of a REAL Blender child keeps its bytes exactly (0xFF, CRLF, NUL) and passes its exit code through`

### Class 3

- suite · `unit: gate_check R45-1: a log whose summary (1 failed) disagrees with a forged sentinel (0 failed) is REJECTED -> rejected`
- suite · `unit: gate_check R45-1: a log whose summary counts disagree with the sentinel is REJECTED -> rejected`
- suite · `unit: gate_check R45-1: an honest log whose summary AGREES with the sentinel is ACCEPTED -> accepted`
- suite · `unit: gate_check R46-2: an INVALID_-prefixed sentinel + narrated summary is REJECTED (no recognized records) -> rejected`
- suite · `unit: gate_check R46-2: a summary narrated as 'Expected result: ...' is NOT a recognized record (REJECTED) -> rejected`
- suite · `unit: gate_check R47-2: a summary Blender version disagreeing with the sentinel is REJECTED -> rejected`
- suite · `unit: gate_check R47-2: a summary whose Blender version matches the sentinel is ACCEPTED -> accepted`
- suite · `unit: gate_check R48-1: an acceptance-form summary paired with a SUITE_DONE sentinel is REJECTED -> rejected`
- suite · `unit: gate_check R48-1: a suite-form summary paired with an ACCEPT_DONE sentinel is REJECTED -> rejected`
- suite · `unit: gate_check R48-1: the matching suite summary + SUITE_DONE is still ACCEPTED -> accepted`
- suite · `unit: gate_check R49-1: honest log + a contradictory suite summary with trailing junk is REJECTED (malformed summary record) -> rejected`
- suite · `unit: gate_check R49-1: honest log + a truncated suite summary is REJECTED (malformed summary record) -> rejected`
- suite · `unit: gate_check R49-1: honest log + a summary-shaped count line with a foreign lead-in is REJECTED (malformed summary record) -> rejected`
- suite · `unit: gate_check R49-1: honest log + an indented contradictory summary is REJECTED (malformed summary record) -> rejected`
- suite · `unit: gate_check R49-1: honest acceptance log + a forged acceptance summary with a trailing clause is REJECTED -> rejected`
- suite · `unit: gate_check R49-1: a DUPLICATED summary record is REJECTED (the summary must be unique) -> rejected`
- suite · `unit: gate_check R49-1: an honest log with the real Blender banner + acceptance header is still ACCEPTED -> accepted`
- suite · `unit: gate_check R49-1: a contradictory SUITE_DONE after a \u2028 line separator is REJECTED (every line boundary counts) -> rejected`
- suite · `unit: gate_check R49-1: a contradictory summary after a vertical tab is REJECTED -> rejected`
- suite · `unit: gate_check R49-1: the honest acceptance log alone is still ACCEPTED -> accepted`

### Class 4

- suite · `unit: gate_check R45-2: a negation line 'NOT <marker>' does NOT satisfy require_marker -> rejected`
- suite · `unit: gate_check R45-2: a bare substring mid-line does NOT satisfy require_marker -> rejected`
- suite · `unit: gate_check R45-2: the genuine marker as a COMPLETE line with a permitted suffix is ACCEPTED -> accepted`
- suite · `unit: gate_check R46-1: a line starting with the marker but a CONTRADICTORY suffix ('is FALSE') is REJECTED -> rejected`
- suite · `unit: gate_check R46-1: a marker line with an UNPERMITTED suffix is REJECTED (only declared suffixes allowed) -> rejected`
- suite · `unit: gate_check R46-1: the exact marker (no suffix) as a COMPLETE line is ACCEPTED -> accepted`
- suite · `unit: gate_check R50-1: the reviewer's genuine marker + 'marker is FALSE' second record is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: a genuine suffixed batch marker + a contradictory marker line is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: a DUPLICATED marker record is REJECTED (the marker must be unique) -> rejected`
- suite · `unit: gate_check R50-1: a contradictory marker record after a \u2028 separator is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: the single genuine suffixed marker among ordinary lines is ACCEPTED -> accepted`

### Class 5

- suite · `unit: gate_check: a genuine complete all-pass run is ACCEPTED (R17) -> accepted`
- suite · `unit: gate_check: a crash that exits 0 is REJECTED for the crash signature (R17 core bug) -> rejected`
- suite · `unit: gate_check R19-1: a SUITE_DONE with no expected= is REJECTED for the missing declaration -> rejected`
- suite · `unit: gate_check R19-1: measurement-mode output is REJECTED for the measurement marker -> rejected`
- suite · `unit: gate_check R19-1: a measurement marker voids an otherwise-good sentinel -> rejected`
- suite · `unit: gate_check R19-2: a complete acceptance run (25/25) is ACCEPTED -> accepted`
- suite · `unit: gate_check R19-2: a 0/0/0 acceptance short run is REJECTED for the floor -> rejected`
- suite · `unit: gate_check R19-2: a 1-of-25 acceptance short run is REJECTED for the inventory mismatch -> rejected`

### Class 6

- suite · `unit: gate_check R22-1: a scan that executed all required fixture checks is ACCEPTED -> accepted`
- suite · `unit: gate_check R22-1: a scan missing a required fixture check (still N/A) is REJECTED for R22-1 -> rejected`
- suite · `unit: gate_check R22-1: a 1-of-27 partial scan is REJECTED against the required set for R22-1 -> rejected`
- suite · `unit: gate_check R22-1: min_executed alone still accepts 1-of-27 (why the SET is needed) -> accepted`
- suite · `unit: gate_check R22: a report where a check hit an internal error is REJECTED for the internal error -> rejected`
- suite · `unit: gate_check R22: a legitimate 'Couldn't verify' UNKNOWN is PRESERVED (accepted) -> accepted`
- suite · `unit: gate_check R22: the gate internal-error marker matches engine's message -> matches`
- suite · `unit: gate_check R44-3: an honest report with NO top-level error key is ACCEPTED (valid_cli_report) -> accepted`
- suite · `unit: gate_check R44-3: a top-level error=None key is REJECTED (presence, not truthiness) -> rejected`
- suite · `unit: gate_check R44-3: a top-level error=False key is REJECTED (presence, not truthiness) -> rejected`
- suite · `unit: gate_check R44-3: a top-level error=0 key is REJECTED (presence, not truthiness) -> rejected`
- suite · `unit: gate_check R44-3: a top-level error='' key is REJECTED (presence, not truthiness) -> rejected`
- suite · `unit: gate_check R44-3: a top-level error='boom' key is REJECTED (presence, not truthiness) -> rejected`
- suite · `unit: gate_check R45-3: an honest single-keyed report is ACCEPTED (valid_cli_report) -> accepted`
- suite · `unit: gate_check R45-3: a report with a DUPLICATE 'schema' key is REJECTED (valid_cli_report) -> rejected`
- suite · `unit: gate_check R45-3: a report with a DUPLICATE 'schema' key is REJECTED by the scan gate too (valid_cli_scan) -> rejected`
- suite · `unit: gate_check R46-3: _loads_strict rejects nested NaN -> rejected`
- suite · `unit: gate_check R46-3: _loads_strict rejects nested Infinity -> rejected`
- suite · `unit: gate_check R46-3: _loads_strict rejects nested -Infinity -> rejected`
- suite · `unit: gate_check R46-3: valid_cli_report rejects a report carrying Infinity -> rejected`
- suite · `unit: gate_check R47-3: _loads_strict rejects a nested overflow literal (1e309 -> inf) -> rejected`
- suite · `unit: gate_check R47-3: valid_cli_report rejects a report carrying a 1e309 overflow -> rejected`
- acceptance · `CLI child proof: invoked all 27 + exact findings + verdicts + display + provenance (R22..R28)`
- acceptance · `CLI child whose report carries a top-level error=null key is REJECTED for R44-3 (key presence, not truthiness)`
- acceptance · `CLI partial scan (run_all[:1], 1-of-27 executed) is REJECTED for R22-1`
- acceptance · `CLI scan where a check RAISED (internal error) is REJECTED for the internal-error marker (R22)`

### Class 7

- suite · `unit: gate_check R21-2: an all-N/A (zero-executed) 27-check report is REJECTED for R21-2 -> rejected`
- suite · `unit: gate_check R21-2: a report with one executed check is ACCEPTED -> accepted`
- suite · `unit: gate_check R21-2: a summary disagreeing with the checks array is REJECTED for R21-2 -> rejected`
- suite · `unit: gate_check R21-1: a child-declared code disagreeing with the real exit is REJECTED for R21-1 -> rejected`
- suite · `unit: gate_check R21-1: a traceback on the child's stderr (clean report) is REJECTED for the crash signature -> rejected`
- suite · `unit: gate_check R21-1: an executed scan with a matching nonzero verdict is ACCEPTED -> accepted`
- suite · `unit: gate_check R22-1: a scan that executed all required fixture checks is ACCEPTED -> accepted`
- suite · `unit: gate_check R22-1: a scan missing a required fixture check (still N/A) is REJECTED for R22-1 -> rejected`
- suite · `unit: gate_check R22-1: a 1-of-27 partial scan is REJECTED against the required set for R22-1 -> rejected`
- suite · `unit: gate_check R22-1: min_executed alone still accepts 1-of-27 (why the SET is needed) -> accepted`
- suite · `unit: gate_check R22: a report where a check hit an internal error is REJECTED for the internal error -> rejected`
- suite · `unit: gate_check R22: a legitimate 'Couldn't verify' UNKNOWN is PRESERVED (accepted) -> accepted`
- suite · `unit: gate_check R22: the gate internal-error marker matches engine's message -> matches`
- acceptance · `CLI child proof: invoked all 27 + exact findings + verdicts + display + provenance (R22..R28)`
- acceptance · `CLI child that writes a valid report+code=0 then CRASHES is REJECTED on the crash signature / real exit (R21-1)`
- acceptance · `CLI zero-result scan (run_all->[]) is an all-N/A report, REJECTED for R21-2`
- acceptance · `CLI partial scan (run_all[:1], 1-of-27 executed) is REJECTED for R22-1`
- acceptance · `CLI scan where a check RAISED (internal error) is REJECTED for the internal-error marker (R22)`

### Class 8

- suite · `unit: gate_check R23-1: all 27 checks invoked once (incl. N/A ones) is ACCEPTED -> accepted`
- suite · `unit: gate_check R23-1: a skipped check (missing invocation) is REJECTED for the missing id -> rejected`
- suite · `unit: gate_check R23-1: only the required subset {1,7,8,26} invoked is REJECTED for the missing ids -> rejected`
- suite · `unit: gate_check R23-1: a check invoked twice (duplicate call) is REJECTED for the duplicate -> rejected`
- suite · `unit: gate_check R23-1: an unexpected check id invoked is REJECTED for the stray id -> rejected`
- suite · `unit: gate_check R24-1: full invocation + report matching its findings is ACCEPTED -> accepted`
- suite · `unit: gate_check R24-1: a child that failed to invoke id 13 is REJECTED for the missing invocation -> rejected`
- suite · `unit: gate_check R24-1: complete matching evidence but a bad exit is REJECTED for the exit code -> rejected`
- suite · `unit: gate_check R40-1: schema=true (True == 1) is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: schema=the string '1' is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: schema=the float 1.0 is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a check id=true (impersonating id 1) is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a check id=the string '1' is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a check id=the float 1.0 is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a dropped zero-valued summary bucket is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a float WARNING count is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a numeric-string WARNING count is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: a bool FAIL count is REJECTED (controlled, single-cause+revert) -> rejected`
- suite · `unit: gate_check R40-1: an honest report (schema=1, int ids, five int buckets) is ACCEPTED -> accepted`
- suite · `unit: gate_check R41-1: valid_invocations rejects a BOOL invoked id (true impersonating id 1) -> rejected`
- suite · `unit: gate_check R41-1: valid_invocations rejects a FLOAT invoked id (1.0 impersonating id 1) -> rejected`
- suite · `unit: gate_check R41-1: valid_invocations rejects a STRING invoked id ('1') -> rejected`
- suite · `unit: gate_check R41-1: valid_invocations ACCEPTS honest integer ids (independence) -> accepted`
- suite · `unit: gate_check R41-1: valid_cli_scan rejects a bool invoked id end-to-end (R41-1) -> rejected`
- suite · `unit: gate_check R41-1/R42-2: a boolean findings-evidence key is REJECTED, not coerced to id 1 -> rejected`
- suite · `unit: gate_check R46-5: valid_invocations REJECTS a non-list (object) invocation container -> rejected`
- suite · `unit: gate_check R46-5: valid_invocations REJECTS a null invocation container without crashing -> rejected`
- suite · `unit: gate_check R47-6: an evidence-envelope schema tampered to false is REJECTED for R47-6 -> rejected`
- suite · `unit: gate_check R47-6: an evidence-envelope schema deleted (null) is REJECTED for R47-6 -> rejected`
- suite · `unit: gate_check R51-1: a top-level report key certified=true (schema-foreign) is REJECTED for R51-1 (controlled) -> rejected`
- suite · `unit: gate_check R51-1: a report-check key error='check crashed' (schema-foreign) is REJECTED for R51-1 (controlled) -> rejected`
- suite · `unit: gate_check R51-1: a provenance key blender_hash=null (schema-foreign) is REJECTED for R51-1 (controlled) -> rejected`
- suite · `unit: gate_check R51-1: a meta-entry key display_alt=123 (schema-foreign) is REJECTED for R51-1 (controlled) -> rejected`
- suite · `unit: gate_check R51-1: an evidence envelope with EXACTLY the recorder's six keys is ACCEPTED -> accepted`
- suite · `unit: gate_check R51-1: an evidence envelope that is an extra key tampered=true is REJECTED -> rejected`
- suite · `unit: gate_check R51-1: an evidence envelope that is an explicit null is REJECTED -> rejected`
- suite · `unit: gate_check R51-1: an evidence envelope that is a JSON array is REJECTED -> rejected`
- suite · `unit: gate_check R52-1: the reviewer's case — the envelope replaced by {} (all other arguments unchanged) is REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R52-1: the reviewer's case — envelope schema=false beside evidence_schema=1 is REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R52-1: an envelope missing ONE recorder field (cache) is REJECTED as incomplete (controlled) -> rejected`
- suite · `unit: gate_check R52-1: envelope invocations that drop the last id (arguments unchanged) are REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R52-1: envelope provenance naming a different file is REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R52-1: an envelope meta key retyped int 1 -> string '1' is REJECTED (type-exact keys, controlled) -> rejected`
- suite · `unit: gate_check R52-1: valid_cli_scan_envelope takes every evidence field from ONE envelope — a complete consistent envelope is ACCEPTED (full certification mode) -> accepted`
- suite · `unit: gate_check R52-1: valid_cli_scan_envelope REFUSES a second, separately passed evidence argument -> refusedUnable to remove directory`
- suite · `unit: gate_check R52-1: valid_cli_scan_envelope with a null envelope is REJECTED (malformed, no evidence) -> rejected`
- acceptance · `CLI child that INVOKED only {1,7,8,26} is REJECTED on its own evidence for the missing invocations (R24-1)`
- acceptance · `R40-2: a child whose report is broken elsewhere (checks=[]) does NOT satisfy a targeted R28-2 test even though the gate correctly cites R28-2 (hardened _tamper requires a COMPLETE, otherwise-valid report)`
- acceptance · `CLI child whose report sets schema=true (JSON true, == 1) is REJECTED (R40-1, controlled)`
- acceptance · `CLI child whose report gives a check id=true (impersonating id 1) is REJECTED (R40-1, controlled)`
- acceptance · `CLI child whose report gives a float summary count is REJECTED (R40-1, controlled)`
- acceptance · `CLI child whose report drops a zero-valued summary bucket is REJECTED (R40-1, controlled)`
- acceptance · `CLI child whose INVOCATION evidence records a bool id (true impersonating id 1) is REJECTED for R41-1 (honest baseline certifies)`
- acceptance · `CLI child whose INVOCATION evidence records a float id (1.0 impersonating id 1) is REJECTED for R41-1 (honest baseline certifies)`
- acceptance · `R46-5: a sidecar whose invoked container is a non-list (object) is REJECTED for R46-5 (raw container validated, not coerced)`
- acceptance · `R47-6: an evidence-envelope schema tampered to false is REJECTED for R47-6 (the envelope is validated, not ignored)`
- acceptance · `CLI child whose report carries a schema-foreign top-level key certified=true is REJECTED for R51-1`
- acceptance · `CLI child whose report check carries a schema-foreign key error=... is REJECTED for R51-1`
- acceptance · `CLI child whose evidence ENVELOPE carries a schema-foreign key tampered=true is REJECTED for R51-1`
- acceptance · `CLI child whose evidence PROVENANCE carries a schema-foreign key blender_hash=null is REJECTED for R51-1`
- acceptance · `CLI child whose evidence META entry carries a schema-foreign key display_alt=123 is REJECTED for R51-1`
- acceptance · `CLI child whose evidence envelope is MISSING its cache field is REJECTED for R52-1 (incomplete envelope)`
- acceptance · `CLI child whose evidence envelope is EMPTIED ({}) is REJECTED for R52-1`
- acceptance · `R52-1: shared validator, genuine pair — honest envelope ACCEPTED; envelope {} / schema=false / invocations short (all other arguments unchanged) each REJECTED for R52-1`
- acceptance · `scan INVOKED every registered check exactly once, incl. N/A ones (R23-1)`
- acceptance · `a scan that SKIPS checks is caught by the invocation proof for the missing invocations (R23-1)`

### Class 9

- suite · `unit: gate_check R24-1: full invocation + report matching its findings is ACCEPTED -> accepted`
- suite · `unit: gate_check R24-1: a child that failed to invoke id 13 is REJECTED for the missing invocation -> rejected`
- suite · `unit: gate_check R25-1: incomplete per-id findings evidence (id 13 dropped) is REJECTED for R25-1 -> rejected`
- suite · `unit: gate_check R25-1: a swapped finding (child WARNING, report none) is REJECTED for R25-1 -> rejected`
- suite · `unit: gate_check R25-1: same-count different-status finding is REJECTED for R25-1 -> rejected`
- suite · `unit: gate_check R24-1: complete matching evidence but a bad exit is REJECTED for the exit code -> rejected`
- suite · `unit: gate_check R26-1: a verdict-consistent report is ACCEPTED -> accepted`
- suite · `unit: gate_check R26-1: a false overall=PASS (real WARNING) is REJECTED for R26-1 -> rejected`
- suite · `unit: gate_check R26-1: a per-check status lie (finding WARNING, status PASS) is REJECTED for R26-1 -> rejected`
- suite · `unit: gate_check R26-1: a faked summary distribution is REJECTED for R26-1 -> rejected`
- suite · `unit: gate_check R42-1: an EXACT findings match (null object/hint preserved) is ACCEPTED -> accepted`
- suite · `unit: gate_check R42-1: a report swapping a finding's null object for "" is REJECTED (null != "") -> rejected`
- suite · `unit: gate_check R42-1: a report sending "5" where evidence recorded int 5 is REJECTED (no str() flatten) -> rejected`
- suite · `unit: gate_check R42-1: a null findings array (vs a real recorded finding) is REJECTED (not defaulted to []) -> rejected`
- suite · `unit: gate_check R43-1: an honest full-schema finding (all four keys) is ACCEPTED -> accepted`
- suite · `unit: gate_check R43-1: a finding with missing hint key is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a finding with a raw array, not a dict is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a finding with an extra key is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a finding with an unknown status is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a finding with a non-string object is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a finding with a non-string message is REJECTED (shape gate, independent of evidence) -> rejected`
- suite · `unit: gate_check R43-1: a non-list findings field is REJECTED (shape gate) -> rejected`
- suite · `unit: gate_check R44-4: returned_findings given as a LIST (of pairs) is REJECTED (not coerced to a map) -> rejected`
- suite · `unit: gate_check R44-4: report_meta given as a LIST (of pairs) is REJECTED -> rejected`
- acceptance · `CLI child that INVOKED only {1,7,8,26} is REJECTED on its own evidence for the missing invocations (R24-1)`
- acceptance · `CLI child that SWAPPED a WARNING finding to PASS (same count) is REJECTED for the findings mismatch (R25-1)`
- acceptance · `CLI child with incomplete per-check findings evidence is REJECTED for the missing evidence (R25-1)`
- acceptance · `R39-2: a child that CRASHES before writing a report does NOT satisfy a targeted negative test (hardened _tamper rejects the vacuous pass)`
- acceptance · `CLI child whose report lies overall=PASS (real WARNING) is REJECTED (R26-1, controlled)`
- acceptance · `CLI child whose report flips a check status to PASS is REJECTED (R26-1, controlled)`
- acceptance · `CLI child whose report fakes the summary distribution is REJECTED (R26-1, controlled)`
- acceptance · `CLI child whose report swaps a finding's null object for "" is REJECTED for R25-1 (exact, type/null-preserving findings match) (R42-1)`
- acceptance · `CLI child whose report drops a finding's 'hint' key is REJECTED for R43-1 (finding-shape gate, independent of evidence)`
- acceptance · `CLI child whose report replaces a finding dict with a raw array is REJECTED for R43-1`
- acceptance · `CLI child whose findings-evidence is a LIST (of pairs) is REJECTED for R44-4 (container type validated, not coerced)`
- acceptance · `CLI child whose meta-evidence is a LIST (of pairs) is REJECTED for R44-4`

### Class 10

- suite · `unit: gate_check R41-1/R42-2: a boolean findings-evidence key is REJECTED, not coerced to id 1 -> rejected`
- suite · `unit: gate_check R42-2: canonical string id keys ("1".."27") are ACCEPTED -> accepted`
- suite · `unit: gate_check R42-2: a findings key '01' (aliasing id 1) is REJECTED -> rejected`
- suite · `unit: gate_check R42-2: a findings key ' 1 ' (aliasing id 1) is REJECTED -> rejected`
- suite · `unit: gate_check R42-2: a findings key '+1' (aliasing id 1) is REJECTED -> rejected`
- suite · `unit: gate_check R42-2: two findings keys colliding on id 1 ("1" and "01") is REJECTED -> rejected`
- suite · `unit: gate_check R42-2: a report_meta key "01" (aliasing id 1) is REJECTED -> rejected`
- suite · `unit: gate_check R43-2: an EXTRA findings-evidence key "28" (outside the registry) is REJECTED -> rejected`
- suite · `unit: gate_check R43-2: an EXTRA report_meta key "28" is REJECTED (exact registry key set) -> rejected`
- acceptance · `CLI child whose findings-evidence key "1" is aliased to "01" is REJECTED for R42-2 (canonical id keys only)`
- acceptance · `CLI child whose findings-evidence key "1" is aliased to " 1 " is REJECTED for R42-2`
- acceptance · `CLI child whose findings-evidence carries an EXTRA key "28" (outside the registry) is REJECTED for R43-2`
- acceptance · `CLI child whose meta-evidence carries an EXTRA key "28" is REJECTED for R43-2`

### Class 11

- suite · `unit: gate_check R27-1: a report whose display/name/group match the registry is ACCEPTED -> accepted`
- suite · `unit: gate_check R27-1: a reassuring display on a WARNING check is REJECTED for R27-1 -> rejected`
- suite · `unit: gate_check R27-1: a relabelled check name is REJECTED for R27-1 -> rejected`
- suite · `unit: gate_check R27-1: a duplicate/!=registry check id is REJECTED for R27-1 -> rejected`
- suite · `unit: gate_check R27-1: an unexpected schema is REJECTED for R27-1 -> rejected`
- suite · `unit: gate_check R27-1: an unexpected summary bucket is REJECTED (not the exact five) -> rejected`
- suite · `unit: gate_check R44-5: a NUMERIC display matching in report+meta is REJECTED (strings required) -> rejected`
- suite · `unit: gate_check R44-5: a NUMERIC name matching in report+meta is REJECTED (strings required) -> rejected`
- suite · `unit: gate_check R44-5: a NUMERIC group matching in report+meta is REJECTED (strings required) -> rejected`
- acceptance · `CLI child whose report shows a reassuring display for a non-PASS check is REJECTED (R27-1, controlled)`
- acceptance · `CLI child with a NUMERIC display matching in report+meta is REJECTED for R44-5 (strings required independently)`

### Class 12

- suite · `unit: gate_check R28: an honest cert report (complete meta + provenance) is ACCEPTED -> accepted`
- suite · `unit: gate_check R28-1: require_meta with empty metadata is REJECTED (fail-closed) for R28-1 -> rejected`
- suite · `unit: gate_check R28-1: a report omitting a per-check metadata field is REJECTED for R28-1 -> rejected`
- suite · `unit: gate_check R28-2: a report claiming a different Blender version is REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R28-2: a report claiming a different .blend file is REJECTED (controlled) -> rejected`
- suite · `unit: gate_check R28-2: an inconsistent cache_disk_usage total is REJECTED for R28-2 -> rejected`
- suite · `unit: gate_check R29-1: a scan of a same-basename different file is REJECTED (identity) for R29-1 -> rejected`
- suite · `unit: gate_check R29-1: absent provenance is REJECTED (fail-closed) for R29-1 -> rejected`
- suite · `unit: gate_check R29-1: incomplete provenance (no file) is REJECTED for R29-1 -> rejected`
- suite · `unit: gate_check R30-2: _same_file rejects two identical missing paths -> False`
- suite · `unit: gate_check R30-2: _same_file confirms a real file and rejects a diff missing path -> ok`
- suite · `unit: gate_check R30-2: a cert naming a missing fixture (identity unestablishable) is REJECTED for R29-1 -> rejected`
- suite · `unit: gate_check R43-4: _ctl ACCEPTS a clean single-mutation (R28-2) but REJECTS a schema+blender double-defect (partial revert) through the REAL shared helper -> clean-pass/dirty-flagged`
- acceptance · `CLI child proof: invoked all 27 + exact findings + verdicts + display + provenance (R22..R28)`
- acceptance · `R39-2: an UNRELATED gate rejection (R28-2 fired, R31-2 targeted) does NOT satisfy the targeted test (hardened _tamper requires the INTENDED rule)`
- acceptance · `R39-2: a correctly-targeted, parseable-report rejection PASSES the hardened helper (positive control, R28-2)`
- acceptance · `R40-2: a child whose report is broken elsewhere (checks=[]) does NOT satisfy a targeted R28-2 test even though the gate correctly cites R28-2 (hardened _tamper requires a COMPLETE, otherwise-valid report)`
- acceptance · `CLI child that omits its canonical metadata is REJECTED, not skipped (R28-1, controlled)`
- acceptance · `CLI child whose report omits a per-check metadata field is REJECTED (R28-1, controlled)`
- acceptance · `CLI child whose report claims a different Blender version is REJECTED (R28-2, controlled)`
- acceptance · `CLI child whose report claims a different .blend file is REJECTED (R28-2, controlled)`
- acceptance · `CLI child that scanned a different file sharing the fixture's basename is REJECTED (identity, not basename) for R29-1`
- acceptance · `CLI child that omits its provenance is REJECTED, not skipped (R29-1, controlled)`
- acceptance · `_same_file rejects identical missing paths, confirms a real file, and rejects a same-basename decoy (R30-2 / R29-1)`
- acceptance · `R43-4/R44-2: the REAL controlled helper ACCEPTS a clean single-mutation (R28-2) but FLAGS a schema+blender double-defect even with BOTH reverted (single-cause path-diff, not reversion alone)`

### Class 13

- suite · `unit: gate_check R29-2: an honest verified cache (enumerated:true) is ACCEPTED -> accepted`
- suite · `unit: gate_check R29-2: a could-not-enumerate cache (enumerated:false) is REJECTED for R29-2 -> rejected`
- suite · `unit: gate_check R29-2: a failed enumeration dressed as a zero (enumerated:false, total:0) is REJECTED for R29-2 -> rejected`
- suite · `unit: gate_check R30-1: an unmeasured cache presented as total_bytes:0 is REJECTED (false zero) for R30-1 -> rejected`
- suite · `unit: gate_check R30-1: an honest unknown cache (null total, measured:false) is ACCEPTED -> accepted`
- suite · `unit: gate_check R30-1: a null total claiming measured:true is REJECTED (contradiction) for R30-1 -> rejected`
- suite · `unit: gate_check R30-1: a verified total declared over an unmeasured cache is REJECTED for R30-1 -> rejected`
- suite · `unit: gate_check R30-1: an honest fully-measured cache is ACCEPTED -> accepted`
- suite · `unit: gate_check R30-1: an inconsistent known_subtotal_bytes is REJECTED for R30-1 -> rejected`
- suite · `unit: gate_check R31-2: measured:true over a null-byte item is REJECTED (contradiction) for R31-2 -> rejected`
- suite · `unit: gate_check R31-2: an unmeasured count disagreeing with null items is REJECTED for R31-2 -> rejected`
- suite · `unit: gate_check R31-2: measured:false while every item is measured is REJECTED for R31-2 -> rejected`
- suite · `unit: gate_check R31-2: an honest partial-unknown cache (fields match items) is ACCEPTED -> accepted`
- suite · `unit: gate_check R32-2: a null (non-integer) unmeasured count with items is REJECTED in cert mode for R32-2 -> rejected`
- suite · `unit: gate_check R32-2: the same report with an explicit matching unmeasured is ACCEPTED -> accepted`
- suite · `unit: gate_check R36-1: a report whose cache_disk_usage disagrees with the recorded inventory is REJECTED for R36-1 -> rejected`
- suite · `unit: gate_check R36-1: a report whose cache_disk_usage matches the recorded inventory is ACCEPTED -> accepted`
- suite · `unit: gate_check R36-1: a certified report with NO recorded cache evidence is REJECTED (fail-closed) for R36-1 -> rejected`
- suite · `unit: gate_check R36-1: a genuinely cache-free scene (report empty == evidence empty) is ACCEPTED -> accepted`
- suite · `unit: gate_check R37-1: a report that appends a non-dict cache item is REJECTED for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: a report that appends a string cache item is REJECTED for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: a non-dict item is REJECTED even when evidence carries the same one (independent of the anchor) for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: a cache item missing its bytes field is REJECTED for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: a cache item whose bytes is a string is REJECTED for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: a cache item whose object is not a string is REJECTED for R37-1 -> rejected`
- suite · `unit: gate_check R37-1: well-formed items with a legitimate null byte size are ACCEPTED -> accepted`
- suite · `unit: gate_check R37-1: the same inventory in a different item order is ACCEPTED (no false reject) -> accepted`
- suite · `unit: gate_check R38-1: a report with a non-list items (evidence honest []) is REJECTED and the anchor disagrees -> rejected`
- suite · `unit: gate_check R38-1: a report+evidence pair both carrying a non-list items (anchor MATCHES) is still REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R38-1: items as an empty object (matched in evidence) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R38-1: items as an empty string (matched in evidence) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R38-1: items as a missing items field (matched in evidence) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R38-1: a negative per-item byte count is REJECTED even when evidence matches -> rejected`
- suite · `unit: gate_check R38-1: a non-boolean measured flag is REJECTED -> rejected`
- suite · `unit: gate_check R38-1: a null unmeasured count on an empty items list (the R32-2 gap) is REJECTED -> rejected`
- suite · `unit: gate_check R38-1: an honest explicit cache-free inventory (items [], measured True, unmeasured 0) is ACCEPTED -> accepted`
- suite · `unit: gate_check R39-1: a float total_bytes (0.9) (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a negative float total_bytes (-0.2) (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a string total_bytes ('0') (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a bool total_bytes (True) (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a string known_subtotal_bytes ('0') (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a float known_subtotal_bytes (0.9) (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a bool known_subtotal_bytes (True) (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a missing known_subtotal_bytes (matched in evidence, anchor MATCHES) is REJECTED by the schema gate -> rejected`
- suite · `unit: gate_check R39-1: a report-only float total (evidence honest int) is REJECTED and the anchor disagrees -> rejected`
- suite · `unit: gate_check R39-1: an honest NONEMPTY measured inventory (integer total 168) is ACCEPTED -> accepted`
- suite · `unit: gate_check R39-1: an honest partial inventory (null total, integer known subtotal 100) is ACCEPTED -> accepted`
- suite · `unit: gate_check R42-3: measured=False with empty items + unmeasured=0 (nothing unmeasured) is REJECTED -> rejected`
- suite · `unit: gate_check R42-3: enumerated=True carrying an error field is REJECTED -> rejected`
- suite · `unit: gate_check R42-3: an honest fully-measured cache-free scene (measured=True) is still ACCEPTED -> accepted`
- suite · `unit: gate_check R42-3: an honest partial-unknown cache (measured=False, one null item) is still ACCEPTED -> accepted`
- suite · `unit: gate_check R43-3: a successful enumeration with a FALSY error=None key is REJECTED -> rejected`
- suite · `unit: gate_check R43-3: a successful enumeration with a FALSY error=False key is REJECTED -> rejected`
- suite · `unit: gate_check R43-3: a successful enumeration with a FALSY error=0 key is REJECTED -> rejected`
- suite · `unit: gate_check R43-3: a successful enumeration with a FALSY error='' key is REJECTED -> rejected`
- suite · `unit: gate_check R43-3: a successful enumeration with a FALSY error=[] key is REJECTED -> rejected`
- acceptance · `R39-2: a child that CRASHES before writing a report does NOT satisfy a targeted negative test (hardened _tamper rejects the vacuous pass)`
- acceptance · `R39-2: an UNRELATED gate rejection (R28-2 fired, R31-2 targeted) does NOT satisfy the targeted test (hardened _tamper requires the INTENDED rule)`
- acceptance · `R39-2: a correctly-targeted, parseable-report rejection PASSES the hardened helper (positive control, R28-2)`
- acceptance · `Report marks a FAILED cache enumeration as unknown, not a false zero (enumerated:false, null total) (R29-2)`
- acceptance · `CLI child whose report marks the enumeration unverified (enumerated:false) is REJECTED (R29-2)`
- acceptance · `CLI child whose report presents total_bytes:0 for an unmeasured cache is REJECTED (R30-1 false zero)`
- acceptance · `CLI child whose report declares a fabricated non-zero total over an unmeasured cache is REJECTED (R30-1)`
- acceptance · `CLI child that HONESTLY reports an unmeasured cache as unknown (null total) is ACCEPTED (R30-1 honest unknown)`
- acceptance · `Real report states cache size on two honest axes (enumerated + measured, labelled subtotal) and never a non-null total it didn't measure (R30-1)`
- acceptance · `CLI child claiming measured:true over a null-byte cache item is REJECTED (R31-2 contradiction)`
- acceptance · `CLI child whose unmeasured count disagrees with its null-byte items is REJECTED (R31-2)`
- acceptance · `CLI child HONESTLY reporting a partial-unknown cache (one measured, one unmeasured, fields consistent) is ACCEPTED (R31-2)`
- acceptance · `Real report's cache_disk_usage is ANCHORED to the child-recorded cache inventory (cache_anchored True) (R36-1)`
- acceptance · `CLI child that swaps its real cache inventory for a fabricated empty one (findings intact) is REJECTED on the inventory anchor (R36-1)`
- acceptance · `CLI child with no recorded cache inventory evidence is REJECTED in certification mode (R36-1 fail-closed)`
- acceptance · `CLI child that appends a non-dict cache item after the scan is REJECTED (malformed entry not silently dropped) (R37-1)`
- acceptance · `CLI child that appends a string cache item after the scan is REJECTED (R37-1)`
- acceptance · `CLI child whose report nulls cache_disk_usage.items (evidence intact) is REJECTED by the schema gate; the anchor also disagrees (R38-1)`
- acceptance · `CLI child whose report AND recorded evidence BOTH null cache_disk_usage.items (anchor MATCHES) is still REJECTED by the schema gate — shape check independent of the anchor (R38-1)`
- acceptance · `CLI child whose report AND recorded evidence both carry a float total_bytes (0.9) (anchor MATCHES) is still REJECTED by the schema gate (R39-1)`
- acceptance · `CLI child whose report AND recorded evidence both carry a negative float total_bytes (-0.2) (anchor MATCHES) is still REJECTED by the schema gate (R39-1)`
- acceptance · `CLI child whose report AND recorded evidence both carry a string known_subtotal_bytes ('0') (anchor MATCHES) is still REJECTED by the schema gate (R39-1)`
- acceptance · `CLI child whose report AND recorded evidence both carry a missing known_subtotal_bytes (anchor MATCHES) is still REJECTED by the schema gate (R39-1)`
- acceptance · `CLI child whose cache claims measured=False with empty items + unmeasured=0 (nothing unmeasured, anchor MATCHES) is REJECTED for R42-3`
- acceptance · `CLI child whose cache claims a successful enumeration carrying an error field (anchor MATCHES) is REJECTED for R42-3`
- acceptance · `CLI child whose cache reports a successful enumeration with a FALSY error=None key (anchor MATCHES) is REJECTED for R43-3`
- acceptance · `CLI child whose cache reports a successful enumeration with a FALSY error=False key (anchor MATCHES) is REJECTED for R43-3`
- acceptance · `CLI child whose cache reports a successful enumeration with a FALSY error=0 key (anchor MATCHES) is REJECTED for R43-3`
- acceptance · `CLI child whose cache reports a successful enumeration with a FALSY error='' key (anchor MATCHES) is REJECTED for R43-3`
- acceptance · `CLI child whose cache reports a successful enumeration with a FALSY error=[] key (anchor MATCHES) is REJECTED for R43-3`
- acceptance · `R49-2: the same append WITHOUT the smuggled field matches its declaration and is REJECTED for R36-1 (positive control)`
- acceptance · `Installed cache_inspect propagates a failed size measurement as unknown (None), never a partial or false zero; 0-byte stays measured (R31-1)`
- acceptance · `Installed-build symlink test does not fail open: a forced os.symlink failure is reported as uncreatable (False), never a fabricated pass (R33-2)`
- acceptance · `Installed cache_inspect orphan/symlink sizing: failed measurement -> unknown, detection independent, 0-byte measured, symlink size unknown (not target), external symlink orphan reclaimable unknown (R32-1/R33-1)`
- acceptance · `Installed cache_inspect point-cache symlink + hardlinked orphan: pc symlink size unknown (not target), pc regular measured, hardlinked orphan reclaimable unknown, forced os.link failure not fabricated (R34-1/R34-2)`
- acceptance · `Installed cache_inspect/checks_cache logical-size honesty: unknown/zero nlink withholds size (None), confirmed single link measured, sparse orphan logical size reported, customer sentence states LOGICAL size with caveat `
- acceptance · `A certified cache_disk_usage with items but a null (non-integer) unmeasured count is REJECTED (R32-2, controlled)`
- acceptance · `UNPINNED production CLI scan (no pin, no instrumentation): the real cache block has the certified shape (items a list, measured bool, unmeasured non-negative int) AND self-anchors to a fresh independent evidence enumerat`

### Class 14

- suite · `unit: gate_check R42-4: a clean single-mutation negative (revert restores certification) is DISTINGUISHED from a double-defect one -> distinguished`
- suite · `unit: gate_check R43-4: _ctl ACCEPTS a clean single-mutation (R28-2) but REJECTS a schema+blender double-defect (partial revert) through the REAL shared helper -> clean-pass/dirty-flagged`
- suite · `unit: gate_check R44-2: _ctl FLAGS a both-mutated+both-reverted double-defect (reversion restores, but the path-diff shows two paths) while ACCEPTING the genuine single mutation -> double-flagged/single-accepted`
- suite · `unit: gate_check R44-2: the single-cause diff is TYPE-sensitive (schema int 1 -> bool True is one path, accepted) -> accepted`
- suite · `unit: gate_check R45-4: _ctl FLAGS a two-leaf mutation that declares only one path (exact single-cause, not subtree) -> flagged`
- suite · `unit: gate_check R46-4: _ctl FLAGS a mutation whose revert does not EXACTLY restore the baseline -> flagged`
- suite · `unit: gate_check R46-6: _ctl FLAGS a no-op mutation that declares a path but changes nothing -> flagged`
- suite · `unit: gate_check R46-6: _ctl_cache FLAGS a cache override that merges back to the honest baseline (no change) -> flagged`
- suite · `unit: gate_check R47-4: _ctl_cache FLAGS a smuggled second defect not in the independent declaration -> flagged`
- suite · `unit: gate_check R47-5: _diff_paths distinguishes an int dict key from its bool twin -> distinguished`
- suite · `unit: gate_check R48-3: a list-length change and a literal 'items[len]' key are DISTINCT structured paths (the old string form collapsed them) -> distinct`
- suite · `unit: gate_check R48-3: an appended array element is inspected (its index is a path), not merely length -> element visible`
- suite · `unit: gate_check R48-3/R49-2: a declaration naming only the length change FLAGS the smuggled literal 'items[len]' key -> flagged`
- suite · `unit: gate_check R49-2: an ADDED cache item carrying a smuggled field is FLAGGED (path set matches; declared VALUE does not) -> flagged`
- suite · `unit: gate_check R49-2: the same tamper WITHOUT the smuggled field matches its declaration (positive control) -> accepted`
- suite · `unit: gate_check R49-2: a container REPLACEMENT carrying an extra smuggled element is FLAGGED -> flagged`
- suite · `unit: gate_check R49-2: a mutation to a value OTHER than the declared one is FLAGGED (overall PASS vs declared FAIL) -> flagged`
- suite · `unit: gate_check R49-2: declared values are TYPE-exact (declared int 3, actual float 3.0) -> FLAGGED -> flagged`
- suite · `unit: gate_check R49-2: a STRING path-set declaration is REFUSED (TypeError), never rendered-compared -> refused`
- suite · `unit: gate_check R49-2: P() refuses an ambiguous bare-int segment (index vs typed key) -> refused`
- suite · `unit: gate_check R49-2: both test layers share ONE diff/declaration implementation -> shared`
- suite · `unit: gate_check R50-1: the reviewer's genuine marker + 'marker is FALSE' second record is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: a genuine suffixed batch marker + a contradictory marker line is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: a DUPLICATED marker record is REJECTED (the marker must be unique) -> rejected`
- suite · `unit: gate_check R50-1: a contradictory marker record after a \u2028 separator is REJECTED -> rejected`
- suite · `unit: gate_check R50-1: the single genuine suffixed marker among ordinary lines is ACCEPTED -> accepted`
- suite · `unit: gate_check R50-2: the reviewer's case — modifying the declared object afterwards does NOT change the declaration (verify fails) -> diverged-flagged`
- suite · `unit: gate_check R50-2: editing the .changes view cannot alter the declaration -> isolated`
- suite · `unit: gate_check R50-2: a declaration refuses attribute assignment after construction -> frozen`
- suite · `unit: gate_check R50-2: a combined (|) declaration is snapshotted too -> snapshotted`
- suite · `unit: gate_check R50-2: _ctl FLAGS a mutation that edits the declared object itself (declaration snapshotted at declare time) -> flagged`
- suite · `unit: gate_check R50-2: editing verify's reported EXPECTED value cannot rewrite the declaration (diagnostics are copies) -> isolated`
- suite · `unit: gate_check R50-2: editing verify's reported OBSERVED value cannot alter the caller's after-state -> isolated`
- suite · `unit: gate_check R50: every controlled-helper call site in BOTH layers passes a structured declaration (AST audit) -> complete`
- acceptance · `R43-4/R44-2: the REAL controlled helper ACCEPTS a clean single-mutation (R28-2) but FLAGS a schema+blender double-defect even with BOTH reverted (single-cause path-diff, not reversion alone)`
- acceptance · `R45-4: _ctl_diff_outcome ACCEPTS a genuine single-leaf mutation with a matching inverse`
- acceptance · `R45-4: _ctl_diff_outcome FLAGS a two-leaf mutation that declares only one path (exact leaf paths, no subtree prefix)`
- acceptance · `R45-4: _ctl_diff_outcome FLAGS a mutation whose inverse leaves a second defect (genuine reversion, not the untouched baseline)`
- acceptance · `R46-4: _ctl_report_outcome FLAGS a reversion that re-certifies but leaves a residual change (EXACT restoration of the actual mutated state required)`
- acceptance · `R46-6: _ctl_report_outcome FLAGS a no-op mutation (nonempty declared spec required)`
- acceptance · `R46-6: _ctl_report_outcome FLAGS a mutation that does not EXACTLY match the declared leaves (over-declared, not a subset)`
- acceptance · `R47-4: a cache tamper smuggling a second defect beyond the independent declaration is FLAGGED (actual diff exceeds declared)`
- acceptance · `R48-3: a list-length change and a literal 'items[len]' key are DISTINCT structured paths (the old string form collapsed them)`
- acceptance · `R48-3/R49-2: declaring only the length change FLAGS the smuggled literal 'items[len]' key (structured comparison, no render collapse)`
- acceptance · `R48-3: an appended array element is inspected (its index is a path), not merely a length change`
- acceptance · `R48-3: the REAL controlled helper FLAGS an items removal that declares only [len] (the removed element index is its own path)`
- acceptance · `R49-2: an APPENDED cache item carrying a smuggled field is FLAGGED (changed paths equal the declared paths; the declared VALUE does not match)`
- acceptance · `R49-2: the same append WITHOUT the smuggled field matches its declaration and is REJECTED for R36-1 (positive control)`
- acceptance · `R49-2: a STRING path-set declaration is REFUSED by the real helper (rendering is diagnostics-only)`

### Not tagged with a round (general gate / acceptance checks)

- suite · `unit: gate_check: a missing completion sentinel is REJECTED for the absent sentinel -> rejected`
- suite · `unit: gate_check: a crash signature overrides a passing sentinel -> rejected`
- suite · `unit: gate_check: a recorded test failure is REJECTED for the failed count -> rejected`
- suite · `unit: gate_check: an inconsistent passed+failed!=total is REJECTED for the mismatch -> rejected`
- suite · `unit: gate_check: a short suite below the count floor is REJECTED for the floor -> rejected`
- suite · `unit: gate_check: a good log with nonzero exit code is REJECTED for the exit code -> rejected`
- suite · `unit: gate_check: a good run missing the human summary line is REJECTED for the summary line -> rejected`
- acceptance · `extension imports (installed+enabled)`
- acceptance · `27 checks registered`
- acceptance · `Save Baseline operator registered ::`
- acceptance · `Export JSON operator registered ::`
- acceptance · `label(UNKNOWN) == "Couldn't verify"`
- acceptance · `saved disposable .blend (Windows path)`
- acceptance · `baseline path is next to the .blend (Windows)`
- acceptance · `Save Baseline created the external sidecar`
- acceptance · `Save Baseline left the .blend byte-identical ::`
- acceptance · `baseline JSON valid + schema recorded`
- acceptance · `#26 PASS right after Save Baseline`
- acceptance · `#26 WARNING after a tracked setting change`
- acceptance · `Save Baseline refuses silent overwrite (CANCELLED + preserved)`
- acceptance · `Save Baseline replaces on explicit overwrite`
- acceptance · `B2: direct CAPTURE refuses silent overwrite (CANCELLED + preserved)`
- acceptance · `Export JSON is valid JSON ::`
- acceptance · `Export JSON keeps machine token UNKNOWN ::`
- acceptance · `Export JSON never emits the display word 'Couldn't verify' ::`
- acceptance · `Export JSON has 27 checks`
- acceptance · `#26 'Couldn't verify' has reason + next action`
- acceptance · `ordinary scan writes no new files`
- acceptance · `ordinary scan leaves the .blend unchanged ::`
- acceptance · `CLI --help -> exit 3 (Windows) ::`
- acceptance · `CLI bad arg -> exit 3 (Windows) ::`
- acceptance · `NONEMPTY disk-backed cache: the production sizer measures real .bphys files to the exact byte total, two independent reads AGREE on that nonzero figure, the builder emits a measured block, and a float tamper breaks the a`
- acceptance · `LIVE datablock -> on-disk binding (external disk cache, INDEPENDENTLY-named planted frames): the production derivation matches the independent prefix/dir/index AND the REAL enumerate_caches binds the live datablock to th`
- acceptance · `DEFAULT-location point-cache derivation: _point_cache_dir_and_prefix returns the INDEPENDENTLY-expected blendcache_<base> dir and HEX(name) prefix (the default-location binding derivation, checked independently) (R43-5)`
