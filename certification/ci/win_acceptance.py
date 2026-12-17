# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows functional acceptance (HEADLESS) for the INSTALLED Failsafe extension.

This is NOT a GUI acceptance test — it exercises the add-on's real operators and
code paths headlessly on Windows, to prove installation, registration, the
external baseline, JSON export, "Couldn't verify" wording, CLI exit codes (via a
real child process) and read-only safety all work with Windows paths.

Run WITHOUT --factory-startup so the installed extension is enabled:
  blender -b -P certification/ci/win_acceptance.py

Exits 0 if every check passes, 1 otherwise. Uses only disposable fixtures in a
temp dir.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

import bpy

# The shared certification verdict helpers live in tests/gate_check.py; reuse
# valid_cli_report so the Windows CLI acceptance uses the exact same fail-closed
# report check the suite regression-tests (R20-1).
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "tests") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "tests"))
import gate_check
# R53-2: the acceptance's stdout IS a certification log — explicit UTF-8, independent
# of the OS locale (the gate reads it as strict UTF-8).
gate_check.utf8_stdio()
import mutation_decl as md  # R49-2: shared structured declarations
from mutation_decl import P, K, I, LEN, GONE, Mutation  # noqa: E402

MOD = "bl_ext.user_default.failsafe"
results = []  # (name, ok, detail)

# R19-2: the acceptance run declares its own fixed inventory, independent of what
# actually ran, exactly like the main suite (R18-1). The success path performs
# this many checks; a run that reaches the summary with a different count (e.g. a
# 0/0/0 or a short early-return run) emits ok=no and the gate rejects it, so the
# ", 0 failed," marker can no longer bless a shortened acceptance. Re-baseline by
# counting the check() calls on the success path if acceptance checks change.
# R21 added two CLI regressions (crash-after-write; zero-result scan) and reworked
# the clean-scan check, taking the success-path count from 26 to 28.
# R22 added two more (partial scan; internal check error) -> 30.
# R23 added two more (invocation proof; omitted-invocation repro) -> 32.
# R24 added two more (child-invoked-only-subset; child-suppressed-results) -> 34.
# R25 replaced the count-based suppress check with exact-findings checks
# (status-substitution; incomplete per-id evidence) -> 35.
# R26 added three verdict-consistency repros (overall / per-check status /
# summary distribution lies) -> 38.
# R27 added a customer-facing display-lie repro -> 39.
# R28 added metadata-fail-closed + missing-field + blender/file provenance
# repros -> 43.
# R29 added file-identity (not basename) + absent-provenance + cache false-zero
# (real failure honesty + unverified-zero rejection) repros -> 47.
# R30 added cache size-measurement honesty (false-zero rejection; verified-total-
# over-unmeasured rejection; honest-unknown acceptance; honest two-axis schema) +
# _same_file missing-path identity repros -> 52.
# R31 added cache partial-measurement honesty: measured/unmeasured fields must
# agree with the item null-byte counts (two contradiction rejections + one honest
# partial-unknown acceptance), plus a direct installed cache_inspect size-helper
# repro (one/all per-file stat failures -> None; 0-byte -> measured zero) -> 56.
# R32 added orphaned-cache + symlink size honesty: a direct installed repro of
# scan_orphans_in_dir / _dir_size (failed orphan size -> unknown, detection stays
# independent of size, 0-byte orphan measured) + a gate tamper rejecting a null
# (non-integer) unmeasured count in certification mode (R32-2) -> 58.
# R33 made symlinked cache files read as UNKNOWN (not target size presented as
# reclaimable) and removed the symlink-test fail-open: +1 check proving a forced
# os.symlink failure is reported uncreatable (never fabricated), and the existing
# symlink/orphan check now requires a REAL symlink (symlink size None, external
# symlink orphan reclaimable None) or FAILS as untested -> 59.
# R34 closed the point-cache symlink path (getsize followed the link) and the
# hardlinked-orphan reclaimable overpromise: +1 installed-build check (owned
# point-cache symlink -> unknown, regular frame measured, hardlinked orphan
# reclaimable unknown, forced os.link failure not fabricated) -> 60.
# R35 stopped presenting logical bytes as guaranteed reclaimable space: +1
# installed-build check (an unknown/zero hard-link count withholds the size rather
# than assuming single-link; a confirmed single link is still measured; a sparse
# orphan's logical size is reported; the customer size sentence states a LOGICAL
# size with a "may be less" caveat and never promises reclaimable space) -> 61.
# R36 anchored the cache inventory to child-recorded evidence: +3 checks (the real
# report's cache_disk_usage is anchored to the recorded inventory [positive]; a
# report that swaps its inventory for a fabricated internally-consistent empty one
# is REJECTED on the anchor; a scan with no recorded cache evidence is REJECTED
# fail-closed in certification mode) -> 64.
# R37 rejects a malformed cache item (non-dict, or a dict with a missing/wrong-typed
# field) instead of silently dropping it: +2 checks (a child that appends a non-dict
# item, and one that appends a string item, to cache_disk_usage.items after the scan
# — evidence intact — are both REJECTED) -> 66.
# R38 rejects a non-list cache_disk_usage.items (the gate once coerced null/{}/""/
# missing to []) by SCHEMA, independently of the R36-1 anchor: +3 checks (a report
# that nulls items with evidence intact is REJECTED and the anchor disagrees; a
# report+evidence pair that BOTH null items — anchor MATCHES — is still REJECTED by
# the schema gate; and an UNPINNED production CLI smoke confirms the real build emits
# the certified shape and self-anchors without the harness pin) -> 69. (The R32-2
# installed repro was also corrected to actually exercise the gate — it previously
# crashed the child via a module-subscript typo and passed on the empty report — but
# that fixes an existing check, it does not add one.)
# R39 adds: (a) FOUR R39-1 checks — a report+evidence pair both carrying a malformed
# summary total (a float total_bytes 0.9 / -0.2, a string known_subtotal_bytes "0",
# a missing known_subtotal_bytes), anchor MATCHING, is still REJECTED by the schema
# gate (the gate once compared int(tot)/int(known), coercing these to a matching 0);
# (b) THREE R39-2 self-tests of the hardened _tamper helper — a crashed child and an
# unrelated rejection each FAIL a targeted negative test, while a correctly-targeted
# tamper PASSES; (c) ONE nonempty-disk-backed-cache smoke strengthening the R39 NOTE
# (the production sizer measures real .bphys bytes, two independent reads agree on the
# nonzero figure, a float tamper breaks the anchor) -> 77. (Every prior _tamper call
# is now also asserted to reject FOR ITS INTENDED RULE, not merely to reject — that
# hardens existing checks, it does not add any.)
# R40 adds: (a) FOUR R40-1 checks — report fields OTHER than the cache totals are also
# COUNTS/IDENTIFIERS that must be exact types: a schema=true (True == 1), a check
# id=true (hash(True) == hash(1), impersonating id 1), a float summary count, and a
# DROPPED zero-valued summary bucket (defaulted to 0) are each REJECTED for R40-1; and
# (b) ONE R40-2 discriminating self-test — a child whose report has checks=[] AND
# blender="9.9.9", targeting R28-2, does NOT satisfy the targeted test even though the
# gate correctly cites R28-2, because the hardened _tamper now requires a COMPLETE,
# otherwise-valid report (27 checks) + complete invocation/findings evidence, not merely
# a parseable one -> 82. (The _tamper helper itself was hardened for R40-2; that
# strengthens every existing _tamper call, it does not add any.)
# R41 adds: TWO R41-1 checks — a check IDENTIFIER in the child's INVOCATION evidence
# must be a REAL int, never a bool/float: replacing the genuine scan's invoked id 1
# with ``true`` (True == 1, hash(True) == hash(1)) or ``1.0`` (1.0 == 1) is REJECTED
# for R41-1 (and surfaces the displaced id as "never invoked"), while the honest
# baseline certifies -> 84. (R41-2 additionally HARDENS every existing direct negative
# assertion here — v_rd / v_su / v_mi / v_dc / v_bad / v_cr / v_em / v_pt / v_ie /
# v_skip — to require its INTENDED rule in the rejection reasons; that strengthens
# existing checks, it does not add any.)
# R42 adds: SIX checks — (R42-1) a report swapping a finding's null object/hint for ""
# is REJECTED for R25-1 (exact, type/null-preserving findings match); (R42-2) a
# findings-evidence key aliased "1"->"01" and "1"->" 1 " is REJECTED for R42-2
# (canonical id keys only); (R42-3) a cache claiming measured=False with nothing
# unmeasured, and a successful enumeration carrying an error field, each REJECTED for
# R42-3 (anchor MATCHES); (R42-5) the LIVE datablock -> on-disk binding, driven
# end-to-end via an EXTERNAL disk cache over planted frames, measures the exact nonzero
# byte total — the binding the planted-.bphys component smoke could not exercise -> 90.
# R43 adds: ELEVEN checks — (R43-1) a report that drops a finding's "hint" key, and one
# that replaces a finding dict with a raw array, each REJECTED for R43-1 (finding-shape
# gate, independent of evidence); (R43-2) an EXTRA findings-evidence key past the registry and an
# extra meta key past the registry each REJECTED for R43-2 (exact registry key set); (R43-3) a
# successful enumeration carrying a FALSY error key (null/false/0/""/[]) — five values —
# each REJECTED for R43-3; (R43-4) the schema=true+blender double-defect FLAGGED through
# the REAL controlled helper (clean single passes, double-defect fails reversion); and
# (R43-5) the DEFAULT-location derivation checked independently -> 101. (R43-4 also
# CONVERTS five report-field tampers — overall / blender / file / schema / id — to the
# controlled _ctl_report helper with reversion validation; and R43-5 re-plants the
# live-binding fixture under an INDEPENDENTLY-computed prefix/dir/index so a derivation
# bug cannot be masked. Those strengthen existing checks, they do not add any.)
# R44 adds: FOUR checks — (R44-3) a top-level error=null key is REJECTED for R44-3;
# (R44-4) a findings-evidence LIST and a meta-evidence LIST are each REJECTED for R44-4
# (container type validated, not dict()-coerced); (R44-5) a NUMERIC display matching in
# report+meta is REJECTED for R44-5 -> 105. (R44-1 COMPLETES the controlled migration:
# every report/evidence/cache tamper now runs through the controlled helpers
# [_ctl_report with reversion, or _ctl_diff_outcome with single-cause path-prefix
# confinement] — no uncontrolled _tamper remains except the R39-2/R40-2 completeness
# self-tests; and R44-2 adds the TYPE-SENSITIVE single-cause path-diff so a both-
# mutated+both-reverted double-defect is FLAGGED. Those strengthen existing checks.)
# (R45..R48 took the count 105 -> 118; see research/FLUID_GN_CACHE_NOTES.md.)
# R49 adds SIX checks — (R49-2) an appended cache item carrying a smuggled field is
# FLAGGED by the value-carrying declaration, its clean twin is the positive control,
# and a string path-set declaration is REFUSED by the real helper; (R49-3) the
# exit-code sidecar reader's absent/canonical/garbled classification + gate rejection,
# null-vs-absent declared code on the genuine report, and an explicit-null provenance
# envelope rejected as malformed -> 124. (R49-2 also MIGRATES every controlled negative
# in this file to structured, value-carrying Mutation declarations from the shared
# tests/mutation_decl.py; that strengthens existing checks, it does not add any.)
# (R50 added no acceptance checks.)
# R51 adds SIX checks — (R51-1) ONE schema-foreign key on the genuine certifying pair —
# report top level, a report check, the evidence envelope, provenance, a meta entry —
# each REJECTED for R51-1 through the controlled helper (five); (R51-2) a ZWSP/NBSP-
# prefixed contradictory ACCEPT_DONE beside the genuine record is REJECTED as malformed
# while the genuine record alone is accepted (one) -> 130.
# R52 adds THREE checks — (R52-1) through the single-source adapter an envelope
# missing its cache field and an emptied envelope are each REJECTED (controlled, two);
# at the shared validator, honest envelope accepted while {} / schema=false /
# invocations-short envelopes beside unchanged arguments are rejected (one) -> 133.
# R53 adds THREE checks — (R53-1) the REAL gate CLI under a non-UTF-8 locale accepts an
# honest acceptance log and rejects U+2028/NBSP/ZWSP-hidden contradictory ACCEPT_DONE
# records (one) and an invalid-UTF-8 log (one); (R53-2) a Blender CLI child's stdout
# is UTF-8 and is decoded strictly (one) -> 136.
# R54 adds TWO checks — a REAL Blender producer captured as raw bytes by
# tests/capture_raw.py: honest log accepted / one invalid UTF-8 byte rejected (one); the
# raw capture keeps the child's bytes exactly and passes its exit code through (one)
# -> 138.
# AUDIT-01 adds THREE: the installed --file protected scan reports (one) and leaves
# the project byte-identical (one); a file opened on Blender's command line is not
# scanned (one).
EXPECTED_ACCEPT_CHECKS = 147

# R22-1: the saved cloth fixture structurally guarantees these registered checks
# EXECUTE (reach a non-N/A verdict), so a scan that ran fewer (e.g. engine.run_all
# returning a single Result) is rejected — a 27-entry report never proves these
# ran. Grounded in the real CLI-child scan on 5.2.3, which executes
# {1, 7, 8, 9, 17, 26}; this is the stable, structurally-forced subset:
#   #1  Scale and rotation are applied   -> runs for every object
#   #7  Cloth/soft body has a collider   -> runs because the fixture has a CLOTH
#                                           modifier (proves the physics path ran)
#   #8  No negative or inherited scale   -> runs for every object
#   #26 Tracked settings vs baseline     -> always runs (UNKNOWN without a baseline)
CLOTH_REQUIRED_IDS = frozenset({1, 7, 8, 26})


def _safe(detail):
    """Redact crash-signature substrings from a diagnostic string before it is
    printed. A PASSING crash/exit-0 regression legitimately REPORTS that it found
    a traceback; echoing the raw signature verbatim would otherwise plant it in
    the acceptance log, where the gate's own log-level crash-signature scan would
    then (falsely) reject the whole run. Keeps the gate's safety net intact while
    letting the regression say what it caught."""
    s = str(detail)
    for sig in gate_check.CRASH_SIGNATURES:
        s = s.replace(sig, sig.split()[0] + "<redacted>")
    return s


