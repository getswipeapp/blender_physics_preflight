# SEC-01 audit: every Blender launch and every `.blend` load (2026-12-13)

**Status:** audit only. Nothing is fixed here, and no frozen candidate changed. When to fix (and inside which candidate) is the owner's decision. ChatGPT's recommendation is to fold the fix into a new AUTO-05 + security candidate. It is pending Keith's approval and is recorded in the ledger as relayed text.

## Method

These tests run for real (`sec01_audit_tests`, 11 cases, on the development branch `rpf-guard02r-rpf16`).

**Setup**
- Each run uses an isolated user configuration (`BLENDER_USER_CONFIG`) with **"Auto Run Python Scripts" ON**, which is the worst case for a user's preferences.
- The scanned file carries two payloads. Each one writes a marker file only if it actually runs:
  - a **registered text block** (`use_module = True`);
  - a **Python driver** whose expression is outside Blender's secure-evaluator whitelist.

**Positive control.** `-y` (force auto-run on) runs both payloads. This proves the payload is live, so "nothing ran" is a real result and not a vacuous one.

**Mutation check.** Changing the GUARD-01 child to open the snapshot without `--factory-startup` makes 2 audit cases fail. The fault is caught.

**Local run:** 5.2.3 macOS, 1333/1333, gate PASS. CI runs on every supported version and OS (see the inventory).

## Boundaries found in product code

| # | Boundary | Where | Auto-run ON result | Status |
|---|---|---|---|---|
| B1a | Batch worker, installed case (`blender -b <file> --python-expr …`, no `-Y`, no `--factory-startup`) | `failsafe/batch.py` `build_child_argv` | **Text block and driver RUN** | **OPEN (SEC-01 as reported)**. `batch.py` is frozen under AUTO-05 |
| B1b | Batch worker, source tree (`--factory-startup`) | same | nothing runs | safe |
| B2 | `--batch <folder> --in-process`: `bpy.ops.wm.open_mainfile(filepath=f, load_ui=False)` inside the caller's Blender | `failsafe/cli.py` (present since `599463b`; in AUTO-05, Foundations and Expanded) | **Text block and driver RUN** | **OPEN. NEW scope, beyond the original SEC-01 report** |
| B3 | GUARD-01 isolated child (`-b --factory-startup`, empty session, snapshot **appended**, Python drivers muted) | `failsafe/scene_eval.py` `evaluate` (real argv, environment changed only) | nothing runs; the child answered | safe |
| B4 | Documented single-file command `blender -b shot.blend --python-expr "…cli.main()"` (README, `cli.py` docstring and `--help`) | docs; Blender opens the file **before** any Failsafe code runs | **Text block and driver RUN** | **OPEN. NEW scope.** Failsafe cannot prevent it after the fact, so the fix is to document `-Y` |
| — | Interactive add-on | the file is already open in the user's own session | Failsafe adds no load | out of scope (the user's trust decision) |
| — | Snapshot write (`save_as_mainfile(copy=True)`) | `scene_eval.write_snapshot` | writes data only | safe |
| — | In-process driver trust (`pure_expression`) | `scene_eval.py` | `ast.parse` only, **never evaluated** | safe |
| — | Search for `pickle`/`marshal`/`yaml.load`/`eval`/`exec`/`runpy`/`importlib` in `failsafe/` | — | only a `__import__("re")` constant in `cli.py` | none |

## Fix mechanisms

All of these were proven on 5.2.3 locally. The FIX-MECHANISM cases in `sec01_audit_tests` re-prove them on every CI version.

- **`-Y` before the file:** stops both payloads. Fixes B1a and the documented command (B4).
- **`-Y` on the parent of an in-process batch:** stops both payloads. Needs no code change, so it is a user-side mitigation for B2.
- **`bpy.ops.wm.open_mainfile(..., use_scripts=False)`:** stops both payloads even with auto-run ON. This is the code fix for B2.

## Residual risk

When Blender opens a file (B1a after the fix, B2 after the fix, B4 with `-Y`), it still evaluates driver expressions that its own *secure* evaluator whitelists, which are restricted functions only. This is not arbitrary code. GUARD-01's append-and-mute design avoids even that for the isolated evaluation. It is recorded here so a reviewer can challenge it.

## What the fix would touch (for the owner's timing decision)

- **`batch.py`:** `-Y` in every worker argv (AUTO-05 scope).
- **`cli.py`:** `use_scripts=False` in the in-process open. `cli.py` is also changed in the Foundations and Expanded candidates, so the fix touches three review scopes.
- **README, `cli.py` docstring and `--help`:** add `-Y` to the documented command.
- **Tests:** the 3 runtime TRIPWIRE cases flip to "nothing runs" regressions. The argv-only tripwire in `followup_tripwire_tests` is replaced.
