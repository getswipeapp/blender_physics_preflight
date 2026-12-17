# SEC-01 fix: a scanned file's own Python never runs (2026-12-14)

**Branch:** `rpf-sec01-fix`, built on the Expanded candidate `ebb820a`.
**Authorization:** Keith, 2026-12-14 ("Yes, build it"). Merge and publication are not authorized.
**Not in this branch:** GUARD-01 permanence (still Keith's decision) and the other fixes made since `ebb820a` on the development branch (for example RPF-12-W).

## The gap

The audit (`research/SEC01_LAUNCH_AUDIT.md` on `rpf-guard02r-rpf16`, 12/12 CI) found three places where a scanned `.blend` could run its own Python if the user's "Auto Run Python Scripts" preference was on:

| # | Path | Where |
|---|---|---|
| B1a | Batch worker, installed (render-farm) case | `failsafe/batch.py` `build_child_argv` |
| B2 | `--batch <folder> --in-process` | `failsafe/cli.py` `open_mainfile` |
| B4 | Documented single-file command `blender -b f.blend --python-expr …` | README, `cli.py` docstring and `--help` |

The source-tree worker (B1b) and the GUARD-01 isolated child (B3) were already safe.

## The fix

| Path | Change |
|---|---|
| B1a and B1b | Every worker argv is `blender -b -Y <file> …`. `-Y` (`--disable-autoexec`) comes before the file. |
| B2 | `bpy.ops.wm.open_mainfile(filepath=f, load_ui=False, use_scripts=False)`. This holds even when the parent was started without `-Y`. |
| B4 | Every documented command passes `-Y` before the file: README, the `cli.py` docstring, `--help` and `research/CACHE_PORTABILITY_MANIFEST.md`. Failsafe can't protect this path itself, because Blender opens the file before any Failsafe code runs. The README says so. |
| Acceptance harness | `certification/ci/win_acceptance.py` runs the single-file command the documented way, with `-Y` before the file. |

`failsafe/scene_eval.py` (GUARD-01) is unchanged. It was already proven safe, and its isolated child relies on the evaluator's behaviour.

## Regression tests (`sec01_regression_tests`, 14 cases)

Every case runs for real, on every CI version and OS, with an isolated user configuration that has auto-run **ON**. The scanned file carries a registered text block and a Python driver that each write a marker file only if they run.

- **Setup and control:** the preferences really are ON, and `-y` runs both payloads, so the payload is live.
- **Batch worker:**
  - every argv variant (installed or source tree, strict, verify-hashes) passes `-Y` before the file and never `-y`;
  - the installed argv runs nothing;
  - the source-tree worker, through the real `scan_file_isolated`, runs nothing and still produces a scan summary.
- **`--in-process` batch, started without `-Y`:** runs nothing, and still scans `armed.blend`.
- **Documented command:**
  - control: without `-Y`, Blender runs both payloads before Failsafe starts;
  - with `-Y`: nothing runs, and Failsafe still prints its JSON report;
  - a static check confirms every documented `blender -b` line passes `-Y`.
- **GUARD-01 child, through the real `evaluate` argv:** runs nothing, and answers.

**Mutation checks:** each of these reverted changes fails cases.

| Reverted change | Cases that fail |
|---|---|
| `-Y` removed from the worker argv | argv check and installed worker |
| `use_scripts=False` removed | in-process batch |
| `-Y` removed from one README line | documented-command check |

## Residual risk (unchanged from the audit)

Opening a file with `-Y` or `use_scripts=False` still evaluates driver expressions that Blender's own secure evaluator whitelists. Those are restricted functions, not arbitrary code. The GUARD-01 child avoids even that by appending the data and muting Python drivers.

## Evidence

The local run and the CI run IDs are recorded in the commit that adds this file and in the review ledger.