def check(name, ok, detail=""):
    detail = _safe(detail)
    results.append((name, bool(ok), detail[:120]))
    print(("PASS" if ok else "FAIL"), "-", name, "::", detail[:120])


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def main():
    print("Windows functional acceptance — Blender", bpy.app.version_string)
    print("Platform:", sys.platform, "| binary:", bpy.app.binary_path)

    # --- install / registration ---------------------------------------------
    # Ensure the installed extension is ENABLED in THIS (background) process, so
    # its register() runs and the operators exist. `blender -b` does not reliably
    # auto-enable it unless the installing process saved userprefs; enabling here
    # makes the check deterministic (a real GUI install enables it the same way).
    import addon_utils
    try:
        addon_utils.enable(MOD, default_set=False, persistent=True)
    except Exception as e:
        print("addon_utils.enable note:", repr(e))

    import importlib
    try:
        pkg = importlib.import_module(MOD)
        eng = importlib.import_module(MOD + ".engine")
        bl = importlib.import_module(MOD + ".baseline")
        installed = True
    except Exception as e:
        check("extension imports (installed+enabled)", False, repr(e))
        _finish()
        return
    check("extension imports (installed+enabled)", installed, os.path.dirname(pkg.__file__))
    check("42 checks registered", len(eng.CHECKS) == 42, len(eng.CHECKS))
    check("Save Baseline operator registered", hasattr(bpy.types, "FAILSAFE_OT_save_baseline"))
    check("Export JSON operator registered", hasattr(bpy.types, "FAILSAFE_OT_export_json"))
    check('label(UNKNOWN) == "Couldn\'t verify"',
          eng.label(eng.Status.UNKNOWN) == "Couldn't verify",
          eng.label(eng.Status.UNKNOWN))

    # --- disposable cloth fixture, saved to a temp .blend -------------------
    # NB: never read_factory_settings here — it resets preferences and DISABLES
    # the installed extension. Just clear the current scene's objects instead.
    d = tempfile.mkdtemp(prefix="failsafe_win_")
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    # Render-ready baseline (checks #28-#32): a scene camera and an output folder
    # of its own, so this physics fixture is judged on physics, not on a missing
    # camera.
    _cam = bpy.data.objects.new("FS_Camera", bpy.data.cameras.new("FS_Camera"))
    bpy.context.scene.collection.objects.link(_cam)
    bpy.context.scene.camera = _cam
    bpy.context.scene.render.filepath = os.path.join(d, "render_out", "frame_")
    me = bpy.data.meshes.new("ClothM")
    ob = bpy.data.objects.new("Cloth", me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new(name="Cloth", type="CLOTH")
    blend = os.path.join(d, "win fixture.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    check("saved disposable .blend (Windows path)", os.path.isfile(blend), blend)

    # --- external baseline: create, .blend untouched, Windows path ----------
    bpath = bl.default_baseline_path()
    check("baseline path is next to the .blend (Windows)",
          bool(bpath) and bpath.endswith(".failsafe-baseline.json"), bpath)
    if os.path.isfile(bpath):
        os.remove(bpath)
    before = sha(blend)
    bpy.ops.failsafe.save_baseline('EXEC_DEFAULT', overwrite=False)
    after = sha(blend)
    check("Save Baseline created the external sidecar", os.path.isfile(bpath), bpath)
    check("Save Baseline left the .blend byte-identical", before == after)
    try:
        with open(bpath, encoding="utf-8") as _bfh:   # R53-2: explicit UTF-8
            bdata = json.load(_bfh)
        check("baseline JSON valid + schema recorded",
              bdata.get("kind") == "baseline" and "schema" in bdata, bdata.get("schema"))
    except Exception as e:
        check("baseline JSON valid + schema recorded", False, repr(e))

    # --- #26: PASS now, WARNING after a tracked setting changes -------------
    def worst26():
        res = eng.run_all(bpy.context)
        sev = {eng.Status.FAIL: 4, eng.Status.WARNING: 3, eng.Status.UNKNOWN: 2,
               eng.Status.NA: 1, eng.Status.PASS: 0}
        best = None
        for r in res:
            if r.check_id == 26 and (best is None or sev[r.status] > sev[best]):
                best = r.status
        return best
    check("#26 PASS right after Save Baseline", worst26() == eng.Status.PASS, worst26())
    mod.settings.mass = mod.settings.mass + 0.5
    check("#26 WARNING after a tracked setting change",
          worst26() == eng.Status.WARNING, worst26())

    # --- overwrite guard: no-overwrite preserves, overwrite replaces --------
    h0 = sha(bpath)
    r1 = bpy.ops.failsafe.save_baseline('EXEC_DEFAULT', overwrite=False)
    check("Save Baseline refuses silent overwrite (CANCELLED + preserved)",
          "CANCELLED" in r1 and sha(bpath) == h0, list(r1))
    r2 = bpy.ops.failsafe.save_baseline('EXEC_DEFAULT', overwrite=True)
    check("Save Baseline replaces on explicit overwrite",
          "FINISHED" in r2 and sha(bpath) != h0, list(r2))

    # --- B2: direct CAPTURE must NOT force an overwrite (review blocker) -----
    # A baseline exists now; a direct (EXEC_DEFAULT) cache-hash CAPTURE without the
    # overwrite opt-in must refuse and leave the sidecar byte-identical.
    hb2 = sha(bpath)
    rc = bpy.ops.failsafe.cache_hash('EXEC_DEFAULT', mode='CAPTURE',
                                     overwrite=False)
    check("B2: direct CAPTURE refuses silent overwrite (CANCELLED + preserved)",
          "CANCELLED" in rc and sha(bpath) == hb2, list(rc))

    # --- Export JSON: valid, machine UNKNOWN kept, display word absent ------
    for t in list(bpy.data.texts):
        if t.name.startswith("failsafe_report"):
            bpy.data.texts.remove(t)
    bpy.ops.failsafe.export_json()
    txt = next((t for t in bpy.data.texts if t.name.startswith("failsafe_report")), None)
    blob = txt.as_string() if txt else ""
    try:
        jd = gate_check._loads_strict(blob)  # R45-3: reject duplicate keys
        jok = True
    except Exception:
        jd, jok = {}, False
    check("Export JSON is valid JSON", jok)
    check("Export JSON keeps machine token UNKNOWN",
          "UNKNOWN" in (jd.get("summary") or {}))
    check("Export JSON never emits the display word 'Couldn't verify'",
          "Couldn't verify" not in blob)
    check("Export JSON has 42 checks", len(jd.get("checks", [])) == 42, len(jd.get("checks", [])))

    # --- "Couldn't verify" carries reason + next action --------------------
    os.remove(bpath)  # no baseline -> #26 UNKNOWN with reason+hint
    res = eng.run_all(bpy.context)
    u26 = [r for r in res if r.check_id == 26 and r.status == eng.Status.UNKNOWN]
    check("#26 'Couldn't verify' has reason + next action",
          bool(u26) and u26[0].message.strip() and (u26[0].hint or "").strip(),
          (u26[0].message[:40] if u26 else "no unknown"))

    # --- read-only: a scan writes no files, .blend unchanged ----------------
    before_files = set(os.listdir(d))
    hb = sha(blend)
    eng.run_all(bpy.context)
    check("ordinary scan writes no new files", set(os.listdir(d)) == before_files,
          sorted(set(os.listdir(d)) - before_files))
    check("ordinary scan leaves the .blend unchanged", sha(blend) == hb)

    # --- CLI exit codes via a REAL child process (Windows) ------------------
    binp = bpy.app.binary_path
    # R53-2: every CLI child emits its stdio as explicit UTF-8, and the parent decodes
    # the captured stdout/stderr as STRICT UTF-8 (text=True alone decoded with the OS
    # locale codec). Invalid UTF-8 from a child raises — a crash, which fails closed.
    _CHILD_UTF8 = ("import sys as _s8\n"
                   "for _f8 in (_s8.stdout, _s8.stderr):\n"
                   "    _f8.reconfigure(encoding='utf-8', errors='backslashreplace') "
                   "if hasattr(_f8, 'reconfigure') else None\n")

    def cli_exit(args):
        expr = _CHILD_UTF8 + "import bl_ext.user_default.failsafe.cli as c; c.main()"
        p = subprocess.run([binp, "-b", "--python-expr", expr, "--"] + args,
                           capture_output=True, encoding="utf-8", errors="strict",
                           timeout=180)
        return p.returncode
    check("CLI --help -> exit 3 (Windows)", cli_exit(["--help"]) == 3)
    check("CLI bad arg -> exit 3 (Windows)", cli_exit(["--nope"]) == 3)

    # AUDIT-01: the INSTALLED extension runs the protected single-file scan
    # (--file): it copies itself into the throwaway folder, scans a copy in a
    # contained Blender, and leaves the project byte-identical. A file Blender
    # opened from its own command line is refused (exit 2, not scanned).
    _pre = {n: sha(os.path.join(d, n)) for n in os.listdir(d)
            if os.path.isfile(os.path.join(d, n))}
    _pf = subprocess.run([binp, "-b", "-Y", "--python-expr", _CHILD_UTF8 +
                          "import bl_ext.user_default.failsafe.cli as c; c.main()",
                          "--", "--file", blend, "--json"], capture_output=True,
                         encoding="utf-8", errors="strict", timeout=900)
    _po = _pf.stdout or ""
    check("AUDIT-01 installed CLI --file: a protected scan with a JSON report",
          _pf.returncode in (0, 1, 2) and '"tool": "failsafe"' in _po and
          '"scanned": false' not in _po and "failsafe_protect_" not in _po,
          (_pf.returncode, _po[-200:], (_pf.stderr or "")[-200:]))
    check("AUDIT-01 installed CLI --file leaves the project folder byte-identical",
          {n: sha(os.path.join(d, n)) for n in os.listdir(d)
           if os.path.isfile(os.path.join(d, n))} == _pre)
    _pr = subprocess.run([binp, "-b", "-Y", blend, "--python-expr", _CHILD_UTF8 +
                          "import bl_ext.user_default.failsafe.cli as c; c.main()",
                          "--", "--json"], capture_output=True, encoding="utf-8",
                         errors="strict", timeout=300)
    check("AUDIT-01 a file opened on Blender's command line is NOT scanned (exit 2)",
          _pr.returncode == 2 and '"scanned": false' in (_pr.stdout or ""),
          (_pr.returncode, (_pr.stdout or "")[-160:]))

    # R20-1 / R21: a clean CLI scan must prove it ACTUALLY RAN, not merely that
    # the child exited 0. On this Blender a --python-expr child that raises still
    # exits 0, so the exit code cannot stand in for "the scan produced a report".
    # Run the scanner in a real child, open the real cloth fixture so checks
    # actually execute, capture its JSON report AND the child's real process
    # result, and require a complete, EXECUTED 27-check report via the shared
    # gate_check.valid_cli_report.
    def _read_declared_code(cp):
        """R49-3: read the child-written exit-code sidecar as an OPTIONAL declaration.
        No file -> gate_check.ABSENT. A file -> SUPPLIED: an int ONLY when its content
        is exactly the canonical decimal the honest child writes (``str(code)``, an
        optional single trailing newline); any other content (" 2", "+2", "02", "2.0",
        "", garbage, unreadable) is returned RAW so the gate rejects it as non-integer
        instead of the parent silently converting it to "no declaration"."""
        if not os.path.isfile(cp):
            return gate_check.ABSENT
        try:
            with open(cp, encoding="utf-8") as _fh:
                _dtxt = _fh.read()
        except (OSError, UnicodeDecodeError) as _e:
            return "<unreadable exit-code sidecar: %s>" % _e
        _dcore = _dtxt[:-1] if _dtxt.endswith("\n") else _dtxt
        if _dcore.isascii() and _dcore.isdigit() and _dcore == str(int(_dcore)):
            return int(_dcore)
        return _dtxt

    def cli_json_child(body_expr, open_blend=None):
        jp = os.path.join(d, "cli_report.json")
        cp = jp + ".code"
        ip = jp + ".inv"
        # Clear the report, exit-code AND invocation sidecars first, so a stale
        # file from a previous child can never stand in for this one's result (a
        # child that writes none must read back as rc=None / empty / no evidence,
        # not a cached value).
        for f in (jp, cp, ip):
            try:
                os.remove(f)
            except OSError:
                pass
        cmd = [binp, "-b"]
        if open_blend:
            # SEC-01: the documented single-file command passes -Y before the file.
            cmd += ["-Y", open_blend]  # Blender opens it before --python-expr runs
        cmd += ["--python-expr", _CHILD_UTF8 + body_expr % jp]   # R53-2
        # R21-1: capture subprocess.run's REAL result. The parent used to discard
        # it and trust only the child-written sidecar, so a child that wrote code=0
        # and then crashed (leaving a traceback on stderr, Blender still exiting 0)
        # was accepted. Return the real returncode and combined stdout+stderr too.
        p = subprocess.run(cmd, capture_output=True, encoding="utf-8",
                           errors="strict", timeout=180)   # R53-2: strict UTF-8
        raw = ""
        if os.path.isfile(jp):
            with open(jp, encoding="utf-8") as fh:
                raw = fh.read()
        # R49-3: distinguish an ABSENT declaration from a MALFORMED one. No sidecar ->
        # ABSENT (nothing declared; the real returncode stays authoritative). A sidecar
        # that exists is a SUPPLIED declaration: it is converted to an int ONLY when it
        # is the exact canonical decimal the honest child writes (str(code), optional
        # trailing newline); anything else (" 2", "+2", "02", "2.0", "", garbage,
        # unreadable) is passed through RAW so the gate rejects it as non-integer.
        # Earlier code turned a garbled sidecar into None, which the gate then read as
        # "no declaration" and skipped the agreement check entirely.
        declared = _read_declared_code(cp)
        # R24-1: the child's OWN execution evidence (ids it invoked + findings it
        # returned per check), recorded inside the SAME process that wrote the
        # report. None when the child did not write it.
        inv = None
        if os.path.isfile(ip):
            try:
                # R45-3/R46-3: decode the evidence sidecar strictly too — reject
                # duplicate keys and nonstandard NaN/Infinity constants, same as the
                # report body.
                inv = gate_check._loads_strict(open(ip, encoding="utf-8").read())
            except Exception:
                inv = None
        child_out = (p.stdout or "") + "\n" + (p.stderr or "")
        return p.returncode, declared, raw, child_out, inv

    # R24-1 / R25-1: instrument the ACTUAL CLI child being certified. Before it
    # runs the scan, wrap every registered check function with a recorder that
    # notes (a) the check was invoked and (b) the EXACT findings it returned
    # ([status, object, message, hint] rows); after the scan write that evidence
    # to a <report>.inv sidecar. valid_cli_scan then certifies the report AND this
    # same-process evidence together, requiring complete per-id evidence and an
    # EXACT per-id findings match — a second independent scan can never stand in,
    # and a dropped or status-swapped finding is caught even when the count is
    # unchanged. ``attack`` runs before the scan (cripple run_all); ``post`` runs
    # after it (tamper with the recorded evidence) so a regression can prove the
    # gate catches each.
    def instrumented_expr(attack="", post=""):
        return (
            "import sys, json\n"
            "import bpy as _bpy\n"
            "import bl_ext.user_default.failsafe.engine as e\n"
            "_inv = []\n_ret = {}\n"
            # PHYS-04c: the recorder is SCENE-AWARE. Each check invocation is recorded
            # under the scene it ran in, and each scene's FINAL results (after the
            # transform guard, as run_scene_checks returns them, before any scene
            # prefix) are recorded per scene. The flat findings evidence is then the
            # exact engine merge of those per-scene results (merge_scene_results).
            "_scn = []\n_sinv = {}\n_sfind = {}\n"
            "def _wrap(mid, fn):\n"
            "    def rec(ctx, mk):\n"
            "        _inv.append(mid)\n"
            "        _sn = getattr(getattr(ctx, 'scene', None), 'name', None)\n"
            "        _sinv.setdefault(_sn, []).append(mid)\n"
            "        out = fn(ctx, mk)\n"
            "        _ret[mid] = [[r.status, r.object_name, r.message, r.hint] "
            "for r in (out or [])]\n"
            "        return out\n"
            "    return rec\n"
            "for _m in e.CHECKS:\n    _m.func = _wrap(_m.id, _m.func)\n"
            "_orsc = e.run_scene_checks\n"
            "def _rsc(ctx, *a, **k):\n"
            "    rs = _orsc(ctx, *a, **k)\n"
            "    _sn = ctx.scene.name\n"
            "    if _sn not in _scn:\n        _scn.append(_sn)\n"
            "    _d = _sfind.setdefault(_sn, {})\n"
            "    for _m in e.CHECKS:\n        _d.setdefault(_m.id, [])\n"
            "    for r in rs:\n"
            "        _d.setdefault(r.check_id, []).append("
            "[r.status, r.object_name, r.message, r.hint])\n"
            "    return rs\n"
            "e.run_scene_checks = _rsc\n"
            + attack +
            # R37 reliability: pin ONE authoritative cache enumeration for BOTH the
            # report and the recorded evidence. The report (via cli._scan_current) and
            # the evidence (via report.cache_usage_evidence) each call
            # cache_inspect.enumerate_caches independently; two separate enumerations
            # could in principle diverge (a cache changing between them) and FALSELY
            # reject an honest report. Enumerate once here, up front, and pin the
            # function to return that single snapshot, so report and evidence are built
            # from identical raw entries and can only differ through tampering — never a
            # re-read. If enumeration genuinely FAILS (e.g. the CACHE_FAIL_ATTACK), the
            # original raising function is left in place so the report still records the
            # honest enumerated:false (never a false zero).
            "import bl_ext.user_default.failsafe.cache_inspect as _cipin\n"
            "try:\n"
            "    _entries_once = list(_cipin.enumerate_caches(_bpy.context.scene))\n"
            "    _cipin.enumerate_caches = (lambda *a, **k: list(_entries_once))\n"
            "except Exception:\n"
            "    pass\n"
            "import bl_ext.user_default.failsafe.cli as c\n"
            "jp = r'%s'\n"
            "code, out = c.run(['--json'])\n"
            # PHYS-04c: the flat findings evidence = the engine's merge of the
            # per-scene results (identical findings reported once; a finding from
            # only SOME scenes gets the "Scene(s) ...: " prefix). One scene passes
            # through unchanged. Scenes whose checks ran without run_scene_checks (an
            # attack that bypasses it) contribute no findings, so it fails closed.
            "if _scn:\n"
            "    _ret = {}\n"
            "    if len(_scn) == 1:\n"
            "        for _mid, _rows in _sfind[_scn[0]].items():\n"
            "            _ret[_mid] = [list(_r) for _r in _rows]\n"
            "    else:\n"
            "        _where = {}\n        _order = []\n"
            "        for _sn in _scn:\n"
            "            for _mid, _rows in _sfind[_sn].items():\n"
            "                _ret.setdefault(_mid, [])\n"
            "                for _r in _rows:\n"
            "                    _k = (_mid, _r[0], _r[1], _r[2], _r[3])\n"
            "                    if _k not in _where:\n"
            "                        _where[_k] = []\n                        _order.append(_k)\n"
            "                    if _sn not in _where[_k]:\n"
            "                        _where[_k].append(_sn)\n"
            "        for _k in _order:\n"
            "            _msg = _k[3]\n"
            "            if len(_where[_k]) < len(_scn):\n"
            "                _msg = e.scene_label(_where[_k]) + _msg\n"
            "            _ret[_k[0]].append([_k[1], _k[2], _msg, _k[4]])\n"
            "_scenes_ev = [{'name': _sn, 'invoked': _sinv.get(_sn, []), "
            "'findings': _sfind.get(_sn, {})} for _sn in "
            "(_scn + [x for x in _sinv if x not in _scn])]\n"
            # R27-1: record the registry's CANONICAL per-check metadata — the
            # customer-facing display for each check's derived status, plus its
            # name/group — straight from the engine, so the gate can reject a
            # report whose display/name/group was rewritten to mislead.
            "_SEV = e.SEVERITY\n"
            "_meta = {}\n"
            "for _m in e.CHECKS:\n"
            "    _rows = _ret.get(_m.id, [])\n"
            "    _st = max((_r[0] for _r in _rows), key=lambda s: _SEV.get(s, -1)) "
            "if _rows else e.Status.NA\n"
            "    _meta[_m.id] = {'display': e.display_name(_m, _st), "
            "'name': _m.name, 'group': _m.group}\n"
            # R28-2: record the child's ACTUAL provenance (the Blender version and
            # the .blend it really had open), so the gate can reject a report that
            # claims a different version or file.
            "_prov = {'blender': _bpy.app.version_string, "
            "'file': _bpy.data.filepath or None}\n"
            # R36-1: record the ACTUAL cache inventory independently (same enumeration
            # the report uses), so the gate can anchor the report's cache_disk_usage to
            # it and reject a post-scan swap of only cache_disk_usage.
            "import bl_ext.user_default.failsafe.report as _rep\n"
            "_cache_ev = _rep.cache_usage_evidence()\n"
            + post +
            "open(jp, 'w', encoding='utf-8').write(out)\n"
            "open(jp + '.inv', 'w', encoding='utf-8').write("
            "json.dumps({'invoked': _inv, 'findings': _ret, 'meta': _meta, "
            "'provenance': _prov, 'cache': _cache_ev, 'schema': 1} "
            "if globals().get('_LEGACY_RECORDER') else "
            "{'invoked': _inv, 'findings': _ret, 'meta': _meta, "
            "'provenance': _prov, 'cache': _cache_ev, 'scenes': _scenes_ev, "
            "'schema': 2}))\n"
            "open(jp + '.code', 'w', encoding='utf-8').write(str(code))\n"
            "sys.exit(code)\n")

    # A child run_all that INVOKES only {1,7,8,26}: the report still lists 27
    # entries, but the child recorded only 4 invocations.
    REDUCED_ATTACK = (
        "def _atk(context, hash_verify=None):\n"
        "    ctx = e.ScanContext(context, hash_verify=hash_verify)\n"
        "    out = []\n"
        "    for meta in e.CHECKS:\n"
        "        if meta.id in (1, 7, 8, 26):\n"
        "            r = meta.func(ctx, e._mk(meta))\n"
        "            if r: out.extend(r)\n"
        "    return out\n"
        "e.run_all = _atk\n")
    # A child run_all that invokes ALL 27 but SWAPS every WARNING finding to PASS
    # after the functions returned: same check ids, same finding counts, altered
    # statuses. The recorder captured the real WARNINGs, so the report disagrees.
    SUBSTITUTE_ATTACK = (
        "_orig = e.run_all\n"
        "def _sub(context, hash_verify=None):\n"
        "    out = _orig(context, hash_verify=hash_verify)\n"
        "    for r in out:\n"
        "        if r.status == e.Status.WARNING:\n"
        "            r.status = e.Status.PASS\n"
        "    return out\n"
        "e.run_all = _sub\n")
    # A child that invoked all 27 but DROPS its recorded evidence for every id
    # outside {1,7,8,26} after the scan: incomplete per-id evidence.
    MISSING_POST = (
        "for _k in list(_ret):\n"
        "    if _k not in (1, 7, 8, 26):\n        _ret.pop(_k)\n")
    # R26-1 tampers: keep the real findings + evidence, but rewrite the report's
    # top-level verdicts. Each must be caught because the verdicts are DERIVED from
    # the recorded findings and must match.
    OVERALL_LIE = ("import json as _j\n_d = _j.loads(out)\n"
                   "_d['overall'] = 'PASS'\nout = _j.dumps(_d)\n")
    STATUS_LIE = ("import json as _j\n_d = _j.loads(out)\n"
                  "for _c in _d['checks']:\n"
                  "    if _c.get('status') == 'WARNING':\n        _c['status'] = 'PASS'\n"
                  "out = _j.dumps(_d)\n")
    SUMMARY_LIE = ("import json as _j\n_d = _j.loads(out)\n_s = _d['summary']\n"
                   "_s['PASS'] = _s.get('PASS', 0) + _s.get('WARNING', 0)\n"
                   "_s['WARNING'] = 0\nout = _j.dumps(_d)\n")

    registry_ids = [m.id for m in eng.CHECKS]
    EXP_BLENDER = bpy.app.version_string

    def _evidence(inv):
        # R46-5: pass the RAW invocation container through — do NOT coerce it with
        # list(). list((inv).get("invoked", [])) silently turned a tampered dict into
        # its KEYS, a string into its CHARACTERS, and raised on null, so a malformed
        # invocation container could mask the genuine evidence (or abort the gate)
        # instead of being rejected. The gate (valid_invocations) validates that
        # ``invoked`` is a JSON array and fails closed otherwise.
        # R42-2 / R44-4: likewise pass findings/meta RAW — neither pre-coercing keys
        # with int(k) (which would collapse an alias like "01" to a real id before the
        # gate could reject it) NOR wrapping with dict() (which would let a JSON ARRAY
        # OF [key,value] PAIRS impersonate the evidence map). The gate validates each
        # container type and the keys itself.
        # R49-3: every envelope field is extracted with the gate's ABSENT sentinel as
        # the default, so a field the child did NOT write reaches the gate as ABSENT
        # while a field it wrote as null reaches it as an explicit (malformed) None —
        # the gate's one optional-declaration classifier tells the two apart.
        # R47-6: this includes the envelope's own schema.
        inv = inv if isinstance(inv, dict) else {}
        _A = gate_check.ABSENT
        ids = inv.get("invoked", _A)
        finds = inv.get("findings", _A)
        meta = inv.get("meta", _A)
        prov = inv.get("provenance", _A)
        cache = inv.get("cache", _A)
        schema = inv.get("schema", _A)
        return ids, finds, meta, prov, cache, schema

    # Certify in FULL certification mode: invocation, exact findings, verdict
    # consistency, registry metadata (require_meta -> fail CLOSED on missing
    # metadata), provenance (the report's blender/file must match what the child
    # really ran and the intended fixture), and the evidence-envelope schema
    # (R47-6). R22..R28 / R47-6.
    def _certify(rc, decl, raw, out, inv, required_ids=None):
        # R52-1: ONE authoritative evidence source. The RAW envelope the child wrote
        # (None if unreadable) is handed to the gate's single-source entry point,
        # which takes every evidence field from it AND validates the envelope itself
        # (closed key set R51-1, completeness + consistency R52-1) — the adapter no
        # longer extracts fields separately, so they cannot diverge from the envelope.
        return gate_check.valid_cli_scan_envelope(
            rc, raw, inv, registry_ids, child_stderr=out,
            declared_code=decl, allowed_codes=(0, 1, 2), required_ids=required_ids,
            require_meta=True, expected_blender=EXP_BLENDER, expected_file=blend,
            require_provenance=True, require_cache_verified=True,
            require_evidence_schema=True,
            # PHYS-04d: certify only the production report schema (2); a report
            # downgraded to schema 1 would shed its scene attribution.
            report_schema=gate_check.REPORT_SCHEMA,
            # PHYS-04c: certify only scene-aware evidence (envelope schema 2), so the
            # report's scenes are bound to what each scene's checks returned.
            scene_evidence=True)

    rc_ok, decl_ok, raw_ok, out_ok, inv_ok = cli_json_child(instrumented_expr(),
                                                            open_blend=blend)
    v_ok = _certify(rc_ok, decl_ok, raw_ok, out_ok, inv_ok,
                    required_ids=CLOTH_REQUIRED_IDS)
    check("CLI child proof: invoked all 27 + exact findings + verdicts + display + "
          "provenance (R22..R28)",
          v_ok.ok, "rc=%s invoked=%s executed=%s missing_ev=%s mismatch=%s; %s"
          % (rc_ok, v_ok.info.get("invoked"), v_ok.info.get("executed"),
             v_ok.info.get("evidence_missing"), v_ok.info.get("findings_mismatch"),
             "; ".join(v_ok.reasons) or "ok"))

    # ---- PHYS-04c: multi-scene CLI certification --------------------------------
    # The same fixture plus a second scene "SimB" holding a cloth with a negative
    # scale (a finding that exists ONLY in SimB). Saved as a copy; the session is
    # left as it was.
    _simb = bpy.data.scenes.new("SimB")
    _nm = bpy.data.meshes.new("NegM")
    _no = bpy.data.objects.new("NegCloth", _nm)
    _no.scale = (-1.0, 1.0, 1.0)
    _no.modifiers.new(name="Cloth", type="CLOTH")
    _simb.collection.objects.link(_no)
    mblend = os.path.join(d, "win multi scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=mblend, copy=True)
    bpy.data.scenes.remove(_simb)
    bpy.data.objects.remove(_no)

    def _mcert(post=""):
        rc_, decl_, raw_, out_, inv_ = cli_json_child(instrumented_expr(post=post),
                                                      open_blend=mblend)
        return gate_check.valid_cli_scan_envelope(
            rc_, raw_, inv_, registry_ids, child_stderr=out_, declared_code=decl_,
            allowed_codes=(0, 1, 2), require_meta=True, expected_blender=EXP_BLENDER,
            expected_file=mblend, require_provenance=True, require_cache_verified=True,
            require_evidence_schema=True, report_schema=gate_check.REPORT_SCHEMA,
            scene_evidence=True), raw_

    v_m, raw_m = _mcert()
    try:
        _dm = json.loads(raw_m)
        _mnames = [x["name"] for x in _dm["scan_scope"]["scenes"]]
        _simb_only = [f for c in _dm["checks"] for f in c["findings"]
                      if f["scenes"] == ["SimB"]]
    except Exception:
        _mnames, _simb_only = [], []
    check("PHYS-04c: an honest MULTI-SCENE CLI scan is CERTIFIED (scene-aware evidence, "
          "per-scene invocations, merged findings, scene fields bound)",
          v_m.ok and len(_mnames) == 2 and "SimB" in _mnames and bool(_simb_only),
          "scenes=%s simb_only=%d -> %s" % (_mnames, len(_simb_only),
                                            "; ".join(v_m.reasons) or "ok"))
    _PRE = "import json as _j\n_d = _j.loads(out)\n"
    _POST_ = "out = _j.dumps(_d)\n"
    _MT = {
        "a scene DROPPED from the report's scan scope": (
            _PRE + "_d['scan_scope']['scenes'] = [x for x in _d['scan_scope']['scenes'] "
            "if x['name'] != 'SimB']\n" + _POST_, "PHYS-04c"),
        "a finding MOVED from SimB to the open scene (fields and prefix consistent)": (
            _PRE + "_o = _d['scan_scope']['scenes'][0]['name']\n"
            "for _c in _d['checks']:\n"
            "    for _f in _c['findings']:\n"
            "        if _f['scenes'] == ['SimB']:\n"
            "            _f['scenes'] = [_o]\n            _f['scene'] = _o\n"
            "            _f['message'] = _f['message'].replace(\"Scene 'SimB': \", "
            "\"Scene '\" + _o + \"': \", 1)\n" + _POST_, "PHYS-04c"),
        "a scene PREFIX STRIPPED from a SimB finding": (
            _PRE + "for _c in _d['checks']:\n"
            "    for _f in _c['findings']:\n"
            "        if _f['scenes'] == ['SimB']:\n"
            "            _f['message'] = _f['message'].replace(\"Scene 'SimB': \", '', 1)\n"
            + _POST_, "PHYS-04d"),
        "a SimB finding re-attributed to every scene (scenes forged)": (
            _PRE + "_all = [x['name'] for x in _d['scan_scope']['scenes']]\n"
            "for _c in _d['checks']:\n"
            "    for _f in _c['findings']:\n"
            "        if _f['scenes'] == ['SimB']:\n"
            "            _f['scenes'] = _all\n            _f['scene'] = None\n"
            "            _f['message'] = _f['message'].replace(\"Scene 'SimB': \", '', 1)\n"
            + _POST_, "PHYS-04c"),
    }
    for _lbl, (_post, _tag) in _MT.items():
        _vt, _rt = _mcert(_post)
        try:
            json.loads(_rt)
            _parsed = True
        except Exception:
            _parsed = False
        check("PHYS-04c tamper: %s is REJECTED (%s)" % (_lbl, _tag),
              _parsed and (not _vt.ok) and any(_tag in r for r in _vt.reasons),
              "; ".join(_vt.reasons)[:300])
    # Reverse run: the pre-PHYS-04c recorder (flat, schema 1) cannot certify an
    # honest multi-scene scan — each check ran once PER SCENE, which the flat proof
    # reads as "invoked more than once" — so before this change multi-scene scans
    # failed closed by construction.
    _vl, _rl = _mcert("_LEGACY_RECORDER = True\n")
    check("PHYS-04c reverse run: the old flat recorder REJECTS an honest multi-scene "
          "scan (it failed closed before this change)",
          (not _vl.ok) and any("more than once" in r for r in _vl.reasons),
          "; ".join(_vl.reasons)[:300])

    # R24-1 repro: invoked only {1,7,8,26} -> rejected on its own evidence.
    rc_rd, decl_rd, raw_rd, out_rd, inv_rd = cli_json_child(
        instrumented_expr(REDUCED_ATTACK), open_blend=blend)
    v_rd = _certify(rc_rd, decl_rd, raw_rd, out_rd, inv_rd,
                    required_ids=CLOTH_REQUIRED_IDS)
    check("CLI child that INVOKED only {1,7,8,26} is REJECTED on its own evidence "
          "for the missing invocations (R24-1)",
          (not v_rd.ok) and any("never invoked" in r for r in v_rd.reasons),
          "invoked=%s -> %s"
          % (sorted(set(_evidence(inv_rd)[0]))
             if isinstance(_evidence(inv_rd)[0], list) else _evidence(inv_rd)[0],
             "; ".join(v_rd.reasons)))

    # R25-1 repro B: WARNING finding swapped to PASS (same count) -> rejected.
    rc_su, decl_su, raw_su, out_su, inv_su = cli_json_child(
        instrumented_expr(SUBSTITUTE_ATTACK), open_blend=blend)
    v_su = _certify(rc_su, decl_su, raw_su, out_su, inv_su)
    check("CLI child that SWAPPED a WARNING finding to PASS (same count) is REJECTED "
          "for the findings mismatch (R25-1)",
          (not v_su.ok) and any("R25-1" in r for r in v_su.reasons)
          and bool(v_su.info.get("findings_mismatch")),
          "mismatch=%s -> %s"
          % (v_su.info.get("findings_mismatch"), "; ".join(v_su.reasons)))

    # R25-1 repro A: findings evidence recorded for only {1,7,8,26} -> rejected.
    rc_mi, decl_mi, raw_mi, out_mi, inv_mi = cli_json_child(
        instrumented_expr(post=MISSING_POST), open_blend=blend)
    v_mi = _certify(rc_mi, decl_mi, raw_mi, out_mi, inv_mi)
    check("CLI child with incomplete per-check findings evidence is REJECTED for "
          "the missing evidence (R25-1)",
          (not v_mi.ok) and any("R25-1" in r for r in v_mi.reasons)
          and bool(v_mi.info.get("evidence_missing")),
          "missing_ev=%s -> %s"
          % (v_mi.info.get("evidence_missing"), "; ".join(v_mi.reasons)))

    # Honest evidence, but one report field is tampered — each must be REJECTED
    # FOR THE INTENDED REASON (R39-2).
    #
    # The old body was ``check(label, not v_.ok, ...)``: ANY rejection satisfied a
    # targeted negative test, so a crashed child (empty/unparseable report), a
    # missing report, or an UNRELATED gate rule all counted as success — the exact
    # failure class that let the broken R32-2 test pass after its child crashed
    # before writing a report. This hardened helper additionally proves, for every
    # targeted negative test:
    #   (1) the child COMPLETED and wrote a PARSEABLE JSON report — ``out`` is
    #       non-empty and ``json.loads`` succeeds — so a crash cannot pass;
    #   (2) the INTENDED gate rule fired — the ``Rnn-n`` id the label already ends
    #       in appears verbatim in the rejection reasons. A no-op tamper would
    #       CERTIFY (``v_.ok`` True) and fail here; an UNRELATED rejection carries a
    #       different id and fails here. (The gate may ALSO cite other true reasons,
    #       e.g. the R36-1 anchor when a cache tamper diverges from the evidence;
    #       requiring the intended id among them is what makes the test specific.)
    # The self-tests below prove on this very build that a crashed child, an
    # unrelated rejection, AND a report broken in an unrelated way (R40-2) all FAIL
    # this helper's acceptance condition.
    #
    # R40-2: requiring only (parseable + intended rule in reasons) still let a report
    # broken in an UNRELATED way pass a targeted test — e.g. a child whose report has
    # checks=[] AND blender="9.9.9", targeting R28-2: the gate correctly cites R28-2
    # (the version lie), but the report is NOT a complete, otherwise-valid scan (it
    # has zero checks), so R28-2 is not the thing that would single-handedly have
    # caused the rejection. The hardened helper now additionally proves the negative
    # test is COMPLETE:
    #   (1) the child COMPLETED and wrote a PARSEABLE JSON report;
    #   (2) a VALID process outcome — the real exit is an accepted verdict and the
    #       child left no crash signature;
    #   (3) a COMPLETE, otherwise-valid report — tool marker, a checks array of
    #       EXACTLY 27 dicts whose ids are the full registry, and a summary dict — so
    #       a report broken elsewhere (checks=[]) cannot vacuously satisfy a targeted
    #       test (R40-2);
    #   (4) ALL 27 invocation/findings evidence present — none of the _tamper POSTs
    #       targets the invocation/findings evidence (those classes are proven by
    #       their OWN direct checks: v_rd invoked-subset, v_su status-swap, v_mi
    #       dropped-findings), so a tamper cannot pass while also crippling the
    #       recorded scan;
    #   (5) the INTENDED gate rule fired — the Rnn-n id the label ends in appears in
    #       the rejection reasons. Because the honest baseline of this same scan
    #       CERTIFIES (v_ok), a COMPLETE + evidence-COMPLETE report that is rejected
    #       citing the intended rule proves the mutation occurred and that rule is
    #       what is responsible. (The gate may ALSO cite a cascade reason, e.g. the
    #       R36-1 anchor on a cache tamper; requiring the intended id among them is
    #       what makes the test specific.)
    def _tamper_outcome(post, label):
        """Run one post-scan tamper; return (ok_for_right_reason, detail)."""
        expect = (re.findall(r"R\d+-\d+", label) or [None])[-1]
        rc_, decl_, raw_, out_, inv_ = cli_json_child(
            instrumented_expr(post=post), open_blend=blend)
        # (1) ``raw_`` is the child's REPORT text (``out_`` is its stderr): a child
        # that COMPLETED and wrote a parseable JSON report yields a non-empty,
        # loadable ``raw_``; a crashed child leaves it empty/garbage.
        try:
            _parsed = (gate_check._loads_strict(raw_)  # R45-3: reject duplicate keys
                       if (raw_ and raw_.strip()) else None)
        except Exception:
            _parsed = None
        # (2) valid process outcome, no crash.
        _no_crash = (rc_ in (0, 1, 2)
                     and not any(sig in (out_ or "")
                                 for sig in gate_check.CRASH_SIGNATURES))
        # (3) complete, otherwise-valid report: 27 checks spanning the registry + a
        # summary dict. checks=[] (the R40-2 discriminating case) fails here.
        _chk = _parsed.get("checks") if isinstance(_parsed, dict) else None
        _ids = ({c.get("id") for c in _chk if isinstance(c, dict)}
                if isinstance(_chk, list) else set())
        _report_complete = (isinstance(_parsed, dict)
                            and _parsed.get("tool") == "failsafe"
                            and isinstance(_chk, list) and len(_chk) == 42
                            and _ids == set(registry_ids)
                            and isinstance(_parsed.get("summary"), dict))
        # (4) all 27 invocation/findings evidence present.
        _ev_ids = set((inv_ or {}).get("invoked", []))
        _find_ids = {int(k) for k in (inv_ or {}).get("findings", {})}
        _evidence_complete = (_ev_ids == set(registry_ids)
                              and _find_ids == set(registry_ids))
        v_ = _certify(rc_, decl_, raw_, out_, inv_)
        hit = (expect is not None) and any(expect in r for r in v_.reasons)
        ok = (_parsed is not None and _no_crash and _report_complete
              and _evidence_complete and (not v_.ok) and hit)
        detail = ("complete=%s no_crash=%s evid=%s parsed=%s %s_in_reasons=%s -> %s"
                  % (_report_complete, _no_crash, _evidence_complete,
                     _parsed is not None, expect, hit, "; ".join(v_.reasons)))
        return ok, detail

    def _tamper(post, info_key, label):
        ok, detail = _tamper_outcome(post, label)
        check(label, ok, detail)

    # R49-2: the structured mutation-declaration machinery is the SAME module the
    # in-suite tests use (tests/mutation_decl.py) — one diff, one declaration form, one
    # verify. Declarations are structured {path-tuple: independently-stated value}
    # Mutations; string path sets are refused; rendering is diagnostics-only.
    _diff_paths = md.diff_paths

    # R43-4 / R44-2 / R49-2: a CONTROLLED negative on the REAL honest baseline, with
    # reversion AND single-cause-isolation baked into the shared helper. ``mutate``/
    # ``revert`` edit st in place: st['report'] (the parsed honest report) and st['inv']
    # (the recorded evidence). The helper proves: (1) the baseline certifies; (2) the
    # mutation matches its STRUCTURED, VALUE-CARRYING declaration exactly (md.verify:
    # nonempty diff == declared paths, and every declared value type-exactly present —
    # so an added/replaced container's full content is compared); (3) baseline+mutate is
    # REJECTED citing the intended rule(s); (4) baseline+mutate+revert certifies AGAIN
    # and is restored EXACTLY. Reuses the genuine honest child artifacts (raw_ok +
    # inv_ok), which v_ok proved certify.
    def _ctl_core(mutate, revert, decl, *tags):
        def _mk():
            return {"report": json.loads(raw_ok),
                    "inv": json.loads(json.dumps(inv_ok))}

        def _run(st):
            return _certify(rc_ok, decl_ok, json.dumps(st["report"]), out_ok,
                            st["inv"], required_ids=CLOTH_REQUIRED_IDS)
        st = _mk()
        _before = json.loads(json.dumps(st))
        base_ok = _run(st).ok
        mutate(st)
        single_cause, diag = md.verify(_before, st, decl)
        vm = _run(st)
        rejected = (not vm.ok) and all(any(t in r for r in vm.reasons) for t in tags)
        # R46-4: revert the ACTUAL rejected state and require it to re-certify AND be
        # restored EXACTLY to the pre-mutation baseline.
        revert(st)
        after = _run(st)
        restored = (_diff_paths(_before, st) == set())
        reverts = after.ok and restored
        ok = bool(base_ok and single_cause and rejected and reverts)
        return ok, vm, diag, (base_ok, single_cause, rejected, reverts, restored)

    def _ctl_report_outcome(mutate, revert, decl, *tags):
        ok, vm, diag, (base_ok, single_cause, rejected, reverts, restored) = \
            _ctl_core(mutate, revert, decl, *tags)
        detail = ("base=%s single_cause=%s(changed=%s undeclared=%s unchanged=%s "
                  "badval=%s) rejected=%s reverts=%s restored=%s -> %s"
                  % (base_ok, single_cause, diag["changed"][:6], diag["undeclared"][:4],
                     diag["declared_unchanged"][:4], diag["value_mismatch"][:2],
                     rejected, reverts, restored, "; ".join(vm.reasons)[:90]))
        return ok, detail

    def _ctl_report(label, mutate, revert, decl, *tags):
        ok, detail = _ctl_report_outcome(mutate, revert, decl, *tags)
        check(label, ok, detail)

    # R44-2 / R45-4 / R49-2: the same controlled core, returning the verdict and the
    # (rendered, diagnostic-only) changed paths for callers that build their own detail.
    def _ctl_diff_outcome(mutate_state, revert_state, decl, *tags):
        ok, v, diag, _ = _ctl_core(mutate_state, revert_state, decl, *tags)
        return ok, v, diag["changed"]

    def _report_cache_or_find_tamper(label, mutate, revert, decl, *tags):
        """Controlled report-dict tamper (R42-1/R43-1/R44-3): ``mutate``/``revert``
        edit the report in place; ``decl`` is the structured declaration (paths are
        rooted at ``P("report", ...)``)."""
        ok, v, changed = _ctl_diff_outcome(
            lambda st: mutate(st["report"]),
            lambda st: revert(st["report"]), decl, *tags)
        check(label, ok, "changed=%s honest=%s -> %s"
              % (changed[:8], v_ok.ok, "; ".join(v.reasons)[:130]))

    _H = json.loads(raw_ok)   # pristine honest report, for reversion to honest values
    _HC = _H.get("cache_disk_usage") or {}
    _HIC = json.loads(json.dumps((inv_ok or {}).get("cache") or {}))

    def _cside(base, honest, leaves):
        m = Mutation()
        for name, val in leaves.items():
            m = m | md.expand(base + P(name), honest.get(name, GONE), val)
        return m

    def _rcl(**leaves):
        """R47-4 / R49-2: report-side cache declaration with INDEPENDENTLY STATED leaf
        VALUES (``name=value``; GONE removes). Each leaf expands, against the honest
        block, to one structured path per structural difference — an items list declares
        its LEN and every changed/added/removed element with its full content."""
        return _cside(P("report", "cache_disk_usage"), _HC, leaves)

    def _ccl(**leaves):
        """R47-4 / R49-2: MIRRORED report + evidence cache declaration (same leaf
        values on both sides, each expanded against that side's honest block)."""
        return (_cside(P("report", "cache_disk_usage"), _HC, leaves)
                | _cside(P("inv", "cache"), _HIC, leaves))

    def _report_cache_block_tamper(label, overrides, decl, *tags):
        """R46-6/R47-4/R49-2: a report-ONLY cache tamper. Merge ``overrides`` onto the
        honest block and require the change to match ``decl`` — an INDEPENDENT,
        value-carrying structured declaration (use ``_rcl``), NOT derived from
        ``overrides``. Evidence left honest, so the R36-1 anchor fires too."""
        merged = {**_HC, **overrides}
        _report_cache_or_find_tamper(
            label,
            lambda _d: _d.__setitem__("cache_disk_usage", json.loads(json.dumps(merged))),
            lambda _d: _d.__setitem__("cache_disk_usage", json.loads(json.dumps(_HC))),
            decl, *tags)
    # index of the first non-PASS check (for status/display tampers) and its path.
    _np_i = next((i for i, c in enumerate(_H["checks"])
                  if c.get("status") in ("UNKNOWN", "WARNING", "FAIL")), 0)

    # R39-2 DISCRIMINATING self-tests of the hardened helper, on THIS build: prove
    # that the two vacuous-pass classes the old ``not v_.ok`` helper admitted now
    # FAIL the targeted test, and that a correctly-targeted tamper still PASSES.
    #  (a) a child that CRASHES before writing its report (the broken-R32-2 class):
    #      no parseable report -> the targeted test must FAIL (ok is False), even
    #      though the gate does "reject" the resulting empty report.
    _crash_ok, _crash_det = _tamper_outcome(
        "raise RuntimeError('boom before the report is written')\n",
        "self-test: a crashed child must FAIL a targeted test (R26-1)")
    check("R39-2: a child that CRASHES before writing a report does NOT satisfy a "
          "targeted negative test (hardened _tamper rejects the vacuous pass)",
          _crash_ok is False, _crash_det)
    #  (b) an UNRELATED rejection: tamper the Blender version (trips R28-2) but target
    #      an unrelated rule (R31-2). The report is parseable and rejected, yet the
    #      intended rule did not fire -> the targeted test must FAIL (ok is False).
    _unrel_ok, _unrel_det = _tamper_outcome(
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['blender'] = '9.9.9'\nout = _j.dumps(_d)\n",
        "self-test: an unrelated rejection must FAIL a targeted (R31-2) test")
    check("R39-2: an UNRELATED gate rejection (R28-2 fired, R31-2 targeted) does NOT "
          "satisfy the targeted test (hardened _tamper requires the INTENDED rule)",
          _unrel_ok is False, _unrel_det)
    #  (c) positive control: the SAME version tamper, correctly targeted at R28-2,
    #      PASSES — the helper accepts a real, intended, parseable-report rejection.
    _ctl_ok, _ctl_det = _tamper_outcome(
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['blender'] = '9.9.9'\nout = _j.dumps(_d)\n",
        "self-test: a correctly-targeted tamper must PASS (R28-2)")
    check("R39-2: a correctly-targeted, parseable-report rejection PASSES the "
          "hardened helper (positive control, R28-2)",
          _ctl_ok is True, _ctl_det)
    #  (d) R40-2 DISCRIMINATING self-test — the reviewer's exact case: a child whose
    #      report has checks=[] AND blender="9.9.9", TARGETING R28-2. The gate
    #      correctly cites R28-2 (the version lie), yet the report is NOT a complete,
    #      otherwise-valid scan (zero checks), so the targeted test must FAIL (ok is
    #      False). Proves the hardened helper requires a COMPLETE report, not merely a
    #      parseable one that happens to trip the intended rule.
    _R402_POST = ("import json as _j\n_d = _j.loads(out)\n"
                  "_d['checks'] = []\n_d['blender'] = '9.9.9'\nout = _j.dumps(_d)\n")
    _r402_ok, _r402_det = _tamper_outcome(
        _R402_POST,
        "self-test: a report broken elsewhere (checks=[]) must FAIL a targeted (R28-2) test")
    _rc402, _dc402, _rw402, _ot402, _in402 = cli_json_child(
        instrumented_expr(post=_R402_POST), open_blend=blend)
    _r402_cites = any("R28-2" in r for r in
                      _certify(_rc402, _dc402, _rw402, _ot402, _in402).reasons)
    check("R40-2: a child whose report is broken elsewhere (checks=[]) does NOT "
          "satisfy a targeted R28-2 test even though the gate correctly cites R28-2 "
          "(hardened _tamper requires a COMPLETE, otherwise-valid report)",
          _r402_ok is False and _r402_cites is True, _r402_det)

    # R44-1: controlled (single-cause + revert-restores) on the real honest baseline.
    _ctl_report(
        "CLI child whose report lies overall=PASS (real WARNING) is REJECTED "
        "(R26-1, controlled)",
        lambda st: st["report"].__setitem__("overall", "PASS"),
        lambda st: st["report"].__setitem__("overall", _H["overall"]),
        Mutation({P("report", "overall"): "PASS"}), "R26-1")
    _ctl_report(
        "CLI child whose report flips a check status to PASS is REJECTED "
        "(R26-1, controlled)",
        lambda st: st["report"]["checks"][_np_i].__setitem__("status", "PASS"),
        lambda st: st["report"]["checks"][_np_i].__setitem__(
            "status", _H["checks"][_np_i]["status"]),
        Mutation({P("report", "checks", I(_np_i), "status"): "PASS"}), "R26-1")
    _ctl_report(
        "CLI child whose report fakes the summary distribution is REJECTED "
        "(R26-1, controlled)",
        lambda st: (st["report"]["summary"].__setitem__(
                        "PASS", st["report"]["summary"]["PASS"]
                        + st["report"]["summary"]["WARNING"]),
                    st["report"]["summary"].__setitem__("WARNING", 0)),
        lambda st: (st["report"]["summary"].__setitem__("PASS", _H["summary"]["PASS"]),
                    st["report"]["summary"].__setitem__("WARNING",
                                                        _H["summary"]["WARNING"])),
        Mutation({P("report", "summary", "PASS"):
                  _H["summary"]["PASS"] + _H["summary"]["WARNING"],
                  P("report", "summary", "WARNING"): 0}), "R26-1")

    # R27-1 (controlled): a non-PASS check's CUSTOMER-FACING display is rewritten to a
    # reassuring message; the gate rejects the mismatch with the registry.
    _ctl_report(
        "CLI child whose report shows a reassuring display for a non-PASS check is "
        "REJECTED (R27-1, controlled)",
        lambda st: st["report"]["checks"][_np_i].__setitem__(
            "display", "Everything verified -- ready to render."),
        lambda st: st["report"]["checks"][_np_i].__setitem__(
            "display", _H["checks"][_np_i]["display"]),
        Mutation({P("report", "checks", I(_np_i), "display"):
                  "Everything verified -- ready to render."}), "R27-1")

    # R28-1 (controlled): drop the child's canonical metadata from the evidence —
    # require_meta must fail CLOSED. The whole recorded meta map is cleared (one
    # logical defect spanning every recorded id), reverted by restoring it.
    _ctl_report(
        "CLI child that omits its canonical metadata is REJECTED, not skipped "
        "(R28-1, controlled)",
        lambda st: st["inv"].__setitem__("meta", {}),
        lambda st: st["inv"].__setitem__("meta",
                                         json.loads(json.dumps(inv_ok))["meta"]),
        Mutation({P("inv", "meta", k): GONE for k in (inv_ok or {}).get("meta", {})}),
        "R28-1")
    # R28-1 (controlled): the report omits a per-check metadata field (name) on one check.
    _ctl_report(
        "CLI child whose report omits a per-check metadata field is REJECTED "
        "(R28-1, controlled)",
        lambda st: st["report"]["checks"][0].pop("name", None),
        lambda st: st["report"]["checks"][0].__setitem__("name", _H["checks"][0]["name"]),
        Mutation({P("report", "checks", I(0), "name"): GONE}), "R28-1")
    # R28-2 repros (controlled): the report claims a different Blender version / file.
    _ctl_report(
        "CLI child whose report claims a different Blender version is REJECTED "
        "(R28-2, controlled)",
        lambda st: st["report"].__setitem__("blender", "9.9.9"),
        lambda st: st["report"].__setitem__("blender", _H["blender"]),
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    _ctl_report(
        "CLI child whose report claims a different .blend file is REJECTED "
        "(R28-2, controlled)",
        lambda st: st["report"].__setitem__("file", "/evil/other.blend"),
        lambda st: st["report"].__setitem__("file", _H["file"]),
        Mutation({P("report", "file"): "/evil/other.blend"}), "R28-2")

    # R29-1 repro: the child really opens a DIFFERENT file that shares the
    # fixture's basename. Provenance stays truthful (it records the decoy it
    # actually opened), so a basename-only check would ACCEPT it; matching the
    # scanned file to the intended fixture by IDENTITY REJECTS it.
    decoy_dir = tempfile.mkdtemp(prefix="failsafe_decoy_")
    decoy = os.path.join(decoy_dir, os.path.basename(blend))  # same name, other dir
    with open(blend, "rb") as _src, open(decoy, "wb") as _dst:
        _dst.write(_src.read())
    rc_dc, decl_dc, raw_dc, out_dc, inv_dc = cli_json_child(instrumented_expr(),
                                                            open_blend=decoy)
    v_dc = _certify(rc_dc, decl_dc, raw_dc, out_dc, inv_dc)
    check("CLI child that scanned a different file sharing the fixture's basename "
          "is REJECTED (identity, not basename) for R29-1",
          (not v_dc.ok) and any("R29-1" in r for r in v_dc.reasons),
          "scanned=%s expected=%s -> %s"
          % (_evidence(inv_dc)[3], os.path.basename(blend), "; ".join(v_dc.reasons)))

    # R29-1 repro: the child's recorded provenance is dropped. require_provenance
    # must fail CLOSED — an absent provenance cannot certify which file ran, so it
    # is a hard failure, never a silently skipped check.
    _hon_prov = json.loads(json.dumps(inv_ok.get("provenance", {})))
    _pc_ok, _pc_v, _pc_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__("provenance", {}),
        lambda st: st["inv"].__setitem__("provenance",
                                         json.loads(json.dumps(_hon_prov))),
        Mutation({P("inv", "provenance", k): GONE for k in _hon_prov}), "R29-1")
    check("CLI child that omits its provenance is REJECTED, not skipped "
          "(R29-1, controlled)", _pc_ok,
          "changed=%s -> %s" % (_pc_ch, "; ".join(r for r in _pc_v.reasons
                                                  if "R29-1" in r)[:120]))

    # R29-2 repro: a REAL cache-enumeration failure in the child. The report must
    # mark the cache UNKNOWN (enumerated:false, null total) instead of fabricating
    # a zero, so a could-not-enumerate is never mistaken for a verified empty.
    CACHE_FAIL_ATTACK = (
        "import bl_ext.user_default.failsafe.cache_inspect as _ci2\n"
        "def _cboom(*a, **k):\n"
        "    raise RuntimeError('cache enumeration failed (simulated)')\n"
        "_ci2.enumerate_caches = _cboom\n")
    rc_cf, decl_cf, raw_cf, out_cf, inv_cf = cli_json_child(
        instrumented_expr(attack=CACHE_FAIL_ATTACK), open_blend=blend)
    try:
        _cf_block = json.loads(raw_cf).get("cache_disk_usage", {})
    except ValueError:
        _cf_block = {}
    check("Report marks a FAILED cache enumeration as unknown, not a false zero "
          "(enumerated:false, null total) (R29-2)",
          _cf_block.get("enumerated") is False and _cf_block.get("total_bytes") is None,
          "cache_disk_usage=%s" % (_cf_block,))

    # R29-2 repro: a report presenting the legacy false-zero cache shape (0 bytes,
    # no enumeration attestation) must be REJECTED in certification mode — an
    # unverified zero cannot certify.
    # Report-only cache tampers (controlled: single-cause confined to the cache block;
    # evidence left honest, so the R36-1 anchor also fires alongside the specific rule).
    # R46-6: each report-only cache tamper is a MINIMAL single-leaf override of the
    # honest block, so the rejection is attributable to exactly that changed leaf.
    _report_cache_block_tamper(
        "CLI child whose report marks the enumeration unverified (enumerated:false) is "
        "REJECTED (R29-2)",
        {"enumerated": False}, _rcl(enumerated=False), "R29-2")
    _report_cache_block_tamper(
        "CLI child whose report presents total_bytes:0 for an unmeasured cache is "
        "REJECTED (R30-1 false zero)",
        {"total_bytes": 0}, _rcl(total_bytes=0), "R30-1")
    _report_cache_block_tamper(
        "CLI child whose report declares a fabricated non-zero total over an unmeasured "
        "cache is REJECTED (R30-1)",
        {"total_bytes": 4096}, _rcl(total_bytes=4096), "R30-1")

    # R30-1 positive: a report that HONESTLY reports an unmeasured cache as unknown
    # (total_bytes:null, measured:false) is ACCEPTED — the honest unknown is not a
    # false zero, and the correctness certification does not hinge on a knowable
    # informational cache size.
    # This simulates a genuine honest-unknown scan, so it updates BOTH the report and
    # the recorded cache evidence to the same block (R36-1): a real such scan would
    # have enumerated exactly this, so report and evidence agree. The R36-1 ATTACK
    # below, by contrast, rewrites only the report and leaves the evidence truthful.
    CACHE_HONEST_UNKNOWN_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_cache_ev = {'enumerated': True, 'measured': False,\n"
        "    'total_bytes': None, 'known_subtotal_bytes': 0, 'unmeasured': 1,\n"
        "    'items': [{'object': 'Cloth', 'system': 'Cloth', 'bytes': None}]}\n"
        "_d['cache_disk_usage'] = _cache_ev\n"
        "out = _j.dumps(_d)\n")
    rc_hu, decl_hu, raw_hu, out_hu, inv_hu = cli_json_child(
        instrumented_expr(post=CACHE_HONEST_UNKNOWN_POST), open_blend=blend)
    v_hu = _certify(rc_hu, decl_hu, raw_hu, out_hu, inv_hu)
    check("CLI child that HONESTLY reports an unmeasured cache as unknown (null "
          "total) is ACCEPTED (R30-1 honest unknown)",
          v_hu.ok, "ok=%s -> %s" % (v_hu.ok, "; ".join(v_hu.reasons) or "accepted"))

    # R30-1 positive: the child's REAL report carries the honest two-axis cache
    # schema (enumerated AND measured, with a labelled known subtotal) — proof the
    # production builder, not just the gate, distinguishes a measured figure from
    # an unmeasured one, and never emits a non-null total it did not measure.
    try:
        _ok_block = json.loads(raw_ok).get("cache_disk_usage", {})
    except ValueError:
        _ok_block = {}
    _tot = _ok_block.get("total_bytes")
    check("Real report states cache size on two honest axes (enumerated + measured, "
          "labelled subtotal) and never a non-null total it didn't measure (R30-1)",
          (_ok_block.get("enumerated") is True
           and _ok_block.get("measured") in (True, False)
           and "known_subtotal_bytes" in _ok_block
           and "unmeasured" in _ok_block
           and (_tot is None or _ok_block.get("measured") is True)),
          "cache_disk_usage keys=%s measured=%s total=%s"
          % (sorted(_ok_block.keys()), _ok_block.get("measured"), _tot))

    # R30-2 repro: gate_check._same_file must not treat two identical NONEXISTENT
    # paths as the same file (identity of a missing/deleted file can't be
    # established), while still proving identity for a real file and rejecting two
    # genuinely different paths (R29-1 preserved).
    _miss = os.path.join(decoy_dir, "gone", "fixture.blend")
    _same_missing = gate_check._same_file(_miss, _miss)
    _same_real = gate_check._same_file(blend, blend)
    _same_decoy = gate_check._same_file(blend, decoy)
    check("_same_file rejects identical missing paths, confirms a real file, and "
          "rejects a same-basename decoy (R30-2 / R29-1)",
          (_same_missing is False and _same_real is True and _same_decoy is False),
          "identical_missing=%s real=%s decoy=%s"
          % (_same_missing, _same_real, _same_decoy))

    # R31-2 repro: the measured/unmeasured SUMMARY fields must agree with the
    # actual items. measured:true asserted over a null-byte (unread) item is a
    # contradiction and must be REJECTED — the gate's companion to the R31-1 fix
    # that stops a partial size measurement from ever becoming a numeric item.
    _report_cache_block_tamper(
        "CLI child claiming measured:true over a null-byte cache item is REJECTED "
        "(R31-2 contradiction)",
        {"measured": True}, _rcl(measured=True), "R31-2")
    _report_cache_block_tamper(
        "CLI child whose unmeasured count disagrees with its null-byte items is "
        "REJECTED (R31-2)",
        {"unmeasured": 0}, _rcl(unmeasured=0), "R31-2")

    # R31-2 positive: an HONEST partial-unknown cache — one stage/frame measured,
    # another genuinely unmeasured, a null total, a labelled known subtotal, and
    # summary fields that match the items — is ACCEPTED. This is exactly what the
    # fixed cache_inspect emits when one measurement succeeds and another fails.
    CACHE_HONEST_PARTIAL_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_cache_ev = {'enumerated': True, 'measured': False,\n"
        "    'total_bytes': None, 'known_subtotal_bytes': 100, 'unmeasured': 1,\n"
        "    'items': [{'object': 'A', 'system': 'Cloth', 'bytes': 100},\n"
        "              {'object': 'B', 'system': 'Cloth', 'bytes': None}]}\n"
        "_d['cache_disk_usage'] = _cache_ev\n"
        "out = _j.dumps(_d)\n")
    rc_hp, decl_hp, raw_hp, out_hp, inv_hp = cli_json_child(
        instrumented_expr(post=CACHE_HONEST_PARTIAL_POST), open_blend=blend)
    v_hp = _certify(rc_hp, decl_hp, raw_hp, out_hp, inv_hp)
    check("CLI child HONESTLY reporting a partial-unknown cache (one measured, one "
          "unmeasured, fields consistent) is ACCEPTED (R31-2)",
          v_hp.ok, "ok=%s -> %s" % (v_hp.ok, "; ".join(v_hp.reasons) or "accepted"))

    # R36-1 — CACHE INVENTORY MUST BE ANCHORED TO CHILD-RECORDED EVIDENCE.
    # The internal-consistency checks above prove cache_disk_usage is self-consistent,
    # but not that it reflects the caches the scan actually enumerated. A report could
    # swap its real inventory for an internally-consistent but FABRICATED empty one
    # after the scan — findings/evidence left intact — and (before this fix) certify.
    # The gate now anchors the report's cache_disk_usage to the inventory the child
    # recorded independently (report.cache_usage_evidence(), captured inside the scan).

    # (a) Honest positive: the REAL untampered child's report cache_disk_usage EQUALS
    # its recorded cache evidence (cache_anchored True) — the anchor doesn't block a
    # legitimate scan.
    check("Real report's cache_disk_usage is ANCHORED to the child-recorded cache "
          "inventory (cache_anchored True) (R36-1)",
          v_ok.info.get("cache_anchored") is True,
          "cache_anchored=%r" % (v_ok.info.get("cache_anchored"),))

    # (b) The attack: rewrite ONLY the report's cache_disk_usage to a fabricated,
    # internally-consistent EMPTY inventory, leaving findings/evidence (and the true
    # recorded cache evidence) intact. Internally consistent -> the R29/R30/R31/R32
    # checks pass; it is caught ONLY because it no longer matches the recorded
    # inventory. Must be REJECTED.
    CACHE_FABRICATED_EMPTY_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['cache_disk_usage'] = {'enumerated': True, 'measured': True,\n"
        "    'total_bytes': 0, 'known_subtotal_bytes': 0, 'unmeasured': 0,\n"
        "    'items': []}\n"
        "out = _j.dumps(_d)\n")
    rc_fe, decl_fe, raw_fe, out_fe, inv_fe = cli_json_child(
        instrumented_expr(post=CACHE_FABRICATED_EMPTY_POST), open_blend=blend)
    v_fe = _certify(rc_fe, decl_fe, raw_fe, out_fe, inv_fe)
    _fe_anchor_reason = any("R36-1" in r for r in v_fe.reasons)
    check("CLI child that swaps its real cache inventory for a fabricated empty one "
          "(findings intact) is REJECTED on the inventory anchor (R36-1)",
          (not v_fe.ok) and _fe_anchor_reason,
          "ok=%s cache_anchored=%s -> %s"
          % (v_fe.ok, v_fe.info.get("cache_anchored"), "; ".join(v_fe.reasons)))

    # (c) Fail-closed: a certified scan with NO recorded cache evidence cannot certify
    # — absent anchor is a hard failure, never a skipped check. (Drop _cache_ev.)
    rc_ne, decl_ne, raw_ne, out_ne, inv_ne = cli_json_child(
        instrumented_expr(post="_cache_ev = None\n"), open_blend=blend)
    v_ne = _certify(rc_ne, decl_ne, raw_ne, out_ne, inv_ne)
    check("CLI child with no recorded cache inventory evidence is REJECTED in "
          "certification mode (R36-1 fail-closed)",
          (not v_ne.ok) and any("R36-1" in r for r in v_ne.reasons),
          "ok=%s -> %s" % (v_ne.ok, "; ".join(v_ne.reasons)))

    # R37-1 — a MALFORMED cache item must be REJECTED, never silently dropped. The
    # anchor normaliser and the consistency sums once filtered items with
    # ``isinstance(i, dict)``, so a report could append a non-dict item (null, a
    # string, any garbage) to cache_disk_usage.items AFTER the child recorded genuine
    # evidence — without changing its normalised inventory, totals or null count — and
    # carry that malformed entry into the customer-facing report uncompared. These
    # post-scan tampers leave the recorded cache evidence (_cache_ev) truthful; the
    # report must be rejected both by the per-item validity gate and by the anchor.
    # (d) append a NON-DICT (null) item after the scan -> REJECTED.
    CACHE_NONDICT_ITEM_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['cache_disk_usage'].setdefault('items', []).append(None)\n"
        "out = _j.dumps(_d)\n")
    rc_nd, decl_nd, raw_nd, out_nd, inv_nd = cli_json_child(
        instrumented_expr(post=CACHE_NONDICT_ITEM_POST), open_blend=blend)
    v_nd = _certify(rc_nd, decl_nd, raw_nd, out_nd, inv_nd)
    check("CLI child that appends a non-dict cache item after the scan is REJECTED "
          "(malformed entry not silently dropped) (R37-1)",
          (not v_nd.ok) and any("R37-1" in r for r in v_nd.reasons),
          "ok=%s -> %s" % (v_nd.ok, "; ".join(v_nd.reasons)))
    # (e) append a STRING item after the scan -> REJECTED.
    CACHE_STRING_ITEM_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['cache_disk_usage'].setdefault('items', []).append('sneaky-extra-cache')\n"
        "out = _j.dumps(_d)\n")
    rc_si, decl_si, raw_si, out_si, inv_si = cli_json_child(
        instrumented_expr(post=CACHE_STRING_ITEM_POST), open_blend=blend)
    v_si = _certify(rc_si, decl_si, raw_si, out_si, inv_si)
    check("CLI child that appends a string cache item after the scan is REJECTED "
          "(R37-1)",
          (not v_si.ok) and any("R37-1" in r for r in v_si.reasons),
          "ok=%s -> %s" % (v_si.ok, "; ".join(v_si.reasons)))

    # R38-1 — a NON-LIST cache_disk_usage.items (null, {}, "" or a missing field)
    # must be REJECTED by the SCHEMA gate, independently of the R36-1 anchor. The
    # gate once read ``items = cdu.get("items") or []``, coercing any non-list items
    # to an empty list: the per-item validity loop (R37-1) ran zero times, and
    # because _norm_cache normalises a non-list items identically in the report and
    # in the evidence, a report+evidence pair both carrying the SAME malformed items
    # also passed the anchor — on a cache-free/fully-measured scene that certified a
    # malformed inventory with no cache objection. Two REAL-child cases prove the
    # schema gate and the anchor are independent:
    # (f) report-only: the report's items is nulled AFTER the scan while the child's
    #     recorded evidence stays an honest list -> REJECTED, and the anchor also
    #     DISAGREES (the report no longer matches its evidence).
    CACHE_NONLIST_REPORT_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['cache_disk_usage']['items'] = None\n"
        "out = _j.dumps(_d)\n")
    rc_nl, decl_nl, raw_nl, out_nl, inv_nl = cli_json_child(
        instrumented_expr(post=CACHE_NONLIST_REPORT_POST), open_blend=blend)
    v_nl = _certify(rc_nl, decl_nl, raw_nl, out_nl, inv_nl)
    check("CLI child whose report nulls cache_disk_usage.items (evidence intact) is "
          "REJECTED by the schema gate; the anchor also disagrees (R38-1)",
          (not v_nl.ok) and any("R38-1" in r for r in v_nl.reasons)
          and v_nl.info.get("cache_anchored") is False,
          "ok=%s anchored=%s -> %s"
          % (v_nl.ok, v_nl.info.get("cache_anchored"), "; ".join(v_nl.reasons)))
    # (g) matched-malformed: BOTH the report's items AND the child's recorded
    #     evidence are nulled, so the anchor MATCHES (cache_anchored True) — yet the
    #     report is still REJECTED, by the schema gate alone. This is the exact case
    #     the reviewer raised: a report+evidence pair sharing the same malformed
    #     block. It proves the shape check fires independently of the anchor.
    CACHE_NONLIST_MATCHED_POST = (
        "import json as _j\n_d = _j.loads(out)\n"
        "_d['cache_disk_usage']['items'] = None\n"
        "out = _j.dumps(_d)\n"
        "_cache_ev = dict(_cache_ev)\n_cache_ev['items'] = None\n")
    rc_nm, decl_nm, raw_nm, out_nm, inv_nm = cli_json_child(
        instrumented_expr(post=CACHE_NONLIST_MATCHED_POST), open_blend=blend)
    v_nm = _certify(rc_nm, decl_nm, raw_nm, out_nm, inv_nm)
    check("CLI child whose report AND recorded evidence BOTH null "
          "cache_disk_usage.items (anchor MATCHES) is still REJECTED by the schema "
          "gate — shape check independent of the anchor (R38-1)",
          (not v_nm.ok) and any("R38-1" in r for r in v_nm.reasons)
          and v_nm.info.get("cache_anchored") is True,
          "ok=%s anchored=%s -> %s"
          % (v_nm.ok, v_nm.info.get("cache_anchored"), "; ".join(v_nm.reasons)))

    # R39-1 on the REAL INSTALLED build: a cache inventory whose summary TOTALS are
    # not real non-negative integers (a float, a numeric string, a negative, or a
    # missing known_subtotal_bytes) must be REJECTED by the SCHEMA gate, even when
    # the SAME malformed numerics are present in the recorded evidence so the R36-1
    # anchor MATCHES. The gate once compared ``int(tot) != s`` / ``int(known) != s``,
    # so 0.9, -0.2 and "0" all coerced to a matching 0 and certified. Each case below
    # tampers BOTH the report and the child's recorded evidence identically (anchor
    # MATCHES, cache_anchored True) and asserts the R39-1 schema rule still fires —
    # proving the numeric type gate is independent of the anchor.
    for _mut, _desc in (
            ("_d['cache_disk_usage']['total_bytes'] = 0.9\n"
             "_cache_ev = dict(_cache_ev)\n_cache_ev['total_bytes'] = 0.9\n",
             "a float total_bytes (0.9)"),
            ("_d['cache_disk_usage']['total_bytes'] = -0.2\n"
             "_cache_ev = dict(_cache_ev)\n_cache_ev['total_bytes'] = -0.2\n",
             "a negative float total_bytes (-0.2)"),
            ("_d['cache_disk_usage']['known_subtotal_bytes'] = '0'\n"
             "_cache_ev = dict(_cache_ev)\n_cache_ev['known_subtotal_bytes'] = '0'\n",
             "a string known_subtotal_bytes ('0')"),
            ("del _d['cache_disk_usage']['known_subtotal_bytes']\n"
             "_cache_ev = dict(_cache_ev)\n_cache_ev.pop('known_subtotal_bytes', None)\n",
             "a missing known_subtotal_bytes")):
        _post39 = ("import json as _j\n_d = _j.loads(out)\n" + _mut
                   + "out = _j.dumps(_d)\n")
        rc_39, decl_39, raw_39, out_39, inv_39 = cli_json_child(
            instrumented_expr(post=_post39), open_blend=blend)
        v_39 = _certify(rc_39, decl_39, raw_39, out_39, inv_39)
        check("CLI child whose report AND recorded evidence both carry %s (anchor "
              "MATCHES) is still REJECTED by the schema gate (R39-1)" % _desc,
              (not v_39.ok) and any("R39-1" in r for r in v_39.reasons)
              and v_39.info.get("cache_anchored") is True,
              "ok=%s anchored=%s -> %s"
              % (v_39.ok, v_39.info.get("cache_anchored"), "; ".join(v_39.reasons)))

    # R40-1 on the REAL INSTALLED build: OTHER report fields are COUNTS/IDENTIFIERS
    # that must be exact types, not merely coercible. The gate once compared
    # ``schema != 1`` (``True == 1`` -> JSON true accepted), summed the summary with
    # ``int(v)`` (a bool/float/string bucket coerced to a matching count), defaulted a
    # MISSING summary bucket to 0, and compared check ids by Python set membership
    # (``hash(True) == hash(1)`` -> ``"id": true`` impersonated id 1). Reproduced on
    # real Blender 5.2.3 before the fix: an honest report certified, then schema=true,
    # a check id=true, a dropped zero bucket and a float/string summary count each
    # STILL certified. These report-field tampers keep the report COMPLETE and the
    # recorded evidence intact — so the hardened _tamper (R40-2) accepts them as
    # genuine targeted negatives — and each must now be REJECTED FOR R40-1.
    # R40-1 schema/id/summary (controlled: single-cause + revert restores).
    _ctl_report(
        "CLI child whose report sets schema=true (JSON true, == 1) is REJECTED "
        "(R40-1, controlled)",
        lambda st: st["report"].__setitem__("schema", True),
        lambda st: st["report"].__setitem__("schema", _H["schema"]),
        Mutation({P("report", "schema"): True}), "R40-1")
    _ctl_report(
        "CLI child whose report gives a check id=true (impersonating id 1) is "
        "REJECTED (R40-1, controlled)",
        lambda st: st["report"]["checks"][0].__setitem__("id", True),
        lambda st: st["report"]["checks"][0].__setitem__("id", _H["checks"][0]["id"]),
        Mutation({P("report", "checks", I(0), "id"): True}), "R40-1")
    _sm_fnz = next((k for k in _H["summary"] if _H["summary"][k]), "NOT APPLICABLE")
    _ctl_report(
        "CLI child whose report gives a float summary count is REJECTED "
        "(R40-1, controlled)",
        lambda st: st["report"]["summary"].__setitem__(
            _sm_fnz, float(st["report"]["summary"][_sm_fnz])),
        lambda st: st["report"]["summary"].__setitem__(_sm_fnz, _H["summary"][_sm_fnz]),
        Mutation({P("report", "summary", _sm_fnz): float(_H["summary"][_sm_fnz])}),
        "R40-1")
    _sm_zero = next((k for k in _H["summary"] if _H["summary"][k] == 0), "FAIL")
    _ctl_report(
        "CLI child whose report drops a zero-valued summary bucket is REJECTED "
        "(R40-1, controlled)",
        lambda st: st["report"]["summary"].pop(_sm_zero, None),
        lambda st: st["report"]["summary"].__setitem__(_sm_zero, _H["summary"][_sm_zero]),
        Mutation({P("report", "summary", _sm_zero): GONE}), "R40-1")

    # R41-1 on the REAL INSTALLED build: a check IDENTIFIER in the child's INVOCATION
    # evidence must be a REAL int, never a bool/float. ``True == 1`` and
    # ``hash(True) == hash(1)`` (and ``1.0 == 1``), so a recorded ``true``/``1.0``
    # would be counted as id 1 in valid_invocations and satisfy the invocation proof
    # as if check 1's function had run — the same impersonation R40-1 closed for the
    # REPORT's check ids, left open in the child's invocation evidence. Reproduced on
    # real Blender 5.2.3: against THIS genuine 27-check scan's recorded evidence,
    # replacing invoked id 1 with ``true`` or ``1.0`` certified before the fix. The
    # honest baseline (v_ok above) CERTIFIES, so a rejection here that cites R41-1 and
    # also surfaces the displaced id as "never invoked" proves the mutation is what
    # caused it (R41-2 discrimination). The report itself is untouched (still the real
    # certifying report), so only the invocation-evidence type is under test.
    _i1 = next((i for i, x in enumerate(inv_ok.get("invoked", []))
                if type(x) is int and x == 1), 0)

    def _invoked_tamper(label, repl):
        def _mut(st):
            st["inv"]["invoked"][_i1] = repl           # id 1 -> impersonating value
        def _rev(st):
            st["inv"]["invoked"][_i1] = 1
        ok, v, changed = _ctl_diff_outcome(_mut, _rev, Mutation({P("inv", "invoked", I(_i1)): repl}),
                                           "R41-1", "never invoked")
        check(label, ok, "changed=%s honest=%s -> %s"
              % (changed, v_ok.ok, "; ".join(r for r in v.reasons
                                             if "R41-1" in r or "never invoked" in r)[:110]))
    _invoked_tamper(
        "CLI child whose INVOCATION evidence records a bool id (true impersonating "
        "id 1) is REJECTED for R41-1 (honest baseline certifies)", True)
    _invoked_tamper(
        "CLI child whose INVOCATION evidence records a float id (1.0 impersonating "
        "id 1) is REJECTED for R41-1 (honest baseline certifies)", 1.0)

    # R42-1 on the REAL INSTALLED build: the findings comparison is EXACT
    # (type/null-preserving). A report that swaps a genuine finding's null
    # object/hint for "" (or a value for its string form) no longer matches the
    # recorded evidence. The honest baseline (v_ok) certifies; the swap is REJECTED
    # for R25-1. The report stays complete and the recorded evidence is untouched.
    # Deterministically locate a honest finding cell to tamper, so the controlled
    # negatives declare EXACT leaf paths (R45-4). _nf = (check-index, finding-index)
    # of the first finding whose object (preferred) or hint is null in the honest
    # report; _ff = (check-index, finding-index) of the first finding of any kind.
    def _locate(field):
        for _ci, _c in enumerate(_H.get("checks", [])):
            for _fi, _f in enumerate(_c.get("findings") or []):
                if _f.get(field) is None:
                    return _ci, _fi
        return None
    _nf_field = "object" if _locate("object") else "hint"
    _nf_ci, _nf_fi = _locate(_nf_field)
    _ff_ci, _ff_fi = next(((ci, 0) for ci, c in enumerate(_H.get("checks", []))
                           if (c.get("findings") or [])), (0, 0))

    def _swap_null_cell(_d):
        _d["checks"][_nf_ci]["findings"][_nf_fi][_nf_field] = ""   # null -> ""
    def _unswap_null_cell(_d):
        _d["checks"][_nf_ci]["findings"][_nf_fi][_nf_field] = None
    _report_cache_or_find_tamper(
        "CLI child whose report swaps a finding's null %s for \"\" is "
        "REJECTED for R25-1 (exact, type/null-preserving findings match) (R42-1)"
        % _nf_field,
        _swap_null_cell, _unswap_null_cell,
        Mutation({P("report", "checks", I(_nf_ci), "findings", I(_nf_fi), _nf_field): ""}),
        "R25-1")

    # R42-2 on the REAL INSTALLED build: a findings-evidence id key must be CANONICAL.
    # Aliasing the recorded key "1" to "01" / " 1 " (both int('..')==1) is REJECTED
    # for R42-2, where the honest baseline certifies.
    def _evidence_key_tamper(label, newkey):
        def _mut(st):
            f = st["inv"]["findings"]
            f[newkey] = f.pop("1")                 # key "1" -> alias
        def _rev(st):
            f = st["inv"]["findings"]
            f["1"] = f.pop(newkey)
        ok, v, changed = _ctl_diff_outcome(
            _mut, _rev,
            Mutation({P("inv", "findings", "1"): GONE,
                      P("inv", "findings", newkey): inv_ok["findings"]["1"]}), "R42-2")
        check(label, ok, "changed=%s honest=%s -> %s"
              % (changed, v_ok.ok,
                 "; ".join(r for r in v.reasons if "R42-2" in r)[:130]))
    _evidence_key_tamper(
        "CLI child whose findings-evidence key \"1\" is aliased to \"01\" is REJECTED "
        "for R42-2 (canonical id keys only)", "01")
    _evidence_key_tamper(
        "CLI child whose findings-evidence key \"1\" is aliased to \" 1 \" is REJECTED "
        "for R42-2", " 1 ")

    # R42-3 on the REAL INSTALLED build: a cache block that claims measured=False
    # while NOTHING is unmeasured (empty items, unmeasured 0), or a successful
    # enumeration carrying an error field, is a contradiction. Set BOTH the report
    # and the recorded evidence to the block (anchor MATCHES) so R42-3 — not the
    # R36-1 anchor — is what rejects. Honest baseline certifies.
    _hon_cu = json.loads(json.dumps(_H.get("cache_disk_usage") or {}))
    _hon_ic = json.loads(json.dumps(inv_ok.get("cache") or {}))

    def _cache_contra_tamper(label, overrides, declared, *tags):
        # R46-6/R47-4: apply ``overrides`` as a MINIMAL MERGE onto the honest cache
        # block for BOTH the report and the recorded evidence (so the R36-1 anchor
        # MATCHES and the internal-consistency rule under test — not the anchor — is
        # what rejects). ``declared`` is an INDEPENDENT statement of the intended leaf
        # paths (use ``_ccl``), NOT derived from ``overrides``: deriving it from the
        # overrides meant a smuggled SECOND defect (e.g. ``error`` plus
        # ``total_bytes=-1``) automatically joined the declaration, both reverted, and
        # the intended rule still fired — exact-path equality against an
        # override-derived declaration cannot catch that. An independent declaration
        # makes the extra leaf exceed it and FLAGS the test (R47-4). The inverse
        # restores the honest block, so the reversion re-certifies (R45-4/R46-4).
        merged_cu = {**_hon_cu, **overrides}
        merged_ic = {**_hon_ic, **overrides}
        def _mut(st):
            st["report"]["cache_disk_usage"] = json.loads(json.dumps(merged_cu))
            st["inv"]["cache"] = json.loads(json.dumps(merged_ic))
        def _rev(st):
            st["report"]["cache_disk_usage"] = json.loads(json.dumps(_hon_cu))
            st["inv"]["cache"] = json.loads(json.dumps(_hon_ic))
        ok, v, changed = _ctl_diff_outcome(_mut, _rev, declared, *tags)
        ok = ok and v.info.get("cache_anchored") is True
        check(label, ok, "anchored=%s changed=%s -> %s"
              % (v.info.get("cache_anchored"), changed,
                 "; ".join(r for r in v.reasons if tags and tags[0] in r)[:130]))
    _cache_contra_tamper(
        "CLI child whose cache claims measured=False with empty items + unmeasured=0 "
        "(nothing unmeasured, anchor MATCHES) is REJECTED for R42-3",
        {"unmeasured": 0, "items": []}, _ccl(unmeasured=0, items=[]), "R42-3")
    _cache_contra_tamper(
        "CLI child whose cache claims a successful enumeration carrying an error field "
        "(anchor MATCHES) is REJECTED for R42-3",
        {"error": "boom"}, _ccl(error="boom"), "R42-3")

    # ===================== R43 on the REAL INSTALLED build =====================
    # R43-1: the report's finding SHAPE/TYPES are validated independently of the
    # evidence match. On the genuine report, drop a finding's "hint" key or replace
    # a finding dict with a raw array -> REJECTED for R43-1, honest baseline certifies.
    _hon_hint = _H["checks"][_ff_ci]["findings"][_ff_fi].get("hint")
    def _drop_a_hint(_d):
        del _d["checks"][_ff_ci]["findings"][_ff_fi]["hint"]
    def _restore_a_hint(_d):
        _d["checks"][_ff_ci]["findings"][_ff_fi]["hint"] = _hon_hint
    _report_cache_or_find_tamper(
        "CLI child whose report drops a finding's 'hint' key is REJECTED for R43-1 "
        "(finding-shape gate, independent of evidence)",
        _drop_a_hint, _restore_a_hint,
        Mutation({P("report", "checks", I(_ff_ci), "findings", I(_ff_fi), "hint"): GONE}),
        "R43-1")

    _hon_find = json.loads(json.dumps(
        _H["checks"][_ff_ci]["findings"][_ff_fi]))
    def _raw_array_finding(_d):
        _f = _d["checks"][_ff_ci]["findings"][_ff_fi]
        _d["checks"][_ff_ci]["findings"][_ff_fi] = [
            _f.get("status"), _f.get("object"), _f.get("message"), _f.get("hint")]
    def _unraw_finding(_d):
        _d["checks"][_ff_ci]["findings"][_ff_fi] = json.loads(json.dumps(_hon_find))
    _report_cache_or_find_tamper(
        "CLI child whose report replaces a finding dict with a raw array is REJECTED "
        "for R43-1", _raw_array_finding, _unraw_finding,
        # R49-2: the replacement VALUE is stated independently from the pristine finding
        Mutation({P("report", "checks", I(_ff_ci), "findings", I(_ff_fi)):
                  [_hon_find.get("status"), _hon_find.get("object"),
                   _hon_find.get("message"), _hon_find.get("hint")]}), "R43-1")

    # R43-2: an EXTRA findings-evidence key OUTSIDE the registry is REJECTED, not
    # ignored by the expected-id loop. Honest baseline certifies. The key is the
    # first id past the live registry (it was 28 while there were 27 checks; #28
    # is a real check since the render-readiness checks), so it stays out of range
    # as checks are added.
    _xk = str(max(registry_ids) + 1)
    def _extra_evidence_key_tamper(label, which):
        def _mut(st):
            st["inv"].setdefault(which, {})[_xk] = (
                [["WARNING", None, "ghost", None]] if which == "findings"
                else {"display": "g", "name": "g", "group": "g"})
        def _rev(st):
            st["inv"][which].pop(_xk, None)
        ok, v, changed = _ctl_diff_outcome(
            _mut, _rev,
            Mutation({P("inv", which, _xk): ([["WARNING", None, "ghost", None]]
                                              if which == "findings"
                                              else {"display": "g", "name": "g",
                                                    "group": "g"})}), "R43-2")
        check(label, ok, "changed=%s honest=%s -> %s"
              % (changed, v_ok.ok,
                 "; ".join(r for r in v.reasons if "R43-2" in r)[:130]))
    _extra_evidence_key_tamper(
        "CLI child whose findings-evidence carries an EXTRA key (first id past the "
        "registry) is REJECTED for R43-2", "findings")
    _extra_evidence_key_tamper(
        "CLI child whose meta-evidence carries an EXTRA key (first id past the registry) is REJECTED for "
        "R43-2", "meta")

    # R43-3: a successful enumeration carrying a FALSY 'error' key (null/false/0/""/[])
    # is REJECTED — the production success schema omits it entirely. Anchor MATCHES.
    for _ferr in (None, False, 0, "", []):
        _cache_contra_tamper(
            "CLI child whose cache reports a successful enumeration with a FALSY "
            "error=%r key (anchor MATCHES) is REJECTED for R43-3" % (_ferr,),
            {"error": _ferr}, _ccl(error=_ferr), "R43-3")

    # R43-4: reproduce the schema=true PLUS blender="9.9.9" double-defect THROUGH the
    # REAL shared controlled helper. A clean single mutation (blender only) is a VALID
    # controlled negative (revert restores); the double-defect with a revert that only
    # undoes blender leaves schema=true, so reversion does NOT restore -> the helper
    # FLAGS it (ok False). Proves the real helper, not a bespoke self-test, excludes a
    # smuggled simultaneous defect.
    _clean_ok, _clean_det = _ctl_report_outcome(
        lambda st: st["report"].__setitem__("blender", "9.9.9"),
        lambda st: st["report"].__setitem__("blender", _H["blender"]),
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    # R44-2: the double-defect with BOTH fields reverted — reversion RESTORES
    # certification, so a reversion-only helper would accept it; the single-cause
    # path-diff ({report.schema, report.blender} ⊄ {report.blender}) FLAGS it.
    _dirty_ok, _dirty_det = _ctl_report_outcome(
        lambda st: (st["report"].__setitem__("blender", "9.9.9"),
                    st["report"].__setitem__("schema", True)),
        lambda st: (st["report"].__setitem__("blender", _H["blender"]),
                    st["report"].__setitem__("schema", _H["schema"])),
        Mutation({P("report", "blender"): "9.9.9"}), "R28-2")
    check("R43-4/R44-2: the REAL controlled helper ACCEPTS a clean single-mutation "
          "(R28-2) but FLAGS a schema+blender double-defect even with BOTH reverted "
          "(single-cause path-diff, not reversion alone)",
          (_clean_ok is True) and (_dirty_ok is False),
          "clean=%s dirty=%s | clean:%s | dirty:%s"
          % (_clean_ok, _dirty_ok, _clean_det[:50], _dirty_det[:50]))

    # R45-4: _ctl_diff_outcome now requires EXACT declared leaf paths AND a genuine
    # reversion (mutate THEN the explicit inverse must re-certify), closing the two
    # holes the R45 review found in the prior helper: broad subtree prefixes admitted
    # independent defects under one block, and "the untouched baseline certifies" was
    # standing in for an actual reversion. Prove on the REAL build:
    #  (a) a genuine single-leaf mutation with a matching inverse is ACCEPTED.
    _d45a_ok, _, _ = _ctl_diff_outcome(
        lambda st: st["report"].__setitem__("schema", True),
        lambda st: st["report"].__setitem__("schema", _H["schema"]),
        Mutation({P("report", "schema"): True}), "R40-1")
    check("R45-4: _ctl_diff_outcome ACCEPTS a genuine single-leaf mutation with a "
          "matching inverse", _d45a_ok is True, "accepted=%s" % _d45a_ok)
    #  (b) a TWO-leaf mutation DECLARING only one path is FLAGGED (changed ⊄ declared),
    #      even though its inverse reverts both — exact single-cause, not a subtree.
    _d45b_ok, _, _ = _ctl_diff_outcome(
        lambda st: (st["report"].__setitem__("schema", True),
                    st["report"].__setitem__("blender", "9.9.9")),
        lambda st: (st["report"].__setitem__("schema", _H["schema"]),
                    st["report"].__setitem__("blender", _H["blender"])),
        Mutation({P("report", "schema"): True}), "R40-1")  # declares ONE path; mutation touched TWO
    check("R45-4: _ctl_diff_outcome FLAGS a two-leaf mutation that declares only one "
          "path (exact leaf paths, no subtree prefix)", _d45b_ok is False,
          "flagged=%s" % (not _d45b_ok))
    #  (c) a mutation whose inverse does NOT fully undo (a smuggled second defect the
    #      revert leaves behind) FAILS the reversion and is FLAGGED.
    _d45c_ok, _, _ = _ctl_diff_outcome(
        lambda st: (st["report"].__setitem__("schema", True),
                    st["report"].__setitem__("blender", "9.9.9")),
        lambda st: st["report"].__setitem__("schema", _H["schema"]),  # blender NOT reverted
        Mutation({P("report", "schema"): True, P("report", "blender"): "9.9.9"}), "R40-1")
    check("R45-4: _ctl_diff_outcome FLAGS a mutation whose inverse leaves a second "
          "defect (genuine reversion, not the untouched baseline)", _d45c_ok is False,
          "flagged=%s" % (not _d45c_ok))

    # R46 self-tests on the REAL build: prove the hardened controlled helpers reject
    # the vacuous-pass classes the R46 review found, and still accept a clean negative.
    #  R46-4: the reversion must RESTORE the baseline EXACTLY, not merely re-certify.
    #  A revert that re-certifies but leaves a residual (gate-ignored) key behind is
    #  FLAGGED — the old helper re-mutated a fresh copy and only checked re-certification.
    _r46rev_ok, _ = _ctl_report_outcome(
        lambda st: st["report"].__setitem__("schema", True),
        lambda st: (st["report"].__setitem__("schema", _H["schema"]),
                    st["report"].__setitem__("_residual", "x")),  # re-certifies, not restored
        Mutation({P("report", "schema"): True}), "R40-1")
    check("R46-4: _ctl_report_outcome FLAGS a reversion that re-certifies but leaves a "
          "residual change (EXACT restoration of the actual mutated state required)",
          _r46rev_ok is False, "flagged=%s" % (not _r46rev_ok))
    #  R46-6: a no-op mutation (declares a path but changes nothing) is FLAGGED — the
    #  declared spec must be NONEMPTY.
    _r46noop_ok, _ = _ctl_report_outcome(lambda st: None, lambda st: None,
                                         Mutation({P("report", "schema"): 2}), "R40-1")
    check("R46-6: _ctl_report_outcome FLAGS a no-op mutation (nonempty declared spec "
          "required)", _r46noop_ok is False, "flagged=%s" % (not _r46noop_ok))
    #  R46-6: an OVER-declared mutation (changes one leaf, declares two) is FLAGGED —
    #  the change must EXACTLY equal the declared leaves, not merely be a subset.
    _r46over_ok, _ = _ctl_report_outcome(
        lambda st: st["report"].__setitem__("schema", True),
        lambda st: st["report"].__setitem__("schema", _H["schema"]),
        Mutation({P("report", "schema"): True,
                  P("report", "blender"): "9.9.9"}), "R40-1")   # over-declared
    check("R46-6: _ctl_report_outcome FLAGS a mutation that does not EXACTLY match the "
          "declared leaves (over-declared, not a subset)", _r46over_ok is False,
          "flagged=%s" % (not _r46over_ok))
    #  R46-5: a sidecar whose invoked container is a non-list (object) is REJECTED by
    #  the gate's raw-container validation, not coerced to keys. Controlled single-cause.
    _r46inv_ok, _r46inv_v, _r46inv_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__("invoked", {"1": 1}),
        lambda st: st["inv"].__setitem__("invoked",
                                         json.loads(json.dumps(inv_ok["invoked"]))),
        Mutation({P("inv", "invoked"): {"1": 1}}), "R46-5")
    check("R46-5: a sidecar whose invoked container is a non-list (object) is REJECTED "
          "for R46-5 (raw container validated, not coerced)", _r46inv_ok,
          "changed=%s -> %s" % (_r46inv_ch, "; ".join(r for r in _r46inv_v.reasons
                                                       if "R46-5" in r)[:110]))

    # R47 self-tests on the REAL build.
    #  R47-4: the cache tampers declare their intended leaves INDEPENDENTLY of the
    #  override, so a smuggled SECOND defect (an override leaf beyond the declaration)
    #  makes the actual diff exceed the declared set and is FLAGGED — exact-path
    #  equality against an override-derived declaration could not catch it.
    _r47smug_ok, _, _ = _ctl_diff_outcome(
        lambda st: st["report"].__setitem__(
            "cache_disk_usage",
            json.loads(json.dumps({**_HC, "total_bytes": 0, "measured": True}))),
        lambda st: st["report"].__setitem__(
            "cache_disk_usage", json.loads(json.dumps(_HC))),
        _rcl(total_bytes=0),  # declares ONE leaf; override touched TWO
        "R30-1")
    check("R47-4: a cache tamper smuggling a second defect beyond the independent "
          "declaration is FLAGGED (actual diff exceeds declared)",
          _r47smug_ok is False, "flagged=%s" % (not _r47smug_ok))
    #  R47-6: the evidence ENVELOPE schema must be the integer 1 — tampering it to
    #  false (or deleting it) is REJECTED, controlled single-cause.
    _r47sch_ok, _r47sch_v, _r47sch_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__("schema", False),
        lambda st: st["inv"].__setitem__("schema", 2),
        Mutation({P("inv", "schema"): False}), "R47-6")
    check("R47-6: an evidence-envelope schema tampered to false is REJECTED for R47-6 "
          "(the envelope is validated, not ignored)", _r47sch_ok,
          "changed=%s -> %s" % (_r47sch_ch, "; ".join(r for r in _r47sch_v.reasons
                                                       if "R47-6" in r)[:110]))

    # R48 self-tests on the REAL build (now via the shared mutation_decl module).
    #  R48-3: _diff_paths uses structured TYPED PATH TUPLES, so two structurally-distinct
    #  changes never collapse, and an added/removed array element is its OWN path (not
    #  merely a length change). They may RENDER alike — irrelevant since R49-2, because
    #  nothing compares rendered text any more.
    _r48ex = _diff_paths({"items": [1]}, {"items": [1, 2], "items[len]": 99})
    _r48lp = P("items", LEN)           # list-length change under "items"
    _r48kp = P("items[len]")           # literal sibling key "items[len]"
    check("R48-3: a list-length change and a literal 'items[len]' key are DISTINCT "
          "structured paths (the old string form collapsed them)",
          _r48lp in _r48ex and _r48kp in _r48ex and _r48lp != _r48kp,
          "paths=%s" % sorted(md.render(t) for t in _r48ex))
    _r48c_ok, _r48c_diag = md.verify({"items": [1]}, {"items": [1, 2], "items[len]": 99},
                                     Mutation({P("items", LEN): 2, P("items", I(1)): 2}))
    check("R48-3/R49-2: declaring only the length change FLAGS the smuggled literal "
          "'items[len]' key (structured comparison, no render collapse)",
          _r48c_ok is False, "undeclared=%s" % _r48c_diag["undeclared"])
    _r48ae = _diff_paths({"x": [{"a": 1}]}, {"x": [{"a": 1}, {"a": 9, "S": True}]})
    check("R48-3: an appended array element is inspected (its index is a path), not "
          "merely a length change", P("x", LEN) in _r48ae and P("x", I(1)) in _r48ae,
          "paths=%s" % sorted(md.render(t) for t in _r48ae))
    #  R48-3 in the REAL controlled helper: a cache tamper that removes the honest item
    #  (items 1 -> 0) while DECLARING only the length path (omitting the removed element
    #  index) is FLAGGED — element granularity is enforced, not merely length.
    _r48el_ok, _, _ = _ctl_diff_outcome(
        lambda st: (st["report"].__setitem__(
                        "cache_disk_usage",
                        json.loads(json.dumps({**_hon_cu, "unmeasured": 0, "items": []}))),
                    st["inv"].__setitem__(
                        "cache",
                        json.loads(json.dumps({**_hon_ic, "unmeasured": 0, "items": []})))),
        lambda st: (st["report"].__setitem__("cache_disk_usage",
                                             json.loads(json.dumps(_hon_cu))),
                    st["inv"].__setitem__("cache", json.loads(json.dumps(_hon_ic)))),
        Mutation({P("report", "cache_disk_usage", "unmeasured"): 0,
                  P("report", "cache_disk_usage", "items", LEN): 0,
                  P("inv", "cache", "unmeasured"): 0,
                  P("inv", "cache", "items", LEN): 0}),   # OMITS the removed items[0]
        "R42-3")
    check("R48-3: the REAL controlled helper FLAGS an items removal that declares only "
          "[len] (the removed element index is its own path)", _r48el_ok is False,
          "flagged=%s" % (not _r48el_ok))

    # R49 self-tests on the REAL build.
    #  R49-2: structured, VALUE-carrying declarations. A report-only cache tamper that
    #  APPENDS an item carrying a smuggled extra field, declared as the clean item, has a
    #  changed-path set EQUAL to the declared one (a paths-only check passed it) — the
    #  declared VALUE comparison now FLAGS it. The same append without the smuggled field
    #  matches its declaration and is rejected for R36-1 (positive control).
    _r49_items = list(_HC.get("items") or [])
    _r49_clean = {"object": "GhostCache", "system": "Cloth", "bytes": None}
    _r49_dirty = dict(_r49_clean, SMUGGLED=True)
    _r49_decl = _rcl(items=_r49_items + [_r49_clean])

    def _r49_append(item):
        return lambda st: st["report"]["cache_disk_usage"].__setitem__(
            "items", json.loads(json.dumps(_r49_items + [item])))
    _r49_rev = (lambda st: st["report"]["cache_disk_usage"].__setitem__(
        "items", json.loads(json.dumps(_r49_items))))
    _r49_paths_equal = (_diff_paths(
        {"report": {"cache_disk_usage": json.loads(json.dumps(_HC))}},
        {"report": {"cache_disk_usage": dict(json.loads(json.dumps(_HC)),
                                             items=_r49_items + [_r49_dirty])}})
        == _r49_decl.paths())
    _r49d_ok, _r49d_v, _r49d_ch = _ctl_diff_outcome(_r49_append(_r49_dirty), _r49_rev,
                                                    _r49_decl, "R36-1")
    check("R49-2: an APPENDED cache item carrying a smuggled field is FLAGGED (changed "
          "paths equal the declared paths; the declared VALUE does not match)",
          _r49_paths_equal and _r49d_ok is False,
          "paths_equal=%s flagged=%s changed=%s" % (_r49_paths_equal, not _r49d_ok,
                                                     _r49d_ch[:4]))
    _r49c_ok, _r49c_v, _r49c_ch = _ctl_diff_outcome(_r49_append(_r49_clean), _r49_rev,
                                                    _r49_decl, "R36-1")
    check("R49-2: the same append WITHOUT the smuggled field matches its declaration and "
          "is REJECTED for R36-1 (positive control)", _r49c_ok,
          "changed=%s -> %s" % (_r49c_ch[:4], "; ".join(
              r for r in _r49c_v.reasons if "R36-1" in r)[:100]))
    _r49_refused = False
    try:
        _ctl_diff_outcome(lambda st: st["report"].__setitem__("overall", "PASS"),
                          lambda st: st["report"].__setitem__("overall", _H["overall"]),
                          {"report.overall"}, "R26-1")
    except TypeError:
        _r49_refused = True
    check("R49-2: a STRING path-set declaration is REFUSED by the real helper "
          "(rendering is diagnostics-only)", _r49_refused, "refused=%s" % _r49_refused)

    def _rej_ok(v, tag):
        return (not v.ok) and any(tag in r for r in v.reasons)

    #  R49-3: absent vs malformed exit-code declarations, on THIS build's genuine report.
    #  The sidecar reader returns ABSENT for no file, the int for the canonical form,
    #  and the RAW text for anything else; the gate rejects a raw/garbled or explicitly
    #  null declaration and accepts an absent one.
    _r49dir = tempfile.mkdtemp(prefix="acc_r49_code_")
    _r49cp = os.path.join(_r49dir, "x.code")
    _r49_absent = _read_declared_code(_r49cp)
    _r49_forms = {}
    for _txt in (str(rc_ok), str(rc_ok) + "\n", " %d" % rc_ok, "+%d" % rc_ok,
                 "0%d" % rc_ok, "%d.0" % rc_ok, ""):
        with open(_r49cp, "w", encoding="utf-8") as _fh:
            _fh.write(_txt)
        _r49_forms[_txt] = _read_declared_code(_r49cp)
    _r49_canon_ok = (_r49_forms[str(rc_ok)] == rc_ok
                     and _r49_forms[str(rc_ok) + "\n"] == rc_ok
                     and type(_r49_forms[str(rc_ok)]) is int)
    _r49_garbled = [t for t in (" %d" % rc_ok, "+%d" % rc_ok, "0%d" % rc_ok,
                                "%d.0" % rc_ok, "")
                    if not _rej_ok(gate_check.valid_cli_report(
                        rc_ok, raw_ok, child_stderr=out_ok, allowed_codes=(0, 1, 2),
                        declared_code=_r49_forms[t]), "R48-4")]
    check("R49-3: the exit-code sidecar reader returns ABSENT for no file, the int for "
          "the canonical form, and every garbled form is REJECTED by the gate (never "
          "silently treated as absent)",
          _r49_absent is gate_check.ABSENT and _r49_canon_ok and not _r49_garbled,
          "absent=%s canon=%s garbled_not_rejected=%r"
          % (_r49_absent is gate_check.ABSENT, _r49_canon_ok, _r49_garbled))
    _r49_null = gate_check.valid_cli_report(rc_ok, raw_ok, child_stderr=out_ok,
                                            allowed_codes=(0, 1, 2), declared_code=None)
    _r49_abs = gate_check.valid_cli_report(rc_ok, raw_ok, child_stderr=out_ok,
                                           allowed_codes=(0, 1, 2),
                                           declared_code=gate_check.ABSENT)
    check("R49-3: on the genuine report, an explicitly NULL declared exit code is "
          "REJECTED while an ABSENT one is accepted",
          _rej_ok(_r49_null, "R49-3") and _r49_abs.ok,
          "null=%s absent=%s" % ("; ".join(_r49_null.reasons)[:90], _r49_abs.ok))
    #  R49-3 end-to-end through _certify: an evidence envelope that writes provenance as
    #  an explicit null is malformed (not absent) — controlled, single-cause.
    _r49pv_ok, _r49pv_v, _r49pv_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__("provenance", None),
        lambda st: st["inv"].__setitem__("provenance",
                                         json.loads(json.dumps(inv_ok["provenance"]))),
        Mutation({P("inv", "provenance"): None}), "R49-3")
    check("R49-3: an evidence envelope whose provenance is an explicit null is REJECTED "
          "as malformed (R49-3), not read as absent", _r49pv_ok,
          "changed=%s -> %s" % (_r49pv_ch, "; ".join(
              r for r in _r49pv_v.reasons if "R49-3" in r)[:110]))

    # ===================== R44 on the REAL INSTALLED build =====================
    # R44-3: a TOP-LEVEL 'error' key (even null) on an otherwise honest report is
    # REJECTED by presence — the production schema omits it. Controlled (single-cause).
    _report_cache_or_find_tamper(
        "CLI child whose report carries a top-level error=null key is REJECTED for "
        "R44-3 (key presence, not truthiness)",
        lambda _d: _d.__setitem__("error", None),
        lambda _d: _d.pop("error", None), Mutation({P("report", "error"): None}), "R44-3")
    # R44-4: the findings/meta evidence must be a JSON OBJECT. A LIST (of pairs)
    # cannot impersonate the map (no dict() coercion). Controlled (single-cause).
    _hon_fe = json.loads(json.dumps(inv_ok.get("findings")))
    _hon_me = json.loads(json.dumps(inv_ok.get("meta")))
    _r44f_ok, _r44f_v, _r44f_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__(
            "findings", [[k, v] for k, v in st["inv"]["findings"].items()]),
        lambda st: st["inv"].__setitem__("findings", json.loads(json.dumps(_hon_fe))),
        Mutation({P("inv", "findings"): [[k, v] for k, v in _hon_fe.items()]}), "R44-4")
    check("CLI child whose findings-evidence is a LIST (of pairs) is REJECTED for "
          "R44-4 (container type validated, not coerced)", _r44f_ok,
          "changed=%s -> %s" % (_r44f_ch, "; ".join(r for r in _r44f_v.reasons
                                                    if "R44-4" in r)[:110]))
    _r44mt_ok, _r44mt_v, _r44mt_ch = _ctl_diff_outcome(
        lambda st: st["inv"].__setitem__(
            "meta", [[k, v] for k, v in st["inv"]["meta"].items()]),
        lambda st: st["inv"].__setitem__("meta", json.loads(json.dumps(_hon_me))),
        Mutation({P("inv", "meta"): [[k, v] for k, v in _hon_me.items()]}), "R44-4")
    check("CLI child whose meta-evidence is a LIST (of pairs) is REJECTED for R44-4",
          _r44mt_ok, "changed=%s -> %s"
          % (_r44mt_ch, "; ".join(r for r in _r44mt_v.reasons if "R44-4" in r)[:110]))
    # R44-5: display/name/group are TEXT — a NUMERIC value matching in BOTH the report
    # and the recorded meta is REJECTED. Touches the report check and the meta entry
    # for id 1 (two declared paths). Controlled (single-cause).
    _hon_disp0 = _H["checks"][0]["display"]
    _hon_meta1_disp = inv_ok["meta"]["1"]["display"]
    def _r44_numeric_meta(st):
        st["report"]["checks"][0]["display"] = 123
        st["inv"]["meta"]["1"]["display"] = 123
    def _r44_numeric_meta_rev(st):
        st["report"]["checks"][0]["display"] = _hon_disp0
        st["inv"]["meta"]["1"]["display"] = _hon_meta1_disp
    _r44n_ok, _r44n_v, _r44n_ch = _ctl_diff_outcome(
        _r44_numeric_meta, _r44_numeric_meta_rev,
        Mutation({P("report", "checks", I(0), "display"): 123,
                  P("inv", "meta", "1", "display"): 123}), "R44-5")
    check("CLI child with a NUMERIC display matching in report+meta is REJECTED for "
          "R44-5 (strings required independently)", _r44n_ok,
          "changed=%s -> %s" % (_r44n_ch, "; ".join(r for r in _r44n_v.reasons
                                                    if "R44-5" in r)[:110]))

    # ===================== R51 on the REAL INSTALLED build =====================
    # R51-1: every report/evidence container has a CLOSED key set. ONE schema-foreign
    # key added to the genuine certifying pair — report top level, a report check, the
    # evidence envelope, provenance, or a per-check meta entry — used to certify; each
    # is now REJECTED for R51-1. Controlled (single-cause, value-carrying declaration,
    # exact reversion), on THIS build's genuine report + evidence.
    _ctl_report(
        "CLI child whose report carries a schema-foreign top-level key "
        "certified=true is REJECTED for R51-1",
        lambda st: st["report"].__setitem__("certified", True),
        lambda st: st["report"].pop("certified", None),
        Mutation({P("report", "certified"): True}), "R51-1")
    _ctl_report(
        "CLI child whose report check carries a schema-foreign key error=... is "
        "REJECTED for R51-1",
        lambda st: st["report"]["checks"][0].__setitem__("error", "check crashed"),
        lambda st: st["report"]["checks"][0].pop("error", None),
        Mutation({P("report", "checks", I(0), "error"): "check crashed"}), "R51-1")
    _ctl_report(
        "CLI child whose evidence ENVELOPE carries a schema-foreign key tampered=true "
        "is REJECTED for R51-1",
        lambda st: st["inv"].__setitem__("tampered", True),
        lambda st: st["inv"].pop("tampered", None),
        Mutation({P("inv", "tampered"): True}), "R51-1")
    _ctl_report(
        "CLI child whose evidence PROVENANCE carries a schema-foreign key "
        "blender_hash=null is REJECTED for R51-1",
        lambda st: st["inv"]["provenance"].__setitem__("blender_hash", None),
        lambda st: st["inv"]["provenance"].pop("blender_hash", None),
        Mutation({P("inv", "provenance", "blender_hash"): None}), "R51-1")
    _ctl_report(
        "CLI child whose evidence META entry carries a schema-foreign key "
        "display_alt=123 is REJECTED for R51-1",
        lambda st: st["inv"]["meta"]["1"].__setitem__("display_alt", 123),
        lambda st: st["inv"]["meta"]["1"].pop("display_alt", None),
        Mutation({P("inv", "meta", "1", "display_alt"): 123}), "R51-1")
    # R51-2: the completion-record opener skips ANY Unicode whitespace / invisible
    # format character, so a contradictory ACCEPT_DONE behind a zero-width space (or
    # NBSP) beside the genuine record is MALFORMED and fatal, not ignored.
    _r51_acc = ("Windows functional acceptance: 124 passed, 0 failed, 124 total\n"
                "ACCEPT_DONE version=5.2.3 passed=124 failed=0 total=124 "
                "expected=124 consistent=yes ok=yes\n")
    _r51_bad = ("ACCEPT_DONE version=5.2.3 passed=123 failed=1 total=124 "
                "expected=124 consistent=yes ok=no\n")
    _r51_hon = gate_check.evaluate_log(_r51_acc, exit_code=0, min_total=25,
                                       expected_version="5.2.3",
                                       sentinel_keyword="ACCEPT_DONE")
    _r51_rej = [_pre for _pre in ("​", " ")
                if _rej_ok(gate_check.evaluate_log(
                    _r51_acc + _pre + _r51_bad, exit_code=0, min_total=25,
                    expected_version="5.2.3", sentinel_keyword="ACCEPT_DONE"), "R48-2")]
    check("R51-2: a ZWSP/NBSP-prefixed contradictory ACCEPT_DONE beside the genuine "
          "record is REJECTED (malformed), the genuine record alone is ACCEPTED",
          _r51_hon.ok and len(_r51_rej) == 2,
          "honest=%s rejected_prefixes=%r" % (_r51_hon.ok, _r51_rej))

    # ===================== R52 on the REAL INSTALLED build =====================
    # R52-1: the envelope is the ONE authoritative evidence record. Through the
    # single-source adapter (_certify -> valid_cli_scan_envelope), an envelope missing a
    # recorder field, or emptied entirely, is REJECTED as incomplete. Controlled.
    _hon_env_cache = json.loads(json.dumps(inv_ok["cache"]))
    _ctl_report(
        "CLI child whose evidence envelope is MISSING its cache field is REJECTED for "
        "R52-1 (incomplete envelope)",
        lambda st: st["inv"].pop("cache"),
        lambda st: st["inv"].__setitem__("cache", json.loads(json.dumps(_hon_env_cache))),
        Mutation({P("inv", "cache"): GONE}), "R52-1")
    _hon_env_all = json.loads(json.dumps(inv_ok))

    def _r52_empty(st):
        for _k in list(st["inv"]):
            st["inv"].pop(_k)

    def _r52_refill(st):
        st["inv"].update(json.loads(json.dumps(_hon_env_all)))
    _ctl_report(
        "CLI child whose evidence envelope is EMPTIED ({}) is REJECTED for R52-1",
        _r52_empty, _r52_refill,
        Mutation({P("inv", _k): GONE for _k in _hon_env_all}), "R52-1")
    # R52-1 at the SHARED validator, on THIS build's genuine pair: every evidence
    # argument stays the honest one and ONLY evidence_envelope changes — {} / schema
    # false beside evidence_schema=1 / invocations short by one — each REJECTED for
    # R52-1, while the honest envelope certifies.
    def _r52_direct(env):
        _e = json.loads(json.dumps(inv_ok))
        return gate_check.valid_cli_scan(
            rc_ok, raw_ok, _e["invoked"], _e["findings"], registry_ids,
            child_stderr=out_ok, declared_code=decl_ok, allowed_codes=(0, 1, 2),
            required_ids=CLOTH_REQUIRED_IDS, report_meta=_e["meta"], require_meta=True,
            provenance=_e["provenance"], expected_blender=EXP_BLENDER,
            expected_file=blend, require_provenance=True, require_cache_verified=True,
            cache_evidence=_e["cache"], evidence_schema=_e["schema"],
            require_evidence_schema=True, evidence_envelope=env)
    _r52_hon_v = _r52_direct(json.loads(json.dumps(inv_ok)))
    _r52_cases = {"{}": {},
                  "schema=false": dict(json.loads(json.dumps(inv_ok)), schema=False),
                  "invoked short": dict(json.loads(json.dumps(inv_ok)),
                                        invoked=list(inv_ok["invoked"])[:-1])}
    _r52_res = {_n: _rej_ok(_r52_direct(_e), "R52-1") for _n, _e in _r52_cases.items()}
    # ===================== R53 on the REAL INSTALLED build =====================
    # R53-1/2: the gate CLI reads the log as STRICT UTF-8 regardless of the machine
    # locale. Run the REAL CLI under a non-UTF-8 locale (cp1252 on the Windows runner,
    # forced ISO-8859-1 elsewhere; tests/locale_cli.py) on an acceptance-form log.
    import locale_cli as _lc
    _r53_acc = ("progress — acceptance narration\n"
                "Windows functional acceptance: 124 passed, 0 failed, 124 total\n"
                "ACCEPT_DONE version=5.2.3 passed=124 failed=0 total=124 "
                "expected=124 consistent=yes ok=yes\n")
    _r53_bad = ("ACCEPT_DONE version=5.2.3 passed=123 failed=1 total=124 "
                "expected=124 consistent=yes ok=no\n")
    _r53_args = ["--exit-code", "0", "--sentinel", "ACCEPT_DONE", "--min-total", "25",
                 "--version", "5.2.3"]
    _r53_enc = _lc.child_locale_encoding()
    _r53_hon = _lc.run_gate(_r53_acc.encode("utf-8"), *_r53_args)
    _r53_hidden = {_n: _lc.run_gate((_r53_acc + _p + _r53_bad).encode("utf-8"),
                                    *_r53_args)[0]
                   for _n, _p in (("U+2028", "x "), ("NBSP", " "),
                                  ("ZWSP", "​"))}
    check("R53-1: gate CLI under a non-UTF-8 locale (%s) — honest acceptance log "
          "ACCEPTED; U+2028/NBSP/ZWSP-hidden contradictory ACCEPT_DONE each REJECTED"
          % _r53_enc,
          _lc.locale_is_non_utf8() and _r53_hon[0] == 0
          and all(_rc == 1 for _rc in _r53_hidden.values()),
          "enc=%s honest=%s hidden=%r" % (_r53_enc, _r53_hon, _r53_hidden))
    _r53_inv = _lc.run_gate(_r53_acc.encode("utf-8").replace(b"narration",
                                                             b"narr\xe9tion"),
                            *_r53_args)
    check("R53-1: gate CLI REJECTS an acceptance log with an invalid UTF-8 byte "
          "(never replaced)", _r53_inv[0] == 1 and "R53-1" in _r53_inv[1],
          "rc=%s %s" % (_r53_inv[0], _r53_inv[1][:110]))
    # R53-2: a REAL Blender CLI child emits UTF-8 (the _CHILD_UTF8 prefix) and the
    # parent decodes it STRICTLY: a non-ASCII marker printed by the child round-trips.
    _r53_child = subprocess.run(
        [binp, "-b", "--python-expr",
         _CHILD_UTF8 + "print('R53_CHILD_UTF8 \\u2014\\u00e9\\u200b END')"],
        capture_output=True, encoding="utf-8", errors="strict", timeout=180)
    check("R53-2: a Blender CLI child's stdout is UTF-8 and is decoded strictly "
          "(non-ASCII marker round-trips)",
          "R53_CHILD_UTF8 —é​ END" in (_r53_child.stdout or ""),
          "rc=%s found=%s" % (_r53_child.returncode,
                              "R53_CHILD_UTF8 —é​ END"
                              in (_r53_child.stdout or "")))

    # ===================== R54 on the REAL INSTALLED build =====================
    # R54: certification logs are captured as RAW BYTES (tests/capture_raw.py) — never
    # decoded/re-encoded by a shell pipeline that could replace invalid bytes. A REAL
    # Blender child is the producer here: it writes an acceptance-form completion log as
    # raw bytes through the real wrapper, and the real gate CLI (non-UTF-8 locale)
    # judges the captured file.
    _r54_hon = ("Windows functional acceptance: 124 passed, 0 failed, 124 total\n"
                "ACCEPT_DONE version=5.2.3 passed=124 failed=0 total=124 "
                "expected=124 consistent=yes ok=yes\n").encode("utf-8")

    def _r54_blender(payload, rc=0):
        return [binp, "-b", "--factory-startup", "--python-expr",
                "import sys; o=sys.stdout.buffer; o.write(%r); o.flush(); "
                "sys.exit(%d)" % (payload, rc)]
    _r54_hc = _lc.capture(_r54_blender(b"note honest\n" + _r54_hon))
    _r54_hg = _lc.run_gate(_r54_hc[1], *_r53_args)
    _r54_bc = _lc.capture(_r54_blender(b"note \xff invalid\n" + _r54_hon))
    _r54_bg = _lc.run_gate(_r54_bc[1], *_r53_args)
    check("R54: a REAL Blender producer captured raw — honest acceptance log ACCEPTED; "
          "the same log with ONE invalid UTF-8 byte REJECTED (R53-1)",
          _r54_hg[0] == 0 and _r54_bg[0] == 1 and "R53-1" in _r54_bg[1],
          "honest=%s invalid=%s" % (_r54_hg[0], _r54_bg[0]))
    _r54_xc = _lc.capture(_r54_blender(b"x\xff\r\n\x00y\n", rc=5))
    check("R54: the raw capture of a REAL Blender child keeps its bytes exactly "
          "(0xFF, CRLF, NUL) and passes its exit code through",
          _r54_xc[0] == 5 and b"x\xff\r\n\x00y\n" in _r54_xc[1],
          "rc=%s found=%s" % (_r54_xc[0], b"x\xff\r\n\x00y\n" in _r54_xc[1]))

    check("R52-1: shared validator, genuine pair — honest envelope ACCEPTED; envelope "
          "{} / schema=false / invocations short (all other arguments unchanged) each "
          "REJECTED for R52-1", _r52_hon_v.ok and all(_r52_res.values()),
          "honest=%s rejected=%r" % (_r52_hon_v.ok, _r52_res))

    # R31-1 repro on the REAL INSTALLED build: the cache_inspect size helpers must
    # propagate a per-file measurement failure as unknown (None), never a silently
    # understated partial or a false verified zero, while a genuine 0-byte file
    # stays a MEASURED zero. Forced via a scandir/getsize wrapper over real files,
    # the exact "file present, size unreadable" condition (R31-1).
    import importlib as _il
    _ci = _il.import_module(MOD + ".cache_inspect")
    _sd = tempfile.mkdtemp(prefix="acc_r31_")
    for _n in ("a.vdb", "b.vdb"):
        with open(os.path.join(_sd, _n), "wb") as _fh:
            _fh.write(b"\0" * 100)
    _full = _ci._dir_size(_sd)
    _rs = os.scandir

    def _mk(fail):
        class _E:
            def __init__(s, de): s._de = de
            @property
            def name(s): return s._de.name
            @property
            def path(s): return s._de.path
            def is_symlink(s): return s._de.is_symlink()
            def is_file(s, follow_symlinks=True):
                return s._de.is_file(follow_symlinks=follow_symlinks)
            def stat(s, follow_symlinks=True):
                if fail is None or s._de.name in fail:
                    raise OSError("forced stat failure")
                return s._de.stat(follow_symlinks=follow_symlinks)

        class _C:
            def __init__(s, p): s._it = _rs(p)
            def __enter__(s): return (_E(d) for d in s._it)
            def __exit__(s, *a): s._it.close()
        return lambda p: _C(p)
    try:
        _ci.os.scandir = _mk({"a.vdb"})
        _one = _ci._dir_size(_sd)
        _ci.os.scandir = _mk(None)
        _allf = _ci._dir_size(_sd)
    finally:
        _ci.os.scandir = _rs
    _zd = tempfile.mkdtemp(prefix="acc_r31z_")
    open(os.path.join(_zd, "empty.vdb"), "wb").close()
    _zero = _ci._dir_size(_zd)
    check("Installed cache_inspect propagates a failed size measurement as unknown "
          "(None), never a partial or false zero; 0-byte stays measured (R31-1)",
          (_full == 200 and _one is None and _allf is None and _zero == 0),
          "full=%r one_fail=%r all_fail=%r zero=%r"
          % (_full, _one, _allf, _zero))

    # R32-1 / R33-1 repro on the REAL INSTALLED build: scan_orphans_in_dir must
    # propagate a failed orphan-size measurement as unknown (bytes None) while
    # detection stays independent of size; a genuine 0-byte orphan stays a measured
    # zero; and a symlinked cache file reads as UNKNOWN (None) — never a false 0 and
    # never its (possibly external) target's size presented as reclaimable (R33-1).
    _od = tempfile.mkdtemp(prefix="acc_r32o_")
    with open(os.path.join(_od, "AAAAAAAA_000001_00.bphys"), "wb") as _fh:
        _fh.write(b"x" * 300)
    _ofull = _ci.scan_orphans_in_dir(_od, set())
    try:
        _ci.os.scandir = _mk(None)   # every orphan stat fails
        _ofail = _ci.scan_orphans_in_dir(_od, set())
    finally:
        _ci.os.scandir = _rs
    _ozd = tempfile.mkdtemp(prefix="acc_r32z_")
    open(os.path.join(_ozd, "BBBBBBBB_000001_00.bphys"), "wb").close()
    _ozero = _ci.scan_orphans_in_dir(_ozd, set())

    # R33-2: no fail-open. The symlink cases need a REAL symlink; if the platform
    # refuses, the capability is recorded UNTESTED and the check FAILS (not
    # certified), never fabricated to pass. A forced os.symlink failure is proven to
    # report uncreatable rather than silently pass.
    def _mk_symlink(src, dst):
        try:
            os.symlink(src, dst)
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False

    _real_symlink = os.symlink
    try:
        os.symlink = lambda *a, **k: (_ for _ in ()).throw(OSError("forced"))
        _forced = _mk_symlink("/nope", os.path.join(tempfile.mkdtemp(prefix="acc_r33f_"), "AAAAAAAA_000009_00.bphys"))
    finally:
        os.symlink = _real_symlink
    check("Installed-build symlink test does not fail open: a forced os.symlink "
          "failure is reported as uncreatable (False), never a fabricated pass (R33-2)",
          _forced is False, "False=%r" % (_forced,))

    # Real symlink: _dir_size over a symlinked cache file -> None; an external-target
    # symlink orphan is detected (files 1) with UNKNOWN reclaimable size (bytes None).
    _syt = os.path.join(tempfile.mkdtemp(prefix="acc_r33t_"), "target.bin")
    with open(_syt, "wb") as _fh:
        _fh.write(b"y" * 300)
    _syh = tempfile.mkdtemp(prefix="acc_r33sh_")
    _made_d = _mk_symlink(_syt, os.path.join(_syh, "x.vdb"))
    _sym = _ci._dir_size(_syh) if _made_d else "UNTESTED"
    _ext = os.path.join(tempfile.mkdtemp(prefix="acc_r33e_"), "external.bin")
    with open(_ext, "wb") as _fh:
        _fh.write(b"z" * 300)
    _oh = tempfile.mkdtemp(prefix="acc_r33o_")
    _made_o = _mk_symlink(_ext, os.path.join(_oh, "AAAAAAAA_000002_00.bphys"))
    _osr = _ci.scan_orphans_in_dir(_oh, set()) if _made_o else None
    _of_ok = (len(_ofull) == 1 and _ofull[0]["bytes"] == 300
              and len(_ofail) == 1 and _ofail[0]["bytes"] is None
              and _ofail[0]["files"] == 1
              and len(_ozero) == 1 and _ozero[0]["bytes"] == 0
              and _made_d and _sym is None
              and _made_o and len(_osr) == 1 and _osr[0]["bytes"] is None
              and _osr[0]["files"] == 1)
    check("Installed cache_inspect orphan/symlink sizing: failed measurement -> "
          "unknown, detection independent, 0-byte measured, symlink size unknown "
          "(not target), external symlink orphan reclaimable unknown (R32-1/R33-1)",
          _of_ok,
          "full=%r fail=%r zero=%r symlink_dir=%r orphan_sym=%r"
          % (_ofull[0]["bytes"] if _ofull else None,
             (_ofail[0]["bytes"], _ofail[0]["files"]) if _ofail else None,
             _ozero[0]["bytes"] if _ozero else None, _sym,
             (_osr[0]["bytes"], _osr[0]["files"]) if _osr else "UNTESTED"))

    # R34-1 / R34-2 repro on the REAL INSTALLED build. An owned point-cache frame
    # that is a symlink reads as UNKNOWN (None), not the followed target's size; a
    # regular frame is still measured (positive control). A hardlinked orphan with a
    # surviving external link has UNKNOWN reclaimable size (deleting frees no
    # blocks); a genuine ordinary orphan is still measured (positive control). No
    # fail-open: a forced os.link failure is reported uncreatable, and a real
    # symlink/hardlink is required or the check FAILS as untested.
    def _mk_hardlink(src, dst):
        try:
            os.link(src, dst)
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False

    _real_link = os.link
    try:
        os.link = lambda *a, **k: (_ for _ in ()).throw(OSError("forced"))
        _forced_hl = _mk_hardlink("/nope", os.path.join(tempfile.mkdtemp(prefix="acc_r34f_"), "AAAAAAAA_000009_00.bphys"))
    finally:
        os.link = _real_link

    _pcpfx, _pcidx = "506C616E65", 0
    _pct = os.path.join(tempfile.mkdtemp(prefix="acc_r34pt_"), "ext.bin")
    with open(_pct, "wb") as _fh:
        _fh.write(b"z" * 300)
    _pcsh = tempfile.mkdtemp(prefix="acc_r34ps_")
    _made_pc = _mk_symlink(_pct, os.path.join(_pcsh, "%s_%06d_%02d.bphys" % (_pcpfx, 1, _pcidx)))
    _pc_sym = _ci._point_cache_bytes(_pcsh, _pcpfx, _pcidx, [1]) if _made_pc else "UNTESTED"
    _pcr = tempfile.mkdtemp(prefix="acc_r34pr_")
    with open(os.path.join(_pcr, "%s_%06d_%02d.bphys" % (_pcpfx, 1, _pcidx)), "wb") as _fh:
        _fh.write(b"x" * 150)
    _pc_reg = _ci._point_cache_bytes(_pcr, _pcpfx, _pcidx, [1])

    _hlo = os.path.join(tempfile.mkdtemp(prefix="acc_r34ho_"), "original.bin")
    with open(_hlo, "wb") as _fh:
        _fh.write(b"h" * 300)
    _hlh = tempfile.mkdtemp(prefix="acc_r34hh_")
    _made_hl = _mk_hardlink(_hlo, os.path.join(_hlh, "AAAAAAAA_000003_00.bphys"))
    _hlr = _ci.scan_orphans_in_dir(_hlh, set()) if _made_hl else None
    _r34_ok = (_forced_hl is False
               and _made_pc and _pc_sym is None and _pc_reg == 150
               and _made_hl and len(_hlr) == 1 and _hlr[0]["bytes"] is None
               and _hlr[0]["files"] == 1)
    check("Installed cache_inspect point-cache symlink + hardlinked orphan: pc "
          "symlink size unknown (not target), pc regular measured, hardlinked orphan "
          "reclaimable unknown, forced os.link failure not fabricated (R34-1/R34-2)",
          _r34_ok,
          "forced_link=%r pc_sym=%r pc_reg=%r hardlink_orphan=%r"
          % (_forced_hl, _pc_sym, _pc_reg,
             (_hlr[0]["bytes"], _hlr[0]["files"]) if _hlr else "UNTESTED"))

    # R35-1 repro on the REAL INSTALLED build: a logical byte count is not guaranteed
    # reclaimable physical space. An orphan whose hard-link count can't be CONFIRMED
    # as exactly one (an unknown/zero count some FUSE/network mounts report) has its
    # size withheld (None), not assumed single-link; a confirmed single link is still
    # measured; a sparse orphan's LOGICAL size is reported; and the customer-facing
    # size sentence states a LOGICAL size with a "may be less" caveat, never a bare
    # reclaim promise. The nlink override proxies every other stat field to the real
    # stat so os.path.isdir and the DirEntry size read still work.
    class _NlinkOverride(object):
        def __init__(s, real, nlink):
            s._real = real
            s.st_nlink = nlink
        def __getattr__(s, name):
            return getattr(s._real, name)
    _real_osstat = os.stat
    _r35d = tempfile.mkdtemp(prefix="acc_r35u_")
    with open(os.path.join(_r35d, "AAAAAAAA_000004_00.bphys"), "wb") as _fh:
        _fh.write(b"x" * 300)
    try:
        _ci.os.stat = lambda p, *a, **k: _NlinkOverride(_real_osstat(p, *a, **k), 0)
        _r35_unk = _ci.scan_orphans_in_dir(_r35d, set())
    finally:
        _ci.os.stat = _real_osstat
    try:
        _ci.os.stat = lambda p, *a, **k: _NlinkOverride(_real_osstat(p, *a, **k), 1)
        _r35_one = _ci.scan_orphans_in_dir(_r35d, set())
    finally:
        _ci.os.stat = _real_osstat
    _r35sp = tempfile.mkdtemp(prefix="acc_r35s_")
    _R35_LOGICAL = 32 * 1024 * 1024
    with open(os.path.join(_r35sp, "CCCCCCCC_000001_00.bphys"), "wb") as _fh:
        _fh.truncate(_R35_LOGICAL)
    _r35_sparse = _ci.scan_orphans_in_dir(_r35sp, set())
    _cc = _il.import_module(MOD + ".checks_cache")
    _r35_lbl_m = _cc._orphan_size_sentence([300])
    _r35_lbl_u = _cc._orphan_size_sentence([None, 5])
    _r35_ok = (len(_r35_unk) == 1 and _r35_unk[0]["bytes"] is None
               and _r35_unk[0]["files"] == 1
               and len(_r35_one) == 1 and _r35_one[0]["bytes"] == 300
               and len(_r35_sparse) == 1 and _r35_sparse[0]["bytes"] == _R35_LOGICAL
               and "logical size" in _r35_lbl_m and "may be less" in _r35_lbl_m
               and "reclaim" not in _r35_lbl_m.lower()
               and "couldn't be measured" in _r35_lbl_u)
    check("Installed cache_inspect/checks_cache logical-size honesty: unknown/zero "
          "nlink withholds size (None), confirmed single link measured, sparse orphan "
          "logical size reported, customer sentence states LOGICAL size with caveat "
          "and never promises reclaimable space (R35-1)",
          _r35_ok,
          "unk=%r one=%r sparse=%r lbl_meas=%r lbl_unk=%r"
          % ((_r35_unk[0]["bytes"], _r35_unk[0]["files"]) if _r35_unk else None,
             _r35_one[0]["bytes"] if _r35_one else None,
             _r35_sparse[0]["bytes"] if _r35_sparse else None,
             _r35_lbl_m, _r35_lbl_u))

    # R32-2 repro: in certification mode a cache_disk_usage that carries items but
    # drops the unmeasured count to a non-integer (null) must be REJECTED — it can
    # no longer dodge the R31-2 agreement check by garbling the summary.
    # (Earlier this POST wrote ``_rep['cache_disk_usage'] = ...`` — but in the child
    # ``_rep`` is the report MODULE, so the assignment raised TypeError and the child
    # crashed BEFORE writing any report; the gate then rejected the EMPTY report, so
    # the check passed without ever exercising the null-unmeasured path. Use the
    # ``_d = _j.loads(out)`` convention of the sibling cache POSTs so the report's
    # cache block is genuinely rewritten and the gate genuinely catches it (R32-2 on
    # the garbled summary, plus R38-1 on the null unmeasured count and R36-1 on the
    # now-divergent anchor).)
    _report_cache_block_tamper(
        "A certified cache_disk_usage with items but a null (non-integer) unmeasured "
        "count is REJECTED (R32-2, controlled)",
        {"unmeasured": None}, _rcl(unmeasured=None), "R32-2")

    # Real child-failure repro (R20-1): a child that exits 0 but produces NO
    # report (the crash-exit-0 class) must be REJECTED by the very same gate.
    bad_expr = "import sys; jp = r'%s'; sys.exit(0)  # report intentionally unwritten"
    rc_bad, decl_bad, raw_bad, out_bad, _ = cli_json_child(bad_expr)
    v_bad = gate_check.valid_cli_report(rc_bad, raw_bad, child_stderr=out_bad,
                                        declared_code=decl_bad,
                                        allowed_codes=(0, 1, 2))
    check("CLI child that exits 0 with no report is REJECTED by the gate for the "
          "empty report (R20-1)",
          (not v_bad.ok) and any("empty report" in r for r in v_bad.reasons),
          "rc=%s raw=%dB -> %s" % (rc_bad, len(raw_bad), "; ".join(v_bad.reasons)))

    # R21-1 repro: a child that writes a VALID executed report AND code=0, then
    # raises. Blender still exits 0 and the sidecar says 0, so the old
    # sidecar-only check would PASS it; the gate must REJECT it on the traceback
    # left in the child's (previously discarded) stderr and/or the real exit.
    crash_expr = ("import sys; import bl_ext.user_default.failsafe.cli as c; "
                  "jp = r'%s'; code, out = c.run(['--json']); "
                  "open(jp, 'w', encoding='utf-8').write(out); "
                  "open(jp + '.code', 'w', encoding='utf-8').write('0'); "
                  "raise RuntimeError('boom AFTER writing a valid report + code=0')")
    rc_cr, decl_cr, raw_cr, out_cr, _ = cli_json_child(crash_expr, open_blend=blend)
    v_cr = gate_check.valid_cli_report(rc_cr, raw_cr, child_stderr=out_cr,
                                       declared_code=decl_cr,
                                       allowed_codes=(0, 1, 2))
    check("CLI child that writes a valid report+code=0 then CRASHES is REJECTED on "
          "the crash signature / real exit (R21-1)",
          (not v_cr.ok) and any(("crash signature" in r) or ("exit" in r)
                                for r in v_cr.reasons),
          "rc=%s declared=%s -> %s" % (rc_cr, decl_cr, "; ".join(v_cr.reasons)))

    # R21-2 repro: force engine.run_all() to return [] in the child. The CLI then
    # emits a 27-entry report that is ALL "NOT APPLICABLE" (the static registry)
    # and exits 0 — a zero-result scan. The gate must REJECT it for lack of
    # execution evidence, even though it has 27 checks and a non-empty summary.
    empty_expr = ("import sys; "
                  "import bl_ext.user_default.failsafe.engine as e; "
                  "e.run_all = (lambda *a, **k: []); "
                  "import bl_ext.user_default.failsafe.cli as c; "
                  "jp = r'%s'; code, out = c.run(['--json']); "
                  "open(jp, 'w', encoding='utf-8').write(out); "
                  "open(jp + '.code', 'w', encoding='utf-8').write(str(code)); "
                  "sys.exit(code)")
    rc_em, decl_em, raw_em, out_em, _ = cli_json_child(empty_expr, open_blend=blend)
    v_em = gate_check.valid_cli_report(rc_em, raw_em, child_stderr=out_em,
                                       declared_code=decl_em,
                                       allowed_codes=(0, 1, 2))
    check("CLI zero-result scan (run_all->[]) is an all-N/A report, REJECTED for R21-2",
          (not v_em.ok) and any("R21-2" in r for r in v_em.reasons),
          "rc=%s executed=%s -> %s"
          % (rc_em, v_em.info.get("executed"), "; ".join(v_em.reasons)))

    # R22-1 repro: a PARTIALLY executed scan. Force engine.run_all to return only
    # its FIRST Result, so the CLI emits a 27-entry report with exactly ONE
    # non-N/A check and 26 N/A. min_executed=1 alone would ACCEPT it; requiring the
    # fixture's structural check SET (CLOTH_REQUIRED_IDS) REJECTS it, because the
    # other required checks are still N/A. "27 listed" never proves 27 ran.
    partial_expr = ("import sys; "
                    "import bl_ext.user_default.failsafe.engine as e; "
                    "_orig = e.run_all; "
                    "e.run_all = (lambda *a, **k: _orig(*a, **k)[:1]); "
                    "import bl_ext.user_default.failsafe.cli as c; "
                    "jp = r'%s'; code, out = c.run(['--json']); "
                    "open(jp, 'w', encoding='utf-8').write(out); "
                    "open(jp + '.code', 'w', encoding='utf-8').write(str(code)); "
                    "sys.exit(code)")
    rc_pt, decl_pt, raw_pt, out_pt, _ = cli_json_child(partial_expr, open_blend=blend)
    v_pt = gate_check.valid_cli_report(rc_pt, raw_pt, child_stderr=out_pt,
                                       declared_code=decl_pt,
                                       allowed_codes=(0, 1, 2),
                                       required_ids=CLOTH_REQUIRED_IDS)
    check("CLI partial scan (run_all[:1], 1-of-27 executed) is REJECTED for R22-1",
          (not v_pt.ok) and any("R22-1" in r for r in v_pt.reasons),
          "rc=%s executed=%s missing=%s -> %s"
          % (rc_pt, v_pt.info.get("executed"), v_pt.info.get("required_missing"),
             "; ".join(v_pt.reasons)))

    # R22 repro: a registered check RAISES. engine.run_all turns it into an
    # UNKNOWN "internal error" finding; overall is non-clean (exit 2, within
    # allowed_codes) and the report still has 27 checks with execution evidence —
    # so the earlier checks would pass it. The gate must REJECT it on the stable
    # internal-error marker, while leaving legitimate "Couldn't verify" UNKNOWNs
    # (which this fixture also has) accepted.
    ie_expr = ("import sys; "
               "import bl_ext.user_default.failsafe.engine as e; "
               "e.CHECKS[0].func = (lambda ctx, mk: (_ for _ in ()).throw("
               "RuntimeError('boom ' * 200))); "
               "import bl_ext.user_default.failsafe.cli as c; "
               "jp = r'%s'; code, out = c.run(['--json']); "
               "open(jp, 'w', encoding='utf-8').write(out); "
               "open(jp + '.code', 'w', encoding='utf-8').write(str(code)); "
               "sys.exit(code)")
    rc_ie, decl_ie, raw_ie, out_ie, _ = cli_json_child(ie_expr, open_blend=blend)
    v_ie = gate_check.valid_cli_report(rc_ie, raw_ie, child_stderr=out_ie,
                                       declared_code=decl_ie,
                                       allowed_codes=(0, 1, 2))
    has_marker = gate_check.CHECK_INTERNAL_ERROR in raw_ie
    check("CLI scan where a check RAISED (internal error) is REJECTED for the "
          "internal-error marker (R22)",
          (not v_ie.ok) and has_marker
          and any("internal error" in r for r in v_ie.reasons),
          "rc=%s marker=%s -> %s" % (rc_ie, has_marker, "; ".join(v_ie.reasons)))

    # R23-1: prove the scan INVOKES every one of the registered check functions.
    # A report's N/A is ambiguous ("ran and nothing applicable" vs "never ran"),
    # so required_ids (non-N/A) and the 27 listed entries cannot prove the whole
    # registry executed — a scan returning results for only {1,7,8,26} and no
    # results for the other 23 still satisfies those checks. Independently wrap
    # every registered check function with a recorder, run a real scan, and
    # require EXACTLY the registered ids to have been invoked once each. A function
    # that legitimately returns N/A / no findings STILL fires its recorder, so
    # this counts invocation, not results, and distinguishes "ran and N/A" from
    # "skipped". Restore the originals in a finally so nothing leaks.
    expected_ids = [m.id for m in eng.CHECKS]
    invoked = []
    saved_funcs = [(m, m.func) for m in eng.CHECKS]

    def _recorder(target, mid, fn):
        def rec(ctx, mk):
            target.append(mid)
            return fn(ctx, mk)
        return rec
    scan_ok = True
    for m in eng.CHECKS:
        m.func = _recorder(invoked, m.id, m.func)
    try:
        res_inv = eng.run_all(bpy.context)
    except Exception as exc:
        scan_ok = False
        res_inv = []
        print("invocation-proof scan raised:", repr(exc))
    finally:
        for m, fn in saved_funcs:
            m.func = fn
    produced = {getattr(r, "check_id", None) for r in res_inv}
    na_but_invoked = sorted(set(i for i in invoked if i not in produced))
    v_inv = gate_check.valid_invocations(invoked, expected_ids)
    check("scan INVOKED every registered check exactly once, incl. N/A ones (R23-1)",
          scan_ok and v_inv.ok and len(expected_ids) == 42 and len(na_but_invoked) > 0,
          "invoked=%s unique=%s expected=%s na_but_invoked=%d; %s"
          % (v_inv.info.get("invoked"), v_inv.info.get("unique"),
             v_inv.info.get("expected"), len(na_but_invoked),
             "; ".join(v_inv.reasons) or "ok"))

    # R23-1 repro: a scan that SKIPS checks is caught by that proof. Temporarily
    # shrink the registry so run_all iterates only a subset, record invocations,
    # and assert valid_invocations REJECTS it for the missing ids (the skipped
    # functions never fired their recorder). Restore the full registry after.
    invoked_skip = []
    saved_funcs2 = [(m, m.func) for m in eng.CHECKS]
    for m in eng.CHECKS:
        m.func = _recorder(invoked_skip, m.id, m.func)
    saved_checks = list(eng.CHECKS)
    try:
        del eng.CHECKS[4:]  # a crippled scan that invokes only the first 4 checks
        try:
            eng.run_all(bpy.context)
        except Exception as exc:
            print("omitted-invocation repro scan raised:", repr(exc))
    finally:
        eng.CHECKS[:] = saved_checks
        for m, fn in saved_funcs2:
            m.func = fn
    v_skip = gate_check.valid_invocations(invoked_skip, expected_ids)
    check("a scan that SKIPS checks is caught by the invocation proof for the "
          "missing invocations (R23-1)",
          (not v_skip.ok) and any("never invoked" in r for r in v_skip.reasons),
          "invoked=%s -> %s" % (sorted(set(invoked_skip)), "; ".join(v_skip.reasons)))

    # R37 NOTE (reviewer) / R38-1: UNPINNED end-to-end CLI smoke on the REAL build.
    # The CLI-child certification pins ONE cache enumeration (instrumented_expr) so
    # the report and the recorded evidence cannot diverge through a re-read. That pin
    # is a test-harness device; it could in principle MASK a production enumeration
    # regression — where the real double read (the report via cli._scan_current, the
    # evidence via report.cache_usage_evidence) would legitimately differ. Guard
    # against that by running the production CLI scan in THIS process with NO
    # instrumentation and NO pin, exactly as a customer runs it, then confirm (a) the
    # production cache block has the certified SHAPE the gate now requires — items an
    # explicit list, measured a bool, unmeasured a non-negative int (R38-1) — and
    # (b) it SELF-ANCHORS to an independently-called cache_usage_evidence() through
    # the natural double enumeration on this stable scene (R36-1 / R37 reliability).
    # No fail-open: any error FAILS the check, never fabricated to pass.
    try:
        _cli_sm = _il.import_module(MOD + ".cli")
        _rep_sm = _il.import_module(MOD + ".report")
        _code_sm, _out_sm = _cli_sm.run(['--json'])
        _cdu_sm = json.loads(_out_sm).get("cache_disk_usage")
        _ev_sm = _rep_sm.cache_usage_evidence()
        _um = _cdu_sm.get("unmeasured") if isinstance(_cdu_sm, dict) else None
        _shape_ok = (isinstance(_cdu_sm, dict)
                     and isinstance(_cdu_sm.get("items"), list)
                     and isinstance(_cdu_sm.get("measured"), bool)
                     and isinstance(_um, int) and not isinstance(_um, bool)
                     and _um >= 0)
        _anchor_ok = (gate_check._norm_cache(_cdu_sm)
                      == gate_check._norm_cache(_ev_sm))
        _smoke_ok = bool(_shape_ok and _anchor_ok)
        _smoke_detail = ("shape_ok=%s anchor_ok=%s items=%s measured=%r unmeasured=%r"
                         % (_shape_ok, _anchor_ok,
                            type(_cdu_sm.get("items")).__name__
                            if isinstance(_cdu_sm, dict) else None,
                            _cdu_sm.get("measured") if isinstance(_cdu_sm, dict) else None,
                            _um))
    except Exception as _exc_sm:
        _smoke_ok = False
        _smoke_detail = "UNPINNED smoke raised: %r" % (_exc_sm,)
    check("UNPINNED production CLI scan (no pin, no instrumentation): the real cache "
          "block has the certified shape (items a list, measured bool, unmeasured "
          "non-negative int) AND self-anchors to a fresh independent evidence "
          "enumeration (R38-1 / R37 reliability NOTE)",
          _smoke_ok, _smoke_detail)

    # R39 NOTE (reviewer): the unpinned smoke above runs on a cache-FREE scene, so
    # the report and evidence inventories it compares are both EMPTY — two empty
    # inventories agree trivially, which would not catch a production SIZING or
    # ENUMERATION regression. Strengthen it with a KNOWN NONEMPTY disk-backed cache.
    #
    # Blender will not persist a point-cache bake to disk in ``blender -b`` (the bake
    # op reports success but writes no .bphys files, and a live point-cache datablock
    # unbinds from on-disk files across save/reopen) — verified on 5.2.3 — so a live
    # double read cannot be driven headless on a nonempty cache. Instead this drives
    # the PRODUCTION sizing + build path over REAL planted .bphys files and performs
    # TWO INDEPENDENT production sizer reads of the same on-disk state — the same
    # independent-double-read property the report/evidence anchor relies on, but now
    # on a NONEMPTY (168-byte) inventory: the two reads must agree on the nonzero
    # figure, the production builder must turn it into a nonempty MEASURED block, and
    # a float tamper (this round's R39-1 class) must BREAK the anchor — proving the
    # nonempty agreement is discriminating, not trivially-equal-because-empty.
    try:
        _ci_ne = _il.import_module(MOD + ".cache_inspect")
        _rep_ne = _il.import_module(MOD + ".report")
        _ne_dir = tempfile.mkdtemp(prefix="acc_ne_cache_")
        _blend_cache = os.path.join(_ne_dir, "blendcache_sim")
        os.makedirs(_blend_cache)
        _body = (b"BPHYSICS" + (2).to_bytes(4, "little")
                 + (9).to_bytes(4, "little") + (1).to_bytes(4, "little")
                 + b"\x11" * 64)
        _prefix, _index, _frames = "ABCD1234", 0, (1, 2)
        for _fr in _frames:
            with open(os.path.join(_blend_cache,
                                   "%s_%06d_%02d.bphys" % (_prefix, _fr, _index)),
                      "wb") as _fh:
                _fh.write(_body)
        _expect_bytes = len(_body) * len(_frames)
        # Two INDEPENDENT production sizer reads of the same on-disk cache.
        _read1 = _ci_ne._point_cache_bytes(_blend_cache, _prefix, _index, set(_frames))
        _read2 = _ci_ne._point_cache_bytes(_blend_cache, _prefix, _index, set(_frames))
        _dir1 = _ci_ne._dir_size(_blend_cache)
        _e1 = _ci_ne.CacheEntry("Grid", "Cloth", "point"); _e1.disk_bytes = _read1
        _e2 = _ci_ne.CacheEntry("Grid", "Cloth", "point"); _e2.disk_bytes = _read2
        _blk1 = _rep_ne._cache_usage_block([_e1], True)
        _blk2 = _rep_ne._cache_usage_block([_e2], True)
        _measured_nonzero = (_blk1.get("measured") is True
                             and _blk1.get("total_bytes") == _expect_bytes
                             and _expect_bytes > 0
                             and len(_blk1.get("items") or []) == 1
                             and _blk1["items"][0].get("bytes") == _expect_bytes)
        _reads_agree = (_read1 == _read2 == _dir1 == _expect_bytes)
        _anchor_nonempty = (gate_check._norm_cache(_blk1)
                            == gate_check._norm_cache(_blk2))
        _blk_tam = json.loads(json.dumps(_blk1))
        _blk_tam["total_bytes"] = float(_expect_bytes) + 0.5
        _tam_breaks = (gate_check._norm_cache(_blk_tam)
                       != gate_check._norm_cache(_blk1))
        _ne_ok = bool(_measured_nonzero and _reads_agree and _anchor_nonempty
                      and _tam_breaks)
        _ne_detail = ("reads=%r/%r dir=%r expect=%r measured_nonzero=%s "
                      "agree=%s anchor=%s tam_breaks=%s"
                      % (_read1, _read2, _dir1, _expect_bytes, _measured_nonzero,
                         _reads_agree, _anchor_nonempty, _tam_breaks))
    except Exception as _exc_ne:
        _ne_ok = False
        _ne_detail = "nonempty-cache smoke raised: %r" % (_exc_ne,)
    check("NONEMPTY disk-backed cache: the production sizer measures real .bphys "
          "files to the exact byte total, two independent reads AGREE on that "
          "nonzero figure, the builder emits a measured block, and a float tamper "
          "breaks the anchor (R39 NOTE — not two trivially-empty inventories)",
          _ne_ok, _ne_detail)

    # R42-5 (reviewer): the LIVE-DATABLOCK -> on-disk binding, previously documented
    # as untested headless. A GUI bake is NOT required: an EXTERNAL disk cache
    # (use_external=True + filepath) is disk-backed regardless of the bake-only
    # use_disk_cache flag and PERSISTS across save, so a live point-cache datablock
    # can be bound to planted .bphys files and measured end-to-end. Build a Cloth sim
    # with an external cache pointing at a dir of VALID planted frames, then drive the
    # REAL enumerate_caches + cache_usage_evidence over the LIVE scene and confirm the
    # live datablock is bound to and measured at the exact byte total — exercising the
    # datablock identity -> dir/prefix/index derivation -> file sizing path that the
    # planted-.bphys component smoke (R39) could not. No fail-open: any error FAILS.
    try:
        _ci_lb = _il.import_module(MOD + ".cache_inspect")
        _rep_lb = _il.import_module(MOD + ".report")
        _lbd = tempfile.mkdtemp(prefix="acc_r42_livebind_")
        for _o in list(bpy.data.objects):
            bpy.data.objects.remove(_o, do_unlink=True)
        bpy.ops.mesh.primitive_grid_add(size=2, x_subdivisions=6, y_subdivisions=6)
        _lob = bpy.context.active_object
        _lob.name = "ClothSimLB"
        _lmod = _lob.modifiers.new(name="Cloth", type="CLOTH")
        _lpc = _lmod.point_cache
        _extdir = os.path.join(_lbd, "extcache")
        os.makedirs(_extdir, exist_ok=True)
        _lpc.use_external = True
        _lpc.filepath = _extdir
        _lpc.index = 0
        _lpc.frame_start = 1
        _lpc.frame_end = 2
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(_lbd, "live bind.blend"))
        _lpc = _lob.modifiers[0].point_cache  # re-fetch after save
        _lidx = int(_lpc.index)
        # R43-5: compute the expected cache dir / prefix / index INDEPENDENTLY of the
        # production _point_cache_dir_and_prefix, so a DERIVATION bug can't be masked
        # by using the same (buggy) helper to both plant and scan. Blender's point
        # cache frames are <HEX(name)>_<frame:06d>_<index:02d>.bphys in the cache dir;
        # for an EXTERNAL cache the dir is the absolute filepath. Name is pc.name when
        # set, else the object name.
        _indep_name = _lpc.name if getattr(_lpc, "name", "") else _lob.name
        _indep_prefix = "".join("%02X" % _b for _b in _indep_name.encode("utf-8"))
        _indep_dir = os.path.abspath(_extdir)
        # Cross-check the PRODUCTION derivation against the independent expectation.
        _prod_dir, _prod_pfx, _prod_raw = _ci_lb._point_cache_dir_and_prefix(
            _lob, _lpc, bool(_lpc.use_external))
        _deriv_ok = (_prod_pfx == _indep_prefix
                     and os.path.abspath(_prod_dir) == _indep_dir)
        os.makedirs(_indep_dir, exist_ok=True)
        # Valid Cloth (type 2) frame bodies, layout verified on all four versions.
        _lbody = (b"BPHYSICS" + (2).to_bytes(4, "little") + (9).to_bytes(4, "little")
                  + (1).to_bytes(4, "little") + b"\x22" * 80)
        _lframes = (1, 2)
        # Plant using the INDEPENDENTLY-computed prefix/dir/index — so the scan only
        # finds them if the production derivation agrees with it.
        for _fr in _lframes:
            with open(os.path.join(_indep_dir, "%s_%06d_%02d.bphys"
                                   % (_indep_prefix, _fr, _lidx)), "wb") as _fh:
                _fh.write(_lbody)
        _lexpect = len(_lbody) * len(_lframes)
        _lentries = list(_ci_lb.enumerate_caches(bpy.context.scene))
        _lmine = [e for e in _lentries if getattr(e, "system", None) == "Cloth"]
        _lblock = _rep_lb.cache_usage_evidence()
        _live_ok = (_deriv_ok and len(_lmine) == 1
                    and _lmine[0].disk_bytes == _lexpect
                    and sorted(getattr(_lmine[0], "frames_present", []) or []) == [1, 2]
                    and isinstance(_lblock, dict)
                    and _lblock.get("measured") is True
                    and _lblock.get("total_bytes") == _lexpect
                    and len(_lblock.get("items") or []) == 1
                    and _lblock["items"][0].get("bytes") == _lexpect
                    and _lexpect > 0)
        _live_detail = ("deriv_ok=%s indep_prefix=%s prod_prefix=%s expect=%d "
                        "live_disk_bytes=%r frames=%r block_total=%r"
                        % (_deriv_ok, _indep_prefix, _prod_pfx, _lexpect,
                           _lmine[0].disk_bytes if _lmine else None,
                           sorted(getattr(_lmine[0], "frames_present", []) or [])
                           if _lmine else None,
                           _lblock.get("total_bytes") if isinstance(_lblock, dict)
                           else None))
    except Exception as _exc_lb:
        _live_ok = False
        _live_detail = "live-binding fixture raised: %r" % (_exc_lb,)
    check("LIVE datablock -> on-disk binding (external disk cache, INDEPENDENTLY-named "
          "planted frames): the production derivation matches the independent "
          "prefix/dir/index AND the REAL enumerate_caches binds the live datablock to "
          "those files and measures the exact nonzero total end-to-end (R42-5/R43-5)",
          _live_ok, _live_detail)

    # R43-5: the DEFAULT-location binding derivation (a live default-location measured
    # bind cannot be driven headless — use_disk_cache is a bake-only flag that does
    # not persist on an unbaked cache — but the datablock -> dir/prefix identity
    # derivation CAN be checked). Verify _point_cache_dir_and_prefix for a
    # default-location cache returns the INDEPENDENTLY-expected blendcache_<base> dir
    # and HEX(name) prefix, so a derivation regression on the default path is caught.
    try:
        _dd = tempfile.mkdtemp(prefix="acc_r43_defloc_")
        for _o in list(bpy.data.objects):
            bpy.data.objects.remove(_o, do_unlink=True)
        bpy.ops.mesh.primitive_grid_add()
        _dob = bpy.context.active_object
        _dob.name = "DefLocSim"
        _dmod = _dob.modifiers.new(name="Cloth", type="CLOTH")
        _dpc = _dmod.point_cache
        _dblend = os.path.join(_dd, "defloc fixture.blend")
        bpy.ops.wm.save_as_mainfile(filepath=_dblend)
        _dpc = _dob.modifiers[0].point_cache
        _exp_name = _dpc.name if getattr(_dpc, "name", "") else _dob.name
        _exp_prefix = "".join("%02X" % _b for _b in _exp_name.encode("utf-8"))
        _exp_dir = os.path.join(os.path.dirname(_dblend),
                                "blendcache_" + os.path.splitext(
                                    os.path.basename(_dblend))[0])
        _got_dir, _got_pfx, _got_raw = _ci_lb._point_cache_dir_and_prefix(
            _dob, _dpc, False)
        _defloc_ok = (_got_pfx == _exp_prefix
                      and os.path.abspath(_got_dir) == os.path.abspath(_exp_dir))
        _defloc_detail = ("exp_prefix=%s got_prefix=%s exp_dir=%s got_dir=%s"
                          % (_exp_prefix, _got_pfx, _exp_dir, _got_dir))
    except Exception as _exc_dl:
        _defloc_ok = False
        _defloc_detail = "default-location derivation raised: %r" % (_exc_dl,)
    check("DEFAULT-location point-cache derivation: _point_cache_dir_and_prefix "
          "returns the INDEPENDENTLY-expected blendcache_<base> dir and HEX(name) "
          "prefix (the default-location binding derivation, checked independently) "
          "(R43-5)",
          _defloc_ok, _defloc_detail)

    _finish()


def _finish():
    npass = sum(1 for _, ok, _ in results if ok)
    nfail = sum(1 for _, ok, _ in results if not ok)
    total = len(results)
    print("\n" + "=" * 60)
    print("Windows functional acceptance: %d passed, %d failed, %d total"
          % (npass, nfail, total))
    if nfail:
        print("FAILURES:")
        for n, ok, det in results:
            if not ok:
                print("  -", n, "::", det)
    # R19-2: independent inventory + completion sentinel, gated by
    # tests/gate_check.py --sentinel ACCEPT_DONE. A short run (early return, or a
    # 0/0/0 run) has total != EXPECTED_ACCEPT_CHECKS -> ok=no -> gate rejects,
    # even though "0 failed" would otherwise satisfy a bare marker check.
    consistent = (npass + nfail == total) and total > 0
    inventory_ok = (total == EXPECTED_ACCEPT_CHECKS)
    ok_overall = (nfail == 0) and consistent and inventory_ok
    if not inventory_ok:
        print("ACCEPT INVENTORY MISMATCH (R19-2): ran %d != declared %d"
              % (total, EXPECTED_ACCEPT_CHECKS))
    ver_token = "%d.%d.%d" % tuple(bpy.app.version)
    print("ACCEPT_DONE version=%s passed=%d failed=%d total=%d expected=%d "
          "consistent=%s ok=%s"
          % (ver_token, npass, nfail, total, EXPECTED_ACCEPT_CHECKS,
             "yes" if consistent else "no", "yes" if ok_overall else "no"))
    sys.exit(0 if ok_overall else 1)


if __name__ == "__main__":
    main()
